"""Встановлення компонентів рушія при першому запуску.

Схема: завантажуємо uv (один exe від Astral, з перевіркою SHA-256) → uv ставить окремий
Python 3.12 → створюємо середовище → torch (CUDA-збірка, якщо є NVIDIA, інакше CPU) →
demucs, librosa, basic-pitch, ffmpeg → перевірка. Системний Python користувача не чіпаємо.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from . import i18n, paths
from .i18n import N_, tr
from .procutil import kill_tree, no_window

log = logging.getLogger(__name__)

RUNTIME_VERSION = 1  # збільшити, якщо змінився склад компонентів — програма перевстановить їх
UV_VERSION = "0.13.15"
UV_URL = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-x86_64-pc-windows-msvc.zip"
PYTHON_VERSION = "3.12"
# Офіційна збірка python.org (пакет NuGet): усі її exe/dll/pyd підписані Python Software Foundation.
# Збірку, яку ставить uv (python-build-standalone), не підписано — Smart App Control у Windows 11 її блокує.
PYTHON_ORG_VERSION = "3.12.10"
PYTHON_ORG_URL = "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg"
PYTHON_ORG_SHA256 = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"
TORCH_VERSION = "2.7.1"
TORCH_INDEX = "https://download.pytorch.org/whl/{flavor}"
BASIC_PITCH = "basic-pitch==0.4.0"
# Розпізнавання слів (Whisper) — ставиться лише за потреби, коли людина вперше натисне «Розпізнати слова»
# Бібліотеки Visual C++ для PyTorch: на «чистому» Windows їх немає (WinError 126 при import torch).
# Пакет з PyPI кладе офіційні DLL Microsoft у середовище; ми копіюємо їх ще й у torch\lib,
# бо torch шукає залежності лише у своїх папках і System32.
MSVC_PKG = "msvc-runtime==14.51.36231"
MSVC_DLLS = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
             "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll", "vcomp140.dll")
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"

WHISPER_PKGS = ["openai-whisper==20250625", "tiktoken>=0.7", "more-itertools>=10"]
WHISPER_MODELS = {"en": ("small.en.pt", 461), "multi": ("small.pt", 461)}  # файл, МБ

FLAVOR_TITLES = {
    "cu128": "NVIDIA CUDA 12.8",
    "cu126": "NVIDIA CUDA 12.6",
    "cu118": "NVIDIA CUDA 11.8",
    "cpu": N_("процесор (CPU)"),
}
FLAVOR_DOWNLOAD_GB = {"cu128": 3.0, "cu126": 3.0, "cu118": 2.8, "cpu": 0.8}
FLAVOR_DISK_GB = {"cu128": 7.0, "cu126": 7.0, "cu118": 6.5, "cpu": 2.5}  # з запасом на розпакування


def size_text(gb: float) -> str:
    return tr("≈ {n} ГБ", n=f"{gb:g}")


CERT_ERROR = N_("Антивірус або мережа блокує завантаження (помилка сертифіката). Тимчасово вимкніть перевірку HTTPS в антивірусі й спробуйте ще раз.")
SAC_ERROR = N_("Windows не дає запустити компоненти BandSplit: увімкнено «Розумне керування програмами» (Smart App Control). Воно блокує бібліотеки без цифрового підпису, а саме такі Python і PyTorch, на яких працює поділ.\n\nЩоб встановити BandSplit, його треба вимкнути: Безпека Windows → Керування програмами та браузером → Параметри розумного керування програмами → Вимкнути. Потім натисніть «Спробувати ще раз».\n\nВажливо: на деяких версіях Windows увімкнути цю функцію назад можна лише перевстановленням Windows. Антивірус Microsoft Defender при цьому працює як і раніше.")
SAC_MARKERS = ("c0e90002", "bad image")  # STATUS_..._CODE_INTEGRITY: Smart App Control заблокував DLL
NO_INTERNET = N_("Немає з'єднання з інтернетом (або його блокує антивірус чи фаєрвол). Перевірте інтернет і натисніть «Спробувати ще раз» — вже завантажене не пропаде.")


class InstallCancelled(Exception):
    pass


@dataclass
class GpuInfo:
    name: str | None
    driver: str | None
    flavor: str  # cu128 | cu126 | cu118 | cpu

    @property
    def title(self) -> str:
        return tr(FLAVOR_TITLES[self.flavor])


def detect_gpu() -> GpuInfo:
    """Визначає NVIDIA-відеокарту й найновішу CUDA-збірку torch, яку підтримує драйвер."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return GpuInfo(None, None, "cpu")
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=15, **no_window(),
        ).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return GpuInfo(None, None, "cpu")
    if not out:
        return GpuInfo(None, None, "cpu")
    name, _, driver = out[0].partition(",")
    name, driver = name.strip(), driver.strip()
    try:
        major = float(driver.split(".")[0] + "." + driver.split(".")[1][:2])
    except (IndexError, ValueError):
        return GpuInfo(name, driver, "cpu")
    # Мінімальні версії драйвера для Windows (див. CUDA Toolkit release notes)
    if major >= 570.65:
        flavor = "cu128"
    elif major >= 528.33:
        flavor = "cu126"
    elif major >= 452.39:
        flavor = "cu118"
    else:
        flavor = "cpu"
    return GpuInfo(name, driver, flavor)


# ------------------------------------------------------------------ стан ---
def env_dir() -> Path:
    return paths.runtime_dir() / "env"


def base_python() -> Path:
    """Базовий Python (python.org), з якого зроблено робоче середовище."""
    return paths.runtime_dir() / "python-org" / PYTHON_ORG_VERSION / "python.exe"


def env_python() -> Path:
    return env_dir() / "Scripts" / "python.exe"


def provide_msvc_dlls() -> int:
    """Копіює DLL Visual C++ (з пакета msvc-runtime) поруч із DLL PyTorch. Повертає, скільки скопійовано."""
    torch_lib = env_dir() / "Lib" / "site-packages" / "torch" / "lib"
    if not torch_lib.is_dir():
        return 0
    sources = [env_dir(), env_dir() / "Scripts", env_dir() / "Library" / "bin", env_dir() / "Lib" / "site-packages"]
    copied = 0
    for name in MSVC_DLLS:
        if (torch_lib / name).exists():
            continue
        for folder in sources:
            src = folder / name
            if src.is_file():
                try:
                    shutil.copy2(src, torch_lib / name)
                    copied += 1
                except OSError as exc:
                    log.warning("Не вдалося скопіювати %s: %s", name, exc)
                break
    if copied:
        log.info("Бібліотеки Visual C++ скопійовано в torch\\lib: %d", copied)
    return copied


def uv_exe() -> Path:
    return paths.runtime_dir() / "bin" / "uv.exe"


def models_dir() -> Path:
    p = paths.home() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def stamp_path() -> Path:
    return paths.runtime_dir() / "ready.json"


def read_stamp() -> dict | None:
    try:
        data = json.loads(stamp_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("runtime_version") != RUNTIME_VERSION or not env_python().is_file():
        return None
    return data


def engine_env() -> dict[str, str]:
    """Змінні середовища для процесів рушія."""
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(paths.engine_src_dir()),
        BANDSPLIT_LANG=i18n.lang(),
        BANDSPLIT_I18N=str(i18n.i18n_dir()),
        PYTHONIOENCODING="utf-8",
        PYTHONUTF8="1",
        PYTHONUNBUFFERED="1",
        TORCH_HOME=str(models_dir() / "torch"),
        NUMBA_CACHE_DIR=str(paths.home() / "cache" / "numba"),
        TF_CPP_MIN_LOG_LEVEL="3",
    )
    env.pop("PYTHONHOME", None)
    return env


def _uv_env() -> dict[str, str]:
    env = os.environ.copy()
    rt = paths.runtime_dir()
    env.update(
        UV_CACHE_DIR=str(paths.home() / "cache" / "uv"),
        UV_PYTHON_INSTALL_DIR=str(rt / "python"),
        UV_PYTHON_PREFERENCE="only-managed",
        UV_HTTP_TIMEOUT="300",
        UV_NO_CONFIG="1",
        # сертифікати зі сховища Windows: антивіруси з перевіркою HTTPS (Kaspersky, ESET, Avast)
        # підставляють свій кореневий сертифікат, і без цього uv падає з «UnknownIssuer»
        UV_SYSTEM_CERTS="1",
        NO_COLOR="1",
    )
    for var in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "CONDA_PREFIX"):
        env.pop(var, None)
    return env


# --------------------------------------------------------------- інсталятор ---
ProgressFn = Callable[[dict], None]


class Installer:
    """Ставить компоненти. Події: {"type": "install", "step", "total", "label", "pct", "line"}."""

    def __init__(self, emit: ProgressFn, force_cpu: bool = False) -> None:
        self.emit = emit
        self.force_cpu = force_cpu
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._check_info: dict = {}
        self._step, self._total, self._label = 0, 1, ""
        self.gpu = detect_gpu()
        if force_cpu:
            self.gpu.flavor = "cpu"

    def cancel(self) -> None:
        self._cancel.set()
        proc = self._proc
        if proc is not None:
            kill_tree(proc)

    # -- кроки --
    def run(self) -> dict:
        size = size_text(FLAVOR_DOWNLOAD_GB[self.gpu.flavor])
        steps: list[tuple[str, Callable[[], None]]] = [
            (tr("Завантаження інсталятора пакетів"), self._get_uv),
            (f"Python {PYTHON_VERSION}", self._install_python),
            (tr("Робоче середовище"), self._make_env),
            (tr("PyTorch для: {gpu} ({size}, найдовший крок)", gpu=self.gpu.title, size=size), self._install_torch),
            ("Demucs, librosa, basic-pitch, ffmpeg", self._install_rest),
            (tr("Перевірка"), self._verify),
            (tr("Моделі поділу (≈ 160 МБ)"), self._fetch_model),
        ]
        self._preflight()
        stamp_path().unlink(missing_ok=True)
        self._total = len(steps)
        started = time.monotonic()
        for i, (label, fn) in enumerate(steps):
            self._check_cancel()
            self._step = i
            self._label = label
            self._send(pct=0)
            log.info("Встановлення: крок %d/%d — %s", i + 1, len(steps), label)
            fn()
        info = {
            "runtime_version": RUNTIME_VERSION,
            "flavor": self.gpu.flavor,
            "gpu": self.gpu.name,
            "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "seconds": round(time.monotonic() - started),
            **self._check_info,
        }
        stamp_path().write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        self._send(pct=100, label=tr("Готово"))
        return info

    def _preflight(self) -> None:
        """Перевірки до початку: місце на диску й інтернет — з людськими повідомленнями."""
        need = FLAVOR_DISK_GB[self.gpu.flavor]
        try:
            free = shutil.disk_usage(paths.home()).free / 1024**3
        except OSError:
            free = need
        if free < need:
            raise RuntimeError(tr(
                "Замало місця на диску: потрібно ≈ {need} ГБ, вільно {free} ГБ. Звільніть місце (наприклад, очистіть Завантаження або Кошик) і спробуйте ще раз.",
                need=f"{need:g}", free=f"{free:.1f}",
            ))
        if not uv_exe().is_file():
            try:
                self._download_text(UV_URL + ".sha256")
            except OSError as exc:
                log.warning("Немає з'єднання: %s", exc)
                raise RuntimeError(tr(NO_INTERNET)) from exc

    def _send(self, pct: float | None = None, line: str | None = None, label: str | None = None) -> None:
        overall = None if pct is None else (self._step + pct / 100) / self._total * 100
        self.emit({
            "type": "install",
            "step": self._step + 1,
            "total": self._total,
            "label": label or self._label,
            "pct": pct,
            "overall": overall,
            "line": line,
        })

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise InstallCancelled()

    def _get_uv(self) -> None:
        if uv_exe().is_file():
            return
        bin_dir = uv_exe().parent
        bin_dir.mkdir(parents=True, exist_ok=True)
        zip_path = bin_dir / "uv.zip"
        expected = self._download_text(UV_URL + ".sha256").split()[0].lower()
        self._download(UV_URL, zip_path)
        digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        if digest != expected:
            zip_path.unlink(missing_ok=True)
            raise RuntimeError(tr("Завантажений файл пошкоджений — спробуйте ще раз."))
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                if member.lower().endswith("uv.exe"):
                    with zf.open(member) as src, open(uv_exe(), "wb") as dst:
                        shutil.copyfileobj(src, dst)
        zip_path.unlink(missing_ok=True)
        if not uv_exe().is_file():
            raise RuntimeError(tr("Завантажений файл пошкоджений — спробуйте ще раз."))

    def _install_python(self) -> None:
        if base_python().is_file():
            return
        target = base_python().parent
        target.parent.mkdir(parents=True, exist_ok=True)
        pkg = target.parent / f"python-{PYTHON_ORG_VERSION}.nupkg"
        self._send(line=tr("Завантажую Python {v} з python.org…", v=PYTHON_ORG_VERSION))
        self._download(PYTHON_ORG_URL, pkg)
        if hashlib.sha256(pkg.read_bytes()).hexdigest() != PYTHON_ORG_SHA256:
            pkg.unlink(missing_ok=True)
            raise RuntimeError(tr("Завантажений файл пошкоджений — спробуйте ще раз."))
        tmp = target.with_name(target.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(pkg) as zf:  # у пакеті Python лежить у tools/
            for info in zf.infolist():
                name = info.filename.replace("\\", "/")
                if not name.startswith("tools/") or name.endswith("/"):
                    continue
                dest = tmp / name[len("tools/"):]
                if ".." in Path(name).parts:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        pkg.unlink(missing_ok=True)
        if not (tmp / "python.exe").is_file():
            shutil.rmtree(tmp, ignore_errors=True)
            raise RuntimeError(tr("Завантажений файл пошкоджений — спробуйте ще раз."))
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
        self._send(line=tr("Встановлено Python {v} (python.org)", v=PYTHON_ORG_VERSION))

    def _make_env(self) -> None:
        if env_python().is_file():
            return
        # стандартний venv самого Python: Scripts\python.exe — копія підписаного лаунчера python.org
        shutil.rmtree(env_dir(), ignore_errors=True)
        try:
            proc = subprocess.run(
                [str(base_python()), "-m", "venv", str(env_dir())],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=_uv_env(), timeout=600, **no_window(),
            )
        except OSError as exc:  # 4551 / 1260 — запуск заблокувала політика Windows (Smart App Control тощо)
            log.error("venv: %s", exc)
            if getattr(exc, "winerror", None) in (4551, 1260, 225):
                raise RuntimeError(tr(SAC_ERROR)) from exc
            raise
        out = (proc.stdout + proc.stderr).strip()
        for line in out.splitlines()[-5:]:
            self._send(line=line)
        if proc.returncode != 0 or not env_python().is_file():
            log.error("venv: %s", out[-2000:])
            if any(k in out.lower() for k in SAC_MARKERS) or proc.returncode in (0xC0E90002, -1058471934):
                raise RuntimeError(tr(SAC_ERROR))
            raise RuntimeError(tr("Помилка встановлення:") + "\n" + "\n".join(out.splitlines()[-6:]))

    def _install_torch(self) -> None:
        index = TORCH_INDEX.format(flavor=self.gpu.flavor)
        self._uv([
            "pip", "install", "--python", str(env_python()),
            f"torch=={TORCH_VERSION}", f"torchaudio=={TORCH_VERSION}",
            "--index-url", index,
        ])

    def _install_rest(self) -> None:
        self._uv([
            "pip", "install", "--python", str(env_python()),
            "-r", str(paths.runtime_requirements()),
            # torch уже стоїть потрібної збірки — не дати резолверу замінити її на CPU-версію з PyPI
            f"torch=={TORCH_VERSION}", f"torchaudio=={TORCH_VERSION}",
            "--extra-index-url", TORCH_INDEX.format(flavor=self.gpu.flavor),
            "--index-strategy", "unsafe-best-match",
        ])
        self._check_cancel()
        self._uv(["pip", "install", "--python", str(env_python()), "--no-deps", BASIC_PITCH])
        self._check_cancel()
        try:
            self._uv(["pip", "install", "--python", str(env_python()), "--no-deps", MSVC_PKG])
        except Exception as exc:  # noqa: BLE001 — не критично, якщо Visual C++ уже стоїть у системі
            log.warning("msvc-runtime не встановлено: %s", exc)
        n = provide_msvc_dlls()
        if n:
            self._send(line=tr("Додано бібліотеки Visual C++ для PyTorch: {n}", n=n))

    # Перший запуск PyTorch на свіжій установці повільний: Python компілює тисячі файлів, а антивірус
    # перевіряє кожен новий файл (torch_cpu.dll — сотні МБ). На слабкому ноутбуці це буває > 5 хв.
    VERIFY_TIMEOUT = 1800
    VERIFY_STAGES = {"torch": (5, N_("Запускаю PyTorch…")), "ffmpeg": (60, N_("Перевіряю ffmpeg…")),
                     "basic-pitch": (65, N_("Запускаю розпізнавання нот…")), "demucs": (90, N_("Запускаю Demucs…")),
                     "done": (100, None)}

    def _run_check(self) -> tuple[int, str, str]:
        """bandsplit_engine check з етапами в UI, «серцебиттям» і скасуванням. → (код, stdout, stderr)."""
        proc = subprocess.Popen(
            [str(env_python()), "-m", "bandsplit_engine", "check"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            env=engine_env(), **no_window(),
        )
        self._proc = proc
        out: list[str] = []
        err: list[str] = []
        stage = {"name": "start", "at": time.monotonic()}

        def read(stream, sink, stages: bool) -> None:
            for raw in stream:
                line = raw.decode("utf-8", "replace").rstrip()
                if stages and line.startswith("@@stage "):
                    name = line[8:].strip()
                    stage.update(name=name, at=time.monotonic())
                    pct, text = self.VERIFY_STAGES.get(name, (None, None))
                    log.info("Перевірка: етап %s (%.0f с)", name, time.monotonic() - started)
                    self._send(pct=pct, line=tr(text) if text else None)
                    continue
                sink.append(line)

        started = time.monotonic()
        readers = [threading.Thread(target=read, args=(proc.stdout, out, False), daemon=True),
                   threading.Thread(target=read, args=(proc.stderr, err, True), daemon=True)]
        for t in readers:
            t.start()
        last_beat = started
        try:
            while proc.poll() is None:
                time.sleep(0.5)
                if self._cancel.is_set():
                    kill_tree(proc)
                    raise InstallCancelled()
                now = time.monotonic()
                if now - started > self.VERIFY_TIMEOUT:
                    kill_tree(proc)
                    log.error("Перевірка не завершилась за %d с (етап %s)", self.VERIFY_TIMEOUT, stage["name"])
                    raise RuntimeError(tr(
                        "Перевірка триває надто довго (зупинилась на: {stage}). Найчастіше це антивірус, який перевіряє або блокує нові файли. Додайте папку {path} у винятки антивіруса й натисніть «Спробувати ще раз».",
                        stage=stage["name"], path=str(paths.runtime_dir())))
                if now - last_beat >= 30:
                    last_beat = now
                    m, s = divmod(int(now - started), 60)
                    self._send(line=tr("Ще перевіряю — {t}. Перший запуск на ноутбуці може тривати кілька хвилин: Windows перевіряє нові файли.",
                                       t=f"{m}:{s:02d}"))
        finally:
            self._proc = None
        for t in readers:
            t.join(timeout=5)
        log.info("Перевірка завершилась за %.0f с", time.monotonic() - started)
        return proc.returncode, "\n".join(out), "\n".join(err)

    def _verify(self) -> None:
        provide_msvc_dlls()
        code, stdout, stderr = self._run_check()
        if code != 0:
            out = stdout + "\n" + stderr
            tail = "\n".join(out.strip().splitlines()[-8:])
            if any(k in out.lower() for k in SAC_MARKERS) or (smart_app_control() == "on" and "dll load failed" in out.lower()):
                raise RuntimeError(tr(SAC_ERROR) + "\n\n" + tail)
            if "Visual C++" in out or "WinError 126" in out:
                msg = tr("PyTorch не запускається: у Windows бракує бібліотек Microsoft Visual C++. Встановіть їх з офіційного сайту Microsoft ({url}), потім натисніть «Спробувати ще раз».", url=VC_REDIST_URL)
                raise RuntimeError(msg + "\n\n" + tail)
            raise RuntimeError(tr("Перевірка компонентів не пройшла:") + "\n" + tail)
        self._check_info = json.loads(stdout.strip().splitlines()[-1])
        if self.gpu.flavor != "cpu" and not self._check_info.get("cuda"):
            self._send(line=tr("Увага: відеокарта недоступна, поділ працюватиме на процесорі (повільніше)."))

    def _fetch_model(self) -> None:
        """Модель Demucs качаємо зараз, а не під час першої пісні: після «Готово» має працювати без інтернету."""
        from .settings import Settings, split_plan

        data = Settings().data
        model = split_plan(data.get("split", "6"), data.get("quality", "good"))["model"]
        if model == "none":  # «без поділу» — модель знадобиться, щойно оберуть поділ
            model = "htdemucs_6s"
        proc = subprocess.run(
            [str(env_python()), "-m", "bandsplit_engine", "fetch", model],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=engine_env(), timeout=1800, **no_window(),
        )
        self._check_cancel()
        if proc.returncode != 0:
            out = (proc.stdout + proc.stderr).strip()
            log.error("Завантаження моделі: %s", out[-2000:])
            text = out.lower()
            if any(k in text for k in ("certificate", "ssl")):
                raise RuntimeError(tr(CERT_ERROR))
            if any(k in text for k in ("urlopen", "getaddrinfo", "connection", "timed out", "http error")):
                raise RuntimeError(tr(NO_INTERNET))
            raise RuntimeError(tr("Не вдалося завантажити модель — перевірте інтернет.") + "\n" + "\n".join(out.splitlines()[-4:]))

    # -- допоміжне --
    def _uv(self, args: list[str]) -> None:
        cmd = [str(uv_exe()), *args]
        log.info("uv: %s", subprocess.list2cmdline(cmd))
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=_uv_env(), **no_window(),
        )
        tail: list[str] = []
        try:
            assert self._proc.stdout is not None
            for raw in self._proc.stdout:
                line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw.decode("utf-8", "replace")).strip()
                if not line:
                    continue
                log.info("uv> %s", line)
                tail.append(line)
                del tail[:-20]
                self._send(line=line)
            code = self._proc.wait()
        finally:
            self._proc = None
        self._check_cancel()
        if code != 0:
            text = "\n".join(tail).lower()
            if any(k in text for k in SAC_MARKERS):
                raise RuntimeError(tr(SAC_ERROR) + "\n\n" + "\n".join(tail[-2:]))
            if any(k in text for k in ("certificate", "unknownissuer", "invalid peer", "tls handshake")):
                raise RuntimeError(tr(CERT_ERROR) + "\n\n" + "\n".join(tail[-3:]))
            if any(k in text for k in ("error sending request", "dns error", "timed out", "connection", "network")):
                raise RuntimeError(tr(NO_INTERNET) + "\n\n" + "\n".join(tail[-3:]))
            if "no space" in text or "os error 112" in text:
                raise RuntimeError(tr("Закінчилось місце на диску. Звільніть місце й натисніть «Спробувати ще раз»."))
            raise RuntimeError(tr("Помилка встановлення:") + "\n" + "\n".join(tail[-8:]))

    def _download_text(self, url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "BandSplit-installer"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read().decode("utf-8", "replace")

    def _download(self, url: str, dest: Path) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": "BandSplit-installer"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                self._check_cancel()
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    self._send(pct=done / total * 100)


def whisper_status(lang: str) -> dict:
    """Чи є вже пакет і модель розпізнавання (щоб чесно сказати, що доведеться завантажити)."""
    name, mb = WHISPER_MODELS["en" if lang == "en" else "multi"]
    pkg = any((env_dir() / "Lib" / "site-packages").glob("openai_whisper-*.dist-info")) if env_dir().is_dir() else False
    model = (models_dir() / "whisper" / name).is_file()
    return {"package": pkg, "model": model, "download_mb": (0 if model else mb) + (0 if pkg else 2)}


def ensure_whisper() -> None:
    """Доставляє пакет Whisper у вже встановлене середовище (кілька МБ; torch уже є)."""
    if whisper_status("en")["package"]:
        return
    if not uv_exe().is_file() or not env_python().is_file():
        raise RuntimeError(tr("Спершу встановіть компоненти програми."))
    cmd = [str(uv_exe()), "pip", "install", "--python", str(env_python()), *WHISPER_PKGS]
    log.info("uv: %s", subprocess.list2cmdline(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=_uv_env(), timeout=900, **no_window())
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr).strip()[-400:]
        log.error("uv whisper: %s", tail)
        low = tail.lower()
        if any(k in low for k in ("certificate", "unknownissuer")):
            raise RuntimeError(tr(CERT_ERROR))
        if any(k in low for k in ("error sending request", "dns error", "timed out", "connection", "network")):
            raise RuntimeError(tr(NO_INTERNET))
        raise RuntimeError(tr("Помилка встановлення:") + "\n" + tail)


def smart_app_control() -> str | None:
    """Стан «Розумного керування програмами» Windows 11: on | eval | off (None — невідомо / немає)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\CI\Policy") as key:
            value, _ = winreg.QueryValueEx(key, "VerifiedAndReputablePolicyState")
        return {0: "off", 1: "on", 2: "eval"}.get(int(value))
    except (OSError, ValueError, ImportError):
        return None


def status() -> dict:
    stamp = read_stamp()
    gpu = detect_gpu()
    return {
        "ready": stamp is not None,
        "info": stamp,
        "gpu": asdict(gpu) | {
            "title": gpu.title, "size": size_text(FLAVOR_DOWNLOAD_GB[gpu.flavor]),
            "cpu_size": size_text(FLAVOR_DOWNLOAD_GB["cpu"]), "disk": size_text(FLAVOR_DISK_GB[gpu.flavor]),
        },
        "home": str(paths.home()),
        "sac": smart_app_control(),
    }


def remove_runtime() -> None:
    """Видаляє встановлені компоненти (моделі й бібліотеку пісень не чіпає)."""
    rt = paths.runtime_dir()
    if rt.is_dir():
        shutil.rmtree(rt)
    cache = paths.home() / "cache"
    if cache.is_dir():
        shutil.rmtree(cache, ignore_errors=True)

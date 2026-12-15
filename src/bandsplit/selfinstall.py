"""Встановлення самої програми: копія exe у %LOCALAPPDATA%\\Programs\\BandSplit, ярлики
на робочому столі й у меню «Пуск», запис у «Програми та компоненти» (без прав адміністратора).

Працює лише в зібраному exe. Для тестів шляхи можна підмінити змінними середовища
BANDSPLIT_INSTALL_DIR, BANDSPLIT_SHORTCUT_DIR і BANDSPLIT_REG_KEY.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, paths
from .procutil import no_window

log = logging.getLogger(__name__)

APP = "BandSplit"
EXE_NAME = "BandSplit.exe"
REPO = "olegmelnyk314/bandsplit"
REG_KEY_DEFAULT = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\BandSplit"


def frozen() -> bool:
    return paths.is_frozen()


def install_dir() -> Path:
    override = os.environ.get("BANDSPLIT_INSTALL_DIR")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / APP


def installed_exe() -> Path:
    return install_dir() / EXE_NAME


def current_exe() -> Path:
    return Path(sys.executable).resolve()


def running_installed() -> bool:
    try:
        return frozen() and current_exe() == installed_exe().resolve()
    except OSError:
        return False


def _reg_key() -> str:
    return os.environ.get("BANDSPLIT_REG_KEY") or REG_KEY_DEFAULT


def _known_folder(csidl: int) -> Path | None:
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0:
            return Path(buf.value)
    except (AttributeError, OSError):
        pass
    return None


def shortcut_paths() -> dict[str, Path]:
    override = os.environ.get("BANDSPLIT_SHORTCUT_DIR")
    if override:
        return {"desktop": Path(override) / "Desktop" / f"{APP}.lnk", "start": Path(override) / "Start" / f"{APP}.lnk"}
    out = {}
    desktop = _known_folder(0x10)  # CSIDL_DESKTOPDIRECTORY (враховує OneDrive)
    programs = _known_folder(0x02)  # CSIDL_PROGRAMS — меню «Пуск» поточного користувача
    if desktop:
        out["desktop"] = desktop / f"{APP}.lnk"
    if programs:
        out["start"] = programs / f"{APP}.lnk"
    return out


def create_shortcut(lnk: Path, target: Path, description: str) -> None:
    """Ярлик через WScript.Shell (є в кожній Windows). Шляхи йдуть змінними середовища — без проблем з лапками."""
    lnk.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SD_LNK);"
        "$s.TargetPath = $env:SD_TARGET; $s.WorkingDirectory = $env:SD_DIR;"
        "$s.IconLocation = $env:SD_TARGET + ',0'; $s.Description = $env:SD_DESC; $s.Save()"
    )
    env = os.environ.copy()
    env.update(SD_LNK=str(lnk), SD_TARGET=str(target), SD_DIR=str(target.parent), SD_DESC=description)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, env=env, timeout=60, **no_window(),
    )
    if proc.returncode != 0 or not lnk.exists():
        raise OSError(f"shortcut failed: {proc.stderr.strip()[-300:]}")


def register(exe: Path, version: str = __version__) -> None:
    import winreg

    size_kb = int(exe.stat().st_size / 1024) if exe.exists() else 0
    values = {
        "DisplayName": APP,
        "DisplayVersion": version,
        "DisplayIcon": f'"{exe}",0',
        "Publisher": "olegmelnyk314",
        "InstallLocation": str(exe.parent),
        "UninstallString": f'"{exe}" --uninstall',
        "URLInfoAbout": f"https://github.com/{REPO}",
        "HelpLink": f"https://github.com/{REPO}/issues",
    }
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _reg_key()) as key:
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", size_kb)):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


def installed_version() -> str | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _reg_key()) as key:
            return str(winreg.QueryValueEx(key, "DisplayVersion")[0])
    except OSError:
        return None


def is_installed() -> bool:
    return installed_exe().is_file() and installed_version() is not None


def parse_version(text: str | None) -> tuple[int, ...]:
    parts = []
    for chunk in (text or "").strip().lstrip("vV").split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def place_exe(src: Path, dst: Path) -> None:
    """Кладе src на місце dst. Запущений exe не можна перезаписати, але можна перейменувати —
    тож старий файл відсуваємо в *.old.exe (приберемо при наступному запуску)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() == dst.resolve() if dst.exists() else False:
        return
    tmp = dst.with_name(dst.stem + ".new.exe")
    shutil.copy2(src, tmp)
    if dst.exists():
        old = dst.with_name(dst.stem + ".old.exe")
        try:
            old.unlink(missing_ok=True)
        except OSError:
            old = dst.with_name(f"{dst.stem}.old-{os.getpid()}.exe")
        os.replace(dst, old)
    os.replace(tmp, dst)


def cleanup_old() -> None:
    for folder in {install_dir(), current_exe().parent} if frozen() else {install_dir()}:
        if folder.is_dir():
            for f in folder.glob("BandSplit.old*.exe"):
                try:
                    f.unlink()
                except OSError:
                    pass


def cleanup_stale_bundles(temp: Path | None = None) -> int:
    """Прибирає тимчасові папки _MEI… від минулих запусків BandSplit, які не змогли видалитись
    (так буває після оновлення зі старих версій). Чужі папки й ті, що зараз використовуються, не чіпає.
    Повертає, скільки папок прибрано."""
    temp = Path(temp or os.environ.get("TEMP") or os.environ.get("TMP") or "")
    if not temp.is_dir():
        return 0
    own = Path(getattr(sys, "_MEIPASS", "") or ".").resolve()
    removed = 0
    for d in temp.glob("_MEI*"):
        try:
            # свіжі папки не чіпаємо: їх, можливо, саме зараз видаляє копія, що закривається
            if not d.is_dir() or d.resolve() == own or time.time() - d.stat().st_mtime < 600:
                continue
            # наша збірка: pywebview + pythonnet + Python 3.13 (або мітка BandSplit)
            ours = (d / "bandsplit_build.txt").is_file() or all(
                (d / n).exists() for n in ("webview", "pythonnet", "clr_loader", "python313.dll"))
            if not ours:
                continue
            # якщо Python ще працює з цієї папки, python313.dll не видалиться — тоді не чіпаємо зовсім
            dll = d / "python313.dll"
            if dll.exists():
                dll.unlink()
            shutil.rmtree(d)
            removed += 1
        except OSError:
            continue
    if removed:
        log.info("Прибрано залишки тимчасових папок: %d", removed)
    return removed


def install(desktop: bool = True) -> Path:
    """Копіює exe і робить ярлики. Повертає шлях встановленого exe."""
    if not frozen():
        raise RuntimeError("dev mode: self-install is only for the built exe")
    exe = installed_exe()
    place_exe(current_exe(), exe)
    links = shortcut_paths()
    for kind, lnk in links.items():
        if kind == "desktop" and not desktop:
            continue
        try:
            create_shortcut(lnk, exe, "BandSplit")
        except OSError as exc:
            log.warning("Ярлик %s не створено: %s", lnk, exc)
    register(exe)
    log.info("Програму встановлено: %s", exe)
    return exe


def child_env() -> dict[str, str]:
    """Середовище для запуску ІНШОЇ копії BandSplit.exe з цієї.

    Програма — «один файл» PyInstaller: при старті розпаковується в тимчасову папку _MEI…
    і пише її в службові змінні (_PYI_*, _MEIPASS2). Якщо нова копія їх успадкує, вона вирішить,
    що вже розпакована, і шукатиме бібліотеки в папці СТАРОЇ копії — а та її видаляє при виході.
    Звідси «Cannot find Microsoft.Web.WebView2.Core.dll» після оновлення."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI", "_MEI"))}
    env.pop("BANDSPLIT_RELAUNCHED", None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # офіційний спосіб PyInstaller ≥ 6.10
    mei = getattr(sys, "_MEIPASS", None)
    if mei and env.get("PATH"):
        env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not p.startswith(mei))
    return env


def launch(exe: Path, *args: str) -> None:
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), *args], creationflags=flags, close_fds=True, cwd=str(exe.parent), env=child_env())


def handoff_on_start() -> bool:
    """Запуск не зі встановленої копії (наприклад, зі «Завантажень»).
    True — керування передано встановленій копії, цей процес має завершитись."""
    if not frozen() or running_installed() or not is_installed():
        return False
    mine, theirs = parse_version(__version__), parse_version(installed_version())
    try:
        if mine > theirs:  # завантажили новішу версію вручну — це теж оновлення
            place_exe(current_exe(), installed_exe())
            register(installed_exe())
        launch(installed_exe(), *sys.argv[1:])
        return True
    except OSError as exc:
        log.warning("Не вдалося передати запуск встановленій копії: %s", exc)
        return False


def uninstall() -> None:
    """Прибирає ярлики, запис у реєстрі, компоненти й саму програму.
    Бібліотеку пісень, налаштування й журнали не чіпає (знадобляться, якщо поставити знову)."""
    import winreg

    for lnk in shortcut_paths().values():
        try:
            lnk.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _reg_key())
    except OSError:
        pass
    home = paths.home()
    for name in ("runtime", "models", "cache", "jobs", "updates", "webview"):
        shutil.rmtree(home / name, ignore_errors=True)
    folder = install_dir()
    if folder.is_dir():
        # exe ще працює — видаляємо папку окремим процесом через кілька секунд
        # рядком, а не списком: інакше Python екранує лапки як \" і cmd не розуміє шлях
        # пробуємо ~1.5 хв: поки відкрите вікно «BandSplit видалено», exe ще зайнятий
        cmd = (f'cmd /c for /l %i in (1,1,45) do (ping -n 3 127.0.0.1 >nul & rmdir /s /q "{folder}" 2>nul'
               f' & if not exist "{folder}" exit)')
        # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP; без DETACHED_PROCESS — з ним cmd одразу виходить з кодом 1
        subprocess.Popen(cmd, creationflags=0x08000000 | 0x00000200, close_fds=True,
                         cwd=os.environ.get("SystemRoot", "C:\\Windows"))

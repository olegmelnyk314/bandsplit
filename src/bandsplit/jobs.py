"""Черга обробки: по одній пісні за раз у окремому процесі рушія."""
from __future__ import annotations

import itertools
import json
import logging
import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import library, lyrics, paths, runtime
from .i18n import tr
from .procutil import kill_tree, no_window

log = logging.getLogger(__name__)

AUDIO_EXTENSIONS = (
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif",
    ".wv", ".ape", ".mp4", ".mkv", ".webm", ".mov",
)
PREFIX = "@@SD "
_DOWNLOAD = re.compile(r"(\d{1,3})%\|.*?([\d.]+[kMG]?i?B?)/([\d.]+[kMG]?i?B?)")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass
class Job:
    id: int
    input: str
    title: str
    options: dict
    status: str = "queued"  # queued | running | done | error | cancelled
    stage: str = ""
    stage_title: str = ""
    stages: list = field(default_factory=list)
    stage_index: int = 0
    pct: float = 0.0
    overall: float = 0.0
    eta: int | None = None
    detail: str = ""
    error: str = ""
    song_id: str = ""
    started: float = 0.0
    finished: float = 0.0


class JobQueue:
    def __init__(self, library_dir: Callable[[], Path], emit: Callable[[dict], None]) -> None:
        self.library_dir = library_dir
        self.emit = emit
        self.jobs: list[Job] = []
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._current: tuple[Job, subprocess.Popen] | None = None
        self._cancelled: set[int] = set()
        threading.Thread(target=self._loop, name="job-queue", daemon=True).start()

    # ---------------------------------------------------------------- API ---
    def add(self, files: list[str], options: dict) -> list[dict]:
        added = []
        with self._lock:
            for f in files:
                p = Path(f)
                if not p.is_file():
                    continue
                job = Job(next(self._ids), str(p), p.stem, dict(options))
                job.options["tags"] = lyrics.read_tags(p)  # виконавець і назва — для пошуку тексту
                if p.suffix.lower() not in AUDIO_EXTENSIONS:
                    job.status, job.error = "error", tr("Формат {ext} не підтримується", ext=p.suffix or tr("(без розширення)"))
                self.jobs.append(job)
                added.append(asdict(job))
        self._wake.set()
        self._changed()
        return added

    def cancel(self, job_id: int) -> None:
        with self._lock:
            job = self._find(job_id)
            if job is None:
                return
            if job.status == "queued":
                job.status = "cancelled"
            elif job.status == "running":
                self._cancelled.add(job_id)
                if self._current and self._current[0].id == job_id:
                    kill_tree(self._current[1])
        self._changed()

    def clear_finished(self) -> None:
        with self._lock:
            self.jobs = [j for j in self.jobs if j.status in ("queued", "running")]
        self._changed()

    DONE_TTL = 60.0  # готові пісні вже в бібліотеці — з «Обробки» прибираємо через хвилину

    def snapshot(self) -> list[dict]:
        now = time.time()
        with self._lock:
            self.jobs = [j for j in self.jobs
                         if not (j.status in ("done", "cancelled") and j.finished and now - j.finished > self.DONE_TTL)]
            return [asdict(j) for j in self.jobs]

    def has_finished(self) -> bool:
        with self._lock:
            return any(j.status in ("done", "cancelled") for j in self.jobs)

    def forget_song(self, song_id: str) -> None:
        """Пісню видалили — її завершене завдання в «Обробці» більше нічого не відкриє."""
        with self._lock:
            self.jobs = [j for j in self.jobs if not (j.song_id == song_id and j.status not in ("queued", "running"))]
        self._changed()

    def busy(self) -> bool:
        with self._lock:
            return any(j.status in ("queued", "running") for j in self.jobs)

    def shutdown(self) -> None:
        with self._lock:
            for j in self.jobs:
                if j.status == "queued":
                    j.status = "cancelled"
            cur = self._current
        if cur:
            self._cancelled.add(cur[0].id)
            kill_tree(cur[1])
            # дочекатися, поки робочий потік прибере недороблену папку пісні, інакше процес
            # завершиться раніше й у бібліотеці лишиться «сміття» на сотні МБ
            self._idle.wait(10)

    # ------------------------------------------------------------- worker ---
    def _find(self, job_id: int) -> Job | None:
        return next((j for j in self.jobs if j.id == job_id), None)

    def _changed(self) -> None:
        self.emit({"type": "queue"})

    def _next(self) -> Job | None:
        with self._lock:
            return next((j for j in self.jobs if j.status == "queued"), None)

    def _loop(self) -> None:
        while True:
            job = self._next()
            if job is None:
                self._wake.wait()
                self._wake.clear()
                continue
            self._idle.clear()
            try:
                self._run(job)
            except Exception as exc:  # noqa: BLE001
                log.exception("Збій обробки %s", job.input)
                job.status, job.error = "error", tr("Внутрішня помилка: {err}", err=exc)
            finally:
                self._idle.set()
            job.finished = time.time()
            self._changed()
            if job.status == "done":
                self.emit({"type": "library"})
                self.emit({"type": "job_done", "song_id": job.song_id, "title": job.title})

    def _run(self, job: Job) -> None:
        if runtime.read_stamp() is None:
            job.status, job.error = "error", tr("Компоненти не встановлено.")
            return
        lib = self.library_dir()
        song_dir = library.new_song_dir(lib, job.title)  # завжди нова папка — її безпечно прибрати при збої
        jobs_dir = paths.home() / "jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        job_file = jobs_dir / f"job-{job.id}-{int(time.time())}.json"
        job_file.write_text(json.dumps({
            "input": job.input, "song_dir": str(song_dir), "title": job.title,
            "model": job.options.get("model", "htdemucs_6s"),
            **{k: job.options[k] for k in ("shifts", "refine_bass", "two_stems", "split", "quality") if k in job.options},
            "device": job.options.get("device", "auto"),
            "features": job.options.get("features", {}),
            "artist": job.options.get("tags", {}).get("artist", ""),
            "track": job.options.get("tags", {}).get("track", ""),
        }, ensure_ascii=False), encoding="utf-8")

        job.status, job.started = "running", time.time()
        job.detail = tr("Запуск…")
        self._changed()
        log.info("Обробка: %s → %s", job.input, song_dir)

        proc = subprocess.Popen(
            [str(runtime.env_python()), "-m", "bandsplit_engine", "run", str(job_file)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=runtime.engine_env(), **no_window(),
        )
        with self._lock:
            self._current = (job, proc)
        tail: list[str] = []
        done = False
        try:
            for line in _lines(proc):
                if line.startswith(PREFIX):
                    try:
                        ev = json.loads(line[len(PREFIX):])
                    except ValueError:
                        continue
                    done |= self._apply(job, ev)
                    continue
                text = _ANSI.sub("", line).strip()
                if not text:
                    continue
                m = _DOWNLOAD.search(text)
                if m and "B/s" in text:
                    job.detail = tr("Завантаження моделі: {pct}% ({done} з {total})", pct=m.group(1), done=m.group(2), total=m.group(3))
                    self._changed()
                    continue
                log.info("engine> %s", text)
                tail.append(text)
                del tail[:-30]
            code = proc.wait()
        finally:
            with self._lock:
                self._current = None
            job_file.unlink(missing_ok=True)

        if job.id in self._cancelled:
            job.status = "cancelled"
            self._cancelled.discard(job.id)
        elif done and code == 0:
            job.status, job.song_id, job.overall = "done", song_dir.name, 100.0
        else:
            job.status = "error"
            if not job.error:
                job.error = _explain(tail) or tr("Обробка завершилась з помилкою (код {code})", code=code)
        if job.status != "done" and song_dir.exists():
            shutil.rmtree(song_dir, ignore_errors=True)
        if job.status == "error":
            log.error("Помилка: %s\n%s", job.error, "\n".join(tail[-10:]))

    def _apply(self, job: Job, ev: dict) -> bool:
        kind = ev.get("type")
        if kind == "stage":
            job.stage, job.stage_title = ev["stage"], ev["title"]
            job.stages, job.stage_index = ev.get("stages", []), ev.get("index", 0)
            job.pct, job.overall, job.eta = 0.0, ev.get("overall", job.overall), None
            job.detail = ev.get("detail") or ""
        elif kind == "progress":
            job.pct = ev.get("pct", job.pct)
            job.overall = max(job.overall, ev.get("overall", job.overall))
            job.eta = ev.get("eta")
            if ev.get("detail"):
                job.detail = ev["detail"]
        elif kind == "log":
            log.info("engine: %s", ev.get("message"))
            return False
        elif kind == "error":
            job.error = _explain([ev.get("message") or ""]) or tr("Невідома помилка")
            log.error("engine error: %s\n%s", job.error, ev.get("trace", ""))
        elif kind == "done":
            self._changed()
            return True
        self._changed()
        return False


def _lines(proc: subprocess.Popen):
    """Рядки виводу; tqdm оновлює рядок через \\r, тож ділимо і по ньому."""
    buf = b""
    assert proc.stdout is not None
    while True:
        chunk = proc.stdout.read1(65536)
        if not chunk:
            break
        buf += chunk
        parts = re.split(rb"[\r\n]+", buf)
        buf = parts.pop()
        for p in parts:
            if p:
                yield p.decode("utf-8", "replace")
    if buf:
        yield buf.decode("utf-8", "replace")


def _explain(tail: list[str]) -> str:
    """Сирі тексти помилок torch/мережі/Windows → зрозуміле людині повідомлення."""
    text = "\n".join(tail).lower()
    if "out of memory" in text or "cublas_status_alloc_failed" in text:
        if "cuda" in text or "gpu" in text or "cublas" in text:
            return tr("Не вистачило пам'яті відеокарти. Спробуйте режим «Процесор» у налаштуваннях.")
        return tr("Не вистачило оперативної пам'яті. Закрийте інші програми або оберіть коротший трек.")
    if ("unable to allocate" in text or "memoryerror" in text):
        return tr("Не вистачило оперативної пам'яті. Закрийте інші програми або оберіть коротший трек.")
    if "certificate" in text or "ssl" in text:
        return tr("Антивірус або мережа блокує завантаження (помилка сертифіката). Тимчасово вимкніть перевірку HTTPS в антивірусі й спробуйте ще раз.")
    if any(k in text for k in ("urlopen error", "getaddrinfo", "connection", "timed out", "name resolution")):
        return tr("Не вдалося завантажити модель — перевірте інтернет.")
    if "no space left" in text or "errno 28" in text:
        return tr("Закінчилось місце на диску. Звільніть місце й натисніть «Спробувати ще раз».")
    return tail[-1] if tail else ""


def run_sheet(job: dict, on_progress=None) -> dict:
    """Синхронно рахує акорди / будує лист «текст + акорди» (викликати не з UI-потоку).
    on_progress(stage, pct) — для розпізнавання слів (завантаження моделі й сам розбір довгі)."""
    return _run_engine("sheet", job, 3600 if job.get("asr") else 900, on_progress,
                       tr("Не вдалося розпізнати акорди:"))


def run_extras(job: dict, on_progress=None) -> dict:
    """Доробити розібрану пісню: ноти, таби, REAPER (рушій «extras»)."""
    return _run_engine("extras", job, 3600, on_progress, tr("Не вдалося доробити:"))


def _run_engine(cmd: str, job: dict, timeout: float, on_progress, fail_text: str) -> dict:
    jobs_dir = paths.home() / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    job_file = jobs_dir / f"{cmd}-{int(time.time() * 1000)}.json"
    job_file.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    out: list[str] = []
    proc = subprocess.Popen(
        [str(runtime.env_python()), "-m", "bandsplit_engine", cmd, str(job_file)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", env=runtime.engine_env(), **no_window(),
    )
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    result = None
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\n")
            out.append(line)
            del out[:-200]
            if not line.startswith(PREFIX):
                continue
            try:
                ev = json.loads(line[len(PREFIX):])
            except ValueError:
                continue
            if ev.get("type") == "error":
                raise RuntimeError(_explain([ev.get("message") or ""]) or ev.get("message"))
            if ev.get("type") == "progress" and on_progress:
                on_progress(ev.get("stage"), ev.get("pct"), ev.get("detail") or "") if cmd == "extras" \
                    else on_progress(ev.get("stage"), ev.get("pct"))
            if ev.get("type") == "done":
                result = ev
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        job_file.unlink(missing_ok=True)
    if result is not None:
        return result
    raise RuntimeError(fail_text + " " + "\n".join(out).strip()[-300:])


def run_mix(song_dir: Path, gains: dict[str, float], out: Path, opts: dict | None = None) -> str:
    """Синхронно зводить доріжки (викликати не з UI-потоку). Повертає шлях або кидає помилку."""
    jobs_dir = paths.home() / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    job_file = jobs_dir / f"mix-{int(time.time() * 1000)}.json"
    job_file.write_text(json.dumps({"song_dir": str(song_dir), "gains": gains, "out": str(out), **(opts or {})},
                                   ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.run(
            [str(runtime.env_python()), "-m", "bandsplit_engine", "mix", str(job_file)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=runtime.engine_env(), timeout=600, **no_window(),
        )
    finally:
        job_file.unlink(missing_ok=True)
    for line in proc.stdout.splitlines():
        if line.startswith(PREFIX):
            ev = json.loads(line[len(PREFIX):])
            if ev.get("type") == "error":
                raise RuntimeError(ev.get("message"))
            if ev.get("type") == "done":
                return ev["out"]
    raise RuntimeError(tr("Зведення не вдалося:") + " " + (proc.stdout + proc.stderr).strip()[-300:])

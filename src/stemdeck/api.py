"""Методи, які інтерфейс викликає через window.pywebview.api.*

Усі публічні методи повертають JSON-сумісні дані. Довгі операції йдуть у фонових потоках,
а інтерфейс забирає новини через poll().
"""
from __future__ import annotations

import collections
import logging
import threading
import webbrowser
from pathlib import Path

from . import __version__, jobs, library, paths, runtime
from .procutil import move_to_recycle_bin, open_path, reveal
from .settings import Settings

log = logging.getLogger(__name__)

FILE_TYPES = (
    "Аудіо та відео (*.mp3;*.wav;*.flac;*.m4a;*.aac;*.ogg;*.opus;*.wma;*.aiff;*.aif;*.wv;*.ape;*.mp4;*.mkv;*.webm;*.mov)",
    "Усі файли (*.*)",
)


def _result(fn):
    """Обгортка: помилку повертаємо інтерфейсу як {"error": "..."} замість винятку."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            log.exception("API %s", fn.__name__)
            return {"error": str(exc) or exc.__class__.__name__}
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


class Api:
    def __init__(self, settings: Settings, media_base: str) -> None:
        self._settings = settings
        self._media_base = media_base
        self._window = None
        self._events: collections.deque = collections.deque(maxlen=500)
        self._events_lock = threading.Lock()
        self._install: runtime.Installer | None = None
        self._install_state: dict = {"running": False}
        self._queue = jobs.JobQueue(lambda: self._settings.library, self._push)

    # ------------------------------------------------------------ службове ---
    def _push(self, ev: dict) -> None:
        with self._events_lock:
            self._events.append(ev)

    def _attach(self, window) -> None:
        self._window = window

    def _shutdown(self) -> None:
        self._queue.shutdown()
        if self._install:
            self._install.cancel()

    def _dropped(self, files: list[str]) -> None:
        self._push({"type": "dropped", "files": files})

    # ------------------------------------------------------------ загальне ---
    @_result
    def init(self) -> dict:
        log.info("Інтерфейс підключився (вікно: %s)", "так" if self._window else "режим розробки")
        return {
            "version": __version__,
            "runtime": runtime.status(),
            "install": self._install_state,
            "settings": self._settings.public(),
            "library": library.list_songs(self._settings.library),
            "queue": self._queue.snapshot(),
            "media_base": self._media_base,
            "logs": str(paths.logs_dir()),
        }

    @_result
    def poll(self) -> dict:
        with self._events_lock:
            events = list(self._events)
            self._events.clear()
        out: dict = {"events": events}
        kinds = {e.get("type") for e in events}
        if "queue" in kinds or self._queue.busy():
            out["queue"] = self._queue.snapshot()
        if "library" in kinds:
            out["library"] = library.list_songs(self._settings.library)
        if self._install_state.get("running") or "install" in kinds:
            out["install"] = self._install_state
        return out

    @_result
    def open_url(self, url: str) -> bool:
        if url.startswith("https://"):
            webbrowser.open(url)
        return True

    @_result
    def open_logs(self) -> bool:
        open_path(paths.logs_dir())
        return True

    # --------------------------------------------------------- компоненти ---
    @_result
    def runtime_status(self) -> dict:
        return runtime.status()

    @_result
    def runtime_install(self, force_cpu: bool = False) -> dict:
        if self._install_state.get("running"):
            return self._install_state
        self._install_state = {"running": True, "step": 0, "total": 6, "label": "Підготовка…", "lines": [], "error": None}

        def emit(ev: dict) -> None:
            st = self._install_state
            st.update({k: ev[k] for k in ("step", "total", "label") if ev.get(k) is not None})
            if ev.get("pct") is not None:
                st["pct"] = ev["pct"]
            if ev.get("overall") is not None:
                st["overall"] = ev["overall"]
            if ev.get("line"):
                st["lines"] = (st.get("lines", []) + [ev["line"]])[-200:]
            self._push({"type": "install"})

        def work() -> None:
            self._install = runtime.Installer(emit, force_cpu=force_cpu)
            try:
                info = self._install.run()
                self._install_state.update(running=False, done=True, info=info)
            except runtime.InstallCancelled:
                self._install_state.update(running=False, error="Встановлення скасовано.")
            except Exception as exc:  # noqa: BLE001
                log.exception("Встановлення компонентів")
                self._install_state.update(running=False, error=str(exc))
            finally:
                self._install = None
                self._push({"type": "install"})
                self._push({"type": "runtime"})

        threading.Thread(target=work, name="installer", daemon=True).start()
        return self._install_state

    @_result
    def runtime_cancel(self) -> bool:
        if self._install:
            self._install.cancel()
        return True

    @_result
    def runtime_remove(self) -> dict:
        if self._queue.busy():
            raise RuntimeError("Зачекайте завершення обробки.")
        runtime.remove_runtime()
        return runtime.status()

    # ------------------------------------------------------------- черга ---
    @_result
    def pick_files(self) -> list[str]:
        result = self._window.create_file_dialog(allow_multiple=True, file_types=FILE_TYPES)
        return list(result or [])

    @_result
    def add_files(self, files: list[str], options: dict | None = None) -> list[dict]:
        s = self._settings.data
        opts = {
            "model": (options or {}).get("model", s["model"]),
            "device": (options or {}).get("device", s["device"]),
            "features": {**s["features"], **((options or {}).get("features") or {})},
        }
        return self._queue.add(files, opts)

    @_result
    def cancel_job(self, job_id: int) -> bool:
        self._queue.cancel(int(job_id))
        return True

    @_result
    def clear_finished(self) -> bool:
        self._queue.clear_finished()
        return True

    # ----------------------------------------------------------- бібліотека ---
    @_result
    def list_library(self) -> list[dict]:
        return library.list_songs(self._settings.library)

    @_result
    def get_song(self, song_id: str) -> dict:
        data = library.load_song(self._settings.library, song_id)
        data["media"] = f"{self._media_base}/lib/{song_id}/"
        return data

    @_result
    def reveal(self, song_id: str, rel: str = "") -> bool:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve() if rel else d
        if d.resolve() not in target.parents and target != d.resolve():
            raise ValueError("Шлях поза папкою пісні")
        reveal(target)
        return True

    @_result
    def open_file(self, song_id: str, rel: str) -> bool:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve()
        if d.resolve() not in target.parents or not target.is_file():
            raise ValueError("Файл не знайдено")
        open_path(target)
        return True

    @_result
    def read_text(self, song_id: str, rel: str) -> str:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve()
        if d.resolve() not in target.parents or target.suffix.lower() != ".txt":
            raise ValueError("Файл недоступний")
        return target.read_text(encoding="utf-8-sig")

    @_result
    def delete_song(self, song_id: str) -> list[dict]:
        d = library.song_dir(self._settings.library, song_id)
        move_to_recycle_bin(d)
        self._push({"type": "library"})
        return library.list_songs(self._settings.library)

    @_result
    def export_mix(self, song_id: str, gains: dict, label: str, fmt: str = "mp3") -> dict:
        """Зводить доріжки з указаною гучністю у файл у папці «Мікси» пісні (у фоні)."""
        d = library.song_dir(self._settings.library, song_id)
        fmt = fmt if fmt in ("mp3", "wav", "flac") else "mp3"
        title = library.load_song(self._settings.library, song_id)["project"]["title"]
        name = library.safe_title(f"{title} — {label}") + f".{fmt}"
        out = d / "Мікси" / name
        clean = {str(k): float(v) for k, v in gains.items() if float(v) > 0}

        def work() -> None:
            try:
                path = jobs.run_mix(d, clean, out)
                self._push({"type": "mix_done", "song_id": song_id, "path": path, "name": name})
            except Exception as exc:  # noqa: BLE001
                log.exception("Зведення")
                self._push({"type": "mix_error", "error": str(exc)})

        threading.Thread(target=work, name="mix", daemon=True).start()
        return {"started": True, "name": name}

    @_result
    def reveal_path(self, path: str) -> bool:
        p = Path(path)
        lib = self._settings.library.resolve()
        if lib not in p.resolve().parents:
            raise ValueError("Шлях поза бібліотекою")
        reveal(p)
        return True

    # ------------------------------------------------------- налаштування ---
    @_result
    def save_settings(self, data: dict) -> dict:
        out = self._settings.update(data)
        self._push({"type": "library"})
        return out

    @_result
    def pick_library_dir(self) -> str | None:
        import webview

        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(self._settings.library))
        return result[0] if result else None

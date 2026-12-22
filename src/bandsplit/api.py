"""Методи, які інтерфейс викликає через window.pywebview.api.*

Усі публічні методи повертають JSON-сумісні дані. Довгі операції йдуть у фонових потоках,
а інтерфейс забирає новини через poll().
"""
from __future__ import annotations

import collections
import json
import logging
import os
import threading
import webbrowser
from pathlib import Path

from . import __version__, bugreport, i18n, jobs, library, lyrics, paths, runtime, selfinstall, updater
from .i18n import tr
from .procutil import move_to_recycle_bin, open_path, reveal
from .settings import Settings, split_plan

log = logging.getLogger(__name__)

AUDIO_PATTERN = "*.mp3;*.wav;*.flac;*.m4a;*.aac;*.ogg;*.opus;*.wma;*.aiff;*.aif;*.wv;*.ape;*.mp4;*.mkv;*.webm;*.mov"


# Що можна відкривати подвійним кліком із папки пісні. Папки пісень пересилають одне одному,
# тож project.json — чужі дані: жодних .exe/.bat/.lnk, лише наші типи файлів.
OPENABLE = {".rpp", ".mid", ".midi", ".txt", ".wav", ".flac", ".mp3", ".m4a", ".ogg"}
MIX_DIRS = ("Мікси", "Миксы", "Mixes")


def file_types() -> tuple[str, ...]:
    return (f"{tr('Аудіо та відео')} ({AUDIO_PATTERN})", f"{tr('Усі файли')} (*.*)")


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


def _mix_opts(opts) -> dict:
    """Перевірені параметри фрагмента / темпу / тону для експорту."""
    o = opts if isinstance(opts, dict) else {}

    def num(k, lo, hi):
        try:
            v = float(o.get(k))
        except (TypeError, ValueError):
            return None
        return min(hi, max(lo, v)) if v == v else None

    out = {"start": num("start", 0, 86400), "end": num("end", 0, 86400),
           "rate": num("rate", 0.4, 1.5) or 1.0, "semitones": int(num("semitones", -12, 12) or 0)}
    edit = library.clean_edit(o.get("edit"))
    if edit["cuts"]:
        out["edit"] = edit
    if out["start"] is not None and out["end"] is not None and out["end"] - out["start"] < 0.2:
        raise ValueError(tr("Фрагмент закороткий — виберіть хоча б пів секунди."))
    return out


def _mix_suffix(o: dict) -> str:
    def ts(t):
        m, s = divmod(int(round(t)), 60)
        return f"{m}'{s:02d}"  # двокрапки в назвах файлів Windows не дозволяє

    parts = []
    if o["start"] is not None or o["end"] is not None:
        parts.append(f"{ts(o['start'] or 0)}–{ts(o['end']) if o['end'] is not None else tr('кінець')}")
    if abs(o["rate"] - 1) > 1e-3:
        parts.append(f"{round(o['rate'] * 100)}%")
    if o["semitones"]:
        parts.append(f"{o['semitones']:+d}")
    if o.get("edit"):
        parts.append(tr("з правками"))
    return f" ({', '.join(parts)})" if parts else ""


class Api:
    def __init__(self, settings: Settings, media_base: str) -> None:
        self._settings = settings
        self._media_base = media_base
        self._window = None
        self._events: collections.deque = collections.deque(maxlen=500)
        self._events_lock = threading.Lock()
        self._install: runtime.Installer | None = None
        self._install_state: dict = {"running": False}
        self._queue = jobs.JobQueue(lambda: self._settings.library, self._on_queue_event)
        self._mixes = 0
        self._sheets: set[str] = set()
        self._status_cache: tuple[float, dict] | None = None
        self._updater = updater.Updater(self._push, lambda: bool(self._settings.data.get("check_updates", True)))

    # ------------------------------------------------------------ службове ---
    def _push(self, ev: dict) -> None:
        with self._events_lock:
            self._events.append(ev)

    def _on_queue_event(self, ev: dict) -> None:
        self._push(ev)
        if ev.get("type") == "job_done":
            threading.Thread(target=self._enforce_limit, args=({ev.get("song_id") or ""},), daemon=True).start()

    def _enforce_limit(self, keep: set[str]) -> None:
        """Бібліотека більша за ліміт — найдавніше відкриті пісні в Кошик (звідти можна відновити)."""
        limit = int(self._settings.data.get("library_limit_gb") or 0) * 1024**3
        if limit <= 0:
            return
        lib = self._settings.library
        keep = set(keep) | {j["song_id"] for j in self._queue.snapshot() if j.get("song_id")}
        removed = []
        for s in library.over_limit(lib, limit, keep):
            try:
                move_to_recycle_bin(lib / s["id"])
                self._queue.forget_song(s["id"])
                removed.append(s["title"])
            except OSError as exc:
                log.warning("Автоочищення: %s — %s", s["id"], exc)
        if removed:
            log.info("Автоочищення бібліотеки: у Кошик %d пісень", len(removed))
            self._push({"type": "library"})
            self._push({"type": "library_cleaned", "titles": removed, "limit_gb": limit // 1024**3})

    def _attach(self, window) -> None:
        self._window = window

    def _shutdown(self) -> None:
        self._queue.shutdown()
        if self._install:
            self._install.cancel()

    def busy(self) -> bool:
        """Чи йде зараз щось, що не можна обірвати (обробка, експорт міксу, встановлення)."""
        return self._queue.busy() or self._mixes > 0 or bool(self._sheets) or bool(self._install_state.get("running"))

    def _status_cached(self) -> dict:
        """runtime.status() запускає nvidia-smi — для звіту про помилку досить раз на хвилину."""
        import time

        now = time.monotonic()
        if self._status_cache is None or now - self._status_cache[0] > 60:
            self._status_cache = (now, runtime.status())
        return self._status_cache[1]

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
            "app": self._app_info(),
            "update": self._updater.state,
            "repo": selfinstall.REPO,
        }

    def _app_info(self) -> dict:
        return {
            "frozen": selfinstall.frozen(),
            "installed": selfinstall.is_installed(),
            "running_installed": selfinstall.running_installed(),
            "install_dir": str(selfinstall.install_dir()),
        }

    @_result
    def poll(self) -> dict:
        with self._events_lock:
            events = list(self._events)
            self._events.clear()
        out: dict = {"events": events}
        kinds = {e.get("type") for e in events}
        if "queue" in kinds or self._queue.busy() or self._queue.has_finished():
            out["queue"] = self._queue.snapshot()
        if "library" in kinds:
            out["library"] = library.list_songs(self._settings.library)
        if self._install_state.get("running") or "install" in kinds:
            out["install"] = self._install_state
        if "update" in kinds:
            out["update"] = self._updater.state
        return out

    @_result
    def open_url(self, url: str) -> bool:
        if url.startswith("https://"):
            webbrowser.open(url)
        return True

    @_result
    def open_app_control(self) -> bool:
        """«Безпека Windows → Керування програмами та браузером» (там Smart App Control)."""
        try:
            os.startfile("windowsdefender://appbrowser/")  # noqa: S606 — фіксована адреса, не ввід користувача
        except OSError:
            os.startfile("windowsdefender:")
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
    def runtime_install(self, force_cpu: bool = False, desktop: bool = True) -> dict:
        if self._install_state.get("running"):
            return self._install_state
        self._install_state = {"running": True, "step": 0, "total": 7, "label": tr("Підготовка…"), "lines": [], "error": None}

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
            # 1) сама програма: копія + ярлики (лише для exe, запущеного не зі встановленої копії)
            if selfinstall.frozen() and not selfinstall.running_installed():
                try:
                    exe = selfinstall.install(desktop=desktop)
                    emit({"line": tr("Програму встановлено: {path}", path=str(exe))})
                except Exception as exc:  # noqa: BLE001 — ярлики не критичні, компоненти важливіші
                    log.exception("Встановлення програми")
                    emit({"line": f"! {exc}"})
            # 2) компоненти ШІ
            self._install = runtime.Installer(emit, force_cpu=force_cpu)
            try:
                info = self._install.run()
                self._install_state.update(running=False, done=True, info=info)
            except runtime.InstallCancelled:
                self._install_state.update(running=False, error=tr("Встановлення скасовано."))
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
        if self.busy():
            raise RuntimeError(tr("Зачекайте завершення обробки."))
        runtime.remove_runtime()
        return runtime.status()

    # ------------------------------------------------------------- черга ---
    @_result
    def pick_files(self) -> list[str]:
        result = self._window.create_file_dialog(allow_multiple=True, file_types=file_types())
        return list(result or [])

    @_result
    def add_files(self, files: list[str], options: dict | None = None) -> list[dict]:
        s = self._settings.data
        o = options or {}
        opts = {
            **split_plan(o.get("split", s["split"]), o.get("quality", s["quality"])),
            "device": o.get("device", s["device"]),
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
        library.touch_opened(self._settings.library, song_id)
        data["media"] = f"{self._media_base}/lib/{song_id}/"
        return data

    @_result
    def reveal(self, song_id: str, rel: str = "") -> bool:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve() if rel else d
        if d.resolve() not in target.parents and target != d.resolve():
            raise ValueError(tr("Файл не знайдено"))
        reveal(target)
        return True

    @_result
    def open_file(self, song_id: str, rel: str) -> bool:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve()
        if d.resolve() not in target.parents or not target.is_file() or target.suffix.lower() not in OPENABLE:
            raise ValueError(tr("Файл не знайдено"))
        open_path(target)
        return True

    @_result
    def read_text(self, song_id: str, rel: str) -> str:
        d = library.song_dir(self._settings.library, song_id)
        target = (d / rel).resolve()
        if d.resolve() not in target.parents or target.suffix.lower() != ".txt":
            raise ValueError(tr("Файл не знайдено"))
        return target.read_text(encoding="utf-8-sig")

    @_result
    def rename_song(self, song_id: str, title: str) -> list[dict]:
        """Нова назва пісні в бібліотеці (папка лишається та сама — шляхи в REAPER-проєкті не ламаються)."""
        title = " ".join(str(title or "").split())[:120]
        if not title:
            raise ValueError(tr("Назва не може бути порожньою"))
        library.update_project(self._settings.library, song_id, {"title": title})
        self._push({"type": "library"})
        return library.list_songs(self._settings.library)

    @_result
    def library_usage(self) -> dict:
        u = library.usage(self._settings.library)
        return {"total": u["total"], "count": len(u["songs"])}

    @_result
    def clear_library(self) -> list[dict]:
        """Усі пісні — у Кошик Windows (крім тих, що зараз обробляються)."""
        lib = self._settings.library
        busy = {j["song_id"] for j in self._queue.snapshot() if j.get("song_id") and j["status"] in ("queued", "running")}
        for s in library.list_songs(lib):
            if s["id"] in busy:
                continue
            move_to_recycle_bin(lib / s["id"])
            self._queue.forget_song(s["id"])
        self._push({"type": "library"})
        return library.list_songs(lib)

    @_result
    def delete_song(self, song_id: str) -> list[dict]:
        d = library.song_dir(self._settings.library, song_id)
        move_to_recycle_bin(d)
        self._queue.forget_song(song_id)
        self._push({"type": "library"})
        return library.list_songs(self._settings.library)

    @_result
    def export_mix(self, song_id: str, gains: dict, label: str, fmt: str = "mp3", opts: dict | None = None) -> dict:
        """Зводить доріжки з указаною гучністю у файл у папці «Мікси» пісні (у фоні).
        opts: {start, end — фрагмент у секундах; rate — темп; semitones — тон}."""
        d = library.song_dir(self._settings.library, song_id)
        fmt = fmt if fmt in ("mp3", "wav", "flac") else "mp3"
        title = library.load_song(self._settings.library, song_id)["project"]["title"]
        extra = _mix_opts(opts)
        name = library.safe_title(f"{title} — {label}{_mix_suffix(extra)}") + f".{fmt}"
        # папка міксів не повинна залежати від того, яка мова зараз увімкнена
        mix_dir = next((d / n for n in MIX_DIRS if (d / n).is_dir()), d / tr("Мікси"))
        out = mix_dir / name
        clean = {str(k): float(v) for k, v in gains.items() if float(v) > 0}

        self._mixes += 1

        def work() -> None:
            try:
                path = jobs.run_mix(d, clean, out, extra)
                self._push({"type": "mix_done", "song_id": song_id, "path": path, "name": name})
            except Exception as exc:  # noqa: BLE001
                log.exception("Зведення")
                self._push({"type": "mix_error", "error": str(exc)})
            finally:
                self._mixes -= 1

        threading.Thread(target=work, name="mix", daemon=True).start()
        return {"started": True, "name": name}

    @_result
    def reveal_path(self, path: str) -> bool:
        p = Path(path)
        lib = self._settings.library.resolve()
        if lib not in p.resolve().parents:
            raise ValueError(tr("Файл не знайдено"))
        reveal(p)
        return True

    # ---------------------------------------------------- текст і акорди ---
    @_result
    def lyrics_search(self, song_id: str, query: str | None = None) -> dict:
        """Пошук тексту в LRCLIB. Без query — за тегами файлу або назвою пісні."""
        p = library.load_song(self._settings.library, song_id)["project"]
        q = (query or "").strip() or lyrics.guess_query(p["title"], p.get("artist", ""), p.get("track", ""))
        try:
            results = lyrics.search(q, p.get("duration"))
        except OSError as exc:
            raise RuntimeError(tr("Немає з'єднання з базою текстів (lrclib.net). Перевірте інтернет.")) from exc
        return {"query": q, "results": results}

    @_result
    def sheet_make(self, song_id: str, lrclib_id: int | None = None, offset: float | None = None,
                   recompute: bool = False, asr: str | None = None, tabs: bool = False,
                   rhythm: bool = False, tempo_scale: float | None = None) -> dict:
        """У фоні: акорди (якщо ще немає) + лист з текстом. lrclib_id — новий текст з бази;
        без нього — переробити з уже завантаженим текстом (наприклад, з іншим зсувом).
        rhythm — наново визначити темп, долі й тональність; tempo_scale 2 / 0.5 — темп удвічі швидший / повільніший."""
        d = library.song_dir(self._settings.library, song_id)
        if song_id in self._sheets:
            return {"started": False}
        lyr_file = d / "lyrics.json"
        lyr = None
        if lrclib_id:
            try:
                lyr = lyrics.fetch(int(lrclib_id))
            except OSError as exc:
                raise RuntimeError(tr("Немає з'єднання з базою текстів (lrclib.net). Перевірте інтернет.")) from exc
            lyr_file.write_text(json.dumps(lyr, ensure_ascii=False), encoding="utf-8")
        elif lyr_file.is_file():
            try:
                lyr = json.loads(lyr_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                lyr = None
        if not lrclib_id and not asr:  # переробити лист, зроблений розпізнаванням, — тим самим способом
            try:
                asr = json.loads((d / "sheet.json").read_text(encoding="utf-8")).get("source", {}).get("asr")
            except (OSError, ValueError, AttributeError):
                asr = None
        if asr:  # розпізнати слова з доріжки вокалу замість тексту з бази
            lyr = None
        job = {"song_dir": str(d), "recompute": bool(recompute), "lyrics": lyr, "tabs": bool(tabs or tempo_scale),
               "rhythm": bool(rhythm), "tempo_scale": {2: 2, 0.5: 0.5}.get(tempo_scale),
               "asr": ("en" if asr == "en" else "multi") if asr else None,
               "offset": None if offset is None else max(-60.0, min(60.0, float(offset)))}
        self._sheets.add(song_id)

        def work() -> None:
            try:
                if job["asr"]:
                    self._push({"type": "sheet_progress", "song_id": song_id, "stage": "asr_setup", "pct": None})
                    runtime.ensure_whisper()
                jobs.run_sheet(job, lambda stage, pct: self._push(
                    {"type": "sheet_progress", "song_id": song_id, "stage": stage, "pct": pct}))
                self._push({"type": "sheet_done", "song_id": song_id})
                if job["rhythm"] or job["tempo_scale"]:  # у списку пісень — новий темп і тональність
                    self._push({"type": "library"})
            except Exception as exc:  # noqa: BLE001
                log.exception("Акорди / текст")
                self._push({"type": "sheet_error", "song_id": song_id, "error": str(exc)})
            finally:
                self._sheets.discard(song_id)

        threading.Thread(target=work, name="sheet", daemon=True).start()
        return {"started": True}

    @_result
    def make_extras(self, song_id: str, what: list[str]) -> dict:
        """У фоні доробити пісню без повторного поділу: drums_midi / melody_midi / tabs / reaper."""
        d = library.song_dir(self._settings.library, song_id)
        what = [w for w in what or [] if w in ("drums_midi", "melody_midi", "tabs", "reaper")]
        if not what:
            raise ValueError("nothing to do")
        key = f"extras:{song_id}"
        if key in self._sheets:
            return {"started": False}
        self._sheets.add(key)

        def work() -> None:
            try:
                jobs.run_extras({"song_dir": str(d), "what": what}, lambda stage, pct, detail: self._push(
                    {"type": "extras_progress", "song_id": song_id, "stage": stage, "pct": pct, "detail": detail}))
                self._push({"type": "extras_done", "song_id": song_id, "what": what})
                self._push({"type": "library"})
            except Exception as exc:  # noqa: BLE001
                log.exception("Доробити пісню")
                self._push({"type": "extras_error", "song_id": song_id, "error": str(exc)})
            finally:
                self._sheets.discard(key)

        threading.Thread(target=work, name="extras", daemon=True).start()
        return {"started": True}

    @_result
    def asr_status(self, lang: str = "en") -> dict:
        return runtime.whisper_status(lang)

    @_result
    def save_song_prefs(self, song_id: str, prefs: dict) -> dict:
        return library.update_project(self._settings.library, song_id, {"prefs": library.clean_prefs(prefs)})["prefs"]

    # ------------------------------------------------------- налаштування ---
    @_result
    def save_metronome(self, data: dict) -> dict:
        return self._settings.update({"metronome": data})["metronome"]

    @_result
    def save_settings(self, data: dict) -> dict:
        out = self._settings.update(data)
        self._push({"type": "library"})
        return out

    @_result
    def set_language(self, lang: str) -> dict:
        out = self._settings.update({"language": lang})
        i18n.set_lang(self._settings.lang)
        return out

    @_result
    def install_app(self, desktop: bool = True) -> dict:
        """Окремо від компонентів: встановити exe і ярлики (якщо компоненти вже є)."""
        selfinstall.install(desktop=desktop)
        return self._app_info()

    @_result
    def uninstall_app(self) -> bool:
        """Кнопка в налаштуваннях: запускаємо видалювач (він дочекається, поки закриється вікно) і закриваємо програму."""
        if not selfinstall.running_installed():
            raise RuntimeError(tr("Ця копія не встановлена — видаліть її через «Параметри Windows → Програми» або просто видаліть файл."))
        if self.busy():
            raise RuntimeError(tr("Зачекайте завершення обробки."))
        selfinstall.launch(selfinstall.installed_exe(), "--uninstall", "--yes", "--wait-pid", str(os.getpid()))
        log.info("Видалення: видалювач запущено, закриваю вікно")

        def close() -> None:
            import time

            time.sleep(0.5)
            self._shutdown()
            if self._window is not None:
                self._window.destroy()

        threading.Thread(target=close, name="uninstall-close", daemon=True).start()
        return True

    # ------------------------------------------------------------ оновлення ---
    @_result
    def update_check(self) -> dict:
        return self._updater.check()

    @_result
    def update_download(self) -> dict:
        self._updater.download()
        return self._updater.state

    @_result
    def update_apply(self) -> bool:
        if self.busy():
            raise RuntimeError(tr("Зачекайте завершення обробки."))
        self._updater.apply()

        def close() -> None:
            import time

            time.sleep(0.8)
            self._shutdown()
            if self._window is not None:
                self._window.destroy()

        threading.Thread(target=close, name="update-restart", daemon=True).start()
        return True

    @_result
    def update_skip(self, version: str) -> dict:
        return self._settings.update({"skipped_version": version})

    # --------------------------------------------------------- зворотний зв'язок ---
    @_result
    def bug_report(self, kind: str, title: str, description: str, include_tech: bool = True, context: str = "") -> dict:
        return bugreport.build(kind, title, description, include_tech, context, self._status_cached(), self._settings.lang)

    @_result
    def pick_library_dir(self) -> str | None:
        import webview

        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(self._settings.library))
        return result[0] if result else None

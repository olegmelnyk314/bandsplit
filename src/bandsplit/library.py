"""Бібліотека оброблених пісень: кожна пісня — папка з project.json."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from .i18n import tr

log = logging.getLogger(__name__)


_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ID = re.compile(r"^[a-z_]{1,24}$")
_REL = re.compile(r"^[^<>:\"|?*\x00-\x1f]{1,200}$")


def _num(v, lo: float = 0.0, hi: float = 1e7) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if lo <= f <= hi else None


def _text(v, limit: int = 200) -> str:
    return str(v)[:limit] if isinstance(v, (str, int, float)) else ""


def _rel(v) -> str | None:
    """Відносний шлях усередині папки пісні — без «..», дисків і дивних символів."""
    if not isinstance(v, str) or not _REL.match(v) or v.startswith(("/", "\\")):
        return None
    if any(part in ("..", "") for part in v.replace("\\", "/").split("/")):
        return None
    return v


def _clean(raw: dict, fallback_title: str) -> dict:
    """project.json — чужі дані (папки пісень пересилають одне одному): лишаємо тільки відомі поля
    потрібних типів, щоб нічого зайвого не потрапило в інтерфейс чи у відкриття файлів."""
    def items(name: str) -> list[dict]:
        v = raw.get(name)
        return [x for x in v if isinstance(x, dict)][:64] if isinstance(v, list) else []

    key = raw.get("key") if isinstance(raw.get("key"), dict) else None
    if key:
        tonic = key.get("tonic")
        key = {
            "key": _text(key.get("key"), 12) or None,
            "key_name": _text(key.get("key_name"), 40),
            "tonic": tonic if isinstance(tonic, int) and 0 <= tonic < 12 else None,
            "mode": key.get("mode") if key.get("mode") in ("major", "minor") else None,
            "confidence": _num(key.get("confidence"), 0, 1) or 0.0,
        }
    stems = []
    for st in items("stems"):
        sid, rel = st.get("id"), _rel(st.get("file"))
        if isinstance(sid, str) and _ID.match(sid) and rel:
            color = st.get("color")
            segs = st.get("segments") if isinstance(st.get("segments"), list) else []
            stems.append({"id": sid, "title": _text(st.get("title"), 40), "file": rel,
                          "color": color if isinstance(color, str) and _COLOR.match(color) else "#cccccc",
                          "level": _num(st.get("level"), 0, 10) or 0.0,
                          # None — пісня з версії, яка ще не перевіряла присутність інструментів
                          "present": st.get("present") if isinstance(st.get("present"), bool) else None,
                          "active": _num(st.get("active")) or 0.0,
                          "segments": [[a, b] for a, b in (
                              (_num(x[0]), _num(x[1])) for x in segs[:200] if isinstance(x, list) and len(x) == 2
                          ) if a is not None and b is not None]})
    beats = raw.get("beats") if isinstance(raw.get("beats"), list) else []
    timings = raw.get("timings") if isinstance(raw.get("timings"), dict) else {}
    return {
        "app": "bandsplit",
        "schema": raw.get("schema") if isinstance(raw.get("schema"), int) else 1,
        "title": _text(raw.get("title")) or fallback_title,
        "source_name": _text(raw.get("source_name")),
        "created": _text(raw.get("created"), 20),
        "model": _text(raw.get("model"), 40),
        "device": "cuda" if raw.get("device") == "cuda" else "cpu",
        "duration": _num(raw.get("duration")) or 0.0,
        "sample_rate": int(_num(raw.get("sample_rate"), 1, 400000) or 44100),
        "original": _rel(raw.get("original")),
        "click": _rel(raw.get("click")),
        "stems": stems,
        "bpm": _num(raw.get("bpm"), 1, 400),
        "beats": [b for b in (_num(x) for x in beats[:20000]) if b is not None],
        "key": key,
        "midi": [{"stem": _text(m.get("stem"), 24), "file": r, "notes": int(_num(m.get("notes")) or 0)}
                 for m in items("midi") if (r := _rel(m.get("file")))],
        "tabs": [{"stem": _text(tb.get("stem"), 24), "file": r} for tb in items("tabs") if (r := _rel(tb.get("file")))],
        "reaper": _rel(raw.get("reaper")),
        "timings": {_text(k, 24): v for k, v in ((k, _num(v)) for k, v in list(timings.items())[:32]) if v is not None},
    }


def _read_project(song_dir: Path) -> dict | None:
    try:
        data = json.loads((song_dir / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("app") not in ("bandsplit", "stemdeck"):  # stemdeck — стара назва
        return None
    return _clean(data, song_dir.name)


def list_songs(library: Path) -> list[dict]:
    songs = []
    if not library.is_dir():
        return songs
    for d in library.iterdir():
        if not d.is_dir():
            continue
        p = _read_project(d)
        if not p:
            continue
        songs.append({
            "id": d.name,
            "title": p.get("title", d.name),
            "bpm": p.get("bpm"),
            "key": (p["key"] or {}).get("key"),
            "duration": p.get("duration"),
            "created": p.get("created", ""),
            "stems": [s["id"] for s in p.get("stems", [])],
            "model": p.get("model"),
        })
    songs.sort(key=lambda s: s["created"], reverse=True)
    return songs


def song_dir(library: Path, song_id: str) -> Path:
    """Папка пісні за її id; захист від «../» та інших хитрих імен."""
    if not song_id or Path(song_id).name != song_id or song_id in (".", ".."):
        raise ValueError(tr("Пісню не знайдено в бібліотеці"))
    path = library / song_id
    if not (path / "project.json").is_file():
        raise FileNotFoundError(tr("Пісню не знайдено в бібліотеці"))
    return path


def load_song(library: Path, song_id: str) -> dict:
    d = song_dir(library, song_id)
    project = _read_project(d)
    if project is None:
        raise ValueError(tr("Файли пісні пошкоджені (project.json)"))
    try:
        peaks = json.loads((d / "peaks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        peaks = {}
    return {"id": song_id, "project": project, "peaks": peaks}


def safe_title(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned[:90] or tr("Пісня")


def new_song_dir(library: Path, title: str) -> Path:
    base = safe_title(title)
    candidate = library / base
    n = 2
    while candidate.exists():
        candidate = library / f"{base} ({n})"
        n += 1
    return candidate

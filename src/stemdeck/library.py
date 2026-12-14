"""Бібліотека оброблених пісень: кожна пісня — папка з project.json."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)


def _read_project(song_dir: Path) -> dict | None:
    try:
        data = json.loads((song_dir / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("app") == "stemdeck" else None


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
            "key": (p.get("key") or {}).get("key"),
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
        raise ValueError("Некоректний ідентифікатор пісні")
    path = library / song_id
    if not (path / "project.json").is_file():
        raise FileNotFoundError("Пісню не знайдено в бібліотеці")
    return path


def load_song(library: Path, song_id: str) -> dict:
    d = song_dir(library, song_id)
    project = _read_project(d)
    if project is None:
        raise ValueError("Пошкоджений project.json")
    try:
        peaks = json.loads((d / "peaks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        peaks = {}
    return {"id": song_id, "project": project, "peaks": peaks}


def safe_title(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned[:90] or "Пісня"


def new_song_dir(library: Path, title: str) -> Path:
    base = safe_title(title)
    candidate = library / base
    n = 2
    while candidate.exists():
        candidate = library / f"{base} ({n})"
        n += 1
    return candidate

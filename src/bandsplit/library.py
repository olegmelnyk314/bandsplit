"""Бібліотека оброблених пісень: кожна пісня — папка з project.json."""
from __future__ import annotations

import json
import time
import logging
import re
from pathlib import Path

from .i18n import tr

log = logging.getLogger(__name__)


_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ID = re.compile(r"^[a-z_]{1,24}$")
_REL = re.compile(r"^[^<>:\"|?*\x00-\x1f]{1,200}$")
_CHORD = re.compile(r"^(N|[A-G][#b]?(m|5|7|m7|maj7|m7b5|sus2|sus4|dim|aug)?)$")


def _int(v, lo: int, hi: int, default: int) -> int:
    n = _num(v, lo, hi)
    return int(round(n)) if n is not None else default


def clean_prefs(raw) -> dict:
    """Налаштування пісні: тон, розмір і перша доля для метронома, підстроювання."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "pitch": _int(raw.get("pitch"), -12, 12, 0),
        # None — користувач не обирав: розмір і першу долю програма визначає сама
        "meter": _int(raw.get("meter"), 2, 12, 4) if raw.get("meter") is not None else None,
        "downbeat": _int(raw.get("downbeat"), 0, 11, 0) if raw.get("downbeat") is not None else None,
        "capo": _int(raw.get("capo"), 0, 11, 0),
        "nudge": _int(raw.get("nudge"), -300, 300, 0),
        "mode": "steady" if raw.get("mode") == "steady" else "song",
        "bpm": round(_num(raw.get("bpm"), 20, 300) or 0, 1),
        "lyrics_offset": round(_num(raw.get("lyrics_offset"), -60, 60) or 0, 2),
        "edit": clean_edit(raw.get("edit")),
    }


def clean_edit(raw) -> dict:
    """Правки міні-редактора (файли не змінюються): вирізані шматки й прив'язка до долей."""
    raw = raw if isinstance(raw, dict) else {}
    cuts = []
    for c in (raw.get("cuts") if isinstance(raw.get("cuts"), list) else [])[:200]:
        if isinstance(c, list) and len(c) == 2:
            a, b = _num(c[0], 0, 86400), _num(c[1], 0, 86400)
            if a is not None and b is not None and b - a >= 0.05:
                cuts.append([round(a, 3), round(b, 3)])
    merged: list[list[float]] = []
    for a, b in sorted(cuts):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return {"cuts": merged, "snap": raw.get("snap") is not False}


def clean_chords(raw) -> list[list]:
    out = []
    for c in raw[:3000] if isinstance(raw, list) else []:
        if isinstance(c, list) and len(c) == 3 and isinstance(c[2], str) and _CHORD.match(c[2]):
            a, b = _num(c[0]), _num(c[1])
            if a is not None and b is not None and b > a:
                out.append([round(a, 3), round(b, 3), c[2]])
    return out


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
        "split": _clean_split(raw.get("split")),
        "device": "cuda" if raw.get("device") == "cuda" else "cpu",
        "duration": _num(raw.get("duration")) or 0.0,
        "sample_rate": int(_num(raw.get("sample_rate"), 1, 400000) or 44100),
        "original": _rel(raw.get("original")),
        "click": _rel(raw.get("click")),
        "stems": stems,
        "bpm": _num(raw.get("bpm"), 1, 400),
        "meter": _int(raw.get("meter"), 2, 12, 4) if raw.get("meter") is not None else None,
        "downbeat": _int(raw.get("downbeat"), 0, 11, 0) if raw.get("downbeat") is not None else None,
        "steady": raw.get("steady") is True,
        "analysis": _int(raw.get("analysis"), 1, 99, 1),
        "beats": [b for b in (_num(x) for x in beats[:20000]) if b is not None],
        "key": key,
        "midi": [{"stem": _text(m.get("stem"), 24), "file": r, "notes": int(_num(m.get("notes")) or 0)}
                 for m in items("midi") if (r := _rel(m.get("file")))],
        "tabs": [{"stem": _text(tb.get("stem"), 24), "file": r} for tb in items("tabs") if (r := _rel(tb.get("file")))],
        "tabs_version": _int(raw.get("tabs_version"), 1, 99, 1),
        "reaper": _rel(raw.get("reaper")),
        "artist": _text(raw.get("artist")),
        "track": _text(raw.get("track")),
        "chords": clean_chords(raw.get("chords")),
        "lyrics": _rel(raw.get("lyrics")),
        "sheet": _rel(raw.get("sheet")),
        "prefs": clean_prefs(raw.get("prefs")),
        "timings": {_text(k, 24): v for k, v in ((k, _num(v)) for k, v in list(timings.items())[:32]) if v is not None},
    }


def _clean_split(raw) -> dict | None:
    """Як розібрано: {stems: "6"|"4"|"2", quality: "fast"|"good"|"max", shifts}; None — стара пісня."""
    if not isinstance(raw, dict) or raw.get("stems") not in ("6", "4", "2", "1") or raw.get("quality") not in ("fast", "good", "max"):
        return None
    return {"stems": raw["stems"], "quality": raw["quality"], "shifts": _int(raw.get("shifts"), 1, 10, 1)}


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
            "stems": [s["id"] for s in p.get("stems", []) if s.get("present") is not False],  # лише ті, що звучать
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


def update_project(library: Path, song_id: str, patch: dict) -> dict:
    """Дописує поля в project.json (атомарно: через тимчасовий файл)."""
    d = song_dir(library, song_id)
    raw = json.loads((d / "project.json").read_text(encoding="utf-8"))
    raw.update(patch)
    tmp = d / "project.json.tmp"
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "project.json")
    return _clean(raw, d.name)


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


# ------------------------------------------------------------------ місце ---
OPENED_FILE = ".bandsplit_opened.json"  # коли кожну пісню відкривали востаннє (для автоочищення)


def _dir_size(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def _opened(library: Path) -> dict:
    try:
        data = json.loads((library / OPENED_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def touch_opened(library: Path, song_id: str) -> None:
    data = _opened(library)
    data[song_id] = time.time()
    try:
        (library / OPENED_FILE).write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def usage(library: Path) -> dict:
    """Скільки займає бібліотека: {total, songs: [{id, title, size, last}]} (last — коли відкривали або створили)."""
    opened = _opened(library)
    songs = []
    for d in library.iterdir() if library.is_dir() else []:
        if not d.is_dir() or not (d / "project.json").is_file():
            continue
        p = _read_project(d) or {}
        try:
            created = time.mktime(time.strptime(p.get("created", ""), "%Y-%m-%d %H:%M"))
        except (ValueError, OverflowError):
            created = (d / "project.json").stat().st_mtime
        songs.append({"id": d.name, "title": p.get("title", d.name), "size": _dir_size(d),
                      "last": max(created, float(opened.get(d.name) or 0))})
    return {"total": sum(s["size"] for s in songs), "songs": songs}


def over_limit(library: Path, limit_bytes: int, keep: set[str]) -> list[dict]:
    """Які пісні прибрати, щоб влізти в ліміт: найдавніше відкриті першими; keep не чіпаємо."""
    if limit_bytes <= 0:
        return []
    u = usage(library)
    total = u["total"]
    out = []
    for s in sorted(u["songs"], key=lambda x: x["last"]):
        if total <= limit_bytes:
            break
        if s["id"] in keep:
            continue
        out.append(s)
        total -= s["size"]
    return out

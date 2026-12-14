"""Тексти пісень з LRCLIB (lrclib.net): безкоштовна відкрита база, без ключа, тексти з часом рядків.

Що відправляємо: лише рядок пошуку (виконавець і назва пісні). Нічого з комп'ютера користувача.
Запит іде тільки після натискання кнопки «Знайти текст».
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__
from .selfinstall import REPO

API = "https://lrclib.net/api"
UA = f"BandSplit/{__version__} (+https://github.com/{REPO})"


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _brief(item: dict) -> dict:
    return {
        "id": item.get("id"),
        "track": item.get("trackName") or "",
        "artist": item.get("artistName") or "",
        "album": item.get("albumName") or "",
        "duration": item.get("duration"),
        "synced": bool(item.get("syncedLyrics")),
        "instrumental": bool(item.get("instrumental")),
        "preview": " / ".join((item.get("plainLyrics") or "").strip().splitlines()[:2])[:140],
    }


def search(query: str, duration: float | None = None) -> list[dict]:
    """Пошук за довільним рядком. Спершу — записи з часом рядків і близькою тривалістю."""
    query = (query or "").strip()
    if not query:
        return []
    items = _get(f"{API}/search?" + urllib.parse.urlencode({"q": query[:200]}))
    out = [_brief(x) for x in items if isinstance(x, dict) and not x.get("instrumental")][:30]

    def rank(x: dict) -> tuple:
        dd = abs((x["duration"] or 0) - duration) if duration else 0
        return (not x["synced"], dd > 15, dd)

    return sorted(out, key=rank)[:12]


def fetch(lrclib_id: int) -> dict:
    item = _get(f"{API}/get/{int(lrclib_id)}")
    return {
        "id": item.get("id"), "track": item.get("trackName") or "", "artist": item.get("artistName") or "",
        "album": item.get("albumName") or "", "duration": item.get("duration"),
        "synced": item.get("syncedLyrics") or "", "plain": item.get("plainLyrics") or "",
    }


_NOISE = re.compile(r"\((official|lyric|lyrics|audio|video|hd|hq|live|remaster(ed)?|\d{4})[^)]*\)|\[[^\]]*\]", re.I)


def guess_query(title: str, artist: str = "", track: str = "") -> str:
    """Рядок пошуку: з тегів файлу, а якщо їх немає — з назви файлу («Виконавець - Назва (Official Video)»)."""
    if artist and track:
        return f"{artist} {track}"
    text = _NOISE.sub(" ", track or title or "")
    text = re.sub(r"[_]+", " ", text)
    text = re.sub(r"\s+-\s+|\s+–\s+|\s+—\s+", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def read_tags(path: str | Path) -> dict:
    """Виконавець і назва з тегів аудіофайлу (ID3, Vorbis, MP4…). Порожньо, якщо тегів немає."""
    try:
        from tinytag import TinyTag

        tag = TinyTag.get(str(path))
        return {"artist": (tag.artist or "").strip()[:200], "track": (tag.title or "").strip()[:200]}
    except Exception:  # noqa: BLE001 — теги необов'язкові
        return {"artist": "", "track": ""}


def search_links(artist: str, track: str, title: str) -> dict:
    """Посилання на пошук табів/акордів на сайтах (відкриваються в браузері)."""
    q = guess_query(title, artist, track)
    enc = urllib.parse.quote(q)
    return {
        "songsterr": f"https://www.songsterr.com/?pattern={enc}",
        "ultimate_guitar": f"https://www.ultimate-guitar.com/search.php?search_type=title&value={enc}",
    }

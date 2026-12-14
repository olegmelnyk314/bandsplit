"""Переклад повідомлень рушія. Мову й папку словників задає хост через змінні середовища.

Ключ — український текст; словники ru.json / en.json спільні з інтерфейсом (bandsplit/ui/i18n).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_cache: dict[str, str] | None = None


def lang() -> str:
    value = os.environ.get("BANDSPLIT_LANG", "uk")
    return value if value in ("uk", "ru", "en") else "uk"


def _table() -> dict[str, str]:
    global _cache
    if _cache is None:
        _cache = {}
        folder = os.environ.get("BANDSPLIT_I18N")
        if folder and lang() != "uk":
            try:
                _cache = json.loads((Path(folder) / f"{lang()}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _cache = {}
    return _cache


def tr(text: str, **kwargs) -> str:
    out = _table().get(text) or text
    return out.format(**kwargs) if kwargs else out


def N_(text: str) -> str:
    """Позначка «цей рядок перекладається» для рядків, які перекладаються пізніше через tr(змінна)."""
    return text

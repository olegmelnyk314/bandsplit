"""Мови інтерфейсу: українська (джерельна), російська, англійська.

Ключ перекладу — сам український текст. Словники лежать у ui/i18n/{ru,en}.json і спільні
для інтерфейсу (JS), хоста й рушія. Немає перекладу — показуємо український текст.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

LANGS = ("uk", "ru", "en")
_state = {"lang": "uk", "table": {}}


def i18n_dir() -> Path:
    return paths.ui_dir() / "i18n"


def detect() -> str:
    """Мова Windows → uk / ru / en."""
    if sys.platform == "win32":
        try:
            import ctypes

            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
            if primary == 0x22:
                return "uk"
            if primary in (0x19, 0x23, 0x3F, 0x43, 0x28, 0x40):  # ru, be, kk, uz, tg, ky
                return "ru"
            return "en"
        except (AttributeError, OSError):
            pass
    import locale

    code = (locale.getlocale()[0] or "").lower()
    return "uk" if code.startswith(("uk", "ukrainian")) else "ru" if code.startswith(("ru", "russian")) else "en"


def resolve(setting: str | None) -> str:
    return setting if setting in LANGS else detect()


def set_lang(lang: str) -> None:
    lang = lang if lang in LANGS else "uk"
    table: dict[str, str] = {}
    if lang != "uk":
        try:
            table = json.loads((i18n_dir() / f"{lang}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Словник %s недоступний: %s", lang, exc)
    _state.update(lang=lang, table=table)


def lang() -> str:
    return _state["lang"]


def tr(text: str, **kwargs) -> str:
    out = _state["table"].get(text) or text
    return out.format(**kwargs) if kwargs else out


def N_(text: str) -> str:
    """Позначка «цей рядок перекладається» для рядків, які перекладаються пізніше через tr(змінна)."""
    return text

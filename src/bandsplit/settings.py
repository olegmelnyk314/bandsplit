"""Налаштування користувача (settings.json у папці даних програми)."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

MODELS = ("htdemucs_6s", "htdemucs_ft", "htdemucs")
DEVICES = ("auto", "cuda", "cpu")
DEFAULTS = {
    "library_dir": "",
    "model": "htdemucs_6s",
    "device": "auto",
    "features": {"analysis": True, "drums_midi": True, "melody_midi": True, "tabs": True, "reaper": True},
    "export_format": "mp3",
    "language": "auto",  # auto | uk | ru | en
    "check_updates": True,
    "skipped_version": "",
    "ui_scale": 1.0,  # масштаб інтерфейсу: 0.9 | 1.0 | 1.15
    "library_limit_gb": 5,  # 0 — без ліміту; понад ліміт найдавніше відкриті пісні йдуть у Кошик
    # загальні налаштування метронома (розмір, перша доля й темп — окремо для кожної пісні)
    "metronome": {"on": False, "vol": 0.8, "sound": "click", "accent": True, "subdiv": 1, "countIn": 0},
}
METRO_SOUNDS = ("click", "wood", "beep", "cowbell")
LANGUAGES = ("auto", "uk", "ru", "en")


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or paths.home() / "settings.json"
        self._lock = threading.Lock()
        self.data = json.loads(json.dumps(DEFAULTS))
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            self._merge(stored)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("Пошкоджені налаштування, беру типові: %s", exc)

    def _merge(self, incoming: dict) -> None:
        for key, value in incoming.items():
            if key not in DEFAULTS:
                continue
            if key == "features" and isinstance(value, dict):
                for fk, fv in value.items():
                    if fk in DEFAULTS["features"]:
                        self.data["features"][fk] = bool(fv)
            elif key == "model" and value in MODELS:
                self.data[key] = value
            elif key == "device" and value in DEVICES:
                self.data[key] = value
            elif key == "export_format" and value in ("mp3", "wav", "flac"):
                self.data[key] = value
            elif key == "library_dir" and isinstance(value, str):
                self.data[key] = value
            elif key == "language" and value in LANGUAGES:
                self.data[key] = value
            elif key == "metronome" and isinstance(value, dict):
                m = self.data["metronome"]
                if isinstance(value.get("on"), bool):
                    m["on"] = value["on"]
                if isinstance(value.get("accent"), bool):
                    m["accent"] = value["accent"]
                if value.get("sound") in METRO_SOUNDS:
                    m["sound"] = value["sound"]
                if isinstance(value.get("vol"), (int, float)) and 0 <= value["vol"] <= 1.5:
                    m["vol"] = round(float(value["vol"]), 3)
                if value.get("subdiv") in (1, 2, 3, 4):
                    m["subdiv"] = value["subdiv"]
                if value.get("countIn") in (0, 1, 2):
                    m["countIn"] = value["countIn"]
            elif key == "check_updates":
                self.data[key] = bool(value)
            elif key == "skipped_version" and isinstance(value, str):
                self.data[key] = value[:40]
            elif key == "ui_scale" and value in (0.9, 1.0, 1.15):
                self.data[key] = float(value)
            elif key == "library_limit_gb" and value in (0, 2, 5, 10, 20, 50):
                self.data[key] = int(value)

    def update(self, incoming: dict) -> dict:
        with self._lock:
            self._merge(incoming)
            try:
                self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as exc:
                log.warning("Не вдалося зберегти налаштування: %s", exc)
            return self.public()

    @property
    def library(self) -> Path:
        import os

        override = os.environ.get("BANDSPLIT_LIBRARY")  # для тестів і портативного режиму
        if override:
            lib = Path(override)
        else:
            lib = Path(self.data["library_dir"]) if self.data["library_dir"] else paths.default_library()
        try:
            lib.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            # флешка / мережевий диск відключені — не валимо програму, працюємо з типовою папкою
            log.warning("Папка бібліотеки недоступна (%s), беру типову: %s", lib, exc)
            lib = paths.default_library()
            lib.mkdir(parents=True, exist_ok=True)
        return lib

    @property
    def lang(self) -> str:
        from . import i18n

        return i18n.resolve(self.data["language"])

    def public(self) -> dict:
        return {**json.loads(json.dumps(self.data)), "library_resolved": str(self.library), "lang": self.lang}

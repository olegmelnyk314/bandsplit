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
SPLITS = ("6", "4", "2", "1")  # скільки доріжок: усі / вокал-бас-ударні-решта / голос і музика / без поділу
QUALITIES = ("fast", "good", "max")


def split_plan(split: str, quality: str) -> dict:
    """Що саме запускати для обраних «доріжок» і «якості»."""
    split = split if split in SPLITS else "6"
    quality = quality if quality in QUALITIES else "good"
    if split == "1":
        model = "none"  # без поділу: лише аналіз і міні-редактор
    elif split == "6":
        model = "htdemucs_6s"
    else:
        model = "htdemucs" if quality == "fast" else "htdemucs_ft"
    return {"model": model, "shifts": 2 if quality == "max" else 1,
            "refine_bass": split == "6" and quality != "fast", "two_stems": split == "2",
            "split": split, "quality": quality}


def _split_from_model(model: str) -> tuple[str, str]:
    return {"htdemucs_ft": ("4", "good"), "htdemucs": ("4", "fast")}.get(model, ("6", "good"))
DEFAULTS = {
    "library_dir": "",
    "model": "htdemucs_6s",  # застаріле: тепер split + quality (лишається для сумісності)
    "split": "6",
    "quality": "good",
    "device": "auto",
    "features": {"analysis": True, "drums_midi": True, "melody_midi": True, "tabs": True, "reaper": True},
    "export_format": "mp3",
    "language": "auto",  # auto | uk | ru | en
    "check_updates": True,
    "skipped_version": "",
    "scale": "auto",  # масштаб інтерфейсу: "auto" (за розміром вікна) або одне з SCALES
    "theme": "studio",  # оформлення: studio (темна) | light | neon
    "simple_chords": False,  # показувати лише тризвуки (Am замість Am7, Dm замість D5)
    "library_limit_gb": 5,  # 0 — без ліміту; понад ліміт найдавніше відкриті пісні йдуть у Кошик
    "tour": {"home": False, "song": False},  # чи вже показано знайомство
    # загальні налаштування метронома (розмір, перша доля й темп — окремо для кожної пісні)
    "metronome": {"on": False, "vol": 0.8, "sound": "click", "accent": True, "subdiv": 1, "countIn": 0},
}
METRO_SOUNDS = ("click", "wood", "beep", "cowbell")
SCALES = (0.8, 0.9, 1.0, 1.15, 1.3)
THEMES = ("studio", "light", "neon")
LANGUAGES = ("auto", "uk", "ru", "en")


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or paths.home() / "settings.json"
        self._lock = threading.Lock()
        self.data = json.loads(json.dumps(DEFAULTS))
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            if "split" not in stored:  # налаштування зі старої версії: режим був однією моделлю
                stored["split"], stored["quality"] = _split_from_model(stored.get("model", ""))
            if "scale" not in stored:  # до 0.5.2 був ui_scale; «звичайний» 1.0 стає «авто»
                old = stored.get("ui_scale")
                stored["scale"] = old if old in (0.9, 1.15) else "auto"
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
            elif key == "split" and value in SPLITS:
                self.data[key] = value
            elif key == "quality" and value in QUALITIES:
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
            elif key == "tour" and isinstance(value, dict):
                for tk in ("home", "song"):
                    if isinstance(value.get(tk), bool):
                        self.data["tour"][tk] = value[tk]
            elif key == "simple_chords":
                self.data[key] = bool(value)
            elif key == "check_updates":
                self.data[key] = bool(value)
            elif key == "skipped_version" and isinstance(value, str):
                self.data[key] = value[:40]
            elif key == "theme" and value in THEMES:
                self.data[key] = value
            elif key == "scale" and (value == "auto" or value in SCALES):
                self.data[key] = value if value == "auto" else float(value)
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

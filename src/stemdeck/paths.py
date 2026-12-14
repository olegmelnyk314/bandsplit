"""Де що лежить: дані програми, ресурси (UI, код рушія), бібліотека пісень."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "StemDeck"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Корінь ресурсів: у зібраному exe — тимчасова папка PyInstaller, у розробці — src/."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


def ui_dir() -> Path:
    return resource_root() / "stemdeck" / "ui"


def engine_src_dir() -> Path:
    """Папка, яку додаємо в PYTHONPATH рушія (у ній лежить пакет stemdeck_engine).

    У exe рушій лежить в окремій підпапці engine/: корінь _MEIPASS містить .pyd-модулі
    Python хоста (3.13), і рушій (3.12) не повинен їх бачити.
    """
    if is_frozen():
        return resource_root() / "engine"
    return resource_root()


def runtime_requirements() -> Path:
    return resource_root() / "stemdeck" / "runtime_requirements.txt"


def home() -> Path:
    """Дані програми: компоненти, моделі, налаштування, логи.

    STEMDECK_HOME дозволяє винести все в іншу папку (наприклад, на інший диск).
    """
    override = os.environ.get("STEMDECK_HOME")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def runtime_dir() -> Path:
    return home() / "runtime"


def logs_dir() -> Path:
    p = home() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def documents_dir() -> Path:
    """Справжні «Документи» (з OneDrive вони часто не в C:\\Users\\X\\Documents)."""
    if sys.platform == "win32":
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x05, None, 0, buf) == 0 and buf.value:  # CSIDL_PERSONAL
            return Path(buf.value)
    return Path.home() / "Documents"


def default_library() -> Path:
    legacy = Path.home() / "Documents" / APP_NAME  # де бібліотека була у v0.1 — не губимо вже розібрані пісні
    if legacy.is_dir() and any(legacy.iterdir()):
        return legacy
    docs = documents_dir()
    return (docs if docs.is_dir() else Path.home()) / APP_NAME

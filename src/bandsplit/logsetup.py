"""Логування у файл %LOCALAPPDATA%\\BandSplit\\logs\\bandsplit.log (з ротацією)."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import paths


def setup() -> Path:
    path = paths.logs_dir() / "bandsplit.log"
    root = logging.getLogger("bandsplit")
    if not root.handlers:
        handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    return path

"""Протокол рушій → хост: рядки `@@SD {json}` у stdout. Решта виводу — звичайний лог."""
from __future__ import annotations

import json
import sys

PREFIX = "@@SD "


def emit(kind: str, **data) -> None:
    sys.stdout.write(PREFIX + json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(message: str) -> None:
    emit("log", message=message)

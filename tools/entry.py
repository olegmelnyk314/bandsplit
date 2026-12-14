"""Точка входу для PyInstaller (у зібраному exe немає пакета-«батька» для python -m)."""
import os
import sys

if sys.stdout is None:  # віконний exe: print() не повинен падати (наприклад, з --setup)
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from bandsplit.__main__ import main  # noqa: E402

sys.exit(main())

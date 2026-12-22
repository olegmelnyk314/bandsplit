"""Швидкість на ноутбуках без відеокарти: кількість потоків, пріоритет, заборона сну під час обробки.

Усе тут — «якщо вийде»: на будь-якій помилці просто працюємо зі стандартними налаштуваннями.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import sys
import time
from pathlib import Path

from .protocol import log

BELOW_NORMAL = 0x00004000
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def prepare_process() -> None:
    """Обробка не гальмує решту програм, не «засинає» разом із ноутбуком і не сповзає на енергоощадні ядра."""
    if sys.platform != "win32":
        return
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), BELOW_NORMAL)
        # у Windows 11 фоновий процес без вікна може отримати «економний» режим (EcoQoS): вимикаємо його явно
        class Throttling(ctypes.Structure):
            _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32), ("StateMask", ctypes.c_uint32)]

        state = Throttling(1, 1, 0)
        k.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state))
        # екран гасне як завжди, а сам ноутбук не засинає; прапорець зникає разом із процесом
        k.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
        k.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    except (OSError, AttributeError) as e:
        log(f"Пріоритет процесу не змінено: {e}")


def _cache() -> Path | None:
    home = os.environ.get("TORCH_HOME")
    return Path(home).parent / "cpu_threads.json" if home else None


def tune_threads(run) -> int:
    """Скільки потоків швидше саме на цьому процесорі: по одному на ядро чи на кожен логічний потік.
    run() — короткий шматок справжньої роботи. Міряємо один раз, результат зберігається для ПК."""
    import torch

    default, logical = torch.get_num_threads(), os.cpu_count() or 1
    if logical <= default:
        return default
    cpu = f"{platform.processor()}|{default}|{logical}|{torch.__version__}"
    cache = _cache()
    try:
        saved = json.loads(cache.read_text(encoding="utf-8")) if cache else {}
        if saved.get("cpu") == cpu and saved.get("threads") in (default, logical):
            torch.set_num_threads(saved["threads"])
            return saved["threads"]
    except (OSError, ValueError, AttributeError):
        pass
    run()  # розігрів: перший запуск завжди повільніший
    spent = {}
    for n in (default, logical, default, logical):
        torch.set_num_threads(n)
        t = time.perf_counter()
        run()
        spent[n] = min(spent.get(n, 1e9), time.perf_counter() - t)
    best = logical if spent[logical] < spent[default] * 0.95 else default
    torch.set_num_threads(best)
    log(f"Потоків: {best} (ядер {default}: {spent[default]:.2f} с, потоків {logical}: {spent[logical]:.2f} с)")
    try:
        if cache:
            cache.write_text(json.dumps({"cpu": cpu, "threads": best}), encoding="utf-8")
    except OSError:
        pass
    return best

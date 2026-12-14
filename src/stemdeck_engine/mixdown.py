"""Зведення вибраних доріжок в один файл (наприклад, «мінус без ударних»)."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np

from . import audio
from .i18n import tr
from .protocol import emit


def run_mix(job: dict) -> None:
    song_dir = Path(job["song_dir"])
    gains: dict[str, float] = job["gains"]  # {відносний шлях файлу: гучність 0..2}
    out = Path(job["out"])
    total = None
    sr = audio.SAMPLE_RATE
    items = [(rel, g) for rel, g in gains.items() if g > 0]
    if not items:
        raise RuntimeError(tr("Не вибрано жодної доріжки для зведення."))
    for i, (rel, gain) in enumerate(items):
        data, sr = audio.read_wav(song_dir / rel)
        total = data * gain if total is None else _add(total, data * gain)
        emit("progress", stage="mix", pct=round((i + 1) / (len(items) + 1) * 100, 1))
    peak = float(np.abs(total).max())
    if peak > 0.98:
        total = total * (0.98 / peak)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".wav":
        audio.write_wav(out, total, sr)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_wav = Path(tmp) / "mix.wav"
            audio.write_wav(tmp_wav, total, sr)
            audio.encode(tmp_wav, out)
    emit("done", out=str(out))


def _add(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = min(a.shape[1], b.shape[1])
    return a[:, :n] + b[:, :n]

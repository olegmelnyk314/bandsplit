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
    total = cut(total, sr, job.get("start"), job.get("end"))
    peak = float(np.abs(total).max())
    if peak > 0.98:
        total = total * (0.98 / peak)
    out.parent.mkdir(parents=True, exist_ok=True)
    rate = float(job.get("rate") or 1.0)
    semi = int(job.get("semitones") or 0)
    changed = abs(rate - 1.0) > 1e-3 or semi != 0
    if out.suffix.lower() == ".wav" and not changed:
        audio.write_wav(out, total, sr)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_wav = Path(tmp) / "mix.wav"
            audio.write_wav(tmp_wav, total, sr)
            if changed:
                shifted = Path(tmp) / "shifted.wav"
                audio.stretch(tmp_wav, shifted, sr, rate, semi)
                tmp_wav = shifted
            audio.encode(tmp_wav, out)
    emit("done", out=str(out))


def cut(data: np.ndarray, sr: int, start: float | None, end: float | None) -> np.ndarray:
    """Вирізає фрагмент [start, end) с з короткими згасаннями на краях (без клацань)."""
    n = data.shape[1]
    a = max(0, min(n, int(round((start or 0) * sr))))
    b = n if end is None else max(a, min(n, int(round(end * sr))))
    if a == 0 and b == n:
        return data
    piece = data[:, a:b].copy()
    fade = min(int(0.01 * sr), piece.shape[1] // 2)
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=piece.dtype)
        if a > 0:
            piece[:, :fade] *= ramp
        if b < n:
            piece[:, -fade:] *= ramp[::-1]
    return piece


def _add(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = min(a.shape[1], b.shape[1])
    return a[:, :n] + b[:, :n]

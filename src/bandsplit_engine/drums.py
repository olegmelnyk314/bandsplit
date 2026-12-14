"""Чорнова транскрипція ударних: бочка / малий / хет за спектральним потоком у частотних смугах.

Працює на вже відокремленій доріжці ударних, тому простий DSP дає пристойний результат
без важкої нейромережі. Тарілки (crash/ride) поки не розпізнаються.
"""
from __future__ import annotations

import numpy as np

from .notes import DRUM_HAT, DRUM_KICK, DRUM_SNARE, Note

HOP = 441  # 10 мс при 44.1 кГц
N_FFT = 2048

BANDS = {
    DRUM_KICK: (35.0, 130.0),
    DRUM_SNARE: (1000.0, 5000.0),
    DRUM_HAT: (7000.0, 16000.0),
}
MIN_GAP = {DRUM_KICK: 0.07, DRUM_SNARE: 0.07, DRUM_HAT: 0.05}  # секунд між ударами
THRESH = {DRUM_KICK: 0.16, DRUM_SNARE: 0.20, DRUM_HAT: 0.18}


def _band_flux(spec: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> np.ndarray:
    band = spec[(freqs >= lo) & (freqs < hi)]
    energy = np.log1p(100.0 * band.sum(axis=0))
    flux = np.maximum(0.0, np.diff(energy, prepend=energy[:1]))
    scale = np.percentile(flux, 99.5) or 1.0
    return np.clip(flux / scale, 0.0, 1.5)


def _peaks(flux: np.ndarray, threshold: float, min_gap_frames: int) -> list[int]:
    import librosa

    # адаптивний поріг: локальне середнє + threshold
    idx = librosa.util.peak_pick(
        flux, pre_max=3, post_max=3, pre_avg=12, post_avg=12, delta=threshold, wait=min_gap_frames
    )
    return [int(i) for i in idx]


def transcribe(drums: np.ndarray, sr: int) -> list[Note]:
    import librosa

    mono = drums.mean(axis=0) if drums.ndim == 2 else drums
    if float(np.abs(mono).max()) < 1e-3:
        return []
    spec = np.abs(librosa.stft(mono, n_fft=N_FFT, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    frame_dt = HOP / sr

    fluxes = {p: _band_flux(spec, freqs, lo, hi) for p, (lo, hi) in BANDS.items()}
    hits: dict[int, list[int]] = {
        p: _peaks(fluxes[p], THRESH[p], max(1, int(MIN_GAP[p] / frame_dt))) for p in BANDS
    }

    # Клацання бочки дає слабкий сплеск у смузі малого — відкидаємо такі «малі».
    kick_frames = set()
    for f in hits[DRUM_KICK]:
        kick_frames.update(range(f - 2, f + 3))
    hits[DRUM_SNARE] = [f for f in hits[DRUM_SNARE] if f not in kick_frames or fluxes[DRUM_SNARE][f] > 0.45]

    notes: list[Note] = []
    for pitch, frames in hits.items():
        for f in frames:
            strength = float(fluxes[pitch][f])
            velocity = int(np.clip(40 + strength * 80, 30, 127))
            start = f * frame_dt
            notes.append(Note(round(start, 4), round(start + 0.1, 4), pitch, velocity))
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes

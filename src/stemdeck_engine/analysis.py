"""Темп, сітка долей, тональність і доріжка метронома."""
from __future__ import annotations

import numpy as np

ANALYSIS_SR = 22050
NOTE_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
NOTE_NAMES_UK = ("До", "До♯", "Ре", "Мі♭", "Мі", "Фа", "Фа♯", "Соль", "Ля♭", "Ля", "Сі♭", "Сі")

# Профілі Krumhansl–Kessler
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def to_mono(audio: np.ndarray, sr: int, target_sr: int = ANALYSIS_SR) -> np.ndarray:
    import librosa

    mono = audio.mean(axis=0) if audio.ndim == 2 else audio
    return librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=target_sr)


def tempo_and_beats(rhythm_mono: np.ndarray, sr: int = ANALYSIS_SR) -> tuple[float, list[float]]:
    """BPM і моменти долей (секунди). rhythm_mono — бажано ударні або весь мікс."""
    import librosa

    onset_env = librosa.onset.onset_strength(y=rhythm_mono, sr=sr, aggregate=np.median)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, units="time", trim=False)
    bpm = float(np.atleast_1d(tempo)[0])
    beats = [round(float(b), 4) for b in beats]
    # Уточнюємо BPM за медіанним інтервалом між долями — стабільніше за глобальну оцінку.
    if len(beats) > 8:
        bpm = 60.0 / float(np.median(np.diff(beats)))
    return round(bpm, 1), beats


def estimate_key(harmonic_mono: np.ndarray, sr: int = ANALYSIS_SR) -> dict:
    import librosa

    chroma = librosa.feature.chroma_cqt(y=harmonic_mono, sr=sr)
    profile = chroma.mean(axis=1)
    if not np.any(profile):
        return {"key": None}
    scores = []
    for tonic in range(12):
        rolled = np.roll(profile, -tonic)
        scores.append((float(np.corrcoef(rolled, MAJOR_PROFILE)[0, 1]), tonic, "major"))
        scores.append((float(np.corrcoef(rolled, MINOR_PROFILE)[0, 1]), tonic, "minor"))
    scores.sort(reverse=True)
    best, tonic, mode = scores[0]
    second = scores[1][0]
    short = NOTE_NAMES[tonic] + ("m" if mode == "minor" else "")
    full = f"{NOTE_NAMES_UK[tonic]} {'мінор' if mode == 'minor' else 'мажор'}"
    return {
        "key": short,
        "key_name": full,
        "tonic": tonic,
        "mode": mode,
        # відрив переможця від другого варіанта: < 0.02 — сумнівно, > 0.1 — впевнено
        "confidence": round(max(0.0, min(1.0, (best - second) * 10)), 2),
    }


def click_track(beats: list[float], length: int, sr: int, bpm: float) -> np.ndarray:
    """Стерео-доріжка метронома: короткий «тік» на кожну долю, акцент — кожна 4-та."""
    out = np.zeros(length, dtype=np.float32)
    dur = int(0.035 * sr)
    t = np.arange(dur) / sr
    env = np.exp(-t * 90)
    tick = (np.sin(2 * np.pi * 1500 * t) * env * 0.55).astype(np.float32)
    accent = (np.sin(2 * np.pi * 2200 * t) * env * 0.8).astype(np.float32)
    for i, b in enumerate(beats):
        start = int(b * sr)
        if start >= length:
            break
        snd = accent if i % 4 == 0 else tick
        end = min(length, start + dur)
        out[start:end] += snd[: end - start]
    return np.stack([out, out])

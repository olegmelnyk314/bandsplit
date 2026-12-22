"""Темп, сітка долей, тональність і доріжка метронома."""
from __future__ import annotations

import numpy as np

ANALYSIS_SR = 22050
ANALYSIS_VERSION = 2  # 2 — нейромережі для долей і акордів; старішим пісням інтерфейс пропонує «Перерахувати»
NOTE_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
NOTE_NAMES_UK = ("До", "До♯", "Ре", "Мі♭", "Мі", "Фа", "Фа♯", "Соль", "Ля♭", "Ля", "Сі♭", "Сі")

# Профілі Krumhansl–Kessler
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def to_mono(audio: np.ndarray, sr: int, target_sr: int = ANALYSIS_SR) -> np.ndarray:
    import librosa

    mono = audio.mean(axis=0) if audio.ndim == 2 else audio
    if sr == target_sr:
        return mono.astype(np.float32)
    return librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=target_sr)


def rhythm(mix_mono: np.ndarray, drums_mono: np.ndarray | None, device: str = "cpu") -> dict:
    """Темп, долі, розмір такту й перша доля (22050 Гц). Нейромережа, а якщо не вийшло — старий спосіб."""
    from . import beats

    try:
        out = beats.track(mix_mono, ANALYSIS_SR, device, drums_mono)
        if out["beats"]:
            return out
    except Exception as e:  # noqa: BLE001 — темп не вартий того, щоб зірвати весь розбір
        from .protocol import log

        log(f"Нейромережа долей недоступна ({e}) — рахую темп за сплесками гучності")
    bpm, found = tempo_and_beats(mix_mono if drums_mono is None else drums_mono)
    return {"bpm": bpm, "beats": found, "steady": False, "meter": 4, "downbeat": 0, "meter_conf": 0.0}


def store_rhythm(project: dict, info: dict) -> None:
    project.update(bpm=info["bpm"], beats=info["beats"], meter=info["meter"], downbeat=info["downbeat"],
                   steady=info["steady"], analysis=ANALYSIS_VERSION)


def bar_of(project: dict) -> tuple[int, int]:
    """(доль у такті, номер першої долі): вибір користувача важливіший за визначене програмою."""
    prefs = project.get("prefs") if isinstance(project.get("prefs"), dict) else {}
    meter = prefs.get("meter") or project.get("meter") or 4
    down = prefs.get("downbeat")
    return int(meter), int(project.get("downbeat") or 0 if down is None else down) % int(meter)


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


def click_track(beats: list[float], length: int, sr: int, meter: int = 4, downbeat: int = 0) -> np.ndarray:
    """Стерео-доріжка метронома: короткий «тік» на кожну долю, акцент — на першу долю такту."""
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
        snd = accent if i % meter == downbeat % meter else tick
        end = min(length, start + dur)
        out[start:end] += snd[: end - start]
    return np.stack([out, out])


# ------------------------------------------------------------ присутність ---
# Модель поділу завжди видає всі доріжки, навіть якщо інструмента в пісні немає (тоді там лише
# «просочування» інших інструментів). Міряємо, наскільки доріжка гучна відносно всього міксу
# в кожні пів секунди: справжній інструмент звучить на −3…−12 дБ від міксу, просочування — на −25 дБ і тихіше.
PRESENCE_HOP_S = 0.5
PRESENCE_REL_DB = -18.0  # кадр «активний», якщо доріжка не тихіша за мікс більш ніж на 18 дБ
PRESENCE_ABS_DB = -45.0  # і сама не майже тиша
PRESENCE_MIN_S = 8.0  # інструмент є, якщо активний сумарно хоча б 8 с…
PRESENCE_MIN_FRACTION = 0.04  # …і хоча б 4 % пісні


def _frame_rms(x: np.ndarray, hop: int) -> np.ndarray:
    mono = x.mean(axis=0) if x.ndim == 2 else x
    n = max(1, len(mono) // hop)
    mono = mono[: n * hop] if len(mono) >= hop else np.pad(mono, (0, hop - len(mono)))
    return np.sqrt((mono.reshape(n, hop).astype(np.float64) ** 2).mean(axis=1) + 1e-12)


def presence(stems: dict[str, np.ndarray], mix: np.ndarray, sr: int) -> dict[str, dict]:
    """{назва: {"present": bool, "active": секунди, "segments": [[початок, кінець], ...]}}"""
    hop = int(sr * PRESENCE_HOP_S)
    mix_rms = _frame_rms(mix, hop)
    duration = len(mix_rms) * PRESENCE_HOP_S
    need = min(PRESENCE_MIN_S, 0.25 * duration)  # для коротких фрагментів — чверть тривалості
    out = {}
    for name, data in stems.items():
        rms = _frame_rms(data, hop)[: len(mix_rms)]
        rel = 20 * np.log10(rms / mix_rms[: len(rms)])
        active = (rel > PRESENCE_REL_DB) & (20 * np.log10(rms) > PRESENCE_ABS_DB)
        # згладжування: одиночні «спалахи» просочування не рахуємо (медіана по 3 кадрах)
        if len(active) >= 3:
            padded = np.pad(active.astype(np.int8), 1, mode="edge")
            active = (padded[:-2] + padded[1:-1] + padded[2:]) >= 2
        seconds = float(active.sum()) * PRESENCE_HOP_S
        present = seconds >= need and seconds >= PRESENCE_MIN_FRACTION * duration
        out[name] = {"present": bool(present), "active": round(seconds, 1), "segments": _segments(active)}
    return out


def _segments(active: np.ndarray, gap_s: float = 2.0, min_s: float = 3.0) -> list[list[float]]:
    """Активні кадри → відрізки часу: проміжки до 2 с заповнюємо, відрізки коротші за 3 с відкидаємо."""
    segs: list[list[float]] = []
    start = None
    for i, a in enumerate(list(active) + [False]):
        if a and start is None:
            start = i
        elif not a and start is not None:
            s, e = start * PRESENCE_HOP_S, i * PRESENCE_HOP_S
            if segs and s - segs[-1][1] <= gap_s:
                segs[-1][1] = e
            else:
                segs.append([s, e])
            start = None
    return [[round(s, 1), round(e, 1)] for s, e in segs if e - s >= min_s][:200]

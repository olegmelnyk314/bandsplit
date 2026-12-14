"""Розпізнавання акордів (спрощено: мажор / мінор) для «акорди + текст».

Як працює:
* беремо гармонічні доріжки (гітара, клавішні, бас, інше — без вокалу й ударних, які лише заважають);
* хромаграма (скільки звучить кожної з 12 нот) усереднюється по долях пісні — акорди міняються на долях;
* кожну долю порівнюємо з 24 шаблонами тризвуків, окремо враховуємо найнижчу ноту баса (корінь акорду);
* акорди з тональності пісні отримують невеликий бонус (у поп- і рок-музиці їх більшість);
* далі алгоритм Вітербі знаходить найправдоподібнішу послідовність: акорд не «смикається» на кожній долі.
"""
from __future__ import annotations

import numpy as np

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
SR = 22050
HOP = 1024

CHANGE_PENALTY = 0.4  # «ціна» зміни акорду між долями: менше «мерехтіння» акордів на одну долю
KEY_BONUS = 0.06
BASS_WEIGHT = 0.25
SILENCE_DB = -42.0  # тихіше — «без акорду» (N)


FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
FLAT_MAJOR = {5, 10, 3, 8, 1, 6}
FLAT_MINOR = {2, 7, 0, 5, 10, 3}


def uses_flats(key: dict | None) -> bool:
    if not key or key.get("tonic") is None:
        return False
    return int(key["tonic"]) in (FLAT_MINOR if key.get("mode") == "minor" else FLAT_MAJOR)


def spell(name: str, flats: bool) -> str:
    """«A#» → «Bb» для бемольних тональностей (зберігаємо з дієзами, показуємо як прийнято)."""
    if not flats or len(name) < 2 or name[1] != "#":
        return name
    return FLATS[(NAMES.index(name[:2]))] + name[2:]


def label(state: int) -> str:
    if state == 24:
        return "N"
    return NAMES[state % 12] + ("m" if state >= 12 else "")


def _templates() -> np.ndarray:
    t = np.zeros((24, 12))
    for r in range(12):
        for k, w in ((0, 1.0), (4, 0.8), (7, 0.8)):
            t[r, (r + k) % 12] = w
        for k, w in ((0, 1.0), (3, 0.8), (7, 0.8)):
            t[12 + r, (r + k) % 12] = w
    return t / np.linalg.norm(t, axis=1, keepdims=True)


def diatonic(key: dict | None) -> set[int]:
    """Стани (0–23) акордів тональності: для мажору I ii iii IV V vi, для мінору i III iv v V VI VII."""
    if not key or key.get("tonic") is None:
        return set()
    t = int(key["tonic"])
    if key.get("mode") == "minor":
        majors, minors = (3, 7, 8, 10), (0, 5, 7)
    else:
        majors, minors = (0, 5, 7), (2, 4, 9)
    return {(t + i) % 12 for i in majors} | {12 + (t + i) % 12 for i in minors}


def _sync(feat: np.ndarray, frame_times: np.ndarray, bounds: np.ndarray) -> np.ndarray:
    """Медіана ознак між сусідніми межами (долями)."""
    out = np.zeros((len(bounds) - 1, feat.shape[0]))
    idx = np.searchsorted(frame_times, bounds)
    for i in range(len(bounds) - 1):
        a, b = idx[i], max(idx[i] + 1, idx[i + 1])
        out[i] = np.median(feat[:, a:b], axis=1) if b <= feat.shape[1] else feat[:, min(a, feat.shape[1] - 1)]
    return out


def detect(harmonic: np.ndarray, bass: np.ndarray | None, sr: int, beats: list[float], duration: float,
           key: dict | None = None) -> list[list]:
    """harmonic, bass — моно-сигнали. Повертає [[початок, кінець, "Am"], ...] (без відрізків «N»)."""
    import librosa

    y = librosa.resample(harmonic.astype(np.float32), orig_sr=sr, target_sr=SR) if sr != SR else harmonic
    chroma = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP)
    rms = librosa.feature.rms(y=y, frame_length=2 * HOP, hop_length=HOP)[0]
    n = min(chroma.shape[1], len(rms))
    chroma, rms = chroma[:, :n], rms[:n]
    times = librosa.frames_to_time(np.arange(n), sr=SR, hop_length=HOP)
    bass_chroma = None
    if bass is not None:
        yb = librosa.resample(bass.astype(np.float32), orig_sr=sr, target_sr=SR) if sr != SR else bass
        bass_chroma = librosa.feature.chroma_cqt(y=yb, sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("C1"), n_octaves=3)[:, :n]

    # межі: долі пісні (з продовженням до початку й кінця) або рівні пів секунди
    b = np.array([x for x in beats if 0 <= x < duration], dtype=float)
    if len(b) >= 8:
        step = float(np.median(np.diff(b)))
        head = np.arange(b[0] - step, 0, -step)[::-1]
        tail = np.arange(b[-1] + step, duration, step)
        bounds = np.concatenate([[0.0], head[head > 0.05], b, tail, [duration]])
    else:
        bounds = np.arange(0, duration + 0.5, 0.5)
    bounds = np.unique(np.clip(bounds, 0, duration))
    if len(bounds) < 2:
        return []

    c = _sync(chroma, times, bounds)
    loud = 20 * np.log10(_sync(rms[None], times, bounds)[:, 0] + 1e-9)
    c = c / (np.linalg.norm(c, axis=1, keepdims=True) + 1e-9)
    scores = c @ _templates().T  # (кадри, 24)
    if bass_chroma is not None:
        bc = _sync(bass_chroma, times, bounds)
        bc = bc / (bc.max(axis=1, keepdims=True) + 1e-9)
        scores += BASS_WEIGHT * np.concatenate([bc, bc], axis=1)
    for s in diatonic(key):
        scores[:, s] += KEY_BONUS
    quiet = loud < max(SILENCE_DB, float(np.percentile(loud, 95)) - 30)
    n_score = np.where(quiet, 2.0, 0.0)
    scores = np.concatenate([scores, n_score[:, None]], axis=1)

    path = _viterbi(scores)
    segs: list[list] = []
    for i, s in enumerate(path):
        a, e = float(bounds[i]), float(bounds[i + 1])
        name = label(int(s))
        if segs and segs[-1][2] == name:
            segs[-1][1] = e
        else:
            segs.append([a, e, name])
    out: list[list] = []
    for a, e, n in segs:
        if n == "N":
            continue
        if out and out[-1][2] == n and a - out[-1][1] < 1.0:  # той самий акорд після короткої паузи
            out[-1][1] = round(e, 3)
        else:
            out.append([round(a, 3), round(e, 3), n])
    return out


def _viterbi(scores: np.ndarray) -> list[int]:
    n, k = scores.shape
    cost = scores[0].copy()
    back = np.zeros((n, k), dtype=np.int32)
    for i in range(1, n):
        best_prev = int(np.argmax(cost))
        stay = cost
        switch = cost[best_prev] - CHANGE_PENALTY
        take_switch = switch > stay
        back[i] = np.where(take_switch, best_prev, np.arange(k))
        cost = np.where(take_switch, switch, stay) + scores[i]
    path = [int(np.argmax(cost))]
    for i in range(n - 1, 0, -1):
        path.append(int(back[i, path[-1]]))
    return path[::-1]

"""Долі, темп і розмір такту: нейромережа (neural.beat_logits) + послідовна розшифровка.

1. Мережа для кожної 1/50 с каже, наскільки тут схоже на долю і на першу долю такту.
2. Прихована марковська модель (стани «темп × місце всередині долі», як у Krebs і Böck) знаходить
   найімовірнішу рівну послідовність: долі не зникають у тихих місцях і не «двояться».
3. Час кожної долі уточнюється між кадрами; якщо пісня записана під метроном — долі лягають на
   ідеально рівну сітку, а темп виходить точним (100.0, а не 99.4).
4. Розмір (3/4 чи 4/4) і перша доля — та розкладка, з якою найбільше погоджується мережа.
"""
from __future__ import annotations

import numpy as np

FPS = 50
MIN_BPM, MAX_BPM = 55.0, 210.0
TEMPO_LAMBDA = 100.0  # що більше, то неохочіше змінюється темп між сусідніми долями
OBS_LAMBDA = 16  # «доля» займає 1/16 проміжку між долями
GRID_TOL = 0.035  # с: доля «на сітці», якщо відхиляється не більше
GRID_SHARE = 0.72  # яка частка впевнених долей має лягти на одну сітку, щоб пісню вважати рівною


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30)))


def decode(beat_logits: np.ndarray) -> np.ndarray:
    """Номери кадрів долей (Вітербі по «вказівнику» долі)."""
    prob = np.clip(_sigmoid(beat_logits), 1e-4, 1 - 1e-4)
    lo, hi = int(np.floor(60 * FPS / MAX_BPM)), int(np.ceil(60 * FPS / MIN_BPM))
    periods = np.arange(lo, hi + 1)
    k = len(periods)
    first = np.concatenate([[0], np.cumsum(periods)[:-1]])  # стан «початок долі» для кожного темпу
    last = first + periods - 1
    pos = np.concatenate([np.arange(p) / p for p in periods])
    is_beat = pos < 1.0 / OBS_LAMBDA
    ratio = periods[None, :] / periods[:, None]  # [звідки, куди]
    trans = -TEMPO_LAMBDA * np.abs(ratio - 1)
    trans -= np.log(np.exp(trans).sum(axis=1, keepdims=True))
    log_beat, log_rest = np.log(prob), np.log((1 - prob) / (OBS_LAMBDA - 1))

    n = len(prob)
    back = np.zeros((n, k), dtype=np.int16)  # запам'ятовуємо лише вибір темпу на початку долі
    cost = np.where(is_beat, log_beat[0], log_rest[0])
    cols = np.arange(k)
    for t in range(1, n):
        enter = cost[last][:, None] + trans
        choice = enter.argmax(axis=0)
        back[t] = choice
        new = np.empty_like(cost)
        new[1:] = cost[:-1]
        new[first] = enter[choice, cols]
        cost = new + np.where(is_beat, log_beat[t], log_rest[t])
    state = int(cost.argmax())
    tempo = int(np.searchsorted(first, state, side="right") - 1)
    t = n - 1 - (state - int(first[tempo]))
    out = []
    while t >= 0:
        out.append(t)
        if t == 0:
            break
        tempo = int(back[t][tempo])
        t -= int(periods[tempo])
    return np.array(out[::-1], dtype=int)


def refine(frames: np.ndarray, beat_logits: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(час долей у секундах точніше за кадр, упевненість 0…1): центр ваги піка в межах ±60 мс."""
    prob = _sigmoid(beat_logits)
    times, conf = [], []
    for f in frames:
        a, b = max(0, f - 3), min(len(prob), f + 4)
        if b - a < 2:
            times.append(f / FPS)
            conf.append(0.0)
            continue
        c = a + int(prob[a:b].argmax())
        lo, hi = max(0, c - 2), min(len(prob), c + 3)
        w = prob[lo:hi] ** 2
        strong = float(prob[c])
        times.append((float((np.arange(lo, hi) * w).sum() / w.sum()) if strong > 0.2 else float(f)) / FPS)
        conf.append(strong)
    return np.array(times), np.array(conf)


def _line(idx: np.ndarray, t: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    """Стійка до викидів пряма t ≈ a + b·idx (ітеративно зважені найменші квадрати)."""
    ww = w.copy()
    a = b = 0.0
    for _ in range(12):
        sw = ww.sum() + 1e-9
        mi, mt = (ww * idx).sum() / sw, (ww * t).sum() / sw
        b = float((ww * (idx - mi) * (t - mt)).sum() / ((ww * (idx - mi) ** 2).sum() + 1e-12))
        a = float(mt - b * mi)
        ww = w / np.maximum(1.0, np.abs(t - (a + b * idx)) / 0.012)
    return a, b


def grid(times: np.ndarray, conf: np.ndarray) -> tuple[float, float] | None:
    """(перша доля, період), якщо всю пісню можна покласти на одну рівну сітку; інакше None.

    Записане під метроном лягає на сітку майже цілком, навіть якщо у вступі без ударних мережа
    «почула» інший ритм (наприклад, перебір гітари 4:3). Живе виконання «пливе» і не ляже."""
    n = len(times)
    if n < 16:
        return None
    m = min(16, n - 1)
    base = float(np.median(times[m:] - times[:-m])) / m
    span = float(times[-1] - times[0])
    step = 0.008 * base / span  # щоб за всю пісню сусідні варіанти розійшлись не більш як на 8 мс
    periods = base + np.arange(-int(0.006 * base / step), int(0.006 * base / step) + 1) * step
    w = np.clip(conf, 0.05, 1.0)
    best, best_p = -1.0, base
    for chunk in np.array_split(periods, max(1, len(periods) // 256)):
        r = np.abs((w[None] * np.exp(2j * np.pi * times[None] / chunk[:, None])).sum(axis=1))
        k = int(r.argmax())
        if r[k] > best:
            best, best_p = float(r[k]), float(chunk[k])
    phase = float(np.angle((w * np.exp(2j * np.pi * times / best_p)).sum()) / (2 * np.pi) * best_p)
    k = np.round((times - phase) / best_p)
    err = np.abs(times - phase - k * best_p)
    on = (err < GRID_TOL) & (conf > 0.3)
    if on.sum() < 12 or on.sum() < GRID_SHARE * max(1, int((conf > 0.3).sum())):
        return None
    a, b = _line(k[on], times[on], w[on])
    if float(np.percentile(np.abs(times[on] - a - b * k[on]), 80)) > 0.02:
        return None
    bpm, count = 60.0 / b, span / b
    # програмні сесії майже завжди мають цілий темп: беремо його, якщо за всю пісню розбіжність непомітна
    for unit in (1.0, 0.5):
        near = round(bpm / unit) * unit
        if near > 0 and abs(60.0 / near - b) * count < 0.03:
            mid = float(np.mean(k[on]))
            a += (b - 60.0 / near) * mid
            b = 60.0 / near
            break
    return a, b


def smooth(times: np.ndarray, conf: np.ndarray) -> tuple[np.ndarray, float]:
    """Живе виконання: кожну долю притягуємо до місцевої прямої по 9 долях — прибирає тремтіння мережі."""
    n = len(times)
    idx, w = np.arange(n, dtype=float), np.clip(conf, 0.05, 1.0)
    if n < 8:
        return times, 60.0 / float(np.median(np.diff(times))) if n > 2 else 0.0
    out = times.copy()
    for i in range(n):
        lo, hi = max(0, i - 4), min(n, i + 5)
        a, b = _line(idx[lo:hi], times[lo:hi], w[lo:hi])
        out[i] = a + b * i if conf[i] < 0.2 else 0.5 * times[i] + 0.5 * (a + b * i)
    out = np.maximum.accumulate(out)
    m = min(16, n - 1)
    return out, 60.0 * m / float(np.median(out[m:] - out[:-m]))


def attack_offset(beats: np.ndarray, rhythm: np.ndarray, sr: int) -> float:
    """На скільки секунд зсунути долі, щоб вони припали точно на удар (мережа чує атаку на ~10 мс пізніше)."""
    hop = 64
    n = len(rhythm) // hop
    if n < 1000 or len(beats) < 8:
        return 0.0
    level = np.log1p(1000 * np.sqrt((rhythm[: n * hop].reshape(n, hop).astype(np.float64) ** 2).mean(axis=1)))
    rise = np.maximum(0.0, np.diff(level, prepend=level[:1]))
    reach = int(0.045 * sr / hop)
    at = np.round(beats * sr / hop).astype(int)
    at = at[(at > reach) & (at < n - reach - 1)]
    if len(at) < 8:
        return 0.0
    fold = np.convolve(np.mean([rise[a - reach: a + reach + 1] for a in at], axis=0), [0.25, 0.5, 0.25], mode="same")
    if fold.max() < 3 * np.median(fold) + 1e-9:  # чіткої атаки на долях немає (перебір, пад) — не чіпаємо
        return 0.0
    return float((int(fold.argmax()) - reach) * hop / sr)


def meter_of(frames: np.ndarray, down_logits: np.ndarray) -> tuple[int, int, float]:
    """(доль у такті, номер першої «сильної» долі, упевненість 0…1)."""
    if len(frames) < 12:
        return 4, 0, 0.0
    frames = np.clip(frames, 0, len(down_logits) - 1)
    d = np.array([down_logits[max(0, f - 2): f + 3].max() for f in frames])
    p = np.clip(_sigmoid(d), 0.02, 0.98)
    yes, no = np.log(p), np.log(1 - p)
    best = []
    for m in (3, 4):
        for phase in range(m):
            on = np.arange(len(p)) % m == phase
            best.append(((yes[on].sum() + no[~on].sum()) / len(p), m, phase, float(p[on].mean() - p[~on].mean())))
    best.sort(reverse=True)
    _, m, phase, contrast = best[0]
    if m == 3 and contrast < 0.35:  # 3/4 — лише коли мережа справді впевнена
        _, m, phase, contrast = next(x for x in best if x[1] == 4)
    return m, phase, round(max(0.0, contrast), 2)


def track(mono: np.ndarray, sr: int, device: str = "cpu", rhythm: np.ndarray | None = None) -> dict:
    """{"bpm", "beats", "steady", "meter", "downbeat", "meter_conf"} для всього міксу (22050 Гц, моно).
    rhythm — доріжка ударних (якщо є): по ній долі вирівнюються точно на удари."""
    from . import neural

    beat, down = neural.beat_logits(mono, sr, device)
    return from_logits(beat, down, len(mono) / sr, mono if rhythm is None else rhythm, sr)


def from_logits(beat: np.ndarray, down: np.ndarray, duration: float, rhythm: np.ndarray | None = None, sr: int = 22050) -> dict:
    none = {"bpm": 0.0, "beats": [], "steady": False, "meter": 4, "downbeat": 0, "meter_conf": 0.0}
    if len(beat) < FPS * 3 or float(_sigmoid(beat).max()) < 0.3:
        return none
    times, conf = refine(decode(beat), beat)
    heard = np.flatnonzero(conf > 0.2)  # тишу на початку й у кінці, де мережа долей не чує, відкидаємо
    if len(heard) < 4:
        return none
    lo, hi = int(heard[0]), int(heard[-1]) + 1
    times, conf = times[lo:hi], conf[lo:hi]
    line = grid(times, conf)
    if line:
        a, b = line
        first, last = np.ceil((times[0] - 0.05 - a) / b), np.floor((times[-1] + 0.05 - a) / b)
        beats, bpm = a + b * np.arange(first, last + 1), 60.0 / b
    else:
        beats, bpm = smooth(times, conf)
    m, phase, sure = meter_of(np.round(beats * FPS).astype(int), down)
    if rhythm is not None:
        beats = beats + attack_offset(beats, rhythm, sr)
    ok = (beats >= 0) & (beats < duration)
    skip = int(np.argmax(ok)) if ok.any() else 0  # відкинуті з початку долі зсувають номер першої
    beats = beats[ok]
    return {"bpm": round(float(bpm), 2), "beats": [round(float(b), 4) for b in beats], "steady": line is not None,
            "meter": m, "downbeat": int((phase - skip) % m), "meter_conf": sure}

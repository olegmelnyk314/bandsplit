"""Розпізнавання акордів для доріжки акордів, листа «текст + акорди» й табів.

Як працює:
* нейромережа (neural.chord_log_probs) слухає пісню й для кожного моменту дає ймовірності 170 акордів;
* окремо рахуємо хромаграму гармонічних доріжок (без вокалу й ударних) і найнижчу ноту баса (корінь акорду);
* обидві оцінки зводимо по долях пісні — акорди міняються на долях, найчастіше на першій долі такту;
* акорди з тональності пісні отримують невеликий бонус;
* далі алгоритм Вітербі знаходить найправдоподібнішу послідовність: акорд не «смикається» на кожній долі;
* якщо терції в акорді майже не чути (рок-гітара грає корінь і квінту) — пишемо чесно «D5», а не вгадуємо D чи Dm.
"""
from __future__ import annotations

import numpy as np

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
SR = 22050
HOP = 1024

# вид акорду → (ноти від кореня з вагами, до якого тризвуку зводиться у «простих» акордах)
KINDS = {
    "": ({0: 1.0, 4: 0.8, 7: 0.8}, ""), "m": ({0: 1.0, 3: 0.8, 7: 0.8}, "m"),
    "7": ({0: 1.0, 4: 0.8, 7: 0.7, 10: 0.6}, ""), "m7": ({0: 1.0, 3: 0.8, 7: 0.7, 10: 0.6}, "m"),
    "maj7": ({0: 1.0, 4: 0.8, 7: 0.7, 11: 0.6}, ""), "sus4": ({0: 1.0, 5: 0.8, 7: 0.8}, ""),
    "sus2": ({0: 1.0, 2: 0.8, 7: 0.8}, ""), "dim": ({0: 1.0, 3: 0.8, 6: 0.8}, "m"),
    "m7b5": ({0: 1.0, 3: 0.8, 6: 0.7, 10: 0.6}, "m"), "aug": ({0: 1.0, 4: 0.8, 8: 0.8}, ""),
}
SUFFIXES = tuple(KINDS)
# які класи мережі (neural.QUALITIES) складають кожен вид
FROM_NET = {"": ("maj", "maj6"), "m": ("min", "min6", "minmaj7"), "7": ("7",), "m7": ("min7",), "maj7": ("maj7",),
            "sus4": ("sus4",), "sus2": ("sus2",), "dim": ("dim", "dim7"), "m7b5": ("hdim7",), "aug": ("aug",)}

CHANGE_PENALTY = 2.2  # «ціна» зміни акорду між долями: менше «мерехтіння» акордів на одну долю
BAR_DISCOUNT = 0.9  # на першій долі такту акорд міняється охочіше
KEY_BONUS = 0.35
BASS_WEIGHT = 1.2
CHROMA_WEIGHT = 6.0
# Пауер-акорд («5»): терція не виділяється над рештою «чужих» нот. На перевірених записах це відношення
# у пауер-акордів ≤ 1.22, у справжніх мажорів і мінорів ≥ 1.36 (зазвичай понад 2).
THIRD_MIN, THIRD_SURE = 1.3, 1.8
RARE_PENALTY = {"sus2": 0.8, "aug": 1.0, "m7b5": 0.5, "sus4": 0.3}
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
    """Номер стану (корінь + 12·вид) → назва; останній стан — «без акорду»."""
    if state == 12 * len(SUFFIXES):
        return "N"
    return NAMES[state % 12] + SUFFIXES[state // 12]


def split(name: str) -> tuple[int, str]:
    """«C#m7» → (1, "m7")."""
    n = 2 if len(name) > 1 and name[1] == "#" else 1
    return NAMES.index(name[:n]), name[n:]


def simple(name: str, key: dict | None = None) -> str:
    """«Am7» → «Am», «G7» → «G»: тризвук, яким можна замінити акорд. «D5» — за тональністю пісні."""
    root, suffix = split(name)
    if suffix == "5":
        return NAMES[root] + ("m" if (root, "m") in diatonic(key) else "")
    return NAMES[root] + KINDS.get(suffix, ({}, "m" if suffix.startswith("m") and not suffix.startswith("maj") else ""))[1]


def _templates() -> np.ndarray:
    t = np.zeros((12 * len(SUFFIXES), 12))
    for q, suffix in enumerate(SUFFIXES):
        for r in range(12):
            for k, w in KINDS[suffix][0].items():
                t[12 * q + r, (r + k) % 12] = w
    return t / np.linalg.norm(t, axis=1, keepdims=True)


def diatonic(key: dict | None) -> set[tuple[int, str]]:
    """(корінь, вид) акордів тональності разом із септакордами."""
    if not key or key.get("tonic") is None:
        return set()
    t = int(key["tonic"])
    major = {0: ("", "maj7"), 2: ("m", "m7"), 4: ("m", "m7"), 5: ("", "maj7"), 7: ("", "7"), 9: ("m", "m7"), 11: ("dim", "m7b5")}
    if key.get("mode") == "minor":
        t += 3  # натуральний мінор — ті самі акорди, що й у паралельному мажорі…
    out = {((t + i) % 12, k) for i, kinds in major.items() for k in kinds}
    if key.get("mode") == "minor":  # …плюс мажорна домінанта (E7 у ля мінорі)
        out |= {((t + 4) % 12, k) for k in ("", "7")}
    return out


def _sync(feat: np.ndarray, frame_times: np.ndarray, bounds: np.ndarray) -> np.ndarray:
    """Медіана ознак між сусідніми межами (долями)."""
    out = np.zeros((len(bounds) - 1, feat.shape[0]))
    idx = np.searchsorted(frame_times, bounds)
    for i in range(len(bounds) - 1):
        a, b = idx[i], max(idx[i] + 1, idx[i + 1])
        out[i] = np.median(feat[:, a:b], axis=1) if b <= feat.shape[1] else feat[:, min(a, feat.shape[1] - 1)]
    return out


def _bounds(beats: list[float], duration: float) -> np.ndarray:
    """Межі відрізків: долі пісні (з продовженням до початку й кінця) або рівні пів секунди."""
    b = np.array([x for x in beats if 0 <= x < duration], dtype=float)
    if len(b) >= 8:
        step = float(np.median(np.diff(b)))
        head = np.arange(b[0] - step, 0, -step)[::-1]
        tail = np.arange(b[-1] + step, duration, step)
        out = np.concatenate([[0.0], head[head > 0.05], b, tail, [duration]])
    else:
        out = np.arange(0, duration + 0.5, 0.5)
    return np.unique(np.clip(out, 0, duration))


def _net_scores(mono: np.ndarray, bounds: np.ndarray) -> np.ndarray:
    """(відрізки × (види·12 + 1)): середня лог-імовірність кожного акорду за мережею."""
    from . import neural

    times, lp = neural.chord_log_probs(mono)
    p = np.exp(lp)
    states = np.zeros((len(p), 12 * len(SUFFIXES) + 1))
    for q, suffix in enumerate(SUFFIXES):
        for kind in FROM_NET[suffix]:
            states[:, 12 * q: 12 * q + 12] += p[:, neural.QUALITIES.index(kind) + 14 * np.arange(12)]
    states[:, -1] = p[:, 169]
    logs = np.log(states + 1e-4)
    out = np.zeros((len(bounds) - 1, logs.shape[1]))
    idx = np.searchsorted(times, bounds)
    for i in range(len(out)):
        a, b = min(idx[i], len(logs) - 1), idx[i + 1]
        out[i] = logs[a: max(a + 1, b)].mean(axis=0)
    return out


def detect(harmonic: np.ndarray, bass: np.ndarray | None, sr: int, beats: list[float], duration: float,
           key: dict | None = None, mix: np.ndarray | None = None, bar: tuple[int, int] | None = None) -> list[list]:
    """harmonic, bass, mix — моно-сигнали; bar — (доль у такті, номер першої долі).
    Повертає [[початок, кінець, "Am7"], ...] (без відрізків «N»)."""
    import librosa

    def at22(x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        return librosa.resample(x, orig_sr=sr, target_sr=SR, res_type="soxr_mq") if sr != SR else x

    bounds = _bounds(beats, duration)
    if len(bounds) < 2 or len(harmonic) < SR // 2:
        return []
    y = at22(harmonic)
    chroma = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP)
    rms = librosa.feature.rms(y=y, frame_length=2 * HOP, hop_length=HOP)[0]
    n = min(chroma.shape[1], len(rms))
    chroma, rms = chroma[:, :n], rms[:n]
    times = librosa.frames_to_time(np.arange(n), sr=SR, hop_length=HOP)

    c = _sync(chroma, times, bounds)
    loud = 20 * np.log10(_sync(rms[None], times, bounds)[:, 0] + 1e-9)
    c = c / (np.linalg.norm(c, axis=1, keepdims=True) + 1e-9)
    fit = c @ _templates().T
    scores = CHROMA_WEIGHT * (fit - fit.max(axis=1, keepdims=True))
    if bass is not None:
        bc = librosa.feature.chroma_cqt(y=at22(bass), sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("C1"), n_octaves=3)[:, :n]
        bc = _sync(bc, times, bounds)
        bc = bc / (bc.max(axis=1, keepdims=True) + 1e-9)
        scores += BASS_WEIGHT * (np.tile(bc, (1, len(SUFFIXES))) - 1)
    in_key = diatonic(key)
    for q, suffix in enumerate(SUFFIXES):
        scores[:, 12 * q: 12 * q + 12] -= RARE_PENALTY.get(suffix, 0.0)
        for r in range(12):
            if (r, suffix) in in_key:
                scores[:, 12 * q + r] += KEY_BONUS
    quiet = loud < max(SILENCE_DB, float(np.percentile(loud, 95)) - 30)
    none = np.where(quiet, 6.0, -8.0)[:, None]
    try:
        net = _net_scores(y if mix is None else at22(mix), bounds)
        scores += net[:, :-1]
        none = np.where(quiet, 6.0, net[:, -1] - 2.0)[:, None]
    except Exception as e:  # без мережі акорди теж рахуються, лише за хромаграмою
        from .protocol import log

        log(f"Нейромережа акордів недоступна ({e}) — рахую за хромаграмою")
        scores[:, 24:] -= 1.5
    scores = np.concatenate([scores, none], axis=1)

    penalty = np.full(len(scores), CHANGE_PENALTY)
    if bar and len(beats) >= 8:
        meter, first = bar
        strong = np.array([x for i, x in enumerate(beats) if i % meter == first % meter])
        if len(strong):
            near = np.abs(bounds[:-1, None] - strong[None]).min(axis=1) < 0.02
            penalty[near] -= BAR_DISCOUNT
    path = _viterbi(scores, penalty)

    names = [label(int(s)) for s in path]
    if mix is not None:  # терцію перевіряємо лише на окремих доріжках: у повному міксі її «домальовує» вокал
        names = _check_thirds(names, harmonic if bass is None else _minus(harmonic, bass), at22, bounds, key)
    segs: list[list] = []
    for i, name in enumerate(names):
        a, e = float(bounds[i]), float(bounds[i + 1])
        if segs and segs[-1][2] == name:
            segs[-1][1] = e
        else:
            segs.append([a, e, name])
    out: list[list] = []
    for a, e, n_ in segs:
        if n_ == "N":
            continue
        if out and out[-1][2] == n_ and a - out[-1][1] < 1.0:  # той самий акорд після короткої паузи
            out[-1][1] = round(e, 3)
        else:
            out.append([round(a, 3), round(e, 3), n_])
    return out


def _minus(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = min(len(a), len(b))
    return a[:n] - b[:n]


def _check_thirds(names: list[str], upper: np.ndarray, at22, bounds: np.ndarray, key: dict | None) -> list[str]:
    """Чи справді звучить терція, від якої залежить «мажор чи мінор»? Немає її — «5»; ледь чутна — вирішує тональність.
    upper — гармонічні доріжки без баса: бас грає лише корінь і приховав би терцію."""
    import librosa

    names = list(names)
    if float(np.abs(upper).max(initial=0.0)) < 0.01:
        return names
    ch = librosa.feature.chroma_cqt(y=at22(upper), sr=SR, hop_length=HOP)
    ch = _sync(ch, librosa.frames_to_time(np.arange(ch.shape[1]), sr=SR, hop_length=HOP), bounds)
    ratio = np.full(len(names), np.nan)
    runs, start = [], 0
    for i in range(1, len(names) + 1):
        if i == len(names) or names[i] != names[start]:
            runs.append((start, i))
            start = i
    for a, b in runs:
        if names[a] == "N":
            continue
        r = split(names[a])[0]
        v = ch[a:b].mean(axis=0)
        noise = np.median([v[(r + k) % 12] for k in (1, 2, 5, 6, 8, 9, 10, 11)])
        third = max(v[(r + 3) % 12], v[(r + 4) % 12])
        # на чистих тембрах фон майже нульовий, тож дивимось і на сам рівень терції (у справжніх акордів ≥ 0.35 кореня);
        # згори обмежуємо, щоб одна дуже чиста поява акорду не переважила решту
        ratio[a:b] = 0.1 if third < 0.12 * (v[r] + v[(r + 7) % 12]) / 2 else float(np.clip(third / (noise + 1e-9), 0.1, 4.0))
    roots = np.array([-1 if n == "N" else split(n)[0] for n in names])
    in_key, twin = diatonic(key), {"": "m", "m": "", "7": "m7", "m7": "7"}
    for a, b in runs:
        suffix = "" if names[a] == "N" else split(names[a])[1]
        if names[a] == "N" or suffix not in ("", "m", "7", "m7", "maj7"):
            continue
        typical = float(np.nanmedian(ratio[roots == roots[a]]))  # як цей акорд звучить у пісні загалом
        third, root = float(ratio[a] * typical) ** 0.5, int(roots[a])
        if third < THIRD_MIN:
            names[a:b] = [NAMES[root] + "5"] * (b - a)
        elif third < THIRD_SURE and suffix in twin and (root, suffix) not in in_key and (root, twin[suffix]) in in_key:
            names[a:b] = [NAMES[root] + twin[suffix]] * (b - a)
    return names


def _viterbi(scores: np.ndarray, penalty: np.ndarray) -> list[int]:
    """Найкраща послідовність. Зміна виду за того самого кореня (Am → Am7) дешевша, ніж зміна акорду."""
    n, k = scores.shape
    roots = np.append(np.arange(k - 1) % 12, 12)
    cost = scores[0].copy()
    back = np.zeros((n, k), dtype=np.int32)
    same = [np.flatnonzero(roots == r) for r in range(13)]
    for i in range(1, n):
        best = int(np.argmax(cost))
        take, frm = cost.copy(), np.arange(k)
        for states in same:
            j = int(states[np.argmax(cost[states])])
            alt = cost[j] - 0.7 * penalty[i]
            better = states[alt > take[states]]
            take[better], frm[better] = alt, j
        alt = cost[best] - penalty[i]
        better = alt > take
        take[better], frm[better] = alt, best
        back[i], cost = frm, take + scores[i]
    path = [int(np.argmax(cost))]
    for i in range(n - 1, 0, -1):
        path.append(int(back[i, path[-1]]))
    return path[::-1]

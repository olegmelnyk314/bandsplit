"""Ноти → текстова табулатура (бас і гітара). Автоматична чернетка, розмір 4/4.

Що робимо, щоб таби було реально грати:
* сітка — справжні долі пісні (з аналізу темпу), а не рівний крок від першої долі:
  живий темп «пливе», і рівна сітка за хвилину-дві з'їжджає на пів такту;
* стрій визначаємо за найнижчими нотами (стандарт, Drop D, на пів тону нижче, D standard, 5-струнний бас);
* обертони прибираємо: нота на октаву/дуодециму вище іншої ноти в тому ж акорді — це майже завжди
  гармоніка, а не окремо зіграна нота; в акорді лишаємо найнижчі ноти, не «верхівки»;
* аплікатура — найзручніший шлях по всій партії (алгоритм Вітербі), а не жадібний вибір ноти за нотою;
* порожні шістнадцяті займають один символ — рядки вужчі.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product

from .i18n import N_, tr
from .notes import Note

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@dataclass(frozen=True)
class Tuning:
    name: str
    strings: tuple[int, ...]  # MIDI-висоти відкритих струн, від найнижчої
    max_fret: int


BASS_STANDARD = Tuning(N_("Бас, стандартний стрій (E A D G)"), (28, 33, 38, 43), 20)
BASS_TUNINGS = (
    BASS_STANDARD,
    Tuning(N_("Бас, Drop D (D A D G)"), (26, 33, 38, 43), 20),
    Tuning(N_("Бас, на пів тону нижче (Eb Ab Db Gb)"), (27, 32, 37, 42), 20),
    Tuning(N_("Бас, D standard (D G C F)"), (26, 31, 36, 41), 20),
    Tuning(N_("Бас, 5 струн (B E A D G)"), (23, 28, 33, 38, 43), 20),
)
GUITAR_STANDARD = Tuning(N_("Гітара, стандартний стрій (E A D G B E)"), (40, 45, 50, 55, 59, 64), 22)
GUITAR_TUNINGS = (
    GUITAR_STANDARD,
    Tuning(N_("Гітара, Drop D (D A D G B E)"), (38, 45, 50, 55, 59, 64), 22),
    Tuning(N_("Гітара, на пів тону нижче (Eb Ab Db Gb Bb Eb)"), (39, 44, 49, 54, 58, 63), 22),
    Tuning(N_("Гітара, D standard (D G C F A D)"), (38, 43, 48, 53, 57, 62), 22),
)

STEPS_PER_BEAT = 4
BEATS_PER_BAR = 4
STEPS_PER_BAR = STEPS_PER_BEAT * BEATS_PER_BAR
BARS_PER_LINE = 4
MAX_CHORD = 4  # більше нот одночасно авто-розпізнавання гітари дає здебільшого з обертонів


def _string_label(pitch: int) -> str:
    return NOTE_NAMES[pitch % 12]


# ------------------------------------------------------------------ стрій ---
def choose_tuning(notes: list[Note], tunings: tuple[Tuning, ...]) -> Tuning:
    """Стандартний стрій, якщо майже всі ноти на ньому граються; інакше — стрій,
    чия найнижча відкрита струна збігається з найчастішою «зависокою для стандарту» нотою."""
    if not notes:
        return tunings[0]
    pitches = [n.pitch for n in notes]
    low = tunings[0].strings[0]
    below = [p for p in pitches if p < low]
    if len(below) <= max(4, 0.02 * len(pitches)):  # кілька «зависоких» нот — це просочування баса, не стрій
        return tunings[0]
    counts: dict[int, int] = {}
    for p in below:
        counts[p] = counts.get(p, 0) + 1
    common = max(counts, key=lambda p: (counts[p], -p))

    def cost(t: Tuning) -> tuple[int, int, int]:
        unplayable = sum(1 for p in pitches if p < t.strings[0])
        # найчастіша низька нота як відкрита струна — найприродніший варіант
        return unplayable, 0 if t.strings[0] == common else 1, tunings.index(t)

    return min(tunings[1:], key=cost)


# ------------------------------------------------------------------ сітка ---
def beat_grid(beats: list[float], bpm: float):
    """Повертає функцію «час → номер шістнадцятої» за справжніми долями.
    До першої й після останньої долі сітку продовжуємо з середнім кроком."""
    clean = sorted(b for b in beats if b >= 0)
    if len(clean) < 2:
        step = 60.0 / (bpm or 120.0)
        start = clean[0] if clean else 0.0
        return lambda t: round((t - start) / step * STEPS_PER_BEAT)
    diffs = sorted(b - a for a, b in zip(clean, clean[1:]))
    period = diffs[len(diffs) // 2]

    def to_step(t: float) -> int:
        if t < clean[0]:
            return round((t - clean[0]) / period * STEPS_PER_BEAT)
        if t >= clean[-1]:
            return round(((len(clean) - 1) + (t - clean[-1]) / period) * STEPS_PER_BEAT)
        lo, hi = 0, len(clean) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if clean[mid] <= t:
                lo = mid
            else:
                hi = mid
        frac = (t - clean[lo]) / max(1e-6, clean[lo + 1] - clean[lo])
        return round((lo + frac) * STEPS_PER_BEAT)

    return to_step


def _drop_overtones(pitches: list[int]) -> list[int]:
    """Нота на октаву, дуодециму чи дві октави вище іншої ноти акорду — найімовірніше її обертон."""
    keep: list[int] = []
    for p in sorted(set(pitches)):
        if any(p - q in (12, 19, 24) for q in keep):
            continue
        keep.append(p)
    return keep


def to_grid(notes: list[Note], to_step, mono: bool) -> dict[int, list[int]]:
    """Розкладає ноти по шістнадцятих: {номер кроку: [висоти від нижчої]}."""
    grid: dict[int, list[tuple[int, int]]] = {}
    for n in notes:
        grid.setdefault(to_step(n.start), []).append((n.pitch, n.velocity))
    out: dict[int, list[int]] = {}
    for idx, items in grid.items():
        pitches = [p for p, _ in items]
        if mono:
            # бас: найнижча нота кроку — основний тон; вищі одночасні — гармоніки чи просочування
            out[idx] = [min(pitches)]
        else:
            out[idx] = _drop_overtones(pitches)[:MAX_CHORD]
    if out:  # затакт перед першою долею: зсуваємо так, щоб усе було ≥ 0 і такти лишились цілими
        first = min(out)
        if first < 0:
            shift = math.ceil(-first / STEPS_PER_BAR) * STEPS_PER_BAR
            out = {k + shift: v for k, v in out.items()}
    return out


# ------------------------------------------------------------ аплікатура ---
def _positions(pitch: int, tuning: Tuning) -> list[tuple[int, int]]:
    return [(s, pitch - open_) for s, open_ in enumerate(tuning.strings) if 0 <= pitch - open_ <= tuning.max_fret]


DROP_COST = 12.0  # «ціна» втраченої ноти: краще незручна аплікатура, ніж пропущена нота
MAX_SPAN = 4  # більше ладів між пальцями — майже неграбельно
CANDIDATES = 8  # скільки найкращих варіантів кожного акорду порівнюємо на шляху


def _shape_cost(placed: dict[int, int], dropped: int) -> float:
    fretted = [f for f in placed.values() if f > 0]
    cost = dropped * DROP_COST
    if fretted:
        span = max(fretted) - min(fretted)
        cost += max(0, span - MAX_SPAN) * 6.0 + span * 0.3
        cost += sum(fretted) / len(fretted) * 0.04  # трохи віддаємо перевагу нижнім позиціям
    return cost


def _candidates(pitches: list[int], tuning: Tuning) -> list[tuple[float, dict[int, int]]]:
    """Найзручніші варіанти «нота → струна» для одного акорду (з урахуванням пропущених нот)."""
    options = [_positions(p, tuning) + [None] for p in pitches]
    found: dict[tuple, tuple[float, dict[int, int]]] = {}
    for combo in product(*options):
        strings = [c[0] for c in combo if c is not None]
        if len(strings) != len(set(strings)):
            continue
        placed = {c[0]: c[1] for c in combo if c is not None}
        if not placed and pitches:
            continue
        cost = _shape_cost(placed, sum(1 for c in combo if c is None))
        key = tuple(sorted(placed.items()))
        if key not in found or cost < found[key][0]:
            found[key] = (cost, placed)
    ranked = sorted(found.values(), key=lambda x: x[0])[:CANDIDATES]
    return ranked or [(DROP_COST * len(pitches), {})]


def _hand(placed: dict[int, int]) -> float | None:
    fretted = [f for f in placed.values() if f > 0]
    return sum(fretted) / len(fretted) if fretted else None


def _move_cost(a: dict[int, int], b: dict[int, int]) -> float:
    ha, hb = _hand(a), _hand(b)
    if ha is None or hb is None:
        return 0.0  # відкриті струни/паузи — рука вільна
    jump = abs(ha - hb)
    return jump * 0.8 + (2.0 if jump > 5 else 0.0)


def assign_frets(events: list[list[int]], tuning: Tuning) -> list[dict[int, int]]:
    """Для кожної події (набору висот) — {струна: лад}. Найдешевший шлях по всій партії (Вітербі)."""
    if not events:
        return []
    layers = [_candidates(sorted(set(p))[: len(tuning.strings)], tuning) for p in events]
    cost = [c for c, _ in layers[0]]
    back: list[list[int]] = []
    for prev, cur in zip(layers, layers[1:]):
        new_cost, pointers = [], []
        for c, placed in cur:
            best_j = min(range(len(prev)), key=lambda j: cost[j] + _move_cost(prev[j][1], placed))
            new_cost.append(cost[best_j] + _move_cost(prev[best_j][1], placed) + c)
            pointers.append(best_j)
        cost = new_cost
        back.append(pointers)
    i = min(range(len(cost)), key=cost.__getitem__)
    path = [i]
    for pointers in reversed(back):
        i = pointers[i]
        path.append(i)
    path.reverse()
    return [layers[k][j][1] for k, j in enumerate(path)]


# ---------------------------------------------------------------- рендер ---
def render(notes: list[Note], bpm: float, beats: list[float], tunings: tuple[Tuning, ...], title: str,
           mono: bool) -> str:
    tuning = choose_tuning(notes, tunings)
    header = [
        f"{title}",
        tr("{tuning}. Темп ≈ {bpm} BPM, сітка — шістнадцяті по долях пісні, розмір 4/4.",
           tuning=tr(tuning.name), bpm=f"{bpm:g}"),
        tr("Автоматична чернетка: перевіряйте на слух і правте під себе."),
        "",
    ]
    if not notes or bpm <= 0:
        return "\n".join(header + [tr("(нот не знайдено)"), ""])

    grid = to_grid(notes, beat_grid(beats, bpm), mono)
    steps = sorted(grid)
    frets = dict(zip(steps, assign_frets([grid[s] for s in steps], tuning)))
    n_bars = steps[-1] // STEPS_PER_BAR + 1
    n_strings = len(tuning.strings)

    lines = list(header)
    for first_bar in range(0, n_bars, BARS_PER_LINE):
        bars = range(first_bar, min(n_bars, first_bar + BARS_PER_LINE))
        rows = [f"{_string_label(tuning.strings[s]):<2}|" for s in reversed(range(n_strings))]
        number_line = " " * 3
        for bar in bars:
            bar_cells: list[list[str]] = [[] for _ in range(n_strings)]
            for k in range(STEPS_PER_BAR):
                col = frets.get(bar * STEPS_PER_BAR + k, {})
                # ширина колонки — під найдовший номер ладу в ній; порожня — один символ
                width = max((len(str(f)) for f in col.values()), default=0) + 1
                for r, s in enumerate(reversed(range(n_strings))):
                    f = col.get(s)
                    bar_cells[r].append("-" * width if f is None else f"{f}".ljust(width, "-"))
            bar_width = len("".join(bar_cells[0]))
            number_line += f"{bar + 1:<{bar_width + 1}}"
            for r in range(n_strings):
                rows[r] += "".join(bar_cells[r]) + "|"
        lines.append(number_line.rstrip())
        lines.extend(rows)
        lines.append("")
    return "\n".join(lines)

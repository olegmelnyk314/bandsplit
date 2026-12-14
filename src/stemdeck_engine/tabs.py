"""Ноти → текстова табулатура (бас і гітара). Автоматична чернетка: сітка 1/16, розмір 4/4."""
from __future__ import annotations

from dataclasses import dataclass

from .i18n import N_, tr
from .notes import Note

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@dataclass(frozen=True)
class Tuning:
    name: str
    strings: tuple[int, ...]  # MIDI-висоти відкритих струн, від найнижчої
    max_fret: int


BASS_STANDARD = Tuning(N_("Бас, стандартний стрій (E A D G)"), (28, 33, 38, 43), 20)
GUITAR_STANDARD = Tuning(N_("Гітара, стандартний стрій (E A D G B E)"), (40, 45, 50, 55, 59, 64), 22)

STEPS_PER_BAR = 16
BARS_PER_LINE = 4


def _string_label(pitch: int) -> str:
    return NOTE_NAMES[pitch % 12]


def _positions(pitch: int, tuning: Tuning) -> list[tuple[int, int]]:
    return [(s, pitch - open_) for s, open_ in enumerate(tuning.strings) if 0 <= pitch - open_ <= tuning.max_fret]


DROP_COST = 12.0  # «ціна» втраченої ноти: краще незручна аплікатура, ніж пропущена нота
MAX_SPAN = 4  # більше ладів між пальцями — майже неграбельно


def _chord_cost(placed: dict[int, int], hand: float, dropped: int) -> float:
    fretted = [f for f in placed.values() if f > 0]
    cost = dropped * DROP_COST
    if fretted:
        span = max(fretted) - min(fretted)
        cost += max(0, span - MAX_SPAN) * 6.0 + span * 0.3
        cost += abs(sum(fretted) / len(fretted) - hand) * 0.6
        cost += sum(fretted) * 0.03  # трохи віддаємо перевагу нижнім позиціям
    return cost


def _best_placement(pitches: list[int], tuning: Tuning, hand: float) -> dict[int, int]:
    """Перебір усіх варіантів «нота → струна» (для ≤ 6 нот це кілька тисяч комбінацій)."""
    options = [_positions(p, tuning) for p in pitches]
    best: tuple[float, dict[int, int]] = (float("inf"), {})

    def walk(i: int, placed: dict[int, int], dropped: int) -> None:
        nonlocal best
        if dropped * DROP_COST >= best[0]:
            return
        if i == len(pitches):
            cost = _chord_cost(placed, hand, dropped)
            if cost < best[0]:
                best = (cost, dict(placed))
            return
        for s, f in options[i]:
            if s not in placed:
                placed[s] = f
                walk(i + 1, placed, dropped)
                del placed[s]
        walk(i + 1, placed, dropped + 1)

    walk(0, {}, 0)
    return best[1]


def assign_frets(events: list[list[int]], tuning: Tuning) -> list[dict[int, int]]:
    """Для кожної події (набору висот) — {струна: лад}, рука «пам'ятає» попередню позицію."""
    hand = 3.0
    result: list[dict[int, int]] = []
    for pitches in events:
        chord = sorted(set(pitches), reverse=True)[: len(tuning.strings)]
        used = _best_placement(chord, tuning, hand)
        fretted = [f for f in used.values() if f > 0]
        if fretted:
            hand = hand * 0.5 + (sum(fretted) / len(fretted)) * 0.5
        result.append(used)
    return result


def to_grid(notes: list[Note], bpm: float, beat0: float, mono: bool) -> dict[int, list[int]]:
    """Розкладає ноти по шістнадцятих: {номер кроку: [висоти]}."""
    step = 60.0 / bpm / 4.0
    grid: dict[int, list[tuple[int, int]]] = {}
    for n in notes:
        idx = round((n.start - beat0) / step)
        if idx < 0:
            continue
        grid.setdefault(idx, []).append((n.velocity, n.pitch))
    out: dict[int, list[int]] = {}
    for idx, items in grid.items():
        if mono:
            out[idx] = [max(items)[1]]  # найгучніша
        else:
            out[idx] = [p for _, p in sorted(items, reverse=True)]
    return out


def render(notes: list[Note], bpm: float, beat0: float, tuning: Tuning, title: str, mono: bool) -> str:
    header = [
        f"{title}",
        tr("{tuning}. Темп ≈ {bpm} BPM, сітка — шістнадцяті, розмір 4/4.", tuning=tr(tuning.name), bpm=f"{bpm:g}"),
        tr("Автоматична чернетка: перевіряйте на слух і правте під себе."),
        "",
    ]
    if not notes or bpm <= 0:
        return "\n".join(header + [tr("(нот не знайдено)"), ""])

    grid = to_grid(notes, bpm, beat0, mono)
    steps = sorted(grid)
    frets = dict(zip(steps, assign_frets([grid[s] for s in steps], tuning)))
    n_bars = steps[-1] // STEPS_PER_BAR + 1
    n_strings = len(tuning.strings)
    width = 3 if any(f >= 10 for m in frets.values() for f in m.values()) else 2

    lines = list(header)
    for first_bar in range(0, n_bars, BARS_PER_LINE):
        bars = range(first_bar, min(n_bars, first_bar + BARS_PER_LINE))
        number_line = "  "
        rows = [f"{_string_label(tuning.strings[s]):<2}|" for s in reversed(range(n_strings))]
        for bar in bars:
            number_line += f" {bar + 1:<{STEPS_PER_BAR * width}}"
            for r, s in enumerate(reversed(range(n_strings))):
                cells = []
                for k in range(STEPS_PER_BAR):
                    f = frets.get(bar * STEPS_PER_BAR + k, {}).get(s)
                    cells.append(("-" * width) if f is None else f"{f}".ljust(width, "-"))
                rows[r] += "".join(cells) + "|"
        lines.append(number_line.rstrip())
        lines.extend(rows)
        lines.append("")
    return "\n".join(lines)

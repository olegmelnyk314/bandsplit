"""Ноти → текстова табулатура (бас і гітара). Автоматична чернетка.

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

VERSION = 3  # 2 — простий варіант з акордами, чистка нот, позиційна аплікатура; 3 — справжні такти й септакорди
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
def beat_grid(beats: list[float], bpm: float, bar: tuple[int, int] = (BEATS_PER_BAR, 0)):
    """Повертає функцію «час → номер шістнадцятої» за справжніми долями.
    bar = (доль у такті, номер першої сильної долі): з неї починається такт, раніші долі — затакт.
    До першої й після останньої долі сітку продовжуємо з середнім кроком."""
    lead = (-bar[1] % bar[0]) * STEPS_PER_BEAT  # скільки кроків такту «минуло» до першої визначеної долі
    clean = sorted(b for b in beats if b >= 0)
    if len(clean) < 2:
        step = 60.0 / (bpm or 120.0)
        start = clean[0] if clean else 0.0
        return lambda t: lead + round((t - start) / step * STEPS_PER_BEAT)
    diffs = sorted(b - a for a, b in zip(clean, clean[1:]))
    period = diffs[len(diffs) // 2]

    def to_step(t: float) -> int:
        if t < clean[0]:
            return lead + round((t - clean[0]) / period * STEPS_PER_BEAT)
        if t >= clean[-1]:
            return lead + round(((len(clean) - 1) + (t - clean[-1]) / period) * STEPS_PER_BEAT)
        lo, hi = 0, len(clean) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if clean[mid] <= t:
                lo = mid
            else:
                hi = mid
        frac = (t - clean[lo]) / max(1e-6, clean[lo + 1] - clean[lo])
        return lead + round((lo + frac) * STEPS_PER_BEAT)

    return to_step


def _drop_overtones(pitches: list[int]) -> list[int]:
    """Нота на октаву, дуодециму чи дві октави вище іншої ноти акорду — найімовірніше її обертон."""
    keep: list[int] = []
    for p in sorted(set(pitches)):
        if any(p - q in (12, 19, 24) for q in keep):
            continue
        keep.append(p)
    return keep


MIN_DUR = 0.07  # с; коротші ноти — здебільшого клацання медіатора й просочування з інших доріжок


def clean_notes(notes: list[Note], mono: bool) -> list[Note]:
    """Прибирає короткі й тихі ноти (найчастіше — помилки розпізнавання)."""
    if not notes:
        return notes
    vel = sorted(n.velocity for n in notes)
    floor = vel[int(len(vel) * (0.15 if mono else 0.3))]
    return [n for n in notes if n.end - n.start >= MIN_DUR and n.velocity >= floor]


def to_grid(notes: list[Note], to_step, mono: bool, per_bar: int = STEPS_PER_BAR) -> dict[int, list[int]]:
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
            shift = math.ceil(-first / per_bar) * per_bar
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
        cost += sum(fretted) / len(fretted) * 0.15  # віддаємо перевагу нижнім позиціям
        cost += sum(max(0, f - 12) for f in fretted) * 0.5  # вище 12-го ладу — лише якщо інакше ніяк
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
    # рука тримає позицію: дрібні зсуви дешеві, стрибки по грифу — дорогі
    return 0.0 if jump <= 1 else jump * 1.5 + (4.0 if jump > 4 else 0.0)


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


# ------------------------------------------------------- простий варіант ---
# зручні відкриті аплікатури: струни від 6-ї (низька E) до 1-ї; None — не грати
_X = None
OPEN_SHAPES = {
    "C": (_X, 3, 2, 0, 1, 0), "D": (_X, _X, 0, 2, 3, 2), "G": (3, 2, 0, 0, 0, 3), "Dm": (_X, _X, 0, 2, 3, 1),
    "C7": (_X, 3, 2, 3, 1, 0), "Cmaj7": (_X, 3, 2, 0, 0, 0), "D7": (_X, _X, 0, 2, 1, 2), "Dm7": (_X, _X, 0, 2, 1, 1),
    "Dmaj7": (_X, _X, 0, 2, 2, 2), "Dsus4": (_X, _X, 0, 2, 3, 3), "Dsus2": (_X, _X, 0, 2, 3, 0), "G7": (3, 2, 0, 0, 0, 1),
    "D5": (_X, _X, 0, 2, 3, _X),
    "Gmaj7": (3, 2, 0, 0, 0, 2), "B7": (_X, 2, 1, 2, 0, 2), "Fmaj7": (_X, _X, 3, 2, 1, 0),
}
# форми, які можна пересувати по грифу: лади відносно баре (корінь на 6-й струні — форма E, на 5-й — форма A)
FORMS_E = {
    "": (0, 2, 2, 1, 0, 0), "m": (0, 2, 2, 0, 0, 0), "7": (0, 2, 0, 1, 0, 0), "m7": (0, 2, 0, 0, 0, 0),
    "maj7": (0, 2, 1, 1, 0, 0), "sus4": (0, 2, 2, 2, 0, 0), "5": (0, 2, 2, _X, _X, _X), "aug": (0, 3, 2, 1, 1, 0),
}
FORMS_A = {
    "": (_X, 0, 2, 2, 2, 0), "m": (_X, 0, 2, 2, 1, 0), "7": (_X, 0, 2, 0, 2, 0), "m7": (_X, 0, 2, 0, 1, 0),
    "maj7": (_X, 0, 2, 1, 2, 0), "sus4": (_X, 0, 2, 2, 3, 0), "sus2": (_X, 0, 2, 2, 0, 0), "5": (_X, 0, 2, 2, _X, _X),
    "dim": (_X, 0, 1, 2, 1, _X), "m7b5": (_X, 0, 1, 0, 1, _X),
}


def chord_shape(name: str) -> tuple[int | None, ...]:
    """Аплікатура акорду в стандартному строї: відкрита або баре (форма E чи A — що нижче на грифі)."""
    from .chords import simple, split

    if name in OPEN_SHAPES:
        return OPEN_SHAPES[name]
    root, suffix = split(name)
    if suffix not in FORMS_E and suffix not in FORMS_A:  # рідкісний акорд — показуємо його тризвук
        root, suffix = split(simple(name))
    options = [(fret, form[suffix]) for fret, form in (((root - 4) % 12, FORMS_E), ((root - 9) % 12, FORMS_A)) if suffix in form]
    fret, form = min(options, key=lambda o: o[0])
    return tuple(None if f is None else fret + f for f in form)


def _spell(name: str, flats: bool) -> str:
    if not flats or "#" not in name:
        return name
    flat = {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb"}
    root = name[:2]
    return flat.get(root, root) + name[2:]


def chords_section(chord_list: list[list], beats: list[float], flats: bool, bar: tuple[int, int] = (BEATS_PER_BAR, 0)) -> list[str]:
    """Блок «Простий варіант»: як затискати кожен акорд + акорди по тактах."""
    if not chord_list:
        return []
    meter, first = bar
    names: list[str] = []
    for c in chord_list:
        if c[2] not in names:
            names.append(c[2])
    out = [tr("ПРОСТИЙ ВАРІАНТ — АКОРДИ (для початківців: грайте їх рівним боєм, по {n} удари на такт)", n=meter),
           tr("Аплікатури — для звичайного строю (E A D G B E); x — струну не грати."), ""]
    # аплікатури: по 8 акордів у рядку, кожен — стовпчик ладів
    labels = ["e", "B", "G", "D", "A", "E"]
    for k in range(0, len(names), 8):
        part = names[k:k + 8]
        shapes = [chord_shape(n) for n in part]
        width = [max(len(_spell(n, flats)), 3) + 2 for n in part]
        out.append("   " + "".join(f"{_spell(n, flats):<{w}}" for n, w in zip(part, width)).rstrip())
        for r, string in enumerate(range(5, -1, -1)):
            row = f"{labels[r]} |"
            for sh, w in zip(shapes, width):
                f = sh[string]
                row += f"-{'x' if f is None else f}".ljust(w, "-")
            out.append(row + "|")
        out.append("")
    # акорди по тактах
    if len(beats) > 8:
        starts = (beats[:1] if first else []) + beats[first::meter]  # неповний перший такт — затакт
        beat = (beats[-1] - beats[0]) / (len(beats) - 1)
        bars = []
        for i, a in enumerate(starts):
            b = starts[i + 1] if i + 1 < len(starts) else a + (beats[-1] - beats[-2]) * meter
            seq: list[str] = []
            cover: dict[str, float] = {}
            for c in chord_list:
                ov = min(c[1], b) - max(c[0], a)
                if ov > 0:
                    cover[c[2]] = cover.get(c[2], 0.0) + ov
            # для початківця: лише акорди, що звучать хоча б долю, і не більше двох на такт
            keep = sorted((n for n, d in cover.items() if d >= beat * 0.9), key=lambda n: -cover[n])[:2]
            for c in chord_list:
                if c[2] in keep and min(c[1], b) - max(c[0], a) > 0 and c[2] not in seq:
                    seq.append(c[2])
            bars.append(" ".join(_spell(n, flats) for n in seq) or "%")
    else:
        bars = [_spell(c[2], flats) for c in chord_list]
    out.append(tr("Акорди по тактах:"))
    for i in range(0, len(bars), 8):
        out.append(f"{i + 1:>4}  | " + " | ".join(f"{b:<7}" for b in bars[i:i + 8]) + " |")
    out += ["", tr("ТОЧНИЙ ВАРІАНТ — НОТИ (автоматично; перевіряйте на слух)"), ""]
    return out


# ---------------------------------------------------------------- рендер ---
def render(notes: list[Note], bpm: float, beats: list[float], tunings: tuple[Tuning, ...], title: str,
           mono: bool, chord_list: list[list] | None = None, flats: bool = False,
           bar: tuple[int, int] = (BEATS_PER_BAR, 0)) -> str:
    per_bar = STEPS_PER_BEAT * bar[0]
    notes = clean_notes(notes, mono)
    tuning = choose_tuning(notes, tunings)
    header = [
        f"{title}",
        tr("{tuning}. Темп ≈ {bpm} BPM, сітка — шістнадцяті по долях пісні, розмір {m}/4.",
           tuning=tr(tuning.name), m=bar[0], bpm=f"{bpm:g}"),
        tr("Автоматична чернетка: перевіряйте на слух і правте під себе."),
        "",
    ]
    if not mono and chord_list:
        header += chords_section(chord_list, beats, flats, bar)
    if not notes or bpm <= 0:
        return "\n".join(header + [tr("(нот не знайдено)"), ""])

    grid = to_grid(notes, beat_grid(beats, bpm, bar), mono, per_bar)
    steps = sorted(grid)
    frets = dict(zip(steps, assign_frets([grid[s] for s in steps], tuning)))
    n_bars = steps[-1] // per_bar + 1
    n_strings = len(tuning.strings)

    lines = list(header)
    for first_bar in range(0, n_bars, BARS_PER_LINE):
        bars = range(first_bar, min(n_bars, first_bar + BARS_PER_LINE))
        rows = [f"{_string_label(tuning.strings[s]):<2}|" for s in reversed(range(n_strings))]
        number_line = " " * 3
        for num in bars:
            bar_cells: list[list[str]] = [[] for _ in range(n_strings)]
            for k in range(per_bar):
                col = frets.get(num * per_bar + k, {})
                # ширина колонки — під найдовший номер ладу в ній; порожня — один символ
                width = max((len(str(f)) for f in col.values()), default=0) + 1
                for r, s in enumerate(reversed(range(n_strings))):
                    f = col.get(s)
                    bar_cells[r].append("-" * width if f is None else f"{f}".ljust(width, "-"))
            bar_width = len("".join(bar_cells[0]))
            number_line += f"{num + 1:<{bar_width + 1}}"
            for r in range(n_strings):
                rows[r] += "".join(bar_cells[r]) + "|"
        lines.append(number_line.rstrip())
        lines.extend(rows)
        lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------- ударні ---
DRUM_ROWS = (("HH", 42), ("SD", 38), ("BD", 36))  # хет, малий, бочка (GM)


def render_drums(notes: list[Note], bpm: float, beats: list[float], title: str,
                 bar: tuple[int, int] = (BEATS_PER_BAR, 0)) -> str:
    """Ударні текстом, як у барабанних табах: рядок на інструмент, шістнадцяті по долях пісні.
    x — хет, o — удар (малий / бочка), g — тихий «привид» на малому, X / O — акцент."""
    per_bar = STEPS_PER_BEAT * bar[0]
    header = [
        title,
        tr("Ударні. Темп ≈ {bpm} BPM, сітка — шістнадцяті по долях пісні, розмір {m}/4.", m=bar[0], bpm=f"{bpm:g}"),
        tr("HH — хай-хет, SD — малий барабан, BD — бочка. x / o — удар, X / O — акцент, g — тихий удар."),
        tr("Тарілки (crash, ride) і томи поки не розпізнаються. Автоматична чернетка: перевіряйте на слух."),
        "",
    ]
    if not notes or bpm <= 0:
        return "\n".join(header + [tr("(нот не знайдено)"), ""])
    to_step = beat_grid(beats, bpm, bar)
    grid: dict[int, dict[int, int]] = {}
    for n in notes:
        cell = grid.setdefault(to_step(n.start), {})
        cell[n.pitch] = max(cell.get(n.pitch, 0), n.velocity)
    first = min(grid)
    if first < 0:  # затакт: такти лишаються цілими
        shift = math.ceil(-first / per_bar) * per_bar
        grid = {k + shift: v for k, v in grid.items()}
    vels = sorted(v for cell in grid.values() for v in cell.values())
    mid = vels[len(vels) // 2] if vels else 64
    # акцент / тихий удар — лише коли сила помітно відрізняється від звичайної
    loud = max(vels[int(len(vels) * 0.85)], mid * 1.2) if vels else 127
    soft = min(vels[int(len(vels) * 0.12)], mid * 0.7) if vels else 0

    def mark(pitch: int, vel: int) -> str:
        if pitch == 42:
            return "X" if vel >= loud and vel > mid else "x"
        if pitch == 38 and vel <= soft and vel < mid:
            return "g"
        return "O" if vel >= loud and vel > mid else "o"

    n_bars = max(grid) // per_bar + 1
    count = "".join(f"{b + 1}" + "." * (STEPS_PER_BEAT - 1) for b in range(bar[0]))
    lines = list(header)
    for first_bar in range(0, n_bars, BARS_PER_LINE):
        bars = range(first_bar, min(n_bars, first_bar + BARS_PER_LINE))
        number_line = "   " + "".join(f"{num + 1:<{per_bar + 1}}" for num in bars)
        count_line = "   " + "".join(count + " " for _ in bars)
        rows = []
        for label, pitch in DRUM_ROWS:
            row = f"{label}|"
            for num in bars:
                for k in range(per_bar):
                    vel = grid.get(num * per_bar + k, {}).get(pitch)
                    row += "-" if vel is None else mark(pitch, vel)
                row += "|"
            rows.append(row)
        lines += [number_line.rstrip(), count_line.rstrip(), *rows, ""]
    return "\n".join(lines)

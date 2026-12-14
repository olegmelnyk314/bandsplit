"""Спільний тип нот і запис MIDI-файлів (через pretty_midi)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Note:
    start: float  # секунди
    end: float
    pitch: int  # MIDI 0..127
    velocity: int  # 1..127


# General MIDI: програма (інструмент) і чи це канал ударних
GM_PROGRAMS = {
    "bass": 33,  # Electric Bass (finger)
    "guitar": 27,  # Electric Guitar (clean)
    "piano": 0,  # Acoustic Grand Piano
    "vocals": 53,  # Voice Oohs
    "other": 48,  # String Ensemble
}

DRUM_KICK, DRUM_SNARE, DRUM_HAT = 36, 38, 42


def write_midi(path: Path, notes: list[Note], bpm: float, name: str, is_drum: bool = False, program: int = 0) -> None:
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(initial_tempo=float(bpm) if bpm and bpm > 0 else 120.0)
    # Назви доріжок у MIDI-файлі мають бути в latin-1, тому кирилицю замінюємо
    safe_name = name.encode("latin-1", "replace").decode("latin-1")
    inst = pretty_midi.Instrument(program=0 if is_drum else program, is_drum=is_drum, name=safe_name)
    for n in notes:
        inst.notes.append(pretty_midi.Note(velocity=int(n.velocity), pitch=int(n.pitch), start=float(n.start), end=float(n.end)))
    pm.instruments.append(inst)
    path.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(path))


def make_monophonic(notes: list[Note], min_len: float = 0.06) -> list[Note]:
    """Одна нота в кожен момент (для баса й вокалу): нова нота обрізає попередню."""
    result: list[Note] = []
    for n in sorted(notes, key=lambda x: (x.start, -x.velocity)):
        if result and n.start < result[-1].end:
            prev = result[-1]
            if n.start - prev.start < 0.03:  # майже одночасні — лишаємо гучнішу
                if n.velocity > prev.velocity:
                    result[-1] = n
                continue
            result[-1] = Note(prev.start, n.start, prev.pitch, prev.velocity)
        result.append(n)
    return [n for n in result if n.end - n.start >= min_len]


def read_midi(path: Path) -> list[Note]:
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(str(path))
    out = [Note(float(n.start), float(n.end), int(n.pitch), int(n.velocity)) for inst in pm.instruments for n in inst.notes]
    return sorted(out, key=lambda n: (n.start, n.pitch))

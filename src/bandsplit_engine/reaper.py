"""Генерація проєкту REAPER (.rpp): кожен стем — окрема доріжка, MIDI — вбудованими подіями."""
from __future__ import annotations

from dataclasses import dataclass, field

from .notes import Note

PPQ = 960


@dataclass
class AudioTrack:
    name: str
    file: str  # шлях відносно папки проєкту
    color: str  # "#rrggbb"
    muted: bool = False


@dataclass
class MidiTrack:
    name: str
    notes: list[Note]
    color: str
    is_drum: bool = False
    muted: bool = False
    extra: dict = field(default_factory=dict)


def _q(text: str) -> str:
    """Рядок у лапках для .rpp (REAPER не має екранування — міняємо подвійні лапки)."""
    return '"' + text.replace('"', "'") + '"'


def _color(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16) | 0x1000000


# Тип джерела має відповідати формату: FLAC, оголошений як WAVE, REAPER показує офлайн (без хвилі).
SOURCE_TYPES = {".wav": "WAVE", ".flac": "FLAC", ".mp3": "MP3", ".ogg": "VORBIS"}


def _source_type(path: str) -> str:
    ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return SOURCE_TYPES.get(ext, "WAVE")


def midi_events(notes: list[Note], bpm: float, length: float, channel: int) -> list[str]:
    """Події MIDI-елемента у форматі REAPER: `E <дельта у тіках> <статус> <нота> <швидкість>`."""
    def ticks(t: float) -> int:
        return max(0, round(t * bpm / 60.0 * PPQ))

    raw: list[tuple[int, int, int, int]] = []  # (тік, порядок: 0 = off раніше on, статус, нота, швидк.)
    for n in notes:
        raw.append((ticks(n.end), 0, 0x80 | channel, n.pitch, 0))
        raw.append((ticks(n.start), 1, 0x90 | channel, n.pitch, max(1, min(127, n.velocity))))
    raw.sort(key=lambda e: (e[0], e[1]))
    lines, prev = [], 0
    for tick, _, status, pitch, vel in [(t, o, s, p, v) for t, o, s, p, v in raw]:
        lines.append(f"E {tick - prev} {status:02x} {pitch:02x} {vel:02x}")
        prev = tick
    end = max(ticks(length), prev)
    lines.append(f"E {end - prev} b0 7b 00")
    return lines


def build_project(title: str, bpm: float, length: float, audio: list[AudioTrack], midi: list[MidiTrack],
                  meter: int = 4) -> str:
    bpm = bpm if bpm and bpm > 0 else 120.0
    out = [
        '<REAPER_PROJECT 0.1 "7.0/x64" 0',
        f"  TEMPO {bpm:g} {meter} 4",
        "  SAMPLERATE 44100 0 0",
        "  <NOTES 0 2",
        f"    |BandSplit: {title}",
        "  >",
    ]

    def track_head(name: str, color: str, muted: bool) -> list[str]:
        return [
            "  <TRACK",
            f"    NAME {_q(name)}",
            f"    PEAKCOL {_color(color)}",
            "    VOLPAN 1 0 -1 -1 1",
            f"    MUTESOLO {1 if muted else 0} 0 0",
        ]

    for t in audio:
        out += track_head(t.name, t.color, t.muted)
        out += [
            "    <ITEM",
            "      POSITION 0",
            f"      LENGTH {length:.6f}",
            f"      NAME {_q(t.file.replace(chr(92), '/').split('/')[-1])}",
            f"      <SOURCE {_source_type(t.file)}",
            f"        FILE {_q(t.file)}",
            "      >",
            "    >",
            "  >",
        ]
    for t in midi:
        out += track_head(t.name, t.color, t.muted)
        out += [
            "    <ITEM",
            "      POSITION 0",
            f"      LENGTH {length:.6f}",
            f"      NAME {_q(t.name)}",
            "      <SOURCE MIDI",
            f"        HASDATA 1 {PPQ} QN",
        ]
        out += ["        " + e for e in midi_events(t.notes, bpm, length, 9 if t.is_drum else 0)]
        out += ["      >", "    >", "  >"]
    out.append(">")
    return "\n".join(out) + "\n"

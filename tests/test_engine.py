"""Тести чистої логіки рушія (без torch): таби, REAPER, ноти. Запуск середовищем рушія:
    %LOCALAPPDATA%\\StemDeck\\runtime\\env\\Scripts\\python.exe -m unittest discover -s tests -p "test_engine.py"
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stemdeck_engine import reaper, tabs  # noqa: E402
from stemdeck_engine.notes import Note, make_monophonic  # noqa: E402


class TabsTests(unittest.TestCase):
    def test_open_strings_and_frets(self):
        # E1 (28) — відкрита 4-та струна баса, A1 (33) — відкрита 3-тя, C2 (36) — 3-й лад на A
        notes = [Note(0.0, 0.2, 28, 100), Note(0.5, 0.7, 33, 100), Note(1.0, 1.2, 36, 100)]
        text = tabs.render(notes, 120.0, 0.0, tabs.BASS_STANDARD, "T", mono=True)
        lines = text.splitlines()
        e_line = next(line for line in lines if line.startswith("E "))
        a_line = next(line for line in lines if line.startswith("A "))
        self.assertTrue(e_line[3:].startswith("0"))  # перша шістнадцята
        self.assertIn("0", a_line)
        self.assertIn("3", a_line)

    def test_grid_mono_keeps_loudest(self):
        grid = tabs.to_grid([Note(0, .1, 40, 50), Note(0.01, .1, 45, 90)], 120, 0, mono=True)
        self.assertEqual(grid, {0: [45]})

    def test_open_e_minor_chord(self):
        # Em: 0-2-2-0-0-0 (струни від низької E до високої e)
        frets = tabs.assign_frets([[40, 47, 52, 55, 59, 64]], tabs.GUITAR_STANDARD)[0]
        self.assertEqual(frets, {0: 0, 1: 2, 2: 2, 3: 0, 4: 0, 5: 0})

    def test_barre_f_chord_is_playable(self):
        # F-баре: 1-3-3-2-1-1
        frets = tabs.assign_frets([[41, 48, 53, 57, 60, 65]], tabs.GUITAR_STANDARD)[0]
        self.assertEqual(len(frets), 6)
        fretted = [f for f in frets.values() if f > 0]
        self.assertLessEqual(max(fretted) - min(fretted), 4)

    def test_out_of_range_note_skipped(self):
        frets = tabs.assign_frets([[10]], tabs.BASS_STANDARD)[0]
        self.assertEqual(frets, {})

    def test_empty(self):
        self.assertIn("нот не знайдено", tabs.render([], 120, 0, tabs.BASS_STANDARD, "T", True))


class ReaperTests(unittest.TestCase):
    def test_project_structure(self):
        text = reaper.build_project(
            'Пісня "X"', 100.0, 10.0,
            [reaper.AudioTrack("Вокал", "stems\\vocals.wav", "#ff5c8a"), reaper.AudioTrack("Клік", "click.flac", "#999999", muted=True)],
            [reaper.MidiTrack("Ударні (MIDI)", [Note(0.0, 0.1, 36, 100)], "#ffc531", is_drum=True)],
        )
        self.assertTrue(text.startswith("<REAPER_PROJECT"))
        self.assertEqual(text.count("<TRACK"), 3)
        self.assertEqual(text.count("<"), text.count("\n>") + text.count(" >"))  # усі блоки закриті
        self.assertIn('FILE "stems\\vocals.wav"', text)
        self.assertIn("MUTESOLO 1 0 0", text)
        self.assertIn("TEMPO 100 4 4", text)
        self.assertEqual(reaper._q('a "b"'), "\"a 'b'\"")  # подвійні лапки в назвах замінено

    def test_midi_events_timing(self):
        # 120 BPM: 0.5 с = 1 чверть = 960 тіків; ударні — канал 10 (0x99)
        ev = reaper.midi_events([Note(0.5, 1.0, 36, 100)], 120.0, 2.0, channel=9)
        self.assertEqual(ev[0], "E 960 99 24 64")
        self.assertEqual(ev[1], "E 960 89 24 00")
        self.assertEqual(ev[-1], "E 1920 b0 7b 00")

    def test_color(self):
        self.assertEqual(reaper._color("#010203"), 0x01 | (0x02 << 8) | (0x03 << 16) | 0x1000000)


class NotesTests(unittest.TestCase):
    def test_monophonic_truncates_overlap(self):
        out = make_monophonic([Note(0.0, 1.0, 40, 80), Note(0.5, 1.2, 43, 80)])
        self.assertEqual([(n.start, n.end, n.pitch) for n in out], [(0.0, 0.5, 40), (0.5, 1.2, 43)])

    def test_monophonic_drops_tiny(self):
        out = make_monophonic([Note(0.0, 0.02, 40, 80), Note(1.0, 1.5, 43, 80)])
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()

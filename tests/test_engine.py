"""Тести чистої логіки рушія (без torch): таби, REAPER, ноти. Запуск середовищем рушія:
    %LOCALAPPDATA%\\BandSplit\\runtime\\env\\Scripts\\python.exe -m unittest discover -s tests -p "test_engine.py"
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bandsplit_engine import reaper, tabs  # noqa: E402
from bandsplit_engine.notes import Note, make_monophonic  # noqa: E402


class TabsTests(unittest.TestCase):
    def test_open_strings_and_frets(self):
        # E1 (28) — відкрита 4-та струна баса, A1 (33) — відкрита 3-тя, C2 (36) — 3-й лад на A
        notes = [Note(0.0, 0.2, 28, 100), Note(0.5, 0.7, 33, 100), Note(1.0, 1.2, 36, 100)]
        text = tabs.render(notes, 120.0, [0.0, 0.5, 1.0, 1.5], tabs.BASS_TUNINGS, "T", mono=True)
        lines = text.splitlines()
        e_line = next(line for line in lines if line.startswith("E "))
        a_line = next(line for line in lines if line.startswith("A "))
        self.assertTrue(e_line[3:].startswith("0"))  # перша шістнадцята
        self.assertIn("0", a_line)
        self.assertIn("3", a_line)

    def test_grid_mono_keeps_lowest(self):
        # бас: найнижча нота — основний тон, вища одночасна — гармоніка
        grid = tabs.to_grid([Note(0, .1, 40, 50), Note(0.01, .1, 52, 90)], tabs.beat_grid([0, .5, 1], 120), mono=True)
        self.assertEqual(grid, {0: [40]})

    def test_grid_follows_real_beats(self):
        # темп «пливе»: долі все рідші. Нота на 20-й долі має лягти рівно на неї, а не з'їхати
        beats, t = [], 0.0
        for i in range(24):
            beats.append(t)
            t += 0.5 + i * 0.004
        grid = tabs.to_grid([Note(beats[20], beats[20] + .2, 40, 80)], tabs.beat_grid(beats, 120), mono=True)
        self.assertEqual(list(grid), [20 * tabs.STEPS_PER_BEAT])

    def test_overtones_dropped_from_chord(self):
        # E2 + E3 (октава) + B3 (дуодецима) + G#3 (терція — справжня нота акорду)
        self.assertEqual(tabs._drop_overtones([40, 52, 59, 56]), [40, 56])

    def test_tuning_detection(self):
        eb = [Note(i * .5, i * .5 + .3, p, 90) for i, p in enumerate([27, 27, 34, 27, 32, 27, 39] * 5)]
        self.assertIn("Eb", tabs.choose_tuning(eb, tabs.BASS_TUNINGS).name)
        drop = [Note(i * .5, i * .5 + .3, p, 90) for i, p in enumerate([26, 26, 33, 38, 26, 45] * 5)]
        self.assertIn("Drop D", tabs.choose_tuning(drop, tabs.BASS_TUNINGS).name)
        std = [Note(i * .5, i * .5 + .3, p, 90) for i, p in enumerate([28, 31, 33, 35, 40] * 5)]
        self.assertIs(tabs.choose_tuning(std, tabs.BASS_TUNINGS), tabs.BASS_STANDARD)

    def test_fingering_stays_in_position(self):
        # рифф у 5-й позиції: A2 C3 D3 A2 — не стрибати між відкритими струнами й 12-м ладом
        frets = tabs.assign_frets([[45], [48], [50], [45]], tabs.GUITAR_STANDARD)
        hands = [f for m in frets for f in m.values()]
        self.assertLessEqual(max(hands) - min(hands), 5)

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
        self.assertIn("нот не знайдено", tabs.render([], 120, [], tabs.BASS_TUNINGS, "T", True))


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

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


class DrumTabsTests(unittest.TestCase):
    def test_basic_rock_beat(self):
        beats = [i * 0.5 for i in range(16)]  # 120 BPM, 4 такти
        notes = []
        for i, b in enumerate(beats):
            notes.append(Note(b, b + 0.1, 42, 80))  # хет на кожну долю
            notes.append(Note(b, b + 0.1, 36 if i % 2 == 0 else 38, 90))  # бочка на 1 і 3, малий на 2 і 4
        text = tabs.render_drums(notes, 120, beats, "t")
        rows = {line[:2]: line for line in text.splitlines() if line[:3] in ("HH|", "SD|", "BD|")}
        self.assertEqual(rows["BD"][3:20], "o-------o-------|")
        self.assertEqual(rows["SD"][3:20], "----o-------o---|")
        self.assertEqual(rows["HH"][3:20].replace("X", "x"), "x---x---x---x---|")

    def test_empty(self):
        self.assertIn(tabs.tr("(нот не знайдено)"), tabs.render_drums([], 120, [], "t"))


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


class ChordsAndSheetTests(unittest.TestCase):
    def test_synthetic_progression(self):
        import numpy as np

        from bandsplit_engine import chords

        sr = 22050

        def tone(midi, dur, amp=0.2):
            t = np.arange(int(sr * dur)) / sr
            f = 440 * 2 ** ((midi - 69) / 12)
            return amp * sum(np.sin(2 * np.pi * f * h * t) / h for h in (1, 2, 3)) * np.exp(-t * 1.5)

        prog = [("Am", [57, 60, 64], 45), ("F", [53, 57, 60], 41), ("C", [48, 52, 55], 36), ("G", [55, 59, 62], 43)]
        harm, bass = [], []
        for _, notes, root in prog:
            for _ in range(4):
                harm.append(sum(tone(n, 0.5) for n in notes))
                bass.append(tone(root - 12, 0.5, 0.4))
        h, b = np.concatenate(harm), np.concatenate(bass)
        beats = list(np.arange(0, len(h) / sr, 0.5))
        res = chords.detect(h + b, b, sr, beats, len(h) / sr, {"tonic": 9, "mode": "minor"})
        self.assertEqual([c[2] for c in res], ["Am", "F", "C", "G"])
        self.assertAlmostEqual(res[1][0], 2.0, delta=0.01)

    def test_spelling(self):
        from bandsplit_engine import chords

        self.assertEqual(chords.spell("A#", True), "Bb")
        self.assertEqual(chords.spell("C#m", True), "Dbm")
        self.assertEqual(chords.spell("A#", False), "A#")
        self.assertTrue(chords.uses_flats({"tonic": 2, "mode": "minor"}))  # ре мінор — з бемолями
        self.assertFalse(chords.uses_flats({"tonic": 4, "mode": "minor"}))  # мі мінор — з дієзами

    def test_parse_lrc(self):
        from bandsplit_engine import sheet

        lines = sheet.parse_lrc("[00:12.50] перший\n[01:02.00][01:30.25] приспів\nбез мітки\n[00:05.00]")
        self.assertEqual(lines, [(5.0, ""), (12.5, "перший"), (62.0, "приспів"), (90.25, "приспів")])

    def test_offset_found(self):
        import numpy as np

        from bandsplit_engine import sheet

        act = np.zeros(int(120 / sheet.FRAME), dtype=np.float32)
        phrases = [10, 18, 27, 33, 45, 52, 61, 70, 78, 90]
        for p in phrases:
            act[int(p / sheet.FRAME):int((p + 3) / sheet.FRAME)] = 1
        off, _ = sheet.best_offset([p - 4.3 for p in phrases], act)
        self.assertAlmostEqual(off, 4.3, delta=0.06)

    def test_chord_shapes(self):
        from bandsplit_engine import tabs

        self.assertEqual(tabs.chord_shape("Am"), (None, 0, 2, 2, 1, 0))  # відкритий
        self.assertEqual(tabs.chord_shape("F"), (1, 3, 3, 2, 1, 1))  # баре від 1-го ладу
        self.assertEqual(tabs.chord_shape("A#"), (None, 1, 3, 3, 3, 1))  # B♭ — форма «A» нижче, ніж «E» з 6-го
        self.assertEqual(tabs.chord_shape("Cm"), (None, 3, 5, 5, 4, 3))
        text = "\n".join(tabs.chords_section([[0, 2, "Am"], [2, 4, "F"]], [i * 0.5 for i in range(16)], False))
        self.assertIn("Am", text)
        self.assertIn("| Am      | F       |", text)

    def test_shapes_for_every_kind(self):
        from bandsplit_engine import chords, tabs

        self.assertEqual(tabs.chord_shape("E7"), (0, 2, 0, 1, 0, 0))
        self.assertEqual(tabs.chord_shape("F#m7"), (2, 4, 2, 2, 2, 2))
        self.assertEqual(tabs.chord_shape("G5"), (3, 5, 5, None, None, None))
        strings = (40, 45, 50, 55, 59, 64)
        for root in range(12):
            for kind, (tones, _) in chords.KINDS.items():
                name = chords.NAMES[root] + kind
                played = {(o + f - root) % 12 for o, f in zip(strings, tabs.chord_shape(name)) if f is not None}
                if kind == "m7b5" or kind in tabs.FORMS_E or kind in tabs.FORMS_A:
                    self.assertLessEqual(played, set(tones), name)  # жодної чужої ноти
                    self.assertIn(0, played, name)

    def test_simple_names(self):
        from bandsplit_engine import chords

        key = {"tonic": 2, "mode": "minor"}
        got = [chords.simple(c, key) for c in ("Am7", "Cmaj7", "G7", "Bdim", "D5", "C5", "F#m7b5")]
        self.assertEqual(got, ["Am", "C", "G", "Bm", "Dm", "C", "F#m"])
        self.assertIn((4, "7"), chords.diatonic({"tonic": 9, "mode": "minor"}))  # E7 у ля мінорі

    def test_power_chords(self):
        """Корінь + квінта без терції — «5», а не вигаданий мажор чи мінор."""
        import numpy as np

        from bandsplit_engine import chords

        sr, rng = 22050, np.random.default_rng(1)
        t = np.arange(sr * 2) / sr
        part = lambda notes: sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in notes) * 0.15  # noqa: E731
        y = np.concatenate([part(n) for n in ([50, 57, 62], [48, 55, 60], [50, 53, 57], [48, 52, 55])]) + rng.normal(0, 1e-3, sr * 8)
        bounds = np.arange(0, 9, 2.0)
        got = chords._check_thirds(["D", "C", "Dm", "C"], y, lambda x: x.astype(np.float32), bounds, {"tonic": 2, "mode": "minor"})
        self.assertEqual(got[0][-1], "5")
        self.assertEqual(got[2], "Dm")

    def test_recognized_words_to_lines(self):
        import numpy as np

        from bandsplit_engine import asr

        words = [(1.0, 1.3, "Hello"), (1.4, 1.8, "world."), (2.0, 2.2, "Again"), (5.0, 5.3, "new"), (5.4, 5.6, "line"),
                 (30.0, 30.5, "Thanks")]  # останнє — у тиші, вигадане
        act = np.zeros(int(40 / 0.05), dtype=np.float32)
        act[int(0.9 / 0.05):int(6 / 0.05)] = 1
        lines = asr._to_lines(asr._drop_unvoiced(words, act, 0.05))
        self.assertEqual([ln["text"] for ln in lines], ["Hello world. Again", "new line"])
        self.assertEqual(lines[0]["words"][2], [2.0, 2.2, 13])  # «Again» починається з 13-го символу

    def test_chords_over_recognized_words(self):
        from bandsplit_engine import sheet

        line = {"t": 10.0, "e": 13.0, "text": "one two three four",
                "words": [[10.0, 10.5, 0], [10.6, 11.2, 4], [11.3, 12.0, 8], [12.1, 13.0, 14]]}
        out = sheet.build_words([line], [[8.0, 11.25, "Am"], [11.25, 20.0, "F"]], [], 14.0)
        marks = next(ln for ln in out if ln["text"])["chords"]
        self.assertEqual([(m["pos"], m["c"]) for m in marks], [(0, "Am"), (8, "F")])  # F — над «three»

    def test_chords_above_words(self):
        from bandsplit_engine import sheet

        marks = sheet._place("раз два три чотири", 10.0, 14.0, [[9.0, 12.0, "Am"], [12.0, 16.0, "F"]], "Am")
        self.assertEqual(marks[0]["c"], "Am")
        self.assertEqual(marks[0]["pos"], 0)
        f = next(m for m in marks if m["c"] == "F")
        self.assertIn(f["pos"], (8, 12))  # на початку слова «три» чи «чотири», не посеред слова
        text = sheet.to_text("T", [{"t": 10, "e": 14, "text": "раз два три чотири", "chords": marks}])
        self.assertIn("Am", text.splitlines()[2])


class RhythmTests(unittest.TestCase):
    @staticmethod
    def _logits(times, n, first=0, meter=4, jitter=0.0):
        import numpy as np

        rng = np.random.default_rng(0)
        beat, down = np.full(n, -8.0), np.full(n, -8.0)
        for i, x in enumerate(times):
            f = (x + rng.normal(0, jitter)) * 50
            for k in (int(f), int(f) + 1):
                beat[k] = 6 * (1 - abs(k - f)) + 1
                if i % meter == first:
                    down[k] = 4
        return beat, down

    def test_steady_song_gets_exact_tempo(self):
        import numpy as np

        from bandsplit_engine import beats

        for bpm in (97, 128, 165):
            times = np.arange(0.4, 60, 60 / bpm)
            r = beats.from_logits(*self._logits(times, 3010, first=2), 60.2)
            self.assertEqual(r["bpm"], bpm)
            self.assertTrue(r["steady"])
            self.assertEqual((r["meter"], r["downbeat"]), (4, 2))
            self.assertLess(abs(r["beats"][10] - times[10]), 0.012)

    def test_waltz(self):
        import numpy as np

        from bandsplit_engine import beats

        r = beats.from_logits(*self._logits(np.arange(0.3, 60, 0.5), 3010, first=1, meter=3), 60.2)
        self.assertEqual((r["meter"], r["downbeat"]), (3, 1))

    def test_live_tempo_followed(self):
        import numpy as np

        from bandsplit_engine import beats

        times, x = [], 0.5
        while x < 58:
            times.append(x)
            x += 60 / (100 + x / 3)  # розганяється від 100 до 120
        r = beats.from_logits(*self._logits(times, 3010), 60.2)
        self.assertFalse(r["steady"])
        self.assertLess(max(min(abs(b - x) for x in times) for b in r["beats"]), 0.03)

    def test_silence(self):
        import numpy as np

        from bandsplit_engine import beats

        self.assertEqual(beats.from_logits(np.full(1000, -9.0), np.full(1000, -9.0), 20.0)["beats"], [])

    def test_networks_load_and_run(self):
        import numpy as np

        from bandsplit_engine import neural

        y = np.random.default_rng(0).normal(0, 0.1, 22050 * 4).astype(np.float32)
        beat, down = neural.beat_logits(y)
        self.assertEqual(beat.shape, down.shape)
        self.assertTrue(np.isfinite(beat).all())
        times, lp = neural.chord_log_probs(y)
        self.assertEqual(lp.shape, (len(times), 170))
        self.assertTrue(np.isfinite(lp).all())

    def test_double_and_half_tempo(self):
        import json
        import tempfile
        from pathlib import Path

        import numpy as np

        from bandsplit_engine import audio, sheet

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            audio.write_wav(d / "original.flac", np.zeros((2, 44100 * 8), dtype=np.float32), 44100)
            p = {"original": "original.flac", "beats": [0.5 + i * 0.5 for i in range(14)], "bpm": 120.0, "meter": 4,
                 "downbeat": 1, "prefs": {"meter": 4, "downbeat": 2, "bpm": 99}}
            before = json.loads(json.dumps(p["beats"]))
            sheet.scale_tempo(d, p, 2)
            self.assertEqual((p["bpm"], len(p["beats"]), p["downbeat"]), (240.0, 27, 0))  # перша доля (№2) → №4
            self.assertIsNone(p["prefs"]["downbeat"])
            sheet.scale_tempo(d, p, 0.5)
            self.assertEqual((p["bpm"], p["beats"]), (120.0, before))
            self.assertTrue((d / "click.flac").is_file())

    def test_light_plan_only_on_cpu(self):
        from bandsplit_engine import separate

        self.assertEqual(separate.light_plan("htdemucs_ft", "good", "cpu")["model_name"], "htdemucs")
        self.assertFalse(separate.light_plan("htdemucs_6s", "good", "cpu")["refine_bass"])
        self.assertNotIn("refine_bass", separate.light_plan("htdemucs_6s", "max", "cpu"))
        self.assertEqual(separate.light_plan("htdemucs_ft", "good", "cuda"), {"model_name": "htdemucs_ft", "overlap": 0.25})


class MixRangeTests(unittest.TestCase):
    def test_cut_with_fades(self):
        import numpy as np

        from bandsplit_engine.mixdown import cut

        x = np.ones((2, 44100 * 10), dtype=np.float32)
        y = cut(x, 44100, 2.0, 5.0)
        self.assertEqual(y.shape[1], 44100 * 3)
        self.assertEqual(float(y[0, 0]), 0.0)  # плавний вхід — без клацання
        self.assertEqual(float(y[0, 44100]), 1.0)
        self.assertIs(cut(x, 44100, None, None), x)

    def test_edit_cuts_and_fades(self):
        import numpy as np

        from bandsplit_engine.mixdown import apply_edit

        sr = 1000
        x = np.ones((2, sr * 10), dtype=np.float32)
        y = apply_edit(x, sr, {"cuts": [[2, 3], [5, 7]]}, None, None)
        self.assertEqual(y.shape[1], sr * 7)  # 10 с − 1 − 2
        self.assertAlmostEqual(float(y[0, sr * 4 + 500]), 1.0)
        # фрагмент 4–9 с з вирізаним 5–7 → 3 с
        z = apply_edit(x, sr, {"cuts": [[5, 7]]}, 4, 9)
        self.assertEqual(z.shape[1], sr * 3)
        with self.assertRaises(RuntimeError):
            apply_edit(x, sr, {"cuts": [[0, 10]]}, None, None)


if __name__ == "__main__":
    unittest.main()

"""Тести v0.2: переклади, оновлення, встановлення програми, звіт про помилку."""
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from bandsplit import bugreport, i18n, library, lyrics, selfinstall, settings, updater  # noqa: E402

import i18n_keys  # noqa: E402


class I18nTests(unittest.TestCase):
    def test_dictionaries_complete(self):
        for lang, rep in i18n_keys.check().items():
            self.assertEqual(rep["missing"], [], f"{lang}: немає перекладу")
            self.assertEqual(rep["placeholders"], [], f"{lang}: не збігаються {{змінні}}")

    def test_tr_switches_language(self):
        try:
            i18n.set_lang("en")
            self.assertEqual(i18n.tr("Формат {ext} не підтримується", ext=".xyz"), "The .xyz format isn't supported")
            i18n.set_lang("ru")
            self.assertEqual(i18n.tr("Бас"), "Бас")
            self.assertEqual(i18n.tr("Гітара"), "Гитара")
            self.assertEqual(i18n.tr("рядок без перекладу"), "рядок без перекладу")
        finally:
            i18n.set_lang("uk")
        self.assertEqual(i18n.tr("Гітара"), "Гітара")

    def test_resolve(self):
        self.assertEqual(i18n.resolve("ru"), "ru")
        self.assertIn(i18n.resolve("auto"), i18n.LANGS)


class UpdaterTests(unittest.TestCase):
    RELEASE = {
        "tag_name": "v0.3.1", "html_url": "https://github.com/x/y/releases/tag/v0.3.1", "body": "notes",
        "draft": False, "prerelease": False,
        "assets": [
            {"name": "other.zip", "browser_download_url": "https://x/other.zip", "size": 1},
            {"name": "BandSplit.exe", "browser_download_url": "https://x/BandSplit.exe", "size": 123, "digest": "sha256:ABCDEF"},
        ],
    }

    def test_parse_release(self):
        info = updater.parse_release(self.RELEASE)
        self.assertEqual(info["version"], "0.3.1")
        self.assertEqual(info["url"], "https://x/BandSplit.exe")
        self.assertEqual(info["sha256"], "abcdef")

    def test_notes_without_signing_footer(self):
        body = "## New\r\n\r\n- fix\r\n\r\n---\r\n### Code signing policy\r\n\r\nFree code signing provided by SignPath.io"
        self.assertEqual(updater.parse_release({**self.RELEASE, "body": body})["notes"], "## New\r\n\r\n- fix")
        self.assertEqual(updater.parse_release(self.RELEASE)["notes"], "notes")

    def test_no_exe_or_prerelease(self):
        self.assertIsNone(updater.parse_release({**self.RELEASE, "assets": []}))
        self.assertIsNone(updater.parse_release({**self.RELEASE, "prerelease": True}))

    def test_version_compare(self):
        self.assertTrue(updater.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(updater.is_newer("v1.0", "0.9"))
        self.assertFalse(updater.is_newer("0.2.0", "0.2.0"))
        self.assertFalse(updater.is_newer("0.1.9", "0.2.0"))


class SelfInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {
            "BANDSPLIT_INSTALL_DIR": str(self.root / "Programs" / "BandSplit"),
            "BANDSPLIT_SHORTCUT_DIR": str(self.root / "links"),
            "BANDSPLIT_REG_KEY": r"Software\BandSplitTest\Uninstall\BandSplit",
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        try:
            import winreg

            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\BandSplitTest\Uninstall\BandSplit")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\BandSplitTest\Uninstall")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\BandSplitTest")
        except OSError:
            pass
        self.tmp.cleanup()

    def test_place_exe_replaces_and_keeps_old(self):
        src = self.root / "new.exe"
        src.write_bytes(b"new")
        dst = selfinstall.installed_exe()
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"old")
        selfinstall.place_exe(src, dst)
        self.assertEqual(dst.read_bytes(), b"new")
        self.assertEqual((dst.parent / "BandSplit.old.exe").read_bytes(), b"old")

    def test_register_and_version(self):
        exe = selfinstall.installed_exe()
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"x" * 4096)
        self.assertIsNone(selfinstall.installed_version())
        selfinstall.register(exe, "9.8.7")
        self.assertEqual(selfinstall.installed_version(), "9.8.7")
        self.assertTrue(selfinstall.is_installed())

    def test_shortcut(self):
        target = self.root / "t.exe"
        target.write_bytes(b"")
        lnk = selfinstall.shortcut_paths()["desktop"]
        selfinstall.create_shortcut(lnk, target, "BandSplit")
        self.assertTrue(lnk.is_file())

    def test_parse_version(self):
        self.assertEqual(selfinstall.parse_version("v0.2.0"), (0, 2, 0))
        self.assertEqual(selfinstall.parse_version(None), (0,))


class BugReportTests(unittest.TestCase):
    def test_sanitize_hides_user(self):
        home = str(Path.home())
        text = bugreport.sanitize(f"error in {home}\\Music\\x.mp3, mail me at someone@example.com")
        self.assertNotIn(home, text)
        self.assertIn("~", text)
        self.assertIn("<email>", text)
        user = os.environ.get("USERNAME")
        if user and len(user) > 2:
            self.assertNotIn(user.lower(), text.lower())

    def test_url_limit_and_fields(self):
        with mock.patch.object(bugreport, "log_tail", return_value="\n".join(f"line {i} " + "x" * 200 for i in range(300))):
            r = bugreport.build("idea", "Хочу транспонування", "Опис " * 50, True, "", {"gpu": {"name": "GPU"}}, "uk")
        self.assertLessEqual(len(r["url"]), bugreport.MAX_URL)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query)
        self.assertEqual(q["labels"], ["enhancement"])
        self.assertEqual(q["title"], ["Хочу транспонування"])
        self.assertIn("BandSplit", q["body"][0])
        self.assertTrue(r["url"].startswith(f"https://github.com/{selfinstall.REPO}/issues/new?"))


class HardeningTests(unittest.TestCase):
    """Папки пісень пересилають одне одному: project.json — чужі дані."""

    def test_project_json_is_sanitized(self):
        from bandsplit import library

        bad = {
            "app": "bandsplit", "title": "<img src=x onerror=alert(1)>", "bpm": "1<script>",
            "reaper": "..\\..\\evil.bat", "click": "C:\\Windows\\x.exe", "original": "/etc/passwd",
            "stems": [{"id": "vocals", "file": "stems/v.wav", "color": "red;background:url(x)"},
                      {"id": "<b>", "file": "x.wav"}, "junk"],
            "midi": [{"stem": "bass", "file": "../x.mid"}], "key": {"key": "Dm", "tonic": "x", "mode": "<i>"},
            "beats": [1, "2", None, "x"],
        }
        p = library._clean(bad, "fallback")
        self.assertIsNone(p["bpm"])
        self.assertIsNone(p["reaper"])
        self.assertIsNone(p["click"])
        self.assertIsNone(p["original"])
        self.assertEqual([s["id"] for s in p["stems"]], ["vocals"])
        self.assertEqual(p["stems"][0]["color"], "#cccccc")
        self.assertEqual(p["midi"], [])
        self.assertEqual(p["key"]["mode"], None)
        self.assertEqual(p["beats"], [1.0, 2.0])

    def test_open_file_only_known_types(self):
        from bandsplit import api as api_mod

        with tempfile.TemporaryDirectory() as tmp:
            song = Path(tmp) / "song"
            song.mkdir()
            (song / "project.json").write_text('{"app": "bandsplit"}', encoding="utf-8")
            (song / "evil.bat").write_text("echo", encoding="utf-8")
            settings = mock.Mock(library=Path(tmp))
            a = api_mod.Api.__new__(api_mod.Api)
            a._settings = settings
            with mock.patch.object(api_mod, "open_path") as op:
                self.assertIn("error", a.open_file("song", "evil.bat"))
                op.assert_not_called()

    def test_errors_are_explained(self):
        from bandsplit import jobs

        i18n.set_lang("uk")
        self.assertIn("відеокарти", jobs._explain(["CUDA out of memory. Tried to allocate 2.00 GiB"]))
        self.assertIn("сертифіката", jobs._explain(["SSL: CERTIFICATE_VERIFY_FAILED"]))
        self.assertIn("інтернет", jobs._explain(["<urlopen error [Errno 11001] getaddrinfo failed>"]))
        self.assertEqual(jobs._explain(["щось своє"]), "щось своє")


class SongDataTests(unittest.TestCase):
    def test_prefs_clamped(self):
        p = library.clean_prefs({"pitch": 40, "meter": 3, "downbeat": "x", "nudge": -999, "mode": "evil", "bpm": 1e9})
        self.assertEqual(p["pitch"], 0)  # поза межами → типове
        self.assertEqual(p["meter"], 3)
        self.assertEqual(p["downbeat"], 0)
        self.assertEqual(p["mode"], "song")
        self.assertEqual(library.clean_prefs({"pitch": -12})["pitch"], -12)

    def test_chords_validated(self):
        c = library.clean_chords([[0, 1, n] for n in ("D5", "F#m7b5", "Cmaj7", "Gsus4", "H", "C5x")])
        self.assertEqual([x[2] for x in c], ["D5", "F#m7b5", "Cmaj7", "Gsus4"])
        c = library.clean_chords([[0, 1, "Am"], [1, 2, "<script>"], [2, 1, "C"], [3, 4, "F#m"], "x"])
        self.assertEqual(c, [[0, 1, "Am"], [3, 4, "F#m"]])

    def test_update_project_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "Song"
            d.mkdir()
            (d / "project.json").write_text(json.dumps({"app": "bandsplit", "title": "Song", "stems": []}), encoding="utf-8")
            out = library.update_project(Path(tmp), "Song", {"prefs": library.clean_prefs({"pitch": 3})})
            self.assertEqual(out["prefs"]["pitch"], 3)
            self.assertEqual(library.load_song(Path(tmp), "Song")["project"]["prefs"]["pitch"], 3)

    def test_metronome_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = settings.Settings(Path(tmp) / "settings.json")
            s.update({"metronome": {"on": True, "sound": "wood", "subdiv": 3, "countIn": 9, "vol": 99}})
            m = s.data["metronome"]
            self.assertEqual((m["on"], m["sound"], m["subdiv"], m["countIn"], m["vol"]), (True, "wood", 3, 0, 0.8))


class LyricsTests(unittest.TestCase):
    def test_guess_query(self):
        self.assertEqual(lyrics.guess_query("Artist - Song (Official Video) [HD]"), "Artist Song")
        self.assertEqual(lyrics.guess_query("x", "Band", "Track"), "Band Track")

    def test_search_ranking(self):
        items = [
            {"id": 1, "trackName": "A", "artistName": "X", "duration": 300, "syncedLyrics": "[00:01.00] a"},
            {"id": 2, "trackName": "A", "artistName": "Y", "duration": 200, "plainLyrics": "a"},
            {"id": 3, "trackName": "A", "artistName": "Z", "duration": 202, "syncedLyrics": "[00:01.00] a"},
            {"id": 4, "trackName": "A", "artistName": "W", "duration": 201, "instrumental": True},
        ]
        with mock.patch.object(lyrics, "_get", return_value=items) as get:
            res = lyrics.search("a song", 200)
        self.assertEqual([r["id"] for r in res], [3, 1, 2])  # з часом рядків і схожої тривалості — першим
        self.assertIn("q=a+song", get.call_args[0][0])


class ExportRangeTests(unittest.TestCase):
    def test_opts_and_name(self):
        from bandsplit import api

        o = api._mix_opts({"start": 5, "end": 17.4, "rate": 0.9, "semitones": 2})
        self.assertEqual(api._mix_suffix(o), " (0'05–0'17, 90%, +2)")
        self.assertEqual(api._mix_suffix(api._mix_opts(None)), "")
        self.assertEqual(api._mix_opts({"rate": 9, "semitones": -40})["rate"], 1.5)
        with self.assertRaises(ValueError):
            api._mix_opts({"start": 5, "end": 5.1})


if __name__ == "__main__":
    unittest.main()

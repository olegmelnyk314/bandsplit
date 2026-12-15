"""Тести хост-частини (лише стандартна бібліотека): сервер з Range, бібліотека, налаштування."""
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bandsplit import library  # noqa: E402
from bandsplit.server import MEDIA_SLICE, MediaServer  # noqa: E402
from bandsplit.settings import Settings  # noqa: E402


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        (root / "ui").mkdir()
        (root / "ui" / "index.html").write_text("<p>hi</p>", encoding="utf-8")
        (root / "lib" / "Song").mkdir(parents=True)
        cls.data = bytes(range(256)) * (MEDIA_SLICE // 256 + 100)
        (root / "lib" / "Song" / "a.wav").write_bytes(cls.data)
        (root / "secret.txt").write_text("no", encoding="utf-8")
        cls.server = MediaServer(root / "ui", lambda: root / "lib")
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.tmp.cleanup()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.server.base + path, headers=headers or {})
        return urllib.request.urlopen(req, timeout=5)

    def test_ui(self):
        self.assertEqual(self.get("/ui/index.html").read(), b"<p>hi</p>")

    def test_range_is_sliced(self):
        r = self.get("/lib/Song/a.wav", {"Range": "bytes=0-"})
        self.assertEqual(r.status, 206)
        body = r.read()
        self.assertEqual(len(body), MEDIA_SLICE)
        self.assertEqual(body, self.data[:MEDIA_SLICE])
        self.assertEqual(r.headers["Content-Range"], f"bytes 0-{MEDIA_SLICE - 1}/{len(self.data)}")

    def test_range_middle(self):
        r = self.get("/lib/Song/a.wav", {"Range": "bytes=100-199"})
        self.assertEqual(r.read(), self.data[100:200])

    def test_traversal_blocked(self):
        for path in ("/lib/../secret.txt", "/lib/Song/../../secret.txt", "/ui/../secret.txt", "/ui/%2e%2e/secret.txt"):
            with self.assertRaises(urllib.error.HTTPError, msg=path):
                self.get(path)

    def test_bad_token(self):
        url = self.server.base.rsplit("/", 1)[0] + "/wrongtoken/ui/index.html"
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(url, timeout=5)


class LibraryTests(unittest.TestCase):
    def test_song_dir_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ("..", "../x", "a/b", ""):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    library.song_dir(Path(d), bad)

    def test_new_song_dir_unique_and_safe(self):
        with tempfile.TemporaryDirectory() as d:
            lib = Path(d)
            first = library.new_song_dir(lib, 'A/B:"C"?')
            self.assertEqual(first.name, "A_B__C__")
            first.mkdir()
            self.assertEqual(library.new_song_dir(lib, 'A/B:"C"?').name, "A_B__C__ (2)")

    def test_list_songs_reads_projects(self):
        with tempfile.TemporaryDirectory() as d:
            song = Path(d) / "S"
            song.mkdir()
            (song / "project.json").write_text(json.dumps({"app": "bandsplit", "title": "S", "stems": [{"id": "bass"}]}), encoding="utf-8")
            (Path(d) / "junk").mkdir()
            songs = library.list_songs(Path(d))
            self.assertEqual([s["id"] for s in songs], ["S"])


class LibraryLimitTests(unittest.TestCase):
    def test_oldest_opened_go_first_and_keep_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            for i, name in enumerate(("a", "b", "c", "d")):
                (lib / name).mkdir()
                (lib / name / "project.json").write_text(json.dumps(
                    {"app": "bandsplit", "title": name, "created": f"2026-01-0{i + 1} 10:00"}), encoding="utf-8")
                (lib / name / "x.bin").write_bytes(b"0" * 1000)
            library.touch_opened(lib, "a")  # «a» найстаріша, але її щойно відкривали
            u = library.usage(lib)
            self.assertEqual(len(u["songs"]), 4)
            self.assertGreaterEqual(u["total"], 4000)
            drop = [s["id"] for s in library.over_limit(lib, 2500, keep={"b"})]
            self.assertEqual(drop, ["c", "d"][:len(drop)])
            self.assertNotIn("a", drop)
            self.assertNotIn("b", drop)
            self.assertEqual(library.over_limit(lib, 0, keep=set()), [])
            self.assertEqual(library.over_limit(lib, 10**9, keep=set()), [])

    def test_settings_scale_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "settings.json")
            self.assertEqual(s.data["library_limit_gb"], 5)
            self.assertEqual(s.data["scale"], "auto")
            s.update({"scale": 1.15, "library_limit_gb": 20})
            self.assertEqual((s.data["scale"], s.data["library_limit_gb"]), (1.15, 20))
            s.update({"scale": 7, "library_limit_gb": -1})
            self.assertEqual((s.data["scale"], s.data["library_limit_gb"]), (1.15, 20))
            s.update({"scale": "auto"})
            self.assertEqual(s.data["scale"], "auto")
            self.assertEqual(s.data["theme"], "studio")
            s.update({"theme": "neon"})
            s.update({"theme": "rainbow"})
            self.assertEqual(s.data["theme"], "neon")

    def test_old_ui_scale_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for old, new in ((0.9, 0.9), (1.0, "auto"), (1.15, 1.15), (None, "auto")):
                p = Path(tmp) / "settings.json"
                p.write_text(json.dumps({"ui_scale": old} if old else {}), encoding="utf-8")
                self.assertEqual(Settings(p).data["scale"], new)


class SplitPlanTests(unittest.TestCase):
    def test_plans(self):
        from bandsplit.settings import split_plan

        self.assertEqual(split_plan("6", "fast")["model"], "htdemucs_6s")
        self.assertFalse(split_plan("6", "fast")["refine_bass"])
        self.assertTrue(split_plan("6", "good")["refine_bass"])
        self.assertEqual(split_plan("6", "max")["shifts"], 2)
        self.assertEqual(split_plan("4", "fast")["model"], "htdemucs")
        self.assertEqual(split_plan("4", "good")["model"], "htdemucs_ft")
        self.assertTrue(split_plan("2", "max")["two_stems"])
        self.assertEqual(split_plan("x", "y")["split"], "6")

    def test_old_settings_migrate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps({"model": "htdemucs"}), encoding="utf-8")
            s = Settings(path)
            self.assertEqual((s.data["split"], s.data["quality"]), ("4", "fast"))

    def test_edit_cleaned(self):
        e = library.clean_edit({"cuts": [[5, 7], [1, 2], [6, 8], [3, 3.01], "x"], "fade_in": 99, "snap": False})
        self.assertEqual(e, {"cuts": [[1, 2], [5, 8]], "snap": False})
        prefs = library.clean_prefs({})
        self.assertIsNone(prefs["meter"])  # не обирали — визначає програма
        self.assertIsNone(prefs["downbeat"])
        self.assertEqual(library.clean_prefs({"meter": 3, "downbeat": 0})["meter"], 3)

    def test_project_split_cleaned(self):
        p = library._clean({"split": {"stems": "2", "quality": "max", "shifts": 2}}, "x")
        self.assertEqual(p["split"], {"stems": "2", "quality": "max", "shifts": 2})
        self.assertIsNone(library._clean({"split": {"stems": "9"}}, "x")["split"])


class SettingsTests(unittest.TestCase):
    def test_validation_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            s = Settings(path)
            s.update({"model": "nope", "device": "cuda", "features": {"tabs": False, "evil": True}, "x": 1})
            again = Settings(path)
            self.assertEqual(again.data["model"], "htdemucs_6s")
            self.assertEqual(again.data["device"], "cuda")
            self.assertFalse(again.data["features"]["tabs"])
            self.assertNotIn("evil", again.data["features"])

    def test_corrupt_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            path.write_text("{oops", encoding="utf-8")
            self.assertEqual(Settings(path).data["model"], "htdemucs_6s")


class RelaunchEnvTests(unittest.TestCase):
    def test_child_does_not_inherit_onefile_state(self):
        """Після оновлення нова копія не має брати тимчасову папку старої (вона вже видалена)."""
        import os
        from unittest import mock

        from bandsplit import selfinstall

        fake = {"_PYI_APPLICATION_HOME_DIR": r"C:\T\_MEI123", "_PYI_ARCHIVE_FILE": r"C:\P\BandSplit.exe",
                "_PYI_PARENT_PROCESS_LEVEL": "1", "_MEIPASS2": "x", "BANDSPLIT_LIBRARY": "lib", "PATH": r"C:\Windows"}
        with mock.patch.dict(os.environ, fake, clear=True):
            env = selfinstall.child_env()
        self.assertFalse([k for k in env if k.startswith(("_PYI", "_MEI"))])
        self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertEqual(env["BANDSPLIT_LIBRARY"], "lib")

    def test_cleanup_stale_bundles(self):
        import os
        import time

        from bandsplit import selfinstall

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ours, other, young = root / "_MEI111", root / "_MEI222", root / "_MEI333"
            for d in (ours, young):
                for n in ("webview", "pythonnet", "clr_loader"):
                    (d / n).mkdir(parents=True)
                (d / "python313.dll").write_bytes(b"x")
            (other / "webview").mkdir(parents=True)  # чужа збірка — не наша
            old = time.time() - 3600
            for d in (ours, other):
                os.utime(d, (old, old))
            self.assertEqual(selfinstall.cleanup_stale_bundles(root), 1)
            self.assertFalse(ours.exists())
            self.assertTrue(other.exists() and young.exists())

    def test_msvc_dlls_copied_next_to_torch(self):
        from unittest import mock

        from bandsplit import runtime

        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp)
            lib = env / "Lib" / "site-packages" / "torch" / "lib"
            lib.mkdir(parents=True)
            (env / "msvcp140.dll").write_bytes(b"m")
            (env / "Scripts").mkdir()
            (env / "Scripts" / "vcruntime140_1.dll").write_bytes(b"v")
            (lib / "vcruntime140.dll").write_bytes(b"own")  # уже є — не перезаписуємо
            with mock.patch.object(runtime, "env_dir", return_value=env):
                self.assertEqual(runtime.provide_msvc_dlls(), 2)
                self.assertEqual(runtime.provide_msvc_dlls(), 0)
            self.assertTrue((lib / "msvcp140.dll").is_file() and (lib / "vcruntime140_1.dll").is_file())
            self.assertEqual((lib / "vcruntime140.dll").read_bytes(), b"own")

    def test_msvc_dlls_copied_next_to_base_python(self):
        from unittest import mock

        from bandsplit import runtime

        with tempfile.TemporaryDirectory() as tmp:
            env, home = Path(tmp) / "env", Path(tmp) / "python-org"
            env.mkdir()
            home.mkdir()
            (env / "pyvenv.cfg").write_text(f"home = {home}\nversion_info = 3.12\n", encoding="utf-8")
            (env / "msvcp140.dll").write_bytes(b"m")
            (env / "vcruntime140.dll").write_bytes(b"new")
            (home / "vcruntime140.dll").write_bytes(b"own")
            with mock.patch.object(runtime, "env_dir", return_value=env):
                self.assertEqual(runtime.env_home(), home)
                self.assertEqual(runtime.provide_msvc_dlls(), 1)  # torch ще немає — лише поруч із python.exe
            self.assertTrue((home / "msvcp140.dll").is_file())
            self.assertEqual((home / "vcruntime140.dll").read_bytes(), b"own")


if __name__ == "__main__":
    unittest.main()

"""Round-trip OPi local preferences without a frame or real owner data."""
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys
import tarfile
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BACKUP = runpy.run_path(str(ROOT / "admin/steve-backup.py"))
NAMES = {"screen": "Lou", "extras": "Frame Hub", "weather": "Forecast",
         "calendar": "Agenda", "cowbell": "More Cowbell"}
SIGNAL = {"mirror": True, "style": "percent"}
CLOCK = {"clockStyle": "analog", "clockFormat": "24", "hourlyForecastEnabled": False}


def put(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class PreferenceBackupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp" if os.name == "posix" else None)))
        self.frame = self.root / "var/lib/steveos-frameos-smoke"
        self.photos = self.frame / "assets"
        self.state = self.root / "var/lib/steveos-ssmp"
        self.weather = self.root / "var/lib/steveos-weather"
        self.matter = self.root / "var/lib/caribou-matter"
        for path in (self.photos, self.state, self.weather, self.matter):
            path.mkdir(mode=0o700, parents=True)
        self.db = self.state / "ssmp.sqlite3"
        with closing(sqlite3.connect(self.db)) as db:
            for table in ("sessions", "auth_flows", "pairing"):
                db.execute(f"CREATE TABLE {table}(id TEXT)")
        self.slide = self.frame / BACKUP["SLIDESHOW_FILE"]
        self.schedule = self.state / "display_schedule.json"
        self.names = self.state / "matter_labels.json"
        self.signal = self.state / "wifi_strength.json"
        put(self.slide, {"cycleSeconds": "1200.0", "imageOrder": "alphabetical",
                         "currentFilename": "private.jpg", "playlist": ["private.jpg"]})
        put(self.matter / "labels.json", NAMES)
        put(self.matter / "private.json", {"identity": "do-not-copy"})
        (self.matter / "allow-cowbell").touch()
        put(self.signal, SIGNAL)
        put(self.schedule, {"enabled": True, "timezone": "America/Chicago", "wakeTime": "07:30"})
        put(self.weather / "weather_settings.json", CLOCK)
        if os.name == "nt":
            # NTFS has no Unix mode bits. Model the mode of the private
            # extraction subdirectories when verifying multi-file archives.
            real_stat = Path.stat
            def stat_path(path, *args, **kwargs):
                st = real_stat(path, *args, **kwargs)
                if path.is_relative_to(self.root / "extract") and path.name == "settings":
                    return os.stat_result((st.st_mode & ~0o077, *st[1:]))
                return st
            stack.enter_context(patch.object(Path, "stat", stat_path))
            stack.enter_context(patch.dict(sys.modules, {"pwd": ModuleType("pwd")}))
            stack.enter_context(patch.object(os, "O_NOFOLLOW", 0, create=True))
            stack.enter_context(patch.object(os, "O_NONBLOCK", 0, create=True))
        stack.enter_context(patch.object(sys, "path", [str(ROOT / "backup-management"), *sys.path]))
        restore = runpy.run_path(str(HERE / "caribou-restore-backup.py"))
        self.plan = restore["plan"]
        self.plan.__globals__["HERE"] = ROOT / "admin/caribou-restore"
        self.tx = restore["Transaction"]

    def sources(self):
        return BACKUP["orange_pi_sources"](self.root)

    def snapshot(self, sources=None):
        return BACKUP["create"](destination=self.root / "backups", database=self.db,
                                source_files=self.sources if sources is None else lambda: sources)

    def test_portable_projection_and_typed_options(self):
        archive = self.snapshot()
        with tarfile.open(archive) as bundle:
            self.assertEqual(set(bundle.getnames()), {
                "manifest.json", "database/steve5150.sqlite3", "settings/slideshow.json",
                "settings/wifi_strength.json", "settings/display_schedule.json",
                "settings/weather_settings.json", "settings/matter_labels.json"})
            for name in bundle.getnames():
                data = bundle.extractfile(name).read()
                self.assertNotIn(b"private.jpg", data)
                self.assertNotIn(b"do-not-copy", data)
        put(self.schedule, {"timezone": "America/Denver"})
        changes = self.plan(archive, self.root / "extract", self.schedule)
        self.assertEqual(json.loads(changes["settings/weather_settings.json"]), CLOCK)
        self.assertEqual(json.loads(changes["settings/wifi_strength.json"]), SIGNAL)
        self.assertEqual(json.loads(changes["settings/matter_labels.json"]), NAMES)
        self.assertEqual(json.loads(changes["settings/display_schedule.json"]),
                         {"enabled": True, "timezone": "America/Denver", "wakeTime": "07:30"})
        self.assertEqual(json.loads(changes["settings/slideshow.json"]),
                         {"interval": 1200, "imageOrder": "alphabetical"})
        from restore_transaction import merge_slideshow
        merged = merge_slideshow(b'{"currentFilename":"local","swipeIndex":9}', changes["settings/slideshow.json"])
        self.assertEqual(json.loads(merged), {"currentFilename": "local", "swipeIndex": 9,
                                              "cycleSeconds": 1200, "imageOrder": "alphabetical"})
        self.assertEqual(json.loads(merge_slideshow(None, changes["settings/slideshow.json"])),
                         {"cycleSeconds": 1200, "imageOrder": "alphabetical"})

    def test_new_names_take_precedence_and_can_be_sparse(self):
        put(self.names, {"weather": "Sky"})
        self.assertEqual(json.loads(self.sources()["settings/matter_labels.json"]), {"weather": "Sky"})
        put(self.names, {"screen": "Lou Calendar"})
        with self.assertRaises(ValueError):
            self.sources()

    def test_invalid_preferences_refused_even_with_valid_checksums(self):
        for i, (name, raw) in enumerate([
                ("matter_labels", b'{"screen":"A","screen":"B"}'),
                ("matter_labels", b'{"calendar":"A","weather":" a "}'),
                ("matter_labels", b'{"calendar":"B","weather":"b"}'),
                ("matter_labels", b'{"allow-weather":"Test"}'),
                ("matter_labels", b'{"screen":"a\nb"}'),
                ("matter_labels", b'{"screen":"' + b"z"*33 + b'"}'),
                ("wifi_strength", b'{"style":"percent","mirror":1}'),
                ("wifi_strength", b'{"style":"dots","mirror":true}'),
                ("slideshow", b'{"interval":30,"imageOrder":"random","playlist":[]}'),
                ("slideshow", b'{"interval":12,"imageOrder":"random"}'),
                ("slideshow", b'{"interval":60,"imageOrder":"unknown"}')]):
            with self.subTest(case=i):
                archive = self.snapshot({"settings/" + name + ".json": raw})
                with self.assertRaises(ValueError):
                    self.plan(archive, self.root / f"extract-{i}", self.schedule)

    def test_missing_files_leave_old_backups_compatible(self):
        archive = self.snapshot({"settings/display_schedule.json": self.schedule})
        self.assertEqual(set(self.plan(archive, self.root / "extract", self.schedule)),
                         {"settings/display_schedule.json"})

    @unittest.skipUnless(os.name == "posix", "uses Linux directory descriptors")
    def test_restore_and_reopen_rollback_after_live_writes(self):
        self.frame.chmod(0o755)
        archive = self.snapshot()
        put(self.slide, {"cycleSeconds": 30, "imageOrder": "random", "playlist": ["target.jpg"]})
        put(self.names, {"calendar": "Old"})
        self.signal.unlink()
        before = self.slide.read_bytes()
        saved = {p.name: p.read_bytes() for p in self.matter.iterdir()}
        changes = self.plan(archive, self.root / "extract", self.schedule)
        def txn(store):
            return self.tx({"photos": self.photos, "settings": self.state}, store,
                           owner_uid=os.geteuid(), owner_gid=os.getegid(),
                           weather_root=self.weather, frame_root=self.frame)
        store = self.root / "checkpoint"
        store.mkdir(mode=0o700)
        with closing(txn(store)) as tx:
            tx.prepare(changes)
            def interrupt(i):
                if i == len(changes) - 1:
                    raise InterruptedError()
            with self.assertRaises(InterruptedError):
                tx.apply(interrupt)
        self.assertEqual(json.loads(self.slide.read_text()), {"cycleSeconds": 1200, "imageOrder": "alphabetical",
                                                            "playlist": ["target.jpg"]})
        self.assertEqual(json.loads(self.names.read_text()), NAMES)
        self.assertEqual(json.loads(self.signal.read_text()), SIGNAL)
        self.assertFalse((self.state / "slideshow.json").exists())
        with closing(txn(store)) as tx:
            tx.recover()
        self.assertEqual(self.slide.read_bytes(), before)
        self.assertEqual(json.loads(self.names.read_text()), {"calendar": "Old"})
        self.assertFalse(self.signal.exists())
        self.assertEqual({p.name: p.read_bytes() for p in self.matter.iterdir()}, saved)


if __name__ == "__main__":
    unittest.main()

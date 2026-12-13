"""Exercise Orange Pi backup collection and legacy restore planning without live writes."""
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


PROFILE = Path(__file__).resolve().parent
REPO = PROFILE.parents[1]
BACKUP = runpy.run_path(str(REPO / "admin/steve-backup.py"))


class PhotoBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp" if os.name == "posix" else None)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.assets = self.root / "var/lib/steveos-frameos-smoke/assets"
        self.assets.mkdir(parents=True)
        self.db = self.root / "db"
        with closing(sqlite3.connect(self.db)) as conn:
            for table in ("sessions", "auth_flows", "pairing"):
                conn.execute(f"CREATE TABLE {table}(id TEXT)")
        self.settings = self.root / "settings.json"
        self.settings.write_text('{"timezone":"America/Denver"}')

    def make_photo(self, name):
        path = self.assets / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"photo")
        return path

    def snapshot(self, files):
        return BACKUP["create"](destination=self.root / "backups", database=self.db,
                                source_files=lambda: files)

    def plan(self, archive):
        with ExitStack() as stack:
            # The desktop test fixture never opens a device or calls the owner lookup.
            if os.name == "nt":
                stack.enter_context(patch.dict(sys.modules, {"pwd": ModuleType("pwd")}))
                stack.enter_context(patch.object(os, "O_NOFOLLOW", 0, create=True))
                stack.enter_context(patch.object(os, "O_NONBLOCK", 0, create=True))
            stack.enter_context(patch.object(sys, "path", [str(REPO / "backup-management"), *sys.path]))
            plan = runpy.run_path(str(PROFILE / "caribou-restore-backup.py"))["plan"]
            plan.__globals__["HERE"] = REPO / "admin/caribou-restore"
            return plan(archive, self.root / "extract", self.settings)

    def test_collection_only_skips_reserved_paths(self):
        for name in ("portrait.JPG", "Family/2026/summer.png", ".cache-other/a.jpg",
                     ".frameos/scene_images_old/1.jpg", "Family/.cache/pic.jpg"):
            self.make_photo(name)
        before = BACKUP["orange_pi_sources"](self.root)
        self.assertEqual(len(before), 5)
        for name in (".cache/thumbnail.png", ".frameos/scene_images/1.png",
                     ".steve5150-upload-abcdefghijklmnopqrstuv.part"):
            self.make_photo(name)
        self.assertEqual(BACKUP["orange_pi_sources"](self.root), before)

    def test_new_snapshot_restores_photo(self):
        self.make_photo(".frameos/scene_images/current.png")
        self.make_photo(".cache/tmp.png")
        self.make_photo("01.png")
        archive = self.snapshot(BACKUP["orange_pi_sources"](self.root))
        changes = self.plan(archive)
        self.assertEqual(set(changes), {"photos/01.png"})
        self.assertEqual(changes["photos/01.png"].read_bytes(), b"photo")

    def test_old_snapshots_with_cache_are_verified_and_restore_settings(self):
        for i, name in enumerate((".frameos/scene_images/current.png", ".cache/preview.png")):
            with self.subTest(name=name):
                photo = self.make_photo(name)
                archive = self.snapshot({"photos/" + name: photo, "settings/display_schedule.json": self.settings})
                changes = self.plan(archive)
                self.assertEqual(set(changes), {"settings/display_schedule.json"})
                self.assertEqual(json.loads(changes["settings/display_schedule.json"])["timezone"],
                                 "America/Denver")
                (self.root / "extract").rename(self.root / f"verified-{i}")

    def test_corrupt_legacy_cache_is_still_rejected(self):
        name = "photos/.frameos/scene_images/1.png"
        archive = self.snapshot({name: self.make_photo("scene.png")})
        with tarfile.open(archive) as bundle:
            offset = bundle.getmember(name).offset_data
        with archive.open("r+b") as stream:
            stream.seek(offset)
            stream.write(b"!")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.plan(archive)

    def test_hidden_lookalike_is_never_whitelisted(self):
        archive = self.snapshot({"photos/.cache-other/a.jpg": self.make_photo("photo.jpg")})
        with self.assertRaisesRegex(ValueError, "unexpected backup member"):
            self.plan(archive)


if __name__ == "__main__":
    unittest.main()

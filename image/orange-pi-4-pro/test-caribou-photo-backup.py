"""Exercise Orange Pi backup collection and legacy restore planning without live writes."""
from contextlib import closing, ExitStack
import hashlib
import io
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
DB_MEMBER = "database/steve5150.sqlite3"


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

    def fixture(self, files, *, transient=False):
        entries = {name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                   for name, data in files.items()}
        manifest = {"version": 1, "transientAccessRemoved": not transient, "files": entries}
        archive = self.root / "fixture.tar"
        with tarfile.open(archive, "w:", format=tarfile.USTAR_FORMAT) as bundle:
            for name, data in [("manifest.json", json.dumps(manifest).encode()), *files.items()]:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                bundle.addfile(member, io.BytesIO(data))
        return archive

    def test_frame_uses_only_photos_and_settings_and_drill_still_checks_database(self):
        files = {"photos/01.png": b"photo", "settings/weather_settings.json": b"{}",
                 DB_MEMBER: b"unused database fixture"}
        archive = self.fixture(files)
        with patch.object(sqlite3, "connect", side_effect=AssertionError("unexpected SQLite connection")):
            changes = self.plan(archive)
        self.assertEqual(set(changes), {"photos/01.png", "settings/weather_settings.json"})
        self.assertEqual(changes["photos/01.png"].read_bytes(), b"photo")
        self.assertFalse((self.root / "extract/database").exists())
        with self.assertRaises(sqlite3.DatabaseError):
            BACKUP["verify"](archive, self.root / "full-drill")

    def test_corrupt_unused_database_refused_before_staging(self):
        archive = self.snapshot({"photos/image.jpg": self.make_photo("image.jpg")})
        with tarfile.open(archive) as bundle:
            offset = bundle.getmember(DB_MEMBER).offset_data
        with archive.open("r+b") as stream:
            stream.seek(offset)
            stream.write(b"!")
        with patch.object(sqlite3, "connect", side_effect=AssertionError("unexpected SQLite connection")):
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                self.plan(archive)
        self.assertFalse((self.root / "extract").exists())

    def test_unexpected_archive_layout_rejected_before_staging(self):
        photos = {"photos/image.jpg": b"photo"}
        files = {**photos, DB_MEMBER: b"unused"}
        for members, transient in ((photos, False), (files, True),
                                   ({**files, DB_MEMBER + "-wal": b""}, False),
                                   ({**files, DB_MEMBER + "-shm": b""}, False),
                                   ({**files, "./" + DB_MEMBER: b""}, False),
                                   ({**files, "identity.json": b"{}"}, False)):
            with self.subTest(names=list(members), transient=transient):
                with self.assertRaises(ValueError):
                    self.plan(self.fixture(members, transient=transient))
                self.assertFalse((self.root / "extract").exists())

    def test_snapshot_creation_and_full_drill_reject_active_schema(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE VIEW unexpected AS SELECT id FROM sessions")
        with self.assertRaisesRegex(ValueError, "unexpected snapshot schema"):
            self.snapshot({"photos/image.jpg": self.make_photo("image.jpg")})
        archive = self.fixture({DB_MEMBER: self.db.read_bytes()})
        with self.assertRaisesRegex(ValueError, "unexpected snapshot schema"):
            BACKUP["verify"](archive, self.root / "drill")

    def test_full_drill_preserves_transient_access_rejection(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO sessions VALUES ('must be cleared')")
        archive = self.fixture({DB_MEMBER: self.db.read_bytes()})
        with self.assertRaisesRegex(ValueError, "transient access retained"):
            BACKUP["verify"](archive, self.root / "bad-drill")
        clean = self.snapshot({"photos/image.jpg": self.make_photo("image.jpg")})
        result = BACKUP["verify"](clean, self.root / "clean-drill")
        self.assertEqual(result["files"], 2)
        with closing(sqlite3.connect(self.root / "clean-drill" / DB_MEMBER)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)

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

    def test_renamed_qoi_refused_before_restore(self):
        photo = self.make_photo("renamed.jpg")
        photo.write_bytes(b"qoif")
        archive = self.snapshot({"photos/renamed.jpg": photo})
        with self.assertRaisesRegex(ValueError, "Unsupported QOI"):
            self.plan(archive)
        self.assertEqual(photo.read_bytes(), b"qoif")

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

from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from steve5150 import db

class BackupTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("backup",Path(__file__).parents[1]/"steve-backup.py")
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.source=self.root/"source";self.saved=self.root/"backups"
        state=self.source/"state/steve5150/app";state.mkdir(parents=True)
        self.database=state/"steve5150.sqlite3";db.init_db(self.database)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("INSERT INTO credentials(credential_id,public_key,device_name,created_at) VALUES('credential',x'01','Phone',1)")
            conn.execute("INSERT INTO sessions VALUES('token','credential',1,1,9999999999)")
            conn.execute("UPDATE pairing SET token_hash='pairing-token',expires_at=9999999999,used_at=NULL WHERE singleton=1")
        for name,content in [("assets/photo.jpg",b"photo bytes"),("steve5150/config.env",b"PRIVATE=value"),("current/frame.json",b"{}"),("current/scenes.json",b"[]"),("state/steve5150/app/display_schedule.json",b'{"wakeTime":"05:00"}')]:
            target=self.source/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content)

    def test_private_snapshot_and_restore_preserve_data_clear_transient_access(self):
        archive=self.module.create(self.source,self.saved)
        result=self.module.verify(archive,self.root/"restored")
        self.assertGreater(result["files"],4)
        self.assertEqual((self.root/"restored/photos/photo.jpg").read_bytes(),b"photo bytes")
        with closing(sqlite3.connect(self.root/"restored/database/steve5150.sqlite3")) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM credentials").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],0)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM pairing").fetchone()[0],1)

    def test_restore_refuses_existing_targets(self):
        archive=self.module.create(self.source,self.saved)
        with self.assertRaises(ValueError):self.module.verify(archive,self.source)
        self.assertEqual((self.source/"assets/photo.jpg").read_bytes(),b"photo bytes")

    def test_symlink_and_extra_archive_member_rejected(self):
        archive=self.module.create(self.source,self.saved)
        with tarfile.open(archive,"a") as bundle:
            member=tarfile.TarInfo("../escape");member.type=tarfile.SYMTYPE;member.linkname="/etc/passwd";bundle.addfile(member)
        with self.assertRaises(ValueError):self.module.verify(archive,self.root/"rejected")
        self.assertFalse((self.root/"rejected").exists())

    def test_corrupt_content_is_rejected_before_restore(self):
        archive=self.module.create(self.source,self.saved)
        with tarfile.open(archive) as bundle:offset=bundle.getmember("photos/photo.jpg").offset_data
        with archive.open("r+b") as f:f.seek(offset);f.write(b"X")
        with self.assertRaises(ValueError):self.module.verify(archive,self.root/"rejected")
        self.assertFalse((self.root/"rejected").exists())


    def test_retention_keeps_newest_verified_snapshots(self):
        paths=[self.module.create(self.source,self.saved) for _ in range(3)]
        self.module.retain(self.saved,2)
        self.assertFalse(paths[0].exists())
        self.assertTrue(paths[1].exists());self.assertTrue(paths[2].exists())

    def test_clean_state_layout_snapshots_new_configuration_and_direct_state(self):
        state=self.source/"state/frameos";state.mkdir()
        (state/"frame.json").write_bytes(b'{"syntheticNewState":true}')
        (state/"scene-state.json").write_bytes(b'{"position":2}')
        (self.source/"current/state").symlink_to(state,target_is_directory=True)
        archive=self.module.create(self.source,self.saved)
        self.module.verify(archive,self.root/"restored-clean")
        self.assertEqual((self.root/"restored-clean/frame/frame.json").read_bytes(),b'{"syntheticNewState":true}')
        self.assertTrue((self.root/"restored-clean/frame-state/scene-state.json").is_file())
        self.assertFalse((self.root/"restored-clean/frame-state/frame.json").exists())

    def test_clean_state_replacement_symlink_and_nested_symlink_refuse(self):
        state=self.source/"state/frameos"
        state.symlink_to(self.source/"current",target_is_directory=True)
        with self.assertRaisesRegex(ValueError,"unsafe frame state"):
            self.module.create(self.source,self.saved)
        state.unlink();state.mkdir()
        (state/"frame.json").write_bytes(b'{}')
        (state/"leak").symlink_to(self.source/"steve5150/config.env")
        with self.assertRaisesRegex(ValueError,"symlink source"):
            self.module.create(self.source,self.saved)

    def test_nested_restore_directories_private_under_service_umask_022(self):
        nested=self.source/'assets/one/two/photo.jpg';nested.parent.mkdir(parents=True);nested.write_bytes(b'synthetic nested photo')
        archive=self.module.create(self.source,self.saved)
        prior=os.umask(0o022)
        try:self.module.verify(archive,self.root/'restore-umask-022')
        finally:os.umask(prior)
        for path in (self.root/'restore-umask-022').rglob('*'):
            if path.is_dir():self.assertEqual(path.stat().st_mode&0o777,0o700)

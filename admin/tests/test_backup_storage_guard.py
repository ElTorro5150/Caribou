import importlib.util,types,unittest
from pathlib import Path
from unittest.mock import patch

class StorageGuardTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location('guard',Path(__file__).parents[1]/'steve-backup-storage-guard.py')
        self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
        self.volume={'fstype':'ext4','options':'ro'} # ProtectSystem sandbox may make this view read-only.
        self.dest={'fstype':'ext4','options':'rw,nosuid,nodev'}
        self.external=types.SimpleNamespace(st_dev=8,st_ino=1)
        self.source=types.SimpleNamespace(st_dev=8,st_ino=42)
        self.bind=types.SimpleNamespace(st_dev=8,st_ino=42)
        self.internal=types.SimpleNamespace(st_dev=1,st_ino=1)
    def test_exact_external_bind_accepted_in_readonly_system_sandbox(self):
        self.m.validate(self.volume,self.dest,self.external,self.source,self.bind,self.internal)
    def test_internal_fallback_wrong_bind_and_readonly_destination_refuse(self):
        for change in ('internal','other-folder','readonly'):
            with self.subTest(change=change):
                external=self.internal if change=='internal' else self.external
                bind=types.SimpleNamespace(st_dev=8,st_ino=99) if change=='other-folder' else self.bind
                dest={'fstype':'ext4','options':'ro'} if change=='readonly' else self.dest
                with self.assertRaises(ValueError):self.m.validate(self.volume,dest,external,self.source,bind,self.internal)
    def test_missing_drive_no_mount_record_fails_closed(self):
        with patch.object(self.m.subprocess,'run',return_value=types.SimpleNamespace(returncode=1,stdout='')):
            with self.assertRaises(ValueError):self.m.mounted(self.m.VOLUME)
    def test_symlink_or_shared_private_destination_refuse(self):
        for mode in (0o120777,0o040755):
            with patch.object(self.m.Path,'lstat',return_value=types.SimpleNamespace(st_mode=mode,st_uid=1000)):
                with self.assertRaises(ValueError):self.m.directory(self.m.DEST,private=True)

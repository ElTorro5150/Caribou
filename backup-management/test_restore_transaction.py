import json
import os
from pathlib import Path
import tempfile
import unittest
from restore_transaction import Transaction


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.photos=self.root/'photos'; self.settings=self.root/'settings'; self.store=self.root/'checkpoint'
        for p in (self.photos,self.settings,self.store):p.mkdir(mode=0o700);p.chmod(0o700)
        (self.photos/'old.jpg').write_bytes(b'old-image')
        (self.photos/'remove.jpg').write_bytes(b'original-extra-image')
        (self.photos/'.steve-control').mkdir()
        self.roots={'photos':self.photos,'settings':self.settings}
        if os.geteuid()==0:
            for p in self.roots.values():os.chown(p,1000,1000)
        self.tx=Transaction(self.roots,self.store);self.addCleanup(self.tx.close)

    def plan(self):return {'photos/old.jpg':b'restored-image','photos/new.jpg':b'new-image','photos/remove.jpg':None}

    def test_apply_readbacks_and_keeps_control_files(self):
        self.tx.prepare(self.plan());self.tx.apply()
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'restored-image')
        self.assertEqual((self.photos/'new.jpg').read_bytes(),b'new-image')
        self.assertFalse((self.photos/'remove.jpg').exists())
        self.assertTrue((self.photos/'.steve-control').is_dir())
        self.assertEqual((self.photos/'new.jpg').stat().st_mode&0o777,0o600)
        self.tx.recover()  # Completed operations must not be silently undone.
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'restored-image')

    def test_crash_after_each_live_write_rolls_back_on_reopened_transaction(self):
        for stop in range(3):
            checkpoint=self.root/('crash-'+str(stop));checkpoint.mkdir(mode=0o700)
            tx=Transaction(self.roots,checkpoint)
            try:
                tx.prepare(self.plan())
                def fault(index):
                    if index==stop:raise RuntimeError('simulated power loss')
                with self.assertRaises(RuntimeError):tx.apply(fault)
            finally:tx.close()
            tx=Transaction(self.roots,checkpoint)
            try:tx.recover();tx.recover()
            finally:tx.close()
            self.assertEqual((self.photos/'old.jpg').read_bytes(),b'old-image')
            self.assertEqual((self.photos/'remove.jpg').read_bytes(),b'original-extra-image')
            self.assertFalse((self.photos/'new.jpg').exists())

    def test_prepared_only_recovery_never_changes_original_files(self):
        self.tx.prepare(self.plan());self.tx.recover()
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'old-image')

    def test_corrupted_checkpoint_refused_before_any_live_write(self):
        self.tx.prepare(self.plan());(self.store/'after-0').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):self.tx.apply()
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'old-image')

    def test_newer_owner_edit_is_not_overwritten(self):
        self.tx.prepare({'photos/old.jpg':b'restored-image'})
        (self.photos/'old.jpg').write_bytes(b'new-owner-photo')
        with self.assertRaises(ValueError):self.tx.apply()
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'new-owner-photo')

    def test_path_escape_identity_and_code_targets_refused(self):
        for key in ('photos/../outside.jpg','identity.json','recovery/frame.json','settings/service.py'):
            with self.subTest(key=key),self.assertRaises(ValueError):self.tx.target(key)

    def test_symlink_and_hardlink_target_refused(self):
        target=self.photos/'link.jpg';target.symlink_to(self.photos/'old.jpg')
        with self.assertRaises(OSError):self.tx.prepare({'photos/link.jpg':b'new'})
        target.unlink();os.link(self.photos/'old.jpg',target)
        with self.assertRaises(ValueError):self.tx.prepare({'photos/link.jpg':b'new'})

    def test_checkpoint_never_reused_or_restored_from_changed_journal(self):
        self.tx.prepare({'photos/old.jpg':b'restored'})
        with self.assertRaises(ValueError):self.tx.prepare(self.plan())
        journal=json.loads((self.store/'journal.json').read_text())
        journal['entries'][0]['key']='photos/../../private.jpg'
        (self.store/'journal.json').write_text(json.dumps(journal))
        with self.assertRaises(ValueError):self.tx.recover()

    def test_boolean_schema_is_not_accepted_as_integer_version(self):
        self.tx.prepare({'photos/old.jpg':b'restored'})
        journal=json.loads((self.store/'journal.json').read_text());journal['schema']=True
        (self.store/'journal.json').write_text(json.dumps(journal))
        with self.assertRaises(ValueError):self.tx.load()

    def test_controller_can_rollback_file_commit_before_authentication_resumes(self):
        self.tx.prepare(self.plan());self.tx.apply()
        self.tx.recover(force=True)
        self.assertEqual((self.photos/'old.jpg').read_bytes(),b'old-image')
        self.assertFalse((self.photos/'new.jpg').exists())


if __name__=='__main__':unittest.main()

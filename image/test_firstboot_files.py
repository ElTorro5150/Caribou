import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).parent))
import firstboot_files as txn

@unittest.skipUnless(os.name == 'posix', 'Linux descriptor/ownership tests')
class PrivateFileTransaction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'etc').mkdir()
        (self.root/'etc/hostname').write_bytes(b'original')
        (self.root/'etc/hostname').chmod(0o600)
        private = self.root/'var/lib/steve-firstboot'
        private.mkdir(parents=True,mode=0o700)
        self.plan = {'etc/hostname':txn.record(b'new-synthetic-secret', uid=os.getuid(),gid=os.getgid()),
                     'etc/hosts':txn.record(b'second-synthetic',uid=os.getuid(),gid=os.getgid())}

    def test_commit_and_idempotency(self):
        self.assertEqual(txn.apply(self.root,b'synthetic-input',self.plan),'committed')
        self.assertEqual((self.root/'etc/hostname').read_bytes(),b'new-synthetic-secret')
        self.assertEqual(txn.apply(self.root,b'synthetic-input',{}),'already-committed')

    def test_synchronous_failure_rolls_back_bytes_and_absence(self):
        def fail(index): raise OSError('injected')
        with self.assertRaisesRegex(RuntimeError,'rolled-back'):
            txn.apply(self.root,b'synthetic-input',self.plan,fail)
        self.assertEqual((self.root/'etc/hostname').read_bytes(),b'original')
        self.assertFalse((self.root/'etc/hosts').exists())
        self.assertEqual(txn.apply(self.root,b'synthetic-input',self.plan),'committed')

    def test_interruption_replays_same_saved_identity(self):
        class Interrupted(BaseException): pass
        def fail(index): raise Interrupted()
        with self.assertRaises(Interrupted): txn.apply(self.root,b'synthetic-input',self.plan,fail)
        different = {'etc/hostname':txn.record(b'wrong-new-secret',uid=os.getuid(),gid=os.getgid())}
        self.assertEqual(txn.apply(self.root,b'synthetic-input',different),'committed')
        self.assertEqual((self.root/'etc/hostname').read_bytes(),b'new-synthetic-secret')

    def test_different_input_cannot_replace_identity(self):
        txn.apply(self.root,b'synthetic-input',self.plan)
        with self.assertRaisesRegex(ValueError,'different-setup'):
            txn.apply(self.root,b'other-input',self.plan)

    def test_committed_tamper_blocks_later_activation_gate(self):
        txn.apply(self.root,b'synthetic-input',self.plan)
        (self.root/'etc/hostname').write_bytes(b'changed-after-commit')
        with self.assertRaisesRegex(ValueError,'committed-files-changed'):
            txn.apply(self.root,b'synthetic-input',self.plan)

    def test_directory_fsync_failure_after_replace_rolls_back(self):
        original = txn.os.fsync
        calls = 0
        def one_shot(fd):
            nonlocal calls
            calls += 1
            if calls == 4: raise OSError('injected directory fsync failure')
            return original(fd)
        with mock.patch.object(txn.os,'fsync',one_shot):
            with self.assertRaisesRegex(RuntimeError,'rolled-back'):
                txn.apply(self.root,b'synthetic-input',self.plan)
        self.assertEqual((self.root/'etc/hostname').read_bytes(),b'original')
        self.assertFalse((self.root/'etc/hosts').exists())

    def test_unsafe_journal_directory_refused(self):
        (self.root/'var/lib/steve-firstboot').chmod(0o755)
        with self.assertRaisesRegex(ValueError,'unsafe-private-journal-directory'):
            txn.apply(self.root,b'synthetic-input',self.plan)
        self.assertEqual((self.root/'etc/hostname').read_bytes(),b'original')

    def test_parent_symlink_refusal(self):
        outside = self.root/'outside'
        outside.mkdir()
        (self.root/'etc/hostname').unlink()
        (self.root/'etc').rmdir()
        (self.root/'etc').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            txn.apply(self.root,b'synthetic-input',self.plan)
        self.assertFalse((outside/'hostname').exists())

    def test_hardlink_refusal(self):
        os.link(self.root/'etc/hostname',self.root/'etc/linked')
        with self.assertRaisesRegex(ValueError,'unsafe-existing-file'):
            txn.apply(self.root,b'synthetic-input',self.plan)

    def test_arbitrary_destination_and_suid_refused(self):
        with self.assertRaisesRegex(ValueError,'invalid-plan-file'):
            txn.apply(self.root,b'synthetic-input',{'etc/other':next(iter(self.plan.values()))})
        self.plan['etc/hostname']['mode'] = 0o4755
        with self.assertRaisesRegex(ValueError,'invalid-plan-metadata'):
            txn.apply(self.root,b'synthetic-input',self.plan)

if __name__ == '__main__': unittest.main()

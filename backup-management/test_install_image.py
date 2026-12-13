import os
from pathlib import Path
import tempfile
import unittest

from install_image import finalize, ENABLED
from inventory import payload, dependencies


@unittest.skipUnless(hasattr(os, 'geteuid') and os.geteuid() == 0,
                     'isolated Linux root fixture')
class OfflineInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='steve-backup-image-', dir='/run')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = Path(__file__).resolve().parents[1]
        files = payload(self.source)
        files.update({target: (self.source/name).read_bytes()
                      for target, name in dependencies().items()})
        for target, data in files.items():
            path = self.root/target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o644)
        (self.root/'etc/systemd/system/multi-user.target.wants').mkdir()
        (self.root/'var/lib').mkdir(parents=True)

    def test_offline_install_is_exact_idempotent_and_does_not_enroll_or_activate(self):
        result = finalize(self.root, self.source)
        self.assertFalse(result['driveEnrolled'])
        self.assertFalse(result['nightlyEnabled'])
        self.assertEqual(result, finalize(self.root, self.source))
        wants = self.root/'etc/systemd/system/multi-user.target.wants'
        self.assertEqual({p.name for p in wants.iterdir()}, set(ENABLED))
        self.assertEqual((self.root/'var/lib/steve-backup-panel').stat().st_mode & 0o777, 0o700)

    def test_changed_payload_refuses_before_any_enablement(self):
        (self.root/'usr/local/libexec/steve-backup-panel/worker.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            finalize(self.root, self.source)
        self.assertFalse(any((self.root/'etc/systemd/system/multi-user.target.wants').iterdir()))

    def test_live_root_enrollment_private_state_and_symlink_roots_refused(self):
        with self.assertRaises(ValueError):
            finalize('/', self.source)
        link = self.root.parent/(self.root.name+'-link')
        link.symlink_to(self.root, target_is_directory=True)
        self.addCleanup(link.unlink)
        with self.assertRaises(ValueError):
            finalize(link, self.source)
        enrollment = self.root/'etc/steve-backup-drive.json'
        enrollment.write_text('{}')
        with self.assertRaises(ValueError):
            finalize(self.root, self.source)
        enrollment.unlink()
        state = self.root/'var/lib/steve-backup-panel'
        state.mkdir(mode=0o700)
        (state/'owner-record').write_bytes(b'synthetic private fixture')
        with self.assertRaises(ValueError):
            finalize(self.root, self.source)

    def test_changed_dependency_refuses_before_any_enablement(self):
        target = next(iter(dependencies()))
        (self.root/target).write_bytes(b'changed dependency')
        with self.assertRaises(ValueError):
            finalize(self.root, self.source)
        self.assertFalse(any((self.root/'etc/systemd/system/multi-user.target.wants').iterdir()))

    def test_unexpected_enablement_link_is_retained_for_review(self):
        link = self.root/'etc/systemd/system/multi-user.target.wants'/ENABLED[0]
        link.symlink_to('../other.service')
        with self.assertRaises(ValueError):
            finalize(self.root, self.source)
        self.assertEqual(os.readlink(link), '../other.service')


if __name__ == '__main__':
    unittest.main()

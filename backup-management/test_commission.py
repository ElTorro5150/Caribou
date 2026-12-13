import os
from pathlib import Path
import tempfile
import unittest

from commission import Backend, Manager, TARGETS


@unittest.skipUnless(hasattr(os, 'geteuid') and os.geteuid() == 0,
                     'isolated Linux root enrollment fixture')
class CommissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='steve-enrollment-test-', dir='/run')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = {'uuid': '12345678-abcd-abcd-abcd-123456789abc',
                     'partitionBytes': 100, 'diskBytes': 200, 'timezone': 'America/Chicago'}

    def fixture(self, name):
        root = self.root/name
        root.mkdir(mode=0o700)
        for path in ('etc/systemd/system', 'mnt', 'var/lib', 'external'):
            (root/path).mkdir(parents=True)
        protected = root/'external/.steve-current-backups-v3'
        protected.mkdir(mode=0o700)
        (protected/'original').write_bytes(b'protected synthetic original')

        class FakeBackend(Backend):
            def __init__(self):
                super().__init__(root)
                self.mounted = False; self.enabled = False; self.backup_verified = False
            def unmounted(self, config):
                if self.mounted: raise ValueError('existing owner mount')
            def reload(self): pass
            def mount(self, config):
                self.mounted = True
                return root/'external/.steve-touch-backups-v1'
            def unmount_ours(self, config): self.mounted = False
            def existing_namespace(self, namespace, config):
                marker = namespace/'verified-same-frame'
                if not marker.is_file() or marker.read_bytes() != b'fixture-admitted':
                    raise ValueError('namespace not independently admitted')
                return {'archive': 'synthetic-verified', 'photoCount': 23}
            def verified_backup(self):
                if not self.backup_verified: raise ValueError('no verified first backup')
            def enable_timer(self): self.enabled = True

        backend = FakeBackend()
        return root, backend, Manager(backend)

    def test_prepare_preserves_originals_and_requires_verified_backup_before_timer(self):
        root, io, manager = self.fixture('good')
        result = manager.prepare(self.plan)
        self.assertFalse(result['nightlyEnabled']); self.assertFalse(io.enabled)
        self.assertEqual((root/'external/.steve-current-backups-v3/original').read_bytes(), b'protected synthetic original')
        self.assertEqual((root/TARGETS['enrollment']).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError): manager.finish()
        self.assertFalse(io.enabled)
        io.backup_verified = True
        self.assertTrue(manager.finish()['nightlyEnabled'])
        self.assertTrue(io.enabled)

    def test_interruption_at_each_publication_recovers_before_or_completes_after_commit(self):
        for phase in ('mount-unit', 'namespace', 'timer-config', 'commit'):
            with self.subTest(phase=phase):
                root, io, manager = self.fixture(phase)
                def fault(at):
                    if at == phase: raise RuntimeError('synthetic interruption')
                with self.assertRaises(RuntimeError): manager.prepare(self.plan, fault)
                self.assertFalse(io.enabled)
                committed = phase == 'commit'
                self.assertEqual((root/TARGETS['enrollment']).exists(), committed)
                self.assertEqual(manager.load()['state'], 'prepared' if committed else 'recovered')
                self.assertEqual((root/TARGETS['mount']).exists(), committed)
                self.assertEqual(io.mounted, committed)
                self.assertEqual((root/'external/.steve-current-backups-v3/original').read_bytes(), b'protected synthetic original')

    def test_unverified_namespace_and_unexpected_changed_config_are_never_deleted(self):
        root, io, manager = self.fixture('namespace')
        namespace = root/'external/.steve-touch-backups-v1'
        namespace.mkdir(mode=0o700)
        (namespace/'owner-backup').write_bytes(b'keep')
        with self.assertRaises(ValueError): manager.prepare(self.plan)
        self.assertEqual((namespace/'owner-backup').read_bytes(), b'keep')
        self.assertFalse((root/TARGETS['enrollment']).exists())
        root, io, manager = self.fixture('changed')
        def fault(phase):
            if phase == 'timer-config':
                (root/TARGETS['mount']).write_bytes(b'new owner configuration')
                raise RuntimeError('synthetic interrupted operation')
        with self.assertRaises(ValueError): manager.prepare(self.plan, fault)
        self.assertEqual((root/TARGETS['mount']).read_bytes(), b'new owner configuration')
        self.assertFalse(io.enabled)

    def test_explicit_same_frame_reenrollment_preserves_backups_and_leaves_timer_off(self):
        root, io, manager = self.fixture('reenroll')
        namespace = root/'external/.steve-touch-backups-v1'
        namespace.mkdir(mode=0o700)
        (namespace/'verified-same-frame').write_bytes(b'fixture-admitted')
        (namespace/'old-backup.tar').write_bytes(b'keep verified prior backup')
        manager.prepare(self.plan)
        self.assertEqual((namespace/'old-backup.tar').read_bytes(), b'keep verified prior backup')
        self.assertFalse(io.enabled)
        self.assertFalse(io.backup_verified)
        with self.assertRaises(ValueError): manager.finish()

    def test_reopened_committed_recovery_keeps_subsequent_archive_and_no_timer_start(self):
        root, io, manager = self.fixture('committed')
        manager.prepare(self.plan)
        backup = root/'external/.steve-touch-backups-v1/new-backup.tar'
        backup.write_bytes(b'synthetic later backup')
        value = manager.load(); value['state'] = 'preparing'; manager.save(value)
        Manager(io).recover()
        self.assertEqual(backup.read_bytes(), b'synthetic later backup')
        self.assertEqual(manager.load()['state'], 'prepared')
        self.assertFalse(io.enabled)


if __name__ == '__main__': unittest.main()

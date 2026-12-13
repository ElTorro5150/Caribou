import functools
import importlib.util
import json
import os
import pathlib
import shutil
import signal
import tempfile
import unittest
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@unittest.skipUnless(os.name == 'posix' and os.geteuid() == 0, 'root Linux regular-file fixtures')
class ProcKernelTransactionTests(unittest.TestCase):
    def setUp(self):
        self.previous_umask = os.umask(0o077)
        self.previous_sigterm = signal.getsignal(signal.SIGTERM)
        self.temp = tempfile.TemporaryDirectory(prefix='public-proc-kernel-test-', dir='/root')
        self.root = pathlib.Path(self.temp.name)
        self.base = module('proc_test_base', 'install_kernel_trial.py')
        self.trial = module('proc_test_trial', 'install_proc_kernel.py')
        trusted_code = self.root / 'fixed-installer.py'
        trusted_code.write_bytes((HERE / 'install_proc_kernel.py').read_bytes())
        self.trial.__file__ = str(trusted_code)
        self.trial.WORKING_BOOT_BYTES = 128
        self.base.CAPACITY = 4096
        self.stock = b'\0' * 4096
        self.working = b'O' * 128 + self.stock[128:]
        self.new = b'N' * 160
        self.base.BOOT_SHA = self.base.sha(self.working[:128])
        self.trial.NEW_BOOT_SHA256 = self.base.sha(self.new)
        self.base.STATE = self.root / 'accepted-trial'
        self.base.STATE.mkdir(mode=0o700)
        self.base.atomic(self.base.STATE / 'private-journal.json', json.dumps({
            'schema': 1, 'phase': 'committed', 'originalSha256': self.base.sha(self.stock),
            'candidateSha256': self.base.sha(self.working)}).encode())
        self.base.PROVISIONED = self.root / 'provisioned'
        self.base.PROVISIONED.touch()
        for attr in ('STATE', 'EXTERNAL', 'INPUT'):
            setattr(self.trial, attr, self.root / attr.lower())
        self.trial.STORAGE = self.root / 'owner-volume'
        self.trial.STORAGE.mkdir(mode=0o755)
        self.trial.STORAGE.chmod(0o755)
        os.chown(self.trial.STORAGE, 1000, 1000)
        self.trial.EXTERNAL = self.trial.STORAGE / '.new-private-recovery'
        self.trial.INPUT.mkdir(mode=0o700)
        self.base.atomic(self.trial.INPUT / 'candidate-boot.img', self.new)
        self.trial.ROLLBACK = self.root / 'rollback.py'
        self.trial.STATUS = self.root / 'status.json'
        self.disk = self.root / 'regular-fixture.img'
        self.disk.write_bytes(self.working)
        self.base.device = lambda: os.open(self.disk, os.O_RDWR)
        self.base.recovery_original = lambda **kwargs: self.stock
        self.base.MODBASE = self.root / 'modules'
        tree = self.base.MODBASE / self.base.RELEASE
        (tree / 'extra').mkdir(parents=True, mode=0o755)
        names = ['xr819_mac', 'xr819_core', 'xr819_wlan', 'pvrsrvkm', 'dc_sunxi',
                 'exfat', 'fuse', 'public_a', 'public_b', 'public_c']
        for name in names:
            relative = 'extra/' + name + '.ko'
            data = ('PUBLIC-FIXTURE-' + name).encode()
            self.base.atomic(tree / relative, data, 0o644)
            self.trial.MODULES[relative] = {'bytes': len(data), 'sha256': self.base.sha(data)}
        (tree / 'modules.dep').write_text('extra/xr819_mac.ko:\nextra/xr819_core.ko: extra/xr819_mac.ko\nextra/xr819_wlan.ko: extra/xr819_core.ko extra/xr819_mac.ko\n')
        def run(*args, **kwargs):
            if args[0] == '/usr/bin/findmnt':
                return 'ext4 ' + str(self.trial.STORAGE)
            if args[0] == '/sbin/modinfo':
                return self.base.RELEASE + ' SMP preempt mod_unload aarch64\n'
            if args[0] == '/sbin/modprobe':
                return '\n'.join('insmod ' + str(tree / ('extra/' + n + '.ko')) for n in names[:3])
            return ''
        self.base.run = run
        self.release = patch.object(self.trial.platform, 'release', return_value=self.base.RELEASE)
        self.release.start()

    def tearDown(self):
        self.release.stop()
        self.temp.cleanup()
        os.umask(self.previous_umask)
        signal.signal(signal.SIGTERM, self.previous_sigterm)

    def install(self):
        self.trial.install(self.base)

    def test_boot_only_update_keeps_modules_and_retains_both_working_copies(self):
        # Reproduce the real W135 rejection: sonic owns the external mount root.
        with self.assertRaises(ValueError):
            self.base.trusted_parent(self.trial.STORAGE)
        before = {str(p): p.read_bytes() for p in self.base.MODBASE.rglob('*') if p.is_file()}
        self.install()
        self.assertEqual(self.disk.read_bytes(), self.new + self.working[len(self.new):])
        for directory in (self.trial.STATE, self.trial.EXTERNAL):
            self.assertEqual((directory / 'working-boot.img').read_bytes(), self.working)
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.base.MODBASE.rglob('*') if p.is_file()})
        status = json.loads(self.trial.STATUS.read_text())
        self.assertTrue(status['bootReadbackVerified'])
        self.assertFalse(status['modulesChanged'])
        self.assertFalse(status['rebootPerformed'])
        self.assertEqual(self.trial.STORAGE.stat().st_uid, 1000)
        self.assertEqual(self.trial.STORAGE.stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.trial.EXTERNAL.stat().st_uid, 0)
        self.assertEqual(self.trial.EXTERNAL.stat().st_mode & 0o777, 0o700)

    def test_unexpected_volume_owner_or_permissions_refused_before_state_or_boot(self):
        for owner, mode in [(0, 0o755), (1000, 0o777), (1001, 0o755)]:
            os.chown(self.trial.STORAGE, owner, owner)
            self.trial.STORAGE.chmod(mode)
            with self.assertRaises(ValueError):
                self.install()
            self.assertFalse(self.trial.STATE.exists())
            self.assertFalse(self.trial.EXTERNAL.exists())
            self.assertEqual(self.disk.read_bytes(), self.working)

    def test_symlink_mount_root_refused_without_following_it(self):
        actual = self.root / 'retained-owner-volume'
        self.trial.STORAGE.rename(actual)
        self.trial.STORAGE.symlink_to(actual, target_is_directory=True)
        with self.assertRaises(OSError):
            self.install()
        self.assertFalse(self.trial.STATE.exists())
        self.assertEqual(list(actual.iterdir()), [])

    def test_directory_swap_cannot_redirect_private_backup_or_boot_write(self):
        outside = self.root / 'must-stay-empty'
        outside.mkdir(mode=0o700)
        retained = self.trial.STORAGE / 'retained-private-copy'
        original_write = self.base.write_exact
        def swapped(fd, data):
            self.trial.EXTERNAL.rename(retained)
            self.trial.EXTERNAL.symlink_to(outside, target_is_directory=True)
            original_write(fd, data)
        self.base.write_exact = swapped
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual((retained / 'working-boot.img').read_bytes(), self.working)
        self.assertEqual(self.disk.read_bytes(), self.working)
        self.assertFalse(self.trial.STATE.exists())

    def test_no_external_file_overwrite_when_directory_name_already_exists(self):
        self.trial.EXTERNAL.mkdir(mode=0o700)
        retained = self.trial.EXTERNAL / 'working-boot.img'
        retained.write_bytes(b'KEEP')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(retained.read_bytes(), b'KEEP')
        self.assertEqual(self.disk.read_bytes(), self.working)

    def test_partial_write_restores_current_working_kernel(self):
        transaction = self.base.BootTransaction
        def fail(fd, data):
            os.pwrite(fd, data[:32], 0)
            raise OSError('synthetic write failure')
        self.base.BootTransaction = functools.partial(transaction, writer=fail)
        with self.assertRaises(OSError):
            self.install()
        self.assertEqual(self.disk.read_bytes(), self.working)
        self.assertEqual(json.loads((self.trial.STATE / 'private-journal.json').read_text())['phase'], 'restored-original')

    def test_manual_rollback_does_not_require_usb_or_original_recovery(self):
        self.install()
        shutil.rmtree(self.trial.EXTERNAL)
        self.base.recovery_original = lambda **kwargs: (_ for _ in ()).throw(AssertionError('must not use USB'))
        self.trial.restore(self.base, manual=True)
        self.assertEqual(self.disk.read_bytes(), self.working)

    def test_owner_rollback_entry_after_reboot_needs_no_ram_staging_directory(self):
        self.install()
        shutil.rmtree(self.trial.INPUT)
        with patch.object(self.trial, 'load_base', return_value=self.base), patch.object(self.trial.sys, 'argv', ['fixed-helper', 'restore-working']):
            self.trial.main()
        self.assertEqual(self.disk.read_bytes(), self.working)

    def test_poststop_preserves_successful_install_and_recovers_prepared_write(self):
        self.install()
        expected = self.disk.read_bytes()
        self.trial.restore(self.base)
        self.assertEqual(self.disk.read_bytes(), expected)
        journal = self.trial.STATE / 'private-journal.json'
        record = json.loads(journal.read_text())
        record['phase'] = 'prepared'
        self.base.atomic(journal, json.dumps(record).encode())
        self.trial.restore(self.base)
        self.assertEqual(self.disk.read_bytes(), self.working)

    def test_changed_working_boot_refused_before_new_state(self):
        self.disk.write_bytes(b'X' + self.working[1:])
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse(self.trial.STATE.exists())

    def test_changed_or_extra_module_refused_before_new_state(self):
        tree = self.base.MODBASE / self.base.RELEASE
        (tree / 'extra/xr819_core.ko').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.disk.read_bytes(), self.working)
        self.assertFalse(self.trial.STATE.exists())

    def test_existing_state_is_retained_and_refused(self):
        self.trial.STATE.mkdir(mode=0o700)
        (self.trial.STATE / 'keep').write_text('retained')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((self.trial.STATE / 'keep').read_text(), 'retained')

    def test_corrupt_rollback_copy_refuses_any_device_write(self):
        self.install()
        self.base.atomic(self.trial.STATE / 'working-boot.img', b'bad')
        expected = self.disk.read_bytes()
        with self.assertRaises(ValueError):
            self.trial.restore(self.base, manual=True)
        self.assertEqual(self.disk.read_bytes(), expected)

    def test_changed_root_helper_or_symlink_refused(self):
        helper = self.root / 'helper.py'
        helper.write_text('raise AssertionError("never execute changed code")')
        self.trial.BASE_HELPER = helper
        with self.assertRaises(ValueError):
            self.trial.load_base()
        helper.unlink()
        helper.symlink_to(HERE / 'install_kernel_trial.py')
        with self.assertRaises(OSError):
            self.trial.load_base()


if __name__ == '__main__':
    unittest.main()

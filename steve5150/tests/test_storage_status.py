import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from steve5150.storage_status import mounts, storage_status, usage


class StorageTests(unittest.TestCase):
    def test_mounts_ignore_subdirectory_bind_and_unescape_spaces(self):
        self.assertEqual(mounts('1 0 8:1 /photos /srv/assets rw - ext4 /dev/sda1 rw\n'
            '2 0 8:1 / /mnt/backup\\040drive rw - ext4 /dev/sda1 rw'), {'8:1': '/mnt/backup drive'})

    def test_mount_removed_is_not_measured_as_internal_storage(self):
        def info(dev): return SimpleNamespace(st_dev=os.makedev(*dev))
        with self.assertRaises(OSError):
            usage('/mnt/frameos', '8:1', stat=lambda p: info((179, 5)),
                  statvfs=lambda p: self.fail('must not measure wrong filesystem'))
        values = iter([info((8, 1)), info((179, 5))])
        with self.assertRaises(OSError):
            usage('/mnt/frameos', '8:1', stat=lambda p: next(values),
                  statvfs=lambda p: SimpleNamespace(f_blocks=100, f_bfree=40, f_bavail=35, f_frsize=4096))

    def test_free_includes_reserved_blocks_and_available_is_separate(self):
        result = usage('/', '179:5', stat=lambda p: SimpleNamespace(st_dev=os.makedev(179, 5)),
            statvfs=lambda p: SimpleNamespace(f_blocks=100, f_bfree=40, f_bavail=35, f_frsize=4096))
        self.assertEqual(result['usedBytes'] + result['freeBytes'], result['totalBytes'])
        self.assertEqual(result['availableBytes'], 35 * 4096)

    def test_external_unmounted_then_mounted_then_detached_and_bind_not_duplicated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            blocks = root / 'block'; blocks.mkdir()
            disk = blocks / 'sda'; disk.mkdir()
            part = disk / 'sda1'; part.mkdir()
            (part / 'partition').write_text('1')
            (part / 'dev').write_text('8:1')
            (part / 'size').write_text('100')
            mountinfo = root / 'mountinfo'
            root_mount = '1 0 179:5 / / rw - ext4 /dev/mmcblk0p5 rw\n'
            mountinfo.write_text(root_mount)
            def measure(path, dev):
                return {'totalBytes': 100, 'usedBytes': 60, 'freeBytes': 40, 'availableBytes': 35}
            with patch.object(Path, 'resolve', lambda p: Path('/sys/devices/usb1') / p.name):
                result = storage_status(blocks, mountinfo, measure)
                self.assertEqual(result['drives'][1]['state'], 'unmounted')
                self.assertNotIn('freeBytes', result['drives'][1])
                mountinfo.write_text(root_mount + '2 0 8:1 / /mnt/frameos rw - ext4 /dev/sda1 rw\n'
                    '3 0 8:1 /backups /srv/backups rw - ext4 /dev/sda1 rw\n')
                result = storage_status(blocks, mountinfo, measure)
                self.assertEqual(len(result['drives']), 2)
                self.assertEqual(result['drives'][1]['freeBytes'], 40)
                self.assertEqual(result['drives'][1]['state'], 'mounted')
            for p in part.iterdir(): p.unlink()
            part.rmdir(); disk.rmdir()
            self.assertEqual(storage_status(blocks, mountinfo, measure)['drives'][1]['state'], 'disconnected')

    def test_sd_emmc_and_nvme_include_mounted_or_unmounted_partitions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            blocks = root / 'block'
            for disk, card_type, device in (
                ('mmcblk0', 'SD', '179:1'), ('mmcblk1', 'MMC', '179:9'), ('nvme0n1', None, '259:1'),
            ):
                base = blocks / disk
                part = base / (disk + 'p1')
                part.mkdir(parents=True)
                (part / 'partition').write_text('1')
                (part / 'dev').write_text(device)
                (part / 'size').write_text('100')
                if card_type:
                    (base / 'device').mkdir()
                    (base / 'device/type').write_text(card_type)
            mountinfo = root / 'mountinfo'
            mountinfo.write_text('1 0 179:1 / / rw - ext4 /dev/mmcblk0p1 rw\n'
                                 '2 0 259:1 / /mnt/photos rw - ext4 /dev/nvme0n1p1 rw\n')
            calls = []
            def measure(path, device):
                calls.append((path, device))
                return {'totalBytes': 100, 'usedBytes': 60, 'freeBytes': 40, 'availableBytes': 35}
            result = storage_status(blocks, mountinfo, measure)
            self.assertTrue(result['available'])
            sd, emmc, nvme, external = result['drives']
            self.assertEqual(sd['label'], 'SD card / partition 1 (system)')
            self.assertEqual(sd['state'], 'mounted')
            self.assertEqual(emmc['label'], 'eMMC / partition 1')
            self.assertEqual(emmc['state'], 'unmounted')
            self.assertEqual(emmc['deviceBytes'], 51200)
            self.assertNotIn('usedBytes', emmc)
            self.assertEqual(nvme['label'], 'NVMe (nvme0n1) / partition 1')
            self.assertEqual(nvme['usedBytes'], 60)
            self.assertEqual(external['state'], 'disconnected')
            self.assertEqual(calls, [('/', '179:1'), ('/mnt/photos', '259:1')])

    def test_missing_inventory_is_unavailable(self):
        self.assertEqual(storage_status(Path('/missing'), Path('/missing')), {'available': False, 'drives': []})


if __name__ == '__main__':
    unittest.main()

import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import bundle


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'snapshot.tar'
        self.sources = {'identity.json': b'private-synthetic-only', 'identity-selection.json': b'{}',
                        'photos/synthetic.jpg': b'synthetic-image', 'settings/slideshow.json': b'{"interval":30}'}

    def test_roundtrip_readback_modes_and_exclusive_retention(self):
        result = bundle.create(self.path, self.sources)
        self.assertEqual(result['photoCount'], 1)
        self.assertEqual(result['settingsCount'], 1)
        self.assertEqual(bundle.verify(self.path, result['sha256']), result)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        original = self.path.read_bytes()
        with self.assertRaises(ValueError): bundle.create(self.path, self.sources)
        self.assertEqual(self.path.read_bytes(), original)

    def test_corruption_and_whole_archive_mismatch_refused(self):
        bundle.create(self.path, self.sources)
        with self.assertRaises(ValueError): bundle.verify(self.path, '0'*64)
        data = self.path.read_bytes().replace(b'synthetic-image', b'damaged---image')
        self.path.write_bytes(data)
        with self.assertRaises(ValueError): bundle.verify(self.path)

    def test_traversal_code_controls_and_unexpected_settings_refused(self):
        for name in ['photos/../oops.jpg', '/photos/a.jpg', 'photos/.steve-control',
                     'photos/nested/a.jpg', 'settings/display_control.json', 'recovery/code.py',
                     'photos/a.jpg:stream', 'photos/\\a.jpg']:
            with self.subTest(name=name), self.assertRaises(ValueError): bundle.limit(name)

    def test_identity_required_and_no_unverified_final_file(self):
        with self.assertRaises(ValueError): bundle.create(self.path, {'photos/a.jpg': b'a'})
        self.assertFalse(self.path.exists())

    def test_symlink_and_hardlink_source_refused(self):
        source = self.root / 'source.jpg'; source.write_bytes(b'synthetic')
        link = self.root / 'link.jpg'; link.symlink_to(source)
        with self.assertRaises(OSError): bundle.create(self.path, {**self.sources, 'photos/link.jpg': link})
        self.assertFalse(self.path.exists())
        link.unlink(); os.link(source, link)
        with self.assertRaises(ValueError): bundle.create(self.path, {**self.sources, 'photos/link.jpg': link})

    def test_oversized_photos_fail_before_final_publish(self):
        with patch.object(bundle, 'MAX_PHOTO', 2), self.assertRaises(ValueError): bundle.create(self.path, self.sources)
        self.assertFalse(self.path.exists())

    def test_extensions_links_appended_archive_and_duplicate_members_refused(self):
        for kind in [tarfile.SYMTYPE, tarfile.XHDTYPE, tarfile.LNKTYPE]:
            with tarfile.open(self.path, 'w', format=tarfile.USTAR_FORMAT) as archive:
                entry = tarfile.TarInfo('evil'); entry.type = kind
                archive.addfile(entry)
            with self.assertRaises(ValueError): bundle.verify(self.path)
        self.path.unlink()
        bundle.create(self.path, self.sources)
        with self.path.open('ab') as out: out.write(b'forbidden trailing data')
        with self.assertRaises(ValueError): bundle.verify(self.path)


if __name__ == '__main__': unittest.main()

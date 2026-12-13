from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).parent))
from terminal_assets import artifacts


class TerminalAssets(unittest.TestCase):
    def test_recovery_payload_includes_terminal_and_typed_menu_transport(self):
        import current_features
        files = current_features.payload(Path(__file__).resolve().parents[1], '1' * 40)
        self.assertIn('etc/profile.d/steve-terminal.sh', files)
        self.assertIn('usr/share/steve-terminal/blesh/ble.sh', files)
        self.assertIn(b'RuntimeDirectoryPreserve=yes', files['etc/systemd/system/steve-wifi-button.service'])
        self.assertIn('usr/local/libexec/steve-wifi-pilot/consume_wifi_request.py', files)

    def test_complete_public_bundle_and_clean_home_defaults(self):
        files = artifacts(Path(__file__).resolve().parents[1])
        self.assertLess(len(files), 128) # Leave room in the 256-artifact boot manifest.
        self.assertIn('usr/share/steve-terminal/blesh/ble.sh', files)
        self.assertTrue(any('/licenses/' in name for name in files))
        home = {name for name in files if name.startswith('home/')}
        self.assertEqual(home, set())
        self.assertIn(b'/usr/share/steve-terminal/init.bash', files['etc/profile.d/steve-terminal.sh'])

    def test_tampered_vendor_archive_refused(self):
        import shutil
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)/'terminal'
            base.mkdir()
            source = Path(__file__).resolve().parents[1]/'terminal'
            shutil.copyfile(source/'vendor.json', base/'vendor.json')
            (base/'ble-pinned.tar.xz').write_bytes(b'changed archive')
            with self.assertRaisesRegex(ValueError, 'digest-mismatch'):
                artifacts(d)


if __name__ == '__main__':
    unittest.main()

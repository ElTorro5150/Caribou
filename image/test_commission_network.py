import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1]/'network-recovery'))
import commission_network
import settings_store as store
from reset_control import Engine


@unittest.skipUnless(os.name == 'posix' and getattr(os, 'geteuid', lambda: -1)() == 0,
                     'Root-owned synthetic filesystem')
class CommissionNetwork(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root/'var/lib/steve-network-reset'
        self.state.mkdir(parents=True, mode=0o700)
        self.profiles = self.root/'etc/NetworkManager/system-connections'
        self.profiles.mkdir(parents=True)
        self.profile = self.profiles/'steve-owner.nmconnection'
        self.uuid = '12345678-1234-4234-8234-123456789abc'
        self.data = ('[connection]\nuuid='+self.uuid+'\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=synthetic-only\n').encode()
        self.profile.write_bytes(self.data)
        self.profile.chmod(0o600)
        self.enrollment = {'schema': 1, 'wifiUuid': self.uuid,
                           'ownerProfileSha256': hashlib.sha256(self.data).hexdigest()}
        store.atomic(self.state/'enrollment.json', json.dumps(self.enrollment).encode())
        self.connected = True
        self.active_uuid = self.uuid
        self.capture_count = 0
        outer = self
        class Ops:
            def device(self, name):
                outer.assertEqual(name, 'wlan0')
                return outer.connected
            def wifi_uuid(self):
                return outer.active_uuid
        class TestEngine(Engine):
            def capture(self):
                outer.capture_count += 1
                super().capture()
        self.factory = lambda **kw: TestEngine(**kw, ops=Ops(), boot='synthetic-boot')

    def run_commission(self):
        return commission_network.commission(self.root, engine_factory=self.factory, store_module=store)

    def test_initial_wifi_capture_then_reentry_preserves_owner_changes(self):
        self.assertEqual(self.run_commission(), 'original-owner-wifi-recovery-ready')
        self.assertEqual((self.state/'installed').stat().st_mode & 0o777, 0o600)
        self.assertTrue(json.loads((self.root/'run/steve-network-reset/status.json').read_bytes())['ready'])
        self.profile.write_bytes(b'later owner profile')
        self.assertEqual(self.run_commission(), 'already-commissioned')
        self.assertEqual(self.capture_count, 1)
        self.assertEqual(self.profile.read_bytes(), b'later owner profile')

    def test_offline_or_guest_connection_never_captures(self):
        self.connected = False
        self.assertEqual(self.run_commission(), 'waiting-for-original-owner-wifi')
        self.connected = True
        self.active_uuid = '87654321-1234-4234-8234-123456789abc'
        self.assertEqual(self.run_commission(), 'waiting-for-original-owner-wifi')
        self.assertFalse((self.state/'installed').exists())
        self.assertEqual(self.capture_count, 0)

    def test_changed_profile_or_extra_profile_refuses(self):
        self.profile.write_bytes(self.data+b'changed=true\n')
        with self.assertRaisesRegex(ValueError, 'profile-changed'):
            self.run_commission()
        self.profile.write_bytes(self.data)
        (self.profiles/'guest.nmconnection').write_bytes(b'synthetic guest')
        with self.assertRaisesRegex(ValueError, 'only-initial'):
            self.run_commission()
        self.assertFalse((self.state/'installed').exists())

    def test_capture_interrupted_before_marker_is_reused(self):
        self.factory(state=self.state, root=self.root, owner=0,
                     status=self.root/'run/steve-network-reset/status.json').capture()
        self.assertEqual(self.run_commission(), 'original-owner-wifi-recovery-ready')
        self.assertEqual(self.capture_count, 1)

    def test_partial_snapshot_is_retained_and_refused(self):
        partial = self.state/'baseline-settings'
        partial.mkdir(mode=0o700)
        (partial/'partial').write_bytes(b'retain')
        with self.assertRaises(ValueError):
            self.run_commission()
        self.assertEqual((partial/'partial').read_bytes(), b'retain')
        self.assertFalse((self.state/'installed').exists())

    def test_profile_change_during_capture_cannot_enable_reset(self):
        original = self.factory
        def factory(**kw):
            engine = original(**kw)
            capture = engine.capture
            def changed_capture():
                self.profile.write_bytes(self.data+b'changed=true\n')
                capture()
            engine.capture = changed_capture
            return engine
        self.factory = factory
        with self.assertRaisesRegex(ValueError, 'captured-owner-profile-changed'):
            self.run_commission()
        self.assertFalse((self.state/'installed').exists())

    def test_linked_marker_or_lock_refuses(self):
        target = self.root/'other'
        target.write_bytes(b'local-network-recovery-v1\n')
        (self.state/'installed').symlink_to(target)
        with self.assertRaises((OSError, ValueError)):
            self.run_commission()
        (self.state/'installed').unlink()
        (self.state/'lock').unlink()
        (self.state/'lock').symlink_to(target)
        with self.assertRaises((OSError, ValueError)):
            self.run_commission()
        self.assertEqual(target.read_bytes(), b'local-network-recovery-v1\n')

import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_image
from install_image import finalize,ENABLED
from inventory import payload


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'isolated Linux root image fixtures')
class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='steve-tailnet-image-',dir='/run')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.source=Path(__file__).resolve().parents[1]
        for name,data in payload(self.source).items():
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(0o644)
        self.wants=self.root/'etc/systemd/system/multi-user.target.wants';self.wants.mkdir()
        (self.root/'var/lib/tailscale').mkdir(parents=True,mode=0o700)
        (self.root/'etc/systemd/system/tailscaled.service').symlink_to('/dev/null')
        self.vendor=self.root/'usr/lib/systemd/system/tailscaled.service';self.vendor.parent.mkdir(parents=True)
        self.vendor.write_bytes(b'synthetic public vendor unit');self.vendor.chmod(0o444)
        pin=patch.object(install_image,'DAEMON_UNIT_SHA256',hashlib.sha256(self.vendor.read_bytes()).hexdigest())
        pin.start();self.addCleanup(pin.stop)

    def test_only_controls_enabled_no_account_or_daemon_activation(self):
        first=finalize(self.root,self.source);self.assertEqual(first,finalize(self.root,self.source))
        self.assertEqual({p.name for p in self.wants.iterdir()},{ENABLED})
        self.assertTrue(first['daemonMasked']);self.assertFalse(first['accountEnrolled']);self.assertFalse(first['remoteWebEnabled'])
        for name,mode in install_image.EMPTY.items():
            self.assertEqual((self.root/name).stat().st_mode&0o777,mode);self.assertFalse(any((self.root/name).iterdir()))

    def test_changed_code_refused_before_state_or_enablement(self):
        (self.root/'usr/local/libexec/steve-tailnet/broker.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):finalize(self.root,self.source)
        self.assertFalse((self.root/'var/lib/steve-tailnet-owner').exists());self.assertFalse(any(self.wants.iterdir()))

    def test_private_account_state_refused_without_reading_or_removing(self):
        secret=self.root/'var/lib/tailscale/tailscaled.state';secret.write_bytes(b'synthetic private state')
        with self.assertRaises(ValueError):finalize(self.root,self.source)
        self.assertEqual(secret.read_bytes(),b'synthetic private state');self.assertFalse(any(self.wants.iterdir()))

    def test_unmasked_or_autoenabled_daemon_refused(self):
        mask=self.root/'etc/systemd/system/tailscaled.service';mask.unlink()
        with self.assertRaises(ValueError):finalize(self.root,self.source)
        mask.symlink_to('/dev/null');(self.wants/'tailscaled.service').symlink_to('../tailscaled.service')
        with self.assertRaises(ValueError):finalize(self.root,self.source)
        self.assertFalse((self.wants/ENABLED).exists())

    def test_live_root_or_symlink_image_refused(self):
        with self.assertRaises(ValueError):finalize('/',self.source)
        link=self.root/'linked';link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):finalize(link,self.source)

    def test_changed_vendor_unit_or_owner_enablement_retained(self):
        self.vendor.chmod(0o644);self.vendor.write_bytes(b'different vendor unit')
        with self.assertRaises(ValueError):finalize(self.root,self.source)
        self.assertFalse(any(self.wants.iterdir()))


if __name__=='__main__':unittest.main()

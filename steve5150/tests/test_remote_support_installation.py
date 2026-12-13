import hashlib
import importlib.util
from pathlib import Path
import unittest
from steve5150 import support_control


class InstallationArtifactTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(__file__).resolve().parents[2]
        spec=importlib.util.spec_from_file_location('remote_installer',self.root/'scripts/install-steve-remote-support.py')
        self.installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.installer)

    def test_root_material_and_live_source_manifest_are_consistent(self):
        for name,(_,expected) in self.installer.MATERIALS.items():
            self.assertEqual(hashlib.sha256((self.root/'scripts'/name).read_bytes()).hexdigest(),expected,name)
        for name,expected in self.installer.SOURCE_HASHES.items():
            self.assertEqual(hashlib.sha256((self.root/'steve5150'/name).read_bytes()).hexdigest(),expected,name)
        self.assertEqual(support_control.BROKER_SHA256,self.installer.MATERIALS['steve-remote-support-broker.py'][1])

    def test_remote_listener_is_unprivileged_loopback_only(self):
        unit=(self.root/'scripts/steve5150-remote.service').read_text()
        self.assertIn('User=sonic\n',unit)
        self.assertIn('--bind 127.0.0.1:5152 ',unit)
        self.assertNotIn('0.0.0.0',unit)
        self.assertIn('NoNewPrivileges=true',unit)

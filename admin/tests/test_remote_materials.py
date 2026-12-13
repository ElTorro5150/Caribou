"""Release remote installer must consume exact, relocatable reviewed materials."""
import hashlib
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('remote_install_materials',ROOT/'scripts/install-steve-remote-support.py')
installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)


class RemoteInstallMaterials(unittest.TestCase):
    def test_sibling_materials_and_all_source_pins_match(self):
        self.assertEqual(installer.STAGE,ROOT/'scripts')
        for name,(_,digest) in installer.MATERIALS.items():
            self.assertEqual(hashlib.sha256((ROOT/'scripts'/name).read_bytes()).hexdigest(),digest)
        for name,digest in installer.SOURCE_HASHES.items():
            self.assertEqual(hashlib.sha256((ROOT/'steve5150'/name).read_bytes()).hexdigest(),digest)

    def test_remote_listener_uses_fixed_loopback_and_no_gunicorn_control_socket(self):
        unit=(ROOT/'scripts/steve5150-remote.service').read_text()
        for required in ('--no-control-socket','--bind 127.0.0.1:5152','User=sonic','NoNewPrivileges=true','ProtectSystem=strict','CapabilityBoundingSet='):
            self.assertIn(required,unit)
        self.assertNotIn('0.0.0.0',unit)
        self.assertIn('ReadWritePaths=/srv/assets /srv/frameos/state/steve5150/app /srv/frameos/state/steve5150/staging',unit)


if __name__=='__main__':unittest.main()

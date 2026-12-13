import importlib.util
from pathlib import Path
import unittest


class InstallerPlanTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2]/'scripts/install-steve-tailscale.py'
        spec = importlib.util.spec_from_file_location('tailscale_installer', path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_accepts_only_three_new_expected_packages(self):
        good = '\n'.join('Inst '+name+' (1.0 Vendor [arm64])' for name in ['iptables','libip6tc2','tailscale'])
        self.module.validate_plan(good)
        for bad in (good+'\nRemv curl [1.0]', good+'\nInst bash (1.0)', good.replace('Inst iptables (','Inst iptables [0.9] ('),good.replace('Inst tailscale ','Inst other '), ''):
            with self.assertRaises(ValueError):
                self.module.validate_plan(bad)

    def test_daemon_override_uses_userspace_without_service_publishing(self):
        override=self.module.UNIT_OVERRIDE
        self.assertIn('--tun=userspace-networking',override)
        for text in ['--ssh','--advertise-routes','--advertise-exit-node','--socks5-server','--outbound-http-proxy-listen']:
            self.assertNotIn(text,override)

    def test_install_uses_only_three_verified_local_files_in_dependency_order(self):
        folder=Path('/private-stage')
        command=self.module.install_command(folder)
        self.assertEqual(command[:2],['dpkg','--install'])
        self.assertEqual([Path(p).name for p in command[2:]],[
            'libip6tc2_1.8.9-2_arm64.deb','iptables_1.8.9-2_arm64.deb','tailscale_1.104.2_arm64.deb'])
        self.assertTrue(all(Path(p).parent==folder for p in command[2:]))

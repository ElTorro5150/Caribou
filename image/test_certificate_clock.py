"""Execute the shipped first-certificate clock guard with isolated fixtures."""
from pathlib import Path
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parent.parent
CERT = '/srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/root.crt'
SYNC = '/run/systemd/timesync/synchronized'


@unittest.skipUnless(sys.platform == 'linux', 'Linux service shell')
class CertificateClock(unittest.TestCase):
    def run_guard(self, existing, synchronized):
        unit = (SOURCE/'deploy/steve5150/steve5150-caddy.service').read_text()
        lines = [line.removeprefix('ExecStartPre=') for line in unit.splitlines()
                 if line.startswith('ExecStartPre=')]
        self.assertEqual(len(lines), 1)
        command = shlex.split(lines[0])
        self.assertEqual(command[:2], ['/bin/sh', '-ec'])
        with tempfile.TemporaryDirectory(prefix='certificate-clock-') as temporary:
            root = Path(temporary)
            certificate = root/'root.crt'
            synchronized_file = root/'synchronized'
            if synchronized:
                synchronized_file.touch()
            if existing:
                certificate.write_text('synthetic existing public certificate\n')
            command[2] = command[2].replace(CERT, str(certificate)).replace(SYNC, str(synchronized_file))
            command[2] = command[2].replace('timeout 110', 'timeout 0.15').replace('sleep 1', 'sleep 0.01')
            self.assertNotIn('adjtimex', command[2])
            self.assertNotIn('systemd-time-wait-sync', command[2])
            result = subprocess.run(command, capture_output=True, timeout=5)
            return result.returncode

    def test_first_certificate_refuses_unsynchronized_clock(self):
        self.assertEqual(self.run_guard(False, False), 124)

    def test_first_certificate_proceeds_after_synchronization(self):
        self.assertEqual(self.run_guard(False, True), 0)

    def test_existing_identity_allows_offline_restart(self):
        self.assertEqual(self.run_guard(True, False), 0)

    @unittest.skipUnless(sys.platform == 'linux' and os.geteuid() == 0
                         and shutil.which('systemd-analyze'), 'Linux root unit check')
    def test_actual_unit_with_provisioning_gate_has_valid_graph(self):
        with tempfile.TemporaryDirectory(prefix='certificate-clock-unit-') as temporary:
            root = Path(temporary)
            units = root/'etc/systemd/system'
            units.mkdir(parents=True)
            for name in ('sysinit.target', 'basic.target', 'shutdown.target',
                         'network-online.target'):
                (units/name).write_text('[Unit]\nDefaultDependencies=no\n')
            for relative in ('bin/sh', 'usr/bin/true', 'usr/bin/test',
                             'srv/frameos/steve5150/bin/caddy'):
                path = root/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile('/usr/bin/true', path)
                path.chmod(0o755)
            for name in ('steve-firstboot.service', 'steve5150-app.service'):
                (units/name).write_text('[Service]\nType=oneshot\nExecStart=/usr/bin/true\n')
            (units/'steve5150-caddy.service').write_bytes(
                (SOURCE/'deploy/steve5150/steve5150-caddy.service').read_bytes())
            dropin = units/'steve5150-caddy.service.d'
            dropin.mkdir()
            (dropin/'steve-firstboot.conf').write_bytes(
                (SOURCE/'image/steve-firstboot-dependency.conf').read_bytes())
            result = subprocess.run(['systemd-analyze', '--root='+str(root),
                                     'verify', 'steve5150-caddy.service'],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn('ordering cycle', (result.stdout+result.stderr).lower())


if __name__ == '__main__':
    unittest.main()

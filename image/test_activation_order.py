"""Exercise the appliance activation graph without starting host services."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parent.parent


@unittest.skipUnless(sys.platform == 'linux' and os.geteuid() == 0
                     and shutil.which('systemd-analyze'), 'Linux root graph check')
class ActivationOrder(unittest.TestCase):
    def graph(self, socket_fixed, paths_fixed):
        with tempfile.TemporaryDirectory(prefix='steve-activation-') as temporary:
            root = Path(temporary)
            units = root/'etc/systemd/system'
            units.mkdir(parents=True)
            (root/'usr/bin').mkdir(parents=True)
            shutil.copyfile('/usr/bin/true', root/'usr/bin/true')
            (root/'usr/bin/true').chmod(0o755)
            targets = {
                'sysinit.target': '', 'shutdown.target': '',
                'sockets.target': 'Before=basic.target\n',
                'paths.target': 'Before=basic.target\n',
                'basic.target': 'After=sockets.target paths.target sysinit.target\nRequires=sockets.target paths.target\n',
                'multi-user.target': 'After=basic.target steve-firstboot.service steve-system-control.socket\n'
                    'Wants=basic.target steve-firstboot.service steve-system-control.socket '
                    'steve-wifi-button.path steve-display-control.path\n',
            }
            for name, edges in targets.items():
                (units/name).write_text('[Unit]\nDefaultDependencies=no\n'+edges)
            (units/'steve-firstboot.service').write_text(
                '[Service]\nType=oneshot\nExecStart=/usr/bin/true\nRemainAfterExit=yes\n')
            (units/'steve-system-control.socket').write_text(
                '[Unit]\nRequires=steve-firstboot.service\nAfter=steve-firstboot.service\n'
                '[Socket]\nListenStream=/run/synthetic-control.sock\nAccept=yes\n')
            (units/'steve-system-control@.service').write_text(
                '[Service]\nExecStart=/usr/bin/true\nStandardInput=socket\n')
            if socket_fixed:
                directory = units/'steve-system-control.socket.d'
                directory.mkdir()
                (directory/'steve-firstboot.conf').write_bytes(
                    (SOURCE/'image/steve-system-control-firstboot.conf').read_bytes())
            paths = {
                'steve-wifi-button.path': SOURCE/'network-pilot/steve-wifi-button.path',
                'steve-display-control.path': SOURCE/'deploy/steve5150/steve-display-control.path',
            }
            for name, source in paths.items():
                if paths_fixed:
                    data = source.read_text()
                    for required in ('DefaultDependencies=no', 'Requires=steve-firstboot.service',
                                     'ConditionPathExists=/run/steve-provisioned',
                                     'Before=shutdown.target', 'Conflicts=shutdown.target'):
                        self.assertIn(required, data)
                else:
                    data = ('[Unit]\nRequires=steve-firstboot.service\nAfter=steve-firstboot.service\n'
                            '[Path]\nPathChanged=/run/synthetic-request\nUnit=synthetic-action.service\n')
                (units/name).write_text(data)
            for name in ('synthetic-action.service', 'steve-wifi-button.service', 'steve-display-schedule.service'):
                (units/name).write_text('[Service]\nType=oneshot\nExecStart=/usr/bin/true\n')
            return subprocess.run(['systemd-analyze', '--root='+str(root), 'verify', 'multi-user.target'],
                                  capture_output=True, text=True, timeout=30)

    def test_original_activation_cycle_is_detected(self):
        result = self.graph(False, False)
        self.assertIn('ordering cycle', (result.stdout+result.stderr).lower())

    def test_socket_correction_alone_does_not_fix_path_cycles(self):
        result = self.graph(True, False)
        self.assertIn('ordering cycle', (result.stdout+result.stderr).lower())

    def test_corrected_source_units_keep_guards_and_have_no_cycles(self):
        result = self.graph(True, True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('ordering cycle', (result.stdout+result.stderr).lower())


if __name__ == '__main__':
    unittest.main()

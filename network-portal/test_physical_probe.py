import unittest
from types import SimpleNamespace
from unittest.mock import patch
import physical_probe as probe

class PhysicalProbeAdmissionTests(unittest.TestCase):
    def test_root_and_no_new_privileges_are_required_before_any_device_or_service(self):
        for uid,flag in [(1000,1),(0,0)]:
            with patch.object(probe.os,'geteuid',return_value=uid),patch.object(probe.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:flag)),patch.object(probe.display,'hardware_nodes') as hardware,patch.object(probe.guard,'ready') as ready:
                with self.assertRaisesRegex(ValueError,'owner-root-no-new-privileges-required'):probe.preflight()
                hardware.assert_not_called();ready.assert_not_called()
    def test_manual_run_without_independent_service_recovery_refused(self):
        with patch.object(probe.os,'geteuid',return_value=0),patch.object(probe.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:1)),patch.object(probe.os,'uname',return_value=SimpleNamespace(machine='aarch64',release='4.9.191-steve-portal-candidate')),patch.object(probe.Path,'read_text',return_value='0::/wrong-service'),patch.object(probe.display,'hardware_nodes') as hardware:
            with self.assertRaisesRegex(ValueError,'fixed-recoverable-physical-test-unit-required'):probe.preflight()
            hardware.assert_not_called()
    def test_explicit_renderer_paths_preserve_the_accepted_default_plan(self):
        self.assertEqual(probe.browser_plan(),probe.browser_plan_for(probe.SESSION,probe.CODE))
        args=probe.browser_plan_for('/run/public-page-fixture','/run/public-renderer-code')
        self.assertIn('/run/public-renderer-code',args)
        self.assertIn('/run/public-page-fixture/x-sockets/X152',args)
        self.assertNotIn(str(probe.SESSION/'x-sockets/X152'),args)
    def test_browser_gets_only_its_own_display_and_public_runtime_no_authority_or_hardware(self):
        args=probe.browser_plan()
        self.assertIn('--unshare-all',args);self.assertNotIn('--cap-add',args)
        binds=[tuple(args[i+1:i+3]) for i,a in enumerate(args) if a in ('--ro-bind','--bind','--dev-bind')]
        self.assertFalse(any(source.startswith('/dev/') for source,target in binds))
        self.assertFalse(any(source in ['/','/etc','/run','/srv','/mnt','/home','/root','/tmp/.X11-unix'] for source,target in binds))
        self.assertIn((str(probe.SESSION/'x-sockets/X152'),'/tmp/.X11-unix/X152'),binds)
        self.assertNotIn(':91',args);self.assertEqual(args[-1],'/test-client.py')

if __name__=='__main__':unittest.main()

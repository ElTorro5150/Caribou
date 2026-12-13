import subprocess,unittest
from types import SimpleNamespace
from unittest.mock import patch
import installer
class GraphCommandTests(unittest.TestCase):
    def test_manual_check_disabled_but_default_target_and_reset_graph_retained(self):
        with patch.object(installer,'run',return_value=SimpleNamespace(stdout='',stderr='')) as run,patch.object(installer,'put'):
            installer.graph()
        args=run.call_args.args
        self.assertIn('--man=no',args);self.assertIn('verify',args)
        self.assertIn('default.target',args);self.assertIn('steve-network-reset.service',args)
        self.assertIn('/etc/systemd/system/steve-upload-wifi.socket',args)
    def test_cycle_warning_still_refused_even_when_analyzer_exits_zero(self):
        with patch.object(installer,'run',return_value=SimpleNamespace(stdout='',stderr='Found ordering cycle on basic.target')),patch.object(installer,'put'),self.assertRaisesRegex(ValueError,'activation-graph-cycle'):
            installer.graph()
    def test_failed_analyzer_preserves_private_diagnostic_before_refusal(self):
        error=subprocess.CalledProcessError(1,['systemd-analyze'],output='',stderr='synthetic missing executable')
        with patch.object(installer,'run',side_effect=error),patch.object(installer,'put') as put,self.assertRaises(subprocess.CalledProcessError):installer.graph()
        self.assertEqual(put.call_args.args,(installer.RETAIN/'graph-verify.log',b'synthetic missing executable',0o600))
if __name__=='__main__':unittest.main()

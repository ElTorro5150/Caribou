import sys,unittest,subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
from reset_control import Operations
from recovery_network import GioNetworkManager

class OperationTests(unittest.TestCase):
 def test_hung_daemon_gets_bounded_fixed_unit_stop_and_kill(self):
  ops=Operations();calls=[]
  def run(*args,**kwargs):
   calls.append((args,kwargs))
   if args==('systemctl','stop','NetworkManager.service') and kwargs.get('timeout')==20:raise subprocess.TimeoutExpired(args,20)
  with patch.object(ops,'run',side_effect=run):ops.stop()
  self.assertIn((('systemctl','kill','--kill-who=all','--signal=SIGKILL','NetworkManager.service'),{'check':False,'timeout':5}),calls)
  self.assertIn((('systemctl','stop','NetworkManager.service'),{'timeout':10}),calls)
 def test_rollback_start_does_not_enable_radio_or_replace_previous_policy(self):
  ops=Operations()
  with patch.object(ops,'run') as run:ops.start()
  self.assertEqual(len(run.call_args_list),3)
  self.assertTrue(all(c.args[:2]==('systemctl','start') for c in run.call_args_list))
 def test_inventory_never_activates_missing_networkmanager(self):
  obj=GioNetworkManager.__new__(GioNetworkManager);obj.GLib=SimpleNamespace(Variant=lambda *v:v);obj.Gio=SimpleNamespace(DBusCallFlags=SimpleNamespace(NO_AUTO_START=2));obj.bus=Mock()
  obj.bus.call_sync.return_value.unpack.return_value=('synthetic',)
  self.assertEqual(obj.call('/fixture','fixture','Read','()',()),('synthetic',))
  self.assertEqual(obj.bus.call_sync.call_args.args[6],2)
 def test_device_ready_requires_usable_local_address(self):
  ops=Operations()
  for ip,expected in [('169.254.1.2/16',False),('127.0.0.1/8',False),('192.0.2.10/24',True)]:
   with patch.object(ops,'run',side_effect=[SimpleNamespace(stdout='100 (connected)',returncode=0),SimpleNamespace(stdout=ip,returncode=0)]):self.assertEqual(ops.device('wlan0'),expected)

if __name__=='__main__':unittest.main()

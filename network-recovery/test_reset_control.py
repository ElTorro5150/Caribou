import importlib.util,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import reset_control as control
import settings_store as store

UUID='11111111-2222-3333-4444-555555555555'
class FakeOperations:
 def __init__(self):self.calls=[];self.fail_ready=False;self.offline=False
 def device(self,name):return True
 def wifi_uuid(self):return UUID
 def stop(self):self.calls.append('stop')
 def start(self,wifi_uuid=None):self.calls.append(('start',wifi_uuid))
 def ready(self):
  if self.fail_ready:raise ValueError('synthetic-network-not-ready')
  return {'wifiConnected':True,'wiredConnected':True}
 def shutting_down(self):return self.offline

class RecoveryTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.root=self.base/'root';self.root.mkdir()
  for name in (*store.TREES,'var/lib/NetworkManager'):(self.root/name).mkdir(parents=True,exist_ok=True)
  self.profile=self.root/'etc/NetworkManager/system-connections/owner.nmconnection'
  self.original=('[connection]\nuuid='+UUID+'\ntype=wifi\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=synthetic-secret\n').encode();self.profile.write_bytes(self.original);self.profile.chmod(0o600)
  (self.root/'etc/network/interfaces').write_text('auto lo\niface lo inet loopback\n')
  (self.root/'etc/resolv.conf').symlink_to('/run/NetworkManager/resolv.conf')
  self.state=self.base/'private';self.state.mkdir(mode=0o700);self.ops=FakeOperations()
  self.engine=control.Engine(self.state,self.root,os.getuid(),self.ops,'boot',self.base/'runtime/status.json')
 def bootstrap(self):self.engine.capture()
 def test_baseline_capture_is_nonactivating_private_and_never_overwritten(self):
  self.bootstrap();self.assertFalse(self.ops.calls);self.assertEqual(self.profile.read_bytes(),self.original)
  with self.assertRaises(ValueError):self.engine.capture()
  self.assertEqual(self.engine.baseline()['wifiUuid'],UUID)
 def test_success_restores_baseline_and_preserves_separate_pre_reset_copy(self):
  self.bootstrap();self.profile.write_bytes(b'BROKEN CURRENT SETTINGS');self.engine.reset()
  self.assertEqual(self.profile.read_bytes(),self.original)
  journal=self.engine.journal();self.assertEqual(journal['phase'],'committed')
  checkpoint=self.state/journal['checkpoint']/'settings';m=store.validate(checkpoint,owner=os.getuid())
  p=m['objects']['etc/NetworkManager/system-connections/owner.nmconnection'];self.assertEqual((checkpoint/p['blob']).read_bytes(),b'BROKEN CURRENT SETTINGS')
  self.assertEqual(json.loads(self.engine.status.read_bytes())['phase'],'complete')
 def test_failed_connectivity_rolls_back_exact_settings_without_force_enabling_radio(self):
  self.bootstrap();self.profile.write_bytes(b'PREVIOUS SETTINGS');self.ops.fail_ready=True
  with self.assertRaises(ValueError):self.engine.reset()
  self.assertEqual(self.profile.read_bytes(),b'PREVIOUS SETTINGS');self.assertEqual(self.engine.journal()['phase'],'rolled-back')
  self.assertEqual(self.ops.calls[-1],('start',None))
 def test_interrupted_reset_recovers_files_on_next_boot_before_network_activation(self):
  self.bootstrap();self.profile.write_bytes(b'PREVIOUS SETTINGS')
  with patch.object(store,'restore',side_effect=KeyboardInterrupt):
   with self.assertRaises(KeyboardInterrupt):self.engine.reset()
  self.assertEqual(self.engine.journal()['phase'],'prepared')
  self.profile.write_bytes(b'PARTLY APPLIED')
  self.engine.boot='new-boot';self.ops.calls=[];self.assertTrue(self.engine.recover(boot_only=True))
  self.assertEqual(self.profile.read_bytes(),b'PREVIOUS SETTINGS');self.assertEqual(self.ops.calls,[])
 def test_same_boot_recovery_does_not_compete_with_running_transaction(self):
  self.bootstrap();name='attempt-'+'a'*32;(self.state/name).mkdir(mode=0o700)
  self.engine.save_journal({'version':1,'phase':'prepared','checkpoint':name,'bootId':'boot'})
  self.assertFalse(self.engine.recover(boot_only=True));self.assertFalse(self.ops.calls)
 def test_completed_stop_hook_preserves_success_status(self):
  self.bootstrap();self.engine.reset();before=self.engine.status.read_bytes();self.assertFalse(self.engine.recover(restart=True));self.assertEqual(self.engine.status.read_bytes(),before)
 def test_shutdown_retains_pending_journal_for_pre_network_boot_recovery(self):
  self.bootstrap();self.profile.write_bytes(b'PREVIOUS SETTINGS');self.ops.offline=True;self.ops.fail_ready=True
  with self.assertRaises(ValueError):self.engine.reset()
  self.assertEqual(self.engine.journal()['phase'],'applied')
  self.assertEqual(self.profile.read_bytes(),b'PREVIOUS SETTINGS')
  self.assertNotEqual(self.ops.calls[-1],('start',None))
  self.engine.boot='next-boot';self.assertTrue(self.engine.recover(boot_only=True));self.assertEqual(self.engine.journal()['phase'],'rolled-back')
 def test_corrupt_baseline_refuses_reset_before_stopping_network(self):
  self.bootstrap();next((self.state/'baseline-settings').glob('*.bin')).write_bytes(b'CORRUPT')
  with self.assertRaises(ValueError):self.engine.reset()
  self.assertFalse(self.ops.calls);self.assertEqual(self.profile.read_bytes(),self.original)
 def test_checkpoint_path_escape_refused(self):
  self.bootstrap();self.engine.save_journal({'version':1,'phase':'prepared','checkpoint':'../../outside','bootId':'old'})
  with self.assertRaises(ValueError):self.engine.recover(boot_only=True)
 def test_agent_only_wifi_secret_cannot_be_advertised_as_working_baseline(self):
  self.profile.write_bytes(self.original.replace(b'psk=synthetic-secret',b'psk-flags=1'))
  with self.assertRaises(ValueError):self.bootstrap()
  self.assertFalse(self.ops.calls)

if __name__=='__main__':unittest.main()

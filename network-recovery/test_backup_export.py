import importlib.util,json,os,sys,tarfile,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import backup_export,reset_control,settings_store

class ExportTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.root=self.base/'root';self.root.mkdir()
  for p in (*settings_store.TREES,'var/lib/NetworkManager'):(self.root/p).mkdir(parents=True,exist_ok=True)
  self.uuid='11111111-2222-3333-4444-555555555555'
  p=self.root/'etc/NetworkManager/system-connections/owner.nmconnection';p.write_text('[connection]\nuuid='+self.uuid+'\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=SYNTHETIC-ONLY\n');p.chmod(0o600)
  self.state=self.base/'private';self.state.mkdir(mode=0o700)
  settings_store.capture(self.state/'baseline-settings',root=self.root,owner=os.getuid(),baseline=True)
  settings_store.atomic(self.state/'baseline-metadata.json',json.dumps({'version':1,'wifiUuid':self.uuid}).encode())
  self.cache=self.base/'cache';self.cache.mkdir(mode=0o750)
 def test_baseline_export_is_separate_private_and_contains_no_unrelated_state(self):
  result=backup_export.export(self.state,self.cache/'network-baseline.tar',os.getuid(),os.getgid(),owner=os.getuid())
  self.assertTrue(result['privateBaselineExportVerified']);self.assertEqual((self.cache/'network-baseline.tar').stat().st_mode&0o777,0o600)
  with tarfile.open(self.cache/'network-baseline.tar') as archive:
   self.assertTrue(all(m.isfile() and m.mode==0o600 and m.name.startswith('network-baseline/') for m in archive.getmembers()))
   self.assertFalse(any('transaction' in n or 'attempt-' in n for n in archive.getnames()))
 def test_corrupt_baseline_cannot_replace_previous_export(self):
  target=self.cache/'network-baseline.tar';target.write_bytes(b'PREVIOUS PRIVATE EXPORT');target.chmod(0o600)
  next((self.state/'baseline-settings').glob('*.bin')).write_bytes(b'CORRUPTED')
  with self.assertRaises(ValueError):backup_export.export(self.state,target,os.getuid(),os.getgid(),owner=os.getuid())
  self.assertEqual(target.read_bytes(),b'PREVIOUS PRIVATE EXPORT')
 def test_symlinked_destination_refused(self):
  target=self.cache/'network-baseline.tar';target.symlink_to(self.root/'etc/NetworkManager/system-connections/owner.nmconnection')
  with self.assertRaises(ValueError):backup_export.export(self.state,target,os.getuid(),os.getgid(),owner=os.getuid())

if __name__=='__main__':unittest.main()

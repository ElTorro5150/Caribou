"""Root transaction failures, synthetic external directories; no block access."""
import base64,hashlib,importlib.util,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'network-upload'))

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Linux root synthetic filesystem required')
class FirstBackupTransactionTests(unittest.TestCase):
 def setUp(self):
  spec=importlib.util.spec_from_file_location('first_private',Path(__file__).parents[1]/'backup-external/first-v2-template.py');self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
  self.tmp=tempfile.TemporaryDirectory(prefix='steve-first-backup-review-',dir='/run');self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  volume=self.root/'external';volume.mkdir();legacy=volume/'.steve-current-backups-v1';legacy.mkdir();self.original=legacy/'older.tar';self.original.write_bytes(b'protected synthetic original')
  paths=[self.root/'backup.py',self.root/'helpers.py'];payload={};pins={}
  for p in paths:
   p.write_bytes(b'OLD=1\n');p.chmod(0o644);pins[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest();data=b'NEW=1\n';payload[str(p)]={'data':base64.b64encode(data).decode(),'sha256':hashlib.sha256(data).hexdigest()}
  self.paths=paths;self.anchor=volume/'.steve-current-backups-v2';self.retain=self.root/'retained'
  for name,value in [('VOLUME',volume),('LEGACY',legacy),('ANCHOR',self.anchor),('HELPERS',self.root/'helper-stage'),('RETAIN',self.retain),('TARGETS',set(payload)),('PAYLOAD',payload),('PINS',pins)]:
   p=patch.object(self.m,name,value);p.start();self.addCleanup(p.stop)
  before=self.m.protect_legacy();p=patch.object(self.m,'preflight',return_value=before);p.start();self.addCleanup(p.stop)
  p=patch.object(self.m,'mount_readonly');self.readonly=p.start();self.addCleanup(p.stop)
  p=patch.object(self.m,'mount_info',return_value={'options':'rw'});p.start();self.addCleanup(p.stop)
 def check_restored(self):
  self.assertTrue(all(p.read_bytes()==b'OLD=1\n' for p in self.paths));self.assertEqual(self.original.read_bytes(),b'protected synthetic original');self.readonly.assert_called_once();self.assertTrue((self.retain/'recovered').exists())
 def test_helper_export_failure_restores_code_and_retains_older_data(self):
  with patch.object(self.m,'command',side_effect=ValueError('synthetic helper failure')):
   with self.assertRaises(ValueError):self.m.install()
  self.check_restored();self.assertFalse(self.anchor.exists())
 def test_new_namespace_retained_on_later_failure_and_older_namespace_untouched(self):
  def command(*args,**kwargs):
   if args[0]=='/usr/sbin/runuser':raise ValueError('synthetic backup failure')
  with patch.object(self.m,'command',side_effect=command):
   with self.assertRaises(ValueError):self.m.install()
  self.check_restored();self.assertTrue((self.anchor/'snapshots').is_dir());self.assertEqual(self.anchor.stat().st_uid,1000)
  self.m.recover();self.readonly.assert_called_once()

if __name__=='__main__':unittest.main()

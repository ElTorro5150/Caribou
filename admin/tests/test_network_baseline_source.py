import importlib.util,os,tempfile,time,unittest
from pathlib import Path

class BaselineSourceTests(unittest.TestCase):
 def setUp(self):
  spec=importlib.util.spec_from_file_location('backup_network_source',Path(__file__).parents[1]/'steve-backup.py');self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.code=self.root/'controller.py';self.bundle=self.root/'private-baseline.tar'
 def test_absent_addon_keeps_existing_backup_behavior(self):self.assertIsNone(self.m.network_baseline_source(self.code,self.bundle))
 @unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'root metadata fixture')
 def test_installed_addon_requires_fresh_private_export(self):
  self.code.write_bytes(b'PUBLIC CODE');self.code.chmod(0o644);self.bundle.write_bytes(b'PRIVATE SYNTHETIC BASELINE');self.bundle.chmod(0o600)
  self.assertEqual(self.m.network_baseline_source(self.code,self.bundle),self.bundle)
  os.utime(self.bundle,(time.time()-600,time.time()-600))
  with self.assertRaises(ValueError):self.m.network_baseline_source(self.code,self.bundle)
 @unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0,'root metadata fixture')
 def test_missing_or_linked_export_is_refused_instead_of_omitted(self):
  self.code.write_bytes(b'PUBLIC CODE');self.code.chmod(0o644)
  with self.assertRaises(FileNotFoundError):self.m.network_baseline_source(self.code,self.bundle)
  self.bundle.symlink_to(self.code)
  with self.assertRaises(ValueError):self.m.network_baseline_source(self.code,self.bundle)

if __name__=='__main__':unittest.main()

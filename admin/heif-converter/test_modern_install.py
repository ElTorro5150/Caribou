import importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('modern_install',Path(__file__).with_name('modern_install.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:-1)()==0,'Root filesystem fixtures')
class ModernTransaction(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory(prefix='heif-modern-test-',dir='/root');self.addCleanup(t.cleanup)
  self.root=Path(t.name);(self.root/'srv/frameos/tools').mkdir(parents=True);(self.root/'var/lib').mkdir(parents=True)
  self.tx=m.Transaction(self.root);self.old=b'original synthetic native converter';self.tx.target.write_bytes(self.old);self.tx.target.chmod(0o755)
  for key in ('OLD_SHA','FILES','WRAPPER'):
   original=getattr(m,key);self.addCleanup(lambda k=key,v=original:setattr(m,k,v))
  m.OLD_SHA=m.sha(self.old);m.WRAPPER=b'public synthetic wrapper'
  self.files={'bin/heif-dec':b'synthetic executable','lib/libheif.so.1':b'synthetic library','origin.json':b'public provenance'}
  m.FILES={n:m.sha(b) for n,b in self.files.items()}
 def test_success_preserves_original_and_recovery_does_not_undo_commit(self):
  self.tx.install(self.files,lambda:None);self.tx.recover()
  self.assertEqual(self.tx.target.read_bytes(),m.WRAPPER);self.assertEqual(self.tx.original.read_bytes(),self.old)
  for n,b in self.files.items():self.assertEqual((self.tx.bundle/n).read_bytes(),b)
  self.assertEqual(self.tx.bundle.stat().st_mode&0o777,0o755)
 def test_failed_uploader_restores_original_and_removes_owned_bundle(self):
  def fail():raise RuntimeError('smoke failed')
  with self.assertRaisesRegex(RuntimeError,'smoke failed'):self.tx.install(self.files,fail)
  self.assertEqual(self.tx.target.read_bytes(),self.old);self.assertFalse(self.tx.bundle.exists());self.tx.recover()
 def test_exclusive_publication_failure_leaves_original_active(self):
  with patch.object(m,'rename_new',side_effect=RuntimeError('publication failure')):
   with self.assertRaisesRegex(RuntimeError,'publication failure'):self.tx.install(self.files,lambda:None)
  self.assertEqual(self.tx.target.read_bytes(),self.old);self.assertFalse(self.tx.stage.exists())
 def test_existing_installation_refused_without_changing_anything(self):
  self.tx.bundle.mkdir();(self.tx.bundle/'keep').write_text('keep')
  with self.assertRaisesRegex(ValueError,'existing-operation'):self.tx.install(self.files,lambda:None)
  self.assertEqual(self.tx.target.read_bytes(),self.old);self.assertEqual((self.tx.bundle/'keep').read_text(),'keep')
 def test_symlinked_original_is_refused(self):
  other=self.root/'original';self.tx.target.rename(other);self.tx.target.symlink_to(other)
  with self.assertRaises(OSError):self.tx.install(self.files,lambda:None)
  self.assertEqual(other.read_bytes(),self.old)
 def test_unknown_original_is_refused(self):
  self.tx.target.write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'accepted-W145'):self.tx.install(self.files,lambda:None)
  self.assertFalse(self.tx.state.exists())
 def test_changed_new_entry_is_retained_not_overwritten(self):
  def fail():self.tx.target.write_bytes(b'changed by another operation');raise RuntimeError()
  with self.assertRaisesRegex(ValueError,'changed-converter-retained'):self.tx.install(self.files,fail)
  self.assertEqual(self.tx.target.read_bytes(),b'changed by another operation');self.assertEqual(self.tx.original.read_bytes(),self.old)
 def test_changed_dependency_retained_after_original_restored(self):
  def fail():(self.tx.bundle/'lib/libheif.so.1').write_bytes(b'changed');raise RuntimeError()
  with self.assertRaisesRegex(ValueError,'changed-bundle-file'):self.tx.install(self.files,fail)
  self.assertEqual(self.tx.target.read_bytes(),self.old);self.assertTrue(self.tx.bundle.exists())
 def test_independent_recovery_after_real_process_exit_during_smoke(self):
  pid=os.fork()
  if pid==0:
   self.tx.install(self.files,lambda:os._exit(73));os._exit(74)
  _,status=os.waitpid(pid,0);self.assertEqual(os.waitstatus_to_exitcode(status),73)
  self.assertEqual(self.tx.target.read_bytes(),m.WRAPPER)
  m.Transaction(self.root).recover();self.assertEqual(self.tx.target.read_bytes(),self.old);self.assertFalse(self.tx.bundle.exists())
 def test_preexisting_journal_cannot_be_replayed(self):
  self.tx.install(self.files,lambda:None)
  with self.assertRaises(ValueError):self.tx.install(self.files,lambda:None)
if __name__=='__main__':unittest.main()

import base64,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import installer as install

@unittest.skipUnless(os.getuid()==0,'trusted root file transaction')
class FileTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.old=self.root/'old.py';self.old.write_bytes(b'OLD');self.old.chmod(0o644)
  self.new=self.root/'new-dir/new.py';self.retain=self.root/'retained'
  self.payload={str(p):{'data':base64.b64encode(data).decode(),'sha256':install.sha(data)} for p,data in [(self.old,b'NEW'),(self.new,b'print("PUBLIC")')]}
  self.files=install.Files(self.payload,{str(self.old):install.sha(b'OLD')},self.retain)
 def test_install_readback_and_retained_original(self):
  self.files.install();self.assertEqual(self.old.read_bytes(),b'NEW');self.assertEqual((self.retain/'0').read_bytes(),b'OLD');self.assertEqual(self.retain.stat().st_mode&0o777,0o700)
 def test_rollback_restores_only_exact_public_files(self):
  self.files.install();self.assertTrue(self.files.rollback());self.assertEqual(self.old.read_bytes(),b'OLD');self.assertFalse(self.new.exists());self.assertFalse(self.new.parent.exists());self.assertTrue(self.retain.exists())
 def test_changed_new_file_is_retained_on_rollback(self):
  self.files.install();self.new.write_bytes(b'CHANGED');self.assertFalse(self.files.rollback());self.assertEqual(self.new.read_bytes(),b'CHANGED');self.assertEqual(self.old.read_bytes(),b'OLD')
 def test_existing_target_refuses_before_old_code_change(self):
  self.new.parent.mkdir();self.new.write_bytes(b'EXISTING')
  with self.assertRaises(ValueError):self.files.install()
  self.assertEqual(self.old.read_bytes(),b'OLD');self.assertFalse(self.retain.exists())
 def test_wrong_original_pin_and_payload_corruption_refuse(self):
  self.old.write_bytes(b'CHANGED')
  with self.assertRaises(ValueError):self.files.preflight()
  self.old.write_bytes(b'OLD');self.payload[str(self.new)]['data']=base64.b64encode(b'CORRUPT').decode()
  with self.assertRaises(ValueError):self.files.preflight()
 def test_linked_parent_is_refused(self):
  (self.root/'elsewhere').mkdir();self.new.parent.symlink_to(self.root/'elsewhere')
  with self.assertRaises(ValueError):self.files.preflight()
 def test_mid_install_failure_can_restore_earlier_writes(self):
  original=install.put
  def fail(path,*args,**kwargs):
   if path==self.old:raise OSError('synthetic failure')
   return original(path,*args,**kwargs)
  with patch.object(install,'put',side_effect=fail):
   with self.assertRaises(OSError):self.files.install()
  # A failed atomic replacement leaves original bytes; rollback must preserve them.
  self.assertEqual(self.old.read_bytes(),b'OLD')
  self.assertTrue(self.files.rollback());self.assertFalse(self.new.exists())

class LifecycleTests(unittest.TestCase):
 def exercise(self,failure=None):
  from types import SimpleNamespace
  from unittest.mock import Mock
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);state=Path(temporary.name)/'private'
  fake=Mock();fake.rollback.return_value=True;calls=[];reports=[]
  def command(*args,**kwargs):
   calls.append(args)
   if failure=='timer-stop' and args==('systemctl','stop','steve-backup.timer'):raise ValueError('timer stop interrupted')
   if failure=='capture' and args[-1]=='capture-baseline':raise ValueError('capture refused')
   if failure=='backup' and args==('systemctl','start','steve-backup.service'):raise ValueError('backup refused')
   if args[:2]==('systemd-analyze','--man=no'):
    return SimpleNamespace(stdout='Ordering cycle' if failure=='graph' else '',stderr='')
   return SimpleNamespace(stdout='success\n',stderr='')
  actual_read=Path.read_bytes
  def data(path):
   if str(path)=='/run/steve-network-reset/status.json':return b'{"phase":"ready","ready":true}'
   return actual_read(path)
  with patch.object(install,'Files',return_value=fake),patch.object(install,'preflight'),patch.object(install,'report',side_effect=lambda *a,**k:reports.append((a,k))),patch.object(install,'run',side_effect=command),patch.object(install,'STATE',state),patch.object(install,'active',side_effect=lambda name:'active' if name in ('steve-network-reset-boot.service','steve-backup.timer') else 'inactive'),patch.object(install,'verify_backup'),patch.object(install,'put'),patch.object(Path,'read_bytes',data):
   if failure:
    with self.assertRaises(ValueError):install.main()
   else:install.main()
  self.assertFalse(any(c[:3] in [('systemctl','restart','NetworkManager.service'),('systemctl','stop','NetworkManager.service'),('systemctl','start','steve-network-reset.service')] for c in calls))
  self.assertIn(('systemctl','start','steve-backup.timer'),calls)
  return fake,calls,reports
 def test_success_captures_and_backs_up_without_resetting_network(self):
  fake,calls,reports=self.exercise();fake.rollback.assert_not_called();self.assertEqual(reports[-1][0],('complete-network-recovery-installed-local-test-pending',));self.assertFalse(reports[-1][1]['networkResetPerformed'])
 def test_capture_failure_restores_code_and_timer_without_network_action(self):
  fake,calls,reports=self.exercise('capture');fake.rollback.assert_called_once();self.assertTrue(reports[-1][1]['rollbackComplete']);self.assertNotIn(('systemctl','stop','steve-backup.service'),calls)
 def test_interrupted_timer_stop_still_restores_timer(self):
  fake,calls,reports=self.exercise('timer-stop');self.assertIn(('systemctl','start','steve-backup.timer'),calls)
 def test_graph_cycle_even_with_exit_zero_refuses_capture(self):
  fake,calls,reports=self.exercise('graph');fake.rollback.assert_called_once();self.assertFalse(any(c[-1]=='capture-baseline' for c in calls))
 def test_backup_failure_disables_new_guard_and_keeps_private_baseline(self):
  fake,calls,reports=self.exercise('backup');self.assertIn(('systemctl','disable','--now','steve-network-reset-boot.service'),calls);self.assertIn(('systemctl','stop','steve-backup.service'),calls);fake.rollback.assert_called_once();self.assertTrue(reports[-1][1]['privateBaselineRetained'])

if __name__=='__main__':unittest.main()

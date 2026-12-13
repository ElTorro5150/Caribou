import hashlib,io,json,os,stat,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import install_kernel_trial as trial

class TransactionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);p=Path(self.tmp.name)
  self.original=b'ORIGINAL PUBLIC FIXTURE'*128;self.device=p/'fake-boot';self.device.write_bytes(self.original)
  self.fd=os.open(self.device,os.O_RDWR);self.addCleanup(os.close,self.fd);self.journal=p/'journal.json'
 def engine(self,writer=trial.write_exact):return trial.BootTransaction(self.fd,self.original,self.journal,writer)
 def test_commit_preserves_unwritten_partition_tail(self):
  self.engine().apply(b'CANDIDATE');self.assertEqual(self.device.read_bytes(),b'CANDIDATE'+self.original[9:]);self.assertEqual(json.loads(self.journal.read_bytes())['phase'],'committed')
 def test_partial_write_error_restores_entire_original(self):
  def failure(fd,data):os.pwrite(fd,data[:4],0);raise OSError('synthetic I/O failure')
  with self.assertRaises(OSError):self.engine(failure).apply(b'CANDIDATE')
  self.assertEqual(self.device.read_bytes(),self.original);self.assertEqual(json.loads(self.journal.read_bytes())['phase'],'restored-original')
 def test_bad_readback_restores_original(self):
  def failure(fd,data):os.pwrite(fd,b'BAD',0)
  with self.assertRaises(ValueError):self.engine(failure).apply(b'CANDIDATE')
  self.assertEqual(self.device.read_bytes(),self.original)
 def test_interrupt_is_rolled_back(self):
  def failure(fd,data):os.pwrite(fd,data[:4],0);raise KeyboardInterrupt
  with self.assertRaises(KeyboardInterrupt):self.engine(failure).apply(b'CANDIDATE')
  self.assertEqual(self.device.read_bytes(),self.original)
 def test_changed_boot_refused_before_journal_or_write(self):
  self.device.write_bytes(b'X'*len(self.original))
  with self.assertRaises(ValueError):self.engine().apply(b'CANDIDATE')
  self.assertFalse(self.journal.exists());self.assertEqual(self.device.read_bytes(),b'X'*len(self.original))
 def test_oversized_candidate_refused(self):
  with self.assertRaises(ValueError):self.engine().apply(b'X'*(len(self.original)+1))
  self.assertEqual(self.device.read_bytes(),self.original)
 def test_interrupted_process_journal_allows_independent_restore(self):
  self.engine().record('prepared');os.pwrite(self.fd,b'PARTIAL',0);self.engine().restore()
  self.assertEqual(self.device.read_bytes(),self.original)

def bundle(count=1,malicious=None,wifi=False):
 entries={};payload={}
 names=['xr819_mac','xr819_core','xr819_wlan','pvrsrvkm','dc_sunxi','fuse','exfat','da380','vf-test','input-polldev'] if wifi else ['fixture'+str(i) for i in range(count)]
 for index in range(count):
  name='extra/'+names[index]+'.ko';data=('PUBLIC MODULE '+str(index)).encode();entries[name]={'bytes':len(data),'sha256':trial.sha(data)};payload[name]=data
 stream=io.BytesIO();prefix='lib/modules/'+trial.RELEASE+'/'
 with tarfile.open(fileobj=stream,mode='w') as tar:
  for name,data in [*payload.items(),('modules.builtin',b'')]:
   i=tarfile.TarInfo(prefix+name);i.size=len(data);tar.addfile(i,io.BytesIO(data))
  if malicious:
   i=tarfile.TarInfo(malicious);i.type=tarfile.SYMTYPE;i.linkname='/etc/shadow';tar.addfile(i)
 return stream.getvalue(),entries

class ModuleTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.destination=Path(self.tmp.name)/'new-release'
 def test_fixed_modules_only_and_modes_readback(self):
  data,entries=bundle();trial.unpack_modules(data,self.destination,entries)
  self.assertEqual((self.destination/'extra/fixture0.ko').read_bytes(),b'PUBLIC MODULE 0')
  self.assertEqual((self.destination/'extra/fixture0.ko').stat().st_mode&0o777,0o644)
 def test_directories_stay_traversable_under_private_root_umask(self):
  data,entries=bundle();old=os.umask(0o077)
  try:trial.unpack_modules(data,self.destination,entries)
  finally:os.umask(old)
  self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode),0o755)
  self.assertEqual(stat.S_IMODE((self.destination/'extra').stat().st_mode),0o755)
 def test_link_and_escape_refused_before_destination_creation(self):
  for name in ['lib/modules/'+trial.RELEASE+'/evil','../../escape']:
   data,entries=bundle(malicious=name)
   with self.assertRaises(ValueError):trial.unpack_modules(data,self.destination,entries)
   self.assertFalse(self.destination.exists())
 def test_module_checksum_mismatch_refused_before_write(self):
  data,entries=bundle();entries['extra/fixture0.ko']['sha256']='0'*64
  with self.assertRaises(ValueError):trial.unpack_modules(data,self.destination,entries)
  self.assertFalse(self.destination.exists())
 def test_existing_release_never_replaced(self):
  self.destination.mkdir();(self.destination/'old').write_bytes(b'RETAIN');data,entries=bundle()
  with self.assertRaises(ValueError):trial.unpack_modules(data,self.destination,entries)
  self.assertEqual((self.destination/'old').read_bytes(),b'RETAIN')

WIFI_GRAPH='extra/xr819_mac.ko:\nextra/xr819_core.ko: extra/xr819_mac.ko\nextra/xr819_wlan.ko: extra/xr819_core.ko extra/xr819_mac.ko\n'
WIFI_LOAD=''.join('insmod /public/extra/'+name+'.ko\n' for name in ['xr819_mac','xr819_core','xr819_wlan'])

class DependencyTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)
 def check(self,graph=WIFI_GRAPH,output=WIFI_LOAD):
  (self.p/'modules.dep').write_text(graph);trial.verify_wifi_dependencies(self.p,output)
 def test_exact_chip_family_and_load_order_pass(self):self.check()
 def test_actual_failed_v1_cross_family_graph_rejected(self):
  graph='extra/xr819_mac.ko:\nextra/xr819_core.ko: extra/xr829_mac.ko\nextra/xr819_wlan.ko: extra/xr829_core.ko extra/xr829_mac.ko\n'
  with self.assertRaisesRegex(ValueError,'wrong-wifi-chip-family'):self.check(graph)
 def test_extra_unused_conflicting_family_rejected(self):
  with self.assertRaisesRegex(ValueError,'conflicting-wifi-chip-family'):self.check(WIFI_GRAPH+'extra/xr829_mac.ko:\n')
 def test_successful_but_wrong_modprobe_family_rejected(self):
  with self.assertRaisesRegex(ValueError,'wrong-wifi-modprobe'):self.check(output=WIFI_LOAD.replace('xr819_core','xr829_core'))
 def test_reordered_or_extra_commands_rejected(self):
  for output in [WIFI_LOAD+'install /bin/true\n','\n'.join(reversed(WIFI_LOAD.splitlines()))]:
   with self.assertRaises(ValueError):self.check(output=output)

@unittest.skipUnless(os.getuid()==0,'root-private recovery trust checks')
class RecoveryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)
  self.capture=self.p/'capture';self.capture.mkdir(mode=0o700);self.external=self.p/'missing-usb'
  self.original=b'ORIGINAL'+b'X'*1016;self.records={}
  for name in ['mmcblk0.img','mmcblk0boot0.img','mmcblk0boot1.img','mmcblk0p1.img','mmcblk0p2.img','mmcblk0p3.img','mmcblk0p4.img']:
   data=self.original if name=='mmcblk0p4.img' else b'FIXTURE';q=self.capture/name;q.write_bytes(data);q.chmod(0o600);self.records[name]={'bytes':len(data),'sha256':trial.sha(data)}
  q=self.capture/'private-manifest.json';q.write_text(json.dumps({'version':1,'files':self.records}));q.chmod(0o600)
 def context(self):
  from contextlib import ExitStack
  stack=ExitStack()
  for name,value in [('CAPTURE',self.capture),('EXTERNAL',self.external),('CAPACITY',len(self.original)),('PUBLIC_ORIGINAL_BYTES',len(self.original)),('PUBLIC_ORIGINAL_SHA',trial.sha(self.original))]:stack.enter_context(patch.object(trial,name,value))
  return stack
 def test_emergency_restore_does_not_require_usb_to_mount(self):
  with self.context():self.assertEqual(trial.recovery_original(external=False),self.original)
 def test_install_does_require_external_copy(self):
  with self.context():
   with self.assertRaises(FileNotFoundError):trial.recovery_original()
 def test_corrupt_internal_copy_refused(self):
  (self.capture/'mmcblk0p4.img').write_bytes(b'CORRUPT')
  with self.context():
   with self.assertRaises(ValueError):trial.recovery_original(external=False)

@unittest.skipUnless(os.getuid()==0,'root complete installer fixture')
class InstallerTests(unittest.TestCase):
 def exercise(self,fail=False,previous=False):
  from contextlib import ExitStack
  t=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(t.cleanup);p=Path(t.name);inp=p/'input';inp.mkdir(mode=0o700)
  base=p/'modules';base.mkdir();rollback=p/'rollback.py';state=p/'state';status=p/'status';boot=b'CANDIDATE';original=b'O'*4096;device=p/'fake-device';device.write_bytes(original)
  data,entries=bundle(10,wifi=True)
  prior=p/'prior';prior.mkdir(mode=0o700)
  old_modules={}
  if previous:
   old_data,old_modules=bundle(13)
   trial.unpack_modules(old_data,base/trial.RELEASE,old_modules)
   q=prior/'private-journal.json';q.write_text(json.dumps({'schema':1,'phase':'restored-original'}));q.chmod(0o600)
  provisioned=p/'provisioned';provisioned.write_bytes(b'PUBLIC FIXTURE READY')
  trusted_code=p/'trusted-installer.py';trusted_code.write_bytes(Path(trial.__file__).read_bytes());trusted_code.chmod(0o644)
  for name,value in [('candidate-boot.img',boot),('modules.tar',data)]:q=inp/name;q.write_bytes(value);q.chmod(0o600)
  calls=[];real_resolve=Path.resolve
  def resolve(q,*args,**kwargs):return base if str(q)=='/lib/modules' else real_resolve(q,*args,**kwargs)
  def run(*args,**kwargs):
   calls.append(args)
   if args[:2]==('/sbin/modinfo','-F'):return trial.RELEASE+' SMP preempt mod_unload aarch64\n'
   if args[0]=='/sbin/depmod':(base/trial.RELEASE/'modules.dep').write_text(WIFI_GRAPH)
   if args[0]=='/sbin/modprobe' and args[-1]=='xr819_wlan':return WIFI_LOAD
   return ''
  real_apply=trial.BootTransaction.apply
  def apply(tx,prefix):
   if fail:tx.record('prepared');os.pwrite(tx.fd,b'PARTIAL',0);raise RuntimeError('simulated worker failure')
   return real_apply(tx,prefix)
  with ExitStack() as stack:
   for name,value in [('__file__',str(trusted_code)),('PROVISIONED',provisioned),('INPUT',inp),('MODBASE',base),('ROLLBACK',rollback),('STATE',state),('PRIOR_STATE',prior),('RETAINED_MODULES',old_modules),('STATUS',status),('MODULES',entries),('BOOT_SHA',trial.sha(boot)),('BUNDLE_SHA',trial.sha(data))]:stack.enter_context(patch.object(trial,name,value))
   stack.enter_context(patch.object(trial.platform,'release',return_value='4.9.191'));stack.enter_context(patch.object(trial,'recovery_original',return_value=original));stack.enter_context(patch.object(trial,'run',side_effect=run));stack.enter_context(patch.object(Path,'resolve',resolve));stack.enter_context(patch.object(trial,'device',side_effect=lambda:os.open(device,os.O_RDWR)));stack.enter_context(patch.object(trial.BootTransaction,'apply',apply))
   if fail:
    with self.assertRaises(RuntimeError):trial.install()
    trial.restore();self.assertEqual(device.read_bytes(),original)
   else:
    trial.install();trial.restore();self.assertEqual(device.read_bytes(),boot+original[len(boot):])
   result=json.loads(status.read_bytes())
   self.assertFalse(any('reboot' in args or (args and args[0]=='systemctl') for args in calls))
   self.assertTrue((base/trial.RELEASE/'extra/xr819_core.ko').exists());self.assertTrue(rollback.exists())
   if previous:self.assertEqual((state/'retained-v1-module-tree/extra/fixture0.ko').read_bytes(),b'PUBLIC MODULE 0')
   return result
 def test_complete_fixture_installs_candidate_without_reboot(self):self.assertEqual(self.exercise()['state'],'complete-kernel-candidate-installed-reboot-pending')
 def test_independent_stop_hook_restores_failed_trial(self):self.assertEqual(self.exercise(True)['state'],'failed-kernel-trial-original-boot-restored')
 def test_failed_trial_modules_preserved_during_corrected_retry(self):self.assertEqual(self.exercise(previous=True)['state'],'complete-kernel-candidate-installed-reboot-pending')

@unittest.skipUnless(os.getuid()==0,'root previous-trial trust checks')
class RetainedModuleTests(unittest.TestCase):
 def setUp(self):
  from contextlib import ExitStack
  self.tmp=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)
  self.base=self.p/'modules';self.base.mkdir();self.prior=self.p/'prior';self.prior.mkdir(mode=0o700)
  data,self.inventory=bundle(13);trial.unpack_modules(data,self.base/trial.RELEASE,self.inventory)
  self.journal=self.prior/'private-journal.json';self.journal.write_text(json.dumps({'schema':1,'phase':'restored-original'}));self.journal.chmod(0o600)
  self.stack=ExitStack();self.addCleanup(self.stack.close)
  for name,value in [('MODBASE',self.base),('PRIOR_STATE',self.prior),('RETAINED_MODULES',self.inventory)]:self.stack.enter_context(patch.object(trial,name,value))
 def test_exact_rolled_back_tree_admitted(self):self.assertTrue(trial.verify_retained_modules())
 def test_unrestored_previous_trial_refused(self):
  self.journal.write_text(json.dumps({'schema':1,'phase':'committed'}))
  with self.assertRaisesRegex(ValueError,'previous-trial-must'):trial.verify_retained_modules()
 def test_unknown_or_modified_module_refused(self):
  (self.base/trial.RELEASE/'extra/fixture0.ko').write_bytes(b'CHANGED')
  with self.assertRaisesRegex(ValueError,'previous-module-pin'):trial.verify_retained_modules()
 def test_symlink_refused(self):
  q=self.base/trial.RELEASE/'extra/fixture0.ko';q.unlink();q.symlink_to('/etc/shadow')
  with self.assertRaisesRegex(ValueError,'untrusted-previous-module'):trial.verify_retained_modules()

if __name__=='__main__':unittest.main()

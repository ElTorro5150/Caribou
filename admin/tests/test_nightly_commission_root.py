"""Synthetic root unit-install lifecycle; all mount/service commands mocked."""
import base64,hashlib,json,os,stat,subprocess,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Linux root filesystem fixture required')
class NightlyCommissionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='steve-nightly-v2-review-',dir='/run');self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  p=Path(__file__).parents[1]/'backup-external/commission-v2-template.py'
  self.m=types.ModuleType('nightly_fixture');self.m.__dict__.update(__PUBLIC_PAYLOAD__={},__EXISTING_PINS__={})
  exec(compile(p.read_bytes(),str(p),'exec'),self.m.__dict__);m=self.m
  for key,value in {'VOLUME':'volume','DEST':'app/backups','UNITS':'units','CODE':'code','STATUS':'status.json','RECEIPT':'receipt.json','PROVISIONED':'ready','REVIEW':'review.json','HELPERS':'helpers','LEGACY_PROOF':'legacy-proof.json'}.items():setattr(m,key,self.root/value)
  for q in (m.VOLUME,m.DEST.parent,m.UNITS,m.CODE,m.HELPERS):q.mkdir(parents=True,exist_ok=True)
  m.HELPERS.chmod(0o750);os.chown(m.VOLUME,1000,1000);m.ANCHOR=m.VOLUME/'.steve-current-backups-v2'
  for q in (m.ANCHOR,m.ANCHOR/'snapshots'):q.mkdir(mode=0o700);os.chown(q,1000,1000)
  self.old=m.ANCHOR/'snapshots/synthetic-first.tar';self.old.write_bytes(b'SYNTHETIC NEW PRIVATE SNAPSHOT');self.old.chmod(0o600);os.chown(self.old,1000,1000);self.proof=m.identity(self.old)
  m.PROVISIONED.touch();m.REVIEW.write_text(json.dumps({'filesystemClean':True,'journalReplayNeeded':False}))
  summary={k:True for k in ('archiveUnchanged','restoredFileReadbackVerified','databaseIntegrityVerified','foreignKeysVerified','transientAccessEmpty','correctedDirectoryPermissionsVerified','driveStillReadOnly')};summary['state']='complete-existing-private-backup-readonly-restore-verified'
  m.RECEIPT.write_text(json.dumps({'summary':summary,'privateArchiveIdentity':self.proof}));m.RECEIPT.chmod(0o600)
  legacy=m.VOLUME/'.steve-current-backups-v1';legacy.mkdir();self.legacy=legacy/'protected-original.tar';self.legacy.write_bytes(b'PROTECTED OLD FIXTURE')
  metadata={str(q.relative_to(m.VOLUME)):[q.stat().st_dev,q.stat().st_ino,q.stat().st_size,q.stat().st_mtime_ns,q.stat().st_uid,stat.S_IMODE(q.stat().st_mode)] for q in (legacy,self.legacy)}
  m.LEGACY_PROOF.write_text(json.dumps(metadata));m.LEGACY_PROOF.chmod(0o600)
  for name in m.NAMES:
   data=b'# synthetic public payload\n'
   if name=='mnt-frameos.mount':data=b'What=/dev/disk/by-uuid/@STORAGE_UUID@\nConditionPathExists=/dev/disk/by-uuid/@STORAGE_UUID@\n'
   m.PAYLOAD[name]={'data':base64.b64encode(data).decode(),'sha256':hashlib.sha256(data).hexdigest()}
   if name in ('steve-backup.py','steve-backup-helpers.py'):
    q=m.CODE/name;q.write_bytes(data);q.chmod(0o644);m.EXISTING[name]=hashlib.sha256(data).hexdigest()
  self.calls=[]
  for name,method in [('output',self.output),('command',self.command)]:
   p=patch.object(m,name,side_effect=method);p.start();self.addCleanup(p.stop)
 def output(self,*args):
  if args[0]=='lsblk':return '123731968000' if args[-1]=='/dev/sdb' else '112742891520'
  if args[0]=='findmnt':return json.dumps({'filesystems':[{'source':'/dev/sdb1','target':str(self.m.VOLUME),'fstype':'ext4','options':'ro,norecovery'}]})
  if args[0]=='tune2fs':return 'Filesystem state: clean\nFilesystem features: has_journal extent'
  if args[0]=='blkid':return '11111111-2222-3333-4444-555555555555'
  if args[:2]==('systemctl','is-enabled'):return 'enabled'
  if args[:2]==('systemctl','is-active'):return 'active'
  if args[:2]==('systemctl','show'):return 'ActiveState=inactive\nSubState=dead\nResult=success'
  raise AssertionError('Unexpected synthetic output request')
 def command(self,*args,**kwargs):self.calls.append(args);return subprocess.CompletedProcess(args,1 if args[0]=='findmnt' else 0,'','')
 def test_reviewed_existing_code_and_private_receipt_preflight(self):
  old,proof,uuid=self.m.preflight();self.assertEqual(old,self.old);self.assertEqual(proof,self.proof)
 def test_changed_existing_code_or_older_archive_refused_before_mutation(self):
  self.legacy.write_bytes(b'CHANGED');self.assertRaises(ValueError,self.m.preflight);self.assertFalse(self.calls)
 def test_changed_new_archive_refused(self):
  self.old.write_bytes(b'CHANGED');self.assertRaises(ValueError,self.m.preflight);self.assertFalse(self.calls)
 def test_six_new_files_only_and_rollback_preserves_both_old_and_new_backups(self):
  _,_,uuid=self.m.preflight();written=[];self.m.write_payload(uuid,written);self.assertEqual(len(written),6)
  self.assertNotIn(b'@STORAGE_UUID@',(self.m.UNITS/'mnt-frameos.mount').read_bytes())
  self.assertTrue(self.m.rollback(written,False));self.assertEqual(self.m.identity(self.old),self.proof);self.assertEqual(self.legacy.read_bytes(),b'PROTECTED OLD FIXTURE')
  self.assertTrue(all((self.m.CODE/name).exists() for name in self.m.EXISTING))
 def test_failure_lifecycle_retains_existing_code_and_external_outputs(self):
  with patch.object(self.m,'activate',side_effect=ValueError('synthetic activation failure')):self.assertRaises(ValueError,self.m.main)
  self.assertTrue(json.loads(self.m.STATUS.read_bytes())['driveReturnedReadOnly']);self.assertFalse(self.m.DEST.exists());self.assertEqual(self.m.identity(self.old),self.proof)
 def test_timer_enabled_only_after_hardened_backup_verification(self):
  events=[]
  with patch.object(self.m,'activate',side_effect=lambda:events.append('service')),patch.object(self.m,'verify_archives',side_effect=lambda *a:(events.append('verified') or 2)):
   self.m.main()
  self.assertEqual(events,['service','verified']);self.assertIn(('systemctl','enable','--now','steve-backup.timer'),self.calls)
  self.assertEqual(self.legacy.read_bytes(),b'PROTECTED OLD FIXTURE')

if __name__=='__main__':unittest.main()

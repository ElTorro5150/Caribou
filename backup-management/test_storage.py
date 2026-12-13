"""Admission of the enrolled volume in systemd's protected mount namespace."""
import copy,json,os,stat,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import storage

class EnrollmentTests(unittest.TestCase):
    def config(self):
        return {'schema':1,'uuid':'12345678-1234-1234-1234-123456789abc',
                'partitionBytes':100,'diskBytes':200,'mountUnitSha256':'a'*64}

    def test_exact_enrollment_only(self):
        value=self.config()
        with patch.object(storage,'private_read',return_value=json.dumps(value).encode()):
            self.assertEqual(storage.configuration(),value)

    def test_unexpected_paths_commands_uuid_and_size_refused(self):
        for change in [{'path':'/tmp/drive'},{'uuid':'../../dev/mmcblk0'}, {'schema':True},
                       {'partitionBytes':200},{'partitionBytes':True},{'mountUnitSha256':'unknown'}]:
            with self.subTest(change=change),patch.object(storage,'private_read',return_value=json.dumps({**self.config(),**change}).encode()),self.assertRaises(ValueError):
                storage.configuration()

    def test_changed_mount_unit_never_runs_systemd_or_discovers_devices(self):
        with patch.object(storage,'private_read',return_value=b'changed unit'),patch.object(storage,'run') as run,patch.object(storage,'device') as device,self.assertRaises(ValueError):
            storage.ensure_mounted(self.config())
        run.assert_not_called();device.assert_not_called()

    def test_missing_or_wrong_device_never_mounts(self):
        import hashlib
        value={**self.config(),'mountUnitSha256':hashlib.sha256(b'unit').hexdigest()}
        with patch.object(storage,'private_read',return_value=b'unit'),patch.object(storage,'device',side_effect=ValueError('wrong drive')),patch.object(storage,'run') as run,self.assertRaises(ValueError):
            storage.ensure_mounted(value)
        run.assert_not_called()

@unittest.skipUnless(hasattr(os,'makedev'),'Linux block-device admission')
class MountedVolume(unittest.TestCase):
 def setUp(self):
  self.dev=os.makedev(8,17)
  self.row={'target':'/mnt/stevebackup','fstype':'ext4','options':'rw,nosuid,nodev,noexec,relatime,data=ordered','maj:min':'8:17','fsroot':'/'}
 def admit(self,rows,device=None,linked=False,owner=0,mode=0o755):
  result=SimpleNamespace(stdout=json.dumps({'filesystems':rows}))
  def info(path):return SimpleNamespace(st_dev=123 if path==Path('/') else (self.dev if device is None else device),st_uid=owner,st_mode=stat.S_IFDIR|mode)
  with patch('storage.device',return_value=self.dev),patch('storage.run',return_value=result),patch.object(Path,'is_symlink',return_value=linked),patch.object(Path,'stat',info):
   return storage.admitted_mount({})
 def test_single(self):self.assertEqual(self.admit([self.row]),storage.MOUNT/storage.NAMESPACE)
 def test_identical_systemd_stack(self):self.assertEqual(self.admit([self.row,copy.deepcopy(self.row)]),storage.MOUNT/storage.NAMESPACE)
 def test_conflicting_stack(self):
  for field,value in [('options','ro,nosuid,nodev,noexec'),('maj:min','8:33'),('fsroot','/subdirectory'),('target','/mnt/other'),('fstype','tmpfs')]:
   with self.subTest(field=field):
    other={**self.row,field:value}
    with self.assertRaises(ValueError):self.admit([self.row,other])
 def test_wrong_same_device_stack(self):
  for field,value in [('maj:min','8:33'),('fsroot','/subdirectory'),('target','/mnt/other'),('fstype','tmpfs')]:
   with self.subTest(field=field):
    row={**self.row,field:value}
    with self.assertRaises(ValueError):self.admit([row,row.copy()])
 def test_mount_options_required(self):
  for missing in ('rw','nosuid','nodev','noexec'):
   row={**self.row,'options':','.join(x for x in self.row['options'].split(',') if x!=missing)}
   with self.subTest(missing=missing),self.assertRaises(ValueError):self.admit([row,row.copy()])
 def test_reject_children(self):
  with self.assertRaises(ValueError):self.admit([{**self.row,'children':[self.row]}])
 def test_reject_empty_or_excess(self):
  for rows in ([],[self.row]*3):
   with self.assertRaises(ValueError):self.admit(rows)
 def test_reject_symlink(self):
  with self.assertRaises(ValueError):self.admit([self.row],linked=True)
 def test_reject_changed_device(self):
  with self.assertRaises(ValueError):self.admit([self.row],device=os.makedev(8,33))
 def test_reject_unsafe_ownership(self):
  for owner,mode in ((1000,0o755),(0,0o777)):
   with self.assertRaises(ValueError):self.admit([self.row],owner=owner,mode=mode)

if __name__=='__main__':unittest.main()

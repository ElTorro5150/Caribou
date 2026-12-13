import os,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from capture_boot_review import copy_checked,safe_directory

class CaptureTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.source=self.root/'synthetic-emmc';self.data=b'PUBLIC SYNTHETIC BLOCK DATA'*100;self.source.write_bytes(self.data);self.out=self.root/'private-copy'
 def test_double_read_copy_is_private_and_source_unchanged(self):
  result=copy_checked(self.source,self.out,len(self.data),1024,block=False)
  self.assertEqual(result['bytes'],1024);self.assertEqual(self.out.read_bytes(),self.data[:1024]);self.assertEqual(self.source.read_bytes(),self.data)
  if os.name=='posix':self.assertEqual(self.out.stat().st_mode&0o777,0o600)
 def test_wrong_capacity_refused_before_output(self):
  with self.assertRaises(ValueError):copy_checked(self.source,self.out,len(self.data)+1,1024,block=False)
  self.assertFalse(self.out.exists())
 def test_existing_output_is_never_overwritten(self):
  self.out.write_bytes(b'RETAIN')
  with self.assertRaises(FileExistsError):copy_checked(self.source,self.out,len(self.data),1024,block=False)
  self.assertEqual(self.out.read_bytes(),b'RETAIN')
 def test_external_volume_owner_exception_is_exact_and_does_not_allow_shared_writes(self):
  import stat
  from types import SimpleNamespace
  target=Path('/mnt/frameos')
  def info(p):return SimpleNamespace(st_mode=stat.S_IFDIR|0o755,st_uid=1000 if p==target else 0)
  with patch.object(Path,'lstat',info):
   safe_directory(target,external=True)
   with self.assertRaises(ValueError):safe_directory(target)
  def shared(p):return SimpleNamespace(st_mode=stat.S_IFDIR|0o777,st_uid=1000 if p==target else 0)
  with patch.object(Path,'lstat',shared):
   with self.assertRaises(ValueError):safe_directory(target,external=True)
 def test_source_change_during_capture_is_detected_and_partial_retained(self):
  original=os.fdopen;source=self.source
  class Reader:
   def __init__(self,inner):self.inner=inner
   def __enter__(self):return self
   def __exit__(self,*args):return self.inner.__exit__(*args)
   def __getattr__(self,name):return getattr(self.inner,name)
   def seek(self,*args):source.write_bytes(b'X'*len(source.read_bytes()));return self.inner.seek(*args)
  def opened(fd,mode,*args,**kwargs):
   inner=original(fd,mode,*args,**kwargs);return Reader(inner) if mode=='rb' else inner
  with patch('capture_boot_review.os.fdopen',side_effect=opened):
   with self.assertRaises(ValueError):copy_checked(self.source,self.out,len(self.data),1024,block=False)
  self.assertEqual(self.out.read_bytes(),self.data[:1024])
 @unittest.skipUnless(os.name=='posix','Linux no-follow block checks')
 def test_regular_or_linked_source_cannot_impersonate_live_block_device(self):
  with self.assertRaises(ValueError):copy_checked(self.source,self.out,len(self.data),1024)
  link=self.root/'link';link.symlink_to(self.source)
  with self.assertRaises(OSError):copy_checked(link,self.out,len(self.data),1024,block=False)

if __name__=='__main__':unittest.main()

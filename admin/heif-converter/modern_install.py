"""Owner-terminal update: private signed Debian HEIF tool, no OS library update."""
import ctypes,fcntl,hashlib,io,json,os,platform,signal,stat,subprocess,sys,tempfile,zipfile
from pathlib import Path

OLD_SHA='4bbb50eb29fb952507df38b34fe27f8ac82edb8e5be4cf759d704fd06536e68d'
APP_SHA='daf1e12469cd139bfc0bbb325aa7e15e3f714c698471e616250d5a4ceb1a6251'
ZIP_SHA='1f3dc8e16a7c828a10c9c5cb73d9097ecb0d00af9080b50f0c322cf2b394e5cc'
FIXTURE_SHA='a01e6994f1f7f4338c0b8f8a5b9d303207e1d2873190313b03e8690a360c77be'
FILES={'origin.json':'34a4af4e1acffd31bafbb9cc392c949f6ea63921d114853c72220793dd01b632',
 'bin/heif-dec':'5ea267b074c8431e191d50a90d6f2c8cd8cddaa0f4ebe2195e8e06c6767a5575',
 'lib/libheif.so.1':'cfc819dc49c5595f2820dac1b238e8474487ee217210d2e082aba6597aaba6f1',
 'plugins/libheif-libde265.so':'91c09b30ce5b88ee94390ddbeffd2f98731c51f263b1c69f1548c2b584005734',
 'licenses/libheif-examples.copyright':'c98ad382697d5b6a6b3166b593d3ca4028361f5df0ccffdc2638b87aedb606ad',
 'licenses/libheif-plugin-libde265.copyright':'c98ad382697d5b6a6b3166b593d3ca4028361f5df0ccffdc2638b87aedb606ad',
 'licenses/libheif1.copyright':'c98ad382697d5b6a6b3166b593d3ca4028361f5df0ccffdc2638b87aedb606ad'}
WRAPPER=b'''#!/bin/sh
set -eu
[ "$#" -eq 2 ] || exit 64
exec /usr/bin/env -i PATH=/usr/bin:/bin /usr/bin/prlimit --cpu=25:25 --core=0:0 --as=2147483648:2147483648 --fsize=536870912:536870912 -- /usr/bin/env -i PATH=/usr/bin:/bin LD_LIBRARY_PATH=/srv/frameos/tools/heif-modern-v1/lib LIBHEIF_PLUGIN_PATH=/srv/frameos/tools/heif-modern-v1/plugins /srv/frameos/tools/heif-modern-v1/bin/heif-dec --quiet --codec-threads 2 --tile-threads 1 --png-compression-level 1 -- "$1" "$2"
'''
RUN=Path('/run/steve-heif-modern-install-v1')
SMOKE=r'''
import io,os,sys
from pathlib import Path
from PIL import Image
from werkzeug.datastructures import FileStorage
sys.path.insert(0,'/srv/frameos/steve5150/app')
from steve5150.uploads import store_upload
assert os.geteuid()==1000
p=Path(sys.argv[1]);a=p/'assets';s=p/'staging';a.mkdir(mode=0o700);s.mkdir(mode=0o700)
for name in ('public.heic','public.heif'):
 r=store_upload(FileStorage(stream=io.BytesIO((p/'generated.heic').read_bytes()),filename=name),
  assets_dir=a,staging_dir=s,max_file_bytes=50*1024**2,min_free_bytes=0)
 with Image.open(r.path) as im:assert im.format=='JPEG' and im.size==(1024,600)
assert not list(s.iterdir())
print('PASS: generated HEIC and HEIF through actual UID1000 uploader')
'''

def sha(b):return hashlib.sha256(b).hexdigest()
def trusted(p):
 for q in (p,*p.parents):
  i=q.lstat()
  if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('trusted-root-directory-required')
def read(p,links=(1,),limit=4*1024**2):
 fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb') as f:
  i=os.fstat(f.fileno())
  if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022 or i.st_nlink not in links or i.st_size>limit:raise ValueError('trusted-root-file-required')
  b=f.read(limit+1)
  if len(b)!=i.st_size:raise ValueError('file-size-changed')
  return b
def sync(p):
 fd=os.open(p,os.O_RDONLY);os.fsync(fd);os.close(fd)
def write_new(p,b,mode):
 fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,mode)
 with os.fdopen(fd,'wb') as f:f.write(b);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
 sync(p.parent)
def identity(p):
 i=p.lstat();return [i.st_dev,i.st_ino]
def rename_new(a,b):
 libc=ctypes.CDLL(None,use_errno=True)
 if libc.renameat2(-100,os.fsencode(a),-100,os.fsencode(b),1):raise OSError(ctypes.get_errno(),'exclusive-publication-refused')
 sync(b.parent)

class Transaction:
 def __init__(self,root=Path('/')):
  self.tools=root/'srv/frameos/tools';self.state=root/'var/lib/steve-heif-modern-v1'
  self.target=self.tools/'heif-convert';self.bundle=self.tools/'heif-modern-v1'
  self.stage=self.tools/'.steve-heif-modern-v1';self.temp=self.tools/'.steve-heif-modern-wrapper-v1'
  self.journal=self.state/'journal.json';self.original=self.state/'original-heif-convert'
 def save(self,v):
  fd,n=tempfile.mkstemp(prefix='.journal-',dir=self.state)
  with os.fdopen(fd,'wb') as f:f.write((json.dumps(v,sort_keys=True)+'\n').encode());f.flush();os.fchmod(f.fileno(),0o600);os.fsync(f.fileno())
  os.replace(n,self.journal);sync(self.state)
 def recover(self):
  if not self.journal.exists():return
  trusted(self.state);v=json.loads(read(self.journal))
  if v['phase'] in ('complete','rolled-back'):return
  if v['phase'] not in ('preparing','publishing','switching','testing'):raise ValueError('unexpected-journal')
  # Restore the old entry before considering cleanup of any new dependencies.
  if identity(self.target)==v['oldIdentity'] and sha(read(self.target,links=(1,2)))==OLD_SHA:pass
  elif identity(self.target)==v.get('wrapperIdentity') and sha(read(self.target))==sha(WRAPPER):
   if identity(self.original)!=v['oldIdentity'] or sha(read(self.original))!=OLD_SHA:raise ValueError('original-backup-changed')
   os.replace(self.original,self.target);sync(self.tools)
  else:raise ValueError('changed-converter-retained')
  if self.temp.exists() or self.temp.is_symlink():
   if identity(self.temp)!=v.get('wrapperIdentity') or read(self.temp)!=WRAPPER:raise ValueError('changed-temporary-retained')
   self.temp.unlink()
  for parent in (self.stage,self.bundle):
   if not parent.exists() and not parent.is_symlink():continue
   trusted(parent)
   if identity(parent)!=v.get('bundleIdentity'):raise ValueError('changed-bundle-retained')
   # Validate the complete inventory before deleting anything.
   paths=list(parent.rglob('*'))
   for q in paths:
    n=q.relative_to(parent).as_posix()
    if q.is_dir() and not q.is_symlink():
     trusted(q)
     if n not in ('bin','lib','plugins','licenses'):raise ValueError('unexpected-bundle-directory')
    elif n not in FILES or sha(read(q))!=FILES[n]:raise ValueError('changed-bundle-file-retained')
   for q in sorted(paths,key=lambda x:len(x.parts),reverse=True):q.rmdir() if q.is_dir() else q.unlink()
   parent.rmdir();sync(self.tools)
  v['phase']='rolled-back';self.save(v)
 def install(self,files,check):
  trusted(self.tools);trusted(self.state.parent)
  if sha(read(self.target))!=OLD_SHA:raise ValueError('accepted-W145-original-required')
  for q in (self.state,self.bundle,self.stage,self.temp):
   if q.exists() or q.is_symlink():raise ValueError('existing-operation-or-target-refused')
  self.state.mkdir(mode=0o700);self.state.chmod(0o700)
  v={'phase':'preparing','oldIdentity':identity(self.target)};self.save(v)
  try:
   os.link(self.target,self.original,follow_symlinks=False);sync(self.state)
   self.stage.mkdir(mode=0o755);self.stage.chmod(0o755);v['bundleIdentity']=identity(self.stage);self.save(v)
   for n,b in files.items():
    q=self.stage/n
    if q.parent!=self.stage and not q.parent.exists():q.parent.mkdir(mode=0o755);q.parent.chmod(0o755)
    write_new(q,b,0o755 if n=='bin/heif-dec' else 0o644)
   v['phase']='publishing';self.save(v);rename_new(self.stage,self.bundle)
   write_new(self.temp,WRAPPER,0o755);v['wrapperIdentity']=identity(self.temp);v['phase']='switching';self.save(v)
   os.replace(self.temp,self.target);sync(self.tools)
   v['phase']='testing';self.save(v);check()
   v['phase']='complete';self.save(v)
  except BaseException:self.recover();raise

def smoke(fixture):
 with tempfile.TemporaryDirectory(prefix='steve-modern-heif-',dir='/run') as n:
  p=Path(n);p.chmod(0o711);w=p/'work';w.mkdir(mode=0o700);os.chown(w,1000,1000)
  f=w/'generated.heic';f.write_bytes(fixture);f.chmod(0o600);os.chown(f,1000,1000)
  subprocess.run(['/srv/frameos/steve5150/venv/bin/python','-I','-B','-c',SMOKE,str(w)],
   user=1000,group=1000,extra_groups=[],cwd=w,env={'PATH':'/usr/bin:/bin','LC_ALL':'C'},check=True,timeout=150)

def main():
 if len(sys.argv)!=2 or sys.argv[1] not in ('install','recover'):raise ValueError('action-required')
 if os.geteuid()!=0 or platform.machine()!='aarch64':raise ValueError('owner-terminal-appliance-root-required')
 os.umask(0o077);trusted(RUN)
 with os.fdopen(os.open(RUN/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'w') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);tx=Transaction()
  if sys.argv[1]=='recover':tx.recover();return
  b=read(RUN/'bundle.zip');fixture=read(RUN/'fixture.heic')
  if sha(b)!=ZIP_SHA or sha(fixture)!=FIXTURE_SHA:raise ValueError('pinned-public-payload-required')
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   if len(z.namelist())!=len(FILES) or set(z.namelist())!=set(FILES):raise ValueError('exact-public-inventory-required')
   files={n:z.read(n) for n in FILES}
  if any(sha(files[n])!=FILES[n] for n in FILES):raise ValueError('public-file-pin-mismatch')
  for n in ('bin/heif-dec','lib/libheif.so.1','plugins/libheif-libde265.so'):
   b=files[n]
   if b[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(b[18:20],'little')!=183:raise ValueError('ARM64-payload-required')
  if sha(read(Path('/srv/frameos/steve5150/app/steve5150/image_optimize.py')))!=APP_SHA:raise ValueError('accepted-uploader-source-required')
  for u in ('frameos.service','steve5150-app.service'):subprocess.run(['systemctl','is-active','--quiet',u],check=True,timeout=10)
  tx.install(files,lambda:smoke(fixture))
  print('PASS: newer private HEIF decoder installed; original converter retained; generated uploads passed')
  print('No photos, settings, passkeys, OS packages, services, network, kernel or drivers changed')
if __name__=='__main__':
 signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('installer-deadline')))
 main()

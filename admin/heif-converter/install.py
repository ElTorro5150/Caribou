"""Add only the missing signed Debian converter. Owner-terminal root only."""
import argparse,fcntl,hashlib,json,os,platform,signal,stat,subprocess,sys,tempfile
from pathlib import Path
BINARY_SHA='4bbb50eb29fb952507df38b34fe27f8ac82edb8e5be4cf759d704fd06536e68d'
COPYRIGHT_SHA='578d9edcdb9297025b359d30084b8862b8085640c6b33a681f70526da1165060'
FIXTURE_SHA='a01e6994f1f7f4338c0b8f8a5b9d303207e1d2873190313b03e8690a360c77be'
APP_SHA='daf1e12469cd139bfc0bbb325aa7e15e3f714c698471e616250d5a4ceb1a6251'
RUN=Path('/run/steve-heif-converter-fix')
ORIGIN={'package':'libheif-examples','version':'1.15.1-1+deb12u1','architecture':'arm64',
 'packageSha256':'32c76d827664fe5c90b8a3af74e6b333f03d4a3dda1ade43fd0c12e97370a02f',
 'binarySha256':BINARY_SHA,'source':'https://sources.debian.org/src/libheif/1.15.1-1%2Bdeb12u1/'}
ORIGIN_BYTES=(json.dumps(ORIGIN,sort_keys=True)+'\n').encode()
SMOKE=r'''
import io,os,sys
from pathlib import Path
from PIL import Image
from werkzeug.datastructures import FileStorage
sys.path.insert(0,'/srv/frameos/steve5150/app')
from steve5150.uploads import store_upload
assert os.geteuid()==1000
work=Path(sys.argv[1]);assets=work/'assets';staging=work/'staging'
assets.mkdir(mode=0o700);staging.mkdir(mode=0o700)
data=(work/'generated.heic').read_bytes()
stored=store_upload(FileStorage(stream=io.BytesIO(data),filename='generated.heif'),assets_dir=assets,
 staging_dir=staging,max_file_bytes=5*1024**2,min_free_bytes=0)
with Image.open(stored.path) as im:assert im.format=='JPEG' and im.size==(1024,600)
assert not list(staging.iterdir())
print('PASS: actual uid1000 generated HEIF upload normalized to display JPEG')
'''

def sha(b):return hashlib.sha256(b).hexdigest()
def trusted(p,owner=0):
    for q in (p,*p.parents):
        i=q.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=owner or i.st_mode&0o022:raise ValueError('trusted-parent-required')
def read(p,limit=2*1024**2,links=1):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        i=os.fstat(f.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=links or i.st_mode&0o022 or i.st_size>limit:raise ValueError('trusted-regular-file-required')
        b=f.read(limit+1)
        if len(b)!=i.st_size:raise ValueError('input-size-changed')
        return b
def atomic(p,b):
    trusted(p.parent)
    if p.exists() or p.is_symlink():read(p)
    fd,tmp=tempfile.mkstemp(prefix='.heif-state-',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(b);f.flush();os.fchmod(f.fileno(),0o600);os.fsync(f.fileno())
        os.replace(tmp,p)
        fd=os.open(p.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class Transaction:
    def __init__(self,root=Path('/'),run=RUN):
        self.root,self.run=root,run;self.dest=root/'srv/frameos/tools';self.journal=run/'journal.json'
    def save(self,value):atomic(self.journal,(json.dumps(value,sort_keys=True)+'\n').encode())
    def recover(self):
        if not self.journal.exists() and not self.journal.is_symlink():return
        value=json.loads(read(self.journal,16384))
        if value.get('phase') in ('complete','rolled-back'):return
        if value.get('phase') not in ('publishing','testing'):raise ValueError('unexpected-operation-journal')
        allowed={'heif-convert':BINARY_SHA,'heif-convert.copyright':COPYRIGHT_SHA,'heif-convert.origin.json':sha(ORIGIN_BYTES)}
        for name,item in reversed(list(value['files'].items())):
            if name not in allowed or item['sha256']!=allowed[name]:raise ValueError('unexpected-recovery-file')
            temp=item['temp']
            if '/' in temp or not temp.startswith('.steve-heif-'):raise ValueError('unexpected-recovery-temporary')
            for p in (self.dest/temp,self.dest/name):
                if not p.exists() and not p.is_symlink():continue
                i=p.lstat()
                if (i.st_dev,i.st_ino)!=(item['device'],item['inode']) or i.st_nlink not in (1,2) or sha(read(p,links=i.st_nlink))!=item['sha256']:raise ValueError('changed-added-file-retained')
                p.unlink()
        if value.get('createdDirectory') and self.dest.exists():
            trusted(self.dest)
            i=self.dest.stat()
            if [i.st_dev,i.st_ino]==value['createdDirectory']:
                try:self.dest.rmdir()
                except OSError:pass
        value['phase']='rolled-back';self.save(value)
    def install(self,files,check):
        trusted(self.run);trusted(self.dest.parent)
        if self.journal.exists() or self.journal.is_symlink():raise ValueError('existing-operation-refused')
        if self.dest.exists() or self.dest.is_symlink():trusted(self.dest)
        for name in files:
            if (self.dest/name).exists() or (self.dest/name).is_symlink():raise ValueError('existing-converter-target-refused')
        value={'phase':'publishing','files':{},'createdDirectory':None}
        if not self.dest.exists():
            self.dest.mkdir(mode=0o755);self.dest.chmod(0o755);i=self.dest.stat();value['createdDirectory']=[i.st_dev,i.st_ino]
        self.save(value)
        try:
            for name,(data,mode) in files.items():
                fd,tmp=tempfile.mkstemp(prefix='.steve-heif-',dir=self.dest)
                with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno());i=os.fstat(f.fileno())
                value['files'][name]={'device':i.st_dev,'inode':i.st_ino,'sha256':sha(data),'temp':Path(tmp).name}
                self.save(value)
                os.link(tmp,self.dest/name,follow_symlinks=False);os.unlink(tmp)
                fd=os.open(self.dest,os.O_RDONLY);os.fsync(fd);os.close(fd)
                if read(self.dest/name)!=data:raise ValueError('converter-readback-failed')
            value['phase']='testing';self.save(value);check()
            value['phase']='complete';self.save(value)
        except BaseException:
            self.recover();raise

def smoke(fixture):
    # Public generated pixels only, separate from actual assets, DB and settings.
    with tempfile.TemporaryDirectory(prefix='steve-heif-smoke-',dir='/run') as name:
        parent=Path(name);parent.chmod(0o711);work=parent/'work';work.mkdir(mode=0o700);os.chown(work,1000,1000)
        p=work/'generated.heic';p.write_bytes(fixture);os.chown(p,1000,1000);p.chmod(0o600)
        subprocess.run(['/srv/frameos/steve5150/venv/bin/python','-I','-B','-c',SMOKE,str(work)],
            user=1000,group=1000,extra_groups=[],cwd=work,check=True,timeout=150,
            env={'PATH':'/usr/bin:/bin','LC_ALL':'C','PYTHONDONTWRITEBYTECODE':'1'})

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('install','recover'));args=parser.parse_args()
    if os.geteuid()!=0 or platform.machine()!='aarch64':raise ValueError('owner-authenticated-appliance-root-required')
    os.umask(0o077);trusted(RUN)
    fd=os.open(RUN/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);transaction=Transaction()
        if args.action=='recover':transaction.recover();return
        binary=read(RUN/'converter.bin');copyright=read(RUN/'converter.copyright');fixture=read(RUN/'fixture.heic',65536)
        if len(binary)!=68200 or sha(binary)!=BINARY_SHA or sha(copyright)!=COPYRIGHT_SHA or sha(fixture)!=FIXTURE_SHA:raise ValueError('public-input-pin-mismatch')
        if binary[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(binary[18:20],'little')!=183:raise ValueError('arm64-converter-required')
        if sha(read(Path('/srv/frameos/steve5150/app/steve5150/image_optimize.py')))!=APP_SHA:raise ValueError('accepted-uploader-source-required')
        version=subprocess.check_output(['dpkg-query','-W','-f=${db:Status-Status} ${Version}','libheif1'],text=True).strip()
        if version!='installed 1.15.1-1+deb12u1':raise ValueError('matching-installed-heif-library-required')
        for unit in ('frameos.service','steve5150-app.service'):
            subprocess.run(['systemctl','is-active','--quiet',unit],check=True,timeout=10)
        transaction.install({'heif-convert':(binary,0o755),'heif-convert.copyright':(copyright,0o644),
            'heif-convert.origin.json':(ORIGIN_BYTES,0o644)},lambda:smoke(fixture))
        print('PASS: HEIF converter restored and generated upload passed; slideshow and SSMP remain running')
        print('No photos, settings, passkeys, packages, services, kernel, firmware or drivers changed')
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-installer-stopped')))
    main()

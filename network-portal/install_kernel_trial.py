"""Fixed optional kernel trial. Delivery pins public bytes; no automatic reboot.

Run only by owner-authenticated root after recovery review and hardware preflight.
Private recovery images/hashes are never printed or exported.
"""
import argparse,fcntl,hashlib,io,json,os,platform,signal,stat,struct,subprocess,sys,tarfile,tempfile
from pathlib import Path

RELEASE='4.9.191-steve-portal-candidate'
CAPACITY=31457280
BOOT_SHA='29b7921cf82c8f1f03b71e65ee30af7e0be8996e645672c4de267c606902681f'
BUNDLE_SHA='' # Delivery pins the corrected, single-family module archive.
PUBLIC_ORIGINAL_SHA='52312d5a7d0e84abb492afde74107d709dc76f14b587c1eb991b1fb3c832068b'
PUBLIC_ORIGINAL_BYTES=10969088
MODULES={} # Exact public module inventory is injected into reviewed delivery.
RETAINED_MODULES={} # Exact failed-trial inventory; no arbitrary existing tree accepted.
INPUT=Path('/run/steve-portal-kernel-install-v2')
STATE=Path('/var/lib/steve-portal-kernel-trial-v2')
PRIOR_STATE=Path('/var/lib/steve-portal-kernel-trial-v1')
STATUS=Path('/run/steve-portal-kernel-trial-status.json')
CAPTURE=Path('/var/lib/steve-portal-boot-review-20261029-v1')
EXTERNAL=Path('/mnt/frameos/.steve-portal-boot-recovery-20261029-v1')
MODBASE=Path('/usr/lib/modules')
ROLLBACK=Path('/usr/local/libexec/steve-portal-kernel-rollback-v2.py')
PROVISIONED=Path('/run/steve-provisioned')

def sha(data):return hashlib.sha256(data).hexdigest()
def trusted_parent(path):
    for p in (path,*path.parents):
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('trusted-root-parent-required')
def read_file(path,limit,*,private=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        i=os.fstat(f.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or i.st_mode&0o022 or i.st_size>limit:raise ValueError('trusted-bounded-file-required')
        if private and stat.S_IMODE(i.st_mode)!=0o600:raise ValueError('private-recovery-file-required')
        data=f.read(limit+1)
        if len(data)!=i.st_size:raise ValueError('input-changed')
    return data
def atomic(path,data,mode=0o600):
    fd,temp=tempfile.mkstemp(prefix='.kernel-trial-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
        os.replace(temp,path);d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:Path(temp).unlink(missing_ok=True)
def report(state,**values):atomic(STATUS,(json.dumps({'state':state,**values})+'\n').encode(),0o644)
def run(*args,timeout=60):
    r=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
    if r.returncode:raise ValueError('fixed-kernel-trial-check-failed')
    return r.stdout
def absent(path):
    if path.exists() or path.is_symlink():raise ValueError('existing-kernel-trial-refused')
def private_directory(path):
    i=path.lstat()
    if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or stat.S_IMODE(i.st_mode)!=0o700:raise ValueError('private-root-directory-required')

def read_exact(fd,length):
    result=bytearray();offset=0
    while offset<length:
        chunk=os.pread(fd,min(1024**2,length-offset),offset)
        if not chunk:raise ValueError('short-boot-device-read')
        result.extend(chunk);offset+=len(chunk)
    return bytes(result)
def write_exact(fd,data):
    offset=0
    while offset<len(data):
        n=os.pwrite(fd,data[offset:offset+1024**2],offset)
        if n<=0:raise ValueError('short-boot-device-write')
        offset+=n
    os.fsync(fd)
def device():
    fd=os.open('/dev/mmcblk0p4',os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        i=os.fstat(fd)
        if not stat.S_ISBLK(i.st_mode) or i.st_uid!=0 or os.major(i.st_rdev)!=179:raise ValueError('fixed-emmc-boot-device-required')
        if struct.unpack('Q',fcntl.ioctl(fd,0x80081272,b'\0'*8))[0]!=CAPACITY:raise ValueError('boot-capacity-changed')
        return fd
    except BaseException:os.close(fd);raise

class BootTransaction:
    """FD supplied only by fixed device() in production, regular fixtures in tests."""
    def __init__(self,fd,original,journal,writer=write_exact):
        self.fd,self.original,self.journal,self.writer=fd,original,journal,writer
    def record(self,phase,**values):
        atomic(self.journal,json.dumps({'schema':1,'phase':phase,'originalSha256':sha(self.original),**values}).encode())
    def apply(self,prefix):
        if not prefix or len(prefix)>len(self.original):raise ValueError('candidate-exceeds-boot-device')
        if read_exact(self.fd,len(self.original))!=self.original:raise ValueError('boot-changed-before-trial')
        expected=prefix+self.original[len(prefix):]
        self.record('prepared',candidateSha256=sha(expected))
        try:
            self.writer(self.fd,prefix)
            if read_exact(self.fd,len(expected))!=expected:raise ValueError('candidate-boot-readback-failed')
            self.record('committed',candidateSha256=sha(expected))
        except BaseException:
            self.restore();raise
    def restore(self):
        self.record('restoring-original')
        write_exact(self.fd,self.original)
        if read_exact(self.fd,len(self.original))!=self.original:raise ValueError('original-boot-restore-readback-failed')
        self.record('restored-original')

def unpack_modules(data,destination,expected):
    absent(destination)
    prefix='lib/modules/'+RELEASE+'/'
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:') as archive:
        entries=archive.getmembers();names=[e.name for e in entries]
        if len(names)>64 or len(names)!=len(set(names)) or any(not e.isfile() or not e.name.startswith(prefix) or '..' in e.name.split('/') or '\\' in e.name for e in entries):raise ValueError('module-archive-shape-refused')
        files={}
        for name,info in expected.items():
            if not name.startswith('extra/') or '/' in name[6:] or not name.endswith('.ko'):raise ValueError('fixed-module-inventory-required')
            e=archive.getmember(prefix+name)
            if e.size!=info['bytes'] or e.size>32*1024**2:raise ValueError('module-size-refused')
            value=archive.extractfile(e).read()
            if sha(value)!=info['sha256']:raise ValueError('module-input-pin-mismatch')
            files[name]=value
        if {e.name for e in entries if e.name.endswith('.ko')}!={prefix+n for n in expected}:raise ValueError('unexpected-module-refused')
        builtin=archive.getmember(prefix+'modules.builtin')
        if builtin.size>1024**2:raise ValueError('builtin-metadata-limit')
        files['modules.builtin']=archive.extractfile(builtin).read()
    destination.mkdir(mode=0o755);destination.chmod(0o755)
    (destination/'extra').mkdir(mode=0o755);(destination/'extra').chmod(0o755)
    for name,value in files.items():
        p=destination/name
        with p.open('xb') as f:f.write(value);f.flush();os.fchmod(f.fileno(),0o644);os.fsync(f.fileno())
    atomic(destination/'modules.order',('\n'.join(expected)+'\n').encode(),0o644)
    return len(expected)

def recovery_original(*,external=True):
    private_directory(CAPTURE)
    if external:private_directory(EXTERNAL)
    manifest=json.loads(read_file(CAPTURE/'private-manifest.json',65536,private=True))
    if external and read_file(EXTERNAL/'private-manifest.json',65536,private=True)!=read_file(CAPTURE/'private-manifest.json',65536,private=True):raise ValueError('private-recovery-manifests-differ')
    expected_names={'mmcblk0.img','mmcblk0boot0.img','mmcblk0boot1.img','mmcblk0p1.img','mmcblk0p2.img','mmcblk0p3.img','mmcblk0p4.img'}
    if manifest.get('version')!=1 or set(manifest.get('files',{}))!=expected_names:raise ValueError('verified-boot-review-required')
    original=None
    for name,item in manifest['files'].items():
        data=read_file(CAPTURE/name,CAPACITY,private=True)
        if len(data)!=item['bytes'] or sha(data)!=item['sha256'] or (external and read_file(EXTERNAL/name,CAPACITY,private=True)!=data):raise ValueError('private-recovery-copy-verification-failed')
        if name=='mmcblk0p4.img':original=data
    if len(original)!=CAPACITY or sha(original[:PUBLIC_ORIGINAL_BYTES])!=PUBLIC_ORIGINAL_SHA:raise ValueError('current-boot-baseline-not-reviewed')
    if set(original[PUBLIC_ORIGINAL_BYTES:])-{0,255}:raise ValueError('unknown-original-boot-trailer-needs-review')
    return original

def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def sync_module_tree(path):
    for p in path.rglob('*'):
        i=p.lstat()
        if stat.S_ISREG(i.st_mode):
            if i.st_uid!=0 or i.st_nlink!=1 or i.st_mode&0o022:raise ValueError('unsafe-candidate-module-metadata')
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        elif not stat.S_ISDIR(i.st_mode):raise ValueError('unexpected-candidate-module-node')
    for p in [path/'extra',path,path.parent]:sync_directory(p)

def verify_wifi_dependencies(tree,output):
    """A successful depmod/modprobe exit alone can select the wrong chip family."""
    graph={}
    for line in (tree/'modules.dep').read_text().splitlines():
        name,dependencies=line.split(':',1)
        if name in graph:raise ValueError('duplicate-module-dependency')
        graph[name]=set(dependencies.split())
    required={'extra/xr819_mac.ko':set(),
              'extra/xr819_core.ko':{'extra/xr819_mac.ko'},
              'extra/xr819_wlan.ko':{'extra/xr819_core.ko','extra/xr819_mac.ko'}}
    if any(graph.get(name)!=dependencies for name,dependencies in required.items()):
        raise ValueError('wrong-wifi-chip-family-dependencies')
    if any('xr829' in name or any('xr829' in d for d in deps) for name,deps in graph.items()):
        raise ValueError('conflicting-wifi-chip-family')
    lines=[line.split() for line in output.splitlines() if line.strip()]
    names=[Path(line[1]).name if len(line)==2 and line[0]=='insmod' else '' for line in lines]
    if names!=['xr819_mac.ko','xr819_core.ko','xr819_wlan.ko']:
        raise ValueError('wrong-wifi-modprobe-load-order')

def verify_retained_modules():
    tree=MODBASE/RELEASE
    if not tree.exists() and not tree.is_symlink():return False
    trusted_parent(tree);private_directory(PRIOR_STATE)
    record=json.loads(read_file(PRIOR_STATE/'private-journal.json',16384,private=True))
    if record.get('schema')!=1 or record.get('phase')!='restored-original':
        raise ValueError('previous-trial-must-be-rolled-back')
    if len(RETAINED_MODULES)!=13:raise ValueError('exact-previous-module-inventory-required')
    actual=set()
    for path in tree.rglob('*'):
        info=path.lstat()
        if info.st_uid!=0 or info.st_mode&0o022 or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise ValueError('untrusted-previous-module-tree')
        if path.suffix=='.ko':actual.add(path.relative_to(tree).as_posix())
    if actual!=set(RETAINED_MODULES):raise ValueError('previous-module-inventory-differs')
    for name,info in RETAINED_MODULES.items():
        data=read_file(tree/name,32*1024**2)
        if len(data)!=info['bytes'] or sha(data)!=info['sha256']:
            raise ValueError('previous-module-pin-mismatch')
    return True

def install():
    if platform.release()!='4.9.191':raise ValueError('original-running-kernel-required')
    if not PROVISIONED.is_file():raise ValueError('completed-private-provisioning-required')
    for p in (STATE,ROLLBACK,MODBASE/'.steve-portal-module-stage-v2'):absent(p)
    trusted_parent(STATE.parent);trusted_parent(ROLLBACK.parent);trusted_parent(MODBASE)
    if Path('/lib/modules').resolve()!=MODBASE:raise ValueError('canonical-module-layout-required')
    private_directory(INPUT)
    boot=read_file(INPUT/'candidate-boot.img',CAPACITY,private=True)
    bundle=read_file(INPUT/'modules.tar',64*1024**2,private=True)
    if sha(boot)!=BOOT_SHA or sha(bundle)!=BUNDLE_SHA or len(MODULES)!=10 or any('xr829' in name for name in MODULES):raise ValueError('reviewed-candidate-inputs-required')
    run('/usr/bin/python3','-I','-B','/usr/local/libexec/steve-backup-storage-guard.py')
    original=recovery_original()
    retain_previous=verify_retained_modules()
    STATE.mkdir(mode=0o700);private_directory(STATE);sync_directory(STATE.parent)
    fd=-1
    try:
        # Retain a fixed owner-root rollback command across the trial reboot.
        code=read_file(Path(__file__).resolve(),128*1024)
        with ROLLBACK.open('xb') as f:f.write(code);f.flush();os.fchmod(f.fileno(),0o644);os.fsync(f.fileno())
        sync_directory(ROLLBACK.parent)
        staging=MODBASE/'.steve-portal-module-stage-v2'
        unpack_modules(bundle,staging,MODULES)
        if retain_previous:
            # Keep the entire failed trial intact; never unlink its modules.
            os.rename(MODBASE/RELEASE,STATE/'retained-v1-module-tree')
            sync_directory(STATE);sync_directory(MODBASE)
        os.rename(staging,MODBASE/RELEASE)
        for name,info in MODULES.items():
            path=MODBASE/RELEASE/name
            if sha(read_file(path,32*1024**2))!=info['sha256']:raise ValueError('installed-candidate-module-readback')
            if run('/sbin/modinfo','-F','vermagic',str(path)).strip()!=RELEASE+' SMP preempt mod_unload aarch64':raise ValueError('module-version-differs')
        run('/sbin/depmod','-a',RELEASE)
        wifi=run('/sbin/modprobe','-S',RELEASE,'--show-depends','xr819_wlan')
        verify_wifi_dependencies(MODBASE/RELEASE,wifi)
        for name in ('pvrsrvkm','dc_sunxi','exfat','fuse'):run('/sbin/modprobe','-S',RELEASE,'--show-depends',name)
        sync_module_tree(MODBASE/RELEASE)
        fd=device();transaction=BootTransaction(fd,original,STATE/'private-journal.json')
        transaction.apply(boot)
        report('complete-kernel-candidate-installed-reboot-pending',candidateBootReadbackVerified=True,
               candidateModulesVerified=True,originalKernelAndModulesRetained=True,
               privateRecoveryCopiesVerified=True,rebootPerformed=False)
    except BaseException:
        report('kernel-trial-install-needs-review',privateRecoveryRetained=True,rebootPerformed=False)
        raise
    finally:
        if fd>=0:os.close(fd)
    print('PASS: candidate boot and matching modules installed; original recovery retained; normal reboot pending')

def restore(manual=False):
    if not STATE.exists():return
    private_directory(STATE);journal=STATE/'private-journal.json'
    if not journal.exists():return
    record=json.loads(read_file(journal,16384,private=True))
    if record.get('schema')!=1:raise ValueError('private-trial-journal-invalid')
    if not manual and record.get('phase') in ('committed','restored-original'):return
    # Emergency restoration must remain available even if USB mounting fails
    # under the trial kernel. The root-private journal pins the internal copy.
    original=recovery_original(external=False)
    if record.get('originalSha256')!=sha(original):raise ValueError('recovery-baseline-differs')
    fd=device()
    try:BootTransaction(fd,original,journal).restore()
    finally:os.close(fd)
    report('original-boot-restored-normal-reboot-pending' if manual else 'failed-kernel-trial-original-boot-restored',
           originalBootReadbackVerified=True,candidateModulesRetained=True,rebootPerformed=False)

def main():
    if os.geteuid()!=0:raise PermissionError('owner-root-authentication-required')
    os.umask(0o077)
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['install','recover','restore-original']);args=parser.parse_args()
    if args.action=='install':install()
    else:restore(manual=args.action=='restore-original')

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-kernel-trial-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: kernel trial needs review ('+type(error).__name__+')',file=sys.stderr)
        raise SystemExit(1) from None

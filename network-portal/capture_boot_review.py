"""Owner-authenticated read-only device capture; private outputs stay on Steve.

No device is opened for writing. No boot update, module install, reboot, mount,
network/service change or upload is implemented here.
"""
import fcntl,hashlib,json,os,shutil,signal,stat,struct,subprocess,sys
from pathlib import Path

BASE=Path('/var/lib/steve-portal-boot-review-20261029-v1')
MIRROR=Path('/mnt/frameos/.steve-portal-boot-recovery-20261029-v1')
STATUS=Path('/run/steve-portal-boot-review-20261029-v1.json')
PUBLIC_BOOT_BYTES=10969088
PUBLIC_BOOT_SHA='52312d5a7d0e84abb492afde74107d709dc76f14b587c1eb991b1fb3c832068b'
DEVICES=(('mmcblk0',7820083200,1048576),('mmcblk0boot0',4194304,4194304),
 ('mmcblk0boot1',4194304,4194304),('mmcblk0p1',4194304,4194304),
 ('mmcblk0p2',524288,524288),('mmcblk0p3',524288,524288),('mmcblk0p4',31457280,31457280))

def sha(data):return hashlib.sha256(data).hexdigest()
def safe_directory(path,*,external=False):
    for p in (path,*path.parents):
        i=p.lstat()
        allowed_owner=i.st_uid==0 or (external and p==Path('/mnt/frameos') and i.st_uid==1000)
        if not stat.S_ISDIR(i.st_mode) or not allowed_owner or i.st_mode&0o022:raise ValueError('trusted-directory-required')
def exclusive(path,data,mode=0o600):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
    d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(d)
    finally:os.close(d)
def report(state,**values):
    exclusive(STATUS,(json.dumps({'state':state,**values})+'\n').encode(),0o644)

def copy_checked(source,destination,capacity,length,*,block=True):
    """Double-read a fixed source, compare its exclusive copy; never expose hashes."""
    fd=os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb',buffering=0) as src:
        i=os.fstat(src.fileno())
        if block:
            if not stat.S_ISBLK(i.st_mode) or i.st_uid!=0 or os.major(i.st_rdev)!=179:raise ValueError('fixed-emmc-block-device-required')
            actual=struct.unpack('Q',fcntl.ioctl(src.fileno(),0x80081272,b'\0'*8))[0]
        else:
            if not stat.S_ISREG(i.st_mode) or i.st_nlink!=1:raise ValueError('synthetic-regular-file-required')
            actual=i.st_size
        if actual!=capacity or not 0<length<=capacity:raise ValueError('fixed-device-capacity-mismatch')
        out=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(out,'wb') as dst:
            h=hashlib.sha256();remaining=length
            while remaining:
                data=src.read(min(1024**2,remaining))
                if not data:raise ValueError('truncated-device-read')
                dst.write(data);h.update(data);remaining-=len(data)
            dst.flush();os.fchmod(dst.fileno(),0o600);os.fsync(dst.fileno())
        expected=h.hexdigest();src.seek(0);h=hashlib.sha256();remaining=length
        while remaining:
            data=src.read(min(1024**2,remaining))
            if not data:raise ValueError('truncated-device-recheck')
            h.update(data);remaining-=len(data)
        if h.hexdigest()!=expected:raise ValueError('device-changed-during-readonly-capture')
    with destination.open('rb') as saved:
        if hashlib.file_digest(saved,'sha256').hexdigest()!=expected:raise ValueError('private-capture-readback-mismatch')
    return {'bytes':length,'sha256':expected}

def main():
    if os.geteuid()!=0:raise PermissionError('owner-root-authentication-required')
    os.umask(0o077)
    for p in (BASE,MIRROR,STATUS):
        if p.exists() or p.is_symlink():raise ValueError('existing-review-output-refused')
    safe_directory(BASE.parent);safe_directory(MIRROR.parent,external=True)
    if shutil.disk_usage(BASE.parent).free<1024**3 or shutil.disk_usage(MIRROR.parent).free<256*1024**2:raise ValueError('private-recovery-space-reserve-required')
    guard=Path('/usr/local/libexec/steve-backup-storage-guard.py')
    i=guard.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or i.st_mode&0o022:raise ValueError('trusted-storage-guard-required')
    subprocess.run(['/usr/bin/python3','-I','-B',str(guard)],check=True,capture_output=True,timeout=15)
    if BASE.parent.stat().st_dev==MIRROR.parent.stat().st_dev:raise ValueError('external-recovery-copy-required')
    BASE.mkdir(mode=0o700)
    try:
        records={}
        for name,capacity,length in DEVICES:
            records[name+'.img']=copy_checked(Path('/dev')/name,BASE/(name+'.img'),capacity,length)
        with (BASE/'mmcblk0p4.img').open('rb') as f:matches=sha(f.read(PUBLIC_BOOT_BYTES))==PUBLIC_BOOT_SHA
        if not matches:raise ValueError('current-boot-does-not-match-reviewed-public-input')
        exclusive(BASE/'private-manifest.json',json.dumps({'version':1,'files':records}).encode())
        MIRROR.mkdir(mode=0o700)
        for name in [*records,'private-manifest.json']:
            safe_directory(MIRROR,external=True)
            p=BASE/name;exclusive(MIRROR/name,p.read_bytes())
            if sha((MIRROR/name).read_bytes())!=sha(p.read_bytes()):raise ValueError('external-private-copy-readback-mismatch')
        safe_directory(MIRROR,external=True)
        # Hashes and device identity stay solely in the two root-private copies.
        report('complete-readonly-current-boot-review-private-copies-verified',
            fixedDeviceCopiesVerified=True,privateExternalCopyVerified=True,
            currentBootMatchesPublicInput=True,deviceWrites=False,bootUpdatePerformed=False)
    except BaseException:
        report('readonly-boot-review-needs-attention',privatePartialOutputsRetained=True,deviceWrites=False,bootUpdatePerformed=False)
        raise
    print('PASS: current boot reviewed and private recovery copies verified; no boot update or reboot')

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-readonly-capture-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: private boot review needs attention ('+type(error).__name__+')',file=sys.stderr)
        raise SystemExit(1) from None

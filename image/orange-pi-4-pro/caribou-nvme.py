"""Caribou eMMC profile. An already provisioned NVMe is required, never formatted here."""
from pathlib import Path
from contextlib import contextmanager
import hashlib, json, os, re, shutil, stat, subprocess, tempfile

BASE = Path("/mnt/caribou")
MANAGED = "Caribou"
MANIFEST = "caribou-volume.json"
PATHS = {
    "frameos": "opt/steveos",
    "csmp": "srv/frameos",
    "photos": "var/lib/steveos-frameos-smoke/assets",
    "staging": "var/lib/steveos-ssmp/staging",
    "backups": "var/lib/steveos-ssmp/backups",
    "restore": "var/lib/caribou-restore",
}
USERS = ("steveos-init-frameos-profile", "steveos-frameos-smoke", "steve5150-app",
         "steve5150-tailnet", "steve-backup", "caribou-restore-backup",
         "steve-display-schedule", "steveos-menu-power@", "steveos-weather-refresh",
         "caribou-calendar-sync", "caribou-startup-splash", "steveos-owner-setup",
         "factory-reset-request@")
def check(yes,msg):
    if not yes:
        raise ValueError(msg)

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def output(*args):
    return subprocess.check_output(args,text=True).strip()

def trusted(d):
    st=d.lstat()
    check(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode & 0o022 and d==d.resolve(),'unsafe directory '+str(d))

def publish(p,data,mode=0o644):
    trusted(p.parent)
    check(not p.is_symlink() and (not p.exists() or p.is_file()),'target '+str(p))
    if isinstance(data,str):data=data.encode()
    fd,tmp=tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            os.fchmod(f.fileno(),mode)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        Path(tmp).unlink(missing_ok=True)

def profile(here):
    trusted(here)
    p=here/'nvme.json'
    check(not p.is_symlink() and p.stat().st_uid==0 and not p.stat().st_mode&0o022,'untrusted profile')
    c=json.loads(p.read_bytes())
    for k in ('uuid','partuuid'):
        check(re.fullmatch('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}',c[k]),'id')
    check(c['root'].endswith('-02') and Path('/sys/class/block/mmcblk0/device/cid').read_text().strip()==c['emmc'],'wrong host')
    return c

def device(c):
    dev=(Path('/dev/disk/by-uuid')/c['uuid']).resolve(strict=True)
    check(dev.is_block_device() and re.fullmatch(r'nvme[0-9]+n[0-9]+p[0-9]+',dev.name),'NVMe required')
    parent=Path('/sys/class/block',dev.name).resolve().parent.name
    check(sha(Path('/sys/block',parent,'wwid'))==c['wwid'],'wrong SSD')
    values=dict(s.split('=',1) for s in output('blkid','-p','-o','export',str(dev)).splitlines() if '=' in s)
    check(values['TYPE']=='ext4' and values['UUID']==c['uuid'] and values['PART_ENTRY_UUID']==c['partuuid'] and values['LABEL']=='CARIBOU_DATA','wrong volume')
    return dev

def volume(c,path):
    dev=device(c)
    trusted(path)
    check(path.is_mount() and path.stat().st_dev==dev.stat().st_rdev,'wrong live mount')
    marker=path/MANIFEST
    check(not marker.is_symlink() and marker.stat().st_uid==0 and not marker.stat().st_mode & 0o022 and json.loads(marker.read_bytes())==c,'missing or changed NVMe pairing')
    top=path/MANAGED
    trusted(top)
    check(top.stat().st_dev==path.stat().st_dev,'bad mount')
    return top

def unit(path):
    return path.strip('/').replace('-',r'\x2d').replace('/','-')+'.mount'

BACKUP_BASE = Path('/mnt/cariboubackup')
BACKUP_META = 'emmc-backup.json'


def backup_profile(here):
    meta=here/BACKUP_META
    check(not meta.is_symlink(),'backup profile link')
    if not meta.exists():
        check(not Path('/sys/class/block/mmcblk0p4').exists(),'missing backup profile')
        return None
    info=meta.stat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid==0 and not info.st_mode&0o022,'backup profile')
    uuid=json.loads(meta.read_bytes())['uuid']
    check(re.fullmatch('[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}',uuid),'backup id')
    dev=Path('/dev/mmcblk0p4')
    check(dev.is_block_device() and not dev.is_symlink() and dev.stat().st_rdev==os.makedev(179,4),'wrong backup device')
    values=dict(s.split('=',1) for s in output('blkid','-p','-o','export',str(dev)).splitlines() if '=' in s)
    check(values['TYPE']=='ext4' and values['UUID']==uuid and values['LABEL']=='CARIBOU_BACKUP'
          and values['PART_ENTRY_UUID']==profile(here)['root'][:-1]+'4','wrong backup filesystem')
    return uuid


def reset_backups(here, seed=None):
    """Only the recovery OS handling a confirmed owner reset calls this function."""
    if not backup_profile(here):
        return
    check('steveos.factory_reset=1' in Path('/proc/cmdline').read_text().split() and
          Path('/').stat().st_dev==os.makedev(179,3),'not eMMC recovery')
    dev='/dev/mmcblk0p4'
    fd=os.open(dev,os.O_RDONLY|os.O_NOFOLLOW|os.O_EXCL)
    os.close(fd)
    with tempfile.TemporaryDirectory(dir='/run',prefix='caribou-privacy-') as tmp:
        top=Path(tmp)
        subprocess.run(['mount','-t','ext4','-o','nodev,nosuid,noexec',dev,tmp],check=True)
        try:
            trusted(top)
            check(top.is_mount() and top.stat().st_dev==os.makedev(179,4),'backup mount failed')
            folder=top/'backups'
            if seed is None:
                check(folder.is_dir() and folder.resolve()==folder and folder.stat().st_dev==top.stat().st_dev,'missing backup folder')
            else:
                check(not any(seed.iterdir()),'unexpected seed backup')
                clear_managed(top,folder)
                copy(seed,folder)
                os.sync()
        finally:
            subprocess.run(['umount',tmp],check=True)


def config(root,c,backup_uuid=None):
    rows=['# Caribou internal NVMe. Keep the host accessible over SSH if storage is absent.',
          'UUID='+c['uuid']+' '+str(BASE)+' ext4 rw,nodev,nosuid,noatime,nofail,x-systemd.device-timeout=15s 0 2']
    required=[unit(str(BASE))]
    for k,rel in PATHS.items():
        path=root/rel
        if rel=='var/lib/caribou-restore':path.mkdir(exist_ok=True,mode=0o700)
        check(path.is_dir() and path.resolve()==path,'mount target '+rel)
        if k=='backups' and backup_uuid:
            parent=root/str(BACKUP_BASE).lstrip('/')
            parent.mkdir(mode=0o700,exist_ok=True)
            trusted(parent)
            rows.append(f'UUID={backup_uuid} {BACKUP_BASE} ext4 rw,nodev,nosuid,noexec,noatime,nofail,x-systemd.device-timeout=6s 0 2')
            rows.append(f'{BACKUP_BASE}/backups /{rel} none bind,nofail,nodev,nosuid,noexec,x-systemd.requires={BACKUP_BASE} 0 0')
            continue
        opts='bind,nofail,x-systemd.requires='+str(BASE)
        if k not in ('frameos','csmp'):opts+=',nodev,nosuid,noexec'
        rows.append(f'{BASE}/{MANAGED}/{k} /{rel} none {opts} 0 0')
        required.append(unit(rel))
    d=root/str(BASE).lstrip('/')
    d.mkdir(mode=0o700,exist_ok=True)
    trusted(d)
    f=root/'etc/fstab'
    data=f.read_text()
    check('PARTUUID='+c['root']+' / ext4' in data and str(BASE) not in data,'unexpected eMMC fstab')
    result={f:data.rstrip()+'\n\n'+'\n'.join(rows)+'\n'}
    mounts=" ".join(required)
    for name in USERS:
        parent=root/'etc/systemd/system'/(name+'.service.d')
        parent.mkdir(mode=0o755,exist_ok=True)
        trusted(parent)
        conf='[Unit]\nBindsTo='+mounts+'\nAfter='+mounts+'\n'
        if backup_uuid and name in ('steve-backup','caribou-restore-backup','steve5150-app','steve5150-tailnet'):
            # Only the backup writer needs a hard dependency. Boot, display and
            # rollback from the restore journal must work if the volume is absent.
            target=unit(PATHS['backups'])
            dep='BindsTo' if name=='steve-backup' else 'Wants'
            conf+=f'{dep}={target}\nAfter={target}\n\n[Service]\nEnvironment=CARIBOU_EMMC_BACKUP_DEVICE_ID=179:4\n'
        if name=='caribou-restore-backup':
            conf+='\n[Service]\nPrivateTmp=no\nBindPaths=/var/lib/caribou-restore/scratch:/tmp\nReadWritePaths=/tmp\n'
        result[parent/'80-caribou-nvme.conf']=conf
    return result

def copy(source,target):
    check(not target.exists() and not target.is_symlink() and source.is_dir() and source.resolve()==source,'unsafe copy')
    subprocess.run(['cp','-axT','--reflink=never',str(source),str(target)],check=True)
    check(inventory(source)==inventory(target),'copy mismatch '+str(source))

def inventory(p):
    def item(f):
        s=f.lstat()
        if stat.S_ISLNK(s.st_mode):value=os.readlink(f)
        elif stat.S_ISDIR(s.st_mode):value=None
        elif stat.S_ISREG(s.st_mode):value=sha(f)
        else:raise ValueError('special file')
        return (s.st_mode,s.st_uid,s.st_gid,value)
    return {str(f.relative_to(p)):item(f) for f in [p,*p.rglob('*')]}

def private_photos(top, owner):
    """Older images may have a 0755 assets directory. Restore requires 0700."""
    path=top/'photos'
    trusted(top)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:
        meta=os.fstat(fd)
        check(meta.st_uid==owner and meta.st_dev==top.stat().st_dev,'unexpected photo directory')
        if stat.S_IMODE(meta.st_mode)!=0o700:
            os.fchmod(fd,0o700)
            os.fsync(fd)
        check(stat.S_IMODE(os.fstat(fd).st_mode)==0o700,'photo privacy')
    finally:
        os.close(fd)


def fresh_scratch(top):
    p=top/'restore'/'scratch'
    p.mkdir(mode=0o700,exist_ok=True)
    trusted(p)

@contextmanager
def recovery_mount(here):
    c=profile(here)
    dev=device(c)
    check('root=PARTUUID='+c['root'][:-1]+'3' in Path('/proc/cmdline').read_text().split() and
          'steveos.factory_reset=1' in Path('/proc/cmdline').read_text().split(),'not eMMC reset mode')
    fd=os.open(dev,os.O_RDONLY|os.O_NOFOLLOW|os.O_EXCL)
    os.close(fd)
    with tempfile.TemporaryDirectory(dir='/run',prefix='caribou-recovery-') as temp:
        mount=Path(temp)
        subprocess.run(['mount','-t','ext4','-o','nodev,nosuid,noexec',str(dev),temp],check=True)
        try:
            yield volume(c,mount),c
        finally:
            subprocess.run(['umount',temp],check=True)

def confirm(here):
    with recovery_mount(here) as (top,c):
        reset_backups(here)
        p=top/'photos'
        check(p.is_dir() and p.resolve()==p and p.stat().st_dev==top.stat().st_dev,'photo folder missing')

def clear_managed(top,p):
    # Called only by the recovery OS after the ordinary confirmed reset.
    check(p.relative_to(top).as_posix() in (*PATHS.keys(),'photos/.cache','photos/.frameos'),'unexpected destination')
    check(not p.is_symlink() and p.resolve()==p,'unsafe reset target')
    if p.exists():
        check(p.is_dir() and p.stat().st_dev==top.stat().st_dev and shutil.rmtree.avoids_symlink_attacks,'unsafe subtree')
        shutil.rmtree(p)

def refresh(root,top,mode):
    check(mode in ('keep','delete'),'photo mode')
    for k,rel in PATHS.items():
        if k=='photos' and mode=='keep':
            check((top/k).is_dir() and (top/k).resolve()==top/k,'missing photos')
            for cache in ('.cache','.frameos'):
                clear_managed(top,top/k/cache)
            continue
        clear_managed(top,top/k)
        copy(root/rel,top/k)
    private_photos(top,(root/PATHS["photos"]).stat().st_uid)
    fresh_scratch(top)

TERMINAL_FILES = {
    'etc/systemd/system/caribou-terminal.service', 'usr/local/libexec/caribou-terminal.py',
    *('etc/systemd/system/'+service+'.service.d/60-caribou-terminal.conf'
      for service in ('steveos-frameos-smoke','steve-display-schedule','steveos-portal')),
}


COWBELL_FILES = {
    'etc/systemd/system/caribou-cowbell@.service', 'usr/local/libexec/caribou-cowbell.py',
}


def install_payload(root,here):
    changes=json.loads((here/'payload.json').read_bytes())
    additions={rel for rel,spec in changes.items() if spec['old'] is None}
    check(additions in (set(), TERMINAL_FILES, COWBELL_FILES, TERMINAL_FILES | COWBELL_FILES),
          'unrecognized or incomplete application files')
    prepared=[]
    for rel,spec in changes.items():
        dest=root/rel
        src=here/'payload'/spec['file']
        check(dest.is_relative_to(root) and dest.resolve()==dest and
              src.parent==here/'payload' and src.resolve()==src and sha(src)==spec['new'],'reset payload mismatch')
        if rel in additions:
            check(not dest.exists(),'unexpected application file')
            if not dest.parent.exists():
                trusted(dest.parent.parent)
                dest.parent.mkdir(mode=0o755)
                dest.parent.chmod(0o755)
            mode=0o644
        else:
            check(sha(dest)==spec['old'],'unexpected seed file')
            mode=stat.S_IMODE(dest.stat().st_mode)
        trusted(dest.parent)
        prepared.append((dest,src,mode))
    for dest,src,mode in prepared:
        publish(dest,src.read_bytes(),mode)


def after_reset(root,here,mode):
    with recovery_mount(here) as (top,c):
        check(root.is_mount() and root.stat().st_dev==Path('/dev/disk/by-partuuid',c['root']).stat().st_rdev,'wrong fresh root')
        check(not (root/'var/lib/steveos/owner-ready').exists(),'not fresh')
        backup_uuid=backup_profile(here)
        files=config(root,c,backup_uuid)
        for path,data in files.items():publish(path,data)
        install_payload(root,here)
        refresh(root,top,mode)
        if backup_uuid:
            seed=root/PATHS['backups']
            # Both explicit owner resets remove private snapshots. Keep Photos
            # preserves the live pictures on the SSD, never old credentials.
            reset_backups(here,seed)
            os.chown(seed,0,0)
            seed.chmod(0o700)
        os.sync()

"""Fresh-image v2 nightly commissioning; existing v1 archives never enter retention."""
import base64,hashlib,json,os,re,signal,stat,subprocess
from pathlib import Path
PAYLOAD=__PUBLIC_PAYLOAD__
EXISTING=__EXISTING_PINS__
VOLUME=Path('/mnt/frameos')
ANCHOR=VOLUME/'.steve-current-backups-v2'
DEST=Path('/srv/frameos/steve5150/backups')
UNITS=Path('/etc/systemd/system')
CODE=Path('/usr/local/libexec')
STATUS=Path('/run/steve-nightly-backup-setup-v2-status.json')
RECEIPT=Path('/var/lib/steve-first-private-backup-v2/readonly-recheck-receipt.json')
PROVISIONED=Path('/run/steve-provisioned')
REVIEW=Path('/run/steve-backup-storage-review-v2.json')
HELPERS=Path('/var/lib/steve-backup-helpers')
LEGACY_PROOF=Path('/var/lib/steve-first-private-backup-v2/legacy-metadata.json')
NAMES=('steve-backup.py','steve-backup-helpers.py','steve-backup-storage-guard.py','steve-backup.service','steve-backup-helpers.service','steve-backup.timer','mnt-frameos.mount','srv-frameos-steve5150-backups.mount')
ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'}

def command(*args,timeout=45,check=True):
    process=subprocess.Popen(list(args),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ENV,start_new_session=True)
    try:out,err=process.communicate(timeout=timeout)
    except BaseException:
        try:os.killpg(process.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.communicate()
        raise
    if check and process.returncode:raise ValueError('bounded-command-refused')
    return subprocess.CompletedProcess(args,process.returncode,out,err)

def output(*args):return command(*args).stdout.strip()
def absent(path):
    if path.exists() or path.is_symlink():raise ValueError('existing-target-refused')
def safe_dir(path,uid=0,mode=None):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=uid or info.st_mode&0o022 or (mode is not None and stat.S_IMODE(info.st_mode)!=mode):raise ValueError('unsafe-directory')
def parents(path):
    for item in (path,*path.parents):safe_dir(item)
def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):h.update(block)
    return h.hexdigest()
def identity(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=1000 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:raise ValueError('unsafe-private-archive')
    return {'sha256':digest(path),'device':info.st_dev,'inode':info.st_ino,'bytes':info.st_size,'mtimeNs':info.st_mtime_ns}
def mount_info(path):
    rows=json.loads(output('findmnt','--json','--mountpoint',str(path),'-o','SOURCE,TARGET,FSTYPE,OPTIONS'))['filesystems']
    if len(rows)!=1 or rows[0]['target']!=str(path):raise ValueError('exact-mount-required')
    return rows[0]
def readonly():
    row=mount_info(VOLUME);opts=set(row['options'].split(','))
    if row['source']!='/dev/sdb1' or row['fstype']!='ext4' or 'ro' not in opts or not opts&{'noload','norecovery'}:raise ValueError('protected-readonly-mount-required')
def report(state,**fields):
    data=(json.dumps({'state':state,**fields},sort_keys=True)+'\n').encode()
    fd=os.open(STATUS,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o644)
    try:os.fchmod(fd,0o644);os.write(fd,data);os.fsync(fd)
    finally:os.close(fd)

def verify_legacy():
    path=LEGACY_PROOF
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o077 or info.st_nlink!=1:raise ValueError('private-legacy-proof-required')
    expected=json.loads(path.read_bytes());actual={}
    root=VOLUME/'.steve-current-backups-v1'
    if root.is_symlink() or not root.is_dir():raise ValueError('protected-legacy-backups-required')
    for item in (root,*sorted(root.rglob('*'))):
        info=item.lstat()
        if not stat.S_ISREG(info.st_mode) and not stat.S_ISDIR(info.st_mode):raise ValueError('unexpected-legacy-object')
        actual[str(item.relative_to(VOLUME))]=[info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_uid,stat.S_IMODE(info.st_mode)]
    if actual!=expected:raise ValueError('older-backup-metadata-changed')

def preflight():
    if os.geteuid()!=0:raise ValueError('owner-authenticated-root-required')
    absent(STATUS);parents(CODE);parents(UNITS);parents(DEST.parent);absent(DEST)
    if set(PAYLOAD)!=set(NAMES):raise ValueError('unexpected-payload-inventory')
    if not PROVISIONED.is_file():raise ValueError('provisioning-not-ready')
    if set(EXISTING)!={'steve-backup.py','steve-backup-helpers.py'}:raise ValueError('fixed-existing-code-inventory-required')
    for name in NAMES:
        path=(CODE if name.endswith('.py') else UNITS)/name
        if name in EXISTING:
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>256*1024 or digest(path)!=EXISTING[name]:raise ValueError('existing-public-backup-code-changed')
            if digest(path)!=PAYLOAD[name]['sha256']:raise ValueError('existing-code-payload-mismatch')
        else:absent(path)
        item=PAYLOAD[name]
        if hashlib.sha256(base64.b64decode(item['data'])).hexdigest()!=item['sha256']:raise ValueError('public-payload-pin-mismatch')
    for folder,name in [('timers.target.wants','steve-backup.timer'),('multi-user.target.wants','srv-frameos-steve5150-backups.mount')]:absent(UNITS/folder/name)
    if output('lsblk','-bdn','-o','SIZE','/dev/sdb')!='123731968000' or output('lsblk','-bdn','-o','SIZE','/dev/sdb1')!='112742891520':raise ValueError('unexpected-storage-size')
    readonly();verify_legacy();safe_dir(VOLUME,1000);safe_dir(ANCHOR,1000,0o700);safe_dir(ANCHOR/'snapshots',1000,0o700)
    safe_dir(HELPERS,0,0o750)
    reviewed=json.loads(REVIEW.read_bytes())
    if reviewed.get('filesystemClean') is not True or reviewed.get('journalReplayNeeded') is not False:raise ValueError('clean-review-required')
    info=RECEIPT.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>8192:raise ValueError('unsafe-private-receipt')
    proof=json.loads(RECEIPT.read_bytes());summary=proof['summary']
    if summary['state']!='complete-existing-private-backup-readonly-restore-verified' or not all(summary.get(k) is True for k in ['archiveUnchanged','restoredFileReadbackVerified','databaseIntegrityVerified','foreignKeysVerified','transientAccessEmpty','correctedDirectoryPermissionsVerified','driveStillReadOnly']):raise ValueError('verified-first-backup-required')
    archives=list((ANCHOR/'snapshots').iterdir())
    if len(archives)!=1 or identity(archives[0])!=proof['privateArchiveIdentity']:raise ValueError('verified-existing-archive-mismatch')
    fs=output('tune2fs','-l','/dev/sdb1')
    if not any(line.startswith('Filesystem state:') and line.split(':',1)[1].strip()=='clean' for line in fs.splitlines()) or any(line.startswith('Filesystem features:') and 'needs_recovery' in line.split(':',1)[1].split() for line in fs.splitlines()):raise ValueError('filesystem-not-clean')
    uuid=output('blkid','-s','UUID','-o','value','/dev/sdb1')
    if not re.fullmatch(r'[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}',uuid):raise ValueError('invalid-external-uuid')
    return archives[0],proof['privateArchiveIdentity'],uuid

def write_payload(uuid,written):
    for name in NAMES:
        if name in EXISTING:
            if digest(CODE/name)!=EXISTING[name]:raise ValueError('existing-backup-code-changed-before-activation')
            continue
        data=base64.b64decode(PAYLOAD[name]['data'])
        if name=='mnt-frameos.mount':
            if data.count(b'@STORAGE_UUID@')!=2:raise ValueError('uuid-template-mismatch')
            data=data.replace(b'@STORAGE_UUID@',uuid.encode())
        path=(CODE if name.endswith('.py') else UNITS)/name
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        info=os.fstat(fd);written.append((path,info.st_dev,info.st_ino,data))
        try:
            os.fchmod(fd,0o644);os.fchown(fd,0,0)
            with os.fdopen(os.dup(fd),'wb') as stream:stream.write(data);stream.flush()
            os.fsync(fd)
        finally:os.close(fd)
        if path.read_bytes()!=data:raise ValueError('installed-readback-mismatch')

def unit_ok(name):
    values=output('systemctl','show',name,'-p','ActiveState','-p','SubState','-p','Result')
    return set(values.splitlines())=={'ActiveState=inactive','SubState=dead','Result=success'}

def activate():
    result=command('systemd-analyze','--man=no','verify',*[str(UNITS/n) for n in NAMES if not n.endswith('.py')],timeout=90)
    if re.search(r'ordering cycle|cyclic ordering|dependency cycle',result.stdout+result.stderr,re.I):raise ValueError('startup-ordering-cycle-refused')
    command('systemctl','daemon-reload')
    command('systemctl','stop','mnt-frameos.mount')
    if command('findmnt','--mountpoint',str(VOLUME),check=False).returncode==0:raise ValueError('readonly-unmount-incomplete')
    command('systemctl','start','srv-frameos-steve5150-backups.mount',timeout=90)
    command('runuser','-u','sonic','--','python3','-I','-B',str(CODE/'steve-backup-storage-guard.py'))
    command('systemctl','start','steve-backup.service',timeout=1900)
    if not unit_ok('steve-backup.service') or not unit_ok('steve-backup-helpers.service'):raise ValueError('first-hardened-backup-not-successful')

def verify_archives(old,proof):
    if identity(old)!=proof:raise ValueError('original-private-backup-changed')
    archives=list((ANCHOR/'snapshots').iterdir())
    new=[p for p in archives if p!=old]
    if len(new)!=1:raise ValueError('one-new-hardened-backup-required')
    identity(new[0])
    # CLI verification emits only aggregate counts; output never forwarded.
    command('runuser','-u','sonic','--','python3','-I','-B',str(CODE/'steve-backup.py'),'verify','--archive',str(new[0]),timeout=180)
    return len(archives)

def rollback(written,created_dir):
    okay=True
    for args in [('disable','--now','steve-backup.timer'),('stop','steve-backup.service','steve-backup-helpers.service'),('disable','--now','srv-frameos-steve5150-backups.mount'),('stop','mnt-frameos.mount')]:
        try:command('systemctl',*args,timeout=90)
        except Exception:okay=False
    # Preserve any externally written snapshot/partial and every older archive.
    if command('findmnt','--mountpoint',str(VOLUME),check=False).returncode==0:okay=False
    else:
        try:command('mount','-t','ext4','-o','ro,noload','/dev/sdb1',str(VOLUME));readonly()
        except Exception:okay=False
    for path,dev,ino,data in reversed(written):
        try:
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or (info.st_dev,info.st_ino)!=(dev,ino) or path.read_bytes()!=data:raise ValueError('rollback-file-changed')
            path.unlink()
        except Exception:okay=False
    if created_dir:
        try:
            if command('findmnt','--mountpoint',str(DEST),check=False).returncode==0:raise ValueError('destination-still-mounted')
            safe_dir(DEST,1000,0o700);DEST.rmdir()
        except Exception:okay=False
    try:command('systemctl','daemon-reload')
    except Exception:okay=False
    return okay

def main():
    old,proof,uuid=preflight()
    report('installing-external-only-nightly-backups')
    written=[];created=False
    try:
        write_payload(uuid,written)
        DEST.mkdir(mode=0o700);created=True;os.chown(DEST,1000,1000)
        activate();count=verify_archives(old,proof);verify_legacy()
        command('systemctl','enable','srv-frameos-steve5150-backups.mount')
        command('systemctl','enable','--now','steve-backup.timer')
        if output('systemctl','is-enabled','steve-backup.timer')!='enabled' or output('systemctl','is-active','steve-backup.timer')!='active':raise ValueError('nightly-timer-not-enabled')
        command('runuser','-u','sonic','--','python3','-I','-B',str(CODE/'steve-backup-storage-guard.py'))
        if identity(old)!=proof:raise ValueError('original-backup-changed')
    except BaseException:
        restored=rollback(written,created)
        report('nightly-backup-setup-needs-review',driveReturnedReadOnly=restored,backupTimerEnabled=False if restored else None,privateOutputsRetained=True)
        raise
    report('complete-external-nightly-backups-installed-and-first-service-backup-verified',backupTimerEnabled=True,externalStorageWritable=True,internalFallbackRefused=True,existingBackupUnchanged=True,firstHardenedBackupVerified=True,snapshotsBeforeTimer=count,retentionNewFolderOnly=7,liveRestorePerformed=False,olderArchivesChanged=False)
    print('PASS: external-only nightly backups installed; first service backup verified; timer enabled')

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-install-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: nightly backup setup requires review ('+type(error).__name__+'); no private details displayed')
        raise SystemExit(1) from None

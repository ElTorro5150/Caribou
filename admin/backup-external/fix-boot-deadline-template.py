"""Correct only the two external-backup mount deadlines; keep private UUID local."""
import base64,hashlib,json,os,re,stat,subprocess
from pathlib import Path
OLD=__OLD_PUBLIC_TEMPLATES__
NEW=__NEW_PUBLIC_TEMPLATES__
UNITS=Path('/etc/systemd/system')
RETAIN=Path('/var/lib/steve-backup-deadline-fix-v1')
STATUS=Path('/run/steve-backup-deadline-fix-status.json')
def run(*args,check=True):
    result=subprocess.run(args,check=False,capture_output=True,text=True,timeout=90,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
    if check and result.returncode:raise ValueError('fixed-command-refused')
    return result
def report(state,**fields):
    fd=os.open(STATUS,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o644)
    try:os.fchmod(fd,0o644);os.write(fd,(json.dumps({'state':state,**fields})+'\n').encode());os.fsync(fd)
    finally:os.close(fd)
def normalize(data):return data.decode().replace('\r\n','\n')
def digest(data):return hashlib.sha256(data).hexdigest()
def safe_dir(p):
    for path in (p,*p.parents):
        i=path.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('unsafe-root-directory')
def regular(path):
    i=path.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o644:raise ValueError('unsafe-root-unit')
    return path.read_bytes()
def atomic(path,data):
    temp=path.parent/(path.name+'.deadline-fix-new')
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
    try:
        os.fchmod(fd,0o644)
        with os.fdopen(os.dup(fd),'wb') as f:f.write(data);f.flush()
        os.fsync(fd)
    finally:os.close(fd)
    try:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)
    if path.read_bytes()!=data:raise ValueError('unit-readback-failed')
def preflight():
    if os.geteuid()!=0:raise ValueError('owner-root-required')
    if STATUS.exists() or STATUS.is_symlink() or RETAIN.exists() or RETAIN.is_symlink():raise ValueError('replay-refused')
    safe_dir(UNITS);safe_dir(RETAIN.parent)
    if set(OLD)!=set(NEW) or set(OLD)!={'mnt-frameos.mount','srv-frameos-steve5150-backups.mount'}:raise ValueError('fixed-two-unit-inventory-required')
    if run('systemctl','is-active','steve-backup.service',check=False).stdout.strip() in ('active','activating'):raise ValueError('backup-running')
    originals={name:regular(UNITS/name) for name in OLD}
    volume=normalize(originals['mnt-frameos.mount'])
    match=re.search(r'^What=/dev/disk/by-uuid/([0-9a-fA-F-]{36})$',volume,re.M)
    if not match:raise ValueError('expected-stable-device-required')
    uuid=match[1]
    if not re.fullmatch(r'[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}',uuid):raise ValueError('invalid-device-identity')
    device=Path('/dev/disk/by-uuid')/uuid
    if not device.exists() or not Path('/dev/sda1').exists() or device.stat().st_rdev!=Path('/dev/sda1').stat().st_rdev:raise ValueError('expected-backup-device-not-present')
    for name in OLD:
        if normalize(originals[name])!=normalize(base64.b64decode(OLD[name])).replace('@STORAGE_UUID@',uuid):raise ValueError('reviewed-old-unit-required')
        if run('systemctl','is-active',name,check=False).stdout.strip()!='inactive':raise ValueError('reviewed-unmounted-state-required')
    return originals,uuid
def main():
    originals,uuid=preflight();RETAIN.mkdir(mode=0o700)
    replacements={name:base64.b64decode(NEW[name]).replace(b'@STORAGE_UUID@',uuid.encode()) for name in NEW}
    for name,data in originals.items():
        fd=os.open(RETAIN/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:os.write(fd,data);os.fsync(fd)
        finally:os.close(fd)
    report('correcting-backup-mount-running-deadlines')
    changed=[]
    try:
        for name,data in replacements.items():
            if regular(UNITS/name)!=originals[name]:raise ValueError('unit-changed-before-update')
            atomic(UNITS/name,data);changed.append(name)
        verify=run('systemd-analyze','--man=no','verify',*[str(UNITS/name) for name in NEW])
        if 'ordering cycle' in (verify.stdout+verify.stderr).lower():raise ValueError('ordering-cycle-refused')
        run('systemctl','daemon-reload')
        run('systemctl','start','srv-frameos-steve5150-backups.mount')
        run('runuser','-u','sonic','--','python3','-I','-B','/usr/local/libexec/steve-backup-storage-guard.py')
        if run('systemctl','is-active','steve-backup.timer').stdout.strip()!='active':raise ValueError('backup-timer-not-active')
    except BaseException:
        rollback=True
        for name in ['srv-frameos-steve5150-backups.mount','mnt-frameos.mount']:
            try:run('systemctl','stop',name)
            except Exception:rollback=False
        for name in reversed(changed):
            try:
                if regular(UNITS/name)!=replacements[name]:raise ValueError('changed-unit-retained')
                atomic(UNITS/name,originals[name])
            except Exception:rollback=False
        try:run('systemctl','daemon-reload')
        except Exception:rollback=False
        report('backup-deadline-fix-needs-review',rollbackComplete=rollback,privateOriginalsRetained=True)
        raise
    report('complete-backup-running-deadlines-corrected-storage-guard-pass',storageMounted=True,backupTimerActive=True,privateIdentityUnchanged=True,oldUnitsRetained=True,newBackupCreated=False)
    print('PASS: backup mount deadlines corrected; external storage ready; nightly timer active')
if __name__=='__main__':
    try:main()
    except BaseException as error:
        print('STOP: backup deadline correction needs review ('+type(error).__name__+')')
        raise SystemExit(1) from None

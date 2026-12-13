"""Owner-authenticated optional touch-wake addon with retained originals."""
import base64,hashlib,json,os,signal,stat,subprocess,time,uuid
from pathlib import Path
PAYLOAD=__PUBLIC_PAYLOAD__
PINS=__ORIGINAL_PUBLIC_PINS__
HELPER=Path('/usr/local/libexec/steve-backup-helpers.py')
RETAIN=Path('/var/lib/steve-touch-wake-install-v1')
STATUS=Path('/run/steve-touch-wake-install-status.json')
DISPLAY_STATUS=Path('/run/steve-display-control/status.json')
CONTROL_SOCKET=Path('/run/steve-touch-wake/control.sock')
ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'}

def run(*args,timeout=45,check=True):
    p=subprocess.Popen(list(args),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ENV,start_new_session=True)
    try:out,err=p.communicate(timeout=timeout)
    except BaseException:
        try:os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:p.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.communicate()
        raise
    if check and p.returncode:raise ValueError('fixed-command-refused')
    return subprocess.CompletedProcess(args,p.returncode,out,err)
def digest(data):return hashlib.sha256(data).hexdigest()
def safe_parent(path):
    for p in (path,*path.parents):
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('unsafe-code-parent')
def absent(p):
    if p.exists() or p.is_symlink():raise ValueError('existing-addon-refused')
def pinned(p,wanted):
    info=p.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o644 or digest(p.read_bytes())!=wanted:raise ValueError('original-public-code-pin-mismatch')
def report(state,**fields):
    fd=os.open(STATUS,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o644)
    try:os.fchmod(fd,0o644);os.write(fd,(json.dumps({'state':state,**fields})+'\n').encode());os.fsync(fd)
    finally:os.close(fd)
def put(path,data,exclusive=True):
    if not exclusive:
        temporary=path.parent/('.touch-wake-'+uuid.uuid4().hex)
        try:
            put(temporary,data)
            os.replace(temporary,path)
        finally:temporary.unlink(missing_ok=True)
        return
    fd=os.open(path,os.O_WRONLY|os.O_NOFOLLOW|(os.O_CREAT|os.O_EXCL if exclusive else os.O_TRUNC),0o644)
    try:
        os.fchmod(fd,0o644)
        with os.fdopen(os.dup(fd),'wb') as f:f.write(data);f.flush()
        os.fsync(fd)
    finally:os.close(fd)
    if path.read_bytes()!=data:raise ValueError('code-readback-mismatch')
def preflight():
    if os.geteuid()!=0:raise ValueError('owner-root-required')
    absent(STATUS);absent(RETAIN);safe_parent(RETAIN.parent)
    if not Path('/run/steve-provisioned').is_file():raise ValueError('private-provisioning-required')
    if Path('/run/steve-wifi-display').exists():raise ValueError('wifi-display-busy')
    if run('systemctl','is-active','steve-backup.service',check=False).stdout.strip() in ('active','activating'):raise ValueError('backup-running-retry-later')
    for name,pin in PINS.items():pinned(Path(name),pin)
    for name,item in PAYLOAD.items():
        path=Path(name);safe_parent(path.parent)
        if path!=HELPER:absent(path)
        if digest(base64.b64decode(item['data']))!=item['sha256']:raise ValueError('public-payload-pin-mismatch')
    manifest=Path('/usr/lib/steve-firstboot/installation.json')
    info=manifest.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('unsafe-installation-manifest')
    if str(HELPER).lstrip('/') in manifest.read_text():raise ValueError('immutable-helper-update-refused')
    candidates=[]
    for p in Path('/sys/class/input').glob('event*'):
        if (p/'device/name').read_text().strip()=='gt9xxnew_ts':candidates.append(p)
    if len(candidates)!=1:raise ValueError('tested-touchscreen-required')
    absent(Path('/etc/systemd/system/multi-user.target.wants/steve-touch-wake.service'))
    absent(Path('/etc/systemd/system/multi-user.target.wants/steve-touch-wake.path'))

def main():
    preflight();report('installing-touch-wake-addon')
    RETAIN.mkdir(mode=0o700)
    original=HELPER.read_bytes();put(RETAIN/'original-backup-helpers.py',original);os.chmod(RETAIN/'original-backup-helpers.py',0o600)
    written=[];helper_changed=False;rollback=True
    try:
        for name,item in PAYLOAD.items():
            path=Path(name);data=base64.b64decode(item['data'])
            if path==HELPER:continue
            put(path,data);i=path.lstat();written.append((path,i.st_dev,i.st_ino,data))
        # The only replaced file is the optional backup code inventory. Retain
        # the immutable original scheduler and its installation manifest.
        pinned(HELPER,PINS[str(HELPER)])
        helper_changed=True
        put(HELPER,base64.b64decode(PAYLOAD[str(HELPER)]['data']),exclusive=False)
        verify=run('systemd-analyze','--man=no','verify','/etc/systemd/system/steve-touch-wake.service','/etc/systemd/system/steve-touch-wake.path','/etc/systemd/system/steve-display-schedule.service',timeout=90)
        if 'ordering cycle' in (verify.stdout+verify.stderr).lower():raise ValueError('ordering-cycle-refused')
        run('systemctl','daemon-reload')
        run('systemctl','start','steve-touch-wake.service','steve-touch-wake.path')
        for _ in range(50):
            if CONTROL_SOCKET.is_socket():break
            time.sleep(0.1)
        else:raise ValueError('listener-not-ready')
        run('systemctl','start','steve-display-schedule.service')
        status=json.loads(DISPLAY_STATUS.read_bytes())
        if status.get('applied') is not True or status.get('error') is not None or not status.get('touchWakeContext'):raise ValueError('display-controller-not-ready')
        if status.get('screenAwake') is False and status.get('touchWakeArmed') is not True:raise ValueError('sleeping-touch-grab-unavailable')
        if run('systemctl','is-active','steve-touch-wake.service').stdout.strip()!='active':raise ValueError('listener-not-active')
        run('systemctl','enable','steve-touch-wake.service','steve-touch-wake.path')
    except BaseException:
        for name in ('steve-touch-wake.path','steve-touch-wake.service'):
            try:run('systemctl','disable','--now',name)
            except Exception:rollback=False
        if helper_changed:
            try:
                pinned(HELPER,PAYLOAD[str(HELPER)]['sha256']);put(HELPER,original,exclusive=False)
            except Exception:rollback=False
        for path,dev,ino,data in reversed(written):
            try:
                i=path.lstat()
                if not stat.S_ISREG(i.st_mode) or (i.st_dev,i.st_ino)!=(dev,ino) or path.read_bytes()!=data:raise ValueError('changed-new-file-retained')
                path.unlink()
            except Exception:rollback=False
        try:run('systemctl','daemon-reload');run('systemctl','start','steve-display-schedule.service')
        except Exception:rollback=False
        report('touch-wake-install-needs-review',originalSchedulerRetained=True,rollbackComplete=rollback)
        raise
    report('complete-touch-wake-installed-physical-test-pending',originalSchedulerRetained=True,preferencesChanged=False,wakeSeconds=300,listenerActive=True,asleepGrabVerified=status.get('touchWakeArmed') is True)
    print('PASS: temporary touch wake installed; physical asleep-screen test still required')

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-install-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: touch wake install needs review ('+type(error).__name__+')')
        raise SystemExit(1) from None

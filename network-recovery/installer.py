"""Nonactivating optional addon installer. Generated delivery embeds public bytes only."""
import base64,hashlib,importlib.util,json,os,signal,stat,subprocess,sys,tarfile,tempfile,time
from pathlib import Path

PINS={
 '/usr/local/libexec/steve-backup.py':'095a49f6ba4e12b2d798ebb71d0e937b9204274e44c9647ac8eda03de812dad8',
 '/usr/local/libexec/steve-backup-helpers.py':'5c4b740da5fec68766f014b0d9514b4deaf05c5b8554add60fa70051e47e739a',
 '/usr/local/libexec/steve-touch-schedule.py':'5c92f39500f6f5937bd55c7414d8909ccf4288b45ba87f1dfd0f39935f7f9724'}
RETAIN=Path('/var/lib/steve-network-reset-install')
STATE=Path('/var/lib/steve-network-reset')
STATUS=Path('/run/steve-network-reset-install-status.json')
PAYLOAD={}

def sha(data):return hashlib.sha256(data).hexdigest()
def run(*args,check=True,timeout=60):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout,
        env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
    if check and p.returncode:raise ValueError('fixed-install-operation-refused')
    return p
def safe_parent(path):
    for p in (path,*path.parents):
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('trusted-code-parent-required')
def absent(path):
    if path.exists() or path.is_symlink():raise ValueError('existing-addon-refused')
def read(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        i=os.fstat(f.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or i.st_mode&0o022 or i.st_size>2*1024**2:raise ValueError('trusted-code-file-required')
        data=f.read(2*1024**2+1)
        if len(data)!=i.st_size:raise ValueError('code-size-changed')
    return data
def pinned(path,pin):
    safe_parent(path.parent)
    if sha(read(path))!=pin:raise ValueError('original-code-pin-mismatch')
def put(path,data,mode=0o644,exclusive=False):
    safe_parent(path.parent)
    if exclusive:absent(path)
    fd,temp=tempfile.mkstemp(prefix='.steve-network-install-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data);out.flush();os.fchmod(out.fileno(),mode);os.fsync(out.fileno())
        if exclusive:
            os.link(temp,path);os.unlink(temp)
        else:os.replace(temp,path)
        d=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:Path(temp).unlink(missing_ok=True)
    if read(path)!=data:raise ValueError('code-readback-mismatch')
def report(state,**values):put(STATUS,(json.dumps({'state':state,**values})+'\n').encode())
def active(unit):return run('systemctl','show','-p','ActiveState','--value',unit).stdout.strip()
def module(path,name):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

class Files:
    """Exact public-file transaction; retained private baseline is never deleted."""
    def __init__(self,payload=PAYLOAD,pins=PINS,retain=RETAIN):
        self.payload,self.pins,self.retain=payload,pins,retain;self.written=[];self.changed=[];self.dirs=[]
    def preflight(self):
        absent(self.retain);safe_parent(self.retain.parent)
        for name,pin in self.pins.items():pinned(Path(name),pin)
        for name,item in self.payload.items():
            p=Path(name);parent=p.parent
            while not parent.exists():parent=parent.parent
            safe_parent(parent)
            if name not in self.pins:absent(p)
            data=base64.b64decode(item['data'],validate=True)
            if sha(data)!=item['sha256']:raise ValueError('public-payload-integrity')
            if p.suffix=='.py':compile(data,str(p),'exec')
        if not self.payload or not set(self.pins)<=set(self.payload):raise ValueError('complete-payload-required')
    def directory(self,p):
        if p.exists():safe_parent(p);return
        self.directory(p.parent);p.mkdir(mode=0o755);self.dirs.append(p)
    def install(self):
        self.preflight();self.retain.mkdir(mode=0o700)
        for index,(name,pin) in enumerate(self.pins.items()):
            pinned(Path(name),pin);put(self.retain/str(index),read(Path(name)),0o600,True)
        # Every added module exists before any optional caller switches to it.
        for name,item in self.payload.items():
            if name in self.pins:continue
            p=Path(name);self.directory(p.parent);data=base64.b64decode(item['data'])
            put(p,data,exclusive=True);self.written.append((p,p.stat().st_ino,data))
        for index,(name,pin) in enumerate(self.pins.items()):
            p=Path(name);pinned(p,pin);self.changed.append((p,index))
            put(p,base64.b64decode(self.payload[name]['data']))
    def rollback(self):
        okay=True
        for p,index in reversed(self.changed):
            try:
                original=read(self.retain/str(index))
                if read(p)!=original:
                    pinned(p,self.payload[str(p)]['sha256']);put(p,original)
            except Exception:okay=False
        for p,inode,data in reversed(self.written):
            try:
                if p.lstat().st_ino!=inode or read(p)!=data:raise ValueError('changed-new-file-retained')
                p.unlink()
            except Exception:okay=False
        for p in reversed(self.dirs):
            try:p.rmdir()
            except OSError:okay=False
        return okay

def preflight(files):
    if os.geteuid()!=0:raise PermissionError('owner-root-required')
    absent(STATUS);absent(STATE)
    if not Path('/run/steve-provisioned').is_file():raise ValueError('provisioning-required')
    if Path('/run/steve-wifi-display').exists():raise ValueError('close-wifi-screen-first')
    for name in ('steve-backup.service','steve-backup-helpers.service','steve-wifi-session.service'):
        if active(name) in ('active','activating','deactivating'):raise ValueError('existing-operation-busy')
    if active('steve-backup.timer')!='active':raise ValueError('existing-nightly-backup-required')
    if active('NetworkManager.service')!='active':raise ValueError('working-owner-network-required-for-capture')
    manifest=read(Path('/usr/lib/steve-firstboot/installation.json')).decode()
    if any(name.lstrip('/') in manifest for name in PINS):raise ValueError('immutable-code-update-refused')
    absent(Path('/etc/systemd/system/multi-user.target.wants/steve-network-reset-boot.service'))
    run('/usr/bin/python3','-I','-B','/usr/local/libexec/steve-backup-storage-guard.py')
    files.preflight()

def verify_backup(started):
    destination=Path('/srv/frameos/steve5150/backups')
    paths=[p for p in destination.iterdir() if p.name.startswith('steve-') and p.suffix=='.tar' and not p.is_symlink() and p.stat().st_mtime>=started]
    if len(paths)!=1:raise ValueError('one-new-private-backup-required')
    m=module(Path('/usr/local/libexec/steve-backup.py'),'private_backup_verify')
    m.verify(paths[0])
    with tarfile.open(paths[0],'r:') as archive:
        entry=archive.getmember('network-recovery/baseline.tar')
        if not entry.isfile() or not 0<entry.size<=8*1024**2:raise ValueError('private-baseline-backup-required')
        # Exact private baseline bytes are compared only on Steve, never logged.
        if archive.extractfile(entry).read()!=Path('/var/lib/steve-backup-helpers/network-baseline.tar').read_bytes():raise ValueError('private-baseline-backup-readback')

def main():
    files=Files();preflight(files);report('installing-network-recovery')
    timer_stopped=False;boot_started=False;backup_started=False
    try:
        # Bound the only concurrency gap; the existing timer is restored on all exits.
        timer_stopped=True;run('systemctl','stop','steve-backup.timer')
        for name in ('steve-backup.service','steve-backup-helpers.service','steve-wifi-session.service'):
            if active(name) in ('active','activating','deactivating'):raise ValueError('operation-started-during-admission')
        files.install();STATE.mkdir(mode=0o700)
        for name in PAYLOAD:
            if name.endswith('.py'):compile(read(Path(name)),name,'exec')
        verification=run('systemd-analyze','--man=no','verify','multi-user.target','steve-network-reset.service','steve-wifi-session.service',timeout=90)
        if 'ordering cycle' in (verification.stdout+verification.stderr).lower():raise ValueError('ordering-cycle-refused')
        run('systemctl','daemon-reload')
        run('/usr/bin/python3','-I','-B','/usr/local/libexec/steve-network-recovery/reset_control.py','capture-baseline')
        run('/usr/bin/xvfb-run','-a','-s','-screen 0 1024x600x24 -nolisten tcp',
            '/usr/bin/python3','-I','-B','/usr/local/libexec/steve-wifi-pilot/chooser-recovery.py','--recovery-ready-self-test',timeout=45)
        boot_started=True;run('systemctl','start','steve-network-reset-boot.service')
        run('systemctl','enable','steve-network-reset-boot.service')
        if active('steve-network-reset-boot.service')!='active':raise ValueError('boot-guard-not-ready')
        status=json.loads(Path('/run/steve-network-reset/status.json').read_bytes())
        if status.get('phase')!='ready' or status.get('ready') is not True:raise ValueError('baseline-not-ready')
        started=time.time()
        backup_started=True
        run('systemctl','start','steve-backup.service',timeout=1900)
        if run('systemctl','show','--value','-p','Result','steve-backup.service').stdout.strip()!='success':raise ValueError('private-backup-failed')
        verify_backup(started)
        run('/usr/bin/python3','-I','-B','/usr/local/libexec/steve-backup-storage-guard.py')
        run('systemctl','start','steve-backup.timer');timer_stopped=False
        if active('steve-backup.timer')!='active':raise ValueError('nightly-timer-not-restored')
        put(STATE/'installed',b'local-network-recovery-v1\n',0o600,True)
    except BaseException:
        rollback=True
        # This invocation admitted an idle backup service with its timer stopped.
        # Stop only the job it launched before restoring any code that job reads.
        if backup_started:
            try:run('systemctl','stop','steve-backup.service',timeout=45)
            except Exception:rollback=False
        if boot_started:
            try:run('systemctl','disable','--now','steve-network-reset-boot.service')
            except Exception:rollback=False
        rollback=files.rollback() and rollback
        try:run('systemctl','daemon-reload')
        except Exception:rollback=False
        if timer_stopped:
            try:run('systemctl','start','steve-backup.timer');timer_stopped=False
            except Exception:rollback=False
        report('network-recovery-install-needs-review',rollbackComplete=rollback,privateBaselineRetained=STATE.exists(),networkResetPerformed=False)
        raise
    report('complete-network-recovery-installed-local-test-pending',baselineVerified=True,privateBaselineBackupVerified=True,
           recoveryUiInstalled=True,nightlyTimerActive=True,networkResetPerformed=False,networkServicesRestarted=False)
    print('PASS: local network recovery installed and privately backed up; touchscreen confirmation test pending')

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-install-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: network recovery installation needs review ('+type(error).__name__+')',file=sys.stderr)
        raise SystemExit(1) from None

"""Bounded physical display ownership with durable, independent recovery."""
import fcntl,json,os,pwd,signal,stat,struct,subprocess,tempfile,time
from pathlib import Path

INPUT=Path('/run/steve-portal-physical-probe-v1')
STATE=INPUT/'recovery.json'
GUARD=Path('/run/steve-wifi-display')
AUTHORITY=Path('/run/steve-network-recovery-display.json')
STATUS=Path('/run/steve-portal-physical-probe-v1-status.json')
UNIT='/steve-portal-physical-probe-v1.service'

def root_file(path,limit=65536,private=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>limit:
            raise ValueError('bounded-trusted-root-file-required')
        if private and stat.S_IMODE(info.st_mode)!=0o600:raise ValueError('private-display-state-required')
        data=stream.read(limit+1)
        if len(data)!=info.st_size:raise ValueError('display-state-changed')
        return data

def atomic(path,value,mode=0o600):
    fd,name=tempfile.mkstemp(prefix='.portal-display-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(value,stream);stream.flush();os.fchmod(stream.fileno(),mode);os.fsync(stream.fileno())
        os.replace(name,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:Path(name).unlink(missing_ok=True)

def run(*args):
    result=subprocess.run(args,capture_output=True,text=True,timeout=30,env={'PATH':'/usr/bin:/usr/sbin:/bin:/sbin','LC_ALL':'C'})
    if result.returncode:raise RuntimeError('fixed-display-service-operation-failed')
    return result.stdout.strip()

def vt_current():
    fd=os.open('/dev/tty0',os.O_RDONLY|os.O_NOFOLLOW)
    try:value=struct.unpack('HHH',fcntl.ioctl(fd,0x5603,b'\0'*6))[0]
    finally:os.close(fd)
    if not 1<=value<=12 or value==8:raise ValueError('known-unused-trial-vt-required')
    return value

def vt_restore(value):
    if type(value) is not int or not 1<=value<=12 or value==8:raise ValueError('reviewed-original-vt-required')
    fd=os.open('/dev/tty0',os.O_RDWR|os.O_NOFOLLOW)
    try:fcntl.ioctl(fd,0x5606,value) # VT_ACTIVATE is nonblocking; never wait indefinitely.
    finally:os.close(fd)

def in_unit(text,unit):
    return any(unit.strip('/') in line.split(':',2)[-1].strip().split('/') for line in text.splitlines())

def quiesce_roles(unit=None):
    unit=unit or UNIT
    users={pwd.getpwnam(name).pw_uid for name in ('steve-portal','steve-portal-display')}
    if len(users)!=2 or users&{0,1000}:raise ValueError('reserved-display-role-identities-required')
    def processes():
        result=[]
        for path in Path('/proc').iterdir():
            if not path.name.isdigit():continue
            try:
                fields=dict(line.split(':',1) for line in (path/'status').read_text().splitlines() if ':' in line)
                if int(fields['Uid'].split()[0]) not in users or fields['State'].strip().startswith('Z'):continue
                if in_unit((path/'cgroup').read_text(),unit):result.append(int(path.name))
            except (OSError,ValueError,KeyError):continue
        return result
    # The owner launcher terminates its direct child process groups, with
    # bwrap's parent-death/PID-namespace cleanup. ExecStopPost additionally
    # follows systemd's cgroup-wide stop. Observe completion here; never send
    # root signals to numeric PIDs discovered through a racy procfs scan.
    until=time.monotonic()+5
    while processes() and time.monotonic()<until:time.sleep(.05)
    if not processes():return
    raise RuntimeError('display-processes-still-alive-no-slideshow-takeover')

def ready(status):
    if STATE.exists() or STATE.is_symlink() or GUARD.exists() or GUARD.is_symlink() or AUTHORITY.exists() or AUTHORITY.is_symlink():
        raise ValueError('existing-display-owner-or-state-refused')
    if status.get('applied') is not True or status.get('error') is not None or status.get('screenAwake') is not True:
        raise ValueError('wake-screen-before-physical-test')
    context=status.get('touchWakeContext');boot=status.get('bootId')
    if not isinstance(context,str) or len(context)!=64 or any(c not in '0123456789abcdef' for c in context) or not isinstance(boot,str) or len(boot)>64:
        raise ValueError('trusted-local-display-context-required')
    if run('/usr/bin/systemctl','is-active','frameos.service')!='active':raise ValueError('active-slideshow-required')
    if run('/usr/bin/systemctl','show','steve-wifi-session.service','--property=ActiveState','--value') not in ('inactive','failed'):
        raise ValueError('close-network-screen-first')
    return {'schema':1,'phase':'prepared','originalVT':vt_current(),'authority':{'context':context,'bootId':boot},'guardInode':None}

def prepare(status):
    value=ready(status)
    atomic(STATE,value)
    GUARD.mkdir(mode=0o700);GUARD.chmod(0o700)
    info=GUARD.lstat();value['guardInode']=[info.st_dev,info.st_ino]
    atomic(STATE,value)
    # Authority was absent before claiming the root-only guard; no private
    # configuration values are ever bound into the display/browser namespaces.
    atomic(AUTHORITY,value['authority'])
    value['phase']='stopping';atomic(STATE,value)
    run('/usr/bin/systemctl','stop','frameos.service')
    value['phase']='display-active';atomic(STATE,value)
    return value

def recover():
    if not STATE.exists():return {'recoveryNeeded':False}
    value=json.loads(root_file(STATE,4096,private=True))
    if value.get('schema')!=1 or value.get('phase') not in ('prepared','stopping','display-active','cleaned'):
        raise ValueError('valid-display-recovery-record-required')
    if value['phase']=='cleaned':return {'recoveryNeeded':False,'previousRecoveryCompleted':True}
    # A prepare failure before claiming the guard never stopped FrameOS. Do not
    # touch another UI's coincident authority, even if it has the same context.
    if value['guardInode'] is None:
        if value['phase']!='prepared':raise ValueError('display-owner-record-incomplete')
        value['phase']='cleaned';atomic(STATE,value)
        return {'recoveryNeeded':False,'displayTakeoverNeverStarted':True}
    if GUARD.exists() or GUARD.is_symlink():
        info=GUARD.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700 or [info.st_dev,info.st_ino]!=value['guardInode']:
            raise ValueError('display-guard-no-longer-owned')
    if AUTHORITY.exists() or AUTHORITY.is_symlink():
        if json.loads(root_file(AUTHORITY,1024,private=True))!=value['authority']:
            raise ValueError('display-authority-no-longer-owned')
    if value['phase']!='prepared':quiesce_roles()
    if AUTHORITY.exists():
        AUTHORITY.unlink()
    if GUARD.exists():GUARD.rmdir()
    if value['phase']=='prepared':
        value['phase']='cleaned';atomic(STATE,value)
        return {'recoveryNeeded':True,'displayClaimReleasedBeforeTakeover':True}
    # ExecStopPost runs after the cgroup's X server and browser are terminated.
    try:vt_restore(value['originalVT']);restored=True
    except (OSError,ValueError):restored=False
    run('/usr/bin/systemctl','start','frameos.service')
    if run('/usr/bin/systemctl','is-active','frameos.service')!='active':raise RuntimeError('slideshow-recovery-not-confirmed')
    run('/usr/bin/systemctl','restart','steve-display-schedule.service')
    value['phase']='cleaned';atomic(STATE,value)
    return {'recoveryNeeded':True,'slideshowRecovered':True,'originalVTRestored':restored}

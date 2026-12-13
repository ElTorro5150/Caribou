"""Root-owned, boot-local temporary wake leases; no saved preference writes."""
import hashlib,json,math,os,socket,stat,time
from pathlib import Path

DURATION=300
DIRECTORY=Path('/run/steve-touch-wake')
LEASE=DIRECTORY/'lease.json'
SOCKET=DIRECTORY/'control.sock'

def context(schedule,request):
    return hashlib.sha256(json.dumps([schedule,request],sort_keys=True,separators=(',',':')).encode()).hexdigest()

def valid_lease(value,*,boot,identifier,now):
    if not isinstance(value,dict) or value.get('bootId')!=boot or value.get('context')!=identifier:return False
    start,end=value.get('start'),value.get('end')
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (start,end,now)):return False
    return 0<=start<=now<end and end-start==DURATION

def read_lease(*,boot,identifier,now=None,path=LEASE):
    now=time.monotonic() if now is None else now
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as handle:
            info=os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>1024:return None
            value=json.loads(handle.read(1025))
        return value if valid_lease(value,boot=boot,identifier=identifier,now=now) else None
    except (OSError,ValueError):return None

def prepare_sleep(path=SOCKET):
    """Acquire the sleeping touch grab before turning off the backlight."""
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as connection:
            connection.settimeout(0.8)
            connection.connect(str(path));connection.sendall(b'prepare-sleep\n')
            return connection.recv(32)==b'ready\n'
    except OSError:return False

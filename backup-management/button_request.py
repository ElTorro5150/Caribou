"""Fresh fixed touchscreen requests. No commands, drive paths or archive names."""
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time
import sys
if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from controller import ACTIONS

REQUEST = Path('/srv/assets/.steve-control/backup-request')
ENTRY = Path('/run/steve-backup-button/entry.json')


def boot_id():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def validate(value, boot, now):
    if not isinstance(value,dict) or set(value)!={'action','boot','created','nonce'} or value['action'] not in ACTIONS or value['boot']!=boot:
        raise ValueError('fixed current-boot request required')
    if type(value['created']) not in (int,float) or not 0 <= now-value['created'] <= 15:
        raise ValueError('fresh request required')
    nonce=value['nonce']
    if not isinstance(nonce,str) or len(nonce)!=32 or any(c not in '0123456789abcdef' for c in nonce):
        raise ValueError('request nonce required')
    return value['action']


def consume(request=REQUEST, entry=ENTRY, owner=1000, clock=time.time, monotonic=time.monotonic, boot=boot_id):
    parent=request.parent.lstat();runtime=entry.parent.lstat()
    for info in (parent,runtime):
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=owner or stat.S_IMODE(info.st_mode)!=0o700:
            raise ValueError('private request directories required')
    fd=os.open(request,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_uid!=owner or before.st_nlink!=1 or before.st_mode&0o077 or before.st_size>16:
            raise ValueError('fixed request file required')
        raw=stream.read(17);after=os.fstat(stream.fileno())
        signature=lambda i:(i.st_dev,i.st_ino,i.st_size,i.st_mtime_ns,i.st_ctime_ns)
        if signature(before)!=signature(after):raise ValueError('request changed')
    current=request.lstat()
    if signature(current)!=signature(before):raise ValueError('request replaced')
    request.unlink()  # Expired/invalid literal requests do not activate the worker.
    if not 0 <= clock()-before.st_mtime <= 30:raise ValueError('stale touchscreen request')
    action=raw.decode('ascii').removesuffix('\n')
    if raw!= (action+'\n').encode() or action not in ACTIONS:raise ValueError('fixed action required')
    value={'action':action,'boot':boot(),'created':monotonic(),'nonce':secrets.token_hex(16)}
    fd,temporary=tempfile.mkstemp(prefix='.entry-',dir=entry.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            os.fchmod(out.fileno(),0o600);out.write(json.dumps(value).encode());out.flush();os.fsync(out.fileno())
        os.replace(temporary,entry)
    finally:Path(temporary).unlink(missing_ok=True)
    return value


if __name__=='__main__':
    if os.geteuid()!=1000:raise SystemExit('Fixed Sonic request consumer required')
    consume()

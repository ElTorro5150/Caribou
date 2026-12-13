"""Owner-authenticated, exact-payload RAM staging and independent recovery."""
import base64,hashlib,os,stat,sys
from pathlib import Path

INPUT=Path('/run/steve-portal-physical-probe-v1')
PAYLOAD={}
INVENTORY={}
EXPECTED={'display_exec.py','display_sandbox.py','physical_guard.py','physical_probe.py','touch_fixture.py'}


def directory(path):
    for item in (path,*path.parents):
        info=item.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('trusted-root-staging-directory-required')
    if stat.S_IMODE(path.stat().st_mode)!=0o700:raise ValueError('private-root-staging-directory-required')


def validate(folder):
    directory(folder)
    if set(p.name for p in folder.iterdir())!=EXPECTED:raise ValueError('exact-physical-source-inventory-required')
    for name,digest in INVENTORY.items():
        fd=os.open(folder/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o644 or info.st_size>131072:
                raise ValueError('trusted-bounded-source-file-required')
            value=stream.read(131073)
            if len(value)!=info.st_size or hashlib.sha256(value).hexdigest()!=digest:raise ValueError('physical-source-digest-mismatch')


def stage():
    directory(INPUT)
    if set(PAYLOAD)!=EXPECTED or set(INVENTORY)!=EXPECTED:raise ValueError('complete-pinned-source-payload-required')
    values={name:base64.b64decode(value,validate=True) for name,value in PAYLOAD.items()}
    for name,value in values.items():
        if len(value)>131072 or hashlib.sha256(value).hexdigest()!=INVENTORY[name]:raise ValueError('embedded-source-digest-mismatch')
        compile(value,name,'exec')
    folder=INPUT/'code';folder.mkdir(mode=0o700)
    for name,value in values.items():
        with (folder/name).open('xb') as stream:
            stream.write(value);stream.flush();os.fchmod(stream.fileno(),0o644);os.fsync(stream.fileno())
    validate(folder)
    return folder


def main():
    if os.geteuid()!=0 or len(sys.argv)!=2 or sys.argv[1] not in ('run','recover'):raise ValueError('fixed-owner-root-action-required')
    os.umask(0o077);directory(INPUT)
    if sys.argv[1]=='run':folder=stage()
    else:
        folder=INPUT/'code'
        if not folder.exists():return
        validate(folder)
    os.execv('/usr/bin/python3',['/usr/bin/python3','-I','-B',str(folder/'physical_probe.py'),sys.argv[1]])

if __name__=='__main__':main()

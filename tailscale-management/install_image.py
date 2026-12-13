"""Finalize public controls in a fresh OFFLINE image; never enroll an account."""
import hashlib
import os
from pathlib import Path
import stat

from inventory import payload
from linux_io import DAEMON_UNIT_SHA256

ENABLED='steve-tailnet-control.service'
EMPTY={'var/lib/steve-tailnet-owner':0o700,
       'var/lib/steve-tailnet-public':0o755,
       'var/lib/steve-backup-panel':0o700}
FORBIDDEN=('run/steve-provisioned','etc/steve-remote-support.json',
           'var/lib/steve-tailnet-public/remote.json',
           'var/lib/steve-tailnet-public/enabled')


def directory(path):
    for parent in (path,*path.parents):
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('trusted offline image directory required')


def public_bytes(path,limit):
    directory(path.parent)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        info=os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
                or info.st_mode&0o022 or info.st_size>limit):
            raise ValueError('exact public remote access payload required')
        data=f.read(limit+1);after=os.fstat(f.fileno())
        if (len(data)!=info.st_size or
                (info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)!=
                (after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)):
            raise ValueError('public remote access payload changed')
        return data


def checked(path,expected):
    if public_bytes(path,len(expected))!=expected:
        raise ValueError('exact public remote access payload required')


def finalize(root,source):
    root,source=Path(root),Path(source)
    if (os.geteuid()!=0 or not root.is_absolute() or root==Path('/')
            or root.is_symlink() or root.resolve(strict=True)!=root):
        raise ValueError('explicit canonical offline root required')
    directory(root)
    for name in FORBIDDEN:
        target=root/name
        if target.exists() or target.is_symlink():
            raise ValueError('blank unprovisioned public image required')
    # The vendor daemon remains blocked until the authenticated owner chooses
    # Sign in. No owner state, remote listener or login service is enabled here.
    mask=root/'etc/systemd/system/tailscaled.service'
    directory(mask.parent)
    if (not mask.is_symlink() or mask.lstat().st_uid!=0
            or os.readlink(mask)!='/dev/null'):
        raise ValueError('masked public daemon required')
    vendor=root/'usr/lib/systemd/system/tailscaled.service'
    directory(vendor.parent)
    data=public_bytes(vendor,65536)
    if len(data)>65536 or hashlib.sha256(data).hexdigest()!=DAEMON_UNIT_SHA256:
        raise ValueError('pinned vendor daemon unit required')
    tailscale=root/'var/lib/tailscale'
    if tailscale.exists() or tailscale.is_symlink():
        directory(tailscale)
        if any(tailscale.iterdir()):raise ValueError('unenrolled public daemon required')
    expected=payload(source)
    for name,data in expected.items():checked(root/name,data)
    for name,mode in EMPTY.items():
        target=root/name;directory(target.parent)
        if target.exists() or target.is_symlink():
            directory(target)
            if stat.S_IMODE(target.stat().st_mode)!=mode or any(target.iterdir()):
                raise ValueError('empty fixed remote access directories required')
    wants=root/'etc/systemd/system/multi-user.target.wants';directory(wants)
    for name in ('tailscaled.service','steve-tailnet-login.service','steve5150-tailnet.service'):
        target=wants/name
        if target.exists() or target.is_symlink():
            raise ValueError('owner services must not be automatically enabled')
    target=wants/ENABLED
    if target.is_symlink():
        if os.readlink(target)!='../'+ENABLED:raise ValueError('unexpected control enablement link')
    elif target.exists():raise ValueError('unexpected control enablement file')
    # All admission checks finish before creating even empty directories.
    for name,mode in EMPTY.items():(root/name).mkdir(mode=mode,exist_ok=True)
    if not target.is_symlink():target.symlink_to('../'+ENABLED)
    return {'state':'offline-owner-remote-controls-prepared-not-hardware-tested',
            'publicFilesVerified':len(expected),'daemonMasked':True,
            'accountEnrolled':False,'remoteWebEnabled':False}


if __name__=='__main__':
    import json,sys
    if len(sys.argv)!=3:raise SystemExit('Usage: install_image.py OFFLINE_ROOT PUBLIC_SOURCE')
    print(json.dumps(finalize(*sys.argv[1:])))

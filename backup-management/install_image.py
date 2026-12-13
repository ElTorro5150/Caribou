"""Finalize backup controls in a fresh OFFLINE public image; never a live frame.

The image assembler has already copied the exact public payload. This step
checks it, creates empty private worker state and enables only recovery and
request watchers. Drive enrollment and nightly backups remain unconfigured.
"""
import os
from pathlib import Path
import stat
import sys

from inventory import payload, dependencies

ENABLED = ('steve-backup-recover.service', 'steve-backup-button.path',
           'steve-backup-status.path')
FORBIDDEN = ('run/steve-provisioned', 'etc/steve-backup-drive.json',
             'etc/systemd/system/mnt-stevebackup.mount',
             'etc/systemd/system/multi-user.target.wants/steve-touch-backup.timer',
             'etc/systemd/system/timers.target.wants/steve-touch-backup.timer')


def trusted_directory(path):
    for parent in (path, *path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('root-owned offline image directories required')


def checked_file(path, expected):
    trusted_directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError('public image file metadata required')
        if info.st_size != len(expected) or stream.read(len(expected)+1) != expected:
            raise ValueError('exact public backup payload required')


def finalize(root, source):
    root, source = Path(root), Path(source)
    if os.geteuid() != 0 or not root.is_absolute() or root == Path('/') or root.is_symlink():
        raise ValueError('explicit offline root required')
    trusted_directory(root)
    if root.resolve(strict=True) != root:
        raise ValueError('canonical offline image root required')
    for name in FORBIDDEN:
        p = root/name
        if p.exists() or p.is_symlink():
            raise ValueError('unprovisioned and unenrolled public image required')
    state = root/'var/lib/steve-backup-panel'
    if state.exists() or state.is_symlink():
        trusted_directory(state)
        if stat.S_IMODE(state.stat().st_mode) != 0o700 or any(state.iterdir()):
            raise ValueError('empty private backup state required')
    expected = payload(source)
    # Validate every byte before changing even an enablement link.
    for target, data in expected.items():
        checked_file(root/target, data)
    for target, name in dependencies().items():
        checked_file(root/target, (source/name).read_bytes())
    wants = root/'etc/systemd/system/multi-user.target.wants'
    trusted_directory(wants)
    for name in ENABLED:
        target = wants/name
        if target.is_symlink():
            if os.readlink(target) != '../'+name:
                raise ValueError('unexpected offline enablement link')
        elif target.exists():
            raise ValueError('enablement target must be absent or exact link')
    trusted_directory(state.parent)
    state.mkdir(mode=0o700, exist_ok=True)
    for name in ENABLED:
        target = wants/name
        if not target.is_symlink():
            target.symlink_to('../'+name)
    return {'state': 'offline-backup-controls-prepared-not-hardware-tested',
            'publicFilesVerified': len(expected), 'driveEnrolled': False,
            'nightlyEnabled': False}


if __name__ == '__main__':
    import json
    if len(sys.argv) != 3:
        raise SystemExit('Usage: install_image.py OFFLINE_ROOT PUBLIC_SOURCE')
    print(json.dumps(finalize(*sys.argv[1:])))

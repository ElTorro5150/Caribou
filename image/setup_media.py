"""Fixed-label USB selection and private read-only mount for first boot."""
from contextlib import contextmanager
import json
import os
import re
import stat
import subprocess
from setup_intake import read_setup

MOUNT='/run/steve-setup'


def select_device(raw):
    value=json.loads(raw)
    candidates=[]
    def visit(node, usb=False):
        usb=usb or node.get('tran') == 'usb'
        if node.get('label') == 'STEVESETUP':
            if not usb or node.get('type') not in ('disk','part') or node.get('fstype') not in ('vfat','exfat'):
                raise ValueError('setup-usb-fat-volume-required')
            name=node.get('name','')
            if not re.fullmatch('/dev/sd[a-z]+[0-9]*',name) or any(node.get('mountpoints') or []):
                raise ValueError('setup-volume-path-or-mount-refused')
            candidates.append((name,node['fstype']))
        for child in node.get('children',[]): visit(child,usb)
    if not isinstance(value,dict) or not isinstance(value.get('blockdevices'),list):
        raise ValueError('invalid-device-inventory')
    for node in value['blockdevices']: visit(node)
    if len(candidates) != 1:
        raise ValueError('exactly-one-setup-usb-required')
    return candidates[0]


@contextmanager
def mounted_setup():
    if os.geteuid() != 0: raise ValueError('root-required')
    # systemd RuntimeDirectory provides this root-only mountpoint; never create
    # or follow an arbitrary owner-provided destination directory.
    fd=os.open(MOUNT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700 or os.listdir(fd):
            raise ValueError('unsafe-setup-mountpoint')
        result=subprocess.run(['/usr/bin/lsblk','--json','--paths','--output','NAME,TYPE,TRAN,LABEL,FSTYPE,MOUNTPOINTS'],
                              check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15)
        if len(result.stdout)>1024*1024: raise ValueError('oversized-device-inventory')
        device,kind=select_device(result.stdout)
        node=os.stat(device,follow_symlinks=False)
        if not stat.S_ISBLK(node.st_mode): raise ValueError('block-device-required')
        subprocess.run(['/usr/bin/mount','-t',kind,'-o','ro,nodev,nosuid,noexec',device,MOUNT],
                       check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        try:
            mounted=os.stat(MOUNT,follow_symlinks=False)
            if mounted.st_dev != node.st_rdev:
                raise ValueError('mounted-device-identity-mismatch')
            yield read_setup(MOUNT)
        finally:
            subprocess.run(['/usr/bin/umount',MOUNT],check=True,stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
    finally: os.close(fd)

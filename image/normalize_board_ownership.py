"""Normalize the public board binary only; preserve Debian-managed ownership."""
import base64
import os
from pathlib import Path
import socket
import stat
import subprocess
from firstboot_files import Files


def normalize(root, donor):
    candidate=Files(root);original=Files(donor)
    try:
        relative='usr/bin/brightness'
        current=candidate.read(relative);published=original.read(relative)
        if current is None or published is None or current['data']!=published['data']:
            raise ValueError('immutable-public-board-bytes-required')
        if current['mode']!=0o755 or current['uid'] not in (0,1000) or current['gid'] not in (0,1000):
            raise ValueError('unexpected-board-metadata')
        parent,name=candidate.parent(relative)
        try:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=parent)
            try:
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:raise ValueError('unsafe-board-inode')
                if os.read(fd,262145)!=base64.b64decode(published['data']):raise ValueError('board-readback-drift')
                os.fchown(fd,0,0);os.fchmod(fd,0o755);os.fsync(fd)
            finally:os.close(fd)
            os.fsync(parent)
        finally:os.close(parent)
        after=candidate.read(relative)
        if after['data']!=published['data'] or (after['uid'],after['gid'],after['mode'])!=(0,0,0o755):raise ValueError('ownership-readback-failed')
    finally:candidate.close();original.close()


def main():
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    def query(*args):return subprocess.check_output(args,text=True).strip()
    if query('findmnt','-nro','SOURCE','/mnt/candidate')!='/dev/vdc' or query('findmnt','-nro','SOURCE','/mnt/public-base')!='/dev/vdb' or query('blockdev','--getro','/dev/vdb')!='1':raise ValueError('identified-candidate-and-readonly-donor-required')
    normalize('/mnt/candidate','/mnt/public-base')
    print('PASS: immutable public brightness bytes retained; original board executable now root-owned0755. Debian polkit/font policy untouched.')


if __name__=='__main__':main()

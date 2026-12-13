"""Read-only admission of an explicitly enrolled drive; fixed systemd mount only."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

CONFIG = Path('/etc/steve-backup-drive.json')
MOUNT = Path('/mnt/stevebackup')
UNIT = Path('/etc/systemd/system/mnt-stevebackup.mount')
NAMESPACE = '.steve-touch-backups-v1'


def private_read(path, owner=0, cap=8192, mode=0o600):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != mode or info.st_size > cap:
            raise ValueError('private regular record required')
        data = stream.read(cap+1)
        after = os.fstat(stream.fileno())
        if len(data) != info.st_size or (info.st_mtime_ns,info.st_ctime_ns)!=(after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError('record changed')
        return data


def configuration(path=CONFIG):
    value = json.loads(private_read(path))
    if not isinstance(value, dict) or set(value) != {'schema','uuid','partitionBytes','diskBytes','mountUnitSha256'} or type(value['schema']) is not int or value['schema'] != 1:
        raise ValueError('drive enrollment schema')
    if not isinstance(value['uuid'], str) or not re.fullmatch('[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',value['uuid']):
        raise ValueError('ext4 UUID required')
    if any(type(value[k]) is not int or value[k] <= 0 for k in ('partitionBytes','diskBytes')) or value['partitionBytes'] >= value['diskBytes']:
        raise ValueError('enrolled drive size required')
    if not isinstance(value['mountUnitSha256'], str) or not re.fullmatch('[0-9a-f]{64}',value['mountUnitSha256']):
        raise ValueError('mount unit digest required')
    return value


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=45,
                          env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})


def device(config):
    path = Path('/dev/disk/by-uuid') / config['uuid']
    # The symlink is expected only in root-owned /dev/disk/by-uuid.
    target = path.resolve(strict=True)
    if target.parent != Path('/dev') or not re.fullmatch(r'sd[a-z]+\d+',target.name):
        raise ValueError('enrolled external partition required')
    info = target.stat()
    if not stat.S_ISBLK(info.st_mode): raise ValueError('block device required')
    rows = json.loads(run('/usr/bin/lsblk','-b','-J','-o','NAME,TYPE,SIZE,FSTYPE,UUID,PKNAME',str(target)).stdout)['blockdevices']
    if len(rows) != 1: raise ValueError('single partition required')
    row = rows[0]
    if row['type'] != 'part' or row['fstype'] != 'ext4' or row['uuid'] != config['uuid'] or int(row['size']) != config['partitionBytes']:
        raise ValueError('enrolled partition mismatch')
    parent = row.get('pkname','')
    if not re.fullmatch('sd[a-z]+',parent): raise ValueError('external parent disk required')
    disk_size, transport = run('/usr/bin/lsblk','-b','-dn','-o','SIZE,TRAN','/dev/'+parent).stdout.split()
    if transport != 'usb' or int(disk_size) != config['diskBytes'] or info.st_rdev == Path('/').stat().st_dev:
        raise ValueError('enrolled external disk mismatch')
    return info.st_rdev


def admitted_mount(config, mount=MOUNT):
    expected = device(config)
    result = run('/usr/bin/findmnt','-J','--mountpoint',str(mount),'-o','TARGET,FSTYPE,OPTIONS,MAJ:MIN,FSROOT')
    rows = json.loads(result.stdout)['filesystems']
    # ProtectSystem plus ReadWritePaths can expose two stacked records for the
    # same mount. Admit only identical records, including device and filesystem
    # root; never select one row and ignore a conflicting or unsafe hidden row.
    number = '%d:%d' % (os.major(expected),os.minor(expected))
    if len(rows) not in (1,2) or any(row != rows[0] for row in rows) or rows[0].get('children') or rows[0]['target'] != str(mount) or rows[0]['fstype'] != 'ext4' or rows[0].get('maj:min') != number or rows[0].get('fsroot') != '/':
        raise ValueError('exact external mount required')
    options = set(rows[0]['options'].split(','))
    if not {'rw','nodev','nosuid','noexec'} <= options or mount.is_symlink() or mount.stat().st_dev != expected or mount.stat().st_dev == Path('/').stat().st_dev:
        raise ValueError('safe writable external mount required')
    if mount.stat().st_uid != 0 or mount.stat().st_mode & 0o022:
        raise ValueError('root-owned external volume required')
    return mount / NAMESPACE


def ensure_mounted(config):
    if hashlib.sha256(private_read(UNIT,mode=0o644)).hexdigest() != config['mountUnitSha256']:
        raise ValueError('reviewed mount unit required')
    device(config)  # Refuse missing/replaced media before asking systemd to mount.
    if MOUNT.is_symlink(): raise ValueError('linked mountpoint refused')
    # Never mount the same device twice, including an owner read-only mount.
    expected = device(config)
    result = run('/usr/bin/findmnt','-J','-o','TARGET,MAJ:MIN')
    def flatten(rows):
        for row in rows:
            yield row
            yield from flatten(row.get('children',[]))
    number = '%d:%d' % (os.major(expected),os.minor(expected))
    if any(row.get('maj:min') == number and row.get('target') != str(MOUNT) for row in flatten(json.loads(result.stdout)['filesystems'])):
        raise ValueError('drive already mounted elsewhere; leave owner mount unchanged')
    run('/usr/bin/systemctl','start','mnt-stevebackup.mount')
    return admitted_mount(config)

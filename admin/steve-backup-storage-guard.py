"""Fail closed unless the private backup folder is bound from external storage."""
import json,os,stat,subprocess
from pathlib import Path
VOLUME=Path('/mnt/frameos')
SOURCE=VOLUME/'.steve-current-backups-v2/snapshots'
DEST=Path('/srv/frameos/steve5150/backups')

def mounted(path):
    result=subprocess.run(['/usr/bin/findmnt','--json','--mountpoint',str(path),'-o','SOURCE,TARGET,FSTYPE,OPTIONS'],
                          capture_output=True,text=True,timeout=5,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
    if result.returncode or len(result.stdout)>8192:raise ValueError('required-mount-unavailable')
    rows=json.loads(result.stdout).get('filesystems',[])
    if len(rows)!=1 or rows[0]['target']!=str(path):raise ValueError('exact-mount-required')
    return rows[0]

def directory(path,private=False):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode&0o022:raise ValueError('unsafe-storage-directory')
    if private and (info.st_uid!=1000 or stat.S_IMODE(info.st_mode)!=0o700):raise ValueError('private-backup-directory-required')
    return info

def validate(volume,destination,volume_stat,source_stat,dest_stat,internal_stat):
    if volume['fstype']!='ext4' or destination['fstype']!='ext4':raise ValueError('external-ext4-required')
    if 'rw' not in destination['options'].split(','):raise ValueError('writable-external-backup-required')
    if volume_stat.st_dev==internal_stat.st_dev or source_stat.st_dev!=volume_stat.st_dev:
        raise ValueError('internal-storage-fallback-refused')
    if (source_stat.st_dev,source_stat.st_ino)!=(dest_stat.st_dev,dest_stat.st_ino):raise ValueError('exact-private-bind-source-required')

def check():
    for path in {VOLUME.parent,*DEST.parents}:directory(path)
    directory(VOLUME/'.steve-current-backups-v2',private=True)
    validate(mounted(VOLUME),mounted(DEST),directory(VOLUME),directory(SOURCE,private=True),directory(DEST,private=True),Path('/').stat())
    return True

if __name__=='__main__':
    try:check()
    except Exception:
        print('STOP: private external backup storage unavailable; internal fallback refused')
        raise SystemExit(255) from None

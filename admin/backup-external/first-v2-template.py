"""Private first-backup commissioning; legacy backup directories remain untouched."""
import hashlib,json,os,pwd,re,signal,stat,subprocess,sys,time,shutil
from pathlib import Path
import installer as files
PAYLOAD={}
PINS={}
RETAIN=Path('/var/lib/steve-first-private-backup-v2')
VOLUME=Path('/mnt/frameos')
ANCHOR=VOLUME/'.steve-current-backups-v2'
LEGACY=VOLUME/'.steve-current-backups-v1'
HELPERS=Path('/var/lib/steve-backup-helpers')
REVIEW=Path('/run/steve-backup-storage-review-v2.json')
DEVICE='/dev/sdb1'
TARGETS={'/usr/local/libexec/steve-backup.py','/usr/local/libexec/steve-backup-helpers.py'}
ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','LANG':'C.UTF-8'}

def command(*args,timeout=45,check=True):
    p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ENV,start_new_session=True)
    try:out,err=p.communicate(timeout=timeout)
    except BaseException:
        try:os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.communicate()
        raise
    if check and p.returncode:
        if RETAIN.exists():files.put(RETAIN/'private-command-error.log',(out+'\n'+err).encode(),0o600)
        raise ValueError('bounded-private-operation-failed')
    return subprocess.CompletedProcess(args,p.returncode,out,err)
def output(*args):return command(*args).stdout.strip()
def mount_info():
    rows=json.loads(output('/usr/bin/findmnt','--json','--mountpoint',str(VOLUME),'-o','SOURCE,TARGET,FSTYPE,OPTIONS'))['filesystems']
    if len(rows)!=1 or rows[0]['target']!=str(VOLUME) or rows[0]['source']!=DEVICE or rows[0]['fstype']!='ext4':raise ValueError('exact-reviewed-external-mount-required')
    return rows[0]
def readonly():
    opts=set(mount_info()['options'].split(','))
    if 'ro' not in opts or not opts&{'noload','norecovery'}:raise ValueError('read-only-no-replay-required')
def protect_legacy():
    result={}
    if LEGACY.is_symlink() or not LEGACY.is_dir():raise ValueError('retained-private-backups-required')
    for p in (LEGACY,*sorted(LEGACY.rglob('*'))):
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) and not stat.S_ISREG(i.st_mode):raise ValueError('unexpected-legacy-object')
        result[str(p.relative_to(VOLUME))]=[i.st_dev,i.st_ino,i.st_size,i.st_mtime_ns,i.st_uid,stat.S_IMODE(i.st_mode)]
    return result
def mount_readonly():
    found=command('/usr/bin/findmnt','--mountpoint',str(VOLUME),check=False).returncode==0
    if found:
        opts=set(mount_info()['options'].split(','))
        if 'ro' in opts and opts&{'noload','norecovery'}:return
        command('/usr/bin/umount',str(VOLUME))
    command('/usr/bin/mount','-t','ext4','-o','ro,noload',DEVICE,str(VOLUME));readonly()
def identity(path):
    i=path.lstat()
    if not stat.S_ISREG(i.st_mode) or i.st_uid!=1000 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600:raise ValueError('private-new-archive-required')
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return {'sha256':h.hexdigest(),'device':i.st_dev,'inode':i.st_ino,'bytes':i.st_size,'mtimeNs':i.st_mtime_ns}
def recover():
    if not RETAIN.exists() or (RETAIN/'recovered').exists():return
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN);transaction.load()
    if transaction.journal['complete']:return
    mount_readonly()
    if not transaction.rollback():raise ValueError('changed-backup-code-retained-for-review')
    files.put(RETAIN/'recovered',b'Original code restored; external outputs retained read-only\n',0o600)
def preflight():
    if os.geteuid()!=0 or set(PAYLOAD)!=TARGETS or set(PINS)!=TARGETS:raise ValueError('fixed-owner-backup-commissioning-required')
    marker=Path('/run/steve-provisioned').lstat()
    if not stat.S_ISREG(marker.st_mode) or marker.st_uid!=0 or marker.st_nlink!=1 or marker.st_mode&0o022:raise ValueError('completed-provisioning-required')
    if pwd.getpwnam('sonic').pw_uid!=1000 or pwd.getpwnam('sonic').pw_gid!=1000:raise ValueError('reviewed-owner-required')
    if files.state('frameos.service')!='active' or files.state('steve-upload-wifi.service') not in ('inactive','failed'):raise ValueError('working-frame-and-idle-upload-required')
    for node,size in [('/dev/sdb',123731968000),(DEVICE,112742891520)]:
        p=Path(node)
        if not stat.S_ISBLK(p.lstat().st_mode) or output('/usr/bin/lsblk','-bdn','-o','SIZE',node)!=str(size):raise ValueError('reviewed-backup-device-required')
    readonly()
    review=json.loads(files.read(REVIEW))
    if review.get('filesystemClean') is not True or review.get('journalReplayNeeded') is not False:raise ValueError('clean-filesystem-review-required')
    if ANCHOR.exists() or ANCHOR.is_symlink():raise ValueError('fresh-private-backup-namespace-required')
    if HELPERS.exists() or HELPERS.is_symlink():raise ValueError('fresh-helper-staging-required')
    return protect_legacy()
def install():
    before=preflight();transaction=files.Transaction(PAYLOAD,PINS,RETAIN)
    try:
        transaction.install()
        files.put(RETAIN/'legacy-metadata.json',(json.dumps(before,sort_keys=True)+'\n').encode(),0o600)
        HELPERS.mkdir(mode=0o750);os.chown(HELPERS,0,1000);HELPERS.chmod(0o750)
        command('/usr/bin/python3','-I','-B','/usr/local/libexec/steve-backup-helpers.py',timeout=60)
        command('/usr/bin/umount',str(VOLUME))
        command('/usr/bin/mount','-t','ext4','-o','rw,nosuid,nodev,noexec',DEVICE,str(VOLUME))
        if 'rw' not in set(mount_info()['options'].split(',')):raise ValueError('external-write-mount-required')
        for p in (ANCHOR,ANCHOR/'snapshots'):
            p.mkdir(mode=0o700);os.chown(p,1000,1000);p.chmod(0o700)
        code="import sys,pathlib,json;sys.path.insert(0,'/usr/local/libexec');import importlib.util;s=importlib.util.spec_from_file_location('private_backup','/usr/local/libexec/steve-backup.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);p=m.create(destination=pathlib.Path('/mnt/frameos/.steve-current-backups-v2/snapshots'));print(json.dumps({'archive':p.name}))"
        value=json.loads(command('/usr/sbin/runuser','-u','sonic','--','/usr/bin/python3','-I','-B','-c',code,timeout=1900).stdout)
        name=value.get('archive','')
        if not re.fullmatch(r'steve-[0-9]{8}T[0-9]{6}-[0-9]{6}Z[.]tar',name):raise ValueError('fixed-private-archive-name-required')
        archive=ANCHOR/'snapshots'/name
        mount_readonly()
        if protect_legacy()!=before:raise ValueError('older-backup-metadata-changed')
        proof=identity(archive)
        if shutil.disk_usage('/tmp').free<proof['bytes']+256*1024**2:raise ValueError('private-restore-drill-space-required')
        # The private drill runs under UID1000 and never targets a live path.
        drill=r'''import importlib.util,pathlib,tempfile,json,sqlite3,hashlib,tarfile
s=importlib.util.spec_from_file_location('private_backup','/usr/local/libexec/steve-backup.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
archive=pathlib.Path(ARCHIVE)
with tempfile.TemporaryDirectory(prefix='steve-private-drill-',dir='/tmp') as base:
 target=pathlib.Path(base)/'restored';result=m.verify(archive,target)
 with sqlite3.connect(target/'database/steve5150.sqlite3') as db:
  assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
  assert all(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0 for table in ('sessions','auth_flows','pairing'))
 with tarfile.open(archive) as tar:
  manifest=json.load(tar.extractfile('manifest.json'))
  for name,value in manifest['files'].items():
   p=target/name;assert hashlib.sha256(p.read_bytes()).hexdigest()==value['sha256']
 with tarfile.open(target/'root-recovery/helpers.tar') as tar:
  manifest=json.load(tar.extractfile('manifest.json'))
  assert set(tar.getnames())==set(manifest['files'])|{'manifest.json'}
  for name,value in manifest['files'].items():assert hashlib.sha256(tar.extractfile(name).read()).hexdigest()==value['sha256']
 assert all((p.stat().st_mode&511)==(448 if p.is_dir() else 384) for p in (target,*target.rglob('*')))
 print(json.dumps({'restoredFileReadbackVerified':True,'databaseIntegrityVerified':True,'foreignKeysVerified':True,'transientAccessEmpty':True,'correctedDirectoryPermissionsVerified':True,'files':result['files'],'bytes':result['bytes']}))
'''.replace('ARCHIVE',repr(str(archive)))
        summary=json.loads(command('/usr/sbin/runuser','-u','sonic','--','/usr/bin/python3','-I','-B','-c',drill,timeout=600).stdout)
        if identity(archive)!=proof:raise ValueError('private-archive-changed-during-drill')
        readonly()
        summary.update(state='complete-existing-private-backup-readonly-restore-verified',archiveUnchanged=True,driveStillReadOnly=True,olderArchivesUnchanged=True)
        receipt={'summary':summary,'privateArchiveIdentity':proof,'archiveName':name}
        files.put(RETAIN/'readonly-recheck-receipt.json',(json.dumps(receipt,sort_keys=True)+'\n').encode(),0o600,True)
        transaction.journal['complete']=True;transaction.save()
        print('PASS: fresh private backup and isolated restore drill verified; older backups untouched; drive read-only')
    except BaseException:
        if RETAIN.exists():recover()
        raise
def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ('install','recover'):raise ValueError('fixed-commissioning-action-required')
    if sys.argv[1]=='recover':recover()
    else:install()
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-backup-interrupted')))
    try:main()
    except BaseException as error:
        print('STOP: private first-backup review required ('+type(error).__name__+')',file=sys.stderr);raise SystemExit(1) from None

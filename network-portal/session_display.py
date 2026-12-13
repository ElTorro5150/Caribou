"""Owned native display claim and independent recovery for the portal session."""
import ctypes,json,os,re,secrets,stat,subprocess,time
from pathlib import Path
from physical_guard import root_file,atomic,vt_current,vt_restore,quiesce_roles
from display_ready import can_open
from handoff_state import AttemptRecord,BOOT

BASE=Path('/run/steve-wifi-portal-session')
CURRENT=BASE/'current.json'
GUARD=Path('/run/steve-wifi-display')
AUTHORITY=Path('/run/steve-network-recovery-display.json')
DISPLAY_STATUS=Path('/run/steve-display-control/status.json')
UNIT='steve-wifi-session.service'
XPATHS=('/tmp/.X11-unix/X91','/tmp/.X91-lock')

def service(*args):
    result=subprocess.run(['/usr/bin/systemctl',*args],capture_output=True,text=True,timeout=30)
    if result.returncode:raise RuntimeError('fixed-native-service-operation-failed')
    return result.stdout.strip()

def belongs(cgroup,unit=UNIT):
    return any(unit in line.split(':',2)[-1].split('/') for line in cgroup.splitlines())

def private_directory(path):
    for item in (path,*path.parents):
        info=item.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-session-directory-required')
    if stat.S_IMODE(path.stat().st_mode)!=0o700:raise ValueError('private-session-directory-required')

def publish_claim(source,target):
    # Journal an inode while it is still private, then publish atomically.
    # A crash between mkdir and journal cannot leave an unidentified global
    # guard, and a concurrent owner is never replaced, even if its dir is empty.
    library=ctypes.CDLL(None,use_errno=True)
    if library.renameat2(-100,os.fsencode(source),-100,os.fsencode(target),1)!=0:
        raise OSError(ctypes.get_errno(),'exclusive-native-display-publication-refused')

def read_current():
    private_directory(BASE);value=json.loads(root_file(CURRENT,16384,private=True))
    if not isinstance(value,dict) or set(value)!={'schema','phase','directory','authority','guard','vt','uiUnit','displayFiles','page','pending','takeover'} or value['schema']!=1:
        raise ValueError('exact-native-recovery-record-required')
    if type(value['takeover']) is not bool:raise ValueError('typed-native-takeover-state-required')
    if value['phase'] not in ('prepared','stopping','active','releasing','released','cleaned'):raise ValueError('native-recovery-phase-required')
    path=Path(value['directory'])
    if path.parent!=BASE or not re.fullmatch(r'activation-[0-9a-f]{16}',path.name):raise ValueError('owned-native-activation-required')
    private_directory(path)
    if not isinstance(value['authority'],dict) or set(value['authority'])!={'context','bootId'}:raise ValueError('native-authority-fields-required')
    if not re.fullmatch(r'[0-9a-f]{64}',value['authority']['context']) or value['authority']['bootId']!=BOOT.read_text().strip():
        raise ValueError('current-native-authority-required')
    if type(value['vt']) is not int or not 1<=value['vt']<=12 or value['vt']==8:raise ValueError('original-native-vt-required')
    if value['uiUnit'] is not None and not re.fullmatch(r'steve-wifi-ui-[0-9a-f]{16}-[0-9]{1,4}',value['uiUnit']):
        raise ValueError('owned-native-ui-unit-required')
    if not isinstance(value['displayFiles'],dict) or not set(value['displayFiles'])<=set(XPATHS):
        raise ValueError('owned-native-display-paths-required')
    return value

def check_claim(value):
    private_directory(BASE)
    info=GUARD.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700 or [info.st_dev,info.st_ino]!=value['guard']:
        raise ValueError('native-display-claim-no-longer-owned')
    if json.loads(root_file(AUTHORITY,4096,private=True))!=value['authority']:raise ValueError('native-display-authority-no-longer-owned')

def current_xorgs():
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():continue
        try:
            if (path/'comm').read_text().strip()=='Xorg' and belongs((path/'cgroup').read_text()):return True
        except OSError:pass
    return False

def stop_ui(unit):
    if unit is None:return
    if not re.fullmatch(r'steve-wifi-ui-[0-9a-f]{16}-[0-9]{1,4}',unit):raise ValueError('owned-native-ui-unit-required')
    subprocess.run(['/usr/bin/systemctl','stop',unit],capture_output=True,timeout=30)
    status=subprocess.run(['/usr/bin/systemctl','show',unit,'--property=LoadState','--property=ActiveState'],capture_output=True,text=True,timeout=10)
    values=dict(line.split('=',1) for line in status.stdout.splitlines() if '=' in line)
    if values.get('LoadState')=='not-found':return
    if status.returncode or values.get('ActiveState') not in ('inactive','failed'):
        raise ValueError('native-controller-processes-not-confirmed-stopped')

def cleanup_display(value):
    if current_xorgs():raise ValueError('native-xorg-still-running')
    for name,inode in value['displayFiles'].items():
        path=Path(name)
        if not path.exists() and not path.is_symlink():continue
        info=path.lstat()
        if info.st_uid!=0 or [info.st_dev,info.st_ino]!=inode:raise ValueError('native-display-entry-changed')
        if (name.endswith('X91') and not stat.S_ISSOCK(info.st_mode)) or (name.endswith('-lock') and not stat.S_ISREG(info.st_mode)):
            raise ValueError('native-display-entry-type-changed')
        path.unlink()

def partial_claim(value):
    if GUARD.exists() or GUARD.is_symlink():
        info=GUARD.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700 or [info.st_dev,info.st_ino]!=value['guard']:
            raise ValueError('native-display-claim-no-longer-owned')
    if AUTHORITY.exists() or AUTHORITY.is_symlink():
        if json.loads(root_file(AUTHORITY,4096,private=True))!=value['authority']:
            raise ValueError('native-display-authority-no-longer-owned')

def recover(manager_factory=None):
    if not CURRENT.exists():return {'recoveryNeeded':False}
    value=read_current()
    if value['phase']=='cleaned':return {'recoveryNeeded':False}
    if value['guard'] is None:
        if value['phase']!='prepared':raise ValueError('missing-native-display-claim')
        value['phase']='cleaned';atomic(CURRENT,value)
        return {'recoveryNeeded':False,'displayTakeoverNeverStarted':True}
    prepared=not value['takeover'];restored=False;rollback=False;secrets_removed=True
    if value['phase']=='released':
        if GUARD.exists() or AUTHORITY.exists():raise ValueError('another-display-owner-present-after-release')
    else:
        if prepared or value['phase']=='releasing':partial_claim(value)
        else:check_claim(value)
        stop_ui(value['uiUnit'])
        quiesce_roles('/'+UNIT);cleanup_display(value)
        if not prepared:
            try:vt_restore(value['vt']);restored=True
            except (OSError,ValueError):pass
        value['phase']='releasing';atomic(CURRENT,value)
        if AUTHORITY.exists():AUTHORITY.unlink()
        if GUARD.exists():GUARD.rmdir()
        value['phase']='released';atomic(CURRENT,value)
    if value['page'] is not None:
        from page_session import remove_secrets
        if not isinstance(value['page'],dict) or set(value['page'])!={'path','inode'}:secrets_removed=False
        else:
            try:remove_secrets(value['page']['path'],value['page']['inode'])
            except (OSError,ValueError):secrets_removed=False
    if not prepared:
        service('start','frameos.service')
        if service('is-active','frameos.service')!='active':raise RuntimeError('slideshow-recovery-not-confirmed')
        service('restart','steve-display-schedule.service')
    try:
        if value['pending'] is not None and manager_factory is not None:
            manager=manager_factory();record=AttemptRecord.parse(value['pending'])
            attempt=record.resume(manager);attempt.cancel();rollback=True
    except Exception:pass # Photos are already restored; the finite NM checkpoint remains the authority.
    value['phase']='cleaned';atomic(CURRENT,value)
    return {'recoveryNeeded':True,'slideshowRecovered':not prepared,'originalVTRestored':restored,'pendingRollbackConfirmed':rollback,'pageSecretsRemoved':secrets_removed}

class DisplayClaim:
    def __init__(self):
        if os.geteuid()!=0 or not belongs(Path('/proc/self/cgroup').read_text()):raise ValueError('fixed-root-native-session-required')
        BASE.mkdir(mode=0o700,exist_ok=True);private_directory(BASE)
        self.value=None
    def begin(self,manager_factory=None):
        recover(manager_factory)
        if GUARD.exists() or GUARD.is_symlink() or AUTHORITY.exists() or AUTHORITY.is_symlink():
            raise ValueError('existing-display-authority-refused')
        if service('is-active','frameos.service')!='active':raise ValueError('active-slideshow-required')
        status=json.loads(root_file(DISPLAY_STATUS,16384))
        if not can_open(status):raise ValueError('wake-display-before-native-session')
        context=status.get('touchWakeContext');boot=status.get('bootId')
        if not isinstance(context,str) or not re.fullmatch(r'[0-9a-f]{64}',context) or boot!=BOOT.read_text().strip():
            raise ValueError('trusted-native-display-context-required')
        path=BASE/('activation-'+secrets.token_hex(8));path.mkdir(mode=0o700)
        self.value={'schema':1,'phase':'prepared','directory':str(path),'authority':{'context':context,'bootId':boot},
            'guard':None,'vt':vt_current(),'uiUnit':None,'displayFiles':{},'page':None,'pending':None,'takeover':False}
        self.save()
        guard=path/'display-guard';guard.mkdir(mode=0o700);guard.chmod(0o700)
        info=guard.stat();self.value['guard']=[info.st_dev,info.st_ino];self.save()
        publish_claim(guard,GUARD)
        authority=path/'display-authority.json';atomic(authority,self.value['authority'])
        publish_claim(authority,AUTHORITY)
        self.value['phase']='stopping';self.value['takeover']=True;self.save()
        service('stop','frameos.service');self.value['phase']='active';self.save()
        return path
    def save(self):atomic(CURRENT,self.value)
    def held(self):
        try:
            check_claim(self.value)
            status=json.loads(root_file(DISPLAY_STATUS,16384))
            if status.get('applied') is True and status.get('screenAwake') is False:return False
            return service('show','frameos.service','--property=ActiveState','--value')!='active'
        except Exception:return False
    def register_page(self,path,inode):
        self.value['page']={'path':str(path),'inode':list(inode)};self.save()
    def record_display(self):
        entries={}
        for name in XPATHS:
            path=Path(name)
            if path.exists():
                info=path.lstat()
                if info.st_uid!=0:raise ValueError('root-native-display-entry-required')
                entries[name]=[info.st_dev,info.st_ino]
        if XPATHS[0] not in entries:raise ValueError('native-display-socket-required')
        self.value['displayFiles']=entries;self.save()

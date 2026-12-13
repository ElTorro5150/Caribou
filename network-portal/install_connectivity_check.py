"""Owner-authenticated, one-file Debian connectivity-check configuration.

No package install, service restart, profile editing, connection activation,
checkpoint creation or passwords. Independent recovery removes only our bytes.
"""
import argparse,ctypes,json,os,re,stat,tempfile,time
from pathlib import Path

TARGET=Path('/etc/NetworkManager/conf.d/90-steve-portal-connectivity.conf')
STATE=Path('/var/lib/steve-connectivity-check-v1')
JOURNAL=STATE/'operation.json'
STATUS=Path('/run/steve-connectivity-check-v1-status.json')
CONFIG=b'[connectivity]\nuri=http://network-test.debian.org/nm\n'
URI='http://network-test.debian.org/nm'
NM='org.freedesktop.NetworkManager'
ROOT='/org/freedesktop/NetworkManager'

def trusted_directory(path):
    for item in (path,*path.parents):
        value=item.lstat()
        if not stat.S_ISDIR(value.st_mode) or value.st_uid!=0 or value.st_mode&0o022:
            raise ValueError('trusted-root-directory-required')

def read(path,limit=16384):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>limit:
            raise ValueError('bounded-root-file-required')
        data=stream.read(limit+1)
        if len(data)!=info.st_size:raise ValueError('root-file-changed')
        return data

def atomic(path,value,mode=0o600):
    fd,name=tempfile.mkstemp(prefix='.connectivity-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(value,stream);stream.flush();os.fchmod(stream.fileno(),mode);os.fsync(stream.fileno())
        os.replace(name,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:Path(name).unlink(missing_ok=True)

def create_config():
    fd,name=tempfile.mkstemp(prefix='.steve-connectivity-',dir=TARGET.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(CONFIG);stream.flush();os.fchmod(stream.fileno(),0o644);os.fsync(stream.fileno())
        library=ctypes.CDLL(None,use_errno=True)
        if library.renameat2(-100,os.fsencode(name),-100,os.fsencode(TARGET),1)!=0:
            raise OSError(ctypes.get_errno(),'exclusive-connectivity-file-publication-refused')
        fd=os.open(TARGET.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:Path(name).unlink(missing_ok=True)

class Manager:
    def __init__(self):
        from gi.repository import Gio,GLib
        self.Gio,self.GLib=Gio,GLib;self.bus=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
        self.destination=self.owner()
    def owner(self):
        return self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',
            self.GLib.Variant('(s)',(NM,)),None,self.Gio.DBusCallFlags.NO_AUTO_START,3000,None).unpack()[0]
    def get(self,path,interface,name):
        return self.bus.call_sync(self.destination,path,'org.freedesktop.DBus.Properties','Get',
            self.GLib.Variant('(ss)',(interface,name)),None,self.Gio.DBusCallFlags.NO_AUTO_START,3000,None).unpack()[0]
    def call(self,name,signature,values,timeout=3000):
        if name not in ('GetDevices','Reload','CheckConnectivity'):raise ValueError('fixed-connectivity-method-required')
        return self.bus.call_sync(self.destination,ROOT,NM,name,self.GLib.Variant(signature,values),None,
            self.Gio.DBusCallFlags.NO_AUTO_START,timeout,None).unpack()
    def snapshot(self):
        if self.owner()!=self.destination:raise ValueError('network-manager-owner-changed')
        result={}
        for path in self.call('GetDevices','()',())[0]:
            if not re.fullmatch(re.escape(ROOT+'/Devices/')+r'[0-9]{1,12}',path):raise ValueError('fixed-device-object-required')
            name=self.get(path,NM+'.Device','Interface')
            if name in ('wlan0','eth0'):
                result[name]=[self.get(path,NM+'.Device','State'),self.get(path,NM+'.Device','ActiveConnection')]
        if 'wlan0' not in result or result['wlan0'][0]!=100:raise ValueError('working-wifi-required-before-connectivity-update')
        return result
    def reload(self):self.call('Reload','(u)',(1,)) # Configuration only. No daemon restart or connection reload.
    def checks(self):
        return {'available':self.get(ROOT,NM,'ConnectivityCheckAvailable'),
                'enabled':self.get(ROOT,NM,'ConnectivityCheckEnabled'),
                'uri':self.get(ROOT,NM,'ConnectivityCheckUri')}
    def wifi_states(self):
        device=self.call('GetDevices','()',())[0]
        for path in device:
            if self.get(path,NM+'.Device','Interface')=='wlan0':
                return [self.get(path,NM+'.Device','Ip4Connectivity'),self.get(path,NM+'.Device','Ip6Connectivity')]
        return []

def recover(manager,*,restore=False):
    if not JOURNAL.exists():return
    trusted_directory(STATE)
    if stat.S_IMODE(STATE.stat().st_mode)!=0o700:raise ValueError('private-connectivity-journal-required')
    value=json.loads(read(JOURNAL))
    if value.get('schema')!=1 or value.get('phase') not in ('prepared','file-created','committed','restored'):
        raise ValueError('reviewed-connectivity-journal-required')
    if value['phase']=='restored' or (value['phase']=='committed' and not restore):return
    if TARGET.exists() or TARGET.is_symlink():
        if read(TARGET)!=CONFIG:raise ValueError('changed-connectivity-file-not-removed')
        TARGET.unlink()
    (manager or Manager()).reload()
    value['phase']='restored';atomic(JOURNAL,value)
    atomic(STATUS,{'state':'owned-connectivity-file-restored','daemonRestarted':False},0o644)

def install(manager):
    trusted_directory(TARGET.parent);trusted_directory(STATE.parent);trusted_directory(STATUS.parent)
    if STATE.exists() or STATE.is_symlink() or TARGET.exists() or TARGET.is_symlink():
        raise ValueError('existing-connectivity-state-refused')
    if manager.get(ROOT,NM,'Version')!='1.42.4':raise ValueError('reviewed-network-manager-version-required')
    before=manager.snapshot();baseline=manager.checks()
    if baseline!={'available':False,'enabled':False,'uri':''}:raise ValueError('expected-unconfigured-checks-required')
    STATE.mkdir(mode=0o700);STATE.chmod(0o700)
    journal={'schema':1,'phase':'prepared','initialChecks':baseline}
    atomic(JOURNAL,journal)
    try:
        create_config()
        journal['phase']='file-created';atomic(JOURNAL,journal)
        if read(TARGET)!=CONFIG:raise ValueError('connectivity-file-readback-failed')
        manager.reload()
        deadline=time.monotonic()+3
        while manager.checks()!={'available':True,'enabled':True,'uri':URI}:
            if time.monotonic()>=deadline:raise ValueError('connectivity-check-configuration-not-active')
            time.sleep(.1)
        if manager.snapshot()!=before:raise ValueError('active-network-state-changed-during-review')
        check_complete=True
        try:manager.call('CheckConnectivity','()',(),25000)
        except Exception:check_complete=False
        if manager.snapshot()!=before:raise ValueError('active-network-state-changed-after-check')
        states=manager.wifi_states()
        if len(states)!=2 or any(type(item) is not int or item not in range(5) for item in states):
            raise ValueError('typed-wifi-connectivity-states-required')
        result={'state':'debian-connectivity-check-enabled-active-connections-preserved',
                'available':True,'enabled':True,'wifiConnectivity':states,
                'checkCompleted':check_complete,'daemonRestarted':False,'connectionActivated':False}
        atomic(STATUS,result,0o644)
        journal['phase']='committed';atomic(JOURNAL,journal)
        print('PASS: Debian connectivity checks enabled; active connections preserved; no networking restart',flush=True)
    except BaseException:
        recover(manager)
        raise

def main():
    if os.geteuid()!=0:raise PermissionError('owner-terminal-root-required')
    os.umask(0o077)
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('install','recover','restore'));args=parser.parse_args()
    if args.action=='install':install(Manager())
    else:recover(None,restore=args.action=='restore')

if __name__=='__main__':
    try:main()
    except Exception:
        print('STOP: connectivity setup needs private review; no networking restart requested',flush=True)
        raise SystemExit(1) from None

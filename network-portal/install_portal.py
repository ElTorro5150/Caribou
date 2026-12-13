"""Pinned additive portal installation; owner-terminal authentication only.

No operation occurs on import. The delivery builder pins the public ZIP and
source constants in a new copy of this file. No package, networking, display,
boot, owner setting, or existing service file is replaced.
"""
import argparse,ctypes,hashlib,json,os,re,stat,subprocess,sys,tempfile,zipfile
from pathlib import Path

PAYLOAD_SHA256=''
SOURCE=''
STATE=Path('/var/lib/steve-portal-install-v1')
CODE='usr/local/libexec/steve-network-portal'
PORTAL=('renderer.py','browser_policy.py','proxy_transport.py','browser_bridge.py',
 'display_sandbox.py','display_exec.py','physical_guard.py','physical_probe.py',
 'controller_lease.py','selected_session.py','kernel_addresses.py','wifi_dns.py',
 'broker_server.py','broker_main.py','broker_entry.py','stable_manager.py',
 'handoff_state.py','native_controller.py','page_session.py','session_display.py',
 'session_supervisor.py','portal_flow.py')
PILOT=('network_transaction.py','idle_timer.py','display_ready.py')
RECOVERY=('chooser.py','recovery_network.py','reset_client.py')
MODULES=PORTAL+PILOT+RECOVERY
UNITDIR='etc/systemd/system/'
TARGETS={**{'code/'+name:CODE+'/'+name for name in (*MODULES,'renderer-files.json')},
 'units/broker.service':UNITDIR+'steve-portal-broker.service',
 'units/broker.socket':UNITDIR+'steve-portal-broker.socket',
 'units/portal.conf':UNITDIR+'steve-wifi-session.service.d/zz-steve-portal.conf',
 'configuration/connectivity.conf':'usr/lib/NetworkManager/conf.d/20-steve-portal-connectivity.conf'}
MARKER=b'steve-public-signin-v1\n'

def digest(data):return hashlib.sha256(data).hexdigest()
def read(path,maximum=2*1024**2,mode=None):
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(descriptor,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>maximum or (mode is not None and stat.S_IMODE(info.st_mode)!=mode):
            raise ValueError('bounded-root-owned-install-file-required')
        data=stream.read(maximum+1)
        if len(data)!=info.st_size:raise ValueError('installation-file-changed')
        return data
def trusted(path):
    for item in (path,*path.parents):
        info=item.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-root-install-parent-required')
def sync(path):
    descriptor=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)
def write(path,data,mode=0o600):
    descriptor,name=tempfile.mkstemp(prefix='.steve-portal-stage-',dir=path.parent)
    try:
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(data);os.fchmod(stream.fileno(),mode);os.fsync(stream.fileno())
        library=ctypes.CDLL(None,use_errno=True)
        if library.renameat2(-100,os.fsencode(name),-100,os.fsencode(path),1)!=0:
            raise OSError(ctypes.get_errno(),'exclusive-portal-file-publication-refused')
        sync(path.parent)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass
def journal(state,value):
    temporary=state/'journal.next'
    if temporary.exists():
        read(temporary,65536,0o600);temporary.unlink()
    write(temporary,json.dumps(value,sort_keys=True).encode());os.replace(temporary,state/'journal.json');sync(state)
def call(*args):
    result=subprocess.run(list(args),capture_output=True,text=True,timeout=45)
    if result.returncode:raise RuntimeError('portal-install-operation-failed')
    return result.stdout.strip()
def inactive(unit):
    return call('/usr/bin/systemctl','show',unit,'--property=ActiveState','--value') in ('inactive','failed')
def payload(path,sha,source):
    data=read(path,4*1024**2,0o600)
    if not re.fullmatch(r'[0-9a-f]{64}',sha) or digest(data)!=sha:raise ValueError('exact-public-payload-required')
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)) or set(names)!=set(TARGETS)|{'manifest.json'}:raise ValueError('exact-portal-file-inventory-required')
        if any(info.file_size>131072 or info.compress_size>131072 for info in archive.infolist()):raise ValueError('bounded-portal-archive-required')
        manifest=json.loads(archive.read('manifest.json'))
        if not isinstance(manifest,dict) or set(manifest)!={'schema','source','files'} or manifest['schema']!=1 or manifest['source']!=source or not re.fullmatch(r'[0-9a-f]{40}',source):raise ValueError('exact-source-manifest-required')
        if not isinstance(manifest['files'],dict) or set(manifest['files'])!=set(TARGETS):raise ValueError('exact-portal-manifest-inventory-required')
        files={name:archive.read(name) for name in TARGETS}
    if any(digest(data)!=manifest['files'][name] for name,data in files.items()):raise ValueError('portal-source-correspondence-failed')
    if files['configuration/connectivity.conf']!=b'[connectivity]\nuri=http://network-test.debian.org/nm\n':raise ValueError('exact-debian-connectivity-default-required')
    for name in MODULES:compile(files['code/'+name],name,'exec')
    renderer=json.loads(files['code/renderer-files.json']);render_names=('renderer.py','browser_policy.py','proxy_transport.py','browser_bridge.py')
    if renderer!={'schema':1,'source':source,'files':{name:digest(files['code/'+name]) for name in render_names}}:raise ValueError('exact-renderer-subset-manifest-required')
    return manifest,files

class Transaction:
    """Root regular-file transaction; callbacks allow public fixture testing."""
    def __init__(self,root=Path('/'),state=STATE):self.root,self.state=Path(root),Path(state)
    def target(self,name):return self.root/TARGETS[name]
    def current(self):
        trusted(self.state)
        if stat.S_IMODE(self.state.stat().st_mode)!=0o700:raise ValueError('private-installer-state-required')
        value=json.loads(read(self.state/'journal.json',65536,0o600))
        if not isinstance(value,dict) or set(value)!={'schema','phase','source','files','directories'} or value['schema']!=1 or value['phase'] not in ('prepared','installing','committed','rolled-back') or not isinstance(value['files'],dict) or set(value['files'])!=set(TARGETS):raise ValueError('exact-installer-journal-required')
        if not isinstance(value['source'],str) or not re.fullmatch(r'[0-9a-f]{40}',value['source']) or any(not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha) for sha in value['files'].values()):raise ValueError('pinned-installer-journal-required')
        if not isinstance(value['directories'],list) or any(not isinstance(name,str) or Path(name).is_absolute() or '..' in Path(name).parts or not any(Path(target).is_relative_to(name) for target in TARGETS.values()) for name in value['directories']):raise ValueError('fixed-installer-directories-required')
        return value
    def prepare(self,manifest,files):
        if os.geteuid()!=0:raise PermissionError('root-installer-required')
        trusted(self.root);trusted(self.state.parent)
        if (self.root/CODE).exists() or (self.root/CODE).is_symlink():raise ValueError('fresh-portal-code-directory-required')
        for name in TARGETS:
            path=self.target(name)
            if path.exists() or path.is_symlink():raise ValueError('preexisting-portal-target-refused')
            parent=path.parent
            while not parent.exists():
                if parent.is_symlink():raise ValueError('symlink-install-parent-refused')
                parent=parent.parent
            trusted(parent)
        self.state.mkdir(mode=0o700);self.state.chmod(0o700)
        value={'schema':1,'phase':'prepared','source':manifest['source'],'files':manifest['files'],'directories':[]}
        journal(self.state,value)
        for name,data in files.items():
            if digest(data)!=value['files'][name]:raise ValueError('prepared-payload-changed')
        return value
    def install(self,manifest,files,validate=lambda:None,reload=lambda:None,checkpoint=lambda name:None,retain=lambda:None,post_reload=lambda:None):
        value=self.prepare(manifest,files)
        try:
            value['phase']='installing';journal(self.state,value)
            # Code and broker units precede the single optional Wi-Fi drop-in.
            for name in sorted(TARGETS,key=lambda name:(name=='units/portal.conf',name)):
                path=self.target(name);missing=[];parent=path.parent
                while not parent.exists():missing.append(parent);parent=parent.parent
                for directory in reversed(missing):
                    relative=str(directory.relative_to(self.root))
                    if relative not in value['directories']:value['directories'].append(relative);journal(self.state,value)
                    directory.mkdir(mode=0o755);directory.chmod(0o755);sync(directory.parent)
                trusted(path.parent)
                write(path,files[name],0o644)
                if read(path,131072,0o644)!=files[name]:raise ValueError('installed-file-readback-failed')
                checkpoint(name)
            validate();reload();post_reload();retain()
            write(self.state/'installed',MARKER)
            value['phase']='committed';journal(self.state,value)
            return value
        except BaseException:
            self.recover(force=True,reload=reload);raise
    def recover(self,force=False,reload=lambda:None):
        if not self.state.exists():return
        value=self.current()
        if value['phase']=='rolled-back' or (value['phase']=='committed' and not force):return
        marker=self.state/'installed'
        if marker.exists() or marker.is_symlink():
            if read(marker,128,0o600)!=MARKER:raise ValueError('changed-install-marker-refused')
            marker.unlink();sync(self.state)
        changed=False
        for name in sorted(TARGETS,key=lambda name:(name!='units/portal.conf',name)):
            path=self.target(name)
            if not path.exists() and not path.is_symlink():continue
            trusted(path.parent)
            if digest(read(path,131072,0o644))!=value['files'][name]:changed=True;continue
            path.unlink();sync(path.parent)
        for relative in reversed(value['directories']):
            path=self.root/relative
            try:trusted(path);path.rmdir();sync(path.parent)
            except FileNotFoundError:pass
            except OSError:pass
        reload()
        if changed:raise ValueError('rollback-retained-changed-portal-files')
        value['phase']='rolled-back';journal(self.state,value)

def dependencies():
    if os.uname().machine!='aarch64' or os.uname().release!='4.9.191-steve-portal-candidate':raise ValueError('accepted-appliance-kernel-required')
    if 'Sat Oct 31 14:48:40 UTC 2026' not in Path('/proc/version').read_text():raise ValueError('accepted-procfs-kernel-build-required')
    if not inactive('steve-wifi-session.service') or not inactive('steve-network-reset.service'):raise ValueError('close-native-network-session-before-install')
    for name in ('/run/steve-wifi-display','/run/steve-network-recovery-display.json','/run/steve-wifi-portal-session'):
        if Path(name).exists() or Path(name).is_symlink():raise ValueError('existing-display-session-refused')
    if not Path('/run/steve-provisioned').is_file():raise ValueError('completed-private-firstboot-required')
    if call('/usr/bin/systemctl','is-active','frameos.service')!='active':raise ValueError('working-slideshow-required')
    if call('/usr/bin/systemctl','is-active','NetworkManager.service')!='active':raise ValueError('working-network-manager-required')
    for name in ('/usr/bin/bwrap','/usr/bin/xauth','/usr/lib/xorg/Xorg','/etc/NetworkManager/system-connections'):
        if not Path(name).exists():raise ValueError('existing-portal-dependency-required')
    for unit in ('steve-portal-broker.service','steve-portal-broker.socket'):
        if call('/usr/bin/systemctl','show',unit,'--property=LoadState','--value')!='not-found':raise ValueError('preexisting-broker-unit-refused')

def validate_installed():
    sys.path.insert(0,'/'+CODE)
    import page_session
    import gi,dns
    gi.require_version('Gtk','3.0');gi.require_version('WebKit2','4.1')
    from gi.repository import Gtk,WebKit2
    from physical_probe import account
    from stable_manager import StableManager
    from selected_session import NM,ROOT
    page_session.admitted_code();page_session.display.hardware_nodes()
    for name,sha in page_session.DISPLAY_HASHES.items():
        if digest(read(Path(name),16*1024**2))!=sha:raise ValueError('accepted-display-component-changed')
    users=[account(name) for name in ('steve-portal','steve-portal-display','steve-portal-broker')]
    if len({user.pw_uid for user in users})!=3 or any(user.pw_uid==65534 for user in users):raise ValueError('separate-portal-roles-required')
    manager=StableManager()
    if manager.property(ROOT,NM,'ConnectivityCheckAvailable') is not True or manager.property(ROOT,NM,'ConnectivityCheckEnabled') is not True or not manager.property(ROOT,NM,'ConnectivityCheckUri'):raise ValueError('enabled-native-connectivity-required')
    result=subprocess.run(['/usr/bin/systemd-analyze','verify','/etc/systemd/system/steve-wifi-session.service','/etc/systemd/system/steve-portal-broker.service','/etc/systemd/system/steve-portal-broker.socket'],capture_output=True,timeout=45)
    output=(result.stdout+result.stderr)[:65536]
    write(STATE/'unit-review.log',output)
    if result.returncode or b'cycle' in output.lower():raise ValueError('actual-service-graph-review-failed')

def verify_effective():
    def prop(name):return call('/usr/bin/systemctl','show','steve-wifi-session.service','--property='+name,'--value')
    for name,action in (('ExecStart','run'),('ExecStopPost','recover')):
        arguments=re.findall(r'argv\[\]=([^;]+);',prop(name))
        if [value.strip() for value in arguments]!=['/usr/bin/python3 -I -B /usr/local/libexec/steve-network-portal/session_supervisor.py '+action]:
            raise ValueError('effective-portal-command-review-failed')
    if prop('RuntimeDirectory') or prop('PrivateMounts')!='yes' or prop('NoNewPrivileges')!='yes':raise ValueError('effective-portal-isolation-review-failed')
    if 'steve-firstboot.service' not in prop('Requires').split() or 'steve-firstboot.service' not in prop('After').split() or '/run/steve-provisioned' not in prop('ExecStartPre'):raise ValueError('existing-firstboot-guards-required')
    if 'steve-portal-broker.socket' not in prop('Wants').split() or 'steve-portal-broker.socket' not in prop('After').split():raise ValueError('socket-activation-order-required')
    if not inactive('steve-wifi-session.service') or not inactive('steve-portal-broker.service') or not inactive('steve-portal-broker.socket'):raise ValueError('nonactivating-portal-install-required')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('install','recover','restore'));args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('owner-terminal-root-required')
    os.umask(0o077);transaction=Transaction()
    reload=lambda:call('/usr/bin/systemctl','daemon-reload')
    if args.action!='install':
        if not inactive('steve-wifi-session.service') or not inactive('steve-portal-broker.service'):raise ValueError('close-network-session-before-restore')
        transaction.recover(force=args.action=='restore',reload=reload);return
    dependencies();manifest,files=payload(Path(__file__).resolve().parent/'payload.zip',PAYLOAD_SHA256,SOURCE)
    try:
        call('/usr/bin/getent','passwd','steve-portal-broker')
    except RuntimeError:
        call('/usr/sbin/useradd','--system','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','--user-group','steve-portal-broker')
    def retain():
        # Recovery material contains only this public installer and public ZIP.
        write(STATE/'installer.py',read(Path(__file__).resolve(),131072),0o700)
        write(STATE/'payload.zip',read(Path(__file__).resolve().parent/'payload.zip',4*1024**2,0o600))
    transaction.install(manifest,files,validate=validate_installed,reload=reload,retain=retain,post_reload=verify_effective)
    print('PASS: public Wi-Fi sign-in installed; existing connections and slideshow preserved; no network or display activated')

if __name__=='__main__':
    try:main()
    except Exception:
        print('STOP: portal installation needs review; previous files and private owner state retained',flush=True)
        raise SystemExit(1) from None

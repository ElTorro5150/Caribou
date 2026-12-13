"""Native chooser -> separate browser -> native chooser, with owned recovery.

No service, network connection or display operation starts on import.
"""
import argparse,ctypes,hashlib,json,os,secrets,signal,stat,subprocess,sys,time,math,pwd
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import page_session
import session_display as display
from physical_guard import atomic,root_file,quiesce_roles
from physical_probe import terminate,account,write
from stable_manager import StableManager
from handoff_state import HandoffStore,AttemptRecord,BOOT
from selected_session import NM,ROOT

CODE=Path(__file__).resolve().parent
CONTROL=Path('/run/steve-portal-control.sock')
HANDOFF_EXIT=42
INSTALL_MARKER=Path('/var/lib/steve-portal-install-v1/installed')
MENU_ENTRY=Path('/run/steve-wifi-button/entry.json')

def consume_menu_entry(*,path=MENU_ENTRY,expected_uid=None,boot=None,now=None):
    if not path.exists() and not path.is_symlink():return 'wifi'
    uid=pwd.getpwnam('sonic').pw_uid if expected_uid is None else expected_uid
    parent=path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=uid or stat.S_IMODE(parent.st_mode)!=0o700:raise ValueError('private-local-entry-required')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=uid or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>512:raise ValueError('fixed-local-entry-required')
        value=json.loads(stream.read(513))
    if not isinstance(value,dict) or set(value)!={'action','boot','created'} or value['action'] not in ('wifi','upload') or type(value['created']) not in (int,float) or not math.isfinite(value['created']):raise ValueError('typed-local-entry-required')
    current=path.lstat()
    if (current.st_dev,current.st_ino,current.st_mtime_ns,current.st_size)!=(info.st_dev,info.st_ino,info.st_mtime_ns,info.st_size):raise ValueError('local-entry-changed')
    path.unlink()
    boot=BOOT.read_text().strip() if boot is None else boot
    now=time.monotonic() if now is None else now
    if value['boot']!=boot or not 0<=now-value['created']<=30:return 'wifi'
    return value['action']

def root_admission(*,running):
    if os.geteuid()!=0:raise ValueError('root-native-supervisor-required')
    if running and (ctypes.CDLL(None,use_errno=True).prctl(39,0,0,0,0)!=1 or not display.belongs(Path('/proc/self/cgroup').read_text())):
        raise ValueError('fixed-no-new-privileges-wifi-session-required')
    if running:page_session.private_mount_namespace()
    if running and root_file(INSTALL_MARKER,128,private=True)!=b'steve-public-signin-v1\n':
        raise ValueError('completed-portal-installation-required')
    if os.uname().machine!='aarch64' or os.uname().release!='4.9.191-steve-portal-candidate':
        raise ValueError('accepted-appliance-kernel-required')
    page_session.admitted_code()
    for name,digest in page_session.DISPLAY_HASHES.items():
        if hashlib.sha256(root_file(Path(name),16*1024**2)).hexdigest()!=digest:raise ValueError('accepted-display-binary-changed')
    page_session.display.hardware_nodes()
    users=[account(name) for name in ('steve-portal','steve-portal-display','steve-portal-broker')]
    if len({user.pw_uid for user in users})!=3 or any(user.pw_uid==65534 for user in users):
        raise ValueError('separate-fixed-portal-identities-required')
    info=CONTROL.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('root-activated-broker-socket-required')
    # NetworkManager may be absent precisely when the owner needs Reset.
    # The native chooser tolerates its absence. Obtain a pinned manager only
    # after an authenticated explicit sign-in handoff, never before showing it.
    return None

def process_start(pid):
    return Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[19]

def controller_arguments(unit,folder,auth,remaining,*,start_upload=False):
    properties=['User=root','Group=root','UMask=0077','NoNewPrivileges=yes','CapabilityBoundingSet=','AmbientCapabilities=',
        'ProtectSystem=strict','ProtectHome=yes','PrivateTmp=yes','PrivateDevices=yes',
        'ProtectKernelTunables=yes','ProtectKernelModules=yes','ProtectControlGroups=yes','RestrictSUIDSGID=yes',
        'RestrictAddressFamilies=AF_UNIX','InaccessiblePaths=/srv /mnt /home /root',
        'CacheDirectory=steve-wifi-controller','CacheDirectoryMode=0700',
        'ReadWritePaths='+str(folder),'BindReadOnlyPaths=/tmp/.X11-unix',
        'RuntimeMaxSec='+str(max(1,min(1740,int(remaining)))),'TimeoutStopSec=10','TasksMax=96','MemoryMax=512M',
        'StandardOutput=null','StandardError=null']
    args=['/usr/bin/systemd-run','--quiet','--wait','--unit='+unit]
    for value in properties:args+=['--property',value]
    for value in ['DISPLAY=:91','XAUTHORITY='+str(auth),'GDK_BACKEND=x11','HOME=/nonexistent',
                  'XDG_CACHE_HOME=/var/cache/steve-wifi-controller','LIBGL_ALWAYS_SOFTWARE=1','WEBKIT_DISABLE_DMABUF_RENDERER=1']:
        args+=['--setenv='+value]
    return args+['/usr/bin/python3','-I','-B','-u',str(CODE/'chooser.py'),
                 '--enable-connections','--portal-session-directory',str(folder)]+(['--start-upload'] if start_upload else [])

class Supervisor:
    def __init__(self,claim,manager,*,clock=time.monotonic,page=page_session.run,entry='wifi'):
        if entry not in ('wifi','upload'):raise ValueError('fixed-entry-required')
        self.entry=entry
        self.claim,self.manager,self.clock,self.page=claim,manager,clock,page
        self.deadline=clock()+1740;self.counter=0;self.xserver=None;self.client=None;self.log=None
        self.runtime=None;self.parent_start=process_start(os.getpid())
    def stop_native(self):
        unit=self.claim.value['uiUnit']
        display.stop_ui(unit)
        try:terminate(self.client)
        finally:
            terminate(self.xserver)
            self.client=self.xserver=None
            if self.log is not None:
                write(self.runtime/'xserver.log',self.log.finish(),0o600);self.log=None
        display.cleanup_display(self.claim.value)
        self.claim.value['displayFiles']={};self.claim.value['uiUnit']=None;self.claim.save()
    def show_native(self,resume):
        quiesce_roles('/'+display.UNIT)
        if not self.claim.held():raise ValueError('native-display-claim-ended')
        self.counter+=1
        if self.counter>9999 or self.clock()>=self.deadline:raise ValueError('native-session-deadline-ended')
        folder=Path(self.claim.value['directory'])/('ui-'+secrets.token_hex(8));folder.mkdir(mode=0o700);self.runtime=folder
        atomic(folder/'admission.json',{'schema':1,'ready':True,'boot':BOOT.read_text().strip(),'parentPid':os.getpid(),
            'parentStart':self.parent_start,'resume':asdict(resume) if resume is not None else None})
        auth=folder/'Xauthority';write(auth,b'',0o600)
        command=('add :91 MIT-MAGIC-COOKIE-1 '+secrets.token_hex(16)+'\n').encode()
        subprocess.run(['/usr/bin/xauth','-f',str(auth)],input=command,check=True,capture_output=True,timeout=5)
        auth.chmod(0o600)
        if any(Path(path).exists() or Path(path).is_symlink() for path in display.XPATHS):raise ValueError('native-display-already-present')
        try:
            self.xserver=subprocess.Popen(['/usr/lib/xorg/Xorg',':91','vt7','-nolisten','tcp','-auth',str(auth),
                '-config','/etc/X11/xorg.conf','-verbose','9'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
            self.log=page_session.BoundedCapture(self.xserver.stdout)
            deadline=min(self.clock()+15,self.deadline)
            while not Path(display.XPATHS[0]).exists():
                if not self.claim.held() or self.xserver.poll() is not None or self.clock()>=deadline:
                    raise ValueError('native-controller-display-unavailable')
                time.sleep(.1)
            self.claim.record_display()
            unit='steve-wifi-ui-'+Path(self.claim.value['directory']).name.removeprefix('activation-')+'-'+str(self.counter)
            self.claim.value['uiUnit']=unit;self.claim.save()
            self.client=subprocess.Popen(controller_arguments(unit,folder,auth,self.deadline-self.clock(),start_upload=self.entry=='upload' and self.counter==1),stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            while self.client.poll() is None:
                if not self.claim.held() or self.xserver.poll() is not None or self.clock()>=self.deadline:
                    raise ValueError('native-controller-lifetime-ended')
                time.sleep(.2)
            raw=display.service('show',unit,'--property=ExecMainStatus','--value')
            if raw not in ('0',str(HANDOFF_EXIT)):raise ValueError('native-controller-ended-unsuccessfully')
            record=None;store=None
            if raw==str(HANDOFF_EXIT):
                store=HandoffStore(folder);phase,record=store.read()
                if phase!='requested':raise ValueError('fresh-explicit-signin-request-required')
                if self.manager is None:self.manager=StableManager()
                record.validate(self.manager)
                self.claim.value['pending']=asdict(record);self.claim.save()
            return record,store
        finally:
            self.stop_native()
            auth.unlink(missing_ok=True)
    def run(self):
        resume=None
        while self.clock()<self.deadline:
            record,store=self.show_native(resume)
            if record is None:return
            # stop_native completed before the only possible page launch.
            if any(Path(path).exists() for path in display.XPATHS):raise ValueError('native-display-still-present-before-page')
            store.write(record,expected='requested')
            try:self.page(record,self.manager,held=self.claim.held,register_runtime=self.claim.register_page)
            except Exception:
                # A failed/expired page never confirms or keeps this connection.
                # The native return may still offer Cancel/Reset; expiry of its
                # typed record disables new mutations until the owner closes.
                pass
            quiesce_roles('/'+display.UNIT)
            try:store.write(record,expected='browser-open')
            except ValueError:pass # Native admission detects an expired record.
            resume=record

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('run','recover','preflight'));args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('owner-root-session-required')
    os.umask(0o077)
    if args.action=='recover':
        if not display.belongs(Path('/proc/self/cgroup').read_text()):
            active=display.service('show',display.UNIT,'--property=ActiveState','--value')
            if active not in ('inactive','failed'):raise ValueError('stop-the-native-session-before-manual-recovery')
        try:display.recover(StableManager)
        finally:subprocess.run(['/usr/bin/systemctl','stop','steve-portal-broker.service','steve-portal-broker.socket'],capture_output=True,timeout=30)
        return
    if args.action=='preflight':
        root_admission(running=False);print('PASS: portal supervisor dependency review; no display or network change');return
    manager=root_admission(running=True)
    entry=consume_menu_entry()
    claim=display.DisplayClaim();supervisor=None
    def interrupted(*_):raise InterruptedError('native-session-interrupted')
    for value in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(value,interrupted)
    try:
        claim.begin(StableManager);supervisor=Supervisor(claim,manager,entry=entry);supervisor.run()
    finally:
        try:
            if supervisor is not None:supervisor.stop_native()
        finally:
            try:display.recover(StableManager)
            finally:subprocess.run(['/usr/bin/systemctl','stop','steve-portal-broker.service','steve-portal-broker.socket'],capture_output=True,timeout=30)

if __name__=='__main__':
    try:main()
    except Exception:
        print('STOP: native Wi-Fi session ended; owned recovery requested',flush=True)
        raise SystemExit(1) from None

"""Root supervisor's isolated page worker. No startup, NM mutation or fallback.

Caller must have closed the trusted native display, hold the existing display
claim and keep this function inside the independently recovered Wi-Fi unit.
"""
import ctypes,hashlib,json,os,pwd,re,secrets,selectors,stat,subprocess,threading,time
from pathlib import Path
import display_sandbox as display
from physical_probe import account,browser_plan_for,display_evidence,terminate,write
from physical_guard import root_file,in_unit
from controller_lease import ControllerLease
from renderer import web_address
from selected_session import ROOT,NM

CODE=Path(__file__).resolve().parent
BROWSER_FILES={'renderer.py','browser_policy.py','proxy_transport.py','browser_bridge.py'}
DISPLAY_HASHES={
 '/usr/lib/xorg/Xorg':'d442078b8abfe240afd599d418cbecd4cb98eca5c9059d9129c23cdbb607bfc5',
 '/usr/lib/xorg/modules/drivers/fbdev_drv.so':'a525351f8157c7595e83ecfe32dd37b05b04818c18bd8d04bd7fcae2ac8415bd',
 '/usr/lib/xorg/modules/input/evdev_drv.so':'df20199b625a3bbba60b266d74766f620670fa0344339cd0d70b0c4b98ce28ec'}
CLIENT=b"import sys\nsys.path.insert(0,'/app')\nfrom browser_bridge import main\nraise SystemExit(main())\n"

class BoundedCapture:
    def __init__(self,stream,maximum=65536):
        self.stream,self.maximum=stream,maximum;self.data=bytearray();self.lock=threading.Lock()
        self.thread=threading.Thread(target=self.read,daemon=True);self.thread.start()
    def read(self):
        try:
            while True:
                data=os.read(self.stream.fileno(),16384)
                if not data:return
                with self.lock:
                    self.data.extend(data)
                    if len(self.data)>self.maximum:del self.data[:-self.maximum]
        except (OSError,ValueError):pass
    def finish(self):
        self.thread.join(5);self.stream.close()
        with self.lock:return bytes(self.data)

def admitted_code():
    for path in (CODE,*CODE.parents):
        info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-page-code-directory-required')
    value=json.loads(root_file(CODE/'renderer-files.json'))
    if not isinstance(value,dict) or set(value)!={'schema','source','files'} or type(value['schema']) is not int or value['schema']!=1 or not isinstance(value['source'],str) or not re.fullmatch(r'[0-9a-f]{40}',value['source']):
        raise ValueError('installed-renderer-manifest-required')
    if not isinstance(value['files'],dict) or set(value['files'])!=BROWSER_FILES:raise ValueError('exact-unprivileged-code-inventory-required')
    result={}
    for name,digest in value['files'].items():
        if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('pinned-renderer-digest-required')
        data=root_file(CODE/name,131072)
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('installed-renderer-changed')
        result[name]=data
    return result

def preflight(held):
    if os.geteuid()!=0 or ctypes.CDLL(None,use_errno=True).prctl(39,0,0,0,0)!=1:
        raise ValueError('root-page-supervisor-no-new-privileges-required')
    if not in_unit(Path('/proc/self/cgroup').read_text(),'steve-wifi-session.service'):raise ValueError('independently-recovered-native-session-required')
    if not callable(held) or held() is not True:raise ValueError('owned-native-display-claim-required')
    if Path('/tmp/.X11-unix/X91').exists() or Path('/tmp/.X91-lock').exists():raise ValueError('trusted-display-must-close-before-web-content')
    if os.uname().machine!='aarch64' or os.uname().release!='4.9.191-steve-portal-candidate':raise ValueError('accepted-appliance-runtime-required')
    for name,digest in DISPLAY_HASHES.items():
        if hashlib.sha256(root_file(Path(name),16*1024**2)).hexdigest()!=digest:raise ValueError('accepted-display-binary-changed')
    display.hardware_nodes()
    browser=account('steve-portal');server=account('steve-portal-display');broker=account('steve-portal-broker')
    if len({browser.pw_uid,server.pw_uid,broker.pw_uid})!=3:raise ValueError('three-separate-portal-roles-required')
    if Path('/proc/sys/kernel/overflowuid').read_text().strip()!='65534':raise ValueError('reviewed-unmapped-user-identity-required')
    return browser,server,broker,admitted_code()

def prepare_files(runtime,browser,server,files,lease,uri):
    if set(files)!=BROWSER_FILES:raise ValueError('exact-private-renderer-files-required')
    # Exactly these four unprivileged modules are copied; never mount the
    # controller directory containing NetworkManager/reset authority.
    code=runtime/'browser-code';code.mkdir(mode=0o755);code.chmod(0o755)
    for name,data in files.items():write(code/name,data)
    code=runtime/'server-code';code.mkdir(mode=0o755);code.chmod(0o755)
    write(code/'display_exec.py',root_file(CODE/'display_exec.py'))
    write(runtime/'page_client.py',CLIENT)
    write(runtime/'page.json',json.dumps({'brokerUid':65534,'deadline':lease.deadline,'url':uri}).encode(),0o444)
    write(runtime/'xorg-portal.conf',display.CONFIG)
    write(runtime/'passwd',f'steve-portal:x:{browser.pw_uid}:{browser.pw_gid}:Browser:/nonexistent:/usr/sbin/nologin\nsteve-portal-display:x:{server.pw_uid}:{server.pw_gid}:Display:/nonexistent:/usr/sbin/nologin\n'.encode())
    write(runtime/'group',f'steve-portal:x:{browser.pw_gid}:\nsteve-portal-display:x:{server.pw_gid}:\n'.encode())
    for name,data in [('nsswitch.conf',b'passwd: files\ngroup: files\nhosts: files\n'),('hosts',b'127.0.0.1 localhost\n::1 localhost\n'),('resolv.conf',b'nameserver 127.0.0.1\n')]:write(runtime/name,data)
    folder=runtime/'x-sockets';folder.mkdir(mode=0o1777);folder.chmod(0o1777)
    write(runtime/'xauth',b'',0o600)
    command=('add :152 MIT-MAGIC-COOKIE-1 '+secrets.token_hex(16)+'\n').encode()
    subprocess.run(['/usr/bin/xauth','-f',str(runtime/'xauth')],input=command,check=True,capture_output=True,timeout=5)
    (runtime/'xauth').chmod(0o444)

def private_mount_namespace():
    if os.readlink('/proc/self/ns/mnt')==os.readlink('/proc/1/ns/mnt'):
        raise ValueError('private-native-mount-namespace-required')
    # systemd PrivateMounts creates a new shared-and-slave peer group. Make
    # only this already-separate namespace recursively private before adding
    # an endpoint bind; propagation changes themselves never reach PID1.
    subprocess.run(['/usr/bin/mount','--make-rprivate','/'],check=True,capture_output=True,timeout=5)
    roots=[line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines() if line.split()[4]=='/']
    if len(roots)!=1 or any(field.startswith(('shared:','master:')) for field in roots[0][6:roots[0].index('-')]):
        raise ValueError('nonpropagating-native-root-mount-required')

class EgressMount:
    """Root-only view of ONE endpoint inside the service's private mount ns."""
    def __init__(self,runtime,lease):
        self.path=Path(runtime)/'egress.sock';self.lease=lease;self.mounted=False;self.placeholder=None
    def open(self):
        # PrivateMounts=yes in the owning service is mandatory. No binding is
        # ever installed in PID1's host namespace or a shared root mount.
        private_mount_namespace()
        self.lease.check()
        descriptor=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o000)
        try:
            info=os.fstat(descriptor);self.placeholder=(info.st_dev,info.st_ino)
        finally:os.close(descriptor)
        try:
            subprocess.run(['/usr/bin/mount','--bind',str(self.lease.path),str(self.path)],check=True,capture_output=True,timeout=5)
            self.mounted=True
            subprocess.run(['/usr/bin/mount','-o','remount,bind,ro',str(self.path)],check=True,capture_output=True,timeout=5)
            self.check();self.lease.check();return self.path
        except BaseException:self.close();raise
    def check(self):
        info=self.path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or (info.st_dev,info.st_ino)!=self.lease.inode or info.st_uid!=self.lease.broker_uid or stat.S_IMODE(info.st_mode)!=0o666:
            raise ValueError('owned-egress-mount-inode-required')
        if not os.statvfs(self.path).f_flag&os.ST_RDONLY:raise ValueError('readonly-egress-mount-required')
    def close(self):
        if self.mounted:
            info=self.path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or (info.st_dev,info.st_ino)!=self.lease.inode:
                raise ValueError('refuse-unmounting-replaced-egress')
            subprocess.run(['/usr/bin/umount',str(self.path)],check=True,capture_output=True,timeout=5)
            self.mounted=False
        if self.placeholder is not None:
            info=self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or (info.st_dev,info.st_ino)!=self.placeholder:
                raise ValueError('owned-egress-placeholder-required')
            self.path.unlink();self.placeholder=None

def client_plan(runtime,lease):
    lease.check() # Authenticate the full host UID and inode before mount.
    args=browser_plan_for(runtime,runtime/'browser-code',client='page_client.py')
    index=len(args)-5
    if args[index]!='--':raise ValueError('fixed-renderer-plan-shape-required')
    args[index:index]=['--ro-bind',str(runtime/'page.json'),'/run/steve-portal-page.json',
                       '--ro-bind',str(runtime/'egress.sock'),'/run/steve-portal-egress.sock']
    return args

def supervise(client,xserver,lease,held):
    output={'stdout':bytearray(),'stderr':bytearray()}
    with selectors.DefaultSelector() as selector:
        for stream,name in [(client.stdout,'stdout'),(client.stderr,'stderr')]:
            os.set_blocking(stream.fileno(),False);selector.register(stream,selectors.EVENT_READ,name)
        while selector.get_map() or client.poll() is None:
            lease.check()
            if held() is not True or xserver.poll() is not None:raise ValueError('owned-page-display-lifetime-ended')
            for key,_ in selector.select(.2):
                try:data=os.read(key.fileobj.fileno(),16384)
                except BlockingIOError:continue
                if not data:selector.unregister(key.fileobj);key.fileobj.close();continue
                buffer=output[key.data];buffer.extend(data[:max(0,65536-len(buffer))])
    return {name:bytes(value) for name,value in output.items()}

def page_result(output,returncode):
    line=next((line for line in output.decode(errors='replace').splitlines() if line.startswith('STEVE_PORTAL_PAGE_RESULT ')),None)
    if line is None:raise ValueError('bounded-page-result-required')
    result=json.loads(line.split(' ',1)[1])
    if not isinstance(result,dict) or set(result)!={'done','failed','expired'} or any(type(value) is not bool for value in result.values()):
        raise ValueError('typed-page-result-required')
    if returncode or not result['done'] or result['failed'] or result['expired']:raise ValueError('page-ended-without-native-done')
    return result

def remove_secrets(runtime,inode):
    runtime=Path(runtime)
    if runtime.parent!=Path('/run') or not re.fullmatch(r'steve-portal-page-[0-9a-f]{32}',runtime.name):raise ValueError('fixed-page-runtime-required')
    if not runtime.exists() and not runtime.is_symlink():return
    info=runtime.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o710 or (info.st_dev,info.st_ino)!=tuple(inode):
        raise ValueError('owned-page-runtime-inode-required')
    for name in ('xauth','page.json'):
        path=runtime/name
        if path.exists() or path.is_symlink():
            root_file(path,16384);path.unlink()

def starting_uri(record,manager):
    # The owner's openNDS test gateway advertises status.client locally.
    # Other Wi-Fi networks retain their configured connectivity-check entry.
    probe=web_address(manager.property(ROOT,NM,'ConnectivityCheckUri'))
    config=manager.property(record.device,NM+'.Device','Ip4Config')
    if config!='/':
        gateway=manager.property(config,NM+'.IP4Config','Gateway')
        if gateway=='10.42.0.1':return 'http://status.client/login'
    return probe

def run(record,manager,*,held,register_runtime):
    browser,server,broker,files=preflight(held)
    record.validate(manager)
    uri=starting_uri(record,manager)
    lease=ControllerLease(record.identity,broker_uid=broker.pw_uid,attempt_deadline=record.deadline).open()
    runtime=Path('/run')/('steve-portal-page-'+secrets.token_hex(16))
    xserver=client=log=egress=None;runtime_inode=None
    try:
        runtime.mkdir(mode=0o710);os.chown(runtime,0,browser.pw_gid);runtime.chmod(0o710)
        # Caller durably journals this exact root-owned inode before any
        # authority/key is created, so its independent stop hook can recover.
        info=runtime.stat();runtime_inode=(info.st_dev,info.st_ino)
        register_runtime(runtime,runtime_inode)
        prepare_files(runtime,browser,server,files,lease,uri)
        xserver=subprocess.Popen(display.physical_plan(runtime),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
        log=BoundedCapture(xserver.stdout)
        deadline=min(time.monotonic()+15,lease.deadline);path=runtime/'x-sockets/X152'
        while not path.exists():
            lease.check()
            if held() is not True or xserver.poll() is not None or time.monotonic()>=deadline:raise ValueError('private-page-display-unavailable')
            time.sleep(.1)
        info=path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=server.pw_uid:raise ValueError('private-page-display-socket-required')
        path.chmod(0o666)
        if not display_evidence(server.pw_uid):raise ValueError('private-page-display-isolation-evidence-required')
        egress=EgressMount(runtime,lease);egress.open()
        client=subprocess.Popen(client_plan(runtime,lease),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
        output=supervise(client,xserver,lease,held)
        write(runtime/'browser.log',output['stdout']+output['stderr'],0o600)
        return page_result(output['stdout'],client.returncode) # Native recheck is still required; never Keep here.
    finally:
        try:terminate(client)
        finally:
            try:terminate(xserver)
            finally:
                try:
                    if egress is not None:egress.close()
                finally:
                    lease.close()
                    if client is not None:
                        for stream in (client.stdout,client.stderr):
                            if stream is not None:stream.close()
                    if log is not None:write(runtime/'xserver.log',log.finish(),0o600)
                    if runtime_inode is not None:remove_secrets(runtime,runtime_inode)

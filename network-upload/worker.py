"""Root-only socket-activated upload controller. No network action on import."""
import json,os,re,signal,socket,stat,struct,subprocess,sys,tempfile,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from session_manager import SessionManager
from session_lifecycle import UploadSession
from model import SSID,UPLOAD_SECONDS,check_routes,dnsmasq_arguments
from probe import no_forwarding,local_services_ready

RUN=Path('/run/steve-upload-wifi-session')
SOCKET='/run/steve-upload-wifi/control.sock'
LEASE=RUN/'lease.json'
BOOT=Path('/proc/sys/kernel/random/boot_id')
PROVISIONED=Path('/run/steve-provisioned')
CODE=Path(__file__).resolve().parent

def private_directory(path):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('private-root-runtime-required')

def admission():
    if os.geteuid()!=0:raise ValueError('root-service-required')
    private_directory(RUN)
    for path in (RUN.parent,CODE,*CODE.parents):
        info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise ValueError('trusted-root-parent-required')
    if not PROVISIONED.is_file():raise ValueError('provisioning-required')

def write_lease(lease):
    value={'schema':1,'boot':BOOT.read_text().strip(),'lease':lease}
    data=(json.dumps(value,sort_keys=True)+'\n').encode()
    fd,name=tempfile.mkstemp(prefix='.lease-',dir=RUN)
    try:
        with os.fdopen(fd,'wb') as stream:
            os.fchmod(stream.fileno(),0o600);stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(name,LEASE)
    finally:
        if os.path.exists(name):os.unlink(name)

def read_lease():
    fd=os.open(LEASE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>4096:
            raise ValueError('private-lease-required')
        value=json.load(stream)
    if set(value)!={'schema','boot','lease'} or type(value['schema']) is not int or value['schema']!=1 or value['boot']!=BOOT.read_text().strip():
        raise ValueError('current-boot-lease-required')
    lease=value['lease']
    if not isinstance(lease,dict) or not {'owner','device','original','checkpoint'}<=set(lease) or set(lease)-{'owner','device','original','checkpoint','apProfile','apActive'}:
        raise ValueError('fixed-lease-fields-required')
    for name,part in [('device','Devices'),('checkpoint','Checkpoint'),('apProfile','Settings'),('apActive','ActiveConnection')]:
        if name in lease and (not isinstance(lease[name],str) or not re.fullmatch('/org/freedesktop/NetworkManager/'+part+'/[0-9]+',lease[name])):
            raise ValueError('typed-lease-object-required')
    if lease['original'] is not None and (not isinstance(lease['original'],str) or not re.fullmatch('/org/freedesktop/NetworkManager/Settings/[0-9]+',lease['original'])):
        raise ValueError('typed-original-profile-required')
    if not isinstance(lease['owner'],str) or not re.fullmatch(r':[0-9]+\.[0-9]+',lease['owner']):raise ValueError('unique-manager-required')
    return lease

def recover():
    admission()
    try:lease=read_lease()
    except FileNotFoundError:return
    SessionManager().restore(lease)
    LEASE.unlink()

class Backend:
    def __init__(self,controller):self.controller=controller
    def admission(self):
        admission();no_forwarding()
        for unit in ('steve5150-app.service','steve5150-caddy.service'):
            state=subprocess.check_output(['/usr/bin/systemctl','show',unit,'--property=ActiveState','--value'],text=True,timeout=5).strip()
            if state!='active':raise ValueError('existing-uploader-services-required')
        if LEASE.exists() or LEASE.is_symlink():raise ValueError('retained-session-needs-recovery')
        routes=json.loads(subprocess.check_output(['/usr/sbin/ip','-j','-4','route','show','table','all'],text=True,timeout=5))
        check_routes(routes)
        subprocess.run(dnsmasq_arguments()+['--test'],check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    def save_lease(self,lease):write_lease(lease)
    def no_forwarding(self):no_forwarding()
    def start_dns(self):
        return subprocess.Popen(dnsmasq_arguments(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    def ready(self):
        time.sleep(1)
        credential=Path(os.environ['CREDENTIALS_DIRECTORY'])/'public-ca'
        local_services_ready(credential)
    def publish(self,password,deadline):
        with self.controller.lock:
            self.controller.password=password;self.controller.deadline=deadline;self.controller.state='active'
    def clear_private_details(self):
        with self.controller.lock:
            self.controller.password=None;self.controller.state='stopping'
    def stop_dns(self,process):
        if process.poll() is not None:return
        process.terminate()
        try:process.wait(timeout=4)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=4)
    def stop_requested(self):return self.controller.stop.is_set()

class Controller:
    def __init__(self):
        self.lock=threading.Lock();self.stop=threading.Event();self.thread=None
        self.state='idle';self.password=None;self.deadline=0
    def snapshot(self):
        with self.lock:
            value={'state':self.state}
            if self.state=='active' and self.password is not None and time.monotonic()<self.deadline:
                value.update(ssid=SSID,password=self.password,remainingSeconds=max(0,int(self.deadline-time.monotonic())))
            return value
    def run(self):
        engine = None
        try:
            engine=UploadSession(SessionManager(),Backend(self));engine.run()
            LEASE.unlink(missing_ok=True)
            state='stopped'
        except BaseException as error:
            # The owned cleanup already ran; retained lease permits an explicit
            # recovery attempt and ExecStopPost. Never return exception strings.
            state='needs-review'
            print("Upload Wi-Fi failed at", engine.stage if engine else "initialization", file=sys.stderr)
            if error.args and error.args[0] in ("upload-dns-probe-failed", "upload-https-probe-failed"):
                print(error.args[0], type(error.__cause__).__name__, file=sys.stderr)
        with self.lock:self.password=None;self.state=state
    def command(self,action):
        if action not in ('status','start','stop'):raise ValueError('fixed-command-required')
        if action=='start':
            with self.lock:
                if self.state not in ('idle','stopped'):return {'state':self.state}
                if self.thread is not None and self.thread.is_alive():return {'state':'stopping'}
                self.stop.clear();self.state='starting'
                self.thread=threading.Thread(target=self.run,daemon=False);self.thread.start()
        elif action=='stop':self.stop.set()
        return self.snapshot()

def receive(peer):
    peer.settimeout(2)
    _,uid,_=struct.unpack('3i',peer.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    if uid!=0:raise PermissionError('root-local-controller-required')
    data=b''
    while b'\n' not in data:
        more=peer.recv(17-len(data))
        if not more:raise ValueError('complete-command-required')
        data+=more
        if len(data)>16:raise ValueError('bounded-command-required')
    if data not in (b'status\n',b'start\n',b'stop\n'):raise ValueError('fixed-command-required')
    return data[:-1].decode('ascii')

def activated_socket():
    if os.environ.get('LISTEN_PID')!=str(os.getpid()) or os.environ.get('LISTEN_FDS')!='1':raise ValueError('fixed-socket-activation-required')
    listener=socket.socket(fileno=3)
    info=Path(SOCKET).lstat()
    if listener.family!=socket.AF_UNIX or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN) or listener.getsockname()!=SOCKET or not stat.S_ISSOCK(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('private-fixed-root-socket-required')
    private_directory(Path(SOCKET).parent)
    return listener

def serve():
    admission();listener=activated_socket();controller=Controller();ending=threading.Event()
    try:recover()
    except Exception:controller.state='needs-review'
    def interrupted(*_):ending.set();controller.stop.set()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,interrupted)
    listener.settimeout(1);last=time.monotonic()
    try:
        while not ending.is_set():
            if controller.thread is not None and controller.thread.is_alive():last=time.monotonic()
            if time.monotonic()-last>30:return
            try:peer,_=listener.accept()
            except socket.timeout:continue
            with peer:
                try:
                    action=receive(peer);last=time.monotonic()
                    result=controller.command(action)
                except Exception:result={'state':'request-refused'}
                try:peer.sendall((json.dumps(result)+'\n').encode())
                except OSError:pass
    finally:
        controller.stop.set()
        if controller.thread is not None:controller.thread.join(50)
        listener.close()

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ('serve','recover'):raise ValueError('fixed-action-required')
    os.umask(0o077)
    if sys.argv[1]=='recover':recover()
    else:serve()
if __name__=='__main__':
    try:main()
    except BaseException:raise SystemExit(1) from None

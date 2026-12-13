"""Owner-authenticated bounded hardware trial. No install or activation on import."""
import json,os,signal,stat,subprocess,sys,time,secrets,socket,struct,ssl,http.client
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from manager import Manager
from model import SSID,ADDRESS,HOSTNAME,URL,UPLOAD_SECONDS,dnsmasq_arguments,check_routes
RUN=Path('/run/steve-upload-wifi-probe-v1')
STATUS=RUN/'status.json'
LEASE=RUN/'lease.json'
OWNER=RUN/'owner-connection.txt'

def write(path,value,mode=0o600):
    import tempfile
    data=(json.dumps(value,sort_keys=True)+'\n').encode() if isinstance(value,dict) else value.encode()
    fd,name=tempfile.mkstemp(prefix='.upload-',dir=RUN)
    try:
        with os.fdopen(fd,'wb') as out:out.write(data);out.flush();os.fchmod(out.fileno(),mode);os.fsync(out.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def report(state,**fields):write(STATUS,{'state':state,**fields},0o640)
def no_forwarding():
    for p in ('/proc/sys/net/ipv4/ip_forward','/proc/sys/net/ipv6/conf/all/forwarding'):
        if Path(p).read_text().strip()!='0':raise ValueError('local-only-forwarding-guard')

def admission(full=True):
    if os.geteuid()!=0:raise ValueError('owner-terminal-root-required')
    for name in (RUN,*RUN.parents):
        i=name.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:raise ValueError('trusted-run-directory-required')
    if not full:return
    if not Path('/run/steve-provisioned').is_file():raise ValueError('provisioned-device-required')
    no_forwarding()
    for unit in ('steve-wifi-session.service','steve-portal-broker.service','steve-portal-broker.socket'):
        state=subprocess.check_output(['systemctl','show',unit,'-p','ActiveState','--value'],text=True).strip()
        if state not in ('inactive','failed'):raise ValueError('close-wifi-before-trial')

def local_services_ready(certificate=None):
    ident=secrets.randbelow(65536)
    question=b''.join(bytes([len(label)]) + label.encode('ascii') for label in HOSTNAME.split('.')) + b'\0' + struct.pack('!HH',1,1)
    query=struct.pack('!6H',ident,0x100,1,0,0,0)+question
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as dns:
            dns.settimeout(3);dns.connect((ADDRESS,53));dns.send(query);reply=dns.recv(4096)
        if len(reply)<12 or struct.unpack('!H',reply[:2])[0]!=ident or reply[-4:]!=socket.inet_aton(ADDRESS):raise ValueError('local-name-resolution-required')
    except (OSError, ValueError) as error:
        raise ValueError("upload-dns-probe-failed") from error
    certificate=str(certificate if certificate is not None else RUN/'public-ca.crt')
    try:
        ctx=ssl.create_default_context(cafile=certificate)
        with ctx.wrap_socket(socket.create_connection((ADDRESS,5150),timeout=4),server_hostname=HOSTNAME) as conn:
            conn.settimeout(4);conn.sendall(f'GET /healthz HTTP/1.1\r\nHost: {HOSTNAME}:5150\r\nConnection: close\r\n\r\n'.encode('ascii'))
            response=http.client.HTTPResponse(conn);response.begin()
            if response.status!=200:raise ValueError('local-trusted-https-required')
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise ValueError("upload-https-probe-failed") from error

def load_lease():
    fd=os.open(LEASE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        i=os.fstat(f.fileno())
        if not stat.S_ISREG(i.st_mode) or i.st_uid!=0 or i.st_nlink!=1 or stat.S_IMODE(i.st_mode)!=0o600 or i.st_size>4096:raise ValueError('private-lease-required')
        lease=json.load(f)
    import re
    for k,part in [('device','Devices'),('wired','Devices'),('original','Settings')]:
        if not re.fullmatch(r'/org/freedesktop/NetworkManager/'+part+r'/[0-9]+',lease.get(k,'')):raise ValueError('recorded-lease-identity-required')
    if not re.fullmatch(r':[0-9]+[.][0-9]+',lease.get('owner','')) or not re.fullmatch(r'/org/freedesktop/NetworkManager/Checkpoint/[0-9]+',lease.get('checkpoint','')):raise ValueError('recorded-checkpoint-required')
    if lease['device']==lease['wired']:raise ValueError('wifi-only-lease-required')
    return lease

def recover():
    if OWNER.exists() or OWNER.is_symlink():OWNER.unlink()
    if not LEASE.exists():return
    lease=load_lease();m=Manager();m.restore(lease)
    report('complete-trial-stopped-original-wifi-restored',hardwareUploadAccepted=False)

def run():
    if LEASE.exists() or OWNER.exists() or STATUS.exists():raise ValueError('existing-trial-retained-do-not-replay')
    admission()
    routes=json.loads(subprocess.check_output(['/usr/sbin/ip','-j','-4','route','show','table','all'],text=True))
    check_routes(routes)
    subprocess.run(dnsmasq_arguments()+['--test'],check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    m=Manager();lease=m.preflight();dns=None;dnslog=None;created=False
    report('preflight-pass-checkpoint-pending',internetSharing=False,ethernetChanged=False)
    try:
        lease['checkpoint']=m.checkpoint(lease);created=True;write(LEASE,lease)
        deadline=time.monotonic()+UPLOAD_SECONDS
        report('activating-protected-ap',internetSharing=False,ethernetChanged=False)
        password=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789') for _ in range(24))
        lease['apProfile'],lease['apActive']=m.activate(lease,password);write(LEASE,lease)
        m.wait_ap(lease);no_forwarding()
        report('starting-local-dhcp-dns',internetSharing=False,ethernetChanged=False)
        dnslog=(RUN/'dnsmasq.log').open('xb');os.fchmod(dnslog.fileno(),0o600)
        dns=subprocess.Popen(dnsmasq_arguments(),stdin=subprocess.DEVNULL,stdout=dnslog,stderr=subprocess.STDOUT)
        time.sleep(1)
        if dns.poll() is not None:raise ValueError('local-dhcp-dns-not-running')
        local_services_ready()
        write(OWNER,'SSID: '+SSID+'\nPassword: '+password+'\nOpen: '+URL+'/\nTemporary test; automatically returns to normal Wi-Fi after about four minutes.\nDo not paste this password into chat.\n',0o640)
        password=None
        report('active-protected-local-upload-trial',remainingSeconds=max(0,int(deadline-time.monotonic())),internetSharing=False,ethernetChanged=False)
        while time.monotonic()<deadline:
            no_forwarding();m.assert_active(lease)
            if dns.poll() is not None:raise ValueError('local-dhcp-dns-stopped')
            time.sleep(.5)
    finally:
        if OWNER.exists() or OWNER.is_symlink():OWNER.unlink()
        if dns is not None and dns.poll() is None:
            dns.terminate()
            try:dns.wait(timeout=4)
            except subprocess.TimeoutExpired:dns.kill();dns.wait(timeout=4)
        if dnslog is not None:dnslog.close()
        if created:
            m.restore(lease)
            report('complete-trial-stopped-original-wifi-restored',hardwareUploadAccepted=False)

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ('run','recover'):raise ValueError('fixed-trial-action-required')
    admission(full=sys.argv[1]=='run')
    if sys.argv[1]=='recover':recover()
    else:run()
if __name__=='__main__':
    def interrupted(*args):raise RuntimeError('trial-stopped')
    signal.signal(signal.SIGTERM,interrupted)
    try:main()
    except BaseException as error:
        try:report('trial-needs-review',category=type(error).__name__,privateDetailsHidden=True)
        except Exception:pass
        raise SystemExit(1) from None

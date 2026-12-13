"""Fixed Linux effects for owner-managed private upload access."""
import hashlib
import contextlib
import http.client
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import time

from policy import CLI, TARGET, https_origin

HERE=Path(__file__).resolve().parent
STATE=Path('/var/lib/steve-tailnet-owner')
REMOTE_CONFIG=Path('/var/lib/steve-tailnet-public/remote.json')
BACKUP_STATE=Path('/var/lib/steve-backup-panel')
DAEMON_MASK=Path('/etc/systemd/system/tailscaled.service')
DAEMON_UNIT=Path('/usr/lib/systemd/system/tailscaled.service')
PROVISIONED=Path('/run/steve-provisioned')
DAEMON_SOCKET=Path('/run/tailscale/tailscaled.sock')
DAEMON_UNIT_SHA256='b975caad21103ab3086998b56e0003181e7473819921226bb22d243a4df7e7f6'
MODULES={'policy.py','controller.py','linux_io.py','broker.py','login.py'}


def trusted_directory(path,private=False):
    for p in (path,*path.parents):
        i=p.lstat()
        if not stat.S_ISDIR(i.st_mode) or i.st_uid!=0 or i.st_mode&0o022:
            raise ValueError('trusted remote control directory required')
    if private and stat.S_IMODE(path.stat().st_mode)!=0o700:
        raise ValueError('private remote control directory required')


def read(path,mode,limit=262144):
    trusted_directory(path.parent)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        a=os.fstat(stream.fileno())
        if not stat.S_ISREG(a.st_mode) or a.st_uid!=0 or a.st_nlink!=1 or stat.S_IMODE(a.st_mode)!=mode or a.st_size>limit:
            raise ValueError('trusted remote control file required')
        data=stream.read(limit+1);b=os.fstat(stream.fileno())
        if len(data)!=a.st_size or (a.st_ino,a.st_size,a.st_mtime_ns,a.st_ctime_ns)!=(b.st_ino,b.st_size,b.st_mtime_ns,b.st_ctime_ns):
            raise ValueError('remote control file changed')
        return data


def atomic(path,data,mode=0o600):
    trusted_directory(path.parent)
    pending=path.with_name('.tailnet-'+secrets.token_hex(12))
    try:
        fd=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
        with os.fdopen(fd,'wb') as f:os.fchmod(f.fileno(),mode);f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(pending,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:pending.unlink(missing_ok=True)


class LinuxIO:
    @contextlib.contextmanager
    def operation(self):
        """Serialize account/service changes against backup and restore writers."""
        import fcntl
        trusted_directory(BACKUP_STATE,private=True)
        fd=os.open(BACKUP_STATE/'operation.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            info=os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
                    or stat.S_IMODE(info.st_mode)!=0o600):
                raise ValueError('trusted backup operation lock required')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError('backup or restore is busy') from None
            yield
        finally:os.close(fd)

    def __init__(self,state=STATE):
        self.state=Path(state)
        try:self.state.mkdir(mode=0o700)
        except FileExistsError:pass
        trusted_directory(self.state,private=True)

    def verify_code(self):
        record=json.loads(read(HERE/'inventory.json',0o644,65536))
        if set(record)!={'schema','files','dependencies'} or type(record['schema']) is not int or record['schema']!=1 or set(record['files'])!=MODULES:
            raise ValueError('fixed remote control inventory required')
        for name,pin in record['files'].items():
            if hashlib.sha256(read(HERE/name,0o644)).hexdigest()!=pin:raise ValueError('remote control code changed')
        allowed={'/srv/frameos/steve5150/app/steve5150/tailnet_wsgi.py',
                 '/srv/frameos/steve5150/app/steve5150/remote_support.py',
                 '/etc/systemd/system/steve5150-tailnet.service',
                 '/etc/systemd/system/tailscaled.service.d/90-steve-userspace.conf',
                 '/etc/systemd/system/steve-tailnet-login.service'}
        if set(record['dependencies'])!=allowed:raise ValueError('fixed remote dependencies required')
        for name,pin in record['dependencies'].items():
            if hashlib.sha256(read(Path(name),0o644)).hexdigest()!=pin:raise ValueError('remote dependency changed')

    def run(self,args,timeout=12,allowed_codes=(0,)):
        value=subprocess.run(args,capture_output=True,timeout=timeout,
                             env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8'})
        if len(value.stdout)+len(value.stderr)>2*1024**2:raise ValueError('remote response limit')
        if value.returncode not in allowed_codes:
            # Root-private diagnostics may contain a provider login URL. Never
            # attach this file to support bundles or return its contents to RPC.
            atomic(self.state/'command-error.log',value.stdout+b'\n'+value.stderr)
            raise ValueError('remote command did not finish')
        return value.stdout.decode('utf-8')

    def node_status(self):
        if not DAEMON_SOCKET.exists() and not DAEMON_SOCKET.is_symlink():
            return {'BackendState':'NoState','Self':{},'CertDomains':[],'AuthURL':None}
        socket_info=DAEMON_SOCKET.lstat()
        if not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid!=0:
            raise ValueError('trusted local daemon socket required')
        trusted_directory(DAEMON_SOCKET.parent)
        raw=json.loads(self.run([CLI,'status','--json'],allowed_codes=(0,1)))
        if not isinstance(raw,dict):raise ValueError('remote status unavailable')
        own=raw.get('Self') or {}
        if not isinstance(own,dict):raise ValueError('remote status unavailable')
        users=raw.get('User') or {};user=users.get(str(own.get('UserID'))) or users.get(own.get('UserID')) or {}
        return {'BackendState':raw.get('BackendState'),'AuthURL':raw.get('AuthURL'),
                'CertDomains':raw.get('CertDomains') or [],
                'Self':{k:own.get(k) for k in ('ID','DNSName','TailscaleIPs','Online')},
                '_OwnerLogin':user.get('LoginName') if isinstance(user,dict) else None}

    def account_label(self,status):
        value=status.get('_OwnerLogin')
        if not isinstance(value,str) or not 1<=len(value)<=200 or any(ord(c)<32 or ord(c)==127 for c in value):
            return 'Signed-in Tailscale account'
        return value

    def preferences(self):return json.loads(self.run([CLI,'get','--json']))
    def serve_configuration(self):return json.loads(self.run([CLI,'serve','status','--json']) or 'null')

    def approval(self):
        path=self.state/'approval.json'
        try:value=json.loads(read(path,0o600,4096))
        except FileNotFoundError:return None
        if (not isinstance(value,dict) or set(value)!={'schema','nodeId','origin','webEnabled'}
                or type(value['schema']) is not int or value['schema']!=1 or type(value['webEnabled']) is not bool):
            raise ValueError('owner approval record required')
        from policy import node_id
        node_id(value['nodeId'])
        if https_origin(value['origin'].removeprefix('https://'))!=value['origin']:
            raise ValueError('owner approval origin required')
        return value

    def save_approval(self,value):
        atomic(self.state/'approval.json',(json.dumps(value,sort_keys=True)+'\n').encode())
        self.approval()

    def clear_approval(self):
        path=self.state/'approval.json'
        if path.exists():
            raw=read(path,0o600,4096)
            archive=self.state/('signed-out-'+secrets.token_hex(8)+'.json')
            fd=os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
            path.unlink()

    def ensure_daemon(self):
        if not PROVISIONED.is_file():raise ValueError('private setup must finish first')
        # The public image deliberately masks the vendor daemon. Only an
        # authenticated owner's Sign in action may lift that exact mask.
        info=DAEMON_UNIT.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1
                or info.st_mode&0o022 or info.st_size>65536):
            raise ValueError('verified vendor daemon unit required')
        trusted_directory(DAEMON_UNIT.parent)
        if hashlib.sha256(DAEMON_UNIT.read_bytes()).hexdigest()!=DAEMON_UNIT_SHA256:
            raise ValueError('verified vendor daemon unit required')
        trusted_directory(DAEMON_MASK.parent)
        if DAEMON_MASK.exists() or DAEMON_MASK.is_symlink():
            mask=DAEMON_MASK.lstat()
            if not stat.S_ISLNK(mask.st_mode) or mask.st_uid!=0 or os.readlink(DAEMON_MASK)!='/dev/null':
                raise ValueError('unexpected daemon override requires review')
            self.run(['/usr/bin/systemctl','unmask','tailscaled.service'])
        self.run(['/usr/bin/systemctl','enable','--now','tailscaled.service'],timeout=30)

    def start_login(self):
        value={'boot':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'expires':time.monotonic()+600}
        atomic(self.state/'login-window.json',(json.dumps(value)+'\n').encode())
        # A single fixed service owns the bounded provider process; no arbitrary
        # arguments, auth keys, control servers or executable paths are accepted.
        self.run(['/usr/bin/systemctl','start','--no-block','steve-tailnet-login.service'])

    def login_pending(self):
        try:value=json.loads(read(self.state/'login-window.json',0o600,4096))
        except FileNotFoundError:return False
        return (set(value)=={'boot','expires'} and value['boot']==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                and type(value['expires']) in (int,float) and 0<value['expires']-time.monotonic()<=600)

    def cancel_login(self):
        self.run(['/usr/bin/systemctl','stop','steve-tailnet-login.service'])
        (self.state/'login-window.json').unlink(missing_ok=True)

    def command(self,args):
        from policy import action_command,incoming_command
        allowed=[incoming_command(True),incoming_command(False),action_command('enable-web','Enable'),action_command('sign-out','Sign out')]
        if args not in allowed:raise ValueError('fixed remote command required')
        return self.run(args,timeout=30)

    def stop_remote(self):
        enabled=REMOTE_CONFIG.with_name('enabled')
        if enabled.exists() or enabled.is_symlink():
            read(enabled,0o644,128)
            enabled.unlink()
            fd=os.open(enabled.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        self.run(['/usr/bin/systemctl','disable','--now','steve5150-tailnet.service'])

    def stop_managed_serve(self,origin):
        from policy import validate_serve
        value=self.serve_configuration()
        if value in (None,{}):return
        try:validate_serve(value,origin)
        except ValueError:
            # Logging out still disconnects this device, but an unrelated
            # owner's service map is never reset or silently overwritten.
            return
        self.run([CLI,'serve','--https=443','off'],timeout=30)

    def install_remote(self,origin):
        if https_origin(origin.removeprefix('https://'))!=origin:raise ValueError('fixed private origin required')
        content=(json.dumps({'version':1,'origin':origin})+'\n').encode()
        marker=self.state/'managed-config.json'
        previous=None
        if REMOTE_CONFIG.exists() or REMOTE_CONFIG.is_symlink():
            old=read(REMOTE_CONFIG,0o644,4096)
            try:managed=json.loads(read(marker,0o600,4096))
            except FileNotFoundError:raise ValueError('existing remote configuration needs owner review') from None
            if (not isinstance(managed,dict) or set(managed) not in ({'sha256'},{'sha256','pendingSha256'})
                    or hashlib.sha256(old).hexdigest() not in managed.values()):raise ValueError('remote configuration changed')
            previous=hashlib.sha256(old).hexdigest()
        self.stop_remote()
        atomic(marker,(json.dumps({'sha256':previous,'pendingSha256':hashlib.sha256(content).hexdigest()})+'\n').encode())
        atomic(REMOTE_CONFIG,content,0o644)
        atomic(marker,(json.dumps({'sha256':hashlib.sha256(content).hexdigest()})+'\n').encode())
        atomic(REMOTE_CONFIG.with_name('enabled'),b'owner-confirmed-private-web\n',0o644)
        self.run(['/usr/bin/systemctl','enable','--now','steve5150-tailnet.service'],timeout=30)
        self.wait_remote_ready()

    def wait_remote_ready(self):
        deadline=time.monotonic()+20
        while not self.remote_ready():
            if time.monotonic()>=deadline:raise ValueError('remote uploader readiness deadline')
            time.sleep(.25)

    def remote_ready(self):
        connection=http.client.HTTPConnection('127.0.0.1',5152,timeout=2)
        try:
            connection.request('GET','/healthz');response=connection.getresponse();response.read(4096)
            if response.status!=200:return False
            connection.request('GET','/api/status');response=connection.getresponse();response.read(4096)
            return response.status==401
        except (OSError,http.client.HTTPException):return False
        finally:connection.close()

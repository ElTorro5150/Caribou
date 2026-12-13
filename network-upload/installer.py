"""Owner-authenticated additive upload controller installation, with retained rollback.

Delivery embeds only reviewed public source. No saved credentials, private CA
keys, photos or owner configuration are payload inputs. No AP is activated.
"""
import base64,hashlib,json,os,stat,subprocess,sys,tempfile
from pathlib import Path
PAYLOAD={}
PINS={}
RETAIN=Path('/var/lib/steve-upload-wifi-install-v2')
CHOOSER='/usr/local/libexec/steve-network-portal/chooser.py'
SOCKET='steve-upload-wifi.socket'

def digest(data):return hashlib.sha256(data).hexdigest()
def safe_parent(path):
    for parent in (path,*path.parents):
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-root-parent-required')
def read(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022 or info.st_size>256*1024:raise ValueError('trusted-public-file-required')
        data=stream.read(256*1024+1)
        if len(data)!=info.st_size:raise ValueError('public-file-changed')
    return data
def absent(path):
    if path.exists() or path.is_symlink():raise ValueError('existing-target-refused')
def put(path,data,mode=0o644,exclusive=False):
    safe_parent(path.parent)
    fd,name=tempfile.mkstemp(prefix='.upload-install-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            os.fchmod(stream.fileno(),mode);stream.write(data);stream.flush();os.fsync(stream.fileno())
        if exclusive:os.link(name,path)
        else:os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)
    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(directory)
    finally:os.close(directory)
    if read(path)!=data:raise ValueError('public-readback-mismatch')

class Transaction:
    def __init__(self,payload,pins,retain):
        self.payload,self.pins,self.retain=payload,pins,Path(retain)
        self.journal={'schema':1,'entries':[],'directories':[],'complete':False,'socketAttempted':False}
    def data(self,name):
        value=self.payload[name];data=base64.b64decode(value['data'],validate=True)
        if digest(data)!=value['sha256']:raise ValueError('payload-integrity-required')
        return data
    def save(self):put(self.retain/'journal.json',(json.dumps(self.journal)+'\n').encode(),0o600)
    def preflight(self):
        if os.geteuid()!=0:raise ValueError('owner-root-required')
        absent(self.retain);safe_parent(self.retain.parent)
        if not self.payload or not set(self.pins)<=set(self.payload):raise ValueError('complete-inventory-required')
        for name in self.payload:
            path=Path(name);parent=path.parent
            if not path.is_absolute() or '..' in path.parts:raise ValueError('absolute-target-required')
            while not parent.exists() and not parent.is_symlink():parent=parent.parent
            safe_parent(parent)
            if name in self.pins:
                if digest(read(path))!=self.pins[name]:raise ValueError('baseline-pin-mismatch')
            else:absent(path)
            data=self.data(name)
            if path.suffix=='.py':compile(data,name,'exec')
    def directory(self,path):
        if path.exists() or path.is_symlink():safe_parent(path);return
        self.directory(path.parent)
        self.journal['directories'].append(str(path));self.save()
        path.mkdir(mode=0o755);path.chmod(0o755)
    def install(self):
        self.preflight();self.retain.mkdir(mode=0o700);self.save()
        for index,(name,pin) in enumerate(self.pins.items()):
            original=read(Path(name))
            if digest(original)!=pin:raise ValueError('baseline-changed')
            put(self.retain/('original-'+str(index)),original,0o600,True)
        for name in self.payload:
            path=Path(name);self.directory(path.parent)
            if name in self.pins:
                if digest(read(path))!=self.pins[name]:raise ValueError('baseline-changed')
            else:absent(path)
            self.journal['entries'].append(name);self.save()
            put(path,self.data(name),exclusive=name not in self.pins)
    def load(self):
        safe_parent(self.retain)
        if stat.S_IMODE(self.retain.lstat().st_mode)!=0o700:raise ValueError('private-retention-required')
        self.journal=json.loads(read(self.retain/'journal.json'))
        j=self.journal
        if set(j)!={'schema','entries','directories','complete','socketAttempted'} or type(j['schema']) is not int or j['schema']!=1 or type(j['complete']) is not bool or type(j['socketAttempted']) is not bool:
            raise ValueError('fixed-install-journal-required')
        if not isinstance(j['entries'],list) or len(set(j['entries']))!=len(j['entries']) or not set(j['entries'])<=set(self.payload):raise ValueError('journal-inventory-required')
        possible={str(parent) for name in self.payload for parent in Path(name).parents}
        if not isinstance(j['directories'],list) or len(set(j['directories']))!=len(j['directories']) or not set(j['directories'])<=possible:raise ValueError('journal-directories-required')
    def rollback(self):
        okay=True
        for name in reversed(self.journal['entries']):
            path=Path(name)
            try:
                current=read(path)
                if name in self.pins and digest(current)==self.pins[name]:continue
                if current!=self.data(name):okay=False;continue
                if name in self.pins:
                    index=list(self.pins).index(name);original=read(self.retain/('original-'+str(index)))
                    if digest(original)!=self.pins[name]:raise ValueError('retained-original-changed')
                    put(path,original)
                else:path.unlink()
            except FileNotFoundError:
                if name in self.pins:okay=False
            except (OSError,ValueError):okay=False
        for name in reversed(self.journal['directories']):
            try:Path(name).rmdir()
            except OSError:pass
        return okay

def run(*args):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=45,
      env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
def state(unit):return run('/usr/bin/systemctl','show',unit,'--property=ActiveState','--value').stdout.strip()
def graph():
    try:
        result=run('/usr/bin/systemd-analyze','--man=no','verify','/etc/systemd/system/steve-upload-wifi.service',
          '/etc/systemd/system/steve-upload-wifi.socket','steve-network-reset.service','default.target')
    except subprocess.CalledProcessError as error:
        put(RETAIN/'graph-verify.log',((error.stdout or '')+(error.stderr or '')).encode(),0o600)
        raise
    text=result.stdout+result.stderr
    put(RETAIN/'graph-verify.log',text.encode(),0o600)
    if any(term in text.lower() for term in ('ordering cycle','found dependency','deleted to break','transaction order is cyclic')):raise ValueError('activation-graph-cycle-refused')

def recover():
    if not RETAIN.exists():return
    transaction=Transaction(PAYLOAD,PINS,RETAIN);transaction.load()
    if transaction.journal['complete']:return
    if transaction.journal['socketAttempted']:
        run('/usr/bin/systemctl','disable','--now',SOCKET)
        if state('steve-upload-wifi.service') not in ('inactive','failed'):run('/usr/bin/systemctl','stop','steve-upload-wifi.service')
    if not transaction.rollback():raise ValueError('rollback-retained-changed-files')
    run('/usr/bin/systemctl','daemon-reload')
def install():
    if os.geteuid()!=0 or set(PINS)!={CHOOSER}:raise ValueError('fixed-owner-install-required')
    for unit in ('steve-wifi-session.service','steve-network-reset.service','steve-backup.service'):
        if state(unit) not in ('inactive','failed'):raise ValueError('close-native-network-and-backup-operations-first')
    if state('frameos.service')!='active':raise ValueError('working-slideshow-required')
    absent(Path('/run/steve-upload-wifi/control.sock'))
    transaction=Transaction(PAYLOAD,PINS,RETAIN)
    phase='public-file-transaction'
    try:
        transaction.install();phase='startup-graph';graph();phase='daemon-reload';run('/usr/bin/systemctl','daemon-reload')
        phase='socket-enable';transaction.journal['socketAttempted']=True;transaction.save()
        run('/usr/bin/systemctl','enable','--now',SOCKET)
        if state(SOCKET)!='active' or state('steve-upload-wifi.service') not in ('inactive','failed'):raise ValueError('nonactivating-socket-install-required')
        if state('frameos.service')!='active':raise ValueError('slideshow-changed-during-install')
        transaction.journal['complete']=True;transaction.save()
        print('PASS: phone upload Wi-Fi controls installed; no network connection started; slideshow retained')
    except BaseException as error:
        if RETAIN.exists():
            put(RETAIN/'failure.json',(json.dumps({'phase':phase,'category':type(error).__name__})+'\n').encode(),0o600)
            recover()
        print('STOP: upload Wi-Fi installation failed during '+phase,flush=True)
        raise
def main():
    if os.geteuid()!=0 or len(sys.argv)!=2 or sys.argv[1] not in ('install','recover'):raise ValueError('fixed-owner-action-required')
    if sys.argv[1]=='install':install()
    else:recover()
if __name__=='__main__':
    try:main()
    except BaseException:raise SystemExit(1) from None

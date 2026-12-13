"""Owner-present, synthetic-only physical display test. No Wi-Fi operations."""
import argparse,ctypes,hashlib,json,os,pwd,secrets,signal,socket,stat,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import physical_guard as guard
import display_sandbox as display

CODE=Path('/usr/local/libexec/steve-portal-headless-v1')
SESSION=Path('/run/steve-portal-physical-session-v1')
DISPLAY_STATUS=Path('/run/steve-display-control/status.json')
CODE_HASHES={}
HOST_DISPLAY_HASHES={}

def write(path,data,mode=0o644):
    with path.open('xb') as stream:stream.write(data);stream.flush();os.fchmod(stream.fileno(),mode);os.fsync(stream.fileno())

def account(name):
    user=pwd.getpwnam(name)
    if user.pw_uid in (0,1000) or user.pw_gid==0 or user.pw_dir!='/nonexistent' or user.pw_shell!='/usr/sbin/nologin' or set(os.getgrouplist(name,user.pw_gid))!={user.pw_gid}:
        raise ValueError('dedicated-no-authority-account-required')
    if guard.run('/usr/bin/passwd','-S',name).split()[:2]!=[name,'L']:raise ValueError('locked-local-test-account-required')
    return user

def preflight():
    if os.geteuid()!=0 or ctypes.CDLL(None,use_errno=True).prctl(39,0,0,0,0)!=1:raise ValueError('owner-root-no-new-privileges-required')
    if os.uname().machine!='aarch64' or os.uname().release!='4.9.191-steve-portal-candidate':raise ValueError('accepted-arm-kernel-required')
    if not guard.in_unit(Path('/proc/self/cgroup').read_text(),'steve-portal-physical-probe-v1.service'):raise ValueError('fixed-recoverable-physical-test-unit-required')
    if SESSION.exists() or SESSION.is_symlink():raise ValueError('existing-physical-session-refused')
    if set(CODE_HASHES)!={'renderer.py','browser_policy.py','proxy_transport.py','probe_client.py'}:raise ValueError('exact-browser-code-pins-required')
    for path in (CODE,*CODE.parents):
        info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-browser-code-directory-required')
    for name,digest in CODE_HASHES.items():
        if hashlib.sha256(guard.root_file(CODE/name)).hexdigest()!=digest:raise ValueError('browser-source-changed')
    expected={'/usr/lib/xorg/Xorg','/usr/lib/xorg/modules/drivers/fbdev_drv.so','/usr/lib/xorg/modules/input/evdev_drv.so'}
    if set(HOST_DISPLAY_HASHES)!=expected:raise ValueError('reviewed-existing-display-binaries-required')
    for name,digest in HOST_DISPLAY_HASHES.items():
        if hashlib.sha256(guard.root_file(Path(name),16*1024**2)).hexdigest()!=digest:raise ValueError('display-binary-changed')
    display.hardware_nodes()
    guard.ready(json.loads(guard.root_file(DISPLAY_STATUS,4096)))
    account('steve-portal')

def ensure_display_account():
    try:pwd.getpwnam('steve-portal-display')
    except KeyError:
        guard.run('/usr/sbin/useradd','--system','--user-group','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','steve-portal-display')
    user=account('steve-portal-display')
    if user.pw_uid==account('steve-portal').pw_uid:raise ValueError('display-and-browser-must-have-separate-identities')
    return user

def browser_plan_for(session,code,client='touch_fixture.py'):
    if client not in ('touch_fixture.py','page_client.py'):raise ValueError('fixed-private-browser-entry-required')
    session=Path(session);code=Path(code)
    args=['/usr/sbin/runuser','-u','steve-portal','--','/usr/bin/bwrap','--unshare-all','--new-session','--die-with-parent','--cap-drop','ALL','--clearenv']
    for name in ('bin','sbin','lib','share'):args+=['--ro-bind','/usr/'+name,'/usr/'+name]
    for name in ('bin','sbin','lib'):args+=['--symlink','usr/'+name,'/'+name]
    if Path('/usr/lib64').is_dir():args+=['--ro-bind','/usr/lib64','/usr/lib64','--symlink','usr/lib64','/lib64']
    args+=['--proc','/proc','--dev','/dev','--tmpfs','/tmp','--tmpfs','/run','--dir','/tmp/home','--dir','/etc']
    for name in ('block','bus','class','dev','devices'):args+=['--dir','/sys/'+name]
    for name in ('passwd','group','nsswitch.conf','hosts','resolv.conf'):args+=['--ro-bind',str(session/name),'/etc/'+name]
    args+=['--ro-bind','/etc/fonts','/etc/fonts','--ro-bind','/etc/ssl/certs','/etc/ssl/certs',
           '--ro-bind',str(code),'/app','--ro-bind',str(session/client),'/test-client.py',
           '--ro-bind',str(session/'xauth'),'/run/xauth','--ro-bind',str(session/'x-sockets/X152'),'/tmp/.X11-unix/X152']
    for name,value in {'PATH':'/usr/bin:/bin','HOME':'/tmp/home','DISPLAY':':152','XAUTHORITY':'/run/xauth',
                       'GDK_BACKEND':'x11','LIBGL_ALWAYS_SOFTWARE':'1','WEBKIT_DISABLE_DMABUF_RENDERER':'1'}.items():args+=['--setenv',name,value]
    return args+['--','/usr/bin/python3','-I','-B','/test-client.py']

def browser_plan():
    return browser_plan_for(SESSION,CODE)

def display_evidence(uid,expected_comm='Xorg'):
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():continue
        try:
            fields=dict(line.split(':',1) for line in (path/'status').read_text().splitlines() if ':' in line)
            if int(fields['Uid'].split()[0])!=uid or (path/'comm').read_text().strip()!=expected_comm:continue
            if not all(int(fields[name].strip(),16)==((1<<1)|(1<<26)) for name in ('CapEff','CapPrm','CapInh','CapBnd','CapAmb')):continue
            if not all(os.readlink(path/'ns'/name)!=os.readlink('/proc/self/ns/'+name) for name in ('mnt','pid','net')):continue
            if [line.split(':',1)[0].strip() for line in (path/'net/dev').read_text().splitlines() if ':' in line]!=['lo']:continue
            if any((path/'root'/name).exists() for name in ('srv','mnt','home/sonic','root','run/dbus/system_bus_socket','run/systemd/private')):continue
            return True
        except (OSError,KeyError,ValueError):continue
    return False

def terminate(process):
    if process is None or process.poll() is not None:return
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:return
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=5)

def probe():
    preflight();user=ensure_display_account();browser=account('steve-portal')
    SESSION.mkdir(mode=0o710);os.chown(SESSION,0,browser.pw_gid);SESSION.chmod(0o710)
    folder=SESSION/'server-code';folder.mkdir(mode=0o755);folder.chmod(0o755)
    write(folder/'display_exec.py',guard.root_file(Path(__file__).parent/'display_exec.py'))
    write(SESSION/'touch_fixture.py',guard.root_file(Path(__file__).parent/'touch_fixture.py'))
    write(SESSION/'xorg-portal.conf',display.CONFIG)
    write(SESSION/'passwd',f'steve-portal:x:{browser.pw_uid}:{browser.pw_gid}:Browser:/tmp/home:/usr/sbin/nologin\nsteve-portal-display:x:{user.pw_uid}:{user.pw_gid}:Display:/nonexistent:/usr/sbin/nologin\n'.encode())
    write(SESSION/'group',f'steve-portal:x:{browser.pw_gid}:\nsteve-portal-display:x:{user.pw_gid}:\n'.encode())
    for name,data in [('nsswitch.conf',b'passwd: files\ngroup: files\nhosts: files\n'),('hosts',b'127.0.0.1 localhost\n::1 localhost\n'),('resolv.conf',b'nameserver 127.0.0.1\n')]:write(SESSION/name,data)
    folder=SESSION/'x-sockets';folder.mkdir(mode=0o1777);folder.chmod(0o1777)
    write(SESSION/'xauth',b'',0o600)
    guard.run('/usr/bin/xauth','-f',str(SESSION/'xauth'),'add',':152','MIT-MAGIC-COOKIE-1',secrets.token_hex(16));(SESSION/'xauth').chmod(0o444)
    xserver=client=log=None;error=None;result={'state':'physical-browser-test-needs-review','machine':os.uname().machine,'guestNetworkSwitchPerformed':False,'displayServerIsolated':False}
    try:
        guard.prepare(json.loads(guard.root_file(DISPLAY_STATUS,4096)))
        log=(guard.INPUT/'xserver.log').open('xb')
        xserver=subprocess.Popen(display.physical_plan(SESSION),stdout=log,stderr=log,start_new_session=True)
        deadline=time.monotonic()+15;socket_path=SESSION/'x-sockets/X152'
        while not socket_path.exists():
            if xserver.poll() is not None or time.monotonic()>=deadline:raise RuntimeError('isolated-physical-xserver-not-ready')
            time.sleep(.1)
        info=socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=user.pw_uid:raise ValueError('own-isolated-display-socket-required')
        socket_path.chmod(0o666)
        if not display_evidence(user.pw_uid):raise ValueError('physical-display-isolation-evidence-missing')
        result['displayServerIsolated']=True
        client=subprocess.Popen(browser_plan(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
        deadline=time.monotonic()+135
        while client.poll() is None:
            if time.monotonic()>=deadline or xserver.poll() is not None:raise RuntimeError('physical-browser-lifetime-ended')
            if guard.run('/usr/bin/systemctl','show','frameos.service','--property=ActiveState','--value')=='active':raise RuntimeError('slideshow-restarted-closing-test')
            time.sleep(.2)
        stdout,stderr=client.communicate(timeout=5)
        write(guard.INPUT/'browser.log',(stdout+stderr).encode(),0o600)
        line=next((line for line in stdout.splitlines() if line.startswith('STEVE_PHYSICAL_PUBLIC_FIXTURE_RESULT ')),None)
        if client.returncode or line is None:raise RuntimeError('physical-browser-client-needs-review')
        receipt=json.loads(line.split(' ',1)[1]);result['browserChecks']=receipt
        if receipt!={'done':True,'failed':False,'expired':False}:raise RuntimeError('physical-browser-done-not-confirmed')
        result['state']='physical-browser-done-slideshow-recovered-owner-touch-confirmation-pending'
    except BaseException as exc:
        error=exc;result['errorCategory']=type(exc).__name__
    finally:
        terminate(client);terminate(xserver)
        if log is not None:log.close()
        try:result.update(guard.recover())
        except BaseException as exc:error=exc;result['state']='physical-display-recovery-needs-attention';result['recoveryErrorCategory']=type(exc).__name__
        guard.atomic(guard.STATUS,result,0o644)
    if error is not None:raise RuntimeError('physical-browser-test-needs-private-diagnostic-review') from error

def main():
    if os.geteuid()!=0:raise PermissionError('owner-terminal-root-required')
    os.umask(0o077)
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-physical-test-interrupted')))
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('run','recover'));action=parser.parse_args().action
    if action=='recover':
        result=guard.recover()
        if result.get('recoveryNeeded'):
            state='interrupted-physical-test-slideshow-restored' if result.get('slideshowRecovered') else 'interrupted-physical-test-display-claim-released'
            guard.atomic(guard.STATUS,{'state':state,**result},0o644)
    else:probe()

if __name__=='__main__':main()

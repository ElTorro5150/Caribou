"""Fixed owner-root launcher for an OFFSCREEN, no-Internet public fixture.

No import side effects. Not a display/Wi-Fi session launcher or public browser.
Delivery pins four public code files; all private test keys live only in /run.
"""
import ctypes,grp,hashlib,json,os,pathlib,pwd,secrets,signal,socket,stat,subprocess,time
P=pathlib.Path
CODE=P('/usr/local/libexec/steve-portal-headless-v1')
RUN=P('/run/steve-portal-headless-v1')
STATUS=P('/run/steve-portal-headless-v1-status.json')
CODE_HASHES={}
FILES={'renderer.py','browser_policy.py','proxy_transport.py','probe_client.py'}

def require_no_new_privileges():
    # Linux 4.9 enforces this flag but does not expose NoNewPrivs in proc/status.
    # Require it in the root launcher itself before any child is created. Kernel
    # fork/clone/exec inheritance cannot clear it. Do not infer it from Seccomp.
    if ctypes.CDLL(None,use_errno=True).prctl(39,0,0,0,0)!=1:
        raise ValueError('launcher-no-new-privileges-required')
    return True

def descendant_of(pid,ancestor,read_status=None):
    read_status=read_status or (lambda n:P('/proc',str(n),'status').read_text())
    seen=set()
    for _ in range(64):
        if pid==ancestor:return True
        if pid<=1 or pid in seen:return False
        seen.add(pid)
        try:
            fields=dict(line.split(':',1) for line in read_status(pid).splitlines() if ':' in line)
            pid=int(fields['PPid'].strip())
        except (OSError,ValueError,KeyError):return False
    return False

def web_process_evidence(fields,namespaces,ui_namespaces,descendant,launcher_nnp):
    # Every returned flag belongs to the SAME observed WebKit process. An
    # explicit contradictory proc value is refused even on newer kernels.
    nnp=launcher_nnp and descendant and fields.get('NoNewPrivs','1').strip()=='1'
    return {'webProcessSeccomp':fields.get('Seccomp','').strip()=='2' and descendant,
            'webProcessNoNewPrivileges':nnp,
            'webProcessMountNamespace':namespaces['mnt']!=ui_namespaces['mnt'],
            'webProcessPidNamespace':namespaces['pid']!=ui_namespaces['pid']}

def write(path,data,mode=0o644):
    with path.open('xb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
def check_code():
    if set(CODE_HASHES)!=FILES:raise ValueError('exact-public-probe-inventory-required')
    for directory in (CODE,*CODE.parents):
        info=directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-public-code-directory-required')
    if {path.name for path in CODE.iterdir()}!=FILES:raise ValueError('unexpected-probe-file')
    for name in FILES:
        path=CODE/name;info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o644 or info.st_size>65536:
            raise ValueError('trusted-public-code-required')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=CODE_HASHES[name]:raise ValueError('public-probe-code-pin-mismatch')
def account():
    try:user=pwd.getpwnam('steve-portal')
    except KeyError:
        subprocess.run(['/usr/sbin/useradd','--system','--user-group','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','steve-portal'],check=True,capture_output=True)
        user=pwd.getpwnam('steve-portal')
    if user.pw_uid in (0,1000) or user.pw_gid==0 or user.pw_dir!='/nonexistent' or user.pw_shell!='/usr/sbin/nologin':
        raise ValueError('dedicated-unprivileged-probe-account-required')
    if grp.getgrgid(user.pw_gid).gr_name!='steve-portal' or set(os.getgrouplist(user.pw_name,user.pw_gid))!={user.pw_gid}:
        raise ValueError('probe-account-must-have-no-extra-authority')
    fields=subprocess.check_output(['/usr/bin/passwd','-S','steve-portal'],text=True).split()
    if len(fields)<2 or fields[:2]!=['steve-portal','L']:raise ValueError('locked-probe-account-required')
    return user

def fixture_permissions(directory,user):
    # The installer's 077 umask must not hide PUBLIC test certificates from
    # the isolated user. Synthetic private server keys remain user-only.
    for name in ('leaf.crt','untrusted.crt'):(directory/name).chmod(0o644)
    for name in ('leaf.key','untrusted.key'):
        (directory/name).chmod(0o400);os.chown(directory/name,user.pw_uid,user.pw_gid)

def probe():
    if os.geteuid()!=0:raise PermissionError('owner-root-authentication-required')
    launcher_nnp=require_no_new_privileges()
    check_code()
    if RUN.exists() or RUN.is_symlink() or STATUS.exists() or STATUS.is_symlink():raise ValueError('existing-probe-state-refused')
    memory={line.split(':',1)[0]:line.split(':',1)[1].split()[0] for line in P('/proc/meminfo').read_text().splitlines() if ':' in line}
    if int(memory['MemAvailable'])<512*1024:raise ValueError('offscreen-test-memory-reserve-required')
    if P('/tmp/.X11-unix/X149').exists() or P('/tmp/.X149-lock').exists():raise ValueError('existing-private-test-display-refused')
    user=account();RUN.mkdir(mode=0o710);RUN.chmod(0o710);os.chown(RUN,0,user.pw_gid)
    fixture=RUN/'fixture';fixture.mkdir(mode=0o755);fixture.chmod(0o755)
    process=None;xvfb=None;log=None;previous_handler=signal.getsignal(signal.SIGTERM)
    observed={'webProcessSeccomp':False,'webProcessNoNewPrivileges':False,'webProcessMountNamespace':False,'webProcessPidNamespace':False}
    try:
        signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(InterruptedError('bounded-probe-interrupted')))
        def openssl(*arguments):
            subprocess.run(['/usr/bin/openssl',*arguments],check=True,capture_output=True,timeout=30)
        openssl('req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-days','1','-subj','/CN=PUBLIC-OFFSCREEN-FIXTURE-ROOT','-addext','basicConstraints=critical,CA:TRUE','-keyout',str(RUN/'ca-private.key'),'-out',str(RUN/'ca.crt'))
        openssl('req','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-subj','/CN=portal.example','-keyout',str(fixture/'leaf.key'),'-out',str(RUN/'leaf.csr'))
        write(RUN/'leaf.ext',b'subjectAltName=DNS:portal.example\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n')
        openssl('x509','-req','-in',str(RUN/'leaf.csr'),'-CA',str(RUN/'ca.crt'),'-CAkey',str(RUN/'ca-private.key'),'-CAcreateserial','-days','1','-extfile',str(RUN/'leaf.ext'),'-out',str(fixture/'leaf.crt'))
        openssl('req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-days','1','-subj','/CN=untrusted.example','-addext','subjectAltName=DNS:untrusted.example','-keyout',str(fixture/'untrusted.key'),'-out',str(fixture/'untrusted.crt'))
        fixture_permissions(fixture,user)
        write(RUN/'ca-bundle.crt',P('/etc/ssl/certs/ca-certificates.crt').read_bytes()+(RUN/'ca.crt').read_bytes())
        write(RUN/'passwd',f'steve-portal:x:{user.pw_uid}:{user.pw_gid}:Isolated browser:/tmp/home:/usr/sbin/nologin\n'.encode())
        write(RUN/'group',f'steve-portal:x:{user.pw_gid}:\n'.encode())
        write(RUN/'nsswitch.conf',b'passwd: files\ngroup: files\nhosts: files\n')
        write(RUN/'hosts',b'127.0.0.1 localhost\n::1 localhost\n')
        write(RUN/'resolv.conf',b'nameserver 127.0.0.1\n')
        auth=RUN/'xauth'
        subprocess.run(['/usr/bin/xauth','-f',str(auth),'add',':149','MIT-MAGIC-COOKIE-1',secrets.token_hex(16)],check=True,capture_output=True)
        auth.chmod(0o400);os.chown(auth,user.pw_uid,user.pw_gid)
        log=(RUN/'xvfb.log').open('xb')
        xvfb=subprocess.Popen(['/usr/sbin/runuser','-u','steve-portal','--','/usr/bin/Xvfb',':149','-screen','0','1024x600x24','-nolisten','tcp','-auth',str(auth)],stdout=log,stderr=log)
        for _ in range(100):
            if P('/tmp/.X11-unix/X149').exists():break
            if xvfb.poll() is not None:raise ValueError('offscreen-display-start-failed')
            time.sleep(.05)
        if not P('/tmp/.X11-unix/X149').exists():raise ValueError('offscreen-display-not-ready')
        args=['/usr/sbin/runuser','-u','steve-portal','--','/usr/bin/bwrap','--unshare-all','--new-session','--die-with-parent','--cap-drop','ALL','--clearenv']
        for name in ('bin','sbin','lib','share'):args+=['--ro-bind','/usr/'+name,'/usr/'+name]
        for name in ('bin','sbin','lib'):args+=['--symlink','usr/'+name,'/'+name]
        if P('/usr/lib64').is_dir():args+=['--ro-bind','/usr/lib64','/usr/lib64','--symlink','usr/lib64','/lib64']
        args+=['--proc','/proc','--dev','/dev','--tmpfs','/tmp','--tmpfs','/run','--dir','/tmp/home','--dir','/etc']
        for name in ('block','bus','class','dev','devices'):args+=['--dir','/sys/'+name]
        for name in ('passwd','group','nsswitch.conf','hosts','resolv.conf'):args+=['--ro-bind',str(RUN/name),'/etc/'+name]
        args+=['--ro-bind','/etc/fonts','/etc/fonts','--ro-bind','/etc/ssl/certs','/etc/ssl/certs','--ro-bind',str(RUN/'ca-bundle.crt'),'/etc/ssl/certs/ca-certificates.crt',
               '--ro-bind',str(CODE),'/app','--ro-bind',str(fixture),'/test-fixture','--ro-bind',str(auth),'/run/xauth','--ro-bind','/tmp/.X11-unix/X149','/tmp/.X11-unix/X149']
        environment={'PATH':'/usr/bin:/bin','HOME':'/tmp/home','DISPLAY':':149','XAUTHORITY':'/run/xauth','GDK_BACKEND':'x11','LIBGL_ALWAYS_SOFTWARE':'1','WEBKIT_DISABLE_DMABUF_RENDERER':'1'}
        for name,value in environment.items():args+=['--setenv',name,value]
        args+=['--','/usr/bin/python3','-I','-B','/app/probe_client.py']
        process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
        ui_namespace=None;until=time.monotonic()+115
        while process.poll() is None and time.monotonic()<until:
            records=[]
            for entry in P('/proc').iterdir():
                if not entry.name.isdigit():continue
                try:
                    fields=dict(line.split(':',1) for line in (entry/'status').read_text().splitlines() if ':' in line)
                    if int(fields['Uid'].split()[0])!=user.pw_uid:continue
                    comm=(entry/'comm').read_text().strip();records.append((entry,comm,fields))
                    if comm.startswith('python'):ui_namespace={name:os.readlink(entry/'ns'/name) for name in ('mnt','pid')}
                except (OSError,ValueError):continue
            if ui_namespace:
                for entry,comm,fields in records:
                    if not comm.startswith('WebKitWeb'):continue
                    try:
                        namespaces={name:os.readlink(entry/'ns'/name) for name in ('mnt','pid')}
                        evidence=web_process_evidence(fields,namespaces,ui_namespace,descendant_of(int(entry.name),os.getpid()),launcher_nnp)
                        if all(evidence.values()):observed.update(evidence)
                    except OSError:pass
            time.sleep(.1)
        stdout,stderr=process.communicate(timeout=10)
        write(RUN/'child.log',(stdout+stderr).encode(),0o600)
        if process.returncode or not all(observed.values()):raise ValueError('offscreen-renderer-or-process-isolation-failed')
        line=next((line for line in stdout.splitlines() if line.startswith('STEVE_OFFSCREEN_PUBLIC_FIXTURE_RESULT ')),None)
        if line is None:raise ValueError('offscreen-fixture-receipt-missing')
        checks=json.loads(line.split(' ',1)[1])
        if checks.get('expired') or checks.get('failed') or not all(value is True for name,value in checks.items() if name!='expired'):
            raise ValueError('offscreen-fixture-receipt-failed')
        report={'state':'complete-offscreen-browser-synthetic-isolation-test-pass','machine':os.uname().machine,
                **observed,'launcherNoNewPrivileges':launcher_nnp,
                'noNewPrivilegesEvidence':'launcher-prctl-and-immutable-inheritance-with-observed-process-ancestry',
                'checks':checks,'screenTakeoverPerformed':False,'guestNetworkSwitchPerformed':False,'ownerInputsUsed':False}
        STATUS.write_text(json.dumps(report)+'\n');STATUS.chmod(0o644)
        print('PASS: offscreen synthetic browser, keyboard, TLS and isolation; no screen takeover or Wi-Fi switch')
    except BaseException:
        STATUS.write_text(json.dumps({'state':'offscreen-browser-test-needs-review','launcherNoNewPrivileges':launcher_nnp,
                                     **observed,'childExitCode':process.returncode if process is not None else None,
                                     'screenTakeoverPerformed':False,'guestNetworkSwitchPerformed':False})+'\n');STATUS.chmod(0o644)
        raise
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        if xvfb is not None:
            xvfb.terminate()
            try:xvfb.wait(timeout=10)
            except subprocess.TimeoutExpired:xvfb.kill();xvfb.wait()
        if log is not None:log.close()
        for path in (RUN/'ca-private.key',fixture/'leaf.key',fixture/'untrusted.key'):
            if path.is_file() and not path.is_symlink():path.unlink()
        signal.signal(signal.SIGTERM,previous_handler)

"""Reviewed root helper upgrade; no service restart or power action during install."""
import hashlib,json,os,secrets,stat,subprocess,tempfile
from pathlib import Path
STAGE=Path('/mnt/frameos/experiments/ssmp-polish-20261020/admin')
HELPER=Path('/usr/local/libexec/steve-system-control.py')
BROKER=Path('/usr/local/libexec/steve-system-broker.py')
MARKER=Path('/etc/steve-system-control.json')
OLD={str(HELPER):'cb9d85cb027d4a133fb31860b2c0d8757e6ac166f7fd07521b070daaadbb3521',str(BROKER):'509d8e657d758ae04b6796e961fd456be5a04f6f069ee3f24c69c8786bf49197'}
NEW={'steve-system-control.py': '927684f7fad24d4e0751ae788ed4b017a0a6ab3f821ed1f1b76e2bb335b471e8', 'steve-system-broker.py': '99e5516264d2f29faf7892c882848b09a76b4ab0b4766b0c4d952326b51f26bd'}

def trusted(path):
    for parent in path.parents:
        info=parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('unsafe_parent')
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_nlink!=1:raise ValueError('unsafe_target')


def atomic(path,data,mode=0o644):
    name=path.with_name(path.name+'.upgrade-'+secrets.token_hex(8))
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    try:
        with os.fdopen(fd,'wb') as source:source.write(data);source.flush();os.fsync(source.fileno())
        os.replace(name,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:name.unlink(missing_ok=True)


def main():
    if os.geteuid()!=0:raise ValueError('owner_sudo_required')
    saved={}
    for path in (HELPER,BROKER,MARKER):trusted(path);saved[path]=path.read_bytes()
    for path,expected in OLD.items():
        if hashlib.sha256(saved[Path(path)]).hexdigest()!=expected:raise ValueError('existing_helper_changed')
    marker=json.loads(saved[MARKER])
    if marker!={'version':2,'transport':'unix-socket','helperSha256':OLD[str(HELPER)],'brokerSha256':OLD[str(BROKER)]}:raise ValueError('existing_marker_changed')
    materials={}
    for name,expected in NEW.items():
        source=(STAGE/name).read_bytes()
        if hashlib.sha256(source).hexdigest()!=expected:raise ValueError('staged_source_changed')
        materials[name]=source
    state=Path('/var/lib/steve-system-control');info=state.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o777!=0o700:raise ValueError('unsafe_action_state')
    backup=Path(tempfile.mkdtemp(prefix='steve-uploader-control-before-',dir='/root'))
    for path,data in saved.items():atomic(backup/path.name,data,0o600)
    try:
        atomic(HELPER,materials[HELPER.name]);atomic(BROKER,materials[BROKER.name])
        for action in ('restart-frameos','restart-uploader','reboot','shutdown'):
            result=subprocess.run(['/usr/bin/python3','-I','-B',str(HELPER),action,'--dry-run'],capture_output=True,text=True,timeout=5,check=True)
            parsed=json.loads(result.stdout)
            if parsed.get('ok') is not True or parsed.get('dryRun') is not True:raise ValueError('dry_run_failed')
        subprocess.run(['/usr/bin/systemd-analyze','verify','/etc/systemd/system/steve-system-control.socket','/etc/systemd/system/steve-system-control@.service'],capture_output=True,timeout=10,check=True)
        atomic(MARKER,json.dumps({'version':3,'transport':'unix-socket','helperSha256':NEW[HELPER.name],'brokerSha256':NEW[BROKER.name]},sort_keys=True).encode())
        # Probe as sonic through the existing socket. No action request is sent.
        probe="import json,socket;s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);s.settimeout(10);s.connect('/run/steve-system-control.sock');s.sendall(b'{\\\"probe\\\":true}\\n');r=json.loads(s.recv(4096));assert r=={'ok':True,'probe':True};s.close()"
        subprocess.run(['/usr/sbin/runuser','-u','sonic','--','/usr/bin/setpriv','--no-new-privs','/usr/bin/python3','-I','-B','-c',probe],capture_output=True,timeout=15,check=True)
    except Exception:
        for path,data in saved.items():atomic(path,data)
        raise
    print('PASS: fixed uploader restart control installed; existing action state and rollback originals retained')
    print('No restart, reboot, power action, sudoers, enrollment, TLS or Tailscale change performed')

if __name__=='__main__':
    try:main()
    except Exception as error:
        safe={'owner_sudo_required','unsafe_parent','unsafe_target','existing_helper_changed','existing_marker_changed','staged_source_changed','unsafe_action_state','dry_run_failed'}
        print('FAIL: uploader-control upgrade refused/rollback attempted; category='+(str(error) if str(error) in safe else type(error).__name__))
        raise SystemExit(1)

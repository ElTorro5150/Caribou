"""Stage portable opt-in support materials only; never enroll or publish."""
import ast
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

ROOT=Path('/mnt/candidate')


def main(source):
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    def query(*args):return subprocess.check_output(args,text=True).strip()
    if ROOT.is_symlink() or query('findmnt','-nro','SOURCE',str(ROOT))!='/dev/vdc' or query('blockdev','--getro','/dev/vdb')!='1':raise ValueError('identified-candidate-and-readonly-donor-required')
    if query('systemctl','show','steve-blank-tailscale-stage.service','-p','ActiveState','--value')!='inactive' or query('systemctl','show','steve-blank-tailscale-stage.service','-p','Result','--value')!='success':raise ValueError('finished-blank-tail-stage-required')
    if Path('/root/blank-tailscale-stage.status').read_text().strip()!='TAILSCALE_PINNED_UNENROLLED_USERSPACE_MASKED_NO_KEYS_OR_SERVE':raise ValueError('blank-tail-receipt-required')
    if (ROOT/'etc/systemd/system/tailscaled.service').readlink()!=Path('/dev/null') or list((ROOT/'var/lib/tailscale').iterdir()):raise ValueError('masked-unenrolled-tail-required')
    source=Path(source)
    installer=(source/'scripts/install-steve-remote-support.py').read_bytes()
    pins={}
    for node in ast.parse(installer).body:
        if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name) and node.targets[0].id in ('MATERIALS','SOURCE_HASHES'):
            pins[node.targets[0].id]=ast.literal_eval(node.value)
    if set(pins)!={'MATERIALS','SOURCE_HASHES'}:raise ValueError('reviewed-source-pins-required')
    for name,expected in pins['SOURCE_HASHES'].items():
        p=ROOT/'srv/frameos/steve5150/app/steve5150'/name
        if p.is_symlink() or p.stat().st_uid!=0 or p.stat().st_mode&0o022 or hashlib.sha256(p.read_bytes()).hexdigest()!=expected:raise ValueError('installed-application-source-mismatch')
    files={'install-steve-remote-support.py':installer}
    for name,(_,expected) in pins['MATERIALS'].items():
        data=(source/'scripts'/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=expected:raise ValueError('remote-material-pin-mismatch')
        files[name]=data
    target=ROOT/'usr/share/steve-remote-setup'
    if target.exists() or target.is_symlink():raise ValueError('existing-remote-setup-refused')
    for p in target.parents:
        if p==ROOT.parent:break
        if p.is_symlink() or p.stat().st_uid!=0 or p.stat().st_mode&0o022:raise ValueError('unsafe-material-parent')
    receipt=ROOT/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
    written=[]
    try:
        target.mkdir(mode=0o755)
        for name,data in files.items():
            p=target/name
            with p.open('xb') as out:out.write(data);out.flush();os.fchmod(out.fileno(),0o644);os.fsync(out.fileno())
            written.append(p)
            if p.read_bytes()!=data:raise ValueError('remote-material-readback-failed')
            inventory['artifacts']['usr/share/steve-remote-setup/'+name]=hashlib.sha256(data).hexdigest()
        receipt.write_text(json.dumps(inventory,indent=2)+'\n')
        subprocess.run(['sync','-f',str(ROOT)],check=True)
    except BaseException:
        receipt.write_bytes(saved)
        for p in reversed(written):p.unlink(missing_ok=True)
        target.rmdir()
        raise
    print('PORTABLE_REMOTE_MATERIALS_STAGED_ONLY_NO_IDENTITY_CONFIG_DAEMON_ENROLLMENT_OR_SERVE')


if __name__=='__main__':
    import sys
    main(sys.argv[1])

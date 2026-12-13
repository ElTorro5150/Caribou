"""Offline candidate access policy and root control marker; never enables SSH."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

ROOT=Path('/mnt/candidate')


def main(source):
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    if ROOT.is_symlink() or subprocess.check_output(['findmnt','-nro','SOURCE',str(ROOT)],text=True).strip()!='/dev/vdc':raise ValueError('candidate-required')
    if subprocess.check_output(['blockdev','--getro','/dev/vdb'],text=True).strip()!='1':raise ValueError('read-only-donor-required')
    source=Path(source)
    if (ROOT/'etc/systemd/system/ssh.service').readlink()!=Path('/dev/null') or (ROOT/'var/lib/steve-firstboot/complete.json').exists():raise ValueError('unprovisioned-masked-candidate-required')
    receipt=ROOT/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
    result=ROOT/'etc/steve-access-policy-stage.json'
    if result.exists():raise ValueError('already-staged')
    hashes={}
    for name in ('steve-system-control.py','steve-system-broker.py'):
        p=ROOT/'usr/local/libexec'/name
        if p.is_symlink() or p.stat().st_uid!=0 or p.stat().st_mode&0o022:raise ValueError('unsafe-root-helper')
        hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
        if hashes[name]!=inventory['artifacts']['usr/local/libexec/'+name]:raise ValueError('helper-drift')
    for p in (ROOT/'etc/sudoers.d').iterdir():
        if p.name!='README':raise ValueError('unexpected-factory-sudo-policy')
    files={
        'etc/sudoers':b'Defaults env_reset\nDefaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\nroot ALL=(ALL:ALL) ALL\n%sudo ALL=(ALL:ALL) ALL\nsonic ALL=(ALL:ALL) ALL\n@includedir /etc/sudoers.d\n',
        'etc/ssh/sshd_config':b'Port 22\nHostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nPubkeyAuthentication yes\nUsePAM yes\nAllowUsers sonic\nAuthorizedKeysFile .ssh/authorized_keys\nX11Forwarding no\nSubsystem sftp internal-sftp\n',
        'etc/steve-system-control.json':(json.dumps({'version':3,'transport':'unix-socket','helperSha256':hashes['steve-system-control.py'],'brokerSha256':hashes['steve-system-broker.py']})+'\n').encode(),
        'usr/local/libexec/steve-maintain.py':(source/'image/maintain.py').read_bytes(),
        'usr/lib/steve-firstboot/firstboot_consumer.py':(source/'image/firstboot_consumer.py').read_bytes(),
    }
    before={}
    for name in files:
        p=ROOT/name
        for ancestor in (p,*p.parents):
            if ancestor==ROOT.parent:break
            if ancestor.is_symlink() or ancestor.exists() and (ancestor.stat().st_uid!=0 or ancestor.stat().st_mode&0o022):raise ValueError('unsafe-policy-destination')
        if p.exists():
            if p.stat().st_nlink!=1:raise ValueError('policy-hardlink-refused')
            if name in inventory['artifacts'] and hashlib.sha256(p.read_bytes()).hexdigest()!=inventory['artifacts'][name]:raise ValueError('staged-policy-drift')
            before[name]=(p.read_bytes(),p.stat().st_mode&0o777)
        else:before[name]=None
    try:
        for name,data in files.items():
            p=ROOT/name;temporary=p.with_name(p.name+'.clean-policy-new')
            with temporary.open('xb') as out:
                out.write(data);out.flush();os.fchmod(out.fileno(),0o440 if name=='etc/sudoers' else 0o644);os.fsync(out.fileno())
            os.replace(temporary,p)
            if p.read_bytes()!=data:raise ValueError('policy-readback-failed')
            inventory['artifacts'][name]=hashlib.sha256(data).hexdigest()
        receipt.write_text(json.dumps(inventory,indent=2)+'\n')
        result.write_text(json.dumps({'schema':1,'rootControlMarkerVersion':3,'passwordlessSudo':False,'sshPasswordLogin':False,'sshRootLogin':False,'sshStillMasked':True,'provisioningComplete':False},indent=2)+'\n')
        subprocess.run(['sync','-f',str(ROOT)],check=True)
    except BaseException:
        receipt.write_bytes(saved);result.unlink(missing_ok=True)
        for name,value in before.items():
            p=ROOT/name
            if value is None:p.unlink(missing_ok=True)
            else:p.write_bytes(value[0]);p.chmod(value[1])
        raise
    print('ROOT_CONTROL_MARKER_AND_UNIQUE_PASSWORD_SUDO_KEY_ONLY_SSH_POLICY_STAGED_SSH_REMAINS_MASKED')


if __name__=='__main__':
    import sys
    main(sys.argv[1])

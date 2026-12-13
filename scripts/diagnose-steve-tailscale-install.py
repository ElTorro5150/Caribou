"""Reproduce APT acquisition only; never run dpkg or start a daemon."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SOURCE=Path('/mnt/frameos/experiments/ssmp-polish-20261020/tailscale-install')
PACKAGES={
 'iptables_1.8.9-2_arm64.deb':'5cb1974950a07f89c2d61a20e62d2dbcd882acb6d522d36ad3c690f6f5d3c643',
 'libip6tc2_1.8.9-2_arm64.deb':'f921206811bbda3dfa03995142ee704fd13f2bb07291ed418bd41fbea3a1d8cc',
 'tailscale_1.104.2_arm64.deb':'a093315c34ac7ee1a898b4f2eef4f117f860136dfb8dfbb92a02ca8f7f27c36e'}


def main(check=False):
    material={}
    for name,digest in PACKAGES.items():
        fd=os.open(SOURCE/name,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as f:data=f.read(50*1024*1024)
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('package_checksum_failed')
        material[name]=data
    if check:
        print('PASS: diagnostic package inputs verified; no installation performed')
        return
    if os.geteuid()!=0:raise ValueError('owner_sudo_required')
    before=Path('/var/lib/dpkg/status').read_bytes()
    with tempfile.TemporaryDirectory(prefix='steve-apt-diagnostic-',dir='/run') as folder:
        root=Path(folder)
        paths=[]
        for name,data in material.items():
            p=root/name;p.write_bytes(data);p.chmod(0o600);paths.append(str(p))
        args=['apt-get',
              '--download-only','--no-download','--no-install-recommends','--no-upgrade','--no-remove','--yes','install',*paths]
        result=subprocess.run(args,capture_output=True,text=True,timeout=60,env={**os.environ,'LC_ALL':'C'})
        text=result.stdout+'\n'+result.stderr
        report=Path('/run/steve-tailscale-apt-diagnostic.log')
        fd=os.open(report,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as out:out.write(text)
        print('APT acquisition-only exit:',result.returncode)
        for line in text.splitlines():
            if line.startswith(('E:','W:','Err:')):
                # No recovery data or credentials are read. Suppress any path or
                # repository URL nevertheless, so owner output is safe to share.
                line=re.sub(r'https?://\S+','<repository-url>',line)
                line=re.sub(r'/(?:[^\s,:;]+)','<path>',line)
                print('APT diagnostic:',line[:400])
    after=Path('/var/lib/dpkg/status').read_bytes()
    if before!=after:raise ValueError('package_database_changed_concurrently')
    print('PASS: package database unchanged; no packages installed, daemon start or enrollment')


if __name__=='__main__':
    try:main(sys.argv[1:]==['--check'])
    except Exception as exc:
        print('FAIL: install diagnostic category='+ (str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
        sys.exit(1)

"""Update the offline candidate's verified hostname/mDNS boot gate once."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
from firstboot_files import Files,record


def main(source):
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    def query(*args):return subprocess.check_output(args,text=True).strip()
    if query('findmnt','-nro','SOURCE','/mnt/candidate')!='/dev/vdc' or query('blockdev','--getro','/dev/vdb')!='1':raise ValueError('identified-candidate-required')
    root=Path('/mnt/candidate');source=Path(source)
    if (root/'var/lib/steve-firstboot/complete.json').exists():raise ValueError('unprovisioned-candidate-required')
    receipt=root/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
    files={
        'usr/lib/steve-firstboot/firstboot_consumer.py':(source/'image/firstboot_consumer.py').read_bytes(),
        'etc/systemd/system/steve-firstboot.service':(source/'image/steve-firstboot.service').read_bytes(),
        'etc/systemd/system/avahi-daemon.service.d/steve-firstboot.conf':(source/'image/steve-firstboot-dependency.conf').read_bytes(),
    }
    new_path=root/'etc/systemd/system/avahi-daemon.service.d'
    if new_path.exists() or new_path.is_symlink():raise ValueError('hostname-gate-already-staged')
    new_path.mkdir(mode=0o755)
    tree=Files(root);before={}
    try:
        for name in files:
            value=tree.read(name);before[name]=value
            if value is not None:
                import base64
                if hashlib.sha256(base64.b64decode(value['data'])).hexdigest()!=inventory['artifacts'].get(name):raise ValueError('existing-boot-gate-drift')
        for name,data in files.items():
            tree.write(name,record(data,mode=0o644))
            inventory['artifacts'][name]=hashlib.sha256(data).hexdigest()
        receipt.write_text(json.dumps(inventory,indent=2)+'\n')
        subprocess.run(['sync','-f',str(root)],check=True)
    except BaseException:
        receipt.write_bytes(saved)
        for name,value in before.items():tree.write(name,value)
        new_path.rmdir()
        raise
    finally:tree.close()
    print('HOSTNAME_ACTIVATION_AND_MDNS_FIRSTBOOT_GATE_STAGED_NO_RUNTIME_HOSTNAME_OR_SERVICE_CHANGE')


if __name__=='__main__':
    import sys
    main(sys.argv[1])

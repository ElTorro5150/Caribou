"""Second non-activating clean candidate stage: Caddy, scenes and runtime links."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
from assemble_scenes import assemble

ROOT=Path('/mnt/candidate')


def main(source):
    def query(*args):return subprocess.check_output(args,text=True).strip()
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':raise ValueError('builder-required')
    if ROOT.is_symlink() or query('findmnt','-nro','SOURCE',str(ROOT))!='/dev/vdc' or query('blockdev','--getsize64','/dev/vdc')!='4294967296':raise ValueError('wrong-candidate')
    if query('blockdev','--getro','/dev/vdb')!='1':raise ValueError('donor-must-stay-read-only')
    if query('systemctl','show','steve-clean-caddy-stage.service','-p','ActiveState','--value')!='inactive' or query('systemctl','show','steve-clean-caddy-stage.service','-p','Result','--value')!='success':raise ValueError('completed-caddy-required')
    if Path('/root/caddy-stage.status').read_text().strip()!='SIGNED_CADDY_STAGED_DEFAULT_SERVICE_MASKED_NOT_PROVISIONED':raise ValueError('caddy-receipt-required')
    source=Path(source).resolve(strict=True)
    receipt=ROOT/'etc/steve-appliance-stage.json';saved=receipt.read_bytes();inventory=json.loads(saved)
    result=ROOT/'etc/steve-runtime-assets-stage.json'
    if result.exists():raise ValueError('stage-already-applied')
    def safe(relative):
        p=ROOT/relative
        for part in (p,*p.parents):
            if part==ROOT.parent:break
            if part.is_symlink():raise ValueError('unexpected-symlink')
            if part.exists() and (part.stat().st_uid!=0 or part.stat().st_mode&0o022):raise ValueError('unsafe-code-owner-or-mode')
        return p
    for relative,expected in inventory['artifacts'].items():
        p=safe(relative)
        if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:raise ValueError('existing-stage-drift')
    changed={};new=[];links=[]
    files={}
    for name in ('firstboot_files.py','firstboot_plan.py','firstboot_consumer.py'):
        files['usr/lib/steve-firstboot/'+name]=(source/'image'/name).read_bytes()
    files['usr/lib/steve-firstboot/scenes-template.json']=assemble(source/'scenes')
    caddy=safe('usr/bin/caddy').read_bytes()
    if caddy[:5]!=b'\x7fELF\x02' or caddy[18:20]!=b'\xb7\x00':raise ValueError('aarch64-caddy-required')
    files['srv/frameos/steve5150/bin/caddy']=caddy
    for relative in files:
        p=safe(relative)
        if p.exists() and relative not in inventory['artifacts']:raise ValueError('unexpected-existing-target')
    link_plan={'srv/frameos/current':'/srv/frameos/releases/source-d553cc9a',
               'srv/frameos/releases/source-d553cc9a/state':'/srv/frameos/state/frameos'}
    for relative in link_plan:
        p=ROOT/relative
        if p.exists() or p.is_symlink():raise ValueError('existing-runtime-link-refused')
        safe(str(Path(relative).parent))
    try:
        for relative,data in files.items():
            p=safe(relative);p.parent.mkdir(parents=True,exist_ok=True)
            if p.exists():changed[p]=(p.read_bytes(),p.stat().st_mode&0o777)
            else:new.append(p)
            temp=p.with_name(p.name+'.clean-stage-new')
            with temp.open('xb') as out:
                out.write(data);out.flush();os.fchmod(out.fileno(),0o755 if relative.endswith('/caddy') else 0o644);os.fsync(out.fileno())
            os.replace(temp,p)
            if hashlib.sha256(p.read_bytes()).digest()!=hashlib.sha256(data).digest():raise ValueError('stage-readback-failed')
            inventory['artifacts'][relative]=hashlib.sha256(data).hexdigest()
        for relative,destination in link_plan.items():
            p=ROOT/relative;p.symlink_to(destination);links.append(p)
        receipt.write_text(json.dumps(inventory,indent=2)+'\n')
        result.write_text(json.dumps({'schema':1,'sceneCount':len(json.loads(files['usr/lib/steve-firstboot/scenes-template.json'])),'templateBytes':len(files['usr/lib/steve-firstboot/scenes-template.json']),
                                     'links':link_plan,'caddySha256':hashlib.sha256(caddy).hexdigest(),
                                     'ownerIdentityGenerated':False,'servicesEnabled':False,'imageReady':False},indent=2)+'\n')
        subprocess.run(['sync','-f',str(ROOT)],check=True)
    except BaseException:
        result.unlink(missing_ok=True);receipt.write_bytes(saved)
        for p in reversed(links):p.unlink(missing_ok=True)
        for p in reversed(new):p.unlink(missing_ok=True)
        for p,(data,mode) in changed.items():p.write_bytes(data);p.chmod(mode)
        raise
    print('CADDY_PUBLIC_SCENES_AND_RUNTIME_LINKS_STAGED_NO_OWNER_SETUP_OR_ACTIVATION')


if __name__=='__main__':
    import sys
    main(sys.argv[1])

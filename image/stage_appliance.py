"""Non-activating assembly in the identified disposable public build VM only.

Stages real units/controls/modules with mandatory firstboot dependencies. Does
not write an installation acceptance manifest, completion marker or owner setup,
enable/start services, remove SSH masks or change the live frame.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
from terminal_assets import artifacts as terminal_artifacts

ROOT=Path('/mnt/candidate')


def normalize_app_source(root):
    """Git archives may carry group-write bits; code must remain root-only writable."""
    app=Path(root)/'srv/frameos/steve5150/app'
    entries=[app,*app.rglob('*')]
    for p in entries:
        if p.is_symlink() or p.stat().st_uid!=0 or not (p.is_file() or p.is_dir()):
            raise ValueError('unexpected-application-source-metadata')
        if p.is_file() and p.stat().st_nlink!=1:raise ValueError('application-hardlink-refused')
    changed=0
    for p in entries:
        mode=p.stat().st_mode&0o777
        if mode&0o022:
            p.chmod(mode&~0o022);changed+=1
    return changed


def command(*args):
    return subprocess.check_output(args,text=True).strip()


def main(source):
    if os.geteuid()!=0 or socket.gethostname()!='steve-image-build':
        raise ValueError('identified-disposable-builder-required')
    if ROOT.is_symlink() or command('findmnt','-nro','SOURCE',str(ROOT))!='/dev/vdc' or command('blockdev','--getsize64','/dev/vdc')!='4294967296':
        raise ValueError('fresh-candidate-target-required')
    if command('blockdev','--getro','/dev/vdb')!='1': raise ValueError('public-donor-must-stay-read-only')
    if command('systemctl','show','steve-clean-ssmp-build.service','-p','ActiveState','--value')!='inactive' or command('systemctl','show','steve-clean-ssmp-build.service','-p','Result','--value')!='success':
        raise ValueError('completed-ssmp-stage-required')
    if Path('/root/ssmp-stage.status').read_text().strip()!='SSMP_CODE_AND_VENV_STAGED_NOT_PROVISIONED':
        raise ValueError('completed-ssmp-receipt-required')
    source=Path(source).resolve(strict=True)
    receipt=ROOT/'etc/steve-appliance-stage.json'
    if receipt.exists(): raise ValueError('stage-already-present-inspect-before-retry')
    files=terminal_artifacts(source)
    modules=('bootstrap_config.py','firstboot_files.py','firstboot_plan.py','firstboot_consumer.py','setup_intake.py','setup_media.py','frameos-build-profile.json','steve-firstboot-dependency.conf')
    for name in modules: files['usr/lib/steve-firstboot/'+name]=(source/'image'/name).read_bytes()
    for name in ('steve-firstboot.service','frameos.service'):files['etc/systemd/system/'+name]=(source/'image'/name).read_bytes()
    for name in ('steve5150-app.service','steve5150-caddy.service'): files['etc/systemd/system/'+name]=(source/'deploy/steve5150'/name).read_bytes()
    for name in ('steve-system-control.py','steve-system-broker.py'):files['usr/local/libexec/'+name]=(source/'admin'/name).read_bytes()
    for name in ('steve-system-control.socket','steve-system-control@.service'):
        data=(source/'admin'/name).read_bytes()
        if name.endswith('.socket'):data=data.replace(b'WantedBy=sockets.target',b'WantedBy=multi-user.target')
        files['etc/systemd/system/'+name]=data
    for unit in ('NetworkManager','networking','wpa_supplicant','ssh','avahi-daemon','frameos','steve5150-app','steve5150-caddy','steve-system-control@'):
        files['etc/systemd/system/'+unit+'.service.d/steve-firstboot.conf']=(source/'image/steve-firstboot-dependency.conf').read_bytes()
    # Check every destination before writing any artifact, confining ancestors.
    def target(relative):
        p=ROOT/relative
        for parent in p.parents:
            if parent==ROOT.parent: break
            if parent.is_symlink(): raise ValueError('symlink-parent-refused')
            if parent.exists() and (not parent.is_dir() or parent.stat().st_uid!=0 or parent.stat().st_mode&0o022):
                raise ValueError('unsafe-artifact-parent')
        return p
    for relative in files:
        p=target(relative)
        if p.exists() or p.is_symlink():raise ValueError('existing-artifact-refused')
    directories={'var/lib/steve-firstboot':(0,0,0o700),'var/lib/steve-system-control':(0,0,0o700),
                 'home/sonic/.ssh':(1000,1000,0o700),'srv/assets':(1000,1000,0o700),
                 'srv/frameos/state/steve5150/app':(1000,1000,0o700),
                 'srv/frameos/state/steve5150/staging':(1000,1000,0o700),
                 'srv/frameos/state/steve5150/caddy-data':(1000,1000,0o700),
                 'srv/frameos/state/steve5150/caddy-config':(1000,1000,0o700),
                 'srv/frameos/state/frameos':(1000,1000,0o700)}
    written=[]
    try:
        for relative,data in files.items():
            p=target(relative);p.parent.mkdir(parents=True,exist_ok=True)
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
            written.append(p)
            with os.fdopen(fd,'wb') as out:
                out.write(data);out.flush();os.fsync(out.fileno())
        for relative,(uid,gid,mode) in directories.items():
            p=ROOT/relative
            # Account home and state are intentionally sonic-owned, not code roots.
            for ancestor in (p,*p.parents):
                if ancestor==ROOT.parent:break
                if ancestor.is_symlink():raise ValueError('state-symlink-refused')
                if ancestor.exists() and (not ancestor.is_dir() or ancestor.stat().st_uid not in (0,1000) or ancestor.stat().st_mode&0o022):
                    raise ValueError('unsafe-state-parent')
            p.mkdir(parents=True,exist_ok=True)
            os.chown(p,uid,gid);p.chmod(mode)
        normalize_app_source(ROOT)
        receipt.write_text(json.dumps({'schema':1,'artifacts':{p:hashlib.sha256(d).hexdigest() for p,d in files.items()},
                                      'provisioningComplete':False,'servicesEnabled':False,'acceptanceManifestWritten':False},indent=2)+'\n')
        subprocess.run(['sync','-f',str(ROOT)],check=True)
    except BaseException:
        receipt.unlink(missing_ok=True)
        for path in reversed(written):path.unlink(missing_ok=True)
        raise
    print('REAL_APPLIANCE_UNITS_AND_MODULES_STAGED_NO_ACTIVATION_OR_ACCEPTANCE_MANIFEST')


if __name__=='__main__':
    import sys
    main(sys.argv[1])

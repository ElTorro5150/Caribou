"""Blocked-until-complete provisioning entry point for the clean image.

Not installed by importing this module. The assembler must supply the private
directories, verified installation manifest and dependency-gated appliance units.
Never invoke this entry point on an existing/provisioned Steve installation.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
from firstboot_files import Files, record
from firstboot_plan import prepare

DONE = 'var/lib/steve-firstboot/complete.json'
JOURNAL = 'var/lib/steve-firstboot/transaction.json'
MANIFEST = 'usr/lib/steve-firstboot/installation.json'
# Additional interpreted screens and backup controls exceed the original
# 256-file budget. The manifest remains byte-bounded by Files.read(), and every
# entry still requires confined paths, trusted metadata and an exact checksum.
MAX_INSTALLATION_FILES = 512
REQUIRED = {
    'usr/local/bin/codex',
    'usr/share/steve-codex-cli/components.json',
    'opt/steve-codex/0.163.0/bin/codex',
    'opt/steve-codex/0.163.0/codex-package.json',
    *('usr/local/libexec/steve-tailnet/'+name for name in (
        'policy.py','controller.py','linux_io.py','broker.py','login.py','inventory.json')),
    *('etc/systemd/system/'+name for name in (
        'steve-tailnet-control.service','steve-tailnet-login.service','steve5150-tailnet.service',
        'tailscaled.service.d/90-steve-userspace.conf','tailscaled.service.d/95-steve-readiness.conf')),
    *('srv/frameos/steve5150/app/steve5150/'+name for name in (
        'tailscale_control.py','tailnet_wsgi.py','remote_support.py','qr_image.py','vendor/qrcodegen.py')),
    *('usr/local/libexec/steve-backup-panel/'+name for name in (
        'worker.py', 'bundle.py', 'controller.py', 'restore_policy.py',
        'restore_transaction.py', 'storage.py', 'linux_adapter.py',
        'button_request.py', 'commission.py', 'enrollment.py', 'inventory.json')),
    *('etc/systemd/system/'+name for name in (
        'steve-backup-recover.service', 'steve-backup-post.service',
        'steve-backup-button.path', 'steve-backup-status.path')),
    'etc/profile.d/steve-terminal.sh',
    'usr/share/steve-terminal/init.bash',
    'usr/share/steve-terminal/highlight.py',
    'usr/share/steve-terminal/blesh/ble.sh',
    'srv/frameos/releases/source-d553cc9a/frameos',
    'usr/bin/python3.11',
    'srv/frameos/steve5150/app/steve5150/wsgi.py',
    'srv/frameos/steve5150/app/steve5150/db.py',
    'srv/frameos/steve5150/bin/caddy',
    'usr/local/libexec/steve-system-broker.py',
    'usr/local/libexec/steve-system-control.py',
    'etc/steve-system-control.json',
    'etc/systemd/system/steve-firstboot.service',
    'etc/systemd/system/steve5150-app.service',
    'etc/systemd/system/steve5150-caddy.service',
    'etc/systemd/system/frameos.service',
    'etc/systemd/system/steve-system-control.socket',
    'etc/systemd/system/steve-system-control@.service',
    'usr/lib/steve-firstboot/frameos-build-profile.json',
    'usr/lib/steve-firstboot/scenes-template.json',
}
GATED_UNITS=('NetworkManager','networking','wpa_supplicant','ssh','avahi-daemon','frameos','steve5150-app','steve5150-caddy','steve-system-control@')
REQUIRED |= {'etc/systemd/system/'+unit+'.service.d/steve-firstboot.conf' for unit in GATED_UNITS}
GATE_BYTES=(Path(__file__).with_name('steve-firstboot-dependency.conf')).read_bytes()
DONE_BYTES = b'{"schema":1,"state":"provisioned"}\n'
READY='run/steve-provisioned'
READY_BYTES=b'private-setup-complete\n'


def private(value):
    if value is None or value['uid'] != 0 or value['mode'] != 0o600:
        raise ValueError('private-root-record-required')
    return base64.b64decode(value['data'],validate=True)


def completed(tree):
    value = tree.read(DONE)
    if value is None:
        return False
    if private(value) != DONE_BYTES:
        raise ValueError('completion-marker-needs-review')
    return True


def apply_system_hostname(root='/',setter=None):
    """Activate the persisted strict hostname before networking/mDNS may start."""
    tree=Files(root)
    try:value=tree.read('etc/hostname')
    finally:tree.close()
    if value is None or value['uid']!=0 or value['mode']!=0o644:
        raise ValueError('trusted-persisted-hostname-required')
    name=base64.b64decode(value['data']).decode('ascii').removesuffix('\n')
    if not re.fullmatch('[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?',name):
        raise ValueError('invalid-persisted-hostname')
    if setter is None:setter=socket.sethostname
    if socket.gethostname()!=name:setter(name.encode('ascii'))


def publish_boot_readiness(root='/'):
    """Publish only a nonsecret root-owned per-boot readiness flag for services."""
    tree=Files(root)
    try:
        if not completed(tree):raise ValueError('private-provisioning-not-complete')
        tree.write(READY,record(READY_BYTES,mode=0o644))
        if tree.read(READY)!=record(READY_BYTES,mode=0o644):raise ValueError('boot-readiness-readback-failed')
    finally:tree.close()


def verify_installation(tree):
    manifest = json.loads(private(tree.read(MANIFEST)))
    if not isinstance(manifest,dict) or set(manifest) != {'schema','files'} or type(manifest['schema']) is not int or manifest['schema'] != 1:
        raise ValueError('invalid-installation-manifest')
    files = manifest['files']
    if not isinstance(files,dict) or not REQUIRED <= set(files) or len(files) > MAX_INSTALLATION_FILES:
        raise ValueError('incomplete-installation-manifest')
    for relative, expected in files.items():
        # Files.parent confines names; binary contents can exceed its small-record
        # limit, so stream through the pinned descriptor instead of reading logs.
        directory, name = tree.parent(relative)
        try:
            fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
            try:
                import stat
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
                    raise ValueError('unsafe-installed-artifact')
                digest=hashlib.sha256()
                while True:
                    chunk=os.read(fd,1024*1024)
                    if not chunk: break
                    digest.update(chunk)
                if digest.hexdigest() != expected:
                    raise ValueError('installed-artifact-mismatch')
            finally: os.close(fd)
        finally: os.close(directory)
    for unit in GATED_UNITS:
        value=tree.read('etc/systemd/system/'+unit+'.service.d/steve-firstboot.conf')
        if base64.b64decode(value['data']) != GATE_BYTES:
            raise ValueError('service-provisioning-gate-mismatch')
    marker=json.loads(base64.b64decode(tree.read('etc/steve-system-control.json')['data']))
    if marker!={'version':3,'transport':'unix-socket',
                'helperSha256':files['usr/local/libexec/steve-system-control.py'],
                'brokerSha256':files['usr/local/libexec/steve-system-broker.py']}:
        raise ValueError('root-control-capability-marker-mismatch')


def new_host_identity():
    with tempfile.TemporaryDirectory(prefix='steve-host-identity-') as name:
        path=Path(name)/'host'
        subprocess.run(['/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-C','','-f',str(path)],
                       check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        private_key=path.read_bytes()
        public_key=path.with_suffix('.pub').read_bytes()
        derived=subprocess.run(['/usr/bin/ssh-keygen','-y','-f',str(path)],check=True,
                               stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30).stdout
        if derived.split()[:2] != public_key.split()[:2]:
            raise ValueError('generated-host-key-mismatch')
        return {'etc/ssh/ssh_host_ed25519_key':record(private_key),
                'etc/ssh/ssh_host_ed25519_key.pub':record(public_key,mode=0o644)}


def provision(root, raw, profile_path=None, fault=None, recovery=None):
    if os.geteuid() != 0:
        raise ValueError('root-required')
    from bootstrap_config import parse
    recovery_files = None
    tree=Files(root)
    try:
        if completed(tree):
            # Never replay initial settings over legitimate later owner changes.
            return 'already-provisioned'
        verify_installation(tree)
        if tree.read(JOURNAL) is not None:
            identity=None
        else:
            setup = parse(raw)
            for relative in ('etc/ssh/ssh_host_ed25519_key','etc/ssh/ssh_host_ed25519_key.pub'):
                if tree.read(relative) is not None:
                    raise ValueError('inherited-host-identity-refused')
            if setup.identity_recovery is None:
                if recovery is not None:raise ValueError('unselected-identity-recovery-refused')
                identity=new_host_identity()
            else:
                from identity_recovery import recovered_plan, prepare_destinations, SSH_PRIVATE, SSH_PUBLIC
                recovered = recovered_plan(root,recovery,setup.identity_recovery,setup.hostname)
                prepare_destinations(tree)
                for relative in recovered:
                    if tree.read(relative) is not None:
                        raise ValueError('fresh-identity-destination-required')
                identity={path:recovered.pop(path) for path in (SSH_PRIVATE,SSH_PUBLIC)}
                recovery_files=recovered
    finally: tree.close()
    if profile_path is None:profile_path=Path(root)/'usr/lib/steve-firstboot/frameos-build-profile.json'
    prepare(root,raw,profile_path=profile_path,fault=fault,identity_files=identity,recovery_files=recovery_files)
    tree=Files(root)
    try:
        verify_installation(tree)
        journal=json.loads(private(tree.read(JOURNAL)))
        if journal.get('state') != 'files-committed':
            raise ValueError('files-not-committed')
        paths={item['path'] for item in journal['files']}
        if not {'etc/ssh/ssh_host_ed25519_key','etc/ssh/ssh_host_ed25519_key.pub'} <= paths:
            raise ValueError('host-identity-missing-from-transaction')
        if 'srv/frameos/releases/source-d553cc9a/scenes.json' not in paths:
            raise ValueError('provisioned-scenes-missing')
        # Dependency-gated services are still stopped. Durable marker is the last
        # write; no start/reload/unmask command or passwordless sudo is used here.
        tree.write(DONE,record(DONE_BYTES))
        if not completed(tree): raise ValueError('completion-readback-failed')
    finally: tree.close()
    return 'provisioned'


def main():
    if os.geteuid() != 0:
        raise ValueError('root-required')
    tree=Files('/')
    try:
        if completed(tree):
            apply_system_hostname()
            publish_boot_readiness()
            print('Frame already provisioned; owner settings retained.')
            return
    finally: tree.close()
    from setup_media import mounted_setup
    with mounted_setup() as raw:
        from bootstrap_config import parse
        from setup_intake import read_recovery
        provision('/',raw,recovery=read_recovery('/run/steve-setup',parse(raw).identity_recovery))
        apply_system_hostname()
        publish_boot_readiness()
    print('Private first-boot provisioning complete. Remove the setup USB.')


if __name__ == '__main__':
    try: main()
    except Exception:
        raise SystemExit('Frame setup remains blocked. Check the private STEVESETUP USB and installation; no secret details displayed.') from None

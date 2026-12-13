"""Install exact private HTTPS listener/broker; preserve local SSMP and passkeys."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

STAGE=Path(__file__).resolve().parent
LIVE=Path('/srv/frameos/steve5150/app/steve5150')
CONFIG=Path('/etc/steve-remote-support.json')
MATERIALS={'steve-remote-support-broker.py': ('/usr/local/libexec/steve-remote-support-broker.py',
                                    '4c6720ea2e305e53e25b7811b7d64e9bd72c176f0542e6f9954ff20feaf9e6ad'),
 'steve5150-remote.service': ('/etc/systemd/system/steve5150-remote.service',
                              '7c1e2618382e571643bc7d4704e9ff7adb674c0913a730852ba9ec3c706a4db1'),
 'steve-remote-support.service': ('/etc/systemd/system/steve-remote-support.service',
                                  '9153d726b138c5bedf7239b8db72f3796614412ef92ee5cd1b8b802130ed1849')}
SOURCE_HASHES={'frameos_control.py': '022fd2611ad35d9b64f74550d017f1c17f36675b8df6d4db22fbe06ced0f9bad',
 'frame_status.py': '3aac5ec9503070032010461df51c590de771758502fb02175aeba9b928193b11',
 'db.py': 'c9552895eb67266b86cc54cda70904a923100807d66f7d8cf6e3dec10ec8f1ea',
 'remote_support.py': '95dd92786e7caf220340e3f45e7e23a0b327d80674a5845c4a5d0422dea5ee3b',
 'remote_wsgi.py': 'c36307d648a81d4dcf1e405f31972ba59340816d74a38a2a0ed568787cc9e749',
 'support_control.py': 'c5e7160d689b7f12c575b63360778cffc6a3857864c5a0ec04415381e359aed6',
 'app.py': '80f8c06d8ce8498e00592758365778d8ea3f4bdefa863a5dc97cdc91a2d78496',
 'templates/index.html': '60371045368b07bff4ee50b8abff10a6ef6624d52c82d948a8f08ba1cd4572a8',
 'static/steve5150.js': 'e3bba0b33ac837363a055319f5b809978dbfd5ad303bf0f5c74a5238d85eb1dd',
 'diagnostics.py': '814e80db275bc2564ac93c02e867ddcf73c8dccc5635548cd9e95892cf175fb5',
 'storage_status.py': '0800d8fb348e05a4b730a7bf18a604222625bb83a399e32788c3a0756ff6a8a2',
 'static/storage-charts.js': '6a51982ccf2cec40d7cd8120f3c941117d1a16388656604eab2ad70e3745fcf4',
 'static/steve5150.css': '358bcd8349594a7db2896e6001df4fbcd2e3bf559a3d79372cc9423fafcfe17e',
 'backup_panel.py': 'b23fda2df253d1caed5a22a6d7b3edd2721de99903b4f589e32e47839a84716a',
 'backup_status.py': '435ad07384302b8273b27d312bc5628dd67481906460c0fb8dfec90a82be1167',
 'tailscale_control.py': 'd2521273b43fe9dd98a71595ceff5e5da4c649dd69ab9c196cd7fb5d45471b28',
 'tailnet_wsgi.py': 'b6465da1adf8db815bfd57b27b4b9e0e525d41cad8954301d9f2f85e04ccc75c',
 'qr_image.py': '3800862a2b27d99e2138584defff8e5369a0894309f0deb651b8ac922308e1f6',
 'vendor/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
 'vendor/qrcodegen.py': '9f4ed1dd201dcb92b1bc0d6e14f46c754bcff0ce48580c5d7e8ace8f6926c8ef',
 'vendor/PROVENANCE.json': 'f49ad436add88dcbc7c252862335c9177a03d1a652783de371999f3ce1c5bca7'}


def require(value,reason):
    if not value:raise ValueError(reason)


def run(args,timeout=30):
    r=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if r.returncode:
        if os.geteuid()==0:
            fd=os.open('/run/steve-remote-support-install.log',os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as out:
                os.fchmod(out.fileno(),0o600);out.write(r.stdout+'\n'+r.stderr)
        raise ValueError('command_failed_'+Path(args[0]).name)
    return r.stdout


def bytes_checked(path,digest):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as source:
        require(stat.S_ISREG(os.fstat(source.fileno()).st_mode),'nonregular_source')
        data=source.read(1024*1024)
    require(hashlib.sha256(data).hexdigest()==digest,'source_checksum_failed')
    return data


def write_new(path,data,mode):
    # All destination parents are existing root-owned system directories.
    for parent in path.parents:
        info=parent.lstat()
        require(not parent.is_symlink() and info.st_uid==0 and not info.st_mode&0o022,'unsafe_destination_parent')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as out:
        out.write(data);out.flush();os.fsync(out.fileno())


def expect_status(path,code):
    try:r=urllib.request.urlopen('http://127.0.0.1:5152'+path,timeout=5)
    except urllib.error.HTTPError as e:r=e
    with r:require(r.status==code,'remote_authentication_boundary_failed')


def preflight():
    destinations=[CONFIG,*[Path(target) for target,_ in MATERIALS.values()]]
    require(all(not p.exists() and not p.is_symlink() for p in destinations),'already_installed_or_existing_target')
    for unit in ['steve5150-remote.service','steve-remote-support.service']:
        require(run(['/usr/bin/systemctl','show',unit,'--property=LoadState','--value']).strip()=='not-found','existing_unit_refused')
    for name,digest in SOURCE_HASHES.items():bytes_checked(LIVE/name,digest)
    material={name:bytes_checked(STAGE/name,digest) for name,(_,digest) in MATERIALS.items()}
    node=json.loads(run(['/usr/bin/tailscale','status','--json']))
    own=node.get('Self') or {};host=own.get('DNSName','').rstrip('.')
    value={'version':1,'origin':'https://'+host}
    require(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.ts\.net',host) and '..' not in host,'invalid_node_hostname')
    require(node.get('BackendState')=='Running' and 'tag:family-frame' in own.get('Tags',[]) and host in node.get('CertDomains',[]),'tagged_https_identity_not_ready')
    prefs=json.loads(run(['/usr/bin/tailscale','get','--json']))
    require(prefs.get('shields-up') is True and prefs.get('ssh') is False and prefs.get('accept-dns') is False
            and prefs.get('accept-routes') is False and not prefs.get('advertise-routes') and not prefs.get('advertise-exit-node'),'unexpected_network_preferences')
    old_serve=json.loads(run(['/usr/bin/tailscale','serve','status','--json']) or 'null')
    require(old_serve in (None,{}),'existing_serve_configuration_refused')
    with socket.socket() as probe:
        probe.settimeout(1);require(probe.connect_ex(('127.0.0.1',5152))!=0,'remote_port_already_in_use')
    run(['/usr/bin/systemd-analyze','verify',str(STAGE/'steve5150-remote.service'),str(STAGE/'steve-remote-support.service')])
    return value,material


def main(check=False):
    value,material=preflight()
    if check:
        print('PASS: exact sources, tagged HTTPS identity, blocked access, unused loopback port and unit syntax checked')
        print('No service installation, publishing, SSH enablement or incoming access change')
        return
    require(os.geteuid()==0,'owner_sudo_required')
    created=[];serve_touched=False
    try:
        write_new(CONFIG,(json.dumps(value)+'\n').encode(),0o644);created.append(CONFIG)
        for name,(target,digest) in MATERIALS.items():
            path=Path(target);write_new(path,material[name],0o755 if name.endswith('.py') else 0o644);created.append(path)
            bytes_checked(path,digest)
        run(['/usr/bin/systemctl','daemon-reload'])
        run(['/usr/bin/systemctl','enable','--now','steve5150-remote.service'])
        for _ in range(30):
            try:expect_status('/healthz',200);break
            except OSError:time.sleep(.3)
        expect_status('/healthz',200);expect_status('/api/status',401);expect_status('/api/support',401)
        run(['/usr/bin/systemctl','enable','--now','steve-remote-support.service'])
        for _ in range(30):
            if Path('/run/steve-remote-support/control.sock').is_socket():break
            time.sleep(.2)
        require(Path('/run/steve-remote-support/control.sock').is_socket(),'broker_socket_not_ready')
        # This proxy publishes only to the private tailnet, never Funnel.
        serve_touched=True
        run(['/usr/bin/tailscale','serve','--bg','--https=443','http://127.0.0.1:5152'],timeout=60)
        broker_path=Path(MATERIALS['steve-remote-support-broker.py'][0])
        spec=importlib.util.spec_from_file_location('trusted_support_broker',broker_path)
        broker=importlib.util.module_from_spec(spec);spec.loader.exec_module(broker)
        broker.readiness()
        broker.handle({'action':'resume','confirmation':'Resume'})
        result=broker.snapshot()
        require(result.get('ready') and result.get('paused') is False and result.get('sshEnabled') is True,'activation_verification_failed')
        run(['/usr/bin/systemctl','is-active','frameos.service','steve5150-app.service'])
    except Exception:
        # Return to the pre-install blocked state, retaining private failure logs.
        try:
            paused=subprocess.run(['/usr/bin/tailscale','set','--shields-up=true','--ssh=false'],capture_output=True,timeout=15).returncode==0
        except subprocess.SubprocessError:paused=False
        if not paused:
            subprocess.run(['/usr/bin/systemctl','stop','tailscaled.service'],capture_output=True,timeout=20)
        if serve_touched:
            try:subprocess.run(['/usr/bin/tailscale','serve','reset'],capture_output=True,timeout=15)
            except subprocess.SubprocessError:pass
        for unit in ['steve-remote-support.service','steve5150-remote.service']:
            subprocess.run(['/usr/bin/systemctl','disable','--now',unit],capture_output=True,timeout=20)
        for path in reversed(created):path.unlink(missing_ok=True)
        subprocess.run(['/usr/bin/systemctl','daemon-reload'],capture_output=True,timeout=20)
        raise
    print('PASS: private remote listener and restricted control broker installed; HTTPS and sonic-only policy-governed Tailscale SSH enabled')
    print('Local SSMP/passkeys preserved. Remote passkey pairing and phone connection test are still required.')
    print('No public Funnel, subnet routes, exit node, reboot, firmware or kernel changes')


if __name__=='__main__':
    try:
        require(len(sys.argv)==1 or sys.argv[1:]==['--check'],'invalid_arguments')
        main(sys.argv[1:]==['--check'])
    except Exception as exc:
        print('FAIL: remote support install refused or rolled back; category='+ (str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
        sys.exit(1)

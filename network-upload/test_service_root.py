"""Harmless socket/status-only systemd trial in an isolated public builder.

Never sends start, never constructs NetworkManager, never touches hardware.
"""
import json,os,shutil,socket,subprocess,tempfile,time,unittest
from pathlib import Path
ROOT_SYSTEMD=(getattr(os,'geteuid',lambda:-1)()==0 and Path('/run/systemd/system').is_dir())
@unittest.skipUnless(ROOT_SYSTEMD,'Isolated root systemd fixture required')
class ServiceBoundaryTests(unittest.TestCase):
    def test_hardened_socket_status_credential_and_nonroot_denial(self):
        code=Path(__file__).parent
        token='upload-boundary-'+str(os.getpid())
        service=token+'.service';socket_unit=token+'.socket'
        base=Path('/run')/token;units=Path('/run/systemd/system')
        base.mkdir(mode=0o700);self.addCleanup(lambda:shutil.rmtree(base,ignore_errors=True))
        target=Path('/usr/local/libexec')/token
        target.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
        target.mkdir(mode=0o755);self.addCleanup(lambda:shutil.rmtree(target,ignore_errors=True))
        for name in ('model.py','manager.py','probe.py','session_manager.py','session_lifecycle.py','worker.py'):
            shutil.copyfile(code/name,target/name)
        (base/'public-ca-fixture').write_bytes(b'PUBLIC SYNTHETIC CREDENTIAL ONLY')
        (base/'public-ca-fixture').chmod(0o600)
        runtime='/run/'+token+'-runtime';control='/run/'+token+'-control/control.sock'
        runner='''import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import worker
worker.RUN=Path(RUNTIME)
worker.LEASE=worker.RUN/'lease.json'
worker.SOCKET=CONTROL
worker.PROVISIONED=worker.RUN/'synthetic-provisioned'
worker.PROVISIONED.touch(mode=0o600,exist_ok=True)
if sys.argv[1]=='serve':
    assert (Path(os.environ['CREDENTIALS_DIRECTORY'])/'public-ca').read_bytes()==b'PUBLIC SYNTHETIC CREDENTIAL ONLY'
    assert 'NoNewPrivs:\\t1' in Path('/proc/self/status').read_text()
    worker.serve()
else:worker.recover()
'''.replace('RUNTIME',repr(runtime)).replace('CONTROL',repr(control))
        (target/'runner.py').write_text(runner)
        unit=(code/'steve-upload-wifi.service').read_text()
        unit=unit.replace('After=NetworkManager.service steve5150-caddy.service','').replace('Requires=NetworkManager.service steve5150-caddy.service','')
        unit=unit.replace('ConditionPathExists=/run/steve-provisioned','')
        unit=unit.replace('/usr/local/libexec/steve-upload-wifi/worker.py',str(target/'runner.py'))
        unit=unit.replace('RuntimeDirectory=steve-upload-wifi-session','RuntimeDirectory='+token+'-runtime')
        unit=unit.replace('/run/steve-upload-wifi-session',runtime)
        unit=unit.replace('/srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/root.crt',str(base/'public-ca-fixture'))
        listener=(code/'steve-upload-wifi.socket').read_text().replace('/run/steve-upload-wifi/control.sock',control)
        listener=listener.replace('[Socket]','[Socket]\nService='+service)
        def run(*args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=20)
        for name,data in [(service,unit),(socket_unit,listener)]:
            path=units/name
            with path.open('x') as stream:stream.write(data)
        try:
            run('systemctl','daemon-reload');run('systemctl','start',socket_unit)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as peer:
                peer.settimeout(15);peer.connect(control);peer.sendall(b'status\n');value=json.loads(peer.recv(1024))
            self.assertEqual(value,{'state':'idle'})
            self.assertEqual(run('systemctl','is-active',service).stdout.strip(),'active')
            self.assertFalse((Path(runtime)/'lease.json').exists(),'Status must not create network state')
            child="import socket; s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.connect("+repr(control)+")"
            denied=subprocess.run(['runuser','-u','nobody','--','python3','-c',child],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(denied.returncode,0);self.assertIn('PermissionError',denied.stderr)
            run('systemctl','stop',socket_unit,service)
            result=run('systemctl','show',service,'-p','Result','--value').stdout.strip()
            self.assertEqual(result,'success')
        finally:
            subprocess.run(['systemctl','stop',socket_unit,service],capture_output=True,timeout=20)
            for name in (socket_unit,service):(units/name).unlink(missing_ok=True)
            subprocess.run(['systemctl','daemon-reload'],capture_output=True,timeout=20)
            shutil.rmtree(runtime,ignore_errors=True)
            shutil.rmtree(str(Path(control).parent),ignore_errors=True)
if __name__=='__main__':unittest.main()

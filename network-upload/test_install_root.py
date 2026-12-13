import base64,json,os,shutil,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import installer as install
import worker

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Isolated Linux root fixture required')
class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='upload-install-fixture-',dir='/root');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.old=self.root/'chooser.py';self.new=self.root/'addon'/'client.py'
        self.old.write_bytes(b'ORIGINAL');self.old.chmod(0o644)
        self.payload={str(p):{'data':base64.b64encode(data).decode(),'sha256':install.digest(data)} for p,data in [(self.old,b'NEW'),(self.new,b'print("synthetic")')]}
        self.pins={str(self.old):install.digest(b'ORIGINAL')};self.retain=self.root/'retain'
        self.tx=install.Transaction(self.payload,self.pins,self.retain)
    def test_install_readback_and_cross_process_rollback(self):
        self.tx.install();self.assertEqual(self.old.read_bytes(),b'NEW');self.assertTrue(self.new.exists())
        other=install.Transaction(self.payload,self.pins,self.retain);other.load();self.assertTrue(other.rollback())
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL');self.assertFalse(self.new.exists());self.assertFalse(self.new.parent.exists())
        self.assertEqual(self.retain.stat().st_mode&0o777,0o700)
    def test_complete_owner_wrapper_enables_only_socket_without_network_start(self):
        events=[];enabled=[False]
        def run(*args):
            events.append(args)
            if args[:3]==('/usr/bin/systemctl','enable','--now'):enabled[0]=True
            return type('Result',(),{'stdout':'','stderr':''})()
        def state(unit):
            if unit=='frameos.service':return 'active'
            if unit==install.SOCKET:return 'active' if enabled[0] else 'inactive'
            return 'inactive'
        with patch.object(install,'PAYLOAD',self.payload),patch.object(install,'PINS',self.pins),patch.object(install,'CHOOSER',str(self.old)),patch.object(install,'RETAIN',self.retain),patch.object(install,'state',side_effect=state),patch.object(install,'run',side_effect=run),patch.object(install,'graph'):
            install.install()
        self.assertTrue(json.loads((self.retain/'journal.json').read_text())['complete'])
        self.assertEqual([event for event in events if 'enable' in event],[('/usr/bin/systemctl','enable','--now',install.SOCKET)])
        self.assertFalse(any('start' in event or 'restart' in event for event in events))
    def test_failed_owner_graph_restores_original_and_never_enables_socket(self):
        events=[]
        def run(*args):events.append(args);return type('Result',(),{'stdout':'','stderr':''})()
        with patch.object(install,'PAYLOAD',self.payload),patch.object(install,'PINS',self.pins),patch.object(install,'CHOOSER',str(self.old)),patch.object(install,'RETAIN',self.retain),patch.object(install,'state',return_value='inactive') as state,patch.object(install,'run',side_effect=run),patch.object(install,'graph',side_effect=ValueError('synthetic cycle')):
            state.side_effect=lambda unit:'active' if unit=='frameos.service' else 'inactive'
            with self.assertRaises(ValueError):install.install()
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL');self.assertFalse(self.new.exists())
        self.assertFalse(any('enable' in event for event in events))
    def test_wrong_baseline_refused_before_retention_or_new_files(self):
        self.old.write_bytes(b'CHANGED')
        with self.assertRaises(ValueError):self.tx.install()
        self.assertFalse(self.retain.exists());self.assertFalse(self.new.exists())
    def test_linked_parent_and_existing_new_target_refused(self):
        self.new.parent.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):self.tx.install()
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL');self.assertFalse(self.retain.exists())
    def test_mid_write_failure_retained_journal_recovers_prior_write(self):
        put=install.put
        def fail(path,*args,**kwargs):
            if path==self.new:raise OSError('synthetic write failure')
            return put(path,*args,**kwargs)
        with patch.object(install,'put',side_effect=fail),self.assertRaises(OSError):self.tx.install()
        self.assertEqual(self.old.read_bytes(),b'NEW')
        other=install.Transaction(self.payload,self.pins,self.retain);other.load();self.assertTrue(other.rollback())
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL');self.assertFalse(self.new.exists())
    def test_changed_installed_file_preserved_on_rollback(self):
        self.tx.install();self.new.write_bytes(b'OWNER CHANGED PUBLIC CODE')
        self.assertFalse(self.tx.rollback());self.assertEqual(self.new.read_bytes(),b'OWNER CHANGED PUBLIC CODE')
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL')
    def test_corrupt_payload_fails_without_changes(self):
        self.payload[str(self.new)]['sha256']='0'*64
        with self.assertRaises(ValueError):self.tx.install()
        self.assertEqual(self.old.read_bytes(),b'ORIGINAL');self.assertFalse(self.retain.exists())
    def test_corrupt_retained_original_never_overwrites_new_code(self):
        self.tx.install();(self.retain/'original-0').write_bytes(b'CHANGED')
        self.assertFalse(self.tx.rollback());self.assertEqual(self.old.read_bytes(),b'NEW')
    def test_tampered_journal_inventory_refused(self):
        self.tx.install();self.tx.journal['entries'].append('/etc/unrelated-file');self.tx.save()
        with self.assertRaises(ValueError):install.Transaction(self.payload,self.pins,self.retain).load()

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Isolated Linux root fixture required')
class LeaseTests(unittest.TestCase):
    def test_typed_private_current_boot_lease_and_symlink_refusal(self):
        with tempfile.TemporaryDirectory(prefix='upload-lease-fixture-',dir='/root') as temp:
            root=Path(temp);path=root/'lease.json';boot=root/'boot';boot.write_text('synthetic-boot')
            lease={'owner':':1.2','device':'/org/freedesktop/NetworkManager/Devices/1','original':None,'checkpoint':'/org/freedesktop/NetworkManager/Checkpoint/2'}
            with patch.object(worker,'RUN',root),patch.object(worker,'LEASE',path),patch.object(worker,'BOOT',boot):
                worker.write_lease(lease);self.assertEqual(worker.read_lease(),lease)
                value=json.loads(path.read_text());value['boot']='stale';path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):worker.read_lease()
                path.unlink();path.symlink_to(boot)
                with self.assertRaises(OSError):worker.read_lease()

class GraphTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='posix' and shutil.which('systemd-analyze'),'Linux systemd analyzer required')
    def test_socket_has_no_basic_target_cycle_and_reset_orders_after_stop(self):
        with tempfile.TemporaryDirectory(prefix='upload-graph-') as temp:
            root=Path(temp);units=root/'etc/systemd/system';units.mkdir(parents=True)
            binary=root/'usr/bin';binary.mkdir(parents=True);shutil.copy2('/usr/bin/true',binary/'python3')
            code=Path(__file__).parent
            for name in ('steve-upload-wifi.service','steve-upload-wifi.socket'):(units/name).write_bytes((code/name).read_bytes())
            for name in ('NetworkManager','steve5150-caddy','steve-network-reset'):
                (units/(name+'.service')).write_text('[Service]\nExecStart=/usr/bin/python3\n')
            drop=units/'steve-network-reset.service.d';drop.mkdir();(drop/'upload.conf').write_bytes((code/'network-reset-upload.conf').read_bytes())
            for name,extra in [('default','Requires=multi-user.target'),('multi-user','Requires=basic.target\nAfter=basic.target'),('basic','Requires=sockets.target\nAfter=sockets.target'),('sockets','Requires=steve-upload-wifi.socket'),('sysinit',''),('shutdown','')]:
                (units/(name+'.target')).write_text('[Unit]\nDefaultDependencies=no\nDocumentation=man:steve-synthetic-missing-manual(7)\n'+extra+'\n')
            command=['systemd-analyze','--man=no','--root='+str(root),'verify','default.target','steve-upload-wifi.socket','steve-upload-wifi.service','steve-network-reset.service']
            docs_command=[arg for arg in command if arg!='--man=no']
            docs_result=subprocess.run(docs_command,capture_output=True,text=True,timeout=15)
            self.assertNotEqual(docs_result.returncode,0,'The intentionally absent manual must reproduce the documentation failure')
            result=subprocess.run(command,capture_output=True,text=True,timeout=15)
            output=(result.stdout+result.stderr).lower()
            self.assertEqual(result.returncode,0,output);self.assertNotIn('ordering cycle',output)
            self.assertIn('Conflicts=steve-upload-wifi.service',(drop/'upload.conf').read_text())
            socket_unit=units/'steve-upload-wifi.socket'
            socket_unit.write_text(socket_unit.read_text().replace('[Unit]','[Unit]\nAfter=basic.target'))
            result=subprocess.run(command,capture_output=True,text=True,timeout=15)
            self.assertTrue(result.returncode!=0 or 'ordering cycle' in (result.stdout+result.stderr).lower(),'Cycle detector must reject the known bad ordering')
if __name__=='__main__':unittest.main()

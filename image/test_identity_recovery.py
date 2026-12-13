"""Actual Linux crypto/SQLite and root provisioning, synthetic identities only."""
import base64
import copy
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import shlex
import sqlite3
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0,str(Path(__file__).parent))
import bootstrap_config
import firstboot_consumer
import setup_intake
import identity_export
import identity_setup
import identity_recovery as recovery
import test_bootstrap_config
import test_firstboot_consumer as lifecycle


class PortableIdentitySetup(unittest.TestCase):
    def test_private_preparation_on_owner_computer_without_crypto_executables(self):
        setup = test_bootstrap_config.PrivateSetupValidation().fixture()
        host_key = bootstrap_config.public_key(setup['sshPublicKey'])
        files = {path:base64.b64encode(b'synthetic non-key placeholder').decode() for path in recovery.KEY_PATHS}
        files[recovery.SSH_PUBLIC] = base64.b64encode((host_key+'\n').encode()).decode()
        root = b'synthetic public certificate placeholder'
        files[recovery.CA_BASE+'root.crt'] = base64.b64encode(root).decode()
        raw = json.dumps({'schema':1,'hostname':setup['hostname'],'origin':'https://family-frame.local:5150',
                          'files':files,'credentials':[]}).encode()
        selected = {'bundleSha256':recovery.digest(raw),'caSha256':recovery.digest(root),'sshPublicKey':host_key}
        with mock.patch.object(recovery,'verify_keys',side_effect=AssertionError('Portable preparation must not execute crypto tools')):
            payload = identity_setup.prepare(json.dumps(setup).encode(),raw,json.dumps({'identityRecovery':selected}).encode())
            with tempfile.TemporaryDirectory() as temporary:
                target = Path(temporary)/'new-private-owner-files'
                identity_setup.write_new(target,payload)
                self.assertEqual(identity_setup.read_input(target/'steve-identity-v1.json',recovery.MAX_BUNDLE),raw)
                actual = json.loads((target/'steve-setup.json').read_bytes())
                self.assertEqual(actual.pop('identityRecovery'),selected)
                self.assertEqual(actual,setup)
                with self.assertRaises(ValueError):identity_setup.write_new(target,payload)


@unittest.skipUnless(sys.platform=='linux' and shutil.which('openssl') and shutil.which('ssh-keygen'), 'Linux crypto fixtures')
class SyntheticIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='synthetic-identity-')
        p = Path(cls.directory.name)
        def command(*args):
            subprocess.run(args,check=True,cwd=p,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        command('ssh-keygen','-q','-t','ed25519','-N','','-C','','-f',str(p/'host'))
        command('openssl','req','-new','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes',
                '-keyout','root.key','-out','root.crt','-days','3650','-subj','/CN=Synthetic Steve Recovery Root',
                '-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,keyCertSign,cRLSign')
        command('openssl','req','-new','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes',
                '-keyout','intermediate.key','-out','intermediate.csr','-subj','/CN=Synthetic Steve Recovery Intermediate')
        (p/'extensions').write_text('basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n')
        command('openssl','x509','-req','-in','intermediate.csr','-CA','root.crt','-CAkey','root.key',
                '-CAcreateserial','-out','intermediate.crt','-days','365','-extfile','extensions')
        cls.files = {recovery.SSH_PRIVATE:(p/'host').read_bytes(), recovery.SSH_PUBLIC:(p/'host.pub').read_bytes(),
                     **{recovery.CA_BASE+name:(p/name).read_bytes() for name in ('root.crt','root.key','intermediate.crt','intermediate.key')}}
        cls.rows = [{'credential_id':'synthetic-active', 'public_key':base64.b64encode(b'synthetic-cose-key').decode(),
                     'sign_count':57,'transports_json':'["internal"]','device_name':'Synthetic phone',
                     'aaguid':None,'backed_up':1,'created_at':1700000000,'last_used_at':1700000001,'revoked_at':None},
                    {'credential_id':'synthetic-revoked', 'public_key':base64.b64encode(b'synthetic-revoked-key').decode(),
                     'sign_count':21,'transports_json':'[]','device_name':'Revoked synthetic phone',
                     'aaguid':None,'backed_up':0,'created_at':1700000000,'last_used_at':None,'revoked_at':1700000002}]
        cls.raw, cls.selected = recovery.make_bundle('family-frame', cls.files, cls.rows)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def mutate(self, mutate):
        value = json.loads(self.raw); mutate(value)
        raw = json.dumps(value).encode(); expected = dict(self.selected,bundleSha256=recovery.digest(raw))
        return raw, expected

    def test_verified_keys_and_credential_metadata_round_trip(self):
        files, rows = recovery.parse_bundle(self.raw,self.selected,'family-frame')
        self.assertEqual(files,self.files)
        self.assertEqual(rows[0]['sign_count'],57)
        self.assertEqual(rows[1]['revoked_at'],1700000002)

    def test_hash_origin_inventory_and_duplicate_fields_refused(self):
        with self.assertRaises(ValueError):recovery.parse_bundle(self.raw+b' ',self.selected,'family-frame')
        with self.assertRaisesRegex(ValueError,'origin'):recovery.parse_bundle(self.raw,self.selected,'another-frame')
        for change in (lambda v:v['files'].update({'../../other':'eA=='}),
                       lambda v:v.update({'sessions':[]}),
                       lambda v:v['credentials'].append(v['credentials'][0]),
                       lambda v:v['credentials'][0].update({'sign_count':True}),
                       lambda v:v['credentials'][0].update({'revoked_at':-1}),
                       lambda v:v['credentials'][0].update({'transports_json':'["shell"]'})):
            raw, expected = self.mutate(change)
            with self.assertRaises(ValueError):recovery.parse_bundle(raw,expected,'family-frame')
        raw = self.raw.replace(b'"schema":1',b'"schema":1,"schema":1')
        with self.assertRaises(ValueError):recovery.parse_bundle(raw,dict(self.selected,bundleSha256=recovery.digest(raw)),'family-frame')

    def test_key_mismatch_and_wrong_public_identity_refused(self):
        raw, expected = self.mutate(lambda v:v['files'].update({recovery.CA_BASE+'root.key':v['files'][recovery.CA_BASE+'intermediate.key']}))
        with self.assertRaisesRegex(ValueError,'key-mismatch'):recovery.parse_bundle(raw,expected,'family-frame')
        with self.assertRaisesRegex(ValueError,'ca-mismatch'):
            recovery.parse_bundle(self.raw,dict(self.selected,caSha256='0'*64),'family-frame')

    def test_opt_in_is_explicit_and_secret_repr_omits_recovery(self):
        setup = test_bootstrap_config.PrivateSetupValidation().fixture()
        self.assertIsNone(bootstrap_config.parse(json.dumps(setup).encode()).identity_recovery)
        setup['identityRecovery'] = self.selected
        parsed = bootstrap_config.parse(json.dumps(setup).encode())
        self.assertEqual(parsed.identity_recovery,self.selected)
        self.assertNotIn(self.selected['sshPublicKey'],repr(parsed))
        setup['identityRecovery'] = {'bundleSha256':'0'*64}
        with self.assertRaises(ValueError):bootstrap_config.parse(json.dumps(setup).encode())

    def test_media_reads_only_selected_fixed_bundle_and_refuses_links(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            self.assertIsNone(setup_intake.read_recovery(directory,None))
            path = directory/'steve-identity-v1.json'
            path.write_bytes(self.raw)
            with self.assertRaisesRegex(ValueError,'read-only'):setup_intake.read_recovery(directory,self.selected)
            with mock.patch.object(setup_intake.os,'fstatvfs',return_value=type('Readonly',(),{'f_flag':os.ST_RDONLY})()):
                self.assertEqual(setup_intake.read_recovery(directory,self.selected),self.raw)
                path.unlink(); path.symlink_to(directory/'missing')
                with self.assertRaises(OSError):setup_intake.read_recovery(directory,self.selected)

    def test_bundle_size_and_credential_count_are_bounded(self):
        with self.assertRaises(ValueError):recovery.parse_bundle(b'x'*(recovery.MAX_BUNDLE+1),self.selected,'family-frame')
        raw, expected = self.mutate(lambda v:v.update({'credentials':[v['credentials'][0]]*129}))
        with self.assertRaisesRegex(ValueError,'limit'):recovery.parse_bundle(raw,expected,'family-frame')

    def test_portable_owner_preparation_preserves_settings_and_refuses_overwrite(self):
        setup = test_bootstrap_config.PrivateSetupValidation().fixture()
        original = json.dumps(setup).encode()
        selection = json.dumps({'identityRecovery':self.selected}).encode()
        prepared = identity_setup.prepare(original,self.raw,selection)
        actual = json.loads(prepared['steve-setup.json'])
        self.assertEqual(actual.pop('identityRecovery'),self.selected)
        self.assertEqual(actual,setup)
        self.assertEqual(prepared['steve-identity-v1.json'],self.raw)
        with tempfile.TemporaryDirectory() as name:
            output = Path(name)/'new-private'
            identity_setup.write_new(output,prepared)
            self.assertEqual((output/'steve-identity-v1.json').read_bytes(),self.raw)
            with self.assertRaises(ValueError):identity_setup.write_new(output,prepared)
        with self.assertRaisesRegex(ValueError,'existing-recovery'):
            identity_setup.prepare(prepared['steve-setup.json'],self.raw,selection)
        with self.assertRaises(ValueError):identity_setup.prepare(original,self.raw+b' ',selection)
        changed = copy.deepcopy(self.selected);changed['caSha256']='0'*64
        with self.assertRaisesRegex(ValueError,'ca-mismatch'):
            identity_setup.prepare(original,self.raw,json.dumps({'identityRecovery':changed}).encode())


@unittest.skipUnless(sys.platform=='linux' and os.geteuid()==0,'Root synthetic recovery')
class RecoveredProvisioning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SyntheticIdentity.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        lifecycle.ConsumerLifecycle.setUp(self)
        for part in ('app','caddy-data'):
            path = self.root/'srv/frameos/state/steve5150'/part
            path.mkdir(parents=True,exist_ok=True); path.chmod(0o700); os.chown(path,1000,1000)
        path = self.root/'srv/frameos/steve5150/app/steve5150/db.py'
        path.write_bytes((Path(__file__).resolve().parents[1]/'steve5150/db.py').read_bytes())
        path.chmod(0o644)
        manifest = self.root/firstboot_consumer.MANIFEST
        value = json.loads(manifest.read_bytes()); value['files'][str(path.relative_to(self.root)).replace(os.sep,'/')] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(value))
        self.setup = json.loads(self.raw)
        self.bundle, self.expected = recovery.make_bundle('family-frame',self.files,self.rows)
        self.setup['identityRecovery'] = self.expected
        self.recovery_setup = json.dumps(self.setup).encode()

    def provision(self, **kwargs):
        return firstboot_consumer.provision(self.root,self.recovery_setup,recovery=self.bundle,**kwargs)

    def test_recovery_all_identities_and_no_transient_authorization(self):
        self.assertEqual(self.provision(),'provisioned')
        for path,data in self.files.items():self.assertEqual((self.root/path).read_bytes(),data)
        database = self.root/recovery.DB_PATH
        self.assertEqual((database.stat().st_uid,database.stat().st_mode&0o777),(1000,0o600))
        with sqlite3.connect(database) as db:
            self.assertEqual(db.execute('SELECT credential_id,sign_count,revoked_at FROM credentials ORDER BY credential_id').fetchall(),
                             [('synthetic-active',57,None),('synthetic-revoked',21,1700000002)])
            for table in ('sessions','pairing','auth_flows','audit'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertTrue((self.root/recovery.PENDING).is_file())
        exported, selected = identity_export.snapshot(self.root)
        files, rows = recovery.parse_bundle(exported,selected,'family-frame')
        self.assertEqual(files,self.files); self.assertEqual(rows[1]['revoked_at'],1700000002)
        # Completion is idempotent and does not overwrite a later owner change.
        (self.root/recovery.SSH_PRIVATE).write_bytes(b'later-owner-change')
        self.assertEqual(self.provision(),'already-provisioned')
        self.assertEqual((self.root/recovery.SSH_PRIVATE).read_bytes(),b'later-owner-change')

    def test_missing_bundle_blocks_fresh_identity_fallback(self):
        with self.assertRaisesRegex(ValueError,'integrity'):
            firstboot_consumer.provision(self.root,self.recovery_setup)
        self.assertFalse((self.root/firstboot_consumer.DONE).exists())
        self.assertFalse((self.root/recovery.SSH_PRIVATE).exists())

    def test_recovery_power_interruption_replays_same_keys_without_bundle(self):
        class PowerLoss(BaseException):pass
        for stop_at in range(17):
            with self.subTest(stop_at=stop_at):
                if stop_at:self.setUp()
                def fail(index):
                    if index==stop_at:raise PowerLoss()
                with self.assertRaises(PowerLoss):self.provision(fault=fail)
                self.assertEqual(len(json.loads((self.root/firstboot_consumer.JOURNAL).read_bytes())['files']),17)
                self.assertFalse((self.root/firstboot_consumer.DONE).exists())
                self.assertEqual(firstboot_consumer.provision(self.root,self.recovery_setup),'provisioned')
                for path,data in self.files.items():self.assertEqual((self.root/path).read_bytes(),data)

    def test_recovery_write_failure_restores_absence_and_can_retry(self):
        for stop_at in range(17):
            with self.subTest(stop_at=stop_at):
                if stop_at:self.setUp()
                def fail(index):
                    if index==stop_at:raise OSError('synthetic failure')
                with self.assertRaises(RuntimeError):self.provision(fault=fail)
                self.assertFalse((self.root/recovery.SSH_PRIVATE).exists())
                self.assertFalse((self.root/recovery.DB_PATH).exists())
                self.assertFalse((self.root/firstboot_consumer.DONE).exists())
                self.assertEqual(self.provision(),'provisioned')

    def test_private_state_symlink_and_existing_database_refused(self):
        app = self.root/recovery.DB_PATH
        app.write_bytes(b'existing-owner-state')
        with self.assertRaisesRegex(ValueError,'fresh-identity'):self.provision()
        self.assertFalse((self.root/firstboot_consumer.JOURNAL).exists())
        app.unlink()
        caddy = self.root/'srv/frameos/state/steve5150/caddy-data/caddy'
        caddy.rmdir() if caddy.exists() and not any(caddy.iterdir()) else None
        # The prior refusal may leave empty fixed CA directories, which are safe.
        if caddy.exists():shutil.rmtree(caddy)
        caddy.symlink_to(self.root/'etc',target_is_directory=True)
        with self.assertRaises(OSError):self.provision()
        self.assertFalse((self.root/firstboot_consumer.DONE).exists())

    def test_private_export_no_overwrite_no_symlink_and_readback(self):
        base = os.environ.get('STEVE_IDENTITY_TEST_ROOT')
        if not base:self.skipTest('Needs private /run root fixture for export destination')
        with tempfile.TemporaryDirectory(dir=base,prefix='export-') as name:
            directory = Path(name)
            identity_export.write_private(directory,self.bundle,self.expected)
            self.assertEqual((directory/'steve-identity-v1.json').read_bytes(),self.bundle)
            self.assertEqual((directory/'steve-identity-v1.json').stat().st_mode&0o777,0o600)
            with self.assertRaisesRegex(ValueError,'existing'):identity_export.write_private(directory,self.bundle,self.expected)
        with tempfile.TemporaryDirectory(dir=base,prefix='export-') as name:
            directory = Path(name); directory.chmod(0o755)
            with self.assertRaisesRegex(ValueError,'private-export'):identity_export.write_private(directory,self.bundle,self.expected)

    def test_recovered_ca_waits_for_clock_once_then_allows_offline_restart(self):
        self.provision()
        unit = (Path(__file__).resolve().parents[1]/'deploy/steve5150/steve5150-caddy.service').read_text()
        command = shlex.split(next(line.split('=',1)[1] for line in unit.splitlines() if line.startswith('ExecStartPre=')))
        pending = self.root/recovery.PENDING
        sync = self.root/'run/synthetic-clock-synchronized'
        command[2] = command[2].replace('/srv/frameos/state/steve5150/caddy-data',str(self.root/'srv/frameos/state/steve5150/caddy-data')).replace('/run/systemd/timesync/synchronized',str(sync)).replace('timeout 110','timeout 0.15').replace('sleep 1','sleep 0.01')
        self.assertEqual(subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode,124)
        self.assertTrue(pending.exists())
        sync.touch()
        self.assertEqual(subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode,0)
        self.assertFalse(pending.exists())
        sync.unlink()
        self.assertEqual(subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode,0)

    def test_actual_caddy_uses_restored_ca_with_trusted_hostname_tls(self):
        binary = os.environ.get('STEVE_IDENTITY_CADDY_TEST_BINARY')
        if not binary:self.skipTest('Actual public Caddy binary supplied only to isolated ARM trial')
        info = os.stat(binary,follow_symlinks=False)
        self.assertEqual(info.st_uid,0); self.assertFalse(info.st_mode&0o022)
        self.assertEqual(info.st_nlink,1)
        manifest = json.loads(Path('/usr/lib/steve-firstboot/installation.json').read_bytes())
        with open(binary,'rb') as source:
            self.assertEqual(hashlib.file_digest(source,'sha256').hexdigest(),manifest['files'][binary.removeprefix('/')])
        base = os.environ['STEVE_IDENTITY_TEST_ROOT']
        with tempfile.TemporaryDirectory(dir=base,prefix='caddy-') as name:
            parent = Path(name); parent.chmod(0o755)
            # The root test's private base is otherwise not traversable by Sonic.
            # Only this synthetic test hierarchy is made traversable, never state.
            parent.parent.chmod(0o711); parent.parent.parent.chmod(0o711)
            data = parent/'data'; data.mkdir(mode=0o700); os.chown(data,1000,1000)
            config_data = parent/'config'; config_data.mkdir(mode=0o700); os.chown(config_data,1000,1000)
            authority = data/'caddy/pki/authorities/local'
            authority.mkdir(parents=True,mode=0o700)
            for path in (data/'caddy',data/'caddy/pki',data/'caddy/pki/authorities',authority):
                path.chmod(0o700); os.chown(path,1000,1000)
            for key,value in self.files.items():
                if key.startswith(recovery.CA_BASE):
                    path = authority/Path(key).name; path.write_bytes(value); path.chmod(0o600); os.chown(path,1000,1000)
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',0)); port = listener.getsockname()[1]
            config = parent/'Caddyfile'
            config.write_text('{\n admin off\n skip_install_trust\n auto_https disable_redirects\n}\nfamily-frame.local:'+str(port)+' {\n bind 127.0.0.1\n tls internal\n respond "synthetic recovery HTTPS"\n}\n')
            config.chmod(0o644)
            log = parent/'caddy.log'
            context = ssl.create_default_context(cadata=self.files[recovery.CA_BASE+'root.crt'].decode())
            with log.open('wb') as output:
                process = subprocess.Popen([binary,'run','--config',str(config),'--adapter','caddyfile'],
                    env={'PATH':'/usr/bin:/bin','HOME':str(data),'XDG_DATA_HOME':str(data),'XDG_CONFIG_HOME':str(config_data)},
                    stdin=subprocess.DEVNULL,stdout=output,stderr=output,user=1000,group=1000,extra_groups=[])
                try:
                    deadline = time.monotonic()+20
                    while True:
                        try:
                            with context.wrap_socket(socket.create_connection(('127.0.0.1',port),timeout=2),server_hostname='family-frame.local') as connection:
                                connection.sendall(b'GET / HTTP/1.0\r\nHost: family-frame.local\r\n\r\n')
                                response = http.client.HTTPResponse(connection); response.begin()
                                self.assertEqual(response.status,200)
                                self.assertEqual(response.read(),b'synthetic recovery HTTPS')
                            break
                        except (OSError,ssl.SSLError):
                            if time.monotonic()>deadline or process.poll() is not None:
                                self.fail('Actual Caddy did not provide trusted synthetic hostname HTTPS')
                            time.sleep(0.1)
                    self.assertEqual((authority/'root.crt').read_bytes(),self.files[recovery.CA_BASE+'root.crt'])
                finally:
                    process.terminate()
                    try:process.wait(timeout=10)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                    parent.parent.chmod(0o700); parent.parent.parent.chmod(0o700)


if __name__=='__main__':unittest.main()

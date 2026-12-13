import hashlib,json,os,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import install_portal as installer

@unittest.skipUnless(os.name=='posix' and os.geteuid()==0,'root additive installer regular-file fixtures')
class PortalInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='/root');self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'root';self.root.mkdir(mode=0o755)
        self.state=self.base/'state';self.tx=installer.Transaction(self.root,self.state)
        self.files={name:('# Public synthetic source '+name+'\n').encode() for name in installer.TARGETS}
        self.files['configuration/connectivity.conf']=b'[connectivity]\nuri=http://network-test.debian.org/nm\n'
        self.source='a'*40
        renderer={'schema':1,'source':self.source,'files':{name:installer.digest(self.files['code/'+name]) for name in ('renderer.py','browser_policy.py','proxy_transport.py','browser_bridge.py')}}
        self.files['code/renderer-files.json']=json.dumps(renderer).encode()
        self.manifest={'schema':1,'source':self.source,'files':{name:installer.digest(data) for name,data in self.files.items()}}
    def archive(self,extra=None):
        path=self.base/'public.zip'
        with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as archive:
            for name,data in self.files.items():archive.writestr(name,data)
            archive.writestr('manifest.json',json.dumps(self.manifest))
            if extra:archive.writestr(*extra)
        path.chmod(0o600);return path,installer.digest(path.read_bytes())
    def test_pinned_payload_exact_inventory_source_and_renderer_subset(self):
        path,sha=self.archive();manifest,files=installer.payload(path,sha,self.source)
        self.assertEqual(files,self.files);self.assertEqual(manifest,self.manifest)
        with self.assertRaises(ValueError):installer.payload(path,'0'*64,self.source)
        with self.assertRaises(ValueError):installer.payload(path,sha,'b'*40)
    def test_unreviewed_archive_path_is_refused_even_with_matching_transport_hash(self):
        path,sha=self.archive(('../owner-settings',b'public unexpected fixture'))
        with self.assertRaisesRegex(ValueError,'exact-portal-file-inventory'):installer.payload(path,sha,self.source)
    def test_connectivity_default_is_public_vendor_data_outside_private_reset_scope(self):
        self.assertEqual(installer.TARGETS['configuration/connectivity.conf'],'usr/lib/NetworkManager/conf.d/20-steve-portal-connectivity.conf')
        self.files['configuration/connectivity.conf']=b'[connectivity]\nuri=http://unexpected.example/\n'
        self.manifest['files']['configuration/connectivity.conf']=installer.digest(self.files['configuration/connectivity.conf'])
        path,sha=self.archive()
        with self.assertRaisesRegex(ValueError,'exact-debian-connectivity-default'):installer.payload(path,sha,self.source)
    def test_success_is_nonactivating_then_explicit_restore_removes_only_additions(self):
        original=self.root/'existing-settings';original.write_bytes(b'private-state-stand-in');before=original.stat()
        calls=[];self.tx.install(self.manifest,self.files,validate=lambda:calls.append('validate'),reload=lambda:calls.append('reload'),retain=lambda:calls.append('retain'))
        self.assertEqual(calls,['validate','reload','retain']);self.assertEqual(self.tx.current()['phase'],'committed')
        self.assertEqual((self.state/'installed').read_bytes(),installer.MARKER)
        self.tx.recover();self.assertTrue(self.tx.target('units/portal.conf').exists())
        self.tx.recover(force=True,reload=lambda:calls.append('reload'))
        self.assertEqual(self.tx.current()['phase'],'rolled-back');self.assertFalse((self.root/installer.CODE).exists())
        self.assertEqual(original.read_bytes(),b'private-state-stand-in');self.assertEqual(original.stat().st_ino,before.st_ino)
    def test_failure_at_code_broker_and_activation_dropin_restores_prior_installation(self):
        for stop in ('code/renderer.py','units/broker.socket','units/portal.conf'):
            with self.subTest(stop=stop):
                state=self.base/('state-'+stop.replace('/','-'));tx=installer.Transaction(self.root,state)
                def interrupt(name):
                    if name==stop:raise InterruptedError('public interruption')
                with self.assertRaises(InterruptedError):tx.install(self.manifest,self.files,checkpoint=interrupt)
                self.assertEqual(tx.current()['phase'],'rolled-back')
                self.assertFalse(any(tx.target(name).exists() for name in installer.TARGETS))
                self.assertFalse((state/'installed').exists())
    def test_validation_and_recovery_retention_failure_do_not_activate_new_code(self):
        for stage in ('validate','post_reload','retain'):
            with self.subTest(stage=stage):
                tx=installer.Transaction(self.root,self.base/('state-'+stage))
                def fail():raise RuntimeError('public validation failure')
                with self.assertRaises(RuntimeError):tx.install(self.manifest,self.files,**{stage:fail})
                self.assertEqual(tx.current()['phase'],'rolled-back');self.assertFalse((tx.state/'installed').exists())
    def test_existing_code_directory_or_unit_is_never_replaced(self):
        path=self.tx.target('units/broker.socket');path.parent.mkdir(parents=True);path.write_bytes(b'previous public socket unit')
        with self.assertRaises(ValueError):self.tx.install(self.manifest,self.files)
        self.assertEqual(path.read_bytes(),b'previous public socket unit');self.assertFalse(self.state.exists())
        path.unlink();code=self.root/installer.CODE;code.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,'fresh-portal-code-directory'):self.tx.install(self.manifest,self.files)
        self.assertTrue(code.exists())
    def test_symlink_parent_cannot_redirect_code_into_an_unreviewed_tree(self):
        (self.root/'usr').symlink_to(self.base,target_is_directory=True)
        with self.assertRaises(ValueError):self.tx.install(self.manifest,self.files)
        self.assertFalse(self.state.exists());self.assertFalse((self.base/'local').exists())
    def test_changed_installed_file_is_retained_during_restore(self):
        self.tx.install(self.manifest,self.files)
        changed=self.tx.target('code/renderer.py');changed.write_bytes(b'# unexpected changed public fixture\n')
        with self.assertRaisesRegex(ValueError,'retained-changed'):self.tx.recover(force=True)
        self.assertEqual(changed.read_bytes(),b'# unexpected changed public fixture\n')
        self.assertFalse(self.tx.target('units/portal.conf').exists());self.assertFalse((self.state/'installed').exists())
    def test_atomic_publication_never_replaces_an_existing_target(self):
        path=self.base/'existing';path.write_bytes(b'original')
        with self.assertRaises(OSError):installer.write(path,b'new')
        self.assertEqual(path.read_bytes(),b'original');self.assertFalse(list(self.base.glob('.steve-portal-stage-*')))
    def test_optional_activation_dropin_sorts_after_existing_recovery_override(self):
        name=Path(installer.TARGETS['units/portal.conf']).name
        self.assertGreater(name,'steve-network-recovery.conf');self.assertGreater(name,'steve-firstboot.conf')
    def test_independent_recovery_of_prepared_transaction_is_safe(self):
        self.tx.prepare(self.manifest,self.files);self.tx.recover()
        self.assertEqual(self.tx.current()['phase'],'rolled-back')
        self.assertFalse((self.root/installer.CODE).exists())

class EffectiveUnitTests(unittest.TestCase):
    def properties(self):
        command='/usr/bin/python3 -I -B /usr/local/libexec/steve-network-portal/session_supervisor.py '
        return {'ExecStart':'{ argv[]='+command+'run ; }','ExecStopPost':'{ argv[]='+command+'recover ; }',
          'RuntimeDirectory':'','PrivateMounts':'yes','NoNewPrivileges':'yes','Requires':'steve-firstboot.service',
          'After':'steve-firstboot.service steve-portal-broker.socket','Wants':'steve-portal-broker.socket','ExecStartPre':'/usr/bin/test -f /run/steve-provisioned','ActiveState':'inactive'}
    def test_effective_commands_private_mounts_and_existing_readiness_guards_required(self):
        values=self.properties()
        def call(*args):return values[args[-2].removeprefix('--property=')]
        with patch.object(installer,'call',side_effect=call):installer.verify_effective()
        for name,value in [('ExecStart','{ argv[]=/old/chooser ; }'),('PrivateMounts','no'),('RuntimeDirectory','steve-wifi-display'),('ExecStartPre',''),('Requires',''),('ActiveState','active')]:
            values=self.properties();values[name]=value
            with self.subTest(name=name),patch.object(installer,'call',side_effect=call):
                with self.assertRaises(ValueError):installer.verify_effective()

if __name__=='__main__':unittest.main()

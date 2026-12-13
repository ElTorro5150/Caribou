import io,json,os,subprocess,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import install_browser_dependencies as stage

def bundle():
    packages={};stream=io.BytesIO()
    for index in range(2):
        value=('PUBLIC DEB FIXTURE '+str(index)).encode();name='public-fixture-'+str(index)
        packages[name]={'file':name+'.deb','version':'1.0','architecture':'arm64','bytes':len(value),'sha256':stage.sha(value)}
    manifest=json.dumps({'packages':packages,'signedIndexHashesVerified':True,'newPackagesOnly':True}).encode()
    with zipfile.ZipFile(stream,'w') as archive:
        archive.writestr('signed-package-receipt.json',manifest)
        for index,(name,item) in enumerate(packages.items()):archive.writestr(item['file'],('PUBLIC DEB FIXTURE '+str(index)).encode())
    return stream.getvalue(),manifest,packages

class PlanTests(unittest.TestCase):
    def setUp(self):
        self.patcher=patch.object(stage,'PACKAGES',{'public-fixture':{'version':'1.0'}});self.patcher.start();self.addCleanup(self.patcher.stop)
    def test_exact_new_install_and_configuration(self):stage.check_plan('Inst public-fixture (1.0 local)\nConf public-fixture (1.0 local)',['public-fixture'])
    def test_installed_upgrade_removal_extra_or_wrong_version_refused(self):
        for text in ['Inst public-fixture [0.9] (1.0 local)\nConf public-fixture (1.0 local)',
             'Remv original-package [1.0]',
             'Inst unrelated (1.0 local)\nConf unrelated (1.0 local)',
             'Inst public-fixture (2.0 local)\nConf public-fixture (2.0 local)',
             'Inst public-fixture (1.0 local)\nConf unrelated (1.0 local)',
             'Inst public-fixture (1.0 local)\nInst public-fixture (1.0 local)\nConf public-fixture (1.0 local)']:
            with self.subTest(plan=text),self.assertRaises(ValueError):stage.check_plan(text,['public-fixture'])
    def test_missing_or_extra_configuration_refused(self):
        with self.assertRaises(ValueError):stage.check_plan('Inst public-fixture (1.0 local)',['public-fixture'])
        with self.assertRaises(ValueError):stage.check_plan('Conf public-fixture (1.0 local)',[])

@unittest.skipUnless(hasattr(os,'getuid') and os.getuid()==0,'root-private installer fixture')
class RootInstallerTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        self.tmp=tempfile.TemporaryDirectory(dir='/run');self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)
        self.input=self.p/'input';self.input.mkdir(mode=0o700);self.state=self.p/'state';self.status=self.p/'status';self.policy=self.p/'policy'
        self.provisioned=self.p/'provisioned';self.provisioned.write_bytes(b'PUBLIC READY')
        self.data,self.manifest,self.packages=bundle();(self.input/'packages.zip').write_bytes(self.data)
        self.installed={};self.calls=[];self.fail=False;self.bad_plan=False
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        values=[('INPUT',self.input),('STATE',self.state),('STATUS',self.status),('POLICY',self.policy),('PROVISIONED',self.provisioned),
                ('PACKAGES',self.packages),('EXPECTED_COUNT',2),('BUNDLE_SHA',stage.sha(self.data)),('MANIFEST_SHA',stage.sha(self.manifest))]
        for name,value in values:self.stack.enter_context(patch.object(stage,name,value))
        self.stack.enter_context(patch.object(stage.platform,'release',return_value='4.9.191-steve-portal-candidate'))
        self.stack.enter_context(patch.object(stage.shutil,'disk_usage',return_value=SimpleNamespace(free=2*1024**3)))
        self.stack.enter_context(patch.object(stage,'run',side_effect=self.mock_operation))
    def mock_operation(self,args,**kwargs):
        self.calls.append(args)
        result=subprocess.CompletedProcess(args,0,'','')
        if args[:2]==['/usr/bin/dpkg','--print-architecture']:result.stdout='arm64\n'
        elif args[0]=='/usr/bin/systemctl':result.stdout='active\n'
        elif args[0]=='/usr/bin/dpkg-deb':
            name=Path(args[2]).name[:-4];item=self.packages[name]
            result.stdout='Package: '+name+'\nVersion: '+item['version']+'\nArchitecture: arm64\n'
        elif args[0]=='/usr/bin/dpkg-query':
            name=args[-1]
            if name in self.installed:result.stdout='installed '+self.installed[name]
            else:result.returncode=1
        elif args[:2]==['/usr/bin/apt-get','-s']:
            missing=[name for name in self.packages if name not in self.installed]
            result.stdout='\n'.join('Inst '+name+' (1.0 local)\nConf '+name+' (1.0 local)' for name in missing)
            if self.bad_plan:result.stdout+='\nRemv original-package [1.0]\n'
        elif args[:2]==['/usr/bin/apt-get','-y']:
            self.assertEqual(self.policy.read_bytes(),stage.POLICY_BYTES)
            if self.fail:raise RuntimeError('public synthetic dpkg failure')
            self.installed.update({name:'1.0' for name in self.packages})
        return result
    def test_new_only_installer_keeps_originals_and_never_starts_services(self):
        original=self.p/'owner-original';original.write_bytes(b'RETAIN')
        stage.install();result=json.loads(self.status.read_bytes())
        self.assertEqual(result['state'],'complete-signed-browser-dependencies-installed-no-browser-started')
        self.assertFalse(result['browserStarted']);self.assertFalse(result['rebootPerformed']);self.assertFalse(self.policy.exists());self.assertEqual(original.read_bytes(),b'RETAIN')
        self.assertFalse(any(args[0]=='/usr/bin/systemctl' and args[1]!='is-active' for args in self.calls))
        install=next(args for args in self.calls if args[:2]==['/usr/bin/apt-get','-y'])
        self.assertIn('--no-download',install);self.assertIn('--no-upgrade',install);self.assertIn('--no-remove',install)
    def test_exact_existing_packages_skipped_without_apt_or_policy(self):
        self.installed={name:'1.0' for name in self.packages};stage.install()
        self.assertFalse(any(args[0]=='/usr/bin/apt-get' for args in self.calls));self.assertFalse(self.policy.exists())
    def test_no_download_uses_verified_private_archives_not_file_acquisition(self):
        stage.install()
        self.assertIn('Dir::Cache::archives "'+str(self.state/'packages')+'";', (self.input/'apt.conf').read_text())
        self.assertTrue((self.state/'packages/partial').is_dir())
    def test_different_installed_version_refused_without_apt(self):
        self.installed={next(iter(self.packages)):'0.9'}
        with self.assertRaisesRegex(ValueError,'existing-package-version'):stage.install()
        self.assertFalse(any(args[0]=='/usr/bin/apt-get' for args in self.calls));self.assertFalse(self.policy.exists())
    def test_unsafe_simulation_refused_before_daemon_policy_or_install(self):
        self.bad_plan=True
        with self.assertRaisesRegex(ValueError,'package-removal'):stage.install()
        self.assertFalse(self.policy.exists());self.assertFalse(any(args[:2]==['/usr/bin/apt-get','-y'] for args in self.calls))
    def test_package_failure_removes_only_own_policy_and_retains_inputs(self):
        self.fail=True
        with self.assertRaises(RuntimeError):stage.install()
        self.assertFalse(self.policy.exists());self.assertTrue((self.state/'packages').is_dir())
        self.assertEqual(json.loads(self.status.read_bytes())['state'],'incomplete-browser-package-stage-needs-review')
    def test_existing_owner_policy_is_never_replaced(self):
        self.policy.write_bytes(b'OWNER POLICY')
        with self.assertRaisesRegex(ValueError,'existing-install-state-or-policy'):stage.install()
        self.assertEqual(self.policy.read_bytes(),b'OWNER POLICY');self.assertFalse(self.state.exists())
    def test_tampered_bundle_refused_before_state_or_packages(self):
        (self.input/'packages.zip').write_bytes(self.data+b'DRIFT')
        with self.assertRaisesRegex(ValueError,'exact-signed-package-input'):stage.install()
        self.assertFalse(self.state.exists());self.assertFalse(self.policy.exists())
    def test_independent_stop_cleanup_handles_recorded_policy(self):
        self.state.mkdir(mode=0o700);stage.suppress_daemons();stage.cleanup()
        self.assertFalse(self.policy.exists());self.assertTrue(self.status.exists())
    def test_changed_policy_retained_for_review(self):
        self.state.mkdir(mode=0o700);stage.suppress_daemons();self.policy.write_bytes(b'OWNER CHANGED POLICY')
        with self.assertRaisesRegex(ValueError,'changed-or-unowned'):stage.cleanup()
        self.assertEqual(self.policy.read_bytes(),b'OWNER CHANGED POLICY')
        self.assertTrue(json.loads(self.status.read_bytes())['automaticDaemonPolicyRetained'])
    def test_unrecorded_policy_never_removed(self):
        self.state.mkdir(mode=0o700);self.policy.write_bytes(stage.POLICY_BYTES);stage.cleanup()
        self.assertTrue(self.policy.exists())

@unittest.skipUnless(hasattr(os,'getuid') and os.getuid()==0,'root known-failure retry fixture')
class PriorFailureTests(unittest.TestCase):
    def setUp(self):
        self.mock_operation=RootInstallerTests.mock_operation.__get__(self)
        RootInstallerTests.setUp(self)
        self.prior=self.p/'retained-v1';self.prior.mkdir(mode=0o700);self.prior_status=self.p/'old-status'
        self.prior_status.write_text(json.dumps({'state':'incomplete-browser-package-stage-needs-review','browserStarted':False,'automaticDaemonPolicyRetained':False}))
        (self.prior/'journal.json').write_text(json.dumps({'phase':'installing-new-packages'}))
        filename=next(iter(self.packages.values()))['file']
        (self.prior/'last-operation.log').write_text("E: Internal Error, Pathname to install is not absolute '"+filename+"'\n")
        self.old_plan='\n'.join('Inst '+name+' (1.0 local)\nConf '+name+' (1.0 local)' for name in self.packages)
        (self.prior/'new-package-plan.log').write_text(self.old_plan)
        self.stack.enter_context(patch.object(stage,'PRIOR_STATE',self.prior));self.stack.enter_context(patch.object(stage,'PRIOR_STATUS',self.prior_status))
    def test_only_known_failure_admitted_and_old_state_retained(self):
        old={p.name:p.read_bytes() for p in self.prior.iterdir()}
        with patch.object(stage,'REQUIRE_PRIOR_FAILURE',True):stage.install()
        self.assertEqual({p.name:p.read_bytes() for p in self.prior.iterdir()},old)
    def test_other_error_refused_before_new_state_or_policy(self):
        (self.prior/'last-operation.log').write_text('E: Permission denied\n')
        with patch.object(stage,'REQUIRE_PRIOR_FAILURE',True),self.assertRaisesRegex(ValueError,'not-the-reviewed-cache-error'):stage.install()
        self.assertFalse(self.state.exists());self.assertFalse(self.policy.exists())
    def test_any_package_change_since_failed_plan_refused(self):
        self.installed[next(iter(self.packages))]='1.0'
        with self.assertRaises(ValueError):stage.require_known_prior_failure()
        self.assertFalse(self.state.exists())
    def test_previous_browser_or_policy_activity_refused(self):
        self.prior_status.write_text(json.dumps({'state':'incomplete-browser-package-stage-needs-review','browserStarted':True,'automaticDaemonPolicyRetained':False}))
        with self.assertRaisesRegex(ValueError,'separate-review'):stage.require_known_prior_failure()
    def test_previous_log_symlink_never_followed(self):
        path=self.prior/'last-operation.log';path.unlink();path.symlink_to('/etc/shadow')
        with self.assertRaises(OSError):stage.require_known_prior_failure()

if __name__=='__main__':unittest.main()

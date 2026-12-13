import os,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
import session_supervisor as supervisor

class SupervisorSequenceTests(unittest.TestCase):
    def test_fresh_fixed_menu_entry_consumed_once_and_stale_or_foreign_boot_is_not_upload(self):
        import json
        for boot,created,expected in [('boot',100,'upload'),('old',100,'wifi'),('boot',60,'wifi'),('boot',120,'wifi')]:
            with tempfile.TemporaryDirectory() as directory:
                p=Path(directory)/'entry.json';p.write_text(json.dumps({'action':'upload','boot':boot,'created':created}));p.chmod(0o600)
                self.assertEqual(supervisor.consume_menu_entry(path=p,expected_uid=os.getuid(),boot='boot',now=110),expected)
                self.assertFalse(p.exists());self.assertEqual(supervisor.consume_menu_entry(path=p),'wifi')
    def test_invalid_menu_entry_does_not_supply_commands(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'entry.json';p.write_text(json.dumps({'action':'/bin/sh','boot':'boot','created':100}));p.chmod(0o600)
            with self.assertRaises(ValueError):supervisor.consume_menu_entry(path=p,expected_uid=os.getuid(),boot='boot',now=110)
            self.assertTrue(p.exists())
            p.unlink();target=Path(directory)/'target';target.write_text('synthetic');p.symlink_to(target)
            with self.assertRaises(OSError):supervisor.consume_menu_entry(path=p,expected_uid=os.getuid())
    def test_only_explicit_upload_entry_adds_the_fixed_controller_flag(self):
        normal=supervisor.controller_arguments('fixed',self.root,self.root/'auth',100)
        direct=supervisor.controller_arguments('fixed',self.root,self.root/'auth',100,start_upload=True)
        self.assertNotIn('--start-upload',normal);self.assertEqual(direct,normal+['--start-upload'])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.paths=(str(self.root/'X91'),str(self.root/'X91-lock'));self.patch=patch.object(supervisor.display,'XPATHS',self.paths);self.patch.start();self.addCleanup(self.patch.stop)
        self.events=[];self.record=object()
        self.claim=SimpleNamespace(held=lambda:True,register_page=lambda *args:None,value={'directory':'/run/fixed-public-fixture','uiUnit':None,'displayFiles':{}})
        self.store=SimpleNamespace(write=lambda record,expected:self.events.append(('phase',expected)))
        self.quiet=patch.object(supervisor,'quiesce_roles',side_effect=lambda *args:self.events.append(('quiet',)));self.quiet.start();self.addCleanup(self.quiet.stop)
    def engine(self,page):
        return supervisor.Supervisor(self.claim,object(),clock=lambda:1,page=page)
    def test_page_is_between_native_close_and_fresh_resume_not_auto_keep(self):
        def page(record,manager,**kwargs):
            self.assertEqual(self.events,[('native-closed',),('phase','requested')])
            self.events.append(('page-done',))
        engine=self.engine(page);calls=[0]
        def native(resume):
            calls[0]+=1
            if calls[0]==1:
                self.assertIsNone(resume);self.events.append(('native-closed',));return self.record,self.store
            self.assertIs(resume,self.record);self.events.append(('native-resumed',));return None,None
        engine.show_native=native;engine.run()
        self.assertEqual(self.events,[('native-closed',),('phase','requested'),('page-done',),('quiet',),('phase','browser-open'),('native-resumed',)])
    def test_remaining_trusted_display_entry_refuses_browser(self):
        Path(self.paths[0]).write_text('public stale-display fixture')
        page=Mock();engine=self.engine(page);engine.show_native=lambda resume:(self.record,self.store)
        with self.assertRaisesRegex(ValueError,'native-display-still-present'):engine.run()
        page.assert_not_called();self.assertEqual(self.events,[])
    def test_browser_error_returns_to_native_recovery_without_confirmation(self):
        page=Mock(side_effect=ValueError('synthetic revoked lease'));engine=self.engine(page);count=[0]
        def native(resume):
            count[0]+=1
            if count[0]==1:return self.record,self.store
            self.assertIs(resume,self.record);return None,None
        engine.show_native=native;engine.run()
        page.assert_called_once()
        self.assertEqual(self.events,[('phase','requested'),('quiet',),('phase','browser-open')])
    def test_expired_return_record_does_not_create_keep_or_new_deadline(self):
        writes=[]
        def write(record,expected):
            writes.append(expected)
            if expected=='browser-open':raise ValueError('expired')
        self.store.write=write;engine=self.engine(lambda *args,**kwargs:None);calls=[0]
        def native(resume):
            calls[0]+=1;return (self.record,self.store) if calls[0]==1 else (None,None)
        engine.show_native=native;engine.run();self.assertEqual(writes,['requested','browser-open'])
    def test_controller_arguments_mount_only_its_private_record_for_write(self):
        args=supervisor.controller_arguments('steve-wifi-ui-'+'a'*16+'-1',self.root,self.root/'Xauthority',100)
        properties={args[index+1] for index,value in enumerate(args[:-1]) if value=='--property'}
        self.assertIn('CapabilityBoundingSet=',properties);self.assertIn('RestrictAddressFamilies=AF_UNIX',properties)
        self.assertIn('MemoryMax=512M',properties)
        self.assertIn('ReadWritePaths='+str(self.root),properties)
        self.assertIn('--portal-session-directory',args);self.assertIn('--enable-connections',args)
        self.assertNotIn('/run/steve-portal-egress.sock',args)
    def test_native_supervisor_never_writes_framebuffer_padding(self):
        import inspect
        text=inspect.getsource(supervisor)
        self.assertNotIn('OpaqueFramebuffer',text)
        self.assertNotIn('/dev/fb0',text)

    def test_manual_or_nonroot_run_refused_before_manifest_or_hardware(self):
        for uid,nnp,cgroup in [(1000,1,'0::/system.slice/steve-wifi-session.service'),(0,0,'0::/system.slice/steve-wifi-session.service'),(0,1,'0::/wrong-unit')]:
            with patch.object(supervisor.os,'geteuid',return_value=uid),patch.object(supervisor.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:nnp)),patch.object(supervisor.Path,'read_text',return_value=cgroup),patch.object(supervisor.page_session,'admitted_code') as code:
                with self.assertRaises(ValueError):supervisor.root_admission(running=True)
                code.assert_not_called()
    def test_incomplete_installation_refused_before_hardware_or_display_claim(self):
        with patch.object(supervisor.os,'geteuid',return_value=0),patch.object(supervisor.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:1)),patch.object(supervisor.Path,'read_text',return_value='0::/system.slice/steve-wifi-session.service'),patch.object(supervisor.page_session,'private_mount_namespace'),patch.object(supervisor,'root_file',return_value=b'not-committed\n'),patch.object(supervisor.page_session,'admitted_code') as code:
            with self.assertRaisesRegex(ValueError,'completed-portal-installation'):supervisor.root_admission(running=True)
            code.assert_not_called()
    def test_network_manager_absence_cannot_block_native_reset_screen_admission(self):
        from contextlib import ExitStack
        users=iter(SimpleNamespace(pw_uid=value) for value in (1001,1002,1003))
        with ExitStack() as stack:
            for target,name,value in [(supervisor.os,'geteuid',0),(supervisor.Path,'read_text','0::/system.slice/steve-wifi-session.service'),(supervisor,'root_file',b'steve-public-signin-v1\n'),(supervisor.os,'uname',SimpleNamespace(machine='aarch64',release='4.9.191-steve-portal-candidate'))]:
                stack.enter_context(patch.object(target,name,return_value=value))
            stack.enter_context(patch.object(supervisor.ctypes,'CDLL',return_value=SimpleNamespace(prctl=lambda *args:1)))
            stack.enter_context(patch.object(supervisor.page_session,'private_mount_namespace'))
            stack.enter_context(patch.object(supervisor.page_session,'admitted_code'))
            stack.enter_context(patch.object(supervisor.page_session,'DISPLAY_HASHES',{}))
            stack.enter_context(patch.object(supervisor.page_session.display,'hardware_nodes'))
            stack.enter_context(patch.object(supervisor,'account',side_effect=lambda name:next(users)))
            stack.enter_context(patch.object(supervisor.Path,'lstat',return_value=SimpleNamespace(st_mode=0o140600,st_uid=0)))
            manager=stack.enter_context(patch.object(supervisor,'StableManager',side_effect=RuntimeError('synthetic missing daemon')))
            self.assertIsNone(supervisor.root_admission(running=True));manager.assert_not_called()

if __name__=='__main__':unittest.main()

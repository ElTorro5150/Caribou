import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0 and Path('/run').is_dir(),'root filesystem fixture')
class StatusUpgradeTests(unittest.TestCase):
    def setUp(self):
        source=Path(__file__).resolve().parents[2]
        sys.path.insert(0,str(source/'network-upload'))
        spec=importlib.util.spec_from_file_location('status_review',source/'admin/status_upgrade.py')
        self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
        self.parent=Path(os.environ.get('STEVE_STATUS_TEST_ROOT','/run'))
        self.root=Path(tempfile.mkdtemp(prefix='steve-status-synthetic-',dir=self.parent))
        self.release=self.root/'release';self.release.mkdir()
        self.current=self.root/'current';self.current.symlink_to(self.release)
        self.old_menu={'id':self.m.MENU_ID,'nodes':[],'owner':'retained public baseline'}
        self.other={'id':'synthetic-other-scene','nodes':[],'privateSetting':'synthetic-only'}
        self.original=(json.dumps([self.old_menu,self.other])+'\n').encode()
        p=self.release/'scenes.json';p.write_bytes(self.original);os.chown(p,1000,1000);p.chmod(0o600)
        self.code=self.root/'app.py';self.code.write_bytes(b'old = True\n');self.code.chmod(0o644)
        self.new=self.root/'frame_status.py'
        payload={str(self.code):b'new = True\n',str(self.new):b'status = True\n'}
        self.m.RELEASE=self.release;self.m.CURRENT=self.current
        self.m.RETAIN=self.root/'retained';self.m.CONTROL=self.root/'control'
        self.m.EXPECTED=set(payload);self.m.NEW_MODULE=str(self.new)
        self.m.PAYLOAD={n:{'data':base64.b64encode(d).decode(),'sha256':hashlib.sha256(d).hexdigest()} for n,d in payload.items()}
        self.m.PINS={str(self.code):hashlib.sha256(self.code.read_bytes()).hexdigest()}
        self.m.BASELINE=self.m.canonical(self.old_menu)
        self.m.MENU=base64.b64encode(json.dumps({**self.old_menu,'status':'available'}).encode()).decode()
        self.m.STATUS=base64.b64encode(json.dumps({'id':self.m.STATUS_ID,'nodes':[]}).encode()).decode()
        self.commands=[]
        self.states={u:'active' for u in ('frameos.service','steve5150-app.service','steve5150-caddy.service','steve-wifi-button.path')}
        def run(*args):
            self.commands.append(args)
            if args[1]=='stop':
                self.states[args[2]]='inactive'
                if args[2]=='steve5150-app.service':self.states['steve5150-caddy.service']='inactive'
            elif args[1] in ('start','restart'):self.states[args[2]]='active'
        def state(unit):return self.states.get(unit,'inactive')
        self.patches=[patch.object(self.m,'run',side_effect=run),patch.object(self.m.files,'state',side_effect=state),patch.object(self.m,'health')]
        for p in self.patches:p.start()
        self.m.health.side_effect=lambda:self.assertEqual(self.states['steve5150-caddy.service'],'active')

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        assert self.root.parent==self.parent and self.root.resolve()==self.root
        shutil.rmtree(self.root)

    def test_success_preserves_other_scenes_and_private_metadata(self):
        self.m.install();raw,value=self.m.scenes()
        self.assertIn(self.other,value);self.assertEqual(len(value),3)
        self.assertEqual((self.release/'scenes.json').stat().st_uid,1000)
        self.assertEqual((self.release/'scenes.json').stat().st_mode&0o777,0o600)
        self.assertTrue((self.m.CONTROL/'complete').exists())
        self.assertEqual((self.m.CONTROL/'scenes.before.json').read_bytes(),self.original)
        self.assertEqual(self.states['steve5150-caddy.service'],'active')
        self.assertIn(('/usr/bin/systemctl','start','steve5150-caddy.service'),self.commands)

    def test_health_failure_restores_original_code_and_scenes(self):
        self.m.health.side_effect=ValueError('synthetic health failure')
        with self.assertRaises(ValueError):self.m.install()
        self.assertEqual(self.code.read_bytes(),b'old = True\n');self.assertFalse(self.new.exists())
        self.assertEqual(self.m.scenes()[0],self.original)
        self.assertTrue((self.m.CONTROL/'recovered').exists())

    def test_frame_restart_failure_also_rolls_back(self):
        failed=False
        def command(*args):
            nonlocal failed
            self.commands.append(args)
            if args[1:]==('restart','frameos.service') and not failed:
                failed=True;raise ValueError('synthetic restart failure')
        self.m.run.side_effect=command
        with self.assertRaises(ValueError):self.m.install()
        self.assertEqual(self.m.scenes()[0],self.original)
        self.assertEqual(self.code.read_bytes(),b'old = True\n')

    def test_changed_baseline_refused_without_service_actions(self):
        self.code.write_bytes(b'changed = True\n')
        with self.assertRaises(ValueError):self.m.install()
        self.assertFalse(self.m.CONTROL.exists());self.assertEqual(self.commands,[])


if __name__=='__main__':unittest.main()

"""Actual root filesystem transaction; synthetic scenes and mocked services."""
import base64,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import menu_upgrade as upgrade

@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Isolated root filesystem fixture required')
class MenuUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='steve-menu-install-',dir='/run');self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);release=root/'release';release.mkdir();current=root/'current';current.symlink_to(release)
        self.old_menu={'id':upgrade.MENU_ID,'name':'Old public menu'}
        self.other={'id':'other','settings':{'publicSyntheticPreference':'preserve-exactly'}}
        self.before=(json.dumps([self.other,self.old_menu])+'\n').encode();self.scene=release/'scenes.json';self.scene.write_bytes(self.before);os.chown(self.scene,1000,1000);self.scene.chmod(0o600)
        self.new_menu={**self.old_menu,'name':'Five public buttons'}
        self.paths=[root/('code'+str(i)+'.py') for i in range(6)]
        payload={};pins={}
        for p in self.paths:
            p.write_bytes(b'OLD=1\n');p.chmod(0o644)
            payload[str(p)]={'data':base64.b64encode(b'NEW=1\n').decode(),'sha256':upgrade.files.digest(b'NEW=1\n')}
            pins[str(p)]=upgrade.files.digest(p.read_bytes())
        self.retain=root/'retained'
        for name,value in [('RELEASE',release),('CURRENT',current),('RETAIN',self.retain),('UNIT',str(self.paths[0])),('TARGETS',set(payload)),('PAYLOAD',payload),('PINS',pins),('BASELINE',upgrade.canonical(self.old_menu)),('MENU',base64.b64encode(json.dumps(self.new_menu).encode()).decode())]:
            p=patch.object(upgrade,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(upgrade.files,'state',side_effect=lambda unit:'inactive' if unit in ('steve-wifi-session.service','steve-upload-wifi.service') else 'active');p.start();self.addCleanup(p.stop)
        p=patch.object(upgrade,'run',return_value=None);self.run=p.start();self.addCleanup(p.stop)
        p=patch.object(upgrade.time,'sleep');p.start();self.addCleanup(p.stop)
    def test_complete_upgrade_retains_private_scene_and_preserves_other_scenes(self):
        upgrade.install()
        self.assertEqual(json.loads(self.scene.read_bytes()),[self.other,self.new_menu])
        self.assertEqual((self.retain/'scenes.before.json').read_bytes(),self.before)
        self.assertEqual(self.scene.stat().st_uid,1000);self.assertEqual(self.scene.stat().st_mode&0o777,0o600)
        self.assertTrue(all(p.read_bytes()==b'NEW=1\n' for p in self.paths))
        upgrade.recover();self.assertEqual(json.loads(self.scene.read_bytes())[1],self.new_menu)
    def test_restart_failure_restores_code_scenes_and_watcher_without_network_operations(self):
        failed=[False]
        def run(*args):
            if args==('/usr/bin/systemctl','restart','frameos.service') and not failed[0]:failed[0]=True;raise OSError('synthetic restart failure')
        self.run.side_effect=run
        with self.assertRaises(OSError):upgrade.install()
        self.assertEqual(self.scene.read_bytes(),self.before)
        self.assertTrue(all(p.read_bytes()==b'OLD=1\n' for p in self.paths))
        self.assertTrue((self.retain/'recovered').exists());upgrade.recover()
        self.assertIn(('/usr/bin/systemctl','start','steve-wifi-button.path'),[c.args for c in self.run.call_args_list])
        self.assertFalse(any('steve-upload-wifi.service' in c.args for c in self.run.call_args_list))
    def test_changed_menu_refused_before_any_service_or_code_change(self):
        self.scene.write_text(json.dumps([self.other,{**self.old_menu,'name':'Owner change'}]))
        with self.assertRaises(ValueError):upgrade.install()
        self.run.assert_not_called();self.assertFalse(self.retain.exists())
        self.assertTrue(all(p.read_bytes()==b'OLD=1\n' for p in self.paths))

if __name__=='__main__':unittest.main()

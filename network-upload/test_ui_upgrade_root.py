import base64,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import ui_upgrade as upgrade
@unittest.skipUnless(getattr(os,'geteuid',lambda:-1)()==0,'Isolated Linux root fixture required')
class RootUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='qr-ui-upgrade-',dir='/root');self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.retain=root/'retain';self.card=root/'connection_card.py';self.ui=root/'ui.py'
        self.old={str(self.card):b'OLD_CARD',str(self.ui):b'OLD_UI'}
        for name,data in self.old.items():Path(name).write_bytes(data);Path(name).chmod(0o644)
        self.payload={name:{'data':base64.b64encode(b'NEW_UI').decode(),'sha256':upgrade.files.digest(b'NEW_UI')} for name in self.old}
        self.pins={name:upgrade.files.digest(data) for name,data in self.old.items()}
        for name,value in [('PAYLOAD',self.payload),('PINS',self.pins),('EXPECTED',set(self.old)),('RETAIN',self.retain)]:
            p=patch.object(upgrade,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(upgrade.files,'state',side_effect=lambda unit:'active' if unit=='frameos.service' else 'inactive');self.state=p.start();self.addCleanup(p.stop)
        p=patch.object(upgrade.files,'run',side_effect=AssertionError('No service changes permitted'));p.start();self.addCleanup(p.stop)
    def test_exact_two_module_upgrade_and_retained_originals(self):
        upgrade.install()
        self.assertEqual(self.card.read_bytes(),b'NEW_UI');self.assertEqual(self.ui.read_bytes(),b'NEW_UI')
        self.assertEqual((self.retain/'original-0').read_bytes(),b'OLD_CARD')
        self.assertEqual((self.retain/'original-1').read_bytes(),b'OLD_UI')
        self.assertEqual(self.retain.stat().st_mode&0o777,0o700)
        upgrade.recover();self.assertEqual(self.card.read_bytes(),b'NEW_UI')
    def test_interrupted_second_write_recovers_first_without_service_action(self):
        put=upgrade.files.put
        def fail(path,*args,**kwargs):
            if path==self.ui:raise OSError('synthetic second write failure')
            return put(path,*args,**kwargs)
        with patch.object(upgrade.files,'put',side_effect=fail),self.assertRaises(OSError):upgrade.install()
        for name,data in self.old.items():self.assertEqual(Path(name).read_bytes(),data)
    def test_changed_baseline_refused_before_any_ui_write(self):
        self.ui.write_bytes(b'UNEXPECTED')
        with self.assertRaises(ValueError):upgrade.install()
        self.assertEqual(self.card.read_bytes(),b'OLD_CARD');self.assertFalse(self.retain.exists())
if __name__=='__main__':unittest.main()

import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import ui_upgrade as upgrade
class UpgradeTests(unittest.TestCase):
    def exercise(self,transaction_error=None,session='inactive'):
        payload={name:object() for name in upgrade.EXPECTED};pins={name:'fixed-pin' for name in upgrade.EXPECTED}
        tx=Mock();tx.journal={'complete':False}
        if transaction_error:tx.install.side_effect=transaction_error
        state=lambda unit:'active' if unit=='frameos.service' else session
        with patch.object(upgrade.os,'geteuid',return_value=0),patch.object(upgrade,'PAYLOAD',payload),patch.object(upgrade,'PINS',pins),patch.object(upgrade.files,'state',side_effect=state),patch.object(upgrade.files,'Transaction',return_value=tx),patch.object(upgrade.files,'run') as mutation,patch.object(upgrade,'recover') as recover:
            if transaction_error or session=='active':
                with self.assertRaises(ValueError):upgrade.install()
            else:upgrade.install()
            mutation.assert_not_called()
        return tx,recover
    def test_upgrade_writes_only_two_pinned_modules_without_service_operation(self):
        tx,recover=self.exercise();tx.install.assert_called_once();tx.save.assert_called_once()
        self.assertTrue(tx.journal['complete']);recover.assert_not_called()
    def test_open_wifi_panel_refused_before_file_transaction(self):
        tx,recover=self.exercise(session='active');tx.install.assert_not_called()
    def test_failed_transaction_does_not_report_completion(self):
        tx,recover=self.exercise(transaction_error=ValueError('synthetic mismatch'));self.assertFalse(tx.journal['complete'])
    def test_no_network_worker_password_or_timer_target(self):
        self.assertEqual({name.rsplit('/',1)[1] for name in upgrade.EXPECTED},{'ui.py','connection_card.py'})
if __name__=='__main__':unittest.main()

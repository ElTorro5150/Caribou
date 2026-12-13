import sys,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'network-pilot'))
from portal_flow import PortalAttempt,PortalFlow,NM

class AttemptTests(unittest.TestCase):
 def setUp(self):
  self.clock=Mock(return_value=1);self.manager=Mock();self.attempt=PortalAttempt(self.manager,self.clock)
  self.attempt.device='/wifi';self.attempt.active='/selected';self.attempt.checkpoint='/checkpoint';self.attempt.deadline=301
  self.values={'IpInterface':'wlan0','ActiveConnection':'/selected','State':100,'Ip4Connectivity':2,'Ip6Connectivity':1}
  self.manager.property.side_effect=lambda path,interface,name:2 if interface==NM+'.Connection.Active' else self.values[name]
  self.manager.manager.return_value=(4,) # Ethernet reports Internet while Wi-Fi is captive.
 def test_ethernet_internet_cannot_confirm_captive_wifi(self):
  self.assertEqual(self.attempt.connectivity(),'portal')
  with self.assertRaises(RuntimeError):self.attempt.keep()
  self.assertEqual(self.attempt.checkpoint,'/checkpoint')
  self.assertFalse(any(c.args[0]=='CheckpointDestroy' for c in self.manager.manager.call_args_list))
 def test_selected_device_online_can_be_kept(self):
  self.values['Ip4Connectivity']=4;self.attempt.keep();self.assertIsNone(self.attempt.checkpoint)
  self.assertEqual(self.manager.manager.call_args.args,('CheckpointDestroy','(o)',('/checkpoint',)))
 def test_unknown_and_limited_are_not_portal_or_online(self):
  for ip,state in [(0,'unknown'),(1,'unknown'),(3,'limited')]:
   self.values['Ip4Connectivity']=ip;self.assertEqual(self.attempt.connectivity(),state)
 def test_disconnected_device_waits_without_keep(self):
  self.values['State']=70;self.assertEqual(self.attempt.connectivity(),'connecting');self.manager.manager.assert_not_called()
 def test_other_active_connection_refused(self):
  self.values['ActiveConnection']='/other';self.assertEqual(self.attempt.connectivity(),'connecting')
  with self.assertRaises(RuntimeError):self.attempt.keep()
 def test_expiry_during_network_check_cannot_destroy_checkpoint(self):
  self.manager.manager.side_effect=lambda *args:self.clock.configure_mock(return_value=302)
  with self.assertRaises(RuntimeError):self.attempt.keep()
  self.assertEqual(self.attempt.checkpoint,'/checkpoint')
 def test_wired_device_cannot_masquerade_as_selected_wifi(self):
  self.values['IpInterface']='eth0'
  with self.assertRaises(RuntimeError):self.attempt.keep()
 def test_invalid_or_unavailable_device_state_refused(self):
  self.values['Ip4Connectivity']=True
  with self.assertRaises(RuntimeError):self.attempt.keep()

class FlowTests(unittest.TestCase):
 def setUp(self):
  self.attempt=Mock(checkpoint=None);self.browser=Mock();self.browser.can_launch.return_value=True
  self.flow=PortalFlow(self.attempt,self.browser)
 def begin(self,result='portal'):
  self.flow.connect('/visible-ap');self.attempt.connectivity.return_value=result;self.flow.check()
 def test_default_browser_refuses_before_any_network_change(self):
  flow=PortalFlow(self.attempt)
  with self.assertRaises(RuntimeError):flow.connect('/visible-ap')
  self.attempt.begin.assert_not_called()
 def test_open_page_requires_detected_portal_and_explicit_action(self):
  self.begin();self.browser.open.assert_not_called();self.flow.open_sign_in();self.browser.open.assert_called_once()
 def test_unknown_connectivity_does_not_automatically_open_browser(self):
  self.begin('unknown')
  with self.assertRaises(RuntimeError):self.flow.open_sign_in()
  self.browser.open.assert_not_called()
 def test_page_completion_does_not_confirm_network(self):
  self.begin();self.flow.open_sign_in();self.attempt.connectivity.return_value='online';self.flow.page_closed()
  self.assertEqual(self.flow.state,'ready-to-keep');self.attempt.keep.assert_not_called()
  self.flow.confirm();self.attempt.keep.assert_called_once();self.assertEqual(self.flow.state,'complete')
 def test_polling_online_while_page_open_cannot_keep_behind_the_browser(self):
  self.begin();self.flow.open_sign_in();self.attempt.connectivity.return_value='online'
  self.assertEqual(self.flow.check(),'ready-to-keep');self.assertEqual(self.flow.state,'signing-in')
  with self.assertRaises(RuntimeError):self.flow.confirm()
  self.flow.page_closed();self.assertEqual(self.flow.state,'ready-to-keep')
 def test_signin_page_without_internet_is_not_success(self):
  self.begin();self.flow.open_sign_in();self.assertEqual(self.flow.page_closed(),'needs-sign-in')
  with self.assertRaises(RuntimeError):self.flow.confirm()
  self.attempt.keep.assert_not_called()
 def test_browser_failure_still_attempts_cancel(self):
  self.begin();self.browser.close.side_effect=RuntimeError('synthetic browser crash')
  with self.assertRaises(RuntimeError):self.flow.cancel()
  self.attempt.cancel.assert_called_once();self.assertEqual(self.flow.state,'recovery-needed')
 def test_failed_keep_retains_recovery_and_does_not_report_complete(self):
  self.begin('online');self.attempt.keep.side_effect=RuntimeError('lost internet')
  with self.assertRaises(RuntimeError):self.flow.confirm()
  self.assertNotEqual(self.flow.state,'complete');self.assertTrue(self.flow.error)
 def test_failed_rollback_visible(self):
  self.begin();self.attempt.cancel.side_effect=RuntimeError('synthetic rollback failure')
  with self.assertRaises(RuntimeError):self.flow.cancel()
  self.assertEqual(self.flow.state,'recovery-needed')
 def test_cancel_before_and_after_selection(self):
  self.flow.cancel();self.assertEqual(self.flow.state,'choose');self.begin();self.flow.cancel();self.assertEqual(self.flow.state,'choose')
 def test_second_selection_and_unverified_keep_denied(self):
  self.begin()
  with self.assertRaises(RuntimeError):self.flow.connect('/another-ap')
  with self.assertRaises(RuntimeError):self.flow.confirm()
  self.attempt.begin.assert_called_once()
 def test_lost_admission_blocks_browser(self):
  self.begin();self.browser.can_launch.return_value=False
  with self.assertRaises(RuntimeError):self.flow.open_sign_in()
  self.browser.open.assert_not_called()
 def test_secured_and_saved_networks_use_existing_trusted_controller(self):
  self.flow.connect('/visible-ap',password='SYNTHETIC-ONLY');self.attempt.begin_secured.assert_called_once_with('/visible-ap','SYNTHETIC-ONLY');self.browser.open.assert_not_called()
  self.flow.cancel();self.flow.connect('/visible-saved',saved=True);self.attempt.begin_saved.assert_called_once_with('/visible-saved')
 def test_ambiguous_credentials_refused_before_selection(self):
  with self.assertRaises(ValueError):self.flow.connect('/visible-ap',saved=True,password='SYNTHETIC-ONLY')
  self.attempt.begin.assert_not_called();self.attempt.begin_saved.assert_not_called();self.attempt.begin_secured.assert_not_called()

if __name__=='__main__':unittest.main()

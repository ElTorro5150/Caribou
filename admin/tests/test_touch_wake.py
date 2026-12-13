import importlib.util,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from steve5150 import display_control,touch_wake

class TouchWakeTests(unittest.TestCase):
 def setUp(self):
  spec=importlib.util.spec_from_file_location('root_touch_wake',Path(__file__).parents[1]/'steve-touch-wake.py')
  self.m=importlib.util.module_from_spec(spec)
  with patch.dict(sys.modules,{'touch_wake':touch_wake,'display_control':display_control}):spec.loader.exec_module(self.m)
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.m.PROTECTED=self.root/'wifi-display'
  self.status={'bootId':'boot','screenAwake':False,'applied':True,'error':None,'updatedAt':100,'touchWakeContext':'a'*64}
 def test_lease_strictly_expires_after_five_minutes_monotonic(self):
  value={'bootId':'boot','context':'ctx','start':100.,'end':400.}
  self.assertTrue(touch_wake.valid_lease(value,boot='boot',identifier='ctx',now=399.9))
  for now in [99,400,401,float('nan')]:self.assertFalse(touch_wake.valid_lease(value,boot='boot',identifier='ctx',now=now))
  for changed in [{'bootId':'reboot'},{'context':'changed'},{'end':401},{'start':True},{'end':float('inf')}]:
   self.assertFalse(touch_wake.valid_lease({**value,**changed},boot='boot',identifier='ctx',now=200))
 def test_context_changes_on_phone_command_or_schedule_edit(self):
  value=touch_wake.context({'enabled':True},None)
  self.assertNotEqual(value,touch_wake.context({'enabled':False},None))
  self.assertNotEqual(value,touch_wake.context({'enabled':True},{'mode':'asleep','requestId':'new'}))
 def test_first_full_contact_consumed_through_release_frame(self):
  c=self.m.Contact()
  self.assertEqual(c.event(1,330,1),(True,False))
  self.assertEqual(c.event(3,53,900),(False,False))
  self.assertEqual(c.event(1,330,1),(False,False))
  self.assertEqual(c.event(0,0,0),(False,False))
  self.assertEqual(c.event(1,330,0),(False,False));self.assertTrue(c.consuming)
  self.assertEqual(c.event(0,0,0),(False,True));self.assertFalse(c.consuming)
 def test_no_wake_from_coordinates_keyboard_or_dropped_stream(self):
  c=self.m.Contact()
  for event in [(3,53,200),(1,30,1),(0,2,0),(0,0,0)]:self.assertEqual(c.event(*event),(False,False))
  c.event(0,3,0);self.assertEqual(c.event(1,330,1),(False,False))
 def test_stale_failed_foreign_or_awake_status_cannot_wake(self):
  self.assertTrue(self.m.asleep(self.status,'boot',110))
  for changed in [{'screenAwake':True},{'applied':False},{'error':'failed'},{'bootId':'old'},{'updatedAt':-100},{'touchWakeContext':'bad'}]:
   self.assertFalse(self.m.asleep({**self.status,**changed},'boot',110))
 def test_arm_refuses_active_contact_and_wifi_display(self):
  listener=self.m.Listener(4,'boot')
  with patch.object(self.m,'pressed',return_value=True),patch.object(self.m.fcntl,'ioctl') as ioctl:
   self.assertFalse(listener.arm());ioctl.assert_not_called()
  self.m.PROTECTED.mkdir()
  with patch.object(self.m,'pressed',return_value=False),patch.object(self.m.fcntl,'ioctl') as ioctl:
   self.assertFalse(listener.arm());ioctl.assert_not_called()
 def test_arm_drains_old_events_and_releases_if_press_races(self):
  listener=self.m.Listener(4,'boot')
  with patch.object(self.m,'pressed',side_effect=[False,False,True]),patch.object(self.m,'drain') as drain,patch.object(self.m.fcntl,'ioctl') as ioctl:
   self.assertFalse(listener.arm());drain.assert_called_once_with(4)
   self.assertEqual([call.args[-1] for call in ioctl.call_args_list],[1,0])
 def test_expiry_requests_schedule_and_retains_saved_preferences(self):
  lease=self.root/'lease.json';lease.write_text('{"end":100}')
  with patch.object(touch_wake,'LEASE',lease),patch.object(self.m.time,'monotonic',return_value=101),patch.object(self.m,'apply_schedule') as apply,patch.object(self.m,'pressed',return_value=True):
   self.m.Listener(4,'boot').tick(self.status);apply.assert_called_once();self.assertFalse(lease.exists())
 def test_wake_writes_only_root_runtime_lease_once(self):
  lease=self.root/'lease.json';listener=self.m.Listener(4,'boot');listener.grabbed=True
  with patch.object(touch_wake,'LEASE',lease),patch.object(self.m.time,'time',return_value=110),patch.object(self.m.time,'monotonic',return_value=200),patch.object(self.m,'apply_schedule') as apply:
   listener.event(1,330,1,self.status);listener.event(1,330,1,self.status)
   apply.assert_called_once();value=json.loads(lease.read_bytes());self.assertEqual(value['end'],500);self.assertEqual(lease.stat().st_mode&0o777,0o600)

if __name__=='__main__':unittest.main()

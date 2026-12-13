import importlib.util,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from steve5150 import display_control,touch_wake

class ScheduleTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.schedule={'enabled':True,'wakeTime':'05:30','sleepTime':'19:30','timezone':'America/Chicago'}
  self.schedule_path=self.root/'schedule.json';display_control.atomic_json(self.schedule_path,self.schedule)
  def load(name,file):
   spec=importlib.util.spec_from_file_location(name,Path(__file__).parents[1]/file)
   module=importlib.util.module_from_spec(spec);sys.modules[name]=module
   with patch.dict(sys.modules,{'display_control':display_control,'touch_wake':touch_wake}):spec.loader.exec_module(module)
   return module
  self.module=load('original_schedule','steve-display-schedule.py');wrapper=load('touch_schedule','steve-touch-schedule.py');self.wrapper=wrapper;wrapper.PROTECTED=self.root/'protected';wrapper.install_hooks(self.module)
  self.module.CONTROL_FILE=self.root/'control.json';self.module.STATUS_FILE=self.root/'status.json';self.module.BRIGHTNESS=self.root/'brightness';self.module.BRIGHTNESS.touch()
 def run_case(self,*,lease=False,now='2026-10-27T21:00',manual=None):
  if manual:
   issued=int(display_control.dt.datetime.fromisoformat(now).replace(tzinfo=display_control.CHICAGO).timestamp())
   display_control.atomic_json(self.module.CONTROL_FILE,display_control.make_request(manual,self.schedule,now=issued,boot='boot'))
  before=self.schedule_path.read_bytes()
  with patch.object(sys,'argv',['helper','--release',str(self.root),'--schedule-file',str(self.schedule_path),'--now',now]),patch.object(self.module,'boot_id',return_value='boot'),patch.object(touch_wake,'read_lease',return_value={'end':400} if lease else None),patch.object(touch_wake,'prepare_sleep',return_value=True) as arm,patch.object(self.module.time,'monotonic',return_value=100),patch.object(self.module.subprocess,'run') as command:
   self.module.main()
  self.assertEqual(before,self.schedule_path.read_bytes())
  return display_control.load_json(self.module.STATUS_FILE),command,arm
 def test_touch_temporarily_wakes_without_overwriting_manual_off(self):
  status,command,arm=self.run_case(lease=True,manual='asleep')
  self.assertTrue(status['temporaryWake']);self.assertTrue(status['screenAwake']);arm.assert_not_called()
  self.assertEqual(display_control.load_json(self.module.CONTROL_FILE)['mode'],'asleep')
  self.assertEqual(command.call_args.args[0][-1],'1')
 def test_expiry_restores_schedule_and_arms_before_off(self):
  status,command,arm=self.run_case()
  self.assertFalse(status['temporaryWake']);self.assertFalse(status['screenAwake']);arm.assert_called_once();self.assertTrue(status['touchWakeArmed'])
  self.assertEqual(command.call_args.args[0][-1],'0')
 def test_normal_wake_boundary_keeps_screen_awake_after_touch(self):
  status,command,arm=self.run_case(lease=True,now='2026-10-28T05:30')
  self.assertTrue(status['screenAwake']);self.assertFalse(status['temporaryWake']);arm.assert_not_called()
 def test_manual_wake_takes_precedence_without_temporary_limit(self):
  status,_,_=self.run_case(lease=True,manual='awake')
  self.assertTrue(status['screenAwake']);self.assertFalse(status['temporaryWake'])
 def test_local_recovery_stays_visible_then_returns_to_schedule(self):
  with patch.object(self.wrapper,'local_hold',return_value=True):status,_,arm=self.run_case()
  self.assertTrue(status['screenAwake']);self.assertTrue(status['localRecoveryActive']);arm.assert_not_called()
  status,_,_=self.run_case()
  self.assertFalse(status['screenAwake']);self.assertFalse(status['localRecoveryActive'])
 def test_display_hold_is_root_owned_and_bound_to_current_phone_request(self):
  import json,os
  self.wrapper.PROTECTED.mkdir(mode=0o700);self.wrapper.AUTHORITY=self.root/'authority.json'
  self.wrapper.AUTHORITY.write_text(json.dumps({'context':'current','bootId':'boot'}));self.wrapper.AUTHORITY.chmod(0o600)
  self.assertTrue(self.wrapper.local_hold('current','boot',owner=os.getuid()))
  self.assertFalse(self.wrapper.local_hold('new-phone-request','boot',owner=os.getuid()))
  self.assertFalse(self.wrapper.local_hold('current','next-boot',owner=os.getuid()))
  self.wrapper.AUTHORITY.chmod(0o644)
  self.assertFalse(self.wrapper.local_hold('current','boot',owner=os.getuid()))

if __name__=='__main__':unittest.main()

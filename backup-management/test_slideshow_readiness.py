"""The service can be active while its restored slideshow is still starting."""
import os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from linux_adapter import LinuxAdapter
from steve5150.frameos_control import FrameOSControlError

@unittest.skipUnless(hasattr(os,'O_DIRECTORY'),'Linux durable pending record')
class Readiness(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.state=Path(self.temp.name);(self.state/'pending-slideshow.json').write_text('retained')
  self.adapter=SimpleNamespace(state=self.state,frame=self.state/'frame.json',record=lambda key:{'interval':300,'imageOrder':'random'})
 def test_waits_for_http_and_initialized_state_before_writes(self):
  observed=[]
  states=[FrameOSControlError('not ready'),{'slideshowInterval':None},{'slideshowInterval':300}]
  def query(path):
   value=states.pop(0);observed.append('read')
   if isinstance(value,Exception):raise value
   return value
  with patch('steve5150.frameos_control.get_frameos_status',side_effect=query),patch('steve5150.frameos_control.set_slideshow_interval',side_effect=lambda *a:observed.append('interval')),patch('steve5150.frameos_control.set_slideshow_order',side_effect=lambda *a:observed.append('order')),patch('linux_adapter.time.sleep'):
   LinuxAdapter.apply_pending_slideshow(self.adapter)
  self.assertEqual(observed,['read','read','read','interval','order'])
  self.assertFalse((self.state/'pending-slideshow.json').exists())
 def test_timeout_retains_record_and_sends_no_settings(self):
  with patch('steve5150.frameos_control.get_frameos_status',side_effect=FrameOSControlError('not ready')),patch('steve5150.frameos_control.set_slideshow_interval') as interval,patch('steve5150.frameos_control.set_slideshow_order') as order,patch('linux_adapter.time.monotonic',side_effect=[0,1,31]),patch('linux_adapter.time.sleep'):
   with self.assertRaises(FrameOSControlError):LinuxAdapter.apply_pending_slideshow(self.adapter)
  interval.assert_not_called();order.assert_not_called()
  self.assertTrue((self.state/'pending-slideshow.json').exists())

if __name__=='__main__':unittest.main()

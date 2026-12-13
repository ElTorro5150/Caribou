import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import probe
ROOT='/org/freedesktop/NetworkManager'
class Clock:
    def __init__(self):self.value=0
    def monotonic(self):return self.value
    def sleep(self,seconds):self.value+=seconds
class Manager:
    def __init__(self,fail=None):self.fail=fail;self.calls=[]
    def preflight(self):
        self.calls.append('preflight')
        return {'owner':':1.2','device':ROOT+'/Devices/2','wired':ROOT+'/Devices/1','original':ROOT+'/Settings/1'}
    def checkpoint(self,lease):self.calls.append('checkpoint-wlan-only');return ROOT+'/Checkpoint/1'
    def activate(self,lease,password):
        self.calls.append('activate')
        saved=json.loads(probe.LEASE.read_bytes())
        assert saved['checkpoint']==lease['checkpoint'] and 'password' not in saved
        if self.fail=='activate':raise ValueError('synthetic-activation-failure')
        return ROOT+'/Settings/2',ROOT+'/ActiveConnection/2'
    def wait_ap(self,lease):self.calls.append('readback')
    def assert_active(self,lease):
        if self.fail=='link':raise ValueError('synthetic-radio-disconnect')
    def restore(self,lease):
        self.calls.append('restore')
        if self.fail=='restore':raise ValueError('synthetic-restore-review')
class Process:
    def __init__(self,failed=False):self.closed=failed
    def poll(self):return 1 if self.closed else None
    def terminate(self):self.closed=True
    def wait(self,timeout):return 0
    def kill(self):self.closed=True
@unittest.skipUnless(sys.platform=='linux','Linux owned-file lifecycle')
class LifecycleTests(unittest.TestCase):
    def scenario(self,fail=None):
        with tempfile.TemporaryDirectory(prefix='public-upload-trial-') as d:
            root=Path(d);manager=Manager(fail);clock=Clock();process=Process(fail=='dns')
            checks=[]
            def guard():
                checks.append(True)
                if fail=='forwarding' and len(checks)>=2:raise ValueError('synthetic-forwarding-refusal')
            with patch.multiple(probe,RUN=root,STATUS=root/'status.json',LEASE=root/'lease.json',OWNER=root/'owner.txt',UPLOAD_SECONDS=3),patch.object(probe,'admission'),patch.object(probe,'local_services_ready'),patch.object(probe,'no_forwarding',side_effect=guard),patch.object(probe,'Manager',return_value=manager),patch.object(probe.time,'monotonic',side_effect=clock.monotonic),patch.object(probe.time,'sleep',side_effect=clock.sleep),patch.object(probe.subprocess,'check_output',return_value='[]'),patch.object(probe.subprocess,'run'),patch.object(probe.subprocess,'Popen',return_value=process):
                if fail:
                    with self.assertRaises(ValueError):probe.run()
                else:probe.run()
                self.assertFalse(probe.OWNER.exists())
                state=json.loads(probe.STATUS.read_bytes())['state']
                self.assertNotIn('Password:',probe.STATUS.read_text())
                self.assertNotIn('password',probe.LEASE.read_text())
            self.assertEqual(manager.calls.count('restore'),1)
            self.assertLess(manager.calls.index('checkpoint-wlan-only'),manager.calls.index('activate'))
            if fail=='restore':self.assertNotEqual(state,'complete-trial-stopped-original-wifi-restored')
            else:self.assertEqual(state,'complete-trial-stopped-original-wifi-restored')
    def test_success_restores_and_removes_temporary_credentials(self):self.scenario()
    def test_activation_failure_restores(self):self.scenario('activate')
    def test_dns_failure_restores(self):self.scenario('dns')
    def test_forwarding_change_refuses_and_restores(self):self.scenario('forwarding')
    def test_lost_trial_link_stops_and_restores(self):self.scenario('link')
    def test_restore_failure_is_not_labeled_complete(self):self.scenario('restore')
if __name__=='__main__':unittest.main()

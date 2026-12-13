import unittest
from session_lifecycle import UploadSession
class Manager:
    def __init__(self,events):self.events=events
    def preflight(self):return {'owner':':1.2','device':'wifi','original':None}
    def checkpoint(self,lease):self.events.append('checkpoint');return 'checkpoint'
    def activate(self,lease,password):self.events.append('activate');return 'profile','active'
    def wait_ap(self,lease):self.events.append('ap-ready')
    def assert_active(self,lease):pass
    def restore(self,lease):self.events.append('restore')
class Backend:
    def __init__(self):self.events=[];self.now=0;self.fail=None;self.stop=False;self.published=False
    def step(self,name):
        self.events.append(name)
        if self.fail==name:raise ValueError(name)
    def admission(self):self.step('admission')
    def save_lease(self,lease):self.step('save')
    def no_forwarding(self):self.step('guard')
    def start_dns(self):self.step('dns-start');return self
    def ready(self):self.step('ready')
    def publish(self,password,deadline):
        self.step('publish');self.published=True
        assert len(password)==24 and password.isalnum()
    def clear_private_details(self):self.step('clear')
    def stop_dns(self,process):self.step('dns-stop')
    def stop_requested(self):return self.stop
    def poll(self):return 1 if self.fail=='dns-dead' else None
    def sleep(self,seconds):self.now+=100
class SessionTests(unittest.TestCase):
    def setup_session(self):
        b=Backend();m=Manager(b.events)
        return b,UploadSession(m,b,clock=lambda:b.now,sleep=b.sleep)
    def test_timeout_clears_private_card_stops_dns_and_restores(self):
        b,s=self.setup_session();s.run();self.assertEqual(s.state,'stopped')
        self.assertEqual(b.events[-3:],['clear','dns-stop','restore']);self.assertTrue(b.published)
        self.assertLess(b.events.index('ready'),b.events.index('publish'))
    def test_explicit_stop_restores_without_waiting_for_timeout(self):
        b,s=self.setup_session();b.stop=True;s.run();self.assertEqual(b.now,0)
        self.assertEqual(b.events[-1],'restore')
    def test_failed_readiness_never_publishes_and_always_restores(self):
        b,s=self.setup_session();b.fail='ready'
        with self.assertRaises(ValueError):s.run()
        self.assertFalse(b.published);self.assertEqual(b.events[-1],'restore');self.assertNotEqual(s.state,'stopped')
    def test_private_cleanup_failure_still_stops_dns_and_restores(self):
        b,s=self.setup_session();b.fail='clear'
        with self.assertRaises(ValueError):s.run()
        self.assertEqual(b.events[-2:],['dns-stop','restore']);self.assertNotEqual(s.state,'stopped')
    def test_dns_death_ends_session_and_restores(self):
        b,s=self.setup_session();b.fail='dns-dead'
        with self.assertRaisesRegex(ValueError,'local-dhcp'):s.run()
        self.assertEqual(b.events[-1],'restore')
    def test_checkpoint_persistence_failure_restores_before_activation(self):
        b,s=self.setup_session();b.fail='save'
        with self.assertRaises(ValueError):s.run()
        self.assertNotIn('activate',b.events);self.assertEqual(b.events[-1],'restore')
    def test_failed_admission_never_touches_private_state_or_network(self):
        b,s=self.setup_session();b.fail='admission'
        with self.assertRaises(ValueError):s.run()
        self.assertEqual(b.events,['admission'])
    def test_slow_start_never_publishes_expired_credentials(self):
        b,s=self.setup_session()
        def slow_ready():b.now=300
        b.ready=slow_ready
        with self.assertRaisesRegex(ValueError,'activation-used'):s.run()
        self.assertFalse(b.published);self.assertEqual(b.events[-1],'restore')
    def test_completed_session_cannot_be_replayed(self):
        b,s=self.setup_session();s.run();before=list(b.events)
        with self.assertRaisesRegex(ValueError,'single-use'):s.run()
        self.assertEqual(b.events,before)
if __name__=='__main__':unittest.main()

import copy
import unittest
from controller import Controller, UNITS


class Fake:
    def __init__(self):
        self.op=None;self.saved_preview=None;self.calls=[];self.fail=None;self.active=list(UNITS);self.pending=None
    def event(self,name):
        self.calls.append(name)
        if self.fail==name:self.fail=None;raise RuntimeError('synthetic interruption')
    def operation(self):return copy.deepcopy(self.op)
    def save_operation(self,value):self.op=copy.deepcopy(value);self.event('journal-'+value['phase'])
    def publish(self,*a,**k):self.event('publish-'+a[0]);return k
    def monotonic(self):return 100
    def boot_id(self):return 'synthetic-boot'
    def preview(self):return copy.deepcopy(self.saved_preview)
    def save_preview(self,value):self.saved_preview=copy.deepcopy(value)
    def status(self):self.event('status')
    def latest_verified(self):self.event('verify');return {'createdAt':'synthetic','photoCount':23,'archive':'fixed','sha256':'synthetic'}
    def admit_operation(self,action):self.event('admit');return list(UNITS),{'interval':30}
    def stop(self,active):self.event('stop');self.active=[u for u in self.active if u not in active]
    def start(self,active):self.event('start');self.active=[u for u in UNITS if u in self.active or u in active]
    def capture(self,slide):self.event('capture');return {'photoCount':23}
    def pending_slideshow(self,value):self.pending=value
    def apply_pending_slideshow(self):self.event('apply-slideshow')
    def new_checkpoint(self):self.event('new-checkpoint');return 'synthetic-checkpoint'
    def prepare_restore(self,*a):self.event('prepare-restore')
    def apply_restore(self,*a):self.event('apply-restore');return {'photoCount':23},{'interval':60}
    def rollback(self,*a):self.event('rollback')


class ControllerTests(unittest.TestCase):
    def test_status_and_preview_never_stop_services(self):
        io=Fake();c=Controller(io);c.perform('status');c.perform('preview')
        self.assertNotIn('stop',io.calls);self.assertNotIn('capture',io.calls)
        self.assertEqual(io.saved_preview['expires'],220)

    def test_backup_journals_before_stop_and_preserves_slideshow(self):
        io=Fake();Controller(io).perform('backup')
        self.assertLess(io.calls.index('journal-stopping'),io.calls.index('stop'))
        self.assertIsNone(io.pending);self.assertEqual(io.op['phase'],'complete')
        self.assertEqual(io.active,list(UNITS))

    def test_restore_requires_fresh_preview_and_same_boot(self):
        for value in [None,{'expires':99,'boot':'synthetic-boot'},{'expires':220,'boot':'other'}]:
            io=Fake();io.saved_preview=value
            with self.assertRaises(ValueError):Controller(io).perform('restore')
            self.assertNotIn('stop',io.calls)

    def test_failure_each_restore_stage_restores_services_and_requests_rollback(self):
        for stage in ['prepare-restore','apply-restore','start','apply-slideshow']:
            io=Fake();c=Controller(io);c.perform('preview');io.fail=stage
            with self.assertRaises(RuntimeError):c.perform('restore')
            self.assertEqual(io.active,list(UNITS));self.assertEqual(io.op['phase'],'recovered')
            self.assertIn('rollback',io.calls);self.assertEqual(io.pending,{'interval':30})

    def test_boot_recovery_does_not_start_dependents_recursively(self):
        io=Fake();io.op={'phase':'restoring','active':list(UNITS),'slideshow':{'interval':30},'checkpoint':'fixed','action':'restore'}
        Controller(io).recover(resume=False)
        self.assertIn('rollback',io.calls);self.assertNotIn('start',io.calls)
        self.assertEqual(io.pending,{'interval':30})

    def test_board_slideshow_restarts_before_pending_preferences_and_uploader(self):
        io = Fake()
        slideshow = 'steveos-frameos-smoke.service'
        uploader = 'steve5150-app.service'
        io.admit_operation = lambda action: ([slideshow, uploader], {'interval': 30})
        starts = []
        io.start = lambda active: starts.append((active, io.calls.count('apply-slideshow')))
        controller = Controller(io, units=(slideshow, uploader), slideshow_unit=slideshow)
        controller.perform('preview')
        controller.perform('restore')
        self.assertEqual(starts, [([slideshow], 0), ([uploader], 1)])

    def test_board_boot_recovery_rolls_back_before_services_start(self):
        io = Fake()
        slideshow = 'steveos-frameos-smoke.service'
        uploader = 'steve5150-app.service'
        io.op = {'phase': 'restoring', 'active': [slideshow, uploader],
                 'slideshow': {'interval': 30}, 'checkpoint': 'fixed'}
        Controller(io, units=(slideshow, uploader), slideshow_unit=slideshow).recover(resume=False)
        self.assertIn('rollback', io.calls)
        self.assertNotIn('start', io.calls)
        self.assertEqual(io.pending, {'interval': 30})
        self.assertEqual(io.op['phase'], 'recovered')

    def test_unknown_actions_never_call_adapter(self):
        io=Fake()
        with self.assertRaises(ValueError):Controller(io).perform('mount /dev/mmcblk0')
        self.assertEqual(io.calls,[])

    def test_committed_restore_never_rolls_back_after_uploader_restart_failure(self):
        io=Fake();c=Controller(io);c.perform('preview')
        original_start=io.start
        failed=False
        def start(active):
            nonlocal failed
            original_start(active)
            if 'steve5150-app.service' in active and not failed:
                failed=True
                raise RuntimeError('synthetic partially resumed authentication')
        io.start=start
        with self.assertRaises(RuntimeError):c.perform('restore')
        self.assertNotIn('rollback',io.calls)
        self.assertEqual(io.op['phase'],'complete')
        self.assertEqual(io.pending,{'interval':60})

    def test_committed_boot_recovery_preserves_restored_preferences(self):
        io=Fake();io.op={'phase':'data-committed','active':list(UNITS),'slideshow':{'interval':30},
                         'nextSlideshow':{'interval':60},'checkpoint':'fixed','action':'restore'}
        Controller(io).recover(resume=False)
        self.assertNotIn('rollback',io.calls);self.assertNotIn('start',io.calls)
        self.assertEqual(io.pending,{'interval':60});self.assertEqual(io.op['phase'],'complete')


if __name__=='__main__':unittest.main()

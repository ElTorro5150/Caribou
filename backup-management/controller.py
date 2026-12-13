"""Fixed-action backup orchestration. Effects live behind the reviewed adapter."""

UNITS = ('frameos.service', 'steve5150-app.service', 'steve5150-caddy.service',
         'steve-wifi-button.path', 'steve-touch-wake.path', 'steve-touch-wake.service',
         'steve-display-control.path', 'steve-display-schedule.timer', 'steve-display-schedule.service',
         'steve5150-remote.service', 'steve5150-tailnet.service')
BACKUP_WRITERS = ('steve5150-app.service','steve5150-caddy.service',
                  'steve5150-remote.service','steve5150-tailnet.service')
ACTIONS = {'status', 'backup', 'preview', 'restore', 'cancel'}


class Controller:
    def __init__(self, adapter, *, units=UNITS, slideshow_unit='frameos.service'):
        if slideshow_unit not in units:
            raise ValueError('slideshow service must be in the restore inventory')
        self.io = adapter
        self.units = units
        self.slideshow_unit = slideshow_unit

    def recover(self, resume=True):
        operation = self.io.operation()
        if not operation or operation['phase'] in ('complete', 'recovered'): return
        if any(unit not in self.units for unit in operation['active']):
            raise ValueError('fixed service inventory required')
        if operation['phase'] in ('data-committed','rollback-committed'):
            # Authentication may have resumed: never roll counters or data back.
            if operation.get('nextSlideshow') is not None:
                self.io.pending_slideshow(operation['nextSlideshow'])
            if resume:
                self.io.start([u for u in operation['active'] if u == self.slideshow_unit])
                if operation.get('nextSlideshow') is not None:self.io.apply_pending_slideshow()
                self.io.start([u for u in operation['active'] if u != self.slideshow_unit])
            operation['phase'] = 'complete' if operation['phase']=='data-committed' else 'recovered'
            self.io.save_operation(operation)
            if operation['phase']=='recovered':
                self.io.publish('error','Previous operation was interrupted; original data retained.')
            return
        if resume:self.io.stop(operation['active'])
        checkpoint = operation.get('checkpoint')
        if checkpoint:
            self.io.rollback(checkpoint)
        # On boot this is deferred until FrameOS is up; no startup dependency loop.
        operation['nextSlideshow']=operation['slideshow'] if self.slideshow_unit in operation['active'] else None
        operation['phase']='rollback-committed';self.io.save_operation(operation)
        self.recover(resume=resume)

    def perform(self, action):
        if action not in ACTIONS: raise ValueError('fixed backup action required')
        self.recover()
        if action == 'status':
            return self.io.status()
        if action == 'cancel':
            self.io.save_preview(None)
            return self.io.status()
        if action == 'preview':
            self.io.publish('checking', 'Checking the latest backup. Please wait.')
            selection = self.io.latest_verified()
            selection['expires'] = self.io.monotonic() + 120
            selection['boot'] = self.io.boot_id()
            self.io.save_preview(selection)
            return self.io.publish('preview', 'Restore replaces photos and saved preferences; current security revocations stay effective.',
                                   preview={k:selection[k] for k in ('createdAt','photoCount')})
        selection = None
        if action == 'restore':
            selection = self.io.preview()
            if not selection or selection['boot'] != self.io.boot_id() or not 0 < selection['expires'] - self.io.monotonic() <= 120:
                raise ValueError('fresh restore preview required')
            self.io.save_preview(None)  # One confirmation admits one restore attempt.
        active, slideshow = self.io.admit_operation(action)
        if not isinstance(active,list) or any(u not in self.units for u in active):
            raise ValueError('fixed service inventory required')
        operation = {'phase':'stopping','active':active,'slideshow':slideshow,'checkpoint':None,'action':action,'nextSlideshow':None}
        self.io.save_operation(operation)  # Durable before the first service stop.
        try:
            self.io.publish('working', 'Backing up. Please leave the drive connected.' if action == 'backup' else 'Restoring. Please leave the drive connected.')
            self.io.stop(active)
            if action == 'backup':
                operation['phase'] = 'backing-up'; self.io.save_operation(operation)
                result = self.io.capture(slideshow)
                next_slideshow = None  # Backup leaves the display engine and menu alone.
            else:
                operation['checkpoint'] = self.io.new_checkpoint()
                operation['phase'] = 'preparing-restore'; self.io.save_operation(operation)
                self.io.prepare_restore(operation['checkpoint'], selection, slideshow)
                operation['phase'] = 'restoring'; self.io.save_operation(operation)
                result, next_slideshow = self.io.apply_restore(operation['checkpoint'])
            operation['phase'] = 'resuming'; self.io.save_operation(operation)
            if next_slideshow is not None: self.io.pending_slideshow(next_slideshow)
            if next_slideshow is not None:
                self.io.start([u for u in active if u == self.slideshow_unit])
                self.io.apply_pending_slideshow()
            operation['nextSlideshow'] = next_slideshow
            operation['phase'] = 'data-committed'; self.io.save_operation(operation)
            self.io.start([u for u in active if next_slideshow is None or u != self.slideshow_unit])
            operation['phase'] = 'complete'; self.io.save_operation(operation)
            self.io.save_preview(None)
            return self.io.publish('ready', 'Backup verified.' if action == 'backup' else 'Restore completed.', last=result)
        except BaseException:
            self.recover()
            raise

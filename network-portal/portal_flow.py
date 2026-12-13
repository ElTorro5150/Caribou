"""Source-only portal controller. No browser, service or connection starts on import.

The future browser adapter has no NetworkManager authority. Its default denies
launching. Only a separately verified isolation implementation may replace it.
"""
from network_transaction import NetworkAttempt,NM

class PortalAttempt(NetworkAttempt):
    """Confirm the selected Wi-Fi, never another interface's Internet access."""
    def selected_active(self):
        if self.checkpoint is None or self.clock()>=self.deadline:
            raise RuntimeError('Connection confirmation expired')
        if self.manager.property(self.device,NM+'.Device','IpInterface')!='wlan0':
            raise RuntimeError('Selected Wi-Fi device required')
        if self.manager.property(self.device,NM+'.Device','State')!=100:
            return False
        current=self.manager.property(self.device,NM+'.Device','ActiveConnection')
        return current==self.active and self.manager.property(current,NM+'.Connection.Active','State')==2

    def connectivity(self):
        if not self.selected_active():return 'connecting'
        # This triggers a fresh check, but its aggregate return value can be full
        # because Ethernet works even when the selected Wi-Fi is still captive.
        self.manager.manager('CheckConnectivity','()',())
        if not self.selected_active():raise RuntimeError('Selected connection changed during verification')
        values=[self.manager.property(self.device,NM+'.Device',name) for name in ('Ip4Connectivity','Ip6Connectivity')]
        if any(type(value) is not int or value not in range(5) for value in values):
            raise RuntimeError('Device connectivity state unavailable')
        if 4 in values:return 'online'
        if 2 in values:return 'portal'
        if 3 in values:return 'limited'
        return 'unknown'

    def keep(self):
        if self.connectivity()!='online':raise RuntimeError('Selected Wi-Fi sign-in is not verified')
        if not self.selected_active():raise RuntimeError('Selected connection changed before confirmation')
        self.manager.manager('CheckpointDestroy','(o)',(self.checkpoint,))
        self.checkpoint=None

class UnavailableBrowser:
    def can_launch(self):return False
    def open(self):raise RuntimeError('Isolated sign-in browser unavailable')
    def close(self):pass

class PortalFlow:
    """Explicit selection/sign-in/keep, with independent server-side rollback.

    Closing a page does not confirm its claims or keep the connection. The
    controller rechecks Wi-Fi. A failed Keep leaves the checkpoint in place.
    """
    def __init__(self,attempt,browser=None):
        self.attempt=attempt;self.browser=browser or UnavailableBrowser()
        self.state='choose';self.error='';self.browser_open=False

    def connect(self,access_point,*,password=None,saved=False):
        if self.state!='choose':raise RuntimeError('Return to network selection first')
        if saved and password is not None:raise ValueError('Choose saved credentials or a new Wi-Fi key')
        # Admission precedes even checkpoint creation. Do not strand the owner on
        # a captive network when this installation cannot display its sign-in.
        if not self.browser.can_launch():
            self.error='Wi-Fi sign-in is not available on this installation.'
            raise RuntimeError('Browser isolation prerequisite not satisfied')
        self.state='connecting';self.error=''
        try:
            if saved:self.attempt.begin_saved(access_point)
            elif password is not None:self.attempt.begin_secured(access_point,password)
            else:self.attempt.begin(access_point)
        except Exception:
            self.state='recovery-needed' if self.attempt.checkpoint is not None else 'choose'
            self.error='Connection failed. Return to the previous network.'
            raise

    def check(self):
        if self.state not in ('connecting','needs-sign-in','limited','unknown','ready-to-keep','signing-in'):
            raise RuntimeError('An active connection attempt is required')
        try:result=self.attempt.connectivity()
        except Exception:
            self.state='recovery-needed';self.error='Connection verification ended. Return to the previous network.'
            raise
        next_state={'online':'ready-to-keep','portal':'needs-sign-in'}.get(result,result)
        if not self.browser_open:self.state=next_state
        return next_state

    def open_sign_in(self):
        if self.state!='needs-sign-in':raise RuntimeError('A detected sign-in page is required')
        if not self.browser.can_launch():raise RuntimeError('Browser isolation prerequisite no longer satisfied')
        self.browser.open();self.browser_open=True;self.state='signing-in'

    def page_closed(self):
        if self.state!='signing-in':raise RuntimeError('No sign-in page is open')
        self.browser.close();self.browser_open=False;return self.check()

    def confirm(self):
        if self.state!='ready-to-keep':raise RuntimeError('Verify the selected Wi-Fi first')
        try:self.attempt.keep()
        except Exception:
            self.error='Wi-Fi sign-in is not verified. Try again or return to the previous network.'
            raise
        self.state='complete';self.error=''

    def cancel(self):
        if self.state=='complete':raise RuntimeError('Completed connection has no pending rollback')
        try:
            try:
                self.browser.close();self.browser_open=False
            finally:self.attempt.cancel()
        except Exception:
            self.state='recovery-needed';self.error='Recovery needs attention. Check the previous network before continuing.'
            raise
        self.state='choose';self.error=''

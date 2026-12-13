"""Production session admission; deliberately not installed or wired to UI yet.

Uses the tested volatile AP and native rollback. Never reads saved credentials.
An initially disconnected radio must return disconnected, not join a guessed SSID.
"""
from manager import Manager,NM,ROOT

class SessionManager(Manager):
    def preflight(self):
        wifi=self.device('wlan0')
        if self.get(wifi,NM+'.Device','Interface')!='wlan0':
            raise ValueError('fixed-wifi-interface-required')
        if self.get(ROOT,NM,'Checkpoints'):
            raise ValueError('other-network-attempt-running')
        if not self.get(wifi,NM+'.Device.Wireless','WirelessCapabilities')&0x40:
            raise ValueError('radio-ap-support-required')
        state=self.get(wifi,NM+'.Device','State')
        if state not in (30,100):
            raise ValueError('radio-busy-or-unavailable')
        active=self.get(wifi,NM+'.Device','ActiveConnection')
        original=None
        if state==30:
            if active!='/':raise ValueError('disconnected-radio-identity-required')
        else:
            if active=='/':raise ValueError('original-connection-required')
            original=self.get(active,NM+'.Connection.Active','Connection')
            if original=='/':raise ValueError('original-profile-required')
        return {'owner':self.owner,'device':wifi,'original':original}

    def check_lifeline(self,lease):
        # An upload session must work without Ethernet. assert_active still checks
        # the owned active connection, Wi-Fi state and AP mode on every iteration.
        pass

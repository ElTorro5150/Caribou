"""Bounded session engine, independent of display and root request transport.

Not an installer. The root adapter must provide private publication, owned DHCP,
strict readiness checks and crash recovery. No network operations on import.
"""
import secrets,time
from model import UPLOAD_SECONDS

def new_password():
    return ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789') for _ in range(24))

class UploadSession:
    def __init__(self,manager,backend,*,clock=time.monotonic,sleep=time.sleep):
        self.manager,self.backend,self.clock,self.sleep=manager,backend,clock,sleep
        self.state='idle';self.stage='admission';self.lease=None;self.dns=None

    def run(self):
        if self.state!='idle':raise ValueError('session-is-single-use')
        self.state='starting'
        admitted=False
        try:
            self.backend.admission()
            admitted=True
            self.stage='preflight'
            self.lease=self.manager.preflight()
            self.lease['checkpoint']=self.manager.checkpoint(self.lease)
            self.backend.save_lease(self.lease)
            deadline=self.clock()+UPLOAD_SECONDS
            password=new_password()
            self.stage='activate'
            self.lease['apProfile'],self.lease['apActive']=self.manager.activate(self.lease,password)
            self.backend.save_lease(self.lease)
            self.stage='ap-readiness'
            self.manager.wait_ap(self.lease)
            self.backend.no_forwarding()
            self.stage='start-dns'
            self.dns=self.backend.start_dns()
            self.stage='https-dns-readiness'
            self.backend.ready()
            if self.dns.poll() is not None:raise ValueError('local-dhcp-dns-stopped')
            if self.clock()>=deadline:raise ValueError('activation-used-session-window')
            self.stage='publish'
            self.backend.publish(password,deadline)
            password=None
            self.state='active'
            while self.clock()<deadline and not self.backend.stop_requested():
                self.backend.no_forwarding();self.manager.assert_active(self.lease)
                if self.dns.poll() is not None:raise ValueError('local-dhcp-dns-stopped')
                self.sleep(.5)
        finally:
            self.state='stopping'
            # Always attempt rollback, even if private-card or DNS cleanup fails.
            # Never claim stopped if any cleanup operation failed.
            if admitted:
                try:
                    try:self.backend.clear_private_details()
                    finally:
                        if self.dns is not None:self.backend.stop_dns(self.dns)
                finally:
                    if self.lease is not None and 'checkpoint' in self.lease:
                        self.manager.restore(self.lease)
        self.state='stopped'

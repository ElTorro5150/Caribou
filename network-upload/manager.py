"""Owner-root trial API. No activation on import or metadata reads."""
import re,time
from model import settings,CHECKPOINT_SECONDS,ADDRESS
NM='org.freedesktop.NetworkManager'
ROOT='/org/freedesktop/NetworkManager'
class Manager:
    def __init__(self):
        from gi.repository import Gio,GLib
        self.Gio,self.GLib=Gio,GLib
        self.bus=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
        self.owner=self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus',
          'org.freedesktop.DBus','GetNameOwner',GLib.Variant('(s)',(NM,)),None,
          Gio.DBusCallFlags.NO_AUTO_START,3000,None).unpack()[0]
        if not re.fullmatch(r':[0-9]+[.][0-9]+',self.owner):raise ValueError('unique-manager-required')
    def call(self,path,interface,method,signature,values):
        return self.bus.call_sync(self.owner,path,interface,method,self.GLib.Variant(signature,values),
          None,self.Gio.DBusCallFlags.NO_AUTO_START,15000,None).unpack()
    def get(self,path,interface,name):
        return self.call(path,'org.freedesktop.DBus.Properties','Get','(ss)',(interface,name))[0]
    def method(self,name,signature,values):return self.call(ROOT,NM,name,signature,values)
    def device(self,name):return self.method('GetDeviceByIpIface','(s)',(name,))[0]
    def preflight(self):
        wifi=self.device('wlan0');wired=self.device('eth0')
        if self.get(wired,NM+'.Device','State')!=100:raise ValueError('wired-test-lifeline-required')
        if self.get(wifi,NM+'.Device','State')!=100:raise ValueError('working-original-wifi-required')
        if self.get(wifi,NM+'.Device','IpInterface')!='wlan0':raise ValueError('fixed-wifi-interface-required')
        if self.get(ROOT,NM,'Checkpoints'):raise ValueError('other-network-attempt-running')
        if not self.get(wifi,NM+'.Device.Wireless','WirelessCapabilities')&0x40:raise ValueError('radio-ap-support-required')
        active=self.get(wifi,NM+'.Device','ActiveConnection')
        original=self.get(active,NM+'.Connection.Active','Connection')
        return {'owner':self.owner,'device':wifi,'original':original,'wired':wired}
    def checkpoint(self,lease):
        return self.method('CheckpointCreate','(aouu)',([lease['device']],CHECKPOINT_SECONDS,2))[0]
    def activate(self,lease,password):
        V=self.GLib.Variant
        return self.method('AddAndActivateConnection2','(a{sa{sv}}ooa{sv})',
          (settings(V,password),lease['device'],'/',{'persist':V('s','volatile'),'bind-activation':V('s','dbus-client')}))[:2]
    def check_lifeline(self,lease):
        if self.get(lease['wired'],NM+'.Device','State')!=100:raise ValueError('wired-lifeline-lost')
    def wait_ap(self,lease,timeout=35):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            self.check_lifeline(lease)
            device=lease['device']
            if self.get(device,NM+'.Device','State')==100 and self.get(device,NM+'.Device.Wireless','Mode')==3:
                config=self.get(device,NM+'.Device','Ip4Config')
                if self.get(device,NM+'.Device','ActiveConnection')!=lease['apActive']:raise ValueError('trial-connection-changed')
                applied=self.call(device,NM+'.Device','GetAppliedConnection','(u)',(0,))[0]
                security=applied.get('802-11-wireless-security',{})
                if security.get('key-mgmt')!='wpa-psk' or security.get('proto')!=['rsn'] or security.get('pairwise')!=['ccmp'] or security.get('group')!=['ccmp'] or applied.get('ipv4',{}).get('method')!='manual':raise ValueError('protected-local-profile-readback-required')
                if any(row.get('address')==ADDRESS and row.get('prefix')==24 for row in self.get(config,NM+'.IP4Config','AddressData')):return
            time.sleep(.25)
        raise ValueError('ap-activation-not-ready')
    def assert_active(self,lease):
        self.check_lifeline(lease)
        if self.get(lease['device'],NM+'.Device','State')!=100 or self.get(lease['device'],NM+'.Device.Wireless','Mode')!=3 or self.get(lease['device'],NM+'.Device','ActiveConnection')!=lease['apActive']:raise ValueError('trial-link-changed')
    def restore(self,lease):
        if lease['owner']!=self.owner:raise ValueError('manager-restarted-review-required')
        checkpoint=lease.get('checkpoint')
        if checkpoint in self.get(ROOT,NM,'Checkpoints'):
            results=self.method('CheckpointRollback','(o)',(checkpoint,))[0]
            if results.get(lease['device'])!=0:raise ValueError('wifi-rollback-needs-review')
            # NetworkManager consumes the checkpoint during rollback.
            # A second destroy reports a false failure after successful recovery.
        until=time.monotonic()+35
        while time.monotonic()<until:
            device=lease['device']
            state=self.get(device,NM+'.Device','State')
            if lease['original'] is None and state==30:return
            if state==100:
                active=self.get(device,NM+'.Device','ActiveConnection')
                if active!='/' and self.get(active,NM+'.Connection.Active','Connection')==lease['original']:return
            time.sleep(.25)
        raise ValueError('original-wifi-not-yet-restored')

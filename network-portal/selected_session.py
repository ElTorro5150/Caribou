"""Read-only, authoritative selected-Wi-Fi lease for the future egress broker.

No caller-supplied address/DNS/gateway, mutation method, listener or browser launch.
"""
from dataclasses import dataclass
import ipaddress,re,time
from kernel_addresses import local_addresses

NM='org.freedesktop.NetworkManager'
ROOT='/org/freedesktop/NetworkManager'

@dataclass(frozen=True)
class AttemptIdentity:
    checkpoint:str
    device:str
    active:str
    def __post_init__(self):
        for value,kind in [(self.checkpoint,'Checkpoint'),(self.device,'Devices'),(self.active,'ActiveConnection')]:
            if not isinstance(value,str) or not re.fullmatch(re.escape(ROOT+'/'+kind+'/')+r'[0-9]{1,12}',value):
                raise ValueError('fixed-networkmanager-attempt-object-required')

class ReadOnlyNetworkManager:
    def __init__(self):
        from gi.repository import Gio,GLib
        self.Gio,self.GLib=Gio,GLib
        self.bus=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
    def owner(self):
        return self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus',
            'GetNameOwner',self.GLib.Variant('(s)',(NM,)),None,self.Gio.DBusCallFlags.NO_AUTO_START,1500,None).unpack()[0]
    def get(self,owner,path,interface,name):
        if not re.fullmatch(r':[0-9]+\.[0-9]+',owner):raise ValueError('unique-networkmanager-owner-required')
        return self.bus.call_sync(owner,path,'org.freedesktop.DBus.Properties','Get',
            self.GLib.Variant('(ss)',(interface,name)),None,self.Gio.DBusCallFlags.NO_AUTO_START,1500,None).unpack()[0]

@dataclass(frozen=True)
class NetworkSnapshot:
    owner:str
    created:int
    timeout:int
    configurations:tuple
    wifi_addresses:tuple
    gateways:tuple
    dns:tuple
    local_addresses:tuple

class SnapshotReader:
    def __init__(self,manager,*,addresses=local_addresses,clock=time.monotonic):
        self.manager,self.addresses,self.clock=manager,addresses,clock
    def read(self,identity):
        until=self.clock()+3;owner=self.manager.owner()
        def get(path,interface,name):
            if self.clock()>=until:raise TimeoutError('selected-context-read-timeout')
            return self.manager.get(owner,path,interface,name)
        if identity.checkpoint not in get(ROOT,NM,'Checkpoints'):raise ValueError('selected-checkpoint-no-longer-active')
        if list(get(identity.checkpoint,NM+'.Checkpoint','Devices'))!=[identity.device]:raise ValueError('wifi-only-checkpoint-required')
        created=get(identity.checkpoint,NM+'.Checkpoint','Created');timeout=get(identity.checkpoint,NM+'.Checkpoint','RollbackTimeout')
        if type(created) is not int or created<0 or type(timeout) is not int or not 1<=timeout<=300:
            raise ValueError('bounded-automatic-rollback-required')
        if get(identity.device,NM+'.Device','IpInterface')!='wlan0' or get(identity.device,NM+'.Device','State')!=100:
            raise ValueError('selected-wifi-device-not-active')
        if get(identity.device,NM+'.Device','ActiveConnection')!=identity.active or get(identity.active,NM+'.Connection.Active','State')!=2:
            raise ValueError('selected-active-connection-changed')
        configurations=[];wifi=[];gateways=[];dns=[]
        for version in (4,6):
            path=get(identity.device,NM+'.Device','Ip'+str(version)+'Config');configurations.append(path)
            if path=='/':continue
            if not isinstance(path,str) or not re.fullmatch(re.escape(ROOT+'/IP'+str(version)+'Config/')+r'[0-9]{1,12}',path):
                raise ValueError('selected-ip-configuration-required')
            interface=NM+'.IP'+str(version)+'Config'
            rows=get(path,interface,'AddressData')
            if not isinstance(rows,(list,tuple)) or len(rows)>32:raise ValueError('bounded-wifi-addresses-required')
            for row in rows:
                value=ipaddress.ip_address(row['address'])
                if value.version!=version or value.is_unspecified or value.is_multicast:raise ValueError('invalid-wifi-address')
                wifi.append(str(value))
            gateway=get(path,interface,'Gateway')
            if gateway:
                value=ipaddress.ip_address(gateway)
                if value.version!=version:raise ValueError('wifi-gateway-family-mismatch')
                gateways.append(str(value))
            if version==4:
                records=get(path,interface,'NameserverData')
                if not isinstance(records,(list,tuple)) or len(records)>4:raise ValueError('bounded-wifi-dns-required')
                names=[row['address'] for row in records]
            else:
                records=get(path,interface,'Nameservers')
                if not isinstance(records,(list,tuple)) or len(records)>4:raise ValueError('bounded-wifi-dns-required')
                names=[bytes(row) for row in records]
            for name in names:
                value=ipaddress.ip_address(name)
                if value.version!=version:raise ValueError('wifi-dns-family-mismatch')
                dns.append(str(value))
        own=tuple(sorted({str(ipaddress.ip_address(v)) for v in self.addresses()}))
        if not wifi or not set(wifi)<=set(own) or not 1<=len(set(dns))<=4:
            raise ValueError('kernel-backed-wifi-context-required')
        if self.manager.owner()!=owner or self.clock()>=until:raise ValueError('networkmanager-owner-or-context-changed')
        return NetworkSnapshot(owner,created,timeout,tuple(configurations),tuple(sorted(set(wifi))),tuple(sorted(set(gateways))),tuple(sorted(set(dns))),own)

class SelectedLease:
    def __init__(self,identity,reader,*,clock=time.monotonic,boottime=lambda:time.clock_gettime(time.CLOCK_BOOTTIME)):
        self.identity,self.reader,self.clock=identity,reader,clock
        self.snapshot=reader.read(identity);now=clock()
        remaining=self.snapshot.created/1000+self.snapshot.timeout-boottime()
        if not 0<remaining<=300:raise ValueError('checkpoint-already-expired-or-unbounded')
        self.deadline=now+remaining;self.closed=False
    def selected(self):
        if self.closed or self.clock()>=self.deadline:return False
        try:current=self.reader.read(self.identity)
        except Exception:self.closed=True;return False
        if self.closed or current!=self.snapshot or self.clock()>=self.deadline:self.closed=True;return False
        return True
    def close(self):self.closed=True

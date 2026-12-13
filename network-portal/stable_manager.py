"""Native controller NM adapter pinned to one daemon, without auto-start."""
import re
from network_transaction import GioNetworkManager as OriginalManager
from selected_session import NM

class StableManager(OriginalManager):
    def __init__(self):
        super().__init__();self.unique_owner=self.current_owner()
    def current_owner(self):
        value=self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',
            self.GLib.Variant('(s)',(NM,)),None,self.Gio.DBusCallFlags.NO_AUTO_START,1500,None).unpack()[0]
        if not re.fullmatch(r':[0-9]+\.[0-9]+',value):raise ValueError('unique-network-manager-owner-required')
        return value
    def owner(self):
        if self.current_owner()!=self.unique_owner:raise ValueError('network-manager-was-replaced')
        return self.unique_owner
    def call(self,path,interface,method,signature,values):
        owner=self.owner()
        return self.bus.call_sync(owner,path,interface,method,self.GLib.Variant(signature,values),None,
            self.Gio.DBusCallFlags.NO_AUTO_START,25000 if method=='CheckConnectivity' else 15000,None).unpack()

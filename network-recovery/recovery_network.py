"""The ordinary chooser API, without automatic activation of a missing daemon."""
from network_transaction import GioNetworkManager as OriginalManager
class GioNetworkManager(OriginalManager):
    def call(self,path,interface,method,signature,values):
        return self.bus.call_sync('org.freedesktop.NetworkManager',path,interface,method,
            self.GLib.Variant(signature,values),None,self.Gio.DBusCallFlags.NO_AUTO_START,15000,None).unpack()

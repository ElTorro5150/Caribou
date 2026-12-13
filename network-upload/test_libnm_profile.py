"""Validate synthetic settings with libnm itself; never contact the daemon."""
import ctypes as c
import ctypes.util
import sys,unittest
from model import settings
@unittest.skipUnless(sys.platform=='linux' and ctypes.util.find_library('nm'),'Linux libnm available')
class LibnmProfile(unittest.TestCase):
    def test_complete_local_only_wpa2_profile_is_valid(self):
        try:from gi.repository import GLib
        except ImportError:self.skipTest('GLib GI unavailable')
        text=GLib.Variant('a{sa{sv}}',settings(GLib.Variant,'SyntheticPublicPassword42')).print_(True).encode()
        g=c.CDLL(ctypes.util.find_library('glib-2.0'));n=c.CDLL(ctypes.util.find_library('nm'));o=c.CDLL(ctypes.util.find_library('gobject-2.0'))
        g.g_variant_parse.argtypes=[c.c_void_p,c.c_char_p,c.c_void_p,c.c_void_p,c.POINTER(c.c_void_p)];g.g_variant_parse.restype=c.c_void_p
        g.g_variant_unref.argtypes=[c.c_void_p]
        n.nm_simple_connection_new_from_dbus.argtypes=[c.c_void_p,c.POINTER(c.c_void_p)];n.nm_simple_connection_new_from_dbus.restype=c.c_void_p
        n.nm_connection_verify.argtypes=[c.c_void_p,c.POINTER(c.c_void_p)];n.nm_connection_verify.restype=c.c_int
        o.g_object_unref.argtypes=[c.c_void_p]
        error=c.c_void_p();variant=g.g_variant_parse(None,text,None,None,c.byref(error));self.assertTrue(variant)
        conn=None
        try:
            conn=n.nm_simple_connection_new_from_dbus(variant,c.byref(error));self.assertTrue(conn)
            self.assertTrue(n.nm_connection_verify(conn,c.byref(error)))
        finally:
            if conn:o.g_object_unref(conn)
            g.g_variant_unref(variant)
if __name__=='__main__':unittest.main()

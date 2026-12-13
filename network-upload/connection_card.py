"""Private in-memory upload connection card. No network, files or logging.

UI integration must supply the authenticated local session's credentials, never
arbitrary browser data. QR generation uses pinned MIT-licensed Project Nayuki.
"""
import re
from model import SSID, URL
from vendor.qrcodegen import QrCode

def wifi_payload(password):
    if not isinstance(password,str) or not re.fullmatch(r'[A-Za-z0-9]{24}',password):
        raise ValueError('private-generated-session-password-required')
    return 'WIFI:T:WPA;S:'+SSID+';P:'+password+';;'

def wifi_matrix(password):
    qr=QrCode.encode_text(wifi_payload(password),QrCode.Ecc.MEDIUM)
    return tuple(tuple(qr.get_module(x,y) for x in range(qr.get_size())) for y in range(qr.get_size()))

class ConnectionCard:
    def __init__(self,password,on_stop):
        import gi
        gi.require_version('Gtk','3.0')
        from gi.repository import Gtk,Gdk
        self.matrix=wifi_matrix(password)
        self.cleared=False
        self.widget=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=20)
        self.widget.set_border_width(16)
        size=len(self.matrix);scale=6;border=4;side=(size+border*2)*scale
        # Native widget backgrounds avoid the framebuffer's bitmap-image path.
        # No Python Cairo binding, pixbuf, image loader or file is involved.
        self.code=Gtk.EventBox();self.code.set_size_request(side,side)
        self.code.set_valign(Gtk.Align.CENTER);self.code.set_halign(Gtk.Align.CENTER)
        self.code.override_background_color(Gtk.StateFlags.NORMAL,Gdk.RGBA(1,1,1,1))
        self.canvas=Gtk.Fixed();self.canvas.set_size_request(side,side);self.code.add(self.canvas)
        for y,row in enumerate(self.matrix):
            x=0
            while x<size:
                if not row[x]:x+=1;continue
                start=x
                while x<size and row[x]:x+=1
                bar=Gtk.EventBox();bar.set_size_request((x-start)*scale,scale)
                bar.override_background_color(Gtk.StateFlags.NORMAL,Gdk.RGBA(0,0,0,1))
                self.canvas.put(bar,(start+border)*scale,(y+border)*scale)
        self.widget.pack_start(self.code,False,False,0)
        info=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
        self.widget.pack_start(info,True,True,0)
        for text in ['Upload Wi-Fi is ready','1. Scan this code to join Steve. No password typing.',
                     '2. Stay connected if it says No Internet.',
                     '3. Open '+URL,'Use your existing upload passkey.',
                     'Network: '+SSID]:
            label=Gtk.Label(label=text);label.set_xalign(0);label.set_line_wrap(True)
            info.pack_start(label,False,False,0)
        self.widget.connect('destroy',lambda *_:self.clear())

    def clear(self):
        if self.cleared:return
        self.cleared=True;self.matrix=()
        for child in self.canvas.get_children():child.destroy()
        self.code.hide()


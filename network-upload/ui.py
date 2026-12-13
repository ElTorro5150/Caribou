"""Trusted native upload dialog. Private credentials stay in memory."""
import threading
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,GLib,Gdk
from client import request
from connection_card import ConnectionCard

BLOCKING={'starting','active','stopping','needs-review','unknown'}

class UploadDialog:
    def __init__(self,parent,on_state,on_done,*,transport=request,autostart=False):
        self.transport,self.on_state,self.on_done=transport,on_state,on_done
        self.closed=False;self.busy=False;self.card=None;self.password=None
        self.start_once=autostart is True
        self.dialog=Gtk.Dialog(title='Phone upload Wi-Fi',transient_for=parent,modal=True,destroy_with_parent=True)
        # The physical panel consumes alpha even though the X root is RGB24.
        # Let GTK paint all 32 bits itself, rather than racing Xorg in /dev/fb0.
        visual=self.dialog.get_screen().get_rgba_visual()
        if visual is None or visual.get_depth()!=32:raise ValueError('opaque-upload-visual-unavailable')
        self.dialog.set_visual(visual)
        # A complete appliance page avoids overlapping the parent's logo and
        # does not depend on a desktop window manager centering a transient.
        self.dialog.set_decorated(False)
        self.dialog.set_default_size(1024,600)
        self.dialog.move(0,0)
        self.dialog.get_style_context().add_class('upload-dialog')
        provider=Gtk.CssProvider()
        provider.load_from_data(b'.upload-dialog {background-color:#0b1020;color:#f8fafc;} .upload-dialog label {color:#f8fafc;font:20px sans-serif;} .upload-dialog .upload-mark {border:2px solid #fb923c;border-radius:16px;padding:10px;font:24px sans-serif;font-weight:900;} .upload-dialog .upload-title {font:30px sans-serif;font-weight:700;} .upload-dialog button {background-image:none;background-color:#334155;color:#f8fafc;border:0;border-radius:12px;padding:10px;font:20px sans-serif;} .upload-dialog button:disabled label {color:#94a3b8;}')
        self.css_screen=Gdk.Screen.get_default();self.css_provider=provider
        Gtk.StyleContext.add_provider_for_screen(self.css_screen,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION+1)
        self.start=self.dialog.add_button('Start upload Wi-Fi',101)
        self.stop=self.dialog.add_button('Stop upload Wi-Fi',102)
        self.dialog.add_button('Back to Wi-Fi',Gtk.ResponseType.CLOSE)
        self.dialog.add_button('Return to slideshow',103)
        self.body=self.dialog.get_content_area();self.body.set_spacing(12);self.body.set_border_width(16)
        self.header=Gtk.Box(spacing=14)
        self.mark=Gtk.Label(label='5150');self.mark.get_style_context().add_class('upload-mark')
        self.header.pack_start(self.mark,False,False,0)
        title=Gtk.Label(label='Steve Wi-Fi');title.get_style_context().add_class('upload-title')
        self.header.pack_start(title,False,False,0);self.body.pack_start(self.header,False,False,0)
        self.message=Gtk.Label(label='Checking upload Wi-Fi...');self.message.set_line_wrap(True)
        self.message.set_margin_top(12);self.body.pack_start(self.message,False,False,0)
        self.start.set_sensitive(False);self.stop.set_sensitive(False)
        self.dialog.connect('response',self.response)
        self.dialog.connect('destroy',self.destroyed)
        self.dialog.show_all();self.fetch('status')
        self.timer=GLib.timeout_add_seconds(1,self.tick)

    def clear_card(self):
        if self.card is not None:self.card.clear();self.card.widget.destroy();self.card=None
        self.password=None

    def destroyed(self,*_):
        self.closed=True;self.clear_card()
        Gtk.StyleContext.remove_provider_for_screen(self.css_screen,self.css_provider)

    def response(self,dialog,response):
        if response==101:self.fetch('start')
        elif response==102:self.fetch('stop')
        else:
            self.dialog.destroy()
            if response==103:self.on_done()

    def render(self,value):
        state=value.get('state','unknown');self.on_state(state)
        self.start.set_sensitive(state in ('idle','stopped'))
        self.stop.set_sensitive(state in ('starting','active','stopping'))
        messages={'idle':'Start a protected Wi-Fi connection for photo uploads. It closes automatically after about four minutes.',
          'stopped':'Upload Wi-Fi is off. Steve has returned to his previous Wi-Fi state.',
          'starting':'Starting protected upload Wi-Fi. Please wait...',
          'stopping':'Closing upload Wi-Fi and restoring the previous connection...',
          'needs-review':'Upload Wi-Fi needs attention. Automatic recovery remains available; do not start another connection yet.'}
        if state=='active' and 'password' in value:
            if self.password!=value['password']:
                self.clear_card();self.card=ConnectionCard(value['password'],lambda:self.fetch('stop'))
                self.password=value['password'];self.body.pack_start(self.card.widget,True,True,0);self.card.widget.show_all()
            self.message.set_text('Upload Wi-Fi closes in '+str(value.get('remainingSeconds',0))+' seconds. You can return to the slideshow while uploading.')
        else:
            self.clear_card();self.message.set_text(messages.get(state,'Upload Wi-Fi status is unavailable. Close this screen and try again.'))

    def fetch(self,action):
        if self.closed or self.busy:return
        self.busy=True
        # Keep the existing visual state during background status polling.
        # Only an explicit state-changing request temporarily disables actions.
        if action in ('start','stop'):
            self.start.set_sensitive(False);self.stop.set_sensitive(False)
            self.on_state('starting' if action=='start' else 'stopping')
        def work():
            try:value=self.transport(action)
            except Exception:value={'state':'unknown'}
            def finish():
                self.busy=False
                if not self.closed:
                    start_once,self.start_once=self.start_once,False
                    try:
                        self.render(value)
                        if start_once and value.get('state') in ('idle','stopped'):self.fetch('start')
                    except Exception:self.clear_card();self.message.set_text('Could not display upload Wi-Fi. Use Stop or close this screen.')
                return False
            GLib.idle_add(finish)
        threading.Thread(target=work,daemon=True).start()

    def tick(self):
        if self.closed:return False
        self.fetch('status');return True

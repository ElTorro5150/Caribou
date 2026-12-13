"""Ephemeral WebKit sign-in UI; no NetworkManager or system-control authority.

Not wired into Steve yet. Production invocation requires the separately verified
isolated launcher and connection broker. There is no unsafe/local-probe fallback.
"""
import argparse,ctypes,os,socket,sys
from types import SimpleNamespace
from urllib.parse import urlsplit
if __name__=='__main__':sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from browser_policy import host_name

SETTINGS={
    'enable-developer-extras':False,'enable-media-stream':False,
    'enable-mediasource':False,'enable-encrypted-media':False,
    'enable-html5-database':False,'enable-html5-local-storage':False,
    'enable-offline-web-application-cache':False,
    'javascript-can-access-clipboard':False,
    'javascript-can-open-windows-automatically':False,
    'allow-file-access-from-file-urls':False,
    'allow-universal-access-from-file-urls':False,'enable-fullscreen':False,
    'enable-write-console-messages-to-stdout':False,
    'enable-webgl':False,
}
FORBIDDEN=('/srv','/mnt','/home/sonic','/root','/var/lib/NetworkManager',
    '/etc/NetworkManager','/etc/ssh','/run/dbus','/run/systemd')

def web_address(value):
    if not isinstance(value,str) or not 1<=len(value)<=8192 or not value.isascii() or any(ord(c)<33 or ord(c)==127 for c in value):
        raise ValueError('http-or-https-address-required')
    parsed=urlsplit(value)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError('http-or-https-address-required')
    host_name(parsed.hostname)
    # The broker authorizes port 2050 only at the selected Wi-Fi gateway.
    ports=(None,80,2050) if parsed.scheme=='http' else (None,443)
    if parsed.port not in ports:raise ValueError('standard-web-or-portal-port-required')
    return value

def admit_process():
    import pwd
    if os.geteuid()==0 or pwd.getpwuid(os.geteuid()).pw_name!='steve-portal':raise RuntimeError('isolated-browser-account-required')
    if ctypes.CDLL(None).prctl(39,0,0,0,0)!=1:raise RuntimeError('no-new-privileges-required')
    if {name for _,name in socket.if_nameindex()}!={'lo'}:raise RuntimeError('private-browser-network-namespace-required')
    status={line.split(':',1)[0]:line.split(':',1)[1].strip() for line in open('/proc/self/status') if ':' in line}
    if int(status['CapEff'],16):raise RuntimeError('unprivileged-browser-required')
    if any(os.path.lexists(path) for path in FORBIDDEN):raise RuntimeError('minimal-private-filesystem-required')
    if any(os.environ.get(key) for key in ('WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS','WEBKIT_FORCE_SANDBOX')):
        raise RuntimeError('sandbox-override-environment-refused')

def secure_settings(settings):
    for name,value in SETTINGS.items():
        if settings.find_property(name) is None:raise RuntimeError('required-webkit-setting-unavailable')
        settings.set_property(name,value)
        if settings.get_property(name)!=value:raise RuntimeError('required-webkit-setting-not-applied')

def create_window(uri,on_done):
    """Library entry for isolated synthetic rendering tests and the launcher."""
    web_address(uri)
    import gi
    gi.require_version('Gtk','3.0');gi.require_version('WebKit2','4.1')
    from gi.repository import Gtk,WebKit2,GLib,Gdk
    manager=WebKit2.WebsiteDataManager.new_ephemeral()
    manager.set_persistent_credential_storage_enabled(False)
    manager.set_tls_errors_policy(WebKit2.TLSErrorsPolicy.FAIL)
    manager.set_network_proxy_settings(WebKit2.NetworkProxyMode.CUSTOM,
        WebKit2.NetworkProxySettings.new('http://127.0.0.1:8877',[]))
    if not manager.is_ephemeral() or manager.get_persistent_credential_storage_enabled():raise RuntimeError('ephemeral-browser-required')
    context=WebKit2.WebContext.new_with_website_data_manager(manager)
    context.set_sandbox_enabled(True)
    if not context.get_sandbox_enabled():raise RuntimeError('webkit-process-sandbox-required')
    view=WebKit2.WebView.new_with_context(context);secure_settings(view.get_settings())
    view.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    if view.get_settings().get_hardware_acceleration_policy()!=WebKit2.HardwareAccelerationPolicy.NEVER:
        raise RuntimeError('software-browser-rendering-required')
    window=Gtk.Window(title='Steve Wi-Fi Sign-in');window.set_default_size(1024,600);window.fullscreen()
    css=Gtk.CssProvider();css.load_from_data(b'button {font:20px sans-serif;padding:6px;min-height:40px} entry {font:20px sans-serif} label {font:17px sans-serif} window {background:#111827;color:#f8fafc}')
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6);bar=Gtk.Box(spacing=5)
    address=Gtk.Entry();address.set_placeholder_text('Sign-in page address')
    status=Gtk.Label(label='Sign in, then press Done to return to Wi-Fi. Confirm the connection there.')
    status.set_line_wrap(True)
    result={'closed':False,'failed':False}
    def done(*_):
        if not result['closed']:
            result['closed']=True;on_done()
    window.connect('destroy',done)
    def navigate(*_):
        value=address.get_text().strip()
        if '://' not in value:value='http://'+value
        try:web_address(value)
        except ValueError:status.set_text('Enter an HTTP or HTTPS sign-in address.');return
        view.load_uri(value)
    for label,callback in [('Back',lambda *_:view.go_back()),('Reload',lambda *_:view.reload()),('Open',navigate),('Done',lambda *_:window.destroy())]:
        button=Gtk.Button(label=label);button.set_size_request(85,52);button.connect('clicked',callback);bar.pack_start(button,False,False,0)
    bar.pack_start(address,True,True,0);address.connect('activate',navigate)
    box.pack_start(bar,False,False,0);box.pack_start(status,False,False,0);box.pack_start(view,True,True,0)
    keyboard=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
    mode={'shift':False,'symbols':False};keys=[]
    def insert_text(text):
        if window.get_focus() is address:
            start,end=address.get_selection_bounds() or (address.get_position(),address.get_position())
            address.delete_text(start,end);address.set_position(address.insert_text(text,start))
        else:view.execute_editing_command_with_argument('InsertText',text)
    def backspace(*_):
        if window.get_focus() is address:
            start,end=address.get_selection_bounds() or (max(0,address.get_position()-1),address.get_position())
            address.delete_text(start,end);address.set_position(start)
        else:view.execute_editing_command('DeleteBackward')
    def key(row,label,callback):
        button=Gtk.Button(label=label);button.set_can_focus(False);button.set_size_request(-1,46)
        button.connect('clicked',callback);row.pack_start(button,True,True,0);return button
    def refresh():
        import string
        symbols=string.punctuation+'0123456789'
        for index,(button,letter) in enumerate(keys):button.set_label(symbols[index] if mode['symbols'] else letter.upper() if mode['shift'] else letter)
    def shift(*_):mode['shift']=not mode['shift'];refresh()
    def symbols(*_):mode['symbols']=not mode['symbols'];refresh()
    def toggle_keyboard(*_):keyboard.set_visible(not keyboard.get_visible())
    for characters in ['1234567890','qwertyuiop','asdfghjkl','zxcvbnm@._-']:
        row=Gtk.Box(spacing=3)
        for letter in characters:keys.append((key(row,letter,lambda button:insert_text(button.get_label())),letter))
        keyboard.pack_start(row,False,False,0)
    row=Gtk.Box(spacing=3)
    for label,callback in [('Shift',shift),('Symbols',symbols),('Space',lambda *_:insert_text(' ')),('Backspace',backspace),('Hide keys',toggle_keyboard)]:key(row,label,callback)
    keyboard.pack_start(row,False,False,0);keyboard.show_all();keyboard.hide();keyboard.set_no_show_all(True)
    box.pack_start(keyboard,False,False,0);key(bar,'Keyboard',toggle_keyboard)
    def decide(_,decision,kind):
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION,WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            value=decision.get_navigation_action().get_request().get_uri()
            try:web_address(value)
            except ValueError:decision.ignore();return True
            if kind==WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
                decision.ignore();view.load_uri(value);return True
        if kind==WebKit2.PolicyDecisionType.RESPONSE and not decision.is_mime_type_supported():decision.ignore();return True
        return False
    view.connect('decide-policy',decide)
    view.connect('permission-request',lambda _,request:(request.deny(),True)[1])
    view.connect('context-menu',lambda *_:True)
    view.connect('create',lambda *_:None)
    context.connect('download-started',lambda _,download:download.cancel())
    view.connect('notify::uri',lambda *_:address.set_text(view.get_uri() or ''))
    view.connect('load-failed',lambda *_:(status.set_text('Could not open this page. Return to Wi-Fi or try the address again.'),False)[1])
    view.connect('load-failed-with-tls-errors',lambda *_:(status.set_text('The website certificate could not be verified. Return to Wi-Fi.'),False)[1])
    def terminated(*_):result['failed']=True;window.destroy()
    view.connect('web-process-terminated',terminated)
    window.add(box);window.show_all();view.load_uri(uri)
    return SimpleNamespace(window=window,view=view,context=context,manager=manager,result=result,
        insert_text=insert_text,backspace=backspace,GLib=GLib,Gtk=Gtk)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--url',required=True);arguments=parser.parse_args()
    admit_process()
    ui=create_window(arguments.url,lambda:ui.Gtk.main_quit())
    ui.GLib.timeout_add_seconds(270,lambda:(ui.window.destroy(),False)[1])
    ui.Gtk.main()
    return 2 if ui.result['failed'] else 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        # Do not log page URLs, text, cookies, passwords or peer identities.
        print('STOP: isolated sign-in browser could not start',flush=True)
        raise SystemExit(2) from None

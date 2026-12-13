#!/usr/bin/env python3
"""Trusted native Wi-Fi controller. No web content or password logging."""
import argparse,os,sys,threading,time,string
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from network_transaction import NetworkAttempt,validate_password
from recovery_network import GioNetworkManager
import reset_client
from idle_timer import IdleTimer
parser=argparse.ArgumentParser()
parser.add_argument('--self-test',action='store_true')
parser.add_argument('--enable-connections',action='store_true')
parser.add_argument('--recovery-ready-self-test',action='store_true')
parser.add_argument('--portal-session-directory')
parser.add_argument('--start-upload',action='store_true')
args=parser.parse_args()
if args.start_upload and not (args.enable_connections and args.portal_session_directory):raise SystemExit('Trusted upload entry required')
manager=None
portal=None
ManagerClass=GioNetworkManager
if args.portal_session_directory:
    if os.geteuid()!=0 or not args.enable_connections:raise SystemExit('Trusted portal session required')
    sys.path.insert(0,'/usr/local/libexec/steve-network-portal')
    from stable_manager import StableManager
    from native_controller import NativeController,HANDOFF_EXIT
    ManagerClass=StableManager
if args.self_test:
    manager=GioNetworkManager()
    manager.networks();print('PASS: Wi-Fi inventory and connected indicator; no network change');raise SystemExit(0)
if args.enable_connections and os.geteuid()!=0:raise SystemExit('Trusted root controller required')
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib,Pango
if args.recovery_ready_self_test:
    if not Gtk.init_check()[0]:raise SystemExit('Native recovery display unavailable')
    print('PASS: native recovery screen imports/display ready; no network inventory or change')
    raise SystemExit(0)
attempt=None
idle=IdleTimer()
window=Gtk.Window(title='Steve Wi-Fi');window.set_default_size(1024,600);window.fullscreen()
css=Gtk.CssProvider()
css.load_from_data(b"window {background:#0b1020;color:#f8fafc;} label {color:#f8fafc;font:20px sans-serif;} .title {font-weight:800;font-size:30px;} .mark {border:2px solid #fb923c;border-radius:16px;padding:12px;font-weight:900;} .card {background:#0f172a;border:1px solid #334155;border-radius:22px;padding:14px;} button {background-image:none;background:#334155;color:#f8fafc;border:0;border-radius:14px;padding:10px;font:20px sans-serif;font-weight:700;min-height:36px;} button:active {background:#475569;} button:disabled {color:#94a3b8;} .primary {background:#f97316;color:#111827;} entry {background:#111827;color:#f8fafc;border:1px solid #475569;border-radius:12px;font:22px sans-serif;padding:8px;} scrolledwindow {background:transparent;} .key {font-size:18px;min-height:26px;padding:4px;}")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
def styled(widget,name):widget.get_style_context().add_class(name);return widget
def button(label,callback,primary=False):
    result=Gtk.Button(label=label);result.set_can_focus(False);result.connect('clicked',lambda *event:(idle.touch(),callback(*event))[1])
    if primary:styled(result,'primary')
    return result
box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10);box.set_border_width(16)
hero=Gtk.Box(spacing=14);hero.pack_start(styled(Gtk.Label(label='5150'),'mark'),False,False,0)
hero.pack_start(styled(Gtk.Label(label='Steve Wi-Fi'),'title'),False,False,0);box.pack_start(hero,False,False,0)
message=Gtk.Label(label='Select a network, enter its key if needed, then tap Connect.');message.set_line_wrap(True)
box.pack_start(message,False,False,0)
scroll=Gtk.ScrolledWindow();listing=styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8),'card')
# Avoid GtkScrolledWindow's native touch/kinetic path on the appliance GTK stack.
# Keep wheel/scrollbar support and provide explicit page controls for touch.
scroll.set_kinetic_scrolling(False);scroll.set_overlay_scrolling(False)
scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
scroll.connect('scroll-event',lambda *_:(idle.touch(),False)[1]);scroll.add(listing);box.pack_start(scroll,True,True,0)
def page_networks(direction):
    idle.touch();a=scroll.get_vadjustment()
    a.set_value(max(a.get_lower(),min(a.get_upper()-a.get_page_size(),a.get_value()+direction*max(60,a.get_page_size()*0.8))))
list_controls=Gtk.Box(spacing=10)
list_controls.pack_start(button('Networks Up',lambda *_:page_networks(-1)),True,True,0)
list_controls.pack_start(button('Networks Down',lambda *_:page_networks(1)),True,True,0)
box.pack_start(list_controls,False,False,0)
rendered={'keys':None,'rows':[]}

form=Gtk.Box(spacing=10)
password=Gtk.Entry();password.set_visibility(False);password.set_placeholder_text('Wi-Fi key');password.set_max_length(64)
password.connect('changed',lambda *_:idle.touch())
form.pack_start(password,True,True,0)
show_key=Gtk.CheckButton(label='Show key')
show_key.connect('toggled',lambda check:(idle.touch(),password.set_visibility(check.get_active())))
form.pack_start(show_key,False,False,0)
selected={'record':None};busy={'value':False};closing={'value':False}
# Only the installed root-owned local upload controller is available here.
upload={'blocked':False,'polling':False,'available':False,'state':'idle'}
try:
    upload_code=Path('/usr/local/libexec/steve-upload-wifi')
    if upload_code.is_dir():
        sys.path.insert(0,str(upload_code))
        from client import request as upload_request
        from ui import UploadDialog,BLOCKING
        upload['available']=True;upload['blocked']=True
except ImportError:pass

def upload_state(state):
    upload['state']=state
    upload['blocked']=state in BLOCKING if upload['available'] else False
    refresh_cancel_button()

def open_upload(*_,autostart=False):
    if busy['value'] or not args.enable_connections or not upload['available']:
        message.set_text('Upload Wi-Fi is unavailable or another operation is running.');return
    if attempt is not None and attempt.checkpoint is not None:
        message.set_text('Keep or cancel the current Wi-Fi connection first.');return
    UploadDialog(window,upload_state,done,autostart=autostart)


keyboard=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
keys=[];upper={'value':False};symbols={'value':False}
def insert(_,key):
    start,end=password.get_selection_bounds() or (password.get_position(),password.get_position())
    password.delete_text(start,end);password.set_position(password.insert_text(key.get_label(),start))
def redraw_keys():
    punctuation=string.punctuation+'0123456789'
    for index,(key,letter) in enumerate(keys):key.set_label(punctuation[index] if symbols['value'] else (letter.upper() if upper['value'] else letter))
def shift(*_):upper['value']=not upper['value'];redraw_keys()
def symbol(*_):symbols['value']=not symbols['value'];redraw_keys()
def backspace(*_):
    start,end=password.get_selection_bounds() or (max(0,password.get_position()-1),password.get_position())
    password.delete_text(start,end);password.set_position(start)
def toggle_keys(*_):keyboard.set_visible(not keyboard.get_visible());password.grab_focus()
for letters in ['1234567890','qwertyuiop','asdfghjkl','zxcvbnm@._-']:
    row=Gtk.Box(spacing=3)
    for letter in letters:
        key=button(letter,lambda key:insert(None,key));styled(key,'key');keys.append((key,letter));row.pack_start(key,True,True,0)
    keyboard.pack_start(row,False,False,0)
row=Gtk.Box(spacing=3)
for label,callback in [('Shift',shift),('Symbols',symbol),('Space',lambda *_:insert(None,Gtk.Button(label=' '))),('Backspace',backspace),('Hide',toggle_keys)]:
    row.pack_start(styled(button(label,callback),'key'),True,True,0)
keyboard.pack_start(row,False,False,0)
form.pack_start(button('Keyboard',toggle_keys),False,False,0)
box.pack_start(form,False,False,0);box.pack_start(keyboard,False,False,0)
controls=Gtk.Box(spacing=10);box.pack_start(controls,False,False,0)
def work(task,finished):
    if busy['value']:return
    busy['value']=True;controls.set_sensitive(False)
    def run():
        try:result=task();error=False
        except Exception:result=None;error=True
        def complete():
            busy['value']=False;controls.set_sensitive(True);refresh_cancel_button();finished(result,error);return False
        GLib.idle_add(complete)
    threading.Thread(target=run,daemon=True).start()
def render(records):
    # Signal strength changes must not destroy buttons during a touch interaction.
    identity=tuple((r['path'],r['label'],r['security']) for r in records)
    if identity!=rendered['keys']:
        for child in listing.get_children():listing.remove(child)
        rendered['rows']=[];rendered['keys']=identity
        if not records:listing.pack_start(Gtk.Label(label='No networks found. Try Refresh.'),False,False,0)
        for record in records:
            current={'record':record}
            row=button('',lambda _,current=current:select(current['record']))
            row.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            row.get_child().set_max_width_chars(50)
            listing.pack_start(row,False,False,0);rendered['rows'].append((row,current))
    for record,(row,current) in zip(records,rendered['rows']):
        current['record']=record
        suffix=' | Connected' if record['connected'] else (' | Saved' if record.get('saved_profile') else '')
        row.set_label(record['label']+' | '+record['security']+' | '+str(record['strength'])+'%'+suffix)
    listing.show_all()

def select(record):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if busy['value'] or (attempt is not None and attempt.checkpoint):return
    selected['record']=record;password.set_text('');keyboard.hide()
    form.set_visible(record['secured'] and not record['connected'] and not record.get('saved_profile') and record['key_mgmt']!='unsupported')
    hint='Already connected.' if record['connected'] else ('Enterprise/legacy security needs separate setup.' if record['key_mgmt']=='unsupported' else ('Enter the Wi-Fi key, then tap Connect.' if record['secured'] and not record.get('saved_profile') else 'Tap Connect to join.'))
    message.set_text('Selected: '+record['label']+' - '+hint)
def initialize_manager():
    global manager,attempt,portal
    if manager is not None:return
    manager=ManagerClass()
    if args.portal_session_directory:
        portal=NativeController(manager,args.portal_session_directory);attempt=portal.attempt
    else:attempt=NetworkAttempt(manager)

def refresh(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if attempt is not None and attempt.checkpoint:return
    message.set_text('Scanning for nearby Wi-Fi...')
    def task():
        initialize_manager()
        scanned=True
        try:manager.request_scan()
        except Exception:scanned=False
        return manager.networks(),scanned
    def finished(result,error):
        if error:message.set_text('Could not read networks. Current connection unchanged.');return
        render(result[0]);message.set_text('Choose a network.' if result[1] else 'Scan unavailable or busy; showing the cached list. Try Refresh again.')
    work(task,finished)
def connect(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    record=selected['record']
    if not record:return
    if record['connected']:message.set_text('Already connected to this network.');return
    if not args.enable_connections:message.set_text('Preview mode: network switching is disabled.');return
    if manager is None or attempt is None:message.set_text('Network service unavailable. Use Reset Network Settings.');return
    if record['key_mgmt']=='unsupported':message.set_text('This security type needs separate setup.');return
    key=password.get_text()
    if record['secured'] and not record.get('saved_profile'):
        try:validate_password(record['key_mgmt'],key)
        except ValueError:message.set_text('Enter an 8-63 byte Wi-Fi key or a 64-digit hexadecimal WPA key.');return
    password.set_text('');keyboard.hide();form.hide();message.set_text('Connecting... Previous network will return unless you keep this connection.')
    def task():
        global attempt
        if portal is not None:
            portal.connect(record,key);attempt=portal.attempt;return
        if record.get('saved_profile'):attempt.begin_saved(record['path'])
        elif record['secured']:attempt.begin_secured(record['path'],key)
        else:attempt.begin(record['path'])
    def finished(result,error):
        if portal is not None:
            message.set_text('Connection failed. Use Cancel connection to return.' if error else 'Connection requested. Allow a few seconds, then tap Check.')
        else:message.set_text('Connection failed. Use Cancel to check recovery.' if error else 'Connection requested. Allow a few seconds, then Keep connection to verify Internet. Web sign-in is not enabled yet.')
    work(task,finished)
def keep(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if attempt is None or attempt.checkpoint is None:return
    def finished(result,error):
        message.set_text('Internet not verified yet. Try again, or Cancel to return.' if error else 'Connected! This temporary network stays active until disconnect or reboot.');
        if not error:
            try:render(manager.networks())
            except Exception:pass
    work(portal.keep if portal is not None else attempt.keep,finished)
def cancel(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if attempt is None or attempt.checkpoint is None:
        message.set_text('No connection change to cancel. Tap Done to return to the slideshow.');return
    def finished(result,error):
        message.set_text('Recovery needs attention; automatic rollback remains scheduled.' if error else 'Returned to the previous network.')
        if not error:
            try:render(manager.networks())
            except Exception:pass
    work(portal.cancel if portal is not None else (attempt.cancel if attempt is not None else (lambda:None)),finished)
def done(*_):
    if busy['value']:
        closing['value']=True;message.set_text('Finishing the network operation before closing...');return
    def finished(result,error):
        if error:print('Recovery could not be confirmed; timed rollback remains scheduled',flush=True)
        window.destroy()
    work(portal.cancel if portal is not None else (attempt.cancel if attempt is not None else (lambda:None)),finished)
def check_connection(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if portal is None:return
    def finished(result,error):
        descriptions={'choose':'Choose a network.','connecting':'Still connecting. Wait a moment, then Check again.',
            'needs-sign-in':'This Wi-Fi needs sign-in. Tap Sign in.',
            'ready-to-keep':'Selected Wi-Fi has Internet. Tap Keep to confirm.',
            'limited':'Internet is limited. Check again or Cancel connection.',
            'unknown':'Internet is not verified. Check again or Cancel connection.'}
        message.set_text('Could not verify this Wi-Fi. Use Cancel connection to return.' if error else descriptions.get(result,'Connection confirmation ended. Use Cancel connection or Reset Network Settings.'))
    work(portal.check,finished)

def sign_in(*_):
    if upload['blocked']:
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if portal is None:return
    def finished(result,error):
        if error:message.set_text('Sign-in is not ready. Tap Check first, or Cancel connection.');return
        if closing['value']:done();return
        window.destroy()
    work(portal.request_sign_in,finished)

actions=[('Refresh',refresh,False),('Connect',connect,True),('Keep connection',keep,False),('Cancel connection',cancel,False),('Done',done,False)]
if args.portal_session_directory:
    actions=[('Refresh',refresh,False),('Connect',connect,True),('Check',check_connection,False),
        ('Sign in',sign_in,False),('Keep',keep,False),('Cancel connection',cancel,False),('Done',done,False)]
cancel_button=None
for label,callback,primary in actions:
    action_button=button(label,callback,primary)
    if callback is cancel:cancel_button=action_button
    if callback is done:action_button.set_tooltip_text('Close Wi-Fi Connect and return to the slideshow')
    controls.pack_start(action_button,True,True,0)

def refresh_cancel_button():
    cancel_button.set_sensitive(attempt is not None and attempt.checkpoint is not None
        and not busy['value'] and not closing['value'] and not upload['blocked'])
refresh_cancel_button()
def reset_network(*_):
    if upload['state'] in ('starting','active','stopping'):
        message.set_text('Stop upload Wi-Fi before changing network connections.');return
    if busy['value'] or not args.enable_connections or not reset_client.ready():
        message.set_text('Saved network recovery is unavailable or another operation is running.');return
    dialog=Gtk.Dialog(title='Reset Network Settings?',transient_for=window,flags=Gtk.DialogFlags.MODAL|Gtk.DialogFlags.DESTROY_WITH_PARENT)
    dialog.set_default_size(760,300)
    dialog.add_button('Cancel',Gtk.ResponseType.CANCEL)
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    confirm=dialog.add_button('Restore saved setup',Gtk.ResponseType.OK)
    confirm.get_style_context().add_class('primary')
    label=Gtk.Label(label="Restore Steve's saved working Wi-Fi and wired-network settings? Connections will briefly disconnect and temporary guest Wi-Fi will close. Photos, paired devices, and other settings will be kept.")
    label.set_line_wrap(True);label.set_max_width_chars(60);label.set_margin_start(24);label.set_margin_end(24);label.set_margin_top(24);label.set_margin_bottom(24)
    dialog.get_content_area().add(label);dialog.show_all()
    response=dialog.run();dialog.destroy();idle.touch()
    if response!=Gtk.ResponseType.OK:return
    message.set_text('Restoring saved network settings. Returning to the slideshow...')
    def task():
        if attempt is not None:
            try:portal.cancel() if portal is not None else attempt.cancel()
            except Exception:pass
        reset_client.request()
    def finished(result,error):
        if error:message.set_text('Reset could not start. No recovery request was accepted.');return
        window.destroy()
    work(task,finished)
recovery_row=Gtk.Box(spacing=12)
if upload['available']:recovery_row.pack_start(button('Phone upload Wi-Fi',open_upload,True),False,False,0)
reset_button=button('Reset Network Settings',reset_network)
reset_button.set_sensitive(args.enable_connections and reset_client.ready())
recovery_row.pack_start(reset_button,False,False,0)
recovery_hint=Gtk.Label(label='Restore the saved working setup.');recovery_hint.set_line_wrap(True)
recovery_row.pack_start(recovery_hint,True,True,0);box.pack_start(recovery_row,False,False,0)
window.add(box);window.connect('destroy',Gtk.main_quit);window.connect('delete-event',lambda *_:(done(),True)[1])
window.show_all();keyboard.hide();form.hide()
render([]);message.set_text('Checking network service. Saved network recovery is available below.')

def tick():
    if closing['value'] and not busy['value']:done();return False
    if idle.expired():done();return not closing['value']
    return True
inventory_busy={'value':False}
def update_status():
    refresh_cancel_button()
    if busy['value'] or inventory_busy['value']:return True
    reset_button.set_sensitive(args.enable_connections and reset_client.ready())
    def inventory():
        initialize_manager()
        return manager.networks()
    # A slow or missing manager must not disable the independent reset button.
    inventory_busy['value']=True
    def read_inventory():
        try:records=inventory();error=False
        except Exception:records=None;error=True
        def complete():
            inventory_busy['value']=False
            if not busy['value'] and not closing['value'] and not error:render(records)
            elif error and not busy['value']:message.set_text('Network service unavailable. You can use Reset Network Settings.')
            return False
        GLib.idle_add(complete)
    threading.Thread(target=read_inventory,daemon=True).start()
    return True
def poll_upload():
    if not upload['available'] or upload['polling']:return True
    upload['polling']=True
    def read():
        try:state=upload_request('status')['state']
        except Exception:state='unknown'
        def complete():
            upload['polling']=False;upload_state(state);return False
        GLib.idle_add(complete)
    threading.Thread(target=read,daemon=True).start()
    return True
if upload['available']:
    GLib.idle_add(lambda:(poll_upload(),False)[1])
    GLib.timeout_add_seconds(2,poll_upload)
if args.start_upload:
    GLib.idle_add(lambda:(open_upload(autostart=True),False)[1])
GLib.timeout_add_seconds(4,update_status)
GLib.idle_add(lambda:(update_status(),False)[1])
GLib.timeout_add_seconds(1,tick);Gtk.main()
if portal is not None and portal.requested:raise SystemExit(HANDOFF_EXIT)

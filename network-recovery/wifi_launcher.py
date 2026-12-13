#!/usr/bin/env python3
"""Root-owned native Wi-Fi chooser with slideshow recovery."""
import json,os,signal,subprocess,tempfile,time,secrets,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from display_ready import can_open

def browser_service(unit, auth=None):
    properties = ['User=root','Group=root','UMask=0077',
        'NoNewPrivileges=yes','CapabilityBoundingSet=','AmbientCapabilities=',
        'ProtectSystem=strict','ProtectHome=yes','PrivateTmp=yes','PrivateDevices=yes',
        'ProtectKernelTunables=yes','ProtectKernelModules=yes','ProtectControlGroups=yes',
        'RestrictSUIDSGID=yes','RestrictAddressFamilies=AF_UNIX',
        'InaccessiblePaths=/srv /mnt /home /root','MemoryMax=512M','TasksMax=96',
        'CacheDirectory=steve-wifi-controller','CacheDirectoryMode=0700',
        'RuntimeMaxSec=1740','TimeoutStopSec=5']
    args=['/usr/bin/systemd-run','--quiet','--wait','--pipe','--collect','--unit='+unit]
    if auth is not None:
        properties.append('BindReadOnlyPaths=/tmp/.X11-unix')
    for prop in properties: args.extend(['--property',prop])
    for value in ['XDG_CACHE_HOME=/var/cache/steve-wifi-controller','HOME=/var/lib/steve-portal-probe','LIBGL_ALWAYS_SOFTWARE=1',
                  'WEBKIT_DISABLE_DMABUF_RENDERER=1','GDK_BACKEND=x11']:
        args.append('--setenv='+value)
    if auth is not None:
        args.extend(['--setenv=DISPLAY=:91','--setenv=XAUTHORITY='+str(auth)])
    else:
        args.extend(['/usr/bin/xvfb-run','-a','-s','-screen 0 1024x600x24 -nolisten tcp'])
    args.extend(['/usr/bin/python3','-I','-B','-u','/usr/local/libexec/steve-wifi-pilot/chooser-recovery.py'])
    args.extend((['--enable-connections'] if '--connect' in __import__('sys').argv else []) if auth is not None else ['--recovery-ready-self-test'])
    return args

def interrupted(signum,frame):raise SystemExit("Test interrupted; restoring slideshow")
for signum in [signal.SIGINT,signal.SIGTERM,signal.SIGHUP]:signal.signal(signum,interrupted)
if os.geteuid()!=0:raise SystemExit("sudo required")
if '--connect' in __import__('sys').argv and '/steve-wifi-session.service' not in Path('/proc/self/cgroup').read_text():
    raise SystemExit('Connection mode must run in steve-wifi-session.service so it survives SSH loss')
if subprocess.check_output(["systemctl","is-active","frameos.service"],text=True).strip()!="active":raise SystemExit("FrameOS must be active")
status=json.loads(Path('/run/steve-display-control/status.json').read_text())
if not can_open(status):raise SystemExit("Wake Screen in SSMP first, then retry. Nothing changed.")
if Path('/tmp/.X91-lock').exists() or Path('/tmp/.X11-unix/X91').exists():raise SystemExit("Test display already in use")
preflight_unit='steve-touch-preflight-'+str(os.getpid())
try:
    subprocess.run(browser_service(preflight_unit),check=True,timeout=45)
finally:
    subprocess.run(['systemctl','stop',preflight_unit],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
if '--preflight-only' in __import__('sys').argv:
    print('PASS: native Wi-Fi chooser preflight; slideshow unchanged')
    raise SystemExit(0)
folder=Path(tempfile.mkdtemp(prefix='steve-touch-test-',dir='/run'))
os.chown(folder,0,0);os.chmod(folder,0o700)
auth=folder/'Xauthority';log=folder/'Xorg.log'
xserver=None;client=None;stopped=False
touch_unit='steve-wifi-ui'
display_guard=Path('/run/steve-wifi-display')
authority=Path('/run/steve-network-recovery-display.json')
if display_guard.exists() and '--connect' not in __import__('sys').argv:
    raise SystemExit('Another Wi-Fi session owns the display')
try:
    auth.touch(mode=0o600)
    subprocess.run(['xauth','-f',str(auth),'add',':91','MIT-MAGIC-COOKIE-1',secrets.token_hex(16)],check=True,stdout=subprocess.DEVNULL)
    os.chown(auth,0,0);os.chmod(auth,0o600)
    display_guard.mkdir(mode=0o700,exist_ok=True)
    context=status.get('touchWakeContext');boot=status.get('bootId')
    if not isinstance(context,str) or len(context)!=64 or not isinstance(boot,str):raise RuntimeError('Trusted display context unavailable')
    hold_fd,hold_temp=tempfile.mkstemp(prefix='.steve-recovery-display-',dir='/run')
    try:
        with os.fdopen(hold_fd,'w') as hold:
            json.dump({'context':context,'bootId':boot},hold);hold.flush();os.fchmod(hold.fileno(),0o600);os.fsync(hold.fileno())
        os.replace(hold_temp,authority)
    finally:Path(hold_temp).unlink(missing_ok=True)
    stopped=True
    subprocess.run(['systemctl','stop','frameos.service'],check=True)
    xserver=subprocess.Popen(['/usr/lib/xorg/Xorg',':91','vt7','-nolisten','tcp','-auth',str(auth),'-config','/etc/X11/xorg.conf','-logfile',str(log)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    deadline=time.monotonic()+12
    while not Path('/tmp/.X11-unix/X91').exists():
        if xserver.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Display server did not start')
        time.sleep(.2)
    client=subprocess.Popen(browser_service(touch_unit,auth),start_new_session=True)
    deadline=time.monotonic()+1750
    while client.poll() is None:
        current_display=json.loads(Path('/run/steve-display-control/status.json').read_text())
        if current_display.get('applied') is True and current_display.get('screenAwake') is False:
            break
        if subprocess.run(['systemctl','is-active','--quiet','frameos.service']).returncode==0:
            raise RuntimeError('FrameOS started unexpectedly; closing the Wi-Fi screen')
        if time.monotonic()>deadline:raise RuntimeError('Wi-Fi session hard limit reached')
        time.sleep(.5)
    if client.poll() is not None and client.returncode!=0:raise RuntimeError('Wi-Fi chooser exited unsuccessfully')
    print('PASS: Wi-Fi chooser closed; returning to slideshow')
finally:
    authority.unlink(missing_ok=True)
    subprocess.run(['systemctl','stop',touch_unit],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for process in [client,xserver]:
        if process is not None and process.poll() is None:
            os.killpg(process.pid,signal.SIGTERM)
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
    if stopped:
        try:display_guard.rmdir()
        except FileNotFoundError:pass
        subprocess.run(['systemctl','start','frameos.service'],check=True)
        time.sleep(2)
        subprocess.run(['systemctl','is-active','frameos.service'],check=True)
        subprocess.run(['systemctl','restart','steve-display-schedule.service'],check=True)
    if log.exists() and '(EE)' in log.read_text(errors='replace'):
        print('Display server reported an error; private diagnostic review required')
    shutil.rmtree(folder)

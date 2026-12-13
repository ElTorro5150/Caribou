"""Pure, explicit display-server jail plan plus read-only hardware admission."""
import os,stat
from pathlib import Path

FRAMEBUFFER_SYSFS_LINK='../../devices/platform/soc/6000000.disp/graphics/fb0'

BOOTSTRAP_CAPS=('CAP_DAC_OVERRIDE','CAP_SYS_TTY_CONFIG','CAP_SETUID','CAP_SETGID','CAP_SETPCAP')
CONFIG=b'''Section "ServerFlags"
    Option "AutoAddDevices" "false"
    Option "AutoEnableDevices" "false"
    Option "AutoAddGPU" "false"
    Option "AllowMouseOpenFail" "true"
    Option "DontVTSwitch" "true"
    Option "DontZap" "true"
EndSection
Section "Device"
    Identifier "Portal framebuffer"
    Driver "fbdev"
    Option "fbdev" "/dev/fb0"
    Option "SwapbuffersWait" "true"
EndSection
Section "Monitor"
    Identifier "Portal panel"
    Option "DPMS" "false"
EndSection
Section "Screen"
    Identifier "Portal screen"
    Device "Portal framebuffer"
    Monitor "Portal panel"
EndSection
Section "InputDevice"
    Identifier "Portal touch"
    Driver "evdev"
    Option "Device" "/dev/input/portal-touch"
    Option "IgnoreRelativeAxes" "true"
    Option "IgnoreAbsoluteAxes" "false"
EndSection
Section "ServerLayout"
    Identifier "Portal layout"
    Screen "Portal screen"
    InputDevice "Portal touch" "CorePointer"
EndSection
'''

def hardware_nodes():
    if os.readlink('/sys/class/graphics/fb0')!=FRAMEBUFFER_SYSFS_LINK or Path('/sys/class/graphics/fb0/dev').read_text().strip()!='29:0':
        raise ValueError('known-platform-framebuffer-metadata-required')
    matches=[]
    for entry in Path('/sys/class/input').glob('event*'):
        name=entry/'device/name'
        if name.is_file() and name.read_text().strip()=='gt9xxnew_ts':matches.append('/dev/input/'+entry.name)
    if len(matches)!=1:raise ValueError('one-known-touchscreen-required')
    nodes={'/dev/fb0':('/dev/fb0',29,0),'/dev/tty0':('/dev/tty0',4,0),'/dev/tty8':('/dev/tty8',4,8),
           '/dev/input/portal-touch':(matches[0],13,64+int(Path(matches[0]).name[5:]))}
    for destination,(source,major,minor) in nodes.items():
        info=Path(source).lstat()
        if not stat.S_ISCHR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o002 or (os.major(info.st_rdev),os.minor(info.st_rdev))!=(major,minor):
            raise ValueError('fixed-root-owned-display-device-required')
    return {target:value[0] for target,value in nodes.items()}

def base_plan(runtime):
    runtime=Path(runtime)
    args=['/usr/bin/bwrap','--unshare-pid','--unshare-net','--unshare-ipc','--unshare-uts',
          '--new-session','--die-with-parent','--cap-drop','ALL','--clearenv']
    for capability in BOOTSTRAP_CAPS:args+=['--cap-add',capability]
    for name in ('bin','sbin','lib','share'):args+=['--ro-bind','/usr/'+name,'/usr/'+name]
    for name in ('bin','sbin','lib'):args+=['--symlink','usr/'+name,'/'+name]
    if Path('/usr/lib64').is_dir():args+=['--ro-bind','/usr/lib64','/usr/lib64','--symlink','usr/lib64','/lib64']
    args+=['--proc','/proc','--dev','/dev','--perms','1777','--tmpfs','/tmp','--tmpfs','/run','--dir','/etc','--dir','/etc/X11']
    for name in ('block','bus','class','dev','devices'):args+=['--dir','/sys/'+name]
    for name in ('passwd','group','nsswitch.conf'):args+=['--ro-bind',str(runtime/name),'/etc/'+name]
    args+=['--ro-bind',str(runtime/'xorg-portal.conf'),'/etc/X11/xorg-portal.conf',
           '--ro-bind',str(runtime/'xauth'),'/run/xauth','--bind',str(runtime/'x-sockets'),'/tmp/.X11-unix',
           '--ro-bind',str(runtime/'server-code'),'/app','--ro-bind','/etc/fonts','/etc/fonts']
    return args

def physical_plan(runtime):
    nodes=hardware_nodes()
    args=base_plan(runtime)
    # fbdevhw reads this symlink to reject PCI framebuffers before probing.
    # Reproduce only the checked link, with no host sysfs mount or target tree.
    args+=['--dir','/sys/class/graphics','--symlink',FRAMEBUFFER_SYSFS_LINK,'/sys/class/graphics/fb0']
    for destination,source in nodes.items():args+=['--dev-bind',source,destination]
    args+=['--','/usr/bin/python3','-I','-B','/app/display_exec.py']
    return args

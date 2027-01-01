#!/usr/bin/env python3
"""Add boot-local touch leases around the retained, root-owned schedule helper."""
import argparse,datetime as dt,importlib.util,json,os,stat,sys,time
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,'/usr/local/libexec/steve-display-management')
import touch_wake
PROTECTED=Path('/run/steve-wifi-display')
AUTHORITY=Path('/run/steve-network-recovery-display.json')

def local_hold(identifier,boot,owner=0):
    try:
        directory=PROTECTED.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=owner or stat.S_IMODE(directory.st_mode)!=0o700:return False
        fd=os.open(AUTHORITY,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=owner or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>1024:return False
            value=json.loads(f.read(1025))
        return value=={'context':identifier,'bootId':boot}
    except (OSError,ValueError):return False

def install_hooks(module, *, require_touch=False, local_menu=False):
    if require_touch:
        from display_output import active_output, read_power
    original_effective=module.effective_request
    original_apply=module.apply_display
    original_atomic=module.atomic_json
    original_load=module.load_schedule
    state={'temporaryWake':False,'touchWakeContext':None,'touchWakeArmed':False,'localRecoveryActive':False}
    def load(*args,**kwargs):
        state['schedule']=original_load(*args,**kwargs)
        return state['schedule']
    def effective(request,schedule,*,now,boot):
        mode,expiry,identifier=original_effective(request,schedule,now=now,boot=boot)
        state['temporaryWake']=False;state['touchWakeArmed']=False
        state['touchWakeContext']=touch_wake.context(schedule,request)
        desired=module.should_be_awake(state['schedule'],dt.datetime.fromtimestamp(now,ZoneInfo(schedule['timezone']))) if mode=='auto' else mode=='awake'
        lease=touch_wake.read_lease(boot=boot,identifier=state['touchWakeContext'])
        if require_touch and desired is None and lease is not None:
            # A tap can wake a panel left off when scheduling was disabled.
            return 'awake', None, identifier
        if local_menu and mode == 'asleep' and lease is not None:
            scheduled = module.should_be_awake(state['schedule'], dt.datetime.fromtimestamp(now, ZoneInfo(schedule['timezone'])))
            if scheduled is not False:
                # Resume the normal schedule after a manual sleep and a real tap.
                if module.load_json(module.CONTROL_FILE) == request:
                    module.CONTROL_FILE.unlink(missing_ok=True)
                return 'awake', None, identifier
        state['localRecoveryActive']=desired is False and local_hold(state['touchWakeContext'],boot)
        if state['localRecoveryActive']:return 'awake',None,identifier
        state['temporaryWake']=desired is False and lease is not None
        if state['temporaryWake']:return 'awake',int(now+max(0,lease['end']-time.monotonic())),identifier
        return mode,expiry,identifier
    def apply(on,*,dry_run=False):
        if on is False and not dry_run:
            state['touchWakeArmed']=touch_wake.prepare_sleep()
            if require_touch and not state['touchWakeArmed']:
                raise OSError('Mimo touch wake is not armed; refusing display-off')
        return original_apply(on,dry_run=dry_run)
    def atomic(path,value,**kwargs):
        if path==module.STATUS_FILE:
            value={**value,**{k:v for k,v in state.items() if k!='schedule'}}
            # Disabled schedules leave power unchanged. Publish the actual state
            # so Matter never infers power from a disconnected HDMI connector.
            if (require_touch and value.get('mode')=='auto' and value.get('applied')
                    and value.get('screenAwake') is None):
                try:
                    output,_=active_output()
                    value['screenAwake']=read_power(output)
                except OSError:
                    value.update(applied=False,error='display_unavailable')
        return original_atomic(path,value,**kwargs)
    module.load_schedule=load;module.effective_request=effective
    module.apply_display=apply;module.atomic_json=atomic

def board_control_file(module, web_file):
    local_file = Path('/run/steve-display-control/menu-sleep.json')
    if web_file is None:
        return local_file
    original = module.load_json

    def read(path):
        if Path(path) != web_file:
            return original(path)
        try:
            fd = os.open(web_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
                    return None
                value = json.loads(stream.read(16385))
                return value if isinstance(value, dict) else None
        except (OSError, ValueError):
            return None

    module.load_json = read
    current_boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    now = int(time.time())

    def issued(path):
        request = read(path) or {}
        stamp = request.get('issuedAt')
        return stamp if request.get('bootId') == current_boot and type(stamp) is int and 0 <= stamp <= now + 30 else -1

    return web_file if issued(web_file) > issued(local_file) else local_file


def main():
    parser=argparse.ArgumentParser(add_help=False)
    parser.add_argument('--orange-pi-4-pro',action='store_true')
    parser.add_argument('--ssmp-control-file', type=Path)
    options,remaining=parser.parse_known_args()
    sys.argv[1:]=remaining
    source=Path('/usr/local/libexec/steve-display-schedule.py');info=source.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o022:raise ValueError('trusted-original-scheduler-required')
    spec=importlib.util.spec_from_file_location('retained_display_schedule',source)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    if options.orange_pi_4_pro:
        module.BRIGHTNESS=Path('/usr/local/libexec/steve-hdmi-power')
        module.CONTROL_FILE=board_control_file(module, options.ssmp_control_file)
    install_hooks(module, require_touch=options.orange_pi_4_pro, local_menu=options.orange_pi_4_pro and module.CONTROL_FILE != options.ssmp_control_file)
    module.main()

if __name__=='__main__':main()

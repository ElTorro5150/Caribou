"""Native-only chooser adapter; no listener, browser process or NM mutation on import."""
import json,os,stat,time
from pathlib import Path
from handoff_state import AttemptRecord,HandoffStore,BOOT,unique
from portal_flow import PortalAttempt,PortalFlow
from selected_session import ROOT,NM

HANDOFF_EXIT=42

def parent_identity(pid):
    if type(pid) is not int or pid<=1:raise ValueError('live-native-supervisor-required')
    path=Path('/proc')/str(pid)
    fields=dict(line.split(':',1) for line in (path/'status').read_text().splitlines() if ':' in line)
    if any(int(value)!=0 for value in fields['Uid'].split()):raise ValueError('root-native-supervisor-required')
    if not any('steve-wifi-session.service' in line.split(':',2)[-1].strip().split('/') for line in (path/'cgroup').read_text().splitlines()):raise ValueError('fixed-native-supervisor-unit-required')
    return (path/'stat').read_text().rsplit(')',1)[1].split()[19]

class NativeController:
    def __init__(self,manager,directory,*,clock=time.monotonic):
        self.manager,self.clock=manager,clock
        self.store=HandoffStore(directory,clock=clock);self.requested=False;self.recovery_needed=False
        path=self.store.directory/'admission.json';fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>16384:
                raise ValueError('private-native-admission-required')
            data=stream.read(16385)
            if len(data)!=info.st_size:raise ValueError('native-admission-changed')
        value=json.loads(data,object_pairs_hook=unique)
        if not isinstance(value,dict) or set(value)!={'schema','ready','boot','parentPid','parentStart','resume'} or type(value['schema']) is not int or value['schema']!=1:
            raise ValueError('exact-native-admission-fields-required')
        if value['ready'] is not True or value['boot']!=BOOT.read_text().strip() or not isinstance(value['parentStart'],str):
            raise ValueError('native-browser-admission-not-ready')
        self.admission=value
        if not self.can_supervise():raise ValueError('native-browser-supervisor-unavailable')
        if value['resume'] is None:self.attempt=PortalAttempt(manager,clock)
        else:
            try:self.attempt=AttemptRecord.parse(value['resume'],clock=clock).resume(manager,clock=clock)
            except Exception:self.attempt=None;self.recovery_needed=True
        self.flow=PortalFlow(self.attempt,self)
        if self.recovery_needed:self.flow.state='recovery-needed'
        elif self.attempt.checkpoint is not None:self.flow.state='connecting'
    def can_supervise(self):
        try:
            return self.admission['boot']==BOOT.read_text().strip() and parent_identity(self.admission['parentPid'])==self.admission['parentStart']
        except (OSError,ValueError,KeyError,IndexError):return False
    def can_launch(self):
        if not self.can_supervise():return False
        try:
            return (self.manager.property(ROOT,NM,'ConnectivityCheckAvailable') is True
                and self.manager.property(ROOT,NM,'ConnectivityCheckEnabled') is True
                and self.manager.property(ROOT,NM,'ConnectivityCheckUri')=='http://network-test.debian.org/nm')
        except Exception:return False
    def open(self):
        record=AttemptRecord.capture(self.attempt,clock=self.clock)
        self.store.write(record);self.requested=True
    def close(self):self.requested=False
    def connect(self,record,password=None):
        if self.recovery_needed:raise ValueError('previous-connection-needs-recovery')
        if self.flow.state=='complete' and self.attempt.checkpoint is None:
            self.attempt=PortalAttempt(self.manager,self.clock);self.flow=PortalFlow(self.attempt,self)
        return self.flow.connect(record['path'],saved=bool(record.get('saved_profile')),
            password=password if record['secured'] and not record.get('saved_profile') else None)
    def check(self):
        if self.recovery_needed:raise ValueError('previous-connection-needs-recovery')
        if self.attempt.checkpoint is None:return 'choose'
        return self.flow.check()
    def request_sign_in(self):self.flow.open_sign_in()
    def keep(self):
        if self.check()!='ready-to-keep':raise ValueError('selected-wifi-not-yet-online')
        self.flow.confirm()
    def cancel(self):
        if self.recovery_needed:return # Never mutate a replaced daemon/attempt.
        if self.flow.state!='complete':self.flow.cancel()

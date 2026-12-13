"""Root-only native UI handoff; never mounted in or imported by web content."""
from dataclasses import dataclass,asdict
import json,math,os,re,stat,tempfile,time
from pathlib import Path
from portal_flow import PortalAttempt
from selected_session import AttemptIdentity,NM,ROOT

BOOT=Path('/proc/sys/kernel/random/boot_id')
KEYS={'schema','owner','boot','checkpoint','device','active','created','timeout','deadline'}
PHASES=('requested','browser-open','returned')

def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('duplicate-native-handoff-field')
        result[key]=value
    return result

@dataclass(frozen=True)
class AttemptRecord:
    schema:int
    owner:str
    boot:str
    checkpoint:str
    device:str
    active:str
    created:int
    timeout:int
    deadline:float
    @property
    def identity(self):return AttemptIdentity(self.checkpoint,self.device,self.active)
    def syntax(self,*,clock=time.monotonic):
        if type(self.schema) is not int or self.schema!=1:raise ValueError('native-handoff-schema-required')
        self.identity
        if not isinstance(self.owner,str) or not re.fullmatch(r':[0-9]+\.[0-9]+',self.owner):
            raise ValueError('native-handoff-owner-required')
        if not isinstance(self.boot,str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',self.boot):
            raise ValueError('native-handoff-boot-identity-required')
        if type(self.created) is not int or self.created<0 or type(self.timeout) is not int or not 1<=self.timeout<=300:
            raise ValueError('finite-native-checkpoint-required')
        if type(self.deadline) not in (int,float) or not math.isfinite(self.deadline) or not clock()<self.deadline<=clock()+300:
            raise ValueError('native-handoff-expired-or-extended')
        return self
    @classmethod
    def parse(cls,value,*,clock=time.monotonic):
        if not isinstance(value,dict) or set(value)!=KEYS:raise ValueError('exact-no-credentials-handoff-fields-required')
        return cls(**value).syntax(clock=clock)
    @classmethod
    def capture(cls,attempt,*,boot=None,clock=time.monotonic,boottime=lambda:time.clock_gettime(time.CLOCK_BOOTTIME)):
        if not attempt.selected_active():raise ValueError('selected-active-wifi-required')
        manager=attempt.manager
        created=manager.property(attempt.checkpoint,NM+'.Checkpoint','Created')
        timeout=manager.property(attempt.checkpoint,NM+'.Checkpoint','RollbackTimeout')
        if type(created) is not int or type(timeout) is not int:raise ValueError('typed-native-checkpoint-required')
        remaining=created/1000+timeout-boottime()
        if not 0<remaining<=300:raise ValueError('native-checkpoint-expired-or-extended')
        value=cls(1,manager.owner(),boot or BOOT.read_text().strip(),attempt.checkpoint,attempt.device,attempt.active,
                  created,timeout,min(attempt.deadline,clock()+remaining))
        value.validate(manager,boot=value.boot,clock=clock,boottime=boottime)
        return value
    def validate(self,manager,*,boot=None,clock=time.monotonic,boottime=lambda:time.clock_gettime(time.CLOCK_BOOTTIME)):
        self.syntax(clock=clock)
        if self.boot!=(boot or BOOT.read_text().strip()) or manager.owner()!=self.owner:
            raise ValueError('native-handoff-boot-or-daemon-changed')
        if self.checkpoint not in manager.property(ROOT,NM,'Checkpoints'):
            raise ValueError('native-checkpoint-no-longer-active')
        for name,expected in [('Devices',[self.device]),('Created',self.created),('RollbackTimeout',self.timeout)]:
            actual=manager.property(self.checkpoint,NM+'.Checkpoint',name)
            if type(actual) is not type(expected) or actual!=expected:raise ValueError('native-checkpoint-identity-changed')
        remaining=self.created/1000+self.timeout-boottime()
        if not 0<remaining<=300 or self.deadline>clock()+remaining+.05:
            raise ValueError('native-handoff-checkpoint-deadline-changed')
        if manager.property(self.device,NM+'.Device','IpInterface')!='wlan0':
            raise ValueError('native-handoff-not-wifi')
        if manager.property(self.device,NM+'.Device','ActiveConnection') not in (self.active,'/'):
            raise ValueError('native-handoff-selected-connection-replaced')
        return self
    def resume(self,manager,*,boot=None,clock=time.monotonic,boottime=lambda:time.clock_gettime(time.CLOCK_BOOTTIME)):
        self.validate(manager,boot=boot,clock=clock,boottime=boottime)
        attempt=ResumedAttempt(manager,clock,record=self,boot=boot,boottime=boottime)
        attempt.checkpoint,attempt.device,attempt.active,attempt.deadline=self.checkpoint,self.device,self.active,self.deadline
        return attempt

class ResumedAttempt(PortalAttempt):
    def __init__(self,manager,clock,*,record,boot,boottime):
        super().__init__(manager,clock);self.record,self.boot,self.boottime=record,boot,boottime
    def authority(self):
        if self.checkpoint is not None:self.record.validate(self.manager,boot=self.boot,clock=self.clock,boottime=self.boottime)
    def selected_active(self):
        self.authority();return super().selected_active()
    def cancel(self):
        self.authority();return super().cancel()

class HandoffStore:
    def __init__(self,directory,*,clock=time.monotonic):
        if os.geteuid()!=0:raise ValueError('trusted-root-handoff-required')
        self.directory=Path(directory);self.clock=clock
        for path in (self.directory,*self.directory.parents):
            info=path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-handoff-directory-required')
        if stat.S_IMODE(self.directory.stat().st_mode)!=0o700:raise ValueError('private-handoff-directory-required')
        self.path=self.directory/'attempt.json'
    def read(self):
        fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>8192:
                raise ValueError('private-bounded-handoff-file-required')
            data=stream.read(8193)
            if len(data)!=info.st_size:raise ValueError('handoff-file-changed')
        value=json.loads(data,object_pairs_hook=unique)
        if not isinstance(value,dict) or set(value)!={'phase','record'} or value['phase'] not in PHASES:
            raise ValueError('fixed-handoff-phase-required')
        return value['phase'],AttemptRecord.parse(value['record'],clock=self.clock)
    def write(self,record,*,expected=None):
        record.syntax(clock=self.clock)
        if expected is None:
            if self.path.exists() or self.path.is_symlink():raise ValueError('existing-handoff-refused')
            phase='requested'
        else:
            phase,current=self.read()
            if phase!=expected or current!=record:raise ValueError('native-handoff-transition-identity-changed')
            phase={'requested':'browser-open','browser-open':'returned'}.get(phase)
            if phase is None:raise ValueError('finished-handoff-not-reopened')
        fd,name=tempfile.mkstemp(prefix='.handoff-',dir=self.directory)
        try:
            with os.fdopen(fd,'w') as stream:
                json.dump({'phase':phase,'record':asdict(record)},stream);stream.flush();os.fchmod(stream.fileno(),0o600);os.fsync(stream.fileno())
            if expected is None:
                os.link(name,self.path);Path(name).unlink()
            else:os.replace(name,self.path)
            fd=os.open(self.directory,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:Path(name).unlink(missing_ok=True)
        return phase

"""Trusted root launcher's held broker lease. No startup or NM mutation on import."""
import json,os,re,select,socket,stat,time
from pathlib import Path
from proxy_transport import peer_uid
from selected_session import AttemptIdentity

CONTROL=Path('/run/steve-portal-control.sock')
RUNTIME=Path('/run/steve-portal-broker')


def response(connection):
    data=bytearray()
    while b'\n' not in data:
        part=connection.recv(1025-len(data))
        if not part:raise ValueError('broker-disconnected-before-admission')
        data.extend(part)
        if len(data)>1024:raise ValueError('bounded-broker-response-required')
    if data.count(b'\n')!=1 or not data.endswith(b'\n'):raise ValueError('one-broker-response-required')
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ValueError('duplicate-broker-response-field')
            value[key]=item
        return value
    value=json.loads(bytes(data),object_pairs_hook=unique)
    if not isinstance(value,dict) or value.get('ready') is not True or set(value)!={'ready','socket'}:
        raise ValueError('broker-attempt-not-admitted')
    return value

class ControllerLease:
    def __init__(self,identity,*,broker_uid,attempt_deadline,clock=time.monotonic):
        if os.geteuid()!=0:raise ValueError('trusted-root-controller-required')
        if not isinstance(identity,AttemptIdentity):raise ValueError('validated-attempt-identity-required')
        if type(broker_uid) is not int or broker_uid in (0,1000,65534) or broker_uid<1:
            raise ValueError('dedicated-host-broker-uid-required')
        if not clock()<attempt_deadline<=clock()+300:raise ValueError('finite-existing-attempt-required')
        self.identity,self.broker_uid,self.clock=identity,broker_uid,clock
        self.deadline=min(attempt_deadline,clock()+270);self.control=None;self.path=None;self.inode=None;self.closed=False
    def open(self):
        if self.control is not None or self.closed:raise ValueError('one-controller-lease-required')
        info=CONTROL.lstat();parent=CONTROL.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=0 or parent.st_mode&0o022:
            raise ValueError('trusted-control-socket-parent-required')
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1:
            raise ValueError('fixed-root-control-socket-required')
        connection=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.control=connection
        try:
            connection.settimeout(2);connection.connect(str(CONTROL))
            # systemd creates the activation socket as UID0 before passing FD3
            # to the unprivileged service. SO_PEERCRED reflects that creator,
            # not the service UID. Root-only inode/parent admission is required.
            if peer_uid(connection)!=0:raise ValueError('root-activated-control-peer-required')
            value={name:getattr(self.identity,name) for name in ('checkpoint','device','active')}
            connection.sendall((json.dumps(value)+'\n').encode())
            reply=response(connection);self.path=Path(reply['socket']);self.validate_socket()
            current=CONTROL.lstat()
            if (info.st_dev,info.st_ino)!=(current.st_dev,current.st_ino):raise ValueError('control-socket-replaced')
            self.inode=(self.path.stat().st_dev,self.path.stat().st_ino)
            self.check();return self
        except BaseException:self.close();raise
    def validate_socket(self):
        if self.path is None or self.path.parent!=RUNTIME or not re.fullmatch(r'egress-[0-9a-f]{48}\.sock',self.path.name):
            raise ValueError('fixed-per-attempt-egress-path-required')
        directory=RUNTIME.lstat();info=self.path.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=self.broker_uid or stat.S_IMODE(directory.st_mode)!=0o700:
            raise ValueError('dedicated-private-broker-runtime-required')
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=self.broker_uid or stat.S_IMODE(info.st_mode)!=0o666 or info.st_nlink!=1:
            raise ValueError('dedicated-broker-egress-inode-required')
        if self.inode is not None and self.inode!=(info.st_dev,info.st_ino):raise ValueError('per-attempt-egress-replaced')
    def check(self):
        if self.closed or self.control is None or self.clock()>=self.deadline:
            self.close();raise ValueError('controller-lease-ended')
        try:
            self.validate_socket()
            if select.select([self.control],[],[],0)[0]:raise ValueError('broker-revoked-controller-lease')
        except BaseException:self.close();raise
        return True
    def close(self):
        self.closed=True
        if self.control is not None:
            try:self.control.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            self.control.close();self.control=None
        # The broker owns and removes its own socket. Never unlink caller paths.


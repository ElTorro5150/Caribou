"""Root-authenticated control and per-attempt Unix egress; no startup on import.

Only the trusted controller can establish a lease. Each lease gets a different
socket inode, so a retired renderer cannot acquire a later connection attempt.
The browser never supplies DNS, addresses, interface, checkpoint lifetime or keys.
"""
import json,os,secrets,socket,stat,threading,time
from pathlib import Path
from browser_policy import AddressPolicy,ConnectionGate,bound_socket
from proxy_transport import TransportLimits,peer_uid,serve_connection
from selected_session import AttemptIdentity,SelectedLease
from wifi_dns import SelectedWifiResolver

def connect_literal(address,port,interface):
    connection=bound_socket(address,interface)
    try:connection.connect((address,port));return connection
    except BaseException:connection.close();raise

def control_request(connection):
    data=bytearray()
    while b'\n' not in data:
        piece=connection.recv(1025-len(data))
        if not piece:raise ValueError('incomplete-controller-request')
        data.extend(piece)
        if len(data)>1024:raise ValueError('controller-request-too-large')
    if data.count(b'\n')!=1 or not data.endswith(b'\n'):raise ValueError('one-controller-request-required')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('duplicate-controller-field')
            result[key]=value
        return result
    value=json.loads(bytes(data),object_pairs_hook=unique)
    if not isinstance(value,dict) or set(value)!={'checkpoint','device','active'}:raise ValueError('fixed-controller-fields-required')
    return AttemptIdentity(**value)

class SessionBudget:
    def __init__(self,lease,maximum=64*1024**2):
        self.lease,self.maximum,self.used=lease,maximum,0;self.lock=threading.Lock()
    def account(self,length):
        with self.lock:
            self.used+=length
            if self.used>self.maximum:self.lease.close();raise ValueError('sign-in-total-byte-limit')

class SessionLimits(TransportLimits):
    def __init__(self,lease,budget):
        super().__init__(deadline=lease.deadline,selected=lease.selected,clock=lease.clock)
        self.budget=budget
    def account(self,length):
        self.budget.account(length);super().account(length)

class EgressSession:
    def __init__(self,directory,lease,*,browser_uid,gate):
        self.lease,self.browser_uid,self.gate=lease,browser_uid,gate
        self.budget=SessionBudget(lease);self.lock=threading.Lock();self.clients=set();self.workers=[]
        self.path=Path(directory)/('egress-'+secrets.token_hex(24)+'.sock')
        self.listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.inode=None;self.closed=False;self.accepted=0
        try:
            self.listener.bind(str(self.path));self.path.chmod(0o666)
            info=self.path.lstat();self.inode=(info.st_dev,info.st_ino)
            self.listener.listen(8);self.listener.settimeout(.2)
        except BaseException:self.close();raise
    def serve(self):
        while not self.closed and self.lease.selected():
            try:client,_=self.listener.accept()
            except socket.timeout:continue
            except OSError:break
            with self.lock:
                if self.closed or len(self.clients)>=8:
                    client.close();continue
                if self.accepted>=128:
                    self.lease.close();client.close();break
                self.accepted+=1
                self.clients.add(client)
            worker=threading.Thread(target=self.client,args=(client,),daemon=True);self.workers.append(worker);worker.start()
    def client(self,client):
        try:serve_connection(client,self.gate,SessionLimits(self.lease,self.budget),expected_uid=self.browser_uid)
        finally:
            with self.lock:self.clients.discard(client)
    def close(self):
        self.closed=True;self.lease.close();self.listener.close()
        with self.lock:
            for client in self.clients:
                try:client.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                client.close()
        if self.inode is not None:
            try:
                info=self.path.lstat()
                if stat.S_ISSOCK(info.st_mode) and (info.st_dev,info.st_ino)==self.inode:self.path.unlink()
            except FileNotFoundError:pass

def connection_gate(lease):
    snapshot=lease.snapshot
    policy=AddressPolicy(interface='wlan0',gateways=snapshot.gateways,local_addresses=snapshot.local_addresses,deadline=lease.deadline,clock=lease.clock)
    resolver=SelectedWifiResolver(servers=snapshot.dns,local_addresses=snapshot.local_addresses,
                                  deadline=lease.deadline,selected=lease.selected,clock=lease.clock)
    return ConnectionGate(policy,resolve=resolver,connect=connect_literal,selected=lease.selected)

class BrokerServer:
    def __init__(self,directory,reader,*,browser_uid,controller_uid=0,lease_factory=SelectedLease,gate_factory=connection_gate):
        self.directory=Path(directory);info=self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise ValueError('private-broker-runtime-required')
        self.reader,self.browser_uid,self.controller_uid=reader,browser_uid,controller_uid
        self.lease_factory,self.gate_factory=lease_factory,gate_factory
        self.lock=threading.Lock()
    def control(self,connection):
        session=None;acquired=False
        try:
            if peer_uid(connection)!=self.controller_uid:raise ValueError('trusted-controller-peer-required')
            connection.settimeout(2);identity=control_request(connection)
            acquired=self.lock.acquire(blocking=False)
            if not acquired:raise ValueError('one-sign-in-attempt-at-a-time')
            lease=self.lease_factory(identity,self.reader)
            try:session=EgressSession(self.directory,lease,browser_uid=self.browser_uid,gate=self.gate_factory(lease))
            except BaseException:lease.close();raise
            worker=threading.Thread(target=session.serve,daemon=True);worker.start()
            connection.sendall((json.dumps({'ready':True,'socket':str(session.path)})+'\n').encode())
            connection.settimeout(.2)
            # The launcher must hold this connection. Disconnect, extra bytes,
            # changed context or expiry closes every per-attempt client/socket.
            while lease.selected():
                try:connection.recv(1);break
                except socket.timeout:continue
        except Exception:
            try:connection.sendall(b'{"ready":false}\n')
            except OSError:pass
        finally:
            if session is not None:session.close()
            if acquired:self.lock.release()
            connection.close()

"""Loopback proxy inside the browser's empty network namespace.

The only external socket is the root-mounted per-attempt Unix egress socket.
The authoritative broker still validates every destination and connection.
No listener, external connection or browser starts on import.
"""
import os,socket,stat,threading,time
from pathlib import Path
from proxy_transport import TransportLimits,peer_uid,relay

EGRESS='/run/steve-portal-egress.sock'

class BrowserBridge:
    def __init__(self,path,*,broker_uid,deadline,clock=time.monotonic):
        if type(broker_uid) is not int or not 0<=broker_uid<2**32-1:
            raise ValueError('fixed-broker-peer-required')
        if not clock()<deadline<=clock()+270:raise ValueError('bounded-browser-lifetime-required')
        self.path,self.broker_uid,self.deadline,self.clock=str(path),broker_uid,deadline,clock
        self.closed=threading.Event();self.lock=threading.Lock();self.peers=set();self.workers=[]
        self.listener=None;self.accepted=0;self.clients=set()
        info=Path(path).lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=broker_uid or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o666:
            raise ValueError('mounted-per-attempt-broker-socket-required')
        self.identity=(info.st_dev,info.st_ino)
    def selected(self):return not self.closed.is_set() and self.clock()<self.deadline
    def connect(self):
        info=Path(self.path).lstat()
        if not stat.S_ISSOCK(info.st_mode) or (info.st_dev,info.st_ino)!=self.identity:
            raise ValueError('mounted-broker-socket-replaced')
        peer=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            peer.settimeout(min(2,max(.01,self.deadline-self.clock())))
            peer.connect(self.path)
            if peer_uid(peer)!=self.broker_uid:raise ValueError('wrong-egress-service-peer')
            return peer
        except BaseException:peer.close();raise
    def start(self):
        if self.listener is not None or self.closed.is_set():raise ValueError('one-browser-bridge-start-required')
        server=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);server.bind(('127.0.0.1',8877));server.listen(8);server.settimeout(.2)
        except BaseException:server.close();raise
        self.listener=server
        worker=threading.Thread(target=self.serve,daemon=True);self.workers.append(worker);worker.start()
    def serve(self):
        try:
            while self.selected():
                try:client,_=self.listener.accept()
                except socket.timeout:continue
                except OSError:break
                with self.lock:
                    if len(self.clients)>=8 or self.accepted>=128 or not self.selected():
                        client.close();continue
                    self.accepted+=1;self.peers.add(client);self.clients.add(client)
                worker=threading.Thread(target=self.client,args=(client,),daemon=True);self.workers.append(worker);worker.start()
        finally:self.close(wait=False)
    def client(self,client):
        upstream=None
        try:
            if not self.selected():return
            upstream=self.connect()
            with self.lock:
                if not self.selected():return
                self.peers.add(upstream)
            relay(client,upstream,TransportLimits(deadline=self.deadline,selected=self.selected,clock=self.clock))
        except (OSError,ValueError):pass
        finally:
            with self.lock:
                self.peers.discard(client);self.clients.discard(client)
                if upstream is not None:self.peers.discard(upstream)
            client.close()
            if upstream is not None:upstream.close()
    def close(self,*,wait=True):
        self.closed.set()
        if self.listener is not None:self.listener.close()
        with self.lock:
            for peer in self.peers:
                try:peer.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                peer.close()
        if wait:
            until=time.monotonic()+2
            for worker in tuple(self.workers):
                if worker is not threading.current_thread():worker.join(max(0,until-time.monotonic()))


def main():
    import json
    from renderer import admit_process,create_window,web_address
    admit_process()
    path=Path('/run/steve-portal-page.json');info=path.lstat()
    # Only the browser UID is mapped by the existing bwrap user namespaces.
    # The trusted launcher's root-owned, read-only bind appears as overflowuid.
    # The launcher must authenticate the real host broker UID and socket inode
    # BEFORE mounting it. Peer credentials here also map other host UIDs to65534.
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=65534 or stat.S_IMODE(info.st_mode)!=0o444 or info.st_nlink!=1 or info.st_size>16384 or not os.statvfs(path).f_flag&os.ST_RDONLY:
        raise ValueError('fixed-readonly-page-description-required')
    value=json.loads(path.read_bytes())
    if not isinstance(value,dict) or set(value)!={'brokerUid','deadline','url'}:raise ValueError('fixed-page-description-fields-required')
    if value['brokerUid']!=65534:raise ValueError('expected-unmapped-broker-peer-required')
    if not os.statvfs(EGRESS).f_flag&os.ST_RDONLY:raise ValueError('readonly-per-attempt-socket-mount-required')
    uri=web_address(value['url'])
    bridge=BrowserBridge(EGRESS,broker_uid=value['brokerUid'],deadline=value['deadline'])
    bridge.start()
    try:
        ui=create_window(uri,lambda:ui.Gtk.main_quit())
        expired={'value':False}
        def expiry():expired['value']=True;ui.window.destroy();return False
        ui.GLib.timeout_add(max(1,int((bridge.deadline-bridge.clock())*1000)),expiry)
        ui.Gtk.main()
        # Fixed booleans only: never log URLs, field values or web diagnostics.
        print('STEVE_PORTAL_PAGE_RESULT '+json.dumps({'done':ui.result['closed'],'failed':ui.result['failed'],'expired':expired['value']}),flush=True)
        return 2 if ui.result['failed'] or expired['value'] else 0
    finally:bridge.close()

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        print('STOP: isolated Wi-Fi page unavailable',flush=True)
        raise SystemExit(2) from None

"""Bounded HTTP/CONNECT transport; no listener or network connection on import.

This is not a deployed broker. The authoritative session/selected-Wi-Fi adapters,
isolated launcher, socket ownership and lifecycle admission are separate gates.
"""
import json,selectors,socket,struct,time
from browser_policy import MAX_HEADER,parse_request

class TransportLimits:
    def __init__(self,*,deadline,selected,clock=time.monotonic,max_bytes=16*1024**2):
        now=clock()
        if not now<deadline<=now+300 or not callable(selected) or not 1<=max_bytes<=16*1024**2:
            raise ValueError('bounded-transport-session-required')
        self.deadline=deadline;self.selected=selected;self.clock=clock;self.max_bytes=max_bytes;self.used=0
    def check(self):
        if self.clock()>=self.deadline or not self.selected():raise ValueError('transport-session-ended')
    def account(self,length):
        self.used+=length
        if self.used>self.max_bytes:raise ValueError('transport-byte-limit')
        self.check()

def peer_uid(connection):
    return struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]

def request_head(connection,limits):
    data=bytearray()
    while True:
        limits.check();chunk=connection.recv(min(4096,MAX_HEADER+1-len(data)))
        if not chunk:raise ValueError('incomplete-proxy-request')
        limits.account(len(chunk));data.extend(chunk)
        position=data.find(b'\r\n\r\n')
        if position>=0:
            end=position+4
            if end>MAX_HEADER:raise ValueError('proxy-header-too-large')
            return parse_request(bytes(data[:end])),bytes(data[end:])
        if len(data)>=MAX_HEADER:raise ValueError('proxy-header-too-large')

def relay(left,right,limits):
    """A bounded, backpressured opaque tunnel; TLS stays end to end."""
    left.setblocking(False);right.setblocking(False)
    peers={left:right,right:left};pending={left:bytearray(),right:bytearray()};reading={left:True,right:True}
    with selectors.DefaultSelector() as selector:
        while True:
            limits.check()
            for connection in (left,right):
                events=(selectors.EVENT_READ if reading[connection] and len(pending[peers[connection]])<65536 else 0)
                if pending[connection]:events|=selectors.EVENT_WRITE
                try:selector.unregister(connection)
                except KeyError:pass
                if events:selector.register(connection,events)
            if not selector.get_map():return
            for key,events in selector.select(min(0.5,max(0,limits.deadline-limits.clock()))):
                connection=key.fileobj;other=peers[connection]
                if events&selectors.EVENT_READ:
                    try:chunk=connection.recv(16384)
                    except BlockingIOError:chunk=None
                    if chunk:
                        limits.account(len(chunk));pending[other].extend(chunk)
                    elif chunk==b'':reading[connection]=False
                if events&selectors.EVENT_WRITE:
                    try:sent=connection.send(pending[connection])
                    except BlockingIOError:sent=0
                    del pending[connection][:sent]
            for connection in (left,right):
                # Only propagate EOF after bytes already read have drained.
                if not reading[peers[connection]] and not pending[connection]:
                    try:connection.shutdown(socket.SHUT_WR)
                    except OSError:pass
            if not any(reading.values()) and not any(pending.values()):return

def serve_connection(client,gate,limits,*,expected_uid):
    """Single peer-checked Unix client. Never receives credentials for Wi-Fi."""
    upstream=None;started=False;phase='peer'
    try:
        if peer_uid(client)!=expected_uid:raise ValueError('wrong-browser-peer')
        client.settimeout(min(5,max(0.01,limits.deadline-limits.clock())))
        phase='request';request,initial=request_head(client,limits)
        if request.method!='CONNECT' and len(initial)>request.body_bytes:raise ValueError('http-pipeline-refused')
        phase='connect';upstream=gate.open(request)
        # Slow captive-portal hardware can take several seconds to generate HTML.
        # Request intake/connect limits remain short; response waits stay inside
        # the unchanged per-attempt deadline and byte/concurrency limits.
        upstream.settimeout(min(30,max(0.01,limits.deadline-limits.clock())))
        if request.method=='CONNECT':
            client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            started=True
            if initial:upstream.sendall(initial)
            relay(client,upstream,limits)
        else:
            upstream.sendall(request.forward)
            remaining=request.body_bytes-len(initial)
            if initial:upstream.sendall(initial)
            while remaining:
                limits.check();chunk=client.recv(min(16384,remaining))
                if not chunk:raise ValueError('incomplete-http-body')
                limits.account(len(chunk));upstream.sendall(chunk);remaining-=len(chunk)
            phase='response'
            # Response only. Never relay a second client request to the peer.
            while True:
                limits.check();chunk=upstream.recv(16384)
                if not chunk:break
                limits.account(len(chunk));started=True;client.sendall(chunk)
    except Exception as error:
        # Fixed categories only: never exception text, destinations or form data.
        category='timeout' if isinstance(error,TimeoutError) else ('validation' if isinstance(error,ValueError) else 'connection')
        print('STEVE_PORTAL_TRANSPORT_FAILURE '+json.dumps({'phase':phase,'category':category,'responseStarted':started}),flush=True)
        if not started:
            try:client.sendall(b'HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
            except OSError:pass
        # Fixed response only: never log URLs, headers, form data or DNS answers.
    finally:
        if upstream is not None:upstream.close()
        client.close()

def bridge_connection(client,unix_path,limits):
    """Loopback-to-Unix bridge inside an otherwise empty network namespace."""
    remote=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        limits.check();remote.settimeout(5);remote.connect(unix_path)
        relay(client,remote,limits)
    except (OSError,ValueError):
        # A rejected TLS certificate or expired session closes the tunnel.
        # Expected peer resets must not emit tracebacks or page information.
        pass
    finally:remote.close();client.close()

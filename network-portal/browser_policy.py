"""Fail-closed connection policy for a future isolated sign-in browser.

No listener, resolver, service or Wi-Fi operation starts on import. The browser
must have no external network interface; its only egress will be a separate
bounded broker. A WebKit proxy preference alone is not a security boundary.
"""
from dataclasses import dataclass
import ipaddress,re,socket,time
from urllib.parse import urlsplit

MAX_HEADER=32768
MAX_BODY=1024*1024
TRANSITIONS=tuple(ipaddress.ip_network(value) for value in
    ('64:ff9b::/96','64:ff9b:1::/48','2002::/16','2001::/32'))

def host_name(value):
    if not isinstance(value,str) or not value or not value.isascii() or any(c in value for c in '%/@\\?#\x00\r\n\t '):
        raise ValueError('invalid-proxy-host')
    value=value.lower().rstrip('.')
    try:return str(ipaddress.ip_address(value))
    except ValueError:pass
    if len(value)>253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in value.split('.')):
        raise ValueError('invalid-proxy-host')
    if value in ('steve','localhost') or value.endswith(('.local','.localhost','.internal','.home.arpa')):
        raise ValueError('appliance-or-local-name-refused')
    return value

def authority(value,default_port):
    if not value or any(c in value for c in '/?#@\\%'):
        raise ValueError('invalid-proxy-authority')
    parsed=urlsplit('//'+value)
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError('invalid-proxy-authority')
    return host_name(parsed.hostname),parsed.port if parsed.port is not None else default_port

@dataclass(frozen=True)
class Request:
    method:str
    host:str
    port:int
    forward:bytes
    body_bytes:int

def parse_request(head):
    if not isinstance(head,bytes) or len(head)>MAX_HEADER or not head.endswith(b'\r\n\r\n'):
        raise ValueError('bounded-complete-http-header-required')
    try:lines=head[:-4].decode('ascii').split('\r\n')
    except UnicodeError:raise ValueError('invalid-http-header') from None
    if any(any(ord(c)<32 or ord(c)==127 for c in line) for line in lines):
        raise ValueError('invalid-http-header')
    first=lines[0].split(' ')
    if len(first)!=3 or first[0] not in ('GET','HEAD','POST','OPTIONS','CONNECT') or first[2] not in ('HTTP/1.0','HTTP/1.1'):
        raise ValueError('unsupported-proxy-request')
    method,target,_=first
    fields={}
    for line in lines[1:]:
        if ':' not in line:raise ValueError('invalid-http-header')
        name,value=line.split(':',1);name=name.lower()
        if not re.fullmatch(r'[a-z0-9-]+',name) or name in fields:raise ValueError('duplicate-or-invalid-header')
        fields[name]=value.strip()
    if 'host' not in fields or any(name in fields for name in ('transfer-encoding','upgrade','proxy-authorization')):
        raise ValueError('unsupported-proxy-header')
    length=fields.get('content-length','0')
    if not re.fullmatch(r'[0-9]{1,7}',length) or int(length)>MAX_BODY:raise ValueError('bounded-request-body-required')
    if method=='CONNECT':
        host,port=authority(target,443)
        if port!=443 or int(length):raise ValueError('https-tunnel-only')
        forwarded=b''
    else:
        parsed=urlsplit(target)
        if parsed.scheme!='http' or parsed.fragment or not parsed.netloc:raise ValueError('http-proxy-url-required')
        host,port=authority(parsed.netloc,80)
        if port not in (80,2050):raise ValueError('http-port-only')
        path=parsed.path or '/'
        if parsed.query:path+='?'+parsed.query
        # The upstream peer is already a pinned literal IP. Strip proxy and
        # connection headers and close after one request; no general relay.
        # Some captive portals compare header names case-sensitively. Emit
        # conventional spelling after case-insensitive duplicate validation.
        retained=[f"{'-'.join(part.capitalize() for part in name.split('-'))}: {value}" for name,value in fields.items()
                  if name not in ('connection','proxy-connection','keep-alive')]
        forwarded=(f'{method} {path} HTTP/1.1\r\n'+'\r\n'.join(retained)+'\r\nConnection: close\r\n\r\n').encode('ascii')
    if authority(fields['host'],443 if method=='CONNECT' else 80)!=(host,port):
        raise ValueError('proxy-host-disagrees')
    return Request(method,host,port,forwarded,int(length))

class AddressPolicy:
    def __init__(self,*,interface,gateways,local_addresses,deadline,clock=time.monotonic):
        if interface!='wlan0':raise ValueError('selected-wifi-interface-required')
        self.interface=interface;self.clock=clock;self.deadline=deadline
        self.gateways=frozenset(ipaddress.ip_address(value) for value in gateways)
        self.local=frozenset(ipaddress.ip_address(value) for value in local_addresses)
        if len(self.gateways)>2 or not self.local or not self.clock()<deadline<=self.clock()+300:
            raise ValueError('bounded-selected-network-context-required')
        if any(value.is_unspecified or value.is_loopback or value.is_multicast for value in self.gateways):
            raise ValueError('invalid-wifi-gateway')
    def check(self,address,port):
        if self.clock()>=self.deadline:raise ValueError('sign-in-session-expired')
        if type(port) is not int or port not in (80,443,2050):raise ValueError('management-or-nonweb-port-refused')
        if not isinstance(address,str) or '%' in address:raise ValueError('literal-address-required')
        value=ipaddress.ip_address(address)
        if value in self.local or value.is_loopback or value.is_unspecified or value.is_multicast:
            raise ValueError('appliance-or-special-address-refused')
        if value.version==6 and (value.ipv4_mapped is not None or any(value in network for network in TRANSITIONS)):
            raise ValueError('address-translation-refused')
        if port==2050 and value not in self.gateways:
            raise ValueError('portal-port-requires-selected-gateway')
        if value not in self.gateways and (not value.is_global or value.is_reserved or value.is_link_local):
            raise ValueError('private-network-address-refused')
        return str(value)

class ConnectionGate:
    """Resolve and validate every connection; never re-resolve after admission.

    Resolver and connector are trusted broker adapters, not renderer callbacks.
    selected() must verify the same active wlan0 attempt/checkpoint before/after
    DNS and connection. The production connector must bind sockets to wlan0;
    the resolver must likewise use only that network's DNS servers.
    """
    def __init__(self,policy,*,resolve,connect,selected):
        self.policy=policy;self.resolve=resolve;self.connect=connect;self.selected=selected
    def open(self,request):
        if not self.selected():raise ValueError('selected-wifi-changed')
        name=host_name(request.host)
        try:addresses=[str(ipaddress.ip_address(name))]
        except ValueError:addresses=list(self.resolve(name))
        if not 1<=len(addresses)<=16:raise ValueError('bounded-dns-answer-required')
        # Refuse a mixed unsafe answer, rather than racing public/private peers.
        admitted=[self.policy.check(value,request.port) for value in addresses]
        if not self.selected():raise ValueError('selected-wifi-changed')
        last=None
        for address in dict.fromkeys(admitted):
            self.policy.check(address,request.port)
            if not self.selected():raise ValueError('selected-wifi-changed')
            try:connection=self.connect(address,request.port,self.policy.interface)
            except OSError as error:last=error;continue
            try:
                self.policy.check(address,request.port)
                if not self.selected():raise ValueError('selected-wifi-changed')
                return connection
            except BaseException:connection.close();raise
        raise OSError('approved-web-peer-unreachable') from last

def bound_socket(address,interface,kind=socket.SOCK_STREAM):
    """No fallback if binding fails. Only the broker may hold CAP_NET_RAW."""
    if interface!='wlan0':raise ValueError('selected-wifi-interface-required')
    family=socket.AF_INET6 if ipaddress.ip_address(address).version==6 else socket.AF_INET
    connection=socket.socket(family,kind)
    try:
        connection.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,b'wlan0\0')
        connection.settimeout(5)
        return connection
    except BaseException:connection.close();raise

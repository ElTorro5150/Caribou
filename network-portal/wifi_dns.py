"""Fresh DNS through the selected Wi-Fi only; no host resolver fallback."""
import ipaddress,socket,time
from browser_policy import bound_socket,host_name

def make_query(name,kind):
    import dns.message
    return dns.message.make_query(name+'.',kind)

class SelectedWifiResolver:
    def __init__(self,*,servers,local_addresses,deadline,selected,clock=time.monotonic,query_factory=make_query):
        self.servers=tuple(str(ipaddress.ip_address(value)) for value in servers)
        local={ipaddress.ip_address(value) for value in local_addresses}
        if not 1<=len(self.servers)<=4 or not local or not clock()<deadline<=clock()+300:
            raise ValueError('bounded-selected-wifi-dns-required')
        if any(ipaddress.ip_address(value) in local or ipaddress.ip_address(value).is_loopback
               or ipaddress.ip_address(value).is_unspecified or ipaddress.ip_address(value).is_multicast
               or '%' in value for value in self.servers):raise ValueError('host-dns-or-invalid-server-refused')
        self.deadline=deadline;self.selected=selected;self.clock=clock;self.query_factory=query_factory
    def check(self):
        if self.clock()>=self.deadline or not self.selected():raise ValueError('selected-wifi-dns-session-ended')
    def _exchange(self,query,server):
        import dns.exception,dns.flags,dns.query
        self.check();timeout=min(2,self.deadline-self.clock())
        udp=bound_socket(server,'wlan0',socket.SOCK_DGRAM)
        try:
            udp.bind(('::',0) if udp.family==socket.AF_INET6 else ('0.0.0.0',0));udp.setblocking(False)
            try:response=dns.query.udp(query,server,timeout=timeout,sock=udp)
            except dns.exception.Timeout:raise TimeoutError('selected-wifi-dns-timeout') from None
        finally:udp.close()
        if response.flags&dns.flags.TC:
            self.check();tcp=bound_socket(server,'wlan0')
            try:
                tcp.settimeout(min(2,self.deadline-self.clock()));tcp.connect((server,53));tcp.setblocking(False)
                try:response=dns.query.tcp(query,server,timeout=min(2,self.deadline-self.clock()),sock=tcp)
                except dns.exception.Timeout:raise TimeoutError('selected-wifi-dns-timeout') from None
            finally:tcp.close()
        return response
    def __call__(self,name):
        name=host_name(name);self.check();results=[]
        for kind in ('A','AAAA'):
            query=self.query_factory(name,kind)
            for server in self.servers:
                self.check()
                try:
                    response=self._exchange(query,server)
                    if not query.is_response(response):raise ValueError('dns-response-does-not-match')
                    # NOERROR/NXDOMAIN only. resolve_chaining validates the CNAME
                    # chain and returns the requested answer, not arbitrary
                    # additional-section addresses supplied by the network.
                    if response.rcode() not in (0,3):raise ValueError('dns-response-not-successful')
                    answer=response.resolve_chaining().answer
                    if answer is not None:
                        for record in answer:
                            value=ipaddress.ip_address(record.address)
                            if value.version!=(4 if kind=='A' else 6):raise ValueError('dns-answer-family-mismatch')
                            results.append(str(value))
                    break
                except OSError:continue
                # Protocol errors are not a reason to use a system resolver.
            if len(results)>16:raise ValueError('bounded-dns-answer-required')
        self.check()
        if not results:raise ValueError('selected-wifi-dns-answer-unavailable')
        return list(dict.fromkeys(results))

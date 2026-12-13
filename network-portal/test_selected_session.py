import copy,ipaddress,socket,struct,unittest
from selected_session import AttemptIdentity,SnapshotReader,SelectedLease,NM,ROOT
from kernel_addresses import address_message,local_addresses

C=ROOT+'/Checkpoint/1';D=ROOT+'/Devices/2';A=ROOT+'/ActiveConnection/3';I=ROOT+'/IP4Config/4'

class Manager:
    def __init__(self):
        self.name=':1.55';self.calls=[]
        self.values={(ROOT,NM,'Checkpoints'):[C],(C,NM+'.Checkpoint','Devices'):[D],
            (C,NM+'.Checkpoint','Created'):90000,(C,NM+'.Checkpoint','RollbackTimeout'):300,
            (D,NM+'.Device','IpInterface'):'wlan0',(D,NM+'.Device','State'):100,
            (D,NM+'.Device','ActiveConnection'):A,(A,NM+'.Connection.Active','State'):2,
            (D,NM+'.Device','Ip4Config'):I,(D,NM+'.Device','Ip6Config'):'/',
            (I,NM+'.IP4Config','AddressData'):[{'address':'192.0.2.10','prefix':24}],
            (I,NM+'.IP4Config','Gateway'):'192.0.2.1',
            (I,NM+'.IP4Config','NameserverData'):[{'address':'192.0.2.1'}]}
    def owner(self):return self.name
    def get(self,owner,path,interface,name):
        self.calls.append((owner,path,interface,name));return self.values[path,interface,name]

class SelectedContextTests(unittest.TestCase):
    def setUp(self):
        self.manager=Manager();self.now=100.
        self.addresses=['127.0.0.1','::1','192.0.2.10','198.51.100.9']
        self.reader=SnapshotReader(self.manager,addresses=lambda:self.addresses,clock=lambda:self.now)
        self.identity=AttemptIdentity(C,D,A)
    def lease(self):return SelectedLease(self.identity,self.reader,clock=lambda:self.now,boottime=lambda:100.)
    def test_authoritative_context_excludes_ethernet_dns_and_never_calls_mutation(self):
        lease=self.lease();self.assertTrue(lease.selected())
        self.assertEqual(lease.snapshot.dns,('192.0.2.1',))
        self.assertEqual(lease.deadline,390.)
        self.assertIn('198.51.100.9',lease.snapshot.local_addresses)
        self.assertTrue(all(owner==':1.55' for owner,*_ in self.manager.calls))
        self.assertTrue(all(name not in ('GetSettings','GetSecrets','CheckConnectivity','ActivateConnection') for *_,name in self.manager.calls))
    def test_unknown_checkpoint_infinite_or_wrong_device_refused(self):
        for key,value in [((ROOT,NM,'Checkpoints'),[]),((C,NM+'.Checkpoint','Devices'),[D,ROOT+'/Devices/5']),
                          ((C,NM+'.Checkpoint','RollbackTimeout'),0),((C,NM+'.Checkpoint','RollbackTimeout'),301),
                          ((D,NM+'.Device','IpInterface'),'eth0'),((D,NM+'.Device','State'),30)]:
            with self.subTest(key=key,value=value):
                manager=Manager();manager.values[key]=value
                with self.assertRaises(ValueError):SnapshotReader(manager,addresses=lambda:self.addresses).read(self.identity)
    def test_checkpoint_expiry_and_no_deadline_extension(self):
        lease=self.lease();self.now=390.;self.assertFalse(lease.selected())
        self.manager.values[C,NM+'.Checkpoint','RollbackTimeout']=0
        with self.assertRaises(ValueError):self.lease()
        self.manager.values[C,NM+'.Checkpoint','RollbackTimeout']=300
        self.manager.values[C,NM+'.Checkpoint','Created']=0
        self.assertEqual(self.lease().deadline,self.now+200.)
    def test_active_connection_owner_dns_address_gateway_or_checkpoint_change_revokes(self):
        changes=[((D,NM+'.Device','ActiveConnection'),ROOT+'/ActiveConnection/99'),
                 ((I,NM+'.IP4Config','NameserverData'),[{'address':'203.0.113.53'}]),
                 ((I,NM+'.IP4Config','Gateway'),'192.0.2.2'),
                 ((C,NM+'.Checkpoint','Created'),91000),((ROOT,NM,'Checkpoints'),[])]
        for key,value in changes:
            with self.subTest(key=key):
                self.manager=Manager();self.reader.manager=self.manager;lease=self.lease()
                self.manager.values[key]=value;self.assertFalse(lease.selected());self.assertTrue(lease.closed)
        self.manager=Manager();self.reader.manager=self.manager;lease=self.lease()
        self.manager.name=':1.88';self.assertFalse(lease.selected())
        self.manager=Manager();self.reader.manager=self.manager;lease=self.lease()
        self.addresses.append('203.0.113.99');self.assertFalse(lease.selected())
    def test_wifi_addresses_must_exist_in_actual_kernel_inventory(self):
        self.addresses.remove('192.0.2.10')
        with self.assertRaises(ValueError):self.lease()
    def test_cancel_during_authoritative_read_cannot_reopen_lease(self):
        lease=self.lease();original=self.reader.read
        def closed_while_reading(identity):
            lease.close();return original(identity)
        self.reader.read=closed_while_reading
        self.assertFalse(lease.selected())
    def test_malformed_dns_or_arbitrary_object_path_refused(self):
        for args in [(C,D,'/private'),('/org/freedesktop/NetworkManager/Checkpoint/../../x',D,A),(C,'/',A)]:
            with self.assertRaises(ValueError):AttemptIdentity(*args)
        self.manager.values[I,NM+'.IP4Config','NameserverData']=[{'address':'not-an-address'}]
        with self.assertRaises(ValueError):self.lease()
    def test_ipv6_dns_byte_arrays_and_addresses_are_kept_in_selected_context(self):
        path=ROOT+'/IP6Config/5';self.manager.values[D,NM+'.Device','Ip6Config']=path
        for name,value in [('AddressData',[{'address':'2001:db8::10','prefix':64}]),('Gateway','2001:db8::1'),
                           ('Nameservers',[ipaddress.IPv6Address('2001:db8::53').packed])]:
            self.manager.values[path,NM+'.IP6Config',name]=value
        self.addresses.append('2001:db8::10');lease=self.lease()
        self.assertEqual(lease.snapshot.dns,('192.0.2.1','2001:db8::53'))

class KernelAddressTests(unittest.TestCase):
    def payload(self,value):
        address=ipaddress.ip_address(value);family=socket.AF_INET if address.version==4 else socket.AF_INET6
        return struct.pack('=BBBBI',family,24,0,0,2)+struct.pack('=HH',4+len(address.packed),2)+address.packed
    def test_ipv4_ipv6_and_malformed_attributes(self):
        for value in ['192.0.2.10','2001:db8::10']:self.assertEqual(address_message(self.payload(value)),value)
        for data in [b'',self.payload('192.0.2.10')[:-1],self.payload('192.0.2.10')+b'x']:
            with self.assertRaises(ValueError):address_message(data)
    def fake(self,*,sender=0,flags=0,interrupted=False,done_error=0):
        outer=self
        class Fake:
            closed=False
            def settimeout(self,value):pass
            def bind(self,value):pass
            def getsockname(self):return (123,0)
            def sendto(self,data,target):self.sequence=struct.unpack_from('=I',data,8)[0]
            def recvmsg(self,size):
                def msg(kind,data,options=0):return struct.pack('=IHHII',16+len(data),kind,options,self.sequence,123)+data
                return msg(20,outer.payload('192.0.2.10'),0x10 if interrupted else 0)+msg(3,struct.pack('=i',done_error)),[],flags,(sender,0)
            def close(self):self.closed=True
        return Fake()
    def test_complete_kernel_dump_and_untrusted_truncated_interrupted_or_error_refusal(self):
        fake=self.fake();self.assertEqual(local_addresses(factory=lambda *args:fake),('192.0.2.10',));self.assertTrue(fake.closed)
        for kwargs in [{'sender':99},{'flags':socket.MSG_TRUNC},{'interrupted':True},{'done_error':-1}]:
            fake=self.fake(**kwargs)
            with self.assertRaises(ValueError):local_addresses(factory=lambda *args:fake)
            self.assertTrue(fake.closed)

if __name__=='__main__':unittest.main()

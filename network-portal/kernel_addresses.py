"""Read bounded kernel address inventory via rtnetlink; no network mutation."""
import ipaddress,secrets,socket,struct,time

def address_message(payload):
    if len(payload)<8:raise ValueError('short-address-message')
    family=payload[0]
    if family not in (socket.AF_INET,socket.AF_INET6):return None
    expected=4 if family==socket.AF_INET else 16
    attributes={};position=8
    while position<len(payload):
        if position+4>len(payload):raise ValueError('short-address-attribute')
        length,kind=struct.unpack_from('=HH',payload,position)
        if length<4 or position+length>len(payload):raise ValueError('invalid-address-attribute')
        if kind in (1,2):
            if kind in attributes or length!=4+expected:raise ValueError('ambiguous-address-attribute')
            attributes[kind]=payload[position+4:position+length]
        position+=(length+3)&~3
    value=attributes.get(2,attributes.get(1))
    if value is None:return None
    return str(ipaddress.ip_address(value))

def local_addresses(*,factory=socket.socket,clock=time.monotonic):
    connection=factory(socket.AF_NETLINK,socket.SOCK_RAW,0)
    sequence=secrets.randbits(31)+1;result=set();deadline=clock()+1
    try:
        connection.settimeout(1);connection.bind((0,0))
        request=struct.pack('=IHHII',24,22,0x301,sequence,connection.getsockname()[0])+b'\0'*8
        connection.sendto(request,(0,0))
        for _ in range(32):
            if clock()>=deadline:raise TimeoutError('kernel-address-inventory-timeout')
            connection.settimeout(max(.01,deadline-clock()))
            data,ancillary,flags,sender=connection.recvmsg(65536)
            if sender[0]!=0 or flags&socket.MSG_TRUNC:raise ValueError('invalid-kernel-address-reply')
            position=0
            while position<len(data):
                if position+16>len(data):raise ValueError('short-netlink-message')
                length,kind,options,serial,pid=struct.unpack_from('=IHHII',data,position)
                if length<16 or position+length>len(data) or serial!=sequence or options&0x10:
                    raise ValueError('incomplete-or-changed-kernel-address-inventory')
                payload=data[position+16:position+length]
                if kind==3:
                    if payload and (len(payload)<4 or struct.unpack_from('=i',payload)[0]!=0):raise ValueError('kernel-address-dump-failed')
                    if not result:raise ValueError('empty-kernel-address-inventory')
                    return tuple(sorted(result))
                if kind==2:
                    if len(payload)<4 or struct.unpack_from('=i',payload)[0]!=0:raise ValueError('kernel-address-query-refused')
                elif kind==20:
                    value=address_message(payload)
                    if value is not None:result.add(value)
                    if len(result)>512:raise ValueError('kernel-address-inventory-too-large')
                else:raise ValueError('unexpected-kernel-address-message')
                position+=(length+3)&~3
        raise ValueError('kernel-address-inventory-too-large')
    finally:connection.close()

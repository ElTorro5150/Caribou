"""Fixed local-only WPA2 upload trial; contains no device credentials."""
import ipaddress
import os
import uuid
SSID='Steve-Upload-Test'
ADDRESS='10.203.0.1'
NETWORK=ipaddress.ip_network('10.203.0.0/24')
INTERFACE='wlan0'
HOSTNAME=os.environ.get('STEVE_UPLOAD_HOSTNAME','steve.local')
if HOSTNAME not in {'steve.local','steveos.local'}:
    raise ValueError('unsupported upload hostname')
URL=f'https://{HOSTNAME}:5150'
CHECKPOINT_SECONDS=300
UPLOAD_SECONDS=240

def settings(V, password):
    if not isinstance(password,str) or not 16<=len(password)<=63 or not password.isascii() or not password.isalnum():
        raise ValueError('generated-private-passphrase-required')
    return {
      'connection':{'id':V('s','Steve bounded local upload trial'),'uuid':V('s',str(uuid.uuid4())),
        'type':V('s','802-11-wireless'),'interface-name':V('s',INTERFACE),'autoconnect':V('b',False),
        'permissions':V('as',['user:root:'])},
      '802-11-wireless':{'ssid':V('ay',list(SSID.encode())),'mode':V('s','ap'),'band':V('s','bg'),
        'channel':V('u',6)},
      '802-11-wireless-security':{'key-mgmt':V('s','wpa-psk'),'proto':V('as',['rsn']),
        'pairwise':V('as',['ccmp']),'group':V('as',['ccmp']),'psk':V('s',password)},
      'ipv4':{'method':V('s','manual'),'never-default':V('b',True),'may-fail':V('b',False),
        'address-data':V('aa{sv}',[{'address':V('s',ADDRESS),'prefix':V('u',24)}])},
      'ipv6':{'method':V('s','disabled')}}

def dnsmasq_arguments():
    return ['/usr/sbin/dnsmasq','--keep-in-foreground','--pid-file=','--conf-file=/dev/null',
      '--interface='+INTERFACE,'--except-interface=lo','--listen-address='+ADDRESS,
      '--bind-interfaces','--no-resolv','--no-hosts','--domain-needed','--bogus-priv',
      f'--local=/{HOSTNAME}/',f'--address=/{HOSTNAME}/{ADDRESS}',
      '--dhcp-range=10.203.0.20,10.203.0.40,255.255.255.0,5m',
      '--dhcp-option=3','--dhcp-option=6,'+ADDRESS,'--dhcp-authoritative','--no-ping',
      '--leasefile-ro','--user=nobody','--group=nogroup','--log-facility=-']

def check_routes(routes):
    for row in routes:
        destination=row.get('dst','default')
        if destination=='default':continue
        try:network=ipaddress.ip_network(destination,strict=False)
        except ValueError:raise ValueError('unrecognized-route') from None
        if network.version==4 and network.overlaps(NETWORK):raise ValueError('upload-subnet-already-in-use')

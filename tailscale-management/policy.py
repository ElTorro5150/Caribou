"""Private remote-upload policy. No account secrets or network effects here."""
import ipaddress
import re
from urllib.parse import urlsplit

CLI = '/usr/bin/tailscale'
TARGET = 'http://127.0.0.1:5152'
CONFIRMATIONS = {'confirm-account':'Connect', 'enable-web':'Enable',
                 'disable-web':'Pause', 'sign-out':'Sign out'}


def hostname(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?',value):
        raise ValueError('fixed frame hostname required')
    return value


def https_origin(value):
    if not isinstance(value,str) or len(value)>253 or value!=value.lower():
        raise ValueError('private HTTPS hostname required')
    labels=value.rstrip('.').split('.')
    if len(labels)<4 or labels[-2:]!=['ts','net'] or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in labels):
        raise ValueError('private HTTPS hostname required')
    return 'https://'+'.'.join(labels)


def login_url(value):
    if not isinstance(value,str) or len(value)>512:return None
    try:parsed=urlsplit(value)
    except ValueError:return None
    if (parsed.scheme!='https' or parsed.netloc!='login.tailscale.com'
            or not re.fullmatch(r'/a/[A-Za-z0-9_-]{8,200}',parsed.path)
            or parsed.query or parsed.fragment):return None
    return value


def node_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value):
        raise ValueError('stable device identity required')
    return value


def validate_preferences(value, *, paused=None):
    if not isinstance(value,dict):raise ValueError('remote preferences unavailable')
    for key in ('ssh','accept-dns','accept-routes','shields-up'):
        if type(value.get(key)) is not bool:raise ValueError('explicit remote preferences required')
    if value['ssh'] or value['accept-dns'] or value['accept-routes']:
        raise ValueError('unexpected remote network privileges')
    exit_advertised=value.get('advertise-exit-node')
    if value.get('advertise-routes') not in (None,'',[]) or (exit_advertised is not None and exit_advertised is not False) or value.get('exit-node') not in (None,''):
        raise ValueError('routing and exit nodes are not remote uploads')
    if paused is not None and value['shields-up'] is not paused:
        raise ValueError('incoming access state mismatch')


def validate_serve(value, origin):
    host=urlsplit(origin).hostname
    if https_origin(host)!=origin:raise ValueError('exact remote origin required')
    if not isinstance(value,dict) or value.get('TCP')!={'443':{'HTTPS':True}}:
        raise ValueError('exact private HTTPS listener required')
    expected={host+':443':{'Handlers':{'/':{'Proxy':TARGET}}}}
    if value.get('Web')!=expected:raise ValueError('exact loopback uploader required')
    funnel=value.get('AllowFunnel',{})
    if funnel is None:funnel={}
    if not isinstance(funnel,dict) or any(type(v) is not bool or v for v in funnel.values()) or value.get('Services'):
        raise ValueError('public or additional services refused')


def confirmed_node(status, approved):
    if not isinstance(status,dict) or status.get('BackendState')!='Running':
        raise ValueError('device is not connected')
    own=status.get('Self')
    if not isinstance(own,dict) or node_id(own.get('ID'))!=node_id(approved):
        raise ValueError('owner must confirm the signed-in account')
    if own.get('Online') is not True:raise ValueError('device is not online')
    origin=https_origin(own.get('DNSName',''))
    if urlsplit(origin).hostname not in (status.get('CertDomains') or []):
        raise ValueError('enable private HTTPS in the owner account')
    return origin


def login_command(frame_hostname):
    return [CLI,'login','--hostname='+hostname(frame_hostname),'--accept-dns=false',
            '--accept-routes=false','--ssh=false','--shields-up=true','--qr=false','--timeout=9m']


def action_command(action, confirmation):
    if action not in CONFIRMATIONS or confirmation!=CONFIRMATIONS[action]:
        raise ValueError('owner confirmation required')
    if action=='enable-web':
        return [CLI,'serve','--bg','--https=443',TARGET]
    if action=='disable-web':
        return [CLI,'set','--shields-up=true','--ssh=false']
    if action=='sign-out':return [CLI,'logout']
    raise ValueError('account confirmation stores identity; it is not a CLI command')


def incoming_command(enabled):
    if type(enabled) is not bool:raise ValueError('explicit incoming state required')
    return [CLI,'set','--accept-dns=false','--accept-routes=false','--ssh=false',
            '--shields-up='+('false' if enabled else 'true')]


def addresses(status):
    own=status.get('Self') if isinstance(status,dict) else None
    if not isinstance(own,dict):return []
    result=[]
    values=own.get('TailscaleIPs')
    if not isinstance(values,list):return []
    for raw in values:
        try:value=ipaddress.ip_address(raw)
        except (ValueError,TypeError):continue
        network=ipaddress.ip_network('100.64.0.0/10' if value.version==4 else 'fd7a:115c:a1e0::/48')
        if value in network and str(value) not in result:result.append(str(value))
    return result

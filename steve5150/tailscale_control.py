"""Unprivileged fixed-action client; setup secrets are owner-response-only."""
import hashlib
import json
from pathlib import Path
import re
import socket
import stat
import struct
from urllib.parse import urlsplit

from .system_control import trusted_file
from .remote_support import parse_configuration

BROKER=Path('/usr/local/libexec/steve-tailnet/broker.py')
SOCKET=Path('/run/steve-tailnet-control/control.sock')
BROKER_SHA256='807dade44915ff4f90f85639686aa47337e906e63dc145e578fa9a662d99cd6c'
CONFIRMATIONS={'begin-login':'Sign in','cancel-login':'Cancel','confirm-account':'Connect',
               'enable-web':'Enable','disable-web':'Pause','sign-out':'Sign out'}
STATES={'unavailable','needs-sign-in','signing-in','disconnected','confirm-account',
        'https-setup-required','paused','connected','device-approval-required','pause-pending','web-unavailable'}


def trusted_broker():
    try:
        i=SOCKET.lstat()
        for p in SOCKET.parents:
            info=p.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:return False
        return (trusted_file(BROKER) and hashlib.sha256(BROKER.read_bytes()).hexdigest()==BROKER_SHA256
                and stat.S_ISSOCK(i.st_mode) and i.st_uid==0 and not i.st_mode&0o007)
    except OSError:return False


def exchange(payload,timeout=15):
    if not trusted_broker():raise ValueError('remote_control_not_installed')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout);connection.connect(str(SOCKET))
        _,uid,_=struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid!=0:raise ValueError('trusted_remote_peer_required')
        connection.sendall(json.dumps(payload).encode()+b'\n');value=bytearray()
        while b'\n' not in value:
            part=connection.recv(8193-len(value))
            if not part or len(value)+len(part)>8192:raise ValueError('bounded_remote_response_required')
            value.extend(part)
    return json.loads(value)


def safe_login_url(value):
    if not isinstance(value,str) or len(value)>512:return None
    try:p=urlsplit(value)
    except ValueError:return None
    if p.scheme=='https' and p.netloc=='login.tailscale.com' and re.fullmatch(r'/a/[A-Za-z0-9_-]{8,200}',p.path) and not p.query and not p.fragment:
        return value
    return None


def clean_status(value,owner=False):
    if not isinstance(value,dict) or value.get('ok') is not True or value.get('state') not in STATES:
        raise ValueError('invalid_remote_status')
    booleans=('installed','connected','approved','webEnabled','canConfirm','canEnable')
    if any(type(value.get(k)) is not bool for k in booleans):raise ValueError('invalid_remote_status')
    result={k:value[k] for k in booleans};result['state']=value['state'];result['url']=None
    if value.get('url') is not None:result['url']=parse_configuration({'version':1,'origin':value['url']})['ORIGIN']
    addresses=value.get('addresses')
    if not isinstance(addresses,list) or len(addresses)>8 or any(not isinstance(v,str) or len(v)>64 for v in addresses):raise ValueError('invalid_remote_addresses')
    result['addresses']=addresses;result['loginUrl']=None
    if owner:
        result['loginUrl']=safe_login_url(value.get('loginUrl'))
        ident=value.get('nodeId')
        if ident is not None:
            if not isinstance(ident,str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}',ident):raise ValueError('invalid_remote_identity')
            result['nodeId']=ident
        label=value.get('accountLabel')
        if isinstance(label,str) and 0<len(label)<=200 and not any(ord(c)<32 or ord(c)==127 for c in label):result['accountLabel']=label
    return result


def status(owner=False):
    if type(owner) is not bool:raise ValueError('explicit_owner_scope_required')
    try:return clean_status(exchange({'ownerStatus':True} if owner else {'probe':True},15 if owner else 1),owner)
    except (OSError,ValueError,TypeError,KeyError):
        return {'installed':False,'state':'unavailable','connected':False,'approved':False,
                'webEnabled':False,'url':None,'addresses':[],'canConfirm':False,'canEnable':False,'loginUrl':None}


def request_action(payload):
    if not isinstance(payload,dict):raise ValueError('invalid_remote_action')
    action=payload.get('action')
    if not isinstance(action,str) or action not in CONFIRMATIONS or payload.get('confirmation')!=CONFIRMATIONS[action]:raise ValueError('owner_confirmation_required')
    expected={'action','confirmation','nodeId'} if action=='confirm-account' else {'action','confirmation'}
    if set(payload)!=expected:raise ValueError('invalid_remote_action')
    if action=='confirm-account' and (not isinstance(payload['nodeId'],str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}',payload['nodeId'])):raise ValueError('invalid_remote_identity')
    try:
        value=exchange(payload,120)
        if not isinstance(value,dict) or value.get('ok') is not True:return {'ok':False,'error':'remote_action_unavailable'}
        return {'ok':True,'remoteAccess':clean_status(value,True)}
    except (OSError,ValueError,TypeError,KeyError):return {'ok':False,'error':'remote_action_unavailable'}

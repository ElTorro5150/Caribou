"""Fixed local root UI transport; no shell, URLs or caller-supplied arguments."""
import json,os,socket,stat
SOCKET='/run/steve-upload-wifi/control.sock'
def request(action):
    if os.geteuid()!=0 or action not in ('status','start','stop'):raise ValueError('fixed-root-ui-action-required')
    info=os.lstat(SOCKET)
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600:raise ValueError('private-upload-socket-required')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as peer:
        peer.settimeout(3);peer.connect(SOCKET);peer.sendall((action+'\n').encode());data=b''
        while b'\n' not in data:
            chunk=peer.recv(2049-len(data))
            if not chunk:raise ValueError('complete-upload-status-required')
            data+=chunk
            if len(data)>2048:raise ValueError('bounded-upload-status-required')
    result=json.loads(data)
    if not isinstance(result,dict) or result.get('state') not in ('idle','starting','active','stopping','stopped','needs-review','request-refused'):
        raise ValueError('fixed-upload-status-required')
    return result

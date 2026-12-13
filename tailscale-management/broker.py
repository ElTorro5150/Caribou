"""Credential-checked Unix RPC; fixed remote actions, no shell or auth bypass."""
import json
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from controller import Controller
from linux_io import LinuxIO,trusted_directory

SOCKET=Path('/run/steve-tailnet-control/control.sock')


def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('duplicate request field')
        result[key]=value
    return result


def handle(value,controller):
    if not isinstance(value,dict):raise ValueError('fixed request required')
    if set(value)=={'probe'} and value['probe'] is True:
        return {'ok':True,**controller.status()}
    if set(value)=={'ownerStatus'} and value['ownerStatus'] is True:
        return {'ok':True,**controller.status(owner=True)}
    with controller.io.operation():
        return {'ok':True,**controller.perform(value)}


def main():
    if os.geteuid()!=0:raise ValueError('root service required')
    trusted_directory(SOCKET.parent)
    if SOCKET.exists() or SOCKET.is_symlink():raise ValueError('existing control socket refused')
    io=LinuxIO();io.verify_code();controller=Controller(io)
    old=os.umask(0o117)
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        listener.bind(str(SOCKET));os.chown(SOCKET,0,1000);os.chmod(SOCKET,0o660)
    finally:os.umask(old)
    listener.listen(8)
    mutations=[]
    try:
        while True:
            connection,_=listener.accept()
            with connection:
                connection.settimeout(3)
                try:
                    _,uid,_=struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                    if uid not in (0,1000):raise ValueError('owner service required')
                    data=bytearray()
                    while b'\n' not in data:
                        part=connection.recv(4097-len(data))
                        if not part or len(data)+len(part)>4096:raise ValueError('bounded request required')
                        data.extend(part)
                    line,remaining=bytes(data).split(b'\n',1)
                    if remaining:raise ValueError('one request required')
                    value=json.loads(line,object_pairs_hook=unique)
                    if isinstance(value,dict) and 'action' in value:
                        now=time.monotonic();mutations[:]=[t for t in mutations if now-t<60]
                        if len(mutations)>=20 and value.get('action') not in ('disable-web','sign-out'):
                            raise ValueError('wait before another action')
                        mutations.append(now)
                    result=handle(value,controller)
                    encoded=json.dumps(result).encode()
                    if len(encoded)>8192:raise ValueError('bounded response required')
                except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
                    encoded=b'{"ok":false,"error":"remote_action_unavailable"}'
                try:connection.sendall(encoded+b'\n')
                except OSError:pass
    finally:
        listener.close()
        info=SOCKET.lstat()
        if stat.S_ISSOCK(info.st_mode) and info.st_uid==0:SOCKET.unlink()


if __name__=='__main__':main()

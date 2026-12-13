"""Fixed socket-activated broker entry; no command-line configuration or mutation."""
import ctypes,os,pwd,socket,stat,threading
from pathlib import Path
from broker_server import BrokerServer
from selected_session import ReadOnlyNetworkManager,SnapshotReader

CONTROL='/run/steve-portal-control.sock'
RUNTIME=Path('/run/steve-portal-broker')

def admit():
    user=pwd.getpwnam('steve-portal-broker')
    if os.getuid()!=user.pw_uid or user.pw_uid in (0,1000) or user.pw_gid==0 or user.pw_shell!='/usr/sbin/nologin' or user.pw_dir!='/nonexistent':
        raise ValueError('fixed-dedicated-broker-account-required')
    if os.getgid()!=user.pw_gid or set(os.getgroups())-{user.pw_gid}:raise ValueError('broker-extra-groups-refused')
    fields=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    if int(fields['CapEff'].strip(),16)!=1<<13:raise ValueError('broker-net-raw-only-required')
    if ctypes.CDLL(None,use_errno=True).prctl(39,0,0,0,0)!=1:raise ValueError('broker-no-new-privileges-required')
    browser=pwd.getpwnam('steve-portal')
    if browser.pw_uid in (0,1000,user.pw_uid) or browser.pw_gid==0 or browser.pw_shell!='/usr/sbin/nologin' or browser.pw_dir!='/nonexistent':raise ValueError('separate-browser-account-required')
    if set(os.getgrouplist(browser.pw_name,browser.pw_gid))!={browser.pw_gid}:raise ValueError('browser-extra-authority-refused')
    if os.environ.get('LISTEN_PID')!=str(os.getpid()) or os.environ.get('LISTEN_FDS')!='1' or os.environ.get('LISTEN_FDNAMES')!='control':
        raise ValueError('fixed-socket-activation-required')
    listener=socket.socket(fileno=3)
    if listener.family!=socket.AF_UNIX or listener.type!=socket.SOCK_STREAM or listener.getsockname()!=CONTROL or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN):
        raise ValueError('fixed-root-control-listener-required')
    info=Path(CONTROL).lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('private-root-controller-socket-required')
    return listener,browser.pw_uid

def main():
    listener,browser_uid=admit()
    server=BrokerServer(RUNTIME,SnapshotReader(ReadOnlyNetworkManager()),browser_uid=browser_uid)
    threading.stack_size(1024*1024)
    limiter=threading.BoundedSemaphore(4)
    def control(client):
        try:server.control(client)
        finally:limiter.release()
    try:
        while True:
            client,_=listener.accept()
            if not limiter.acquire(blocking=False):client.close();continue
            threading.Thread(target=control,args=(client,),daemon=True).start()
    finally:listener.close()

if __name__=='__main__':main()

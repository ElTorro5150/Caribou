#!/usr/bin/env python3
"""Consume one asleep-screen contact, then release normal touchscreen input."""
import argparse,fcntl,json,os,select,signal,socket,stat,struct,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,'/usr/local/libexec/steve-display-management')
import touch_wake
from display_control import atomic_json,boot_id,load_json

STATUS=Path('/run/steve-display-control/status.json')
PROTECTED=Path('/run/steve-wifi-display')
EVENT=struct.Struct('llHHi')
GRAB=0x40044590
BTN_TOUCH=330

def asleep(status,boot,now):
    return (isinstance(status,dict) and status.get('bootId')==boot
            and status.get('applied') is True and status.get('error') is None
            and status.get('screenAwake') is False
            and type(status.get('updatedAt')) is int and 0<=now-status['updatedAt']<=150
            and isinstance(status.get('touchWakeContext'),str)
            and len(status['touchWakeContext'])==64
            and all(c in '0123456789abcdef' for c in status['touchWakeContext']))

class Contact:
    """Wake only on BTN_TOUCH down; retain grab through the complete release."""
    def __init__(self):self.down=False;self.consuming=False;self.dropped=False
    def event(self,kind,code,value):
        wake=release=False
        if kind==0 and code==3:self.dropped=True;return wake,release
        if self.dropped:return wake,release
        if kind==1 and code==BTN_TOUCH:
            self.down=value!=0
            if self.down and not self.consuming:self.consuming=True;wake=True
        if kind==0 and code==0 and self.consuming and not self.down:
            self.consuming=False;release=True
        return wake,release

def pressed(fd):
    keys=bytearray(96)
    fcntl.ioctl(fd,0x80000000|(len(keys)<<16)|(ord('E')<<8)|0x18,keys,True)
    return bool(keys[BTN_TOUCH//8]&(1<<(BTN_TOUCH%8)))

def drain(fd):
    # Do not mistake this observer's queued awake-screen taps for a new touch.
    for _ in range(64):
        try:
            if not os.read(fd,EVENT.size*64):raise OSError('touch-controller-disconnected')
        except BlockingIOError:return
    raise OSError('touch-input-not-quiescent')

def device(orange_pi=False):
    matches=[]
    for p in Path('/sys/class/input').glob('event*'):
        try:
            name=(p/'device/name').read_text().strip()
            if orange_pi:
                if name != 'MultimediaLink Inc. SiS HID Touch Controller':continue
                if (p/'device/id/vendor').read_text().strip().lower()!='266e':continue
                if (p/'device/id/product').read_text().strip().lower() not in ('0102','0110'):continue
                matches.append(p)
            elif name=='gt9xxnew_ts':matches.append(p)
        except OSError:continue
    if len(matches)!=1:raise ValueError('unique-tested-touch-controller-required')
    p=matches[0];node=Path('/dev/input')/p.name;info=node.lstat()
    if not stat.S_ISCHR(info.st_mode) or os.major(info.st_rdev)!=13:raise ValueError('touch-character-device-required')
    fd=os.open(node,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        if os.fstat(fd).st_rdev!=info.st_rdev:raise ValueError('touch-device-changed')
        pressed(fd)
        return fd
    except BaseException:os.close(fd);raise

def apply_schedule():
    subprocess.run(['/usr/bin/systemctl','--no-block','start','steve-display-schedule.service'],
                   check=True,timeout=3,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

class Listener:
    def __init__(self,fd,boot):
        self.fd=fd;self.boot=boot;self.grabbed=False;self.contact=Contact();self.prepared_until=0
    def arm(self):
        if self.grabbed:return True
        if PROTECTED.exists() or pressed(self.fd):return False
        drain(self.fd)
        if pressed(self.fd):return False
        fcntl.ioctl(self.fd,GRAB,1)
        self.grabbed=True;self.contact=Contact()
        if pressed(self.fd):self.release();return False
        return True
    def release(self):
        if self.grabbed:fcntl.ioctl(self.fd,GRAB,0)
        self.grabbed=False;self.prepared_until=0;self.contact=Contact()
    def wake(self,status):
        if not asleep(status,self.boot,time.time()) or PROTECTED.exists():return
        start=time.monotonic()
        atomic_json(touch_wake.LEASE,{'bootId':self.boot,'context':status['touchWakeContext'],
                                     'start':start,'end':start+touch_wake.DURATION},mode=0o600)
        apply_schedule()
    def tick(self,status):
        value=load_json(touch_wake.LEASE)
        if isinstance(value,dict) and type(value.get('end')) in (int,float) and time.monotonic()>=value['end']:
            touch_wake.LEASE.unlink(missing_ok=True);apply_schedule()
        if PROTECTED.exists() or not asleep(status,self.boot,time.time()):
            if self.grabbed and not self.contact.consuming and time.monotonic()>=self.prepared_until:self.release()
        elif not self.grabbed:self.arm()
    def event(self,kind,code,value,status):
        if not self.grabbed:return
        wake,release=self.contact.event(kind,code,value)
        if self.contact.dropped and kind==0 and code==0:
            self.contact.down=pressed(self.fd);self.contact.dropped=False
            if not self.contact.down:release=True
        if wake:self.wake(status)
        if release:self.release()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--orange-pi-4-pro',action='store_true')
    options=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('root-service-required')
    info=touch_wake.DIRECTORY.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o700:raise ValueError('private-root-runtime-required')
    fd=device(options.orange_pi_4_pro);listener=Listener(fd,boot_id());buffer=b''
    try:
        touch_wake.SOCKET.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
            server.bind(str(touch_wake.SOCKET));os.chmod(touch_wake.SOCKET,0o600);server.listen(2)
            while True:
                status=load_json(STATUS)
                listener.tick(status)
                ready,_,_=select.select([fd,server],[],[],0.1)
                if server in ready:
                    with server.accept()[0] as client:
                        client.settimeout(0.2)
                        uid=struct.unpack('3i',client.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
                        request=b''
                        while uid==0 and b'\n' not in request and len(request)<64:
                            chunk=client.recv(64-len(request))
                            if not chunk:break
                            request+=chunk
                        if uid==0 and request==b'prepare-sleep\n':
                            armed=listener.arm()
                            if armed:listener.prepared_until=time.monotonic()+2
                            client.sendall(b'ready\n' if armed else b'unavailable\n')
                if fd in ready:
                    chunk=os.read(fd,EVENT.size*64)
                    if not chunk:raise OSError('touch-controller-disconnected')
                    buffer+=chunk
                    while len(buffer)>=EVENT.size:
                        _,_,kind,code,value=EVENT.unpack(buffer[:EVENT.size]);buffer=buffer[EVENT.size:]
                        listener.event(kind,code,value,load_json(STATUS))
    finally:
        listener.release();os.close(fd);touch_wake.SOCKET.unlink(missing_ok=True)

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(SystemExit(0)))
    try:main()
    except Exception:
        print('Touch wake unavailable; normal display schedule retained',file=sys.stderr)
        raise SystemExit(1) from None

"""Drop a trusted display bootstrap to its dedicated role before X protocol.

The X server needs only DAC override for its explicitly mounted device nodes and
TTY configuration for its private VT. It gets no root UID, groups, network/admin,
ptrace, mount, module, setuid or setgid authority while parsing client requests.
"""
import ctypes,errno,os,pwd
from pathlib import Path

DISPLAY_CAPS=(1<<1)|(1<<26)

def drop_display_role():
    if os.getuid()!=0 or os.geteuid()!=0:raise ValueError('trusted-root-display-bootstrap-required')
    user=pwd.getpwnam('steve-portal-display');browser=pwd.getpwnam('steve-portal')
    if user.pw_uid in (0,1000,browser.pw_uid) or user.pw_gid==0 or user.pw_shell!='/usr/sbin/nologin' or user.pw_dir!='/nonexistent':
        raise ValueError('separate-locked-display-role-required')
    library=ctypes.CDLL(None,use_errno=True)
    def prctl(*args):
        if library.prctl(*args)==-1:raise OSError(ctypes.get_errno(),'display-capability-transition-refused')
    if library.prctl(39,0,0,0,0)!=1:raise ValueError('display-no-new-privileges-required')
    for number in range(64):
        if DISPLAY_CAPS&(1<<number):continue
        if library.prctl(24,number,0,0,0)==-1 and ctypes.get_errno()!=errno.EINVAL:
            raise OSError(ctypes.get_errno(),'display-bounding-set-drop-refused')
    prctl(8,1,0,0,0) # PR_SET_KEEPCAPS; only for the following UID transition.
    os.setgroups([]);os.setresgid(user.pw_gid,user.pw_gid,user.pw_gid)
    os.setresuid(user.pw_uid,user.pw_uid,user.pw_uid)
    class Header(ctypes.Structure):_fields_=[('version',ctypes.c_uint32),('pid',ctypes.c_int)]
    class Data(ctypes.Structure):_fields_=[('effective',ctypes.c_uint32),('permitted',ctypes.c_uint32),('inheritable',ctypes.c_uint32)]
    header=Header(0x20080522,0);data=(Data*2)()
    data[0]=Data(DISPLAY_CAPS,DISPLAY_CAPS,DISPLAY_CAPS)
    if library.capset(ctypes.byref(header),ctypes.byref(data))==-1:raise OSError(ctypes.get_errno(),'display-final-capability-set-refused')
    for number in (1,26):prctl(47,2,number,0,0) # PR_CAP_AMBIENT_RAISE
    prctl(8,0,0,0,0)
    fields=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    if any(int(fields[name].strip(),16)!=DISPLAY_CAPS for name in ('CapEff','CapPrm','CapInh','CapBnd','CapAmb')):
        raise ValueError('display-capability-drop-not-effective')
    if os.getuid()!=user.pw_uid or os.geteuid()!=user.pw_uid or os.getgroups() or library.prctl(39,0,0,0,0)!=1:
        raise ValueError('display-final-role-not-isolated')
    return user

def main():
    drop_display_role()
    os.execve('/usr/lib/xorg/Xorg',['/usr/lib/xorg/Xorg',':152','vt8','-nolisten','tcp',
        '-auth','/run/xauth','-config','xorg-portal.conf','-noreset','-verbose','9'],
        {'PATH':'/usr/bin:/bin','HOME':'/tmp','XDG_DATA_HOME':'/tmp/data','XDG_CONFIG_HOME':'/tmp/config'})

if __name__=='__main__':main()

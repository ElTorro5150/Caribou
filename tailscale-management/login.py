"""Bounded owner-started provider flow. Provider output remains root-private."""
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from linux_io import LinuxIO,read
from policy import login_command


def main():
    if os.geteuid()!=0:raise ValueError('owner login service required')
    io=LinuxIO();io.verify_code()
    if not io.login_pending():raise ValueError('fresh owner login request required')
    name=read(Path('/etc/hostname'),0o644,256).decode().strip()
    target=io.state/'provider-login.log'
    if target.exists():read(target,0o600,1024*1024)
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as out:
        os.fchmod(out.fileno(),0o600)
        result=subprocess.run(login_command(name),stdout=out,stderr=subprocess.STDOUT,timeout=550)
        out.flush();os.fsync(out.fileno())
    return result.returncode


if __name__=='__main__':raise SystemExit(main())

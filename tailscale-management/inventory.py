"""Public-only image inputs. No owner account or device state is ever an input."""
import hashlib
import json
from pathlib import Path

LIB='usr/local/libexec/steve-tailnet/'
PYTHON=('policy.py','controller.py','linux_io.py','broker.py','login.py')
UNITS=('steve-tailnet-control.service','steve-tailnet-login.service','steve5150-tailnet.service')


def source_map():
    files={LIB+n:'tailscale-management/'+n for n in PYTHON}
    files.update({'etc/systemd/system/'+n:'tailscale-management/'+n for n in UNITS})
    files.update({'etc/systemd/system/tailscaled.service.d/'+n:'tailscale-management/'+n for n in ('90-steve-userspace.conf','95-steve-readiness.conf')})
    files['srv/frameos/steve5150/app/steve5150/tailnet_wsgi.py']='steve5150/tailnet_wsgi.py'
    files['srv/frameos/steve5150/app/steve5150/remote_support.py']='steve5150/remote_support.py'
    return files


def dependencies():
    files=source_map()
    names=('srv/frameos/steve5150/app/steve5150/tailnet_wsgi.py',
           'srv/frameos/steve5150/app/steve5150/remote_support.py',
           'etc/systemd/system/steve5150-tailnet.service',
           'etc/systemd/system/tailscaled.service.d/90-steve-userspace.conf',
           'etc/systemd/system/steve-tailnet-login.service')
    return {n:files[n] for n in names}


def payload(source):
    source=Path(source);result={n:(source/p).read_bytes() for n,p in source_map().items()}
    value={'schema':1,'files':{n:hashlib.sha256(result[LIB+n]).hexdigest() for n in PYTHON},
           'dependencies':{'/'+n:hashlib.sha256((source/p).read_bytes()).hexdigest() for n,p in dependencies().items()}}
    result[LIB+'inventory.json']=(json.dumps(value,sort_keys=True)+'\n').encode()
    return result

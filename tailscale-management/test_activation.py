"""Verify startup and shutdown edges without starting any host services."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE=Path(__file__).resolve().parents[1]


@unittest.skipUnless(hasattr(os,'geteuid') and os.geteuid()==0 and shutil.which('systemd-analyze'),'Linux root graph check')
class ActivationTests(unittest.TestCase):
    def graph(self,broken=False):
        with tempfile.TemporaryDirectory(prefix='steve-tailnet-graph-',dir='/run') as temporary:
            root=Path(temporary);units=root/'etc/systemd/system';units.mkdir(parents=True)
            (root/'usr/bin').mkdir(parents=True);shutil.copyfile('/usr/bin/true',root/'usr/bin/true');(root/'usr/bin/true').chmod(0o755)
            targets={'sysinit.target':'','shutdown.target':'','local-fs.target':'','network.target':'','network-online.target':'','network-pre.target':'',
                'sockets.target':'Before=basic.target\n','paths.target':'Before=basic.target\n',
                'basic.target':'After=sysinit.target sockets.target paths.target\nRequires=sockets.target paths.target\n',
                'multi-user.target':'After=basic.target\nWants=basic.target steve-firstboot.service frameos.service steve-tailnet-control.service tailscaled.service steve5150-tailnet.service steve-tailnet-login.service\n'}
            for name,edges in targets.items():(units/name).write_text('[Unit]\nDefaultDependencies=no\n'+edges)
            for name in ('NetworkManager.service','systemd-resolved.service','systemd-udev-settle.service'):
                (units/name).write_text('[Service]\nType=oneshot\nExecStart=/usr/bin/true\n')
            (units/'frameos.service').write_text('[Unit]\nRequires=steve-firstboot.service steve-backup-recover.service\nAfter=steve-firstboot.service steve-backup-recover.service'+(' steve5150-tailnet.service' if broken else '')+'\n[Service]\nExecStart=/usr/bin/true\n')
            (units/'tailscaled.service').write_text('[Unit]\nAfter=network-pre.target NetworkManager.service systemd-resolved.service\nWants=network-pre.target\n[Service]\nType=notify\nExecStart=/usr/bin/true\n')
            actual={'steve-firstboot.service':'image/steve-firstboot.service',
                'steve-backup-recover.service':'backup-management/steve-backup-recover.service',
                'steve-backup-post.service':'backup-management/steve-backup-post.service',
                'steve5150-app.service':'deploy/steve5150/steve5150-app.service',
                'steve5150-caddy.service':'deploy/steve5150/steve5150-caddy.service'}
            actual.update({name:'tailscale-management/'+name for name in ('steve-tailnet-control.service','steve-tailnet-login.service','steve5150-tailnet.service')})
            for name,source in actual.items():
                data=(SOURCE/source).read_text(encoding='utf-8')
                data=re.sub(r'(?m)^(Exec\w+)=.+$',r'\1=/usr/bin/true',data)
                (units/name).write_text(data)
            drop=units/'tailscaled.service.d';drop.mkdir()
            (drop/'95-steve-readiness.conf').write_bytes((SOURCE/'tailscale-management/95-steve-readiness.conf').read_bytes())
            return subprocess.run(['systemd-analyze','--root='+str(root),'verify','multi-user.target'],capture_output=True,text=True,timeout=30)

    def test_owner_controls_and_reconnect_have_no_startup_cycle(self):
        result=self.graph();text=result.stdout+result.stderr
        self.assertEqual(result.returncode,0,text)
        for marker in ('ordering cycle','cyclic ordering','deleted to break'):self.assertNotIn(marker,text.lower())
    def test_graph_rejects_remote_before_frameos_restore_cycle(self):
        result=self.graph(broken=True)
        self.assertIn('ordering cycle',(result.stdout+result.stderr).lower())


if __name__=='__main__':unittest.main()

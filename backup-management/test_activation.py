"""Verify the real backup unit edges without activating any host service."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from inventory import GUARDS, UNITS

SOURCE=Path(__file__).resolve().parents[1]

@unittest.skipUnless(hasattr(os,"geteuid") and os.geteuid()==0 and shutil.which("systemd-analyze"),"Linux root graph review")
class ActivationTests(unittest.TestCase):
    def test_exact_units_keep_late_watchers_and_restore_before_authentication(self):
        with tempfile.TemporaryDirectory(prefix="backup-graph-") as temporary:
            root=Path(temporary);units=root/"etc/systemd/system";units.mkdir(parents=True)
            (root/"usr/bin").mkdir(parents=True);shutil.copyfile("/usr/bin/true",root/"usr/bin/true")
            (root/"usr/bin/true").chmod(0o755)
            targets={"sysinit.target":"", "shutdown.target":"", "local-fs.target":"",
                "sockets.target":"Before=basic.target\n", "paths.target":"Before=basic.target\n",
                "timers.target":"Before=basic.target\n",
                "basic.target":"After=sysinit.target sockets.target paths.target timers.target\nRequires=sockets.target paths.target timers.target\n",
                "multi-user.target":"After=basic.target\nWants=basic.target "+" ".join(UNITS+GUARDS+("steve5150-app.service",))+"\n"}
            for name,edges in targets.items():(units/name).write_text("[Unit]\nDefaultDependencies=no\n"+edges)
            services=set(GUARDS)|{"steve5150-app.service","steve-firstboot.service","systemd-udev-settle.service"}
            for name in services:
                if name.endswith(".path"):
                    body="[Unit]\nDefaultDependencies=no\nAfter=steve-firstboot.service\nBefore=shutdown.target\nConflicts=shutdown.target\n[Path]\nPathChanged=/run/synthetic\nUnit=steve-display-schedule.service\n"
                elif name.endswith(".timer"):
                    body="[Unit]\nDefaultDependencies=no\nAfter=steve-firstboot.service\nBefore=shutdown.target\nConflicts=shutdown.target\n[Timer]\nOnActiveSec=1h\nUnit=steve-display-schedule.service\n"
                else:body="[Service]\nType=oneshot\nExecStart=/usr/bin/true\n"
                (units/name).write_text(body)
            for name in UNITS:
                data=(SOURCE/"backup-management"/name).read_text(encoding="utf-8")
                if name.endswith(".path") or name.endswith(".timer"):
                    for guard in ("DefaultDependencies=no","Before=shutdown.target","Conflicts=shutdown.target"):
                        self.assertIn(guard,data)
                data=re.sub(r"(?m)^(Exec\w+)=.+$",r"\1=/usr/bin/true",data)
                (units/name).write_text(data)
            for name in GUARDS+("steve5150-app.service",):
                drop=units/(name+".d");drop.mkdir()
                source="uploader-recovery-guard.conf" if name=="steve5150-app.service" else "recovery-guard.conf"
                (drop/"backup.conf").write_bytes((SOURCE/"backup-management"/source).read_bytes())
            result=subprocess.run(["systemd-analyze","--root="+str(root),"verify","multi-user.target"],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertNotIn("ordering cycle",(result.stdout+result.stderr).lower())

if __name__=="__main__":unittest.main()

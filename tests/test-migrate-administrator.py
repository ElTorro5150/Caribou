"""Disposable synthetic tests. On Linux run as root inside the build VM."""
from pathlib import Path
import os
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
m = runpy.run_path(str(PROFILE / "migrate-administrator.py"))
execute = m["execute"]
Refused = m["Refused"]


def tree(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mode,
            p.stat().st_uid, p.stat().st_gid) for p in root.rglob("*") if p.is_file()}


class Migration(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name).resolve()
        self.root = base / "offline"
        self.journal = base / "private"
        fixture = {
            "etc/passwd": "root:x:0:0::/root:/bin/bash\nsteve:x:1204:1240::/home/steve:/bin/bash\n"
                          "steve-portal:x:999:989::/run/steveos-portal/home:/usr/sbin/nologin\n",
            "etc/shadow": "root:!:20000:0:99999:7:::\nsteve:!fake-test-hash:20100:0:99999:7:::\n",
            "etc/group": "steve:x:1240:\nsudo:x:27:other,steve\nvideo:x:44:steve,steve-portal\n",
            "etc/gshadow": "steve:!::\nsudo:!:steve:other,steve\nvideo:!::steve,steve-portal\n",
            "etc/subuid": "steve:100000:65536\nsteve:200000:65536\n",
            "etc/subgid": "steve:100000:65536\n",
            m["SSH_RULE"]: "PermitRootLogin no\nAllowUsers steve\n",
            "etc/systemd/system/steveos-frameos-smoke.service": "[Service]\nUser=steve\nGroup=steve\n",
            "etc/systemd/system/steve-system-control.socket": "[Socket]\nSocketGroup=steve\n",
            "home/steve/.ssh/authorized_keys": "fixture-owner\n",
            "etc/ssh/fixture-host-key": "fixture-host\n",
            "var/lib/caribou-matter/fixture": "fixture-pairing\n",
            "var/lib/steveos-caddy/fixture": "fixture-https\n",
            "var/lib/steveos-ssmp/fixture": "fixture-registration\n",
        }
        for key, action in m["POWER"].items():
            fixture[key] = f"steve ALL=(root) NOPASSWD: /usr/bin/systemctl {action}\n"
        for key, pairs in m["SCRIPTS"].items():
            fixture[key] = "\n".join(old.decode() for old, _ in pairs) + "\n"
        fixture["usr/local/libexec/steveos-restore-ssh-identity.py"] += (
            'AUTHORIZED = "home/steve/.ssh/authorized_keys"\n')
        for name, value in fixture.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value.encode())
            if os.name == "posix":
                if name.startswith("home/steve/"):
                    os.chown(path, 1204, 1240)
                if name in ("etc/shadow", "etc/gshadow"):
                    os.chown(path, 0, 42)
                    path.chmod(0o640)
                elif name in m["POWER"]:
                    path.chmod(0o440)
        if os.name == "posix":
            for rel in ("home/steve", "home/steve/.ssh"):
                os.chown(self.root / rel, 1204, 1240)

    def action(self, name):
        return execute(name, self.root, self.journal)

    def test_apply_then_rollback(self):
        original = tree(self.root)
        key = "home/steve/.ssh/authorized_keys"
        key_inode = (self.root / key).stat().st_ino
        self.action("check")
        self.assertFalse(self.journal.exists())
        self.assertEqual(tree(self.root), original)
        self.action("apply")
        self.action("verify")
        after = tree(self.root)
        self.assertIn(b"admin:x:1204:1240::/home/admin:/bin/bash\n", after["etc/passwd"][0])
        self.assertIn(b"steve-portal:x:999:989:", after["etc/passwd"][0])
        for name in ("etc/group", "etc/gshadow", "etc/shadow", "etc/subuid", "etc/subgid"):
            self.assertEqual(after[name][0], original[name][0].replace(b"steve", b"admin")
                             .replace(b"admin-portal", b"steve-portal"))
        new_key = key.replace("steve", "admin")
        self.assertEqual(after[new_key], original[key])
        self.assertEqual((self.root / new_key).stat().st_ino, key_inode)
        self.assertNotIn(key, after)
        for name in original:
            if name.startswith("var/") or "fixture-host" in name:
                self.assertEqual(after[name], original[name])
            if name != key:
                self.assertEqual(after[name][1:], original[name][1:])
        identity = after["usr/local/libexec/steveos-restore-ssh-identity.py"][0]
        self.assertIn(b'AUTHORIZED = "home/steve/.ssh/authorized_keys"', identity)
        self.assertIn(b'authorized = owner_ssh / "authorized_keys"', identity)
        self.assertIn(b"AllowUsers admin\n", after[m["SSH_RULE"]][0])
        for name in (*m["POWER"], *m["UNITS"], *m["SCRIPTS"]):
            if name in after:
                self.assertIn(b"admin", after[name][0])
        self.assertRaises(Refused, self.action, "apply")
        self.action("rollback")
        self.assertEqual(tree(self.root), original)
        self.action("rollback")
        self.assertEqual(tree(self.root), original)

    def test_conflicts_fail_before_change(self):
        for name, row in (
            ("etc/passwd", b"admin:x:3000:3000::/home/admin:/bin/bash\n"),
            ("etc/passwd", b"other:x:1204:3000::/home/other:/bin/bash\n"),
            ("etc/passwd", b"other:x:3000:3000::/home/admin:/bin/bash\n"),
            ("etc/group", b"admin:x:77:\n"),
            ("etc/group", b"other:x:1240:\n"),
            ("etc/gshadow", b"audio:!::admin\n"),
            ("etc/shadow", b"admin:!:20100:0:99999:7:::\n"),
            ("etc/subuid", b"admin:100000:65536\n"),
        ):
            with self.subTest(name=name, row=row):
                path = self.root / name
                old = path.read_bytes()
                path.write_bytes(old + row)
                before = tree(self.root)
                self.assertRaises(Refused, self.action, "apply")
                self.assertFalse(self.journal.exists())
                self.assertEqual(tree(self.root), before)
                path.write_bytes(old)
        (self.root / "home/admin").mkdir()
        self.assertRaises(Refused, self.action, "apply")
        self.assertFalse(self.journal.exists())

    def test_unsafe_destinations_and_aliased_files(self):
        self.assertRaises(Refused, execute, "apply", self.root, self.root / "checkpoint")
        self.journal.mkdir()
        self.assertRaises(Refused, self.action, "apply")
        self.journal.rmdir()
        (self.root / "alias").hardlink_to(self.root / "etc/passwd")
        self.assertRaises(Refused, self.action, "apply")
        self.assertFalse(self.journal.exists())

    def test_reject_changed_launcher_and_ssh_rules(self):
        for name, detail in ((m["SSH_RULE"], b"AllowUsers outsider\n"),
                             ("usr/local/libexec/steveos-owner-setup", b"/usr/bin/passwd steve\n")):
            path = self.root / name
            old = path.read_bytes()
            path.write_bytes(old + detail)
            self.assertRaises(Refused, self.action, "apply")
            self.assertFalse(self.journal.exists())
            path.write_bytes(old)

    def test_foreign_sudo_policy(self):
        (self.root / "etc/sudoers.d/maintenance").write_bytes(b"# active fixture\n")
        self.assertRaises(Refused, self.action, "apply")
        self.assertFalse(self.journal.exists())

    def test_drift_refused_before_rollback(self):
        self.action("apply")
        (self.root / "etc/shadow").write_bytes(b"changed\n")
        snapshot = tree(self.root)
        self.assertRaises(Refused, self.action, "verify")
        self.assertRaises(Refused, self.action, "rollback")
        self.assertEqual(tree(self.root), snapshot)

    def test_corrupt_checkpoint(self):
        self.action("apply")
        with (self.journal / "snapshot").open("ab") as f:
            f.write(b"x")
        snapshot = tree(self.root)
        self.assertRaises(Refused, self.action, "rollback")
        self.assertEqual(tree(self.root), snapshot)

    def test_write_failure_restores_everything(self):
        original = tree(self.root)
        rename = os.replace
        def fail(src, dst):
            if Path(dst) == self.root / "etc/shadow":
                raise OSError("injected write failure")
            rename(src, dst)
        with patch.object(os, "replace", fail):
            self.assertRaises(OSError, self.action, "apply")
        self.assertEqual(tree(self.root), original)
        self.action("rollback")
        self.assertEqual(tree(self.root), original)

    def test_resume_rollback_after_interruption(self):
        original = tree(self.root)
        identity, changes = m["prepare"](self.root)
        m["checkpoint"](self.root, self.journal, identity, changes)
        (self.root / "home/steve").rename(self.root / "home/admin")
        for name, (_, data, attrs) in list(changes.items())[:5]:
            m["replace"](self.root / name, data, attrs)
        self.action("rollback")
        self.assertEqual(tree(self.root), original)

    def test_cli_refuses_unmounted_destination(self):
        with patch.object(sys, "argv", ["migrate", "apply", str(self.root), str(self.journal)]):
            self.assertRaises(Refused, m["main"])
        self.assertFalse(self.journal.exists())


if __name__ == "__main__":
    unittest.main()

"""Offline 2.2 Beta 1 runtime checks. Inputs, accounts and SSH material are synthetic."""
import io
import os
import runpy
import stat
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[2]
PROFILE = SOURCE / "image/orange-pi-4-pro"


def load(script):
    # Windows hosts lack Linux-specific modules. Never call real login, chpasswd or NSS.
    with patch.dict(sys.modules, {"pwd": Mock(), "fcntl": Mock()}), patch.object(sys, "path", sys.path.copy()):
        return runpy.run_path(str(PROFILE / script))


class RuntimeAccount(unittest.TestCase):
    def test_setup_targets_only_admin(self):
        change = load("steveos-owner-touch.py")["set_password"]
        command = Mock(return_value=SimpleNamespace(returncode=0))
        for value, other in [("", ""), ("first", "second"), ("a\nb", "a\nb")]:
            self.assertFalse(change(value, other, run=command))
        command.assert_not_called()
        self.assertTrue(change("example", "example", run=command))
        self.assertEqual(command.call_args.args[0], ["/usr/sbin/chpasswd"])
        self.assertEqual(command.call_args.kwargs["input"], b"admin:example\n")

    def test_terminal_uses_pam(self):
        login = load("caribou-terminal.py")["open_login"]
        fake_os = Mock()
        fake_os.ttyname.return_value = "/dev/tty8"
        ctl = Mock(side_effect=["active", "inactive", "", "inactive"])
        absent = Mock()
        absent.exists.return_value = False
        active = Mock()
        active.read_text.return_value = "tty1"
        with patch.dict(login.__globals__, os=fake_os, time=Mock(), OWNER=Mock(), FIRST_RUN=absent,
                        PORTAL=absent, ACTIVE=active, CLAIM=Mock(), ctl=ctl, activate=Mock(),
                        Path=Mock(return_value=absent)):
            login()
        fake_os.execv.assert_called_once_with("/bin/login", ["login", "admin"])
        self.assertIn(b"Sign in as admin", fake_os.write.call_args.args[1])

    def test_units_and_helpers(self):
        for unit in [SOURCE / "matter/caribou-matter.service", PROFILE / "caribou-calendar-sync.service",
                     PROFILE / "caribou-startup-splash.service", PROFILE / "steveos-weather.service",
                     PROFILE / "steveos-weather-refresh.service"]:
            lines = unit.read_text().splitlines()
            self.assertIn("User=admin", lines)
            self.assertNotIn("User=steve", lines)
            if unit.name != "caribou-startup-splash.service":
                self.assertIn("Group=admin", lines)
        for name in ("steveos-first-run.py", "steveos-menu-power.py"):
            data = (PROFILE / name).read_text(encoding="utf-8")
            self.assertEqual(data.count('"--reuid=admin", "--regid=admin", "--clear-groups"'), 2)
        for name in ("steveos-first-run.py", "restore-data-profile.py", "caribou-restore-backup.py",
                     "restore-ssh-identity.py", "export-caribou-identity.py"):
            data = (PROFILE / name).read_text(encoding="utf-8")
            self.assertIn('pwd.getpwnam("admin")', data)
            self.assertNotIn('pwd.getpwnam("steve")', data)


class IdentityMapping(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.key = self.root / "home/admin/.ssh/authorized_keys"
        self.key.parent.mkdir(parents=True)
        self.key.write_bytes(b"fixture\n")
        self.identity = load("restore-ssh-identity.py")
        self.legacy = "home/steve/.ssh/authorized_keys"

    def fake_stat(self, path):
        uid, mode = 1729, stat.S_IFDIR | 0o700
        if path == self.root / "home":
            uid = 0
        elif path == self.key:
            mode = stat.S_IFREG | 0o600
        return SimpleNamespace(st_mode=mode, st_uid=uid, st_nlink=1)

    def test_private_destination_and_unchanged_wire_name(self):
        self.assertEqual(self.identity["AUTHORIZED"], self.legacy)
        self.assertIn(self.legacy, self.identity["MEMBERS"])
        self.assertNotIn("home/admin/.ssh/authorized_keys", self.identity["MEMBERS"])
        with patch.object(Path, "lstat", autospec=True, side_effect=self.fake_stat):
            target = self.identity["owner_authorized"](self.root, 1729, 1729, create=True)
            self.assertEqual(target, self.key)
            with self.assertRaises(ValueError):
                self.identity["owner_authorized"](self.root, 1770, 1770)

    def test_reject_links_without_following(self):
        for unsafe in [self.key, *list(self.key.parents)[:3]]:
            def info(path):
                result = self.fake_stat(path)
                if path == unsafe:
                    result.st_mode = stat.S_IFLNK | 0o777
                return result
            with patch.object(Path, "lstat", autospec=True, side_effect=info), self.assertRaises(ValueError):
                self.identity["owner_authorized"](self.root, 1729, 1729, create=True)

    def test_restore_legacy_bundle_preserves_and_deduplicates(self):
        source = self.root / "legacy.tar"
        keys = {"ssh_host_ed25519_key": b"ssh-ed25519", "ssh_host_rsa_key": b"ssh-rsa",
                "ssh_host_ecdsa_key": b"ecdsa-sha2-fixture"}
        with tarfile.open(source, "w") as bundle:
            for name in self.identity["MEMBERS"]:
                if name == self.legacy:
                    payload = b"fixture\nadded\nadded\n"
                elif name.endswith(".pub"):
                    payload = keys[Path(name).stem] + b" dummy"
                else:
                    payload = b"fixture"
                entry = tarfile.TarInfo(name)
                entry.size = len(payload)
                bundle.addfile(entry, io.BytesIO(payload))
        def synthetic_keys(root, uid, gid, *, create):
            with patch.object(Path, "lstat", autospec=True, side_effect=self.fake_stat):
                return self.identity["owner_authorized"](root, uid, gid, create=create)
        def derive(argv, timeout):
            return keys[Path(argv[-1]).name] + b" dummy"
        archive_stat = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=0, st_size=source.stat().st_size)
        fake_os = SimpleNamespace(fdopen=os.fdopen, open=os.open, O_NOFOLLOW=0, O_RDONLY=os.O_RDONLY,
                                  fstat=lambda _: archive_stat)
        restore = self.identity["restore"]
        write = Mock()
        with patch.dict(restore.__globals__, os=fake_os, subprocess=SimpleNamespace(check_output=derive),
                        owner_authorized=synthetic_keys, trusted_directory=Mock(), atomic_write=write, print=Mock()):
            self.assertTrue(restore(source, self.root, 1729, 1750))
        write.assert_any_call(self.key, b"fixture\nadded\n", 0o600, 1729, 1750)
        self.assertNotIn(self.root / self.legacy, [call.args[0] for call in write.call_args_list])
        self.assertFalse(source.exists())

    def test_export_maps_new_home_to_original_member(self):
        archive = load("export-caribou-identity.py")["archive"]
        user = SimpleNamespace(pw_uid=1729, pw_gid=1729)
        accounts = {"admin": user, "caddy": SimpleNamespace(pw_uid=88)}
        sources = {"restore-ssh-identity.py": self.identity,
                   "caribou-identity-enrollment.py": {"ENROLLMENT": self.identity["ENROLLMENT"],
                                                        "export_enrollments": lambda _: b"fixture"}}
        fake_runner = SimpleNamespace(run_path=lambda path: sources[Path(path).name])
        read = Mock(side_effect=lambda path, _: b"owner" if path == self.key else b"fixture")
        dest = self.root / "fixture.tar"
        with patch.object(Path, "lstat", autospec=True, side_effect=self.fake_stat), patch.dict(
                archive.__globals__, read_private=read, runpy=fake_runner, pwd=SimpleNamespace(getpwnam=accounts.__getitem__)):
            self.assertEqual(archive(self.root, dest), user)
        with tarfile.open(dest) as saved:
            self.assertEqual(saved.extractfile(self.legacy).read(), b"owner")
            self.assertNotIn("home/admin/.ssh/authorized_keys", saved.getnames())
        self.assertFalse((self.root / "home/steve").exists())


if __name__ == "__main__":
    unittest.main()

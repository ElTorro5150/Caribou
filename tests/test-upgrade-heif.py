"""Offline transaction tests with both real, reviewed ARM64 decoder bundles."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import runpy
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
change = runpy.run_path(str(SOURCE / "image/orange-pi-4-pro/upgrade-heif.py"))["change"]
MODULE = change.__globals__
PRIOR = os.environ.get("CARIBOU_BETA3_HEIF_ZIP")
PATCHED = SOURCE / "Inputs/CaribouHeifArm64/bundle.zip"


def simulate_exchange(current, stage):
    # Windows has no renameat2. Only emulate its final state in a sandbox.
    temp = current.parent / "swap-test"
    current.rename(temp)
    stage.rename(current)
    temp.rename(stage)


class TestUpgrade(unittest.TestCase):
    def setUp(self):
        if not PRIOR:
            self.skipTest("Supply --prior or CARIBOU_BETA3_HEIF_ZIP for the exact rollback ZIP")
        work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = work / "root"
        self.tools = self.root / MODULE["TOOLS"]
        self.current = self.tools / MODULE["BUNDLE"]
        self.stage = self.tools / MODULE["STAGE"]
        self.wrapper = self.tools / MODULE["LAUNCHER"]
        self.marker = self.root / "etc/steveos/build-version"
        self.marker.parent.mkdir(parents=True)
        self.marker.write_bytes(MODULE["BUILD"])
        self.tools.mkdir(parents=True)
        self.wrapper.write_bytes((SOURCE / "admin/heif-converter/heif-convert").read_bytes().replace(
            b"\r\n", b"\n"))
        self.wrapper.chmod(0o755)
        self.old, self.new = MODULE["load_inputs"](self.root, Path(PRIOR), PATCHED)
        for name, data in self.old.items():
            path = self.current / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(MODULE["file_mode"](name))
        if sys.platform != "linux":
            self.enterContext(patch.dict(MODULE, exchange=simulate_exchange,
                                         sync_directory=lambda path: None))
        if sys.platform != "linux" or os.geteuid() != 0:
            self.enterContext(patch.dict(MODULE, permissions=lambda info, mode: None))

    def run_step(self, action="upgrade", prior=None, patched=None):
        change(self.root, prior or Path(PRIOR), patched or PATCHED, action)

    def assert_installed(self, expected):
        self.assertEqual({p.relative_to(self.current).as_posix(): p.read_bytes()
                          for p in self.current.rglob("*") if p.is_file()}, expected)
        self.assertEqual(sha256(self.wrapper.read_bytes()).hexdigest(),
                         MODULE["POLICY"]["WRAPPER_SHA256"])
        self.assertEqual(set(self.tools.iterdir()), {self.current, self.wrapper})

    def test_fresh_install_exact_bytes_and_rejects_in_place_upgrade(self):
        # Assemble the clean installer's siblings as the guest profile does.
        profile = self.root.parent / "heif"
        profile.mkdir()
        here = MODULE["HERE"]
        for src in (here / "install-heif.py", here / "heif-components.json",
                    here.parent / "heif_bundle.py", SOURCE / "admin/heif-converter/heif-convert"):
            (profile / src.name).write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
        install = runpy.run_path(str(profile / "install-heif.py"))["install"]
        clean = self.root.parent / "clean"
        clean.mkdir()
        if sys.platform != "linux" or os.geteuid() != 0:
            # Simulate only lstat owner/mode in our disposable install roots.
            original = Path.lstat
            def linux_metadata(path):
                info = original(path)
                if not (path.is_relative_to(clean) or path.is_relative_to(self.root)):
                    return info
                fields = list(info)
                fields[stat.ST_UID] = 0
                if sys.platform != "linux":
                    executable = stat.S_ISDIR(info.st_mode) or path.name in ("heif-convert", "heif-dec")
                    fields[stat.ST_MODE] = stat.S_IFMT(info.st_mode) | (0o755 if executable else 0o644)
                return os.stat_result(fields)
            self.enterContext(patch.object(Path, "lstat", linux_metadata))
        install(clean, PATCHED)
        install(clean, PATCHED)
        bundle = clean / MODULE["TOOLS"] / MODULE["BUNDLE"]
        self.assertEqual({p.relative_to(bundle).as_posix(): p.read_bytes()
                          for p in bundle.rglob("*") if p.is_file()}, self.new)
        self.assertEqual((bundle.parent / self.wrapper.name).read_bytes(), self.wrapper.read_bytes())
        with self.assertRaisesRegex(ValueError, "Unexpected existing HEIF component"):
            install(self.root, PATCHED)
        self.assert_installed(self.old)

    def test_upgrade_and_explicit_rollback(self):
        self.assertEqual(len(self.old), 15)
        self.assertEqual({p for p in self.old if self.old[p] != self.new[p]},
                         {"bin/heif-dec", "lib/libheif.so.1",
                          "plugins/libheif-libde265.so", "origin.json"})
        self.run_step()
        self.assert_installed(self.new)
        with self.assertRaises(ValueError):
            self.run_step()
        self.run_step("rollback")
        self.assert_installed(self.old)

    def test_wrong_archive_or_wrong_direction(self):
        for kwargs in ({"prior": PATCHED}, {"patched": Path(PRIOR)}, {"action": "rollback"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_step(**kwargs)
            self.assert_installed(self.old)

    def test_mixed_files_extra_plugin_and_unreviewed_wrapper(self):
        for path, data in ((self.current / "lib/libheif.so.1", self.new["lib/libheif.so.1"]),
                           (self.current / "plugins/other.so", b"unknown"),
                           (self.wrapper, b"unknown")):
            backup = path.read_bytes() if path.exists() else None
            path.write_bytes(data)
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.run_step()
            self.assertFalse(self.stage.exists())
            if backup is None:
                path.unlink()
            else:
                path.write_bytes(backup)
            self.assert_installed(self.old)

    def test_wrong_build_and_live_root_refused(self):
        self.marker.write_bytes(b"Caribou 2.2 Beta 1\n")
        with self.assertRaises(ValueError):
            self.run_step()
        with self.assertRaises(ValueError):
            MODULE["target"](Path(self.root.anchor))
        self.assert_installed(self.old)

    def test_hard_link_refused(self):
        alias = self.root / "wrapper-link"
        alias.hardlink_to(self.wrapper)
        with self.assertRaises(ValueError):
            self.run_step()
        self.assert_installed(self.old)

    def test_concurrent_or_interrupted_update_refused(self):
        self.stage.mkdir()
        evidence = self.stage / "preserve"
        evidence.write_bytes(b"pending")
        with self.assertRaises(FileExistsError):
            self.run_step()
        self.assertEqual(evidence.read_bytes(), b"pending")
        self.assertEqual((self.current / "origin.json").read_bytes(), self.old["origin.json"])

    def test_staging_write_failure(self):
        with patch.object(os, "fsync", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.run_step()
        self.assert_installed(self.old)

    def test_exchange_unavailable(self):
        def unsupported(*args):
            raise OSError("exchange unavailable")
        with patch.dict(MODULE, exchange=unsupported), self.assertRaises(OSError):
            self.run_step()
        self.assert_installed(self.old)

    def test_verification_failure_exchanges_back(self):
        verify = MODULE["verify_tree"]
        def fail_after_swap(path, device, files):
            verify(path, device, files)
            if path == self.current and files == self.new:
                raise ValueError("post-swap check failed")
        with patch.dict(MODULE, verify_tree=fail_after_swap), self.assertRaisesRegex(
                ValueError, "post-swap check"):
            self.run_step()
        self.assert_installed(self.old)


class TestPermissions(unittest.TestCase):
    def test_rejects_untrusted_owner_and_permissions(self):
        check = MODULE["permissions"]
        for uid, mode, expected in ((1000, 0o755, None), (0, 0o775, None),
                                    (0, 0o644, 0o755), (0, 0o4755, 0o755)):
            with self.subTest(uid=uid, mode=mode), self.assertRaises(ValueError):
                check(SimpleNamespace(st_uid=uid, st_mode=stat.S_IFREG | mode), expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=PRIOR, required=not PRIOR)
    parser.add_argument("--patched", type=Path, default=PATCHED)
    args, flags = parser.parse_known_args()
    PRIOR, PATCHED = args.prior, args.patched
    unittest.main(argv=[sys.argv[0], *flags])

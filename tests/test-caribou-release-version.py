"""Offline CalVer, OTA sequence, and disk identity checks. Never touch the real counter."""
import json
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


P = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
TOOL = "release-version.py"
FIRST = [{"build_number": 1, "version": "27.01.01"}]


class FileSystem(dict):
    """Only the ext4 accessors needed by verify-beta-image.check_release."""
    mode = 0o100644
    gid_high = 0
    links = 1

    def file(self, name):
        if name not in self:
            raise ValueError("Missing file")
        return name

    def content(self, name):
        return self[self.file(name)]

    def inode(self, name):
        fields = bytearray(128)
        for offset, value in [(0, self.mode), (26, self.links), (122, self.gid_high)]:
            struct.pack_into("<H", fields, offset, value)
        return fields


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        for filename in (TOOL, "verify-beta-image.py"):
            shutil.copyfile(P / filename, self.base / filename)
        self.r = runpy.run_path(str(self.base / TOOL))
        self.verifier = runpy.run_path(str(self.base / "verify-beta-image.py"))
        self.history = self.r["HISTORY"]
        self.history.write_bytes(self.r["encode_history"](FIRST))

    def test_current_checked_in_history(self):
        real = runpy.run_path(str(P / TOOL))
        self.assertEqual(real["history"]()[0], FIRST[0])
        self.assertEqual(real["current"]()["build_number"], len(real["history"]()))

    def test_naming_and_next_dates(self):
        current, advance = self.r["current"], self.r["advance"]
        self.assertEqual(current(), {
            "version":"27.01.01", "build_number":1, "display":"Caribou 27.01.01 Beta",
            "revision":"caribou-beta-27.01.01", "tag":"v27.01.01-beta",
            "artifact":"Caribou-OrangePi4Pro-27.01.01-Beta-b1", "cache_key":"caribou-27.01.01-b1"})
        for n in range(1, 12):
            self.assertEqual(advance("27.01.01", n)["display"], f"Caribou 27.01.01.{n:02d} Beta")
            self.assertEqual(current()["build_number"], n + 1)
        self.assertEqual(advance("27.06.15", 12)["display"], "Caribou 27.06.15 Beta")
        self.assertEqual(advance("27.06.15", 13)["build_number"], 14)
        self.assertEqual(advance("28.02.29", 14)["version"], "28.02.29")
        self.assertEqual(advance("29.01.01", 15)["build_number"], 16)

    def test_explicit_stable_transition_and_followups(self):
        current, advance = self.r["current"], self.r["advance"]
        self.assertEqual(advance("27.09.19", 1)["display"], "Caribou 27.09.19 Beta")
        self.assertEqual(advance("28.01.01", 2, stable=True), {
            "version": "28.01.01", "build_number": 3, "display": "Caribou 28.01.01",
            "revision": "caribou-28.01.01", "tag": "v28.01.01",
            "artifact": "Caribou-OrangePi4Pro-28.01.01-b3", "cache_key": "caribou-28.01.01-b3"})
        self.assertEqual(self.r["history"]()[0], FIRST[0])
        self.assertEqual(self.r["history"]()[-1]["channel"], "stable")
        good = b"FACTORY_RELEASE=caribou-28.01.01\nFACTORY_BUILD_NUMBER=3\n"
        self.assertEqual(self.r["check_receipt"](good), current())
        with self.assertRaises(ValueError):
            self.r["check_receipt"](good.replace(b"caribou-", b"caribou-beta-"))
        files = FileSystem(self.r["metadata"]())
        self.assertEqual(files["etc/steveos/build-version"], b"Caribou 28.01.01\n")
        self.assertEqual(files["etc/steveos/build-number"], b"3\n")
        self.assertEqual(json.loads(files["etc/steveos/release.json"]), current())
        self.assertEqual(self.verifier["check_release"](files, files), current())
        self.assertEqual(advance("28.01.01", 3)["tag"], "v28.01.01.01")
        self.assertEqual(advance("28.02.29", 4)["display"], "Caribou 28.02.29")
        self.assertEqual(current()["build_number"], 5)
        self.assertTrue(all(r.get("channel") == "stable" for r in self.r["history"]()[2:]))

    def test_stable_cli_no_calendar_trigger_or_abbreviations(self):
        def reserve(day, expected, *args):
            return subprocess.run([sys.executable, "-I", "-B", str(self.base / TOOL), "advance",
                                   day, "--from-build", str(expected), *args], capture_output=True)
        self.assertNotEqual(reserve("27.07.01", 1, "--stab").returncode, 0)
        self.assertEqual(self.r["history"](), FIRST)
        future = reserve("28.01.01", 1)
        self.assertEqual(future.returncode, 0, future.stderr)
        self.assertEqual(json.loads(future.stdout)["display"], "Caribou 28.01.01 Beta")
        earlier = reserve("27.09.19", 2, "--stable")
        self.assertNotEqual(earlier.returncode, 0)
        stable = reserve("28.01.01", 2, "--stable")
        self.assertEqual(stable.returncode, 0, stable.stderr)
        self.assertEqual(json.loads(stable.stdout)["display"], "Caribou 28.01.01.01")
        self.assertEqual(self.r["current"]()["build_number"], 3)

    def test_early_stable_and_invalid_channels(self):
        for target in ("27.07.01", "27.09.19"):
            self.history.write_bytes(self.r["encode_history"](FIRST))
            self.assertEqual(self.r["advance"](target, 1, stable=True)["display"], f"Caribou {target}")
        stable = self.r["history"]()
        for bad in [dict(FIRST[0], channel="stable"), dict(FIRST[0], channel="beta")]:
            with self.assertRaises(ValueError):
                self.r["validate"]([bad])
        for channel in (None, True, "beta", "Stable", "preview", "", 0):
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                self.r["validate"](FIRST + [dict(stable[-1], channel=channel)])
        with self.assertRaises(ValueError):
            self.r["validate"](stable + [{"version": "27.09.20", "build_number": 3}])
        with self.assertRaises(ValueError):
            self.r["advance"]("27.09.20", 2, stable=1)
        for number in (False, 0, -1, 1.0, "5"):
            with self.assertRaises(ValueError):
                self.r["identity"]("27.09.19", number, stable=True)
        self.assertEqual(self.r["history"](), stable)

    def test_reject_rollback_stale_counter_malformed_dates_and_lock(self):
        self.r["advance"]("27.02.01", 1)
        before = self.history.read_bytes()
        for case in ("27.1.2", "27.02.01.01", "27.02.29", "27.02.31", "26.12.31",
                     "27.01.31", "2027.04.01", "２７.０４.０１", "27.04.01\n", "27.04.03.00", "../"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.r["advance"](case, 2)
        with self.assertRaises(ValueError):
            self.r["advance"]("27.02.02", 1)
        lock = self.history.with_suffix(".lock")
        lock.touch()
        with self.assertRaises(FileExistsError):
            self.r["advance"]("27.02.02", 2)
        self.assertTrue(lock.exists())
        self.assertEqual(before, self.history.read_bytes())

    def test_corrupt_ledger(self):
        for row in [{"version":"27.01.01", "build_number":2},
                    {"version":"27.01.01.02", "build_number":2},
                    {"version":"27.03.01.01", "build_number":2},
                    {"version":"27.03.01", "build_number":3},
                    {"version":"27.03.01", "build_number":2.0},
                    {"version":"27.03.01", "build_number":"2"}]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.r["validate"](FIRST + [row])
        for bad in [[],{},[dict(FIRST[0], build_number=True)],[dict(FIRST[0], version="27.01.02")]]:
            with self.assertRaises(ValueError):
                self.r["validate"](bad)
        self.history.write_text('[{"version":"27.01.01","build_number":1,"build_number":1}]')
        with self.assertRaises(ValueError):
            self.r["current"]()

    def test_counter_does_not_wrap_after_99(self):
        rows = FIRST + [{"build_number":i+1,"version":f"27.01.01.{i:02d}"} for i in range(1,100)]
        self.history.write_bytes(self.r["encode_history"](rows))
        with self.assertRaises(ValueError):
            self.r["advance"]("27.01.01", 100)
        self.assertEqual(self.r["advance"]("27.01.02", 100)["build_number"], 101)

    def test_history_replace_failure(self):
        with patch("os.replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.r["advance"]("27.06.15", 1)
        self.assertEqual(self.r["history"](), FIRST)
        self.assertEqual(self.r["advance"]("27.01.01", 1)["build_number"], 2)

    def test_receipt(self):
        good = b"FACTORY_RELEASE=caribou-beta-27.01.01\r\nFACTORY_BUILD_NUMBER=1\r\n"
        check = self.r["check_receipt"]
        self.assertEqual(check(good)["build_number"], 1)
        for bad in (good+good, good.replace(b"=1", b"=01"), good.replace(b"01.01",b"01.02"),
                    b"FACTORY_BUILD_NUMBER=1", b"", good + b"FACTORY_BUILD_NUMBER=8\n"):
            with self.assertRaises(ValueError):
                check(bad)
        self.r["advance"]("27.01.01", 1)
        with self.assertRaises(ValueError):
            check(good)

    def test_image_recovery_metadata_and_future_revision(self):
        check = self.verifier["check_release"]
        left, right = FileSystem(self.r["metadata"]()), FileSystem(self.r["metadata"]())
        original = self.history.read_bytes()
        self.assertEqual(check(left, right), self.r["current"]())
        self.assertEqual(self.history.read_bytes(), original)
        for fs in (left,right):
            for path in self.r["FILES"]:
                with self.subTest(file=path), patch.dict(fs, {path:fs[path]+b" "}), self.assertRaises(ValueError):
                    check(left, right)
                with patch.dict(fs):
                    del fs[path]
                    with self.assertRaises(ValueError):
                        check(left,right)
            for key, value in (("links",2),("gid_high",1),("mode",0o100666)):
                with patch.object(fs,key,value), self.assertRaises(self.verifier["VerificationError"]):
                    check(left,right)
        self.r["advance"]("27.01.01", 1)
        with self.assertRaises(ValueError):
            check(left,right)
        right.update(self.r["metadata"]())
        with self.assertRaises(ValueError):
            check(left,right)
        left.update(right)
        self.assertEqual(check(left,right)["build_number"],2)
        self.assertEqual(left["etc/steveos/build-number"],b"2\n")
        self.assertEqual(json.loads(left["etc/steveos/release.json"])["tag"],"v27.01.01.01-beta")

    def test_controller_receipt_binds_release_digest_resets_and_security(self):
        check = self.verifier["receipt_digest"]
        digest = b"ab" * 32
        fields = [b"FACTORY_RELEASE=caribou-beta-27.01.01", b"FACTORY_BUILD_NUMBER=1",
                  b"FACTORY_RESET_KEEP=PASS", b"FACTORY_RESET_DELETE=PASS",
                  b"FACTORY_OWNER_RESTORE=PASS", b"FACTORY_OWNER_ENROLLMENT=PASS",
                  b"FACTORY_IMAGE_SHA256=" + digest, b"FACTORY_BUILD_STATUS=0",
                  b"DEPENDENCY_GATE=PASS image_sha256=" + digest]
        receipt = b"\r\n".join(fields) + b"\r\n"
        self.assertEqual(check(receipt), digest.decode())
        for line in fields:
            with self.subTest(line=line):
                for bad in (receipt.replace(line, b""), receipt + line, receipt.replace(line, line + b"0")):
                    with self.assertRaises((ValueError, self.verifier["VerificationError"])):
                        check(bad)
        with self.assertRaises(self.verifier["VerificationError"]):
            check(receipt.replace(digest, b"00" * 32, 1))
        self.r["advance"]("27.01.01", 1)
        with self.assertRaises(ValueError):
            check(receipt)

    def test_install_refuses_non_stage_roots(self):
        for p in (self.base, self.base / "stage-system", P):
            with self.assertRaises((ValueError,FileNotFoundError)):
                self.r["install"](p)


if __name__ == "__main__":
    unittest.main()

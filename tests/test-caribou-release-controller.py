"""Release pinning tests for the isolated builder. No VM or board required."""
import io
from pathlib import Path
import runpy
import shutil
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = ROOT / "build/run-caribou-beta4.py"
BUILD = runpy.run_path(str(CONTROLLER))
RELEASE = BUILD["RELEASE"]
RECEIPT = (f'FACTORY_RELEASE={RELEASE["revision"]}\r\n'
           f'FACTORY_BUILD_NUMBER={RELEASE["build_number"]}\r\n').encode("ascii")


class ReleaseController(unittest.TestCase):
    def test_only_approved_wordless_slides_are_packed_verbatim(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder)
            shutil.copyfile(BUILD["PROFILE"] / "verify-beta-image.py", profile / "verify-beta-image.py")
            slides = profile / "test-slides"
            shutil.copytree(BUILD["PROFILE"] / "test-slides", slides)
            (slides / "03.png").write_bytes(b"bench-only")
            payload = BUILD["factory_slides"](profile)
            self.assertEqual(set(payload), {"test-slides/01.png", "test-slides/02.png"})
            with tarfile.open(fileobj=io.BytesIO(BUILD["pack_inputs"](payload)), mode="r:gz") as archive:
                for name in payload:
                    self.assertEqual(archive.extractfile(name).read(), (profile / name).read_bytes())
            (slides / "01.png").write_bytes((slides / "02.png").read_bytes())
            with self.assertRaisesRegex(ValueError, "Unexpected factory slide"):
                BUILD["factory_slides"](profile)

    def test_retry_input_is_pinned_to_original_release(self):
        self.assertEqual(BUILD["MATTER_RELEASE"], RELEASE["revision"])
        names = {"release-version.py", "release-history.json", "test-factory-reset.py"}
        self.assertTrue(names.issubset(BUILD["FILES"]))
        with tarfile.open(fileobj=io.BytesIO(BUILD["verification_inputs"]()), mode="r:gz") as bundle:
            self.assertCountEqual(bundle.getnames(), names)
            for name in names:
                expected = (BUILD["PROFILE"] / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(bundle.extractfile(name).read(), expected)
        with self.assertRaises(ValueError):
            BUILD["make_inputs"](revision="stale-release")

    def test_receipt_requires_one_exact_pair(self):
        check = BUILD["validate_identity"]
        check(RECEIPT)
        for bad in (b"", RECEIPT * 2, RECEIPT.splitlines()[0], RECEIPT.splitlines()[1],
                    RECEIPT.replace(b"BUILD_NUMBER=", b"BUILD_NUMBER=0"),
                    RECEIPT.replace(b"RELEASE=", b"RELEASE=stale-")):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                check(bad)

    def test_identity_does_not_replace_export_hash_checks(self):
        marker = b"FACTORY_IMAGE_SHA256=" + b"a" * 64 + b"\r\n"
        packed = b"FACTORY_EXPORT_SHA256=" + b"b" * 64 + b"\r\n"
        with tempfile.TemporaryDirectory() as folder:
            export = Path(folder) / "sample.part"
            export.write_bytes(b"corrupt")
            with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                BUILD["check_export"](export, RECEIPT + marker + packed)
            with self.assertRaisesRegex(RuntimeError, "ambiguous factory digest"):
                BUILD["check_export"](export, RECEIPT + marker * 2 + packed)

    def test_attempts_remain_individually_verifiable(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = Path(folder) / "factory-builder.log"
            progress = Path(folder) / "factory-builder-progress.log"
            for i in (1, 2):
                previous = RECEIPT + f"attempt {i}\n".encode("ascii")
                receipt.write_bytes(previous)
                progress.write_bytes(previous + b"details")
                BUILD["save_previous"](receipt, previous)
                attempt = Path(folder) / f"attempt-{i:03d}"
                self.assertEqual((attempt / receipt.name).read_bytes(), previous)
                self.assertEqual((attempt / progress.name).read_bytes(), previous + b"details")
                BUILD["validate_identity"]((attempt / receipt.name).read_bytes())
            with self.assertRaises(RuntimeError):
                BUILD["save_previous"](receipt, b"stale copy")
            self.assertFalse((Path(folder) / "attempt-003").exists())

    def test_controller_reset_and_verification_share_allocated_release(self):
        with tempfile.TemporaryDirectory() as folder:
            controller = Path(folder) / "build" / CONTROLLER.name
            profile = Path(folder) / "image/orange-pi-4-pro"
            controller.parent.mkdir()
            profile.mkdir(parents=True)
            shutil.copyfile(CONTROLLER, controller)
            for name in ("release-version.py", "test-factory-reset.py", "verify-beta-image.py",
                         "caribou-beta.py"):
                shutil.copyfile(BUILD["PROFILE"] / name, profile / name)
            version = runpy.run_path(str(profile / "release-version.py"))
            ledger = profile / "release-history.json"
            ledger.write_bytes(version["encode_history"]([{"version": version["FIRST"], "build_number": 1}]))
            previous = None
            for n, date in enumerate(("27.01.01", "27.01.01.01", "27.06.15"), 1):
                if n > 1:
                    version["advance"](date[:8], n - 1)
                selected = version["current"]()
                before = ledger.read_bytes()
                build = runpy.run_path(str(controller))
                self.assertEqual(build["RELEASE"], selected)
                self.assertEqual(build["MATTER_RELEASE"], f"caribou-beta-{date}")
                self.assertIn(build["MATTER_RELEASE"], build["POINTER_RELEASES"])
                check = runpy.run_path(str(profile / "verify-beta-image.py"))["receipt_digest"]
                digest = "ac" * 32
                log = (f"FACTORY_RELEASE=caribou-beta-{date}\nFACTORY_BUILD_NUMBER={n}\n"
                       "FACTORY_RESET_KEEP=PASS\nFACTORY_RESET_DELETE=PASS\n"
                       "FACTORY_OWNER_RESTORE=PASS\nFACTORY_OWNER_ENROLLMENT=PASS\n"
                       f"FACTORY_BUILD_STATUS=0\nFACTORY_IMAGE_SHA256={digest}\n"
                       f"DEPENDENCY_GATE=PASS image_sha256={digest}\n").encode("ascii")
                build["validate_identity"](log)
                self.assertEqual(check(log), digest)
                if previous:
                    with self.assertRaises(ValueError):
                        check(previous)
                previous = log
                for name in ("test-factory-reset.py", "caribou-beta.py"):
                    self.assertEqual(runpy.run_path(str(profile / name))["CURRENT"], selected)
                with tarfile.open(fileobj=io.BytesIO(build["verification_inputs"]()), mode="r:gz") as archive:
                    self.assertEqual(archive.extractfile("release-history.json").read(), before)
                self.assertEqual(ledger.read_bytes(), before)

    def test_release_change_mid_build_stops_export_and_retry(self):
        # Advance a disposable ledger only. Never reserve a build on the host.
        with tempfile.TemporaryDirectory() as folder:
            controller = Path(folder) / "build" / CONTROLLER.name
            profile = Path(folder) / "image/orange-pi-4-pro"
            controller.parent.mkdir()
            profile.mkdir(parents=True)
            shutil.copyfile(CONTROLLER, controller)
            for name in ("release-version.py", "test-factory-reset.py"):
                shutil.copyfile(BUILD["PROFILE"] / name, profile / name)
            first = BUILD["VERSION"]["FIRST"]
            (profile / "release-history.json").write_bytes(
                BUILD["VERSION"]["encode_history"]([{"version": first, "build_number": 1}]))
            build = runpy.run_path(str(controller))
            self.assertEqual(build["VERSION"]["advance"](first, 1)["version"], first + ".01")
            with self.assertRaisesRegex(RuntimeError, "Release changed"):
                build["verification_inputs"]()
            with self.assertRaisesRegex(RuntimeError, "Release changed"):
                build["validate_identity"](RECEIPT)


if __name__ == "__main__":
    unittest.main()

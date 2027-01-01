"""Exercise both denial and acceptance with synthetic inventories, no network or scanner needed."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
GATE = runpy.run_path(str(ROOT / "image/orange-pi-4-pro/dependency_security.py"))
CONTROLLER = runpy.run_path(str(ROOT / "build/run-caribou-beta4.py"))
SecurityError = GATE["SecurityError"]
NOW = datetime.now(timezone.utc)


def match(severity="High", fix="fixed", kev=False):
    v = {"id": "example", "severity": severity, "fix": {"state": fix, "versions": []}}
    if kev:
        v["knownExploited"] = [{"cve": "example"}]
    return {"artifact": {"type": "python", "name": "demo", "version": "1.0"}, "vulnerability": v}


def report(*matches):
    status = {"built": NOW.isoformat(), "valid": True}
    providers = {p: {"captured": NOW.isoformat()} for p in GATE["PROVIDERS"]}
    return {"distro": {"name": "debian", "version": "13"}, "matches": list(matches),
            "descriptor": {"name": "grype", "version": "test", "db": {"status": status, "providers": providers}}}


def catalog():
    artifact = {"type": "python", "name": "demo", "version": "1.0"}
    go = {"type": "go-module", "name": "stdlib", "version": "go1.27",
          "locations": [{"path": p} for p in GATE["GO_BINARIES"]]}
    return {"descriptor": {"version": "test"}, "distro": {"id": "debian", "versionID": "13"},
            "artifacts": [artifact, go]}


class GateTests(unittest.TestCase):
    def test_policy(self):
        for severity, state, kev, expected in (
            ("High", "fixed", False, True), ("Critical", "fixed", False, True),
            ("Medium", "fixed", False, False), ("High", "not-fixed", False, False),
            ("Negligible", "not-fixed", True, True), ("Unknown", "unknown", True, True),
        ):
            with self.subTest(severity=severity, state=state, kev=kev):
                findings = GATE["evaluate"](report(match(severity, state, kev)), NOW)
                self.assertEqual(findings[0]["blocked"], expected)

    def test_missing_stale_or_future_database(self):
        for hours in (-121, 1):
            stale = (NOW + timedelta(hours=hours)).isoformat()
            with self.assertRaises(SecurityError):
                GATE["check_database"]({"valid": True, "built": stale}, NOW)
            example = report()
            example["descriptor"]["db"]["providers"]["debian"]["captured"] = stale
            with self.assertRaises(SecurityError):
                GATE["evaluate"](example, NOW)
        with self.assertRaises(SecurityError):
            GATE["check_database"]({"valid": False}, NOW)
        missing = report()
        del missing["descriptor"]["db"]["providers"]["kev"]
        with self.assertRaises(SecurityError):
            GATE["evaluate"](missing, NOW)

    def test_reject_suppression_and_wrong_distribution(self):
        for change in ({"ignoredMatches": [match()]}, {"distro": {"name": "ubuntu"}},
                       {"matches": {}}, {"matches": [match("Unrecognized")]}):
            with self.assertRaises(SecurityError):
                GATE["evaluate"]({**report(), **change}, NOW)

    def test_missing_copy_or_go_metadata(self):
        expected = Counter({("python", "demo", "1.0"): 2})
        with self.assertRaises(SecurityError):
            GATE["check_catalog"](catalog(), expected)
        incomplete = catalog()
        incomplete["artifacts"][1]["locations"].pop()
        with self.assertRaises(SecurityError):
            GATE["check_catalog"](incomplete, Counter())

    def test_missing_scanner(self):
        with patch("shutil.which", return_value=None), self.assertRaises(SecurityError):
            GATE["tools"]("grype", cwd=Path.cwd())

    def test_scan_decision_and_bound_evidence(self):
        def stage(fs, private, root):
            return Counter({("python", "demo", "1.0"): 1})

        scan = GATE["scan"]
        for state, sample in (("PASS", report()), ("BLOCK", report(match()))):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                with patch.dict(scan.__globals__, workspace=lambda: Path(tmp)), \
                        patch("runpy.run_path", return_value={"stage": stage}), \
                        patch.dict(scan.__globals__, tools=lambda tool, *a, **kw: catalog() if tool == "syft" else sample):
                    decision, output = scan(None, {}, "f" * 64)
                self.assertEqual(decision["decision"], state)
                self.assertEqual(json.loads((output / "report.json").read_bytes()), decision)
                self.assertEqual(decision["image_sha256"], "f" * 64)
                self.assertEqual(decision["sbom_sha256"], hashlib.sha256((output / "sbom.syft.json").read_bytes()).hexdigest())
                self.assertFalse(list(Path(tmp).glob("scan-*")))

    def test_block_is_an_error(self):
        enforce = GATE["enforce"]
        with patch("runpy.run_path", return_value={"check_installed": lambda *args: {}}), \
                patch.dict(enforce.__globals__, scan=lambda *a: ({"decision": "BLOCK", "blocking_matches": 1}, "test")):
            with self.assertRaises(SecurityError):
                enforce(None, "f" * 64)

    def test_reject_ambiguous_or_corrupt_exports(self):
        check = CONTROLLER["check_export"]
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "sample.zst"
            archive.write_bytes(b"wrong")
            digest = b"0" * 64 + b"\n"
            receipt = b"FACTORY_IMAGE_SHA256=" + digest + b"FACTORY_EXPORT_SHA256=" + digest
            for sample in (b"", receipt, receipt * 2):
                with self.assertRaises(RuntimeError):
                    check(archive, sample)


if __name__ == "__main__":
    unittest.main()

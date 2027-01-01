"""No network, guest system, private scan or current calendar date needed."""
import hashlib
import json
from pathlib import Path
import runpy
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

PROFILE = Path(__file__).resolve().parents[1] / "image/orange-pi-4-pro"
V = runpy.run_path(str(PROFILE / "vex.py"))
G = runpy.run_path(str(PROFILE / "dependency_security.py"))


class MockFS:
    def __init__(self, paths):
        self.paths = paths

    def inode(self, number):
        return stat.S_IFLNK.to_bytes(2, "little") + bytes(38) + b"usr/lib"

    def length(self, number):
        return 7

    def file(self, path):
        return self.paths[path]

    def chunks(self, number):
        yield b"verified"


class VexTests(unittest.TestCase):
    def setUp(self):
        self.policy = V["read_policy"]()
        self.now = datetime.fromisoformat(self.policy["reviewed_utc"]) + timedelta(days=1)
        self.catalog = dict(distro=dict(id="debian", versionID="13", versionCodename="trixie"), artifacts=[])
        self.vendor = {cve: spec["tracker_sha256"] for cve, spec in self.policy["reviews"].items()}
        self.matches = []
        for name, pkg in self.policy["packages"].items():
            item = dict(name=name, type="deb", **pkg, metadata={"architecture": "arm64"},
                        locations=[dict(path="/var/lib/dpkg/status", annotations={"evidence": "primary"})])
            self.catalog["artifacts"].append(item)
        self.rows = self.policy["rows"][:]
        for row in self.rows:
            name, cve = row["package"], row["advisory"]
            artifact = next(a for a in self.catalog["artifacts"] if a["name"] == name)
            sample = dict(vulnerability=dict(id=cve, description="sample"), relatedVulnerabilities=[],
                          matchDetails=[], artifact=artifact.copy())
            self.matches.append(sample)
            self.policy["reviews"][cve]["advisory_hashes"][name] = V["advisory_hash"](sample)
        self.path = "etc/ssh/sshd_config.d/05-caribou.conf"
        self.policy["files"] = {self.path: hashlib.sha256(b"verified").hexdigest()}
        self.policy["links"] = {"lib": "usr/lib"}
        self.fs = MockFS({self.path: 1, "lib": 2})

    def check(self):
        return V["decide"](self.policy, self.catalog, self.matches, self.rows, self.now,
                           lambda: V["files"](self.fs, self.policy), self.vendor)

    def test_two_statements_four_packages_and_image_binding(self):
        accepted, left, notes = self.check()
        self.assertEqual((len(accepted), left, notes), (4, [], []))
        doc = V["document"](self.policy, "a" * 64, accepted, self.now.isoformat())
        self.assertEqual(len(doc["statements"]), 2)
        products = [s["products"][0] for s in doc["statements"]]
        self.assertEqual(sorted(len(p["subcomponents"]) for p in products), [1, 3])
        self.assertTrue(all(p["@id"] == "urn:sha256:" + "a" * 64 for p in products))
        self.assertNotEqual(doc["@id"], V["document"](self.policy, "b" * 64, accepted, self.now.isoformat())["@id"])

    def test_expiry_and_future_date(self):
        for k in ("reviewed_utc", "expires_utc"):
            self.now = datetime.fromisoformat(self.policy[k]) - timedelta(seconds=int(k == "reviewed_utc"))
            self.assertEqual(len(self.check()[1]), 4)

    def test_ssh_dropin_or_preload(self):
        for name in ("etc/ssh/sshd_config.d/new.conf", "etc/ld.so.preload"):
            with patch.dict(self.fs.paths, {name: 5}):
                self.assertEqual(len(self.check()[1]), 4)

    def test_link_and_file_drift(self):
        with patch.object(self.fs, "chunks", return_value=[b"changed"]):
            self.assertEqual(len(self.check()[1]), 4)
        with patch.object(self.fs, "length", return_value=8):
            self.assertEqual(len(self.check()[1]), 4)

    def test_changed_platform_provenance_or_versions(self):
        a = self.catalog["artifacts"][0]
        for change in (dict(version="new"), dict(purl="other"), dict(locations=[]), dict(metadata={"architecture":"amd64"})):
            with patch.dict(a, change):
                self.assertEqual(len(self.check()[1]), 4)
        self.catalog["artifacts"].append(a)
        self.assertEqual(len(self.check()[1]), 4)

    def test_changed_advisory_or_match_evidence(self):
        row = self.matches[0]
        with patch.dict(row["vulnerability"], description="changed"):
            self.assertEqual(self.check()[1], self.rows[:1])
        with patch.dict(row["artifact"], purl="other"):
            self.assertEqual(self.check()[1], self.rows[:1])
        with patch.dict(row["vulnerability"], epss=[{"epss": 0.123}]):
            self.assertFalse(self.check()[1])

    def test_extra_high_critical_or_kev_stay_open(self):
        for change in (dict(advisory="CVE-2099-1234"), dict(fix="fixed", severity="Critical"),
                       dict(fix="fixed", severity="High"), dict(ecosystem="python")):
            self.rows = [dict(self.policy["rows"][0], **change)]
            self.assertEqual(self.check()[1], self.rows)
        self.rows = self.policy["rows"] + [dict(self.rows[0], package="new")]
        self.assertEqual(self.check()[1], self.rows[-1:])

    def test_duplicate_never_clears(self):
        self.matches.append(self.matches[0])
        self.assertEqual(self.check()[1], self.rows[:1])

    def test_debian_reassessment(self):
        self.vendor["CVE-2026-123158"] = "0" * 64
        self.assertEqual(len(self.check()[1]), 3)
        self.vendor.clear()
        self.assertEqual(len(self.check()[1]), 4)

    def test_tracker_notes_and_package_rows(self):
        digest = runpy.run_path(str(PROFILE / "upstream_security.py"))["advisory_digest"]
        cve = "CVE-2026-123158"
        data = (b"<h1>CVE-2026-123158</h1><tr><td>Description</td><td>summary</td></tr>"
                b"<tr><td>openssh (PTS)</td></tr><tr><td>trixie</td><td>1</td></tr>"
                b"<h2>Notes</h2><pre>review</pre>")
        for word in (b"review", b"summary", b">1<"):
            self.assertNotEqual(digest(cve, data), digest(cve, data.replace(word, word.upper() if word.isalpha() else b">2<")))
        with self.assertRaises(ValueError):
            digest(cve, data.split(b"<h2>")[0])

    def test_policy_integrity(self):
        with patch.dict(V["read_policy"].__globals__, POLICY_SHA256="0" * 64):
            with self.assertRaises(ValueError):
                V["read_policy"]()

    def test_receipt_and_monitor_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            image = "a" * 64
            data = {"matches": self.matches}
            report = dict(findings=self.rows, decision="BLOCK", image_sha256=image, blocking_matches=4,
                          scanned_utc=self.now.isoformat(), sbom_sha256=V["save"](output / "sbom.syft.json", self.catalog),
                          grype_sha256=V["save"](output / "grype.json", data))
            V["save"](output / "report.json", report)
            V["save"](output / "upstream-review.json", {"image_sha256": image})
            raw = (output / "report.json").read_bytes()
            now = self.now
            class Clock:
                fromisoformat = datetime.fromisoformat
                @staticmethod
                def now(zone):
                    return now
            with patch.dict(V["adjudicate"].__globals__, read_policy=lambda: self.policy, datetime=Clock):
                decision = V["adjudicate"](self.fs, image, report, output, self.vendor)
                self.assertEqual(decision["decision"], "PASS")
                self.assertEqual(raw, (output / "report.json").read_bytes())
                args = (output, report, (output / "sbom.syft.json").read_bytes(), data, self.rows, now, self.vendor)
                self.assertEqual(V["verify_receipt"](*args)["not_affected"], 4)
                with self.assertRaises(ValueError):
                    V["verify_receipt"](*args[:-2], now + timedelta(days=31), self.vendor)
                (output / "openvex.json").write_bytes(b"{}")
                with self.assertRaises(ValueError):
                    V["verify_receipt"](*args)
                with self.assertRaises(ValueError):
                    V["adjudicate"](self.fs, "b" * 64, report, output, self.vendor)


if __name__ == "__main__":
    unittest.main()

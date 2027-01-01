"""Rescan the host's exact SBOM. Never send the inventory or its digest over the network."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SECURITY = HERE.parents[1] / "security"
SOURCE = HERE.parent / "source"
POLICY = SOURCE / "image/orange-pi-4-pro"
BASELINE = "9279d80035889c69f8b6a583601208149c5b29e1a5bd3ee40957673eeafbc5ec"
BASELINE_SBOM = "f3ce864b0bcff803d66096cde7ddeb33c0cefc0a3d20f1d66bd140bf8c7707e3"
GRYPE = SECURITY / "tools/grype/grype.exe"
GRYPE_SHA256 = "663d5d39c88013ef043a159f7ccc3bf6a17a1bb1346edfc2272e2b7e241daf27"


def require(test, message):
    if not test:
        raise ValueError(message)


def load_json(path):
    return json.loads(path.read_bytes())


def ensure_digest(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), "Invalid image digest")
    return value


def staged_version():
    gate = runpy.run_path(str(POLICY / "heif_security.py"))
    manifest = gate["_manifest"]((POLICY / "heif-components.json").read_bytes())
    return manifest["version"]


def load_evidence(digest, *, with_path=False):
    root = SECURITY / "reports" / ensure_digest(digest)
    runs = [p for p in root.iterdir() if re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z", p.name)]
    require(runs, "Missing digest-bound Syft and Grype evidence")
    latest = max(runs, key=lambda p: p.name)
    require(latest.resolve().is_relative_to(SECURITY / "reports"), "Evidence left the reports folder")
    report = load_json(latest / "report.json")
    data = (latest / "sbom.syft.json").read_bytes()
    check_evidence(report, data, digest)
    return (report, data, latest) if with_path else (report, data)


def check_evidence(report, data, digest):
    require(report["image_sha256"] == ensure_digest(digest), "Scanner evidence is for a different image")
    sbom_hash = hashlib.sha256(data).hexdigest()
    require(report["sbom_sha256"] == sbom_hash, "SBOM digest failed")
    if digest == BASELINE:
        require(sbom_hash == BASELINE_SBOM, "Unrecognized Beta 3 inventory")
    catalog = json.loads(data)
    gate = runpy.run_path(str(POLICY / "dependency_security.py"))
    actual = gate["check_catalog"](catalog, Counter())
    require(actual == report["packages"] and {"deb", "go-module", "npm", "python", "binary"} <= actual.keys(),
            "Missing inventory or package-count mismatch")
    require(report["blocking_matches"] == sum(f["blocked"] for f in report["findings"]),
            "Original report is inconsistent")
    require(report["decision"] == ("BLOCK" if report["blocking_matches"] else "PASS"),
            "Original decision is inconsistent")


def scanner_env():
    require(hashlib.sha256(GRYPE.read_bytes()).hexdigest() == GRYPE_SHA256, "Grype executable pin failed")
    # Only the verified, project-local binary may be found by the shared policy.
    os.environ["PATH"] = str(GRYPE.parent)
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    require(Path(shutil.which("grype")).resolve() == GRYPE.resolve(), "Unexpected Grype executable")
    for key in list(os.environ):
        if key.upper().startswith(("SYFT_", "GRYPE_", "XDG_", "DOCKER_", "ANCHORE_")):
            del os.environ[key]
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        os.environ[key] = str(HERE)
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(HERE.parent / "tmp")
    os.environ["GRYPE_DB_CACHE_DIR"] = str(HERE / "db" if (HERE / "db").exists() else SECURITY / "db")
    os.environ["GRYPE_CHECK_FOR_APP_UPDATE"] = "false"
    os.environ["GRYPE_DB_VALIDATE_BY_HASH_ON_START"] = "true"


def update_database():
    """Use a separate DB. Never replace or mutate the shared release cache."""
    scanner_env()
    os.environ["GRYPE_DB_CACHE_DIR"] = str(HERE / "db")
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        cfg = Path(name) / "empty.yaml"
        cfg.write_text("{}\n", encoding="ascii")
        subprocess.run([str(GRYPE), "-c", str(cfg), "db", "update"], cwd=name, check=True, timeout=600)


def blocking_keys(findings):
    return {(f["ecosystem"], f["package"], f["version"], f["advisory"]) for f in findings if f["blocked"]}


def record_scan(report, findings, db, private):
    before, after = blocking_keys(report["findings"]), blocking_keys(findings)
    blocks = [f for f in findings if f["blocked"]]
    return {
        "image_sha256": report["image_sha256"],
        "sbom_sha256": report["sbom_sha256"],
        "original_decision": report["decision"],
        "original_database_utc": report["database_utc"],
        "database_utc": db["status"]["built"],
        "feed_dates": {key: value["captured"] for key, value in db["providers"].items()},
        "image_private_heif": private,
        "blocking_matches": len(blocks),
        "blocking_package_names": sorted({f["package"] for f in blocks}),
        "blocking_unique_tuples": len(after),
        "added_since_original": sorted(after - before),
        "absent_since_original": sorted(before - after),
        "blocks_by_package": dict(sorted(Counter(f["package"] for f in blocks).items())),
        "matched_known_exploited": sorted({f["advisory"] for f in findings if f["known_exploited"]}),
    }


def rescan(digest, vendor=None):
    report, data, latest = load_evidence(digest, with_path=True)
    heif_names = runpy.run_path(str(POLICY / "heif_security.py"))["HEIF_PACKAGES"]
    artifacts = json.loads(data)["artifacts"]
    heif = [(a["name"], a["version"]) for a in artifacts
            if a["type"] == "deb" and a["name"] in heif_names]
    require({name for name, _ in heif} == heif_names and len({v for _, v in heif}) == 1,
            "Incomplete or mixed HEIF versions")
    scanner_env()
    gate = runpy.run_path(str(POLICY / "dependency_security.py"))
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        cwd = Path(name)
        (cwd / "sbom.syft.json").write_bytes(data)
        result = gate["tools"]("grype", "sbom:sbom.syft.json", "-q", "-o", "json", cwd=cwd)
    findings = gate["evaluate"](result, datetime.now(timezone.utc))
    summary = record_scan(report, findings, result["descriptor"]["db"], heif[0][1])
    tracked = runpy.run_path(str(POLICY / "upstream_security.py"))["FIREFOX"]
    packages = {}
    for item in artifacts:
        name = item["name"]
        if item["type"] == "deb" and (name in tracked or name in ("chromium", "chromium-common", "chromium-sandbox")):
            require(name not in packages and item["metadata"]["architecture"] == "arm64",
                    "Duplicate or non-ARM64 browser package")
            packages[name] = item["version"]
    summary["browser_packages"] = packages
    if report["decision"] == "BLOCK" and (latest / "vex-decision.json").exists():
        try:
            vex = runpy.run_path(str(POLICY / "vex.py"))
            summary["verified_vex"] = vex["verify_receipt"](
                latest, report, data, result, findings, datetime.now(timezone.utc), vendor or {})
        except (KeyError, TypeError, ValueError, OSError) as exc:
            summary["vex_hold"] = "Check full-image VEX evidence: " + str(exc)
    return summary, findings

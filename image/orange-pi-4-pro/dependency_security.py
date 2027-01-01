"""Offline dependency policy for the Orange Pi factory image. Runs only on the build host."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
MAX_AGE = timedelta(days=5)
PROVIDERS = ("debian", "github", "govulndb", "kev", "nvd")
GO_BINARIES = {"/usr/bin/tailscale", "/usr/sbin/tailscaled", "/usr/bin/caddy"}


class SecurityError(RuntimeError):
    """The release lacks valid scan evidence or requires remediation."""


def workspace():
    root = Path(os.environ.get("CARIBOU_SECURITY_DIR", HERE.parents[1] / "Artifacts/security-private"))
    root = root.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def tools(tool, *args, cwd):
    # Never pick up workstation ignore lists, VEX files, remote lookups or scan filters.
    program = shutil.which(tool)
    if not program:
        raise SecurityError(f"Install {tool} on the build host. See docs/BUILD.md")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("SYFT_", "GRYPE_"))}
    for key in ("GRYPE_DB_CACHE_DIR", "SYFT_CACHE_DIR"):
        if key in os.environ:
            env[key] = str(Path(os.environ[key]).resolve())
    env.update(GRYPE_DB_AUTO_UPDATE="false", GRYPE_DB_VALIDATE_BY_HASH_ON_START="true",
               GRYPE_CHECK_FOR_APP_UPDATE="false", SYFT_CHECK_FOR_APP_UPDATE="false")
    config = cwd / "empty.yaml"
    config.write_text("{}\n", encoding="ascii")
    result = subprocess.run([str(Path(program).resolve()), "-c", str(config), *args],
                            cwd=cwd, env=env, stdout=subprocess.PIPE, timeout=360)
    if result.returncode:
        raise SecurityError(f"{tool} failed ({result.returncode}). Check the local Grype database and tools.")
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise SecurityError(f"Invalid JSON from {tool}") from error


def check_age(timestamp, now):
    age = now - datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if not -timedelta(minutes=5) <= age <= MAX_AGE:
        raise SecurityError("Stale or future-dated database. Check the clock and run grype db update.")


def check_database(status, now):
    if status.get("valid") is not True:
        raise SecurityError("Invalid Grype database. Run grype db update on the build host.")
    check_age(status["built"], now)


def upstream_snapshot():
    try:
        policy = runpy.run_path(str(HERE / "upstream_security.py"))
        return policy, policy["evaluate"]()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SecurityError("Missing or invalid FrameOS or Debian security evidence. "
                            "Refresh the host monitor. " + str(exc)) from exc


def preflight():
    """Refuse to start QEMU without the scanners and a current offline database."""
    with tempfile.TemporaryDirectory(dir=workspace()) as tmp:
        if not shutil.which("syft"):
            raise SecurityError("Missing Syft. See docs/BUILD.md")
        status = tools("grype", "db", "status", "-o", "json", cwd=Path(tmp))
        check_database(status, datetime.now(timezone.utc))
    upstream_snapshot()
    runpy.run_path(str(HERE / "vex.py"))["read_policy"]()


def check_catalog(sbom, required):
    if (sbom["distro"]["id"], sbom["distro"]["versionID"]) != ("debian", "13"):
        raise SecurityError("Expected Debian 13 source-package matching")
    artifacts = sbom["artifacts"]
    found = Counter((a["type"], a["name"], a["version"]) for a in artifacts)
    missing = required - found
    if missing:
        raise SecurityError(f"Incomplete inventory, missing {list(missing)[:5]}")
    go = {loc["path"] for a in artifacts if a["type"] == "go-module" and a["name"] == "stdlib"
          for loc in a["locations"]}
    if not GO_BINARIES.issubset(go):
        raise SecurityError("Missing Go build information for Caddy or Tailscale")
    return dict(Counter(a["type"] for a in artifacts))


def evaluate(report, now):
    if (report["descriptor"]["name"] != "grype" or report["distro"].get("version") != "13"
            or report["distro"].get("name") != "debian"):
        raise SecurityError("Expected Grype results for Debian 13")
    db = report["descriptor"]["db"]
    check_database(db["status"], now)
    for provider in PROVIDERS:
        if provider not in db["providers"]:
            raise SecurityError(f"Missing advisory feed {provider}")
        check_age(db["providers"][provider]["captured"], now)
    if report.get("ignoredMatches") or not isinstance(report["matches"], list):
        raise SecurityError("Filtered or malformed vulnerability report")
    findings = []
    for match in report["matches"]:
        item, vuln = match["artifact"], match["vulnerability"]
        fix = vuln["fix"]
        # Grype omits this optional field for matches outside the KEV catalog.
        exploited = bool(vuln.get("knownExploited"))
        severity = vuln["severity"]
        if severity not in ("Unknown", "Negligible", "Low", "Medium", "High", "Critical"):
            raise SecurityError("Unrecognized vulnerability severity")
        if fix["state"] not in ("fixed", "not-fixed", "unknown", "wont-fix"):
            raise SecurityError("Unrecognized vulnerability fix status")
        blocked = exploited or (severity in ("High", "Critical") and fix["state"] == "fixed")
        findings.append(dict(package=item["name"], version=item["version"], ecosystem=item["type"],
                             advisory=vuln["id"], severity=severity, known_exploited=exploited,
                             fix=fix["state"], versions=fix["versions"], blocked=blocked))
    return sorted(findings, key=lambda x: (not x["blocked"], x["package"], x["advisory"]))


def scan(fs, private_packages, digest):
    """Return the decision and private report directory for this exact image."""
    now = datetime.now(timezone.utc)
    root = workspace()
    with tempfile.TemporaryDirectory(prefix="scan-", dir=root) as tmp:
        work = Path(tmp)
        inventory = work / "inventory"
        inventory.mkdir()
        stage = runpy.run_path(str(HERE / "dependency_inventory.py"))["stage"]
        expected = stage(fs, private_packages, inventory)
        bundled = runpy.run_path(str(HERE / "embedded.py"))
        components = bundled["inventory"](inventory, digest)
        sbom = tools("syft", "scan", "dir:inventory", "-q", "-o", "syft-json", cwd=work)
        counts = check_catalog(sbom, expected)
        catalog = work / "sbom.syft.json"
        catalog.write_text(json.dumps(sbom, ensure_ascii=True), encoding="utf-8")
        result = tools("grype", "sbom:sbom.syft.json", "-q", "-o", "json", cwd=work)
        findings = evaluate(result, datetime.now(timezone.utc))
        # Keep the unfiltered scanner output separate from the contextual decision.
        grype = json.dumps(result, ensure_ascii=True).encode()
        blocks = sum(f["blocked"] for f in findings)
        report = dict(image_sha256=digest, scanned_utc=now.isoformat(), packages=counts,
                      grype_sha256=hashlib.sha256(grype).hexdigest(),
                      syft=sbom["descriptor"]["version"], grype=result["descriptor"]["version"],
                      database_utc=result["descriptor"]["db"]["status"]["built"],
                      sbom_sha256=hashlib.sha256(catalog.read_bytes()).hexdigest(),
                      blocking_matches=blocks, blocked_packages=len({f["package"] for f in findings if f["blocked"]}),
                      decision="BLOCK" if blocks else "PASS", findings=findings)
        output = root / digest / now.strftime("%Y%m%dT%H%M%S.%fZ")
        output.mkdir(mode=0o700, parents=True)
        bundled["record"](output, components)
        catalog.replace(output / catalog.name)
        (output / "grype.json").write_bytes(grype)
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report, output


def enforce(fs, digest):
    validate = runpy.run_path(str(HERE / "heif_security.py"))["check_installed"]
    private = validate((HERE / "heif-components.json").read_bytes(), fs)
    report, output = scan(fs, private, digest)
    print(f"Private dependency evidence {output}", flush=True)
    # Every new full-image verification uses the same non-interactive review rules.
    if "CARIBOU_TEST_REVIEW" in os.environ:
        raise SecurityError("Legacy hardware-only review is retired")
    try:
        vex = runpy.run_path(str(HERE / "vex.py"))
        policy, upstream = upstream_snapshot()
        decision = vex["adjudicate"](fs, digest, report, output, upstream["vex"])
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise SecurityError("Missing or invalid VEX evidence: " + str(exc)) from exc
    print(f"VEX={decision['decision']} raw={report['blocking_matches']} "
          f"not_affected={len(decision['not_affected'])} remaining={len(decision['remaining'])}", flush=True)
    if decision["decision"] != "PASS":
        raise SecurityError(f"{len(decision['remaining'])} blocking matches, review vex-decision.json")
    policy["review"](upstream, output, digest)
    print(f"OFFLINE_DEPENDENCIES=PASS image_sha256={digest}", flush=True)

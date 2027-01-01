"""Offline OpenVEX decisions for an already verified Caribou image. No external ignore files."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
import json
import re
import stat
import uuid

HERE = Path(__file__).resolve().parent
POLICY_SHA256 = "066ed06b40a6f2e5886780cff944f1074de910dd3384f64f2ffefa69f270f288"
CONFIG_TREES = ("etc/ssh/sshd_config.d/", "etc/systemd/system/ssh.service.d/",
                "etc/ld.so.conf.d/", "etc/firefox/policies/", "etc/firefox-esr/",
                "etc/systemd/system/steveos-portal-browser.service.d/")
FORBIDDEN = ("etc/ld.so.preload", "etc/systemd/system/ssh.service",
             "usr/lib/firefox-esr/libvpx.so.9", "usr/local/lib/libvpx.so.9")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read_policy():
    data = (HERE / "vex-policy.json").read_bytes().replace(b"\r\n", b"\n")
    require(sha(data) == POLICY_SHA256, "VEX review is missing or has changed")
    return json.loads(data)


def advisory_hash(match):
    # Daily statistical scores are independent of the affected code and upstream fix.
    def facts(v):
        return {k: value for k, value in v.items() if k not in ("epss", "risk")}
    return sha(canonical([facts(match["vulnerability"]),
                          [facts(v) for v in match["relatedVulnerabilities"]],
                          match["matchDetails"]]))


def primary(item):
    return any(loc["path"] == "/var/lib/dpkg/status" and
               loc.get("annotations", {}).get("evidence") == "primary"
               for loc in item["locations"])


def files(fs, policy):
    expected = policy["files"]
    require(not any(name in fs.paths for name in FORBIDDEN), "Unexpected loader or service override")
    require({x for x in fs.paths if x.startswith(CONFIG_TREES)} ==
            {x for x in expected if x.startswith(CONFIG_TREES)}, "VEX configuration set changed")
    for path, target in policy["links"].items():
        number = fs.paths.get(path)
        require(number, "Missing VEX link " + path)
        node = fs.inode(number)
        require(stat.S_ISLNK(int.from_bytes(node[:2], "little")) and
                fs.length(number) == len(target) < 60 and
                node[40:40 + len(target)] == target.encode(), "Changed VEX link " + path)
    for path, digest in expected.items():
        h = hashlib.sha256()
        for data in fs.chunks(fs.file(path)):
            h.update(data)
        require(h.hexdigest() == digest, "Changed VEX evidence " + path)


def validate_scope(policy, catalog, now):
    start = datetime.fromisoformat(policy["reviewed_utc"])
    end = datetime.fromisoformat(policy["expires_utc"])
    require(start <= now < end <= start + timedelta(days=30), "VEX review expired or clock invalid")
    distro = catalog["distro"]
    require((distro["id"], distro["versionID"], distro["versionCodename"]) ==
            ("debian", "13", "trixie"), "VEX distribution changed")
    for name, pkg in policy["packages"].items():
        found = [a for a in catalog["artifacts"] if a["type"] == "deb" and a["name"] == name]
        require(len(found) == 1 and found[0]["purl"] == pkg["purl"] and
                found[0]["version"] == pkg["version"] and primary(found[0]) and
                found[0]["metadata"]["architecture"] == "arm64", "Changed VEX package " + name)


def decide(policy, catalog, matches, blocks, now, verify_files, vendor):
    reviewed, outstanding, notes = [], [], []
    if not blocks:
        return reviewed, outstanding, notes
    try:
        validate_scope(policy, catalog, now)
        verify_files()
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        return [], blocks[:], [str(exc)]
    counts = Counter((row["advisory"], row["package"]) for row in blocks)
    for row in blocks:
        cve, name = row["advisory"], row["package"]
        spec = policy["reviews"].get(cve, {})
        candidates = [m for m in matches if m["vulnerability"]["id"] == cve and
                      m["artifact"]["name"] == name]
        if (counts[cve, name] == len(candidates) == 1 and name in spec.get("packages", [])
                and row in policy["rows"] and spec["status"] == "not_affected"):
            match = candidates[0]
            item = match["artifact"]
            if (item["type"] == "deb" and item["version"] == row["version"] and primary(item)
                    and item["purl"] == policy["packages"][name]["purl"]
                    and vendor.get(cve) == spec["tracker_sha256"]
                    and advisory_hash(match) == spec["advisory_hashes"][name]):
                reviewed.append(row)
                continue
        outstanding.append(row)
        notes.append(f"No exact VEX review for {name} {cve}")
    return reviewed, outstanding, notes


def document(policy, digest, rows, timestamp):
    product = "urn:sha256:" + digest
    statements = []
    for cve in sorted({r["advisory"] for r in rows}):
        spec = policy["reviews"][cve]
        parts = sorted(policy["packages"][r["package"]]["purl"] for r in rows if r["advisory"] == cve)
        statements.append({"vulnerability": {"@id": spec["url"], "name": cve},
                           "products": [{"@id": product, "subcomponents": [{"@id": p} for p in parts]}],
                           "status": "not_affected", "justification": spec["justification"],
                           "status_notes": spec["basis"] + " Review expires " + policy["expires_utc"] + "."})
    doc = {"@context": "https://openvex.dev/ns/v0.2.0", "author": "Caribou Project",
           "timestamp": timestamp, "version": 1, "statements": statements}
    doc["@id"] = uuid.uuid5(uuid.NAMESPACE_URL, sha(canonical(doc))).urn
    return doc


def save(path, data):
    content = json.dumps(data, indent=2, sort_keys=True, allow_nan=False).encode() + b"\n"
    with path.open("xb") as stream:
        stream.write(content)
    return sha(content)


def adjudicate(fs, digest, report, output, vendor):
    policy = read_policy()
    raw = (output / "report.json").read_bytes()
    catalog = (output / "sbom.syft.json").read_bytes()
    grype = (output / "grype.json").read_bytes()
    blocks = [r for r in report["findings"] if r["blocked"]]
    require(re.fullmatch("[0-9a-f]{64}", digest) and report["image_sha256"] == digest and
            json.loads(raw) == report and sha(catalog) == report["sbom_sha256"] and
            sha(grype) == report["grype_sha256"] and len(blocks) == report["blocking_matches"] and
            report["decision"] == ("BLOCK" if blocks else "PASS"), "Mismatched VEX source evidence")
    now = datetime.now(timezone.utc)
    accepted, left, notes = decide(policy, json.loads(catalog), json.loads(grype)["matches"],
                                   blocks, now, lambda: files(fs, policy), vendor)
    stamp = now.isoformat()
    doc_hash = None
    if accepted:
        doc_hash = save(output / "openvex.json", document(policy, digest, accepted, stamp))
    decision = dict(image_sha256=digest, sbom_sha256=sha(catalog), grype_sha256=sha(grype),
                    report_sha256=sha(raw), policy_sha256=POLICY_SHA256, openvex_sha256=doc_hash,
                    raw_decision=report["decision"], checked_utc=stamp, expires_utc=policy["expires_utc"],
                    not_affected=accepted, remaining=left, reasons=notes, decision="BLOCK" if left else "PASS")
    save(output / "vex-decision.json", decision)
    return decision


def verify_receipt(output, report, catalog, result, findings, now, vendor):
    """Monitor only. Revalidate a successful full-image receipt. Never issue one from an SBOM."""
    policy = read_policy()
    receipt = json.loads((output / "vex-decision.json").read_bytes())
    digest = report["image_sha256"]
    doc = (output / "openvex.json").read_bytes()
    stamp = receipt["checked_utc"]
    require(receipt["decision"] == "PASS" and receipt["raw_decision"] == report["decision"] == "BLOCK"
            and not receipt["remaining"] and not receipt["reasons"]
            and receipt["image_sha256"] == digest and receipt["policy_sha256"] == POLICY_SHA256
            and receipt["expires_utc"] == policy["expires_utc"]
            and datetime.fromisoformat(report["scanned_utc"]) <= datetime.fromisoformat(stamp) <= now
            and receipt["report_sha256"] == sha((output / "report.json").read_bytes())
            and receipt["sbom_sha256"] == report["sbom_sha256"] == sha(catalog)
            and receipt["grype_sha256"] == report["grype_sha256"] == sha((output / "grype.json").read_bytes())
            and receipt["openvex_sha256"] == sha(doc)
            and json.loads((output / "upstream-review.json").read_bytes())["image_sha256"] == digest,
            "Missing or inconsistent full-image VEX receipt")
    previous = [row for row in report["findings"] if row["blocked"]]
    require(previous and receipt["not_affected"] == previous and
            json.loads(doc) == document(policy, digest, previous, stamp), "Changed VEX statement")
    current = [row for row in findings if row["blocked"]]
    require(previous == current, "Blocking matches changed, run full image verification")
    # Files were checked by the original image verifier. This path is diagnostic only.
    checked, left, notes = decide(policy, json.loads(catalog), result["matches"], current, now, lambda: None, vendor)
    require(checked == previous and not left and not notes, "VEX evidence changed or expired")
    return {"not_affected": len(checked), "expires_utc": policy["expires_utc"],
            "covered": [[r["package"], r["advisory"]] for r in checked],
            "openvex_sha256": sha(doc), "scope": "monitor only, full scan required before release"}

"""Offline release and advisory comparison for the pinned Matter runtime.

Inputs are separately fetched bytes. This module never loads Node, updates the
runtime, or claims that a version match proves a reachable vulnerability.
"""
from datetime import date, timedelta
import json
import re


# The branch vulnerability page does not carry support dates. Review this
# lifecycle pin against https://openssl-library.org/policies/releasestrat/
# before adding another branch or accepting a changed OpenSSL release line.
SSL_EOL = {"3.5": date(2030, 4, 8)}
NUM = r"(?:0|[1-9][0-9]*)"
SEMVER = rf"{NUM}\.{NUM}\.{NUM}"
CVE = r"CVE-[0-9]{4}-[0-9]{4,}"
OPEN_REVIEWS = {"CVE-2026-120664", "CVE-2026-95690"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def version(value):
    require(isinstance(value, str) and re.fullmatch(SEMVER, value), "Invalid runtime version")
    return tuple(map(int, value.split(".")))


def display(value):
    return ".".join(map(str, value))


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "Duplicate upstream JSON key")
    return obj


def parse(feeds, name, expected):
    value = feeds.get(name)
    require(isinstance(value, bytes) and value, f"Missing {name} feed bytes")
    if expected is str:
        return value.decode("utf-8")
    result = json.loads(value, object_pairs_hook=unique)
    require(isinstance(result, expected) and result, f"Invalid {name} feed shape")
    return result


def lifecycle(name, end, today, reasons):
    if today >= end:
        reasons.append(f"{name} reached end of support on {end}. Replace the runtime.")
    elif today + timedelta(days=90) >= end:
        reasons.append(f"{name} support ends on {end}. Plan a supported replacement.")


def releases(installed, records, name, reasons):
    require(installed in records, f"{name} installed release missing. Check feed completeness.")
    security = [v for v in records if records[v]]
    require(security, f"No {name} security releases in the selected branch")
    latest, latest_security = max(records), max(security)
    if latest_security > installed:
        reasons.append(f"Review {name} security update {display(latest_security)}.")
    if latest > max(installed, latest_security):
        reasons.append(f"Review newer {name} release {display(latest)}.")
    return {"installed": display(installed), "latest": display(latest),
            "latest_security": display(latest_security)}


def core_catalogue(catalogue, installed):
    """Recognize only the observed Node core grammar. Never guess at new ranges."""
    major = installed[0]
    through = []
    affected = set()
    require(set(catalogue) == {str(n) for n in range(1, len(catalogue) + 1)},
            "Missing or unfamiliar Node core catalogue keys")
    for key, item in catalogue.items():
        ids = item["cve"]
        require(isinstance(ids, list) and all(re.fullmatch(CVE, c) for c in ids),
                f"Invalid Node core advisory ID in {key}")
        branches = []
        for raw in item["vulnerable"].split("||"):
            part = raw.strip()
            # These older range forms occur only on obsolete Node branches.
            if part in {"^7.1.0", "0.10.x", "0.12.x", ">=6.0.0 <6.2.0", "8.5.0",
                        "^4.8.2", "^6.10.2", "9.7.x", "<= 10"} and major > 10:
                continue
            require(re.fullmatch(rf"{NUM}\.x", part), f"Unsupported Node core range in {key}")
            branches.append(int(part.split(".")[0]))
        if major not in branches:
            continue
        fixes = []
        for raw in item["patched"].split("||"):
            text = raw.strip()
            require(text.startswith("^"), f"Review Node core patch range in {key}")
            fixed = version(text[1:])
            if fixed[0] == major:
                fixes.append(fixed)
        require(len(fixes) == 1, f"Unclear Node core fix for advisory {key}")
        through.extend(fixes)
        if installed < fixes[0]:
            affected.update(ids or [f"node-core-{key}"])
    require(through, "Node catalogue contains no supported ranges for this major")
    return max(through), sorted(affected)


def node_summary(feeds, installed, ssl, today, reasons):
    major = f"v{installed[0]}"
    schedule = parse(feeds, "nodelts", dict)[major]
    start, end = date.fromisoformat(schedule["start"]), date.fromisoformat(schedule["end"])
    require(start <= today and start < end, "Invalid Node lifecycle dates")
    lifecycle("Node " + major, end, today, reasons)
    records = {}
    for row in parse(feeds, "node", list):
        tag = row["version"]
        require(re.fullmatch(rf"v{SEMVER}(?:-[a-zA-Z0-9.-]+)?", tag), "Invalid Node release tag")
        if not tag.startswith(major + ".") or "-" in tag:
            continue
        key = version(tag[1:])
        require(key not in records and type(row["security"]) is bool
                and start <= date.fromisoformat(row["date"]) <= today, "Invalid Node release row")
        records[key] = row["security"]
        if key == installed:
            require(version(row["openssl"]) == ssl, "Node index and embedded OpenSSL disagree")
            require(isinstance(row["files"], list) and "linux-arm64" in row["files"],
                    "Node index lacks installed Linux ARM64 release")
    result = releases(installed, records, "Node", reasons)
    through, affected = core_catalogue(parse(feeds, "nodev", dict), installed)
    if affected:
        reasons.append("Review Node core version matches " + ", ".join(affected) + ".")
    require(through in records, "Node catalogue points to a missing release. Refresh both feeds.")
    lag = through < version(result["latest_security"])
    coverage = ("Node core catalogue trails security releases. Review intervening Node security notices."
                if lag else "Core catalogue alone cannot establish complete advisory coverage.")
    if lag:
        reasons.append(coverage)
    return dict(result, eol=end.isoformat(), affected=affected,
                catalogue_through=display(through), coverage=coverage)


def ssl_ranges(page, branch, installed):
    """Require a complete per-branch advisory page with explicit affected ranges."""
    require(re.search(r"<title>\s*Vulnerabilities " + re.escape(branch)
                      + r"\s*\| OpenSSL Library\s*</title>", page)
            and page.rstrip().endswith("</html>"), "Wrong OpenSSL branch or incomplete page")
    blocks = re.split(r'<h2 id="(' + CVE + r')">\1</h2>', page)
    ids = blocks[1::2]
    require(ids and len(ids) == len(set(ids)) == page.count(">Affected</span>")
            and set(ids) == set(re.findall(CVE, page)), "Incomplete or duplicate OpenSSL advisories")
    affected = {}
    for cve, body in zip(ids, blocks[2::2]):
        field = re.search(r">Affected</span>.*?<ul>(.*?)</ul>", body, re.S)
        require(field, f"Missing OpenSSL ranges for {cve}")
        items = re.findall(r"<li>\s*from (\S+) before (\S+)\s*</li>", field[1])
        require(items and len(items) == field[1].count("<li"), f"Unknown OpenSSL range for {cve}")
        matches = [(version(lo), version(hi)) for lo, hi in items if lo.startswith(branch + ".")]
        require(len(matches) == 1 and matches[0][0] < matches[0][1]
                and matches[0][1][:2] == installed[:2], f"Check OpenSSL branch range for {cve}")
        lo, hi = matches[0]
        if cve in OPEN_REVIEWS:
            require((lo, hi) == ((3, 5, 0), (3, 5, 11)), f"Recheck changed OpenSSL range for {cve}")
        if lo <= installed < hi:
            affected[cve] = display(hi)
    require(OPEN_REVIEWS.issubset(ids), "Missing reviewed 3.5 advisory. Check OpenSSL page completeness.")
    return dict(sorted(affected.items()))


def ssl_summary(feeds, installed, today, reasons):
    branch = display(installed[:2])
    require(branch in SSL_EOL, f"Review OpenSSL lifecycle for unsupported branch {branch}")
    end = SSL_EOL[branch]
    lifecycle("Embedded OpenSSL " + branch, end, today, reasons)
    records = {}
    prefix = "openssl-" + branch + "."
    for row in parse(feeds, "sslrepo", list):
        tag = row["tag_name"]
        require(re.fullmatch(rf"openssl-{SEMVER}(?:-[a-zA-Z0-9.-]+)?", tag) and type(row["draft"]) is bool
                and type(row["prerelease"]) is bool, "Invalid OpenSSL release metadata")
        if not tag.startswith(prefix) or row["draft"] or row["prerelease"]:
            continue
        key = version(tag.removeprefix("openssl-"))
        require(key not in records and date.fromisoformat(row["published_at"][:10]) <= today,
                "Invalid OpenSSL publication date or duplicate tag")
        text = " ".join(row["body"].split()).lower()
        kind = re.match(r"openssl " + re.escape(display(key))
                        + r" is a (security patch|bug fix|feature) release\b", text)
        require(kind, f"Review OpenSSL release classification for {tag}")
        records[key] = kind[1] == "security patch"
    result = releases(installed, records, "embedded OpenSSL", reasons)
    affected = ssl_ranges(parse(feeds, "openssl", str), branch, installed)
    if affected:
        reasons.append("Review embedded OpenSSL version matches " + ", ".join(affected) + ".")
    return dict(result, eol=end.isoformat(), affected=list(affected), review=affected)


def delivery(feeds, node, ssl, today):
    """Offer release leads only. Never clear a finding or select a download."""
    current = version(node["installed"])
    branch = version(ssl["installed"])[:2]
    if not ssl["review"]:
        return {"status": "no current version match", "approval": False}
    goal = max(version(v) for v in ssl["review"].values())
    require(goal[:2] == branch, "Unexpected OpenSSL advisory branch")
    # The release feed includes several branches. Require the actual embedded
    # version to have its own final release, not just a higher version number.
    final = {version(row["tag_name"][8:]) for row in parse(feeds, "sslrepo", list)
             if not (row["draft"] or row["prerelease"])
             and re.fullmatch(rf"openssl-{SEMVER}", row["tag_name"])}
    fixes = sorted(v for v in final if v[:2] == branch and v >= goal)
    supported = today < min(date.fromisoformat(i["eol"]) for i in (node, ssl))
    options = {}
    unconfirmed = []
    for row in parse(feeds, "node", list):
        tag = row["version"]
        # node_summary has checked release dates, duplicate rows and the installed pair.
        if not tag.startswith(f"v{current[0]}.") or "-" in tag:
            continue
        new = version(tag[1:])
        if new <= current:
            continue
        files = row["files"]
        require(isinstance(files, list) and files and all(isinstance(a, str) and a for a in files)
                and len(files) == len(set(files)), "Bad Node release platform list")
        embedded = version(row["openssl"])
        if "linux-arm64" not in files or embedded[:2] != branch or embedded < goal:
            continue
        if embedded not in final:
            unconfirmed.append(display(new))
            continue
        if supported:
            options[new] = {"node": display(new), "openssl": display(embedded)}
    if not supported:
        state = "lifecycle review required"
    elif options:
        state = "runtime candidate for verification"
    elif unconfirmed:
        state = "check Node and OpenSSL release evidence"
    elif fixes:
        state = "waiting for a matching Linux ARM64 Node build"
    else:
        state = "waiting for a listed OpenSSL release"
    return {"status": state, "approval": False, "advisory_target": display(goal),
            "first_listed_fix": display(fixes[0]) if fixes else None,
            "first_node_candidate": options[min(options)] if options else None,
            "latest_node_candidate": options[max(options)] if options else None,
            "unconfirmed_node_versions": sorted(unconfirmed, key=version)}


def summarize(feeds: dict[str, bytes], components: dict, today: date) -> dict:
    """Compare sealed component versions to independent release and advisory feeds."""
    require(type(today) is date, "Runtime monitor requires a calendar date")
    reasons = []
    try:
        node = version(components["node_version"])
        ssl = version(components["openssl_version"])
        report = {"node": node_summary(feeds, node, ssl, today, reasons),
                  "openssl": ssl_summary(feeds, ssl, today, reasons), "reasons": reasons}
        report["openssl_delivery"] = delivery(feeds, report["node"], report["openssl"], today)
        return report
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, OverflowError) as exc:
        raise ValueError(f"Incomplete runtime evidence. Review Node and OpenSSL feeds: {exc}") from exc

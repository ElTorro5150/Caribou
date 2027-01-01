"""Read public upstream metadata only. Never execute or install downloaded content."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import re
import urllib.request

from pathlib import Path
import runpy
import tempfile

SOURCE = Path(__file__).resolve().parents[1]


def load_json(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


REPO = "https://github.com/FrameOS/frameos"
API = "https://api.github.com/repos/FrameOS/frameos/"
gate = runpy.run_path(str(SOURCE / "image/orange-pi-4-pro/upstream_security.py"))
FIREFOX = gate["FIREFOX"]
TRACKERS = {name: gate["TRACKER_ROOT"] + name for name in ("libheif", *FIREFOX.values())}
TRACKER = TRACKERS["libheif"]
BASE = "c4aa43beae820167b46eda60ea605ce26f61af05"
SHA = re.compile("[a-f0-9]{40}")
# Triage clues only. Matching a message does not establish applicability, and
# nonmatching commits still require a manual review before rebasing the runtime.
KEYWORDS = re.compile(
    r"\b(?:CVE-\d+|GHSA-|security|vulnerab\w*|advisory|XSS|SSRF|CSRF|RCE|DoS|"
    r"exploit\w*|authentication|authorization|unauthe\w*|privilege\w*|"
    r"traversal|hardening|harden\w*|sandbox\w*|injection|symlink\w*|"
    r"unauthor\w*|bypass\w*|overflow|use.after.free|denial.of.service|timing.attack)\b",
    re.I,
)


def provenance():
    data = load_json(SOURCE / "build/frameos-source-provenance.json")
    require(data["upstream"] == REPO and data["upstreamBase"] in {BASE, BASE[:8]}
            and SHA.fullmatch(data["revision"]), "FrameOS provenance has changed. Recheck the pin")
    return data["revision"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Review changed advisory endpoint")


def download(url):
    require(url.startswith(API) or url in TRACKERS.values() or url in gate["VEX_URLS"].values(),
            "Unapproved endpoint")
    headers = {"User-Agent": "Caribou-source-monitor", "Cache-Control": "no-cache"}
    if url.startswith(API):
        headers["Accept"] = "application/vnd.github+json"
    request = urllib.request.Request(url, headers=headers)
    # Direct verified HTTPS only. No browser credentials, proxy registry or redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    with opener.open(request, timeout=25) as response:
        require(response.status == 200, "Advisory download failed")
        age = datetime.now(timezone.utc) - parsedate_to_datetime(response.headers["Date"])
        require(abs(age) < timedelta(hours=1), "Check the clock and advisory response date")
        limit = 32 * 1024 * 1024 if url.startswith(API) else 1024 * 1024
        data = response.read(limit + 1)
        require(0 < len(data) <= limit, "Unexpected advisory response size")
        return data, response.headers.get("Link", "")


def github(path):
    data, links = download(API + path)
    return json.loads(data), 'rel="next"' in links


def public_text(message, size=200):
    return " ".join(message.split())[:size]


def frameos(fetch=github):
    latest, _ = fetch("releases/latest")
    tag = latest["tag_name"]
    require(re.fullmatch(r"v?[\d.]+(?:[-+][A-Za-z0-9.-]+)?", tag) and not latest["draft"]
            and not latest["prerelease"], "Unexpected release metadata")
    head = fetch("commits/HEAD")[0]["sha"]
    released = fetch("commits/" + tag)[0]["sha"]
    require(SHA.fullmatch(head) and SHA.fullmatch(released), "Invalid FrameOS revision")
    # Query once and pin the comparison to an immutable tip across every page.
    public, more = fetch("security-advisories?per_page=100")
    require(isinstance(public, list) and not more, "Incomplete advisory list")
    advisories = []
    for entry in public:
        require(re.fullmatch(r"GHSA-[a-z0-9-]+", entry["ghsa_id"]), "Unknown advisory format")
        advisories.append({"id": entry["ghsa_id"], "summary": public_text(entry["summary"]),
                           "severity": entry["severity"], "updated": entry["updated_at"]})
    seen, candidates = set(), []
    expected = None
    for page in range(1, 41):
        data, more = fetch(f"compare/{BASE}...{head}?per_page=100&page={page}")
        require(data["base_commit"]["sha"] == BASE and data["merge_base_commit"]["sha"] == BASE
                and data["status"] in ("ahead", "identical") and data["behind_by"] == 0,
                "FrameOS no longer descends from the reviewed base")
        if expected is None:
            expected = data["total_commits"]
        require(data["total_commits"] == data["ahead_by"] == expected, "Inconsistent commit count")
        for row in data["commits"]:
            sha, commit = row["sha"], row["commit"]
            require(SHA.fullmatch(sha) and sha != BASE and sha not in seen, "Duplicate or invalid commit")
            seen.add(sha)
            message = commit["message"]
            if KEYWORDS.search(message):
                candidates.append({"sha": sha, "date": commit["committer"]["date"],
                                   "title": public_text(message.splitlines()[0]),
                                   "url": f"{REPO}/commit/{sha}"})
        if not more:
            break
    require(not more and len(seen) == expected and (head == BASE or head in seen),
            "Incomplete FrameOS comparison. Check rate limits or page bounds")
    require(released in seen or released == BASE, "Latest release is outside the compared commit range")
    return {"base": BASE, "head": head, "release": tag, "release_sha": released,
            "published": latest["published_at"], "commits_ahead": expected,
            "comparison": f"{REPO}/compare/{BASE}...{head}", "advisories": advisories,
            "possible_security_changes": candidates}


class Tables(HTMLParser):
    """Identify rows by table heading and column label, never by distro position."""
    def __init__(self):
        super().__init__()
        self.rows = {}
        self.title = self.heading = ""
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "th", "td"):
            self.cell = ""
        if tag == "tr":
            self.row = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "th", "td"):
            value = " ".join(self.cell.split())
            self.cell = None
            if tag == "h1":
                self.title = value
            elif tag == "h2":
                self.heading = value
            else:
                self.row.append(value)
        if tag == "tr":
            self.rows.setdefault(self.heading, []).append(self.row)


def debian(data, source="libheif"):
    require(source in TRACKERS, "Unknown source package")
    view = Tables()
    view.feed(data.decode("utf-8"))
    view.close()
    require(view.title == "Information on source package " + source, "Unexpected Debian source tracker")
    rows = view.rows["Available versions"]
    require(rows[0] == ["Release", "Version"] and "Resolved issues" in view.rows,
            "Incomplete Debian security tracker")
    versions = {}
    for name, version in rows[1:]:
        if name in ("trixie", "trixie (security)"):
            require(name not in versions, "Duplicate Debian version")
            versions[name] = version
    require("trixie" in versions and all(re.fullmatch(r"[a-zA-Z0-9.:+~-]+", v) for v in versions.values()),
            "Missing or invalid Debian 13 versions")
    review = []
    for heading, rows in view.rows.items():
        if heading in ("Available versions", "Resolved issues", "Security announcements"):
            continue
        require(heading in ("Open issues", "Open unimportant issues") and rows[0][0] == "Bug"
                and rows[0][-1] == "Description", "Review changed Debian tracker layout")
        require(rows[0].count("trixie") == 1, "Expected one Debian 13 issue column")
        column = rows[0].index("trixie")
        for row in rows[1:]:
            require(len(row) == len(rows[0]), "Incomplete Debian security tracker issue")
            if row[column] != "fixed":
                review.append({"id": row[0], "status": row[column], "summary": public_text(row[-1]),
                               "section": heading})
    announcements = [row[0] for row in view.rows["Security announcements"][1:] if row[0].startswith("DSA-")]
    require(announcements, "Missing Debian security announcements")
    return {"source": TRACKERS[source], "versions": versions, "open_for_trixie": review,
            "security_announcements": announcements}


def firefox():
    # Fetch all three pages before replacing the single timestamped browser snapshot.
    return {binary: debian(download(TRACKERS[source])[0], source) for binary, source in FIREFOX.items()}


def vex():
    return {cve: gate["advisory_digest"](cve, download(url)[0]) for cve, url in gate["VEX_URLS"].items()}


def refresh(folder):
    provenance()
    snapshots = {"frameos": frameos(), "libheif": debian(download(TRACKER)[0]), "firefox": firefox(), "vex": vex()}
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, overview in snapshots.items():
        body = dict(source=name, collected_utc=datetime.now(timezone.utc).isoformat(), summary=overview)
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf8") as temp:
            json.dump(dict(evidence=body, sha256=gate["digest"](body)), temp, indent=2)
            temp.write("\n")
        Path(temp.name).replace(folder / (name + ".json"))
    result = gate["evaluate"](folder)
    print("FrameOS", result["frameos"]["release"], result["frameos"]["commits_ahead"], "commits ahead")
    print("Debian libheif", result["decoder_version"])
    print("Debian Firefox ESR and dependencies", result["browser_versions"])
    print("Review all three reports before approving a release.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Private host report directory")
    refresh(parser.parse_args().folder)

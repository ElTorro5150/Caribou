"""Check private host evidence from the public FrameOS and Debian feeds."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy

SOURCE = Path(__file__).resolve().parents[2]
AGE = timedelta(hours=26)
FIREFOX = {"firefox-esr": "firefox-esr", "libvpx9": "libvpx", "libevent-2.1-7t64": "libevent"}
TRACKER_ROOT = "https://security-tracker.debian.org/tracker/source-package/"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


VEX_URLS = {cve: "https://security-tracker.debian.org/tracker/" + cve
            for cve in ("CVE-2023-5217", "CVE-2026-123158")}


def advisory_digest(cve, data):
    """Fingerprint the vendor analysis and relevant Trixie rows, excluding page chrome."""
    import html
    page = data.decode("utf8")
    require(cve in VEX_URLS and f"<h1>{cve}</h1>" in page, "Wrong Debian VEX advisory")
    def text(markup):
        return " ".join(html.unescape(re.sub("<[^>]+>", " ", markup)).split())
    notes = re.findall(r"<h2>Notes</h2>\s*<pre>(.*?)</pre>", page, re.S)
    rows = [text(t) for t in re.findall(r"<tr[^>]*>.*?</tr>", page, re.S | re.I)]
    descriptions = [r for r in rows if r.startswith("Description ")]
    # Other software, such as Chromium and Thunderbird, shares the libvpx advisory.
    relevant = {"firefox-esr", "libvpx"} if cve == "CVE-2023-5217" else {"openssh"}
    trixie = {name: [] for name in relevant}
    package = None
    for row in rows:
        if "(PTS)" in row or "( PTS )" in row:
            package = row.split()[0]
        if package in relevant and "trixie" in row:
            trixie[package].append(row)
    require(len(notes) == len(descriptions) == 1 and text(notes[0]) and all(trixie.values()),
            "Missing Debian VEX notes, description or distribution rows")
    return digest([cve, descriptions[0], text(notes[0]), trixie])


def read(directory, name, now):
    path = directory / (name + ".json")
    require(path.is_file() and not path.is_symlink(), "Missing upstream evidence for " + name)
    record = json.loads(path.read_bytes())
    item = record["evidence"]
    require(item["source"] == name and digest(item) == record["sha256"], "Corrupt " + name + " evidence")
    age = now - datetime.fromisoformat(item["collected_utc"])
    require(-timedelta(minutes=5) <= age <= AGE, "Refresh " + name + " security evidence")
    return item["summary"]


def browser_reference(sources):
    """Compare named Debian source records with binary versions, never trust HTML as install input."""
    require(isinstance(sources, dict) and sources.keys() == FIREFOX.keys(),
            "Incomplete Firefox ESR tracker evidence")
    refs = {}
    for binary, source in FIREFOX.items():
        record = sources[binary]
        require(record["source"] == TRACKER_ROOT + source and isinstance(record["open_for_trixie"], list)
                and record["security_announcements"], "Wrong browser tracker for " + binary)
        versions = record["versions"]
        require("trixie" in versions and versions.keys() <= {"trixie", "trixie (security)"}
                and all(re.fullmatch(r"[a-zA-Z0-9.:+~-]{1,100}", v) for v in versions.values()),
                "Unexpected browser versions for " + binary)
        refs[binary] = versions.get("trixie (security)", versions["trixie"])
    return refs


def browser_pins():
    pins = runpy.run_path(str(Path(__file__).resolve().parent / "os-fixes/stage.py"))["pins"]()
    entries = [p for p in pins["packages"] if p["name"] in FIREFOX]
    require(len(entries) == len(FIREFOX) and all(p["arch"] == "arm64" for p in entries),
            "Incomplete Firefox ESR package pins")
    return {p["name"]: p["version"] for p in entries}


def evaluate(folder=None, now=None):
    directory = folder or Path(os.environ.get("CARIBOU_UPSTREAM_DIR", SOURCE.parent / "monitor"))
    now = now or datetime.now(timezone.utc)
    frame = read(directory, "frameos", now)
    heif = read(directory, "libheif", now)
    pin = json.loads((SOURCE / "build/frameos-source-provenance.json").read_bytes())
    decoder = json.loads((SOURCE / "image/orange-pi-4-pro/heif-components.json").read_bytes())
    require(all(re.fullmatch("[a-f0-9]{40}", frame[k]) for k in ("base", "head", "release_sha"))
            and pin["upstream"] == "https://github.com/FrameOS/frameos"
            and pin["upstreamBase"] in (frame["base"], frame["base"][:8])
            and frame["comparison"] == pin["upstream"] + "/compare/" + frame["base"] + "..." + frame["head"]
            and type(frame["commits_ahead"]) is int and frame["commits_ahead"] >= 0
            and isinstance(frame["advisories"], list) and isinstance(frame["possible_security_changes"], list),
            "FrameOS comparison does not match the source pin")
    require(heif["source"] == "https://security-tracker.debian.org/tracker/source-package/libheif"
            and isinstance(heif["open_for_trixie"], list), "Missing Debian tracker results")
    versions = heif["versions"]
    require(versions.get("trixie (security)", versions["trixie"]) == decoder["version"],
            "Debian's current reference differs from the private HEIF bundle. Review and re-pin it.")
    vex = read(directory, "vex", now)
    require(set(vex) == set(VEX_URLS) and all(re.fullmatch("[a-f0-9]{64}", v) for v in vex.values()),
            "Incomplete VEX vendor evidence")
    firefox = read(directory, "firefox", now)
    references = browser_reference(firefox)
    require(references == browser_pins(), "Debian Firefox ESR or dependency changed. Review signed ARM64 packages.")
    return dict(frameos=frame, libheif=heif, source=pin, decoder_version=decoder["version"],
                firefox=firefox, browser_versions=references, vex=vex)


def review(record, output, digest_hex):
    """Preserve review details with the exact artifact. No automatic approval of upstream code."""
    report = dict(image_sha256=digest_hex, inputs_sha256=digest(record), evidence=record,
                  scope="Manual FrameOS, firmware and embedded dependency review required before publication.")
    (output / "upstream-review.json").write_text(json.dumps(report, indent=2) + "\n", "utf8")
    print("UPSTREAM_EVIDENCE=PASS (manual release review required)", flush=True)

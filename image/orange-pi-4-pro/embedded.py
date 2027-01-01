"""Supplement the package scan with the known SQLite and OpenSSL in Caribou's pinned Node.
Static component tracking, separate from Grype findings and VEX. Never start a shipped executable here.
"""
from pathlib import Path
import hashlib
import json

NODE = "b8f5804352b9aa4f85b08680b5f0f9d98b3fa1f8962ba6666b81bc9d4e1bc04d"
SQLITE = b"2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76"
FLAGS = (b"ENABLE_FTS5", b"ENABLE_SESSION", b"sqlite3session_create", b"sqlite3changeset_apply")


# Reviewed 2026-12-29. Recheck both feeds before release.
# 3.54.1 overlaps these published version descriptions on the Debian sqlite3
# tracker. The groups are review prompts, including conditional extensions.
# A missing marker is never a finding disposition. This is a dated supplement,
# not a substitute for an advisory refresh on every shipped digest.
SQLITE_SCOPE = {
    "FTS5": (152923, 154739, 154740, 154741, 154742, 156330, 159452, 159458, 159504, 161338, 161339),
    "FTS3_or_FTS4": (156333, 156334),
    "RTREE": (156328,),
    "RBU": (159456,),
    "SESSION": (159503,),
    "engine": (156329, 156331, 159451, 159453, 159502),
    "optional_or_tooling": (156327, 156332, 156335, 159445, 159446, 159447, 159448,
                             159449, 159450, 159454, 159455, 159457, 159459, 159460),
}


def sqlite_scope(data):
    groups = {key: ["CVE-2026-" + str(i) for i in ids] for key, ids in SQLITE_SCOPE.items()}
    queue = sorted(i for ids in groups.values() for i in ids)
    if len(queue) != 35 or len(set(queue)) != 35:
        raise ValueError("Review dated SQLite queue")
    features = [f for f in ("FTS5", "SESSION", "FTS3", "RTREE", "RBU")
                if b"\0ENABLE_" + f.encode("ascii") + b"\0" in data]
    if len(features) != 5:
        raise ValueError("Review compile-option markers")
    return dict(sqlite_features=features, review_sqlite=queue, sqlite_review_groups=groups,
                sqlite_review_scope="3.55-era version descriptions including optional tooling. "
                                    "Review component presence and reachability before disposition.",
                sqlite_review_source="https://security-tracker.debian.org/tracker/source-package/sqlite3")


def inventory(root, digest):
    app = root / "opt/caribou-matter"
    paths = list(app.glob("*/node"))
    if len(paths) != 1:
        raise ValueError("Review embedded runtimes before changing the number of Matter installations")
    node = paths[0]
    if node.resolve(strict=True) != node.absolute() or node.stat().st_size != 123456600:
        raise ValueError("Unexpected Matter runtime layout or size")
    data = node.read_bytes()
    if hashlib.sha256(data).hexdigest() != NODE:
        raise ValueError("Re-inventory SQLite and OpenSSL on Node upgrade")
    if data.count(SQLITE) != 2 or any(flag not in data for flag in FLAGS):
        raise ValueError("Review compiled Node features")
    return dict(image_sha256=digest, runtime=node.relative_to(root).as_posix(), node_sha256=NODE,
                node_version="24.24.0", sqlite_version="3.54.1", sqlite_source=SQLITE.decode("ascii"),
                **sqlite_scope(data), openssl_version="3.5.10",
                review_openssl=["CVE-2026-107495", "CVE-2026-120664", "CVE-2026-133887", "CVE-2026-136763", "CVE-2026-72896", "CVE-2026-95690"],
                evidence="Pinned runtime and version matches. Check reachability and current advisories separately.",
                status="REVIEW")


def record(output, data):
    with (output / "embedded-runtime.json").open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    print("EMBEDDED_RUNTIME_REVIEW", data["sqlite_version"], data["openssl_version"],
          *data["review_sqlite"], *data["review_openssl"], flush=True)

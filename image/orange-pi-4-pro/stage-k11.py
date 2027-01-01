"""Install one reviewed kernel set on the disposable factory loop disk only.

The source tar preserves case on Windows. No archive names are extracted by
tar and no part of this writer is installed on the appliance.
"""
from pathlib import Path
import hashlib
import io
import json
import os
import runpy
import stat
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
OLD = "6.6.98-sun60iw2"
NEW = OLD + "-caribou.k11"
BASE = "usr/lib/modules/"
ARCHIVE = "5284ab7140b9ac7158007b0fdbc474069592132b7ac18294bdee22456743e396"
RECEIPT = "196f05f6d47dbb9c47008f63bd679c78cfbd19fe8190eb09f35b33e073a275be"
DONOR_MODULES = "9894bf5b44625ffc8d36e800922c6a8e5da6aca8c3e65e6eb7a0af24e596fab3"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def receipt():
    raw = (HERE / "k11.json").read_bytes()
    need(sha(raw) == RECEIPT, "Unreviewed K11 receipt")
    data = json.loads(raw)
    pins = data["members"]
    need(data["kernel"] == NEW and len(pins) == 337 and
         sum(p.endswith(".ko") for p in pins) == 321, "Incomplete K11 set")
    return pins


def check_image(system, recovery):
    pins = {p: h for p, h in receipt().items() if p.startswith(BASE)}
    for fs in (system, recovery):
        actual = set()
        for name, number in fs.paths.items():
            if not name.startswith(BASE):
                continue
            node = fs.inode(number)
            mode = int.from_bytes(node[:2], "little")
            need(name.split("/")[3] == NEW, "Stale kernel directory " + name)
            if stat.S_ISDIR(mode):
                continue
            need(name in pins and stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o644 and
                 node[2:4] == node[120:122] == b"\0\0" and
                 sha(b"".join(fs.chunks(number))) == pins[name], "Unexpected K11 file " + name)
            actual.add(name)
        need(actual == pins.keys(), "Missing K11 files")
    print("OFFLINE_K11_MODULES=PASS")



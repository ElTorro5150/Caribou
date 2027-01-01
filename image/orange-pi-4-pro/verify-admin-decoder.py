"""Validate the 2.2 Beta 1 owner and upload decoder on the builder and after resets."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


UNITS = {
    "caribou-calendar-sync.service": ("User", "Group"),
    "caribou-matter.service": ("User", "Group"),
    "caribou-startup-splash.service": ("User",),
    "steve-backup.service": ("User", "Group"),
    "steve-system-control.socket": ("SocketGroup",),
    "steve-tailnet-control.service": ("Group",),
    "steve5150-app.service": ("User", "Group"),
    "steve5150-tailnet.service": ("User", "Group"),
    "steveos-frameos-smoke.service": ("User", "Group"),
    "steveos-weather-refresh.service": ("User", "Group"),
    "steveos-weather.service": ("User", "Group"),
}
VERSION = "1.23.7-2~deb13u1"
TOOLS = "/srv/frameos/tools/heif-modern-v1"
REVIEWED = "4bc3cbe64bf18461b92401c18036a997508035da436c1fc1b977d7224cb6bb38"
WRAPPER = "1ea403407c103f78bbbb6e69f816024b27dd8a2f8d646cb093caea519fac0a01"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def account_policy(read):
    tables = {}
    for key in ("passwd", "group", "shadow", "gshadow"):
        rows = [line.split(b":") for line in read("etc/" + key).splitlines()]
        require(all(row[0] != b"steve" for row in rows), "Old account in " + key)
        owners = [row for row in rows if row[0] == b"admin"]
        require(len(owners) == 1, "Expected one admin in " + key)
        tables[key] = owners[0]
        if key in ("group", "gshadow"):
            require(all(b"steve" not in field.split(b",") for row in rows for field in row[3:]),
                    "Stale group member")
            require(any(row[0] == b"sudo" and b"admin" in row[3].split(b",") for row in rows),
                    "Missing administrator sudo group")
    user = tables["passwd"]
    require(int(user[2]) > 0 and int(user[3]) > 0 and user[3] == tables["group"][2]
            and user[5:] == [b"/home/admin", b"/bin/bash"], "Unexpected admin profile")
    ssh = read("etc/ssh/sshd_config.d/20-steveos.conf")
    require(re.findall(rb"(?im)^\s*AllowUsers[ \t]+([^\n]+)", ssh) == [b"admin"],
            "Unexpected SSH policy")
    for action in ("poweroff", "reboot"):
        rule = read("etc/sudoers.d/90-steveos-" + action).strip()
        require(rule == b"admin ALL=(root) NOPASSWD: /usr/bin/systemctl " + action.encode(),
                "Unexpected power rule")
    for unit, directives in UNITS.items():
        lines = read("etc/systemd/system/" + unit).splitlines()
        for directive in directives:
            prefix = directive.encode() + b"="
            require([line for line in lines if line.startswith(prefix)] == [prefix + b"admin"],
                    "Unexpected owner in " + unit)
    setup = read("usr/local/libexec/steveos-owner-setup")
    require(b"/usr/bin/passwd admin" in setup and b"/usr/bin/passwd -S admin" in setup,
            "Wrong console fallback")
    require(b'admin:{password}' in read("usr/local/libexec/steveos-owner-touch.py"),
            "Wrong touch setup target")


def decoder_policy(read, manifest):
    spec = json.loads(manifest)
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    require(hashlib.sha256(canonical).hexdigest() == REVIEWED and spec["version"] == VERSION,
            "Unreviewed decoder manifest")
    require(hashlib.sha256(read("usr/bin/flock")).hexdigest() == "27b9fb0c1691e39498cefc4fe2fba863ef71fa13be1a86056ea8cff5fc06840a",
            "Unexpected HEIF serialization helper")
    require(hashlib.sha256(read("srv/frameos/tools/heif-convert")).hexdigest() == WRAPPER,
            "Unexpected decoder launcher")
    for name, expected in spec["files"].items():
        data = read(TOOLS[1:] + "/" + name)
        require(hashlib.sha256(data).hexdigest() == expected, "Unexpected decoder file " + name)


def check_root(root, manifest):
    require(sys.platform == "linux" and os.geteuid() == 0 and root.is_absolute()
            and root.resolve(strict=True) == root and root.is_mount()
            and root.stat().st_dev != Path("/").stat().st_dev
            and not (root / "etc/passwd").samefile("/etc/passwd")
            and not (root / "proc/1").exists(), "Use the isolated builder's mounted test copy")

    def read(name):
        path = root / name
        require(path.resolve(strict=True) == path and path.is_file(), "Unsafe path " + name)
        return path.read_bytes()

    require(not os.path.lexists(root / "home/steve") and (root / "home/admin").is_dir(),
            "Wrong owner home")
    account_policy(read)
    decoder_policy(read, manifest.read_bytes())
    command = ["chroot", "--userspec=admin:admin", "--groups=", str(root), "/usr/bin/env", "-i",
               "PATH=/usr/bin:/bin", "LD_LIBRARY_PATH=" + TOOLS + "/lib",
               "LIBHEIF_PLUGIN_PATH=" + TOOLS + "/plugins"]
    binary = TOOLS + "/bin/heif-dec"

    def output(*args):
        return subprocess.check_output([*command, *args], stderr=subprocess.STDOUT,
                                       timeout=30, text=True)

    linked = output("/lib/ld-linux-aarch64.so.1", "--list", binary)
    require("libheif.so.1 => " + TOOLS + "/lib/libheif.so.1 " in linked, "Wrong library path")
    version = output(binary, "--version")
    require(re.search(r"(?<![0-9.])1\.23\.7(?![0-9.])", version), "Wrong heif-dec version")
    # Both the builder and each reset test exercise the resource policy as admin.
    # Set the limits only in a child. The verifier and uploader retain their own limits.
    probe = (
        "import resource as r,sys\n"
        "limits = [(r.RLIMIT_CPU,25),(r.RLIMIT_CORE,0),(r.RLIMIT_AS,2147483648),"
        "(r.RLIMIT_FSIZE,536870912)]\n"
        "sys.exit(1) if any(r.getrlimit(k)!=(v,v) for k,v in limits) else print('LIMITS_OK')"
    )
    limits = ("--cpu=25:25", "--core=0:0", "--as=2147483648:2147483648",
              "--fsize=536870912:536870912")
    require(output("/usr/bin/prlimit", *limits, "--", "/usr/bin/python3", "-I", "-B", "-c", probe)
            .strip() == "LIMITS_OK", "HEIF CPU, memory, file size or core limits missing")
    print("ADMIN_DECODER_LIMITS=PASS", flush=True)
    print("ADMIN_DECODER=PASS admin " + VERSION, flush=True)


if __name__ == "__main__":
    check_root(Path(sys.argv[1]), Path(sys.argv[2]))

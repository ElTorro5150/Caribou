"""Host-side change detection for reviewed library entry points in factory images."""
import hashlib
import json
from pathlib import Path
import stat

BASE = "opt/caribou-matter/"
RELEASE = "49acee8e10bcf201a125"
UNIT = "etc/systemd/system/caribou-matter.service"
ENABLE = "etc/systemd/system/multi-user.target.wants/caribou-matter.service"
MANIFEST = "9223bd846e1a22e17f3df04a28c0d479a3d5e5219092f2e6ca7b9586e3cdee4c"
POLICY = "051496af3bc3003c67b3684a54e4d8e91d09c66288a23717fa48080bb8a24b2d"


def require(value, name):
    if not value:
        raise ValueError("Recheck library exposure for " + name)


def digest(fs, name, limit):
    inode = fs.paths[name]
    raw = fs.inode(inode)
    mode = int.from_bytes(raw[:2], "little")
    require(stat.S_ISREG(mode) and 0 < fs.length(inode) <= limit, name)
    h = hashlib.sha256()
    for chunk in fs.chunks(inode):
        h.update(chunk)
    return h.hexdigest()


def verify_manifest(files):
    data = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    require(len(files) == 27821 and hashlib.sha256(data).hexdigest() == MANIFEST, "Matter tree")


def expected_link(fs, name, target):
    node = fs.inode(fs.paths[name])
    require(stat.S_ISLNK(int.from_bytes(node[:2], "little"))
            and int.from_bytes(node[4:8], "little") == len(target)
            and node[40:40 + len(target)] == target.encode("ascii"), name)


def check_paths(paths, rescue):
    for name in paths:
        if name.startswith(("usr/lib/systemd/", "etc/systemd/", "usr/local/lib/systemd/",
                            "run/systemd/", "lib/systemd/")):
            if name in (UNIT, ENABLE) and not rescue:
                continue
            require("caribou-matter.service" not in name and
                    not {"service.d", "caribou-.service.d"}.intersection(name.split("/")), name)
        require(not (rescue and name.startswith(BASE)), "separate rescue Matter runtime")
        # A shell completion or Python package can also be named sqlite3.
        if name.rsplit("/",1)[0].split("/")[-1] in ("bin", "sbin", "libexec"):
            require(not name.endswith(("/heif-enc", "/sqlite3")), name)


def check_image(system, recovery):
    data = Path(__file__).with_name("library_pins.json").read_bytes()
    require(hashlib.sha256(data).hexdigest() == POLICY, "library reference data")
    roles = json.loads(data)
    for role, fs in [("system", system), ("rescue", recovery)]:
        check_paths(fs.paths, role == "rescue")
        for name, sha in roles[role].items():
            require(digest(fs, name, 32 << 20) == sha, name)
    expected_link(system, ENABLE, "../caribou-matter.service")
    expected_link(system, BASE + "current", RELEASE)
    files = {}
    root = BASE + RELEASE + "/"
    for name, ino in system.paths.items():
        if not name.startswith(BASE) or name == BASE + "current":
            continue
        mode = int.from_bytes(system.inode(ino)[:2], "little")
        if name == BASE + RELEASE:
            require(stat.S_ISDIR(mode), name)
            continue
        require(name.startswith(root), name)
        if stat.S_ISDIR(mode):
            continue
        rel = name[len(root):]
        if system.length(ino) == 0:
            require(stat.S_ISREG(mode), name)
            files[rel] = hashlib.sha256(b"").hexdigest()
        else:
            files[rel] = digest(system, name, (200 if rel == "node" else 16) << 20)
    verify_manifest(files)
    return dict(matter_files=len(files), system_pins=len(roles["system"]), rescue_pins=len(roles["rescue"]))

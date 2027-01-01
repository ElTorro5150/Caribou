"""Additional host-side guard for a factory image. No writes or guest execution."""
import hashlib
import json
from pathlib import Path
import re
import stat

HERE = Path(__file__).resolve().parent
PINS = "fe67e5c932d3b56f21e1bb8e2906b80bcc0c6d7a3ac015aa2fedf8771c9da911"
PREFIX = "opt/steveos/frameos-smoke/"
STATE = "var/lib/steveos-frameos-smoke/"
MEDIA = {"ffmpeg", "ffplay", "ffprobe", "mpv", "mplayer", "vlc", "avconv", "gst-launch-1.0"}
DROPINS = {"service.d", "steveos-.service.d", "steveos-init-.service.d",
           "steveos-init-frameos-.service.d", "steveos-frameos-.service.d"}


def need(test, label):
    if not test:
        raise ValueError("FrameOS factory profile requires review: " + label)


def pins():
    data = (HERE / "profile-pins.json").read_bytes()
    need(hashlib.sha256(data).hexdigest() == PINS, "pin file")
    return json.loads(data)


def blocked_path(path, known):
    if path in known:
        return False
    if path.startswith((PREFIX, STATE)):
        return True
    if path.startswith(("usr/lib/systemd/", "usr/local/lib/systemd/", "etc/systemd/", "lib/systemd/", "run/systemd/")):
        if "frameos" in path or set(path.split("/")) & DROPINS:
            return True
    name = path.rsplit("/", 1)[-1]
    if name in MEDIA and path.startswith(("bin/", "sbin/", "usr/bin/", "usr/sbin/", "usr/local/", "opt/")):
        return True
    return name.startswith(("libavformat.so", "libavcodec.so", "libmpv.so"))


def check_image(fs):
    known = pins()
    paths = set(fs.paths)
    need(known.keys() <= paths, "missing reviewed path")
    need(not any(blocked_path(p, known) for p in paths), "state, helper or service inventory")
    for path, expected in known.items():
        ino = fs.paths[path]
        inode = fs.inode(ino)
        field = lambda off: int.from_bytes(inode[off:off+2], "little")
        mode = field(0)
        owner = field(2) + (field(120) << 16)
        group = field(24) + (field(122) << 16)
        need([oct(mode), owner, group] == expected[:3], "file type or permissions")
        if stat.S_ISREG(mode):
            h = hashlib.sha256()
            for part in fs.chunks(ino):
                h.update(part)
            need(h.hexdigest() == expected[3], "factory files")
        elif stat.S_ISLNK(mode):
            size = int.from_bytes(inode[4:8], "little")
            need(0 < size <= 60 and inode[40:40+size] == expected[3].encode("ascii"), "symbolic link")
        else:
            need(stat.S_ISDIR(mode) and expected[3] is None, "directory")
    for path in paths:
        if not path.endswith(".service") or not path.startswith(("etc/systemd/", "usr/lib/systemd/")):
            continue
        if stat.S_ISREG(int.from_bytes(fs.inode(fs.paths[path])[:2], "little")):
            need(not re.search(rb"(?m)^\s*Exec\S*=.*\bframeos\s+setup\b", fs.content(path)), "native setup invocation")
    return len(known)


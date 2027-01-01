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
NEW = OLD + "-caribou.k10"
BASE = "usr/lib/modules/"
ARCHIVE = "4ccf80d9b722c3b0b7d5d5682130d4b7dfa5e56f07952b62189970cb79680781"
RECEIPT = "afdb375e87aede4e666115a94291a2986eb401713e04123499a134d876f7a080"
DONOR_MODULES = "9894bf5b44625ffc8d36e800922c6a8e5da6aca8c3e65e6eb7a0af24e596fab3"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def receipt():
    raw = (HERE / "k10.json").read_bytes()
    need(sha(raw) == RECEIPT, "Unreviewed K10 receipt")
    data = json.loads(raw)
    pins = data["members"]
    need(data["kernel"] == NEW and len(pins) == 337 and
         sum(p.endswith(".ko") for p in pins) == 321, "Incomplete K10 set")
    return pins


def members(blob):
    need(sha(blob) == ARCHIVE, "Unreviewed K10 archive")
    pins = receipt()
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:") as src:
        files = src.getmembers()
        need([item.name for item in files] == ["HOLD.json"] + ["components/" + p for p in sorted(pins)]
             and all(item.isfile() and item.mode == 0o644 for item in files), "Wrong K10 archive layout")
        need(sha(src.extractfile(files[0]).read()) == RECEIPT, "Wrong packaged K10 receipt")
        for path, item in zip(sorted(pins), files[1:]):
            body = src.extractfile(item).read()
            need(sha(body) == pins[path], "K10 digest mismatch " + path)
            yield path, body


def payload(inputs):
    path = inputs / "CaribouK10/boot-modules.tar"
    need(path.resolve(strict=True) == path and path.is_file(), "Unsafe K10 input path")
    blob = path.read_bytes()
    for _ in members(blob):
        pass
    return {"boot-modules.tar": blob, "k10.json": (HERE / "k10.json").read_bytes()}


def module_files(root):
    parent = root / BASE
    need(parent.resolve(strict=True) == parent and parent.is_dir(), "Invalid modules parent")
    result = {}
    for path in parent.rglob("*"):
        info = path.lstat()
        need(not path.is_symlink() and info.st_dev == parent.stat().st_dev, "Redirected module entry")
        if stat.S_ISDIR(info.st_mode):
            continue
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == 0,
             "Unexpected module file " + str(path))
        result[path.relative_to(root).as_posix()] = sha(path.read_bytes())
    return result


def validate_donor(files):
    need(len(files) == 332 and sha(json.dumps(files, sort_keys=True).encode()) == DONOR_MODULES,
         "Unrecognized donor module inventory")
    need(files[BASE + OLD + "/updates/steveos/hid-multitouch.ko"] ==
         "d057597b03d504f04bee8cd40f4b40bf1e4bf20cac016ed7fe8075c328085249" and
         files[BASE + OLD + "/updates/tun.ko"] ==
         "2e7143ae765ae8be0f28577fed8855a4a07e337ce0cc4af8a9509f90f92be04a", "Wrong donor drivers")


def check_modules(root):
    pins = receipt()
    need({p.name for p in (root / BASE).iterdir()} == {NEW}, "Unexpected module tree")
    need(module_files(root) == {k: v for k, v in pins.items() if k.startswith(BASE)},
         "Mismatched K10 module set")


def verify(root):
    pins = receipt()
    check_modules(root)
    for name, pin in pins.items():
        if name.startswith("boot/"):
            path = root / name
            need(path.resolve(strict=True) == path and sha(path.read_bytes()) == pin, "Wrong boot file " + name)
    need(os.readlink(root / "boot/uInitrd") == "uInitrd-" + NEW and
         os.readlink(root / "boot/dtb") == "dtb-" + OLD, "Wrong K10 links")
    need(all(not os.path.lexists(root / ("boot/" + s + OLD)) for s in ("config-", "uInitrd-")),
         "Stale boot file")


def install(root):
    need(os.name == "posix" and os.geteuid() == 0 and root.is_absolute()
         and root.name == "stage-system" and root.resolve(strict=True) == root and root.is_mount()
         and root.is_relative_to("/mnt/steve-factory-build"), "Private offline factory copy required")
    device = subprocess.check_output(["findmnt", "-nro", "SOURCE", "--target", str(root)], text=True).strip()
    need(device.startswith("/dev/loop") and device[9:].isdigit(), "Expected a loop disk")
    backing = Path("/sys/class/block") / Path(device).name / "loop/backing_file"
    need(Path(backing.read_text().strip()).resolve(strict=True) == root.parent / "system.ext4"
         and not (root / "etc/machine-id").read_bytes() and
         (root / "var/lib/steveos-first-run/pending").is_file() and
         not os.path.lexists(root / "var/lib/steveos/owner-ready"), "Unexpected system disk")
    need((root / "boot").resolve() == root / "boot" and
         all((root / p).stat().st_dev == root.stat().st_dev for p in ("boot", BASE)), "Nested mount")
    cloud = runpy.run_path(str(HERE / "retire-cloud-kernel.py"))
    for name, pin in cloud["BOARD_FILES"].items():
        path = root / name
        need(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1
             and sha(path.read_bytes()) == pin, "Unexpected donor boot file " + name)
    for name, link in cloud["LINKS"].items():
        need(os.readlink(root / name) == link, "Unexpected donor boot link")
    need({p.name for p in (root / BASE).iterdir()} == {OLD}, "Expected only the donor tree")
    donor = module_files(root)
    validate_donor(donor)
    blob = (HERE / "boot-modules.tar").read_bytes()
    os.umask(0o022)
    for name, data in members(blob):
        target = root / name if name != "boot/uImage" else root / "boot/uImage.k10-new"
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(data)
    (root / "boot/uImage.k10-new").replace(root / "boot/uImage")
    (root / "boot/uInitrd.k10-new").symlink_to("uInitrd-" + NEW)
    (root / "boot/uInitrd.k10-new").replace(root / "boot/uInitrd")
    # Only remove known originals from the isolated loop copy. Fail on any extra file.
    for name in ("boot/uInitrd-" + OLD, "boot/config-" + OLD, *donor):
        (root / name).unlink()
    old = root / BASE / OLD
    for folder in sorted(old.rglob("*"), reverse=True):
        folder.rmdir()
    old.rmdir()
    verify(root)
    print("FACTORY_K10_KERNEL=" + NEW, flush=True)
    print("FACTORY_K10_ARCHIVE=" + ARCHIVE, flush=True)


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
                 sha(b"".join(fs.chunks(number))) == pins[name], "Unexpected K10 file " + name)
            actual.add(name)
        need(actual == pins.keys(), "Missing K10 files")
    print("OFFLINE_K10_MODULES=PASS")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify", "rescue"):
        raise SystemExit("Expected install, verify or rescue and a mounted stage")
    {"install": install, "verify": verify, "rescue": check_modules}[sys.argv[1]](Path(sys.argv[2]))
    print("CARIBOU_K10_" + sys.argv[1].upper() + "=PASS", flush=True)


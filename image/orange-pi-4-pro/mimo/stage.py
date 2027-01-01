"""Pinned Orange Pi 4 Pro display and audio files for an offline image only."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
KERNEL = "6.6.98-sun60iw2-caribou.k13"
MODULES = "usr/lib/modules/" + KERNEL + "/"
PINS = {
    # Pin the inspected early boot archive. It must not load stale touch or TUN modules.
    "boot/uInitrd-" + KERNEL: "3428802f9e1565dca2b46dcbeafafa310af7ea376d717cb1e7f9939bce769273",
    "boot/uImage": "e02958afb9eaca4bf351e5245578530eccf555db7a65289a1994d081a0ae8da6",
    "boot/config-" + KERNEL: "b1358caffc11c607faab98a21114fda9607f6b3bd5e4bb7bf4e0af6084c842da",
}
DRIVERS = {
    "udl.ko": "4a977398038e4bfe287a21fa6561afbbc8d41e071fedf1c06af6dbb37ff26a42",
    "drm_shmem_helper.ko": "8896bf3de42e6f11ce91ddda6903bc0133faec2e23ad8ac1e6a7497b7ced4e3a",
}
# The kernel stage verifies the two predecessors and installs all four K13 drivers.
REPLACEMENTS = {
    "updates/steveos/hid-multitouch.ko": "15cc482f375c9221e3fabb8dc81197480b0a395ae9ac00d051298ec412df032d",
    "updates/tun.ko": "a89511c1f5b4640f5bbf13b2fc8b264355e0f47477eb3e6588b7fcab47a3cd9e",
}
FILES = json.loads((SOURCE / "manifest.json").read_bytes())
PUCK = "caribou-puck.service"
PUCK_LINK = "etc/systemd/system/multi-user.target.wants/" + PUCK
PUCK_UNIT = "etc/systemd/system/" + PUCK
PUCK_FILES = (PUCK_UNIT, "usr/local/libexec/caribou-puck.py", "usr/local/libexec/caribou-puck-mic.py",
              "usr/local/libexec/caribou-volume-overlay.py")
PUCK_CONFIG = ("etc/tmpfiles.d/caribou-audio.conf",
               "etc/systemd/system/steveos-menu-power@.service.d/40-caribou-audio.conf")
AUDIO_STATE = ("var/lib/caribou-audio/volume.json", "var/lib/caribou-audio/puck-mic-muted")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def kernel_check(chunks):
    for name, pin in PINS.items():
        h = hashlib.sha256()
        for block in chunks(name):
            h.update(block)
        require(h.hexdigest() == pin, "Unsupported Orange Pi kernel " + name)


def require_puck_files():
    for rel in PUCK_FILES + PUCK_CONFIG:
        row = FILES.get(rel)
        require(row and row["helper"] is False and row["previous"] is None and row["mode"] == 0o644,
                "Missing or invalid puck file " + rel)


def payload():
    data = {f: (SOURCE / f).read_bytes().replace(b"\r\n", b"\n") for f in ("stage.py", "manifest.json")}
    require_puck_files()
    for name, pin in DRIVERS.items():
        require(FILES[MODULES + "updates/caribou/" + name]["sha256"] == pin, "Wrong module pin")
    for name, previous in REPLACEMENTS.items():
        row = FILES[MODULES + name]
        require(row["previous"] == previous and row["sha256"] != previous
                and not row["helper"] and row["mode"] == 0o644, "Invalid board driver replacement " + name)
    for rel, row in FILES.items():
        require((rel in {MODULES + name for name in REPLACEMENTS} or rel.startswith(("etc/systemd/system/", "etc/tmpfiles.d/", "etc/modules-load.d/",
                                "usr/local/libexec/", MODULES + "updates/caribou/")))
                and ".." not in Path(rel).parts and "\\" not in rel and row["mode"] in (0o644, 0o755),
                "Invalid display path " + rel)
        if row["helper"]:
            continue  # Installed from the existing helpers directory. Verified below.
        name = "root/" + rel
        path = SOURCE / name
        if rel in PUCK_FILES:
            # The host keeps these next to caribou-cowbell.py. The guest receives
            # exactly one pinned copy in the ordinary Mimo root tree.
            original = SOURCE.parent / Path(rel).name
            require(os.path.lexists(original) != os.path.lexists(path), "Missing or duplicate puck input " + rel)
            if os.path.lexists(original):
                path = original
            require(path.resolve() == path and path.is_file(), "Unsafe puck input " + rel)
        blob = path.read_bytes()
        if not rel.endswith(".ko"):
            blob = blob.replace(b"\r\n", b"\n")
        require(hashlib.sha256(blob).hexdigest() == row["sha256"], "Payload mismatch " + rel)
        if rel.endswith((".py", "/steve-hdmi-power")):
            compile(blob, rel, "exec")
        data[name] = blob
    return data


def check_replacements(read):
    dependencies = read(MODULES + "modules.dep").splitlines()
    for name, previous in REPLACEMENTS.items():
        path = MODULES + name
        data = read(path)
        pin = FILES[path]["sha256"]
        require(pin != previous and hashlib.sha256(data).hexdigest() == pin, "Stale board driver " + path)
        require(data.startswith(b"\x7fELF\x02\x01") and int.from_bytes(data[18:20], "little") == 183
                and b"vermagic=" + KERNEL.encode() + b" " in data, "Driver ABI mismatch " + path)
        require(name.encode() + b":" in dependencies, "Missing board driver index " + path)


def check(read):
    require_puck_files()
    check_replacements(read)
    for rel, row in FILES.items():
        require(hashlib.sha256(read(rel)).hexdigest() == row["sha256"], "Incorrect display or audio file " + rel)
    require(b"updates/caribou/udl.ko: updates/caribou/drm_shmem_helper.ko"
            in read(MODULES + "modules.dep").splitlines(), "Unexpected UDL dependency")
    require(b"alias usb:v17E9p*d*dc*dsc*dp*icFFisc00ip00in* udl"
            in read(MODULES + "modules.alias").splitlines(), "No DisplayLink hotplug mapping")
    for path in ("opt/steveos/frameos-smoke/scenes.json", "usr/local/libexec/steveos-menu-power.py"):
        require(b"settings-volume-key" in read(path), "Missing volume UI in " + path)


def offline(root):
    require(os.name == "posix" and root.is_absolute() and root == root.resolve(strict=True)
            and root != Path("/") and root.is_mount(), "Expected a mounted offline filesystem")


def safe_file(path, mode=None):
    info = path.lstat()
    require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and info.st_nlink == 1 and not info.st_mode & 0o022
            and (mode is None or stat.S_IMODE(info.st_mode) == mode), "Unsafe image file " + str(path))


def stage(root, boot=None):
    offline(root)
    runpy.run_path(str(SOURCE.parent / "release-version.py"))["check"](root)
    require((root / "var/lib/steveos-first-run/pending").is_file()
            and not (root / "var/lib/steveos/owner-ready").exists()
            and not any(os.path.lexists(root / path) for path in AUDIO_STATE), "Expected unprovisioned Caribou image")
    link = root / PUCK_LINK
    directory = link.parent.lstat()
    require(stat.S_ISDIR(directory.st_mode) and link.parent.resolve() == link.parent
            and directory.st_uid == 0 and not directory.st_mode & 0o022, "Unsafe service link directory")
    kernel_check(lambda name: [(root / name).read_bytes()])
    safe_file(root / "usr/local/libexec/steve-display-schedule.py")
    if boot is not None:
        offline(boot)
        require(boot != root, "Separate boot mount required")
        kernel_check(lambda name: [(boot / name).read_bytes()])
        require(not os.path.lexists(link), "Unexpected existing puck startup link")
        packed = payload()
        for rel, row in FILES.items():
            path = root / rel
            require(path.resolve() == path, "Unsafe link " + rel)
            if rel.startswith(MODULES):
                safe_file(path, row["mode"])
                require(path.read_bytes() == packed["root/" + rel], "Wrong staged K13 driver " + rel)
            elif row["previous"] or row["helper"]:
                safe_file(path)
                require(hashlib.sha256(path.read_bytes()).hexdigest() == (row["previous"] or row["sha256"]),
                        "Unexpected base file " + rel)
            else:
                require(not os.path.lexists(path), "Unexpected existing path " + rel)
        os.umask(0o022)
        for rel, row in FILES.items():
            if row["helper"] or rel.startswith(MODULES):
                continue
            path = root / rel
            path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                f.write(packed["root/" + rel])
                os.fchmod(f.fileno(), row["mode"])
            os.replace(f.name, path)
        link.symlink_to("../" + PUCK)
        # The signed-off tar already contains depmod output. Resolve aliases
        # and dependencies without rewriting the pinned binary indexes.
        for module in ("udl", "hid_multitouch", "tun"):
            result = subprocess.run(["chroot", str(root), "/usr/sbin/modprobe", "--show-depends",
                                     "-S", KERNEL, module], capture_output=True, check=True, timeout=60)
            expected = ("drm_shmem_helper.ko", "udl.ko") if module == "udl" else (
                "tun.ko" if module == "tun" else "hid-multitouch.ko",)
            paths = [line.split()[1] for line in result.stdout.decode().splitlines() if line.startswith("insmod ")]
            require(tuple(Path(p).name for p in paths) == expected and
                    all("/lib/modules/" + KERNEL + "/updates/" in p for p in paths), "Inconsistent " + module)
        probe = subprocess.run(["chroot", str(root), "/usr/local/libexec/steve-hdmi-power"],
                               capture_output=True, timeout=30)
        require(probe.returncode == 1 and probe.stderr.strip() == b"Usage: steve-hdmi-power -s 0|1",
                "Display power helper failed its no-device startup check")
    for rel, row in FILES.items():
        safe_file(root / rel, row["mode"])
    require(link.is_symlink() and os.readlink(link) == "../" + PUCK and link.lstat().st_uid == 0,
            "Invalid puck startup link")
    check(lambda rel: (root / rel).read_bytes())
    print("CARIBOU_PUCK=PASS")
    print("CARIBOU_HID_TUN=PASS")
    print("CARIBOU_MIMO_AUDIO=PASS")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "install":
        stage(Path(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == "verify":
        stage(Path(sys.argv[2]))
    else:
        raise SystemExit("Expected install SYSTEM BOOT or verify SYSTEM.")

"""Retire only the pinned cloud kernel in the disposable Orange Pi factory copy.

Run after the signed package transaction and before /boot is duplicated. This is
never an in-place update. A failed transaction discards the entire staged build.
"""
import hashlib
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import time


SELF = Path(__file__).resolve()
STAGE = runpy.run_path(str(SELF.parent / "os-fixes/stage.py"))
require, digest = STAGE["require"], STAGE["file_digest"]
STATUS = STAGE["STATUS"]
BOARD = "6.6.98-sun60iw2"
CLOUD = "6.12.117+deb13-cloud-arm64"
META = "linux-image-cloud-arm64"
IMAGE = "linux-image-" + CLOUD
TARGETS = (META, IMAGE)
VERSION = ("6.12.117-1", "arm64")
GRUB = "boot/grub/grub.cfg"
APT = "var/lib/apt/extended_states"
AUTO = f"Package: {IMAGE}\nArchitecture: arm64\nAuto-Installed: 1\n\n".encode()
APT_AFTER = "409606bc736428b4e4b957d0a3b58e4d9fe3c02278ae98848f634b521fce4ab6"
BOARD_FILES = {
    "boot/uImage": "32cc4db5491a37154a582629c45bbc75a2beff2418ad8ede109bfc7aabd33950",
    "boot/uInitrd-" + BOARD: "4f44fb49c8a9b31b4fb4cd5c0761d31f695947c55e666b25b7fc61c78e91f476",
    "boot/config-" + BOARD: "496b843f53923a4d623ced063ac1ec32f925cb9f9a474526094b1496cf6f37e7",
}
LINKS = {"boot/uInitrd": "uInitrd-" + BOARD, "boot/dtb": "dtb-" + BOARD}
# Neither the Debian-generated initramfs nor its obsolete GRUB menu is a
# package file. The pinned postrm hook deletes the former. The latter names
# only the cloud kernel, would otherwise trigger update-grub and is discarded.
GONE = {GRUB, *("boot/" + name + "-" + CLOUD for name in ("initrd.img", "System.map", "config", "vmlinuz"))}
PINS = {
    **BOARD_FILES,
    GRUB: "d6b903279b9bfebfdc2ac1c9178392a40320b577c3a32bb9c3cb8a8ccf29cadc",
    "boot/boot.scr": "b272df561bb358b0e2376e45fe30b92c695f76d19ef334894283ecf7b659d722",
    "boot/initrd.img-" + CLOUD: "f1b3ba49ad77d597ad535bf7968503c90f177381aa0b2ccf1bc74e4bd87ac068",
    "var/lib/dpkg/info/" + META + ".list": "12e2266d6554e60ac3ae7a8adf7138702b6d0d4a00bbc516f52ab2cdf8f45ab9",
    "var/lib/dpkg/info/" + IMAGE + ".list": "187ff83d0be07e62d03481770971d8232f1f996413a75748d2e708bde7cf6a35",
    "var/lib/dpkg/info/" + IMAGE + ".prerm": "c81af8175171c02a127d050945bab705fd184898fffe9817f99fbe6140b3391d",
    "var/lib/dpkg/info/" + IMAGE + ".postrm": "ccea794905aec9fa43a28510704ec6be9168e0d19c9c9b426745eb123897f43e",
    "etc/kernel-img.conf": "49777217216e73eeac863a7f5dbba064e8a2fd76d64e7075f40bab14371c89c2",
    "etc/kernel/postrm.d/initramfs-tools": "5aef93ee15289f82eed181cacd7a88a7672395d7b3c61d24d5f4f114608efd91",
    "etc/kernel/postrm.d/zz-update-grub": "e35c9b73e608042a6a30ef3e9a053d61257cb0ed113a979d3e880e6618345e19",
    "usr/sbin/update-initramfs": "9fee81418917854dd5de2420e7b40d80ad7ad89011a3d9ad8413b5588f46f8a9",
    "usr/bin/linux-run-hooks": "518b767051c05ee163f7ba316c054eb46c438360a659280e6e1f9a0bcd069f29",
    "usr/bin/linux-update-symlinks": "4b20c414747306790d5a9ec5e3d8e72b9943a1a334646b843a5ba2013398903f",
    "usr/bin/linux-check-removal": "4a4c364fa4560065531d13532239205b8a905189859559197d8da36fdb8248f6",
    **{"var/lib/dpkg/info/" + META + "." + phase: "f260391bc6d362b04180684ede46d1fb8ace35c9940e3ce74b97e2fedb490b50"
       for phase in ("prerm", "postrm")},
}


def plan(data):
    before = STAGE["inventory"](data)
    records = STAGE["records"](data)
    require({n for n in before if n.startswith("linux-image-")} == set(TARGETS),
            "Unexpected kernel package set")
    for n in TARGETS:
        r = records[n]
        require(before[n] == VERSION and r["Priority"] == "optional"
                and r.get("Protected", "no") == "no" and r.get("Essential", "no") == "no",
                "Kernel package pin changed: " + n)
    require(records[META]["Depends"] == f"{IMAGE} (= {VERSION[0]})", "Unexpected cloud kernel dependency")
    return {n: v for n, v in before.items() if n not in TARGETS}


def trim_auto(data):
    result = data.replace(AUTO, b"")
    require(data.count(AUTO) == 1 and hashlib.sha256(result).hexdigest() == APT_AFTER,
            "Review APT auto-installed state before changing it")
    return result


def guard(root):
    require(os.geteuid() == 0 and root.is_absolute() and root.resolve(strict=True) == root
            and root.name == "stage-system" and root.is_mount()
            and root.is_relative_to("/mnt/steve-factory-build"), "Private mounted factory copy required")
    device = subprocess.check_output(["findmnt", "-nro", "SOURCE", "--target", str(root)], text=True).strip()
    require(re.fullmatch(r"/dev/loop[0-9]+", device), "Expected loop device")
    backing = Path("/sys/class/block") / Path(device).name / "loop/backing_file"
    require(Path(backing.read_text().strip()).resolve(strict=True) == root.parent / "system.ext4",
            "Wrong backing file")
    for name in ("etc/grub.d/enable_cloud", "var/lib/steveos/owner-ready", "var/lib/dbus/machine-id",
                 "boot/vmlinuz", "vmlinuz", "initrd.img", "boot/initrd.img"):
        require(not os.path.lexists(root / name), "Unexpected target marker " + name)
    require(not (root / "etc/machine-id").read_bytes() and (root / "var/lib/steveos-first-run/pending").is_file(),
            "Only an unprovisioned stage is permitted")
    for rel, pin in PINS.items():
        p = root / rel
        require(p.resolve(strict=True) == p and digest(p) == pin, "Changed cloud retirement input " + rel)
    for rel, dest in LINKS.items():
        require(os.readlink(root / rel) == dest and (root / rel).exists(), "Missing vendor link " + rel)
    hooks = [str(h.relative_to(root)) for base in ("etc/kernel", "usr/share/kernel")
             for step in ("prerm.d", "postrm.d") for h in (root / base / step).glob("*")]
    require(sorted(hooks) == sorted(p for p in PINS if p.startswith("etc/kernel/")), "Unexpected kernel hooks")
    for rel in (APT, STATUS, GRUB):
        p = root / rel
        info = p.lstat()
        require(p.resolve() == p and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and info.st_nlink == 1 and not (info.st_mode & 0o022), "Unexpected file " + rel)
    trim_auto((root / APT).read_bytes())
    return plan((root / STATUS).read_bytes())


def transaction(root):
    require(os.getpid() == 1 and all(os.readlink("/proc/self/ns/" + ns) != os.readlink("/proc/1/ns/" + ns)
                                     for ns in ("mnt", "net", "pid")), "Private builder namespaces required")
    predicted = guard(root)
    # Reuse the signed updater's temporary /dev and /run with no physical
    # devices exposed. Release only its private read-only overlays on the
    # *copy* of /boot and /usr/lib/modules which dpkg has to modify.
    STAGE["isolated_mounts"](root)
    for path in ("boot", "usr/lib/modules"):
        STAGE["run"]("umount", "--", root / path)
    vendor = root / "usr/lib/modules" / BOARD
    require(vendor.is_dir() and vendor.resolve() == vendor, "Unexpected vendor module directory")
    STAGE["run"]("mount", "--bind", vendor, vendor)
    STAGE["run"]("mount", "-o", "remount,bind,ro,nosuid,nodev,noexec", vendor)

    def inside(*args, capture=False, timeout=180):
        env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", DEBIAN_FRONTEND="noninteractive",
                   LANG="C", LC_ALL="C", HOME="/root", SYSTEMD_OFFLINE="1", DPKG_COLORS="never")
        return subprocess.run(["chroot", str(root), *args], check=True, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE if capture else None, env=env, timeout=timeout).stdout

    dpkg = "/usr/bin/dpkg"
    require(not inside(dpkg, "--audit", capture=True).strip(), "Unclean package database")
    inside(dpkg, "--no-act", "--purge", *TARGETS)
    # No other boot configuration is touched. The normal Debian maintainer
    # scripts and dependency checks run inside the same isolated chroot.
    (root / GRUB).unlink()
    # Deleting the cloud module tree under ARM emulation can exceed the
    # 180s checks. Keep the purge bounded and discard the stage on failure.
    started = time.monotonic()
    inside(dpkg, "--log=/run/cloud-retire.log", "--purge", *TARGETS, timeout=600)
    print(f"FACTORY_CLOUD_DPKG_PURGE_SECONDS={time.monotonic() - started:.1f}", flush=True)
    apt = root / APT
    apt.write_bytes(trim_auto(apt.read_bytes()))
    require(not inside(dpkg, "--audit", capture=True).strip(), "Incomplete cloud retirement")
    require(STAGE["inventory"]((root / STATUS).read_bytes()) == predicted, "Unexpected package delta")
    inside("/usr/bin/apt-get", "-o", "Dir::Etc::sourcelist=-", "-o", "Dir::Etc::sourceparts=-",
           "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
           "--no-download", "--no-remove", "check")


def verify_paths(paths):
    unexpected = [p for p in paths if p in {GRUB, "initrd.img", "vmlinuz", "boot/vmlinuz", "boot/initrd.img"}
                  or ("cloud-arm64" in p and (p.startswith(("boot/", "usr/lib/modules/")) or "linux-image-" in p))]
    require(not unexpected, "Stale cloud artifacts: " + repr(unexpected[:3]))


def install(root):
    predicted = guard(root)
    keep = STAGE["stable_files"](root)
    for name in GONE:
        del keep[name]
    STAGE["run"]("unshare", "--mount", "--net", "--pid", "--fork", "--propagation", "private",
                 "--mount-proc=" + str(root / "proc"), "/usr/bin/python3", "-I", "-B", SELF, "_transaction", root)
    require(STAGE["stable_files"](root) == keep, "Unexpected boot, identity or account change")
    require(STAGE["inventory"]((root / STATUS).read_bytes()) == predicted, "Unexpected final package set")
    verify_paths(str(p.relative_to(root)) for rel in ("boot", "usr/lib/modules", "usr/lib", "var/lib/dpkg/info")
                 for p in (root / rel).glob("*cloud-arm64*"))
    print("FACTORY_CLOUD_KERNEL_RETIREMENT=PASS", flush=True)


# Preserve the original pre-purge guard. Only the final image carries K13.
K13 = runpy.run_path(str(SELF.parent / "stage-k13.py"))
OUTPUT_FILES = {p: pin for p, pin in K13["receipt"]().items() if p.startswith("boot/")}
# K13 manifest pins the trim43-compatible ramdisk directly.
OUTPUT_LINKS = {**LINKS, "boot/uInitrd": "uInitrd-" + K13["NEW"]}


def check_image(boot, system):
    """Final read-only verifier called after both ext4 inventories are available."""
    for fs in (boot, system):
        verify_paths(fs.paths)
        require(all("boot/" + s + BOARD not in fs.paths for s in ("config-", "uInitrd-")), "Stale vendor boot files")
        for path, expected in OUTPUT_FILES.items():
            h = hashlib.sha256()
            for chunk in fs.chunks(fs.file(path)):
                h.update(chunk)
            require(h.hexdigest() == expected, "Unexpected K13 boot bytes " + path)
        for path, dest in OUTPUT_LINKS.items():
            inode = fs.inode(fs.paths[path])
            require(stat.S_ISLNK(int.from_bytes(inode[:2], "little"))
                    and inode[40:40+len(dest)] == dest.encode() and fs.length(fs.paths[path]) == len(dest),
                    "Unexpected K13 boot link " + path)
    inventory = STAGE["inventory"](system.content(STATUS))
    require(not any(n.startswith("linux-image-") for n in inventory), "Cloud kernel still installed")
    require(hashlib.sha256(system.content(APT)).hexdigest() == APT_AFTER, "Wrong APT selection state")
    require("usr/lib/modules/" + K13["NEW"] + "/modules.dep" in system.paths, "K13 modules missing")
    print("OFFLINE_CLOUD_KERNEL_RETIREMENT=PASS")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "_transaction"):
        raise SystemExit("usage: retire-cloud-kernel.py install MOUNTED_FACTORY_COPY")
    {"install": install, "_transaction": transaction}[sys.argv[1]](Path(sys.argv[2]))

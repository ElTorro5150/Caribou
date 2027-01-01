"""Strict offline image install and matching reset/host checks. Never run on /."""
from pathlib import Path
import os
import runpy
import stat
import sys

SOURCE = Path(__file__).resolve().parent
LIB = "usr/local/libexec/caribou-updates"
UNITS = "etc/systemd/system"
TIMER = "caribou-updates.timer"
LINK = UNITS + "/timers.target.wants/" + TIMER
FILES = {
    **{name: LIB + "/" + name for name in ("client.py", "policy.py", "updater.py", "debian.py",
                                          "apt.conf", "security.conf", "security.sources")},
    "99caribou-periodic": "etc/apt/apt.conf.d/99caribou-periodic",
    "caribou-updates.conf": "etc/tmpfiles.d/caribou-updates.conf",
    "caribou-updates.service": UNITS + "/caribou-updates.service",
    TIMER: UNITS + "/" + TIMER,
    "65-caribou-updates.conf": UNITS + "/steveos-menu-power@.service.d/65-caribou-updates.conf",
    "65-caribou-broker-lock.conf": UNITS + "/steve-system-control@.service.d/65-caribou-broker-lock.conf",
}
REQUIRED = ("usr/bin/apt-get", "usr/bin/flock", "usr/bin/unattended-upgrade", "usr/bin/systemd-inhibit",
            "usr/share/keyrings/debian-archive-keyring.gpg", "usr/lib/python3/dist-packages/apt/__init__.py")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def payload():
    return {name: (SOURCE / name).read_bytes().replace(b"\r\n", b"\n") for name in (*FILES, "stage.py")}


def check(read):
    packaged = payload()
    for name, path in FILES.items():
        require(read(path) == packaged[name], "Unexpected Caribou updater file " + path)
    require(b"def trusted_file(" in read("srv/frameos/steve5150/app/steve5150/system_control.py"),
            "Missing CSMP trusted client check")
    require(b"/var/lib/steveos-ssmp/display_schedule.json" in read(UNITS + "/steve-display-schedule.service"),
            "Display schedule source has changed")
    require(b"ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steve-system-broker.py"
            in read(UNITS + "/steve-system-control@.service"), "Unexpected power broker")


def stage(root, install=False):
    require(os.name == "posix" and root.is_absolute() and root == root.resolve(strict=True)
            and root != Path("/") and os.path.ismount(root), "Expected a mounted offline root")
    runpy.run_path(str(SOURCE.parent / "release-version.py"))["check"](root)
    require((root / "var/lib/steveos-first-run/pending").is_file()
            and not (root / "var/lib/steveos/owner-ready").exists()
            and not (root / "var/lib/caribou-updates").exists(), "Expected unprovisioned system")
    for name in REQUIRED:
        require((root / name).is_file(), "Missing package dependency " + name)
    if install:
        packed = payload()
        for name, rel in FILES.items():
            target = root / rel
            require(target.resolve() == target, "Unexpected link " + rel)
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            with target.open("xb") as f:
                f.write(packed[name])
                os.fchmod(f.fileno(), 0o644)
        (root / LIB).chmod(0o755)
        (root / LINK).symlink_to("../" + TIMER)
    for rel in FILES.values():
        path = root / rel
        info = path.lstat()
        require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and stat.S_IMODE(info.st_mode) == 0o644, "Unsafe updater file " + rel)
    require((root / LINK).is_symlink() and (root / LINK).readlink() == Path("../" + TIMER),
            "Update timer is not enabled")
    check(lambda path: (root / path).read_bytes())
    print("CARIBOU_SECURITY_UPDATES=PASS")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify"):
        raise SystemExit("Expected install/verify and offline root.")
    stage(Path(sys.argv[2]), sys.argv[1] == "install")

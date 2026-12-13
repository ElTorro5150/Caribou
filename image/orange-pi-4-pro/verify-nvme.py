"""Read-only acceptance check for an installed eMMC + NVMe frame. No pairing data is printed."""
from pathlib import Path
import json
import os
import pwd
import runpy
import shlex
import stat
import subprocess


def main():
    n = runpy.run_path(str(Path(__file__).with_name("caribou-nvme.py")))
    check, output, unit = n["check"], n["output"], n["unit"]
    check(os.geteuid() == 0, "Run from an administrator shell on the frame.")
    base = n["BASE"]
    check(base.is_mount(), "Missing NVMe mount")
    n["trusted"](base)
    marker = base / n["MANIFEST"]
    info = marker.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_size < 8192 and
          not info.st_mode & 0o022, "Unsafe pairing marker")
    identity = json.loads(marker.read_bytes())
    check(Path("/").stat().st_dev == Path("/dev/mmcblk0p2").stat().st_rdev, "Unexpected boot device")
    check(output("findmnt", "-nro", "PARTUUID", "/") == identity["root"], "Incorrect system partition")
    check(Path("/sys/class/block/mmcblk0/device/cid").read_text().strip() == identity["emmc"], "Wrong host")
    top = n["volume"](identity, base)
    uid = pwd.getpwnam("steve").pw_uid
    expected = {unit(str(base))}
    separate = Path("/sys/class/block/mmcblk0p4").is_dir()
    backup = n["BACKUP_BASE"]
    backup_unit = unit(n["PATHS"]["backups"])
    if separate:
        check(backup.is_mount() and backup.stat().st_dev == Path("/dev/mmcblk0p4").stat().st_rdev,
              "Missing dedicated eMMC backup mount")
        n["trusted"](backup)
        request = runpy.run_path("/usr/lib/steve-factory/factory-reset-request.py")
        request["verified_boot_directory"]()
    for role, rel in n["PATHS"].items():
        live = Path("/") / rel
        detached = separate and role == "backups"
        from_dir = backup if detached else top
        from_mount = backup if detached else base
        check(live.is_mount() and live.resolve() == live and live.samefile(from_dir / role), "Wrong bind for " + role)
        check(live.stat().st_dev == from_mount.stat().st_dev, "Wrong device for " + role)
        flags = set(output("findmnt", "-nro", "OPTIONS", "--mountpoint", str(live)).split(","))
        check({"rw", "nosuid", "nodev"} <= flags, "Mount options for " + role)
        if role in ("frameos", "csmp"):
            n["trusted"](live)
            check("noexec" not in flags, "Program directory is not executable")
        else:
            check("noexec" in flags, "Executable data directory")
            check(live.stat().st_uid == (0 if role == "restore" else uid) and
                  stat.S_IMODE(live.stat().st_mode) == 0o700, "Private owner/mode required for " + role)
        mount = unit(str(live))
        if not detached:
            expected.add(mount)
        requires = output("systemctl", "show", "-p", "Requires", "--value", mount)
        check(unit(str(from_mount)) in shlex.split(requires), "Missing volume dependency for " + role)
    n["trusted"](top / "restore/scratch")
    print("PASS eMMC root, NVMe identity, six binds and owner permissions", "(eMMC backups)" if separate else "(SSD backups)")
    count = 0
    for name in n["USERS"]:
        # Querying a template instance does not start it.
        service = name + ("verify" if name.endswith("@") else "") + ".service"
        raw = output("systemctl", "show", "-p", "LoadState,BindsTo,After", service)
        props = dict(line.split("=", 1) for line in raw.splitlines())
        if props["LoadState"] == "not-found":
            print("Optional unit absent:", name)
            continue
        check(props["LoadState"] == "loaded", service)
        for key in ("After", "BindsTo"):
            actual = set(shlex.split(props[key]))
            check(expected <= actual, "Missing " + key + " in " + service)
            if separate and key == "BindsTo":
                check((backup_unit in actual) == (name == "steve-backup"),
                      "Wrong dedicated backup dependency on " + service)
        count += 1
    subprocess.run(["systemctl", "is-active", "--quiet", "steveos-frameos-smoke.service"], check=True)
    for service in ("steve5150-app", "steve5150-caddy", "caribou-restore-backup", "steve-backup.timer"):
        check(output("systemctl", "is-active", service) == "active", service + " is not active")
    print("PASS startup dependencies for", count, "units and active frame, CSMP, recovery and backup timer")


if __name__ == "__main__":
    main()

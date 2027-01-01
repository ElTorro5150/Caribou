"""One reviewed identity per Caribou Orange Pi release.

The public date is chosen before qualification. Build numbers order future OTA
packages. These files identify a build, they cannot authorize an installation.
"""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import stat
import tempfile

HISTORY = Path(__file__).resolve().with_name("release-history.json")
FIRST = "27.01.01"
VERSION = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{2})(?:\.([0-9]{2}))?")
FILES = ("etc/steveos/build-version", "etc/steveos/build-number", "etc/steveos/release.json")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def parts(version):
    match = VERSION.fullmatch(version) if type(version) is str else None
    require(match is not None and match[4] != "00", "Expected YY.MM.DD with optional .01 to .99")
    return date(2000 + int(match[1]), int(match[2]), int(match[3])), int(match[4] or 0)


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "Duplicate release field")
    return dict(pairs)


def validate(rows):
    require(type(rows) is list and rows, "Missing release history")
    previous = None
    stable = False
    for index, row in enumerate(rows, 1):
        require(type(row) is dict and set(row) in ({"build_number", "version"},
                                                   {"build_number", "version", "channel"}),
                "Invalid release row")
        # The first beta entries predate the channel field. The transition
        # must be explicit, and each later entry must stay on stable.
        if "channel" in row:
            require(row["channel"] == "stable" and index > 1, "Invalid release channel")
            stable = True
        else:
            require(not stable, "Cannot switch a stable release history back to beta")
        require(type(row["build_number"]) is int and row["build_number"] == index,
                "Build numbers must start at 1 and increase by one")
        day, suffix = parts(row["version"])
        if previous is None:
            require(row["version"] == FIRST, "Wrong first release")
        else:
            require(day >= previous[0], "Release date moved backwards")
            require(suffix == (previous[1] + 1 if day == previous[0] else 0),
                    "Wrong same-day revision")
        previous = day, suffix
    return rows


def history():
    require(not HISTORY.is_symlink() and HISTORY.is_file(), "Expected release history file")
    return validate(json.loads(HISTORY.read_bytes(), object_pairs_hook=unique))


def identity(version, build_number, *, stable=False):
    """Derive canonical metadata. The ledger and signed update policy establish trust."""
    parts(version)
    require(type(build_number) is int and build_number > 0, "Invalid build number")
    require(type(stable) is bool, "Expected a stable flag")
    v, n = version, build_number
    beta = "" if stable else "-beta"
    label = "" if stable else " Beta"
    artifact_label = "" if stable else "-Beta"
    return dict(version=v, build_number=n, display=f"Caribou {v}{label}",
                revision=f"caribou{beta}-{v}", tag=f"v{v}{beta}",
                artifact=f"Caribou-OrangePi4Pro-{v}{artifact_label}-b{n}",
                cache_key=f"caribou-{v}-b{n}")


def current():
    row = history()[-1]
    return identity(row["version"], row["build_number"], stable=row.get("channel") == "stable")


def advance(day, expected, *, stable=False):
    """Reserve a new release intentionally. Rebuilding, testing or retrying never increments it."""
    require(type(stable) is bool, "Expected a stable flag")
    target, suffix = parts(day)
    require(not suffix, "Supply only the date. The revision is automatic.")
    lock = HISTORY.with_suffix(".lock")
    lock.touch(exist_ok=False)
    tmp = None
    try:
        rows = history()
        require(type(expected) is int and expected == len(rows), "Current build number changed")
        old_day, old_suffix = parts(rows[-1]["version"])
        v = day if target != old_day else f"{day}.{old_suffix + 1:02d}"
        row = {"build_number": expected + 1, "version": v}
        if stable or rows[-1].get("channel") == "stable":
            row["channel"] = "stable"
        rows.append(row)
        validate(rows)
        with tempfile.NamedTemporaryFile(dir=HISTORY.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(encode_history(rows))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, HISTORY)
        return current()
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        lock.unlink()


def encode_history(rows):
    return ("[\n" + ",\n".join("  " + json.dumps(r, sort_keys=True) for r in rows) + "\n]\n").encode("ascii")


def metadata():
    release = current()
    return dict(zip(FILES, (
        (release["display"] + "\n").encode("ascii"),
        (str(release["build_number"]) + "\n").encode("ascii"),
        (json.dumps(release, sort_keys=True, indent=2) + "\n").encode("ascii")
    )))


def check_receipt(receipt):
    release = current()
    for key, field in (("FACTORY_RELEASE", "revision"), ("FACTORY_BUILD_NUMBER", "build_number")):
        prefix = (key + "=").encode("ascii")
        matches = [s for s in receipt.splitlines() if s.startswith(prefix)]
        require(matches == [prefix + str(release[field]).encode("ascii")],
                "Wrong, missing or duplicate " + key)
    return release


def check_files(read):
    for name, data in metadata().items():
        require(read(name) == data, "Wrong release metadata in " + name)


def check(root):
    def read(name):
        path = root / name
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1 and info.st_uid == info.st_gid == 0
                and stat.S_IMODE(info.st_mode) == 0o644 and info.st_size <= 2048,
                "Unsafe release metadata in " + name)
        return path.read_bytes()
    check_files(read)


def install(root):
    require(os.name == "posix" and root.name == "stage-system" and root.is_mount()
            and root.resolve(strict=True) == root and root.is_relative_to("/mnt/steve-factory-build"),
            "Expected offline build mount")
    folder = root / "etc/steveos"
    require(folder.resolve(strict=True) == folder and folder.stat().st_dev == root.stat().st_dev
            and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o022, "Unsafe release directory")
    entries = metadata()
    marker = root / FILES[0]
    info = marker.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0 and info.st_nlink == 1
            and marker.read_bytes() == entries.pop(FILES[0]), "Wrong staged version")
    require(not any(os.path.lexists(root / path) for path in entries), "Release metadata already present")
    marker.chmod(0o644)
    for name, data in entries.items():
        with (root / name).open("xb") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write(data)
    check(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show")
    sub.add_parser("get").add_argument("field", choices=tuple(current()))
    bump = sub.add_parser("advance", allow_abbrev=False)
    bump.add_argument("date", metavar="YY.MM.DD")
    bump.add_argument("--from-build", type=int, required=True)
    bump.add_argument("--stable", action="store_true",
                      help="Start the stable release series. All subsequent releases remain stable.")
    args = parser.parse_args()
    if args.command == "get":
        print(current()[args.field])
    elif args.command == "advance":
        print(json.dumps(advance(args.date, args.from_build, stable=args.stable), indent=2))
    else:
        print(json.dumps(current(), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Release check failed: {exc}") from exc

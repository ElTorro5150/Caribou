#!/usr/bin/env python3
"""Rename the Caribou owner in a quiescent, separately mounted Linux root.

Keep the private rollback directory on the builder, outside the candidate.
The transaction covers the account and inherited policy. Install the matching
2.2 Beta 1 runtime on that same offline root before attempting to boot it. Never
boot a partially migrated image. Roll back before editing any covered file.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


class Refused(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


ACCOUNT_FIELDS = {"passwd": 7, "shadow": 9, "group": 4, "gshadow": 4,
                  "subuid": 3, "subgid": 3}
SSH_RULE = "etc/ssh/sshd_config.d/20-steveos.conf"
POWER = {f"etc/sudoers.d/90-steveos-{cmd}": cmd for cmd in ("poweroff", "reboot")}
UNITS = {
    "etc/systemd/system/" + unit for unit in (
        "caribou-calendar-sync.service", "caribou-matter.service",
        "caribou-startup-splash.service", "steve-backup.service",
        "steve-system-control.socket", "steve-tailnet-control.service",
        "steve5150-app.service", "steve5150-tailnet.service",
        "steveos-frameos-smoke.service", "steveos-weather-refresh.service",
        "steveos-weather.service",
    )
}
# Keep the base's first-boot sentence as a marker for build-factory-reset.sh.
SCRIPTS = {
    "usr/local/libexec/steveos-owner-setup": (
        (b"/usr/bin/passwd steve", b"/usr/bin/passwd admin"),
        (b"/usr/bin/passwd -S steve", b"/usr/bin/passwd -S admin"),
        (b"'^steve P '", b"'^admin P '"),
    ),
    "usr/local/sbin/steveos-owner-setup": (
        (b"passwd steve", b"passwd admin"),
        (b"for the steve account", b"for the administrator account"),
    ),
    "usr/local/libexec/steve-system-broker.py": (
        (b'pwd.getpwnam("steve")', b'pwd.getpwnam("admin")'),
    ),
    "usr/local/libexec/steveos-restore-ssh-identity.py": (
        (b'pwd.getpwnam("steve")', b'pwd.getpwnam("admin")'),
        (b'"home/steve"', b'"home/admin"'),
        # Keep the legacy tar member name. Only the local destination changes.
        (b'authorized = root / AUTHORIZED', b'authorized = owner_ssh / "authorized_keys"'),
    ),
}
REQUIRED = {"etc/" + name for name in ("passwd", "shadow", "group", "gshadow")} | {
    SSH_RULE, *POWER, "etc/systemd/system/steveos-frameos-smoke.service",
    "usr/local/libexec/steveos-owner-setup",
}
ALLOWED = {"etc/" + name for name in ACCOUNT_FIELDS} | UNITS | {SSH_RULE, *POWER, *SCRIPTS}
MAX_BYTES = 1024 * 1024


def check_dir(path, device=None):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and path.resolve(strict=True) == path
            and (device is None or info.st_dev == device), "Invalid directory " + str(path))
    if os.name == "posix":
        require(info.st_uid == 0 and not info.st_mode & 0o022,
                "Unsafe directory permissions " + str(path))


def read_file(root, name, limit=MAX_BYTES):
    """Offline targets are exclusive. Reject symlinks, foreign mounts and aliases."""
    path = root / name
    device = root.stat().st_dev
    parent = root
    for segment in Path(name).parts[:-1]:
        parent /= segment
        check_dir(parent, device)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_dev == device
            and info.st_size <= limit, "Unsafe file " + name)
    mode = stat.S_IMODE(info.st_mode)
    if os.name == "posix":
        require(info.st_uid == 0 and not mode & 0o7022 and not os.listxattr(path),
                "Unreviewed permissions or attributes " + name)
        if name in ("etc/shadow", "etc/gshadow"):
            require(not mode & 0o137, "Unsafe shadow permissions")
    return path.read_bytes(), [info.st_uid, info.st_gid, mode]


def home_id(root, user, uid, gid):
    """Rename the intact directory without reading SSH keys or walking user files."""
    check_dir(root / "home", root.stat().st_dev)
    path = root / "home" / user
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_dev == root.stat().st_dev
            and path.resolve(strict=True) == path and not path.is_mount(),
            "Unsafe home directory")
    if os.name == "posix":
        require((info.st_uid, info.st_gid) == (uid, gid) and not info.st_mode & 0o022,
                "Unexpected home owner or permissions")
    return info.st_ino


def accounts(files):
    """Edit colon-delimited fields only. Keep hashes, IDs, ranges and order intact."""
    tables = {}
    for kind, count in ACCOUNT_FIELDS.items():
        key = "etc/" + kind
        if key not in files:
            continue
        data = files[key]
        require(not data or data.endswith(b"\n"), "Missing newline in " + key)
        rows = [part.split(b":") for part in data.split(b"\n")[:-1]]
        require(b"\0" not in data and b"\r" not in data, "Invalid account data in " + key)
        require(all(len(row) == count and row[0] and row[0] != b"admin" for row in rows),
                "Malformed record or existing admin in " + key)
        if kind not in ("subuid", "subgid"):
            require(len({row[0] for row in rows}) == len(rows)
                    and sum(row[0] == b"steve" for row in rows) == 1,
                    "Missing or duplicate account in " + key)
        tables[kind] = rows
    user = next(row for row in tables["passwd"] if row[0] == b"steve")
    require(all(item.isdigit() for item in user[2:4]), "Malformed administrator IDs")
    uid, gid = map(int, user[2:4])
    require(0 < uid < 2**32 - 1 and 0 < gid < 2**32 - 1 and user[5] == b"/home/steve"
            and user[6] == b"/bin/bash", "Unexpected Caribou owner profile")
    require(all(row is user or (int(row[2]) != uid and row[5] not in
                (b"/home/admin", b"/home/steve")) for row in tables["passwd"]),
            "Duplicate UID or home")
    require(all((int(row[2]) == gid) == (row[0] == b"steve") for row in tables["group"]),
            "Unexpected or shared group ID")
    require(any(row[0] == b"sudo" and b"steve" in row[3].split(b",")
                for row in tables["group"]), "Missing sudo membership")
    user[5] = b"/home/admin"
    for kind, rows in tables.items():
        for row in rows:
            if row[0] == b"steve":
                row[0] = b"admin"
            if kind in ("group", "gshadow"):
                for i in ([3] if kind == "group" else [2, 3]):
                    members = row[i].split(b",")
                    require(b"admin" not in members, "Pre-existing admin membership")
                    row[i] = b",".join(b"admin" if x == b"steve" else x for x in members)
        files["etc/" + kind] = b"".join(b":".join(row) + b"\n" for row in rows)
    return uid, gid


def prepare(root):
    check_dir(root)
    check_dir(root / "home", root.stat().st_dev)
    require(not os.path.lexists(root / "home/admin"), "admin home already present")
    check_dir(root / "etc", root.stat().st_dev)
    check_dir(root / "etc/sudoers.d", root.stat().st_dev)
    require(all(p.name == "README" or "etc/sudoers.d/" + p.name in POWER
                for p in (root / "etc/sudoers.d").iterdir()),
            "Unreviewed sudo policy or maintenance grant")
    source = {}
    for name in sorted(ALLOWED):
        try:
            source[name] = read_file(root, name)
        except FileNotFoundError:
            require(name not in REQUIRED, "Missing " + name)
    files = {name: data for name, (data, _) in source.items()}
    uid, gid = accounts(files)
    home = home_id(root, "steve", uid, gid)
    for name, data in files.items():
        if name in POWER:
            command = POWER[name].encode()
            require(data.strip() == b"steve ALL=(root) NOPASSWD: /usr/bin/systemctl " + command,
                    "Changed power policy")
            files[name] = data.replace(b"steve ALL=", b"admin ALL=")
        elif name == SSH_RULE:
            require(re.findall(rb"(?im)^\s*AllowUsers[ \t]+([^\n]+)", data) == [b"steve"],
                    "Unreviewed SSH policy")
            files[name] = re.sub(rb"(?im)^([ \t]*AllowUsers[ \t]+)steve$", rb"\1admin", data)
        elif name in UNITS:
            files[name] = re.sub(rb"(?m)^([ \t]*(?:User|Group|SocketGroup)[ \t]*=[ \t]*)steve([ \t]*)$",
                                 rb"\1admin\2", data)
            require(not re.search(rb"(?m)^[^#;\n]*=(?:[^\n]*\s)?steve(?:\s|$)", files[name]),
                    "Unreviewed account reference in " + name)
        elif name in SCRIPTS:
            for old, new in SCRIPTS[name]:
                require(data.count(old) == 1, "Unexpected legacy script " + name)
                data = data.replace(old, new)
            files[name] = data
    require(all(files[name] != source[name][0] for name in REQUIRED),
            "Expected account reference missing")
    changes = {name: (data, files[name], attrs) for name, (data, attrs) in source.items()
               if data != files[name]}
    return (uid, gid, home), changes


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def replace(path, data, attrs):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".caribou-account-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            if os.name == "posix":
                os.fchown(fd, attrs[0], attrs[1])
                os.fchmod(fd, attrs[2])
            os.fsync(fd)
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checkpoint(root, dest, identity, changes):
    # Store complete originals off-image, including shadow. Never log contents.
    record = {"root": str(root), "identity": identity, "files": {
        name: [base64.b64encode(before).decode("ascii"), digest(after), attrs]
        for name, (before, after, attrs) in changes.items()
    }}
    body = json.dumps(record, sort_keys=True).encode("ascii")
    require(len(body) + 65 <= 32 * MAX_BYTES, "Oversized checkpoint")
    dest.mkdir(mode=0o700)
    sync_dir(dest.parent)
    replace(dest / "snapshot", digest(body).encode("ascii") + b"\n" + body, [0, 0, 0o600])


def state(root, dest, expected=None):
    """Check *all* files for drift before any rollback. Accept interrupted applies."""
    check_dir(root)
    check_dir(dest)
    record, attrs = read_file(dest, "snapshot", 32 * MAX_BYTES)
    if os.name == "posix":
        require(attrs == [0, 0, 0o600] and stat.S_IMODE(dest.stat().st_mode) == 0o700,
                "Unsafe rollback file permissions")
    checksum, body = record.split(b"\n", 1)
    require(checksum == digest(body).encode("ascii"), "Damaged rollback record")
    snapshot = json.loads(body)
    require(snapshot["root"] == str(root) and REQUIRED <= snapshot["files"].keys() <= ALLOWED,
            "Rollback record does not match this target")
    uid, gid, inode = snapshot["identity"]
    check_dir(root / "home", root.stat().st_dev)
    users = [name for name in ("steve", "admin") if os.path.lexists(root / "home" / name)]
    require(len(users) == 1 and home_id(root, users[0], uid, gid) == inode
            and (expected is None or users[0] == expected), "Owner home drift")
    restore = {}
    for name, (encoded, after, attrs) in snapshot["files"].items():
        before = base64.b64decode(encoded, validate=True)
        current, now = read_file(root, name)
        require(attrs == now, "Ownership or mode drift")
        if current == before:
            require(expected != "admin", "Unmigrated file " + name)
        else:
            require(expected != "steve" and digest(current) == after, "Unexpected file drift " + name)
            restore[name] = before, attrs
    return users[0], restore


def rollback(root, dest):
    user, restore = state(root, dest)
    for name, (data, attrs) in reversed(list(restore.items())):
        replace(root / name, data, attrs)
    if user == "admin":
        (root / "home/admin").rename(root / "home/steve")
        sync_dir(root / "home")
    state(root, dest, "steve")


def execute(action, root, dest):
    require(root.is_absolute() and root != Path(root.anchor) and dest.is_absolute(),
            "Expected an absolute offline target and rollback directory")
    check_dir(dest.parent)
    require(not dest.is_relative_to(root) and not root.is_relative_to(dest),
            "Rollback directory must be external")
    if action == "rollback":
        return rollback(root, dest)
    if action == "verify":
        state(root, dest, "admin")
        return
    require(action in ("check", "apply") and not os.path.lexists(dest), "Expected a new rollback directory")
    identity, changes = prepare(root)
    if action == "check":
        return
    checkpoint(root, dest, identity, changes)
    state(root, dest, "steve")
    try:
        (root / "home/steve").rename(root / "home/admin")
        sync_dir(root / "home")
        for name, (before, after, attrs) in changes.items():
            require(read_file(root, name) == (before, attrs), "Concurrent edit " + name)
            replace(root / name, after, attrs)
        state(root, dest, "admin")
    except BaseException:
        try:
            rollback(root, dest)
        except Exception as exc:
            raise Refused("Rollback incomplete. Keep this root offline and inspect the checkpoint.") from exc
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "verify", "rollback"))
    parser.add_argument("root", type=Path)
    parser.add_argument("rollback_directory", type=Path)
    args = parser.parse_args()
    root = args.root
    require(sys.platform == "linux" and os.geteuid() == 0, "Use the isolated Linux builder as root")
    require(root.is_absolute() and root.resolve(strict=True) == root and root.is_mount()
            and root.stat().st_dev != Path("/").stat().st_dev
            and root.stat().st_dev != args.rollback_directory.parent.stat().st_dev
            and not (root / "etc/passwd").samefile("/etc/passwd")
            and not (root / "proc/1").exists(), "Expected a separate, inactive root filesystem")
    import fcntl
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute(args.action, root, args.rollback_directory)
    finally:
        os.close(fd)
    print("ADMIN_MIGRATION=PASS action=" + args.action)


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        sys.exit("Account migration refused: " + str(exc))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit("Account migration failed: " + type(exc).__name__)

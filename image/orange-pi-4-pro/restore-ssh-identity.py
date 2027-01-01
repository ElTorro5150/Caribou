"""Restore a pre-staged owner identity before SSH generates host keys."""
import configparser
import os
import pwd
import runpy
import sys
from pathlib import Path
import stat
import subprocess
import tarfile
import tempfile

KEY_TYPES = ("ed25519", "ecdsa", "rsa")
KEYS = tuple(f"ssh_host_{kind}_key" for kind in KEY_TYPES)
# Stable wire name in private exports, including existing Beta 3 archives.
# Never use this member name as an on-device path.
AUTHORIZED = "home/steve/.ssh/authorized_keys"
ADMIN_HOME = Path("home/admin")
WIFI = "etc/NetworkManager/system-connections/steveos-owner-wifi.nmconnection"
CA_DIRECTORY = Path("var/lib/steveos-caddy/caddy/pki/authorities/local")
CA_NAMES = ("root.crt", "root.key", "intermediate.crt", "intermediate.key")
CA_MEMBERS = {str(CA_DIRECTORY / name) for name in CA_NAMES}
ENROLLMENT = "caribou-csmp-enrollment.json"
MEMBERS = {f"etc/ssh/{key}{suffix}" for key in KEYS for suffix in ("", ".pub")} | {AUTHORIZED}


def atomic_write(destination, data, mode, uid=0, gid=0):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchown(handle.fileno(), uid, gid)
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def trusted_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe identity path: {path}")


def owner_authorized(root, uid, gid, *, create=False):
    """Resolve the fixed on-device destination independently of the archive."""
    trusted_directory(root / "home")
    home = root / ADMIN_HOME
    info = home.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o022:
        raise ValueError("Unexpected Caribou administrator home")
    directory = home / ".ssh"
    if not directory.exists() and not directory.is_symlink() and create:
        directory.mkdir(mode=0o700)
        os.chown(directory, uid, gid)
    if directory.exists() or directory.is_symlink():
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
            raise ValueError("Unsafe authorized keys directory")
    authorized = directory / "authorized_keys"
    if authorized.exists() or authorized.is_symlink():
        info = authorized.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, uid)
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise ValueError("Unsafe authorized keys file")
    return authorized


def certificate_target(data, root):
    owner = pwd.getpwnam("caddy")
    target = root / CA_DIRECTORY
    with tempfile.TemporaryDirectory() as directory:
        sandbox = Path(directory)
        for name in CA_NAMES:
            atomic_write(sandbox / name, data[str(CA_DIRECTORY / name)], 0o600)
        openssl = "/usr/bin/openssl"
        for pair in ("root", "intermediate"):
            key = subprocess.check_output([openssl, "pkey", "-in", str(sandbox / (pair+".key")),
                                           "-pubout"], timeout=10)
            cert = subprocess.check_output([openssl, "x509", "-in", str(sandbox / (pair+".crt")),
                                            "-noout", "-pubkey"], timeout=10)
            if key != cert:
                raise ValueError("HTTPS certificate and key do not match")
        subprocess.run([openssl, "verify", "-no_check_time", "-check_ss_sig", "-CAfile",
                        str(sandbox / "root.crt"), str(sandbox / "root.crt"),
                        str(sandbox / "intermediate.crt")], timeout=10, check=True,
                       capture_output=True)

    directory = root / "var/lib"
    trusted_directory(directory)
    for part in CA_DIRECTORY.parts[2:]:
        directory /= part
        if not directory.exists() and not directory.is_symlink():
            directory.mkdir(mode=0o700)
            os.chown(directory, owner.pw_uid, owner.pw_gid)
        info = directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner.pw_uid or info.st_mode & 0o077):
            raise ValueError("Unsafe HTTPS identity directory")
    for name in CA_NAMES:
        dest = target / name
        if dest.is_symlink() or (dest.exists() and (not dest.is_file() or dest.read_bytes() != data[str(CA_DIRECTORY/name)])):
            raise ValueError("Refusing to overwrite existing HTTPS identity")
    return target, owner


def enrollment_target(data, root, uid):
    helper = Path(__file__).resolve().with_name("caribou-identity")
    sys.path.insert(0, str(helper))
    try:
        enrollment = runpy.run_path(str(helper / "caribou-identity-enrollment.py"))
        rows = enrollment["enrollments"](data, root)
        from identity_recovery import database_bytes
        contents = database_bytes(root, rows)
    finally:
        sys.path.remove(str(helper))
    target = root / enrollment["DATABASE"]
    parent = target.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != uid or parent.st_mode & 0o077):
        raise ValueError("Unsafe CSMP database directory")
    if target.is_symlink() or (target.exists() and (
            not target.is_file() or target.stat().st_uid != uid or target.read_bytes() != contents)):
        raise ValueError("Refusing to overwrite an existing CSMP database")
    return target, contents


def restore(bundle, root, uid, gid):
    if not bundle.exists() and not bundle.is_symlink():
        return False
    trusted_directory(bundle.parent)
    with os.fdopen(os.open(bundle, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077 or not 0 < info.st_size <= 384 * 1024:
            raise ValueError("Identity archive must be private and root-owned")
        with tarfile.open(fileobj=source, mode="r:") as archive:
            members = archive.getmembers()
            names = {member.name for member in members}
            key_names = names - {ENROLLMENT}
            if (len(members) != len(names)
                    or key_names not in (MEMBERS, MEMBERS | {WIFI}, MEMBERS | CA_MEMBERS, MEMBERS | {WIFI} | CA_MEMBERS)
                    or (ENROLLMENT in names and not CA_MEMBERS <= names)):
                raise ValueError("Unexpected identity archive members")
            if any(not member.isfile() or not 0 < member.size <= (262144 if member.name == ENROLLMENT else 16384)
                   for member in members):
                raise ValueError("Invalid identity archive member")
            data = {member.name: archive.extractfile(member).read() for member in members}

    with tempfile.TemporaryDirectory() as directory:
        for key in KEYS:
            name = f"etc/ssh/{key}"
            private = Path(directory) / key
            atomic_write(private, data[name], 0o600)
            derived = subprocess.check_output(
                ["/usr/bin/ssh-keygen", "-y", "-f", str(private)], timeout=10
            ).split()[:2]
            expected_type = {"ssh_host_ed25519_key": b"ssh-ed25519", "ssh_host_rsa_key": b"ssh-rsa",
                             "ssh_host_ecdsa_key": b"ecdsa-sha2-"}
            if (derived != data[name + ".pub"].split()[:2]
                    or not derived[0].startswith(expected_type[key])):
                raise ValueError(f"SSH key pair mismatch: {key}")

    enrollment = enrollment_target(data.pop(ENROLLMENT), root, uid) if ENROLLMENT in data else None
    tls = certificate_target(data, root) if CA_MEMBERS <= data.keys() else None

    if WIFI in data:
        profile = configparser.ConfigParser(interpolation=None)
        profile.read_string(data[WIFI].decode())
        if (profile.get("connection", "type") != "wifi"
                or profile.get("connection", "interface-name") != "wlan0"
                or not profile.get("wifi", "ssid")
                or profile.get("wifi-security", "key-mgmt") != "wpa-psk"
                or profile.get("ipv4", "method") != "auto"
                or profile.getint("ipv4", "route-metric") < 2048
                or profile.getint("ipv6", "route-metric") < 2048):
            raise ValueError("Invalid owner Wi-Fi profile")
        target = root / WIFI
        trusted_directory(root / "etc")
        for parent in (target.parent.parent, target.parent):
            parent.mkdir(mode=0o700, exist_ok=True)
            trusted_directory(parent)
        if target.is_symlink() or (target.exists() and target.read_bytes() != data[WIFI]):
            raise ValueError("Refusing to replace an existing Wi-Fi profile")

    ssh_dir = root / "etc/ssh"
    trusted_directory(ssh_dir)
    for name, contents in data.items():
        if name in {AUTHORIZED, WIFI} | CA_MEMBERS:
            continue
        target = root / name
        if target.is_symlink() or (target.exists() and target.read_bytes() != contents):
            raise ValueError(f"Refusing to replace existing SSH identity: {target.name}")

    authorized = owner_authorized(root, uid, gid, create=True)
    lines = authorized.read_bytes().splitlines() if authorized.exists() else []
    for line in data[AUTHORIZED].splitlines():
        if line and line not in lines:
            lines.append(line)
    atomic_write(authorized, b"\n".join(lines) + b"\n", 0o600, uid, gid)
    for name, contents in data.items():
        if name not in {AUTHORIZED, WIFI} | CA_MEMBERS:
            atomic_write(root / name, contents, 0o644 if name.endswith(".pub") else 0o600)
    if WIFI in data:
        atomic_write(root / WIFI, data[WIFI], 0o600)
    if tls:
        target, owner = tls
        for name in CA_NAMES:
            atomic_write(target / name, data[str(CA_DIRECTORY / name)], 0o600,
                         owner.pw_uid, owner.pw_gid)
        atomic_write(root / "var/lib/steveos-caddy/.steve-identity-clock-pending", b"1\n",
                     0o600, owner.pw_uid, owner.pw_gid)
    if enrollment is not None:
        target, contents = enrollment
        atomic_write(target, contents, 0o600, uid, gid)
    bundle.unlink()
    print("Caribou SSH, HTTPS and CSMP enrollment restored" if enrollment is not None
          else "SteveOS SSH identity restored")
    return True


if __name__ == "__main__":
    pending = Path("/var/lib/steveos/ssh-identity-restore/identity.tar")
    if pending.exists() or pending.is_symlink():
        owner = pwd.getpwnam("admin")
        restore(pending, Path("/"), owner.pw_uid, owner.pw_gid)

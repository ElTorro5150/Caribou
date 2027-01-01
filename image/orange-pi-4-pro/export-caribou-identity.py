"""Make an encrypted, owner-selected Caribou identity export in the owner home."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import pwd
import runpy
import stat
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = Path("/")
CA = "/var/lib/steveos-caddy/caddy/pki/authorities/local"
sys.path.insert(0, str(HERE))


def read_private(path, owners):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in owners or info.st_nlink != 1
                or info.st_mode & 0o022 or not 0 < info.st_size <= 16384):
            raise ValueError("Unsafe or oversized identity source")
        return handle.read(16385)


def archive(root, output):
    identity = runpy.run_path(str(HERE / "restore-ssh-identity.py"))
    enrollment = runpy.run_path(str(HERE / "caribou-identity-enrollment.py"))
    owner = pwd.getpwnam("admin")
    caddy = pwd.getpwnam("caddy")
    records = {name: read_private(root / name, {0, owner.pw_uid}) for name in identity["MEMBERS"]
               if name != identity["AUTHORIZED"]}
    authorized = identity["owner_authorized"](root, owner.pw_uid, owner.pw_gid)
    records[identity["AUTHORIZED"]] = (read_private(authorized, {owner.pw_uid, 0})
                                        if authorized.exists() or authorized.is_symlink() else b"\n")
    for name in identity["CA_MEMBERS"]:
        records[name] = read_private(root / name, {caddy.pw_uid})
    records[enrollment["ENROLLMENT"]] = enrollment["export_enrollments"](root)
    with tarfile.open(output, "w", format=tarfile.USTAR_FORMAT) as bundle:
        for name, data in sorted(records.items()):
            entry = tarfile.TarInfo(name)
            entry.mode = 0o600
            entry.size = len(data)
            bundle.addfile(entry, io.BytesIO(data))
    return owner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipient", type=Path)
    parser.add_argument("ssh_fingerprint")
    parser.add_argument("ca_sha256")
    args = parser.parse_args()
    if os.geteuid() != 0 or os.environ.get("SUDO_USER") != "admin":
        raise SystemExit("Run with owner sudo on Caribou")
    host = subprocess.check_output(["/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub"],
                                   text=True, timeout=10).split()[1]
    ca = subprocess.check_output(["/usr/bin/openssl", "x509", "-in", CA + "/root.crt", "-outform", "DER"],
                                 timeout=10)
    if host != args.ssh_fingerprint or hashlib.sha256(ca).hexdigest() != args.ca_sha256.lower():
        raise SystemExit("Caribou identity differs from the expected fingerprints")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="caribou-owner-export-", dir="/run") as directory:
        private = Path(directory)
        bundle = private / "identity.tar"
        owner = archive(ROOT, bundle)
        encrypted = private / "identity.p7m"
        subprocess.run(["/usr/bin/openssl", "cms", "-encrypt", "-binary", "-aes-256-cbc", "-outform", "DER",
                        "-in", str(bundle), "-out", str(encrypted), str(args.recipient)],
                       check=True, capture_output=True, timeout=30)
        data = encrypted.read_bytes()
        destination = Path(owner.pw_dir) / "caribou-owner-identity.p7m"
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as saved:
            saved.write(data)
            saved.flush()
            os.fchown(saved.fileno(), owner.pw_uid, owner.pw_gid)
            os.fsync(saved.fileno())
        print("Encrypted export SHA-256 " + hashlib.sha256(data).hexdigest(), flush=True)


if __name__ == "__main__":
    main()

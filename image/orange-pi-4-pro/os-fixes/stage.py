"""Pinned, offline Debian upgrades for a fresh mounted 2.2 system copy only."""
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


HERE = Path(__file__).resolve().parent
PINS = "a5de50159599e340b47c73ddb58085d7febc3d745f47381f63253634c9fd9b7f"
KEYRING = "usr/share/keyrings/debian-archive-keyring.pgp"
KEY_HASH = "506b815cbb32d9b6066b4a2aa524071e071761e7e7f68c3ac74f3061ba852017"
PORTAL = "etc/chromium/policies/managed/steveos-portal.json"
PORTAL_HASH = "c32cad8dc2b2f517c8afa3d3315f56bd1c7c77fd7630531c8ca12a15601bf823"
GRUB_TRIGGER = "41929a583d87983b6aa49b56be7b416549982bbb6372c0f3dd2d569f13fca25a"
STATUS = "var/lib/dpkg/status"
BASE_STATUS = "53176e1a3ef9e39c298a89c5e46674b3b6ea3836223d69d68bf25e4cdfde1508"
NEW = frozenset(("libevent-2.1-7t64", "libvpx9", "firefox-esr"))
LEGACY = (PORTAL, "usr/bin/chromium", "usr/lib/chromium/chromium",
          "usr/lib/chromium/chrome-sandbox", "usr/lib/chromium/chrome_crashpad_handler",
          "usr/share/applications/chromium.desktop", "etc/chromium/master_preferences",
          "etc/chromium.d/default-flags", "etc/chromium.d/apikeys", "etc/chromium.d/extensions")
LINKS = {
    "usr/bin/firefox-esr": "../lib/firefox-esr/firefox-esr",
    "usr/lib/aarch64-linux-gnu/libvpx.so.9": "libvpx.so.9.1.0",
    "usr/lib/aarch64-linux-gnu/libevent-2.1.so.7": "libevent-2.1.so.7.0.2",
    "etc/alternatives/x-www-browser": "/usr/bin/firefox-esr",
    "etc/alternatives/gnome-www-browser": "/usr/bin/firefox-esr",
}
SUDO = "usr/bin/sudo"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    require(path.is_file() and not path.is_symlink(), "Missing regular file " + str(path))
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# This applies to the unprovisioned factory copy only. The network stack uses
# libcurl-gnutls, and CSMP bundles its own cryptography package.
RETIRE = {
    "chromium": ("156.0.8078.114-1~deb13u1", "arm64"),
    "chromium-common": ("156.0.8078.114-1~deb13u1", "arm64"),
    "chromium-sandbox": ("156.0.8078.114-1~deb13u1", "arm64"),
    "cloud-init": ("25.1.4-1+deb13u1", "all"),
    "python3-oauthlib": ("3.2.2-3", "all"),
    "python3-jwt": ("2.10.1-2+deb13u1", "all"),
    "python3-cryptography": ("43.0.0-3+deb13u1", "arm64"),
    "curl": ("8.14.1-2+deb13u7", "arm64"),
    "libcurl4t64": ("8.14.1-2+deb13u7", "arm64"),
}
KEEP = frozenset(("cloud-guest-utils", "cloud-initramfs-growroot", "cloud-image-utils",
                  "python3-requests", "python3-urllib3", "network-manager", "libcurl3t64-gnutls",
                  "wget", "openssh-client", "openssh-server", "openssh-sftp-server",
                  "wpasupplicant", "libpam-modules"))
CLOUD_OFF = "etc/cloud/cloud-init.disabled"
SSH_POLICY = {
    "etc/ssh/sshd_config.d/05-caribou.conf": b"GSSAPIAuthentication no\nPermitTunnel no\n",
    "etc/ssh/ssh_config.d/05-caribou.conf": b"GSSAPIAuthentication no\n",
}


def check_optional_set(status):
    current = records(status)
    require(KEEP <= current.keys(), "Required networking, recovery or SSH dependency missing")
    require(not NEW.intersection(current), "Unexpected browser or dependency in base image")
    for name, pin in RETIRE.items():
        item = current.get(name, {})
        require((item.get("Version"), item.get("Architecture")) == pin
                and item.get("Priority") == "optional" and item.get("Essential", "no") == "no"
                and item.get("Protected", "no") == "no" and item.get("Status") == "install ok installed",
                "Unexpected package retirement target " + name)
    for name, item in current.items():
        if name in RETIRE:
            continue
        deps = item.get("Pre-Depends", "") + "," + item.get("Depends", "")
        names = {part.strip().split(" ", 1)[0].split(":", 1)[0] for part in re.split(r"[,|]", deps)}
        require(not names.intersection(RETIRE), "Unexpected dependency from " + name)


def verify_surface(state, read):
    require(not RETIRE.keys() & state.keys() and KEEP <= state.keys(), "Unexpected optional package set")
    require(read(CLOUD_OFF) == b"", "Lost cloud provisioning guard")
    for rel, data in SSH_POLICY.items():
        require(read(rel) == data, "SSH guard mismatch: " + rel)


def ssh_defaults(root):
    # Preserve all existing authentication, administrative and identity files.
    # Package installation runs only after guard() pins the fresh image.
    for rel, data in SSH_POLICY.items():
        f = root / rel
        require(f.parent.is_dir() and f.parent.resolve() == f.parent and not f.is_symlink(),
                "Unexpected SSH config path")
        with f.open("xb") as out:
            out.write(data)
        f.chmod(0o644)


def smoke(root, chroot):
    # Mounted /run is a throwaway tmpfs. No key or identity is exported.
    (root / "run/sshd").mkdir(mode=0o755, exist_ok=True)
    chroot("/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", "/run/test-host")
    server = chroot("/usr/sbin/sshd", "-T", "-h", "/run/test-host", capture=True).lower().splitlines()
    client = chroot("/usr/bin/ssh", "-G", "-T", "localhost", capture=True).lower().splitlines()
    require(b"gssapiauthentication no" in server and b"permittunnel no" in server and b"usepam yes" in server,
            "Unexpected effective server defaults")
    require(any(row in client for row in (b"gssapiauthentication no", b"gssapiauthentication false")),
            "Unexpected effective client defaults")
    chroot("/usr/bin/python3", "-I", "-B", "-c", "import requests, urllib3")
    chroot("/usr/sbin/NetworkManager", "--version")
    chroot("/usr/bin/zstd", "--version")
    # Inspect the loader in the offline guest. Never open an untrusted page as root.
    result = chroot("/lib/ld-linux-aarch64.so.1", "--library-path", "/usr/lib/firefox-esr",
                    "--list", "/usr/lib/firefox-esr/libxul.so", capture=True).decode("ascii")
    for lib in ("libvpx.so.9", "libevent-2.1.so.7"):
        require(re.search(r"^\s*" + re.escape(lib) + r" => /(?:usr/)?lib/aarch64-linux-gnu/" +
                          re.escape(lib) + r"\s+", result, re.M), "Unexpected library binding: " + lib)
    print("FACTORY_FIREFOX_LINKAGE=PASS libvpx.so.9 libevent-2.1.so.7", flush=True)
    print("FACTORY_REDUCED_PACKAGES=PASS", len(RETIRE), "SSH PAM NetworkManager requests zstd", flush=True)


def pins():
    data = (HERE / "pins.json").read_bytes()
    require(sha(data) == PINS, "Debian package pins changed")
    spec = json.loads(data)
    require({p["name"] for p in spec["packages"] if p["old"] is None} == NEW,
            "Unexpected new package set")
    require(not any(p["name"] in RETIRE for p in spec["packages"]), "Obsolete package in bundle")
    return spec


def records(data, selected=None, *, signed_sudo_version=None):
    result = {}
    for block in data.split(b"\n\n"):
        if not block:
            continue
        name = block.split(b"\n", 1)[0].removeprefix(b"Package: ").decode("ascii")
        if selected is not None and name not in selected:
            continue
        if name == "sudo" and signed_sudo_version is not None:
            # Security publishes several sudo versions. Only the reviewed one
            # may be selected. Duplicate matches and missing pins still fail.
            versions = [line[9:] for line in block.splitlines() if line.startswith(b"Version: ")]
            require(len(versions) == 1, "Malformed signed sudo version")
            if versions[0] != signed_sudo_version.encode("ascii"):
                continue
        require(name and name not in result, "Malformed or duplicate package: " + name)
        result[name] = dict(line.decode().split(": ", 1) for line in block.splitlines()
                            if not line.startswith((b" ", b"\t")) and b": " in line)
    return result


def inventory(data):
    result = {}
    for name, record in records(data).items():
        require(record["Status"] == "install ok installed", "Unclean package state: " + name)
        result[name] = (record["Version"], record["Architecture"])
    return result


def validate_index(text, index, suite, packages, now):
    """Validate the contents bound to the authenticated release metadata."""
    fields = dict(line.split(": ", 1) for line in text.splitlines()
                  if ": " in line and not line.startswith(" "))
    require(fields["Origin"] == "Debian" and fields["Codename"] == suite
            and fields["Label"] == ("Debian" if suite == "trixie" else "Debian-Security"),
            "Unexpected Debian suite")
    require(parsedate_to_datetime(fields["Date"]) <= now + timedelta(minutes=5), "Future Debian index")
    if suite == "trixie-security":
        require(now < parsedate_to_datetime(fields["Valid-Until"]), "Expired security index, re-pin")
    checksums = text.split("\nSHA256:\n", 1)[1]
    require(re.search(r"^ " + sha(index) + r" +" + str(len(index)) +
                      r" main/binary-arm64/Packages\.xz$", checksums, re.M),
            "Package index is not in signed SHA256 section")
    selected = {p["name"]: p for p in packages if p["suite"] == suite}
    sudo_version = selected["sudo"]["version"] if suite == "trixie-security" and "sudo" in selected else None
    found = records(lzma.decompress(index), selected, signed_sudo_version=sudo_version)
    require(selected.keys() == found.keys(), "Missing signed package records")
    for name, entry in found.items():
        package = selected[name]
        require((entry["Version"], entry["Architecture"], entry["SHA256"],
                 int(entry["Size"]), entry["Filename"]) ==
                (package["version"], package["arch"], package["sha256"],
                 package["size"], package["filename"]), "Signed package mismatch: " + name)


def validate_bundle(folder, authenticated=None, now=None):
    spec = pins()
    now = now or datetime.now(timezone.utc)
    expected = {}
    for suite, index in spec["indexes"].items():
        for suffix, digest in index.items():
            expected[suite + "-" + suffix] = digest
    for package in spec["packages"]:
        expected[package["name"] + ".deb"] = package["sha256"]
    for name, digest in expected.items():
        require(file_digest(folder / name) == digest, "Debian input mismatch: " + name)
    for suite in spec["indexes"]:
        # The host pinned exactly these verified InReleases. The guest requires
        # sqv verification a second time with the target Debian archive keyring.
        text = ((folder / (suite + "-InRelease")).read_text(encoding="utf-8")
                if authenticated is None else authenticated(suite))
        index = (folder / (suite + "-Packages.xz")).read_bytes()
        validate_index(text, index, suite, spec["packages"], now)
    return expected


def payload():
    """Return only factory inputs. No package archive is copied into the image."""
    folder = HERE.parents[3] / "os-remediation/bundle"
    expected = validate_bundle(folder)
    result = {name: (folder / name).read_bytes() for name in expected}
    for name in ("stage.py", "pins.json"):
        result[name] = (HERE / name).read_bytes()
    return result


def check_browser(exists):
    for name in LEGACY:
        require(not exists(name), "Unexpected Chromium remnant: " + name)
    for name in LINKS:
        require(exists(name), "Missing Firefox link: " + name)


def check(read, chunks=None, exists=None):
    """Compatible with the unmounted image reader's system.content callback."""
    spec = pins()
    state = inventory(read(STATUS))
    for p in spec["packages"]:
        require(state.get(p["name"]) == (p["version"], p["arch"]),
                "Unexpected installed Debian version: " + p["name"])
        require(sha(read(p["list"])) == p["list_sha256"], "Wrong installed manifest: " + p["name"])
    verify_surface(state, read)
    if exists is not None:
        check_browser(exists)
    require(sha(read(KEYRING)) == KEY_HASH, "Debian archive keyring changed")
    if chunks is not None:
        for rel, digest in spec["binaries"].items():
            h = hashlib.sha256()
            for block in chunks(rel):
                h.update(block)
            require(h.hexdigest() == digest, "Unexpected installed binary: " + rel)
    print("OFFLINE_DEBIAN_PACKAGES=PASS", len(spec["packages"]), flush=True)


def check_rescue_sudo(system, rescue):
    """Require the signed sudo payload in both roots even though rescue lacks dpkg state."""
    expected = pins()["binaries"]
    for path in ("usr/bin/sudo", "usr/libexec/sudo/sudoers.so", "usr/share/doc/sudo/changelog.Debian.gz"):
        for tree, read in (("system", system), ("rescue", rescue)):
            require(sha(read(path)) == expected[path], "Incorrect sudo file on " + tree + " " + path)
    print("FACTORY_SUDO_PARITY=PASS", flush=True)


def verify(root):
    check(lambda path: (root / path).read_bytes(), exists=lambda path: os.path.lexists(root / path))
    for name, expected in LINKS.items():
        require((root / name).is_symlink() and os.readlink(root / name) == expected,
                "Wrong Firefox link: " + name)
    for rel, digest in pins()["binaries"].items():
        target = root / rel
        require(file_digest(target) == digest, "Unexpected Debian executable: " + rel)
        entry = target.stat()
        require(entry.st_uid == 0 and not entry.st_mode & 0o022, "Unsafe binary permissions: " + rel)
        if rel == SUDO:
            require(stat.S_IMODE(entry.st_mode) == 0o4755 and entry.st_gid == 0,
                    "Incorrect privileged helper mode: " + rel)
        elif rel.startswith("usr/lib/firefox-esr/"):
            require(not entry.st_mode & 0o6000, "Unexpected privileged browser file")
    print("FACTORY_DEBIAN_BINARIES=PASS", flush=True)
    print("FACTORY_FIREFOX_PACKAGES=PASS chromium-absent", flush=True)


def guard(root):
    require(os.geteuid() == 0 and root.name == "stage-system" and root.is_mount()
            and root.is_relative_to("/mnt/steve-factory-build") and root.resolve() == root,
            "Only a mounted private factory copy is permitted")
    device = subprocess.check_output(["findmnt", "-nro", "SOURCE", "--target", str(root)], text=True).strip()
    require(re.fullmatch(r"/dev/loop[0-9]+", device), "Expected an image loop device")
    backing = Path("/sys/class/block") / Path(device).name / "loop/backing_file"
    require(Path(backing.read_text().strip()).resolve() == root.parent / "system.ext4",
            "Wrong disposable system backing file")
    require(file_digest(root / STATUS) == BASE_STATUS and file_digest(root / KEYRING) == KEY_HASH,
            "Expected unmodified Wizard Debian database and trust anchors")
    require(not (root / "etc/grub.d/enable_cloud").exists()
            and file_digest(root / "var/lib/dpkg/info/grub-cloud-arm64.postinst") == GRUB_TRIGGER,
            "Unexpected cloud EFI installation trigger")
    require(not (root / "etc/machine-id").read_bytes() and not (root / "var/lib/dbus/machine-id").exists(),
            "Factory installation requires an unprovisioned target")


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def isolated_mounts(root):
    """Only within this transaction's private mount, PID and network namespaces."""
    def directory(rel):
        path = root / rel
        require(path.is_dir() and path.resolve() == path and not path.is_mount(), "Unexpected mount: " + rel)
        return path

    def readonly(src, target):
        run("mount", "--bind", src, target)
        run("mount", "-o", "remount,bind,ro,nosuid,nodev,noexec", target)

    for rel in ("boot", "usr/lib/modules", "usr/lib/firmware"):
        path = directory(rel)
        readonly(path, path)
    for rel in ("run", "var/log", "var/lib/dbus", "dev", "tmp", "var/tmp"):
        mode = "1777" if rel.endswith("tmp") else "0755"
        dev = "dev" if rel == "dev" else "nodev"
        run("mount", "-t", "tmpfs", "-o", f"mode={mode},size=128M,nosuid,{dev}", "tmpfs", directory(rel))
    for name, minor in (("null", 3), ("zero", 5), ("random", 8), ("urandom", 9)):
        run("mknod", "-m", "0666", root / "dev" / name, "c", "1", minor)
    (root / "dev/fd").symlink_to("/proc/self/fd")
    (root / "run/os-fixes").mkdir()
    readonly(HERE, root / "run/os-fixes")


def stable_files(root):
    """Preserve the account, access policy and boot data across the browser transition."""
    files = [root / p for p in ("etc/sudoers", "etc/hostname", "etc/passwd", "etc/group", "etc/shadow",
             "etc/gshadow", "etc/machine-id")]
    for rel in ("boot", "etc/sudoers.d", "etc/ssh", "var/backups"):
        files.extend(sorted((root / rel).rglob("*")))
    return {str(p.relative_to(root)): (os.readlink(p) if p.is_symlink() else file_digest(p))
            for p in files if p.is_symlink() or p.is_file()}


def transaction(root):
    require(os.getpid() == 1 and os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt"),
            "Installer requires a disposable mount namespace")
    guard(root)
    isolated_mounts(root)
    policy = root / "usr/sbin/policy-rc.d"
    require(not policy.is_symlink() and not policy.exists(), "Unexpected service policy")
    before = inventory((root / STATUS).read_bytes())
    check_optional_set((root / STATUS).read_bytes())
    predicted = before.copy()
    for key in RETIRE:
        del predicted[key]

    def chroot(*args, capture=False):
        env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", DEBIAN_FRONTEND="noninteractive",
                   LANG="C", LC_ALL="C", HOME="/root", SYSTEMD_OFFLINE="1",
                   DPKG_COLORS="never", DPKG_DEB_THREADS_MAX="2")
        return subprocess.run(["chroot", str(root), *args], env=env, check=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else None).stdout

    def authenticate(suite):
        receipt = "/run/" + suite + "-verified"
        chroot("/usr/bin/sqv", "--keyring", "/" + KEYRING, "--cleartext", "--output",
               receipt, "/run/os-fixes/" + suite + "-InRelease")
        return (root / receipt[1:]).read_text(encoding="utf-8")

    validate_bundle(HERE, authenticate)
    print("FACTORY_DEBIAN_SIGNATURES=PASS", flush=True)
    args = []
    for pkg in pins()["packages"]:
        name = pkg["name"]
        expected = None if name in NEW else (pkg["old"], pkg["arch"])
        require(before.get(name) == expected, "Wrong original package: " + name)
        predicted[name] = (pkg["version"], pkg["arch"])
        args.append("/run/os-fixes/" + name + ".deb")

    policy.write_text("#!/bin/sh\nexit 101\n", encoding="ascii")
    policy.chmod(0o755)
    try:
        # Only the three new Firefox packages may be missing from the donor.
        # Exact removals only in this factory copy, with no autoremove and no network.
        require(not chroot("/usr/bin/dpkg", "--audit", capture=True).strip(), "Unclean starting packages")
        chroot("/usr/bin/dpkg", "--log=/run/os-upgrade.log", "--force-confold", "--install", *args)
        # This one unmanaged policy is not owned by dpkg. Remove only its pinned
        # copy from the pristine disposable system, after Firefox has installed.
        old = root / PORTAL
        require(old.resolve() == old and file_digest(old) == PORTAL_HASH, "Wrong donor browser policy")
        old.unlink()
        chroot("/usr/bin/dpkg", "--log=/run/os-upgrade.log", "--purge", *RETIRE.keys())
        require(not chroot("/usr/bin/dpkg", "--audit", capture=True).strip(), "Incomplete package transaction")
        require(inventory((root / STATUS).read_bytes()) == predicted, "Unexpected package set or versions")
        chroot("/usr/bin/apt-get", "-o", "Dir::Etc::sourcelist=-", "-o", "Dir::Etc::sourceparts=-",
               "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
               "--no-download", "--no-remove", "check")
        chroot("/usr/sbin/visudo", "-c")
        chroot("/usr/bin/openssl", "version")
        smoke(root, chroot)
    finally:
        policy.unlink(missing_ok=True)


def install(root):
    guard(root)
    ssh_defaults(root)
    before = stable_files(root)
    # Unsharing ensures temporary mounts are discarded on failure too. Nothing
    # exposes the builder's /dev, /sys, service sockets or processes to dpkg.
    run("unshare", "--mount", "--net", "--pid", "--fork", "--propagation", "private",
        "--mount-proc=" + str(root / "proc"), "/usr/bin/python3", "-I", "-B",
        HERE / "stage.py", "_transaction", root)
    require(before == stable_files(root), "Boot, sudo or account data changed")
    require(not (root / "var/lib/dbus/machine-id").exists(), "D-Bus identity leaked")
    verify(root)
    print("FACTORY_DEBIAN_UPGRADE=PASS", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify", "_transaction"):
        raise SystemExit("usage: stage.py install|verify MOUNTED_SYSTEM")
    target = Path(sys.argv[2]).absolute()
    {"install": install, "verify": verify, "_transaction": transaction}[sys.argv[1]](target)

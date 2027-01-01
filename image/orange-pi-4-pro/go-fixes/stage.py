"""Install and check local ARM64 Go security rebuilds on a clean mounted factory root."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PACKAGES = {
    "caddy_2.11.9-0caribou1_arm64.deb": "a25224b351b87c0c906cb5ffc606a799dbe4be033ef913aacd30198922586cdf",
    "tailscale_1.106.6+caribou1_arm64.deb": "781eb7bb2c6505e432cb78d64368946dfb552134987cef35b890e875b1587a16",
}
ORIGINAL = {
    "usr/bin/caddy": "58a567f8b5de780eab2b6f310ee0d043f30dacf363e6d3909302aff0fe6c2323",
    "usr/bin/tailscale": "f56aaf3f64e2e9843b55dd4760bb097c62df01b255dae79b4d2680b387dae464",
    "usr/sbin/tailscaled": "3978859251e2f996d0c8dd44a5966c51876c15221eb6970fd6b4239f2457544b",
}
BINARIES = {
    "usr/bin/caddy": "4d8a66ed5a087a9947dcda208d4e2386f8f2d168927066c5793af3c56bdf2a4d",
    "usr/bin/tailscale": "46a0d5dde94a5c18f0fc26fc3806ebf6d1e48ee0c61cd2c5f0bf194823fd74e7",
    "usr/sbin/tailscaled": "a40d24d651ec6b5fb2d47f2d28d786c96865a65ad714ae747c6ff8431c58a178",
}
VENDOR_UNIT = "b975caad21103ab3086998b56e0003181e7473819921226bb22d243a4df7e7f6"
UNITS = "etc/systemd/system/"
CONFIG = "etc/steveos/ssmp.Caddyfile"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path):
    require(path.resolve(strict=True) == path and path.is_file(), "Unsafe input " + str(path))
    return path


def payload():
    bundle = HERE.parents[3] / "go-remediation/bundle"
    result = {"stage.py": regular(HERE / "stage.py").read_bytes()}
    for name, pin in PACKAGES.items():
        data = regular(bundle / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == pin, "Unreviewed Go package " + name)
        result[name] = data
    return result


def check(read, chunks=None):
    """Read regular files on the guest or through the release host's ext4 reader."""
    status = read("var/lib/dpkg/status").decode().split("\n\n")
    for file in PACKAGES:
        name, version, _ = file.split("_")
        records = [x for x in status if x.startswith("Package: " + name + "\n")]
        require(len(records) == 1 and {"Status: install ok installed", "Architecture: arm64",
                "Version: " + version} <= set(records[0].splitlines()), "Wrong dpkg state " + name)
    for path, pin in BINARIES.items():
        digest = hashlib.sha256()
        for data in chunks(path) if chunks else (read(path),):
            digest.update(data)
        require(digest.hexdigest() == pin, "Unexpected ARM64 executable " + path)
    require(hashlib.sha256(read("usr/lib/systemd/system/tailscaled.service")).hexdigest()
            == VENDOR_UNIT, "Tailscale vendor unit changed")
    require(b"--tun=userspace-networking" in read(UNITS + "tailscaled.service.d/90-steve-userspace.conf"),
            "Missing Tailscale userspace mode")
    service = read(UNITS + "steve5150-caddy.service")
    require({b"User=caddy", b"Group=caddy", b"ConditionPathExists=/var/lib/steveos/owner-ready",
             b"ExecStart=/usr/bin/caddy run --config /etc/steveos/ssmp.Caddyfile --adapter caddyfile"}
            <= set(service.splitlines()), "Unexpected CSMP Caddy service")
    conf = read(CONFIG)
    require(all(x in conf for x in (b"caribou.local:5150", b"tls internal", b"skip_install_trust",
            b"reverse_proxy 127.0.0.1:5151", b"admin off")), "Unexpected CSMP route")


def verify(root):
    check(lambda rel: regular(root / rel).read_bytes())
    for path in BINARIES:
        st = (root / path).lstat()
        require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), st.st_nlink) == (0, 0, 0o755, 1),
                "Wrong executable permissions " + path)
    units = root / UNITS
    require(os.readlink(units / "tailscaled.service") == "/dev/null", "Tailscale mask missing")
    wants = units / "multi-user.target.wants"
    for name in ("tailscaled.service", "caddy.service", "caddy-api.service"):
        require(not os.path.lexists(wants / name), "Vendor service enabled " + name)
    for name in ("steve5150-caddy.service", "steve-tailnet-control.service"):
        require((wants / name).is_symlink() and os.readlink(wants / name) in ("../" + name, "/" + UNITS + name),
                "Missing appliance service " + name)
    print("FACTORY_GO_PACKAGES=PASS")


def run(*args, timeout=120):
    result = subprocess.run(args, stdout=subprocess.PIPE, text=True, check=True, timeout=timeout,
                            stdin=subprocess.DEVNULL)
    return result.stdout


def runtime_check(root):
    # Validate the real config as the real service user. PKI scratch must never
    # occupy the installed ext4 filesystem, including unallocated blocks.
    temp = root / "tmp"
    require(temp.is_dir() and temp.resolve(strict=True) == temp, "Unexpected /tmp")
    run("unshare", "--mount", "--propagation", "private", "--", "/bin/sh", "-ec", """
        mount -t tmpfs -o nodev,nosuid,noexec,mode=1777,size=32M tmpfs "$1/tmp"
        chroot --userspec=caddy:caddy --groups='' "$1" /usr/bin/env -i \
          HOME=/tmp XDG_DATA_HOME=/tmp XDG_CONFIG_HOME=/tmp GOMAXPROCS=2 \
          /usr/bin/caddy validate --config /etc/steveos/ssmp.Caddyfile --adapter caddyfile
    """, "validate", str(root))
    for cmd, version in [(("/usr/bin/caddy","version"), "2.11.9"),
                         (("/usr/bin/tailscale","version"), "1.106.6"),
                         (("/usr/sbin/tailscaled","--version"), "1.106.6")]:
        actual = run("chroot", str(root), "/usr/bin/env", "-i", "HOME=/tmp", "GOMAXPROCS=2", *cmd)
        require(version in actual, "Unexpected version " + cmd[0])
    print("FACTORY_GO_RUNTIME=PASS")


def install(root):
    require(os.geteuid() == 0 and root != Path("/") and os.path.ismount(root)
            and not os.path.lexists(root / "var/lib/steveos/owner-ready")
            and not (root / "run/systemd/system").exists(), "Expected an offline unowned mount")
    for rel, pin in ORIGINAL.items():
        with regular(root / rel).open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == pin,
                    "Unexpected base executable " + rel)
    for rel in ("var/tmp", "usr/sbin"):
        path = root / rel
        require(path.resolve(strict=True) == path and path.is_dir(), "Unexpected root layout")
    require(stat.S_ISCHR((root / "dev/null").lstat().st_mode), "Missing staging /dev/null")
    policy = root / "usr/sbin/policy-rc.d"
    with tempfile.TemporaryDirectory(prefix="go-fixes-", dir=root / "var/tmp") as tmp:
        files = []
        for name, pin in PACKAGES.items():
            package = Path(tmp) / name
            shutil.copyfile(regular(HERE / name), package)
            with package.open("rb") as data:
                require(hashlib.file_digest(data, "sha256").hexdigest() == pin,
                        "Wrong package " + name)
            files.append("/" + package.relative_to(root).as_posix())
        with policy.open("xb") as stream:
            stream.write(b"#!/bin/sh\nexit 101\n")
        try:
            policy.chmod(0o755)
            run("chroot", str(root), "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
                "/usr/bin/dpkg", "--install", *files, timeout=360)
        finally:
            policy.unlink()
    units = root / UNITS
    for name in ("caddy.service", "caddy-api.service", "tailscaled.service"):
        if os.path.lexists(units / "multi-user.target.wants" / name):
            run("systemctl", "--root=" + str(root), "disable", name)
    if not os.path.lexists(units / "tailscaled.service"):
        run("systemctl", "--root=" + str(root), "mask", "tailscaled.service")
    verify(root)
    runtime_check(root)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify"):
        raise SystemExit("Usage: stage.py install|verify OFFLINE_ROOT")
    root = Path(sys.argv[2]).resolve(strict=True)
    require(root != Path("/"), "Refusing live root")
    (install if sys.argv[1] == "install" else verify)(root)

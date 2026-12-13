"""Stage the reviewed, owner-controlled networking features on a fresh Orange Pi root."""

import argparse
import hashlib
from pathlib import Path
import runpy
import subprocess
import tarfile
import tempfile


ARCHIVES = {
    "upload-wifi-runtime.tar.gz": "5909eccfb8159ecda603fd963680107f9ee2dfa332a30576377b79c4d7d21515",
    "tailscale-runtime.tar.gz": "45fd6c8ccf7ff8f8e5bb486214954df64be269c782077e4f6705e66e6f84d110",
}
UPLOAD_MODULES = ("worker.py", "model.py", "probe.py", "manager.py",
                  "session_manager.py", "session_lifecycle.py", "client.py")
UPLOAD_UNITS = ("steve-upload-wifi.service", "steve-upload-wifi.socket")
READY = "/var/lib/steveos/owner-ready"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_packages(source, directory):
    if digest(source) != ARCHIVES[source.name]:
        raise ValueError(f"Unexpected signed package bundle: {source.name}")
    directory.mkdir()
    with tarfile.open(source, "r:gz") as archive:
        names = set()
        for member in archive.getmembers():
            if (not member.isfile() or Path(member.name).name != member.name
                    or member.name in names
                    or not (member.name == "SHA256SUMS" or member.name.endswith("_arm64.deb"))):
                raise ValueError(f"Unexpected package archive entry: {member.name}")
            names.add(member.name)
            with archive.extractfile(member) as stream:
                (directory / member.name).write_bytes(stream.read())
    packages = sorted(directory.glob("*.deb"))
    if not packages:
        raise ValueError(f"No ARM64 packages in {source.name}")
    checksums = (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    if sorted(line.split()[1] for line in checksums) != [p.name for p in packages]:
        raise ValueError(f"Unexpected package manifest: {source.name}")
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=directory, check=True)
    return packages


def put(path, content, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Missing or ambiguous networking anchor: {old}")
    return text.replace(old, new)


def install_packages(root, source):
    policy = root / "usr/sbin/policy-rc.d"
    if policy.exists() or policy.is_symlink():
        raise ValueError("Unexpected pre-existing service activation policy")
    with tempfile.TemporaryDirectory(prefix="caribou-network-", dir=root / "var/tmp") as scratch:
        temp = Path(scratch)
        packages = []
        for name in ARCHIVES:
            packages.extend(checked_packages(source / name, temp / name))
        put(policy, "#!/bin/sh\nexit 101\n", mode=0o755)
        try:
            subprocess.run(["chroot", str(root), "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
                            "/usr/bin/dpkg", "--install",
                            *("/" + str(p.relative_to(root)) for p in packages)], check=True)
        finally:
            policy.unlink()


def install_upload(root, source):
    source = source / "network-upload"
    destination = root / "usr/local/libexec/steve-upload-wifi"
    units = root / "etc/systemd/system"
    for name in UPLOAD_MODULES:
        code = (source / name).read_text(encoding="utf-8")
        if name == "worker.py":
            code = replace_once(code, "/run/steve-provisioned", READY)
        if name == "model.py":
            code = replace_once(code, "SSID='Steve-Upload-Test'", "SSID='Caribou-Upload'")
            code = replace_once(code, "{'steve.local','steveos.local'}",
                                "{'steve.local','steveos.local','caribou.local'}")
        put(destination / name, code)
    for name in UPLOAD_UNITS:
        unit = (source / name).read_text(encoding="utf-8")
        unit = replace_once(unit, "Description=Steve ", "Description=Caribou ")
        if name.endswith(".service"):
            unit = replace_once(unit, "/run/steve-provisioned", READY)
            unit = replace_once(unit, "/srv/frameos/state/steve5150/caddy-data", "/var/lib/steveos-caddy")
            unit = replace_once(unit, "[Service]\n", "[Service]\nEnvironment=STEVE_UPLOAD_HOSTNAME=caribou.local\n")
        put(units / name, unit)
    pairing = root / "srv/frameos/steve5150/app/steve5150/manage.py"
    put(pairing, replace_once(pairing.read_text(encoding="utf-8"),
                              "S:Steve-Upload-Test;", "S:Caribou-Upload;"))
    put(units / "steve-upload-wifi.service.d/40-caribou-capability.conf",
        "[Service]\nAmbientCapabilities=CAP_SETUID\n")
    subprocess.run(["systemctl", f"--root={root}", "enable", "steve-upload-wifi.socket"], check=True)


def install_recovery(root, source):
    worker = source / "caribou-wifi-recovery.py"
    if not worker.is_file():
        return
    lib = root / "usr/local/libexec/caribou-wifi-recovery"
    units = root / "etc/systemd/system"
    put(lib / worker.name, worker.read_text(encoding="utf-8"))
    store = source / "network-recovery/settings_store.py"
    put(lib / store.name, store.read_text(encoding="utf-8"))
    for name in ("caribou-wifi-recovery@.service", "caribou-wifi-recovery-boot.service"):
        put(units / name, (source / name).read_text(encoding="utf-8"))
    put(units / "NetworkManager.service.d/45-caribou-wifi-recovery.conf",
        "[Unit]\nWants=caribou-wifi-recovery-boot.service\nAfter=caribou-wifi-recovery-boot.service\n")


def install(root, source):
    if (root / READY.lstrip("/")).exists() or root == Path("/"):
        raise ValueError("Use a fresh offline Caribou image")
    install_packages(root, source)
    install_tailnet = runpy.run_path(str(source / "install-tailnet.py"))["install"]
    install_tailnet(root, source)
    install_upload(root, source)
    install_recovery(root, source)

    # The broker is gated until the owner wizard commits. Start the same
    # enabled unit immediately at the end of commissioning, as on later boots.
    launcher = root / "usr/local/libexec/steveos-owner-setup"
    code = launcher.read_text(encoding="utf-8")
    anchor = "/usr/bin/systemctl --no-block start steveos-frameos-smoke.service"
    put(launcher, replace_once(code, anchor, anchor + " steve-tailnet-control.service"),
        mode=launcher.stat().st_mode & 0o777)
    print("FACTORY_NETWORKING_RUNTIME_CHECK=PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", type=Path)
    parser.add_argument("inputs", type=Path)
    arguments = parser.parse_args()
    install(arguments.system.resolve(strict=True), arguments.inputs.resolve(strict=True))

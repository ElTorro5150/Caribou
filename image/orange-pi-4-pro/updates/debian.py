"""The only package manager adapter. Runs on Trixie under systemd."""
import os
from pathlib import Path
import re
import shutil
import subprocess

BASE = Path("/usr/local/libexec/caribou-updates")
LISTS = Path("/var/lib/caribou-updates/lists")
ORIGIN = "origin=Debian,codename=trixie-security,label=Debian-Security,component=main"
BROWSER_PACKAGES = ("firefox-esr", "libvpx9", "libevent-2.1-7t64")
HOLD = "^(linux-image|linux-headers|linux-modules|linux-base|firmware-|flash-kernel|u-boot|grub|armbian|orangepi|initramfs-tools|caribou-|steveos-|frameos)"


def require(ok):
    if not ok:
        raise RuntimeError("Unexpected APT policy or missing security index")


def verify():
    require(os.environ.get("APT_CONFIG") == str(BASE / "apt.conf"))
    import apt
    import apt_pkg
    cfg = apt_pkg.config
    require(cfg.find_file("Dir::Etc::sourcelist") == str(BASE / "security.sources"))
    require(cfg.find("Dir::Etc::sourceparts") == "-")
    require(Path(cfg.find_dir("Dir::State::lists")) == LISTS)
    require(cfg.value_list("Unattended-Upgrade::Origins-Pattern") == [ORIGIN])
    require(not cfg.value_list("Unattended-Upgrade::Allowed-Origins"))
    patterns = cfg.value_list("Unattended-Upgrade::Package-Blacklist")
    require(HOLD in patterns)
    # The portal engine must follow the same authenticated upgrades as other Debian packages.
    require(not cfg.value_list("Unattended-Upgrade::Package-Whitelist"))
    require(not any(re.match(pattern, name) for pattern in patterns for name in BROWSER_PACKAGES))
    require(cfg.find_b("Acquire::Check-Valid-Until", False) and cfg.find_b("Acquire::Check-Date", False))
    for key in ("APT::Get::AllowUnauthenticated", "Acquire::AllowInsecureRepositories",
                "Acquire::AllowDowngradeToInsecureRepositories", "Unattended-Upgrade::Automatic-Reboot",
                "Unattended-Upgrade::AutoFixInterruptedDpkg", "Unattended-Upgrade::InstallOnShutdown",
                "Unattended-Upgrade::Remove-New-Unused-Dependencies", "Unattended-Upgrade::Remove-Unused-Dependencies",
                "Unattended-Upgrade::Remove-Unused-Kernel-Packages", "APT::Periodic::Enable"):
        require(not cfg.find_b(key, True))
    require((BASE / "security.sources").read_text().splitlines() == [
        "Types: deb", "URIs: https://deb.debian.org/debian-security", "Suites: trixie-security",
        "Components: main", "Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg",
        "Check-Valid-Until: yes"])
    return apt, apt_pkg


def refresh():
    verify()
    LISTS.mkdir(exist_ok=True, mode=0o755)
    subprocess.run(["/usr/bin/apt-get", "--error-on=any", "-q", "update"], check=True,
                   timeout=900, stdin=subprocess.DEVNULL)


def approved(origin):
    return (origin.origin == "Debian" and origin.codename == "trixie-security"
            and origin.label == "Debian-Security" and origin.component == "main"
            and origin.site == "deb.debian.org")


def inventory():
    apt, apt_pkg = verify()
    cache = apt.Cache(memonly=True)
    try:
        indexes = [f for f in cache._cache.file_list if f.site]
        require(indexes and all(approved(f) for f in indexes) and cache.broken_count == 0)
        require(any(f.architecture == "arm64" for f in indexes))
        found, restricted = [], []
        browser = {}
        patterns = apt_pkg.config.value_list("Unattended-Upgrade::Package-Blacklist")
        for pkg in cache:
            if not pkg.is_installed:
                continue
            if pkg.name in BROWSER_PACKAGES:
                browser[pkg.name] = pkg.installed.version
            if pkg.candidate is None:
                continue
            if apt_pkg.version_compare(pkg.candidate.version, pkg.installed.version) <= 0:
                continue
            require(any(o.trusted and approved(o) for o in pkg.candidate.origins))
            found.append(pkg.name)
            if (pkg._pkg.selected_state == apt_pkg.SELSTATE_HOLD
                    or any(re.match(pattern, pkg.name) for pattern in patterns)):
                restricted.append(pkg.name)
        # Keep a local record with every check and after installation. Never reinstall
        # removed packages or fetch a browser from an unapproved origin.
        for name in BROWSER_PACKAGES:
            state = "held" if name in restricted else "update available" if name in found else "no candidate upgrade"
            print("Guest Wi-Fi package", name, browser.get(name, "missing"), state, flush=True)
        print("Debian security candidates:", ", ".join(sorted(found)) or "none", flush=True)
        if restricted:
            print("Held for review:", ", ".join(sorted(restricted)), flush=True)
        return len(found), len(restricted)
    finally:
        cache.close()


def install():
    verify()
    if shutil.disk_usage("/").free < 1024 ** 3:
        raise OSError("Insufficient root filesystem space")
    # Never kill dpkg on a timer. Debian defers upgrades requiring an interactive choice.
    subprocess.run(["/usr/bin/systemd-inhibit", "--what=shutdown:sleep", "--mode=block",
                    "--who=Caribou", "--why=Applying security updates",
                    "/usr/bin/unattended-upgrade", "--minimal-upgrade-steps"],
                   stdin=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    # Offline build preflight. No index refresh, downloads or mutations.
    verify()
    print("CARIBOU_APT_POLICY=PASS")

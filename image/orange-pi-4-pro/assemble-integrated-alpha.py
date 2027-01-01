#!/usr/bin/env python3
"""Install the verified slideshow and schedule into a mounted Alpha 3 image."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

SMOKE_SHA = "f258a88d919389ff8cd49084e0eef747be020662ae2fa75ead0f095b8405c725"
SCHEDULE_SHA = "e3a6cb63d24da15918d98d2e6894bcba24080aec4564da7ebcf1e4fd8c33382d"
EVDEV = "libevdev2_1.13.4+dfsg-1_arm64.deb"
DRM = "libdrm2_2.4.124-2_arm64.deb"
INIT = """import json, os, secrets, tempfile
from pathlib import Path

profile = Path('/opt/steveos/frameos-smoke/frame.json')
data = json.loads(profile.read_text())
if data.get('bindHost') != '127.0.0.1':
    raise SystemExit('FrameOS must bind to loopback')
if not data.get('frameAccessKey'):
    with tempfile.NamedTemporaryFile(mode='w', dir=profile.parent, delete=False) as tmp:
        os.fchown(tmp.fileno(), 0, profile.stat().st_gid)
        os.fchmod(tmp.fileno(), 0o640)
        data['frameAccessKey'] = secrets.token_hex(32)
        json.dump(data, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, profile)
"""
INIT_UNIT = """[Unit]
Description=Initialize the per-device SteveOS FrameOS credential
After=local-fs.target
Before=steveos-frameos-smoke.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steveos-init-frameos-profile.py
RemainAfterExit=yes
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/opt/steveos/frameos-smoke
"""


OWNER_SETUP = """#!/bin/sh
set -eu
ready=/var/lib/steveos/owner-ready
test ! -e "$ready" || exit 0
switch_console() {
    /usr/bin/python3 -I -B -c 'import fcntl, sys; f = open("/dev/tty0", "rb", buffering=0); fcntl.ioctl(f, 0x5606, int(sys.argv[1]))' "$1"
}
# Keep the boot log available while preventing late messages on this VT.
printk=/proc/sys/kernel/printk
console_settings=$(/usr/bin/cat "$printk")
console_level=${console_settings%%[[:space:]]*}
case "$console_level" in
    ''|*[!0-9]*) exit 1 ;;
esac
restore_console_log() {
    printf '%s\\n' "$console_level" > "$printk"
}
trap restore_console_log EXIT
trap 'exit 1' HUP INT TERM
printf '1\\n' > "$printk"
switch_console 3
printf '\\033[2J\\033[H'
printf '%s\\n' 'SteveOS first boot' 'Choose a password for the steve administrator account.' 'Password characters are hidden while you type.'
while ! /usr/bin/passwd steve || ! /usr/bin/passwd -S steve | /usr/bin/grep -q '^steve P '; do
    printf '%s\\n' 'Password setup did not complete. Try again.'
    sleep 2
done
/usr/bin/install -d -m 0755 /var/lib/steveos
/usr/bin/install -m 0644 /dev/null "$ready"
printf '%s\\n' 'Password saved. Starting the slideshow.'
switch_console 1 || true
restore_console_log
trap - EXIT HUP INT TERM
/usr/bin/systemctl --no-block start steveos-frameos-smoke.service steveos-menu-power.socket
"""
OWNER_UNIT = """[Unit]
Description=Set the SteveOS owner password on the display
ConditionPathExists=!/var/lib/steveos/owner-ready
After=systemd-user-sessions.service
Conflicts=getty@tty3.service

[Service]
Type=simple
ExecStart=/usr/local/libexec/steveos-owner-setup
StandardInput=tty-force
StandardOutput=tty
StandardError=tty
TTYPath=/dev/tty3
TTYReset=yes
TTYVHangup=yes

[Install]
WantedBy=multi-user.target
"""


def run(*args):
    subprocess.run(args, check=True)


def verify(path, expected):
    with path.open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")


def embedded(path, marker):
    return path.read_text().split(f"<<'{marker}'\n", 1)[1].split(f"\n{marker}\n", 1)[0] + "\n"


def put(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as file:
        file.write(text)
    path.chmod(mode)


def install_wifi(root, inputs):
    bundle = inputs / "wifi-runtime.tar.gz"
    if not bundle.is_file():
        return
    verify(bundle, "8b697cd3848d1890eae6558f69faba6f309b4eab2a0bb7aa98068003f4334c39")
    with tempfile.TemporaryDirectory(prefix="steve-wifi-", dir=root / "var/tmp") as directory:
        scratch = Path(directory)
        run("tar", "--no-same-owner", "-xzf", bundle, "-C", scratch)
        run("chroot", str(root), "/bin/sh", "-eu", "-c", 'cd "$1"; sha256sum -c SHA256SUMS', "wifi", "/" + str(scratch.relative_to(root)))
        policy = root / "usr/sbin/policy-rc.d"
        temporary_policy = not policy.exists() and not policy.is_symlink()
        if temporary_policy:
            put(policy, "#!/bin/sh\nexit 101\n", mode=0o755)
        try:
            packages = ["/" + str(item.relative_to(root)) for item in sorted(scratch.glob("*.deb"))]
            if len(packages) != 15:
                raise ValueError("Unexpected Wi-Fi package set")
            run("chroot", str(root), "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive", "/usr/bin/dpkg",
                "--install", *packages)
        finally:
            if temporary_policy:
                policy.unlink()
    put(root / "etc/NetworkManager/conf.d/90-steveos-wifi-only.conf",
        "[main]\ndns=none\nhostname-mode=none\nno-auto-default=*\n\n[keyfile]\nunmanaged-devices=*,except:interface-name:wlan0\n")
    put(root / "etc/modules-load.d/steveos-opi-wifi.conf", "aic8800_fdrv\n")
    run("systemctl", f"--root={root}", "enable", "NetworkManager.service")


def install_portal(root, inputs):
    archive = inputs / "portal-packages.tar.gz"
    if not archive.is_file():
        return
    verify(archive, "ff43650376ba106b62686e858c870db34028edce66d9d75a067a1c832a73962d")
    with tempfile.TemporaryDirectory(prefix="steve-portal-", dir=root / "var/tmp") as directory:
        packages = Path(directory)
        run("tar", "--no-same-owner", "-xzf", archive, "-C", packages)
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=packages, check=True)
        policy = root / "usr/sbin/policy-rc.d"
        if policy.exists() or policy.is_symlink():
            raise ValueError("Existing service policy in browser image root")
        put(policy, "#!/bin/sh\nexit 101\n", mode=0o755)
        try:
            package_paths = ["/" + str(path.relative_to(root)) for path in sorted(packages.glob("*.deb"))]
            run("chroot", str(root), "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
                "/usr/bin/dpkg", "--install", *package_paths)
            run("chroot", str(root), "/usr/bin/apt-get", "check")
        finally:
            policy.unlink()
    run("chroot", str(root), "/usr/sbin/useradd", "--system", "--user-group", "--no-create-home",
        "--home-dir", "/run/steveos-portal/home", "--shell", "/usr/sbin/nologin", "steve-portal")
    for name in ("steveos-portal", "steveos-portal-browser"):
        put(root / "usr/local/libexec" / (name + ".py"), (inputs / (name + ".py")).read_text(encoding="utf-8"))
        put(root / "etc/systemd/system" / (name + ".service"), (inputs / (name + ".service")).read_text())
    put(root / "etc/steveos/portal-xorg.conf", (inputs / "portal-xorg.conf").read_text())
    put(root / "etc/steveos/portal-keyboard.xml", (inputs / "portal-keyboard.xml").read_text(encoding="utf-8"))
    put(root / "etc/chromium/policies/managed/steveos-portal.json",
        (inputs / "portal-chromium-policy.json").read_text())
    put(root / "etc/systemd/system/steve-display-schedule.service.d/50-portal-display.conf",
        "[Unit]\nConditionPathExists=!/run/steveos-portal/display-claimed\n")
    put(root / "etc/systemd/system/steveos-frameos-smoke.service.d/50-portal-display.conf",
        "[Unit]\nConditionPathExists=!/run/steveos-portal/display-claimed\n")


def install_weather(root, inputs):
    if not (inputs / "steveos-weather.py").is_file():
        return
    destination = root / "usr/local/libexec/steveos-weather"
    for name in ("steveos-weather.py", "weather.py"):
        put(destination / name, (inputs / name).read_text(encoding="utf-8"), mode=0o755 if name == "steveos-weather.py" else 0o644)
    (root / "usr/local/bin/steveos-weather").symlink_to("/usr/local/libexec/steveos-weather/steveos-weather.py")
    for name in ("steveos-weather.service", "steveos-weather-refresh.service", "steveos-weather-refresh.timer"):
        put(root / "etc/systemd/system" / name, (inputs / name).read_text())
    run("systemctl", f"--root={root}", "enable", "steveos-weather.service", "steveos-weather-refresh.timer")


def main(root, inputs):
    if not root.is_mount() or "VERSION_CODENAME=trixie" not in (root / "usr/lib/os-release").read_text():
        raise ValueError("A mounted Debian 13 Alpha 3 root is required")
    if (root / "etc/hostname").read_text().strip() != "steveos":
        raise ValueError("The base image is not SteveOS Alpha 3")
    verify(inputs / "frameos-smoke.tar.gz", SMOKE_SHA)
    verify(inputs / "schedule-source-review.tar.gz", SCHEDULE_SHA)
    verify(inputs / EVDEV, "abdb9ca2f0a27d88ec16b480f346d1d6c183c59e3d071734ba8d8b9794aacfc6")
    verify(inputs / DRM, "b535506630bb6a9a616bc07caf3b29915f980d8c3437852fb96ea64fb1a8a3f8")
    runtime = root / "opt/steveos/frameos-smoke"
    runtime.parent.mkdir(parents=True, exist_ok=True)
    if runtime.exists():
        raise ValueError("FrameOS runtime is already present")
    libexec = root / "usr/local/libexec"
    libexec.mkdir(parents=True, exist_ok=True)
    units = root / "etc/systemd/system"
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        run("tar", "--no-same-owner", "-xzf", inputs / "frameos-smoke.tar.gz", "-C", runtime.parent)
        run("tar", "--no-same-owner", "-xzf", inputs / "schedule-source-review.tar.gz", "-C", tmp)
        run("dpkg-deb", "-x", inputs / EVDEV, runtime / "deps")
        run("dpkg-deb", "-x", inputs / DRM, runtime / "drm")
        profile = runtime / "frame.json"
        data = json.loads(profile.read_text())
        if data["bindHost"] != "127.0.0.1" or data["width"] != 1280 or data["height"] != 800 or data["grabKeyboard"]:
            raise ValueError("Unexpected smoke profile")
        data["assetsPath"] = "/opt/steveos/frameos-smoke/assets"
        data.pop("frameAccessKey", None)
        profile.write_text(json.dumps(data) + "\n")
        gid = int(next(line.split(":")[2] for line in (root / "etc/group").read_text().splitlines()
                       if line.startswith("steve:")))
        shutil.chown(profile, user=0, group=gid)
        profile.chmod(0o640)
        (runtime / "state").symlink_to("/var/lib/steveos-frameos-smoke")
        for name in ("steve-display-schedule.py", "steve-touch-schedule.py", "steve-touch-wake.py"):
            shutil.copyfile(tmp / "admin" / name, libexec / name)
        management = libexec / "steve-display-management"
        management.mkdir()
        for name in ("display_control.py", "touch_wake.py"):
            shutil.copyfile(tmp / "steve5150" / name, management / name)
        shutil.copyfile(tmp / "image/orange-pi-4-pro/steve-hdmi-power.py", libexec / "steve-hdmi-power")
        (libexec / "steve-hdmi-power").chmod(0o755)
        for name in ("steve-display-schedule.service", "steve-touch-wake.service"):
            shutil.copyfile(tmp / "image/orange-pi-4-pro" / name, units / name)
        shutil.copyfile(tmp / "deploy/steve5150/steve-display-schedule.timer", units / "steve-display-schedule.timer")
    run(sys.executable, str(inputs / "build-touch-menu.py"), str(runtime), str(inputs / "steve-5150-control-menu.json"))
    unit = embedded(inputs / "install-frameos-smoke.sh", "UNIT")
    unit = unit.replace("After=network.target", "After=network.target steveos-init-frameos-profile.service\nRequires=steveos-init-frameos-profile.service")
    unit = unit.replace("[Unit]", "[Unit]\nConditionPathExists=/var/lib/steveos/owner-ready", 1)
    run("chroot", str(root), "/usr/sbin/usermod", "-p", "!", "steve")
    for action in ("poweroff", "reboot"):
        put(root / f"usr/local/bin/{action}", f"""#!/bin/sh
if [ "$#" -ne 0 ]; then
    printf '%s\\n' 'Usage: {action}' >&2
    exit 2
fi
exec /usr/bin/sudo -n -- /usr/bin/systemctl {action}
""", mode=0o755)
        put(root / f"etc/sudoers.d/90-steveos-{action}",
            f"steve ALL=(root) NOPASSWD: /usr/bin/systemctl {action}\n", mode=0o440)
    (root / "var/lib/steveos/owner-ready").unlink(missing_ok=True)
    put(libexec / "steveos-owner-setup", OWNER_SETUP, mode=0o755)
    shutil.copyfile(inputs / "steve-touch-schedule.py", libexec / "steve-touch-schedule.py")
    put(libexec / "steveos-menu-power.py", (inputs / "steveos-menu-power.py").read_text())
    for name in ("steveos-menu-power.socket", "steveos-menu-power@.service"):
        put(units / name, (inputs / name).read_text())
    (units / "steveos-owner-setup.service").write_text(OWNER_UNIT)
    run("systemctl", f"--root={root}", "mask", "getty@tty3.service")
    run("systemctl", f"--root={root}", "enable", "steveos-owner-setup.service")
    if (inputs / "install-ssmp.py").is_file():
        put(libexec / "steveos-first-run.py", (inputs / "steveos-first-run.py").read_text(encoding="utf-8"))
        put(libexec / "caribou-terminal.py", (inputs / "caribou-terminal.py").read_text(encoding="utf-8"))
        put(libexec / "caribou-cowbell.py", (inputs / "caribou-cowbell.py").read_text(encoding="utf-8"))
        put(units / "caribou-cowbell@.service", (inputs / "caribou-cowbell@.service").read_text())
        put(units / "caribou-terminal.service", (inputs / "caribou-terminal.service").read_text())
        for consumer in ("steveos-frameos-smoke", "steve-display-schedule", "steveos-portal"):
            put(units / (consumer + ".service.d") / "60-caribou-terminal.conf",
                (inputs / "60-caribou-terminal.conf").read_text())
        setup_state = root / "var/lib/steveos-first-run"
        setup_state.mkdir(mode=0o700)
        put(setup_state / "pending", "", mode=0o600)
        put(units / "steveos-frameos-smoke.service.d/30-first-run.conf",
            "[Service]\nExecStartPost=-+/usr/bin/python3 -I -B /usr/local/libexec/steveos-first-run.py launch\n")
    put(units / "steveos-frameos-smoke.service", unit)
    put(units / "steveos-init-frameos-profile.service", INIT_UNIT)
    put(libexec / "steveos-init-frameos-profile.py", INIT)
    display = inputs / "install-frameos-display.sh"
    put(libexec / "steveos-smoke-vt", embedded(display, "PY"), mode=0o755)
    put(units / "steveos-frameos-smoke.service.d/20-console.conf", embedded(display, "UNIT"))
    put(root / "etc/steveos/display-schedule.json",
        json.dumps({"enabled": False, "wakeTime": "07:30", "sleepTime": "19:30", "timezone": "America/Chicago"}) + "\n")
    put(libexec / "steveos-restore-ssh-identity.py", (inputs / "restore-ssh-identity.py").read_text())
    put(units / "steveos-restore-identity.service", """[Unit]
Description=Restore the per-device SteveOS identity
After=local-fs.target
Before=ssh.service NetworkManager.service steve5150-caddy.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steveos-restore-ssh-identity.py
RemainAfterExit=yes
""")
    for name in ("ssh.service", "NetworkManager.service"):
        put(units / (name + ".d") / "10-steveos-restore-identity.conf",
            "[Unit]\nRequires=steveos-restore-identity.service\nAfter=steveos-restore-identity.service\n")
    install_wifi(root, inputs)
    install_portal(root, inputs)
    install_weather(root, inputs)
    terminal = inputs / "CaribouTerminal"
    if terminal.is_dir():
        runpy.run_path(str(terminal / "install-terminal.py"))["install"](root, terminal)
    ssmp_installer = inputs / "install-ssmp.py"
    if ssmp_installer.is_file():
        runpy.run_path(str(ssmp_installer))["install"](root, inputs)
    run("systemctl", f"--root={root}", "mask", "getty@tty1.service")
    run("systemctl", f"--root={root}", "enable", "steveos-frameos-smoke.service",
        "steve-touch-wake.service", "steve-display-schedule.timer", "steveos-menu-power.socket")
    if (root / "etc/machine-id").stat().st_size or list((root / "etc/ssh").glob("ssh_host_*")):
        raise ValueError("Base image contains a device identity")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve(strict=True))

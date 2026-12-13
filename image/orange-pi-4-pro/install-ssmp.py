"""Install the shared SSMP application using the Orange Pi board profile."""
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

APP = Path("/srv/frameos/steve5150/app")
RUNTIME = Path("/opt/steveos/frameos-smoke")
STATE = Path("/var/lib/steveos-ssmp")
WEATHER = Path("/var/lib/steveos-weather")
PHOTOS = Path("/var/lib/steveos-frameos-smoke/assets")
HOST = "steveos.local"

ENV = {
    "STEVE5150_DB": STATE / "ssmp.sqlite3",
    "STEVE5150_ASSETS": PHOTOS,
    "STEVE5150_STAGING": STATE / "staging",
    "STEVE5150_BACKUP_DIR": STATE / "backups",
    "STEVE5150_DISPLAY_SCHEDULE_FILE": STATE / "display_schedule.json",
    "STEVE5150_DISPLAY_CONTROL_FILE": STATE / "display_control.json",
    "STEVE5150_FRAMEOS_FRAME_JSON": RUNTIME / "frame.json",
    "STEVE5150_FRAMEOS_SCENES_JSON": RUNTIME / "scenes.json",
    "STEVE5150_FRAMEOS_UNIT": "steveos-frameos-smoke.service",
    "STEVE5150_WEATHER_SETTINGS_FILE": WEATHER / "weather_settings.json",
    "STEVE5150_WEATHER_CACHE_FILE": WEATHER / "weather_cache.json",
    "STEVE5150_CLOCK_LOCALTIME": "/etc/localtime",
    "STEVE5150_STARTUP_SPLASH_FILE": STATE / "startup_splash.json",
    "STEVE5150_RP_ID": HOST,
    "STEVE5150_RP_NAME": "SteveOS",
    "STEVE5150_ORIGIN": f"https://{HOST}:5150",
}
APP_UNIT = """[Unit]
Description=SteveOS Settings and Media Panel
After=network.target
ConditionPathExists=/var/lib/steveos/owner-ready

[Service]
User=steve
Group=steve
WorkingDirectory=/srv/frameos/steve5150/app
EnvironmentFile=/etc/steveos/ssmp.env
Environment=PYTHONPATH=/srv/frameos/steve5150/app:/srv/frameos/steve5150/app/arm64-runtime
ExecStart=/usr/bin/python3 -P -B -m gunicorn --no-control-socket --workers 1 --threads 2 --timeout 180 --bind 127.0.0.1:5151 steve5150.wsgi:app
StateDirectory=steveos-ssmp steveos-weather
StateDirectoryMode=0700
ReadWritePaths=/var/lib/steveos-frameos-smoke/assets
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
Restart=on-failure

[Install]
WantedBy=multi-user.target
"""
CADDY = """{
    admin off
    skip_install_trust
    auto_https disable_redirects
}
steveos.local:5150 {
    tls internal
    encode gzip
    reverse_proxy 127.0.0.1:5151
}
"""
WATCH = """[Unit]
Description=Apply SteveOS settings panel display requests
[Path]
PathChanged=/var/lib/steveos-ssmp/display_control.json
PathChanged=/var/lib/steveos-ssmp/display_schedule.json
Unit=steve-display-schedule.service
[Install]
WantedBy=multi-user.target
"""
MDNS = """[Resolve]
MulticastDNS=yes
"""
WIRED_MDNS = """[Network]
MulticastDNS=yes
"""


def extract_files(archive, directory):
    # The builder runs Python 3.11 without tar extraction filters.
    members = archive.getmembers()
    for member in members:
        path = Path(member.name)
        if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
            raise ValueError(f"Unexpected archive entry: {member.name}")
    archive.extractall(directory, members=members)


def configure_quiet_boot(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    quiet = ("quiet", "systemd.show_status=false", "rd.systemd.show_status=false")
    result = []
    extra = []
    for line in lines:
        key, _, value = line.partition("=")
        if key == "extraargs":
            extra.extend(value.split())
        elif key != "console":
            result.append(line)
    extra = [arg for arg in extra if arg.partition("=")[0] not in
             {"quiet", "systemd.show_status", "rd.systemd.show_status"}]
    result.extend(("console=serial", "extraargs=" + " ".join((*extra, *quiet))))
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        pending = Path(output.name)
        output.write("\n".join(result) + "\n")
    try:
        pending.chmod(path.stat().st_mode & 0o777)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def install_artwork(root, artwork):
    def target(path):
        return root / Path(path).relative_to("/")

    def put(path, content):
        file = target(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        file.chmod(0o644)

    def patch(path, old, new):
        file = target(path)
        content = file.read_text(encoding="utf-8")
        if content.count(old) != 1:
            raise ValueError(f"Unexpected artwork template at {path}")
        file.write_text(content.replace(old, new), encoding="utf-8")

    units = Path("/etc/systemd/system")

    configure_quiet_boot(target("/boot/orangepiEnv.txt"))
    bitmap = (artwork / "boot.bmp").read_bytes()
    if (len(bitmap) != 3072054 or bitmap[:2] != b"BM"
            or bitmap[18:34] != bytes.fromhex("00050000200300000100180000000000")):
        raise ValueError("Invalid Orange Pi U-Boot bitmap")
    boot_bmp = target("/boot/boot.bmp")
    boot_bmp.write_bytes(bitmap)
    boot_bmp.chmod(0o644)

    catalog = json.loads((artwork / "catalog.json").read_text(encoding="utf-8"))
    put("/usr/share/caribou/catalog.json", json.dumps(catalog) + "\n")
    for name in (*catalog["art"], "bootloader.png", "default_icon.png"):
        if Path(name).name != name or not name.endswith(".png"):
            raise ValueError("Invalid Caribou artwork name")
        (target("/usr/share/caribou") / name).write_bytes((artwork / name).read_bytes())
    put("/usr/local/libexec/caribou-startup-splash.py",
        (artwork / "caribou-startup-splash.py").read_text(encoding="utf-8"))
    put(units / "caribou-startup-splash.service",
        (artwork / "caribou-startup-splash.service").read_text(encoding="utf-8"))
    static = APP / "steve5150/static"
    shutil.copyfile(artwork / "default_icon.png", target(static / "caribou-icon.png"))
    template = APP / "steve5150/templates/index.html"
    patch(template, "type=\"image/svg+xml\"", "type=\"image/png\"")
    patch(template, "filename='steve-icon.svg'", "filename='caribou-icon.png'")
    patch(template, "filename='steve-icon-180.png'", "filename='caribou-icon.png'")
    manifest_path = target(static / "steve.webmanifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["icons"] = [{"src": "caribou-icon.png", "sizes": "any", "type": "image/png"}]
    manifest_path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    subprocess.run(["systemctl", f"--root={root}", "enable", "caribou-startup-splash.service"], check=True)


def install_tun(root, module):
    release = "6.6.98-sun60iw2"
    kernel = root / "boot/uImage"
    if hashlib.sha256(kernel.read_bytes()).hexdigest() != "32cc4db5491a37154a582629c45bbc75a2beff2418ad8ede109bfc7aabd33950":
        raise ValueError("TUN module requires the verified Orange Pi kernel")
    if hashlib.sha256(module.read_bytes()).hexdigest() != "2e7143ae765ae8be0f28577fed8855a4a07e337ce0cc4af8a9509f90f92be04a":
        raise ValueError("Unexpected Orange Pi TUN module")
    target = root / "usr/lib/modules" / release / "updates/tun.ko"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(module, target)
    target.chmod(0o644)
    subprocess.run(["depmod", "-b", str(root), release], check=True)


def install(root, inputs):
    def target(path):
        return root / str(path).lstrip("/")

    def put(path, text, mode=0o644):
        file = target(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        file.chmod(mode)

    def enable(*units):
        subprocess.run(["systemctl", f"--root={root}", "enable", *units], check=True)

    def disable(*units):
        subprocess.run(["systemctl", f"--root={root}", "disable", *units], check=True)

    def patch(path, old, new):
        file = target(path)
        text = file.read_text()
        if text.count(old) != 1:
            raise ValueError(f"Unexpected board configuration at {path}")
        file.write_text(text.replace(old, new))

    passwd = target("/etc/passwd").read_text().splitlines()
    owner = next(line.split(":") for line in passwd if line.startswith("steve:"))
    uid, gid = map(int, owner[2:4])

    def owner_directory(path):
        directory = target(path)
        directory.mkdir(parents=True, exist_ok=True)
        shutil.chown(directory, user=uid, group=gid)
        directory.chmod(0o700)

    units = Path("/etc/systemd/system")
    target(APP).mkdir(parents=True)
    with tarfile.open(inputs / "ssmp-arm64-runtime-test.tar.gz") as archive:
        extract_files(archive, target(APP))
    splash_settings = inputs / "CaribouArtwork" / "settings"
    if splash_settings.is_dir():
        for name in ("app.py", "startup_splash.py"):
            shutil.copyfile(splash_settings / name, target(APP / "steve5150" / name))
    confirmations = inputs / "SSMPConfirmations"
    if confirmations.is_dir():
        for name in ("static/steve5150.js", "static/steve5150.css", "templates/index.html"):
            shutil.copyfile(confirmations / name, target(APP / "steve5150" / name))
    shutil.copyfile(inputs / "weather.py", target(APP / "steve5150/weather.py"))
    pairing_cli = inputs / "manage.py"
    if not pairing_cli.is_file() or '"touch-pairing"' not in pairing_cli.read_text(encoding="utf-8"):
        raise ValueError("SSMP requires the touchscreen phone-pairing CLI")
    shutil.copyfile(pairing_cli, target(APP / "steve5150/manage.py"))
    scene_path = target(RUNTIME / "scenes.json")
    scene_text = scene_path.read_text(encoding="utf-8")
    overlay = json.loads((inputs / "steve-local-swipe.json").read_text(encoding="utf-8"))[0]["apps"]["steveWeatherOverlay"]
    scenes = json.loads(scene_text)
    def update_overlay(value):
        if isinstance(value, dict):
            if "steveWeatherOverlay" in value:
                value["steveWeatherOverlay"]["sources"]["app.js"] = overlay["sources"]["app.js"]
                return 1
            return sum(update_overlay(item) for item in value.values())
        if isinstance(value, list):
            return sum(update_overlay(item) for item in value)
        return 0
    if not update_overlay(scenes):
        raise ValueError("FrameOS weather overlay is missing")
    scene_path.write_text(json.dumps(scenes) + "\n", encoding="utf-8")
    for file in target(APP).rglob("*"):
        if file.is_symlink():
            raise ValueError("Unexpected link in SSMP runtime bundle")
        shutil.chown(file, user=0, group=0)
        file.chmod(0o755 if file.is_dir() else 0o644)

    avahi_bundle = inputs / "avahi-runtime.tar.gz"
    upload_bundle = inputs / "upload-wifi-runtime.tar.gz"
    tailnet = inputs / "CaribouTailnet"
    tailnet_bundle = tailnet / "tailscale-runtime.tar.gz"
    with tempfile.TemporaryDirectory(dir=target("/var/tmp")) as tmp:
        tmp = Path(tmp)
        with tarfile.open(inputs / "caddy-runtime.tar.gz") as archive:
            extract_files(archive, tmp)
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=tmp, check=True)
        packages = sorted(tmp.glob("*.deb"))
        for bundle in (avahi_bundle, upload_bundle, tailnet_bundle):
            if not bundle.is_file():
                continue
            package_dir = tmp / bundle.name
            package_dir.mkdir()
            with tarfile.open(bundle) as archive:
                extract_files(archive, package_dir)
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=package_dir, check=True)
            packages.extend(sorted(package_dir.glob("*.deb")))
        policy = target("/usr/sbin/policy-rc.d")
        if policy.exists() or policy.is_symlink():
            raise ValueError("A service activation policy already exists")
        put("/usr/sbin/policy-rc.d", "#!/bin/sh\nexit 101\n", 0o755)
        try:
            subprocess.run(["chroot", str(root), "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
                            "/usr/bin/dpkg", "--install",
                            *("/" + str(p.relative_to(root)) for p in packages)], check=True)
        finally:
            policy.unlink()
    disable("caddy.service", "steveos-weather.service")

    for path in (STATE, STATE / "staging", STATE / "backups", WEATHER):
        owner_directory(path)
    target(PHOTOS).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(target(RUNTIME / "assets"), target(PHOTOS))
    for file in [target(PHOTOS), *target(PHOTOS).rglob("*")]:
        shutil.chown(file, user=uid, group=gid)
    target(PHOTOS).chmod(0o700)
    target(RUNTIME / "assets").symlink_to(PHOTOS)
    profile = target(RUNTIME / "frame.json")
    data = json.loads(profile.read_text())
    data["assetsPath"] = str(PHOTOS)
    data.pop("frameAccessKey", None)
    profile.write_text(json.dumps(data) + "\n")

    shutil.copyfile(target("/etc/steveos/display-schedule.json"), target(STATE / "display_schedule.json"))
    schedule = target(STATE / "display_schedule.json")
    shutil.chown(schedule, user=uid, group=gid)
    schedule.chmod(0o600)
    weather_settings = target(WEATHER / "weather_settings.json")
    weather_settings.write_text('{"enabled":true,"clockEnabled":true}\n')
    shutil.chown(weather_settings, user=uid, group=gid)
    weather_settings.chmod(0o600)

    put("/etc/steveos/ssmp.env", "".join(f"{key}={value}\n" for key, value in ENV.items()))
    put("/etc/steveos/ssmp.Caddyfile", CADDY)
    put("/usr/local/bin/steveos-ssmp", """#!/bin/sh
set -eu
set -a
. /etc/steveos/ssmp.env
set +a
export PYTHONPATH=/srv/frameos/steve5150/app:/srv/frameos/steve5150/app/arm64-runtime
exec /usr/bin/python3 -P -B -m steve5150.manage "$@"
""", 0o755)
    worker = (inputs / "refresh-steve-weather.py").read_text()
    worker = worker.replace("BASE=Path('/srv/frameos/state/steve5150/app')",
                            "BASE=Path('/var/lib/steveos-weather')")
    worker = worker.replace("BASE/'steve5150.sqlite3'", "Path('/var/lib/steveos-ssmp/ssmp.sqlite3')")
    put("/usr/local/libexec/steveos-ssmp-weather.py", worker)
    refresh_unit = (target(units / "steveos-weather-refresh.service").read_text()
                    .replace("steveos-weather.service", "steve5150-app.service")
                    .replace("StateDirectory=steveos-weather", "StateDirectory=steveos-weather steveos-ssmp")
                    .replace("/usr/local/libexec/steveos-weather/steveos-weather.py refresh",
                             "/usr/local/libexec/steveos-ssmp-weather.py")
                    .replace("Description=", "ConditionPathExists=/var/lib/steveos/owner-ready\nDescription=", 1))
    put(units / "steveos-weather-refresh.service", refresh_unit)
    if avahi_bundle.is_file():
        put("/etc/systemd/resolved.conf.d/80-steveos-ssmp.conf", "[Resolve]\nMulticastDNS=no\n")
        config = "/etc/avahi/avahi-daemon.conf"
        patch(config, "[server]\n", "[server]\nallow-interfaces=end0,wlan0\n")
        patch(config, "use-ipv6=yes", "use-ipv6=no")
        enable("avahi-daemon.service")
    else:
        put("/etc/systemd/resolved.conf.d/80-steveos-ssmp.conf", MDNS)
        put("/etc/systemd/network/20-wired.network.d/80-steveos-ssmp.conf", WIRED_MDNS)
    if (inputs / "CaribouArtwork").is_dir():
        install_artwork(root, inputs / "CaribouArtwork")
    if (inputs / "tun.ko").is_file():
        install_tun(root, inputs / "tun.ko")
    if tailnet_bundle.is_file():
        import runpy
        runpy.run_path(str(tailnet / "install-tailnet.py"))["install"](root, tailnet)
    put(units / "steve5150-app.service", APP_UNIT)
    backup_script = inputs / "steve-backup.py"
    backup_service = inputs / "steve-backup.service"
    if backup_script.exists() or backup_service.exists():
        put("/usr/local/libexec/steve-backup.py", backup_script.read_text(encoding="utf-8"))
        backup_unit = (backup_service.read_text(encoding="utf-8")
                       .replace("After=local-fs.target steve-backup-helpers.service",
                                "After=local-fs.target steve5150-app.service")
                       .replace("Requires=steve-backup-helpers.service",
                                "ConditionPathExists=/var/lib/steveos/owner-ready")
                       .replace("User=sonic", "User=steve")
                       .replace("Group=sonic", "Group=steve")
                       .replace("steve-backup.py create", "steve-backup.py create --board orange-pi-4-pro")
                       .replace("/srv/frameos/steve5150/backups", f"{STATE}/backups"))
        put(units / "steve-backup.service", backup_unit)
        backup_timer = inputs / "steve-backup.timer"
        if backup_timer.is_file():
            put(units / "steve-backup.timer", backup_timer.read_text(encoding="utf-8"))
            enable("steve-backup.timer")
    caddy = (inputs / "steve5150-caddy.service").read_text().replace("sonic", "caddy")
    caddy = caddy.replace("WorkingDirectory=/srv/frameos/steve5150", "StateDirectory=steveos-caddy\nStateDirectoryMode=0700")
    caddy = caddy.replace("/srv/frameos/state/steve5150/caddy-data", "/var/lib/steveos-caddy")
    caddy = caddy.replace("/srv/frameos/state/steve5150/caddy-config", "/var/lib/steveos-caddy")
    caddy = caddy.replace("/srv/frameos/steve5150/bin/caddy", "/usr/bin/caddy")
    caddy = caddy.replace("/srv/frameos/steve5150/Caddyfile", "/etc/steveos/ssmp.Caddyfile")
    caddy = caddy.replace("Requires=steve5150-app.service", "Requires=steve5150-app.service\nConditionPathExists=/var/lib/steveos/owner-ready")
    caddy = caddy.replace("InaccessiblePaths=/srv/assets /srv/frameos/state/steve5150/app /srv/frameos/state/steve5150/staging", "")
    put(units / "steve5150-caddy.service", caddy)
    put(units / "steveos-ssmp-display.path", WATCH)
    if upload_bundle.is_file():
        upload_dir = Path("/usr/local/libexec/steve-upload-wifi")
        ready = "/var/lib/steveos/owner-ready"
        for name in ("worker.py", "model.py", "probe.py", "manager.py",
                     "session_manager.py", "session_lifecycle.py", "client.py"):
            code = (inputs / "network-upload" / name).read_text(encoding="utf-8")
            if name == "worker.py":
                code = code.replace("/run/steve-provisioned", ready)
            put(upload_dir / name, code)
        for name in ("steve-upload-wifi.service", "steve-upload-wifi.socket"):
            unit = (inputs / "network-upload" / name).read_text(encoding="utf-8")
            unit = unit.replace("/run/steve-provisioned", ready)
            unit = unit.replace("/srv/frameos/state/steve5150/caddy-data", "/var/lib/steveos-caddy")
            if name.endswith(".service"):
                unit = unit.replace("[Service]\n", f"[Service]\nEnvironment=STEVE_UPLOAD_HOSTNAME={HOST}\n")
            put(units / name, unit)
        put(units / "steve-upload-wifi.service.d/40-caribou-capability.conf",
            "[Service]\nAmbientCapabilities=CAP_SETUID\n")
        enable("steve-upload-wifi.socket")
    # Route first boot through the same owner setup gate as FrameOS.
    setup = "/usr/local/libexec/steveos-owner-setup"
    anchor = "start steveos-frameos-smoke.service steveos-menu-power.socket"
    patch(setup, anchor, anchor + " steve5150-caddy.service")
    schedule_unit = units / "steve-display-schedule.service"
    patch(schedule_unit, "--schedule-file /etc/steveos/display-schedule.json",
          f"--schedule-file {STATE}/display_schedule.json --ssmp-control-file {STATE}/display_control.json")
    put("/usr/local/libexec/steve-touch-schedule.py", (inputs / "steve-touch-schedule.py").read_text())
    patch("/usr/local/libexec/steveos-menu-power.py", 'Path("/etc/steveos/display-schedule.json")',
          f'Path("{STATE}/display_schedule.json")')

    broker = (inputs / "steve-system-broker.py").read_text().replace('pwd.getpwnam("sonic")', 'pwd.getpwnam("steve")')
    control = (inputs / "steve-system-control.py").read_text().replace('"frameos.service"', '"steveos-frameos-smoke.service"')
    put("/usr/local/libexec/steve-system-broker.py", broker)
    put("/usr/local/libexec/steve-system-control.py", control)
    helper_hash = hashlib.sha256(control.encode()).hexdigest()
    broker_hash = hashlib.sha256(broker.encode()).hexdigest()
    client_path = APP / "steve5150/system_control.py"
    client = target(client_path).read_text()
    for name, digest in (("HELPER_SHA256", helper_hash), ("BROKER_SHA256", broker_hash)):
        client, count = re.subn(rf'^{name} = "[0-9a-f]{{64}}"$', f'{name} = "{digest}"', client, flags=re.M)
        if count != 1:
            raise ValueError(f"Unexpected SSMP broker pin {name}")
    put(client_path, client)
    put("/etc/steve-system-control.json", json.dumps({
        "version": 3, "transport": "unix-socket",
        "helperSha256": helper_hash, "brokerSha256": broker_hash,
    }) + "\n")

    put(units / "steve-system-control.socket", (inputs / "steve-system-control.socket").read_text().replace("SocketGroup=sonic", "SocketGroup=steve"))
    broker_unit = (inputs / "steve-system-control@.service").read_text().replace(
        "ReadWritePaths=/var/lib/steve-system-control", "StateDirectory=steve-system-control\nStateDirectoryMode=0700")
    put(units / "steve-system-control@.service", broker_unit)
    enable("steve5150-app.service", "steve5150-caddy.service", "steve-system-control.socket",
           "steveos-ssmp-display.path")

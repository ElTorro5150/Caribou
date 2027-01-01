"""Exercise both reset choices on a disposable copy of the built image."""

from contextlib import contextmanager
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile

PROFILE = Path(__file__).resolve().parent
RELEASE = runpy.run_path(str(PROFILE / "release-version.py"))
CURRENT = RELEASE["current"]()
DISPLAY = CURRENT["display"]
REVISION = CURRENT["revision"]
POINTER_VERSIONS = ("Caribou Beta v1.5", "Caribou Beta v1.6", "Caribou Beta v1.7", "Caribou Beta v1.7.1", "Caribou Beta v1.7.2", "Caribou Beta v1.7.3", DISPLAY)
NATIVE_CONTROLS_VERSIONS = ("Caribou Beta v1.3", *POINTER_VERSIONS)
CARIBOU_PANEL_VERSIONS = ("Caribou Beta v1.1", "Caribou Beta v1.2", *NATIVE_CONTROLS_VERSIONS)
STOCK = {"01.png", "02.png"}
FIXTURE_PHOTOS = {"Summer.jpg": b"factory fixture JPG", "trip/café.heic": b"factory fixture HEIC"}
OWNER_FILES = {
    "var/lib/caribou-audio/volume.json",
    "var/lib/caribou-audio/puck-mic-muted",
    "var/lib/private/caribou-cowbell/last",
    "var/lib/caribou-updates/state.json",
    "var/lib/caribou-updates/status.json",
    "var/lib/caribou-matter/serial",
    "var/lib/caribou-matter/extras-serial",
    "var/lib/caribou-matter/louextras/fabrics.fabrics",
    "var/lib/caribou-matter/caribou/fabrics.fabrics",
    "etc/NetworkManager/system-connections/reset-fixture.nmconnection",
    "etc/ssh/ssh_host_ed25519_key",
    "home/admin/.ssh/authorized_keys",
    "home/admin/owner-file.txt",
    "var/lib/steveos/owner-ready",
    "var/lib/steveos-first-run/device.json",
    "var/lib/tailscale/tailscaled.state",
    "var/lib/steveos-ssmp/old-owner-pairing.json",
    "etc/sudoers.d/steve-maintenance-fixture",
}


def command(*args, capture=False):
    return subprocess.run(args, check=True, text=True, capture_output=capture).stdout


@contextmanager
def mount(device, target):
    target.mkdir()
    command("mount", "-t", "ext4", str(device), str(target))
    try:
        yield target
    finally:
        command("umount", str(target))
        target.rmdir()


def photo_hashes(store):
    return {
        file.relative_to(store).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in store.rglob("*") if file.is_file()
    }


def verify_release(root, build_version):
    if build_version != REVISION:
        raise ValueError("Expected the selected Caribou revision")
    RELEASE["check"](root)


def lost_owner_state(root, photo_store, build_version=REVISION):
    verify_release(root, build_version)
    # Inspect the actual image before and after each reset. Temporary fixture
    # directories in verify_owner_restore already start with the correct mode.
    account, = [line.split(":") for line in (root / "etc/passwd").read_text().splitlines()
                if line.startswith("admin:")]
    photos = root / photo_store
    assert photos.resolve(strict=True) == photos.absolute()
    info = photos.lstat()
    assert stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700, photos
    assert (info.st_uid, info.st_gid) == (int(account[2]), int(account[3])), photos
    assert not list((root / "srv/frameos/steve5150/app/arm64-runtime/bin").glob("*.exe"))
    for name in OWNER_FILES:
        assert not (root / name).exists(), name
    owner = next(line.split(":") for line in (root / "etc/shadow").read_text().splitlines()
                 if line.startswith("admin:"))
    assert owner[1].startswith(("!", "*")) and "fixture" not in owner[1]
    assert (root / "var/lib/steveos-first-run/pending").is_file()
    owner_setup = root / "etc/systemd/system/steveos-owner-setup.service"
    assert "ConditionPathExists=!/var/lib/steveos/owner-ready" in owner_setup.read_text()
    launcher = (root / "usr/local/libexec/steveos-owner-setup").read_text()
    assert launcher.index("steveos-owner-touch.py") < launcher.index("passwd admin")
    assert (root / "usr/local/libexec/steveos-owner-touch.py").is_file()
    input_dropin = root / "etc/systemd/system/steveos-frameos-smoke.service.d/45-local-input.conf"
    assert "DeviceAllow=char-input r" in input_dropin.read_text().splitlines()
    socket_dropin = root / "etc/systemd/system/steveos-menu-power.socket.d/45-setup-input.conf"
    assert "TriggerLimitBurst=720" in socket_dropin.read_text().splitlines()
    assert ". /usr/share/caribou-terminal/init.bash" in (root / "home/admin/.bashrc").read_text()
    for name in ("init.bash", "highlight.py", "blesh/ble.sh"):
        assert (root / "usr/share/caribou-terminal" / name).is_file(), name
    version = (root / "etc/steveos/build-version").read_text().strip()
    if version == DISPLAY:
        command("python3", "-I", "-B", str(PROFILE / "verify-admin-decoder.py"),
                str(root), str(PROFILE / "heif/heif-components.json"))
        command("python3", "-I", "-B", str(PROFILE / "updates/stage.py"), "verify", str(root.resolve()))
        command("python3", "-I", "-B", str(PROFILE / "cowbell/stage.py"), "verify", str(root.resolve()))
        command("python3", "-I", "-B", str(PROFILE / "stage-k10.py"), "verify", str(root.resolve()))
        command("python3", "-I", "-B", str(PROFILE / "mimo/stage.py"), "verify", str(root.resolve()))
        assert command("systemctl", f"--root={root}", "is-enabled",
                       "caribou-puck.service", capture=True).strip() == "enabled"
        for script in ("os-fixes/stage.py", "python-fixes/install.py", "go-fixes/stage.py", "renderer-fixes/stage.py"):
            command("python3", "-I", "-B", str(PROFILE / script), "verify", str(root.resolve()))
        command("python3", "-I", "-B", str(PROFILE / "stage-firefox.py"), "verify", str(root.resolve()))
        print("RESET_FIREFOX_PORTAL=PASS", flush=True)
        print("RESET_SECURITY_UPGRADES=PASS", flush=True)
        assert b"settings-open-updates" in (root / "usr/local/libexec/steveos-menu-power.py").read_bytes()
        prompt = "Create a password for the administrator account."
        assert prompt in launcher
        assert prompt in (root / "usr/local/libexec/steveos-owner-touch.py").read_text()
        units = root / "etc/systemd/system"
        runtime = root / "opt/caribou-matter/current"
        assert (runtime / "node").is_file() and (runtime / "service.js").is_file()
        assert b"louextras" in (runtime / "service.js").read_bytes()
        for name in ("actions.js", "service.js"):
            installed = (runtime / name).read_bytes()
            assert b"deviceNames" in installed and installed == (PROFILE / "matter" / name).read_bytes(), name
        for name in ("steveos-first-run.py", "steveos-menu-power.py"):
            assert b"settings-matter-key" in (root / "usr/local/libexec" / name).read_bytes(), name
        assert b"voice-calendar-ready" in (runtime / "actions.js").read_bytes()
        assert b"voice-calendar-ready" in (root / "usr/local/libexec/steveos-menu-power.py").read_bytes()
        assert (units / "multi-user.target.wants/caribou-matter.service").resolve(strict=True) == units / "caribou-matter.service"
        assert not (root / "home/admin/caribou-matter-lab").exists()
        assert not (root / "var/lib/caribou-matter").exists()
        assert b"Smart Home" in (root / "usr/local/libexec/steveos-first-run.py").read_bytes()
    env = (root / "etc/steveos/ssmp.env").read_text().splitlines()
    native_flags = [line for line in env if line.startswith("CARIBOU_NATIVE_CONTROLS=")]
    assert native_flags == (["CARIBOU_NATIVE_CONTROLS=1"] if version in NATIVE_CONTROLS_VERSIONS else [])
    if version.startswith("Caribou "):
        art = root / "usr/share/caribou"
        catalog = json.loads((art / "catalog.json").read_bytes())
        assert catalog["default"] == "Paper-cut Caribou Across the Midnight Fjord.png"
        assert catalog["default"] not in catalog["general"]
        assert len(catalog["holidayPools"]["christmas_day"]) == 4
        assert all((art / filename).is_file() for filename in catalog["art"])
        web = root / "srv/frameos/steve5150/app/steve5150"
        assert b"Caribou Settings Management Panel" in (web / "templates/index.html").read_bytes()
        assert (web / "static/caribou-icon.png").read_bytes() == (
            PROFILE / "caribou/caribou-icon.png").read_bytes()
    if version in CARIBOU_PANEL_VERSIONS:
        assert (root / "etc/hostname").read_text().strip() == "caribou"
        assert "127.0.1.1 caribou" in (root / "etc/hosts").read_text().splitlines()
        avahi = (root / "etc/avahi/avahi-daemon.conf").read_text()
        assert not any(line.strip().startswith("host-name=") for line in avahi.splitlines())
        assert "STEVE5150_RP_ID=caribou.local" in env
        assert "STEVE5150_ORIGIN=https://caribou.local:5150" in env
        assert "STEVE5150_RP_NAME=Caribou" in env
        assert 'STEVE5150_OWNER_NAME="Caribou Owner"' in env
        caddy = (root / "etc/steveos/ssmp.Caddyfile").read_text()
        assert "\ncaribou.local:5150 {\n" in caddy and "steveos.local" not in caddy
        assert "tls internal" in caddy
        assert b"Open remote CSMP" in (web / "templates/index.html").read_bytes()
        assert b"steveos.local" not in (root / "opt/steveos/frameos-smoke/scenes.json").read_bytes()
        profile = runpy.run_path(str(PROFILE / "caribou-beta.py"))
        for relative, name, start, end in profile["CHOOSER_FRAGMENTS"]:
            deployed = (web / relative).read_bytes()
            left, right = profile["chooser_bounds"](deployed, start, end)
            assert deployed[left:right] == profile["brand_text"]((PROFILE / "caribou" / name).read_bytes(), version), name
        assert (root / "usr/share/caribou-terminal/highlight.py").read_bytes() == (
            PROFILE / "terminal/highlight.py").read_bytes()
    if version in CARIBOU_PANEL_VERSIONS[1:]:
        libexec = root / "usr/local/libexec"
        modules = ("touch-splash", "display-menu", "weather-menu")
        if version in NATIVE_CONTROLS_VERSIONS:
            modules += profile["NATIVE_CONTROL_MODULES"]
            for name in ("app.py", "support.py"):
                assert (web / name).read_bytes() == (PROFILE / f"ssmp-{name}").read_bytes(), name
            assert "STEVE5150_FRAMEOS_UNIT=steveos-frameos-smoke.service" in env
            assert "STEVE5150_FRAMEOS_FRAME_JSON=/opt/steveos/frameos-smoke/frame.json" in env
            runtime_dir = root / "opt/steveos/frameos-smoke"
            runtime = json.loads((runtime_dir / "BUILD.json").read_bytes())
            with (runtime_dir / "frameos").open("rb") as executable:
                assert hashlib.file_digest(executable, "sha256").hexdigest() == runtime["binarySha256"]
            assert runtime["touchLatencyPatchSha256"] == (PROFILE / "touch-latency.sha256").read_text().strip()
            assert runtime["verifiedAarch64Cli"] is True
            if version in POINTER_VERSIONS:
                assert runtime["verifiedAarch64Evdev"] is True
                assert runtime["evdevHotplugPatchSha256"] == (PROFILE / "evdev-hotplug.sha256").read_text().strip()
                with (runtime_dir / "drivers/evdev.so").open("rb") as driver:
                    assert hashlib.file_digest(driver, "sha256").hexdigest() == runtime["files"]["evdev.so"]
                speed_dir = root / "var/lib/steveos-pointer"
                assert speed_dir.is_dir() and not list(speed_dir.iterdir())
                assert (libexec / "caribou-calendar.py").read_bytes() == (PROFILE / "caribou-calendar.py").read_bytes()
            assert runtime["buildProfile"] == "Orange Pi 4 Pro framebuffer runtime with setup HID cursor"
            assert "Save daily wake and sleep times in the frame’s time zone." in (
                web / "templates/index.html").read_text(encoding="utf-8")
        else:
            for name in profile["NATIVE_CONTROL_MODULES"]:
                assert not (libexec / ("caribou-" + name + ".py")).exists(), name
        for name in modules:
            assert (libexec / ("caribou-" + name + ".py")).read_bytes() == (PROFILE / "caribou" / (name + ".py")).read_bytes()
        assert (libexec / "caribou-startup-settings.py").read_bytes() == (web / "startup_splash.py").read_bytes()
        assert (web / "frameos_control.py").read_bytes() == (PROFILE / "caribou/frameos_control.py").read_bytes()
        assert "STEVE5150_NATIVE_SETTINGS=1" in env
        for relative, name, start, end in profile["WEATHER_FRAGMENTS"]:
            deployed = (web / relative).read_bytes()
            left, right = profile["chooser_bounds"](deployed, start, end)
            assert deployed[left:right] == profile["brand_text"]((PROFILE / "caribou" / name).read_bytes(), version), name
        scenes = json.loads((root / "opt/steveos/frameos-smoke/scenes.json").read_bytes())
        overlay = next(scene["apps"]["steveWeatherOverlay"]["sources"]["app.js"] for scene in scenes
                       if "steveWeatherOverlay" in scene.get("apps", {}))
        assert overlay.encode() == profile["brand_text"]((PROFILE / "caribou/widget-overlay.js").read_bytes(), version)
        if version in {"Caribou Beta v1.7.3", DISPLAY}:
            assert (web / "storage_status.py").read_bytes() == (PROFILE / "caribou/storage_status.py").read_bytes()
            index = (web / "templates/index.html").read_bytes()
            integrations = (web / "templates/integrations.html").read_bytes()
            assert b'<img class="mark"' in index and b'>5150<' not in index
            assert b'caribou-icon.png' in index and b'caribou-icon.png' in integrations
            for asset in ("steve5150.js", "steve5150.css"):
                ref = f"filename='{asset}', v='{CURRENT['cache_key']}')".encode("ascii")
                assert index.count(ref) == 1, "Stale CSMP asset " + asset
            assert b'hourlyForecastEnabled' in index
            assert index.count(b'{% include "access_mode.html" %}') == 1
            assert b'hourlyForecastEnabled' in (web / "static/steve5150.js").read_bytes()
            for helper in ("caribou-terminal.py", "caribou-cowbell.py", "steve-backup.py"):
                assert (libexec / helper).read_bytes() == (PROFILE / "helpers" / helper).read_bytes()
            print("FACTORY_CARIBOU_ICON=PASS")
            menu = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
            status = next(scene for scene in scenes if scene["id"] == menu["STATUS"])
            renderer = status["apps"]["steveLocalView"]["sources"]["app.js"]
            expected = menu["SETTINGS_VIEW"].split("  const drive=s.driveSummary;", 1)[1].split(
                '  if(s.step==="timezone")', 1)[0]
            assert expected in renderer, "Missing per-drive usage chart from the installed Status scene"
            assert "wifiPanel(s.wifiStrength)" in renderer and "/internal/wifi-strength" in renderer
            assert "wifiBadge(payload?.wifiStrength" in overlay
            assert b'"/internal/touch/wifi-strength"' in (web / "app.py").read_bytes()
            assert b"wifi_strength = WifiStrength()" in (web / "support.py").read_bytes()
            assert not (root / "var/lib/steveos-ssmp/wifi_strength.json").exists()
            print("FACTORY_CARIBOU_WIFI_STRENGTH=PASS")
        previews = art / "touch-previews"
        for path in (PROFILE / "caribou/touch-previews").iterdir():
            assert (previews / path.name).read_bytes() == path.read_bytes(), path.name
    if version in {"Caribou Beta v1.6", "Caribou Beta v1.7", "Caribou Beta v1.7.1", "Caribou Beta v1.7.2", "Caribou Beta v1.7.3", DISPLAY}:
        assert "CARIBOU_INTEGRATIONS=1" in env
        assert (web / "calendar_connections.py").is_file()
        assert (web / "voice_switch.py").is_file()
        assert (root / "etc/systemd/system/timers.target.wants/caribou-calendar-sync.timer").is_symlink()
        assert not (root / "var/lib/steveos-ssmp/calendar.json").exists()
        assert not (root / "var/lib/steveos-ssmp/voice-key.json").exists()
    assert not (root / "var/lib/steveos/ssh-identity-restore/identity.tar").exists()
    assert not (root / "etc/machine-id").stat().st_size
    return photo_hashes(root / photo_store)


def verify_wizard_render_sources(root):
    menu = runpy.run_path(str(PROFILE / "build-touch-menu.py"))
    expected = []
    menu["add_wizard"](expected)
    scenes_path = root / "opt/steveos/frameos-smoke/scenes.json"
    installed = json.loads(scenes_path.read_text(encoding="utf-8"))
    by_id = {scene["id"]: scene for scene in installed}
    version = (root / "etc/steveos/build-version").read_text().strip()
    home = by_id[menu["MENU"]]
    home_nodes = {node["id"]: node for node in home["nodes"]}
    assert not any(identifier.startswith("menu-wifi-") for identifier in home_nodes)
    native_controls = version in NATIVE_CONTROLS_VERSIONS
    csmp_tile = version in POINTER_VERSIONS
    assert home_nodes["menu-grid"]["data"]["config"]["columns"] == ("4" if csmp_tile else "3")
    assert (menu["CSMP_SCENE"] in by_id) == csmp_tile
    if csmp_tile:
        assert home_nodes["menu-csmp-go"]["data"]["config"]["sceneId"] == menu["CSMP_SCENE"]
        csmp = by_id[menu["CSMP_SCENE"]]
        open_source = csmp["apps"]["steveLocalOpen"]["sources"]["app.js"]
        assert 'request("settings-open-csmp")' in open_source
        for scene_id in (menu["WEATHER_DETAIL"], menu["CALENDAR_SCENE"]):
            detail = by_id[scene_id]
            view = detail["apps"]["steveLocalView"]["sources"]["app.js"]
            assert '"Close"' in view
            close = next(node for node in detail["nodes"] if node["id"] == "back")
            assert close["data"]["config"]["sceneId"] == menu["SLIDESHOW"]
            assert [edge["source"] for edge in detail["edges"] if edge["target"] == "back"] == ["back-if"]
        slideshow = by_id[menu["SLIDESHOW"]]
        assert any(node["type"] == "event" and node["data"]["keyword"] == "doubleTap"
                   for node in slideshow["nodes"])
        assert any(node["id"] == "weather-detail-go" and node["data"]["config"]["sceneId"] == menu["WEATHER_DETAIL"]
                   for node in slideshow["nodes"])
        assert {"photo-panel-preview-image", "remote-panel-preview-image"} <= {
            node["id"] for node in csmp["nodes"]}
    assert home_nodes["menu-settings-go"]["data"]["config"]["sceneId"] == menu["SETTINGS_SCENE"]
    assert all(edge["source"] in home_nodes and edge["target"] in home_nodes for edge in home["edges"])
    settings = by_id[menu["SETTINGS_SCENE"]]
    if version == DISPLAY:
        assert "settings-matter-key" in settings["apps"]["steveLocalKey"]["sources"]["app.js"]
        assert any(node["id"] == "accept-key" and "matter-edit" in node["data"]["codeJS"]
                   for node in settings["nodes"]), "Missing device name keyboard handler"
    assert ("steveStartupPreview" in settings["apps"]) == (version in CARIBOU_PANEL_VERSIONS[1:])
    settings_nodes = {node["id"] for node in settings["nodes"]}
    for identifier in ("photo-panel-preview-image", "remote-panel-preview-image"):
        assert (identifier in settings_nodes) == native_controls, identifier
    status = by_id[menu["STATUS"]]
    status_open = status.get("apps", {}).get("steveLocalOpen", {}).get("sources", {}).get("app.js", "")
    assert ('request("settings-open-status")' in status_open) == native_controls
    touch_views = (menu["MENU"], menu["STATUS"], menu["SHUTDOWN"], menu["PAIRING"],
                   menu["SETUP"], menu["SETTINGS_SCENE"],
                   *(value[0] for value in menu["POWER_CONFIRM"].values()))
    if csmp_tile:
        touch_views += (menu["CSMP_SCENE"],)
    for scene_id in touch_views:
        events = {node["data"]["keyword"] for node in by_id[scene_id]["nodes"] if node["type"] == "event"}
        assert {"pointerDown", "pointerCancel"} <= events, by_id[scene_id]["name"]
    for scene_id in (menu["WIFI"], menu["SETUP_WIFI"], menu["SETTINGS_WIFI"]):
        scene = by_id[scene_id]
        events = {node["data"]["keyword"] for node in scene["nodes"] if node["type"] == "event"}
        assert {"tap", "pointerDown", "pointerCancel"} <= events, scene["name"]
        assert all(any(edge["source"] == event + "-action" and edge["target"] == "press-while-editing"
                       for edge in scene["edges"]) for event in ("pointerDown", "pointerCancel")), scene["name"]
    brand_text = (runpy.run_path(str(PROFILE / "caribou-beta.py"))["brand_text"]
                  if version.startswith("Caribou ") else None)
    for scene in expected:
        matching = [candidate for candidate in installed if candidate["id"] == scene["id"]]
        assert len(matching) == 1, f"Expected one installed {scene['name']} scene"
        actual = matching[0]
        events = {node["data"]["keyword"] for node in actual["nodes"] if node["type"] == "event"}
        assert {"keyDown", "textInput"} <= events, scene["name"]
        for app in ("steveLocalView", "steveLocalKey"):
            actual_source = actual["apps"][app]["sources"]["app.js"]
            expected_source = scene["apps"][app]["sources"]["app.js"]
            if brand_text is not None:
                expected_source = brand_text(expected_source.encode(), version).decode()
            assert actual_source == expected_source, f"Stale {app} code in {scene['name']}"


def replace_password(shadow):
    lines = shadow.read_text().splitlines()
    match = [line for line in lines if line.startswith("admin:")]
    assert len(match) == 1
    fields = match[0].split(":")
    fields[1] = "$6$fixture$dummy-old-admin-password"
    shadow.write_text("\n".join(":".join(fields) if line == match[0] else line for line in lines) + "\n")


def loop_partitions(loop, partition_class):
    parts = []
    for index in range(1, 4):
        node = Path(f"{loop}p{index}")
        info = dict(line.split("=", 1) for line in command(
            "blkid", "-p", "-o", "export", str(node), capture=True).splitlines())
        assert info["PART_ENTRY_SCHEME"] == "dos"
        device = node.stat().st_rdev
        system_path = Path("/sys/dev/block") / f"{os.major(device)}:{os.minor(device)}"
        parts.append(partition_class(node, system_path.resolve(strict=True), device, info["PART_ENTRY_UUID"]))
    return parts


def test_choice(image, parent, choice, card_bytes=None, build_version=REVISION):
    if build_version != REVISION:
        raise ValueError("Cannot run a different revision with this reset profile")
    recovery = runpy.run_path(str(PROFILE / "factory-reset-recovery.py"))
    photo_store = recovery["PHOTO_STORE"]
    with tempfile.TemporaryDirectory(prefix=f"factory-{choice}-", dir=parent) as name:
        directory = Path(name)
        disposable = directory / "disposable.img"
        command("cp", "--sparse=always", str(image), str(disposable))
        # Verify the same image on an exact fit and a larger sparse "card".
        minimum = image.stat().st_size
        if card_bytes is not None and (card_bytes < minimum or card_bytes % 512):
            raise ValueError("Invalid target SD size for this image")
        if choice == "delete":
            os.truncate(disposable, max(card_bytes or 0, minimum + 512))
        loop = command("losetup", "--show", "--find", "--partscan", str(disposable), capture=True).strip()
        try:
            command("udevadm", "settle", "--timeout=10")
            boot, main, recover = loop_partitions(loop, recovery["Partition"])
            with mount(main.path, directory / "normal") as root:
                main_profile = root / "usr/lib/steve-factory"
                normal = runpy.run_path(str(main_profile / "factory-reset-request.py"))

                def verify_media(folder):
                    script = folder / "factory-reset-media.py"
                    assert script.read_bytes() == (PROFILE / script.name).read_bytes()
                    media = runpy.run_path(str(script))
                    assert media["verify_device"](Path(loop), boot.sysfs.parent,
                                                  signature=boot.partuuid[:-3]) == minimum
                    return media["read_profile"]()

                main_layout = verify_media(main_profile)
                print(f"FACTORY_SD_{choice.upper()}_BYTES={disposable.stat().st_size}", flush=True)
                baseline = lost_owner_state(root, photo_store, build_version)
                verify_wizard_render_sources(root)
                assert set(baseline) == STOCK, baseline.keys()
                assert not (root / "boot/boot.scr").exists()
                if choice == "keep":
                    assert command("systemctl", f"--root={root}", "is-enabled",
                                   "steveos-owner-setup.service", capture=True).strip() == "enabled"
                    command("systemd-analyze", f"--root={root}", "--man=no", "verify",
                            "factory-reset-request@keep.service", "factory-reset-request@delete.service",
                            "steveos-owner-setup.service", "steveos-menu-power.socket", "caribou-puck.service")
                    verify_owner_restore(root, directory, data_only=True)
                    verify_home_access(root)
                    verify_enrollment_restore(root, directory)
                for name in sorted(OWNER_FILES):
                    file = root / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text("previous-owner factory fixture\n")
                speed_dir = root / "var/lib/steveos-pointer"
                if speed_dir.is_dir():
                    (speed_dir / "speed").write_text("4")
                for secret in ("calendar.json", "voice-key.json"):
                    (root / "var/lib/steveos-ssmp" / secret).write_text("owner-private fixture\n")
                # A reset must restore the full collection from its pristine seed.
                quotes = root / "usr/local/share/caribou/cowbell"
                (quotes / "quote-01.wav").unlink()
                (quotes / "private.wav").write_bytes(b"previous-owner audio fixture")
                replace_password(root / "etc/shadow")
                (root / "var/lib/steveos-first-run/pending").unlink()
                store = root / photo_store
                (store / "02.png").unlink()
                for name, data in FIXTURE_PHOTOS.items():
                    photo = store / name
                    photo.parent.mkdir(parents=True, exist_ok=True)
                    photo.write_bytes(data)
                before = photo_hashes(store)
            with mount(boot.path, directory / "selector") as root:
                caribou_boot = PROFILE / "caribou/boot.bmp"
                if caribou_boot.is_file():
                    assert (root / "boot/boot.bmp").read_bytes() == caribou_boot.read_bytes()
                normal["commit"](root / "boot", choice)
                assert (root / "boot/factory-reset.pending").read_bytes() == normal["RECOVERY"]
            runtime = directory / "runtime"
            runtime.mkdir(mode=0o700)
            with mount(recover.path, directory / "recovery") as root:
                verify_release(root, build_version)
                state = root / "var/lib/steve-factory"
                packaged = root / "usr/lib/steve-factory"
                if choice == "keep":
                    command("systemd-analyze", f"--root={root}", "--man=no", "verify",
                            "steve-factory-recovery.target", "factory-reset-recovery.service")
                packaged_recovery = runpy.run_path(str(packaged / "factory-reset-recovery.py"))
                assert verify_media(packaged) == main_layout, (
                    "Main and recovery card profiles disagree")
                packaged_recovery["run_recovery"](boot, main, recover, state=state, runtime=runtime,
                                                  service_root=packaged)
                assert not list(state.iterdir()), "Recovery retained temporary owner material"
            with mount(boot.path, directory / "selector") as root:
                assert (root / "boot/factory-reset.pending").read_bytes() == normal["NORMAL"]
                assert not (root / "boot/factory-reset-request.json").exists()
            with mount(main.path, directory / "normal") as root:
                after = lost_owner_state(root, photo_store, build_version)
                assert verify_media(root / "usr/lib/steve-factory") == main_layout
                verify_wizard_render_sources(root)
                assert after == (before if choice == "keep" else baseline), after
        finally:
            command("losetup", "--detach", loop)
        print(f"FACTORY_RESET_{choice.upper()}=PASS", flush=True)


def verify_enrollment_restore(root, directory):
    from contextlib import closing
    import sqlite3

    assert not (root / "var/lib/steveos-ssmp/ssmp.sqlite3").exists()
    dropin = root / "etc/systemd/system/steve5150-app.service.d/52-caribou-owner-identity.conf"
    assert "Requires=steveos-restore-identity.service" in dropin.read_text()
    fixture = directory / "enrollment-fixture"
    (fixture / "etc").mkdir(parents=True)
    (fixture / "etc/hostname").write_text("caribou\n")
    state = fixture / "var/lib/steveos-ssmp"
    state.mkdir(parents=True, mode=0o700)
    app = fixture / "srv/frameos/steve5150/app/steve5150"
    app.mkdir(parents=True)
    (app / "db.py").write_bytes((root / app.relative_to(fixture) / "db.py").read_bytes())

    restore = runpy.run_path(str(root / "usr/local/libexec/steveos-restore-ssh-identity.py"))
    record = dict(credential_id="test-phone", public_key="Zml4dHVyZS1rZXk=", sign_count=17,
                  transports_json='["internal"]', device_name="Fixture", aaguid=None,
                  backed_up=1, created_at=1, last_used_at=2, revoked_at=None)
    payload = {"schema": 1, "origin": "https://caribou.local:5150", "credentials": [record]}
    raw = json.dumps(payload).encode()
    target, data = restore["enrollment_target"](raw, fixture, os.geteuid())
    restore["atomic_write"](target, data, 0o600, os.geteuid(), os.getegid())
    assert restore["enrollment_target"](raw, fixture, os.geteuid()) == (target, data)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT credential_id, sign_count FROM credentials").fetchall() == [("test-phone", 17)]
        for table in ("sessions", "auth_flows", "pairing", "csmp_access"):
            assert not db.execute("SELECT * FROM " + table).fetchall()
    payload["origin"] = "https://wrong.local:5150"
    try:
        restore["enrollment_target"](json.dumps(payload).encode(), fixture, os.geteuid())
    except ValueError:
        pass
    else:
        raise AssertionError("Accepted enrollment from a different origin")
    print("FACTORY_OWNER_ENROLLMENT=PASS", flush=True)


def verify_home_access(root):
    app = root / "srv/frameos/steve5150/app/steve5150"
    assert (root / "etc/caribou/home-access-mode").is_file()
    assert "CARIBOU_HOME_ACCESS_MODE=1" in (root / "etc/steveos/ssmp.env").read_text()
    assert "CREATE TABLE IF NOT EXISTS csmp_access" in (app / "db.py").read_text()
    assert '"REMOTE_PANEL"' in (app / "app.py").read_text()
    assert "'REMOTE_PANEL': True" in (app / "tailnet_wsgi.py").read_text()
    assert 'include "access_mode.html"' in (app / "templates/index.html").read_text()
    assert "Open on Home Network" in (app / "templates/access_mode.html").read_text()
    assert '"/api/access-mode"' in (app / "static/caribou-access-mode.js").read_text()
    scenes = json.loads((root / "opt/steveos/frameos-smoke/scenes.json").read_text())
    assert any(scene["name"] == "Access Mode" for scene in scenes)
    print("FACTORY_HOME_ACCESS_STAGED=PASS", flush=True)


def verify_owner_restore(root, directory, *, data_only=False):
    import sqlite3
    import tarfile
    from unittest.mock import patch
    from types import SimpleNamespace

    command("systemd-analyze", f"--root={root}", "--man=no", "verify", "caribou-restore-backup.service",
            "steve5150-app.service", "steveos-frameos-smoke.service", "steve-display-schedule.service")
    app = root / "usr/local/libexec"
    restore = runpy.run_path(str(app / "caribou-restore/caribou-restore-backup.py"))
    state, photos, private, weather = [directory / ("restore-test-" + key) for key in ("state", "photos", "private", "weather")]
    restore["run"].__globals__.update(STATE=state, PHOTOS=photos, WEATHER=weather, PRIVATE=private,
        pwd=SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=0, pw_gid=0)))
    for folder in (state, photos, private, weather, state / "backups"):
        folder.mkdir(mode=0o700)
    db = state / "ssmp.sqlite3"
    with sqlite3.connect(db) as conn:
        for table in ("sessions", "auth_flows", "pairing"):
            conn.execute(f"CREATE TABLE {table}(id TEXT)")
    photo = photos / "test.png"
    photo.write_bytes(b"saved photo")
    schedule = state / "display_schedule.json"
    schedule.write_text('{"timezone":"America/Chicago","enabled":true}')
    make = runpy.run_path(str(app / "steve-backup.py"))["create"]
    archive = make(destination=state / "backups", database=db,
                   source_files=lambda: {"photos/test.png": photo, "settings/display_schedule.json": schedule})
    photo.write_bytes(b"current photo")
    schedule.write_text('{"timezone":"America/Denver","enabled":false}')
    (photos / "new.png").write_bytes(b"new photo")
    (private / "request").write_text(json.dumps(archive.name))
    if data_only:
        # This sign-in happened after the snapshot. The restore must leave it intact.
        with sqlite3.connect(db) as current:
            current.execute("INSERT INTO sessions VALUES ('target session')")
        current.close()
        state_before = db.read_bytes()
        with patch.object(sqlite3, "connect", side_effect=AssertionError("SQLite opened by frame restore")):
            restore["run"]()
        assert db.read_bytes() == state_before
    else:
        restore["run"]()
    assert photo.read_bytes() == b"saved photo", (private / "result").read_text()
    assert (photos / "new.png").read_bytes() == b"new photo"
    assert json.loads(schedule.read_text()) == {"timezone": "America/Denver", "enabled": True}
    checkpoint = private / "checkpoint"
    checkpoint.mkdir(mode=0o700)
    txn = restore["Transaction"]({"photos": photos, "settings": state}, checkpoint,
                                 owner_uid=0, owner_gid=0, weather_root=weather)
    try:
        txn.prepare({"photos/test.png": b"interrupted"})
        def stop(_):
            raise InterruptedError()
        try:
            txn.apply(stop)
        except InterruptedError:
            pass
        assert photo.read_bytes() == b"interrupted"
    finally:
        txn.close()
    restore["run"]()
    assert photo.read_bytes() == b"saved photo"
    assert (private / "result").read_text() == "Interrupted restore rolled back."
    if data_only:
        assert db.read_bytes() == state_before
        # The discarded database is still covered by the archive checksums.
        with tarfile.open(archive, "r:") as bundle:
            offset = bundle.getmember("database/steve5150.sqlite3").offset_data
        with archive.open("r+b") as stream:
            stream.seek(offset)
            stream.write(b"!")
        photo.write_bytes(b"leave unchanged")
        (private / "request").write_text(json.dumps(archive.name))
        with patch.object(sqlite3, "connect", side_effect=AssertionError("SQLite opened by frame restore")):
            restore["run"]()
        assert (private / "result").read_text().startswith("Restore failed.")
        assert photo.read_bytes() == b"leave unchanged" and db.read_bytes() == state_before
        assert not checkpoint.exists() and not (private / "request").exists()
        print("FACTORY_OWNER_RESTORE_DATA_ONLY=PASS", flush=True)
    print("FACTORY_OWNER_RESTORE=PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("--card-bytes", type=int)
    parser.add_argument("--build-version", choices=(REVISION,), default=REVISION)
    args = parser.parse_args()
    for preference in ("keep", "delete"):
        test_choice(args.image.resolve(strict=True), args.scratch, preference, args.card_bytes, args.build_version)

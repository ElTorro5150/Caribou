"""Verify the Caribou artwork bundle and stage Beta branding before recovery is captured."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import runpy
from zipfile import ZipFile


RELEASE = runpy.run_path(str(Path(__file__).resolve().with_name("release-version.py")))
CURRENT = RELEASE["current"]()
DISPLAY = CURRENT["display"]

NEXT_VERSION = "Caribou Beta v1.1"
TOUCH_VERSION = "Caribou Beta v1.2"
NATIVE_CONTROLS_VERSIONS = ("Caribou Beta v1.3", "Caribou Beta v1.5", "Caribou Beta v1.6", "Caribou Beta v1.7", "Caribou Beta v1.7.1", "Caribou Beta v1.7.2", "Caribou Beta v1.7.3", DISPLAY)
TOUCH_VERSIONS = (TOUCH_VERSION, *NATIVE_CONTROLS_VERSIONS)
CURRENT_PANEL_VERSIONS = (NEXT_VERSION, *TOUCH_VERSIONS)
NATIVE_CONTROL_LEAVES = ("photos-menu", "support-menu", "remote-menu")
NATIVE_CONTROL_MODULES = (*NATIVE_CONTROL_LEAVES, "remote-job")
HOSTNAME = b"caribou"
PANEL_HOST = HOSTNAME + b".local"
LEGACY_PANEL_HOST = b"steveos.local"
CHOOSER_FRAGMENTS = (
    ("templates/index.html", "chooser.html",
     b'    <section id="startupCard" class="card hidden">', b'    <section id="supportCard" class="card hidden">'),
    ("static/steve5150.js", "chooser.js", b"  let startupCatalog = null;", b"  async function loadSupport() {"),
)
PAIRING_FRAGMENTS = (
    ("templates/index.html", "pairing.html",
     b'    <section id="pairCard" class="card hidden">', b'    <section id="uploadCard" class="card hidden">'),
    ("static/steve5150.js", "pairing.js", b"  async function unlock() {", b"  function updateSelection(files) {"),
)
WEATHER_FRAGMENTS = (
    ("templates/index.html", "weather.html",
     b'    <section id="weatherCard" class="card hidden">', b'    <section id="statusCard" class="card hidden">'),
    ("static/steve5150.js", "weather-controls.js",
     b'  const weatherEnabled = $("weatherEnabled");', b'  const saveWeatherButton = $("saveWeatherButton");'),
    ("static/steve5150.js", "weather-settings.js",
     b"  function renderWeather(payload) {", b"  async function refreshWeather() {"),
)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def prepare(archive, manifest, *, preview_fit=None):
    from PIL import Image, ImageOps

    manifest_bytes = manifest.read_bytes()
    spec = json.loads(manifest_bytes)
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != spec["archive"]["sha256"]:
            raise ValueError("Caribou artwork archive checksum mismatch")
    defaults = spec["defaults"]
    fallback = PurePosixPath(defaults["first_boot_and_fallback_splash"]).name
    required = [*defaults.values(), *spec["reference_only"],
                *(path for holiday in spec["holidays"] for path in holiday["files"])]
    with ZipFile(archive) as bundle:
        names = [entry.filename for entry in bundle.infolist() if not entry.is_dir()]
        if len(names) != len(set(names)) or not set(required) <= set(names):
            raise ValueError("Missing or ambiguous exact Caribou artwork path")
        if any(len(PurePosixPath(name).parts) != 2 or "\\" in name or ".." in PurePosixPath(name).parts
               or not name.endswith(".png") for name in names):
            raise ValueError("Unexpected artwork archive member")
        exclusions = set(spec["random_pool"]["exclude"])
        if not exclusions <= set(names):
            raise ValueError("Unknown general pool exclusion")
        general = [name for name in names
                   if PurePosixPath(name).parent.name == spec["random_pool"]["directory"] and name not in exclusions]
        pools = {holiday["id"]: [PurePosixPath(name).name for name in holiday["files"]]
                 for holiday in spec["holidays"]}
        selected = list(dict.fromkeys([*defaults.values(), *general,
                                       *(path for holiday in spec["holidays"] for path in holiday["files"])]))
        basenames = [PurePosixPath(name).name for name in selected]
        if len({name.casefold() for name in basenames}) != len(basenames) or not general:
            raise ValueError("Ambiguous artwork names or empty general pool")
        assets = {f"art/{basename}": bundle.read(name) for name, basename in zip(selected, basenames)}
    windows = {holiday["id"]: {"label": holiday["id"].replace("_", " ").title(), "calendar": holiday["date"]}
               for holiday in spec["holidays"]}
    names = [fallback, *(PurePosixPath(name).name for name in general),
             *(name for pool in pools.values() for name in pool)]
    assets["catalog.json"] = json_bytes({
        "default": fallback, "defaultMode": "shuffle", "backupFallback": "paper-fjord.png",
        "art": [*names, "paper-fjord.png"], "general": [PurePosixPath(name).name for name in general],
        "titles": {name: Path(name).stem for name in names},
        "holidays": {key: pool[0] for key, pool in pools.items()}, "holidayPools": pools,
        "holidayWindows": windows,
    })
    assets["caribou-artwork.json"] = manifest_bytes
    for name in basenames:
        with Image.open(io.BytesIO(assets[f"art/{name}"])) as image:
            if image.format != "PNG":
                raise ValueError(f"Expected PNG artwork for {name}")
            image.verify()
    if preview_fit is not None:
        for name in names:
            with Image.open(io.BytesIO(assets[f"art/{name}"])) as image:
                thumbnail = preview_fit(image, (700, 394))
            for quality in (77, 66, 55):
                preview = io.BytesIO()
                thumbnail.save(preview, format="JPEG", quality=quality, optimize=True)
                if preview.tell() <= 96 * 1024:
                    break
            else:
                raise ValueError(f"Touch preview exceeds its response size limit: {name}")
            assets[f"touch-previews/{name}.jpg"] = preview.getvalue()
    boot_name = PurePosixPath(defaults["bootloader_screen"]).name
    with Image.open(io.BytesIO(assets[f"art/{boot_name}"])) as boot:
        scaled = ImageOps.contain(boot.convert("RGB"), (1280, 800), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (1280, 800), "#070d20")
        canvas.paste(scaled, ((1280-scaled.width)//2, (800-scaled.height)//2))
        bitmap = io.BytesIO()
        canvas.save(bitmap, "BMP")
        assets["boot.bmp"] = bitmap.getvalue()
    icon_name = PurePosixPath(defaults["app_icon"]).name
    assets["caribou-icon.png"] = assets[f"art/{icon_name}"]
    return assets


def brand_copy(path, version):
    data = path.read_bytes()
    path.write_bytes(brand_text(data, version))


def brand_text(data, version=DISPLAY):
    data = re.sub(rb"(?<!-)\bSteve(?:OS)?\b(?!-)", b"Caribou", data)
    if version in CURRENT_PANEL_VERSIONS:
        data = re.sub(rb"\bSSMP\b", b"CSMP", data).replace(LEGACY_PANEL_HOST, PANEL_HOST)
    return data


def chooser_bounds(data, start, end):
    if data.count(start) != 1 or data.count(end) != 1 or data.index(start) >= data.index(end):
        raise ValueError("Unexpected web splash chooser boundaries")
    return data.index(start), data.index(end)


def web_fragments(source, definitions):
    result = {}
    for relative, name, start, end in definitions:
        data = (source / relative).read_bytes().replace(b"\r\n", b"\n")
        left, right = chooser_bounds(data, start, end)
        result[name] = data[left:right]
    return result


def stage_web_fragments(app, payload, definitions):
    for relative, name, start, end in definitions:
        target = app / relative
        data = target.read_bytes()
        left, right = chooser_bounds(data, start, end)
        fragment = (payload / name).read_bytes()
        if not fragment.startswith(start) or end in fragment:
            raise ValueError("Invalid packaged splash chooser fragment")
        target.write_bytes(data[:left] + fragment + data[right:])


def stage_hostname(root):
    hostname = root / "etc/hostname"
    hosts = root / "etc/hosts"
    avahi = root / "etc/avahi/avahi-daemon.conf"
    if hostname.read_text().strip() != "steveos":
        raise ValueError("Unexpected base system hostname")
    host_table, mdns = hosts.read_text(), avahi.read_text()
    host_table, count = re.subn(r"(?m)^(127\.0\.1\.1[ \t]+)steveos[ \t]*$", r"\g<1>" + HOSTNAME.decode(), host_table)
    if count != 1 or mdns.count("[server]\n") != 1 or re.search(r"(?m)^\s*host-name\s*=", mdns):
        raise ValueError("Unexpected base host or mDNS configuration")
    # Avahi uses the OS hostname on both interfaces when host-name is unset.
    hosts.write_text(host_table)
    hostname.write_bytes(HOSTNAME + b"\n")


def replace_config(path, replacements):
    data = path.read_bytes()
    for old, new in replacements:
        if data.count(old) != 1:
            raise ValueError(f"Unexpected Caribou base configuration in {path}")
        data = data.replace(old, new, 1)
    path.write_bytes(data)


def stage_panel_identity(root):
    config = root / "etc/steveos"
    replace_config(config / "ssmp.env", (
        (b"STEVE5150_RP_ID=" + LEGACY_PANEL_HOST + b"\n", b"STEVE5150_RP_ID=" + PANEL_HOST + b"\n"),
        (b"STEVE5150_ORIGIN=https://" + LEGACY_PANEL_HOST + b":5150\n",
         b"STEVE5150_ORIGIN=https://" + PANEL_HOST + b":5150\n"),
        (b"STEVE5150_RP_NAME=SteveOS\n", b'STEVE5150_RP_NAME=Caribou\nSTEVE5150_OWNER_NAME="Caribou Owner"\n'),
    ))
    replace_config(config / "ssmp.Caddyfile", ((LEGACY_PANEL_HOST + b":5150 {", PANEL_HOST + b":5150 {"),))

    service = root / "etc/systemd/system/steve-upload-wifi.service"
    upload = root / "usr/local/libexec/steve-upload-wifi/model.py"
    if service.exists() or upload.exists():
        replace_config(service, (
            (b"Environment=STEVE_UPLOAD_HOSTNAME=" + LEGACY_PANEL_HOST + b"\n",
             b"Environment=STEVE_UPLOAD_HOSTNAME=" + PANEL_HOST + b"\n"),
        ))
        replace_config(upload, ((b"{'steve.local','steveos.local'}",
                                 b"{'steve.local','steveos.local','" + PANEL_HOST + b"'}"),))


def stage_unit_labels(root):
    for path in (root / "etc/systemd/system").iterdir():
        if path.suffix not in {".service", ".socket", ".timer", ".path", ".target"} or path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        updated = re.sub(rb"(?m)^Description=.*$", lambda match: brand_text(match[0], NEXT_VERSION), data)
        if updated != data:
            path.write_bytes(updated)


def stage_touch_controls(root, app, payload, version):
    import shutil

    libexec = root / "usr/local/libexec"
    modules = ("touch-splash", "display-menu", "weather-menu")
    if version in NATIVE_CONTROLS_VERSIONS:
        modules += NATIVE_CONTROL_MODULES
    for name in modules:
        shutil.copyfile(payload / (name + ".py"), libexec / ("caribou-" + name + ".py"))
    shutil.copyfile(payload / "startup_splash.py", libexec / "caribou-startup-settings.py")
    shutil.copyfile(payload / "frameos_control.py", app / "frameos_control.py")
    shutil.copytree(payload / "touch-previews", root / "usr/share/caribou/touch-previews")
    stage_web_fragments(app, payload, WEATHER_FRAGMENTS)

    path = root / "opt/steveos/frameos-smoke/scenes.json"
    scenes = json.loads(path.read_bytes())
    overlay = [scene["apps"]["steveWeatherOverlay"]["sources"] for scene in scenes
               if "steveWeatherOverlay" in scene.get("apps", {})]
    if len(overlay) != 1:
        raise ValueError("Expected one installed Weather & Clock overlay")
    overlay[0]["app.js"] = (payload / "widget-overlay.js").read_text(encoding="utf-8")
    path.write_bytes((json.dumps(scenes) + "\n").encode())

    env = root / "etc/steveos/ssmp.env"
    data = env.read_bytes()
    if (b"STEVE5150_NATIVE_SETTINGS=" in data or b"CARIBOU_NATIVE_CONTROLS=" in data
            or not data.endswith(b"\n")):
        raise ValueError("Unexpected native settings config")
    data += b"STEVE5150_NATIVE_SETTINGS=1\n"
    if version in NATIVE_CONTROLS_VERSIONS:
        data += b"CARIBOU_NATIVE_CONTROLS=1\n"
    env.write_bytes(data)


def version_panel_assets(html, key):
    """Keep both CSMP resources in sync on same-day corrections too."""
    for asset in (b"steve5150.js", b"steve5150.css"):
        tag = rb"filename='" + re.escape(asset) + rb"'(?:, v='[^']*')?\)"
        stamped = b"filename='" + asset + b"', v='" + key.encode("ascii") + b"')"
        html, count = re.subn(tag, stamped, html)
        if count != 1:
            raise ValueError(f"Expected one CSMP reference to {asset.decode()}")
    return html


def stage(root, boot, payload, version=DISPLAY):
    import shutil

    if version != DISPLAY:
        raise ValueError("Expected the selected Caribou display version")
    art = root / "usr/share/caribou"
    app = root / "srv/frameos/steve5150/app/steve5150"
    for image in (payload / "art").glob("*.png"):
        shutil.copyfile(image, art / image.name)
    for name in "catalog.json", "caribou-artwork.json":
        shutil.copyfile(payload / name, art / name)
    shutil.copyfile(payload / "boot.bmp", boot / "boot/boot.bmp")
    shutil.copyfile(payload / "caribou-icon.png", app / "static/caribou-icon.png")
    assert (art / "paper-fjord.png").is_file(), "Missing retained Paper Fjord fallback"
    shutil.copyfile(payload / "startup_splash.py", app / "startup_splash.py")
    if version in {"Caribou Beta v1.7.3", DISPLAY}:
        shutil.copyfile(payload / "storage_status.py", app / "storage_status.py")
        # Keep the header, controls and styles together, including rules outside the fragments.
        for src, target in (("panel-index.html", "templates/index.html"),
                            ("panel.css", "static/steve5150.css"),
                            ("panel.js", "static/steve5150.js")):
            shutil.copyfile(payload / src, app / target)
    shutil.copyfile(payload / "startup-renderer.py", root / "usr/local/libexec/caribou-startup-splash.py")
    settings = root / "etc/caribou/splash.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    options = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
    options.update(mode="shuffle", fixed=json.loads((art / "catalog.json").read_bytes())["default"])
    settings.write_bytes(json_bytes(options))
    if version in CURRENT_PANEL_VERSIONS:
        stage_web_fragments(app, payload, CHOOSER_FRAGMENTS)
    if version in TOUCH_VERSIONS:
        stage_touch_controls(root, app, payload, version)
    if version in {"Caribou Beta v1.6", "Caribou Beta v1.7", "Caribou Beta v1.7.1", "Caribou Beta v1.7.2", "Caribou Beta v1.7.3", DISPLAY}:
        stage_web_fragments(app, payload, PAIRING_FRAGMENTS)
        (root / "etc/caribou/frame-time-zone").write_text("enabled\n", encoding="ascii")
    for file in (
        root / "usr/local/libexec/steveos-owner-setup", root / "usr/local/libexec/steveos-owner-touch.py",
        root / "usr/local/libexec/steveos-first-run.py", root / "opt/steveos/frameos-smoke/scenes.json",
        app / "templates/index.html", app / "static/steve5150.js", app / "static/steve.webmanifest",
    ):
        brand_copy(file, version)
    template = app / "templates/index.html"
    if version in NATIVE_CONTROLS_VERSIONS:
        replace_config(template, ((
            "Save preferred wake and sleep times in the selected location’s time zone.".encode("utf-8"),
            "Save daily wake and sleep times in the frame’s time zone.".encode("utf-8"),
        ),))
    html = template.read_bytes()
    html = html.replace(b"filename='steve-icon.svg'", b"filename='caribou-icon.png'")
    html = html.replace(b"filename='steve-icon-180.png'", b"filename='caribou-icon.png'")
    html = html.replace(b'type="image/svg+xml"', b'type="image/png"')
    html = version_panel_assets(html, CURRENT["cache_key"])
    template.write_bytes(html)
    shutil.copyfile(art / options["fixed"], app / "static/startup-splash.png")
    manifest = app / "static/steve.webmanifest"
    web = json.loads(manifest.read_bytes())
    web.update(name="Caribou", short_name="Caribou", description="Caribou picture frame settings and photos",
               icons=[{"src": "caribou-icon.png", "sizes": "any", "type": "image/png"}])
    manifest.write_bytes(json_bytes(web))
    if version in CURRENT_PANEL_VERSIONS:
        stage_hostname(root)
        stage_panel_identity(root)
        stage_unit_labels(root)
        replace_config(root / "etc/steveos/portal-keyboard.xml", ((b'id="SteveOS Web"', b'id="Caribou Web"'),))
    else:
        javascript = app / "static/steve5150.js"
        body = javascript.read_bytes()
        old = b'choices.add(new Option(artworkName(name) + " (" + labelText + ")", name));'
        new = b'for (const art of startupCatalog.holidayPools?.[key] || [name]) { choices.add(new Option(artworkName(art) + " (" + labelText + ")", art)); }'
        if body.count(old) != 1:
            raise ValueError("Unexpected splash preview markup")
        javascript.write_bytes(body.replace(old, new))
    (root / "etc/steveos/build-version").write_bytes((version + "\n").encode("utf-8"))
    RELEASE["install"](root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", type=Path)
    parser.add_argument("boot", type=Path)
    parser.add_argument("payload", type=Path)
    parser.add_argument("--version", choices=(DISPLAY,), default=DISPLAY)
    args = parser.parse_args()
    stage(args.system, args.boot, args.payload, args.version)

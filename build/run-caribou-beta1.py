"""Run the Orange Pi factory candidate build in the isolated QEMU builder."""

import argparse
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
from pathlib import Path
import re
import runpy
import shlex
import socket
import tarfile
import threading


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "image/orange-pi-4-pro"
FILES = (
    "build-factory-reset.sh",
    "test-factory-reset.py",
    "factory-reset-boot.py",
    "factory-reset-layout.py",
    "factory-reset-media.py",
    "factory-reset-photos.py",
    "factory-reset-recovery.py",
    "factory-reset-recovery.service",
    "factory-reset-request.py",
    "factory-reset-request@.service",
    "factory-reset-root.py",
    "steveos-first-run.py",
    "steveos-owner-touch.py",
    "steveos-menu-power.py",
    "build-touch-menu.py",
    "install-terminal.py",
)
NATIVE_CONTROLS_RELEASE = "caribou-beta-1.3"
INTEGRATIONS_RELEASES = ("caribou-beta-1.6", "caribou-beta-1.7", "caribou-beta-1.7.1", "caribou-beta-1.7.2", "caribou-beta-2.0.0-Beta1")
POINTER_RELEASES = ("caribou-beta-1.5", *INTEGRATIONS_RELEASES)
NATIVE_CONTROLS_RELEASES = (NATIVE_CONTROLS_RELEASE, *POINTER_RELEASES)
TOUCH_RELEASES = ("caribou-beta-1.2", *NATIVE_CONTROLS_RELEASES)
CURRENT_PANEL_RELEASES = ("caribou-beta-1.1", *TOUCH_RELEASES)
CARIBOU_RELEASES = ("caribou-beta-1.0", *CURRENT_PANEL_RELEASES)
NATIVE_RUNTIME = "/mnt/steve-factory-build/touch-runtime-setup-hid"
POINTER_RUNTIME = "/mnt/steve-factory-build/touch-runtime-setup-hid-pointer-half-steps"


def make_inputs(artwork=None, revision=None):
    buffer = io.BytesIO()
    patch = PROFILE.parents[1] / "patches/frameos-opi-touch-latency.patch"
    inputs = {name: (PROFILE / name).read_bytes().replace(b"\r\n", b"\n") for name in FILES}
    for name in ("app.py", "weather.py"):
        inputs[f"ssmp-{name}"] = (PROFILE.parents[1] / "steve5150" / name).read_bytes().replace(b"\r\n", b"\n")
    if revision in NATIVE_CONTROLS_RELEASES:
        inputs["ssmp-support.py"] = (PROFILE.parents[1] / "steve5150/support.py").read_bytes().replace(b"\r\n", b"\n")
    for name in ("init.bash", "highlight.py", "vendor.json", "ble-pinned.tar.xz"):
        data = (PROFILE.parents[1] / "terminal" / name).read_bytes()
        inputs[f"terminal/{name}"] = data if name.endswith(".xz") else data.replace(b"\r\n", b"\n")
    if artwork:
        profile = PROFILE / "caribou-beta.py"
        brand = runpy.run_path(str(profile))
        renderer = PROFILE.parents[1] / "scripts/caribou-startup-splash.py"
        preview_fit = runpy.run_path(str(renderer))["fit"] if revision in TOUCH_RELEASES else None
        assets = brand["prepare"](artwork, PROFILE.parent / "caribou-artwork.json", preview_fit=preview_fit)
        if revision in CURRENT_PANEL_RELEASES:
            assets.update(brand["web_fragments"](PROFILE.parents[1] / "steve5150", brand["CHOOSER_FRAGMENTS"]))
        if revision in TOUCH_RELEASES:
            assets.update(brand["web_fragments"](PROFILE.parents[1] / "steve5150", brand["WEATHER_FRAGMENTS"]))
            for name, source in (
                ("touch-splash.py", PROFILE / "caribou-touch-splash.py"),
                ("display-menu.py", PROFILE / "caribou-display-menu.py"),
                ("weather-menu.py", PROFILE / "caribou-weather-menu.py"),
                ("frameos_control.py", PROFILE.parents[1] / "steve5150/frameos_control.py"),
                ("widget-overlay.js", PROFILE.parents[1] / "scenes/steve-widgets-overlay.js"),
            ):
                assets[name] = source.read_bytes().replace(b"\r\n", b"\n")
        if revision in NATIVE_CONTROLS_RELEASES:
            for name in brand["NATIVE_CONTROL_MODULES"]:
                source = PROFILE / ("caribou-" + name + ".py")
                assets[name + ".py"] = source.read_bytes().replace(b"\r\n", b"\n")
        if revision in INTEGRATIONS_RELEASES:
            assets.update(brand["web_fragments"](PROFILE.parents[1] / "steve5150", brand["PAIRING_FRAGMENTS"]))
        if revision == "caribou-beta-2.0.0-Beta1":
            web = PROFILE.parents[1] / "steve5150"
            for name, relative in (
                ("storage_status.py", "storage_status.py"),
                ("panel-index.html", "templates/index.html"),
                ("panel.css", "static/steve5150.css"),
                ("panel.js", "static/steve5150.js"),
            ):
                assets[name] = (web / relative).read_bytes().replace(b"\r\n", b"\n")
            inputs["helpers/steve-backup.py"] = (PROFILE.parents[1] / "admin/steve-backup.py").read_bytes().replace(b"\r\n", b"\n")
            # Stage only source and units. Audio recordings stay on the owner's frame.
            for name in ("caribou-terminal.py", "caribou-terminal.service", "60-caribou-terminal.conf",
                         "caribou-cowbell.py", "caribou-cowbell@.service"):
                inputs[f"helpers/{name}"] = (PROFILE / name).read_bytes().replace(b"\r\n", b"\n")
        inputs["caribou-beta.py"] = profile.read_bytes().replace(b"\r\n", b"\n")
        for name, data in assets.items():
            inputs[f"caribou/{name}"] = data
        for name, source in (
            ("startup_splash.py", PROFILE.parents[1] / "steve5150/startup_splash.py"),
            ("startup-renderer.py", renderer),
        ):
            inputs[f"caribou/{name}"] = source.read_bytes().replace(b"\r\n", b"\n")
    inputs["touch-latency.sha256"] = (hashlib.sha256(patch.read_bytes()).hexdigest() + "\n").encode("ascii")
    if revision in POINTER_RELEASES:
        evdev_patch = PROFILE.parents[1] / "patches/frameos-evdev-hotplug.patch"
        calendar = PROFILE.parent / "caribou-calendar.py"
        inputs["caribou-calendar.py"] = calendar.read_bytes().replace(b"\r\n", b"\n")
        inputs["evdev-hotplug.sha256"] = (hashlib.sha256(evdev_patch.read_bytes()).hexdigest() + "\n").encode("ascii")
    if revision in INTEGRATIONS_RELEASES:
        source = PROFILE.parents[1] / "steve5150"
        for name in ("voice_switch.py", "calendar_connections.py", "db.py", "templates/integrations.html",
                     "templates/access_mode.html", "static/caribou-access-mode.js",
                     "static/caribou-integrations.js", "calendar-wheels.sha256"):
            inputs[f"integrations/{name}"] = (source / name).read_bytes().replace(b"\r\n", b"\n")
        for name in ("caribou-calendar-sync.service", "caribou-calendar-sync.timer", "stage-caribou-integrations.py"):
            inputs[f"integrations/{name}"] = (PROFILE / name).read_bytes().replace(b"\r\n", b"\n")
        for line in inputs["integrations/calendar-wheels.sha256"].decode("ascii").splitlines():
            expected, name = line.split()
            if Path(name).name != name or not name.endswith("-none-any.whl"):
                raise ValueError("Unexpected calendar wheel name")
            wheel = (ROOT / "Inputs/CaribouCalendarWheels" / name).read_bytes()
            if hashlib.sha256(wheel).hexdigest() != expected:
                raise ValueError("Calendar wheel checksum mismatch")
            inputs[f"integrations/{name}"] = wheel
        for name, path in (
            ("install-heif.py", PROFILE / "install-heif.py"),
            ("heif-components.json", PROFILE / "heif-components.json"),
            ("heif-convert", PROFILE.parents[1] / "admin/heif-converter/heif-convert"),
            ("heif_bundle.py", PROFILE.parent / "heif_bundle.py"),
        ):
            inputs[f"heif/{name}"] = path.read_bytes().replace(b"\r\n", b"\n")
        inputs["heif/bundle.zip"] = (ROOT / "Inputs/CaribouHeifArm64/bundle.zip").read_bytes()
        inputs["heif/fixture.heic"] = (ROOT / "Inputs/HeifConverterFixV1/fixture.heic").read_bytes()
        inputs["caribou-backup-menu.py"] = (PROFILE / "caribou-backup-menu.py").read_bytes().replace(b"\r\n", b"\n")
        for name in ("stage-caribou-network.py", "install-tailnet.py"):
            inputs[f"network/{name}"] = (PROFILE / name).read_bytes().replace(b"\r\n", b"\n")
        network_sources = {
            "network-upload": (
                "client.py", "manager.py", "model.py", "probe.py", "session_lifecycle.py",
                "session_manager.py", "steve-upload-wifi.service", "steve-upload-wifi.socket", "worker.py",
            ),
            "tailscale-management": (
                "90-steve-userspace.conf", "95-steve-readiness.conf", "broker.py", "controller.py",
                "inventory.py", "linux_io.py", "login.py", "policy.py", "steve-tailnet-control.service",
                "steve-tailnet-login.service", "steve5150-tailnet.service",
            ),
            "steve5150": ("remote_support.py", "tailnet_wsgi.py"),
        }
        for directory, names in network_sources.items():
            for name in names:
                path = PROFILE.parents[1] / directory / name
                inputs[f"network/{directory}/{name}"] = path.read_bytes().replace(b"\r\n", b"\n")
        for directory, name in (("OPi-SSMP", "upload-wifi-runtime.tar.gz"), ("CaribouTailnet", "tailscale-runtime.tar.gz")):
            inputs[f"network/{name}"] = (ROOT / "Inputs" / directory / name).read_bytes()
        recovery_files = (
            ("caribou-wifi-recovery.py", PROFILE / "caribou-wifi-recovery.py"),
            ("caribou-wifi-recovery@.service", PROFILE / "caribou-wifi-recovery@.service"),
            ("caribou-wifi-recovery-boot.service", PROFILE / "caribou-wifi-recovery-boot.service"),
            ("network-recovery/settings_store.py", PROFILE.parents[1] / "network-recovery/settings_store.py"),
        )
        for name, path in recovery_files:
            inputs[f"network/{name}"] = path.read_bytes().replace(b"\r\n", b"\n")
    if revision in {"caribou-beta-1.7", "caribou-beta-1.7.1", "caribou-beta-1.7.2", "caribou-beta-2.0.0-Beta1"}:
        for directory, names in ((PROFILE, ("restore-ssh-identity.py", "caribou-identity-enrollment.py")),
                                 (PROFILE.parent, ("identity_recovery.py", "bootstrap_config.py", "firstboot_files.py"))):
            for name in names:
                inputs["owner-identity/" + name] = (directory / name).read_bytes().replace(b"\r\n", b"\n")
        for path in (PROFILE / "caribou-restore-backup.py", PROFILE / "caribou-restore-backup.service",
                     PROFILE.parents[1] / "backup-management/bundle.py",
                     PROFILE.parents[1] / "backup-management/restore_transaction.py"):
            inputs["restore/" + path.name] = path.read_bytes().replace(b"\r\n", b"\n")
    if revision == "caribou-beta-2.0.0-Beta1":
        release = ROOT / "Inputs/CaribouMatter18/release"
        spec = runpy.run_path(str(PROFILE.parents[1]/"matter/install.py"))
        for n in (*spec["CODE"],spec["UNIT"],"install.py","modules.tgz",spec["NODE"],"matter.json"):
            b=(release/n).read_bytes()
            if n in (*spec["CODE"],spec["UNIT"],"install.py") and b!=(PROFILE.parents[1]/"matter"/n).read_bytes():
                raise ValueError("Stale Matter release")
            inputs["matter/"+n]=b
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, data in inputs.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", choices=(*map("v{}".format, range(1, 11)), *CARIBOU_RELEASES), nargs="?", default="v2")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--card-bytes", type=int, default=126437294080,
                        help="Target bytes for the image fit check and sparse reset test")
    parser.add_argument("--guest-runtime", default="")
    resume = parser.add_mutually_exclusive_group()
    resume.add_argument("--resume-partitions", action="store_true")
    resume.add_argument("--verify-existing-image", action="store_true",
                        help="Rerun the reset harness against the verified assembled image")
    parser.add_argument("--artwork", type=Path)
    args = parser.parse_args()
    if not 0 < args.card_bytes < 10**18 or args.card_bytes % 512:
        parser.error("Expected a positive SD capacity in 512-byte sectors, supplied in bytes")
    if args.verify_existing_image and (args.revision not in {NATIVE_CONTROLS_RELEASE, 'caribou-beta-1.7', 'caribou-beta-1.7.1', 'caribou-beta-1.7.2', 'caribou-beta-1.7.3', 'caribou-beta-2.0.0-Beta1'} or args.artwork):
        parser.error("Image verification reuses the assembled Caribou profile and artwork")
    if not args.verify_existing_image and (args.revision in CARIBOU_RELEASES) != bool(args.artwork):
        parser.error("The Caribou beta requires its verified artwork archive")
    if args.revision in NATIVE_CONTROLS_RELEASES:
        runtime = POINTER_RUNTIME if args.revision in POINTER_RELEASES else NATIVE_RUNTIME
        if args.guest_runtime and args.guest_runtime != runtime:
            parser.error("This Caribou beta profile requires its verified native-input runtime")
        args.guest_runtime = runtime
        version = args.revision.removeprefix("caribou-beta-")
        capacity = {32010928128: 32, 63864569856: 64, 126437294080: 128}.get(args.card_bytes, f"{args.card_bytes}B")
        default_output = ROOT / f"Artifacts/Caribou-OrangePi4Pro-Beta-{version}-{capacity}"
    else:
        default_output = ROOT / "Artifacts/SteveOS-Integrated-Alpha-FactoryResetTest"
    result = args.output or default_output
    result.mkdir(exist_ok=True)
    export = result / "factory-reset-test.img.zst.part"
    if export.exists():
        raise FileExistsError(export)
    receipt_path = result / "factory-builder.log"
    retry = args.resume_partitions or args.verify_existing_image
    if args.revision in NATIVE_CONTROLS_RELEASES and receipt_path.exists() and not retry:
        raise FileExistsError(receipt_path)
    if args.resume_partitions:
        previous = receipt_path.read_bytes()
        if (b"No space left on device" not in previous
                or b"FACTORY_TOUCH_RUNTIME_CHECK=PASS" not in previous):
            raise RuntimeError("Expected a verified partition build interrupted by low scratch space")
    input_path = "/factory-inputs.tar.gz"
    if args.verify_existing_image:
        previous = receipt_path.read_bytes()
        checksum = re.findall(rb"(?m)^([a-f0-9]{64})  factory-reset-test\.img\r?$", previous)
        if (len(checksum) != 1 or b"FACTORY_BUILD_STATUS=1" not in previous
                or b"FACTORY_BOOT_FEATURES=PASS" not in previous
                or b"FACTORY_TOUCH_RUNTIME_CHECK=PASS" not in previous
                or b"FACTORY_BUILD_STATUS=0" in previous):
            raise RuntimeError("Expected an assembled image with successful boot and runtime checks")
        expected_image_sha = checksum[0].decode("ascii")
        input_path = "/test-factory-reset.py"
        inputs = (PROFILE / "test-factory-reset.py").read_bytes().replace(b"\r\n", b"\n")
    else:
        inputs = make_inputs(args.artwork, args.revision)
    work_slot = args.revision + ("-clean" if args.revision == "caribou-beta-2.0.0-Beta1" else "")
    if (args.artwork or args.verify_existing_image) and args.card_bytes != 126437294080:
        work_slot += {32010928128: "-32gb", 63864569856: "-64gb"}.get(args.card_bytes, f"-{args.card_bytes}b")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != input_path:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(inputs)))
            self.end_headers()
            self.wfile.write(inputs)

        def do_PUT(self):
            remaining = int(self.headers.get("Content-Length", 0))
            if self.path != "/factory-reset-test.img.zst" or not 0 < remaining < 4 * 1024**3:
                self.send_error(404)
                return
            with export.open("xb") as stream:
                while remaining:
                    block = self.rfile.read(min(1024**2, remaining))
                    if not block:
                        raise EOFError("Builder transfer ended early")
                    stream.write(block)
                    remaining -= len(block)
            self.send_response(201)
            self.send_header("Content-Length", "0")
            self.end_headers()

    run = runpy.run_path(str(ROOT / "build/build-console.py"))["run"]
    sha = hashlib.sha256(inputs).hexdigest()
    build_partitions = f"""
mkdir profile out
curl -fsS http://10.0.2.2:45888/factory-inputs.tar.gz -o factory-inputs.tar.gz
printf '%s  factory-inputs.tar.gz\n' {sha} | sha256sum -c -
tar -xzf factory-inputs.tar.gz -C profile
bash profile/build-factory-reset.sh "$baseline" out {args.card_bytes} {shlex.quote(args.guest_runtime)} {args.revision}
"""
    resume_partitions = f"""
curl -fsS http://10.0.2.2:45888/factory-inputs.tar.gz -o resume-inputs.tar.gz
printf '%s  resume-inputs.tar.gz\n' {sha} | sha256sum -c -
tar -dzf resume-inputs.tar.gz -C profile
test ! -e out/factory-reset-test.img
test ! -e factory-reset-test.img.zst
for partition in out/boot.ext4 out/system.ext4 out/recovery.ext4; do
    test -f "$partition"
    test -z "$(losetup -j "$PWD/$partition")"
done
python3 -I -B profile/factory-reset-layout.py "$baseline" \
    475a2a609b01749906573eb3eb599879b0c2d0d5d8ca924d448401dc057b0dff \
    out/boot.ext4 out/system.ext4 out/recovery.ext4 out/factory-reset-test.img
"""
    verification_setup = ""
    verification_script = "profile/test-factory-reset.py"
    image_checksum = """$(sha256sum out/factory-reset-test.img | cut -d' ' -f1)"""
    compression_target = "factory-reset-test.img.zst"
    assembly = resume_partitions if args.resume_partitions else build_partitions
    if args.verify_existing_image:
        assembly = ""
        verification_script = '"$verifier"'
        compression_target = '"$verify_tmp/factory-reset-test.img.zst"'
        image_checksum = expected_image_sha
        verification_setup = f"""
test -f out/factory-reset-test.img
test -z "$(losetup -j "$PWD/out/factory-reset-test.img")"
verify_tmp=$(mktemp -d "$work/verify.XXXXXX")
verifier=$(mktemp profile/.verify-reset.XXXXXX.py)
trap 'rm -f -- "$verifier" "$verify_tmp/factory-reset-test.img.zst"; rmdir -- "$verify_tmp"' EXIT
printf '%s  out/factory-reset-test.img\n' {expected_image_sha} | sha256sum -c -
curl -fsS http://10.0.2.2:45888/test-factory-reset.py -o "$verifier"
printf '%s  %s\n' {sha} "$verifier" | sha256sum -c -
"""
    guest = f"""
set -euo pipefail
scratch=/mnt/steve-factory-build
work_device=/dev/disk/by-id/virtio-stevefactoryworkv1
case "$(blockdev --getsize64 "$work_device")" in
    42949672960|68719476736|103079215104|137438953472) ;;
    *) printf 'Unexpected factory build scratch size\\n' >&2; exit 1 ;;
esac
test "$(blkid -s LABEL -o value "$work_device")" = steve-factory-wo
mountpoint -q "$scratch" || mount "$work_device" "$scratch"
work=$scratch/{work_slot}
mkdir -p -m 0700 "$work"
test "$(findmnt -n -o SOURCE --target "$work")" = "$(readlink -f "$work_device")"
cd "$work"
mkdir -p -m 0700 "$work/tmp"
export TMPDIR="$work/tmp"
base=/dev/disk/by-id/virtio-stevefactorybase
test "$(blockdev --getro "$base")" = 1
test "$(blockdev --getsize64 "$base")" = 5398069248
if [ "$work" != "$scratch/v1" ] && [ -f "$scratch/v1/base.img" ]; then
    baseline=$scratch/v1/base.img
else
    dd if="$base" of=base.img bs=4M iflag=fullblock conv=sparse status=none
    baseline=$work/base.img
fi
{assembly}
{verification_setup}
python3 -I -B {verification_script} out/factory-reset-test.img "$work" \\
    --card-bytes {args.card_bytes} --build-version {args.revision}
printf 'FACTORY_CARD_BYTES=%s\n' {args.card_bytes}
zstd -q -T2 -3 out/factory-reset-test.img -o {compression_target}
printf 'FACTORY_IMAGE_SHA256=%s\n' "{image_checksum}"
printf 'FACTORY_EXPORT_SHA256=%s\n' "$(sha256sum {compression_target} | cut -d' ' -f1)"
curl -fsS --upload-file {compression_target} http://10.0.2.2:45888/factory-reset-test.img.zst
"""
    guest_encoded = base64.b64encode(guest.encode("ascii")).decode("ascii")
    with ThreadingHTTPServer(("127.0.0.1", 45888), Handler) as server:
        server_thread = threading.Thread(target=server.serve_forever)
        server_thread.start()
        try:
            with socket.create_connection(("127.0.0.1", 45679), timeout=5) as sock:
                sock.settimeout(1)
                if b"steve-image-build" not in run(sock, "hostname").splitlines():
                    raise RuntimeError("Unexpected build environment")
                run(sock, "stty -echo")
                with (result / "factory-builder-progress.log").open("wb") as progress:
                    receipt = run(sock, f"set +e; printf %s '{guest_encoded}' | base64 -d | bash; "
                                        "printf 'FACTORY_BUILD_STATUS=%s\\n' $?", timeout=7200, progress=progress)
        finally:
            server.shutdown()
            server_thread.join()
        if retry:
            stage = "Verified existing image" if args.verify_existing_image else "Resumed from verified partitions"
            with receipt_path.open("ab") as log:
                log.write(f"\n--- {stage} ---\n".encode("ascii"))
                log.write(receipt)
        else:
            receipt_path.write_bytes(receipt)
        print(receipt.decode(errors="replace"))
    if b"FACTORY_BUILD_STATUS=0" not in receipt or not export.is_file():
        raise RuntimeError("Factory build failed. See the build receipt.")


if __name__ == "__main__":
    main()

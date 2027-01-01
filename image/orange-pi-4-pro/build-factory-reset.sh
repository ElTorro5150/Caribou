#!/usr/bin/env bash
set -euo pipefail

# Run on the Linux builder with the pinned public image as a read-only input.
profile=$(realpath -- "$(dirname -- "$0")")
source_image=$(realpath -- "$1")
workspace=$(realpath -- "$2")
card_bytes=${3:-126437294080}
# Optional target size for the build fit check and sparse reset test only.
if [[ ! $card_bytes =~ ^[1-9][0-9]{0,17}$ ]] || (( card_bytes % 512 )); then
    printf 'Expected a capacity in bytes, aligned to 512-byte sectors\n' >&2
    exit 2
fi
runtime=${4:-}
build_version=$(python3 -I -B "$profile/release-version.py" get revision)
display_version=$(python3 -I -B "$profile/release-version.py" get display)
build_number=$(python3 -I -B "$profile/release-version.py" get build_number)
if [[ -z "$build_version" || "${5:-}" != "$build_version" || -z "$display_version" || ! "$build_number" =~ ^[1-9][0-9]*$ ]]; then
    printf 'Expected the selected Caribou release profile\n' >&2
    exit 2
fi
printf 'FACTORY_RELEASE=%s\nFACTORY_BUILD_NUMBER=%s\n' "$build_version" "$build_number"

# All release dates use the same native features and safety checks.
test -n "$runtime"
# Preserve the independently pinned input driver and replace only the renderer.
donor=$(realpath -- "$runtime")
runtime=$(realpath -- "$profile/renderer-fixes")
cmp -- "$donor/evdev.so" "$runtime/evdev.so"
test -f "$runtime/frameos"
test -f "$runtime/BUILD.json"
python3 -I -B - "$runtime" "$profile" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

runtime, profile = map(Path, sys.argv[1:3])
manifest = json.loads((runtime / "BUILD.json").read_text())
with (runtime / "frameos").open("rb") as executable:
    fingerprint = hashlib.file_digest(executable, "sha256").hexdigest()
if fingerprint != manifest["binarySha256"]:
    raise SystemExit("FrameOS runtime SHA-256 did not match")
if manifest["touchLatencyPatchSha256"] != (profile / "touch-latency.sha256").read_text().strip():
    raise SystemExit("FrameOS runtime touch patch did not match")
print(f"FACTORY_TOUCH_RUNTIME_SHA256={fingerprint}")
expected = (profile / "evdev-hotplug.sha256").read_text().strip()
if not manifest["verifiedAarch64Evdev"] or manifest["evdevHotplugPatchSha256"] != expected:
    raise SystemExit("Pointer driver patch did not match")
with (runtime / "evdev.so").open("rb") as driver:
    digest = hashlib.file_digest(driver, "sha256").hexdigest()
if digest != manifest["files"]["evdev.so"]:
    raise SystemExit("Pointer driver SHA-256 did not match")
print(f"FACTORY_POINTER_DRIVER_SHA256={digest}")
PY
test -f "$source_image"
test -d "$workspace"
test -z "$(find "$workspace" -mindepth 1 -maxdepth 1 -print -quit)"
base_sha=475a2a609b01749906573eb3eb599879b0c2d0d5d8ca924d448401dc057b0dff
printf '%s  %s\n' "$base_sha" "$source_image" | sha256sum -c -

cd -- "$workspace"
mkdir stage-boot stage-system stage-recovery
boot=$workspace/stage-boot
system=$workspace/stage-system
recovery=$workspace/stage-recovery
staging_dev_null=
cleanup() {
    if [ -n "$staging_dev_null" ]; then rm -f -- "$staging_dev_null"; fi
    for directory in "$recovery" "$system" "$boot"; do
        if mountpoint -q "$directory"; then umount -- "$directory"; fi
    done
}
trap cleanup EXIT

# The pinned stock image has one ext4 partition starting at 32 MiB and
# extending to EOF. The factory image keeps the stock pre-partition bytes.
dd if="$source_image" of=system.ext4 bs=1M skip=32 conv=sparse status=none
e2label system.ext4 STEVE_SYSTEM
truncate -s 192M boot.ext4
# Match the tested Caribou4 ext4 geometry and features for vendor U-Boot.
boot_features=none,has_journal,ext_attr,resize_inode,dir_index,filetype,extent,flex_bg,sparse_super,large_file,huge_file,dir_nlink,extra_isize
mkfs.ext4 -q -m 0 -b 4096 -I 256 -O "$boot_features" -L STEVE_BOOT boot.ext4
python3 -I -B - <<'PY'
import struct

with open("boot.ext4", "rb") as image:
    image.seek(1024)
    superblock = image.read(120)
assert struct.unpack_from("<I", superblock, 24)[0] == 2  # 4096-byte blocks
assert struct.unpack_from("<H", superblock, 88)[0] == 256
assert struct.unpack_from("<III", superblock, 92) == (0x3c, 0x242, 0x6b)
print("FACTORY_BOOT_FEATURES=PASS")
PY
truncate -s 10G recovery.ext4
mkfs.ext4 -q -m 0 -L STEVE_RECOVERY recovery.ext4
mount -t ext4 -o loop system.ext4 "$system"
mount -t ext4 -o loop boot.ext4 "$boot"
mount -t ext4 -o loop recovery.ext4 "$recovery"
# The pinned development base includes Windows pip entry points containing
# the host interpreter path. Overwrite their data before freeing the extents
# so neither the installed system nor the recovery copy ships it.
python3 -I -B - "$system" <<'PY'
import os
from pathlib import Path
import stat
import sys
root = Path(sys.argv[1]).resolve(strict=True)
folder = root / "srv/frameos/steve5150/app/arm64-runtime/bin"
if folder.resolve(strict=True) != folder:
    raise SystemExit("Unexpected runtime directory")
expected = {"cbor2.exe", "cffi-gen-src.exe", "flask.exe", "gunicorn.exe", "gunicornc.exe"}
if {p.name for p in folder.iterdir()} != expected:
    raise SystemExit("Runtime entry points changed. Review the new base.")
for name in sorted(expected):
    path = folder / name
    with open(path, "r+b", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as fp:
        entry = os.fstat(fp.fileno())
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
                or not 0 < entry.st_size < 2**20 or fp.read(2) != b"MZ"):
            raise SystemExit("Unexpected Windows launcher")
        fp.seek(0)
        fp.write(bytes(entry.st_size))
        fp.flush()
        os.fsync(fp.fileno())
    path.unlink()
print("FACTORY_LAUNCHER_CLEANUP=PASS")
PY

# Package scripts and the upload check both use /dev/null inside the chroot.
if [ ! -c "$system/dev/null" ]; then
    test ! -e "$system/dev/null"
    test ! -L "$system/dev/null"
    mknod -m 0666 "$system/dev/null" c 1 3
    staging_dev_null=$system/dev/null
fi
# Patch the offline system before its boot files and recovery copy are captured.
python3 -I -B "$profile/os-fixes/stage.py" install "$system"
python3 -I -B "$profile/retire-cloud-kernel.py" install "$system"
python3 -I -B "$profile/stage-k10.py" install "$system"
python3 -I -B "$profile/stage-emmc-sd.py" "$system"
python3 -I -B "$profile/python-fixes/install.py" install "$system"
install -d -m 0755 "$boot/boot"
cp -a -- "$system/boot/." "$boot/boot/"
mv -- "$boot/boot/boot.scr" stock-boot.scr
python3 -I -B "$profile/factory-reset-boot.py" stock-boot.scr "$boot/boot/boot.scr" --format script
rm -- "$system/boot/boot.scr"
printf 'factory_reset_stage=normal\n' > "$boot/boot/factory-reset.pending"

test ! -e "$system/var/lib/steveos/owner-ready"
test -f "$system/var/lib/steveos-first-run/pending"
test ! -s "$system/etc/machine-id"
test -z "$(find "$system/etc/ssh" -maxdepth 1 -name 'ssh_host_*' -print -quit)"
test -z "$(find "$system/etc/NetworkManager/system-connections" -maxdepth 1 -type f -print -quit)"
test ! -e "$system/home/admin/.ssh/authorized_keys"
test ! -e "$system/usr/local/sbin/steve-maintenance-run"

# Change only the mounted copy. Keep the private transaction outside all partitions.
test ! -e "$system/home/steve/.ssh/authorized_keys"
python3 -I -B "$profile/migrate-administrator.py" apply "$system" "$workspace/admin-rollback"
python3 -I -B "$profile/migrate-administrator.py" verify "$system" "$workspace/admin-rollback"
test ! -e "$system/home/steve"
test -d "$system/home/admin"
test ! -e "$system/home/admin/.ssh/authorized_keys"
python3 -I -B "$profile/install-terminal.py" "$system" "$profile/terminal"

install -d -m 0755 "$system/usr/lib/steve-factory"
install -m 0644 "$profile/factory-reset-request.py" "$system/usr/lib/steve-factory/"
install -m 0644 "$profile/factory-reset-request@.service" "$system/etc/systemd/system/"
printf 'factory-reset-test-v1\n' > "$system/usr/lib/steve-factory/enabled"
chmod 0444 "$system/usr/lib/steve-factory/enabled"
install -m 0644 "$profile/factory-reset-media.py" "$system/usr/lib/steve-factory/"
python3 -I -B - "$profile" "$system" "$card_bytes" <<'PY'
import json
from pathlib import Path
import runpy
import sys

profile, system = map(Path, sys.argv[1:3])
layout = runpy.run_path(str(profile / "factory-reset-layout.py"))
media = runpy.run_path(str(profile / "factory-reset-media.py"))
sizes = [Path(name + ".ext4").stat().st_size for name in ("boot", "system", "recovery")]
parts = tuple((start // 512, length // 512) for start, length in layout["plan"](sizes))
minimum = media["check_profile"](parts) * 512
if minimum > int(sys.argv[3]):
    raise SystemExit("The selected SD card is too small for this image")
manifest = system / "usr/lib/steve-factory/sd-layout.json"
manifest.write_text(json.dumps(parts) + "\n", encoding="ascii")
manifest.chmod(0o444)
print(f"FACTORY_MINIMUM_CARD_BYTES={minimum}")
PY
install -m 0644 "$profile/steveos-first-run.py" "$system/usr/local/libexec/"
install -m 0644 "$profile/steveos-owner-touch.py" "$system/usr/local/libexec/"

# FrameOS discovers USB keyboards and mice through the Linux input subsystem.
frame_service_dropins=$system/etc/systemd/system/steveos-frameos-smoke.service.d
install -d -m 0755 "$frame_service_dropins"
cat > "$frame_service_dropins/45-local-input.conf" <<'UNIT'
[Service]
DeviceAllow=char-input r
UNIT

# Keep fast typing and keyboard autorepeat within the local socket's burst limit.
menu_socket_dropins=$system/etc/systemd/system/steveos-menu-power.socket.d
install -d -m 0755 "$menu_socket_dropins"
cat > "$menu_socket_dropins/45-setup-input.conf" <<'UNIT'
[Socket]
TriggerLimitBurst=720
UNIT
python3 -I -B - "$system/usr/local/libexec/steveos-owner-setup" <<'PY'
from pathlib import Path
import sys

launcher = Path(sys.argv[1])
source = launcher.read_text()
start = source.index("printf '%s\\n' 'SteveOS first boot'")
end = source.index('/usr/bin/install -d -m 0755 /var/lib/steveos', start)
# The base image supplies a separate prompt if the touch screen cannot start.
fallback = source[start:end].replace(
    "Choose a password for the steve administrator account.",
    "Create a password for the administrator account.",
)
launcher.write_text(source[:start] + (
    'if ! PYTHONPATH=/srv/frameos/steve5150/app/arm64-runtime '
    '/usr/bin/python3 -P -B /usr/local/libexec/steveos-owner-touch.py; then\n'
    + ''.join('    ' + line for line in fallback.splitlines(keepends=True))
    + 'fi\n'
) + source[end:])
PY
test -x "$system/usr/sbin/chpasswd"
test -r "$system/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
bash -n "$system/usr/local/libexec/steveos-owner-setup"
for module in app.py weather.py; do
    install -m 0644 "$profile/ssmp-$module" "$system/srv/frameos/steve5150/app/steve5150/$module"
done
install -m 0644 "$profile/ssmp-support.py" "$system/srv/frameos/steve5150/app/steve5150/support.py"
printf '\nSTEVE5150_CLOCK_LOCALTIME=/etc/localtime\n' >> "$system/etc/steveos/ssmp.env"
sed 's|SCHEDULE = Path("/etc/steveos/display-schedule.json")|SCHEDULE = Path("/var/lib/steveos-ssmp/display_schedule.json")|' \
    "$profile/steveos-menu-power.py" > "$system/usr/local/libexec/steveos-menu-power.py"
target=$system/opt/steveos/frameos-smoke
install -m 0755 "$runtime/frameos" "$target/frameos"
install -m 0644 "$runtime/BUILD.json" "$target/BUILD.json"
install -m 0644 "$runtime/LICENSE.quickts" "$runtime/LICENSE-Pixie" "$runtime/LICENSE-Mummy" "$target/"
install -m 0755 "$runtime/evdev.so" "$target/drivers/evdev.so"
install -m 0644 "$profile/caribou-calendar.py" "$system/usr/local/libexec/caribou-calendar.py"
install -d -m 0755 "$system/var/lib/steveos-pointer"
dropin=$system/etc/systemd/system/steveos-menu-power@.service.d
install -d -m 0755 "$dropin"
printf '[Service]\nReadWritePaths=/var/lib/steveos-pointer\n' > "$dropin/45-pointer-speed.conf"
python3 -I -B - "$system" "$profile/build-touch-menu.py" <<'PY'
import json
from pathlib import Path
import runpy
import sys

root = Path(sys.argv[1])
menu = runpy.run_path(sys.argv[2])
scene_path = root / "opt/steveos/frameos-smoke/scenes.json"
scenes = json.loads(scene_path.read_text())
menu["polish"](scenes)
menu["add_power_options"](scenes)
menu["add_wizard"](scenes)
menu["add_settings"](scenes, startup_screen=True, native_controls=True, csmp_tile=True)
menu["add_main_menu_feedback"](scenes)
overlay = Path(sys.argv[2]).parent / "caribou/widget-overlay.js"
menu["add_weather_detail"](scenes, overlay.read_text(encoding="utf-8"))
scene_path.write_text(json.dumps(scenes) + "\n")
PY
python3 -I -B "$profile/caribou-beta.py" "$system" "$boot" "$profile/caribou" \
    --version "$display_version"

install -m 0644 "$profile/integrations/db.py" "$system/srv/frameos/steve5150/app/steve5150/db.py"
if [ -f "$profile/owner-identity/restore-ssh-identity.py" ]; then
    identity_lib=$system/usr/local/libexec
    install -d -m 0755 "$identity_lib/caribou-identity"
    install -m 0644 "$profile/owner-identity/"*.py "$identity_lib/caribou-identity/"
    install -m 0644 "$profile/owner-identity/restore-ssh-identity.py" "$identity_lib/steveos-restore-ssh-identity.py"
    dropin=$system/etc/systemd/system/steve5150-app.service.d
    install -d -m 0755 "$dropin"
    printf '[Unit]\nRequires=steveos-restore-identity.service\nAfter=steveos-restore-identity.service\n' > "$dropin/52-caribou-owner-identity.conf"
fi
python3 -I -B "$profile/integrations/stage-caribou-integrations.py" "$system" "$profile"
install -m 0644 "$profile/caribou-backup-menu.py" "$system/usr/local/libexec/caribou-backup-menu.py"
units=$system/etc/systemd/system
install -d -m 0755 "$system/usr/local/libexec/caribou-restore"
install -m 0644 "$profile"/restore/*.py "$system/usr/local/libexec/caribou-restore/"
install -m 0644 "$profile/restore/caribou-restore-backup.service" "$units/"
for unit in steve5150-app.service steveos-frameos-smoke.service steve-display-schedule.service; do
    install -d -m 0755 "$units/$unit.d"
    printf '[Unit]\nRequires=caribou-restore-backup.service\nAfter=caribou-restore-backup.service\n' > "$units/$unit.d/55-caribou-restore.conf"
done
install -d -m 0755 "$units/steveos-menu-power@.service.d"
printf '[Service]\nStateDirectory=caribou-restore\nStateDirectoryMode=0700\n' > "$units/steveos-menu-power@.service.d/55-caribou-restore.conf"

# Keep the approved audio assets separate from writable playback history.
helpers=$profile/helpers
# The pristine Wizard root predates the cache filter used by the restore service.
install -m 0755 "$helpers/steve-backup.py" "$system/usr/local/libexec/steve-backup.py"
python3 -I -B - "$system/usr/local/libexec/steve-backup.py" <<'PY'
import runpy, sys
backup = runpy.run_path(sys.argv[1])
assert backup["orange_pi_generated"]("photos/.cache/preview.png")
assert not backup["orange_pi_generated"]("photos/test.png")
print("FACTORY_BACKUP_HELPER=PASS")
PY
units=$system/etc/systemd/system
install -m 0644 "$helpers/caribou-terminal.py" "$helpers/caribou-cowbell.py" "$system/usr/local/libexec/"
install -m 0644 "$helpers/caribou-terminal.service" "$helpers/caribou-cowbell@.service" "$units/"
for unit in steveos-frameos-smoke steve-display-schedule steveos-portal; do
    install -d -m 0755 "$units/$unit.service.d"
    install -m 0644 "$helpers/60-caribou-terminal.conf" "$units/$unit.service.d/"
done
python3 -I -B "$profile/cowbell/stage.py" install "$system"
chroot "$system" /usr/bin/python3 -I -B - <<'PY'
import ctypes
import grp
import hashlib
import os
import runpy

assert os.access("/bin/login", os.X_OK) and os.access("/usr/bin/systemctl", os.X_OK)
runpy.run_path("/usr/local/libexec/caribou-terminal.py")
grp.getgrnam("audio")
ctypes.CDLL("libasound.so.2")
# The actual service uses DynamicUser. Check file access as an unrelated UID.
os.setgroups([])
os.setgid(65534)
os.setuid(65534)
bell = runpy.run_path("/usr/local/libexec/caribou-cowbell.py")
clips = bell["CLIPS"]
digests = {hashlib.sha256(bell["read_clip"](path)).hexdigest() for path in clips.iterdir()}
assert len(digests) == 10
first = bell["choose"](clips, "")[1]
assert first in digests and bell["choose"](clips, first)[1] in digests - {first}
print("FACTORY_COWBELL_PLAYBACK_CHECK=PASS")
print("FACTORY_LOCAL_HELPERS_CHECK=PASS")
PY

# Stage the runtime before the reset seed is captured. The service
# generates private state on the device after owner setup.
test ! -e "$system/var/lib/caribou-matter"
test ! -e "$system/home/admin/caribou-matter-lab"
python3 -I -B "$profile/matter/install.py" "$system"
test -x "$system/opt/caribou-matter/current/node"
test -f "$system/etc/systemd/system/multi-user.target.wants/caribou-matter.service"
test ! -e "$system/var/lib/caribou-matter"
grep -Fq "id:'louextras'" "$system/opt/caribou-matter/current/service.js"
grep -Fq 'Pair Actions' "$system/usr/local/libexec/steveos-first-run.py"
grep -Fq 'settings-matter-key' "$system/usr/local/libexec/steveos-first-run.py"
grep -Fq 'settings-matter-key' "$system/usr/local/libexec/steveos-menu-power.py"
grep -Fq 'deviceNames' "$system/opt/caribou-matter/current/service.js"
printf 'FACTORY_ACTION_HUB=PASS\n'
printf 'FACTORY_MATTER=PASS\n'
python3 -I -B "$profile/network/stage-caribou-network.py" "$system" "$profile/network"
# Network setup lays down the base Tailscale runtime. Replace it afterwards.
python3 -I -B "$profile/go-fixes/stage.py" install "$system"
python3 -I -B "$profile/go-fixes/stage.py" verify "$system"
python3 -I -B "$profile/python-fixes/install.py" smoke "$system"
python3 -I -B "$profile/os-fixes/stage.py" verify "$system"
python3 -I -B "$profile/stage-firefox.py" install "$system"
printf 'FACTORY_FIREFOX_PORTAL=PASS\n'
printf 'FACTORY_SECURITY_UPGRADES=PASS\n'
python3 -I -B "$profile/heif/install-heif.py" "$system" "$profile/heif/bundle.zip"
python3 -I -B "$profile/updates/stage.py" install "$system"
python3 -I -B "$profile/mimo/stage.py" install "$system" "$boot"
chroot "$system" /usr/bin/env APT_CONFIG=/usr/local/libexec/caribou-updates/apt.conf \
    /usr/bin/python3 -I -B /usr/local/libexec/caribou-updates/debian.py
python3 -I -B "$profile/verify-admin-decoder.py" "$system" "$profile/heif/heif-components.json"
app_path=/srv/frameos/steve5150/app
chroot "$system" /usr/bin/env "PYTHONPATH=$app_path:$app_path/calendar-deps" \
    /usr/bin/python3 -P -B -c 'import icalendar, recurring_ical_events; from steve5150 import calendar_connections'
(
    fixture=$(base64 -w0 -- "$profile/heif/fixture.heic")
    chroot --userspec=admin:admin --groups='' "$system" \
        /usr/bin/env "PYTHONPATH=$app_path:$app_path/arm64-runtime" \
        /usr/bin/python3 -P -B - "$fixture" <<'PY'
import base64
import hashlib
import io
import os
from pathlib import Path
import pwd
import sys
from tempfile import TemporaryDirectory

from PIL import Image
from werkzeug.datastructures import FileStorage

from steve5150.uploads import store_upload

assert os.geteuid() == pwd.getpwnam("admin").pw_uid != 0
fixture = base64.b64decode(sys.argv[1], validate=True)
assert hashlib.sha256(fixture).hexdigest() == "a01e6994f1f7f4338c0b8f8a5b9d303207e1d2873190313b03e8690a360c77be"
with TemporaryDirectory(prefix="caribou-heif-build-") as directory:
    root = Path(directory)
    assets, staging = root / "assets", root / "staging"
    for extension in ("heic", "heif"):
        with io.BytesIO(fixture) as stream:
            result = store_upload(FileStorage(stream=stream, filename=f"test.{extension}"),
                                  assets_dir=assets, staging_dir=staging,
                                  max_file_bytes=65536, min_free_bytes=0)
        with Image.open(result.path) as photo:
            assert result.path.suffix == ".jpg" and photo.format == "JPEG" and photo.size == (1024, 600)
            photo.load()
    assert len(list(assets.iterdir())) == 2 and not list(staging.iterdir())
print("FACTORY_HEIF_UPLOAD_CHECK=PASS")
PY
)
app=/opt/steveos/frameos-smoke
chroot "$system" /usr/bin/env FRAMEOS_CONFIG="$app/frame.json" \
    LD_LIBRARY_PATH="$app/deps/usr/lib/aarch64-linux-gnu" "$app/frameos" check
python3 -I -B "$profile/renderer-fixes/stage.py" verify "$system"
printf 'FACTORY_TOUCH_RUNTIME_CHECK=PASS\n'
if [ -n "$staging_dev_null" ]; then
    rm -f -- "$staging_dev_null"
    staging_dev_null=
fi
printf 'LABEL=STEVE_SYSTEM / ext4 defaults 0 1\nLABEL=STEVE_BOOT /run/steve-factory/boot ext4 rw,nodev,nosuid,noexec,nofail,x-systemd.device-timeout=10s 0 2\n' > "$system/etc/fstab"

# The recovery root reuses the exact board userspace and kernel modules.
# Omit appliance deployments and writable owner directories, and select
# just the independent recovery target as its default.
rsync -aHAXx --numeric-ids \
    --exclude='/boot/*' --exclude='/home/*' --exclude='/root/*' \
    --exclude='/opt/*' --exclude='/srv/*' --exclude='/var/lib/*' \
    --exclude='/usr/local/share/caribou/cowbell' \
    --exclude='/var/log/*' --exclude='/var/cache/*' \
    --exclude='/etc/systemd/system/*' --exclude='/etc/systemd/user/*' \
    "$system/" "$recovery/"
python3 -I -B "$profile/stage-k10.py" rescue "$recovery"
printf 'LABEL=STEVE_RECOVERY / ext4 defaults 0 1\n' > "$recovery/etc/fstab"
install -d -m 0755 "$recovery/usr/lib/steve-factory"
install -d -m 0700 "$recovery/var/lib/steve-factory"
install -m 0444 "$system/usr/lib/steve-factory/sd-layout.json" "$recovery/usr/lib/steve-factory/"
install -m 0644 "$profile"/factory-reset-{recovery,root,photos,media}.py "$recovery/usr/lib/steve-factory/"
install -m 0644 "$profile/factory-reset-recovery.service" "$recovery/etc/systemd/system/"
install -d -m 0755 "$recovery/etc/systemd/system/steve-factory-recovery.target.requires"
# The rescue system and embedded reset seed must carry this exact OTA sequence.
python3 -I -B - "$profile/release-version.py" "$system" "$recovery" <<'PY'
from pathlib import Path
import runpy
import sys
release = runpy.run_path(sys.argv[1])
for root in sys.argv[2:]:
    release["check"](Path(root))
PY
recovery_brand=Caribou
cat > "$recovery/etc/systemd/system/steve-factory-recovery.target" <<UNIT
[Unit]
Description=$recovery_brand Independent Factory Recovery
Requires=sysinit.target
After=sysinit.target
UNIT
ln -s ../factory-reset-recovery.service "$recovery/etc/systemd/system/steve-factory-recovery.target.requires/"
ln -s steve-factory-recovery.target "$recovery/etc/systemd/system/default.target"
install -d -m 0755 "$recovery/etc/cloud"
touch "$recovery/etc/cloud/cloud-init.disabled"

# The pinned base predates the private photo store. Match install-ssmp.py
# before both the fresh image and the reset seed inherit these permissions.
photo_store=$system/var/lib/steveos-frameos-smoke/assets
test -d "$photo_store"
test "$(realpath -e -- "$photo_store")" = "$photo_store"
chmod 0700 "$photo_store"

# Replace the pinned base's captioned slides before capturing reset media.
# Keep the existing files' numeric owner, group and mode.
for slide in 01.png 02.png; do
    target="$photo_store/$slide"
    test -f "$target"
    test ! -L "$target"
    test "$(stat -c %h "$target")" = 1
    cat "$profile/test-slides/$slide" > "$target"
done

# Store the pristine, unbooted normal root only after its final clean unmount.
python3 -I -B - "$profile/os-fixes/stage.py" "$system" "$recovery" <<'SUDOCHECK'
import runpy, sys
from pathlib import Path
def reader(directory):
    root = Path(directory).resolve(strict=True)
    def read(name):
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Unsafe sudo path")
        return path.read_bytes()
    return read
runpy.run_path(sys.argv[1])["check_rescue_sudo"](reader(sys.argv[2]), reader(sys.argv[3]))
SUDOCHECK
sync -f "$system"
umount -- "$system"
e2fsck -fn system.ext4
pristine=$recovery/usr/lib/steve-factory/pristine-root.img
cp --sparse=always -- system.ext4 "$pristine"
chmod 0400 "$pristine"
python3 -I -B - "$pristine" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

image = Path(sys.argv[1])
with image.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = image.with_suffix(".json")
manifest.write_text(json.dumps({"size": image.stat().st_size, "sha256": digest}) + "\n")
manifest.chmod(0o400)
PY
cleanup
e2fsck -fn boot.ext4
e2fsck -fn recovery.ext4
python3 -I -B "$profile/factory-reset-layout.py" "$source_image" "$base_sha" \
    boot.ext4 system.ext4 recovery.ext4 factory-reset-test.img
test "$(stat -c%s factory-reset-test.img)" -le "$card_bytes"
sha256sum factory-reset-test.img

#!/bin/sh
set -eu
test "$(id -u)" -eq 0
test "$(hostname)" = steveos
test "$(uname -rm)" = '6.6.98-sun60iw2 aarch64'
test -c /dev/fb0
input=/dev/input/by-id/usb-MultimediaLink_Inc._SiS_HID_Touch_Controller-event-if00
test -c "$input"
source_dir=$(realpath -e "$1")
target=/opt/steveos/frameos-smoke
unit_path=/etc/systemd/system/steveos-frameos-smoke.service
test ! -e "$target"
test ! -e "$unit_path"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
archive=frameos-smoke.tar.gz
dependency=libevdev2_1.13.4+dfsg-1_arm64.deb
cp -- "$source_dir/$archive" "$source_dir/$dependency" "$stage/"
cd "$stage"
cat <<'CHECKSUMS' | sha256sum -c -
f258a88d919389ff8cd49084e0eef747be020662ae2fa75ead0f095b8405c725  frameos-smoke.tar.gz
abdb9ca2f0a27d88ec16b480f346d1d6c183c59e3d071734ba8d8b9794aacfc6  libevdev2_1.13.4+dfsg-1_arm64.deb
CHECKSUMS
tar -xzf "$archive"
payload="$stage/frameos-smoke"
python3 - "$payload/frame.json" <<'PY'
import json
import sys
from pathlib import Path
p = Path(sys.argv[1])
profile = json.loads(p.read_text())
profile['assetsPath'] = '/opt/steveos/frameos-smoke/assets'
assert profile['bindHost'] == '127.0.0.1'
assert not profile['grabKeyboard']
p.write_text(json.dumps(profile) + '\n')
PY
dpkg-deb -x "$dependency" "$payload/deps"
ln -s /var/lib/steveos-frameos-smoke "$payload/state"
install -d -m 0755 /opt/steveos
cp -a -- "$payload" "$target"
cat > "$unit_path" <<'UNIT'
[Unit]
Description=SteveOS FrameOS slideshow smoke test
After=network.target

[Service]
Type=simple
User=steve
Group=steve
SupplementaryGroups=video input
WorkingDirectory=/opt/steveos/frameos-smoke
StateDirectory=steveos-frameos-smoke
Environment=FRAMEOS_CONFIG=/opt/steveos/frameos-smoke/frame.json
Environment=LD_LIBRARY_PATH=/opt/steveos/frameos-smoke/deps/usr/lib/aarch64-linux-gnu
ExecStart=/opt/steveos/frameos-smoke/frameos start
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
DevicePolicy=closed
DeviceAllow=/dev/fb0 rw
DeviceAllow=/dev/input/by-id/usb-MultimediaLink_Inc._SiS_HID_Touch_Controller-event-if00 r
Restart=on-failure
RestartSec=3s

[Install]
WantedBy=multi-user.target
UNIT
if ! systemd-analyze verify "$unit_path"; then
    echo 'The unit is installed but was not enabled. See verifier output.' >&2
    exit 1
fi
systemctl daemon-reload
systemctl enable --now steveos-frameos-smoke.service
systemctl status --no-pager steveos-frameos-smoke.service

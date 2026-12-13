#!/bin/sh
set -eu
test "$(id -u)" -eq 0
test "$(hostname)" = steveos
service=steveos-frameos-smoke.service
profile=/opt/steveos/frameos-smoke/frame.json
backup=/opt/steveos/frameos-smoke/frame.pre-display-test.json
dropin=/etc/systemd/system/steveos-frameos-smoke.service.d
helper=/usr/local/libexec/steveos-smoke-vt
test -f "$profile" && test ! -e "$backup"
test ! -e "$dropin/20-console.conf" && test ! -e "$helper"
test "$(cat /sys/class/tty/tty0/active)" = tty1
systemctl is-active --quiet "$service"
cp -a -- "$profile" "$backup"
install -d -m 0755 /usr/local/libexec "$dropin"
cat > "$helper" <<'PY'
#!/usr/bin/python3
import fcntl
import os
import sys

with open("/dev/tty1", "r+b", buffering=0) as console:
    mode = {"graphics": 1, "text": 0}[sys.argv[1]]
    fcntl.ioctl(console, 0x4B3A, mode)
    if mode == 0:
        os.write(console.fileno(), b"\x1b[?25h")
PY
chmod 0755 "$helper"
cat > "$dropin/20-console.conf" <<'UNIT'
[Service]
DeviceAllow=/dev/tty1 rw
ExecStartPre=+/usr/local/libexec/steveos-smoke-vt graphics
ExecStopPost=+/usr/local/libexec/steveos-smoke-vt text
UNIT
python3 - "$profile" <<'PY'
import json, os, secrets, sys, tempfile
from pathlib import Path
path = Path(sys.argv[1])
profile = json.loads(path.read_text())
assert profile.get("bindHost") == "127.0.0.1"
profile["frameAccessKey"] = secrets.token_hex(32)
with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
    os.fchmod(tmp.fileno(), 0o640)
    os.fchown(tmp.fileno(), 0, path.stat().st_gid)
    json.dump(profile, tmp)
os.replace(tmp.name, path)
PY
chgrp steve "$profile"
systemctl daemon-reload
if ! systemctl mask --now getty@tty1.service || ! systemctl restart "$service"; then
    mv -- "$backup" "$profile"
    rm -- "$dropin/20-console.conf" "$helper"
    systemctl unmask getty@tty1.service
    systemctl daemon-reload
    systemctl start getty@tty1.service
    systemctl restart "$service"
    exit 1
fi
systemctl is-active "$service"

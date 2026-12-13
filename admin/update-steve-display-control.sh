#!/bin/sh
set -eu
test "$(id -u)" -eq 0 || { echo "Run with sudo."; exit 1; }
BASE=/srv/frameos/tools
LIB=/usr/local/libexec
MODULEDIR="$LIB/steve-display-management"
SCHED="$LIB/steve-display-schedule.py"
SERVICE=/etc/systemd/system/steve-display-schedule.service
WATCH=/etc/systemd/system/steve-display-control.path
for directory in /usr/local "$LIB" /etc/systemd/system; do
  test ! -L "$directory"
  test "$(stat -c %U "$directory")" = root
  test -z "$(find "$directory" -maxdepth 0 -perm /022 -print)"
done
for target in "$SCHED" "$LIB/steve-brightness" "$SERVICE"; do
  test ! -L "$target"
  test "$(stat -c %U "$target")" = root
  test -z "$(find "$target" -maxdepth 0 -perm /022 -print)"
done
echo "ea28a4ec560bcb2d08a06750f80225396338450e34751761705d4edc2f93a369  $SCHED" | sha256sum -c -
echo "750e064062ee2113e7b8f82642467b97b9d138f6c18f724586d79aa0d79c747f  $LIB/steve-brightness" | sha256sum -c -
for target in "$MODULEDIR" "$WATCH"; do
  if test -e "$target" || test -L "$target"; then
    echo "STOP: existing target needs review: $target"; exit 1
  fi
done
test -f /usr/share/zoneinfo/America/Chicago
BACKUP=$(mktemp -d /root/steve-display-control-backup.XXXXXX)
cp -p "$SCHED" "$BACKUP/scheduler.py"
cp -p "$SERVICE" "$BACKUP/schedule.service"
rollback() {
  result=$?
  trap - EXIT HUP INT TERM
  if test "$result" -ne 0; then
    systemctl stop steve-display-control.path steve-display-schedule.timer steve-display-schedule.service || true
    systemctl disable steve-display-control.path || true
    cp -p "$BACKUP/scheduler.py" "$SCHED"
    cp -p "$BACKUP/schedule.service" "$SERVICE"
    rm -f "$WATCH" "$MODULEDIR/display_control.py" /run/steve-display-control/status.json
    rmdir "$MODULEDIR" 2>/dev/null || true
    systemctl daemon-reload
    systemctl start steve-display-schedule.timer
    systemctl start steve-display-schedule.service
    echo "ROLLBACK: restored the previous automatic schedule. Backup: $BACKUP"
  fi
  exit "$result"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
systemctl stop steve-display-schedule.timer steve-display-schedule.service
install -d -o root -g root -m 0755 "$MODULEDIR"
install -o root -g root -m 0644 "$BASE/steve-display-control-module.py" "$MODULEDIR/display_control.py"
install -o root -g root -m 0755 "$BASE/steve-display-control-root.py" "$SCHED"
echo "d4a9c78603aac6c266e234e42f31874c73213e09a2a05f52f952679ca5f94767  $MODULEDIR/display_control.py" | sha256sum -c -
echo "fc6c24635ad048b89fba41f8158038322ad2559dd54003d9b7aaf8c4e8a1ceca  $SCHED" | sha256sum -c -
cat > "$SERVICE" <<'SERVICE_UNIT'
[Unit]
Description=Steve Display Schedule Check
After=local-fs.target frameos.service
Wants=frameos.service

[Service]
Type=oneshot
User=root
Group=root
Environment=TZ=America/Chicago
Environment=PATH=/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steve-display-schedule.py
TimeoutStartSec=20
RuntimeDirectory=steve-display-control
RuntimeDirectoryMode=0755
RuntimeDirectoryPreserve=yes
ReadWritePaths=/run/steve-display-control
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectKernelLogs=true
ProtectControlGroups=true
ProtectClock=true
RestrictSUIDSGID=true
LockPersonality=true
RestrictRealtime=true
RestrictAddressFamilies=AF_UNIX
ReadOnlyPaths=/srv/frameos/current /srv/frameos/state/steve5150/app /usr/local/libexec
InaccessiblePaths=/srv/assets /mnt/transfer
DevicePolicy=closed
DeviceAllow=/dev/disp rw
SERVICE_UNIT
cat > "$WATCH" <<'PATH_UNIT'
[Unit]
Description=Apply Steve phone display requests promptly

[Path]
PathChanged=/srv/frameos/state/steve5150/app/display_control.json
PathChanged=/srv/frameos/state/steve5150/app/display_schedule.json
Unit=steve-display-schedule.service

[Install]
WantedBy=multi-user.target
PATH_UNIT
chown root:root "$SERVICE" "$WATCH"
chmod 0644 "$SERVICE" "$WATCH"
systemd-analyze verify "$SERVICE" "$WATCH"
TZ=America/Chicago /usr/bin/python3 -I -B "$SCHED" --dry-run
systemctl daemon-reload
systemctl start steve-display-schedule.service
systemctl enable --now steve-display-control.path
systemctl start steve-display-schedule.timer
systemctl is-active steve-display-control.path steve-display-schedule.timer
/usr/bin/python3 -I - <<'CHECK'
import json, time
from pathlib import Path
s=json.loads(Path('/run/steve-display-control/status.json').read_text())
assert s['capabilityVersion']==1 and s['applied'] is True
assert s['bootId']==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
assert 0 <= time.time()-s['updatedAt'] <= 150
print('PASS: helper confirmed the scheduled screen state.')
CHECK
trap - EXIT HUP INT TERM
echo "PASS: Phone screen controls active; rollback backup: $BACKUP"

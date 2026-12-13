#!/bin/sh
set -eu
test "$(id -u)" -eq 0 || { echo "Run this installer with sudo."; exit 1; }

BASE=/srv/frameos/tools
LIB=/usr/local/libexec
SCHED="$LIB/steve-display-schedule.py"
BRIGHT="$LIB/steve-brightness"
SERVICE=/etc/systemd/system/steve-display-schedule.service
TIMER=/etc/systemd/system/steve-display-schedule.timer

test ! -L "$LIB"
test "$(stat -c %U /usr/local)" = root
test -f /usr/share/zoneinfo/America/Chicago
test -f /srv/frameos/state/steve5150/app/display_schedule.json

for target in "$SCHED" "$BRIGHT" "$SERVICE" "$TIMER"; do
  if test -e "$target" || test -L "$target"; then
    echo "STOP: existing target requires review: $target"
    exit 1
  fi
done

install -d -o root -g root -m 0755 "$LIB"
install -o root -g root -m 0755 "$BASE/steve-display-schedule-root.py" "$SCHED"
install -o root -g root -m 0755 /bin/brightness "$BRIGHT"
echo "ea28a4ec560bcb2d08a06750f80225396338450e34751761705d4edc2f93a369  $SCHED" | sha256sum -c -
echo "750e064062ee2113e7b8f82642467b97b9d138f6c18f724586d79aa0d79c747f  $BRIGHT" | sha256sum -c -

cat > "$SERVICE" <<'UNIT'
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
ExecStart=/usr/bin/python3 -I /usr/local/libexec/steve-display-schedule.py
TimeoutStartSec=20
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
UNIT

cat > "$TIMER" <<'UNIT'
[Unit]
Description=Run Steve display sleep/wake schedule

[Timer]
OnBootSec=30s
OnUnitActiveSec=60s
AccuracySec=2s
Unit=steve-display-schedule.service

[Install]
WantedBy=timers.target
UNIT

chown root:root "$SERVICE" "$TIMER"
chmod 0644 "$SERVICE" "$TIMER"
systemd-analyze verify "$SERVICE" "$TIMER"
TZ=America/Chicago /usr/bin/python3 -I "$SCHED" --dry-run
systemctl daemon-reload
systemctl start steve-display-schedule.service
systemctl enable --now steve-display-schedule.timer
systemctl is-active steve-display-schedule.timer
systemctl list-timers steve-display-schedule.timer --no-pager
echo "PASS: Steve's Chicago-time display schedule is active."

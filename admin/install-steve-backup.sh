#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
test "$(id -u)" -eq 0
for directory in /usr/local/libexec /etc/systemd/system; do
 test ! -L "$directory"
 test "$(stat -c %U "$directory")" = root
 test -z "$(find "$directory" -maxdepth 0 -perm /022 -print)"
done
for target in /usr/local/libexec/steve-backup.py /etc/systemd/system/steve-backup.service /etc/systemd/system/steve-backup.timer; do
 if test -e "$target" || test -L "$target"; then echo "STOP: existing backup target needs review.";exit 1;fi
done
test ! -L /srv/frameos/steve5150/backups
test "$(stat -c %U /srv/frameos/steve5150/backups)" = sonic
test "$(stat -c %a /srv/frameos/steve5150/backups)" = 700
rollback() {
 result=$?
 trap - EXIT HUP INT TERM
 if test "$result" -ne 0; then
  systemctl disable --now steve-backup.timer || true
  systemctl stop steve-backup.service || true
  rm -f /usr/local/libexec/steve-backup.py /etc/systemd/system/steve-backup.service /etc/systemd/system/steve-backup.timer
  systemctl daemon-reload
  echo "ROLLBACK: backup units removed; existing recovery bundles retained."
 fi
 exit "$result"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
install -o root -g root -m 0644 /srv/frameos/tools/steve-backup.py /usr/local/libexec/steve-backup.py
echo "e26367b925fef5fd15e6df0bf57b2cd5531ac2a778c8378931f87bd4ae6fade9  /usr/local/libexec/steve-backup.py" | sha256sum -c -
cat > /etc/systemd/system/steve-backup.service <<'SERVICE'
[Unit]
Description=Steve private recovery backup
After=local-fs.target
[Service]
Type=oneshot
User=sonic
Group=sonic
ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/steve-backup.py create
UMask=0077
Nice=19
IOSchedulingClass=idle
TimeoutStartSec=30min
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX
CapabilityBoundingSet=
ReadWritePaths=/srv/frameos/steve5150/backups
SERVICE
cat > /etc/systemd/system/steve-backup.timer <<'TIMER'
[Unit]
Description=Nightly Steve recovery backup
[Timer]
OnCalendar=*-*-* 03:15:00 America/Chicago
Persistent=yes
RandomizedDelaySec=5min
Unit=steve-backup.service
[Install]
WantedBy=timers.target
TIMER
chown root:root /etc/systemd/system/steve-backup.service /etc/systemd/system/steve-backup.timer
chmod 0644 /etc/systemd/system/steve-backup.service /etc/systemd/system/steve-backup.timer
systemd-analyze verify /etc/systemd/system/steve-backup.service /etc/systemd/system/steve-backup.timer
systemctl daemon-reload
systemctl start steve-backup.service
systemctl enable --now steve-backup.timer
systemctl is-active steve-backup.timer
trap - EXIT HUP INT TERM
echo "PASS: nightly private backups active; newest seven verified bundles retained."
echo "Disable with: sudo systemctl disable --now steve-backup.timer"

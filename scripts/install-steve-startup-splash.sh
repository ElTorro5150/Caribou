#!/bin/sh
set -eu
base=/mnt/frameos/experiments/ssmp-polish-20261020/scripts
helper=/usr/local/libexec/steve-startup-splash.py
unit=/etc/systemd/system/steve-startup-splash.service
test ! -e "$helper" && test ! -L "$helper"
test ! -e "$unit" && test ! -L "$unit"
printf '%s\n' \
 'd02983bdbd96f81b5e8e66eab3c5b29d43842ad7a8958026f0065c7245e584a3  /mnt/frameos/experiments/ssmp-polish-20261020/scripts/steve-startup-splash.py' \
 '0e7906208e6c3a431def672db331cc8fdaa44248da6a08ad90906ff4c5e754fd  /mnt/frameos/experiments/ssmp-polish-20261020/scripts/steve-startup-splash.service' \
 'ec055d9eed651dfdd1de3ce255520c661a72b9445af0c67c32155307ba60106b  /srv/frameos/steve5150/app/steve5150/static/startup-splash.bgra' | sha256sum --status -c -
systemd-analyze verify "$base/steve-startup-splash.service"
if [ "${1:-}" = --check ]; then
    /usr/bin/python3 "$base/steve-startup-splash.py" --check
    echo 'PASS: splash installer preflight; no system files changed'
    exit 0
fi
test "$#" -eq 0
test "$(id -u)" -eq 0
test -d /usr/local/libexec && test ! -L /usr/local/libexec
test -d /etc/systemd/system && test ! -L /etc/systemd/system
created_helper=no
created_unit=no
rollback() {
    systemctl disable steve-startup-splash.service >/dev/null 2>&1 || true
    if [ "$created_unit" = yes ]; then rm -f -- "$unit"; fi
    if [ "$created_helper" = yes ]; then rm -f -- "$helper"; fi
    systemctl daemon-reload
}
trap rollback EXIT
install -o root -g root -m 0755 "$base/steve-startup-splash.py" "$helper"
created_helper=yes
install -o root -g root -m 0644 "$base/steve-startup-splash.service" "$unit"
created_unit=yes
printf '%s\n' \
 'd02983bdbd96f81b5e8e66eab3c5b29d43842ad7a8958026f0065c7245e584a3  /usr/local/libexec/steve-startup-splash.py' \
 '0e7906208e6c3a431def672db331cc8fdaa44248da6a08ad90906ff4c5e754fd  /etc/systemd/system/steve-startup-splash.service' | sha256sum --status -c -
systemctl daemon-reload
systemctl enable steve-startup-splash.service
test "$(systemctl is-enabled steve-startup-splash.service)" = enabled
trap - EXIT
echo 'PASS: startup splash enabled for the next boot; runs as sonic before FrameOS'
echo 'No reboot, live framebuffer write, Tailscale installation, firmware or kernel change'
echo 'Disable: sudo systemctl disable steve-startup-splash.service'

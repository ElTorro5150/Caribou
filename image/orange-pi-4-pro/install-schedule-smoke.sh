#!/bin/sh
set -eu
test "$(id -u)" -eq 0
test "$(hostname)" = steveos
test "$(uname -rm)" = '6.6.98-sun60iw2 aarch64'
systemctl is-active --quiet steveos-frameos-smoke.service
test -c /dev/dri/card0
test -c /dev/input/by-id/usb-MultimediaLink_Inc._SiS_HID_Touch_Controller-event-if00
home=/home/steve
runtime=/opt/steveos/frameos-smoke
libexec=/usr/local/libexec
units=/etc/systemd/system
libdrm=libdrm2_2.4.124-2_arm64.deb
for path in "$runtime/drm" "$libexec/steve-display-management" "$libexec/steve-hdmi-power" \
    "$libexec/steve-display-schedule.py" "$libexec/steve-touch-schedule.py" \
    "$libexec/steve-touch-wake.py" "$units/steve-display-schedule.service" \
    "$units/steve-display-schedule.timer" "$units/steve-touch-wake.service" \
    /etc/steveos/display-schedule.json; do
    test ! -e "$path" && test ! -L "$path"
done
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
cd "$stage"
cp -- "$home/schedule-source-review.tar.gz" "$home/frameos-smoke/$libdrm" .
sha256sum -c <<'SUMS'
e3a6cb63d24da15918d98d2e6894bcba24080aec4564da7ebcf1e4fd8c33382d  schedule-source-review.tar.gz
b535506630bb6a9a616bc07caf3b29915f980d8c3437852fb96ea64fb1a8a3f8  libdrm2_2.4.124-2_arm64.deb
SUMS
tar --no-same-owner -xzf schedule-source-review.tar.gz
dpkg-deb -x "$libdrm" drm
install -d -m 0755 "$libexec/steve-display-management" /etc/steveos
cp -a -- drm "$runtime/"
install -m 0644 steve5150/display_control.py steve5150/touch_wake.py "$libexec/steve-display-management/"
install -m 0644 admin/steve-display-schedule.py admin/steve-touch-schedule.py admin/steve-touch-wake.py "$libexec/"
install -m 0755 image/orange-pi-4-pro/steve-hdmi-power.py "$libexec/steve-hdmi-power"
install -m 0644 image/orange-pi-4-pro/*.service deploy/steve5150/steve-display-schedule.timer "$units/"
printf '%s\n' '{"enabled":false,"wakeTime":"07:30","sleepTime":"19:30","timezone":"America/Chicago"}' > /etc/steveos/display-schedule.json
chmod 0644 /etc/steveos/display-schedule.json
systemd-analyze verify "$units/steve-display-schedule.service" "$units/steve-touch-wake.service" "$units/steve-display-schedule.timer"
systemctl daemon-reload
systemctl enable --now steve-touch-wake.service steve-display-schedule.timer
systemctl start steve-display-schedule.service
cat /run/steve-display-control/status.json

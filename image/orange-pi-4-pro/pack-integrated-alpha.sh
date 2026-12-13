#!/bin/sh
set -eu
test "$#" -eq 3
base=$(realpath -e "$1")
inputs=$(realpath -e "$2")
out=$(realpath -m "$3")
test -f "$base" && test ! -e "$out" && test ! -L "$out"
printf '%s  %s\n' 002327b700e125e019d3140c4e8497a6ff4fe6ec4e2e4acd2d07dfc192959f49 "$base" | sha256sum -c -
cp --sparse=always -- "$base" "$out"
loop=$(losetup --find --show --offset 33554432 "$out")
mnt=$(mktemp -d)
cleanup() {
    if mountpoint -q "$mnt/dev/null"; then umount "$mnt/dev/null"; fi
    if mountpoint -q "$mnt"; then umount "$mnt"; fi
    losetup -d "$loop"
    rmdir "$mnt"
}
trap cleanup EXIT
uuid=$(cat /proc/sys/kernel/random/uuid)
tune2fs -U "$uuid" "$loop"
mount "$loop" "$mnt"
sed -i "s/^rootdev=.*/rootdev=UUID=$uuid/" "$mnt/boot/orangepiEnv.txt"
grep -Fx "rootdev=UUID=$uuid" "$mnt/boot/orangepiEnv.txt"
printf 'UUID=%s / ext4 defaults 0 1\n' "$uuid" > "$mnt/etc/fstab"
# Use the image's systemd version. An offline image may lack the devtmpfs
# node needed for the getty mask, so supply it only for verification.
null_stub=no
if [ ! -e "$mnt/dev/null" ]; then
    touch "$mnt/dev/null"
    mount --bind /dev/null "$mnt/dev/null"
    null_stub=yes
fi
python3 "$inputs/assemble-integrated-alpha.py" "$mnt" "$inputs"
set --
if [ -f "$mnt/usr/lib/systemd/system/NetworkManager.service" ]; then
    set -- NetworkManager.service
fi
if [ -f "$mnt/etc/systemd/system/steveos-portal.service" ]; then
    set -- "$@" steveos-portal.service steveos-portal-browser.service
    chroot "$mnt" /usr/bin/chromium --version
fi
chroot "$mnt" /usr/bin/systemd-analyze --man=no verify "$@" steveos-restore-identity.service steveos-menu-power.socket steveos-menu-power@.service ssh.service steveos-owner-setup.service steveos-frameos-smoke.service steveos-init-frameos-profile.service steve-touch-wake.service steve-display-schedule.service steve-display-schedule.timer > "$inputs/target-unit-verify.log" 2>&1
if grep -Ei 'ordering cycle|bad unit file|Failed to' "$inputs/target-unit-verify.log"; then
    exit 1
fi
if [ "$null_stub" = yes ]; then
    umount "$mnt/dev/null"
    rm -- "$mnt/dev/null"
fi
chroot "$mnt" /bin/sh -n /usr/local/libexec/steveos-owner-setup
chroot "$mnt" /bin/sh -n /usr/local/bin/poweroff
chroot "$mnt" /bin/sh -n /usr/local/bin/reboot
chroot "$mnt" /usr/sbin/visudo -c
chroot "$mnt" /usr/bin/sudo -n -l -U steve /usr/bin/systemctl poweroff
chroot "$mnt" /usr/bin/passwd -S steve | grep -E '^steve L '
test ! -e "$mnt/var/lib/steveos/owner-ready"
grep -Fx 'ConditionPathExists=/var/lib/steveos/owner-ready' "$mnt/etc/systemd/system/steveos-frameos-smoke.service"
dir=/opt/steveos/frameos-smoke
chroot "$mnt" /usr/bin/env FRAMEOS_CONFIG="$dir/frame.json" LD_LIBRARY_PATH="$dir/deps/usr/lib/aarch64-linux-gnu" "$dir/frameos" check
chroot "$mnt" /usr/bin/env LD_LIBRARY_PATH="$dir/deps/usr/lib/aarch64-linux-gnu" /usr/bin/ldd "$dir/drivers/evdev.so" | grep -F 'libevdev.so.2 => /opt/'
chroot "$mnt" /usr/bin/ldd "$dir/drm/usr/lib/aarch64-linux-gnu/libdrm.so.2" > "$inputs/libdrm-ldd.txt"
if grep -q 'not found' "$inputs/libdrm-ldd.txt"; then exit 1; fi
test -f "$mnt/lib/modules/6.6.98-sun60iw2/updates/steveos/hid-multitouch.ko"
grep -Fx 'alias hid:b*g0004v*p* hid_multitouch' "$mnt/lib/modules/6.6.98-sun60iw2/modules.alias"
umount "$mnt"
e2fsck -fn "$loop"
cmp -n 33554432 "$base" "$out"
sfdisk -V "$out"

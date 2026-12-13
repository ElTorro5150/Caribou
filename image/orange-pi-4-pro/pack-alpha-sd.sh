#!/bin/sh
set -eu
test "$#" -eq 4
donor=$(realpath -e "$1")
root=$(realpath -e "$2")
module=$(realpath -e "$3")
output=$(realpath -m "$4")
test ! -e "$output"
test -s "$root/etc/debian_version"
test "$(stat -c %s "$donor")" = 5398069248
printf '%s  %s\n' 11b6a5378308220ae6f4fdcfe710d3a197bc6bdc2c6595e2210c72b1c17b24e2 "$donor" | sha256sum -c -
printf '%s  %s\n' d057597b03d504f04bee8cd40f4b40bf1e4bf20cac016ed7fe8075c328085249 "$module" | sha256sum -c -
release=6.6.98-sun60iw2
offset=33554432
size=$((5398069248 - offset))
donor_mount=$(mktemp -d)
source_loop=
target_loop=
cleanup() {
    if mountpoint -q "$donor_mount"; then umount "$donor_mount"; fi
    if [ -n "$source_loop" ]; then losetup -d "$source_loop"; fi
    if [ -n "$target_loop" ]; then losetup -d "$target_loop"; fi
    rmdir "$donor_mount"
}
trap cleanup EXIT
source_loop=$(losetup --find --show --read-only --offset "$offset" --sizelimit "$size" "$donor")
mount -t ext4 -o ro,noload "$source_loop" "$donor_mount"
install -d "$root/boot" "$root/lib/modules" "$root/lib/firmware"
for file in boot.scr uImage uInitrd uInitrd-"$release" config-"$release" dtb dtb-"$release" orangepiEnv.txt; do
    cp -a "$donor_mount/boot/$file" "$root/boot/"
done
cp -a "$donor_mount/lib/modules/$release" "$root/lib/modules/"
cp -a "$donor_mount/lib/firmware/." "$root/lib/firmware/"
install -D -m 0644 "$module" "$root/lib/modules/$release/updates/steveos/hid-multitouch.ko"
depmod -b "$root" "$release"
grep -Fx 'alias hid:b*g0004v*p* hid_multitouch' "$root/lib/modules/$release/modules.alias"
uuid=$(cat /proc/sys/kernel/random/uuid)
sed -i -e "s/^rootdev=.*/rootdev=UUID=$uuid/" -e 's/^bootlogo=.*/bootlogo=false/' "$root/boot/orangepiEnv.txt"
grep -Fx "rootdev=UUID=$uuid" "$root/boot/orangepiEnv.txt"
printf 'UUID=%s / ext4 defaults 0 1\n' "$uuid" > "$root/etc/fstab"
test ! -s "$root/etc/machine-id"
test -z "$(find "$root/etc/ssh" -maxdepth 1 -name 'ssh_host_*' -print -quit)"
dd if="$donor" of="$output" bs=1M count=32 status=none
truncate -s 5398069248 "$output"
target_loop=$(losetup --find --show --offset "$offset" --sizelimit "$size" "$output")
mkfs.ext4 -q -F -L SteveOS -U "$uuid" -b 4096 -O '^64bit,^metadata_csum,^metadata_csum_seed,^orphan_file' -d "$root" "$target_loop"
e2fsck -fn "$target_loop"

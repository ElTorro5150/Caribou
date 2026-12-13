#!/bin/sh
set -eu
test "$#" = 2
source=$(realpath -e "$1")
out=$(realpath -m "$2")
test ! -e "$out" && test ! -L "$out"
printf '%s  %s\n' c8e440916236722c3bb00fe88c98ef9887862e7619932df5c38c93aeb5e032d4 "$source" | sha256sum -c -
cp --sparse=always -- "$source" "$out"
python3 "$(dirname "$0")/disable-uboot-splash.py" "$out"
cmp -n 16793600 "$source" "$out"
root=$(mktemp -d)
loop=$(losetup --find --show --offset 33554432 "$out")
trap 'if mountpoint -q "$root"; then umount "$root"; fi; losetup -d "$loop"; rmdir "$root"' EXIT
uuid=$(cat /proc/sys/kernel/random/uuid)
tune2fs -U "$uuid" "$loop"
mount "$loop" "$root"
config="$root/boot/orangepiEnv.txt"
grep -Fx bootlogo=false "$config"
grep -Fx verbosity=1 "$config"
sed -i -e 's/^verbosity=1$/verbosity=7/' -e "s/^rootdev=.*/rootdev=UUID=$uuid/" "$config"
grep -Fx verbosity=7 "$config"
grep -Fx "rootdev=UUID=$uuid" "$config"
printf 'UUID=%s / ext4 defaults 0 1\n' "$uuid" > "$root/etc/fstab"
test ! -e "$root/var/lib/steveos/owner-ready"
test ! -e "$root/var/lib/steveos/ssh-identity-restore/identity.tar"
test -z "$(find "$root/etc/ssh" -maxdepth 1 -name 'ssh_host_*' -print -quit)"
umount "$root"
e2fsck -fn "$loop"
sfdisk -V "$out"

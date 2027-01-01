#!/bin/sh
set -eu

if [ "$#" -ne 3 ]; then
    printf 'Usage: %s HEADERS_DEB NEW_OUTPUT_DIRECTORY CROSS_COMPILE_PREFIX\n' "$0" >&2
    exit 2
fi

headers=$(realpath -e "$1")
output=$2
cross_compile=$3
case "$cross_compile" in
    */*) cross_compile="$(realpath -e "$(dirname -- "$cross_compile")")/$(basename -- "$cross_compile")" ;;
esac
release=6.6.98-sun60iw2
stable_commit=92d8838b168bf8ed26c1ac4cc2704287f121cb75

check_hash() {
    printf '%s  %s\n' "$1" "$2" | sha256sum --check --status -
}

test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
check_hash 0e327c90f28f8d839aa2d57d9584dd204b3c1f572c24939590a12728a2d2f5d1 "$headers"
compiler=$("${cross_compile}gcc" -v 2>&1)
printf '%s\n' "$compiler" | grep -Fq 'gcc version 11.2.1 20220111 (GNU Toolchain for the Arm Architecture 11.2-2022.02 (arm-11.14))'

umask 077
mkdir -- "$output"
output=$(realpath -e "$output")
dpkg-deb -x "$headers" "$output/headers"
kernel="$output/headers/usr/src/linux-headers-$release"
check_hash 496b843f53923a4d623ced063ac1ec32f925cb9f9a474526094b1496cf6f37e7 "$kernel/.config"
check_hash 0798a46bb71d9d04709ed88fd523fd0cc5dd849475947dd6d4634bf607290cc6 "$kernel/Module.symvers"
test "$(cat "$kernel/include/config/kernel.release")" = "$release"

module_dir="$output/driver"
mkdir -- "$module_dir"
# Keep the exact board headers, but use the maintained 6.6.166 drivers.
here=$(dirname -- "$(realpath -e "$0")")
upstream="https://raw.githubusercontent.com/gregkh/linux/$stable_commit"
source_file() {
    local_file=${1##*/}
    if test -f "$here/$local_file"; then
        cp -- "$here/$local_file" "$module_dir/$local_file"
    elif test -f "$here/../../build/$local_file"; then
        cp -- "$here/../../build/$local_file" "$module_dir/$local_file"
    else
        curl --fail --silent --show-error --location --proto '=https' \
            "$upstream/$1" -o "$module_dir/$local_file"
    fi
    check_hash "$2" "$module_dir/$local_file"
}

check_hash fc41866b762831ee161f3d5f28126438bd4c00daaef9cfe5eefa4d94a1b4670c "$kernel/include/linux/ptr_ring.h"
source_file drivers/net/tun.c 7d9cc346e622ba475f59a8c9e6caaf4dd264940aeceac2edc52b362067e16b94
source_file include/linux/ptr_ring.h ac71358454778c8777e60c1e4e277880b48fcf0bdf531982540949dc315dd461
# The vendor skb_array.h still requires the older helper. Import only
# the new stable BH helper into this translation unit and leave the
# vendor ring layout and APIs untouched.
python3 -I -B - "$module_dir" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
source = root / 'tun.c'
upstream = (root / 'ptr_ring.h').read_bytes()
start = upstream.index(b'static inline int ptr_ring_resize_multiple_bh(')
end = upstream.index(b'\n}', start) + 2
helper = upstream[start:end]
anchor = b'#include <linux/proc_fs.h>\n'
credit = b'\n/* Linux v6.6.166 include/linux/ptr_ring.h (GPL-2.0-or-later),\n * Copyright (C) 2016 Red Hat, Inc. Retain the board header for other users. */\n'
source.write_bytes(source.read_bytes().replace(anchor, anchor + credit + helper + b'\n'))
PY
check_hash 1cc116c04dd904192be60bf353dce11d544677cd800275d8ce3b273b63cb0c55 "$module_dir/tun.c"
grep -Fqx '# CONFIG_TUN is not set' "$kernel/.config"
# Select TUN declarations for this module while using the shipped kernel ABI.
printf 'obj-m := tun.o\nCFLAGS_tun.o := -DCONFIG_TUN_MODULE=1\n' > "$module_dir/Makefile"

make -C "$kernel" M="$module_dir" ARCH=arm64 CROSS_COMPILE="$cross_compile" modules
module="$module_dir/tun.ko"
"${cross_compile}strip" --strip-debug "$module"
test -z "$(modinfo -F depends "$module")"
test "$(modinfo -F name "$module")" = tun
test "$(modinfo -F vermagic "$module")" = "$release SMP preempt mod_unload aarch64"
"${cross_compile}readelf" -h "$module" | grep -Eq 'Machine:[[:space:]]+AArch64$'
modinfo -F alias "$module" | grep -Fqx 'devname:net/tun'
(
    cd "$module_dir"
    sha256sum tun.ko
) > "$output/SHA256SUMS"
modinfo "$module" > "$output/modinfo.txt"
printf 'Orange Pi TUN module: %s\n' "$module"

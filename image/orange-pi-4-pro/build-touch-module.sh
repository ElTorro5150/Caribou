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
stable_commit=9247f4e6573a4d05fe70c3e90dbd53da26e8c5cb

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
origin="https://raw.githubusercontent.com/gregkh/linux/$stable_commit/drivers/hid"
curl --fail --silent --show-error --location "$origin/hid-multitouch.c" -o "$module_dir/hid-multitouch.c"
curl --fail --silent --show-error --location "$origin/hid-ids.h" -o "$module_dir/hid-ids.h"
check_hash 08164dc384153f0109c20652aa3e44f6aa5136e0d5b767bb8c384bc4ae4aff2c "$module_dir/hid-multitouch.c"
check_hash 1de79a5d8a5152c579e3a763c0201bc1faa87d3d2fa499b6447748e209e65653 "$module_dir/hid-ids.h"
printf 'obj-m := hid-multitouch.o\n' > "$module_dir/Makefile"

make -C "$kernel" M="$module_dir" ARCH=arm64 CROSS_COMPILE="$cross_compile" modules
module="$module_dir/hid-multitouch.ko"
test "$(modinfo -F name "$module")" = hid_multitouch
test "$(modinfo -F vermagic "$module")" = "$release SMP preempt mod_unload aarch64"
readelf -h "$module" | grep -Eq 'Machine:[[:space:]]+AArch64$'
modinfo -F alias "$module" | grep -Fqx 'hid:b*g0002v*p*'
modinfo -F alias "$module" | grep -Fqx 'hid:b*g0004v*p*'
(
    cd "$module_dir"
    sha256sum hid-multitouch.ko
) > "$output/SHA256SUMS"
modinfo "$module" > "$output/modinfo.txt"
printf 'Orange Pi touch test module: %s\n' "$module"

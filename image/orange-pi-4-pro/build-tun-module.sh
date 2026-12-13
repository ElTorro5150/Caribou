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
origin="https://raw.githubusercontent.com/gregkh/linux/$stable_commit/drivers/net/tun.c"
curl --fail --silent --show-error --location "$origin" -o "$module_dir/tun.c"
check_hash 90159eb4d1b1c571ebf3b4fef3b5b8ee00c503aba75ffbb18b2e35f76ce0307b "$module_dir/tun.c"
grep -Fqx '# CONFIG_TUN is not set' "$kernel/.config"
# Select TUN declarations for this module while using the shipped kernel ABI.
printf 'obj-m := tun.o\nccflags-y += -DCONFIG_TUN_MODULE=1\n' > "$module_dir/Makefile"

make -C "$kernel" M="$module_dir" ARCH=arm64 CROSS_COMPILE="$cross_compile" modules
module="$module_dir/tun.ko"
test "$(modinfo -F name "$module")" = tun
test "$(modinfo -F vermagic "$module")" = "$release SMP preempt mod_unload aarch64"
"${cross_compile}readelf" -h "$module" | grep -Eq 'Machine:[[:space:]]+AArch64$'
modinfo -F alias "$module" | grep -Fqx 'devname:net/tun'
(
    cd "$module_dir"
    sha256sum tun.ko
) > "$output/SHA256SUMS"
modinfo "$module" > "$output/modinfo.txt"
printf 'Orange Pi TUN test module: %s\n' "$module"

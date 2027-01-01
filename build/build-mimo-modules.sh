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

indir=$(dirname -- "$(realpath -e "$0")")/mimo
(cd "$indir" && sha256sum -c SHA256SUMS)
mkdir -- "$output/driver" "$output/result"
cp "$indir/"*.c "$indir/"*.h "$indir/Makefile" "$output/driver/"
make -j3 -C "$kernel" M="$output/driver" ARCH=arm64 CROSS_COMPILE="$cross_compile" modules
for name in drm_shmem_helper udl; do
    obj="$output/driver/$name.ko"
    test "$(modinfo -F name "$obj")" = "$name"
    test "$(modinfo -F vermagic "$obj")" = "$release SMP preempt mod_unload aarch64"
    "$cross_compile"readelf -h "$obj" | grep -E 'Machine: +AArch64'
    "$cross_compile"strip --strip-debug -o "$output/result/$name.ko" "$obj"
done
test "$(modinfo -F depends "$output/result/udl.ko")" = drm_shmem_helper
test -z "$(modinfo -F depends "$output/result/drm_shmem_helper.ko")"
(cd "$output/result" && sha256sum *.ko)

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

check_hash 73ea33876ce16e8def341bc83eabaa25e6bcd0761f09175059cfe801ab80b002 "$kernel/include/linux/hid.h"
source_file drivers/hid/hid-multitouch.c 351f3951da669375fb41edf7b859cfcef4ab5b6dc4863b74f02d21fc7012b236
source_file drivers/hid/hid-ids.h b5f26a4cad9f1e773694d10702295a060bf01961ce3c58c9dbbcd5d0789479f4
# The vendor HID core accepts only a five-argument raw event call.
# Check exact buffer length and report identity before invoking it.
python3 -I -B - "$module_dir/hid-multitouch.c" <<'PY'
from pathlib import Path
import sys
source = Path(sys.argv[1])
data = source.read_text()
data = data.replace(
    "/* The report ID in the request and the response should match */",
    """/* The board core lacks the buffer length argument. Accept only a complete
		 * response for exactly this report, with the same numbered layout.
		 */""")
data = data.replace("if (report->id != buf[0]) {", """if (!size || ret != size || report->id >= HID_MAX_IDS ||
		    !!report->id != !!hdev->report_enum[HID_FEATURE_REPORT].numbered ||
		    hdev->report_enum[HID_FEATURE_REPORT].report_id_hash[report->id] != report ||
		    report->id != buf[0]) {""")
source.write_text(data.replace("size, size, 0);", "size, 0);"))
PY
check_hash 5fd5aa2dc30d3f84bca43f3c36298388a16cd500ecb94228245616f10325ff81 "$module_dir/hid-multitouch.c"
printf 'obj-m := hid-multitouch.o\n' > "$module_dir/Makefile"

make -C "$kernel" M="$module_dir" ARCH=arm64 CROSS_COMPILE="$cross_compile" modules
module="$module_dir/hid-multitouch.ko"
"${cross_compile}strip" --strip-debug "$module"
test -z "$(modinfo -F depends "$module")"
test "$(modinfo -F name "$module")" = hid_multitouch
test "$(modinfo -F vermagic "$module")" = "$release SMP preempt mod_unload aarch64"
"${cross_compile}readelf" -h "$module" | grep -Eq 'Machine:[[:space:]]+AArch64$'
modinfo -F alias "$module" | grep -Fqx 'hid:b*g0002v*p*'
modinfo -F alias "$module" | grep -Fqx 'hid:b*g0004v*p*'
(
    cd "$module_dir"
    sha256sum hid-multitouch.ko
) > "$output/SHA256SUMS"
modinfo "$module" > "$output/modinfo.txt"
printf 'Orange Pi touch module: %s\n' "$module"

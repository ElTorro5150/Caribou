#!/bin/bash
set -euo pipefail
scratch=/mnt/steve-factory-build
old=$scratch/.touch-runtime-build
sources=$1
caribou=$scratch/touch-runtime-setup-hid
dest=$scratch/touch-runtime-setup-hid-pointer-half-steps
test "$(hostname)" = steve-image-build
case "$sources" in "$scratch"/.setup-hid-runtime.*/sources) ;; *) exit 2 ;; esac
test -s "$sources/frameos/src/drivers/shared/evdev.nim"
test ! -e "$dest"
work=$(mktemp -d "$scratch/.pointer-driver.XXXXXX")
base=$work/base
mkdir "$base" "$work/link" "$work/output"
mount -o loop,ro,noload "$scratch/caribou-beta-1.3/out/system.ext4" "$base"
trap 'umount "$base"; rmdir "$base"' EXIT
driver=frameos/src/drivers/evdev/evdev.nim
tar -xf "$old/frameos-source.tar" -C "$work" "$driver"
git -C "$work" apply --check /root/frameos-evdev-half-steps.patch
git -C "$work" apply /root/frameos-evdev-half-steps.patch
ln -s "$base/opt/steveos/frameos-smoke/deps/usr/lib/aarch64-linux-gnu/libevdev.so.2" "$work/link/libevdev.so"
export old sources work driver
unshare --mount --propagation private /bin/bash <<'BUILD'
set -euo pipefail
mount --bind "$work/$driver" "$sources/$driver"
export PATH="$old/tools/nim-installed/bin:$old/tools:$PATH"
export XDG_CACHE_HOME="$old/cache" XDG_DATA_HOME="$old/home/.local/share" TMPDIR="$work"
export NIMBLE_DIR="$old/home/.nimble"
cd "$sources/frameos"
nim-arm64 compile --app:lib -d:useMalloc -d:frameosDriverLibrary -d:release --opt:size     "--passL:-L$work/link" "--nimcache:$work/nimcache" "--out:$work/output/evdev.so" src/drivers/shared/evdev.nim
BUILD
readelf -h "$work/output/evdev.so" | grep -Eq 'Machine:[[:space:]]+AArch64'
readelf -d "$work/output/evdev.so" | grep -F '[libevdev.so.2]'
cat >"$work/probe.c" <<'C'
#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    void *driver = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!driver) { fputs(dlerror(), stderr); return 1; }
    return dlclose(driver) != 0;
}
C
aarch64-linux-gnu-gcc "$work/probe.c" -o "$work/probe" -ldl
qemu-aarch64-static -L "$base" -E "LD_LIBRARY_PATH=$base/opt/steveos/frameos-smoke/deps/usr/lib/aarch64-linux-gnu"     "$work/probe" "$work/output/evdev.so"
for file in frameos frameos-opi-touch-latency.patch FRAMEOS-LICENSE; do
    cp -p "$caribou/$file" "$work/output/$file"
done
install -m 0644 /root/frameos-evdev-half-steps.patch "$work/output/frameos-evdev-hotplug.patch"
python3 - "$caribou" "$work/output" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
old, output = map(Path, sys.argv[1:])
manifest = json.loads((old / "BUILD.json").read_text())
files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in output.iterdir()}
assert files["frameos"] == manifest["binarySha256"]
retained = dict(manifest["retainedDriverHashes"])
assert files["evdev.so"] != retained.pop("evdev.so")
manifest.update(retainedDriverHashes=retained, files=files,
                evdevHotplugPatchSha256=files["frameos-evdev-hotplug.patch"], verifiedAarch64Evdev=True)
(output / "BUILD.json").write_text(json.dumps(manifest, indent=2) + "\n")
PY
mv -T -- "$work/output" "$dest"
printf 'POINTER_DRIVER_READY=%s\n' "$dest"

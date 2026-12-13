#!/bin/bash
set -euo pipefail
old=/mnt/steve-factory-build/.touch-runtime-build
prior=/mnt/steve-factory-build/touch-runtime
work=$PWD
test "$(hostname)" = steve-image-build
test "$(findmnt -n -o LABEL -T "$work")" = steve-factory-wo
case "$work" in /mnt/steve-factory-build/.setup-hid-runtime.*) ;; *) exit 2 ;; esac
cp -a --reflink=auto "$old/sources" "$work/sources"
git -C "$work/sources" apply --reverse "$prior/frameos-opi-touch-latency.patch"
git -C "$work/sources" apply --check "$work/setup-hid.patch"
git -C "$work/sources" apply "$work/setup-hid.patch"
export PATH="$old/tools/nim-installed/bin:$old/tools/node-v22.14.0-linux-x64/bin:$old/tools:$PATH"
export NIMBLE_DIR="$old/home/.nimble"
cd "$work/sources/frameos"
version=2026.9.23-steve-d553cc9a-opi-setup-hid
make build SKIP_DRIVER_LIBRARIES=1 COMPILATION_MODE=precompiled NIM=nim-arm64 FRAMEOS_VERSION="$version"
readelf -h build/frameos | grep -Eq 'Machine:[[:space:]]+AArch64'
mkdir "$work/base" "$work/verified"
image=/mnt/steve-factory-build/caribou-beta-1.2-64gb/out/system.ext4
mount -o loop,ro,noload "$image" "$work/base"
trap 'umount "$work/base"' EXIT
test "$(qemu-aarch64-static -L "$work/base" build/frameos --version)" = "$version"
qemu-aarch64-static -L "$work/base" build/frameos check
install -m 0755 build/frameos "$work/verified/frameos"
install -m 0644 "$work/setup-hid.patch" "$work/verified/frameos-opi-touch-latency.patch"
install -m 0644 "$prior/FRAMEOS-LICENSE" "$work/verified/"
python3 - "$prior" "$work/verified" "$version" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

prior, output = map(Path, sys.argv[1:3])
manifest = json.loads((prior / "BUILD.json").read_text())
files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
         for path in sorted(output.iterdir())}
assert files["frameos"] != manifest["binarySha256"]
manifest.update(
    buildProfile="Orange Pi 4 Pro framebuffer runtime with setup HID cursor",
    touchLatencyPatchSha256=files["frameos-opi-touch-latency.patch"],
    binarySha256=files["frameos"],
    frameosVersion=sys.argv[3],
    verifiedAarch64Cli=True,
    hardwareTested=False,
    files=files,
)
(output / "BUILD.json").write_text(json.dumps(manifest, indent=2) + "\n")
PY
printf 'SETUP_HID_ARM64_RUNTIME_VERIFIED %s\n' "$work/verified"

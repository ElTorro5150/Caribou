#!/bin/bash
set -euo pipefail

scratch=/mnt/steve-factory-build
work=$scratch/.touch-runtime-build
stage=$scratch/touch-runtime
test "$(hostname)" = steve-image-build
test "$(uname -m)" = x86_64
test "$(findmnt -n -o LABEL "$scratch")" = steve-factory-wo
test ! -e "$stage"
test "$PWD" = "$work"
sha256sum -c inputs.sha256
printf '%s  %s\n' c05fec26c979dc0dc404fc76e8a83408556ee84513729a80181a3f16045defbc frameos-source.tar | sha256sum -c -

mkdir -p sources tools home cache tmp
export XDG_CACHE_HOME=$work/cache XDG_DATA_HOME=$work/home/.local/share TMPDIR=$work/tmp
export NIMBLE_DIR=$work/home/.nimble PNPM_HOME=$work/home/pnpm COREPACK_HOME=$work/cache/corepack
source=$work/sources
tar -xf frameos-source.tar -C "$source"
git -C "$source" apply --check "$work/frameos-opi-touch-latency.patch"
git -C "$source" apply "$work/frameos-opi-touch-latency.patch"

test "$(sha256sum startup-scenes.nim | cut -d' ' -f1)" = 505fc6efe7ba1251a55beb8c66ff470cdd77352531a729d421caee96c23ea421
install -m 644 startup-scenes.nim "$source/frameos/src/scenes/scenes.nim"
install -m 644 frameos-build-profile.json "$source/frameos/frame.json"
printf '{"scenes":[],"defaultSceneId":""}\n' > "$source/frameos/scenes.json"

nim_archive=debian-bookworm-amd64/nim-2.2.4.tar.gz
nim_sha=$(awk -v path="$nim_archive" '$2 == path {print $1}' "$source/.github/nim-prebuilt.sha256")
test "$nim_sha" = 80f921e711e0002e71c212212599f0a1f35e6b6a57960321db9b244e954ab526
curl -fL --retry 3 "https://archive.frameos.net/prebuilt-deps/$nim_archive" -o nim.tar.gz
printf '%s  nim.tar.gz\n' "$nim_sha" | sha256sum -c -
tar -xzf nim.tar.gz -C tools
nim_bundle=$work/tools/nim-2.2.4
nim_root=$work/tools/nim-installed
mkdir -p "$nim_root/bin"
cp -a "$nim_bundle/nim/." "$nim_root/"
cp -a "$nim_bundle/bin/." "$nim_root/bin/"
test -x "$nim_root/bin/nim"
test -s "$nim_root/lib/system.nim"

node_version=22.14.0
node_archive=node-v$node_version-linux-x64.tar.xz
curl -fL --retry 3 "https://nodejs.org/dist/v$node_version/SHASUMS256.txt" -o node.sha256
curl -fL --retry 3 "https://nodejs.org/dist/v$node_version/$node_archive" -o "$node_archive"
awk -v name="$node_archive" '$2 == name {print}' node.sha256 | sha256sum -c -
tar -xJf "$node_archive" -C tools
export PATH="$nim_root/bin:$work/tools/node-v$node_version-linux-x64/bin:$work/tools:$PATH"
ln -sf "$(command -v aarch64-linux-gnu-gcc)" tools/aarch64-elf-gcc
cat > tools/nim-arm64 <<'WRAPPER'
#!/bin/sh
command=$1
shift
exec nim "$command" --os:linux --cpu:arm64 "$@"
WRAPPER
chmod 0755 tools/nim-arm64
nim --version
node --version
aarch64-linux-gnu-gcc --version | head -1

cd "$source"
corepack pnpm --version
corepack pnpm install --frozen-lockfile

cd "$source/frameos"
nimble install -d -y
nimble setup
python3 tools/install_prebuilt_quickjs.py --target debian-bookworm-arm64
readelf -h quickjs/libquickjs.a | grep 'Machine:' | sort -u
version=2026.9.23-steve-d553cc9a-opi-touch
make build SKIP_DRIVER_LIBRARIES=1 COMPILATION_MODE=precompiled NIM=nim-arm64 FRAMEOS_VERSION="$version"
readelf -h build/frameos | grep -Eq 'Machine:[[:space:]]+AArch64'
readelf -d build/frameos | grep '(NEEDED)'
target_root=/mnt/steve-factory-source
target_device=$(readlink -f /dev/disk/by-id/virtio-stevefactorybase-part1)
test "$(blockdev --getro "$target_device")" = 1
mountpoint -q "$target_root" || mount -o ro,noload "$target_device" "$target_root"
test "$(findmnt -n -o SOURCE "$target_root")" = "$target_device"
findmnt -n -o OPTIONS "$target_root" | tr ',' '\n' | grep -qx ro
test "$(qemu-aarch64-static -L "$target_root" build/frameos --version)" = "$version"
qemu-aarch64-static -L "$target_root" build/frameos check

partial=$work/verified-output
mkdir "$partial"
install -m 0755 build/frameos "$partial/frameos"
install -m 0644 "$work/frameos-opi-touch-latency.patch" "$partial/"
install -m 0644 "$source/LICENSE" "$partial/FRAMEOS-LICENSE"
python3 - "$partial" "$work" "$version" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import sys

output, work = map(Path, sys.argv[1:3])
version = sys.argv[3]

def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()

build = {
    "schema": 1,
    "buildProfile": "Orange Pi 4 Pro framebuffer runtime with 25 ms input and render polling",
    "upstream": "https://github.com/FrameOS/frameos",
    "upstreamCommit": "c4aa43beae820167b46eda60ea605ce26f61af05",
    "correspondingLocalRevision": "d553cc9a4ec6ee8c8a0f22310f0cd2051211d699",
    "sourceArchiveSha256": digest(work / "frameos-source.tar"),
    "touchLatencyPatchSha256": digest(output / "frameos-opi-touch-latency.patch"),
    "binarySha256": digest(output / "frameos"),
    "startupRegistrySha256": digest(work / "startup-scenes.nim"),
    "baselineRuntimeSha256": "5cd2e9594eb8e9f0af4f70f888176fb70f913ddc0b327f5ca871547f40105259",
    "frameosVersion": version,
    "compiler": subprocess.check_output(["aarch64-linux-gnu-gcc", "-dumpfullversion"], text=True).strip(),
    "verifiedAarch64Cli": True,
    "hardwareTested": False,
    "retainedDriverHashes": {
        "evdev.so": "5246c1bc4751e3dc0069d05851ffcf6e3564cbcb7d1de4aa9778a31f3833654b",
        "frameBuffer.so": "18e68be454e492f85f4eb23559e21224f6c264621744e31c2f28e16172c801b0",
    },
    "files": {path.name: digest(path) for path in sorted(output.iterdir())},
}
(output / "BUILD.json").write_text(json.dumps(build, indent=2) + "\n", encoding="utf-8")
PY
sync -f "$partial"
mv -T -- "$partial" "$stage"
printf 'ARM64_TOUCH_RUNTIME_VERIFIED %s\n' "$(sha256sum "$stage/frameos" | cut -d' ' -f1)"

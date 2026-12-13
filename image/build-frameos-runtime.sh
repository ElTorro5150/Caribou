#!/bin/bash
# Native ARM64 public-source build, inside a disposable Debian Bookworm container.
set -euo pipefail
appliance=$(realpath "$1")
source_root=$(realpath "$2")
output_root=$3
test "$(uname -m)" = aarch64
test "$(. /etc/os-release; echo "$VERSION_CODENAME")" = bookworm
test "$(git -C "$source_root" rev-parse HEAD)" = c4aa43beae820167b46eda60ea605ce26f61af05
test -z "$(git -C "$source_root" status --porcelain)"
test ! -e "$output_root"
mkdir -p "$output_root"
printf '%s  %s\n' 3b76f309a0dc3ee3019e5da9a866dbec580470c529cef7dca622eaa07290ec09 "$appliance/patches/frameos-protocol-a-touch.patch" | sha256sum -c -
git -C "$source_root" apply --index "$appliance/patches/frameos-protocol-a-touch.patch"
test "$(git -C "$source_root" write-tree)" = 7283ebed49f8bbb59594a19bc344476cde0d868c

nim_target=debian-bookworm-arm64/ nim_archive=nim-2.2.4.tar.gz
nim_key="${nim_target}${nim_archive}"
expected=$(awk -v key="$nim_key" '$2 == key {print $1}' "$source_root/.github/nim-prebuilt.sha256")
test "${#expected}" = 64
mkdir -p /opt/steve-nim-download /opt/steve-nim
curl --fail --location --retry 3 "https://archive.frameos.net/prebuilt-deps/$nim_key" -o /opt/steve-nim-download/nim.tar.gz
printf '%s  %s\n' "$expected" /opt/steve-nim-download/nim.tar.gz | sha256sum -c -
tar -xzf /opt/steve-nim-download/nim.tar.gz -C /opt/steve-nim-download
rm -rf /opt/steve-nim-download/nim-2.2.4/nim/bin
cp -a /opt/steve-nim-download/nim-2.2.4/bin /opt/steve-nim/
cp -a /opt/steve-nim-download/nim-2.2.4/nim/. /opt/steve-nim/
export PATH="/opt/steve-nim/bin:$PATH"
nim --version
nimble --version
# nim.cfg's architecture-specific executable alias must resolve to native GCC.
ln -s /usr/bin/gcc /usr/local/bin/aarch64-elf-gcc
cd "$source_root"
cp "$appliance/image/frameos-build-profile.json" frameos/frame.json
printf '{"scenes":[],"defaultSceneId":""}\n' > frameos/scenes.json
python3 "$appliance/image/prepare_runtime_scenes.py" "$source_root" "$appliance" > "$output_root/startup-scene.json"
pnpm install --frozen-lockfile
cd frameos
nimble install -d -y
nimble setup
# Driver builds copy a self-contained source subtree; prepare its cached frontend
# assets and QuickJS in the complete original tree before making that copy.
FRAMEOS_ROOT_DIR=. python3 tools/makeapploaders.py
nimble assets -y
nimble build_quickjs --silent
make build COMPILATION_MODE=precompiled FRAMEOS_VERSION=2026.9.23-steve-d553cc9a
test -s build/frameos
test -s build/drivers/evdev.so
test -s build/drivers/frameBuffer.so
readelf -h build/frameos | grep -q 'Machine:.*AArch64'
nim c -r --out:build/test-protocol-a src/drivers/evdev/tests/test_translate.nim
# Compile the actual generated registry, not a Python copy of its selection.
cat > src/test_steve_startup_registry.nim <<'NIM'
import scenes/scenes
import frameos/types
import tables, options
doAssert defaultSceneId.isSome()
doAssert defaultSceneId.get().string == "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
doAssert not getExportedScenes().hasKey("default".SceneId)
echo "CLEAN_SLIDESHOW_STARTUP_REGISTRY_PASS_NO_DEMONSTRATION"
NIM
nim c -r --out:build/test-steve-startup-registry src/test_steve_startup_registry.nim
cp src/scenes/scenes.nim "$output_root/startup-scenes.nim"
build/frameos --help > "$output_root/frameos-help.txt"
cp build/frameos "$output_root/"
mkdir "$output_root/drivers"
cp build/drivers/evdev.so build/drivers/frameBuffer.so "$output_root/drivers/"
cp "$source_root/LICENSE" "$output_root/FRAMEOS-LICENSE"
cp "$source_root/frameos/nimble.lock" "$output_root/nimble.lock"
dpkg-query -W -f='${Package}\t${Version}\n' > "$output_root/build-packages.tsv"
python3 - "$output_root" "$expected" <<'PY'
import hashlib, json, pathlib, subprocess, sys
out = pathlib.Path(sys.argv[1])
payload = {
 'schema': 1,
 'upstream': 'https://github.com/FrameOS/frameos',
 'upstreamCommit': 'c4aa43beae820167b46eda60ea605ce26f61af05',
 'patchedSourceTree': '7283ebed49f8bbb59594a19bc344476cde0d868c',
 'correspondingLocalRevision': 'd553cc9a4ec6ee8c8a0f22310f0cd2051211d699',
 'nimArchiveSha256': sys.argv[2],
 'buildProfile': 'fresh non-enrolled SonicPad; no owner configuration',
 'hardwareTested': False, 'imageReady': False,
 'startupScene': json.loads((out/'startup-scene.json').read_text()),
 'files': {},
}
for item in sorted(out.rglob('*')):
 if item.is_file():
  payload['files'][str(item.relative_to(out))] = hashlib.sha256(item.read_bytes()).hexdigest()
(out/'BUILD.json').write_text(json.dumps(payload, indent=2)+'\n')
PY
echo SOURCE_BUILT_RUNTIME_COMPLETE_NOT_HARDWARE_TESTED

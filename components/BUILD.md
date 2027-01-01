# Kernel and Go build notes

This directory contains build inputs and notices for Caribou 27.01.01 Beta, build 1. The package inventory covers the active system. The [recovery comparison](recovery-elf.tsv) covers regular ELF files and has narrower scope. See the [source inventory](../docs/SOURCE.md) for the limits of this collection.

## Kernel reconstruction


Use a disposable, unprivileged Linux x86-64 working directory on a case-sensitive filesystem. Provide the exact [Orange Pi kernel archive](https://github.com/orangepi-xunlong/linux-orangepi/tree/20ff82334eb2e634b465da3933e0677bc423603d) identified below. A Git export from another revision needs a fresh comparison. Use GCC Arm 11.2-2022.02 x86_64-aarch64-none-linux-gnu (archive SHA-256 52dbac3eb71dbe0916f60a8c5ab9b7dc9b66b3ce513047baa09fae56234e53f3), GNU make, a working native compiler and standard kernel build prerequisites. Installation also needs kmod and U-Boot tools. See [build dependency inventory](kernel/build-deps.tsv) for the supplemental package digests. Preserve the Linux COPYING file, LICENSES tree, authors and change notices.

For R5C start with an empty build directory in a disposable Linux guest. Set PKG to the absolute directory containing this file, SRC to the pinned Linux tarball, and CROSS_COMPILE to the absolute toolchain prefix. The K13 config records a build without pahole, and BTF stays disabled. Retain the supplied Cedar source and library inputs for the separate codec review. Their presence does not settle redistribution.

```bash
set -euo pipefail
: "${PKG:?}" "${SRC:?}" "${CROSS_COMPILE:?}"
echo "08ec297f54dd38fddb07185d28903d9b4a06ff41e35ac253647907dbdec55826  $SRC" | sha256sum -c -
export ARCH=arm64 LC_ALL=C LOCALVERSION=-sun60iw2-caribou.k13 CROSS_COMPILE
export KBUILD_BUILD_USER=caribou KBUILD_BUILD_HOST=kernel-lab KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='Tue Dec 29 19:55:00 UTC 2026'
base="$PWD"
src="$base/linux"
obj="$base/obj"
mkdir linux obj staging
tar --no-same-owner --strip-components=1 -xzf "$SRC" -C linux
cp -R "$PKG/kernel/external" .
(cd linux
 for series in k10 k11 k12-network k13; do
   for f in "$PKG/kernel/$series/"*.patch; do patch -F0 --forward --batch -p1 < "$f"; done
 done
 sha256sum -c "$PKG/kernel/k13-final.sha256"
 patch -F0 --batch --forward -p1 < "$PKG/kernel/k11-rc1.patch")
cp "$PKG/kernel/k13.config" "$obj/.config"
make -C linux O="$obj" olddefconfig
cmp "$obj/.config" "$PKG/kernel/k13.config"
codec=bsp/drivers/ve/cedar-ve/codec
mkdir -p "$obj/$codec"
cp -a "$src/$codec/Makefile" "$src/$codec/lib" "$obj/$codec/"
make -j8 -C linux O="$obj" Image modules
make -j8 -C linux O="$obj" dtbs
make -C linux O="$obj" INSTALL_MOD_STRIP=1 INSTALL_MOD_PATH="$base/staging" modules_install
(cd external/drivers
 k="$src" bash prepare.sh
 for f in "$PKG/kernel/external-tun/"*.patch; do patch -F0 --forward --batch -p1 < "$f"; done)
for sub in drivers usb; do make -j4 -C linux O="$obj" M="$base/external/$sub" modules; done
rel=6.6.98-sun60iw2-caribou.k13
test "$(cat "$obj/include/config/kernel.release")" = "$rel"
dest="$base/staging/lib/modules/$rel"
for pair in drivers/tun:updates drivers/hid-multitouch:updates/steveos usb/udl:updates/caribou usb/drm_shmem_helper:updates/caribou; do
 srcmod="${pair%:*}.ko"
 to="$dest/${pair#*:}"
 mkdir -p "$to"
 "${CROSS_COMPILE}strip" --strip-debug -o "$to/$(basename "$srcmod")" "external/$srcmod"
done
depmod -ae -F "$obj/System.map" -b "$base/staging" "$rel"
mkdir staging/boot
SOURCE_DATE_EPOCH=$(date -u -d "$KBUILD_BUILD_TIMESTAMP" +%s) mkimage -A arm -O linux -T kernel -C none -a 0x41000000 -e 0x41000000 -n 'Linux kernel' -d "$obj/arch/arm64/boot/Image" staging/boot/uImage
(cd staging
 tail -n +2 "$PKG/kernel/installed.tsv" | awk '{sub(/^usr\//,"",$1);print $2"  "$1}' | sha256sum -c -
 grep '  boot/uImage$' "$PKG/kernel/k13-boot.sha256" | sha256sum -c -)
```

Stop at staging. The [module table](kernel/installed.tsv) marks four modules for the initial ramdisk. Regenerate their separate indexes, preserve both boot trees and the 50 MHz board profile, then compare the [boot digests](kernel/k13-boot.sha256). The K11 baseline, config and final.sha256 are historical evidence. The complete board build, ramdisk assembly, recovery packaging and two reset paths still require an independent build and test.

## Matter

Obtain the pinned earlier dependency archive from the separate dependency cache. With a verified copy of this source archive, run the following from the repository root to rebuild the dependency archive. The helper checks both digests and refuses to overwrite a file. The three modified files are in [matter-changes](../matter-changes/). Compare the result with [the runtime hashes](../matter/matter.json). Use the original Linux ARM64 Node 24.24.0 runtime separately. Repacking uses existing dependency files and does not compile the runtime.

```bash
python3 -I -B components/matter-repack.py earlier-modules.tgz modules.tgz
```

## Go components

Use Go 1.27.5 and a verified module cache. Each application directory includes its go.mod and go.sum, the installed Go-modules list and decoded notices. The listed modules alone may omit build-only dependencies. Keep Go and transitive notices with each binary. From this directory the recorded build flags are

```bash
export CGO_ENABLED=0 GOOS=linux GOARCH=arm64 GOTOOLCHAIN=local GOENV=off GOPROXY=off
(cd go/caddy && go build -p 4 -mod=readonly -buildvcs=false -trimpath -ldflags '-s -w -buildid= -X github.com/caddyserver/caddy/v2.CustomVersion=v2.11.9-caribou1' -o ./caddy github.com/caddyserver/caddy/v2/cmd/caddy)
(cd go/tailscale && go build -p 4 -tags=osusergo,netgo -mod=readonly -buildvcs=false -trimpath -ldflags '-s -w -buildid= -X tailscale.com/version.shortStamp=1.106.6 -X tailscale.com/version.longStamp=1.106.6-caribou1' -o ./ tailscale.com/cmd/tailscale tailscale.com/cmd/tailscaled)
```

## Package and firmware notices

[Package map](active-packages.tsv) uses installed dpkg Source and Version metadata. Resolve each copyright digest to notices/by-hash and retain the common license texts in the directory containing [GPL-2](notices/usr/share/common-licenses/GPL-2). The empty Tailscale digest is covered by [the embedded Go notices](go/tailscale/Go-notices.txt). For each exact upstream revision collect the signed .dsc and all files it names, validate with trusted Debian keys and SHA-256, then extract with dpkg-source -x. Overlay local changes and preserve the actual build scripts. Check binary-only rebuilds, derivatives, documentation, app runtimes and files outside dpkg separately. [Debian distribution guidance](https://www.debian.org/CD/vendors/legal) explains the source obligation. A list of package names cannot provide source by itself.

Retain all five texts next to [the firmware inventory](firmware/inventory.tsv). Review every HOLD row against exact bytes and the intended device before distribution. Maintain notices in both roots and the reset seed. The original boot chain, radio eligibility, full application source and relinking proof remain under review.

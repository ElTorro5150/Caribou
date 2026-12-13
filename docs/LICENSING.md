# Licensing

Caribou and Steve source contributions in this repository are licensed under GNU
AGPL version3 only (`AGPL-3.0-only`), except where a file or component has an
existing different license notice. See [LICENSE](../LICENSE).

The source license does not
relicense third-party code, packages, firmware, images, artwork or dependencies.
FrameOS-derived work retains its upstream AGPL terms and copyright notices.
Linux, Debian packages, Tailscale, Codex CLI, terminal assets and other bundled
components retain their respective licenses and attribution. The appliance
image is not represented as having one blanket license for every component.

The FrameOS upstream revision used by the build contains the
[AGPLv3 license](https://raw.githubusercontent.com/FrameOS/frameos/c4aa43beae820167b46eda60ea605ce26f61af05/LICENSE).
The license includes corresponding-source requirements when covered binaries
are conveyed and source-offer requirements for modified covered network
software. Keeping a repository private does not waive applicable recipient
or network-user rights. Private use is not an obligation to publish the whole
repository to everyone.


## Component notes

The source snapshot was assembled on December 13, 2026. The runtime source under upstream/frameos is derived from FrameOS. Caribou changes the input driver, event handling, scenes and application behavior. Original notices are retained. See the upstream LICENSE and the pinned revision under build. The example remote configuration and test-only key fixtures are excluded. Some developer tooling and historical tests are not part of the public snapshot.

The Caribou program uses [matter.js](https://github.com/project-chip/matter.js) and [node-qrcode](https://github.com/soldair/node-qrcode). See the lockfile for dependency versions and license metadata. The terminal bundle contains ble.sh with the license files from its distribution. The source for the Linux TUN driver has its own kernel license. See build/tun.c and the board-specific module build scripts. Font notices are in upstream/frameos/assets/copied/fonts. The Debian logo has [separate terms](DEBIAN_LOGO.md). Project artwork is separate from the code license.

The Orange Pi vendor trees for [Linux 6.6.98](https://github.com/orangepi-xunlong/linux-orangepi/tree/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f) and [U-Boot](https://github.com/orangepi-xunlong/u-boot-orangepi/tree/b791be842935b27268ae3d00e943a9075495f30a) are references. An exact source match for the packaged board firmware has not been established. No blanket redistribution clearance is implied.

## Orange Pi module sources and notices

The two additional kernel modules come from the [stable Linux tree at commit 9247f4e6](https://github.com/gregkh/linux/tree/9247f4e6573a4d05fe70c3e90dbd53da26e8c5cb). See [the Linux license](../build/COPYING.linux), [touch driver](../build/hid-multitouch.c), [HID IDs](../build/hid-ids.h) and [TUN driver](../build/tun.c). The [touch](../build/build-touch-module.sh) and [TUN](../build/build-tun-module.sh) scripts pin the headers, compiler and source digests. Both require the original 1.0.8 ARM64 headers package and an isolated x86-64 cross-build environment.

The ARM64 package used for remote access is Tailscale 1.104.2. See the [Tailscale license](../build/LICENSE.tailscale) and [upstream source](https://github.com/tailscale/tailscale/tree/v1.104.2). The package SHA-256 is `a093315c34ac7ee1a898b4f2eef4f117f860136dfb8dfbb92a02ca8f7f27c36e`.

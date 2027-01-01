# Source inventory and build status

This collection is for reviewing and developing Caribou. The complete microSD image cannot yet be rebuilt from these files alone. For installation, see the [microSD guide](INSTALL.md).

## R5C · 27.01.01 Beta, build 1

R5C incorporates both [renderer changes](RENDERER.md#r5c-changes). The [R5C comparison](../components/r5c-checks.json) covers the saved microSD image, including the reset seed. Use the [source list](../components/r5c-provenance.tsv) to identify the origin of each member and SHA256SUMS to check all member digests. Provenance lists and SHA256SUMS exclude themselves from their own hashes. Authenticate the archive before using any tools from it.

The [dependency inventory](../components/source-companions.json) lists hashes for three separately retained build archives. They are not included in this download. The first two contain the Debian inputs. The third holds the Go modules and Linux source. These archives are separate from the six download files used by the SD reader. The original Matter dependency tarball, compiler and other build requirements still require review. The [firmware inventory](../components/firmware/inventory.tsv) records unresolved terms. No complete source offer or independent rebuild is claimed.

## Input history · R5B

R5C builds on R5B. This archive includes the earlier R5 and R5B changes, the shared frontend, scene inputs and the three modified Matter adapter files. The [comparison record](../components/r5b-checks.json) identifies the exact image and predecessor archives. The [panel index](panel-files.tsv), [installed kernel modules](../components/kernel/installed.tsv), [recovery ELF list](../components/recovery-elf.tsv) and [kernel patch order](../components/kernel/patch-order.tsv) apply to R5B. Scripts for earlier releases remain as historical development aids. Never run deployment or disk helpers on a live device to check this archive.

Recreate the Matter dependency archive with the [packing instructions](../components/BUILD.md#matter). The files under monitor are PC tools. The files under etc are configuration overlays for both active and recovery systems. The review diffs are for inspection only. The changes already appear in the sources.

The [Go module index](../components/go/source-inputs.tsv) and Debian index identify separate dependencies. The [frontend input list](../components/renderer/web-inputs.tsv) retains the names of the original two archive layers in its location column. The [web asset comparison](../components/renderer/web-assets.tsv) uses the embedded streams of the installed renderer. A clean web compilation remains outstanding.

## Phone panel

The [panel index](panel-files.tsv) maps each of 76 regular files from the application folder to its archive path and SHA-256. It includes the selected splash and icon files with their original metadata. The deployed `requirements.txt` is preserved as [historical text](history/requirements.txt.reference). It lists an older Pillow release. [Development requirements](../steve5150/requirements.txt) use the reviewed versions and agree with the [staging constraints](../image/ssmp-constraints.txt). Do not use the historical file to install dependencies.

The panel source already includes the screen labels and asset paths that appear after staging. The [upload handler](../steve5150/uploads.py) keeps both completed photos when an upload name collides. The [HEIF launcher](../admin/heif-converter/heif-convert) limits conversion concurrency. Updated development tests live under `validation/steve5150/tests/`. The tests installed in the panel are kept at their deployed paths. Keep these sets separate when reproducing tests.

## Board and application components

The [kernel and Go notes](../components/BUILD.md) describe the reference toolchain, patches, architecture and checks through staging. The `upstream/` tree and `patches/` retain selected FrameOS inputs and changes. The renderer, kernel, external modules, package sources, boot components and recovery system need a separate clean build and final comparison. The [component notices](LICENSING.md) explain where the inventory and license texts are stored.

The tree excludes operator records, signing credentials, personal data, executable firmware payloads and release automation. Some build scripts and tests depend on separately supplied archives, toolchains, fonts and media. The release image, signed release record and full dependency source collection are separate artifacts.

## Verify a source archive

Extract the source archive into a fresh folder. From its top level on Linux run `sha256sum -c SHA256SUMS`. This checks only the internal contents. Verify the archive against the authenticated release information before trusting it. A matching checksum does not establish a clean independent build.

## Weather service

The [standalone service module](../image/orange-pi-4-pro/steveos-weather/weather.py) goes to `/usr/local/libexec/steveos-weather/weather.py` on both systems. The [phone panel module](../steve5150/weather.py) is separate. Both use Chicago as the example location. Keep the two different implementations and regenerate Python caches with the target interpreter.

See the [renderer input map](RENDERER.md) and [recovery executable comparison](../components/recovery-elf.tsv).

## Debian source references

The [installed package map](../components/active-source-reference.tsv) records the 514 Debian package index matches and the two separately built Go packages. The [Debian source index](../components/debian-source-inputs.tsv) names the 345 exact Debian source versions and records the SHA-256, size and location of all descriptor files and accompanying inputs. Four Debian packages were matched using the November 10 archive snapshot of Debian 13.7. Treat the older release as historical evidence only.

These source references do not include the archives. Before distribution, provide the corresponding files, local modifications, dependency sources, notices and build instructions. An index match alone cannot prove which bytes were installed or whether a downstream build was modified.

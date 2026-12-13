# Orange Pi 4 Pro build notes

The released source snapshot contains the Caribou application, board staging code, FrameOS runtime source and build scripts. These instructions target the 2.0.0 Beta 2 sources. The Beta 1 image and its verification results belong to the [previous source snapshot](https://github.com/ElTorro5150/Caribou/tree/4a3e8f93de261db4035e73587f74325e234d8cdb). A clean checkout still needs external inputs. Do not run privileged scripts on a workstation or point them at a live disk.

## Source and prerequisites

* Use an isolated x86-64 Linux build VM with ARM64 user emulation, Python 3.11+, systemd utilities, tar, rsync, zstd, e2fsprogs, util-linux, GNU coreutils and binfmt support. The controller expects a serial console on loopback port 45679. The host stages input and accepts the compressed image on loopback port 45888.
* The VM needs a read-only virtio disk named stevefactorybase and a separate scratch volume named stevefactoryworkv1 with label steve-factory-wo mounted at /mnt/steve-factory-build. See the device, label, capacity and hash assertions in [the controller](../build/run-caribou-beta2.py). Use disposable storage only.
* The base is a **prepared Caribou system** with SHA-256 `475a2a609b01749906573eb3eb599879b0c2d0d5d8ca924d448401dc057b0dff`. A stock Orange Pi download will fail this check. The prepared base, cached ARM64 dependencies, boot artwork pack and complete VM are not bundled in the Git checkout.
* Inspect [the input inventory](inputs.json) for the archive names and pinned hashes. Keep input archives in Inputs/ and create an empty Artifacts/ directory. Never supply files from a deployed frame.
* Caribou uses the FrameOS revision recorded in [provenance](../build/frameos-source-provenance.json). The runtime subtree under upstream/ omits example configurations, generated scene defaults, unrelated services and test credentials. The two local [patches](../patches/) for input latency and evdev hot-plug, [scene registry](../build/startup-scenes.nim), and [build profile](../image/frameos-build-profile.json) define the runtime changes. The build scripts document the pinned source archive and its intermediate stages. The final build requires the validated touch-runtime-setup-hid-pointer-half-steps directory, including BUILD.json, on the scratch volume.
* Assemble Matter with a clean npm install from the lockfile and the ARM64 runtime listed in [the Matter instructions](../matter/README.md). The packed result belongs in Inputs/CaribouMatter18/release. No user credentials belong there.

## Final pointer driver

In the isolated builder, stage `patches/frameos-evdev-hotplug.patch` at `/root/frameos-evdev-half-steps.patch`. Run `build/build-opi-half-step-driver.sh` with the prepared setup HID sources directory as its argument. It expects the retained 1.3 system partition for the matching ARM64 libevdev, the original Nim build cache and the previous setup HID build. The script checks the VM hostname and refuses an existing output. The candidate uses the resulting pointer driver with SHA-256 `6c215151dca1d7b2c4866354bc1141d92d985d78e9b7b630d794d544db5326bc`.

## Assembly

Once the prerequisites are present, use the controller from the checkout root. Its card capacity is a test fixture. The reset code validates the actual layout and available capacity separately.

~~~sh
python3 -I -B build/run-caribou-beta2.py caribou-beta-2.0.0-Beta2 \
  --card-bytes 63864569856 --artwork Inputs/Caribou_Artwork-boot_splash_icon.zip
~~~

The builder constructs boot, system and recovery partitions. It tests owner setup and simulated reset on disposable copies, verifies the ARM64 runtime, and exports a compressed image and build log. Check both export and image digests in the log. Run the separate privacy checker on the extracted file.

~~~sh
python3 -I -B image/orange-pi-4-pro/verify-beta-image.py path/to/candidate.img
~~~

This checks allocated paths and known owner-state files. It cannot prove that deleted sectors contain no residual data. The release must come from a clean base.

## Focused checks

~~~sh
python3 -I -B tests/test-caribou-matter-menu.py
python3 -I -B image/orange-pi-4-pro/test-factory-reset-media.py
node tests/test-caribou-cowbell.mjs
node tests/test-caribou-calendar-paste.mjs
cd matter
npm ci --ignore-scripts
node --test
~~~

Run the two-controller integration test only inside an isolated network namespace as described in the Matter guide. Some Python web tests also need the packages listed under steve5150.

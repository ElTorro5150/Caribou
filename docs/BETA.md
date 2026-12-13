# Caribou 2.0.0 Beta 2

## What changed in Beta 2

This release contains source and build instructions. It has no downloadable system image. The [Smart Home menu](SMART_HOME.md#choose-distinct-names) now lets you name the screen, weather, calendar, cowbell and optional action hub. It also ignores taps in the empty space where **Pair Actions** used to appear after pairing.

The in-place update on the Orange Pi 4 Pro retained both controller pairings and the action hub after a service restart. The slideshow resumed and the editor read all five names. A canceled edit was tested without changing the household's names. The 20 selected regression suites and six Matter unit tests passed. In the isolated Linux lab, the naming test retained all five labels across a service restart and the upgrade test retained both simulated controllers. Voice recognition of new names still needs a household test. A reset of a previously installed frame uses its original recovery version.

## Hardware scope

This candidate targets Orange Pi 4 Pro A733 with HDMI and USB input. Start with removable media, keep the original boot device intact and maintain a separate backup. The in-place eMMC development setup is separate from the SD release. Raspberry Pi images, universal eMMC installation and automatic identity migration across fresh flashes are outside this beta.

## Changes since the 1.7 series

* Native Matter screen power, controller status, pause and resume, and private first-time setup codes. Google Home and Alexa controlled the same development frame and retained power control after reboot.
* Optional weather, calendar and cowbell actions. They default to off. Google Home opened weather and calendar by voice. An Echo Dot discovered a separate action hub. Alexa app and voice tests passed for all three actions, including closing the weather and calendar views by voice. Voice naming depends on the controller. The public build uses a synthesized sound.
* Wi-Fi signal display with configurable styles, per-drive status, owner setup by touch, keyboard and mouse support, phone pairing and photo uploads.
* Capacity-aware SD reset checks. The tested layout needs at least 16,336,814,080 bytes. Use a 32 GB or larger card.

## Validation boundaries

The development frame and the clean install image have different histories. The additional **Pair Actions** hub was tested with an Echo Dot. Enable actions individually in Smart Home. The personal audio used during development stays off the public image. Successful live voice control does not establish a clean installation result. Verify the SD image on a spare card before depending on it.

For a first boot, check the splash, password prompt, network connection, time zone, weather, photo upload, slideshow and touch wake. Check disabled smart home actions first. Pair one controller, share to the other, try power in each direction and repeat after reboot. Verify the temporary actions individually. Exercise reset options only on disposable data.

## Known limitations

* Native Matter uses test IDs and is experimental. Do not assume certification or universal commissioning.
* Voice actions require an awake slideshow, forecast or calendar agenda. Setup and calendar editing remain protected.
* The local HTTPS issuer must be trusted before passkeys can work. A fresh installation generates new identities.
* A public binary needs source and redistribution review for bundled components. Check the current GitHub release for binary availability.

## Beta 1 image verification on December 13, 2026

The 16,336,814,080-byte **Beta 1** SD candidate has SHA-256 `56d44f65c01e33b06eeecfb9c84fc552c44c08e65ac78de48908be17019bbed6`. This identifies the tested file even while binary distribution is pending.

* All 20 selected regression suites passed. The two-controller test covered pairing, removal, screen power, startup, pause, resume and the optional action hub. The controller upgrade test used an isolated network.
* The image builder passed both reset modes on disposable copies, owner enrollment, interrupted restore rollback, network and HEIC checks, touchscreen runtime, Wi-Fi signal, icon, Matter startup and the separate action hub. The reset tests used both the minimum layout and a simulated 63,864,569,856-byte card.
* The stored recovery root matched the active system partition byte for byte. Independent checks confirmed no preconfigured owner state. The three-volume archive unpacked to the exact image.
* The [package list](packages.tsv) covers the dpkg database. Its last column checks direct copyright paths. Following documentation symlinks resolves 523 of 524 packages. The [Tailscale notice](../build/LICENSE.tailscale) is provided separately. The [board inventory](board-components.tsv) compares selected files with the Orange Pi 4 Pro 1.0.8 Bookworm desktop donor. All 200 checked boot files and 450 firmware files matched. Differences in the vendor kernel module tree were the additional HID and TUN modules and eight generated indexes. This comparison does not establish source equivalence or redistribution rights.

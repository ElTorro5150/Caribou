# Caribou 2.0.0 Beta 1

## Hardware scope

This candidate targets Orange Pi 4 Pro A733 with HDMI and USB input. Start with removable media, keep the original boot device intact and maintain a separate backup. The in-place eMMC development setup is separate from the SD release. Raspberry Pi images, universal eMMC installation and automatic identity migration across fresh flashes are outside this beta.

## Changes since the 1.7 series

* Native Matter screen power, controller status, pause and resume, and private first-time setup codes. Google Home and Alexa controlled the same development frame and retained power control after reboot.
* Optional weather, calendar and cowbell actions. They default to off. Actual discovery and naming depend on each controller. The public build uses a synthesized sound.
* Wi-Fi signal display with configurable styles, per-drive status, owner setup by touch, keyboard and mouse support, phone pairing and photo uploads.
* Capacity-aware SD reset checks. The tested layout needs at least 16,336,814,080 bytes. Use a 32 GB or larger card.

## Validation boundaries

The development frame and the clean install image have different histories. Successful live voice control does not establish a clean installation result. Verify the SD image on a spare card before depending on it.

For a first boot, check the splash, password prompt, network connection, time zone, weather, photo upload, slideshow and touch wake. Check disabled smart home actions first. Pair one controller, share to the other, try power in each direction and repeat after reboot. Verify the temporary actions individually. Exercise reset options only on disposable data.

## Known limitations

* Native Matter uses test IDs and is experimental. Do not assume certification or universal commissioning.
* Voice actions must be used from an awake slideshow. Close a calendar event view before requesting another action.
* The local HTTPS issuer must be trusted before passkeys can work. A fresh installation generates new identities.
* A public binary needs source and redistribution review for bundled components. Check the current GitHub release for binary availability.

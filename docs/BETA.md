# Caribou 27.01.01 Beta

This beta is for the **Orange Pi 4 Pro A733** booting from microSD. Use the [installation guide](INSTALL.md) with a spare card. Raspberry Pi boards, eMMC installation and SSD installation are outside this guide.

## What to try

| Feature | First check |
| --- | --- |
| Photos | Open **Pair Device**, connect a phone on the same trusted network, upload one JPEG and wait for it in the slideshow. |
| Display | Tap to open the menu. Try **Screen Off**, then tap the display to wake it. |
| Schedule | In **Settings → Display Schedule**, choose local times, enable **Automatic Sleep / Wake**, save and reopen the screen to confirm both times. |
| Sound | Start at low volume. Try **Settings → Volume → Test Sound** with a USB speaker. See [speakerphone controls](MIMO.md). |
| Voice control | Use [Smart Home](SMART_HOME.md) if you have a compatible Matter controller. The voice commands for power operate the display. |
| Security | In **Settings → Security & Updates**, check the last result. Zero eligible packages is a valid check. Record whether any actually installed. |

## What changed in build 1

R5C adds two renderer fixes. The font parser now limits nested glyphs and their component counts. The HTTP client limits response handling and rejects invalid chunk sizes. The recovery copy includes both fixes. See the [build 1 release notes](RELEASE_NOTES.md) for the supported hardware and checks to run on your own frame.

This beta includes network and Bluetooth kernel patches, tighter photo upload limits and checks on local Matter requests. The Matter storage adapter starts SQLite in defensive mode with trusted schema and extension loading disabled. The underlying library version remains unchanged. SSH now defaults to no agent forwarding, no X11 forwarding and manual confirmation of host key changes.

The SD image combines the K13 kernel, a revised Wi-Fi driver, the original Orange Pi startup components, and updates to the graphics and web server dependencies used by the renderer. It includes Matter.js 0.18.2, resource limits for HEIF conversion and an APT startup fix for download directory permissions.

The recovery system now uses the same Debian sudo security plugin as the running system. Both reset options return the frame to setup. **Full System Reset erases your photos.** Make a separate backup first and [check what a reset keeps](INSTALL.md#recovery).

## Known limits

- The Mimo display can stay dark until Linux loads its USB driver. A glow can remain during sleep. A USB display with working video may still need a separate audio device.
- Display schedule changes can take about a minute to appear. On the first morning, check the slideshow, touch and the last security check time.
- Captive Wi-Fi portals vary. The Firefox ESR sign-in process still needs broader field testing. Keep another network option available.
- [Automatic security updates](SECURITY_UPDATES.md) apply to eligible Debian packages. Automatic delivery of Caribou system releases remains disabled. Keep an independent photo backup.

When reporting a problem include the calendar version **and** the separate build number, your board, display and steps to reproduce it. Remove private data as described in [Troubleshooting](TROUBLESHOOTING.md).

[Credits](CREDITS.md) · [Component notices](LICENSING.md)

## Checks before relying on the frame

Caribou preserves completed photos when two uploads select the same filename. Confirm that two different pictures with the same name both reach your slideshow. The HEIF converter handles one conversion at a time. Another upload can time out after waiting 25 seconds. Check your photos before retrying.

Power controls can be unavailable on the phone panel. Use **Power** on the frame for restart or shutdown. Keep the frame powered during any update. The panel’s backup count may differ from the retention policy on dedicated storage. Open a separate copy of your photos before relying on a backup.

Keep the previous card until your own installation has passed its first night. See [rollback](ROLLBACK.md) and the [component index](LICENSING.md).

## Before you share the frame

Use a trusted local network and trusted photos. Keep passkey protection enabled. Review weather and calendar settings before displaying personal information. Set your location during setup. If the frame shows Chicago as an example, replace it with your own location.

Use Settings → Security & Updates for eligible Debian packages. Updating the Caribou system itself requires a replacement image. Back up photos first and keep a working card until the new installation has been checked.

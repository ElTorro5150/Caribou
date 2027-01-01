# Caribou

Turn an **Orange Pi 4 Pro (A733)** into a touchscreen photo frame. Pair a phone on your home network, send a photo to the slideshow and set a bedtime for the display. Caribou uses [FrameOS](https://github.com/FrameOS/frameos) for rendering and scenes.

**27.01.01 Beta · build 1 · R5C** supports microSD boot on the Orange Pi 4 Pro. Read the [release notes](docs/RELEASE_NOTES.md) for this build. Only write a card after the download passes verification.

## Start here

1. Read the [beta notes](docs/BETA.md) and check [display and audio compatibility](docs/MIMO.md). Have a spare microSD card of at least 32 GB, a suitable power supply and a trusted local network ready.
2. [Verify the download and write the card](docs/INSTALL.md). The full image includes Debian and Caribou. **Writing it erases the selected card.** Keep your working card and an independent copy of your photos.
3. Start the frame and [pair your phone](docs/INSTALL.md#connect-a-phone). Try one photo, check that the menu responds to touch and set **Settings → Display Schedule → Automatic Sleep / Wake**.
4. The next morning, check **Settings → Security & Updates**. A successful check can find zero packages to install. Read [how updates work](docs/SECURITY_UPDATES.md) before relying on the schedule.

## Using your frame

| I want to… | Where to start |
| --- | --- |
| Connect a Mimo display or USB speakerphone | [Display and audio](docs/MIMO.md) |
| Use Google Home or Alexa | [Experimental Matter controls](docs/SMART_HOME.md) |
| Replace a previous beta | [Move to a new card](docs/UPGRADE.md) or [return to a working card](docs/ROLLBACK.md) |
| Recover a frame | [Reset options](docs/INSTALL.md#recovery) and [troubleshooting](docs/TROUBLESHOOTING.md) |
| Report a vulnerability | [Private reporting](SECURITY.md) |

Keep passkey protection enabled on shared networks. Automatic updates cover eligible Debian security packages. For a new Caribou system version, use a verified replacement image.

[Contributors](docs/CREDITS.md) · [Components and licensing](docs/LICENSING.md)

## Source and build information

[Source inventory](docs/SOURCE.md) | [Renderer inputs](docs/RENDERER.md) | [Build notes](components/BUILD.md) | [License](LICENSE)

The source package contains Caribou changes and selected build inputs. A complete independent rebuild requires additional materials. The [component guide](docs/LICENSING.md#r5c-notice-checks) lists the unresolved boot and radio terms. Review them before redistributing any files.

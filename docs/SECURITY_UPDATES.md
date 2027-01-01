# Caribou security and updates

## On the frame

Go to **Settings → Security & Updates**. A gold alert on the slideshow opens the same screen when an update needs a decision, a check fails or a restart is due. The phone panel (CSMP) shows status. Only the frame offers update controls.

* **Check Now** refreshes the list of Debian fixes. It leaves the installation decision unchanged.
* **Update Now** checks again and applies eligible fixes. Leave the frame powered on until installation finishes.
* **Choose Date & Time** sets one local installation time within the next 30 days. Shortcuts include half an hour, one hour and tomorrow. You can change the time again. A manual time takes priority over the normal display schedule. Caribou asks again if the local time changes or the frame misses the start by 15 minutes.
* If a restart is required, use **Power → Reboot** when ready. Caribou leaves that choice to you.

### With a display schedule

Caribou checks for security fixes once per sleep period. For example, if the display sleeps at 19:30 and wakes at 07:30, the first automatic opportunity is after 19:30 when the screen has actually gone to sleep. A fresh display report from this boot is required. A temporary wake or a backup can delay installation. The worker checks again before installing. It leaves at least 20 minutes before wake time to start, though a large update can finish later. It never interrupts a running package transaction at wake time.

### Without a display schedule

Caribou checks once a day. If updates are available, the slideshow alert lets you choose when to install. The same behavior applies to unusable sleep windows. If a scheduled screen never sleeps, the worker falls back to a check after 25 hours without a successful check. A failed check shows an alert and uses progressively longer retry delays. No automatic installation is authorized by a failed check.

## What gets updated

Automatic delivery of Caribou releases remains disabled for this beta. The existing on-frame controls and the Debian timer do not initiate a Caribou runtime update.

The automatic channel is limited to packages from the signed Debian 13 security repository for the main component. Caribou reads a dedicated package index and uses [Debian unattended-upgrades](https://manpages.debian.org/trixie/unattended-upgrades/unattended-upgrade.8.en.html). A systemd timer evaluates local state once a minute. This does not poll a server every minute. The image disables Debian's competing periodic installer and automatic restart. Boot packages, kernels, firmware and board-specific packages stay under review. The worker also defers packages that require manual decisions.

The status covers this Debian channel. The custom FrameOS renderer, bundled HEIF converter, bundled Python and Matter dependencies and board software need separate release checks and tested Caribou updates. A system reset returns the OS to the copy in the recovery image, clears the update queue and starts checks again after setup. Apply available security fixes after a reset. Keep a separate backup of irreplaceable photos.

## Reporting a problem

Use [private reporting instructions](../SECURITY.md) for a suspected vulnerability. For routine setup questions, see [Troubleshooting](TROUBLESHOOTING.md). Remove passwords, pairing codes, private URLs and photo content from any report.

## New builds

For a new Caribou release, review its release notes and installation instructions. Keep a verified backup and [test on a spare card](INSTALL.md). Installing Debian packages leaves the original system reset image unchanged.

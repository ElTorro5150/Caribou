# Install Caribou on a spare card

1. Use an Orange Pi 4 Pro A733. Start with a spare 32 GB or larger microSD. Disconnect unrelated writable media before imaging.
2. Download the checksum file and every numbered part for the same release. On Windows, open PowerShell in the download folder and compare the output of `Get-FileHash -Algorithm SHA256 *.7z.*` with the published hashes. Stop on a mismatch.
3. Keep all parts together. Open only the .001 file in 7-Zip and extract the image. Compare `Get-FileHash -Algorithm SHA256 *.img` with the image hash. Leave at least 20 GB free for extraction.
4. Writing erases the selected card. Confirm the reader and capacity before writing the extracted image in Rufus using DD mode. Wait for completion and safely eject it. Decline any Windows request to format the Linux partitions.
5. With the board off, insert the card. Connect HDMI, USB input and power. Leave eMMC and NVMe installation for a later step. This guide covers SD boot only.
6. Create a unique administrator password. Confirm it, set the frame name, select a network and time zone, then choose a weather location or skip it. Start the slideshow.

## Connect a phone

Put the phone and frame on the same trusted network. Start **Pair Device** on the frame. Use the current pairing invitation. On the phone use the exact HTTPS address shown by the frame. Entering a bare host and port may send plain HTTP and produce a protocol error.

A passkey needs trusted HTTPS. Verify the local certificate authority fingerprint against a trusted display or local shell before installing it. Do not bypass browser warnings or share the private key. On Android, a TLS error blocks WebAuthn. If pairing expires, generate a fresh invitation. Confirm an upload appears in the slideshow.

Keep passkey mode on for shared or guest networks. Home Network mode grants local users panel access without pairing. Changing that mode requires its own password. Tailscale still requires authentication.

## Recovery

Test a backup before relying on it. Keep an independent copy of your photos outside the frame. A backup kept on the device cannot cover every disk failure.

**System Reset** resets the owner account and settings while preserving photos. **Full System Reset** also erases user photos. Either can bring back the built-in demo images. Wait for the countdown, read the confirmation and leave power connected until account setup returns. Expect to set up Wi-Fi, phone trust and smart home pairing again. These steps do not securely sanitize the entire card.

When reporting a problem include the board, build, display and steps to reproduce. Never post a pairing code, private calendar URL, diagnostic dump, network credentials or owner backup.

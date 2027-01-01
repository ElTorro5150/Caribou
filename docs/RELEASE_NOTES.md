# Caribou 27.01.01 Beta · build 1

**Orange Pi 4 Pro (A733) · microSD · R5C**

This beta includes a complete bootable image. You need a spare microSD card of at least 32 GB, a suitable power supply and a display. Keep your current card and a separate backup of your photos. **Writing the image erases the selected card.**

## What changed

- The renderer limits the nesting and number of components in composite font glyphs. Its HTTP client limits response processing and rejects invalid chunk lengths. Both fixes are also in the recovery copy.
- This build uses the K13 kernel, revised Wi-Fi driver and original Orange Pi startup components. It includes USB display and audio controls, photo conversion limits and experimental smart home controls using Matter.js 0.18.2.
- The Debian security updater prepares its download directory at startup. Scheduled checks can succeed with no eligible packages. Automatic Caribou system upgrades remain disabled.

## Verify before writing a card

Follow the installation guide for this build. Keep the six download files together. Obtain the trusted verifier and the SHA-256 of the complete `approval.sd.json` independently. Stop if either is missing, if verification fails or if the extracted image hash differs from the verifier's result.

The compressed image contains 1,868,966,664 bytes and expands to 16,336,814,080 bytes. Extract it outside the download folder. Leave the source ZIP intact. You do not need a separate Orange Pi operating system image.

## What to check first

Start with Ethernet or a trusted home network. Upload one photo, open the menu by touch and confirm the time zone. To use scheduled sleep, enable **Automatic Sleep / Wake**, save the schedule and reopen it. Leave power and networking connected. The next morning check **Settings → Security & Updates** for the time, result and any required restart.

## Known limits and recovery

- A Mimo USB display can stay dark while Linux starts. A faint glow can remain during sleep. A separate speaker may be needed for audio.
- Captive Wi-Fi login varies by network. A display schedule can take about a minute to take effect.
- A System Reset preserves photos. A Full System Reset erases them. Both use the recovery copy on the current card. Check for Debian security updates again after setup.
- To return to a working card, save new photos and wait for updates to finish. Choose **Power → Shut Down**, wait for shutdown, disconnect power and reinstall the working card.

The accompanying notices and source inventory identify gaps in source coverage and unresolved terms for specific boot and radio components. Check those records before redistributing the image.

When reporting problems, include the version, build, board, display and steps to reproduce the problem. Keep photos, pairing codes, keys, network details and full logs out of public issues. Use the repository’s security policy for vulnerabilities.

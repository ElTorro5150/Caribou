# Install Caribou 27.01.01 Beta

**Orange Pi 4 Pro (A733) · R5C · build 1**

Use these steps for the complete microSD image. **Stop before writing a card** if any of the six files, the trusted verifier or the independent approval digest is missing.

## Before you start

- Use a **spare 32 GB or larger microSD card** with 512-byte logical sectors, the board’s power supply, a display and a trusted network. This procedure covers SD boot. The fixed layout uses 16,336,814,080 bytes and leaves extra capacity unallocated.
- Keep your current card and a readable backup of your photos. Disconnect unrelated drives from the PC and make sure you can identify the intended card reader.
- On Windows, allow at least 25 GB free on a local drive that supports files larger than 4 GB. Check the computer’s clock and date.

## Verify the download

The release includes **one operating system image**. The other five files let you check the release and inspect its source and notices.

1. Obtain the authenticated verifier and the full SHA-256 of the **complete `approval.sd.json` file** through an independently trusted channel. A checksum calculated from the same download cannot establish trust. The proof, internal SD record, installer and image each have different digests. Keep the verifier and instructions outside the download folder.
2. Create an empty local folder named `release` in your work folder. Save these six files directly in it with the names shown. Use ordinary files and folders. Avoid shortcuts, links, cloud sync folders and network locations.

   ```text
   approval.sd.json
   approval.sd.proof.json
   Caribou-OrangePi4Pro-27.01.01-Beta-b1.img.xz
   Caribou-OrangePi4Pro-27.01.01-Beta-b1-source.zip
   Caribou-OrangePi4Pro-27.01.01-Beta-b1-notes.md
   Caribou-OrangePi4Pro-27.01.01-Beta-b1-notices.txt
   ```

3. Run the trusted verifier on the whole folder. At the prompt, paste the independently obtained approval digest as 64 hexadecimal characters without spaces. The reference reader uses an isolated Python environment with the `cryptography` package. If you have the authenticated `verify_sd.py` in your work folder and the environment is ready, run the following commands in PowerShell from that folder.

   ```powershell
   $approval = Read-Host 'Enter the independently verified approval SHA-256'
   if ($approval -cnotmatch '\A[0-9a-fA-F]{64}\z') { throw 'Expected 64 hexadecimal digits without spaces.' }
   python -I -B .\verify_sd.py .\release --approval-sha256 $approval
   if ($LASTEXITCODE -ne 0) { throw 'Verification failed. Stop before writing the card.' }
   ```

4. Continue only after **PASS** for Caribou 27.01.01 Beta, Orange Pi 4 Pro, build 1 and two signatures. Save the **Expanded image SHA-256** it prints. The verifier checks the record, proof, four payloads and expanded image bytes. It leaves the files intact. If any check fails, stop. Check the clock, file names, independent digest and the release instructions. Never bypass a failed check.

## Extract and compare

1. Leave the six files together and unchanged. Read the verified notes and notices. Use 7-Zip to extract only the `.img.xz` archive into a separate folder named `image` beside `release`. The source ZIP stays in the release folder.
2. From the same PowerShell window, run the following command.

   ```powershell
   (Get-FileHash -Algorithm SHA256 -LiteralPath '.\image\Caribou-OrangePi4Pro-27.01.01-Beta-b1.img').Hash
   ```

3. Compare all 64 characters with **Expanded image SHA-256** from the successful verification. Uppercase and lowercase letters are equivalent. **If the file is missing or the hashes differ, stop.** Keep the extracted file protected from changes before writing it.

## Write the card and start the frame

1. Writing erases the selected card. Confirm which reader entry appears when inserting the spare. Open Rufus and check the reader, card capacity and drive letter. Stop if you cannot identify the card unambiguously. Write the extracted `.img` in DD mode if offered. Wait for completion and eject safely. Cancel any Windows prompt to format a partition.
2. With the board off, insert the card. Connect an HDMI display and a USB keyboard or see the [Mimo guide](MIMO.md). For Mimo Vue HD, use the monitor's own supply and a USB data cable in USB 2. Connect Ethernet if available and then board power.
3. Give Linux time to load the display driver. Create an administrator password. Set the frame name, network and time zone. Select or skip weather. Start the slideshow.
4. Open **Settings → Security & Updates**. For overnight updates, enable **Automatic Sleep / Wake** in **Display Schedule**, save and reopen to verify. Leave power and networking connected. Review any gold alert.
5. Check touch alignment and upload one photo before moving your collection. See [troubleshooting](TROUBLESHOOTING.md) for recovery.

## Connect a phone

Put the phone and frame on the same trusted network. Start **Pair Device** on the frame. Use the current invitation to open the Caribou Settings Management Panel (CSMP). On the phone use the exact HTTPS address shown by the frame. Entering a bare host and port may send plain HTTP and produce a protocol error.

A passkey needs trusted HTTPS. Verify the local certificate authority fingerprint against a trusted display or local shell before installing it. Do not bypass browser warnings or share the private key. On Android, a TLS error blocks WebAuthn. If pairing expires, generate a fresh invitation. Confirm an upload appears in the slideshow.

Keep passkey mode on for shared or guest networks. Home Network mode grants local users panel access without pairing. Changing that mode requires its own password. Tailscale still requires authentication.

## Recovery

Both reset options use the recovery copy on the current card. After setup, check for Debian security updates again.

Test a backup before relying on it. Keep an independent copy of your photos outside the frame. A backup kept on the device cannot cover every disk failure.

Back up before resetting. Restore Backup can recover saved photos, schedule, startup picture selection, clock and weather settings, slideshow timing and order, Wi-Fi signal display choices and names set on the frame. Keep separate recovery information for SSH, HTTPS and phone enrollment. Set up Wi-Fi, calendar access and Matter pairings separately.

**System Reset** resets the owner account and settings while preserving photos. **Full System Reset** also erases user photos. Either can bring back the built-in demo images. Wait for the countdown, read the confirmation and leave power connected until account setup returns. Expect to set up Wi-Fi, phone trust and smart home pairing again. These steps do not securely sanitize the entire card.

When reporting a problem include the board, build, display and steps to reproduce. Never post a pairing code, private calendar URL, diagnostic dump, network credentials or owner backup.

## First morning

Open **Settings → Security & Updates**. Check the date of the last completed check, the number of eligible updates and whether a restart is pending. A successful check with zero eligible updates means there was nothing to install. If a restart is required, wait for your photos to finish transferring and use **Power → Reboot**.

## Before retiring the old card

Try a photo upload, open the menu by touch and check that the correct time zone is selected. If using a schedule, observe one automatic sleep and wake. Confirm you can reach the phone controls again after a restart. Keep the original card until the new installation and a separate backup are verified. To roll back, shut down normally, wait for storage activity to stop, disconnect board power and reinstall the original card.

## Keep a fallback

Read the [known limits](BETA.md) and the [rollback procedure](ROLLBACK.md) first.

# Troubleshooting Caribou

| Symptom | What to do first |
| --- | --- |
| Windows wants to format the card | Cancel. Windows may be unable to read the Linux partitions. Eject safely. |
| Setup never appears | Check board power, card seating and the extracted image checksum. The Mimo can stay dark until Linux starts. Use the monitor's supply and a USB data cable in USB 2. |
| Photos change but touch stops, or only a cursor appears after moving USB | Leave the card in place. Try a USB keyboard to reach **Power → Shut Down**. Wait for any installation to finish first. Once shut down, disconnect board power and both Mimo power and USB for 30 seconds. Reconnect the monitor supply, USB and finally board power. Try one menu tap. If it recurs, report the cable, port and timing. |
| Screen Off leaves a glow | Some Mimo units keep the backlight lit when video stops. Check the schedule and update history separately. A faint afterimage can also outlast a slide. |
| Phone cannot pair | Use a new invitation and the exact HTTPS address shown on the frame. Check the network, clock and certificate fingerprint. Stay in passkey mode and stop if trust cannot be verified. |
| No sound | Check **Settings → Volume**, mute and speaker connections. The tested Mimo USB setup has no speaker playback endpoint. A puck’s side button may change its own sound profile. |
| A gold shield stays visible | Open **Security & Updates**. Check the message, clock, network and scheduled time. Keep power connected during an install. Restart when prompted and convenient. |
| Captive Wi-Fi login fails | Try a trusted home network or Ethernet. Avoid entering credentials on an unexpected portal. |
| A photo stalls or fails | Try a small known-good JPEG. Keep the original elsewhere. Avoid repeatedly submitting the same failing HEIC file. |

## Return to the previous card

First save new photos somewhere independent and verify the copy. When no update, reset or backup is running, use **Power → Shut Down**. Wait until shutdown completes, unplug board power and swap cards. Reconnect power and check the expected version and photos. A different installation may have a different certificate or SSH fingerprint. Verify it locally before trusting the connection. Keep the problem card intact for diagnosis.

If a normal shutdown is unavailable, leave power connected and seek assistance before changing cards. [Reset options](INSTALL.md#recovery) affect the current installation. A reset restores the recovery copy on the current card and can undo later Debian updates. To return to an older installation, use its original card.

For support, share the model, version, approximate time, steps and visible error. Keep passwords, recovery codes, private URLs, keys, pairing codes, photos and full logs private.

## The update check says Current

Look at the last check time. A successful check with zero eligible packages is normal. If a download mentions running unsandboxed as root, report the image version and warning with personal paths removed. Leave APT sandboxing and repository signature checks enabled.

## Phone power controls are unavailable

Use the **Power** menu on the frame. Wait until any backup, reset or update finishes. Never remove the card from a running system. For complete recovery steps see [rollback](ROLLBACK.md).

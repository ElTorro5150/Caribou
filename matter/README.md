# Caribou 2.0.0-Beta2 · Smart Home

Use **Settings → Smart Home** on the frame to control native Matter. The frame exposes one screen power switch. An app can show an outlet icon. This is a development accessory with test IDs, intended for an owner-controlled network. It does not require Home Assistant, a voice API key, or an open PC terminal.

## Device names

Use [Device Names](../docs/SMART_HOME.md#choose-distinct-names) to change Matter node labels. Names are local overrides stored in `/var/lib/caribou-matter/labels.json`. The screen and hub have distinct root labels. Weather, calendar and cowbell share their labels across both bridges. Changing a label preserves endpoint IDs, serial numbers, controller credentials and consent settings. Controller apps can keep their own nicknames.

## Pair the first controller

1. Finish owner setup and connect the frame to the same home network as the controller. Allow IPv6 and multicast discovery. Leave Direct Upload off while pairing.
2. Tap **Pair Smart Home**. Scan the QR with the controller app or enter the number privately. The window lasts five minutes. Cancel or leave the page to end it early. Normal startup keeps pairing closed.
3. Name the device in the controller app. Turn the screen off and on, then check that touch wake and scheduled sleep appear in the app.
4. **Pause Matter** stops native smart home control and retains the pairing. **Resume Matter** reconnects it. The pause choice persists across restarts.

For Google Home, see the [test integration requirements](https://developers.home.google.com/matter/integration/pair#pairing_restrictions). This build uses VID 0xFFF1, PID 0x8000, endpoint 1, On/Off Plug-in Unit and UDP 5540. Production certification is outstanding.

## Share with another controller

Keep the first controller paired. In Google Home, open the device settings, then **Linked Matter apps & services → Link apps & services → Use pairing code**. Use the fresh temporary code to add the Matter device in the second app. See the [Google sharing guide](https://support.google.com/googlehome/answer/13127223?hl=en) and [Echo compatibility](https://developer.amazon.com/docs/alexaplus/smarthome/matter-support). Test both directions and check both apps after a touch wake. Two simulated controllers passed this protocol test. Google Home and Alexa both controlled display power on hardware after reboot. If Alexa only sees the screen plug, use **Pair Actions** in Smart Home. The optional Lou Extras aggregator uses its own identity on UDP 5554. Its three bridged plugs use the same permissions as the original screen node. Pause stops both. See [the field test instructions](../docs/SMART_HOME.md).

## Lifecycle and updates

The enabled systemd unit runs after owner setup. Opening the menu also requests startup if the socket is absent on first setup. The service retries when the display is late. It reads scheduler status and checks HDMI DPMS when automatic mode leaves power unspecified. Commands go through the existing display controller.

* Keep /var/lib/caribou-matter private on the same device. It holds the serial, per-controller credentials and pause flag. Never copy it into a release, clone it to another frame or run the old foreground lab alongside the service.
* /run/caribou-matter/control.sock is local to the frame. Initial pairing codes are returned only to the pairing view. The three optional actions use a local allow list. Weather and calendar only change the scene. The cowbell route accepts no command arguments.
* For an in-place update, authenticate the entire release including install.py, record the existing current link and unit, stop caribou-matter, then run the staged installer against /. Reload systemd and start the service. Verify the existing controller and identity. On failure, stop the service and restore the previous link and unit before starting it again. Retain the owner directory throughout.
* Fresh flashes require pairing again. Both 2.0.0-Beta2 reset choices are designed to clear pairing, even when photos are kept. A frame upgraded by hotfix still has the recovery software from its original image.

## Build and verify

From matter/ with Node 24 and Python 3.11 or newer, use a clean dependency tree. Choose an empty output directory outside the source checkout.

~~~sh
npm ci --ignore-scripts
node --test
python3 -I -B pack.py "$OUTPUT" "$ARM64_NODE_ARCHIVE"
~~~

Use the pinned ARM64 Node 24.24.0 archive. An optional third argument accepts only the known development dependency archive matching the lockfile. Stage the generated software payload as matter/ inside the Orange Pi image build profile. The caribou-beta-2.0.0-Beta2 builder installs it into the pristine system before reset media creation. The installer checks file digests, stages a versioned runtime under /opt/caribou-matter and switches current atomically. Authenticate the payload separately from its internal checksums.

Run tests/test-caribou-matter-menu.py from the repository with Python. Run multi-admin.js as an unprivileged user in an isolated Linux network namespace containing only loopback and a multicast-enabled dummy lab0 with IPv4 and IPv6. It uses disposable simulated controllers and a simulated screen. It checks subscriptions, restart, removal, pause, delayed display startup and cancellation. Never use live owner data for these tests.

On a disposable 2.0.0-Beta2 image, verify both reset paths with test-factory-reset.py. For hardware acceptance, reboot the paired frame, check for the original device in Google Home and test both power commands without reopening pairing.

## Upgrade regression test

Run `sh test-upgrade.sh` as an unprivileged test user in a private Linux network namespace with only loopback and a dummy interface called lab0, both up. Assign a private IPv4 and IPv6 address to lab0. Install the locked dependencies first. The test commissions two simulated controllers against a power-only variant, restarts the server with the same temporary credentials and checks that both peers can still operate power and trigger the new calendar switch. It does not use a real account, physical display or existing pairing data. Commercial controllers may handle endpoint changes differently.

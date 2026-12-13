# Google Home and Alexa

The experimental accessory uses a development Matter identity. Pairing acceptance can differ by controller and app version. A compatible hub and phone app are required. The existing Home Assistant voice key is a separate integration.

1. Keep the frame, phone and hub on the same trusted LAN with multicast and IPv6 available. Disable the temporary Direct Upload hotspot.
2. Open **Settings → Smart Home → Pair Smart Home**. In Google Home add a Matter device and scan the code. The first window lasts five minutes. Keep the code private. Name the device something easy to say, such as Lou.
3. Test “Hey Google, turn off Lou” and “Hey Google, turn on Lou”. A plug icon represents display power. The computer remains on.
4. For Alexa, open Lou in Google Home, choose **Settings → Linked Matter apps & services → Link apps & services → Use pairing code**. In Alexa select **Devices → + → Add Device → Matter → Yes → Try Numeric Code Instead**. Paste the new temporary code. Keep the original pairing.
5. Try “Alexa, turn off Lou” and “Hey Google, turn on Lou”. Repeat the test in reverse after a reboot. **Pause Matter** retains pairing. In-place service updates preserve the owner directory. Reimaging or resetting requires pairing again.

## Additional actions

Under **Settings → Smart Home**, enable only the actions you want. Calendar may reveal personal appointments to anyone nearby. The actions require an awake display and respect setup and editing screens. Try them from the slideshow. The momentary controls return to off automatically.

| Control | Result |
| --- | --- |
| Lou Weather | Opens the five-day forecast on the frame |
| Lou Calendar | Displays the configured agenda on the frame |
| More Cowbell | Requests a short local audio cue |

These names are suggestions to controllers. Check the app for assigned names. If the app exposes each switch, turn it on to test it, then create a household routine using your preferred phrase. Close weather or calendar on the frame to return to photos. No voice command runs shutdown, reboot or reset.

Existing controllers may cache a device's original capabilities. Check for additional devices and refresh discovery before considering any change to a working pairing. On the development frame, Google Home discovered all three controls on an existing pairing. “Hey Google, turn on Lou Weather” and “Hey Google, turn on Lou Calendar” opened the corresponding views. A separate voice command to return to the slideshow is a follow-up. For now, use **Close** on the frame. Alexa screen power passed the reboot test. Alexa did not discover or launch Calendar during the upgrade test. The calendar, weather and bell are parts of the same Matter accessory. They do not have individual pairing codes. Do not remove a working screen pairing to look for them. Use the frame controls if the voice assistant does not list those devices.

[Google sharing instructions](https://support.google.com/googlehome/answer/13127223?hl=en) · [Amazon pairing instructions](https://digprjsurvey.amazon.com/csad/help/node/THb8haIG2r14WuNOCU) · [Supported Echo models](https://developer.amazon.com/en-US/docs/alexa/smarthome/matter-support.html)

# Google Home and Alexa

The experimental accessory uses a development Matter identity. Pairing acceptance can differ by controller and app version. A compatible hub and phone app are required. The existing Home Assistant voice key is a separate integration.

1. Keep the frame, phone and hub on the same trusted LAN with multicast and IPv6 available. Disable the temporary Direct Upload hotspot.
2. Open **Settings → Smart Home → Pair Smart Home**. In Google Home add a Matter device and scan the code. The first window lasts five minutes. Keep the code private. Name the device something easy to say, such as Lou.
3. Test “Hey Google, turn off Lou” and “Hey Google, turn on Lou”. A plug icon represents display power. The computer remains on.
4. For Alexa, open Lou in Google Home, choose **Settings → Linked Matter apps & services → Link apps & services → Use pairing code**. In Alexa select **Devices → + → Add Device → Matter → Yes → Try Numeric Code Instead**. Paste the new temporary code. Keep the original pairing.
5. Try “Alexa, turn off Lou” and “Hey Google, turn on Lou”. Repeat the test in reverse after a reboot. **Pause Matter** retains pairing. In-place service updates preserve the owner directory. Reimaging or resetting requires pairing again.

## Choose distinct names

In **Settings → Smart Home → Device Names**, tap **Screen**, **Weather**, **Calendar**, **Cowbell**, or **Action Hub**. Tap **Clear** to replace the current name, enter the new one and select **Save Name**. A physical keyboard works too. Enter saves and Escape cancels when typing. The action hub is the separate bridge used by some Alexa setups.

If a speaker asks “Which Lou?”, reserve **Lou** for screen power and try **Forecast**, **Agenda**, **More Cowbell**, and **Frame Hub** for the other entries. Test “Hey Google, turn on Forecast” and “Hey Google, turn off Forecast” while the slideshow is awake. Substitute the exact names in your app throughout this guide.

The frame rejects blank or duplicate names and shows the 32-byte limit as you type. Some characters use more than one byte. Changes apply to the frame's Matter labels and persist across restarts. An existing Google Home or Alexa nickname may still take precedence. Rename the corresponding tile in that app if needed. Keep the current pairing. Editing names leaves action permissions unchanged.

![Device Names menu showing the default Matter labels](device-names.svg)

## Additional actions

Under **Settings → Smart Home**, enable only the actions you want. Calendar may reveal personal appointments to anyone nearby. The actions require an awake display and respect setup and editing screens. Try them from the slideshow. Weather and calendar track the active view. Turning one off returns to photos only if that view is open. Cowbell is momentary.

| Control | Result |
| --- | --- |
| Lou Weather | Opens the five-day forecast on the frame |
| Lou Calendar | Displays the configured agenda on the frame |
| More Cowbell | Requests a short local audio cue |

These names are suggestions to controllers. Check the app for assigned names. If the app exposes each switch, turn it on to test it, then create a household routine using your preferred phrase. Use **Close** or say “turn off Lou Calendar” or “turn off Lou Weather” to return to photos. No voice command runs shutdown, reboot or reset.

Existing controllers may cache a device's original capabilities. Check for additional devices and refresh discovery before considering any change to a working pairing. On the development frame, Google Home discovered all three controls on an existing pairing. “Hey Google, turn on Lou Weather” and “Hey Google, turn on Lou Calendar” opened the corresponding views. A generic “go back” command has no dedicated endpoint. Use the matching off command or **Close**. Alexa screen power passed the reboot test. Alexa initially found only the screen plug. Leave that pairing intact.

## If Alexa sees only one plug

1. On the frame, open **Settings → Smart Home** and select **Pair Actions**. This opens a separate five-minute invitation for a hub that contains only the three action switches.
2. Open Alexa, add a Matter device and scan the new code. The test Echo discovered **Caribou Lab Hub** and three devices. The screen and the action hub have separate identities. No individual action needs its own pairing code.
3. Enable the actions you want on the frame. Test each switch in the Alexa app while the slideshow is awake. The physical test passed for all three switches. The following commands worked with the assigned device names on an Echo Dot.

   | Say | What happens |
   | --- | --- |
   | Alexa, turn on Lou Weather | Opens the five-day forecast |
   | Alexa, turn off Lou Weather | Returns from the forecast to the slideshow |
   | Alexa, turn on Lou Calendar | Opens the agenda |
   | Alexa, turn on More Cowbell | Plays the sound, including while the agenda is open |
   | Alexa, turn off Lou Calendar | Returns from the agenda to the slideshow |

   The screen switch may initially be called **First plug**. Turn off the display on the frame and wake it by touch. Confirm the same app tile follows those changes before renaming it.
 A calendar can reveal private information to people near the display.
4. If Alexa answers a weather or calendar question instead of pressing a switch, give it a distinct name and use “turn on” with that name. Voice recognition varies by household. Use an Alexa routine for a custom phrase.

The optional hub uses UDP 5554. It shares the action permissions and pause switch with the main Matter service. It stores its own pairing on the frame. If you only use Google Home and already see all three switches, skip this step.

[Google sharing instructions](https://support.google.com/googlehome/answer/13127223?hl=en) · [Amazon pairing instructions](https://digprjsurvey.amazon.com/csad/help/node/THb8haIG2r14WuNOCU) · [Supported Echo models](https://developer.amazon.com/en-US/docs/alexa/smarthome/matter-support.html)

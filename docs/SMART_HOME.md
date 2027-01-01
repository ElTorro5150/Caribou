# Google Home and Alexa

Caribou uses an experimental Matter accessory with a development identity. Pairing depends on the controller, app and hub. Start with the frame, phone and compatible hub on the same trusted network. Keep IPv6 and multicast available and turn off the temporary Direct Upload hotspot.

## Pair the display

1. Choose **Settings → Smart Home → Pair Smart Home** on the frame. Use your controller’s option to add a Matter device. Scan the frame’s code during the five-minute window. Keep the code private.
2. Name the screen something distinct, such as **Photo Frame**. A plug icon may appear. Try turning the display off and on from the app while watching the frame. The board remains powered.
3. To add another controller, share the existing device through the first app. Use the new temporary code in the second app. Keep the original pairing. See the [Google sharing instructions](https://support.google.com/googlehome/answer/13127223?hl=en) and [Amazon pairing guide](https://digprjsurvey.amazon.com/csad/help/node/THb8haIG2r14WuNOCU).
4. Try “Hey Google, turn off Photo Frame” or “Alexa, turn on Photo Frame” with the name in your app. **Pause Matter** keeps the pairing. Resetting or reimaging requires pairing again.

## Choose distinct names

In **Settings → Smart Home → Device Names**, select the screen or an action, clear its existing name, enter a new one and choose **Save Name**. Names must be unique and fit the displayed 32-byte limit. An app can retain an older nickname. Check the app before pairing again.

Enable only the actions you want and try them from the awake slideshow. Choose names such as **Forecast**, **Agenda** and **More Cowbell**. Turning on Forecast opens the weather display. Agenda can reveal appointments to anyone nearby. Turn the active view off or select **Close** to return to photos. More Cowbell plays a quote and turns its switch off automatically. Allow the quote to finish before requesting another.

If Alexa finds only the screen, leave that pairing intact. Choose **Settings → Smart Home → Pair Actions** and add the separate action hub as a Matter device. Try each action in the app before testing voice commands. Skip the additional hub if your controller already shows the three actions.

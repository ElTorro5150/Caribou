# Mimo Vue HD Capture on the Orange Pi 4 Pro

## Connect the frame

With the frame off, power the UM-1080CP-B from its separate supply and connect its USB data cable to the Orange Pi’s USB 2.0 port. Leave HDMI disconnected for the first boot. This combination passed a 1280 × 800 USB video and touch trial. The USB 3.0 port did not detect this test setup. HDMI with a separate touch controller remains a separate configuration.

The USB display starts when Linux loads the driver. An earlier bootloader screen can stay blank. Wait for setup on the first boot or the slideshow on a configured frame. Tap a recognizable menu target to check alignment. If the screen stays black, confirm the power and data connections before changing settings.

## Screen sleep and image retention

On the tested UM-1080CP-B, **Screen Off** stopped the video signal while the backlight remained visible. This can leave a glow in a dark room. The display schedule and security updater use the frame’s video state. A sleeping status in Caribou cannot tell you whether the panel lamp is off. Leave both the USB cable and the monitor supply connected for touch wake.

Text from a static test picture remained visible over other pictures and menu tiles on our panel. The lettering cleared after the slideshow switched to images without text. The sample slides in this build omit the lettering. If you notice a faint outline, try cycling through different photos.

## Play a sound

The [manufacturer](https://www.mimomonitors.com/products/mimo-vue-capture) describes HDMI capture from an external source. The tested USB connection has no speaker playback device. Connect headphones or powered speakers to the Orange Pi’s 3.5 mm jack. A compatible USB playback device is another option.

Choose **Settings → Volume**, start low and press **Test Sound** for a single bell. The output label identifies the selected playback device. Start with the external speaker volume low, too. The meter sets the Caribou bell and quote level, including the Smart Home action. Mute keeps the previous level. The player checks for an active HDMI output first, then USB playback and finally the analog jack.

From Settings press **V** to open Volume. Arrow keys change the level by five percentage points. **M** toggles mute. Use **Tab**, **Enter** and **Escape** to navigate.

## Punk Wolf USB speakerphone

The tested puck identifies itself as **MV-SILICON P10S**. With the Mimo awake, use the wheel on top.

- **Turn** to adjust the same volume shown under **Settings → Volume**. Turning while muted keeps the speaker muted.
- **Click once** to mute or unmute Caribou sounds. Allow half a second for Caribou to distinguish a single click from a double-click.
- **Double-click** to mute or unmute the puck's microphone independently. Holding the tested wheel did not send a distinct long-press event. If the on-screen indicator says to check the mic, its mute state is unknown.
- The small **side button** switches the puck between Music and Movie modes. The puck announces the mode itself.

The on-screen volume indicator clears after about two seconds. Using the wheel leaves a sleeping screen asleep. Caribou remembers a microphone mute and reapplies it when it detects the puck. The wheel service toggles a USB capture switch. The wheel light does not verify microphone privacy. For a physical disconnect, unplug the puck.

The wheel light may stay on during sleep. No independent light switch has been verified. Leave the grille, wheel, button and microphone openings clear.

[Display and audio troubleshooting](TROUBLESHOOTING.md)

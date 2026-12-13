# Caribou

A digital picture frame for the **Orange Pi 4 Pro (Allwinner A733)**, built on [FrameOS](https://github.com/FrameOS/frameos). FrameOS provides the renderer and scene engine. Caribou adds a touchscreen interface, a local photo manager, display scheduling, weather, calendar subscriptions, recovery tools and experimental smart home controls.

**2.0.0 Beta 2 · source preview**

This repository contains source and build notes. Use only a verified image from [Releases](https://github.com/ElTorro5150/Caribou/releases). If there is no image attached, the binary release is pending. Keep your current boot card and a separate backup of irreplaceable photos.

## What you can do

* Tap the slideshow to open the menu. Swipe to browse photos, or use a mouse and keyboard.
* Pair a phone in **Pair Device**. Manage photos from the Caribou Settings Management Panel at [https://caribou.local:5150/](https://caribou.local:5150/).
* Double-tap the clock for an agenda or the weather for a five-day forecast. Close either view when you're done. The optional hourly forecast returns to the slideshow after one minute.
* Choose digital or analog time, set a display schedule, select a startup picture, or enable holiday art.
* Use **Settings → Smart Home** to pair Google Home or Alexa. Screen power is the primary control. Weather, calendar and cowbell are experimental opt-ins. Use **Device Names** to [give each control a distinct voice command](docs/SMART_HOME.md#choose-distinct-names).
* Look under **Settings → About**. The cowbell has opinions.

## Hardware

The target is the Orange Pi 4 Pro A733 with a supported power supply, HDMI screen and USB input. Development uses a Mimo 1280 × 800 touchscreen. Use a spare 32 GB or larger microSD card and an isolated test network. Ethernet is useful for troubleshooting. The Raspberry Pi port is experimental and needs a separate image. Never flash this build to a Raspberry Pi.

## On the frame

These previews come from the menu renderer with sample data.

![Frame settings](docs/settings.svg)

![Smart Home controls](docs/smart-home.svg)

## Guides

* [Install, pair a phone and recover](docs/INSTALL.md)
* [Google Home, Alexa and optional voice controls](docs/SMART_HOME.md)
* [Build inputs, reproducibility and tests](docs/BUILD.md)
* [Beta notes and limitations](docs/BETA.md)
* [Licensing and upstream credits](docs/LICENSING.md)

This is an independent project. The Orange Pi, FrameOS, Google and Amazon teams do not sponsor it. The source retains historical SteveOS paths for compatibility. The Linux administrator is named **steve**. There is no shared administrator password.

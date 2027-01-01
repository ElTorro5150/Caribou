"""Map FrameOS fb0 to a connected Orange Pi HDMI or Mimo USB output."""
from pathlib import Path

FB = Path("/sys/class/graphics/fb0")
DRM = Path("/sys/class/drm")
DRI = Path("/dev/dri")


def active_output():
    # Do not require "enabled". The CRTC can be disabled while DPMS is Off.
    usb = (FB / "name").read_text().strip() == "udldrmfb"
    if usb:
        interface = (FB / "device").resolve(strict=True)
        device = interface.parent
        if ((interface / "driver").resolve(strict=True).name != "udl"
                or (device / "idVendor").read_text().strip().lower() != "17e9"
                or (device / "idProduct").read_text().strip().lower() != "416d"):
            raise OSError("Unknown USB display")
    matches = []
    # The scheduler's device policy grants access to these two DRM nodes only.
    for card in ("card0", "card1"):
        output = DRM / (card + ("-VGA-1" if usb else "-HDMI-A-1"))
        if not output.is_dir() or (output / "status").read_text().strip() != "connected":
            continue
        if usb and (DRM / card / "device").resolve(strict=True) != interface:
            continue
        matches.append((output, DRI / card))
    if len(matches) != 1:
        raise OSError("Expected one connected display for fb0")
    return matches[0]


def read_power(output):
    state = (output / "dpms").read_text().strip()
    if state not in ("On", "Off"):
        raise OSError("Unexpected display power state")
    return state == "On"

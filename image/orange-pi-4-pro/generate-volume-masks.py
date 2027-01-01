"""Generate the static HUD label/icon masks with the project's host Pillow."""
from base64 import b64encode
from io import BytesIO
from pathlib import Path
import textwrap
import zlib


def masks():
    from PIL import Image, ImageDraw, ImageFont

    font = Path(__file__).resolve().parents[2] / "upstream/frameos/assets/copied/fonts/Ubuntu-Medium.ttf"
    face = ImageFont.truetype(BytesIO(font.read_bytes()), 27)
    data = bytearray()
    for i in range(4):
        # Speaker, speaker muted, mic, mic muted. Supersample the icons.
        tile = Image.new("L", (208, 208))
        draw = ImageDraw.Draw(tile)
        if i < 2:
            draw.polygon([(14, 75), (52, 75), (113, 25), (113, 183), (52, 133), (14, 133)], 255)
            if i == 0:
                for radius in (54, 90):
                    draw.arc((109-radius, 104-radius, 109+radius, 104+radius), -47, 47, 255, 14)
            else:
                draw.line((137, 77, 193, 133), 255, 14)
                draw.line((137, 133, 193, 77), 255, 14)
        else:
            draw.rounded_rectangle((73, 11, 135, 123), 31, 255)
            draw.arc((44, 34, 164, 154), 0, 180, 255, 14)
            draw.line((104, 145, 104, 183), 255, 14)
            draw.line((66, 183, 142, 183), 255, 14)
            if i == 3:
                draw.line((27, 22, 184, 179), 0, 32)
                draw.line((27, 22, 184, 179), 255, 14)
        data.extend(tile.resize((52, 52), Image.Resampling.LANCZOS).tobytes())
    for label in ("Volume", "Speaker muted", "Microphone on", "Microphone muted",
                  "Mic status unknown", *"0123456789%"):
        width = 296 if len(label) > 1 else (25 if label == "%" else 16)
        tile = Image.new("L", (width, 36))
        draw = ImageDraw.Draw(tile)
        bounds = draw.textbbox((0, 0), label, font=face)
        assert bounds[2] - bounds[0] <= width
        draw.text((0, 27), label, font=face, fill=255, anchor="ls")
        data.extend(tile.tobytes())
    return b64encode(zlib.compress(bytes((v + 8) // 17 for v in data), 9)).decode("ascii")


if __name__ == "__main__":
    print("\n".join(textwrap.wrap(masks(), 100)))

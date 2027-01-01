"""Wait for fb0 before systemd evaluates the splash condition and device policy."""
from pathlib import Path
import time

fb=Path("/sys/class/graphics/fb0")
node=Path("/dev/fb0")
start=time.monotonic()
first_seen=None
while time.monotonic()-start < 10:
    try:
        if node.is_char_device() and (fb/"virtual_size").is_file():
            now=time.monotonic()
            if first_seen is None:
                first_seen=now
            if any(Path("/dev/input/by-id").glob("usb-MultimediaLink*SiS*event-if00")) or now-first_seen>1.0:
                print("Display ready", (fb/"name").read_text().strip(), (fb/"virtual_size").read_text().strip(),
                      "after %.2f s" % (now-start))
                break
    except OSError:
        pass
    time.sleep(.1)
else:
    print("No boot framebuffer yet. Continue headless and allow renderer retries.")

"""Local password setup before FrameOS and owner services start."""

import codecs
from contextlib import closing, contextmanager
import fcntl
import os
from pathlib import Path
import runpy
import selectors
import struct
import subprocess
import sys
import time

TOUCH = Path("/dev/input/by-id/usb-MultimediaLink_Inc._SiS_HID_Touch_Controller-event-if00")
INPUT = Path("/dev/input")
EVENT = struct.Struct("@llHHi")
SIZE = (1280, 800)
CURSOR_IDLE_SECONDS = 5
POINTER_SETTINGS_DIR = Path("/var/lib/steveos-pointer")
INPUT_FRAME_SECONDS = 1 / 30
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm")
SYMBOLS = ("!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~")


def controls(shift, symbols, shown):
    buttons = [
        (40, 150, 850, 80, "", "password"),
        (40, 252, 850, 80, "", "confirm"),
        (915, 150, 325, 80, "Hide Password" if shown else "Show Password", "show"),
    ]
    for row, keys in enumerate(SYMBOLS if symbols else ROWS):
        for col, key in enumerate(keys.upper() if shift and not symbols else keys):
            buttons.append((40 + col * 120, 370 + row * 75, 108, 65, key, key))
    buttons.extend([
        (40, 680, 135, 68, "Shift", "shift"),
        (190, 680, 145, 68, "ABC" if symbols else "Symbols", "symbols"),
        (350, 680, 230, 68, "Space", " "),
        (595, 680, 205, 68, "Backspace", "delete"),
        (900, 680, 340, 68, "Continue", "continue"),
    ])
    return buttons


def set_password(password, confirm, *, run=subprocess.run):
    if not password or password != confirm or any(char in password for char in "\x00\r\n"):
        return False
    result = run(["/usr/sbin/chpasswd"], input=f"steve:{password}\n".encode(),
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False)
    return result.returncode == 0


def axis_range(fd, code):
    data = bytearray(24)
    fcntl.ioctl(fd, 0x80184540 + code, data, True)
    _, minimum, maximum, *_ = struct.unpack("6i", data)
    if maximum <= minimum:
        raise ValueError("Touch axis has no usable range")
    return minimum, maximum


class TouchReports:
    def __init__(self, fd):
        for self.axes in ((53, 54), (0, 1)):
            try:
                self.ranges = tuple(axis_range(fd, code) for code in self.axes)
                break
            except (OSError, ValueError):
                continue
        else:
            raise ValueError("Touchscreen provides no usable axes")
        self.position = [None, None]
        self.origin = None
        self.down = self.released = self.dropped = False

    def feed(self, kind, code, value):
        if kind == 0 and code == 3:  # SYN_DROPPED
            self.position = [None, None]
            self.origin = None
            self.down = self.released = False
            self.dropped = True
        elif self.dropped:
            if kind == 0 and code == 0:
                self.dropped = False
        elif kind == 3 and code in self.axes:
            index = self.axes.index(code)
            low, high = self.ranges[index]
            scaled = (value - low) * (SIZE[index] - 1) // (high - low)
            self.position[index] = max(0, min(SIZE[index] - 1, scaled))
        elif kind == 1 and code == 330:  # BTN_TOUCH
            if value and not self.down:
                self.origin = None
            self.released = self.down and not value
            self.down = bool(value)
        elif kind == 0 and code == 0 and None not in self.position:  # SYN_REPORT
            if self.down and self.origin is None:
                self.origin = tuple(self.position)
            elif self.released:
                position, origin = tuple(self.position), self.origin
                self.released = False
                self.origin = None
                self.position = [None, None]
                if origin and max(abs(a - b) for a, b in zip(origin, position)) <= 32:
                    return position


def input_supports(fd, event_type, *codes):
    bits = bytearray(max(codes) // 8 + 1)
    # EVIOCGBIT(event_type, length)
    fcntl.ioctl(fd, 0x80004520 + event_type + (len(bits) << 16), bits, True)
    return all(bits[code // 8] & (1 << (code % 8)) for code in codes)


class MouseReports:
    def __init__(self, fd):
        if not input_supports(fd, 2, 0, 1) or not input_supports(fd, 1, 272):
            raise ValueError("Input is not a relative mouse with a left button")
        self.dx = self.dy = 0
        self.buttons = []
        self.down = self.dropped = False

    def feed(self, kind, code, value):
        if kind == 0 and code == 3:  # SYN_DROPPED
            self.dx = self.dy = 0
            self.buttons.clear()
            self.down = False
            self.dropped = True
        elif self.dropped:
            if kind == 0 and code == 0:
                self.dropped = False
        elif kind == 2 and code == 0:  # REL_X
            self.dx += value
        elif kind == 2 and code == 1:  # REL_Y
            self.dy += value
        elif kind == 1 and code == 272 and value in (0, 1) and bool(value) != self.down:
            self.down = bool(value)
            self.buttons.append(self.down)
        elif kind == 0 and code == 0 and (self.dx or self.dy or self.buttons):  # SYN_REPORT
            report = self.dx, self.dy, self.buttons
            self.dx = self.dy = 0
            self.buttons = []
            return report


class ConsoleKeys:
    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="ignore")
        self.escape = ""
        self.escape_until = 0

    def feed(self, raw):
        now = time.monotonic()
        if now > self.escape_until:
            self.escape = ""
        for char in self.decoder.decode(raw):
            if self.escape == "start":
                self.escape = char if char in "[O" else ""
            elif self.escape == "[" and char == "[":
                self.escape = "function"
            elif self.escape:
                if "@" <= char <= "~":
                    if self.escape == "[" and char == "Z":
                        yield "tab"
                    self.escape = ""
            elif char == "\x1b":
                self.escape = "start"
                self.escape_until = now + 0.1
            elif char == "\t":
                yield "tab"
            elif char in "\r\n":
                yield "enter"
            elif char in "\b\x7f":
                yield "delete"
            elif char == "\x03":
                yield "cancel"
            elif char.isprintable():
                yield char


@contextmanager
def console_input():
    import termios
    import tty

    fd = sys.stdin.fileno()
    if not os.isatty(fd):
        yield None
        return
    settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        yield fd
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, settings)


def scan_inputs(selector, devices):
    candidates = [(TOUCH, TouchReports)]
    candidates.extend((path, MouseReports) for path in INPUT.glob("event*"))
    for path, decoder in candidates:
        if path in devices:
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            selector.register(fd, selectors.EVENT_READ, (path, decoder(fd)))
        except (OSError, ValueError):
            os.close(fd)
            continue
        devices[path] = fd


def input_events(console):
    keys = ConsoleKeys()
    devices = {}
    next_scan = 0
    deadline = time.monotonic() + 15
    with selectors.DefaultSelector() as selector:
        if console is not None:
            selector.register(console, selectors.EVENT_READ)
        try:
            while True:
                now = time.monotonic()
                if now >= next_scan:
                    scan_inputs(selector, devices)
                    next_scan = now + 1
                if console is None and not devices and now >= deadline:
                    raise OSError("No input is available for graphical password setup")
                for key, _ in selector.select(INPUT_FRAME_SECONDS):
                    try:
                        raw = os.read(key.fd, EVENT.size * 64)
                    except BlockingIOError:
                        continue
                    except OSError:
                        raw = b""
                    if key.fd == console:
                        if raw:
                            for action in keys.feed(raw):
                                yield "key", action
                        else:
                            selector.unregister(console)
                            console = None
                    elif raw:
                        _, decoder = key.data
                        for _, _, kind, code, value in EVENT.iter_unpack(raw):
                            report = decoder.feed(kind, code, value)
                            if report is not None:
                                if isinstance(decoder, TouchReports):
                                    yield "touch", report
                                else:
                                    yield "mouse", (key.fd, *report)
                    else:
                        selector.unregister(key.fd)
                        os.close(devices.pop(key.data[0]))
                yield "tick", None
        finally:
            for fd in devices.values():
                os.close(fd)


def screen(fb, events, size, stride, pages, splash):
    from PIL import Image, ImageDraw, ImageFont

    large, medium, small = [ImageFont.truetype(FONT, size) for size in (42, 29, 22)]
    fields = {"password": "", "confirm": ""}
    active, shift, symbols, shown = "password", False, False, False
    message = "Create a password for the steve administrator account."
    pointer = (SIZE[0] // 2, SIZE[1] // 2)
    pointer_until = next_pointer_draw = 0
    pointer_drawn = pointer_changed = False
    mouse_press = None
    pending_draw = False
    pressed = None
    base = None

    def display(now):
        nonlocal pointer_drawn, pointer_changed, next_pointer_draw
        pointer_drawn = now < pointer_until
        frame = base
        if pointer_drawn:
            frame = base.copy()
            x, y = (coordinate * dimension // design
                    for coordinate, dimension, design in zip(pointer, size, SIZE))
            arrow = ((0, 0), (0, 24), (6, 18), (11, 28), (15, 26), (10, 16), (19, 16))
            pen = ImageDraw.Draw(frame)
            pen.polygon([(x + dx, y + dy) for dx, dy in arrow], fill="#f8fafc", outline="#081020", width=2)
        data = frame.tobytes("raw", "BGRA", stride)
        splash["draw"](fb, data, pages)
        pointer_changed = False
        next_pointer_draw = now + INPUT_FRAME_SECONDS

    def draw(pressed=None):
        nonlocal base
        image = Image.new("RGBA", SIZE, "#081020")
        pen = ImageDraw.Draw(image)
        pen.text((40, 35), "Create Administrator Password", font=large, fill="#f8fafc")
        pen.text((42, 96), message, font=small, fill="#b8d1e9")
        for x, y, w, h, label, action in buttons:
            fill = "#506f99" if action in (pressed, active) else "#213955"
            pen.rounded_rectangle((x, y, x+w, y+h), radius=14, fill=fill)
            if action in fields:
                value = fields[action]
                title = ("Password" if action == "password" else "Confirm Password") + "   "
                visible = value if shown else "*" * len(value)
                while pen.textlength(title + visible, font=medium) > w - 40:
                    visible = visible[1:]
                label = title + visible
            pen.text((x+20, y+h//2), label, font=medium, fill="#f8fafc", anchor="lm")
        base = image if size == SIZE else image.resize(size)
        display(time.monotonic())

    def control_at(position):
        x, y = position
        return next((action for bx, by, w, h, _, action in buttons
                     if bx <= x < bx + w and by <= y < by + h), None)

    buttons = controls(shift, symbols, shown)
    pointer_gain = 2 if POINTER_SETTINGS_DIR.is_dir() else 1
    draw()
    for kind, data in events:
        now = time.monotonic()
        if kind == "tick":
            if pending_draw:
                draw(pressed)
                pending_draw = False
            elif ((pointer_drawn and now >= pointer_until)
                    or (pointer_changed and now >= next_pointer_draw)):
                display(now)
            continue
        if kind == "mouse":
            device, dx, dy, clicks = data
            pointer = tuple(max(0, min(limit - 1, coordinate + delta * pointer_gain))
                            for limit, coordinate, delta in zip(SIZE, pointer, (dx, dy)))
            pointer_until = now + CURSOR_IDLE_SECONDS
            pointer_changed = True
            action = None
            for down in clicks:
                candidate = control_at(pointer)
                if down:
                    mouse_press = device, candidate
                elif mouse_press is not None and mouse_press[0] == device:
                    if mouse_press[1] == candidate:
                        action = candidate
                    mouse_press = None
        elif kind == "touch":
            action = control_at(data)
        else:
            action = data
            if action == "tab":
                action = "confirm" if active == "password" else "password"
            elif action == "enter":
                action = "confirm" if active == "password" else "continue"
            elif action == "cancel":
                raise OSError("Graphical password setup cancelled")
        if action is None:
            continue
        if action in fields:
            active = action
        elif action == "show":
            shown = not shown
        elif action == "shift":
            shift = not shift
        elif action == "symbols":
            symbols = not symbols
        elif action == "delete":
            fields[active] = fields[active][:-1]
        elif action == "continue":
            if not fields["password"]:
                message = "Enter your password in both fields."
            elif fields["password"] != fields["confirm"]:
                active = "confirm"
                message = "The passwords differ. Check the confirmation."
            else:
                shown = False
                buttons = controls(shift, symbols, shown)
                draw()
                if set_password(fields["password"], fields["confirm"]):
                    fields.clear()
                    splash["draw"](fb, b"\0" * (stride * size[1]), pages)
                    return
                message = "The password could not be saved. Try a different password."
        elif action is not None and len(action) == 1 and len(fields[active]) < 128:
            fields[active] += action
        buttons = controls(shift, symbols, shown)
        pressed, pending_draw = action, True


def main():
    splash = runpy.run_path("/usr/local/libexec/caribou-startup-splash.py")
    framebuffer = Path("/dev/fb0")
    deadline = time.monotonic() + 15
    while not framebuffer.exists() and time.monotonic() < deadline:
        time.sleep(0.25)
    with framebuffer.open("r+b", buffering=0) as fb, console_input() as console:
        info = bytearray(160)
        fcntl.ioctl(fb.fileno(), 0x4600, info, True)
        stride = int(Path("/sys/class/graphics/fb0/stride").read_text())
        width, height, pages = splash["framebuffer_layout"](info, stride)
        with closing(input_events(console)) as events:
            screen(fb, events, (width, height), stride, pages, splash)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ImportError, subprocess.SubprocessError):
        sys.exit(1)

"""Run Firefox ESR and the on-screen keyboard in a disposable session."""
import ctypes
import http.client
import ipaddress
from pathlib import Path
import subprocess
import time
from threading import Event, Thread


SESSION = Path("/run/steveos-portal")
FIREFOX = "/usr/bin/firefox-esr"
POLICY = Path("/etc/firefox/policies/policies.json")
DISTRIBUTION_POLICY = Path("/usr/share/firefox-esr/distribution/policies.json")
PROBE = "network-test.debian.org"


def sign_in_url():
    # Prompt the actual network for its login redirect. Never reuse a prior
    # SSID, a test portal address or another network's login URL.
    try:
        lookup = subprocess.run(["/usr/bin/getent", "ahostsv4", PROBE],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=4, check=False)
        if lookup.returncode == 0:
            return f"http://{PROBE}/nm"
    except subprocess.TimeoutExpired:
        pass
    gateway = ipaddress.IPv4Address((SESSION / "gateway").read_text().strip())
    return f"http://{gateway}/"


def firefox_argv():
    # The visible address bar lets the user inspect the destination. Only
    # the protected root service can create this disposable runtime home.
    if not POLICY.samefile(DISTRIBUTION_POLICY):
        raise RuntimeError("Firefox policy installation needs attention.")
    profile = SESSION / "home" / "firefox"
    profile.mkdir(mode=0o700, exist_ok=False)
    return [FIREFOX, "-profile", str(profile), "-private-window", sign_in_url()]


def online():
    # Same fixed HTTPS endpoint as Status. No system proxies, redirects,
    # cookies or portal URL logging. This process is restricted to wlan0
    # and its DNS servers, unlike the system-wide connectivity indicator.
    conn = http.client.HTTPSConnection("connectivitycheck.gstatic.com", timeout=3)
    try:
        conn.request("GET", "/generate_204", headers={"Connection": "close"})
        with conn.getresponse() as response:
            return response.status == 204
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        conn.close()


def watch_sign_in(close):
    # Some guest networks allow the check host before login. Don't close a
    # manually opened page unless the Wi-Fi connection actually recovers.
    previously_limited = False
    successes = 0
    while not close.is_set():
        if not online():
            previously_limited = True
            successes = 0
        elif previously_limited:
            successes += 1
            if successes >= 2:
                close.set()
                return
        close.wait(5)


class WindowAttributes(ctypes.Structure):
    _fields_ = [
        ("background_pixmap", ctypes.c_ulong), ("background_pixel", ctypes.c_ulong),
        ("border_pixmap", ctypes.c_ulong), ("border_pixel", ctypes.c_ulong),
        ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int),
        ("event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("cursor", ctypes.c_ulong),
    ]


class KeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int), ("x_root", ctypes.c_int), ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint), ("keycode", ctypes.c_uint), ("same_screen", ctypes.c_int),
    ]


def keyboard_controls(ready, toggle, visible, close):
    """Keep the top button independent of the keyboard window and expand domain keys."""
    xlib = ctypes.CDLL("libX11.so.6")
    xtest = ctypes.CDLL("libXtst.so.6")
    pointer = ctypes.c_void_p
    window_type = ctypes.c_ulong
    integer = ctypes.c_int
    unsigned = ctypes.c_uint
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XOpenDisplay.restype = pointer
    xlib.XDefaultRootWindow.argtypes = [pointer]
    xlib.XDefaultRootWindow.restype = window_type
    xlib.XDefaultScreen.argtypes = [pointer]
    xlib.XDisplayWidth.argtypes = [pointer, integer]
    xlib.XKeysymToKeycode.argtypes = [pointer, ctypes.c_ulong]
    xlib.XKeysymToKeycode.restype = ctypes.c_ubyte
    xlib.XGrabKey.argtypes = [pointer, integer, unsigned, window_type, integer, integer, integer]
    xlib.XCreateSimpleWindow.argtypes = [pointer, window_type, integer, integer,
                                       unsigned, unsigned, unsigned, window_type, window_type]
    xlib.XCreateSimpleWindow.restype = window_type
    xlib.XChangeWindowAttributes.argtypes = [pointer, window_type, ctypes.c_ulong,
                                             ctypes.POINTER(WindowAttributes)]
    xlib.XSelectInput.argtypes = [pointer, window_type, ctypes.c_long]
    xlib.XMapRaised.argtypes = [pointer, window_type]
    xlib.XRaiseWindow.argtypes = [pointer, window_type]
    xlib.XCreateGC.argtypes = [pointer, window_type, ctypes.c_ulong, pointer]
    xlib.XCreateGC.restype = pointer
    xlib.XSetForeground.argtypes = [pointer, pointer, ctypes.c_ulong]
    xlib.XDrawString.argtypes = [pointer, window_type, pointer, integer, integer, ctypes.c_char_p, integer]
    xlib.XClearWindow.argtypes = [pointer, window_type]
    xlib.XSync.argtypes = [pointer, integer]
    xlib.XNextEvent.argtypes = [pointer, pointer]
    xlib.XPending.argtypes = [pointer]
    xtest.XTestFakeKeyEvent.argtypes = [pointer, unsigned, integer, ctypes.c_ulong]

    display = xlib.XOpenDisplay(None)
    if not display:
        raise RuntimeError("Keyboard controls could not open the portal display.")
    root = xlib.XDefaultRootWindow(display)
    width = xlib.XDisplayWidth(display, xlib.XDefaultScreen(display))
    options = WindowAttributes(override_redirect=1)
    buttons = []
    for left, size in ((width - 400, 174), (width - 219, 146)):
        button = xlib.XCreateSimpleWindow(display, root, left, 2, size, 34, 1, 0x57769A, 0x172B43)
        xlib.XChangeWindowAttributes(display, button, 1 << 9, ctypes.byref(options))
        # Direct touch starts pointer emulation with ButtonPress. Select it
        # so the control owns the gesture and also receives ButtonRelease.
        xlib.XSelectInput(display, button, (1 << 2) | (1 << 3) | (1 << 15))
        xlib.XMapRaised(display, button)
        buttons.append(button)
    toggle_button, close_button = buttons
    gc = xlib.XCreateGC(display, toggle_button, 0, None)
    xlib.XSetForeground(display, gc, 0xFFFFFF)

    domains = {}
    # Matchbox reserves plain F11 for fullscreen and Xorg uses modified Fn keys
    # for VT switching. The touch keyboard emits only the plain variants.
    for suffix, keysym in ((".com", 0xFFC9), (".net", 0xFFC5), (".org", 0xFFC7), (".us", 0xFFC6)):
        shortcut = xlib.XKeysymToKeycode(display, keysym)  # F12, F8, F10, F9
        keys = [xlib.XKeysymToKeycode(display, ord(char)) for char in suffix]
        if not shortcut or not all(keys):
            raise RuntimeError("The portal display is missing a required key mapping.")
        domains[shortcut] = keys
        xlib.XGrabKey(display, shortcut, 0, root, 0, 1, 1)

    def draw(button):
        if button == toggle_button:
            label = b"Hide Keyboard" if visible.is_set() else b"Show Keyboard"
            left = 46
        else:
            label = b"Close Browser"
            left = 34
        xlib.XClearWindow(display, button)
        xlib.XDrawString(display, button, gc, left, 21, label, len(label))

    xlib.XSync(display, 0)
    ready.set()
    event = (ctypes.c_long * 24)()  # XEvent
    raised_at = 0
    pressed = None
    while True:
        if time.monotonic() - raised_at >= 0.5:
            for button in buttons:
                xlib.XRaiseWindow(display, button)
            xlib.XSync(display, 0)
            raised_at = time.monotonic()
        if not xlib.XPending(display):
            time.sleep(0.05)
            continue
        xlib.XNextEvent(display, ctypes.byref(event))
        detail = ctypes.cast(event, ctypes.POINTER(KeyEvent)).contents
        if detail.type == 12 and detail.window in buttons:  # Expose
            draw(detail.window)
        elif detail.type == 4 and detail.keycode == 1:  # ButtonPress
            pressed = detail.window
        elif detail.type == 5 and detail.keycode == 1:  # ButtonRelease
            hit = pressed
            pressed = None
            if hit != detail.window or not 0 <= detail.y < 34:
                continue
            if hit == close_button and 0 <= detail.x < 146:
                close.set()
            elif hit == toggle_button and 0 <= detail.x < 174:
                if visible.is_set():
                    visible.clear()
                else:
                    visible.set()
                toggle.set()
                draw(toggle_button)
        elif detail.type == 3:  # KeyRelease after a domain shortcut
            for key in domains.get(detail.keycode, ()):
                xtest.XTestFakeKeyEvent(display, key, 1, 0)
                xtest.XTestFakeKeyEvent(display, key, 0, 0)
        xlib.XSync(display, 0)


def main():
    processes = []
    close = Event()
    try:
        manager = subprocess.Popen([
            "/usr/bin/matchbox-window-manager", "-use_titlebar", "yes", "-use_cursor", "no",
        ])
        processes.append(manager)
        deadline = time.monotonic() + 8
        while manager.poll() is None and time.monotonic() < deadline:
            probe = subprocess.run(["/usr/bin/xprop", "-root", "_NET_SUPPORTING_WM_CHECK"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   timeout=2, text=True, check=False)
            if "window id #" in probe.stdout:
                break
            time.sleep(0.15)
        else:
            raise RuntimeError("The portal window manager did not register.")
        ready, toggle, visible = Event(), Event(), Event()
        visible.set()
        controls = Thread(target=keyboard_controls, args=(ready, toggle, visible, close), daemon=True)
        controls.start()
        if not ready.wait(3):
            raise RuntimeError("The portal keyboard controls did not start.")
        keyboard_args = ["/usr/bin/matchbox-keyboard", "--fontptsize", "6",
                         "--rowspacing", "2", "--colspacing", "3"]
        keyboard = subprocess.Popen(keyboard_args)
        processes.append(keyboard)
        browser = subprocess.Popen(firefox_argv(), stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        processes.append(browser)
        Thread(target=watch_sign_in, args=(close,), daemon=True).start()
        while browser.poll() is None:
            if close.is_set():
                return 0
            if manager.poll() is not None or not controls.is_alive():
                raise RuntimeError("Portal window controls exited early.")
            if toggle.wait(0.25):
                toggle.clear()
                if not visible.is_set() and keyboard is not None:
                    keyboard.terminate()
                    keyboard.wait(timeout=3)
                    processes.remove(keyboard)
                    keyboard = None
                elif visible.is_set() and keyboard is None:
                    keyboard = subprocess.Popen(keyboard_args)
                    processes.append(keyboard)
            elif keyboard is not None and keyboard.poll() is not None:
                raise RuntimeError("The portal touch keyboard exited early.")
        return browser.returncode
    finally:
        close.set()
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    raise SystemExit(main())

"""Touchscreen drafts for the settings panel's slideshow and display APIs."""

INTERVAL_LABELS = {
    15: "15 seconds", 30: "30 seconds", 60: "1 minute", 300: "5 minutes",
    900: "15 minutes", 1200: "20 minutes", 1800: "30 minutes", 3600: "1 hour",
}
SLIDESHOW = "/api/slideshow"
SCHEDULE = "/api/display-schedule"
DISPLAY = "/api/display-control"
ORDERS = ("random", "alphabetical")
DISPLAY_MODES = (("awake", "Wake Screen"), ("asleep", "Screen Off"), ("auto", "Resume Schedule"))


def slideshow_values(response):
    return {key: response.get(key) for key in ("intervalSeconds", "imageOrder")}


def schedule_values(response):
    return {key: response[key] for key in ("enabled", "wakeTime", "sleepTime", "timezone")}


def display_status(control):
    if not control.get("ready"):
        return "Display control is not ready."
    if control.get("error"):
        return "Display controller reported an error."
    labels = {"awake": "Manual wake", "asleep": "Manual screen off", "auto": "Automatic mode"}
    label = labels.get(control.get("mode"), "Display control ready")
    awake = {True: "screen awake", False: "screen off"}.get(control.get("screenAwake"))
    return f"{label} · {awake}" if awake else f"{label}."


def initial(section, api):
    if section == "slideshow":
        response = api(SLIDESHOW)
        allowed = response.get("allowedIntervals", [])
        saved = slideshow_values(response)
        return {"step": section, "allowed": [seconds for seconds in INTERVAL_LABELS if seconds in allowed],
                "options": saved.copy(), "baseline": saved}
    if section != "schedule":
        raise ValueError("Unknown display settings page")
    saved = schedule_values(api(SCHEDULE))
    try:
        control = api(DISPLAY)
    except (OSError, ValueError, RuntimeError):
        control = {}
    return {"step": section, "options": saved.copy(), "baseline": saved, "control": control}


def view(state):
    options = state["options"]
    buttons = []
    message = state.get("message", "")

    def button(x, y, width, height, label, action, *, selected=False, disabled=False):
        buttons.append([x, y, width, height, label, action, selected, disabled])

    if state["step"] == "slideshow":
        title, description = "Slideshow", "Choose how long photos stay on screen and the order they appear."
        for index, seconds in enumerate(state["allowed"]):
            button(32 + 306 * (index % 4), 272 + 89 * (index // 4), 288, 72,
                   INTERVAL_LABELS[seconds], f"interval-{seconds}", selected=options["intervalSeconds"] == seconds)
        for index, order in enumerate(ORDERS):
            button(32 + 361 * index, 489, 343, 72, order.capitalize(), f"order-{order}",
                   selected=options["imageOrder"] == order)
        button(32, 675, 265, 64, "Back to Settings", "back-settings")
        button(930, 675, 318, 64, "Save and Resume", "save-slideshow",
               disabled=options["intervalSeconds"] not in state["allowed"] or options["imageOrder"] not in ORDERS)
    elif field := state.get("editing"):
        title = {"wakeTime": "Wake Time", "sleepTime": "Sleep Time"}[field]
        description = f"Current setting {options[field]}. Enter four digits in 24-hour time."
        digits = state["digits"].ljust(4, "–")
        button(32, 290, 436, 92, digits[:2] + ":" + digits[2:], "time-value", disabled=True)
        keys = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "Clear", "0", "Backspace")
        for index, label in enumerate(keys):
            button(542 + 236 * (index % 3), 268 + 90 * (index // 3), 218, 74, label, "time-" + label.lower())
        button(32, 675, 265, 64, "Cancel", "cancel-time")
        button(930, 675, 318, 64, "Set Time", "set-time", disabled=len(state["digits"]) != 4)
    else:
        title, description = "Display Schedule", f"Daily wake and sleep times use {options['timezone']}."
        enabled = options["enabled"]
        button(32, 270, 488, 72, f"Automatic Sleep / Wake: {'On' if enabled else 'Off'}", "schedule-enabled",
               selected=enabled)
        button(32, 371, 488, 72, "Wake Time: " + options["wakeTime"], "edit-wakeTime")
        button(546, 371, 488, 72, "Sleep Time: " + options["sleepTime"], "edit-sleepTime")
        control = state["control"]
        message = message or display_status(control)
        ready = control.get("ready", False)
        can_override = ready and (options["timezone"] == "America/Chicago" or control.get("timezoneSupported", False))
        for index, (mode, label) in enumerate(DISPLAY_MODES):
            button(32 + 306 * index, 502, 288, 72, label, f"override-{mode}",
                   selected=ready and control.get("mode") == mode, disabled=not (ready if mode == "auto" else can_override))
        button(950, 502, 298, 72, "Refresh Status", "refresh-display")
        button(32, 675, 265, 64, "Back to Settings", "back-settings")
        button(930, 675, 318, 64, "Save Schedule", "save-schedule")
    return {"title": title, "description": description, "buttons": buttons, "message": message}


def edit_time(state, action):
    if action in ("cancel-time", "set-time"):
        if action == "set-time":
            digits = state["digits"]
            state["options"][state["editing"]] = digits[:2] + ":" + digits[2:]
        state.pop("editing")
        state.pop("digits")
        return
    key = action.removeprefix("time-")
    if key == "clear":
        state["digits"] = ""
    elif key == "backspace":
        state["digits"] = state["digits"][:-1]
    else:
        digits = state["digits"] + key
        pos = len(digits)
        if pos > 4 or (pos == 1 and key > "2") or (pos == 2 and digits > "23") or (pos == 3 and key > "5"):
            state["message"] = "Enter a time from 00:00 to 23:59."
        else:
            state["digits"] = digits


def tap(state, action, api):
    if not any(row[5] == action and not row[7] for row in view(state)["buttons"]):
        return
    state.pop("message", None)
    options = state["options"]
    try:
        if state.get("editing"):
            edit_time(state, action)
        elif action.startswith("interval-"):
            options["intervalSeconds"] = int(action.removeprefix("interval-"))
        elif action.startswith("order-"):
            options["imageOrder"] = action.removeprefix("order-")
        elif action.startswith("edit-"):
            state.update(editing=action.removeprefix("edit-"), digits="")
        elif action == "schedule-enabled":
            options["enabled"] = not options["enabled"]
        elif action in ("save-slideshow", "save-schedule"):
            slideshow = action == "save-slideshow"
            route = SLIDESHOW if slideshow else SCHEDULE
            values = slideshow_values if slideshow else schedule_values
            current = values(api(route))
            if current != state["baseline"]:
                state.update(options=current.copy(), baseline=current,
                             message="Settings changed in the panel. Review the latest choices.")
                return
            response = api(SLIDESHOW + "/preferences" if slideshow else SCHEDULE, options)
            actual = values(response)
            state.update(options=actual.copy(), baseline=actual,
                         message="Slideshow change requested." if slideshow else "Display schedule saved.")
        elif action == "refresh-display":
            state["control"] = api(DISPLAY)
        elif action.startswith("override-"):
            mode = action.removeprefix("override-")
            api(DISPLAY, {"mode": mode})
            state["message"] = "Display request sent."
    except (OSError, ValueError, KeyError, RuntimeError):
        state["message"] = "Could not apply that change. Try again."

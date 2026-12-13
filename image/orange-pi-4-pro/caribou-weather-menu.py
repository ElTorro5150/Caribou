"""On-frame Weather and Clock controls backed by the settings panel API."""

import math


WEATHER_API = "/api/weather"
WIDTH = 578
LEFT = 32
RIGHT = 670
CORNERS = {
    "upper-left": "Upper left",
    "upper-right": "Upper right",
    "lower-left": "Lower left",
    "lower-right": "Lower right",
    "random": "Random per photo",
}
UNITS = {"fahrenheit": "Fahrenheit (°F)", "celsius": "Celsius (°C)"}
STYLES = {"digital": "Digital", "analog": "Analog"}
FORMATS = {"12": "12-hour", "24": "24-hour"}
CHOICES = {"units": UNITS, "corner": CORNERS, "clockStyle": STYLES,
           "clockFormat": FORMATS, "clockCorner": CORNERS}
TOGGLES = ("enabled", "hourlyForecastEnabled", "showLocation", "showSource", "clockEnabled", "combineWidgets")


def preferences(response):
    clock = response["clock"]
    return {
        "enabled": response["enabled"], "units": response["units"], "corner": response["corner"],
        "hourlyForecastEnabled": response.get("hourlyForecastEnabled", True),
        "showLocation": response["showLocation"], "showSource": response["showSource"],
        "clockEnabled": clock["enabled"], "clockFormat": clock["format"],
        "clockStyle": clock.get("style", "digital"), "clockCorner": clock["corner"],
        "combineWidgets": clock["combined"],
    }


def refresh_state(state, response, changes=None):
    saved = preferences(response)
    weather = response.get("weather") or {}
    state.update(saved=saved, draft={**saved, **(changes or {})}, location=response.get("location"),
                 temperatureF=weather.get("temperatureF"), condition=weather.get("description"),
                 time=response["clock"].get("text"))


def initial(section, api):
    if section != "weather-clock":
        raise ValueError("Unexpected Weather & Clock section")
    state = {"step": section, "tab": "weather", "message": ""}
    refresh_state(state, api(WEATHER_API))
    return state


def changes(state):
    return {field: value for field, value in state["draft"].items() if state["saved"][field] != value}


def limited(label, limit):
    text = str(label or "").strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def weather_line(state):
    value = state.get("temperatureF")
    if type(value) not in (int, float) or not math.isfinite(value):
        return "Weather has not loaded."
    if state["draft"]["units"] == "celsius":
        temperature = f"{(value-32)*5/9:.0f}°C"
    else:
        temperature = f"{value:.0f}°F"
    description = limited(state.get("condition"), 34)
    return f"{temperature} · {description}" if description else temperature


def view(state):
    draft = state["draft"]
    weather = state["tab"] == "weather"
    buttons = []

    def button(x, y, w, label, action, selected=False, disabled=False):
        buttons.append([x, y, w, 62, label, action, selected, disabled])

    def toggle(x, y, label, field):
        enabled = draft[field]
        button(x, y, WIDTH, f"{label}: {'On' if enabled else 'Off'}", field, enabled)

    def choice(x, y, label, field):
        button(x, y, WIDTH, f"{label}: {CHOICES[field][draft[field]]}", field)

    button(LEFT, 270, 270, "Weather", "tab-weather", weather)
    button(318, 270, 270, "Clock", "tab-clock", not weather)
    if weather:
        lines = [[LEFT, 249, f"Location: {limited(state.get('location'), 38) or 'Not set'}", WIDTH],
                 [RIGHT, 249, weather_line(state), WIDTH]]
        toggle(LEFT, 350, "Show weather", "enabled")
        choice(RIGHT, 350, "Temperature", "units")
        choice(LEFT, 431, "Weather corner", "corner")
        toggle(RIGHT, 431, "Location label", "showLocation")
        toggle(LEFT, 512, "Source label", "showSource")
        button(RIGHT, 512, WIDTH, "Change Location", "weather-location")
        button(LEFT, 593, WIDTH, "Refresh Weather", "weather-refresh")
        toggle(RIGHT, 593, "Show hourly forecast", "hourlyForecastEnabled")
    else:
        lines = [[LEFT, 249, f"Current time: {limited(state.get('time'), 30)}"]] if state.get("time") else []
        toggle(LEFT, 350, "Show clock", "clockEnabled")
        choice(RIGHT, 350, "Clock style", "clockStyle")
        choice(LEFT, 431, "Time format", "clockFormat")
        choice(RIGHT, 431, "Clock corner", "clockCorner")
        toggle(LEFT, 512, "Combine weather and clock", "combineWidgets")
    button(LEFT, 680, 310, "Back to Settings", "back-settings")
    button(882, 680, 366, "Save", "weather-save", True, not changes(state))
    return {"title": "Weather & Clock", "description": "Choose what appears during the slideshow.",
            "message": state["message"], "buttons": buttons, "lines": lines}


def tap(state, action, api):
    if not any(row[5] == action and not row[7] for row in view(state)["buttons"]):
        return
    state["message"] = ""
    if action.startswith("tab-"):
        state["tab"] = action.removeprefix("tab-")
    elif action in TOGGLES:
        state["draft"][action] = not state["draft"][action]
    elif action in CHOICES:
        choices = tuple(CHOICES[action])
        index = choices.index(state["draft"][action])
        state["draft"][action] = choices[(index + 1) % len(choices)]
    elif action == "weather-save":
        try:
            refresh_state(state, api(WEATHER_API, changes(state)))
            state["message"] = "Weather and clock settings saved."
        except (OSError, ValueError, KeyError):
            state["message"] = "Could not save. Your changes are still on this screen."
    elif action == "weather-refresh":
        try:
            refresh_state(state, api(WEATHER_API + "/refresh", {}), changes(state))
            state["message"] = "Weather refreshed."
        except (OSError, ValueError, KeyError):
            state["message"] = "Could not refresh weather. Try again when connected."

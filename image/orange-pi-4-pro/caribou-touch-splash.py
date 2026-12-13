"""Touchscreen draft and layout for the shared startup screen preferences."""

GROUP_LABELS = {"regular": "Regular", "holiday": "Holiday", "extras": "Extras"}


def artwork_groups(catalog):
    titles = catalog.get("titles", {})
    windows = catalog.get("holidayWindows", {})
    pools = catalog.get("holidayPools", {})
    return {
        "regular": [(name, titles.get(name, name.removesuffix(".png")), "Regular screens", None)
                    for name in catalog["general"]],
        "holiday": [(name, titles.get(name, name.removesuffix(".png")),
                     windows.get(key, {}).get("label", key.replace("_", " ").title()), key)
                    for key, representative in catalog["holidays"].items()
                    for name in pools.get(key) or (representative,)],
        "extras": [(name, title, "Preview only", None)
                   for name, title in catalog.get("previewOnly", {}).items()],
    }


def initial(preferences, catalog):
    choices = catalog["general"]
    preferred = preferences["fixed"]
    return {
        "preferences": {**preferences, "disabledHolidays": list(preferences["disabledHolidays"])},
        "group": "regular",
        "positions": {"regular": choices.index(preferred) if preferred in choices else 0},
    }


def selection(state, groups):
    group = state["group"]
    images = groups[group]
    index = min(state["positions"].get(group, 0), max(0, len(images) - 1))
    return index, images[index] if images else (None, "", "", None)


def view(state, catalog):
    groups = artwork_groups(catalog)
    group = state["group"]
    index, (name, title, group_label, holiday) = selection(state, groups)
    prefs = state["preferences"]
    enabled = prefs["enabled"]
    is_fixed = prefs["mode"] == "fixed"
    holidays = prefs["holidaysEnabled"]
    count = len(groups[group])
    buttons = []

    def button(x, y, w, h, label, action, selected=False, disabled=False):
        buttons.append([x, y, w, h, label, action, selected, disabled])

    tabs = [key for key in GROUP_LABELS if key != "extras" or groups[key]]
    width = (468 - (len(tabs) - 1) * 12) // len(tabs)
    for position, key in enumerate(tabs):
        button(780 + position * (width + 12), 148, width, 62, GROUP_LABELS[key],
               f"splash-group-{key}", key == group, not groups[key])

    button(32, 677, 189, 64, "Previous", "splash-previous", disabled=index == 0)
    button(543, 677, 189, 64, "Next", "splash-next", disabled=index >= count - 1)
    button(780, 245, 468, 64, "Startup screen: On" if enabled else "Startup screen: Off",
           "splash-enabled", enabled)
    button(780, 325, 228, 64, "Fixed", "splash-fixed", is_fixed)
    button(1020, 325, 228, 64, "Shuffle", "splash-shuffle", not is_fixed)
    button(780, 405, 468, 64, "Use This Screen", "splash-use",
           disabled=group != "regular" or name is None or is_fixed and name == prefs["fixed"])
    button(780, 485, 468, 64, "Holiday screens: On" if holidays else "Holiday screens: Off",
           "splash-holidays", holidays)
    if holiday is not None:
        holiday_enabled = holiday not in prefs["disabledHolidays"]
        button(780, 565, 468, 64, "This holiday: On" if holiday_enabled else "This holiday: Off",
               "splash-holiday-enabled", holiday_enabled, not holidays)
    button(720, 677, 288, 64, "Back to Settings", "splash-back")
    button(1020, 677, 228, 64, "Save", "splash-save", True,
           prefs["fixed"] not in catalog["general"])

    if group == "regular" and name and name == prefs["fixed"]:
        group_label += " · Preferred"
    return {
        "buttons": buttons, "previewName": name, "previewTitle": title,
        "previewGroup": group_label, "previewPage": f"{index + 1} / {count}" if count else "",
        "message": state.get("message", ""),
    }


def tap(state, catalog, action):
    """Update the draft. Return whether the caller should save it."""
    buttons = view(state, catalog)["buttons"]
    if not any(item[5] == action and not item[7] for item in buttons):
        return False
    if action == "splash-save":
        return True
    state.pop("message", None)
    group = state["group"]
    prefs = state["preferences"]
    index, (name, _, _, holiday) = selection(state, artwork_groups(catalog))
    if action.startswith("splash-group-"):
        state["group"] = action.removeprefix("splash-group-")
    elif action in ("splash-previous", "splash-next"):
        state["positions"][group] = index + (1 if action == "splash-next" else -1)
    elif action == "splash-enabled":
        prefs["enabled"] = not prefs["enabled"]
    elif action in ("splash-fixed", "splash-shuffle"):
        prefs["mode"] = action.removeprefix("splash-")
    elif action == "splash-use":
        prefs.update(mode="fixed", fixed=name)
        state["message"] = "Tap Save to use this screen."
    elif action == "splash-holidays":
        prefs["holidaysEnabled"] = not prefs["holidaysEnabled"]
    elif action == "splash-holiday-enabled":
        disabled = prefs["disabledHolidays"]
        if holiday in disabled:
            disabled.remove(holiday)
        else:
            disabled.append(holiday)
    return False

"""On-frame photo browsing backed by the settings panel's photo library."""

import base64
import binascii
from urllib.error import HTTPError


PHOTOS = "/internal/touch/photos"
PREVIEW = "/internal/touch/photo-preview"
DELETE = "/api/photos/delete"
PAGE_SIZE = 6
MAX_PREVIEW_BYTES = 40 * 1024
PREVIEW_PREFIX = "data:image/jpeg;base64,"
SORTS = {"newest": "Newest", "oldest": "Oldest", "name": "Name", "largest": "Largest"}


def load_page(state, api, page):
    try:
        response = api(PHOTOS, parameters={"sort": state["sort"], "page": page})
        photos, total = response["photos"], response["total"]
        page, more = response["page"], response["hasMore"]
        if (type(total) is not int or total < 0 or type(page) is not int
                or not 0 <= page <= max(0, (total - 1) // PAGE_SIZE)
                or type(more) is not bool or not isinstance(photos, list)
                or len(photos) > min(total, PAGE_SIZE)
                or any(not isinstance(photo, dict) or not isinstance(photo.get("name"), str)
                       or not photo["name"] or type(photo.get("bytes")) is not int
                       or photo["bytes"] < 0 for photo in photos)):
            raise ValueError("Invalid photo listing")
    except (OSError, ValueError, KeyError, TypeError):
        state["message"] = "Could not load photos. Tap Refresh to try again."
        return False
    state.update(photos=photos, total=total, page=page, more=more,
                 selected=None, preview=None, confirming=False)
    return True


def initial(section, api):
    if section != "photos":
        raise ValueError("Unexpected photo settings page")
    state = {"step": section, "sort": "newest", "page": 0, "photos": [], "total": None,
             "more": False, "selected": None, "preview": None, "confirming": False, "message": ""}
    load_page(state, api, 0)
    return state


def jpeg_preview(value):
    if not isinstance(value, str) or not value.startswith(PREVIEW_PREFIX):
        return None
    encoded = value.removeprefix(PREVIEW_PREFIX)
    if len(encoded) > (MAX_PREVIEW_BYTES + 2) // 3 * 4:
        return None
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(data) <= MAX_PREVIEW_BYTES and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return value
    return None


def title_for(name, limit=43):
    label = " ".join(name.split()) or "Unnamed photo"
    return label if len(label) <= limit else label[:limit - 1].rstrip() + "\u2026"


def photo_size(size):
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


def view(state):
    buttons = []
    lines = []
    selected = state["selected"]
    preview = state["preview"]
    confirming = state["confirming"]
    message = state["message"]

    def button(x, y, width, height, label, action, *, selected=False, disabled=False):
        buttons.append([x, y, width, height, label, action, selected, disabled])

    if confirming:
        title, description = "Delete Photo", "Delete this photo from Caribou?"
        lines.append([32, 306, "This removes the display copy from the frame."])
        lines.append([656, 267, title_for(selected["name"])])
        button(32, 700, 254, 58, "Cancel", "photo-cancel-delete")
        button(930, 700, 318, 58, "Delete Photo", "photo-confirm-delete")
    else:
        title, description = "Photos", "Browse your photos or add more from your phone."
        total = state["total"]
        if total is not None:
            page_count = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            photos = "1 photo" if total == 1 else f"{total} photos"
            lines.append([32, 260, f"{photos}  \u00b7  Page {state['page'] + 1} of {page_count}"])
        for index, (key, label) in enumerate(SORTS.items()):
            button(32 + 151 * index, 273, 140, 52, label, f"photo-sort-{key}", selected=state["sort"] == key)
        for index, photo in enumerate(state["photos"]):
            button(32, 342 + 55 * index, 592, 48, title_for(photo["name"]), f"photo-row-{index}",
                   selected=photo == selected)
        if selected:
            lines.append([656, 267, title_for(selected["name"])])
            lines.append([656, 663, photo_size(selected["bytes"])])
            button(958, 630, 290, 56, "Delete Photo", "photo-delete", disabled=total <= 1)
            if total == 1 and not message:
                message = "Add another photo before deleting the last one."
        elif total == 0:
            lines.append([32, 382, "No photos yet. Tap Add Photos to get started."])
        elif total:
            lines.append([675, 316, "Select a photo to preview it."])
        button(32, 700, 250, 58, "Back to Settings", "back-settings")
        button(296, 700, 158, 58, "Previous", "photo-previous", disabled=state["page"] == 0)
        button(468, 700, 156, 58, "Next", "photo-next", disabled=not state["more"])
        button(656, 700, 246, 58, "Refresh", "photo-refresh")
        button(930, 700, 318, 58, "Add Photos", "open-photo-pairing", selected=True)

    return {"title": title, "description": description, "buttons": buttons, "lines": lines,
            "message": message, "photoPreview": preview, "photoConfirm": confirming}


def select_photo(state, api, index):
    photo = state["photos"][index]
    state.update(selected=photo, preview=None)
    try:
        data = api(PREVIEW, parameters={"name": photo["name"]})
        state["preview"] = jpeg_preview(data["preview"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not state["preview"]:
        state["message"] = "Preview unavailable."


def delete_photo(state, api):
    name = state["selected"]["name"]
    try:
        response = api(DELETE, {"filename": name, "confirmName": name})
        if response.get("ok") is not True or response.get("deleted") != name:
            raise ValueError("Unconfirmed deletion")
    except HTTPError as error:
        if error.code in (404, 409):
            state.update(confirming=False, selected=None, preview=None)
            load_page(state, api, state["page"])
            state["message"] = ("Add another photo before deleting the last one." if error.code == 409
                                else "This photo is no longer in the library.")
        else:
            state["message"] = "Could not delete the photo. Try again."
        return
    except (OSError, ValueError):
        state["message"] = "Could not confirm the deletion. Cancel and refresh before trying again."
        return

    page = state["page"]
    state.update(confirming=False, selected=None, preview=None, photos=[], total=None, page=0, more=False)
    if load_page(state, api, page):
        state["message"] = "Photo deleted."
    else:
        state["message"] = "Photo deleted. Tap Refresh to reload the library."


def tap(state, action, api):
    if not any(row[5] == action and not row[7] for row in view(state)["buttons"]):
        return
    state["message"] = ""
    if action.startswith("photo-sort-"):
        previous = state["sort"]
        state["sort"] = action.removeprefix("photo-sort-")
        if not load_page(state, api, 0):
            state["sort"] = previous
    elif action in {"photo-previous", "photo-next", "photo-refresh"}:
        offset = {"photo-previous": -1, "photo-next": 1, "photo-refresh": 0}[action]
        load_page(state, api, state["page"] + offset)
    elif action.startswith("photo-row-"):
        select_photo(state, api, int(action.removeprefix("photo-row-")))
    elif action == "photo-delete":
        state["confirming"] = True
    elif action == "photo-cancel-delete":
        state["confirming"] = False
    elif action == "photo-confirm-delete":
        delete_photo(state, api)

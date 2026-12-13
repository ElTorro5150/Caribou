"""Unprivileged preference for the separately installed startup display service."""
import json
import os
from pathlib import Path
import tempfile

ARTWORK = Path('/usr/share/caribou')


def artwork_catalog(root=ARTWORK):
    try:
        data = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    art = {name for name in data["art"] if isinstance(name, str)
           and Path(name).name == name and name.endswith(".png") and (root / name).is_file()}
    pools = {key: [name for name in names if name in art] for key, names in data.get("holidayPools", {}).items()}
    pools = {key: names for key, names in pools.items() if names}
    general = [name for name in data["general"] if name in art]
    if data["default"] in art and data["default"] not in general:
        general.insert(0, data["default"])
    return {"default": data["default"],
            "defaultMode": data.get("defaultMode", "fixed"),
            "holidayPools": pools,
            "titles": data.get("titles", {}),
            "holidayWindows": data.get("holidayWindows", {}),
            "previewOnly": {name: title for name, title in data.get("previewOnly", {}).items()
                            if name in art and isinstance(title, str)},
            "general": general,
            "holidays": ({key: names[0] for key, names in pools.items()} if "holidayPools" in data else
                         {key: name for key, name in data["holidays"].items() if name in art})}


def validate(value, catalog=None):
    if not isinstance(value, dict) or type(value.get("enabled")) is not bool:
        raise ValueError("invalid_splash_setting")
    if set(value) == {"enabled"}:
        return value
    fields = {"enabled", "mode", "fixed", "holidaysEnabled", "disabledHolidays"}
    if (catalog is None or set(value) != fields or value["mode"] not in ("fixed", "shuffle")
            or value["fixed"] not in catalog["general"] or type(value["holidaysEnabled"]) is not bool):
        raise ValueError("invalid_splash_setting")
    disabled = value["disabledHolidays"]
    if (not isinstance(disabled, list) or len(disabled) > len(catalog["holidays"])
            or any(not isinstance(date, str) or date not in catalog["holidays"] for date in disabled)
            or len(disabled) != len(set(disabled))):
        raise ValueError("invalid_splash_setting")
    return value


def preferences(path, catalog=None):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {"enabled": True}
    if catalog is not None and isinstance(data, dict) and set(data) == {"enabled"}:
        data = {"mode": catalog.get("defaultMode", "fixed"), "fixed": catalog["default"], "holidaysEnabled": True,
                "disabledHolidays": [], **data}
    return validate(data, catalog)


def save(path, value, catalog=None, *, owner=None):
    value = validate(value, catalog)
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.splash-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            if owner is not None:
                os.fchown(out.fileno(), *owner)
            json.dump(value, out)
            out.write('\n');out.flush();os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def installed(caribou=False):
    path = Path('/etc/systemd/system') / ('caribou-startup-splash.service' if caribou else 'steve-startup-splash.service')
    try:
        info = path.lstat()
        return path.is_file() and not path.is_symlink() and info.st_uid == 0 and not info.st_mode & 0o022
    except OSError:
        return False

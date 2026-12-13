"""Apply and recover a Caribou data transaction after the owner restore gate."""
from pathlib import Path
import pwd

from controller import Controller
from restore_transaction import Transaction


PHOTOS = Path("/var/lib/steveos-frameos-smoke/assets")
SETTINGS = Path("/var/lib/steveos-ssmp")
WEATHER = Path("/var/lib/steveos-weather")


def transaction(checkpoint, *, photos=PHOTOS, settings=SETTINGS, weather=WEATHER):
    owner = pwd.getpwnam("steve")
    return Transaction(
        {"photos": photos, "settings": settings},
        checkpoint,
        owner_uid=owner.pw_uid,
        owner_gid=owner.pw_gid,
        database_name="ssmp.sqlite3",
        weather_root=weather,
    )



SLIDESHOW_UNIT = "steveos-frameos-smoke.service"
# Use the live appliance's unit names so the controller can recover the same
# service set recorded before a restore.
RESTORE_UNITS = (
    "steve-backup.timer",
    "steveos-weather-refresh.timer",
    "steve-display-schedule.timer",
    "steveos-ssmp-display.path",
    "steve5150-caddy.service",
    "steve5150-app.service",
    "steve5150-tailnet.service",
    SLIDESHOW_UNIT,
)


def controller(adapter):
    return Controller(adapter, units=RESTORE_UNITS, slideshow_unit=SLIDESHOW_UNIT)

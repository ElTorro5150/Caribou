"""Stage v1.6 local integrations into the factory root."""
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import sys
from zipfile import ZipFile


def stage(root, profile):
    app = root / "srv/frameos/steve5150/app"
    web = app / "steve5150"
    inputs = profile / "integrations"
    for name in ("voice_switch.py", "calendar_connections.py", "templates/integrations.html", "static/caribou-integrations.js"):
        shutil.copyfile(inputs / name, web / name)
    deps = app / "calendar-deps"
    deps.mkdir()
    for line in (inputs / "calendar-wheels.sha256").read_text().splitlines():
        digest, name = line.split()
        if Path(name).name != name or not name.endswith("-none-any.whl"):
            raise ValueError("Calendar dependencies must be pure Python wheels")
        wheel = inputs / name
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
            raise ValueError("Calendar wheel checksum mismatch")
        with ZipFile(wheel) as bundle:
            for name in bundle.namelist():
                member = PurePosixPath(name)
                if member.is_absolute() or ".." in member.parts or "\\" in name:
                    raise ValueError("Unexpected wheel path")
            bundle.extractall(deps)

    template = web / "templates/index.html"
    content = template.read_text(encoding="utf-8")
    heading = '      <h2>System</h2>'
    if content.count(heading) != 1:
        raise ValueError("Could not locate the CSMP System section")
    link = '{% if integrations_available %}<p><a class="button secondary" href="/integrations">Calendar &amp; Voice</a></p>{% endif %}'
    if link not in content:
        template.write_text(content.replace(heading, f"{heading}\n      {link}"), encoding="utf-8")

    access = inputs / "templates/access_mode.html"
    if access.is_file():
        marker = root / "etc/caribou/home-access-mode"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        with (root / "etc/steveos/ssmp.env").open("a", encoding="ascii") as env:
            env.write("\nCARIBOU_HOME_ACCESS_MODE=1\n")
        shutil.copyfile(access, web / "templates/access_mode.html")
        shutil.copyfile(inputs / "static/caribou-access-mode.js", web / "static/caribou-access-mode.js")
        installed = template.read_text(encoding="utf-8")
        end = "  </main>"
        if installed.count(end) != 1:
            raise ValueError("Could not locate CSMP main section")
        include = '{% include "access_mode.html" %}'
        if installed.count(include) > 1:
            raise ValueError("Duplicate CSMP access panel")
        if include not in installed:
            template.write_text(installed.replace(end, "    " + include + "\n" + end), encoding="utf-8")
        panel = web / "static/steve5150.js"
        javascript = panel.read_text(encoding="utf-8")
        previous = "    const authenticated = await checkSession();\n    if (!authenticated) await initializePairing();"
        current = "    if (pairingToken) await initializePairing();\n    else await checkSession();"
        if javascript.count(previous) + javascript.count(current) != 1:
            raise ValueError("Expected exactly one CSMP pairing entry point")
        if previous in javascript:
            panel.write_text(javascript.replace(previous, current), encoding="utf-8")

    systemd = root / "etc/systemd/system"
    for suffix in ("service", "timer"):
        name = f"caribou-calendar-sync.{suffix}"
        shutil.copyfile(inputs / name, systemd / name)
    (systemd / "timers.target.wants/caribou-calendar-sync.timer").symlink_to("../caribou-calendar-sync.timer")
    # The same Python environment expands recurrence during a local iCalendar upload.
    dropins = systemd / "steve5150-app.service.d"
    dropins.mkdir(exist_ok=True)
    (dropins / "65-calendar-deps.conf").write_text(
        "[Service]\nEnvironment=PYTHONPATH=/srv/frameos/steve5150/app:"
        "/srv/frameos/steve5150/app/arm64-runtime:/srv/frameos/steve5150/app/calendar-deps\n", encoding="ascii")
    with (root / "etc/steveos/ssmp.env").open("a", encoding="utf-8") as env:
        env.write("CARIBOU_INTEGRATIONS=1\n")


if __name__ == "__main__":
    stage(*map(Path, sys.argv[1:]))

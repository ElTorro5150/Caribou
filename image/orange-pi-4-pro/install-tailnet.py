"""Stage owner-controlled remote access on an offline Caribou Orange Pi image."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

DAEMON_SHA256 = "b975caad21103ab3086998b56e0003181e7473819921226bb22d243a4df7e7f6"
PROVISIONED = "/var/lib/steveos/owner-ready"
IDENTITY = "steveos-restore-identity.service"


def install(root, source, *, live_trial=False):
    root, source = Path(root), Path(source)
    inventory_module = runpy.run_path(str(source / "tailscale-management/inventory.py"))
    payload = inventory_module["payload"](source)
    lib = inventory_module["LIB"]
    inventory_name = lib + "inventory.json"
    record = json.loads(payload.pop(inventory_name))
    daemon = root / "usr/lib/systemd/system/tailscaled.service"
    if hashlib.sha256(daemon.read_bytes()).hexdigest() != DAEMON_SHA256:
        raise ValueError("Unexpected vendor Tailscale unit")
    if live_trial and (root != Path("/") or not (root / PROVISIONED.lstrip("/")).is_file()):
        raise ValueError("Live trial requires the provisioned Orange Pi")
    if not live_trial and (root / PROVISIONED.lstrip("/")).exists():
        raise ValueError("Use a fresh offline Caribou image")
    for name, content in payload.items():
        if name.startswith(lib) or name.endswith((".service", ".conf")):
            content = content.replace(b"/run/steve-provisioned", PROVISIONED.encode())
        if name.endswith((".service", "95-steve-readiness.conf")):
            text = content.decode()
            for unit in ("steve-firstboot.service", "steve-backup-recover.service", "steve-backup-post.service"):
                text = text.replace(" " + unit, "")
            text = text.replace("Requires=steve-firstboot.service\n", f"Requires={IDENTITY}\n")
            text = text.replace("Requires=steve-backup-recover.service\n", f"Requires={IDENTITY}\n")
            text = text.replace("After=local-fs.target\n", f"After=local-fs.target {IDENTITY}\n")
            text = text.replace("User=sonic", "User=steve").replace("Group=sonic", "Group=steve")
            if name.endswith("steve5150-tailnet.service"):
                text = text.replace("/srv/frameos/steve5150/config.env", "/etc/steveos/ssmp.env")
                text = text.replace(
                    "ExecStart=/srv/frameos/steve5150/venv/bin/gunicorn",
                    "Environment=PYTHONPATH=/srv/frameos/steve5150/app:/srv/frameos/steve5150/app/arm64-runtime\n"
                    "ExecStart=/usr/bin/python3 -P -B -m gunicorn",
                )
                text = text.replace("/srv/assets /srv/frameos/state/steve5150/app /srv/frameos/state/steve5150/staging",
                                    "/var/lib/steveos-frameos-smoke/assets /var/lib/steveos-ssmp /var/lib/steveos-weather")
                text = text.replace("/srv/frameos/state/steve5150/caddy-data /srv/frameos/state/steve5150/caddy-config",
                                    "-/var/lib/steveos-caddy")
            content = text.encode()
        payload[name] = content
    record["files"] = {name: hashlib.sha256(payload[lib + name]).hexdigest() for name in record["files"]}
    record["dependencies"] = {name: hashlib.sha256(payload[name.lstrip("/")]).hexdigest()
                              for name in record["dependencies"]}
    payload[inventory_name] = (json.dumps(record, sort_keys=True) + "\n").encode()
    for name, content in payload.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        dest.chmod(0o644)
    # SSMP must traverse this directory to verify the pinned broker file.
    (root / lib).chmod(0o711)
    for name, mode in (("steve-tailnet-owner", 0o700), ("steve-tailnet-public", 0o755), ("steve-backup-panel", 0o700)):
        state = root / "var/lib" / name
        state.mkdir(mode=mode, exist_ok=True)
        if state.is_symlink() or any(state.iterdir()):
            raise ValueError("Remote access state must be empty")
        state.chmod(mode)
    subprocess.run(["systemctl", f"--root={root}", "disable", "tailscaled.service"], check=True)
    subprocess.run(["systemctl", f"--root={root}", "mask", "tailscaled.service"], check=True)
    subprocess.run(["systemctl", f"--root={root}", "enable", "steve-tailnet-control.service"], check=True)

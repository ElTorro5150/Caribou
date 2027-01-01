"""Run one Firefox ESR sign-in session on the Orange Pi display."""
import fcntl
import ipaddress
import os
from pathlib import Path
import pwd
import runpy
import secrets
import subprocess
import sys
import time

RUN = Path("/run/steveos-portal")
CLAIM = RUN / "display-claimed"
BROWSER = "steveos-portal-browser.service"
FRAME = "steveos-frameos-smoke.service"
TABLE = "8789"
PRIORITY = "10879"
FIREWALL = "steveos_portal"
DISPLAY = ":89"
INSTALLING = Path("/run/caribou-updates/installing")
TERMINAL = Path("/run/caribou-terminal/display-claimed")


def call(*argv, env=None, input=None, check=True):
    return subprocess.run(argv, input=input, env=env, timeout=12, check=check,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def ctl(*argv, check=True):
    return call("/usr/bin/systemctl", *argv, check=check)


def ip(*argv):
    return call("/usr/bin/ip", "-4", *argv)


def nm(field):
    return call("/usr/bin/nmcli", "-g", field, "device", "show", "wlan0")


def wlan():
    if not nm("GENERAL.STATE").startswith("100 "):
        raise ValueError("Connect Wi-Fi before opening sign-in.")
    address = ipaddress.IPv4Interface(nm("IP4.ADDRESS").splitlines()[0])
    gateway = ipaddress.IPv4Address(nm("IP4.GATEWAY"))
    servers = [ipaddress.IPv4Address(value) for value in nm("IP4.DNS").splitlines()][:3]
    if not servers or address.ip.is_link_local or gateway.is_loopback or gateway not in address.network:
        raise ValueError("Wi-Fi sign-in needs an IPv4 address, gateway and DNS.")
    if any(server.is_loopback or server.is_unspecified for server in servers):
        raise ValueError("Wi-Fi supplied unusable DNS servers.")
    return address, gateway, servers, nm("GENERAL.CON-UUID")


def write(name, data):
    (RUN / name).write_text(data, encoding="utf-8")


def configure_network(uid, address, gateway, servers):
    if call("/usr/bin/ip", "-4", "route", "show", "table", TABLE, check=False) or ip("rule", "show", "priority", PRIORITY):
        raise ValueError("Portal route table is already in use.")
    firewall = f"""table inet {FIREWALL} {{
  chain output {{
    type filter hook output priority filter; policy accept;
    meta skuid {uid} oifname != "wlan0" drop
    meta skuid {uid} meta nfproto ipv6 drop
    meta skuid {uid} ip daddr {{ {', '.join(map(str, servers))} }} udp dport 53 accept
    meta skuid {uid} ip daddr {{ {', '.join(map(str, servers))} }} tcp dport 53 accept
    meta skuid {uid} tcp dport {{ 80, 443, 2050, 8080, 8443 }} accept
    meta skuid {uid} drop
  }}
}}
"""
    call("/usr/sbin/nft", "create", "table", "inet", FIREWALL)
    (RUN / "firewall-created").touch()
    # Keep the dedicated UID behind the firewall until its route is installed.
    call("/usr/sbin/nft", "-f", "-", input=firewall)
    (RUN / "routing-created").touch()
    ip("route", "add", "table", TABLE, str(address.network), "dev", "wlan0", "src", str(address.ip))
    ip("route", "add", "table", TABLE, "default", "via", str(gateway), "dev", "wlan0", "src", str(address.ip))
    ip("rule", "add", "priority", PRIORITY, "uidrange", f"{uid}-{uid}", "lookup", TABLE)
    write("gateway", str(gateway) + "\n")
    write("resolv.conf", "".join(f"nameserver {server}\n" for server in servers))
    nss = Path("/etc/nsswitch.conf").read_text().splitlines()
    write("nsswitch.conf", "\n".join("hosts: files dns" if line.startswith("hosts:") else line for line in nss) + "\n")


def claim_display():
    # Serialize the handoff with the updater, then release the lock. The
    # marker vetoes installs for the rest of the guest sign-in session.
    client = runpy.run_path("/usr/local/libexec/caribou-updates/client.py")
    try:
        with client["transaction"]():
            if INSTALLING.exists() or TERMINAL.exists():
                return False
            CLAIM.touch(exist_ok=False)
            if INSTALLING.exists() or TERMINAL.exists():
                CLAIM.unlink()
                return False
            return True
    except BlockingIOError:
        return False


def session():
    if INSTALLING.exists() or TERMINAL.exists():
        return
    address, gateway, servers, connection = wlan()
    owner = pwd.getpwnam("steve-portal")
    configure_network(owner.pw_uid, address, gateway, servers)
    home = RUN / "home"
    home.mkdir(mode=0o700)
    # An additional read-only bind in the browser unit prevents Firefox
    # downloading into this folder, even under the default fallback path.
    (home / "Downloads").mkdir(mode=0o555)
    os.chown(home, owner.pw_uid, owner.pw_gid)
    auth = RUN / "Xauthority"
    auth.touch(mode=0o600)
    call("/usr/bin/xauth", "-f", str(auth), "add", DISPLAY, "MIT-MAGIC-COOKIE-1", secrets.token_hex(16))
    os.chown(auth, 0, owner.pw_gid)
    auth.chmod(0o640)
    if not claim_display():
        return
    ctl("stop", FRAME)
    environment = dict(os.environ, DISPLAY=DISPLAY, XAUTHORITY=str(auth))
    xorg = subprocess.Popen([
        "/usr/lib/xorg/Xorg", DISPLAY, "vt7", "-nolisten", "tcp",
        "-auth", str(auth), "-config", "/etc/steveos/portal-xorg.conf",
        "-logfile", str(RUN / "Xorg.log"),
    ])
    try:
        until = time.monotonic() + 20
        while time.monotonic() < until and xorg.poll() is None:
            try:
                call("/usr/bin/xdpyinfo", env=environment)
                break
            except subprocess.SubprocessError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Portal X display did not start.")
        ctl("start", BROWSER)
        while xorg.poll() is None:
            if ctl("show", "-p", "ActiveState", "--value", BROWSER) not in ("active", "activating"):
                break
            if nm("GENERAL.CON-UUID") != connection or str(address) not in nm("IP4.ADDRESS").splitlines():
                break
            time.sleep(1)
    finally:
        call("/usr/bin/systemctl", "stop", BROWSER, check=False)
        if xorg.poll() is None:
            xorg.terminate()
            xorg.wait(timeout=8)


def cleanup():
    try:
        ctl("stop", BROWSER)
        if (RUN / "routing-created").exists():
            call("/usr/bin/ip", "-4", "rule", "del", "priority", PRIORITY, check=False)
            call("/usr/bin/ip", "-4", "route", "flush", "table", TABLE, check=False)
            (RUN / "routing-created").unlink()
        if (RUN / "firewall-created").exists():
            call("/usr/sbin/nft", "delete", "table", "inet", FIREWALL, check=False)
            (RUN / "firewall-created").unlink()
    finally:
        if CLAIM.exists():
            CLAIM.unlink()
            try:
                with open("/dev/tty1", "rb", buffering=0) as console:
                    fcntl.ioctl(console, 0x5606, 1)  # VT_ACTIVATE
            finally:
                if not TERMINAL.exists() and ctl("is-system-running", check=False) != "stopping":
                    ctl("--no-block", "start", FRAME)


if __name__ == "__main__":
    if sys.argv[1:] == ["cleanup"]:
        cleanup()
    else:
        session()

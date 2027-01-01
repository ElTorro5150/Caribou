"""Install and verify the Wi-Fi-only guest browser in the isolated image and its reset seed."""
import json
import os
from pathlib import Path
import stat
import sys

HERE = Path(__file__).resolve().parent
UNITS = "etc/systemd/system/"
POLICY = "etc/firefox/policies/policies.json"
LINK = "usr/share/firefox-esr/distribution/policies.json"
TARGET = "../../../../" + POLICY
FILES = {
    "portal-firefox-policy.json": POLICY,
    "portal-keyboard.xml": "etc/steveos/portal-keyboard.xml",
    "portal-xorg.conf": "etc/steveos/portal-xorg.conf",
}
for base in ("steveos-portal", "steveos-portal-browser"):
    FILES[base + ".py"] = "usr/local/libexec/" + base + ".py"
    FILES[base + ".service"] = UNITS + base + ".service"


def require(ok, reason):
    if not ok:
        raise ValueError("Guest Wi-Fi verification failed: " + reason)


def payload():
    result = {name: (HERE / name).read_bytes().replace(b"\r\n", b"\n") for name in FILES}
    result["portal-keyboard.xml"] = result["portal-keyboard.xml"].replace(b'id="SteveOS Web"', b'id="Caribou Web"')
    require(b'id="Caribou Web"' in result["portal-keyboard.xml"], "keyboard layout")
    for name, data in result.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    browser = result["steveos-portal-browser.py"]
    require(b"/usr/bin/firefox-esr" in browser and b"chromium" not in browser.lower()
            and b"MOZ_DISABLE_CONTENT_SANDBOX" not in browser, "browser launcher")
    service = result["steveos-portal-browser.service"].splitlines()
    require({b"User=steve-portal", b"NoNewPrivileges=yes", b"ProtectSystem=strict",
             b"ConditionPathExists=/run/steveos-portal/display-claimed"} <= set(service), "browser isolation")
    policy = json.loads(result["portal-firefox-policy.json"])["policies"]
    require(policy["DisableSecurityBypass"]["InvalidCertificate"] is True
            and policy["PasswordManagerEnabled"] is False
            and policy["DNSOverHTTPS"] == {"Enabled": False, "Locked": True}
            and policy["DisableDeveloperTools"] is True, "guest policy")
    return result


def check(read, present, link_target):
    for name, data in payload().items():
        require(read(FILES[name]) == data, name)
    require(link_target(LINK) == TARGET, "Firefox distribution policy link")
    require(all(present(x) for x in ("usr/bin/firefox-esr", "usr/lib/firefox-esr/libxul.so",
            "usr/bin/matchbox-keyboard", "usr/bin/matchbox-window-manager", "usr/lib/xorg/Xorg")),
            "missing browser or display stack")
    require(not any(present(x) for x in ("usr/bin/chromium", "usr/lib/chromium/chromium",
            "usr/lib/chromium/chrome-sandbox", "etc/chromium/policies/managed/steveos-portal.json",
            "run/steveos-portal", "var/lib/steveos/owner-ready")), "stale browser or session")
    menu = read("usr/local/libexec/steveos-menu-power.py")
    require(b"Guest Sign-in" in menu and b"steveos-portal.service" in menu and
            b"wifi-tap" in menu and b"upload-start" in menu, "menu controls")
    scenes = json.loads(read("opt/steveos/frameos-smoke/scenes.json"))
    wifi = [json.dumps(s) for s in scenes if s.get("name") == "Settings Wi-Fi"]
    require(len(wifi) == 1 and "data.buttons" in wifi[0] and "wifi-tap" in wifi[0], "settings Wi-Fi dispatch")


def stage(root, install):
    require(os.name == "posix" and root.is_absolute() and root != Path("/")
            and root == root.resolve(strict=True) and root.is_mount(), "mounted build root")
    require((root / "var/lib/steveos-first-run/pending").is_file()
            and not (root / "var/lib/steveos/owner-ready").exists(), "unprovisioned image")
    link = root / LINK
    require(link.parent.resolve() == link.parent, "distribution directory")
    if install:
        for name, data in payload().items():
            path = root / FILES[name]
            require(path.resolve() == path and not path.is_symlink(), "unsafe path " + name)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            if path.exists():
                info = path.lstat()
                require(path != root / POLICY and stat.S_ISREG(info.st_mode)
                        and not info.st_uid and info.st_nlink == 1, "unexpected input " + name)
                path.unlink()
            with path.open("xb") as out:
                out.write(data)
                os.fchmod(out.fileno(), 0o644)
        link.parent.mkdir(mode=0o755, exist_ok=True)
        link.symlink_to(TARGET)
    for rel in FILES.values():
        path = root / rel
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o644, "permissions " + rel)
    require(link.resolve(strict=True) == root / POLICY and link.lstat().st_uid == 0, "policy target")
    check(lambda rel: (root / rel).read_bytes(), lambda rel: os.path.lexists(root / rel),
          lambda rel: os.readlink(root / rel))
    print("VERIFIED_FIREFOX_PORTAL=PASS", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "verify"):
        raise SystemExit("Expected install/verify and offline root.")
    stage(Path(sys.argv[2]), sys.argv[1] == "install")

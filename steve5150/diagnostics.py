"""Read-only local diagnostics; no network probes or privileged commands."""
import ipaddress
import json
import subprocess


def network_addresses() -> dict:
    try:
        result = subprocess.run(
            ["ip", "-j", "-4", "address", "show", "up"],
            capture_output=True, text=True, check=True, timeout=2,
        )
        interfaces = json.loads(result.stdout)
        if not isinstance(interfaces, list):
            raise ValueError("invalid interface data")
        addresses = []
        for interface in interfaces[:64]:
            if not isinstance(interface, dict) or "LOOPBACK" in interface.get("flags", []):
                continue
            name = str(interface.get('ifname', ''))[:64]
            flags = interface.get('flags', [])
            if 'UP' in flags and 'LOWER_UP' not in flags:
                continue
            for entry in interface.get("addr_info", [])[:32]:
                if not isinstance(entry, dict) or entry.get("family") != "inet":
                    continue
                address = ipaddress.IPv4Address(entry.get("local", ""))
                if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
                    continue
                label = ('Ethernet' if name.startswith(('eth', 'en')) else
                         'Upload Wi-Fi' if str(address) == '10.203.0.1' and name.startswith(('wlan', 'wl')) else
                         'Wi-Fi' if name.startswith(('wlan', 'wl')) else 'Network')
                addresses.append({"interface": name, "address": str(address), 'label': label})
        return {"available": True, "addresses": addresses}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return {"available": False, "addresses": []}

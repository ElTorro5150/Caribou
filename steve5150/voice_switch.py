"""Scoped Home Assistant bearer key for the local Caribou screen switch."""
import hashlib
import ipaddress
from hmac import compare_digest
import secrets

from .display_control import atomic_json, load_json


def rotate(path):
    token = secrets.token_urlsafe(32)
    atomic_json(path, {"sha256": hashlib.sha256(token.encode()).hexdigest()})
    return token


def accepts(path, authorization, source):
    try:
        address = ipaddress.ip_address(source)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        local = any(address in subnet for subnet in (
            ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"), ipaddress.ip_network("fc00::/7"),
            ipaddress.ip_network("fe80::/10"),
        ))
    except (ValueError, TypeError):
        return False
    if not local or not authorization.startswith("Bearer "):
        return False
    token = authorization[7:]
    key = (load_json(path) or {}).get("sha256")
    return bool(len(token) == 43 and token.isascii() and isinstance(key, str)
                and compare_digest(key, hashlib.sha256(token.encode()).hexdigest()))

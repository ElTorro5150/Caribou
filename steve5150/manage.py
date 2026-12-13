from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

from . import db
from .vendor.qrcodegen import QrCode


def qr_matrix(text: str):
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    return [[int(qr.get_module(x, y)) for x in range(qr.get_size())]
            for y in range(qr.get_size())]


def terminal_qr(url: str) -> str:
    qr = QrCode.encode_text(url, QrCode.Ecc.MEDIUM)
    size = qr.get_size()
    # Two QR rows per terminal line. The four-module border is part of the QR.
    rows = []
    for y in range(-4, size + 4, 2):
        cells = []
        for x in range(-4, size + 4):
            top = int(qr.get_module(x, y))
            bottom = int(qr.get_module(x, y + 1))
            cells.append(" ▀▄█"[top + 2 * bottom])
        rows.append("\033[30;47m" + "".join(cells) + "\033[0m")
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Steve 5150 local management")
    parser.add_argument(
        "--db",
        default=os.environ.get(
            "STEVE5150_DB", "/srv/frameos/state/steve5150/steve5150.sqlite3"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pair = sub.add_parser("open-pairing", help="Open a short-lived one-device pairing window")
    pair.add_argument("--qr", action="store_true", help="Show the private invitation as a QR in this terminal")
    pair.add_argument("--seconds", type=int, default=120)
    pair.add_argument(
        "--origin",
        default=os.environ.get("STEVE5150_ORIGIN", "https://steve.local:5150"),
    )

    sub.add_parser("touch-upload-qr", help=argparse.SUPPRESS)
    local = sub.add_parser("touch-pairing", help=argparse.SUPPRESS)
    local.add_argument("action", choices=("open", "cancel"))
    sub.add_parser("list-devices", help="List enrolled device labels")

    args = parser.parse_args()
    if args.command == "touch-upload-qr":
        import re
        password = sys.stdin.readline(65).strip()
        if not re.fullmatch(r"[A-Za-z0-9]{24}", password):
            return 2
        print(json.dumps(qr_matrix(f"WIFI:T:WPA;S:Steve-Upload-Test;P:{password};;")))
        return 0
    db.init_db(args.db)

    if args.command == "open-pairing":
        if args.seconds < 30 or args.seconds > 600:
            parser.error("--seconds must be between 30 and 600")
        if args.qr and not sys.stdout.isatty():
            parser.error("--qr requires an interactive terminal")
        token, expires = db.open_pairing(args.db, args.seconds)
        url = f"{args.origin}/?pair={token}"
        print("PAIRING ENABLED")
        print(f"expires={datetime.fromtimestamp(expires).isoformat(timespec='seconds')}")
        print(f"url={url}")
        if args.qr:
            print(terminal_qr(url))
        print("Treat this one-time URL as sensitive until it expires.")
        return 0

    if args.command == "touch-pairing":
        if args.action == "cancel":
            db.consume_pairing_token(args.db, sys.stdin.readline(65).strip())
            return 0
        token, expires = db.open_pairing(args.db, 120)
        origin = os.environ["STEVE5150_ORIGIN"]
        matrix = qr_matrix(f"{origin}/?pair={token}")
        print(json.dumps({"token": token, "expires": expires, "matrix": matrix}))
        return 0

    if args.command == "list-devices":
        rows = db.active_credentials(args.db)
        if not rows:
            print("No enrolled devices.")
            return 0
        for row in rows:
            print(
                f"{row['device_name']} credential={row['credential_id'][:12]}... "
                f"created={row['created_at']} last_used={row['last_used_at'] or '-'}"
            )
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

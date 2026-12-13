"""Export and validate the public passkey registrations for this Caribou origin."""
import base64
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from identity_recovery import COLUMNS, MAX_CREDENTIALS, credential
from bootstrap_config import unique_object

ENROLLMENT = "caribou-csmp-enrollment.json"
DATABASE = Path("var/lib/steveos-ssmp/ssmp.sqlite3")
ORIGIN = "https://caribou.local:5150"
MAX_ENROLLMENT = 262144


def enrollments(raw, root):
    if (root / "etc/hostname").read_text().strip() != "caribou":
        raise ValueError("Caribou hostname required for CSMP identity migration")
    value = json.loads(raw, object_pairs_hook=unique_object)
    if (not isinstance(value, dict) or set(value) != {"schema", "origin", "credentials"}
            or type(value["schema"]) is not int or value["schema"] != 1
            or value["origin"] != ORIGIN or not isinstance(value["credentials"], list)
            or len(value["credentials"]) > MAX_CREDENTIALS):
        raise ValueError("Unexpected Caribou enrollment format")
    rows = [credential(row) for row in value["credentials"]]
    if len({row["credential_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate enrolled passkey")
    return rows


def export_enrollments(root):
    path = root / DATABASE
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        records = db.execute("SELECT " + ",".join(COLUMNS) + " FROM credentials LIMIT ?",
                             (MAX_CREDENTIALS + 1,)).fetchall()
    rows = [dict(record) for record in records]
    for row in rows:
        row["public_key"] = base64.b64encode(row["public_key"]).decode("ascii")
    raw = json.dumps({"schema": 1, "origin": ORIGIN, "credentials": rows}, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_ENROLLMENT:
        raise ValueError("Caribou enrollment export is too large")
    enrollments(raw, root)
    return raw

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS credentials (
    credential_id TEXT PRIMARY KEY,
    public_key BLOB NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    transports_json TEXT NOT NULL DEFAULT '[]',
    device_name TEXT NOT NULL,
    aaguid TEXT,
    backed_up INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER,
    revoked_at INTEGER
);

CREATE TABLE IF NOT EXISTS auth_flows (
    flow_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('register', 'authenticate')),
    challenge BLOB NOT NULL,
    credential_id TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    credential_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    FOREIGN KEY(credential_id) REFERENCES credentials(credential_id)
);

CREATE TABLE IF NOT EXISTS pairing (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    token_hash TEXT,
    expires_at INTEGER,
    used_at INTEGER
);

CREATE TABLE IF NOT EXISTS csmp_access (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    home INTEGER NOT NULL,
    password_hash TEXT NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    retry_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp INTEGER NOT NULL,
    credential_id TEXT,
    event TEXT NOT NULL,
    source_ip TEXT,
    original_filename TEXT,
    stored_filename TEXT,
    bytes INTEGER,
    sha256 TEXT,
    result TEXT NOT NULL,
    detail TEXT
);

CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_auth_flows_expires_at ON auth_flows(expires_at);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit(timestamp);
"""


def access_mode(db_path):
    with connect(db_path) as db:
        row = db.execute("SELECT home FROM csmp_access WHERE singleton = 1").fetchone()
    return {"home": bool(row and row["home"]), "configured": row is not None}


def change_access_mode(db_path, *, home, password, confirm=None, native=False):
    from werkzeug.security import check_password_hash, generate_password_hash

    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM csmp_access WHERE singleton = 1").fetchone()
        if row is None:
            if not native:
                return "setup_on_frame"
            if password != confirm:
                return "password_mismatch"
            db.execute("INSERT INTO csmp_access (singleton, home, password_hash) VALUES (1, ?, ?)",
                       (home, generate_password_hash(password)))
            return None
        stamp = now()
        if stamp < row["retry_at"]:
            return "try_later"
        if not check_password_hash(row["password_hash"], password):
            failures = row["failures"] + 1
            db.execute("UPDATE csmp_access SET failures = ?, retry_at = ? WHERE singleton = 1",
                       (0 if failures >= 5 else failures, stamp + 30 if failures >= 5 else 0))
            return "incorrect_password"
        db.execute("UPDATE csmp_access SET home = ?, failures = 0, retry_at = 0 WHERE singleton = 1", (home,))
    return None


def now() -> int:
    return int(time.time())


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class _ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, factory=_ClosingConnection)
    try:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        db.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
    except Exception:
        db.close()
        raise
    return db


def init_db(db_path: str | Path) -> None:
    with connect(db_path) as db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT OR IGNORE INTO pairing(singleton, token_hash, expires_at, used_at) VALUES(1, NULL, NULL, NULL)"
        )


def cleanup_expired(db_path: str | Path) -> None:
    ts = now()
    with connect(db_path) as db:
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (ts,))
        db.execute("DELETE FROM auth_flows WHERE expires_at <= ? OR used_at IS NOT NULL", (ts,))


def open_pairing(db_path: str | Path, ttl_seconds: int = 120) -> tuple[str, int]:
    token = secrets.token_urlsafe(24)
    expires = now() + ttl_seconds
    with connect(db_path) as db:
        db.execute(
            "UPDATE pairing SET token_hash = ?, expires_at = ?, used_at = NULL WHERE singleton = 1",
            (hash_token(token), expires),
        )
    return token, expires


def validate_pairing_token(db_path: str | Path, token: str) -> bool:
    if not token:
        return False
    ts = now()
    with connect(db_path) as db:
        row = db.execute(
            "SELECT token_hash, expires_at, used_at FROM pairing WHERE singleton = 1"
        ).fetchone()
    return bool(
        row
        and row["token_hash"]
        and secrets.compare_digest(row["token_hash"], hash_token(token))
        and row["used_at"] is None
        and row["expires_at"] is not None
        and int(row["expires_at"]) > ts
    )


def consume_pairing_token(db_path: str | Path, token: str) -> bool:
    if not validate_pairing_token(db_path, token):
        return False
    ts = now()
    digest = hash_token(token)
    with connect(db_path) as db:
        cur = db.execute(
            """
            UPDATE pairing
               SET used_at = ?
             WHERE singleton = 1
               AND token_hash = ?
               AND used_at IS NULL
               AND expires_at > ?
            """,
            (ts, digest, ts),
        )
        return cur.rowcount == 1


def create_flow(
    db_path: str | Path,
    *,
    kind: str,
    challenge: bytes,
    ttl_seconds: int = 180,
    credential_id: str | None = None,
) -> str:
    flow_id = secrets.token_urlsafe(24)
    ts = now()
    with connect(db_path) as db:
        db.execute(
            """
            INSERT INTO auth_flows(flow_id, kind, challenge, credential_id, created_at, expires_at)
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (flow_id, kind, challenge, credential_id, ts, ts + ttl_seconds),
        )
    return flow_id


def consume_flow(db_path: str | Path, flow_id: str, kind: str) -> sqlite3.Row | None:
    ts = now()
    with connect(db_path) as db:
        row = db.execute(
            """
            SELECT * FROM auth_flows
             WHERE flow_id = ?
               AND kind = ?
               AND used_at IS NULL
               AND expires_at > ?
            """,
            (flow_id, kind, ts),
        ).fetchone()
        if not row:
            return None
        cur = db.execute(
            "UPDATE auth_flows SET used_at = ? WHERE flow_id = ? AND used_at IS NULL",
            (ts, flow_id),
        )
        return row if cur.rowcount == 1 else None


def active_credentials(db_path: str | Path) -> list[sqlite3.Row]:
    with connect(db_path) as db:
        return list(
            db.execute(
                "SELECT * FROM credentials WHERE revoked_at IS NULL ORDER BY created_at"
            ).fetchall()
        )


def credential_by_id(db_path: str | Path, credential_id: str) -> sqlite3.Row | None:
    with connect(db_path) as db:
        return db.execute(
            "SELECT * FROM credentials WHERE credential_id = ? AND revoked_at IS NULL",
            (credential_id,),
        ).fetchone()


def add_credential(
    db_path: str | Path,
    *,
    credential_id: str,
    public_key: bytes,
    sign_count: int,
    transports: list[str],
    device_name: str,
    aaguid: str | None,
    backed_up: bool,
) -> None:
    ts = now()
    with connect(db_path) as db:
        db.execute(
            """
            INSERT INTO credentials(
                credential_id, public_key, sign_count, transports_json,
                device_name, aaguid, backed_up, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                credential_id,
                public_key,
                sign_count,
                json.dumps(transports),
                device_name,
                aaguid,
                1 if backed_up else 0,
                ts,
            ),
        )


def enroll_credential(db_path: str | Path, *, pairing_token: str, **credential: Any) -> bool:
    """Consume an invitation and save exactly one verified passkey atomically."""
    if not pairing_token:
        return False
    with connect(db_path) as db:
        # Serialize contenders before checking expiry; verification may have
        # taken time since the HTTP handler's initial admission check.
        db.execute("BEGIN IMMEDIATE")
        ts = now()
        used = db.execute(
            "UPDATE pairing SET used_at = ? WHERE singleton = 1 AND token_hash = ? "
            "AND used_at IS NULL AND expires_at > ?",
            (ts, hash_token(pairing_token), ts),
        )
        if used.rowcount != 1:
            return False
        db.execute(
            "INSERT INTO credentials(credential_id, public_key, sign_count, transports_json, "
            "device_name, aaguid, backed_up, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (credential["credential_id"], credential["public_key"], credential["sign_count"],
             json.dumps(credential["transports"]), credential["device_name"], credential["aaguid"],
             1 if credential["backed_up"] else 0, ts),
        )
        # A failed INSERT rolls the token update back in the same connection.
    return True


def update_credential_use(db_path: str | Path, credential_id: str, sign_count: int) -> None:
    with connect(db_path) as db:
        db.execute(
            "UPDATE credentials SET sign_count = ?, last_used_at = ? WHERE credential_id = ?",
            (sign_count, now(), credential_id),
        )


def create_session(
    db_path: str | Path,
    credential_id: str,
    ttl_seconds: int,
) -> str:
    token = secrets.token_urlsafe(32)
    ts = now()
    with connect(db_path) as db:
        db.execute(
            """
            INSERT INTO sessions(token_hash, credential_id, created_at, last_seen_at, expires_at)
            VALUES(?, ?, ?, ?, ?)
            """,
            (hash_token(token), credential_id, ts, ts, ts + ttl_seconds),
        )
    return token


def validate_session(
    db_path: str | Path,
    token: str,
    *,
    ttl_seconds: int,
    refresh: bool = True,
) -> sqlite3.Row | None:
    if not token:
        return None
    ts = now()
    digest = hash_token(token)
    with connect(db_path) as db:
        row = db.execute(
            """
            SELECT s.*, c.device_name, c.revoked_at
              FROM sessions s
              JOIN credentials c ON c.credential_id = s.credential_id
             WHERE s.token_hash = ?
               AND s.expires_at > ?
               AND c.revoked_at IS NULL
            """,
            (digest, ts),
        ).fetchone()
        if not row:
            return None
        if refresh:
            db.execute(
                "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE token_hash = ?",
                (ts, ts + ttl_seconds, digest),
            )
        return row


def revoke_session(db_path: str | Path, token: str) -> None:
    if not token:
        return
    with connect(db_path) as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))


def write_audit(
    db_path: str | Path,
    *,
    event: str,
    result: str,
    credential_id: str | None = None,
    source_ip: str | None = None,
    original_filename: str | None = None,
    stored_filename: str | None = None,
    byte_count: int | None = None,
    sha256: str | None = None,
    detail: str | None = None,
) -> None:
    with connect(db_path) as db:
        db.execute(
            """
            INSERT INTO audit(
                timestamp, credential_id, event, source_ip,
                original_filename, stored_filename, bytes, sha256, result, detail
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now(),
                credential_id,
                event,
                source_ip,
                original_filename,
                stored_filename,
                byte_count,
                sha256,
                result,
                detail,
            ),
        )


def last_successful_upload(db_path: str | Path) -> int | None:
    with connect(db_path) as db:
        row = db.execute("SELECT MAX(timestamp) FROM audit WHERE event = 'upload' AND result = 'success'").fetchone()
        return row[0] if row else None

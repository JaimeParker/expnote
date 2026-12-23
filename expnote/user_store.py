"""The user's own global store, `data_home()/user.sqlite` (avatar images).

Independent of any project or workspace. Reading never creates the file.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

from expnote.db import now_iso
from expnote.research.agent_products import PRODUCTS, SLUG_RE
from expnote.research.errors import ResearchError
from expnote.workspace import data_home

SCHEMA_VERSION = 1
MAX_AVATAR_BYTES = 512 * 1024
FILENAME = "user.sqlite"


def path() -> Path:
    return data_home() / FILENAME


def sniff(data: bytes) -> str | None:
    """PNG, JPEG or WebP by magic bytes. SVG is refused: served from our own
    origin it could run script."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def check_key(key: str) -> str:
    """`user`, or `agent:<known or well-formed product slug>`."""
    if key == "user":
        return key
    prefix, _, slug = str(key).partition(":")
    if prefix == "agent" and len(slug) <= 40 and SLUG_RE.fullmatch(slug):
        return key
    raise ResearchError(
        "USAGE_BAD_VALUE",
        f"{key!r} is not an avatar key",
        exit_code=2,
        remediation=f"use `user` or `agent:<product>` ({', '.join(PRODUCTS)})",
    )


def _connect() -> sqlite3.Connection:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=10)
    conn.row_factory = sqlite3.Row
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS avatars("
            "key TEXT PRIMARY KEY, mime TEXT NOT NULL, bytes BLOB NOT NULL, "
            "sha256 TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        if conn.execute("SELECT 1 FROM schema_version").fetchone() is None:
            conn.execute("INSERT INTO schema_version VALUES(?)", (SCHEMA_VERSION,))
    return conn


def _read(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    target = path()
    if not target.is_file():
        return []
    uri = f"{target.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, args).fetchall()


def list_avatars() -> dict[str, str]:
    """`{key: sha256}`; empty when the store is missing or unreadable."""
    try:
        return {r["key"]: r["sha256"] for r in _read("SELECT key, sha256 FROM avatars")}
    except sqlite3.Error:
        return {}


def get_avatar(key: str) -> dict | None:
    rows = _read("SELECT mime, bytes, sha256 FROM avatars WHERE key=?", (key,))
    return dict(rows[0]) if rows else None


def put_avatar(key: str, data: bytes) -> dict:
    check_key(key)
    if len(data) > MAX_AVATAR_BYTES:
        raise ResearchError(
            "AVATAR_TOO_LARGE",
            f"the image is larger than {MAX_AVATAR_BYTES // 1024} KB",
            exit_code=2,
            remediation="choose a smaller image",
        )
    mime = sniff(data)
    if mime is None:
        raise ResearchError(
            "AVATAR_BAD_TYPE",
            "only PNG, JPEG and WebP images are accepted",
            exit_code=2,
            remediation="choose a PNG, JPEG or WebP file",
        )
    sha = hashlib.sha256(data).hexdigest()
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO avatars(key, mime, bytes, sha256, updated_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET mime=excluded.mime, "
            "bytes=excluded.bytes, sha256=excluded.sha256, "
            "updated_at=excluded.updated_at",
            (key, mime, data, sha, now_iso()),
        )
    return {"key": key, "mime": mime, "sha256": sha}


def delete_avatar(key: str) -> bool:
    check_key(key)
    if not path().is_file():
        return False
    with closing(_connect()) as conn, conn:
        return conn.execute("DELETE FROM avatars WHERE key=?", (key,)).rowcount > 0

"""Rig and revision storage (contract 5.1, 5.2).

A rig is a shared, versioned setup record. A revision is immutable; editing
creates revision n+1, and an edit that yields the same canonical content hash
as the current revision creates nothing. Deleting a rig is a soft delete: its
revisions stay readable. Functions take an open connection; the caller owns the
transaction and writes the audit event.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from expnote.db import new_id, now_iso

RIG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MAX_CONTENT_BYTES = 256 * 1024


class RigError(ValueError):
    """A rig request that cannot be honoured (bad id, bad content, conflict)."""


class RigNotFound(RigError):
    """The rig or revision does not exist."""


def canonical_json(content: dict[str, Any]) -> str:
    return json.dumps(
        content,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def content_hash(content: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(content).encode()).hexdigest()


def check_rig_id(rig_id: str) -> str:
    if not RIG_ID_RE.match(rig_id):
        raise RigError(
            f"invalid rig id {rig_id!r}: use lowercase letters, digits, '.', '_' "
            "or '-', starting with a letter or digit (at most 64 characters)"
        )
    return rig_id


def check_content(content: Any) -> dict[str, Any]:
    if not isinstance(content, dict):
        raise RigError("rig content must be a JSON object")
    try:
        encoded = canonical_json(content).encode()
    except (ValueError, TypeError, UnicodeEncodeError) as exc:
        raise RigError(f"rig content is not valid JSON data: {exc}") from None
    if len(encoded) > MAX_CONTENT_BYTES:
        raise RigError(
            f"rig content is {len(encoded)} bytes; the limit is {MAX_CONTENT_BYTES}"
        )
    return content


def parse_content(text: str) -> dict[str, Any]:
    try:
        return check_content(json.loads(text))
    except json.JSONDecodeError as exc:
        raise RigError(f"rig content is not valid JSON: {exc}") from None


def tables_exist(conn: sqlite3.Connection) -> bool:
    """False for a database from before the rig tables (read-only opens)."""
    found = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name IN ('rigs', 'rig_revisions')"
        )
    }
    return found == {"rigs", "rig_revisions"}


def _rig_row(conn: sqlite3.Connection, rig_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM rigs WHERE id = ?", (rig_id,)).fetchone()
    if row is None:
        raise RigNotFound(f"rig not found: {rig_id}")
    return row


def current_rev(conn: sqlite3.Connection, rig_id: str) -> int:
    row = conn.execute(
        "SELECT MAX(rev) AS rev FROM rig_revisions WHERE rig_id = ?", (rig_id,)
    ).fetchone()
    return int(row["rev"] or 0)


def _revision_row(conn: sqlite3.Connection, rig_id: str, rev: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM rig_revisions WHERE rig_id = ? AND rev = ?", (rig_id, rev)
    ).fetchone()
    if row is None:
        raise RigNotFound(f"rig {rig_id} has no revision {rev}")
    return row


def _view(rig: sqlite3.Row, revision: sqlite3.Row, current: int) -> dict[str, Any]:
    """One revision of one rig: the `rigs` row plus the revision (the event payload)
    and the two keys a reader needs (`current_rev`, `revision_created_at`)."""
    return {
        **dict(rig),
        "rev": revision["rev"],
        "content_hash": revision["content_hash"],
        "note": revision["note"],
        "content": json.loads(revision["content_json"]),
        "current_rev": current,
        "revision_created_at": revision["created_at"],
    }


def event_payload(view: dict[str, Any]) -> dict[str, Any]:
    """Contract 5.3: the full row (`rigs` row + rev, content_hash, note, content)."""
    return {
        key: value
        for key, value in view.items()
        if key not in ("current_rev", "revision_created_at")
    }


def _insert_revision(
    conn: sqlite3.Connection,
    rig_id: str,
    rev: int,
    content: dict[str, Any],
    note: str,
    ts: str,
) -> None:
    conn.execute(
        """
        INSERT INTO rig_revisions(
            id, rig_id, rev, content_json, content_hash, note, created_at
        )
        VALUES(?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("rigrev"),
            rig_id,
            rev,
            canonical_json(content),
            content_hash(content),
            note,
            ts,
        ),
    )


def add_rig(
    conn: sqlite3.Connection,
    rig_id: str,
    *,
    title: str,
    summary: str,
    content: dict[str, Any],
    note: str,
) -> dict[str, Any]:
    """Create the rig with revision 1. An id is never reused, even after a delete."""
    check_rig_id(rig_id)
    check_content(content)
    if not title.strip():
        raise RigError("rig title must not be empty")
    if conn.execute("SELECT 1 FROM rigs WHERE id = ?", (rig_id,)).fetchone():
        raise RigError(f"rig already exists: {rig_id}")
    ts = now_iso()
    conn.execute(
        "INSERT INTO rigs(id, title, summary, created_at, updated_at)"
        " VALUES(?, ?, ?, ?, ?)",
        (rig_id, title, summary, ts, ts),
    )
    _insert_revision(conn, rig_id, 1, content, note, ts)
    return show_rig(conn, rig_id, 1)


def revise_rig(
    conn: sqlite3.Connection,
    rig_id: str,
    *,
    content: dict[str, Any] | None = None,
    set_keys: dict[str, Any] | None = None,
    note: str,
) -> tuple[dict[str, Any], bool]:
    """(view of the resulting current revision, whether a revision was created).

    `content` replaces the whole object; `set_keys` replaces top-level keys of
    the current one. Same canonical hash as the current revision: nothing happens.
    """
    rig = _rig_row(conn, rig_id)
    if rig["deleted_at"] is not None:
        raise RigError(f"rig is deleted: {rig_id}")
    current = current_rev(conn, rig_id)
    if content is None:
        base = json.loads(_revision_row(conn, rig_id, current)["content_json"])
        content = {**base, **(set_keys or {})}
    check_content(content)
    latest = _revision_row(conn, rig_id, current)
    if latest["content_hash"] == content_hash(content):
        return show_rig(conn, rig_id), False
    ts = now_iso()
    _insert_revision(conn, rig_id, current + 1, content, note, ts)
    conn.execute("UPDATE rigs SET updated_at = ? WHERE id = ?", (ts, rig_id))
    return show_rig(conn, rig_id), True


def show_rig(
    conn: sqlite3.Connection, rig_id: str, rev: int | None = None
) -> dict[str, Any]:
    """A revision with its rig (default: the current one). Works for deleted rigs."""
    rig = _rig_row(conn, rig_id)
    current = current_rev(conn, rig_id)
    revision = _revision_row(conn, rig_id, current if rev is None else rev)
    return _view(rig, revision, current)


def list_rigs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Live rigs by id (soft-deleted ones are hidden, contract 11.3)."""
    rows = conn.execute(
        """
        SELECT rigs.id, rigs.title, rigs.summary, rigs.updated_at, rigs.deleted_at,
            (SELECT MAX(rev) FROM rig_revisions WHERE rig_id = rigs.id)
                AS current_rev
        FROM rigs WHERE rigs.deleted_at IS NULL ORDER BY rigs.id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def history(conn: sqlite3.Connection, rig_id: str) -> list[dict[str, Any]]:
    _rig_row(conn, rig_id)
    rows = conn.execute(
        "SELECT rev, content_hash, note, created_at FROM rig_revisions"
        " WHERE rig_id = ? ORDER BY rev",
        (rig_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def rig_head(conn: sqlite3.Connection, rig_id: str) -> dict[str, Any]:
    """`GET /api/rigs/{id}` (contract 7.3): readable after a soft delete."""
    rig = _rig_row(conn, rig_id)
    return {
        "id": rig["id"],
        "title": rig["title"],
        "summary": rig["summary"],
        "current_rev": current_rev(conn, rig_id),
        "deleted": rig["deleted_at"] is not None,
        "revisions": history(conn, rig_id),
    }


def diff_revisions(
    conn: sqlite3.Connection, rig_id: str, from_rev: int, to_rev: int
) -> dict[str, Any]:
    """Top-level key diff between two revisions, sorted by key."""
    old = json.loads(_revision_row(conn, rig_id, from_rev)["content_json"])
    new = json.loads(_revision_row(conn, rig_id, to_rev)["content_json"])
    changes: list[dict[str, Any]] = []
    for key in sorted(set(old) | set(new)):
        if key not in new:
            changes.append({"key": key, "change": "removed", "from": old[key]})
        elif key not in old:
            changes.append({"key": key, "change": "added", "to": new[key]})
        elif old[key] != new[key]:
            changes.append(
                {"key": key, "change": "changed", "from": old[key], "to": new[key]}
            )
    return {"id": rig_id, "from": from_rev, "to": to_rev, "changes": changes}


def delete_rig(conn: sqlite3.Connection, rig_id: str) -> dict[str, Any]:
    """Soft delete; revisions stay readable and runs pointing at the rig resolve."""
    rig = _rig_row(conn, rig_id)
    if rig["deleted_at"] is not None:
        raise RigError(f"rig is already deleted: {rig_id}")
    ts = now_iso()
    conn.execute(
        "UPDATE rigs SET deleted_at = ?, updated_at = ? WHERE id = ?",
        (ts, ts, rig_id),
    )
    return show_rig(conn, rig_id)


def parse_ref(text: str) -> tuple[str, int | None]:
    """`ID` or `ID@REV` (the `--rig` option)."""
    rig_id, sep, rev_text = text.partition("@")
    check_rig_id(rig_id)
    if not sep:
        return rig_id, None
    if not rev_text.isascii() or not rev_text.isdigit() or int(rev_text) < 1:
        raise RigError(f"invalid revision in {text!r}: use ID or ID@REV (REV >= 1)")
    return rig_id, int(rev_text)

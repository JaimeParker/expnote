"""Which body a vault note page shows: the one rule `note_page` and the
Overview documents (`ResultDoc`, `AnalysisDoc`) share.

A vault-owned note (or any result) shows the indexed body; a note that lives
outside the vault shows its effective on-disk body. Read-only: nothing here
writes, and nothing is cached across calls.
"""

from __future__ import annotations


def is_vault_owned(view, effective) -> bool:
    """True when the effective note file sits inside the project vault."""
    return bool(
        effective is not None
        and effective.path.is_relative_to(view.context.resolved.vault_root)
    )


def stored_body(view, file_id, default: str = "") -> str:
    """The indexed body of `file_id`, or `default` when the index has none."""
    row = view.conn.execute(
        "SELECT body FROM notes WHERE file_id = ?", (file_id,)
    ).fetchone()
    return row["body"] if row else default


def shows_stored_body(view, row, effective) -> bool:
    """True when the page shows the indexed (not on-disk) body."""
    return (
        effective is None
        or is_vault_owned(view, effective)
        or row["type"] == "result"
    )


def displayed_body(view, row, effective) -> str:
    """The body text a note page shows for the index row `row`."""
    if shows_stored_body(view, row, effective):
        default = effective.body if effective is not None else ""
        return stored_body(view, row["file_id"], default)
    return effective.body

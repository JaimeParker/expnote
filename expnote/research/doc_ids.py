"""Document ids: their spellings, and what an id that was replaced names now.

A stored document id is one of

- `DOC-nnnn`: a methodology report, summary or note of a topic;
- `<parent>-S<nn>`: a supplement published with its parent report, shown and
  accepted as `<parent>/S<nn>`;
- a plan-owned id (`plan_ids`): the plan's own id, `<plan>-S<n>`, `RES-<plan>`,
  `EV-<plan>-<n>` and its appendix `EV-<plan>-<n>-A`;
- `EV-nnnn` (evidence without a plan), `AN-nnnn` (any other project page) and
  `RDOC-nnnn` (an annotated Runs document), each with a counter of its own.

`expnote project ids` replaces the DOC numbers that earlier versions gave to every
page, and `methodology doc supplement-move` the number of a report that becomes a
supplement. `doc_id_aliases` keeps each replaced id, and it is read only when no live
document has the id: a number that is used again names its new document.
"""

from __future__ import annotations

import re

_DOC = re.compile(r"DOC-(\d+)((?:-S\d+)*)", re.IGNORECASE)
_SLOT_FORM = re.compile(r"(.+)/S(\d+)", re.IGNORECASE)
_SUPPLEMENT = re.compile(r"(DOC-\d+(?:-S\d+)*)-S(\d+)")

ALIAS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS doc_id_aliases(
    old_id TEXT NOT NULL,
    new_id TEXT NOT NULL,
    retired_at TEXT NOT NULL,
    PRIMARY KEY(old_id, new_id),
    CHECK(old_id != new_id))"""


def is_doc_number(ident: str) -> bool:
    """Whether `ident` is a plain `DOC-nnnn` (no supplement tail)."""
    match = _DOC.fullmatch(str(ident))
    return bool(match) and not match.group(2)


def normalise(ident) -> str:
    """`DOC-57` and `doc-57-s1` in their stored spelling; anything else as it is."""
    text = str(ident).strip()
    match = _DOC.fullmatch(text)
    if not match:
        return str(ident)
    tail = "".join(f"-S{int(n):02d}" for n in re.findall(r"\d+", match.group(2)))
    return f"DOC-{int(match.group(1)):04d}{tail}"


def supplement_id(parent_id: str, slot) -> str:
    """The id a new supplement in `slot` ("S01" or 1) of `parent_id` is stored under."""
    number = int(str(slot).lstrip("Ss"))
    return f"{parent_id}-S{number:02d}"


def supplement_parts(ident: str) -> tuple[str, str] | None:
    """`(parent id, "S01")` of a stored supplement id, else None."""
    match = _SUPPLEMENT.fullmatch(str(ident))
    return (match.group(1), f"S{int(match.group(2)):02d}") if match else None


def display(ident: str) -> str:
    """The id a reader sees: `DOC-0057/S17` for the stored `DOC-0057-S17`."""
    parts = supplement_parts(ident)
    return "/".join(parts) if parts else ident


def _has_aliases(conn) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_id_aliases'"
        ).fetchone()
    )


def alias_pairs(conn) -> list[tuple[str, str]]:
    """`(replaced id, id its document has now)`, oldest first; [] before schema v28.
    An id appears twice when a second document had it and was renamed too."""
    if not _has_aliases(conn):
        return []
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT old_id, new_id FROM doc_id_aliases ORDER BY retired_at, rowid"
        )
    ]


def aliases(conn) -> dict[str, str]:
    """`{replaced id: the id of the document that had it last}`."""
    return dict(alias_pairs(conn))


def _live(conn, ident: str) -> str | None:
    row = conn.execute(
        "SELECT doc_id FROM discussion_docs WHERE doc_id=?", (ident,)
    ).fetchone()
    return row[0] if row else None


def live_ids(conn) -> set[str]:
    """The ids of all stored documents."""
    return {row[0] for row in conn.execute("SELECT doc_id FROM discussion_docs")}


def current_id(conn, ident) -> str | None:
    """The live document id that `ident` names, else None.

    In order: the id itself, a supplement slot `<parent>/S<nn>`, a replaced id, and
    last the id in another letter case."""
    wanted = normalise(ident).strip()
    if hit := _live(conn, wanted):
        return hit
    slot = _SLOT_FORM.fullmatch(wanted)
    if slot:
        parent = current_id(conn, slot.group(1))
        if parent is None:
            return None
        if hit := _live(conn, supplement_id(parent, slot.group(2))):
            return hit
        row = conn.execute(
            "SELECT child_doc_id FROM doc_supplements WHERE parent_doc_id=? "
            "AND slot_no=? ORDER BY parent_version_seq DESC LIMIT 1",
            (parent, int(slot.group(2))),
        ).fetchone()
        return row[0] if row else None
    replaced = aliases(conn)
    if target := replaced.get(wanted):
        return _live(conn, target)
    parts = supplement_parts(wanted)
    if parts and parts[0] in replaced:
        # A supplement of a report whose number was replaced.
        return _live(conn, supplement_id(replaced[parts[0]], parts[1]))
    rows = conn.execute(
        "SELECT doc_id FROM discussion_docs WHERE doc_id=? COLLATE NOCASE", (wanted,)
    ).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def is_slot_address(ident) -> bool:
    """Whether `ident` is spelled `DOC-nnnn/S<nn>`."""
    match = _SLOT_FORM.fullmatch(str(ident).strip())
    return bool(match) and bool(_DOC.fullmatch(match.group(1)))

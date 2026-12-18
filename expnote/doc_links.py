"""Workspace-native links between documents, kept in `expnote.sqlite` (schema v8).

Every ``[[...]]`` in a live document body is one row of ``doc_links``: where it
is written (``src_doc_id``, ``line_no``, ``position``), what it says
(``raw``/``target_raw``/``section``/``label``) and what it points at inside
this workspace (``target_kind``/``target_id`` and a ``resolution``).

Two readers share one parser: this module and the research cross-search index
both use ``extract_links`` + ``parse_link`` + ``is_attachment_name``, so code
fences, ``#section``, ``|label``, ``\\|`` and attachment names behave the same.

Resolution inside one workspace:

* ``ok``        the target is the id of a live doc, run, benchmark or collection;
* ``title``     no id matched and exactly one live doc has that title (case
  insensitive);
* ``ambiguous`` several live docs share the title (or an id belongs to several
  kinds): no target is picked, the candidates are listed on read;
* ``missing``   nothing in this workspace (a cross-project id such as a plan
  is resolved later, by the research layer, and is not stored here).

All writers here run inside the caller's open transaction on the caller's
connection (the one that changed the document, run, benchmark or collection):
no connection is opened and no lock is upgraded, so a link row never outlives
or lags the edit that caused it.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from expnote.research.extract import extract_links
from expnote.research.schemas import DEFAULT_ATTACHMENT_EXTS
from expnote.research.textkit import is_attachment_name, nfc, parse_link

KINDS = ("doc", "run", "benchmark", "collection")
RESOLUTIONS = ("ok", "title", "missing", "ambiguous")
_TABLES = {
    "doc": "docs",
    "run": "runs",
    "benchmark": "benchmarks",
    "collection": "collections",
}

# Purely additive: nothing existing is changed, so a v7 database upgrades by
# adding this and nothing else (see `expnote.db.migrate`).
V8_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS doc_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        src_doc_id TEXT NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
        raw TEXT NOT NULL,
        target_raw TEXT NOT NULL,
        target_kind TEXT CHECK(
            target_kind IS NULL
            OR target_kind IN ('doc', 'run', 'benchmark', 'collection')
        ),
        target_id TEXT,
        section TEXT NOT NULL DEFAULT '',
        label TEXT NOT NULL DEFAULT '',
        line_no INTEGER NOT NULL DEFAULT 1,
        position INTEGER NOT NULL DEFAULT 0,
        link_kind TEXT NOT NULL DEFAULT 'link' CHECK(
            link_kind IN ('link', 'embed')
        ),
        resolution TEXT NOT NULL CHECK(
            resolution IN ('ok', 'title', 'missing', 'ambiguous')
        )
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_doc_links_src "
    "ON doc_links(src_doc_id, line_no, position)",
    "CREATE INDEX IF NOT EXISTS idx_doc_links_target "
    "ON doc_links(target_kind, target_id)",
    "CREATE INDEX IF NOT EXISTS idx_doc_links_target_raw "
    "ON doc_links(target_raw COLLATE NOCASE)",
    """
    CREATE VIEW IF NOT EXISTS v_active_doc_links AS
    SELECT l.* FROM doc_links l
    JOIN docs s ON s.id = l.src_doc_id
    WHERE s.deleted_at IS NULL
    """,
)

_INSERT = (
    "INSERT INTO doc_links(src_doc_id, raw, target_raw, target_kind, target_id, "
    "section, label, line_no, position, link_kind, resolution) "
    "VALUES(?,?,?,?,?,?,?,?,?,?,?)"
)


def norm_title(value: str | None) -> str:
    """Canonical Unicode title key: NFC + full Unicode casefold."""
    return nfc(str(value or "")).casefold()


# ---- parsing (the one parser) ----------------------------------------------------


@dataclasses.dataclass(frozen=True)
class BodyLink:
    raw: str  # the text between the brackets, as written
    target_raw: str  # NFC target, no `.md`, no `#section`, no `|label`
    section: str
    label: str
    line_no: int
    position: int  # order inside the document
    link_kind: str = "link"  # 'link' or 'embed'


def parse_body_links(body: str | None) -> list[BodyLink]:
    """Every wikilink of a body outside code, attachments left out."""
    out: list[BodyLink] = []
    for record in extract_links(body or "", 0):
        if not record.target or is_attachment_name(
            record.target, DEFAULT_ATTACHMENT_EXTS
        ):
            continue
        parsed = parse_link(record.raw)
        out.append(
            BodyLink(
                record.raw,
                record.target,
                parsed.section,
                parsed.label,
                record.line,
                len(out),
                record.kind,
            )
        )
    return out


# ---- resolution ------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Resolution:
    kind: str | None
    id: str | None
    resolution: str


_MISSING = Resolution(None, None, "missing")
_AMBIGUOUS = Resolution(None, None, "ambiguous")


def has_table(conn: sqlite3.Connection) -> bool:
    """True once the database is at schema v8 (an un-migrated v7 has no table)."""
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'doc_links'"
        ).fetchone()
        is not None
    )


def _id_hits(conn: sqlite3.Connection, target: str) -> list[tuple[str, str]]:
    hits = []
    for kind, table in _TABLES.items():
        row = conn.execute(
            f"SELECT id FROM {table} WHERE id = ? AND deleted_at IS NULL", (target,)
        ).fetchone()
        if row is not None:
            hits.append((kind, str(row[0])))
    return hits


def _title_hits(conn: sqlite3.Connection, target: str) -> list[tuple[str, str]]:
    want = norm_title(target)
    if not want:
        return []
    return [
        (str(row[0]), str(row[1]))
        for row in conn.execute(
            "SELECT id, title FROM docs WHERE deleted_at IS NULL ORDER BY id"
        )
        if norm_title(row[1]) == want
    ]


def resolve_target(
    conn: sqlite3.Connection,
    target_raw: str,
    cache: dict[str, Resolution] | None = None,
) -> Resolution:
    """Where `[[target_raw]]` points inside this workspace (live rows only)."""
    target_raw = nfc(target_raw or "")
    if cache is not None and target_raw in cache:
        return cache[target_raw]
    found = _MISSING
    if target_raw:
        ids = _id_hits(conn, target_raw)
        if len(ids) == 1:
            found = Resolution(ids[0][0], ids[0][1], "ok")
        elif len(ids) > 1:
            found = _AMBIGUOUS
        else:
            titled = _title_hits(conn, target_raw)
            if len(titled) == 1:
                found = Resolution("doc", titled[0][0], "title")
            elif len(titled) > 1:
                found = _AMBIGUOUS
    if cache is not None:
        cache[target_raw] = found
    return found


def candidates(conn: sqlite3.Connection, target_raw: str) -> list[dict[str, str]]:
    """The live things an ambiguous `[[target_raw]]` could mean, never picked.

    Docs sharing a title are `{"id", "title"}`; an id shared by several kinds
    also names the `kind`."""
    target_raw = nfc(target_raw or "")
    ids = _id_hits(conn, target_raw)
    if len(ids) > 1:
        return [
            {"id": ident, "title": _title_of(conn, kind, ident) or ident, "kind": kind}
            for kind, ident in ids
        ]
    return [
        {"id": ident, "title": title} for ident, title in _title_hits(conn, target_raw)
    ]


def _title_of(conn: sqlite3.Connection, kind: str | None, ident: str | None):
    if kind is None or ident is None or kind == "run":
        return None
    row = conn.execute(
        f"SELECT title FROM {_TABLES[kind]} WHERE id = ? AND deleted_at IS NULL",
        (ident,),
    ).fetchone()
    return None if row is None else str(row[0])


# ---- transactional maintenance (caller's open transaction) -----------------------


def sync_doc_links(
    conn: sqlite3.Connection,
    src_doc_id: str,
    body: str | None,
    cache: dict[str, Resolution] | None = None,
) -> int:
    """Replace the links of `src_doc_id` with those of `body`.

    Runs inside the caller's transaction on the caller's connection. Returns the
    number of links written; does nothing on a database still at schema v7."""
    if not has_table(conn):
        return 0
    cache = {} if cache is None else cache
    rows = []
    for link in parse_body_links(body):
        found = resolve_target(conn, link.target_raw, cache)
        rows.append(
            (
                src_doc_id,
                link.raw,
                link.target_raw,
                found.kind,
                found.id,
                link.section,
                link.label,
                link.line_no,
                link.position,
                link.link_kind,
                found.resolution,
            )
        )
    conn.execute("DELETE FROM doc_links WHERE src_doc_id = ?", (src_doc_id,))
    conn.executemany(_INSERT, rows)
    return len(rows)


def reresolve_targets(
    conn: sqlite3.Connection,
    *,
    target_kind: str | None = None,
    target_id: str | None = None,
    names: Iterable[str | None] = (),
) -> int:
    """Re-resolve the links a change to one thing can affect.

    Call it, in the changing transaction, after a doc, run, benchmark or
    collection is created, renamed (`names` carries the old and the new title),
    soft-deleted or restored. Only links that already point at it (indexed on
    `target_kind, target_id`) or whose written target equals its id or one of
    `names` (indexed on `target_raw`) are looked at. Returns the number of
    rows whose resolution changed."""
    if not has_table(conn):
        return 0
    keys = {norm_title(name) for name in (*names, target_id) if name}
    rows: dict[int, sqlite3.Row | tuple] = {}
    columns = "id, target_raw, target_kind, target_id, resolution"
    if target_id is not None:
        for kind in (target_kind,) if target_kind else KINDS:
            for row in conn.execute(
                f"SELECT {columns} FROM doc_links "
                "WHERE target_kind = ? AND target_id = ?",
                (kind, target_id),
            ):
                rows[row[0]] = tuple(row)
    if keys:
        if all(key.isascii() for key in keys):
            for key in keys:
                for row in conn.execute(
                    f"SELECT {columns} FROM doc_links "
                    "WHERE target_raw = ? COLLATE NOCASE",
                    (key,),
                ):
                    rows[row[0]] = tuple(row)
        else:
            for row in conn.execute(f"SELECT {columns} FROM doc_links"):
                if norm_title(row[1]) in keys:
                    rows[row[0]] = tuple(row)
    cache: dict[str, Resolution] = {}
    changed = 0
    for link_id in sorted(rows):
        _, target_raw, kind, ident, resolution = rows[link_id]
        found = resolve_target(conn, target_raw, cache)
        if (found.kind, found.id, found.resolution) != (kind, ident, resolution):
            conn.execute(
                "UPDATE doc_links SET target_kind = ?, target_id = ?, resolution = ? "
                "WHERE id = ?",
                (found.kind, found.id, found.resolution, link_id),
            )
            changed += 1
    return changed


def doc_changed(
    conn: sqlite3.Connection, doc_id: str, *, old_title: str | None = None
) -> None:
    """After a doc was created, edited, renamed, soft-deleted or restored.

    The doc's own links follow its body (the rows of a soft-deleted doc are kept
    and hidden by `v_active_doc_links`, so a restore needs only this call), and
    every link that points at it, or at its old or new title, is re-resolved."""
    if not has_table(conn):
        return
    row = conn.execute(
        "SELECT title, body, deleted_at FROM docs WHERE id = ?", (doc_id,)
    ).fetchone()
    if row is None:
        conn.execute("DELETE FROM doc_links WHERE src_doc_id = ?", (doc_id,))
        reresolve_targets(
            conn, target_kind="doc", target_id=doc_id, names=(old_title,)
        )
        return
    title, body, deleted_at = row[0], row[1], row[2]
    if deleted_at is None:
        sync_doc_links(conn, doc_id, body)
    reresolve_targets(
        conn, target_kind="doc", target_id=doc_id, names=(old_title, title)
    )


def rebuild_all(conn: sqlite3.Connection) -> int:
    """Rebuild the links of every live doc (the v8 backfill; seeded workspaces)."""
    if not has_table(conn):
        return 0
    conn.execute("DELETE FROM doc_links")
    cache: dict[str, Resolution] = {}
    total = 0
    for row in conn.execute(
        "SELECT id, body FROM docs WHERE deleted_at IS NULL ORDER BY id"
    ).fetchall():
        total += sync_doc_links(conn, row[0], row[1], cache)
    return total


# ---- reads -----------------------------------------------------------------------


_LINK_COLUMNS = (
    "id", "raw", "target_raw", "target_kind", "target_id", "section", "label",
    "line_no", "position", "resolution",
)  # fmt: skip


def _decorate(
    conn: sqlite3.Connection, link: dict[str, Any], resolver=None
) -> dict[str, Any]:
    link["target_title"] = _title_of(conn, link["target_kind"], link["target_id"])
    if link["resolution"] == "ambiguous":
        link["candidates"] = candidates(conn, link["target_raw"])
    elif link["resolution"] == "missing" and resolver is not None:
        _resolve_outside(link, resolver)
    return link


def _resolve_outside(link: dict[str, Any], resolver) -> None:
    """Fill in a link this workspace could not place, from the renderer's own
    resolver (the page's `typed_refs`: this workspace first, then the linked
    research project's plans, decisions, documents and notes).

    The stored row stays `missing` (its `target_kind` cannot name a research
    thing and the research layer is not open while a doc is written), so the
    answer is computed on read, with the very callback that renders the page."""
    found = resolver(link["target_raw"])
    if not found or not found.get("ref") or found.get("resolution") not in (
        "ok", "alias"
    ):
        return
    ns = found.get("ns") or ""
    link["target_kind"] = "doc" if ns == "wsdoc" and not found.get("workspace") else ns
    link["target_id"] = found["ref"]
    link["target_title"] = found.get("title")
    link["resolution"] = "ok" if found["resolution"] == "ok" else "title"
    href = found.get("href")
    if href:
        link["href"] = "/research/" + href if href.startswith("#") else href


def links_for_body(
    conn: sqlite3.Connection, body: str | None, resolver=None
) -> list[dict[str, Any]]:
    """Parse and resolve outgoing links directly from a body string (used for
    historical document versions and un-migrated v7 databases)."""
    cache: dict[str, Resolution] = {}
    out = []
    for link in parse_body_links(body):
        found = resolve_target(conn, link.target_raw, cache)
        out.append(
            _decorate(
                conn,
                {
                    "id": None,
                    "raw": link.raw,
                    "target_raw": link.target_raw,
                    "target_kind": found.kind,
                    "target_id": found.id,
                    "section": link.section,
                    "label": link.label,
                    "line_no": link.line_no,
                    "position": link.position,
                    "resolution": found.resolution,
                },
                resolver,
            )
        )
    return out


def doc_outgoing_links(
    conn: sqlite3.Connection, doc_id: str, resolver=None
) -> list[dict[str, Any]]:
    """The links written in a doc, in reading order; ambiguous ones carry their
    live `candidates`. A database still at v7 is parsed on the fly (no write).

    With the page's `resolver` (`typed(target) -> dict | None`, see
    `local_ref_resolver` and `chain_refs`), a link this workspace holds as
    `missing` is answered by it exactly as the rendered page does."""
    if has_table(conn):
        rows = conn.execute(
            f"SELECT {', '.join(_LINK_COLUMNS)} FROM doc_links "
            "WHERE src_doc_id = ? ORDER BY line_no, position, id",
            (doc_id,),
        ).fetchall()
        return [
            _decorate(conn, dict(zip(_LINK_COLUMNS, row, strict=True)), resolver)
            for row in rows
        ]
    body = conn.execute(
        "SELECT body FROM docs WHERE id = ? AND deleted_at IS NULL", (doc_id,)
    ).fetchone()
    if body is None:
        return []
    return links_for_body(conn, body[0], resolver)


def doc_backlinks(conn: sqlite3.Connection, doc_id: str) -> list[dict[str, Any]]:
    """Links to a doc from other live docs: `{src_doc_id, title, line_no, raw,
    section, label}`, by source title. A database still at v7 is scanned on the
    fly (bodies that mention the id or the title are parsed; no write)."""
    keys = ("src_doc_id", "title", "line_no", "raw", "section", "label")
    if has_table(conn):
        return [
            dict(zip(keys, row, strict=True))
            for row in conn.execute(
                "SELECT l.src_doc_id, s.title, l.line_no, l.raw, l.section, l.label "
                "FROM doc_links l JOIN docs s ON s.id = l.src_doc_id "
                "WHERE l.target_kind = 'doc' AND l.target_id = ? "
                "AND s.deleted_at IS NULL AND l.src_doc_id != ? "
                "ORDER BY s.title COLLATE NOCASE, l.src_doc_id, l.line_no, l.position",
                (doc_id, doc_id),
            )
        ]
    own = conn.execute(
        "SELECT title FROM docs WHERE id = ? AND deleted_at IS NULL", (doc_id,)
    ).fetchone()
    if own is None:
        return []
    out = []
    cache: dict[str, Resolution] = {}
    for src_id, src_title, src_body in conn.execute(
        "SELECT id, title, body FROM docs WHERE deleted_at IS NULL AND id != ? "
        "AND instr(body, '[[') > 0 ORDER BY title COLLATE NOCASE, id",
        (doc_id,),
    ).fetchall():
        for link in parse_body_links(src_body):
            found = resolve_target(conn, link.target_raw, cache)
            if found.kind == "doc" and found.id == doc_id:
                out.append(
                    dict(
                        zip(
                            keys,
                            (
                                src_id,
                                src_title,
                                link.line_no,
                                link.raw,
                                link.section,
                                link.label,
                            ),
                            strict=True,
                        )
                    )
                )
    return out


def hash_for(kind: str, ident: str, ws_key: str | None = None) -> str | None:
    """The Web UI route of a workspace item (`#` routes live on `/`), or None
    when it has none: a linked workspace opens only its runs and docs."""
    if ws_key and kind not in ("run", "doc"):
        return None
    prefix = f"w/{quote(ws_key, safe='')}/" if ws_key else ""
    return f"/#/{prefix}{kind}/{quote(ident, safe='')}"


_NS = {
    "doc": "wsdoc", "run": "run", "benchmark": "benchmark", "collection": "collection",
}  # fmt: skip


def _run_status(conn: sqlite3.Connection, run_id: str | None) -> str | None:
    row = conn.execute(
        "SELECT status FROM runs WHERE id = ? AND deleted_at IS NULL", (run_id,)
    ).fetchone()
    return None if row is None else row[0] or None


def local_ref_resolver(
    conn: sqlite3.Connection,
    *,
    ws_key: str | None = None,
    workspace_name: str | None = None,
):
    """`typed(target) -> dict | None` for the Markdown renderer, from this
    workspace alone (no research project needed).

    A doc, benchmark or collection id, or a unique doc title, is a link
    (`ns`/`ref`/`href`, `resolution` `ok` or `alias`); a shared title is
    `{"resolution": "ambiguous", "candidates": [...]}` and renders without a
    link; anything else is None. A `workspace:` prefix naming the workspace
    being shown is read as plain `target`."""
    cache: dict[str, Resolution] = {}

    self_ws = ws_key or workspace_name

    def typed(target: str) -> dict | None:
        name = target
        found = resolve_target(conn, name, cache)
        if found.resolution == "missing" and self_ws:
            head, _, tail = name.partition(":")
            if tail and head == self_ws:
                name = tail
                found = resolve_target(conn, name, cache)
        if found.resolution == "ambiguous":
            return {
                "ns": "",
                "ref": name,
                "href": None,
                "resolution": "ambiguous",
                "candidates": candidates(conn, name),
            }
        if found.kind is None:
            return None
        href = hash_for(found.kind, found.id, ws_key)
        if href is None:
            return None
        return {
            "ns": _NS[found.kind],
            "ref": found.id,
            "href": href,
            "title": _title_of(conn, found.kind, found.id),
            "status": _run_status(conn, found.id) if found.kind == "run" else None,
            "resolution": "ok" if found.resolution == "ok" else "alias",
        }

    return typed


def chain_refs(*resolvers):
    """The first resolver that knows a target wins (None entries are skipped)."""
    active = [r for r in resolvers if r is not None]
    if not active:
        return None
    if len(active) == 1:
        return active[0]

    def typed(target: str) -> dict | None:
        for resolver in active:
            found = resolver(target)
            if found:
                return found
        return None

    return typed

"""Links follow a rename: rewrite the `[[...]]` / `![[...]]` that named a thing.

When a run id or a document title changes, every link of the workspace's other
documents that resolved to it by the old name is rewritten to the new one, the
way Obsidian does for a renamed note. Only the target text changes: the
`#section`, the `|label` (escaped as `\\|` inside a table), the `!` of an embed
and every other byte of the body stay as written.

Three steps, all inside the caller's open write transaction on the caller's
connection:

1. `scan` (before the change): which links of which live documents resolve, by
   the old name, to the thing about to be renamed. Ambiguous or unrelated links
   with the same text are never in it.
2. the caller's own change (`UPDATE runs SET id`, `UPDATE docs SET title`).
3. `plan` (after the change): for each of those links, whether the old text
   still resolves to the same thing (a title that only changed case does); if
   not, the new text, which must itself resolve to exactly that thing (a new
   title that is shared, or has a reserved character, links by id instead).
   `apply` then writes the bodies and keeps `doc_links` in step.

The caller decides whether to `apply` (`--no-update-links` only plans, so the
result can still say how many links were left).
"""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Callable
from typing import Any

from expnote import doc_links
from expnote.db import append_event, row_to_dict
from expnote.research.schemas import DEFAULT_ATTACHMENT_EXTS
from expnote.research.textkit import (
    is_attachment_name,
    parse_link,
    reserved_name_chars,
    retarget_raw,
    rewrite_wikilinks,
)

_OK = ("ok", "title")


def _links_of(body: str) -> list[tuple[int, bool, str, int]]:
    """`(position, is_embed, raw, line)` of every workspace link of a body, in
    the order `doc_links.parse_body_links` numbers them (attachments left out)."""
    found: list[tuple[int, bool, str, int]] = []

    def collect(embed: bool, raw: str, line: int) -> None:
        target = parse_link(raw).target
        if target and not is_attachment_name(target, DEFAULT_ATTACHMENT_EXTS):
            found.append((len(found), embed, raw, line))

    rewrite_wikilinks(body, lambda embed, raw, line: collect(embed, raw, line))
    return found


@dataclasses.dataclass(frozen=True)
class Hits:
    """The links that named one thing before it was renamed."""

    kind: str
    ident: str
    by_doc: dict[str, tuple[int, ...]]  # source doc id -> link positions


@dataclasses.dataclass(frozen=True)
class LinkChange:
    doc_id: str
    position: int
    line: int
    embed: bool
    old_raw: str
    new_raw: str | None  # None: the link could not be rewritten
    reason: str = ""

    def written(self, raw: str | None) -> str:
        return f"{'!' if self.embed else ''}[[{raw}]]"


@dataclasses.dataclass(frozen=True)
class Plan:
    cause: str
    old: str  # the old id or title, for the audit event
    new: str
    changes: list[LinkChange]  # rewritable, by document then position
    unresolved: list[LinkChange]
    bodies: dict[str, str]  # source doc id -> body with the rewrites applied
    titles: dict[str, str]


def scan(
    conn: sqlite3.Connection, kind: str, ident: str, *, skip: str | None = None
) -> Hits:
    """The links of live documents (but `skip`) that resolve to `kind`/`ident`."""
    if doc_links.has_table(conn):
        rows = conn.execute(
            "SELECT DISTINCT src_doc_id FROM v_active_doc_links "
            "WHERE target_kind = ? AND target_id = ?",
            (kind, ident),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM docs WHERE deleted_at IS NULL AND instr(body, '[[') > 0"
        ).fetchall()
    cache: dict[str, doc_links.Resolution] = {}
    by_doc: dict[str, tuple[int, ...]] = {}
    for (src,) in sorted(rows):
        if src == skip:
            continue
        row = conn.execute(
            "SELECT body FROM docs WHERE id = ? AND deleted_at IS NULL", (src,)
        ).fetchone()
        if row is None:
            continue
        positions = tuple(
            position
            for position, _embed, raw, _line in _links_of(row[0] or "")
            if _names(doc_links.resolve_target(conn, parse_link(raw).target, cache),
                      kind, ident)
        )  # fmt: skip
        if positions:
            by_doc[src] = positions
    return Hits(kind, ident, by_doc)


def _names(found: doc_links.Resolution, kind: str, ident: str) -> bool:
    return found.resolution in _OK and (found.kind, found.id) == (kind, ident)


def _safe_name(name: str) -> bool:
    return (
        bool(name.strip())
        and name == name.strip()
        and "\n" not in name
        and not reserved_name_chars(name)
        and not name.lower().endswith(".md")
        and not is_attachment_name(name, DEFAULT_ATTACHMENT_EXTS)
    )


def renamed_view(
    conn: sqlite3.Connection,
    kind: str,
    ident: str,
    *,
    new_ident: str | None = None,
    new_title: str | None = None,
) -> sqlite3.Connection:
    """An in-memory copy of what link resolution reads (ids, titles, deleted
    marks) with one thing renamed: the state a preview resolves names against
    without writing. The caller closes it."""
    mem = sqlite3.connect(":memory:")
    for table in ("docs", "runs", "benchmarks", "collections"):
        title = ", title TEXT" if table == "docs" else ""
        mem.execute(f"CREATE TABLE {table}(id TEXT, deleted_at TEXT{title})")
        columns = "id, deleted_at" + (", title" if title else "")
        marks = "?, ?, ?" if title else "?, ?"
        mem.executemany(
            f"INSERT INTO {table}({columns}) VALUES({marks})",
            [tuple(r) for r in conn.execute(f"SELECT {columns} FROM {table}")],
        )
    table = {"doc": "docs", "run": "runs"}[kind]
    if new_ident is not None:
        mem.execute(f"UPDATE {table} SET id = ? WHERE id = ?", (new_ident, ident))
    if new_title is not None:
        mem.execute("UPDATE docs SET title = ? WHERE id = ?", (new_title, ident))
    return mem


def _rewrite_doc(
    src: str,
    body: str,
    wanted: set[int],
    usable: list[str],
    names_it: Callable[[str], bool],
) -> tuple[str, list[LinkChange], list[LinkChange]]:
    """`body` with the links at `wanted` positions renamed: the new text, the
    changes made and the links that could not be."""
    done: list[LinkChange] = []
    left: list[LinkChange] = []
    seen = -1

    def rewrite(embed: bool, raw: str, line: int) -> str | None:
        nonlocal seen
        target = parse_link(raw).target
        if not target or is_attachment_name(target, DEFAULT_ATTACHMENT_EXTS):
            return None
        seen += 1
        if seen not in wanted or names_it(target):
            return None  # not ours, or the old text still names it
        reason = "the new name would be ambiguous"
        for name in usable:
            candidate = retarget_raw(raw, name)
            if candidate is None:
                reason = "the link has a shape that is not rewritten"
                break
            if names_it(parse_link(candidate).target):
                done.append(LinkChange(src, seen, line, embed, raw, candidate))
                return candidate
        left.append(LinkChange(src, seen, line, embed, raw, None, reason))
        return None

    text, _ = rewrite_wikilinks(body, rewrite)
    return text, done, left


def plan(
    conn: sqlite3.Connection,
    hits: Hits,
    *,
    cause: str,
    old: str,
    new: str,
    new_ident: str,
    names: list[str],
    resolver_conn: sqlite3.Connection | None = None,
) -> Plan:
    """After the change: what each link of `hits` becomes.

    `new_ident` is the thing's id now; `old` and `new` are the old and new id or
    title as the audit event shows them. `names` are the texts a link may be
    given, best first (a new title, then the id); the first that resolves to
    exactly `hits.kind`/`new_ident` is used. Names are resolved on
    `resolver_conn` (default `conn`): a preview passes `renamed_view`."""
    cache: dict[str, doc_links.Resolution] = {}
    usable = [name for name in names if _safe_name(name)]

    def names_it(text: str) -> bool:
        return _names(
            doc_links.resolve_target(resolver_conn or conn, text, cache),
            hits.kind,
            new_ident,
        )

    changes: list[LinkChange] = []
    unresolved: list[LinkChange] = []
    bodies: dict[str, str] = {}
    titles: dict[str, str] = {}
    for src, positions in sorted(hits.by_doc.items()):
        row = conn.execute(
            "SELECT title, body FROM docs WHERE id = ? AND deleted_at IS NULL", (src,)
        ).fetchone()
        if row is None:
            continue
        text, done, left = _rewrite_doc(
            src, row[1] or "", set(positions), usable, names_it
        )
        unresolved.extend(left)
        if done:
            bodies[src] = text
            titles[src] = str(row[0])
            changes.extend(done)
    return Plan(cause, old, new, changes, unresolved, bodies, titles)


def apply(
    conn: sqlite3.Connection,
    plan_: Plan,
    stamp: Callable[[str | None], str],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Write the rewritten bodies and re-sync their links; `(before, after)`
    rows of every document written. `stamp(old updated_at)` is the new one."""
    written = []
    for src, body in sorted(plan_.bodies.items()):
        before = dict(
            conn.execute("SELECT * FROM docs WHERE id = ?", (src,)).fetchone()
        )
        conn.execute(
            "UPDATE docs SET body = ?, updated_at = ? WHERE id = ?",
            (body, stamp(before["updated_at"]), src),
        )
        doc_links.sync_doc_links(conn, src, body)
        after = dict(conn.execute("SELECT * FROM docs WHERE id = ?", (src,)).fetchone())
        written.append((before, after))
    return written


def summary(plan_: Plan, *, enabled: bool) -> dict[str, Any]:
    """The `link_updates` of a command's result (deterministic order)."""
    details = [
        {
            "doc_id": c.doc_id,
            "title": plan_.titles.get(c.doc_id, ""),
            "line": c.line,
            "from": c.written(c.old_raw),
            "to": c.written(c.new_raw),
        }
        for c in plan_.changes
    ]
    out: dict[str, Any] = {
        "cause": plan_.cause,
        "from": plan_.old,
        "to": plan_.new,
        "enabled": enabled,
        "links": len(details) if enabled else 0,
        "documents": len({d["doc_id"] for d in details}) if enabled else 0,
        "details": details if enabled else [],
        "unresolved": [
            {
                "doc_id": c.doc_id,
                "line": c.line,
                "link": c.written(c.old_raw),
                "reason": c.reason,
            }
            for c in plan_.unresolved
        ],
    }
    if not enabled:
        out["left"] = len(plan_.changes) + len(plan_.unresolved)
    return out


def sentence(updates: dict[str, Any]) -> str | None:
    """One human line for a summary, or None when no link was touched."""
    links, docs = updates["links"], updates["documents"]
    if not links:
        return None
    return (
        f"Updated {links} link{'s' if links != 1 else ''} in {docs} "
        f"document{'s' if docs != 1 else ''}."
    )


def append_events(
    root,
    state_dir,
    written: list[tuple[dict[str, Any], dict[str, Any]]],
    plan_: Plan,
    *,
    event_type: str = "doc.update",
) -> list[dict[str, str]]:
    """One audit event per rewritten document; failures come back as warnings."""
    counts: dict[str, int] = {}
    for change in plan_.changes:
        counts[change.doc_id] = counts.get(change.doc_id, 0) + 1
    warnings: list[dict[str, str]] = []
    for _before, after in written:
        payload = row_to_dict(after)  # type: ignore[arg-type]
        payload["link_rewrite"] = {
            "cause": plan_.cause,
            "from": plan_.old,
            "to": plan_.new,
            "links": counts.get(after["id"], 0),
        }
        try:
            append_event(root, event_type, payload, state_dir=state_dir)
        except OSError as error:
            warnings.append({"code": "AUDIT_WRITE_FAILED", "message": str(error)})
    return warnings


def outside_references(
    workspace_name: str | None,
    ns: str,
    ident: str,
    *,
    old_title: str | None = None,
) -> list[dict[str, Any]]:
    """Links outside this workspace's documents that name `ident` (a `run` or
    `wsdoc`), read before the rename from the cross-search index of the one
    research project linking the workspace, as it was last built.

    Notes and documents of that project are not rewritten from here (a vault
    file is written only by the project's own write layer, a document body in
    another store by its own command), so they are reported. With `old_title`
    only the links written by that title count: a link by id survives a
    retitle. Empty when there is no such project or index."""
    if not workspace_name:
        return []
    from expnote.research import xsearch
    from expnote.research.refs import linked_project_id
    from expnote.research.textkit import fold

    pid = linked_project_id(workspace_name)
    if pid is None:
        return []
    path = xsearch.xsearch_path(pid)
    if not path.is_file():
        return []
    try:
        conn = xsearch.open_reader(path)
        try:
            if not xsearch._usable(xsearch._meta(conn), pid):
                return []
            rows = conn.execute(
                "SELECT src_ns, src_ref, src_line, raw, src_path FROM xlinks "
                "WHERE dst_ns = ? AND dst_ref = ? "
                "ORDER BY src_ns, src_ref, src_line, id",
                (ns, f"{workspace_name}:{ident}"),
            ).fetchall()
        finally:
            conn.close()
    except Exception:  # an unreadable index only means nothing to report
        return []
    own = f"{workspace_name}:"
    found = []
    for src_ns, src_ref, line, raw, src_path in rows:
        if src_ns == "wsdoc" and str(src_ref).startswith(own):
            continue  # this workspace's own documents are rewritten
        if old_title is not None and fold(parse_link(raw).target) != fold(old_title):
            continue
        found.append(
            {
                "source": src_path or f"{src_ns}:{src_ref}",
                "line": line,
                "link": f"[[{raw}]]",
            }
        )
    return found


def outside_warning(outside: list[dict[str, Any]], old: str) -> str | None:
    if not outside:
        return None
    where = ", ".join(sorted({str(o["source"]) for o in outside})[:5])
    more = len({o["source"] for o in outside}) - 5
    return (
        f"{len(outside)} link(s) in the linked research project's notes or "
        f"documents name {old!r} and are not rewritten from here: {where}"
        + (f" and {more} more" if more > 0 else "")
    )

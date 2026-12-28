"""A document version's attached Markdown documents (schema v19).

One version of a main document (parent_doc_id/parent_version_seq) owns a list
of slots (S01, S02, ...); each slot pins one fixed version of a child
document. The child may live in any topic and keeps its own identity. A child
created for the attachment is stored as `<parent>-S<nn>` (`DOC-0047-S01`, read
`DOC-0047/S01`; an earlier version gave it a DOC number, which it keeps) and
carries owned=True; an existing document attached cross-topic carries
owned=False.

Dependency direction: a document version exists on its own, supplements hang
off it, and annotations never take part here. The rows live in the annotations
store's physical SQLite file, so a bind commits atomically with the publish
that creates the parent version; the link logic is this module alone.

bind writes the complete slot list for one (new) parent version. Slots
already bound for a version are kept: a later bind may only repeat them
unchanged and fill slots still empty. Inheritance into a new version and
slot allocation stay with the caller (next_slot never recycles a slot).

Entry shape: {"slot": "S01", "address": "DOC-0047/S01", "docId": "DOC-0048",
"versionSeq": 1, "title": "...", "owned": True}. list_for names the child in
docId/versionSeq/title; parents_for names the main document there instead,
while address still names the slot (DOC-0047/S01).

A store without the v19 table (a pre-v19 preview) reads as empty.
"""

from __future__ import annotations

import contextlib
import re

from expnote.research import doc_ids
from expnote.research.doc_kinds import DISCUSSION_DOC_KINDS
from expnote.research.errors import ResearchError

TABLE = "doc_supplements"
_ADDRESS = re.compile(r"([^/\s]+)/[Ss]([0-9]+)\Z")
_SLOT = re.compile(r"[Ss]?([0-9]+)\Z")


def _invalid(message):
    return ResearchError(
        "DOC_SUPPLEMENT_INVALID",
        message,
        exit_code=2,
        remediation="bind each slot once to an existing document version, "
        "without self-references, duplicate targets or cycles",
    )


def _not_found(message):
    return ResearchError(
        "ADDRESS_NOT_FOUND",
        message,
        exit_code=3,
        remediation="check the document id, version and slot: DOC-0047/S01",
    )


def _conn(store):
    return store.conn if hasattr(store, "conn") else store


def _has_table(conn):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
        ).fetchone()
        is not None
    )


def shown_kind(doc, owned) -> str:
    """What a document is called where its kind is listed: `main` or `supplement`
    for a methodology document (`owned`: `owned_ids`), else its stored kind."""
    if doc["doc_kind"] not in DISCUSSION_DOC_KINDS:
        return doc["doc_kind"]
    return "supplement" if doc["doc_id"] in owned else "main"


def _slot_label(slot_no):
    return f"S{slot_no:02d}"


def _slot_no(value):
    if isinstance(value, bool):
        raise _invalid(f"invalid supplement slot: {value!r}")
    if isinstance(value, int):
        slot_no = value
    elif isinstance(value, str) and _SLOT.match(value.strip()):
        slot_no = int(_SLOT.match(value.strip()).group(1))
    else:
        raise _invalid(f"invalid supplement slot: {value!r}")
    if slot_no < 1:
        raise _invalid(f"invalid supplement slot: {value!r}")
    return slot_no


def _version_no(value, what="versionSeq"):
    if isinstance(value, bool):
        raise _invalid(f"invalid {what}: {value!r}")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise _invalid(f"invalid {what}: {value!r}")
    if number < 1:
        raise _invalid(f"invalid {what}: {value!r}")
    return number


def _first(raw, names, default=None):
    for name in names:
        if name in raw and raw[name] is not None:
            return raw[name]
    return default


def _item(raw):
    """One bind item as (slot_no, child_doc_id, child_version_seq, owned)."""
    if not isinstance(raw, dict):
        raise _invalid(f"a supplement entry is an object, not {raw!r}")
    slot = _first(raw, ("slot", "slot_no", "slotNo"))
    child = _first(
        raw, ("docId", "child_doc_id", "childDocId", "doc_id", "child_id")
    )
    version = _first(
        raw, ("versionSeq", "version_seq", "child_version_seq", "childVersionSeq")
    )
    owned = _first(raw, ("owned",), False)
    if slot is None or child is None or version is None:
        raise _invalid("a supplement entry needs slot, docId and versionSeq")
    if not isinstance(child, str) or not child.strip():
        raise _invalid(f"invalid supplement document: {child!r}")
    if isinstance(owned, bool):
        owned_flag = owned
    elif isinstance(owned, int) and owned in (0, 1):
        owned_flag = bool(owned)
    else:
        raise _invalid(f"invalid supplement owned flag: {owned!r}")
    return (
        _slot_no(slot),
        child.strip(),
        _version_no(version),
        owned_flag,
    )


def _require_doc(conn, doc_id):
    row = conn.execute(
        "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (doc_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no discussion document: {doc_id}")
    if row[0] is None:
        raise _invalid(f"{doc_id} is not a Methodology document")


def _require_version(conn, doc_id, version_seq):
    row = conn.execute(
        "SELECT 1 FROM doc_versions WHERE doc_id=? AND version_seq=?",
        (doc_id, version_seq),
    ).fetchone()
    if row is None:
        raise _not_found(f"no version {version_seq} of {doc_id}")


def _entry(slot_no, parent_id, doc_id, version_seq, title, owned):
    return {
        "slot": _slot_label(slot_no),
        "address": f"{parent_id}/{_slot_label(slot_no)}",
        "docId": doc_id,
        "versionSeq": int(version_seq),
        "title": title or "",
        "owned": bool(owned),
    }


def list_for(store, doc_id, version_seq):
    """The supplements of one parent version, in slot order."""
    conn = _conn(store)
    if not _has_table(conn):
        return []
    rows = conn.execute(
        "SELECT s.slot_no, s.child_doc_id, s.child_version_seq, s.owned, "
        "d.title FROM doc_supplements s "
        "LEFT JOIN discussion_docs d ON d.doc_id = s.child_doc_id "
        "WHERE s.parent_doc_id=? AND s.parent_version_seq=? "
        "ORDER BY s.slot_no",
        (doc_id, version_seq),
    ).fetchall()
    return [
        _entry(r[0], doc_id, r[1], r[2], r[4], r[3]) for r in rows
    ]


def parents_for(store, doc_id, version_seq):
    """Prefer current parents, then the most recent version of each parent.

    Entries name the parent in docId/versionSeq/title; address still names
    the slot on the parent (DOC-0047/S01).
    """
    conn = _conn(store)
    if not _has_table(conn):
        return []
    rows = conn.execute(
        "SELECT s.slot_no, s.parent_doc_id, s.parent_version_seq, s.owned, "
        "d.title FROM doc_supplements s "
        "LEFT JOIN discussion_docs d ON d.doc_id = s.parent_doc_id "
        "WHERE s.child_doc_id=? AND s.child_version_seq=? "
        "ORDER BY (d.current_version_seq=s.parent_version_seq) DESC, "
        "s.owned DESC, s.parent_doc_id, s.parent_version_seq DESC, s.slot_no",
        (doc_id, version_seq),
    ).fetchall()
    return [
        _entry(r[0], r[1], r[1], r[2], r[4], r[3]) for r in rows
    ]


def inherit(store, doc_id, previous, current):
    """Copy an unchanged snapshot when the caller creates a new version."""
    conn = _conn(store)
    if _has_table(conn):
        conn.execute(
            "INSERT INTO doc_supplements(parent_doc_id,parent_version_seq,"
            "slot_no,child_doc_id,child_version_seq,owned) "
            "SELECT parent_doc_id,?,slot_no,child_doc_id,child_version_seq,"
            "owned FROM doc_supplements WHERE parent_doc_id=? "
            "AND parent_version_seq=?",
            (current, doc_id, previous),
        )


def owned_ids(store):
    """Every document created as a supplement (owned=True in some bind). A document
    pinned from elsewhere (owned=False) stays a main document."""
    conn = _conn(store)
    if not _has_table(conn):
        return set()
    return {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT child_doc_id FROM doc_supplements WHERE owned=1"
        )
    }


def owned_until(store):
    """`{owned child: the highest version of it that a slot holds}`. Its versions up
    to that one are the supplement's own history."""
    conn = _conn(store)
    if not _has_table(conn):
        return {}
    return dict(
        conn.execute(
            "SELECT child_doc_id, MAX(child_version_seq) FROM doc_supplements "
            "WHERE owned=1 GROUP BY child_doc_id"
        ).fetchall()
    )


def next_slot(store, parent_id):
    """The next free slot label for a parent, across all its versions.

    A slot used by any version is never handed out again.
    """
    conn = _conn(store)
    if not _has_table(conn):
        return _slot_label(1)
    row = conn.execute(
        "SELECT COALESCE(MAX(slot_no), 0) FROM doc_supplements "
        "WHERE parent_doc_id=?",
        (parent_id,),
    ).fetchone()
    return _slot_label(int(row[0]) + 1)


def resolve(store, address, *, parent_version=None):
    """(child_doc_id, child_version_seq) for an address like DOC-0047/S01.

    Without parent_version the parent document's current version is used.
    """
    conn = _conn(store)
    match = _ADDRESS.match(address.strip()) if isinstance(address, str) else None
    if match is None or int(match.group(2)) < 1:
        raise _not_found(f"invalid supplement address: {address!r}")
    parent_id, slot_no = match.group(1), int(match.group(2))
    parent_id = doc_ids.normalise(parent_id)
    if not _has_table(conn):
        raise _not_found(f"invalid supplement address: {address!r}")
    parent_id = doc_ids.current_id(conn, parent_id) or parent_id
    if parent_version is None:
        row = conn.execute(
            "SELECT current_version_seq FROM discussion_docs WHERE doc_id=?",
            (parent_id,),
        ).fetchone()
        if row is None:
            raise _not_found(f"no discussion document: {parent_id}")
        parent_version = row[0]
    row = conn.execute(
        "SELECT child_doc_id, child_version_seq FROM doc_supplements "
        "WHERE parent_doc_id=? AND parent_version_seq=? AND slot_no=?",
        (parent_id, parent_version, slot_no),
    ).fetchone()
    if row is None:
        raise _not_found(
            f"no supplement {_slot_label(slot_no)} on {parent_id} "
            f"parent version {parent_version}"
        )
    return (row[0], int(row[1]))


@contextlib.contextmanager
def _write_tx(store, conn):
    """Join the caller's transaction, or open one for a standalone bind."""
    if conn.in_transaction or not hasattr(store, "transaction"):
        yield
    else:
        with store.transaction():
            yield


def _reaches(edges, start, goal):
    """Whether goal is reachable from start following doc-level edges."""
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        if node == goal:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(edges.get(node, ()))
    return False


def _check_bind(conn, parent_id, parent_version, parsed):
    """Validate one bind list; return the rows it may insert.

    parsed: list of (slot_no, child_doc_id, child_version_seq, owned).
    Raises ResearchError before anything is written.
    """
    _require_doc(conn, parent_id)
    _require_version(conn, parent_id, parent_version)
    by_slot, targets = {}, set()
    for slot_no, child_id, child_version, _owned in parsed:
        if slot_no in by_slot:
            raise _invalid(f"duplicate supplement slot {_slot_label(slot_no)}")
        target = (child_id, child_version)
        if target in targets:
            raise _invalid(
                f"duplicate supplement target {child_id} version {child_version}"
            )
        if child_id == parent_id:
            raise _invalid(f"{parent_id} cannot supplement itself")
        _require_doc(conn, child_id)
        _require_version(conn, child_id, child_version)
        by_slot[slot_no] = (child_id, child_version, bool(_owned))
        targets.add(target)
    existing = {
        int(r[0]): (r[1], int(r[2]), bool(r[3]))
        for r in conn.execute(
            "SELECT slot_no, child_doc_id, child_version_seq, owned "
            "FROM doc_supplements WHERE parent_doc_id=? AND parent_version_seq=?",
            (parent_id, parent_version),
        )
    }
    if existing:
        for slot_no, bound in existing.items():
            if slot_no not in by_slot and bound[:2] in targets:
                raise _invalid(
                    f"duplicate supplement target {bound[0]} version {bound[1]}"
                )
            if slot_no in by_slot and by_slot[slot_no] != bound:
                raise _invalid(
                    f"slot {_slot_label(slot_no)} of {parent_id} version "
                    f"{parent_version} is already bound and cannot change"
                )
        if not parsed:
            raise _invalid(
                f"{parent_id} version {parent_version} already has supplements"
            )
        if set(by_slot) & set(existing) and not set(existing) <= set(by_slot):
            raise _invalid(
                "a bind naming bound slots must repeat the complete bound "
                "list unchanged; append only to slots that are still empty"
            )
    edges = {}
    for parent, child in conn.execute(
        "SELECT parent_doc_id, child_doc_id FROM doc_supplements"
    ):
        edges.setdefault(parent, set()).add(child)
    for slot_no, child_id, _ver, _owned in parsed:
        if slot_no in existing:
            continue
        edges.setdefault(parent_id, set()).add(child_id)
        if _reaches(edges, child_id, parent_id):
            raise _invalid(
                f"attaching {child_id} to {parent_id} would create a cycle"
            )
    return [
        (slot_no, *bound)
        for slot_no, bound in sorted(by_slot.items())
        if slot_no not in existing
    ]


def bind(store, parent_id, parent_version, items):
    """Write the complete supplement list for one parent version.

    items are entry dicts (slot/docId/versionSeq/owned; title and address
    are ignored). For a version with nothing bound yet every entry is
    inserted. For a bound (historical) version the entries must repeat the
    bound slots unchanged when they name them, and may fill empty slots;
    changing or dropping a bound slot is refused. The whole list is
    validated before the first insert, inside the caller's transaction or
    a transaction of its own. Returns list_for() of the bound version.
    """
    conn = _conn(store)
    if not isinstance(parent_id, str) or not parent_id.strip():
        raise _invalid(f"invalid main document: {parent_id!r}")
    parent_id = parent_id.strip()
    parent_version = _version_no(parent_version, "parent_version")
    if isinstance(items, (str, bytes)) or items is None:
        raise _invalid("supplements are a list of entries")
    try:
        raw_items = list(items)
    except TypeError:
        raise _invalid("supplements are a list of entries") from None
    parsed = [_item(raw) for raw in raw_items]
    with _write_tx(store, conn):
        if not _has_table(conn):
            raise ResearchError(
                "DOC_SUPPLEMENT_TABLE_MISSING",
                "this store has no doc_supplements table (schema before v19)",
                exit_code=5,
                remediation="open the project with expnote so the store "
                "migrates to schema 19, then bind again",
            )
        to_insert = _check_bind(conn, parent_id, parent_version, parsed)
        conn.executemany(
            "INSERT INTO doc_supplements(parent_doc_id, parent_version_seq, "
            "slot_no, child_doc_id, child_version_seq, owned) "
            "VALUES(?,?,?,?,?,?)",
            [
                (parent_id, parent_version, slot_no, child_id, child_version,
                 1 if owned else 0)
                for slot_no, child_id, child_version, owned in to_insert
            ],
        )
        return list_for(store, parent_id, parent_version)


def attach_to_rows(store, docs):
    """Attach both directions for a topic in one query, without loading bodies."""
    current = {}
    owned_docs = owned_ids(store)
    for doc in docs:
        doc["role"] = shown_kind(doc, owned_docs)
        doc["supplements"] = []
        doc["supplementParents"] = []
        current[doc["doc_id"], doc["current_version_seq"]] = doc
    conn = _conn(store)
    if not current or not _has_table(conn):
        return
    topic = docs[0]["topic_id"]
    for parent, pv, slot, child, cv, owned, pt, ct in conn.execute(
        "SELECT s.parent_doc_id,s.parent_version_seq,s.slot_no,"
        "s.child_doc_id,s.child_version_seq,s.owned,p.title,c.title "
        "FROM doc_supplements s "
        "JOIN discussion_docs p ON p.doc_id=s.parent_doc_id "
        "JOIN discussion_docs c ON c.doc_id=s.child_doc_id "
        "WHERE (p.topic_id=? AND p.current_version_seq=s.parent_version_seq) "
        "OR (c.topic_id=? AND c.current_version_seq=s.child_version_seq) "
        "ORDER BY s.parent_doc_id,s.parent_version_seq,s.slot_no",
        (topic, topic),
    ):
        if (parent, pv) in current:
            current[parent, pv]["supplements"].append(
                _entry(slot, parent, child, cv, ct, owned)
            )
        if (child, cv) in current:
            current[child, cv]["supplementParents"].append(
                _entry(slot, parent, parent, pv, pt, owned)
            )

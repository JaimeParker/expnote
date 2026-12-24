"""Annotation addresses: the one grammar for ANN references.

Canonical address: DOC-0042/ANN-1 (doc-scoped) or
topic:<topic_id>/ANN-3 (topic-scoped). A bare ANN-0171 is the legacy
internal id and still resolves. A bare ANN-1 is a local number and
resolves only inside a context scope. <note_uid>/ANN-n is an alias for
the doc-scoped address when the note_uid names exactly one doc.
A page of a plan has its plan-owned id: EV-<plan>-1/ANN-2. A document
id that `project ids` replaced still resolves (`doc_ids.current_id`)
while no live document has it.
DOC-0042/S01/ANN-1 addresses a supplement: the annotation of the
document stored as DOC-0042-S01, or, for a supplement that has a DOC
number of its own, of the child bound in slot S01 (see
`_resolve_supplement_scope`), whose canonical address stays that
number's DOC-xxxx/ANN-n.
"""

from __future__ import annotations

import importlib
import re
from collections import namedtuple
from pathlib import Path

from expnote.research import doc_ids
from expnote.research.errors import ResearchError

Scope = namedtuple("Scope", "kind id")
# `supplement_slot` (canonical "S01") is set only for a
# DOC-xxxx/S01/ANN-n address; then scope_id is the parent DOC id.
Parsed = namedtuple(
    "Parsed",
    "scope_kind scope_id local_no legacy_id raw supplement_slot",
    defaults=[None],
)

_GRAMMAR = (
    "write a full address such as DOC-0042/ANN-1, "
    "DOC-0042/S01/ANN-1 or topic:<topic_id>/ANN-3, a legacy id such as "
    "ANN-0171, or a bare ANN-1 with a document/topic context"
)
_DOC_RE = re.compile(r"DOC-(\d+)", re.IGNORECASE)
_PARENT_PATTERN = r"(DOC-\d{1,6}(?:-S\d+)*)"
_SLOT_PATTERN = r"S([0-9]{2}|[1-9][0-9]{2,17})"
_SLOT_RE = re.compile(_SLOT_PATTERN, re.IGNORECASE)
_SUPPLEMENT_REF_RE = re.compile(_PARENT_PATTERN + "/" + _SLOT_PATTERN, re.IGNORECASE)
_EXPLICIT_DOC_RE = re.compile(r"DOC-(\d{1,6})/ANN-(\d+)", re.IGNORECASE)
_EXPLICIT_SUPPLEMENT_RE = re.compile(
    _SUPPLEMENT_REF_RE.pattern + r"/ANN-(\d+)", re.IGNORECASE
)
_EXPLICIT_TOPIC_RE = re.compile(r"topic:([^\s/]+)/ANN-(\d+)", re.IGNORECASE)
_ALIAS_RE = re.compile(r"([^\s/]+)/ANN-(\d+)", re.IGNORECASE)
_BARE_RE = re.compile(r"ANN-(\d+)", re.IGNORECASE)


def _bad_option(message):
    return ResearchError(
        "USAGE_BAD_OPTION", message, exit_code=2, remediation=_GRAMMAR
    )


def _normalise_doc_id(value):
    return doc_ids.normalise(value)


def _normalise_slot(value):
    """Use at least two digits and only the necessary zero padding."""
    match = _SLOT_RE.fullmatch(str(value).strip())
    if match and int(match.group(1)) >= 1:
        return f"S{int(match.group(1)):02d}"
    return None


def _supplement_parts(value):
    """(parent_doc_id, slot) for a 'DOC-0047/S01' spelling, else None."""
    if value is None:
        return None
    match = _SUPPLEMENT_REF_RE.fullmatch(str(value).strip())
    if match and _doc_number(match.group(1)) >= 1 and int(match.group(2)) >= 1:
        return _normalise_doc_id(match.group(1)), f"S{int(match.group(2)):02d}"
    return None


def _doc_number(doc_id):
    return int(re.search(r"\d+", doc_id).group())


def _normalise_doc_ref(value):
    """A DOC id, or a DOC-xxxx/S01 supplement ref, canonicalised."""
    parts = _supplement_parts(value)
    if parts:
        return f"{parts[0]}/{parts[1]}"
    return _normalise_doc_id(value)


def parse_address(text):
    """Parse an address spelling. Raises ResearchError USAGE_EMPTY_TEXT
    (exit 2) for empty text and USAGE_BAD_OPTION (exit 2) for a spelling
    the grammar does not accept."""
    if text is None or not str(text).strip():
        raise ResearchError(
            "USAGE_EMPTY_TEXT", "an annotation address is empty", exit_code=2
        )
    raw = str(text).strip()
    match = _EXPLICIT_SUPPLEMENT_RE.fullmatch(raw)
    if match:
        doc_no = _doc_number(match.group(1))
        slot_no, local = int(match.group(2)), int(match.group(3))
        if doc_no < 1 or slot_no < 1 or local < 1:
            raise _bad_option(f"not an annotation address: {raw!r}")
        return Parsed(
            "doc",
            _normalise_doc_id(match.group(1)),
            local,
            None,
            raw,
            f"S{slot_no:02d}",
        )
    match = _EXPLICIT_DOC_RE.fullmatch(raw)
    if match:
        doc_no, local = int(match.group(1)), int(match.group(2))
        if doc_no < 1 or local < 1:
            raise _bad_option(f"not an annotation address: {raw!r}")
        return Parsed("doc", f"DOC-{doc_no:04d}", local, None, raw)
    match = _EXPLICIT_TOPIC_RE.fullmatch(raw)
    if match:
        local = int(match.group(2))
        if local < 1:
            raise _bad_option(f"not an annotation address: {raw!r}")
        return Parsed("topic", match.group(1), local, None, raw)
    match = _BARE_RE.fullmatch(raw)
    if match:
        digits = match.group(1)
        value = int(digits)
        if value < 1:
            raise _bad_option(f"not an annotation address: {raw!r}")
        if len(digits) >= 4:
            return Parsed(None, None, None, f"ANN-{value:04d}", raw)
        if digits.startswith("0"):
            raise _bad_option(f"not an annotation address: {raw!r}")
        return Parsed(None, None, value, None, raw)
    match = _ALIAS_RE.fullmatch(raw)
    if match and (
        re.fullmatch(r"DOC-\d*", match.group(1), re.IGNORECASE)
        or match.group(1).lower().startswith("topic:")
    ):
        raise _bad_option(f"not an annotation address: {raw!r}")
    if match:
        local = int(match.group(2))
        if local < 1:
            raise _bad_option(f"not an annotation address: {raw!r}")
        return Parsed("doc", match.group(1), local, None, raw)
    raise _bad_option(f"not an annotation address: {raw!r}")


def render_address(scope_kind, scope_id=None, local_no=None, *, supplement_slot=None):
    """DOC-0042/ANN-1 for a doc scope, topic:<id>/ANN-3 for a topic scope.
    A Scope passed as the first argument is also accepted. With
    supplement_slot='S01' (or a 'DOC-0042/S01' scope id) a doc scope
    renders the supplement alias DOC-0042/S01/ANN-1 instead."""
    if not isinstance(scope_kind, str):
        scope = _as_scope(scope_kind)
        if scope_id is not None and local_no is None:
            local_no = scope_id
        scope_kind, scope_id = scope.kind, scope.id
    slot = None
    if supplement_slot is not None:
        slot = _normalise_slot(supplement_slot)
        if slot is None:
            raise ValueError(supplement_slot)
    if scope_kind in ("doc", "doc_supplement"):
        parts = _supplement_parts(scope_id)
        if parts:
            if slot is not None and slot != parts[1]:
                raise ValueError(supplement_slot)
            parent, slot = parts
        else:
            parent = _normalise_doc_id(scope_id)
            if slot is None:
                parent = doc_ids.display(parent)
        if slot:
            return f"{parent}/{slot}/ANN-{int(local_no)}"
        return f"{parent}/ANN-{int(local_no)}"
    if scope_kind == "topic":
        if slot is not None:
            raise ValueError(supplement_slot)
        return f"topic:{scope_id}/ANN-{int(local_no)}"
    raise ValueError(scope_kind)


def scope_for_doc(doc_id):
    # A 'DOC-0047/S01' id stays a supplement context scope; resolution
    # of a bare local number against it goes through the child DOC.
    return Scope("doc", _normalise_doc_ref(doc_id))


def scope_for_topic(topic_id):
    return Scope("topic", str(topic_id))


def _as_scope(value):
    if value is None:
        return None
    if isinstance(value, Scope):
        ident = (
            _normalise_doc_ref(value.id)
            if value.kind in ("doc", "doc_supplement")
            else value.id
        )
        return Scope(value.kind, ident)
    if isinstance(value, dict):
        kind = value.get("kind") or value.get("scope_kind")
        ident = value.get("id") or value.get("scope_id")
        return Scope(
            kind,
            _normalise_doc_ref(ident) if kind in ("doc", "doc_supplement") else ident,
        )
    kind, ident = value[0], value[1]
    return Scope(
        kind,
        _normalise_doc_ref(ident) if kind in ("doc", "doc_supplement") else ident,
    )


def scope_of(row):
    """The Scope of an annotations row (dict or sqlite3.Row)."""
    try:
        kind, ident = row["scope_kind"], row["scope_id"]
    except (KeyError, IndexError, TypeError):
        kind, ident = None, None
    if kind and ident:
        return Scope(kind, _normalise_doc_ref(ident) if kind == "doc" else ident)
    doc_id = row["doc_id"] if "doc_id" in row.keys() else None
    if doc_id:
        return scope_for_doc(doc_id)
    return scope_for_topic(row["topic_id"])


def label_for(row, *, context_scope=None):
    """ANN-<local> inside its own scope, the full address elsewhere."""
    try:
        local_no = row["local_no"]
    except (KeyError, IndexError, TypeError):
        local_no = None
    if local_no is None:
        return row["id"]
    scope = scope_of(row)
    if _as_scope(context_scope) == scope:
        return f"ANN-{int(local_no)}"
    return render_address(scope.kind, scope.id, int(local_no))


def _row_dict(row):
    return dict(row) if row is not None else None


def _by_scope(store, scope, local_no):
    row = store.conn.execute(
        "SELECT * FROM annotations WHERE scope_kind=? AND scope_id=? AND local_no=?",
        (scope.kind, scope.id, int(local_no)),
    ).fetchone()
    return _row_dict(row)


def _by_id(store, ident):
    row = store.conn.execute(
        "SELECT * FROM annotations WHERE id=?", (ident,)
    ).fetchone()
    return _row_dict(row)


def _check_published(row, published, ref):
    if published and row.get("visibility") != "published":
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"{ref!r} is not published",
            exit_code=3,
            details={"id": row.get("id"), "visibility": row.get("visibility")},
        )
    return row


def _supplement_not_found(ref, parent_id, slot, *, detail=""):
    message = f"no supplement slot {slot} on {parent_id}: {ref}"
    if detail:
        message = f"{message} ({detail})"
    return ResearchError(
        "ADDRESS_NOT_FOUND",
        message,
        exit_code=3,
        details={"supplementParent": parent_id, "slot": slot},
    )


def _checked_parent_version(value):
    """None (the document layer's default), or a positive int version.
    Anything else is a usage error, never a silent 'latest'."""
    if value is None:
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _bad_option(f"not a parent version: {value!r}")
    return value


def _resolve_supplement_scope(store, parent_id, slot, *, parent_version, ref):
    """(child Scope, child version_seq) for a bound supplement slot.

    The binding itself is owned by `expnote.research.doc_supplements`
    (imported lazily, so this module never gains a hard dependency on
    it and ordinary addresses resolve without it). `parent_version`
    is forwarded verbatim: an explicitly locked parent version is
    honoured, and only an absent one falls through to that layer's
    default. An unbound/invalid slot, a malformed result, a nested
    supplement or a self-binding raises ADDRESS_NOT_FOUND rather than
    falling back to the parent DOC or any other annotation.
    """
    parent_id = _normalise_doc_id(parent_id)
    raw_slot = slot
    slot = _normalise_slot(slot)
    if slot is None:
        raise _supplement_not_found(ref, parent_id, str(raw_slot))
    version = _checked_parent_version(parent_version)
    try:
        doc_supplements = importlib.import_module(
            "expnote.research.doc_supplements"
        )
    except ImportError:
        raise _supplement_not_found(
            ref, parent_id, slot, detail="supplement layer unavailable"
        ) from None
    try:
        resolved = doc_supplements.resolve(
            store, f"{parent_id}/{slot}", parent_version=version
        )
    except ResearchError:
        raise
    except (TypeError, ValueError):
        raise _supplement_not_found(ref, parent_id, slot) from None
    try:
        child_id, child_seq = resolved
    except (TypeError, ValueError):
        raise _supplement_not_found(ref, parent_id, slot) from None
    if not isinstance(child_id, str) or not str(child_id).strip():
        raise _supplement_not_found(ref, parent_id, slot)
    if _supplement_parts(child_id):
        raise _supplement_not_found(ref, parent_id, slot)
    child_id = _normalise_doc_id(str(child_id).strip())
    if isinstance(child_seq, str) and child_seq.strip().isdigit():
        child_seq = int(child_seq.strip())
    if (
        isinstance(child_seq, bool)
        or not isinstance(child_seq, int)
        or child_seq < 1
    ):
        raise _supplement_not_found(ref, parent_id, slot)
    if child_id == parent_id:
        raise _supplement_not_found(ref, parent_id, slot)
    return Scope("doc", child_id), child_seq


def _supplement_row(
    store, parent_id, slot, local_no, *, parent_version, ref, published
):
    """The child DOC's annotation row for a supplement address. Without
    `parent_version`, a child stored under the slot's own id
    (`DOC-0042-S01`) is addressed by its document alone. Otherwise the row's
    document and version must both match the pinned target."""
    if parent_version is None:
        child = doc_ids.current_id(store.conn, f"{parent_id}/{slot}")
        if child is not None and doc_ids.supplement_parts(child):
            scope = Scope("doc", child)
            row = _by_scope(store, scope, local_no)
            if row is None:
                raise _not_found(store, ref, scope, local_no)
            return _check_published(row, published, ref)
    scope, child_seq = _resolve_supplement_scope(
        store, parent_id, slot, parent_version=parent_version, ref=ref
    )
    row = _by_scope(store, scope, local_no)
    if row is None:
        raise _not_found(store, ref, scope, local_no)
    if row.get("version_seq") != child_seq:
        raise _supplement_not_found(
            ref, parent_id, slot, detail="annotation belongs to another version"
        )
    row_doc = row.get("doc_id")
    if row_doc and _normalise_doc_id(row_doc) != scope.id:
        raise _supplement_not_found(ref, parent_id, slot)
    return _check_published(row, published, ref)


def _suggestions(store, scope, local_no):
    rows = store.conn.execute(
        "SELECT local_no FROM annotations WHERE scope_kind=? AND scope_id=? "
        "ORDER BY ABS(local_no-?), local_no LIMIT 3",
        (scope.kind, scope.id, int(local_no)),
    ).fetchall()
    seen = []
    for row in rows:
        address = render_address(scope.kind, scope.id, int(row[0]))
        if address not in seen:
            seen.append(address)
    return seen


def _not_found(store, ref, scope, local_no):
    return ResearchError(
        "ADDRESS_NOT_FOUND",
        f"no annotation: {ref}",
        exit_code=3,
        details={"suggestions": _suggestions(store, scope, local_no)},
    )


def _find_doc(store, ref, kind=None):
    """(row, ambiguous) for a doc reference. Lookup order: document id,
    note_uid, file_key, file_key suffix, slug/file stem, and last a
    supplement slot or replaced id. A step yielding several candidates is
    ambiguous and stops the search."""
    wanted = str(ref).strip()
    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM discussion_docs ORDER BY doc_id"
        ).fetchall()
    ]
    if kind is not None:
        rows = [r for r in rows if r.get("doc_kind") == kind]
    normalised = _normalise_doc_id(wanted)
    steps = [
        lambda r: r.get("doc_id") == wanted
        or _normalise_doc_id(r.get("doc_id", "")) == normalised,
        lambda r: r.get("note_uid") is not None and r.get("note_uid") == wanted,
        lambda r: r.get("file_key") == wanted,
        lambda r: str(r.get("file_key", "")).endswith("/" + wanted),
        lambda r: r.get("slug") == wanted
        or Path(str(r.get("file_key", ""))).stem == wanted
        or Path(str(r.get("file_key", ""))).name == wanted,
    ]
    for step in steps:
        hits = [r for r in rows if step(r)]
        if len(hits) == 1:
            return hits[0], []
        if len(hits) > 1:
            return None, hits
    current = doc_ids.current_id(store.conn, wanted)
    return next((r for r in rows if r["doc_id"] == current), None), []


def resolve_doc_ref(store, ref, *, kind=None):
    """A discussion_docs row for a DOC id, note_uid (only when it names
    exactly one doc), file_key or slug/stem. Raises ADDRESS_NOT_FOUND
    (3), AMBIGUOUS (5) or USAGE_EMPTY_TEXT (2)."""
    if ref is None or not str(ref).strip():
        raise ResearchError(
            "USAGE_EMPTY_TEXT", "a document reference is empty", exit_code=2
        )
    row, ambiguous = _find_doc(store, ref, kind=kind)
    if ambiguous:
        raise ResearchError(
            "AMBIGUOUS",
            f"{ref!r} matches {len(ambiguous)} documents",
            exit_code=5,
            remediation="pass the DOC id or the full file path",
            details={"candidates": [r["doc_id"] for r in ambiguous]},
        )
    if row is None:
        raise ResearchError(
            "ADDRESS_NOT_FOUND", f"no document: {ref}", exit_code=3
        )
    return row


def resolve_annotation(
    store, ref, *, scope=None, published=None, parent_version=None
):
    """Resolve an address to its annotations row, once, at the entry point.

    Precedence: explicit scope (including a DOC-xxxx/S01/ANN-n
    supplement alias), then a bare legacy id (ANN- + leading zero /
    four or more digits, or an exact existing id), then the context
    scope, then ADDRESS_NEEDS_SCOPE. `parent_version` is forwarded to
    the supplement layer only: an explicitly locked parent version
    pins the slot binding as of that version and is never replaced by
    the latest binding; None leaves the choice to that layer.
    """
    parsed = parse_address(ref)
    context = _as_scope(scope)
    if parsed.supplement_slot is not None:
        return _supplement_row(
            store,
            parsed.scope_id,
            parsed.supplement_slot,
            parsed.local_no,
            parent_version=parent_version,
            ref=ref,
            published=published,
        )
    if parsed.scope_kind is not None:
        explicit = Scope(
            parsed.scope_kind,
            _normalise_doc_id(parsed.scope_id)
            if parsed.scope_kind == "doc"
            else parsed.scope_id,
        )
        row = _by_scope(store, explicit, parsed.local_no)
        if row is not None:
            return _check_published(row, published, ref)
        if parsed.scope_kind == "doc":
            # A replaced document id, or a <note_uid>/ANN-n alias: accepted
            # only when it resolves to exactly one registered doc.
            try:
                doc = resolve_doc_ref(store, parsed.scope_id)
            except ResearchError as error:
                if error.code == "ADDRESS_NOT_FOUND":
                    raise _not_found(store, ref, explicit, parsed.local_no) from None
                raise
            doc_scope = scope_for_doc(doc["doc_id"])
            row = _by_scope(store, doc_scope, parsed.local_no)
            if row is not None:
                return _check_published(row, published, ref)
            raise _not_found(store, ref, doc_scope, parsed.local_no)
        raise _not_found(store, ref, explicit, parsed.local_no)
    local_no = parsed.local_no
    if parsed.legacy_id is not None:
        local_no = int(parsed.legacy_id.split("-", 1)[1])
    for ident in dict.fromkeys(
        [parsed.legacy_id, parsed.raw.upper()]
    ):
        if ident is None:
            continue
        row = _by_id(store, ident)
        if row is not None:
            return _check_published(row, published, ref)
    if context is not None:
        parts = (
            _supplement_parts(context.id)
            if context.kind in ("doc", "doc_supplement")
            else None
        )
        if parts:
            return _supplement_row(
                store,
                parts[0],
                parts[1],
                local_no,
                parent_version=parent_version,
                ref=ref,
                published=published,
            )
        row = _by_scope(store, context, local_no)
        if row is None and context.kind == "doc":
            current = doc_ids.current_id(store.conn, context.id)
            if current is not None:
                row = _by_scope(store, Scope("doc", current), local_no)
        if row is not None:
            return _check_published(row, published, ref)
        raise _not_found(store, ref, context, local_no)
    candidates = [
        render_address(r["scope_kind"], r["scope_id"], r["local_no"])
        for r in store.conn.execute(
            "SELECT scope_kind, scope_id, local_no FROM annotations "
            "WHERE local_no=? ORDER BY scope_kind, scope_id, number LIMIT 3",
            (local_no,),
        ).fetchall()
        if r["scope_kind"] is not None
    ]
    details = {"candidates": candidates}
    if parsed.legacy_id is not None:
        details["legacy"] = parsed.legacy_id
    raise ResearchError(
        "ADDRESS_NEEDS_SCOPE",
        f"{parsed.raw!r} names one annotation in several scopes",
        exit_code=3,
        remediation="write the full address, for example DOC-0042/ANN-1",
        details=details,
    )

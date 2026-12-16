"""The Methodology Blueprint: schema-v21 store, computed states and diffs.

A Blueprint is an ordered, user-approved list of steps (phases x parts)
pointing at the Rulings, Decisions, Questions and Risks behind them.
Step *states* are never stored: they are computed here from the linked
records, a disagreement note, a document pin, a not-needed reason, or the
absence of all of those. Approved versions are immutable snapshots;
edits and new proposals create new ``blueprint_versions`` rows.

Everything here is synthetic-safe project content: phases, parts, step
titles and record short titles are the project's own words.
"""

from __future__ import annotations

import contextlib
import copy
import json
import re
import sqlite3
from pathlib import Path

from expnote.db import now_iso
from expnote.research import methodology_store as ms
from expnote.research.errors import ResearchError

LINKABLE_KINDS = ("ruling", "decision", "question", "risk")
ROLES = ("settles", "constrains", "open", "risk")
GROUPS = ("parked", "principle", "overtaken")
SCOPES = ("now", "later")
# A title that already starts with its own number ("3. Train", "3) Train", "3 Train"),
# not one that merely starts with a digit ("3D scans").
_NUMBER_LABEL = re.compile(r"\s*\d+(?:[.)]|\s|$)")
# A step's short label is a few words; the views show it instead of the title.
SHORT_LABEL_MAX = 40
STALE_ACTIONS = (
    "answer",
    "keep",
    "change",
    "reopen",
    "flag",
    "withdraw",
    "supersede",
    "default",
    "approve",
    "amend",
    "retire",
    "convert",
    "drop",
)
# Live (needs sorting / linkable) and terminal states per linkable kind.
LIVE_STATES = {
    "ruling": ("proposed", "in-force"),
    "decision": ("open", "decided", "review"),
    "question": ("open", "answered"),
    "risk": ("open", "realized"),
}
TERMINAL_STATES = {
    "ruling": ("retired", "rejected"),
    "decision": ("superseded", "withdrawn"),
    "question": ("converted", "dropped"),
    "risk": ("retired",),
}
GROUP_ORDER = (
    "not_placed",
    "now",
    "later",
    "parked",
    "principle",
    "overtaken",
    "closed",
)
GROUP_LABELS = {
    "not_placed": "Not placed",
    "now": "Defines a step now",
    "later": "Later stage",
    "parked": "Parked",
    "principle": "Principle",
    "overtaken": "Overtaken",
    "closed": "Closed",
}
STATE_SYMBOLS = {
    "settled": "●",
    "settled_unconfirmed": "◐",
    "only_in_document": "◇",
    "open": "○",
    "under_review": "↻",
    "in_conflict": "≠",
    "missing": "✕",
    "postponed": "◷",
}
STATE_WORDS = {
    "settled": "settled",
    "settled_unconfirmed": "not confirmed",
    "only_in_document": "only in a document",
    "open": "open",
    "under_review": "under review",
    "in_conflict": "in conflict",
    "missing": "missing",
    "postponed": "postponed",
}
# Attention-first precedence for scope=now steps (contract section 2.1).
STATE_PRECEDENCE = (
    "in_conflict",
    "under_review",
    "open",
    "settled_unconfirmed",
    "settled",
    "only_in_document",
    "missing",
)

BLUEPRINT_TABLES = (
    "blueprint_versions",
    "blueprint_phases",
    "blueprint_parts",
    "blueprint_steps",
    "blueprint_step_phases",
    "blueprint_step_records",
    "blueprint_record_groups",
    "blueprint_record_titles",
    "blueprint_step_hints",
    "blueprint_comments",
)


def _err(code, message, *, exit_code=2, remediation=None, details=None):
    return ResearchError(
        code, message, exit_code=exit_code, remediation=remediation, details=details
    )


def _invalid(message, remediation=None):
    return _err("BLUEPRINT_INVALID", message, remediation=remediation)


def _has_table(store, name):
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _has_blueprint(store):
    return _has_table(store, "blueprint_versions")


def _current_record_event_seq(store):
    """The highest `record_events.seq` now, or 0 when none exist."""
    if not _has_table(store, "record_events"):
        return 0
    row = store.conn.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM record_events"
    ).fetchone()
    return int(row[0]) if row else 0


def _text(value):
    return "" if value is None else str(value).strip()


def _inline(value):
    return " ".join(str(value or "").split())


@contextlib.contextmanager
def _write(store):
    """A savepoint/transaction (via ``methodology_store.write``) with FK
    checks deferred to commit, so a version row and the snapshot rows that
    name each other (self FKs) can be inserted in any order."""
    with ms.write(store):
        with contextlib.suppress(sqlite3.Error):
            store.conn.execute("PRAGMA defer_foreign_keys=ON")
        yield


# --------------------------------------------------------------------------
# Record info (live states, migrated/unconfirmed detection)
# --------------------------------------------------------------------------


def _choice_migrated(store, rec_id, decision=None):
    """Whether the Decision's current choice rests on migrated words."""
    try:
        dec = decision if decision is not None else ms.decision(store, rec_id)
    except Exception:  # noqa: BLE001 - a dangling id is handled by callers
        return False
    answer = ms.choice_answer(dec)
    if not answer or not answer.get("words_id"):
        return False
    row = store.conn.execute(
        "SELECT kind FROM user_words WHERE words_id=?", (answer["words_id"],)
    ).fetchone()
    return bool(row and row[0] == "migrated")


def record_info(store, rec_id, cache=None):
    """Public-ish info for one record: kind, live/terminal status, title.

    Returns None when the record does not exist.
    """
    if cache is not None and rec_id in cache:
        return cache[rec_id]
    info = _fetch_record_info(store, rec_id)
    if cache is not None:
        cache[rec_id] = info
    return info


def _fetch_record_info(store, rec_id):
    row = store.conn.execute(
        "SELECT * FROM records WHERE rec_id=?", (rec_id,)
    ).fetchone()
    if row is None:
        return None
    base = dict(row)
    kind = base["kind"]
    info = {
        "id": rec_id,
        "rec_id": rec_id,
        "kind": kind,
        "title": base.get("title") or "",
        "status": None,
        "state": None,
        "decided_by": None,
        "choice_migrated": False,
        "reopened": False,
        "live": False,
        "terminal": False,
    }
    table = {
        "ruling": "rulings",
        "decision": "method_decisions",
        "question": "questions",
        "risk": "risks",
    }.get(kind)
    if table:
        krow = store.conn.execute(
            f"SELECT * FROM {table} WHERE rec_id=?", (rec_id,)
        ).fetchone()
        if krow is not None:
            krow = dict(krow)
            title_key = {
                "ruling": "title",
                "decision": "title",
                "question": "text",
                "risk": "statement",
            }[kind]
            if krow.get(title_key):
                info["title"] = krow[title_key]
            if kind == "ruling":
                info["state"] = krow.get("state")
                info["status"] = krow.get("state")
                info["row"] = krow
            elif kind == "decision":
                info["status"] = krow.get("status")
                info["decided_by"] = krow.get("decided_by")
                info["chosen"] = krow.get("chosen")
                info["question"] = krow.get("question")
                info["row"] = krow
                if info["status"] in ("decided", "review"):
                    info["choice_migrated"] = _choice_migrated(store, rec_id)
                elif info["status"] == "open":
                    reopened = False
                    if _has_table(store, "decision_answers"):
                        answer = store.conn.execute(
                            "SELECT outcome FROM decision_answers WHERE rec_id=? "
                            "ORDER BY answer_id DESC LIMIT 1",
                            (rec_id,),
                        ).fetchone()
                        if answer and answer[0] == "reopened":
                            reopened = True
                    if not reopened and _has_table(store, "record_events"):
                        event = store.conn.execute(
                            "SELECT action FROM record_events WHERE rec_id=? "
                            "ORDER BY seq DESC LIMIT 1",
                            (rec_id,),
                        ).fetchone()
                        if event and event[0] == "reopen":
                            reopened = True
                    info["reopened"] = reopened
            else:
                info["status"] = krow.get("status")
                info["state"] = krow.get("status")
                info["row"] = krow
    status = info["status"] or info["state"]
    if kind in LIVE_STATES:
        info["live"] = status in LIVE_STATES[kind]
        info["terminal"] = status in TERMINAL_STATES[kind]
    return info


def _all_record_infos(store, cache=None):
    cache = {} if cache is None else cache
    ids = [
        r[0]
        for r in store.conn.execute(
            "SELECT rec_id FROM records WHERE kind IN (?,?,?,?) ORDER BY rec_id",
            LINKABLE_KINDS,
        )
    ]
    for rec_id in ids:
        record_info(store, rec_id, cache)
    return cache


# --------------------------------------------------------------------------
# Versions: lookup helpers
# --------------------------------------------------------------------------


def _version_row(store, version_id):
    if not _has_blueprint(store) or version_id is None:
        return None
    row = store.conn.execute(
        "SELECT * FROM blueprint_versions WHERE version_id=?", (version_id,)
    ).fetchone()
    return dict(row) if row else None


def current_approved(store):
    """The current approved version row, or None."""
    if not _has_blueprint(store):
        return None
    row = store.conn.execute(
        "SELECT * FROM blueprint_versions WHERE status='approved' "
        "ORDER BY approved_version DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


def current_proposal(store):
    """The waiting proposed version row, or None."""
    if not _has_blueprint(store):
        return None
    row = store.conn.execute(
        "SELECT * FROM blueprint_versions WHERE status='proposed' LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


def _approved_by_label(store, row):
    words_id = row.get("approved_words_id")
    if words_id:
        wrow = store.conn.execute(
            "SELECT relayed_by FROM user_words WHERE words_id=?", (words_id,)
        ).fetchone()
        if wrow and wrow[0]:
            return wrow[0]
    return row.get("author") or ""


def _version_summary(store, row):
    return {
        "version": row.get("approved_version"),
        "versionId": row.get("version_id"),
        "version_id": row.get("version_id"),
        "approvedAt": row.get("approved_at"),
        "approvedBy": _approved_by_label(store, row),
        "author": row.get("author") or "",
        "reason": row.get("reason") or "",
        "seq": row.get("seq"),
        "status": row.get("status"),
        "createdAt": row.get("created_at"),
    }


def list_versions(store):
    """Approved version summaries, newest first."""
    if not _has_blueprint(store):
        return []
    rows = store.conn.execute(
        "SELECT * FROM blueprint_versions WHERE approved_version IS NOT NULL "
        "ORDER BY approved_version DESC"
    ).fetchall()
    return [_version_summary(store, dict(r)) for r in rows]


_MAX_SQLITE_INT = (1 << 63) - 1
_ASCII_DIGITS = re.compile(r"^[0-9]+$")


def parse_public_version_ref(value):
    """Parse a public Blueprint version ref (`current`, `proposal`, `baseline`,
    or a bounded positive ASCII integer). Raises BLUEPRINT_VERSION_NOT_FOUND
    (exit 3) for unknown or out-of-range values."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version {value!r}",
            exit_code=3,
        )
    if isinstance(value, int):
        if 1 <= value <= _MAX_SQLITE_INT:
            return value
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version {value!r}",
            exit_code=3,
        )
    text = str(value).strip()
    if not text:
        return None
    if text in ("current", "proposal", "baseline"):
        return text
    if _ASCII_DIGITS.fullmatch(text):
        number = int(text)
        if 1 <= number <= _MAX_SQLITE_INT:
            return number
    raise _err(
        "BLUEPRINT_VERSION_NOT_FOUND",
        f"no blueprint version {value!r}",
        exit_code=3,
    )


def _resolve_version(store, ref, *, public=False):
    """Resolve a diff/historical ref to a version row (or None for baseline).

    When `public=True`, numeric refs match approved versions only and never
    resolve to an internal proposal/replaced/rejected `version_id`."""
    if ref is None or ref == "baseline":
        return None
    if isinstance(ref, dict):
        return ref if ref.get("version_id") else None
    if ref == "current":
        return current_approved(store)
    if ref == "proposal":
        return current_proposal(store)
    if isinstance(ref, bool):
        return None
    if isinstance(ref, int):
        if ref < 1 or ref > _MAX_SQLITE_INT:
            return None
        row = store.conn.execute(
            "SELECT * FROM blueprint_versions WHERE approved_version=? "
            "AND status='approved'",
            (ref,),
        ).fetchone()
        if row:
            return dict(row)
        return None if public else _version_row(store, ref)
    text = str(ref).strip()
    if _ASCII_DIGITS.fullmatch(text):
        number = int(text)
        if 1 <= number <= _MAX_SQLITE_INT:
            return _resolve_version(store, number, public=public)
    return None


def load_version(store, version_id):
    """The full snapshot of one version row as a proposal-shaped dict."""
    row = _version_row(store, version_id)
    if row is None:
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version {version_id}",
            exit_code=3,
        )
    return _load_version(store, row)


def _load_version(store, row):
    vid = row["version_id"]
    phases = [
        {
            "key": r["phase_key"],
            "phase_key": r["phase_key"],
            "title": r["title"],
            "position": r["position"],
        }
        for r in store.conn.execute(
            "SELECT * FROM blueprint_phases WHERE version_id=? ORDER BY position",
            (vid,),
        )
    ]
    parts = [
        {
            "key": r["part_key"],
            "part_key": r["part_key"],
            "title": r["title"],
            "position": r["position"],
        }
        for r in store.conn.execute(
            "SELECT * FROM blueprint_parts WHERE version_id=? ORDER BY position",
            (vid,),
        )
    ]
    phase_pos = {p["phase_key"]: p["position"] for p in phases}
    steps = []
    for r in store.conn.execute(
        "SELECT * FROM blueprint_steps WHERE version_id=? ORDER BY step_key", (vid,)
    ):
        r = dict(r)
        also = [
            x[0]
            for x in store.conn.execute(
                "SELECT phase_key FROM blueprint_step_phases "
                "WHERE version_id=? AND step_key=? ORDER BY phase_key",
                (vid, r["step_key"]),
            )
        ]
        # Order also_phases by phase position for determinism.
        also.sort(key=lambda k: (phase_pos.get(k, 9999), k))
        records = [
            {
                "id": x["rec_id"],
                "rec_id": x["rec_id"],
                "role": x["role"],
                "note": x["note"] or "",
            }
            for x in store.conn.execute(
                "SELECT * FROM blueprint_step_records WHERE version_id=? "
                "AND step_key=? ORDER BY rec_id",
                (vid, r["step_key"]),
            )
        ]
        document = None
        if r.get("doc_id"):
            document = {
                "doc_id": r["doc_id"],
                "id": r["doc_id"],
                "version": r.get("doc_version_seq"),
                "version_seq": r.get("doc_version_seq"),
                "section": r.get("doc_section") or "",
            }
        steps.append(
            {
                "key": r["step_key"],
                "step_key": r["step_key"],
                "phase": r["phase_key"],
                "phase_key": r["phase_key"],
                "part": r["part_key"],
                "part_key": r["part_key"],
                "position": r["position"],
                "title": r["title"],
                "short_label": r.get("short_label") or "",
                "summary": r["summary"],
                "formula": r.get("formula") or "",
                "scope": r["scope"],
                "extends": r.get("extends_step_key"),
                "extends_step_key": r.get("extends_step_key"),
                "also_phases": also,
                "records": records,
                "document": document,
                "doc_id": r.get("doc_id"),
                "doc_version_seq": r.get("doc_version_seq"),
                "doc_section": r.get("doc_section") or "",
                "disagreement": r.get("disagreement") or "",
                "not_needed_because": r.get("not_needed_reason") or "",
                "not_needed_reason": r.get("not_needed_reason") or "",
                "text_still_right": False,
                "text_confirmed_at": r.get("text_confirmed_at"),
                "text_confirmed_event_seq": r.get("text_confirmed_event_seq"),
            }
        )
    steps.sort(
        key=lambda s: (
            phase_pos.get(s["phase_key"], 9999),
            s["position"],
            0 if s["scope"] == "now" else 1,
            s["step_key"],
        )
    )
    groups = [
        {
            "id": r["rec_id"],
            "rec_id": r["rec_id"],
            "group": r["group_key"],
            "group_key": r["group_key"],
            "short_title": r["short_title"] or "",
            "reason": r["reason"] or "",
        }
        for r in store.conn.execute(
            "SELECT * FROM blueprint_record_groups WHERE version_id=? ORDER BY rec_id",
            (vid,),
        )
    ]
    titles = [
        {
            "id": r["rec_id"],
            "rec_id": r["rec_id"],
            "short_title": r["short_title"] or "",
        }
        for r in store.conn.execute(
            "SELECT * FROM blueprint_record_titles WHERE version_id=? ORDER BY rec_id",
            (vid,),
        )
    ]
    return {
        "version_id": vid,
        "versionId": vid,
        "seq": row.get("seq"),
        "approved_version": row.get("approved_version"),
        "status": row.get("status"),
        "based_on_version": row.get("based_on_version"),
        "author": row.get("author"),
        "reason": row.get("reason") or "",
        "created_at": row.get("created_at"),
        "approved_at": row.get("approved_at"),
        "rejected_at": row.get("rejected_at"),
        "replaced_at": row.get("replaced_at"),
        "row": row,
        "phases": phases,
        "parts": parts,
        "steps": steps,
        "record_groups": groups,
        "recordGroups": groups,
        "record_titles": titles,
        "recordTitles": titles,
    }


def _step_map(loaded):
    if not loaded:
        return {}
    return {s["step_key"]: s for s in loaded.get("steps", [])}


# --------------------------------------------------------------------------
# Parsing / normalisation / validation
# --------------------------------------------------------------------------


def _first(d, *names, default=None):
    for name in names:
        if isinstance(d, dict) and d.get(name) is not None:
            return d[name]
    return default


def _norm_position(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _list_or_empty(value, label):
    if value is None:
        return []
    if not isinstance(value, list):
        raise _invalid(f"{label} must be a list")
    return value


_PROPOSAL_KEYS = frozenset(
    {
        "reason",
        "phases",
        "parts",
        "steps",
        "record_groups",
        "recordGroups",
        "record_titles",
        "recordTitles",
    }
)
_PHASE_KEYS = frozenset({"key", "phase_key", "id", "title", "name", "position"})
_PART_KEYS = frozenset({"key", "part_key", "id", "title", "name", "position"})
_STEP_KEYS = frozenset(
    {
        "key",
        "step_key",
        "id",
        "phase",
        "phase_key",
        "part",
        "part_key",
        "position",
        "scope",
        "records",
        "document",
        "doc",
        "doc_id",
        "doc_version_seq",
        "doc_version",
        "doc_section",
        "section",
        "also_phases",
        "applies_also_to",
        "appliesAlsoTo",
        "extends",
        "extends_step_key",
        "not_needed_because",
        "notNeededBecause",
        "not_needed_reason",
        "notNeededReason",
        "title",
        "name",
        "short_label",
        "shortLabel",
        "label",
        "summary",
        "text",
        "description",
        "formula",
        "disagreement",
        "text_still_right",
        "textStillRight",
    }
)
_STEP_RECORD_KEYS = frozenset({"id", "rec_id", "record", "role", "note"})
_DOCUMENT_KEYS = frozenset(
    {
        "doc_id",
        "id",
        "document_id",
        "version",
        "version_seq",
        "seq",
        "section",
        "doc_section",
    }
)
_RECORD_GROUP_KEYS = frozenset(
    {
        "id",
        "rec_id",
        "group",
        "group_key",
        "short_title",
        "title",
        "shortTitle",
        "reason",
    }
)
_RECORD_TITLE_KEYS = frozenset(
    {"id", "rec_id", "short_title", "title", "shortTitle"}
)


def _reject_unknown_keys(mapping, allowed, label):
    unknown = sorted(
        (key for key in mapping if key not in allowed), key=lambda key: str(key)
    )
    if unknown:
        names = ", ".join(repr(key) for key in unknown)
        raise _invalid(
            f"{label} has unknown key(s) {names}; "
            f"allowed keys are {', '.join(sorted(allowed))}"
        )


def _normalize(data):
    if not isinstance(data, dict):
        raise _invalid("a blueprint proposal is a mapping with phases, parts and steps")
    _reject_unknown_keys(data, _PROPOSAL_KEYS, "a blueprint proposal")
    phases = []
    for i, item in enumerate(_list_or_empty(data.get("phases"), "phases")):
        if not isinstance(item, dict):
            raise _invalid(f"phase {i + 1} is not a mapping")
        _reject_unknown_keys(item, _PHASE_KEYS, f"phase {i + 1}")
        key = _text(_first(item, "key", "phase_key", "id"))
        pos = _norm_position(item.get("position"))
        phases.append(
            {
                "key": key,
                "phase_key": key,
                "title": _text(_first(item, "title", "name")),
                "position": pos if pos is not None else i + 1,
            }
        )
    parts = []
    for i, item in enumerate(_list_or_empty(data.get("parts"), "parts")):
        if not isinstance(item, dict):
            raise _invalid(f"part {i + 1} is not a mapping")
        _reject_unknown_keys(item, _PART_KEYS, f"part {i + 1}")
        key = _text(_first(item, "key", "part_key", "id"))
        pos = _norm_position(item.get("position"))
        parts.append(
            {
                "key": key,
                "part_key": key,
                "title": _text(_first(item, "title", "name")),
                "position": pos if pos is not None else i + 1,
            }
        )
    steps = []
    counters: dict[tuple, int] = {}
    for index, item in enumerate(_list_or_empty(data.get("steps"), "steps"), start=1):
        if not isinstance(item, dict):
            raise _invalid("each step is a mapping")
        step_label = (
            f"step {_text(_first(item, 'key', 'step_key', 'id')) or index}"
        )
        _reject_unknown_keys(item, _STEP_KEYS, step_label)
        scope = _text(_first(item, "scope", default="now")) or "now"
        phase = _text(_first(item, "phase", "phase_key"))
        pos = _norm_position(item.get("position"))
        if pos is None:
            k = (scope, phase)
            counters[k] = counters.get(k, 0) + 1
            pos = counters[k]
        else:
            counters[(scope, phase)] = max(counters.get((scope, phase), 0), pos)
        records = []
        for rec in _list_or_empty(item.get("records"), "step records"):
            if isinstance(rec, str):
                records.append(
                    {"id": rec.strip(), "rec_id": rec.strip(), "role": "", "note": ""}
                )
            elif isinstance(rec, dict):
                _reject_unknown_keys(rec, _STEP_RECORD_KEYS, f"record on {step_label}")
                rid = _text(_first(rec, "id", "rec_id", "record"))
                records.append(
                    {
                        "id": rid,
                        "rec_id": rid,
                        "role": _text(rec.get("role")),
                        "note": _text(rec.get("note")),
                    }
                )
            else:
                raise _invalid("each step record is a mapping or an id")
        document = _first(item, "document", "doc")
        if isinstance(document, dict):
            _reject_unknown_keys(document, _DOCUMENT_KEYS, f"document on {step_label}")
            version = _first(document, "version", "version_seq", "seq")
            version = _norm_position(version) if version is not None else None
            document = {
                "doc_id": _text(_first(document, "doc_id", "id", "document_id")),
                "id": _text(_first(document, "doc_id", "id", "document_id")),
                "version": version,
                "version_seq": version,
                "section": _text(_first(document, "section", "doc_section")),
            }
            if not document["doc_id"] and version is None and not document["section"]:
                document = None
        elif document is None and _first(item, "doc_id"):
            version = _norm_position(_first(item, "doc_version_seq", "doc_version"))
            document = {
                "doc_id": _text(item.get("doc_id")),
                "id": _text(item.get("doc_id")),
                "version": version,
                "version_seq": version,
                "section": _text(item.get("doc_section") or item.get("section")),
            }
        elif document is not None:
            raise _invalid("a step document is a mapping or null")
        else:
            document = None
        raw_also = _first(
            item, "also_phases", "applies_also_to", "appliesAlsoTo"
        )
        if raw_also is None:
            also = []
        elif isinstance(raw_also, str):
            also = [raw_also]
        elif isinstance(raw_also, list):
            also = raw_also
        else:
            raise _invalid("also_phases must be a list of phase keys")
        extends = _first(item, "extends", "extends_step_key")
        extends = _text(extends) or None if extends is not None else None
        not_needed = _text(
            _first(
                item,
                "not_needed_because",
                "notNeededBecause",
                "not_needed_reason",
                "notNeededReason",
            )
        )
        confirmed = _first(item, "text_still_right", "textStillRight", default=False)
        if not isinstance(confirmed, bool):
            raise _invalid(f"{step_label} text_still_right must be true or false")
        steps.append(
            {
                "key": _text(_first(item, "key", "step_key", "id")),
                "step_key": _text(_first(item, "key", "step_key", "id")),
                "phase": phase,
                "phase_key": phase,
                "part": _text(_first(item, "part", "part_key")),
                "part_key": _text(_first(item, "part", "part_key")),
                "position": pos,
                "title": _text(_first(item, "title", "name")),
                "short_label": _text(
                    _first(item, "short_label", "shortLabel", "label")
                ),
                "summary": _text(_first(item, "summary", "text", "description")),
                "formula": _text(item.get("formula")),
                "scope": scope,
                "extends": extends,
                "extends_step_key": extends,
                "also_phases": [_text(x) for x in also],
                "records": records,
                "document": document,
                "disagreement": _text(item.get("disagreement")),
                "not_needed_because": not_needed,
                "not_needed_reason": not_needed,
                "text_still_right": confirmed,
            }
        )
    raw_groups = data.get("record_groups")
    if raw_groups is None or raw_groups == []:
        raw_groups = data.get("recordGroups")
    groups = []
    for index, item in enumerate(
        _list_or_empty(raw_groups, "record_groups"), start=1
    ):
        if not isinstance(item, dict):
            raise _invalid("each record group is a mapping")
        _reject_unknown_keys(item, _RECORD_GROUP_KEYS, f"record group {index}")
        rid = _text(_first(item, "id", "rec_id"))
        groups.append(
            {
                "id": rid,
                "rec_id": rid,
                "group": _text(_first(item, "group", "group_key")),
                "group_key": _text(_first(item, "group", "group_key")),
                "short_title": _text(
                    _first(item, "short_title", "title", "shortTitle")
                ),
                "reason": _text(item.get("reason")),
            }
        )
    raw_titles = data.get("record_titles")
    if raw_titles is None or raw_titles == []:
        raw_titles = data.get("recordTitles")
    titles = []
    for index, item in enumerate(
        _list_or_empty(raw_titles, "record_titles"), start=1
    ):
        if not isinstance(item, dict):
            raise _invalid("each record title is a mapping")
        _reject_unknown_keys(item, _RECORD_TITLE_KEYS, f"record title {index}")
        rid = _text(_first(item, "id", "rec_id"))
        titles.append(
            {
                "id": rid,
                "rec_id": rid,
                "short_title": _text(
                    _first(item, "short_title", "title", "shortTitle")
                ),
            }
        )
    return {
        "reason": _text(data.get("reason")),
        "phases": phases,
        "parts": parts,
        "steps": steps,
        "record_groups": groups,
        "recordGroups": groups,
        "record_titles": titles,
        "recordTitles": titles,
    }


def parse_proposal_file(path_or_text):
    """Parse a YAML/JSON proposal (a path, file text, or an already-parsed
    mapping) into a normalised proposal dict. Raises BLUEPRINT_INVALID for
    unreadable or non-mapping content."""
    if isinstance(path_or_text, dict):
        return _normalize(copy.deepcopy(path_or_text))
    if isinstance(path_or_text, Path):
        try:
            text = path_or_text.read_text(encoding="utf-8")
        except OSError as error:
            raise _invalid(f"cannot read the proposal file: {error}") from error
    elif isinstance(path_or_text, str):
        candidate = Path(path_or_text)
        try:
            is_file = candidate.is_file()
        except OSError:
            is_file = False
        if is_file and "\n" not in path_or_text:
            try:
                text = candidate.read_text(encoding="utf-8")
            except OSError as error:
                raise _invalid(f"cannot read the proposal file: {error}") from error
        else:
            text = path_or_text
    else:
        raise _invalid("a proposal is a file path, YAML/JSON text, or a mapping")
    try:
        import yaml
    except ImportError as error:  # pragma: no cover
        raise ResearchError(
            "ENV_MISSING_DEPENDENCY",
            "The research layer needs pyyaml, which is not installed.",
            exit_code=6,
            remediation="pip install 'expnote[research]'",
        ) from error
    try:
        data = yaml.safe_load(text)
    except Exception as error:  # noqa: BLE001 - surface any YAML error uniformly
        raise _invalid(f"the proposal is not valid YAML/JSON: {error}") from error
    if not isinstance(data, dict):
        raise _invalid("a blueprint proposal is a mapping with phases, parts and steps")
    return _normalize(data)


def _check_record(store, rec_id, cache):
    info = record_info(store, rec_id, cache)
    if info is None:
        raise _err(
            "BLUEPRINT_UNKNOWN_RECORD",
            f"unknown record {rec_id}",
            remediation="link only records that exist in this project",
        )
    if info["kind"] not in LINKABLE_KINDS:
        raise _invalid(
            f"{rec_id} is a {info['kind']}; only rulings, decisions, questions "
            "and risks can stand behind a blueprint step"
        )
    if info["terminal"]:
        raise _invalid(
            f"{rec_id} is {info['status'] or info['state']} (terminal); a new "
            "blueprint version links only live records"
        )
    return info


def validate_proposal(store, data):
    """Validate a proposal dict (normalised or raw file shape) against the
    store. Returns the normalised dict; raises ResearchError with a
    BLUEPRINT_* code and exit_code 2 on any problem."""
    norm = (
        _normalize(copy.deepcopy(data))
        if isinstance(data, dict)
        else parse_proposal_file(data)
    )
    for field in (
        "phases",
        "parts",
        "steps",
        "record_groups",
        "record_titles",
    ):
        _list_or_empty(norm.get(field), field)
    for step in norm.get("steps") or []:
        if not isinstance(step, dict):
            raise _invalid("each step is a mapping")
        _list_or_empty(step.get("records"), "step records")
        _list_or_empty(step.get("also_phases"), "also_phases")
    if not norm["phases"]:
        raise _invalid("a blueprint needs at least one phase")
    if not norm["parts"]:
        raise _invalid("a blueprint needs at least one part")
    if not norm["steps"]:
        raise _invalid("a blueprint needs at least one step")
    for label, items, keyname in (
        ("phase", norm["phases"], "phase_key"),
        ("part", norm["parts"], "part_key"),
    ):
        keys = [i[keyname] for i in items]
        if any(not k for k in keys):
            raise _invalid(f"every {label} needs a key")
        if len(set(keys)) != len(keys):
            raise _invalid(f"duplicate {label} keys")
        positions = [i["position"] for i in items]
        if len(set(positions)) != len(positions):
            raise _invalid(f"duplicate {label} positions")
        for i in items:
            if not i["title"]:
                raise _invalid(f"{label} {i[keyname]} needs a title")
    phase_keys = {p["phase_key"] for p in norm["phases"]}
    part_keys = {p["part_key"] for p in norm["parts"]}
    step_keys = [s["step_key"] for s in norm["steps"]]
    if any(not k for k in step_keys):
        raise _invalid("every step needs a key")
    if len(set(step_keys)) != len(step_keys):
        dup = next(k for k in step_keys if step_keys.count(k) > 1)
        raise _err(
            "BLUEPRINT_DUPLICATE_STEP",
            f"duplicate step key {dup}",
            remediation="each step key appears once in a blueprint",
        )
    positions_seen = set()
    for s in norm["steps"]:
        pk = (s["scope"], s["phase_key"], s["position"])
        if pk in positions_seen:
            raise _invalid(
                f"duplicate position {s['position']} for scope {s['scope']} "
                f"in phase {s['phase_key']}"
            )
        positions_seen.add(pk)
    by_key = {s["step_key"]: s for s in norm["steps"]}
    cache: dict = {}
    stepped: dict[str, str] = {}
    for s in norm["steps"]:
        if not s["title"]:
            raise _invalid(f"step {s['step_key']} needs a title")
        label = s.get("short_label") or ""
        if len(label) > SHORT_LABEL_MAX or "\n" in label:
            raise _invalid(
                f"step {s['step_key']} short_label is {len(label)} characters "
                f"or has a line break; keep it to one line of at most "
                f"{SHORT_LABEL_MAX} characters"
            )
        if s["phase_key"] not in phase_keys:
            raise _invalid(
                f"step {s['step_key']} is in unknown phase {s['phase_key']!r}"
            )
        if s["part_key"] not in part_keys:
            raise _invalid(f"step {s['step_key']} is in unknown part {s['part_key']!r}")
        if s["scope"] not in SCOPES:
            raise _invalid(
                f"step {s['step_key']} scope is {s['scope']!r}, not now or later"
            )
        for other in s["also_phases"]:
            if other not in phase_keys:
                raise _invalid(
                    f"step {s['step_key']} also applies to unknown phase {other!r}"
                )
            if other == s["phase_key"]:
                raise _invalid(
                    f"step {s['step_key']} also applies to its own phase {other!r}"
                )
        if s["scope"] == "later":
            if not s["extends"]:
                raise _err(
                    "BLUEPRINT_INVALID",
                    f"later step {s['step_key']} must name the now step it extends",
                    remediation="set extends to a scope=now step key",
                )
            target = by_key.get(s["extends"])
            if target is None:
                raise _invalid(
                    f"later step {s['step_key']} extends unknown step {s['extends']!r}"
                )
            if target["scope"] != "now":
                raise _invalid(
                    f"later step {s['step_key']} extends {s['extends']}, "
                    "which is not a now step"
                )
        elif s["extends"]:
            raise _invalid(
                f"now step {s['step_key']} cannot set extends {s['extends']!r}; "
                "only a later step extends a now step"
            )
        doc = s.get("document")
        if doc:
            if not doc.get("doc_id"):
                raise _invalid(f"step {s['step_key']} document needs a doc_id")
            _check_document(store, s)
        seen_recs = set()
        for rec in s["records"]:
            rid = rec["rec_id"]
            if not rid:
                raise _invalid(f"step {s['step_key']} has a record without an id")
            if rid in seen_recs:
                raise _err(
                    "BLUEPRINT_DUPLICATE_RECORD",
                    f"record {rid} appears twice on step {s['step_key']}",
                )
            seen_recs.add(rid)
            if rid in stepped:
                pass  # a record may stand behind several steps
            stepped.setdefault(rid, s["step_key"])
            if rec["role"] not in ROLES:
                raise _invalid(
                    f"record {rid} on step {s['step_key']} has role "
                    f"{rec['role']!r}; role is one of {', '.join(ROLES)}"
                )
            info = _check_record(store, rid, cache)
            if rec["role"] == "risk" and info["kind"] != "risk":
                raise _invalid(
                    f"record {rid} on step {s['step_key']} has role 'risk' but is "
                    f"a {info['kind']}; only a risk can carry the risk badge"
                )
            if info["kind"] == "risk" and rec["role"] != "risk":
                raise _invalid(
                    f"record {rid} on step {s['step_key']} is a risk; "
                    f"a risk record carries only role 'risk', not {rec['role']!r}"
                )
    grouped = {}
    for g in norm["record_groups"]:
        rid = g["rec_id"]
        if not rid:
            raise _invalid("a record group needs a record id")
        if g["group_key"] not in GROUPS:
            raise _invalid(
                f"record {rid} group is {g['group_key']!r}; "
                f"group is one of {', '.join(GROUPS)}"
            )
        if g["group_key"] in ("parked", "overtaken") and not g["reason"]:
            raise _invalid(
                f"record {rid} in group {g['group_key']} needs a reason"
            )
        if rid in grouped:
            raise _err(
                "BLUEPRINT_RECORD_CONFLICT",
                f"record {rid} is grouped twice",
            )
        grouped[rid] = g
        _check_record(store, rid, cache)
    for rid in stepped:
        if rid in grouped:
            raise _err(
                "BLUEPRINT_RECORD_CONFLICT",
                f"record {rid} is both on a step and in record group "
                f"{grouped[rid]['group_key']}",
                remediation="place the record on a step or in one group, not both",
            )
    seen_titles = set()
    for t in norm["record_titles"]:
        rid = t["rec_id"]
        if not rid:
            raise _invalid("a record title needs a record id")
        if rid in seen_titles:
            raise _invalid(f"record {rid} has two short titles")
        seen_titles.add(rid)
        info = record_info(store, rid, cache)
        if info is None:
            raise _err("BLUEPRINT_UNKNOWN_RECORD", f"unknown record {rid}")
        if info["kind"] not in LINKABLE_KINDS:
            raise _invalid(
                f"{rid} is a {info['kind']}; short titles are for linkable records"
            )
    return norm


def _looks_normalised(data):
    return (
        isinstance(data, dict)
        and isinstance(data.get("steps"), list)
        and bool(data["steps"])
        and isinstance(data["steps"][0], dict)
        and "step_key" in data["steps"][0]
        and "phase_key" in data["steps"][0]
    )


def _check_document(store, step):
    doc = step["document"]
    doc_id, version = doc["doc_id"], doc.get("version")
    if version is not None:
        found = store.conn.execute(
            "SELECT 1 FROM doc_versions WHERE doc_id=? AND version_seq=?",
            (doc_id, version),
        ).fetchone()
        if not found:
            raise _invalid(
                f"step {step['step_key']} document {doc_id} version {version} "
                "does not exist"
            )
    else:
        found = store.conn.execute(
            "SELECT 1 FROM doc_versions WHERE doc_id=?", (doc_id,)
        ).fetchone()
        if not found:
            raise _invalid(f"step {step['step_key']} document {doc_id} does not exist")


# --------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------


def _next_version_id(store):
    row = store.conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name='blueprint_versions'"
    ).fetchone()
    if row:
        return int(row[0]) + 1
    row = store.conn.execute(
        "SELECT COALESCE(MAX(version_id), 0) FROM blueprint_versions"
    ).fetchone()
    return int(row[0]) + 1


def _next_seq(store):
    row = store.conn.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM blueprint_versions"
    ).fetchone()
    return int(row[0]) + 1


def _text_fields(step):
    return (
        step.get("title") or "",
        step.get("summary") or "",
        step.get("formula") or "",
        step.get("disagreement") or "",
        step.get("not_needed_because") or step.get("not_needed_reason") or "",
    )


def _watermark_for(store, step, prev_steps, prev_row, now):
    """The (text_confirmed_at, text_confirmed_event_seq) an unchanged step
    inherits from its previous version, or None when the step was newly
    written, reworded or marked `text_still_right` (so its approval stamps
    the new version's approval timestamp and record-event sequence)."""
    if step.get("text_still_right"):
        return None
    prev = prev_steps.get(step["step_key"])
    if prev is None:
        return None
    if _text_fields(step) != _text_fields(prev):
        return None
    at = prev.get("text_confirmed_at") or (
        prev_row.get("approved_at") if prev_row else None
    )
    seq = prev.get("text_confirmed_event_seq")
    if seq is None and prev_row is not None:
        seq = prev_row.get("approved_event_seq")
    if at is None and seq is None:
        return None
    return (at, seq)


def _insert_proposal(
    store,
    norm,
    *,
    author,
    reason,
    based_on_version,
    prev_row=None,
    preserve_watermark=None,
):
    """Insert a new proposed version (caller holds the write transaction).

    A waiting proposal is first marked replaced in the same transition
    that names its successor: the predicted next version_id, so the
    one-step transition allowed by the immutability trigger is enough.
    """
    now = now_iso()
    prev_steps = {}
    if prev_row is not None:
        prev_steps = _step_map(_load_version(store, prev_row))
    preserve_watermark = preserve_watermark or {}
    old = current_proposal(store)
    next_id = _next_version_id(store)
    if old is not None:
        store.conn.execute(
            "UPDATE blueprint_versions SET status='replaced', replaced_at=?, "
            "replaced_by_version=? WHERE version_id=?",
            (now, next_id, old["version_id"]),
        )
    cur = store.conn.execute(
        "INSERT INTO blueprint_versions(seq, status, based_on_version, author, "
        "reason, created_at) VALUES(?, 'proposed', ?, ?, ?, ?)",
        (_next_seq(store), based_on_version, author, reason or "", now),
    )
    vid = cur.lastrowid
    for p in norm["phases"]:
        store.conn.execute(
            "INSERT INTO blueprint_phases(version_id, phase_key, position, title) "
            "VALUES(?,?,?,?)",
            (vid, p["phase_key"], p["position"], p["title"]),
        )
    for p in norm["parts"]:
        store.conn.execute(
            "INSERT INTO blueprint_parts(version_id, part_key, position, title) "
            "VALUES(?,?,?,?)",
            (vid, p["part_key"], p["position"], p["title"]),
        )
    # Now steps first, so a later step's extends target already exists even
    # without deferred FK checks.
    ordered_steps = sorted(
        norm["steps"], key=lambda s: (0 if s["scope"] == "now" else 1, s["step_key"])
    )
    for s in ordered_steps:
        doc = s.get("document") or {}
        if s["step_key"] in preserve_watermark:
            watermark = preserve_watermark[s["step_key"]]
        else:
            watermark = _watermark_for(store, s, prev_steps, prev_row, now)
        if isinstance(watermark, tuple):
            wm_at, wm_seq = watermark
        else:
            wm_at, wm_seq = watermark, None
        store.conn.execute(
            "INSERT INTO blueprint_steps(version_id, step_key, phase_key, "
            "position, part_key, title, summary, formula, scope, "
            "extends_step_key, doc_id, doc_version_seq, doc_section, "
            "disagreement, not_needed_reason, text_confirmed_at, "
            "text_confirmed_event_seq, short_label) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                vid,
                s["step_key"],
                s["phase_key"],
                s["position"],
                s["part_key"],
                s["title"],
                s["summary"],
                s["formula"],
                s["scope"],
                s.get("extends"),
                doc.get("doc_id") if doc else None,
                doc.get("version") if doc else None,
                (doc.get("section") or "") if doc else "",
                s["disagreement"],
                s["not_needed_because"],
                wm_at,
                wm_seq,
                s.get("short_label") or "",
            ),
        )
    for s in norm["steps"]:
        for phase_key in s["also_phases"]:
            store.conn.execute(
                "INSERT INTO blueprint_step_phases(version_id, step_key, phase_key) "
                "VALUES(?,?,?)",
                (vid, s["step_key"], phase_key),
            )
        for rec in s["records"]:
            store.conn.execute(
                "INSERT INTO blueprint_step_records(version_id, step_key, rec_id, "
                "role, note) VALUES(?,?,?,?,?)",
                (vid, s["step_key"], rec["rec_id"], rec["role"], rec["note"]),
            )
    for g in norm["record_groups"]:
        store.conn.execute(
            "INSERT INTO blueprint_record_groups(version_id, rec_id, group_key, "
            "short_title, reason) VALUES(?,?,?,?,?)",
            (vid, g["rec_id"], g["group_key"], g["short_title"], g["reason"]),
        )
    for t in norm["record_titles"]:
        store.conn.execute(
            "INSERT INTO blueprint_record_titles(version_id, rec_id, short_title) "
            "VALUES(?,?,?)",
            (vid, t["rec_id"], t["short_title"]),
        )
    return _version_row(store, vid)


def _resolve_based_on(store, based_on):
    if based_on is None:
        row = current_approved(store)
        return row["version_id"] if row else None
    if isinstance(based_on, dict) and based_on.get("version_id"):
        return int(based_on["version_id"])
    row = _resolve_version(store, based_on)
    if row is None:
        # An int may be a raw version_id of a non-approved row.
        row = _version_row(store, based_on) if isinstance(based_on, int) else None
    if row is None:
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version to base a proposal on: {based_on!r}",
            exit_code=3,
        )
    return row["version_id"]


def propose_blueprint(store, data, *, author, reason="", based_on=None):
    """Validate `data` and store it as the waiting proposal.

    A previous waiting proposal is marked replaced and kept in history.
    `author` is the proposing agent's name. Returns the new version row
    (with ``versionId``/``version_id`` and ``seq`` keys)."""
    if not _text(author):
        raise _invalid("a proposal needs its author (the proposing agent)")
    norm = validate_proposal(store, data)
    reason = _text(reason) or norm.get("reason") or ""
    based_on_id = _resolve_based_on(store, based_on)
    prev_row = _version_row(store, based_on_id) if based_on_id else None
    with _write(store):
        row = _insert_proposal(
            store,
            norm,
            author=_text(author),
            reason=reason,
            based_on_version=based_on_id,
            prev_row=prev_row,
        )
    return _public_version_row(row)


def _public_version_row(row):
    if row is None:
        return None
    return {
        **row,
        "versionId": row.get("version_id"),
        "version_id": row.get("version_id"),
        "seq": row.get("seq"),
        "status": row.get("status"),
        "approvedVersion": row.get("approved_version"),
        "approved_version": row.get("approved_version"),
        "basedOnVersion": row.get("based_on_version"),
        "based_on_version": row.get("based_on_version"),
        "createdAt": row.get("created_at"),
        "created_at": row.get("created_at"),
        "reason": row.get("reason") or "",
        "author": row.get("author") or "",
    }


def edit_proposal(
    store, *, edits=None, moves=None, author="gui", reason="", words_id=None
):
    """Clone the waiting proposal with step edits / record moves applied.

    `edits`: {step_key: {field: value}} (or a list of {key/step, ...fields});
    fields title|short_label|summary|formula|scope|extends|phase|part|
    also_phases|position|notNeededBecause|disagreement (aliases accepted;
    `position` is the 1-based place within the step's phase and scope, the
    other steps keep their order). With no proposal waiting, the current
    approved version is the starting point, so a user can begin a proposal
    from a single edit. `moves`: {rec_id: group} or [{id, group/to, role?,
    short_title?, reason?}] with group parked|principle|overtaken|not_placed|
    step:<key>. The prior proposal is marked replaced and kept; the clone
    is a new waiting proposal. Returns the new version row."""
    proposal = current_proposal(store)
    from_approved = proposal is None
    if from_approved:
        proposal = current_approved(store)
    if proposal is None:
        raise _err(
            "BLUEPRINT_NO_PROPOSAL",
            "no blueprint proposal is waiting to be edited",
            remediation="propose a blueprint first",
        )
    loaded = _load_version(store, proposal)
    data = _normalize(
        {
            "reason": loaded["reason"],
            "phases": loaded["phases"],
            "parts": loaded["parts"],
            "steps": [
                {
                    key: value
                    for key, value in step.items()
                    if key
                    not in ("text_confirmed_at", "text_confirmed_event_seq")
                }
                for step in loaded["steps"]
            ],
            "record_groups": loaded["record_groups"],
            "record_titles": loaded["record_titles"],
        }
    )
    # An edited waiting proposal keeps the text watermarks it already holds; a
    # proposal started from the approved version lets `_watermark_for` carry
    # the approved version's mark over to every step whose text is unchanged.
    preserve = (
        {}
        if from_approved
        else {
            s["step_key"]: (
                s.get("text_confirmed_at"),
                s.get("text_confirmed_event_seq"),
            )
            for s in loaded["steps"]
        }
    )
    by_key = {s["step_key"]: s for s in data["steps"]}
    orig_bucket = {
        s["step_key"]: (s["scope"], s["phase_key"]) for s in data["steps"]
    }
    changed_text_steps = set()
    wanted_places = {}
    for step_key, fields in _edit_items(edits):
        step = by_key.get(step_key)
        if step is None:
            raise _invalid(f"no step {step_key} in the waiting proposal")
        for field, value in fields.items():
            _apply_step_edit(step, field, value, changed_text_steps, wanted_places)
    # Reassign a free position when a step moves onto an occupied slot.
    occupied = set()
    rehomed = []
    for step in data["steps"]:
        bucket = (step["scope"], step["phase_key"])
        if bucket != orig_bucket.get(step["step_key"]):
            rehomed.append(step)
        else:
            occupied.add((step["scope"], step["phase_key"], step["position"]))
    for step in rehomed:
        slot = (step["scope"], step["phase_key"], step["position"])
        if slot in occupied:
            used = [
                pos
                for sc, ph, pos in occupied
                if sc == step["scope"] and ph == step["phase_key"]
            ]
            step["position"] = (max(used) if used else 0) + 1
        occupied.add((step["scope"], step["phase_key"], step["position"]))
    _place_steps(data["steps"], wanted_places)
    for rec_id, move in _move_items(moves):
        _apply_move(store, data, rec_id, move)
    data = _normalize(data)
    for key in changed_text_steps:
        preserve.pop(key, None)
    norm = validate_proposal(store, data)
    if from_approved:
        based = proposal["version_id"]
        prev_row = proposal
        default_reason = ""
    else:
        based = proposal.get("based_on_version")
        prev_row = _version_row(store, based) if based else None
        default_reason = loaded["reason"]
    with _write(store):
        row = _insert_proposal(
            store,
            norm,
            author=_text(author) or "gui",
            reason=_text(reason) or default_reason,
            based_on_version=based,
            prev_row=prev_row,
            preserve_watermark=preserve,
        )
    return _public_version_row(row)


def _edit_items(edits):
    if not edits:
        return []
    if isinstance(edits, dict) and (
        "key" in edits or "step" in edits or "step_key" in edits
    ):
        key = edits.get("key") or edits.get("step") or edits.get("step_key")
        return [
            (
                str(key),
                {
                    k: v
                    for k, v in edits.items()
                    if k not in ("key", "step", "step_key")
                },
            )
        ]
    if isinstance(edits, dict):
        items = []
        for key, fields in edits.items():
            if not isinstance(fields, dict):
                raise _invalid(f"edits for step {key} are a mapping of fields")
            items.append((str(key), dict(fields)))
        return items
    if isinstance(edits, (list, tuple)):
        items = []
        for entry in edits:
            if not isinstance(entry, dict):
                raise _invalid("each step edit is a mapping")
            key = entry.get("key") or entry.get("step") or entry.get("step_key")
            if not key:
                raise _invalid("each step edit names its step")
            if "fields" in entry and not isinstance(entry.get("fields"), dict):
                raise _invalid(f"edits for step {key} are a mapping of fields")
            fields = (
                entry.get("fields")
                if isinstance(entry.get("fields"), dict)
                else {
                    k: v
                    for k, v in entry.items()
                    if k not in ("key", "step", "step_key", "fields")
                }
            )
            items.append((str(key), dict(fields)))
        return items
    raise _invalid("edits are a mapping by step or a list of edits")


def _place_steps(steps, wanted_places):
    """Put each step named in `wanted_places` ({step_key: 1-based place}) at
    that place among the steps of its phase and scope; the others keep their
    order. Positions of the affected phases are renumbered 1..n."""
    if not wanted_places:
        return
    by_key = {s["step_key"]: s for s in steps}
    buckets = {
        (by_key[key]["scope"], by_key[key]["phase_key"]) for key in wanted_places
    }
    for scope, phase in sorted(buckets):
        members = [
            s for s in steps if s["scope"] == scope and s["phase_key"] == phase
        ]
        placed = sorted(
            (s for s in members if s["step_key"] in wanted_places),
            key=lambda s: (wanted_places[s["step_key"]], s["step_key"]),
        )
        ordered = sorted(
            (s for s in members if s["step_key"] not in wanted_places),
            key=lambda s: (s["position"], s["step_key"]),
        )
        for step in placed:
            index = min(wanted_places[step["step_key"]], len(ordered) + 1) - 1
            ordered.insert(index, step)
        for number, step in enumerate(ordered, start=1):
            step["position"] = number


def _apply_step_edit(step, field, value, changed_text_steps, wanted_places=None):
    aliases = {
        "shortLabel": "short_label",
        "label": "short_label",
        "notNeededBecause": "not_needed_because",
        "not_needed_reason": "not_needed_because",
        "notNeededReason": "not_needed_because",
        "extends_step_key": "extends",
        "phase_key": "phase",
        "part_key": "part",
    }
    if not isinstance(field, str):
        raise _invalid(f"step field {field!r} cannot be edited in a proposal")
    field = aliases.get(field, field)
    text_fields = {"title", "summary", "formula", "disagreement", "not_needed_because"}
    if field == "title":
        step["title"] = _text(value)
    elif field == "short_label":
        step["short_label"] = _text(value)
        return  # a label is not step text: it never marks the text outdated
    elif field == "position":
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise _invalid("position is a whole number, 1 or more")
        try:
            place = int(value)
        except ValueError:
            raise _invalid("position is a whole number, 1 or more") from None
        if place < 1:
            raise _invalid("position is a whole number, 1 or more")
        if wanted_places is None:
            raise _invalid("position cannot be edited here")
        wanted_places[step["step_key"]] = place
        return
    elif field == "summary":
        step["summary"] = _text(value)
    elif field == "formula":
        step["formula"] = _text(value)
    elif field == "disagreement":
        step["disagreement"] = _text(value)
    elif field == "not_needed_because":
        step["not_needed_because"] = _text(value)
        step["not_needed_reason"] = step["not_needed_because"]
    elif field == "scope":
        step["scope"] = _text(value)
    elif field == "extends":
        step["extends"] = _text(value) or None
        step["extends_step_key"] = step["extends"]
    elif field == "phase":
        step["phase"] = _text(value)
        step["phase_key"] = step["phase"]
    elif field == "part":
        step["part"] = _text(value)
        step["part_key"] = step["part"]
    elif field == "also_phases":
        if value is None:
            also = []
        elif isinstance(value, str):
            also = [value]
        elif isinstance(value, list):
            also = value
        else:
            raise _invalid("also_phases must be a list of phase keys")
        step["also_phases"] = [_text(x) for x in also]
    elif field == "text_still_right":
        if not isinstance(value, bool):
            raise _invalid("text_still_right must be true or false")
        step["text_still_right"] = value
        if value:
            changed_text_steps.add(step["step_key"])
            return
    else:
        raise _invalid(f"step field {field!r} cannot be edited in a proposal")
    if field in text_fields:
        changed_text_steps.add(step["step_key"])


def _move_items(moves):
    if not moves:
        return []
    if isinstance(moves, dict):
        return [
            (str(k), dict(v) if isinstance(v, dict) else {"group": str(v)})
            for k, v in moves.items()
        ]
    if isinstance(moves, (list, tuple)):
        items = []
        for entry in moves:
            if not isinstance(entry, dict):
                raise _invalid("each record move is a mapping")
            rid = entry.get("id") or entry.get("rec_id") or entry.get("record")
            if not rid:
                raise _invalid("each record move names its record")
            items.append((str(rid), dict(entry)))
        return items
    raise _invalid("moves are a mapping by record or a list of moves")


def _apply_move(store, data, rec_id, move):
    target = _text(_first(move, "group", "to", "target", "group_key"))
    if not target:
        raise _invalid(f"move for {rec_id} names no group or step")
    role = _text(move.get("role")) or None
    short_title = _text(_first(move, "short_title", "title"))
    reason = _text(move.get("reason"))
    old_role = None
    for step in data["steps"]:
        kept = []
        for rec in step["records"]:
            if rec["rec_id"] == rec_id:
                old_role = rec["role"]
            else:
                kept.append(rec)
        step["records"] = kept
    data["record_groups"] = [g for g in data["record_groups"] if g["rec_id"] != rec_id]
    data["recordGroups"] = data["record_groups"]
    if target == "not_placed":
        return
    if target.startswith("step:"):
        step_key = target[len("step:") :]
        step = next((s for s in data["steps"] if s["step_key"] == step_key), None)
        if step is None:
            raise _invalid(
                f"move target step {step_key} is not in the waiting proposal"
            )
        if not role and not old_role:
            info = record_info(store, rec_id) or {}
            role = "risk" if info.get("kind") == "risk" else "open"
        step["records"].append(
            {
                "id": rec_id,
                "rec_id": rec_id,
                "role": role or old_role,
                "note": _text(move.get("note")),
            }
        )
        return
    if target not in GROUPS:
        raise _invalid(
            f"move group {target!r} is not one of {', '.join(GROUPS)}, "
            "not_placed or step:<key>"
        )
    if target in ("parked", "overtaken") and not reason:
        raise _invalid(f"moving {rec_id} to {target} needs a reason")
    data["record_groups"].append(
        {
            "id": rec_id,
            "rec_id": rec_id,
            "group": target,
            "group_key": target,
            "short_title": short_title,
            "reason": reason,
        }
    )
    data["recordGroups"] = data["record_groups"]


def _require_words(store, words_id):
    if not words_id:
        raise _err(
            "USER_WORDS_REQUIRED",
            "the user's words are required",
            exit_code=7,
            remediation="relay the user's own sentence (quote), "
            "terminal choice, or page click",
        )
    row = store.conn.execute(
        "SELECT words_id FROM user_words WHERE words_id=?", (words_id,)
    ).fetchone()
    if row is None:
        raise _err(
            "USER_WORDS_REQUIRED", "those user words are not stored", exit_code=7
        )
    return int(words_id)


def _resolve_proposed(store, version_id):
    proposal = current_proposal(store)
    if proposal is None:
        raise _err(
            "BLUEPRINT_NO_PROPOSAL", "no blueprint proposal is waiting", exit_code=2
        )
    # Dynamic aliases are for reads only. A decision always targets the
    # immutable version id resolved from the reviewed revision.
    if type(version_id) is int and version_id == proposal["version_id"]:
        return proposal
    row = _version_row(store, version_id) if type(version_id) is int else None
    if row is None:
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version {version_id!r}",
            exit_code=3,
        )
    raise _err(
        "BLUEPRINT_NOT_PROPOSED",
        f"blueprint revision {row['seq']} is {row['status']}, "
        "not the waiting proposal",
        exit_code=2,
    )


def approve_blueprint(store, version_id, *, words_id, actor="gui"):
    """Approve the waiting proposal with the user's words. Assigns the next
    approved_version. Never mutates any other record."""
    words_id = _require_words(store, words_id)
    proposal = _resolve_proposed(store, version_id)
    at = now_iso()
    with _write(store):
        event_seq = _current_record_event_seq(store)
        nxt = store.conn.execute(
            "SELECT COALESCE(MAX(approved_version), 0)+1 FROM blueprint_versions"
        ).fetchone()[0]
        store.conn.execute(
            "UPDATE blueprint_versions SET status='approved', "
            "approved_version=?, approved_at=?, approved_words_id=?, "
            "approved_event_seq=? WHERE version_id=?",
            (int(nxt), at, words_id, event_seq, proposal["version_id"]),
        )
        row = _version_row(store, proposal["version_id"])
    return _public_version_row(row)


def reject_blueprint(store, version_id, *, words_id, actor="gui"):
    """Reject the waiting proposal with the user's words."""
    words_id = _require_words(store, words_id)
    proposal = _resolve_proposed(store, version_id)
    at = now_iso()
    with _write(store):
        store.conn.execute(
            "UPDATE blueprint_versions SET status='rejected', "
            "rejected_at=?, rejected_words_id=? WHERE version_id=?",
            (at, words_id, proposal["version_id"]),
        )
        row = _version_row(store, proposal["version_id"])
    return _public_version_row(row)


def add_step_hint(store, rec_id, step_key, *, actor):
    """Note that a (new) record belongs on a step without changing the
    approved blueprint. A duplicate hint is returned unchanged."""
    info = record_info(store, rec_id)
    if info is None:
        raise _err("BLUEPRINT_UNKNOWN_RECORD", f"unknown record {rec_id}")
    if info["kind"] not in LINKABLE_KINDS:
        raise _invalid(f"{rec_id} is a {info['kind']}; hints are for linkable records")
    known_steps = set()
    for row in (current_approved(store), current_proposal(store)):
        if row:
            known_steps.update(_step_map(_load_version(store, row)))
    if step_key not in known_steps:
        raise _err(
            "BLUEPRINT_STEP_NOT_FOUND",
            f"no step {step_key} in the current blueprint",
            exit_code=3,
        )
    with _write(store):
        try:
            store.conn.execute(
                "INSERT INTO blueprint_step_hints(rec_id, step_key, created_by, "
                "created_at) VALUES(?,?,?,?)",
                (rec_id, step_key, _text(actor) or "agent", now_iso()),
            )
        except sqlite3.IntegrityError:
            pass
        row = store.conn.execute(
            "SELECT * FROM blueprint_step_hints WHERE rec_id=? AND step_key=?",
            (rec_id, step_key),
        ).fetchone()
    return (
        {**dict(row), "hintId": row["hint_id"], "hint_id": row["hint_id"]}
        if row
        else None
    )


def _step_title(store, step_key):
    for row in (current_approved(store), current_proposal(store)):
        if row:
            step = _step_map(_load_version(store, row)).get(step_key)
            if step:
                return step["title"]
    return ""


def add_comment(store, *, target_kind, target_key, body, words_id, version_id=None):
    """Store a user's comment on a step or a record of the current blueprint."""
    if target_kind not in ("step", "record"):
        raise _invalid("a blueprint comment target is a step or a record")
    if not _text(body):
        raise _invalid("a blueprint comment needs a body")
    words_id = _require_words(store, words_id)
    if target_kind == "step":
        if not _step_title(store, target_key):
            raise _err(
                "BLUEPRINT_STEP_NOT_FOUND",
                f"no step {target_key} in the current blueprint",
                exit_code=3,
            )
    else:
        info = record_info(store, target_key)
        if info is None:
            raise _err("BLUEPRINT_UNKNOWN_RECORD", f"unknown record {target_key}")
        if info["kind"] not in LINKABLE_KINDS:
            raise _invalid(
                f"{target_key} is a {info['kind']}; comments are for linkable records"
            )
    if version_id is None:
        for row in (current_approved(store), current_proposal(store)):
            if row:
                version_id = row["version_id"]
                break
    with _write(store):
        cur = store.conn.execute(
            "INSERT INTO blueprint_comments(version_id, target_kind, target_key, "
            "words_id, body, created_at) VALUES(?,?,?,?,?,?)",
            (version_id, target_kind, target_key, words_id, _text(body), now_iso()),
        )
        row = store.conn.execute(
            "SELECT * FROM blueprint_comments WHERE comment_id=?", (cur.lastrowid,)
        ).fetchone()
    return _public_comment(store, dict(row)) if row else None


def _public_comment(store, row):
    version_label = None
    if row.get("version_id"):
        vrow = _version_row(store, row["version_id"])
        if vrow:
            version_label = (
                vrow.get("approved_version")
                if vrow.get("approved_version") is not None
                else vrow.get("seq")
            )
    if row.get("target_kind") == "step":
        title = _step_title(store, row.get("target_key"))
    else:
        info = (
            record_info(store, row.get("target_key")) if row.get("target_key") else None
        )
        title = info["title"] if info else ""
    return {
        "commentId": row.get("comment_id"),
        "comment_id": row.get("comment_id"),
        "versionId": row.get("version_id"),
        "version_id": row.get("version_id"),
        "version": version_label,
        "targetKind": row.get("target_kind"),
        "target_kind": row.get("target_kind"),
        "targetKey": row.get("target_key"),
        "target_key": row.get("target_key"),
        "targetTitle": title,
        "body": row.get("body"),
        "wordsId": row.get("words_id"),
        "words_id": row.get("words_id"),
        "at": row.get("created_at"),
        "createdAt": row.get("created_at"),
        "created_at": row.get("created_at"),
    }


def blueprint_comments_since(store, since_words_id=0):
    """Blueprint comments whose words_id is after `since_words_id`, in order."""
    if not _has_table(store, "blueprint_comments"):
        return []
    rows = store.conn.execute(
        "SELECT * FROM blueprint_comments WHERE words_id>? "
        "ORDER BY words_id, comment_id",
        (int(since_words_id or 0),),
    ).fetchall()
    return [_public_comment(store, dict(r)) for r in rows]


# --------------------------------------------------------------------------
# Computed step state (§2.1) and staleness (§2.2)
# --------------------------------------------------------------------------


def _step_records_of(step):
    records = []
    for rec in step.get("records") or []:
        if isinstance(rec, str):
            records.append({"id": rec, "rec_id": rec, "role": "settles", "note": ""})
        elif isinstance(rec, dict):
            rid = _text(_first(rec, "id", "rec_id"))
            records.append(
                {
                    "id": rid,
                    "rec_id": rid,
                    "role": _text(rec.get("role")) or "settles",
                    "note": _text(rec.get("note")),
                }
            )
    return records


def _info_for(store, rec_id, record_states):
    info = None
    if isinstance(record_states, dict):
        info = record_states.get(rec_id)
    elif isinstance(record_states, (list, tuple)):
        for item in record_states:
            if isinstance(item, dict) and (
                item.get("id") == rec_id or item.get("rec_id") == rec_id
            ):
                info = item
                break
            if isinstance(item, str) and item == rec_id:
                info = {"id": rec_id, "rec_id": rec_id}
                break
    if info is None and store is not None:
        info = record_info(store, rec_id)
    return info or {
        "id": rec_id,
        "rec_id": rec_id,
        "kind": None,
        "status": None,
        "state": None,
    }


def _is_migrated_choice(info):
    if info.get("choice_migrated") is True:
        return True
    return False


def _converting_decisions(store, question_id):
    """The live Decisions that took over a converted Question."""
    if not _has_table(store, "links") or not _has_table(store, "method_decisions"):
        return []
    return [
        r[0]
        for r in store.conn.execute(
            "SELECT l.src FROM links l JOIN method_decisions d ON d.rec_id=l.src "
            "WHERE l.dst=? AND l.rel='supersedes' AND l.removed_at IS NULL "
            "AND d.status IN ('open','decided','review') ORDER BY l.src",
            (question_id,),
        )
    ]


def compute_step_state(store, step_dict, record_states):
    """(primary_state, all_states, open_risks) for one step.

    `record_states` is a mapping rec_id -> info dict (or a list of such
    dicts); missing entries are fetched from the store. `open_risks` is a
    list of rec_ids linked with role risk that are open or realized.
    """
    records = _step_records_of(step_dict)
    infos = {r["rec_id"]: _info_for(store, r["rec_id"], record_states) for r in records}
    # A Question that became a Decision no longer settles the step itself: the
    # Decision that replaced it does, so the step follows that Decision.
    followed = []
    for rec in records:
        info = infos[rec["rec_id"]]
        if (
            store is not None
            and info.get("kind") == "question"
            and (info.get("status") or info.get("state")) == "converted"
        ):
            successors = _converting_decisions(store, rec["rec_id"])
            if successors:
                for dec_id in successors:
                    infos[dec_id] = _info_for(store, dec_id, record_states)
                    followed.append({**rec, "id": dec_id, "rec_id": dec_id})
                continue
        followed.append(rec)
    records = followed
    disagreement = _text(step_dict.get("disagreement"))
    not_needed = _text(
        _first(step_dict, "not_needed_because", "not_needed_reason", "notNeededBecause")
    )
    document = step_dict.get("document")
    doc_id = _text(
        (document or {}).get("doc_id") if isinstance(document, dict) else ""
    ) or _text(step_dict.get("doc_id"))

    def kind_of(rec):
        return infos.get(rec["rec_id"], {}).get("kind")

    def status_of(rec):
        info = infos.get(rec["rec_id"], {})
        return info.get("status") or info.get("state")

    flags = {}
    flags["in_conflict"] = bool(disagreement)

    def is_reopened_decision(rec):
        if kind_of(rec) != "decision":
            return False
        info = infos.get(rec["rec_id"], {})
        return status_of(rec) == "open" and bool(info.get("reopened"))

    flags["under_review"] = any(
        rec["role"] in ("settles", "constrains", "open")
        and kind_of(rec) == "decision"
        and (status_of(rec) == "review" or is_reopened_decision(rec))
        for rec in records
    )

    def is_open_carrier(rec):
        if rec["role"] not in ("open", "settles"):
            return False
        if kind_of(rec) in ("decision", "question") and status_of(rec) == "open":
            return not is_reopened_decision(rec)
        return kind_of(rec) == "ruling" and status_of(rec) == "proposed"

    flags["open"] = any(is_open_carrier(r) for r in records)

    def is_unconfirmed_settler(rec):
        if (
            rec["role"] not in ("settles", "open")
            or kind_of(rec) != "decision"
            or status_of(rec) != "decided"
        ):
            return False
        info = infos[rec["rec_id"]]
        return info.get("decided_by") == "agent-default" or _is_migrated_choice(info)

    flags["settled_unconfirmed"] = any(is_unconfirmed_settler(r) for r in records)

    def is_confirmed_settler(rec):
        if rec["role"] not in ("settles", "open"):
            return False
        info = infos[rec["rec_id"]]
        if kind_of(rec) == "ruling" and status_of(rec) == "in-force":
            return True
        if kind_of(rec) == "decision" and status_of(rec) == "decided":
            return info.get(
                "decided_by"
            ) != "agent-default" and not _is_migrated_choice(info)
        if kind_of(rec) == "question" and status_of(rec) in (
            "answered",
            "converted",
            "dropped",
        ):
            return True
        return False

    flags["settled"] = bool(not_needed) or any(is_confirmed_settler(r) for r in records)
    now_states = [name for name in STATE_PRECEDENCE[:5] if flags[name]]
    if not now_states:
        now_states = ["only_in_document" if doc_id else "missing"]
    open_risks = [
        r["rec_id"]
        for r in records
        if r["role"] == "risk"
        and kind_of(r) == "risk"
        and status_of(r) in ("open", "realized")
    ]
    if _text(step_dict.get("scope")) == "later":
        return "postponed", ["postponed", *now_states], open_risks
    return now_states[0], now_states, open_risks


def _linked_ids(linked_records):
    ids = []
    for item in linked_records or []:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict):
            rid = _text(_first(item, "id", "rec_id"))
            if rid:
                ids.append(rid)
    return ids


def _first_link_approved_version(store, version_row, step_key, rec_id):
    """The first approved version of the unbroken run of approved versions,
    ending at `version_row`, that linked `rec_id` on `step_key`; None when the
    latest approved version at or before it does not link it. A record that
    was unlinked and linked again starts a new run, so changes made while it
    was unlinked do not mark the step. New links compare record changes from
    that version's approval, not from the step text's older confirmation."""
    if (
        not step_key
        or not _has_table(store, "blueprint_versions")
        or not _has_table(store, "blueprint_step_records")
    ):
        return None
    version_row = version_row or {}
    conditions = [
        "v.status='approved'",
        "r.step_key=?",
        "r.rec_id=?",
    ]
    params = [step_key, rec_id]
    upper = version_row.get("approved_version")
    if upper is not None:
        conditions.append("v.approved_version<=?")
        params.append(int(upper))
    elif version_row.get("seq") is not None:
        conditions.append("v.seq<=?")
        params.append(int(version_row["seq"]))
    # Every approved version up to `version_row`, newest first, with whether
    # it links the record; the run is the leading stretch that does.
    where = [c for c in conditions if not c.startswith(("r.step_key", "r.rec_id"))]
    where_params = params[2:]
    rows = store.conn.execute(
        "SELECT v.version_id, v.approved_at, v.approved_event_seq, EXISTS("
        "SELECT 1 FROM blueprint_step_records r WHERE r.version_id=v.version_id "
        "AND r.step_key=? AND r.rec_id=?) AS linked FROM blueprint_versions v "
        "WHERE " + " AND ".join(where) + " "
        "ORDER BY v.approved_version DESC, v.seq DESC",
        (step_key, rec_id, *where_params),
    ).fetchall()
    first = None
    for row in rows:
        if not row["linked"]:
            break
        first = row
    return (
        {
            "approved_at": first["approved_at"],
            "approved_event_seq": first["approved_event_seq"],
        }
        if first
        else None
    )


def compute_step_staleness(store, version_row, step_dict, linked_records):
    """(stale, stale_reasons, superseded) for one step of one version."""
    reasons = []
    superseded = []
    if store is None or not _has_table(store, "record_events"):
        return False, reasons, superseded
    version_row = version_row or {}
    watermark_at = (
        step_dict.get("text_confirmed_at")
        or version_row.get("approved_at")
        or version_row.get("created_at")
    )
    watermark_seq = step_dict.get("text_confirmed_event_seq")
    if watermark_seq is None:
        watermark_seq = version_row.get("approved_event_seq")
    if watermark_seq is not None:
        watermark_seq = int(watermark_seq)
    step_key = _text(step_dict.get("step_key") or step_dict.get("key"))
    rec_ids = _linked_ids(linked_records)
    if not rec_ids and step_dict.get("records"):
        rec_ids = [r["rec_id"] for r in _step_records_of(step_dict)]
    for rec_id in rec_ids:
        record_at = watermark_at
        record_seq = watermark_seq
        link_row = _first_link_approved_version(
            store, version_row, step_key, rec_id
        )
        if link_row:
            link_at = link_row.get("approved_at")
            link_seq = link_row.get("approved_event_seq")
            if link_seq is not None:
                link_seq = int(link_seq)
                if record_seq is None or link_seq >= record_seq:
                    record_seq = link_seq
                    record_at = link_at or record_at
            elif link_at and (not record_at or link_at > record_at):
                record_at = link_at
        if record_at or record_seq is not None:
            placeholders = ",".join("?" for _ in STALE_ACTIONS)
            if record_seq is not None:
                event_rows = store.conn.execute(
                    f"SELECT action, at FROM record_events WHERE rec_id=? "
                    f"AND action IN ({placeholders}) AND seq>? ORDER BY seq",
                    (rec_id, *STALE_ACTIONS, record_seq),
                ).fetchall()
            else:
                event_rows = store.conn.execute(
                    f"SELECT action, at FROM record_events WHERE rec_id=? "
                    f"AND action IN ({placeholders}) AND at>? ORDER BY at, seq",
                    (rec_id, *STALE_ACTIONS, record_at),
                ).fetchall()
            for row in event_rows:
                reasons.append(
                    {
                        "recordId": rec_id,
                        "change": row["action"],
                        "at": row["at"],
                        "summary": f"{rec_id} {row['action']} at {row['at']}",
                    }
                )
            if _has_table(store, "ruling_texts"):
                for row in store.conn.execute(
                    "SELECT text_id, seq, action, decided_at, decided_words "
                    "FROM ruling_texts WHERE rec_id=? AND status='approved' "
                    "ORDER BY decided_at, seq",
                    (rec_id,),
                ):
                    decided_at = row["decided_at"]
                    decided_words = row["decided_words"]
                    if record_seq is not None:
                        ev = None
                        if decided_words is not None:
                            ev = store.conn.execute(
                                "SELECT seq FROM record_events WHERE rec_id=? "
                                "AND action IN ('approve','amend','retire') "
                                "AND words_id=? ORDER BY seq DESC LIMIT 1",
                                (rec_id, decided_words),
                            ).fetchone()
                        if ev is not None:
                            newer = int(ev["seq"]) > int(record_seq)
                        else:
                            newer = bool(
                                record_at
                                and decided_at
                                and decided_at > record_at
                            )
                    else:
                        newer = bool(
                            record_at
                            and decided_at
                            and decided_at > record_at
                        )
                    if newer:
                        reasons.append(
                            {
                                "recordId": rec_id,
                                "change": row["action"],
                                "at": decided_at,
                                "summary": (
                                    f"{rec_id} ruling text {row['action']} "
                                    f"approved at {decided_at}"
                                ),
                            }
                        )
        by = []
        if _has_table(store, "links"):
            by = [
                r[0]
                for r in store.conn.execute(
                    "SELECT src FROM links WHERE rel='supersedes' AND dst=? "
                    "AND removed_at IS NULL ORDER BY src",
                    (rec_id,),
                )
            ]
        info = record_info(store, rec_id)
        if by or (info and info.get("status") == "superseded"):
            superseded.append({"recordId": rec_id, "supersededBy": by})
    reasons.sort(
        key=lambda r: (
            r.get("at") or "",
            r.get("recordId") or "",
            r.get("change") or "",
        )
    )
    return bool(reasons), reasons, superseded

# --------------------------------------------------------------------------
# Payload (§4), historical versions, diffs
# --------------------------------------------------------------------------


def _comments_by_target(store):
    by_step, by_record = {}, {}
    if _has_table(store, "blueprint_comments"):
        for row in store.conn.execute(
            "SELECT * FROM blueprint_comments ORDER BY comment_id"
        ):
            pub = _public_comment(store, dict(row))
            target = by_step if row["target_kind"] == "step" else by_record
            target.setdefault(row["target_key"], []).append(pub)
    return by_step, by_record


def _hints_by_step(store):
    by_step = {}
    if _has_table(store, "blueprint_step_hints"):
        for row in store.conn.execute(
            "SELECT * FROM blueprint_step_hints ORDER BY hint_id"
        ):
            by_step.setdefault(row["step_key"], []).append(dict(row))
    return by_step


def _step_history(store, step_key):
    history = []
    if not _has_blueprint(store):
        return history
    for row in store.conn.execute(
        "SELECT v.version_id, v.seq, v.approved_version, v.status, "
        "v.approved_at, v.created_at FROM blueprint_versions v "
        "JOIN blueprint_steps s ON s.version_id=v.version_id "
        "WHERE s.step_key=? ORDER BY v.seq",
        (step_key,),
    ):
        step_row = store.conn.execute(
            "SELECT title, summary FROM blueprint_steps "
            "WHERE version_id=? AND step_key=?",
            (row["version_id"], step_key),
        ).fetchone()
        history.append(
            {
                "version": row["approved_version"],
                "versionId": row["version_id"],
                "seq": row["seq"],
                "status": row["status"],
                "approvedAt": row["approved_at"],
                "createdAt": row["created_at"],
                "title": step_row["title"] if step_row else "",
                "summary": step_row["summary"] if step_row else "",
            }
        )
    return history


def _decision_card_safe(store, context, rec_id):
    if context is not None:
        try:
            from expnote.research import methodology_views as mv

            return mv.decision_card(store, context, rec_id)
        except Exception:  # noqa: BLE001 - fall back to the plain decision view
            pass
    try:
        return ms.decision(store, rec_id)
    except Exception:  # noqa: BLE001
        return {"id": rec_id}


def _computed_steps(store, loaded, cache, context=None, include_decision_cards=False):
    if not loaded:
        return []
    version_row = loaded.get("row") or {}
    comments_by_step, _ = _comments_by_target(store)
    hints_by_step = _hints_by_step(store)
    titles = {t["rec_id"]: t["short_title"] for t in loaded.get("record_titles", [])}
    out = []
    for step in loaded["steps"]:
        linked = _step_records_of(step)
        primary, all_states, risk_ids = compute_step_state(store, step, cache)
        stale, stale_reasons, superseded = compute_step_staleness(
            store, version_row, step, linked
        )
        records_out = []
        for rec in linked:
            info = record_info(store, rec["rec_id"], cache) or {}
            entry = {
                "id": rec["rec_id"],
                "rec_id": rec["rec_id"],
                "kind": info.get("kind"),
                "title": info.get("title") or "",
                "shortTitle": titles.get(rec["rec_id"], ""),
                "status": info.get("status"),
                "state": info.get("state"),
                "role": rec["role"],
                "note": rec.get("note") or "",
                "decidedBy": info.get("decided_by"),
                "choiceMigrated": bool(info.get("choice_migrated")),
                "reopened": bool(info.get("reopened")),
            }
            if (
                include_decision_cards
                and info.get("kind") == "decision"
                and info.get("status") in ("open", "review")
            ):
                entry["decision"] = _decision_card_safe(store, context, rec["rec_id"])
            records_out.append(entry)
        linked_ids = {r["rec_id"] for r in linked}
        new_records = []
        for hint in hints_by_step.get(step["step_key"], []):
            if hint["rec_id"] in linked_ids:
                continue
            info = record_info(store, hint["rec_id"], cache)
            if not info or not info.get("live"):
                continue
            new_records.append(
                {
                    "id": hint["rec_id"],
                    "kind": info.get("kind"),
                    "title": info.get("title") or "",
                    "status": info.get("status") or info.get("state"),
                }
            )
        risks_out = []
        for rec in linked:
            if rec["role"] != "risk":
                continue
            info = record_info(store, rec["rec_id"], cache) or {}
            if info.get("kind") != "risk":
                continue
            if (info.get("status") or info.get("state")) in ("open", "realized"):
                risks_out.append(
                    {
                        "id": rec["rec_id"],
                        "kind": "risk",
                        "title": info.get("title") or "",
                        "status": info.get("status") or info.get("state"),
                    }
                )
        doc = step.get("document")
        out.append(
            {
                "key": step["step_key"],
                "stepKey": step["step_key"],
                "step_key": step["step_key"],
                "title": step["title"],
                "shortLabel": step.get("short_label") or "",
                "summary": step["summary"],
                "formula": step.get("formula") or "",
                "phase": step["phase_key"],
                "phaseKey": step["phase_key"],
                "part": step["part_key"],
                "partKey": step["part_key"],
                "position": step["position"],
                "scope": step["scope"],
                "extends": step.get("extends"),
                "appliesAlsoTo": list(step.get("also_phases") or []),
                "alsoPhases": list(step.get("also_phases") or []),
                "state": primary,
                "states": all_states,
                "symbol": STATE_SYMBOLS.get(primary, ""),
                "disagreement": step.get("disagreement") or "",
                "notNeededBecause": step.get("not_needed_because") or "",
                "document": (
                    {
                        "docId": doc.get("doc_id"),
                        "doc_id": doc.get("doc_id"),
                        "version": doc.get("version"),
                        "versionSeq": doc.get("version"),
                        "section": doc.get("section") or "",
                    }
                    if doc
                    else None
                ),
                "records": records_out,
                "risks": risks_out,
                "riskIds": risk_ids,
                "stale": stale,
                "staleReasons": stale_reasons,
                "superseded": superseded,
                "newRecords": new_records,
                "comments": comments_by_step.get(step["step_key"], []),
                "history": _step_history(store, step["step_key"]),
                "textConfirmedAt": (
                    step.get("text_confirmed_at")
                    or version_row.get("approved_at")
                ),
            }
        )
    return out


def _generated_line(computed_steps):
    now_steps = [s for s in computed_steps if s["scope"] == "now"]

    def count(state):
        return sum(1 for s in now_steps if s["state"] == state)

    return {
        "scope": "now",
        "total": len(now_steps),
        "settled": count("settled"),
        "notConfirmed": count("settled_unconfirmed"),
        "open": count("open"),
        "underReview": count("under_review"),
        "inConflict": count("in_conflict"),
        "onlyInDocument": count("only_in_document"),
        "missing": count("missing"),
        "postponedLater": sum(1 for s in computed_steps if s["scope"] == "later"),
    }


def _grid(loaded, computed_steps):
    if not loaded:
        return {"phases": [], "parts": [], "cells": []}
    phases = [p["phase_key"] for p in loaded["phases"]]
    parts = [p["part_key"] for p in loaded["parts"]]
    cells = []
    for part in parts:
        for phase in phases:
            in_cell = [
                s for s in computed_steps if s["part"] == part and s["phase"] == phase
            ]
            same_as = []
            for step in loaded["steps"]:
                if (
                    step["part_key"] == part
                    and phase in (step.get("also_phases") or [])
                    and step["phase_key"] not in same_as
                ):
                    same_as.append(step["phase_key"])
            same_as.sort(key=lambda k: (phases.index(k) if k in phases else 9999, k))
            cells.append(
                {
                    "partKey": part,
                    "part_key": part,
                    "phaseKey": phase,
                    "phase_key": phase,
                    "stepKeys": [s["key"] for s in in_cell],
                    "states": [s["state"] for s in in_cell],
                    "sameAs": same_as,
                    "carriedOver": [
                        item
                        for item in _carried_over(loaded, computed_steps, phase)
                        if item["partKey"] == part
                    ],
                }
            )
    return {"phases": phases, "parts": parts, "cells": cells}


def _carried_over(loaded, computed_steps, phase):
    """The `now` steps of earlier or later phases that also apply in `phase`,
    each with its own computed state, in the order of their own phases."""
    by_key = {s["key"]: s for s in computed_steps}
    phase_pos = {p["phase_key"]: p["position"] for p in loaded["phases"]}
    out = []
    for step in loaded["steps"]:
        if step["scope"] != "now" or phase not in (step.get("also_phases") or []):
            continue
        computed = by_key.get(step["step_key"])
        if computed is None:
            continue
        out.append(
            {
                "stepKey": step["step_key"],
                "partKey": step["part_key"],
                "fromPhase": step["phase_key"],
                "state": computed["state"],
                "states": list(computed["states"]),
                "_order": (
                    phase_pos.get(step["phase_key"], 9999),
                    step["position"],
                    step["step_key"],
                ),
            }
        )
    out.sort(key=lambda item: item["_order"])
    for item in out:
        del item["_order"]
    return out


def _flow(loaded, computed_steps):
    """The flow view as data: phases in order, each with its own `now` steps
    grouped by part (parts in the blueprint's order, steps in position order),
    the steps carried over from other phases, and its settled/total counts;
    then the `later` steps with the step each extends. The table is the same
    steps cut by part and phase. Built from the steps alone."""
    if not loaded:
        return {"phases": [], "later": [], "laterOnlyParts": []}
    by_key = {s["key"]: s for s in computed_steps}
    parts = loaded["parts"]
    phases = []
    for phase in loaded["phases"]:
        own = sorted(
            (
                s
                for s in loaded["steps"]
                if s["scope"] == "now" and s["phase_key"] == phase["phase_key"]
            ),
            key=lambda s: (s["position"], s["step_key"]),
        )
        groups = []
        for part in parts:
            keys = [s["step_key"] for s in own if s["part_key"] == part["part_key"]]
            if keys:
                groups.append(
                    {
                        "partKey": part["part_key"],
                        "title": part["title"],
                        "stepKeys": keys,
                    }
                )
        phases.append(
            {
                "phaseKey": phase["phase_key"],
                "title": phase["title"],
                "position": phase["position"],
                "total": len(own),
                "settled": sum(
                    1 for s in own if by_key[s["step_key"]]["state"] == "settled"
                ),
                "parts": groups,
                "carriedOver": _carried_over(
                    loaded, computed_steps, phase["phase_key"]
                ),
            }
        )
    now_parts = {s["part_key"] for s in loaded["steps"] if s["scope"] == "now"}
    later_parts = {s["part_key"] for s in loaded["steps"] if s["scope"] == "later"}
    later = [
        {
            "stepKey": s["step_key"],
            "partKey": s["part_key"],
            "extends": s.get("extends"),
            "state": by_key[s["step_key"]]["state"],
        }
        for s in sorted(
            (s for s in loaded["steps"] if s["scope"] == "later"),
            key=lambda s: (
                {p["phase_key"]: p["position"] for p in loaded["phases"]}.get(
                    s["phase_key"], 9999
                ),
                s["position"],
                s["step_key"],
            ),
        )
    ]
    return {
        "phases": phases,
        "later": later,
        "laterOnlyParts": [
            p["part_key"]
            for p in parts
            if p["part_key"] in later_parts and p["part_key"] not in now_parts
        ],
    }


def _ordered_step_keys(keys, step_by_key):
    return sorted(
        set(keys),
        key=lambda k: (
            (step_by_key.get(k, {}).get("position", 9999), k)
            if k in step_by_key
            else (9999, k)
        ),
    )


def _all_records(store, loaded, cache):
    groups = {name: [] for name in GROUP_ORDER}
    _, comments_by_record = _comments_by_target(store)
    if loaded:
        step_by_key = _step_map(loaded)
        linked_now = {}
        linked_later = {}
        for step in loaded["steps"]:
            bucket = linked_now if step["scope"] == "now" else linked_later
            for rec in _step_records_of(step):
                bucket.setdefault(rec["rec_id"], []).append(step["step_key"])
        explicit = {g["rec_id"]: g for g in loaded.get("record_groups", [])}
        titles = {
            t["rec_id"]: t["short_title"] for t in loaded.get("record_titles", [])
        }
    else:
        linked_now, linked_later, explicit, titles, step_by_key = {}, {}, {}, {}, {}
    for rec_id in sorted(cache):
        info = cache[rec_id]
        if not info or info.get("kind") not in LINKABLE_KINDS:
            continue
        titles_for = titles.get(rec_id, "")
        short = (
            titles_for
            or (
                explicit.get(rec_id, {}).get("short_title")
                if rec_id in explicit
                else ""
            )
            or info.get("title")
            or ""
        )
        entry = {
            "id": rec_id,
            "rec_id": rec_id,
            "kind": info.get("kind"),
            "title": info.get("title") or "",
            "shortTitle": short or "",
            "status": info.get("status") or info.get("state"),
            "state": info.get("state"),
            "stepKeys": [],
            "stepLabels": [],
            "reason": "",
            "group": "not_placed",
            "comments": comments_by_record.get(rec_id, []),
        }
        if info.get("terminal"):
            entry["group"] = "closed"
            groups["closed"].append(entry)
            continue
        if not info.get("live"):
            continue
        if rec_id in linked_now:
            keys = []
            for k in (
                *_ordered_step_keys(linked_now[rec_id], step_by_key),
                *_ordered_step_keys(linked_later.get(rec_id, []), step_by_key),
            ):
                if k not in keys:
                    keys.append(k)
            entry["group"] = "now"
            entry["stepKeys"] = keys
            entry["stepLabels"] = [
                step_by_key[k]["title"] for k in keys if k in step_by_key
            ]
            groups["now"].append(entry)
        elif rec_id in linked_later:
            keys = _ordered_step_keys(linked_later[rec_id], step_by_key)
            entry["group"] = "later"
            entry["stepKeys"] = keys
            entry["stepLabels"] = [
                step_by_key[k]["title"] for k in keys if k in step_by_key
            ]
            groups["later"].append(entry)
        elif rec_id in explicit:
            g = explicit[rec_id]
            entry["group"] = g["group_key"]
            entry["reason"] = g.get("reason") or ""
            if g.get("short_title"):
                entry["shortTitle"] = g["short_title"]
            groups[g["group_key"]].append(entry)
        else:
            groups["not_placed"].append(entry)
    counts = {name: len(groups[name]) for name in GROUP_ORDER}
    counts["totalLive"] = sum(counts[n] for n in GROUP_ORDER if n != "closed")
    counts["total"] = sum(counts[n] for n in GROUP_ORDER)
    return {"order": list(GROUP_ORDER), "groups": groups, "counts": counts}


def _proposal_payload(store, proposal_row, current_row):
    if not proposal_row:
        return None
    loaded = _load_version(store, proposal_row)
    diff = diff_versions(
        store,
        current_row.get("approved_version") if current_row else "baseline",
        "proposal",
    )
    return {
        "versionId": proposal_row["version_id"],
        "version_id": proposal_row["version_id"],
        "revision": proposal_row.get("seq"),
        "seq": proposal_row.get("seq"),
        "proposedAt": proposal_row.get("created_at"),
        "createdAt": proposal_row.get("created_at"),
        "proposedBy": proposal_row.get("author") or "",
        "author": proposal_row.get("author") or "",
        "reason": proposal_row.get("reason") or "",
        "basedOnVersion": proposal_row.get("based_on_version"),
        "phases": loaded["phases"],
        "parts": loaded["parts"],
        "steps": loaded["steps"],
        "recordGroups": loaded["record_groups"],
        "record_groups": loaded["record_groups"],
        "recordTitles": loaded["record_titles"],
        "record_titles": loaded["record_titles"],
        "diff": diff,
    }


def _payload_for(
    store, shown_row, current_row, proposal_row, context, include_decision_cards
):
    cache = _all_record_infos(store) if _has_table(store, "records") else {}
    loaded = _load_version(store, shown_row) if shown_row else None
    computed = (
        _computed_steps(store, loaded, cache, context, include_decision_cards)
        if loaded
        else []
    )
    versions = list_versions(store)
    default_diff = None
    if len(versions) >= 2:
        default_diff = diff_versions(
            store, versions[1]["version"], versions[0]["version"]
        )
    payload = {
        "exists": bool(current_row or proposal_row or shown_row),
        "shown": {
            "currentVersion": current_row.get("approved_version")
            if current_row
            else None,
            "current_version": current_row.get("approved_version")
            if current_row
            else None,
            "proposalRevision": proposal_row.get("seq") if proposal_row else None,
            "proposal_revision": proposal_row.get("seq") if proposal_row else None,
            "shownVersion": shown_row.get("approved_version")
            if shown_row and shown_row.get("approved_version") is not None
            else None,
            "shownVersionId": shown_row.get("version_id") if shown_row else None,
        },
        "current": _version_summary(store, current_row) if current_row else None,
        "proposal": _proposal_payload(store, proposal_row, current_row),
        "versions": versions,
        "defaultDiff": default_diff,
        "generatedLine": _generated_line(computed),
        "grid": _grid(loaded, computed),
        "flow": _flow(loaded, computed),
        "attention": [
            s["key"]
            for s in computed
            if s["state"] in ("open", "in_conflict", "missing")
        ],
        "steps": computed,
        "allRecords": _all_records(store, loaded, cache),
        "phases": loaded["phases"] if loaded else [],
        "parts": loaded["parts"] if loaded else [],
        "emptyCommand": None,
    }
    if not payload["exists"]:
        payload["emptyCommand"] = (
            "expnote methodology blueprint propose <file> --agent <model> --apply"
        )
        payload["emptyHint"] = (
            "No blueprint yet. An agent proposes one from a YAML file; "
            "you approve it before it becomes current."
        )
    else:
        payload["emptyHint"] = None
    return payload


def build_blueprint_payload(store, context=None, *, include_decision_cards=False):
    """The full §4 payload. The shown version is the current approved one,
    or the waiting proposal when nothing is approved yet."""
    if not _has_blueprint(store):
        return _empty_payload()
    approved = current_approved(store)
    proposal = current_proposal(store)
    shown = approved or proposal
    return _payload_for(
        store, shown, approved, proposal, context, include_decision_cards
    )


def _empty_payload():
    return {
        "exists": False,
        "shown": {
            "currentVersion": None,
            "current_version": None,
            "proposalRevision": None,
            "proposal_revision": None,
            "shownVersion": None,
            "shownVersionId": None,
        },
        "current": None,
        "proposal": None,
        "versions": [],
        "defaultDiff": None,
        "generatedLine": {
            "scope": "now",
            "total": 0,
            "settled": 0,
            "notConfirmed": 0,
            "open": 0,
            "underReview": 0,
            "inConflict": 0,
            "onlyInDocument": 0,
            "missing": 0,
            "postponedLater": 0,
        },
        "grid": {"phases": [], "parts": [], "cells": []},
        "flow": {"phases": [], "later": [], "laterOnlyParts": []},
        "attention": [],
        "steps": [],
        "allRecords": {
            "order": list(GROUP_ORDER),
            "groups": {n: [] for n in GROUP_ORDER},
            "counts": {**{n: 0 for n in GROUP_ORDER}, "totalLive": 0, "total": 0},
        },
        "phases": [],
        "parts": [],
        "emptyCommand": (
            "expnote methodology blueprint propose <file> --agent <model> --apply"
        ),
        "emptyHint": (
            "No blueprint yet. An agent proposes one from a YAML file; "
            "you approve it before it becomes current."
        ),
    }


def build_historical_version(store, approved_version):
    """The immutable snapshot of one approved version, with its exact text."""
    row = (
        _resolve_version(store, approved_version, public=True)
        if _has_blueprint(store)
        else None
    )
    if row is None or row.get("status") != "approved":
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no approved blueprint version {approved_version!r}",
            exit_code=3,
        )
    payload = _payload_for(store, row, row, None, None, False)
    payload["version"] = row.get("approved_version")
    payload["versionId"] = row.get("version_id")
    loaded = _load_version(store, row)
    payload["recordGroups"] = loaded["record_groups"]
    payload["recordTitles"] = loaded["record_titles"]
    return payload


def _ref_label(row, ref):
    if row is None:
        return None
    return {
        "version": row.get("approved_version"),
        "versionId": row.get("version_id"),
        "seq": row.get("seq"),
        "status": row.get("status"),
        "ref": ref,
    }


def _diff_step_view(step, computed_by_key):
    if step is None:
        return None
    comp = computed_by_key.get(step["step_key"], {})
    return {
        "key": step["step_key"],
        "stepKey": step["step_key"],
        "phase": step["phase_key"],
        "part": step["part_key"],
        "position": step["position"],
        "scope": step["scope"],
        "title": step["title"],
        "shortLabel": step.get("short_label") or "",
        "summary": step["summary"],
        "document": step.get("document"),
        "also_phases": list(step.get("also_phases") or []),
        "records": [
            {"id": r["rec_id"], "role": r["role"], "note": r.get("note") or ""}
            for r in _step_records_of(step)
        ],
        "state": comp.get("state"),
    }


def _document_key(step):
    doc = step.get("document")
    if isinstance(doc, dict):
        return (
            doc.get("doc_id") or None,
            doc.get("version"),
            doc.get("section") or "",
        )
    return (
        step.get("doc_id") or None,
        step.get("doc_version_seq"),
        step.get("doc_section") or "",
    )


def _group_view(group):
    if group is None:
        return None
    return {
        "id": group.get("rec_id") or group.get("id"),
        "rec_id": group.get("rec_id") or group.get("id"),
        "group": group.get("group_key") or group.get("group"),
        "group_key": group.get("group_key") or group.get("group"),
        "short_title": group.get("short_title") or "",
        "reason": group.get("reason") or "",
    }


def _group_changes(from_loaded, to_loaded):
    from_groups = (
        {g["rec_id"]: g for g in (from_loaded.get("record_groups") or [])}
        if from_loaded
        else {}
    )
    to_groups = (
        {g["rec_id"]: g for g in (to_loaded.get("record_groups") or [])}
        if to_loaded
        else {}
    )
    out = []
    for rec_id in sorted(set(from_groups) | set(to_groups)):
        before = from_groups.get(rec_id)
        after = to_groups.get(rec_id)
        if before is None:
            out.append(
                {
                    "recordId": rec_id,
                    "rec_id": rec_id,
                    "change": "added",
                    "added": True,
                    "removed": False,
                    "changed": False,
                    "fields": [],
                    "from": None,
                    "to": _group_view(after),
                }
            )
        elif after is None:
            out.append(
                {
                    "recordId": rec_id,
                    "rec_id": rec_id,
                    "change": "removed",
                    "added": False,
                    "removed": True,
                    "changed": False,
                    "fields": [],
                    "from": _group_view(before),
                    "to": None,
                }
            )
        else:
            fields = [
                name
                for name in ("group_key", "short_title", "reason")
                if (before.get(name) or "") != (after.get(name) or "")
            ]
            if fields:
                out.append(
                    {
                        "recordId": rec_id,
                        "rec_id": rec_id,
                        "change": "changed",
                        "added": False,
                        "removed": False,
                        "changed": True,
                        "fields": fields,
                        "from": _group_view(before),
                        "to": _group_view(after),
                    }
                )
    return out


def _title_changes(from_loaded, to_loaded):
    from_titles = (
        {t["rec_id"]: t for t in (from_loaded.get("record_titles") or [])}
        if from_loaded
        else {}
    )
    to_titles = (
        {t["rec_id"]: t for t in (to_loaded.get("record_titles") or [])}
        if to_loaded
        else {}
    )
    out = []
    for rec_id in sorted(set(from_titles) | set(to_titles)):
        before = from_titles.get(rec_id)
        after = to_titles.get(rec_id)
        before_title = (before or {}).get("short_title") or ""
        after_title = (after or {}).get("short_title") or ""
        if before is None and after is not None:
            out.append(
                {
                    "recordId": rec_id,
                    "rec_id": rec_id,
                    "change": "added",
                    "from": None,
                    "to": after_title,
                }
            )
        elif after is None and before is not None:
            out.append(
                {
                    "recordId": rec_id,
                    "rec_id": rec_id,
                    "change": "removed",
                    "from": before_title,
                    "to": None,
                }
            )
        elif before_title != after_title:
            out.append(
                {
                    "recordId": rec_id,
                    "rec_id": rec_id,
                    "change": "changed",
                    "from": before_title,
                    "to": after_title,
                }
            )
    return out


def _snapshot_payload(raw, kind):
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    if kind == "ruling":
        if "state" not in payload or "set_key" not in payload:
            return None
    elif kind == "decision":
        if (
            "status" not in payload
            or "title" not in payload
            or "question" not in payload
        ):
            return None
    elif kind == "question":
        if "status" not in payload or "text" not in payload:
            return None
    elif kind == "risk":
        if "status" not in payload or "statement" not in payload:
            return None
    else:
        return None
    return payload


_STATE_ACTIONS = {
    "decision": {
        "create", "answer", "keep", "change", "default", "flag",
        "reopen", "supersede", "withdraw", "restore",
    },
    "ruling": {"create", "approve", "reject", "restore"},
    "question": {"create", "answer", "reopen", "drop", "convert", "restore"},
    "risk": {"create", "realize", "retire", "reopen", "restore"},
}


def _record_snapshot_at(store, rec_id, kind, cutoff_seq, cutoff_at):
    actions = _STATE_ACTIONS.get(kind, set())
    if cutoff_seq is not None:
        rows = store.conn.execute(
            "SELECT action, before, after FROM record_events WHERE rec_id=? "
            "AND seq<=? ORDER BY seq DESC",
            (rec_id, int(cutoff_seq)),
        ).fetchall()
    else:
        rows = store.conn.execute(
            "SELECT action, before, after FROM record_events WHERE rec_id=? "
            "AND at<=? ORDER BY seq DESC",
            (rec_id, cutoff_at),
        ).fetchall()
    for row in rows:
        snap = _snapshot_payload(row["after"], kind)
        if snap is not None:
            return snap
        if row["action"] in actions:
            break
    if cutoff_seq is not None:
        later = store.conn.execute(
            "SELECT action, before, after FROM record_events WHERE rec_id=? "
            "AND seq>? ORDER BY seq ASC",
            (rec_id, int(cutoff_seq)),
        ).fetchall()
    else:
        later = store.conn.execute(
            "SELECT action, before, after FROM record_events WHERE rec_id=? "
            "AND at>? ORDER BY seq ASC",
            (rec_id, cutoff_at),
        ).fetchall()
    for row in later:
        snap = _snapshot_payload(row["before"], kind)
        if snap is not None:
            return snap
        if row["action"] in actions:
            break
    return None


def _historical_choice_migrated(store, rec_id, status, cutoff_seq, cutoff_at):
    if status not in ("decided", "review"):
        return False
    if cutoff_seq is not None:
        event = store.conn.execute(
            "SELECT words_id FROM record_events WHERE rec_id=? AND seq<=? "
            "AND action IN ('answer','keep','change','default') "
            "ORDER BY seq DESC LIMIT 1",
            (rec_id, int(cutoff_seq)),
        ).fetchone()
    else:
        event = store.conn.execute(
            "SELECT words_id FROM record_events WHERE rec_id=? AND at<=? "
            "AND action IN ('answer','keep','change','default') "
            "ORDER BY seq DESC LIMIT 1",
            (rec_id, cutoff_at),
        ).fetchone()
    if event is not None:
        if event["words_id"] is None:
            return False
        words = store.conn.execute(
            "SELECT kind FROM user_words WHERE words_id=?", (event["words_id"],)
        ).fetchone()
        return bool(words and words[0] == "migrated")
    if _has_table(store, "decision_answers"):
        answer = store.conn.execute(
            "SELECT words_id FROM decision_answers WHERE rec_id=? "
            "AND outcome IN ('decided','kept','changed') "
            "AND words_id IS NOT NULL ORDER BY answer_id DESC LIMIT 1",
            (rec_id,),
        ).fetchone()
        if answer and answer[0]:
            words = store.conn.execute(
                "SELECT kind FROM user_words WHERE words_id=?", (answer[0],)
            ).fetchone()
            return bool(words and words[0] == "migrated")
    return False


def _historical_reopened(store, rec_id, status, cutoff_seq, cutoff_at):
    if status != "open":
        return False
    transitions = (
        "create",
        "answer",
        "keep",
        "change",
        "default",
        "reopen",
        "flag",
        "withdraw",
        "supersede",
    )
    marks = ",".join("?" for _ in transitions)
    if cutoff_seq is not None:
        events = store.conn.execute(
            f"SELECT action, after FROM record_events WHERE rec_id=? AND seq<=? "
            f"AND action IN ({marks}) ORDER BY seq DESC",
            (rec_id, int(cutoff_seq), *transitions),
        ).fetchall()
    else:
        events = store.conn.execute(
            f"SELECT action, after FROM record_events WHERE rec_id=? AND at<=? "
            f"AND action IN ({marks}) ORDER BY seq DESC",
            (rec_id, cutoff_at, *transitions),
        ).fetchall()
    for row in events:
        snap = _snapshot_payload(row["after"], "decision")
        if snap is None or snap.get("status") != "open":
            continue
        return row["action"] == "reopen"
    return False


def _record_infos_at(store, version_row, live_cache):
    cutoff_seq = version_row.get("approved_event_seq")
    cutoff_at = version_row.get("approved_at")
    if cutoff_seq is None and cutoff_at is None:
        return live_cache
    out = {}
    for rec_id, info in live_cache.items():
        kind = info.get("kind")
        if kind not in LINKABLE_KINDS:
            out[rec_id] = info
            continue
        snapshot = _record_snapshot_at(
            store, rec_id, kind, cutoff_seq, cutoff_at
        )
        if snapshot is None:
            out[rec_id] = dict(info)
            continue
        updated = dict(info)
        if kind == "ruling":
            state = snapshot.get("state")
            updated["state"] = state
            updated["status"] = state
            updated["title"] = snapshot.get("title") or updated.get("title") or ""
        elif kind == "decision":
            status = snapshot.get("status")
            updated["status"] = status
            updated["decided_by"] = snapshot.get("decided_by")
            updated["chosen"] = snapshot.get("chosen")
            updated["title"] = snapshot.get("title") or updated.get("title") or ""
            updated["choice_migrated"] = _historical_choice_migrated(
                store, rec_id, status, cutoff_seq, cutoff_at
            )
            updated["reopened"] = _historical_reopened(
                store, rec_id, status, cutoff_seq, cutoff_at
            )
        elif kind == "question":
            status = snapshot.get("status")
            updated["status"] = status
            updated["state"] = status
            updated["title"] = snapshot.get("text") or updated.get("title") or ""
        elif kind == "risk":
            status = snapshot.get("status")
            updated["status"] = status
            updated["state"] = status
            updated["title"] = (
                snapshot.get("statement") or updated.get("title") or ""
            )
        status = updated.get("status") or updated.get("state")
        updated["live"] = status in LIVE_STATES.get(kind, ())
        updated["terminal"] = status in TERMINAL_STATES.get(kind, ())
        out[rec_id] = updated
    return out


def _resolve_diff_ref(store, ref):
    if ref is None:
        return None
    if isinstance(ref, dict):
        row = _resolve_version(store, ref, public=False)
        if row is None:
            raise _err(
                "BLUEPRINT_VERSION_NOT_FOUND",
                f"no blueprint version {ref!r}",
                exit_code=3,
            )
        return row
    parsed = parse_public_version_ref(ref)
    if parsed is None or parsed == "baseline":
        return None
    if parsed == "proposal":
        row = current_proposal(store)
        if row is None:
            raise _err(
                "BLUEPRINT_NO_PROPOSAL",
                "no blueprint proposal is waiting",
                exit_code=2,
            )
        return row
    row = _resolve_version(store, parsed, public=True)
    if row is None:
        raise _err(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"no blueprint version {ref!r}",
            exit_code=3,
        )
    return row


def _order_moved(staying, from_map, to_map):
    """Find the steps outside the longest shared ordering in one phase."""
    def ordered(step_map):
        return sorted(
            staying,
            key=lambda k: (
                step_map[k]["position"],
                0 if step_map[k]["scope"] == "now" else 1,
                k,
            ),
        )

    from_order = ordered(from_map)
    to_order = ordered(to_map)
    to_rank = {k: index for index, k in enumerate(to_order)}
    sequence = [to_rank[k] for k in from_order]
    lengths = [1] * len(sequence)
    previous = [-1] * len(sequence)
    for index in range(len(sequence)):
        for earlier in range(index):
            if (
                sequence[earlier] < sequence[index]
                and lengths[earlier] + 1 > lengths[index]
            ):
                lengths[index] = lengths[earlier] + 1
                previous[index] = earlier
    best = 0
    for index in range(1, len(sequence)):
        if lengths[index] > lengths[best]:
            best = index
    kept = set()
    while best != -1:
        kept.add(from_order[best])
        best = previous[best]
    return staying - kept


def diff_versions(store, from_ref=None, to_ref=None):
    """Step-by-step diff between two versions (approved int, 'current',
    'proposal', or 'baseline' for the empty version). Defaults:
    previous approved -> current approved (or baseline -> proposal)."""
    empty = {
        "added": 0,
        "removed": 0,
        "moved": 0,
        "reworded": 0,
        "stateChanged": 0,
        "recordsChanged": 0,
        "documentChanged": 0,
        "recordGroupsChanged": 0,
        "recordTitlesChanged": 0,
        "fieldsChanged": 0,
        "unchangedCount": 0,
        "recordGroupChanges": [],
        "recordTitleChanges": [],
        "changes": [],
        "from": None,
        "to": None,
    }
    if not _has_blueprint(store):
        return empty
    approved = current_approved(store)
    proposal = current_proposal(store)
    to_row = (
        approved or proposal
        if to_ref is None
        else _resolve_diff_ref(store, to_ref)
    )
    if from_ref is None:
        if (
            to_row is not None
            and to_row.get("status") == "approved"
            and approved is not None
        ):
            prev = store.conn.execute(
                "SELECT * FROM blueprint_versions WHERE approved_version<? "
                "ORDER BY approved_version DESC LIMIT 1",
                (to_row.get("approved_version") or 0,),
            ).fetchone()
            from_row = dict(prev) if prev else None
        elif to_row is not None and to_row.get("status") == "proposed":
            from_row = approved
        else:
            from_row = None
    else:
        from_row = _resolve_diff_ref(store, from_ref)
    from_loaded = _load_version(store, from_row) if from_row else None
    to_loaded = _load_version(store, to_row) if to_row else None
    live_cache = _all_record_infos(store) if _has_table(store, "records") else {}

    def side_cache(row):
        if row is None:
            return live_cache
        if (
            row.get("status") == "approved"
            or row.get("approved_at") is not None
            or row.get("approved_event_seq") is not None
        ):
            return _record_infos_at(store, row, live_cache)
        return live_cache

    from_map = _step_map(from_loaded)
    to_map = _step_map(to_loaded)
    from_computed = (
        {
            s["key"]: s
            for s in _computed_steps(store, from_loaded, side_cache(from_row))
        }
        if from_loaded
        else {}
    )
    to_computed = (
        {
            s["key"]: s
            for s in _computed_steps(store, to_loaded, side_cache(to_row))
        }
        if to_loaded
        else {}
    )
    changes = []
    counts = {
        "added": 0,
        "removed": 0,
        "moved": 0,
        "reworded": 0,
        "stateChanged": 0,
        "recordsChanged": 0,
        "documentChanged": 0,
        "fieldsChanged": 0,
    }
    unchanged = 0
    ordered_to = [s["step_key"] for s in (to_loaded["steps"] if to_loaded else [])]
    ordered_from = [
        s["step_key"] for s in (from_loaded["steps"] if from_loaded else [])
    ]
    # Compute the common order once per phase. Steps moved to another
    # part or scope already count as moved and cannot displace siblings.
    staying = {}
    for key in from_map.keys() & to_map.keys():
        old, new = from_map[key], to_map[key]
        fields = ("phase_key", "part_key", "scope", "extends")
        if all(old.get(k) == new.get(k) for k in fields):
            staying.setdefault((old["phase_key"], old["scope"]), set()).add(key)
    reordered = set()
    for keys in staying.values():
        reordered.update(_order_moved(keys, from_map, to_map))
    for key in ordered_to:
        to_step = to_map[key]
        from_step = from_map.get(key)
        if from_step is None:
            counts["added"] += 1
            changes.append(
                {
                    "stepKey": key,
                    "key": key,
                    "change": "added",
                    "added": True,
                    "removed": False,
                    "moved": False,
                    "reworded": False,
                    "stateChanged": False,
                    "recordsChanged": False,
                    "documentChanged": False,
                    "fieldsChanged": False,
                    "from": None,
                    "to": _diff_step_view(to_step, to_computed),
                }
            )
            continue
        moved = (
            from_step["phase_key"],
            from_step["part_key"],
            from_step["scope"],
            from_step.get("extends"),
        ) != (
            to_step["phase_key"],
            to_step["part_key"],
            to_step["scope"],
            to_step.get("extends"),
        ) or key in reordered
        reworded = (
            _text_fields(from_step) != _text_fields(to_step)
            or (from_step.get("short_label") or "")
            != (to_step.get("short_label") or "")
            or (from_step.get("also_phases") or [])
            != (to_step.get("also_phases") or [])
        )
        document_changed = _document_key(from_step) != _document_key(to_step)
        state_changed = from_computed.get(key, {}).get("state") != to_computed.get(
            key, {}
        ).get("state")
        from_recs = {
            r["rec_id"]: (r["role"], r.get("note") or "")
            for r in _step_records_of(from_step)
        }
        to_recs = {
            r["rec_id"]: (r["role"], r.get("note") or "")
            for r in _step_records_of(to_step)
        }
        records_changed = from_recs != to_recs
        fields_changed = reworded or document_changed or records_changed
        if moved:
            counts["moved"] += 1
        if reworded:
            counts["reworded"] += 1
        if state_changed:
            counts["stateChanged"] += 1
        if records_changed:
            counts["recordsChanged"] += 1
        if document_changed:
            counts["documentChanged"] += 1
        if fields_changed:
            counts["fieldsChanged"] += 1
        if not (moved or fields_changed or state_changed):
            unchanged += 1
            continue
        if moved and not (fields_changed or state_changed):
            kind = "moved"
        elif reworded and not (
            moved or document_changed or records_changed or state_changed
        ):
            kind = "reworded"
        else:
            kind = "changed"
        changes.append(
            {
                "stepKey": key,
                "key": key,
                "change": kind,
                "added": False,
                "removed": False,
                "moved": moved,
                "reworded": reworded,
                "stateChanged": state_changed,
                "recordsChanged": records_changed,
                "documentChanged": document_changed,
                "fieldsChanged": fields_changed,
                "from": _diff_step_view(from_step, from_computed),
                "to": _diff_step_view(to_step, to_computed),
            }
        )
    for key in ordered_from:
        if key in to_map:
            continue
        counts["removed"] += 1
        changes.append(
            {
                "stepKey": key,
                "key": key,
                "change": "removed",
                "added": False,
                "removed": True,
                "moved": False,
                "reworded": False,
                "stateChanged": False,
                "recordsChanged": False,
                "documentChanged": False,
                "fieldsChanged": False,
                "from": _diff_step_view(from_map[key], from_computed),
                "to": None,
            }
        )
    group_changes = _group_changes(from_loaded, to_loaded)
    title_changes = _title_changes(from_loaded, to_loaded)
    return {
        **empty,
        **counts,
        "recordGroupsChanged": len(group_changes),
        "recordTitlesChanged": len(title_changes),
        "recordGroupChanges": group_changes,
        "recordTitleChanges": title_changes,
        "unchangedCount": unchanged,
        "changes": changes,
        "from": _ref_label(from_row, from_ref),
        "to": _ref_label(to_row, to_ref),
        "fromVersion": from_row.get("approved_version") if from_row else None,
        "toVersion": to_row.get("approved_version") if to_row else None,
    }


def _generated_sentence(line):
    parts = []
    if line.get("settled"):
        parts.append(f"{line['settled']} settled")
    if line.get("notConfirmed"):
        parts.append(f"{line['notConfirmed']} not confirmed")
    if line.get("open"):
        parts.append(f"{line['open']} open")
    if line.get("underReview"):
        parts.append(f"{line['underReview']} under review")
    if line.get("inConflict"):
        parts.append(f"{line['inConflict']} in conflict")
    if line.get("onlyInDocument"):
        parts.append(f"{line['onlyInDocument']} only in a document")
    if line.get("missing"):
        parts.append(f"{line['missing']} missing")
    detail = ", ".join(parts) if parts else "nothing settled yet"
    return (
        f"Version to build first: {line.get('settled', 0)} of "
        f"{line.get('total', 0)} steps settled ({detail})."
    )


def _step_line(step, origin=None):
    symbol = STATE_SYMBOLS.get(step.get("state"), "?")
    ids = " ".join(r.get("id") or "" for r in step.get("records") or [])
    risk_ids = " ".join(
        ("! " + r.get("id")) if r.get("id") else "" for r in (step.get("risks") or [])
    )
    bits = [b for b in [ids, risk_ids] if b]
    tail = (" " + " ".join(bits)) if bits else ""
    stale_note = " (text may be out of date)" if step.get("stale") else ""
    if origin is not None:
        return (
            f"{symbol} {_inline(step.get('title'))} (from {origin}){tail}{stale_note}"
        )
    return (
        f"{symbol} {_inline(step.get('title'))} — "
        f"{_inline(step.get('summary'))}{tail}{stale_note}"
    )


def render_blueprint_markdown(payload):
    """Compact deterministic Markdown outline from a blueprint payload."""
    if not isinstance(payload, dict) or not payload.get("exists"):
        hint = (
            (payload or {}).get("emptyCommand") if isinstance(payload, dict) else None
        )
        lines = ["# Blueprint", "", "No approved blueprint yet."]
        if hint:
            lines += ["", f"An agent creates one with: `{hint}`"]
        return "\n".join(lines) + "\n"
    lines = ["# Blueprint", ""]
    current = payload.get("current") or {}
    if current.get("version") is not None:
        lines.append(
            (
                f"Version {current.get('version')} — "
                f"{current.get('approvedAt') or ''} — "
                f"{_inline(current.get('reason'))}"
            ).rstrip(" —")
        )
        lines.append("")
    lines.append(_generated_sentence(payload.get("generatedLine") or {}))
    lines.append("")
    steps = payload.get("steps") or []
    step_by_key = {s.get("key"): s for s in steps}
    flow = payload.get("flow") or {}
    flow_phases = flow.get("phases") or []
    phases = payload.get("phases") or []
    phase_keys = (payload.get("grid") or {}).get("phases") or [
        p.get("key") or p.get("phase_key") for p in phases
    ]
    phase_titles = {
        p.get("phase_key") or p.get("key"): p.get("title") or "" for p in phases
    }
    part_titles = {
        (p.get("part_key") or p.get("key")): p.get("title") or ""
        for p in (payload.get("parts") or [])
    }
    grid = payload.get("grid") or {}
    later_only = set(flow.get("laterOnlyParts") or [])
    part_keys = [
        k
        for k in (
            grid.get("parts")
            or [p.get("key") or p.get("part_key") for p in (payload.get("parts") or [])]
        )
        if k not in later_only
    ]
    if phase_keys:
        # Grid: parts x phases with state symbols; "→" marks a step carried
        # over from another phase, shown with its own state.
        lines.append("## Where we are")
        lines.append("")
        header = (
            "| Part | "
            + " | ".join(
                _inline(str(phase_titles.get(k) or k)).replace("|", "\\|")
                for k in phase_keys
            )
            + " |"
        )
        lines.append(header)
        lines.append("|" + "---|" * (len(phase_keys) + 1))
        cells = {
            (c.get("partKey"), c.get("phaseKey")): c for c in (grid.get("cells") or [])
        }
        for part in part_keys:
            row_cells = []
            for phase in phase_keys:
                cell = cells.get((part, phase), {})
                symbols = [
                    STATE_SYMBOLS.get(step_by_key[k].get("state"), "?")
                    for k in cell.get("stepKeys") or []
                    if k in step_by_key and step_by_key[k].get("scope") != "later"
                ]
                symbols += [
                    "→" + STATE_SYMBOLS.get(c.get("state"), "?")
                    for c in cell.get("carriedOver") or []
                ]
                row_cells.append(" ".join(symbols) or "–")
            title = _inline(part_titles.get(part) or part or "").replace("|", "\\|")
            lines.append(f"| {title} | " + " | ".join(row_cells) + " |")
        if later_only:
            lines.append("")
            lines.append(
                "Only later steps, so no row: "
                + ", ".join(
                    _inline(part_titles.get(k) or k) for k in sorted(later_only)
                )
                + "."
            )
        lines.append("")
    lines.append("## Pipeline")
    lines.append("")
    for index, phase in enumerate(flow_phases, start=1):
        title = _inline(phase.get("title") or phase.get("phaseKey") or "")
        # A title that already starts with its number is not numbered twice.
        numbered = title if _NUMBER_LABEL.match(title) else f"{index} {title}"
        lines.append(
            f"### {numbered} ({phase.get('settled', 0)} of "
            f"{phase.get('total', 0)} settled)"
        )
        lines.append("")
        for group in phase.get("parts") or []:
            lines.append(f"**{_inline(group.get('title') or group.get('partKey'))}**")
            lines.append("")
            for key in group.get("stepKeys") or []:
                if key in step_by_key:
                    lines.append(f"- {_step_line(step_by_key[key])}")
            lines.append("")
        carried = phase.get("carriedOver") or []
        if carried:
            lines.append("**Carried over**")
            lines.append("")
            for item in carried:
                step = step_by_key.get(item.get("stepKey"))
                if step is None:
                    continue
                origin = _inline(
                    phase_titles.get(item.get("fromPhase")) or item.get("fromPhase")
                )
                lines.append(f"- → {_step_line(step, origin=origin)}")
            lines.append("")
    later_steps = [s for s in steps if s.get("scope") == "later"]
    if later_steps:
        lines.append("## Later")
        lines.append("")
        for step in later_steps:
            extends_step = step_by_key.get(step.get("extends")) or {}
            extends = (
                " (extends "
                f"{_inline(extends_step.get('title') or step.get('extends'))})"
                if step.get("extends")
                else ""
            )
            part = _inline(part_titles.get(step.get("part")) or step.get("part") or "")
            lines.append(f"- {part}: {_step_line(step)}{extends}")
        lines.append("")
    attention_keys = payload.get("attention") or [
        s.get("key")
        for s in steps
        if s.get("state") in ("open", "in_conflict", "missing")
    ]
    if attention_keys:
        by_key = {s.get("key"): s for s in steps}
        lines.append("## Needs attention")
        lines.append("")
        for key in attention_keys:
            step = by_key.get(key, {})
            lines.append(
                f"- {key}: {STATE_SYMBOLS.get(step.get('state'), '?')} "
                f"{_inline(step.get('title'))} "
                f"({STATE_WORDS.get(step.get('state'), step.get('state'))})"
            )
        lines.append("")
    all_records = payload.get("allRecords") or {}
    groups = all_records.get("groups") or {}
    if any(groups.values()):
        lines.append("## All records")
        lines.append("")
        for group in all_records.get("order") or GROUP_ORDER:
            entries = groups.get(group) or []
            if not entries:
                continue
            lines.append(f"### {GROUP_LABELS.get(group, group)} ({len(entries)})")
            lines.append("")
            for entry in entries:
                title = entry.get("shortTitle") or entry.get("title") or ""
                reason = entry.get("reason") or ""
                steps_note = ""
                if entry.get("stepKeys"):
                    steps_note = " [" + ", ".join(entry["stepKeys"]) + "]"
                lines.append(
                    f"- {entry.get('id')} {_inline(title)}{steps_note}"
                    + (f" — {_inline(reason)}" if reason else "")
                )
            lines.append("")
    proposal = payload.get("proposal")
    if proposal:
        lines.append("## Proposed version waiting")
        lines.append("")
        lines.append(
            f"Revision {proposal.get('seq')} by "
            f"{proposal.get('proposedBy') or ''}: "
            f"{_inline(proposal.get('reason'))}"
        )
        diff = proposal.get("diff") or {}
        if diff:
            lines.append(
                f"Diff: {diff.get('added', 0)} added, "
                f"{diff.get('removed', 0)} removed, "
                f"{diff.get('moved', 0)} moved, "
                f"{diff.get('reworded', 0)} reworded, "
                f"{diff.get('stateChanged', 0)} state changed, "
                f"{diff.get('recordsChanged', 0)} records changed."
            )
        lines.append("")
    lines.append(
        "Symbols: "
        + "  ".join(
            f"{STATE_SYMBOLS[k]} {STATE_WORDS[k]}"
            for k in (
                "settled",
                "settled_unconfirmed",
                "only_in_document",
                "open",
                "under_review",
                "in_conflict",
                "missing",
                "postponed",
            )
        )
    )
    lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def export_template_yaml(store, *, proposal=False, omitted=None):
    """A clean YAML proposal file for the current version (the waiting
    proposal when `proposal=True`), or an empty starter template."""
    row = current_proposal(store) if proposal else current_approved(store)
    if row is None and proposal:
        raise _err("BLUEPRINT_NO_PROPOSAL", "no proposal is waiting", exit_code=2)
    if row is None:
        return (
            "# Methodology Blueprint proposal (YAML or JSON).\n"
            "# An agent edits this file and proposes it; the user approves\n"
            "# it before it becomes the current blueprint.\n"
            'reason: "Initial method blueprint"\n'
            "phases:\n"
            "  - key: prepare\n"
            "    title: Preparation\n"
            "parts:\n"
            "  - key: data\n"
            "    title: Data\n"
            "steps:\n"
            "  - key: first-step\n"
            "    phase: prepare\n"
            "    part: data\n"
            "    title: First step\n"
            "    short_label: First step\n"
            "    summary: What this step does.\n"
            "    scope: now\n"
            "    records: []\n"
            "record_groups: []\n"
        )
    loaded = _load_version(store, row)
    cache = {}
    skipped = {}

    def include(rec_id, where):
        info = record_info(store, rec_id, cache) or {}
        kind = info.get("kind")
        if kind in LINKABLE_KINDS and not info["terminal"]:
            return True
        entry = skipped.setdefault(rec_id, {
            "id": rec_id, "kind": kind, "status": info.get("status") or "missing",
            "where": [],
        })
        entry["where"].append(where)
        return False

    data = {
        "reason": loaded.get("reason") or "",
        "phases": [
            {"key": p["phase_key"], "title": p["title"], "position": p["position"]}
            for p in loaded["phases"]
        ],
        "parts": [
            {"key": p["part_key"], "title": p["title"], "position": p["position"]}
            for p in loaded["parts"]
        ],
        "steps": [],
        "record_groups": [
            {
                "id": g["rec_id"],
                "group": g["group_key"],
                "short_title": g["short_title"],
                "reason": g["reason"],
            }
            for g in loaded["record_groups"]
            if include(g["rec_id"], f"group:{g['group_key']}")
        ],
        "record_titles": [
            {"id": t["rec_id"], "short_title": t["short_title"]}
            for t in loaded["record_titles"]
            if include(t["rec_id"], "record_titles")
        ],
    }
    for step in loaded["steps"]:
        doc = step.get("document")
        data["steps"].append(
            {
                "key": step["step_key"],
                "phase": step["phase_key"],
                "part": step["part_key"],
                "position": step["position"],
                "title": step["title"],
                "short_label": step.get("short_label") or "",
                "summary": step["summary"],
                "formula": step.get("formula") or "",
                "scope": step["scope"],
                "extends": step.get("extends"),
                "also_phases": list(step.get("also_phases") or []),
                "records": [
                    {"id": r["rec_id"], "role": r["role"], "note": r.get("note") or ""}
                    for r in step["records"]
                    if include(r["rec_id"], f"step:{step['step_key']}")
                ],
                "document": (
                    {
                        "doc_id": doc.get("doc_id"),
                        "version": doc.get("version"),
                        "section": doc.get("section") or "",
                    }
                    if doc
                    else None
                ),
                "disagreement": step.get("disagreement") or "",
                "not_needed_because": step.get("not_needed_because") or "",
                "text_still_right": False,
            }
        )
    if omitted is not None:
        omitted.extend(skipped[k] for k in sorted(skipped))
    import yaml

    return yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, default_flow_style=False
    )


def blueprint_warnings(store):
    """Non-blocking blueprint warnings for `turn check` (never findings).
    A project with no blueprint gets no warnings."""
    if not _has_blueprint(store):
        return []
    approved = current_approved(store)
    proposal = current_proposal(store)
    if not approved and not proposal:
        return []
    shown = approved or proposal
    payload = _payload_for(store, shown, approved, proposal, None, False)
    warnings = []
    stale_steps = [s for s in payload["steps"] if s.get("stale")]
    if stale_steps:
        items = []
        for step in stale_steps:
            for reason in step.get("staleReasons") or []:
                items.append({"stepKey": step.get("key"), **reason})
        warnings.append(
            {
                "code": "BLUEPRINT_STEP_TEXT_STALE",
                "message": "blueprint step text may be out of date: "
                + ", ".join(s.get("key") or "" for s in stale_steps),
                "remediation": (
                    "propose a new blueprint version with the changed text, "
                    "or with text_still_right for steps whose text is still right"
                ),
                "items": items,
            }
        )
    not_placed = (payload.get("allRecords") or {}).get("groups", {}).get(
        "not_placed"
    ) or []
    if not_placed:
        ids = [e.get("id") for e in not_placed]
        warnings.append(
            {
                "code": "BLUEPRINT_UNPLACED_RECORDS",
                "message": (
                    f"{len(ids)} live record(s) are not placed "
                    "in the blueprint: " + ", ".join(ids)
                ),
                "remediation": (
                    "propose a blueprint version that places them on "
                    "a step or in a record group"
                ),
                "items": ids,
            }
        )
    if proposal:
        warnings.append(
            {
                "code": "BLUEPRINT_PROPOSAL_WAITING",
                "message": (
                    f"blueprint proposal revision {proposal.get('seq')} "
                    "is waiting for the user"
                ),
                "remediation": (
                    "the user approves or rejects the waiting proposal "
                    "on the Blueprint page"
                ),
                "items": [proposal.get("version_id")],
            }
        )
    return warnings


__all__ = [
    "BLUEPRINT_TABLES",
    "GROUP_ORDER",
    "GROUP_LABELS",
    "LIVE_STATES",
    "TERMINAL_STATES",
    "STATE_SYMBOLS",
    "STATE_WORDS",
    "add_comment",
    "add_step_hint",
    "approve_blueprint",
    "blueprint_comments_since",
    "blueprint_warnings",
    "build_blueprint_payload",
    "build_historical_version",
    "compute_step_staleness",
    "compute_step_state",
    "current_approved",
    "current_proposal",
    "diff_versions",
    "edit_proposal",
    "export_template_yaml",
    "list_versions",
    "load_version",
    "parse_proposal_file",
    "propose_blueprint",
    "record_info",
    "reject_blueprint",
    "render_blueprint_markdown",
    "validate_proposal",
]

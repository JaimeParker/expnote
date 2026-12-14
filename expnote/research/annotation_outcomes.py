"""Per-annotation delivery outcomes for methodology batches (workflow v2, C).

Every delivery of an annotation appends one row to `annotation_outcomes`:

    annotation_outcomes(seq INTEGER PRIMARY KEY, annotation_id TEXT NOT NULL,
                        kind TEXT NOT NULL, note TEXT NOT NULL,
                        target_json TEXT NOT NULL, actor TEXT NOT NULL,
                        created_at TEXT NOT NULL)

`kind` is one of `OUTCOME_KINDS`:

    ack           the agent confirms it read the annotation (comment only)
    answered      the agent answered it in the reply thread
    revised       a new document version carries the change
    researched    a report, record or plan carries the research
    needs_review  the agent cannot do it; the note says why and the user
                  decides (never settles the annotation)
    linked        the result is linked to the target object (progress for a
                  question/research, fulfilment only for a comment: a bare
                  link is not an answer or a research result)

Agent delivery and user resolution are separate for a workflow-v2
annotation (an explicit `intent`, or one of a `perItem` batch): a fulfilling
outcome marks it `answered`, pending the user's confirmation -- it does
not settle it. Only the user settles it (or follows up, which requeues it);
an explicit agent confirmation may settle an already-delivered item on its
recorded outcome as the basis, still recorded `status_by` agent.
A legacy annotation (no explicit intent, legacy batch) keeps the old
behaviour: a fulfilling delivery or a `--status settled` reply settles it.

`target` is a dict with any of `docId`, `versionSeq`, `section`, `recordId`,
`planId` (keys in `TARGET_KEYS`), as applicable to the kind: a `revised`
outcome names the new version, a `researched`/`linked` outcome names the
report, record or plan.

An annotation's `intent` (comment, question, revision, research) says what
fulfils it (`FULFILLING`); the stored `intent` column may be NULL on rows
written before it existed, and `intent_of` derives it from the legacy
`ask` flag and `category` then. A batch whose publish request carries
`perItem: true` must be delivered with one outcome per annotation: a bulk
acknowledgement can no longer cover an undelivered item.

"""

from __future__ import annotations

import json

from expnote.db import now_iso
from expnote.research.errors import ResearchError

INTENTS = ("comment", "question", "revision", "research")
OUTCOME_KINDS = ("ack", "answered", "revised", "researched", "needs_review", "linked")
TARGET_KEYS = (
    "docId",
    "versionSeq",
    "section",
    "recordId",
    "planId",
    "requestAnnotationId",
    "batchId",
    "requestAddress",
)

# The outcome kinds that fulfil an intent. `answered` also records a plain
# reply in the thread of a revision/research annotation (progress, not
# fulfilment: fulfilling one needs its version or report). `linked` alone
# fulfils only a comment: it never satisfies a question (which needs an
# actual answer) or research (which needs the research result), and never
# a revision, which must name a new version.
FULFILLING = {
    "comment": ("ack", "answered", "linked"),
    "question": ("answered",),
    "revision": ("revised",),
    "research": ("researched",),
}


def _usage(code, message, remediation=None):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _get(row, key):
    if row is None:
        return None
    try:
        return row.get(key)  # dict
    except AttributeError:
        pass
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def intent_of(row):
    """An annotation row's intent: the stored `intent` when it names one,
    else derived from the legacy fields (an `ask` is a question, a `revise`
    category a revision, everything else a comment)."""
    intent = _get(row, "intent")
    if intent in INTENTS:
        return intent
    if _get(row, "ask"):
        return "question"
    if (_get(row, "category") or "read") == "revise":
        return "revision"
    return "comment"


def has_explicit_intent(row):
    """Whether the annotation row carries a stored workflow-v2 `intent`
    (as opposed to one derived from the legacy `ask`/`category`)."""
    return _get(row, "intent") in INTENTS


def is_workflow_v2(row, per_item=False):
    """Whether an annotation follows workflow-v2 delivery semantics: an
    explicit intent, or membership of a `perItem` batch. Its fulfilling
    outcomes are agent deliveries pending the user's confirmation
    (status `answered`), never agent settlements."""
    return bool(per_item) or has_explicit_intent(row)


def fulfilling_outcomes(outcomes, intent):
    """The outcomes in `outcomes` (as `outcome_view` dicts) whose kind
    fulfils `intent`."""
    kinds = FULFILLING.get(intent, ())
    return [
        o
        for o in outcomes or []
        if o.get("kind") in kinds
        and not (o.get("kind") == "linked" and o.get("actor") == "gui")
    ]


def check_kind(kind):
    """An outcome kind from `OUTCOME_KINDS` (OUTCOME_KIND_UNKNOWN otherwise)."""
    if kind not in OUTCOME_KINDS:
        raise _usage(
            "OUTCOME_KIND_UNKNOWN",
            f"an outcome kind is one of {', '.join(OUTCOME_KINDS)}, not {kind!r}",
            "ack (read), answered, revised (a new version), researched "
            "(a report, record or plan), needs_review or linked",
        )
    return kind


def check_target(value, kind=None):
    """An outcome target as a clean dict: only `TARGET_KEYS`, string ids and
    section non-empty, `versionSeq` a positive integer naming a version of
    `docId`. The kind's own requirement applies (`revised` names a version;
    `researched`/`linked` name a document, record or plan)."""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise _usage(
            "OUTCOME_TARGET_BAD",
            "an outcome target is {docId, versionSeq, section, recordId, planId}",
        )
    unknown = sorted(set(value) - set(TARGET_KEYS))
    if unknown:
        raise _usage(
            "OUTCOME_TARGET_BAD",
            f"an outcome target has {', '.join(TARGET_KEYS)}, not {unknown[0]!r}",
        )
    target = {}
    for key in TARGET_KEYS:
        if key == "versionSeq":
            continue
        raw = value.get(key)
        if raw is None or raw == "":
            continue
        if not isinstance(raw, str) or not raw.strip():
            raise _usage(
                "OUTCOME_TARGET_BAD", f"target[{key!r}] is a non-empty id or section"
            )
        target[key] = raw.strip()
    seq = value.get("versionSeq")
    if seq is not None:
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise _usage(
                "OUTCOME_TARGET_BAD",
                "target['versionSeq'] is a positive integer (a version number)",
            )
        if "docId" not in target:
            raise _usage(
                "OUTCOME_TARGET_BAD",
                "target['versionSeq'] names a version of target['docId'], "
                "which is missing",
            )
        target["versionSeq"] = seq
    if kind is not None:
        check_kind(kind)
        named = target.get("docId") or target.get("recordId") or target.get("planId")
        if kind == "revised" and not (target.get("docId") and target.get("versionSeq")):
            raise _usage(
                "OUTCOME_TARGET_REQUIRED",
                "a revised outcome names the new version: "
                "{docId, versionSeq} (section optional)",
                "deliver the new version, or record needs_review with the reason",
            )
        if kind in ("researched", "linked") and not named:
            raise _usage(
                "OUTCOME_TARGET_REQUIRED",
                f"a {kind} outcome names its result: a document version "
                "({docId, versionSeq}), a recordId or a planId",
                "name the report, record or plan, or record needs_review",
            )
        if (
            kind in ("researched", "linked")
            and target.get("docId")
            and not target.get("versionSeq")
        ):
            raise _usage(
                "OUTCOME_TARGET_REQUIRED",
                f"a {kind} outcome naming a document also names its versionSeq",
            )
    return target


def kind_for_intent(intent, delivery_kind):
    """The fulfilling outcome kind an intent takes from a delivery of
    `delivery_kind` (version, document, records or ack), or None when that
    delivery cannot fulfil it (a revision under records/ack)."""
    if delivery_kind in ("version", "document"):
        return {
            "comment": "answered",
            "question": "answered",
            "revision": "revised",
            "research": "researched",
        }.get(intent)
    if delivery_kind == "records":
        return {
            "comment": "answered",
            "question": "answered",
            "research": "researched",
        }.get(intent)
    if delivery_kind == "ack":
        return "ack" if intent == "comment" else None
    return None


# `linked` is never derived: naming a delivered version/record as the
# target of a bare link does not answer a question or carry research.


def outcomes_supported(store):
    """Whether the store has the `annotation_outcomes` table."""
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='annotation_outcomes'"
        ).fetchone()
        is not None
    )


def outcome_view(row):
    """One stored outcome as the payloads show it: {seq, kind, note, target,
    actor, createdAt}. A target that is not a JSON object reads as {}."""
    try:
        target = json.loads(_get(row, "target_json") or "{}")
    except (TypeError, ValueError):
        target = {}
    return {
        "seq": _get(row, "seq"),
        "kind": _get(row, "kind"),
        "note": _get(row, "note") or "",
        "target": target if isinstance(target, dict) else {},
        "actor": _get(row, "actor"),
        "createdAt": _get(row, "created_at"),
    }


def outcomes_by_annotation(store, annotation_ids, *, current_only=False):
    """{annotation_id: [outcome, ...]} for the ids asked, oldest first
    (each outcome as `outcome_view`). Every asked id is present, with an
    empty list when nothing was recorded; a store without the table reads
    as no outcomes anywhere."""
    out = {ident: [] for ident in annotation_ids}
    if not out or not outcomes_supported(store):
        return out
    marks = ",".join("?" for _ in out)
    # User revisions disambiguate replies and outcomes in the same second.
    # A terminal user confirmation still retains the delivered evidence.
    condition = ""
    if current_only:
        condition = (
            "AND (o.user_rev IS NULL OR o.user_rev=a.user_rev "
            "OR a.status IN ('settled', 'dismissed')) "
        )
    for row in store.conn.execute(
        "SELECT o.* FROM annotation_outcomes o JOIN annotations a "
        "ON a.id=o.annotation_id "
        f"WHERE o.annotation_id IN ({marks}) {condition}ORDER BY o.seq",
        tuple(out),
    ):
        out[_get(row, "annotation_id")].append(outcome_view(row))
    return out


def record_outcome(store, annotation_id, kind, *, note, target=None, actor):
    """Append one outcome for an annotation and return it as `outcome_view`.
    The caller owns the transaction (in `methodology_store` deliveries the
    outcome lands with the close and the settling, or not at all). The
    annotation must exist (ADDRESS_NOT_FOUND); `note` is the agent's own
    line and must be non-empty (USAGE_EMPTY_TEXT)."""
    kind = check_kind(kind)
    if not isinstance(note, str) or not note.strip():
        raise _usage(
            "USAGE_EMPTY_TEXT",
            "an outcome carries the agent's note: what was done, or why it "
            "cannot be done (needs_review)",
            "pass --note, or a note per outcome",
        )
    if not isinstance(actor, str) or not actor.strip():
        raise _usage("USAGE_BAD_ACTOR", "an outcome names its actor")
    target = check_target(target, kind)
    if (
        store.conn.execute(
            "SELECT 1 FROM annotations WHERE id=?", (annotation_id,)
        ).fetchone()
        is None
    ):
        raise ResearchError(
            "ADDRESS_NOT_FOUND", f"no annotation {annotation_id}", exit_code=3
        )
    cur = store.conn.execute(
        "INSERT INTO annotation_outcomes(annotation_id, kind, note, "
        "target_json, actor, created_at, user_rev) "
        "SELECT ?,?,?,?,?,?,user_rev FROM annotations WHERE id=?",
        (
            annotation_id,
            kind,
            note.strip(),
            json.dumps(target, ensure_ascii=False, sort_keys=True),
            actor.strip(),
            now_iso(),
            annotation_id,
        ),
    )
    return outcome_view(
        store.conn.execute(
            "SELECT * FROM annotation_outcomes WHERE seq=?", (cur.lastrowid,)
        ).fetchone()
    )


def record_outcomes(store, items, *, actor):
    """Append every outcome in `items` ({annotation_id|id, kind, note,
    target?}), validating all shapes first. Returns the recorded outcomes
    in input order."""
    prepared = []
    for item in items:
        if not isinstance(item, dict):
            raise _usage(
                "OUTCOME_BAD", "each outcome is {annotation, kind, note, target?}"
            )
        ident = (
            item.get("annotation_id")
            or item.get("annotation")
            or item.get("id")
            or item.get("addr")
            or item.get("address")
        )
        if not isinstance(ident, str) or not ident.strip():
            raise _usage(
                "OUTCOME_BAD", "each outcome names its annotation (id or address)"
            )
        kind = check_kind(item.get("kind"))
        check_target(item.get("target"), kind)
        if not isinstance(item.get("note"), str) or not item["note"].strip():
            raise _usage("USAGE_EMPTY_TEXT", f"the outcome for {ident} needs its note")
        prepared.append((ident.strip(), kind, item["note"], item.get("target")))
    return [
        record_outcome(store, ident, kind, note=note, target=target, actor=actor)
        for ident, kind, note, target in prepared
    ]

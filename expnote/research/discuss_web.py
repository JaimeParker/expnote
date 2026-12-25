"""Version-bound discussion HTTP handlers; GUI writes reuse CLI durability."""

import contextlib
import json
import re
import sqlite3
from functools import cache
from html import escape

from fastapi import APIRouter, Query, Request

from expnote.db import now_iso
from expnote.research import (
    agent_products,
    annotation_activity,
    attachments,
    discussions,
    doc_capabilities,
)
from expnote.research.annotation_store import (
    MIGRATIONS,
    SCHEMA_VERSION,
    AnnotationStore,
    anchor_sha,
    annotation_awaiting,
    awaiting_agents,
    check_version_choice,
    conflict,
    review_pending,
    revision_shas,
    user_editable,
    version_fact,
)
from expnote.research.discuss_cli import _write
from expnote.research.errors import ResearchError
from expnote.research.methodology_views import (
    EMPTY_QUEUE,
    agreement_item,
    decision_card,
    decision_shown,
    question_card,
    queue_counts,
    queue_items,
    raised_in_topic,
    requested_plans,
    risk_item,
    ruling_card,
)
from expnote.research.registry import open_project
from expnote.research.render import (
    TopicRenderer,
    locate_anchor,
    locate_anchor_in_html,
    render_discussion,
    section_headings,
)
from expnote.research.writeback import WriteContext


@contextlib.contextmanager
def _preview_store(project_id: str):
    """Open read-only; migrate legacy schema in memory without disk writes."""
    with AnnotationStore.open_for_preview(project_id) as source:
        version = int(source.meta_get("schema_version") or 1)
        if version >= SCHEMA_VERSION:
            yield source
            return
        with AnnotationStore.memory() as mem:
            source.conn.backup(mem.conn)
            mem.source_path = source.path
            while version < SCHEMA_VERSION:
                MIGRATIONS[version](mem)
                version = int(mem.meta_get("schema_version") or version + 1)
            yield mem


# Blueprint errors and user-words errors map to explicit HTTP statuses.
_BLUEPRINT_HTTP_EXIT = {
    "BLUEPRINT_VERSION_NOT_FOUND": 3,
    "BLUEPRINT_STEP_NOT_FOUND": 3,
    "BLUEPRINT_UNKNOWN_RECORD": 3,
    "BLUEPRINT_NO_PROPOSAL": 5,
    "BLUEPRINT_NOT_PROPOSED": 5,
    "BLUEPRINT_RECORD_CONFLICT": 5,
    "BLUEPRINT_DUPLICATE_STEP": 5,
    "BLUEPRINT_DUPLICATE_RECORD": 5,
    "PAGE_STALE": 5,
    "PAGE_SHOWN_REQUIRED": 2,
    "BLUEPRINT_INVALID": 2,
    "USER_WORDS_REQUIRED": 2,
}


def _http_error(error):
    """A copy of `error` whose exit code gives the intended HTTP status."""
    target = _BLUEPRINT_HTTP_EXIT.get(error.code)
    if target is None or error.exit_code == target:
        return error
    normalized = ResearchError(
        error.code,
        error.message,
        exit_code=target,
        remediation=error.remediation,
        retryable=error.retryable,
        details=error.details,
    )
    ui = getattr(error, "ui", None)
    if ui:
        normalized.ui = ui
    return normalized


def _fail(name, error):
    from expnote.research.web_routes import _failure

    return _failure(name, discussions.with_remediation(_http_error(error)))


def replies_by_annotation(store, annotation_ids=None):
    """Replies grouped by annotation id, from one query.

    `annotation` alone would scan the whole replies table per annotation;
    payloads built from many annotations load the group once instead.
    With `annotation_ids`, only those annotations' replies are read.
    """
    if annotation_ids is None:
        rows = store.rows("annotation_replies")
    else:
        ids = [ident for ident in dict.fromkeys(annotation_ids) if ident]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        rows = [
            dict(row)
            for row in store.conn.execute(
                f"SELECT * FROM annotation_replies WHERE annotation_id IN ({marks}) "
                "ORDER BY rowid",
                ids,
            )
        ]
    grouped: dict[str, list] = {}
    for reply in rows:
        grouped.setdefault(reply["annotation_id"], []).append(reply)
    return grouped


def annotation(store, row, replies=None):
    if replies is None:
        replies = [
            r
            for r in store.rows("annotation_replies")
            if r["annotation_id"] == row["id"]
        ]
    return {
        **agent_products.with_author(row),
        "ask": bool(row.get("ask")),
        "awaiting": annotation_awaiting(row, replies),
        "awaitingAgents": awaiting_agents(row, replies),
        "anchor": json.loads(row["anchor_json"]),
        "replies": [agent_products.with_author(r) for r in replies],
        "notSent": review_pending(row),
        "userEditable": user_editable(store, row, replies),
    }


def _page_annotation(store, row):
    """A just-written annotation as the page payloads show it."""
    from expnote.research.annotation_address import scope_for_doc
    from expnote.research.document_model import serialize_annotation

    return serialize_annotation(
        store, row, context_scope=scope_for_doc(row["doc_id"])
    )


def _selection_target(store, ident, doc, body, project_id):
    """What the page annotated: (the doc on that version, the anchor with its
    located `source`, the version number when the page named one). Any version
    the page lets the user annotate, an older one included."""
    from expnote.research.web_routes import _bad_value

    if (
        not isinstance(body.get("anchor"), dict)
        or not isinstance(body.get("body"), str)
        or not body["body"].strip()
    ):
        raise _bad_value("anchor and nonempty body required")
    sha = body.get("expectedSha256")
    version_seq = body.get("versionSeq")
    if version_seq is not None and type(version_seq) is not int:
        raise _bad_value("versionSeq must be an integer")
    selected = store._doc(ident, sha, allow_historical=True)
    if version_seq is not None:
        # The same text may be stored as several versions (A, then B, then A
        # again): the page names the one annotated.
        if sha not in revision_shas(
            store.conn, selected["doc_id"], version_seq
        ).values():
            raise conflict(f"{ident} has no version {version_seq} of this text")
        selected = {**selected, "current_version_seq": version_seq}
    anchor = _check_anchor(body["anchor"])
    anchor["source"] = discussions.source_locate(
        discussions.doc_text(store, selected["current_sha256"], project_id),
        {
            **anchor,
            "path": doc["file_key"],
            "versionSeq": selected["current_version_seq"],
            "sha256": selected["current_sha256"],
        },
    )
    return selected, anchor, version_seq


def _locate_drafts(store, ids, project_id):
    """Resolve the located `source` of the given legacy drafts, as publishing
    does (saved annotations got theirs when they were saved)."""
    for ident in ids:
        row = store.conn.execute(
            "SELECT * FROM annotations WHERE id=? AND visibility='draft'", (ident,)
        ).fetchone()
        if row is None:
            continue
        doc = store.get("discussion_docs", row["doc_id"])
        anchor = json.loads(row["anchor_json"])
        anchor["source"] = discussions.source_locate(
            discussions.doc_text(store, anchor_sha(store.conn, dict(row)), project_id),
            {
                **anchor,
                "path": doc["file_key"],
                "versionSeq": row["version_seq"],
                "sha256": row["version_sha256"],
            },
        )
        store.conn.execute(
            "UPDATE annotations SET anchor_json=? WHERE id=?",
            (json.dumps(anchor, ensure_ascii=False), ident),
        )


def annotation_payloads(store, rows):
    """`annotation` for many rows with their replies loaded in one query."""
    grouped = replies_by_annotation(store, [row["id"] for row in rows])
    return [annotation(store, row, grouped.get(row["id"], [])) for row in rows]


# The Overview document write actions (`overview-annotate`,
# `overview-record-version`, `overview-edit`) are open on adopted projects: an
# Overview annotation never joins a methodology round (R7).


def _overview_doc_kinds():
    from expnote.research.document_model import OVERVIEW_DOC_KINDS

    return OVERVIEW_DOC_KINDS


def _is_overview_annotation(store, ann):
    """True for an annotation whose document is an Overview doc (its topic
    is NULL); topic-scoped rows are never Overview rows."""
    if ann.get("topic_id") is None:
        return True
    if ann.get("doc_id"):
        try:
            doc = store.get("discussion_docs", ann["doc_id"])
        except ResearchError:
            return False
        return doc.get("doc_kind") in _overview_doc_kinds()
    return False


# The annotation writes the `annotate` switch of an Overview document gates
# (reading progress, `read`, stays open: it creates nothing).
_OVERVIEW_THREAD_WRITES = frozenset(
    {"reply", "status", "edit", "recall", "send-now", "delete"}
)


def _annotate_disabled(kind):
    return ResearchError(
        "ANNOTATE_DISABLED",
        f"annotating {kind} documents is switched off",
        exit_code=7,
        remediation="the user turns it on in Settings > Project > Documents "
        "(this project) or Settings > Personal > Defaults (all projects), or with "
        "`expnote project doc-caps set`",
    )


def _require_overview_annotate(store, ann):
    """Refuse a write on an Overview annotation while the document kind's
    `annotate` switch is off (ANNOTATE_DISABLED)."""
    if not ann.get("doc_id") or not _is_overview_annotation(store, ann):
        return
    try:
        kind = store.get("discussion_docs", ann["doc_id"]).get("doc_kind")
    except ResearchError:
        return
    if kind not in _overview_doc_kinds():
        return
    if not doc_capabilities.resolve(kind, store=store)["annotate"]:
        raise _annotate_disabled(kind)


def _refuse_overview_batch(doc):
    discussions.refuse_overview_doc(None, doc, action="review batches")


def _check_anchor(value):
    """The anchor a methodology page sends, checked before anything is stored
    (shared with the document model: here a `null` sectionPath reads as
    absent, a non-list is refused)."""
    from expnote.research.document_model import check_anchor

    return check_anchor(value, null_section_ok=True)


def pending_relays(store):
    """Relayed words still awaiting the user's review, by annotation id.

    Words a round was closed on are left out: a round close keeps its own card.
    """
    confirmed = {c["target"] for c in store.rows("user_confirmations")}
    closes = {
        (r["topic_id"], r["close_basis"])
        for r in store.rows("discussion_rounds")
        if r.get("close_basis")
    }
    return {
        a["id"]: a
        for a in store.rows("annotations")
        if a["origin"] == "relayed"
        and a["visibility"] == "published"
        and a["confirmation"] == "unconfirmed"
        and a["id"] not in confirmed
        and (a["topic_id"], a["id"]) not in closes
    }


def merged_relay(ruling, relays):
    """Id of the relayed words a queued ruling's card also stands for, or None.

    These are the ruling's basis when it is pending relayed words (see
    `pending_relays`) of the ruling's own topic. The card shows them as its
    quote, and reviewing the ruling settles them.
    """
    basis = ruling.get("basisId")
    ann = relays.get(basis) if basis else None
    if ann is None or ann["topic_id"] != ruling.get("topic"):
        return None
    return basis


def _methodology_numbers(context):
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as decisions:
        rows = decisions.rows() if decisions else []
    return {
        (r.get("scope", "research"), r["number"])
        for r in rows
        if r.get("domain") == "methodology"
    }


def queue_count(store, context, topic):
    """Cards in a topic's confirmation queue (what its confirm panel shows)."""
    return len(round_payload(store, context, topic)["unconfirmed"])


def pending_answers(store):
    """`dq:<id>` of relayed answers awaiting review, by the ruling made from them.

    The ruling's queue card stands for the answer (same quote); reviewing the
    ruling reviews the answer the same way.
    """
    return {
        r["ruling_target"]: f"dq:{r['id']}"
        for r in store.rows("user_decisions")
        if r["status"] == "answered"
        and r["answered_by"] == "relayed"
        and r["answer_review"] == "unreviewed"
        and r["ruling_target"]
    }


def review_queue(store, published, rulings, decision_views, topic, flags):
    """The cards of a topic's "Confirm what was recorded as your words" panel.

    Only items flagged as needing the user's review (`review_flags`) that are
    in force and not yet settled: rulings, relayed words (or the round close
    resting on them) and relayed decision answers. A queued ruling's card also
    stands for the relayed words and the relayed answer it rests on, which then
    get no card of their own.
    """
    confirmed = {c["target"] for c in store.rows("user_confirmations")}
    relays = pending_relays(store)
    answers = pending_answers(store)
    cards = [
        dict(a, target=a["id"], queueKind="relayed-words", quote=a["body"])
        for a in published
        if a["origin"] == "relayed"
        and a["confirmation"] == "unconfirmed"
        and a["id"] not in confirmed
        and a["id"] in flags
    ]
    closes = {
        r["close_basis"]: r
        for r in store.rows("discussion_rounds")
        if r["topic_id"] == topic and r.get("close_basis")
    }
    for a in cards:
        a["needsReview"] = True
        a["adds"] = flags[a["id"]]["adds"]
        if a["id"] in closes:
            a["queueKind"] = "round-close"
            a["round"] = closes[a["id"]]["round_no"]
            a["body"] = (
                f"Round #{closes[a['id']]['round_no']} was closed on these words"
            )
    queued_rulings = [
        dict(
            d,
            body=d["decided"],
            quote=d.get("basisQuote"),
            warning=d.get("warning"),
            queueKind="ruling",
            mergedRelay=merged_relay(d, relays),
            mergedAnswer=answers.get(d["target"]),
        )
        for d in rulings
        if d.get("needsReview")
    ]
    # A ruling card shows the relayed words it rests on and its review settles
    # them, so those words get no card of their own.
    merged = {d["mergedRelay"] for d in queued_rulings if d["mergedRelay"]}
    cards = [
        a for a in cards if a["queueKind"] != "relayed-words" or a["id"] not in merged
    ]
    cards += queued_rulings
    # Likewise a ruling made from a relayed answer stands for that answer.
    merged_answers = {d["mergedAnswer"] for d in queued_rulings if d["mergedAnswer"]}
    cards += [
        dict(
            target=f"dq:{d['id']}",
            id=d["id"],
            body=f"{d['question']} → "
            + " — ".join(x for x in (d["answer"]["option"], d["answer"]["text"]) if x),
            quote=d["answer"]["quote"],
            options=d["options"],
            queueKind="decision-answer",
            needsReview=True,
            adds=d["answer"]["adds"],
        )
        for d in decision_views
        if d["answer"]
        and d["answer"]["review"] == "relayed-unreviewed"
        and f"dq:{d['id']}" not in merged_answers
    ]
    return cards


class ArchiveIndex:
    """What adopt archived (3.15): the ids `archive_marks` holds and the old
    aliases that name them (`decision:<scope>:<n>` → the ruling's id). Both
    are empty on a project that is not adopted."""

    def __init__(self, store):
        self.store = store
        self.ids, self.aliases = set(), {}
        if _has_table(store, "archive_marks"):
            self.ids = {r[0] for r in store.conn.execute(
                "SELECT rec_id FROM archive_marks"
            )}  # fmt: skip
        if self.ids and _has_table(store, "record_aliases"):
            self.aliases = {
                alias: rec_id
                for alias, rec_id in store.conn.execute(
                    "SELECT alias, rec_id FROM record_aliases"
                )
                if rec_id in self.ids
            }

    def record_of(self, ident):
        """The archive record an old id or alias names, or None."""
        ident = str(ident or "").removeprefix("dq:")
        if ident in self.ids:
            return ident
        return self.aliases.get(ident)

    def mark(self, row, ident):
        """Mark an old-model row in place: `archived`, and for an archived
        one `archiveId` (its record) and `successors` (what replaced it)."""
        rec_id = self.record_of(ident)
        row["archived"] = rec_id is not None
        if rec_id is not None:
            from expnote.research import methodology_adopt as adopt

            row["archiveId"] = rec_id
            row["successors"] = adopt.successors(self.store, rec_id)
        return row

    def unarchived_cards(self, cards):
        """The cards (each with a `target`) whose target is not archived."""
        return [c for c in cards if self.record_of(c.get("target")) is None]


def round_payload(store, context, round_id):
    row = discussions.round_details(store, context, round_id)
    # Every doc row names the supplements bound to its current version and
    # the main documents it supplements (addressing only, no bodies); the
    # child rows stay in the list for the page to group under their parent.
    from expnote.research import doc_supplements

    doc_supplements.attach_to_rows(store, row["docs"])
    # Preserve the phase-1 Web UI payload while SQLite uses topic identifiers.
    row["round_id"] = row["topic_id"]
    row["approvals"] = [
        {**a, "approved_by": a["author_id"], "summary": a["body"]}
        for a in row["approvals"]
    ]
    ids = {doc["doc_id"] for doc in row["docs"]}
    row["draft_count"] = sum(
        a["doc_id"] in ids and (a["visibility"] == "draft" or review_pending(a))
        for a in store.rows("annotations")
    )
    row["latest_summary_version"] = next(
        (
            doc["current_version_seq"]
            for doc in row["docs"]
            if doc["doc_kind"] == "summary"
        ),
        None,
    )
    topic = store.get("discussion_topics", round_id)
    items = annotation_payloads(
        store,
        [a for a in store.rows("annotations") if a["topic_id"] == round_id],
    )
    published = [a for a in items if a["visibility"] == "published"]
    live = [
        a
        for a in published
        if a["status"] in ("open", "needs_research", "answered")
        and a.get("confirmation") != "corrected"
    ]
    # Items the user marked as handled wait for nobody; listed apart.
    active = [a for a in live if not a.get("handled_at")]
    handled = [a for a in live if a.get("handled_at")]
    def has_target(decision, expected):
        return any(str(t).strip("[]") == expected for t in decision.get("targets", []))

    decisions = discussions.rulings(context, round_id, include_all=True, store=store)
    # Only methodology rulings: decisions linked from feedback that are
    # execution decisions belong to the project pages.
    methodology = _methodology_numbers(context)
    row["linked_decisions"] = sorted(
        {link for link in row["linked_decisions"] if link in methodology}
        | {(d.get("scope", "research"), d["number"]) for d in decisions}
    )
    # On an adopted project the archived rows are read-only history: they
    # wait for nobody and are counted for nobody.
    archive = ArchiveIndex(store)
    active = [a for a in active if a["id"] not in archive.ids]
    for d in decisions:
        archive.mark(d, d.get("target"))

    row.update(
        topic=topic,
        annotations=published,
        draft_count=sum(
            a["visibility"] == "draft"
            or (a["id"] not in archive.ids and review_pending(a))
            for a in items
        ),
        awaiting_agent_count=sum(a["awaiting"] == "agent" for a in active),
        awaiting_user_count=sum(a["awaiting"] == "user" for a in active),
    )
    from expnote.research import discuss_records as records

    flags = records.review_flags(store)
    row["decisions"] = records.list_decisions(store, topic=round_id, status="all")
    for d in row["decisions"]:
        archive.mark(d, d["id"])
    row["unconfirmed"] = archive.unarchived_cards(
        review_queue(store, published, decisions, row["decisions"], round_id, flags)
    )
    from expnote.research import discuss_review

    # Delegated confirmation: the project setting, and this topic's items an
    # agent confirmed for the user under it (newest first, still reviewable).
    row["review_delegation"] = records.review_delegation(store)
    row["delegated"] = archive.unarchived_cards(
        discuss_review.delegated_items(
            context, store, round_id, queue=row["unconfirmed"]
        )
    )
    from expnote.research import main_decisions

    row["main_decisions"] = main_decisions.view(
        context, store, topic=round_id, rulings=decisions
    )
    row["round_list"] = discussions.round_list(store, round_id)
    row["roadmap"] = records.roadmap_read(context, store)
    row["unconfirmed_count"] = len(row["unconfirmed"])
    row["last_ruling_date"] = max((d["date"] for d in decisions), default=None)
    row["rulings"] = []

    def predecessors(d, seen):
        return [
            dict(old, predecessors=predecessors(old, seen | {old["id"]}))
            for old in decisions
            if (
                old["number"] in d.get("supersedes", [])
                or old["id"] in d.get("supersedes", [])
                or any(x["id"] == old["id"] for x in d.get("restatedFrom") or [])
            )
            and old["id"] not in seen
        ]

    for d in decisions:
        if d["inForce"]:
            row["rulings"].append(dict(d, predecessors=predecessors(d, {d["id"]})))
    row["ruling_history"] = [d for d in decisions if not d["inForce"]]
    row["open_feedback"] = []
    for item in active:
        doc = next((d for d in row["docs"] if d["doc_id"] == item["doc_id"]), None)
        row["open_feedback"].append(
            dict(
                item,
                carried_from_version=item["version_seq"]
                if doc and item["version_seq"] < doc["current_version_seq"]
                else None,
            )
        )
    row["agent_questions"] = [a for a in active if a["kind"] == "agent_question"]
    row["handled_feedback"] = handled
    from expnote.research import discuss_turn

    row["briefs"] = discuss_turn.briefs(store, round_id)
    # What the page counts as the user's work, and what waits for the agent.
    needs_decisions = [
        d["id"]
        for d in row["decisions"]
        if d["status"] == "open" and d["turn"] == "needs-you" and not d["archived"]
    ]
    waiting_decisions = [
        d["id"]
        for d in row["decisions"]
        if d["status"] == "open"
        and d["turn"] == "waiting-for-agent"
        and not d["archived"]
    ]
    questions = sum(
        a["kind"] == "agent_question" and a["awaiting"] == "user" for a in active
    )
    row["needs_you"] = dict(
        decisions=needs_decisions,
        toConfirm=len(row["unconfirmed"]),
        questions=questions,
        count=len(needs_decisions) + len(row["unconfirmed"]) + questions,
    )
    row["waiting_for_agent"] = dict(
        decisions=waiting_decisions,
        items=row["awaiting_agent_count"],
    )
    # Per round, the user's items that wait for the agent: a round-level
    # "Mark as handled" acts on them.
    by_round = {}
    for a in active:
        if a["awaiting"] == "agent" and discuss_turn.is_user_item(a):
            by_round.setdefault(a["round_no"], []).append(a["id"])
    row["handle_rounds"] = [
        {"round": n, "waiting": ids}
        for n, ids in sorted(by_round.items(), key=lambda x: x[0] or 0)
        if n is not None
    ]
    row["map"] = discussions.map_read(store, context, round_id)
    row["map_diff"] = row["map"]["changes"]
    row["diagrams"] = discussions.diagram_list(store, round_id)
    from expnote.research import glossary

    # Project-level terms and this topic's, proposed and agreed.
    row["glossary"] = glossary.terms(store, round_id)
    topic_doc_ids = {d["doc_id"] for d in row["docs"]}
    all_versions = [
        v for v in store.rows("doc_versions") if v["doc_id"] in topic_doc_ids
    ]
    row["rounds"] = []
    for r in store.rows("discussion_rounds"):
        if r["topic_id"] != round_id:
            continue
        round_versions = [v for v in all_versions if v["round_no"] == r["round_no"]]
        row["rounds"].append(
            dict(
                r,
                # The user's words the round was closed with (`close_words`:
                # page, quote or terminal choice), None for a round closed
                # before them or still open.
                closeWords=round_close_words(store, r),
                map_diff=[
                    c for c in row["map"]["changes"] if c["round_no"] == r["round_no"]
                ],
                docs=round_docs(store, r, row["docs"], round_versions),
                versions=round_versions,
                replies=[
                    dict(reply, refs=json.loads(reply["refs_json"]))
                    for a in published
                    for reply in a["replies"]
                    if reply["round_no"] == r["round_no"]
                ],
                rulings=[
                    d
                    for d in decisions
                    if has_target(d, f"round:{round_id}#{r['round_no']}")
                ],
            )
        )
    row["open_round"] = next((r for r in row["rounds"] if r["status"] == "open"), None)
    # The methodology records raised in this topic (6.3).
    row["raised"] = raised_in_topic(store, context, round_id)
    return row


def round_docs(store, round_row, docs, round_versions):
    """The documents of one round, without its supporting documents: a
    document is left out when every version of it taking part in the round is
    bound as a supplement (owned or not) of a main-document version that takes
    part in the same round. The filter is per (doc_id, version_seq), never by
    document id: a document that supports at one version still shows for any
    other version. An owned supplement's versions before the one a slot holds
    are its history and count as bound, in every round: a report that became a
    supplement (`doc supplement-move`) had them as a document of its own. Every
    document stays in the topic's `docs` list."""
    from expnote.research import doc_supplements

    seqs = {}
    for v in round_versions:
        seqs.setdefault(v["doc_id"], set()).add(v["version_seq"])
    for d in docs:
        if d["round_no"] == round_row["round_no"]:
            seqs.setdefault(d["doc_id"], {d["current_version_seq"]})
    supporting = {
        (e["docId"], e["versionSeq"])
        for doc_id, versions in seqs.items()
        for seq in versions
        for e in doc_supplements.list_for(store, doc_id, seq)
    }
    until = doc_supplements.owned_until(store)
    shown = []
    for d in docs:
        if d["doc_id"] not in seqs:
            continue
        pairs = {
            (d["doc_id"], seq)
            for seq in seqs[d["doc_id"]]
            if seq > until.get(d["doc_id"], 0)
        }
        if pairs <= supporting:
            continue
        shown.append(d)
    return shown


def round_close_words(store, round_row):
    """The `user_words` a round was closed with (`close_words`, which
    `store.rows` leaves out), as `methodology show` lists words (the options
    shown read through `shown_of`), or None."""
    found = store.conn.execute(
        "SELECT close_words FROM discussion_rounds WHERE topic_id=? AND round_no=?",
        (round_row["topic_id"], round_row["round_no"]),
    ).fetchone()
    if found is None or found[0] is None:
        return None
    from expnote.research import methodology_cli as mc
    from expnote.research import methodology_store as ms

    return mc.words_view(ms.words(store, found[0]))


def round_summary_payload(store, context, round_id):
    """Slim summary of one topic for the Discussions list page."""
    topic = store.get("discussion_topics", round_id)
    if topic is None:
        return round_payload(store, context, round_id)
    docs = [d for d in store.rows("discussion_docs") if d["topic_id"] == round_id]
    latest_summary_version = next(
        (d["current_version_seq"] for d in docs if d["doc_kind"] == "summary"),
        None,
    )
    items = annotation_payloads(
        store,
        [a for a in store.rows("annotations") if a["topic_id"] == round_id],
    )
    published = [a for a in items if a["visibility"] == "published"]
    archive = ArchiveIndex(store)
    live = [
        a
        for a in published
        if a["status"] in ("open", "needs_research", "answered")
        and a.get("confirmation") != "corrected"
    ]
    active = [a for a in live if not a.get("handled_at") and a["id"] not in archive.ids]
    decisions = discussions.rulings(context, round_id, include_all=True, store=store)
    from expnote.research import discuss_records as records

    flags = records.review_flags(store)
    decision_views = records.list_decisions(store, topic=round_id, status="all")
    unconfirmed = archive.unarchived_cards(
        review_queue(store, published, decisions, decision_views, round_id, flags)
    )
    open_round = next(
        (
            dict(r)
            for r in store.rows("discussion_rounds")
            if r["topic_id"] == round_id and r["status"] == "open"
        ),
        None,
    )
    return {
        **topic,
        "round_id": topic["topic_id"],
        "open_round": open_round,
        "latest_summary_version": latest_summary_version,
        "draft_count": sum(
            a["visibility"] == "draft"
            or (a["id"] not in archive.ids and review_pending(a))
            for a in items
        ),
        "awaiting_agent_count": sum(a["awaiting"] == "agent" for a in active),
        "awaiting_user_count": sum(a["awaiting"] == "user" for a in active),
        "unconfirmed_count": len(unconfirmed),
        "last_ruling_date": max((d["date"] for d in decisions), default=None),
    }


class TopicMarkup:
    """Attach HTML to Web payloads, reusing Markdown engines and rendered text."""

    def __init__(self, view):
        renderer = TopicRenderer(view)
        shared = view.cache.get("topic_html_cache")
        if shared is not None:
            lock, store = shared

            def cached(mode, fn):
                local = {}

                def run(text, frontmatter=False):
                    key = (mode, frontmatter, text)
                    hit = local.get(key)
                    if hit is not None:
                        return hit
                    with lock:
                        hit = store.pop(key, None)
                        if hit is not None:
                            store[key] = hit  # refresh recency (LRU order)
                    if hit is None:
                        hit = (
                            fn(text, frontmatter=frontmatter)
                            if mode == "block"
                            else fn(text)
                        )
                        # Bounded shared cache on the `_CachedProject`: at
                        # most 1024 entries, oldest evicted, and only texts
                        # up to 64K chars are shared (longer ones stay only
                        # in this request's local cache). The cache dies
                        # with the cached project, which the state stamp
                        # (index revision, annotation/decision/todo stores,
                        # registry, profile) rebuilds on any external write
                        # the refresh has picked up.
                        if len(text) <= 65536:
                            with lock:
                                while len(store) >= 1024:
                                    store.pop(next(iter(store)))
                                store[key] = hit
                    local[key] = hit
                    return hit

                return run

            self.block = cached("block", renderer.block)
            self.inline = cached("inline", renderer.inline)
            self.label = cached("label", renderer.label)
        else:
            self.block = cache(renderer.block)
            self.inline = cache(renderer.inline)
            self.label = cache(renderer.label)

    @staticmethod
    def fields(row, render, *names, **aliases):
        aliases.update((name + "Html", name) for name in names)
        for companion, raw in aliases.items():
            if isinstance(text := row.get(raw), str):
                row[companion] = render(text)

    def annotation(self, row):
        self.fields(row, self.block, "body", agentAddedHtml="adds")
        self.fields(row, self.inline, "warning")
        for reply in row.get("replies", []):
            self.fields(reply, self.block, "body")

    def answer(self, row):
        if row:
            self.fields(row, self.inline, "text", "option")
            self.fields(row, self.block, agentAddedHtml="adds")

    def decision(self, row):
        self.fields(row, self.block, "question")
        self.fields(row, self.inline, "summary")
        self.answer(row.get("answer"))
        for option in row["options"]:
            self.fields(option, self.label, "label", "description")
        for item in row["thread"]:
            self.fields(item, self.block, "body")
            self.fields(item, self.inline, reopenReasonHtml="reason")
            self.answer(item.get("answer"))

    def ruling(self, row):
        self.fields(row, self.label, "title")
        self.fields(
            row, self.block, "decided", "reason", "authorization", agentAddedHtml="adds"
        )
        self.fields(row, self.inline, "warning")
        for item in row.get("previousWording", []):
            self.fields(item, self.label, "title")
            self.fields(item, self.inline, "why")
            self.fields(
                item,
                self.block,
                previousWordingHtml="decided",
                previousReasonHtml="reason",
            )
        for item in row.get("predecessors", []):
            self.ruling(item)

    def map(self, row):
        for node in row["nodes"]:
            self.fields(
                node, self.block, "statement",
                missingUpstreamHtml="missing_upstream",
                missingDownstreamHtml="missing_downstream", needsNextHtml="needs_next",
            )
            self.fields(node, self.inline, "statusReason")
        for change in row["changes"]:
            for node in (change["before"], change["after"]):
                if isinstance(node, dict):
                    self.fields(node, self.inline, "statement")

    def topic(self, row):
        self.fields(row, self.label, "title")
        for doc in row["docs"]:
            self.fields(doc, self.label, "title")
        for brief in row["briefs"]:
            brief["html"] = self.block(brief["body"], frontmatter=True)
            for doc in brief["documents"]:
                self.fields(doc, self.label, "title")
        for item in row["decisions"]:
            self.decision(item)
        for key in (
            "annotations",
            "agent_questions",
            "open_feedback",
            "handled_feedback",
            "unconfirmed",
        ):
            for item in row[key]:
                self.annotation(item)
        for item in row["handled_feedback"]:
            self.fields(item, self.inline, handledExcerptHtml="body")
        for ruling in row["rulings"] + row["ruling_history"]:
            self.ruling(ruling)
        main = row["main_decisions"]
        for subject in main["subjects"]:
            self.fields(subject, self.label, "title")
        for group in main["groups"]:
            self.fields(group, self.label, "statement", "subjectTitle")
            for ruling in group["members"]:
                self.ruling(ruling)
        for ruling in main["ungrouped"]:
            self.ruling(ruling)
        for item in row["rounds"]:
            self.fields(
                item, self.block, openNoteHtml="open_note", closeNoteHtml="close_note"
            )
            for reply in item["replies"]:
                self.fields(reply, self.block, "body")
            for ruling in item["rulings"]:
                self.ruling(ruling)
        for item in row["round_list"]:
            self.fields(item, self.block, "openNote", "closeNote")
        for item in row.get("glossary", []):
            self.fields(item, self.label, "term")
            self.fields(item, self.inline, "definition")
        for item in row.get("delegated", []):
            self.fields(item, self.block, "statement", agentAddedHtml="adds")
        for approval in row["approvals"]:
            self.fields(approval, self.block, "summary")
        self.map(row["map"])
        for lane in row["roadmap"]["subjects"]:
            self.fields(lane, self.label, "title")
        for node in row["roadmap"]["nodes"]:
            self.fields(node, self.block, "statement", nextStepHtml="needsNext")


def linked_decisions(store, doc_id, text, html=None):
    """Open and answered decisions whose link names document `doc_id`.

    Each carries `linkSection` (the heading the link names, or None),
    `sectionIndex` (the position of that heading among the headings of `text`,
    as `render.locate_anchor` finds it, or None) and `sectionFound` (whether
    `text` has the heading); the page shows a card at the top of the document
    when the section is absent or not found.

    When the caller has already rendered `text`, pass that `html`: section
    positions are read from it (`render.locate_anchor_in_html`) instead of
    re-rendering the source once per decision. Without it the headings are
    computed once for all the decisions below.
    """
    from expnote.research import discuss_records as records

    out = []
    headings = None
    for d in records.list_decisions(store, project=True, status="all"):
        target = d.get("linkTarget")
        if d["status"] not in ("open", "answered") or not target:
            continue
        if target["docId"] != doc_id:
            continue
        section = target["section"]
        if not section:
            where = {"found": False, "index": None}
        elif html is not None:
            where = locate_anchor_in_html(html, "\u00a7" + section)
        else:
            if headings is None:
                headings = section_headings(text)
            where = locate_anchor(text, "\u00a7" + section, headings=headings)
        out.append(
            dict(
                d,
                linkSection=section,
                sectionIndex=where["index"],
                sectionFound=where["found"],
            )
        )
    return out




def _methodology_home_light(store, context):
    """`methodology_home` without the per-topic page payload.

    Computes exactly the fields the project home's Methodology section
    shows (open/closed rounds, rulings, main decisions, annotations,
    archive marks, delegated review queues, briefs) and skips the heavy
    work `round_payload` does only for the topic page: roadmap, map,
    glossary, raised-in-topic records, delegated items, recursive
    predecessors and full docs/approvals. The result is dict-equal to
    the full (`round_payload`-based) calculation.
    """
    from expnote.research import discuss_records as records
    from expnote.research import main_decisions

    queue = queue_counts(store)
    topics = []
    all_versions = store.rows("doc_versions")
    all_annotations = store.rows("annotations")
    grouped_replies = replies_by_annotation(
        store, [a["id"] for a in all_annotations]
    )
    for topic in store.rows("discussion_topics"):
        tid = topic["topic_id"]
        items = [
            annotation(store, a, grouped_replies.get(a["id"], []))
            for a in all_annotations
            if a["topic_id"] == tid
        ]
        published = [a for a in items if a["visibility"] == "published"]
        live = [
            a
            for a in published
            if a["status"] in ("open", "needs_research", "answered")
            and a.get("confirmation") != "corrected"
        ]
        active = [a for a in live if not a.get("handled_at")]
        decisions = discussions.rulings(context, tid, include_all=True, store=store)
        archive = ArchiveIndex(store)
        active = [a for a in active if a["id"] not in archive.ids]
        for d in decisions:
            archive.mark(d, d.get("target"))
        flags = records.review_flags(store)
        decision_views = records.list_decisions(store, topic=tid, status="all")
        for d in decision_views:
            archive.mark(d, d["id"])
        unconfirmed = archive.unarchived_cards(
            review_queue(store, published, decisions, decision_views, tid, flags)
        )
        main = main_decisions.view(context, store, topic=tid, rulings=decisions)
        groups = main["groups"]
        rulings = [d for d in decisions if d["inForce"]] + [
            d for d in decisions if not d["inForce"]
        ]
        topic_doc_ids = {
            d["doc_id"]
            for d in store.rows("discussion_docs")
            if d["topic_id"] == tid
        }
        rounds = [
            r for r in store.rows("discussion_rounds") if r["topic_id"] == tid
        ]
        versions = [
            v for v in all_versions if v["doc_id"] in topic_doc_ids
        ]
        brief_rows = sorted(
            (
                b
                for b in store.rows("discussion_briefs")
                if b["topic_id"] == tid
            ),
            key=lambda b: b["number"],
            reverse=True,
        )
        latest_brief = None
        if brief_rows:
            first = brief_rows[0]
            latest_brief = {
                "id": first["id"],
                "at": first["created_at"],
                "model": first["author_model"],
                "round": first["round_no"],
            }
        # Only the newest brief's stamp/identity joins the home payload;
        # `discuss_turn.briefs()` views every brief for the topic page.
        last_ruling_date = max((d["date"] for d in decisions), default=None)
        stamps = [
            topic["updated_at"],
            last_ruling_date,
            *(a["updated_at"] for a in published),
            *(r["opened_at"] for r in rounds),
            *(r["closed_at"] for r in rounds if r.get("closed_at")),
            *(
                v["created_at"]
                for r in rounds
                for v in versions
                if v["round_no"] == r["round_no"]
            ),
            *(g["updatedAt"] for g in groups),
            latest_brief["at"] if latest_brief else None,
        ]
        open_round = next((r for r in rounds if r["status"] == "open"), None)
        needs_decisions = [
            d["id"]
            for d in decision_views
            if d["status"] == "open" and d["turn"] == "needs-you" and not d["archived"]
        ]
        waiting_decisions = [
            d["id"]
            for d in decision_views
            if d["status"] == "open"
            and d["turn"] == "waiting-for-agent"
            and not d["archived"]
        ]
        questions = sum(
            a["kind"] == "agent_question" and a["awaiting"] == "user" for a in active
        )
        topics.append(
            {
                "id": tid,
                "title": topic["title"],
                "openRound": open_round["round_no"] if open_round else None,
                "undecided": len(needs_decisions),
                "toConfirm": len(unconfirmed),
                "needsYou": len(needs_decisions) + len(unconfirmed) + questions,
                "waitingForAgent": len(waiting_decisions)
                + sum(a["awaiting"] == "agent" for a in active),
                "latestBrief": latest_brief,
                "mainDecisions": main["counts"]["decisions"],
                "ungrouped": main["counts"]["ungrouped"],
                "countLabel": main["counts"]["label"],
                "latest": main_decisions.latest(
                    context, store, tid, rulings=rulings
                ),
                "updated": max((s for s in stamps if s), default=None),
            }
        )
    topics.sort(key=lambda t: t["updated"] or "", reverse=True)
    return {
        "count": len(topics),
        "topics": topics,
        "queue": queue,
    }


def methodology_home(project_id, *, context=None):
    """The project home's Methodology section (light computation)."""
    from expnote.research.annotation_store import store_path

    if not store_path(project_id).is_file():
        return {
            "count": 0,
            "topics": [],
            "queue": dict(EMPTY_QUEUE),
        }
    context = context or open_project(project_id)
    with _preview_store(project_id) as store:
        return _methodology_home_light(store, context)


def _methodology_home_full(project_id, *, context=None):
    """The project home's Methodology section: one entry per topic.

    Per topic: its open round, how many decisions wait for the user
    (`undecided`, the Undecided panel; decisions waiting for the agent's reply
    are not counted) and how many cards the confirm panel shows (`toConfirm`),
    `needsYou` (the topic page's "needs you" count), `waitingForAgent`
    (decisions and items waiting for the agent), the latest brief, the main
    decisions and ungrouped rulings in force
    (`mainDecisions`, `ungrouped`, `countLabel`), the three newest main
    decisions by date (else the three newest rulings in force), and the date
    of the latest activity. `queue`: the counts of the user's queue (6.4),
    the four classes of `queue_counts`.
    """
    from expnote.research import main_decisions
    from expnote.research.annotation_store import store_path

    if not store_path(project_id).is_file():
        return {
            "count": 0,
            "topics": [],
            "queue": dict(EMPTY_QUEUE),
        }
    context = context or open_project(project_id)
    topics = []
    with _preview_store(project_id) as store:
        queue = queue_counts(store)
        for topic in store.rows("discussion_topics"):
            tid = topic["topic_id"]
            row = round_payload(store, context, tid)
            rulings = [*row["rulings"], *row["ruling_history"]]
            groups = row["main_decisions"]["groups"]
            stamps = [
                topic["updated_at"],
                row["last_ruling_date"],
                *(a["updated_at"] for a in row["annotations"]),
                *(r["opened_at"] for r in row["rounds"]),
                *(r["closed_at"] for r in row["rounds"] if r.get("closed_at")),
                *(v["created_at"] for r in row["rounds"] for v in r["versions"]),
                *(g["updatedAt"] for g in groups),
            ]
            open_round = row["open_round"]
            latest_brief = row["briefs"][0] if row["briefs"] else None
            stamps.append(latest_brief["at"] if latest_brief else None)
            topics.append(
                {
                    "id": tid,
                    "title": topic["title"],
                    "openRound": open_round["round_no"] if open_round else None,
                    # Open decisions that need the user (not those waiting for
                    # the agent's reply to the user's ask-back).
                    "undecided": len(row["needs_you"]["decisions"]),
                    "toConfirm": len(row["unconfirmed"]),
                    "needsYou": row["needs_you"]["count"],
                    "waitingForAgent": len(row["waiting_for_agent"]["decisions"])
                    + row["waiting_for_agent"]["items"],
                    "latestBrief": {
                        k: latest_brief[k] for k in ("id", "at", "model", "round")
                    }
                    if latest_brief
                    else None,
                    "mainDecisions": row["main_decisions"]["counts"]["decisions"],
                    "ungrouped": row["main_decisions"]["counts"]["ungrouped"],
                    "countLabel": row["main_decisions"]["counts"]["label"],
                    "latest": main_decisions.latest(
                        context, store, tid, rulings=rulings
                    ),
                    "updated": max((s for s in stamps if s), default=None),
                }
            )
    topics.sort(key=lambda t: t["updated"] or "", reverse=True)
    return {
        "count": len(topics),
        "topics": topics,
        "queue": queue,
    }


def reviewable_rulings(store, context):
    """{target: card} of every ruling the user can still review.

    In force, worded by an agent from the user's words, and not yet confirmed,
    corrected or rejected, whether or not it is flagged for review. A card
    carries `mergedRelay` / `mergedAnswer`: the relayed words or the relayed
    answer it also stands for (its review settles them the same way).
    """
    from expnote.research import discuss_records as records

    relays = pending_relays(store)
    answers = pending_answers(store)
    out = {}
    for d in records.ruling_rows(context, store, None, include_all=True, project=True):
        if not (d["inForce"] and records.awaiting_user(d["review"])):
            continue
        out[d["target"]] = dict(
            d,
            body=d["decided"],
            quote=d.get("basisQuote"),
            queueKind="ruling",
            mergedRelay=merged_relay(d, relays),
            mergedAnswer=answers.get(d["target"]),
        )
    return out


def apply_review(
    store,
    context,
    decisions,
    targets,
    *,
    state,
    replacement=None,
    option=None,
    actor="gui",
    authorization=None,
    comment=None,
):
    """Record the user's review of items recorded on their behalf.

    `targets`: relayed words (`ANN-n`), relayed answers (`dq:DQ-n`) and
    rulings (`decision:<scope>:<n>`). `state`: confirmed, corrected or
    rejected. The Web UI calls this as the user (`actor='gui'`); `expnote
    discuss review confirm` calls it for confirmations an agent records on the
    user's explicit instruction (`actor='agent-for-user'`, `authorization` =
    the user's words). Either way the review clears the item's need for review.
    `comment(topic, text, corrects=...)` records a correction of relayed words
    as the user's comment (Web UI only).
    """
    from expnote.research import discuss_records as records
    from expnote.research.web_routes import _bad_value

    created = []
    corrected_scopes = set()
    reviewable = None
    targets = list(targets)

    def withdraw(number, topic_id, withdraws, reason):
        existing = decisions.get(number)
        if not existing or existing["status"] != "confirmed":
            return
        overridden = [
            r
            for r in records.ruling_rows(
                context, store, None, include_all=True, project=True
            )
            if r["number"] in existing.get("supersedes", [])
            and r["review"] == "user"
            and r["status"] == "superseded"
        ]
        withdrawal = decisions.withdraw_ruling(
            number,
            prefix=context.profile.decision_id_prefix,
            actor=actor,
            reason=reason,
        )
        scope_name = existing.get("scope", "research")
        records.mark_ruling_meta(
            store,
            dict(withdrawal, scope=scope_name),
            category="withdrawal",
            origin="user",
            topic=topic_id,
            withdraws=withdraws,
        )
        corrected_scopes.add(scope_name)
        # A rejected ruling that had replaced one the user typed
        # puts that ruling back in force.
        for old in overridden:
            copy = decisions.reinstate(
                old["number"],
                prefix=context.profile.decision_id_prefix,
                actor=actor,
                reason=f"Reinstated: {existing['id']}, which replaced "
                f"{old['id']}, was rejected by the user",
            )
            records.mark_ruling_meta(
                store,
                dict(copy, scope=scope_name),
                category=old["category"],
                origin="user",
                topic=old.get("topic"),
                withdraws=old["target"],
                relation="reinstatement",
                basis_quote=old.get("basisQuote"),
                basis_id=old.get("basisId"),
                level=old["level"],
            )

    for target in list(targets):
        if isinstance(target, str) and target.startswith("dq:"):
            targets.remove(target)
            ident_dq = target[3:]
            before = store.get("user_decisions", ident_dq)
            records.review_decision_answer(
                store,
                ident_dq,
                state=state,
                option=option,
                text=replacement if state == "corrected" else None,
                actor=actor,
            )
            if state == "rejected" and before["ruling_target"]:
                withdraw(
                    int(before["ruling_target"].split(":")[-1]),
                    before["topic_id"],
                    before["ruling_target"],
                    f"User rejected the answer to {ident_dq}",
                )
            store.event(
                "confirmation",
                target,
                state,
                None,
                {"authorization": authorization} if authorization else {},
                actor=actor,
            )
            records.clear_review(store, target, actor=actor)

    def settle_relay(ann, state, replacement, *, correction_comment=True):
        """Record the user's review of relayed words and its effects.

        correction_comment=False is for words settled through the
        ruling card that stands for them: the user's correction is
        recorded as the corrected ruling, not as a second comment.
        """
        target = ann["id"]
        if ann["confirmation"] != "unconfirmed":
            raise conflict(
                f"relay {target} is already {ann['confirmation']}"
            )
        if state == "rejected":
            # Not the user's words: withdraw rulings resting on
            # them, reopen settlements and the round they closed.
            for meta in store.rows("ruling_meta"):
                if meta["basis_id"] == target:
                    withdraw(
                        meta["decision_number"],
                        ann["topic_id"],
                        meta["target"],
                        f"User rejected the relayed words {target}",
                    )
            for dep in store.rows("annotations"):
                if (
                    dep["topic_id"] == ann["topic_id"]
                    and dep["status"] in ("settled", "dismissed")
                    and dep["status_by"] == "agent"
                    and dep["status_basis"] == target
                ):
                    store.conn.execute(
                        "UPDATE annotations SET status='open', "
                        "status_by='user', status_basis=NULL, "
                        "user_rev=?, version=version+1, "
                        "updated_at=? WHERE id=?",
                        (store.next_user_rev(), now_iso(), dep["id"]),
                    )
            closed_on = [
                r
                for r in store.rows("discussion_rounds")
                if r["topic_id"] == ann["topic_id"]
                and r.get("close_basis") == target
            ]
            if closed_on and store.open_round_no(ann["topic_id"]) is None:
                store.conn.execute(
                    "UPDATE discussion_rounds SET status='open', "
                    "closed_at=NULL, version=version+1 "
                    "WHERE topic_id=? AND round_no=?",
                    (ann["topic_id"], closed_on[0]["round_no"]),
                )
                store.event(
                    "round",
                    ann["topic_id"],
                    "reopen-rejected-basis",
                    None,
                    {"round": closed_on[0]["round_no"]},
                    actor=actor,
                )
        if state == "corrected":
            if correction_comment:
                if comment is None:
                    raise ResearchError(
                        "USAGE_BAD_OPTION",
                        "only the user corrects relayed words, in the Web UI",
                        exit_code=2,
                    )
                created.append(
                    comment(ann["topic_id"], replacement, corrects=target)
                )
            # Reopen any agent settlements whose basis was this
            # misquoted relay so neither live state nor exports
            # rest on a corrected relay.
            for dep in store.rows("annotations"):
                if (
                    dep["topic_id"] == ann["topic_id"]
                    and dep["status"] in ("settled", "dismissed")
                    and dep["status_by"] == "agent"
                    and dep["status_basis"] == target
                ):
                    store.conn.execute(
                        "UPDATE annotations SET status='open', "
                        "status_by='user', status_basis=NULL, "
                        "user_rev=?, version=version+1, "
                        "updated_at=? WHERE id=?",
                        (store.next_user_rev(), now_iso(), dep["id"]),
                    )
                    store.event(
                        "annotation",
                        dep["id"],
                        "reopen-corrected-basis",
                        dep,
                        store.get("annotations", dep["id"]),
                        actor=actor,
                    )
        new_rev = (
            store.next_user_rev()
            if state != "confirmed"
            else ann["user_rev"]
        )
        store.conn.execute(
            "UPDATE annotations SET confirmation=?, "
            "user_rev=?, updated_at=? WHERE id=?",
            (
                "confirmed" if state == "confirmed" else "corrected",
                new_rev,
                now_iso(),
                target,
            ),
        )

    def record_confirmation(target, state, replacement):
        store.conn.execute(
            "INSERT INTO user_confirmations(target,state,replacement,at,"
            "confirmed_by,authorization) VALUES(?,?,?,?,?,?) ON CONFLICT(target) "
            "DO UPDATE SET state=excluded.state,replacement=excluded.replacement,"
            "at=excluded.at,confirmed_by=excluded.confirmed_by,"
            "authorization=excluded.authorization",
            (
                target,
                "confirmed" if state == "confirmed" else "corrected",
                replacement,
                now_iso(),
                "agent-for-user" if authorization else "user",
                authorization,
            ),
        )
        after = {"replacement": replacement}
        if authorization:
            after["authorization"] = authorization
        store.event("confirmation", target, state, None, after, actor=actor)
        records.clear_review(store, target, actor=actor)

    for target in targets:
        ann = next(
            (
                a
                for a in store.rows("annotations")
                if a["id"] == target and a["origin"] == "relayed"
            ),
            None,
        )
        decision = None
        if ann is None:
            if reviewable is None:
                reviewable = reviewable_rulings(store, context)
            decision = reviewable.get(target)
            if decision is None:
                if isinstance(target, str) and target.startswith(
                    "decision:"
                ):
                    parts = target.split(":")
                    if (
                        decisions is not None
                        and len(parts) == 3
                        and parts[2].isdigit()
                    ):
                        existing = decisions.get(int(parts[2]))
                        if (
                            existing is not None
                            and state == "rejected"
                            and existing["status"] == "confirmed"
                        ):
                            withdraw(
                                existing["number"],
                                next(
                                    (
                                        t[6:]
                                        for t in map(
                                            lambda x: str(x).strip("[]"),
                                            existing.get("targets", []),
                                        )
                                        if t.startswith("topic:")
                                    ),
                                    None,
                                ),
                                target,
                                replacement or "",
                            )
                            store.event(
                                "confirmation",
                                target,
                                state,
                                None,
                                {},
                                actor=actor,
                            )
                            continue
                        if existing is not None and (
                            not decisions.separated
                            or existing.get("scope") == parts[1]
                        ):
                            st = existing["status"]
                            raise conflict(
                                f"decision {target} is not awaiting "
                                f"confirmation (status={st})"
                            )
                raise _bad_value("unknown confirmation target")
        if ann:
            settle_relay(ann, state, replacement)
        elif decision and state == "confirmed":
            decisions.mark_user_reviewed(
                int(decision["number"]), actor=actor
            )
            corrected_scopes.add(decision.get("scope", "research"))
        elif decision and state == "corrected":
            dec_scope = decision.get("scope", "research")
            new_row = decisions.correct_agent_ruling(
                int(decision["number"]),
                replacement=replacement,
                prefix=context.profile.decision_id_prefix,
                actor=actor,
            )
            records.mark_ruling_meta(
                store,
                dict(new_row, scope=dec_scope),
                category=decision.get("category") or "direction",
                origin="user",
                topic=decision.get("topic"),
                withdraws=decision["target"],
                relation="correction",
                basis_quote=replacement,
                basis_id="user correction",
                level=decision.get("level"),
            )
            corrected_scopes.add(dec_scope)
        elif decision and state == "rejected":
            withdraw(
                int(decision["number"]),
                decision.get("topic"),
                decision["target"],
                replacement or "",
            )
        relay = decision.get("mergedRelay") if decision else None
        if relay:
            # The ruling card stood for these relayed words too:
            # the same review settles them.
            settle_relay(
                store.get("annotations", relay),
                state,
                replacement,
                correction_comment=False,
            )
            record_confirmation(relay, state, replacement)
        answer = decision.get("mergedAnswer") if decision else None
        if answer:
            # The ruling card stood for the relayed answer it was
            # made from: the same review settles the answer.
            records.review_decision_answer(
                store,
                answer[3:],
                state=state,
                text=replacement if state == "corrected" else None,
                actor=actor,
            )
            store.event(
                "confirmation",
                answer,
                state,
                None,
                {"authorization": authorization} if authorization else {},
                actor=actor,
            )
            records.clear_review(store, answer, actor=actor)
        record_confirmation(target, state, replacement)
    return {
        "targets": targets,
        "state": state,
        "annotations": created,
        "_decision_scopes": sorted(corrected_scopes),
    }


def dialog_actions(store):
    """The options of the publish dialog (enabled, in order); none on a store
    older than schema 13."""
    from expnote.research import methodology_store as ms

    if not _has_table(store, "batch_actions"):
        return []
    return [
        {
            "key": r["action_key"],
            "label": r["label"],
            "delivers": r["delivers"],
            "needsText": bool(r["needs_text"]),
        }
        for r in ms.batch_actions(store)
    ]


def batch_views(store, doc_ids, version_seq=None):
    """The published batches on these documents (on one version when given),
    oldest first, each with its instruction's state (`batch_view`)."""
    from expnote.research import methodology_store as ms

    if not doc_ids or not _has_table(store, "batch_instructions"):
        return []
    marks = ",".join("?" for _ in doc_ids)
    params = list(doc_ids)
    where = ""
    if version_seq is not None:
        where = " AND version_seq=?"
        params.append(version_seq)
    rows = store.conn.execute(
        f"SELECT batch_id FROM review_batches WHERE status='published' "
        f"AND doc_id IN ({marks}){where} ORDER BY published_at, batch_id",
        params,
    ).fetchall()
    return [ms.batch_view(store, r[0]) for r in rows]


def _has_table(store, name):
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


# ---- the methodology page (spec 6.1, 6.2, 6.4) -------------------------------------
#
# Every POST of the page is the user's act: it needs the write token, sends
# what the page showed (`shown`; the round's number for a round close, the
# dialog's options for the batch actions), which must equal the state now
# (PAGE_STALE otherwise, nothing written), and is stored as
# `user_words(kind='page')`: the buttons pressed, the card's text and the
# buttons and records it showed, and the sentence the user typed (`words`)
# as typed.


def _views():
    from expnote.research import methodology_cli as mc

    return mc


def _page_error(code, message, remediation, exit_code, details=None, ui=None):
    error = ResearchError(
        code, message, exit_code=exit_code, remediation=remediation, details=details
    )
    if ui is not None:
        # Additive, locale-neutral translation metadata for the Web UI
        # ({message|remediation: {key, params}}); `code`, `message`,
        # `remediation`, `details` and the HTTP status are unchanged, and
        # the CLI envelope ignores it.
        error.ui = ui
    return error


def _ui(key, params=None):
    return {"key": key, "params": params or {}}


def _error_ui(message_key, remediation_key, params=None):
    return {
        "message": _ui(message_key, params),
        "remediation": _ui(remediation_key, params),
    }


def _text_field(body, key, *, required=False):
    from expnote.research.web_routes import _bad_value

    value = body.get(key)
    if value is None:
        if required:
            raise _page_error(
                "USAGE_MISSING_OPTION",
                f"{key} is required",
                "reload the page",
                2,
                ui=_error_ui(
                    "meth.error.missingField.message",
                    "meth.error.missingField.remediation",
                    {"key": key},
                ),
            )
        return None
    if not isinstance(value, str):
        raise _bad_value(f"{key} must be text")
    return value


def typed_words(body):
    """The sentence the user typed on the page (`words`), exactly as typed;
    None when nothing was typed."""
    value = _text_field(body, "words")
    return value if value is not None and value.strip() else None


def _sent_shown(body, key="shown"):
    value = body.get(key)
    if value is None:
        raise _page_error(
            "PAGE_SHOWN_REQUIRED",
            f"{key} (what the page showed) is required",
            "reload the page and act again",
            2,
            ui=_error_ui(
                "meth.error.pageShownRequired.message",
                "meth.error.pageShownRequired.remediation",
                {"key": key},
            ),
        )
    return value


def check_shown(sent, current, what):
    """What the page showed (`sent`) equals the state now (`current`), as
    JSON: same keys, same values, same types (PAGE_STALE, 409, otherwise)."""
    if json.dumps(sent, sort_keys=True) != json.dumps(current, sort_keys=True):
        raise _page_error(
            "PAGE_STALE",
            f"{what} changed since the page was loaded",
            "reload the page and act again",
            5,
            details={"shown": sent, "current": current},
            ui=_error_ui(
                "meth.error.pageStale.message",
                "meth.error.pageStale.remediation",
                {"what": what},
            ),
        )




RULING_SHOWN = ("textId", "action", "body", "reason", "proposedIn", "merges")


def ruling_shown(store, rec_id):
    """What a Ruling card shows of its pending text and sends back:
    {textId, action, body, reason, proposedIn, merges} of the pending text
    and `text`, the text in force (None for a draft); None without a
    pending text."""
    card = ruling_card(store, rec_id)
    if card["pending"] is None:
        return None
    return {**{k: card["pending"][k] for k in RULING_SHOWN}, "text": card["text"]}




















def _ids(store, sql, *params):
    return [r[0] for r in store.conn.execute(sql, params)]








def _topic_rows(store):
    """The topics table: id, title, rounds, open round, documents, open and
    uninstructed batches, latest update."""
    topics = store.rows("discussion_topics")
    rounds = store.rows("discussion_rounds")
    docs = store.rows("discussion_docs")
    versions = store.rows("doc_versions")
    anns = store.rows("annotations")
    out = []
    for topic in topics:
        tid = topic["topic_id"]
        own_rounds = [r for r in rounds if r["topic_id"] == tid]
        own_docs = [d["doc_id"] for d in docs if d["topic_id"] == tid]
        batches = batch_views(store, own_docs)
        stamps = [
            topic["updated_at"],
            *(r["opened_at"] for r in own_rounds),
            *(r["closed_at"] for r in own_rounds),
            *(v["created_at"] for v in versions if v["doc_id"] in own_docs),
            *(a["updated_at"] for a in anns if a["topic_id"] == tid),
        ]
        open_round = next((r for r in own_rounds if r["status"] == "open"), None)
        out.append(
            {
                "id": tid,
                "title": topic["title"],
                "rounds": len(own_rounds),
                "openRound": open_round["round_no"] if open_round else None,
                "documents": len(own_docs),
                "openBatches": sum(b["state"] == "open" for b in batches),
                "uninstructedBatches": sum(
                    b["state"] == "uninstructed" for b in batches
                ),
                "updated": max((s for s in stamps if s), default=None),
            }
        )
    out.sort(key=lambda t: t["updated"] or "", reverse=True)
    return out




def term_item(store, row):
    """A project-level term as the glossary shows it (`glossary.view`), with
    `inForce` (agreed), `note` (terms have none: '') and `words`. `row` is
    the term's full row (`methodology_store` reads it with its `words_id`)."""
    from expnote.research import glossary

    return {
        **glossary.view(row),
        "inForce": row["status"] == "agreed",
        "note": "",
        "words": _views()._words(store, [row["words_id"]]),
    }




def methodology_payload(store, context):
    """The whole methodology page (6.2): Rulings by set, Decisions in four
    parts, open Questions, open and realized Risks, the plans the user asked
    for that no record links yet (`requestedPlans`), the topics table,
    working agreements and glossary terms (agreed first, an agent's proposals
    marked `inForce: false`), and the user's queue (6.4)."""
    from expnote.research import methodology_adopt as adopt
    from expnote.research import methodology_store as ms

    mc = _views()
    project = context.entry.id
    sets, in_force = [], 0
    for key in ms.RULING_SETS:
        cards = [
            ruling_card(store, rec_id)
            for rec_id in _ids(
                store,
                "SELECT rec_id FROM rulings WHERE set_key=? ORDER BY ordinal, rec_id",
                key,
            )
        ]
        cards = [
            c
            for c in cards
            if c["state"] in ("in-force", "proposed") or c["pending"] is not None
        ]
        in_force += sum(c["state"] == "in-force" for c in cards)
        sets.append(
            {"key": key, "letter": "abcd"[ms.RULING_SETS.index(key)], "rulings": cards}
        )

    def decisions(where):
        return [
            decision_card(store, context, rec_id)
            for rec_id in _ids(
                store, f"SELECT rec_id FROM method_decisions WHERE {where} "
                "ORDER BY rec_id"
            )
        ]

    def sources(rec_id):
        return [mc.source_view(s, project) for s in ms.sources(store, rec_id)]

    groups = {}
    for card in decisions("status='decided' AND decided_by='user'"):
        groups.setdefault(card["topic"], []).append(card)
    titles = {t["topic_id"]: t["title"] for t in store.rows("discussion_topics")}
    decided = [
        {"topic": tid, "title": titles.get(tid), "decisions": cards}
        for tid, cards in sorted(
            groups.items(), key=lambda g: (g[0] is None, g[0] or "")
        )
    ]
    questions = [
        question_card(store, rec_id, project)
        for rec_id in _ids(
            store, "SELECT rec_id FROM questions WHERE status='open' ORDER BY rec_id"
        )
    ]
    risks = [
        risk_item(store, rec_id, project)
        for rec_id in _ids(
            store,
            "SELECT rec_id FROM risks WHERE status IN ('open','realized') "
            "ORDER BY rec_id",
        )
    ]
    return {
        "adopted": adopt.adopted(store),
        "rulings": {
            "sets": sets,
            "inForce": in_force,
            "softLimit": mc.RULING_SOFT_LIMIT,
            "overLimit": in_force > mc.RULING_SOFT_LIMIT,
        },
        "decisions": {
            "open": decisions("status='open'"),
            "review": decisions("status='review'"),
            "decided": decided,
            "agentDefault": decisions(
                "status='decided' AND decided_by='agent-default'"
            ),
        },
        "questions": questions,
        "risks": risks,
        "requestedPlans": requested_plans(store),
        "topics": _topic_rows(store),
        "agreements": [agreement_item(store, r) for r in ms.agreements(store)],
        "glossary": [term_item(store, t) for t in ms.terms(store)],
        "queue": {**queue_counts(store), "items": queue_items(store)},
    }


def _new_words(store, since):
    return _views()._new_words(store, since)


def _last_words(store):
    return _views()._last_words_id(store)


def _buttons(*pairs):
    return [{"label": label, "act": act} for label, act in pairs]


def page_ruling(store, rec_id, body, act):
    """Approve or reject a Ruling's pending text the page showed. A retire
    text of a pending merge is settled with the merge (MERGE_PENDING)."""
    from expnote.research import methodology_store as ms

    sent = _sent_shown(body)
    current = ruling_shown(store, rec_id)
    merger = ms.merged_into(store, rec_id)
    if merger is not None:
        raise _page_error(
            "MERGE_PENDING",
            f"the pending retire text of {rec_id} belongs to the merge into "
            f"{merger}; it is approved or rejected with that merge",
            f"approve or reject the merge on the card of {merger}",
            5,
            details={"mergedInto": merger},
            ui=_error_ui(
                "meth.error.mergePending.message",
                "meth.error.mergePending.remediation",
                {"id": rec_id, "merger": merger},
            ),
        )
    check_shown(sent, current, f"the pending text of {rec_id}")
    words = ms.page_words(
        (act,),
        shown=_buttons(("approve", "approve"), ("reject", "reject"))
        + [{"label": m, "act": "retires"} for m in current["merges"]],
        description=current["body"],
        quote=typed_words(body),
    )
    fn = ms.approve_ruling if act == "approve" else ms.reject_ruling
    fn(store, rec_id, text_id=current["textId"], by=words)
    return {"ruling": ruling_card(store, rec_id)}


# The buttons a Decision card shows besides one per option, by status (6.2).
REQUEST_OPTIONS_LABEL = "None of the above"
DECISION_BUTTONS = {
    "review": (("keep", "keep"), ("change", "change"), ("reopen", "reopen")),
    "decided": (("reopen", "reopen"),),
}


def page_decision(store, context, rec_id, body, act):
    """Answer an open Decision (`answer`), keep or change the choice of one
    under review (`keep`, `change`), reopen a decided one (`reopen`), or
    leave feedback on an open one (`request-options`). The Decisions an answer
    takes out of force (`willSupersede`) must all be among those the page showed
    (SUPERSEDE_NOT_SHOWN)."""
    from expnote.research import methodology_store as ms

    sent = _sent_shown(body)
    current = decision_shown(store, rec_id)
    if act in ("answer", "keep", "change"):
        shown_ids = sent.get("willSupersede") if isinstance(sent, dict) else None
        shown_ids = shown_ids if isinstance(shown_ids, list) else []
        missing = [i for i in current["willSupersede"] if i not in shown_ids]
        if missing:
            names = ", ".join(missing)
            raise _page_error(
                "SUPERSEDE_NOT_SHOWN",
                f"answering {rec_id} supersedes {names}, which the user decided, "
                "and the page did not show it",
                "reload the page: the Decision card names the Decisions the "
                "answer takes out of force",
                7,
                details={"supersedes": missing},
                ui=_error_ui(
                    "meth.error.supersedeNotShown.message",
                    "meth.error.supersedeNotShown.remediation",
                    {"id": rec_id, "names": names},
                ),
            )
    check_shown(sent, current, rec_id)
    statuses = {
        "answer": ("open",),
        "request-options": ("open",),
        "keep": ("review",),
        "change": ("review",),
        "reopen": ("decided", "review"),
    }
    if current["status"] not in statuses[act]:
        raise _page_error(
            "CONFLICT",
            f"{rec_id} is {current['status']}; the page's {act} acts on a "
            f"Decision that is {' or '.join(statuses[act])}",
            "reload the page",
            5,
            ui=_error_ui(
                "meth.error.decisionConflict.message",
                "meth.error.decisionConflict.remediation",
                {
                    "id": rec_id,
                    "status": current["status"],
                    "act": act,
                    "expected": " or ".join(statuses[act]),
                },
            ),
        )
    labels = {o["label"] for o in current["options"]}
    option = None
    if act in ("answer", "change"):
        option = _text_field(body, "option", required=True)
        if option not in labels:
            raise _page_error(
                "USAGE_BAD_VALUE",
                f"{option!r} is not an option the page showed for {rec_id}",
                "pick one of the options shown",
                2,
            )
        if act == "change" and option == current["chosen"]:
            raise _page_error(
                "CONFLICT",
                f"{option} is already chosen for {rec_id}; keep it instead",
                "use keep to keep the choice",
                5,
            )
    elif act == "keep":
        option = current["chosen"]
    typed = typed_words(body)
    if act == "request-options" and typed is None:
        raise _page_error(
            "USAGE_EMPTY_TEXT",
            "write a sentence explaining what the options are missing",
            "fill in the words field",
            2,
            ui={"message": _ui("meth.decision.optionFeedbackRequired")},
        )
    request_label = REQUEST_OPTIONS_LABEL
    extra_buttons = DECISION_BUTTONS.get(current["status"])
    if extra_buttons is None:
        # The audit must distinguish the built-in act from an authored option
        # that happens to have the same label.
        while request_label in labels:
            request_label += " (built-in)"
        extra_buttons = ((request_label, "request-options"),)
    buttons = {
        "answer": (option,),
        "keep": ("keep", option),
        "change": ("change", option),
        "reopen": ("reopen",),
        "request-options": (request_label,),
    }[act]
    words = ms.page_words(
        buttons,
        shown=[
            {"label": o["label"], "description": o["text"], "act": o["label"]}
            for o in current["options"]
        ]
        + _buttons(*extra_buttons)
        + [{"label": i, "act": "supersedes"} for i in current["willSupersede"]],
        description=current["question"],
        quote=typed,
    )
    if act == "reopen":
        ms.reopen_decision(store, rec_id, by=words)
    elif act == "request-options":
        ms.request_decision_options(store, rec_id, by=words)
    else:
        ms.answer_decision(store, rec_id, option, by=words)
    return {"decision": decision_card(store, context, rec_id)}


def _agreement_shown(row):
    """What an agreement card shows and sends back: {status, text, note}."""
    return {"status": row["status"], "text": row["text"], "note": row["note"]}


def _close_buttons(status, *agree):
    """The buttons of an agreement's or a term's card: `agree` (approve;
    agree and edit-agree) and reject while it is proposed, retire after."""
    if status == "proposed":
        return _buttons(*((a, a) for a in agree), ("reject", "reject"))
    return _buttons(("retire", "retire"))


def page_agreement(store, wa_id, body, act):
    """Approve a proposed working agreement, or retire one (a proposed one is
    rejected), as the page showed it."""
    from expnote.research import methodology_store as ms

    sent = _sent_shown(body)
    row = ms._agreement(store, wa_id)
    check_shown(sent, _agreement_shown(row), wa_id)
    button = act if act == "approve" or row["status"] != "proposed" else "reject"
    words = ms.page_words(
        (button,),
        shown=_close_buttons(row["status"], "approve"),
        description=row["text"],
        quote=typed_words(body),
    )
    if act == "approve":
        ms.approve_agreement(store, wa_id, expected_text=row["text"], by=words)
    else:
        ms.retire_agreement(store, wa_id, by=words)
    return {"agreement": agreement_item(store, ms._agreement(store, wa_id))}


def _term_shown(row):
    return {
        "version": row["version"],
        "status": row["status"],
        "term": row["term"],
        "definition": row["definition"],
    }


TERM_BUTTONS = ("agree", "edit-agree")


def _term_click(row, button, typed, fields=()):
    """The click on a term's card: the term as a shown item, the card's
    buttons, and the definition the card showed; for `edit-agree` the term
    and that definition, and the definition the user typed as the quote.
    `fields`: the other fields the user changed, each
    {label: "term"|"aliases", act: "typed", text: <what was typed>}."""
    from expnote.research import methodology_store as ms

    edited = button == "edit-agree"
    return ms.page_words(
        (button,),
        shown=[{"label": row["term"], "act": "term"}]
        + _close_buttons(row["status"], *TERM_BUTTONS)
        + list(fields),
        description=f"{row['term']} — {row['definition']}"
        if edited
        else row["definition"],
        quote=typed,
        topic=row["topic_id"],
    )


def _plain_text(text):
    """Text as compared for "did the user change it": line ends as `\n`,
    outer whitespace dropped."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _typed_definition(body, typed, current):
    """The definition the user typed to agree in their own wording
    (`definition`), or None. A definition equal to `current` (the one the
    page showed) after normalising line ends and stripping is not typed. It
    is the user's words, stored as typed, so a separate sentence (`words`)
    is not taken with it."""
    definition = _text_field(body, "definition")
    if definition is None or _plain_text(definition) == _plain_text(current):
        return None
    if not definition.strip():
        raise _page_error(
            "USAGE_EMPTY_TEXT", "the definition typed is empty", "type it again", 2
        )
    if typed is not None:
        raise _page_error(
            "USAGE_BAD_OPTION",
            "the definition typed is stored as the user's words; a separate "
            "sentence (words) is not taken with it",
            "send the definition alone",
            2,
        )
    return definition


def page_term(store, term_id, body, act):
    """Agree to a proposed project-level term, or retire one (a proposed one
    is rejected), as the page showed it. Agreeing with `definition` (the
    user's own wording) is the button `edit-agree`: the typed text becomes
    the definition and is stored as the user's words, as typed."""
    from expnote.research import methodology_store as ms

    sent = _sent_shown(body)
    typed = typed_words(body)
    row = ms._term(store, term_id)
    if act == "agree":
        definition = _typed_definition(body, typed, row["definition"])
    else:
        _no_definition(body, act)
        definition = None
    if row["topic_id"] is not None:
        raise _page_error(
            "USAGE_BAD_OPTION",
            f"{term_id} is a term of topic {row['topic_id']}; the methodology "
            "glossary holds project-level terms",
            "agree to it on the topic page",
            2,
        )
    check_shown(sent, _term_shown(row), term_id)
    if definition is not None:
        button = "edit-agree"
    elif act == "agree" or row["status"] != "proposed":
        button = act
    else:
        button = "reject"
    words = _term_click(row, button, definition if definition is not None else typed)
    if act == "agree":
        ms.agree_term(
            store,
            term_id,
            expected_version=row["version"],
            by=words,
            definition=definition,
        )
    else:
        ms.retire_term(store, term_id, by=words)
    return {"term": term_item(store, ms._term(store, term_id))}


def topic_term_close(store, term_id, body, act):
    """Reject a proposed term (`reject`) or retire an agreed one (`retire`)
    from the topic page's glossary, a project-level term or the topic's, as
    the page showed it (`shown`: {version, status, term, definition}; a
    stale card is PAGE_STALE, nothing written). The click is one
    `user_words(kind='page')` row, carried by the term's record event, as
    on the methodology page; `reason` is the retired term's note (by
    default "rejected by the user" for a reject)."""
    from expnote.research import methodology_store as ms

    _no_definition(body, act)
    sent = _sent_shown(body)
    reason = body.get("reason")
    if reason is not None and not isinstance(reason, str):
        from expnote.research.web_routes import _bad_value

        raise _bad_value("reason must be text")
    row = ms._term(store, term_id)
    check_shown(sent, _term_shown(row), term_id)
    status = "proposed" if act == "reject" else "agreed"
    if row["status"] != status:
        raise _page_error(
            "CONFLICT",
            f"{term_id} is {row['status']}; {act} acts on a term that is {status}",
            "reload the page",
            5,
        )
    since = _last_words(store)
    words = _term_click(row, act, typed_words(body))
    note = (reason or "").strip() or ("rejected by the user" if act == "reject" else "")
    ms.retire_term(store, term_id, by=words, reason=note)
    return {
        "term": term_item(store, ms._term(store, term_id)),
        "words": _new_words(store, since),
    }


def _no_definition(body, act):
    """A term is given the user's own definition only by agreeing to it:
    `definition` sent to reject or retire one is refused, not dropped."""
    if body.get("definition") is not None:
        raise _page_error(
            "USAGE_BAD_OPTION",
            f"a definition is given only by agreeing to a term, not by {act}",
            "agree to the term in your wording, or send the request without "
            "a definition",
            2,
        )


# The characters JavaScript's String.prototype.trim removes: WhiteSpace (tab, VT, FF,
# space, no-break space, the other Unicode Zs spaces, the byte order mark) and
# LineTerminator (LF, CR, U+2028, U+2029). U+0085 and U+001C..U+001F are not among them.
_JS_TRIM = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
    "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _split_aliases(text):
    """The alias list the topic page sends from the aliases field as typed
    (`splitAliases` in discussions.js): split at `,` and `;` and at their
    full-width forms U+FF0C and U+FF1B, each part trimmed of the characters
    JavaScript's `trim` removes, empty parts dropped. Repeated aliases stay
    repeated."""
    parts = (part.strip(_JS_TRIM) for part in re.split("[,\uff0c;\uff1b]", text))
    return [part for part in parts if part]


def _typed_term_fields(before, body):
    """What the user changed on the topic page's "edit and agree" form, each
    compared with the term as stored (as the glossary normalises it):
    (definition typed or None, [{label, act: "typed", text}] for a changed
    term and aliases). The term's text is as sent; the aliases' text is
    `aliasesText`, the text exactly as typed, when the page sends it beside
    the parsed list, and otherwise the list sent joined with ", ". An
    `aliasesText` that `_split_aliases` does not split into exactly the
    `aliases` sent, element by element and before the glossary normalises
    either, is USAGE_BAD_VALUE."""
    from expnote.research import glossary
    from expnote.research.web_routes import _bad_value

    definition = body.get("definition")
    if isinstance(definition, str) and _plain_text(definition) == _plain_text(
        before["definition"]
    ):
        definition = None
    fields = []
    term = body.get("term")
    if term is not None and not (
        isinstance(term, str) and " ".join(term.split()) == before["term"]
    ):
        fields.append({"label": "term", "act": "typed", "text": term})
    aliases = body.get("aliases")
    typed_aliases = body.get("aliasesText")
    if typed_aliases is not None and not isinstance(typed_aliases, str):
        raise _bad_value("aliasesText must be text")
    if aliases is not None:
        new_term = (
            " ".join(term.split())
            if isinstance(term, str) and term.strip()
            else before["term"]
        )
        if typed_aliases is not None:
            parsed = _split_aliases(typed_aliases)
            if aliases != parsed:
                raise _bad_value(
                    f"aliasesText {typed_aliases!r} splits into the aliases {parsed}, "
                    "not into the aliases sent; send the list the text was split into"
                )
        current = json.loads(before["aliases_json"] or "[]")
        if glossary._aliases(aliases, new_term) != current:
            text = typed_aliases
            if text is None:
                text = aliases if isinstance(aliases, str) else ", ".join(aliases)
            fields.append({"label": "aliases", "act": "typed", "text": text})
    return definition, fields


def record_term_click(store, before, button, definition=None, fields=()):
    """The user's agreement to a term on the topic page, after the glossary
    wrote it: `user_words(kind='page')` (the term and its definition as the
    page showed them, the card's buttons, the button pressed and, for
    `edit-agree`, the definition the user typed as the quote and the other
    fields typed, `fields`), cited by the term's `words_id` and by an
    `agree` record event. Returns the words as
    `methodology show` lists them."""
    from expnote.research import methodology_store as ms

    words = _term_click(before, button, definition, fields)
    words_id = ms.record_words(store, words)
    store.conn.execute(
        "UPDATE glossary_terms SET words_id=? WHERE id=?", (words_id, before["id"])
    )
    ms._event(
        store,
        before["id"],
        "agree",
        "web",
        words_id=words_id,
        before=before,
        after=ms._term(store, before["id"]),
    )
    return _views().words_view(ms.words(store, words_id))


def page_round_close(store, topic, body):
    """The user closes the topic's open round on the page. `round` is the
    open round the page showed (PAGE_STALE when another round is open or
    none); `note` the round's close note; `words` a sentence the user typed,
    stored as typed. The click is `user_words(kind='page')`, which the round's
    `close_words` points at."""
    from expnote.research import methodology_store as ms

    store.get("discussion_topics", topic)
    shown_round = body.get("round")
    if not isinstance(shown_round, int) or isinstance(shown_round, bool):
        raise _page_error(
            "USAGE_MISSING_OPTION",
            "round (the number of the open round the page showed) is required",
            "reload the page and close the round again",
            2,
        )
    note = _text_field(body, "note") or ""
    open_no = store.open_round_no(topic)
    if open_no != shown_round:
        raise _page_error(
            "PAGE_STALE",
            f"round #{shown_round} is not the open round of {topic} "
            + (f"(round #{open_no} is)" if open_no is not None else "(none is open)"),
            "reload the page",
            5,
            details={"shown": shown_round, "current": open_no},
        )
    words = ms.page_words(
        ("close",),
        shown=[{"label": "close", "description": f"#{shown_round}", "act": "close"}],
        quote=typed_words(body),
    )
    row = ms.close_round(store, topic, by=words, note=note)
    return {
        "round": row,
        "openDecisions": discussions.carried_decisions(store, topic, row["round_no"]),
        "words": round_close_words(store, row),
    }


ACTION_FIELDS = (
    ("label", "label", str),
    ("delivers", "delivers", str),
    ("needsText", "needs_text", bool),
    ("ordinal", "ordinal", int),
    ("enabled", "enabled", bool),
)


def _action_fields(current, key):
    """The fields of option `key` as the page showed them, one shown item
    each ({label: "<key>.<field>", description: the value, JSON for a
    number or a boolean}); for a key the list does not hold, the new option
    the user named ({label: key, act: "new"})."""
    shown = next((a for a in current if a["key"] == key), None)
    if shown is None:
        return [{"label": key, "act": "new"}]
    return [
        {
            "label": f"{key}.{name}",
            "description": value if isinstance(value, str) else json.dumps(value),
        }
        for name, value in shown.items()
        if name != "key"
    ]


def page_batch_action(store, body):
    """Add or change an option of the publish dialog. `shownActions` is the
    option list the page showed (`GET …/methodology/batch-actions`, every
    option with its fields), which must equal the list now
    (BATCH_ACTIONS_CHANGED otherwise). The click stores the button `set`,
    the options listed, the fields of the option changed as shown, and, as
    the user's words, the new label typed (else the sentence typed)."""
    from expnote.research import methodology_store as ms
    from expnote.research.web_routes import _bad_value

    mc = _views()
    key = _text_field(body, "key", required=True)
    changes = {}
    for name, column, kind in ACTION_FIELDS:
        value = body.get(name)
        if value is None:
            continue
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise _bad_value(f"{name} must be {kind.__name__}")
        changes[column] = value
    shown = _sent_shown(body, "shownActions")
    current = [
        mc._action_view(r) for r in ms.batch_actions(store, include_disabled=True)
    ]
    if json.dumps(shown, sort_keys=True) != json.dumps(current, sort_keys=True):
        raise _page_error(
            "BATCH_ACTIONS_CHANGED",
            "the dialog's options changed since the page was loaded",
            "reload the page and change the option again",
            5,
        )
    typed = typed_words(body)
    if "label" in changes and typed is not None:
        raise _page_error(
            "USAGE_BAD_OPTION",
            "the label typed is stored as the user's words; a separate "
            "sentence (words) is not taken with it",
            "send the label alone",
            2,
        )
    words = ms.page_words(
        ("set", key),
        shown=_buttons(("set", "set"))
        + [{"label": a["key"], "description": a["label"]} for a in current]
        + _action_fields(current, key),
        quote=changes.get("label", typed),
    )
    row = ms.set_batch_action(store, key, by=words, **changes)
    return {
        "action": mc._action_view(row),
        "actions": [
            mc._action_view(r) for r in ms.batch_actions(store, include_disabled=True)
        ],
    }


def _source_not_served(ref_id, why):
    return _page_error(
        "SOURCE_NOT_SERVED",
        f"source reference {ref_id} is not a markdown file this page serves: {why}",
        "open the source from its record; only registered markdown files are shown",
        3,
        ui=_error_ui(
            "meth.error.sourceNotServed.message",
            "meth.error.sourceNotServed.remediation",
            {"ref": ref_id, "why": why},
        ),
    )


# The page shows a markdown source up to this many bytes; a larger file is
# refused (SOURCE_TOO_LARGE) before it is read.
MARKDOWN_SOURCE_LIMIT = 2 * 1024 * 1024


def _source_too_large(ref_id, size):
    return _page_error(
        "SOURCE_TOO_LARGE",
        f"the markdown file of source {ref_id} is {size} bytes; the page shows "
        f"files up to {MARKDOWN_SOURCE_LIMIT} bytes (2 MiB)",
        "open the file itself, or cite a smaller file",
        2,
        {"size": size, "limit": MARKDOWN_SOURCE_LIMIT},
        ui=_error_ui(
            "meth.error.sourceTooLarge.message",
            "meth.error.sourceTooLarge.remediation",
            {"ref": ref_id, "size": size, "limit": MARKDOWN_SOURCE_LIMIT},
        ),
    )


def markdown_source(store, ref_id):
    """(row, path, bytes) of the registered markdown source `ref_id`. Only a
    live markdown reference is served, from the absolute path registered when
    it was linked, and only while that path leads to the same regular file
    (no symbolic link on the way) and holds at most `MARKDOWN_SOURCE_LIMIT`
    bytes: any other id, kind or path is refused."""
    import os
    from pathlib import Path

    from expnote.research import methodology_store as ms

    if not re.fullmatch(r"[0-9]{1,18}", ref_id):
        raise _source_not_served(ref_id, "not a reference number")
    row = store.conn.execute(
        "SELECT * FROM source_refs WHERE ref_id=?", (int(ref_id),)
    ).fetchone()
    if row is None:
        raise _source_not_served(ref_id, "no such reference")
    row = dict(row)
    if row["kind"] != "markdown" or row["removed_at"]:
        raise _source_not_served(
            ref_id, "removed" if row["removed_at"] else f"a {row['kind']} source"
        )
    path = Path(row["location"] or "")
    if not (
        path.is_absolute()
        and path.suffix.lower() == ".md"
        and str(path) in (row["target"], ms.kept_location(row))
        and os.path.realpath(path) == str(path)
    ):
        raise _source_not_served(ref_id, "the registered path does not lead to it")
    try:
        size = os.stat(path).st_size
    except OSError:
        size = 0  # a missing or unreadable file gets its own error from `_read`
    if size > MARKDOWN_SOURCE_LIMIT:
        raise _source_too_large(ref_id, size)
    raw = ms._read(path)
    if raw is None:
        raise _page_error(
            "SOURCE_MISSING",
            f"the markdown file of source {ref_id} is missing: {path}",
            "the agent cites the file again (source refresh) or removes it",
            3,
            ui=_error_ui(
                "meth.error.sourceMissing.message",
                "meth.error.sourceMissing.remediation",
                {"ref": ref_id, "path": str(path)},
            ),
        )
    if len(raw) > MARKDOWN_SOURCE_LIMIT:
        raise _source_too_large(ref_id, len(raw))
    return row, path, raw


def file_source(store, ref_id):
    """(row, relpath, bytes) of the live `file` source `ref_id`, read through
    its registered external root: no path outside the root and no symbolic
    link on the way, at most `MARKDOWN_SOURCE_LIMIT` bytes, UTF-8 text without
    NUL bytes. Any other id, kind or file is refused."""
    import os

    from expnote.path_guard import (
        NotRegularFileError,
        UnreadableFileError,
    )
    from expnote.research import external_roots

    if not re.fullmatch(r"[0-9]{1,18}", ref_id):
        raise _source_not_served(ref_id, "not a reference number")
    row = store.conn.execute(
        "SELECT * FROM source_refs WHERE ref_id=?", (int(ref_id),)
    ).fetchone()
    if row is None:
        raise _source_not_served(ref_id, "no such reference")
    row = dict(row)
    if row["kind"] != "file" or row["removed_at"]:
        raise _source_not_served(
            ref_id, "removed" if row["removed_at"] else f"a {row['kind']} source"
        )

    def unavailable(code, why, status=3):
        return _page_error(
            code,
            f"the file of source {ref_id} cannot be shown: {why}",
            "the user checks the registered root (`expnote project mount list`); "
            "the agent cites the file again or removes the source",
            status,
        )

    try:
        _, fd, rel = external_roots.open_file_ref_fd(row["target"])
    except ResearchError as error:
        reason = {
            "EXTERNAL_ROOT_UNKNOWN": "its external root is not registered",
            "EXTERNAL_ROOT_REFUSED": "its external root is no longer valid",
            "FILE_REF_OUTSIDE_ROOT": "the target leaves its root or crosses a link",
            "FILE_REF_INVALID": "the target is not a valid file reference",
            "CONFIG_INVALID": "the external roots configuration is unreadable",
        }.get(error.code, "the target is unavailable")
        raise unavailable("SOURCE_MISSING", reason) from None
    except NotRegularFileError:
        raise unavailable("SOURCE_NOT_SERVED", "it is not a regular file") from None
    except UnreadableFileError:
        raise unavailable("SOURCE_NOT_SERVED", "it cannot be read") from None
    if fd is None:
        raise unavailable("SOURCE_MISSING", "it is missing")
    with os.fdopen(fd, "rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        if size > MARKDOWN_SOURCE_LIMIT:
            raise _page_error(
                "SOURCE_FILE_TOO_LARGE",
                f"the file of source {ref_id} is {size} bytes; the page shows "
                f"files up to {MARKDOWN_SOURCE_LIMIT} bytes (2 MiB)",
                "open the file itself, or cite a smaller file",
                2,
                {"size": size, "limit": MARKDOWN_SOURCE_LIMIT},
            )
        raw = handle.read(MARKDOWN_SOURCE_LIMIT + 1)  # a file that grew meanwhile
    if len(raw) > MARKDOWN_SOURCE_LIMIT:
        raise _page_error(
            "SOURCE_FILE_TOO_LARGE",
            f"the file of source {ref_id} is over {MARKDOWN_SOURCE_LIMIT} bytes "
            "(2 MiB)",
            "open the file itself, or cite a smaller file",
            2,
            {"size": len(raw), "limit": MARKDOWN_SOURCE_LIMIT},
        )
    try:
        if b"\0" in raw:
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "NUL byte")
        raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _page_error(
            "SOURCE_NOT_TEXT",
            f"the file of source {ref_id} is not UTF-8 text",
            "open the file itself; the page shows text files only",
            2,
        ) from None
    return row, rel, raw


# ---- the blueprint page (spec 4) ------------------------------------------------


def _blueprint_invalid(message):
    return ResearchError("BLUEPRINT_INVALID", message, exit_code=2)


def _blueprint_shown(store, body):
    """Require the `shown` dict and check it against the live blueprint."""
    from expnote.research import methodology_blueprint as mb

    shown = body.get("shown")
    if not isinstance(shown, dict):
        raise _page_error(
            "PAGE_SHOWN_REQUIRED",
            "shown (what the page showed) is required",
            "reload the page and act again",
            2,
            ui=_error_ui(
                "meth.error.pageShownRequired.message",
                "meth.error.pageShownRequired.remediation",
                {"key": "shown"},
            ),
        )
    approved = mb.current_approved(store)
    proposal = mb.current_proposal(store)
    current_version = approved.get("approved_version") if approved else None
    proposal_revision = proposal.get("seq") if proposal else None

    def matches(actual, *keys):
        # Check every supplied spelling. JSON true and 1.0 compare equal to 1.
        values = [shown[key] for key in keys if key in shown] or [None]
        return all(type(v) is type(actual) and v == actual for v in values)

    if not matches(current_version, "currentVersion", "current_version") or not matches(
        proposal_revision, "proposalRevision", "proposal_revision"
    ):
        current = {
            "currentVersion": current_version,
            "current_version": current_version,
            "proposalRevision": proposal_revision,
            "proposal_revision": proposal_revision,
        }
        raise _page_error(
            "PAGE_STALE",
            "the blueprint changed since the page was loaded",
            "reload the blueprint and try again",
            5,
            details={"shown": shown, "current": current},
            ui=_error_ui(
                "meth.error.pageStale.message",
                "meth.error.pageStale.remediation",
                {"what": "the blueprint"},
            ),
        )
    return shown


def _blueprint_proposal_description(proposal):
    if proposal:
        reason = (proposal.get("reason") or "").strip()
        if reason:
            return reason
        return f"Blueprint proposal revision {proposal.get('seq')}"
    return "Blueprint proposal"


def _blueprint_comment_entry(entry):
    if not isinstance(entry, dict):
        raise _blueprint_invalid("each blueprint comment is a mapping")
    kind = entry.get("targetKind", entry.get("target_kind"))
    key = entry.get("targetKey", entry.get("target_key"))
    if kind is None and key is None:
        if "stepKey" in entry or "step_key" in entry:
            kind = "step"
            key = entry.get("stepKey", entry.get("step_key"))
        elif "recordId" in entry or "record_id" in entry:
            kind = "record"
            key = entry.get("recordId", entry.get("record_id"))
    text = entry.get("body", entry.get("text"))
    if not isinstance(kind, str) or not isinstance(key, str) or not key.strip():
        raise _blueprint_invalid(
            "a blueprint comment names targetKind and targetKey (or stepKey/recordId)"
        )
    if not isinstance(text, str) or not text.strip():
        raise _blueprint_invalid("a blueprint comment needs a body")
    return kind, key.strip(), text


def _blueprint_controls():
    return [
        {"label": "Approve", "act": "approve"},
        {"label": "Reject", "act": "reject"},
    ]


def _edit_blueprint_proposal(store, body, *, author="gui", reason="", words_id=None):
    """Apply page edits/moves, refusing malformed JSON as BLUEPRINT_INVALID."""
    from expnote.research import methodology_blueprint as mb

    try:
        return mb.edit_proposal(
            store,
            edits=body.get("edits"),
            moves=body.get("moves"),
            author=author,
            reason=reason,
            words_id=words_id,
        )
    except ResearchError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise _blueprint_invalid(
            f"malformed blueprint edits or moves: {error}"
        ) from error


def _validate_blueprint_body_collections(body, *, check_comments=False):
    if "edits" in body and body["edits"] is not None:
        if not isinstance(body["edits"], (dict, list)):
            raise _blueprint_invalid("edits must be an object or list")
    if "moves" in body and body["moves"] is not None:
        if not isinstance(body["moves"], (dict, list)):
            raise _blueprint_invalid("moves must be an object or list")
    if check_comments and "comments" in body and body["comments"] is not None:
        if not isinstance(body["comments"], list):
            raise _blueprint_invalid("comments must be a list")


def page_blueprint_approve(store, context, body):
    from expnote.research import methodology_blueprint as mb
    from expnote.research import methodology_store as ms

    _blueprint_shown(store, body)
    _validate_blueprint_body_collections(body, check_comments=True)
    typed = typed_words(body)
    proposal = mb.current_proposal(store)
    if proposal is None:
        # A version must wait as a proposal before it is approved, edits or not.
        raise mb._err(
            "BLUEPRINT_NO_PROPOSAL",
            "no blueprint proposal is waiting",
            remediation="start a proposal first, then approve it",
            exit_code=2,
        )
    words = ms.page_words(
        ("Approve",),
        shown=_blueprint_controls(),
        description=_blueprint_proposal_description(proposal),
        quote=typed,
    )
    words_id = ms.record_words(store, words)
    edits = body.get("edits")
    moves = body.get("moves")
    if edits or moves:
        edited = _edit_blueprint_proposal(
            store, body, author="gui", words_id=words_id
        )
        target = edited["versionId"]
    else:
        target = proposal["version_id"] if proposal else None
    approved = mb.approve_blueprint(store, target, words_id=words_id, actor="gui")
    comments = body.get("comments")
    if comments:
        for entry in comments:
            kind, key, text = _blueprint_comment_entry(entry)
            mb.add_comment(
                store,
                target_kind=kind,
                target_key=key,
                body=text,
                words_id=words_id,
                version_id=approved["version_id"],
            )
    return mb.build_blueprint_payload(
        store, context=context, include_decision_cards=True
    )


def page_blueprint_reject(store, context, body):
    from expnote.research import methodology_blueprint as mb
    from expnote.research import methodology_store as ms

    _blueprint_shown(store, body)
    typed = typed_words(body)
    proposal = mb.current_proposal(store)
    words = ms.page_words(
        ("Reject",),
        shown=_blueprint_controls(),
        description=_blueprint_proposal_description(proposal),
        quote=typed,
    )
    words_id = ms.record_words(store, words)
    mb.reject_blueprint(
        store, proposal["version_id"] if proposal else None,
        words_id=words_id, actor="gui",
    )
    return mb.build_blueprint_payload(
        store, context=context, include_decision_cards=True
    )


def page_blueprint_proposal(store, context, body):
    from expnote.research import methodology_blueprint as mb
    from expnote.research import methodology_store as ms

    _blueprint_shown(store, body)
    _validate_blueprint_body_collections(body)
    typed = typed_words(body)
    reason = _text_field(body, "reason")
    words_id = None
    if typed is not None:
        words = ms.page_words(
            ("Propose",),
            shown=[{"label": "Propose", "act": "propose"}],
            description=_blueprint_proposal_description(mb.current_proposal(store)),
            quote=typed,
        )
        words_id = ms.record_words(store, words)
    _edit_blueprint_proposal(
        store,
        body,
        author="gui",
        reason=reason or "",
        words_id=words_id,
    )
    return mb.build_blueprint_payload(
        store, context=context, include_decision_cards=True
    )


def _page_blueprint_comment(store, context, kind, key, body, description):
    from expnote.research import methodology_blueprint as mb
    from expnote.research import methodology_store as ms

    _blueprint_shown(store, body)
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise _blueprint_invalid("a blueprint comment needs a body")
    words = ms.page_words(
        ("Comment",),
        shown=[{"label": "Comment", "act": "comment"}],
        description=description,
        quote=text,
    )
    words_id = ms.record_words(store, words)
    mb.add_comment(
        store,
        target_kind=kind,
        target_key=key,
        body=text,
        words_id=words_id,
    )
    return mb.build_blueprint_payload(
        store, context=context, include_decision_cards=True
    )


def page_blueprint_step_comment(store, context, step_key, body):
    return _page_blueprint_comment(
        store,
        context,
        "step",
        step_key,
        body,
        f"Blueprint step {step_key}",
    )


def page_blueprint_record_comment(store, context, record_id, body):
    return _page_blueprint_comment(
        store,
        context,
        "record",
        record_id,
        body,
        f"Blueprint record {record_id}",
    )


def _blueprint_diff_ref(store, value, option):
    """Resolve a Blueprint diff ref or refuse an unknown one explicitly."""
    from expnote.research import methodology_blueprint as mb

    ref = mb.parse_public_version_ref(value)
    if ref is None or ref == "baseline":
        return ref
    if mb._resolve_version(store, ref, public=True) is None:
        if ref == "proposal":
            raise _page_error(
                "BLUEPRINT_NO_PROPOSAL",
                "no Blueprint proposal is waiting",
                "propose a Blueprint first",
                5,
            )
        raise ResearchError(
            "BLUEPRINT_VERSION_NOT_FOUND",
            f"{option} {value!r} names no Blueprint version",
            exit_code=3,
            remediation="pass an approved version number (1, 2, ...), "
            "current, proposal or baseline",
        )
    return ref


def methodology_router(service):
    """`/api/research/projects/{p}/methodology`: the page payload, a record
    (`show`), a Decision's trace, a markdown source, the publish dialog's
    options, and the user's acts on the page."""
    import hashlib

    from expnote.research import methodology_store as ms
    from expnote.research.web_routes import _guarded, _json_body, _ok

    router = APIRouter(prefix="/api/research/projects/{project_id}/methodology")

    @router.get("")
    @_guarded("methodology")
    def page(project_id: str):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            return _ok("methodology", methodology_payload(store, context))

    @router.get("/records/{ident}")
    @_guarded("methodology show")
    def record(project_id: str, ident: str):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            data = _views().show_record(store, context, ident)
            if data["record"]["kind"] == "decision":
                from expnote.research.annotation_links import sources_for

                data["annotationSources"] = sources_for(store, "recordId", ident)
            if data["record"]["kind"] == "annotation":
                # The page shows an annotation with its thread.
                data["replies"] = [
                    agent_products.with_author(dict(r)) for r in store.conn.execute(
                        "SELECT * FROM annotation_replies WHERE annotation_id=? "
                        "ORDER BY created_at, reply_id",
                        (data["record"]["id"],),
                    )
                ]  # fmt: skip
            return _ok("methodology show", data)

    @router.get("/trace/{ident}")
    @_guarded("methodology trace")
    def trace(project_id: str, ident: str, depth: int = 1):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            return _ok(
                "methodology trace", _views().trace_data(store, context, ident, depth)
            )

    @router.get("/map")
    @_guarded("methodology map")
    def generated_map(
        project_id: str, with_sources: bool = False, include_all: bool = False
    ):
        from expnote.research import methodology_adopt as adopt
        from expnote.research import methodology_map

        open_project(project_id)
        with _preview_store(project_id) as store:
            data = methodology_map.build(
                store, include_all=include_all, with_sources=with_sources
            )
            # The older maps and the roadmap are an adopted project's archive;
            # a project that is not adopted has none.
            data["adopted"] = adopt.adopted(store)
            data["archive"] = (
                methodology_map.archive(store) if data["adopted"] else None
            )
            return _ok("methodology map", data)

    @router.get("/sources/{ref_id}/view")
    @_guarded("methodology source view")
    def source_file(project_id: str, ref_id: str, request: Request):
        service.authorize_loopback(request)
        open_project(project_id)
        with _preview_store(project_id) as store:
            kind = store.conn.execute(
                "SELECT kind FROM source_refs WHERE ref_id=?",
                (int(ref_id) if ref_id.isdecimal() and len(ref_id) < 19 else -1,),
            ).fetchone()
            if kind is not None and kind[0] == "file":
                row, rel, raw = file_source(store, ref_id)
                path = row["target"]
                text = raw.decode("utf-8")
                if rel.lower().endswith((".md", ".markdown")):
                    with service.view(project_id) as view:
                        html = render_discussion(
                        text, view, store,
                        attached=attachments.text_files(
                            view, hashlib.sha256(raw).hexdigest()
                        ),
                    )  # fmt: skip
                else:
                    html = f'<pre class="m-source-text">{escape(text)}</pre>'
            else:
                row, path, raw = markdown_source(store, ref_id)
                with service.view(project_id) as view:
                    text = raw.decode("utf-8", errors="replace")
                    html = render_discussion(
                        text, view, store,
                        attached=attachments.text_files(
                            view, hashlib.sha256(raw).hexdigest()
                        ),
                    )  # fmt: skip
            sha = hashlib.sha256(raw).hexdigest()
        return _ok(
            "methodology source view",
            {
                "ref": row["ref_id"],
                "kind": row["kind"],
                "rec": row["rec_id"],
                "title": row["title"],
                "anchor": row["anchor"],
                "path": str(path),
                "state": "ok" if sha == row["content_sha256"] else "changed",
                "sha256": sha,
                "linkedSha256": row["content_sha256"],
                "html": html,
            },
        )

    @router.get("/batch-actions")
    @_guarded("methodology batch-actions")
    def batch_actions(project_id: str):
        with _preview_store(project_id) as store:
            return _ok(
                "methodology batch-actions",
                {
                    "actions": [
                        _views()._action_view(r)
                        for r in ms.batch_actions(store, include_disabled=True)
                    ]
                },
            )

    async def act(request, project_id, name, change):
        service.authorize_write(request)
        body = await _json_body(request)

        def run(store, context):
            since = _last_words(store)
            data = change(store, context, body)
            return {**data, "words": _new_words(store, since)}

        try:
            result = _write(
                project_id, True, run, actor="gui", audit=f"methodology page {name}"
            )
        except sqlite3.IntegrityError as error:
            discussions.translate_integrity(error)
        service.invalidate(project_id)
        return _ok("methodology " + name, result.data, warnings=result.warnings)

    def post(path, name, change):
        async def endpoint(project_id: str, ident: str, request: Request):
            try:
                return await act(
                    request, project_id, name, lambda s, c, b: change(s, c, b, ident)
                )
            except ResearchError as error:
                return _fail("methodology " + name, error)

        router.add_api_route(path, endpoint, methods=["POST"])

    for verb in ("approve", "reject"):
        post(
            f"/rulings/{{ident}}/{verb}",
            f"ruling {verb}",
            lambda s, c, b, i, v=verb: page_ruling(s, i, b, v),
        )
    for verb in ("answer", "keep", "change", "reopen", "request-options"):
        post(
            f"/decisions/{{ident}}/{verb}",
            f"decision {verb}",
            lambda s, c, b, i, v=verb: page_decision(s, c, i, b, v),
        )
    for verb in ("approve", "retire"):
        post(
            f"/agreements/{{ident}}/{verb}",
            f"agreement {verb}",
            lambda s, c, b, i, v=verb: page_agreement(s, i, b, v),
        )
    for verb in ("agree", "retire"):
        post(
            f"/glossary/{{ident}}/{verb}",
            f"glossary {verb}",
            lambda s, c, b, i, v=verb: page_term(s, i, b, v),
        )

    @router.post("/batch-actions")
    async def set_batch_action(project_id: str, request: Request):
        try:
            return await act(
                request,
                project_id,
                "batch-actions set",
                lambda s, c, b: page_batch_action(s, b),
            )
        except ResearchError as error:
            return _fail("methodology batch-actions set", error)

    # ---- blueprint page (spec 4) -------------------------------------------

    @router.get("/blueprint")
    def blueprint_view(project_id: str):
        from expnote.research import methodology_blueprint as mb

        try:
            context = open_project(project_id)
            with _preview_store(project_id) as store:
                return _ok(
                    "methodology blueprint",
                    mb.build_blueprint_payload(
                        store, context=context, include_decision_cards=True
                    ),
                )
        except ResearchError as error:
            return _fail("methodology blueprint", error)

    @router.get("/blueprint/versions/{version}")
    def blueprint_version_view(project_id: str, version: int):
        from expnote.research import methodology_blueprint as mb

        try:
            open_project(project_id)
            with _preview_store(project_id) as store:
                return _ok(
                    "methodology blueprint version",
                    mb.build_historical_version(store, version),
                )
        except ResearchError as error:
            return _fail("methodology blueprint version", error)

    @router.get("/blueprint/diff")
    def blueprint_diff_view(
        project_id: str,
        from_ref: str | None = Query(None, alias="from"),
        to_ref: str | None = Query(None, alias="to"),
    ):
        from expnote.research import methodology_blueprint as mb

        try:
            open_project(project_id)
            with _preview_store(project_id) as store:
                return _ok(
                    "methodology blueprint diff",
                    mb.diff_versions(
                        store,
                        from_ref=_blueprint_diff_ref(store, from_ref, "from"),
                        to_ref=_blueprint_diff_ref(store, to_ref, "to"),
                    ),
                )
        except ResearchError as error:
            return _fail("methodology blueprint diff", error)

    def blueprint_post(path, name, change):
        async def endpoint(project_id: str, request: Request):
            try:
                return await act(
                    request, project_id, name, lambda s, c, b: change(s, c, b)
                )
            except ResearchError as error:
                return _fail("methodology " + name, error)

        router.add_api_route(path, endpoint, methods=["POST"])

    blueprint_post("/blueprint/approve", "blueprint approve", page_blueprint_approve)
    blueprint_post("/blueprint/reject", "blueprint reject", page_blueprint_reject)
    blueprint_post(
        "/blueprint/proposal", "blueprint proposal", page_blueprint_proposal
    )

    @router.post("/blueprint/steps/{step_key}/comments")
    async def blueprint_step_comment(
        project_id: str, step_key: str, request: Request
    ):
        try:
            return await act(
                request,
                project_id,
                "blueprint step comment",
                lambda s, c, b: page_blueprint_step_comment(s, c, step_key, b),
            )
        except ResearchError as error:
            return _fail("methodology blueprint step comment", error)

    @router.post("/blueprint/records/{record_id}/comments")
    async def blueprint_record_comment(
        project_id: str, record_id: str, request: Request
    ):
        try:
            return await act(
                request,
                project_id,
                "blueprint record comment",
                lambda s, c, b: page_blueprint_record_comment(s, c, record_id, b),
            )
        except ResearchError as error:
            return _fail("methodology blueprint record comment", error)

    return router


def _overview_view(project_id, context):
    """A view for an Overview write: reuse the index as-is, building it
    only when it does not exist yet."""
    from expnote.research.view import open_view

    try:
        return open_view(project_id, context=context, refresh=False)
    except ResearchError as error:
        if error.code != "INDEX_MISSING":
            raise
        return open_view(project_id, context=context, refresh=True)


def _make_mutate(service):
    """The single discussion write pipeline: authorize_write -> adoption
    refusal -> body parse -> `_write` (audit) -> invalidate. Both the
    discussions router and the Overview documents router register their
    write routes through the mutate it returns."""
    from expnote.research.web_routes import _bad_value, _expected_version, _ok

    async def mutate(request, project_id, action, ident):
        service.authorize_write(request)
        # 5.6: an adopted project's old map, decision, main, review and
        # confirmation writes are retired; the read endpoints keep working.
        from expnote.research import methodology_adopt as adopt

        adopt.refuse_endpoint(project_id, action)
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            raise _bad_value("expected JSON object") from None
        if not isinstance(body, dict):
            raise _bad_value("expected JSON object")
        # A retired write that depends on the body (an approval sent as a
        # topic comment) is refused once the body is read.
        adopt.refuse_page_write(project_id, action, body)

        if action in {"annotate", "asks", "review", "publish", "send-now", "recall"}:
            discussions.prepare_store(open_project(project_id), actor="gui")

        def change(store, context, decisions=None):
            nonlocal ident
            if action in {"annotate", "asks", "review"}:
                ident = store.get("discussion_docs", ident)["doc_id"]
            if action in {"map-comment", "map-rule"}:
                topic, node_id = ident
                nodes = discussions.map_read(store, context, topic)["nodes"]
                if not any(n["node_id"] == node_id for n in nodes):
                    raise _bad_value("unknown map node")
                current = discussions.open_round(store, topic)
                if action == "map-comment":
                    text = body.get("body")
                    if not isinstance(text, str) or not text.strip():
                        raise _bad_value("nonempty body required")
                    reserved = store.reserve_annotation("topic", topic)
                    row = dict(
                        **reserved,
                        topic_id=topic,
                        target=f"map:{node_id}",
                        round_no=current["round_no"],
                        kind="comment",
                        origin="ui",
                        visibility="published",
                        status="open",
                        user_rev=store.next_user_rev(),
                        body=text,
                        anchor_json="{}",
                        author_type="user",
                        author_id="gui",
                        created_at=now_iso(),
                        updated_at=now_iso(),
                        published_at=now_iso(),
                    )
                    store.insert("annotations", row)
                    store.event(
                        "annotation", row["id"], "create", None, row, actor="gui"
                    )
                    created = store.get("annotations", row["id"])
                    return {"annotation": agent_products.with_author(created)}
                from expnote.research.decision_store import SCOPES

                effect = body.get("effect", "ruled")
                scope = body.get("scope", "research")
                if effect not in ("ruled", "rejected", "parked") or scope not in SCOPES:
                    raise _bad_value("invalid map ruling effect or scope")
                text = body.get("decided", body.get("body", ""))
                if not isinstance(text, str) or not text.strip():
                    raise _bad_value("nonempty decided text required")
                layers = context.profile.decision_layers
                layer = body.get("layer") or (
                    "methodology"
                    if not layers or "methodology" in layers
                    else layers[0]
                )
                if layers and layer not in layers:
                    raise _bad_value("unknown decision layer")
                supersedes = body.get("supersedes", [])
                if not isinstance(supersedes, list) or not all(
                    isinstance(x, int) and not isinstance(x, bool) and x > 0
                    for x in supersedes
                ):
                    raise _bad_value("supersedes must be a list of decision numbers")
                for pred_no in supersedes:
                    pred = decisions.get(pred_no)
                    if pred is None or (
                        decisions.separated and pred.get("scope") != scope
                    ):
                        raise ResearchError(
                            "NOT_FOUND",
                            f"no decision #{pred_no}",
                            exit_code=3,
                        )
                n = decisions.max_number() + 1
                prefix = (
                    "ED"
                    if scope == "engineering"
                    else context.profile.decision_id_prefix
                )
                row = decisions.insert(
                    dict(
                        number=n,
                        id=f"{prefix}-{n:03d}",
                        title=body.get("title", text),
                        date=now_iso()[:10],
                        layer=layer,
                        decided=text,
                        reason=body.get("reason", ""),
                        plans=[],
                        targets=[
                            f"topic:{topic}",
                            f"round:{topic}#{current['round_no']}",
                            f"map:{node_id}",
                        ],
                        supersedes=supersedes,
                        source="gui",
                        scope=scope,
                        domain="methodology",
                        status="confirmed",
                        confirmed_by="user",
                        confirmed_on=now_iso()[:10],
                    ),
                    actor="gui",
                )
                from expnote.research import discuss_records as records

                category = body.get("category", "direction")
                if category not in records.CATEGORIES:
                    raise _bad_value("invalid ruling category")
                records.mark_ruling_meta(
                    store,
                    dict(row, scope=scope),
                    category=category,
                    origin="user",
                    topic=topic,
                )
                discussions.map_apply(
                    store,
                    context,
                    topic,
                    current["round_no"],
                    [],
                    actor_type="user",
                    actor="gui",
                    ruling_links=[
                        dict(
                            node=node_id,
                            effect=effect,
                            decision_scope=scope,
                            decision_number=n,
                        )
                    ],
                )
                return {"decision": row}
            if action in {"overview-annotate", "overview-record-version"}:
                from expnote.research.annotation_address import scope_for_doc
                from expnote.research.document_model import (
                    _web_choice_required,
                    load_document,
                    serialize_annotation,
                )

                kind, doc_ident = ident
                expected_sha = body.get("expectedSha256")
                if not isinstance(expected_sha, str) or not expected_sha:
                    raise _bad_value("expectedSha256 is required")
                with _overview_view(project_id, context) as view:
                    doc = load_document(view, kind, doc_ident, store=store)
                    if action == "overview-record-version":
                        if not doc.capabilities(store)["annotate"]:
                            raise _annotate_disabled(doc.kind)
                        # Once a version exists, a changed body names its
                        # mode, as the body PUT does (VERSION_CHOICE_REQUIRED).
                        return doc.record_version(
                            store,
                            expected_sha256=expected_sha,
                            mode=check_version_choice(body.get("mode")),
                            choice_required=_web_choice_required,
                            actor="gui",
                        )
                    created = doc.create_annotation(
                        store,
                        body=body.get("body"),
                        anchor=body.get("anchor"),
                        expected_sha256=expected_sha,
                        kind=body.get("kind") or "comment",
                        intent=body.get("intent"),
                        version_seq=body.get("versionSeq"),
                    )
                return {
                    "annotation": serialize_annotation(
                        store,
                        created,
                        context_scope=scope_for_doc(created["doc_id"]),
                    ),
                    "docId": created["doc_id"],
                }
            if action == "round-close":
                return page_round_close(store, ident, body)
            if action == "promote":
                topic, round_text = ident
                if not str(round_text).isdigit():
                    raise _bad_value("round must be a number")
                plan = discussions.promote_plan(context, store, topic, int(round_text))
                return discussions.apply_promote(context, store, plan, actor="gui")
            if action == "attribute":
                ann = store.get("annotations", ident)
                if (
                    ann["origin"] != "external_edit"
                    or ann.get("attribution") != "assumed"
                ):
                    raise _bad_value("only an unmarked direct edit can be attributed")
                mine = body.get("mine")
                if not isinstance(mine, bool):
                    raise _bad_value("mine must be true or false")
                store.conn.execute(
                    "UPDATE annotations SET user_attributed=?, user_rev=?, "
                    "updated_at=?, version=version+1 WHERE id=?",
                    (
                        "mine" if mine else "not-mine",
                        store.next_user_rev(),
                        now_iso(),
                        ident,
                    ),
                )
                if not mine and ann["status"] not in ("settled", "dismissed"):
                    store.status(
                        ident,
                        expected_version=ann["version"] + 1,
                        status="dismissed",
                        status_by="user",
                    )
                store.event(
                    "annotation", ident, "attribute", ann, {"mine": mine}, actor="gui"
                )
                changed = store.get("annotations", ident)
                return {"annotation": agent_products.with_author(changed)}
            if action == "main-statement":
                from expnote.research import main_decisions

                statement = body.get("statement")
                version = body.get("expectedVersion")
                if not isinstance(statement, str) or not statement.strip():
                    raise _bad_value("nonempty statement required")
                if not isinstance(version, int) or isinstance(version, bool):
                    raise _bad_value("expectedVersion (an integer) is required")
                return {
                    "mainDecision": main_decisions.edit(
                        store,
                        context,
                        ident,
                        statement=statement,
                        by="user",
                        expected_version=version,
                    )
                }
            if action == "ask-back":
                from expnote.research import discuss_turn

                topic, dq = ident
                row = store.get("user_decisions", dq)
                if row["version"] != body.get("expectedVersion", row["version"]):
                    raise conflict("decision changed; reload before asking back")
                return {
                    "annotation": discuss_turn.add_ask_back(
                        store, topic, dq, body.get("text"), actor="gui"
                    ),
                    "decision": dq,
                }
            if action in {"handled", "topic-handled"}:
                from expnote.research import discuss_turn

                handled_flag = body.get("handled", True)
                if not isinstance(handled_flag, bool):
                    raise _bad_value("handled must be true or false")
                if action == "handled":
                    ids = [ident]
                else:
                    store.get("discussion_topics", ident)
                    round_no = body.get("round")
                    if not isinstance(round_no, int) or isinstance(round_no, bool):
                        raise _bad_value("round (a number) is required")
                    ids = discuss_turn.round_items_for_handling(
                        store, ident, round_no, handled_flag
                    )
                    expected = body.get("expectedIds")
                    if expected is not None and sorted(expected) != sorted(ids):
                        raise conflict("the round's items changed; reload first")
                return {
                    "changed": discuss_turn.set_handled(
                        store, ids, handled_flag, actor="gui"
                    ),
                    "handled": handled_flag,
                }
            if action == "review-delegation":
                from expnote.research import discuss_records as records

                on = body.get("on")
                if not isinstance(on, bool):
                    raise _bad_value("on must be true or false")
                return {
                    "reviewDelegation": records.set_review_delegation(
                        store, on, set_by="user-ui", actor="gui"
                    )
                }
            if action == "review-flag":
                from expnote.research import discuss_records as records
                from expnote.research import discuss_review

                target = body.get("target")
                standing = records.delegated_flags(store)
                if not isinstance(target, str) or target not in standing:
                    raise _bad_value(
                        "target is not an item confirmed for you by the agent"
                    )
                # Still reviewable (not settled, in force); refused otherwise.
                discuss_review.pending_card(context, store, target)
                records.flag_review(
                    store,
                    target,
                    standing[target]["adds"],
                    by="user-ui",
                    actor="gui",
                )
                return {"flagged": target}
            if action in {"glossary-agree", "glossary-reject", "glossary-retire"}:
                from expnote.research import glossary

                if action != "glossary-agree":
                    return topic_term_close(
                        store, ident, body, action.removeprefix("glossary-")
                    )
                from expnote.research import methodology_store as ms

                # As on the methodology page: the card's `shown` is required,
                # and a stale card is PAGE_STALE, nothing written.
                sent = _sent_shown(body)
                before = ms._term(store, ident)
                check_shown(sent, _term_shown(before), ident)
                # Only what differs from the term as shown is the user's
                # typing; a changed definition is the quote, so a sentence
                # (words) is not taken with it.
                definition, fields = _typed_term_fields(before, body)
                typed = typed_words(body)
                if definition is not None and typed is not None:
                    raise _page_error(
                        "USAGE_BAD_OPTION",
                        "the definition typed is stored as the user's words; a "
                        "separate sentence (words) is not taken with it",
                        "send the definition alone",
                        2,
                    )
                # Only a changed definition or alias list is passed on, so an
                # unchanged one is not rewritten.
                aliases_typed = any(f["label"] == "aliases" for f in fields)
                definition_sent = body.get("definition")
                agreed = glossary.agree(
                    store,
                    ident,
                    expected_version=before["version"],
                    term=body.get("term"),
                    definition=definition_sent if definition is not None else None,
                    aliases=body.get("aliases") if aliases_typed else None,
                )
                # The click is the user's act: its words point from the term;
                # the definition typed is stored as typed.
                edited = definition is not None or bool(fields)
                return {
                    "term": agreed,
                    "words": record_term_click(
                        store,
                        before,
                        "edit-agree" if edited else "agree",
                        definition if definition is not None else typed,
                        fields,
                    ),
                }
            if action == "decision-answer":
                from expnote.research import discuss_records as records

                topic, dq = ident
                row = store.get("user_decisions", dq)
                if row["topic_id"] not in (topic, None):
                    raise _bad_value("decision belongs to another topic")
                if row["version"] != body.get("expectedVersion", row["version"]):
                    raise conflict("decision changed; reload before answering")
                return {
                    "decision": records.answer_decision(
                        store,
                        dq,
                        option=body.get("option"),
                        text=body.get("text"),
                        by="user",
                        round_no=store.open_round_no(topic),
                        actor="gui",
                    )
                }
            if action in {"comments", "confirm-all", "confirmations"}:

                def comment(
                    topic, text, *, target="topic", kind="comment", corrects=None
                ):
                    store.get("discussion_topics", topic)
                    if (
                        not isinstance(text, str)
                        or not text.strip()
                        or kind not in ("comment", "approval")
                    ):
                        raise _bad_value(
                            "nonempty body and comment/approval kind required"
                        )
                    round_no = store.open_round_no(topic)
                    if target != "topic":
                        matches = [
                            r
                            for r in store.rows("discussion_rounds")
                            if r["topic_id"] == topic
                            and target == f"round:{r['round_no']}"
                        ]
                        if not matches:
                            raise _bad_value("invalid topic/round target")
                        round_no = matches[0]["round_no"]
                    reserved = store.reserve_annotation("topic", topic)
                    at = now_iso()
                    row = dict(
                        **reserved,
                        topic_id=topic,
                        target=target,
                        round_no=round_no,
                        kind=kind,
                        origin="ui",
                        visibility="published",
                        status="open",
                        user_rev=store.next_user_rev(),
                        body=text,
                        anchor_json="{}",
                        author_type="user",
                        author_id="user",
                        corrects=corrects,
                        created_at=at,
                        updated_at=at,
                        published_at=at,
                    )
                    store.insert("annotations", row)
                    store.event(
                        "annotation", row["id"], "create", None, row, actor="gui"
                    )
                    saved = store.get("annotations", row["id"])
                    return agent_products.with_author(saved)

                if action == "comments":
                    return {
                        "annotation": comment(
                            ident,
                            body.get("body"),
                            target=body.get("target", "topic"),
                            kind=body.get("kind", "comment"),
                        )
                    }
                state = (
                    body.get("state", "confirmed")
                    if action == "confirmations"
                    else "confirmed"
                )
                if state not in ("confirmed", "corrected", "rejected"):
                    raise _bad_value("invalid confirmation state")
                replacement = body.get("replacement")
                if state == "corrected" and (
                    not isinstance(replacement, str) or not replacement.strip()
                ):
                    raise _bad_value("nonempty replacement required")
                if action == "confirm-all":
                    payload = round_payload(store, context, ident)
                    targets = [a["target"] for a in payload["unconfirmed"]]
                    group = body.get("group")
                    if group is not None:
                        # "Confirm this group": the group's members still in
                        # the queue, nothing else.
                        found = next(
                            (
                                g
                                for g in payload["main_decisions"]["groups"]
                                if g["id"] == group
                            ),
                            None,
                        )
                        if found is None:
                            raise _bad_value("unknown main decision for this topic")
                        members = set(found["awaitingTargets"])
                        targets = [t for t in targets if t in members]
                    expected_targets = body.get("expectedTargets")
                    if (
                        not isinstance(expected_targets, list)
                        or not all(isinstance(t, str) for t in expected_targets)
                    ):
                        raise _bad_value(
                            "expectedTargets must be a list of target strings"
                        )
                    if sorted(expected_targets) != sorted(targets):
                        raise conflict(
                            "confirm queue changed; reload before confirming all"
                        )
                else:
                    targets = [body.get("target")]
                return apply_review(
                    store,
                    context,
                    decisions,
                    targets,
                    state=state,
                    replacement=replacement,
                    option=body.get("option"),
                    actor="gui",
                    comment=comment,
                )
            if action == "annotate":
                # Saving an annotation publishes it at once: agents can read
                # it and reply, but the document is revised only after the
                # user's Review complete (`review` below).
                doc = store.get("discussion_docs", ident)
                _refuse_overview_batch(doc)
                for field in ("category", "intent"):
                    if body.get(field) is not None and not isinstance(
                        body[field], str
                    ):
                        raise _bad_value(f"{field} must be text")
                selected, anchor, version_seq = _selection_target(
                    store, ident, doc, body, project_id
                )
                ann_row = store.add_annotation(
                    ident,
                    expected_version=selected["current_sha256"],
                    body=body["body"],
                    anchor=anchor,
                    author_type="user",
                    author_id="user",
                    version_seq=version_seq,
                    category=body.get("category"),
                    intent=body.get("intent"),
                )
                return {"annotation": _page_annotation(store, ann_row)}
            if action == "asks":
                if body.get("category", "read") != "read" or body.get(
                    "intent", "question"
                ) != "question":
                    raise _bad_value("Ask now accepts only a question")
                # "Ask now": the user selects text and asks while reading, and
                # the agent sees the question at once -- no draft, no batch.
                doc = store.get("discussion_docs", ident)
                _refuse_overview_batch(doc)
                if not isinstance(body.get("expectedSha256"), str) or not body[
                    "expectedSha256"
                ]:
                    raise _bad_value("expectedSha256 is required")
                selected, anchor, version_seq = _selection_target(
                    store, ident, doc, body, project_id
                )
                ann_row = store.add_annotation(
                    ident,
                    expected_version=body["expectedSha256"],
                    body=body["body"],
                    anchor=anchor,
                    kind="comment",
                    author_type="user",
                    author_id="user",
                    ask=True,
                    intent="question",
                    version_seq=version_seq,
                )
                return {"annotation": _page_annotation(store, ann_row)}
            if action == "review":
                # "Review complete": hand the selected annotations (saved ones
                # and legacy drafts) to the agent with the dialog's request.
                doc = store.get("discussion_docs", ident)
                _refuse_overview_batch(doc)
                version_seq = body.get("versionSeq")
                if type(version_seq) is not int:
                    raise _bad_value("versionSeq must be an integer")
                if body.get("request") is None or not isinstance(
                    body.get("selection"), list
                ):
                    raise _bad_value("request and a selection are required")
                if not isinstance(body.get("counts"), dict):
                    raise _bad_value("counts must be an object: {send: n, notes: m}")
                from expnote.research import methodology_store as ms

                _locate_drafts(
                    store,
                    [
                        item.get("id")
                        for item in body["selection"]
                        if isinstance(item, dict)
                    ],
                    project_id,
                )
                done = ms.review_complete(
                    store,
                    ident,
                    version_seq=version_seq,
                    request=body["request"],
                    counts=body["counts"],
                    selection=body["selection"],
                )
                return {
                    k: done[k]
                    for k in ("batches", "settled", "remaining")
                    if k in done
                }
            if action == "publish":
                # The option picked in the publish dialog is required; the
                # whole write rolls back without one. A page that publishes by
                # category (`byCategory: true`) sends the counts it shows
                # instead, and one published batch per category is written.
                if body.get("instruction") is not None and not isinstance(
                    body["instruction"], str
                ):
                    raise _bad_value("instruction must be text")
                shown = body.get("shownActions")
                if shown is not None and (
                    not isinstance(shown, list)
                    or not all(
                        isinstance(o, dict)
                        and isinstance(o.get("key"), str)
                        and isinstance(o.get("label"), str)
                        and isinstance(o.get("needsText"), bool)
                        for o in shown
                    )
                ):
                    raise _bad_value(
                        "shownActions must be a list of {key, label, needsText}"
                    )
                batch = store.get("review_batches", ident)
                doc = store.get("discussion_docs", batch["doc_id"])
                _refuse_overview_batch(doc)
                selected_ids = None
                if "selection" in body:
                    if body.get("request") is None or not isinstance(
                        body["selection"], list
                    ):
                        raise _bad_value(
                            "selection requires a request and a list of drafts"
                        )
                    selected_ids = {
                        item["id"] for item in body["selection"]
                        if isinstance(item, dict) and isinstance(item.get("id"), str)
                    }
                draft_ids = [
                    r["id"]
                    for r in store.conn.execute(
                        "SELECT id FROM annotations "
                        "WHERE batch_id=? AND visibility='draft'",
                        (ident,),
                    )
                ]
                _locate_drafts(
                    store,
                    draft_ids
                    if selected_ids is None
                    else [i for i in draft_ids if i in selected_ids],
                    project_id,
                )
                from expnote.research import methodology_store as ms

                if body.get("request") is not None:
                    # The publish dialog's request: rewrite / research / a
                    # note. The send drafts form one batch (instructed with
                    # the reserved `request` action), the notes their own.
                    if not isinstance(body.get("counts"), dict):
                        raise _bad_value(
                            "counts must be an object: {send: n, notes: m}"
                        )
                    with_request = ms.publish_request(
                        store,
                        ident,
                        expected_version=_expected_version(body),
                        request=body["request"],
                        counts=body["counts"],
                        selection=body.get("selection"),
                    )
                    published_request = {
                        "batches": with_request["batches"],
                        "settled": with_request["settled"],
                    }
                    if "remaining" in with_request:
                        published_request["remaining"] = with_request[
                            "remaining"
                        ]
                    return published_request
                if body.get("byCategory"):
                    if not isinstance(body.get("byCategory"), bool):
                        raise _bad_value("byCategory must be true or false")
                    if not isinstance(body.get("counts"), dict):
                        raise _bad_value(
                            "counts must be an object: {category: how many}"
                        )
                    by_category = ms.publish_by_category(
                        store,
                        ident,
                        expected_version=_expected_version(body),
                        counts=body["counts"],
                    )
                    return {
                        "batches": by_category["batches"],
                        "settled": by_category["settled"],
                    }
                published = ms.publish_batch(
                    store,
                    ident,
                    expected_version=_expected_version(body),
                    action=body.get("action"),
                    instruction=body.get("instruction"),
                    shown=shown,
                )
                return {
                    "batch": store.get("review_batches", ident),
                    "instruction": published["batch"],
                    "settled": published["settled"],
                }
            if action == "approve":
                return store.approve(
                    ident,
                    summary=body.get("summary", ""),
                    annotation_ids=body.get("annotationIds", []),
                    approved_by="user",
                )
            if action == "read":
                # Reader progress only: no expected version, no status or
                # version change (see annotation_activity.mark_read).
                return annotation_activity.mark_read(
                    store, ident, body.get("replySeq"), actor="gui"
                )
            if action == "annotation-link":
                # D3 research-object actions: one `linked` outcome on the
                # original thread (see annotation_links.perform). The
                # thread's status and version are preserved; only plan
                # validation needs a vault view.
                from expnote.research import annotation_links as links

                if body.get("action") in ("create-plan", "link-plan"):
                    with _overview_view(project_id, context) as view:
                        return links.perform(
                            store, ident, body, actor="gui", view=view,
                            project_id=project_id,
                        )
                return links.perform(
                    store, ident, body, actor="gui",
                    project_id=project_id,
                )
            ann = store.get("annotations", ident)
            if action in _OVERVIEW_THREAD_WRITES:
                _require_overview_annotate(store, ann)
            if action == "decide" and _is_overview_annotation(store, ann):
                if ann.get("doc_id"):
                    discussions.refuse_overview_doc(
                        store, ann["doc_id"], action="decide"
                    )
                raise conflict(
                    "decide is not available for Overview annotations"
                )
            expected = _expected_version(body)
            if (
                action in {"reply", "status", "decide"}
                and ann["visibility"] != "published"
            ):
                raise conflict("publish the draft before updating its thread")
            if action == "reply" and (
                not isinstance(body.get("body"), str) or not body["body"].strip()
            ):
                raise _bad_value("nonempty reply body required")
            if action == "edit" and (
                ("body" in body and not isinstance(body["body"], str))
                or (
                    body.get("category") is not None
                    and not isinstance(body["category"], str)
                )
                or (
                    body.get("intent") is not None
                    and not isinstance(body["intent"], str)
                )
            ):
                raise _bad_value(
                    "body must be text, anchor an object, category and intent text"
                )
            if action == "edit" and "anchor" in body:
                # A null `sectionPath` reads as absent; a non-list is refused.
                body["anchor"] = _check_anchor(body["anchor"])
            store._check(ann, expected)
            if action == "recall":
                from expnote.research import methodology_store as ms
                from expnote.research.annotation_address import scope_for_doc
                from expnote.research.document_model import serialize_annotation

                sha = body.get("expectedSha256")
                if not isinstance(sha, str) or not sha:
                    raise _bad_value("expectedSha256 is required")
                draft = ms.recall_ask(
                    store, ident, expected_version=expected, expected_sha256=sha
                )
                return {
                    "annotation": serialize_annotation(
                        store, draft, context_scope=scope_for_doc(draft["doc_id"])
                    )
                }
            if action == "send-now":
                # "Ask now" on an existing draft: one atomic conversion to
                # a published ask, out of its draft batch. The anchor's
                # `source` is resolved here, as for a fresh ask, so the
                # agent gets the same located quote.
                from expnote.research import methodology_store as ms

                if body.get("body") is not None and (
                    not isinstance(body["body"], str) or not body["body"].strip()
                ):
                    raise _bad_value("body must be nonempty text")
                if body.get("intent") is not None and not isinstance(
                    body["intent"], str
                ):
                    raise _bad_value("intent must be text")
                expected_batch = body.get("expectedBatchVersion")
                if expected_batch is not None and (
                    not isinstance(expected_batch, int)
                    or isinstance(expected_batch, bool)
                ):
                    raise _bad_value("expectedBatchVersion must be a number")
                expected_sha = body.get("expectedSha256")
                if not isinstance(expected_sha, str) or not expected_sha:
                    raise _bad_value("expectedSha256 is required")
                anchor = None
                if ann.get("doc_id"):
                    doc = store.get("discussion_docs", ann["doc_id"])
                    _refuse_overview_batch(doc)
                    anchor = {
                        **json.loads(ann["anchor_json"]),
                        "source": discussions.source_locate(
                            discussions.doc_text(
                                store, anchor_sha(store.conn, ann), project_id
                            ),
                            {
                                **json.loads(ann["anchor_json"]),
                                "path": doc["file_key"],
                                "versionSeq": ann["version_seq"],
                                "sha256": ann["version_sha256"],
                            },
                        ),
                    }
                from expnote.research.annotation_address import scope_for_doc
                from expnote.research.document_model import serialize_annotation

                sent = ms.send_draft_now(
                    store, ident, expected_version=expected,
                    expected_batch_version=expected_batch,
                    expected_sha256=expected_sha, body=body.get("body"),
                    intent=body.get("intent", "question"), anchor=anchor,
                )
                return {
                    "annotation": serialize_annotation(
                        store, sent, context_scope=scope_for_doc(sent["doc_id"])
                    )
                }
            if action == "edit" and ann["visibility"] == "published":
                return agent_products.with_author(store.edit_own(
                    ident,
                    expected_version=expected,
                    body=body.get("body", ann["body"]),
                    category=body.get("category"),
                    intent=body.get("intent"),
                ))
            if action == "edit":
                return agent_products.with_author(store.edit_draft(
                    ident,
                    expected_version=expected,
                    body=body.get("body", ann["body"]),
                    anchor=body.get("anchor", json.loads(ann["anchor_json"])),
                    category=body.get("category"),
                    intent=body.get("intent"),
                    anchor_sha256=(
                        body.get("expectedSha256") if "anchor" in body else None
                    ),
                ))
            if action == "delete":
                if ann["visibility"] == "published":
                    store.delete_own(ident, expected_version=expected)
                else:
                    store.delete_draft(ident, expected_version=expected)
                return {"deleted": ident}
            if action == "status":
                store.status(
                    ident,
                    expected_version=expected,
                    status=body.get("status"),
                    status_by="user",
                )
            elif action == "reply":
                # A reader can continue a thread the agent explicitly
                # confirmed. Leave legacy and reader-settled items alone.
                reply_status = body.get("status")
                if (
                    reply_status is None
                    and ann["status"] == "settled"
                    and ann["status_by"] == "agent"
                    and store.conn.execute(
                        "SELECT 1 FROM record_events WHERE rec_id=? "
                        "AND action='confirm-delivered' LIMIT 1",
                        (ident,),
                    ).fetchone()
                ):
                    reply_status = "open"
                store.reply(
                    ident,
                    expected_version=body.get("expectedSha256", ann["version_sha256"]),
                    expected_ann_version=expected,
                    body=body.get("body", ""),
                    author_type="user",
                    author_id="user",
                    status=reply_status,
                )
            elif action == "decide":
                from expnote.research.decision_store import SCOPES

                scope = body.get("scope", "research")
                if scope not in SCOPES:
                    raise _bad_value(f"scope must be one of {SCOPES}")
                layers = context.profile.decision_layers
                layer = body.get("layer") or (
                    "methodology"
                    if not layers or "methodology" in layers
                    else layers[0]
                )
                confirm = bool(body.get("confirm", False))
                settle = bool(body.get("settle", confirm))
                new_status = "settled" if (confirm and settle) else ann["status"]
                if new_status != ann["status"] and ann["status"] in (
                    "settled",
                    "dismissed",
                ):
                    raise conflict(
                        f"cannot settle annotation in {ann['status']!r} state"
                    )
                open_round = store.open_round_no(ann["topic_id"])
                targets = [f"topic:{ann['topic_id']}"]
                if open_round is not None:
                    targets.append(f"round:{ann['topic_id']}#{open_round}")
                if ann["doc_id"]:
                    targets.append(ann["doc_id"])
                targets.append(ident)
                n = decisions.max_number() + 1
                prefix = (
                    "ED"
                    if scope == "engineering"
                    else context.profile.decision_id_prefix
                )
                row = decisions.insert(
                    dict(
                        number=n,
                        id=f"{prefix}-{n:03d}",
                        title=body.get("title", ""),
                        date=now_iso()[:10],
                        layer=layer,
                        decided=body.get("decided", ann["body"]),
                        reason=body.get("reason", ""),
                        plans=[],
                        targets=targets,
                        supersedes=[],
                        source="gui",
                        scope=scope,
                        domain="methodology",
                        status="confirmed" if confirm else "proposed",
                        confirmed_by="user" if confirm else None,
                        confirmed_on=now_iso()[:10] if confirm else None,
                    ),
                    actor="gui",
                )
                store.conn.execute(
                    "UPDATE annotations SET decision_scope=?,"
                    "decision_number=?,status=?,status_by='user',"
                    "user_rev=?,updated_at=?,version=version+1 WHERE id=?",
                    (
                        scope,
                        n,
                        new_status,
                        store.next_user_rev(),
                        now_iso(),
                        ident,
                    ),
                )
                store.event(
                    "annotation", ident, "decision", ann, row, actor="gui"
                )
            changed = store.get("annotations", ident)
            return {"annotation": agent_products.with_author(changed)}

        use_two_store = action in {"decide", "map-rule", "confirmations", "confirm-all"}
        try:
            result = _write(
                project_id,
                True,
                change,
                actor="gui",
                two_store=use_two_store,
                projections=action
                not in {"overview-annotate", "overview-record-version"},
            )
        except sqlite3.IntegrityError as error:
            discussions.translate_integrity(error)
        if action == "round-close":
            # The round close committed; the bundle is written now (11.2). A
            # missing or unwritable directory is a warning, not a failure.
            from expnote.research import methodology_export

            exported, export_warnings = methodology_export.after_round_close(
                project_id
            )
            result.data.update(exported)
            result.warnings.extend(export_warnings)
        export_scopes = set((result.data or {}).pop("_decision_scopes", []))
        if action in {"decide", "map-rule"}:
            export_scopes.add(body.get("scope", "research"))
        if export_scopes:
            from expnote.research import decision_export
            from expnote.research.decision_store import DecisionStore

            context = open_project(project_id)
            with DecisionStore.open(
                project_id, separated=context.entry.layout == "split"
            ) as decisions:
                for scope in sorted(export_scopes):
                    try:
                        decision_export.sync_export(
                            decisions,
                            WriteContext.for_project(context),
                            decision_export.target_for(context, scope),
                            command="discussion " + action,
                            scope=scope,
                        )
                    except (ResearchError, OSError) as error:
                        result.warnings.append(
                            {
                                "code": "EXPORT_FAILED",
                                "message": (
                                    f"Decision committed; repair export: {error}"
                                ),
                            }
                        )
        service.invalidate(project_id)
        return _ok("discussion " + action, result.data, warnings=result.warnings)

    return mutate


def router_for(service):
    from expnote.research.web_routes import _bad_value, _guarded, _ok

    router = APIRouter(prefix="/api/research/projects/{project_id}/discussions")

    @router.get("")
    @_guarded("discussions")
    def rounds(project_id: str):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            return _ok(
                "discussions",
                {
                    "rounds": [
                        round_summary_payload(store, context, r["topic_id"])
                        for r in store.rows("discussion_topics")
                    ]
                },
            )

    @router.get("/topics/{round_id}")
    @router.get("/rounds/{round_id}")
    @_guarded("discussions round")
    def round_detail(project_id: str, round_id: str):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            row = round_payload(store, context, round_id)
            row["annotationActivity"] = annotation_activity.activity(
                store, topic_id=row["topic_id"]
            )
            # The published batches of the topic's documents and their state.
            row["batches"] = batch_views(store, [d["doc_id"] for d in row["docs"]])
            versions_by_doc = discussions.versions_map(
                store, [d["doc_id"] for d in row["docs"]]
            )
            for doc in row["docs"]:
                vers = versions_by_doc[doc["doc_id"]]
                doc["provenance"] = next(
                    (v for v in vers if v["version_seq"] == doc["current_version_seq"]),
                    vers[-1],
                )
            with service.view(project_id, context=context) as view:
                TopicMarkup(view).topic(row)
            return _ok("discussions round", row)

    @router.get("/topics/{topic_id}/map")
    @_guarded("discussion map")
    def map_detail(project_id: str, topic_id: str, since_round: int | None = None):
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            row = discussions.map_read(
                store, context, topic_id, since_round=since_round
            )
            with service.view(project_id, context=context) as view:
                TopicMarkup(view).map(row)
            return _ok("discussion map", row)

    @router.get("/topics/{topic_id}/diagrams")
    @_guarded("discussion diagrams")
    def topic_diagrams(project_id: str, topic_id: str):
        with _preview_store(project_id) as store:
            return _ok(
                "discussion diagrams",
                {"diagrams": discussions.diagram_list(store, topic_id)},
            )

    @router.post("/topics/{topic_id}/map/{node_id}/comment")
    async def map_comment(
        project_id: str, topic_id: str, node_id: str, request: Request
    ):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(request, project_id, "map-comment", (topic_id, node_id))
        except ResearchError as error:
            return _fail("discussion map comment", error)

    @router.post("/topics/{topic_id}/decisions/{decision_id}/answer")
    async def decision_answer(
        project_id: str, topic_id: str, decision_id: str, request: Request
    ):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(
                request, project_id, "decision-answer", (topic_id, decision_id)
            )
        except ResearchError as error:
            return _fail("discussion decision answer", error)

    @router.post("/topics/{topic_id}/decisions/{decision_id}/ask-back")
    async def decision_ask_back(
        project_id: str, topic_id: str, decision_id: str, request: Request
    ):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(
                request, project_id, "ask-back", (topic_id, decision_id)
            )
        except ResearchError as error:
            return _fail("discussion decision ask-back", error)

    @router.post("/topics/{topic_id}/rounds/{round_no}/promote")
    async def promote(project_id: str, topic_id: str, round_no: str, request: Request):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(request, project_id, "promote", (topic_id, round_no))
        except ResearchError as error:
            return _fail("discussion promote", error)

    @router.post("/topics/{topic_id}/map/{node_id}/rule")
    async def map_rule(project_id: str, topic_id: str, node_id: str, request: Request):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(request, project_id, "map-rule", (topic_id, node_id))
        except ResearchError as error:
            return _fail("discussion map rule", error)

    @router.get("/topics/{topic_id}/find")
    @_guarded("discussion find")
    def find(project_id: str, topic_id: str, q: str = "", versions: int = 0):
        if versions not in (0, 1):
            raise _bad_value("versions must be 0 or 1")
        with _preview_store(project_id) as store:
            store.get("discussion_topics", topic_id)
            hits = discussions.find(
                store, open_project(project_id), topic_id, q, bool(versions)
            )
            if hits:
                with service.view(project_id) as view:
                    markup = TopicMarkup(view)
                    for hit in hits:
                        markup.fields(hit, markup.block, "excerpt")
            return _ok("discussion find", {"hits": hits})

    @router.get("/docs/{doc_id}")
    @_guarded("discussion document")
    def document(
        project_id: str,
        doc_id: str,
        version: int | None = None,
        section: str | None = None,
    ):
        # Read-only preview (`_preview_store`): a legacy-schema store is
        # migrated in memory, so the payload is the migrated one without
        # this GET writing anything. The payload (versions, annotations,
        # carried-open, markup, legacy anchors, sectionTarget, cards) is
        # MethodologyDoc's; see document_model.
        from expnote.research.document_model import load_document

        context = open_project(project_id)
        with _preview_store(project_id) as store:
            with service.view(project_id, context=context) as view:
                doc = load_document(view, "methodology", doc_id, store=store)
                payload = doc.document_payload(
                    store, version=version, section=section
                )
                # Reader activity (workflow v2 D): per-row unread/outcomes
                # plus the doc-scoped cockpit buckets. Grouped queries in
                # `annotation_activity`; old versions stay navigable
                # because summaries carry the annotation's own versionSeq.
                annotation_activity.enrich_rows(
                    store, payload.get("annotations") or []
                )
                annotation_activity.enrich_rows(
                    store, payload.get("carriedOpen") or []
                )
                from expnote.research import methodology_store as ms

                recallable = None
                for group in ("annotations", "carriedOpen"):
                    for row in payload.get(group) or []:
                        if row.get("ask") and row["status"] == "open":
                            if recallable is None:
                                recallable = ms.recallable_ask_ids(store, doc.doc_id)
                            row["canRecall"] = row["id"] in recallable
                payload["annotationActivity"] = annotation_activity.activity(
                    store, doc_id=payload.get("docId") or doc_id
                )
                return _ok("discussion document", payload)

    @router.get("/docs/{doc_id}/diff")
    @_guarded("discussion diff")
    def diff(project_id: str, doc_id: str, request: Request):
        with _preview_store(project_id) as store:
            try:
                a, b = (
                    int(request.query_params[k]) if k in request.query_params else None
                    for k in ("from", "to")
                )
            except ValueError:
                raise _bad_value("versions must be integers") from None
            result = discussions.diff(project_id, store, doc_id, a, b)
            return _ok(
                "discussion diff",
                {
                    **result,
                    "split": result["hunks"],
                    "versions": discussions.versions(store, doc_id),
                },
            )

    mutate = _make_mutate(service)

    def register(path, method, action):
        async def endpoint(project_id: str, ident: str, request: Request):
            from expnote.research.errors import ResearchError

            try:
                return await mutate(request, project_id, action, ident)
            except ResearchError as error:
                return _fail("discussion " + action, error)

        router.add_api_route(path, endpoint, methods=[method])

    @router.post("/confirmations")
    async def confirmations(project_id: str, request: Request):
        from expnote.research.errors import ResearchError

        try:
            return await mutate(request, project_id, "confirmations", "")
        except ResearchError as error:
            return _fail("discussion confirmations", error)

    def register_plain(path, action):
        async def endpoint(project_id: str, request: Request):
            from expnote.research.errors import ResearchError

            try:
                return await mutate(request, project_id, action, "")
            except ResearchError as error:
                return _fail("discussion " + action, error)

        router.add_api_route(path, endpoint, methods=["POST"])

    # Delegated confirmation: the user switches it, and puts an item an agent
    # confirmed for them back in their review queue.
    register_plain("/review-delegation", "review-delegation")
    register_plain("/review-flags", "review-flag")

    for path, method, action in [
        ("/topics/{ident}/comments", "POST", "comments"),
        ("/topics/{ident}/confirm-all", "POST", "confirm-all"),
        ("/topics/{ident}/rounds/close", "POST", "round-close"),
        ("/docs/{ident}/annotations", "POST", "annotate"),
        ("/docs/{ident}/review", "POST", "review"),
        ("/docs/{ident}/asks", "POST", "asks"),
        ("/annotations/{ident}/send-now", "POST", "send-now"),
        ("/annotations/{ident}/recall", "POST", "recall"),
        ("/annotations/{ident}", "PATCH", "edit"),
        ("/annotations/{ident}", "DELETE", "delete"),
        ("/batches/{ident}/publish", "POST", "publish"),
        ("/annotations/{ident}/reply", "POST", "reply"),
        ("/annotations/{ident}/read", "POST", "read"),
        ("/annotations/{ident}/link", "POST", "annotation-link"),
        ("/annotations/{ident}/status", "POST", "status"),
        ("/annotations/{ident}/decide", "POST", "decide"),
        ("/annotations/{ident}/attribute", "POST", "attribute"),
        ("/annotations/{ident}/handled", "POST", "handled"),
        ("/topics/{ident}/handled", "POST", "topic-handled"),
        ("/rounds/{ident}/approve", "POST", "approve"),
        ("/main-decisions/{ident}/statement", "POST", "main-statement"),
        # Agree to a proposed term (optionally reworded), reject a proposed
        # term, retire an agreed one.
        ("/glossary/{ident}/agree", "POST", "glossary-agree"),
        ("/glossary/{ident}/reject", "POST", "glossary-reject"),
        ("/glossary/{ident}/retire", "POST", "glossary-retire"),
    ]:
        register(path, method, action)
    return router


def documents_router(service):
    """Overview document routes under `{P}/documents`, where `{P}` is
    `/api/research/projects/{project_id}`. Writes go through the one
    mutate pipeline (`_make_mutate`); the diff is read-only. Paths keep
    internal route idents — addresses never travel in URL paths."""
    from expnote.research.document_model import load_document, revision_html
    from expnote.research.web_routes import _bad_value, _guarded, _ok

    router = APIRouter(prefix="/api/research/projects/{project_id}/documents")
    mutate = _make_mutate(service)

    async def _overview_write(request, project_id, action, kind, ident):
        try:
            return await mutate(request, project_id, action, (kind, ident))
        except ResearchError as error:
            return _fail("discussion " + action, error)

    @router.post("/{kind}/{ident}/annotations")
    async def overview_annotate(
        project_id: str, kind: str, ident: str, request: Request
    ):
        return await _overview_write(
            request,
            project_id,
            "overview-annotate",
            kind,
            ident,
        )

    @router.post("/{kind}/{ident}/versions")
    async def overview_record_version(
        project_id: str, kind: str, ident: str, request: Request
    ):
        return await _overview_write(
            request, project_id, "overview-record-version", kind, ident
        )

    def _editable_kind(kind):
        if kind not in _overview_doc_kinds():
            raise _bad_value(f"not an Overview document kind: {kind!r}")

    @router.get("/{kind}/{ident}/body")
    @_guarded("document body")
    def overview_body(project_id: str, kind: str, ident: str):
        """The editable body (frontmatter excluded) and the switches."""
        _editable_kind(kind)
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            with service.view(project_id, context=context) as view:
                doc = load_document(view, kind, ident, store=store)
                caps = doc.capabilities(store)
                return _ok(
                    "document body",
                    {
                        "kind": kind,
                        "body": doc.note.body if doc.is_carried() else doc.body(),
                        "sha256": doc.body_sha256(),
                        "capabilities": caps,
                    },
                )

    @router.put("/{kind}/{ident}/body")
    async def overview_edit(
        project_id: str, kind: str, ident: str, request: Request
    ):
        """`overview-edit`: replace a SQLite-carried Overview document's body
        (never its frontmatter) as the next version, source `edit`."""
        from expnote.research.writeback import WriteContext, _append_audit

        try:
            service.authorize_write(request)
            _editable_kind(kind)
            try:
                body = await request.json()
            except (ValueError, UnicodeError):
                raise _bad_value("expected JSON object") from None
            if not isinstance(body, dict):
                raise _bad_value("expected JSON object")
            expected = body.get("expectedSha256")
            if not isinstance(expected, str) or not expected:
                raise _bad_value("expectedSha256 is required")
            text = body.get("body")
            if not isinstance(text, str):
                raise _bad_value("body must be text")
            note = body.get("changeNote", "")
            if not isinstance(note, str):
                raise _bad_value("changeNote must be text")
            # "amend" (fix this version) or "new-version": required once the
            # document has a recorded version (VERSION_CHOICE_REQUIRED).
            mode = check_version_choice(body.get("mode"))

            def change(store, context):
                with _overview_view(project_id, context) as view:
                    doc = load_document(view, kind, ident, store=store)
                    return doc.edit_body(
                        store,
                        body=text,
                        expected_sha256=expected,
                        actor="gui",
                        change_note=note,
                        mode=mode,
                    )

            try:
                result = _write(
                    project_id,
                    True,
                    change,
                    actor="gui",
                    audit="doc edit",
                    projections=False,
                )
            except sqlite3.IntegrityError as error:
                discussions.translate_integrity(error)
            # The edit is committed: whatever follows must not turn it into a
            # failure. The caches are dropped whatever happens, and an audit line
            # that cannot be written is a warning on the response.
            edit = result.data
            audit_warnings = []
            try:
                context = open_project(project_id)
                _append_audit(
                    WriteContext.for_project(context, actor="gui"),
                    {
                        "command": "doc edit",
                        "op": "doc.amend" if edit.get("amended") else "doc.edit",
                        "kind": kind,
                        "docId": edit["docId"],
                        "versionSeq": edit["versionSeq"],
                        "amendRev": edit.get("amendRev", 0),
                        "beforeSha256": edit["beforeSha256"],
                        "afterSha256": edit["sha256"],
                    },
                )
            except OSError as error:
                audit_warnings.append(
                    {
                        "code": "AUDIT_WRITE_FAILED",
                        "message": "the edit was saved, but its audit line was not "
                        f"written: {error}",
                    }
                )
            finally:
                service.invalidate(project_id)
            context = open_project(project_id)
            with _preview_store(project_id) as store:
                with service.view(project_id, refresh=True, context=context) as view:
                    doc = load_document(view, kind, ident, store=store)
                    payload = doc.annotation_payload(store)
                    shown = doc.shown_text(store)
                    html = doc.render(shown, store)
                    payload["revisionHtml"] = revision_html(
                        store,
                        payload,
                        lambda older: doc.render(older, store),
                        shown=doc.shown_stored,
                        project_id=project_id,
                    )
                    response = {
                        "kind": kind,
                        "docId": edit["docId"],
                        "versionSeq": edit["versionSeq"],
                        "version": version_fact(
                            edit["versionSeq"], edit.get("amendRev")
                        ),
                        "amended": bool(edit.get("amended")),
                        "sha256": doc.body_sha256(),
                        "body": shown,
                        "html": html,
                        "capabilities": payload["capabilities"],
                        "annotation": payload,
                    }
            return _ok(
                "document edit",
                response,
                warnings=[*result.warnings, *audit_warnings],
            )
        except ResearchError as error:
            return _fail("discussion overview-edit", error)

    @router.get("/{kind}/{ident}/diff")
    @_guarded("document diff")
    def overview_diff(project_id: str, kind: str, ident: str, request: Request):
        params = request.query_params
        if "from" not in params:
            raise _bad_value("from (a version number) is required")
        try:
            from_seq = int(params["from"])
        except ValueError:
            raise _bad_value("from must be a version number") from None
        to = params.get("to", "current")
        if to != "current":
            try:
                to = int(to)
            except ValueError:
                raise _bad_value("to must be a version number or current") from None
        sha = params.get("sha")
        context = open_project(project_id)
        with _preview_store(project_id) as store:
            with service.view(project_id, context=context) as view:
                doc = load_document(view, kind, ident, store=store)
                return _ok(
                    "document diff", doc.diff_payload(store, from_seq, to, sha)
                )

    return router

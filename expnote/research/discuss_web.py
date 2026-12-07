"""Version-bound discussion HTTP handlers; GUI writes reuse CLI durability."""

import contextlib
import json
import sqlite3
from functools import cache

from fastapi import APIRouter, Request

from expnote.db import now_iso
from expnote.research import discussions
from expnote.research.annotation_store import (
    MIGRATIONS,
    SCHEMA_VERSION,
    AnnotationStore,
    annotation_awaiting,
    conflict,
)
from expnote.research.discuss_cli import _write
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.render import (
    TopicRenderer,
    render_discussion,
)
from expnote.research.workflow import revision_text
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


def _fail(name, error):
    from expnote.research.web_routes import _failure

    return _failure(name, discussions.with_remediation(error))


def annotation(store, row):
    replies = [
        r for r in store.rows("annotation_replies") if r["annotation_id"] == row["id"]
    ]
    return {
        **row,
        "awaiting": annotation_awaiting(row, replies),
        "anchor": json.loads(row["anchor_json"]),
        "replies": replies,
    }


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


def round_payload(store, context, round_id):
    row = discussions.round_details(store, context, round_id)
    # Preserve the phase-1 Web UI payload while SQLite uses topic identifiers.
    row["round_id"] = row["topic_id"]
    row["approvals"] = [
        {**a, "approved_by": a["author_id"], "summary": a["body"]}
        for a in row["approvals"]
    ]
    ids = {doc["doc_id"] for doc in row["docs"]}
    row["draft_count"] = sum(
        a["doc_id"] in ids and a["visibility"] == "draft"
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
    items = [
        annotation(store, a)
        for a in store.rows("annotations")
        if a["topic_id"] == round_id
    ]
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

    row.update(
        topic=topic,
        annotations=published,
        draft_count=sum(a["visibility"] == "draft" for a in items),
        awaiting_agent_count=sum(a["awaiting"] == "agent" for a in active),
        awaiting_user_count=sum(a["awaiting"] == "user" for a in active),
    )
    from expnote.research import discuss_records as records

    flags = records.review_flags(store)
    row["decisions"] = records.list_decisions(store, topic=round_id, status="all")
    row["unconfirmed"] = review_queue(
        store, published, decisions, row["decisions"], round_id, flags
    )
    from expnote.research import discuss_review

    # Delegated confirmation: the project setting, and this topic's items an
    # agent confirmed for the user under it (newest first, still reviewable).
    row["review_delegation"] = records.review_delegation(store)
    row["delegated"] = discuss_review.delegated_items(
        context, store, round_id, queue=row["unconfirmed"]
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
        if d["status"] == "open" and d["turn"] == "needs-you"
    ]
    waiting_decisions = [
        d["id"]
        for d in row["decisions"]
        if d["status"] == "open" and d["turn"] == "waiting-for-agent"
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
        round_doc_ids = {v["doc_id"] for v in round_versions}
        row["rounds"].append(
            dict(
                r,
                map_diff=[
                    c for c in row["map"]["changes"] if c["round_no"] == r["round_no"]
                ],
                docs=[
                    d
                    for d in row["docs"]
                    if d["round_no"] == r["round_no"] or d["doc_id"] in round_doc_ids
                ],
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
    return row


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
    items = [
        annotation(store, a)
        for a in store.rows("annotations")
        if a["topic_id"] == round_id
    ]
    published = [a for a in items if a["visibility"] == "published"]
    live = [
        a
        for a in published
        if a["status"] in ("open", "needs_research", "answered")
        and a.get("confirmation") != "corrected"
    ]
    active = [a for a in live if not a.get("handled_at")]
    decisions = discussions.rulings(context, round_id, include_all=True, store=store)
    from expnote.research import discuss_records as records

    flags = records.review_flags(store)
    decision_views = records.list_decisions(store, topic=round_id, status="all")
    unconfirmed = review_queue(
        store, published, decisions, decision_views, round_id, flags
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
        "draft_count": sum(a["visibility"] == "draft" for a in items),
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
                        hit = store.get(key)
                    if hit is None:
                        hit = (
                            fn(text, frontmatter=frontmatter)
                            if mode == "block"
                            else fn(text)
                        )
                        with lock:
                            if len(store) >= 8192:
                                store.clear()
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


def linked_decisions(store, doc_id, text):
    """Open and answered decisions whose link names document `doc_id`.

    Each carries `linkSection` (the heading the link names, or None) and
    `sectionFound` (whether `text` has that heading); the page shows a card at
    the top of the document when the section is absent or not found.
    """
    from expnote.research import discuss_records as records

    out = []
    for d in records.list_decisions(store, project=True, status="all"):
        target = d.get("linkTarget")
        if d["status"] not in ("open", "answered") or not target:
            continue
        if target["docId"] != doc_id:
            continue
        section = target["section"]
        out.append(
            dict(
                d,
                linkSection=section,
                sectionFound=bool(section)
                and discussions.section_located(text, section),
            )
        )
    return out


def methodology_home(project_id):
    """The project home's Methodology section: one entry per topic.

    Per topic: its open round, how many decisions wait for the user
    (`undecided`, the Undecided panel; decisions waiting for the agent's reply
    are not counted) and how many cards the confirm panel shows (`toConfirm`),
    `needsYou` (the topic page's "needs you" count), `waitingForAgent`
    (decisions and items waiting for the agent), the latest brief, the main
    decisions and ungrouped rulings in force
    (`mainDecisions`, `ungrouped`, `countLabel`), the three newest main
    decisions by date (else the three newest rulings in force), and the date
    of the latest activity.
    """
    from expnote.research import main_decisions
    from expnote.research.annotation_store import store_path

    if not store_path(project_id).is_file():
        return {"count": 0, "topics": []}
    context = open_project(project_id)
    topics = []
    with _preview_store(project_id) as store:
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
    return {"count": len(topics), "topics": topics}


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


def router_for(service):
    from expnote.research.web_routes import _bad_value, _expected_version, _guarded, _ok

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
            for doc in row["docs"]:
                vers = discussions.versions(store, doc["doc_id"])
                doc["provenance"] = next(
                    (v for v in vers if v["version_seq"] == doc["current_version_seq"]),
                    vers[-1],
                )
            with service.view(project_id) as view:
                TopicMarkup(view).topic(row)
            return _ok("discussions round", row)

    @router.get("/topics/{topic_id}/map")
    @_guarded("discussion map")
    def map_detail(project_id: str, topic_id: str, since_round: int | None = None):
        with _preview_store(project_id) as store:
            row = discussions.map_read(
                store, open_project(project_id), topic_id, since_round=since_round
            )
            with service.view(project_id) as view:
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
    def document(project_id: str, doc_id: str, version: int | None = None):
        context = open_project(project_id)
        with AnnotationStore.open(project_id) as store:
            doc = store.get("discussion_docs", doc_id)
            discussions.ingest_drift(context, [doc["topic_id"]])
            doc = store.get("discussion_docs", doc_id)
            history = discussions.versions(store, doc_id)
            seq = version or doc["current_version_seq"]
            selected = next((v for v in history if v["version_seq"] == seq), None)
            if selected is None:
                from expnote.research.web_routes import _not_found

                raise _not_found("document version not found")
            text = revision_text(project_id, selected["sha256"])
            anns = [
                annotation(store, a)
                for a in store.rows("annotations")
                if a["doc_id"] == doc_id and a["version_seq"] == seq
            ]
            previous = next((v for v in history if v["version_seq"] == seq - 1), None)
            topic_docs = {
                d["doc_id"]: d
                for d in store.rows("discussion_docs")
                if d["topic_id"] == doc["topic_id"]
            }
            carried = []
            for a in store.rows("annotations"):
                if (
                    a["visibility"] != "published"
                    or a["status"] not in ("open", "needs_research")
                    or a.get("confirmation") == "corrected"
                    or a["doc_id"] not in topic_docs
                ):
                    continue
                own = a["doc_id"] == doc_id
                if own:
                    include = a["version_seq"] < seq or (
                        a["origin"] == "external_edit"
                        and a["version_seq"] != seq
                        and seq == doc["current_version_seq"]
                    )
                else:
                    include = topic_docs[a["doc_id"]]["created_at"] < doc["created_at"]
                if include:
                    carried.append(
                        dict(
                            annotation(store, a),
                            versionSeq=a["version_seq"],
                            docId=a["doc_id"],
                            fromThisDocument=own,
                        )
                    )
            banner = (
                None
                if previous is None
                else {
                    "versionSeq": seq - 1,
                    "sha256": previous["sha256"],
                    "annotationCount": previous["annotation_count"],
                    "openCount": sum(a["fromThisDocument"] for a in carried),
                }
            )
            batches = [
                b
                for b in store.rows("review_batches")
                if b["doc_id"] == doc_id
                and b["version_seq"] == seq
                and b["status"] == "draft"
            ]
            linked = linked_decisions(store, doc_id, text)
            with service.view(project_id) as view:
                rendered = render_discussion(text, view, store)
                markup = TopicMarkup(view)
                for item in anns + carried:
                    markup.annotation(item)
                for item in linked:
                    markup.decision(item)
                for item in [doc, *topic_docs.values()]:
                    markup.fields(item, markup.label, "title")
            return _ok(
                "discussion document",
                {
                    **doc,
                    "round_id": doc["topic_id"],
                    "html": rendered,
                    "project_id": project_id,
                    "topic_docs": [
                        d
                        for d in store.rows("discussion_docs")
                        if d["topic_id"] == doc["topic_id"]
                    ],
                    "versionSeq": seq,
                    "sha256": selected["sha256"],
                    "provenance": selected,
                    "versions": history,
                    "previousVersionBanner": banner,
                    "annotationIndex": discussions.annotation_index(
                        text, store, strict=False
                    ),
                    "annotations": anns,
                    "activeDraftBatch": batches[0] if batches else None,
                    "carriedOpen": carried,
                    # Decisions whose link names this document: shown and
                    # answered at the section the link names.
                    "decisions": linked,
                },
            )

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

    async def mutate(request, project_id, action, ident):
        service.authorize_write(request)
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            raise _bad_value("expected JSON object") from None
        if not isinstance(body, dict):
            raise _bad_value("expected JSON object")

        if action in {"drafts", "publish"}:
            with AnnotationStore.open(project_id) as source:
                doc_id = (
                    ident
                    if action == "drafts"
                    else source.get("review_batches", ident)["doc_id"]
                )
                doc = source.get("discussion_docs", doc_id)
                discussions.ingest_drift(open_project(project_id), [doc["topic_id"]])

        def change(store, context, decisions=None):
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
                    n = store.conn.execute(
                        "SELECT COALESCE(MAX(number),0)+1 FROM annotations"
                    ).fetchone()[0]
                    row = dict(
                        number=n,
                        id=f"ANN-{n:04d}",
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
                    return {"annotation": store.get("annotations", row["id"])}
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
            if action == "round-close":
                return discussions.close_round(
                    store, ident, body.get("note", ""), closed_by="user-ui"
                )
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
                return {"annotation": store.get("annotations", ident)}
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
                    return {
                        "term": glossary.retire(
                            store,
                            ident,
                            expected_version=body.get("expectedVersion"),
                            reason=body.get("reason"),
                            status="proposed"
                            if action == "glossary-reject"
                            else "agreed",
                        )
                    }
                return {
                    "term": glossary.agree(
                        store,
                        ident,
                        expected_version=body.get("expectedVersion"),
                        term=body.get("term"),
                        definition=body.get("definition"),
                        aliases=body.get("aliases"),
                    )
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
                    n = store.conn.execute(
                        "SELECT COALESCE(MAX(number),0)+1 FROM annotations"
                    ).fetchone()[0]
                    at = now_iso()
                    row = dict(
                        number=n,
                        id=f"ANN-{n:04d}",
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
                    return store.get("annotations", row["id"])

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
            if action == "drafts":
                doc = store.get("discussion_docs", ident)
                selected = store._doc(
                    ident, body.get("expectedSha256"), allow_historical=True
                )
                if (
                    not isinstance(body.get("anchor"), dict)
                    or not isinstance(body.get("body"), str)
                    or not body["body"].strip()
                ):
                    raise _bad_value("anchor and nonempty body required")
                batch = next(
                    (
                        b
                        for b in store.rows("review_batches")
                        if b["doc_id"] == ident
                        and b["version_seq"] == selected["current_version_seq"]
                        and b["status"] == "draft"
                    ),
                    None,
                )
                batch = batch or store.create_batch(
                    ident, expected_version=selected["current_sha256"], author_id="user"
                )
                ann_row = store.add_annotation(
                    ident,
                    expected_version=selected["current_sha256"],
                    body=body["body"],
                    anchor=body["anchor"],
                    batch_id=batch["batch_id"],
                )
                return {
                    "annotation": ann_row,
                    "batch": store.get("review_batches", batch["batch_id"]),
                }
            if action == "publish":
                batch = store.get("review_batches", ident)
                doc = store.get("discussion_docs", batch["doc_id"])
                text = revision_text(project_id, batch["version_sha256"])
                for ann in store.rows("annotations"):
                    if ann["batch_id"] == ident and ann["visibility"] == "draft":
                        anchor = json.loads(ann["anchor_json"])
                        anchor["source"] = discussions.source_locate(
                            text,
                            {
                                **anchor,
                                "path": doc["file_key"],
                                "versionSeq": batch["version_seq"],
                                "sha256": batch["version_sha256"],
                            },
                        )
                        store.conn.execute(
                            "UPDATE annotations SET anchor_json=? WHERE id=?",
                            (json.dumps(anchor, ensure_ascii=False), ann["id"]),
                        )
                store.publish_batch(ident, expected_version=_expected_version(body))
                return {"batch": store.get("review_batches", ident)}
            if action == "approve":
                return store.approve(
                    ident,
                    summary=body.get("summary", ""),
                    annotation_ids=body.get("annotationIds", []),
                    approved_by="user",
                )
            ann = store.get("annotations", ident)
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
                or ("anchor" in body and not isinstance(body["anchor"], dict))
            ):
                raise _bad_value("body must be text and anchor must be an object")
            store._check(ann, expected)
            if action == "edit":
                return store.edit_draft(
                    ident,
                    expected_version=expected,
                    body=body.get("body", ann["body"]),
                    anchor=body.get("anchor", json.loads(ann["anchor_json"])),
                )
            if action == "delete":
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
                store.reply(
                    ident,
                    expected_version=body.get("expectedSha256", ann["version_sha256"]),
                    expected_ann_version=expected,
                    body=body.get("body", ""),
                    author_type="user",
                    author_id="user",
                    status=body.get("status"),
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
            return {"annotation": store.get("annotations", ident)}

        use_two_store = action in {"decide", "map-rule", "confirmations", "confirm-all"}
        try:
            result = _write(
                project_id, True, change, actor="gui", two_store=use_two_store
            )
        except sqlite3.IntegrityError as error:
            discussions.translate_integrity(error)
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
        ("/docs/{ident}/drafts", "POST", "drafts"),
        ("/annotations/{ident}", "PATCH", "edit"),
        ("/annotations/{ident}", "DELETE", "delete"),
        ("/batches/{ident}/publish", "POST", "publish"),
        ("/annotations/{ident}/reply", "POST", "reply"),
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

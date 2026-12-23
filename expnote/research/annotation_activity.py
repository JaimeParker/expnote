"""Reader-side annotation activity for methodology pages (workflow v2, D).

Three read surfaces share this module, all computed from grouped queries
(no document bodies, no per-annotation queries):

* `enrich_rows` adds `unreadCount`, `lastAgentReplyId`, `readSeq` and
  `outcomes` to serialized annotation rows (the methodology document
  payload's `annotations`/`carriedOpen`). Unread is counted from the
  reader's independent progress in `annotation_reads.reply_seq` (the last
  agent reply actually seen) against the agent replies already in the
  payload: a new agent reply is unread until the reader advances it.
* `activity` builds the cockpit summary `{unread, awaiting, review,
  researched}` for the current topic and for per-card signals on a document.
  Each bucket holds distinct thread
  summaries `{id, address, label, docId, versionSeq, title, preview,
  unreadCount}`; buckets may overlap and never sum to a total. `versionSeq`
  is the annotation's own version, so an old version's thread stays
  navigable from a newer one.
* `mark_read` advances `annotation_reads` monotonically through a
  validated agent reply of the same annotation. It touches no annotation
  status or version and appends an `annotation_events` row; the write
  pipeline's own audit still records the mutation.

Eligible threads are published, non-note (`category != 'note'`)
annotations on methodology documents: drafts, notes, archived rows
(`archive_marks`) and Overview documents are excluded everywhere here.

Buckets (a thread may appear in several):

* `unread` -- agent replies past the reader's `reply_seq`, and the opening
  message of a thread an agent opened that the user has neither read
  (`mark_read` with `replySeq` 0) nor replied to.
* `awaiting` -- `annotation_awaiting` says the agent owes the next move,
  and no fulfilling/`needs_review` outcome is pending the user instead.
* `review` -- pending the user's confirmation or decision: a fulfilling
  outcome was delivered but the user has not settled it, the latest
  outcome is `needs_review`, or the thread otherwise awaits the user.
  One exception: an ordinary Ask Now (`ask` + question intent) thread
  that is `answered` and whose reader progress reaches its latest agent
  reply is no longer pending confirmation -- the answer was read, so
  nothing awaits the user. An explicit latest `needs_review` outcome and
  every non-ask intent keep the old rule; reading never settles the
  thread or changes its status/version.
* `researched` -- a `researched` outcome was recorded (and no later
  `needs_review` supersedes it).
"""

from __future__ import annotations

from expnote.research import annotation_outcomes as outcomes_mod
from expnote.research.annotation_store import RUNS_DOC_KIND, annotation_awaiting
from expnote.research.discussions import OVERVIEW_DOC_KINDS
from expnote.research.errors import ResearchError

# Documents that are not part of a methodology round: a project's Overview
# documents and a workspace's Runs documents. Their threads get the same
# buckets (`document_activity`), but never count in a round's `activity`.
DOCUMENT_KINDS = (*OVERVIEW_DOC_KINDS, RUNS_DOC_KIND)

LIVE_STATUSES = ("open", "needs_research", "answered")
BUCKETS = ("unread", "awaiting", "review", "researched")
PREVIEW_LIMIT = 140


def empty_activity():
    """The activity summary with no threads (a store-less home payload)."""
    return {name: [] for name in BUCKETS}


def _tables(store):
    return {
        r[0]
        for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def reads_supported(store):
    return "annotation_reads" in _tables(store)


def reads_by_annotation(store, annotation_ids):
    """{annotation_id: reply_seq} for the ids asked (absent ids read 0),
    from one grouped query. A store without the table reads as nothing
    seen anywhere."""
    ids = [i for i in dict.fromkeys(annotation_ids) if i]
    if not ids or not reads_supported(store):
        return {}
    marks = ",".join("?" for _ in ids)
    return {
        row["annotation_id"]: int(row["reply_seq"])
        for row in store.conn.execute(
            f"SELECT annotation_id, reply_seq FROM annotation_reads "
            f"WHERE annotation_id IN ({marks})",
            ids,
        )
    }


def _agent_reply_ids(replies):
    return [
        r["reply_id"]
        for r in replies or []
        if r.get("author_type") == "agent" and r.get("reply_id") is not None
    ]


def _unread_root(row, reads, ident, user_replied):
    """1 while an agent-opened thread's first message is unseen, else 0."""
    return int(
        row.get("author_type") == "agent"
        and ident not in reads
        and not user_replied
    )


def enrich_rows(store, rows):
    """Add `unreadCount`, `lastAgentReplyId`, `readSeq` and `outcomes` to
    serialized annotation payload rows, in place, from two grouped queries
    (reads, outcomes) plus one grouped reply load for any row that arrived
    without its replies. Returns the rows."""
    rows = list(rows)
    if not rows:
        return rows
    ids = [r["id"] for r in rows if r.get("id")]
    reads = reads_by_annotation(store, ids)
    outcomes = outcomes_mod.outcomes_by_annotation(store, ids)
    missing = [r for r in rows if r.get("replies") is None]
    loaded = {}
    if missing:
        wanted = [r["id"] for r in missing if r.get("id")]
        if wanted:
            marks = ",".join("?" for _ in wanted)
            for reply in store.conn.execute(
                f"SELECT reply_id, annotation_id, author_type "
                f"FROM annotation_replies WHERE annotation_id IN ({marks}) "
                "ORDER BY annotation_id, reply_id",
                wanted,
            ):
                loaded.setdefault(reply["annotation_id"], []).append(dict(reply))
    for row in rows:
        replies = row.get("replies")
        if replies is None:
            replies = loaded.get(row.get("id"), [])
            row["replies"] = replies
        read_seq = int(reads.get(row.get("id"), 0) or 0)
        eligible = (
            row.get("visibility") == "published"
            and not row.get("archived")
            and row.get("category") != "note"
        )
        agent_ids = _agent_reply_ids(replies) if eligible else []
        row["readSeq"] = read_seq
        row["unreadCount"] = sum(1 for rid in agent_ids if rid > read_seq)
        if eligible:
            row["unreadCount"] += _unread_root(
                row,
                reads,
                row.get("id"),
                any(r.get("author_type") == "user" for r in replies),
            )
        row["lastAgentReplyId"] = max(agent_ids) if agent_ids else None
        row["outcomes"] = outcomes.get(row.get("id"), [])
    return rows


def _archived_ids(store):
    if "archive_marks" not in _tables(store):
        return set()
    return {r[0] for r in store.conn.execute("SELECT rec_id FROM archive_marks")}


def _docs_by_id(store):
    return {d["doc_id"]: d for d in store.rows("discussion_docs")}


def _reply_stats(store, ids):
    """{annotation_id: {agent_ids, last_author}} from one body-free query."""
    stats = {}
    if not ids:
        return stats
    marks = ",".join("?" for _ in ids)
    for reply in store.conn.execute(
        f"SELECT annotation_id, reply_id, author_type FROM annotation_replies "
        f"WHERE annotation_id IN ({marks}) ORDER BY annotation_id, reply_id",
        ids,
    ):
        entry = stats.setdefault(
            reply["annotation_id"],
            {"agent_ids": [], "last_author": None, "user_replied": False},
        )
        if reply["author_type"] == "user":
            entry["user_replied"] = True
        entry["last_author"] = reply["author_type"]
        if reply["author_type"] == "agent":
            entry["agent_ids"].append(reply["reply_id"])
    return stats


def _preview(body):
    for line in str(body or "").splitlines():
        text = " ".join(line.split())
        if text:
            return text[:PREVIEW_LIMIT]
    return ""


def _summary(row, doc, unread_count):
    from expnote.research.discussions import annotation_address_fields

    fields = annotation_address_fields(row)
    return {
        "id": row["id"],
        "address": fields["address"],
        "label": fields["label"],
        "docId": row.get("doc_id"),
        "versionSeq": row.get("version_seq"),
        "title": doc.get("title") if doc else None,
        "preview": _preview(row.get("body")),
        "unreadCount": unread_count,
    }


def _is_read_answered_ask(row, entry, read_seq, needs_review):
    """True for an ordinary answered Ask Now fully read to its latest
    agent reply -- the one delivered thread that no longer awaits the
    user's confirmation. A legacy ask row (stored intent NULL) derives
    the question intent from its `ask` flag via `intent_of`; a row with
    no `ask` evidence (an older schema) never qualifies."""
    if needs_review or row.get("status") != "answered":
        return False
    if not row.get("ask") or outcomes_mod.intent_of(row) != "question":
        return False
    agent_ids = entry.get("agent_ids") or []
    return bool(agent_ids) and read_seq >= agent_ids[-1]


def _is_live(row):
    return (
        row.get("status") in LIVE_STATUSES
        and row.get("confirmation") != "corrected"
        and not row.get("handled_at")
    )


def document_activity(store, *, doc_id=None):
    """The buckets of the Overview and Runs-document threads (all of them, or
    one document's), for their pages' badges and the inbox. Methodology
    threads are never in it, and these are never in a round's `activity`."""
    return activity(store, doc_id=doc_id, documents=True)


def activity(store, *, doc_id=None, topic_id=None, documents=False):
    """The cockpit buckets for a topic or document.

    `documents=True` reads the Overview/Runs-document threads instead of the
    methodology ones (`document_activity`).

    One grouped query each for annotations, reply stats, reads
    and outcomes; document bodies are never loaded. Each bucket is
    distinct-thread and deterministic (newest thread activity first)."""
    params = ()
    where = "visibility='published' AND doc_id IS NOT NULL"
    if doc_id is not None:
        where += " AND doc_id=?"
        params = (doc_id,)
    if topic_id is not None:
        where += " AND doc_id IN (SELECT doc_id FROM discussion_docs WHERE topic_id=?)"
        params += (topic_id,)
    rows = [
        dict(r)
        for r in store.conn.execute(
            f"SELECT * FROM annotations WHERE {where} ORDER BY number", params
        )
    ]
    docs = _docs_by_id(store)
    archived = _archived_ids(store)
    eligible = []
    for row in rows:
        if (row.get("category") or "read") == "note":
            continue
        if row["id"] in archived:
            continue
        doc = docs.get(row.get("doc_id"))
        if doc is None or (doc.get("doc_kind") in DOCUMENT_KINDS) != documents:
            continue
        eligible.append((row, doc))
    if not eligible:
        return empty_activity()

    ids = [row["id"] for row, _doc in eligible]
    stats = _reply_stats(store, ids)
    reads = reads_by_annotation(store, ids)
    outcomes = outcomes_mod.outcomes_by_annotation(store, ids, current_only=True)

    buckets = {name: [] for name in BUCKETS}
    stamps = {}
    for row, doc in eligible:
        entry = stats.get(
            row["id"],
            {"agent_ids": [], "last_author": None, "user_replied": False},
        )
        read_seq = int(reads.get(row["id"], 0) or 0)
        unread_count = sum(1 for rid in entry["agent_ids"] if rid > read_seq)
        unread_count += _unread_root(row, reads, row["id"], entry["user_replied"])
        thread_outcomes = outcomes.get(row["id"], [])
        latest = thread_outcomes[-1] if thread_outcomes else None
        needs_review = latest is not None and latest.get("kind") == "needs_review"
        # `annotation_awaiting` only reads the last reply's author.
        last_replies = (
            [{"author_type": entry["last_author"]}] if entry["last_author"] else []
        )
        awaiting = annotation_awaiting(row, last_replies)
        live = _is_live(row)
        summary = None

        def add(bucket, _row=row, _doc=doc, _unread=unread_count):
            nonlocal summary
            if summary is None:
                summary = _summary(_row, _doc, _unread)
                stamps[_row["id"]] = _row.get("updated_at") or ""
            buckets[bucket].append(summary)

        if live and unread_count:
            add("unread")
        delivered = row["status"] == "answered"
        if live:
            if _is_read_answered_ask(row, entry, read_seq, needs_review):
                # Answered ask already read to the latest agent reply:
                # no confirmation is pending (and it is not awaiting the
                # agent either). The unread bucket above simply has
                # nothing to add, since the reader is caught up.
                pass
            elif delivered or needs_review or awaiting == "user":
                # Delivered (or refused with needs_review): the next move
                # is the user's confirmation/decision, not the agent's.
                add("review")
            elif awaiting == "agent":
                add("awaiting")
        if (
            row.get("status") != "dismissed"
            and not needs_review
            and any(o.get("kind") == "researched" for o in thread_outcomes)
        ):
            add("researched")

    for name in BUCKETS:
        buckets[name].sort(key=lambda s: s["id"])
        buckets[name].sort(key=lambda s: stamps.get(s["id"], ""), reverse=True)
    return buckets


def _bad(message):
    return ResearchError("USAGE_BAD_VALUE", message, exit_code=2)


def _resolve(store, ident):
    """The annotation row an ident names: an internal id or a full
    address (`DOC-0042/ANN-1`, `topic:<id>/ANN-3`)."""
    if not isinstance(ident, str) or not ident.strip():
        raise _bad("an annotation ident is required")
    ident = ident.strip()
    row = store.conn.execute(
        "SELECT * FROM annotations WHERE id=?", (ident,)
    ).fetchone()
    if row is not None:
        return dict(row)
    from expnote.research.annotation_address import resolve_annotation

    return dict(resolve_annotation(store, ident))


def mark_read(store, ident, reply_seq, *, actor="gui"):
    """Advance the reader's progress on one thread through `reply_seq`.

    `reply_seq` must be the `reply_id` of an agent reply in this same
    annotation, or 0 for a thread an agent opened (its first message was
    seen); anything else is refused and nothing moves. Progress is
    monotonic (`max` semantics in one upsert), so a stale or repeated
    call -- or a reply that lands while it runs -- can never move the
    cursor backwards or past the validated reply. No annotation status
    or version changes; a successful advance appends a `read` event to
    `annotation_events` (the web write pipeline audits the mutation as
    usual). Returns the thread's resulting read state.
    """
    ann = _resolve(store, ident)
    opening = reply_seq == 0 and ann.get("author_type") == "agent"
    if (
        not isinstance(reply_seq, int)
        or isinstance(reply_seq, bool)
        or (reply_seq < 1 and not opening)
    ):
        raise _bad("replySeq must be a positive integer (an agent reply id)")
    if (
        ann["visibility"] != "published"
        or ann.get("category") == "note"
        or not ann.get("doc_id")
        or store.conn.execute(
            "SELECT 1 FROM archive_marks WHERE rec_id=?", (ann["id"],)
        ).fetchone()
    ):
        raise _bad("read progress requires a published document thread")
    reply = store.conn.execute(
        "SELECT reply_id, author_type FROM annotation_replies "
        "WHERE reply_id=? AND annotation_id=?",
        (reply_seq, ann["id"]),
    ).fetchone()
    if opening:
        reply = {"author_type": "agent"}
    if reply is None:
        raise ResearchError(
            "READ_REPLY_NOT_FOUND",
            f"reply {reply_seq} is not a reply of annotation {ann['id']}",
            exit_code=2,
            remediation="mark read through an agent reply shown in this thread",
        )
    if reply["author_type"] != "agent":
        raise ResearchError(
            "READ_REPLY_NOT_AGENT",
            f"reply {reply_seq} of annotation {ann['id']} is not an agent reply",
            exit_code=2,
            remediation="only agent replies advance the reader's progress",
        )
    current = store.conn.execute(
        "SELECT reply_seq FROM annotation_reads WHERE annotation_id=?",
        (ann["id"],),
    ).fetchone()
    before = int(current[0]) if current else 0
    effective = max(before, reply_seq)
    if effective > before or (opening and current is None):
        store.conn.execute(
            "INSERT INTO annotation_reads(annotation_id, reply_seq) VALUES(?,?) "
            "ON CONFLICT(annotation_id) DO UPDATE SET "
            "reply_seq=MAX(reply_seq, excluded.reply_seq)",
            (ann["id"], effective),
        )
        effective = int(
            store.conn.execute(
                "SELECT reply_seq FROM annotation_reads WHERE annotation_id=?",
                (ann["id"],),
            ).fetchone()[0]
        )
        store.event(
            "annotation",
            ann["id"],
            "read",
            {"replySeq": before},
            {"replySeq": effective},
            actor=actor,
        )
    agent_ids = [
        r[0]
        for r in store.conn.execute(
            "SELECT reply_id FROM annotation_replies WHERE annotation_id=? "
            "AND author_type='agent' AND reply_id>? ORDER BY reply_id",
            (ann["id"], effective),
        )
    ]
    last_agent = store.conn.execute(
        "SELECT MAX(reply_id) FROM annotation_replies WHERE annotation_id=? "
        "AND author_type='agent'",
        (ann["id"],),
    ).fetchone()[0]
    return {
        "id": ann["id"],
        "annotationId": ann["id"],
        "replySeq": effective,
        "readSeq": effective,
        "unreadCount": len(agent_ids),
        "lastAgentReplyId": last_agent,
    }

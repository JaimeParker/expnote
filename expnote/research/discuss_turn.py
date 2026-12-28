"""The end of an agent turn on the page: decision threads, briefs, handled items
and the turn check.

- A user who answers an open decision with a question uses "Ask back": a feedback
  item whose target is `dq:<id>`. The decision stays open and waits for the agent.
  The agent replies under the decision (`respond.replies[].to: DQ-n`), and
  `discuss decision reopen` reopens a decision whose stored answer was a question,
  keeping that answer in the thread as the user's words.
- A brief (`BR-n`) is what the agent found in one turn: short markdown stored
  with the round, never edited; the newest is the topic page's "Latest from the
  agent" panel.
- The user marks a feedback item as handled in the Web UI; it then waits for
  nobody until the user reopens it.
- `turn_findings` lists what leaves the page out of date when a turn ends.

Every function takes the caller's AnnotationStore inside the caller's
transaction.
"""

from __future__ import annotations

import json
import re

from expnote.research import annotation_address, doc_supplements
from expnote.research.annotation_store import (
    annotation_awaiting,
    dump,
    replies_by_annotation,
    review_pending,
)
from expnote.research.doc_kinds import DISCUSSION_DOC_KINDS
from expnote.research.errors import ResearchError

BRIEF_LIMIT = 2000
GUIDE = "docs/guides/discussion-agent-guide.md"
ROUND_SELECTOR = re.compile(r"round:(\d+)(?:-(\d+))?")


def _now():
    from expnote.db import now_iso

    return now_iso()


def _bad(message, remediation=None, code="USAGE_BAD_OPTION", exit_code=2):
    return ResearchError(code, message, exit_code=exit_code, remediation=remediation)


def last_event_seq(store):
    return store.conn.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM annotation_events"
    ).fetchone()[0]


def _record(store, entity, ident, action, before, after, actor=None):
    """Record an event and return its sequence number."""
    store.event(entity, ident, action, before, after, actor=actor)
    return last_event_seq(store)


def decision_target(ident):
    return f"dq:{ident}"


def _decision_in_topic(store, ident, topic):
    row = store.get("user_decisions", ident)
    if topic is not None and row["topic_id"] not in (topic, None):
        raise ResearchError(
            "CONFLICT",
            f"{ident} belongs to topic {row['topic_id']}",
            exit_code=5,
            remediation="pass --topic of the decision's topic, or cite a decision "
            "of this topic",
        )
    return row


# ---------------------------------------------------------------- user items


def is_user_item(ann):
    """A feedback item the user wrote that expects an agent's answer.

    Relayed words are left out: the agent recorded them from the terminal
    conversation, where they were answered.
    """
    return (
        ann["visibility"] == "published"
        and ann["author_type"] == "user"
        and ann["origin"] != "relayed"
        and ann["kind"] in ("comment", "edit_suggestion")
    )


def unreplied_user_items(store, topic, rounds=None):
    """User items of `topic` (in `rounds`, a set of numbers, when given) that wait
    for the agent and have no agent reply."""
    items = [
        ann
        for ann in store.rows("annotations")
        if ann["topic_id"] == topic
        and is_user_item(ann)
        # discussed, but owed no reply until handed over
        and not review_pending(ann)
        and (rounds is None or ann["round_no"] in rounds)
    ]
    replies = replies_by_annotation(store, [ann["id"] for ann in items])
    out = []
    for ann in items:
        own = replies.get(ann["id"], [])
        if any(r["author_type"] == "agent" for r in own):
            continue
        if annotation_awaiting(ann, own) != "agent":
            continue
        out.append(ann)
    return out


def reply_targets(store, topic, to, relayed_count):
    """The items one `replies[].to` value names, in order, without duplicates.

    `to` is one value or a list of values: `ANN-n`, `relayed[i]`, `DQ-n`,
    `round:N` or `round:N-M` (every user item of those rounds that has no agent
    reply). Returns [(kind, ident, given)] with kind relayed | annotation |
    decision.
    """
    values = to if isinstance(to, list) else [to]
    if not values:
        raise _bad(
            "replies: `to` is an empty list",
            "name at least one item: ANN-n, DQ-n, relayed[i], round:N or round:N-M",
        )
    out, seen = [], set()

    def add(kind, ident, given):
        if (kind, ident) not in seen:
            seen.add((kind, ident))
            out.append((kind, ident, given))

    for value in values:
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise _bad(f"replies: invalid target {value!r}")
        given = str(value).strip()
        match = re.fullmatch(r"relayed\[(\d+)\]", given)
        if match:
            if int(match[1]) >= relayed_count:
                raise ResearchError(
                    "CONFLICT", "relayed reply index missing", exit_code=5
                )
            add("relayed", int(match[1]), given)
            continue
        match = ROUND_SELECTOR.fullmatch(given)
        if match:
            low = int(match[1])
            high = int(match[2] or match[1])
            if high < low:
                raise _bad(
                    f"replies: {given} runs backwards", "write round:N-M with N <= M"
                )
            items = unreplied_user_items(store, topic, set(range(low, high + 1)))
            if not items:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"{given}: no user item of topic {topic} without an agent reply",
                    exit_code=3,
                    remediation="list the items with `expnote discuss read --all "
                    "--json` and name them by id",
                )
            for ann in items:
                add("annotation", ann["id"], given)
            continue
        if re.fullmatch(r"DQ-\d+", given):
            _decision_in_topic(store, given, topic)
            add("decision", given, given)
            continue
        ann = annotation_address.resolve_annotation(
            store, given, scope=annotation_address.scope_for_topic(topic)
        )
        if ann["topic_id"] is None or ann["topic_id"] != topic:
            raise ResearchError(
                "CONFLICT", "reply belongs to another topic", exit_code=5
            )
        add("annotation", ann["id"], given)
    return out


# ---------------------------------------------------------------- threads


def ask_backs(store, ident):
    target = decision_target(ident)
    return [
        a
        for a in store.rows("annotations")
        if a["target"] == target and a["visibility"] == "published"
    ]


def add_ask_back(store, topic, ident, text, *, actor="gui"):
    """The user's question on an open decision, as a feedback item on it."""
    store.get("discussion_topics", topic)
    row = _decision_in_topic(store, ident, topic)
    if row["status"] != "open":
        raise ResearchError(
            "CONFLICT",
            f"{ident} is {row['status']}; ask back only on an open decision",
            exit_code=5,
            remediation="comment on the topic instead",
        )
    if not isinstance(text, str) or not text.strip():
        raise _bad("the question is empty", code="USAGE_EMPTY_TEXT")
    reserved = store.reserve_annotation("topic", topic)
    at = _now()
    ann = dict(
        number=reserved["number"],
        id=reserved["id"],
        scope_kind=reserved["scope_kind"],
        scope_id=reserved["scope_id"],
        local_no=reserved["local_no"],
        topic_id=topic,
        target=decision_target(ident),
        round_no=store.open_round_no(topic),
        kind="comment",
        origin="ui",
        visibility="published",
        status="open",
        user_rev=store.next_user_rev(),
        body=text,
        anchor_json="{}",
        author_type="user",
        author_id="user",
        created_at=at,
        updated_at=at,
        published_at=at,
    )
    store.insert("annotations", ann)
    store.event("annotation", ann["id"], "create", None, ann, actor=actor)
    row = store.get("annotations", ann["id"])
    scope = annotation_address.scope_of(row)
    row.update(
        {
            "address": annotation_address.render_address(
                scope.kind, scope.id, int(row["local_no"])
            ),
            "label": annotation_address.label_for(row),
            "scope": {"kind": scope.kind, "id": scope.id},
            "localNo": int(row["local_no"]),
            "legacyId": row["id"],
        }
    )
    return row


def _event_seqs(store, ann_ids, reply_ids):
    seqs = {}
    if ann_ids:
        marks = ",".join("?" for _ in ann_ids)
        for entity_id, seq in store.conn.execute(
            "SELECT entity_id, MIN(seq) FROM annotation_events WHERE "
            f"entity_type='annotation' AND entity_id IN ({marks}) GROUP BY entity_id",
            tuple(ann_ids),
        ):
            seqs[("annotation", entity_id)] = seq
    if reply_ids:
        keys = [str(r) for r in reply_ids]
        marks = ",".join("?" for _ in keys)
        for entity_id, seq in store.conn.execute(
            "SELECT entity_id, MIN(seq) FROM annotation_events WHERE "
            f"entity_type='reply' AND entity_id IN ({marks}) GROUP BY entity_id",
            tuple(keys),
        ):
            seqs[("reply", entity_id)] = seq
    return seqs


def thread_index(store):
    """{decision id: [thread entries in order]} for every decision with a thread.

    Entries: the user's ask-backs (`ask-back`), replies under them, the agent's
    replies posted under the decision (`reply`) and answers kept when the
    decision was reopened (`previous-answer`). Consecutive agent replies with the
    same text (one reply to several ask-backs) are shown once.
    """
    asks = [
        a
        for a in store.rows("annotations")
        if str(a["target"] or "").startswith("dq:") and a["visibility"] == "published"
    ]
    ask_ids = {a["id"] for a in asks}
    replies = [
        r for r in store.rows("annotation_replies") if r["annotation_id"] in ask_ids
    ]
    seqs = _event_seqs(store, list(ask_ids), [r["reply_id"] for r in replies])
    big = 10**12
    entries = {}
    for a in asks:
        dq = a["target"][3:]
        scope = annotation_address.scope_of(a)
        entries.setdefault(dq, []).append(
            dict(
                kind="ask-back",
                id=a["id"],
                author="user",
                body=a["body"],
                at=a["created_at"],
                round=a["round_no"],
                handled=bool(a.get("handled_at")),
                status=a["status"],
                seq=seqs.get(("annotation", a["id"]), big),
                address=annotation_address.render_address(
                    scope.kind, scope.id, int(a["local_no"])
                )
                if a.get("local_no") is not None
                else a["id"],
                label=annotation_address.label_for(a),
                scope={"kind": scope.kind, "id": scope.id},
                localNo=int(a["local_no"]) if a.get("local_no") is not None else None,
                legacyId=a["id"],
            )
        )
        for r in replies:
            if r["annotation_id"] != a["id"]:
                continue
            entries[dq].append(
                dict(
                    kind="reply",
                    id=f"reply-{r['reply_id']}",
                    author=r["author_type"],
                    body=r["body"],
                    refs=json.loads(r["refs_json"] or "[]"),
                    to=[a["id"]],
                    at=r["created_at"],
                    round=r["round_no"],
                    model=r["author_model"],
                    seq=seqs.get(("reply", str(r["reply_id"])), big),
                )
            )
    has_thread = store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='decision_thread'"
    ).fetchone()
    # A store read before its v9 migration has no thread table yet.
    for row in store.rows("decision_thread") if has_thread else []:
        entries.setdefault(row["decision_id"], []).append(
            dict(
                kind=row["entry_kind"],
                id=f"T-{row['number']}",
                author=row["author_type"],
                body=row["body"],
                refs=json.loads(row["refs_json"] or "[]"),
                answer=json.loads(row["answer_json"]) if row["answer_json"] else None,
                reason=row["reason"],
                at=row["created_at"],
                round=row["round_no"],
                model=row["author_model"],
                seq=row["event_seq"] or big,
            )
        )
    out = {}
    for dq, items in entries.items():
        items.sort(key=lambda e: (e["seq"], e["at"] or "", e["id"]))
        merged = []
        for entry in items:
            last = merged[-1] if merged else None
            if (
                last
                and entry["kind"] == "reply"
                and last["kind"] == "reply"
                and entry["author"] == last["author"] == "agent"
                and entry["body"] == last["body"]
            ):
                last["to"] = last.get("to", []) + entry.get("to", [])
                continue
            merged.append(dict(entry))
        out[dq] = merged
    return out


def decision_turn(status, thread):
    """Whose turn an open decision is: `needs-you` or `waiting-for-agent`.

    Waiting for the agent when the last entry of its thread is the user's (an
    ask-back not marked handled, or an answer kept on reopening); otherwise it
    needs the user. None for a decision that is not open.
    """
    if status != "open":
        return None
    live = [e for e in thread if not (e["kind"] == "ask-back" and e.get("handled"))]
    if live and live[-1]["author"] == "user":
        return "waiting-for-agent"
    return "needs-you"


def reply_to_decision(
    store, topic, ident, body, *, refs=(), reader=None, round_no=None, model=None
):
    """An agent reply under a decision.

    It answers the decision's ask-backs that wait for the agent (a reply to
    each, so they stop waiting); with none waiting it is posted under the
    decision itself. Returns the ids of the ask-backs it answered.
    """
    row = _decision_in_topic(store, ident, topic)
    backs = ask_backs(store, ident)
    replies = replies_by_annotation(store, [a["id"] for a in backs])
    waiting = [
        a
        for a in backs
        if annotation_awaiting(a, replies.get(a["id"], [])) == "agent"
    ]
    for ann in waiting:
        store.reply(
            ann["id"],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body=body,
            status="answered",
            refs=list(refs),
            reader=reader,
            round_no=round_no,
            author_model=model,
        )
        if reader:
            store.ack(reader, [ann["id"]])
    if waiting:
        return [a["id"] for a in waiting]
    entry = dict(
        decision_id=ident,
        topic_id=row["topic_id"] or row.get("raised_topic") or topic,
        entry_kind="reply",
        author_type="agent",
        body=body,
        refs_json=dump(list(refs)),
        author_model=model,
        author_reader=reader,
        round_no=round_no,
        created_at=_now(),
    )
    entry["event_seq"] = _record(store, "decision-thread", ident, "reply", None, entry)
    store.insert("decision_thread", entry)
    return []


def _answer_words(row):
    """The user's words of a stored answer: what they typed, or the relayed quote."""
    if row["answered_by"] == "relayed" and row["answer_quote"]:
        words = row["answer_quote"]
    else:
        words = row["answer_text"] or ""
    if row["answer_option"] and row["answer_option"] not in words:
        words = f"{row['answer_option']}" + (f" — {words}" if words else "")
    return words or "(empty answer)"


def reopen_decision(
    store, context, ident, *, reason, reply=None, reader=None, model=None
):
    """Reopen an answered decision whose answer was really a question.

    The answer stays in the decision's thread as the user's words; the optional
    reply is posted under it. Refused while a ruling made from the answer is in
    force.
    """
    from expnote.research import discuss_records as records

    row = store.get("user_decisions", ident)
    if not isinstance(reason, str) or not reason.strip():
        raise _bad("say why the decision is reopened", code="USAGE_EMPTY_TEXT")
    if reply is not None and (not isinstance(reply, str) or not reply.strip()):
        raise _bad("the reply is empty", code="USAGE_EMPTY_TEXT")
    if row["status"] != "answered":
        raise ResearchError(
            "CONFLICT",
            f"{ident} is {row['status']}; only an answered decision is reopened",
            exit_code=5,
            remediation="reply under an open decision with replies: [{to: "
            f"{ident}, body: ...}}] in respond",
        )
    rulings = {
        r["target"]: r
        for r in records.ruling_rows(
            context, store, None, include_all=True, project=True
        )
    }
    made = {row["ruling_target"]} if row["ruling_target"] else set()
    made |= {
        m["target"]
        for m in store.rows("ruling_meta")
        if ident in (m.get("basis_id"), m.get("decision_ref"))
    }
    in_force = sorted(
        rulings[records.resolve_target(store, t)]["id"]
        for t in made
        if records.resolve_target(store, t) in rulings
        and rulings[records.resolve_target(store, t)]["inForce"]
    )
    if in_force:
        raise ResearchError(
            "DECISION_RULED",
            f"{ident} cannot be reopened: ruling {', '.join(in_force)} in force was "
            "made from its answer",
            exit_code=5,
        )
    topic = row["topic_id"] or row.get("raised_topic")
    answer = dict(
        option=row["answer_option"],
        text=row["answer_text"],
        quote=row["answer_quote"],
        by=row["answered_by"],
        at=row["answered_at"],
        round=row["answered_round"],
        review=row["answer_review"],
    )
    entry = dict(
        decision_id=ident,
        topic_id=topic,
        entry_kind="previous-answer",
        author_type="user",
        body=_answer_words(row),
        refs_json="[]",
        answer_json=dump(answer),
        reason=reason.strip(),
        author_model=model,
        author_reader=reader,
        round_no=store.open_round_no(topic) if topic else None,
        created_at=_now(),
    )
    entry["event_seq"] = _record(
        store, "decision-thread", ident, "previous-answer", None, entry, actor="agent"
    )
    store.insert("decision_thread", entry)
    at = _now()
    store.conn.execute(
        "UPDATE user_decisions SET status='open', answer_option=NULL, "
        "answer_text=NULL, answered_by=NULL, answer_quote=NULL, answer_review='n/a', "
        "answered_at=NULL, answered_round=NULL, ruling_target=NULL, updated_at=?, "
        "version=version+1 WHERE id=?",
        (at, ident),
    )
    new = store.get("user_decisions", ident)
    store.event(
        "decision-request",
        ident,
        "reopen",
        row,
        dict(new, reason=reason.strip()),
        actor="agent",
    )
    records.clear_review(store, decision_target(ident), drop=True, actor="agent")
    if reader:
        records.ack_decisions(store, reader, [ident])
    answered = []
    if reply is not None:
        answered = reply_to_decision(
            store,
            topic,
            ident,
            reply,
            reader=reader,
            round_no=entry["round_no"],
            model=model,
        )
    return dict(
        decision=records.decision_view(store, new),
        previousAnswer=answer,
        replied=reply is not None,
        answeredAskBacks=answered,
    )


# ---------------------------------------------------------------- handled


def set_handled(store, ids, handled, *, actor="gui"):
    """The user marks feedback items as handled (or reopens them)."""
    changed = []
    for ident in ids:
        ann = store.get("annotations", ident)
        if ann["visibility"] != "published" or ann["author_type"] != "user":
            raise _bad(
                f"{ident} is not the user's own published item",
                "only your own feedback items can be marked as handled",
            )
        if bool(ann.get("handled_at")) == bool(handled):
            continue
        at = _now() if handled else None
        store.conn.execute(
            "UPDATE annotations SET handled_at=?, handled_by=?, user_rev=?, "
            "updated_at=?, version=version+1 WHERE id=?",
            (at, "user" if handled else None, store.next_user_rev(), _now(), ident),
        )
        store.event(
            "annotation",
            ident,
            "handle" if handled else "unhandle",
            {"handled_at": ann.get("handled_at")},
            {"handled_at": at, "topic_id": ann["topic_id"]},
            actor=actor,
        )
        changed.append(ident)
    return changed


def round_items_for_handling(store, topic, round_no, handled):
    """The user items of one round that a round-level "Mark as handled" (the
    items waiting for the agent) or "Reopen" (the items marked handled) acts on."""
    items = [
        ann
        for ann in store.rows("annotations")
        if ann["topic_id"] == topic
        and ann["round_no"] == round_no
        and is_user_item(ann)
    ]
    replies = replies_by_annotation(store, [ann["id"] for ann in items])
    out = []
    for ann in items:
        if handled:
            if annotation_awaiting(ann, replies.get(ann["id"], [])) == "agent":
                out.append(ann["id"])
        elif ann.get("handled_at"):
            out.append(ann["id"])
    return out


# ---------------------------------------------------------------- briefs


def _docs_published_since(store, topic, since_seq):
    # The event's own entity follows a document whose id changed; what is in
    # its payload is the id of that time.
    docs = {
        d["doc_id"]: d
        for d in store.rows("discussion_docs")
        if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS
    }
    owned = doc_supplements.owned_ids(store)
    out = {}
    for seq, ident, after in store.conn.execute(
        "SELECT seq, entity_id, after FROM annotation_events WHERE "
        "entity_type='version' "
        "AND action='create' AND seq>? ORDER BY seq",
        (since_seq,),
    ):
        data = json.loads(after) if after else {}
        doc = docs.get(ident)
        if doc is None or data.get("source") != "publish":
            continue
        out[doc["doc_id"]] = dict(
            docId=doc["doc_id"],
            title=doc["title"],
            path=doc["file_key"],
            kind=doc_supplements.shown_kind(doc, owned),
            label=_seq_label(doc),
            versionSeq=data.get("version_seq"),
            seq=seq,
        )
    return sorted(out.values(), key=lambda d: d["seq"])


def _seq_label(doc):
    from expnote.research.discussions import seq_label

    return seq_label(doc)


def latest_brief(store, topic):
    row = store.conn.execute(
        "SELECT * FROM discussion_briefs WHERE topic_id=? ORDER BY number DESC LIMIT 1",
        (topic,),
    ).fetchone()
    return dict(row) if row else None


def brief_body(value):
    """(body, model) of a `brief:` entry: {model, body}."""
    if not isinstance(value, dict) or set(value) - {"model", "body"}:
        raise _bad(
            "brief takes {model, body}",
            "write brief: {model: <your model>, body: |\\n  <markdown>}",
        )
    return value.get("body"), value.get("model")


def write_brief(store, context, topic, body, *, model, reader=None):
    """Store a brief for the topic's current round; returns its view."""
    from expnote.research import discuss_records as records
    from expnote.research.discuss_review import review_list

    if not isinstance(body, str) or not body.strip():
        raise _bad("the brief is empty", code="USAGE_EMPTY_TEXT")
    if not isinstance(model, str) or not model.strip():
        raise _bad(
            "a brief records its author model",
            "pass --model <your model> (or model: in respond's brief)",
            code="USAGE_EMPTY_TEXT",
        )
    body = body.strip("\n")
    if len(body) > BRIEF_LIMIT:
        raise ResearchError(
            "BRIEF_TOO_LONG",
            f"the brief has {len(body)} characters; the limit is {BRIEF_LIMIT}",
            exit_code=2,
        )
    store.get("discussion_topics", topic)
    previous = latest_brief(store, topic)
    documents = _docs_published_since(
        store, topic, previous["event_seq"] if previous else 0
    )
    open_decisions = []
    threads = thread_index(store)
    for d in records.list_decisions(store, topic=topic, status="open"):
        open_decisions.append(
            dict(
                id=d["id"],
                question=d["question"],
                turn=decision_turn("open", threads.get(d["id"], [])),
            )
        )
    to_confirm = [c["target"] for c in review_list(context, store, topic)]
    number = (
        store.conn.execute(
            "SELECT COALESCE(MAX(number),0) FROM discussion_briefs"
        ).fetchone()[0]
        + 1
    )
    row = dict(
        number=number,
        id=f"BR-{number:04d}",
        topic_id=topic,
        round_no=store.open_round_no(topic)
        or max(
            (
                r["round_no"]
                for r in store.rows("discussion_rounds")
                if r["topic_id"] == topic
            ),
            default=None,
        ),
        body=body,
        author_model=model.strip(),
        author_reader=reader,
        documents_json=dump(
            [{k: v for k, v in d.items() if k != "seq"} for d in documents]
        ),
        open_decisions_json=dump(open_decisions),
        to_confirm_json=dump(to_confirm),
        created_at=_now(),
    )
    row["event_seq"] = _record(store, "brief", row["id"], "create", None, row)
    store.insert("discussion_briefs", row)
    return brief_view(store, row)


def brief_view(store, row, decisions=None):
    """A brief as pages and commands show it: its records with live state."""
    if decisions is None:
        decisions = {d["id"]: d for d in store.rows("user_decisions")}
    opened = json.loads(row["open_decisions_json"] or "[]")
    for entry in opened:
        current = decisions.get(entry["id"])
        entry["status"] = current["status"] if current else None
    return dict(
        id=row["id"],
        topic=row["topic_id"],
        round=row["round_no"],
        body=row["body"],
        model=row["author_model"],
        at=row["created_at"],
        documents=json.loads(row["documents_json"] or "[]"),
        openDecisions=opened,
        toConfirm=json.loads(row["to_confirm_json"] or "[]"),
    )


def briefs(store, topic):
    """The topic's briefs, newest first."""
    decisions = {d["id"]: d for d in store.rows("user_decisions")}
    return [
        brief_view(store, row, decisions)
        for row in sorted(
            (b for b in store.rows("discussion_briefs") if b["topic_id"] == topic),
            key=lambda b: b["number"],
            reverse=True,
        )
    ]


# ---------------------------------------------------------------- turn check


def last_respond_seq(store, topic):
    row = store.conn.execute(
        "SELECT MAX(seq) FROM annotation_events WHERE entity_type='topic' "
        "AND entity_id=? AND action='respond'",
        (topic,),
    ).fetchone()
    return row[0] or 0


def record_respond(store, topic, round_no):
    return _record(store, "topic", topic, "respond", None, {"round": round_no})


def unpublished_documents(store, context, topic):
    """Files in the topic folder named like documents that are not tracked."""
    from expnote.research.discussions import DOC_NAME, topic_root
    from expnote.research.storage_paths import file_path

    root = topic_root(context, store, topic)
    if not root.is_dir():
        return []
    tracked = set()
    for doc in store.rows("discussion_docs"):
        if doc["topic_id"] == topic and doc["doc_kind"] in DISCUSSION_DOC_KINDS:
            try:
                tracked.add(file_path(context.resolved, doc["file_key"]).resolve())
            except (ResearchError, OSError, ValueError):
                continue
    found = []
    for folder in (root, root / "reports", root / "supplements"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if DOC_NAME.fullmatch(path.name) and path.resolve() not in tracked:
                found.append(path.relative_to(root).as_posix())
    return found


def _topic_of_event(store, entity, ident, before, after, cache):
    for data in (after, before):
        if isinstance(data, dict) and data.get("topic_id"):
            return data["topic_id"]
    if entity == "reply" and isinstance(after, dict):
        ann = cache["ann"].get(after.get("annotation_id"))
        return ann["topic_id"] if ann else None
    if entity == "decision-request":
        row = cache["dq"].get(ident)
        return (row["topic_id"] or row.get("raised_topic")) if row else None
    if entity == "confirmation":
        if ident.startswith("ANN-"):
            ann = cache["ann"].get(ident)
            return ann["topic_id"] if ann else None
        if ident.startswith("dq:"):
            row = cache["dq"].get(ident[3:])
            return (row["topic_id"] or row.get("raised_topic")) if row else None
        meta = cache["meta"].get(ident)
        return meta["topic_id"] if meta else None
    if entity == "round":
        return ident
    return None


def user_activity_since(store, topic, since_seq):
    """What the user did in the topic after event `since_seq`, and documents
    published after it: [{seq, what}]."""
    cache = dict(
        ann={a["id"]: a for a in store.rows("annotations")},
        dq={d["id"]: d for d in store.rows("user_decisions")},
        meta={m["target"]: m for m in store.rows("ruling_meta")},
    )
    docs = {
        d["doc_id"]
        for d in store.rows("discussion_docs")
        if d["topic_id"] == topic and d["doc_kind"] in DISCUSSION_DOC_KINDS
    }
    found = []
    for seq, entity, ident, actor, action, before, after in store.conn.execute(
        "SELECT seq, entity_type, entity_id, actor, action, before, after FROM "
        "annotation_events WHERE seq>? ORDER BY seq",
        (since_seq,),
    ):
        before = json.loads(before) if before else None
        after = json.loads(after) if after else None
        if entity == "version" and action == "create":
            # `ident`, not the payload: it follows a document whose id changed.
            if ident in docs and (after or {}).get("source") == "publish":
                found.append(dict(seq=seq, what=f"published {ident}"))
            continue
        if entity == "annotation" and action == "ingest":
            if (after or {}).get("topic_id") == topic:
                found.append(dict(seq=seq, what=f"imported comment {ident}"))
            continue
        if actor != "gui":
            continue
        if _topic_of_event(store, entity, ident, before, after, cache) != topic:
            continue
        found.append(dict(seq=seq, what=f"{entity} {action} {ident}"))
    return found


def answers_needing_follow_up(store, topic, since_seq):
    """Decisions the user answered after `since_seq` with neither a ruling made
    from the answer nor an agent reply under the decision after it."""
    threads = thread_index(store)
    made = {
        m.get(key)
        for m in store.rows("ruling_meta")
        for key in ("basis_id", "decision_ref")
        if m.get(key)
    }
    out = []
    for row in store.rows("user_decisions"):
        if row["status"] != "answered" or row["answered_by"] != "user":
            continue
        if (row["topic_id"] or row.get("raised_topic")) != topic:
            continue
        answer_seq = (
            store.conn.execute(
                "SELECT MAX(seq) FROM annotation_events WHERE entity_type="
                "'decision-request' AND entity_id=? AND action='answer'",
                (row["id"],),
            ).fetchone()[0]
            or 0
        )
        if answer_seq <= since_seq:
            continue
        if row["ruling_target"] or row["id"] in made:
            continue
        if any(
            e["author"] == "agent" and e["seq"] > answer_seq
            for e in threads.get(row["id"], [])
        ):
            continue
        answer = " — ".join(x for x in (row["answer_option"], row["answer_text"]) if x)
        out.append(dict(id=row["id"], question=row["question"], answer=answer))
    return out


def turn_findings(store, context, topic, *, since_respond=None):
    """What would leave the page out of date if the agent's turn ended now.

    Map diagnostics are attached separately to command output: they must never
    become blocking findings or change the turn-check exit status. Blueprint
    warnings (`BLUEPRINT_STEP_TEXT_STALE`, `BLUEPRINT_UNPLACED_RECORDS`,
    `BLUEPRINT_PROPOSAL_WAITING`) are likewise separate and non-blocking:
    they ride on the payload as `blueprintWarnings` (see
    `turn_check_payload`) and never appear in these findings.

    `since_respond`: the event number of the last `respond` (default: the
    latest recorded one).
    """
    findings = []
    since = last_respond_seq(store, topic) if since_respond is None else since_respond
    files = unpublished_documents(store, context, topic)
    if files:
        findings.append(
            dict(
                code="UNPUBLISHED_DOCUMENTS",
                message=f"{len(files)} document(s) in the topic folder are not "
                "published, so the page does not show them: " + ", ".join(files),
                remediation="publish them: expnote discuss publish "
                + " ".join(files)
                + " --apply (move scratch files out of the topic folder)",
                items=files,
            )
        )
    answers = answers_needing_follow_up(store, topic, since)
    if answers:
        ids = [a["id"] for a in answers]
        findings.append(
            dict(
                code="ANSWER_NEEDS_FOLLOW_UP",
                message="answered since the last respond, with no ruling made from "
                "the answer and no reply under the decision: "
                + ", ".join(ids)
                + ". An answer written as a question should be reopened or replied "
                "to.",
                remediation="make a ruling (rulings: [{decision: DQ-n, ...}]) or "
                "reply under it (replies: [{to: DQ-n, body: ...}]); for an answer "
                "that is a question: expnote discuss decision reopen DQ-n --reason "
                "'...' --reply '...' --apply",
                items=answers,
            )
        )
    open_round = store.open_round_no(topic)
    if open_round is not None:
        items = unreplied_user_items(store, topic, {open_round})
        if items:
            ids = [a["id"] for a in items]
            findings.append(
                dict(
                    code="USER_ITEMS_UNREPLIED",
                    message=f"user items of the open round {open_round} without an "
                    "agent reply: " + ", ".join(ids),
                    remediation="reply in respond (replies: [{to: [ids] or "
                    f"round:{open_round}, body: ...}}]); items the user already "
                    "considers done they mark as handled in the Web UI",
                    items=ids,
                )
            )
    brief = latest_brief(store, topic)
    activity = user_activity_since(store, topic, brief["event_seq"] if brief else 0)
    if activity:
        findings.append(
            dict(
                code="NO_BRIEF_SINCE_USER_ACTIVITY",
                message=(
                    f"no brief since the user's activity or new documents "
                    f"({len(activity)} event(s) after "
                    + (
                        f"{brief['id']} of {brief['created_at']}"
                        if brief
                        else "the start of the topic"
                    )
                    + "): the page does not say what this turn found"
                ),
                remediation="write brief: {model: <your model>, body: |...} in "
                "respond, or expnote discuss brief --body-file F --model M --apply",
                items=[a["what"] for a in activity[-20:]],
            )
        )
    return findings


def blueprint_turn_warnings(store):
    """Non-blocking blueprint warnings for `turn check`: stale step text,
    unplaced live records and a waiting proposal. A project with no
    blueprint (no approved and no proposed version) gets none."""
    from expnote.research import methodology_blueprint as blueprint

    return blueprint.blueprint_warnings(store)


def with_blueprint_warnings(store, data):
    """Attach `blueprintWarnings` to a turn-check payload dict, separate
    from the blocking `findings` (mirrors `with_map_diagnostics`)."""
    data["blueprintWarnings"] = blueprint_turn_warnings(store)
    return data


def turn_check_payload(store, context, topic, *, since_respond=None):
    """The `turn check` payload: blocking `findings` plus the non-blocking
    `blueprintWarnings`. `clean` and the exit status follow `findings`
    only, so blueprint warnings alone never fail a turn check."""
    findings = turn_findings(store, context, topic, since_respond=since_respond)
    return {
        "topic": topic,
        "clean": not findings,
        "findings": findings,
        "blueprintWarnings": blueprint_turn_warnings(store),
    }

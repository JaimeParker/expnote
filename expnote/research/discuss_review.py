"""Agent-side review commands: list, confirm on the user's instruction, flag,
supersede a restated ruling, and reword an unreviewed ruling in place.

Every function takes the caller's AnnotationStore inside the caller's
transaction; decision-store writes take the caller's DecisionStore.
"""

from __future__ import annotations

import re

from expnote.research import annotation_address
from expnote.research import discuss_records as records
from expnote.research.errors import ResearchError

AGENT_FOR_USER = "agent-for-user"


def _error(code, message, *, exit_code, remediation=None):
    return ResearchError(code, message, exit_code=exit_code, remediation=remediation)


def _authorized(words, what):
    """The user's words (`--authorized-by`); refused when empty (USER_ONLY)."""
    from expnote.research.writes import require_authorization

    try:
        return require_authorization(words, what)
    except ResearchError as error:
        error.remediation = (
            "pass --authorized-by with the user's own words instructing it; "
            "without them the user acts in the Web UI"
        )
        raise


def _rulings(context, store):
    return records.ruling_rows(context, store, None, include_all=True, project=True)


def _execution_number(context, number):
    """True when `number` is a decision of the project side (not a ruling)."""
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as decisions:
        row = decisions.get(number) if decisions else None
    return row is not None and row.get("domain") != "methodology"


def ruling_for(context, store, ref, rulings=None):
    """The ruling row named by `ref`: its id, `#N`, `D-N`, a number or its target."""
    rulings = rulings if rulings is not None else _rulings(context, store)
    text = str(ref).strip()
    target = text if re.fullmatch(r"decision:\w+:\d+", text) else None
    if target is None:
        target = records.ruling_ref_target(text, rulings)
    if target is None:
        match = re.search(r"(\d+)$", text)
        if match and re.fullmatch(r"(?:[A-Za-z]+-)*\d+|#\d+", text):
            target = next(
                (r["target"] for r in rulings if r["number"] == int(match[1])), None
            )
    found = next((r for r in rulings if r["target"] == target), None)
    if found is not None:
        return found
    match = re.search(r"(\d+)$", text)
    if match and _execution_number(context, int(match[1])):
        raise _error(
            "RULING_DOMAIN_MISMATCH",
            f"{ref} is an execution decision, not a methodology ruling",
            exit_code=2,
            remediation="name a ruling recorded through discussions "
            "(expnote discuss rulings --project-wide --all)",
        )
    raise _error(
        "ADDRESS_NOT_FOUND",
        f"no ruling {ref!r}",
        exit_code=3,
        remediation="list rulings with expnote discuss rulings --project-wide --all",
    )


def _ann_fields(ann):
    """Address fields appended to a review card, in fixed order."""
    scope = annotation_address.scope_of(ann)
    local_no = ann.get("local_no") if isinstance(ann, dict) else None
    return {
        "address": annotation_address.render_address(
            scope.kind, scope.id, int(local_no)
        )
        if local_no is not None
        else ann.get("id"),
        "label": annotation_address.label_for(ann),
        "scope": {"kind": scope.kind, "id": scope.id},
        "localNo": int(local_no) if local_no is not None else None,
        "legacyId": ann.get("id"),
    }


def resolve_target(context, store, ref, rulings=None):
    """Canonical review target of `ref`.

    Accepted: relayed words `ANN-0001`, a full annotation address such as
    `DOC-0042/ANN-1` (resolved once to the internal id, which is what the
    confirmations and flags store); a decision question `DQ-0007` or
    `dq:DQ-0007` (its relayed answer); a ruling as `decision:<scope>:<n>`, its
    id (`TOY-DEC-0001`), `#N`, `D-N` or its number. A bare local `ANN-1`
    with no document context raises ADDRESS_NEEDS_SCOPE.
    """
    text = str(ref).strip()
    if re.fullmatch(r"ANN-\d+", text, re.IGNORECASE) or re.search(
        r"/ANN-\d+$", text, re.IGNORECASE
    ):
        return annotation_address.resolve_annotation(store, text)["id"]
    match = re.fullmatch(r"(?:dq:)?(DQ-\d+)", text)
    if match:
        store.get("user_decisions", match[1])
        return f"dq:{match[1]}"
    return ruling_for(context, store, text, rulings)["target"]


def _not_pending(target, why):
    return _error(
        "REVIEW_NOT_PENDING",
        f"{target} is not awaiting the user's review: {why}",
        exit_code=5,
        remediation="list what awaits review with expnote discuss review list",
    )


def pending_card(context, store, target, *, reviewable=None):
    """The review card of `target`, which must be in force and not yet settled.

    Flagged or not: an agent may confirm, on the user's instruction, any item
    recorded on the user's behalf that the user has not reviewed.
    """
    from expnote.research.discuss_web import pending_relays, reviewable_rulings

    flags = records.review_flags(store)
    notes = {**records.delegated_flags(store), **flags}
    settled = {c["target"] for c in store.rows("user_confirmations")}
    if target.startswith("ANN-"):
        ann = store.get("annotations", target)
        if ann["origin"] != "relayed":
            raise _not_pending(target, "these are not relayed words")
        if target in settled or ann["confirmation"] != "unconfirmed":
            raise _not_pending(target, f"already {ann['confirmation']}")
        if target not in pending_relays(store) and ann["visibility"] != "published":
            raise _not_pending(target, "not published")
        return dict(
            target=target,
            id=target,
            kind="relayed-words",
            topic=ann["topic_id"],
            statement=ann["body"],
            quote=ann["body"],
            needsReview=target in flags,
            adds=(notes.get(target) or {}).get("adds"),
            **_ann_fields(ann),
        )
    if target.startswith("dq:"):
        row = store.get("user_decisions", target[3:])
        if row["status"] != "answered" or row["answered_by"] != "relayed":
            raise _not_pending(target, "no relayed answer")
        if row["answer_review"] != "unreviewed":
            raise _not_pending(target, f"answer already {row['answer_review']}")
        answer = " — ".join(x for x in (row["answer_option"], row["answer_text"]) if x)
        return dict(
            target=target,
            id=row["id"],
            kind="decision-answer",
            topic=row["topic_id"],
            statement=f"{row['question']} → {answer}",
            quote=row["answer_quote"],
            needsReview=target in flags,
            adds=(notes.get(target) or {}).get("adds"),
        )
    reviewable = reviewable if reviewable is not None else reviewable_rulings(
        store, context
    )
    card = reviewable.get(target)
    if card is None:
        ruling = next(
            (r for r in _rulings(context, store) if r["target"] == target), None
        )
        if ruling is None:
            raise _error("ADDRESS_NOT_FOUND", f"no ruling {target}", exit_code=3)
        why = (
            "not in force"
            if not ruling["inForce"]
            else f"its review state is {ruling['review']}"
        )
        raise _not_pending(f"{ruling['id']} ({target})", why)
    return dict(
        card,
        kind="ruling",
        statement=card["decided"],
        quote=card.get("basisQuote"),
    )


def review_list(context, store, topic=None):
    """Items in the user's review queue (the Web UI's confirm panel), deduplicated."""
    from expnote.research.discuss_web import round_payload

    seen, items = set(), []
    topics = [
        t["topic_id"]
        for t in store.rows("discussion_topics")
        if topic is None or t["topic_id"] == topic
    ]
    if topic is not None and not topics:
        store.get("discussion_topics", topic)
    for tid in topics:
        for card in round_payload(store, context, tid)["unconfirmed"]:
            if card["target"] in seen:
                continue
            seen.add(card["target"])
            item = dict(
                target=card["target"],
                id=card.get("id") or card["target"],
                kind=card["queueKind"],
                topic=card.get("topic") or card.get("topic_id") or tid,
                statement=card.get("decided") or card.get("body"),
                quote=card.get("quote"),
                adds=card.get("adds"),
                mergedRelay=card.get("mergedRelay"),
                mergedAnswer=card.get("mergedAnswer"),
            )
            if str(card["target"]).startswith("ANN-"):
                try:
                    ann = store.get("annotations", card["target"])
                except ResearchError:
                    ann = None
                if ann is not None:
                    for key, value in _ann_fields(ann).items():
                        item.setdefault(key, value)
            items.append(item)
    return items


def delegated_items(context, store, topic=None, *, queue=None):
    """Items confirmed for the user by an agent under the standing permission
    (delegated confirmation) that the user can still review, newest first.

    Each: target, id, kind, topic, statement, quote, adds, at, and the
    setting it was recorded under (`authorizedBy`, `setBy`). A ruling stands
    for the relayed words and the relayed answer it rests on (as in the
    queue); items the queue already shows are left out (`queue`: its cards).
    """
    from expnote.research.discuss_web import reviewable_rulings

    delegated = records.delegated_flags(store)
    if not delegated:
        return []
    settings = {r["number"]: r for r in store.rows("review_delegation")}
    settled = {c["target"] for c in store.rows("user_confirmations")}
    reviewable = reviewable_rulings(store, context)
    queued = set()
    for card in queue or ():
        queued.update(
            x
            for x in (card["target"], card.get("mergedRelay"), card.get("mergedAnswer"))
            if x
        )
    closes = {
        r["close_basis"]: r
        for r in store.rows("discussion_rounds")
        if r.get("close_basis")
    }
    anns = {a["id"]: a for a in store.rows("annotations")}
    answers = {d["id"]: d for d in store.rows("user_decisions")}
    items, merged = [], set()
    for target, flag in delegated.items():
        item = None
        if target.startswith("ANN-"):
            ann = anns.get(target)
            if (
                ann is None
                or ann["origin"] != "relayed"
                or ann["visibility"] != "published"
                or ann["confirmation"] != "unconfirmed"
                or target in settled
            ):
                continue
            close = closes.get(target)
            item = dict(
                id=target,
                kind="round-close" if close else "relayed-words",
                topic=ann["topic_id"],
                statement=f"Round #{close['round_no']} was closed on these words"
                if close
                else ann["body"],
                quote=ann["body"],
                **_ann_fields(ann),
            )
        elif target.startswith("dq:"):
            row = answers.get(target[3:])
            if (
                row is None
                or row["status"] != "answered"
                or row["answered_by"] != "relayed"
                or row["answer_review"] != "unreviewed"
            ):
                continue
            answer = " — ".join(
                x for x in (row["answer_option"], row["answer_text"]) if x
            )
            item = dict(
                id=row["id"],
                kind="decision-answer",
                topic=row["topic_id"] or row.get("raised_topic"),
                statement=f"{row['question']} → {answer}",
                quote=row["answer_quote"],
            )
        else:
            card = reviewable.get(target)
            if card is None or not card["review"].endswith("-delegated"):
                continue
            item = dict(
                id=card["id"],
                kind="ruling",
                topic=card.get("topic"),
                statement=card["decided"],
                quote=card.get("basisQuote"),
                mergedRelay=card.get("mergedRelay"),
                mergedAnswer=card.get("mergedAnswer"),
            )
            merged.update(x for x in (item["mergedRelay"], item["mergedAnswer"]) if x)
        if topic is not None and item["topic"] != topic:
            continue
        if target in queued:
            continue
        setting = settings.get(flag["delegation"]) or {}
        items.append(
            dict(
                item,
                target=target,
                adds=flag["adds"],
                at=flag["delegated_at"],
                setBy=setting.get("set_by"),
                authorizedBy=setting.get("words"),
            )
        )
    items = [i for i in items if i["target"] not in merged]
    items.sort(key=lambda i: (i["at"], i["target"]), reverse=True)
    return items


def delegate(store, on, *, authorized_by):
    """Turn delegated confirmation on or off on the user's words."""
    words = _authorized(
        authorized_by, "turning delegated confirmation on or off"
    )
    return {
        "reviewDelegation": records.set_review_delegation(
            store, on, set_by="agent-for-user", words=words, actor=AGENT_FOR_USER
        )
    }


def confirm(context, store, decisions, refs, *, authorized_by):
    """Confirm items on the user's explicit instruction (`authorized_by`).

    Records what the Web UI's Confirm records, with `confirmed_by =
    agent-for-user`, the user's words and actor `agent-for-user` in the event
    log. An item whose card also stood for another target in the list (merged
    relayed words or answer) is settled once and reported in `alsoSettled`.
    """
    from expnote.research.discuss_web import apply_review, reviewable_rulings

    words = _authorized(authorized_by, "confirming a recorded item")
    rulings = _rulings(context, store)
    reviewable = reviewable_rulings(store, context)
    targets, cards = [], []
    for ref in refs:
        target = resolve_target(context, store, ref, rulings)
        if target in targets:
            continue
        targets.append(target)
    also = set()
    for target in targets:
        card = pending_card(context, store, target, reviewable=reviewable)
        cards.append(card)
        also.update(x for x in (card.get("mergedRelay"), card.get("mergedAnswer")) if x)
    order = [t for t in targets if t not in also]
    result = apply_review(
        store,
        context,
        decisions,
        order,
        state="confirmed",
        actor=AGENT_FOR_USER,
        authorization=words,
    )
    return {
        "confirmed": [
            dict(
                target=c["target"],
                id=c.get("id"),
                kind=c["kind"],
                statement=c["statement"],
            )
            for c in cards
            if c["target"] in order
        ],
        "alsoSettled": sorted(also & set(targets)),
        "authorizedBy": words,
        "_decision_scopes": result["_decision_scopes"],
    }


def flag(context, store, ref, *, adds):
    """Put an item in the user's review queue with a note on what it adds."""
    target = resolve_target(context, store, ref)
    card = pending_card(context, store, target)
    note = records.adds_text(adds)
    if note is None:
        raise _error(
            "USAGE_EMPTY_TEXT",
            "flag needs --adds: what the agent's wording adds",
            exit_code=2,
        )
    records.flag_review(store, target, note, by="cli")
    return {"flagged": dict(target=target, id=card.get("id"), adds=note)}


def supersede(context, store, decisions, old_ref, new_ref, *, reason, authorized_by):
    """OLD is restated by NEW: OLD becomes superseded by NEW (user's instruction).

    OLD leaves the queue and the rulings in force; its basis stays reachable
    from NEW (`restatedFrom`). When NEW is in no main decision it takes OLD's
    place in OLD's main decision.
    """
    from expnote.research import main_decisions

    words = _authorized(authorized_by, "retiring a ruling")
    if not isinstance(reason, str) or not reason.strip():
        raise _error(
            "USAGE_EMPTY_TEXT", "say why with --reason", exit_code=2
        )
    rulings = _rulings(context, store)
    old = ruling_for(context, store, old_ref, rulings)
    new = ruling_for(context, store, new_ref, rulings)
    if old["target"] == new["target"]:
        raise _error(
            "RULING_SUPERSEDE_SELF",
            f"{old['id']} cannot supersede itself",
            exit_code=2,
            remediation="name the later ruling that restates it with --by",
        )
    for label, row in (("the old ruling", old), ("the new ruling", new)):
        if not row["inForce"]:
            raise _error(
                "RULING_NOT_IN_FORCE",
                f"{label} {row['id']} is not in force ({row['status']})",
                exit_code=5,
                remediation="list rulings in force with expnote discuss rulings "
                "--project-wide",
            )
    old_scope = old.get("scope", "research")
    if old_scope != new.get("scope", "research") or (
        old.get("domain") != new.get("domain")
    ):
        raise _error(
            "RULING_DOMAIN_MISMATCH",
            f"{old['id']} and {new['id']} are in different domains or scopes",
            exit_code=2,
        )
    current = decisions.get(old["number"])
    decisions.transition(
        old["number"],
        "superseded",
        expected_version=current["version"],
        actor=AGENT_FOR_USER,
        superseded_by=new["number"],
    )
    store.event(
        "ruling",
        old["target"],
        "supersede",
        {"status": "confirmed"},
        {
            "status": "superseded",
            "by": new["target"],
            "reason": reason.strip(),
            "authorization": words,
        },
        actor=AGENT_FOR_USER,
    )
    records.clear_review(store, old["target"], actor=AGENT_FOR_USER)
    joined = None
    owner = {m["target"]: m["main_id"] for m in store.rows("main_decision_members")}
    if old["target"] in owner and new["target"] not in owner:
        group = main_decisions._get(store, owner[old["target"]])
        members = list(group["members"])
        members.insert(members.index(old["target"]) + 1, new["target"])
        main_decisions._set_members(store, group["id"], members)
        main_decisions._touch(store, group)
        main_decisions._event(
            store,
            group["id"],
            "members",
            {"members": group["members"]},
            {"members": members},
        )
        joined = group["id"]
    return {
        "superseded": old["id"],
        "by": new["id"],
        "reason": reason.strip(),
        "authorizedBy": words,
        "joinedMainDecision": joined,
        "_decision_scopes": [old_scope],
    }


REWORD_KEYS = {"target", "title", "decided", "reason", "why", "clear_flag", "adds"}


def reword(
    context,
    store,
    decisions,
    ref,
    *,
    title=None,
    decided=None,
    reason=None,
    why,
    clear_flag=False,
    adds=None,
    rulings=None,
):
    """Reword an unreviewed agent-worded ruling in place (same id, version + 1).

    Refused on a ruling in the user's own words, one the user reviewed
    (confirmed, corrected, rejected), and one not in force. The flag is kept
    unless `clear_flag` (drop the flag and its note) or `adds` (set or replace
    the note).
    """
    ruling = ruling_for(context, store, ref, rulings)
    if clear_flag and adds is not None:
        raise _error(
            "USAGE_BAD_OPTION",
            "--clear-flag and --adds cannot be combined",
            exit_code=2,
            remediation="drop the flag with --clear-flag, or set its note with --adds",
        )
    if not isinstance(why, str) or not why.strip():
        raise _error("USAGE_EMPTY_TEXT", "say why with --why", exit_code=2)
    if not ruling["inForce"] or not records.awaiting_user(ruling["review"]):
        state = ruling["review"] if ruling["inForce"] else ruling["status"]
        raise _error(
            "RULING_NOT_REWORDABLE",
            f"{ruling['id']} cannot be reworded: {state} "
            f"({records.REVIEW_LABELS.get(state, 'not in force')})",
            exit_code=5,
            remediation="only an agent-worded ruling in force that the user has "
            "not confirmed, corrected or rejected can be reworded; for anything "
            "else ask the user",
        )
    clean = {}
    for key, value in (("title", title), ("decided", decided), ("reason", reason)):
        if value is None:
            continue
        if not isinstance(value, str) or (key != "reason" and not value.strip()):
            raise _error("USAGE_EMPTY_TEXT", f"the new {key} is empty", exit_code=2)
        clean[key] = " ".join(value.split()) if key == "title" else value.strip()
    if not clean:
        raise _error(
            "USAGE_BAD_OPTION",
            "give at least one of --title, --decided, --reason",
            exit_code=2,
        )
    note = records.adds_text(adds) if adds is not None else None
    current = decisions.get(ruling["number"])
    before = {k: current[k] for k in ("title", "decided", "reason")}
    row = decisions.reword(
        ruling["number"],
        title=clean.get("title"),
        decided=clean.get("decided"),
        reason=clean.get("reason"),
        why=why.strip(),
        actor="agent",
    )
    store.event(
        "ruling",
        ruling["target"],
        "reword",
        dict(before, version=current["version"]),
        dict(clean, version=row["version"], why=why.strip()),
        actor="agent",
    )
    flagged = "unchanged"
    if clear_flag:
        records.clear_review(store, ruling["target"], drop=True, actor="agent")
        flagged = "dropped"
    elif note is not None:
        queued = records.queue_review(store, ruling["target"], note, by="agent")
        flagged = "set" if queued == "queued" else "confirmed-for-user"
    return dict(
        id=ruling["id"],
        target=ruling["target"],
        version=row["version"],
        previous=before,
        now={k: row[k] for k in ("title", "decided", "reason")},
        flag=flagged,
    )


def reword_batch(context, store, decisions, entries):
    """Apply a list of rewords (`reword: [{target, title?, decided?, reason?,
    why, clear_flag?, adds?}]`); all or nothing."""
    if isinstance(entries, dict) and set(entries) == {"reword"}:
        entries = entries["reword"]
    if not isinstance(entries, list) or not entries:
        raise _error(
            "USAGE_BAD_OPTION",
            "the reword file is a list (or reword: [...]) of {target, title, "
            "decided, reason, why, clear_flag, adds}",
            exit_code=2,
        )
    rulings = _rulings(context, store)
    out = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - REWORD_KEYS or not entry.get(
            "target"
        ):
            raise _error(
                "USAGE_BAD_OPTION",
                f"invalid reword entry {entry!r}",
                exit_code=2,
                remediation=f"entries take: {', '.join(sorted(REWORD_KEYS))}",
            )
        out.append(
            reword(
                context,
                store,
                decisions,
                entry["target"],
                title=entry.get("title"),
                decided=entry.get("decided"),
                reason=entry.get("reason"),
                why=entry.get("why"),
                clear_flag=bool(entry.get("clear_flag")),
                adds=entry.get("adds"),
                rulings=rulings,
            )
        )
    return out

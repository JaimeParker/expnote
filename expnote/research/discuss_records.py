"""Discussion records kept beside the feedback: rulings with category and review
state, user decisions (questions with options), the consensus record, the
project roadmap and the summary outline check.

Every function takes the caller's AnnotationStore inside the caller's
transaction; decision-store writes take the caller's DecisionStore.
"""

from __future__ import annotations

import json
import re

from expnote.path_guard import (
    NotRegularFileError,
    UnreadableFileError,
    open_regular_nofollow,
)
from expnote.research.errors import ResearchError

CATEGORIES = ("constraint", "definition", "direction", "rejected-route", "process")
CATEGORY_TITLES = {
    "constraint": "Constraints",
    "definition": "Definitions",
    "direction": "Direction choices",
    "rejected-route": "Rejected routes",
    "process": "Process rules",
}
LEVELS = ("topic", "project")
DEFAULT_SUMMARY_SECTIONS = (
    "Background",
    "Goal",
    "Materials",
    "Methodology",
    "Results",
    "Discussion",
    "Conclusions",
    "Open decisions",
)
SUMMARY_TEMPLATE_FILE = "discussion-summary.md"
REVIEW_LABELS = {
    "user": "typed by the user",
    "relayed": "relayed by agent from your words; not flagged for review",
    "relayed-unreviewed": "relayed by agent, flagged for your review",
    "relayed-reviewed": "relayed by agent, reviewed by the user",
    "comment": "worded by agent from your comment; not flagged for review",
    "comment-unreviewed": "worded by agent from your comment, flagged for your review",
    "comment-reviewed": "worded by agent from your comment, reviewed by the user",
    "proposed": "proposed by agent, not in force",
    "corrected": "relayed by agent, corrected by the user",
    "rejected": "relayed by agent, rejected by the user",
    "relayed-delegated": "relayed by agent, confirmed for you by the agent under "
    "your standing permission",
    "comment-delegated": "worded by agent from your comment, confirmed for you by "
    "the agent under your standing permission",
}


def _bad(message, remediation=None, code="USAGE_BAD_OPTION", exit_code=2):
    return ResearchError(code, message, exit_code=exit_code, remediation=remediation)


def _conflict(message, remediation=None):
    return ResearchError("CONFLICT", message, exit_code=5, remediation=remediation)


def _now():
    from expnote.db import now_iso

    return now_iso()


def _targets(row):
    return {str(t).strip("[]") for t in row.get("targets", [])}


def decision_target(row):
    return f"decision:{row.get('scope', 'research')}:{row['number']}"


def _decision_number(ref):
    match = re.search(r"(\d+)$", str(ref))
    if not match:
        raise _bad(f"not a decision reference: {ref}")
    return int(match[1])


# ---------------------------------------------------------------- rulings


def _meta(store):
    return {r["target"]: r for r in store.rows("ruling_meta")}


def _confirmed_targets(store):
    return {
        c["target"]
        for c in store.rows("user_confirmations")
        if c["state"] == "confirmed"
    }


# ---------------------------------------------------------------- review flags


def review_flags(store):
    """{target: row} of the items flagged as needing the user's review."""
    return {
        r["target"]: r for r in store.rows("review_flags") if r["needs_review"]
    }


def adds_text(adds):
    """The `adds` note, stripped; None when not given. Empty text is refused."""
    if adds is None:
        return None
    if not isinstance(adds, str) or not adds.strip():
        raise _bad(
            "the adds note is empty",
            "say what your wording adds beyond the user's words, or leave adds out",
            code="USAGE_EMPTY_TEXT",
        )
    return " ".join(adds.split())


def flag_review(store, target, adds, *, by="cli", actor=None):
    """Mark `target` as needing the user's review; set or replace its note.

    An item confirmed for the user under the standing permission goes back to
    the queue (its delegation mark is cleared).
    """
    at = _now()
    before = store.conn.execute(
        "SELECT * FROM review_flags WHERE target=?", (target,)
    ).fetchone()
    store.conn.execute(
        "INSERT INTO review_flags(target, needs_review, adds, flagged_at, "
        "flagged_by, cleared_at, delegated_at, delegation) "
        "VALUES(?,1,?,?,?,NULL,NULL,NULL) ON CONFLICT(target) DO "
        "UPDATE SET needs_review=1, adds=excluded.adds, "
        "flagged_at=excluded.flagged_at, flagged_by=excluded.flagged_by, "
        "cleared_at=NULL, delegated_at=NULL, delegation=NULL",
        (target, adds, at, by),
    )
    store.event(
        "review-flag",
        target,
        "flag",
        dict(before) if before else None,
        {"needs_review": 1, "adds": adds},
        actor=actor,
    )


# ---------------------------------------------------------------- delegated review


def review_delegation(store):
    """The project's delegated-confirmation setting (off when never set).

    {on, number, setBy, words, at}: `setBy` is `user-ui` (the Web UI) or
    `agent-for-user` (an agent on the user's words, `words`).
    """
    row = store.conn.execute(
        "SELECT * FROM review_delegation ORDER BY number DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return dict(on=False, number=None, setBy=None, words=None, at=None)
    return dict(
        on=bool(row["enabled"]),
        number=row["number"],
        setBy=row["set_by"],
        words=row["words"],
        at=row["at"],
    )


def set_review_delegation(store, on, *, set_by, words=None, actor=None):
    """Turn delegated confirmation on or off; the user's act.

    `set_by='user-ui'` from the Web UI, or `agent-for-user` with the user's
    words. Turning it on settles nothing already in the queue.
    """
    if not isinstance(on, bool):
        raise _bad("on must be true or false")
    if set_by not in ("user-ui", "agent-for-user"):
        raise _bad("set_by is user-ui or agent-for-user")
    words = words.strip() if isinstance(words, str) and words.strip() else None
    if set_by == "agent-for-user" and words is None:
        raise ResearchError(
            "USER_ONLY",
            "turning delegated confirmation on or off is the user's decision",
            exit_code=7,
            remediation="pass --authorized-by with the user's own words "
            "instructing it; without them the user switches it in the Web UI",
        )
    before = review_delegation(store)
    at = _now()
    store.conn.execute(
        "INSERT INTO review_delegation(enabled, set_by, words, at) VALUES(?,?,?,?)",
        (int(on), set_by, words, at),
    )
    after = review_delegation(store)
    store.event(
        "review-delegation",
        "project",
        "on" if on else "off",
        before,
        after,
        actor=actor,
    )
    return after


def queue_review(store, target, adds, *, by="cli"):
    """Put `target` in the user's review queue with its `adds` note.

    While delegated confirmation is on, the item is instead recorded as
    confirmed for the user by the agent under the standing permission: kept
    with its note, out of the queue, listed apart (`delegated_items`), and the
    user can still reject it or put it back in the queue. An item already in
    the queue stays there (its note is replaced). Returns `queued` or
    `delegated`.
    """
    setting = review_delegation(store)
    before = store.conn.execute(
        "SELECT * FROM review_flags WHERE target=?", (target,)
    ).fetchone()
    if not setting["on"] or (before is not None and before["needs_review"]):
        flag_review(store, target, adds, by=by)
        return "queued"
    at = _now()
    store.conn.execute(
        "INSERT INTO review_flags(target, needs_review, adds, flagged_at, "
        "flagged_by, cleared_at, delegated_at, delegation) "
        "VALUES(?,0,?,?,?,NULL,?,?) ON CONFLICT(target) DO "
        "UPDATE SET needs_review=0, adds=excluded.adds, "
        "flagged_at=excluded.flagged_at, flagged_by=excluded.flagged_by, "
        "cleared_at=NULL, delegated_at=excluded.delegated_at, "
        "delegation=excluded.delegation",
        (target, adds, at, by, at, setting["number"]),
    )
    store.event(
        "review-flag",
        target,
        "delegate",
        dict(before) if before else None,
        {"needs_review": 0, "adds": adds, "delegation": setting["number"]},
    )
    return "delegated"


def delegated_flags(store):
    """{target: row} of items confirmed for the user under the standing
    permission and not put back in the queue since."""
    return {
        r["target"]: r
        for r in store.rows("review_flags")
        if not r["needs_review"] and r.get("delegated_at")
    }


def delegated_since(store, seq):
    """Targets delegated by events after event number `seq`, in order."""
    return [
        r[0]
        for r in store.conn.execute(
            "SELECT entity_id FROM annotation_events WHERE seq>? AND "
            "entity_type='review-flag' AND action='delegate' ORDER BY seq",
            (seq,),
        )
    ]


def clear_review(store, target, *, drop=False, actor=None):
    """The need for review is met (or dropped with its note when `drop`).

    An item confirmed for the user under the standing permission
    (`needs_review=0`) is left as it is.
    """
    row = store.conn.execute(
        "SELECT * FROM review_flags WHERE target=?", (target,)
    ).fetchone()
    if row is None:
        return
    if drop:
        store.conn.execute("DELETE FROM review_flags WHERE target=?", (target,))
    elif row["needs_review"]:
        # A reviewed item is not one confirmed under the standing permission,
        # whatever mark an earlier writer left on the row.
        store.conn.execute(
            "UPDATE review_flags SET needs_review=0, cleared_at=?, "
            "delegated_at=NULL, delegation=NULL WHERE target=?",
            (_now(), target),
        )
    else:
        return
    store.event(
        "review-flag",
        target,
        "drop" if drop else "clear",
        dict(row),
        None if drop else {"needs_review": 0},
        actor=actor,
    )


def confirmations(store):
    """{target: row} of the review records (confirmed or corrected)."""
    return {c["target"]: c for c in store.rows("user_confirmations")}


def review_state(row, meta, confirmed, flagged=None, delegated=()):
    """The review state of a ruling.

    `flagged`: targets that need the user's review; an agent-worded ruling not
    yet reviewed is `<kind>-unreviewed` when flagged, `<kind>-delegated` when
    in `delegated` (confirmed for the user under the standing permission),
    else `<kind>` (in force, not queued). None treats every such ruling as
    flagged.
    """
    if row["status"] == "proposed":
        return "proposed"
    origin = (meta or {}).get("origin")
    if origin == "user" or (
        meta is None
        and row.get("confirmed_by") == "user"
        and not row.get("authorization")
    ):
        return "user"
    kind = (
        "comment"
        if (meta or {}).get("basis_source") in ("user-comment", "user-ui")
        else "relayed"
    )
    if row.get("confirmed_by") == "agent-for-user":
        target = decision_target(row)
        if target in confirmed:
            return f"{kind}-reviewed"
        if flagged is None or target in flagged:
            return f"{kind}-unreviewed"
        if target in delegated:
            return f"{kind}-delegated"
        return kind
    if row.get("confirmed_by") == "user":
        return f"{kind}-reviewed"
    return row.get("confirmed_by") or "unknown"


def agent_worded(review):
    """True for a ruling the agent worded on the user's words (reviewable)."""
    return review in ("relayed", "comment") or review.startswith(
        ("relayed-", "comment-")
    )


def awaiting_user(review):
    """Agent-worded and not yet confirmed, corrected or rejected by the user.

    A ruling confirmed for the user under the standing permission counts: the
    user can still review it.
    """
    return review in ("relayed", "comment") or review.endswith(
        ("-unreviewed", "-delegated")
    )


def _basis(row, meta):
    if meta and meta.get("basis_quote"):
        return meta.get("basis_id"), meta["basis_quote"]
    text = row.get("authorization") or ""
    match = re.match(r"^((?:ANN|DQ)-\d+):\s?(.*)$", text, re.S)
    if match:
        return match[1], match[2]
    return None, text or None


def chain_links(store):
    """Structural ruling chain from `ruling_meta`, followed both ways.

    Returns (forward, backward). forward maps a ruling's target to the record
    that reinstates it, which stands for it in every link (roadmap, map,
    decisions). backward maps a reinstatement or a user correction to the
    ruling it acts on. A correction is not followed by links: the user's new
    wording may mean something else, so links to the original lapse.
    """
    forward, backward = {}, {}
    for target, info in _meta(store).items():
        relation = info.get("relation")
        if relation in ("reinstatement", "correction") and info.get("withdraws"):
            backward[target] = info["withdraws"]
            if relation == "reinstatement":
                forward[info["withdraws"]] = target
    return forward, backward


def resolve_target(store, target, forward=None):
    """The target of the record now standing for `target` (follows the chain)."""
    forward = forward if forward is not None else chain_links(store)[0]
    seen = {target}
    while target in forward and forward[target] not in seen:
        target = forward[target]
        seen.add(target)
    return target


def ruling_ref_target(ref, rows):
    """Target of a ruling reference: its id, `#N`, `D-N` or a trailing number."""
    for row in rows:
        if row["id"] == ref:
            return decision_target(row)
    match = re.fullmatch(r"(?:#|D-|DEC-)?(\d+)", str(ref).strip())
    if match:
        for row in rows:
            if row["number"] == int(match[1]):
                return decision_target(row)
    return None


def _relation(row, info):
    if info and info.get("relation"):
        return info["relation"]
    if info and info.get("category") == "withdrawal":
        return "withdrawal"
    if str(row.get("reason") or "").startswith("User correction of"):
        return "correction"
    return None


def ruling_rows(context, store, topic=None, *, include_all=False, project=False):
    """Rulings of a topic plus project-level ones, with category and review state.

    Only methodology decisions are rulings (`domain`); `project=True` lists
    every one of them (all topics).
    Withdrawal records are not listed; the ruling they withdrew carries
    `withdrawn`/`withdrawnBy` instead.
    """
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as decisions:
        rows = decisions.rows() if decisions else []
        rewords = decisions.events_by_action("reword") if decisions else []
    meta = _meta(store)
    confirmed = _confirmed_targets(store)
    flags = review_flags(store)
    delegated = delegated_flags(store)
    confirms = confirmations(store)
    by_number = {(r.get("scope", "research"), r["number"]): r for r in rows}
    reviews = {
        decision_target(r): review_state(
            r, meta.get(decision_target(r)), confirmed, flags, delegated
        )
        for r in rows
    }
    history = {}
    for event in rewords:
        key = (event.get("scope", "research"), event["number"])
        history.setdefault(key, []).append(
            dict(
                version=(event["before"] or {}).get("version"),
                title=(event["before"] or {}).get("title"),
                decided=(event["before"] or {}).get("decided"),
                reason=(event["before"] or {}).get("reason"),
                why=(event["after"] or {}).get("why"),
                at=event["at"],
                actor=event["actor"],
            )
        )
    restated = {}
    for r in rows:
        if r["status"] == "superseded" and r.get("superseded_by"):
            key = (r.get("scope", "research"), r["superseded_by"])
            successor = by_number.get(key)
            if successor and r["number"] not in successor.get("supersedes", []):
                restated.setdefault(key, []).append(r)
    by_target = {decision_target(r): r for r in rows}
    forward, backward = chain_links(store)
    out = []
    for row in rows:
        if row.get("domain") != "methodology":
            # Execution decisions belong to the project pages, never here.
            continue
        target = decision_target(row)
        info = meta.get(target)
        relation = _relation(row, info)
        if relation == "withdrawal":
            continue
        targets = _targets(row)
        level = (info or {}).get("level") or (
            "project" if "project" in targets else "topic"
        )
        topics = sorted(t[6:] for t in targets if t.startswith("topic:"))
        belongs = (
            project
            or level == "project"
            or (topic is not None and f"topic:{topic}" in targets)
            or (topic is not None and (info or {}).get("topic_id") == topic)
        )
        if not belongs:
            continue
        category = (info or {}).get("category") or "direction"
        scope = row.get("scope", "research")
        successor = (
            by_number.get((scope, row["superseded_by"]))
            if row.get("superseded_by")
            else None
        )
        successor_meta = meta.get(decision_target(successor)) if successor else None
        successor_relation = _relation(successor, successor_meta) if successor else None
        withdrawn = successor_relation == "withdrawal"
        corrected = successor_relation == "correction"
        in_force = row["status"] == "confirmed" and category != "withdrawal"
        if not include_all and not in_force:
            continue
        basis_id, quote = _basis(row, info)
        review = reviews[target]
        if agent_worded(review) and withdrawn:
            review = "rejected"
        elif agent_worded(review) and corrected:
            review = "corrected"
        overrides = [
            by_number[(scope, n)]["id"]
            for n in row.get("supersedes", [])
            if (scope, n) in by_number
            and reviews[decision_target(by_number[(scope, n)])] == "user"
        ]
        flag = None
        if overrides and awaiting_user(review):
            flag = (
                f"supersedes a ruling you typed ({', '.join(overrides)}); "
                "not yet reviewed"
            )
        out.append(
            dict(
                row,
                target=target,
                category=category,
                level=level,
                topic=(info or {}).get("topic_id") or (topics[0] if topics else None),
                origin=(info or {}).get("origin"),
                relation=relation,
                actsOn=(info or {}).get("withdraws"),
                review=review,
                reviewLabel=REVIEW_LABELS.get(review, review),
                basisId=basis_id,
                basisQuote=quote,
                decisionRef=(info or {}).get("decision_ref"),
                roundNo=(info or {}).get("round_no"),
                inForce=in_force,
                withdrawn=withdrawn,
                withdrawnBy=successor["id"] if withdrawn else None,
                corrected=corrected,
                correctedBy=successor["id"] if corrected else None,
                supersededById=successor["id"] if successor else None,
                supersedesUserTyped=overrides if flag else [],
                warning=flag,
                reinstates=by_target[backward[target]]["id"]
                if relation == "reinstatement" and backward.get(target) in by_target
                else None,
                corrects=by_target[backward[target]]["id"]
                if relation == "correction" and backward.get(target) in by_target
                else None,
                reinstatedBy=by_target[forward[target]]["id"]
                if forward.get(target) in by_target
                and _relation(by_target[forward[target]], meta.get(forward[target]))
                == "reinstatement"
                else None,
                resolvesTo=by_target[resolve_target(store, target, forward)]["id"]
                if resolve_target(store, target, forward) in by_target
                and resolve_target(store, target, forward) != target
                else None,
                needsReview=bool(
                    awaiting_user(review) and in_force and target in flags
                ),
                adds=flags[target]["adds"]
                if target in flags
                else delegated[target]["adds"]
                if target in delegated
                else None,
                reviewedBy=(confirms.get(target) or {}).get("confirmed_by"),
                reviewAuthorization=(confirms.get(target) or {}).get(
                    "authorization"
                ),
                rewordedAt=(history.get((scope, row["number"])) or [{}])[-1].get(
                    "at"
                ),
                previousWording=history.get((scope, row["number"]), []),
                restatedFrom=[
                    dict(
                        id=old["id"],
                        number=old["number"],
                        basisId=_basis(old, meta.get(decision_target(old)))[0],
                        basisQuote=_basis(old, meta.get(decision_target(old)))[1],
                    )
                    for old in restated.get((scope, row["number"]), [])
                ],
            )
        )
    return out


def record_ruling(
    store,
    context,
    decisions,
    *,
    topic,
    round_no,
    title,
    decided,
    reason="",
    category="direction",
    level="topic",
    basis=None,
    supersedes=(),
    scope="research",
    layer=None,
    decision_ref=None,
    actor="cli",
    adds=None,
):
    """Insert a ruling and its metadata.

    basis: None (proposed), or dict(id, quote, user_typed). A user-typed basis
    records `confirmed_by=user`; any other basis records `agent-for-user` with
    the quote as authorization: in force at once. It needs the user's review
    (`review_flags`) only when `adds` says what the agent's wording adds beyond
    the quoted words, or when it supersedes a ruling the user typed.
    """
    from expnote.research.decision_store import SCOPES, decision_id

    if category not in CATEGORIES:
        raise _bad(
            f"ruling category must be one of {', '.join(CATEGORIES)}",
            "set category: constraint | definition | direction | rejected-route "
            "| process",
        )
    if level not in LEVELS:
        raise _bad("ruling level must be topic or project")
    if scope not in SCOPES:
        raise _bad(f"ruling scope must be one of {', '.join(SCOPES)}")
    for name, text in (("title", title), ("decided", decided)):
        if not isinstance(text, str) or not text.strip():
            raise _bad(f"ruling {name} is empty", code="USAGE_EMPTY_TEXT")
    layers = context.profile.decision_layers
    eng_layer = "\u5de5\u7a0b"
    layer = layer or (
        "methodology"
        if not layers or "methodology" in layers
        else eng_layer
        if scope == "engineering" and eng_layer in layers
        else layers[0]
    )
    if layers and layer not in layers:
        raise _bad(f"ruling layer must be one of {', '.join(layers)}")
    adds = adds_text(adds)
    if adds is not None and (not basis or basis.get("user_typed")):
        raise _bad(
            "adds applies to a ruling the agent worded from the user's words",
            "leave adds out for a proposed ruling or one the user typed",
        )
    numbers = []
    overrides_user = False
    meta = _meta(store)
    for ref in supersedes or ():
        number = _decision_number(ref)
        old = decisions.get(number)
        if old is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"superseded ruling missing: {ref}", exit_code=3
            )
        numbers.append(number)
        overrides_user = overrides_user or (
            review_state(old, meta.get(decision_target(old)), set(), set()) == "user"
        )
    number = decisions.max_number() + 1
    prefix = "ED" if scope == "engineering" else context.profile.decision_id_prefix
    at = _now()
    targets = []
    if topic:
        targets.append(f"topic:{topic}")
        if round_no is not None:
            targets.append(f"round:{topic}#{round_no}")
    if level == "project":
        targets.append("project")
    if decision_ref:
        targets.append(decision_ref)
    record = dict(
        number=number,
        id=decision_id(prefix, number),
        title=" ".join(title.split()),
        date=at[:10],
        layer=layer,
        decided=decided.strip(),
        reason=(reason or "").strip(),
        plans=[],
        targets=targets,
        supersedes=numbers,
        source="gui" if actor == "gui" else "chat" if basis else "cli",
        scope=scope,
        status="confirmed" if basis else "proposed",
        domain="methodology",
    )
    if basis:
        user_typed = bool(basis.get("user_typed"))
        record.update(
            confirmed_by="user" if user_typed else "agent-for-user",
            confirmed_on=at[:10],
            authorization=None if user_typed else f"{basis['id']}: {basis['quote']}",
        )
    source = (
        None
        if not basis
        else basis.get("source")
        or ("user-ui" if basis.get("user_typed") else "relayed")
    )
    row = decisions.insert(record, actor=actor, at=at)
    origin = "agent" if not basis else "user" if basis.get("user_typed") else "relayed"
    store.insert(
        "ruling_meta",
        dict(
            target=decision_target(dict(row, scope=scope)),
            decision_scope=scope,
            decision_number=number,
            topic_id=topic,
            level=level,
            category=category,
            origin=origin,
            basis_id=(basis or {}).get("id"),
            basis_quote=(basis or {}).get("quote"),
            basis_source=source,
            round_no=round_no,
            decision_ref=decision_ref,
            created_at=at,
        ),
    )
    store.event("ruling", f"decision:{scope}:{number}", "record", None, record)
    review = None
    if basis and not basis.get("user_typed"):
        target = f"decision:{scope}:{number}"
        if overrides_user:
            # Replacing a ruling the user typed always waits for the user.
            flag_review(store, target, adds, by=actor)
            review = "queued"
        elif adds:
            review = queue_review(store, target, adds, by=actor)
    return dict(
        row,
        scope=scope,
        target=f"decision:{scope}:{number}",
        needsReview=review == "queued",
        confirmedForUser=review == "delegated",
        adds=adds,
    )


def mark_ruling_meta(
    store,
    decision_row,
    *,
    category,
    origin,
    topic,
    withdraws=None,
    relation=None,
    basis_quote=None,
    basis_id=None,
    level=None,
):
    """Metadata for a decision written by the decision store itself."""
    store.conn.execute(
        "INSERT OR REPLACE INTO ruling_meta(target, decision_scope, decision_number, "
        "topic_id, level, category, origin, withdraws, relation, basis_quote, "
        "basis_id, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            decision_target(decision_row),
            decision_row.get("scope", "research"),
            decision_row["number"],
            topic,
            level or ("project" if "project" in _targets(decision_row) else "topic"),
            category,
            origin,
            withdraws,
            relation or ("withdrawal" if category == "withdrawal" else None),
            basis_quote,
            basis_id,
            _now(),
        ),
    )


# ---------------------------------------------------------------- decisions


def _validate_options(options):
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        raise _bad(
            "a decision needs 2 to 4 options",
            "give options as a list of {label, description, recommended?}",
        )
    labels = set()
    out = []
    for option in options:
        if not isinstance(option, dict) or set(option) - {
            "label",
            "description",
            "recommended",
        }:
            raise _bad("each option is {label, description, recommended?}")
        label, description = option.get("label"), option.get("description")
        if not isinstance(label, str) or not label.strip():
            raise _bad("option label is empty", code="USAGE_EMPTY_TEXT")
        if not isinstance(description, str) or not description.strip():
            raise _bad(f"option {label!r} needs a description", code="USAGE_EMPTY_TEXT")
        if label.strip().casefold() in labels:
            raise _bad(f"duplicate option label {label!r}")
        labels.add(label.strip().casefold())
        out.append(
            dict(
                label=label.strip(),
                description=description.strip(),
                recommended=bool(option.get("recommended")),
            )
        )
    if sum(o["recommended"] for o in out) > 1:
        raise _bad("at most one option may be recommended")
    return out


SUMMARY_LIMIT = 120


def decision_summary(summary):
    """The one-line summary of a decision, whitespace collapsed; None when absent."""
    if summary is None:
        return None
    if not isinstance(summary, str) or not summary.strip():
        raise _bad(
            "decision summary is empty",
            "give one line naming the decision, or leave summary out",
            code="USAGE_EMPTY_TEXT",
        )
    line = " ".join(summary.split())
    if len(line) > SUMMARY_LIMIT:
        raise _bad(
            f"decision summary is {len(line)} characters; at most {SUMMARY_LIMIT}",
            "keep the summary to one short line; the question holds the detail",
        )
    return line


def add_decision(
    store,
    context,
    *,
    topic,
    round_no,
    question,
    options,
    link=None,
    asked_via="expnote",
    created_by="agent",
    raised_topic=None,
    summary=None,
):
    from expnote.research import discussions

    if not isinstance(question, str) or not question.strip():
        raise _bad("decision question is empty", code="USAGE_EMPTY_TEXT")
    clean = _validate_options(options)
    summary = decision_summary(summary)
    if link is not None:
        if not isinstance(link, str) or not link.strip():
            raise _bad("decision link must be a reference such as '17 §2'")
        if topic:
            discussions.resolve_ref(store, context, link, topic=topic)
    number = (
        store.conn.execute(
            "SELECT COALESCE(MAX(number),0) FROM user_decisions"
        ).fetchone()[0]
        + 1
    )
    at = _now()
    row = dict(
        number=number,
        id=f"DQ-{number:04d}",
        topic_id=topic,
        round_no=round_no,
        question=question.strip(),
        summary=summary,
        options_json=json.dumps(clean, ensure_ascii=False),
        link=link,
        asked_via=asked_via,
        status="open",
        raised_topic=raised_topic or topic,
        created_by=created_by,
        created_at=at,
        updated_at=at,
    )
    store.insert("user_decisions", row)
    store.event("decision-request", row["id"], "add", None, row)
    return decision_view(store, store.get("user_decisions", row["id"]))


def decision_notices(views):
    """Warnings (not errors) for open decisions the Undecided panel shows
    poorly: no summary (the panel falls back to the question's first line), or
    no link to a document section (the card cannot be shown beside its
    context and is answered from the panel)."""
    views = [d for d in views if d["status"] == "open"]
    out = []
    unsummarised = [d["id"] for d in views if not d.get("summary")]
    if unsummarised:
        out.append(
            dict(
                code="DECISION_WITHOUT_SUMMARY",
                message="decision(s) without a summary; the Undecided panel shows "
                "the first line of the question: " + ", ".join(unsummarised),
                remediation="give each decision summary: <one line, at most "
                f"{SUMMARY_LIMIT} characters>",
                items=unsummarised,
            )
        )
    unlinked = [d["id"] for d in views if not d.get("linkTarget")]
    if unlinked:
        out.append(
            dict(
                code="DECISION_WITHOUT_DOCUMENT_LINK",
                message="decision(s) not linked to a document section; the user "
                "reads and answers them in the Undecided panel without the "
                "document's context: " + ", ".join(unlinked),
                remediation="link each decision to the section that explains it: "
                "link: \"<NN> §<heading>\"",
                items=unlinked,
            )
        )
    return out


def _option_label(row, option):
    if option is None:
        return None
    options = json.loads(row["options_json"])
    for item in options:
        if item["label"].casefold() == str(option).strip().casefold():
            return item["label"]
    raise _bad(
        f"{row['id']} has no option {option!r}",
        "choose one of: " + ", ".join(o["label"] for o in options),
    )


def answer_decision(
    store,
    ident,
    *,
    option=None,
    text=None,
    by="user",
    quote=None,
    round_no=None,
    reader=None,
    actor="cli",
    adds=None,
):
    row = store.get("user_decisions", ident)
    adds = adds_text(adds)
    if adds is not None and by != "relayed":
        raise _bad("adds applies to an answer the agent relays from the terminal")
    if row["status"] != "open":
        raise _conflict(
            f"{ident} is {row['status']}; only an open decision can be answered",
            "list open ones with `expnote discuss decision list`; to change an "
            "answer the user rejects or corrects it in the Web UI review queue",
        )
    label = _option_label(row, option)
    text = (text or "").strip() or None
    if label is None and text is None:
        raise _bad(
            "an answer needs an option, a text, or both", code="USAGE_EMPTY_TEXT"
        )
    if by not in ("user", "relayed"):
        raise _bad("answered_by is user or relayed")
    if by == "relayed" and (not isinstance(quote, str) or not quote.strip()):
        raise _bad(
            "a relayed answer needs the user's words verbatim",
            "pass --quote '<the user's words>'",
            code="USER_WORDS_REQUIRED",
            exit_code=5,
        )
    at = _now()
    rev = store.next_user_rev()
    store.conn.execute(
        "UPDATE user_decisions SET status='answered', answer_option=?, answer_text=?, "
        "answered_by=?, answer_quote=?, answer_review=?, answered_at=?, "
        "answered_round=?, user_rev=?, updated_at=?, version=version+1 WHERE id=?",
        (
            label,
            text,
            by,
            quote if by == "relayed" else None,
            "unreviewed" if by == "relayed" else "n/a",
            at,
            round_no,
            rev,
            at,
            ident,
        ),
    )
    new = store.get("user_decisions", ident)
    store.event("decision-request", ident, "answer", row, new, actor=actor)
    if adds is not None:
        queue_review(store, f"dq:{ident}", adds, by=actor)
    if by == "relayed" and reader:
        ack_decisions(store, reader, [ident])
    return decision_view(store, new)


def withdraw_decision(store, ident, *, reason, actor="cli"):
    row = store.get("user_decisions", ident)
    if row["status"] != "open":
        raise _conflict(
            f"{ident} is {row['status']}; only an open decision can be withdrawn"
        )
    if not isinstance(reason, str) or not reason.strip():
        raise _bad("say why the decision is withdrawn", code="USAGE_EMPTY_TEXT")
    at = _now()
    store.conn.execute(
        "UPDATE user_decisions SET status='withdrawn', withdrawn_reason=?, "
        "updated_at=?, version=version+1 WHERE id=?",
        (reason.strip(), at, ident),
    )
    new = store.get("user_decisions", ident)
    store.event("decision-request", ident, "withdraw", row, new, actor=actor)
    return decision_view(store, new)


def review_decision_answer(
    store, ident, *, state, option=None, text=None, actor="gui"
):
    """User review of a relayed answer: confirmed, corrected or rejected."""
    row = store.get("user_decisions", ident)
    if row["status"] != "answered" or row["answered_by"] != "relayed":
        raise _conflict(f"{ident} has no relayed answer to review")
    at = _now()
    rev = store.next_user_rev()
    if state == "confirmed":
        store.conn.execute(
            "UPDATE user_decisions SET answer_review='reviewed', user_rev=?, "
            "updated_at=?, version=version+1 WHERE id=?",
            (rev, at, ident),
        )
    elif state == "corrected":
        label = _option_label(row, option) if option else None
        text = (text or "").strip() or None
        if label is None and text is None:
            raise _bad(
                "a correction needs an option or a text", code="USAGE_EMPTY_TEXT"
            )
        store.conn.execute(
            "UPDATE user_decisions SET answer_option=?, answer_text=?, "
            "answered_by='user', answer_review='n/a', user_rev=?, updated_at=?, "
            "version=version+1 WHERE id=?",
            (label, text, rev, at, ident),
        )
    elif state == "rejected":
        store.conn.execute(
            "UPDATE user_decisions SET status='open', answer_option=NULL, "
            "answer_text=NULL, answered_by=NULL, answer_quote=NULL, "
            "answer_review='n/a', answered_at=NULL, answered_round=NULL, "
            "ruling_target=NULL, "
            "user_rev=?, updated_at=?, version=version+1 WHERE id=?",
            (rev, at, ident),
        )
    else:
        raise _bad("review state is confirmed, corrected or rejected")
    new = store.get("user_decisions", ident)
    store.event("decision-request", ident, f"review-{state}", row, new, actor=actor)
    return new


def link_target(docs, row):
    """The document a decision's `link` names: {docId, label, title, section},
    or None when the link is absent or names no document (a ruling or a map
    node). The link is looked up in the decision's topic, or the topic it was
    raised in for a project-wide decision."""
    from expnote.research.discussions import find_document, seq_label

    if not row.get("link"):
        return None
    doc, section = find_document(
        docs, row["link"], row["topic_id"] or row.get("raised_topic")
    )
    if doc is None:
        return None
    return dict(
        docId=doc["doc_id"],
        topic=doc["topic_id"],
        label=seq_label(doc),
        title=doc["title"],
        section=section,
    )


def decision_view(
    store, row, rounds=None, flags=None, threads=None, docs=None, delegated=None
):
    from expnote.research import discuss_turn

    rounds = rounds if rounds is not None else store.rows("discussion_rounds")
    docs = docs if docs is not None else store.rows("discussion_docs")
    flags = flags if flags is not None else review_flags(store)
    delegated = delegated if delegated is not None else delegated_flags(store)
    threads = threads if threads is not None else discuss_turn.thread_index(store)
    thread = threads.get(row["id"], [])
    flag = flags.get(f"dq:{row['id']}")
    standing = delegated.get(f"dq:{row['id']}")
    raised = row.get("raised_topic") or row["topic_id"]
    round_row = next(
        (
            r
            for r in rounds
            if r["topic_id"] == raised and r["round_no"] == row["round_no"]
        ),
        None,
    )
    review = None
    if row["status"] == "answered":
        review = (
            "user"
            if row["answered_by"] == "user"
            else "relayed-reviewed"
            if row["answer_review"] == "reviewed"
            else "relayed-unreviewed"
            if flag
            else "relayed-delegated"
            if standing
            else "relayed"
        )
    return dict(
        id=row["id"],
        topic=row["topic_id"],
        raisedIn=raised,
        round=row["round_no"],
        roundStatus=round_row["status"] if round_row else None,
        carried=bool(
            row["status"] == "open" and round_row and round_row["status"] == "closed"
        ),
        question=row["question"],
        # One line naming the decision (None for decisions written without one).
        summary=row.get("summary"),
        options=json.loads(row["options_json"]),
        freeText=True,
        link=row["link"],
        # The document section the link names, where the page shows the card.
        linkTarget=link_target(docs, row),
        askedVia=row["asked_via"],
        status=row["status"],
        answer=None
        if row["status"] != "answered"
        else dict(
            option=row["answer_option"],
            text=row["answer_text"],
            by=row["answered_by"],
            quote=row["answer_quote"],
            review=review,
            reviewLabel=REVIEW_LABELS.get(review, review),
            needsReview=review == "relayed-unreviewed",
            adds=(flag or standing or {}).get("adds"),
            at=row["answered_at"],
            round=row["answered_round"],
        ),
        withdrawnReason=row["withdrawn_reason"],
        ruling=row["ruling_target"],
        rulingInForce=resolve_target(store, row["ruling_target"])
        if row["ruling_target"]
        else None,
        # Entries under the decision: the user's ask-backs, the agent's
        # replies, answers kept when it was reopened.
        thread=thread,
        # Whose turn an open decision is: needs-you or waiting-for-agent.
        turn=discuss_turn.decision_turn(row["status"], thread),
        userRev=row["user_rev"],
        createdAt=row["created_at"],
        updatedAt=row["updated_at"],
        version=row["version"],
    )


def list_decisions(store, *, topic=None, project=False, round_no=None, status=None):
    from expnote.research.discuss_turn import thread_index

    rounds = store.rows("discussion_rounds")
    flags = review_flags(store)
    delegated = delegated_flags(store)
    threads = thread_index(store)
    docs = store.rows("discussion_docs")
    out = []
    for row in store.rows("user_decisions"):
        if not project and row["topic_id"] not in (topic, None):
            continue
        if round_no is not None and row["round_no"] != round_no:
            continue
        if status and status != "all" and row["status"] != status:
            continue
        out.append(
            decision_view(store, row, rounds, flags, threads, docs, delegated)
        )
    out.sort(key=lambda d: (d["raisedIn"] or "", d["round"] or 0, d["id"]))
    return out


def ack_decisions(store, reader, ids, *, upto=None):
    at = _now()
    for ident in ids:
        row = store.get("user_decisions", ident)
        rev = row["user_rev"] if upto is None else min(row["user_rev"], int(upto))
        store.conn.execute(
            "INSERT INTO decision_cursors VALUES (?,?,?,?) ON CONFLICT(reader_id, "
            "decision_id) DO UPDATE SET acked_rev=MAX(decision_cursors.acked_rev, "
            "excluded.acked_rev), acked_at=excluded.acked_at",
            (reader, ident, rev, at),
        )


def unread_answers(store, reader, topic):
    cursors = {
        r["decision_id"]: r["acked_rev"]
        for r in store.rows("decision_cursors")
        if r["reader_id"] == reader
    }
    from expnote.research.discuss_turn import thread_index

    rounds = store.rows("discussion_rounds")
    threads = thread_index(store)
    docs = store.rows("discussion_docs")
    return [
        decision_view(store, row, rounds, threads=threads, docs=docs)
        for row in store.rows("user_decisions")
        if row["topic_id"] in (topic, None)
        and row["user_rev"] > cursors.get(row["id"], 0)
        and (row["status"] == "answered" or row["user_rev"] > 0)
    ]


def ack_answers_upto(store, reader, topic, upto):
    ids = [
        d["id"] for d in unread_answers(store, reader, topic) if d["userRev"] <= upto
    ]
    ack_decisions(store, reader, ids, upto=upto)
    return ids


def decision_to_ruling(
    store,
    context,
    decisions,
    ident,
    *,
    title,
    category="direction",
    level="topic",
    decided=None,
    reason="",
    supersedes=(),
    scope="research",
    round_no=None,
    actor="cli",
    adds=None,
):
    row = store.get("user_decisions", ident)
    if row["status"] != "answered":
        raise _conflict(
            f"{ident} is {row['status']}; only an answered decision becomes a ruling"
        )
    if row["ruling_target"]:
        raise _conflict(f"{ident} already became {row['ruling_target']}")
    answer = " — ".join(x for x in (row["answer_option"], row["answer_text"]) if x)
    composed = f"{row['question']} → {answer}"
    user_typed = row["answered_by"] == "user" and decided is None
    basis = dict(
        id=ident,
        quote=row["answer_quote"] if row["answered_by"] == "relayed" else answer,
        user_typed=user_typed,
        source="relayed" if row["answered_by"] == "relayed" else "user-ui",
    )
    ruling = record_ruling(
        store,
        context,
        decisions,
        topic=row["topic_id"],
        round_no=round_no if round_no is not None else row["round_no"],
        title=title,
        decided=decided or composed,
        reason=reason or f"Answer to {ident}",
        category=category,
        level="project" if row["topic_id"] is None else level,
        basis=basis,
        supersedes=supersedes,
        scope=scope,
        decision_ref=ident,
        actor=actor,
        adds=adds,
    )
    store.conn.execute(
        "UPDATE user_decisions SET ruling_target=?, updated_at=?, version=version+1 "
        "WHERE id=?",
        (decision_target(ruling), _now(), ident),
    )
    return ruling


# ---------------------------------------------------------------- markdown


def _cell(value):
    return (
        str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")
    )


def _quote_block(text):
    return "\n".join("> " + line for line in str(text).splitlines() or [""])


def consensus_markdown(context, store, topic=None):
    """The consensus record: main decisions by subject, then ungrouped rulings.

    Each main decision is followed by its member rulings; rulings in no main
    decision come under "Ungrouped rulings" by category; history last.
    """
    from expnote.research import main_decisions

    rows = ruling_rows(context, store, topic, include_all=True, project=topic is None)
    title = f"Consensus record: {topic}" if topic else "Consensus record (project)"
    lines = [
        f"# {title}",
        "",
        "Generated by expnote from the rulings in force; do not edit by hand.",
        "Review states: " + "; ".join(f"`{k}` = {v}" for k, v in REVIEW_LABELS.items()),
        "A main decision's statement is an agent's summary of its rulings unless "
        "it says it is your words; the rulings under it are the record.",
        "",
    ]
    grouped = main_decisions.view(context, store, topic=topic, rulings=rows)
    counts = main_decisions.counts(grouped)
    lines[-1:-1] = [f"In force: {counts['label']}."]
    lines += ["## Main decisions", ""]
    if not grouped["groups"]:
        lines += ["(none)", ""]
    subject = None
    for g in grouped["groups"]:
        if g["subject"] != subject:
            subject = g["subject"]
            lines += [f"### {g['subjectTitle']} ({g['subject']})", ""]
        state = "" if g["inForce"] else " (not in force)"
        lines += [
            f"#### {g['id']} · {g['statement']}{state}",
            "",
            f"- Settled: {g['date']}",
            f"- Statement: {g['statementLabel']}"
            + (f" ({g['author']})" if g["statementBy"] == "agent" else ""),
            f"- Rulings: {g['memberCount']}"
            + (
                f", {g['awaitingReview']} awaiting your review"
                if g["awaitingReview"]
                else ""
            )
            + (f"; {g['otherMembers']} in other topics" if g["otherMembers"] else ""),
            "",
        ]
        for r in g["members"]:
            lines += _ruling_entry(r, level=5, state=True)
    in_force = [r for r in grouped["ungrouped"] if r["inForce"]]
    in_groups = {t for g in grouped["groups"] for t in g["memberTargets"]}
    lines += ["## Ungrouped rulings", ""]
    if not in_force:
        lines += ["(none)", ""]
    for category in CATEGORIES:
        group = [r for r in in_force if r["category"] == category]
        if not group:
            continue
        lines += [f"### {CATEGORY_TITLES[category]}", ""]
        group.sort(key=lambda r: (r["level"] != "project", r["number"]))
        for r in group:
            lines += _ruling_entry(r, level=4)
    proposed = [
        r for r in rows if r["status"] == "proposed" and r["target"] not in in_groups
    ]
    lines += ["## Proposed, not in force", ""]
    lines += [x for r in proposed for x in _ruling_entry(r)] or ["(none)", ""]
    history = [r for r in rows if r["status"] in ("superseded", "rejected")]
    lines += ["## History (superseded, corrected and withdrawn)", ""]
    if not history:
        lines += ["(none)", ""]
    for r in sorted(history, key=lambda r: r["number"]):
        state = (
            f"withdrawn by the user ({r['withdrawnBy']})"
            if r["withdrawn"]
            else f"corrected by the user, see {r['correctedBy']}"
            if r["corrected"]
            else f"superseded by {r['supersededById']}"
            if r["supersededById"]
            else r["status"]
        )
        if r.get("reinstatedBy"):
            state += f"; reinstated as {r['reinstatedBy']}"
        quote = f'; basis: "{r["basisQuote"]}"' if r.get("basisQuote") else ""
        lines.append(
            f"- {r['id']} · {r['title']} — {state}; review `{r['review']}`; "
            f"{r['decided']}{quote}"
        )
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _ruling_entry(r, level=3, state=False):
    source = []
    if r["level"] == "project":
        source.append("project-wide")
    if r.get("topic"):
        source.append(f"topic {r['topic']}")
    if r.get("roundNo"):
        source.append(f"round {r['roundNo']}")
    if r.get("decisionRef"):
        source.append(f"from {r['decisionRef']}")
    ended = (
        "withdrawn"
        if r.get("withdrawn")
        else "corrected"
        if r.get("corrected")
        else r["status"]
        if r["status"] in ("superseded", "rejected", "proposed")
        else None
    )
    out = [
        f"{'#' * level} {r['id']} · {r['title']}"
        + (f" ({ended})" if state and ended else ""),
        "",
        f"- Decided: {r['decided']}",
        f"- Date: {r['date']}",
        f"- Source: {', '.join(source) or 'discussion'}",
        f"- Review: `{r['review']}` ({r['reviewLabel']})"
        + ("; needs your review" if r.get("needsReview") else ""),
    ]
    if r.get("needsReview") and r.get("adds"):
        out.append(f"- Agent added: {r['adds']}")
    if r.get("reviewedBy") == "agent-for-user":
        out.append(
            "- Confirmed by an agent on your instruction: "
            f"\"{r.get('reviewAuthorization') or ''}\""
        )
    if r.get("rewordedAt"):
        out.append(f"- Reworded by agent on {r['rewordedAt'][:10]}")
    if r.get("warning"):
        out.insert(2, f"> **Attention: this ruling {r['warning']}.**")
        out.insert(3, "")
    if r.get("reinstates"):
        out.append(
            f"- Reinstates: {r['reinstates']} (the ruling that replaced it was "
            "rejected)"
        )
    if r.get("corrects"):
        out.append(
            f"- Corrects: {r['corrects']} (your wording replaces the agent's)"
        )
    if r.get("reason"):
        out.append(f"- Reason: {r['reason']}")
    if r.get("basisQuote"):
        out += [
            f"- Basis ({r.get('basisId') or 'quote'}), verbatim:",
            "",
            _quote_block(r["basisQuote"]),
        ]
    for old in r.get("restatedFrom") or []:
        out += ["", f"- Restates {old['id']} (superseded into this ruling)"]
        if old.get("basisQuote"):
            out += [
                f"  - its basis ({old.get('basisId') or 'quote'}), verbatim:",
                "",
                _quote_block(old["basisQuote"]),
            ]
    out.append("")
    return out


def decisions_markdown(store, topic=None):
    rows = list_decisions(store, topic=topic, project=topic is None, status="all")
    title = f"Decisions: {topic}" if topic else "Decisions (project)"
    lines = [
        f"# {title}",
        "",
        "Generated by expnote; answer open decisions in the Web UI (Discussions → "
        "topic → Undecided, then the document the decision links to) or tell the "
        "agent in the terminal.",
        "",
    ]
    for status, heading in (
        ("open", "Open"),
        ("answered", "Answered"),
        ("withdrawn", "Withdrawn"),
    ):
        group = [d for d in rows if d["status"] == status]
        lines += [f"## {heading} ({len(group)})", ""]
        if not group:
            lines += ["(none)", ""]
        for d in group:
            where = f"round {d['round']}" if d["round"] else "no round"
            if d["carried"]:
                where += ", carried forward (its round is closed)"
            scope = f"topic {d['topic']}" if d["topic"] else "project-wide"
            lines += [f"### {d['id']} · {d['question']}", "", f"- {scope}, {where}"]
            if d.get("summary"):
                lines.append(f"- Summary: {d['summary']}")
            if d.get("turn"):
                lines.append(
                    "- Waiting for the agent (your question is unanswered)"
                    if d["turn"] == "waiting-for-agent"
                    else "- Needs you"
                )
            if d["link"]:
                lines.append(f"- About: {d['link']}")
            for o in d["options"]:
                rec = " (Recommended)" if o["recommended"] else ""
                lines.append(f"- [ ] **{o['label']}**{rec}: {o['description']}")
            lines.append("- [ ] Other: free-text answer")
            if d["answer"]:
                a = d["answer"]
                chosen = a["option"] or "free text"
                lines.append(
                    f"- Answer: **{chosen}**"
                    + (f" — {a['text']}" if a["text"] else "")
                    + f" (`{a['review']}`: {a['reviewLabel']})"
                )
                if a["quote"]:
                    lines += ["", _quote_block(a["quote"])]
            if d["ruling"]:
                lines.append(f"- Became ruling #{d['ruling'].rsplit(':', 1)[-1]}")
            if d["withdrawnReason"]:
                lines.append(f"- Withdrawn: {d['withdrawnReason']}")
            lines += _thread_lines(d.get("thread") or [])
            lines.append("")
    return "\n".join(lines).encode("utf-8")


THREAD_LABELS = {
    "ask-back": "You asked back",
    "previous-answer": "Your earlier answer (the decision was reopened)",
    "reply": "Agent reply",
}


def _thread_lines(thread):
    """A decision's thread in DECISIONS.md: who wrote what, in order."""
    if not thread:
        return []
    lines = ["", "Thread:", ""]
    for e in thread:
        label = THREAD_LABELS.get(e["kind"], e["kind"])
        if e["kind"] == "reply" and e["author"] == "user":
            label = "Your reply"
        head = f"- {label} ({e['id']}, {str(e.get('at') or '')[:10]})"
        if e.get("handled"):
            head += ", marked handled by you"
        if e.get("reason"):
            head += f"; reopened because: {e['reason']}"
        lines += [head + ":", "", _quote_block(e["body"]), ""]
    return lines


# ---------------------------------------------------------------- roadmap

UNASSIGNED = "unassigned"
NODE_KINDS = ("claim", "question", "ruling", "route", "risk", "definition", "result")


def _natural(ident):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(ident))]


def _map_status_to_roadmap(status):
    # A result supported only by documents is `established`, never `settled`;
    # `settled` and `rejected` come from rulings (or a superseding node).
    return {
        "ruled": "settled",
        "rejected": "rejected",
        "superseded": "rejected",
        "supported": "established",
        "unconfirmed": "in_progress",
        "parked": "open",
    }.get(status, "open")


def _decision_status(store, ref):
    if not ref:
        return None
    try:
        row = store.get("user_decisions", ref)
    except ResearchError:
        return None
    return row["status"]


def roadmap_read(context, store):
    """One route over the project: nodes grouped by subject lane, dated."""
    from expnote.research import discussions

    subjects = sorted(store.rows("roadmap_subjects"), key=lambda s: s["ordinal"])
    subject_ids = {s["subject_id"] for s in subjects}
    all_rulings = ruling_rows(context, store, None, include_all=True, project=True)
    rulings = {r["id"]: r for r in all_rulings}
    by_number = {r["number"]: r for r in all_rulings}
    rounds = {
        (r["topic_id"], r["round_no"]): r for r in store.rows("discussion_rounds")
    }
    nodes = []

    def from_rulings(linked, fallback):
        in_force = [r for r in linked if r["inForce"]]
        if in_force:
            if all(r["category"] == "rejected-route" for r in in_force):
                return "rejected", "ruling"
            return "settled", "ruling"
        if linked and all(
            r["withdrawn"] or r["status"] == "superseded" for r in linked
        ):
            return "rejected", "ruling"
        return fallback, None

    all_rows = list(rulings.values())
    by_target = {r["target"]: r for r in all_rows}
    forward = chain_links(store)[0]

    def linked_rulings(links):
        out = []
        for ref in links:
            target = ruling_ref_target(ref, all_rows)
            if target is None:
                continue
            target = resolve_target(store, target, forward)
            if target in by_target and by_target[target] not in out:
                out.append(by_target[target])
        return out

    for row in store.rows("roadmap_nodes"):
        links = json.loads(row["links_json"])
        linked = linked_rulings(links)
        other_links = [x for x in links if ruling_ref_target(x, all_rows) is None]
        status, source = from_rulings(linked, row["own_status"])
        decision = _decision_status(store, row["decision_ref"])
        if source is None:
            source = "entered"
            if decision == "open":
                status, source = "open", "decision"
        date = row["node_date"] or (max(r["date"] for r in linked) if linked else None)
        nodes.append(
            dict(
                id=row["node_id"],
                key=row["node_id"],
                mermaidId=row["node_id"],
                subject=row["subject_id"] if row["subject_id"] in subject_ids else None,
                topic=None,
                kind=row["kind"],
                statement=row["statement"],
                status=status,
                statusSource=source,
                date=date,
                round=row["round_ref"],
                folder=row["folder"],
                decision=row["decision_ref"],
                decisionStatus=decision,
                needsNext=row["needs_next"],
                links=links,
                otherLinks=other_links,
                rulings=[r["id"] for r in linked],
                documents=[],
                deps=json.loads(row["deps_json"]),
            )
        )
    topics = sorted(t["topic_id"] for t in store.rows("discussion_topics"))
    docs = store.rows("discussion_docs")
    for t_index, topic in enumerate(topics, 1):
        data = discussions.map_read(store, context, topic)
        for n in data["nodes"]:
            if not n["main_line"] and not n.get("subject_id"):
                continue
            linked = [
                by_number[link["decision_number"]]
                for link in store.rows("map_rulings")
                if link["topic_id"] == topic
                and link["node_id"] == n["node_id"]
                and link["decision_number"] in by_number
            ]
            if n.get("decision_number") in by_number and n["kind"] == "ruling":
                linked.append(by_number[n["decision_number"]])
            documents = []
            for e in n["evidence"]:
                doc = next(
                    (
                        d
                        for d in docs
                        if d["topic_id"] == topic
                        and discussions.seq_key(d) == discussions.seq_key(e)
                    ),
                    None,
                )
                label = discussions.seq_label(e) + (
                    f" \u00a7{e['section']}" if e.get("section") else ""
                )
                documents.append(
                    dict(label=label, path=doc["file_key"] if doc else None)
                )
            status = _map_status_to_roadmap(n["status"])
            source = "derived"
            decision = _decision_status(store, n.get("decision_ref"))
            if decision == "open" and status == "open":
                source = "decision"
            opened = rounds.get((topic, n["created_round"]))
            date = (
                n.get("node_date")
                or (max(r["date"] for r in linked) if linked else None)
                or (opened["opened_at"][:10] if opened else None)
            )
            nodes.append(
                dict(
                    id=n["node_id"],
                    key=f"{topic}:{n['node_id']}",
                    mermaidId=f"t{t_index}_{n['node_id']}",
                    subject=n.get("subject_id")
                    if n.get("subject_id") in subject_ids
                    else None,
                    topic=topic,
                    kind=n["kind"],
                    statement=n["statement"],
                    status=status,
                    statusSource=source,
                    mapStatus=n["status"],
                    date=date,
                    round=f"{topic}#{n['created_round']}",
                    folder=None,
                    decision=n.get("decision_ref"),
                    decisionStatus=decision,
                    needsNext=n.get("needs_next") or "",
                    links=json.loads(n.get("links_json") or "[]"),
                    rulings=[r["id"] for r in linked],
                    documents=documents,
                    deps=[],
                )
            )
    lanes = [
        dict(id=s["subject_id"], title=s["title"], note=s["note"], ordinal=s["ordinal"])
        for s in subjects
    ]
    if any(n["subject"] is None for n in nodes):
        lanes.append(
            dict(id=UNASSIGNED, title="Unassigned", note="", ordinal=len(lanes) + 1)
        )
    order = {lane["id"]: i for i, lane in enumerate(lanes)}

    def lane_of(n):
        return n["subject"] or UNASSIGNED

    nodes.sort(
        key=lambda n: (
            order.get(lane_of(n), 1 << 30),
            n["date"] or "9999",
            n["topic"] or "",
            _natural(n["id"]),
        )
    )
    has_main = store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='main_decisions'"
    ).fetchone()
    main_rows = store.rows("main_decisions") if has_main else []
    for lane in lanes:
        members = [n for n in nodes if lane_of(n) == lane["id"]]
        lane["nodes"] = [n["key"] for n in members]
        lane["mainDecisions"] = [
            m["id"]
            for m in sorted(main_rows, key=lambda m: (m["settled_on"], m["number"]))
            if m["subject_id"] == lane["id"]
        ]
    by_key = {n["key"]: n for n in nodes}
    edges = []
    for e in store.rows("map_edges"):
        src = by_key.get(f"{e['topic_id']}:{e['src']}")
        dst = by_key.get(f"{e['topic_id']}:{e['dst']}")
        if e["removed_round"] is None and src and dst:
            edges.append(
                dict(src=src["mermaidId"], label=e["rel"], dst=dst["mermaidId"])
            )
    for n in nodes:
        for dep in n["deps"]:
            target = by_key.get(dep.get("node"))
            if target:
                edges.append(
                    dict(
                        src=n["mermaidId"],
                        label=dep.get("label") or "",
                        dst=target["mermaidId"],
                    )
                )
    return dict(subjects=lanes, nodes=nodes, edges=edges)


def _label(text, limit=70):
    """Mermaid label text: one line, entity-escaped so it renders literally."""
    text = " ".join(str(text).split())
    if len(text) > limit:
        text = text[: limit - 1] + "\u2026"
    return (
        text.replace("&", "#38;")
        .replace('"', "#34;")
        .replace("<", "#60;")
        .replace(">", "#62;")
        .replace("|", "#124;")
        .replace("$", "#36;")
    )


CLASS_DEFS = (
    "    classDef settled fill:#d9f2e3,stroke:#2e7d32,color:#1b4332",
    "    classDef established fill:#e0ecff,stroke:#2b6cb0,color:#1a365d",
    "    classDef in_progress fill:#fff4ce,stroke:#b7791f,color:#5c3d00",
    "    classDef open fill:#eef2f7,stroke:#64748b,color:#1e293b",
    "    classDef rejected fill:#f3f4f6,stroke:#9ca3af,stroke-dasharray:4 3,"
    "color:#6b7280",
)


def roadmap_mermaid(data):
    """One subgraph per subject; inside a lane steps run left to right by date.

    The in-lane order is fixed by invisible links between consecutive steps
    (`~~~`), so it does not depend on subgraph `direction`, which mermaid
    ignores once edges leave a subgraph. Mermaid places the lanes itself.
    """
    lines = ["flowchart LR"]
    chains = []
    for lane in data["subjects"]:
        sid = "L_" + re.sub(r"[^0-9A-Za-z_]", "_", lane["id"])
        lines.append(f'    subgraph {sid}["{_label(lane["title"])}"]')
        members = [
            n for n in data["nodes"] if (n["subject"] or UNASSIGNED) == lane["id"]
        ]
        if not members:
            lines.append(f'        {sid}_empty["{_label("no steps yet")}"]:::open')
        for n in members:
            label = (
                f"{_label((n['date'] or 'undated') + ' · ' + n['key'], 40)}<br/>"
                f"{_label(n['statement'])}"
            )
            if n["decision"]:
                label += (
                    f"<br/>{_label('decision ' + n['decision'])} "
                    f"({_label(n['decisionStatus'] or 'missing')})"
                )
            lines.append(f'        {n["mermaidId"]}["{label}"]:::{n["status"]}')
        lines.append("    end")
        chains += [
            f"    {a['mermaidId']} ~~~ {b['mermaidId']}"
            for a, b in zip(members, members[1:], strict=False)
        ]
    lines += chains
    for e in data["edges"]:
        label = _label(e["label"], 24)
        arrow = f"-.->|{label}|" if label else "-.->"
        lines.append(f"    {e['src']} {arrow} {e['dst']}")
    lines += list(CLASS_DEFS)
    return "\n".join(lines) + "\n"


def roadmap_markdown(data):
    lines = [
        "# Roadmap",
        "",
        "Generated by expnote. One lane per subject; inside a lane the steps run "
        "left to right by date, earliest first (fixed by invisible links). "
        "Mermaid places the lanes itself; the sections below list them in the "
        "subject order. Status: `settled` (a ruling in force), "
        "`established` (supported by documents, not decided by the user), "
        "`in_progress`, `open`, `rejected` (drawn dashed, kept in the table). "
        "Change it with `expnote discuss roadmap apply` or `respond` "
        "(`roadmap:` / `map:`).",
        "",
        "```mermaid",
        roadmap_mermaid(data).rstrip(),
        "```",
        "",
    ]
    for lane in data["subjects"]:
        members = [
            n for n in data["nodes"] if (n["subject"] or UNASSIGNED) == lane["id"]
        ]
        lines += [f"## {lane['title']}", ""]
        if lane.get("note"):
            lines += [lane["note"], ""]
        if lane.get("mainDecisions"):
            lines += ["Main decisions: " + ", ".join(lane["mainDecisions"]), ""]
        lines += [
            "| Date | Step | Kind | Status | Statement | Supported by | Needs next |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for n in members:
            support = [*n["rulings"], *(d["label"] for d in n["documents"])]
            if n["decision"]:
                support.append(f"{n['decision']} ({n['decisionStatus'] or 'missing'})")
            if n["folder"]:
                support.append(f"folder {n['folder']}")
            support += [
                x for x in n.get("otherLinks", n["links"]) if x not in support
            ]
            status = n["status"] + (
                " (entered)" if n["statusSource"] == "entered" else ""
            )
            lines.append(
                "| "
                + " | ".join(
                    _cell(v)
                    for v in (
                        n["date"] or "",
                        n["key"] + (f" ({n['round']})" if n["round"] else ""),
                        n["kind"],
                        status,
                        n["statement"],
                        ", ".join(support),
                        n["needsNext"],
                    )
                )
                + " |"
            )
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def _date(value):
    if value is None:
        return None
    value = str(value)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _bad(f"date must be YYYY-MM-DD: {value}")
    return value


def roadmap_apply(store, context, payload):
    """Apply `subjects` and `nodes` operations; returns the alias map."""
    if not isinstance(payload, dict) or set(payload) - {"subjects", "nodes"}:
        raise _bad(
            "roadmap takes subjects: [...] and nodes: [...]",
            "see docs/guides/discussion-agent-guide.md (roadmap)",
        )
    aliases = {}
    at = _now()

    def subject_id(ref):
        if ref is None:
            return None
        ident = aliases.get(ref, ref)
        if not store.conn.execute(
            "SELECT 1 FROM roadmap_subjects WHERE subject_id=?", (ident,)
        ).fetchone():
            raise _conflict(f"unknown roadmap subject: {ref}")
        return ident

    for op in payload.get("subjects", []) or []:
        if not isinstance(op, dict) or len(op) != 1:
            raise _bad("each subjects entry is {add: {...}} or {set: {...}}")
        action, value = next(iter(op.items()))
        allowed = {"ref", "id", "title", "note", "after"}
        if not isinstance(value, dict) or set(value) - allowed:
            raise _bad(f"subject keys are {sorted(allowed)}")
        rows = sorted(store.rows("roadmap_subjects"), key=lambda s: s["ordinal"])
        order = [s["subject_id"] for s in rows]
        if action == "add":
            if not isinstance(value.get("title"), str) or not value["title"].strip():
                raise _bad("subject title is empty", code="USAGE_EMPTY_TEXT")
            number = max((int(s["subject_id"][1:]) for s in rows), default=0) + 1
            ident = f"L{number}"
            store.insert(
                "roadmap_subjects",
                dict(
                    subject_id=ident,
                    ordinal=0,
                    title=value["title"].strip(),
                    note=value.get("note", ""),
                    created_at=at,
                    updated_at=at,
                ),
            )
            if value.get("after"):
                order.insert(order.index(subject_id(value["after"])) + 1, ident)
            else:
                order.append(ident)
            if value.get("ref"):
                aliases[value["ref"]] = ident
            store.event("roadmap", ident, "add-subject", None, value)
        elif action == "set":
            ident = subject_id(value.get("id"))
            for key in ("title", "note"):
                if key in value:
                    store.conn.execute(
                        f"UPDATE roadmap_subjects SET {key}=?, updated_at=? "
                        "WHERE subject_id=?",
                        (value[key], at, ident),
                    )
            if value.get("after"):
                order.remove(ident)
                order.insert(order.index(subject_id(value["after"])) + 1, ident)
            store.event("roadmap", ident, "set-subject", None, value)
        else:
            raise _bad(f"unknown subject operation {action}")
        for i, sid in enumerate(order, 1):
            store.conn.execute(
                "UPDATE roadmap_subjects SET ordinal=? WHERE subject_id=?", (i, sid)
            )
    for op in payload.get("nodes", []) or []:
        if not isinstance(op, dict) or len(op) != 1:
            raise _bad("each nodes entry is {add: {...}} or {set: {...}}")
        action, value = next(iter(op.items()))
        if isinstance(value, dict) and hasattr(value.get("date"), "isoformat"):
            # YAML reads an unquoted 2026-12-03 as a date.
            value = {**value, "date": value["date"].isoformat()}
        allowed = {
            "ref",
            "id",
            "subject",
            "kind",
            "statement",
            "status",
            "date",
            "round",
            "folder",
            "decision",
            "needs_next",
            "links",
            "depends_on",
        }
        if not isinstance(value, dict) or set(value) - allowed:
            raise _bad(f"roadmap node keys are {sorted(allowed)}")
        if "status" in value and value["status"] not in (
            "open",
            "in_progress",
            "established",
        ):
            raise ResearchError(
                "MAP_STATUS_DERIVED",
                "a roadmap node's own status is open, in_progress or established; "
                "settled and rejected come from a linked ruling",
                exit_code=5,
                remediation="link the ruling id in links: [D-012]",
            )
        if "kind" in value and value["kind"] not in NODE_KINDS:
            raise _bad(
                f"roadmap node kind is one of {', '.join(NODE_KINDS)}",
                "use kind: result for an established result, route for a "
                "(rejected) route, question for an open decision",
            )
        if "links" in value and not (
            isinstance(value["links"], list)
            and all(isinstance(x, str) for x in value["links"])
        ):
            raise _bad("links is a list of strings (rulings, documents, folders)")
        if value.get("decision"):
            store.get("user_decisions", value["decision"])
        deps = None
        if "depends_on" in value:
            if not isinstance(value["depends_on"], list):
                raise _bad("depends_on is a list of {node, label}")
            deps = []
            for dep in value["depends_on"]:
                dep = {"node": dep} if isinstance(dep, str) else dep
                if not isinstance(dep, dict) or not dep.get("node"):
                    raise _bad("depends_on entries are {node: R3 | topic:N4, label}")
                deps.append(
                    dict(
                        node=aliases.get(dep["node"], dep["node"]),
                        label=dep.get("label", ""),
                    )
                )
        if action == "add":
            if value.get("kind") not in NODE_KINDS:
                raise _bad(
                    f"roadmap node kind is one of {', '.join(NODE_KINDS)}",
                    "use kind: result for an established result, route for a "
                    "(rejected) route, question for an open decision",
                )
            number = (
                max(
                    (int(n["node_id"][1:]) for n in store.rows("roadmap_nodes")),
                    default=0,
                )
                + 1
            )
            ident = f"R{number}"
            store.insert(
                "roadmap_nodes",
                dict(
                    node_id=ident,
                    subject_id=subject_id(value.get("subject")),
                    kind=value["kind"],
                    statement=value.get("statement", ""),
                    own_status=value.get("status", "open"),
                    node_date=_date(value.get("date")),
                    round_ref=value.get("round"),
                    folder=value.get("folder"),
                    decision_ref=value.get("decision"),
                    needs_next=value.get("needs_next", ""),
                    links_json=json.dumps(value.get("links", []), ensure_ascii=False),
                    deps_json=json.dumps(deps or [], ensure_ascii=False),
                    created_at=at,
                    updated_at=at,
                ),
            )
            if value.get("ref"):
                aliases[value["ref"]] = ident
            store.event("roadmap", ident, "add-node", None, value)
        elif action == "set":
            ident = aliases.get(value.get("id"), value.get("id"))
            store.get("roadmap_nodes", ident)
            updates = {}
            if "subject" in value:
                updates["subject_id"] = subject_id(value["subject"])
            for key, column in (
                ("statement", "statement"),
                ("status", "own_status"),
                ("needs_next", "needs_next"),
                ("kind", "kind"),
                ("round", "round_ref"),
                ("folder", "folder"),
                ("decision", "decision_ref"),
            ):
                if key in value:
                    updates[column] = value[key]
            if "date" in value:
                updates["node_date"] = _date(value["date"])
            if "links" in value:
                updates["links_json"] = json.dumps(value["links"], ensure_ascii=False)
            if deps is not None:
                updates["deps_json"] = json.dumps(deps, ensure_ascii=False)
            for column, new in updates.items():
                store.conn.execute(
                    f"UPDATE roadmap_nodes SET {column}=?, updated_at=? "
                    "WHERE node_id=?",
                    (new, at, ident),
                )
            store.event("roadmap", ident, "set-node", None, value)
        else:
            raise _bad(f"unknown roadmap node operation {action}")
    return aliases


# ---------------------------------------------------------------- summary


def _template_path(context):
    from expnote.research.templates import ProjectTemplates

    return ProjectTemplates(context).root / SUMMARY_TEMPLATE_FILE


def default_summary_template():
    sections = []
    for name in DEFAULT_SUMMARY_SECTIONS:
        body = (
            "{{reports}}"
            if name == "Materials"
            else "{{decisions}}"
            if name == "Open decisions"
            else ""
        )
        sections.append(f"## {name}\n\n{body}\n" if body else f"## {name}\n")
    return (
        "# {{title}}\n\n"
        "> - Model: {{model}}\n> - Dispatcher: {{dispatcher}}\n"
        "> - Date: {{date}}\n> - Status: draft\n\n" + "\n".join(sections)
    )


def summary_template(context):
    path = _template_path(context)
    if path.is_file():
        return path.read_text(encoding="utf-8-sig"), str(path), True
    return default_summary_template(), str(path), False


def _normal_heading(text):
    text = re.sub(r"[*_`$]", "", text).strip()
    text = re.sub(
        r"^(?:\u00a7\s*)?(?:\d+(?:\.\d+)*|[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d"
        r"\u4e03\u516b\u4e5d\u5341]+|[IVXivx]+)[.)\u3001\uff0e:\uff1a]?\s+",
        "",
        text,
    )
    text = re.sub(r"^(?:\d+|[\u4e00-\u5341]+)[\u3001\uff0e.]\s*", "", text)
    return " ".join(text.casefold().split())


def required_sections(context):
    text, _path, _custom = summary_template(context)
    found = [m[1].strip() for m in re.finditer(r"(?m)^##\s+(.+?)\s*#*\s*$", text)]
    return found or list(DEFAULT_SUMMARY_SECTIONS)


def check_summary(text, required):
    """Missing, out-of-order and not-top-level required sections of a summary."""
    headings = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\s*(`{3,}|~{3,})", line):
            in_fence = not in_fence
            continue
        match = None if in_fence else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            headings.append(dict(level=len(match[1]), text=match[2], line=number))
    body = headings[1:] if headings and headings[0]["level"] == 1 else headings
    top = min((h["level"] for h in body), default=2)
    found = {}
    not_top = []
    for name in required:
        want = _normal_heading(name)
        for h in body:
            got = _normal_heading(h["text"])
            if (
                got == want
                or got.startswith(want + " ")
                or got.startswith(want + "(")
                or got.startswith(want + "\uff08")
            ):
                if h["level"] == top:
                    found[name] = h
                    break
                not_top.append(name)
                break
    missing = [n for n in required if n not in found and n not in not_top]
    present = [n for n in required if n in found]
    out_of_order = []
    last = 0
    for name in present:
        if found[name]["line"] < last:
            out_of_order.append(name)
        last = max(last, found[name]["line"])
    top_titles = [h["text"] for h in body if h["level"] == top]
    return dict(
        ok=not missing and not out_of_order and not not_top,
        required=list(required),
        missing=missing,
        outOfOrder=out_of_order,
        notTopLevel=not_top,
        topLevelHeadings=top_titles,
    )


def summary_warnings(result, path):
    warnings = []
    if result["missing"] or result["notTopLevel"]:
        warnings.append(
            {
                "code": "SUMMARY_SECTIONS_MISSING",
                "message": f"{path}: required top-level sections missing: "
                + ", ".join(result["missing"] + result["notTopLevel"]),
            }
        )
    if result["outOfOrder"]:
        warnings.append(
            {
                "code": "SUMMARY_SECTIONS_ORDER",
                "message": f"{path}: sections out of the required order: "
                + ", ".join(result["outOfOrder"]),
            }
        )
    return warnings


def summary_scaffold(
    store, context, topic, *, round_no=None, title=None, model=None, dispatcher=None
):
    from expnote.research import discussions

    rounds = [r for r in store.rows("discussion_rounds") if r["topic_id"] == topic]
    if round_no is None:
        current = next((r for r in rounds if r["status"] == "open"), None)
        round_no = (
            current["round_no"]
            if current
            else max((r["round_no"] for r in rounds), default=1)
        )
    docs = [d for d in store.rows("discussion_docs") if d["topic_id"] == topic]
    folder = store.get("discussion_topics", topic)["folder_rel"]
    reports = [
        d for d in docs if d["doc_kind"] == "report" and d["round_no"] == round_no
    ]
    # Reports written into reports/ but not yet published join this round on
    # publish, so they are listed too.
    root = discussions.safe_topic_root(context, store, topic)
    tracked = {d["file_key"].rsplit("/", 1)[-1] for d in docs}
    reports_dir = root / "reports"
    if reports_dir.is_symlink():
        raise ResearchError(
            "CONFLICT",
            f"{reports_dir} is a symbolic link; a report folder is never followed",
            exit_code=5,
            remediation="replace it with a real directory",
        )
    for path in sorted(reports_dir.glob("*.md")):
        name = discussions.DOC_NAME.fullmatch(path.name)
        if not name or path.name in tracked:
            continue
        try:
            raw = open_regular_nofollow(path)
        except (NotRegularFileError, UnreadableFileError) as error:
            raise ResearchError(
                "CONFLICT",
                f"reports/{path.name}: not read ({error}); a report that is a "
                "symbolic link, directory or device is never read into a scaffold",
                exit_code=5,
                remediation="replace it with a regular Markdown file",
            ) from None
        if raw is None:
            continue
        heading = re.search(r"(?m)^#\s+(.+)$", raw.decode("utf-8-sig"))
        reports.append(
            dict(
                seq=int(name[1]),
                sub_seq=int(name[2] or 0),
                title=heading[1].strip() if heading else name[3],
                file_key=f"{folder}/reports/{path.name}",
            )
        )
    reports.sort(key=discussions.seq_key)
    prefix = f"{folder}/"

    def rel(doc):
        key = doc["file_key"]
        index = key.find(prefix)
        return key[index + len(prefix) :] if index >= 0 else key

    def link_text(doc):
        label = discussions.seq_label(doc)
        title = doc["title"]
        return title if title.startswith(label) else f"{label} {title}"

    report_lines = (
        "\n".join(f"- [{link_text(d)}]({rel(d)})" for d in reports)
        or "- (no research report published in this round yet)"
    )
    decisions = [
        d
        for d in list_decisions(store, topic=topic, status="open")
        if d["raisedIn"] == topic
    ]
    decision_lines = (
        "\n".join(f"- {d['id']}: {d['question']}" for d in decisions) or "- (none open)"
    )
    text, _path, _custom = summary_template(context)
    missing = [
        flag
        for name, flag, value in (
            ("model", "--model", model),
            ("dispatcher", "--dispatcher", dispatcher),
        )
        if not value and re.search(r"\{\{\s*" + name + r"\s*\}\}", text)
    ]
    if missing:
        raise _bad(
            f"the author block needs {' and '.join(missing)}",
            "pass --model <your model> --dispatcher <who dispatched you>",
        )
    values = dict(
        title=title or "Summary",
        model=model or "",
        dispatcher=dispatcher or "",
        date=_now()[:10],
        topic=topic,
        round=str(round_no),
        reports=report_lines,
        decisions=decision_lines,
    )
    rendered = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values.get(m[1], m[0]), text)
    next_seq = max((d["seq"] for d in docs), default=0) + 1
    return dict(
        markdown=rendered,
        round=round_no,
        suggestedPath=f"{next_seq:02d}_summary.md",
        requiredSections=required_sections(context),
        reports=[d["file_key"] for d in reports],
    )

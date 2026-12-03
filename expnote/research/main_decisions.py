"""Main decisions: methodology rulings grouped under one short statement.

A main decision (`MD-nnnn`) groups rulings that settle one matter. It has a
statement, a subject (a roadmap lane), the date the matter was settled, an
ordered list of member rulings and an author label. The statement is an
agent's summary (`statement_by='agent'`) until the user edits it in the Web UI
(`statement_by='user'`); it is never the user's words, never enters the
confirmation queue and never serves as a basis. Grouping changes nothing in a
ruling: a ruling belongs to at most one main decision, and its text, status
and review state stay where they are (the decision store and `ruling_meta`).
"""

from __future__ import annotations

import datetime
import re

from expnote.research.errors import ResearchError

PREFIX = "MD"
STATEMENT_LABELS = {"agent": "agent summary", "user": "your words"}


def _bad(message, code="USAGE_BAD_OPTION", exit_code=2):
    return ResearchError(code, message, exit_code=exit_code)


def _now():
    from expnote.db import now_iso

    return now_iso()


def _date(value) -> str:
    text = str(value or "").strip()
    try:
        return datetime.date.fromisoformat(text).isoformat()
    except ValueError:
        raise _bad(f"date must be YYYY-MM-DD, not {value!r}") from None


def _statement(value) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise _bad("the statement is empty", code="USAGE_EMPTY_TEXT")
    return text


def _subject(store, value) -> str:
    wanted = str(value or "").strip()
    for row in store.rows("roadmap_subjects"):
        if row["subject_id"].lower() == wanted.lower():
            return row["subject_id"]
    raise ResearchError(
        "MAIN_SUBJECT_UNKNOWN",
        f"no roadmap subject {value!r}; a main decision's subject is a lane",
        exit_code=3,
    )


def all_rulings(context, store):
    """Every methodology ruling (in force or not), withdrawal records excepted."""
    from expnote.research.discuss_records import ruling_rows

    return ruling_rows(context, store, None, include_all=True, project=True)


def member_target(ref, rulings, decisions=None) -> str:
    """`decision:<scope>:<n>` of a methodology ruling named by id, number or target."""
    from expnote.research.discuss_records import ruling_ref_target

    text = str(ref).strip()
    if re.fullmatch(r"decision:\w+:\d+", text):
        if any(r["target"] == text for r in rulings):
            return text
        number = int(text.rsplit(":", 1)[1])
    else:
        found = ruling_ref_target(text, rulings)
        if found is not None:
            return found
        match = re.search(r"(\d+)$", text)
        number = int(match[1]) if match else None
    if number is not None and decisions is not None and decisions.get(number):
        raise ResearchError(
            "MAIN_NOT_METHODOLOGY",
            f"{ref} is not a methodology ruling; only rulings recorded through "
            "discussions join a main decision",
            exit_code=2,
        )
    raise ResearchError("ADDRESS_NOT_FOUND", f"no ruling {ref!r}", exit_code=3)


def rows(store) -> list[dict]:
    """Main decisions with their ordered member targets."""
    members: dict[str, list[tuple[int, str]]] = {}
    for m in store.rows("main_decision_members"):
        members.setdefault(m["main_id"], []).append((m["ordinal"], m["target"]))
    out = []
    for row in sorted(store.rows("main_decisions"), key=lambda r: r["number"]):
        out.append(
            dict(row, members=[t for _, t in sorted(members.get(row["id"], []))])
        )
    return out


def _get(store, ident) -> dict:
    text = str(ident).strip().upper()
    match = re.fullmatch(rf"(?:{PREFIX}-)?0*(\d+)", text)
    for row in rows(store):
        if row["id"] == text or (match and row["number"] == int(match[1])):
            return row
    raise ResearchError("ADDRESS_NOT_FOUND", f"no main decision {ident!r}", exit_code=3)


def _owner(store) -> dict[str, str]:
    return {m["target"]: m["main_id"] for m in store.rows("main_decision_members")}


def _set_members(store, main_id, targets) -> None:
    store.conn.execute("DELETE FROM main_decision_members WHERE main_id=?", (main_id,))
    for ordinal, target in enumerate(targets, start=1):
        store.insert(
            "main_decision_members",
            dict(target=target, main_id=main_id, ordinal=ordinal),
        )


def _resolve_members(store, context, refs, main_id=None, *, rulings, decisions):
    targets = []
    owner = _owner(store)
    for ref in refs:
        target = member_target(ref, rulings, decisions)
        if target in targets:
            raise _bad(f"{ref} is listed twice")
        taken = owner.get(target)
        if taken and taken != main_id:
            raise ResearchError(
                "MAIN_MEMBER_TAKEN",
                f"{ref} already belongs to {taken}; a ruling belongs to at most "
                "one main decision",
                exit_code=5,
            )
        targets.append(target)
    return targets


def _event(store, ident, action, before, after):
    store.event("main_decision", ident, action, before, after)


def _decisions_reader(context):
    """A lookup of decision numbers in the decision store (any domain)."""
    from expnote.research.decision_store import read_store

    with read_store(context.entry.id) as decisions:
        numbers = {r["number"] for r in decisions.rows()} if decisions else set()

    class _Numbers:
        def get(self, number):
            return number in numbers

    return _Numbers()


def create(
    store,
    context,
    *,
    subject,
    date,
    statement,
    members=(),
    author="agent",
    rulings=None,
    decisions=None,
):
    """A new main decision; the statement is an agent summary."""
    rulings = rulings if rulings is not None else all_rulings(context, store)
    decisions = decisions if decisions is not None else _decisions_reader(context)
    number = store.conn.execute(
        "SELECT COALESCE(MAX(number), 0) + 1 FROM main_decisions"
    ).fetchone()[0]
    ident = f"{PREFIX}-{number:04d}"
    author = " ".join(str(author or "").split())
    if not author:
        raise _bad("the author label is empty", code="USAGE_EMPTY_TEXT")
    at = _now()
    row = dict(
        id=ident,
        number=number,
        statement=_statement(statement),
        statement_by="agent",
        subject_id=_subject(store, subject),
        settled_on=_date(date),
        author=author,
        created_at=at,
        updated_at=at,
        version=1,
    )
    targets = _resolve_members(
        store, context, members, ident, rulings=rulings, decisions=decisions
    )
    store.insert("main_decisions", row)
    _set_members(store, ident, targets)
    _event(store, ident, "create", None, dict(row, members=targets))
    return dict(row, members=targets)


def edit(
    store,
    context,
    ident,
    *,
    statement=None,
    date=None,
    subject=None,
    by="agent",
    expected_version=None,
):
    """Change the statement, date or subject.

    `by='user'` (the Web UI) makes the statement the user's own words. An
    agent may change an agent summary (it stays one) but never a statement the
    user wrote (`_guard_user_statement`); repeating it unchanged is a no-op.
    """
    row = _get(store, ident)
    if statement is not None and by != "user":
        if _guard_user_statement(row, statement):
            statement = None  # the user's statement, repeated unchanged
            if date is None and subject is None:
                return dict(row)
    if expected_version is not None and row["version"] != expected_version:
        raise ResearchError(
            "CONFLICT",
            f"{row['id']} changed since it was read (version {row['version']})",
            exit_code=5,
        )
    changes = {}
    if statement is not None:
        changes["statement"] = _statement(statement)
        changes["statement_by"] = "user" if by == "user" else "agent"
    if date is not None:
        changes["settled_on"] = _date(date)
    if subject is not None:
        changes["subject_id"] = _subject(store, subject)
    if not changes:
        raise _bad("nothing to change: give a statement, a date or a subject")
    changes.update(updated_at=_now(), version=row["version"] + 1)
    sets = ", ".join(f"{k}=?" for k in changes)
    store.conn.execute(
        f"UPDATE main_decisions SET {sets} WHERE id=?", (*changes.values(), row["id"])
    )
    before = {k: row[k] for k in changes}
    _event(store, row["id"], "edit", before, changes)
    return dict(_get(store, row["id"]))


def _guard_user_statement(row, statement) -> bool:
    """True when `row`'s statement is the user's and `statement` repeats it.

    A different statement for a user-written one is refused: only the user
    changes it, in the Web UI. No flag or setting bypasses this.
    """
    if row["statement_by"] != "user":
        return False
    if _statement(statement) == row["statement"]:
        return True
    raise ResearchError(
        "MAIN_STATEMENT_USER_WORDS",
        f"the statement of {row['id']} is the user's own words; an agent cannot "
        "change it",
        exit_code=5,
        remediation="the user wrote this statement; it can only be changed in the "
        "Web UI. Change the date, subject or members instead, or ask the user",
    )


def assign(store, context, ident, refs, *, rulings=None, decisions=None):
    """Append rulings to a main decision (in the order given)."""
    row = _get(store, ident)
    rulings = rulings if rulings is not None else all_rulings(context, store)
    decisions = decisions if decisions is not None else _decisions_reader(context)
    added = _resolve_members(
        store, context, refs, row["id"], rulings=rulings, decisions=decisions
    )
    targets = row["members"] + [t for t in added if t not in row["members"]]
    _set_members(store, row["id"], targets)
    _touch(store, row)
    _event(
        store, row["id"], "assign", {"members": row["members"]}, {"members": targets}
    )
    return dict(_get(store, row["id"]))


def unassign(store, context, refs, *, rulings=None):
    """Take rulings out of whichever main decision holds them."""
    rulings = rulings if rulings is not None else all_rulings(context, store)
    owner = _owner(store)
    removed = []
    for ref in refs:
        target = member_target(ref, rulings)
        main_id = owner.get(target)
        if main_id is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"{ref} is not in a main decision", exit_code=3
            )
        removed.append((main_id, target))
    changed = []
    for main_id in sorted({m for m, _ in removed}):
        row = _get(store, main_id)
        gone = {t for m, t in removed if m == main_id}
        targets = [t for t in row["members"] if t not in gone]
        _set_members(store, main_id, targets)
        _touch(store, row)
        _event(
            store,
            main_id,
            "unassign",
            {"members": row["members"]},
            {"members": targets},
        )
        changed.append(dict(_get(store, main_id)))
    return changed


def reorder(store, context, ident, refs, *, rulings=None):
    """Put a main decision's members in a new order (the same set)."""
    row = _get(store, ident)
    rulings = rulings if rulings is not None else all_rulings(context, store)
    targets = [member_target(ref, rulings) for ref in refs]
    if sorted(targets) != sorted(row["members"]) or len(set(targets)) != len(targets):
        raise _bad(
            f"reorder lists exactly the members of {row['id']}: "
            + ", ".join(row["members"])
        )
    _set_members(store, row["id"], targets)
    _touch(store, row)
    _event(
        store, row["id"], "reorder", {"members": row["members"]}, {"members": targets}
    )
    return dict(_get(store, row["id"]))


def _touch(store, row):
    store.conn.execute(
        "UPDATE main_decisions SET updated_at=?, version=version+1 WHERE id=?",
        (_now(), row["id"]),
    )


BATCH_KEYS = {"main_decisions", "unassign"}
ENTRY_KEYS = {"id", "subject", "date", "statement", "members", "author"}


def apply_batch(store, context, spec, *, author="agent"):
    """Create or change many main decisions in one step (a reviewed file).

    `spec` = {main_decisions: [{id?, subject, date, statement, members}],
    unassign: [rulings]}. An entry without `id` is created; one with `id`
    changes the fields it gives, and its `members` (when given) replace the
    member list in that order. Unassignments run first, then the entries in
    file order.
    """
    if not isinstance(spec, dict) or not set(spec) <= BATCH_KEYS or not spec:
        raise _bad(
            "the batch file is a mapping with main_decisions: [...] and/or "
            "unassign: [...]"
        )
    entries = spec.get("main_decisions") or []
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise _bad("main_decisions is a list of mappings")
    # Refuse a changed user-written statement before anything is written.
    for entry in entries:
        if entry.get("id") is not None and entry.get("statement") is not None:
            _guard_user_statement(_get(store, entry["id"]), entry["statement"])
    rulings = all_rulings(context, store)
    decisions = _decisions_reader(context)
    report = {"created": [], "changed": [], "unassigned": [], "moved": []}
    if spec.get("unassign"):
        report["unassigned"] = [
            r["id"]
            for r in unassign(store, context, list(spec["unassign"]), rulings=rulings)
        ]
    for entry in entries:
        unknown = set(entry) - ENTRY_KEYS
        if unknown:
            raise _bad(f"unknown keys in a main decision entry: {sorted(unknown)}")
        if entry.get("members") is not None and not isinstance(entry["members"], list):
            raise _bad("members is a list of ruling ids")
    # A ruling an entry lists leaves the main decision that holds it first, so
    # moves between main decisions do not depend on the order of the entries.
    owner = _owner(store)
    moving = []
    for entry in entries:
        own = _get(store, entry["id"])["id"] if entry.get("id") is not None else None
        for ref in entry.get("members") or []:
            target = member_target(ref, rulings, decisions)
            if owner.get(target) not in (None, own):
                moving.append(target)
    if moving:
        report["moved"] = sorted(set(moving))
        unassign(store, context, sorted(set(moving)), rulings=rulings)
    for entry in entries:
        members = entry.get("members")
        if entry.get("id") is None:
            missing = [k for k in ("subject", "date", "statement") if not entry.get(k)]
            if missing:
                raise _bad(f"a new main decision needs {missing}")
            row = create(
                store,
                context,
                subject=entry["subject"],
                date=entry["date"],
                statement=entry["statement"],
                members=members or [],
                author=entry.get("author") or author,
                rulings=rulings,
                decisions=decisions,
            )
            report["created"].append(row["id"])
            continue
        row = _get(store, entry["id"])
        fields = {k: entry[k] for k in ("statement", "date", "subject") if k in entry}
        if fields:
            edit(store, context, row["id"], **fields)
        if members is not None:
            targets = _resolve_members(
                store, context, members, row["id"], rulings=rulings, decisions=decisions
            )
            current = _get(store, row["id"])
            _set_members(store, row["id"], targets)
            _touch(store, current)
            _event(
                store,
                row["id"],
                "members",
                {"members": current["members"]},
                {"members": targets},
            )
        report["changed"].append(row["id"])
    return report


# ---------------------------------------------------------------- views


def _subjects(store):
    return {
        s["subject_id"]: s
        for s in sorted(store.rows("roadmap_subjects"), key=lambda s: s["ordinal"])
    }


def _ended(ruling) -> bool:
    return bool(ruling.get("withdrawn")) or ruling["status"] in (
        "superseded",
        "rejected",
    )


def view(context, store, *, topic=None, rulings=None):
    """Main decisions and ungrouped rulings for a topic page (or the project).

    `rulings` are the rulings the page shows (a topic's own and project-level
    ones); each group lists the members among them in its order, and counts
    the rest as `otherMembers`. Groups come by subject in lane order, newest
    first within a subject.
    """
    from expnote.research.discuss_records import ruling_rows

    if rulings is None:
        rulings = ruling_rows(
            context, store, topic, include_all=True, project=topic is None
        )
    by_target = {r["target"]: r for r in rulings}
    subjects = _subjects(store)
    groups = []
    grouped = set()
    for row in rows(store):
        members = [by_target[t] for t in row["members"] if t in by_target]
        if topic is not None and not members:
            continue
        grouped.update(t for t in row["members"])
        # The members in the user's confirmation queue: flagged and in force.
        awaiting = [m["target"] for m in members if m.get("needsReview")]
        subject = subjects.get(row["subject_id"])
        groups.append(
            dict(
                id=row["id"],
                number=row["number"],
                statement=row["statement"],
                statementBy=row["statement_by"],
                statementLabel=STATEMENT_LABELS[row["statement_by"]],
                subject=row["subject_id"],
                subjectTitle=subject["title"] if subject else row["subject_id"],
                date=row["settled_on"],
                author=row["author"],
                version=row["version"],
                updatedAt=row["updated_at"],
                memberTargets=row["members"],
                members=members,
                memberCount=len(row["members"]),
                membersInForce=sum(1 for m in members if m["inForce"]),
                otherMembers=len(row["members"]) - len(members),
                awaitingReview=len(awaiting),
                awaitingTargets=awaiting,
                inForce=not members or not all(_ended(m) for m in members),
            )
        )
    order = {sid: i for i, sid in enumerate(subjects)}
    groups.sort(key=lambda g: -g["number"])
    groups.sort(key=lambda g: g["date"], reverse=True)
    groups.sort(key=lambda g: order.get(g["subject"], len(order)))
    # In force or proposed: the rulings the user still has to see.
    ungrouped = [r for r in rulings if r["target"] not in grouped and not _ended(r)]
    out = {
        "subjects": [
            {"id": sid, "title": s["title"], "ordinal": s["ordinal"]}
            for sid, s in subjects.items()
        ],
        "groups": groups,
        "ungrouped": ungrouped,
    }
    out["counts"] = counts(out)
    return out


def counts(data) -> dict:
    """The headline of a methodology view: main decisions and ungrouped rulings
    in force (the unit the user counts is the main decision)."""
    decisions = sum(1 for g in data["groups"] if g["inForce"])
    ungrouped = sum(1 for r in data["ungrouped"] if r["inForce"])
    label = f"{decisions} decision{'s' if decisions != 1 else ''}"
    if ungrouped:
        label += f" · {ungrouped} ungrouped"
    return {"decisions": decisions, "ungrouped": ungrouped, "label": label}


def latest(context, store, topic, *, rulings=None, limit=3):
    """The newest main decisions of a topic by date, else its newest rulings."""
    data = view(context, store, topic=topic, rulings=rulings)
    groups = sorted(
        (g for g in data["groups"] if g["inForce"]),
        key=lambda g: (g["date"], g["number"]),
        reverse=True,
    )
    if groups:
        return [
            {
                "kind": "main",
                "id": g["id"],
                "date": g["date"],
                "text": g["statement"],
                "statementBy": g["statementBy"],
            }
            for g in groups[:limit]
        ]
    in_force = sorted(
        (r for r in data["ungrouped"] if r["inForce"]),
        key=lambda r: (r["date"], r["number"]),
        reverse=True,
    )
    return [
        {"kind": "ruling", "id": r["id"], "date": r["date"], "text": r["title"]}
        for r in in_force[:limit]
    ]


def backup_bytes(store) -> bytes:
    """JSONL of the main decisions and their members (the root's backup)."""
    import json

    lines = []
    for row in rows(store):
        lines.append(
            json.dumps(
                {"kind": "main-decision", **row}, ensure_ascii=False, sort_keys=True
            )
        )
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")

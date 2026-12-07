"""The glossary: the terms a project's discussions use, agreed with the user.

A term is project-level (`topic_id` NULL, visible from every topic) or
topic-level; a topic-level term may refine a project-level one of the same
name, and inside that topic the topic's entry is the one in force. An agent
only proposes; a term becomes agreed when the user agrees in the Web UI, or on
the user's own words cited as basis (the same bases a ruling accepts). Every
function takes the caller's AnnotationStore inside the caller's transaction.
"""

from __future__ import annotations

import json

from expnote.research.errors import ResearchError

LEVELS = ("topic", "project")
STATUSES = ("proposed", "agreed", "retired")
BASIS_SOURCES = ("relayed", "user-comment", "user-ui")
AGREED_LABELS = {
    "user": "agreed by the user in the Web UI",
    "relayed": "agreed on the user's words relayed by an agent",
    "user-comment": "agreed on the user's comment",
    "user-ui": "agreed on words the user typed in the Web UI",
}


def _bad(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _conflict(message, remediation=None):
    return ResearchError("CONFLICT", message, exit_code=5, remediation=remediation)


def _now():
    from expnote.db import now_iso

    return now_iso()


def term_key(term):
    """The comparison key of a term: whitespace collapsed, case folded."""
    return " ".join(term.split()).casefold()


def _term(value):
    if not isinstance(value, str) or not value.strip():
        raise _bad("glossary term is empty", code="USAGE_EMPTY_TEXT")
    return " ".join(value.split())


def _definition(value):
    if not isinstance(value, str) or not value.strip():
        raise _bad("glossary definition is empty", code="USAGE_EMPTY_TEXT")
    return value.strip()


def _aliases(value, term):
    """The words a term replaces: a list of distinct non-empty strings."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
        raise _bad("glossary aliases must be a list of words the term replaces")
    out, seen = [], {term_key(term)}
    for alias in value:
        alias = " ".join(alias.split())
        if alias and term_key(alias) not in seen:
            seen.add(term_key(alias))
            out.append(alias)
    return out


def _live_twin(store, topic_id, key, exclude=None):
    return store.conn.execute(
        "SELECT * FROM glossary_terms WHERE COALESCE(topic_id,'')=COALESCE(?,'') "
        "AND term_key=? AND status!='retired' AND id IS NOT ?",
        (topic_id, key, exclude),
    ).fetchone()


def view(row):
    return dict(
        id=row["id"],
        term=row["term"],
        definition=row["definition"],
        aliases=json.loads(row["aliases_json"] or "[]"),
        level="project" if row["topic_id"] is None else "topic",
        topic=row["topic_id"],
        status=row["status"],
        proposedBy=row["proposed_by"],
        agreedBy=row["agreed_by"],
        agreedLabel=AGREED_LABELS.get(row["agreed_by"]),
        basisId=row["basis_id"],
        basisQuote=row["basis_quote"],
        retiredReason=row["retired_reason"],
        round=row["round_no"],
        userRev=row["user_rev"],
        createdAt=row["created_at"],
        updatedAt=row["updated_at"],
        agreedAt=row["agreed_at"],
        version=row["version"],
    )


def terms(store, topic=None, *, project=False, include_retired=False):
    """The glossary as one topic sees it: project-level terms and the topic's.

    `project`: every scope. A topic entry that shares its name with a
    project-level entry carries `refines` (that entry's id), and the
    project entry `refinedBy` (when one topic is viewed) or `refinedIn` (the
    topics). `inForce`: agreed and not refined by an agreed topic entry.
    """
    rows = [
        r
        for r in store.rows("glossary_terms")
        if (include_retired or r["status"] != "retired")
        and (project or r["topic_id"] in (None, topic))
    ]
    out = [view(r) for r in rows]
    by_key = {}
    for row, item in zip(rows, out, strict=True):
        item["_key"] = row["term_key"]
        by_key.setdefault(row["term_key"], []).append(item)
    for item in out:
        item["refines"] = None
        item["refinedBy"] = None
        item["refinedIn"] = []
    for group in by_key.values():
        live = [i for i in group if i["status"] != "retired"]
        top = next((i for i in live if i["level"] == "project"), None)
        if top is None:
            continue
        for item in live:
            if item["level"] == "topic":
                item["refines"] = top["id"]
                top["refinedIn"].append(item["topic"])
                if not project:
                    top["refinedBy"] = item["id"]
    for item in out:
        refined = any(
            o["status"] == "agreed"
            for o in by_key[item.pop("_key")]
            if o["level"] == "topic" and o["refines"] == item["id"]
        )
        item["inForce"] = item["status"] == "agreed" and not (
            item["level"] == "project" and refined and not project
        )
    out.sort(
        key=lambda i: (i["level"] != "project", i["topic"] or "", i["term"].casefold())
    )
    return out


def propose(
    store,
    *,
    topic,
    term,
    definition,
    aliases=None,
    level="topic",
    round_no=None,
    proposed_by="agent",
    basis=None,
    actor="cli",
):
    """An agent's term: proposed, or agreed when `basis` holds the user's words.

    basis: None, or dict(id, quote, source) with source relayed, user-comment
    or user-ui (validated by the caller as a ruling's basis is). A proposal of
    a name already proposed in the scope is refused; with a basis it agrees
    that proposal (with this wording). An agreed name is refused: the user
    retires it first.
    """
    if level not in LEVELS:
        raise _bad("glossary level must be topic or project")
    if level == "topic" and not topic:
        raise _bad("a topic-level term needs a topic")
    term = _term(term)
    definition = _definition(definition)
    aliases = _aliases(aliases, term)
    if basis is not None and basis.get("source") not in BASIS_SOURCES:
        raise ResearchError(
            "USER_WORDS_REQUIRED",
            "a term is agreed only on the user's own words",
            exit_code=5,
            remediation="relay the user's words (relayed: [{quote: ...}]) and cite "
            "basis: relayed[0], or leave basis out to propose the term",
        )
    scope = None if level == "project" else topic
    key = term_key(term)
    at = _now()
    twin = _live_twin(store, scope, key)
    if twin is not None:
        if basis is None or twin["status"] != "proposed":
            raise _conflict(
                f"the term {twin['term']!r} is already {twin['status']} at this "
                f"level as {twin['id']}",
                "use the term as it stands; with the user's words as basis an "
                "entry agrees a proposed term; the user retires an agreed one in "
                "the Web UI",
            )
        before = dict(twin)
        store.conn.execute(
            "UPDATE glossary_terms SET term=?, term_key=?, definition=?, "
            "aliases_json=?, status='agreed', agreed_by=?, basis_id=?, "
            "basis_quote=?, agreed_at=?, updated_at=?, version=version+1 WHERE id=?",
            (
                term,
                key,
                definition,
                json.dumps(aliases, ensure_ascii=False),
                basis["source"],
                basis["id"],
                basis["quote"],
                at,
                at,
                twin["id"],
            ),
        )
        new = store.get("glossary_terms", twin["id"])
        store.event("glossary", twin["id"], "agree", before, dict(new), actor=actor)
        return view(new)
    number = (
        store.conn.execute(
            "SELECT COALESCE(MAX(number),0) FROM glossary_terms"
        ).fetchone()[0]
        + 1
    )
    row = dict(
        number=number,
        id=f"TERM-{number:04d}",
        topic_id=scope,
        term=term,
        term_key=key,
        definition=definition,
        aliases_json=json.dumps(aliases, ensure_ascii=False),
        status="agreed" if basis else "proposed",
        proposed_by=proposed_by or "agent",
        agreed_by=basis["source"] if basis else None,
        basis_id=basis["id"] if basis else None,
        basis_quote=basis["quote"] if basis else None,
        round_no=round_no,
        created_at=at,
        updated_at=at,
        agreed_at=at if basis else None,
    )
    store.insert("glossary_terms", row)
    store.event(
        "glossary", row["id"], "agree" if basis else "propose", None, row, actor=actor
    )
    return view(store.get("glossary_terms", row["id"]))


def _user_change(store, ident, expected_version, status):
    row = store.get("glossary_terms", ident)
    if not isinstance(expected_version, int) or isinstance(expected_version, bool):
        raise _bad("expectedVersion (an integer) is required", "reload the page")
    if row["version"] != expected_version:
        raise _conflict(
            f"{ident} changed (version {row['version']}); reload before acting",
            "reload the page",
        )
    if row["status"] != status:
        raise _conflict(f"{ident} is {row['status']}, not {status}")
    return row


def agree(
    store,
    ident,
    *,
    expected_version,
    term=None,
    definition=None,
    aliases=None,
    actor="gui",
):
    """The user agrees to a proposed term, optionally with their own wording."""
    row = _user_change(store, ident, expected_version, "proposed")
    term = row["term"] if term is None else _term(term)
    definition = row["definition"] if definition is None else _definition(definition)
    aliases = (
        json.loads(row["aliases_json"] or "[]")
        if aliases is None
        else _aliases(aliases, term)
    )
    key = term_key(term)
    twin = _live_twin(store, row["topic_id"], key, exclude=ident)
    if twin is not None:
        raise _conflict(
            f"the term {twin['term']!r} is already {twin['status']} at this level "
            f"as {twin['id']}"
        )
    at = _now()
    store.conn.execute(
        "UPDATE glossary_terms SET term=?, term_key=?, definition=?, aliases_json=?, "
        "status='agreed', agreed_by='user', basis_id=NULL, basis_quote=NULL, "
        "agreed_at=?, user_rev=?, updated_at=?, version=version+1 WHERE id=?",
        (
            term,
            key,
            definition,
            json.dumps(aliases, ensure_ascii=False),
            at,
            store.next_user_rev(),
            at,
            ident,
        ),
    )
    new = store.get("glossary_terms", ident)
    store.event("glossary", ident, "agree", dict(row), dict(new), actor=actor)
    return view(new)


def retire(store, ident, *, expected_version, reason=None, status=None, actor="gui"):
    """The user rejects a proposed term or retires an agreed one.

    `status`: the state the page showed (`proposed` for a reject); None takes
    the term as it stands.
    """
    row = store.get("glossary_terms", ident)
    if row["status"] not in ("proposed", "agreed"):
        raise _conflict(f"{ident} is already retired")
    row = _user_change(store, ident, expected_version, status or row["status"])
    if reason is not None and not isinstance(reason, str):
        raise _bad("reason must be text")
    rejected = row["status"] == "proposed"
    note = (reason or "").strip() or (
        "rejected by the user" if rejected else "retired by the user"
    )
    at = _now()
    store.conn.execute(
        "UPDATE glossary_terms SET status='retired', retired_reason=?, retired_at=?, "
        "user_rev=?, updated_at=?, version=version+1 WHERE id=?",
        (note, at, store.next_user_rev(), at, ident),
    )
    new = store.get("glossary_terms", ident)
    store.event(
        "glossary",
        ident,
        "reject" if rejected else "retire",
        dict(row),
        dict(new),
        actor=actor,
    )
    return view(new)


def unread_changes(store, reader, topic):
    """The user's glossary actions (agree, reject, retire) the reader has not
    acknowledged, on project-level terms and the topic's."""
    cursors = {
        r["term_id"]: r["acked_rev"]
        for r in store.rows("glossary_cursors")
        if r["reader_id"] == reader
    }
    return [
        view(row)
        for row in store.rows("glossary_terms")
        if row["topic_id"] in (topic, None)
        and row["user_rev"] > cursors.get(row["id"], 0)
    ]


def ack_upto(store, reader, topic, upto):
    """Acknowledge the user's glossary actions up to activity number `upto`."""
    at = _now()
    ids = []
    for item in unread_changes(store, reader, topic):
        if upto is not None and item["userRev"] > upto:
            continue
        store.conn.execute(
            "INSERT INTO glossary_cursors VALUES (?,?,?,?) ON CONFLICT(reader_id, "
            "term_id) DO UPDATE SET acked_rev=MAX(glossary_cursors.acked_rev, "
            "excluded.acked_rev), acked_at=excluded.acked_at",
            (reader, item["id"], item["userRev"], at),
        )
        ids.append(item["id"])
    return ids


def _cell(value):
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _section(items, heading):
    lines = [heading, ""]
    agreed = [i for i in items if i["status"] == "agreed"]
    proposed = [i for i in items if i["status"] == "proposed"]
    if not agreed and not proposed:
        return lines + ["(none)", ""]
    if agreed:
        lines += ["| Term | Definition | Replaces |", "|---|---|---|"]
        for i in agreed:
            term = i["term"] + (f" (refines {i['refines']})" if i["refines"] else "")
            lines.append(
                f"| {_cell(term)} | {_cell(i['definition'])} | "
                f"{_cell(', '.join(i['aliases']))} |"
            )
        lines.append("")
    if proposed:
        lines += ["Proposed, not agreed by the user:", ""]
        for i in proposed:
            replaces = f" (replaces: {', '.join(i['aliases'])})" if i["aliases"] else ""
            lines.append(
                f"- {i['id']} **{i['term']}** (not agreed; proposed by "
                f"{i['proposedBy']}): {i['definition']}{replaces}"
            )
        lines.append("")
    return lines


def glossary_markdown(store):
    """GLOSSARY.md: project-level terms, then one section per topic."""
    items = terms(store, project=True)
    lines = [
        "# Glossary",
        "",
        "Generated by expnote; do not edit by hand. Agree to proposed terms, edit "
        "or reject them in the Web UI (Discussions → topic → Glossary). A topic's "
        "term with the same name as a project term refines it inside that topic.",
        "",
    ]
    lines += _section([i for i in items if i["level"] == "project"], "## Project")
    for topic in sorted({i["topic"] for i in items if i["topic"]}):
        lines += _section(
            [i for i in items if i["topic"] == topic], f"## Topic {topic}"
        )
    return "\n".join(lines).encode("utf-8")

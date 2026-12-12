"""The methodology part of a `respond` file (spec 5.5).

`records` are the agent's acts of 5.3, `links` the links between records,
`answers` the user's acts of 5.4 with the user's words (a quote or a choice),
`deliver` the agent's deliveries of batch instructions (a document version
already published, or records with a note).
A record item may carry `key: <name>`; a later item names the record it made
as `@<name>`. Every check against the user's words stays in the store; this
module only maps the file onto the store's calls, in file order, inside the
transaction of the respond (validated whole on an in-memory copy first).
"""

from __future__ import annotations

import re

from expnote.research import methodology_store as ms
from expnote.research.errors import ResearchError
from expnote.research.methodology_plan import add_context_link

KEYS = ("records", "links", "answers", "deliver")
KEY_RE = re.compile(r"[A-Za-z0-9_-]+")

SOURCE_FIELDS = frozenset(
    {
        "kind",
        "target",
        "plan_part",
        "planPart",
        "version",
        "version_seq",
        "anchor",
        "title",
        "citation",
        "library",
        "vault_root",
        "vaultRoot",
        "note",
    }
)
RECORD_FIELDS = {
    "decision": (
        {"title", "question", "options"},
        {
            "recommend",
            "depends_on",
            "raised_in",
            "supersedes",
            "allow_single",
            "doc",
            "section",
            "doc_version",
        },
    ),
    "question": ({"text"}, {"raised_in", "doc", "section", "doc_version"}),
    "finding": (
        {"statement", "grade", "sources"},
        {"supports", "contradicts", "raised_in"},
    ),
    "source": ({"rec", "kind", "target"}, SOURCE_FIELDS - {"kind", "target"}),
    "no_consequence": ({"id", "reason"}, set()),
    "risk": ({"statement", "fallback"}, {"depends_on"}),
    "ruling": (set(), {"propose", "amend", "retire"}),
    "flag": ({"id", "reason"}, {"source"}),
    "default": ({"id", "option", "method_ref", "reasons"}, set()),
}
RULING_FIELDS = {
    "propose": ({"set", "title", "text"}, {"reason", "supersedes"}),
    "amend": ({"id", "text", "reason"}, set()),
    "retire": ({"id", "reason"}, set()),
}
OPTION_FIELDS = ({"label", "text"}, {"description"})
ANSWER_FIELDS = {
    "decision": ({"option"}, {"reasons"}),
    "ruling": ({"text_id"}, {"approve", "reject"}),
    "agreement": ({"approve", "expected_text"}, set()),
    "glossary": ({"agree", "expected_version"}, set()),
}
WORDS = ("quote", "choice")
LINK_FIELDS = ({"src", "rel", "dst"}, {"note"})
DELIVER_FIELDS = {
    "doc": ({"batch", "doc", "version"}, {"note"}),
    "records": ({"batch", "records", "note"}, set()),
    "ack": ({"batch", "ack", "note"}, set()),
}

# The type of each scalar field the file gives: `text` a string, `id` a
# record id or @name (a string), `ids` one or a list of them, `labels` an
# option's label or a list of them, `int` an integer, `bool` true or false.
# A `text` may be null (the store refuses an empty required text), and so may
# an optional `ids` or `labels`.
TEXT, ID, IDS, LABELS, INT, BOOL = "text", "id", "ids", "labels", "int", "bool"
SOURCE_TYPES = {
    "kind": TEXT,
    "target": TEXT,
    "plan_part": TEXT,
    "planPart": TEXT,
    "version": INT,
    "version_seq": INT,
    "anchor": TEXT,
    "title": TEXT,
    "citation": TEXT,
    "library": TEXT,
    "vault_root": TEXT,
    "vaultRoot": TEXT,
    "note": TEXT,
}
RECORD_TYPES = {
    "decision": {
        "title": TEXT,
        "question": TEXT,
        "recommend": LABELS,
        "depends_on": IDS,
        "raised_in": IDS,
        "supersedes": IDS,
        "allow_single": BOOL,
        "doc": TEXT,
        "section": TEXT,
        "doc_version": INT,
    },
    "question": {
        "text": TEXT,
        "raised_in": IDS,
        "doc": TEXT,
        "section": TEXT,
        "doc_version": INT,
    },
    "finding": {
        "statement": TEXT,
        "grade": TEXT,
        "supports": IDS,
        "contradicts": IDS,
        "raised_in": IDS,
    },
    "source": {"rec": ID, **SOURCE_TYPES},
    "no_consequence": {"id": ID, "reason": TEXT},
    "risk": {"statement": TEXT, "fallback": TEXT, "depends_on": IDS},
    "flag": {"id": ID, "reason": TEXT, "source": ID},
    "default": {"id": ID, "option": TEXT, "method_ref": TEXT, "reasons": TEXT},
}
RULING_TYPES = {
    "propose": {
        "set": TEXT,
        "title": TEXT,
        "text": TEXT,
        "reason": TEXT,
        "supersedes": IDS,
    },
    "amend": {"id": ID, "text": TEXT, "reason": TEXT},
    "retire": {"id": ID, "reason": TEXT},
}
OPTION_TYPES = {"label": TEXT, "text": TEXT, "description": TEXT}
LINK_TYPES = {"src": ID, "rel": TEXT, "dst": ID, "note": TEXT}
ANSWER_TYPES = {
    "decision": ID,
    "ruling": ID,
    "agreement": ID,
    "glossary": ID,
    "option": TEXT,
    "reasons": TEXT,
    "text_id": INT,
    "expected_text": TEXT,
    "expected_version": INT,
}
_TYPE_NAMES = {
    TEXT: "text",
    ID: "a record id or @name",
    IDS: "a record id or @name, or a list of them",
    LABELS: "an option's label or a list of labels",
    INT: "an integer",
    BOOL: "true or false",
}


def _bad(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(
        code,
        message,
        exit_code=2,
        remediation=remediation or "see docs/guides/discussion-agent-guide.md",
    )


def _fields(where, body, required, optional):
    if not isinstance(body, dict):
        raise _bad(f"{where} is a mapping")
    missing = sorted(required - set(body))
    unknown = sorted(set(body) - required - optional, key=str)
    if missing or unknown:
        parts = [f"missing {missing}"] if missing else []
        parts += [f"unknown {unknown}"] if unknown else []
        raise _bad(
            f"{where}: {'; '.join(parts)}",
            f"{where} takes {sorted(required)}"
            + (f" and optionally {sorted(optional)}" if optional else ""),
        )
    return body


def _typed(where, body, types, required=()):
    """USAGE_BAD_OPTION for a field of `body` whose value is not of its type
    in `types` (null is allowed for a text, and for an optional ids or
    labels field)."""
    for field, kind in types.items():
        if field not in body:
            continue
        value = body[field]
        if value is None and (
            kind == TEXT or (kind in (IDS, LABELS) and field not in required)
        ):
            continue
        if kind in (TEXT, ID):
            good = isinstance(value, str)
        elif kind in (IDS, LABELS):
            good = isinstance(value, str) or (
                isinstance(value, list) and all(isinstance(v, str) for v in value)
            )
        elif kind == INT:
            good = isinstance(value, int) and not isinstance(value, bool)
        else:
            good = isinstance(value, bool)
        if not good:
            raise _bad(
                f"{where}.{field} is {_TYPE_NAMES[kind]}, not "
                f"{type(value).__name__}",
                f"give {where}.{field} as {_TYPE_NAMES[kind]}",
            )


def uses_methodology(payload):
    """Whether the file uses a key that needs the relaying agent's name."""
    if not isinstance(payload, dict):
        return False
    round_options = payload.get("round")
    glossary = payload.get("glossary")
    return (
        any(payload.get(k) for k in KEYS)
        or (isinstance(round_options, dict) and _has_words(round_options))
        or (
            isinstance(glossary, list)
            and any(isinstance(e, dict) and _has_words(e) for e in glossary)
        )
    )


def _has_words(entry):
    return any(k in entry for k in WORDS)


def adopted(store):
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='adoptions'"
        ).fetchone()
        is not None
        and store.conn.execute("SELECT 1 FROM adoptions LIMIT 1").fetchone()
        is not None
    )


def need_agent(agent, what):
    if agent is None:
        raise ResearchError(
            "USAGE_BAD_ACTOR",
            f"{what} names the relaying agent",
            exit_code=2,
            remediation="pass --agent <model> to respond, or set "
            "EXPNOTE_ACTOR=agent:<model>",
        )
    return agent


def words(entry, agent, where):
    """The user's words of an entry (exactly one of quote or choice)."""
    need_agent(agent, f"{where} with the user's words")
    return ms.relayed_words(
        quote=entry.get("quote"), choice=entry.get("choice"), relayed_by=agent
    )


def check_shapes(payload):
    """The shapes of records, links, answers and deliveries, before anything
    is written."""
    for key in KEYS:
        if not isinstance(payload.get(key, []), list):
            raise _bad(f"{key} must be a list")
    keys = set()
    for n, item in enumerate(payload.get("records", [])):
        where = f"records[{n}]"
        if not isinstance(item, dict):
            raise _bad(f"{where} is a mapping {{<kind>: {{...}}, key?: <name>}}")
        kinds = sorted(set(item) - {"key"}, key=str)
        if len(kinds) != 1 or kinds[0] not in RECORD_FIELDS:
            raise _bad(
                f"{where} names one kind, not {kinds}",
                f"kinds: {', '.join(RECORD_FIELDS)}",
            )
        kind = kinds[0]
        if "key" in item:
            name = item["key"]
            if not isinstance(name, str) or not KEY_RE.fullmatch(name):
                raise _bad(f"{where}: key is a name of letters, digits, _ and -")
            if name in keys:
                raise _bad(f"{where}: key {name!r} is used twice")
            keys.add(name)
        body = _fields(f"{where}.{kind}", item[kind], *RECORD_FIELDS[kind])
        if kind in RECORD_TYPES:
            _typed(
                f"{where}.{kind}", body, RECORD_TYPES[kind], RECORD_FIELDS[kind][0]
            )
        if kind == "ruling":
            if len(body) != 1:
                raise _bad(f"{where}.ruling is one of propose, amend, retire")
            (act,) = body
            spec = _fields(f"{where}.ruling.{act}", body[act], *RULING_FIELDS[act])
            _typed(
                f"{where}.ruling.{act}", spec, RULING_TYPES[act], RULING_FIELDS[act][0]
            )
        if kind == "decision":
            options = body["options"]
            if not isinstance(options, list):
                raise _bad(f"{where}.decision.options is a list")
            for i, option in enumerate(options):
                _fields(f"{where}.decision.options[{i}]", option, *OPTION_FIELDS)
                _typed(
                    f"{where}.decision.options[{i}]",
                    option,
                    OPTION_TYPES,
                    OPTION_FIELDS[0],
                )
        if kind == "finding":
            sources = body["sources"]
            if not isinstance(sources, list) or not sources:
                raise _bad(f"{where}.finding.sources lists at least one source")
            for i, source in enumerate(sources):
                _fields(
                    f"{where}.finding.sources[{i}]",
                    source,
                    {"kind", "target"},
                    SOURCE_FIELDS - {"kind", "target"},
                )
                _typed(
                    f"{where}.finding.sources[{i}]",
                    source,
                    SOURCE_TYPES,
                    {"kind", "target"},
                )
    for n, link in enumerate(payload.get("links", [])):
        if isinstance(link, list):
            if len(link) != 3 or not all(isinstance(x, str) for x in link):
                raise _bad(f"links[{n}] is [SRC, REL, DST]")
        else:
            _fields(f"links[{n}]", link, *LINK_FIELDS)
            _typed(f"links[{n}]", link, LINK_TYPES, LINK_FIELDS[0])
    for n, answer in enumerate(payload.get("answers", [])):
        where = f"answers[{n}]"
        if not isinstance(answer, dict):
            raise _bad(f"{where} is a mapping")
        kinds = [k for k in ANSWER_FIELDS if k in answer]
        if len(kinds) != 1:
            raise _bad(
                f"{where} names one target: decision, ruling, agreement or glossary"
            )
        kind = kinds[0]
        required, optional = ANSWER_FIELDS[kind]
        _fields(where, answer, required | {kind}, optional | set(WORDS))
        _typed(where, answer, ANSWER_TYPES, required | {kind})
        flags = (answer.get("approve") is True, answer.get("reject") is True)
        if kind == "ruling" and flags not in ((True, False), (False, True)):
            raise _bad(f"{where}: a ruling answer is approve: true or reject: true")
        for flag in ("approve", "agree"):
            if flag in answer and answer[flag] is not True and kind != "ruling":
                raise _bad(f"{where}: {flag} is true")
    for n, item in enumerate(payload.get("deliver", [])):
        where = f"deliver[{n}]"
        if not isinstance(item, dict):
            raise _bad(
                f"{where} is {{batch, doc, version, note?}}, {{batch, records, "
                "note}} or {batch, ack: true, note}"
            )
        shape = (
            "ack"
            if "ack" in item
            else "records"
            if "records" in item
            else "doc"
        )
        _fields(where, item, *DELIVER_FIELDS[shape])
        for field in ("batch", "doc", "note"):
            if field in item and not isinstance(item[field], str):
                raise _bad(f"{where}: {field} is text")
        if shape == "ack" and item["ack"] is not True:
            raise _bad(f"{where}: ack is true")
        records = item.get("records")
        if shape == "records" and (
            not isinstance(records, list)
            or not all(isinstance(r, str) for r in records)
        ):
            raise _bad(f"{where}: records is a list of record ids or @names")
        version = item.get("version")
        if shape == "doc" and (
            not isinstance(version, int) or isinstance(version, bool)
        ):
            raise _bad(f"{where}: version is the version number of the document")


class _Refs:
    """`@name` references to records made earlier in the same file."""

    def __init__(self):
        self.names = {}

    def one(self, value, where):
        if not isinstance(value, str):
            raise _bad(
                f"{where} is a record id or @name, not {type(value).__name__}"
            )
        if value.startswith("@"):
            name = value[1:]
            if name not in self.names:
                raise _bad(
                    f"{where}: {value} names no record made earlier in this file",
                    "give the record `key: <name>` in an earlier records item",
                    code="USAGE_BAD_REF",
                )
            return self.names[name]
        return value

    def many(self, values, where):
        if values is None:
            return []
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            raise _bad(f"{where} is an id or a list of ids")
        return [self.one(v, where) for v in values]


def _record(store, context, topic, kind, body, agent, refs, where):
    from expnote.research import methodology_cli as cli

    by = agent
    if kind == "decision":
        options = [dict(o) for o in body["options"]]
        labels = {o["label"]: o for o in options}
        recommend = body.get("recommend") or []
        for label in [recommend] if isinstance(recommend, str) else recommend:
            if label not in labels:
                raise _bad(f"{where}.recommend names no option {label!r}")
            labels[label]["recommended"] = True
        rec = ms.new_decision(
            store,
            title=body["title"],
            question=body["question"],
            options=options,
            by=by,
            allow_single=bool(body.get("allow_single")),
            raised_in=_raised(body, topic, refs, where),
            depends_on=refs.many(body.get("depends_on"), f"{where}.depends_on"),
            supersedes=refs.many(body.get("supersedes"), f"{where}.supersedes"),
        )
        _cite_document(store, context, rec, body, by)
        return rec
    if kind == "question":
        rec = ms.new_question(
            store,
            text=body["text"],
            by=by,
            raised_in=_raised(body, topic, refs, where),
        )
        _cite_document(store, context, rec, body, by)
        return rec
    if kind == "finding":
        specs = [cli._source_spec(dict(s), context) for s in body["sources"]]
        needed = any(s.get("kind") == "plan-material" for s in specs)
        with cli._materials(context, needed) as resolve:
            return ms.add_finding(
                store,
                statement=body["statement"],
                grade=body["grade"],
                sources=specs,
                by=by,
                supports=refs.many(body.get("supports"), f"{where}.supports"),
                contradicts=refs.many(body.get("contradicts"), f"{where}.contradicts"),
                raised_in=_raised(body, topic, refs, where),
                resolve_plan_material=resolve,
            )
    if kind == "source":
        rec = refs.one(body["rec"], f"{where}.rec")
        options = cli._source_spec(
            {k: v for k, v in body.items() if k != "rec"}, context
        )
        needed = options.get("kind") == "plan-material"
        with cli._materials(context, needed) as resolve:
            if resolve is not None:
                options["resolve_plan_material"] = resolve
            row = ms.add_source(store, rec, by=by, **options)
        return rec, {"sourceRef": row["ref_id"]}
    if kind == "no_consequence":
        rec = refs.one(body["id"], f"{where}.id")
        ms.mark_no_consequence(store, rec, reason=body["reason"], by=by)
        return rec
    if kind == "risk":
        return ms.add_risk(
            store,
            statement=body["statement"],
            fallback=body["fallback"],
            by=by,
            depends_on=refs.many(body.get("depends_on"), f"{where}.depends_on"),
        )
    if kind == "ruling":
        ((act, spec),) = body.items()
        if act == "propose":
            return ms.propose_ruling(
                store,
                set_key=spec["set"],
                title=spec["title"],
                body=spec["text"],
                proposed_in=topic,
                by=by,
                reason=spec.get("reason", ""),
                supersedes=refs.many(spec.get("supersedes"), f"{where}.supersedes"),
            )
        rec = refs.one(spec["id"], f"{where}.ruling.{act}.id")
        if act == "amend":
            ms.amend_ruling(
                store,
                rec,
                body=spec["text"],
                reason=spec["reason"],
                by=by,
                proposed_in=topic,
            )
        else:
            ms.retire_ruling(
                store, rec, reason=spec["reason"], by=by, proposed_in=topic
            )
        return rec
    if kind == "flag":
        rec = refs.one(body["id"], f"{where}.id")
        source = body.get("source")
        ms.flag_decision(
            store,
            rec,
            reason=body["reason"],
            by=by,
            source=refs.one(source, f"{where}.source") if source else None,
        )
        return rec
    rec = refs.one(body["id"], f"{where}.id")
    ms.default_decision(
        store,
        rec,
        body["option"],
        method_ref=body["method_ref"],
        reasons=body["reasons"],
        by=by,
    )
    return rec


def _cite_document(store, context, rec, body, by):
    """The document source a record's `doc`, `section` and `doc_version` name."""
    from expnote.research import methodology_cli as cli

    cli.attach_document(
        store,
        context,
        rec,
        by=by,
        doc=body.get("doc"),
        section=body.get("section"),
        version=body.get("doc_version"),
    )


def _raised(body, topic, refs, where):
    """Where a record was raised: as given, else the respond's topic."""
    if "raised_in" in body:
        return refs.many(body["raised_in"], f"{where}.raised_in")
    return [topic]


def _last_words(store):
    return store.conn.execute(
        "SELECT COALESCE(MAX(words_id), 0) FROM user_words"
    ).fetchone()[0]


def _answer(store, answer, agent, refs, where):
    said = words(answer, agent, where)
    if "decision" in answer:
        rec = refs.one(answer["decision"], f"{where}.decision")
        before = ms.decision(store, rec)
        ms.answer_decision(
            store, rec, answer["option"], by=said, reasons=answer.get("reasons", "")
        )
        if before["status"] == "review":
            chosen = ms.decision(store, rec)["chosen_label"]
            outcome = "kept" if chosen == before["chosen_label"] else "changed"
        else:
            outcome = "decided"
        return rec, outcome
    if "ruling" in answer:
        rec = refs.one(answer["ruling"], f"{where}.ruling")
        if answer.get("approve"):
            ms.approve_ruling(store, rec, text_id=answer["text_id"], by=said)
            return rec, "approved"
        ms.reject_ruling(store, rec, text_id=answer["text_id"], by=said)
        return rec, "rejected"
    if "agreement" in answer:
        rec = answer["agreement"]
        ms.approve_agreement(store, rec, expected_text=answer["expected_text"], by=said)
        return rec, "agreed"
    rec = answer["glossary"]
    ms.agree_term(store, rec, expected_version=answer["expected_version"], by=said)
    return rec, "agreed"


def apply(store, context, topic, payload, agent):
    """Write records, links, answers and deliveries in file order; the
    `written` parts."""
    if not any(payload.get(k) for k in KEYS):
        return {}
    need_agent(agent, "records, links, answers and deliveries")
    refs = _Refs()
    records = []
    for n, item in enumerate(payload.get("records", [])):
        ((kind, body),) = ((k, v) for k, v in item.items() if k != "key")
        made = _record(store, context, topic, kind, body, agent, refs, f"records[{n}]")
        rec, extra = made if isinstance(made, tuple) else (made, {})
        entry = {"kind": kind, "id": rec, **extra}
        if "key" in item:
            refs.names[item["key"]] = rec
            entry["key"] = item["key"]
        records.append(entry)
    links = []
    for n, link in enumerate(payload.get("links", [])):
        if isinstance(link, list):
            src, rel, dst, note = (*link, "")
        else:
            src, rel, dst, note = (
                link["src"],
                link["rel"],
                link["dst"],
                link.get("note", ""),
            )
        src = refs.one(src, f"links[{n}].src")
        dst = refs.one(dst, f"links[{n}].dst")
        add_context_link(store, context, src, rel, dst, by=agent, note=note or "")
        links.append([src, rel, dst])
    answers = []
    for n, answer in enumerate(payload.get("answers", [])):
        target, outcome = _answer(store, answer, agent, refs, f"answers[{n}]")
        answers.append(
            {"target": target, "outcome": outcome, "wordsId": _last_words(store)}
        )
    delivered = []
    for n, item in enumerate(payload.get("deliver", [])):
        where = f"deliver[{n}]"
        if item.get("ack") is True:
            result = ms.deliver_batch(
                store,
                item["batch"],
                by=agent,
                ack=True,
                note=item["note"],
                topic=topic,
            )
        elif "records" in item:
            result = ms.deliver_batch(
                store,
                item["batch"],
                by=agent,
                records=refs.many(item["records"], f"{where}.records"),
                note=item["note"],
                topic=topic,
            )
        else:
            result = ms.deliver_batch(
                store,
                item["batch"],
                by=agent,
                doc=item["doc"],
                version=item["version"],
                note=item.get("note", ""),
                topic=topic,
            )
        delivered.append(result["batch"])
    written = {}
    for key, value in (
        ("records", records),
        ("links", links),
        ("answers", answers),
        ("deliver", delivered),
    ):
        if key in payload:
            written["delivered" if key == "deliver" else key] = value
    return written


def close_round(store, topic, round_options, agent):
    """round.close on the user's words: `user_words` + `close_words`."""
    _typed("round", round_options, {"note": TEXT})
    said = words(round_options, agent, "round.close")
    return ms.close_round(store, topic, by=said, note=round_options.get("note", ""))


def propose_term(store, entry, agent):
    """A glossary entry in the user's words: a project-level term, agreed."""
    if entry.get("level", "project") != "project":
        raise _bad(
            "a term in the user's words is project-level",
            "leave level out, or level: project",
        )
    for field in ("basis", "model"):
        if field in entry:
            raise _bad(
                f"glossary: {field} does not go with quote or choice",
                "the term rests on the user's words given here",
            )
    _typed("glossary", entry, {"term": TEXT, "definition": TEXT, "level": TEXT})
    aliases = entry.get("aliases")
    if aliases is not None and not (
        isinstance(aliases, list) and all(isinstance(a, str) for a in aliases)
    ):
        raise _bad(
            "glossary: aliases is a list of text, each alias a string",
            "give aliases as a list of text",
        )
    said = words(entry, agent, "glossary")
    return ms.propose_term(
        store,
        term=entry.get("term"),
        definition=entry.get("definition"),
        aliases=entry.get("aliases") or (),
        by=said,
    )

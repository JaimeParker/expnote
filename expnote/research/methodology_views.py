"""Shared methodology read views for the Web UI and the CLI.

The card builders, the user queue, the records raised in a topic, the
section-anchored records citing a document and the user-requested plans
live here so `discuss_web` (the pages) and `methodology_cli`/`discuss_cli`
(the commands) send exactly the same shapes. The plain row views stay in
`methodology_cli` (`decision_view`, `question_view`, ...); this module
imports them lazily through `_views`.
"""

from __future__ import annotations

from urllib.parse import quote

from expnote.research import agent_products, doc_kinds
from expnote.research.annotation_store import awaiting_agents
from expnote.research.carriers import SqliteCarrier
from expnote.research.doc_ids import is_doc_number
from expnote.research.doc_kinds import (  # noqa: F401
    DISCUSSION_DOC_KINDS,
    OVERVIEW_DOC_KINDS,
)
from expnote.research.errors import ResearchError
from expnote.research.render import locate_anchor


def _is_exec_plan(store, context, doc):
    """True for the row of an exec-plan, which shares the `plan` kind: only the
    `type` in the frontmatter of its text tells the two apart."""
    from expnote.research.frontmatter import (
        FrontmatterError,
        load_frontmatter,
        split_frontmatter,
    )
    from expnote.research.storage_paths import file_path

    if doc.get("doc_kind") != "plan":
        return False
    try:
        if doc.get("carrier") == "sqlite":
            raw = SqliteCarrier(store).read(doc["doc_id"])
        else:
            raw = file_path(context.resolved, doc["file_key"]).read_bytes()
        head = split_frontmatter((raw or b"").decode("utf-8-sig"))[0]
        return bool(head) and load_frontmatter(head)[0].get("type") == "exec-plan"
    except (OSError, UnicodeError, ResearchError, FrontmatterError):
        return False


def stored_page_target(store, context, doc, *, version=None, ann=None):
    """`doc_page_target` of a stored row, on the page its note really has."""
    return doc_page_target(
        doc,
        project_id=getattr(getattr(context, "entry", None), "id", None),
        version=version,
        ann=ann,
        exec_plan=_is_exec_plan(store, context, doc),
    )


def doc_page_target(
    doc, *, project_id=None, version=None, ann=None, exec_plan=False
):
    """Where a document's page is, by kind: the methodology doc page for a
    discussion doc, the plan/evidence/note page for an Overview doc. An
    exec-plan (`exec_plan`) is stored as a `plan` but has only a note page.

    Returns {kind, docKind, docId, ident, path, href, versionSeq, ann};
    `path` is the in-app route (the Web UI hash router's, e.g. `plan/<id>`,
    not the API's `plans/<id>`); `href` is the full hash URL when
    `project_id` is given, else the route path. `ann` is an address (or
    legacy id) to open it on."""
    from pathlib import Path

    kind = doc.get("doc_kind") if isinstance(doc, dict) else None
    doc_id = doc.get("doc_id") if isinstance(doc, dict) else None
    stem = Path(str(doc.get("file_key") or "")).stem if isinstance(doc, dict) else ""
    paged = "result" if exec_plan else kind  # the kind whose page it reads on
    prefix = doc_kinds.route_prefix(paged)
    page_kind = doc_kinds.page_kind(paged)
    if kind in DISCUSSION_DOC_KINDS:
        ident, path = doc_id, f"{prefix}/{doc_id}"
    elif prefix is None:
        page_kind, ident, path = kind, doc_id, str(doc_id)
    else:
        if paged == "plan":
            ident = doc.get("note_uid") or doc.get("slug") or stem
        else:
            ident = doc.get("slug") or stem
            if (
                kind == "evidence"
                and doc.get("carrier") == "sqlite"
                and not is_doc_number(doc_id)
            ):
                ident = doc_id  # stored under its plan-owned id
        path = f"{prefix}/{quote(str(ident), safe='')}"
    query = []
    if version is not None:
        query.append(f"v={version}")
    if ann:
        query.append(f"ann={quote(str(ann), safe='')}")
    suffix = ("?" + "&".join(query)) if query else ""
    href = (
        f"#/p/{quote(str(project_id), safe='')}/{path}{suffix}"
        if project_id
        else f"{path}{suffix}"
    )
    return {
        "kind": page_kind,
        "docKind": kind,
        "docId": doc_id,
        "ident": ident,
        "path": path,
        "href": href,
        "versionSeq": version,
        "ann": ann,
    }


def _views():
    from expnote.research import methodology_cli as mc

    return mc


def _ids(store, sql, *params):
    return [r[0] for r in store.conn.execute(sql, params)]


def _has_table(store, name):
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _tables(store):
    return {
        r[0] for r in store.conn.execute("SELECT name FROM sqlite_master")
    }


def ruling_card(store, rec_id):
    """A Ruling as `ruling list` shows it, with its label in the set (a1, b2:
    the set's letter and the ordinal), `draft` (a new Ruling not yet in
    force) and, on a pending text, `merges` (the Rulings approving it
    retires) and `mergedInto` (the Ruling whose pending merge proposed this
    retire text, which is settled with that merge and has no buttons of its
    own; None otherwise)."""
    from expnote.research import methodology_store as ms

    view = _views().ruling_view(store, rec_id)
    letter = "abcd"[ms.RULING_SETS.index(view["set"])]
    if view["pending"] is not None:
        view["pending"]["merges"] = ms.merges(store, rec_id)
        view["pending"]["mergedInto"] = ms.merged_into(store, rec_id)
    return {
        **view,
        "label": f"{letter}{view['ordinal']}",
        "draft": view["state"] == "proposed",
    }


def decision_shown(store, rec_id):
    """What a Decision card shows and the page sends back: {version, status,
    question, chosen (the label or None), options [{label, text}],
    willSupersede}."""
    from expnote.research import methodology_store as ms

    d = ms.decision(store, rec_id)
    return {
        "version": d["version"],
        "status": d["status"],
        "question": d["question"],
        "chosen": d["chosen_label"],
        "options": [{"label": o["label"], "text": o["text"]} for o in d["options"]],
        "willSupersede": ms.will_supersede(store, rec_id)
        if d["status"] in ("open", "review")
        else [],
    }


def _answer_words(store, rec_id, status):
    """The user's words behind a Decision's current choice (a list of at
    most one, as `methodology show` lists words): none while it is not
    decided or when an agent decided it."""
    from expnote.research import methodology_store as ms

    if status not in ("decided", "review"):
        return []
    answer = ms.choice_answer(ms.decision(store, rec_id))
    if answer is None:
        return []
    return _views()._words(store, [answer["words_id"]])


def _topic_of(store, rec_id):
    """The topic a record was raised in: its first `raised-in` link to a
    topic, or to a document or annotation of one; None otherwise."""
    mc = _views()
    for dst in mc._linked(store, rec_id, "raised-in"):
        kind = mc._kind(store, dst)
        if kind == "topic":
            return dst
        table, column = {
            "document": ("discussion_docs", "doc_id"),
            "annotation": ("annotations", "id"),
        }.get(kind, (None, None))
        if table:
            row = store.conn.execute(
                f"SELECT topic_id FROM {table} WHERE {column}=?", (dst,)
            ).fetchone()
            if row and row[0]:
                return row[0]
    return None


def decision_card(store, context, rec_id):
    """A Decision as `methodology decisions` shows it, with `willSupersede`
    (the Decisions the user decided that answering it takes out of force),
    the user's `words` behind its choice, its `sources`, the `findings` for
    and against it, the `plans` that test it, `raisedIn`, `dependsOn`,
    `supersedes` (as `trace` gives them) and the `topic` it was raised in."""
    mc = _views()
    view = mc.decision_view(store, rec_id)
    trace = mc.trace_data(store, context, rec_id)
    view.update(
        willSupersede=decision_shown(store, rec_id)["willSupersede"],
        words=_answer_words(store, rec_id, view["status"]),
        sources=trace["decision"]["sources"],
        findings=[
            {**f, "raisedIn": mc._linked(store, f["id"], "raised-in")}
            for f in trace["findings"]
        ],
        plans=trace["plans"],
        raisedIn=trace["raisedIn"],
        dependsOn=trace["dependsOn"],
        supersedes=trace["supersedes"],
        topic=_topic_of(store, rec_id),
    )
    return view


def _findings_on(store, rec_id, project):
    from expnote.research import methodology_store as ms

    mc = _views()
    out = []
    for row in ms.links(store, rec_id)["in"]:
        if row["rel"] in ("supports", "contradicts") and (
            mc._kind(store, row["src"]) == "finding"
        ):
            out.append({**finding_item(store, row["src"], project), "rel": row["rel"]})
    return out


def finding_item(store, rec_id, project):
    """A Finding as `methodology show` shows it, with `raisedIn` (the ids
    its `raised-in` links point at)."""
    mc = _views()
    return {
        **mc.finding_view(store, rec_id, project),
        "raisedIn": mc._linked(store, rec_id, "raised-in"),
    }


def question_card(store, rec_id, project):
    """A Question as the methodology page shows it, with the Findings for and
    against it and its `sources`."""
    from expnote.research import methodology_store as ms

    mc = _views()
    view = mc.question_view(store, rec_id)
    view["findings"] = _findings_on(store, rec_id, project)
    view["sources"] = [mc.source_view(s, project) for s in ms.sources(store, rec_id)]
    return view


def risk_item(store, rec_id, project):
    """A Risk as `methodology risks` shows it, with `raisedIn` and its
    `sources`."""
    from expnote.research import methodology_store as ms

    mc = _views()
    return {
        **mc.risk_view(store, rec_id),
        "raisedIn": mc._linked(store, rec_id, "raised-in"),
        "sources": [mc.source_view(s, project) for s in ms.sources(store, rec_id)],
    }


def agreement_item(store, row):
    """{id, text, status, proposedBy, inForce, note, replaces, createdAt,
    updatedAt, words}: `words`, the user's words that agreed or retired it."""
    mc = _views()
    return {**mc.agreement_view(row), "words": mc._words(store, [row["words_id"]])}


def document_records(store, context, doc_id, seq, text):
    """The methodology Decisions and Questions that cite document `doc_id`
    through a live document source, for the version `seq` of it the page shows.

    A source counts when the viewed version is the cited version or a later
    one. Per record: its card as the methodology page sends it (`record`), the
    source it is placed by (`ref`, `anchor`, `citedVersion`), `index` (the
    position of the anchored heading among the headings of the shown text, or
    None) and `found` (whether the shown text holds the anchor). Open and
    under-review Decisions and open Questions are live cards; decided
    Decisions and answered Questions are shown as one line.
    """
    from expnote.research import methodology_store as ms

    mc = _views()
    project = context.entry.id
    best = {}
    for row in store.conn.execute(
        "SELECT * FROM source_refs WHERE kind='document' AND target=? "
        "AND removed_at IS NULL AND version_seq<=? ORDER BY ref_id",
        (doc_id, seq),
    ):
        # An anchored source places the record; the first of them wins.
        held = best.get(row["rec_id"])
        if held is None or (not held["anchor"] and row["anchor"]):
            best[row["rec_id"]] = row
    out = []
    for rec_id in sorted(best):
        kind = mc._kind(store, rec_id)
        if kind == "decision":
            status = ms.decision(store, rec_id)["status"]
            if status not in ("open", "review", "decided"):
                continue
            record = decision_card(store, context, rec_id)
        elif kind == "question":
            status = ms.question_row(store, rec_id)["status"]
            if status not in ("open", "answered"):
                continue
            record = question_card(store, rec_id, project)
        else:
            continue
        ref = best[rec_id]
        where = (
            locate_anchor(text, ref["anchor"])
            if ref["anchor"]
            else {"found": False, "index": None}
        )
        out.append(
            {
                "kind": kind,
                "id": rec_id,
                "status": status,
                "ref": ref["ref_id"],
                "anchor": ref["anchor"],
                "citedVersion": ref["version_seq"],
                "index": where["index"],
                "found": where["found"],
                "section": _section_of(ref["anchor"]),
                "record": record,
            }
        )
    return out


def _section_of(anchor):
    """The section text of a source anchor: the anchor without its leading
    section sign, or None when the source is not anchored."""
    if not anchor:
        return None
    return anchor[1:] if anchor.startswith("\u00a7") else anchor


def document_placements(store, context, doc_id):
    """Where each record citing `doc_id` is placed: {rec_id: {ref, anchor,
    citedVersion, section, found, index}} from the live document sources
    (the first anchored source per record wins, as in `document_records`).
    `found`/`index` are read against the cited version's text."""
    if "source_refs" not in _tables(store):
        return {}
    best = {}
    for row in store.conn.execute(
        "SELECT * FROM source_refs WHERE kind='document' AND target=? "
        "AND removed_at IS NULL ORDER BY ref_id",
        (doc_id,),
    ):
        held = best.get(row["rec_id"])
        if held is None or (not held["anchor"] and row["anchor"]):
            best[row["rec_id"]] = row
    texts = {}
    out = {}
    for rec_id in sorted(best):
        ref = best[rec_id]
        anchor = ref["anchor"]
        where = {"found": False, "index": None}
        if anchor:
            seq = ref["version_seq"]
            if seq not in texts:
                texts[seq] = _doc_version_text(store, context, doc_id, seq)
            if texts[seq] is not None:
                where = locate_anchor(texts[seq], anchor)
        out[rec_id] = {
            "ref": ref["ref_id"],
            "anchor": anchor,
            "citedVersion": ref["version_seq"],
            "section": _section_of(anchor),
            "found": where["found"],
            "index": where["index"],
        }
    return out


def _doc_version_text(store, context, doc_id, seq):
    from expnote.research import discussions

    if not _has_table(store, "doc_versions"):
        return None
    from expnote.research.annotation_store import effective_sha

    sha = effective_sha(store.conn, doc_id, seq)  # the text of the version now
    if sha is None:
        return None
    try:
        return discussions.doc_text(store, sha, context.entry.id)
    except Exception:  # noqa: BLE001 - a missing text reads as not found
        return None


def raised_in_topic(store, context, topic):
    """The records raised in a topic (6.3): those whose live `raised-in`
    link points at the topic or at a document or annotation of it, by kind,
    in id order. `rulingTexts`: the texts of Rulings raised there and the
    texts proposed there (`proposed_in` the topic or one of its documents),
    each {ruling, label, title, state, textId, action, body, reason, status,
    proposedIn, proposedBy, decidedAt, mergedInto} (`mergedInto` as on the
    Ruling's card for its pending text, None for any other text);
    `decisions`: as `methodology decisions` shows them, with `raisedIn`;
    `questions`, `risks`, `findings`: as on the methodology page."""
    mc = _views()
    project = context.entry.id
    out = {k: [] for k in ("rulingTexts", "decisions", "questions", "risks",
                           "findings")}  # fmt: skip
    if not _has_table(store, "links"):
        return out
    raised_sql = (
        "SELECT DISTINCT src FROM links WHERE rel='raised-in' "
        "AND removed_at IS NULL AND (dst=? OR dst IN "
        "(SELECT doc_id FROM discussion_docs WHERE topic_id=? "
        "AND doc_kind IN ('document','summary','report','note')) OR dst IN "
        "(SELECT id FROM annotations WHERE topic_id=?))"
    )
    raised = _ids(store, raised_sql + " ORDER BY src", topic, topic, topic)
    kinds = {rec_id: mc._kind(store, rec_id) for rec_id in raised}
    texts = _ids(
        store,
        "SELECT text_id FROM ruling_texts WHERE proposed_in=? OR proposed_in IN "
        "(SELECT doc_id FROM discussion_docs WHERE topic_id=? "
        "AND doc_kind IN ('document','summary','report','note')) "
        f"OR rec_id IN ({raised_sql}) ORDER BY text_id",
        topic,
        topic,
        topic,
        topic,
        topic,
    )
    for text_id in texts:
        text = dict(
            store.conn.execute(
                "SELECT * FROM ruling_texts WHERE text_id=?", (text_id,)
            ).fetchone()
        )
        card = ruling_card(store, text["rec_id"])
        pending = card["pending"]
        out["rulingTexts"].append(
            {
                "ruling": card["id"],
                "label": card["label"],
                "title": card["title"],
                "state": card["state"],
                "textId": text_id,
                "action": text["action"],
                "body": text["body"],
                "reason": text["reason"],
                "status": text["status"],
                "proposedIn": text["proposed_in"],
                "proposedBy": text["proposed_by"],
                "decidedAt": text["decided_at"],
                "mergedInto": pending["mergedInto"]
                if pending is not None and pending["textId"] == text_id
                else None,
            }
        )
    for rec_id in raised:
        kind = kinds[rec_id]
        if kind == "decision":
            out["decisions"].append(
                {
                    **mc.decision_view(store, rec_id),
                    "raisedIn": mc._linked(store, rec_id, "raised-in"),
                }
            )
        elif kind == "question":
            out["questions"].append(mc.question_view(store, rec_id))
        elif kind == "risk":
            out["risks"].append(risk_item(store, rec_id, project))
        elif kind == "finding":
            out["findings"].append(finding_item(store, rec_id, project))
    return out


def _waiting_blueprint(store):
    """The waiting Blueprint proposal row, or None (also None on a store
    before the Blueprint tables)."""
    if not _has_table(store, "blueprint_versions"):
        return None
    return store.conn.execute(
        "SELECT * FROM blueprint_versions WHERE status='proposed' "
        "ORDER BY version_id LIMIT 1"
    ).fetchone()


def queue_items(store):
    """The user's queue (6.4), exactly four classes: a waiting Blueprint
    proposal (`blueprint-proposal`), a Ruling's pending text (`ruling-text`),
    an open Decision (`decision-open`) and a Decision the user decided that
    is under review (`decision-review`). The retire texts of a pending merge
    are not items of their own: the merging Ruling's text stands for the
    whole merge (one merge, one item)."""
    from expnote.research import methodology_store as ms

    items = []
    proposal = _waiting_blueprint(store)
    if proposal is not None:
        reason = proposal["reason"] or ""
        revision = proposal["seq"]
        items.append(
            {
                "queueKind": "blueprint-proposal",
                "id": "blueprint",
                "title": reason or f"Blueprint revision {revision}",
                "revision": revision,
                "versionId": proposal["version_id"],
                "proposedBy": proposal["author"] or "",
                "reason": reason,
            }
        )
    for key in ms.RULING_SETS:
        for rec_id in _ids(
            store,
            "SELECT r.rec_id FROM rulings r JOIN ruling_texts t ON t.rec_id=r.rec_id "
            "WHERE r.set_key=? AND t.status='proposed' ORDER BY r.ordinal, r.rec_id",
            key,
        ):
            card = ruling_card(store, rec_id)
            if card["pending"]["mergedInto"] is not None:
                continue
            items.append(
                {
                    "queueKind": "ruling-text",
                    "id": rec_id,
                    "title": card["title"],
                    "label": card["label"],
                    "textId": card["pending"]["textId"],
                    "action": card["pending"]["action"],
                }
            )
    for kind, where in (
        ("decision-open", "status='open'"),
        ("decision-review", "status='review' AND decided_by='user'"),
    ):
        for rec_id, title in store.conn.execute(
            f"SELECT rec_id, title FROM method_decisions WHERE {where} ORDER BY rec_id"
        ):
            items.append({"queueKind": kind, "id": rec_id, "title": title})
    return items


EMPTY_QUEUE = {
    "count": 0,
    "blueprintProposals": 0,
    "rulingTexts": 0,
    "openDecisions": 0,
    "reviewDecisions": 0,
}


def queue_counts(store):
    """{count, blueprintProposals, rulingTexts, openDecisions,
    reviewDecisions} of `queue_items`."""
    items = queue_items(store)
    by = {
        k: 0
        for k in (
            "blueprint-proposal",
            "ruling-text",
            "decision-open",
            "decision-review",
        )
    }
    for item in items:
        by[item["queueKind"]] += 1
    return {
        "count": len(items),
        "blueprintProposals": by["blueprint-proposal"],
        "rulingTexts": by["ruling-text"],
        "openDecisions": by["decision-open"],
        "reviewDecisions": by["decision-review"],
    }


def requested_plans(store):
    """The plans the user asked for that no record yet tests or produced.

    A plan with a `plan_links` row of origin `user-request`, not exempt, and
    no live `tests` or `produced` link of its own is no node of the map and
    sits on no other list. Each entry is `{id, title, words, prediction,
    predictionBy, recordedBy, recordedAt}`: `words`, the user's request as
    stored; `prediction`, when there is one, the agent's, as recorded by
    `predictionBy`. Read-only."""
    tables = _tables(store)
    if not {"plan_links", "plan_exemptions", "links", "records"} <= tables:
        return []
    mc = _views()
    out = []
    for row in store.conn.execute(
        "SELECT p.plan_id, p.prediction, p.words_id, p.recorded_by, p.recorded_at, "
        "r.title FROM plan_links p LEFT JOIN records r ON r.rec_id=p.plan_id "
        "WHERE p.origin='user-request' "
        "AND p.plan_id NOT IN (SELECT note_id FROM plan_exemptions) "
        "AND NOT EXISTS (SELECT 1 FROM links l WHERE l.src=p.plan_id "
        "AND l.rel IN ('tests','produced') AND l.removed_at IS NULL) "
        "ORDER BY p.plan_id"
    ).fetchall():
        prediction = (row["prediction"] or "").strip()
        out.append(
            {
                "id": row["plan_id"],
                "title": row["title"] or row["plan_id"],
                "words": mc._words(store, [row["words_id"]]),
                "prediction": prediction or None,
                "predictionBy": row["recorded_by"] if prediction else None,
                "recordedBy": row["recorded_by"],
                "recordedAt": row["recorded_at"],
            }
        )
    return out


def pending_batches(store):
    """The published annotation batches still pending: each `batch_view`
    whose state is `open` (waiting for the agent) or `uninstructed`
    (waiting for the user's instruction). Empty when the store has no
    batch tables."""
    from expnote.research import methodology_store as ms

    if not {"review_batches", "batch_instructions"} <= _tables(store):
        return []
    out = []
    for row in store.conn.execute(
        "SELECT batch_id FROM review_batches WHERE status='published' "
        "ORDER BY published_at, batch_id"
    ):
        try:
            view = ms.batch_view(store, row[0])
        except Exception:  # noqa: BLE001 - a broken batch is not pending
            continue
        if view["state"] in ("open", "uninstructed"):
            out.append(view)
    return out


# ---- asks: a question the user asked while reading ---------------------------------


def asks_supported(store):
    """Whether the store has the v17 `ask` column (a read-only snapshot of an
    older store does not)."""
    return "ask" in _columns(store, "annotations") if _has_table(
        store, "annotations"
    ) else False


def _columns(store, table):
    return {r[1] for r in store.conn.execute(f"PRAGMA table_info({table})")}


def _ask_lines(anchor):
    """The lines an annotation's stored source covers, or None."""
    source = anchor.get("source") if isinstance(anchor, dict) else None
    if not isinstance(source, dict):
        return None
    start = source.get("lineStart")
    return None if start is None else [start, source.get("lineEnd", start)]


def _ask_section(anchor):
    """The most specific heading of the annotation's section path, or None (a
    row stored before anchors were checked may hold any value there)."""
    path = anchor.get("sectionPath") if isinstance(anchor, dict) else None
    return str(path[-1]) if isinstance(path, list) and path else None


def ask_payload(row, replies, *, full=False, store=None):
    """One ask: an annotation the user published at once with a question.

    The slim shape is what `inbox` (and `methodology doc show --annotations`)
    give an agent: an address, where it sits, what the user quoted and asked,
    and the thread so far. `full` adds the stored row's own fields."""
    import json

    from expnote.research.discussions import annotation_address_fields

    try:
        anchor = json.loads(row.get("anchor_json") or "{}")
    except (TypeError, ValueError):
        anchor = {}
    if not isinstance(anchor, dict):
        anchor = {}
    out = {
        "addr": annotation_address_fields(row)["address"],
        "doc": row.get("doc_id"),
        "version": row.get("version_seq"),
        "section": _ask_section(anchor),
        "lines": _ask_lines(anchor),
        "quote": anchor.get("exact"),
        "body": row.get("body"),
        "replies": [
            {
                "by": r["author_type"],
                "at": r["created_at"],
                "body": r["body"],
                "author": agent_products.author_object(r),
            }
            for r in replies
        ],
        "author": agent_products.author_object(row),
        "awaitingAgents": awaiting_agents(row, replies),
    }
    from expnote.research import annotation_outcomes

    outcomes = (
        annotation_outcomes.outcomes_by_annotation(store, [row.get("id")])[
            row.get("id")
        ]
        if store is not None
        else []
    )
    explicit = row.get("intent") in annotation_outcomes.INTENTS
    if full:
        out.update(
            {
                "id": row.get("id"),
                "status": row.get("status"),
                "category": row.get("category") or "read",
                "intent": annotation_outcomes.intent_of(row),
                "outcomes": outcomes,
                "anchor": anchor,
                "replies": [agent_products.with_author(r) for r in replies],
            }
        )
    elif explicit or outcomes:
        # The slim shape stays as it was for a plain ask; an intent or a
        # recorded outcome is new information an agent must see.
        out["intent"] = annotation_outcomes.intent_of(row)
        out["outcomes"] = outcomes
    return out


def _archived_ids(store):
    """The ids `archive_marks` holds (empty for a store before the archive)."""
    if not _has_table(store, "archive_marks"):
        return set()
    return {r[0] for r in store.conn.execute("SELECT rec_id FROM archive_marks")}


def open_asks(store, *, doc_id=None, product=None):
    """The asks that still wait for the agent, oldest first.

    An ask is the user's question published at once (`ask: 1`): it waits while
    `annotation_awaiting` says the agent owes it (the user's question, or the
    user's reply after the agent's answer), and leaves as soon as the agent
    replies -- until the user replies again, which puts it back."""
    from expnote.research.annotation_store import annotation_awaiting

    if not asks_supported(store):
        return []
    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM annotations WHERE ask=1 AND visibility='published' "
            "AND doc_id IS NOT NULL"
            + ("" if doc_id is None else " AND doc_id=?")
            + " ORDER BY number",
            () if doc_id is None else (doc_id,),
        )
    ]
    archived = _archived_ids(store)
    out = []
    for row in rows:
        if row["id"] in archived:
            continue
        replies = _replies_of(store, row["id"])
        if product:
            if not agent_products.awaits(product, awaiting_agents(row, replies)):
                continue
        elif annotation_awaiting(row, replies) != "agent":
            continue
        out.append((row, replies))
    return out


# ---- one-command annotated document retrieval ------------------------------------


def _version_meta(row):
    """One `doc_versions` row as clean version metadata: `sha256` is the text
    of the version now (its latest amendment's), `originalSha256` the text it
    was recorded with, `amendRev` how many times it was fixed in place."""
    return {
        "versionSeq": row.get("version_seq"),
        "sha256": row.get("sha256"),
        "originalSha256": row.get("original_sha256", row.get("sha256")),
        "amendRev": int(row.get("amendRev") or 0),
        "amends": row.get("amends") or [],
        "parentSha256": row.get("parent_sha256"),
        "createdAt": row.get("created_at"),
        "authorType": row.get("author_type"),
        "authorModel": row.get("author_model"),
        "dispatcher": row.get("dispatcher"),
        "authorRole": row.get("author_role"),
        "source": row.get("source"),
        "roundNo": row.get("round_no"),
        "changeNote": row.get("change_note"),
        "canonical": bool(row.get("canonical", 1)),
        "annotationCount": row.get(
            "annotation_count", row.get("annotationCount", 0)
        ),
    }


def _replies_of(store, ann_id):
    """An annotation's reply thread, oldest first, as plain row dicts."""
    if "annotation_replies" not in _tables(store):
        return []
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM annotation_replies WHERE annotation_id=? "
            "ORDER BY created_at, reply_id",
            (ann_id,),
        )
    ]


def _annotation_payload(store, context, row, doc, text_for, outcomes):
    """One annotation as a clean, parsed payload: the stored anchor JSON is
    parsed and its location resolved in the text of the version it cites,
    so a reader never has to parse `anchor_json` (or any JSON string) by
    hand. `replies` is the ordered reply thread."""
    import json

    from expnote.research import discussions

    try:
        raw_anchor = json.loads(row.get("anchor_json") or "{}")
    except (TypeError, ValueError):
        raw_anchor = {}
    if not isinstance(raw_anchor, dict):
        raw_anchor = {}
    from expnote.research.annotation_store import amend_rev, anchor_sha, effective_sha

    stored = raw_anchor.get("source")
    if not isinstance(stored, dict):
        stored = None
    # The revision of its version the anchor was made on, and the one the
    # version has now (schema v30): an amended version's annotation is shown
    # where its passage is now, found through the diff of the two texts.
    anchor_rev = int(row.get("anchor_rev") or 0)
    head_rev = (
        amend_rev(store.conn, row["doc_id"], row.get("version_seq"))
        if row.get("doc_id")
        else 0
    )
    project = getattr(getattr(context, "entry", None), "id", None)
    made_on = (
        text_for(row)
        if anchor_rev == head_rev == 0
        else discussions.doc_text(store, anchor_sha(store.conn, row), project)
    )
    if stored is not None and stored.get("lineStart") is not None:
        located = dict(stored)
    else:
        located = discussions.source_locate(
            made_on,
            {**raw_anchor, "path": doc["file_key"]},
        )
    source = {
        "lineStart": located.get("lineStart"),
        "lineEnd": located.get("lineEnd"),
        "match": located.get("match"),
        "versionSeq": row.get("version_seq"),
        "sha256": row.get("version_sha256") or located.get("sha256"),
        "path": located.get("path") or doc["file_key"],
    }
    if located.get("excerpt") is not None:
        source["excerpt"] = located["excerpt"]
    for key in ("startOffset", "endOffset", "start", "end"):
        if located.get(key) is not None:
            source[key] = located[key]
    followed = {}
    if anchor_rev < head_rev:
        from expnote.research.reanchor import passage_now

        now_sha = effective_sha(store.conn, row["doc_id"], row["version_seq"])
        now, flags = passage_now(
            made_on,
            discussions.doc_text(store, now_sha, project),
            raw_anchor,
            located,
            source,
        )
        followed = {"sourceAtAnchor": {**source, "rev": anchor_rev}, **flags}
        source = {**now, "rev": head_rev, "textSha256": now_sha}
    anchor = {k: v for k, v in raw_anchor.items() if k != "source"}
    anchor.setdefault("exact", None)
    anchor.setdefault("sectionPath", [])
    anchor.setdefault("blockIndex", None)
    anchor["source"] = source
    if "sourceAtAnchor" in followed:
        anchor["sourceAtAnchor"] = followed.pop("sourceAtAnchor")
    from expnote.research import annotation_address
    from expnote.research.discussions import annotation_address_fields

    context_scope = (
        annotation_address.scope_for_doc(doc["doc_id"])
        if row.get("doc_id") == doc.get("doc_id")
        else None
    )
    fields = annotation_address_fields(row, context_scope=context_scope)
    from expnote.research import annotation_outcomes
    from expnote.research.methodology_store import annotation_category

    return {
        "id": row.get("id"),
        "docId": row.get("doc_id"),
        "versionSeq": row.get("version_seq"),
        "status": row.get("status"),
        "visibility": row.get("visibility"),
        "batchId": row.get("batch_id"),
        "category": annotation_category(row),
        "intent": None
        if annotation_category(row) == "note"
        else annotation_outcomes.intent_of(row),
        "outcomes": outcomes[row["id"]],
        "ask": bool(row.get("ask")),
        "author": agent_products.author_object(row),
        "authorType": row.get("author_type"),
        "authorId": row.get("author_id"),
        "authorModel": row.get("author_model"),
        "body": row.get("body"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
        "anchorRev": anchor_rev,
        "amendRev": head_rev,
        **followed,
        "anchor": anchor,
        "replies": [
            agent_products.with_author(r) for r in _replies_of(store, row.get("id"))
        ],
        "awaitingAgents": awaiting_agents(row, _replies_of(store, row.get("id"))),
        **fields,
        "docKind": doc.get("doc_kind"),
        "pageTarget": stored_page_target(
            store,
            context,
            doc,
            version=row.get("version_seq"),
            ann=fields.get("address"),
        ),
    }


def annotated_document(store, context, doc_id, *, version=None, lines=None,
                       all_versions=False):  # fmt: skip
    """One store snapshot of a document with its annotations: the plain
    `show_document` fields (`doc_id`, `file_key`, `versionSeq`, `sha256`,
    the 1-based numbered `text` slice), the raw `markdown`, `topicId`, the
    `versions` metadata, the published `annotations` (on the selected
    version, or on every version with `all_versions`), the older open ones
    in `carriedOpen`, metadata-only `pendingDrafts` (never a draft body),
    the complete `batches` view of every parent batch referenced, and the
    section-anchored `records` citing this version."""
    from expnote.research import discussions
    from expnote.research import methodology_store as ms

    base = discussions.show_document(
        store, context, doc_id, version=version, lines=lines
    )
    doc = store.get("discussion_docs", doc_id)
    doc_id = doc["doc_id"]
    seq = base["versionSeq"]
    project = context.entry.id
    raw_text = discussions.doc_text(store, base["sha256"], project)
    texts = {seq: raw_text}

    def text_for(row):
        wanted = row.get("version_seq")
        if wanted not in texts:
            texts[wanted] = discussions.doc_text(
                store, row.get("version_sha256"), project
            )
        return texts[wanted]

    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM annotations WHERE doc_id=? ORDER BY version_seq, number",
            (doc_id,),
        )
    ]
    published = [r for r in rows if r.get("visibility") == "published"]
    # An ask is the user's question, answered on its own: it is listed apart
    # and never among the annotations, the carried ones or a batch.
    asked = [r for r in published if r.get("ask")]
    published = [r for r in published if not r.get("ask")]
    selected = [
        r for r in published if all_versions or r.get("version_seq") == seq
    ]
    carried = [
        r
        for r in published
        if (r.get("version_seq") or 0) < seq
        and r.get("status") in ("open", "needs_research")
        and r.get("confirmation") != "corrected"
    ]
    from expnote.research import annotation_outcomes

    outcomes = annotation_outcomes.outcomes_by_annotation(
        store, [r["id"] for r in selected + carried]
    )
    annotations = [
        _annotation_payload(store, context, r, doc, text_for, outcomes)
        for r in selected
    ]
    carried_open = [
        _annotation_payload(store, context, r, doc, text_for, outcomes) for r in carried
    ]
    from expnote.research import annotation_address
    from expnote.research.discussions import annotation_address_fields

    pending = [
        {
            "id": r.get("id"),
            "docId": r.get("doc_id"),
            "versionSeq": r.get("version_seq"),
            "batchId": r.get("batch_id"),
            "status": r.get("status"),
            "visibility": r.get("visibility"),
            "createdAt": r.get("created_at"),
            "updatedAt": r.get("updated_at"),
            **annotation_address_fields(
                r, context_scope=annotation_address.scope_for_doc(doc_id)
            ),
        }
        for r in rows
        if r.get("visibility") == "draft"
    ]
    batch_ids = []
    for item in [*annotations, *carried_open]:
        if item.get("batchId") and item["batchId"] not in batch_ids:
            batch_ids.append(item["batchId"])
    for item in pending:
        if item.get("batchId") and item["batchId"] not in batch_ids:
            batch_ids.append(item["batchId"])
    batches = []
    if {"review_batches", "batch_instructions"} <= _tables(store):
        for batch_id in batch_ids:
            try:
                view = ms.batch_view(store, batch_id)
            except Exception:  # noqa: BLE001 - a broken batch is not a view
                continue
            view = dict(view)
            if view.get("wordsId") is not None:
                try:
                    view["words"] = _views()._words(store, [view["wordsId"]])
                except Exception:  # noqa: BLE001 - words are additive here
                    view["words"] = []
            else:
                view.setdefault("words", [])
            batches.append(view)
    # What `doc show --annotations` lists under `asks`: every non-archived ask
    # on the shown version, whatever its status and its thread (the rewritten
    # passages are the unclear ones, answered or not). Another version's asks
    # are left out unless `--all-versions` names every version.
    archived = _archived_ids(store)
    asks = [
        ask_payload(r, _replies_of(store, r["id"]), full=True, store=store)
        for r in asked
        if r["id"] not in archived
        and (all_versions or r.get("version_seq") == seq)
    ]
    return {
        **base,
        "markdown": raw_text,
        "topicId": doc.get("topic_id"),
        "versions": [_version_meta(v) for v in discussions.versions(store, doc_id)],
        "annotations": annotations,
        "carriedOpen": carried_open,
        "asks": asks,
        "pendingDrafts": pending,
        "batches": batches,
        "records": document_records(store, context, doc_id, seq, raw_text),
        "docKind": doc.get("doc_kind"),
        "scope": {"kind": "doc", "id": doc_id},
        "addressPrefix": doc_id,
        "pageTarget": stored_page_target(store, context, doc, version=seq),
    }

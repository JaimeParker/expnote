"""Version-bound discussion HTTP handlers; GUI writes reuse CLI durability."""

import contextlib
import json
import sqlite3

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
from expnote.research.render import render_discussion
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
            while version < SCHEMA_VERSION:
                MIGRATIONS[version](mem)
                version = int(mem.meta_get("schema_version") or version + 1)
            yield mem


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
    active = [
        a
        for a in published
        if a["status"] in ("open", "needs_research", "answered")
        and a.get("confirmation") != "corrected"
    ]
    confirmed = {c["target"] for c in store.rows("user_confirmations")}

    def has_target(decision, expected):
        return any(str(t).strip("[]") == expected for t in decision.get("targets", []))

    decisions = [
        d
        for d in discussions.rulings(context, round_id, include_all=True)
        if has_target(d, f"topic:{round_id}")
    ]
    row["linked_decisions"] = sorted(
        set(row["linked_decisions"])
        | {(d.get("scope", "research"), d["number"]) for d in decisions}
    )

    def decision_target(d):
        return f"decision:{d.get('scope', 'research')}:{d['number']}"

    row.update(
        topic=topic,
        annotations=published,
        draft_count=sum(a["visibility"] == "draft" for a in items),
        awaiting_agent_count=sum(a["awaiting"] == "agent" for a in active),
        awaiting_user_count=sum(a["awaiting"] == "user" for a in active),
    )
    row["unconfirmed"] = [
        dict(a, target=a["id"])
        for a in published
        if a["origin"] == "relayed"
        and a["confirmation"] == "unconfirmed"
        and a["id"] not in confirmed
    ]
    row["unconfirmed"] += [
        dict(d, target=decision_target(d), body=d["decided"])
        for d in decisions
        if d.get("confirmed_by") == "agent-for-user"
        and d.get("status") == "confirmed"
        and decision_target(d) not in confirmed
    ]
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
            )
            and old["id"] not in seen
        ]

    for d in decisions:
        if d["status"] == "confirmed":
            row["rulings"].append(dict(d, predecessors=predecessors(d, {d["id"]})))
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
    row["map"] = discussions.map_read(store, context, round_id)
    row["map_diff"] = row["map"]["changes"]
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
                        round_payload(store, context, r["topic_id"])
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
            return _ok("discussions round", row)

    @router.get("/topics/{topic_id}/map")
    @_guarded("discussion map")
    def map_detail(project_id: str, topic_id: str, since_round: int | None = None):
        with _preview_store(project_id) as store:
            return _ok(
                "discussion map",
                discussions.map_read(
                    store, open_project(project_id), topic_id, since_round=since_round
                ),
            )

    @router.post("/topics/{topic_id}/map/{node_id}/comment")
    async def map_comment(
        project_id: str, topic_id: str, node_id: str, request: Request
    ):
        from expnote.research.errors import ResearchError
        from expnote.research.web_routes import _failure

        try:
            return await mutate(request, project_id, "map-comment", (topic_id, node_id))
        except ResearchError as error:
            return _failure("discussion map comment", error)

    @router.post("/topics/{topic_id}/map/{node_id}/rule")
    async def map_rule(project_id: str, topic_id: str, node_id: str, request: Request):
        from expnote.research.errors import ResearchError
        from expnote.research.web_routes import _failure

        try:
            return await mutate(request, project_id, "map-rule", (topic_id, node_id))
        except ResearchError as error:
            return _failure("discussion map rule", error)

    @router.get("/topics/{topic_id}/find")
    @_guarded("discussion find")
    def find(project_id: str, topic_id: str, q: str = "", versions: int = 0):
        if versions not in (0, 1):
            raise _bad_value("versions must be 0 or 1")
        with _preview_store(project_id) as store:
            store.get("discussion_topics", topic_id)
            return _ok(
                "discussion find",
                {
                    "hits": discussions.find(
                        store, open_project(project_id), topic_id, q, bool(versions)
                    )
                },
            )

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
            banner = (
                None
                if previous is None
                else {
                    "versionSeq": seq - 1,
                    "sha256": previous["sha256"],
                    "annotationCount": previous["annotation_count"],
                    "openCount": sum(
                        a["doc_id"] == doc_id
                        and a["version_seq"] < seq
                        and a["status"] in ("open", "needs_research")
                        for a in store.rows("annotations")
                    ),
                }
            )
            batches = [
                b
                for b in store.rows("review_batches")
                if b["doc_id"] == doc_id
                and b["version_seq"] == seq
                and b["status"] == "draft"
            ]
            with service.view(project_id) as view:
                rendered = render_discussion(text, view, store)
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
                    "carriedOpen": [
                        annotation(store, a)
                        for a in store.rows("annotations")
                        if a["visibility"] == "published"
                        and a["status"] in ("open", "needs_research")
                        and a.get("confirmation") != "corrected"
                        and (
                            (a["doc_id"] == doc_id and a["version_seq"] < seq)
                            or (
                                a["doc_id"] == doc_id
                                and a["origin"] == "external_edit"
                                and a["version_seq"] != seq
                                and seq == doc["current_version_seq"]
                            )
                            or any(
                                d["doc_id"] == a["doc_id"]
                                and d["topic_id"] == doc["topic_id"]
                                and d["created_at"] < doc["created_at"]
                                for d in store.rows("discussion_docs")
                            )
                        )
                    ],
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
                        status="confirmed",
                        confirmed_by="user",
                        confirmed_on=now_iso()[:10],
                    ),
                    actor="gui",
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
                return discussions.close_round(store, ident, body.get("note", ""))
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
                if state not in ("confirmed", "corrected"):
                    raise _bad_value("invalid confirmation state")
                replacement = body.get("replacement")
                if state == "corrected" and (
                    not isinstance(replacement, str) or not replacement.strip()
                ):
                    raise _bad_value("nonempty replacement required")
                if action == "confirm-all":
                    targets = [
                        a["target"]
                        for a in round_payload(store, context, ident)["unconfirmed"]
                    ]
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
                created = []
                corrected_scopes = set()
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
                        decision = next(
                            (
                                d
                                for t in store.rows("discussion_topics")
                                for d in round_payload(store, context, t["topic_id"])[
                                    "unconfirmed"
                                ]
                                if d["target"] == target
                            ),
                            None,
                        )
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
                        if ann["confirmation"] != "unconfirmed":
                            raise conflict(
                                f"relay {target} is already {ann['confirmation']}"
                            )
                        if state == "corrected":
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
                                        actor="gui",
                                    )
                        new_rev = (
                            store.next_user_rev()
                            if state == "corrected"
                            else ann["user_rev"]
                        )
                        store.conn.execute(
                            "UPDATE annotations SET confirmation=?, "
                            "user_rev=?, updated_at=? WHERE id=?",
                            (state, new_rev, now_iso(), target),
                        )
                    elif decision and state == "corrected":
                        dec_scope = decision.get("scope", "research")
                        decisions.correct_agent_ruling(
                            int(decision["number"]),
                            replacement=replacement,
                            prefix=context.profile.decision_id_prefix,
                            actor="gui",
                        )
                        corrected_scopes.add(dec_scope)
                    store.conn.execute(
                        "INSERT INTO user_confirmations(target,state,replacement,at) "
                        "VALUES(?,?,?,?) ON CONFLICT(target) DO UPDATE SET "
                        "state=excluded.state,replacement=excluded.replacement,"
                        "at=excluded.at",
                        (target, state, replacement, now_iso()),
                    )
                    store.event(
                        "confirmation",
                        target,
                        state,
                        None,
                        {"replacement": replacement},
                        actor="gui",
                    )
                return {
                    "targets": targets,
                    "state": state,
                    "annotations": created,
                    "_decision_scopes": sorted(corrected_scopes),
                }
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
        return _ok("discussion " + action, result.data, warnings=result.warnings)

    def register(path, method, action):
        async def endpoint(project_id: str, ident: str, request: Request):
            from expnote.research.errors import ResearchError
            from expnote.research.web_routes import _failure

            try:
                return await mutate(request, project_id, action, ident)
            except ResearchError as error:
                return _failure("discussion " + action, error)

        router.add_api_route(path, endpoint, methods=[method])

    @router.post("/confirmations")
    async def confirmations(project_id: str, request: Request):
        from expnote.research.errors import ResearchError
        from expnote.research.web_routes import _failure

        try:
            return await mutate(request, project_id, "confirmations", "")
        except ResearchError as error:
            return _failure("discussion confirmations", error)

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
        ("/rounds/{ident}/approve", "POST", "approve"),
    ]:
        register(path, method, action)
    return router

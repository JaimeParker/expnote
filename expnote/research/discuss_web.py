"""Version-bound discussion HTTP handlers; GUI writes reuse CLI durability."""

import json
import sqlite3

from fastapi import APIRouter, Request

from expnote.db import now_iso
from expnote.research import discussions
from expnote.research.annotation_store import AnnotationStore, conflict
from expnote.research.discuss_cli import _write
from expnote.research.registry import open_project
from expnote.research.render import render_discussion
from expnote.research.workflow import revision_text
from expnote.research.writeback import WriteContext


def annotation(store, row):
    return {
        **row,
        "anchor": json.loads(row["anchor_json"]),
        "replies": [
            r
            for r in store.rows("annotation_replies")
            if r["annotation_id"] == row["id"]
        ],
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
        a for a in published if a["status"] in ("open", "needs_research", "answered")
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
        awaiting_agent_count=sum(
            (a["replies"][-1]["author_type"] if a["replies"] else a["author_type"])
            == "user"
            for a in active
        ),
        awaiting_user_count=sum(
            (a["replies"][-1]["author_type"] if a["replies"] else a["author_type"])
            == "agent"
            for a in active
        ),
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
    row["rounds"] = []
    for r in store.rows("discussion_rounds"):
        if r["topic_id"] != round_id:
            continue
        row["rounds"].append(
            dict(
                r,
                map_diff=[
                    c for c in row["map"]["changes"] if c["round_no"] == r["round_no"]
                ],
                docs=[d for d in row["docs"] if d["round_no"] == r["round_no"]],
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
        with AnnotationStore.open_for_preview(project_id) as store:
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
        with AnnotationStore.open_for_preview(project_id) as store:
            row = round_payload(store, context, round_id)
            for doc in row["docs"]:
                doc["provenance"] = discussions.versions(store, doc["doc_id"])[-1]
            return _ok("discussions round", row)

    @router.get("/topics/{topic_id}/map")
    @_guarded("discussion map")
    def map_detail(project_id: str, topic_id: str, since_round: int | None = None):
        with AnnotationStore.open_for_preview(project_id) as store:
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
        with AnnotationStore.open_for_preview(project_id) as store:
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
                        and (
                            (a["doc_id"] == doc_id and a["version_seq"] < seq)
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
        with AnnotationStore.open_for_preview(project_id) as store:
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

        def change(store, context):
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
                from expnote.research.decision_store import SCOPES, DecisionStore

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
                with DecisionStore.open(
                    project_id, separated=context.entry.layout == "split"
                ) as decisions:
                    with decisions.transaction():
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
                                supersedes=[],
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
                    round_no = None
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
                else:
                    targets = [body.get("target")]
                created = []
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
                            raise _bad_value("unknown confirmation target")
                    if ann:
                        if state == "corrected":
                            created.append(
                                comment(ann["topic_id"], replacement, corrects=target)
                            )
                        store.conn.execute(
                            "UPDATE annotations SET confirmation=?, "
                            "user_rev=user_rev+?, "
                            "updated_at=? WHERE id=?",
                            (state, int(state == "corrected"), now_iso(), target),
                        )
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
                return {"targets": targets, "state": state, "annotations": created}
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
                return {
                    "annotation": store.add_annotation(
                        ident,
                        expected_version=selected["current_sha256"],
                        body=body["body"],
                        anchor=body["anchor"],
                        batch_id=batch["batch_id"],
                    ),
                    "batch": batch,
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
                from expnote.research.decision_store import SCOPES, DecisionStore

                scope = body.get("scope", "research")
                if scope not in SCOPES:
                    raise _bad_value(f"scope must be one of {SCOPES}")
                layer = body.get("layer", "methodology")
                confirm = bool(body.get("confirm", False))
                settle = bool(body.get("settle", confirm))
                with DecisionStore.open(
                    project_id, separated=context.entry.layout == "split"
                ) as decisions:
                    with decisions.transaction():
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
                                targets=[ann["doc_id"], ident],
                                supersedes=[],
                                source="gui",
                                scope=scope,
                                status="confirmed" if confirm else "proposed",
                                confirmed_by="user" if confirm else None,
                                confirmed_on=now_iso()[:10] if confirm else None,
                            ),
                            actor="gui",
                        )
                    new_status = "settled" if (confirm and settle) else ann["status"]
                    store.conn.execute(
                        "UPDATE annotations SET decision_scope=?,"
                        "decision_number=?,status=?,status_by='user',user_rev=user_rev+1,updated_at=?,"
                        "version=version+1 WHERE id=?",
                        (scope, n, new_status, now_iso(), ident),
                    )
                    store.event("annotation", ident, "decision", ann, row, actor="gui")
            return {"annotation": store.get("annotations", ident)}

        try:
            result = _write(project_id, True, change, actor="gui")
        except sqlite3.IntegrityError as error:
            discussions.translate_integrity(error)
        if action in {"decide", "map-rule"}:
            from expnote.research import decision_export
            from expnote.research.decision_store import DecisionStore
            from expnote.research.errors import ResearchError

            context = open_project(project_id)
            scope = body.get("scope", "research")
            with DecisionStore.open(
                project_id, separated=context.entry.layout == "split"
            ) as decisions:
                try:
                    decision_export.sync_export(
                        decisions,
                        WriteContext.for_project(context),
                        decision_export.target_for(context, scope),
                        command="discussion decide",
                        scope=scope,
                    )
                except (ResearchError, OSError) as error:
                    result.warnings.append(
                        {
                            "code": "EXPORT_FAILED",
                            "message": f"Decision committed; repair export: {error}",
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

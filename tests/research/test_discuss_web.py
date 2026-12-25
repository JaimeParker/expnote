"""Discussion GUI security, batch lifecycle and version render contracts."""

import pytest
from fastapi.testclient import TestClient
from legacy_drafts import legacy_draft
from test_discussions import command, publish_fixture
from writekit import registered_vault

from expnote.research.annotation_store import AnnotationStore
from expnote.research.web_routes import create_research_app

P = "/api/research/projects/mockid/discussions"


def shown_actions(client, url):
    """The options the publish dialog shows, as the page script sends them."""
    return [
        {"key": a["key"], "label": a["label"], "needsText": a["needsText"]}
        for a in client.get(url).json()["data"]["batchActions"]
    ]


def world(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    path = tmp_path / "source.md"
    path.write_text(
        "# Section\n\nA **bold** quote $x$\n\n| A | B |\n|---|---|\n| C | D |\n"
    )
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    doc = publish_fixture(path)["data"]["documents"][0]
    target = file_path(open_project("mockid").resolved, doc["file_key"])
    # Every republication here records a new version of the document.
    args = ("publish", str(target), "--from", str(path), "--allow-no-author-block",
            "--new-version")  # fmt: skip
    app = create_research_app()
    return (
        TestClient(app, base_url="http://127.0.0.1:8812"),
        {"X-Expnote-Token": app.state.research.write_token},
        doc,
        path,
        args,
    )


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "docs/x/annotations"),
        ("POST", "docs/x/review"),
        ("POST", "docs/x/asks"),
        ("PATCH", "annotations/x"),
        ("DELETE", "annotations/x"),
        ("POST", "batches/x/publish"),
        ("POST", "annotations/x/reply"),
        ("POST", "annotations/x/status"),
        ("POST", "annotations/x/decide"),
        ("POST", "rounds/x/approve"),
        ("POST", "topics/x/decisions/DQ-0001/answer"),
    ],
)
def test_auth_all_writes(tmp_path, method, path):
    client, headers, *_ = world(tmp_path)
    for extra in [
        {},
        {"X-Expnote-Token": "bad"},
        {**headers, "Origin": "https://evil.test"},
        {**headers, "Host": "evil.test"},
    ]:
        assert (
            client.request(method, P + "/" + path, headers=extra, json={}).status_code
            == 403
        )


def test_batch_versions_decision(tmp_path):
    client, headers, doc, source, args = world(tmp_path)
    url = P + "/docs/" + doc["doc_id"]

    def post(path, body):
        response = client.post(P + "/" + path, headers=headers, json=body)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    rendered = client.get(url).json()["data"]
    assert 'data-tex="x"' in rendered["html"]
    assert "data-block-idx=" in rendered["html"]
    assert 'data-row="1"' in rendered["html"]
    for kind in ["text", "table_cell", "formula"]:
        result = legacy_draft(
            doc["doc_id"],
            doc["current_sha256"],
            "“verbatim” <script>",
            {"exact": "x", "targetKind": kind, "start": 0, "end": 1},
        )
    assert len(client.get(url).json()["data"]["annotations"]) == 3
    with AnnotationStore.open("mockid") as store:
        assert not store.inbox("agent")
    post(
        "batches/" + result["batch"]["batch_id"] + "/publish",
        {
            "expectedVersion": result["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, url),
        },
    )
    current = client.get(url).json()["data"]
    ann = current["annotations"][0]
    post(
        "annotations/" + ann["id"] + "/reply",
        {"expectedVersion": ann["version"], "body": "answer"},
    )
    assert (
        client.get(url).json()["data"]["annotations"][0]["replies"][0]["body"]
        == "answer"
    )
    ann = client.get(url).json()["data"]["annotations"][0]
    decided = post(
        "annotations/" + ann["id"] + "/decide",
        {
            "expectedVersion": ann["version"],
            "title": "Ruling",
            "decided": "yes",
            "confirm": True,
        },
    )
    assert decided["annotation"]["status"] == "settled"
    from expnote.research.decision_store import DecisionStore

    with DecisionStore.open("mockid") as decisions:
        assert decisions.rows()[-1]["confirmed_by"] == "user"
        assert decisions.rows()[-1]["source"] == "gui"
    source.write_text("# Answer\n\nNew version [[" + ann["id"] + "]]\n")
    command(
        *args,
        "--force-unread",
        "--apply",
    )
    updated = client.get(url).json()["data"]
    assert updated["annotations"] == []
    assert updated["previousVersionBanner"]["annotationCount"] == 3
    assert "“verbatim” &lt;script&gt;" in updated["html"]
    assert "?v=1&amp;ann=" in updated["html"]
    assert len(client.get(url + "?version=1").json()["data"]["annotations"]) == 3
    diff = client.get(url + "/diff?from=1&to=2").json()["data"]
    assert diff["unified"] and diff["split"]
    source_path = None
    with AnnotationStore.open("mockid") as store:
        assert len(store.inbox("agent")) == 2
        assert len(store.inbox("agent", include_all=True)) == 3
        source_path = store.get("discussion_docs", doc["doc_id"])["file_key"]
    from expnote.research.registry import open_project

    context = open_project("mockid")
    assert (context.resolved.material_dir / "ops/decisions.jsonl").exists()
    __import__("expnote.research.storage_paths", fromlist=["file_path"]).file_path(
        context.resolved, source_path
    ).write_text("external edit")
    assert client.get(url).json()["data"]["versionSeq"] == 2


def test_draft_edit_delete_status_and_approval(tmp_path):
    client, headers, doc, *_ = world(tmp_path)
    path = P + "/docs/" + doc["doc_id"]
    draft = legacy_draft(
        doc["doc_id"],
        doc["current_sha256"],
        "original",
        {"exact": "A", "start": 0, "end": 1},
    )
    ident = draft["annotation"]["id"]
    ann_path = P + "/annotations/" + ident
    edit = client.patch(
        ann_path,
        headers=headers,
        json={
            "expectedVersion": 1,
            "body": "edited",
        },
    )
    assert edit.status_code == 200
    assert edit.json()["data"]["body"] == "edited"
    assert (
        client.request(
            "DELETE",
            ann_path,
            headers=headers,
            json={
                "expectedVersion": 1,
            },
        ).status_code
        == 409
    )
    deleted = client.request(
        "DELETE",
        ann_path,
        headers=headers,
        json={
            "expectedVersion": 2,
        },
    )
    assert deleted.status_code == 200
    assert client.get(path).json()["data"]["annotations"] == []
    approved = client.post(
        P + "/rounds/20261207_round/approve",
        headers=headers,
        json={
            "summary": "approved",
            "annotationIds": [],
        },
    )
    assert approved.status_code == 200
    assert approved.json()["data"]["origin"] == "ui"


def test_missing_annotation_reference_renders_safely(tmp_path):
    client, _, doc, source, args = world(tmp_path)
    source.write_text("# Report\n\nMention [[ANN-9999]] cleanly.\n")
    command(
        *args,
        "--force-unread",
        "--apply",
    )
    res = client.get(P + "/docs/" + doc["doc_id"])
    assert res.status_code == 200
    data = res.json()["data"]
    assert 'class="annotation-reference broken"' in data["html"]
    assert data["annotationIndex"][0]["missing"] is True


def test_historical_drafts_carried_count_and_gui_actor(tmp_path):
    from expnote.research.workflow import persist_revision

    client, headers, doc, _, _ = world(tmp_path)
    url = P + "/docs/" + doc["doc_id"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="first",
            anchor={},
        )
        sha2 = persist_revision("mockid", b"Version two")
        store.add_version(
            doc["doc_id"], expected_version=doc["current_sha256"], sha256=sha2
        )
        store.add_annotation(
            doc["doc_id"], expected_version=sha2, body="second", anchor={}
        )
        # Keep the disk at its canonical version, avoiding legacy drift capture.
        from expnote.research.registry import open_project
        from expnote.research.storage_paths import file_path

        context = open_project("mockid")
        file_path(context.resolved, doc["file_key"]).write_bytes(b"Version three")
        sha3 = persist_revision("mockid", b"Version three")
        store.add_version(doc["doc_id"], expected_version=sha2, sha256=sha3)
    data = client.get(url).json()["data"]
    assert data["previousVersionBanner"]["openCount"] == 2
    assert [a["body"] for a in data["carriedOpen"]] == ["first", "second"]
    draft = legacy_draft(
        doc["doc_id"], doc["current_sha256"], "old draft", {"exact": "bold"}
    )
    batch = draft["batch"]
    assert batch["version_seq"] == 1
    older = client.get(url + "?version=1").json()["data"]
    assert older["activeDraftBatch"]["batch_id"] == batch["batch_id"]
    published = client.post(
        P + "/batches/" + batch["batch_id"] + "/publish",
        headers=headers,
        json={
            "expectedVersion": batch["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, url),
        },
    )
    assert published.status_code == 200, published.text
    with AnnotationStore.open("mockid") as store:
        ann = store.get("annotations", draft["annotation"]["id"])
        import json

        assert json.loads(ann["anchor_json"])["source"]["lineStart"] == 3
        assert store.rows("annotation_events")[-1]["actor"] == "gui"


def test_a_carried_open_row_of_an_archived_topic_is_marked(tmp_path):
    client, headers, doc, source, args = world(tmp_path)
    url = P + "/docs/" + doc["doc_id"]
    first = legacy_draft(
        doc["doc_id"], doc["current_sha256"], "open", {"exact": "Section"}
    )
    ident = first["annotation"]["id"]
    published = client.post(
        P + "/batches/" + first["batch"]["batch_id"] + "/publish",
        headers=headers,
        json={
            "expectedVersion": first["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, url),
        },
    )
    assert published.status_code == 200, published.text
    source.write_text("# Second\n")
    command(*args, "--force-unread", "--apply")
    carried = client.get(url).json()["data"]["carriedOpen"]
    assert [(a["id"], a["archived"]) for a in carried] == [(ident, False)]
    # What adopt leaves behind: the topic's rows marked as archive.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO adoptions(adoption_id, topics_json, backup_dir, "
            "counts_json, at) VALUES (1, '[]', 'backup', '{}', 'at')"
        )
        store.conn.execute(
            "INSERT INTO archive_marks(rec_id, source_table, source_key, "
            "adoption_id, marked_at) VALUES (?, 'annotations', ?, 1, 'at')",
            (ident, ident),
        )
    carried = client.get(url).json()["data"]["carriedOpen"]
    assert [(a["id"], a["archived"]) for a in carried] == [(ident, True)]


def test_historical_drafts_and_open_feedback_across_three_versions(tmp_path):
    client, headers, doc, source, args = world(tmp_path)
    url = P + "/docs/" + doc["doc_id"]

    def draft(sha, body):
        return legacy_draft(doc["doc_id"], sha, body, {"exact": "Section"})

    first = draft(doc["current_sha256"], "first")
    source.write_text("# Second\n")
    blocked = command(
        *args,
        "--force-unread",
        "--apply",
        code=5,
    )
    assert blocked["error"]["code"] == "DRAFTS_PENDING"
    response = client.post(
        P + "/batches/" + first["batch"]["batch_id"] + "/publish",
        headers=headers,
        json={
            "expectedVersion": first["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, url),
        },
    )
    assert response.status_code == 200, response.text
    second = command(
        *args,
        "--force-unread",
        "--apply",
    )["data"]["documents"][0]
    current = client.get(url).json()["data"]
    assert len(current["carriedOpen"]) == 1
    added = draft(second["current_sha256"], "second")
    response = client.post(
        P + "/batches/" + added["batch"]["batch_id"] + "/publish",
        headers=headers,
        json={
            "expectedVersion": added["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, url),
        },
    )
    assert response.status_code == 200, response.text
    source.write_text("# Third\n")
    command(
        *args,
        "--force-unread",
        "--apply",
    )
    current = client.get(url).json()["data"]
    assert {a["version_seq"] for a in current["carriedOpen"]} == {1, 2}
    assert current["previousVersionBanner"]["openCount"] == 2


def test_topic_comments_confirmations_and_find(tmp_path):
    from expnote.research import discussions

    client, headers, doc, *_ = world(tmp_path)

    def post(path, body):
        response = client.post(P + path, headers=headers, json=body)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    for kind in ("comment", "approval"):
        created = post(
            "/topics/20261207_round/comments",
            {"kind": kind, "body": "topic words"},
        )
        assert created["annotation"]["origin"] == "ui"
        assert created["annotation"]["target"] == "topic"
    with AnnotationStore.open("mockid") as store, store.transaction():
        first = discussions.relay_item(
            store, "20261207_round", "main", "recorded quote", adds="an about"
        )
        second = discussions.relay_item(
            store, "20261207_round", "main", "another quote", adds="an about"
        )
        # Relayed words without an adds note are in effect and not queued.
        discussions.relay_item(store, "20261207_round", "main", "plain quote")
    detail = client.get(P + "/topics/20261207_round").json()["data"]
    assert len(detail["unconfirmed"]) == 2
    assert detail["rounds"][0]["docs"][0]["doc_id"] == doc["doc_id"]
    assert len(detail["open_feedback"]) == 5
    assert client.get(P + "/rounds/20261207_round").json()["data"] == detail
    post("/confirmations", {"target": first["id"], "state": "confirmed"})
    with AnnotationStore.open("mockid") as store:
        assert store.get("annotations", first["id"])["user_rev"] == first["user_rev"]
    corrected = post(
        "/confirmations",
        {"target": second["id"], "state": "corrected", "replacement": "actual words"},
    )
    assert corrected["annotations"][0]["corrects"] == second["id"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        third = discussions.relay_item(
            store, "20261207_round", "main", "last quote", adds="an about"
        )
    assert post(
        "/topics/20261207_round/confirm-all", {"expectedTargets": [third["id"]]}
    )["targets"] == [third["id"]]
    assert not client.get(P + "/topics/20261207_round").json()["data"]["unconfirmed"]
    hits = client.get(
        P + "/topics/20261207_round/find?q=actual&versions=1"
    ).json()["data"]["hits"]
    assert hits[0]["type"] == "feedback"
    for path in (
        "/topics/20261207_round/comments",
        "/topics/20261207_round/confirm-all",
        "/confirmations",
    ):
        assert client.post(P + path, json={}).status_code == 403


def test_agent_ruling_confirmation_and_predecessor(tmp_path):
    from expnote.research.decision_store import DecisionStore

    client, headers, *_ = world(tmp_path)
    with DecisionStore.open("mockid") as store, store.transaction():
        for n in (1, 2):
            store.insert(
                dict(
                    number=n,
                    id=f"D-{n:03d}",
                    title="**Ruling**",
                    date="2026-12-02",
                    layer="methodology",
                    decided="Yes\n- First\n- Second",
                    reason="*Evidence*",
                    plans=[],
                    targets=["topic:20261207_round", "round:20261207_round#1"],
                    supersedes=[1] if n == 2 else [],
                    source="cli",
                    scope="research",
                    domain="methodology",
                    status="confirmed",
                    confirmed_by="agent-for-user",
                    authorization="ANN-0001: `user words`",
                    confirmed_on="2026-12-02",
                ),
                actor="agent",
            )
    detail = client.get(P + "/topics/20261207_round").json()["data"]
    ruling = detail["rulings"][0]
    assert ruling["title"] == "**Ruling**"
    assert ruling["titleHtml"] == "<strong>Ruling</strong>"
    assert "<em>Evidence</em>" in ruling["reasonHtml"]
    assert "<code>user words</code>" in ruling["authorizationHtml"]
    assert ruling["predecessors"][0]["number"] == 1
    assert "<ul>" in ruling["predecessors"][0]["decidedHtml"]
    response = client.get("/api/research/projects/mockid/decisions/2")
    assert response.status_code == 200, response.text
    fetched = response.json()["data"]["decision"]
    assert fetched["titleHtml"] == ruling["titleHtml"]
    assert fetched["sectionsHtml"]["reason"] == ruling["reasonHtml"]
    assert fetched["authorizationHtml"] == ruling["authorizationHtml"]
    # Agent-recorded and not flagged: in force, not queued, still reviewable.
    assert detail["unconfirmed"] == []
    assert detail["rulings"][0]["review"] == "relayed"
    from expnote.research.discuss_records import flag_review

    with AnnotationStore.open("mockid") as store, store.transaction():
        flag_review(store, "decision:research:2", "a reading of the words")
    detail = client.get(P + "/topics/20261207_round").json()["data"]
    assert [u["target"] for u in detail["unconfirmed"]] == ["decision:research:2"]
    response = client.post(
        P + "/topics/20261207_round/confirm-all",
        headers=headers,
        json={"expectedTargets": ["decision:research:2"]},
    )
    assert response.status_code == 200, response.text
    with AnnotationStore.open("mockid") as store:
        assert {r["target"] for r in store.rows("user_confirmations")} == {
            "decision:research:2",
        }


def test_topic_web_rulings_accept_wikilink_targets_and_non_methodology_layer(tmp_path):
    from expnote.research.decision_store import DecisionStore

    client, *_ = world(tmp_path)
    with DecisionStore.open("mockid") as store, store.transaction():
        store.insert(
            dict(
                number=1,
                id="D-001",
                title="Custom Layer Ruling",
                date="2026-12-02",
                layer="research",
                decided="Use coverage split",
                reason="Evidence",
                plans=[],
                targets=["[[topic:20261207_round]]", "[[round:20261207_round#1]]"],
                supersedes=[],
                source="chat",
                scope="research",
                domain="methodology",
                status="confirmed",
                confirmed_by="agent-for-user",
                authorization="ANN-0001: user words",
                confirmed_on="2026-12-02",
            ),
            actor="agent",
        )
    detail = client.get(P + "/topics/20261207_round").json()["data"]
    assert [r["id"] for r in detail["rulings"]] == ["D-001"]
    assert detail["last_ruling_date"] == "2026-12-02"
    assert [r["id"] for r in detail["rounds"][0]["rulings"]] == ["D-001"]
    assert ("research", 1) in [tuple(x) for x in detail["linked_decisions"]]


def test_topic_comment_uses_scoped_allocator(tmp_path):
    # The hand-rolled MAX(number)+1 sites now reserve through
    # store.reserve_annotation("topic", topic): the row carries its scope.
    client, headers, *_ = world(tmp_path)
    response = client.post(
        P + "/topics/20261207_round/comments",
        headers=headers,
        json={"body": "a topic note", "target": "topic", "kind": "comment"},
    )
    assert response.status_code == 200, response.text
    ann = response.json()["data"]["annotation"]
    assert ann["scope_kind"] == "topic"
    assert ann["scope_id"] == "20261207_round"
    assert ann["local_no"] >= 1
    assert ann["id"] == f"ANN-{ann['number']:04d}"

"""Step 1 regression tests for Discussion v2 P0 and P1 backend contracts."""

from __future__ import annotations

import json
import sqlite3

from fastapi.testclient import TestClient
from test_discussions import command, publish_fixture, respond_fixture
from writekit import registered_vault

from expnote.research import discussions
from expnote.research.annotation_store import AnnotationStore
from expnote.research.decision_store import DecisionStore
from expnote.research.registry import open_project
from expnote.research.render import render_discussion
from expnote.research.storage_paths import document_dir, file_path
from expnote.research.todos import next_steps
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app

P = "/api/research/projects/mockid/discussions"
M = "/api/research/projects/mockid/methodology"


def shown_actions(client, url):
    """The options the publish dialog shows, as the page script sends them."""
    return [
        {"key": a["key"], "label": a["label"], "needsText": a["needsText"]}
        for a in client.get(url).json()["data"]["batchActions"]
    ]
AUTHOR = (
    "\n> Model: test-model\n> Dispatcher: main\n> Date: 2026-12-02\n> Status: draft\n"
)


def _setup_web(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "src.md"
    source.write_text("# Doc\n" + AUTHOR + "\n## 1. First\n\nAlpha beta.\n")
    doc = publish_fixture(source, summary=True)["data"]["document"]
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    return client, headers, doc, source


def test_p0_1_ack_upto_does_not_swallow_unseen_user_reply(tmp_path):
    client, headers, doc, _ = _setup_web(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="Initial user note",
            anchor={},
        )
    first_read = command("read", "--topic", "20261207_round")["data"]
    cursor1 = first_read["cursor"]
    assert cursor1 >= 1
    assert [i["id"] for i in first_read["items"]] == [ann["id"]]

    # User posts a reply after read, before ack.
    res = client.post(
        f"{P}/annotations/{ann['id']}/reply",
        headers=headers,
        json={"expectedVersion": 1, "body": "Follow-up after read"},
    )
    assert res.status_code == 200, res.text

    # Ack with the original cursor (even with explicit ID) must NOT swallow reply.
    command(
        "ack", ann["id"], "--topic", "20261207_round", "--upto", str(cursor1),
        "--apply",
    )
    second_read = command("read", "--topic", "20261207_round")["data"]
    assert [i["id"] for i in second_read["items"]] == [ann["id"]]
    assert second_read["items"][0]["replies"][-1]["body"] == "Follow-up after read"
    assert second_read["cursor"] > cursor1

    # Respond with stale cursor (even without per-reply expected_rev) is rejected.
    stale_cursor = respond_fixture(
        tmp_path,
        {
            "cursor": cursor1,
            "replies": [{"to": ann["id"], "body": "Stale cursor reply"}],
        },
        code=5,
    )
    assert stale_cursor["error"]["code"] == "CONFLICT"

    # Respond with stale expected_rev is rejected.
    stale = respond_fixture(
        tmp_path,
        {
            "replies": [
                {
                    "to": ann["id"],
                    "body": "Stale reply",
                    "expected_rev": cursor1,
                }
            ]
        },
        code=5,
    )
    assert stale["error"]["code"] == "CONFLICT"

    # Cross-topic ack & settle are rejected.
    command("topic", "new", "20261207_other", "--title", "Other", "--apply")
    cross_ack = command(
        "ack", ann["id"], "--topic", "20261207_other", "--apply", code=5
    )
    assert cross_ack["error"]["code"] == "CONFLICT"
    yaml_cross = tmp_path / "cross_settle.yaml"
    yaml_cross.write_text(
        f"relayed:\n  - quote: Done\nsettle:\n  - id: {ann['id']}\n"
        "    status: settled\n    basis: relayed[0]\n",
        encoding="utf-8",
    )
    cross_settle = command(
        "respond", str(yaml_cross), "--topic", "20261207_other", "--apply", code=5
    )
    assert cross_settle["error"]["code"] == "CONFLICT"

    # Ack with the new cursor clears the inbox.
    command(
        "ack", "--topic", "20261207_round", "--upto", str(second_read["cursor"]),
        "--apply",
    )
    assert command("read", "--topic", "20261207_round")["data"]["items"] == []


def test_p0_2_draft_privacy_basis_boundary_and_stale_batch_publish(tmp_path):
    client, headers, doc, _ = _setup_web(tmp_path)

    # Create first draft via Web UI (tab 1).
    d1 = client.post(
        f"{P}/docs/{doc['doc_id']}/drafts",
        headers=headers,
        json={
            "expectedSha256": doc["current_sha256"],
            "body": "SECRET PRIVATE DRAFT TEXT",
            "anchor": {"exact": "Alpha"},
        },
    ).json()["data"]
    batch_id = d1["batch"]["batch_id"]
    stale_batch_version = d1["batch"]["version"]

    # CLI read must NOT leak draft body text in pendingDrafts.
    read_out = command("read", "--topic", "20261207_round")["data"]
    assert len(read_out["pendingDrafts"]) == 1
    assert "body" not in read_out["pendingDrafts"][0]
    assert "SECRET PRIVATE DRAFT TEXT" not in json.dumps(read_out)

    # Draft cannot be used as ruling basis in respond.
    bad = respond_fixture(
        tmp_path,
        {
            "rulings": [
                {
                    "title": "Bad",
                    "decided": "Cannot use draft",
                    "reason": "Evidence",
                    "basis": d1["annotation"]["id"],
                }
            ]
        },
        code=5,
    )
    assert bad["error"]["code"] == "USER_ONLY"

    # Tab 2 adds another draft, bumping batch version; stale version must fail.
    d2 = client.post(
        f"{P}/docs/{doc['doc_id']}/drafts",
        headers=headers,
        json={
            "expectedSha256": doc["current_sha256"],
            "body": "Second unseen draft",
            "anchor": {"exact": "beta"},
        },
    ).json()["data"]
    assert d2["batch"]["version"] > stale_batch_version

    stale_pub = client.post(
        f"{P}/batches/{batch_id}/publish",
        headers=headers,
        json={
            "expectedVersion": stale_batch_version,
            "action": "rewrite",
            "shownActions": shown_actions(client, f"{P}/docs/{doc['doc_id']}"),
        },
    )
    assert stale_pub.status_code == 409

    fresh_pub = client.post(
        f"{P}/batches/{batch_id}/publish",
        headers=headers,
        json={
            "expectedVersion": d2["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown_actions(client, f"{P}/docs/{doc['doc_id']}"),
        },
    )
    assert fresh_pub.status_code == 200


def test_p0_3_light_publish_atomicity_and_from_creates_missing_target(tmp_path):
    registered_vault(tmp_path)
    context = open_project("mockid")
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    topic_dir = (
        document_dir(context.resolved, context.profile, "discuss")
        / "20261207_topic"
    )

    # Publish <missing-path> --from <source> creates the document; no file.
    src = tmp_path / "src_summary.md"
    src.write_text("# S1\n" + AUTHOR + "\nBody 1.\n", encoding="utf-8")
    target_summary = topic_dir / "01_summary.md"
    assert not target_summary.exists()
    out = command(
        "publish",
        str(target_summary),
        "--from",
        str(src),
        "--topic",
        "20261207_topic",
        "--apply",
    )
    assert out["ok"] is True
    assert not target_summary.exists()
    first = out["data"]["documents"][0]

    def current_text():
        with AnnotationStore.open_for_preview("mockid") as store:
            doc = store.get("discussion_docs", first["doc_id"])
            return discussions.doc_text(store, doc["current_sha256"], "mockid")

    assert current_text() == src.read_text()

    # Multi-file invocation: tracked rewrite + conflicting second summary must
    # leave the first document's text untouched when SQLite rolls back.
    src_v2 = tmp_path / "src_v2.md"
    src_v2.write_text("# S1 v2\n" + AUTHOR + "\nUpdated.\n", encoding="utf-8")
    second_summary = topic_dir / "02_second_summary.md"
    second_summary.write_text("# S2\n" + AUTHOR + "\nDuplicate.\n", encoding="utf-8")
    failed = command(
        "publish",
        str(target_summary),
        str(second_summary),
        "--from",
        str(src_v2),
        "--topic",
        "20261207_topic",
        "--apply",
        code=5,
    )
    assert failed["error"]["code"] == "CONFLICT"
    assert current_text() == src.read_text()
    assert not target_summary.exists()


def test_p0_4_gui_decide_prevalidates_and_respond_survives_audit_error(
    tmp_path, monkeypatch
):
    client, headers, doc, _ = _setup_web(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="Will dismiss",
            anchor={},
        )
        store.status(
            ann["id"], expected_version=1, status="dismissed", status_by="user"
        )

    # Dismissed annotation cannot settle via decide; DecisionStore must stay empty.
    resp = client.post(
        f"{P}/annotations/{ann['id']}/decide",
        headers=headers,
        json={
            "expectedVersion": 2,
            "title": "Should not commit",
            "decided": "Nope",
            "confirm": True,
            "settle": True,
        },
    )
    assert resp.status_code == 409
    with DecisionStore.open("mockid") as decisions:
        assert decisions.rows() == []

    # Injected audit write failure after commit must not cause split-brain rollback.
    import expnote.research.writeback as wb

    def boom(*_args, **_kwargs):
        raise OSError("disk full on audit")

    monkeypatch.setattr(wb, "_append_audit", boom)
    res = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Keep this ruling"}],
            "map": [{"add": {"ref": "n1", "kind": "route", "statement": "Route"}}],
            "rulings": [
                {
                    "title": "Committed ruling",
                    "decided": "Stay consistent",
                    "reason": "Evidence",
                    "basis": "relayed[0]",
                    "map": [{"node": "n1", "effect": "ruled"}],
                }
            ],
        },
    )
    assert res["ok"] is True
    assert any(w["code"] == "AUDIT_FAILED" for w in res["warnings"])
    with DecisionStore.open("mockid") as decisions:
        assert len(decisions.rows()) == 1
    with AnnotationStore.open("mockid") as store:
        assert len(store.rows("map_rulings")) == 1


def import_comments(doc_id, path):
    return command(
        "doc", "import-comments", doc_id, "--from", str(path), "--agent", "m",
        "--apply",
    )["data"]  # fmt: skip


def test_p1_1_and_p1_2_file_edits_create_nothing_and_comments_carry(tmp_path):
    client, _, doc, _ = _setup_web(tmp_path)
    context = open_project("mockid")
    path = file_path(context.resolved, doc["file_key"])
    original = path.read_text(encoding="utf-8")

    def counts():
        with AnnotationStore.open_for_preview("mockid") as store:
            return len(store.rows("doc_versions")), len(store.rows("annotations"))

    before = counts()
    # Edits of the file on disk, a trailing blank line or an inline insertion,
    # create no version and no item.
    path.write_text(original + "\n\n", encoding="utf-8")
    discussions.prepare_store(context)
    path.write_text(
        original.replace("Alpha beta.", "Alpha [note 1] beta."), encoding="utf-8"
    )
    command("read", "--topic", "20261207_round")
    assert client.get(f"{P}/docs/{doc['doc_id']}").status_code == 200
    assert counts() == before

    # The unmarked insertion is not imported; a marked comment is, on the
    # current version.
    unmarked = import_comments(doc["doc_id"], path)
    assert unmarked["imported"] == [] and unmarked["ignoredChanges"] == 1
    path.write_text(
        path.read_text(encoding="utf-8") + "\nby user: second direct note\n",
        encoding="utf-8",
    )
    (ann_id,) = import_comments(doc["doc_id"], path)["imported"]
    assert counts() == (before[0], before[1] + 1)

    doc_payload = client.get(f"{P}/docs/{doc['doc_id']}").json()["data"]
    assert ann_id in {a["id"] for a in doc_payload["annotations"]}

    read_items = command("read", "--topic", "20261207_round")["data"]["items"]
    by_id = {i["id"]: i for i in read_items}
    assert by_id[ann_id]["attribution"] == "marked"
    assert by_id[ann_id]["doc"]["versionSeq"] == by_id[ann_id]["doc"]["baseVersionSeq"]

    feedback_md = (
        document_dir(context.resolved, context.profile, "discuss")
        / "_expnote/FEEDBACK.md"
    ).read_text(encoding="utf-8")
    assert "## Feedback: 20261207_round" in feedback_md
    assert "second direct note" in feedback_md


def test_p1_3_unified_awaiting_and_dismissed_does_not_block_rewrite(tmp_path):
    client, headers, doc, source = _setup_web(tmp_path)
    context = open_project("mockid")
    # Agent asks a question: awaiting must be "user" everywhere (not in agent inbox).
    respond_fixture(
        tmp_path,
        {"questions": [{"at": "01 §1", "exact": "Alpha", "body": "Please confirm?"}]},
    )
    assert command("read", "--topic", "20261207_round")["data"]["items"] == []
    all_items = command("read", "--topic", "20261207_round", "--all")["data"]["items"]
    assert all_items[0]["awaiting"] == "user"
    with open_view(context=context) as view:
        agent_todos, _ = next_steps(view, owner="agent")
        user_todos, _ = next_steps(view, owner="user")
    assert not any(t["kind"] == "discussion" for t in agent_todos["steps"])
    assert any(t["kind"] == "discussion" for t in user_todos["steps"])

    # An imported comment dismissed by the user leaves the agent inbox and
    # does not block a rewrite.
    doc_path = file_path(context.resolved, doc["file_key"])
    copy = tmp_path / "copy.md"
    copy.write_text(
        doc_path.read_text(encoding="utf-8") + "\nby user: accidental note\n",
        encoding="utf-8",
    )
    (ingested,) = import_comments(doc["doc_id"], copy)["imported"]
    dismiss = client.post(
        f"{P}/annotations/{ingested}/status",
        headers=headers,
        json={"expectedVersion": 1, "status": "dismissed"},
    )
    assert dismiss.status_code == 200
    assert command("read", "--topic", "20261207_round")["data"]["items"] == []
    source.write_text("# Doc v2\n" + AUTHOR + "\n## 1. First\n\nRewritten.\n")
    rewrote = command(
        "publish", str(doc_path), "--from", str(source), "--topic", "20261207_round",
        "--apply",
    )
    assert rewrote["ok"] is True


def test_p1_4_prefix_disambiguation_find_versions_and_topic_ann_render(tmp_path):
    client, headers, doc, _ = _setup_web(tmp_path)
    context = open_project("mockid")

    # Prefix disambiguation in source_locate.
    text = "# Title\n\nFirst foo bar.\n\nSecond foo bar.\n"
    loc = discussions.source_locate(text, {"exact": "foo", "prefix": "Second "})
    assert loc["lineStart"] == 5

    # Topic-level annotation [[ANN-...]] renders cleanly without TypeError.
    created = client.post(
        f"{P}/topics/20261207_round/comments",
        headers=headers,
        json={"body": "Topic level note", "kind": "comment"},
    ).json()["data"]["annotation"]
    with open_view(context=context) as view, AnnotationStore.open("mockid") as store:
        html = render_discussion(f"See [[{created['id']}]].", view, store)
    # A topic-level annotation links to its record page, which opens.
    assert f'href="#/p/mockid/m/{created["id"]}"' in html
    shown = client.get(f"{M}/records/{created['id']}")
    assert shown.status_code == 200, shown.text
    assert shown.json()["data"]["record"]["id"] == created["id"]
    assert shown.json()["data"]["record"]["kind"] == "annotation"

    # Find returns versionSeq, docId, and typed destination.
    hits = client.get(
        f"{P}/topics/20261207_round/find?q=Alpha&versions=1"
    ).json()["data"]["hits"]
    assert hits and hits[0]["docId"] == doc["doc_id"]
    assert hits[0]["versionSeq"] == 1
    assert hits[0]["destination"]["kind"] == "document"


def test_p1_5_correction_suspends_ruling_transition_supersedes_and_confirm_all_guard(
    tmp_path,
):
    client, headers, doc, _ = _setup_web(tmp_path)
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Adopt option A"}],
            "map": [{"add": {"ref": "n_a", "kind": "route", "statement": "Option A"}}],
            "rulings": [
                {
                    "title": "Adopt A",
                    "decided": "Use A",
                    "reason": "Evidence",
                    "basis": "relayed[0]",
                    "map": [{"node": "n_a", "effect": "ruled"}],
                }
            ],
        },
    )
    detail = client.get(f"{P}/topics/20261207_round").json()["data"]
    assert len(detail["rulings"]) == 1
    assert detail["map"]["nodes"][0]["status"] == "ruled"

    # Stale expectedTargets in confirm-all must fail with 409.
    stale_all = client.post(
        f"{P}/topics/20261207_round/confirm-all",
        headers=headers,
        json={"expectedTargets": ["ANN-0001"]},
    )
    assert stale_all.status_code == 409

    # Correcting the agent-recorded Decision supersedes it with a user-confirmed
    # replacement Decision and lifts the old ruling's map effect.
    # Not flagged (no adds note), so not queued; it is corrected where shown.
    assert detail["unconfirmed"] == []
    dec_target = detail["rulings"][0]["target"]
    corr = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": dec_target,
            "state": "corrected",
            "replacement": "Wait for ablation first",
        },
    )
    assert corr.status_code == 200, corr.text
    after = client.get(f"{P}/topics/20261207_round").json()["data"]
    assert len(after["rulings"]) == 1
    assert after["rulings"][0]["decided"] == "Wait for ablation first"
    assert after["rulings"][0]["confirmed_by"] == "user"
    assert after["rulings"][0]["predecessors"][0]["number"] == 1
    assert after["map"]["nodes"][0]["status"] == "open"

    # Confirming a proposed successor via transition supersedes its predecessor.
    with DecisionStore.open("mockid") as ds, ds.transaction():
        d2 = ds.get(2)
        d3 = ds.insert(
            dict(
                number=3,
                id="D-003",
                title="Superseding",
                date="2026-12-02",
                layer=d2["layer"],
                decided="Use B instead",
                reason="Better",
                plans=[],
                targets=["topic:20261207_round"],
                supersedes=[2],
                source="cli",
                scope="research",
                status="proposed",
            ),
            actor="agent",
        )
        ds.transition(
            3,
            "confirmed",
            expected_version=d3["version"],
            actor="user",
            confirmed_by="user",
        )
        assert ds.get(2)["status"] == "superseded"
        assert ds.get(2)["superseded_by"] == 3


def test_p1_6_p1_7_p1_8_round_close_map_cycles_superseded_reason_and_v1_migration(
    tmp_path, monkeypatch
):
    client, headers, doc, _ = _setup_web(tmp_path)
    # Close open round via GUI, then second close must return 409 (no phantom round).
    r1 = client.post(
        f"{P}/topics/20261207_round/rounds/close",
        headers=headers,
        json={"round": 1, "note": "done"},
    )
    assert r1.status_code == 200, r1.text
    r2 = client.post(
        f"{P}/topics/20261207_round/rounds/close", headers=headers, json={"round": 1}
    )
    assert r2.status_code == 409

    # Map cycles rejected; supersedes edge sets statusReason & updated_round.
    yaml_path = tmp_path / "map_resp.yaml"
    yaml_path.write_text(
        "map:\n"
        "  - add: {ref: a, kind: claim, statement: Claim A}\n"
        "  - add: {ref: b, kind: claim, parent: a, statement: Claim B}\n"
        "  - link: [b, supersedes, a]\n",
        encoding="utf-8",
    )
    command("respond", str(yaml_path), "--topic", "20261207_round", "--apply")

    # Cycle: setting a's parent to b must fail.
    cyc = respond_fixture(
        tmp_path, {"map": [{"set": {"id": "N1", "parent": "N2"}}]}, code=5
    )
    assert cyc["error"]["code"] == "CONFLICT"

    map_data = client.get(f"{P}/topics/20261207_round/map").json()["data"]
    n1 = next(n for n in map_data["nodes"] if n["node_id"] == "N1")
    assert n1["status"] == "superseded"
    assert n1["statusReason"] == "superseded by N2"

    # v1 migration with colliding 01_ prefixes + preview GET on unmigrated v1 store.
    from expnote.research import annotation_store
    from expnote.research.annotation_store import SCHEMA_V1_SQL
    from expnote.research.workflow import persist_revision

    real_sha = persist_revision("mockid", b"# Legacy V1 Doc\n\nLegacy needle.\n")
    v1_path = tmp_path / "v1_annotations.sqlite"
    conn = sqlite3.connect(v1_path, isolation_level=None)
    conn.executescript(SCHEMA_V1_SQL)
    conn.execute("INSERT INTO meta VALUES ('schema_version','1')")
    conn.execute(
        "INSERT INTO discussion_rounds VALUES "
        "('t1','T1','t1','open','2026-12-01','2026-12-01',1)"
    )
    for n, kind, fname in (
        (1, "summary", "01_summary.md"),
        (2, "report", "reports/01_report.md"),
    ):
        conn.execute(
            "INSERT INTO discussion_docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"d{n}",
                "t1",
                kind,
                f"s{n}",
                f"Doc {n}",
                fname,
                n,
                1,
                real_sha,
                "at",
                "at",
                1,
            ),
        )
        conn.execute(
            "INSERT INTO doc_versions VALUES "
            "(?,1,?,NULL,'agent',NULL,NULL,NULL,'initial','','at')",
            (f"d{n}", real_sha),
        )
    conn.execute(
        "INSERT INTO round_approvals VALUES "
        "(1,'t1','Original summary','[]','agent-for-user','user auth',"
        "'2026-11-30T10:00:00Z')"
    )
    conn.close()

    monkeypatch.setattr(annotation_store, "store_path", lambda _: v1_path)
    # Preview GET (list + find) works on unmigrated v1 without modifying disk.
    listed = client.get(P).json()
    assert listed["ok"] is True
    assert listed["data"]["rounds"][0]["topic_id"] == "t1"
    found = client.get(f"{P}/topics/t1/find?q=Legacy").json()
    assert found["ok"] is True and found["data"]["hits"]
    with AnnotationStore.open_for_preview("mockid") as preview:
        assert preview.meta_get("schema_version") == "1"

    # Real open migrates colliding 01_ prefixes and preserves approval provenance
    # without turning agent summary into user authorization.
    with AnnotationStore.open("mockid") as migrated:
        seqs = sorted(d["seq"] for d in migrated.rows("discussion_docs"))
        assert seqs == [1, 2]
        approval = migrated.rows("annotations")[0]
        assert approval["created_at"] == "2026-11-30T10:00:00Z"
        assert approval["body"] == "user auth"
        assert json.loads(approval["anchor_json"])["summary"] == "Original summary"
        assert approval["round_no"] == 1


def test_codex_review_regressions_two_store_trigger_and_repeated_edits(
    tmp_path, monkeypatch
):
    import pytest

    from expnote.research.annotation_store import atomic_two_store

    client, headers, doc, source = _setup_web(tmp_path)
    context = open_project("mockid")

    # 1. Repeated edits of the file A -> B -> A -> B create no version; the
    # comment in B, imported twice, is one item on the current version (v1).
    doc_path = file_path(context.resolved, doc["file_key"])
    text_a = doc_path.read_text(encoding="utf-8")
    text_b = text_a + "\nby user: repeated note\n"
    for text in (text_b, text_a, text_b):
        doc_path.write_text(text, encoding="utf-8")
        discussions.prepare_store(context)
    (first,) = import_comments(doc["doc_id"], doc_path)["imported"]
    assert import_comments(doc["doc_id"], doc_path)["imported"] == []
    with AnnotationStore.open("mockid") as store:
        assert len(store.rows("doc_versions")) == 1
        b1 = [store.get("annotations", first)]
    assert b1[0]["version_seq"] == 1
    assert json.loads(b1[0]["anchor_json"])["baseVersionSeq"] == 1

    # 2. Basis trigger fires even when updating status_by / status_basis alone.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.status(
            b1[0]["id"], expected_version=1, status="settled", status_by="user"
        )
        with pytest.raises(sqlite3.IntegrityError, match="without a user-origin basis"):
            store.conn.execute(
                "UPDATE annotations SET status_by='agent', status_basis=NULL "
                "WHERE id=?",
                (b1[0]["id"],),
            )

    # 3. Re-confirming a corrected relay returns 409 CONFLICT.
    with AnnotationStore.open("mockid") as store, store.transaction():
        relayed = discussions.relay_item(
            store, "20261207_round", "main", "Original quote"
        )
    c1 = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": relayed["id"],
            "state": "corrected",
            "replacement": "Corrected quote",
        },
    )
    assert c1.status_code == 200
    c2 = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": relayed["id"], "state": "confirmed"},
    )
    assert c2.status_code == 409

    # 4. atomic_two_store rolls back BOTH stores when decisions COMMIT fails
    #    after store has already committed (via SQLite COMMIT authorizer denial).
    with (
        AnnotationStore.open("mockid") as store,
        DecisionStore.open("mockid") as decisions,
    ):
        before_ann = len(store.rows("annotations"))
        before_dec = len(decisions.rows())

        def deny_commit(action, arg1, *_rest):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        decisions.conn.set_authorizer(deny_commit)
        try:
            with pytest.raises(sqlite3.DatabaseError):
                with atomic_two_store(store, decisions):
                    discussions.relay_item(
                        store, "20261207_round", "main", "Must roll back"
                    )
                    decisions.insert(
                        dict(
                            number=1,
                            id="D-001",
                            title="T",
                            date="2026-12-02",
                            layer=context.profile.decision_layers[0],
                            decided="Yes",
                            reason="Because",
                            plans=[],
                            targets=["topic:20261207_round"],
                            supersedes=[],
                            source="cli",
                            scope="research",
                            status="proposed",
                        ),
                        actor="cli",
                    )
        finally:
            decisions.conn.set_authorizer(None)
        assert len(store.rows("annotations")) == before_ann
        assert len(decisions.rows()) == before_dec

    # 5. Round-close returns persisted incremented version.
    closed = client.post(
        f"{P}/topics/20261207_round/rounds/close", headers=headers, json={"round": 1}
    )
    assert closed.status_code == 200
    assert closed.json()["data"]["round"]["version"] == 2

    # 6. publish_paths writes no file and appends no audit line of its own.
    import expnote.research.writeback as wb

    topic_dir = (
        document_dir(context.resolved, context.profile, "discuss")
        / "20261207_round"
    )
    new_src = tmp_path / "new_v.md"
    new_src.write_text("# S\n" + AUTHOR + "\nNew body.\n", encoding="utf-8")
    new_target = topic_dir / "09_rollback.md"

    def fail_audit(*_args, **_kwargs):
        raise OSError("audit write failed after replace")

    monkeypatch.setattr(wb, "_append_audit", fail_audit)
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.publish_paths(
            store, context, "20261207_round", [str(new_target)], source=str(new_src)
        )
    assert not new_target.exists()


def test_pass3_codex_blockers_and_important_contracts(tmp_path, monkeypatch):
    """Covers all Pass 2 Codex findings: concurrent edit rollback safety, settle
    freshness + gapped read cursor, crash-durable two-store commit recovery,
    strict confirm-all, superseded ruling correction, restore trigger, map-rule
    predecessor validation, external_edit provenance, and outer COMMIT rollback."""
    import os
    import sqlite3
    import subprocess
    import sys

    import pytest
    from writekit import invoke

    from expnote.research import annotation_export, discuss_cli
    from expnote.research.decision_store import DecisionStore
    from expnote.research.errors import ResearchError

    client, headers, doc, _source = _setup_web(tmp_path)
    context = open_project("mockid")
    _summary = file_path(context.resolved, doc["file_key"])
    topic_dir = (
        document_dir(context.resolved, context.profile, "discuss")
        / "20261207_round"
    )

    # 1. Blocker 1: publishing never writes a file, so a user file that
    # appears at a new document's path is left as it is.
    concurrent_path = topic_dir / "reports" / "09_concurrent.md"
    concurrent_path.parent.mkdir(parents=True, exist_ok=True)
    src_path = tmp_path / "src_09.md"
    src_path.write_text("# S\n" + AUTHOR + "\nAgent draft.\n", encoding="utf-8")

    real_apply = discussions._apply_one

    def no_file_write(*_args, **_kwargs):
        raise AssertionError("publish wrote a file")

    monkeypatch.setattr(discussions, "_apply_one", no_file_write)
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.publish_paths(
            store,
            context,
            "20261207_round",
            [str(concurrent_path)],
            source=str(src_path),
        )
    concurrent_path.write_text("USER CONCURRENT FILE", encoding="utf-8")
    discussions.prepare_store(context)
    assert concurrent_path.read_text(encoding="utf-8") == "USER CONCURRENT FILE"
    concurrent_path.unlink()
    monkeypatch.setattr(discussions, "_apply_one", real_apply)

    # 2. Blocker 2: settle freshness, ack='upto' without cursor, and gapped since_round.
    with AnnotationStore.open("mockid") as store, store.transaction():
        a1 = discussions.relay_item(store, "20261207_round", "main", "r1 feedback")
        basis = discussions.relay_item(store, "20261207_round", "main", "ok close it")
        a1_row = store.get("annotations", a1["id"])
        cursor1 = a1_row["user_rev"]
        store.reply(
            a1["id"],
            expected_version=a1_row["version_sha256"],
            expected_ann_version=a1_row["version"],
            body="user follow-up after read",
            author_type="user",
            author_id="user",
        )
    # 2a. settle with stale cursor must conflict.
    stale_settle = tmp_path / "stale_settle.yaml"
    stale_settle.write_text(
        f"cursor: {cursor1}\n"
        f"settle:\n  - id: {a1['id']}\n    status: settled\n    basis: {basis['id']}\n",
        encoding="utf-8",
    )
    res_settle = invoke(
        "discuss", "respond", str(stale_settle), "--topic", "20261207_round",
        "--apply", "--json",
    )  # fmt: skip
    assert res_settle.exit_code != 0
    assert json.loads(res_settle.stdout)["error"]["code"] == "CONFLICT"

    # 2b. ack: upto without cursor must be rejected.
    no_cursor = tmp_path / "no_cursor.yaml"
    no_cursor.write_text("ack: upto\n", encoding="utf-8")
    res_nc = invoke(
        "discuss", "respond", str(no_cursor), "--topic", "20261207_round",
        "--apply", "--json",
    )  # fmt: skip
    assert res_nc.exit_code == 2
    assert json.loads(res_nc.stdout)["error"]["code"] == "USAGE_BAD_OPTION"

    # 2c. read --since-round 2 omits unread round-1 items -> cursor must be None.
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.close_round(store, "20261207_round", "done r1")
        discussions.open_round(store, "20261207_round", "terminal")
    r2_resp = client.post(
        f"{P}/topics/20261207_round/comments",
        headers=headers,
        json={"body": "r2 user comment", "kind": "comment"},
    )
    assert r2_resp.status_code == 200
    r2_ann = r2_resp.json()["data"]["annotation"]
    with AnnotationStore.open("mockid") as store:
        r2_read = discussions.read_items(
            store, context, "20261207_round", "main", since_round=2
        )
    assert any(it["id"] == r2_ann["id"] for it in r2_read["items"])
    assert r2_read["cursor"] is None

    # 3. Blocker 3: durable two-store recovery after subprocess kill between commits.
    crash_script = """
import os, sys
from expnote.research.annotation_store import AnnotationStore, atomic_two_store
from expnote.research.decision_store import DecisionStore
from expnote.research import discussions

project_id = sys.argv[1]
with AnnotationStore.open(project_id) as store, DecisionStore.open(project_id) as dec:
    orig_exec = dec.conn.execute
    class CrashConn:
        def __init__(self, real):
            self._real = real
        def execute(self, sql, *a, **kw):
            if str(sql).strip().upper() == "COMMIT":
                os._exit(99)
            return self._real.execute(sql, *a, **kw)
        def __getattr__(self, name):
            return getattr(self._real, name)
    dec.conn = CrashConn(dec.conn)
    with atomic_two_store(store, dec):
        discussions.relay_item(
            store, "20261207_round", "main", "should be rolled back on crash"
        )
        n = dec.max_number() + 1
        dec.insert(
            dict(
                number=n, id=f"D-{n:03d}", title="Crash", date="2026-12-02",
                layer="methodology", decided="Crash", reason="r", plans=[],
                targets=["topic:20261207_round"], supersedes=[], source="cli",
                scope="research", status="proposed",
            ),
            actor="cli",
        )
"""
    with AnnotationStore.open("mockid") as store:
        ann_count_before = len(store.rows("annotations"))
    with DecisionStore.open("mockid") as dec:
        dec_count_before = len(dec.rows())
    proc = subprocess.run(
        [sys.executable, "-c", crash_script, "mockid"],
        env=dict(os.environ),
        check=False,
    )
    assert proc.returncode == 99
    # Reopening either store automatically rolls back the committed annotation!
    with AnnotationStore.open("mockid") as store:
        assert len(store.rows("annotations")) == ann_count_before
    with DecisionStore.open("mockid") as dec:
        assert len(dec.rows()) == dec_count_before

    # 4. Important 1: confirm-all requires expectedTargets list.
    bad_all = client.post(
        f"{P}/topics/20261207_round/confirm-all", headers=headers, json={}
    )
    assert bad_all.status_code == 422

    # 5. Important 2: superseded ruling not in unconfirmed & cannot be corrected.
    with DecisionStore.open("mockid") as dec, dec.transaction():
        d1_no = dec.max_number() + 1
        dec.insert(
            dict(
                number=d1_no, id=f"D-{d1_no:03d}", title="Old", date="2026-12-02",
                layer="methodology", decided="Old ruling", reason="r", plans=[],
                targets=["topic:20261207_round"], supersedes=[], source="cli",
                scope="research", domain="methodology", status="confirmed",
                confirmed_by="agent-for-user",
                authorization="ANN-0001: ok", confirmed_on="2026-12-02",
            ),
            actor="agent",
        )
        d2_no = dec.max_number() + 1
        dec.insert(
            dict(
                number=d2_no, id=f"D-{d2_no:03d}", title="New", date="2026-12-02",
                layer="methodology", decided="New ruling", reason="r", plans=[],
                targets=["topic:20261207_round"], supersedes=[d1_no], source="cli",
                scope="research", domain="methodology", status="confirmed",
                confirmed_by="agent-for-user",
                authorization="ANN-0001: ok", confirmed_on="2026-12-02",
            ),
            actor="agent",
        )
    topic_view = client.get(f"{P}/topics/20261207_round").json()["data"]
    unconf_targets = {u["target"] for u in topic_view["unconfirmed"]}
    assert f"decision:research:{d1_no}" not in unconf_targets
    # Recorded without a review flag: in force, shown as relayed, not queued.
    assert f"decision:research:{d2_no}" not in unconf_targets
    assert any(
        r["target"] == f"decision:research:{d2_no}" and r["review"] == "relayed"
        for r in topic_view["rulings"]
    )
    corr_sup = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": f"decision:research:{d1_no}",
            "state": "corrected",
            "replacement": "cannot correct superseded",
        },
    )
    assert corr_sup.status_code == 409

    # 6. Important 3: restore_rows rejects agent-settled row without valid basis.
    with AnnotationStore.open("mockid") as store:
        exported = {t: store.rows(t) for t in annotation_export.TABLES}
    exported["annotations"].append(
        dict(
            number=999, id="ANN-0999", topic_id="20261207_round", doc_id=None,
            version_seq=None, version_sha256=None, kind="comment", origin="ui",
            author_type="user", author_id="user", status="settled",
            status_by="agent", status_basis=None, visibility="published",
            user_rev=999, anchor_json="{}", body="forged", created_at="2026-12-02",
            updated_at="2026-12-02", published_at="2026-12-02", version=1,
        )
    )
    with pytest.raises(ResearchError) as r_exc:
        with AnnotationStore.memory() as mem, mem.transaction():
            annotation_export.restore_rows(mem, exported)
    assert r_exc.value.code == "USER_ONLY"

    # 7. Important 4: map-rule rejects nonexistent supersedes predecessor.
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.map_apply(
            store,
            context,
            "20261207_round",
            2,
            [{"add": {"kind": "claim", "statement": "Claim 9"}}],
        )
        node_id = store.rows("map_nodes")[-1]["node_id"]
    bad_pred = client.post(
        f"{P}/topics/20261207_round/map/{node_id}/rule",
        headers=headers,
        json={
            "effect": "ruled",
            "title": "Bad pred",
            "decided": "Use X",
            "supersedes": [999999],
        },
    )
    assert bad_pred.status_code == 404
    assert bad_pred.json()["error"]["code"] == "NOT_FOUND"

    # 8. Important 5: an imported comment on canonical v1 is NOT superseded &
    # has a populated FEEDBACK.md anchor.
    copy = tmp_path / "summary_copy.md"
    copy.write_text(
        _summary.read_text(encoding="utf-8") + "\nby user: a note\n", encoding="utf-8"
    )
    import_comments(doc["doc_id"], copy)
    with AnnotationStore.open("mockid") as store:
        r_ext = discussions.read_items(store, context, "20261207_round", "main")
        fb_md = discussions.feedback_markdown(store, "20261207_round").decode("utf-8")
    ext_items = [it for it in r_ext["items"] if it["origin"] == "external_edit"]
    assert ext_items and ext_items[-1]["doc"]["superseded"] is False
    assert "01_summary.md lines " in fb_md
    assert "lines :" not in fb_md

    # 9. Minor: an outer SQLite COMMIT failure via _write leaves no document
    # and no file.
    outer_target = topic_dir / "reports" / "10_outer.md"
    outer_src = tmp_path / "outer.md"
    outer_src.write_text("# Outer\n" + AUTHOR + "\nOuter text.\n", encoding="utf-8")
    real_open = AnnotationStore.open

    def deny_commit_open(pid, **kwargs):
        st = real_open(pid, **kwargs)
        orig_tx = st.transaction

        @contextlib.contextmanager
        def fail_commit_tx():
            with orig_tx():
                yield
                def _deny(action, *_a):
                    if action == sqlite3.SQLITE_TRANSACTION and _a[0] == "COMMIT":
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                st.conn.set_authorizer(_deny)

        st.transaction = fail_commit_tx
        return st

    import contextlib

    monkeypatch.setattr(
        discuss_cli.AnnotationStore, "open", staticmethod(deny_commit_open)
    )
    with pytest.raises(sqlite3.DatabaseError):
        discuss_cli._write(
            "mockid",
            True,
            lambda s, c: discussions.publish_paths(
                s, c, "20261207_round", [str(outer_target)], source=str(outer_src)
            ),
            prepare=False,
        )
    monkeypatch.setattr(discuss_cli.AnnotationStore, "open", staticmethod(real_open))
    assert not outer_target.exists()
    with AnnotationStore.open_for_preview("mockid") as store:
        assert not any(
            d["file_key"].endswith("10_outer.md")
            for d in store.rows("discussion_docs")
        )


def test_pass4_codex_final_edge_cases(tmp_path, monkeypatch):
    """Covers Pass 3 Codex findings: reader never undoes active two-store commit,
    import concurrent create never overwrites/deletes user file, settle.expected_rev
    accepted & checked, self-basis and corrected-relay exports restore cleanly,
    confirm-all has decisions handle, and read --all --since-round preserves cursor."""
    import os
    import subprocess
    import sys
    import time

    import pytest
    from writekit import invoke

    from expnote.research import annotation_export, writeback
    from expnote.research.decision_store import read_store
    from expnote.research.errors import ResearchError

    client, headers, _doc, _source = _setup_web(tmp_path)
    context = open_project("mockid")

    # 1. Blocker 1: concurrent reader waits for paused writer and never undoes commit.
    ready_file = tmp_path / "writer_paused"
    writer_script = """
import pathlib, sys, time
from expnote.research.annotation_store import AnnotationStore, atomic_two_store
from expnote.research.decision_store import DecisionStore
from expnote.research import discussions

project_id, ready_path = sys.argv[1], pathlib.Path(sys.argv[2])
with AnnotationStore.open(project_id) as store, DecisionStore.open(project_id) as dec:
    class PauseConn:
        def __init__(self, real):
            self._real = real
        def execute(self, sql, *a, **kw):
            if str(sql).strip().upper() == "COMMIT":
                ready_path.write_text("paused", encoding="utf-8")
                time.sleep(0.35)
            return self._real.execute(sql, *a, **kw)
        def __getattr__(self, name):
            return getattr(self._real, name)
    dec.conn = PauseConn(dec.conn)
    with atomic_two_store(store, dec):
        discussions.relay_item(
            store, "20261207_round", "main", "must survive concurrent reader"
        )
        n = dec.max_number() + 1
        dec.insert(
            dict(
                number=n, id=f"D-{n:03d}", title="Live", date="2026-12-02",
                layer="methodology", decided="Live", reason="r", plans=[],
                targets=["topic:20261207_round"], supersedes=[], source="cli",
                scope="research", status="proposed",
            ),
            actor="cli",
        )
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", writer_script, "mockid", str(ready_file)],
        env=dict(os.environ),
    )
    deadline = time.monotonic() + 5.0
    while not ready_file.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready_file.exists()
    with read_store("mockid") as dec_snap:
        assert dec_snap is not None
        assert any(r["title"] == "Live" for r in dec_snap.rows())
    assert proc.wait(timeout=5) == 0
    with AnnotationStore.open("mockid") as store:
        assert any(
            a["body"] == "must survive concurrent reader"
            for a in store.rows("annotations")
        )

    # 2. Blocker 2: import never overwrites or deletes concurrently created file.
    imp_src = tmp_path / "imp_src"
    imp_src.mkdir()
    (imp_src / "01_summary.md").write_text("# Imported\nBody.\n", encoding="utf-8")
    imp_dest = (
        document_dir(context.resolved, context.profile, "discuss")
        / "imp-topic"
        / "01_summary.md"
    )
    real_apply = writeback._apply_one

    def create_during_import(ctx, change, **kwargs):
        if change.path == imp_dest:
            imp_dest.parent.mkdir(parents=True, exist_ok=True)
            imp_dest.write_text("CONCURRENT USER IMPORT FILE", encoding="utf-8")
        return real_apply(ctx, change, **kwargs)

    monkeypatch.setattr(discussions, "_apply_one", create_during_import)
    with AnnotationStore.open("mockid") as store:
        plan = discussions.plan_import(store, context, str(imp_src), "imp-topic", "Imp")
    created = []
    with pytest.raises(ResearchError) as imp_exc:
        with AnnotationStore.open("mockid") as store, store.transaction():
            discussions.apply_import(store, context, plan, created)
    assert imp_exc.value.code == "TARGET_EXISTS"
    assert imp_dest.read_text(encoding="utf-8") == "CONCURRENT USER IMPORT FILE"
    assert not any(
        (item[0] if isinstance(item, tuple) else item) == imp_dest for item in created
    )
    monkeypatch.setattr(discussions, "_apply_one", real_apply)

    # 3. Important 3 & 4: settle.expected_rev accepted & checked; self-basis and
    # corrected-relay settlement both restore cleanly.
    c1 = client.post(
        f"{P}/topics/20261207_round/comments",
        headers=headers,
        json={"body": "self-settle me", "kind": "comment"},
    ).json()["data"]["annotation"]
    c2 = client.post(
        f"{P}/topics/20261207_round/comments",
        headers=headers,
        json={"body": "dependent item", "kind": "comment"},
    ).json()["data"]["annotation"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        rel = discussions.relay_item(
            store, "20261207_round", "main", "ok settle dependent"
        )
    # 3a. stale expected_rev on settle must conflict (not USAGE_BAD_OPTION).
    bad_rev = tmp_path / "settle_rev.yaml"
    bad_rev.write_text(
        f"settle:\n  - id: {c1['id']}\n    status: settled\n"
        f"    basis: {c1['id']}\n    expected_rev: {c1['user_rev'] - 1}\n",
        encoding="utf-8",
    )
    res_bad = invoke(
        "discuss", "respond", str(bad_rev), "--topic", "20261207_round",
        "--apply", "--json",
    )  # fmt: skip
    assert res_bad.exit_code != 0
    assert json.loads(res_bad.stdout)["error"]["code"] == "CONFLICT"

    # 3b. valid expected_rev self-basis settle + relay-basis settle succeed.
    ok_settle = tmp_path / "settle_ok.yaml"
    ok_settle.write_text(
        f"settle:\n"
        f"  - id: {c1['id']}\n    status: settled\n"
        f"    basis: {c1['id']}\n    expected_rev: {c1['user_rev']}\n"
        f"  - id: {c2['id']}\n    status: settled\n"
        f"    basis: {rel['id']}\n    expected_rev: {c2['user_rev']}\n",
        encoding="utf-8",
    )
    res_ok = invoke(
        "discuss", "respond", str(ok_settle), "--topic", "20261207_round",
        "--apply", "--json",
    )  # fmt: skip
    assert res_ok.exit_code == 0, res_ok.output

    # Correcting the relay reopens c2 so live DB & export stay valid on restore.
    corr = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": rel["id"],
            "state": "corrected",
            "replacement": "actually do not settle",
        },
    )
    assert corr.status_code == 200, corr.text
    with AnnotationStore.open("mockid") as store:
        assert store.get("annotations", c2["id"])["status"] == "open"
        exported = {t: store.rows(t) for t in annotation_export.TABLES}
    with AnnotationStore.memory() as mem, mem.transaction():
        restored = annotation_export.restore_rows(mem, exported)
        assert restored > 0
        assert mem.get("annotations", c1["id"])["status"] == "settled"
        assert mem.get("annotations", c2["id"])["status"] == "open"

    # 4. Minor 6: read --all --since-round preserves valid cursor when earlier items
    # are already acked.
    with AnnotationStore.open("mockid") as store, store.transaction():
        r1_all = [
            a["id"] for a in store.inbox("main") if a["topic_id"] == "20261207_round"
        ]
        store.ack("main", r1_all)
        discussions.close_round(store, "20261207_round", "r1 done")
        discussions.open_round(store, "20261207_round", "terminal")
    r2_c = client.post(
        f"{P}/topics/20261207_round/comments",
        headers=headers,
        json={"body": "round 2 feedback", "kind": "comment"},
    ).json()["data"]["annotation"]
    with AnnotationStore.open("mockid") as store:
        r_plain = discussions.read_items(
            store, context, "20261207_round", "main", include_all=False, since_round=2
        )
        r_all = discussions.read_items(
            store, context, "20261207_round", "main", include_all=True, since_round=2
        )
    assert r_plain["cursor"] == r2_c["user_rev"]
    assert r_all["cursor"] == r2_c["user_rev"]

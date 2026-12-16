"""Backend A/B of the annotation workflow v2 (docs/design/annotation-workflow-v2.md).

Schema v18 (the nullable `intent` column and the `annotation_outcomes` /
`annotation_reads` tables C and D share), intent on create/update, the
atomic draft-to-ask `send-now` conversion, and publish-request selections:
only the selected drafts publish (notes included), the rest stay in their
draft batch. All content is invented placeholder text; paper stores and
the `mockid` fixture project only -- the parent runs the suite.
"""

import json
import sqlite3

import pytest
from test_batches import World, rows

from expnote.research import annotation_store as st
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

P = "/api/research/projects/mockid/discussions"
REQUEST = {"rewrite": False, "research": False, "note": ""}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def seeded():
    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("round", title="Round")
        store.create_doc(
            "DOC-0001",
            round_id="round",
            doc_kind="report",
            slug="test",
            title="Test",
            file_key="discussions/round/reports/01_test.md",
            sha256="abc",
            report_seq=1,
        )
    return store


def make_drafts(store, specs):
    """One draft batch on the seeded doc; `specs` are (body, category, intent)."""
    with store.transaction():
        batch = store.create_batch("DOC-0001", expected_version="abc", author_id="user")
        anns = [
            store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body=body,
                anchor={"exact": body},
                batch_id=batch["batch_id"],
                category=category,
                intent=intent,
            )
            for body, category, intent in specs
        ]
    return batch["batch_id"], anns


def batch_row(store, batch_id):
    return store.get("review_batches", batch_id)


def ann_row(store, ann_id):
    return store.get("annotations", ann_id)


# ---- schema v18: intent, outcomes, reads ------------------------------------


def test_fresh_store_has_intent_and_the_v2_tables():
    with seeded() as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        columns = {
            r[1]: r[2] for r in store.conn.execute("PRAGMA table_info(annotations)")
        }
        assert columns["intent"] == "TEXT"
        ddl = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='annotations'"
        ).fetchone()[0]
        for intent in st.ANNOTATION_INTENTS:
            assert f"'{intent}'" in ddl
        outcomes = [
            (r[1], r[2], r[5])
            for r in store.conn.execute("PRAGMA table_info(annotation_outcomes)")
        ]
        assert outcomes == [
            ("seq", "INTEGER", 1),
            ("annotation_id", "TEXT", 0),
            ("kind", "TEXT", 0),
            ("note", "TEXT", 0),
            ("target_json", "TEXT", 0),
            ("actor", "TEXT", 0),
            ("created_at", "TEXT", 0),
            ("user_rev", "INTEGER", 0),
        ]
        reads = [
            (r[1], r[2], r[5])
            for r in store.conn.execute("PRAGMA table_info(annotation_reads)")
        ]
        assert reads == [("annotation_id", "TEXT", 1), ("reply_seq", "INTEGER", 0)]
        # C and D reach both tables through the store's own insert/get.
        store.insert(
            "annotation_outcomes",
            {
                "annotation_id": "ANN-x",
                "kind": "answered",
                "note": "done",
                "target_json": "{}",
                "actor": "agent:model-x",
                "created_at": "2026-12-08T00:00:00",
            },
        )
        store.insert("annotation_reads", {"annotation_id": "ANN-x", "reply_seq": 3})
        assert store.get("annotation_outcomes", 1)["kind"] == "answered"
        assert store.get("annotation_reads", "ANN-x")["reply_seq"] == 3


def test_v17_to_v18_is_additive_and_idempotent():
    with seeded() as store:
        _batch_id, anns = make_drafts(store, [("draft body", "read", "research")])
        # Roll the store back to v17 by hand, the way an older file reads.
        store.conn.execute("DROP TRIGGER annotations_published_immutable")
        store.conn.execute("DROP TRIGGER annotations_no_unpublish")
        store.conn.execute("DROP TRIGGER annotations_status_flow")
        store.conn.execute("ALTER TABLE annotations DROP COLUMN intent")
        store.conn.execute("DROP TABLE annotation_outcomes")
        store.conn.execute("DROP TABLE annotation_reads")
        store.meta_set("schema_version", "17")
        assert st._migrate_v17_to_v18(store, record_event=False) is True
        assert store.meta_get("schema_version") == "18"
        # The legacy row reads with no intent; nothing is backfilled.
        assert ann_row(store, anns[0]["id"])["intent"] is None
        assert store.rows("annotation_outcomes") == []
        assert store.rows("annotation_reads") == []
        # The published-immutable trigger covers intent again.
        with store.transaction():
            store.publish_batch(
                anns[0]["batch_id"],
                expected_version=batch_row(store, anns[0]["batch_id"])["version"],
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.conn.execute("UPDATE annotations SET intent='question'")
        store.meta_set("schema_version", "17")
        assert st._migrate_v17_to_v18(store, record_event=False) is True
        assert st._migrate_v17_to_v18(store, record_event=False) is False


def test_intent_on_create_and_draft_edit_and_unknown_intent():
    with seeded() as store:
        _batch_id, anns = make_drafts(store, [("a draft", None, "comment")])
        ann = anns[0]
        assert ann["intent"] == "comment"
        with store.transaction():
            edited = store.edit_draft(
                ann["id"],
                expected_version=ann["version"],
                body="an edited draft",
                anchor={"exact": "an edited draft"},
                intent="research",
            )
        assert (edited["intent"], edited["version"]) == ("research", 2)
        # An edit that omits intent keeps it.
        with store.transaction():
            kept = store.edit_draft(
                ann["id"],
                expected_version=2,
                body="edited again",
                anchor={},
            )
        assert kept["intent"] == "research"
        for bad in ("note", "shout", ""):
            with pytest.raises(ResearchError) as caught:
                st.check_annotation_intent(bad)
            assert caught.value.code == "ANNOTATION_INTENT_UNKNOWN"
        assert st.check_annotation_intent(None) is None
        with pytest.raises(ResearchError) as caught, store.transaction():
            store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body="bad intent",
                anchor={},
                batch_id=batch_row(store, _batch_id)["batch_id"],
                intent="note",
            )
        assert caught.value.code == "ANNOTATION_INTENT_UNKNOWN"


# ---- send-now: a draft becomes an ask, atomically ---------------------------


def test_send_draft_now_converts_leaves_the_batch_and_cleans_it_up():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store,
            [("first draft", "read", "comment"), ("second draft", "read", None)],
        )
        first, second = anns
        before = batch_row(store, batch_id)
        sent = ms.send_draft_now(
            store,
            first["id"],
            expected_version=first["version"],
            expected_batch_version=before["version"],
            expected_sha256="abc",
            body="first draft, asked now",
            intent="question",
        )
        assert sent["visibility"] == "published"
        assert sent["status"] == "open"
        assert sent["ask"] == 1
        assert sent["intent"] == "question"
        assert sent["body"] == "first draft, asked now"
        assert sent["batch_id"] is None
        assert sent["published_at"] is not None
        assert sent["version"] == first["version"] + 1
        # The other draft stays put; the batch version moved once.
        assert ann_row(store, second["id"])["visibility"] == "draft"
        assert ann_row(store, second["id"])["batch_id"] == batch_id
        assert batch_row(store, batch_id)["version"] == before["version"] + 1
        # A retry with the original versions delivers nothing twice.
        with pytest.raises(ResearchError):
            ms.send_draft_now(
                store,
                first["id"],
                expected_version=first["version"],
                expected_batch_version=before["version"],
                expected_sha256="abc",
                intent="question",
            )
        assert ann_row(store, first["id"])["version"] == sent["version"]
        # Sending the last draft out removes the emptied batch.
        second_now = ann_row(store, second["id"])
        ms.send_draft_now(
            store,
            second["id"],
            expected_version=second_now["version"],
            expected_batch_version=batch_row(store, batch_id)["version"],
            expected_sha256="abc",
            intent="question",
        )
        assert store.rows("review_batches") == []
        replacement, _ = make_drafts(store, [("later", "read", None)])
        assert replacement != batch_id


def test_same_text_on_two_versions_keeps_draft_on_the_selected_version():
    with seeded() as store, store.transaction():
        store.add_version("DOC-0001", expected_version="abc", sha256="def")
        store.add_version("DOC-0001", expected_version="def", sha256="abc")
        batch = store.create_batch(
            "DOC-0001",
            expected_version="abc",
            author_id="user",
            version_seq=1,
        )
        args = dict(
            expected_version="abc",
            body="Question",
            anchor={},
            batch_id=batch["batch_id"],
        )
        draft = store.add_annotation("DOC-0001", version_seq=1, **args)
        assert draft["version_seq"] == batch["version_seq"] == 1
        with pytest.raises(ResearchError):
            store.add_annotation("DOC-0001", version_seq=3, **args)


def test_send_now_does_not_reuse_batch_ids_or_collide_after_a_gap():
    with seeded() as store:
        first, [draft] = make_drafts(store, [("first", "read", None)])
        second, _ = make_drafts(store, [("second", "read", None)])
        ms.send_draft_now(
            store,
            draft["id"],
            expected_version=draft["version"],
            expected_batch_version=batch_row(store, first)["version"],
            expected_sha256="abc",
        )
        third, _ = make_drafts(store, [("third", "read", None)])
        assert len({first, second, third}) == 3


def test_send_draft_now_refuses_a_note_and_stale_versions():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store, [("a private note", "note", None), ("a draft", "read", None)]
        )
        note, draft = anns
        batch = batch_row(store, batch_id)
        with pytest.raises(ResearchError):
            ms.send_draft_now(
                store,
                note["id"],
                expected_version=note["version"],
                expected_batch_version=batch["version"],
                expected_sha256="abc",
                intent="question",
            )
        assert ann_row(store, note["id"])["visibility"] == "draft"
        for kwargs in (
            {"expected_version": 99},
            {"expected_batch_version": 99},
            {"expected_sha256": "changed"},
        ):
            call = {
                "expected_version": draft["version"],
                "expected_batch_version": batch["version"],
                "expected_sha256": "abc",
                "intent": "question",
            } | kwargs
            with pytest.raises(ResearchError):
                ms.send_draft_now(store, draft["id"], **call)
            assert ann_row(store, draft["id"])["visibility"] == "draft"
        # Only a question may be sent now; other intents publish as a batch.
        with pytest.raises(ResearchError):
            ms.send_draft_now(
                store,
                draft["id"],
                expected_version=draft["version"],
                expected_batch_version=batch["version"],
                expected_sha256="abc",
                intent="research",
            )
        assert ann_row(store, draft["id"])["visibility"] == "draft"


def test_research_draft_must_use_publish_instead_of_ask():
    with seeded() as store:
        batch, (ann,) = make_drafts(store, [("Research this", "read", "research")])
        with pytest.raises(ResearchError):
            ms.send_draft_now(
                store,
                ann["id"],
                expected_version=ann["version"],
                expected_batch_version=batch_row(store, batch)["version"],
                expected_sha256="abc",
                intent="question",
            )
        assert ann_row(store, ann["id"])["visibility"] == "draft"


# ---- publish selections -------------------------------------------------------


def publish(store, batch_id, counts, selection=None):
    return ms.publish_request(
        store,
        batch_id,
        expected_version=batch_row(store, batch_id)["version"],
        request=dict(REQUEST),
        counts=counts,
        selection=selection,
    )


def test_selection_publishes_only_the_selected_and_preserves_the_rest():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store,
            [
                ("alpha draft", "read", "comment"),
                ("beta draft", "revise", None),
                ("gamma note", "note", None),
                ("delta draft", "read", None),
            ],
        )
        alpha, beta, gamma, delta = anns
        result = publish(
            store,
            batch_id,
            {"send": 2, "notes": 1},
            selection=[
                {
                    "id": alpha["id"],
                    "expectedVersion": alpha["version"],
                    "body": "alpha, edited in the dialog",
                    "intent": "research",
                },
                {
                    "id": beta["id"],
                    "expectedVersion": beta["version"],
                    "intent": "revision",
                },
                {"id": gamma["id"], "expectedVersion": gamma["version"]},
            ],
        )
        sent, notes = result["batches"]
        # The selected send drafts form one per-item request batch; the
        # selected note forms its own, closed at once as the user's notes.
        assert sent["annotations"] == [alpha["id"], beta["id"]]
        assert sent["request"]["perItem"] is True
        assert sent["request"]["rewrite"] is False
        assert (
            json.loads(ms.instruction_row(store, sent["batchId"])["request_json"])[
                "perItem"
            ]
            is True
        )
        assert notes["annotations"] == [gamma["id"]]
        assert notes["state"] == "notes"
        assert result["settled"] == [gamma["id"]]
        # Dialog edits landed with the publish.
        assert ann_row(store, alpha["id"])["body"] == "alpha, edited in the dialog"
        assert ann_row(store, alpha["id"])["intent"] == "research"
        assert ann_row(store, beta["id"])["intent"] == "revision"
        assert ann_row(store, gamma["id"])["status"] == "settled"
        # The unselected draft stays in the original draft batch, bumped.
        remaining = result["remaining"]
        assert remaining["batchId"] == batch_id
        assert remaining["state"] == "draft"
        assert remaining["version"] == batch_row(store, batch_id)["version"]
        assert remaining["annotations"] == [delta["id"]]
        assert ann_row(store, delta["id"])["visibility"] == "draft"
        assert batch_row(store, batch_id)["status"] == "draft"


def test_selection_category_edit_reroutes_the_item():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store, [("meant as a note", "read", None), ("stays a draft", "read", None)]
        )
        first, _second = anns
        result = publish(
            store,
            batch_id,
            {"send": 0, "notes": 1},
            selection=[
                {
                    "id": first["id"],
                    "expectedVersion": first["version"],
                    "category": "note",
                }
            ],
        )
        (notes,) = result["batches"]
        assert notes["annotations"] == [first["id"]]
        assert notes["state"] == "notes"
        row = ann_row(store, first["id"])
        assert (row["category"], row["status"]) == ("note", "settled")
        assert result["remaining"]["annotations"] == [_second["id"]]


def test_note_clears_previous_intent_and_per_item_is_server_owned():
    with seeded() as store:
        batch_id, [ann] = make_drafts(store, [("draft", "read", "question")])
        with store.transaction():
            store.edit_draft(
                ann["id"],
                expected_version=ann["version"],
                body="note",
                anchor={},
                category="note",
            )
        assert ann_row(store, ann["id"])["intent"] is None
        with pytest.raises(ResearchError):
            ms.publish_request(
                store,
                batch_id,
                expected_version=batch_row(store, batch_id)["version"],
                request={**REQUEST, "perItem": True},
                counts={"notes": 1},
            )


def test_selection_refusals_write_nothing():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store, [("alpha", "read", None), ("beta", "read", None)]
        )
        alpha, beta = anns
        with pytest.raises(ResearchError) as caught:
            publish(store, batch_id, {"send": 0, "notes": 0}, selection=[])
        assert caught.value.code == "BATCH_SELECTION_EMPTY"
        with pytest.raises(ResearchError):
            publish(
                store,
                batch_id,
                {"send": 1, "notes": 0},
                selection=[
                    {"id": alpha["id"], "expectedVersion": alpha["version"]},
                    {"id": alpha["id"], "expectedVersion": alpha["version"]},
                ],
            )
        with pytest.raises(ResearchError) as caught:
            publish(
                store,
                batch_id,
                {"send": 1, "notes": 0},
                selection=[{"id": "ANN-missing", "expectedVersion": 1}],
            )
        assert caught.value.code == "BATCH_SELECTION_CHANGED"
        # Whole-batch counts cannot authorize a smaller selection.
        with pytest.raises(ResearchError) as caught:
            publish(
                store,
                batch_id,
                {"send": 2, "notes": 0},
                selection=[{"id": alpha["id"], "expectedVersion": alpha["version"]}],
            )
        assert caught.value.code == "BATCH_DRAFTS_CHANGED"
        # One stale item rolls back the whole publish, edits included.
        before = batch_row(store, batch_id), store.rows("annotation_events")
        with pytest.raises(ResearchError) as caught:
            publish(
                store,
                batch_id,
                {"send": 2, "notes": 0},
                selection=[
                    {
                        "id": alpha["id"],
                        "expectedVersion": alpha["version"],
                        "body": "alpha, edited but rolled back",
                    },
                    {"id": beta["id"], "expectedVersion": 99},
                ],
            )
        assert caught.value.details["changed"] == [beta["id"]]
        assert before == (batch_row(store, batch_id), store.rows("annotation_events"))
        assert ann_row(store, alpha["id"])["body"] == "alpha"
        assert {a["visibility"] for a in store.rows("annotations")} == {"draft"}
        assert ms.instruction_row(store, batch_id) is None


def test_no_selection_keeps_the_old_whole_batch_publish():
    with seeded() as store:
        batch_id, anns = make_drafts(
            store, [("alpha", "read", None), ("beta note", "note", None)]
        )
        result = publish(store, batch_id, {"send": 1, "notes": 1})
        sent, notes = result["batches"]
        assert sent["batchId"] == batch_id
        assert "perItem" not in sent["request"]
        assert notes["annotations"] == [anns[1]["id"]]
        assert "remaining" not in result


# ---- the web handlers ---------------------------------------------------------


def manual_draft(world, body, **extra):
    doc = world.page()
    response = world.client.post(
        P + "/docs/" + doc["doc_id"] + "/drafts",
        headers=world.headers,
        json={
            "expectedSha256": doc["sha256"],
            "body": body,
            "anchor": {"exact": "placeholder"},
            **extra,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def fresh_ann(ann_id):
    return rows("SELECT * FROM annotations WHERE id=?", ann_id)[0]


def fresh_batch(batch_id):
    return rows("SELECT * FROM review_batches WHERE batch_id=?", batch_id)[0]


def test_send_now_endpoint_converts_a_draft_and_refuses_a_note(world):
    created = manual_draft(world, "A placeholder question.", intent="comment")
    assert created["annotation"]["intent"] == "comment"
    note = world.draft("A placeholder note.", category="note")["annotation"]
    ann = fresh_ann(created["annotation"]["id"])
    batch = fresh_batch(ann["batch_id"])
    edited = world.client.patch(
        P + "/annotations/" + ann["id"],
        headers=world.headers,
        json={"expectedVersion": ann["version"], "intent": "question"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["intent"] == "question"
    ann = fresh_ann(ann["id"])
    batch = fresh_batch(ann["batch_id"])
    payload = {
        "expectedVersion": ann["version"],
        "expectedBatchVersion": batch["version"],
        "expectedSha256": ann["version_sha256"],
        "body": "A placeholder question, edited before sending.",
        "intent": "question",
    }
    sent = world.client.post(
        P + "/annotations/" + ann["id"] + "/send-now",
        headers=world.headers,
        json=payload,
    )
    assert sent.status_code == 200, sent.text
    done = sent.json()["data"]["annotation"]
    assert done["ask"] is True
    assert done["address"] and done["anchor"]
    assert done["visibility"] == "published"
    assert done["batch_id"] is None
    # The note is still a draft in the batch, and is refused when sent.
    note_now = fresh_ann(note["id"])
    refused = world.client.post(
        P + "/annotations/" + note["id"] + "/send-now",
        headers=world.headers,
        json={
            "expectedVersion": note_now["version"],
            "expectedBatchVersion": fresh_batch(note_now["batch_id"])["version"],
            "expectedSha256": note_now["version_sha256"],
            "body": "Trying to send a note.",
            "intent": "question",
        },
    )
    assert refused.status_code == 409, refused.text
    assert fresh_ann(note["id"])["visibility"] == "draft"
    # Repeating the send with the original versions delivers nothing twice.
    again = world.client.post(
        P + "/annotations/" + ann["id"] + "/send-now",
        headers=world.headers,
        json=payload,
    )
    assert again.status_code == 409, again.text
    assert fresh_ann(ann["id"])["version"] == done["version"]


def test_recall_over_http_keeps_address_and_rejoins_current_drafts(world, tmp_path):
    from test_methodology_export import applied, second_project

    created = manual_draft(world, "Keep this wording.", intent="comment")
    ann, batch = created["annotation"], created["batch"]
    url = P + "/annotations/" + ann["id"]
    sent = world.client.post(
        url + "/send-now",
        headers=world.headers,
        json={
            "expectedVersion": ann["version"],
            "expectedBatchVersion": batch["version"],
            "expectedSha256": ann["version_sha256"],
        },
    )
    assert sent.status_code == 200, sent.text
    ask = sent.json()["data"]["annotation"]
    sibling = world.draft("Another pending annotation.")
    page = world.page()
    assert next(a for a in page["annotations"] if a["id"] == ask["id"])["canRecall"]
    payload = {
        "expectedVersion": ask["version"],
        "expectedSha256": ask["version_sha256"],
    }

    def recall(data):
        return world.client.post(url + "/recall", headers=world.headers, json=data)

    assert recall({**payload, "expectedSha256": "stale"}).status_code == 409
    assert fresh_ann(ask["id"])["ask"]
    result = recall(payload)
    assert result.status_code == 200, result.text
    restored = result.json()["data"]["annotation"]
    for key in ("id", "address", "body", "anchor", "version_seq"):
        assert restored[key] == ask[key]
    assert restored["visibility"] == "draft" and not restored["ask"]
    assert restored["intent"] == "comment"
    assert restored["batch_id"] == sibling["batch"]["batch_id"]
    assert recall(payload).status_code == 409
    assert world.client.post(
        url + "/reply", headers=world.headers,
        json={"expectedVersion": restored["version"], "body": "Too late."},
    ).status_code == 409
    assert len(world.page()["annotations"]) == 2
    # This draft already had a published record identity. Keep that address
    # usable even when the draft is restored before its next publication.
    bundle = tmp_path / "recalled-bundle"
    applied("export", "--dest", str(bundle))
    project = second_project(tmp_path)
    applied("restore-export", str(bundle), project=project)
    with AnnotationStore.open(project) as store, store.transaction():
        saved = store.get("annotations", restored["id"])
        assert saved["local_no"] == restored["local_no"]
        assert saved["visibility"] == "draft"
        store.conn.execute(
            "INSERT INTO record_aliases(alias,rec_id) VALUES('old-ask',?)",
            (saved["id"],),
        )
        for ref in (saved["id"], restored["address"], "old-ask"):
            with pytest.raises(ResearchError) as missing:
                ms.resolve_id(store, ref)
            assert missing.value.code == "ADDRESS_NOT_FOUND"
        with pytest.raises(ResearchError):
            ms._kind(store, saved["id"])
        batch = store.get("review_batches", saved["batch_id"])
        resent = ms.send_draft_now(
            store,
            saved["id"],
            expected_version=saved["version"],
            expected_sha256=saved["version_sha256"],
            expected_batch_version=batch["version"],
        )
        assert resent["ask"] and resent["local_no"] == saved["local_no"]
        assert ms.resolve_id(store, "old-ask")["id"] == saved["id"]


def test_recall_refuses_an_ask_after_a_reply(world):
    page = world.page()
    response = world.client.post(
        P + "/docs/" + page["doc_id"] + "/asks",
        headers=world.headers,
        json={"expectedSha256": page["sha256"], "body": "Why?",
              "anchor": {"exact": "placeholder"}},
    )
    ask = response.json()["data"]["annotation"]
    url = P + "/annotations/" + ask["id"]
    reply = world.client.post(
        url + "/reply", headers=world.headers,
        json={"expectedVersion": ask["version"], "body": "More context."},
    )
    assert reply.status_code == 200, reply.text
    current = world.page()["annotations"][0]
    assert not current.get("canRecall")
    refused = world.client.post(
        url + "/recall", headers=world.headers,
        json={"expectedVersion": current["version"], "expectedSha256": page["sha256"]},
    )
    assert refused.status_code == 409, refused.text
    assert fresh_ann(ask["id"])["ask"]


def test_publish_selection_over_http(world):
    for body, category in (
        ("Alpha placeholder.", "read"),
        ("Beta placeholder.", "read"),
        ("Gamma placeholder.", "note"),
        ("Delta placeholder.", "read"),
    ):
        created = world.draft(body, category=category)
    batch = created["batch"]
    anns = rows(
        "SELECT * FROM annotations WHERE batch_id=? ORDER BY number",
        batch["batch_id"],
    )
    alpha, _beta, gamma, _delta = anns
    for malformed in (
        {"selection": None, "request": dict(REQUEST)},
        {"selection": [], "byCategory": True},
    ):
        response = world.client.post(
            P + "/batches/" + batch["batch_id"] + "/publish",
            headers=world.headers,
            json={
                "expectedVersion": batch["version"],
                "counts": {"send": 3, "notes": 1},
                **malformed,
            },
        )
        assert response.status_code == 422, response.text
    refused = world.client.post(
        P + "/batches/" + batch["batch_id"] + "/publish",
        headers=world.headers,
        json={
            "expectedVersion": fresh_batch(batch["batch_id"])["version"],
            "request": dict(REQUEST),
            "counts": {"send": 0, "notes": 0},
            "selection": [],
        },
    )
    assert refused.status_code == 422, refused.text
    posted = world.client.post(
        P + "/batches/" + batch["batch_id"] + "/publish",
        headers=world.headers,
        json={
            "expectedVersion": fresh_batch(batch["batch_id"])["version"],
            "request": dict(REQUEST),
            "counts": {"send": 1, "notes": 1},
            "selection": [
                {
                    "id": alpha["id"],
                    "expectedVersion": alpha["version"],
                    "body": "Alpha placeholder, edited in the dialog.",
                    "intent": "research",
                },
                {"id": gamma["id"], "expectedVersion": gamma["version"]},
            ],
        },
    )
    assert posted.status_code == 200, posted.text
    data = posted.json()["data"]
    sent, notes = data["batches"]
    assert sent["annotations"] == [alpha["id"]]
    assert sent["request"]["perItem"] is True
    assert notes["annotations"] == [gamma["id"]]
    assert data["remaining"]["annotations"] == [_beta["id"], _delta["id"]]
    alpha_now = fresh_ann(alpha["id"])
    assert alpha_now["intent"] == "research"
    assert alpha_now["body"] == "Alpha placeholder, edited in the dialog."
    assert {fresh_ann(i)["visibility"] for i in (_beta["id"], _delta["id"])} == {
        "draft"
    }


def test_fresh_ask_rejects_record_only_and_non_question_intents(world):
    doc = world.page()
    for routing in (
        {"category": "note"},
        {"intent": "research"},
        {"intent": "revision"},
    ):
        response = world.client.post(
            P + "/docs/" + doc["doc_id"] + "/asks",
            headers=world.headers,
            json={
                "expectedSha256": doc["sha256"],
                "anchor": {"exact": "placeholder"},
                "body": "Do not send.",
                **routing,
            },
        )
        assert response.status_code == 422, response.text
    assert world.page()["annotations"] == doc["annotations"]

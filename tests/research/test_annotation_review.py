"""Saved annotations are visible to agents at once; "Review complete" hands
them over, and until then the user may still edit or delete them."""

import re
import sqlite3

import pytest
import test_cli_annotations
from fastapi.testclient import TestClient
from legacy_drafts import legacy_draft
from test_batches import AGENT, P, World, inbox, rows, run

from expnote.research import annotation_store
from expnote.research.annotation_export import (
    export_bytes,
    parse_export,
    restore_rows,
)
from expnote.research.annotation_store import AnnotationStore
from expnote.research.web_routes import create_research_app
from expnote.web import create_app
from tests.test_runs_shell import _workspace


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def save(world, body, **extra):
    doc = extra.pop("doc", None) or world.page()
    response = world.client.post(
        f"{P}/docs/{doc['doc_id']}/annotations",
        headers=world.headers,
        json={
            "expectedSha256": doc["sha256"],
            "body": body,
            "anchor": {"exact": "placeholder"},
            **extra,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]


def review(world, items, *, send=None, notes=0, code=200, **request):
    page = world.page()
    response = world.client.post(
        f"{P}/docs/{world.doc['doc_id']}/review",
        headers=world.headers,
        json={
            "versionSeq": items[0]["version_seq"] if items else page["versionSeq"],
            "request": {"rewrite": False, "research": False, "note": "", **request},
            "counts": {
                "send": len(items) if send is None else send,
                "notes": notes,
            },
            "selection": [
                {"id": a["id"], "expectedVersion": a["version"]} for a in items
            ],
        },
    )
    assert response.status_code == code, response.text
    return response.json()


def row(ident):
    return rows("SELECT * FROM annotations WHERE id=?", ident)[0]


def agent_reply(ann, *extra, code=0):
    body = ann["_scratch"] / "reply.md"
    body.write_text("Discussing it.", encoding="utf-8")
    return run(
        "reply", ann["address"], "--body-file", str(body), *AGENT, *extra,
        "--apply", code=code,
    )  # fmt: skip


def saved(world, body="A placeholder comment.", **extra):
    ann = save(world, body, **extra)
    return {**ann, "_scratch": world.scratch}


def test_save_publishes_at_once(world):
    ann = save(world, "Visible now.", category="read", intent="revision")
    stored = row(ann["id"])
    assert stored["visibility"] == "published" and stored["status"] == "open"
    assert stored["batch_id"] is None and stored["intent"] == "revision"
    assert ann["notSent"] and ann["userEditable"]
    assert ann["awaiting"] is None
    assert "source" in ann["anchor"]
    assert rows("SELECT * FROM review_batches") == []
    page = world.page()
    assert [a["notSent"] for a in page["annotations"]] == [True]


def test_note_settles_on_save(world):
    ann = save(world, "My own note.", category="note")
    stored = row(ann["id"])
    assert (stored["status"], stored["status_by"]) == ("settled", "user")
    assert not ann["notSent"] and ann["awaiting"] is None
    assert inbox()["reviewInProgress"] == []


def test_inbox_lists_review_in_progress(world):
    ann = saved(world, "Please look.", intent="question")
    save(world, "A note.", category="note")
    data = run("inbox")["data"]
    [item] = data["reviewInProgress"]
    assert item["addr"] == ann["address"]
    assert item["docRef"] == world.doc["doc_id"]
    assert (item["version"], item["category"], item["intent"]) == (
        1, "read", "question",
    )  # fmt: skip
    assert item["body"] == "Please look." and item["replies"] == []
    assert item["anchor"]["exact"] == "placeholder" and "source" in item["anchor"]
    assert data["batches"] == [] and data["asks"] == []


def test_reply_discusses_without_delivering(world):
    ann = saved(world, intent="question")
    result = agent_reply(ann)["data"]
    assert result["outcome"] is None and not result["pendingUserConfirmation"]
    stored = row(ann["id"])
    assert stored["status"] == "open"
    assert rows("SELECT * FROM annotation_outcomes") == []
    [item] = inbox()["reviewInProgress"]
    assert [r["body"] for r in item["replies"]] == ["Discussing it."]
    assert item["awaiting"] == "user"
    for extra in (["--status", "settled"], ["--status", "answered"]):
        error = agent_reply(ann, *extra, code=5)["error"]
        assert error["code"] == "REVIEW_NOT_COMPLETE"


def test_turn_check_demands_nothing_until_handed_over(world):
    from expnote.research.discuss_turn import unreplied_user_items

    ann = save(world, "Not yet.")
    with AnnotationStore.open_for_preview("mockid") as store:
        assert unreplied_user_items(store, ann["topic_id"]) == []
    review(world, [ann])
    with AnnotationStore.open_for_preview("mockid") as store:
        assert [a["id"] for a in unreplied_user_items(store, ann["topic_id"])] == [
            ann["id"]
        ]


def test_new_version_waits_for_review_complete(world):
    ann = save(world, "Not yet.")
    refused = world.publish(world.doc["doc_id"], "New text.", code=5)
    assert refused["error"]["code"] == "DRAFTS_PENDING"
    assert "Review complete" in refused["error"]["remediation"]
    review(world, [ann], rewrite=True)
    batch = row(ann["id"])["batch_id"]
    assert batch
    world.publish(
        world.doc["doc_id"], "New text.", "--for-batch", batch,
        "--outcome", f"{ann['address']}=answered",
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["note", "ask"])
def test_notes_and_asks_do_not_block_a_new_version(world, kind):
    if kind == "note":
        save(world, "Mine.", category="note")
    else:
        page = world.page()
        response = world.client.post(
            f"{P}/docs/{world.doc['doc_id']}/asks",
            headers=world.headers,
            json={
                "expectedSha256": page["sha256"],
                "body": "Why?",
                "anchor": {"exact": "placeholder"},
            },
        )
        assert response.status_code == 200, response.text
    world.publish(world.doc["doc_id"], "New text.", "--force-unread")


def test_review_complete_makes_the_batch_and_leaves_the_rest(world):
    first = saved(world, "One.", intent="question")
    second = save(world, "Two.")
    agent_reply(first)
    first = world.page()["annotations"][0]
    data = review(world, [first], rewrite=True)["data"]
    [batch] = data["batches"]
    assert batch["state"] == "open" and batch["request"]["perItem"] is True
    assert batch["annotations"] == [first["id"]]
    assert row(second["id"])["batch_id"] is None
    stored = row(first["id"])
    assert stored["status"] == "open" and stored["batch_id"] == batch["batchId"]
    assert batch["progress"]["awaitingAgent"] == 1
    assert [b["batchId"] for b in inbox()["batches"]] == [batch["batchId"]]
    assert [i["body"] for i in inbox()["reviewInProgress"]] == ["Two."]
    again = review(world, [{**first, "version": stored["version"]}], code=409)
    assert again["error"]["code"] == "BATCH_SELECTION_CHANGED"


def test_review_complete_takes_legacy_drafts_too(world):
    page = world.page()
    chosen = legacy_draft(world.doc["doc_id"], page["sha256"], "Old draft one.")
    left = legacy_draft(world.doc["doc_id"], page["sha256"], "Old draft two.")
    new = save(world, "Saved.")
    items = [chosen["annotation"], new]
    data = review(world, items)["data"]
    [batch] = data["batches"]
    assert sorted(batch["annotations"]) == sorted(a["id"] for a in items)
    assert row(chosen["annotation"]["id"])["visibility"] == "published"
    stays = row(left["annotation"]["id"])
    assert stays["visibility"] == "draft"
    assert stays["batch_id"] == left["batch"]["batch_id"]


def patch(world, ann, **body):
    return world.client.patch(
        f"{P}/annotations/{ann['id']}",
        headers=world.headers,
        json={"expectedVersion": ann["version"], **body},
    )


def delete(world, ann, version=None):
    return world.client.request(
        "DELETE",
        f"{P}/annotations/{ann['id']}",
        headers=world.headers,
        json={"expectedVersion": version or ann["version"]},
    )


def test_user_edits_and_deletes_an_unsent_annotation(world):
    ann = save(world, "Typo here.")
    response = patch(world, ann, body="Fixed.", category="note")
    assert response.status_code == 200, response.text
    stored = row(ann["id"])
    assert (stored["body"], stored["category"], stored["status"]) == (
        "Fixed.", "note", "settled",
    )  # fmt: skip
    assert stored["intent"] is None
    stale = patch(world, ann, body="Again.")
    assert stale.status_code == 409, stale.text
    ann = {**ann, "version": stored["version"]}
    response = patch(world, ann, category="read", intent="revision")
    assert response.status_code == 200, response.text
    stored = row(ann["id"])
    assert (stored["status"], stored["intent"]) == ("open", "revision")
    agent_cursor = "INSERT INTO reader_cursors VALUES ('agent',?,0,'x')"
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(agent_cursor, (ann["id"],))
    assert delete(world, ann, stored["version"]).status_code == 200
    assert rows("SELECT * FROM annotations") == []
    assert rows("SELECT * FROM reader_cursors") == []
    assert world.page()["annotations"] == []
    assert save(world, "Next.")["local_no"] == ann["local_no"] + 1


@pytest.mark.parametrize("state", ["replied", "handed"])
def test_answered_or_handed_over_annotations_are_locked(world, state):
    ann = saved(world)
    if state == "replied":
        agent_reply(ann)
    else:
        review(world, [ann])
    fresh = world.page()["annotations"][0]
    assert not fresh["userEditable"]
    for response in (patch(world, fresh, body="Changed."), delete(world, fresh)):
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "ANNOTATION_LOCKED"
    with AnnotationStore.open("mockid") as store:
        for sql in (
            "UPDATE annotations SET body='x' WHERE id=?",
            "DELETE FROM annotations WHERE id=?",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(sql, (ann["id"],))


def test_triggers_keep_identity_and_anchor_frozen(world):
    ann = save(world, "Unsent.")
    with AnnotationStore.open("mockid") as store:
        for column, value in (
            ("anchor_json", "{}"),
            ("author_id", "someone"),
            ("ask", 1),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(
                    f"UPDATE annotations SET {column}=? WHERE id=?", (value, ann["id"])
                )


def test_v25_store_migrates_to_the_new_triggers(tmp_path):
    path = tmp_path / "annotations.sqlite"
    with AnnotationStore.open_at(path):
        pass
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("DROP TRIGGER annotations_published_immutable")
    conn.execute(annotation_store.V20_PUBLISHED_IMMUTABLE_SQL)
    conn.execute("DROP TRIGGER annotations_no_delete_published")
    conn.execute(
        "CREATE TRIGGER annotations_no_delete_published BEFORE DELETE ON "
        "annotations WHEN OLD.visibility = 'published' BEGIN "
        "SELECT RAISE(ABORT, 'published annotation cannot be deleted'); END"
    )
    conn.execute("UPDATE meta SET value='25' WHERE key='schema_version'")
    conn.close()
    with AnnotationStore.open_at(path) as store:
        assert store.meta_get("schema_version") == "30"
        sql = dict(
            store.conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name "
                "IN ('annotations_published_immutable',"
                "'annotations_no_delete_published')"
            ).fetchall()
        )
    assert all("annotation_replies" in s for s in sql.values())
    assert (tmp_path / "annotations.sqlite.v25.bak").is_file()


def test_export_restores_after_a_delete(world):
    ann = save(world, "Gone soon.")
    kept = save(world, "Kept.")
    assert delete(world, ann).status_code == 200
    with AnnotationStore.open_for_preview("mockid") as store:
        raw = export_bytes(store)
    with AnnotationStore.memory() as restored, restored.transaction():
        restore_rows(restored, parse_export(raw))
        assert [a["id"] for a in restored.rows("annotations")] == [kept["id"]]


@pytest.mark.parametrize("intent", ["question", "revision"])
def test_overview_annotation_edit_and_delete_until_replied(tmp_path, intent):
    from test_overview_intent import post, seeded

    cli = test_cli_annotations.World(tmp_path)
    doc = seeded(cli)
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    ann = post(doc, intent=intent).json()["data"]["annotation"]
    assert ann["userEditable"] and not ann["notSent"]
    url = f"{P}/annotations/{ann['id']}"

    edited = client.patch(
        url, headers=headers, json={"expectedVersion": 1, "body": "Reworded."}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["body"] == "Reworded."
    reply = cli.file("reply.md", "Placeholder answer.")
    test_cli_annotations.run(
        "reply", ann["address"], "--body-file", reply, "--agent", "model-x", "--apply"
    )
    refused = client.request(
        "DELETE", url, headers=headers, json={"expectedVersion": 3}
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "ANNOTATION_LOCKED"
    second = post(doc, intent=intent).json()["data"]["annotation"]
    gone = client.request(
        "DELETE",
        f"{P}/annotations/{second['id']}",
        headers=headers,
        json={"expectedVersion": 1},
    )
    assert gone.status_code == 200, gone.text


def test_runs_annotation_edit_and_delete_until_replied(tmp_path):
    from test_runs_doc_annotations import BASE, _annotate, _annotations, _sha

    state = _workspace(tmp_path)
    client = TestClient(
        create_app(tmp_path, state_dir=state, research=False),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    headers = {"X-Expnote-Token": token}
    sha = _sha("# Heading\n\ntext")
    ann = _annotate(client, headers, sha).json()["data"]["annotation"]
    assert ann["userEditable"]
    url = f"{BASE}/annotations/{ann['id']}"
    assert client.patch(url, json={}).status_code == 403

    edited = client.patch(
        url, headers=headers, json={"expectedVersion": 1, "body": "reworded"}
    )
    assert edited.status_code == 200, edited.text
    assert _annotations(client)["annotations"][0]["body"] == "reworded"
    reply = client.post(
        f"{url}/reply", headers=headers, json={"body": "more", "version": 2}
    )
    assert reply.status_code == 200, reply.text
    refused = client.request(
        "DELETE", url, headers=headers, json={"expectedVersion": 3}
    )
    assert refused.status_code == 409, refused.text
    other = _annotate(client, headers, sha).json()["data"]["annotation"]
    gone = client.request(
        "DELETE",
        f"{BASE}/annotations/{other['id']}",
        headers=headers,
        json={"expectedVersion": 1},
    )
    assert gone.status_code == 200, gone.text
    assert [a["id"] for a in _annotations(client)["annotations"]] == [ann["id"]]

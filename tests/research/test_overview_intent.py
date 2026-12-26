"""Overview annotations carry what the user wants (`intent`): a question
(published as an ask), feedback, a revision or research. The agent reads it from
`doc show --annotations`, `inbox` and `doc inbox`. A record-only note
(`category=note`) asks nothing and is on none of its lists."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from test_cli_annotations import World, annotate, doc_row, run, seed_overview

from expnote.research import doc_inbox
from expnote.research.web_routes import create_research_app

URL = "/api/research/projects/mockid/documents/plan/PLAN-900A/annotations"


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def post(doc, **extra):
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    return client.post(
        URL,
        headers={"X-Expnote-Token": app.state.research.write_token},
        json={
            "body": "Placeholder overview remark.",
            "anchor": {"exact": "人写正文"},
            "expectedSha256": doc_row(doc["doc_id"])["current_sha256"],
            **extra,
        },
    )


def seeded(world):
    doc = seed_overview(world)
    run("doc", "record", "PLAN-900A", "--apply")
    return doc


@pytest.mark.parametrize(
    "intent, ask",
    [("question", True), ("revision", False), ("research", False), ("comment", False)],
)
def test_web_intent_reaches_every_agent_read_path(world, intent, ask):
    doc = seeded(world)
    response = post(doc, intent=intent)
    assert response.status_code == 200, response.text
    created = response.json()["data"]["annotation"]
    assert (created["intent"], created["ask"]) == (intent, ask)
    address = created["address"]

    (shown,) = run("doc", "show", "PLAN-900A", "--annotations")["data"]["annotations"]
    assert (shown["intent"], shown["ask"]) == (intent, ask)
    assert shown["anchor"]["exact"] == "人写正文"

    inbox = run("inbox")["data"]
    (item,) = inbox["documentAnnotations"]
    assert (item["address"], item["intent"], item["ask"]) == (address, intent, ask)
    # One listing: an Overview question is not repeated under the methodology asks.
    assert inbox["asks"] == []

    # What `expnote doc inbox --project` lists for the project.
    with world.store() as store:
        (row,) = doc_inbox.project_items(store, "mockid")
    assert (row["intent"], row["ask"]) == (intent, ask)

    # A plain reply answers every kind and takes it off the agent's list.
    reply = world.file("reply.md", "Placeholder answer.")
    run("reply", address, "--body-file", reply, "--agent", "model-x", "--apply")
    assert run("inbox")["data"]["documentAnnotations"] == []
    (shown,) = run("doc", "show", "PLAN-900A", "--annotations")["data"]["annotations"]
    assert [r["body"] for r in shown["replies"]] == ["Placeholder answer."]
    assert shown["status"] == "answered"


def test_web_without_intent_is_unchanged(world):
    doc = seeded(world)
    response = post(doc)
    assert response.status_code == 200, response.text
    created = response.json()["data"]["annotation"]
    assert created["intent"] is None and created["ask"] is False
    (item,) = run("inbox")["data"]["documentAnnotations"]
    assert (item["intent"], item["ask"]) == ("comment", False)


def test_web_refuses_other_intents(world):
    doc = seeded(world)
    for intent in ("nope", "note", "", 1, ["question"]):
        response = post(doc, intent=intent)
        assert response.status_code >= 400, (intent, response.text)
        assert response.json()["error"]["code"] == "USAGE_BAD_VALUE", intent
        assert run("inbox")["data"]["documentAnnotations"] == [], intent


def patch(ident, **body):
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    return client.patch(
        f"/api/research/projects/mockid/discussions/annotations/{ident}",
        headers={"X-Expnote-Token": app.state.research.write_token},
        json=body,
    )


def test_a_record_only_note_asks_nothing_of_the_agent(world):
    doc = seeded(world)
    response = post(doc, category="note")
    assert response.status_code == 200, response.text
    note = response.json()["data"]["annotation"]
    assert (note["category"], note["intent"], note["ask"]) == ("note", None, False)
    assert (note["status"], note["awaiting"], note["awaitingAgents"]) == (
        "settled",
        None,
        [],
    )
    assert note["userEditable"] is True
    assert run("inbox")["data"]["documentAnnotations"] == []
    # Reading the document still shows it, marked as a note.
    (shown,) = run("doc", "show", "PLAN-900A", "--annotations")["data"]["annotations"]
    assert shown["category"] == "note"


def test_a_note_changes_type_until_answered(world):
    doc = seeded(world)
    note = post(doc, category="note").json()["data"]["annotation"]
    sha = doc_row(doc["doc_id"])["current_sha256"]
    fixed = {"body": "Placeholder overview remark.", "expectedSha256": sha}

    def change(version, **routing):
        return patch(note["id"], expectedVersion=version, **fixed, **routing)

    response = change(note["version"], category="read", intent="revision")
    assert response.status_code == 200, response.text
    (item,) = run("inbox")["data"]["documentAnnotations"]
    assert (item["intent"], item["status"]) == ("revision", "open")
    # Not into a question: that is sent as an ask.
    version = item_version(world, note["id"])
    refused = change(version, category="read", intent="question")
    assert refused.json()["error"]["code"] == "USAGE_BAD_OPTION"
    assert change(version, category="note").status_code == 200
    assert run("inbox")["data"]["documentAnnotations"] == []


def item_version(world, ident):
    with world.store() as store:
        return store.get("annotations", ident)["version"]


def test_web_refuses_other_categories(world):
    doc = seeded(world)
    for category in ("dispatch", "revise", "nope", "", 1, ["note"]):
        response = post(doc, category=category)
        assert response.status_code >= 400, (category, response.text)
        assert response.json()["error"]["code"] == "USAGE_BAD_VALUE", category


def test_cli_annotate_takes_the_intent(world):
    seeded(world)
    doc = {"doc_id": run("doc", "record", "PLAN-900A", "--apply")["data"]["docId"]}
    data = annotate(world, doc, **{"--intent": "question"})["data"]
    assert (data["annotation"]["intent"], data["annotation"]["ask"]) == (
        "question",
        True,
    )
    out = annotate(world, doc, code=2, **{"--intent": "note"})
    assert out["error"]["code"] == "USAGE_BAD_VALUE", json.dumps(out)

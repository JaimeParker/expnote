"""Overview annotations carry what the user wants (`intent`): a question
(published as an ask) or a revision request. The agent reads it from `doc show
--annotations`, `inbox` and `doc inbox`."""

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


@pytest.mark.parametrize("intent, ask", [("question", True), ("revision", False)])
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

    # A plain reply answers both kinds and takes it off the agent's list.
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
    for intent in ("comment", "research", "nope", "", 1, ["question"]):
        response = post(doc, intent=intent)
        assert response.status_code >= 400, (intent, response.text)
        assert response.json()["error"]["code"] == "USAGE_BAD_VALUE", intent
        assert run("inbox")["data"]["documentAnnotations"] == [], intent


def test_cli_annotate_takes_the_intent(world):
    seeded(world)
    doc = {"doc_id": run("doc", "record", "PLAN-900A", "--apply")["data"]["docId"]}
    data = annotate(world, doc, **{"--intent": "question"})["data"]
    assert (data["annotation"]["intent"], data["annotation"]["ask"]) == (
        "question",
        True,
    )
    out = annotate(world, doc, code=2, **{"--intent": "research"})
    assert out["error"]["code"] == "USAGE_BAD_VALUE", json.dumps(out)

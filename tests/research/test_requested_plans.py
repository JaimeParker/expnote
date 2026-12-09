"""Plans the user asked for that no record tests or produced yet.

`methodology plan request` without `--tests` records a plan that is no node of
the map; the methodology page lists it under "Plans requested by the user, not
yet linked to a record". The list is read-only. All content is invented
placeholder text; the plan rows are written with SQL because no research index
is needed to read them.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import test_methodology_page as page_tests
import test_plan_loop_gate2 as gate2
from test_discussion_v3 import web
from test_gates import PLAN
from test_methodology_page import AGENT, M, decision, page_words, rows, said, tally
from test_plan_loop_gate1 import m as methodology

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore

world = page_tests.world
plan_world = gate2.world


def request_plan(world, plan_id, *, words="Run the placeholder plan.", **extra):
    """A `plan_links` row as `plan request` writes it."""
    columns = {
        "origin": "user-request",
        "prediction": "",
        "recorded_by": AGENT,
        "recorded_at": "2026-12-08T01:02:03+00:00",
        **extra,
    }
    with world.store() as store, store.transaction():
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES(?,'plan',?,?,?)",
            (
                plan_id,
                f"Placeholder plan {plan_id[-3:]}",
                columns["recorded_at"],
                AGENT,
            ),
        )
        requested = columns["origin"] == "user-request"
        words_id = ms.record_words(store, said(words)) if requested else None
        store.conn.execute(
            "INSERT INTO plan_links(plan_id, origin, prediction, words_id, "
            "recorded_by, recorded_at) VALUES(?,?,?,?,?,?)",
            (
                plan_id,
                columns["origin"],
                columns["prediction"],
                words_id,
                columns["recorded_by"],
                columns["recorded_at"],
            ),
        )
    return plan_id


@pytest.fixture
def plans(world):
    dsn = decision(world)
    listed = request_plan(world, "PLAN-901")
    with_prediction = request_plan(
        world, "PLAN-902", prediction="The invented measure will rise."
    )
    tested = request_plan(world, "PLAN-903")
    with world.store() as store:
        ms.add_link(store, tested, "tests", dsn, by=AGENT)
    unlinked_again = request_plan(world, "PLAN-904")
    with world.store() as store, store.transaction():
        link = ms.add_link(store, unlinked_again, "tests", dsn, by=AGENT)
        store.conn.execute(
            "UPDATE links SET removed_at='2026-12-08T02:00:00+00:00', "
            "removed_by=? WHERE link_id=?",
            (AGENT, link),
        )
    exempt = request_plan(world, "PLAN-905")
    with world.store() as store, store.transaction():
        store.conn.execute(
            "INSERT INTO plan_exemptions(note_id, noted_at) VALUES(?, 'at')", (exempt,)
        )
    methodology = request_plan(
        world, "PLAN-906", origin="methodology", prediction="An invented guess."
    )
    return {
        "listed": [listed, with_prediction, unlinked_again],
        "with_prediction": with_prediction,
        "left_out": [tested, exempt, methodology],
    }


def test_the_page_lists_user_requested_plans_without_a_link(world, plans):
    before = tally()
    page = world.page()
    assert tally() == before, "reading the page writes nothing"
    listed = page["requestedPlans"]
    assert [p["id"] for p in listed] == plans["listed"]
    first = listed[0]
    assert set(first) == {
        "id",
        "title",
        "words",
        "prediction",
        "predictionBy",
        "recordedBy",
        "recordedAt",
    }
    assert first["title"] == "Placeholder plan 901"
    assert first["prediction"] is None and first["predictionBy"] is None
    (words,) = first["words"]
    assert words["kind"] == "quote" and words["quote"] == "Run the placeholder plan."
    predicted = next(p for p in listed if p["id"] == plans["with_prediction"])
    assert predicted["prediction"] == "The invented measure will rise."
    assert predicted["predictionBy"] == predicted["recordedBy"] == AGENT
    # A plan's record page opens from the list.
    for plan in plans["listed"]:
        response = world.client.get(f"{M}/records/{plan}")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["record"]["kind"] == "plan"


def test_a_plan_leaves_the_list_when_a_record_tests_it(world, plans):
    plan = plans["listed"][0]
    dsn = decision(world, title="Another placeholder decision")
    with world.store() as store:
        ms.add_link(store, plan, "tests", dsn, by=AGENT)
    assert plan not in [p["id"] for p in world.page()["requestedPlans"]]


def test_the_list_is_empty_without_requested_plans(world):
    assert world.page()["requestedPlans"] == []
    request_plan(
        world, "PLAN-911", origin="methodology", prediction="An invented guess."
    )
    assert world.page()["requestedPlans"] == []


def test_reading_the_list_writes_no_event_and_no_words(world, plans):
    events = rows("SELECT * FROM record_events")
    words = rows("SELECT * FROM user_words")
    world.page()
    world.page()
    assert rows("SELECT * FROM record_events") == events
    assert rows("SELECT * FROM user_words") == words
    assert page_words() == []


def node(script, env):
    if not shutil.which("node"):
        pytest.skip("node not found")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout


def test_the_page_renders_the_list(world, plans, tmp_path):
    path = tmp_path / "page.json"
    path.write_text(
        json.dumps({"page": {"ok": True, "data": world.page()}, "plans": plans}),
        encoding="utf-8",
    )
    node("requested_plans.mjs", {"PLANS_PAYLOAD": str(path)})


# ---- a plan requested through the command ---------------------------------------

# `plan_world` is the plan-loop world of test_plan_loop_gate2: a plan note in the
# research index.


def test_a_plan_requested_without_tests_is_listed_until_tested(plan_world):
    client, _ = web()
    url = "/api/research/projects/mockid/methodology"
    assert client.get(url).json()["data"]["requestedPlans"] == []
    methodology(
        "plan", "request", PLAN, "--quote", "I want this experiment run.", apply=True
    )
    (listed,) = client.get(url).json()["data"]["requestedPlans"]
    assert listed["id"] == PLAN and listed["title"]
    (words,) = listed["words"]
    assert words["kind"] == "quote" and words["quote"] == "I want this experiment run."
    assert listed["prediction"] is None
    question = methodology(
        "question", "new", "--text", "Does the invented pattern repeat?", apply=True
    )["data"]["question"]["id"]
    with AnnotationStore.open("mockid") as store:
        ms.add_link(store, PLAN, "tests", question, by=AGENT)
    assert client.get(url).json()["data"]["requestedPlans"] == []

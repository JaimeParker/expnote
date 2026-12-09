"""`methodology status` counts the batches that wait for the user's instruction.

All content is invented placeholder text.
"""

import json

import pytest
from test_batches import AGENT, World, old_publish, rows, run

from expnote.research.annotation_store import AnnotationStore


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def batches(*args):
    return run("status", *args)["data"]["batches"]


def test_status_counts_open_instructions_and_uninstructed_batches(world):
    assert batches() == {"open": 0, "uninstructed": 0}
    history = old_publish(world, "Published long ago.")
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE review_batches SET published_at='2000-01-01T00:00:00+00:00' "
            "WHERE batch_id=?",
            (history,),
        )
    # A batch published before the instructions began is history, not waiting.
    assert batches() == {"open": 0, "uninstructed": 0}
    waiting = old_publish(world)
    assert batches() == {"open": 0, "uninstructed": 1}
    world.batch("rewrite", "A comment with an instruction.")
    assert batches() == {"open": 1, "uninstructed": 1}
    shown = [
        {"label": "rewrite", "description": "Rewrite the document", "act": "rewrite"},
    ]
    choice = {
        "question": f"What should I do with {waiting}?",
        "shown": shown,
        "selected": "rewrite",
    }
    run(
        "batch", "instruct", waiting, "--action", "rewrite", "--choice",
        json.dumps(choice), *AGENT, "--apply",
    )  # fmt: skip
    assert batches() == {"open": 2, "uninstructed": 0}
    assert rows("SELECT COUNT(*) AS n FROM review_batches")[0]["n"] == 3

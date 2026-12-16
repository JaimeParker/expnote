"""The waiting Blueprint proposal in the user's methodology queue.

All content is invented placeholder text. A blueprint proposal is a waiting
version, like a proposed Ruling text: it must show in the methodology page's
queue, the project home counts, `next --owner user`, and disappear once the
user approves or rejects it.
"""

from __future__ import annotations

import pytest
from test_methodology_page import AGENT, World, decision, ruling
from writekit import data as cli_data

from expnote.research import methodology_blueprint as bp
from expnote.research import methodology_store as ms

PROPOSAL = {
    "reason": "Invented waiting blueprint reason.",
    "phases": [{"key": "prepare", "title": "Preparation"}],
    "parts": [{"key": "data", "title": "Data"}],
    "steps": [
        {
            "key": "dedup",
            "phase": "prepare",
            "part": "data",
            "title": "Remove duplicates",
            "summary": "Remove duplicate invented records at loading.",
            "scope": "now",
            "records": [],
        }
    ],
    "record_groups": [],
}


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def wait_blueprint(world, reason="Invented waiting blueprint reason.", data=None):
    with world.store() as s:
        return bp.propose_blueprint(
            s, data or PROPOSAL, author=AGENT, reason=reason
        )


def test_waiting_blueprint_proposal_is_in_the_user_queue_and_home(world):
    row = wait_blueprint(world)
    page = world.page()
    queue = page["queue"]
    assert (
        queue["count"],
        queue["blueprintProposals"],
        queue["rulingTexts"],
        queue["openDecisions"],
        queue["reviewDecisions"],
    ) == (1, 1, 0, 0, 0)
    assert queue["items"] == [
        {
            "queueKind": "blueprint-proposal",
            "id": "blueprint",
            "title": "Invented waiting blueprint reason.",
            "revision": 1,
            "versionId": row["version_id"],
            "proposedBy": AGENT,
            "reason": "Invented waiting blueprint reason.",
        }
    ]
    home = world.client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"]["queue"] == {
        "count": 1,
        "blueprintProposals": 1,
        "rulingTexts": 0,
        "openDecisions": 0,
        "reviewDecisions": 0,
    }
    steps = cli_data("next", "--owner", "user")["steps"]
    waiting = [s for s in steps if s["kind"] == "methodology-blueprint-proposal"]
    assert [s["ref"] for s in waiting] == ["blueprint"]
    assert waiting[0]["message"] == "Invented waiting blueprint reason."


def test_blueprint_proposal_joins_the_proposed_ruling_text_queue(world):
    no_reason = {k: v for k, v in PROPOSAL.items() if k != "reason"}
    wait_blueprint(world, reason="", data=no_reason)
    ol = ruling(world)
    open_dsn = decision(world)
    page = world.page()
    queue = page["queue"]
    assert [(i["queueKind"], i["id"]) for i in queue["items"]] == [
        ("blueprint-proposal", "blueprint"),
        ("ruling-text", ol),
        ("decision-open", open_dsn),
    ]
    first = queue["items"][0]
    assert first["title"] == "Blueprint revision 1"
    assert first["reason"] == ""
    assert (
        queue["count"],
        queue["blueprintProposals"],
        queue["rulingTexts"],
        queue["openDecisions"],
        queue["reviewDecisions"],
    ) == (3, 1, 1, 1, 0)
    with world.store() as s:
        words_id = ms.record_words(
            s, ms.quoted("Reject the invented blueprint.", relayed_by=AGENT)
        )
        bp.reject_blueprint(s, first["versionId"], words_id=words_id)
    after = world.page()["queue"]
    assert after["blueprintProposals"] == 0
    assert after["count"] == 2
    assert all(i["queueKind"] != "blueprint-proposal" for i in after["items"])

"""Delegated confirmation: the user's standing permission for an agent to
confirm the items it records with `adds`, instead of queueing them.

All content is invented placeholder text.
"""

import json
import sqlite3

import pytest
from old_schema import as_v30
from test_discussion_v3 import (
    P,
    _relay_state,
    _restating_ruling,
    _user_typed_ruling,
    imported,
    web,
)
from test_discussions import command, respond_fixture
from writekit import invoke

from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)

WORDS = "you may confirm the wording yourself from now on"


def _on(words=WORDS):
    return command("review", "delegate", "--on", "--authorized-by", words, "--apply")


def _record_all(tmp_path):
    """Relayed words, a ruling on other relayed words and a relayed answer,
    each written with an `adds` note."""
    respond_fixture(
        tmp_path,
        {
            "relayed": [
                {"quote": "a remark about the cache", "adds": "files it under toy"},
                {"quote": "never overwrite an archived response"},
            ],
            "rulings": [
                {
                    "title": "No overwrite",
                    "decided": "The archive never overwrites a stored response.",
                    "basis": "relayed[1]",
                    "category": "constraint",
                    "adds": "says stored",
                }
            ],
            "decisions": [
                {
                    "question": "Which eviction policy?",
                    "options": [
                        {"label": "LRU", "description": "least recently used"},
                        {"label": "LFU", "description": "least frequently used"},
                    ],
                    "answer": {
                        "option": "LRU",
                        "quote": "go with LRU",
                        "adds": "applies it to every cache",
                    },
                }
            ],
        },
    )
    rulings = command("rulings")["data"]["items"]
    dq = command("decision", "list", "--status", "all")["data"]["items"][-1]
    return rulings[-1], dq


def _targets(items):
    return {i["target"] for i in items}


# ---------------------------------------------------------------- the setting


def test_only_the_user_switches_it(tmp_path):
    imported(tmp_path)
    assert command("read", "--all")["data"]["reviewDelegation"]["on"] is False
    missing = command("review", "delegate", "--on", "--apply", code=7)["error"]
    assert missing["code"] == "USER_ONLY" and missing["remediation"]
    blank = command(
        "review", "delegate", "--on", "--authorized-by", "  ", "--apply", code=7
    )
    assert blank["error"]["code"] == "USER_ONLY"
    neither = command("review", "delegate", "--authorized-by", WORDS, code=2)
    assert neither["error"]["code"] == "USAGE_BAD_OPTION"
    dry = command("review", "delegate", "--on", "--authorized-by", WORDS, code=4)
    assert dry["data"]["dryRun"] and dry["data"]["reviewDelegation"]["on"]
    assert command("read", "--all")["data"]["reviewDelegation"]["on"] is False
    setting = _on()["data"]["reviewDelegation"]
    assert (setting["on"], setting["setBy"], setting["words"]) == (
        True,
        "agent-for-user",
        WORDS,
    )
    off = command(
        "review", "delegate", "--off", "--authorized-by", "ask me again",
        "--apply",
    )["data"]["reviewDelegation"]  # fmt: skip
    assert off["on"] is False and off["words"] == "ask me again"
    with AnnotationStore.open("mockid") as store:
        rows = store.rows("review_delegation")
        events = [
            e
            for e in store.rows("annotation_events")
            if e["entity_type"] == "review-delegation"
        ]
    assert [(r["enabled"], r["set_by"]) for r in rows] == [
        (1, "agent-for-user"),
        (0, "agent-for-user"),
    ]
    assert [(e["action"], e["actor"]) for e in events] == [
        ("on", "agent-for-user"),
        ("off", "agent-for-user"),
    ]
    assert WORDS in events[0]["after"]


def test_the_web_switch(tmp_path):
    imported(tmp_path)
    client, headers = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    assert data["review_delegation"]["on"] is False and data["delegated"] == []
    bad = client.post(f"{P}/review-delegation", headers=headers, json={"on": "yes"})
    assert bad.status_code == 422, bad.text
    unauthorized = client.post(f"{P}/review-delegation", json={"on": True})
    assert unauthorized.status_code in (401, 403)
    done = client.post(f"{P}/review-delegation", headers=headers, json={"on": True})
    assert done.status_code == 200, done.text
    setting = client.get(f"{P}/topics/toy").json()["data"]["review_delegation"]
    assert (setting["on"], setting["setBy"], setting["words"]) == (
        True,
        "user-ui",
        None,
    )
    with AnnotationStore.open("mockid") as store:
        (event,) = [
            e
            for e in store.rows("annotation_events")
            if e["entity_type"] == "review-delegation"
        ]
    assert (event["action"], event["actor"]) == ("on", "gui")
    client.post(f"{P}/review-delegation", headers=headers, json={"on": False})
    assert command("read", "--all")["data"]["reviewDelegation"]["on"] is False


# ---------------------------------------------------------------- off, on


def test_off_items_with_adds_wait_in_the_queue(tmp_path):
    imported(tmp_path)
    ruling, dq = _record_all(tmp_path)
    queue = command("review", "list")["data"]["items"]
    assert {(i["kind"], i["adds"]) for i in queue} == {
        ("relayed-words", "files it under toy"),
        ("ruling", "says stored"),
        ("decision-answer", "applies it to every cache"),
    }
    assert ruling["review"] == "relayed-unreviewed" and ruling["needsReview"]
    assert dq["answer"]["review"] == "relayed-unreviewed"
    assert command("review", "list", "--delegated")["data"]["items"] == []
    assert len(command("read", "--all")["data"]["unconfirmed"]) == 3


def test_on_items_are_confirmed_for_the_user_and_listed_apart(tmp_path):
    imported(tmp_path)
    _on()
    ruling, dq = _record_all(tmp_path)
    # Not awaiting review anywhere.
    assert command("review", "list")["data"]["items"] == []
    read = command("read", "--all")["data"]
    assert read["unconfirmed"] == [] and read["unreviewedRulings"] == []
    assert read["reviewDelegation"]["on"] is True
    # A recorded state of its own, distinct from the user's own review.
    assert ruling["review"] == "relayed-delegated" and not ruling["needsReview"]
    assert "standing permission" in ruling["reviewLabel"]
    assert ruling["adds"] == "says stored"
    assert dq["answer"]["review"] == "relayed-delegated"
    assert dq["answer"]["adds"] == "applies it to every cache"
    assert not dq["answer"]["needsReview"]
    # Listed apart, with the words, the note and the permission they rest on.
    listed = command("review", "list", "--delegated")["data"]
    items = {i["kind"]: i for i in listed["items"]}
    assert set(items) == {"relayed-words", "ruling", "decision-answer"}
    assert items["ruling"]["quote"] == "never overwrite an archived response"
    assert items["ruling"]["mergedRelay"] == ruling["basisId"]
    assert items["relayed-words"]["adds"] == "files it under toy"
    assert items["decision-answer"]["quote"] == "go with LRU"
    assert {i["authorizedBy"] for i in listed["items"]} == {WORDS}
    assert [i["at"] for i in listed["items"]] == sorted(
        (i["at"] for i in listed["items"]), reverse=True
    )
    # The page: no queue, nothing counted for the user, the list apart.
    client, _ = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    assert data["unconfirmed"] == [] and data["unconfirmed_count"] == 0
    assert data["needs_you"]["toConfirm"] == 0
    assert _targets(data["delegated"]) == _targets(listed["items"])
    assert all(i["agentAddedHtml"] for i in data["delegated"])
    home = client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"]["topics"][0]["toConfirm"] == 0
    # A brief written now has nothing to confirm; the turn check is unaffected.
    brief = tmp_path / "brief.md"
    brief.write_text("Recorded three items.\n")
    written = command(
        "brief", "--body-file", str(brief), "--model", "m", "--apply"
    )["data"]["brief"]  # fmt: skip
    assert written["toConfirm"] == []
    findings = json.loads(invoke("discuss", "turn", "check", "--json").stdout)
    assert not any(
        t in json.dumps(f)
        for f in findings["data"]["findings"]
        for t in _targets(listed["items"])
    )


def test_relay_and_respond_report_what_was_confirmed_for_the_user(tmp_path):
    imported(tmp_path)
    _on()
    relayed = command(
        "relay", "--quote", "keep the toy small", "--adds", "says small",
        "--apply",
    )["data"]  # fmt: skip
    assert relayed["needsReview"] is False and relayed["confirmedForUser"] is True
    plain = command("relay", "--quote", "and fast", "--apply")["data"]
    assert plain["needsReview"] is False and plain["confirmedForUser"] is False
    written = respond_fixture(
        tmp_path,
        {"relayed": [{"quote": "use a ring buffer", "adds": "for every cache"}]},
    )["data"]["written"]
    assert written["confirmedForUser"] == written["relayed"]


def test_switching_on_leaves_the_queue_alone(tmp_path):
    imported(tmp_path)
    ruling, dq = _record_all(tmp_path)
    before = _targets(command("review", "list")["data"]["items"])
    _on()
    assert _targets(command("review", "list")["data"]["items"]) == before
    assert command("review", "list", "--delegated")["data"]["items"] == []
    # The user confirms the waiting items in one action.
    client, headers = web()
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    done = client.post(
        f"{P}/topics/toy/confirm-all",
        headers=headers,
        json={"expectedTargets": [u["target"] for u in queue]},
    )
    assert done.status_code == 200, done.text
    assert command("review", "list")["data"]["items"] == []


def test_switching_off_queues_new_items_again(tmp_path):
    imported(tmp_path)
    _on()
    first = command(
        "relay", "--quote", "first remark", "--adds", "a", "--apply"
    )["data"]["annotation"]  # fmt: skip
    command("review", "delegate", "--off", "--authorized-by", "stop", "--apply")
    second = command(
        "relay", "--quote", "second remark", "--adds", "b", "--apply"
    )["data"]["annotation"]  # fmt: skip
    assert _targets(command("review", "list")["data"]["items"]) == {second["id"]}
    # What was confirmed under the permission stays so.
    assert _targets(command("review", "list", "--delegated")["data"]["items"]) == {
        first["id"]
    }


def test_what_still_waits_for_the_user_under_delegation(tmp_path):
    """Replacing a ruling the user typed, and an agent's explicit flag, stay
    in the queue."""
    imported(tmp_path)
    client, headers = web()
    user_rule = _user_typed_ruling(tmp_path, client, headers)
    _on()
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "use B instead"}],
            "rulings": [
                {
                    "title": "Agent rule",
                    "decided": "Use B.",
                    "basis": "relayed[0]",
                    "supersedes": [user_rule["id"]],
                    "adds": "for every cache",
                }
            ],
        },
    )
    (item,) = command("review", "list")["data"]["items"]
    assert item["kind"] == "ruling" and item["adds"] == "for every cache"
    plain = _restating_ruling(tmp_path, title="Second")
    command("review", "flag", plain["id"], "--adds", "the word stored", "--apply")
    assert plain["target"] in _targets(command("review", "list")["data"]["items"])
    assert command("review", "list", "--delegated")["data"]["items"] == []


def test_a_reword_with_a_note_is_confirmed_for_the_user(tmp_path):
    imported(tmp_path)
    plain = _restating_ruling(tmp_path)
    _on()
    out = command(
        "ruling", "reword", plain["id"], "--decided", "Never overwrite.",
        "--why", "shorter", "--adds", "drops the archive", "--apply",
    )["data"]["reworded"][0]  # fmt: skip
    assert out["flag"] == "confirmed-for-user"
    assert command("review", "list")["data"]["items"] == []
    (item,) = command("review", "list", "--delegated")["data"]["items"]
    assert (item["target"], item["adds"]) == (plain["target"], "drops the archive")


# ---------------------------------------------------------------- afterwards


def _rejected_effects(tmp_path, delegated):
    imported(tmp_path)
    if delegated:
        _on()
    ruling, dq = _record_all(tmp_path)
    client, headers = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    listed = data["delegated"] if delegated else data["unconfirmed"]
    targets = [i["target"] for i in listed]
    assert {ruling["target"], f"dq:{dq['id']}"} <= set(targets)
    for target in (ruling["target"], f"dq:{dq['id']}"):
        response = client.post(
            f"{P}/confirmations",
            headers=headers,
            json={"target": target, "state": "rejected"},
        )
        assert response.status_code == 200, response.text
    history = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    answer = next(
        d
        for d in command("decision", "list", "--status", "all")["data"]["items"]
        if d["id"] == dq["id"]
    )
    data = client.get(f"{P}/topics/toy").json()["data"]
    return dict(
        ruling=(history[ruling["id"]]["review"], history[ruling["id"]]["inForce"]),
        words=_relay_state(ruling["basisId"])[0],
        answer=(answer["status"], answer["answer"]),
        left=sorted(
            i.get("queueKind") or i["kind"]
            for i in data["delegated"] + data["unconfirmed"]
        ),
    )


@pytest.mark.parametrize("delegated", [False, True])
def test_reject_afterwards_has_the_queues_effect(tmp_path, delegated):
    assert _rejected_effects(tmp_path, delegated) == dict(
        ruling=("rejected", False),
        words="corrected",
        answer=("open", None),
        left=["relayed-words"],
    )


def test_the_user_puts_an_item_back_in_the_queue(tmp_path):
    imported(tmp_path)
    _on()
    ruling, dq = _record_all(tmp_path)
    client, headers = web()
    plain = _restating_ruling(tmp_path, title="Plain")
    refused = client.post(
        f"{P}/review-flags", headers=headers, json={"target": plain["target"]}
    )
    assert refused.status_code == 422, refused.text
    done = client.post(
        f"{P}/review-flags", headers=headers, json={"target": ruling["target"]}
    )
    assert done.status_code == 200, done.text
    (item,) = command("review", "list")["data"]["items"]
    assert (item["target"], item["adds"]) == (ruling["target"], "says stored")
    data = client.get(f"{P}/topics/toy").json()["data"]
    assert ruling["target"] not in _targets(data["delegated"])
    assert command("rulings")["data"]["items"][-2]["review"] == "relayed-unreviewed"
    # The user confirming a listed item takes it off the list.
    answer = f"dq:{dq['id']}"
    client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": answer, "state": "confirmed"},
    )
    data = client.get(f"{P}/topics/toy").json()["data"]
    assert answer not in _targets(data["delegated"])
    again = client.post(f"{P}/review-flags", headers=headers, json={"target": answer})
    assert again.status_code == 409, again.text


# ---------------------------------------------------------------- migration


def test_v11_store_keeps_its_queue(tmp_path):
    imported(tmp_path)
    command("relay", "--quote", "a remark", "--adds", "a note", "--apply")
    path = store_path("mockid")
    as_v30(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE review_delegation")
        conn.execute("ALTER TABLE review_flags DROP COLUMN delegated_at")
        conn.execute("ALTER TABLE review_flags DROP COLUMN delegation")
        conn.execute("UPDATE meta SET value='11' WHERE key='schema_version'")
        conn.row_factory = sqlite3.Row
        flags = [dict(r) for r in conn.execute("SELECT * FROM review_flags")]
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        rows = store.rows("review_flags")
        assert [{k: r[k] for k in flags[0]} for r in rows] == flags
        assert all(r["delegated_at"] is None for r in rows)
        assert store.rows("review_delegation") == []
    assert path.with_name("annotations.sqlite.v11.bak").is_file()
    (item,) = command("review", "list")["data"]["items"]
    assert item["adds"] == "a note"
    assert command("read", "--all")["data"]["reviewDelegation"]["on"] is False


# ---------------------------------------------------------------- page (node)


def test_the_topic_page_shows_no_delegated_items(tmp_path):
    from test_decisions_glossary import _node

    imported(tmp_path)
    client, headers = web()
    command(
        "review", "delegate", "--on", "--authorized-by", WORDS, "--apply"
    )  # fmt: skip
    ruling, _ = _record_all(tmp_path)
    on = client.get(f"{P}/topics/toy").json()
    command("review", "delegate", "--off", "--authorized-by", "stop", "--apply")
    command("relay", "--quote", "one more remark", "--adds", "a note", "--apply")
    off = client.get(f"{P}/topics/toy").json()
    assert on["data"]["unconfirmed"] == [] and len(off["data"]["unconfirmed"]) == 1
    payload = {
        "on": on,
        "off": off,
        "expect": {
            "words": WORDS,
            "ruling": ruling["target"],
            "order": [i["target"] for i in on["data"]["delegated"]],
        },
    }
    path = tmp_path / "delegation.json"
    path.write_text(json.dumps(payload))
    _node("review_delegation_page.mjs", {"DELEGATION_PAYLOAD": str(path)})


def test_a_reviewed_item_is_no_longer_marked_as_delegated(tmp_path):
    """A row queued by a writer that kept the delegation mark (code of schema
    11 flags without clearing it) loses the mark when the user reviews it."""
    imported(tmp_path)
    _on()
    ann = command(
        "relay", "--quote", "a remark", "--adds", "a note", "--apply"
    )["data"]["annotation"]  # fmt: skip
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(
            "UPDATE review_flags SET needs_review=1 WHERE target=?", (ann["id"],)
        )
    assert _targets(command("review", "list")["data"]["items"]) == {ann["id"]}
    assert command("review", "list", "--delegated")["data"]["items"] == []
    client, headers = web()
    done = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": ann["id"], "state": "confirmed"},
    )
    assert done.status_code == 200, done.text
    with AnnotationStore.open("mockid") as store:
        row = store.get("review_flags", ann["id"])
    assert (row["needs_review"], row["delegated_at"]) == (0, None)
    assert command("review", "list", "--delegated")["data"]["items"] == []


def test_a_queued_item_reworded_with_a_note_stays_queued(tmp_path):
    imported(tmp_path)
    flagged = _restating_ruling(tmp_path, adds="an extra scope")
    _on()
    out = command(
        "ruling", "reword", flagged["id"], "--decided", "Never overwrite.",
        "--why", "shorter", "--adds", "a narrower scope", "--apply",
    )["data"]["reworded"][0]  # fmt: skip
    assert out["flag"] == "set"
    (item,) = command("review", "list")["data"]["items"]
    assert (item["target"], item["adds"]) == (flagged["target"], "a narrower scope")
    assert command("review", "list", "--delegated")["data"]["items"] == []

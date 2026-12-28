"""The end of an agent turn on the page: ask-back and decision threads, briefs,
items marked as handled, replies to many items, the turn check and the v8 -> v9
store migration.

All content is invented placeholder text.
"""

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
import yaml
from old_schema import as_v30
from test_discussion_v3 import AUTHOR, P, imported, topic_root, web, write
from test_discussions import command, respond_fixture

from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)

OPTIONS = [
    {"label": "Weekly", "description": "one wave a week"},
    {"label": "Monthly", "description": "one wave a month"},
]
HOME = "/api/research/projects/mockid/home"


def _decision(tmp_path, question="How often should the survey run?"):
    respond_fixture(
        tmp_path, {"decisions": [{"question": question, "options": OPTIONS}]}
    )
    return command("decision", "list")["data"]["items"][-1]


def _topic(client):
    return client.get(f"{P}/topics/toy").json()["data"]


def _home_entry(client):
    return client.get(HOME).json()["data"]["methodology"]["topics"][0]


def _ask_back(client, headers, ident, text):
    response = client.post(
        f"{P}/topics/toy/decisions/{ident}/ask-back",
        headers=headers,
        json={"text": text},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]


def _answer(client, headers, ident, *, option=None, text=None):
    response = client.post(
        f"{P}/topics/toy/decisions/{ident}/answer",
        headers=headers,
        json={"option": option, "text": text},
    )
    assert response.status_code == 200, response.text


def _comment(client, headers, body, round_no):
    response = client.post(
        f"{P}/topics/toy/comments",
        headers=headers,
        json={"body": body, "target": f"round:{round_no}"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]["id"]


def _codes(warnings):
    return {w["code"] for w in warnings}


# ---------------------------------------------------------------- gap 1: ask back


def test_ask_back_keeps_the_decision_open_and_waiting_for_the_agent(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    client, headers = web()
    assert _topic(client)["needs_you"]["decisions"] == [dq["id"]]
    assert _home_entry(client)["undecided"] == 1
    ann = _ask_back(client, headers, dq["id"], "What does one wave cost?")
    assert ann["target"] == f"dq:{dq['id']}" and ann["origin"] == "ui"
    topic = _topic(client)
    (view,) = [d for d in topic["decisions"] if d["id"] == dq["id"]]
    assert view["status"] == "open" and view["turn"] == "waiting-for-agent"
    assert [(e["kind"], e["author"], e["body"]) for e in view["thread"]] == [
        ("ask-back", "user", "What does one wave cost?")
    ]
    # Waiting for the agent: not counted as the user's work anywhere.
    assert topic["needs_you"]["decisions"] == []
    assert topic["waiting_for_agent"]["decisions"] == [dq["id"]]
    entry = _home_entry(client)
    assert entry["undecided"] == 0 and entry["waitingForAgent"] >= 1
    # read delivers it like any user item, with the decision visible.
    read = command("read")["data"]
    item = next(i for i in read["items"] if i["id"] == ann["id"])
    assert item["decision"]["id"] == dq["id"] and item["awaiting"] == "agent"
    assert read["openDecisions"][0]["turn"] == "waiting-for-agent"
    # The agent replies under the decision: the ask-back is answered.
    respond_fixture(
        tmp_path,
        {
            "cursor": read["cursor"],
            "replies": [{"to": dq["id"], "body": "About a tenth of the budget."}],
        },
    )
    view = next(d for d in _topic(client)["decisions"] if d["id"] == dq["id"])
    assert view["turn"] == "needs-you"
    assert [e["kind"] for e in view["thread"]] == ["ask-back", "reply"]
    assert view["thread"][1]["to"] == [ann["id"]]
    assert _topic(client)["needs_you"]["decisions"] == [dq["id"]]
    decisions_md = (topic_root("toy").parent / "_expnote/DECISIONS.md").read_text()
    assert "You asked back" in decisions_md and "About a tenth" in decisions_md
    # Asking back on an answered decision is refused.
    _answer(client, headers, dq["id"], option="Weekly")
    refused = client.post(
        f"{P}/topics/toy/decisions/{dq['id']}/ask-back",
        headers=headers,
        json={"text": "and now?"},
    )
    assert refused.status_code >= 400
    assert refused.json()["error"]["remediation"]


def test_reply_to_an_ask_back_id_and_under_an_answered_decision(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    client, headers = web()
    ann = _ask_back(client, headers, dq["id"], "Which panel size?")
    respond_fixture(tmp_path, {"replies": [{"to": ann["id"], "body": "Two hundred."}]})
    view = next(d for d in _topic(client)["decisions"] if d["id"] == dq["id"])
    assert view["turn"] == "needs-you"
    _answer(client, headers, dq["id"], option="Monthly")
    # A reply under an answered decision (no ask-back waits): stored in the thread.
    done = respond_fixture(
        tmp_path, {"replies": [{"to": dq["id"], "body": "Recorded; noted the cost."}]}
    )["data"]
    assert done["written"]["replies"] == [
        {"to": dq["id"], "via": dq["id"], "askBacks": []}
    ]
    answered = next(
        d
        for d in _topic(client)["decisions"]
        if d["id"] == dq["id"] and d["status"] == "answered"
    )
    assert [e["kind"] for e in answered["thread"]][-1] == "reply"
    assert answered["thread"][-1]["body"] == "Recorded; noted the cost."
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute("UPDATE decision_thread SET body='x'")


def test_reopen_a_decision_answered_with_a_question(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    client, headers = web()
    _answer(client, headers, dq["id"], text="Does monthly lose late replies?")
    args = ("decision", "reopen", dq["id"], "--reason", "the answer is a question")
    dry = command(*args, "--reply", "Few: see 18.", code=4)["data"]
    assert dry["dryRun"] and dry["decision"]["status"] == "open"
    assert (
        command("decision", "list", "--status", "all")["data"]["items"][0]["status"]
        == "answered"
    )
    done = command(*args, "--reply", "Few: see 18.", "--model", "m", "--apply")["data"]
    assert done["previousAnswer"]["text"] == "Does monthly lose late replies?"
    view = next(d for d in _topic(client)["decisions"] if d["id"] == dq["id"])
    assert view["status"] == "open" and view["answer"] is None
    kinds = [(e["kind"], e["author"]) for e in view["thread"]]
    assert kinds == [("previous-answer", "user"), ("reply", "agent")]
    assert view["thread"][0]["body"] == "Does monthly lose late replies?"
    assert view["thread"][0]["reason"] == "the answer is a question"
    assert view["turn"] == "needs-you"
    with AnnotationStore.open("mockid") as store:
        event = [
            e
            for e in store.rows("annotation_events")
            if e["entity_id"] == dq["id"] and e["action"] == "reopen"
        ][-1]
    assert event["actor"] == "agent"
    assert json.loads(event["after"])["reason"] == "the answer is a question"
    # Without a reply the kept answer is the last entry: waiting for the agent.
    dq2 = _decision(tmp_path, "Which region first?")
    _answer(client, headers, dq2["id"], text="what regions are there?")
    command("decision", "reopen", dq2["id"], "--reason", "question", "--apply")
    view = next(d for d in _topic(client)["decisions"] if d["id"] == dq2["id"])
    assert view["turn"] == "waiting-for-agent"
    # Refusals: not answered; a ruling in force made from the answer.
    error = command(*args, "--apply", code=5)["error"]
    assert error["code"] == "CONFLICT" and error["remediation"]
    dq3 = _decision(tmp_path, "Store the raw answers?")
    _answer(client, headers, dq3["id"], option="Weekly")
    command("decision", "rule", dq3["id"], "--title", "Raw answers", "--apply")
    error = command(
        "decision", "reopen", dq3["id"], "--reason", "r", "--apply", code=5
    )["error"]
    assert error["code"] == "DECISION_RULED" and "supersede" in error["remediation"]


# ---------------------------------------------------------------- gap 2: briefs


def _publish(name, text):
    path = write(topic_root("toy") / name, text)
    command("publish", str(path), "--apply")


def test_briefs_record_documents_and_open_decisions(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    _publish("reports/19_gamma.md", "# Gamma\n\n" + AUTHOR + "\n## 1 Part\n\nG.\n")
    body = (
        "Found that $x_i$ is the wave index.\n- One\n- Two\nSee report 19."
        "\n\n**Results**\n- First result\n- Second result"
        "\n\n**Caveats**\n- Limited data\n- No baseline"
        "\n\n**Next steps**\n- Compare baseline\n- Repeat"
    )
    missing_model = respond_fixture(tmp_path, {"brief": body}, code=2)["error"]
    assert missing_model["code"] == "USAGE_BAD_OPTION" and missing_model["remediation"]
    done = respond_fixture(tmp_path, {"brief": {"model": "toy-model", "body": body}})
    first = done["data"]["written"]["brief"]
    assert first == "BR-0001"
    client, headers = web()
    topic = _topic(client)
    (brief,) = topic["briefs"]
    assert brief["model"] == "toy-model" and brief["body"] == body
    assert [d["label"] for d in brief["documents"]] == ["19"]
    assert [d["id"] for d in brief["openDecisions"]] == [dq["id"]]
    # Rendered like agent documents: math spans for the page's renderer.
    assert 'class="math"' in brief["html"]
    expected_list = "<ul>\n<li>One</li>\n<li>Two</li>\n</ul>\n<p>See report 19.</p>"
    assert expected_list in brief["html"]
    assert brief["html"].count("<ul>") == 4
    assert brief["html"].count("<li>") == 8
    # A second brief replaces it as latest; the first stays listed.
    note = tmp_path / "brief.md"
    note.write_text("Nothing new published.\n")
    command("brief", "--body-file", str(note), "--model", "toy-model", "--apply")
    briefs = _topic(client)["briefs"]
    assert [b["id"] for b in briefs] == ["BR-0002", "BR-0001"]
    assert briefs[0]["documents"] == []

    entry = _home_entry(client)
    assert entry["latestBrief"]["id"] == "BR-0002"
    assert entry["needsYou"] == _topic(client)["needs_you"]["count"] == 1
    # Never edited.
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute("UPDATE discussion_briefs SET body='x'")
    # Limits: length and model.
    long = tmp_path / "long.md"
    long.write_text("x" * 2001)
    error = command(
        "brief", "--body-file", str(long), "--model", "m", "--apply", code=2
    )["error"]
    assert error["code"] == "BRIEF_TOO_LONG" and error["remediation"]
    # Exported under the topic's section of FEEDBACK.md and in the backup.
    feedback = (topic_root("toy").parent / "_expnote/FEEDBACK.md").read_text()
    assert "### Briefs (latest first)" in feedback and "BR-0001" in feedback
    assert "New documents: 19 Gamma" in feedback
    generated = sorted(
        p.name for p in (topic_root("toy").parent / "_expnote").iterdir()
    )
    assert generated == ["CONSENSUS.md", "DECISIONS.md", "FEEDBACK.md", "ROADMAP.md"]


def test_topic_prose_companions_preserve_write_values(tmp_path):
    imported(tmp_path)
    question = "**Tight question**\n- First $x$\n- Second\nAfterward"
    label = "[**Weekly**](https://example.org) $W$"
    statement = "**MapGamma** $M$"
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": question,
                    "options": [{"label": label, "description": "`desc`"}, OPTIONS[1]],
                }
            ],
            "map": [{"add": {"kind": "claim", "statement": statement}}],
        },
    )
    client, headers = web()
    topic = _topic(client)
    (decision,) = topic["decisions"]
    assert decision["question"] == question
    assert "<strong>Tight question</strong>" in decision["questionHtml"]
    assert "</ul>\n<p>Afterward</p>" in decision["questionHtml"]
    option = decision["options"][0]
    assert option["label"] == label and option["description"] == "`desc`"
    assert "<strong>Weekly</strong>" in option["labelHtml"]
    assert "<a " not in option["labelHtml"]
    assert option["descriptionHtml"] == "<code>desc</code>"
    assert "titleHtml" in topic["docs"][0]
    body = "**ask** $A$"
    _ask_back(client, headers, decision["id"], body)
    thread = _topic(client)["decisions"][0]["thread"][0]
    assert thread["body"] == body
    assert "<strong>ask</strong>" in thread["bodyHtml"]
    assert 'data-tex="A"' in thread["bodyHtml"]
    _answer(client, headers, decision["id"], option=label, text="*Yes*")
    answer = _topic(client)["decisions"][0]["answer"]
    assert answer["option"] == label and answer["text"] == "*Yes*"
    assert answer["textHtml"] == "<em>Yes</em>"
    assert 'data-tex="W"' in answer["optionHtml"]

    (node,) = topic["map"]["nodes"]
    (standalone,) = client.get(f"{P}/topics/toy/map").json()["data"]["nodes"]
    assert standalone == node
    assert node["statement"] == statement
    assert "<strong>MapGamma</strong>" in node["statementHtml"]
    found = client.get(f"{P}/topics/toy/find", params={"q": "MapGamma"})
    (hit,) = found.json()["data"]["hits"]
    assert hit["excerpt"] == statement
    assert "<strong>MapGamma</strong>" in hit["excerptHtml"]


def test_backup_round_trips_briefs_threads_and_handled_items(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    client, headers = web()
    _ask_back(client, headers, dq["id"], "Why weekly?")
    respond_fixture(
        tmp_path,
        {
            "replies": [{"to": dq["id"], "body": "Shorter recall."}],
            "brief": {"model": "m", "body": "Replied to the ask-back."},
        },
    )
    _answer(client, headers, dq["id"], text="is the recall shorter?")
    command("decision", "reopen", dq["id"], "--reason", "a question", "--apply")
    item = _comment(client, headers, "a note on the old round", 2)
    client.post(f"{P}/annotations/{item}/handled", headers=headers, json={})
    exported = tmp_path / "backup"
    command("export-store", "--apply")
    from expnote.research.discussions import annotations_export_path
    from expnote.research.registry import open_project

    source = annotations_export_path(open_project("mockid"))
    shutil.copytree(source, exported)
    text = "".join(p.read_text() for p in sorted(exported.rglob("*.jsonl")))
    assert '"recordType": "discussion_briefs"' in text
    assert '"recordType": "decision_thread"' in text
    with AnnotationStore.open("mockid") as store:
        before = {t: store.rows(t) for t in ("discussion_briefs", "decision_thread")}
        handled = store.get("annotations", item)["handled_at"]
    command("restore-store", "--from", str(exported), "--replace", "--apply")
    with AnnotationStore.open("mockid") as store:
        after = {t: store.rows(t) for t in ("discussion_briefs", "decision_thread")}
        assert store.get("annotations", item)["handled_at"] == handled
    assert after == before


# ---------------------------------------------------------------- gap 3: many items


def test_reply_to_a_list_and_to_round_selectors(tmp_path):
    imported(tmp_path)
    client, headers = web()
    a = _comment(client, headers, "first old note", 2)
    b = _comment(client, headers, "second old note", 3)
    c = _comment(client, headers, "third old note", 3)
    # ANN-0001 (imported, round 2) has no reply either.
    dry = respond_fixture(
        tmp_path,
        {
            "replies": [
                {"to": "round:2-3", "body": "Answered in 18 §1.", "refs": ["18"]}
            ]
        },
        code=4,
        apply=False,
    )["data"]
    touched = [r["to"] for r in dry["written"]["replies"]]
    assert sorted(touched) == sorted(["ANN-0001", a, b, c])
    assert {r["via"] for r in dry["written"]["replies"]} == {"round:2-3"}
    # All or nothing: a bad id among good ones writes nothing.
    error = respond_fixture(
        tmp_path, {"replies": [{"to": [a, "ANN-9999"], "body": "x"}]}, code=3
    )["error"]
    assert error["code"] == "ADDRESS_NOT_FOUND"
    with AnnotationStore.open("mockid") as store:
        assert store.rows("annotation_replies") == []
    respond_fixture(tmp_path, {"replies": [{"to": [a, b], "body": "See 18."}]})
    left = respond_fixture(
        tmp_path, {"replies": [{"to": "round:3", "body": "See 18 too."}]}
    )["data"]["written"]["replies"]
    assert [r["to"] for r in left] == [c]
    for bad, code in (("round:3", 3), ("round:3-2", 2)):
        error = respond_fixture(
            tmp_path, {"replies": [{"to": bad, "body": "x"}]}, code=code
        )["error"]
        assert error["remediation"], error
    topic = _topic(client)
    waiting = {x["id"] for x in topic["open_feedback"] if x["awaiting"] == "agent"}
    assert not waiting & {a, b, c}


def test_mark_as_handled_takes_items_out_of_every_count(tmp_path):
    imported(tmp_path)
    client, headers = web()
    a = _comment(client, headers, "old note one", 2)
    b = _comment(client, headers, "old note two", 2)
    topic = _topic(client)
    assert topic["awaiting_agent_count"] == 3
    round2 = next(r for r in topic["handle_rounds"] if r["round"] == 2)
    assert sorted(round2["waiting"]) == sorted(["ANN-0001", a, b])
    stale = client.post(
        f"{P}/topics/toy/handled",
        headers=headers,
        json={"round": 2, "handled": True, "expectedIds": [a]},
    )
    assert stale.status_code >= 400
    response = client.post(
        f"{P}/topics/toy/handled",
        headers=headers,
        json={"round": 2, "handled": True, "expectedIds": round2["waiting"]},
    )
    assert response.status_code == 200, response.text
    topic = _topic(client)
    assert topic["awaiting_agent_count"] == 0
    assert topic["waiting_for_agent"]["items"] == 0
    assert sorted(x["id"] for x in topic["handled_feedback"]) == sorted(
        ["ANN-0001", a, b]
    )
    assert {x["id"] for x in command("read")["data"]["items"]} == set()
    # Reversible: Reopen puts the item back in the agent's queue.
    reopened = client.post(
        f"{P}/annotations/{a}/handled", headers=headers, json={"handled": False}
    )
    assert reopened.status_code == 200, reopened.text
    assert {x["id"] for x in command("read")["data"]["items"]} == {a}
    with AnnotationStore.open("mockid") as store:
        actions = [
            (e["action"], e["actor"])
            for e in store.rows("annotation_events")
            if e["entity_id"] == a and e["action"] in ("handle", "unhandle")
        ]
    assert actions == [("handle", "gui"), ("unhandle", "gui")]
    # Only the user's own items.
    respond_fixture(tmp_path, {"questions": [{"at": "18 §1", "body": "Which one?"}]})
    question = next(
        x["id"]
        for x in _topic(client)["open_feedback"]
        if x["kind"] == "agent_question"
    )
    refused = client.post(
        f"{P}/annotations/{question}/handled", headers=headers, json={}
    )
    assert refused.status_code >= 400


def test_counts_never_show_the_agents_work_as_the_users(tmp_path):
    imported(tmp_path)
    open_dq = _decision(tmp_path, "Pick a wave size?")
    asked = _decision(tmp_path, "Pick a start date?")
    client, headers = web()
    _ask_back(client, headers, asked["id"], "Which dates are free?")
    _comment(client, headers, "a note for the agent", 4)
    topic = _topic(client)
    needs = topic["needs_you"]
    assert needs["decisions"] == [open_dq["id"]]
    assert needs["count"] == 1 + needs["toConfirm"] + needs["questions"]
    entry = _home_entry(client)
    assert (entry["undecided"], entry["needsYou"]) == (1, needs["count"])
    assert entry["waitingForAgent"] == 1 + topic["awaiting_agent_count"]
    assert topic["awaiting_user_count"] == 0
    # `expnote next`: the asked-back decision is the agent's step, not the user's.
    from writekit import data

    steps = data("next", "--owner", "user")
    user_refs = {s["ref"] for s in steps["steps"]}
    assert open_dq["id"] in user_refs and asked["id"] not in user_refs


# ---------------------------------------------------------------- gap 4: turn check


def test_turn_check_findings_and_exit_codes(tmp_path):
    imported(tmp_path)
    dq = _decision(tmp_path)
    client, headers = web()
    # Clean once the agent briefs after the user's last act.
    respond_fixture(
        tmp_path, {"replies": [{"to": "round:2", "body": "Answered in 18."}]}
    )
    respond_fixture(tmp_path, {"brief": {"model": "m", "body": "Caught up."}})
    clean = command("turn", "check")
    assert clean["data"]["clean"] is True and clean["data"]["findings"] == []
    # The user answers with a question and comments; a report stays unpublished.
    _answer(client, headers, dq["id"], text="what does weekly cost?")
    note = _comment(client, headers, "is 19 coming?", 4)
    write(topic_root("toy") / "reports/19_draft.md", "# Draft\n\n" + AUTHOR)
    write(topic_root("toy") / "scratch.md", "not a document name\n")
    found = command("turn", "check", code=1)["data"]
    by_code = {f["code"]: f for f in found["findings"]}
    assert set(by_code) == {
        "UNPUBLISHED_DOCUMENTS",
        "ANSWER_NEEDS_FOLLOW_UP",
        "USER_ITEMS_UNREPLIED",
        "NO_BRIEF_SINCE_USER_ACTIVITY",
    }
    assert by_code["UNPUBLISHED_DOCUMENTS"]["items"] == ["reports/19_draft.md"]
    assert [x["id"] for x in by_code["ANSWER_NEEDS_FOLLOW_UP"]["items"]] == [dq["id"]]
    assert "reopened or replied to" in by_code["ANSWER_NEEDS_FOLLOW_UP"]["message"]
    assert by_code["USER_ITEMS_UNREPLIED"]["items"] == [note]
    assert all(f["remediation"] for f in found["findings"])
    # The same findings in read and in the result of respond.
    assert _codes(command("read")["warnings"]) >= set(by_code)
    result = respond_fixture(
        tmp_path,
        {
            "replies": [{"to": dq["id"], "body": "About a tenth of the budget."}],
            "brief": {"model": "m", "body": "Replied on the cost."},
        },
    )
    codes = _codes(result["warnings"])
    assert "ANSWER_NEEDS_FOLLOW_UP" not in codes and "UNPUBLISHED_DOCUMENTS" in codes
    assert "USER_ITEMS_UNREPLIED" in codes
    command("publish", str(topic_root("toy") / "reports/19_draft.md"), "--apply")
    respond_fixture(
        tmp_path,
        {
            "replies": [{"to": note, "body": "Yes, published as 19."}],
            "brief": {"model": "m", "body": "Published 19."},
        },
    )
    assert command("turn", "check")["data"]["clean"] is True


def test_read_reports_the_review_queue_as_review_list(tmp_path):
    imported(tmp_path)
    respond_fixture(
        tmp_path,
        {
            "relayed": [
                {"quote": "keep every wave", "adds": "applies to the archive"},
                {"quote": "plain words"},
            ]
        },
    )
    read = command("read", "--all")["data"]
    listed = command("review", "list")["data"]["items"]
    assert [u["target"] for u in read["unconfirmed"]] == [x["target"] for x in listed]
    assert len(read["unconfirmed"]) == 1
    assert read["unconfirmed"][0]["statement"] == "keep every wave"


# ---------------------------------------------------------------- migration


def test_a_v8_store_migrates_to_v10_in_place(tmp_path):
    imported(tmp_path)
    _decision(tmp_path)
    respond_fixture(tmp_path, {"relayed": [{"quote": "invented words"}]})
    path = store_path("mockid")
    as_v30(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE decision_thread")
        conn.execute("DROP TABLE discussion_briefs")
        # A v8 store has no `handled_at`, so none of its triggers can read it.
        # The current recall triggers do (a later step re-creates them), and
        # SQLite refuses to drop a column a trigger still names.
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type='trigger' AND sql LIKE '%handled_at%'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{name}"')
        conn.execute("ALTER TABLE annotations DROP COLUMN handled_at")
        conn.execute("ALTER TABLE annotations DROP COLUMN handled_by")
        conn.execute("UPDATE meta SET value='8' WHERE key='schema_version'")
        conn.row_factory = sqlite3.Row
        old = {
            t: [dict(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]
            for t in ("annotations", "user_decisions", "annotation_replies", "meta")
        }
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        assert store.migrated
        for table in ("annotations", "user_decisions", "annotation_replies"):
            rows = [
                dict(r)
                for r in store.conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
            assert len(rows) == len(old[table]), table
            for new, before in zip(rows, old[table], strict=True):
                assert {k: new[k] for k in before} == before
        assert all(r["handled_at"] is None for r in store.rows("annotations"))
        # The triggers the fixture removed are back after the migration.
        restored = {
            r[0]
            for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
        assert {"annotations_no_unpublish", "annotations_status_flow"} <= restored
        assert store.rows("discussion_briefs") == store.rows("decision_thread") == []
    backup = path.with_name("annotations.sqlite.v8.bak")
    assert backup.is_file()
    with sqlite3.connect(backup) as conn:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone() == ("8",)
    # The new tables and columns work on the migrated store.
    client, headers = web()
    dq = command("decision", "list")["data"]["items"][-1]["id"]
    _ask_back(client, headers, dq, "a question after the migration")
    respond_fixture(
        tmp_path,
        {
            "replies": [{"to": dq, "body": "an answer"}],
            "brief": {"model": "m", "body": "after the migration"},
        },
    )
    assert _topic(client)["briefs"][0]["body"] == "after the migration"


# ---------------------------------------------------------------- the pages (node)


def _node(script, env):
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


def test_pages_show_the_turn(tmp_path):
    imported(tmp_path)
    open_dq = _decision(tmp_path, "Pick a wave size?")
    asked = _decision(tmp_path, "Pick a start date?")
    client, headers = web()
    _ask_back(client, headers, asked["id"], "Which dates are free?")
    respond_fixture(
        tmp_path, {"brief": {"model": "toy-model", "body": "First: $a+b$."}}
    )
    respond_fixture(
        tmp_path, {"brief": {"model": "toy-model", "body": "Second brief text."}}
    )
    _comment(client, headers, "an older note", 2)
    _answer(client, headers, open_dq["id"], option="Weekly")
    open_again = _decision(tmp_path, "Pick a region?")
    payload = {
        "topic": client.get(f"{P}/topics/toy").json(),
        "home": {
            name: client.get(f"/api/research/projects/mockid/{name}").json()
            for name in ("home", "plans", "decisions", "todos")
        },
        "expect": {"needs": [open_again["id"]], "waiting": [asked["id"]]},
    }
    path = tmp_path / "turn.json"
    path.write_text(json.dumps(payload))
    _node("turn_pages.mjs", {"TURN_PAYLOAD": str(path)})


def test_respond_file_reference_keys_are_documented():
    guide = (
        Path(__file__).resolve().parents[2] / "docs/guides/discussion-agent-guide.md"
    ).read_text()
    for needle in (
        "brief",
        "round:N-M",
        "turn check",
        "decision reopen",
        "UNPUBLISHED_DOCUMENTS",
        "ANSWER_NEEDS_FOLLOW_UP",
        "USER_ITEMS_UNREPLIED",
        "NO_BRIEF_SINCE_USER_ACTIVITY",
        "Ask now",
        "request: {rewrite, research, note}",
        "batch deliver BAT --ack --note",
    ):
        assert needle in guide, needle
    assert yaml  # the respond files above are YAML

"""Batches of annotations and the user's instruction for them (spec 3.13, 4.6).

All content is invented placeholder text. The user publishes a batch on the
page with one option of `batch_actions`; the option and any text typed are
stored as the user's words. The agent delivers what the option asks for
(`doc publish|new --for-batch`, `batch deliver`), which closes the batch and
settles its annotations; `record-only` closes at publishing. A batch an older
process published without an instruction is listed under `uninstructed`.
"""

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from writekit import audit_records, invoke, registered_vault

from expnote.research.annotation_store import (
    INSTRUCTIONS_SINCE,
    AnnotationStore,
    mark_instructions_since,
)
from expnote.research.web_routes import create_research_app

TOPIC = "20261208_placeholder"
OTHER = "20261208_elsewhere"
AGENT = ("--agent", "model-x")
P = "/api/research/projects/mockid/discussions"
KEYS = ["rewrite", "research", "free", "record-only"]


def text(title, body):
    return (
        f"# {title}\n\n> - Model: model-x\n> - Dispatcher: main\n"
        f"> - Date: 2026-12-08\n> - Status: draft\n\n## Part\n\n{body}\n"
    ).encode()


def run(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        self.scratch = tmp_path / "scratch"
        self.scratch.mkdir()
        run("topic", "new", TOPIC, "--title", "Placeholder", "--apply")
        self.doc = self.new_doc("first", "First line of placeholder text.")
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.headers = {"X-Expnote-Token": app.state.research.write_token}

    def source(self, name, body, title="Placeholder"):
        path = self.scratch / name
        path.write_bytes(text(title, body))
        return str(path)

    def new_doc(self, slug, body, *extra, code=0, topic=TOPIC):
        topic_args = ("--topic", topic) if topic else ()
        result = run(
            "doc", "new", *topic_args, "--kind", "report", "--slug", slug,
            "--title", slug.title(), "--from", self.source(f"{slug}.md", body),
            *AGENT, *extra, "--apply", code=code,
        )  # fmt: skip
        return result if code else result["data"]["document"]

    def publish(self, doc_id, body, *extra, code=0):
        result = run(
            "doc", "publish", doc_id, "--from", self.source("next.md", body),
            *AGENT, *extra, "--apply", code=code,
        )  # fmt: skip
        return result if code else result["data"]["document"]

    def page(self, doc_id=None, version=None):
        url = P + "/docs/" + (doc_id or self.doc["doc_id"])
        response = self.client.get(url, params={"version": version} if version else {})
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def draft(self, body, doc=None, category=None, anchor=None):
        doc = doc or self.page()
        response = self.client.post(
            P + "/docs/" + doc["doc_id"] + "/drafts",
            headers=self.headers,
            json={
                "expectedSha256": doc["sha256"],
                "body": body,
                "anchor": anchor or {"exact": "placeholder"},
                **({} if category is None else {"category": category}),
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def shown(self):
        """The options the dialog shows now, as the page script sends them."""
        return [
            {"key": a["key"], "label": a["label"], "needsText": a["needsText"]}
            for a in self.page()["batchActions"]
        ]

    def post_publish(self, batch, **choice):
        """Publish with the options shown now unless `shownActions` is given
        (`None` leaves it out)."""
        if "shownActions" not in choice:
            choice["shownActions"] = self.shown()
        elif choice["shownActions"] is None:
            del choice["shownActions"]
        return self.client.post(
            P + "/batches/" + batch["batch_id"] + "/publish",
            headers=self.headers,
            json={"expectedVersion": batch["version"], **choice},
        )

    def batch(self, action, *bodies, **extra):
        """A batch of drafts published on the page with `action`."""
        last = None
        for body in bodies or ("A placeholder comment.",):
            last = self.draft(body)
        response = self.post_publish(last["batch"], action=action, **extra)
        assert response.status_code == 200, response.text
        return response.json()["data"]["batch"]["batch_id"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def rows(sql, *params):
    with AnnotationStore.open_for_preview("mockid") as store:
        return [dict(r) for r in store.conn.execute(sql, params)]


def instruction(batch_id):
    found = rows("SELECT * FROM batch_instructions WHERE batch_id=?", batch_id)
    return found[0] if found else None


def annotations(batch_id):
    return rows("SELECT * FROM annotations WHERE batch_id=? ORDER BY number", batch_id)


def inbox():
    """The complete inbox shape: the tests read batch ids, words and anchors."""
    return run("inbox", "--full")["data"]


def audit_commands():
    return [
        (line.get("payload") or {}).get("command", "")
        for line in audit_records("mockid")
    ]


def queues(batch_id):
    """Every place an annotation of the batch could wait: the old reader
    inbox, the topic page's open feedback and agent counts, the methodology
    inbox and the open batch count."""
    ids = {a["id"] for a in annotations(batch_id)}
    with AnnotationStore.open_for_preview("mockid") as store:
        reader = [a["id"] for a in store.inbox("agent") if a["id"] in ids]
    topic = TestClient(create_research_app()).get(P + "/topics/" + TOPIC)
    topic = topic.json()["data"]
    data = inbox()
    return {
        "reader": reader,
        "openFeedback": [a["id"] for a in topic["open_feedback"] if a["id"] in ids],
        "inbox": [b["batchId"] for b in data["batches"] + data["uninstructed"]],
        "openBatches": run("status")["data"]["batches"]["open"],
    }


def old_publish(world, body="A comment from an older page."):
    """A batch published the way code without the options dialog does it."""
    draft = world.draft(body)
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.publish_batch(
            draft["batch"]["batch_id"], expected_version=draft["batch"]["version"]
        )
    return draft["batch"]["batch_id"]


# ---- the publish dialog --------------------------------------------------------------


def test_publish_needs_a_choice(world):
    """No publish without a choice; an option that needs text needs it."""
    draft = world.draft("A placeholder comment.")
    batch = draft["batch"]
    for choice, code in (
        ({}, "BATCH_ACTION_REQUIRED"),
        ({"action": ""}, "BATCH_ACTION_REQUIRED"),
        ({"action": 3}, "BATCH_ACTION_REQUIRED"),
        ({"action": "free"}, "BATCH_INSTRUCTION_REQUIRED"),
        ({"action": "free", "instruction": "   "}, "BATCH_INSTRUCTION_REQUIRED"),
        ({"action": "unheard-of"}, "BATCH_ACTION_UNKNOWN"),
        ({"action": "rewrite", "instruction": "typed"}, "USAGE_BAD_OPTION"),
    ):
        response = world.post_publish(batch, **choice)
        assert response.status_code == 422, (choice, response.text)
        assert response.json()["error"]["code"] == code, choice
    assert [a["visibility"] for a in annotations(batch["batch_id"])] == ["draft"]
    assert rows("SELECT * FROM review_batches")[0]["status"] == "draft"
    assert rows("SELECT * FROM user_words") == []
    assert rows("SELECT * FROM batch_instructions") == []


def test_legacy_entry_points_refuse_reserved_keys(world):
    """The reserved keys (`category:*`, `request:send`) belong to the page's
    category and request publishing: `batch instruct`, the legacy
    `{action, shownActions}` publish and `batch-actions set` take only the
    editable options, so each refuses a reserved key as an unknown action and
    writes nothing. A fresh store holds the reserved request row, silently."""
    assert [
        r["action_key"]
        for r in rows(
            "SELECT action_key FROM batch_actions "
            "WHERE action_key LIKE 'request%' ORDER BY ordinal"
        )
    ] == ["request:send"]
    waiting = old_publish(world)
    for reserved in ("category:revise", "request:send"):
        refused = run(
            "batch", "instruct", waiting, "--action", reserved,
            "--quote", "Revise the document from these comments.", *AGENT,
            "--apply", code=2,
        )  # fmt: skip
        assert refused["error"]["code"] == "BATCH_ACTION_UNKNOWN"
    assert instruction(waiting) is None
    assert [b["batchId"] for b in inbox()["uninstructed"]] == [waiting]
    assert annotations(waiting)[0]["category"] == "read"
    draft = world.draft("A placeholder comment.")
    shown = world.shown()
    for action in ("category:revise", "category:read", "request:send"):
        response = world.post_publish(
            draft["batch"], action=action, shownActions=shown
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "BATCH_ACTION_UNKNOWN"
    assert rows("SELECT * FROM batch_instructions") == []
    assert rows("SELECT * FROM user_words") == []
    for reserved in ("category:revise", "request:send"):
        set_refused = run(
            "batch-actions", "set", reserved, "--label", "Revise",
            "--delivers", "version", "--quote", "Add a revise option.", *AGENT,
            "--apply", code=2,
        )  # fmt: skip
        assert set_refused["error"]["code"] == "BATCH_ACTION_UNKNOWN"
    listed = [
        a["key"] for a in run("batch-actions", "list", "--all")["data"]["actions"]
    ]
    assert "category:revise" not in listed
    assert "request:send" not in listed


def test_dialog_offers_every_option(world):
    page = world.page()
    assert [a["key"] for a in page["batchActions"]] == KEYS
    assert [a["needsText"] for a in page["batchActions"]] == [
        False,
        False,
        True,
        False,
    ]
    assert [a["delivers"] for a in page["batchActions"]] == [
        "version",
        "document",
        "any",
        "none",
    ]
    assert all(a["label"].strip() for a in page["batchActions"])
    listed = run("batch-actions", "list")["data"]["actions"]
    assert [a["key"] for a in listed] == KEYS
    # The page's category actions are reserved rows, never dialog options.
    stored = [
        r["action_key"]
        for r in rows("SELECT action_key FROM batch_actions ORDER BY ordinal")
        if r["action_key"].startswith("category:")
    ]
    assert stored == ["category:read", "category:dispatch", "category:revise",
                      "category:note"]  # fmt: skip


def test_page_words_are_stored_as_typed(world):
    typed = "  Turn the second point into a Decision.  "
    batch_id = world.batch("free", instruction=typed)
    row = instruction(batch_id)
    assert row["instruction"] == typed
    assert row["status"] == "open"
    words = rows("SELECT * FROM user_words WHERE words_id=?", row["words_id"])[0]
    assert words["kind"] == "page"
    assert words["relayed_by"] == "web"
    assert words["quote"] == typed
    assert json.loads(words["selected_json"]) == ["free"]
    assert [o["label"] for o in json.loads(words["shown_json"])] == KEYS
    assert words["topic_id"] == TOPIC
    assert [a["status"] for a in annotations(batch_id)] == ["open"]
    page = world.page()
    assert [(b["batchId"], b["state"]) for b in page["batches"]] == [
        (batch_id, "open")
    ]
    assert page["batches"][0]["instruction"] == typed


def test_options_shown_must_be_the_current_ones(world):
    draft = world.draft("A placeholder comment.")
    shown = world.shown()
    response = world.post_publish(
        draft["batch"], action="rewrite", shownActions=shown[:2]
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "BATCH_ACTIONS_CHANGED"
    assert instruction(draft["batch"]["batch_id"]) is None


def test_publish_needs_the_options_shown(world):
    """`shownActions` is required, and a malformed one is refused; nothing is
    written either way."""
    draft = world.draft("A placeholder comment.")
    batch = draft["batch"]
    missing = world.post_publish(batch, action="rewrite", shownActions=None)
    assert missing.status_code == 422, missing.text
    assert missing.json()["error"]["code"] == "BATCH_SHOWN_REQUIRED"
    first = world.shown()[0]
    wrong = [{**first, "needsText": "no"}]
    for shown in (KEYS, [{"key": "rewrite"}], "rewrite", wrong):
        bad = world.post_publish(batch, action="rewrite", shownActions=shown)
        assert bad.status_code == 422, (shown, bad.text)
    assert [a["visibility"] for a in annotations(batch["batch_id"])] == ["draft"]
    assert rows("SELECT * FROM review_batches")[0]["status"] == "draft"
    assert rows("SELECT * FROM user_words") == []
    assert rows("SELECT * FROM batch_instructions") == []


def test_a_relabelled_option_is_not_published_as_shown(world):
    """A change of an option's label or `needs_text` between loading the page
    and publishing is refused, with nothing written; what the page showed is
    what `shown_json` keeps."""
    draft = world.draft("A placeholder comment.")
    batch = draft["batch"]
    loaded = world.shown()
    run(
        "batch-actions", "set", "rewrite", "--label", "A label the user never saw",
        "--quote", "Rename the rewrite option.", *AGENT, "--apply",
    )  # fmt: skip
    relabelled = world.post_publish(batch, action="rewrite", shownActions=loaded)
    assert relabelled.status_code == 409, relabelled.text
    assert relabelled.json()["error"]["code"] == "BATCH_ACTIONS_CHANGED"
    run(
        "batch-actions", "set", "rewrite", "--label", loaded[0]["label"],
        "--quote", "Restore the rewrite label.", *AGENT, "--apply",
    )  # fmt: skip
    flipped = [{**o, "needsText": not o["needsText"]} if o["key"] == "rewrite" else o
               for o in loaded]  # fmt: skip
    changed = world.post_publish(batch, action="rewrite", shownActions=flipped)
    assert changed.status_code == 409, changed.text
    assert changed.json()["error"]["code"] == "BATCH_ACTIONS_CHANGED"
    assert rows("SELECT * FROM user_words WHERE kind='page'") == []
    assert rows("SELECT * FROM batch_instructions") == []
    assert rows("SELECT * FROM review_batches")[0]["status"] == "draft"
    done = world.post_publish(batch, action="rewrite", shownActions=loaded)
    assert done.status_code == 200, done.text
    (words,) = rows("SELECT * FROM user_words WHERE kind='page'")
    assert [o["description"] for o in json.loads(words["shown_json"])] == [
        o["label"] for o in loaded
    ]


# ---- record-only ---------------------------------------------------------------------


def test_record_only_is_closed_at_publish_and_never_in_the_inbox(world):
    batch_id = world.batch("record-only", "First note.", "Second note.")
    row = instruction(batch_id)
    assert (row["status"], row["closed_by"]) == ("closed", "system")
    assert row["delivered_doc"] is None and row["delivered_records_json"] == "[]"
    anns = annotations(batch_id)
    assert [(a["status"], a["status_by"]) for a in anns] == [("settled", "user")] * 2
    # draft -> open -> settled, in that order, in the same request.
    for ann in anns:
        changes = [
            (json.loads(e["before"] or "{}").get("status"), e["action"])
            for e in rows(
                "SELECT * FROM annotation_events WHERE entity_id=? ORDER BY seq",
                ann["id"],
            )
        ]
        assert changes[-1] == ("open", "status"), changes
    assert queues(batch_id) == {
        "reader": [],
        "openFeedback": [],
        "inbox": [],
        "openBatches": 0,
    }
    assert world.page()["batches"][0]["state"] == "notes"
    refused = world.publish(
        world.doc["doc_id"], "Unasked.", "--for-batch", batch_id, code=5
    )
    assert refused["error"]["code"] == "BATCH_CLOSED"


# ---- delivery ------------------------------------------------------------------------


def test_delivery_of_the_wrong_kind_is_refused(world):
    rewrite = world.batch("rewrite")
    research = world.batch("research")
    free = world.batch("free", instruction="Record the point.")
    record = run(
        "decision", "new", "--title", "Placeholder", "--question",
        "Which placeholder option applies here?", "--option", "a=First",
        "--option", "b=Second", "--topic", TOPIC, *AGENT, "--apply",
    )["data"]["decision"]["id"]  # fmt: skip
    cases = [
        (("doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "wrong",
          "--title", "Wrong", "--from", world.source("w.md", "Wrong."),
          "--for-batch", rewrite), "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
        (("doc", "publish", world.doc["doc_id"], "--from",
          world.source("w2.md", "Wrong."), "--for-batch", research),
         "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
        (("batch", "deliver", rewrite, "--records", record, "--note", "Done."),
         "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
        (("batch", "deliver", research, "--records", record, "--note", "Done."),
         "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
        (("doc", "new", "--topic", OTHER, "--kind", "report", "--slug", "far",
          "--title", "Far", "--from", world.source("f.md", "Far."),
          "--for-batch", research), "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
        (("batch", "deliver", free, "--records", TOPIC, "--note", "Done."),
         "BATCH_DELIVERY_MISMATCH"),  # fmt: skip
    ]
    run("topic", "new", OTHER, "--title", "Elsewhere", "--apply")
    other = world.new_doc("far-away", "Far away.", topic=OTHER)
    cases.append(
        (("doc", "publish", other["doc_id"], "--from",
          world.source("o.md", "Other."), "--for-batch", free),
         "BATCH_DELIVERY_MISMATCH")  # fmt: skip
    )
    before = rows("SELECT * FROM batch_instructions ORDER BY batch_id")
    versions = rows("SELECT doc_id, version_seq FROM doc_versions")
    for args, code in cases:
        for apply in ((), ("--apply",)):
            refused = run(*args, *AGENT, *apply, code=5)
            assert refused["error"]["code"] == code, args
    assert rows("SELECT * FROM batch_instructions ORDER BY batch_id") == before
    assert rows("SELECT doc_id, version_seq FROM doc_versions") == versions
    for batch_id in (rewrite, research, free):
        assert {a["status"] for a in annotations(batch_id)} == {"open"}
    # A record made before the batch was published is not its delivery.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE review_batches SET published_at='2999-01-01T00:00:00+00:00' "
            "WHERE batch_id=?",
            (free,),
        )
    refused = run(
        "batch", "deliver", free, "--records", record, "--note", "Done.", *AGENT,
        "--apply", code=5,
    )  # fmt: skip
    assert refused["error"]["code"] == "BATCH_DELIVERY_MISMATCH"
    assert "not made or changed" in refused["error"]["message"]


def test_delivery_closes_the_batch_and_settles_its_annotations(world):
    batch_id = world.batch("rewrite", "First comment.", "Second comment.")
    assert [b["batchId"] for b in inbox()["batches"]] == [batch_id]
    assert queues(batch_id)["reader"] == [a["id"] for a in annotations(batch_id)]
    preview = run(
        "doc", "publish", world.doc["doc_id"], "--from",
        world.source("v2.md", "Rewritten placeholder."), "--for-batch", batch_id,
        "--note", "Rewrote the part the comments name.", *AGENT, code=4,
    )  # fmt: skip
    assert preview["data"]["applied"] is False
    assert instruction(batch_id)["status"] == "open"
    # The batch's own annotations do not hold the new version up as unread.
    done = run(
        "doc", "publish", world.doc["doc_id"], "--from",
        world.source("v2.md", "Rewritten placeholder."), "--for-batch", batch_id,
        "--note", "Rewrote the part the comments name.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert done["delivered"]["batch"]["state"] == "delivered"
    row = instruction(batch_id)
    assert row["status"] == "closed"
    assert (row["delivered_doc"], row["delivered_seq"]) == (world.doc["doc_id"], 2)
    assert row["closed_by"] == "agent:model-x"
    assert row["delivery_note"] == "Rewrote the part the comments name."
    anns = annotations(batch_id)
    assert [(a["status"], a["status_by"], a["status_basis"]) for a in anns] == [
        ("settled", "agent", a["id"]) for a in anns
    ]
    for ann in anns:
        last = rows(
            "SELECT * FROM annotation_events WHERE entity_id=? ORDER BY seq DESC "
            "LIMIT 1",
            ann["id"],
        )[0]
        assert json.loads(last["before"])["status"] == "open"
        assert json.loads(last["after"])["status"] == "settled"
    assert queues(batch_id) == {
        "reader": [],
        "openFeedback": [],
        "inbox": [],
        "openBatches": 0,
    }
    page = world.page(version=1)
    assert page["batches"][0]["state"] == "delivered"
    assert page["batches"][0]["delivered"] == {
        "doc": world.doc["doc_id"],
        "versionSeq": 2,
    }
    shown = run("show", batch_id)["data"]
    assert shown["record"]["batch"]["state"] == "delivered"
    assert [e["action"] for e in shown["history"]] == ["instruct", "deliver"]
    assert shown["words"][0]["selected"] == ["rewrite"]


def test_research_and_free_deliveries(world):
    research = world.batch("research")
    made = world.new_doc(
        "follow-up", "Follow-up placeholder.", "--for-batch", research
    )
    assert (instruction(research)["delivered_doc"], made["topic_id"]) == (
        made["doc_id"],
        TOPIC,
    )
    # Without --topic the new document goes to the batch's topic.
    free = world.batch("free", instruction="Write it up.")
    second = world.new_doc("write-up", "Write-up.", "--for-batch", free, topic=None)
    assert instruction(free)["delivered_doc"] == second["doc_id"]
    records = world.batch("free", instruction="Record the point.")
    made = run(
        "decision", "new", "--title", "Placeholder", "--question",
        "Which placeholder option applies here?", "--option", "a=First",
        "--option", "b=Second", "--topic", TOPIC, *AGENT, "--apply",
    )["data"]["decision"]["id"]  # fmt: skip
    note = run(
        "batch", "deliver", records, "--records", made, *AGENT, "--apply", code=2
    )
    assert note["error"]["code"] == "USAGE_EMPTY_TEXT"
    assert "--note" in note["error"]["remediation"]
    done = run(
        "batch", "deliver", records, "--records", made, "--note",
        "Recorded as a Decision.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert done["batch"]["deliveredRecords"] == [made]
    assert instruction(records)["delivery_note"] == "Recorded as a Decision."
    assert inbox()["batches"] == []
    for batch_id in (research, free, records):
        assert {a["status"] for a in annotations(batch_id)} == {"settled"}


def test_archived_annotations_are_not_changed(world):
    batch_id = world.batch("rewrite", "Kept as it is.", "Settled on delivery.")
    kept, settled = annotations(batch_id)
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
            "VALUES('[]', '-', '{}', '2026-12-08T00:00:00+00:00')"
        )
        store.conn.execute(
            "INSERT INTO archive_marks(rec_id, source_table, source_key, "
            "adoption_id, marked_at) VALUES(?, 'annotations', ?, 1, "
            "'2026-12-08T00:00:00+00:00')",
            (kept["id"], kept["id"]),
        )
    world.publish(world.doc["doc_id"], "Rewritten.", "--for-batch", batch_id)
    after = {a["id"]: a for a in annotations(batch_id)}
    assert after[kept["id"]] == kept
    assert after[settled["id"]]["status"] == "settled"
    assert instruction(batch_id)["status"] == "closed"


def test_respond_delivers(world):
    batch_id = world.batch("free", instruction="Record the point.")
    respond = world.scratch / "respond.yaml"
    respond.write_text(
        yaml.safe_dump(
            {
                "records": [
                    {
                        "key": "q",
                        "question": {"text": "Which placeholder holds here?"},
                    }
                ],
                "deliver": [
                    {"batch": batch_id, "records": ["@q"], "note": "Asked it."}
                ],
            }
        ),
        encoding="utf-8",
    )
    done = run("respond", str(respond), "--topic", TOPIC, *AGENT, "--apply")
    (delivered,) = done["data"]["written"]["delivered"]
    assert delivered["state"] == "delivered"
    made = done["data"]["written"]["records"][0]["id"]
    assert delivered["deliveredRecords"] == [made]
    version = world.batch("rewrite")
    published = world.publish(world.doc["doc_id"], "Rewritten.", "--force-unread")
    respond.write_text(
        yaml.safe_dump(
            {"deliver": [{"batch": version, "doc": published["doc_id"], "version": 2}]}
        ),
        encoding="utf-8",
    )
    run("respond", str(respond), "--topic", TOPIC, *AGENT, "--apply")
    assert instruction(version)["delivered_seq"] == 2
    # `deliver: [{batch, ack: true, note}]` acknowledges a read instruction,
    # exactly as `batch deliver --ack --note` does.
    draft = world.draft("A placeholder remark.")
    (read_batch,) = post_request(
        world,
        draft["batch"],
        {"rewrite": False, "research": False, "note": ""},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    respond.write_text(
        yaml.safe_dump(
            {
                "deliver": [
                    {"batch": read_batch["batchId"], "ack": True, "note": "Read it."}
                ]
            }
        ),
        encoding="utf-8",
    )
    acked = run("respond", str(respond), "--topic", TOPIC, *AGENT, "--apply")
    (delivered,) = acked["data"]["written"]["delivered"]
    assert delivered["state"] == "delivered"
    assert instruction(read_batch["batchId"])["delivery_note"] == "Read it."


def test_records_delivery_counts_only_an_agents_act_after_the_batch(
    world, monkeypatch
):
    from expnote.research import methodology_store as ms

    # The Decision is made well before the batch (timestamps have seconds).
    with monkeypatch.context() as patch:
        patch.setattr(ms, "now_iso", lambda: "2026-01-01T00:00:00+00:00")
        made = run(
            "decision", "new", "--title", "Placeholder", "--question",
            "Which placeholder option applies here?", "--option", "a=First",
            "--option", "b=Second", "--topic", TOPIC, *AGENT, "--apply",
        )["data"]["decision"]["id"]  # fmt: skip
    batch_id = world.batch("free", instruction="Record the point.")
    # The user's own answer after the batch is not the agent's delivery.
    run(
        "decision", "answer", made, "--option", "a", "--quote",
        f"Take a for {made}.", *AGENT, "--apply",
    )  # fmt: skip
    before = rows("SELECT * FROM batch_instructions")
    events = rows("SELECT COUNT(*) AS n FROM record_events")
    refused = run(
        "batch", "deliver", batch_id, "--records", made, "--note", "Done.", *AGENT,
        "--apply", code=5,
    )  # fmt: skip
    assert refused["error"]["code"] == "BATCH_DELIVERY_MISMATCH"
    assert "by an agent" in refused["error"]["message"]
    assert rows("SELECT * FROM batch_instructions") == before
    assert rows("SELECT COUNT(*) AS n FROM record_events") == events
    # The agent's own act on the record after the batch is.
    run("link", "add", made, "raised-in", world.doc["doc_id"], *AGENT, "--apply")
    done = run(
        "batch", "deliver", batch_id, "--records", made, "--note", "Done.", *AGENT,
        "--apply",
    )["data"]  # fmt: skip
    assert done["batch"]["deliveredRecords"] == [made]


def test_respond_delivers_only_a_batch_of_its_own_topic(world):
    run("topic", "new", OTHER, "--title", "Elsewhere", "--apply")
    batch_id = world.batch("free", instruction="Record the point.")
    respond = world.scratch / "respond.yaml"
    published = world.publish(world.doc["doc_id"], "Rewritten.", "--force-unread")
    for item in (
        {"batch": batch_id, "records": ["@q"], "note": "Asked it."},
        {"batch": batch_id, "doc": published["doc_id"], "version": 2},
    ):
        respond.write_text(
            yaml.safe_dump(
                {
                    "records": [{"key": "q", "question": {"text": "Which one?"}}],
                    "deliver": [item],
                }
            ),
            encoding="utf-8",
        )
        refused = run(
            "respond", str(respond), "--topic", OTHER, *AGENT, "--apply", code=5
        )
        assert refused["error"]["code"] == "BATCH_DELIVERY_MISMATCH", item
        assert f"respond --topic {TOPIC}" in refused["error"]["remediation"]
        assert instruction(batch_id)["status"] == "open"
        assert rows("SELECT * FROM questions") == []
    # In its own topic a later version of the batch's document delivers it,
    # with or without --for-batch.
    run("respond", str(respond), "--topic", TOPIC, *AGENT, "--apply")
    assert instruction(batch_id)["delivered_seq"] == 2


def test_respond_deliver_fields_have_types(world):
    batch_id = world.batch("free", instruction="Record the point.")
    respond = world.scratch / "respond.yaml"
    for item in (
        {"batch": batch_id, "records": ["@q"], "note": ["x"]},
        {"batch": batch_id, "records": "DSN-0001", "note": "Asked it."},
        {"batch": batch_id, "records": [3], "note": "Asked it."},
        {"batch": batch_id, "records": ["@q"], "note": 5},
        {"batch": [batch_id], "records": ["@q"], "note": "Asked it."},
        {"batch": batch_id, "doc": "DOC-0001", "version": 2, "note": ["x"]},
        {"batch": batch_id, "doc": 7, "version": 2},
        {"batch": batch_id, "ack": False, "note": "Read it."},
        {"batch": batch_id, "ack": True, "records": ["@q"], "note": "Read it."},
        {"batch": batch_id, "ack": True, "note": 5},
    ):
        respond.write_text(
            yaml.safe_dump(
                {
                    "records": [{"key": "q", "question": {"text": "Which one?"}}],
                    "deliver": [item],
                }
            ),
            encoding="utf-8",
        )
        failed = invoke(
            "methodology", "respond", str(respond), "--topic", TOPIC, *AGENT,
            "--apply", "--json",
        )  # fmt: skip
        assert failed.exit_code == 2, (item, failed.output)
        assert json.loads(failed.stdout)["error"]["code"] == "USAGE_BAD_OPTION", item
        assert failed.exception is None or isinstance(failed.exception, SystemExit)
    assert instruction(batch_id)["status"] == "open"
    assert rows("SELECT * FROM questions") == []


# ---- batches without an instruction --------------------------------------------------


def test_new_batch_without_instruction_is_uninstructed(world):
    since = rows("SELECT value FROM meta WHERE key=?", INSTRUCTIONS_SINCE)
    assert since and since[0]["value"]
    history = old_publish(world, "Published long ago.")
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE review_batches SET published_at='2000-01-01T00:00:00+00:00' "
            "WHERE batch_id=?",
            (history,),
        )
    waiting = old_publish(world)
    data = inbox()
    assert data["instructionsSince"] == since[0]["value"]
    assert [b["batchId"] for b in data["uninstructed"]] == [waiting]
    assert data["uninstructed"][0]["annotations"][0]["body"] == (
        "A comment from an older page."
    )
    assert data["batches"] == []
    states = {b["batchId"]: b["state"] for b in world.page()["batches"]}
    assert states == {history: "history", waiting: "uninstructed"}
    refused = run(
        "doc", "publish", world.doc["doc_id"], "--from",
        world.source("x.md", "Early."), "--for-batch", waiting, *AGENT, code=5,
    )  # fmt: skip
    assert refused["error"]["code"] == "BATCH_UNINSTRUCTED"
    # The user's words are required, and a choice must name the batch and act.
    assert run("batch", "instruct", waiting, "--action", "rewrite", *AGENT, code=7)[
        "error"
    ]["code"] == "USER_WORDS_REQUIRED"
    shown = [
        {"label": "rewrite", "description": "Rewrite the document", "act": "rewrite"},
        {"label": "record-only", "description": "Keep as notes", "act": "record-only"},
    ]
    choice = {"question": f"What should I do with {waiting}?", "shown": shown}
    wrong_act = run(
        "batch", "instruct", waiting, "--action", "rewrite", "--choice",
        json.dumps({**choice, "selected": "record-only"}), *AGENT, code=7,
    )  # fmt: skip
    assert wrong_act["error"]["code"] == "CHOICE_MISMATCH"
    unnamed = run(
        "batch", "instruct", waiting, "--action", "rewrite", "--choice",
        json.dumps({**choice, "question": "What should I do?", "selected": "rewrite"}),
        *AGENT, code=7,
    )  # fmt: skip
    assert unnamed["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    preview = run(
        "batch", "instruct", waiting, "--action", "rewrite", "--choice",
        json.dumps({**choice, "selected": "rewrite"}), *AGENT, code=4,
    )  # fmt: skip
    assert preview["data"]["applied"] is False
    assert instruction(waiting) is None
    done = run(
        "batch", "instruct", waiting, "--action", "rewrite", "--choice",
        json.dumps({**choice, "selected": "rewrite"}), *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert done["batch"]["state"] == "open"
    assert done["words"][0]["kind"] == "choice"
    assert inbox()["uninstructed"] == []
    assert [b["batchId"] for b in inbox()["batches"]] == [waiting]
    again = run(
        "batch", "instruct", waiting, "--action", "rewrite", "--quote", "Rewrite it.",
        *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert again["error"]["code"] == "BATCH_INSTRUCTED"
    old = run(
        "batch", "instruct", history, "--action", "rewrite", "--quote", "Rewrite it.",
        *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert old["error"]["code"] == "BATCH_HISTORICAL"


def test_instruct_free_takes_only_the_users_text(world):
    first, second, third = old_publish(world), old_publish(world), old_publish(world)
    quoted = run(
        "batch", "instruct", first, "--action", "free", "--quote",
        "Make a table of the placeholders.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert instruction(first)["instruction"] == "Make a table of the placeholders."
    assert quoted["words"][0]["quote"] == "Make a table of the placeholders."
    reworded = run(
        "batch", "instruct", second, "--action", "free", "--quote", "A table.",
        "--instruction", "Make a careful table of every placeholder.", *AGENT,
        "--apply", code=7,
    )  # fmt: skip
    assert reworded["error"]["code"] == "USER_WORDS_REQUIRED"
    shown = [{"label": "free", "description": "Summarise the placeholders",
              "act": "free"}]  # fmt: skip
    choice = json.dumps(
        {"question": f"What next for {second}?", "shown": shown, "selected": "free"}
    )
    missing = run(
        "batch", "instruct", second, "--action", "free", "--choice", choice, *AGENT,
        "--apply", code=7,
    )  # fmt: skip
    assert missing["error"]["code"] == "USER_WORDS_REQUIRED"
    invented = run(
        "batch", "instruct", second, "--action", "free", "--choice", choice,
        "--instruction", "Something the dialog never showed", *AGENT, "--apply",
        code=7,
    )  # fmt: skip
    assert invented["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    run(
        "batch", "instruct", second, "--action", "free", "--choice", choice,
        "--instruction", "Summarise the placeholders", *AGENT, "--apply",
    )  # fmt: skip
    assert instruction(second)["instruction"] == "Summarise the placeholders"
    noted = run(
        "batch", "instruct", third, "--action", "record-only", "--quote",
        "Just keep these.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert noted["batch"]["state"] == "notes"
    assert {a["status_by"] for a in annotations(third)} == {"user"}
    assert [b["batchId"] for b in inbox()["batches"]] == [first, second]


def test_choice_instruction_is_the_whole_shown_text(world):
    """`--instruction` with a choice is the full description of the picked
    option; a part of it is refused, and the stored text keeps the shown
    spelling."""
    batch_id = old_publish(world)
    shown = [
        {
            "label": "free",
            "description": "Do not  rewrite section two of the placeholder",
            "act": "free",
        }
    ]
    choice = json.dumps(
        {"question": f"What next for {batch_id}?", "shown": shown, "selected": "free"}
    )
    parts = ("rewrite section two of the placeholder", "not", "e", "Do not rewrite")
    for part in parts:
        refused = run(
            "batch", "instruct", batch_id, "--action", "free", "--choice", choice,
            "--instruction", part, *AGENT, "--apply", code=7,
        )  # fmt: skip
        assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH", part
    assert instruction(batch_id) is None
    run(
        "batch", "instruct", batch_id, "--action", "free", "--choice", choice,
        "--instruction", "Do not rewrite   section two of the placeholder",
        *AGENT, "--apply",
    )  # fmt: skip
    assert (
        instruction(batch_id)["instruction"]
        == "Do not  rewrite section two of the placeholder"
    )


def test_choice_instruction_is_never_the_options_name(world):
    """Spec 16 item 75 (review W2): the label or the action key of the picked
    option names it and is not an instruction; an option shown without a
    description has no instruction to relay with `--instruction`."""
    batch_id = old_publish(world)
    cases = (
        ([{"label": "free", "act": "free"}], "free", ("free", "FREE", " free ")),
        ([{"label": "Write it up", "description": "Summarise the placeholders",
           "act": "free"}], "Write it up", ("Write it up", "free")),  # fmt: skip
    )
    for shown, selected, names in cases:
        choice = json.dumps(
            {"question": f"What next for {batch_id}?", "shown": shown,
             "selected": selected}  # fmt: skip
        )
        for name in names:
            refused = run(
                "batch", "instruct", batch_id, "--action", "free", "--choice",
                choice, "--instruction", name, *AGENT, "--apply", code=7,
            )  # fmt: skip
            assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH", name
            assert "name of the option" in refused["error"]["message"], name
    bare = json.dumps(
        {"question": f"What next for {batch_id}?", "selected": "Write freely",
         "shown": [{"label": "Write freely", "act": "free"}]}  # fmt: skip
    )
    refused = run(
        "batch", "instruct", batch_id, "--action", "free", "--choice", bare,
        "--instruction", "Summarise the placeholders", *AGENT, "--apply", code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert "no description" in refused["error"]["message"]
    assert "--quote" in refused["error"]["remediation"]
    assert instruction(batch_id) is None
    run(
        "batch", "instruct", batch_id, "--action", "free", "--choice", choice,
        "--instruction", "Summarise the placeholders", *AGENT, "--apply",
    )  # fmt: skip
    assert instruction(batch_id)["instruction"] == "Summarise the placeholders"


def test_instructions_since_is_written_once(tmp_path):
    with AnnotationStore.memory() as store:
        assert store.meta_get(INSTRUCTIONS_SINCE) is None
        mark_instructions_since(store)
        first = store.meta_get(INSTRUCTIONS_SINCE)
        assert first
        store.meta_set(INSTRUCTIONS_SINCE, "2000-01-01T00:00:00+00:00")
        mark_instructions_since(store)
        assert store.meta_get(INSTRUCTIONS_SINCE) == "2000-01-01T00:00:00+00:00"


# ---- publishing by category --------------------------------------------------------


def categories(world, *counts):
    """Drafts on the page with these categories, in order."""
    batch = None
    for index, category in enumerate(counts, start=1):
        batch = world.draft(f"Placeholder comment {index}.", category=category)[
            "batch"
        ]
    return batch


def post_by_category(world, batch, counts):
    return world.client.post(
        P + "/batches/" + batch["batch_id"] + "/publish",
        headers=world.headers,
        json={
            "expectedVersion": batch["version"],
            "byCategory": True,
            "counts": counts,
        },
    )


def test_a_draft_takes_a_category_and_refuses_an_unknown_one(world):
    page = world.page()
    for category in (None, "read", "dispatch", "revise", "note"):
        choice = {} if category is None else {"category": category}
        response = world.client.post(
            P + "/docs/" + page["doc_id"] + "/drafts",
            headers=world.headers,
            json={
                "expectedSha256": page["sha256"],
                "body": "A placeholder comment.",
                "anchor": {"exact": "placeholder"},
                **choice,
            },
        )
        assert response.status_code == 200, response.text
        ann = response.json()["data"]["annotation"]
        assert ann["category"] == (category or "read")
    draft = world.draft("A placeholder comment.")
    refused = world.client.patch(
        P + "/annotations/" + draft["annotation"]["id"],
        headers=world.headers,
        json={"expectedVersion": 1, "category": "shout"},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "ANNOTATION_CATEGORY_UNKNOWN"
    patched = world.client.patch(
        P + "/annotations/" + draft["annotation"]["id"],
        headers=world.headers,
        json={"expectedVersion": 1, "category": "revise"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["category"] == "revise"
    # The body survives a category-only patch.
    assert patched.json()["data"]["body"] == draft["annotation"]["body"]


def test_a_published_category_and_body_are_immutable(world):
    batch = categories(world, "read")
    published = post_by_category(world, batch, {"read": 1})
    assert published.status_code == 200, published.text
    ann = annotations(batch["batch_id"])[0]
    patched = world.client.patch(
        P + "/annotations/" + ann["id"],
        headers=world.headers,
        json={"expectedVersion": ann["version"], "category": "note"},
    )
    assert patched.status_code in (409, 422), patched.text
    with AnnotationStore.open("mockid") as store, store.transaction():
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.conn.execute(
                "UPDATE annotations SET category='note' WHERE id=?", (ann["id"],)
            )


def test_publishing_by_category_splits_one_batch_per_category(world):
    batch = categories(world, "read", "revise", "note", "read")
    published = post_by_category(
        world, batch, {"read": 2, "revise": 1, "note": 1}
    )
    assert published.status_code == 200, published.text
    data = published.json()["data"]
    views = data["batches"]
    assert [v["category"] for v in views] == ["read", "revise", "note"]
    assert [v["state"] for v in views] == ["open", "open", "notes"]
    assert [len(v["annotations"]) for v in views] == [2, 1, 1]
    assert [v["action"]["key"] for v in views] == [
        "category:read",
        "category:revise",
        "category:note",
    ]
    assert [v["action"]["delivers"] for v in views] == ["ack", "version", "none"]
    assert len({v["batchId"] for v in views}) == 3
    assert batch["batch_id"] in {v["batchId"] for v in views}
    # The user's click is stored as words, one per batch, with the summary.
    for view in views:
        words = rows("SELECT * FROM user_words WHERE words_id=?", view["wordsId"])[0]
        shown = json.loads(words["shown_json"])
        assert words["kind"] == "page" and words["relayed_by"] == "web"
        assert "by category" in shown["description"]
        assert [o["label"] for o in shown["options"]] == [view["action"]["key"]]
        assert json.loads(words["selected_json"]) == [view["action"]["key"]]
    # Only the read and revise drafts wait; the note closed at publishing.
    assert [b["batchId"] for b in inbox()["batches"]] == [
        views[0]["batchId"],
        views[1]["batchId"],
    ]
    notes = [a for a in annotations(views[2]["batchId"])]
    assert [(a["status"], a["status_by"]) for a in notes] == [("settled", "user")]
    assert data["settled"] == [notes[0]["id"]]
    # Every annotation is published, and each keeps its category.
    by_category = {
        a["category"]: a for a in rows("SELECT * FROM annotations ORDER BY number")
    }
    assert {a["visibility"] for a in by_category.values()} == {"published"}


def test_publishing_by_category_ignores_the_option_rows(world):
    """Category publishing has fixed delivery rules: changing what the dialog's
    editable options deliver, disabling them or making them need text does not
    change what a category asks for."""
    run(
        "batch-actions", "set", "record-only", "--delivers", "version",
        "--needs-text", "--disable", "--quote",
        "The note option now asks for a version.", *AGENT, "--apply",
    )  # fmt: skip
    run(
        "batch-actions", "set", "read", "--label", "Read the comments",
        "--delivers", "version", "--quote",
        "The read option now asks for a version.", *AGENT, "--apply",
    )  # fmt: skip
    batch = categories(world, "note", "read", "read")
    published = post_by_category(world, batch, {"note": 1, "read": 2})
    assert published.status_code == 200, published.text
    views = published.json()["data"]["batches"]
    assert [v["category"] for v in views] == ["read", "note"]
    assert [v["state"] for v in views] == ["open", "notes"]
    assert [v["action"]["key"] for v in views] == [
        "category:read",
        "category:note",
    ]
    assert [v["action"]["delivers"] for v in views] == ["ack", "none"]
    assert [v["action"]["needsText"] for v in views] == [False, False]
    assert instruction(views[0]["batchId"])["action_key"] == "category:read"
    assert instruction(views[1]["batchId"])["action_key"] == "category:note"
    # The note closed at publishing; the read batch waits for --ack.
    notes = annotations(views[1]["batchId"])
    assert [(a["status"], a["status_by"]) for a in notes] == [("settled", "user")]
    acked = run(
        "batch", "deliver", views[0]["batchId"], "--ack", "--note",
        "Read both comments.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert acked["batch"]["state"] == "delivered"
    # The rows the user changed are still the user's options for old batches.
    options = {
        a["key"]: a for a in run("batch-actions", "list", "--all")["data"]["actions"]
    }
    assert options["read"]["delivers"] == "version"
    assert options["record-only"]["needsText"] is True
    assert options["record-only"]["enabled"] is False


def test_a_legacy_batch_keeps_its_option_label(world):
    """Only a category publish persists a category; a batch published with a
    renamed option keeps that option's label (its category is unknown)."""
    run(
        "batch-actions", "set", "rewrite", "--label", "Rewrite this version",
        "--quote", "Rename the rewrite option.", *AGENT, "--apply",
    )  # fmt: skip
    batch_id = world.batch("rewrite")
    shown = run("show", batch_id)["data"]["record"]["batch"]
    assert shown["category"] is None
    assert shown["action"]["key"] == "rewrite"
    assert shown["action"]["label"] == "Rewrite this version"
    assert shown["action"]["labelFrom"] == "words"


def test_a_draft_added_after_the_dialog_is_counts_changed(world):
    """A stale page that shows fewer drafts gets BATCH_DRAFTS_CHANGED (not a
    version CONFLICT); an edit that leaves the counts unchanged is CONFLICT."""
    batch = categories(world, "read")
    world.draft("Another placeholder comment.")
    added = post_by_category(world, batch, {"read": 1})
    assert added.status_code == 409, added.text
    assert added.json()["error"]["code"] == "BATCH_DRAFTS_CHANGED"
    ann = rows(
        "SELECT * FROM annotations WHERE visibility='draft' ORDER BY number"
    )[0]
    edited = world.client.patch(
        P + "/annotations/" + ann["id"],
        headers=world.headers,
        json={"expectedVersion": ann["version"], "body": "An edited placeholder."},
    )
    assert edited.status_code == 200, edited.text
    stale = post_by_category(world, batch, {"read": 2})
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "CONFLICT"


def test_publishing_by_category_refuses_stale_counts(world):
    batch = categories(world, "read", "revise")
    for counts, code in (
        ({"read": 1}, "BATCH_DRAFTS_CHANGED"),
        ({"read": 2, "revise": 1}, "BATCH_DRAFTS_CHANGED"),
        ({"read": 1, "note": 1}, "BATCH_DRAFTS_CHANGED"),
        ({"read": 1, "shout": 1}, "ANNOTATION_CATEGORY_UNKNOWN"),
    ):
        refused = post_by_category(world, batch, counts)
        assert refused.status_code in (409, 422), (counts, refused.text)
        assert refused.json()["error"]["code"] == code, counts
    assert rows("SELECT * FROM batch_instructions") == []
    assert [a["visibility"] for a in annotations(batch["batch_id"])] == [
        "draft",
        "draft",
    ]


def test_a_read_batch_closes_on_acknowledgement(world):
    batch = categories(world, "read", "read")
    views = post_by_category(world, batch, {"read": 2}).json()["data"]["batches"]
    (view,) = views
    anns = annotations(view["batchId"])
    assert {a["status"] for a in anns} == {"open"}
    # A record delivery is not what a read batch asks for.
    refused = run(
        "batch", "deliver", view["batchId"], "--records", TOPIC, "--note", "Done.",
        *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert refused["error"]["code"] == "BATCH_DELIVERY_MISMATCH"
    assert "--ack" in refused["error"]["remediation"]
    assert instruction(view["batchId"])["status"] == "open"
    acked = run(
        "batch", "deliver", view["batchId"], "--ack", "--note",
        "Read both comments.", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert acked["batch"]["state"] == "delivered"
    assert sorted(acked["settled"]) == sorted(a["id"] for a in anns)
    row = instruction(view["batchId"])
    assert (row["status"], row["delivery_note"]) == ("closed", "Read both comments.")
    assert {a["status"] for a in annotations(view["batchId"])} == {"settled"}
    assert inbox()["batches"] == []
    # A note is required, and an ack names no record.
    second = categories(world, "read")
    (view,) = post_by_category(world, second, {"read": 1}).json()["data"]["batches"]
    no_note = run(
        "batch", "deliver", view["batchId"], "--ack", *AGENT, "--apply", code=2
    )
    assert no_note["error"]["code"] == "USAGE_EMPTY_TEXT"
    with_doc = run(
        "batch", "deliver", view["batchId"], "--ack", "--note", "Read.",
        "--records", TOPIC, *AGENT, "--apply", code=2,
    )  # fmt: skip
    assert with_doc["error"]["code"] == "USAGE_BAD_OPTION"


def test_another_batch_refuses_acknowledgement(world):
    rewrite = world.batch("rewrite")
    research = world.batch("research")
    free = world.batch("free", instruction="Record the point.")
    for batch_id in (rewrite, research, free):
        for apply in ((), ("--apply",)):
            refused = run(
                "batch", "deliver", batch_id, "--ack", "--note", "Read.", *AGENT,
                *apply, code=5,
            )  # fmt: skip
            assert refused["error"]["code"] == "BATCH_DELIVERY_MISMATCH", batch_id
        assert instruction(batch_id)["status"] == "open"


# ---- replying to an annotation ------------------------------------------------------


def reply_body(world, text="**Read.** The formula $x^2$ holds.\n"):
    path = world.scratch / "reply.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_reply_previews_then_writes_and_is_append_only(world):
    address = f"{world.doc['doc_id']}/ANN-1"
    ann = world.draft("A placeholder comment.")["annotation"]
    assert ann["category"] == "read"
    drafts = run(
        "reply", address, "--body-file", reply_body(world), *AGENT, code=3
    )
    assert drafts["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert "not published" in drafts["error"]["message"]
    batch = world.draft("A second placeholder comment.")["batch"]
    world.post_publish(batch, action="rewrite")
    first = world.page()["annotations"][0]
    address = first["address"]
    assert first["category"] == "read"
    preview = run("reply", address, "--body-file", reply_body(world), *AGENT, code=4)
    assert preview["data"]["applied"] is False
    assert rows("SELECT * FROM annotation_replies") == []
    written = run(
        "reply", address, "--body-file", reply_body(world), *AGENT, "--apply"
    )["data"]
    assert written["reply"]["body"] == "**Read.** The formula $x^2$ holds.\n"
    assert written["reply"]["author_type"] == "agent"
    assert written["annotation"]["status"] == "open"
    second = run(
        "reply", address, "--body-file", reply_body(world, "A second reply.\n"),
        *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert second["reply"]["reply_id"] > written["reply"]["reply_id"]
    (page,) = [
        a for a in world.page()["annotations"] if a["address"] == address
    ]
    assert [r["body"] for r in page["replies"]] == [
        "**Read.** The formula $x^2$ holds.\n",
        "A second reply.\n",
    ]
    assert "<strong>Read.</strong>" in page["replies"][0]["bodyHtml"]
    assert any("reply" in command for command in audit_commands())


def test_reply_settled_closes_a_read_batch(world):
    batch = categories(world, "read", "read")
    (view,) = post_by_category(world, batch, {"read": 2}).json()["data"]["batches"]
    ids = [a["address"] for a in world.page()["annotations"]]
    assert len(ids) == 2
    settled = run(
        "reply", ids[0], "--body-file", reply_body(world), "--status", "settled",
        *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert settled["annotation"]["status"] == "settled"
    assert settled["annotation"]["status_by"] == "agent"
    assert settled["annotation"]["status_basis"] == settled["annotation"]["id"]
    assert settled["closedBatchIds"] == []
    assert instruction(view["batchId"])["status"] == "open"
    last = run(
        "reply", ids[1], "--body-file", reply_body(world), "--status", "settled",
        *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert last["closedBatchIds"] == [view["batchId"]]
    row = instruction(view["batchId"])
    assert (row["status"], row["closed_by"]) == ("closed", "agent:model-x")
    assert inbox()["batches"] == []
    unknown = run(
        "reply", ids[0], "--body-file", reply_body(world), "--status", "done",
        *AGENT, "--apply", code=2,
    )  # fmt: skip
    assert unknown["error"]["code"] == "USAGE_BAD_OPTION"


def test_an_answered_annotation_keeps_its_read_batch_open(world):
    """A read batch closes only when every annotation is settled or dismissed;
    one answered annotation still waits."""
    batch = categories(world, "read", "read")
    (view,) = post_by_category(world, batch, {"read": 2}).json()["data"]["batches"]
    ids = [a["address"] for a in world.page()["annotations"]]
    answered = run(
        "reply", ids[0], "--body-file", reply_body(world), "--status", "answered",
        *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert answered["annotation"]["status"] == "answered"
    settled = run(
        "reply", ids[1], "--body-file", reply_body(world), "--status", "settled",
        *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert settled["closedBatchIds"] == []
    assert instruction(view["batchId"])["status"] == "open"
    last = run(
        "reply", ids[0], "--body-file", reply_body(world, "Settled now.\n"),
        "--status", "settled", *AGENT, "--apply",
    )["data"]  # fmt: skip
    assert last["closedBatchIds"] == [view["batchId"]]
    assert instruction(view["batchId"])["status"] == "closed"
    assert inbox()["batches"] == []


def test_reply_needs_a_body_and_a_published_annotation(world):
    empty = world.scratch / "empty.md"
    empty.write_text("   \n", encoding="utf-8")
    missing = run(
        "reply", "ANN-0001", "--body-file", str(empty), *AGENT, "--apply", code=2
    )
    assert missing["error"]["code"] in ("USAGE_EMPTY_TEXT", "ADDRESS_NOT_FOUND")
    assert rows("SELECT * FROM annotation_replies") == []


def test_the_todo_names_the_acknowledgement_command(world):
    from expnote.research import todos
    from expnote.research.view import open_view

    batch = categories(world, "read")
    (view,) = post_by_category(world, batch, {"read": 1}).json()["data"]["batches"]
    with open_view("mockid", refresh=False) as project_view:
        steps, _ = todos.next_steps(project_view)
    (step,) = [
        s
        for s in steps["steps"]
        if s["kind"] == "methodology-batch" and s["ref"] == view["batchId"]
    ]
    assert f"batch deliver {view['batchId']} --ack --note" in step["action"]
    # The printed commands name the project the batch belongs to.
    assert "--project mockid" in step["action"]
    assert "--project mockid" in step["command"]


# ---- the option set ------------------------------------------------------------------


def test_changing_the_option_set_changes_the_dialog(world):
    old_shown = world.shown()
    refused = run(
        "batch-actions", "set", "summary", "--label", "Summarise", "--delivers",
        "document", *AGENT, "--apply", code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    run(
        "batch-actions", "set", "summary", "--label", "Summarise the comments",
        "--delivers", "document", "--ordinal", "9", "--quote",
        "Add an option to summarise the comments.", *AGENT, "--apply",
    )  # fmt: skip
    run(
        "batch-actions", "set", "research", "--disable", "--quote",
        "Drop the research option.", *AGENT, "--apply",
    )  # fmt: skip
    keys = ["rewrite", "free", "record-only", "summary"]
    assert [a["key"] for a in world.page()["batchActions"]] == keys
    shown = world.shown()
    draft = world.draft("A placeholder comment.")
    stale = world.post_publish(
        draft["batch"], action="rewrite", shownActions=old_shown
    )
    assert stale.json()["error"]["code"] == "BATCH_ACTIONS_CHANGED"
    gone = world.post_publish(draft["batch"], action="research", shownActions=shown)
    assert gone.json()["error"]["code"] == "BATCH_ACTION_UNKNOWN"
    published = world.post_publish(
        draft["batch"], action="summary", shownActions=shown
    )
    assert published.status_code == 200, published.text
    batch_id = draft["batch"]["batch_id"]
    assert instruction(batch_id)["action_key"] == "summary"
    in_use = run(
        "batch-actions", "set", "summary", "--delivers", "version", "--quote",
        "Make it a new version.", *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert in_use["error"]["code"] == "BATCH_ACTION_IN_USE"
    for key in ("rewrite", "free", "record-only"):
        run(
            "batch-actions", "set", key, "--disable", "--quote", "Fewer options.",
            *AGENT, "--apply",
        )  # fmt: skip
    last = run(
        "batch-actions", "set", "summary", "--disable", "--quote", "None at all.",
        *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert "at least one" in last["error"]["message"]
    choice = {
        "question": "Rename the option summary?",
        "shown": [{"label": "yes", "act": "set"}, {"label": "no", "act": "keep"}],
        "selected": "yes",
    }
    unshown = run(
        "batch-actions", "set", "summary", "--label", "A label never shown",
        "--choice", json.dumps(choice), *AGENT, "--apply", code=7,
    )  # fmt: skip
    assert unshown["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    named = {**choice, "description": "New label: A shorter label"}
    run(
        "batch-actions", "set", "summary", "--label", "A shorter label",
        "--choice", json.dumps(named), *AGENT, "--apply",
    )  # fmt: skip
    assert [a["label"] for a in world.page()["batchActions"]] == ["A shorter label"]


# ---- the dialog in the page ----------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="node not found")
def test_dialog_dom(world, tmp_path):
    payload = tmp_path / "actions.json"
    payload.write_text(json.dumps(world.page()["batchActions"]), encoding="utf-8")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "batch_dialog.mjs"],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            "BATCH_ACTIONS": str(payload),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout


def _catalog_entries(locale):
    """The discussions catalog for one locale as {key: value} (classic-script file)."""
    import re

    path = (
        Path(__file__).resolve().parents[2]
        / "expnote/research/static"
        / f"i18n-discussions-{locale}.js"
    )
    text = path.read_text(encoding="utf-8")
    entries = {}
    for key, raw in re.findall(r'"((?:disc|ann)\.[^"]+)":\s*("(?:[^"\\]|\\.)*")', text):
        entries[key] = json.loads(raw)
    return entries


def test_stock_batch_action_display_localization_catalog():
    """Stock display labels localize in en/zh; zh/mixed keep the seed label verbatim.

    Only the display label is localized, and only for the exact stock tuples in
    `batch_actions.json`; the stored label (in `shownActions`) stays the seed text,
    so a customized action can never be silently relabelled.

    The page's catalogs are the frontend's: an action added to the seed (a new
    category's, say) is checked here once its catalog entry exists, and a
    catalog entry for an action the seed no longer holds is a failure.
    """
    seed = [
        {**row, "key": row.pop("action_key"), "needsText": bool(row.pop("needs_text"))}
        for row in json.loads(
            (
                Path(__file__).resolve().parents[2]
                / "expnote/research/methodology_data/batch_actions.json"
            ).read_text(encoding="utf-8")
        )
    ]
    en, zh, mixed = (_catalog_entries(loc) for loc in ("en", "zh", "mixed"))
    golden = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "tests/research/js/i18n-discussions.golden.json"
        ).read_text(encoding="utf-8")
    )
    assert set(golden) == set(mixed), "golden locks exactly the mixed catalog"
    seed_keys = {f"ann.batchAction.{row['key']}": row["label"] for row in seed}
    assert {key for key in golden if key.startswith("ann.batchAction.")} <= set(
        seed_keys
    ), "a catalog entry names an action the seed no longer holds"
    for key, label in seed_keys.items():
        if key not in golden:
            continue
        assert zh[key] == label, key
        assert mixed[key] == label, key
        assert golden[key] == label, key
        assert en[key] and not any("\u3400" <= ch <= "\u9fff" for ch in en[key]), key
        assert en[key] != label, f"en display label differs for {key}"


# ---- the publish request (rewrite / research / a note) -------------------------------


def post_request(world, batch, request, counts):
    return world.client.post(
        P + "/batches/" + batch["batch_id"] + "/publish",
        headers=world.headers,
        json={
            "expectedVersion": batch["version"],
            "request": request,
            "counts": counts,
        },
    )


def asked_words(batch_id):
    row = instruction(batch_id)
    return json.loads(row["request_json"]) if row and row["request_json"] else None


@pytest.mark.parametrize(
    "asked",
    [
        {"rewrite": True, "research": False, "note": ""},
        {"rewrite": False, "research": True, "note": ""},
        {"rewrite": True, "research": True, "note": ""},
        {"rewrite": False, "research": False, "note": ""},
    ],
)
def test_publishing_with_a_request_makes_one_send_batch(world, asked):
    """The `send` drafts (every category but `note`) form ONE published batch
    instructed with the reserved `request` action; the `note` drafts form a
    batch closed at once as the user's notes."""
    batch = categories(world, None, "read", "revise", "note", "note")
    posted = post_request(world, batch, asked, {"send": 3, "notes": 2})
    assert posted.status_code == 200, posted.text
    sent, notes = posted.json()["data"]["batches"]
    assert sent["batchId"] == batch["batch_id"]
    assert sent["request"] == asked
    assert sent["category"] is None
    assert sent["action"]["key"] == "request:send"
    assert sent["action"]["delivers"] == "any"
    assert sent["state"] == "open"
    assert len(sent["annotations"]) == 3
    assert notes["request"] is None
    assert (notes["category"], notes["state"]) == ("note", "notes")
    assert len(notes["annotations"]) == 2
    # The notes are the user's, closed at publishing; the send drafts wait.
    assert sorted(posted.json()["data"]["settled"]) == sorted(notes["annotations"])
    assert {a["status"] for a in annotations(notes["batchId"])} == {"settled"}
    assert {a["status"] for a in annotations(sent["batchId"])} == {"open"}
    # The request is stored with the instruction, not as an option label.
    assert instruction(sent["batchId"])["action_key"] == "request:send"
    assert asked_words(sent["batchId"]) == asked
    assert instruction(notes["batchId"])["action_key"] == "category:note"
    # The click is the user's words, with the page's own summary.
    words = rows("SELECT * FROM user_words WHERE words_id=?", sent["wordsId"])[0]
    wanted = " + ".join(n for n in ("rewrite", "research") if asked[n]) or "read only"
    shown = json.loads(words["shown_json"])
    assert (words["kind"], words["relayed_by"]) == ("page", "web")
    assert shown["description"] == f"Publish 3 annotations: {wanted}"
    assert json.loads(words["selected_json"]) == ["request:send"]
    # Only the send batch waits for the agent.
    assert [b["batchId"] for b in inbox()["batches"]] == [sent["batchId"]]


def test_the_request_note_is_trimmed_and_reads_in_the_click(world):
    batch = categories(world, "read", "dispatch")
    posted = post_request(
        world,
        batch,
        {"rewrite": True, "research": True, "note": "  quote §3 only  "},
        {"send": 2, "notes": 0},
    )
    assert posted.status_code == 200, posted.text
    (sent,) = posted.json()["data"]["batches"]
    assert sent["request"] == {
        "rewrite": True,
        "research": True,
        "note": "quote §3 only",
    }
    words = rows("SELECT * FROM user_words WHERE words_id=?", sent["wordsId"])[0]
    shown = json.loads(words["shown_json"])
    assert shown["description"] == (
        "Publish 2 annotations: rewrite + research; note: quote §3 only"
    )


def test_a_notes_only_publish_refuses_a_request_to_act(world):
    """A request sends the agent work; with only notes there is none. A request
    that asks for a rewrite, research or carries the user's note is refused
    (422, USAGE_BAD_OPTION) and writes nothing, while the empty request still
    publishes the notes."""
    batch = categories(world, "note", "note")
    for asked, counts in (
        ({"rewrite": True, "research": False, "note": ""}, {"send": 0, "notes": 2}),
        ({"rewrite": False, "research": True, "note": ""}, {"send": 0, "notes": 2}),
        (
            {"rewrite": False, "research": False, "note": "see §3"},
            {"send": 0, "notes": 2},
        ),
    ):
        refused = post_request(world, batch, asked, counts)
        assert refused.status_code == 422, (asked, refused.text)
        error = refused.json()["error"]
        assert error["code"] == "USAGE_BAD_OPTION"
        assert error["message"] == (
            "nothing is sent to the agent; the request needs at least one "
            "annotation to send"
        )
    assert rows("SELECT * FROM batch_instructions") == []
    assert {a["visibility"] for a in annotations(batch["batch_id"])} == {"draft"}
    posted = post_request(
        world,
        batch,
        {"rewrite": False, "research": False, "note": ""},
        {"send": 0, "notes": 2},
    )
    assert posted.status_code == 200, posted.text
    (notes,) = posted.json()["data"]["batches"]
    assert notes["batchId"] == batch["batch_id"]
    assert (notes["category"], notes["state"]) == ("note", "notes")
    assert notes["request"] is None
    assert instruction(notes["batchId"])["action_key"] == "category:note"
    assert {a["status"] for a in annotations(notes["batchId"])} == {"settled"}
    assert inbox()["batches"] == []


def test_a_request_publish_refuses_stale_counts(world):
    batch = categories(world, "read", "read", "note", "note")
    ask = {"rewrite": True, "research": False, "note": ""}
    for counts in (
        {"send": 2, "notes": 1},
        {"send": 3, "notes": 2},
        {"send": 2},
        {"send": 2, "notes": 3},
    ):
        refused = post_request(world, batch, ask, counts)
        assert refused.status_code == 409, (counts, refused.text)
        assert refused.json()["error"]["code"] == "BATCH_DRAFTS_CHANGED", counts
    assert rows("SELECT * FROM batch_instructions") == []
    # A draft added after the page loaded changes the counts too.
    world.draft("A draft the page has not seen.")
    added = post_request(world, batch, ask, {"send": 2, "notes": 2})
    assert added.status_code == 409, added.text
    assert added.json()["error"]["code"] == "BATCH_DRAFTS_CHANGED"
    # An edit that leaves the counts alone is a version CONFLICT.
    ann = rows("SELECT * FROM annotations WHERE visibility='draft' ORDER BY number")[0]
    edited = world.client.patch(
        P + "/annotations/" + ann["id"],
        headers=world.headers,
        json={"expectedVersion": ann["version"], "body": "An edited placeholder."},
    )
    assert edited.status_code == 200, edited.text
    stale = post_request(world, batch, ask, {"send": 3, "notes": 2})
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "CONFLICT"
    assert rows("SELECT * FROM batch_instructions") == []


def test_a_request_needs_the_dialog_shape(world):
    batch = categories(world, "read")
    unknown = post_request(
        world,
        batch,
        {"rewrite": True, "research": False, "note": "", "shout": True},
        {"send": 1, "notes": 0},
    )
    assert unknown.status_code == 422, unknown.text
    assert unknown.json()["error"]["code"] == "USAGE_BAD_OPTION"
    flag = post_request(
        world,
        batch,
        {"rewrite": "yes", "research": False, "note": ""},
        {"send": 1, "notes": 0},
    )
    assert flag.status_code == 422, flag.text
    counts = post_request(
        world, batch, {"rewrite": True, "research": False, "note": ""}, {"send": "1"}
    )
    assert counts.status_code == 422, counts.text
    assert rows("SELECT * FROM batch_instructions") == []
    assert [a["visibility"] for a in annotations(batch["batch_id"])] == ["draft"]


@pytest.mark.parametrize("how", ["ack", "records", "version", "document"])
def test_a_request_batch_takes_every_delivery_kind(world, how):
    """A request asks for what its boxes said, but closes on any of the four
    delivery kinds the agent has, `--note` and all."""
    batch = categories(world, "read")
    (view,) = post_request(
        world,
        batch,
        {"rewrite": False, "research": False, "note": ""},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    batch_id = view["batchId"]
    if how == "ack":
        done = run(
            "batch", "deliver", batch_id, "--ack", "--note", "Read it.", *AGENT,
            "--apply",
        )["data"]  # fmt: skip
        assert instruction(batch_id)["delivery_note"] == "Read it."
    elif how == "records":
        made = run(
            "decision", "new", "--title", "Placeholder", "--question",
            "Which placeholder option applies here?", "--option", "a=First",
            "--option", "b=Second", "--topic", TOPIC, *AGENT, "--apply",
        )["data"]["decision"]["id"]  # fmt: skip
        done = run(
            "batch", "deliver", batch_id, "--records", made, "--note",
            "Recorded it.", *AGENT, "--apply",
        )["data"]  # fmt: skip
        assert json.loads(instruction(batch_id)["delivered_records_json"]) == [made]
    elif how == "version":
        done = run(
            "doc", "publish", world.doc["doc_id"], "--from",
            world.source("v2.md", "A second placeholder line."),
            "--for-batch", batch_id, *AGENT, "--apply",
        )["data"]  # fmt: skip
        assert instruction(batch_id)["delivered_doc"] == world.doc["doc_id"]
    else:
        made_doc = run(
            "doc", "new", "--topic", TOPIC, "--kind", "report", "--slug",
            "elsewhere", "--title", "Elsewhere", "--from",
            world.source("e.md", "A new placeholder document."),
            "--for-batch", batch_id, *AGENT, "--apply",
        )["data"]  # fmt: skip
        done = made_doc
        assert instruction(batch_id)["delivered_doc"] == (
            made_doc["document"]["doc_id"]
        )
    assert done
    assert instruction(batch_id)["status"] == "closed"
    assert {a["status"] for a in annotations(batch_id)} == {"settled"}
    assert view["state"] != "delivered"  # the view was read before delivering
    assert run("show", batch_id)["data"]["record"]["batch"]["state"] == "delivered"
    assert inbox()["batches"] == []


# ---- the slim inbox ------------------------------------------------------------------


def test_the_inbox_gives_the_slim_shape_and_full(world):
    """`inbox --json` is concise: per batch what it asks, the annotations'
    address/section/lines/quote/body, and the exact command that closes it.
    `--full` is the complete shape."""
    batch = None
    for index in (1, 2):
        batch = world.draft(
            f"Placeholder comment {index}.",
            category="read",
            anchor={
                "exact": "placeholder",
                "sectionPath": ["Placeholder", "Part"],
            },
        )["batch"]
    (view,) = post_request(
        world,
        batch,
        {"rewrite": True, "research": False, "note": "look at §3"},
        {"send": 2, "notes": 0},
    ).json()["data"]["batches"]
    slim = run("inbox")["data"]
    (entry,) = slim["batches"]
    assert set(entry) == {
        "batch", "doc", "version", "topic", "request", "action",
        "annotations", "close",
    }
    assert entry["batch"] == view["batchId"]
    assert entry["doc"] == world.doc["doc_id"]
    assert (entry["version"], entry["topic"]) == (1, TOPIC)
    assert entry["request"] == {
        "rewrite": True,
        "research": False,
        "note": "look at §3",
    }
    assert entry["action"] is None
    assert len(entry["annotations"]) == 2
    item = entry["annotations"][0]
    assert set(item) == {"addr", "section", "lines", "quote", "body"}
    assert item["addr"].startswith(world.doc["doc_id"] + "/ANN-")
    assert item["quote"] == "placeholder"
    assert item["lines"] == [10, 10]
    assert (item["section"], item["body"]) == ("Part", "Placeholder comment 1.")
    assert entry["close"].startswith(
        f"expnote methodology doc publish {world.doc['doc_id']} --from <file> "
        f"--for-batch {view['batchId']}"
    )
    assert "batch deliver" in entry["close"]
    # The words, the archive marks and the anchors' noise are not in it.
    assert not {"words", "wordsId", "sha256", "excerpt", "match"} & set(entry)
    assert "source" not in item
    # `--full` is the shape before requests and asks.
    full = run("inbox", "--full")["data"]
    (record,) = full["batches"]
    assert record["batchId"] == view["batchId"]
    assert record["request"] == entry["request"]
    assert record["words"]
    assert record["annotations"][0]["exact"] == "placeholder"
    assert record["annotations"][0]["source"]["lineStart"] == 10
    # Both shapes carry the same top-level fields.
    assert set(full) == set(slim)


def test_the_slim_inbox_names_a_category_and_an_uninstructed_batch(world):
    read = categories(world, "read")
    (by_category,) = post_by_category(world, read, {"read": 1}).json()["data"][
        "batches"
    ]
    data = run("inbox")["data"]
    (entry,) = data["batches"]
    assert entry["request"] is None
    assert entry["action"] == "read"
    assert entry["close"].startswith(
        f"expnote methodology batch deliver {by_category['batchId']} --ack --note"
    )
    # An uninstructed batch: the same shape, with no request and the command
    # that asks the user for one.
    waiting = old_publish(world)
    data = run("inbox")["data"]
    (uninstructed,) = data["uninstructed"]
    assert set(uninstructed) == {
        "batch", "doc", "version", "topic", "request", "action",
        "annotations", "close",
    }
    assert uninstructed["batch"] == waiting
    assert (uninstructed["request"], uninstructed["action"]) == (None, None)
    assert uninstructed["close"].startswith(
        f"expnote methodology batch instruct {waiting} --action <key>"
    )


@pytest.mark.parametrize("rewrite", [True, False])
def test_a_rewrite_request_points_at_the_asks_on_its_version(world, rewrite):
    """The asks stay out of every batch; a request to rewrite counts every
    ask on its version (answered ones too, and only its version: another
    version's ask is not counted) and names the command that shows them. That
    command lists exactly the asks counted -- the same questions, answered or
    not -- since the passages asked about are the unclear ones."""
    page = world.page()
    addresses = []
    for body in ("What does this mean?", "And this?"):
        asked = world.client.post(
            P + "/docs/" + page["doc_id"] + "/asks",
            headers=world.headers,
            json={
                "expectedSha256": page["sha256"],
                "anchor": {"exact": "placeholder"},
                "body": body,
            },
        )
        assert asked.status_code == 200, asked.text
        addresses.append(asked.json()["data"]["annotation"]["address"])
    # Answer the first: it stays an ask on the version, no longer awaiting.
    reply_file = world.scratch / "answer.md"
    reply_file.write_text("Because the placeholder holds.\n", encoding="utf-8")
    run(
        "reply", addresses[0], "--body-file", str(reply_file),
        "--agent", "model-x", "--apply",
    )  # fmt: skip
    batch = world.draft("Placeholder comment.", category="read")["batch"]
    request = {"rewrite": rewrite, "research": not rewrite, "note": ""}
    posted = post_request(world, batch, request, {"send": 1, "notes": 0})
    assert posted.status_code == 200, posted.text
    # An ask on another version is that version's, not this one's.
    world.publish(page["doc_id"], "A second placeholder line.", "--force-unread")
    other = world.page()
    elsewhere = world.client.post(
        P + "/docs/" + page["doc_id"] + "/asks",
        headers=world.headers,
        json={
            "expectedSha256": other["sha256"],
            "anchor": {"exact": "placeholder"},
            "body": "And the second version?",
        },
    )
    assert elsewhere.status_code == 200, elsewhere.text
    (entry,) = run("inbox")["data"]["batches"]
    assert [a["body"] for a in entry["annotations"]] == ["Placeholder comment."]
    # The inbox's own asks stay the ones awaiting the agent, any version.
    assert [a["addr"] for a in run("inbox")["data"]["asks"]] == [
        addresses[1],
        elsewhere.json()["data"]["annotation"]["address"],
    ]
    if not rewrite:
        assert "asks" not in entry
        return
    show = (
        f"expnote methodology doc show {page['doc_id']} --project mockid "
        "--version 1 --annotations --json"
    )
    assert entry["asks"] == {"count": 2, "show": show}
    full = [
        b
        for b in run("inbox", "--full")["data"]["batches"]
        if b["batchId"] == entry["batch"]
    ]
    assert full[0]["asks"] == entry["asks"]
    shown = run("doc", "show", page["doc_id"], "--version", "1", "--annotations")[
        "data"
    ]
    assert len(shown["asks"]) == entry["asks"]["count"]
    assert [a["addr"] for a in shown["asks"]] == addresses
    assert [a["status"] for a in shown["asks"]] == ["answered", "open"]
    out = invoke("methodology", "inbox")
    assert "asks on this version: 2 (expnote methodology doc show" in out.stdout


def test_the_inbox_text_lists_asks_and_batches(world):
    batch = categories(world, "read")
    (view,) = post_request(
        world,
        batch,
        {"rewrite": True, "research": True, "note": "see §2"},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    out = invoke("methodology", "inbox")
    assert "    note: see §2" in out.stdout
    assert out.exit_code == 0, out.output
    assert f"{view['batchId']} ({world.doc['doc_id']} v1, rewrite + research)" in (
        out.stdout
    )
    assert "close: expnote methodology doc publish" in out.stdout
    assert "cursor" in out.stdout


def test_the_close_command_runs_as_printed(world):
    """`inbox` prints the whole command that closes a request batch, the
    agent and `--apply` included: filling the placeholders and running it
    closes the batch, with no preview and no USAGE_BAD_ACTOR."""
    batch = categories(world, "read")
    (view,) = post_request(
        world,
        batch,
        {"rewrite": False, "research": False, "note": ""},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    (entry,) = run("inbox")["data"]["batches"]
    commands = entry["close"].split(" or ")
    (ack,) = [c for c in commands if "--ack" in c]
    assert ack.endswith("--agent <model> --apply")
    assert all(c.endswith("--agent <model> --apply") for c in commands)
    import shlex

    args = shlex.split(
        ack.removeprefix("expnote methodology ")
        .replace("<model>", "model-x")
        .replace("<line>", "Read it.")
    )
    done = run(*args)["data"]
    assert done["batch"]["batchId"] == view["batchId"]
    assert done["batch"]["state"] == "delivered"
    assert instruction(view["batchId"])["delivery_note"] == "Read it."
    assert run("inbox")["data"]["batches"] == []


def test_the_slim_inbox_carries_a_free_form_instruction(world):
    """The legacy `free` option asks in the user's own sentence: the slim
    entry carries that text (`instruction`), so the agent sees what was asked
    without the full record; a request, or a category batch, has no key."""
    batch_id = world.batch("free", instruction="Close the placeholder gap.")
    (entry,) = run("inbox")["data"]["batches"]
    assert entry["batch"] == batch_id
    assert entry["request"] is None
    assert entry["instruction"] == "Close the placeholder gap."
    out = invoke("methodology", "inbox")
    assert "    instruction: Close the placeholder gap." in out.stdout
    # The full shape carries it too, and a request's empty text adds no key.
    assert run("inbox", "--full")["data"]["batches"][0]["instruction"] == (
        "Close the placeholder gap."
    )
    draft = world.draft("A placeholder comment.")
    (request,) = post_request(
        world,
        draft["batch"],
        {"rewrite": True, "research": False, "note": ""},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    listed = {b["batch"]: b for b in run("inbox")["data"]["batches"]}
    assert listed[batch_id]["instruction"] == "Close the placeholder gap."
    assert "instruction" not in listed[request["batchId"]]


def test_inbox_full_in_text_mode_prints_the_complete_record(world):
    """`--full` without `--json` prints what `inbox` printed before the slim
    shape existed -- the complete record of each batch, the user's words and
    the anchors included -- while the default text output stays compact."""
    batch = categories(world, "read")
    (view,) = post_request(
        world,
        batch,
        {"rewrite": True, "research": False, "note": "look at §2"},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    out = invoke("methodology", "inbox", "--full")
    assert out.exit_code == 0, out.output
    full = json.loads(out.stdout)
    (entry,) = full["batches"]
    assert entry["batchId"] == view["batchId"]
    assert entry["words"] and entry["wordsId"] is not None
    assert entry["annotations"][0]["exact"] == "placeholder"
    assert entry["annotations"][0]["source"]["lineStart"] == 10
    assert entry["request"] == {
        "rewrite": True,
        "research": False,
        "note": "look at §2",
    }
    # The default text form is the compact one, not JSON.
    compact = invoke("methodology", "inbox")
    assert compact.stdout.startswith("batches:")
    assert '"batchId"' not in compact.stdout


SECOND = "mocktwo"
P2 = "/api/research/projects/mocktwo/discussions"


def register_second(tmp_path):
    """A second registered project (`mocktwo`) with a vault of its own."""
    from minivault import IMAGES_REL, PROFILE_FIXTURE, build_vault
    from writekit import age_tree

    root, proj = build_vault(tmp_path / "two")
    note = proj / PROFILE_FIXTURE.name
    note.write_text(
        note.read_text(encoding="utf-8").replace(
            'project_id: "mockid"', 'project_id: "mocktwo"'
        ),
        encoding="utf-8",
    )
    made = invoke(
        "project", "register", "--vault-root", root, "--project-dir", proj,
        "--images-dir", root / IMAGES_REL, "--profile-note", note,
        "--id", SECOND, "--quiet-window-seconds", "0", "--json",
    )  # fmt: skip
    assert made.exit_code == 0, made.output
    age_tree(root)


def second_batch(world):
    """A request batch in `mocktwo`, carrying the same ids as mockid's."""
    run(
        "topic", "new", TOPIC, "--title", "Placeholder", "--project", SECOND,
        "--apply",
    )  # fmt: skip
    made = run(
        "doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "two",
        "--title", "Two",
        "--from", world.source("two.md", "Second line of placeholder text."),
        "--project", SECOND, *AGENT, "--apply",
    )  # fmt: skip
    assert made["data"]["document"]["doc_id"] == "DOC-0001"
    page = world.client.get(P2 + "/docs/DOC-0001").json()["data"]
    draft = world.client.post(
        P2 + "/docs/DOC-0001/drafts",
        headers=world.headers,
        json={
            "expectedSha256": page["sha256"],
            "body": "A placeholder comment.",
            "anchor": {"exact": "placeholder"},
        },
    )
    assert draft.status_code == 200, draft.text
    batch = draft.json()["data"]["batch"]
    posted = world.client.post(
        P2 + "/batches/" + batch["batch_id"] + "/publish",
        headers=world.headers,
        json={
            "expectedVersion": batch["version"],
            "request": {"rewrite": False, "research": False, "note": ""},
            "counts": {"send": 1, "notes": 0},
        },
    )
    assert posted.status_code == 200, posted.text
    return posted.json()["data"]["batches"][0]["batchId"]


def test_printed_commands_act_on_the_project_they_came_from(world, tmp_path):
    """The commands `inbox` prints name the project of the store they came
    from. With another project active and holding the same DOC and BAT ids,
    running them as printed must deliver mockid's batch, never the active
    project's."""
    import shlex

    asked = world.client.post(
        P + "/docs/" + world.doc["doc_id"] + "/asks",
        headers=world.headers,
        json={
            "expectedSha256": world.page()["sha256"],
            "anchor": {"exact": "placeholder"},
            "body": "What does the placeholder mean?",
        },
    )
    assert asked.status_code == 200, asked.text
    batch = categories(world, "read")
    (mine,) = post_request(
        world,
        batch,
        {"rewrite": False, "research": False, "note": ""},
        {"send": 1, "notes": 0},
    ).json()["data"]["batches"]
    assert (world.doc["doc_id"], mine["batchId"]) == ("DOC-0001", "BAT-0001")
    # The second project repeats both ids; make it the active one.
    register_second(tmp_path)
    assert second_batch(world) == "BAT-0001"
    used = invoke("project", "use", SECOND, "--json")
    assert used.exit_code == 0, used.output
    # The printed close (JSON) and reply (text) commands all name mockid.
    (entry,) = run("inbox", "--project", "mockid")["data"]["batches"]
    commands = entry["close"].split(" or ")
    assert commands and all("--project mockid" in c for c in commands)
    out = invoke("methodology", "inbox", "--project", "mockid")
    assert out.exit_code == 0, out.output
    assert (
        "close: expnote methodology batch deliver BAT-0001 --ack --note "
        '"<line>" --project mockid --agent <model> --apply'
    ) in out.stdout
    assert (
        "reply: expnote methodology reply DOC-0001/ANN-1 --project mockid "
        "--body-file <file> --agent <model> --apply"
    ) in out.stdout
    # Run the ack command as printed: it closes mockid's batch.
    (ack,) = [c for c in commands if "--ack" in c]
    args = shlex.split(
        ack.removeprefix("expnote methodology ")
        .replace("<model>", "model-x")
        .replace("<line>", "Read it.")
    )
    done = run(*args)["data"]
    assert done["batch"]["batchId"] == mine["batchId"]
    assert run("inbox", "--project", "mockid")["data"]["batches"] == []
    # mocktwo's own BAT-0001 still waits, untouched.
    (other,) = run("inbox", "--project", SECOND)["data"]["batches"]
    assert other["batch"] == "BAT-0001"


def test_publishing_without_counts_is_usage_bad_value(world):
    """A publish that carries a request (or `byCategory`) and no `counts`
    object is 422 USAGE_BAD_VALUE, the code the errors doc lists."""
    batch = categories(world, "read")
    for choice in (
        {"request": {"rewrite": True, "research": False, "note": ""}},
        {"byCategory": True},
    ):
        response = world.client.post(
            P + "/batches/" + batch["batch_id"] + "/publish",
            headers=world.headers,
            json={"expectedVersion": batch["version"], **choice},
        )
        assert response.status_code == 422, (choice, response.text)
        assert response.json()["error"]["code"] == "USAGE_BAD_VALUE", choice

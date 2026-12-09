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
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from writekit import invoke, registered_vault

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

    def draft(self, body, doc=None):
        doc = doc or self.page()
        response = self.client.post(
            P + "/docs/" + doc["doc_id"] + "/drafts",
            headers=self.headers,
            json={
                "expectedSha256": doc["sha256"],
                "body": body,
                "anchor": {"exact": "placeholder"},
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
    return run("inbox")["data"]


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


def test_dialog_offers_all_four_options(world):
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
        "--delivers", "document", "--ordinal", "5", "--quote",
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
    for row in seed:
        key = f"ann.batchAction.{row['key']}"
        assert zh[key] == row["label"], key
        assert mixed[key] == row["label"], key
        assert golden[key] == row["label"], key
        assert en[key] and not any("\u3400" <= ch <= "\u9fff" for ch in en[key]), key
        assert en[key] != row["label"], f"en display label differs for {key}"

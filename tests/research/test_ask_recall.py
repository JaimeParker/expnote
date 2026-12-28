"""Recalling a sent Ask back to an ordinary draft (schema v20).

A published, independent (no batch), ui-origin, user-authored, open Ask
(`ask=1`) that nothing has answered, delivered, linked, archived or
referenced — and that is not on an Overview document — returns to a draft
on its original document version: same id, number, scope, anchor and body,
as an ordinary feedback draft in a draft batch on that version. The recall
is one tightly bound exception in the three published-annotation triggers,
keyed to the `recall-ask` annotation event written in the same transaction;
a bare SQL rewrite of a published annotation still fails.

All content is invented placeholder text; paper stores only.
"""

import hashlib
import json
import sqlite3

import pytest

from expnote.research import annotation_store as st
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

SHA = "abc"
AT = "2026-01-01T00:00:00"
OVERVIEW_KINDS = ("plan", "evidence", "result", "analysis")


def seeded():
    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("round", title="Round")
        store.create_doc(
            "DOC-0001",
            round_id="round",
            doc_kind="document",
            slug="test",
            title="Test",
            file_key="discussions/round/reports/01_test.md",
            sha256=SHA,
            report_seq=1,
        )
    return store


def ann_row(store, ann_id):
    return store.get("annotations", ann_id)


def batch_row(store, batch_id):
    return store.get("review_batches", batch_id)


def make_ask(store, body="a question for the agent", **kwargs):
    """A new independent Ask: published at once, in no batch."""
    with store.transaction():
        ask = store.add_annotation(
            "DOC-0001",
            expected_version=SHA,
            body=body,
            anchor={"exact": body},
            ask=True,
            intent="question",
            **kwargs,
        )
        return ann_row(store, ask["id"])


def make_draft(store, body, *, batch_id=None, intent=None, category="read"):
    with store.transaction():
        if batch_id is None:
            batch_id = store.create_batch(
                "DOC-0001", expected_version=SHA, author_id="user"
            )["batch_id"]
        ann = store.add_annotation(
            "DOC-0001",
            expected_version=SHA,
            body=body,
            anchor={"exact": body},
            batch_id=batch_id,
            category=category,
            intent=intent,
        )
    return batch_id, ann


def send_now(store, ann):
    batch_id = ann["batch_id"]
    return ms.send_draft_now(
        store,
        ann["id"],
        expected_version=ann["version"],
        expected_batch_version=batch_row(store, batch_id)["version"],
        expected_sha256=SHA,
        intent="question",
    )


def recall(store, ann, **overrides):
    call = {"expected_version": ann["version"], "expected_sha256": SHA}
    call.update(overrides)
    return ms.recall_ask(store, ann["id"], **call)


def refused(code, fn, *args, **kwargs):
    with pytest.raises(ResearchError) as caught:
        fn(*args, **kwargs)
    assert caught.value.code == code, (caught.value.code, caught.value.message)
    return caught.value


def count(store, table, where="1", params=()):
    return store.conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE {where}", params
    ).fetchone()[0]


# ---- the recall itself -------------------------------------------------------


def test_a_new_ask_recalls_to_an_ordinary_feedback_draft():
    with seeded() as store:
        ask = make_ask(store)
        assert ms.can_recall_ask(store, ask) is True
        assert ms.recallable_ask_ids(store, ask["doc_id"]) == {ask["id"]}
        before_events = count(store, "annotation_events")
        recalled = recall(store, ask)
        # The draft keeps the published ask's identity and text.
        for key in (
            "id",
            "number",
            "scope_kind",
            "scope_id",
            "local_no",
            "doc_id",
            "version_seq",
            "version_sha256",
            "anchor_json",
            "body",
            "author_type",
            "author_id",
            "created_at",
            "kind",
            "origin",
            "topic_id",
        ):
            assert recalled[key] == ask[key], key
        assert recalled["visibility"] == "draft"
        assert recalled["status"] == "draft"
        assert recalled["ask"] == 0
        # No send-now ever happened: the ordinary feedback intent.
        assert recalled["intent"] == "comment"
        assert recalled["published_at"] is None
        assert recalled["version"] == ask["version"] + 1
        assert recalled["user_rev"] > ask["user_rev"]
        # A draft batch on the same document version now holds it.
        batch = batch_row(store, recalled["batch_id"])
        assert batch["status"] == "draft"
        assert (batch["doc_id"], batch["version_seq"], batch["version_sha256"]) == (
            "DOC-0001",
            ask["version_seq"],
            SHA,
        )
        assert batch["version"] == 1
        # The records identity of the published ask survives the recall.
        record = store.conn.execute(
            "SELECT kind FROM records WHERE rec_id=?", (ask["id"],)
        ).fetchone()
        assert record is not None and record[0] == "annotation"
        # One recall-ask event binds the before/after rows.
        events = store.conn.execute(
            "SELECT action, before, after FROM annotation_events "
            "WHERE entity_type='annotation' AND entity_id=? ORDER BY seq",
            (ask["id"],),
        ).fetchall()
        assert [e[0] for e in events][-1] == "recall-ask"
        assert json.loads(events[-1][1])["version"] == ask["version"]
        assert json.loads(events[-1][2])["batch_id"] == recalled["batch_id"]
        assert json.loads(events[-1][2])["visibility"] == "draft"
        # One event each for batch creation and recall.
        assert count(store, "annotation_events") == before_events + 2
        assert ms.can_recall_ask(store, recalled) is False
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_send_now_ask_restores_its_prior_intent_and_reuses_the_batch():
    with seeded() as store:
        batch_id, first = make_draft(store, "first draft", intent="question")
        _batch_id, second = make_draft(
            store, "second draft", intent=None, batch_id=batch_id
        )
        sent = send_now(store, first)
        assert sent["intent"] == "question" and sent["batch_id"] is None
        batch_before = batch_row(store, batch_id)
        recalled = recall(store, sent)
        # The intent the draft carried into send-now is restored.
        assert recalled["intent"] == "question"
        assert recalled["batch_id"] == batch_id
        # Joining the surviving draft batch moves its version once.
        assert batch_row(store, batch_id)["version"] == batch_before["version"] + 1
        assert ann_row(store, second["id"])["batch_id"] == batch_id


def test_a_send_now_ask_without_a_prior_intent_recalls_as_comment():
    with seeded() as store:
        _batch_id, draft = make_draft(store, "a plain draft", intent=None)
        sent = send_now(store, draft)
        recalled = recall(store, sent)
        assert recalled["intent"] == "comment"
        assert recalled["visibility"] == "draft"
        assert recalled["ask"] == 0


def test_recall_skips_a_draft_batch_on_another_version():
    with seeded() as store:
        with store.transaction():
            store.add_version("DOC-0001", expected_version=SHA, sha256="def")
            newer_batch = store.create_batch(
                "DOC-0001", expected_version="def", author_id="user"
            )
            store.add_annotation(
                "DOC-0001",
                expected_version="def",
                body="newer draft",
                anchor={},
                batch_id=newer_batch["batch_id"],
            )
            # An ask written on the first version, after the doc moved on.
            ask = store.add_annotation(
                "DOC-0001",
                expected_version=SHA,
                version_seq=1,
                body="asked on the first version",
                anchor={},
                ask=True,
                intent="question",
            )
        recalled = recall(store, ask)
        assert recalled["batch_id"] != newer_batch["batch_id"]
        batch = batch_row(store, recalled["batch_id"])
        assert batch["version_seq"] == 1
        assert batch["version_sha256"] == SHA


def test_a_recalled_draft_can_be_resent_and_then_batch_published():
    with seeded() as store:
        ask = make_ask(store)
        recalled = recall(store, ask)
        # Resending the recalled draft sends the same annotation again.
        resent = send_now(store, recalled)
        assert resent["id"] == ask["id"]
        assert resent["number"] == ask["number"]
        assert resent["local_no"] == ask["local_no"]
        assert resent["visibility"] == "published" and resent["ask"] == 1
        # Recalling again restores the intent carried into this send-now.
        recalled_again = recall(store, resent)
        assert recalled_again["intent"] == "comment"
        assert recalled_again["id"] == ask["id"]
        # Publishing its batch instead puts it back as a batched annotation,
        # which is no longer an independent ask to recall.
        with store.transaction():
            store.publish_batch(
                recalled_again["batch_id"],
                expected_version=batch_row(store, recalled_again["batch_id"])[
                    "version"
                ],
            )
        published = ann_row(store, ask["id"])
        assert published["visibility"] == "published"
        assert published["batch_id"] == recalled_again["batch_id"]
        assert ms.can_recall_ask(store, published) is False
        refused("CONFLICT", recall, store, published)


def test_deleting_a_recalled_draft_never_reuses_its_addresses():
    with seeded() as store:
        ask = make_ask(store)
        with store.transaction():
            store.ack("reader", [ask["id"]])
        recalled = recall(store, ask)
        batch_id = recalled["batch_id"]
        with store.transaction():
            store.delete_draft(recalled["id"], expected_version=recalled["version"])
        refused("ADDRESS_NOT_FOUND", ms._kind, store, ask["id"])
        later = make_ask(store, "a later ask")
        assert later["number"] > ask["number"]
        assert later["local_no"] > ask["local_no"]
        assert later["id"] != ask["id"]
        # The retired batch id is never handed out again either.
        with store.transaction():
            fresh = store.create_batch(
                "DOC-0001", expected_version=SHA, author_id="user"
            )
        assert fresh["batch_id"] != batch_id


def test_a_late_reply_is_refused_and_a_retry_creates_nothing():
    with seeded() as store:
        ask = make_ask(store)
        recalled = recall(store, ask)
        batches = count(store, "review_batches")
        events = count(store, "annotation_events")
        # The agent's late reply finds an unpublished annotation.
        with store.transaction(), pytest.raises(ResearchError):
            store.reply(
                ask["id"],
                expected_version=SHA,
                expected_ann_version=ask["version"],
                body="a late answer",
                author_type="agent",
                author_id="agent:model-x",
            )
        assert count(store, "annotation_replies") == 0
        # Retrying the recall — stale or current version — is a conflict and
        # creates no second batch, event or copy.
        refused("CONFLICT", recall, store, ask)
        refused(
            "CONFLICT",
            ms.recall_ask,
            store,
            ask["id"],
            expected_version=recalled["version"],
            expected_sha256=SHA,
        )
        assert count(store, "review_batches") == batches
        assert count(store, "annotation_events") == events
        assert ann_row(store, ask["id"])["version"] == recalled["version"]


def test_stale_version_or_sha_is_a_conflict_and_writes_nothing():
    with seeded() as store:
        ask = make_ask(store)
        before = ann_row(store, ask["id"])
        batches = count(store, "review_batches")
        events = count(store, "annotation_events")
        refused(
            "CONFLICT",
            ms.recall_ask,
            store,
            ask["id"],
            expected_version=ask["version"] + 9,
            expected_sha256=SHA,
        )
        refused(
            "CONFLICT",
            ms.recall_ask,
            store,
            ask["id"],
            expected_version=ask["version"],
            expected_sha256="not-the-asked-version",
        )
        assert ann_row(store, ask["id"]) == before
        assert count(store, "review_batches") == batches
        assert count(store, "annotation_events") == events


# ---- what may not be recalled -----------------------------------------------


def _fresh_ask_with(blocker):
    """A seeded store whose ask carries exactly one recall blocker."""
    store = seeded()
    ask = make_ask(store)
    if blocker == "reply":
        with store.transaction():
            store.reply(
                ask["id"],
                expected_version=SHA,
                expected_ann_version=ask["version"],
                body="an answer",
                author_type="agent",
                author_id="agent:model-x",
            )
    elif blocker == "outcome":
        store.conn.execute(
            "INSERT INTO annotation_outcomes(annotation_id, kind, note,"
            " target_json, actor, created_at, user_rev)"
            " VALUES(?, 'answered', 'delivered', '{}', 'agent:model-x', ?, 1)",
            (ask["id"], AT),
        )
    elif blocker == "link":
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by)"
            " VALUES('FIN-0001', 'finding', '', ?, 'system')",
            (AT,),
        )
        store.conn.execute(
            "INSERT INTO links(src, rel, dst, created_by, created_at)"
            " VALUES('FIN-0001', 'raised-in', ?, 'system', ?)",
            (ask["id"], AT),
        )
    elif blocker == "archive":
        store.conn.execute(
            "INSERT INTO adoptions(adoption_id,topics_json,counts_json,at,backup_dir)"
            " VALUES(1, '[]', '{}', ?, 'backup')",
            (AT,),
        )
        store.conn.execute(
            "INSERT INTO archive_marks(rec_id, source_table, source_key,"
            " adoption_id, marked_at) VALUES(?, 'annotations', ?, 1, ?)",
            (ask["id"], ask["id"], AT),
        )
    elif blocker == "reference":
        other = make_ask(store, "the settling ask")
        store.conn.execute(
            "UPDATE annotations SET status_basis=? WHERE id=?",
            (ask["id"], other["id"]),
        )
    elif blocker == "settled":
        with store.transaction():
            store.status(
                ask["id"],
                expected_version=ask["version"],
                status="settled",
                status_by="user",
            )
    elif blocker == "handled":
        store.conn.execute(
            "UPDATE annotations SET handled_at=?, handled_by='user' WHERE id=?",
            (AT, ask["id"]),
        )
    elif blocker == "batched":
        _batch_id, draft = make_draft(store, "batched draft", intent="question")
        with store.transaction():
            store.publish_batch(
                _batch_id,
                expected_version=batch_row(store, _batch_id)["version"],
            )
        ask = ann_row(store, draft["id"])
    elif blocker == "agent":
        with store.transaction():
            ask = store.add_annotation(
                "DOC-0001",
                expected_version=SHA,
                body="an agent ask",
                anchor={},
                ask=True,
                author_type="agent",
                author_id="agent:model-x",
            )
    elif blocker == "overview":
        with store.transaction():
            doc = store.ensure_doc(
                "plan", file_key="overview/plan.md", title="Plan", slug="plan"
            )
            sha = hashlib.sha256(b"An Overview plan").hexdigest()
            store.ensure_version(doc, sha256=sha, text="An Overview plan")
            ask = store.add_annotation(
                doc["doc_id"],
                expected_version=sha,
                body="an overview ask",
                anchor={},
                ask=True,
                intent="question",
            )
    else:  # pragma: no cover - a typo in a blocker name above
        raise AssertionError(blocker)
    return store, ann_row(store, ask["id"])


@pytest.mark.parametrize(
    "blocker",
    [
        "reply",
        "outcome",
        "link",
        "archive",
        "reference",
        "settled",
        "handled",
        "batched",
        "agent",
        "overview",
    ],
)
def test_an_ask_with_anything_on_it_cannot_be_recalled(blocker):
    store, ask = _fresh_ask_with(blocker)
    try:
        assert ms.can_recall_ask(store, ask) is False
        assert ask["id"] not in ms.recallable_ask_ids(store, ask["doc_id"])
        before = ann_row(store, ask["id"])
        refused(
            "CONFLICT",
            ms.recall_ask,
            store,
            ask["id"],
            expected_version=ask["version"],
            expected_sha256=ask["version_sha256"],
        )
        assert ann_row(store, ask["id"]) == before
    finally:
        store.conn.close()


def test_a_plain_draft_cannot_be_recalled():
    with seeded() as store:
        _batch_id, draft = make_draft(store, "never sent", intent="comment")
        assert ms.can_recall_ask(store, draft) is False
        refused("CONFLICT", recall, store, draft)
        assert ann_row(store, draft["id"])["visibility"] == "draft"


def test_can_recall_ask_tolerates_a_row_shaped_gap():
    with seeded() as store:
        assert ms.can_recall_ask(store, None) is False
        assert ms.can_recall_ask(store, {}) is False
        assert ms.can_recall_ask(store, {"id": "ANN-nope"}) is False


# ---- the schema still refuses every other rewrite ----------------------------


RECALL_SHAPE = (
    "visibility='draft', status='draft', ask=0, intent='comment',"
    " published_at=NULL, version=version+1"
)


def test_bare_sql_rewrites_of_a_published_ask_still_fail():
    with seeded() as store:
        ask = make_ask(store)
        side = make_ask(store, "another ask")
        # Once answered, the user's own words are frozen too (before that the
        # user may edit or delete them: see test_annotation_review).
        answered = make_ask(store, "an answered ask")
        store.conn.execute(
            "INSERT INTO annotation_replies"
            "(annotation_id, body, author_type, author_id, created_at) "
            "VALUES(?, 'A reply.', 'agent', 'model-x', ?)",
            (answered["id"], AT),
        )
        for statement, params in (
            ("UPDATE annotations SET body='rewritten' WHERE id=?", (answered["id"],)),
            (
                "UPDATE annotations SET anchor_json='{}' WHERE id=?",
                (ask["id"],),
            ),
            (
                "UPDATE annotations SET intent='research' WHERE id=?",
                (answered["id"],),
            ),
            (
                "UPDATE annotations SET ask=0 WHERE id=?",
                (ask["id"],),
            ),
            (f"UPDATE annotations SET {RECALL_SHAPE} WHERE id=?", (ask["id"],)),
            ("DELETE FROM annotations WHERE id=?", (answered["id"],)),
            # A draft-shaped hop in two steps is still a bare rewrite.
            (
                "UPDATE annotations SET status='draft' WHERE id=?",
                (ask["id"],),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(statement, params)
        assert ann_row(store, ask["id"]) == ask
        # An unbound recall-ask event does not unlock the rewrite either:
        # the triggers demand the event that binds this row's own versions.
        store.conn.execute(
            "INSERT INTO annotation_events(entity_type, entity_id, at, actor,"
            " action, before, after) VALUES('annotation', ?, ?, 'cli',"
            " 'recall-ask', '{}', '{}')",
            (ask["id"], AT),
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                f"UPDATE annotations SET {RECALL_SHAPE} WHERE id=?", (ask["id"],)
            )
        assert ann_row(store, ask["id"]) == ask
        # The bound path still works on the same store.
        assert recall(store, ann_row(store, ask["id"]))["visibility"] == "draft"
        assert ann_row(store, side["id"])["visibility"] == "published"


def test_null_intent_cannot_unlock_a_recall_even_with_an_event():
    with seeded() as store:
        ask = make_ask(store)
        batch_id, _ = make_draft(store, "another draft")
        with store.transaction():
            store.event(
                "annotation", ask["id"], "recall-ask", ask,
                dict(ask, visibility="draft", status="draft", intent=None,
                     ask=0, version=ask["version"] + 1, batch_id=batch_id),
            )
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(
                    "UPDATE annotations SET visibility='draft', status='draft',"
                    " ask=0, intent=NULL, batch_id=?, published_at=NULL,"
                    " version=version+1 WHERE id=?",
                    (batch_id, ask["id"]),
                )
        assert ann_row(store, ask["id"]) == ask


# ---- schema v20: only the three triggers change ------------------------------

OLD_NO_UNPUBLISH_SQL = """CREATE TRIGGER annotations_no_unpublish
BEFORE UPDATE OF visibility ON annotations
WHEN OLD.visibility = 'published' AND NEW.visibility != 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot revert to draft');
END"""

OLD_STATUS_FLOW_SQL = """CREATE TRIGGER annotations_status_flow
BEFORE UPDATE OF status ON annotations
WHEN NOT (
    OLD.status = NEW.status
    OR (OLD.status = 'draft' AND NEW.status = 'open')
    OR (OLD.status IN ('open', 'needs_research', 'answered')
        AND NEW.status IN ('open',
    'needs_research',
    'answered',
    'settled',
    'dismissed'))
    OR (OLD.status IN ('settled', 'dismissed') AND NEW.status = 'open')
)
BEGIN
    SELECT RAISE(ABORT, 'illegal annotation status transition');
END"""

RECALL_TRIGGERS = (
    "annotations_published_immutable",
    "annotations_no_unpublish",
    "annotations_status_flow",
)


def _trigger_sql(conn, name):
    return conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
    ).fetchone()[0]


def test_the_v20_step_replaces_only_the_three_recall_triggers():
    fresh = AnnotationStore.memory()
    try:
        expected = {name: _trigger_sql(fresh.conn, name) for name in RECALL_TRIGGERS}
        assert int(fresh.meta_get("schema_version")) >= 20
    finally:
        fresh.conn.close()
    with seeded() as mem:
        # Roll the store back to its v19 trigger bodies, as an older file reads.
        for name in RECALL_TRIGGERS:
            mem.conn.execute(f"DROP TRIGGER {name}")
        mem.conn.execute(st.V18_PUBLISHED_IMMUTABLE_SQL)
        mem.conn.execute(OLD_NO_UNPUBLISH_SQL)
        mem.conn.execute(OLD_STATUS_FLOW_SQL)
        mem.meta_set("schema_version", "19")
        ask = make_ask(mem)
        mem.meta_set("schema_version", "19")
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                f"UPDATE annotations SET {RECALL_SHAPE} WHERE id=?", (ask["id"],)
            )
        assert st._migrate_v19_to_v20(mem, record_event=False) is True
        assert mem.meta_get("schema_version") == "20"
        # A fresh store also has v26's, v27's and v30's edits of the immutability
        # trigger.
        mem.meta_set("schema_version", "25")
        assert st._migrate_v25_to_v26(mem, record_event=False) is True
        assert st._migrate_v26_to_v27(mem, record_event=False) is True
        mem.meta_set("schema_version", "29")
        assert st._migrate_v29_to_v30(mem, record_event=False) is True
        mem.meta_set("schema_version", "20")
        for name in RECALL_TRIGGERS:
            assert _trigger_sql(mem.conn, name) == expected[name], name
        assert st._migrate_v19_to_v20(mem, record_event=False) is False
        assert mem.conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # And the migrated store recalls through the bound exception only.
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                f"UPDATE annotations SET {RECALL_SHAPE} WHERE id=?", (ask["id"],)
            )
        assert recall(mem, ann_row(mem, ask["id"]))["visibility"] == "draft"

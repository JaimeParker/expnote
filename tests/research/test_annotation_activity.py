"""Reader annotation activity (workflow v2, D1 backend).

The methodology document payload enriches every annotation row with
`unreadCount`/`lastAgentReplyId`/`outcomes` plus a doc-scoped
`annotationActivity`; the topic page aggregates only its own documents.
Buckets are `{unread, awaiting, review, researched}` of distinct thread
summaries and exclude notes, drafts, archived rows and Overview docs.
Marking read (`POST .../annotations/{id}/read`) advances the reader's
progress monotonically through a validated agent reply only -- no status
or version change -- and never swallows a newer reply.
"""

from __future__ import annotations

import json

import pytest
from test_annotation_outcomes import publish
from test_batches import TOPIC, P, World, run
from writekit import invoke

from expnote.db import now_iso
from expnote.research import annotation_activity
from expnote.research import annotation_outcomes as ao
from expnote.research.annotation_store import AnnotationStore
from expnote.research.discuss_web import methodology_home


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def published_ids(batch_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return [
            r["id"]
            for r in store.conn.execute(
                "SELECT id FROM annotations WHERE batch_id=? ORDER BY number",
                (batch_id,),
            )
        ]


def add_reply(ann_id, body, author_type, author_id="agent-x"):
    with AnnotationStore.open("mockid") as store, store.transaction():
        cur = store.conn.execute(
            "INSERT INTO annotation_replies"
            "(annotation_id, body, author_type, author_id, created_at) "
            "VALUES(?,?,?,?,?)",
            (ann_id, body, author_type, author_id, now_iso()),
        )
        return cur.lastrowid


def record_outcome(ann_id, kind, note="done", target=None):
    with AnnotationStore.open("mockid") as store, store.transaction():
        return ao.record_outcome(
            store, ann_id, kind, note=note, target=target or {}, actor="agent-x"
        )


def make_ask(world, body):
    page = world.page()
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
    return asked.json()["data"]["annotation"]["id"]


def answer_ask(ann_id, *, needs_review=False):
    reply_id = add_reply(ann_id, "An answer.", "agent")
    if needs_review:
        record_outcome(ann_id, "needs_review", note="cannot answer here")
    else:
        record_outcome(ann_id, "answered", note="An answer.")
        with AnnotationStore.open("mockid") as store, store.transaction():
            store.conn.execute(
                "UPDATE annotations SET status='answered', status_by='agent' "
                "WHERE id=?",
                (ann_id,),
            )
    return reply_id


def mark_read(world, ann_id, reply_id):
    response = world.client.post(
        P + f"/annotations/{ann_id}/read",
        headers=world.headers,
        json={"replySeq": reply_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def annotation_row(ann_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return dict(
            store.conn.execute(
                "SELECT * FROM annotations WHERE id=?", (ann_id,)
            ).fetchone()
        )


def ids_in(bucket):
    return {item["id"] for item in bucket}


def seed_threads(world):
    """Four published threads: unread, awaiting, needs_review, researched
    -- plus replies/outcomes to classify them."""
    batch_id = world.batch(
        "free",
        "Unread question one.",
        "Awaiting question two.",
        "Blocked question three.",
        "Research question four.",
        instruction="Please look.",
    )
    unread_id, awaiting_id, blocked_id, researched_id = published_ids(batch_id)
    first_agent = add_reply(unread_id, "First answer.", "agent")
    last_agent = add_reply(unread_id, "Second answer.", "agent")
    user_reply = add_reply(awaiting_id, "A follow-up.", "user", author_id="user")
    record_outcome(blocked_id, "needs_review", note="cannot run this here")
    record_outcome(
        researched_id,
        "researched",
        note="report written",
        target={"docId": world.doc["doc_id"], "versionSeq": 1},
    )
    # Delivery leaves the two threads answered (workflow v2): by the agent,
    # settled by nobody.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE annotations SET status='answered', status_by='agent' "
            "WHERE id IN (?,?)",
            (unread_id, researched_id),
        )
    return {
        "batch_id": batch_id,
        "unread": unread_id,
        "awaiting": awaiting_id,
        "blocked": blocked_id,
        "researched": researched_id,
        "first_agent": first_agent,
        "last_agent": last_agent,
        "user_reply": user_reply,
    }


def test_document_rows_enriched_and_activity_buckets(world):
    seeded = seed_threads(world)
    # A note and a still-draft thread must never appear in any bucket.
    note_batch = world.draft("A private note.", category="note")["batch"]
    world.post_publish(note_batch, action="record-only")
    (note_id,) = published_ids(note_batch["batch_id"])
    world.draft("Still a draft.")
    add_reply(note_id, "Note reply.", "agent")

    page = world.page()
    rows = {a["id"]: a for a in page["annotations"]}
    unread_row = rows[seeded["unread"]]
    assert rows[note_id]["unreadCount"] == 0
    assert unread_row["unreadCount"] == 2
    assert unread_row["lastAgentReplyId"] == seeded["last_agent"]
    assert unread_row["outcomes"] == []
    assert [o["kind"] for o in rows[seeded["blocked"]]["outcomes"]] == ["needs_review"]
    assert rows[seeded["awaiting"]]["unreadCount"] == 0
    assert rows[seeded["awaiting"]]["lastAgentReplyId"] is None

    activity = page["annotationActivity"]
    assert set(activity) == {"unread", "awaiting", "review", "researched"}
    assert ids_in(activity["unread"]) == {seeded["unread"]}
    # Only the blocked (needs_review) thread waits for the user's decision;
    # answered threads wait for nobody, and the follow-up thread is back with
    # the agent.
    assert ids_in(activity["review"]) == {seeded["blocked"]}
    assert ids_in(activity["awaiting"]) == {seeded["awaiting"]}
    assert ids_in(activity["researched"]) == {seeded["researched"]}
    for bucket in activity.values():
        assert note_id not in ids_in(bucket)
        assert len(bucket) == len(ids_in(bucket))  # distinct threads
    summary = activity["unread"][0]
    assert set(summary) == {
        "id",
        "address",
        "label",
        "docId",
        "versionSeq",
        "title",
        "preview",
        "unreadCount",
    }
    assert summary["docId"] == world.doc["doc_id"]
    assert summary["versionSeq"] == 1
    assert summary["title"] == "First"
    assert summary["preview"] == "Unread question one."
    assert summary["unreadCount"] == 2
    assert summary["address"].endswith("/" + summary["label"].split("/")[-1])


def test_followup_supersedes_old_delivery_and_review_request(world):
    seeded = seed_threads(world)
    changed = {seeded["researched"], seeded["blocked"]}
    with AnnotationStore.open("mockid") as store, store.transaction():
        for ident in changed:
            ann = store.get("annotations", ident)
            store.reply(
                ident,
                expected_ann_version=ann["version"],
                expected_version=ann["version_sha256"],
                author_type="user",
                author_id="user",
                body="What about the next case?",
            )
    activity = world.page()["annotationActivity"]
    assert changed <= ids_in(activity["awaiting"])
    assert not changed.intersection(ids_in(activity["review"]))
    assert seeded["researched"] not in ids_in(activity["researched"])


def test_activity_is_scoped_to_the_topic_and_absent_from_home(world):
    seeded = seed_threads(world)
    other = "20261209_other"
    run("topic", "new", other, "--title", "Other", "--apply")
    doc = world.new_doc("another", "Another placeholder.", topic=other)
    ask = world.client.post(
        P + "/docs/" + doc["doc_id"] + "/asks",
        headers=world.headers,
        json={
            "expectedSha256": doc["current_sha256"],
            "anchor": {"exact": "placeholder"},
            "body": "Only in another topic?",
        },
    )
    assert ask.status_code == 200, ask.text
    assert "annotationActivity" not in methodology_home("mockid")
    page = world.client.get(P.replace("/discussions", "/methodology"))
    assert page.status_code == 200, page.text
    assert "annotationActivity" not in page.json()["data"]

    def topic_activity(topic):
        response = world.client.get(P + "/topics/" + topic)
        assert response.status_code == 200, response.text
        return response.json()["data"]["annotationActivity"]

    assert ids_in(topic_activity(other)["awaiting"]) == {
        ask.json()["data"]["annotation"]["id"]
    }
    activity = topic_activity(TOPIC)
    assert set(activity) == {"unread", "awaiting", "review", "researched"}
    assert ids_in(activity["unread"]) == {seeded["unread"]}
    assert ids_in(activity["awaiting"]) == {seeded["awaiting"]}
    assert ids_in(activity["researched"]) == {seeded["researched"]}


def test_old_version_thread_stays_navigable(world):
    seeded = seed_threads(world)
    world.publish(
        world.doc["doc_id"],
        "First line of placeholder text, revised.",
        "--force-unread",
    )
    page = world.page()
    (summary,) = [
        s for s in page["annotationActivity"]["unread"] if s["id"] == seeded["unread"]
    ]
    assert summary["versionSeq"] == 1
    assert page["versionSeq"] == 2


def test_mark_read_advances_monotonically_and_preserves_new_replies(world):
    seeded = seed_threads(world)
    ann_id = seeded["unread"]
    before = annotation_row(ann_id)
    url = P + f"/annotations/{ann_id}/read"

    first = world.client.post(
        url, headers=world.headers, json={"replySeq": seeded["first_agent"]}
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["readSeq"] == seeded["first_agent"]
    assert data["unreadCount"] == 1  # the second agent reply is still unread

    # A stale/duplicated advance never moves the cursor backwards.
    stale = world.client.post(
        url, headers=world.headers, json={"replySeq": seeded["first_agent"]}
    )
    assert stale.status_code == 200, stale.text
    assert stale.json()["data"]["readSeq"] == seeded["first_agent"]

    done = world.client.post(
        url, headers=world.headers, json={"replySeq": seeded["last_agent"]}
    )
    assert done.status_code == 200, done.text
    assert done.json()["data"]["unreadCount"] == 0
    assert done.json()["data"]["lastAgentReplyId"] == seeded["last_agent"]

    # No annotation status/version change; an audit event was appended.
    after = annotation_row(ann_id)
    for key in ("status", "version", "version_seq", "updated_at"):
        assert after[key] == before[key]
    with AnnotationStore.open_for_preview("mockid") as store:
        events = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM annotation_events WHERE entity_id=? AND "
                "action='read' ORDER BY seq",
                (ann_id,),
            )
        ]
    assert len(events) == 2  # the two advances; the stale repeat wrote none

    # A newer agent reply is preserved as unread, not swallowed.
    add_reply(ann_id, "A later answer.", "agent")
    page = world.page()
    (row,) = [a for a in page["annotations"] if a["id"] == ann_id]
    assert row["unreadCount"] == 1
    assert ids_in(page["annotationActivity"]["unread"]) == {ann_id}


def test_mark_read_refuses_unvalidated_replies(world):
    seeded = seed_threads(world)
    ann_id = seeded["unread"]
    url = P + f"/annotations/{ann_id}/read"
    # The user's own reply does not advance reader progress.
    own_reply = add_reply(ann_id, "My own follow-up.", "user", author_id="user")
    refused = world.client.post(
        url, headers=world.headers, json={"replySeq": own_reply}
    )
    assert refused.status_code != 200, refused.text
    # Another thread's agent reply is not this thread's reply.
    other = add_reply(seeded["awaiting"], "Other answer.", "agent")
    refused = world.client.post(url, headers=world.headers, json={"replySeq": other})
    assert refused.status_code != 200, refused.text
    for bad in (0, -1, "3", None, True):
        refused = world.client.post(url, headers=world.headers, json={"replySeq": bad})
        assert refused.status_code != 200, (bad, refused.text)
    # Nothing moved.
    page = world.page()
    (row,) = [a for a in page["annotations"] if a["id"] == ann_id]
    assert row["unreadCount"] == 2
    assert row["readSeq"] == 0


def test_mark_read_accepts_full_address(world):
    # Addresses never travel in a URL path (the route takes the internal
    # id), but the resolver itself accepts a full address.
    seeded = seed_threads(world)
    page = world.page()
    (row,) = [a for a in page["annotations"] if a["id"] == seeded["unread"]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        data = annotation_activity.mark_read(
            store, row["address"], seeded["first_agent"]
        )
    assert data["annotationId"] == seeded["unread"]
    assert data["readSeq"] == seeded["first_agent"]


def test_an_answered_reply_leaves_nothing_waiting(world):
    """An answered thread waits for nobody: unread until the reader sees the
    reply, then nothing -- for an ask, a comment, a revision and research
    alike, on the document card payload and in both backend buckets, without
    being settled. An explicit needs_review stays in review after a read."""
    seeded = seed_threads(world)
    read_id = make_ask(world, "Read question?")
    read_reply = answer_ask(read_id)
    blocked_id = make_ask(world, "Blocked question?")
    blocked_reply = answer_ask(blocked_id, needs_review=True)
    revision_draft = world.draft("Revise the placeholder line.", category="revise")
    published = world.post_publish(
        revision_draft["batch"], action="free", instruction="Revise the line."
    )
    assert published.status_code == 200, published.text
    (revision_id,) = published_ids(revision_draft["batch"]["batch_id"])
    revision_reply = add_reply(revision_id, "Rewrote it.", "agent")
    record_outcome(
        revision_id,
        "revised",
        note="Rewrote it.",
        target={"docId": world.doc["doc_id"], "versionSeq": 1},
    )
    researched_reply = add_reply(seeded["researched"], "Report attached.", "agent")
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE annotations SET status='answered', status_by='agent' WHERE id=?",
            (revision_id,),
        )
    answered = {
        read_id: read_reply,
        revision_id: revision_reply,
        seeded["unread"]: seeded["last_agent"],
        seeded["researched"]: researched_reply,
    }

    def topic_activity_of():
        response = world.client.get(P + "/topics/" + TOPIC)
        assert response.status_code == 200, response.text
        return response.json()["data"]["annotationActivity"]

    before = world.page()["annotationActivity"]
    assert set(answered) <= ids_in(before["unread"])
    assert not set(answered) & ids_in(before["review"])
    assert not set(answered) & ids_in(before["awaiting"])

    row_before = annotation_row(read_id)
    for ann_id, reply_id in answered.items():
        assert mark_read(world, ann_id, reply_id)["unreadCount"] == 0
    row_after = annotation_row(read_id)
    # Reading is not settling: no status/version change, follow-ups remain.
    for key in ("status", "version", "version_seq", "updated_at"):
        assert row_after[key] == row_before[key]
    assert row_after["status"] == "answered"
    mark_read(world, blocked_id, blocked_reply)

    page = world.page()
    for activity in (page["annotationActivity"], topic_activity_of()):
        for name in ("unread", "awaiting", "review"):
            assert not set(answered) & ids_in(activity[name])
        assert seeded["researched"] in ids_in(activity["researched"])
        assert blocked_id in ids_in(activity["review"])
    rows = {a["id"]: a for a in page["annotations"]}
    for ann_id in answered:
        assert rows[ann_id]["awaiting"] is None
        assert rows[ann_id]["awaitingAgents"] == []
        assert not step_owners(ann_id)

    # The acknowledged ask is still open for a follow-up: the user's reply
    # puts it back with the agent, and a newer agent reply is unread again.
    response = world.client.post(
        P + f"/annotations/{read_id}/reply",
        headers=world.headers,
        json={
            "expectedVersion": annotation_row(read_id)["version"],
            "body": "And the next case?",
        },
    )
    assert response.status_code == 200, response.text
    activity = world.page()["annotationActivity"]
    assert read_id in ids_in(activity["awaiting"])
    assert read_id not in ids_in(activity["review"])
    newer = answer_ask(read_id)
    page = world.page()
    activity = page["annotationActivity"]
    (row,) = [a for a in page["annotations"] if a["id"] == read_id]
    assert row["unreadCount"] == 1
    assert row["lastAgentReplyId"] == newer
    assert read_id in ids_in(activity["unread"])


def step_owners(ann_id):
    """Who has a discussion step (`expnote next`) for this thread."""
    owners = set()
    for owner in ("agent", "user"):
        result = invoke("next", "--owner", owner, "--json")
        assert result.exit_code == 0, result.output
        steps = json.loads(result.stdout)["data"]["steps"]
        if any(s["kind"] == "discussion" and s["ref"] == ann_id for s in steps):
            owners.add(owner)
    return owners


def shown(world, ann_id):
    (row,) = [a for a in world.page()["annotations"] if a["id"] == ann_id]
    return row


def test_a_delivery_without_a_reply_waits_for_nobody(world):
    batch_id, (ann_id,), (addr,) = publish(
        world,
        [("Revise this passage.", "revise", "revision")],
        request={"rewrite": True, "research": False, "note": ""},
    )
    assert shown(world, ann_id)["awaiting"] == "agent"
    run(
        "doc", "publish", "--new-version", world.doc["doc_id"], "--from",
        world.source("revised.md", "Revised placeholder passage."),
        "--for-batch", batch_id, "--outcome", f"{addr}=revised",
        "--agent", "model-x", "--apply",
    )  # fmt: skip
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.get("annotations", ann_id)["status"] == "answered"
        assert store.rows("annotation_replies") == []
    page = world.page(version=1)
    (row,) = [a for a in page["annotations"] if a["id"] == ann_id]
    assert (row["awaiting"], row["awaitingAgents"]) == (None, [])
    for name in ("unread", "awaiting", "review"):
        assert ann_id not in ids_in(page["annotationActivity"][name])
    assert not step_owners(ann_id)


def test_an_agent_question_waits_for_the_user_until_answered(world):
    doc = world.page()
    body = world.scratch / "question.md"
    body.write_text("Which bound do you mean?", encoding="utf-8")
    ann_id = run(
        "doc", "annotate", doc["doc_id"], "--kind", "agent_question",
        "--body-file", str(body), "--anchor-json",
        json.dumps({"exact": "placeholder"}), "--expected-sha", doc["sha256"],
        "--as", "agent", "--model", "model-x", "--apply",
    )["data"]["annotation"]["id"]  # fmt: skip

    def buckets():
        activity = world.page()["annotationActivity"]
        return {name for name, items in activity.items() if ann_id in ids_in(items)}

    assert buckets() == {"unread", "review"}
    mark_read(world, ann_id, 0)
    assert buckets() == {"review"}  # seeing the question does not answer it
    assert step_owners(ann_id) == {"user"}

    current = annotation_row(ann_id)
    response = world.client.post(
        P + f"/annotations/{ann_id}/reply",
        headers=world.headers,
        json={
            "expectedVersion": current["version"],
            "body": "The upper one.",
            "status": "answered",  # what the page's reply box sends
        },
    )
    assert response.status_code == 200, response.text
    assert annotation_row(ann_id)["status"] == "answered"
    assert shown(world, ann_id)["awaiting"] == "agent"
    assert buckets() == {"awaiting"}
    assert step_owners(ann_id) == {"agent"}

    add_reply(ann_id, "Understood.", "agent")
    assert shown(world, ann_id)["awaiting"] is None
    assert buckets() == {"unread"}
    assert not step_owners(ann_id)

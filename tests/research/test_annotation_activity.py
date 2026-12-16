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

import pytest
from test_batches import TOPIC, P, World, run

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
    """Four published threads: unread+review, awaiting, needs_review,
    researched -- plus replies/outcomes to classify them."""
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
    # Delivery leaves the two answered threads pending the user's
    # confirmation (workflow v2): answered by the agent, settled by nobody.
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
    # The blocked (needs_review) thread awaits the user's decision, the
    # unread thread's agent answer awaits the user's confirmation; the
    # follow-up thread is back with the agent.
    assert ids_in(activity["review"]) == {
        seeded["unread"],
        seeded["blocked"],
        seeded["researched"],
    }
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


def test_read_answered_ask_leaves_review_doc_and_topic(world):
    """An ordinary answered Ask Now thread the reader has read to its
    latest agent reply no longer awaits confirmation -- on the document
    card payload and in both backend buckets -- without being settled:
    status/version stay put, a follow-up still awaits the agent, and a
    later agent reply is unread (and pending again) rather than swallowed.
    Unread asks, explicit needs_review asks and non-ask threads
    (comment/revision/researched) still appear in review after a read."""
    seeded = seed_threads(world)
    read_id = make_ask(world, "Read question?")
    read_reply = answer_ask(read_id)
    unread_id = make_ask(world, "Unread question?")
    unread_reply = answer_ask(unread_id)
    blocked_id = make_ask(world, "Blocked question?")
    blocked_reply = answer_ask(blocked_id, needs_review=True)
    # Non-ask controls: a revise-category thread delivered as revised,
    # and the seeded researched thread given an agent reply.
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

    def topic_review():
        response = world.client.get(P + "/topics/" + TOPIC)
        assert response.status_code == 200, response.text
        return response.json()["data"]["annotationActivity"]

    before = world.page()["annotationActivity"]
    assert read_id in ids_in(before["review"])  # unread, so still pending
    assert read_id in ids_in(before["unread"])

    row_before = annotation_row(read_id)
    data = mark_read(world, read_id, read_reply)
    assert data["unreadCount"] == 0
    row_after = annotation_row(read_id)
    # Reading is not settling: no status/version change, follow-ups remain.
    for key in ("status", "version", "version_seq", "updated_at"):
        assert row_after[key] == row_before[key]
    assert row_after["status"] == "answered"

    page = world.page()
    activity = page["annotationActivity"]
    for bucket in activity.values():
        assert read_id not in ids_in(bucket)
    topic = topic_review()
    assert read_id not in ids_in(topic["review"])
    assert read_id not in ids_in(topic["unread"])
    # The card payload agrees, so a refresh cannot bounce the chip back.
    (row,) = [a for a in page["annotations"] if a["id"] == read_id]
    assert row["unreadCount"] == 0
    assert row["readSeq"] == read_reply
    assert row["status"] == "answered" and row["ask"]

    # Unread asks keep their unread + pending-confirmation signals.
    assert unread_id in ids_in(activity["unread"])
    assert unread_id in ids_in(activity["review"])

    # An explicit needs_review ask still awaits the user's decision even
    # once its agent reply is read.
    mark_read(world, blocked_id, blocked_reply)
    activity = world.page()["annotationActivity"]
    assert blocked_id in ids_in(activity["review"])
    assert blocked_id not in ids_in(activity["unread"])

    # Non-ask answered threads keep awaiting confirmation after a read:
    # the seeded comment, the revision delivery and the researched one.
    mark_read(world, seeded["unread"], seeded["last_agent"])
    mark_read(world, revision_id, revision_reply)
    mark_read(world, seeded["researched"], researched_reply)
    activity = world.page()["annotationActivity"]
    assert seeded["unread"] in ids_in(activity["review"])
    assert seeded["unread"] not in ids_in(activity["unread"])
    assert revision_id in ids_in(activity["review"])
    assert seeded["researched"] in ids_in(activity["review"])
    assert seeded["researched"] in ids_in(activity["researched"])
    assert read_id not in ids_in(activity["review"])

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
    assert unread_reply != newer

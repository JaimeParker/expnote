"""Per-item annotation delivery outcomes (workflow v2, phase C).

A batch published with `request.perItem` is delivered with one outcome per
annotation (`ack`, `answered`, `revised`, `researched`, `needs_review`,
`linked`), never by a bulk acknowledgement; each outcome fulfils its
annotation's intent or records why it cannot (`needs_review`). Agent
delivery and user resolution are separate: a fulfilling outcome marks a
workflow-v2 annotation `answered`, pending the user's confirmation --
unless explicitly confirmed by the agent (a user follow-up requeues it).
Legacy batches deliver as
before (settling on delivery) and record no outcomes.

"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_batches import P, World, post_request, run
from test_batches import annotations as batch_annotations

from expnote.research import annotation_outcomes as ao
from expnote.research.annotation_store import AnnotationStore

AGENT = ("--agent", "model-x")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def publish(world, items, *, per_item=True, request=None, stamp_intent=True):
    """Drafts for (body, category, intent) items, published with a request.

    Use the public selection API to create per-item batches."""
    batch = None
    for body, category, _intent in items:
        batch = world.draft(body, category=category)["batch"]
    drafts = batch_annotations(batch["batch_id"])
    if stamp_intent and not per_item:
        with AnnotationStore.open("mockid") as store, store.transaction():
            for ann, (_body, _cat, intent) in zip(drafts, items, strict=True):
                store.conn.execute(
                    "UPDATE annotations SET intent=? WHERE id=?", (intent, ann["id"])
                )
    send = sum(1 for _b, cat, _i in items if cat != "note")
    asked = request or {"rewrite": False, "research": False, "note": ""}
    counts = {"send": send, "notes": 0}
    if per_item:
        posted = world.client.post(
            P + "/batches/" + batch["batch_id"] + "/publish",
            headers=world.headers,
            json={
                "expectedVersion": batch["version"],
                "request": asked,
                "counts": counts,
                "selection": [
                    {
                        "id": ann["id"],
                        "expectedVersion": ann["version"],
                        "intent": intent,
                    }
                    for ann, (_, _, intent) in zip(drafts, items, strict=True)
                ],
            },
        )
    else:
        posted = post_request(world, batch, asked, counts)
    assert posted.status_code == 200, posted.text
    (sent,) = posted.json()["data"]["batches"]
    if per_item:
        assert sent_batch(world, sent["batchId"]).get("perItem") is True
    addrs = [a["addr"] for a in sent_batch(world, sent["batchId"])["annotations"]]
    return sent["batchId"], [a["id"] for a in drafts], addrs


def sent_batch(world, batch_id):
    for entry in run("inbox")["data"]["batches"]:
        if entry["batch"] == batch_id:
            return entry
    raise AssertionError(f"{batch_id} is not an open inbox batch")


def stored(batch_id):
    return {a["id"]: a for a in batch_annotations(batch_id)}


def doc_outcomes(world, ann_id):
    data = run("doc", "show", world.doc["doc_id"], "--annotations")["data"]
    (item,) = [a for a in data["annotations"] if a["id"] == ann_id]
    return item


def batch_progress(world, batch_id):
    data = run("doc", "show", world.doc["doc_id"], "--annotations")["data"]
    (view,) = [b for b in data["batches"] if b["batchId"] == batch_id]
    return view["progress"]


def test_bulk_ack_is_refused_and_per_item_ack_delivers(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("A comment to read.", "read", "comment"),
            ("Does this hold?", "read", "question"),
        ],
    )
    # The slim inbox shows each annotation's intent on a per-item batch.
    (first, second) = sent_batch(world, batch_id)["annotations"]
    assert (first["intent"], second["intent"]) == ("comment", "question")
    assert (first["outcomes"], second["outcomes"]) == ([], [])

    refused = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read both.",
        *AGENT,
        "--apply",
        code=5,
    )
    assert refused["error"]["code"] == "BATCH_PER_ITEM_REQUIRED"
    assert {a["status"] for a in stored(batch_id).values()} == {"open"}
    assert all(doc_outcomes(world, i)["outcomes"] == [] for i in ids)

    done = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Handled.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=answered",
        "--outcome-note",
        f"{addrs[1]}=Yes, checked on the bench.",
        *AGENT,
        "--apply",
    )["data"]
    # Agent delivery is not user resolution: both items are answered,
    # pending the user's confirmation, and nothing settled.
    assert done["settled"] == []
    assert sorted(done["delivered"]) == sorted(ids)
    assert sorted(done["pendingUserConfirmation"]) == sorted(ids)
    assert [o["kind"] for o in done["outcomes"]] == ["ack", "answered"]
    assert done["outcomes"][1]["note"] == "Yes, checked on the bench."
    assert {a["status"] for a in stored(batch_id).values()} == {"answered"}
    assert batch_progress(world, batch_id) == {
        "total": 2,
        "delivered": 2,
        "userResolved": 0,
        "pendingUserConfirmation": 2,
        "awaitingAgent": 0,
    }

    # The recorded outcomes are the payloads' outcomes, keyed by id.
    with AnnotationStore.open_for_preview("mockid") as store:
        by_id = ao.outcomes_by_annotation(store, ids)
    assert [o["kind"] for o in by_id[ids[0]]] == ["ack"]
    assert by_id[ids[0]][0]["actor"] == "agent:model-x"
    assert by_id[ids[0]][0]["target"] == {}
    item = doc_outcomes(world, ids[1])
    assert item["intent"] == "question"
    assert item["outcomes"] == by_id[ids[1]]
    assert run("inbox")["data"]["followUps"] == []


def test_outcomes_must_cover_every_item_and_fulfil_its_intent(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("A question.", "read", "question"),
            ("Please revise this.", "revise", "revision"),
        ],
    )
    incomplete = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Half.",
        "--outcome",
        f"{addrs[0]}=answered",
        *AGENT,
        "--apply",
        code=5,
    )
    assert incomplete["error"]["code"] == "BATCH_OUTCOMES_INCOMPLETE"
    assert incomplete["error"]["details"]["missing"] == [ids[1]]

    # A read-confirmation cannot fulfil a question, let alone a revision.
    refused = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=ack",
        *AGENT,
        "--apply",
        code=5,
    )
    assert refused["error"]["code"] == "OUTCOME_KIND_MISMATCH"
    assert {a["status"] for a in stored(batch_id).values()} == {"open"}


def test_revised_outcome_targets_the_version_and_needs_review_requeues(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("Revise this passage.", "revise", "revision"),
            ("A side comment.", "read", "comment"),
        ],
        request={"rewrite": True, "research": False, "note": ""},
    )
    source = world.source("revised.md", "Revised placeholder passage.")
    done = run(
        "doc",
        "publish",
        "--new-version",
        world.doc["doc_id"],
        "--from",
        source,
        "--for-batch",
        batch_id,
        "--outcome",
        f"{addrs[0]}=revised",
        "--outcome",
        f"{addrs[1]}=needs_review",
        "--outcome-note",
        f"{addrs[1]}=Cannot tell yet; needs the bench numbers.",
        *AGENT,
        "--apply",
    )["data"]["delivered"]
    assert done["settled"] == []
    assert done["delivered"] == [ids[0]]
    assert done["needsReview"] == [ids[1]]
    by_kind = {o["kind"]: o for o in done["outcomes"]}
    assert by_kind["revised"]["target"] == {
        "docId": world.doc["doc_id"],
        "versionSeq": 2,
    }
    assert by_kind["needs_review"]["note"] == (
        "Cannot tell yet; needs the bench numbers."
    )
    anns = stored(batch_id)
    assert (anns[ids[0]]["status"], anns[ids[1]]["status"]) == ("answered", "open")
    assert batch_progress(world, batch_id) == {
        "total": 2,
        "delivered": 1,
        "userResolved": 0,
        "pendingUserConfirmation": 1,
        "awaitingAgent": 1,
    }

    # The delivered batch is sealed; the open item waits as a follow-up.
    data = run("inbox")["data"]
    assert data["batches"] == [] or batch_id not in {
        b["batch"] for b in data["batches"]
    }
    (follow,) = data["followUps"]
    assert follow["batch"] == batch_id
    (item,) = follow["annotations"]
    assert item["addr"] == addrs[1]
    assert (item["status"], item["intent"]) == ("open", "comment")
    assert [o["kind"] for o in item["outcomes"]] == ["needs_review"]
    assert f"reply {addrs[1]}" in item["reply"]

    # A user follow-up on the answered annotation requeues it beside the
    # needs_review item, keeping its recorded outcome as history; it no
    # longer counts as delivered (the user has not resolved it).
    ann = anns[ids[0]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.status(
            ids[0],
            expected_version=ann["version"],
            status="open",
            status_by="user",
        )
    (follow,) = run("inbox")["data"]["followUps"]
    assert [a["addr"] for a in follow["annotations"]] == addrs
    assert [o["kind"] for o in follow["annotations"][0]["outcomes"]] == ["revised"]
    assert batch_progress(world, batch_id) == {
        "total": 2,
        "delivered": 0,
        "userResolved": 0,
        "pendingUserConfirmation": 0,
        "awaitingAgent": 2,
    }


def test_legacy_batch_bulk_ack_unchanged_and_records_no_outcomes(world):
    batch_id, ids, _addrs = publish(
        world,
        [
            ("Old comment one.", "read", "comment"),
            ("Old comment two.", "read", "comment"),
        ],
        per_item=False,
        stamp_intent=False,
    )
    # Legacy slim annotations carry no intent/outcomes keys.
    (first,) = sent_batch(world, batch_id)["annotations"][:1]
    assert "intent" not in first and "outcomes" not in first

    done = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read them.",
        *AGENT,
        "--apply",
    )["data"]
    assert sorted(done["settled"]) == sorted(ids)
    assert "outcomes" not in done
    assert all(doc_outcomes(world, i)["outcomes"] == [] for i in ids)
    assert run("inbox")["data"]["followUps"] == []


def test_reply_records_outcome_and_settled_revision_needs_its_version(world):
    _b, [question_id], _a = publish(
        world, [("Is the noise bound stated?", "read", "question")], per_item=False
    )
    body = Path(world.scratch) / "reply.md"
    body.write_text("Yes: the bound is stated in the setup.\n", encoding="utf-8")
    # Explicit intent: a fulfilling reply is agent delivery pending the
    # user, never an agent settlement, however --status was asked.
    done = run(
        "reply",
        question_id,
        "--body-file",
        str(body),
        "--status",
        "settled",
        *AGENT,
        "--apply",
    )["data"]
    assert done["outcome"]["kind"] == "answered"
    assert done["outcome"]["note"] == "Yes: the bound is stated in the setup."
    assert done["pendingUserConfirmation"] is True
    assert stored(_b)[question_id]["status"] == "answered"

    # A revision cannot be settled by a reply that names no new version.
    _b2, [revision_id], _a2 = publish(
        world, [("Rewrite this paragraph.", "revise", "revision")], per_item=False
    )
    refused = run(
        "reply",
        revision_id,
        "--body-file",
        str(body),
        "--status",
        "settled",
        *AGENT,
        "--apply",
        code=2,
    )
    assert refused["error"]["code"] == "OUTCOME_TARGET_REQUIRED"
    assert stored(_b2)[revision_id]["status"] == "open"

    world.publish(
        world.doc["doc_id"], "Rewritten placeholder paragraph.", "--force-unread"
    )
    done = run(
        "reply",
        revision_id,
        "--body-file",
        str(body),
        "--status",
        "settled",
        "--outcome",
        "revised",
        "--outcome-doc",
        world.doc["doc_id"],
        "--outcome-version",
        "2",
        *AGENT,
        "--apply",
    )["data"]
    assert done["outcome"]["kind"] == "revised"
    assert done["outcome"]["target"] == {
        "docId": world.doc["doc_id"],
        "versionSeq": 2,
    }
    assert done["pendingUserConfirmation"] is True
    assert stored(_b2)[revision_id]["status"] == "answered"


def test_bulk_ack_cannot_answer_a_question_without_its_own_text(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("A comment to read.", "read", "comment"),
            ("Does the bound hold?", "read", "question"),
        ],
    )
    # The bulk --note is the only text an `answered` outcome would carry:
    # it must not masquerade as this question's answer.
    refused = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read both.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=answered",
        *AGENT,
        "--apply",
        code=5,
    )
    assert refused["error"]["code"] == "OUTCOME_ANSWER_REQUIRED"
    assert {a["status"] for a in stored(batch_id).values()} == {"open"}
    assert all(doc_outcomes(world, i)["outcomes"] == [] for i in ids)

    done = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read both.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=answered",
        "--outcome-note",
        f"{addrs[1]}=Yes, it holds at this noise level.",
        *AGENT,
        "--apply",
    )["data"]
    assert sorted(done["delivered"]) == sorted(ids)
    assert {a["status"] for a in stored(batch_id).values()} == {"answered"}


def test_linked_does_not_fulfil_a_question_or_research(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("Does the bound hold?", "read", "question"),
            ("Research the bound.", "read", "research"),
        ],
    )
    source = world.source("linked.md", "Linked placeholder passage.")
    refused = run(
        "doc",
        "publish",
        "--new-version",
        world.doc["doc_id"],
        "--from",
        source,
        "--for-batch",
        batch_id,
        "--outcome",
        f"{addrs[0]}=linked",
        "--outcome",
        f"{addrs[1]}=linked",
        *AGENT,
        "--apply",
        code=5,
    )
    assert refused["error"]["code"] == "OUTCOME_KIND_MISMATCH"
    assert {a["status"] for a in stored(batch_id).values()} == {"open"}


def test_reply_revised_target_must_be_a_newer_version_of_the_same_doc(world):
    _b, [revision_id], _a = publish(
        world, [("Rewrite this paragraph.", "revise", "revision")], per_item=False
    )
    body = Path(world.scratch) / "reply.md"
    body.write_text("Rewritten as asked.\n", encoding="utf-8")
    other = world.new_doc("other", "Other placeholder text.")
    world.publish(
        world.doc["doc_id"], "Rewritten placeholder paragraph.", "--force-unread"
    )
    for target_doc, target_version in (
        (other["doc_id"], 1),  # unrelated document
        (world.doc["doc_id"], 1),  # the annotated version itself
        (world.doc["doc_id"], 99),  # nonexistent version
    ):
        refused = run(
            "reply",
            revision_id,
            "--body-file",
            str(body),
            "--status",
            "settled",
            "--outcome",
            "revised",
            "--outcome-doc",
            target_doc,
            "--outcome-version",
            str(target_version),
            *AGENT,
            "--apply",
            code=5,
        )
        assert refused["error"]["code"] == "OUTCOME_TARGET_MISMATCH"
        assert stored(_b)[revision_id]["status"] == "open"
    done = run(
        "reply",
        revision_id,
        "--body-file",
        str(body),
        "--status",
        "settled",
        "--outcome",
        "revised",
        "--outcome-doc",
        world.doc["doc_id"],
        "--outcome-version",
        "2",
        *AGENT,
        "--apply",
    )["data"]
    assert done["pendingUserConfirmation"] is True
    assert stored(_b)[revision_id]["status"] == "answered"


def test_reply_progress_then_batch_closure_without_duplicate_evidence(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("A comment to read.", "read", "comment"),
            ("Does the bound hold?", "read", "question"),
        ],
    )
    body = Path(world.scratch) / "reply.md"
    body.write_text("Yes, it holds at this noise level.\n", encoding="utf-8")
    replied = run(
        "reply",
        ids[1],
        "--body-file",
        str(body),
        "--status",
        "settled",
        *AGENT,
        "--apply",
    )["data"]
    assert replied["pendingUserConfirmation"] is True
    assert stored(batch_id)[ids[1]]["status"] == "answered"
    # Incremental progress is visible on the still-open batch.
    assert sent_batch(world, batch_id)["progress"] == {
        "total": 2,
        "delivered": 1,
        "userResolved": 0,
        "pendingUserConfirmation": 1,
        "awaitingAgent": 1,
    }
    # Later closure names the question again: no second outcome is recorded
    # for it (the reply's evidence stands), and the batch closes.
    done = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read and answered.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=answered",
        *AGENT,
        "--apply",
    )["data"]
    assert sorted(done["delivered"]) == sorted(ids)
    assert done["settled"] == []
    with AnnotationStore.open_for_preview("mockid") as store:
        by_id = ao.outcomes_by_annotation(store, ids)
    assert [o["kind"] for o in by_id[ids[1]]] == ["answered"]
    assert {a["status"] for a in stored(batch_id).values()} == {"answered"}
    assert run("inbox")["data"]["followUps"] == []
    # The user's own resolution is counted separately from delivery.
    ann = stored(batch_id)[ids[1]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.status(
            ids[1],
            expected_version=ann["version"],
            status="settled",
            status_by="user",
        )
    assert batch_progress(world, batch_id) == {
        "total": 2,
        "delivered": 2,
        "userResolved": 1,
        "pendingUserConfirmation": 1,
        "awaitingAgent": 0,
    }


def test_followup_cannot_be_answered_by_an_earlier_reply(world):
    batch_id, ids, addrs = publish(world, [("Initial question?", "read", "question")])
    body = Path(world.scratch) / "answer.md"
    body.write_text("Initial answer.", encoding="utf-8")
    run("reply", ids[0], "--body-file", str(body), *AGENT, "--apply")
    ann = stored(batch_id)[ids[0]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.reply(
            ids[0],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body="What about the other case?",
            author_type="user",
            author_id="user",
        )
    refused = run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read.",
        "--outcome",
        f"{addrs[0]}=answered",
        *AGENT,
        "--apply",
        code=5,
    )
    assert refused["error"]["code"] == "OUTCOME_ANSWER_REQUIRED"
    assert stored(batch_id)[ids[0]]["status"] == "open"


def test_user_followup_requeues_an_answered_item(world):
    batch_id, ids, addrs = publish(
        world, [("Does the bound hold?", "read", "question")]
    )
    run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Read.",
        "--outcome",
        f"{addrs[0]}=answered",
        "--outcome-note",
        f"{addrs[0]}=Yes, it holds.",
        *AGENT,
        "--apply",
    )
    assert stored(batch_id)[ids[0]]["status"] == "answered"
    assert run("inbox")["data"]["followUps"] == []
    ann = stored(batch_id)[ids[0]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.reply(
            ids[0],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body="Not convinced; recheck.",
            author_type="user",
            author_id="user",
        )
    (follow,) = run("inbox")["data"]["followUps"]
    (item,) = follow["annotations"]
    assert item["addr"] == addrs[0]
    assert item["status"] == "open"
    assert batch_progress(world, batch_id)["delivered"] == 0


def test_user_resolved_batch_can_close_without_new_evidence(world):
    batch_id, ids, _ = publish(world, [("Resolved.", "read", "comment")])
    ann = stored(batch_id)[ids[0]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.status(
            ids[0], expected_version=ann["version"], status="settled", status_by="user"
        )
    run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Already resolved.",
        *AGENT,
        "--apply",
    )
    assert stored(batch_id)[ids[0]]["status"] == "settled"
    assert batch_progress(world, batch_id)["awaitingAgent"] == 0


def _stored_ann(ann_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return store.get("annotations", ann_id)


def test_agent_confirms_delivered_per_item_items_without_a_second_reply(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("A comment to read.", "read", "comment"),
            ("Does this hold?", "read", "question"),
        ],
    )
    run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Handled.",
        "--outcome",
        f"{addrs[0]}=ack",
        "--outcome",
        f"{addrs[1]}=answered",
        "--outcome-note",
        f"{addrs[1]}=Yes, checked.",
        *AGENT,
        "--apply",
    )
    assert {a["status"] for a in stored(batch_id).values()} == {"answered"}
    with AnnotationStore.open_for_preview("mockid") as store:
        before = ao.outcomes_by_annotation(store, ids)
        assert store.rows("annotation_replies") == []

    # Preview (the default) writes nothing.
    preview = run("confirm-delivered", addrs[0], *AGENT, code=4)["data"]
    assert preview["applied"] is False
    assert _stored_ann(ids[0])["status"] == "answered"

    done = run("confirm-delivered", addrs[0], *AGENT, "--apply")["data"]
    assert done["pendingUserConfirmation"] is False
    assert done["userResolved"] is False
    assert done["confirmedBy"] == "agent:model-x"
    assert done["statusBy"] == "agent"
    assert done["statusBasis"] == ids[0]
    assert [o["kind"] for o in done["evidence"]] == ["ack"]
    assert done["progress"] == {
        "agentResolved": 1,
        "total": 2,
        "delivered": 2,
        "userResolved": 0,
        "pendingUserConfirmation": 1,
        "awaitingAgent": 0,
    }
    ann = _stored_ann(ids[0])
    assert (ann["status"], ann["status_by"], ann["status_basis"]) == (
        "settled",
        "agent",
        ids[0],
    )
    # No duplicate reply and no duplicate outcome: the delivery evidence
    # stands as the audit basis of the agent's confirmation.
    with AnnotationStore.open_for_preview("mockid") as store:
        assert ao.outcomes_by_annotation(store, ids) == before
        assert store.rows("annotation_replies") == []
    assert run("inbox")["data"]["followUps"] == []

    done = run("confirm-delivered", addrs[1], *AGENT, "--apply")["data"]
    assert [o["kind"] for o in done["evidence"]] == ["answered"]
    assert done["progress"] == {
        "agentResolved": 2,
        "total": 2,
        "delivered": 2,
        "userResolved": 0,
        "pendingUserConfirmation": 0,
        "awaitingAgent": 0,
    }
    # Already settled by the agent: a second confirmation is refused, and
    # the item is never counted as resolved by the user.
    refused = run("confirm-delivered", addrs[1], *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"
    assert batch_progress(world, batch_id)["userResolved"] == 0


def test_agent_confirm_refuses_undelivered_followed_up_and_evidence_free(world):
    batch_id, ids, addrs = publish(
        world,
        [
            ("First question?", "read", "question"),
            ("Second question?", "read", "question"),
        ],
    )
    # Nothing delivered yet: a confirmation cannot skip the delivery.
    refused = run("confirm-delivered", addrs[0], *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"
    assert stored(batch_id)[ids[0]]["status"] == "open"

    run(
        "batch",
        "deliver",
        batch_id,
        "--ack",
        "--note",
        "Answered.",
        "--outcome",
        f"{addrs[0]}=answered",
        "--outcome-note",
        f"{addrs[0]}=First answer.",
        "--outcome",
        f"{addrs[1]}=needs_review",
        "--outcome-note",
        f"{addrs[1]}=Cannot tell yet.",
        *AGENT,
        "--apply",
    )
    # needs_review is not a delivery: the item stays open for the user.
    refused = run("confirm-delivered", addrs[1], *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"
    assert stored(batch_id)[ids[1]]["status"] == "open"

    # An unresolved user follow-up requeues the delivered item; the earlier
    # outcome is no longer current evidence for a confirmation.
    ann = stored(batch_id)[ids[0]]
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.reply(
            ids[0],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body="What about the other case?",
            author_type="user",
            author_id="user",
        )
    assert stored(batch_id)[ids[0]]["status"] == "open"
    refused = run("confirm-delivered", addrs[0], *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"
    assert stored(batch_id)[ids[0]]["status"] == "open"

    # An `answered` legacy item with no fulfilling outcome behind it (the
    # shape older rows can hold) carries no evidence to confirm on.
    _legacy_batch, [legacy_id], _legacy_addrs = publish(
        world,
        [("An old question.", "read", "question")],
        per_item=False,
    )
    ann = _stored_ann(legacy_id)
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.status(
            legacy_id,
            expected_version=ann["version"],
            status="answered",
            status_by="agent",
        )
    with AnnotationStore.open_for_preview("mockid") as store:
        assert ao.outcomes_by_annotation(store, [legacy_id])[legacy_id] == []
    refused = run("confirm-delivered", legacy_id, *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"
    assert _stored_ann(legacy_id)["status"] == "answered"


def test_agent_confirms_a_delivered_ask_now(world):
    doc = world.page()
    posted = world.client.post(
        P + "/docs/" + world.doc["doc_id"] + "/asks",
        headers=world.headers,
        json={
            "expectedSha256": doc["sha256"],
            "anchor": {"exact": "placeholder"},
            "body": "Does this hold?",
        },
    )
    assert posted.status_code == 200, posted.text
    ask = posted.json()["data"]["annotation"]
    assert ask["ask"] is True
    ann_id, addr = ask["id"], ask["address"]

    refused = run("confirm-delivered", addr, *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"

    body = Path(world.scratch) / "ask-reply.md"
    body.write_text("Yes, checked.", encoding="utf-8")
    replied = run(
        "reply", addr, "--body-file", str(body), *AGENT, "--apply"
    )["data"]
    # The ordinary reply still leaves the ask answered, pending confirmation.
    assert replied["pendingUserConfirmation"] is True
    assert _stored_ann(ann_id)["status"] == "answered"

    done = run("confirm-delivered", addr, *AGENT, "--apply")["data"]
    assert done["pendingUserConfirmation"] is False
    assert [o["kind"] for o in done["evidence"]] == ["answered"]
    ann = _stored_ann(ann_id)
    assert (ann["status"], ann["status_by"], ann["status_basis"]) == (
        "settled",
        "agent",
        ann_id,
    )
    shown = run("doc", "show", world.doc["doc_id"], "--annotations")["data"]
    (in_doc,) = shown["asks"]
    assert in_doc["id"] == ann_id and in_doc["status"] == "settled"
    assert run("inbox")["data"]["asks"] == []
    follow_up = world.client.post(
        P + f"/annotations/{ann_id}/reply",
        headers=world.headers,
        json={"expectedVersion": ann["version"], "body": "What if sigma changes?"},
    )
    assert follow_up.status_code == 200, follow_up.text
    assert _stored_ann(ann_id)["status"] == "open"
    assert run("inbox")["data"]["asks"]
    refused = run("confirm-delivered", addr, *AGENT, "--apply", code=5)
    assert refused["error"]["code"] == "NOT_PENDING_CONFIRMATION"


def test_legacy_reply_still_settles(world):
    batch_id, ids, _addrs = publish(
        world,
        [("An old comment.", "read", "comment")],
        per_item=False,
        stamp_intent=False,
    )
    body = Path(world.scratch) / "reply.md"
    body.write_text("Read and noted.\n", encoding="utf-8")
    done = run(
        "reply",
        ids[0],
        "--body-file",
        str(body),
        "--status",
        "settled",
        *AGENT,
        "--apply",
    )["data"]
    assert done["pendingUserConfirmation"] is False
    assert stored(batch_id)[ids[0]]["status"] == "settled"


def test_an_amendment_delivers_a_revision_on_the_same_version(world):
    batch_id, ids, addrs = publish(
        world,
        [("Revise this passage.", "revise", "revision")],
        request={"rewrite": True, "research": False, "note": ""},
    )
    source = world.source("fixed.md", "Fixed placeholder passage.")
    done = run(
        "doc", "publish", "--amend", world.doc["doc_id"], "--from", source,
        "--for-batch", batch_id, "--outcome", f"{addrs[0]}=revised",
        *AGENT, "--apply",
    )["data"]["delivered"]  # fmt: skip
    assert done["delivered"] == [ids[0]]
    (outcome,) = done["outcomes"]
    assert outcome["kind"] == "revised"
    # The amended version keeps its number: the revision is on version 1.
    assert outcome["target"] == {"docId": world.doc["doc_id"], "versionSeq": 1}
    assert stored(batch_id)[ids[0]]["status"] == "answered"

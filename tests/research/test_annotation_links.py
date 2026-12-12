"""Research-object actions from a thread (workflow v2, D3).

POST /annotations/{id}/link records one `linked` outcome on the original
annotation: it creates a pending DSN or links an existing pending one
(a decided DSN is refused), links (or first creates) a plan, and asks
for a revision/research through a one-item perItem batch. The original
thread's status and version never move, and a retried confirmation
(same requestId) creates nothing twice.
"""

from __future__ import annotations

import uuid

import pytest
from test_annotation_outcomes import sent_batch
from test_batches import P, World
from test_batches import annotations as batch_annotations

from expnote.research import annotation_outcomes as ao
from expnote.research.annotation_store import AnnotationStore

OPTIONS = [
    {"label": "A", "text": "Proceed as described."},
    {"label": "B", "text": "Do not proceed yet."},
]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def published_one(world, body="Please look into this passage."):
    batch_id = world.batch("free", body, instruction="Please look.")
    (ann,) = batch_annotations(batch_id)
    return batch_id, ann


def link(world, ann_id, **body):
    body.setdefault("expectedVersion", ann_row(ann_id)["version"])
    body.setdefault("requestId", uuid.uuid4().hex)
    return world.client.post(
        P + f"/annotations/{ann_id}/link", headers=world.headers, json=body
    )


def outcomes(ann_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return ao.outcomes_by_annotation(store, [ann_id])[ann_id]


def ann_row(ann_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return dict(store.get("annotations", ann_id))


def decision_row(rec_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return dict(
            store.conn.execute(
                "SELECT * FROM method_decisions WHERE rec_id=?", (rec_id,)
            ).fetchone()
        )


def assert_ok(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_create_pending_decision_records_linked_outcome_and_preserves_thread(world):
    _batch, ann = published_one(world)
    before = ann_row(ann["id"])
    data = assert_ok(
        link(
            world,
            ann["id"],
            action="create-decision",
            expectedVersion=ann["version"],
            title="Noise bound?",
            question="Does it hold?",
            options=OPTIONS,
            note="from the thread",
        )
    )
    dsn = data["decisionId"]
    assert dsn.startswith("DSN-")
    sources = world.client.get(
        P.replace("/discussions", "/methodology") + "/records/" + dsn
    ).json()["data"]["annotationSources"]
    assert sources[0]["address"] == world.doc["doc_id"] + "/ANN-1"
    assert decision_row(dsn)["status"] == "open"
    (outcome,) = outcomes(ann["id"])
    assert outcome["kind"] == "linked"
    assert outcome["target"] == {"recordId": dsn}
    # The note carries the source: quote/version/thread of the origin.
    assert "/ANN-1" in outcome["note"]
    assert world.doc["doc_id"] in outcome["note"]
    assert "expnote-annotation-link:create-decision:" in outcome["note"]
    # Creating the target never settles or re-versions the thread.
    after = ann_row(ann["id"])
    assert (after["status"], after["version"]) == (before["status"], before["version"])


def test_create_decision_retry_is_deduplicated_by_request_id(world):
    _batch, ann = published_one(world)
    request_id = uuid.uuid4().hex
    body = dict(
        action="create-decision",
        requestId=request_id,
        title="Bound?",
        question="Does the bound hold?",
        options=OPTIONS,
    )
    first = assert_ok(link(world, ann["id"], **body))
    # Even with a stale expectedVersion a retry of the recorded
    # confirmation returns the outcome it already made.
    second = assert_ok(link(world, ann["id"], expectedVersion=99, **body))
    assert second["deduplicated"] is True
    assert second["decisionId"] == first["decisionId"]
    assert len(outcomes(ann["id"])) == 1


def test_link_pending_decision_then_decided_decision_is_refused(world):
    batch_id = world.batch(
        "free", "First thread.", "Second thread.", instruction="Please look."
    )
    first, second = batch_annotations(batch_id)
    created = assert_ok(
        link(
            world,
            first["id"],
            action="create-decision",
            title="Bound?",
            question="Does it hold?",
            options=OPTIONS,
        )
    )
    dsn = created["decisionId"]
    linked = assert_ok(link(world, second["id"], action="link-decision", targetId=dsn))
    assert linked["decisionId"] == dsn
    assert outcomes(second["id"])[0]["target"] == {"recordId": dsn}
    # A second link of the same decision is the same fact, not an error.
    again = assert_ok(link(world, second["id"], action="link-decision", targetId=dsn))
    assert again["deduplicated"] is True
    assert len(outcomes(second["id"])) == 1

    # Once decided, linking is a different act and is refused as such.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "UPDATE method_decisions SET status='decided', decided_by='user', "
            "chosen=(SELECT MIN(option_id) FROM decision_options "
            "WHERE rec_id=method_decisions.rec_id) WHERE rec_id=?",
            (dsn,),
        )
    _b2, third = published_one(world, "Third thread.")
    refused = link(world, third["id"], action="link-decision", targetId=dsn)
    assert refused.status_code != 200
    assert refused.json()["error"]["code"] == "ANNOTATION_LINK_TARGET_DECIDED"
    assert outcomes(third["id"]) == []


def test_link_decision_validates_kind_and_existence(world):
    _batch, ann = published_one(world)
    missing = link(world, ann["id"], action="link-decision", targetId="DSN-9999")
    assert missing.status_code != 200
    assert missing.json()["error"]["code"] == "ANNOTATION_LINK_TARGET_NOT_FOUND"
    wrong_kind = link(
        world, ann["id"], action="link-decision", targetId=ann["topic_id"]
    )
    assert wrong_kind.status_code != 200
    assert wrong_kind.json()["error"]["code"] == "ANNOTATION_LINK_TARGET_KIND"
    assert outcomes(ann["id"]) == []


def test_create_plan_then_link_it_from_another_thread(world):
    batch_id = world.batch(
        "free", "Plan thread one.", "Plan thread two.", instruction="Please look."
    )
    first, second = batch_annotations(batch_id)
    request_id = uuid.uuid4().hex
    created = assert_ok(
        link(
            world,
            first["id"],
            action="create-plan",
            planId="PLAN-901A",
            planTitle="Linked plan",
            requestId=request_id,
        )
    )
    assert created["planId"] == "PLAN-901A"
    assert outcomes(first["id"])[0]["target"] == {"planId": "PLAN-901A"}
    # Retrying the same confirmation creates no second outcome.
    retry = assert_ok(
        link(
            world,
            first["id"],
            action="create-plan",
            planId="PLAN-901A",
            planTitle="Linked plan",
            requestId=request_id,
        )
    )
    assert retry["deduplicated"] is True
    assert len(outcomes(first["id"])) == 1
    # The created plan validates as an existing plan for another thread.
    linked = assert_ok(
        link(world, second["id"], action="link-plan", planId="PLAN-901A")
    )
    assert linked["planId"] == "PLAN-901A"
    plan = world.client.get(
        P.split("/discussions")[0] + "/plans/PLAN-901A?annotations=true"
    )
    assert plan.status_code == 200, plan.text
    assert len(plan.json()["data"]["annotation"]["annotationSources"]) == 2
    missing = link(world, second["id"], action="link-plan", planId="PLAN-NOPE-9")
    assert missing.status_code != 200
    assert missing.json()["error"]["code"] == "PLAN_NOT_FOUND"


def test_request_revision_and_research_go_through_per_item_batches(world):
    _batch, ann = published_one(world)
    before = ann_row(ann["id"])
    revised = assert_ok(
        link(
            world,
            ann["id"],
            action="request-revision",
            body="Please revise this passage.",
            requestId="rev-request-0001",
        )
    )
    research_ann = ann_row(revised["requestAnnotationId"])
    assert research_ann["intent"] == "revision"
    assert research_ann["visibility"] == "published"
    sent = sent_batch(world, revised["batchId"])
    assert sent.get("perItem") is True
    assert [a["intent"] for a in sent["annotations"]] == ["revision"]
    (outcome,) = outcomes(ann["id"])
    assert outcome["kind"] == "linked"
    assert outcome["target"] == {
        "docId": world.doc["doc_id"],
        "versionSeq": ann["version_seq"],
        "batchId": revised["batchId"],
        "requestAnnotationId": revised["requestAnnotationId"],
        "requestAddress": world.doc["doc_id"] + "/ANN-2",
    }
    after = ann_row(ann["id"])
    assert (after["status"], after["version"]) == (before["status"], before["version"])

    # A retry of the same confirmation sends no second request.
    again = assert_ok(
        link(
            world,
            ann["id"],
            action="request-revision",
            body="Please revise this passage.",
            requestId="rev-request-0001",
        )
    )
    assert again["deduplicated"] is True
    assert again["requestAnnotationId"] == revised["requestAnnotationId"]
    assert ann_row(ann["id"]) and len(outcomes(ann["id"])) == 1

    researched = assert_ok(
        link(
            world,
            ann["id"],
            action="request-research",
            body="Please research this claim.",
        )
    )
    assert ann_row(researched["requestAnnotationId"])["intent"] == "research"
    sent = sent_batch(world, researched["batchId"])
    request = sent.get("request") or {}
    assert request.get("research") is True


def test_link_guards_draft_and_stale_version(world):
    _batch, ann = published_one(world, "Guarded thread.")
    draft = world.draft("A still-draft thread.")
    refused = link(
        world, draft["annotation"]["id"], action="link-plan", planId="PLAN-901A"
    )
    assert refused.status_code != 200
    assert refused.json()["error"]["code"] == "ANNOTATION_LINK_DRAFT"

    stale = link(
        world,
        ann["id"],
        action="create-decision",
        expectedVersion=ann["version"] + 5,
        title="T?",
        question="Q?",
        options=OPTIONS,
    )
    assert stale.status_code != 200
    assert outcomes(ann["id"]) == []
    bad_action = link(world, ann["id"], action="promote-now")
    assert bad_action.status_code != 200
    assert bad_action.json()["error"]["code"] == "ANNOTATION_LINK_UNKNOWN"


def test_stale_plan_never_writes_a_file(world, tmp_path):
    _, ann = published_one(world)
    before = set(tmp_path.rglob("*.md"))
    refused = link(
        world,
        ann["id"],
        action="create-plan",
        expectedVersion=ann["version"] + 1,
        planId="PLAN-STALE-1",
        planTitle="Stale plan",
    )
    assert refused.status_code == 409
    assert set(tmp_path.rglob("*.md")) == before
    assert not outcomes(ann["id"])


def test_malformed_plan_id_does_not_create_an_unreachable_plan(world, tmp_path):
    _, ann = published_one(world)
    before = set(tmp_path.rglob("*.md"))
    refused = link(
        world,
        ann["id"],
        action="create-plan",
        planId="PLAN-LINK-1",
        planTitle="Invalid",
    )
    assert refused.json()["error"]["code"] == "ANNOTATION_LINK_PLAN_ID"
    assert set(tmp_path.rglob("*.md")) == before
    assert not outcomes(ann["id"])

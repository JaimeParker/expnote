"""Methodology Blueprint Web API routes and HTTP guards.

All content is a synthetic invented placeholder project (a noisy-label image
classifier method) built in temporary homes.
"""

from __future__ import annotations

import copy
import json

import pytest
from fastapi.testclient import TestClient
from writekit import audit_records, invoke, registered_vault

from expnote.research import methodology_blueprint as bp
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.web_routes import create_research_app

TOPIC = "toy"
AGENT = "agent:testmodel"
REF = "Invented Author, Placeholder Title, 2026."
M = "/api/research/projects/mockid/methodology"
B = M + "/blueprint"
D = "/api/research/projects/mockid/methodology/decisions"


def said(text="Invented user words."):
    return ms.quoted(text, relayed_by=AGENT)


def stored_words(store):
    rows = store.conn.execute(
        "SELECT * FROM user_words ORDER BY words_id"
    ).fetchall()
    return [dict(r) for r in rows]


def page_words(store):
    return [r for r in stored_words(store) if r["kind"] == "page"]


def shown_decision(card):
    return {
        "version": card["version"],
        "status": card["status"],
        "question": card["question"],
        "chosen": card["chosen"]["label"] if card.get("chosen") else None,
        "options": [
            {"label": o["label"], "text": o["text"]} for o in card["options"]
        ],
        "willSupersede": card["willSupersede"],
    }


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.headers = {"X-Expnote-Token": app.state.research.write_token}
        self.ids = {}
        with self.store() as store:
            store.create_round(TOPIC, title="Invented topic")
            self.ids = build_records(store)

    def store(self):
        return AnnotationStore.open("mockid")

    def get(self, path="/", **params):
        return self.client.get(
            B + path, params={k: str(v) for k, v in params.items()}
        )

    def post(self, path, body, headers=None):
        return self.client.post(
            B + path,
            headers=self.headers if headers is None else headers,
            json=body,
        )

    def blueprint(self):
        response = self.get()
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def seed_proposal(self, data=None):
        with self.store() as store:
            return bp.propose_blueprint(
                store,
                data or proposal_data(self.ids),
                author=AGENT,
                reason="Invented initial proposal",
            )

    def approve_direct(self, version_id):
        with self.store() as store:
            words = ms.quoted(
                "Approve invented blueprint.", relayed_by=AGENT
            )
            words_id = ms.record_words(store, words)
            return bp.approve_blueprint(store, version_id, words_id=words_id)


def build_records(store):
    ids = {}
    ids["dec_open"] = ms.new_decision(
        store,
        title="Open dedup decision",
        question="How should invented duplicate samples be handled?",
        options=[
            ("a", "Remove invented duplicates."),
            ("b", "Keep invented duplicates."),
        ],
        by=AGENT,
    )
    ids["dec_settled"] = ms.new_decision(
        store,
        title="Settled architecture decision",
        question="Which invented architecture should be used?",
        options=[
            ("a", "Use the invented residual network."),
            ("b", "Use the invented linear baseline."),
        ],
        by=AGENT,
    )
    ms.answer_decision(
        store,
        ids["dec_settled"],
        "a",
        by=ms.quoted("Choose the invented residual network.", relayed_by=AGENT),
    )
    ids["dec_review"] = ms.new_decision(
        store,
        title="Reviewed scoring decision",
        question="How should invented samples be scored?",
        options=[
            ("a", "Use the invented scorer."),
            ("b", "Use the invented fallback scorer."),
        ],
        by=AGENT,
    )
    ms.default_decision(
        store,
        ids["dec_review"],
        "a",
        method_ref=REF,
        reasons="Invented agent reasons.",
        by=AGENT,
    )
    ms.flag_decision(
        store,
        ids["dec_review"],
        reason="Invented review reason.",
        by=AGENT,
    )
    ids["risk"] = ms.add_risk(
        store,
        statement="Invented open risk about noisy labels.",
        fallback="Invented fallback handling.",
        by=AGENT,
    )
    ids["ruling"] = ms.propose_ruling(
        store,
        set_key="subject",
        title="Invented architecture ruling",
        body="The invented ruling text for the architecture step.",
        proposed_in=TOPIC,
        by=AGENT,
    )
    pending = ms.ruling(store, ids["ruling"])["pending"]
    ms.approve_ruling(
        store,
        ids["ruling"],
        text_id=pending["text_id"],
        by=ms.quoted("Approve the invented architecture ruling.", relayed_by=AGENT),
    )
    ids["extra"] = ms.new_decision(
        store,
        title="Unplaced invented decision",
        question="Which invented cleanup should be parked?",
        options=[
            ("a", "Park the invented cleanup."),
            ("b", "Keep the invented cleanup."),
        ],
        by=AGENT,
    )
    return ids


def proposal_data(ids):
    return {
        "reason": "Invented initial blueprint",
        "phases": [
            {"key": "prepare", "title": "Preparation"},
            {"key": "train", "title": "Training"},
        ],
        "parts": [
            {"key": "data", "title": "Data"},
            {"key": "model", "title": "Model"},
        ],
        "steps": [
            {
                "key": "dedup",
                "phase": "prepare",
                "part": "data",
                "title": "Remove duplicates",
                "summary": "Remove duplicate invented records at loading.",
                "scope": "now",
                "records": [
                    {"id": ids["dec_open"], "role": "settles", "note": ""}
                ],
            },
            {
                "key": "arch",
                "phase": "prepare",
                "part": "model",
                "title": "Residual network",
                "summary": "One invented residual network of the chosen size.",
                "scope": "now",
                "records": [
                    {"id": ids["ruling"], "role": "settles", "note": ""},
                    {"id": ids["dec_settled"], "role": "constrains", "note": ""},
                ],
            },
            {
                "key": "review-step",
                "phase": "train",
                "part": "data",
                "title": "Score and review",
                "summary": "Score invented samples with the reviewed scorer.",
                "scope": "now",
                "records": [
                    {"id": ids["dec_review"], "role": "settles", "note": ""},
                    {"id": ids["risk"], "role": "risk", "note": ""},
                ],
            },
            {
                "key": "later-step",
                "phase": "train",
                "part": "model",
                "title": "Later threshold schedule",
                "summary": "Later schedule extending the architecture step.",
                "scope": "later",
                "extends": "arch",
                "records": [],
            },
        ],
        "record_groups": [
            {
                "id": ids["extra"],
                "group": "parked",
                "short_title": "Parked invented cleanup",
                "reason": "Parked until invented evaluation.",
            }
        ],
    }


def v2_data(ids):
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["summary"] = "Reworded invented duplicate removal summary."
        if step["key"] == "arch":
            step["phase"] = "train"
            step["part"] = "data"
            step["position"] = 2
    data["steps"].append(
        {
            "key": "extra-step",
            "phase": "train",
            "part": "model",
            "title": "Extra invented step",
            "summary": "Invented extra evaluation step.",
            "scope": "now",
            "not_needed_because": "invented standard practice",
            "records": [],
        }
    )
    return data


def v3_data(ids):
    data = copy.deepcopy(v2_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["summary"] = "Third invented dedup summary."
    return data


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def step_by_key(payload):
    return {s["key"]: s for s in payload["steps"]}


# --------------------------------------------------------------- GET routes


def test_empty_blueprint_payload(world):
    data = world.blueprint()
    assert data["exists"] is False
    assert data["current"] is None and data["proposal"] is None
    assert data["steps"] == [] and data["versions"] == []
    assert data["shown"]["currentVersion"] is None
    assert data["shown"]["proposalRevision"] is None
    assert data["allRecords"]["counts"]["totalLive"] == len(
        data["allRecords"]["groups"]["not_placed"]
    )


def test_payload_embeds_decision_cards_and_inline_answer_refreshes(world):
    world.seed_proposal()
    data = world.blueprint()
    assert data["exists"] is True
    assert data["current"] is None
    assert data["proposal"]["revision"] == 1
    assert data["shown"]["proposalRevision"] == 1
    steps = step_by_key(data)
    assert steps["dedup"]["state"] == "open"
    assert steps["arch"]["state"] == "settled"
    assert steps["review-step"]["state"] == "under_review"
    assert steps["later-step"]["state"] == "postponed"
    open_entry = next(
        r for r in steps["dedup"]["records"] if r["id"] == world.ids["dec_open"]
    )
    card = open_entry["decision"]
    assert card["id"] == world.ids["dec_open"]
    assert [o["label"] for o in card["options"]] == ["a", "b"]
    assert card["status"] == "open"

    answered = world.client.post(
        f"{D}/{world.ids['dec_open']}/answer",
        headers=world.headers,
        json={"option": "a", "shown": shown_decision(card)},
    )
    assert answered.status_code == 200, answered.text
    refreshed = step_by_key(world.blueprint())
    assert refreshed["dedup"]["state"] == "settled"
    assert "decision" not in refreshed["dedup"]["records"][0]


def test_historical_version_and_diff_routes(world):
    row1 = world.seed_proposal()
    world.approve_direct(row1["versionId"])
    row2 = world.seed_proposal(v2_data(world.ids))
    world.approve_direct(row2["versionId"])
    world.seed_proposal(v3_data(world.ids))

    old = world.get("/versions/1")
    assert old.status_code == 200, old.text
    old_data = old.json()["data"]
    old_steps = step_by_key(old_data)
    assert old_data["version"] == 1
    assert old_steps["dedup"]["summary"] == (
        "Remove duplicate invented records at loading."
    )
    assert "extra-step" not in old_steps

    newer = world.get("/versions/2")
    assert newer.status_code == 200, newer.text
    assert step_by_key(newer.json()["data"])["dedup"]["summary"] == (
        "Reworded invented duplicate removal summary."
    )

    missing = world.get("/versions/99")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"

    diff = world.get("/diff", **{"from": 1, "to": 2})
    assert diff.status_code == 200, diff.text
    diff_data = diff.json()["data"]
    assert diff_data["added"] == 1
    assert diff_data["moved"] >= 1
    assert diff_data["reworded"] == 1
    assert diff_data["recordsChanged"] == 0
    changed = {c["stepKey"]: c for c in diff_data["changes"]}
    assert {"dedup", "arch", "extra-step"} <= set(changed)
    assert changed["dedup"]["reworded"] is True
    assert changed["arch"]["moved"] is True
    assert changed["extra-step"]["change"] == "added"

    to_proposal = world.get("/diff", **{"from": 2, "to": "proposal"})
    assert to_proposal.status_code == 200, to_proposal.text
    proposal_diff = to_proposal.json()["data"]
    assert proposal_diff["reworded"] == 1
    assert proposal_diff["fromVersion"] == 2
    assert proposal_diff["to"]["status"] == "proposed"
    assert {c["stepKey"] for c in proposal_diff["changes"]} == {"dedup"}

    baseline = world.get("/diff", **{"from": "baseline", "to": 1})
    assert baseline.status_code == 200, baseline.text
    base_data = baseline.json()["data"]
    assert base_data["added"] == 4
    assert base_data["fromVersion"] is None and base_data["toVersion"] == 1


def test_diff_route_unknown_versions_return_404(world):
    row = world.seed_proposal()
    world.approve_direct(row["versionId"])
    for params in (
        {"from": 999},
        {"to": 999},
        {"from": "bogus"},
        {"to": "bogus"},
        {"from": "later"},
        {"to": "later"},
    ):
        response = world.get("/diff", **params)
        assert response.status_code == 404, (params, response.text)
        assert response.json()["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"


# -------------------------------------------------------------- POST routes


def test_proposal_route_creates_new_immutable_revision(world):
    first = world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]
    assert shown["proposalRevision"] == first["seq"]

    response = world.post(
        "/proposal",
        {
            "shown": shown,
            "edits": {"dedup": {"summary": "User revised dedup summary."}},
            "moves": [
                {
                    "id": world.ids["extra"],
                    "group": "principle",
                    "short_title": "Extra invented principle",
                    "reason": "Invented user reason",
                }
            ],
            "reason": "Invented user revision",
            "words": "Use this revised invented wording.",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["proposal"]["revision"] == 2
    assert payload["proposal"]["reason"] == "Invented user revision"
    assert step_by_key(payload)["dedup"]["summary"] == "User revised dedup summary."
    groups = {g["rec_id"]: g for g in payload["proposal"]["recordGroups"]}
    assert groups[world.ids["extra"]]["group_key"] == "principle"

    with world.store() as store:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM blueprint_versions ORDER BY seq"
            )
        ]
        assert [r["status"] for r in rows] == ["replaced", "proposed"]
        assert rows[0]["replaced_by_version"] == rows[1]["version_id"]
        old_text = store.conn.execute(
            "SELECT summary FROM blueprint_steps WHERE version_id=? AND step_key=?",
            (rows[0]["version_id"], "dedup"),
        ).fetchone()[0]
        assert old_text == "Remove duplicate invented records at loading."
        pages = page_words(store)
        assert len(pages) == 1
        assert pages[0]["quote"] == "Use this revised invented wording."
        assert json.loads(pages[0]["selected_json"]) == ["Propose"]


def test_proposal_route_starts_from_the_approved_version(world):
    first = world.seed_proposal()
    world.approve_direct(first["versionId"])
    data = world.blueprint()
    assert data["proposal"] is None and data["shown"]["currentVersion"] == 1
    assert "flow" in data and all("shortLabel" in s for s in data["steps"])

    response = world.post(
        "/proposal",
        {
            "shown": data["shown"],
            "edits": {"dedup": {"short_label": "Deduplicate", "position": 1}},
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["shown"]["currentVersion"] == 1, "version 1 stays current"
    assert payload["proposal"]["revision"] == 2
    assert payload["proposal"]["steps"][0]["short_label"] == "Deduplicate" or any(
        s["step_key"] == "dedup" and s["short_label"] == "Deduplicate"
        for s in payload["proposal"]["steps"]
    )
    assert [c["stepKey"] for c in payload["proposal"]["diff"]["changes"]] == ["dedup"]
    assert step_by_key(payload)["dedup"]["shortLabel"] == ""


def test_approve_with_edits_is_refused_when_no_proposal_is_waiting(world):
    first = world.seed_proposal()
    world.approve_direct(first["versionId"])
    data = world.blueprint()
    assert data["proposal"] is None

    def counts():
        with world.store() as store:
            return (
                store.conn.execute(
                    "SELECT COUNT(*) FROM blueprint_versions"
                ).fetchone()[0],
                store.conn.execute("SELECT COUNT(*) FROM user_words").fetchone()[0],
            )

    before = counts()
    response = world.post(
        "/approve",
        {
            "shown": data["shown"],
            "words": "I approve this invented edit.",
            "edits": {"dedup": {"short_label": "Deduplicate"}},
        },
    )
    assert response.status_code >= 400, response.text
    assert response.json()["error"]["code"] == "BLUEPRINT_NO_PROPOSAL"
    assert counts() == before, "nothing was written"
    assert world.blueprint()["shown"]["currentVersion"] == 1
    # Starting a proposal with Edit and Save stays possible.
    started = world.post(
        "/proposal",
        {"shown": data["shown"], "edits": {"dedup": {"short_label": "Deduplicate"}}},
    )
    assert started.status_code == 200, started.text


def test_approve_route_approves_proposal_without_mutating_other_records(world):
    world.seed_proposal()
    data = world.blueprint()
    before = world_snapshot(world)

    response = world.post(
        "/approve",
        {"shown": data["shown"], "words": "I approve this invented blueprint."},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["current"]["version"] == 1
    assert payload["current"]["approvedBy"] == "web"
    assert payload["proposal"] is None
    assert payload["shown"]["currentVersion"] == 1
    assert payload["shown"]["proposalRevision"] is None
    assert step_by_key(payload)["dedup"]["state"] == "open"
    assert payload["words"][-1]["quote"] == "I approve this invented blueprint."
    assert payload["words"][-1]["selected"] == ["Approve"]
    assert payload["words"][-1]["shown"][0] == {
        "label": "Approve",
        "act": "approve",
    }

    assert world_snapshot(world) == before
    with world.store() as store:
        row = dict(
            store.conn.execute("SELECT * FROM blueprint_versions").fetchone()
        )
        assert row["status"] == "approved"
        assert row["approved_version"] == 1
        assert row["approved_at"] is not None
        assert row["approved_words_id"] == payload["words"][-1]["wordsId"]
    assert any(
        "blueprint" in str(event.get("payload", {}).get("command", ""))
        for event in audit_records()
    )


def test_approve_route_with_inline_edits_moves_and_comments(world):
    first = world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]
    response = world.post(
        "/approve",
        {
            "shown": shown,
            "words": "Approve with invented inline changes.",
            "edits": {
                "dedup": {"summary": "Approved inline dedup summary."}
            },
            "moves": [
                {
                    "id": world.ids["extra"],
                    "group": "overtaken",
                    "short_title": "Overtaken invented cleanup",
                    "reason": "Invented inline move",
                }
            ],
            "comments": [
                {
                    "stepKey": "dedup",
                    "body": "Invented inline step comment.",
                },
                {
                    "recordId": world.ids["extra"],
                    "body": "Invented inline record comment.",
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["current"]["version"] == 1
    assert step_by_key(payload)["dedup"]["summary"] == "Approved inline dedup summary."
    assert [
        c["body"] for c in step_by_key(payload)["dedup"]["comments"]
    ] == ["Invented inline step comment."]
    records_groups = payload["allRecords"]["groups"]
    overturned = next(
        r for r in records_groups["overtaken"] if r["id"] == world.ids["extra"]
    )
    assert [c["body"] for c in overturned["comments"]] == [
        "Invented inline record comment."
    ]
    historical = world.get("/versions/1")
    assert historical.status_code == 200, historical.text
    hist_groups = {
        g["rec_id"]: g for g in historical.json()["data"]["recordGroups"]
    }
    assert hist_groups[world.ids["extra"]]["group_key"] == "overtaken"

    with world.store() as store:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM blueprint_versions ORDER BY seq"
            )
        ]
        # The original waiting proposal was replaced by the edited revision,
        # which was then approved.
        assert len(rows) == 2
        assert rows[0]["version_id"] == first["versionId"]
        assert rows[0]["status"] == "replaced"
        assert rows[0]["replaced_by_version"] == rows[1]["version_id"]
        assert rows[1]["status"] == "approved"
        assert rows[1]["approved_version"] == 1
        comments = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM blueprint_comments ORDER BY comment_id"
            )
        ]
        assert [c["target_kind"] for c in comments] == ["step", "record"]
        assert all(c["version_id"] == rows[1]["version_id"] for c in comments)
        assert all(c["words_id"] == rows[1]["approved_words_id"] for c in comments)


def test_reject_route_preserves_proposal_history(world):
    first = world.seed_proposal()
    data = world.blueprint()
    response = world.post(
        "/reject",
        {"shown": data["shown"], "words": "Reject this invented proposal."},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["exists"] is False
    assert payload["current"] is None and payload["proposal"] is None
    assert payload["words"][-1]["quote"] == "Reject this invented proposal."
    assert payload["words"][-1]["selected"] == ["Reject"]
    with world.store() as store:
        row = dict(
            store.conn.execute(
                "SELECT * FROM blueprint_versions WHERE version_id=?",
                (first["versionId"],),
            ).fetchone()
        )
        assert row["status"] == "rejected"
        assert row["rejected_at"] is not None
        assert row["rejected_words_id"] == payload["words"][-1]["wordsId"]


def test_comment_routes_store_words_and_comments(world):
    world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]

    step = world.post(
        "/steps/dedup/comments",
        {"shown": shown, "body": "Invented step comment."},
    )
    assert step.status_code == 200, step.text
    step_payload = step.json()["data"]
    assert [
        c["body"] for c in step_by_key(step_payload)["dedup"]["comments"]
    ] == ["Invented step comment."]
    assert step_payload["words"][-1]["quote"] == "Invented step comment."
    assert step_payload["words"][-1]["selected"] == ["Comment"]
    assert step_payload["words"][-1]["description"] == "Blueprint step dedup"

    record = world.post(
        f"/records/{world.ids['extra']}/comments",
        {"shown": shown, "body": "Invented record comment."},
    )
    assert record.status_code == 200, record.text
    record_payload = record.json()["data"]
    parked = next(
        r
        for r in record_payload["allRecords"]["groups"]["parked"]
        if r["id"] == world.ids["extra"]
    )
    assert [c["body"] for c in parked["comments"]] == ["Invented record comment."]
    assert record_payload["words"][-1]["description"] == (
        f"Blueprint record {world.ids['extra']}"
    )

    with world.store() as store:
        comments = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM blueprint_comments ORDER BY comment_id"
            )
        ]
        assert len(comments) == 2
        assert [c["target_kind"] for c in comments] == ["step", "record"]
        assert len(page_words(store)) == 2

    empty = world.post(
        "/steps/dedup/comments", {"shown": shown, "body": "   "}
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "BLUEPRINT_INVALID"
    unknown_step = world.post(
        "/steps/no-such-step/comments",
        {"shown": shown, "body": "Invented body."},
    )
    assert unknown_step.status_code == 404
    assert unknown_step.json()["error"]["code"] == "BLUEPRINT_STEP_NOT_FOUND"
    unknown_record = world.post(
        "/records/REC-NOPE/comments",
        {"shown": shown, "body": "Invented body."},
    )
    assert unknown_record.status_code == 404
    assert unknown_record.json()["error"]["code"] == "BLUEPRINT_UNKNOWN_RECORD"
    with world.store() as store:
        assert len(page_words(store)) == 2


def test_approve_route_words_and_comments_reach_inbox(world):
    world.seed_proposal()
    data = world.blueprint()
    response = world.post(
        "/approve",
        {
            "shown": data["shown"],
            "words": "Approve the invented blueprint with a review note.",
            "comments": [
                {
                    "stepKey": "dedup",
                    "body": "Invented inline review comment.",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["current"]["version"] == 1
    inbox = invoke("methodology", "inbox", "--json")
    assert inbox.exit_code == 0, inbox.output
    envelope = json.loads(inbox.stdout)
    assert envelope["ok"] is True
    inbox_data = envelope["data"]
    comments = inbox_data["blueprintComments"]
    assert [c["body"] for c in comments] == ["Invented inline review comment."]
    words_id = comments[0]["wordsId"]
    answers = [a for a in inbox_data["answers"] if a["wordsId"] == words_id]
    assert len(answers) == 1
    assert answers[0]["quote"] == (
        "Approve the invented blueprint with a review note."
    )
    assert [act["action"] for act in answers[0]["acts"]] == ["approve_blueprint"]


def test_proposal_and_approve_routes_reject_malformed_edits_and_moves(world):
    world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]
    words_before = snapshot_words(world)
    versions_before = world.get("/").json()["data"]["proposal"]["revision"]
    malformed = (
        {"edits": 42},
        {"edits": {"dedup": "not-a-mapping"}},
        {"edits": {"dedup": {"also_phases": 42}}},
        {"moves": 42},
        {"moves": ["not-a-mapping"]},
    )
    for path, extra in (
        ("/proposal", {"words": "Propose invented malformed wording."}),
        ("/approve", {"words": "Approve the invented malformed wording."}),
    ):
        for fields in malformed:
            body = {"shown": shown, **extra, **fields}
            response = world.post(path, body)
            assert response.status_code == 422, (path, fields, response.text)
            assert response.json()["error"]["code"] == "BLUEPRINT_INVALID"
    assert snapshot_words(world) == words_before
    assert world.get("/").json()["data"]["proposal"]["revision"] == (
        versions_before
    )


def test_shown_missing_and_stale_guards(world):
    world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]
    before_words = snapshot_words(world)

    missing = world.post("/approve", {})
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "PAGE_SHOWN_REQUIRED"
    wrong = world.post("/approve", {"shown": "not-a-dict"})
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "PAGE_SHOWN_REQUIRED"
    for path in (
        "/reject",
        "/proposal",
        "/steps/dedup/comments",
        "/records/REC-1/comments",
    ):
        response = world.post(path, {"body": "Invented text."})
        assert response.status_code == 422, (path, response.text)
        assert response.json()["error"]["code"] == "PAGE_SHOWN_REQUIRED"

    # Move the waiting proposal to a new revision while the page still holds
    # the old `shown`.
    with world.store() as store:
        bp.edit_proposal(
            store,
            edits={"dedup": {"summary": "Concurrent invented edit."}},
            author="gui",
        )
    stale = world.post(
        "/approve", {"shown": shown, "words": "Approve the stale page."}
    )
    assert stale.status_code == 409, stale.text
    error = stale.json()["error"]
    assert error["code"] == "PAGE_STALE"
    assert error["remediation"]
    assert error["details"]["shown"] == shown
    assert error["details"]["current"]["proposalRevision"] == 2
    assert snapshot_words(world) == before_words

    # Changing the approved version also invalidates a page holding only the
    # proposal revision.
    current = world.blueprint()["shown"]
    rejected = world.post(
        "/reject", {"shown": current, "words": "Reject this invented revision."}
    )
    assert rejected.status_code == 200, rejected.text
    # A fresh proposal now waits; approving it changes currentVersion.
    world.seed_proposal()
    fresh = world.blueprint()["shown"]
    world.approve_direct(
        world.blueprint()["proposal"]["versionId"]
    )
    stale_current = world.post(
        "/reject", {"shown": fresh, "words": "Reject a stale page."}
    )
    assert stale_current.status_code == 409
    assert stale_current.json()["error"]["code"] == "PAGE_STALE"


def test_auth_token_origin_and_no_write_on_refusal(world):
    world.seed_proposal()
    data = world.blueprint()
    shown = data["shown"]
    before_words = snapshot_words(world)

    for path, body in (
        ("/approve", {"shown": shown, "words": "No token."}),
        ("/reject", {"shown": shown, "words": "No token."}),
        ("/proposal", {"shown": shown, "words": "No token."}),
        ("/steps/dedup/comments", {"shown": shown, "body": "No token."}),
        ("/records/REC-1/comments", {"shown": shown, "body": "No token."}),
    ):
        no_token = world.post(path, body, headers={})
        assert no_token.status_code == 403, (path, no_token.text)
        assert no_token.json()["error"]["code"] == "FORBIDDEN_TOKEN"
        bad_origin = world.post(
            path,
            body,
            headers={**world.headers, "Origin": "http://evil.example"},
        )
        assert bad_origin.status_code == 403, (path, bad_origin.text)
        assert bad_origin.json()["error"]["code"] == "FORBIDDEN_ORIGIN"
    assert snapshot_words(world) == before_words


def world_snapshot(world):
    tables = (
        "records",
        "rulings",
        "ruling_texts",
        "method_decisions",
        "decision_options",
        "decision_answers",
        "questions",
        "risks",
        "record_events",
        "links",
    )
    with world.store() as store:
        out = {}
        for table in tables:
            out[table] = [
                dict(r)
                for r in store.conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
        return out


def snapshot_words(world):
    with world.store() as store:
        return stored_words(store)


def test_blueprint_api_rejects_falsey_malformed_fields_and_bad_diff_refs(world):
    world.seed_proposal()
    bp = world.blueprint()
    for bad_body in (
        {"shown": bp["shown"], "edits": 0},
        {"shown": bp["shown"], "moves": False},
        {"shown": bp["shown"], "comments": ""},
    ):
        resp = world.post("/approve", bad_body)
        assert resp.status_code == 422, (bad_body, resp.text)
        assert resp.json()["error"]["code"] == "BLUEPRINT_INVALID"
    # Proposal is still waiting (not committed by falsey malformed fields).
    still = world.blueprint()
    assert still["current"] is None and still["proposal"] is not None
    # Diff refs reject non-ASCII digits, oversized ints, and unapproved internal ids.
    for ref in ("²", "999999999999999999999999", str(still["proposal"]["versionId"])):
        resp = world.get("/diff", **{"from": ref, "to": "proposal"})
        assert resp.status_code == 404, (ref, resp.text)
        assert resp.json()["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"


@pytest.mark.parametrize("path", ["/approve", "/reject"])
def test_decision_bound_to_exact_shown_revision(world, path):
    world.seed_proposal()
    shown = world.blueprint()["shown"]
    assert shown["proposalRevision"] == 1
    before = snapshot_words(world)
    for invalid in (
        {"proposalRevision": True},
        {"proposalRevision": 1.0},
        {"proposalRevision": None},
        {"proposal_revision": 2},
        {"current_version": 1},
    ):
        response = world.post(
            path, {"shown": {**shown, **invalid}, "words": "OK"}
        )
        assert response.status_code == 409, response.text
    world.seed_proposal(v2_data(world.ids))
    old = world.blueprint()["shown"]
    assert old["proposalRevision"] == 2
    world.seed_proposal(v3_data(world.ids))
    response = world.post(path, {"shown": old, "words": "Review revision 2."})
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "PAGE_STALE"
    assert world.blueprint()["shown"]["proposalRevision"] == 3
    assert snapshot_words(world) == before

    world.post("/approve", {"shown": world.blueprint()["shown"], "words": "OK"})
    world.seed_proposal(v2_data(world.ids))
    shown = world.blueprint()["shown"]
    assert shown["currentVersion"] == 1
    for invalid in (True, 1.0):
        response = world.post(
            path, {"shown": {**shown, "currentVersion": invalid}, "words": "OK"}
        )
        assert response.status_code == 409, response.text

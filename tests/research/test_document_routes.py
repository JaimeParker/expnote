"""Track T3 HTTP: legacy Overview routes gain `?annotations=1`, the new
documents write/diff routes go through the discussion mutate pipeline, and
methodology document payloads stay a superset of the legacy shape."""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient
from writekit import registered_vault

from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.web_routes import create_research_app

BASE = "/api/research/projects/mockid"
DISCUSSIONS = BASE + "/discussions"
PLAN_ID = "PLAN-900A"
EV_STEM = "EV--PLAN-900A 演示"
RES_STEM = "RES--PLAN-900A 判读"
EXEC_STEM = "执行方案--PLAN-900A S1"
ANALYSIS_PATH = "analysis/Toy guide.md"
ANALYSIS_TEXT = """---
type: research-analysis
title: Toy analysis
---
# Analysis

Analysis body words here.
"""
PLAIN_STEM = "别的笔记"


def _world(tmp_path):
    root, proj = registered_vault(tmp_path)
    guide = proj / ANALYSIS_PATH
    guide.parent.mkdir(parents=True, exist_ok=True)
    guide.write_text(ANALYSIS_TEXT, encoding="utf-8")
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    return client, headers, root, proj


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _store_snapshot():
    path = store_path("mockid")
    if not path.is_file():
        return None
    with AnnotationStore.open_for_preview("mockid") as store:
        return {
            table: store.rows(table)
            for table in ("discussion_docs", "doc_versions", "annotations")
        }


def test_routes_without_flag_open_no_annotation_store(tmp_path):
    client, _, _, _ = _world(tmp_path)
    before = _store_snapshot()
    for url in (
        f"{BASE}/plans/{PLAN_ID}",
        f"{BASE}/ev/{EV_STEM}",
        f"{BASE}/note/{RES_STEM}",
        f"{BASE}/note/Toy guide",
        f"{BASE}/note/{PLAIN_STEM}",
    ):
        response = client.get(url, params={"refresh": "true"})
        assert response.status_code == 200, response.text
        assert "annotation" not in response.json()["data"]
    assert _store_snapshot() == before


def test_routes_without_flag_are_stable(tmp_path):
    client, _, _, _ = _world(tmp_path)
    urls = (
        f"{BASE}/plans/{PLAN_ID}",
        f"{BASE}/ev/{EV_STEM}",
        f"{BASE}/note/{RES_STEM}",
    )
    for url in urls:
        first = client.get(url, params={"refresh": "true"})
        second = client.get(url)
        assert first.status_code == second.status_code == 200
        body = first.json()
        body.pop("meta", None)
        other = second.json()
        other.pop("meta", None)
        assert body == other


def test_plan_annotations_flag_and_create_flow(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    url = f"{BASE}/plans/{PLAN_ID}"
    before = _store_snapshot()
    annotated = client.get(url, params={"annotations": "1", "refresh": "true"})
    assert annotated.status_code == 200, annotated.text
    data = annotated.json()["data"]
    # The GET itself wrote nothing: no doc registered, no version recorded.
    assert _store_snapshot() == before
    block = data["annotation"]
    assert block["kind"] == "plan"
    assert block["docId"] is None
    assert block["registered"] is False
    assert block["currentRecorded"] is False
    assert block["annotations"] == []
    assert block["capabilities"]["annotate"] is True
    assert "data-block-idx" in data["html"]

    created = client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/annotations",
        headers=headers,
        json={
            "body": "first note",
            "anchor": {"exact": "问题"},
            "expectedSha256": block["sha256"],
        },
    )
    assert created.status_code == 200, created.text
    created_data = created.json()["data"]
    assert created_data["docId"]
    assert created_data["annotation"]["address"] == f"{created_data['docId']}/ANN-1"
    assert created_data["annotation"]["label"] == "ANN-1"
    assert created_data["annotation"]["localNo"] == 1
    assert created_data["annotation"]["legacyId"] == created_data["annotation"]["id"]
    assert created_data["annotation"]["visibility"] == "published"
    assert created_data["annotation"]["topic_id"] is None

    shown = client.get(url, params={"annotations": "1"}).json()["data"]
    assert shown["annotation"]["docId"] == created_data["docId"]
    assert shown["annotation"]["currentRecorded"] is True
    assert shown["annotation"]["versionSeq"] == 1
    row = shown["annotation"]["annotations"][0]
    assert row["address"] == created_data["annotation"]["address"]
    assert row["label"] == "ANN-1"
    assert row["scope"] == {"kind": "doc", "id": created_data["docId"]}
    assert shown["annotation"]["scope"] == {
        "kind": "doc",
        "id": created_data["docId"],
    }


def test_two_docs_both_local_ann_1(tmp_path):
    client, headers, _, _ = _world(tmp_path)

    def annotate(kind, ident, anchor_text):
        block = client.get(
            f"{BASE}/{'plans/' + ident if kind == 'plan' else 'ev/' + ident}",
            params={"annotations": "1", "refresh": "true"},
        ).json()["data"]["annotation"]
        response = client.post(
            f"{BASE}/documents/{kind}/{ident}/annotations",
            headers=headers,
            json={
                "body": "note",
                "anchor": {"exact": anchor_text},
                "expectedSha256": block["sha256"],
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    plan = annotate("plan", PLAN_ID, "问题")
    evidence = annotate("evidence", EV_STEM, "终点表")
    assert plan["annotation"]["localNo"] == evidence["annotation"]["localNo"] == 1
    assert plan["annotation"]["address"].endswith("/ANN-1")
    assert evidence["annotation"]["address"].endswith("/ANN-1")
    assert plan["docId"] != evidence["docId"]


def test_create_annotation_sha_conflict(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    response = client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/annotations",
        headers=headers,
        json={"body": "note", "anchor": {}, "expectedSha256": "0" * 64},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


def test_record_version_idempotent_and_historical_readonly(tmp_path):
    client, headers, _, proj = _world(tmp_path)
    block = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]
    first = client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/versions",
        headers=headers,
        json={"expectedSha256": block["sha256"]},
    )
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    assert first_data["created"] is True
    again = client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/versions",
        headers=headers,
        json={"expectedSha256": block["sha256"]},
    )
    assert again.json()["data"] == {**first_data, "created": False}

    plan_file = proj / "plans/PLAN-900A--demo.md"
    plan_file.write_text(
        plan_file.read_text(encoding="utf-8") + "\nA brand new sentence.\n",
        encoding="utf-8",
    )
    current = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]
    assert current["annotation"]["currentRecorded"] is False
    assert current["annotation"]["versionSeq"] is None

    historical = client.get(
        f"{BASE}/plans/{PLAN_ID}",
        params={"annotations": "1", "version": "1", "refresh": "true"},
    ).json()["data"]
    assert historical["annotation"]["versionSeq"] == 1
    assert historical["annotation"]["capabilities"] == {
        "annotate": False,
        "edit": False,
        "editLock": "historical_version",
        "configError": None,
        "editSource": "lock",
        "readonlyReason": "historical version",
    }
    assert "A brand new sentence." not in historical["html"]
    assert "data-block-idx" in historical["html"]


def test_documents_diff_to_current(tmp_path):
    client, headers, _, proj = _world(tmp_path)
    block = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]
    client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/versions",
        headers=headers,
        json={"expectedSha256": block["sha256"]},
    )
    plan_file = proj / "plans/PLAN-900A--demo.md"
    plan_file.write_text(
        plan_file.read_text(encoding="utf-8") + "\nDiff marker line.\n",
        encoding="utf-8",
    )
    current = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]
    response = client.get(
        f"{BASE}/documents/plan/{PLAN_ID}/diff",
        params={"from": "1", "to": "current", "sha": current["sha256"]},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "split" in data and data["split"]
    assert "Diff marker line." in data["unified"]
    assert data["versions"]


def test_overview_followups_and_refusals(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    block = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]
    created = client.post(
        f"{BASE}/documents/plan/{PLAN_ID}/annotations",
        headers=headers,
        json={
            "body": "note",
            "anchor": {"exact": "问题"},
            "expectedSha256": block["sha256"],
        },
    ).json()["data"]
    ann = created["annotation"]
    doc_id = created["docId"]

    reply = client.post(
        f"{DISCUSSIONS}/annotations/{ann['id']}/reply",
        headers=headers,
        json={
            "body": "a reply",
            "expectedVersion": ann["version"],
            "expectedSha256": ann["version_sha256"],
        },
    )
    assert reply.status_code == 200, reply.text

    shown = client.get(f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1"}).json()[
        "data"
    ]["annotation"]["annotations"][0]
    status = client.post(
        f"{DISCUSSIONS}/annotations/{ann['id']}/status",
        headers=headers,
        json={"expectedVersion": shown["version"], "status": "needs_research"},
    )
    assert status.status_code == 200, status.text
    assert status.json()["data"]["annotation"]["status"] == "needs_research"

    decide = client.post(
        f"{DISCUSSIONS}/annotations/{ann['id']}/decide",
        headers=headers,
        json={
            "expectedVersion": shown["version"] + 1,
            "scope": "research",
            "title": "x",
        },
    )
    assert decide.status_code == 409, decide.text
    assert decide.json()["error"]["code"] == "CONFLICT"

    drafts = client.post(
        f"{DISCUSSIONS}/docs/{doc_id}/annotations",
        headers=headers,
        json={
            "body": "draft",
            "anchor": {"exact": "问题"},
            "expectedSha256": block["sha256"],
        },
    )
    assert drafts.status_code == 409, drafts.text


def test_overview_writes_stay_open_when_adopted(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at, by_words)"
            " VALUES ('{}', '', '{}', '2026-01-01', NULL)"
        )
    block = client.get(
        f"{BASE}/plans/{PLAN_ID}", params={"annotations": "1", "refresh": "true"}
    ).json()["data"]["annotation"]
    for url, body in (
        (
            f"{BASE}/documents/plan/{PLAN_ID}/annotations",
            {
                "body": "x",
                "anchor": {"exact": "问题"},
                "expectedSha256": block["sha256"],
            },
        ),
        (
            f"{BASE}/documents/plan/{PLAN_ID}/versions",
            {"expectedSha256": block["sha256"]},
        ),
    ):
        # R7: Overview documents are not methodology rounds, so adopting a
        # project retires neither action.
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 200, response.text


def test_analysis_note_annotations_but_plain_note_never_opens_store(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    before = _store_snapshot()
    plain = client.get(
        f"{BASE}/note/{PLAIN_STEM}", params={"annotations": "1", "refresh": "true"}
    )
    assert plain.status_code == 200, plain.text
    assert "annotation" not in plain.json()["data"]
    assert _store_snapshot() == before

    analysis = client.get(
        f"{BASE}/note/Toy guide", params={"annotations": "1", "refresh": "true"}
    )
    assert analysis.status_code == 200, analysis.text
    block = analysis.json()["data"]["annotation"]
    assert block["kind"] == "analysis"
    created = client.post(
        f"{BASE}/documents/analysis/Toy guide/annotations",
        headers=headers,
        json={
            "body": "guide note",
            "anchor": {"exact": "Guide body"},
            "expectedSha256": block["sha256"],
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["annotation"]["label"] == "ANN-1"


def test_result_note_annotations(tmp_path):
    client, headers, _, _ = _world(tmp_path)
    response = client.get(
        f"{BASE}/note/{RES_STEM}", params={"annotations": "1", "refresh": "true"}
    )
    assert response.status_code == 200, response.text
    block = response.json()["data"]["annotation"]
    assert block["kind"] == "result"
    created = client.post(
        f"{BASE}/documents/result/{RES_STEM}/annotations",
        headers=headers,
        json={
            "body": "result note",
            "anchor": {"exact": "RES--PLAN-900A"},
            "expectedSha256": block["sha256"],
        },
    )
    assert created.status_code == 200, created.text


def test_exec_plan_note_annotations(tmp_path):
    """An exec-plan is stored under the `plan` kind but reads on the note page:
    that page carries its annotations, and the links made from its record open
    that page, not a plan page."""
    client, headers, _, _ = _world(tmp_path)
    first = client.get(
        f"{BASE}/note/{EXEC_STEM}", params={"annotations": "1", "refresh": "true"}
    )
    assert first.status_code == 200, first.text
    block = first.json()["data"]["annotation"]
    assert (block["kind"], block["registered"]) == ("plan", False)
    created = client.post(
        f"{BASE}/documents/plan/{EXEC_STEM}/annotations",
        headers=headers,
        json={
            "body": "exec note",
            "anchor": {"exact": "A > B"},
            "expectedSha256": block["sha256"],
        },
    )
    assert created.status_code == 200, created.text
    made = created.json()["data"]
    for version in ({}, {"version": "1"}):
        shown = client.get(
            f"{BASE}/note/{EXEC_STEM}", params={"annotations": "1", **version}
        )
        assert shown.status_code == 200, shown.text
        data = shown.json()["data"]
        assert data["note"]["type"] == "exec-plan"
        assert data["annotation"]["docId"] == made["docId"]
        (row,) = data["annotation"]["annotations"]
        assert row["address"] == made["annotation"]["address"]
        assert "data-block-idx" in data["html"]

    for ident in (made["docId"], made["annotation"]["id"]):
        record = client.get(f"{BASE}/methodology/records/{ident}")
        assert record.status_code == 200, record.text
        target = record.json()["data"]["pageTarget"]
        assert (target["kind"], target["docKind"]) == ("note", "plan")
        assert client.get(f"{BASE}/{target['path']}").status_code == 200


# The methodology document payload before this refactor (discuss_web
# `document()`), captured key by key: the new payload must be a superset.
METHODOLOGY_LEGACY_KEYS = {
    # discussion_docs row spread
    "doc_id", "topic_id", "doc_kind", "slug", "title", "file_key", "seq",
    "sub_seq", "round_no", "disk_sha256", "current_version_seq",
    "current_sha256", "created_at", "updated_at", "version",
    # assembled by document()
    "round_id", "html", "anchorLayout", "project_id", "topic_docs",
    "versionSeq", "sha256", "provenance", "versions",
    "previousVersionBanner", "annotationIndex", "annotations",
    "activeDraftBatch", "batchActions", "batches", "carriedOpen",
    "decisions", "records", "sectionTarget",
}


def test_methodology_payload_is_superset(tmp_path):
    from test_discuss_web import world

    client, _headers, doc, _source, _args = world(tmp_path)
    response = client.get(f"{DISCUSSIONS}/docs/{doc['doc_id']}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert METHODOLOGY_LEGACY_KEYS - set(data) == set()
    # New core keys (T5 block, since methodology payload IS the block).
    for key in (
        "kind", "docId", "registered", "scope", "addressPrefix",
        "matchedVersionSeq", "latestRecordedSha", "currentRecorded",
        "capabilities",
    ):
        assert key in data, key
    assert data["kind"] == "methodology"
    assert data["docId"] == doc["doc_id"]
    assert data["capabilities"]["annotate"] is True

"""Track T3 backend document model: one body selector per kind, the frozen
document_model API, and the annotation payload field names the landed
frontend (Track T5) expects."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from minivault import build_vault, make_context

from expnote.research import entities
from expnote.research.annotation_store import AnnotationStore
from expnote.research.document_model import (
    AnalysisDoc,
    EvidenceDoc,
    MethodologyDoc,
    PlanDoc,
    ResultDoc,
    load_document,
    view_for_project,
)
from expnote.research.errors import ResearchError
from expnote.research.view import open_view

ANALYSIS_TEXT = """---
type: research-guide
title: Toy guide
---
# Guide

Guide body paragraph.
"""

GUIDE_PATH = "analysis/Toy guide.md"


def _world(tmp_path, *, analysis=False):
    root, proj = build_vault(tmp_path)
    if analysis:
        path = proj / GUIDE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ANALYSIS_TEXT, encoding="utf-8")
    return root, proj


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_body_selector_per_kind_non_split(tmp_path):
    root, proj = _world(tmp_path, analysis=True)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        assert isinstance(plan, PlanDoc)
        assert plan.body() == entities.find_plan(view, "PLAN-900A").body

        evidence = load_document(view, "evidence", "EV--PLAN-900A 演示")
        assert isinstance(evidence, EvidenceDoc)
        assert evidence.body() == entities.find_by_id(
            view, "evidence", "EV--PLAN-900A 演示"
        ).body

        # Result: the stored (index) body of the default view.
        result = load_document(view, "result", "RES--PLAN-900A 判读")
        assert isinstance(result, ResultDoc)
        stored = view.conn.execute(
            "SELECT n.body FROM notes n JOIN files f ON n.file_id=f.id WHERE f.rel=?",
            (view.vault_rel(entities.find_by_id(view, "result", "RES-PLAN-900A")),),
        ).fetchone()
        assert result.body() == stored["body"]

        analysis = load_document(view, "analysis", "Toy guide")
        assert isinstance(analysis, AnalysisDoc)
        assert "Guide body paragraph." in analysis.body()
        assert analysis.body_sha256() == _sha(analysis.body())


def test_plan_body_selector_split_uses_index_body(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        note = entities.find_plan(view, "PLAN-900A")
        view.context.entry.layout = "split"

        class _Conn:
            def execute(self, sql, params):
                assert params == (view.vault_rel(note),)
                return SimpleNamespace(fetchone=lambda: {"body": "INDEX BODY"})

        plan = PlanDoc(view, "PLAN-900A", note=note)
        plan.view = SimpleNamespace(
            context=view.context,
            conn=_Conn(),
            vault_rel=view.vault_rel,
            project_id=view.project_id,
        )
        assert plan.body() == "INDEX BODY"

        class _EmptyConn:
            def execute(self, sql, params):
                return SimpleNamespace(fetchone=lambda: None)

        plan.view = SimpleNamespace(
            context=view.context,
            conn=_EmptyConn(),
            vault_rel=view.vault_rel,
            project_id=view.project_id,
        )
        assert plan.body() == note.body


def test_load_document_not_found_and_ambiguous_kinds(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        with pytest.raises(ResearchError):
            load_document(view, "plan", "PLAN-NOPE")
        with pytest.raises(ResearchError):
            load_document(view, "analysis", "PLAN-900A--demo")
        with pytest.raises(ResearchError):
            load_document(view, "bogus-kind", "x")


def test_overview_payload_unregistered_shape(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        doc = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.memory() as store:
            payload = doc.annotation_payload(store)
        # Exact T5 field names.
        for key in (
            "kind",
            "docId",
            "registered",
            "scope",
            "addressPrefix",
            "sha256",
            "versionSeq",
            "matchedVersionSeq",
            "latestRecordedSha",
            "currentRecorded",
            "versions",
            "annotations",
            "carriedOpen",
            "activeDraftBatch",
            "batches",
            "batchActions",
            "topic_docs",
            "capabilities",
            "project_id",
        ):
            assert key in payload, key
        assert payload["kind"] == "plan"
        assert payload["docId"] is None
        assert payload["registered"] is False
        assert payload["sha256"] == doc.body_sha256()
        assert payload["versionSeq"] is None
        assert payload["matchedVersionSeq"] is None
        assert payload["latestRecordedSha"] is None
        assert payload["currentRecorded"] is False
        assert payload["annotations"] == []
        assert payload["carriedOpen"] == []
        assert payload["capabilities"] == {
            "annotate": True,
            "batches": False,
            "decide": False,
            "recordVersion": True,
            "readonlyReason": None,
        }
        assert doc.capabilities() == payload["capabilities"]


def test_create_annotation_published_doc_scope_local_numbers(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        evidence = load_document(view, "evidence", "EV--PLAN-900A 演示")
        with AnnotationStore.memory() as store, store.transaction():
            first = plan.create_annotation(
                store,
                body="first note",
                anchor={"exact": "问题"},
                expected_sha256=plan.body_sha256(),
            )
            second = evidence.create_annotation(
                store,
                body="second note",
                anchor={"exact": "终点表"},
                expected_sha256=evidence.body_sha256(),
            )
            plan_payload = plan.annotation_payload(store)
            ev_payload = evidence.annotation_payload(store)
        assert first["visibility"] == "published"
        assert first["status"] == "open"
        assert first["topic_id"] is None
        assert first["local_no"] == 1 and second["local_no"] == 1
        assert first["doc_id"] != second["doc_id"]
        assert first["id"] != second["id"]

        plan_row = plan_payload["annotations"][0]
        ev_row = ev_payload["annotations"][0]
        # T5 row contract: id stays internal; address/label/localNo/legacyId added.
        for row, doc in ((plan_row, plan_payload), (ev_row, ev_payload)):
            assert row["id"] == row["legacyId"]
            assert row["localNo"] == 1
            assert row["address"] == f"{doc['docId']}/ANN-1"
            assert row["label"] == "ANN-1"
            assert row["scope"] == {"kind": "doc", "id": doc["docId"]}
            assert row["visibility"] == "published"
        assert plan_payload["scope"] == {"kind": "doc", "id": plan_payload["docId"]}
        assert plan_payload["currentRecorded"] is True
        assert plan_payload["versionSeq"] == 1
        assert plan_payload["matchedVersionSeq"] == 1
        assert plan_payload["registered"] is True
        # anchor.source was filled before insert.
        assert plan_row["anchor"]["source"]


def test_overview_file_key_resolves_in_doctor(tmp_path):
    """F2: a vault plan registered via create_annotation resolves by
    storage_paths.file_key, so doctor reports no DOC_DETACHED while the
    note lives and reports it once the note is renamed away."""
    from expnote.research import doctor
    from expnote.research.storage_paths import file_key as storage_file_key

    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.open(view.project_id) as store:
            with store.transaction():
                ann = plan.create_annotation(
                    store,
                    body="doctor note",
                    anchor={"exact": "人写正文"},
                    expected_sha256=plan.body_sha256(),
                )
                row = store.get("discussion_docs", ann["doc_id"])
            assert row["file_key"] == storage_file_key(
                view.context.resolved, plan.note.path
            )
            assert doctor.detached_overview_docs(view.context) == []
            # Reloading by DOC id resolves the same registration.
            doc = load_document(view, "plan", ann["doc_id"], store=store)
            assert doc.annotation_payload(store)["docId"] == ann["doc_id"]
        plan.note.path.rename(plan.note.path.with_name("moved-away.md"))
        detached = doctor.detached_overview_docs(view.context)
        assert [d["docId"] for d in detached] == [ann["doc_id"]]
        assert detached[0]["annotations"] == [f"{ann['doc_id']}/ANN-1"]


def test_create_annotation_sha_conflict(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.memory() as store, store.transaction():
            with pytest.raises(ResearchError) as caught:
                plan.create_annotation(
                    store,
                    body="note",
                    anchor={"exact": "x"},
                    expected_sha256="0" * 64,
                )
        assert caught.value.code == "CONFLICT"


def test_record_version_idempotent_and_historical_payload(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.memory() as store, store.transaction():
            first = plan.record_version(store, expected_sha256=plan.body_sha256())
            again = plan.record_version(store, expected_sha256=plan.body_sha256())
            assert first["created"] is True
            assert again == {**first, "created": False}
            historical = plan.annotation_payload(store, version=1)
        assert historical["versionSeq"] == 1
        assert historical["matchedVersionSeq"] == 1
        assert historical["sha256"] == plan.body_sha256()
        assert historical["currentRecorded"] is True
        with AnnotationStore.memory() as store, store.transaction():
            with pytest.raises(ResearchError):
                plan.record_version(store, expected_sha256="0" * 64)


def test_methodology_doc_surface(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        with AnnotationStore.memory() as store:
            doc = load_document(view, "methodology", "DOC-0001")
            assert isinstance(doc, MethodologyDoc)
            assert doc.capabilities() == {
                "annotate": True,
                "batches": True,
                "decide": True,
                "recordVersion": False,
                "readonlyReason": None,
            }
            with pytest.raises(ResearchError):
                doc.create_annotation(
                    store,
                    body="nope",
                    anchor={},
                    expected_sha256="0" * 64,
                )


def test_view_for_project_helper(tmp_path):
    from readkit import register

    root, proj = _world(tmp_path)
    register(root, proj)
    with view_for_project("mockid") as view:
        assert view.project_id == "mockid"
        doc = load_document(view, "evidence", "EV--PLAN-900A 演示")
        assert doc.body()

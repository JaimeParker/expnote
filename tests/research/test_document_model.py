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


def test_plan_kind_resolves_exec_plans(tmp_path):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        note = entities.find_by_id(view, "exec-plan", "PLAN-900A-S1")
        doc = load_document(view, "plan", "PLAN-900A-S1")
        assert isinstance(doc, PlanDoc) and doc.note is note
        assert doc.capabilities()["editLock"] == "carrier_not_sqlite"
        # A plan id still names the plan, and an unknown id is a missing plan.
        assert load_document(view, "plan", "PLAN-900A").note.type == "plan"
        with pytest.raises(ResearchError) as missing:
            load_document(view, "plan", "PLAN-NOPE-S1")
        assert missing.value.code == "NOT_FOUND"
        assert "no plan with id" in missing.value.message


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
        # A vault file is annotated here but not edited here (its carrier is
        # a file): the lock names why.
        assert payload["capabilities"] == {
            "annotate": True,
            "edit": False,
            "editLock": "carrier_not_sqlite",
            "editSource": "lock",
            "readonlyReason": None,
            "configError": None,
        }
        assert doc.capabilities() == payload["capabilities"]


@pytest.mark.parametrize(
    ("stored", "changed"),
    [
        (
            '{"plan": {"annotate": false}}',
            {"readonlyReason": "annotations switched off"},
        ),
        (
            "not json",
            {"edit": False, "editLock": "config_invalid", "editSource": "invalid"},
        ),
    ],
)  # fmt: skip
def test_overview_capabilities_follow_the_project_layer(tmp_path, stored, changed):
    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        doc = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.memory() as store:
            store.meta_set("document_capabilities", stored)
            got = doc.annotation_payload(store)["capabilities"]
    config_error = got["configError"]
    assert (config_error is None) == (stored != "not json")
    assert got == {
        "annotate": False,
        "edit": False,
        "editLock": "carrier_not_sqlite",
        "editSource": "lock",
        "readonlyReason": config_error,
        "configError": config_error,
        **changed,
    }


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
                "edit": False,
                "editLock": "unsupported_kind",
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


# ---- write_body on a Methodology document ----------------------------------------


def _method_store():
    import hashlib

    from expnote.research.annotation_store import AnnotationStore

    def sha(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()

    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("20260101_alpha", title="Alpha placeholder")
        for number, slug in ((1, "main"), (2, "child")):
            store.create_doc(
                f"DOC-000{number}",
                round_id="20260101_alpha",
                doc_kind="document",
                slug=slug,
                title=slug.title(),
                file_key=f"20260101_alpha/{slug}.md",
                sha256=sha(slug.encode()),
                disk_sha256="d" * 64 if number == 1 else "",
            )
    return store, sha


def test_write_body_on_a_methodology_doc_keeps_its_version_invariants():
    from expnote.research import doc_supplements as ds
    from expnote.research.document_model import BaseDoc
    from expnote.research.errors import ResearchError

    class Doc(BaseDoc):
        def registered_doc(self, store):
            return dict(store.get("discussion_docs", self.ident))

    store, sha = _method_store()
    doc = Doc(None, "DOC-0001")
    with store:
        with store.transaction():
            ds.bind(
                store,
                "DOC-0001",
                1,
                [{"slot": "S01", "docId": "DOC-0002", "versionSeq": 1, "owned": False}],
            )
        before = store.get("discussion_docs", "DOC-0001")
        with store.transaction():
            done = doc.write_body(
                store, "second text\n", expected_sha256=before["current_sha256"],
                actor="cli", source="publish", change_note="edit",
            )  # fmt: skip
        after = store.get("discussion_docs", "DOC-0001")
        assert done["versionSeq"] == after["current_version_seq"] == 2
        assert after["current_sha256"] == sha(b"second text\n") == done["sha256"]
        # `disk_sha256` is what was last exported: a write never moves it.
        assert after["disk_sha256"] == before["disk_sha256"] == "d" * 64
        # The new version inherits the supplement pins of the one before.
        assert ds.list_for(store, "DOC-0001", 2) == ds.list_for(store, "DOC-0001", 1)
        assert [e["slot"] for e in ds.list_for(store, "DOC-0001", 2)] == ["S01"]
        row = store.conn.execute(
            "SELECT source, change_note FROM doc_versions "
            "WHERE doc_id='DOC-0001' AND version_seq=2"
        ).fetchone()
        assert tuple(row) == ("publish", "edit")
        assert store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (after["current_sha256"],)
        ).fetchone()[0] == b"second text\n"  # fmt: skip
        # Same text again is a no-op, not a new version.
        with store.transaction():
            same = doc.write_body(
                store, "second text\n", expected_sha256=after["current_sha256"],
                actor="cli", source="publish",
            )  # fmt: skip
        assert same["versionSeq"] == 2
        # A stale hash is the store-level CONFLICT (the write layer's own commands
        # report CAS_MISMATCH for the same condition, both exit 5).
        with pytest.raises(ResearchError) as caught, store.transaction():
            doc.write_body(
                store, "third\n", expected_sha256=before["current_sha256"],
                actor="cli", source="publish",
            )  # fmt: skip
        assert caught.value.code == "CONFLICT" and caught.value.exit_code == 5


def test_methodology_write_body_compares_against_the_live_row_not_its_cache():
    """The real `MethodologyDoc` caches the row it first read. A write must be
    judged by the live row of the caller's transaction: a stale hash is a
    CONFLICT even when the body is the cached one (no stale "version 1" success),
    and repeating a write with the up-to-date hash changes nothing."""
    store, sha = _method_store()
    original = "main"  # the text whose hash `create_doc` registered as version 1
    head0 = sha(original.encode())
    with store:
        first = MethodologyDoc.resolve(None, "DOC-0001", store=store)
        stale = MethodologyDoc.resolve(None, "DOC-0001", store=store)
        assert first.registered_doc(store)["current_sha256"] == head0
        assert stale.registered_doc(store)["current_version_seq"] == 1

        def versions() -> int:
            return store.conn.execute(
                "SELECT COUNT(*) FROM doc_versions WHERE doc_id='DOC-0001'"
            ).fetchone()[0]

        def write(doc, text, expected):
            with store.transaction():
                return doc.write_body(
                    store, text, expected_sha256=expected, actor="cli",
                    source="publish",
                )  # fmt: skip

        count = versions()
        done = write(first, "second\n", head0)
        assert done["versionSeq"] == 2 and versions() == count + 1
        # Repeating the write with the UP-TO-DATE hash is idempotent: still v2.
        again = write(first, "second\n", done["sha256"])
        assert again == done and versions() == count + 1
        assert store.get("discussion_docs", "DOC-0001")["current_version_seq"] == 2
        # `stale` still caches version 1. Its (unchanged) body and stale hash are
        # exactly the cached head: a cache-based no-op would report version 1.
        assert stale.registered_doc(store)["current_sha256"] == head0
        with pytest.raises(ResearchError) as caught:
            write(stale, original, head0)
        assert caught.value.code == "CONFLICT" and caught.value.exit_code == 5
        assert caught.value.details["currentSha256"] == done["sha256"]
        assert versions() == count + 1
        # The head moves on to version 3; a write against version 2 is refused and
        # never reports version 2 (or 1) as its own result.
        third = write(first, "third\n", done["sha256"])
        assert third["versionSeq"] == 3
        with pytest.raises(ResearchError) as caught:
            write(stale, "second\n", done["sha256"])
        assert caught.value.code == "CONFLICT"
        assert store.get("discussion_docs", "DOC-0001")["current_version_seq"] == 3
        assert versions() == count + 2
        # A current hash with new text still lands as the next version.
        fourth = write(stale, "fourth\n", third["sha256"])
        assert fourth["versionSeq"] == 4 and versions() == count + 3


def test_overview_payload_carries_its_document_activity(tmp_path):
    """The Overview payload builds its own `annotationActivity`, as the Runs
    payload does, so every caller (the page GET, the edit response) gets it."""
    from expnote.research import annotation_activity

    root, proj = _world(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.memory() as store:
            assert plan.annotation_payload(store)["annotationActivity"] == (
                annotation_activity.empty_activity()
            )
            with store.transaction():
                ann = plan.create_annotation(
                    store,
                    body="a note",
                    anchor={"exact": "问题"},
                    expected_sha256=plan.body_sha256(),
                )
            payload = plan.annotation_payload(store)
            assert payload["annotationActivity"] == (
                annotation_activity.document_activity(store, doc_id=ann["doc_id"])
            )

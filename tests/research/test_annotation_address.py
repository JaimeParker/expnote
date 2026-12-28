"""Address grammar and precedence (annotation_address, Track T1)."""

from __future__ import annotations

import hashlib

import pytest

from expnote.research import annotation_address as aa
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError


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
            sha256="abc",
            report_seq=1,
        )
        store.create_doc(
            "DOC-0002",
            round_id="round",
            doc_kind="document",
            slug="other",
            title="Other",
            file_key="discussions/round/02_other.md",
            sha256="def",
            report_seq=2,
        )
    return store


def add(store, doc_id, sha, body):
    with store.transaction():
        return store.add_annotation(
            doc_id, expected_version=sha, body=body, anchor={"exact": body}
        )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("DOC-0042/ANN-1", ("doc", "DOC-0042", 1, None)),
        ("DOC-42/ANN-1", ("doc", "DOC-0042", 1, None)),
        ("doc-0042/ann-1", ("doc", "DOC-0042", 1, None)),
        ("topic:abc_def/ANN-3", ("topic", "abc_def", 3, None)),
        ("Topic:AbC/ANN-3", ("topic", "AbC", 3, None)),
        ("ANN-1", (None, None, 1, None)),
        ("ANN-0171", (None, None, None, "ANN-0171")),
        ("ANN-0001", (None, None, None, "ANN-0001")),
        ("  DOC-0042/ANN-1  ", ("doc", "DOC-0042", 1, None)),
        ("PLAN-002C/ANN-1", ("doc", "PLAN-002C", 1, None)),
    ],
)
def test_parse_address_table(text, expected):
    parsed = aa.parse_address(text)
    assert (parsed.scope_kind, parsed.scope_id, parsed.local_no, parsed.legacy_id) == (
        expected
    )
    assert parsed.raw == text.strip()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "ANN-0",
        "ANN-01",
        "ANN-007",
        "DOC-/ANN-1",
        "DOC-0000/ANN-1",
        "ANN--1",
        "hello",
    ],
)
def test_parse_address_rejects_bad_spellings(text):
    with pytest.raises(ResearchError) as error:
        aa.parse_address(text)
    assert error.value.exit_code == 2
    if text.strip():
        assert error.value.code == "USAGE_BAD_OPTION"
    else:
        assert error.value.code == "USAGE_EMPTY_TEXT"


def test_render_scope_and_label():
    assert aa.render_address("doc", "DOC-0042", 1) == "DOC-0042/ANN-1"
    assert aa.render_address("topic", "tid", 3) == "topic:tid/ANN-3"
    assert aa.scope_for_doc("DOC-42") == aa.Scope("doc", "DOC-0042")
    assert aa.scope_for_topic("tid") == aa.Scope("topic", "tid")
    row = {"scope_kind": "doc", "scope_id": "DOC-0042", "local_no": 1, "id": "ANN-0171"}
    assert aa.scope_of(row) == aa.Scope("doc", "DOC-0042")
    assert aa.label_for(row, context_scope=aa.scope_for_doc("DOC-0042")) == "ANN-1"
    assert aa.label_for(row, context_scope=None) == "DOC-0042/ANN-1"
    assert (
        aa.label_for(row, context_scope=aa.scope_for_doc("DOC-0001"))
        == "DOC-0042/ANN-1"
    )


def test_resolve_precedence_and_legacy():
    with seeded() as store:
        a1 = add(store, "DOC-0001", "abc", "first")
        a2 = add(store, "DOC-0001", "abc", "second")
        b1 = add(store, "DOC-0002", "def", "other first")
        assert (a1["local_no"], a2["local_no"], b1["local_no"]) == (1, 2, 1)
        # Explicit scope wins over any legacy/context reading.
        assert aa.resolve_annotation(store, "DOC-0002/ANN-1")["id"] == b1["id"]
        assert aa.resolve_annotation(store, "DOC-0001/ANN-2")["id"] == a2["id"]
        # Legacy internal id resolves exactly (D1).
        assert aa.resolve_annotation(store, a1["id"])["id"] == a1["id"]
        assert aa.resolve_annotation(store, "ANN-0001")["id"] == a1["id"]
        # Bare short form needs and uses the context scope.
        got = aa.resolve_annotation(
            store, "ANN-1", scope=aa.scope_for_doc("DOC-0002")
        )
        assert got["id"] == b1["id"]
        # The same bare form without a context is refused, with candidates.
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "ANN-1")
        assert error.value.code == "ADDRESS_NEEDS_SCOPE"
        assert error.value.exit_code == 3
        candidates = error.value.details["candidates"]
        assert "DOC-0001/ANN-1" in candidates and "DOC-0002/ANN-1" in candidates
        # A missing explicit address suggests the nearest local numbers.
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "DOC-0001/ANN-9")
        assert error.value.code == "ADDRESS_NOT_FOUND"
        assert error.value.exit_code == 3
        assert error.value.details["suggestions"]


def test_resolve_published_refuses_a_draft():
    with seeded() as store:
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version="abc", author_id="user"
            )
            draft = store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body="draft",
                anchor={},
                batch_id=batch["batch_id"],
            )
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, draft["id"], published=True)
        assert error.value.code == "ADDRESS_NOT_FOUND"
        assert aa.resolve_annotation(store, draft["id"])["id"] == draft["id"]


def _overview(
    store, *, note_uid="PLAN-002C", file_key="plans/PLAN-002C--x.md", kind="plan"
):
    text = "Plan body\n"
    sha = hashlib.sha256(text.encode()).hexdigest()
    with store.transaction():
        doc = store.ensure_doc(
            kind,
            file_key=file_key,
            title="Plan",
            slug="plan-x",
            note_uid=note_uid,
        )
        version = store.ensure_version(doc, sha256=sha, text=text)
        assert version["created"] is True
        doc = store.get("discussion_docs", doc["doc_id"])
        ids = store.reserve_annotation("doc", doc["doc_id"])
        row = {
            **ids,
            "doc_id": doc["doc_id"],
            "version_seq": version["versionSeq"],
            "version_sha256": sha,
            "topic_id": None,
            "target": "doc",
            "kind": "comment",
            "visibility": "published",
            "status": "open",
            "anchor_json": "{}",
            "body": "overview remark",
            "author_type": "user",
            "author_id": "user",
            "created_at": "2026-01-01T00:00:00",
            "updated_at": "2026-01-01T00:00:00",
            "published_at": "2026-01-01T00:00:00",
        }
        store.insert("annotations", row)
    return doc, row


def test_note_uid_alias_and_doc_ref_resolution():
    with seeded() as store:
        doc, row = _overview(store)
        assert aa.resolve_annotation(store, "PLAN-002C/ANN-1")["id"] == row["id"]
        assert aa.resolve_annotation(store, f"{doc['doc_id']}/ANN-1")["id"] == row["id"]
        assert aa.resolve_doc_ref(store, "PLAN-002C")["doc_id"] == doc["doc_id"]
        assert aa.resolve_doc_ref(store, doc["doc_id"])["doc_id"] == doc["doc_id"]
        got = aa.resolve_doc_ref(store, "plans/PLAN-002C--x.md")
        assert got["doc_id"] == doc["doc_id"]
        assert aa.resolve_doc_ref(store, "PLAN-002C--x.md")["doc_id"] == doc["doc_id"]
        with pytest.raises(ResearchError) as error:
            aa.resolve_doc_ref(store, "DOC-9999")
        assert error.value.code == "ADDRESS_NOT_FOUND"
        assert error.value.exit_code == 3


def test_note_uid_alias_is_ambiguous_when_shared():
    with seeded() as store:
        # No document is stored under the note_uid itself (a plan page would be).
        _overview(store, kind="analysis")
        # A second live doc carrying the same note_uid (an archived copy):
        # registration cannot tell it from a rename, so build it directly.
        with store.transaction():
            other = store.ensure_doc(
                "analysis",
                file_key="plans/other/PLAN-002C--y.md",
                title="Plan copy",
                slug="plan-y",
            )
            store.conn.execute(
                "UPDATE discussion_docs SET note_uid='PLAN-002C' WHERE doc_id=?",
                (other["doc_id"],),
            )
        with pytest.raises(ResearchError) as error:
            aa.resolve_doc_ref(store, "PLAN-002C")
        assert error.value.code == "AMBIGUOUS"
        assert error.value.exit_code == 5
        assert len(error.value.details["candidates"]) == 2
        with pytest.raises(ResearchError) as error:
            aa.resolve_annotation(store, "PLAN-002C/ANN-1")
        assert error.value.code == "AMBIGUOUS"


def test_insert_without_scopefields_reserves_inside_the_store():
    """Old writers pass rows with no scope fields; store.insert fills them."""
    with seeded() as store:
        with store.transaction():
            row = {
                "number": 900,
                "id": "ANN-0900",
                "doc_id": "DOC-0001",
                "version_seq": 1,
                "version_sha256": "abc",
                "topic_id": "round",
                "kind": "comment",
                "visibility": "published",
                "status": "open",
                "anchor_json": "{}",
                "body": "legacy writer row",
                "author_type": "user",
                "author_id": "user",
                "created_at": "2026-01-01T00:00:00",
                "updated_at": "2026-01-01T00:00:00",
            }
            store.insert("annotations", row)
        assert row["scope_kind"] == "doc"
        assert row["scope_id"] == "DOC-0001"
        assert row["local_no"] == 1
        stored = store.get("annotations", "ANN-0900")
        assert stored["local_no"] == 1

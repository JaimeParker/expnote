"""Doc supplements (schema v19): a document version's attached documents.

`doc_supplements` binds one version of a main document to fixed versions of
child documents in stable slots (`S01`, `S02`, ...). The link lives in the
annotations store beside the documents it names, never in a legacy table:
`methodology_export._record_tables()` carries it in `records.jsonl`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from expnote.research import annotation_store as st
from expnote.research import doc_supplements as ds
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError
from expnote.research.methodology_export import (
    RESTORE_ORDER,
    _record_tables,
    parse_records,
)

ALPHA = "20260101_alpha"
BETA = "20260102_beta"


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def item(slot, doc_id, version=1, owned=False):
    return {"slot": slot, "docId": doc_id, "versionSeq": version, "owned": owned}


@pytest.fixture
def store():
    with AnnotationStore.memory() as s:
        main_sha = sha(b"main placeholder v1")
        with s.transaction():
            s.create_round(ALPHA, title="Alpha placeholder")
            s.create_round(BETA, title="Beta placeholder")
            s.create_doc(
                "DOC-0001",
                round_id=ALPHA,
                doc_kind="document",
                slug="main",
                title="Main placeholder",
                file_key=f"{ALPHA}/main.md",
                sha256=main_sha,
            )
            s.create_doc(
                "DOC-0002",
                round_id=ALPHA,
                doc_kind="document",
                slug="child",
                title="Child placeholder",
                file_key=f"{ALPHA}/child.md",
                sha256=sha(b"child placeholder"),
            )
            s.create_doc(
                "DOC-0003",
                round_id=BETA,
                doc_kind="document",
                slug="cross",
                title="Cross placeholder",
                file_key=f"{BETA}/cross.md",
                sha256=sha(b"cross placeholder"),
            )
            s.create_doc(
                "DOC-0004",
                round_id=ALPHA,
                doc_kind="document",
                slug="other",
                title="Other placeholder",
                file_key=f"{ALPHA}/other.md",
                sha256=sha(b"other placeholder"),
            )
            # The main document has a second version bind can target whole.
            s.add_version(
                "DOC-0001", expected_version=main_sha, sha256=sha(b"main v2")
            )
        yield s


def rows(store):
    return store.conn.execute("SELECT count(*) FROM doc_supplements").fetchone()[0]


# ------------------------------------------------------------ schema


def test_schema_shape_and_backup_carriage(store):
    info = store.conn.execute("PRAGMA table_info(doc_supplements)").fetchall()
    assert [r[1] for r in info] == [
        "parent_doc_id",
        "parent_version_seq",
        "slot_no",
        "child_doc_id",
        "child_version_seq",
        "owned",
    ]
    assert [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]] == [
        "parent_doc_id",
        "parent_version_seq",
        "slot_no",
    ]
    # Not a legacy table: records.jsonl (through _record_tables) carries it,
    # and so does a restore; the archive export never names it.
    assert "doc_supplements" not in st.TABLES
    assert "doc_supplements" in _record_tables()
    assert "doc_supplements" in RESTORE_ORDER


def test_records_jsonl_round_trips_supplement_rows(store):
    ds.bind(
        store,
        "DOC-0001",
        2,
        [item("S01", "DOC-0002"), item("S02", "DOC-0003", owned=True)],
    )
    raw = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM doc_supplements "
            "ORDER BY parent_doc_id, parent_version_seq, slot_no"
        )
    ]
    data = "".join(
        json.dumps({"table": "doc_supplements", **r}) + "\n" for r in raw
    ).encode()
    assert parse_records(data)["doc_supplements"] == raw


# ------------------------------------------------------------ bind and read


def test_bind_a_whole_new_version_and_read_it_back(store):
    cross_seq = store.conn.execute(
        "SELECT seq FROM discussion_docs WHERE doc_id='DOC-0003'"
    ).fetchone()[0]
    with store.transaction():
        bound = ds.bind(
            store,
            "DOC-0001",
            2,
            [item("S01", "DOC-0002"), item("S02", "DOC-0003", owned=True)],
        )
    expected = [
        {
            "slot": "S01",
            "address": "DOC-0001/S01",
            "docId": "DOC-0002",
            "versionSeq": 1,
            "title": "Child placeholder",
            "owned": False,
        },
        {
            "slot": "S02",
            "address": "DOC-0001/S02",
            "docId": "DOC-0003",
            "versionSeq": 1,
            "title": "Cross placeholder",
            "owned": True,
        },
    ]
    assert bound == expected
    assert ds.list_for(store, "DOC-0001", 2) == expected
    # The earlier version carries nothing, and the cross-topic child's own
    # document number is untouched by being attached.
    assert ds.list_for(store, "DOC-0001", 1) == []
    assert (
        store.conn.execute(
            "SELECT seq FROM discussion_docs WHERE doc_id='DOC-0003'"
        ).fetchone()[0]
        == cross_seq
    )
    assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_bind_standalone(store):
    # Outside a caller transaction, bind commits its whole list atomically.
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    assert [e["docId"] for e in ds.list_for(store, "DOC-0001", 1)] == ["DOC-0002"]


def test_parents_for_owned_and_resolve(store):
    ds.bind(
        store,
        "DOC-0001",
        2,
        [item("S01", "DOC-0002"), item("S02", "DOC-0003", owned=True)],
    )
    assert ds.parents_for(store, "DOC-0002", 1) == [
        {
            "slot": "S01",
            "address": "DOC-0001/S01",
            "docId": "DOC-0001",
            "versionSeq": 2,
            "title": "Main placeholder",
            "owned": False,
        }
    ]
    assert ds.parents_for(store, "DOC-0003", 1) == [
        {
            "slot": "S02",
            "address": "DOC-0001/S02",
            "docId": "DOC-0001",
            "versionSeq": 2,
            "title": "Main placeholder",
            "owned": True,
        }
    ]
    assert ds.parents_for(store, "DOC-0002", 2) == []
    assert ds.owned_ids(store) == {"DOC-0003"}
    # Without a parent version, the parent's current version resolves.
    assert ds.resolve(store, "DOC-0001/S01") == ("DOC-0002", 1)
    assert ds.resolve(store, "DOC-1/S01") == ("DOC-0002", 1)
    assert ds.resolve(store, "DOC-0001/S02", parent_version=2) == ("DOC-0003", 1)
    with pytest.raises(ResearchError):
        ds.resolve(store, "DOC-0001/S01", parent_version=1)
    with pytest.raises(ResearchError):
        ds.resolve(store, "DOC-0001/S09")
    with pytest.raises(ResearchError):
        ds.resolve(store, "DOC-9999/S01")
    with pytest.raises(ResearchError):
        ds.resolve(store, "not-an-address")


def test_next_slot_never_recycles_a_historical_slot(store):
    assert ds.next_slot(store, "DOC-0001") == "S01"
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    assert ds.next_slot(store, "DOC-0001") == "S02"
    ds.bind(
        store,
        "DOC-0001",
        2,
        [item("S01", "DOC-0002"), item("S03", "DOC-0003")],
    )
    # S02 was never used by v2, but it is below the historical maximum.
    assert ds.next_slot(store, "DOC-0001") == "S04"
    assert ds.next_slot(store, "DOC-0002") == "S01"


def test_historical_version_appends_only_to_empty_slots(store):
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    # A complete list that preserves the old slot and fills an empty one.
    ds.bind(
        store,
        "DOC-0001",
        1,
        [item("S01", "DOC-0002"), item("S02", "DOC-0003", owned=True)],
    )
    assert [e["slot"] for e in ds.list_for(store, "DOC-0001", 1)] == ["S01", "S02"]
    # An append naming only the empty slot changes no old association.
    ds.bind(store, "DOC-0001", 1, [item("S03", "DOC-0004")])
    assert [e["docId"] for e in ds.list_for(store, "DOC-0001", 1)] == [
        "DOC-0002",
        "DOC-0003",
        "DOC-0004",
    ]
    before = rows(store)
    for items in (
        [item("S01", "DOC-0003")],  # rewrites a bound slot
        [item("S01", "DOC-0002", owned=True)],  # flips a bound owned flag
        [],  # a complete empty list would erase bound slots
    ):
        with pytest.raises(ResearchError):
            ds.bind(store, "DOC-0001", 1, items)
        assert rows(store) == before


def test_int_slots_normalize_to_s_labels(store):
    ds.bind(store, "DOC-0001", 1, [item(1, "DOC-0002"), item("s2", "DOC-0003")])
    assert [e["slot"] for e in ds.list_for(store, "DOC-0001", 1)] == ["S01", "S02"]
    assert ds.resolve(store, "DOC-0001/S2", parent_version=1) == ("DOC-0003", 1)


# ------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "items",
    [
        [item("S00", "DOC-0002")],
        [item("X01", "DOC-0002")],
        [item(0, "DOC-0002")],
        [item("S01", "DOC-0002"), item("S01", "DOC-0003")],  # duplicate slot
        [item("S01", "DOC-0002"), item("S02", "DOC-0002")],  # duplicate target
        [item("S01", "DOC-0001")],  # self-reference
        [item("S01", "DOC-9999")],  # unknown child document
        [item("S01", "DOC-0002", version=99)],  # unknown child version
        [{"slot": "S01", "versionSeq": 1, "owned": False}],  # no docId
        [{"slot": "S01", "docId": "DOC-0002", "owned": False}],  # no versionSeq
    ],
)
def test_bind_refuses_invalid_lists_atomically(store, items):
    with pytest.raises(ResearchError):
        ds.bind(store, "DOC-0001", 1, items)
    assert rows(store) == 0


def test_bind_refuses_unknown_parent_documents_and_versions(store):
    for parent_id, parent_version in (("DOC-9999", 1), ("DOC-0001", 99)):
        with pytest.raises(ResearchError):
            ds.bind(store, parent_id, parent_version, [item("S01", "DOC-0002")])
    assert rows(store) == 0


def test_bind_refuses_cycles(store):
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    ds.bind(store, "DOC-0002", 1, [item("S01", "DOC-0004")])
    with pytest.raises(ResearchError):
        ds.bind(store, "DOC-0004", 1, [item("S01", "DOC-0001")])
    with pytest.raises(ResearchError):
        ds.bind(store, "DOC-0002", 1, [item("S02", "DOC-0001")])
    assert rows(store) == 2


def test_the_database_itself_refuses_a_duplicate_target(store):
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "INSERT INTO doc_supplements VALUES('DOC-0001', 1, 2, 'DOC-0002', 1, 0)"
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "INSERT INTO doc_supplements VALUES('DOC-0001', 1, 3, 'DOC-0001', 1, 0)"
        )


# ------------------------------------------------------------ old stores


def test_a_store_without_the_table_reads_empty(store):
    store.conn.execute("DROP TABLE doc_supplements")
    assert ds.list_for(store, "DOC-0001", 1) == []
    assert ds.parents_for(store, "DOC-0002", 1) == []
    assert ds.owned_ids(store) == set()
    assert ds.next_slot(store, "DOC-0001") == "S01"
    with pytest.raises(ResearchError):
        ds.resolve(store, "DOC-0001/S01")
    with pytest.raises(ResearchError):
        ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])


def test_append_rejects_target_already_in_a_different_slot(store):
    ds.bind(store, "DOC-0001", 1, [item("S01", "DOC-0002")])
    with pytest.raises(ResearchError, match="duplicate supplement target"):
        ds.bind(store, "DOC-0001", 1, [item("S02", "DOC-0002")])
    assert rows(store) == 1


def test_independent_document_revision_inherits_pinned_children(store):
    ds.bind(store, "DOC-0001", 2, [item("S01", "DOC-0002", owned=True)])
    with store.transaction():
        store.add_version(
            "DOC-0001", expected_version=sha(b"main v2"), sha256=sha(b"main v3")
        )
    assert ds.list_for(store, "DOC-0001", 3) == ds.list_for(store, "DOC-0001", 2)


def test_overview_doc_cannot_be_either_side_of_a_methodology_binding(store):
    from test_annotation_address import _overview

    plan, _ = _overview(store)
    for left, right in [(plan["doc_id"], "DOC-0001"), ("DOC-0001", plan["doc_id"])]:
        with pytest.raises(ResearchError, match="Methodology"):
            ds.bind(store, left, 1, [item("S01", right)])
    assert rows(store) == 0

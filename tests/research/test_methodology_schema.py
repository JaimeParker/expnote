"""Schema v13: the methodology record model and its migration from v12.

All content is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import closing

import pytest

from expnote.research import annotation_store as st
from expnote.research.annotation_export import (
    export_bytes,
    parse_export,
    restore_rows,
)
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.errors import ResearchError
from expnote.research.methodology_names import KIND_NAMES, KINDS

V12_STEPS = (
    st._migrate_v3_to_v4,
    st._migrate_v4_to_v5,
    st._migrate_v5_to_v6,
    st._migrate_v6_to_v7,
    st._migrate_v7_to_v8,
    st._migrate_v8_to_v9,
    st._migrate_v9_to_v10,
    st._migrate_v10_to_v11,
    st._migrate_v11_to_v12,
)
TEXTS = (
    b"# Placeholder one\n\nInvented text.\n",
    b"# Placeholder one\n\nInvented text, second version.\n",
    "# Placeholder two\n\nInvented text é.\n".encode(),
)
AT = "2026-01-01T00:00:00"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def make_v12(path, *, texts=True):
    """A v12 store with two topics, three versions, a published and a draft
    annotation, a closed round and a glossary term; revision files beside it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    store.conn.executescript(st.SCHEMA_SQL)
    store.meta_set("schema_version", "3")
    for step in V12_STEPS:
        step(store, record_event=False)
    a, b, c = (sha(t) for t in TEXTS)
    with store.transaction():
        store.create_round("20260101_alpha", title="Alpha placeholder")
        store.create_round("20260102_beta", title="Beta placeholder")
        store.create_doc(
            "DOC-0001",
            round_id="20260101_alpha",
            doc_kind="report",
            slug="alpha",
            title="Alpha report",
            file_key="20260101_alpha/reports/01_alpha.md",
            sha256=a,
            report_seq=1,
        )
        store.add_version("DOC-0001", expected_version=a, sha256=b)
        store.create_doc(
            "DOC-0002",
            round_id="20260102_beta",
            doc_kind="summary",
            slug="beta",
            title="Beta summary",
            file_key="20260102_beta/01_beta.md",
            sha256=c,
            report_seq=1,
        )
        store.add_annotation(
            "DOC-0001",
            expected_version=b,
            body="Invented remark",
            anchor={"exact": "Invented"},
        )
        batch = store.create_batch("DOC-0001", expected_version=b, author_id="user")
        store.add_annotation(
            "DOC-0001",
            expected_version=b,
            body="Invented draft",
            anchor={"exact": "text"},
            batch_id=batch["batch_id"],
        )
        store.conn.execute(
            "UPDATE discussion_rounds SET status='closed', closed_at=?, "
            "closed_by='relayed' WHERE topic_id='20260102_beta'",
            (AT,),
        )
        store.conn.execute(
            "INSERT INTO glossary_terms(id, term, term_key, definition, "
            "proposed_by, created_at, updated_at) VALUES('TERM-0001', "
            "'Placeholder', 'placeholder', 'An invented term.', 'agent', ?, ?)",
            (AT, AT),
        )
    if texts:
        revisions = path.parent / "revisions"
        revisions.mkdir(exist_ok=True)
        for raw in TEXTS:
            (revisions / f"{sha(raw)}.md").write_bytes(raw)
    return store


def tables(conn):
    return sorted(
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'"
        )
    )


def counts(conn):
    return {
        t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables(conn)
    }


def snapshot(conn, *, skip=()):
    return {
        t: sorted(map(tuple, conn.execute(f"SELECT * FROM {t}")), key=repr)
        for t in tables(conn)
        if t not in skip
    }


def columns(conn, table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


@pytest.fixture(autouse=True)
def no_notices_left():
    """Notices are module state: none leaks into a later test's output."""
    yield
    st.drain_migration_notices()


@pytest.fixture
def v12(tmp_path):
    store = make_v12(tmp_path / "annotations.sqlite")
    yield store
    store.conn.close()


@pytest.fixture
def v13(v12):
    st._migrate_v12_to_v13(v12)
    return v12


def add_record(conn, rec_id, kind, archive_of=None):
    conn.execute(
        "INSERT INTO records(rec_id, kind, archive_of, title, created_at, "
        "created_by) VALUES(?,?,?,?,?,'agent:test')",
        (rec_id, kind, archive_of, f"Invented {kind}", AT),
    )


def add_decision(conn, rec_id, labels=("a", "b")):
    add_record(conn, rec_id, "decision")
    conn.execute(
        "INSERT INTO method_decisions(rec_id, title, question) "
        "VALUES(?, 'Invented title', 'Invented question?')",
        (rec_id,),
    )
    return [
        conn.execute(
            "INSERT INTO decision_options(rec_id, label, text, added_at) "
            "VALUES(?,?,?,?)",
            (rec_id, label, f"Invented option {label}", AT),
        ).lastrowid
        for label in labels
    ]


def add_words(conn):
    return conn.execute(
        "INSERT INTO user_words(kind, quote, relayed_by, recorded_at) "
        "VALUES('quote', 'Invented words.', 'agent:test', ?)",
        (AT,),
    ).lastrowid


# ------------------------------------------------------------ migration


def test_v12_fixture_migrates_with_row_counts(v12):
    conn = v12.conn
    old_tables = tables(conn)
    old_columns = {t: columns(conn, t) for t in old_tables}
    before = counts(conn)
    old_rows = {
        t: list(map(tuple, conn.execute(f"SELECT {','.join(old_columns[t])} FROM {t}")))
        for t in old_tables
    }
    st._migrate_v12_to_v13(v12)
    assert v12.meta_get("schema_version") == "13"
    after = counts(conn)
    for table in old_tables:
        expected = before[table] + (table == "annotation_events")
        assert after[table] == expected, table
        rows = list(
            map(
                tuple,
                conn.execute(f"SELECT {','.join(old_columns[table])} FROM {table}"),
            )
        )
        if table == "meta":
            rows = [r for r in rows if r[0] != "schema_version"]
            old_rows[table] = [r for r in old_rows[table] if r[0] != "schema_version"]
        assert rows[: len(old_rows[table])] == old_rows[table], table
    assert set(st.V13_TABLES) <= set(tables(conn))
    assert "plan_links" not in tables(conn) and "plan_exemptions" not in tables(conn)
    kinds = dict(
        conn.execute("SELECT kind, count(*) FROM records GROUP BY kind").fetchall()
    )
    assert kinds == {"topic": 2, "document": 2, "annotation": 1}
    assert {r[0] for r in conn.execute("SELECT DISTINCT created_by FROM records")} == {
        "migration"
    }
    assert (
        conn.execute("SELECT title FROM records WHERE rec_id='DOC-0001'").fetchone()[0]
        == "Alpha report"
    )
    assert after["link_rules"] == len(st.LINK_RULES) == len(set(st.LINK_RULES))
    assert [
        r[0]
        for r in conn.execute("SELECT action_key FROM batch_actions ORDER BY ordinal")
    ] == [row[0] for row in st.batch_actions()]
    assert [
        tuple(r)
        for r in conn.execute(
            f"SELECT {','.join(st.BATCH_ACTION_COLUMNS)} FROM batch_actions "
            "ORDER BY ordinal"
        )
    ] == st.batch_actions()
    assert after["doc_texts"] == 3
    for table in st.V13_TABLES:
        if table not in ("records", "link_rules", "batch_actions", "doc_texts"):
            assert after[table] == 0, table
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert st.methodology_rows(v12) == []


def test_migrating_again_changes_nothing(v13):
    conn = v13.conn
    first = snapshot(conn)
    st._migrate_v12_to_v13(v13)
    assert snapshot(conn) == first
    # Run the whole step again on the migrated store: no row, column, index or
    # trigger is added twice.
    schema = sorted(map(tuple, conn.execute("SELECT type, name FROM sqlite_master")))
    v13.meta_set("schema_version", "12")
    st._migrate_v12_to_v13(v13)
    assert snapshot(conn, skip=("annotation_events",)) == {
        t: rows for t, rows in first.items() if t != "annotation_events"
    }
    assert sorted(map(tuple, conn.execute("SELECT type, name FROM sqlite_master"))) == (
        schema
    )
    assert columns(conn, "discussion_rounds").count("close_words") == 1
    assert columns(conn, "glossary_terms").count("words_id") == 1


def test_new_columns_exist_and_old_rows_are_null(v13):
    conn = v13.conn
    assert "close_words" in columns(conn, "discussion_rounds")
    assert "words_id" in columns(conn, "glossary_terms")
    assert conn.execute("SELECT count(*) FROM discussion_rounds").fetchone()[0] == 2
    assert (
        conn.execute(
            "SELECT count(*) FROM discussion_rounds WHERE close_words IS NOT NULL"
        ).fetchone()[0]
        == 0
    )
    assert [tuple(r) for r in conn.execute("SELECT words_id FROM glossary_terms")] == [
        (None,)
    ]
    words = add_words(conn)
    conn.execute(
        "UPDATE discussion_rounds SET close_words=? WHERE topic_id='20260102_beta'",
        (words,),
    )
    conn.execute("UPDATE glossary_terms SET words_id=?", (words,))
    # The existing payloads and the JSONL backup keep their shape.
    assert all("close_words" not in r for r in v13.rows("discussion_rounds"))
    assert "words_id" not in v13.get("glossary_terms", "TERM-0001")


def test_doc_texts_are_backfilled_from_revisions(v13):
    rows = v13.conn.execute("SELECT sha256, body, size FROM doc_texts").fetchall()
    stored = {r[0]: (bytes(r[1]), r[2]) for r in rows}
    assert stored == {sha(raw): (raw, len(raw)) for raw in TEXTS}
    assert v13.meta_get("v13_missing_texts") is None


def test_missing_or_altered_text_warns_and_migration_completes(v12, tmp_path):
    revisions = tmp_path / "revisions"
    (revisions / f"{sha(TEXTS[0])}.md").unlink()
    (revisions / f"{sha(TEXTS[2])}.md").write_bytes(b"altered placeholder\n")
    st.drain_migration_notices()
    st._migrate_v12_to_v13(v12)
    assert v12.meta_get("schema_version") == "13"
    stored = [r[0] for r in v12.conn.execute("SELECT sha256 FROM doc_texts")]
    assert stored == [sha(TEXTS[1])]
    missing = {
        (m["doc_id"], m["version_seq"], m["reason"])
        for m in json.loads(v12.meta_get("v13_missing_texts"))
    }
    assert missing == {("DOC-0001", 1, "missing"), ("DOC-0002", 1, "sha-mismatch")}
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATION_INCOMPLETE"]
    assert "2 document version" in notices[0]["message"]


# ------------------------------------------------------------ constraints


def test_kind_rules(v13):
    conn = v13.conn
    for rec_id, kind in (
        ("QST-0001", "question"),
        ("RUL-0001", "ruling"),
        ("FND-0001", "finding"),
        ("PLAN-0001", "plan"),
    ):
        add_record(conn, rec_id, kind)
    with pytest.raises(sqlite3.IntegrityError, match="must be a ruling record"):
        conn.execute(
            "INSERT INTO rulings(rec_id, set_key, ordinal, title) "
            "VALUES('QST-0001', 'subject', 1, 'Invented')"
        )
    with pytest.raises(sqlite3.IntegrityError, match="must be a question record"):
        conn.execute("INSERT INTO questions(rec_id, text) VALUES('NONE-1', 'Why?')")
    with pytest.raises(sqlite3.IntegrityError, match="link kind rule violated"):
        conn.execute(
            "INSERT INTO links(src, rel, dst, created_by, created_at) "
            "VALUES('QST-0001', 'tests', 'RUL-0001', 'agent:test', ?)",
            (AT,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="link kind rule violated"):
        conn.execute(
            "INSERT INTO links(src, rel, dst, created_by, created_at) "
            "VALUES('QST-0001', 'raised-in', 'PLAN-0001', 'agent:test', ?)",
            (AT,),
        )
    conn.execute(
        "INSERT INTO links(src, rel, dst, created_by, created_at) "
        "VALUES('FND-0001', 'supports', 'QST-0001', 'agent:test', ?)",
        (AT,),
    )
    conn.execute(
        "INSERT INTO links(src, rel, dst, created_by, created_at) "
        "VALUES('QST-0001', 'raised-in', '20260101_alpha', 'agent:test', ?)",
        (AT,),
    )
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        add_record(conn, "OLD-1", "archive")  # an archive record names its table
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        add_record(conn, "X-1", "other")
    with pytest.raises(sqlite3.IntegrityError, match="cite sources"):
        conn.execute(
            "INSERT INTO source_refs(rec_id, kind, target, title, citation, "
            "created_by, created_at) VALUES('20260101_alpha', 'zotero', "
            "'ABCD2345', 'Invented', 'Invented citation', 'agent:test', ?)",
            (AT,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="annotation or archive"):
        conn.execute(
            "INSERT INTO archive_marks "
            "VALUES('QST-0001', 'questions', 'QST-0001', 1, ?)",
            (AT,),
        )


def test_foreign_keys(v13):
    conn = v13.conn
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute(
            "INSERT INTO decision_options(rec_id, label, text, added_at) "
            "VALUES('DSN-9999', 'a', 'Invented', ?)",
            (AT,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("UPDATE discussion_rounds SET close_words=999")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute(
            "INSERT INTO user_words(kind, quote, relayed_by, topic_id, recorded_at) "
            "VALUES('quote', 'Invented.', 'agent:test', 'no_such_topic', ?)",
            (AT,),
        )
    add_record(conn, "FND-0001", "finding")
    with pytest.raises(sqlite3.IntegrityError, match="document version does not"):
        conn.execute(
            "INSERT INTO source_refs(rec_id, kind, target, version_seq, title, "
            "created_by, created_at) VALUES('FND-0001', 'document', 'DOC-0001', "
            "9, 'Invented', 'agent:test', ?)",
            (AT,),
        )


def test_records_links_sources_and_words_are_never_deleted(v13):
    conn = v13.conn
    add_record(conn, "FND-0001", "finding")
    add_record(conn, "QST-0001", "question")
    conn.execute(
        "INSERT INTO links(src, rel, dst, created_by, created_at) "
        "VALUES('FND-0001', 'supports', 'QST-0001', 'agent:test', ?)",
        (AT,),
    )
    conn.execute(
        "INSERT INTO source_refs(rec_id, kind, target, version_seq, title, "
        "created_by, created_at) VALUES('FND-0001', 'document', 'DOC-0001', 2, "
        "'Invented', 'agent:test', ?)",
        (AT,),
    )
    add_words(conn)
    for table, message in (
        ("records", "never deleted"),
        ("links", "setting removed_at"),
        ("source_refs", "setting removed_at"),
        ("user_words", "never deleted"),
    ):
        with pytest.raises(sqlite3.IntegrityError, match=message):
            conn.execute(f"DELETE FROM {table}")
    conn.execute("UPDATE links SET removed_at=?, removed_by='agent:test'", (AT,))


def test_identifying_fields_are_never_edited(v13):
    conn = v13.conn
    add_record(conn, "FND-0001", "finding")
    add_record(conn, "QST-0001", "question")
    add_record(conn, "RUL-0001", "ruling")
    conn.execute(
        "INSERT INTO links(src, rel, dst, created_by, created_at) "
        "VALUES('FND-0001', 'supports', 'QST-0001', 'agent:test', ?)",
        (AT,),
    )
    conn.execute(
        "INSERT INTO findings(rec_id, statement, grade, recorded_by) "
        "VALUES('FND-0001', 'Invented statement.', 'toy', 'agent:test')"
    )
    conn.execute(
        "INSERT INTO rulings(rec_id, set_key, ordinal, title) "
        "VALUES('RUL-0001', 'subject', 1, 'Invented')"
    )
    conn.execute(
        "INSERT INTO ruling_texts(rec_id, seq, action, body, proposed_by) "
        "VALUES('RUL-0001', 1, 'create', 'Invented text.', 'agent:test')"
    )
    add_words(conn)
    add_decision(conn, "DSN-0001")
    for sql in (
        "UPDATE records SET kind='risk' WHERE rec_id='QST-0001'",
        "UPDATE records SET rec_id='QST-0009' WHERE rec_id='QST-0001'",
        "UPDATE links SET rel='contradicts'",
        "UPDATE user_words SET quote='Changed.'",
        "UPDATE ruling_texts SET body='Changed.'",
        "UPDATE decision_options SET text='Changed.'",
        "UPDATE findings SET statement='Changed.'",
        "UPDATE doc_texts SET size=0",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)
    with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
        conn.execute(
            "INSERT INTO ruling_texts(rec_id, seq, action, body, proposed_by) "
            "VALUES('RUL-0001', 2, 'amend', 'Invented amendment.', 'agent:test')"
        )
    conn.execute("UPDATE records SET title='Retitled' WHERE rec_id='QST-0001'")


def test_chosen_option_belongs_to_the_decision(v13):
    conn = v13.conn
    own, _ = add_decision(conn, "DSN-0001")
    other, _ = add_decision(conn, "DSN-0002")
    add_record(conn, "DSN-0003", "decision")
    with pytest.raises(sqlite3.IntegrityError, match="created open"):
        conn.execute(
            "INSERT INTO method_decisions(rec_id, title, question, status, "
            "decided_by, chosen) VALUES('DSN-0003', 'T', 'Q?', 'decided', 'user', ?)",
            (own,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="another decision"):
        conn.execute(
            "UPDATE method_decisions SET status='decided', decided_by='user', "
            "chosen=? WHERE rec_id='DSN-0001'",
            (other,),
        )
    words = add_words(conn)
    with pytest.raises(sqlite3.IntegrityError, match="another decision"):
        conn.execute(
            "INSERT INTO decision_answers(rec_id, outcome, option_id, decided_by, "
            "words_id, at) VALUES('DSN-0001', 'decided', ?, 'user', ?, ?)",
            (other, words, AT),
        )
    conn.execute(
        "UPDATE method_decisions SET status='decided', decided_by='user', "
        "chosen=? WHERE rec_id='DSN-0001'",
        (own,),
    )
    conn.execute(
        "INSERT INTO decision_answers(rec_id, outcome, option_id, decided_by, "
        "words_id, at) VALUES('DSN-0001', 'decided', ?, 'user', ?, ?)",
        (own, words, AT),
    )
    with pytest.raises(sqlite3.IntegrityError, match="history"):
        conn.execute("UPDATE decision_answers SET reasons='Changed.'")


def test_draft_annotation_enters_records_when_published(v13):
    conn = v13.conn
    draft = conn.execute(
        "SELECT id, batch_id FROM annotations WHERE visibility='draft'"
    ).fetchone()
    assert not conn.execute(
        "SELECT 1 FROM records WHERE rec_id=?", (draft[0],)
    ).fetchone()
    with v13.transaction():
        v13.publish_batch(
            draft[1], expected_version=v13.get("review_batches", draft[1])["version"]
        )
        v13.create_round("20260103_gamma", title="Gamma placeholder")
        v13.create_doc(
            "DOC-0003",
            round_id="20260103_gamma",
            doc_kind="note",
            slug="gamma",
            title="Gamma note",
            file_key="20260103_gamma/01_gamma.md",
            sha256=sha(b"gamma"),
            report_seq=1,
        )
        added = v13.add_annotation(
            "DOC-0003",
            expected_version=sha(b"gamma"),
            body="Invented remark",
            anchor={"exact": "x"},
        )
    found = dict(
        conn.execute(
            "SELECT rec_id, kind FROM records WHERE rec_id IN (?,?,?,?)",
            (draft[0], "20260103_gamma", "DOC-0003", added["id"]),
        ).fetchall()
    )
    assert found == {
        draft[0]: "annotation",
        "20260103_gamma": "topic",
        "DOC-0003": "document",
        added["id"]: "annotation",
    }


def test_archive_triggers_act_only_after_adoption(v13):
    conn = v13.conn
    conn.execute("UPDATE annotations SET handled_at=? WHERE id='ANN-0001'", (AT,))
    conn.execute(
        "INSERT INTO map_nodes(topic_id, node_id, kind, statement, created_round, "
        "updated_round) VALUES('20260101_alpha', 'N1', 'claim', 'Invented', 1, 1)"
    )
    adoption = conn.execute(
        "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
        "VALUES('[]', '/tmp/invented', '{}', ?)",
        (AT,),
    ).lastrowid
    conn.execute(
        "INSERT INTO archive_marks VALUES('ANN-0001', 'annotations', 'ANN-0001', ?, ?)",
        (adoption, AT),
    )
    for sql in (
        "UPDATE annotations SET handled_at=NULL WHERE id='ANN-0001'",
        "UPDATE map_nodes SET statement='Changed'",
        "DELETE FROM map_nodes",
        "INSERT INTO user_decisions(id, question, options_json, created_by, "
        "created_at, updated_at) VALUES('DQ-0001', 'Q?', '[]', 'agent', 'at', 'at')",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            conn.execute(sql)


def test_methodology_names_match_the_schema(v13):
    conn = v13.conn
    for n, kind in enumerate(KIND_NAMES):
        add_record(conn, f"R-{n}", kind, "invented" if kind == "archive" else None)
    prefixes = [k.prefix for k in KINDS if k.prefix]
    assert len(prefixes) == len(set(prefixes))
    assert {kind for _, src, dst in st.LINK_RULES for kind in (src, dst)} <= set(
        KIND_NAMES
    )


# ------------------------------------------------------------ restore and export


def test_restore_replace_is_refused_once_methodology_rows_exist(v13):
    exported = export_bytes(v13)
    assert b'"close_words"' not in exported and b'"words_id"' not in exported
    rows = parse_export(exported)
    with v13.transaction():
        restore_rows(v13, rows, replace=True)
    add_record(v13.conn, "QST-0001", "question")
    before = snapshot(v13.conn)
    with pytest.raises(ResearchError) as error:
        restore_rows(v13, rows, replace=True)
    assert error.value.code == "RESTORE_NEEDS_BUNDLE"
    assert error.value.exit_code == 5
    assert snapshot(v13.conn) == before


# ------------------------------------------------------------ opening a store


def test_fresh_and_memory_stores_are_current():
    with AnnotationStore.memory() as mem:
        assert mem.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert mem.conn.execute("SELECT count(*) FROM link_rules").fetchone()[0] == len(
            st.LINK_RULES
        )
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert set(st.V13_TABLES) <= set(tables(store.conn))
        assert not store.migrated
    assert not list(store_path("mockid").parent.glob("*.bak"))


def test_open_migrates_and_keeps_the_v12_backup():
    path = store_path("mockid")
    seeded = make_v12(path)
    before = counts(seeded.conn)
    seeded.conn.close()
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == [
        "STORE_MIGRATED",
        "STORE_MIGRATED",
        "LOOP.EXEMPTION_EMPTY",
        *(["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 14)),
    ]
    backup = path.with_name("annotations.sqlite.v12.bak")
    assert f"backup written to {backup}" in notices[0]["message"]
    assert st._backup_version(backup) == 12
    with closing(sqlite3.connect(backup)) as conn:
        assert counts(conn) == before
    digest = sha(backup.read_bytes())
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated
        # A process that read version 12 before this one migrated: its copy
        # shows version 14, so it neither replaces the backup nor migrates.
        assert st._write_backup(store, 12) is None
    assert not st.drain_migration_notices()
    assert sha(backup.read_bytes()) == digest
    assert not list(path.parent.glob("*.tmp"))
    assert not list(path.parent.glob(f"{backup.name}-*"))


def test_interrupted_migration_leaves_v12_and_keeps_the_backup(monkeypatch):
    path = store_path("mockid")
    make_v12(path).conn.close()

    def interrupted(store):
        raise RuntimeError("interrupted")

    backfill = st._v13_backfill_texts
    monkeypatch.setattr(st, "_v13_backfill_texts", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        AnnotationStore.open("mockid")
    backup = path.with_name("annotations.sqlite.v12.bak")
    digest = sha(backup.read_bytes())
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "12"
        )
        assert "records" not in tables(conn)
        assert "close_words" not in columns(conn, "discussion_rounds")
    with AnnotationStore.open_for_preview("mockid") as preview:
        assert len(preview.rows("discussion_topics")) == 2
    # Code of the previous version keeps writing to the store meanwhile.
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO discussion_topics(topic_id, title, folder_rel, created_at, "
            "updated_at) VALUES('20260104_delta', 'Delta placeholder', "
            "'20260104_delta', ?, ?)",
            (AT, AT),
        )
    monkeypatch.setattr(st, "_v13_backfill_texts", backfill)
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert store.conn.execute("SELECT count(*) FROM doc_texts").fetchone()[0] == 3
        assert (
            store.conn.execute(
                "SELECT kind FROM records WHERE rec_id='20260104_delta'"
            ).fetchone()[0]
            == "topic"
        )
    # The backup written before the interrupted attempt is kept as it was.
    assert sha(backup.read_bytes()) == digest
    with closing(sqlite3.connect(backup)) as conn:
        assert counts(conn)["discussion_topics"] == 2


def test_enable_wal_retries_a_busy_switch(monkeypatch):
    """Two connections switching one file to WAL at once: SQLite answers the
    loser "database is locked" at once, without a busy wait; open retries."""

    class Busy(sqlite3.OperationalError):
        sqlite_errorname = "SQLITE_BUSY"

    class Conn:
        calls = 0

        def execute(self, sql):
            assert sql == "PRAGMA journal_mode=WAL"
            Conn.calls += 1
            if Conn.calls < 3:
                raise Busy("database is locked")

    monkeypatch.setattr(st.time, "sleep", lambda _s: None)
    st._enable_wal(Conn())
    assert Conn.calls == 3

    class Other(sqlite3.OperationalError):
        sqlite_errorname = "SQLITE_IOERR"

    class Broken:
        def execute(self, sql):
            raise Other("disk I/O error")

    with pytest.raises(Other):
        st._enable_wal(Broken())


def test_concurrent_opens_migrate_once(monkeypatch):
    path = store_path("mockid")
    make_v12(path).conn.close()
    barrier = threading.Barrier(2, timeout=20)
    real = st._write_backup

    def together(store, version):
        # Both openers have read version 12 before either migrates.
        if version == 12:
            barrier.wait()
        return real(store, version)

    monkeypatch.setattr(st, "_write_backup", together)
    errors = []

    def open_once():
        try:
            with AnnotationStore.open("mockid"):
                pass
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    st.drain_migration_notices()
    threads = [threading.Thread(target=open_once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors
    # Only the opener that migrated reports it.
    assert [n["code"] for n in st.drain_migration_notices()] == [
        "STORE_MIGRATED",
        "STORE_MIGRATED",
        "LOOP.EXEMPTION_EMPTY",
        *(["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 14)),
    ]
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM annotation_events WHERE entity_type='store' "
                "AND action='migrate' AND after=?",
                ('{"schema_version": 13}',),
            ).fetchone()[0]
            == 1
        )
        assert conn.execute("SELECT count(*) FROM link_rules").fetchone()[0] == len(
            st.LINK_RULES
        )
    assert st._backup_version(path.with_name("annotations.sqlite.v12.bak")) == 12
    assert not list(path.parent.glob("*.tmp"))


def test_preview_migrates_in_memory_without_reading_texts():
    path = store_path("mockid")
    make_v12(path).conn.close()
    with AnnotationStore.open_for_preview("mockid") as preview:
        mem = st.migrated_copy(preview)
        assert mem.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert mem.conn.execute("SELECT count(*) FROM records").fetchone()[0] == 5
        assert mem.conn.execute("SELECT count(*) FROM doc_texts").fetchone()[0] == 0
        assert mem.meta_get("v13_missing_texts") is None
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "12"
        )
    assert not path.with_name("annotations.sqlite.v12.bak").exists()


# ------------------------------------------------------------ guards against REPLACE


def triggers(conn):
    sql = "SELECT name FROM sqlite_master WHERE type='trigger'"
    return {r[0] for r in conn.execute(sql)}


@pytest.fixture
def full(v13):
    """A v13 store with a row in every guarded table, a removed link and a
    removed source reference beside live ones with the same key, a withdrawn
    and a pending ruling text."""
    conn = v13.conn
    for rec_id, kind in (
        ("FND-0001", "finding"),
        ("FND-0002", "finding"),
        ("FND-0003", "finding"),
        ("QST-0001", "question"),
        ("RUL-0001", "ruling"),
    ):
        add_record(conn, rec_id, kind)
    for rec_id in ("FND-0001", "FND-0002"):
        conn.execute(
            "INSERT INTO findings(rec_id, statement, grade, recorded_by) "
            "VALUES(?, 'Invented statement.', 'toy', 'agent:test')",
            (rec_id,),
        )
    for _ in range(2):
        conn.execute(
            "INSERT INTO links(src, rel, dst, created_by, created_at) "
            "VALUES('FND-0001', 'supports', 'QST-0001', 'agent:test', ?)",
            (AT,),
        )
        conn.execute(
            "INSERT INTO source_refs(rec_id, kind, target, title, citation, "
            "created_by, created_at) VALUES('FND-0001', 'zotero', 'ABCD2345', "
            "'Invented', 'Invented citation', 'agent:test', ?)",
            (AT,),
        )
        conn.execute("UPDATE links SET removed_at=? WHERE link_id=1", (AT,))
        conn.execute("UPDATE source_refs SET removed_at=? WHERE ref_id=1", (AT,))
    words = add_words(conn)
    conn.execute(
        "INSERT INTO rulings(rec_id, set_key, ordinal, title) "
        "VALUES('RUL-0001', 'subject', 1, 'Invented')"
    )
    for seq, status in ((1, "withdrawn"), (2, "proposed")):
        conn.execute(
            "INSERT INTO ruling_texts(rec_id, seq, action, body, proposed_by, status) "
            "VALUES('RUL-0001', ?, 'create', 'Invented text.', 'agent:test', ?)",
            (seq, status),
        )
    options = add_decision(conn, "DSN-0001")
    conn.execute(
        "INSERT INTO decision_answers(rec_id, outcome, decided_by, at) "
        "VALUES('DSN-0001', 'reopened', 'system', ?)",
        (AT,),
    )
    for action in ("propose", "flag"):
        conn.execute(
            "INSERT INTO record_events(rec_id, action, actor, at) "
            "VALUES('DSN-0001', ?, 'agent:test', ?)",
            (action, AT),
        )
    # A second row of each kind table, and a record of its kind with none.
    add_record(conn, "RUL-0005", "ruling")
    add_record(conn, "RUL-0006", "ruling")
    conn.execute(
        "INSERT INTO rulings(rec_id, set_key, ordinal, title) "
        "VALUES('RUL-0005', 'subject', 2, 'Invented')"
    )
    add_decision(conn, "DSN-0005")
    add_record(conn, "DSN-0006", "decision")
    for rec_id, kind, table, sql in (
        ("QST-0005", "question", "questions", "(rec_id, text) VALUES(?, 'Why?')"),
        ("QST-0006", "question", "questions", "(rec_id, text) VALUES(?, 'How?')"),
        (
            "RSK-0005",
            "risk",
            "risks",
            "(rec_id, statement, fallback) VALUES(?, 'Invented.', 'Invented.')",
        ),
        (
            "RSK-0006",
            "risk",
            "risks",
            "(rec_id, statement, fallback) VALUES(?, 'Other.', 'Other.')",
        ),
    ):
        add_record(conn, rec_id, kind)
        conn.execute(f"INSERT INTO {table}{sql}", (rec_id,))
    add_record(conn, "QST-0007", "question")
    add_record(conn, "RSK-0007", "risk")
    v13.words, v13.options = words, options
    return v13


def master(conn):
    return sorted(map(tuple, conn.execute("SELECT * FROM sqlite_master")))


def rowid(conn, table, where):
    return conn.execute(f"SELECT rowid FROM {table} WHERE {where}").fetchone()[0]


def replace_cases(store):
    """(guarded table, SQL that would swap or delete one of its rows)."""
    conn = store.conn
    a, b = store.options
    other_sha = sha(b"another invented text")
    topic = rowid(conn, "records", "rec_id='20260102_beta'")
    finding = rowid(conn, "findings", "rec_id='FND-0001'")
    text = rowid(conn, "doc_texts", "1=1 LIMIT 1")
    return [
        (
            "records",
            "REPLACE INTO records(rowid, rec_id, kind, title, created_at, created_by) "
            f"VALUES({topic}, 'QST-0009', "
            f"'question', 'Swapped', '{AT}', 'agent:test')",
        ),
        (
            "records",
            f"UPDATE OR REPLACE records SET rowid={topic} WHERE rec_id='FND-0003'",
        ),
        (
            "doc_texts",
            "REPLACE INTO doc_texts(rowid, sha256, body, size, stored_at) "
            f"VALUES({text}, '{other_sha}', "
            f"x'00', 1, '{AT}')",
        ),
        (
            "links",
            "INSERT OR REPLACE INTO links(link_id, src, rel, dst, created_by, "
            "created_at) VALUES(2, 'FND-0001', 'contradicts', 'QST-0001', 'x', "
            f"'{AT}')",
        ),
        (
            "links",
            "REPLACE INTO links(src, rel, dst, note, created_by, created_at) "
            f"VALUES('FND-0001', 'supports', 'QST-0001', 'Swapped', 'x', '{AT}')",
        ),
        ("links", "UPDATE OR REPLACE links SET removed_at=NULL WHERE link_id=1"),
        ("links", "UPDATE OR REPLACE links SET link_id=1 WHERE link_id=2"),
        (
            "source_refs",
            "INSERT OR REPLACE INTO source_refs(ref_id, rec_id, kind, target, title, "
            "citation, created_by, created_at) VALUES(2, 'FND-0001', 'zotero', "
            f"'WXYZ2345', 'Swapped', 'Invented citation', 'x', '{AT}')",
        ),
        (
            "source_refs",
            "REPLACE INTO source_refs(rec_id, kind, target, title, citation, "
            "created_by, created_at) VALUES('FND-0001', 'zotero', 'ABCD2345', "
            f"'Swapped', 'Invented citation', 'x', '{AT}')",
        ),
        (
            "source_refs",
            "UPDATE OR REPLACE source_refs SET removed_at=NULL WHERE ref_id=1",
        ),
        ("source_refs", "UPDATE OR REPLACE source_refs SET ref_id=1 WHERE ref_id=2"),
        (
            "user_words",
            "INSERT OR REPLACE INTO user_words(words_id, kind, quote, relayed_by, "
            f"recorded_at) VALUES({store.words}, 'quote', 'Rewritten.', 'x', '{AT}')",
        ),
        (
            "findings",
            "INSERT OR REPLACE INTO findings(rec_id, statement, grade, recorded_by) "
            "VALUES('FND-0001', 'Rewritten.', 'literature', 'x')",
        ),
        (
            "findings",
            "REPLACE INTO findings(rowid, rec_id, statement, grade, recorded_by) "
            f"VALUES({finding}, 'FND-0003', "
            "'Rewritten.', 'toy', 'x')",
        ),
        (
            "findings",
            f"UPDATE OR REPLACE findings SET rowid={finding} WHERE rec_id='FND-0002'",
        ),
        (
            "ruling_texts",
            "INSERT OR REPLACE INTO ruling_texts(text_id, rec_id, seq, action, body, "
            "proposed_by) VALUES(1, 'RUL-0001', 7, 'amend', 'Swapped.', 'x')",
        ),
        (
            "ruling_texts",
            "REPLACE INTO ruling_texts(rec_id, seq, action, body, proposed_by, status) "
            "VALUES('RUL-0001', 1, 'amend', 'Swapped.', 'x', 'withdrawn')",
        ),
        (
            "ruling_texts",
            "REPLACE INTO ruling_texts(rec_id, seq, action, body, proposed_by) "
            "VALUES('RUL-0001', 3, 'amend', 'Swapped.', 'x')",
        ),
        ("ruling_texts", "UPDATE OR REPLACE ruling_texts SET text_id=1 WHERE seq=2"),
        (
            "decision_options",
            "INSERT OR REPLACE INTO decision_options(option_id, rec_id, label, text, "
            f"added_at) VALUES({a}, 'DSN-0001', 'z', 'Swapped', '{AT}')",
        ),
        (
            "decision_options",
            "REPLACE INTO decision_options(rec_id, label, text, added_at) "
            f"VALUES('DSN-0001', 'a', 'Swapped', '{AT}')",
        ),
        (
            "decision_options",
            f"UPDATE OR REPLACE decision_options SET option_id={a} WHERE option_id={b}",
        ),
        (
            "decision_answers",
            "INSERT OR REPLACE INTO decision_answers(answer_id, rec_id, outcome, "
            "decided_by, at) VALUES(1, 'DSN-0001', 'withdrawn', 'system', "
            f"'{AT}')",
        ),
        (
            "record_events",
            "INSERT OR REPLACE INTO record_events(seq, rec_id, action, actor, at) "
            f"VALUES(1, 'DSN-0001', 'keep', 'x', '{AT}')",
        ),
        (
            "link_rules",
            "INSERT OR REPLACE INTO link_rules(rowid, rel, src_kind, dst_kind) "
            "SELECT 1, rel, src_kind, dst_kind FROM link_rules WHERE rowid=4",
        ),
        (
            "link_rules",
            "REPLACE INTO link_rules(rowid, rel, src_kind, dst_kind) "
            "VALUES(1, 'supports', 'risk', 'question')",
        ),
        (
            "link_rules",
            "INSERT OR REPLACE INTO link_rules(rowid, rel, src_kind, dst_kind) "
            "SELECT 999, rel, src_kind, dst_kind FROM link_rules WHERE rowid=4",
        ),
        *kind_replace_cases(conn),
    ]


# (kind table, its two rows, a record of its kind without a row, the columns
# and values of a new row)
KIND_ROWS = (
    (
        "rulings",
        "RUL-0001",
        "RUL-0005",
        "RUL-0006",
        "set_key, ordinal, title",
        "'evaluation', 9, 'Swapped'",
    ),
    (
        "method_decisions",
        "DSN-0001",
        "DSN-0005",
        "DSN-0006",
        "title, question",
        "'Swapped', 'Swapped?'",
    ),
    ("questions", "QST-0005", "QST-0006", "QST-0007", "text", "'Swapped?'"),
    (
        "risks",
        "RSK-0005",
        "RSK-0006",
        "RSK-0007",
        "statement, fallback",
        "'Swapped.', 'Swapped.'",
    ),
)


def kind_replace_cases(conn):
    """REPLACE on a rulings, method_decisions, questions or risks row: under
    another row's rowid, under its rec_id, and an UPDATE onto another rowid."""
    cases = []
    for table, first, second, spare, cols, values in KIND_ROWS:
        taken = rowid(conn, table, f"rec_id='{first}'")
        cases += [
            (
                table,
                f"REPLACE INTO {table}(rowid, rec_id, {cols}) "
                f"VALUES({taken}, '{spare}', {values})",
            ),
            (
                table,
                f"INSERT OR REPLACE INTO {table}(rec_id, {cols}) "
                f"VALUES('{first}', {values})",
            ),
            (
                table,
                f"UPDATE OR REPLACE {table} SET rowid={taken} WHERE rec_id='{second}'",
            ),
        ]
    return cases


@pytest.mark.parametrize("foreign_keys", ["ON", "OFF"])
def test_replace_cannot_swap_or_delete_a_protected_row(full, foreign_keys):
    conn = full.conn
    conn.execute(f"PRAGMA foreign_keys={foreign_keys}")
    before = snapshot(conn)
    cases = replace_cases(full)
    assert {table for table, _ in cases} == {t for t, _, _ in st.V13_NO_REPLACE}
    for table, sql in cases:
        with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
            conn.execute(sql)
        assert snapshot(conn) == before, (table, sql)
    # `INSERT OR IGNORE` of a taken key fails as well.
    with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
        conn.execute(
            "INSERT OR IGNORE INTO user_words(words_id, kind, quote, relayed_by, "
            "recorded_at) VALUES(?, 'quote', 'Invented.', 'x', ?)",
            (full.words, AT),
        )
    assert snapshot(conn) == before


def test_a_second_record_or_text_under_the_same_key_changes_nothing(full):
    conn = full.conn
    before = snapshot(conn)
    target = sha(TEXTS[0])
    for sql, args in (
        (
            "INSERT OR REPLACE INTO records(rec_id, kind, title, created_at, "
            "created_by) VALUES('QST-0001', 'risk', 'Swapped', ?, 'x')",
            (AT,),
        ),
        (
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES('QST-0001', 'question', 'Again', ?, 'x')",
            (AT,),
        ),
        (
            "INSERT OR REPLACE INTO doc_texts(sha256, body, size, stored_at) "
            "VALUES(?, x'00', 1, ?)",
            (target, AT),
        ),
        (
            "INSERT OR IGNORE INTO doc_texts(sha256, body, size, stored_at) "
            "VALUES(?, x'00', 1, ?)",
            (target, AT),
        ),
    ):
        conn.execute(sql, args)
    assert snapshot(conn) == before


def test_history_and_link_rules_are_never_deleted(full):
    conn = full.conn
    for table in ("doc_texts", "decision_answers", "ruling_texts", "record_events"):
        with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
            conn.execute(f"DELETE FROM {table}")
    for sql in (
        "UPDATE link_rules SET dst_kind='plan' WHERE rel='supports'",
        "DELETE FROM link_rules",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="migration only"):
            conn.execute(sql)
    # A later migration adds rules.
    conn.execute("INSERT INTO link_rules VALUES('supports', 'risk', 'question')")
    assert conn.execute("SELECT count(*) FROM link_rules").fetchone()[0] == (
        len(st.LINK_RULES) + 1
    )


def test_kind_rows_stay_with_their_record(full):
    conn = full.conn
    add_record(conn, "QST-0002", "question")
    add_record(conn, "RSK-0001", "risk")
    add_record(conn, "OLD-0001", "archive", "user_decisions")
    conn.execute("INSERT INTO questions(rec_id, text) VALUES('QST-0001', 'Why?')")
    conn.execute(
        "INSERT INTO risks(rec_id, statement, fallback) "
        "VALUES('RSK-0001', 'Invented risk.', 'Invented fallback.')"
    )
    adoption = conn.execute(
        "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
        "VALUES('[]', '/tmp/invented', '{}', ?)",
        (AT,),
    ).lastrowid
    conn.execute(
        "INSERT INTO archive_marks "
        "VALUES('OLD-0001', 'user_decisions', 'DQ-0001', ?, ?)",
        (adoption, AT),
    )
    conn.execute(
        "INSERT INTO review_marks(rec_id, reason, marked_by, marked_at) "
        "VALUES('DSN-0001', 'Invented reason.', 'system', ?)",
        (AT,),
    )
    tables = [t for t, _ in st.V13_KIND_TABLES] + ["review_marks"]
    assert all(conn.execute(f"SELECT 1 FROM {t}").fetchone() for t in tables)
    for table in tables:
        if table == "archive_marks":
            # A mark is history: it accepts no update at all (C9a).
            with pytest.raises(sqlite3.IntegrityError, match="never edited"):
                conn.execute(f"UPDATE {table} SET rec_id='QST-0002'")
            with pytest.raises(sqlite3.IntegrityError, match="never edited"):
                conn.execute(f"UPDATE {table} SET rec_id=rec_id")
            continue
        with pytest.raises(sqlite3.IntegrityError, match=f"{table}.rec_id is fixed"):
            conn.execute(f"UPDATE {table} SET rec_id='QST-0002'")
        conn.execute(f"UPDATE {table} SET rec_id=rec_id")
    with pytest.raises(sqlite3.IntegrityError, match="keeps its old table"):
        conn.execute(
            "UPDATE records SET archive_of='decisions' WHERE rec_id='OLD-0001'"
        )
    conn.execute("UPDATE records SET title='Retitled' WHERE rec_id='OLD-0001'")


def test_link_rules_collide_neither_by_rowid_nor_by_key(full):
    conn = full.conn
    before = snapshot(conn)
    first = conn.execute("SELECT * FROM link_rules WHERE rowid=1").fetchone()
    for sql in (
        "INSERT OR REPLACE INTO link_rules(rowid, rel, src_kind, dst_kind) "
        "VALUES(1, 'supports', 'risk', 'question')",
        "INSERT INTO link_rules(rowid, rel, src_kind, dst_kind) "
        "VALUES(1, 'supports', 'risk', 'question')",
        "INSERT OR IGNORE INTO link_rules VALUES(?, ?, ?)",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
            conn.execute(sql, tuple(first) if "?" in sql else ())
    assert snapshot(conn) == before
    # A new rule under a free rowid is a later migration's insert.
    conn.execute(
        "INSERT INTO link_rules(rowid, rel, src_kind, dst_kind) "
        "VALUES(9999, 'supports', 'risk', 'question')"
    )
    assert conn.execute("SELECT count(*) FROM link_rules").fetchone()[0] == (
        len(st.LINK_RULES) + 1
    )


def test_record_events_are_never_edited(full):
    conn = full.conn
    before = snapshot(conn)
    words = full.words
    for sql in (
        "UPDATE record_events SET actor='agent:other' WHERE seq=1",
        f"UPDATE record_events SET words_id={words} WHERE seq=1",
        "UPDATE record_events SET after='{}' WHERE seq=2",
        "UPDATE OR REPLACE record_events SET seq=1 WHERE seq=2",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="never edited"):
            conn.execute(sql)
    assert snapshot(conn) == before
    conn.execute(
        "INSERT INTO record_events(rec_id, action, actor, at) "
        "VALUES('DSN-0001', 'flag', 'agent:test', ?)",
        (AT,),
    )


def test_ruling_text_changes_only_while_proposed(full):
    conn = full.conn
    words = full.words
    # The pending text is decided once: proposed -> approved.
    conn.execute(
        "UPDATE ruling_texts SET status='approved', decided_words=?, decided_at=? "
        "WHERE seq=2",
        (words, AT),
    )
    before = snapshot(conn)
    for sql in (
        "UPDATE ruling_texts SET status='proposed' WHERE seq=2",
        "UPDATE ruling_texts SET status='proposed', decided_words=NULL WHERE seq=1",
        "UPDATE ruling_texts SET decided_at='2099-01-01T00:00:00' WHERE seq=2",
        "UPDATE ruling_texts SET reason='Rewritten.' WHERE seq=1",
        "UPDATE OR REPLACE ruling_texts SET status='proposed' WHERE seq=1",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="only while it is proposed"):
            conn.execute(sql)
    assert snapshot(conn) == before


def test_methodology_record_rows_are_never_deleted(full):
    conn = full.conn
    add_record(conn, "QST-0002", "question")
    add_record(conn, "RSK-0001", "risk")
    conn.execute("INSERT INTO questions(rec_id, text) VALUES('QST-0002', 'Why?')")
    conn.execute(
        "INSERT INTO risks(rec_id, statement, fallback) "
        "VALUES('RSK-0001', 'Invented risk.', 'Invented fallback.')"
    )
    # An option no answer or decision points at.
    add_record(conn, "DSN-0002", "decision")
    conn.execute(
        "INSERT INTO method_decisions(rec_id, title, question) "
        "VALUES('DSN-0002', 'Invented title', 'Invented question?')"
    )
    conn.execute(
        "INSERT INTO decision_options(rec_id, label, text, added_at) "
        "VALUES('DSN-0002', 'a', 'Invented option', ?)",
        (AT,),
    )
    before = snapshot(conn)
    tables = ("rulings", "method_decisions", "questions", "findings", "risks")
    for table in (*tables, "decision_options"):
        assert conn.execute(f"SELECT 1 FROM {table}").fetchone(), table
        with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
            conn.execute(f"DELETE FROM {table}")
    assert snapshot(conn) == before
    # Their state columns still change.
    conn.execute("UPDATE questions SET status='dropped' WHERE rec_id='QST-0002'")
    conn.execute("UPDATE risks SET status='retired' WHERE rec_id='RSK-0001'")
    conn.execute("UPDATE decision_options SET recommended=1 WHERE rec_id='DSN-0002'")


def test_every_table_never_deleted_refuses_a_replace():
    statements = "\n".join(st.V13_STATEMENTS)
    # The conditional ones guard archived rows of the old tables.
    never_deleted = {
        statement.split()[9]
        for statement in st.V13_STATEMENTS
        if "BEFORE DELETE ON" in " ".join(statement.split())
        and "WHEN" not in statement.split()
    }
    # The archive itself (v13) keeps its marks too; it is written by adopt.
    assert never_deleted == {t for t, _, _ in st.V13_NO_REPLACE} | {"archive_marks"}
    assert len(never_deleted) == 16
    flat = " ".join(statements.split())
    for table in never_deleted:
        # A mark is replaced by nobody (C9a); its own guard names the shape.
        replace = (
            "archive_marks_replace_refused"
            if table == "archive_marks"
            else f"{table}_no_replace"
        )
        assert f"{replace} BEFORE INSERT ON {table}" in flat
        assert (
            f"{table}_key_fixed BEFORE UPDATE ON {table}" in flat
            or table in st._UPDATE_REFUSED
            or table == "archive_marks"
        )
    # 49 v13 guards, plus the archived-row guards of the old tables that
    # adoption (C9) makes read-only and undeletable, the replace guards of
    # their other unique keys, and the aliases and marks of the archive (C9a).
    assert len(st.V13_GUARD_TRIGGERS) == len(set(st.V13_GUARD_TRIGGERS)) == 64


def test_every_store_kind_has_the_guards():
    with AnnotationStore.memory() as mem:
        assert set(st.V13_GUARD_TRIGGERS) <= triggers(mem.conn)
    with AnnotationStore.open("mockid") as store:
        assert set(st.V13_GUARD_TRIGGERS) <= triggers(store.conn)


def test_a_v13_store_without_the_guards_gains_them_on_open():
    path = store_path("mockid")
    make_v12(path).conn.close()
    with AnnotationStore.open("mockid") as store:
        schema = master(store.conn)
    # The store as the v13 step left it before the guards were part of it.
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        for name in st.V13_GUARD_TRIGGERS:
            conn.execute(f"DROP TRIGGER {name}")
        assert not set(st.V13_GUARD_TRIGGERS) & triggers(conn)
        rows = snapshot(conn)
    backup = path.with_name("annotations.sqlite.v12.bak")
    stat = backup.stat()
    digest = sha(backup.read_bytes())
    files = sorted(p.name for p in path.parent.iterdir())
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated
        assert master(store.conn) == schema
        assert snapshot(store.conn) == rows
        words = add_words(store.conn)
        with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
            store.conn.execute(
                "INSERT OR REPLACE INTO user_words(words_id, kind, quote, relayed_by, "
                "recorded_at) VALUES(?, 'quote', 'Rewritten.', 'x', ?)",
                (words, AT),
            )
    assert not st.drain_migration_notices()
    assert sha(backup.read_bytes()) == digest
    assert backup.stat().st_mtime_ns == stat.st_mtime_ns
    assert sorted(p.name for p in path.parent.iterdir()) == files


KIND_GUARDS = tuple(
    f"{table}_{suffix}"
    for table in ("rulings", "method_decisions", "questions", "risks")
    for suffix in ("no_replace", "key_fixed")
)
# The trigger an earlier v13 step made, which record_events_immutable covers.
LEFTOVER = """CREATE TRIGGER record_events_key_fixed BEFORE UPDATE ON record_events
WHEN NEW.rowid IS NOT OLD.rowid
BEGIN SELECT RAISE(ABORT, 'a record_events row is never replaced'); END"""


def test_a_store_with_the_earlier_guards_gains_the_kind_table_guards():
    path = store_path("mockid")
    make_v12(path).conn.close()
    with AnnotationStore.open("mockid"):
        pass
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        for name in KIND_GUARDS:
            conn.execute(f"DROP TRIGGER {name}")
        conn.execute(LEFTOVER)
        assert len(set(st.V13_GUARD_TRIGGERS) & triggers(conn)) == (
            len(st.V13_GUARD_TRIGGERS) - len(KIND_GUARDS)
        )
        rows = snapshot(conn)
    backup = path.with_name("annotations.sqlite.v12.bak")
    digest, mtime = sha(backup.read_bytes()), backup.stat().st_mtime_ns
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert set(st.V13_GUARD_TRIGGERS) | {"record_events_key_fixed"} <= triggers(
            store.conn
        )
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert snapshot(store.conn) == rows
        with pytest.raises(sqlite3.IntegrityError, match="never replaced"):
            store.conn.execute(
                "INSERT OR REPLACE INTO records(rowid, rec_id, kind, title, "
                "created_at, created_by) SELECT rowid, 'QST-0009', 'question', 'x', "
                "created_at, 'x' FROM records LIMIT 1"
            )
    assert not st.drain_migration_notices()
    assert (sha(backup.read_bytes()), backup.stat().st_mtime_ns) == (digest, mtime)


def _guards_present(path):
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        return set(st.V13_GUARD_TRIGGERS) & triggers(conn)


@pytest.fixture
def without_guards():
    """A v13 store (closed, WAL) missing five guards, with a version whose
    text only its revision file holds; permissions restored afterwards."""
    if os.geteuid() == 0:
        pytest.skip("permissions do not bind root")
    path = store_path("mockid")
    make_v12(path).conn.close()
    raw = b"# Placeholder two\n\nInvented read-only text.\n"
    with AnnotationStore.open("mockid") as store:
        (path.parent / "revisions" / f"{sha(raw)}.md").write_bytes(raw)
        with store.transaction():
            store.add_version(
                "DOC-0002", expected_version=sha(TEXTS[2]), sha256=sha(raw)
            )
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        for name in st.V13_GUARD_TRIGGERS[:5]:
            conn.execute(f"DROP TRIGGER {name}")
    st.drain_migration_notices()
    modes = {p: p.stat().st_mode for p in (path, path.parent)}
    yield path, sha(raw)
    _writable(path)
    for p, mode in modes.items():
        os.chmod(p, mode)


def _writable(path):
    """The store, its directory and the -wal and -shm files a read-only open
    left behind (SQLite gives them the store file's mode) writable again."""
    os.chmod(path.parent, 0o755)
    for p in path.parent.glob(path.name + "*"):
        os.chmod(p, 0o644)


def _texts(path, digest):
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        return conn.execute(
            "SELECT count(*) FROM doc_texts WHERE sha256=?", (digest,)
        ).fetchone()[0]


def _open_and_read():
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        return store.conn.execute("SELECT count(*) FROM discussion_topics").fetchone()[
            0
        ]


def test_a_read_only_store_file_opens_without_its_guards(without_guards):
    path, digest = without_guards
    os.chmod(path, 0o444)
    before = sha(path.read_bytes())
    assert _open_and_read() == 2
    assert sha(path.read_bytes()) == before
    assert len(_guards_present(path)) == len(st.V13_GUARD_TRIGGERS) - 5
    assert _texts(path, digest) == 0
    assert not st.drain_migration_notices()
    # Writable again: the next open adds them.
    _writable(path)
    assert _open_and_read() == 2
    assert _guards_present(path) == set(st.V13_GUARD_TRIGGERS)
    assert _texts(path, digest) == 1


def test_a_store_in_a_read_only_directory_opens_without_its_guards(without_guards):
    path, digest = without_guards
    # A rollback-journal store: its directory would hold the journal.
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
    os.chmod(path.parent, 0o555)
    assert _open_and_read() == 2
    assert len(_guards_present(path)) == len(st.V13_GUARD_TRIGGERS) - 5
    assert _texts(path, digest) == 0
    # A WAL store another connection has open, file and directory read-only.
    os.chmod(path.parent, 0o755)
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("PRAGMA journal_mode=WAL")
        other.execute("SELECT count(*) FROM records").fetchone()
        os.chmod(path, 0o444)
        os.chmod(path.parent, 0o555)
        assert _open_and_read() == 2
        assert len(_guards_present(path)) == len(st.V13_GUARD_TRIGGERS) - 5
        assert _texts(path, digest) == 0
    _writable(path)
    assert _open_and_read() == 2
    assert _guards_present(path) == set(st.V13_GUARD_TRIGGERS)
    assert _texts(path, digest) == 1


def test_an_error_other_than_read_only_still_fails_the_open(
    without_guards, monkeypatch
):
    path, _ = without_guards
    original = list(st.V13_GUARDS)
    statements = original.copy()
    statements[3] = "CREATE TRIGGER broken BEFORE INSERT ON no_such_table BEGIN END"
    monkeypatch.setattr(st, "V13_GUARDS", tuple(statements))
    with pytest.raises(sqlite3.OperationalError, match="no_such_table"):
        _open_and_read()
    # Rolled back: none of the guards was added, and the lock is free.
    assert len(_guards_present(path)) == len(st.V13_GUARD_TRIGGERS) - 5
    monkeypatch.setattr(st, "V13_GUARDS", tuple(original))
    assert _open_and_read() == 2
    assert _guards_present(path) == set(st.V13_GUARD_TRIGGERS)


# ------------------------------------------------------------ text backfill


def _held_write_lock(path):
    """Another connection holding the write lock (BEGIN IMMEDIATE)."""
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    return other


def test_a_reader_skips_the_guards_while_another_connection_writes():
    path = store_path("mockid")
    make_v12(path).conn.close()
    with AnnotationStore.open("mockid"):
        pass
    st.drain_migration_notices()
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        for name in st.V13_GUARD_TRIGGERS[:5]:
            conn.execute(f"DROP TRIGGER {name}")
    other = _held_write_lock(path)
    try:
        started = time.monotonic()
        with AnnotationStore.open("mockid") as store:
            topics = store.conn.execute(
                "SELECT count(*) FROM discussion_topics"
            ).fetchone()[0]
            assert not set(st.V13_GUARD_TRIGGERS[:5]) & triggers(store.conn)
        assert time.monotonic() - started < 3
        assert topics == 2
    finally:
        other.rollback()
        other.close()
    with AnnotationStore.open("mockid") as store:
        assert set(st.V13_GUARD_TRIGGERS) <= triggers(store.conn)
        # The connection's own busy timeout is back.
        busy = store.conn.execute("PRAGMA busy_timeout").fetchone()[0]
        assert busy == st.BUSY_TIMEOUT_SECONDS * 1000
    assert not st.drain_migration_notices()


def test_a_reader_skips_the_text_backfill_while_another_connection_writes():
    path = store_path("mockid")
    make_v12(path).conn.close()
    raw = b"# Placeholder two\n\nInvented later text.\n"
    with AnnotationStore.open("mockid") as store:
        (path.parent / "revisions" / f"{sha(raw)}.md").write_bytes(raw)
        with store.transaction():
            store.add_version(
                "DOC-0002", expected_version=sha(TEXTS[2]), sha256=sha(raw)
            )
    st.drain_migration_notices()

    def stored():
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute(
                "SELECT count(*) FROM doc_texts WHERE sha256=?", (sha(raw),)
            ).fetchone()[0]

    other = _held_write_lock(path)
    try:
        started = time.monotonic()
        with AnnotationStore.open("mockid") as store:
            assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert time.monotonic() - started < 3
        assert stored() == 0
    finally:
        other.rollback()
        other.close()
    with AnnotationStore.open("mockid"):
        pass
    assert stored() == 1
    assert not st.drain_migration_notices()


def test_backfill_reads_only_regular_files(tmp_path):
    path = store_path("mockid")
    make_v12(path).conn.close()
    revisions = path.parent / "revisions"
    fifo, folder = (revisions / f"{sha(t)}.md" for t in TEXTS[:2])
    fifo.unlink()
    os.mkfifo(fifo)
    folder.unlink()
    folder.mkdir()
    st.drain_migration_notices()
    done = []

    def open_once():
        with AnnotationStore.open("mockid") as store:
            done.append(json.loads(store.meta_get("v13_missing_texts")))

    thread = threading.Thread(target=open_once, daemon=True)
    thread.start()
    thread.join(20)
    if thread.is_alive():
        # Unblock the reader so the test process can end, then fail.
        with open(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK), "wb"):
            pass
        pytest.fail("reading a FIFO under revisions/ blocked the open")
    (listed,) = done
    assert {(m["sha256"], m["reason"]) for m in listed} == {
        (sha(TEXTS[0]), "missing"),
        (sha(TEXTS[1]), "missing"),
    }
    assert [n["code"] for n in st.drain_migration_notices()] == [
        "STORE_MIGRATED",
        "STORE_MIGRATION_INCOMPLETE",
        "STORE_MIGRATED",
        "LOOP.EXEMPTION_EMPTY",
        *(["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 14)),
    ]
    # A regular file is still read.
    assert st._regular_file_bytes(revisions / f"{sha(TEXTS[2])}.md") == TEXTS[2]
    assert st._regular_file_bytes(fifo) is None
    assert st._regular_file_bytes(folder) is None


def test_repaired_revision_file_gets_its_text_on_open():
    path = store_path("mockid")
    make_v12(path).conn.close()
    revision = path.parent / "revisions" / f"{sha(TEXTS[0])}.md"
    revision.unlink()
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        listed = json.loads(store.meta_get("v13_missing_texts"))
        assert [m["sha256"] for m in listed] == [sha(TEXTS[0])]
    codes = [n["code"] for n in st.drain_migration_notices()]
    assert codes == [
        "STORE_MIGRATED", "STORE_MIGRATION_INCOMPLETE",
        "STORE_MIGRATED", "LOOP.EXEMPTION_EMPTY",
        *(["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 14)),
    ]
    # Still missing: later opens stay silent.
    with AnnotationStore.open("mockid"):
        pass
    assert not st.drain_migration_notices()
    revision.write_bytes(TEXTS[0])
    with AnnotationStore.open("mockid") as store:
        body = store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha(TEXTS[0]),)
        ).fetchone()[0]
        assert bytes(body) == TEXTS[0]
        assert store.meta_get("v13_missing_texts") is None
    assert not st.drain_migration_notices()


def test_version_published_after_migration_gets_its_text(tmp_path):
    from test_discussions import command
    from writekit import registered_vault

    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    context = open_project("mockid")
    folder = document_dir(context.resolved, context.profile, "discuss") / "20261207_t"
    report = folder / "reports" / "10_a.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        "# A\n\n> - Model: m\n> - Dispatcher: main\n> - Date: 2026-12-03\n"
        "> - Status: done\n\n## 1 Part\n\nInvented text.\n",
        encoding="utf-8",
    )
    command("publish", str(report), "--apply")
    command("topic", "list")
    with closing(sqlite3.connect(store_path("mockid"))) as conn:
        shas = [r[0] for r in conn.execute("SELECT sha256 FROM doc_versions")]
        assert shas
        for digest in shas:
            body = conn.execute(
                "SELECT body FROM doc_texts WHERE sha256=?", (digest,)
            ).fetchone()
            assert body and sha(bytes(body[0])) == digest


def test_backfill_stores_only_missing_texts_and_never_rewrites_one(v13, tmp_path):
    conn = v13.conn
    raw = b"# Placeholder two\n\nInvented later text.\n"
    (tmp_path / "revisions" / f"{sha(raw)}.md").write_bytes(raw)
    with v13.transaction():
        v13.add_version("DOC-0002", expected_version=sha(TEXTS[2]), sha256=sha(raw))
    before = snapshot(conn, skip=("meta",))
    # A stored text whose revision file changed since, and a stale missing list.
    (tmp_path / "revisions" / f"{sha(TEXTS[0])}.md").write_bytes(b"altered\n")
    v13.meta_set("v13_missing_texts", "[]")
    st.backfill_doc_texts(v13)
    after = snapshot(conn, skip=("meta",))
    added = set(after["doc_texts"]) - set(before["doc_texts"])
    assert [(r[0], bytes(r[1])) for r in added] == [(sha(raw), raw)]
    assert set(before["doc_texts"]) <= set(after["doc_texts"])
    assert {t: r for t, r in after.items() if t != "doc_texts"} == {
        t: r for t, r in before.items() if t != "doc_texts"
    }
    assert v13.meta_get("v13_missing_texts") is None
    again = snapshot(conn)
    st.backfill_doc_texts(v13)
    assert snapshot(conn) == again


def test_concurrent_opens_store_a_text_once(monkeypatch):
    path = store_path("mockid")
    make_v12(path).conn.close()
    raw = b"# Placeholder two\n\nInvented later text.\n"
    with AnnotationStore.open("mockid") as store:
        # A version published by code that writes only revisions/.
        (path.parent / "revisions" / f"{sha(raw)}.md").write_bytes(raw)
        with store.transaction():
            store.add_version(
                "DOC-0002", expected_version=sha(TEXTS[2]), sha256=sha(raw)
            )
    barrier = threading.Barrier(2, timeout=20)
    real = st._read_revisions
    stored = []

    def together(store):
        texts, missing = real(store)
        if store.conn.in_transaction:
            stored.append(len(texts))
        else:
            # Both openers see the text missing before either stores it.
            barrier.wait()
        return texts, missing

    monkeypatch.setattr(st, "_read_revisions", together)
    errors = []

    def open_once():
        try:
            with AnnotationStore.open("mockid"):
                pass
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=open_once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors
    assert sorted(stored) == [0, 1]
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM doc_texts WHERE sha256=?", (sha(raw),)
            ).fetchone()[0]
            == 1
        )


# ------------------------------------------------------------ migration notices


def test_notice_says_the_backup_was_kept_when_it_existed():
    path = store_path("mockid")
    seeded = make_v12(path)
    backup = path.with_name("annotations.sqlite.v12.bak")
    with closing(sqlite3.connect(backup)) as copy:
        seeded.conn.backup(copy)
    seeded.conn.close()
    digest = sha(backup.read_bytes())
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == [
        "STORE_MIGRATED",
        "STORE_MIGRATED",
        "LOOP.EXEMPTION_EMPTY",
        *(["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 14)),
    ]
    assert f"backup kept at {backup}" in notices[0]["message"]
    assert "written" not in notices[0]["message"]
    assert sha(backup.read_bytes()) == digest


def test_no_notice_when_another_process_migrated_meanwhile(monkeypatch):
    path = store_path("mockid")
    make_v12(path).conn.close()
    real = st._write_backup

    def raced(store, version):
        result = real(store, version)
        # Another process migrates between this open's backup and its step.
        with closing(sqlite3.connect(path, isolation_level=None)) as conn:
            store = AnnotationStore(conn, path)
            assert st.MIGRATIONS[version](store) is True
        return result

    monkeypatch.setattr(st, "_write_backup", raced)
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert not store.migrated
    assert "STORE_MIGRATED" not in [n["code"] for n in st.drain_migration_notices()]


# ------------------------------------------------------------ schema v15


def make_v14(path):
    """A v14 store: make_v12's rows plus a third DOC-0001 annotation, one on
    DOC-0002 and a topic-scoped approval; one deleted draft tail so the
    sqlite_sequence high-water sits above MAX(number)."""
    store = make_v12(path)
    st._migrate_v12_to_v13(store, record_event=False)
    st._migrate_v13_to_v14(store, record_event=False, seed_exemptions=False)
    a, _b, c = (sha(t) for t in TEXTS)
    del a
    b = sha(TEXTS[1])
    with store.transaction():
        store.add_annotation(
            "DOC-0001", expected_version=b, body="Third", anchor={"exact": "Third"}
        )
        store.add_annotation(
            "DOC-0002", expected_version=c, body="Beta one", anchor={"exact": "Beta"}
        )
        store.approve(
            "20260101_alpha",
            summary="Approved placeholder",
            annotation_ids=[],
            approved_by="user",
        )
        batch = store.create_batch("DOC-0001", expected_version=b, author_id="user")
        tail = store.add_annotation(
            "DOC-0001",
            expected_version=b,
            body="Tail draft",
            anchor={},
            batch_id=batch["batch_id"],
        )
        store.delete_draft(tail["id"], expected_version=1)
    return store


def _ann_triggers(conn):
    return {
        name: sql
        for name, sql in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='annotations' AND sql IS NOT NULL"
        )
    }


def test_v14_to_v15_backfill_backup_triggers_and_sequence(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    seeded = make_v14(path)
    assert seeded.meta_get("schema_version") == "14"
    before_triggers = _ann_triggers(seeded.conn)
    before_count = seeded.conn.execute("SELECT count(*) FROM annotations").fetchone()[0]
    seq_before = seeded.conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
    ).fetchone()[0]
    max_number = seeded.conn.execute(
        "SELECT MAX(number) FROM annotations"
    ).fetchone()[0]
    assert seq_before > max_number  # the deleted tail draft
    seeded.conn.close()
    st.drain_migration_notices()

    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        rows = store.rows("annotations")
        assert len(rows) == before_count
        by_scope = {}
        for row in sorted(rows, key=lambda r: r["number"]):
            by_scope.setdefault((row["scope_kind"], row["scope_id"]), []).append(
                row["local_no"]
            )
        # Local numbers are 1..n in global number order within each scope.
        for locals_ in by_scope.values():
            assert locals_ == list(range(1, len(locals_) + 1))
        assert by_scope[("doc", "DOC-0001")] == [1, 2, 3]
        assert by_scope[("doc", "DOC-0002")] == [1]
        assert by_scope[("topic", "20260101_alpha")] == [1]
        counters = {
            r["name"]: r["next_no"] for r in store.rows("counters")
        }
        assert counters["ann:doc:DOC-0001"] == 4
        assert counters["ann:doc:DOC-0002"] == 2
        assert counters["ann:topic:20260101_alpha"] == 2
        assert counters["doc"] == 3
        # The deleted tail's number is never re-issued.
        seq_after = store.conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
        ).fetchone()[0]
        assert seq_after >= seq_before
        with store.transaction():
            reserved = store.reserve_annotation("doc", "DOC-0001")
        assert reserved["number"] > seq_before
        assert reserved["local_no"] == 4
        # Every v14 trigger name survives; only the intended bodies
        # changed (the v15 scope/basis work, v16-v18's category/ask/intent
        # joins, and the v20 Ask-recall exception), plus the new v15
        # consistency guards.
        after_triggers = _ann_triggers(store.conn)
        assert set(before_triggers) <= set(after_triggers)
        changed = {
            name
            for name in before_triggers
            if before_triggers[name] != after_triggers[name]
        }
        assert changed == {
            "annotations_published_immutable",
            "annotations_no_unpublish",
            "annotations_status_flow",
            "annotations_agent_settle_requires_basis",
            "annotations_insert_agent_settle_requires_basis",
            # v26: the user may delete an unanswered, not-handed-over one.
            "annotations_no_delete_published",
        }
        assert "b.scope_kind=NEW.scope_kind" in after_triggers[
            "annotations_agent_settle_requires_basis"
        ]
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    backup = path.with_name("annotations.sqlite.v14.bak")
    assert st._backup_version(backup) == 14
    with closing(sqlite3.connect(f"file:{backup}?mode=ro", uri=True)) as conn:
        count = conn.execute("SELECT count(*) FROM annotations").fetchone()[0]
        assert count == before_count
    notices = st.drain_migration_notices()
    assert any(n["code"] == "STORE_MIGRATED" for n in notices)


def test_v15_constraints_and_idempotence(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v14(path).conn.close()
    with AnnotationStore.open("mockid") as store:
        assert st._migrate_v14_to_v15(store) is False
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        anns = store.rows("annotations")
        a_doc1 = next(a for a in anns if a["scope_kind"] == "doc")
        seq = store.conn.execute(
            "SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence WHERE name='annotations'"
        ).fetchone()[0]
        base = {
            "number": seq + 100,
            "id": f"ANN-{seq + 100:04d}",
            "doc_id": "DOC-0001",
            "version_seq": a_doc1["version_seq"],
            "version_sha256": a_doc1["version_sha256"],
            "topic_id": a_doc1["topic_id"],
            "target": "doc",
            "scope_kind": "doc",
            "scope_id": "DOC-0001",
            "local_no": 99,
            "kind": "comment",
            "visibility": "published",
            "status": "open",
            "anchor_json": "{}",
            "body": "constraint probe",
            "author_type": "user",
            "author_id": "user",
            "created_at": AT,
            "updated_at": AT,
        }

        def fails(**changes):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(
                    "INSERT INTO annotations ({}) VALUES ({})".format(
                        ",".join(base), ",".join("?" for _ in base)
                    ),
                    tuple({**base, **changes}.values()),
                )

        fails(local_no=a_doc1["local_no"])  # duplicate within the scope
        fails(scope_id="DOC-0002")  # scope_id must be the doc_id
        fails(topic_id="20260102_beta")  # topic must equal the doc's topic
        fails(version_sha256="0" * 64)  # sha must match the version row
        fails(target="round:1")  # a non-doc target is topic-scoped only
        fails(doc_id=None, version_seq=None, version_sha256=None, topic_id=None)
        # Scope columns are immutable even for a draft.
        draft = next(a for a in anns if a["visibility"] == "draft")
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "UPDATE annotations SET local_no=local_no+50 WHERE id=?", (draft["id"],)
            )


# ------------------------------------------------------------ schema v16

# The batch_actions DDL a store created before v16 has: `delivers` without
# `ack`. The v3 DDL in the current code already carries the widened CHECK, so
# the fixture rebuilds the table to look like a real v15 store.
V15_BATCH_ACTIONS_DDL = """CREATE TABLE batch_actions_v15(
    action_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    delivers TEXT NOT NULL CHECK(delivers IN ('version','document','any','none')),
    needs_text INTEGER NOT NULL DEFAULT 0 CHECK(needs_text IN (0,1)),
    ordinal INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)))"""


def make_v15(path, *, label="A renamed rewrite option"):
    """A v15 store: make_v14's rows migrated one version short of categories,
    with the `rewrite` option renamed (a user's label the v16 step keeps).
    It carries the original `delivers` CHECK (no `ack`), a populated
    `batch_instructions` row referencing `batch_actions`, and a trigger on each
    side of that reference, so the v16 rebuild has to preserve all three."""
    store = make_v14(path)
    st._migrate_v14_to_v15(store, record_event=False)
    with store.transaction():
        store.conn.execute(
            "UPDATE batch_actions SET label=? WHERE action_key='rewrite'", (label,)
        )
        # A v15 store had no category and only the seed's four options; the
        # reserved category rows come with the v16 step.
        store.conn.execute(
            "DELETE FROM batch_actions WHERE action_key LIKE 'category:%'"
        )
        store.conn.execute(V15_BATCH_ACTIONS_DDL)
        columns = ",".join(st.BATCH_ACTION_COLUMNS)
        store.conn.execute(
            f"INSERT INTO batch_actions_v15({columns}) SELECT {columns} "
            "FROM batch_actions"
        )
        store.conn.execute("DROP TABLE batch_actions")
        store.conn.execute(
            "ALTER TABLE batch_actions_v15 RENAME TO batch_actions"
        )
        batch_id = store.conn.execute(
            "SELECT batch_id FROM review_batches ORDER BY batch_id LIMIT 1"
        ).fetchone()[0]
        words_id = store.conn.execute(
            "SELECT COALESCE(MAX(words_id), 0) + 1 FROM user_words"
        ).fetchone()[0]
        store.conn.execute(
            "INSERT INTO user_words(words_id, kind, quote, relayed_by, recorded_at) "
            "VALUES(?, 'quote', ?, 'user', ?)",
            (words_id, "A placeholder instruction.", "2026-01-01T00:00:00"),
        )
        store.conn.execute(
            "INSERT INTO batch_instructions(batch_id, action_key, instruction, "
            "words_id, created_at) VALUES(?, 'rewrite', ?, ?, ?)",
            (
                batch_id,
                "A placeholder instruction.",
                words_id,
                "2026-01-01T00:00:00",
            ),
        )
        store.conn.execute(
            "CREATE TRIGGER batch_actions_probe AFTER UPDATE OF label ON "
            "batch_actions BEGIN SELECT 1; END"
        )
        store.conn.execute(
            "CREATE TRIGGER batch_instructions_probe BEFORE INSERT ON "
            "batch_instructions WHEN NOT EXISTS (SELECT 1 FROM batch_actions "
            "WHERE action_key=NEW.action_key) BEGIN SELECT RAISE(ABORT, "
            "'unknown option'); END"
        )
    assert store.meta_get("schema_version") == "15"
    columns = {r[1] for r in store.conn.execute("PRAGMA table_info(annotations)")}
    assert "category" not in columns
    assert [
        r[0]
        for r in store.conn.execute(
            "SELECT action_key FROM batch_actions ORDER BY ordinal"
        )
    ] == ["rewrite", "research", "free", "record-only"]
    check = store.conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='batch_actions'"
    ).fetchone()[0]
    assert "'ack'" not in check
    store.conn.close()
    st.drain_migration_notices()
    return path


def _batch_triggers(conn):
    return {
        name: sql
        for name, sql in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND name IN ('batch_actions_probe','batch_instructions_probe') "
            "ORDER BY name"
        )
    }


def test_v15_to_v16_adds_categories_and_the_reserved_rows(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with closing(sqlite3.connect(path)) as before:
        before_triggers = _batch_triggers(before)
        assert len(before_triggers) == 2
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        columns = {r[1] for r in store.conn.execute("PRAGMA table_info(annotations)")}
        assert "category" in columns
        # Existing rows read the default.
        assert {row["category"] for row in store.rows("annotations")} == {"read"}
        actions = [
            dict(r)
            for r in store.conn.execute(
                f"SELECT {','.join(st.BATCH_ACTION_COLUMNS)} FROM batch_actions "
                "ORDER BY ordinal"
            )
        ]
        # The seed keeps its four options: the category keys and the publish
        # request are reserved rows, never options of the dialog.
        assert [
            (a["action_key"], a["delivers"])
            for a in actions
            if a["action_key"] not in st.RESERVED_ACTION_ROWS
        ] == [
            ("rewrite", "version"),
            ("research", "document"),
            ("free", "any"),
            ("record-only", "none"),
        ]
        # The category actions are reserved rows (the instruction's foreign key
        # needs them) with the fixed deliveries, and the dialog never lists them.
        assert {
            a["action_key"]: a["delivers"]
            for a in actions
            if a["action_key"].startswith("category:")
        } == {
            key: row["delivers"] for key, row in st.CATEGORY_ACTION_ROWS.items()
        }
        # The user's renamed label survives the rebuild of batch_actions.
        rewrite = next(a for a in actions if a["action_key"] == "rewrite")
        assert rewrite["label"] == "A renamed rewrite option"
        # The new `delivers` value works; an unknown one is still refused.
        assert store.conn.execute(
            "SELECT 1 FROM batch_actions WHERE action_key='category:read'"
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "UPDATE batch_actions SET delivers='somewhen' "
                "WHERE action_key='category:read'"
            )
        trigger = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='annotations_published_immutable'"
        ).fetchone()[0]
        assert "category" in trigger
        # The rebuild kept the triggers that touch or reference batch_actions,
        # verbatim, and the instruction row that references it.
        assert _batch_triggers(store.conn) == before_triggers
        instruction = dict(
            store.conn.execute("SELECT * FROM batch_instructions").fetchone()
        )
        assert instruction["action_key"] == "rewrite"
        assert instruction["instruction"] == "A placeholder instruction."
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert path.with_name("annotations.sqlite.v15.bak").exists()
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 15)
    assert "schema 15" in notices[0]["message"]


def test_v16_keeps_a_user_option_keyed_read(tmp_path, monkeypatch):
    """A v15 store may already have a user-made `read` option with another
    delivery; the migration keeps it, and the category uses a reserved key of
    its own (so the user's option never changes what `read` authorizes)."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO batch_actions(action_key, label, delivers, needs_text, "
            "ordinal, enabled) VALUES('read', 'Read a version', 'version', 0, 9, 1)"
        )
        conn.commit()
    with AnnotationStore.open("mockid") as store:
        row = dict(
            store.conn.execute(
                "SELECT * FROM batch_actions WHERE action_key='read'"
            ).fetchone()
        )
        assert (row["label"], row["delivers"]) == ("Read a version", "version")
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_unique_ordinal_index_keeps_every_reserved_row(tmp_path, monkeypatch):
    """A v15 store may carry a UNIQUE index on `batch_actions(ordinal)`; the
    rebuild keeps it, so the reserved category rows need ordinals of their own
    (a shared one left only `category:read`, and publishing a `note` later
    failed its foreign key)."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE UNIQUE INDEX batch_actions_ordinal ON batch_actions(ordinal)"
        )
        conn.commit()
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        reserved = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM batch_actions ORDER BY ordinal"
            )
            if r["action_key"] in st.RESERVED_ACTION_ROWS
        ]
        assert {r["action_key"]: r["delivers"] for r in reserved} == {
            key: row["delivers"] for key, row in st.RESERVED_ACTION_ROWS.items()
        }
        marks = ",".join("?" for _ in st.RESERVED_ACTION_ROWS)
        assert len({r["ordinal"] for r in reserved}) == len(reserved) == 5
        lowest = store.conn.execute(
            f"SELECT MIN(ordinal) FROM batch_actions WHERE action_key NOT IN ({marks})",
            tuple(st.RESERVED_ACTION_ROWS),
        ).fetchone()[0]
        assert max(r["ordinal"] for r in reserved) < lowest
        # A category instruction has its foreign key target again.
        with store.transaction():
            store.conn.execute(
                "UPDATE batch_instructions SET action_key='category:note'"
            )
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_v16_step_rolls_back_without_every_reserved_row(tmp_path, monkeypatch):
    """A reserved row the step cannot add leaves category publishing without
    its foreign key target (here a UNIQUE index on `label` keeps `category:note`
    out), so the step raises and everything it did rolls back."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE UNIQUE INDEX batch_actions_label ON batch_actions(label)"
        )
        conn.execute(
            "UPDATE batch_actions SET label='note' WHERE action_key='rewrite'"
        )
        conn.commit()
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        store = AnnotationStore(conn, path)
        with pytest.raises(sqlite3.IntegrityError, match="category:note"):
            st._migrate_v15_to_v16(store, record_event=False)
        assert store.meta_get("schema_version") == "15"
        assert conn.execute(
            "SELECT 1 FROM batch_actions WHERE action_key='category:note'"
        ).fetchone() is None
        # The rolled-back step left `annotations` as it was.
        assert "category" not in {
            r[1] for r in conn.execute("PRAGMA table_info(annotations)")
        }


def test_a_trigger_name_with_a_quote_survives_the_rebuild(tmp_path, monkeypatch):
    """A trigger whose name holds a `"` is dropped and recreated: the name is
    quoted as an identifier, its own quotes doubled."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            'CREATE TRIGGER "batch_actions_odd""name" AFTER UPDATE OF label ON '
            "batch_actions BEGIN SELECT 1; END"
        )
        conn.commit()
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?",
            ('batch_actions_odd"name',),
        ).fetchone()


def test_the_v16_step_restores_the_connections_pragmas(tmp_path, monkeypatch):
    """The rebuild turns `foreign_keys` and `legacy_alter_table` off and puts
    back exactly the values the connection had."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    for foreign_keys, legacy_alter_table in ((1, 1), (0, 0)):
        with closing(sqlite3.connect(path, isolation_level=None)) as conn:
            store = AnnotationStore(conn, path)
            conn.execute(f"PRAGMA foreign_keys={foreign_keys}")
            conn.execute(f"PRAGMA legacy_alter_table={legacy_alter_table}")
            store.meta_set("schema_version", "15")
            assert st._migrate_v15_to_v16(store, record_event=False) is True
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == foreign_keys
            assert (
                conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
                == legacy_alter_table
            )


def test_the_v16_step_is_idempotent(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with AnnotationStore.open("mockid") as store:
        assert st._migrate_v15_to_v16(store) is False
        before = [
            tuple(r) for r in store.conn.execute("SELECT * FROM batch_actions")
        ]
        store.meta_set("schema_version", "15")
        assert st._migrate_v15_to_v16(store) is True
        assert [
            tuple(r) for r in store.conn.execute("SELECT * FROM batch_actions")
        ] == before
        assert store.meta_get("schema_version") == "16"


def test_a_v15_jsonl_backup_restores_every_row_as_read(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v15(path)
    with AnnotationStore.read_snapshot("mockid") as old:
        data = export_bytes(old)
        # The JSONL carries the published rows only.
        count = sum(
            1 for row in old.rows("annotations") if row["visibility"] == "published"
        )
    assert count
    assert b'"category"' not in data
    with AnnotationStore.memory() as restored:
        with restored.transaction():
            restore_rows(restored, parse_export(data))
        rows = restored.rows("annotations")
        assert len(rows) == count
        assert {row["category"] for row in rows} == {"read"}


# ------------------------------------------------------------ schema v17


def make_v16(path):
    """A v16 store: make_v15's rows migrated one version short of the request,
    so it carries published annotations, a draft batch with an instruction and
    no `ask` / `request_json` columns."""
    store = make_v14(path)
    st._migrate_v14_to_v15(store, record_event=False)
    st._migrate_v15_to_v16(store, record_event=False)
    assert store.meta_get("schema_version") == "16"
    store.conn.close()
    st.drain_migration_notices()
    return path


def test_v16_to_v17_adds_asks_and_the_publish_request(tmp_path, monkeypatch):
    """The v17 step is additive: `annotations.ask`, the instruction's
    `request_json`, and the reserved `request` publish row, with every batch
    the store already holds left exactly as it was."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v16(path)
    with closing(sqlite3.connect(path)) as before:
        assert "ask" not in {
            r[1] for r in before.execute("PRAGMA table_info(annotations)")
        }
        assert "request_json" not in {
            r[1] for r in before.execute("PRAGMA table_info(batch_instructions)")
        }
        batches = [
            tuple(r)
            for r in before.execute("SELECT batch_id, status FROM review_batches")
        ]
        instructions = [
            tuple(r) for r in before.execute("SELECT * FROM batch_instructions")
        ]
        annotations = [
            tuple(r) for r in before.execute("SELECT id, body FROM annotations")
        ]
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert "ask" in {
            r[1] for r in store.conn.execute("PRAGMA table_info(annotations)")
        }
        assert "request_json" in {
            r[1] for r in store.conn.execute("PRAGMA table_info(batch_instructions)")
        }
        # Rows written before the step read `ask = 0`.
        assert {row["ask"] for row in store.rows("annotations")} == {0}
        # The reserved request row: any delivery closes it, and the dialog
        # never lists it.
        from expnote.research import methodology_store as ms

        row = dict(
            store.conn.execute(
                "SELECT * FROM batch_actions WHERE action_key='request:send'"
            ).fetchone()
        )
        assert row["delivers"] == "any" and row["needs_text"] == 0
        assert ms.batch_actions(store, include_disabled=True)[0]["action_key"] == (
            "rewrite"
        )
        assert "request:send" not in {
            a["action_key"] for a in ms.batch_actions(store, include_disabled=True)
        }
        # A published annotation's `ask` is immutable like its text.
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.conn.execute("UPDATE annotations SET ask=1")
        # The batches, instructions and annotations the store held are intact.
        assert [
            tuple(r)
            for r in store.conn.execute(
                "SELECT batch_id, status FROM review_batches ORDER BY batch_id"
            )
        ] == batches
        assert [
            tuple(r)[:6] for r in store.conn.execute(
                "SELECT * FROM batch_instructions ORDER BY batch_id"
            )
        ] == [r[:6] for r in instructions]
        assert [
            tuple(r)
            for r in store.conn.execute("SELECT id, body FROM annotations ORDER BY id")
        ] == annotations
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert path.with_name("annotations.sqlite.v16.bak").exists()
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 16)
    assert "schema 16" in notices[0]["message"]


def test_the_v17_step_is_idempotent(tmp_path, monkeypatch):
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v16(path)
    with AnnotationStore.open("mockid") as store:
        assert st._migrate_v16_to_v17(store, record_event=False) is False
        before = [
            tuple(r) for r in store.conn.execute("SELECT * FROM batch_actions")
        ]
        store.meta_set("schema_version", "16")
        assert st._migrate_v16_to_v17(store, record_event=False) is True
        assert [
            tuple(r) for r in store.conn.execute("SELECT * FROM batch_actions")
        ] == before
        assert store.meta_get("schema_version") == "17"


def test_the_v17_step_keeps_a_user_option_keyed_request(tmp_path, monkeypatch):
    """A v16 store may hold a user-made option keyed `request` (ACTION_KEY
    allows it); the step keeps it as an ordinary option and adds the reserved
    `request:send` row beside it, so the user's old batch keeps its own
    delivery and a publish request can never take that key over."""
    path = tmp_path / "annotations.sqlite"
    monkeypatch.setattr(st, "store_path", lambda _project: path)
    make_v16(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO batch_actions(action_key, label, delivers, needs_text, "
            "ordinal, enabled) VALUES('request', 'Ask for a document', "
            "'document', 0, 9, 1)"
        )
        batch_id = conn.execute(
            "SELECT batch_id FROM review_batches ORDER BY batch_id LIMIT 1"
        ).fetchone()[0]
        conn.execute(
            "UPDATE review_batches SET status='published', "
            "published_at='2026-01-02T00:00:00' WHERE batch_id=?",
            (batch_id,),
        )
        words_id = conn.execute(
            "SELECT COALESCE(MAX(words_id), 0) + 1 FROM user_words"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO user_words(words_id, kind, quote, relayed_by, recorded_at) "
            "VALUES(?, 'quote', ?, 'user', ?)",
            (words_id, "Ask for a document.", "2026-01-01T00:00:00"),
        )
        conn.execute(
            "INSERT INTO batch_instructions(batch_id, action_key, instruction, "
            "words_id, created_at) VALUES(?, 'request', ?, ?, ?)",
            (batch_id, "Ask for a document.", words_id, "2026-01-01T00:00:00"),
        )
        conn.commit()
    from expnote.research import methodology_store as ms

    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        rows = {
            r["action_key"]: dict(r)
            for r in store.conn.execute("SELECT * FROM batch_actions")
        }
        # The user's option is untouched, its old batch keeps strict delivery.
        assert rows["request"]["delivers"] == "document"
        assert "request:send" in rows and rows["request:send"]["delivers"] == "any"
        assert ms.batch_actions(store, include_disabled=True)[0]["action_key"] == (
            "rewrite"
        )
        assert "request" in {
            a["action_key"] for a in ms.batch_actions(store, include_disabled=True)
        }
        assert store.conn.execute(
            "SELECT action_key FROM batch_instructions WHERE batch_id=?",
            (batch_id,),
        ).fetchone()[0] == "request"
        with pytest.raises(ResearchError) as refused:
            ms.open_instruction(store, batch_id, "ack")
        assert refused.value.code == "BATCH_DELIVERY_MISMATCH"
        assert ms.open_instruction(store, batch_id, "document")[2]["action_key"] == (
            "request"
        )
        assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ------------------------------------------------------------ schema v19


def test_the_v19_step_adds_doc_supplements_only():
    with AnnotationStore.memory() as mem:
        mem.conn.execute("DROP TABLE doc_supplements")
        mem.meta_set("schema_version", "18")
        assert st._migrate_v18_to_v19(mem, record_event=False) is True
        assert mem.meta_get("schema_version") == "19"
        assert "doc_supplements" in tables(mem.conn)
        assert (
            mem.conn.execute("SELECT count(*) FROM doc_supplements").fetchone()[0]
            == 0
        )
        assert st._migrate_v18_to_v19(mem, record_event=False) is False
        assert mem.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_open_migrates_a_v18_store_once_and_keeps_its_backup():
    path = store_path("mockid")
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION) == "27"
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("DROP TABLE doc_supplements")
        conn.execute("UPDATE meta SET value='18' WHERE key='schema_version'")
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION) == "27"
        assert "doc_supplements" in tables(store.conn)
        assert (
            store.conn.execute("SELECT count(*) FROM doc_supplements").fetchone()[0]
            == 0
        )
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 18)
    assert "schema 18" in notices[0]["message"]
    assert "schema 19" in notices[1]["message"]
    assert "schema 20" in notices[2]["message"]
    assert "schema 21" in notices[3]["message"]
    assert "schema 22" in notices[4]["message"]
    assert "schema 23" in notices[5]["message"]
    backup = path.with_name("annotations.sqlite.v18.bak")
    assert st._backup_version(backup) == 18
    with closing(sqlite3.connect(backup)) as conn:
        assert "doc_supplements" not in tables(conn)
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated
    assert not st.drain_migration_notices()


BLUEPRINT_TABLES_DROP_ORDER = (
    "blueprint_comments",
    "blueprint_record_titles",
    "blueprint_record_groups",
    "blueprint_step_records",
    "blueprint_step_phases",
    "blueprint_steps",
    "blueprint_step_hints",
    "blueprint_parts",
    "blueprint_phases",
    "blueprint_versions",
)


def test_the_v20_step_adds_blueprint_tables_only():
    with AnnotationStore.memory() as mem:
        for table in BLUEPRINT_TABLES_DROP_ORDER:
            mem.conn.execute(f"DROP TABLE {table}")
        mem.meta_set("schema_version", "20")
        assert st._migrate_v20_to_v21(mem, record_event=False) is True
        assert mem.meta_get("schema_version") == "21"
        present = tables(mem.conn)
        for table in BLUEPRINT_TABLES_DROP_ORDER:
            assert table in present
            assert (
                mem.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
            )
        assert st._migrate_v20_to_v21(mem, record_event=False) is False
        assert mem.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_blueprint_immutability_triggers():
    with AnnotationStore.memory() as mem:
        mem.conn.execute(
            "INSERT INTO blueprint_versions(seq, status, author, created_at) "
            "VALUES(1, 'proposed', 'agent:test', ?)",
            (AT,),
        )
        vid = mem.conn.execute(
            "SELECT version_id FROM blueprint_versions"
        ).fetchone()[0]
        mem.conn.execute(
            "INSERT INTO blueprint_phases VALUES(?, 'prepare', 1, 'Preparation')",
            (vid,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "UPDATE blueprint_phases SET title='Other' WHERE version_id=?", (vid,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "DELETE FROM blueprint_phases WHERE version_id=?", (vid,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "UPDATE blueprint_versions SET author='agent:other' "
                "WHERE version_id=?",
                (vid,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "UPDATE blueprint_versions SET status='proposed' "
                "WHERE version_id=?",
                (vid,),
            )
        mem.conn.execute(
            "UPDATE blueprint_versions SET status='approved', "
            "approved_version=1, approved_at=?, approved_words_id=? WHERE version_id=?",
            (AT, add_words(mem.conn), vid),
        )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "UPDATE blueprint_versions SET status='rejected' "
                "WHERE version_id=?",
                (vid,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "DELETE FROM blueprint_versions WHERE version_id=?", (vid,)
            )
        mem.conn.execute(
            "INSERT INTO blueprint_versions(seq, status, author, created_at) "
            "VALUES(2, 'proposed', 'agent:test', ?)",
            (AT,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "INSERT INTO blueprint_versions(seq, status, author, created_at) "
                "VALUES(3, 'proposed', 'agent:test', ?)",
                (AT,),
            )


def test_open_migrates_a_v20_store_once_and_keeps_its_backup():
    path = store_path("mockid")
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION) == "27"
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        for table in BLUEPRINT_TABLES_DROP_ORDER:
            conn.execute(f"DROP TABLE {table}")
        conn.execute("UPDATE meta SET value='20' WHERE key='schema_version'")
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
        assert store.meta_get("schema_version") == "27"
        present = tables(store.conn)
        for table in BLUEPRINT_TABLES_DROP_ORDER:
            assert table in present
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 20)
    assert "schema 20" in notices[0]["message"]
    assert "schema 21" in notices[1]["message"]
    assert "schema 22" in notices[2]["message"]
    assert "schema 23" in notices[3]["message"]
    backup = path.with_name("annotations.sqlite.v20.bak")
    assert st._backup_version(backup) == 20
    with closing(sqlite3.connect(backup)) as conn:
        assert "blueprint_versions" not in tables(conn)
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated
    assert not st.drain_migration_notices()


def test_blueprint_sealed_inserts_refuse_snapshot_rows_after_proposed():
    with AnnotationStore.memory() as mem:
        mem.conn.execute(
            "INSERT INTO blueprint_versions(seq, status, author, created_at) "
            "VALUES(1, 'proposed', 'agent:test', ?)",
            (AT,),
        )
        vid = mem.conn.execute(
            "SELECT version_id FROM blueprint_versions"
        ).fetchone()[0]
        mem.conn.execute(
            "INSERT INTO blueprint_phases VALUES(?, 'prepare', 1, 'Preparation')",
            (vid,),
        )
        mem.conn.execute(
            "INSERT INTO blueprint_parts VALUES(?, 'data', 1, 'Data')",
            (vid,),
        )
        mem.conn.execute(
            "UPDATE blueprint_versions SET status='approved', approved_version=1, "
            "approved_at=?, approved_words_id=? WHERE version_id=?",
            (AT, add_words(mem.conn), vid),
        )
        with pytest.raises(sqlite3.IntegrityError):
            mem.conn.execute(
                "INSERT INTO blueprint_steps(version_id, step_key, phase_key, "
                "position, part_key, title, summary, scope) "
                "VALUES(?, 's1', 'prepare', 1, 'data', 'Invented step', "
                "'Invented summary.', 'now')",
                (vid,),
            )


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_blueprint_decision_requires_matching_user_words(decision):
    with AnnotationStore.memory() as store:
        conn = store.conn
        other = "rejected" if decision == "approved" else "approved"
        words = add_words(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO blueprint_versions(seq,status,author,created_at)"
                " VALUES(1, ?, 'agent:test', ?)", (decision, AT)
            )
        conn.execute(
            "INSERT INTO blueprint_versions(seq,status,author,created_at)"
            " VALUES(1, 'proposed', 'agent:test', ?)", (AT,)
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"UPDATE blueprint_versions SET status=?, {other}_words_id=?",
                (decision, words),
            )
        conn.execute(
            f"UPDATE blueprint_versions SET status=?, {decision}_words_id=?",
            (decision, words),
        )

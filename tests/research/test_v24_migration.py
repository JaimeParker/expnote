"""annotations.sqlite v23 -> v24: `discussion_docs.doc_kind` accepts
'runs_doc' and `doc_versions.source` accepts 'edit'; nothing else moves."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from old_schema import as_v30
from writekit import registered_vault

from expnote.research import annotation_store as st
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.document_model import load_document
from expnote.research.view import open_view

PID = "mockid"


def _schema(conn):
    return {
        (kind, name): sql
        for kind, name, sql in conn.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE type IN ('index','trigger') AND sql IS NOT NULL"
        )
    }


def _counts(conn):
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    }


def _downgrade_to_v23(path):
    """Shape a current store as schema 23 left it."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute(
            "UPDATE sqlite_master SET sql=replace(sql, ',''runs_doc''', '') "
            "WHERE type='table' AND name='discussion_docs'"
        )
        conn.execute(
            "UPDATE sqlite_master SET sql=replace(sql, ',''edit''', '') "
            "WHERE type='table' AND name='doc_versions'"
        )
        conn.execute("UPDATE meta SET value='23' WHERE key='schema_version'")
        conn.execute("PRAGMA writable_schema=OFF")
    with closing(sqlite3.connect(path)) as conn:
        for table, word in (("discussion_docs", "runs_doc"), ("doc_versions", "edit")):
            sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name=?", (table,)
            ).fetchone()[0]
            assert f"'{word}'" not in sql
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def _clone_doc(conn, source_doc, **changes):
    """Insert a copy of an existing `discussion_docs` row with `changes`."""
    row = dict(
        conn.execute(
            "SELECT * FROM discussion_docs WHERE doc_id=?", (source_doc,)
        ).fetchone()
    )
    row.update(changes)
    names = ",".join(row)
    conn.execute(
        f"INSERT INTO discussion_docs ({names}) VALUES ({','.join('?' * len(row))})",
        tuple(row.values()),
    )


@pytest.fixture
def v23(tmp_path):
    registered_vault(tmp_path)
    with open_view(PID) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.open(PID) as store, store.transaction():
            made = plan.create_annotation(
                store,
                body="keep me",
                anchor={"exact": "问题"},
                expected_sha256=plan.body_sha256(),
            )
    path = store_path(PID)
    with closing(sqlite3.connect(path)) as conn:
        expected = {"counts": _counts(conn), "schema": _schema(conn)}
    as_v30(path)
    _downgrade_to_v23(path)
    st.drain_migration_notices()
    return path, made["doc_id"], expected


def test_schema_version_has_the_v24_step():
    assert st.SCHEMA_VERSION >= 24
    assert 23 in st.MIGRATIONS


def test_v24_migrates_keeps_everything_and_writes_a_backup(v23):
    path, doc_id, expected = v23
    with closing(sqlite3.connect(path)) as conn:
        before = _counts(conn)
    with AnnotationStore.open(PID) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        conn = store.conn
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        after = _counts(conn)
        for table, count in before.items():
            if table not in {"annotation_events", "meta"}:
                assert after[table] == count, table
        # Every index and trigger survives, byte for byte.
        assert _schema(conn) == expected["schema"]
        assert store.get("discussion_docs", doc_id)["doc_kind"] == "plan"
        _clone_doc(
            conn, doc_id, doc_id="d-runs", doc_kind="runs_doc", slug="r1",
            file_key="@runs/r1", seq=999,
        )  # fmt: skip
        assert store.get("discussion_docs", "d-runs")["doc_kind"] == "runs_doc"
    assert path.with_name(f"{path.name}.v23.bak").is_file()
    st.drain_migration_notices()


def test_v24_accepts_runs_doc_and_edit_but_rejects_other_values(v23):
    path, doc_id, _expected = v23
    with AnnotationStore.open(PID) as store:
        conn = store.conn
        _clone_doc(
            conn, doc_id, doc_id="d-runs", doc_kind="runs_doc", slug="r1",
            file_key="@runs/r1", seq=998,
        )  # fmt: skip
        with pytest.raises(sqlite3.IntegrityError):
            _clone_doc(
                conn, doc_id, doc_id="d-bad", doc_kind="bogus", slug="r2",
                file_key="@runs/r2", seq=997,
            )  # fmt: skip
        # A version row is built from a copy of an existing one.
        sample = dict(
            conn.execute(
                "SELECT * FROM doc_versions WHERE doc_id=?", (doc_id,)
            ).fetchone()
        )
        sample.update(doc_id=doc_id, version_seq=99, source="edit")
        names = ",".join(sample)
        marks = ",".join("?" * len(sample))
        conn.execute(
            f"INSERT INTO doc_versions ({names}) VALUES ({marks})",
            tuple(sample.values()),
        )
        sample.update(version_seq=100, source="bogus")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"INSERT INTO doc_versions ({names}) VALUES ({marks})",
                tuple(sample.values()),
            )
    st.drain_migration_notices()


def test_a_second_open_is_a_no_op(v23):
    path, _doc, _expected = v23
    with AnnotationStore.open(PID) as store:
        assert store.migrated
    first = path.read_bytes()
    with AnnotationStore.open(PID) as store:
        assert not store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
    assert not path.with_name(f"{path.name}.v31.bak").exists()
    assert path.stat().st_size == len(first)
    st.drain_migration_notices()


def test_migrated_copy_leaves_the_v23_source_untouched(v23):
    path, doc_id, _expected = v23
    source = AnnotationStore.open_for_preview(PID)
    try:
        copy = st.migrated_copy(source)
        assert copy is not source
        assert copy.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert copy.get("discussion_docs", doc_id)["doc_kind"] == "plan"
        copy.conn.close()
    finally:
        source.conn.close()
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "23"
        )
    assert not path.with_name(f"{path.name}.v23.bak").exists()


def test_a_fresh_memory_store_is_v24():
    with AnnotationStore.memory() as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        sql = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='discussion_docs'"
        ).fetchone()[0]
        assert "'runs_doc'" in sql
        sql = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='doc_versions'"
        ).fetchone()[0]
        assert "'edit'" in sql


def test_open_at_creates_and_open_at_readonly_never_does(tmp_path):
    missing = tmp_path / "state" / "annotations.sqlite"
    assert AnnotationStore.open_at_readonly(missing) is None
    assert not missing.parent.exists()
    with AnnotationStore.open_at(missing) as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
    assert missing.is_file()
    copy = AnnotationStore.open_at_readonly(missing)
    assert copy is not None
    try:
        assert copy.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        # the connection it hands back is the read-only one: a write on it fails
        with pytest.raises(sqlite3.OperationalError):
            copy.conn.execute("INSERT INTO meta (key, value) VALUES ('x', 'y')")
        with pytest.raises(sqlite3.OperationalError):
            copy.conn.execute("PRAGMA user_version = 99")
    finally:
        copy.conn.close()
    with AnnotationStore.open_at_readonly(missing) as again:
        assert again.meta_get("x") is None
    # a file that is not an annotation store is reported, not created over
    stranger = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(stranger)) as conn:
        conn.execute("CREATE TABLE t (a)")
    assert AnnotationStore.open_at_readonly(stranger) is None


def test_open_at_migrates_an_old_store_with_a_backup(v23, tmp_path):
    path, doc_id, _expected = v23
    with AnnotationStore.open_at(path) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert store.get("discussion_docs", doc_id)["doc_kind"] == "plan"
    assert path.with_name(f"{path.name}.v23.bak").is_file()
    st.drain_migration_notices()


def test_open_at_readonly_of_an_old_store_changes_nothing_on_disk(v23, tmp_path):
    path, doc_id, _expected = v23
    siblings = sorted(p.name for p in path.parent.iterdir())
    before = path.read_bytes()
    copy = AnnotationStore.open_at_readonly(path)
    assert copy is not None
    try:
        # read through an in-memory migrated copy; what is written to it stays there
        assert copy.get("discussion_docs", doc_id)["doc_kind"] == "plan"
        copy.conn.execute("INSERT INTO meta (key, value) VALUES ('scratch', '1')")
    finally:
        copy.conn.close()
    assert path.read_bytes() == before
    # (a reader of a WAL database may leave its -shm/-wal; nothing else appears,
    # no backup, marker or migrated file)
    extra = {p.name for p in path.parent.iterdir()} - set(siblings)
    assert extra <= {path.name + "-shm", path.name + "-wal"}, extra
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT 1 FROM meta WHERE key='scratch'").fetchone() is None

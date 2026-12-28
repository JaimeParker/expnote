"""annotations.sqlite v22 -> v23: `discussion_docs` gains `carrier` and
`fmt_json`, `doc_versions.source` accepts 'migration'; nothing else moves."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest
from writekit import invoke, registered_vault

from expnote.research import annotation_store as st
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.document_model import load_document
from expnote.research.errors import ResearchError
from expnote.research.view import open_view

PID = "mockid"
TOPIC = "20261208_placeholder"
BODY = (
    b"# Early\n\n> - Model: model-x\n> - Dispatcher: main\n> - Date: 2026-12-08\n"
    b"> - Status: draft\n\n## Part\n\nEarly line.\n"
)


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


def _downgrade_to_v22(path):
    """Shape a current store as schema 22 left it."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("ALTER TABLE discussion_docs DROP COLUMN carrier")
        conn.execute("ALTER TABLE discussion_docs DROP COLUMN fmt_json")
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute(
            "UPDATE sqlite_master SET sql=replace(sql, ',''migration''', '') "
            "WHERE type='table' AND name='doc_versions'"
        )
        conn.execute("UPDATE meta SET value='22' WHERE key='schema_version'")
        conn.execute("PRAGMA writable_schema=OFF")
    # A fresh connection re-reads the edited schema.
    with closing(sqlite3.connect(path)) as conn:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='doc_versions'"
        ).fetchone()[0]
        assert "'migration'" not in sql
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.fixture
def v22(tmp_path):
    registered_vault(tmp_path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    assert (
        invoke(
            "methodology", "topic", "new", TOPIC, "--title", "Placeholder", "--apply"
        ).exit_code
        == 0
    )
    source = scratch / "later.md"
    source.write_bytes(BODY)
    made = invoke(
        "methodology", "doc", "new", "--topic", TOPIC, "--kind", "report",
        "--slug", "later",
        "--title", "Later", "--from", str(source), "--agent", "model-x",
        "--apply", "--json",
    )  # fmt: skip
    assert made.exit_code == 0, made.output
    method_doc = json.loads(made.stdout)["data"]["document"]["doc_id"]
    with open_view(PID) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.open(PID) as store, store.transaction():
            ann = plan.create_annotation(
                store,
                body="keep me",
                anchor={"exact": "问题"},
                expected_sha256=plan.body_sha256(),
            )
    path = store_path(PID)
    with closing(sqlite3.connect(path)) as conn:
        expected = {
            "counts": _counts(conn),
            "schema": _schema(conn),
            "columns": [
                r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)")
            ],
        }
    _downgrade_to_v22(path)
    st.drain_migration_notices()
    return path, method_doc, ann["doc_id"], expected


def test_v23_migrates_and_preserves_everything(v22):
    path, method_doc, overview_doc, expected = v22
    with closing(sqlite3.connect(path)) as conn:
        before_counts = _counts(conn)
        before_schema = _schema(conn)
    with AnnotationStore.open(PID) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        rows = {r["doc_id"]: r for r in store.rows("discussion_docs")}
        assert rows[overview_doc]["topic_id"] is None
        assert rows[overview_doc]["carrier"] == "file"
        assert rows[method_doc]["topic_id"] is not None
        assert rows[method_doc]["carrier"] == "sqlite"
        assert all(r["fmt_json"] == "{}" for r in rows.values())
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
        assert store.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # Only the migration steps' own audit events are new (v23 and later).
        after = _counts(store.conn)
        assert before_counts == expected["counts"]
        steps = st.SCHEMA_VERSION - 22
        events = after.pop("annotation_events")
        assert events == before_counts["annotation_events"] + steps
        assert after == {
            k: v for k, v in before_counts.items() if k != "annotation_events"
        }
        # Same columns as a store created fresh: no duplicated status/plan_id/
        # note_type columns.
        columns = [
            r[1] for r in store.conn.execute("PRAGMA table_info(discussion_docs)")
        ]
        assert columns == expected["columns"]
        assert not {"status", "plan_id", "note_type"} & set(columns)
        # Every index and trigger is still there, byte for byte.
        assert _schema(store.conn) == before_schema == expected["schema"]
        # The new CHECKs hold.
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "UPDATE discussion_docs SET carrier='tape' WHERE doc_id=?",
                (overview_doc,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "INSERT INTO doc_versions(doc_id, version_seq, sha256, author_type, "
                "source, created_at) VALUES(?,?,?,?,?,?)",
                (overview_doc, 99, "a" * 64, "user", "bogus", "2026-12-01T00:00:00Z"),
            )
        # 'migration' is accepted (and versions stay immutable); rolled back.
        store.conn.execute("SAVEPOINT probe")
        store.conn.execute(
            "INSERT INTO doc_versions(doc_id, version_seq, sha256, author_type, "
            "source, created_at) VALUES(?,?,?,?,?,?)",
            (overview_doc, 99, "a" * 64, "system", "migration", "2026-12-01T00:00:00Z"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute("UPDATE doc_versions SET change_note='x'")
        store.conn.execute("ROLLBACK TO probe")
        store.conn.execute("RELEASE probe")
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * steps
    assert "schema 22" in notices[0]["message"]

    backup = path.with_name(f"{path.name}.v22.bak")
    assert st._backup_version(backup) == 22
    with closing(sqlite3.connect(backup)) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)")}
        assert "carrier" not in columns and "fmt_json" not in columns
        assert _counts(conn) == before_counts
    stamp = backup.stat().st_mtime_ns

    # A second open changes nothing: no notice, same backup.
    with AnnotationStore.open(PID) as store:
        assert not store.migrated
    assert st.drain_migration_notices() == []
    assert backup.stat().st_mtime_ns == stamp


def test_v23_migrates_in_memory_copy_without_touching_the_source(v22):
    path, _method, overview_doc, _expected = v22
    source = AnnotationStore.open_for_preview(PID)
    try:
        copy = st.migrated_copy(source)
        assert copy is not source
        assert copy.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert copy.get("discussion_docs", overview_doc)["carrier"] == "file"
        copy.conn.close()
    finally:
        source.conn.close()
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "22"
        )
    assert not path.with_name(f"{path.name}.v22.bak").exists()


def test_fresh_memory_store_is_v23():
    with AnnotationStore.memory() as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        columns = {
            r[1]: r for r in store.conn.execute("PRAGMA table_info(discussion_docs)")
        }
        assert columns["carrier"][4] == "'sqlite'" and columns["carrier"][3] == 1
        assert columns["fmt_json"][4] == "'{}'" and columns["fmt_json"][3] == 1
        sql = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='doc_versions'"
        ).fetchone()[0]
        assert "'migration'" in sql


# ---- a v22 store built by the real migration chain ----------------------------------


def _chain_v22(path):
    """A schema-22 store made the way users got one: the v1 schema plus every
    real `_migrate_vN_to_vN+1` step (no hand-edited sqlite_master)."""
    from test_annotation_store import legacy_store

    legacy_store(path).close()
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    version = int(store.meta_get("schema_version"))
    assert version == 1
    while version < 22:
        if version == 13:
            st._migrate_v13_to_v14(store)
        else:
            st.MIGRATIONS[version](store)
        version = int(store.meta_get("schema_version"))
    assert store.meta_get("schema_version") == "22"
    store.conn.close()


def _fk_list(conn, table):
    return sorted(
        (r[2], r[3], r[4], r[5], r[6])
        for r in conn.execute(f"PRAGMA foreign_key_list({table})")
    )


def _doc_version_rows(conn):
    return [
        tuple(r)
        for r in conn.execute("SELECT * FROM doc_versions ORDER BY doc_id, version_seq")
    ]


def test_v23_from_the_real_chain_keeps_foreign_keys_and_every_column(tmp_path):
    path = store_path(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    _chain_v22(path)
    with closing(sqlite3.connect(path)) as conn:
        assert "carrier" not in {
            r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)")
        }
        old_versions = _doc_version_rows(conn)
        old_columns = [r[1] for r in conn.execute("PRAGMA table_info(doc_versions)")]
        old_docs = conn.execute(
            "SELECT doc_id, topic_id, doc_kind, slug, title, file_key, "
            "current_sha256 FROM discussion_docs ORDER BY doc_id"
        ).fetchall()
        old_counts = _counts(conn)
    assert old_docs  # the legacy rows survived the whole chain
    with AnnotationStore.open(PID) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        conn = store.conn
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # doc_versions: every column the chain gave it, in order, plus nothing else.
        columns = [r[1] for r in conn.execute("PRAGMA table_info(doc_versions)")]
        assert columns == old_columns
        assert _doc_version_rows(conn) == old_versions
        # discussion_docs keeps its rows: carrier + fmt_json are new, and v31 gives
        # the methodology documents their one kind.
        assert [
            tuple(r)
            for r in conn.execute(
                "SELECT doc_id, topic_id, doc_kind, slug, title, file_key, "
                "current_sha256 FROM discussion_docs ORDER BY doc_id"
            )
        ] == [(*r[:2], "document", *r[3:]) for r in old_docs]
        # The foreign keys equal a freshly created store's.
        with AnnotationStore.memory() as fresh:
            for table in ("discussion_docs", "doc_versions", "annotations"):
                assert _fk_list(conn, table) == _fk_list(fresh.conn, table), table
            fresh_columns = [
                (r[1], r[2], r[3], r[4], r[5])
                for r in fresh.conn.execute("PRAGMA table_info(doc_versions)")
            ]
        migrated_columns = [
            (r[1], r[2], r[3], r[4], r[5])
            for r in conn.execute("PRAGMA table_info(doc_versions)")
        ]
        assert migrated_columns == fresh_columns
        after = _counts(conn)
        for table, count in old_counts.items():
            if table not in {"annotation_events", "meta"}:  # meta: backup marker
                assert after[table] == count, table
    st.drain_migration_notices()


def test_a_backup_with_a_malformed_version_or_damaged_pages_is_not_reused(v22):
    """A `.v22.bak` is only reused when it is readable as v22 AND consistent: a
    malformed `schema_version` or damaged pages fail closed (the file is the
    only good copy), they never crash the open or let the migration proceed."""
    import shutil

    path, *_ = v22
    backup = path.with_name(f"{path.name}.v22.bak")
    before_store = path.read_bytes()
    # (1) a readable store whose recorded version is not a number
    shutil.copy(path, backup)
    with closing(sqlite3.connect(backup)) as conn:
        conn.execute("UPDATE meta SET value='twenty-two' WHERE key='schema_version'")
        conn.commit()
    assert st._backup_version(backup) is None  # no ValueError
    kept = backup.read_bytes()
    with pytest.raises(ResearchError) as caught:
        AnnotationStore.open(PID)
    assert caught.value.code == "STORE_BACKUP_UNVERIFIED"
    assert backup.read_bytes() == kept and path.read_bytes() == before_store
    # (2) right version, damaged pages: `quick_check` refuses it
    shutil.copy(path, backup)
    assert st._backup_version(backup) == 22 and st._backup_intact(backup)
    with closing(sqlite3.connect(backup)) as conn:
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        (root,) = conn.execute(  # an index of a user table: not the meta page
            "SELECT rootpage FROM sqlite_master WHERE type='index' "
            "AND tbl_name='discussion_docs' AND rootpage > 1 LIMIT 1"
        ).fetchone()
    raw = bytearray(backup.read_bytes())
    start = (root - 1) * size
    raw[start + 8 : start + size] = b"\xa5" * (size - 8)  # keep the page header
    backup.write_bytes(bytes(raw))
    assert st._backup_version(backup) == 22  # the schema_version is still readable
    assert not st._backup_intact(backup)  # ...but the file is damaged
    kept = backup.read_bytes()
    with pytest.raises(ResearchError) as caught:
        AnnotationStore.open(PID)
    assert caught.value.code == "STORE_BACKUP_UNVERIFIED"
    assert backup.read_bytes() == kept and path.read_bytes() == before_store
    # A good copy is reused and the migration goes on.
    shutil.copy(path, backup)
    with AnnotationStore.open(PID) as store:
        assert store.migrated
    st.drain_migration_notices()


def test_an_unverifiable_v22_backup_is_kept_and_blocks_the_migration(v22):
    path, *_ = v22
    backup = path.with_name(f"{path.name}.v22.bak")
    backup.write_bytes(b"not a sqlite file, but maybe the only copy")
    before_store = path.read_bytes()
    with pytest.raises(ResearchError) as caught:
        AnnotationStore.open(PID)
    assert caught.value.code == "STORE_BACKUP_UNVERIFIED"
    assert backup.read_bytes() == b"not a sqlite file, but maybe the only copy"
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "22"
        )
    assert path.exists() and before_store
    # Once the user moves it aside the migration proceeds and makes a real backup.
    backup.unlink()
    with AnnotationStore.open(PID) as store:
        assert store.migrated
    assert st._backup_version(backup) == 22
    st.drain_migration_notices()

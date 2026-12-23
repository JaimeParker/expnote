"""annotations.sqlite v24 -> v25: `source_refs.kind` accepts 'file' and 'uri';
nothing else moves (every index and trigger of the table survives verbatim)."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from test_annotation_store import legacy_store

from expnote.research import annotation_store as st
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore, store_path

PID = "mockid"
AGENT = "agent:model-x"


def _schema(conn):
    """Every index and trigger on `source_refs`, by name."""
    return {
        (kind, name): sql
        for kind, name, sql in conn.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE type IN ('index','trigger') AND tbl_name='source_refs' "
            "AND sql IS NOT NULL"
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


def _rows(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM source_refs ORDER BY ref_id")]


def _chain_v24(path, tmp_path):
    """A schema-24 store the way users got one (the v1 schema plus every real
    migration step) holding source refs of the legacy kinds."""
    legacy_store(path).close()
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    version = int(store.meta_get("schema_version"))
    assert version == 1
    while version < 24:
        if version == 13:
            st._migrate_v13_to_v14(store)
        else:
            st.MIGRATIONS[version](store)
        version = int(store.meta_get("schema_version"))
    note = tmp_path / "notes" / "invented.md"
    note.parent.mkdir(parents=True)
    note.write_text("# Invented note\n\nPlaceholder text.\n", encoding="utf-8")
    vault = tmp_path / "vault"
    (vault / "sub").mkdir(parents=True)
    (vault / "sub" / "page.md").write_text("Placeholder page.\n", encoding="utf-8")
    finding = ms.add_finding(
        store,
        statement="Placeholder statement.",
        grade="toy",
        by=AGENT,
        sources=[
            {"kind": "markdown", "target": str(note)},
            {
                "kind": "zotero",
                "target": "ABCD1234",
                "title": "Invented item",
                "citation": "Invented, 2026.",
            },
            {"kind": "obsidian", "target": "sub/page.md", "vault_root": str(vault)},
        ],
    )
    ms.remove_source(
        store,
        ms.sources(store, finding)[1]["ref_id"],
        by=AGENT,
        reason="Placeholder reason.",
    )
    store.conn.close()
    return finding


@pytest.fixture
def v24(tmp_path):
    path = store_path(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    finding = _chain_v24(path, tmp_path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone() == ("24",)
        assert (
            "'uri'"
            not in conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='source_refs'"
            ).fetchone()[0]
        )
        expected = {
            "counts": _counts(conn),
            "schema": _schema(conn),
            "rows": _rows(conn),
        }
    assert len(expected["rows"]) == 3
    st.drain_migration_notices()
    return path, finding, expected


def _insert(conn, rec_id, **fields):
    row = {
        "rec_id": rec_id,
        "kind": "uri",
        "target": "https://example.invalid/page",
        "title": "Invented page",
        "created_by": AGENT,
        "created_at": "2026-12-18T00:00:00",
    }
    row.update(fields)
    names, marks = ",".join(row), ",".join("?" * len(row))
    conn.execute(
        f"INSERT INTO source_refs ({names}) VALUES ({marks})", tuple(row.values())
    )


def test_schema_version_has_the_v25_step():
    assert st.SCHEMA_VERSION >= 25
    assert 24 in st.MIGRATIONS


def test_v25_migrates_keeps_everything_and_writes_a_backup(v24):
    path, finding, expected = v24
    with AnnotationStore.open(PID) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == "27"
        conn = store.conn
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        after = _counts(conn)
        for table, count in expected["counts"].items():
            if table not in {"annotation_events", "meta"}:
                assert after[table] == count, table
        # Only the audit events of the three steps (v25 to v27) are new.
        assert after["annotation_events"] == expected["counts"]["annotation_events"] + 3
        # Rows (the removed one too) are identical, and so is every index and
        # trigger of the table: the unique index and all six triggers.
        assert _rows(conn) == expected["rows"]
        assert _schema(conn) == expected["schema"]
        kinds = sorted(k for k, _name in expected["schema"])
        assert kinds == ["index"] * 2 + ["trigger"] * 6
        # The owner trigger still guards inserts.
        with pytest.raises(sqlite3.IntegrityError):
            _insert(conn, "NOPE-0001")
    backup = path.with_name(f"{path.name}.v24.bak")
    assert backup.is_file()
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone() == ("24",)
        assert _rows(conn) == expected["rows"]
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * 3
    assert "schema 24" in notices[0]["message"]


def test_v25_accepts_file_and_uri_and_keeps_the_other_rules(v24):
    _path, finding, _expected = v24
    with AnnotationStore.open(PID) as store:
        conn = store.conn
        _insert(conn, finding, kind="uri")
        _insert(
            conn, finding, kind="file", target="notes:a/b.md", title="b.md",
            content_sha256="0" * 64,
        )  # fmt: skip
        _insert(conn, finding, kind="uri", target="notion://page/abc", title="Page")
        bad = [
            # a file ref snapshots its bytes
            dict(kind="file", target="notes:c.md", title="c.md"),
            # a uri names a target and a title
            dict(kind="uri", target="  ", title="x"),
            dict(kind="uri", target="https://example.invalid/x", title="  "),
            dict(kind="file", target="  ", title="x", content_sha256="0" * 64),
            dict(kind="bogus", target="x", title="x", content_sha256="0" * 64),
            # the rules of the older kinds stay
            dict(kind="markdown", target="/abs/x.md", title="x"),
            dict(kind="obsidian", target="x.md", title="x"),
            dict(kind="zotero", target="ABCD1235", title="x"),
            dict(kind="document", target="DOC-1", title="x"),
            dict(
                kind="plan-material", target="PLAN-1", title="x",
                content_sha256="0" * 64,
            ),
        ]  # fmt: skip
        for fields in bad:
            with pytest.raises(sqlite3.IntegrityError):
                _insert(conn, finding, **fields)
        # a second live row for the same pointer is still refused
        with pytest.raises(sqlite3.IntegrityError):
            _insert(conn, finding, kind="uri")
        # and a pointer is still not edited in place
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE source_refs SET target='x:y' WHERE kind='file'")
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    st.drain_migration_notices()


def test_a_second_open_is_a_no_op(v24):
    path, _finding, _expected = v24
    with AnnotationStore.open(PID) as store:
        assert store.migrated
    first = path.read_bytes()
    with AnnotationStore.open(PID) as store:
        assert not store.migrated
        assert store.meta_get("schema_version") == "27"
    assert path.stat().st_size == len(first)
    assert not path.with_name(f"{path.name}.v27.bak").exists()
    st.drain_migration_notices()


def test_migrated_copy_leaves_the_v24_source_untouched(v24):
    path, finding, expected = v24
    source = AnnotationStore.open_for_preview(PID)
    try:
        copy = st.migrated_copy(source)
        assert copy is not source
        assert str(copy.path) == ":memory:"
        assert copy.meta_get("schema_version") == "27"
        assert _rows(copy.conn) == expected["rows"]
        _insert(copy.conn, finding, kind="uri")
        copy.conn.close()
    finally:
        source.conn.close()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone() == ("24",)
        assert _rows(conn) == expected["rows"]
    assert not path.with_name(f"{path.name}.v24.bak").exists()


def test_a_fresh_memory_store_is_v25():
    with AnnotationStore.memory() as store:
        assert store.meta_get("schema_version") == "27"
        sql = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='source_refs'"
        ).fetchone()[0]
        assert "'file'" in sql and "'uri'" in sql
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
        kinds = sorted(k for k, _name in _schema(store.conn))
        assert kinds == ["index"] * 2 + ["trigger"] * 6

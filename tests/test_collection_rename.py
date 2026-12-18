"""The MOC -> collection rename: schema 6 -> 7 migration and the clean break.

The legacy schema is built here with the old DDL; nothing else in the suite
needs to know the old names.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote import db as dbmod
from expnote.cli import app
from expnote.db import (
    SCHEMA_VERSION,
    DatabaseSchemaError,
    connect,
    connect_readonly,
    paths_for,
)
from expnote.web import create_app

runner = CliRunner()

LEGACY_DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE mocs (
    id TEXT PRIMARY KEY, title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE topics (
    id TEXT PRIMARY KEY,
    moc_id TEXT NOT NULL REFERENCES mocs(id),
    title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
    template TEXT,
    UNIQUE(moc_id, title)
);
CREATE TABLE topic_schemas (
    id TEXT PRIMARY KEY, topic_id TEXT NOT NULL REFERENCES topics(id),
    algorithm TEXT NOT NULL DEFAULT '',
    required_metadata_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
    UNIQUE(topic_id, algorithm)
);
CREATE TABLE topic_history (
    id TEXT PRIMARY KEY, topic_id TEXT NOT NULL REFERENCES topics(id),
    changed_at TEXT NOT NULL, fields_json TEXT NOT NULL,
    old_values_json TEXT NOT NULL, new_values_json TEXT NOT NULL
);
CREATE TABLE runs (
    id TEXT PRIMARY KEY, topic_id TEXT NOT NULL REFERENCES topics(id),
    purpose TEXT NOT NULL DEFAULT '', relation TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'running',
    started_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
    analysis TEXT NOT NULL DEFAULT '',
    analysis_rendered_hash TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE moc_entries (
    id TEXT PRIMARY KEY, moc_path TEXT NOT NULL, section TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES runs(id), position INTEGER NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
    UNIQUE(moc_path, section, run_id)
);
CREATE TABLE relations (
    id TEXT PRIMARY KEY, src_run_id TEXT NOT NULL REFERENCES runs(id),
    dst_run_id TEXT NOT NULL, kind TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE artifacts (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
    kind TEXT NOT NULL, uri TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, deleted_at TEXT,
    sha256 TEXT, size_bytes INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE docs (
    id TEXT PRIMARY KEY,
    moc_id TEXT NOT NULL REFERENCES mocs(id),
    title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    body_rendered_hash TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE doc_runs (
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES docs(id),
    run_id TEXT NOT NULL REFERENCES runs(id), position INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
    UNIQUE(doc_id, run_id)
);
INSERT INTO meta VALUES('schema_version', '6');
INSERT INTO mocs VALUES
  ('default', 'Default', 'Migrated default MOC.', 't0', 't0', NULL),
  ('baseline-moc', 'Baseline MOC', 'My own words about MOC.', 't0', 't0', NULL);
INSERT INTO topics(id, moc_id, title, created_at, updated_at) VALUES
  ('topic_a', 'default', 'Topic A', 't0', 't0'),
  ('topic_b', 'baseline-moc', 'Topic B', 't0', 't0');
INSERT INTO runs(id, topic_id, started_at, updated_at) VALUES
  ('run1', 'topic_a', 't0', 't0'), ('run2', 'topic_b', 't0', 't0');
INSERT INTO moc_entries VALUES
  ('moc_1', 'Hub.md', 'Section', 'run1', 1, 't0', 't0', NULL),
  ('moc_2', 'Hub.md', 'Section', 'run2', 2, 't0', 't0', NULL);
INSERT INTO docs(id, moc_id, title, created_at, updated_at) VALUES
  ('doc1', 'baseline-moc', 'Doc', 't0', 't0');
"""

COUNTS = {
    "collections": 2,
    "topics": 2,
    "docs": 1,
    "runs": 2,
    "collection_entries": 2,
}


def _legacy_workspace(tmp_path: Path) -> tuple[Path, Path]:
    state = tmp_path / ".expnote"
    state.mkdir()
    (state / "events.jsonl").write_text("", encoding="utf-8")
    (state / "config.toml").write_text(
        f'project = "legacy"\nstate_dir = "{state}"\nindex_path = "index.md"\n',
        encoding="utf-8",
    )
    conn = sqlite3.connect(state / "expnote.sqlite")
    conn.executescript(LEGACY_DDL)
    conn.commit()
    conn.close()
    return tmp_path, state


def _backups(state: Path) -> list[Path]:
    return sorted(state.glob("expnote.pre-collection-*.sqlite"))


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _events(state: Path) -> list[dict]:
    text = (state / "events.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def test_v6_database_migrates_with_backup_and_is_a_noop_the_second_time(tmp_path):
    root, state = _legacy_workspace(tmp_path)

    conn = connect(root, state)
    tables = _tables(conn)
    assert {"collections", "collection_entries"} <= tables
    assert not {"mocs", "moc_entries"} & tables
    assert "collection_id" in _columns(conn, "topics")
    assert "collection_id" in _columns(conn, "docs")
    assert "moc_id" not in _columns(conn, "topics") | _columns(conn, "docs")
    assert "collection_path" in _columns(conn, "collection_entries")
    for table, count in COUNTS.items():
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == count
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # foreign keys follow the rename
    assert conn.execute("PRAGMA foreign_key_list(topics)").fetchone()["table"] == (
        "collections"
    )
    assert conn.execute("PRAGMA foreign_key_list(docs)").fetchone()["table"] == (
        "collections"
    )
    # ids, titles and user text survive; only the exact seed text is replaced
    rows = {
        r["id"]: r["summary"]
        for r in conn.execute("SELECT id, summary FROM collections")
    }
    assert rows == {
        "default": "Migrated default collection.",
        "baseline-moc": "My own words about MOC.",
    }
    assert conn.execute(
        "SELECT collection_id FROM topics WHERE id = 'topic_b'"
    ).fetchone()[0] == "baseline-moc"
    assert conn.execute(
        "SELECT id, collection_path FROM collection_entries ORDER BY id"
    ).fetchall()[0][:] == ("moc_1", "Hub.md")
    assert conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0] == str(SCHEMA_VERSION) == "8"
    conn.close()

    # the backup holds the pre-migration file
    backups = _backups(state)
    assert len(backups) == 1
    old = sqlite3.connect(backups[0])
    assert {"mocs", "moc_entries"} <= _tables(old)
    assert old.execute("SELECT COUNT(*) FROM mocs").fetchone()[0] == 2
    assert old.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[
        0
    ] == "6"
    old.close()

    # exactly one audit event, naming the backup
    migrate_events = [e for e in _events(state) if e["type"] == "schema.migrate"]
    assert len(migrate_events) == 1
    assert migrate_events[0]["payload"] == {
        "from": 6,
        "to": 8,
        "backup": str(backups[0]),
    }

    # a second open changes nothing: no second backup, no second event
    connect(root, state).close()
    assert _backups(state) == backups
    assert len([e for e in _events(state) if e["type"] == "schema.migrate"]) == 1


def test_connect_readonly_migrates_a_legacy_database(tmp_path):
    root, state = _legacy_workspace(tmp_path)

    conn = connect_readonly(root, state)
    try:
        assert "collections" in _tables(conn)
        assert conn.execute("SELECT COUNT(*) FROM collections").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0] == 2
        with pytest.raises(sqlite3.OperationalError):  # still a read-only handle
            conn.execute("DELETE FROM runs")
    finally:
        conn.close()
    assert len(_backups(state)) == 1


def test_cli_read_command_migrates_a_legacy_workspace(tmp_path):
    root, state = _legacy_workspace(tmp_path)

    result = runner.invoke(
        app, ["run", "list", "--workspace-dir", str(state), "--json"]
    )

    assert result.exit_code == 0, result.output
    runs = json.loads(result.output)
    assert {r["id"] for r in runs} == {"run1", "run2"}
    assert {r["collection_id"] for r in runs} == {"default", "baseline-moc"}
    assert {r["collection_title"] for r in runs} == {"Default", "Baseline MOC"}
    assert len(_backups(state)) == 1


def test_readonly_open_of_an_unwritable_legacy_database_names_the_fix(
    tmp_path, monkeypatch
):
    root, state = _legacy_workspace(tmp_path)
    monkeypatch.setattr(dbmod, "_is_writable", lambda path: False)

    with pytest.raises(DatabaseSchemaError) as caught:
        connect_readonly(root, state)

    assert "writable" in str(caught.value)
    assert _backups(state) == []
    old = sqlite3.connect(paths_for(root, state).db_path)
    assert "mocs" in _tables(old)  # nothing changed
    old.close()


@pytest.mark.parametrize("opener", [connect, connect_readonly])
def test_newer_schema_version_is_refused(tmp_path, opener):
    root, state = _legacy_workspace(tmp_path)
    conn = sqlite3.connect(state / "expnote.sqlite")
    conn.execute("UPDATE meta SET value = '9' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()

    with pytest.raises(DatabaseSchemaError, match="schema version 9"):
        opener(root, state)

    assert _backups(state) == []
    conn = sqlite3.connect(state / "expnote.sqlite")
    assert "mocs" in _tables(conn)  # untouched
    conn.close()


def test_shadow_tables_from_an_older_binary_are_merged_and_dropped(tmp_path):
    root, state = _legacy_workspace(tmp_path)
    connect(root, state).close()  # first migration
    # An old expnote opens the migrated file and re-creates its own shape.
    conn = sqlite3.connect(state / "expnote.sqlite")
    conn.executescript(
        """
        CREATE TABLE mocs (
            id TEXT PRIMARY KEY, title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, deleted_at TEXT
        );
        INSERT INTO mocs VALUES
          ('default', 'Shadow Default', 'x', 't1', 't1', NULL),
          ('extra', 'Only In Shadow', '', 't1', 't1', NULL);
        CREATE TABLE moc_entries (
            id TEXT PRIMARY KEY, moc_path TEXT NOT NULL, section TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES runs(id), position INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
            UNIQUE(moc_path, section, run_id)
        );
        INSERT INTO moc_entries VALUES
          ('moc_1', 'Hub.md', 'Section', 'run1', 1, 't0', 't0', NULL),
          ('moc_3', 'Other.md', 'S', 'run1', 1, 't1', 't1', NULL);
        ALTER TABLE topics ADD COLUMN moc_id TEXT;
        UPDATE topics SET moc_id = 'default';
        ALTER TABLE docs ADD COLUMN moc_id TEXT;
        UPDATE docs SET moc_id = 'default';
        UPDATE meta SET value = '6' WHERE key = 'schema_version';
        """
    )
    conn.commit()
    conn.close()

    conn = connect(root, state)
    assert not {"mocs", "moc_entries"} & _tables(conn)
    assert "moc_id" not in _columns(conn, "topics") | _columns(conn, "docs")
    titles = {
        r["id"]: r["title"] for r in conn.execute("SELECT id, title FROM collections")
    }
    # rows missing from the new table are merged; existing rows win
    assert titles == {
        "default": "Default",
        "baseline-moc": "Baseline MOC",
        "extra": "Only In Shadow",
    }
    assert {
        r["id"]
        for r in conn.execute("SELECT id FROM collection_entries")
    } == {"moc_1", "moc_2", "moc_3"}
    assert conn.execute(
        "SELECT collection_id FROM topics WHERE id = 'topic_b'"
    ).fetchone()[0] == "baseline-moc"  # the shadow column never wins
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()
    assert len(_backups(state)) == 2


def test_fresh_workspace_needs_no_backup_and_no_migrate_event(tmp_path):
    state = tmp_path / ".expnote"
    result = runner.invoke(app, ["init", "--workspace-dir", str(state)])
    assert result.exit_code == 0, result.output

    assert _backups(state) == []
    assert [e for e in _events(state) if e["type"] == "schema.migrate"] == []
    conn = connect(tmp_path, state)
    assert conn.execute(
        "SELECT summary FROM collections WHERE id = 'default'"
    ).fetchone()[0] == "Migrated default collection."
    conn.close()


# --- the clean break: CLI -------------------------------------------------


def _ws(tmp_path: Path) -> Path:
    state = tmp_path / ".expnote"
    assert runner.invoke(app, ["init", "--workspace-dir", str(state)]).exit_code == 0
    return state


def test_old_moc_command_and_option_are_gone(tmp_path):
    state = _ws(tmp_path)

    result = runner.invoke(
        app,
        ["moc", "add", "--workspace-dir", str(state), "--moc-id", "x", "--title", "X"],
    )
    assert result.exit_code == 2
    assert "No such command" in result.output

    result = runner.invoke(
        app,
        ["topic", "add", "T", "--workspace-dir", str(state), "--moc-id", "default"],
    )
    assert result.exit_code == 2
    assert "No such option" in result.output

    result = runner.invoke(
        app, ["init", "--workspace-dir", str(state), "--moc-path", "x"]
    )
    assert result.exit_code == 2
    assert "No such option" in result.output


def test_collection_commands_and_audit_events(tmp_path):
    state = _ws(tmp_path)

    result = runner.invoke(
        app,
        [
            "collection", "add", "--workspace-dir", str(state),
            "--collection-id", "baseline", "--title", "Baseline", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"] == "baseline"
    result = runner.invoke(
        app,
        [
            "collection", "update", "baseline", "--workspace-dir", str(state),
            "--title", "Baseline 2", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "collection", "topic", "add", "baseline", "--workspace-dir", str(state),
            "--title", "T", "--json",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    topic = json.loads(result.output)
    assert topic["collection_id"] == "baseline"
    result = runner.invoke(
        app,
        ["collection", "show", "baseline", "--workspace-dir", str(state), "--json"],
    )
    shown = json.loads(result.output)
    assert shown["title"] == "Baseline 2"
    assert [t["title"] for t in shown["topics"]] == ["T"]
    result = runner.invoke(
        app, ["collection", "delete", "baseline", "--workspace-dir", str(state)]
    )
    assert result.exit_code == 0, result.output

    types = [e["type"] for e in _events(state)]
    assert "collection.add" in types
    assert "collection.update" in types
    assert "collection.delete" in types
    assert not [t for t in types if t.startswith("moc.")]
    added = next(e for e in _events(state) if e["type"] == "collection.add")
    assert added["payload"]["id"] == "baseline"


def test_run_query_uses_collection_names(tmp_path):
    state = _ws(tmp_path)
    for args in (
        ["collection", "add", "--collection-id", "c1", "--title", "One"],
        ["topic", "add", "T", "--collection-id", "c1"],
        ["run", "add", "--topic", "T", "--run-id", "r1", "--purpose", "p"],
    ):
        result = runner.invoke(app, [*args, "--workspace-dir", str(state)])
        assert result.exit_code == 0, result.output

    result = runner.invoke(
        app,
        [
            "run", "query", "--workspace-dir", str(state), "--json",
            "--where", "collection_id = 'c1' AND collection_title = 'One'",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert [r["id"] for r in json.loads(result.output)] == ["r1"]
    result = runner.invoke(
        app,
        ["run", "query", "--workspace-dir", str(state), "--where", "moc_id = 'c1'"],
    )
    assert result.exit_code != 0


# --- the clean break: web API ---------------------------------------------


def test_web_api_routes_and_filters_use_collection_names(tmp_path):
    state = _ws(tmp_path)
    for args in (
        ["collection", "add", "--collection-id", "c1", "--title", "One"],
        ["topic", "add", "T1", "--collection-id", "c1"],
        ["topic", "add", "T2", "--collection-id", "default"],
        ["run", "add", "--topic", "T1", "--run-id", "r1", "--purpose", "p"],
        ["run", "add", "--topic", "T2", "--run-id", "r2", "--purpose", "p"],
        [
            "doc", "add", "--doc-id", "d1", "--collection-id", "c1",
            "--title", "Doc one",
        ],
    ):  # fmt: skip
        result = runner.invoke(app, [*args, "--workspace-dir", str(state)])
        assert result.exit_code == 0, result.output
    client = TestClient(create_app(tmp_path, state))

    listing = client.get("/api/collections")
    assert listing.status_code == 200
    by_id = {row["id"]: row for row in listing.json()}
    assert set(by_id) == {"default", "c1"}
    assert by_id["c1"]["topic_count"] == 1
    assert "run_count" in by_id["c1"] and "last_activity_at" in by_id["c1"]
    detail = client.get("/api/collections/c1")
    assert detail.status_code == 200
    assert detail.json()["id"] == "c1"
    topics = client.get("/api/collections/c1/topics").json()
    assert [t["title"] for t in topics] == ["T1"]
    assert topics[0]["collection_id"] == "c1"
    assert client.get("/api/collections/missing").status_code == 404
    assert client.get("/api/collections/missing").json()["detail"] == (
        "Collection not found"
    )

    # the old routes are gone, not redirected
    assert client.get("/api/mocs").status_code == 404
    assert client.get("/api/mocs/c1").status_code == 404
    assert client.get("/api/mocs/c1/topics").status_code == 404

    runs = client.get("/api/runs", params={"collection_id": "c1"}).json()
    assert [r["id"] for r in runs] == ["r1"]
    assert runs[0]["collection_id"] == "c1"
    assert runs[0]["collection_title"] == "One"
    assert "moc_id" not in runs[0]
    # an unknown (old) query parameter does not filter
    assert len(client.get("/api/runs", params={"moc_id": "c1"}).json()) == 2
    docs = client.get("/api/docs", params={"collection_id": "c1"}).json()
    assert [d["id"] for d in docs] == ["d1"]
    assert docs[0]["collection_title"] == "One"
    assert client.get("/api/docs", params={"collection_id": "default"}).json() == []

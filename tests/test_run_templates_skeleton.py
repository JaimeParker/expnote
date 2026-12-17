"""Phase 1 step 1 (skeleton) of docs/design/run-templates.md.

The stubs import, the two hooks run, the DDL of section 2.2 migrates twice, and a
database from before the DDL migrates without changing any existing output.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app
from expnote.db import SCHEMA_VERSION, connect, migrate, paths_for
from expnote.web import create_app

runner = CliRunner()
ROOT = Path(__file__).parents[1] / "expnote"

MODULES = [
    "expnote.ext_cli",
    "expnote.ext_web",
    "expnote.run_templates",
    "expnote.run_templates.schema",
    "expnote.run_templates.resolve",
    "expnote.run_templates.fields",
    "expnote.run_templates.cli",
    "expnote.run_templates.web",
    "expnote.rigs",
    "expnote.rigs.store",
    "expnote.rigs.cli",
    "expnote.rigs.web",
    "expnote.run_media",
    "expnote.run_media.roots",
    "expnote.run_media.serve",
    "expnote.run_media.rows",
    "expnote.run_media.hashing",
    "expnote.run_media.cli",
    "expnote.run_media.web",
]
DATA = [
    "ml-rl",
    "robotics",
    "robotics-policy-eval",
    "robotics-control-tuning",
    "robotics-field-trial",
]
NEW_COLUMNS = {
    "topics": {"template"},
    "artifacts": {"sha256", "size_bytes", "metadata_json"},
}


def cli(*args: str, ok: bool = True):
    result = runner.invoke(app, list(args))
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


@pytest.fixture
def ws(tmp_path):
    state = tmp_path / ".expnote"
    s = str(state)
    cli("init", "--workspace-dir", s, "--obsidian-root", str(tmp_path),
        "--notes-dir", "Notes")  # fmt: skip
    cli(
        "collection",
        "add",
        "--workspace-dir",
        s,
        "--collection-id",
        "m",
        "--title",
        "M",
    )
    cli("topic", "add", "MockTopic", "--workspace-dir", s, "--collection-id", "m")
    cli("run", "add", "--workspace-dir", s, "--collection-id", "m",
        "--topic", "MockTopic", "--run-id", "run-a", "--purpose", "p",
        "--meta", "seed=1")  # fmt: skip
    cli("artifact", "add", "run-a", "clip.mp4", "--kind", "video",
        "--workspace-dir", s)  # fmt: skip
    return tmp_path, state


def outputs(state: Path) -> dict[str, str]:
    s = str(state)
    return {
        "topic": cli("topic", "list", "--json", "--workspace-dir", s).output,
        "run": cli("run", "show", "run-a", "--json", "--workspace-dir", s).output,
        "artifact": cli(
            "artifact", "list", "run-a", "--json", "--workspace-dir", s
        ).output,
    }


@pytest.mark.parametrize("name", MODULES)
def test_stubs_import(name):
    importlib.import_module(name)


def test_data_files_are_template_documents():
    for name in DATA:
        path = ROOT / "run_templates/data" / f"{name}.json"
        loaded = json.loads(path.read_text())
        # lanes A and R filled every file; each is a template document now
        assert loaded["kind"] == "expnote-run-template" and loaded["id"] == name


def test_hooks_run_and_register_their_lanes(ws):
    root, state = ws
    names = {g.name for g in app.registered_groups}
    assert "run-template" in names  # lane A
    assert {"rig", "run-media"} <= names  # lanes R and B
    client = TestClient(create_app(root, state))
    assert client.get("/api/runs/run-a").status_code == 200
    assert client.get("/api/rigs").json() == []  # lane R: no rigs yet
    assert client.get("/api/rigs/none").status_code == 404


def test_ddl_migrates_twice(ws):
    root, state = ws
    conn = sqlite3.connect(paths_for(root, state).db_path)
    conn.row_factory = sqlite3.Row
    migrate(conn)
    migrate(conn)
    for table, names in NEW_COLUMNS.items():
        assert names <= columns(conn, table)
    assert columns(conn, "rigs") == {
        "id", "title", "summary", "created_at", "updated_at", "deleted_at",
    }  # fmt: skip
    assert columns(conn, "rig_revisions") == {
        "id", "rig_id", "rev", "content_json", "content_hash", "note", "created_at",
    }  # fmt: skip
    version = conn.execute("SELECT value FROM meta WHERE key='schema_version'")
    assert version.fetchone()[0] == str(SCHEMA_VERSION) == "7"


def test_old_database_migrates_without_changing_output(ws):
    root, state = ws
    before = outputs(state)
    db = paths_for(root, state).db_path
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE rig_revisions")
    conn.execute("DROP TABLE rigs")
    for table, names in NEW_COLUMNS.items():
        for name in names:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {name}")
    conn.commit()
    conn.close()
    assert outputs(state) == before  # read-only commands on the old schema
    connect(root, state).close()  # migrates
    assert outputs(state) == before
    conn = sqlite3.connect(db)
    assert NEW_COLUMNS["artifacts"] <= columns(conn, "artifacts")
    assert "template" in columns(conn, "topics")
    conn.close()
    assert '"template"' not in before["topic"]
    assert '"sha256"' not in before["artifact"]
    assert '"size_bytes"' not in before["artifact"]
    assert '"metadata"' not in before["artifact"]

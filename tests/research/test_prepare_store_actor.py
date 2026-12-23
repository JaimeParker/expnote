"""A store migration records the caller's actor, not a hardcoded "cli"."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from test_discuss_web import P, world
from test_discussions import command
from writekit import audit_records, registered_vault

from expnote.research import annotation_store as st
from expnote.research import discussions
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.registry import open_project

PID = "mockid"


def _downgrade(path, version=26):
    """Mark a current store as the schema before its last step; that step
    (v26 -> v27) adds `author_product` only where it is missing and runs again
    on a current shape."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute(
            "UPDATE meta SET value=? WHERE key='schema_version'", (str(version),)
        )
    st.drain_migration_notices()


def _migrate_actors(path):
    with closing(sqlite3.connect(path)) as conn:
        return [
            r[0]
            for r in conn.execute(
                "SELECT actor FROM annotation_events WHERE action='migrate' "
                "ORDER BY rowid"
            )
        ]


def _migrate_audits():
    return [
        r["payload"]
        for r in audit_records(PID)
        if r["payload"].get("command") == "discuss migrate"
    ]


@pytest.fixture
def old_store(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    path = store_path(PID)
    assert _migrate_actors(path) == []
    _downgrade(path)
    return path


def test_prepare_store_records_the_named_actor(old_store):
    discussions.prepare_store(open_project(PID), actor="gui")
    assert _migrate_actors(old_store) == ["gui"]
    audits = _migrate_audits()
    assert {a["actor"] for a in audits} == {"gui"}
    assert sorted(a["op"] for a in audits) == ["export", "store-mutation"]
    assert {a.get("address") for a in audits} == {None, "annotations-export"}


def test_prepare_store_defaults_to_cli(old_store, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    discussions.prepare_store(open_project(PID))
    assert _migrate_actors(old_store) == ["cli"]
    assert {a["actor"] for a in _migrate_audits()} == {"cli"}


def test_prepare_store_honors_expnote_actor(old_store, monkeypatch):
    monkeypatch.setenv("EXPNOTE_ACTOR", "agent:model-x")
    discussions.prepare_store(open_project(PID))
    assert _migrate_actors(old_store) == ["agent:model-x"]
    assert {a["actor"] for a in _migrate_audits()} == {"agent:model-x"}


def test_store_open_and_open_at_record_the_actor(old_store, tmp_path):
    with AnnotationStore.open(PID, actor="gui") as store:
        assert store.migrated
        assert store.actor == "gui"
    assert _migrate_actors(old_store) == ["gui"]
    side = tmp_path / "side" / "annotations.sqlite"
    side.parent.mkdir()
    with AnnotationStore.open_at(side, actor="gui"):
        pass
    _downgrade(side)
    with AnnotationStore.open_at(side, actor="agent:other") as store:
        assert store.migrated
    assert _migrate_actors(side) == ["agent:other"]
    _downgrade(old_store)
    with AnnotationStore.open(PID) as store:
        assert store.actor == "cli"
    assert _migrate_actors(old_store) == ["gui", "cli"]


def test_web_write_migrates_as_gui(tmp_path):
    client, headers, doc, _source, _args = world(tmp_path)
    path = store_path(PID)
    assert _migrate_actors(path) == []
    _downgrade(path)
    response = client.post(
        P + "/docs/" + doc["doc_id"] + "/annotations",
        headers=headers,
        json={
            "expectedSha256": doc["current_sha256"],
            "body": "note",
            "anchor": {"exact": "bold", "targetKind": "text", "start": 0, "end": 1},
        },
    )
    assert response.status_code == 200, response.text
    assert _migrate_actors(path) == ["gui"]
    audits = _migrate_audits()
    assert audits and {a["actor"] for a in audits} == {"gui"}

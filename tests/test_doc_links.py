"""Workspace-native document links: schema 7 -> 8, `[[title]]` links, backlinks.

Every name, id and body is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote import db as dbmod
from expnote import doc_links
from expnote.cli import app as cli_app
from expnote.db import (
    SCHEMA_VERSION,
    DatabaseSchemaError,
    connect,
    connect_readonly,
    connect_readonly_strict,
)
from expnote.web import create_app
from expnote.workspace import default_workspace_dir

# The research world (a vault, linked workspaces, a project) is shared with the
# research suite.
_RESEARCH = Path(__file__).parent / "research"
if str(_RESEARCH) not in sys.path:
    sys.path.insert(0, str(_RESEARCH))
from test_xsearch_brief_read_links import (  # noqa: E402
    view,
    world,  # noqa: F401 - fixture
    x_rows,
    x_state,
)

from expnote.research import refs  # noqa: E402
from expnote.research.runs import never_migrate, open_workspace  # noqa: E402

runner = CliRunner()


@pytest.fixture(autouse=True)
def _research_homes(tmp_path, monkeypatch):
    # The research world pins both homes inside the test's temporary directory.
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(tmp_path / ".cfg"))
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(tmp_path / ".data"))


# ---- fixtures ----------------------------------------------------------------------

STAMP = "2026-10-01T00:00:00+00:00"


def _v7_database(state: Path) -> Path:
    """A workspace database exactly as schema 7 left it: today's DDL without the
    schema-8 additions, `meta.schema_version` = 7."""
    state.mkdir(parents=True, exist_ok=True)
    (state / "events.jsonl").write_text("", encoding="utf-8")
    path = state / "expnote.sqlite"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    dbmod.migrate(conn)
    conn.executescript(
        "DROP VIEW v_active_doc_links; DROP TABLE doc_links;"
        "UPDATE meta SET value = '7' WHERE key = 'schema_version';"
    )
    conn.commit()
    conn.close()
    return path


def _put_docs(path: Path, docs: list[tuple]) -> None:
    conn = sqlite3.connect(path)
    for ident, title, body, deleted in docs:
        conn.execute(
            "INSERT INTO docs(id, collection_id, title, body, created_at, "
            "updated_at, deleted_at) VALUES(?, 'default', ?, ?, ?, ?, ?)",
            (ident, title, body, STAMP, STAMP, STAMP if deleted else None),
        )
    conn.commit()
    conn.close()


V7_DOCS = [
    (
        "d1",
        "Alpha",
        "See [[d2]] and [[Beta]] and [[PLAN-0001]] and [[Gone]].\n\n"
        "![[figure.png]] and `[[in-code]]`\n\n```\n[[fenced]]\n```\n"
        "[[Beta#Part|the label]]",
        False,
    ),
    ("d2", "Beta", "Back to [[Alpha]].", False),
    ("d3", "Hidden", "Soft deleted, links [[Alpha]].", True),
]


def _state(tmp_path: Path) -> Path:
    state = tmp_path / ".expnote"
    result = runner.invoke(cli_app, ["init", "--workspace-dir", str(state)])
    assert result.exit_code == 0
    return state


def _cli(state: Path, *args: str):
    return runner.invoke(cli_app, [*args, "--workspace-dir", str(state)])


def _doc_add(state: Path, ident: str, title: str, body: str) -> None:
    result = _cli(
        state, "doc", "add", "--doc-id", ident, "--collection-id", "default",
        "--title", title, "--body", body,
    )  # fmt: skip
    assert result.exit_code == 0, result.output


def _backups(state: Path) -> list[Path]:
    return sorted(state.glob("expnote.pre-v8-*.sqlite"))


def _events(state: Path, kind: str = "schema.migrate") -> list[dict]:
    lines = (state / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e["type"] == kind]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(conn, sql: str, *params):
    return [tuple(r) for r in conn.execute(sql, params)]


# ---- 1. v7 -> v8: backup, event, backfill, idempotence -----------------------------


def test_v7_database_migrates_with_backup_event_and_exact_backfill(tmp_path):
    state = tmp_path / ".expnote"
    db_path = _v7_database(state)
    _put_docs(db_path, V7_DOCS)

    conn = connect(tmp_path, state)
    assert conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0] == str(SCHEMA_VERSION) == "8"
    # live docs only (the soft-deleted d3 is not backfilled); code, fences and
    # attachments are not links
    assert _rows(
        conn,
        "SELECT src_doc_id, raw, target_raw, target_kind, target_id, section, "
        "label, line_no, position, resolution FROM doc_links ORDER BY id",
    ) == [
        ("d1", "d2", "d2", "doc", "d2", "", "", 1, 0, "ok"),
        ("d1", "Beta", "Beta", "doc", "d2", "", "", 1, 1, "title"),
        ("d1", "PLAN-0001", "PLAN-0001", None, None, "", "", 1, 2, "missing"),
        ("d1", "Gone", "Gone", None, None, "", "", 1, 3, "missing"),
        ("d1", "Beta#Part|the label", "Beta", "doc", "d2", "Part", "the label",
         8, 4, "title"),
        ("d2", "Alpha", "Alpha", "doc", "d1", "", "", 1, 0, "title"),
    ]  # fmt: skip
    assert {r[0] for r in conn.execute("SELECT name FROM sqlite_master")} >= {
        "doc_links", "idx_doc_links_src", "idx_doc_links_target",
        "idx_doc_links_target_raw", "v_active_doc_links",
    }  # fmt: skip
    conn.close()

    # an online backup of the v7 file, moved into place whole
    backups = _backups(state)
    assert len(backups) == 1 and not list(state.glob(".*partial"))
    old = sqlite3.connect(backups[0])
    assert old.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0] == "7"
    assert old.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name = 'doc_links'"
    ).fetchone()[0] == 0
    assert old.execute("SELECT COUNT(*) FROM docs").fetchone()[0] == 3
    old.close()
    events = _events(state)
    assert [e["payload"] for e in events] == [
        {"from": 7, "to": 8, "backup": str(backups[0])}
    ]

    # a second open of the v8 database is a complete no-op
    connect(tmp_path, state).close()
    connect_readonly(tmp_path, state).close()
    assert _backups(state) == backups
    assert len(_events(state)) == 1


def test_fresh_workspace_has_doc_links_and_no_backup_or_event(tmp_path):
    state = _state(tmp_path)
    assert _backups(state) == [] and _events(state) == []
    conn = connect(tmp_path, state)
    assert doc_links.has_table(conn)
    assert conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0] == "8"
    conn.close()


def test_migration_is_one_transaction_and_rolls_back_whole(tmp_path, monkeypatch):
    state = tmp_path / ".expnote"
    db_path = _v7_database(state)
    _put_docs(db_path, V7_DOCS)

    def boom(_conn):
        raise RuntimeError("backfill failed")

    monkeypatch.setattr(doc_links, "rebuild_all", boom)
    with pytest.raises(RuntimeError, match="backfill failed"):
        connect(tmp_path, state)
    check = sqlite3.connect(db_path)
    assert check.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()[0] == "7"
    assert check.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name = 'doc_links'"
    ).fetchone()[0] == 0  # not even the table survives
    check.close()


# ---- 2. read-only contract ---------------------------------------------------


def test_connect_readonly_upgrades_a_v7_database_then_reopens_read_only(tmp_path):
    state = tmp_path / ".expnote"
    _put_docs(_v7_database(state), V7_DOCS)

    conn = connect_readonly(tmp_path, state)
    try:
        assert doc_links.has_table(conn)
        assert conn.execute("SELECT COUNT(*) FROM doc_links").fetchone()[0] == 6
        with pytest.raises(sqlite3.OperationalError):  # still a read-only handle
            conn.execute("DELETE FROM doc_links")
    finally:
        conn.close()
    assert len(_backups(state)) == 1
    assert [e["payload"]["from"] for e in _events(state)] == [7]


def test_never_migrate_leaves_a_v7_database_byte_identical_and_degrades(tmp_path):
    folder = default_workspace_dir("w7")
    db_path = _v7_database(folder)
    _put_docs(db_path, V7_DOCS)
    before = _digest(db_path)

    with never_migrate():
        conn, _path = open_workspace("w7")
        try:
            assert not doc_links.has_table(conn)
            # no table: parsed on the fly from the bodies, nothing written
            out = doc_links.doc_outgoing_links(conn, "d1")
            got = [(x["target_raw"], x["target_id"], x["resolution"]) for x in out]
            assert got == [
                ("d2", "d2", "ok"), ("Beta", "d2", "title"),
                ("PLAN-0001", None, "missing"), ("Gone", None, "missing"),
                ("Beta", "d2", "title"),
            ]  # fmt: skip
            assert [b["src_doc_id"] for b in doc_links.doc_backlinks(conn, "d1")] == [
                "d2"
            ]  # the soft-deleted d3 is not a source
        finally:
            conn.close()
    assert _digest(db_path) == before
    assert _backups(folder) == [] and _events(folder) == []

    # outside never_migrate the same open upgrades it (with a backup)
    conn, _path = open_workspace("w7")
    assert doc_links.has_table(conn)
    conn.close()
    assert len(_backups(folder)) == 1


def test_a_newer_schema_is_refused_even_when_never_migrating(tmp_path):
    folder = default_workspace_dir("w9")
    db_path = _v7_database(folder)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE meta SET value = '9' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    before = _digest(db_path)

    with pytest.raises(DatabaseSchemaError, match="schema version 9"):
        connect_readonly_strict(folder, folder)
    with pytest.raises(DatabaseSchemaError, match="schema version 9"):
        connect_readonly(folder, folder)
    with pytest.raises(DatabaseSchemaError, match="schema version 9"):
        connect(folder, folder)
    with never_migrate(), pytest.raises(OSError, match="schema version 9"):
        open_workspace("w9")
    assert _digest(db_path) == before


# ---- 3. lifecycle: every change is re-resolved in its own transaction ----------------


def _insert_doc(conn, ident, title, body="", *, deleted=False):
    conn.execute(
        "INSERT INTO docs(id, collection_id, title, body, created_at, updated_at, "
        "deleted_at) VALUES(?, 'default', ?, ?, ?, ?, ?)",
        (ident, title, body, STAMP, STAMP, STAMP if deleted else None),
    )
    doc_links.doc_changed(conn, ident)
    conn.commit()


def _resolution(conn, src="a"):
    return _rows(
        conn,
        "SELECT target_raw, target_kind, target_id, resolution FROM doc_links "
        "WHERE src_doc_id = ? ORDER BY line_no, position",
        src,
    )


def test_lifecycle_forward_link_duplicates_rename_delete_restore(tmp_path):
    state = _state(tmp_path)
    conn = connect(tmp_path, state)
    _insert_doc(conn, "a", "Source", "See [[Target Doc]].")
    assert _resolution(conn) == [("Target Doc", None, None, "missing")]

    # the target is created later: the forward link resolves by title
    _insert_doc(conn, "b", "Target Doc", "text")
    assert _resolution(conn) == [("Target Doc", "doc", "b", "title")]
    assert [x["src_doc_id"] for x in doc_links.doc_backlinks(conn, "b")] == ["a"]

    # a second doc with the same title (any case): ambiguous, nothing picked
    _insert_doc(conn, "c", "target doc", "text")
    assert _resolution(conn) == [("Target Doc", None, None, "ambiguous")]
    link = doc_links.doc_outgoing_links(conn, "a")[0]
    assert link["resolution"] == "ambiguous"
    assert link["candidates"] == [
        {"id": "b", "title": "Target Doc"},
        {"id": "c", "title": "target doc"},
    ]
    assert doc_links.doc_backlinks(conn, "b") == []
    assert doc_links.doc_backlinks(conn, "c") == []

    # the duplicate is renamed away: the first one is unique again
    conn.execute("UPDATE docs SET title = 'Other' WHERE id = 'c'")
    doc_links.doc_changed(conn, "c", old_title="target doc")
    conn.commit()
    assert _resolution(conn) == [("Target Doc", "doc", "b", "title")]

    # the target is renamed: the old title goes missing, the new one is live
    _insert_doc(conn, "d", "Pointer", "Now [[Renamed Doc]] and [[Target Doc]].")
    conn.execute("UPDATE docs SET title = 'Renamed Doc' WHERE id = 'b'")
    doc_links.doc_changed(conn, "b", old_title="Target Doc")
    conn.commit()
    assert _resolution(conn, "a") == [("Target Doc", None, None, "missing")]
    assert _resolution(conn, "d") == [
        ("Renamed Doc", "doc", "b", "title"),
        ("Target Doc", None, None, "missing"),
    ]
    assert doc_links.doc_backlinks(conn, "b")[0]["src_doc_id"] == "d"

    # soft-deleted: the link goes missing and leaves the backlinks
    conn.execute("UPDATE docs SET deleted_at = ? WHERE id = 'b'", (STAMP,))
    doc_links.doc_changed(conn, "b", old_title="Renamed Doc")
    conn.commit()
    assert _resolution(conn, "d")[0] == ("Renamed Doc", None, None, "missing")
    assert doc_links.doc_backlinks(conn, "b") == []

    # restored: it is a title match again and is back in the backlinks
    conn.execute("UPDATE docs SET deleted_at = NULL WHERE id = 'b'")
    doc_links.doc_changed(conn, "b", old_title="Renamed Doc")
    conn.commit()
    assert _resolution(conn, "d")[0] == ("Renamed Doc", "doc", "b", "title")
    assert [x["src_doc_id"] for x in doc_links.doc_backlinks(conn, "b")] == ["d"]

    # a soft-deleted source leaves the active view and the backlinks, and comes
    # back with its links on restore
    conn.execute("UPDATE docs SET deleted_at = ? WHERE id = 'd'", (STAMP,))
    doc_links.doc_changed(conn, "d")
    conn.commit()
    assert _rows(conn, "SELECT DISTINCT src_doc_id FROM v_active_doc_links") == [
        ("a",)
    ]
    assert doc_links.doc_backlinks(conn, "b") == []
    assert _resolution(conn, "d")  # the rows are kept
    conn.execute("UPDATE docs SET deleted_at = NULL WHERE id = 'd'")
    doc_links.doc_changed(conn, "d")
    conn.commit()
    active = {r[0] for r in conn.execute("SELECT src_doc_id FROM v_active_doc_links")}
    assert "d" in active
    assert [x["src_doc_id"] for x in doc_links.doc_backlinks(conn, "b")] == ["d"]
    conn.close()


def test_ids_runs_benchmarks_collections_and_a_rolled_back_change(tmp_path):
    state = _state(tmp_path)
    _doc_add(
        state, "a", "Source",
        "[[run-1]] [[bench-1]] [[col-1]] [[Source]] [[run-1\\|Pipe label]]",
    )  # fmt: skip
    conn = connect(tmp_path, state)
    assert {r[0]: r[3] for r in _resolution(conn)} == {
        "run-1": "missing", "bench-1": "missing", "col-1": "missing", "Source": "title",
    }  # fmt: skip
    conn.close()

    assert _cli(state, "collection", "add", "--collection-id", "col-1",
                "--title", "C").exit_code == 0  # fmt: skip
    assert _cli(state, "benchmark", "add", "--benchmark-id", "bench-1",
                "--title", "B").exit_code == 0  # fmt: skip
    assert _cli(state, "topic", "add", "T", "--collection-id", "default").exit_code == 0
    assert _cli(state, "run", "add", "--run-id", "run-1", "--topic", "T",
                "--purpose", "p").exit_code == 0  # fmt: skip
    conn = connect(tmp_path, state)
    found = {r[0]: (r[1], r[2], r[3]) for r in _resolution(conn)}
    assert found["run-1"] == ("run", "run-1", "ok")
    assert found["bench-1"] == ("benchmark", "bench-1", "ok")
    assert found["col-1"] == ("collection", "col-1", "ok")
    assert [r for r in _resolution(conn) if r[0] == "run-1"] == [
        ("run-1", "run", "run-1", "ok")
    ] * 2  # `[[run-1\|Pipe label]]` keeps its target
    link = [x for x in doc_links.doc_outgoing_links(conn, "a") if x["label"]][0]
    assert (link["target_raw"], link["label"]) == ("run-1", "Pipe label")
    conn.close()

    assert _cli(state, "run", "delete", "run-1").exit_code == 0
    assert _cli(state, "benchmark", "delete", "bench-1").exit_code == 0
    assert _cli(state, "collection", "delete", "col-1").exit_code == 0
    conn = connect(tmp_path, state)
    assert {r[0]: r[3] for r in _resolution(conn)} == {
        "run-1": "missing", "bench-1": "missing", "col-1": "missing", "Source": "title",
    }  # fmt: skip
    conn.close()

    assert _cli(state, "run", "rename", "run-9", "run-2").exit_code != 0  # unknown run
    # a change that rolls back leaves the links as they were
    conn = connect(tmp_path, state)
    before = _rows(conn, "SELECT * FROM doc_links ORDER BY id")
    conn.execute("UPDATE docs SET body = 'nothing' WHERE id = 'a'")
    doc_links.doc_changed(conn, "a")
    assert _rows(
        conn, "SELECT COUNT(*) FROM doc_links WHERE src_doc_id = 'a'"
    ) == [(0,)]
    conn.rollback()
    assert _rows(conn, "SELECT * FROM doc_links ORDER BY id") == before
    conn.close()


def test_run_rename_moves_links_with_the_id(tmp_path):
    state = _state(tmp_path)
    assert _cli(state, "topic", "add", "T", "--collection-id", "default").exit_code == 0
    assert _cli(state, "run", "add", "--run-id", "run-old", "--topic", "T",
                "--purpose", "p").exit_code == 0  # fmt: skip
    _doc_add(state, "a", "Source", "[[run-old]] and [[run-new]]")
    assert _cli(state, "run", "rename", "run-old", "run-new").exit_code == 0
    conn = connect(tmp_path, state)
    # the link that named the old id followed the rename (tests/test_link_rewrite.py)
    assert _resolution(conn) == [
        ("run-new", "run", "run-new", "ok"),
        ("run-new", "run", "run-new", "ok"),
    ]
    conn.close()


def test_cli_doc_writes_keep_links_in_step(tmp_path):
    state = _state(tmp_path)
    _doc_add(state, "a", "Source", "Cites [[Later Doc]].")
    _doc_add(state, "b", "Later Doc", "No links.")
    out = _cli(state, "doc", "links", "b", "--json")
    assert out.exit_code == 0, out.output
    data = json.loads(out.output)
    assert data["doc_id"] == "b" and data["links"] == []
    assert data["backlinks"] == [
        {"src_doc_id": "a", "title": "Source", "line_no": 1,
         "raw": "Later Doc", "section": "", "label": ""}
    ]  # fmt: skip
    upd = _cli(state, "doc", "update", "a", "--append-body", "Also [[b#Sec|see]].")
    assert upd.exit_code == 0, upd.output
    data = json.loads(_cli(state, "doc", "links", "a", "--json").output)
    assert [(x["raw"], x["resolution"], x["line_no"]) for x in data["links"]] == [
        ("Later Doc", "title", 1), ("b#Sec|see", "ok", 3),
    ]  # fmt: skip
    assert len(json.loads(_cli(state, "doc", "links", "b", "--json").output)[
        "backlinks"
    ]) == 2
    renamed = _cli(state, "doc", "update", "b", "--title", "New Name")
    assert renamed.exit_code == 0
    data = json.loads(_cli(state, "doc", "links", "a", "--json").output)
    # the title link followed the new title; the id link never needed to
    assert [(x["raw"], x["resolution"]) for x in data["links"]] == [
        ("New Name", "title"), ("b#Sec|see", "ok"),
    ]  # fmt: skip
    assert _cli(state, "doc", "delete", "b").exit_code == 0
    data = json.loads(_cli(state, "doc", "links", "a", "--json").output)
    assert [x["resolution"] for x in data["links"]] == ["missing", "missing"]
    # text form
    text = _cli(state, "doc", "links", "a")
    assert text.exit_code == 0 and "Links:" in text.output
    assert "Referenced by:" in text.output
    assert _cli(state, "doc", "links", "nope").exit_code != 0
    # the audit trail: one entry per mutating command, and one for the document
    # whose links the retitle rewrote
    kinds = [e["payload"]["id"] for e in _events(state, "doc.update")]
    assert kinds == ["a", "b", "a"]


# ---- 4. the standalone web UI (no research project) ---------------------------------


@pytest.fixture
def web(tmp_path):
    state = _state(tmp_path)
    _doc_add(
        state, "d1", "Alpha",
        "Id [[d2]], title [[Beta Title]], cjk [[文档标题]], twice [[Dup]], "
        "gone [[nothing here]], section [[d2#Part|shown]], run [[r1]]. "
        "![[figure.png]] `[[in-code]]`",
    )  # fmt: skip
    _doc_add(state, "d2", "Beta Title", "Links back to [[Alpha]].")
    _doc_add(state, "d3", "文档标题", "Plain.")
    _doc_add(state, "d4", "Dup", "One.")
    _doc_add(state, "d5", "dup", "Two.")
    client = TestClient(
        create_app(tmp_path, state_dir=state, research=False),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    return client, {"X-Expnote-Token": token}, state


def test_standalone_doc_page_renders_workspace_links_and_lists_them(web):
    client, _headers, _state = web
    data = client.get("/api/docs/d1").json()
    html = data["body_html"]
    assert 'href="/#/doc/d2"' in html and 'data-ref="d2"' in html
    assert re.search(r'<a [^>]*href="/#/doc/d2"[^>]*>Beta Title</a>', html)
    assert re.search(r'<a [^>]*href="/#/doc/d3"[^>]*>文档标题</a>', html)
    assert re.search(r'<a [^>]*data-section="Part"[^>]*>shown</a>', html)
    # ambiguous: no link, a marked span that names how many candidates
    assert re.search(
        r'<span class="wl ambiguous" title="2 candidates: d4, d5">Dup</span>', html
    )
    assert 'href="/#/doc/d4"' not in html and 'href="/#/doc/d5"' not in html
    # missing: plain text, no brackets, no broken anchor
    assert "nothing here" in html
    assert "[[" not in html.replace("<code>[[in-code]]</code>", "")
    assert not re.search(r'<a [^>]*>nothing here</a>', html)
    assert "style=" not in html and "onclick" not in html
    assert "<code>[[in-code]]</code>" in html  # code stays text, never a link

    by_raw = {}
    for link in data["links"]:
        by_raw.setdefault(link["raw"], link)
    assert by_raw["d2"]["resolution"] == "ok"
    assert by_raw["Beta Title"]["resolution"] == "title"
    assert by_raw["Dup"]["resolution"] == "ambiguous"
    assert [c["id"] for c in by_raw["Dup"]["candidates"]] == ["d4", "d5"]
    assert by_raw["nothing here"]["resolution"] == "missing"
    assert by_raw["d2#Part|shown"]["section"] == "Part"

    other = client.get("/api/docs/d2").json()
    assert other["backlinks"] == [
        {"src_doc_id": "d1", "title": "Alpha", "line_no": 1, "raw": raw,
         "section": section, "label": label}
        for raw, section, label in (
            ("d2", "", ""), ("Beta Title", "", ""), ("d2#Part|shown", "Part", "shown"),
        )
    ]  # fmt: skip
    assert client.get("/api/docs/d1").json()["backlinks"][0]["src_doc_id"] == "d2"


def test_patch_updates_doc_links_atomically_and_the_page_follows(web):
    client, headers, state = web
    detail = client.get("/api/docs/d1").json()
    patched = client.patch(
        "/api/docs/d1", headers=headers,
        json={"expected_updated_at": detail["updated_at"],
              "body": "Only [[d3]] now.\n\nAnd [[Alpha]] itself."},
    )  # fmt: skip
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert [(x["raw"], x["resolution"]) for x in body["links"]] == [
        ("d3", "ok"), ("Alpha", "title"),
    ]  # fmt: skip
    assert 'href="/#/doc/d3"' in body["body_html"]
    assert client.get("/api/docs/d2").json()["backlinks"] == []  # d1 stopped linking
    back = client.get("/api/docs/d3").json()["backlinks"]
    assert [b["src_doc_id"] for b in back] == ["d1"]
    # a title change moves who links to it (in the same request)
    detail = client.get("/api/docs/d3").json()
    again = client.patch(
        "/api/docs/d3", headers=headers,
        json={"expected_updated_at": detail["updated_at"], "title": "Renamed"},
    )  # fmt: skip
    assert again.status_code == 200
    conn = connect(state.parent, state)
    assert _rows(
        conn, "SELECT target_raw, resolution FROM doc_links WHERE src_doc_id = 'd1'"
    ) == [("d3", "ok"), ("Alpha", "title")]
    conn.close()
    # the body-only edit route keeps links in step too
    base = "/api/research/workspaces/current/documents/runs_doc/d2"
    current = client.get("/api/docs/d2").json()
    text = "Now cites [[Renamed]]."
    put = client.put(
        f"{base}/body", headers=headers,
        json={"mode": "new-version", "body": text,
              "expectedSha256": hashlib.sha256(current["body"].encode()).hexdigest()},
    )  # fmt: skip
    assert put.status_code == 200, put.text
    assert 'href="/#/doc/d3"' in put.json()["data"]["html"]
    back = client.get("/api/docs/d3").json()["backlinks"]
    assert [b["src_doc_id"] for b in back] == ["d1", "d2"]


def test_the_doc_page_serves_the_links_card_module_and_strings(web):
    client, _headers, _state = web
    page = client.get("/research/runs/doc-page.js")
    assert page.status_code == 200
    js = page.text
    assert "docLinksCard" in js and "wireNavigation" in js
    assert "style=" not in js and "onclick=" not in js
    for locale in ("en", "zh", "mixed"):
        catalog = client.get(f"/assets/i18n-runs-{locale}.js").text
        assert "runs.doc.links.title" in catalog
    assert "ambiguous" in client.get("/research/research.css").text


def test_local_ref_resolver_prefix_linked_workspace_and_routes(tmp_path):
    state = _state(tmp_path)
    _doc_add(state, "a", "Alpha", "x")
    _doc_add(state, "b", "Beta", "x")
    assert _cli(state, "benchmark", "add", "--benchmark-id", "bm", "--title",
                "Bench").exit_code == 0  # fmt: skip
    conn = connect(tmp_path, state)
    own = doc_links.local_ref_resolver(conn, workspace_name="w1")
    assert own("a")["href"] == "/#/doc/a"
    assert own("beta")["ref"] == "b" and own("beta")["resolution"] == "alias"
    assert own("a")["resolution"] == "ok"
    assert own("w1:b")["href"] == "/#/doc/b"  # the workspace being shown, by name
    assert own("w2:b") is None  # another workspace is the research layer's
    assert own("bm")["href"] == "/#/benchmark/bm"
    assert own("nothing") is None
    # a linked (read-only) workspace opens only its runs and docs
    linked = doc_links.local_ref_resolver(conn, ws_key="k1", workspace_name="w1")
    assert linked("b")["href"] == "/#/w/k1/doc/b"
    assert linked("bm") is None and linked("w1:b") is None
    conn.close()


# ---- 5. the research layer reads doc_links, and titles resolve ----------------------


def _w1_docs(state_name="w1"):
    folder = default_workspace_dir(state_name)
    for ident, title, body in (
        ("doc00002", "Analysis two",
         "Plan [[PLAN-900A]], decision [[DSN-0001]], title [[analysis ONE]], "
         "other workspace [[w2:abcd1234]], twin [[Twin]], none [[nothing-at-all]]."),
        ("doc00003", "Twin", "A."),
        ("doc00004", "Twin", "B."),
    ):  # fmt: skip
        result = runner.invoke(
            cli_app,
            ["doc", "add", "--workspace-dir", str(folder), "--doc-id", ident,
             "--collection-id", "default", "--title", title, "--body", body],
        )  # fmt: skip
        assert result.exit_code == 0, result.output
    return folder


def test_xsearch_reads_doc_links_and_keeps_cross_project_resolution(world):  # noqa: F811
    folder = _w1_docs()
    conn = sqlite3.connect(folder / "expnote.sqlite")
    stored = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            "SELECT target_raw, target_kind, resolution FROM doc_links "
            "WHERE src_doc_id = 'doc00002'"
        )
    }
    conn.close()
    assert stored["analysis ONE"] == ("doc", "title")
    assert stored["Twin"] == (None, "ambiguous")
    assert stored["PLAN-900A"] == (None, "missing")  # a plan is not a workspace thing

    x_state()
    rows = {
        r["raw"]: r
        for r in x_rows(
            "SELECT * FROM xlinks WHERE src_ns = 'wsdoc' AND src_ref = 'w1:doc00002'"
        )
    }
    titled = rows["analysis ONE"]
    assert (titled["dst_ns"], titled["dst_ref"], titled["resolution"]) == (
        "wsdoc", "w1:doc00001", "alias",
    )  # fmt: skip
    assert rows["Twin"]["resolution"] == "ambiguous" and rows["Twin"]["dst_ns"] is None
    assert rows["nothing-at-all"]["resolution"] == "missing"
    # the project's own references still resolve through the project resolver
    assert (rows["PLAN-900A"]["dst_ns"], rows["PLAN-900A"]["dst_ref"]) == (
        "plan", "PLAN-900A",
    )  # fmt: skip
    assert (rows["DSN-0001"]["dst_ns"], rows["DSN-0001"]["dst_ref"]) == (
        "decision", "DSN-0001",
    )  # fmt: skip
    assert (rows["w2:abcd1234"]["dst_ns"], rows["w2:abcd1234"]["dst_ref"]) == (
        "run", "w2:abcd1234",
    )  # fmt: skip
    assert all(r["src_line"] >= 3 for r in rows.values())  # `# title` + blank first

    # doc_links is the single source: a row removed there is gone from the index
    conn = sqlite3.connect(folder / "expnote.sqlite")
    conn.execute("DELETE FROM doc_links WHERE raw = 'Twin'")
    conn.commit()
    conn.close()
    x_state()
    again = {
        r["raw"]
        for r in x_rows(
            "SELECT raw FROM xlinks WHERE src_ns = 'wsdoc' AND src_ref = 'w1:doc00002'"
        )
    }
    assert "Twin" not in again and "analysis ONE" in again


def test_resolve_ref_matches_unique_titles_and_flags_duplicates(world):  # noqa: F811
    _w1_docs()
    with view() as v:
        found = refs.resolve_ref(v, "ANALYSIS one")
        assert (found.ns, found.ref, found.workspace) == ("wsdoc", "doc00001", "w1")
        assert found.resolution == "alias" and found.found
        assert found.title == "Analysis one"
        assert refs.resolve_ref(v, "w1:Analysis one").ref == "doc00001"
        twin = refs.resolve_ref(v, "Twin")
        assert twin.resolution == "ambiguous" and not twin.found
        assert {(c["ref"], c["title"]) for c in twin.candidates} == {
            ("doc00003", "Twin"), ("doc00004", "Twin"),
        }  # fmt: skip
        assert refs.resolve_ref(v, "Twin", workspaces=["w2"]).resolution == "missing"
        # an id still wins over a title
        assert refs.resolve_ref(v, "doc00001").resolution == "ok"
        assert refs.resolve_ref(v, "no such title anywhere").resolution == "missing"


def test_read_only_research_probe_never_upgrades_a_v7_workspace(world):  # noqa: F811
    folder = default_workspace_dir("w2")
    conn = sqlite3.connect(folder / "expnote.sqlite")
    conn.executescript(
        "DROP VIEW v_active_doc_links; DROP TABLE doc_links;"
        "UPDATE meta SET value = '7' WHERE key = 'schema_version';"
    )
    conn.commit()
    conn.close()
    before = {p.name: _digest(p) for p in folder.iterdir() if p.is_file()}
    x_state(full=True)
    with view() as v:
        assert refs.resolve_ref(v, "w2:abcd1234").workspace == "w2"
    assert {p.name: _digest(p) for p in folder.iterdir() if p.is_file()} == before


# ---- review regressions ------------------------------------------------------------


def test_concurrent_v7_migration_creates_single_backup(tmp_path):
    import threading

    state = tmp_path / ".expnote"
    path = _v7_database(state)
    _put_docs(path, V7_DOCS)
    errors: list[BaseException] = []

    def worker():
        try:
            conn = connect(tmp_path, state)
            conn.close()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(_backups(state)) == 1
    assert list(state.glob("*.partial")) == []


def test_doc_links_cli_honors_never_migrate_on_writable_v7(tmp_path):
    state = tmp_path / ".expnote"
    db_file = _v7_database(state)
    _put_docs(db_file, V7_DOCS)
    before = _digest(db_file)
    with never_migrate():
        res = runner.invoke(
            cli_app,
            ["doc", "links", "d1", "--workspace-dir", str(state), "--json"],
        )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["doc_id"] == "d1"
    assert len(data["links"]) >= 1
    assert _digest(db_file) == before
    assert _backups(state) == []


def test_ambiguous_run_doc_id_and_run_variants_render_safely(tmp_path):
    state = _state(tmp_path)
    assert (
        _cli(state, "topic", "add", "T1", "--collection-id", "default").exit_code == 0
    )
    for rid in ("shared1", "run2"):
        assert _cli(
            state, "run", "add", "--run-id", rid, "--topic", "T1", "--purpose", "p"
        ).exit_code == 0
    _doc_add(state, "shared1", "Shared", "body")
    _doc_add(
        state,
        "viewer",
        "Viewer",
        "Ambig [[shared1]] label [[run2|shown]] sec [[run2#s]] "
        "ws [[wsx:run2]] bare [[run2]]",
    )
    app = create_app(tmp_path, state_dir=state, research=False, workspace_name="wsx")
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    body = client.get("/api/docs/viewer").json()
    html = body["body_html"]
    assert '<span class="wl ambiguous"' in html and "shared1</span>" in html
    assert 'data-run-link="shared1"' not in html
    assert ">shown</a>" in html and 'data-run-link="run2"' in html
    assert 'data-section="s"' in html
    assert "wsx:run2</a>" in html


def test_unicode_nfc_and_casefold_title_matching_and_candidates(tmp_path):
    state = _state(tmp_path)
    conn = connect(tmp_path, state)
    try:
        # École and école collide under full Unicode casefold; Café (NFD) matches NFC.
        conn.execute(
            "INSERT INTO docs(id, collection_id, title, body, created_at, updated_at) "
            "VALUES('d1', 'default', 'École', '', ?, ?), "
            "('d2', 'default', 'école', '', ?, ?), "
            "('d3', 'default', 'Cafe\u0301', '', ?, ?), "
            "('src', 'default', 'Src', '[[École]] and [[Caf\u00e9]]', ?, ?)",
            (STAMP, STAMP, STAMP, STAMP, STAMP, STAMP, STAMP, STAMP),
        )
        doc_links.rebuild_all(conn)
        conn.commit()
        links = doc_links.doc_outgoing_links(conn, "src")
        by_raw = {item["raw"]: item for item in links}
        assert by_raw["École"]["resolution"] == "ambiguous"
        assert {c["id"] for c in by_raw["École"]["candidates"]} == {"d1", "d2"}
        assert by_raw["Café"]["resolution"] == "title"
        assert by_raw["Café"]["target_id"] == "d3"
        # Renaming d2 away resolves [[École]] back to d1!
        conn.execute("UPDATE docs SET title = 'Other' WHERE id = 'd2'")
        doc_links.doc_changed(conn, "d2", old_title="école")
        conn.commit()
        after = {i["raw"]: i for i in doc_links.doc_outgoing_links(conn, "src")}
        assert after["École"]["resolution"] == "title"
        assert after["École"]["target_id"] == "d1"
    finally:
        conn.close()


def test_historical_doc_version_and_put_body_project_refs(world):  # noqa: F811
    with view():
        pass  # build research index so typed_refs_for(refresh=False) sees PLAN-900A
    folder = default_workspace_dir("w1")
    app = create_app(world.root, state_dir=folder, research=True, workspace_name="w1")
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    _doc_add(folder, "doca", "Doc A", "")
    _doc_add(folder, "docb", "Doc B", "")
    _doc_add(folder, "maindoc", "Main", "See [[doca]]")
    initial = client.get("/api/docs/maindoc").json()
    # Save v1 via PUT with [[doca]] and project ref [[PLAN-900A]].
    r1 = client.put(
        "/api/research/workspaces/current/documents/runs_doc/maindoc/body",
        json={
            "mode": "new-version",
            "body": "See [[doca]] and [[PLAN-900A]]",
            "expected_updated_at": initial["updated_at"],
        },
        headers=headers,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()["data"]
    assert "PLAN-900A" in d1["html"] and 'data-ref="PLAN-900A"' in d1["html"]
    assert any(i["target_id"] == "doca" for i in d1["links"])
    assert isinstance(d1["backlinks"], list)
    # Save v2 changing link to [[docb]].
    r2 = client.put(
        "/api/research/workspaces/current/documents/runs_doc/maindoc/body",
        json={"mode": "new-version",
            "body": "Now [[docb]]", "expected_updated_at": d1["updatedAt"]},
        headers=headers,
    )
    assert r2.status_code == 200, r2.text
    assert [i["target_id"] for i in r2.json()["data"]["links"]] == ["docb"]
    # Requesting ?version=1 returns v1's outgoing links (doca), not current (docb).
    v1 = client.get("/api/docs/maindoc?version=1").json()
    assert any(i["target_id"] == "doca" for i in v1["links"])
    assert not any(i["target_id"] == "docb" for i in v1["links"])
    cur = client.get("/api/docs/maindoc").json()
    assert [i["target_id"] for i in cur["links"]] == ["docb"]


def test_xsearch_preserves_embed_kind_and_multiline_title_line(world):  # noqa: F811
    folder = default_workspace_dir("w1")
    conn = sqlite3.connect(folder / "expnote.sqlite")
    conn.execute(
        "INSERT INTO docs(id, collection_id, title, body, created_at, updated_at) "
        "VALUES('docml', 'c1', 'First\nSecond', 'Embed ![[doc00001]]', ?, ?)",
        (STAMP, STAMP),
    )
    doc_links.doc_changed(conn, "docml")
    conn.commit()
    conn.close()
    x_state(full=True)
    rows = x_rows(
        "SELECT raw, kind, src_line, dst_ns, dst_ref FROM xlinks "
        "WHERE src_ns = 'wsdoc' AND src_ref = 'w1:docml'"
    )
    assert len(rows) == 1
    assert rows[0]["kind"] == "embed"
    assert rows[0]["src_line"] == 4
    assert (rows[0]["dst_ns"], rows[0]["dst_ref"]) == ("wsdoc", "w1:doc00001")

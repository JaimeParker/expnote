"""`expnote project carrier --to sqlite`: dry run, user-only apply, relink of
registered docs, revisions import, retire and restore."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from writekit import audit_records, invoke, registered_vault, run

from expnote.research import discuss_cli
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.document_model import load_document
from expnote.research.registry import load_registry, open_project
from expnote.research.view import open_view
from expnote.research.writeback import project_state_dir

PID = "mockid"
PLAN_REL = "plans/PLAN-900A--demo.md"
REVISION_TEXT = "---\ntype: plan\nid: PLAN-OLD\n---\n# Old revision\n"


def _sha(text: str | bytes) -> str:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(raw).hexdigest()


def _interactive(monkeypatch, value: bool = True) -> None:
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: value)


def _carrier(*args, input_text: str | None = None, as_json: bool = True):
    from typer.testing import CliRunner

    from expnote.cli import app

    argv = ["project", "carrier", *args]
    if as_json:
        argv.append("--json")
    result = CliRunner().invoke(app, argv, input=input_text)
    import json

    body = json.loads(result.stdout) if result.stdout.strip() else {}
    body["_exit"] = result.exit_code
    return body


def _registered_world(tmp_path):
    """A vault project whose plan is already a registered doc with one
    published annotation, plus one stored revision file."""
    root, proj = registered_vault(tmp_path)
    with open_view(PID) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        with AnnotationStore.open(PID) as store, store.transaction():
            ann = plan.create_annotation(
                store,
                body="keep me",
                anchor={"exact": "问题"},
                expected_sha256=plan.body_sha256(),
            )
            doc_id = ann["doc_id"]
    revisions = project_state_dir(PID) / "revisions"
    revisions.mkdir(parents=True, exist_ok=True)
    (revisions / f"{_sha(REVISION_TEXT)}.md").write_text(
        REVISION_TEXT, encoding="utf-8"
    )
    return root, proj, doc_id


def _db_rows(sql: str, args=()):
    conn = sqlite3.connect(store_path(PID))
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def test_dry_run_is_deterministic_and_changes_nothing(tmp_path):
    root, proj, _doc = _registered_world(tmp_path)
    before = (proj / PLAN_REL).read_bytes()
    first = _carrier("--to", "sqlite")
    second = _carrier("--to", "sqlite")
    assert first["_exit"] == 4 and second["_exit"] == 4
    assert first["data"]["planHash"] == second["data"]["planHash"]
    assert first["data"]["dryRun"] is True and first["data"]["applied"] is False
    assert first["data"]["preflight"]["checkFails"] == 0
    kinds = {d["kind"] for d in first["data"]["documents"]}
    assert kinds == {"plan", "evidence", "result"}
    actions = {d["slug"]: d["action"] for d in first["data"]["documents"]}
    assert actions["PLAN-900A--demo"] == "relink"
    assert actions["RES--PLAN-900A 判读"] == "create"
    assert first["data"]["revisions"] == 1
    assert load_registry().projects[PID].carrier == "file"
    assert (proj / PLAN_REL).read_bytes() == before
    narrowed = _carrier("--to", "sqlite", "--kind", "res")
    assert [d["kind"] for d in narrowed["data"]["documents"]] == ["result"]
    assert narrowed["data"]["planHash"] != first["data"]["planHash"]


def test_apply_is_user_only(tmp_path, monkeypatch):
    _registered_world(tmp_path)
    plan = _carrier("--to", "sqlite")["data"]["planHash"]
    refused = _carrier("--to", "sqlite", "--apply", "--expected-plan-hash", plan)
    assert refused["_exit"] == 5 and refused["error"]["code"] == "USER_ONLY"
    _interactive(monkeypatch)
    wrong = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", plan,
        input_text="not-the-id\n",
    )  # fmt: skip
    assert wrong["_exit"] == 5 and wrong["error"]["code"] == "NOT_CONFIRMED"
    stale = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", "0" * 64,
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert stale["_exit"] == 5 and stale["error"]["code"] == "CONFLICT"
    assert load_registry().projects[PID].carrier == "file"
    assert _db_rows("SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'") == [
        (0,)
    ]
    for args in (("--retire-files",), ("--restore",)):
        _interactive(monkeypatch, False)
        body = _carrier(*args, "--apply")
        assert body["_exit"] == 5 and body["error"]["code"] == "USER_ONLY"


def test_apply_retire_restore_roundtrip(tmp_path, monkeypatch):
    root, proj, doc_id = _registered_world(tmp_path)
    originals = {p.relative_to(proj): p.read_bytes() for p in proj.rglob("*.md")}
    versions_before = _db_rows(
        "SELECT COUNT(*) FROM doc_versions WHERE doc_id=?", (doc_id,)
    )[0][0]
    plan = _carrier("--to", "sqlite")["data"]["planHash"]
    _interactive(monkeypatch)
    done = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", plan,
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert done["_exit"] == 0, done
    data = done["data"]
    assert data["applied"] is True and data["carrier"] == "sqlite"
    assert data["revisionsImported"] == 1
    by_slug = {d["slug"]: d for d in data["documents"]}
    assert by_slug["PLAN-900A--demo"]["docId"] == doc_id
    backup = Path(data["backup"])
    assert backup.parent == project_state_dir(PID) / "backups"
    assert (backup / "annotations.sqlite").is_file()
    assert (backup / "projects.toml").is_file()
    assert (backup / "files" / "10 Projects/Demo" / PLAN_REL).is_file()

    # The relinked doc kept its id, annotations and history; one version added.
    assert _db_rows(
        "SELECT carrier FROM discussion_docs WHERE doc_id=?", (doc_id,)
    ) == [("sqlite",)]
    assert _db_rows("SELECT COUNT(*) FROM annotations WHERE doc_id=?", (doc_id,)) == [
        (1,)
    ]
    sources = _db_rows(
        "SELECT source FROM doc_versions WHERE doc_id=? ORDER BY version_seq",
        (doc_id,),
    )
    assert len(sources) == versions_before + 1 and sources[-1] == ("migration",)
    # Every stored text hashes to the original bytes; the revision came along.
    for item in data["documents"]:
        stored = _db_rows(
            "SELECT body FROM doc_texts WHERE sha256=?", (item["sha256"],)
        )
        assert stored and _sha(stored[0][0]) == item["sha256"]
    assert _db_rows(
        "SELECT COUNT(*) FROM doc_texts WHERE sha256=?", (_sha(REVISION_TEXT),)
    ) == [(1,)]
    # Registry, audit and originals.
    assert load_registry().projects[PID].carrier == "sqlite"
    assert any(r["payload"].get("op") == "carrier-migrate" for r in audit_records(PID))
    assert {
        p.relative_to(proj): p.read_bytes() for p in proj.rglob("*.md")
    } == originals

    # The index serves the stored copies once: no doubles, no FAIL.
    plans = run("plan", "list")["data"]
    assert sum(1 for p in plans["plans"] if p["id"] == "PLAN-900A") == 1
    assert not [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]
    assert run("read", "PLAN-900A")["_exit"] == 0

    # Retire: the originals move into the backup.
    again = _carrier("--to", "sqlite")
    assert again["data"].get("nothingToDo") is True
    _interactive(monkeypatch, False)
    refused = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert refused["error"]["code"] == "USER_ONLY"
    _interactive(monkeypatch)
    retired = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert retired["_exit"] == 0, retired
    assert len(retired["data"]["retired"]) == len(by_slug)
    assert not (proj / PLAN_REL).exists()
    assert (backup / "retired" / "10 Projects/Demo" / PLAN_REL).is_file()
    assert run("read", "PLAN-900A")["_exit"] == 0
    assert not [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]

    # Restore: files, store and registry go back.
    restored = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert restored["_exit"] == 0, restored
    assert (proj / PLAN_REL).read_bytes() == originals[Path(PLAN_REL)]
    assert load_registry().projects[PID].carrier == "file"
    assert _db_rows("SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'") == [
        (0,)
    ]
    assert _db_rows("SELECT COUNT(*) FROM annotations WHERE doc_id=?", (doc_id,)) == [
        (1,)
    ]
    assert {
        p.relative_to(proj): p.read_bytes() for p in proj.rglob("*.md")
    } == originals
    assert not [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]
    assert open_project(PID).entry.carrier == "file"


def test_refuses_unclean_or_unsupported_projects(tmp_path):
    root, proj, _doc = _registered_world(tmp_path)
    (proj / "plans" / "PLAN-900A--demo (conflict copy).md").write_text(
        "x", encoding="utf-8"
    )
    body = _carrier("--to", "sqlite")
    assert body["_exit"] == 5
    assert body["error"]["code"] in ("CARRIER_CHECK_FAILS", "CARRIER_SYNC_CONFLICTS")
    assert _carrier("--to", "nowhere")["_exit"] == 2
    assert _carrier()["_exit"] == 2
    assert _carrier("--to", "sqlite", "--kind", "bogus")["_exit"] == 2
    assert _carrier("--restore", "--to", "sqlite")["_exit"] == 2
    assert invoke("project", "carrier", "--help").exit_code == 0


def test_managed_project_is_refused(tmp_path):
    assert invoke("project", "init", "demo-standalone", "--apply").exit_code == 0
    body = _carrier("--project", "demo-standalone", "--to", "sqlite")
    assert body["_exit"] == 2
    assert body["error"]["code"] == "CARRIER_UNSUPPORTED_LAYOUT"


@pytest.fixture(autouse=True)
def _no_tty(monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: False)

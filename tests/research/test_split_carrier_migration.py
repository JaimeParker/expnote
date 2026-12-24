"""`project carrier --to sqlite` on a split-layout project: the workflow state in
decisions.sqlite, the stored revisions and the vault/@research roots survive the
migration, the retirement and the restore."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_write_commands import confirm
from writekit import run

from expnote.research import discuss_cli
from expnote.research.annotation_store import AnnotationStore
from expnote.research.registry import load_registry
from expnote.research.view import open_view
from expnote.research.workflow import revision_text
from expnote.research.writeback import project_state_dir

PLAN = "PLAN-001"


def ok(*args):
    response = run(*args, "--apply")
    assert response["_exit"] == 0, response
    return response["data"]


def _carrier(*args, confirm_id=None):
    from typer.testing import CliRunner

    from expnote.cli import app

    result = CliRunner().invoke(
        app, ["project", "carrier", *args, "--json"], input=f"{confirm_id}\n"
    )
    body = json.loads(result.stdout) if result.stdout.strip() else {}
    body["_exit"] = result.exit_code
    return body


@pytest.fixture(autouse=True)
def _tty(monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)


def _split_world(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    project = vault / "Study"
    project.mkdir()
    ok("project", "init", "--project-dir", project, "--layout", "split")
    ok("new", "plan", "--id", PLAN, "--title", "Comparison")
    ok("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    made = ok(
        "decision", "new", "--scope", "research", "--title", "Approve", "--layer",
        "research", "--decided", "Run it.", "--reason", "Verify", "--plans", PLAN,
    )  # fmt: skip
    flow = tmp_path / "plan.json"
    flow.write_text(
        json.dumps(
            {
                "deliverables": [
                    {
                        "id": "comparison",
                        "question": "Does it hold?",
                        "files": ["curve"],
                        "criteria": "Use the plotted return",
                        "review": "agent",
                    }
                ]
            }
        )
    )
    ok("plan", "submit", PLAN, "--decision", made["id"], "--workflow", str(flow))
    assert confirm(made["id"])["_exit"] == 0
    return project, made["id"]


def _workflow_state(project_id):
    with open_view(project_id) as view:
        resolved = view.context.resolved
        state = json.loads(json.dumps(view.cache["workflow"][PLAN], default=str))
        return state, str(resolved.vault_root), str(resolved.research_dir)


def _sqlite_state(path):
    with closing(sqlite3.connect(path)) as conn:
        return {
            t: conn.execute(f"SELECT * FROM {t} ORDER BY 1,2").fetchall()
            for (t,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        }


def test_split_project_migrates_retires_and_restores_with_its_workflow(tmp_path):
    project, decision = _split_world(tmp_path)
    with open_view() as view:
        pid = view.project_id
    state_before, vault_root, research_dir = _workflow_state(pid)
    assert state_before["fields"]["status"] == "approved"
    revision = state_before["revision"]
    pinned = revision_text(pid, revision)
    state_dir = project_state_dir(pid)
    decisions_before = _sqlite_state(state_dir / "decisions.sqlite")
    plan_files = sorted(p.name for p in (project / "plans").glob("*.md"))
    assert plan_files

    dry = _carrier("--to", "sqlite")
    assert dry["_exit"] == 4, dry
    done = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", dry["data"]["planHash"],
        confirm_id=pid,
    )  # fmt: skip
    assert done["_exit"] == 0, done
    assert load_registry().projects[pid].carrier == "sqlite"

    # The workflow overlay, the revision and both roots are unchanged.
    state_after, vault_after, research_after = _workflow_state(pid)
    assert state_after == state_before
    assert (vault_after, research_after) == (vault_root, research_dir)
    assert revision_text(pid, revision) == pinned
    assert _sqlite_state(state_dir / "decisions.sqlite") == decisions_before
    assert run("read", PLAN)["_exit"] == 0
    assert not [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]
    # The lifecycle goes on against the carried plan.
    made = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "S1")
    assert made["created"][0]["path"].endswith("@docs/PLAN-001-S1.md")
    with AnnotationStore.open(pid) as store:
        assert store.conn.execute(
            "SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'"
        ).fetchone()[0] >= 2  # fmt: skip

    # Retire the originals, then restore: files, stores and registry go back.
    retired = _carrier("--retire-files", "--apply", confirm_id=pid)
    assert retired["_exit"] == 0, retired
    assert not [p.name for p in (project / "plans").glob("*.md")]
    restored = _carrier("--restore", "--apply", confirm_id=pid)
    assert restored["_exit"] == 0, restored
    assert sorted(p.name for p in (project / "plans").glob("*.md")) == plan_files
    assert load_registry().projects[pid].carrier == "file"
    state_back, vault_back, research_back = _workflow_state(pid)
    assert state_back == state_before
    assert (vault_back, research_back) == (vault_root, research_dir)
    assert revision_text(pid, revision) == pinned
    assert _sqlite_state(state_dir / "decisions.sqlite") == decisions_before
    assert not [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]


# ---- a project converted by `project migrate-layout` ------------------------------


def _converted_world(tmp_path, monkeypatch):
    """A vault project converted by `project migrate-layout` (its finished
    `split-backup/journal.json` stays), then a plan, an execution and an evidence
    note kept in the `@research` root, with an evidence receipt registered."""
    from expnote.research import lifecycle
    from expnote.research.runs import RunRow, RunsJoin

    def runs(_workspaces, ids):
        rows = [RunRow(k, "study", "replication", "running", "", "") for k in ids]
        return RunsJoin(rows, [], {}, [])

    monkeypatch.setattr(lifecycle, "join_runs", runs)
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    project = vault / "Study"
    (project / "images").mkdir(parents=True)
    ok("project", "init", "--project-dir", project, "--images-dir", project / "images")
    converted = run("project", "migrate-layout", "study", "--apply")
    assert converted["_exit"] == 0, converted
    with open_view() as view:
        pid = view.project_id
        assert view.context.entry.layout == "split"
    with AnnotationStore.open(pid):
        pass
    ok("new", "plan", "--id", PLAN, "--title", "Comparison")
    made = ok(
        "decision", "new", "--scope", "research", "--title", "Approve", "--layer",
        "research", "--decided", "Run it.", "--reason", "Verify", "--plans", PLAN,
    )  # fmt: skip
    ok("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    contract = {
        "deliverables": [
            {
                "id": "comparison",
                "question": "Does it hold?",
                "files": ["curve"],
                "criteria": "Use the plotted return",
                "review": "agent",
            }
        ]
    }
    spec = tmp_path / "plan.json"
    spec.write_text(json.dumps(contract))
    ok("plan", "submit", PLAN, "--decision", made["id"], "--workflow", str(spec))
    assert confirm(made["id"])["_exit"] == 0
    stage = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "S1")
    exec_id, exec_path = stage["id"], Path(stage["created"][0]["absPath"])
    with open_view() as view:
        heading = f"## {view.profile.heading_rules}"
    protocol = heading + "\n\nUse the approved protocol."
    exec_path.write_text(exec_path.read_text().replace(heading, protocol))
    ok("exec", "freeze", exec_id, "--rules-decision", made["id"])
    stages = tmp_path / "stages.json"
    stages.write_text(json.dumps({exec_id: {"deliverables": ["comparison"]}}))
    ok("plan", "checklist", PLAN, "--from-file", str(stages))
    ok("plan", "advance", PLAN, "--to", "running")
    ok("exec", "advance", exec_id, "--to", "running", "--run", "current-run")
    created = ok("new", "ev", "--plan", PLAN, "--exec", exec_id, "--title", "Curve")
    evidence = Path(created["created"][0]["absPath"])
    with open_view() as view:
        note = next(n for n in view.snapshot.notes if n.path == evidence)
        ident = note.get("record_id")
        artifact = view.context.resolved.material_dir / "evidence" / "curve.json"
    (evidence.parent / "curve.png").write_bytes(b"reviewed image")
    text = evidence.read_text().replace("figures: []", 'figures: ["curve.png"]')
    embed = "## Figures\n\n![[curve.png]]\n"
    evidence.write_text(text.replace("## Figures\n", embed, 1))
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text('{"return": 10}')
    outputs = tmp_path / "outputs.json"
    outputs.write_text(json.dumps({"comparison": {"curve": "evidence/curve.json"}}))
    ok("ev", "register", ident, "--exec", exec_id, "--from-file", str(outputs))
    return pid, project, exec_id, evidence


def _receipts_fresh(exec_id):
    """Whether every registered evidence receipt of the stage is still fresh."""
    from expnote.research import entities, lifecycle

    with open_view() as view:
        flow = lifecycle.flow_of(view, entities.find_plan(view, PLAN))
        receipts = lifecycle._all_receipts(flow, exec_id)
        assert receipts
        return [lifecycle._fresh(view, r) for r in receipts.values()]


def _edit_carried(pid, slug, change):
    from expnote.research.carriers import SqliteCarrier

    with AnnotationStore.open(pid) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        (row,) = [
            r
            for r in store.rows("discussion_docs")
            if r["topic_id"] is None and r["slug"] == slug
        ]
        head = store.get("discussion_docs", row["doc_id"])["current_sha256"]
        new = change(carrier.read(row["doc_id"]).decode())
        carrier.write(
            row["doc_id"], new.encode(), expected_sha256=head, source="publish"
        )


def test_a_layout_converted_project_migrates_and_keeps_its_evidence_receipts(
    tmp_path, monkeypatch
):
    pid, project, exec_id, evidence = _converted_world(tmp_path, monkeypatch)
    state_dir = project_state_dir(pid)
    journal = json.loads(
        (state_dir / "migration" / "split-backup" / "journal.json").read_text()
    )
    assert journal["state"] == "complete" and "stores" in journal  # finished, kept
    assert evidence.is_file() and evidence.is_relative_to(state_dir)  # @research root
    assert _receipts_fresh(exec_id) == [True]

    dry = _carrier("--to", "sqlite")
    assert dry["_exit"] == 4, dry  # a finished layout migration does not block it
    assert dry["data"]["preflight"]["pendingLayoutMigration"] is False
    rels = [d["rel"] for d in dry["data"]["documents"]]
    assert any("/.research/" in rel for rel in rels)  # @research-root documents
    done = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", dry["data"]["planHash"],
        confirm_id=pid,
    )  # fmt: skip
    assert done["_exit"] == 0, done
    assert load_registry().projects[pid].carrier == "sqlite"
    assert evidence.is_file()  # the original is still on disk...
    assert _receipts_fresh(exec_id) == [True]  # ...and the receipt reads the store

    retired = _carrier("--retire-files", "--apply", confirm_id=pid)
    assert retired["_exit"] == 0, retired
    assert not evidence.exists()  # the receipt's physical file is gone
    assert _receipts_fresh(exec_id) == [True]  # it is judged by the stored text
    # An edit of the stored evidence is a change the receipt notices.
    _edit_carried(pid, "EV--PLAN-001 Curve", lambda text: text + "\nLater edit.\n")
    assert _receipts_fresh(exec_id) == [False]

    # `project storage` never reads a carried document as if it were a file.
    storage = run("project", "storage", "study", "--ev", "vault")
    assert storage["_exit"] in (0, 4), storage
    assert not [m for m in storage["data"].get("moves", []) if "@docs" in str(m)]

    restored = _carrier("--restore", "--apply", confirm_id=pid)
    assert restored["_exit"] == 0, restored
    assert evidence.is_file()
    assert _receipts_fresh(exec_id) == [True]  # back on the file the receipt names


def test_migrate_layout_refuses_a_managed_project(tmp_path):
    from typer.testing import CliRunner

    from expnote.cli import app

    created = CliRunner().invoke(
        app, ["project", "init", "demo-managed", "--apply", "--json"]
    )
    assert created.exit_code == 0, created.output
    profile = project_state_dir("demo-managed") / "profile.md"
    before = profile.read_bytes()
    refused = run("project", "migrate-layout", "demo-managed", "--apply")
    assert refused["_exit"] == 2, refused
    assert refused["error"]["code"] == "MIGRATION_UNSUPPORTED_LAYOUT"
    assert profile.read_bytes() == before  # never treated as a move-to-self
    assert load_registry().projects["demo-managed"].layout == "managed"

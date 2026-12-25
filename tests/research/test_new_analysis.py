from __future__ import annotations

import pytest
from minivault import write
from writekit import audit_records, invoke, registered_vault, run

from expnote.research import lifecycle
from expnote.research.annotation_store import AnnotationStore
from expnote.research.carriers import SqliteCarrier
from expnote.research.document_model import load_document
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view


@pytest.fixture
def world(tmp_path):
    return registered_vault(tmp_path)


STANDALONE_PID = "mock-analysis-sqlite"
@pytest.fixture
def standalone_world(tmp_path, monkeypatch):
    statuses = {"current-run": "running"}

    def runs(_workspaces, ids):
        rows = [RunRow(k, "study", "replication", statuses[k], "", "") for k in ids]
        return RunsJoin(rows, [], {}, [])

    monkeypatch.setattr(lifecycle, "join_runs", runs)
    assert invoke(
        "project", "init", STANDALONE_PID, "--apply", "--json"
    ).exit_code == 0
    assert invoke(
        "new", "plan", "--id", "PLAN-1", "--title", "Demo plan",
        "--apply", "--json", "--project", STANDALONE_PID,
    ).exit_code == 0
    def cmd(*args):
        return run(*args, "--apply", "--project", STANDALONE_PID)

    assert cmd(
        "methodology", "plan", "request", "PLAN-1",
        "--quote", "Please run this plan.", "--agent", "test-model",
    )["_exit"] == 0
    made = cmd(
        "decision", "new", "--title", "Approve standalone plan",
        "--layer", "research", "--decided", "Run it.",
        "--reason", "Verify the workflow.", "--plans", "PLAN-1",
    )
    assert made["_exit"] == 0
    contract = tmp_path / "plan.json"
    contract.write_text(
        '{"deliverables":[{"id":"comparison","question":"Does it hold?",'
        '"files":["curve"],"criteria":"Use the curve","review":"agent"}]}'
    )
    assert cmd(
        "plan", "submit", "PLAN-1", "--decision", made["data"]["id"],
        "--workflow", contract,
    )["_exit"] == 0
    confirmed = cmd(
        "decision", "set", made["data"]["id"], "--status", "confirmed",
        "--authorization", "User said: go ahead",
    )
    assert confirmed["_exit"] == 0

    created = cmd(
        "new", "exec", "--plan", "PLAN-1", "--stage", "S1",
        "--title", "Demo exec",
    )
    assert created["_exit"] == 0
    exec_id = created["data"]["id"]
    exec_doc = created["data"]["created"][0]["docId"]
    with open_view(STANDALONE_PID) as view:
        heading = f"## {view.profile.heading_rules}"
    with AnnotationStore.open(STANDALONE_PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        old = carrier.read(exec_doc).decode()
        new = old.replace(heading, heading + "\n\nUse the approved protocol.")
        head = store.get("discussion_docs", exec_doc)["current_sha256"]
        carrier.write(exec_doc, new.encode(), expected_sha256=head, source="publish")
    assert cmd(
        "exec", "freeze", exec_id, "--rules-decision", made["data"]["id"],
    )["_exit"] == 0
    stages = tmp_path / "stages.json"
    stages.write_text(
        '{"PLAN-1-S1":{"deliverables":["comparison"]}}'
    )
    assert cmd(
        "plan", "checklist", "PLAN-1", "--from-file", stages,
    )["_exit"] == 0
    assert cmd(
        "plan", "advance", "PLAN-1", "--to", "running",
    )["_exit"] == 0
    assert cmd(
        "exec", "advance", exec_id, "--to", "running",
        "--run", "current-run",
    )["_exit"] == 0

    res = cmd("new", "res", "--plan", "PLAN-1", "--title", "Demo res")
    assert res["_exit"] == 0
    ev = cmd(
        "new", "ev", "--plan", "PLAN-1", "--exec", exec_id,
        "--title", "Curve",
    )
    assert ev["_exit"] == 0
    ev_doc = ev["data"]["created"][0]["docId"]
    with open_view(STANDALONE_PID) as view:
        ev_note = next(n for n in view.snapshot.notes if n.doc_id == ev_doc)
        ev_ident = ev_note.get("record_id")
    with open_view(STANDALONE_PID) as view:
        artifact = view.context.resolved.material_dir / "evidence" / "curve.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text('{"return":10}')
    receipt = tmp_path / "outputs.json"
    receipt.write_text(
        '{"comparison":{"curve":"evidence/curve.json"}}'
    )
    assert cmd(
        "ev", "register", ev_ident, "--exec", exec_id,
        "--from-file", receipt,
    )["_exit"] == 0
    statuses["current-run"] = "finished"
    assert cmd("exec", "advance", exec_id, "--to", "done")["_exit"] == 0

    result = res["data"]["id"]
    result_doc = res["data"]["created"][0]["docId"]
    with AnnotationStore.open(STANDALONE_PID) as store:
        head = store.get("discussion_docs", result_doc)["current_sha256"]
        current = SqliteCarrier(store).read(result_doc).decode()
    candidate = tmp_path / "result.md"
    candidate.write_text(current + f"\nRead [[{ev_ident}]].\n")
    assert cmd(
        "res", "publish", "--new-version", result, "--from-file", candidate,
        "--no-quiet",
    )["_exit"] == 0
    assert cmd(
        "res", "submit", result, "--deviation-impact", "none",
    )["_exit"] == 0
    assert cmd(
        "res", "review", result, "--verdict", "pass",
        "--authorization", "User said: result passes",
    )["_exit"] == 0
    return tmp_path


def read(path):
    return path.read_text(encoding="utf-8")


def make_confirmed_result(world):
    root, proj = world
    plan = run("new", "plan", "--id", "PLAN-910A", "--title", "合成计划", "--apply")
    assert plan["_exit"] == 0, plan
    made = run(
        "new",
        "res",
        "--plan",
        "PLAN-910A",
        "--title",
        "确认结果",
        "--apply",
    )
    assert made["_exit"] == 0
    rel = made["data"]["created"][0]["path"]
    path = root / rel
    text = read(path).replace("status: draft", "status: confirmed")
    write(path, text)
    return made["data"]["id"], rel, path


def test_new_analysis_dry_run_writes_nothing(world):
    result_id, _rel, _path = make_confirmed_result(world)
    before = sorted(p for p in world[1].rglob("*") if p.is_file())
    result = invoke(
        "new",
        "analysis",
        "--title",
        "Summary",
        "--results",
        result_id,
        "--json",
    )
    assert result.exit_code == 4
    assert sorted(p for p in world[1].rglob("*") if p.is_file()) == before
    assert not any(
        event["payload"]["command"] == "new analysis"
        for event in audit_records()
    )


def test_new_analysis_resolves_in_standalone_sqlite_project(standalone_world):
    made = invoke(
        "new",
        "analysis",
        "--title",
        "Standalone summary",
        "--results",
        "RES-PLAN-1",
        "--apply",
        "--json",
        "--project",
        STANDALONE_PID,
    )
    assert made.exit_code == 0, made.output

    with open_view(STANDALONE_PID) as view:
        doc = load_document(view, "analysis", "Analysis--Standalone summary")
        assert doc.kind == "analysis"
        assert "| [[RES--PLAN-1 Demo res]]" in doc.body()
        assert "| [[PLAN-1--Demo plan]] | confirmed |" in doc.body()


def test_new_analysis_apply_frontmatter_links_and_overview(world):
    result_id, _rel, _path = make_confirmed_result(world)
    made = run(
        "new",
        "analysis",
        "--title",
        "Cross-result summary",
        "--results",
        result_id,
        "--apply",
        "--json",
    )
    assert made["_exit"] == 0
    rel = made["data"]["created"][0]["path"]
    path = world[0] / rel
    text = read(path)
    assert "type: research-analysis" in text
    assert 'title: "Cross-result summary"' in text
    assert 'results: ["[[RES--PLAN-910A 确认结果]]"]' in text
    assert "| [[RES--PLAN-910A 确认结果]]" in text
    assert "| [[PLAN-910A--合成计划]] | confirmed |" in text

    with open_view("mockid") as view:
        doc = load_document(view, "analysis", "Analysis--Cross-result summary")
        assert doc.kind == "analysis"
        assert doc.note is not None

    assert any(
        event["payload"]["command"] == "new analysis"
        for event in audit_records()
    )


def test_new_analysis_requires_confirmed_result(world):
    root, proj = world
    plan = run(
        "new", "plan", "--id", "PLAN-901A", "--title", "草稿计划", "--apply"
    )
    assert plan["_exit"] == 0
    made = run(
        "new",
        "res",
        "--plan",
        "PLAN-901A",
        "--title",
        "未确认结果",
        "--apply",
    )
    assert made["_exit"] == 0
    result_id = made["data"]["id"]

    refused = run(
        "new",
        "analysis",
        "--title",
        "Summary",
        "--results",
        result_id,
        "--apply",
        "--json",
    )
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "RESULT_NOT_CONFIRMED"
    assert "confirmed first" in refused["error"]["message"]

    missing = run(
        "new",
        "analysis",
        "--title",
        "Missing summary",
        "--results",
        "RES-MISSING",
        "--apply",
        "--json",
    )
    assert missing["_exit"] == 3
    assert missing["error"]["code"] == "NOT_FOUND"

    required = run(
        "new",
        "analysis",
        "--title",
        "No result",
        "--apply",
        "--json",
    )
    assert required["_exit"] == 2
    assert required["error"]["code"] == "USAGE_MISSING_OPTION"

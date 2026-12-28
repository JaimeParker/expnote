from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from minivault import write
from writekit import audit_records, invoke, registered_vault, run

from expnote.research import lifecycle
from expnote.research.annotation_store import AnnotationStore
from expnote.research.carriers import SqliteCarrier
from expnote.research.document_model import load_document
from expnote.research.plan_ids import PageFacts, name_page
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app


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
    # The notes on how to write the page are given, not put in the page.
    data = json.loads(result.stdout)["data"]
    notes = data["writing"]["template"]
    assert notes.startswith("**How to write this page**")
    assert "\\tag{1}" in notes and "\n> " not in notes
    assert data["writing"]["rules"] == []
    assert "template-doc" not in result.stdout
    assert "How to write" not in json.dumps(data["changes"])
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


# ---- the plan that owns an analysis --------------------------------------------


def standalone(*args, apply=True, code=0):
    tail = ["--apply"] if apply else []
    out = run(*args, *tail, "--project", STANDALONE_PID)
    assert out["_exit"] == code, out
    return out


def make_stored_analysis(*extra):
    made = standalone(
        "new", "analysis", "--title", "Method comparison",
        "--results", "RES-PLAN-1", *extra,
    )  # fmt: skip
    return made["data"]["created"][0]["docId"]


def stored(doc_id):
    """(frontmatter, body, version number, amendments, annotation rows)."""
    with AnnotationStore.open(STANDALONE_PID) as store:
        text = SqliteCarrier(store).read(doc_id).decode()
        seq = store.get("discussion_docs", doc_id)["current_version_seq"]
        amends = store.conn.execute(
            "SELECT COUNT(*) FROM doc_version_amends WHERE doc_id=?", (doc_id,)
        ).fetchone()[0]
        rows = [r for r in store.rows("annotations") if r["doc_id"] == doc_id]
    _, head, body = text.split("---\n", 2)
    return head, body, seq, amends, rows


def test_new_analysis_with_a_plan(world):
    result_id, _rel, _path = make_confirmed_result(world)
    plan = run("new", "plan", "--id", "PLAN-911A", "--title", "Method A", "--apply")
    assert plan["_exit"] == 0
    args = ("new", "analysis", "--title", "Owned", "--results", result_id, "--plan")
    failing = run("check", "--level", "FAIL")["data"]["findings"]
    refused = run(*args, "PLAN-NOPE", "--apply")
    assert refused["_exit"] == 3 and refused["error"]["code"] == "PLAN_NOT_FOUND"
    dry = run(*args, "PLAN-911A")
    assert dry["_exit"] == 4 and dry["data"]["plan"] == "PLAN-911A"
    assert "--plan PLAN-911A" in dry["data"]["confirmCommand"]
    made = run(*args, "PLAN-911A", "--apply")
    assert made["_exit"] == 0
    path = world[0] / made["data"]["created"][0]["path"]
    assert 'plan: "[[PLAN-911A--Method A]]"' in read(path)
    # It belongs to the named plan, not to the plan of the result it draws on.
    owned = run("plan", "bundle", "PLAN-911A")["data"]
    (item,) = owned["analyses"]
    assert (item["stem"], item["title"]) == ("Analysis--Owned", "Owned")
    assert item["results"] == [result_id]
    assert run("plan", "bundle", "PLAN-910A")["data"]["analyses"] == []
    assert run("check", "--level", "FAIL")["data"]["findings"] == failing

    # A page kept as a file: only the field changes, and clearing restores it.
    before = read(path)
    cleared = run("analysis", "set-plan", "Analysis--Owned", "--clear", "--apply")
    assert cleared["_exit"] == 0
    assert read(path) == before.replace('plan: "[[PLAN-911A--Method A]]"\n', "")
    back = run(
        "analysis", "set-plan", "Analysis--Owned", "--plan", "PLAN-911A", "--apply"
    )
    assert back["_exit"] == 0 and read(path) == before


def test_set_and_clear_the_plan_of_a_stored_analysis(standalone_world):
    doc_id = make_stored_analysis()
    assert doc_id == "AN-0001"
    note = standalone_world / "note.md"
    note.write_text("A remark.", encoding="utf-8")
    with open_view(STANDALONE_PID) as view:
        sha = load_document(view, "analysis", "Analysis--Method comparison")
        sha = sha.body_sha256()
    standalone(
        "methodology", "doc", "annotate", doc_id, "--body-file", note,
        "--anchor-json", '{"exact": "Results compared", "targetKind": "text"}',
        "--expected-sha", sha, "--as", "agent", "--model", "test-model",
    )  # fmt: skip
    head, body, seq, amends, rows = stored(doc_id)
    assert "plan:" not in head and (seq, amends, len(rows)) == (1, 0, 1)

    preview = standalone(
        "analysis", "set-plan", doc_id, "--plan", "PLAN-1", apply=False, code=4
    )
    assert preview["data"]["dryRun"] and stored(doc_id) == (head, body, 1, 0, rows)
    done = standalone("analysis", "set-plan", doc_id, "--plan", "PLAN-1")
    assert (done["data"]["id"], done["data"]["previousPlan"], done["data"]["plan"]) == (
        doc_id, None, "PLAN-1",
    )  # fmt: skip
    link = 'plan: "[[PLAN-1--Demo plan]]"\n'
    # An amendment: the version number, the body and the annotation rows stay.
    assert stored(doc_id) == (head + link, body, 1, 1, rows)
    (shown,) = standalone(
        "methodology", "doc", "show", doc_id, "--annotations", apply=False
    )["data"]["annotations"]
    assert shown["address"] == f"{doc_id}/ANN-1"
    # Setting the same plan again changes nothing.
    again = standalone("analysis", "set-plan", doc_id, "--plan", "PLAN-1")
    assert again["data"]["applied"] is False and stored(doc_id)[3] == 1

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    url = f"/api/research/projects/{STANDALONE_PID}/note/Analysis--Method comparison"
    page = client.get(url, params={"annotations": "1"}).json()["data"]
    assert page["ownerPlan"] == {"id": "PLAN-1", "title": "Demo plan"}
    assert len(page["annotation"]["annotations"]) == 1
    assert page["annotation"]["currentRecorded"] is True

    cleared = standalone("analysis", "set-plan", doc_id, "--clear")
    assert cleared["data"]["previousPlan"] == "PLAN-1"
    assert stored(doc_id) == (head, body, 1, 2, rows)
    page = client.get(url).json()["data"]
    assert "ownerPlan" not in page
    commands = [r["payload"]["command"] for r in audit_records(STANDALONE_PID)]
    assert commands.count("analysis set-plan") == 2


def test_an_owned_analysis_keeps_an_an_number():
    facts = PageFacts("research-analysis", None, "PLAN-001A")
    assert name_page(facts, taken=set(), take=lambda _name, seed: seed) == "AN-0001"


def test_set_plan_refusals(standalone_world):
    doc_id = make_stored_analysis()

    def refused(*args):
        out = run(
            "analysis", "set-plan", *args, "--apply", "--project", STANDALONE_PID
        )
        return out["_exit"], out["error"]["code"]

    assert refused(doc_id, "--plan", "PLAN-NOPE") == (3, "PLAN_NOT_FOUND")
    assert refused("AN-0099", "--plan", "PLAN-1") == (3, "NOT_FOUND")
    assert refused("RES-PLAN-1", "--plan", "PLAN-1") == (3, "NOT_FOUND")
    assert refused(doc_id) == (2, "USAGE_BAD_OPTION")
    assert refused(doc_id, "--clear", "--plan", "PLAN-1") == (2, "USAGE_BAD_OPTION")
    stale = refused(doc_id, "--plan", "PLAN-1", "--expected-sha256", "0" * 64)
    assert stale == (5, "CAS_MISMATCH")
    assert stored(doc_id)[3] == 0


def test_set_plan_takes_the_checksum_that_is_shown(standalone_world):
    doc_id = make_stored_analysis()
    show = ("note", "show", "Analysis--Method comparison")
    shown = standalone(*show, apply=False)["data"]["note"]["sha256"]
    with AnnotationStore.open(STANDALONE_PID) as store:
        assert shown != store.get("discussion_docs", doc_id)["current_sha256"]
    args = ("analysis", "set-plan", doc_id, "--expected-sha256")
    standalone(*args, shown, "--plan", "PLAN-1")
    assert stored(doc_id)[3] == 1
    # The page changed, so the checksum read before is stale; the new one is not.
    stale = standalone(*args, shown, "--clear", code=5)
    assert stale["error"]["code"] == "CAS_MISMATCH" and stored(doc_id)[3] == 1
    shown = standalone(*show, apply=False)["data"]["note"]["sha256"]
    standalone(*args, shown, "--clear")
    assert stored(doc_id)[3] == 2


def test_an_owned_analysis_leaves_the_plan_lifecycle_alone(standalone_world):
    doc_id = make_stored_analysis()
    with AnnotationStore.open(STANDALONE_PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        carrier.create(
            kind="analysis", slug="Background", title="Background",
            data=b"---\nschema: 3\ntype: research-guide\n---\n# Background\n",
        )  # fmt: skip
        text = carrier.read(doc_id).decode()
        # A page that would matter if it were read as a stage or a result.
        text = text.replace("created:", "status: draft\ncreated:", 1)
        carrier.write(
            doc_id,
            (text + "\n[[No such page]] [[Background]]\n").encode(),
            expected_sha256=None,
        )
    standalone(
        "decision", "new", "--title", "Extend the analysis", "--layer", "research",
        "--decided", "Add method B.", "--reason", "Coverage.",
        "--targets", "Analysis--Method comparison",
    )  # fmt: skip

    def facts(depth):
        bundle = standalone(
            "plan", "bundle", "PLAN-1", "--depth", depth, apply=False
        )["data"]
        listed = bundle.pop("analyses")
        related = [r["stem"] for r in bundle.pop("related")]
        plans = standalone("plan", "list", apply=False)["data"]
        todos = standalone("todo", "list", apply=False)["data"]
        checks = [
            json.dumps(run("check", *scope, "--project", STANDALONE_PID)["data"])
            for scope in ((), ("--plan", "PLAN-1"))
        ]
        return listed, related, json.dumps([bundle, plans, todos]), checks

    deep = facts("2")
    listed, related, before, checks = facts("1")
    # The results table links the plan, so an analysis without a plan is "related".
    assert listed == [] and related == ["Analysis--Method comparison"]
    standalone("analysis", "set-plan", doc_id, "--plan", "PLAN-1")
    # Depth 2: neither the pages it cites nor its dead links become the plan's.
    assert facts("2")[1:] == ([], *deep[2:])
    listed, related, after, checks_after = facts("1")
    assert [(i["id"], i["results"]) for i in listed] == [(doc_id, ["RES-PLAN-1"])]
    assert related == []  # listed once, in its own section
    assert after == before
    assert checks_after == checks

    # The next evidence and analysis are numbered as before.
    second = standalone(
        "new", "analysis", "--title", "Second", "--results", "RES-PLAN-1",
        "--plan", "PLAN-1",
    )  # fmt: skip
    assert second["data"]["created"][0]["docId"] == "AN-0003"
    ev = standalone("new", "ev", "--plan", "PLAN-1", "--title", "More")
    assert ev["data"]["created"][0]["docId"] == "EV-PLAN-1-2"

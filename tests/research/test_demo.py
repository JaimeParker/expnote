"""The built-in sample project: init, checks, pages, reset and remove.

Every test runs in the temporary homes from `conftest.py`; the sample writes
only under the data home, so nothing here touches a real project.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from minivault import PROFILE_FIXTURE, build_vault
from readkit import invoke, register
from typer.testing import CliRunner

from expnote.cli import app
from expnote.research.web_routes import research_available
from expnote.workspace import config_home, data_home

runner = CliRunner()


def run(*args):
    result = invoke(*args, "--json")
    assert result.stdout, result.output
    body = json.loads(result.stdout)
    if isinstance(body, list) or "schemaVersion" not in body:
        body = {"ok": True, "data": body}
    body["_exit"] = result.exit_code
    return body


def ok(*args):
    body = run(*args)
    assert body["ok"] is True and body["_exit"] == 0, body
    return body["data"]


def registry_file() -> Path:
    return config_home() / "projects.toml"


# The sample's own history is dated 2026-12; the two check commands compare the
# open review mark against "now", so the tests pin that clock one day later.
SAMPLE_NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def sample_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return SAMPLE_NOW if tz is None else SAMPLE_NOW.astimezone(tz)

    monkeypatch.setattr("expnote.research.checks.datetime", Clock)
    monkeypatch.setattr("expnote.research.methodology_cli.datetime", Clock)


def project_entries() -> dict:
    import tomllib

    path = registry_file()
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text(encoding="utf-8")).get("projects", {})


def workspace_registry() -> dict:
    path = config_home() / "config.toml"
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip():
            rows[key.strip()] = value.strip().strip('"')
    return rows


def demo_dir() -> Path:
    return data_home() / "demos" / "trpo-to-ppo"


# ---- init -------------------------------------------------------------------


def test_init_writes_the_sample_and_registers_it():
    data = ok("demo", "init")
    root = demo_dir()
    assert data["initialized"] is True and data["alreadyInitialized"] is False
    assert data["project"] == "ppo" and data["workspace"] == "ppo-runs"
    assert Path(data["root"]) == root

    project = root / "vault/Research/trpo-to-ppo"
    assert (project / "profile.md").is_file()
    assert (project / "plans/PLAN-001--TRPO vs PPO-clip baseline.md").is_file()
    assert (project / "plans/PLAN-002--Clip epsilon ablation.md").is_file()
    assert (project / "evidence/EV--PLAN-001 Two-arm comparison.md").is_file()
    assert (project / "ops/decisions.jsonl").is_file()
    assert (
        project / "ops/appendix--EV--PLAN-001 Two-arm comparison.md"
    ).is_file()
    assert (root / "vault/Attachments/trpo/trpo-vs-ppo.svg").is_file()
    assert (root / "methodology-bundle/MANIFEST.json").is_file()
    assert (root / ".expnote-demo.json").is_file()

    workspace = data_home() / "workspaces/ppo-runs"
    assert (workspace / "doc-assets/t2p-analysis/charts.json").is_file()
    assert (workspace / "doc-assets/t2p-analysis/returns.csv").is_file()
    assert (workspace / "doc-assets/t2p-analysis/kl.csv").is_file()

    entry = project_entries()["ppo"]
    assert entry["project_dir"] == str(project)
    assert entry["workspaces"] == ["ppo-runs"]
    assert workspace_registry()["workspace.ppo-runs.dir"] == str(workspace)

    runs = ok("run", "list", "--workspace", "ppo-runs")
    assert sorted(row["id"] for row in runs) == [
        "rt-eval-a",
        "rt-eval-b",
        "t2p-ppo-s1",
        "t2p-ppo-s2",
        "t2p-trpo-s1",
        "t2p-trpo-s2",
    ]
    assert {row["metadata"]["synthetic"] for row in runs} == {"true"}
    events = (workspace / "events.jsonl").read_text(encoding="utf-8")
    assert '"demo.seed"' in events
    audit = data_home() / "research/projects/ppo/events.jsonl"
    assert "materialize" in audit.read_text(encoding="utf-8")


def test_demo_store_is_schema_v15_with_scoped_annotation_addresses():
    ok("demo", "init")
    from expnote.research.annotation_address import (
        render_address,
        resolve_annotation,
        scope_of,
    )
    from expnote.research.annotation_store import SCHEMA_VERSION, AnnotationStore

    with AnnotationStore.open("ppo") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        rows = {row["id"]: row for row in store.rows("annotations")}
        assert set(rows) == {"ANN-0001", "ANN-0002", "ANN-0003", "ANN-0004"}
        expected = {
            "ANN-0001": "DOC-0001/ANN-1",
            "ANN-0002": "DOC-0001/ANN-2",
            # The plan's two published Overview annotations (F7).
            "ANN-0003": "DOC-0004/ANN-1",
            "ANN-0004": "DOC-0004/ANN-2",
        }
        for ann_id, address in expected.items():
            row = rows[ann_id]
            assert row["scope_kind"] == "doc"
            assert render_address(scope_of(row), row["local_no"]) == address
            assert resolve_annotation(store, address)["id"] == ann_id
            # The internal id stays resolvable as the legacy spelling.
            assert resolve_annotation(store, ann_id)["id"] == ann_id
        assert rows["ANN-0001"]["scope_id"] == "DOC-0001"
        assert rows["ANN-0001"]["local_no"] == 1
        assert rows["ANN-0002"]["local_no"] == 2
        assert rows["ANN-0003"]["scope_id"] == "DOC-0004"
        assert rows["ANN-0003"]["topic_id"] is None
        assert rows["ANN-0003"]["visibility"] == "published"
        assert rows["ANN-0004"]["local_no"] == 2
        counters = {
            name: next_no
            for name, next_no in store.conn.execute(
                "SELECT name, next_no FROM counters"
            )
        }
        assert counters == {
            "ann:doc:DOC-0001": 3,
            "ann:doc:DOC-0004": 3,
            "doc": 5,
        }
        docs = {row["doc_id"]: row for row in store.rows("discussion_docs")}
        assert set(docs) == {"DOC-0001", "DOC-0002", "DOC-0003", "DOC-0004"}
        assert docs["DOC-0004"]["doc_kind"] == "plan"
        assert docs["DOC-0004"]["topic_id"] is None
        assert all(
            row["topic_id"] is not None
            for doc_id, row in docs.items()
            if doc_id != "DOC-0004"
        )

    manifest = json.loads(
        (demo_dir() / "methodology-bundle/MANIFEST.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["schemaVersion"] == 15
    assert manifest["counts"]["documents"] == 4
    assert manifest["counts"]["recordsByKind"]["annotation"] == 4
    ops = [
        json.loads(line)
        for line in (
            demo_dir()
            / "vault/Research/trpo-to-ppo/ops/annotations.jsonl"
        )
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    ann_ops = {row["id"]: row for row in ops if row.get("recordType") == "annotations"}
    assert set(ann_ops) == {"ANN-0001", "ANN-0002", "ANN-0003", "ANN-0004"}
    assert ann_ops["ANN-0001"]["local_no"] == 1
    assert ann_ops["ANN-0001"]["scope_id"] == "DOC-0001"
    assert ann_ops["ANN-0001"]["scope_kind"] == "doc"
    assert ann_ops["ANN-0003"]["scope_id"] == "DOC-0004"
    assert ann_ops["ANN-0004"]["local_no"] == 2
    assert {row["name"] for row in ops if row.get("recordType") == "counters"} == {
        "ann:doc:DOC-0001",
        "ann:doc:DOC-0004",
        "doc",
    }


def test_first_methodology_write_after_init_has_no_export_warning():
    ok("demo", "init")
    body = run(
        "methodology",
        "topic",
        "new",
        "20260201_bootstrap-check",
        "--title",
        "Bootstrap check",
        "--project",
        "ppo",
        "--apply",
    )
    assert body["_exit"] == 0, body
    codes = [w["code"] for w in body.get("warnings", [])]
    assert "EXPORT_FAILED" not in codes


def test_init_is_idempotent_and_keeps_every_file():
    first = ok("demo", "init")
    before = {
        path.relative_to(demo_dir()).as_posix(): path.read_bytes()
        for path in demo_dir().rglob("*")
        if path.is_file()
    }
    second = ok("demo", "init")
    assert second["alreadyInitialized"] is True and second["initialized"] is False
    assert set(first) == set(second)
    assert isinstance(first["decisionsPath"], str) and isinstance(
        second["decisionsPath"], str
    )
    assert first["decisionsPath"] == second["decisionsPath"]
    assert first["counts"]["decisions"] == 4
    after = {
        path.relative_to(demo_dir()).as_posix(): path.read_bytes()
        for path in demo_dir().rglob("*")
        if path.is_file()
    }
    assert after == before


def test_init_missing_pyyaml_leaves_directory_clean(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "yaml", None)
    body = run("demo", "init")
    assert body["_exit"] == 6
    assert body["error"]["code"] == "ENV_MISSING_DEPENDENCY"
    assert not demo_dir().exists()


def test_init_and_reset_recover_after_interrupted_materialize(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr("expnote.research.demo._restore_methodology", boom)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        from expnote.research.demo import materialize

        materialize()
    marker = json.loads((demo_dir() / ".expnote-demo.json").read_text(encoding="utf-8"))
    assert marker["complete"] is False
    monkeypatch.undo()
    recovered = ok("demo", "init")
    assert recovered["initialized"] is True and recovered["alreadyInitialized"] is False
    marker = json.loads((demo_dir() / ".expnote-demo.json").read_text(encoding="utf-8"))
    assert marker["complete"] is True


def test_init_does_not_hijack_an_active_project_or_workspace(tmp_path):
    root, proj = build_vault(tmp_path)
    register(root, proj)
    before = registry_file().read_text(encoding="utf-8")
    assert 'active_project = "mockid"' in before
    other = tmp_path / "other-workspace"
    other.mkdir()
    config = config_home() / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'active_workspace = "other"\nworkspace.other.dir = "{other}"\n',
        encoding="utf-8",
    )

    ok("demo", "init")

    assert 'active_project = "mockid"' in registry_file().read_text(encoding="utf-8")
    settings = workspace_registry()
    assert settings["active_workspace"] == "other"
    assert settings["workspace.ppo-runs.dir"].endswith("ppo-runs")


def test_init_refuses_a_project_id_owned_by_a_user_project(tmp_path):
    root, proj = build_vault(tmp_path)
    profile = proj / PROFILE_FIXTURE.name
    profile.write_text(
        profile.read_text(encoding="utf-8").replace(
            'project_id: "mockid"', 'project_id: "ppo"'
        ),
        encoding="utf-8",
    )
    register(root, proj, "--name", "User project")
    target = tmp_path / "sample"
    body = run("demo", "init", "--dir", target)
    assert body["_exit"] == 5
    assert body["error"]["code"] == "PROJECT_ID_TAKEN"
    entry = project_entries()["ppo"]
    assert entry["project_dir"] == str(proj)
    assert not (target / ".expnote-demo.json").exists()


def test_init_refuses_a_directory_with_other_files(tmp_path):
    target = tmp_path / "sample"
    target.mkdir()
    (target / "notes.txt").write_text("mine", encoding="utf-8")
    body = run("demo", "init", "--dir", target)
    assert body["_exit"] == 5 and body["error"]["code"] == "DEMO_DIR_NOT_EMPTY"
    assert (target / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_init_refuses_a_directory_inside_any_obsidian_vault(tmp_path):
    vault = tmp_path / "plain-vault"
    (vault / ".obsidian").mkdir(parents=True)
    body = run("demo", "init", "--dir", vault / "sample")
    assert body["_exit"] == 2 and body["error"]["code"] == "DEMO_PATH_IN_VAULT"


def test_init_refuses_a_directory_inside_a_registered_vault(tmp_path):
    root, proj = build_vault(tmp_path)
    register(root, proj)
    body = run("demo", "init", "--dir", root / "somewhere")
    assert body["_exit"] == 2 and body["error"]["code"] == "DEMO_PATH_IN_VAULT"


# ---- the sample is sound ----------------------------------------------------


def test_check_has_no_findings_at_fail_or_warn(sample_clock):
    ok("demo", "init")
    data = ok("check", "--project", "ppo")
    assert data["summary"]["fail"] == 0
    assert data["summary"]["warn"] == 0
    assert not [
        row for row in data["findings"] if row["level"] in {"FAIL", "WARN"}
    ]


def test_methodology_check_is_clean_and_the_queue_holds_the_three_items(
    sample_clock,
):
    ok("demo", "init")
    data = ok("methodology", "check", "--project", "ppo")
    assert data["counts"] == {"fail": 0, "warn": 0, "info": 0}
    decisions = ok("methodology", "decisions", "--project", "ppo")["decisions"]
    assert {row["id"]: row["status"] for row in decisions} == {
        "DSN-0001": "review",
        "DSN-0002": "open",
    }
    sets = ok("methodology", "ruling", "list", "--project", "ppo")["sets"]
    rulings = {row["id"]: row for group in sets for row in group["rulings"]}
    assert rulings["RUL-0001"]["state"] == "in-force"
    assert rulings["RUL-0002"]["state"] == "in-force"
    assert rulings["RUL-0003"]["state"] == "proposed"
    trace = ok("methodology", "trace", "DSN-0001", "--project", "ppo")
    assert trace["decision"]["status"] == "review"
    assert [plan["id"] for plan in trace["plans"]] == ["PLAN-001"]
    assert trace["reviewMarks"] and trace["findings"]
    questions = ok("methodology", "questions", "--project", "ppo")["questions"]
    assert {row["id"]: row["status"] for row in questions} == {"QST-0002": "open"}


def test_demo_ships_an_approved_blueprint_and_a_waiting_proposal(sample_clock):
    ok("demo", "init")
    data = ok("methodology", "blueprint", "show", "--project", "ppo", "--json")
    assert data["shown"]["currentVersion"] == 1
    assert data["shown"]["proposalRevision"] == 2
    assert data["proposal"]["seq"] == 2
    states = {step["key"]: step["state"] for step in data["steps"]}
    assert states == {
        "one-plan": "settled",
        "kl-target": "settled",
        "update-rule": "under_review",
        "toy-check": "settled",
        "seed-spread": "only_in_document",
        "next-arm": "open",
        "klpen-variant": "postponed",
    }
    assert data["allRecords"]["groups"]["not_placed"] == []
    assert ok("methodology", "check", "--project", "ppo")["counts"] == {
        "fail": 0,
        "warn": 0,
        "info": 0,
    }


def test_validate_and_doctor_are_clean():
    ok("demo", "init")
    validate = ok("validate", "--workspace", "ppo-runs")
    assert validate["ok"] is True
    assert validate["counts"] == {
        "topics": 2,
        "runs": 6,
        "artifacts": 2,
        "benchmarks": 1,
    }
    assert validate["missing_required_metadata"] == []
    doctor = run("doctor", "--project", "ppo")
    assert doctor["_exit"] == 0
    assert doctor["data"]["summary"]["fail"] == 0
    assert doctor["data"]["summary"]["warn"] == 0


def test_plan_bundle_carries_methodology_runs_and_analysis_docs():
    ok("demo", "init")
    bundle = ok("plan", "bundle", "PLAN-001", "--project", "ppo")
    assert bundle["plan"]["id"] == "PLAN-001"
    assert sorted(run["id"] for run in bundle["runs"]) == [
        "t2p-ppo-s1",
        "t2p-ppo-s2",
        "t2p-trpo-s1",
        "t2p-trpo-s2",
    ]
    assert [doc["id"] for doc in bundle["analysisDocs"]] == ["t2p-analysis"]
    assert bundle["evidence"]
    assert bundle["results"][0]["id"] == "RES-PLAN-001"
    methodology = bundle["methodology"]
    assert methodology["origin"] == "methodology"
    assert methodology["tests"] == ["DSN-0001"]
    assert methodology["produced"] == ["FND-0001", "FND-0002"]
    assert {row["status"] for row in bundle["decisions"]} == {"confirmed"}


def test_the_vault_and_the_bundle_carry_synthetic_labelling():
    ok("demo", "init")
    project = demo_dir() / "vault/Research/trpo-to-ppo"
    figure = (
        demo_dir() / "vault/Attachments/trpo/trpo-vs-ppo.svg"
    ).read_text(encoding="utf-8")
    assert "Synthetic data: TRPO vs PPO-clip" in figure
    assert "not training output" in (
        project / "results/RES--PLAN-001 Two-arm readout.md"
    ).read_text(encoding="utf-8")
    assert "synthetic" in (
        project / "evidence/EV--PLAN-001 Two-arm comparison.md"
    ).read_text(encoding="utf-8").lower()
    returns = (
        data_home() / "workspaces/ppo-runs/doc-assets/t2p-analysis/returns.csv"
    ).read_text(encoding="utf-8")
    assert returns.splitlines()[0].endswith("synthetic")


# ---- the Web UI -------------------------------------------------------------


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from expnote.web import create_app
    from expnote.workspace import resolve_workspace

    ok("demo", "init")
    ctx = resolve_workspace(workspace="ppo-runs")
    return TestClient(
        create_app(ctx.root, state_dir=ctx.workspace_dir, research=True)
    )


def test_research_endpoints_serve_the_sample(client):
    base = "/api/research/projects/ppo"
    for path in (
        f"{base}/home",
        f"{base}/methodology",
        f"{base}/plans/PLAN-001/bundle",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.json()
        assert body["ok"] is True, path
    image = client.get(f"{base}/image/trpo-vs-ppo.svg")
    assert image.status_code == 200
    assert "svg" in image.headers["content-type"]
    assert b"Synthetic data" in image.content


def test_demo_overview_routes_answer_annotations_flag(client):
    base = "/api/research/projects/ppo"
    plan = client.get(f"{base}/plans/PLAN-001", params={"annotations": "1"})
    assert plan.status_code == 200, plan.text
    block = plan.json()["data"]["annotation"]
    # PLAN-001 carries two published Overview annotations in the sample
    # (F7): registered as DOC-0004 with doc-scoped addresses.
    assert block["kind"] == "plan" and block["registered"] is True
    assert block["docId"] == "DOC-0004"
    assert block["scope"] == {"kind": "doc", "id": "DOC-0004"}
    assert [
        (row["id"], row["address"], row["label"], row["scope"])
        for row in block["annotations"]
    ] == [
        ("ANN-0003", "DOC-0004/ANN-1", "ANN-1", {"kind": "doc", "id": "DOC-0004"}),
        ("ANN-0004", "DOC-0004/ANN-2", "ANN-2", {"kind": "doc", "id": "DOC-0004"}),
    ]
    assert block["versionSeq"] == 1 and block["currentRecorded"] is True
    assert block["capabilities"]["decide"] is False
    assert block["capabilities"]["recordVersion"] is True
    # The other Overview routes answer the flag too.
    ev = client.get(
        f"{base}/ev/EV--PLAN-001 Two-arm comparison", params={"annotations": "1"}
    )
    assert ev.status_code == 200, ev.text
    assert ev.json()["data"]["annotation"]["kind"] == "evidence"
    result = client.get(
        f"{base}/note/RES--PLAN-001 Two-arm readout", params={"annotations": "1"}
    )
    assert result.status_code == 200, result.text
    assert result.json()["data"]["annotation"]["kind"] == "result"
    # The methodology document keeps its two scoped annotations on v1.
    doc = client.get(f"{base}/discussions/docs/DOC-0001", params={"version": "1"})
    assert doc.status_code == 200, doc.text
    assert [
        (row["id"], row["address"], row["label"])
        for row in doc.json()["data"]["annotations"]
    ] == [
        ("ANN-0001", "DOC-0001/ANN-1", "ANN-1"),
        ("ANN-0002", "DOC-0001/ANN-2", "ANN-2"),
    ]


def test_run_docs_and_benchmark_endpoints_serve_the_sample(client):
    doc = client.get("/api/docs/t2p-analysis")
    assert doc.status_code == 200 and doc.json()["id"] == "t2p-analysis"
    chart = client.get("/api/docs/t2p-analysis/charts/returns")
    assert chart.status_code == 200
    body = chart.json()
    assert body["available"] is True and body["type"] == "series"
    assert body["plotly"]["data"]
    benchmark = client.get("/api/benchmarks/trpo-vs-ppo")
    assert benchmark.status_code == 200
    assert {row["title"] for row in benchmark.json()["algos"]} == {
        "TRPO",
        "PPO-clip",
        "Adaptive-KL",
    }
    run = client.get("/api/runs/t2p-trpo-s1")
    assert run.status_code == 200


def test_web_demo_initializes_the_sample(monkeypatch):
    started = {}

    def fake_run(app_obj, host, port, log_level):
        started.update(host=host, port=port)

    monkeypatch.setattr("uvicorn.run", fake_run)
    monkeypatch.setenv("EXPNOTE_NO_BROWSER", "1")
    result = runner.invoke(app, ["web", "--demo", "--no-open", "--port", "1"])
    assert result.exit_code == 0, result.output
    assert started == {"host": "127.0.0.1", "port": 1}
    assert "expnote demo:" in result.output
    assert (demo_dir() / ".expnote-demo.json").is_file()


def test_web_demo_refuses_a_workspace_option(tmp_path):
    for extra in (["--workspace", "foo"], ["--workspace-dir", str(tmp_path)]):
        result = runner.invoke(app, ["web", "--demo", *extra, "--no-open"])
        assert result.exit_code == 2
        assert "--demo cannot be combined" in result.output
    assert not demo_dir().exists()


def test_demo_open_and_web_demo_emit_clean_errors_without_traceback(tmp_path):
    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "keep.txt").write_text("mine", encoding="utf-8")
    open_res = runner.invoke(app, ["demo", "open", "--dir", str(junk), "--no-open"])
    assert open_res.exit_code == 5
    assert "DEMO_DIR_NOT_EMPTY" in open_res.output
    assert "Traceback" not in open_res.output

    demo_dir().mkdir(parents=True)
    (demo_dir() / "keep.txt").write_text("mine", encoding="utf-8")
    web_res = runner.invoke(app, ["web", "--demo", "--no-open"])
    assert web_res.exit_code == 5
    assert "DEMO_DIR_NOT_EMPTY" in web_res.output
    assert "Traceback" not in web_res.output


def test_demo_open_initializes_and_serves(monkeypatch):
    started = {}

    def fake_run(app_obj, host, port, log_level):
        started.update(host=host, port=port)

    monkeypatch.setattr("uvicorn.run", fake_run)
    monkeypatch.setenv("EXPNOTE_NO_BROWSER", "1")
    result = runner.invoke(app, ["demo", "open", "--no-open", "--port", "1"])
    assert result.exit_code == 0, result.output
    assert started == {"host": "127.0.0.1", "port": 1}
    assert (demo_dir() / ".expnote-demo.json").is_file()


# ---- reset and remove -------------------------------------------------------


def test_reset_rebuilds_a_clean_sample(sample_clock):
    ok("demo", "init")
    (demo_dir() / "vault/stray.md").write_text("stray", encoding="utf-8")
    data = ok("demo", "reset")
    assert data["initialized"] is True and data["removed"]["removed"] is True
    assert not (demo_dir() / "vault/stray.md").exists()
    assert ok("check", "--project", "ppo")["summary"]["fail"] == 0


def test_remove_deletes_the_sample_its_state_and_its_registrations():
    ok("demo", "init")
    project = demo_dir() / "vault/Research/trpo-to-ppo"
    data = ok("demo", "remove")
    assert data["removed"] is True
    assert not demo_dir().exists()
    assert not project.exists()
    assert not (data_home() / "research/projects/ppo").exists()
    assert not (data_home() / "workspaces/ppo-runs").exists()
    assert "ppo" not in project_entries()
    assert "workspace.ppo-runs.dir" not in workspace_registry()
    assert research_available() is False
    again = run("demo", "remove")
    assert again["_exit"] == 3 and again["error"]["code"] == "DEMO_NOT_FOUND"


def test_remove_refuses_when_the_marker_and_the_project_disagree():
    ok("demo", "init")
    marker = demo_dir() / ".expnote-demo.json"
    payload = json.loads(marker.read_text(encoding="utf-8"))
    payload["projectDir"] = "/tmp/elsewhere"
    marker.write_text(json.dumps(payload), encoding="utf-8")
    body = run("demo", "remove")
    assert body["_exit"] == 5
    assert body["error"]["code"] == "DEMO_MARKER_MISMATCH"
    assert demo_dir().is_dir()
    assert "ppo" in project_entries()


def test_remove_refuses_a_directory_that_is_not_the_sample(tmp_path):
    target = tmp_path / "not-the-sample"
    target.mkdir()
    (target / ".expnote-demo.json").write_text(
        json.dumps({"id": "someone-else"}), encoding="utf-8"
    )
    body = run("demo", "remove", "--dir", target)
    assert body["_exit"] == 5
    assert body["error"]["code"] == "DEMO_MARKER_MISMATCH"
    assert target.is_dir()


def test_robotics_demo_runs_show_the_run_template_feature(client):
    topics = {
        row["title"]: row
        for row in client.get("/api/collections/default/topics").json()
    }
    robotics = topics["Arm policy evaluation (robotics)"]
    assert robotics["template_id"] == "robotics-policy-eval"
    assert topics["Two-arm baseline"]["template_id"] == "ml-rl"

    catalog = {
        row["id"]: row for row in client.get("/api/run-templates").json()["templates"]
    }
    assert catalog["robotics-policy-eval"]["source"] == "builtin"

    rigs = client.get("/api/rigs").json()
    assert [(rig["id"], rig["current_rev"]) for rig in rigs] == [("demo-arm", 2)]
    head = client.get("/api/rigs/demo-arm").json()
    assert [rev["rev"] for rev in head["revisions"]] == [1, 2]

    old = client.get("/api/runs/rt-eval-a").json()
    new = client.get("/api/runs/rt-eval-b").json()
    assert new["template_id"] == "robotics-policy-eval"
    assert old["metadata"]["robotics.rig"] == {"id": "demo-arm", "rev": 1}
    assert new["metadata"]["robotics.rig"] == {"id": "demo-arm", "rev": 2}
    assert old["metadata"]["robotics.success"]["k"] == 11
    assert new["metadata"]["robotics.success"] == {
        "k": 14,
        "n": 20,
        "ci_method": "wilson",
    }
    assert {a["kind"] for a in new["artifacts"]} == {"trials", "image"}

    by_kind = {a["kind"]: a["id"] for a in new["artifacts"]}
    rows = client.get(f"/api/runs/rt-eval-b/artifacts/{by_kind['trials']}/rows")
    assert rows.status_code == 200, rows.text
    outcomes = [row["outcome"] for row in rows.json()["rows"]]
    assert len(outcomes) == 20 and outcomes.count("success") == 14
    image = client.get(f"/api/runs/rt-eval-b/artifacts/{by_kind['image']}/file")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG\r\n\x1a\n")
    verify = ok("artifact", "verify", "rt-eval-b", "--workspace", "ppo-runs")
    assert {row["status"] for row in verify} == {"ok"}

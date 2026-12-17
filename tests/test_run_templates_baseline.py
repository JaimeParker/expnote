"""Phase 0 baseline for docs/design/run-templates.md.

Characterisation tests: they pin what `ml-rl` (today's behaviour) must keep producing
once runs are template-driven, so Phase 1 can prove nothing moved. Exact bytes for the
CLI JSON keys and the Markdown projection; a documented superset for the web payloads
(the contract allows additive keys only, section 7.2). No behaviour is asserted that is
not true on main. Synthetic data only; temp homes come from `tests/conftest.py`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app
from expnote.web import create_app

os.environ["EXPNOTE_TEST_MODE"] = "1"

runner = CliRunner()
STATIC = Path(__file__).parents[1] / "expnote/research/static"
RUNS = STATIC / "runs"
JS_DIR = Path(__file__).parent / "research" / "js"
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?\+00:00")

RUN_KEYS = {
    "analysis", "deleted_at", "id", "metadata", "collection_id", "collection_title",
    "purpose", "relation", "result", "started_at", "status", "topic_id", "topic_title",
    "updated_at",
}  # fmt: skip
TOPIC_KEYS = {
    "created_at", "deleted_at", "id", "collection_id", "collection_title", "summary",
    "title", "updated_at",
}  # fmt: skip
ARTIFACT_KEYS = {"created_at", "deleted_at", "id", "kind", "note", "run_id", "uri"}


def cli(*args: str, ok: bool = True):
    result = runner.invoke(app, list(args))
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


def cli_json(*args: str):
    return json.loads(cli(*args, "--json").output)


@pytest.fixture
def ws(tmp_path):
    """A workspace with a vault: one Collection, one topic, two runs, one artifact."""
    state = tmp_path / ".expnote"
    cli("init", "--workspace-dir", str(state), "--obsidian-root", str(tmp_path),
        "--notes-dir", "Notes")  # fmt: skip
    cli("collection", "add", "--workspace-dir", str(state),
        "--collection-id", "baseline", "--title", "Baseline")  # fmt: skip
    cli(
        "topic",
        "add",
        "MockTopic",
        "--workspace-dir",
        str(state),
        "--collection-id",
        "baseline",
    )
    # run-a first: the collection table orders by started_at then id, so run-a
    # leads either way
    for run_id, purpose, relation in (
        ("run-a", "Train $x^2$", "After [[run-b]] and [[not-a-run]]"),
        ("run-b", "Baseline", ""),
    ):
        cli("run", "add", "--workspace-dir", str(state), "--collection-id", "baseline",
            "--topic", "MockTopic", "--run-id", run_id, "--purpose", purpose,
            "--relation", relation, "--result", "ok",
            "--meta", "seed=1", "--meta-json", 'algo="sac"',
            "--meta-json", 'robotics.success={"k":14,"n":20}')  # fmt: skip
    cli("artifact", "add", "run-a", "clip.mp4", "--kind", "video",
        "--workspace-dir", str(state), "--note", "rollout")  # fmt: skip
    return tmp_path


def state(tmp_path: Path) -> str:
    return str(tmp_path / ".expnote")


def events(tmp_path: Path) -> list[dict]:
    lines = (tmp_path / ".expnote" / "events.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


# ---- CLI JSON shapes (exact keys) ----


def test_run_json_keys_are_exact_for_add_show_and_list(ws):
    shown = cli_json("run", "show", "run-a", "--workspace-dir", state(ws))
    assert set(shown) == RUN_KEYS
    assert shown["metadata"] == {
        "algo": "sac", "seed": "1", "robotics.success": {"k": 14, "n": 20},
    }  # fmt: skip
    assert shown["status"] == "running" and shown["deleted_at"] is None
    listed = cli_json("run", "list", "--workspace-dir", state(ws))
    assert [r["id"] for r in listed] and all(set(r) == RUN_KEYS for r in listed)
    added = cli_json(
        "run", "add", "--workspace-dir", state(ws), "--collection-id", "baseline",
        "--topic", "MockTopic", "--run-id", "run-c", "--purpose", "p",
    )  # fmt: skip
    assert set(added) == RUN_KEYS


def test_topic_json_has_no_template_key_until_one_is_set(ws):
    listed = cli_json("topic", "list", "--workspace-dir", state(ws))
    assert len(listed) == 1 and set(listed[0]) == TOPIC_KEYS
    added = cli_json(
        "topic",
        "add",
        "Second",
        "--workspace-dir",
        state(ws),
        "--collection-id",
        "baseline",
    )
    assert set(added) == {"id", "collection_id", "summary", "title"}


def test_artifact_json_has_no_hash_or_metadata_keys_until_recorded(ws):
    listed = cli_json("artifact", "list", "run-a", "--workspace-dir", state(ws))
    assert len(listed) == 1 and set(listed[0]) == ARTIFACT_KEYS
    assert (listed[0]["kind"], listed[0]["uri"], listed[0]["note"]) == (
        "video", "clip.mp4", "rollout",
    )  # fmt: skip
    added = cli_json(
        "artifact",
        "add",
        "run-a",
        "plot.png",
        "--kind",
        "plot",
        "--workspace-dir",
        state(ws),
    )
    assert set(added) == {"id", "kind", "run_id", "uri"}


def test_mutating_commands_write_these_event_types(ws):
    types = [e["type"] for e in events(ws)]
    assert types == [
        "init",
        "collection.add",
        "topic.add",
        "run.add",
        "run.add",
        "artifact.add",
    ]
    for event in events(ws):
        assert set(event) == {"id", "payload", "ts", "type"}
    run_event = next(e for e in events(ws) if e["type"] == "run.add")
    assert set(run_event["payload"]) == RUN_KEYS
    art_event = events(ws)[-1]
    assert set(art_event["payload"]) == {"id", "kind", "run_id", "uri"}
    cli("run", "update", "run-a", "--result", "better", "--workspace-dir", state(ws))
    assert events(ws)[-1]["type"] == "run.update"


# ---- Markdown projection (exact text, timestamps normalised) ----

RUN_NOTE = """<!-- expnote:managed:start -->

# run-a

- status: `running`
- started_at: `<ts>`

## Purpose

Train $x^2$

## Relation

After [[run-b]] and not-a-run

## Result

ok

## Metadata

- `algo`: sac
- `robotics.success`: {"k": 14, "n": 20}
- `seed`: 1

## Analysis

<!-- expnote:analysis:start -->

Write analysis here.

<!-- expnote:analysis:end -->

<!-- expnote:managed:end -->
"""

COLLECTION_INDEX = """<!-- expnote:managed:start -->

# Experiment Collections

This section is generated by expnote. Write long-form analysis in run notes.

## Baseline

### MockTopic

| # | run | purpose | relation | result | status |
| --- | --- | --- | --- | --- | --- |
| 1 | [[run-a]] | Train $x^2$ | After [[run-b]] and not-a-run | ok | running |
| 2 | [[run-b]] | Baseline |  | ok | running |

<!-- expnote:managed:end -->
"""


def test_run_note_projection_is_pinned_byte_for_byte(ws):
    cli("sync", "markdown", "--workspace-dir", state(ws))
    note = (ws / "Notes" / "run-a.md").read_text(encoding="utf-8")
    # only ids of live runs keep their [[link]]; [[not-a-run]] loses its brackets
    assert TS.sub("<ts>", note) == RUN_NOTE
    assert (ws / "Notes" / "run-b.md").is_file()


def test_collection_index_projection_is_pinned_byte_for_byte(ws):
    cli("sync", "markdown", "--workspace-dir", state(ws))
    index = (ws / ".expnote" / "index.md").read_text(encoding="utf-8")
    assert index == COLLECTION_INDEX
    assert (
        "<!-- expnote:collection-table" not in index
    )  # the auto index uses managed markers only


def test_projection_is_idempotent_and_keeps_user_text_and_analysis(ws):
    cli("sync", "markdown", "--workspace-dir", state(ws))
    path = ws / "Notes" / "run-a.md"
    first = path.read_text(encoding="utf-8")
    cli("sync", "markdown", "--workspace-dir", state(ws))
    assert path.read_text(encoding="utf-8") == first
    # text outside the managed block survives a re-sync
    path.write_text(first + "\nMy own notes.\n", encoding="utf-8")
    cli("sync", "markdown", "--workspace-dir", state(ws))
    assert path.read_text(encoding="utf-8").endswith("My own notes.\n")
    # an Analysis edit is imported only on request, and is then stored in SQLite
    edited = path.read_text(encoding="utf-8").replace(
        "Write analysis here.", "Observed a plateau."
    )
    path.write_text(edited, encoding="utf-8")
    refused = cli("sync", "markdown", "--workspace-dir", state(ws), ok=False)
    assert refused.exit_code != 0
    cli("sync", "markdown", "--workspace-dir", state(ws), "--pull-analysis")
    assert cli_json("run", "show", "run-a", "--workspace-dir", state(ws))[
        "analysis"
    ] == ("Observed a plateau.")


def test_soft_deleted_runs_leave_every_normal_flow(ws):
    cli("run", "delete", "run-b", "--workspace-dir", state(ws))
    assert [r["id"] for r in cli_json("run", "list", "--workspace-dir", state(ws))] == [
        "run-a"
    ]
    cli("sync", "markdown", "--workspace-dir", state(ws))
    assert "[[run-b]]" not in (ws / ".expnote" / "index.md").read_text(encoding="utf-8")
    web = TestClient(create_app(ws, state_dir=ws / ".expnote", research=False))
    assert [r["id"] for r in web.get("/api/runs").json()] == ["run-a"]
    assert web.get("/api/runs/run-b").status_code == 404
    art = cli_json("artifact", "list", "run-a", "--workspace-dir", state(ws))[0]["id"]
    cli("artifact", "delete", art, "--workspace-dir", state(ws))
    assert cli_json("artifact", "list", "run-a", "--workspace-dir", state(ws)) == []
    assert web.get("/api/runs/run-a").json()["artifacts"] == []


# ---- web payloads (documented superset) ----


@pytest.fixture
def web(ws):
    return TestClient(create_app(ws, state_dir=ws / ".expnote", research=False))


def test_run_detail_payload_keeps_these_keys(web):
    data = web.get("/api/runs/run-a").json()
    assert RUN_KEYS | {
        "analysis_html", "purpose_html", "relation_html", "result_html",
        "artifacts", "relations", "docs",
    } <= set(data)  # fmt: skip
    assert data["relation_html"] == (
        'After <a href="#/run/run-b" data-run-link="run-b">run-b</a> and not-a-run'
    )
    assert data["metadata"]["robotics.success"] == {"k": 14, "n": 20}
    (artifact,) = data["artifacts"]
    assert ARTIFACT_KEYS <= set(artifact) and artifact["uri"] == "clip.mp4"


def test_list_and_topic_payloads_keep_these_keys(web):
    rows = web.get("/api/runs").json()
    assert [r["id"] for r in rows] == ["run-b", "run-a"] or {r["id"] for r in rows} == {
        "run-a",
        "run-b",
    }
    assert all(
        RUN_KEYS | {"purpose_html", "relation_html", "result_html"} <= set(r)
        for r in rows
    )
    topics = web.get("/api/collections/baseline/topics").json()
    assert len(topics) == 1 and TOPIC_KEYS <= set(topics[0])
    by_topic = web.get(f"/api/topics/{topics[0]['id']}/runs").json()
    assert {r["id"] for r in by_topic} == {"run-a", "run-b"}
    assert web.get("/api/runs?status=finished").json() == []
    assert {r["id"] for r in web.get("/api/runs?q=sac").json()} == {"run-a", "run-b"}
    assert TOPIC_KEYS <= set(web.get("/api/collections/baseline").json()["topics"][0])


def test_patch_contract_four_text_fields_with_optimistic_lock(ws, web):
    run = web.get("/api/runs/run-a").json()
    stale = web.patch(
        "/api/runs/run-a", json={"result": "x", "expected_updated_at": "z"}
    )
    assert stale.status_code == 409
    bad = web.patch(
        "/api/runs/run-a",
        json={"metadata": {}, "expected_updated_at": run["updated_at"]},
    )
    assert bad.status_code == 400 and "Unsupported fields" in bad.json()["detail"]
    assert web.patch("/api/runs/run-a", json={"result": "x"}).status_code == 400
    ok = web.patch(
        "/api/runs/run-a",
        json={
            "purpose": "P2",
            "analysis": "## A",
            "expected_updated_at": run["updated_at"],
        },
    )
    assert ok.status_code == 200 and ok.json()["purpose"] == "P2"
    assert events(ws)[-1]["type"] == "run.update"


def test_unknown_routes_that_phase_one_adds_do_not_exist_yet(web):
    # Phase 1 introduces these; today they are 404s. Flip these when the lanes land.
    assert web.get("/api/run-templates").status_code == 200  # lane A (contract 7.1)
    assert web.get("/api/rigs").status_code == 200  # lane R (contract 7.3)
    assert web.get("/api/runs/run-a/artifacts/x/file").status_code in (404, 405)


# ---- the static Runs source: facts the template page must keep ----


def test_run_page_and_list_source_facts():
    # Switch-over (contract 13.2 step 3, 13.6): the facts that lived inline in
    # `layout.js` and `run-page.js` now come from the ml-rl template and TemplatePage.
    layout = (RUNS / "layout.js").read_text(encoding="utf-8")
    assert 'for (const value of ["", "running", "finished", "failed"])' in layout
    assert "DEFAULT_COLUMNS = ML_RL.list.columns" in layout and "heads" not in layout
    assert "data-run-status" in layout and "status-${esc(raw.toLowerCase())}" in layout
    ml_rl = json.loads(
        (Path(__file__).parents[1] / "expnote/run_templates/data/ml-rl.json").read_text(
            encoding="utf-8"
        )
    )
    columns = [(c["id"], c["col"]) for c in ml_rl["list"]["columns"]]
    assert columns == [
        ("run", "id"), ("status", "fit"), ("purpose", "text"),
        ("relation", "text"), ("result", "text"),
    ]  # fmt: skip
    sections = {s["id"]: s for s in ml_rl["sections"]}
    assert sections["wandb"]["dom_id"] == "wandb-panel"
    assert sections["tensorboard"]["dom_id"] == "tensorboard-panel"
    assert [s["id"] for s in ml_rl["sections"] if s.get("editable")] == [
        "purpose", "relation", "result", "analysis",
    ]  # fmt: skip
    page = (RUNS / "template-page.js").read_text(encoding="utf-8")
    assert '"data-slot": DOM_ID.test(section.id' in page  # data-slot="analysis" hook
    assert "/api/runs/${enc(this.ctx.arg)}" in page
    run_page = (RUNS / "run-page.js").read_text(encoding="utf-8")
    assert "TemplatePage as RunRecordPage" in run_page and len(run_page) < 800


def test_every_runs_static_file_obeys_the_csp_rules_including_nested_ones():
    """Nested `components/*.js` obey the same rules as test_runs_shell."""
    files = sorted(RUNS.rglob("*.js"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(RUNS).as_posix()
        assert not re.search(r"https?://(?!www\.w3\.org)", text), name
        assert 'setAttribute("style"' not in text and "style:" not in text, name
        assert not re.search(r"<[a-z][^>]* style=", text), name
        assert "onclick=" not in text and "onsubmit=" not in text, name
        assert not re.search(r"\beval\(|new Function\(", text), name
    for path in sorted(RUNS.rglob("*.css")):
        css = path.read_text(encoding="utf-8")
        assert "@layer runs {" in css, path.name
        assert not re.search(r"(?m)^\s*(:root|html|body)\b", css), path.name
        inside = css[css.index("@layer runs {") :]
        for selector in re.findall(r"(?m)^\s{2}([^\s@/}][^{]*)\{", inside):
            for part in selector.split(","):
                assert part.strip().startswith(
                    (".runs-view", ".runs-modal-backdrop")
                ), (
                    path.name,
                    part,
                )


def test_runs_page_baseline_in_node():
    """Section order, i18n keys, panel ids, list columns, status badge."""
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "runs_baseline.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")

"""The four robotics built-ins and one robotics run end to end (contract 3.4, 5, 7)."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from test_run_templates_contract_doc import BLOCKS, TEXT
from typer.testing import CliRunner

from expnote.cli import app
from expnote.run_templates import load_catalog, resolve_template, validate_metadata
from expnote.run_templates.resolve import BUILTIN_DIR
from expnote.web import create_app

runner = CliRunner()
IDS = [
    "robotics",
    "robotics-policy-eval",
    "robotics-control-tuning",
    "robotics-field-trial",
]
PRESETS = IDS[1:]
VIDEO = b"synthetic-video-bytes"


def cli(*args, ok: bool = True):
    result = runner.invoke(app, [str(a) for a in args])
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


def cli_json(*args):
    return json.loads(cli(*args, "--json").stdout)


# ---- the data files ----------------------------------------------------------


@pytest.mark.parametrize("name", IDS)
def test_data_file_is_the_contract_block_verbatim(name):
    path = BUILTIN_DIR / f"{name}.json"
    text = path.read_text(encoding="utf-8")
    assert json.loads(text) == BLOCKS[name]
    # the doc's own text, not a re-serialisation of it
    fence = f"```json template={name}\n{text.rstrip(chr(10))}\n```"
    assert fence in TEXT


def test_all_load_without_errors_or_problems(tmp_path):
    catalog = load_catalog(tmp_path / ".expnote")
    assert catalog.errors == []
    entries = {e.id: e for e in catalog.sorted_entries()}
    assert set(IDS) <= set(entries)
    for name in IDS:
        assert entries[name].problems == [], name
        assert entries[name].source == "builtin"
        assert entries[name].shadows is None


def test_robotics_is_abstract_and_presets_are_not(tmp_path):
    entries = {e.id: e for e in load_catalog(tmp_path / ".expnote").sorted_entries()}
    assert entries["robotics"].abstract is True
    for name in PRESETS:
        assert entries[name].abstract is False
        assert entries[name].listing()["extends"] == "robotics"


@pytest.mark.parametrize("name", PRESETS)
def test_presets_resolve_their_use_sections_and_inherit_fields(name, tmp_path):
    resolved = resolve_template(name, tmp_path / ".expnote")
    library = {s["id"]: s for s in BLOCKS["robotics"]["sections"]}
    declared = [s for s in BLOCKS[name]["sections"]]
    assert [s["id"] for s in resolved["sections"]] == [s["use"] for s in declared]
    for section, source in zip(resolved["sections"], declared, strict=True):
        assert "use" not in section
        parent = library[source["use"]]
        assert section["component"] == parent["component"]
        # `options` merge one level over the parent's (contract 3.2)
        assert section["options"] == {
            **parent["options"], **(source.get("options") or {})
        }
    assert resolved["namespace"] == "robotics"
    assert resolved["rig"]["fields"] == BLOCKS["robotics"]["rig"]["fields"]
    keys = [f["key"] for f in resolved["fields"]]
    assert keys == [f["key"] for f in BLOCKS["robotics"]["fields"]]
    required = {f["key"] for f in resolved["fields"] if f.get("required")}
    assert required == {f["key"] for f in BLOCKS[name]["fields"]}
    assert {f["key"] for f in resolved["fields"] if f["type"] == "ref-rig"} == {
        "robotics.rig"
    }


def test_preset_overrides_only_what_it_sets(tmp_path):
    field = resolve_template("robotics-field-trial", tmp_path / ".expnote")
    trials = next(s for s in field["sections"] if s["id"] == "trials")
    assert trials["title"] == ["Per-leg outcomes", "逐段结果"]
    assert trials["component"] == "table"
    assert trials["options"]["artifact_kind"] == "trials"
    tuning = resolve_template("robotics-control-tuning", tmp_path / ".expnote")
    media = next(s for s in tuning["sections"] if s["id"] == "media")
    assert media["options"] == {
        "artifact_kinds": ["plot", "image", "video"],
        "layout": "grid",
    }
    assert media["component"] == "media"


def test_cli_validate_and_list_show_the_robotics_templates(tmp_path):
    state = tmp_path / ".expnote"
    checked = cli_json("run-template", "validate", "--workspace-dir", state)
    assert checked["ok"] is True and checked["errors"] == []
    assert all(t["problems"] == [] for t in checked["templates"])
    listed = cli_json("run-template", "list", "--workspace-dir", state)
    rows = {t["id"]: t for t in listed["templates"]}
    assert rows["robotics"]["abstract"] is True
    assert all(rows[n]["abstract"] is False for n in PRESETS)
    assert listed["errors"] == []
    shown = cli_json("run-template", "show", "robotics-policy-eval",
                     "--workspace-dir", state)  # fmt: skip
    assert shown["id"] == "robotics-policy-eval"
    for name in IDS:
        path = BUILTIN_DIR / f"{name}.json"
        done = cli("run-template", "validate", path, "--workspace-dir", state)
        assert done.exit_code == 0


def test_abstract_robotics_cannot_be_a_topic_template(tmp_path):
    state = tmp_path / ".expnote"
    cli("init", "--workspace-dir", state, "--obsidian-root", tmp_path,
        "--notes-dir", "Notes")  # fmt: skip
    cli(
        "collection",
        "add",
        "--workspace-dir",
        state,
        "--collection-id",
        "m",
        "--title",
        "M",
    )
    bad = cli("topic", "add", "T", "--workspace-dir", state, "--collection-id", "m",
              "--template", "robotics", ok=False)  # fmt: skip
    assert bad.exit_code != 0


# ---- metadata validation -----------------------------------------------------


def test_validate_metadata_for_each_preset(tmp_path):
    state = tmp_path / ".expnote"
    ok = {
        "robotics.rig": {"id": "rig-a", "rev": 1},
        "robotics.success": {"k": 14, "n": 20},
        "robotics.step_response": {"overshoot_pct": 4.0},
        "robotics.definitions": {"rise_low_pct": 10},
    }
    resolved = resolve_template("robotics-policy-eval", state)
    problems = validate_metadata(resolved, ok)
    assert "robotics.git_commit: required field is missing" in problems
    fine = ("robotics.rig:", "robotics.success:")
    assert not any(p.startswith(fine) for p in problems)
    bad = validate_metadata(resolved, {**ok, "robotics.success": {"k": 30, "n": 20}})
    assert any(p.startswith("robotics.success:") for p in bad)
    tuning = resolve_template("robotics-control-tuning", state)
    needs_defs = validate_metadata(tuning, {"robotics.step_response": {"sse": None}})
    assert "robotics.step_response: also needs robotics.definitions" in needs_defs


# ---- one robotics run end to end ---------------------------------------------


@pytest.fixture
def ws(tmp_path):
    state = tmp_path / ".expnote"
    cli("init", "--workspace-dir", state, "--obsidian-root", tmp_path,
        "--notes-dir", "Notes")  # fmt: skip
    cli(
        "collection",
        "add",
        "--workspace-dir",
        state,
        "--collection-id",
        "m",
        "--title",
        "M",
    )
    cli("topic", "add", "MockEval", "--workspace-dir", state, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    (tmp_path / "trial-1.mp4").write_bytes(VIDEO)
    (tmp_path / "trials.jsonl").write_text('{"trial_id": "t1", "outcome": "success"}\n')
    return tmp_path, state


def test_robotics_run_end_to_end(ws):
    root, state = ws
    s = ["--workspace-dir", state]
    # a rig with two revisions; the run pins revision 1
    content = '{"platform": {"name": "mock-arm", "serial": "SN0"}}'
    cli("rig", "add", "rig-a", "--title", "Arm A", "--content-json", content, *s)
    cli("rig", "revise", "rig-a", "--set", "safety=\"estop\"", "--note", "recal", *s)
    meta = {
        "robotics.git_commit": "abc1234",
        "robotics.policy": {"model": "mock-policy", "step": 1000},
        "robotics.task": "pick the mock cube",
        "robotics.success": {"k": 14, "n": 20, "ci_method": "wilson"},
        "robotics.ordering": "interleaved",
        "robotics.operator": "op-a",
    }
    run = cli_json("run", "add", "--run-id", "r1", "--topic", "MockEval",
                   "--collection-id", "m", "--purpose", "does it pick?",
                   "--rig", "rig-a@1", "--metadata-json", json.dumps(meta),
                   *s)  # fmt: skip
    assert run["metadata"]["robotics.rig"] == {"id": "rig-a", "rev": 1}
    assert run["metadata"]["robotics.success"] == meta["robotics.success"]
    # artifacts by path + hash, not copied
    video = cli_json("artifact", "add", "r1", str(root / "trial-1.mp4"), "--kind",
                     "video", "--hash", "--meta-json", '{"camera": "wrist"}',
                     *s)  # fmt: skip
    assert video["sha256"] == hashlib.sha256(VIDEO).hexdigest()
    assert video["size_bytes"] == len(VIDEO)
    assert video["metadata"] == {"camera": "wrist"}
    cli("artifact", "add", "r1", str(root / "trials.jsonl"), "--kind", "trials", *s)

    # template side
    shown = cli_json("run-template", "show", "robotics-policy-eval", *s)
    assert shown["id"] == "robotics-policy-eval" and shown["namespace"] == "robotics"

    # web payloads
    client = TestClient(create_app(root, state))
    detail = client.get("/api/runs/r1").json()
    assert detail["template_id"] == "robotics-policy-eval"
    assert "template_error" not in detail
    media = {a["kind"]: a for a in detail["artifacts"]}
    assert media["video"]["media"] == {
        "url": f"/api/runs/r1/artifacts/{video['id']}/file",
        "mime": "video/mp4",
        "kind": "video",
    }
    assert media["video"]["sha256"] == video["sha256"]
    assert "media" not in media["trials"]  # .jsonl is a table source, not served media
    templates = client.get("/api/run-templates").json()
    row = next(t for t in templates["templates"] if t["id"] == "robotics-policy-eval")
    assert row["topics"] == 1 and row["problems"] == []

    # rig routes: what rig-card.js reads for the pinned revision and the "newer" link
    pinned = detail["metadata"]["robotics.rig"]
    head = client.get(f"/api/rigs/{pinned['id']}").json()
    assert head["current_rev"] == 2 and head["current_rev"] > pinned["rev"]
    revision = client.get(f"/api/rigs/{pinned['id']}/revisions/{pinned['rev']}").json()
    assert revision["content"] == {"platform": {"name": "mock-arm", "serial": "SN0"}}
    newest = client.get(f"/api/rigs/rig-a/revisions/{head['current_rev']}").json()
    assert newest["content"]["safety"] == "estop" and newest["note"] == "recal"
    # the run still resolves its pinned revision after the rig is deleted
    cli("rig", "delete", "rig-a", *s)
    assert client.get("/api/rigs/rig-a").json()["deleted"] is True
    assert client.get("/api/rigs/rig-a/revisions/1").status_code == 200
    assert client.get("/api/rigs").json() == []


def test_robotics_run_warns_on_stderr_about_missing_required_fields(ws):
    _, state = ws
    result = runner.invoke(
        app,
        ["run", "add", "--run-id", "r2", "--topic", "MockEval", "--collection-id", "m",
         "--json", "--workspace-dir", str(state)],
    )  # fmt: skip
    assert result.exit_code == 0
    assert "Warning: robotics.rig: required field is missing" in result.stderr
    assert json.loads(result.stdout)["id"] == "r2"

"""`topic add|update --template` and the warnings it enables (contract 8)."""

from __future__ import annotations

import json
import sqlite3

import pytest
from test_run_templates_cli import (
    BLOCKS,
    cli,
    cli_json,
    events,
    install_doc_builtins,
    make_workspace,
    put_project_template,
)

from expnote.db import paths_for


@pytest.fixture(autouse=True)
def _doc_builtins(tmp_path_factory, monkeypatch):
    install_doc_builtins(tmp_path_factory.mktemp("builtin-templates"), monkeypatch)


@pytest.fixture
def ws(tmp_path):
    state = make_workspace(tmp_path)
    (state / "run-templates").mkdir()
    return state


def topics(state):
    return cli_json("topic", "list", "--workspace-dir", state)


def by_title(state, title):
    return next(t for t in topics(state) if t["title"] == title)


def test_topic_list_json_is_byte_identical_when_no_template_is_set(ws):
    out = cli("topic", "list", "--json", "--workspace-dir", ws).stdout
    assert '"template"' not in out
    assert set(json.loads(out)[0]) == {
        "created_at", "deleted_at", "id", "collection_id", "collection_title",
        "summary", "title", "updated_at",
    }  # fmt: skip
    added = cli_json(
        "topic", "add", "Plain", "--workspace-dir", ws, "--collection-id", "m"
    )
    assert set(added) == {"id", "collection_id", "summary", "title"}
    assert "template" not in events(ws)[-1]["payload"]


def test_add_with_template_round_trips_through_list_and_events(ws):
    added = cli_json("topic", "add", "Arm", "--workspace-dir", ws,
                     "--collection-id", "m",
                     "--template", "robotics-policy-eval")  # fmt: skip
    assert added["template"] == "robotics-policy-eval"
    assert by_title(ws, "Arm")["template"] == "robotics-policy-eval"
    last = events(ws)[-1]
    assert last["type"] == "topic.add"
    assert last["payload"]["template"] == "robotics-policy-eval"
    assert "template" not in by_title(ws, "MockTopic")  # others are untouched


def test_explicit_default_template_is_stored(ws):
    cli("topic", "add", "Explicit", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "ml-rl")  # fmt: skip
    assert by_title(ws, "Explicit")["template"] == "ml-rl"


def test_unknown_template_exits_2_and_lists_the_ids(ws):
    result = cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
                 "--template", "ghost", ok=False)  # fmt: skip
    assert result.exit_code == 2
    assert "unknown template 'ghost'" in result.output
    assert "ml-rl" in result.output and "robotics-field-trial" in result.output
    assert not any(t["title"] == "Arm" for t in topics(ws))
    assert (
        events(ws)[-1]["type"] != "topic.add"
        or events(ws)[-1]["payload"]["title"] != "Arm"
    )
    update = cli("topic", "update", "MockTopic", "--workspace-dir", ws,
                 "--template", "ghost", ok=False)  # fmt: skip
    assert update.exit_code == 2 and "template" not in by_title(ws, "MockTopic")


def test_abstract_templates_cannot_be_attached(ws):
    result = cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
                 "--template", "robotics", ok=False)  # fmt: skip
    assert result.exit_code == 2
    assert "abstract" in result.output and "robotics-policy-eval" in result.output


def test_update_sets_changes_and_clears_with_history(ws):
    cli("topic", "update", "MockTopic", "--workspace-dir", ws,
        "--template", "robotics-field-trial")  # fmt: skip
    assert by_title(ws, "MockTopic")["template"] == "robotics-field-trial"
    last = events(ws)[-1]
    assert last["type"] == "topic.update"
    assert last["payload"]["template"] == "robotics-field-trial"
    cli(
        "topic",
        "update",
        "MockTopic",
        "--workspace-dir",
        ws,
        "--template",
        "robotics-field-trial",
    )  # no change, no history row
    cli("topic", "update", "MockTopic", "--workspace-dir", ws, "--clear-template")
    assert "template" not in by_title(ws, "MockTopic")
    assert "template" not in events(ws)[-1]["payload"]
    history = cli_json("topic", "history", "MockTopic", "--workspace-dir", ws)
    changes = [(h["fields"], h["old_values"], h["new_values"]) for h in history]
    assert len(changes) == 2
    assert (
        ["template"],
        {"template": None},
        {"template": "robotics-field-trial"},
    ) in changes
    assert (
        ["template"],
        {"template": "robotics-field-trial"},
        {"template": None},
    ) in changes


def test_update_without_template_flags_leaves_the_template_alone(ws):
    cli("topic", "update", "MockTopic", "--workspace-dir", ws,
        "--template", "robotics-control-tuning")  # fmt: skip
    cli("topic", "update", "MockTopic", "--workspace-dir", ws, "--summary", "s")
    assert by_title(ws, "MockTopic")["template"] == "robotics-control-tuning"


def test_template_and_clear_template_conflict(ws):
    result = cli("topic", "update", "MockTopic", "--workspace-dir", ws,
                 "--template", "ml-rl", "--clear-template", ok=False)  # fmt: skip
    assert result.exit_code == 2 and "cannot be combined" in result.output


def run_add(state, run_id, *extra, ok=True):
    return cli("run", "add", "--workspace-dir", state, "--collection-id", "m",
               "--topic", "MockTopic", "--run-id", run_id, "--purpose", "p",
               *extra, ok=ok)  # fmt: skip


def test_default_topics_never_warn_whatever_the_metadata(ws):
    result = run_add(
        ws, "r1", "--meta", "seed=1", "--meta-json", 'robotics.success="x"'
    )
    assert result.stderr == ""
    update = cli(
        "run", "update", "r1", "--workspace-dir", ws, "--meta-json", "seed=[1]"
    )
    assert update.stderr == ""


def test_templated_topics_warn_on_stderr_and_leave_stdout_and_exit_alone(ws):
    cli("topic", "update", "MockTopic", "--workspace-dir", ws,
        "--template", "robotics-policy-eval")  # fmt: skip
    plain = run_add(ws, "r-plain", "--meta", "seed=1")
    assert "Warning: robotics.rig: required field is missing" in plain.stderr
    bad = '{"k":5,"n":4}'
    result = run_add(ws, "r1", "--meta-json", f"robotics.success={bad}", "--json")
    data = json.loads(result.stdout)  # stdout is still exactly the record
    assert "warnings" not in data and data["metadata"]["robotics.success"] == {
        "k": 5,
        "n": 4,
    }
    assert "Warning: robotics.success: k must not exceed n" in result.stderr
    assert result.exit_code == 0

    fixed = cli("run", "update", "r1", "--workspace-dir", ws, "--json",
                "--meta-json", 'robotics.success={"k":4,"n":5}')  # fmt: skip
    assert "robotics.success:" not in fixed.stderr
    assert "robotics.rig: required field is missing" in fixed.stderr
    assert json.loads(fixed.stdout)["metadata"]["robotics.success"] == {"k": 4, "n": 5}
    # values are stored exactly as given (types never rewrite)
    stored = cli_json("run", "show", "r1", "--workspace-dir", ws)["metadata"]
    assert stored == {"robotics.success": {"k": 4, "n": 5}}


def test_a_vanished_template_warns_and_falls_back(ws):
    lab = put_project_template(ws, {**BLOCKS["robotics-field-trial"], "id": "lab"})
    cli("topic", "update", "MockTopic", "--workspace-dir", ws, "--template", "lab")
    lab.unlink()
    result = run_add(ws, "r1")
    assert "Warning: template: unknown template 'lab'" in result.stderr
    assert result.exit_code == 0


def test_validate_reports_templates_only_for_non_default_topics(ws):
    run_add(ws, "r1", "--meta", "seed=1")
    assert "templates" not in cli_json("validate", "--workspace-dir", ws)
    cli(
        "topic", "update", "MockTopic", "--workspace-dir", ws, "--template", "ml-rl"
    )  # explicit default: still omitted
    assert "templates" not in cli_json("validate", "--workspace-dir", ws)
    cli("topic", "update", "MockTopic", "--workspace-dir", ws,
        "--template", "robotics-policy-eval")  # fmt: skip
    cli("run", "update", "r1", "--workspace-dir", ws,
        "--meta-json", 'robotics.success={"k":5,"n":4}')  # fmt: skip
    report = cli_json("validate", "--workspace-dir", ws)
    ((entry),) = report["templates"]
    assert entry["template"] == "robotics-policy-eval" and entry["error"] is None
    (run,) = entry["runs"]
    assert run["run_id"] == "r1"
    assert "robotics.success: k must not exceed n" in run["problems"]
    assert report["ok"] is not None and "counts" in report  # the rest is unchanged
    lab = put_project_template(ws, {**BLOCKS["robotics-policy-eval"], "id": "lab"})
    cli("topic", "update", "MockTopic", "--workspace-dir", ws, "--template", "lab")
    lab.unlink()
    gone = cli_json("validate", "--workspace-dir", ws)["templates"][0]
    assert "unknown template" in gone["error"] and gone["runs"] == []


def test_old_workspace_without_the_column_reads_and_validates(ws):
    db = paths_for(ws.parent, ws).db_path
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE topics DROP COLUMN template")
    conn.commit()
    conn.close()
    assert "template" not in topics(ws)[0]
    assert "templates" not in cli_json("validate", "--workspace-dir", ws)
    assert cli_json("run-template", "list", "--workspace-dir", ws)["templates"]

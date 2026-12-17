"""`run-template list|show|validate` and the agent guide (contract 8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_run_templates_contract_doc import BLOCKS
from typer.testing import CliRunner

from expnote.cli import app
from expnote.run_templates import resolve
from expnote.workspace import config_home

runner = CliRunner()


def cli(*args, ok: bool = True):
    result = runner.invoke(app, [str(a) for a in args])
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


def cli_json(*args):
    return json.loads(cli(*args, "--json").stdout)


def make_workspace(tmp_path: Path) -> Path:
    """A workspace (`MockTopic` under collection `m`); returns the state dir."""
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
    cli("topic", "add", "MockTopic", "--workspace-dir", state, "--collection-id", "m")
    return state


def events(state: Path) -> list[dict]:
    lines = (state / "events.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def put_project_template(state: Path, doc: dict) -> Path:
    directory = state / "run-templates"
    directory.mkdir(exist_ok=True)
    path = directory / f"{doc['id']}.json"
    path.write_text(json.dumps(doc), "utf-8")
    return path


def install_doc_builtins(directory: Path, monkeypatch) -> None:
    """Built-ins are the contract's examples, whatever the data/ files hold yet."""
    for name, block in BLOCKS.items():
        (directory / f"{name}.json").write_text(json.dumps(block), "utf-8")
    monkeypatch.setattr(resolve, "BUILTIN_DIR", directory)


@pytest.fixture(autouse=True)
def _doc_builtins(tmp_path_factory, monkeypatch):
    install_doc_builtins(tmp_path_factory.mktemp("builtin-templates"), monkeypatch)


@pytest.fixture
def ws(tmp_path):
    state = make_workspace(tmp_path)
    (state / "run-templates").mkdir()
    return state


def rows(state: Path) -> dict[str, dict]:
    data = cli_json("run-template", "list", "--workspace-dir", state)
    return {row["id"]: row for row in data["templates"]}


def test_list_json_is_deterministic_and_shaped(ws):
    first = cli("run-template", "list", "--json", "--workspace-dir", ws).stdout
    assert cli("run-template", "list", "--json", "--workspace-dir", ws).stdout == first
    data = json.loads(first)
    assert data["default"] == "ml-rl" and data["errors"] == []
    ids = [row["id"] for row in data["templates"]]
    assert ids == sorted(ids) and "ml-rl" in ids
    assert set(data["templates"][0]) == {
        "id",
        "source",
        "shadows",
        "topics",
        "abstract",
    }
    by_id = rows(ws)
    assert by_id["ml-rl"] == {
        "id": "ml-rl", "source": "builtin", "shadows": None, "topics": 1,
        "abstract": False,
    }  # fmt: skip
    assert by_id["robotics"]["abstract"] is True
    assert by_id["robotics"]["source"] == "builtin"
    assert by_id["robotics-field-trial"]["topics"] == 0


def test_list_counts_topics_by_the_template_they_render_with(ws):
    cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    cli("topic", "add", "Gone", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    cli("topic", "delete", "Gone", "--workspace-dir", ws)
    by_id = rows(ws)
    assert by_id["robotics-policy-eval"]["topics"] == 1
    assert by_id["ml-rl"]["topics"] == 1  # the untemplated topic
    lab = put_project_template(ws, {**BLOCKS["robotics-policy-eval"], "id": "lab"})
    cli("topic", "add", "Lab", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "lab")  # fmt: skip
    assert rows(ws)["lab"]["topics"] == 1
    lab.unlink()
    by_id = rows(ws)  # a topic whose template vanished renders as ml-rl
    assert by_id["ml-rl"]["topics"] == 2


def test_list_text_output_and_errors_on_stderr(ws):
    (ws / "run-templates" / "broken.json").write_text("{nope")
    result = cli("run-template", "list", "--workspace-dir", ws)
    lines = result.stdout.splitlines()
    assert any(line.startswith("ml-rl") and "builtin" in line for line in lines)
    assert any(line.startswith("robotics ") and "abstract" in line for line in lines)
    assert "Warning: template 'broken' (project) skipped" in result.stderr
    assert "broken" not in result.stdout


def test_list_reports_shadowing_and_load_errors(ws, tmp_path):
    user = config_home() / "run-templates"
    user.mkdir(parents=True)
    (user / "ml-rl.json").write_text(json.dumps(BLOCKS["ml-rl"]))
    (ws / "run-templates" / "ml-rl.json").write_text(json.dumps(BLOCKS["ml-rl"]))
    (ws / "run-templates" / "colour.json").write_text(
        json.dumps({**BLOCKS["ml-rl"], "id": "colour", "colour": 1})
    )
    data = cli_json("run-template", "list", "--workspace-dir", ws)
    ml = next(row for row in data["templates"] if row["id"] == "ml-rl")
    assert (ml["source"], ml["shadows"]) == ("project", "user")
    (error,) = data["errors"]
    assert error["id"] == "colour" and "unknown key 'colour'" in error["message"]


def test_list_and_show_work_without_a_workspace(tmp_path):
    data = cli_json("run-template", "list")
    assert [row["id"] for row in data["templates"]][0] == "ml-rl"
    assert data["templates"][0]["topics"] == 0
    shown = cli_json("run-template", "show", "ml-rl")
    assert shown["id"] == "ml-rl" and shown["validation"] == "off"


def test_show_prints_the_resolved_template(ws):
    shown = cli_json("run-template", "show", "robotics-control-tuning",
                     "--workspace-dir", ws)  # fmt: skip
    assert shown["namespace"] == "robotics" and "extends" not in shown
    assert [s["id"] for s in shown["sections"]][:4] == [
        "purpose", "relation", "result", "platform"
    ]  # fmt: skip
    text = cli("run-template", "show", "ml-rl", "--workspace-dir", ws).stdout
    assert json.loads(text)["id"] == "ml-rl" and text.startswith("{\n")
    assert (
        cli_json("run-template", "show", "robotics", "--workspace-dir", ws)["id"]
        == "robotics"
    )


def test_show_unknown_id_exits_2_and_lists_the_usable_ids(ws):
    result = cli("run-template", "show", "ghost", "--workspace-dir", ws, ok=False)
    assert result.exit_code == 2
    assert "unknown template 'ghost'" in result.output
    assert "robotics-policy-eval" in result.output


def test_validate_all_exits_0_when_clean_and_1_on_errors(ws):
    clean = cli("run-template", "validate", "--json", "--workspace-dir", ws)
    data = json.loads(clean.stdout)
    assert data["ok"] is True and data["errors"] == []
    assert {t["id"] for t in data["templates"]} >= {"ml-rl", "robotics"}
    assert all(t["problems"] == [] for t in data["templates"])
    assert cli("run-template", "validate", "--workspace-dir", ws).stdout.strip() == "ok"
    (ws / "run-templates" / "loop-a.json").write_text(
        json.dumps({**BLOCKS["ml-rl"], "id": "loop-a", "extends": "loop-b"})
    )
    (ws / "run-templates" / "loop-b.json").write_text(
        json.dumps({**BLOCKS["ml-rl"], "id": "loop-b", "extends": "loop-a"})
    )
    bad = cli("run-template", "validate", "--json", "--workspace-dir", ws, ok=False)
    assert bad.exit_code == 1
    data = json.loads(bad.stdout)
    assert data["ok"] is False
    assert {e["id"] for e in data["errors"]} == {"loop-a", "loop-b"}
    text = cli("run-template", "validate", "--workspace-dir", ws, ok=False)
    assert (
        text.exit_code == 1 and "error: loop-a (project): extends cycle" in text.stdout
    )


def test_validate_one_file(ws, tmp_path):
    good = tmp_path / "mine.json"
    doc = {**BLOCKS["robotics-policy-eval"], "id": "mine"}
    good.write_text(json.dumps(doc))
    result = cli_json("run-template", "validate", good, "--workspace-dir", ws)
    assert result["ok"] is True and result["id"] == "mine" and result["errors"] == []
    assert result["path"] == str(good)

    odd = tmp_path / "odd.json"
    odd.write_text(
        json.dumps(
            {
                **doc,
                "id": "odd",
                "sections": [
                    {
                        "id": "a",
                        "component": "kv",
                        "options": {"fields": ["robotics.nope"]},
                    }
                ],
            }
        )
    )
    out = cli_json("run-template", "validate", odd, "--workspace-dir", ws)
    assert out["ok"] is True  # problems warn, they do not fail
    assert any("undeclared field 'robotics.nope'" in p for p in out["problems"])

    for name, body, needle in (
        (
            "colour.json",
            json.dumps({**doc, "id": "colour", "colour": 1}),
            "unknown key 'colour'",
        ),
        ("mismatch.json", json.dumps(doc), "must equal the file name 'mismatch'"),
        ("syntax.json", "{", "not valid UTF-8 JSON"),
        (
            "orphan.json",
            json.dumps({**doc, "id": "orphan", "extends": "ghost"}),
            "unknown template 'ghost'",
        ),
    ):
        path = tmp_path / name
        path.write_text(body)
        result = cli(
            "run-template", "validate", path, "--json", "--workspace-dir", ws, ok=False
        )
        assert result.exit_code == 1
        errors = json.loads(result.stdout)["errors"]
        assert any(needle in e for e in errors), (name, errors)
    missing = cli(
        "run-template",
        "validate",
        tmp_path / "none.json",
        "--json",
        "--workspace-dir",
        ws,
        ok=False,
    )
    assert json.loads(missing.stdout)["errors"] == ["file could not be read"]


def test_read_only_commands_write_no_events(ws):
    before = (ws / "events.jsonl").read_text()
    cli("run-template", "list", "--workspace-dir", ws)
    cli("run-template", "show", "ml-rl", "--workspace-dir", ws)
    cli("run-template", "validate", "--workspace-dir", ws)
    assert (ws / "events.jsonl").read_text() == before


def test_help_and_agent_guide_describe_the_commands():
    top = cli("--help").output
    assert "run-template" in top
    for command in ("list", "show", "validate"):
        assert command in cli("run-template", "--help").output
    guide = cli("guide", "agent").output
    for needle in (
        "run-template list", "--template", "--clear-template", "--hash",
        "--meta-json", "robotics.success", "Warning:",
    ):  # fmt: skip
        assert needle in guide, needle
    data = cli_json("guide", "agent")
    assert (
        "run-template.list" in data["commands"] and "topic.update" in data["commands"]
    )
    assert "--hash" in data["commands"]["artifact.add"]
    assert "stderr" in data["run_templates"]["warnings"]

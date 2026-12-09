"""`--help` is how agents discover commands: it must name every command."""

from __future__ import annotations

import pytest
import typer.main
from readkit import invoke

from expnote.cli import app

ROOT = typer.main.get_command(app)
RESEARCH_GROUPS = (
    "plan", "decision", "exec", "ev", "res", "deviation", "todo", "new", "project",
)  # fmt: skip


def test_top_level_help_points_research_agents_to_the_guide():
    out = " ".join(invoke("--help").output.replace("│", " ").split())
    assert "guide research" in out and "expnote next" in out
    assert "Research layer (vault)" in out and "Run registry" in out
    assert "Legacy workspace commands" in out


def test_every_top_level_command_is_still_listed():
    out = invoke("--help").output
    for name, command in ROOT.commands.items():
        if not command.hidden:
            assert name in out, name


def test_methodology_is_listed_and_discuss_is_its_hidden_alias():
    methodology, discuss = ROOT.commands["methodology"], ROOT.commands["discuss"]
    assert not methodology.hidden and discuss.hidden
    assert set(methodology.commands) == set(discuss.commands)
    out = invoke("methodology", "--help").output
    for name in ("status", "decisions", "trace", "check", "finding", "source"):
        assert name in out, name
    assert invoke("discuss", "--help").exit_code == 0


@pytest.mark.parametrize("group", RESEARCH_GROUPS)
def test_group_help_lists_every_subcommand(group):
    command = ROOT.commands[group]
    out = invoke(group, "--help").output
    assert command.commands, group
    for name in command.commands:
        assert name in out, f"{group} {name}"
    description = (command.help or "").replace("\n", " ")
    for name in command.commands:
        assert name in description, f"the {group} help line omits {name}"


def test_validate_has_help_text():
    assert "run-registry workspace" in invoke("validate", "--help").output.replace(
        "\n", " "
    ).replace("│", "")


def test_res_group_has_the_review_flow_and_no_confirm():
    assert set(ROOT.commands["res"].commands) == {"list", "publish", "submit", "review"}
    out = invoke("res", "--help").output
    assert "res submit" in out and "GUI" in out and "res confirm" not in out


def test_the_guide_names_the_review_flow_and_its_todo_kinds():
    from expnote.research.guide import RESEARCH_GUIDE

    kinds = RESEARCH_GUIDE["derivedTodoKinds"]
    assert {"res-awaiting-review", "res-returned", "res-draft"} <= set(kinds)
    assert "res-awaiting-confirmation" not in kinds
    steps = " ".join(s["run"] for s in RESEARCH_GUIDE["workflows"]["close a plan"])
    assert "res submit" in steps and "res confirm" not in steps

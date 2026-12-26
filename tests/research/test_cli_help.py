"""`--help` is how agents discover commands: it must name every command."""

from __future__ import annotations

import pytest
import typer.main
from readkit import invoke

from expnote.cli import app

ROOT = typer.main.get_command(app)
RESEARCH_GROUPS = (
    "plan", "decision", "exec", "ev", "res", "analysis", "deviation", "todo", "new",
    "project",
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


def _visible_walk(command, path="expnote"):
    """Yield (path, command) for every visible node, skipping hidden subtrees."""
    if command.hidden:
        return
    yield path, command
    for name, sub in (getattr(command, "commands", {}) or {}).items():
        yield from _visible_walk(sub, f"{path} {name}")


def test_every_visible_help_is_filled_without_placeholders():
    for path, command in _visible_walk(ROOT):
        assert (command.help or "").strip(), f"blank help: {path}"
        for param in getattr(command, "params", []) or []:
            if param.hidden or param.name == "help":
                continue
            assert (param.help or "").strip(), f"blank param help: {path} {param.name}"
            assert "File." not in param.help and "Upto." not in param.help
            assert "Reader." not in param.help, f"placeholder help: {path} {param.name}"
        assert "File." not in command.help and "Upto." not in command.help
        assert "Reader." not in command.help, f"placeholder help: {path}"


def test_plain_local_folder_is_not_split_only_and_guide_needs_no_obsidian():
    """Obsidian is optional: plain local folders work for both layouts."""
    from pathlib import Path

    import expnote.research.doctor as doctor_module
    import expnote.research.todos as todos_module

    help_out = " ".join(
        invoke("project", "init", "--help").output.replace("│", " ").split()
    )
    assert "plain local folder for split layout" not in help_out
    assert "inside the vault root, or a plain local folder" not in help_out
    assert "Both 'vault' and 'split' layouts accept any plain local folder" in help_out
    assert "no .obsidian/ needed" in help_out
    assert "Optional local Markdown root" in help_out
    assert "nearest .obsidian/ ancestor if one exists" in help_out
    assert "otherwise --project-dir itself" in help_out

    guide = invoke("guide", "research", "--json")
    assert guide.exit_code == 0, guide.output
    assert "<PROJECT_FOLDER_IN_VAULT>" not in guide.output
    assert "<FIGURES_FOLDER_IN_VAULT>" not in guide.output
    assert "set up a vault project" not in guide.output
    assert "<PROJECT_DIR>" in guide.output and "<FIGURES_DIR>" in guide.output

    doctor_text = Path(doctor_module.__file__).read_text(encoding="utf-8")
    todos_text = Path(todos_module.__file__).read_text(encoding="utf-8")
    assert "in Obsidian" not in doctor_text
    assert "in Obsidian" not in todos_text
    assert "review conflict copies in your editor" in doctor_text
    assert "review the conflict copy in your editor" in todos_text


def test_discuss_is_the_sole_hidden_alias():
    hidden = []

    def collect(command, path):
        for name, sub in (getattr(command, "commands", {}) or {}).items():
            if sub.hidden:
                hidden.append(f"{path} {name}")
            else:
                collect(sub, f"{path} {name}")

    collect(ROOT, "expnote")
    assert hidden == ["expnote discuss"]


def test_methodology_has_a_single_live_ack():
    paths = [
        path
        for path, _ in _visible_walk(ROOT.commands["methodology"], "methodology")
        if path.rsplit(" ", 1)[-1] == "ack"
    ]
    assert paths == ["methodology ack"]


@pytest.mark.parametrize(
    "args",
    [("guide",), ("guide", "agent"), ("guide", "research"), ("guide", "methodology")],
)
@pytest.mark.parametrize("as_json", [False, True])
def test_guides_exit_zero_text_and_json(args, as_json):
    result = invoke(*args, "--json") if as_json else invoke(*args)
    assert result.exit_code == 0, result.output
    assert result.output.strip()


def test_guide_default_is_agent_and_invalid_topic_lists_all():
    assert invoke("guide").output == invoke("guide", "agent").output
    assert invoke("guide", "--json").output == invoke("guide", "agent", "--json").output
    bad = invoke("guide", "bogus")
    assert bad.exit_code == 2
    for topic in ("agent", "research", "methodology"):
        assert topic in bad.output


def test_no_repo_only_or_unresolved_design_pointers_in_help_or_guides():
    corpus = "\n".join(
        [
            invoke("--help").output,
            invoke("methodology", "--help").output,
            invoke("migrate", "--help").output,
            invoke("guide", "agent").output,
            invoke("guide", "research").output,
            invoke("guide", "methodology").output,
        ]
    )
    assert "docs/" not in corpus
    assert "design section 11" not in corpus
    assert "design 11.3" not in corpus


def test_semantic_contracts_appear_in_help_or_guides():
    parts = []
    for path, command in _visible_walk(ROOT):
        parts.append(path.replace(" ", ".") + " " + (command.help or ""))
        parts += [param.help or "" for param in getattr(command, "params", []) or []]
    parts += [
        invoke("guide", "agent").output,
        invoke("guide", "research").output,
        invoke("guide", "methodology").output,
    ]
    corpus = "\n".join(parts)
    for needle in (
        "topic.set-schema",
        "plan-needs-checklist",
        "SUPERSEDE_NOT_SHOWN",
        "PROMOTE_USER_ONLY",
        "FLOW.EVIDENCE_REVIEW",
        "EXPNOTE_CONFIG_HOME",
        "EXPNOTE_DATA_HOME",
        "methodology inbox",
    ):
        assert needle in corpus, needle
    assert "ev label show" in corpus  # FLOW.EVIDENCE_REVIEW remediation
    # Who labels: the agent, citing a decision; the user confirms with the result.
    assert "--not-applicable" in corpus and "delegates labels" in corpus
    assert "user's labels" not in corpus and "Labels are the user's" not in corpus


def test_the_methodology_guide_ask_reply_runs_as_printed():
    """The guide's short ask-reply example carries the agent and `--apply`,
    as the ask-reply commands in `inbox`, `todo list` and `next` do."""
    from expnote.research.methodology_guide import METHODOLOGY_GUIDE

    step = METHODOLOGY_GUIDE["annotatedWorkflow"]["steps"][2]
    assert "methodology reply <addr> --body-file F --agent M --apply" in step
    reply = METHODOLOGY_GUIDE["annotationCategories"]["reply"]
    assert "methodology reply DOC-0042/ANN-1 --body-file F" in reply
    assert "--agent M --apply" in reply

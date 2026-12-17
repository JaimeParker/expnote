from __future__ import annotations

import json
import os
from pathlib import Path

from typer.testing import CliRunner

from expnote.cli import app

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

runner = CliRunner()


def _setup_workspace(
    tmp_path: Path,
    notes_dir: str = "ManiSkill Training",
    index_path: str = "ManiSkill Training Collection.md",
) -> None:
    assert (
        runner.invoke(
            app,
            [
                "init",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--obsidian-root",
                str(tmp_path),
                "--notes-dir",
                notes_dir,
            ],
        ).exit_code
        == 0
    )
    # Workspaces from before the rename keep the auto-index inside the vault
    # (config key moc_path); the key stays readable.
    config = tmp_path / ".expnote" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            'index_path = "index.md"', f'moc_path = "{index_path}"'
        ),
        encoding="utf-8",
    )
    assert (
        runner.invoke(
            app,
            ["topic", "add", "topic", "--workspace-dir", str(tmp_path / ".expnote")],
        ).exit_code
        == 0
    )


def _add_run(
    tmp_path: Path,
    run_id: str = "wandb123",
    purpose: str = "purpose",
    relation: str = "",
    result: str = "",
    analysis: str | None = None,
) -> None:
    args = [
        "run",
        "add",
        "--workspace-dir",
        str(tmp_path / ".expnote"),
        "--topic",
        "topic",
        "--run-id",
        run_id,
        "--purpose",
        purpose,
        "--relation",
        relation,
        "--result",
        result,
    ]
    if analysis is not None:
        args.extend(["--analysis", analysis])
    assert runner.invoke(app, args).exit_code == 0


def _add_doc(tmp_path: Path, doc_id: str = "compare1", body: str = "body") -> None:
    result = runner.invoke(
        app,
        [
            "doc",
            "add",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--doc-id",
            doc_id,
            "--collection-id",
            "default",
            "--title",
            "Compare seeds",
            "--body",
            body,
            "--run-id",
            "wandb123",
        ],
    )
    assert result.exit_code == 0, result.output


def test_markdown_sync_is_idempotent_and_preserves_run_note_user_content(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path)
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )

    note = tmp_path / "ManiSkill Training" / "wandb123.md"
    note.write_text(
        note.read_text(encoding="utf-8") + "\nmanual analysis\n",
        encoding="utf-8",
    )

    first = (tmp_path / "ManiSkill Training Collection.md").read_text(encoding="utf-8")
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )
    second = (tmp_path / "ManiSkill Training Collection.md").read_text(encoding="utf-8")

    assert first == second
    assert "[[wandb123]]" in second
    assert "manual analysis" in note.read_text(encoding="utf-8")


def test_markdown_sync_links_active_run_ids_in_text_fields(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, run_id="target")
    _add_run(
        tmp_path,
        run_id="source",
        purpose="compare target and [[missing]]",
        relation="see `target` and target",
        result="checkpoint-target.pt target",
        analysis="analysis mentions target\n\n```text\ntarget\n```",
    )
    assert (
        runner.invoke(
            app,
            [
                "run",
                "delete",
                "target",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--json",
            ],
        ).exit_code
        == 0
    )
    _add_run(tmp_path, run_id="active")
    assert (
        runner.invoke(
            app,
            [
                "run",
                "update",
                "source",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--purpose",
                "compare active and [[target]]",
                "--relation",
                "see `active` and active",
                "--result",
                "checkpoint-active.pt active",
                "--analysis",
                "analysis mentions active\n\n```text\nactive\n```",
            ],
        ).exit_code
        == 0
    )

    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )

    assert result.exit_code == 0, result.output
    note = (tmp_path / "ManiSkill Training" / "source.md").read_text(encoding="utf-8")
    assert "compare [[active]] and target" in note
    assert "see `active` and [[active]]" in note
    assert "checkpoint-active.pt [[active]]" in note
    assert "analysis mentions [[active]]" in note
    assert "```text\nactive\n```" in note

    second = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert second.exit_code == 0, second.output


def test_markdown_sync_rejects_changed_analysis_without_policy(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, analysis="initial analysis")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    note = tmp_path / "ManiSkill Training" / "wandb123.md"
    note.write_text(
        note.read_text(encoding="utf-8").replace("initial analysis", "human analysis"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )

    assert result.exit_code != 0
    assert "--pull-analysis" in result.output
    assert "--force" in result.output


def test_markdown_sync_pull_analysis_updates_sql(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, analysis="initial analysis")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    note = tmp_path / "ManiSkill Training" / "wandb123.md"
    note.write_text(
        note.read_text(encoding="utf-8").replace("initial analysis", "human analysis"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        [
            "sync",
            "markdown",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--pull-analysis",
        ],
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        app,
        [
            "run",
            "show",
            "wandb123",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["analysis"] == "human analysis"


def test_markdown_sync_force_overwrites_changed_analysis(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, analysis="sql analysis")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    note = tmp_path / "ManiSkill Training" / "wandb123.md"
    note.write_text(
        note.read_text(encoding="utf-8").replace("sql analysis", "human analysis"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote"), "--force"],
    )
    assert result.exit_code == 0, result.output

    assert "sql analysis" in note.read_text(encoding="utf-8")
    assert "human analysis" not in note.read_text(encoding="utf-8")


def test_markdown_sync_preserves_collection_user_content_outside_managed_block(
    tmp_path,
):
    _setup_workspace(tmp_path)
    _add_run(tmp_path)
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )

    collection = tmp_path / "ManiSkill Training Collection.md"
    collection.write_text(
        collection.read_text(encoding="utf-8") + "\nmanual collection note\n",
        encoding="utf-8",
    )
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )

    content = collection.read_text(encoding="utf-8")
    assert "[[wandb123]]" in content
    assert "manual collection note" in content


def test_markdown_table_cells_escape_pipes_and_newlines(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, purpose="compare a|b\nsecond line")
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )

    collection = (tmp_path / "ManiSkill Training Collection.md").read_text(
        encoding="utf-8"
    )
    assert "compare a\\|b<br>second line" in collection


def test_markdown_markers_have_blank_lines_around_content(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, analysis="analysis")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "markdown",
            "table",
            "add",
            "wandb123",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--collection-path",
            "Section Collection.md",
            "--section",
            "StackCube",
        ],
    )
    assert result.exit_code == 0, result.output

    collection = (tmp_path / "Section Collection.md").read_text(encoding="utf-8")
    note = (tmp_path / "ManiSkill Training" / "wandb123.md").read_text(encoding="utf-8")

    assert "<!-- expnote:managed:start -->\n\n# wandb123" in note
    assert (
        "<!-- expnote:analysis:start -->\n\nanalysis\n\n<!-- expnote:analysis:end -->"
    ) in note
    assert "<!-- expnote:analysis:end -->\n\n<!-- expnote:managed:end -->" in note
    assert (
        "<!-- expnote:collection-table:start -->\n\n"
        "| # | run | purpose | relation | result | status |"
    ) in collection
    assert "| 1 | [[wandb123]]" in collection
    assert "\n\n<!-- expnote:collection-table:end -->" in collection


def test_sync_markdown_rejects_auto_index_with_curated_collection_table(tmp_path):
    _setup_workspace(tmp_path, index_path="Baseline Collection.md")
    for run_id in ["run1", "run2", "run3"]:
        _add_run(tmp_path, run_id=run_id)
        result = runner.invoke(
            app,
            [
                "markdown",
                "table",
                "add",
                run_id,
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--collection-path",
                "Baseline Collection.md",
                "--section",
                "topic",
            ],
        )
        assert result.exit_code == 0, result.output

    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )

    assert result.exit_code != 0
    assert "projection conflict" in result.output
    assert "auto index path contains expnote:collection-table" in result.output


def test_collection_writes_reject_curated_target_with_managed_block(tmp_path):
    commands = [
        ["markdown", "table", "add", "run1"],
        ["markdown", "table", "remove", "run1"],
        ["markdown", "table", "update", "run1", "--position", "1"],
        ["markdown", "table", "sync"],
    ]
    for index, command in enumerate(commands):
        root = tmp_path / f"case{index}"
        root.mkdir()
        _setup_workspace(root, index_path="runs/_expnote-index.md")
        _add_run(root, run_id="run1")
        if command[2] != "add":
            result = runner.invoke(
                app,
                [
                    "markdown",
                    "table",
                    "add",
                    "run1",
                    "--workspace-dir",
                    str(root / ".expnote"),
                    "--collection-path",
                    "Curated Collection.md",
                    "--section",
                    "topic",
                ],
            )
            assert result.exit_code == 0, result.output
        (root / "Curated Collection.md").write_text(
            "<!-- expnote:managed:start -->\n\n# Experiment Collections\n\n"
            "<!-- expnote:managed:end -->\n",
            encoding="utf-8",
        )

        result = runner.invoke(
            app,
            [
                *command,
                "--workspace-dir",
                str(root / ".expnote"),
                "--collection-path",
                "Curated Collection.md",
                "--section",
                "topic",
            ],
        )

        assert result.exit_code != 0
        assert "projection conflict" in result.output
        assert "collection table path contains expnote:managed" in result.output


def test_markdown_sync_supports_custom_chinese_paths(tmp_path):
    _setup_workspace(
        tmp_path,
        notes_dir="10 Projects/实验 记录",
        index_path="10 Projects/实验 Collection.md",
    )
    _add_run(tmp_path, run_id="cn123")
    result = runner.invoke(
        app,
        ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote"), "--json"],
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)

    assert data["run_notes"] == 1
    assert (tmp_path / "10 Projects" / "实验 Collection.md").exists()
    assert (tmp_path / "10 Projects" / "实验 记录" / "cn123.md").exists()


def test_markdown_sync_uses_external_state_dir_and_writes_to_root(tmp_path):
    root = tmp_path / "vault"
    state_dir = tmp_path / "state"
    common = ["--workspace-dir", str(state_dir)]

    result = runner.invoke(
        app,
        [
            "init",
            *common,
            "--obsidian-root",
            str(root),
            "--notes-dir",
            "10 Projects/AI Lab RFT 项目/ManiSkill Training/runs",
            "--index-path",
            "ManiSkill Training Collection.md",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["topic", "add", "topic", *common])
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "run",
            "add",
            *common,
            "--topic",
            "topic",
            "--run-id",
            "nzn5efly",
            "--purpose",
            "StackCube repro",
        ],
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["sync", "markdown", *common, "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)

    assert data["run_notes"] == 1
    assert (state_dir / "expnote.sqlite").exists()
    assert not (root / ".expnote").exists()
    assert (state_dir / "ManiSkill Training Collection.md").exists()
    assert (
        root
        / "10 Projects"
        / "AI Lab RFT 项目"
        / "ManiSkill Training"
        / "runs"
        / "nzn5efly.md"
    ).exists()


def test_markdown_sync_writes_default_auto_index_to_state_dir(tmp_path):
    root = tmp_path / "vault"
    state_dir = tmp_path / "state"
    common = ["--workspace-dir", str(state_dir)]

    result = runner.invoke(
        app,
        [
            "init",
            *common,
            "--obsidian-root",
            str(root),
            "--notes-dir",
            "runs",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["topic", "add", "topic", *common])
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "run",
            "add",
            *common,
            "--topic",
            "topic",
            "--run-id",
            "run1",
        ],
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["sync", "markdown", *common, "--json"])

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["index"] == str(state_dir / "index.md")
    assert (state_dir / "index.md").exists()
    assert (root / "runs" / "run1.md").exists()
    assert not (root / "runs" / "_expnote-index.md").exists()


def test_markdown_sync_writes_custom_auto_index_to_state_dir(tmp_path):
    root = tmp_path / "vault"
    state_dir = tmp_path / "state"
    common = ["--workspace-dir", str(state_dir)]

    result = runner.invoke(
        app,
        [
            "init",
            *common,
            "--obsidian-root",
            str(root),
            "--index-path",
            "debug/index.md",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["topic", "add", "topic", *common])
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app, ["run", "add", *common, "--topic", "topic", "--run-id", "run1"]
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["sync", "markdown", *common, "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["index"] == str(state_dir / "debug" / "index.md")
    assert (state_dir / "debug" / "index.md").exists()


def test_markdown_sync_writes_doc_note_and_run_backlink(tmp_path):
    _setup_workspace(
        tmp_path, notes_dir="Project/runs", index_path="Project/Collection.md"
    )
    _add_run(tmp_path, analysis="run analysis")
    _add_doc(tmp_path, body="Compare seed outcomes.")

    result = runner.invoke(
        app,
        ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote"), "--json"],
    )

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["doc_notes"] == 1
    assert data["pulled_docs"] == 0

    doc = (tmp_path / "Project" / "analyses" / "compare1.md").read_text(
        encoding="utf-8"
    )
    run_note = (tmp_path / "Project" / "runs" / "wandb123.md").read_text(
        encoding="utf-8"
    )
    assert "# Compare seeds" in doc
    assert "| 1 | [[wandb123]]" in doc
    assert (
        "<!-- expnote:doc-body:start -->\n\n"
        "Compare seed outcomes.\n\n"
        "<!-- expnote:doc-body:end -->"
    ) in doc
    assert "## Related Docs" in run_note
    assert "- [[compare1]] Compare seeds" in run_note


def test_markdown_sync_rejects_changed_doc_body_without_policy(tmp_path):
    _setup_workspace(
        tmp_path, notes_dir="Project/runs", index_path="Project/Collection.md"
    )
    _add_run(tmp_path)
    _add_doc(tmp_path, body="SQL body")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    doc_path = tmp_path / "Project" / "analyses" / "compare1.md"
    doc_path.write_text(
        doc_path.read_text(encoding="utf-8").replace("SQL body", "Human body"),
        encoding="utf-8",
    )

    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )

    assert result.exit_code != 0
    assert "doc update" in result.output
    assert "--body-file" in result.output
    assert "--force" in result.output


def test_markdown_sync_pull_docs_is_rejected(tmp_path):
    _setup_workspace(
        tmp_path, notes_dir="Project/runs", index_path="Project/Collection.md"
    )
    _add_run(tmp_path)
    _add_doc(tmp_path, body="SQL body")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    doc_path = tmp_path / "Project" / "analyses" / "compare1.md"
    doc_path.write_text(
        doc_path.read_text(encoding="utf-8").replace("SQL body", "Human body"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        [
            "sync",
            "markdown",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--pull-docs",
        ],
    )
    assert result.exit_code != 0
    assert "Document body imports are no longer supported" in result.output
    assert "doc update" in result.output
    assert "--body-file" in result.output

    result = runner.invoke(
        app,
        [
            "doc",
            "show",
            "compare1",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["body"] == "SQL body"


def test_markdown_sync_force_overwrites_changed_doc_body(tmp_path):
    _setup_workspace(
        tmp_path, notes_dir="Project/runs", index_path="Project/Collection.md"
    )
    _add_run(tmp_path)
    _add_doc(tmp_path, body="SQL body")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    doc_path = tmp_path / "Project" / "analyses" / "compare1.md"
    doc_path.write_text(
        doc_path.read_text(encoding="utf-8").replace("SQL body", "Human body"),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote"), "--force"],
    )
    assert result.exit_code == 0, result.output

    content = doc_path.read_text(encoding="utf-8")
    assert "SQL body" in content
    assert "Human body" not in content


def test_markdown_sync_omits_soft_deleted_runs_from_collection(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, run_id="deleted")
    _add_run(tmp_path, run_id="active")

    result = runner.invoke(
        app,
        [
            "run",
            "delete",
            "deleted",
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert (
        runner.invoke(
            app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )

    collection = (tmp_path / "ManiSkill Training Collection.md").read_text(
        encoding="utf-8"
    )
    assert "[[active]]" in collection
    assert "[[deleted]]" not in collection


# --- legacy `expnote:moc-table` markers ------------------------------------

LEGACY_START = "<!-- expnote:moc-table:start -->"
LEGACY_END = "<!-- expnote:moc-table:end -->"
NEW_START = "<!-- expnote:collection-table:start -->"
NEW_END = "<!-- expnote:collection-table:end -->"


def _table_cmd(tmp_path: Path, *args: str) -> object:
    return runner.invoke(
        app,
        [
            "markdown",
            "table",
            *args,
            "--workspace-dir",
            str(tmp_path / ".expnote"),
            "--collection-path",
            "Hub.md",
            "--section",
            "Alpha",
        ],
    )


def _legacy_hub(tmp_path: Path) -> Path:
    """A curated note written by an expnote from before the rename."""
    _setup_workspace(tmp_path)
    _add_run(tmp_path, run_id="run1")
    assert _table_cmd(tmp_path, "add", "run1").exit_code == 0
    hub = tmp_path / "Hub.md"
    text = hub.read_text(encoding="utf-8")
    assert NEW_START in text
    hub.write_text(
        "My own intro.\n\n"
        + text.replace(NEW_START, LEGACY_START).replace(NEW_END, LEGACY_END)
        + "\nMy own outro.\n",
        encoding="utf-8",
    )
    return hub


def test_new_curated_file_gets_collection_heading_and_markers(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, run_id="run1")
    assert _table_cmd(tmp_path, "add", "run1").exit_code == 0

    text = (tmp_path / "Hub.md").read_text(encoding="utf-8")

    assert text.startswith("# Experiment Collections\n\n## Alpha\n\n" + NEW_START)
    assert LEGACY_START not in text


def test_legacy_marker_block_is_read_by_diff(tmp_path):
    hub = _legacy_hub(tmp_path)
    before = hub.read_text(encoding="utf-8")

    result = _table_cmd(tmp_path, "diff", "--json")

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["observed"] == ["run1"]
    assert data["changed"] is False  # the legacy block counts as the table
    assert hub.read_text(encoding="utf-8") == before  # diff never writes


def test_sync_replaces_a_legacy_block_in_place_and_keeps_user_text(tmp_path):
    hub = _legacy_hub(tmp_path)

    result = _table_cmd(tmp_path, "sync")

    assert result.exit_code == 0, result.output
    text = hub.read_text(encoding="utf-8")
    assert LEGACY_START not in text and LEGACY_END not in text
    assert text.count(NEW_START) == 1 and text.count(NEW_END) == 1  # not duplicated
    assert text.startswith("My own intro.\n\n# Experiment Collections")
    assert text.endswith("\nMy own outro.\n")
    assert "| 1 | [[run1]]" in text
    # a second sync is stable
    again = _table_cmd(tmp_path, "sync")
    assert again.exit_code == 0, again.output
    assert hub.read_text(encoding="utf-8") == text


def test_adding_a_row_to_a_legacy_section_converts_only_that_block(tmp_path):
    hub = _legacy_hub(tmp_path)
    _add_run(tmp_path, run_id="run2")
    text = hub.read_text(encoding="utf-8")
    other = (
        "\n## Beta\n\n" + LEGACY_START + "\n\nuntouched beta table\n\n"
        + LEGACY_END + "\n"
    )  # fmt: skip
    hub.write_text(text + other, encoding="utf-8")

    result = _table_cmd(tmp_path, "add", "run2")

    assert result.exit_code == 0, result.output
    text = hub.read_text(encoding="utf-8")
    alpha, beta = text.split("## Beta")
    assert NEW_START in alpha and LEGACY_START not in alpha
    assert "[[run2]]" in alpha
    assert LEGACY_START in beta and "untouched beta table" in beta  # not synced


def test_legacy_marker_in_the_auto_index_path_is_a_conflict(tmp_path):
    _setup_workspace(tmp_path, index_path="Baseline Collection.md")
    _add_run(tmp_path, run_id="run1")
    (tmp_path / "Baseline Collection.md").write_text(
        f"## topic\n\n{LEGACY_START}\n\n{LEGACY_END}\n", encoding="utf-8"
    )

    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )

    assert result.exit_code != 0
    assert "projection conflict" in result.output
    assert "auto index path contains expnote:collection-table" in result.output


def test_doc_note_and_auto_index_use_collection_wording(tmp_path):
    _setup_workspace(tmp_path)
    _add_run(tmp_path, run_id="run1")
    result = runner.invoke(
        app, ["sync", "markdown", "--workspace-dir", str(tmp_path / ".expnote")]
    )
    assert result.exit_code == 0, result.output

    index = (tmp_path / "ManiSkill Training Collection.md").read_text(encoding="utf-8")

    assert "# Experiment Collections" in index
    assert "# Experiment MOC" not in index

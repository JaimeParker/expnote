from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote, urlparse

import typer

from expnote import doc_links, link_rewrite
from expnote.adapters.rlgarden import load_config, run_fields_from_config
from expnote.db import (
    SCHEMA_VERSION,
    append_event,
    default_docs_dir,
    init_store,
    new_id,
    next_updated_at,
    now_iso,
    parse_meta,
    parse_meta_json,
    paths_for,
    read_config,
    readonly_transaction,
    row_to_dict,
    transaction,
)
from expnote.markdown import (
    diff_collection_section,
    guarded_path,
    preflight_collection_target,
    projection_conflicts,
    retire_projected_note,
    run_note_filename,
    sync_collection_section,
    sync_markdown,
    validate_projection_paths,
)
from expnote.path_guard import (
    NotRegularFileError,
    UnreadableFileError,
    open_regular_fd,
)
from expnote.research import cli as research_cli
from expnote.research import commands as research_commands
from expnote.research import write_commands as research_write_commands
from expnote.research.attach_cli import attach_app
from expnote.research.demo import sample_app
from expnote.research.methodology_cli import methodology_app
from expnote.wandb_live import (
    WandbLiveError,
    fetch_wandb_run_state,
    fetch_wandb_run_summary,
    map_wandb_state_to_status,
    parse_wandb_run_url,
)
from expnote.workspace import (
    ProjectionDisabled,
    WorkspaceContext,
    data_home,
    default_workspace_dir,
    list_workspaces,
    research_vault_overlapping,
    research_vault_refusal,
    resolve_workspace,
    set_active_workspace,
    write_workspace_config,
)

app = typer.Typer(
    help="Local-first experiment notes in two parts: a run registry (SQLite: "
    "topics, runs, artifacts, analysis docs, collections, benchmarks) and a research "
    "layer over a plain local Markdown folder (plans, exec-plans, decisions, "
    "evidence, results, deviations, TODOs). Obsidian is optional: no "
    ".obsidian/ folder is required.",
    epilog="Research agents start here: `expnote guide research --json`, "
    "`expnote guide methodology --json`, then `expnote next --project <id> "
    "--json`. Research writes preview by default (exit 4) unless --apply is "
    "given; read-only commands and immediate setup exceptions are documented "
    "in `expnote guide research`. Run-registry agents: "
    "`expnote guide agent --json`.",
)
topic_app = typer.Typer(help="Manage experiment topics.")
run_app = typer.Typer(help="Manage experiment runs.")
relation_app = typer.Typer(help="Manage run relations.")
artifact_app = typer.Typer(help="Manage run artifacts.")
doc_app = typer.Typer(
    help="Manage analysis documents and Web-only doc charts. "
    "See `expnote guide agent` for the charts.json schemas."
)
collection_app = typer.Typer(help="Manage collection records.")
collection_topic_app = typer.Typer(help="Manage topics inside a collection.")
benchmark_app = typer.Typer(help="Manage benchmark tasks x algos matrices.")
benchmark_task_app = typer.Typer(help="Manage tasks inside a benchmark.")
benchmark_algo_app = typer.Typer(help="Manage algos inside a benchmark.")
markdown_app = typer.Typer(help="Manage existing Markdown projections.")
markdown_table_app = typer.Typer(help="Manage existing Markdown collection tables.")
sync_app = typer.Typer(help="Refresh W&B run status and legacy projections.")
import_app = typer.Typer(help="Import external metadata.")
workspace_app = typer.Typer(help="Manage expnote workspaces.")
theme_app = typer.Typer(help="Recover the Web UI theme.")

app.add_typer(topic_app, name="topic", rich_help_panel="Run registry")
app.add_typer(run_app, name="run", rich_help_panel="Run registry")
app.add_typer(relation_app, name="relation", rich_help_panel="Run registry")
app.add_typer(artifact_app, name="artifact", rich_help_panel="Run registry")
app.add_typer(doc_app, name="doc", rich_help_panel="Run registry")
app.add_typer(collection_app, name="collection", rich_help_panel="Run registry")
collection_app.add_typer(collection_topic_app, name="topic")
app.add_typer(benchmark_app, name="benchmark", rich_help_panel="Run registry")
benchmark_app.add_typer(benchmark_task_app, name="task")
benchmark_app.add_typer(benchmark_algo_app, name="algo")
app.add_typer(
    markdown_app, name="markdown", rich_help_panel="Legacy workspace commands"
)
markdown_app.add_typer(markdown_table_app, name="table")
app.add_typer(sync_app, name="sync", rich_help_panel="Setup and maintenance")
app.add_typer(sample_app, name="demo", rich_help_panel="Setup and maintenance")
app.add_typer(import_app, name="import", rich_help_panel="Setup and maintenance")
app.add_typer(workspace_app, name="workspace", rich_help_panel="Setup and maintenance")
app.add_typer(theme_app, name="theme", rich_help_panel="Setup and maintenance")
app.add_typer(
    research_cli.project_app, name="project", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_cli.migrate_app, name="migrate", rich_help_panel="Research layer (vault)"
)
app.command("check", rich_help_panel="Research layer (vault)")(
    research_cli.check_command
)
app.command("reindex", rich_help_panel="Research layer (vault)")(
    research_commands.reindex_command
)
app.command("search", rich_help_panel="Research layer (vault)")(
    research_commands.search_command
)
app.add_typer(
    research_commands.index_app, name="index", rich_help_panel="Research layer (vault)"
)
app.command("next", rich_help_panel="Research layer (vault)")(
    research_commands.next_command
)
app.command("doctor", rich_help_panel="Research layer (vault)")(
    research_commands.doctor_command
)
app.add_typer(
    research_commands.plan_app, name="plan", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_commands.decision_app,
    name="decision",
    rich_help_panel="Research layer (vault)",
)
app.add_typer(
    research_commands.exec_app, name="exec", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_commands.ev_app, name="ev", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_commands.res_app, name="res", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_commands.analysis_app,
    name="analysis",
    rich_help_panel="Research layer (vault)",
)
app.add_typer(
    research_commands.deviation_app,
    name="deviation",
    rich_help_panel="Research layer (vault)",
)

app.add_typer(
    methodology_app,
    name="methodology",
    help="Methodology: Rulings, Decisions, Questions, Findings, Risks, sources and "
    "links; discussion topics, rounds and documents. Writes preview by default "
    "(exit 4); add --apply. Guide: `expnote guide methodology` "
    "(`expnote guide methodology --json` for agents); research writes preview "
    "by default, with read-only and immediate-setup exceptions documented in "
    "`expnote guide research`.",
    rich_help_panel="Research layer (vault)",
)
# The same app as `discuss` (hidden): every `expnote discuss ...` runs it.
app.add_typer(methodology_app, name="discuss", hidden=True)
app.add_typer(
    research_commands.todo_app, name="todo", rich_help_panel="Research layer (vault)"
)
app.add_typer(
    research_write_commands.new_app,
    name="new",
    rich_help_panel="Research layer (vault)",
)
app.command("revision", rich_help_panel="Research layer (vault)")(
    research_commands.revision_command
)
app.add_typer(
    research_commands.template_app,
    name="template",
    rich_help_panel="Research layer (vault)",
)
app.add_typer(
    research_commands.note_app,
    name="note",
    rich_help_panel="Research layer (vault)",
)
app.add_typer(attach_app, name="attach", rich_help_panel="Research layer (vault)")
app.add_typer(
    research_cli.export_app,
    name="export",
    rich_help_panel="Research layer (vault)",
)
app.add_typer(
    research_cli.backup_app,
    name="backup",
    rich_help_panel="Research layer (vault)",
)
app.command("read", rich_help_panel="Research layer (vault)")(
    research_commands.read_command
)
app.command("links", rich_help_panel="Research layer (vault)")(
    research_commands.links_command
)
app.command("backlinks", rich_help_panel="Research layer (vault)")(
    research_commands.backlinks_command
)

WorkspaceOption = Annotated[
    str | None,
    typer.Option("--workspace", "-w", help="Registered workspace name."),
]
WorkspaceDirOption = Annotated[
    Path | None,
    typer.Option(
        "--workspace-dir",
        help="Directory for expnote.sqlite, events.jsonl, config.toml, and cache.",
    ),
]
ObsidianRootOption = Annotated[
    Path | None,
    typer.Option("--obsidian-root", help="Vault root for legacy workspaces."),
]


_AGENT_GUIDE = {
    "topic": "agent",
    "principles": [
        "SQLite is the source of truth",
        "Browse runs and benchmarks with expnote web",
        "Use --json for automation",
        "Use --workspace or expnote workspace use <name> on follow-up commands",
        "Edit structured fields through the CLI",
    ],
    "required_flags": ["--workspace"],
    "workflows": {
        "create_run": [
            "init",
            "collection add",
            "topic add --collection-id",
            "topic set-schema when the topic has required metadata fields",
            "import rlgarden <config.json> for rl-garden runs",
            "run add --from <run_id> for sibling runs",
            "run add",
        ],
        "query_run": [
            "run show <run_id> --json",
            "run show <run_id> --field purpose",
            "run status running --json",
            "run query --status running --json",
            'run query --where "metadata.seed = 1" --json',
        ],
        "benchmark": [
            "benchmark add --benchmark-id <id> --title <title>",
            "benchmark task add <id> --title <task>",
            "benchmark algo add <id> --title <algorithm>",
            "benchmark link <id> <run_id> --task <task> --algo <algorithm>",
            "benchmark matrix <id> --json",
        ],
        "create_doc": [
            "doc add --doc-id <id> --collection-id <collection_id> --title <title>",
            "doc link <doc_id> <run_id>",
            "write workspace-dir/doc-assets/<doc_id>/charts.json when needed",
            "add {{ chart:<chart_id> }} placeholders to doc body",
        ],
        "transfer_workspace": [
            "workspace pack <archive.tar.gz> --workspace <name>",
            "workspace unpack <archive.tar.gz> --workspace <name> "
            "--workspace-dir <dir> --no-obsidian",
        ],
        "handoff": [
            "validate --json",
        ],
    },
    "commands": {
        "init": "Create a SQLite workspace",
        "topic.add": "Create a training or experiment topic (--template picks "
        "a run template)",
        "topic.update": "Update a topic's title, summary or run template "
        "(--template, --clear-template)",
        "run-template.list": "List run templates (id, source, shadows, topics)",
        "run-template.show": "Show one resolved run template",
        "run-template.validate": "Check every loadable template or one JSON file",
        "run.add": "Create a SQL-backed run record",
        "run.show": "Read SQL-backed Purpose, Relation, Result, Metadata, Analysis",
        "run.update": "Update structured run fields and metadata",
        "run.refresh": "Refresh W&B status and summary into a run",
        "run.query": "Query runs with restricted SQL-like filters and metadata keys",
        "run.status": "List runs with a specific manual status",
        "topic.set-schema": "Declare required metadata keys for a topic",
        "topic.delete": "Soft-delete a topic",
        "topic.schema": "Read required metadata schema for a topic",
        "topic.history": "Read topic title/summary changelog",
        "doc.add": "Create a SQL-backed cross-run analysis document",
        "doc.show": "Read a SQL-backed analysis document and related runs",
        "doc.list": "List SQL-backed analysis documents",
        "doc.update": "Update document title, body, metadata, and chart placeholders",
        "doc.link": "Attach a run to a document",
        "doc.unlink": "Detach a run from a document",
        "doc.delete": "Soft-delete an analysis document",
        "collection.add": "Create a SQL-backed first-level collection record",
        "collection.show": "Read a SQL-backed collection with topics and docs",
        "collection.topic.add": "Create a topic inside a collection",
        "benchmark.add": "Create a task-by-algorithm benchmark",
        "benchmark.link": "Link a finished or failed run to a benchmark cell",
        "benchmark.matrix": "Display the benchmark matrix",
        "run.rename": "Rename a run id everywhere (foreign keys, id mentions, notes)",
        "run.delete": "Soft-delete a run",
        "run.diff": "Compare two runs field by field",
        "run.stats": "Count runs grouped by a field or metadata key",
        "artifact.add": "Attach an artifact URI/kind to a run (--hash/--sha256 "
        "record its digest, --meta-json saves a JSON object)",
        "artifact.list": "List a run's artifacts",
        "artifact.delete": "Delete an artifact record",
        "relation.add": "Add a typed relation between two runs",
        "relation.delete": "Delete a relation",
        "collection.list": "List collection records",
        "collection.update": "Update a collection title or summary",
        "collection.delete": "Soft-delete a collection",
        "collection.topic.list": "List topics inside a collection",
        "benchmark.list": "List benchmarks",
        "benchmark.show": "Show one benchmark with its tasks, algos and cells",
        "benchmark.update": "Update a benchmark title or summary",
        "benchmark.delete": "Soft-delete a benchmark",
        "benchmark.task.add": "Add a task row to a benchmark",
        "benchmark.task.list": "List a benchmark's tasks",
        "benchmark.task.delete": "Soft-delete a task and its cells",
        "benchmark.algo.add": "Add an algorithm column to a benchmark",
        "benchmark.algo.list": "List a benchmark's algorithms",
        "benchmark.algo.delete": "Soft-delete an algorithm and its cells",
        "benchmark.unlink": "Clear one benchmark cell",
        "workspace.use": "Set the active workspace",
        "workspace.list": "List registered workspaces",
        "workspace.pack": "Pack a workspace state directory into an archive",
        "workspace.unpack": "Unpack a workspace archive and rewrite local paths",
        "demo.init": "Materialize and register the built-in sample project",
        "demo.open": "Materialize/register the sample if needed, then serve it",
        "demo.reset": "Delete and rebuild the built-in sample",
        "demo.remove": "Delete the built-in sample and its registrations",
        "sync.wandb_status": (
            "Preview (or --apply) W&B status suggestions for runs with wandb_url"
        ),
        "legacy.markdown": (
            "Legacy Markdown projection commands for workspaces with an "
            "Obsidian projection; SQLite stays the source of truth"
        ),
        "web": "Start the SQL-backed web UI",
        "import.rlgarden": "Import run metadata from an rl-garden resolved config.json",
        "validate": "Check active record counts before handoff",
    },
    "conflict_policy": {
        "structured_fields": "Use run update or Edit and Save in the Web UI",
        "analysis": "Use run update --append-analysis to add an observation",
        "documents": "Use doc update <doc_id> --body-file <path> for document prose",
    },
    "examples": {
        "init": "expnote init --workspace <name>",
        "create_collection": (
            "expnote collection add --workspace <name> "
            "--collection-id <collection_id> --title <title> --json"
        ),
        "create_run": (
            "expnote run add --workspace <name> "
            "--collection-id <collection_id> --topic <topic> --run-id <id> "
            "--purpose <text> "
            "--meta-json seed=1 --json"
        ),
        "clone_run": (
            "expnote run add --workspace <name> --from <existing_run_id> "
            "--run-id <new_run_id> --meta-json seed=2 --json"
        ),
        "import_rlgarden": (
            "expnote import rlgarden <config.json> --workspace <name> "
            "--topic <topic> --wandb-url <url> --json"
        ),
        "topic_schema": (
            "expnote topic set-schema <topic> --workspace <name> "
            "--required-meta algorithm --required-meta env_id --required-meta seed"
        ),
        "run_refresh": (
            "expnote run refresh <run_id> --workspace <name> --apply --json"
        ),
        "create_run_by_topic_id": (
            "expnote run create --workspace <name> "
            "--topic-id <topic_id> --id <id> --purpose <text> --json"
        ),
        "metadata_json": (
            "expnote run update <id> --workspace <name> "
            '--metadata-json \'{"seed":1,"algo":"calql"}\''
        ),
        "unset_metadata": (
            "expnote run update <id> --workspace <name> --unset-meta seed"
        ),
        "append_analysis": (
            "expnote run update <id> --workspace <name> --append-analysis <text>"
        ),
        "show_run": ("expnote run show <id> --workspace <name> --json"),
        "show_field": ("expnote run show <id> --workspace <name> --field status"),
        "create_doc": (
            "expnote doc add --workspace <name> "
            "--doc-id <id> --collection-id <collection_id> --title <title> "
            "--run-id <run_id> --body <text> --json"
        ),
        "show_doc": ("expnote doc show <id> --workspace <name> --json"),
        "append_doc_body": (
            "expnote doc update <id> --workspace <name> --append-body <text> --json"
        ),
        "doc_chart_csv": (
            "mkdir -p <workspace-dir>/doc-assets/<doc_id>; place metrics.csv and "
            "charts.json there; add {{ chart:<chart_id> }} to the doc body"
        ),
        "doc_chart_placeholder": (
            "expnote doc update <doc_id> --workspace <name> "
            "--append-body '{{ chart:eval_return }}'"
        ),
        "web": "expnote web --workspace <name> --no-open",
    },
    "common_pitfalls": {
        "run_create": "run create is supported as an alias for run add",
        "run_id": (
            "use --run-id or --id, not a positional id flag; prefer the wandb "
            "run id when a run is tracked by wandb"
        ),
        "topic_id": "use --topic-id when you have a topic id; use --topic for title",
        "metadata_json": (
            "use --metadata-json '{...}' for a whole object; --meta-json is key=json"
        ),
        "status": (
            "status is manual; update it explicitly with "
            "run update <id> --status finished, or use run refresh for W&B runs"
        ),
        "result": (
            "Use one headline metric in Result. Put interpretation and comparisons "
            "in run Analysis or cross-run docs"
        ),
        "documents": "Use doc update --body-file to save document prose",
        "web_edit": (
            "expnote web can edit run Purpose/Relation/Result/Analysis and "
            "doc Title/Body after explicit Edit+Save; saves write SQLite only"
        ),
        "doc_charts": (
            "Put data and charts.json under workspace-dir/doc-assets/<doc_id>."
        ),
        "run_charts": (
            "expnote web shows W&B and TensorBoard run charts as split metrics "
            "only; TensorBoard hparam/* and single-point scalars are skipped."
        ),
        "metadata_copying": (
            "when adding a sibling run, prefer run add --from <run_id>; for "
            "rl-garden, prefer import rlgarden <config.json>"
        ),
        "benchmark": (
            "Use benchmark commands for task-by-algorithm comparisons. "
            "Each cell links to one finished or failed run"
        ),
    },
    "doc_charts": {
        "description": (
            "Agent-friendly Web charts for doc bodies. SQLite stores the text; "
            "chart data and manifest files live in workspace-dir/doc-assets/<doc_id>."
        ),
        "workflow": [
            "Create or update the doc body with a {{ chart:<chart_id> }} placeholder",
            "Create workspace-dir/doc-assets/<doc_id>/",
            "Place CSV or NPZ data files in that directory",
            "Write charts.json as a JSON array",
            "Open the document in expnote web",
        ],
        "series_chart": {
            "file": "workspace-dir/doc-assets/<doc_id>/charts.json",
            "example": [
                {
                    "id": "eval_return",
                    "title": "Eval Return",
                    "type": "series",
                    "source": "metrics.csv",
                    "x": "step",
                    "y": ["eval/return", "eval/success_rate"],
                    "max_points": 2000,
                }
            ],
            "notes": [
                "source is relative to the doc asset directory",
                "CSV uses column names; NPZ uses array keys "
                "(needs the optional NumPy package)",
                "x and y values must be numeric",
                "large series are downsampled; max_points defaults to 2000 "
                "and is capped at 20000 (at least 1)",
            ],
        },
        "python_chart": {
            "example": [
                {
                    "id": "custom_curve",
                    "title": "Custom Curve",
                    "type": "python",
                    "script": "plot.py",
                    "png": "custom_curve.png",
                    "plotly": "custom_curve.plotly.json",
                    "timeout_seconds": 60,
                }
            ],
            "notes": [
                "Use only when declarative CSV/NPZ charts are not enough",
                "The Web UI runs script from the doc asset directory on demand",
                "timeout_seconds defaults to 30, is capped at 300, "
                "and must be at least 1",
                "The script must write both png and plotly JSON outputs "
                "(its declared png and plotly paths)",
                "Existing outputs are reused until the Web refresh button is used",
            ],
        },
    },
    "run_charts": {
        "description": (
            "Run pages can display W&B and local TensorBoard scalar charts in "
            "expnote web. Charts are read on demand and shown as split metrics."
        ),
        "tensorboard": {
            "metadata": "metadata.tensorboard_dir",
            "notes": [
                "The path must be readable from the machine running expnote web",
                "If tensorboard_dir/<run_id> exists, the run page reads that child",
                "samples=0 means read all scalar points",
                "hparam/* and single-point scalars are skipped",
            ],
        },
        "wandb": {
            "metadata": "metadata.wandb_url",
            "notes": [
                "Prefer using the wandb run id as the expnote run id",
                "Finished W&B run charts may be cached",
                "Run pages show split metric charts only",
            ],
        },
    },
    "workspace_resolution": {
        "order": [
            "--workspace-dir <dir>: use this state directory directly",
            "--workspace <name>: the registered dir for <name>, else "
            "the default dir for <name>",
            "neither flag: the active workspace (set by "
            "`expnote workspace use` or `expnote init`)",
        ],
        "init_naming": (
            "`expnote init` without --workspace names the workspace after "
            "--project, else the current folder name"
        ),
    },
    "workspace_transfer": {
        "pack": (
            "The archive holds exactly expnote-pack.json (format "
            "expnote.workspace.v1) plus the whole state directory under "
            "state/; the archive path cannot be inside that state directory"
        ),
        "unpack": (
            "Members outside expnote-pack.json and state/ are refused. "
            "--replace deletes the whole target workspace-dir before "
            "unpacking; without it an existing non-empty dir is refused. "
            "Local path config is rewritten; --no-obsidian strips the "
            "legacy projection keys and conflicts with the projection "
            "path options"
        ),
    },
    "run_query": {
        "where": (
            "--where joins clauses with AND only; each clause is "
            "<field> <op> <literal> with op one of =, !=, <, <=, >, >=; "
            "literals are single-quoted strings, numbers, true/false, or "
            "null (= and != become IS [NOT] NULL); fields are the built-in "
            "run/topic/collection fields or metadata.<key>"
        ),
        "order_by": (
            "--order-by takes one built-in field (id, purpose, relation, "
            "result, analysis, status, started_at, updated_at, topic, "
            "topic_title, collection_id, collection_title) plus optional ASC/DESC; "
            "metadata keys are not orderable"
        ),
        "stats": "run stats --group-by takes a built-in field or "
        "metadata.<key> (default status)",
        "show_field": "run show --field prints one field (purpose, "
        "relation, result, analysis, status, metadata, ids, timestamps) "
        "instead of the whole record",
    },
    "metadata": {
        "precedence": (
            "--meta, then --meta-json, then --metadata-json: later sources "
            "win per key when creating or updating runs/docs"
        ),
        "unset": "--unset-meta removes keys; a key cannot be set and "
        "unset in the same command",
        "topic_schema": (
            "topic set-schema replaces the required-key list for the topic "
            "(and --algorithm variant) outright: repeat --required-meta "
            "per key, and omit it entirely to clear the list"
        ),
    },
    "status_and_ids": {
        "status": (
            "Run status is free text set manually (default running); there "
            "is no enum. Only benchmark link requires a terminal state: "
            "finished or failed"
        ),
        "generated_ids": (
            "Topics, schemas, doc-runs, collection entries and benchmark "
            "tasks/algos/cells get generated ids of the form "
            "<prefix>_<12 hex chars>; runs use the id you pass "
            "(--run-id/--id), collection/doc/benchmark ids are the ones you pass"
        ),
    },
    "benchmark_selectors": (
        "link/unlink/delete take exactly one of --task/--task-id and "
        "exactly one of --algo/--algo-id (title or id, never both, never "
        "neither); link upserts the cell, replacing any run already in it"
    ),
    "imports_and_refresh": {
        "rlgarden": (
            "import rlgarden needs an rl-garden resolved config with "
            "schema_version 3 and a run name (derived.run_name or "
            "inputs.exp_name); it creates the run from that config"
        ),
        "refresh_preview": (
            "run refresh and the wandb status sync preview by default and "
            "exit 0; add --apply to write the suggested status/result"
        ),
        "optional_deps": (
            "NumPy is only needed for .npz doc-chart sources; TensorBoard "
            "charts need a readable local logdir (metadata.tensorboard_dir) "
            "and the tensorboard package"
        ),
    },
    "validate_contract": (
        "validate is read-only and exits 0 even when unhealthy: read the "
        "JSON ok field (false when stale running runs, missing required "
        "metadata, or projection conflicts exist); the research registry "
        "commands return an envelope with ok/error instead"
    ),
    "environment": {
        "homes": (
            "EXPNOTE_CONFIG_HOME else XDG_CONFIG_HOME else ~/.config/expnote; "
            "EXPNOTE_DATA_HOME else XDG_DATA_HOME else the user data home "
            "(workspaces live under the data home)"
        ),
        "browser": "EXPNOTE_NO_BROWSER=1 stops web/demo open from launching a browser",
        "research_extra": "pip install 'expnote[research]' adds the "
        "research layer dependencies",
        "web_demo": (
            "web --demo serves the built-in sample and cannot be combined "
            "with --workspace/--workspace-dir; it is not a run-registry workspace"
        ),
        "legacy_projections": (
            "The sync family refreshes W&B status and the legacy Markdown "
            "projections; the older markdown family does the same legacy "
            "projection work only. --pull-docs is error-only (document "
            "bodies are never imported); use --pull-analysis or doc update"
        ),
    },
    "run_templates": {
        "description": (
            "A topic may use a run template: typed, flat metadata keys (for "
            "example robotics.success) plus labels and page sections. No "
            "template means ml-rl, which changes nothing."
        ),
        "attach": "expnote topic add <title> --template <id>; "
        "topic update <title> --template <id> | --clear-template",
        "inspect": "expnote run-template list|show <id>|validate [file] --json",
        "write_values": "run add|update --meta-json "
        "'robotics.success={\"k\":14,\"n\":20}'; types validate and format "
        "but never rewrite stored values",
        "warnings": "template problems print as `Warning:` on stderr only; "
        "stdout, --json and exit codes are unchanged",
        "layers": "<workspace-dir>/run-templates/ wins, then the user config "
        "home run-templates/, then built-ins",
    },
    "run_record_template": {
        "description": (
            "One finished run record showing good Purpose, Relation, "
            "Result, Analysis, and Metadata content; use this shape"
        ),
        "example": {
            "run_id": "a7zf90k7",
            "purpose": "Train SAC on StackCube seed=1",
            "relation": (
                "Baseline for [[k2m9p3qw]] (higher actor-LR ablation on the same env)"
            ),
            "result": "78% success at 1M steps",
            "analysis": (
                "Success rate plateaued at 78% after roughly 700k "
                "steps; critic loss stabilized after 300k steps with "
                "no divergence, so this baseline is stable enough to "
                "compare against. [[k2m9p3qw]] (higher actor LR) "
                "converges faster but reaches a similar final success "
                "rate, so LR is not the current bottleneck. Next: "
                "rerun at 2M steps with image observations to confirm "
                "78% is a real plateau and not an early stop."
            ),
            "metadata": {
                "algo": "sac",
                "env_id": "StackCube-v1",
                "seed": 1,
                "total_steps": 1000000,
            },
            "status": "finished",
        },
        "checklist": [
            (
                "Purpose states the specific configuration or "
                "hypothesis under test, not just 'training run'"
            ),
            (
                "Relation links related runs with [[run_id]] so this "
                "run's place in a comparison chain is discoverable"
            ),
            (
                "Result is one line: the terminal headline metric "
                "only, no comparisons or causes"
            ),
            (
                "Analysis carries interpretation, diagnosis, "
                "comparisons via [[run_id]], and next steps; that "
                "content never belongs in Result"
            ),
            (
                "Metadata captures every hyperparameter needed to "
                "reproduce the run as typed key/values, not embedded "
                "in prose fields"
            ),
            (
                "status is set explicitly to finished or failed when "
                "the run concludes; running is not a resting state "
                "for reported results"
            ),
        ],
    },
}


def _emit(data: object, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(data, ensure_ascii=False, sort_keys=True))
    else:
        typer.echo(
            data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        )


def _emit_with_warnings(
    data: dict[str, object],
    warnings: list[str],
    as_json: bool,
) -> None:
    if warnings and as_json:
        data = {**data, "warnings": warnings}
    elif warnings:
        for warning in warnings:
            typer.echo(f"Warning: {warning}", err=True)
    _emit(data, as_json)


def _manual_metadata_count(
    meta: list[str] | None,
    meta_json: list[str] | None,
    metadata_json: str | None,
) -> int:
    count = len(meta or []) + len(meta_json or [])
    if metadata_json:
        try:
            value = json.loads(metadata_json)
        except json.JSONDecodeError:
            return count
        if isinstance(value, dict):
            count += len(value)
    return count


def _schema_key_list(keys: list[str]) -> list[str]:
    return sorted({key.strip() for key in keys if key.strip()})


def _schema_payload(row: sqlite3.Row) -> dict[str, object]:
    data = row_to_dict(row)
    data["required_metadata"] = json.loads(
        str(data.pop("required_metadata_json", "[]"))
    )
    data["algorithm"] = data["algorithm"] or None
    return data


def _topic_schema_rows(
    conn: sqlite3.Connection,
    topic_id: str,
    algorithm: str | None = None,
) -> list[sqlite3.Row]:
    params: list[object] = [topic_id]
    algorithm_clause = ""
    if algorithm is not None:
        algorithm_clause = "AND algorithm = ?"
        params.append(algorithm)
    return conn.execute(
        f"""
        SELECT *
        FROM topic_schemas
        WHERE topic_id = ? {algorithm_clause} AND deleted_at IS NULL
        ORDER BY algorithm ASC
        """,
        params,
    ).fetchall()


def _required_metadata_keys(
    conn: sqlite3.Connection,
    topic_id: str,
    metadata: dict[str, object],
) -> list[str]:
    algorithms = [""]
    algo = metadata.get("algorithm") or metadata.get("algo")
    if algo is not None:
        algorithms.append(str(algo))
    keys: set[str] = set()
    for row in conn.execute(
        """
        SELECT required_metadata_json
        FROM topic_schemas
        WHERE topic_id = ?
            AND algorithm IN ({})
            AND deleted_at IS NULL
        """.format(",".join("?" for _ in algorithms)),
        [topic_id, *algorithms],
    ):
        keys.update(json.loads(row["required_metadata_json"] or "[]"))
    return sorted(keys)


def _missing_required_metadata(
    conn: sqlite3.Connection,
    topic_id: str,
    metadata: dict[str, object],
) -> list[str]:
    required = _required_metadata_keys(conn, topic_id, metadata)
    return [key for key in required if key not in metadata]


def _run_creation_warnings(
    root: Path,
    *,
    state_dir: Path | None,
    run_data: dict[str, object],
    manual_metadata_count: int,
    cloned_from: str | None = None,
    imported: bool = False,
) -> list[str]:
    warnings: list[str] = []
    metadata = dict(run_data.get("metadata") or {})
    topic_id = str(run_data["topic_id"])
    with readonly_transaction(root, state_dir=state_dir) as conn:
        missing = _missing_required_metadata(conn, topic_id, metadata)
        sibling = conn.execute(
            """
            SELECT id
            FROM runs
            WHERE topic_id = ?
                AND id != ?
                AND deleted_at IS NULL
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """,
            (topic_id, run_data["id"]),
        ).fetchone()
    if missing:
        warnings.append("run is missing topic schema metadata: " + ", ".join(missing))
    if manual_metadata_count >= 3 and sibling is not None and cloned_from is None:
        warnings.append(
            "this topic already has runs; consider "
            f"`run add --from {sibling['id']}` or `import rlgarden <config.json>` "
            "to reduce metadata copy errors"
        )
    if not imported and _looks_like_benchmark_metadata(metadata):
        warnings.append(
            "metadata includes task/algorithm dimensions; consider `benchmark` "
            "commands for a task x algo matrix"
        )
    wandb_warning = _wandb_run_id_warning(str(run_data["id"]), metadata)
    if wandb_warning is not None:
        warnings.append(wandb_warning)
    return warnings


def _template_problems(
    conn: sqlite3.Connection,
    catalog: object,
    topic_id: str,
    metadata: dict[str, object],
) -> list[str]:
    """Template problems for one run's metadata (an unusable template included)."""
    from expnote.run_templates import topic_template, validate_metadata

    row = conn.execute(
        "SELECT template FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()
    requested = row["template"] if row is not None else None
    shown = topic_template(requested, catalog)  # type: ignore[arg-type]
    problems = [f"template: {shown.error}"] if shown.error else []
    return problems + validate_metadata(shown.resolved, metadata)


def _warn_template(
    root: Path, state_dir: Path | None, run_data: dict[str, object]
) -> None:
    """Template field problems for a run just written, on stderr (never stdout,
    never the exit code). Untemplated topics skip the catalog entirely."""
    from expnote.run_templates import load_catalog

    try:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                "SELECT template FROM topics WHERE id = ?", (run_data["topic_id"],)
            ).fetchone()
            if row is None or not row["template"]:
                return
            catalog = load_catalog(paths_for(root, state_dir).state_dir)
            problems = _template_problems(
                conn, catalog, str(run_data["topic_id"]), dict(run_data["metadata"])
            )
    except sqlite3.Error:
        return
    for problem in problems:
        typer.echo(f"Warning: {problem}", err=True)


def _looks_like_benchmark_metadata(metadata: dict[str, object]) -> bool:
    keys = set(metadata)
    return bool({"env_id", "task", "task_id"} & keys and {"algorithm", "algo"} & keys)


def _wandb_run_id_warning(
    run_id: str,
    metadata: dict[str, object],
) -> str | None:
    wandb_url = metadata.get("wandb_url")
    if not isinstance(wandb_url, str) or not wandb_url:
        return None
    try:
        wandb_run_id = parse_wandb_run_url(wandb_url).run_id
    except WandbLiveError:
        return None
    if wandb_run_id == run_id:
        return None
    return (
        f"wandb_url points to W&B run id {wandb_run_id!r}; "
        "prefer using the W&B run id as expnote run id"
    )


_WANDB_RESULT_KEYS = [
    "eval/return",
    "eval_return",
    "eval/episode_return",
    "eval/success_rate",
    "eval_success_rate",
    "success_rate",
    "return",
    "episode_return",
]


def _select_wandb_result(
    summary: dict[str, object],
    result_key: str | None,
) -> tuple[str | None, object | None]:
    keys = [result_key] if result_key is not None else _WANDB_RESULT_KEYS
    for key in keys:
        if key in summary and _is_result_value(summary[key]):
            return key, summary[key]
    return None, None


def _is_result_value(value: object) -> bool:
    return isinstance(value, int | float | str) and not isinstance(value, bool)


def _format_wandb_result(key: str, value: object) -> str:
    if isinstance(value, float):
        value_text = f"{value:.6g}"
    else:
        value_text = str(value)
    return f"{key}={value_text}"


_RESULT_HELP = (
    "One-line headline metric only; put interpretation, causes, and comparisons "
    "in Analysis."
)


def _refuse_research_vault_root(obsidian_root: Path) -> None:
    try:
        vault = research_vault_overlapping(obsidian_root)
    except ProjectionDisabled as error:
        raise typer.BadParameter(str(error)) from None
    if vault is not None:
        raise typer.BadParameter(research_vault_refusal(vault))


def _workspace_context(
    workspace: str | None,
    workspace_dir: Path | None,
    *,
    require_obsidian: bool = False,
) -> WorkspaceContext:
    return resolve_workspace(
        workspace=workspace,
        workspace_dir=workspace_dir,
        require_obsidian=require_obsidian,
    )


def _render_agent_guide() -> str:
    return "\n".join(
        [
            "# expnote agent guide",
            "",
            "Core rules:",
            "- SQLite is the source of truth",
            "- Browse runs and benchmarks with expnote web",
            "- Use --json for automation",
            "- Use expnote workspace use <name> before follow-up commands",
            "",
            "Minimal workflow:",
            "init -> collection add -> topic add --collection-id -> run add",
            "expnote web --no-open",
            "For rl-garden runs, prefer expnote import rlgarden <config.json>.",
            "For sibling runs, prefer expnote run add --from <existing_run_id>.",
            "Prefer using the wandb run id as expnote run id when available.",
            "Use expnote topic set-schema to declare required metadata keys.",
            "",
            "Read records from SQLite:",
            "expnote run show <run_id> --json",
            "expnote run show <run_id> --field purpose",
            "expnote run status running --json",
            "expnote run query --status running --json",
            'expnote run query --where "metadata.seed = 1" --json',
            "expnote run update <run_id> --append-analysis <text>",
            "expnote run update <run_id> --metadata-json '{\"seed\":1}'",
            "expnote run refresh <run_id> --apply --json",
            "expnote doc show <doc_id> --json",
            "expnote doc add --doc-id <doc_id> --collection-id <collection_id> "
            "--title <title> --run-id <run_id> --body <text> --json",
            "expnote doc update <doc_id> --append-body <text> --json",
            "",
            "Web editing:",
            "expnote web detail pages allow explicit Edit+Save for core run/doc text.",
            "Web saves write to SQLite and the audit log.",
            "",
            "Doc chart workflow:",
            "1. Put data in <workspace-dir>/doc-assets/<doc_id>/, e.g. metrics.csv",
            "2. Write <workspace-dir>/doc-assets/<doc_id>/charts.json",
            "3. Add {{ chart:<chart_id> }} to the doc body with doc update",
            "4. View the chart in expnote web",
            "Minimal charts.json for CSV/NPZ:",
            '[{"id":"eval_return","title":"Eval Return","type":"series",'
            '"source":"metrics.csv","x":"step",'
            '"y":["eval/return"],"max_points":2000}]',
            "Advanced Python charts use type=python and must write both png "
            "and plotly JSON outputs; timeout_seconds defaults to 30 "
            "(capped at 300). Series max_points defaults to 2000 "
            "(capped at 20000); .npz sources need NumPy.",
            "",
            "Run chart workflow:",
            "Set metadata.wandb_url or metadata.tensorboard_dir on a run.",
            "expnote web shows W&B/TensorBoard run charts as split metrics only.",
            "If tensorboard_dir/<run_id> exists, that child logdir is used.",
            "TensorBoard hparam/* and single-point scalars are skipped.",
            "",
            "Benchmark workflow:",
            "Create a benchmark and register its tasks and algorithms.",
            "expnote benchmark link <id> <run_id> --task <task> --algo <algorithm>",
            "expnote benchmark matrix <id> --json",
            "",
            "Workspace transfer:",
            "expnote workspace pack <archive.tar.gz> --workspace <name>",
            "expnote workspace unpack <archive.tar.gz> --workspace <name> "
            "--workspace-dir <dir> --no-obsidian",
            "A pack archive holds exactly expnote-pack.json plus the whole "
            "state directory under state/; unpack refuses other members. "
            "--replace deletes the whole target workspace-dir first.",
            "",
            "Workspace resolution: --workspace-dir wins, then --workspace "
            "<name>, then the active workspace (workspace use / init). "
            "init without --workspace uses --project or the folder name.",
            "Query grammar: run query/stats --where joins <field> <op> "
            "<literal> clauses with AND (ops =, !=, <, <=, >, >=; literals "
            "single-quoted strings, numbers, true/false, null; fields are "
            "built-ins or metadata.<key>). --order-by takes one built-in "
            "field plus ASC/DESC; stats --group-by takes a built-in field "
            "or metadata.<key>. run show --field prints one field.",
            "Metadata: --meta, then --meta-json, then --metadata-json "
            "(later wins per key); --unset-meta conflicts with setting the "
            "same key. topic set-schema replaces the required list "
            "(repeat --required-meta; omit it to clear).",
            "Status is free text set manually; only benchmark link needs a "
            "terminal finished/failed run. Generated ids look like "
            "topic_<12 hex chars>; run/collection/doc/benchmark ids are yours.",
            "Benchmark selectors: exactly one of --task/--task-id and one "
            "of --algo/--algo-id; link upserts the cell.",
            "Imports and refresh: import rlgarden needs schema_version 3 "
            "configs; run refresh and wandb status sync preview by default "
            "(exit 0), --apply writes. TensorBoard charts need a readable "
            "logdir and the tensorboard package.",
            "Validate exits 0 even when unhealthy: read JSON ok (false for "
            "stale runs, missing required metadata, projection conflicts).",
            "Environment: EXPNOTE_CONFIG_HOME / EXPNOTE_DATA_HOME else "
            "XDG_CONFIG_HOME / XDG_DATA_HOME; EXPNOTE_NO_BROWSER=1 stops "
            "browser launches; pip install 'expnote[research]' adds the "
            "research layer; web --demo serves the sample and cannot take "
            "--workspace/--workspace-dir.",
            "Artifacts and relations: artifact add/list/delete attach files "
            "or URIs to runs; relation add/delete link runs. Demo: "
            "expnote demo init|open|reset|remove manages the sample.",
            "Artifact hashes: artifact add <run_id> <path> --kind video "
            "--hash records sha256 and size without copying the file "
            "(--sha256 <hex> records a given digest; relative paths are "
            "relative to the workspace root); --meta-json '{\"label\":\"cam1\"}' "
            "saves a JSON object with the artifact.",
            "Run templates: a topic may use a template "
            "(expnote topic add|update <title> --template <id>; "
            "--clear-template). No template means ml-rl, which changes "
            "nothing. expnote run-template list|show <id>|validate [file] "
            "--json inspects them. Template fields are flat metadata keys "
            "such as robotics.success, written with --meta-json "
            "(robotics.success='{\"k\":14,\"n\":20}'); types validate and "
            "format but never rewrite stored values. run add|update print "
            "template problems as `Warning:` lines on stderr only; stdout, "
            "--json and exit codes do not change. Files live in "
            "<workspace-dir>/run-templates/ (wins), then the user config "
            "home, then built-ins.",
            "Legacy projections: the sync family and the older markdown "
            "family both maintain legacy Markdown projections (SQLite "
            "stays the truth); --pull-docs always errors, use "
            "--pull-analysis or doc update.",
            "",
            "Record updates:",
            "- status is manual; update completed runs with "
            "expnote run update <id> --status finished",
            "- Put one headline metric in Result and interpretation in Analysis.",
            "- Update the document body with expnote doc update --body-file.",
            "",
            "Handoff checks:",
            "expnote validate --json reports stale runs and missing topic metadata",
            "expnote validate --json",
            "",
            "Good run record template (run_id a7zf90k7):",
            "- Purpose: Train SAC on StackCube seed=1",
            "- Relation: Baseline for [[k2m9p3qw]] (higher actor-LR "
            "ablation on the same env)",
            "- Result: 78% success at 1M steps",
            "- Analysis: Success rate plateaued at 78% after roughly "
            "700k steps; critic loss stabilized after 300k steps with "
            "no divergence, so this baseline is stable enough to "
            "compare against. [[k2m9p3qw]] (higher actor LR) converges "
            "faster but reaches a similar final success rate, so LR is "
            "not the current bottleneck. Next: rerun at 2M steps with "
            "image observations to confirm 78% is a real plateau and "
            "not an early stop.",
            "- Metadata: algo=sac, env_id=StackCube-v1, seed=1, total_steps=1000000",
            "- status: finished",
            "Run record checklist:",
        ]
        + [f"- {item}" for item in _AGENT_GUIDE["run_record_template"]["checklist"]]
    )


def _collection_id_exists(conn: sqlite3.Connection, collection_id: str) -> str:
    row = conn.execute(
        "SELECT id FROM collections WHERE id = ? AND deleted_at IS NULL",
        (collection_id,),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"Collection not found: {collection_id}")
    return str(row["id"])


def _topic_id(
    conn: sqlite3.Connection,
    title: str,
    collection_id: str | None = None,
) -> str:
    params: list[object] = [title]
    collection_clause = ""
    if collection_id is not None:
        collection_clause = "AND collection_id = ?"
        params.append(collection_id)
    rows = conn.execute(
        f"""
        SELECT id FROM topics
        WHERE title = ? {collection_clause} AND deleted_at IS NULL
        ORDER BY created_at DESC, id DESC
        """,
        params,
    ).fetchall()
    if len(rows) > 1 and collection_id is None:
        raise typer.BadParameter(
            "--collection-id is required for duplicate topic title"
        )
    row = rows[0] if rows else None
    if row is None:
        raise typer.BadParameter(f"topic not found: {title}")
    return str(row["id"])


def _topic_id_or_title(
    conn: sqlite3.Connection,
    value: str,
    collection_id: str | None = None,
) -> str:
    row = conn.execute(
        "SELECT id FROM topics WHERE id = ? AND deleted_at IS NULL",
        (value,),
    ).fetchone()
    if row is not None:
        return str(row["id"])
    return _topic_id(conn, value, collection_id=collection_id)


def _topic_id_exists(conn: sqlite3.Connection, topic_id: str) -> str:
    row = conn.execute(
        "SELECT id FROM topics WHERE id = ? AND deleted_at IS NULL", (topic_id,)
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"topic not found: {topic_id}")
    return str(row["id"])


def _resolve_topic_id(
    conn: sqlite3.Connection,
    topic: str | None,
    topic_id: str | None,
    collection_id: str | None = None,
) -> str:
    if topic is not None and topic_id is not None:
        raise typer.BadParameter("--topic and --topic-id cannot be used together")
    if topic is None and topic_id is None:
        raise typer.BadParameter("--topic or --topic-id is required")
    if topic_id is not None:
        return _topic_id_exists(conn, topic_id)
    assert topic is not None
    return _topic_id(conn, topic, collection_id=collection_id)


GUIDE_TOPICS = ("agent", "research", "methodology")


@app.command(
    "guide",
    help=(
        "Show a built-in guide: "
        + ", ".join(f"`{name}`" for name in GUIDE_TOPICS)
        + ". Example: expnote guide research --json"
    ),
    rich_help_panel="Setup and maintenance",
)
def guide(
    topic: Annotated[
        str,
        typer.Argument(help="Guide topic: " + ", ".join(GUIDE_TOPICS) + "."),
    ] = "agent",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    if topic not in GUIDE_TOPICS:
        raise typer.BadParameter(
            "supported guide topics: " + ", ".join(GUIDE_TOPICS)
        )
    if topic == "research":
        research_commands.guide_research(json_output)
        return
    if topic == "methodology":
        from expnote.research import methodology_guide as research_methodology_guide

        research_methodology_guide.guide_methodology(json_output)
        return
    _emit(_AGENT_GUIDE if json_output else _render_agent_guide(), json_output)


@app.command(rich_help_panel="Setup and maintenance")
def init(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    obsidian_root: ObsidianRootOption = None,
    notes_dir: Annotated[
        str, typer.Option(help="Directory for run notes.")
    ] = "notes/runs",
    docs_dir: Annotated[
        str | None,
        typer.Option(help="Directory for analysis documents."),
    ] = None,
    index_path: Annotated[
        str,
        typer.Option(
            "--index-path",
            help="Generated auto-index path relative to workspace-dir.",
        ),
    ] = "index.md",
    project: Annotated[str | None, typer.Option(help="Project name.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Initialize an expnote workspace."""
    workspace_name = workspace or project or Path.cwd().name
    state_dir = (
        workspace_dir.expanduser().resolve()
        if workspace_dir is not None
        else default_workspace_dir(workspace_name).resolve()
    )
    root = (
        obsidian_root.expanduser().resolve() if obsidian_root is not None else state_dir
    )
    if obsidian_root is not None:
        _refuse_research_vault_root(root)
    output_docs_dir = docs_dir or default_docs_dir(notes_dir)
    if obsidian_root is not None:
        try:
            # Everything is checked before the first directory or file is made.
            validate_projection_paths(
                root,
                state_dir,
                notes_dir=notes_dir,
                docs_dir=output_docs_dir,
                index_path=index_path,
            )
        except RuntimeError as error:
            raise typer.BadParameter(str(error)) from None
    init_store(
        root,
        state_dir=state_dir,
        notes_dir=notes_dir,
        docs_dir=docs_dir,
        index_path=index_path,
        project=project or workspace_name,
        obsidian_enabled=obsidian_root is not None,
    )
    write_workspace_config(
        workspace=workspace_name,
        workspace_dir=state_dir,
        set_active=True,
    )
    append_event(
        root,
        "init",
        {
            "workspace": workspace_name,
            "workspace_dir": str(state_dir),
            "obsidian_root": str(obsidian_root.resolve()) if obsidian_root else None,
            "notes_dir": notes_dir if obsidian_root is not None else None,
            "docs_dir": output_docs_dir if obsidian_root is not None else None,
            "index_path": index_path,
            "index_scope": "workspace_dir",
        },
        state_dir=state_dir,
    )
    _emit(
        {
            "workspace": workspace_name,
            "workspace_dir": str(state_dir),
            "obsidian_root": str(obsidian_root.resolve()) if obsidian_root else None,
            "notes_dir": notes_dir if obsidian_root is not None else None,
            "docs_dir": output_docs_dir if obsidian_root is not None else None,
            "index_path": index_path,
            "index_scope": "workspace_dir",
        },
        json_output,
    )


@workspace_app.command("use", help="Set the active workspace for later commands.")
def workspace_use(
    workspace: Annotated[str, typer.Argument(help="Registered workspace name.")],
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    _emit(set_active_workspace(workspace), json_output)


@workspace_app.command("list", help="List registered workspaces and the active one.")
def workspace_list(
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    _emit(list_workspaces(), json_output)


@workspace_app.command("pack")
def workspace_pack(
    archive_path: Annotated[Path, typer.Argument(help="Output .tar.gz path.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Pack a workspace state directory for transfer to another device.

    The archive holds exactly `expnote-pack.json` plus the state directory
    under `state/`; the archive path must be a file name (not a directory) and
    cannot be inside the state directory. The database is a consistent
    snapshot, so a running `expnote web` is fine. Left out: the live WAL database
    sidecars (`expnote.sqlite-wal`, `-shm`, `-journal`), pre-migration database
    backups (`*.pre-*.sqlite`) and `*.bak` files. Symbolic links, hard links
    (any file with more than one name) and special files are refused, and so is
    a directory that cannot be read, so a pack is never silently incomplete.
    """
    ctx = _workspace_context(workspace, workspace_dir)
    state_dir = ctx.workspace_dir
    archive_path = archive_path.expanduser().resolve()
    if _is_relative_to(archive_path, state_dir):
        raise typer.BadParameter("archive path cannot be inside workspace-dir")
    if archive_path.is_dir():
        raise typer.BadParameter(
            f"archive path is a directory: {archive_path}; name the .tar.gz file"
        )
    db_path = state_dir / _PACK_DB
    try:
        db_info = db_path.lstat()
    except FileNotFoundError:
        raise typer.BadParameter(f"workspace database not found: {state_dir}") from None
    if stat.S_ISLNK(db_info.st_mode):
        raise _pack_refusal("a symbolic link", db_path)
    if not stat.S_ISREG(db_info.st_mode):
        raise _pack_refusal("a directory or special file", db_path)

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = _workspace_pack_manifest(ctx)
    # The state directory is staged first: the database is snapshotted with
    # SQLite's online backup (a live `expnote web` may hold it in WAL mode),
    # sidecar and backup files stay out, and links are refused, so the archive
    # always passes the checks `workspace unpack` runs.
    with tempfile.TemporaryDirectory(
        prefix=".expnote-pack-", dir=archive_path.parent
    ) as staging_text:
        staging = Path(staging_text)
        staged_state = staging / "state"
        _stage_workspace_state(state_dir, staged_state)
        staged_archive = staging / "workspace.tar.gz"
        with tarfile.open(staged_archive, "w:gz") as archive:
            info = tarfile.TarInfo("expnote-pack.json")
            payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode()
            info.size = len(payload)
            archive.addfile(info, fileobj=io.BytesIO(payload))
            archive.add(staged_state, arcname="state")
        with tarfile.open(staged_archive, "r:gz") as archive:
            _validate_workspace_archive(archive)
        os.replace(staged_archive, archive_path)

    _emit(
        {
            "archive_path": str(archive_path),
            "workspace": ctx.name,
            "workspace_dir": str(state_dir),
            "format": manifest["format"],
        },
        json_output,
    )


@workspace_app.command("unpack")
def workspace_unpack(
    archive_path: Annotated[Path, typer.Argument(help="Input .tar.gz path.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    obsidian_root: ObsidianRootOption = None,
    no_obsidian: Annotated[
        bool,
        typer.Option(
            "--no-obsidian",
            help="Remove Obsidian projection config for a web-only workspace.",
        ),
    ] = False,
    notes_dir: Annotated[
        str | None, typer.Option(help="Replacement run notes directory.")
    ] = None,
    docs_dir: Annotated[
        str | None, typer.Option(help="Replacement analysis documents directory.")
    ] = None,
    index_path: Annotated[
        str | None,
        typer.Option(
            "--index-path",
            help="Replacement auto-index path relative to workspace-dir.",
        ),
    ] = None,
    replace: Annotated[
        bool,
        typer.Option("--replace", help="Replace an existing target workspace-dir."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Unpack a workspace archive and rewrite local path config.

    Only `expnote-pack.json` and `state/` members are accepted. With
    --replace the whole target workspace-dir is deleted first; without
    it an existing non-empty target is refused. --no-obsidian strips the
    legacy projection keys from the unpacked config.
    """
    if workspace is None and workspace_dir is None:
        raise typer.BadParameter("--workspace or --workspace-dir is required")
    if no_obsidian and obsidian_root is not None:
        raise typer.BadParameter("--no-obsidian and --obsidian-root cannot be combined")
    has_obsidian_path_arg = any(item is not None for item in [notes_dir, docs_dir])
    if no_obsidian and has_obsidian_path_arg:
        raise typer.BadParameter(
            "--no-obsidian cannot be combined with --notes-dir or --docs-dir"
        )
    if obsidian_root is not None:
        _refuse_research_vault_root(obsidian_root.expanduser().resolve())

    if workspace_dir is not None:
        target_dir = workspace_dir.expanduser().resolve()
    else:
        assert workspace is not None
        target_dir = default_workspace_dir(workspace).resolve()
    workspace_name = workspace or target_dir.name
    replacing_existing = target_dir.exists() and any(target_dir.iterdir())
    if replacing_existing and not replace:
        raise typer.BadParameter(
            f"target workspace-dir already exists: {target_dir}. Use --replace."
        )

    archive_path = archive_path.expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix="expnote-unpack-") as tmp:
        tmp_path = Path(tmp)
        with tarfile.open(archive_path, "r:gz") as archive:
            _validate_workspace_archive(archive)
            archive.extractall(tmp_path, filter="data")
        extracted_state = tmp_path / "state"
        if not (extracted_state / "config.toml").exists():
            raise typer.BadParameter("archive does not contain state/config.toml")
        if not no_obsidian and obsidian_root is None:
            carried = _read_simple_config(extracted_state / "config.toml")
            carried_root = carried.get("obsidian_root") or carried.get("root")
            if carried_root:
                _refuse_research_vault_root(Path(carried_root).expanduser().resolve())
        if replacing_existing:
            shutil.rmtree(target_dir)
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(extracted_state), str(target_dir))

    config_path = target_dir / "config.toml"
    config = _read_simple_config(config_path)
    config["state_dir"] = str(target_dir)
    if no_obsidian:
        for key in ["obsidian_root", "root", "notes_dir", "docs_dir", "moc_path"]:
            config.pop(key, None)
        config.setdefault("index_path", index_path or "index.md")
    elif obsidian_root is not None:
        config["obsidian_root"] = str(obsidian_root.expanduser().resolve())
        config.pop("root", None)
    if notes_dir is not None:
        config["notes_dir"] = notes_dir
        if docs_dir is None and "docs_dir" not in config:
            config["docs_dir"] = default_docs_dir(notes_dir)
    if docs_dir is not None:
        config["docs_dir"] = docs_dir
    if index_path is not None:
        config["index_path"] = index_path
        config.pop("moc_path", None)  # legacy key, superseded
    _write_simple_config(config_path, config)

    write_workspace_config(
        workspace=workspace_name,
        workspace_dir=target_dir,
        set_active=True,
    )
    _emit(
        {
            "workspace": workspace_name,
            "workspace_dir": str(target_dir),
            "obsidian_root": config.get("obsidian_root"),
            "notes_dir": config.get("notes_dir"),
            "docs_dir": config.get("docs_dir"),
            "index_path": config.get("index_path") or config.get("moc_path"),
        },
        json_output,
    )


_PACK_DB = "expnote.sqlite"
_PACK_DB_SIDECARS = {f"{_PACK_DB}-wal", f"{_PACK_DB}-shm", f"{_PACK_DB}-journal"}
_PACK_BACKUP_RE = re.compile(r".+\.pre-.+\.sqlite(-wal|-shm|-journal)?")


def _pack_excludes(name: str, top_level: bool) -> bool:
    """Files `workspace pack` leaves out: live database sidecars (the snapshot
    replaces them), pre-migration database backups and `.bak` files."""
    if top_level and name in _PACK_DB_SIDECARS:
        return True
    return name.endswith(".bak") or _PACK_BACKUP_RE.fullmatch(name) is not None


def _pack_refusal(kind: str, path: Path) -> typer.BadParameter:
    return typer.BadParameter(f"workspace holds {kind}, which cannot be packed: {path}")


def _raise_walk_error(error: OSError) -> None:
    """`os.walk` skips an unreadable directory silently; a pack must not."""
    raise typer.BadParameter(
        f"workspace directory cannot be read, so it cannot be packed: "
        f"{error.filename}: {error.strerror}"
    )


def _stage_workspace_state(source: Path, target: Path) -> None:
    """Copy `source` to `target` for packing; refuse links and special files."""
    target.mkdir(parents=True)
    db_staged = False
    for current, dirs, files in os.walk(
        source, followlinks=False, onerror=_raise_walk_error
    ):
        here = Path(current)
        relative = here.relative_to(source)
        top_level = relative == Path(".")
        for name in dirs:
            entry = here / name
            if entry.is_symlink():
                raise _pack_refusal("a symbolic link", entry)
            if top_level and name == _PACK_DB:
                raise _pack_refusal("a directory", entry)
            (target / relative / name).mkdir(parents=True, exist_ok=True)
        for name in files:
            # Excluded files are never inspected: a live sidecar may vanish
            # between the listing and here.
            if _pack_excludes(name, top_level):
                continue
            path = here / name
            try:
                info = path.lstat()
            except FileNotFoundError:
                raise typer.BadParameter(
                    f"workspace file vanished while packing: {path}"
                ) from None
            if stat.S_ISLNK(info.st_mode):
                raise _pack_refusal("a symbolic link", path)
            if not stat.S_ISREG(info.st_mode):
                raise _pack_refusal("a special file", path)
            if info.st_nlink > 1:  # the database included
                raise _pack_refusal("a hard link", path)
            if top_level and name == _PACK_DB:
                _snapshot_database(path, target / name)
                db_staged = True
            else:
                _copy_regular_file(path, target / relative / name)
    if not db_staged or not (target / _PACK_DB).is_file():
        raise typer.BadParameter(f"workspace database not found: {source}")


def _copy_regular_file(source: Path, target: Path) -> None:
    """Copy the regular file at `source` from a verified descriptor.

    The descriptor is opened without following a link and checked after the
    open, so a file swapped for a link or another file since it was listed is
    refused instead of followed.
    """
    try:
        fd = open_regular_fd(source)
    except NotRegularFileError:
        raise _pack_refusal("a symbolic link or special file", source) from None
    except UnreadableFileError as error:
        raise typer.BadParameter(str(error)) from None
    if fd is None:
        raise typer.BadParameter(f"workspace file vanished while packing: {source}")
    with os.fdopen(fd, "rb") as origin:
        info = os.fstat(origin.fileno())
        if info.st_nlink > 1:
            raise _pack_refusal("a hard link", source)
        with open(target, "xb") as copy:
            shutil.copyfileobj(origin, copy)
    os.chmod(target, stat.S_IMODE(info.st_mode))
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))


def _snapshot_database(source: Path, target: Path) -> None:
    """A consistent copy of a database that may be open and in WAL mode.

    Holds a verified no-follow descriptor over the database while SQLite opens
    the non-resolved path read-only (`mode=ro`) and backs it up, checking that
    the pathname still refers to the very same single-link regular inode before
    and after reading.
    """
    try:
        fd = open_regular_fd(source)
    except NotRegularFileError:
        raise _pack_refusal("a symbolic link or special file", source) from None
    except UnreadableFileError as error:
        raise typer.BadParameter(str(error)) from None
    if fd is None:
        raise typer.BadParameter(f"workspace database vanished while packing: {source}")
    try:
        pinned = os.fstat(fd)
        if pinned.st_nlink > 1:
            raise _pack_refusal("a hard link", source)
        expected_id = (pinned.st_dev, pinned.st_ino)

        def _verify_same() -> None:
            try:
                cur = os.lstat(source)
            except FileNotFoundError:
                raise typer.BadParameter(
                    f"workspace database vanished while packing: {source}"
                ) from None
            if stat.S_ISLNK(cur.st_mode) or not stat.S_ISREG(cur.st_mode):
                raise _pack_refusal("a symbolic link or special file", source)
            if cur.st_nlink > 1:
                raise _pack_refusal("a hard link", source)
            if (cur.st_dev, cur.st_ino) != expected_id:
                raise _pack_refusal("a replaced file", source)

        def _proc_reg_fds() -> dict[str, tuple[int, int]] | None:
            try:
                names = os.listdir("/proc/self/fd")
            except OSError:
                return None
            found: dict[str, tuple[int, int]] = {}
            for fd_name in names:
                try:
                    info = os.stat(Path("/proc/self/fd") / fd_name)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    found[fd_name] = (info.st_dev, info.st_ino)
            return found

        def _verify_opened_fd(before: dict[str, tuple[int, int]] | None) -> None:
            if before is None:
                return
            after = _proc_reg_fds()
            if after is None:
                return
            matched = False
            parent_dir = source.parent.resolve()
            allowed_sidecars = {
                f"{source.name}-wal",
                f"{source.name}-shm",
                f"{source.name}-journal",
            }
            for fd_name, fid in after.items():
                if before.get(fd_name) == fid:
                    continue
                if fid == expected_id:
                    matched = True
                    continue
                proc_fd = Path("/proc/self/fd") / fd_name
                try:
                    link_target = Path(os.readlink(proc_fd))
                except OSError:
                    raise _pack_refusal("a replaced file", source) from None
                if (
                    link_target.parent.resolve() != parent_dir
                    or link_target.name not in allowed_sidecars
                ):
                    raise _pack_refusal("a replaced file", source)
            if not matched:
                raise _pack_refusal("a replaced file", source)

        _verify_same()
        before_fds = _proc_reg_fds()
        uri = f"{Path(os.path.abspath(source)).as_uri()}?mode=ro"
        try:
            origin = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as error:
            raise typer.BadParameter(
                f"workspace database cannot be opened for packing: {source}: {error}"
            ) from None
        try:
            origin.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            _verify_opened_fd(before_fds)
            _verify_same()
            copy = sqlite3.connect(target)
            try:
                origin.backup(copy)
            except sqlite3.Error as error:
                raise typer.BadParameter(
                    f"workspace database cannot be copied: {source}: {error}"
                ) from None
            finally:
                copy.close()
            _verify_same()
        finally:
            origin.close()
    finally:
        os.close(fd)


def _workspace_pack_manifest(ctx: WorkspaceContext) -> dict[str, object]:
    config = _read_simple_config(ctx.workspace_dir / "config.toml")
    return {
        "format": "expnote.workspace.v1",
        "schema_version": SCHEMA_VERSION,
        "workspace": ctx.name,
        "workspace_dir": str(ctx.workspace_dir),
        "obsidian_root": config.get("obsidian_root") or config.get("root"),
        "created_at": now_iso(),
    }


def _validate_workspace_archive(archive: tarfile.TarFile) -> None:
    names = {member.name for member in archive.getmembers()}
    for member in archive.getmembers():
        path = Path(member.name)
        if path.is_absolute() or ".." in path.parts:
            raise typer.BadParameter(f"unsafe archive member path: {member.name}")
        if member.name != "expnote-pack.json" and not (
            member.name == "state" or member.name.startswith("state/")
        ):
            raise typer.BadParameter(f"unexpected archive member: {member.name}")
        if member.issym() or member.islnk() or member.isdev():
            raise typer.BadParameter(f"unsafe archive member type: {member.name}")
    if "expnote-pack.json" not in names:
        raise typer.BadParameter("archive does not contain expnote-pack.json")
    if "state" not in names and not any(name.startswith("state/") for name in names):
        raise typer.BadParameter("archive does not contain state/")
    db_members = [m for m in archive.getmembers() if m.name == f"state/{_PACK_DB}"]
    if len(db_members) != 1 or not db_members[0].isfile():
        raise typer.BadParameter(
            f"archive must contain exactly one regular file state/{_PACK_DB}"
        )


def _read_simple_config(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        raise typer.BadParameter(f"config not found: {path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        data[key.strip()] = value.strip().strip('"')
    return data


def _write_simple_config(path: Path, data: dict[str, str]) -> None:
    ordered_keys = [
        "project",
        "state_dir",
        "obsidian_root",
        "notes_dir",
        "docs_dir",
        "index_path",
        "moc_path",
    ]
    keys = [key for key in ordered_keys if key in data]
    keys.extend(sorted(key for key in data if key not in set(keys)))
    path.write_text(
        "\n".join(f'{key} = "{_toml_string(str(data[key]))}"' for key in keys) + "\n",
        encoding="utf-8",
    )


def _toml_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _usable_template(workspace_dir: Path, template: str | None) -> str | None:
    """A template id a topic may use, else exit 2 listing the available ids."""
    if template is None:
        return None
    from expnote.run_templates.resolve import (
        TemplateNotFound,
        entry_or_error,
        load_catalog,
    )

    catalog = load_catalog(workspace_dir)
    try:
        entry = entry_or_error(catalog, template)
    except TemplateNotFound as exc:
        raise typer.BadParameter(str(exc)) from exc
    if entry.abstract:
        usable = ", ".join(
            tid
            for tid in catalog.usable_ids()
            if catalog.entries[tid].extends == entry.id
        )
        raise typer.BadParameter(
            f"template '{template}' is abstract; use one of its presets"
            + (f": {usable}" if usable else "")
        )
    return entry.id


@topic_app.command(
    "add", help="Create a topic under a collection and print its generated id."
)
def topic_add(
    title: Annotated[str, typer.Argument(help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str, typer.Option("--collection-id", help="Parent collection id.")
    ] = "default",
    summary: Annotated[str, typer.Option(help="Short topic summary.")] = "",
    template: Annotated[
        str | None,
        typer.Option(
            "--template",
            help="Run template for this topic's runs (see `run-template list`).",
        ),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    template = _usable_template(state_dir, template)
    ts = now_iso()
    topic_id = new_id("topic")
    with transaction(root, state_dir=state_dir) as conn:
        _collection_id_exists(conn, collection_id)
        conn.execute(
            """
            INSERT INTO topics(
                id, collection_id, title, summary, created_at, updated_at, template
            )
            VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (topic_id, collection_id, title, summary, ts, ts, template),
        )
    payload = {
        "id": topic_id,
        "collection_id": collection_id,
        "title": title,
        "summary": summary,
    }
    if template is not None:
        payload["template"] = template
    append_event(root, "topic.add", payload, state_dir=state_dir)
    _emit(payload, json_output)


@topic_app.command("list", help="List topics, optionally filtered by collection.")
def topic_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Filter by collection id.")
    ] = None,
    include_deleted: Annotated[
        bool, typer.Option(help="Include soft-deleted rows.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    clauses = []
    params: list[object] = []
    if not include_deleted:
        clauses.append("topics.deleted_at IS NULL")
    if collection_id is not None:
        clauses.append("topics.collection_id = ?")
        params.append(collection_id)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                f"""
                SELECT topics.*, collections.title AS collection_title
                FROM topics JOIN collections ON collections.id = topics.collection_id
                {where}
                ORDER BY topics.created_at DESC, topics.title DESC
                """,
                params,
            )
        ]
    _emit(rows, json_output)


@topic_app.command("update", help="Update a topic's title or summary.")
def topic_update(
    title: Annotated[str, typer.Argument(help="Existing topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Parent collection id.")
    ] = None,
    new_title: Annotated[str | None, typer.Option(help="New title.")] = None,
    summary: Annotated[str | None, typer.Option(help="New summary.")] = None,
    template: Annotated[
        str | None,
        typer.Option(
            "--template",
            help="Run template for this topic's runs (see `run-template list`).",
        ),
    ] = None,
    clear_template: Annotated[
        bool,
        typer.Option(
            "--clear-template", help="Go back to the default template (ml-rl)."
        ),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if template is not None and clear_template:
        raise typer.BadParameter("--template and --clear-template cannot be combined")
    template = _usable_template(state_dir, template)
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        tid = _topic_id(conn, title, collection_id=collection_id)
        old_row = conn.execute("SELECT * FROM topics WHERE id = ?", (tid,)).fetchone()
        old_data = row_to_dict(old_row)
        if template is not None or clear_template:
            conn.execute(
                "UPDATE topics SET template = ?, updated_at = ? WHERE id = ?",
                (template, ts, tid),
            )
        if new_title is not None:
            conn.execute(
                "UPDATE topics SET title = ?, updated_at = ? WHERE id = ?",
                (new_title, ts, tid),
            )
        if summary is not None:
            conn.execute(
                "UPDATE topics SET summary = ?, updated_at = ? WHERE id = ?",
                (summary, ts, tid),
            )
        row = conn.execute("SELECT * FROM topics WHERE id = ?", (tid,)).fetchone()
        new_data = row_to_dict(row)
        changed_fields = [
            field
            for field in ("title", "summary", "template")
            if old_data.get(field) != new_data.get(field)
        ]
        if changed_fields:
            conn.execute(
                """
                INSERT INTO topic_history(
                    id, topic_id, changed_at, fields_json,
                    old_values_json, new_values_json
                )
                VALUES(?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("topichist"),
                    tid,
                    ts,
                    json.dumps(changed_fields, ensure_ascii=False, sort_keys=True),
                    json.dumps(
                        {field: old_data.get(field) for field in changed_fields},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    json.dumps(
                        {field: new_data.get(field) for field in changed_fields},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                ),
            )
    data = row_to_dict(row)
    append_event(root, "topic.update", data, state_dir=state_dir)
    _emit(data, json_output)


@topic_app.command(
    "set-schema",
    help="Replace a topic's required metadata keys "
    "(repeat --required-meta; omit to clear).",
)
def topic_set_schema(
    title: Annotated[str, typer.Argument(help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Parent collection id.")
    ] = None,
    required_meta: Annotated[
        list[str] | None,
        typer.Option("--required-meta", help="Required metadata key."),
    ] = None,
    algorithm: Annotated[
        str | None,
        typer.Option("--algorithm", help="Optional algorithm-specific schema."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    keys = _schema_key_list(required_meta or [])
    ts = now_iso()
    algorithm_key = algorithm or ""
    with transaction(root, state_dir=state_dir) as conn:
        tid = _topic_id(conn, title, collection_id=collection_id)
        existing = conn.execute(
            """
            SELECT id FROM topic_schemas
            WHERE topic_id = ? AND algorithm = ?
            """,
            (tid, algorithm_key),
        ).fetchone()
        schema_id = str(existing["id"]) if existing is not None else new_id("schema")
        conn.execute(
            """
            INSERT INTO topic_schemas(
                id, topic_id, algorithm, required_metadata_json,
                created_at, updated_at, deleted_at
            )
            VALUES(?, ?, ?, ?, ?, ?, NULL)
            ON CONFLICT(topic_id, algorithm) DO UPDATE SET
                required_metadata_json = excluded.required_metadata_json,
                updated_at = excluded.updated_at,
                deleted_at = NULL
            """,
            (
                schema_id,
                tid,
                algorithm_key,
                json.dumps(keys, ensure_ascii=False, sort_keys=True),
                ts,
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM topic_schemas WHERE topic_id = ? AND algorithm = ?",
            (tid, algorithm_key),
        ).fetchone()
    data = _schema_payload(row)
    append_event(root, "topic.schema.set", data, state_dir=state_dir)
    _emit(data, json_output)


@topic_app.command("schema", help="Show a topic's required metadata schema.")
def topic_schema(
    title: Annotated[str, typer.Argument(help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Parent collection id.")
    ] = None,
    algorithm: Annotated[
        str | None,
        typer.Option("--algorithm", help="Show one algorithm-specific schema."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    with readonly_transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        tid = _topic_id(conn, title, collection_id=collection_id)
        rows = _topic_schema_rows(conn, tid, algorithm=algorithm or None)
    _emit([_schema_payload(row) for row in rows], json_output)


@topic_app.command("history", help="Show a topic's title/summary changelog.")
def topic_history(
    topic: Annotated[str, typer.Argument(help="Topic title or id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None,
        typer.Option("--collection-id", help="Parent collection id for title lookup."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    with readonly_transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        tid = _topic_id_or_title(conn, topic, collection_id=collection_id)
        rows = conn.execute(
            """
            SELECT *
            FROM topic_history
            WHERE topic_id = ?
            ORDER BY changed_at ASC, id ASC
            """,
            (tid,),
        ).fetchall()
    data = []
    for row in rows:
        item = row_to_dict(row)
        item["fields"] = json.loads(str(item.pop("fields_json", "[]")))
        item["old_values"] = json.loads(str(item.pop("old_values_json", "{}")))
        item["new_values"] = json.loads(str(item.pop("new_values_json", "{}")))
        data.append(item)
    _emit(data, json_output)


@topic_app.command("delete", help="Soft-delete a topic.")
def topic_delete(
    title: Annotated[str, typer.Argument(help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Parent collection id.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        tid = _topic_id(conn, title, collection_id=collection_id)
        conn.execute(
            "UPDATE topics SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, tid),
        )
    payload = {"title": title, "deleted_at": ts}
    append_event(root, "topic.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@run_app.command(
    "add", help="Create a run record (purpose, relation, result, metadata)."
)
@run_app.command(
    "create", help="Alias of `run add`: create a run record."
)
def run_add(
    run_id: Annotated[str, typer.Option("--run-id", "--id", help="Stable run id.")],
    topic: Annotated[
        str | None,
        typer.Option(
            "--topic",
            help="Topic title. Mutually exclusive with --topic-id.",
        ),
    ] = None,
    topic_id: Annotated[
        str | None,
        typer.Option("--topic-id", help="Topic id. Mutually exclusive with --topic."),
    ] = None,
    collection_id: Annotated[
        str | None,
        typer.Option(
            "--collection-id", help="Parent collection id when using --topic."
        ),
    ] = None,
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    run_from: Annotated[
        str | None,
        typer.Option(
            "--from", help="Clone purpose/metadata/topic from an existing run."
        ),
    ] = None,
    purpose: Annotated[str | None, typer.Option(help="Short run purpose.")] = None,
    relation: Annotated[str, typer.Option(help="Relation summary.")] = "",
    result: Annotated[str, typer.Option(help=_RESULT_HELP)] = "",
    analysis: Annotated[str | None, typer.Option(help="Run analysis.")] = None,
    analysis_file: Annotated[
        Path | None,
        typer.Option(
            "--analysis-file", help="Read analysis from a file, or - for stdin."
        ),
    ] = None,
    status: Annotated[str, typer.Option(help="Run status.")] = "running",
    meta: Annotated[
        list[str] | None, typer.Option("--meta", help="Metadata key=value.")
    ] = None,
    meta_json: Annotated[
        list[str] | None,
        typer.Option("--meta-json", help="Typed metadata key=json."),
    ] = None,
    metadata_json: Annotated[
        str | None,
        typer.Option("--metadata-json", help="Metadata JSON object to merge."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    analysis = _resolve_text_option(analysis, analysis_file, "--analysis")
    manual_count = _manual_metadata_count(meta, meta_json, metadata_json)
    try:
        metadata = _merge_metadata_options(meta, meta_json, metadata_json)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if run_from is not None:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            source = conn.execute(
                "SELECT * FROM runs WHERE id = ? AND deleted_at IS NULL", (run_from,)
            ).fetchone()
            if source is None:
                raise typer.BadParameter(f"--from run not found: {run_from}")
            source_data = row_to_dict(source)
        if purpose is None:
            purpose = source_data["purpose"]
        if topic is None and topic_id is None:
            topic_id = source_data["topic_id"]
        metadata = {**source_data["metadata"], **metadata}
    data = _insert_run(
        root,
        state_dir=state_dir,
        run_id=run_id,
        topic=topic,
        topic_id=topic_id,
        collection_id=collection_id,
        purpose=purpose or "",
        relation=relation,
        result=result,
        analysis=analysis or "",
        status=status,
        metadata=metadata,
    )
    warnings = _run_creation_warnings(
        root,
        state_dir=state_dir,
        run_data=data,
        manual_metadata_count=manual_count,
        cloned_from=run_from,
    )
    _warn_template(root, state_dir, data)
    _emit_with_warnings(data, warnings, json_output)


def _insert_run(
    root: Path,
    *,
    state_dir: Path | None = None,
    run_id: str,
    topic: str | None = None,
    topic_id: str | None = None,
    collection_id: str | None = None,
    purpose: str,
    relation: str,
    result: str,
    analysis: str,
    status: str,
    metadata: dict[str, object],
) -> dict[str, object]:
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        tid = _resolve_topic_id(conn, topic, topic_id, collection_id=collection_id)
        conn.execute(
            """
            INSERT INTO runs(
                id, topic_id, purpose, relation, result, status,
                started_at, updated_at, analysis, metadata_json
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                tid,
                purpose,
                relation,
                result,
                status,
                ts,
                ts,
                analysis,
                json.dumps(metadata, ensure_ascii=False, sort_keys=True),
            ),
        )
        doc_links.reresolve_targets(conn, target_kind="run", target_id=run_id)
        row = conn.execute(
            """
            SELECT runs.*, topics.title AS topic_title, topics.collection_id,
                collections.title AS collection_title
            FROM runs
            JOIN topics ON runs.topic_id = topics.id
            JOIN collections ON topics.collection_id = collections.id
            WHERE runs.id = ?
            """,
            (run_id,),
        ).fetchone()
    data = row_to_dict(row)
    append_event(root, "run.add", data, state_dir=state_dir)
    return data


@run_app.command(
    "list", help="List runs, optionally filtered by topic, collection or status."
)
def run_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    topic: Annotated[str | None, typer.Option(help="Filter by topic title.")] = None,
    status: Annotated[str | None, typer.Option(help="Filter by run status.")] = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Filter by collection id.")
    ] = None,
    include_deleted: Annotated[
        bool, typer.Option(help="Include soft-deleted rows.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    rows = _list_runs(
        root,
        state_dir=state_dir,
        topic=topic,
        status=status,
        collection_id=collection_id,
        include_deleted=include_deleted,
    )
    _emit(rows, json_output)


def _list_runs(
    root: Path,
    *,
    state_dir: Path | None,
    topic: str | None = None,
    status: str | None = None,
    collection_id: str | None = None,
    include_deleted: bool = False,
) -> list[dict[str, object]]:
    params: list[object] = []
    clauses = []
    if not include_deleted:
        clauses.append("runs.deleted_at IS NULL")
    if topic is not None:
        clauses.append("topics.title = ?")
        params.append(topic)
    if status is not None:
        clauses.append("runs.status = ?")
        params.append(status)
    if collection_id is not None:
        clauses.append("topics.collection_id = ?")
        params.append(collection_id)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with readonly_transaction(root, state_dir=state_dir) as conn:
        return [
            row_to_dict(row)
            for row in conn.execute(
                f"""
                SELECT runs.*, topics.title AS topic_title, topics.collection_id,
                    collections.title AS collection_title
                FROM runs
                JOIN topics ON runs.topic_id = topics.id
                JOIN collections ON topics.collection_id = collections.id
                {where}
                ORDER BY runs.started_at DESC, runs.id DESC
                """,
                params,
            )
        ]


@run_app.command("status", help="List runs with one (free-text, manual) status.")
def run_status(
    status: Annotated[str, typer.Argument(help="Run status to list.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    topic: Annotated[str | None, typer.Option(help="Filter by topic title.")] = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Filter by collection id.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    rows = _list_runs(
        root,
        state_dir=state_dir,
        topic=topic,
        status=status,
        collection_id=collection_id,
        include_deleted=False,
    )
    _emit(rows, json_output)


@run_app.command("show", help="Show one run; --field prints a single field.")
def run_show(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    field: Annotated[
        str | None, typer.Option("--field", help="Return one public run field.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        row = conn.execute(
            """
            SELECT runs.*, topics.title AS topic_title, topics.collection_id,
                collections.title AS collection_title
            FROM runs
            JOIN topics ON runs.topic_id = topics.id
            JOIN collections ON topics.collection_id = collections.id
            WHERE runs.id = ?
            """,
            (run_id,),
        ).fetchone()
    if row is None:
        raise typer.BadParameter(f"run not found: {run_id}")
    data = row_to_dict(row)
    if field is not None:
        _emit(_run_show_field(data, field), json_output)
    else:
        _emit(data, json_output)


@run_app.command(
    "update",
    help="Update a run's fields or metadata (--unset-meta removes keys).",
)
def run_update(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    purpose: Annotated[str | None, typer.Option(help="New purpose.")] = None,
    relation: Annotated[str | None, typer.Option(help="New relation.")] = None,
    result: Annotated[str | None, typer.Option(help=_RESULT_HELP)] = None,
    analysis: Annotated[str | None, typer.Option(help="New analysis.")] = None,
    analysis_file: Annotated[
        Path | None,
        typer.Option(
            "--analysis-file", help="Read new analysis from a file, or - for stdin."
        ),
    ] = None,
    append_analysis: Annotated[
        str | None,
        typer.Option(
            "--append-analysis",
            help="Append to Analysis, separated from existing text by one blank line.",
        ),
    ] = None,
    append_analysis_file: Annotated[
        Path | None,
        typer.Option(
            "--append-analysis-file",
            help="Read text to append to Analysis from a file, or - for stdin.",
        ),
    ] = None,
    status: Annotated[str | None, typer.Option(help="New status.")] = None,
    meta: Annotated[
        list[str] | None, typer.Option("--meta", help="Metadata key=value to merge.")
    ] = None,
    meta_json: Annotated[
        list[str] | None,
        typer.Option("--meta-json", help="Typed metadata key=json to merge."),
    ] = None,
    metadata_json: Annotated[
        str | None,
        typer.Option("--metadata-json", help="Metadata JSON object to merge."),
    ] = None,
    unset_meta: Annotated[
        list[str] | None,
        typer.Option("--unset-meta", help="Metadata key to delete."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if (analysis is not None or analysis_file is not None) and (
        append_analysis is not None or append_analysis_file is not None
    ):
        raise typer.BadParameter(
            "--analysis and --append-analysis cannot be used together"
        )
    analysis = _resolve_text_option(analysis, analysis_file, "--analysis")
    append_analysis = _resolve_text_option(
        append_analysis, append_analysis_file, "--append-analysis"
    )
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise typer.BadParameter(f"run not found: {run_id}")
        if append_analysis is not None:
            current_analysis = row["analysis"] or ""
            analysis = (
                append_analysis
                if current_analysis == ""
                else f"{current_analysis}\n\n{append_analysis}"
            )
        updates = {
            "purpose": purpose,
            "relation": relation,
            "result": result,
            "analysis": analysis,
            "status": status,
        }
        for key, value in updates.items():
            if value is not None:
                conn.execute(
                    f"UPDATE runs SET {key} = ?, updated_at = ? WHERE id = ?",
                    (value, ts, run_id),
                )
        if meta or meta_json or metadata_json or unset_meta:
            metadata = json.loads(row["metadata_json"] or "{}")
            try:
                updates = _merge_metadata_options(meta, meta_json, metadata_json)
                _check_metadata_unset_conflicts(updates, unset_meta or [])
            except ValueError as exc:
                raise typer.BadParameter(str(exc)) from exc
            for key in unset_meta or []:
                metadata.pop(key, None)
            metadata.update(updates)
            conn.execute(
                "UPDATE runs SET metadata_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(metadata, ensure_ascii=False, sort_keys=True), ts, run_id),
            )
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    data = row_to_dict(row)
    append_event(root, "run.update", data, state_dir=state_dir)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        missing = _missing_required_metadata(
            conn, str(data["topic_id"]), dict(data["metadata"])
        )
    warnings = []
    if missing:
        warnings.append("run is missing topic schema metadata: " + ", ".join(missing))
    _warn_template(root, state_dir, data)
    _emit_with_warnings(data, warnings, json_output)


@run_app.command(
    "refresh",
    help="Preview W&B status/result for a run (exit 0); --apply writes them.",
)
def run_refresh(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Write W&B summary/status updates to SQLite."),
    ] = False,
    result_key: Annotated[
        str | None,
        typer.Option("--result-key", help="Summary key to use for run.result."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        row = _run_row_or_error(conn, run_id)
        run = row_to_dict(row)
    metadata = dict(run["metadata"])
    wandb_url = metadata.get("wandb_url")
    if not isinstance(wandb_url, str) or not wandb_url:
        raise typer.BadParameter(f"run {run_id} has no metadata.wandb_url")
    try:
        fetched = fetch_wandb_run_summary(wandb_url)
    except WandbLiveError as exc:
        raise typer.BadParameter(exc.message) from exc
    summary = dict(fetched.get("summary") or {})
    wandb_state = str(fetched.get("state") or "")
    suggested_status = map_wandb_state_to_status(wandb_state) if wandb_state else None
    selected_key, selected_value = _select_wandb_result(summary, result_key)
    result_text = (
        _format_wandb_result(selected_key, selected_value)
        if selected_key is not None
        else None
    )
    updated: list[str] = []
    if apply:
        ts = now_iso()
        metadata["wandb_summary"] = summary
        metadata["wandb_summary_updated_at"] = ts
        if fetched.get("run_path"):
            metadata["wandb_run_path"] = fetched["run_path"]
        with transaction(root, state_dir=state_dir) as conn:
            if suggested_status is not None and suggested_status != run["status"]:
                conn.execute(
                    "UPDATE runs SET status = ?, updated_at = ? WHERE id = ?",
                    (suggested_status, ts, run_id),
                )
                updated.append("status")
            if result_text is not None and result_text != run["result"]:
                conn.execute(
                    "UPDATE runs SET result = ?, updated_at = ? WHERE id = ?",
                    (result_text, ts, run_id),
                )
                updated.append("result")
            conn.execute(
                "UPDATE runs SET metadata_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(metadata, ensure_ascii=False, sort_keys=True), ts, run_id),
            )
            updated.append("metadata")
        append_event(
            root,
            "run.update",
            {"id": run_id, "status": suggested_status, "result": result_text},
            state_dir=state_dir,
        )
    data = {
        "run_id": run_id,
        "apply": apply,
        "wandb_url": wandb_url,
        "wandb_state": wandb_state,
        "suggested_status": suggested_status,
        "summary": summary,
        "result_key": selected_key,
        "result": result_text,
        "result_key_not_found": result_key is not None and selected_key is None,
        "updated": updated,
    }
    _emit(data, json_output)


@run_app.command("delete", help="Soft-delete a run.")
def run_delete(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            "UPDATE runs SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, run_id),
        )
        doc_links.reresolve_targets(conn, target_kind="run", target_id=run_id)
    payload = {"id": run_id, "deleted_at": ts}
    append_event(root, "run.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


_RUN_ID_FK_COLUMNS: list[tuple[str, str]] = [
    ("relations", "src_run_id"),
    ("relations", "dst_run_id"),
    ("artifacts", "run_id"),
    ("doc_runs", "run_id"),
    ("benchmark_cells", "run_id"),
    ("collection_entries", "run_id"),
]

_ID_TOKEN_CHARS = "A-Za-z0-9_-"


def _replace_id_token(text: str, old_id: str, new_id: str) -> tuple[str, int]:
    """Replace old_id with new_id wherever it appears as a whole id token.

    A boundary check (not a plain substring replace) is required because run
    ids can be prefixes of other, unrelated run ids (e.g. "foo-s0" is a
    substring of the distinct run id "foo-s0-actionfix"), and a renamed run's
    own new_id can itself already contain old_id as a literal prefix (e.g. a
    wandb_run_id of "<old_id><hash-suffix>"). Only replace old_id when it is
    not immediately adjacent to another id character on either side.
    """
    if not text or old_id not in text:
        return text, 0
    pattern = re.compile(
        rf"(?<![{_ID_TOKEN_CHARS}]){re.escape(old_id)}(?![{_ID_TOKEN_CHARS}])"
    )
    return pattern.subn(new_id, text)


def _replace_id_in_metadata_value(
    value: object, old_id: str, new_id: str
) -> tuple[object, int]:
    if isinstance(value, str):
        return _replace_id_token(value, old_id, new_id)
    if isinstance(value, list):
        count = 0
        result = []
        for item in value:
            new_item, item_count = _replace_id_in_metadata_value(item, old_id, new_id)
            result.append(new_item)
            count += item_count
        return result, count
    if isinstance(value, dict):
        count = 0
        result = {}
        for key, item in value.items():
            new_item, item_count = _replace_id_in_metadata_value(item, old_id, new_id)
            result[key] = new_item
            count += item_count
        return result, count
    return value, 0


_RUN_TEXT_FIELDS = ("purpose", "relation", "result", "analysis")


def _run_id_field_changes(
    run: dict[str, object], old_id: str, new_id: str
) -> dict[str, tuple[object, int]]:
    """Return {column: (new_value, occurrence_count)} for changed columns.

    Column names are the actual `runs` SQL columns to update: the text
    fields directly, and "metadata_json" (re-serialized) for metadata.
    """
    changes: dict[str, tuple[object, int]] = {}
    for field in _RUN_TEXT_FIELDS:
        value = str(run.get(field) or "")
        new_value, count = _replace_id_token(value, old_id, new_id)
        if count:
            changes[field] = (new_value, count)
    metadata = run.get("metadata")
    if isinstance(metadata, dict):
        new_metadata, count = _replace_id_in_metadata_value(metadata, old_id, new_id)
        if count:
            changes["metadata_json"] = (
                json.dumps(new_metadata, ensure_ascii=False, sort_keys=True),
                count,
            )
    return changes


def _run_note_path(
    root: Path, state_dir: Path | None, obsidian_root: Path | None, run_id: str
) -> Path | None:
    if obsidian_root is None:
        return None
    config = read_config(root, state_dir=state_dir)
    notes_dir = guarded_path(root, config["notes_dir"], "notes_dir")
    return notes_dir / run_note_filename(run_id)


def _run_exists(conn: sqlite3.Connection, run_id: str) -> bool:
    row = conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
    return row is not None


NoUpdateLinksOption = Annotated[
    bool,
    typer.Option(
        "--no-update-links",
        help=(
            "Do not rewrite the [[...]] links in documents that name the old "
            "id or title; they are only counted."
        ),
    ),
]


def _link_update_notes(
    updates: dict[str, object], *, previewing: bool, as_json: bool
) -> list[str]:
    """Warning lines for links a rename could not (or was told not to) rewrite;
    the one-line summary goes to stderr in text mode."""
    notes: list[str] = []
    for item in updates["unresolved"]:  # type: ignore[attr-defined]
        notes.append(
            f"link {item['link']} in document {item['doc_id']} line "
            f"{item['line']} not rewritten: {item['reason']}"
        )
    if not updates["enabled"] and updates.get("left"):
        notes.append(
            f"{updates['left']} link(s) still name the old id or title and now "
            "point nowhere (--no-update-links)"
        )
    outside = link_rewrite.outside_warning(
        updates.get("outside") or [],  # type: ignore[arg-type]
        str(updates.get("from", "")),
    )
    if outside:
        notes.append(outside)
    line = link_rewrite.sentence(updates)  # type: ignore[arg-type]
    if line and not as_json:
        typer.echo(("Would update" + line[len("Updated") :]) if previewing else line)
    return notes


@run_app.command("rename")
def run_rename(
    old_id: Annotated[str, typer.Argument(help="Existing run id.")],
    new_run_id: Annotated[
        str, typer.Argument(metavar="NEW_ID", help="New run id (e.g. wandb_run_id).")
    ],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run", help="Report every planned change without committing."
        ),
    ] = False,
    no_update_links: NoUpdateLinksOption = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Rename a run id everywhere: FK tables, id mentions, [[links]] and notes."""
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if old_id == new_run_id:
        raise typer.BadParameter("old_id and new_id must differ")

    with readonly_transaction(root, state_dir=state_dir) as conn:
        if not _run_exists(conn, old_id):
            raise typer.BadParameter(f"run not found: {old_id}")
        if _run_exists(conn, new_run_id):
            raise typer.BadParameter(f"run already exists: {new_run_id}")
        fk_updates = {
            f"{table}.{column}": conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (old_id,)
            ).fetchone()[0]
            for table, column in _RUN_ID_FK_COLUMNS
        }
        all_runs = [row_to_dict(row) for row in conn.execute("SELECT * FROM runs")]
        old_hash_row = conn.execute(
            "SELECT analysis_rendered_hash FROM runs WHERE id = ?", (old_id,)
        ).fetchone()
        if dry_run:
            hits = link_rewrite.scan(conn, "run", old_id)
            after = link_rewrite.renamed_view(conn, "run", old_id, new_ident=new_run_id)
            try:
                preview = link_rewrite.plan(
                    conn, hits, cause="run.rename", old=old_id, new=new_run_id,
                    new_ident=new_run_id, names=[new_run_id], resolver_conn=after,
                )  # fmt: skip
            finally:
                after.close()
            link_updates = link_rewrite.summary(preview, enabled=not no_update_links)
            link_updates["outside"] = link_rewrite.outside_references(
                ctx.name, "run", old_id
            )
    old_analysis_hash = str(old_hash_row[0] or "") if old_hash_row else ""

    text_updates = []
    for run in all_runs:
        changes = _run_id_field_changes(run, old_id, new_run_id)
        if changes:
            text_updates.append(
                {
                    "run_id": run["id"],
                    "fields": {
                        field: count for field, (_, count) in sorted(changes.items())
                    },
                }
            )

    stale_note_warnings: list[str] = []
    try:
        old_note_path = _run_note_path(root, state_dir, ctx.obsidian_root, old_id)
    except ProjectionDisabled as error:
        old_note_path = None
        stale_note_warnings.append(f"stale run note not removed: {error}")
    if ctx.projection_refusal is not None and old_note_path is not None:
        if old_note_path.exists():
            stale_note_warnings.append(
                f"stale run note not removed ({old_note_path}): "
                f"{ctx.projection_refusal}"
            )
        old_note_path = None

    if dry_run:
        link_notes = _link_update_notes(
            link_updates, previewing=True, as_json=json_output
        )
        _emit_with_warnings(
            {
                "old_id": old_id,
                "new_id": new_run_id,
                "dry_run": True,
                "fk_updates": fk_updates,
                "text_updates": text_updates,
                "link_updates": link_updates,
                "stale_note_path": str(old_note_path) if old_note_path else None,
            },
            link_notes,
            json_output,
        )
        return

    ts = now_iso()
    other_updated_ids: list[str] = []
    outside = link_rewrite.outside_references(ctx.name, "run", old_id)
    with transaction(root, state_dir=state_dir) as conn:
        # migrate() may leave a pending implicit transaction open (from its own
        # idempotent meta upsert); PRAGMA foreign_keys is a no-op while a
        # transaction is pending, so flush it before toggling the pragma below.
        conn.commit()
        if not _run_exists(conn, old_id):
            raise typer.BadParameter(f"run not found: {old_id}")
        if _run_exists(conn, new_run_id):
            raise typer.BadParameter(f"run already exists: {new_run_id}")
        all_runs = [row_to_dict(row) for row in conn.execute("SELECT * FROM runs")]

        conn.execute("PRAGMA foreign_keys = OFF")
        if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 0:
            raise RuntimeError(
                "PRAGMA foreign_keys=OFF did not take effect; "
                "refusing to rename a run id with FK enforcement still on."
            )
        conn.execute("BEGIN IMMEDIATE")
        link_hits = link_rewrite.scan(conn, "run", old_id)
        conn.execute(
            "UPDATE runs SET id = ?, updated_at = ? WHERE id = ?",
            (new_run_id, ts, old_id),
        )
        for table, column in _RUN_ID_FK_COLUMNS:
            conn.execute(
                f"UPDATE {table} SET {column} = ? WHERE {column} = ?",
                (new_run_id, old_id),
            )
        for run in all_runs:
            changes = _run_id_field_changes(run, old_id, new_run_id)
            if not changes:
                continue
            row_id = new_run_id if run["id"] == old_id else str(run["id"])
            columns = list(changes)
            values = [new_value for new_value, _count in changes.values()]
            assignments = ", ".join(f"{column} = ?" for column in columns)
            conn.execute(
                f"UPDATE runs SET {assignments}, updated_at = ? WHERE id = ?",
                (*values, ts, row_id),
            )
            if row_id != new_run_id:
                other_updated_ids.append(row_id)
        for renamed in (old_id, new_run_id):
            doc_links.reresolve_targets(conn, target_kind="run", target_id=renamed)
        link_plan = link_rewrite.plan(
            conn, link_hits, cause="run.rename", old=old_id, new=new_run_id,
            new_ident=new_run_id, names=[new_run_id],
        )  # fmt: skip
        link_written = (
            []
            if no_update_links
            else link_rewrite.apply(conn, link_plan, next_updated_at)
        )
        # `transaction()` commits on normal exit from this block. PRAGMA
        # foreign_keys cannot be turned back on until then (it is a no-op
        # while a transaction is pending), so re-enabling it and running the
        # integrity check happen below on a fresh connection.

    with readonly_transaction(root, state_dir=state_dir) as conn:
        # connect_readonly() sets `PRAGMA foreign_keys = ON` on this fresh
        # connection, satisfying the ON-then-check ordering.
        orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
    if orphans:
        raise RuntimeError(
            "PRAGMA foreign_key_check found orphaned row(s) after renaming "
            f"{old_id} -> {new_run_id}: {[tuple(row) for row in orphans]}"
        )

    stale_note_removed = None
    if old_note_path is not None:
        try:
            outcome = retire_projected_note(old_note_path, old_analysis_hash)
        except (ProjectionDisabled, OSError) as error:
            outcome = None
            stale_note_warnings.append(
                f"stale run note not removed ({old_note_path}): {error}"
            )
        if outcome == "removed":
            stale_note_removed = str(old_note_path)
        elif outcome == "stripped":
            stale_note_warnings.append(
                f"stale run note {old_note_path}: only the expnote managed block "
                "was removed; your own text outside it is kept"
            )
        elif outcome == "edited":
            stale_note_warnings.append(
                f"stale run note {old_note_path} holds Analysis edits that were "
                "never imported; the whole note is left untouched. Copy the "
                "text you want to keep, then delete the note yourself"
            )
        elif outcome == "kept":
            stale_note_warnings.append(
                f"stale run note {old_note_path} has no expnote managed block; "
                "it is left as is"
            )

    rename_payload = {"old_id": old_id, "new_id": new_run_id}
    append_event(root, "run.rename", rename_payload, state_dir=state_dir)
    for run_id in other_updated_ids:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        append_event(root, "run.update", row_to_dict(row), state_dir=state_dir)
    for warning in link_rewrite.append_events(
        root, state_dir, link_written, link_plan
    ):
        stale_note_warnings.append(warning["message"])
    link_updates = link_rewrite.summary(link_plan, enabled=not no_update_links)
    link_updates["outside"] = outside
    stale_note_warnings.extend(
        _link_update_notes(link_updates, previewing=False, as_json=json_output)
    )

    _emit_with_warnings(
        {
            "old_id": old_id,
            "new_id": new_run_id,
            "fk_updates": fk_updates,
            "text_updated_run_ids": other_updated_ids,
            "link_updates": link_updates,
            "stale_note_removed": stale_note_removed,
        },
        stale_note_warnings,
        json_output,
    )


@run_app.command(
    "query",
    help="Query runs with --where/--order-by (see `expnote guide agent`).",
)
def run_query(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    status: Annotated[str | None, typer.Option(help="Filter by run status.")] = None,
    where: Annotated[
        str, typer.Option(help="Restricted SQL-like WHERE expression.")
    ] = "1 = 1",
    order_by: Annotated[
        str, typer.Option(help="Restricted SQL-like ORDER BY expression.")
    ] = "started_at DESC",
    limit: Annotated[int, typer.Option(help="Max rows.")] = 50,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    where_sql, where_params = _compile_run_where(where)
    if status is not None:
        where_sql = f"({where_sql}) AND runs.status = ?"
        where_params.append(status)
    order_sql = _compile_run_order_by(order_by)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                f"""
                SELECT runs.*, topics.title AS topic_title, topics.collection_id,
                    collections.title AS collection_title
                FROM runs
                JOIN topics ON runs.topic_id = topics.id
                JOIN collections ON topics.collection_id = collections.id
                WHERE runs.deleted_at IS NULL AND ({where_sql})
                ORDER BY {order_sql}
                LIMIT ?
                """,
                [*where_params, limit],
            )
        ]
    _emit(rows, json_output)


@run_app.command(
    "stats", help="Count runs grouped by a field or metadata.<key>."
)
def run_stats(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    group_by: Annotated[
        str, typer.Option("--group-by", help="Field or metadata.<key> to group by.")
    ] = "status",
    status: Annotated[str | None, typer.Option(help="Filter by run status.")] = None,
    where: Annotated[
        str, typer.Option(help="Restricted SQL-like WHERE expression.")
    ] = "1 = 1",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    where_sql, where_params = _compile_run_where(where)
    if status is not None:
        where_sql = f"({where_sql}) AND runs.status = ?"
        where_params.append(status)
    group_expr = _compile_run_query_field(group_by)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            {"group": row["group_value"], "count": row["count"]}
            for row in conn.execute(
                f"""
                SELECT COALESCE({group_expr}, '(unset)') AS group_value,
                    COUNT(*) AS count
                FROM runs
                JOIN topics ON runs.topic_id = topics.id
                JOIN collections ON topics.collection_id = collections.id
                WHERE runs.deleted_at IS NULL AND ({where_sql})
                GROUP BY group_value
                ORDER BY count DESC, group_value ASC
                """,
                where_params,
            )
        ]
    if json_output:
        _emit(rows, True)
    else:
        _emit(_format_run_stats(group_by, rows), False)


_RUN_DIFF_FIELDS = ["purpose", "relation", "result", "analysis", "status"]


@run_app.command("diff", help="Compare two runs field by field.")
def run_diff_command(
    run_id_a: Annotated[str, typer.Argument(help="First run id.")],
    run_id_b: Annotated[str, typer.Argument(help="Second run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        row_a = _run_row_or_error(conn, run_id_a)
        row_b = _run_row_or_error(conn, run_id_b)
    data_a = row_to_dict(row_a)
    data_b = row_to_dict(row_b)
    result = _diff_runs(run_id_a, data_a, run_id_b, data_b)
    if json_output:
        _emit(result, True)
    else:
        _emit(_format_run_diff(result), False)


def _run_row_or_error(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM runs WHERE id = ? AND deleted_at IS NULL", (run_id,)
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"run not found: {run_id}")
    return row


def _diff_runs(
    run_id_a: str,
    data_a: dict[str, object],
    run_id_b: str,
    data_b: dict[str, object],
) -> dict[str, object]:
    fields = {}
    for field in _RUN_DIFF_FIELDS:
        value_a = data_a[field]
        value_b = data_b[field]
        fields[field] = {"a": value_a, "b": value_b, "changed": value_a != value_b}
    meta_a = data_a["metadata"]
    meta_b = data_b["metadata"]
    keys = set(meta_a) | set(meta_b)
    only_in_a = {k: meta_a[k] for k in keys if k in meta_a and k not in meta_b}
    only_in_b = {k: meta_b[k] for k in keys if k in meta_b and k not in meta_a}
    changed = {
        k: {"a": meta_a[k], "b": meta_b[k]}
        for k in keys
        if k in meta_a and k in meta_b and meta_a[k] != meta_b[k]
    }
    same = {
        k: meta_a[k]
        for k in keys
        if k in meta_a and k in meta_b and meta_a[k] == meta_b[k]
    }
    return {
        "run_a": run_id_a,
        "run_b": run_id_b,
        "fields": fields,
        "metadata": {
            "only_in_a": only_in_a,
            "only_in_b": only_in_b,
            "changed": changed,
            "same": same,
        },
    }


def _format_run_diff(result: dict[str, object]) -> str:
    lines = [f"Run A: {result['run_a']}", f"Run B: {result['run_b']}"]
    fields = result["fields"]
    changed_fields = {k: v for k, v in fields.items() if v["changed"]}
    if changed_fields:
        lines.append("Fields:")
        for key, value in changed_fields.items():
            lines.append(f"  {key}: {value['a']!r} -> {value['b']!r}")
    else:
        lines.append("Fields: identical")
    metadata = result["metadata"]
    if metadata["changed"] or metadata["only_in_a"] or metadata["only_in_b"]:
        lines.append("Metadata:")
        for key, value in metadata["changed"].items():
            lines.append(f"  {key}: {value['a']!r} -> {value['b']!r}")
        for key, value in metadata["only_in_a"].items():
            lines.append(f"  {key}: {value!r} -> (unset)")
        for key, value in metadata["only_in_b"].items():
            lines.append(f"  {key}: (unset) -> {value!r}")
    else:
        lines.append("Metadata: identical")
    return "\n".join(lines)


@doc_app.command(
    "add",
    help="Create an analysis document (body may carry {{ chart:id }} placeholders).",
)
def doc_add(
    doc_id: Annotated[str, typer.Option("--doc-id", help="Stable document id.")],
    collection_id: Annotated[
        str, typer.Option("--collection-id", help="Parent collection id.")
    ],
    title: Annotated[str, typer.Option("--title", help="Document title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    body: Annotated[
        str | None,
        typer.Option(
            "--body",
            help=(
                "Document Markdown body. Use {{ chart:id }} for Web-only "
                "doc charts defined in workspace-dir/doc-assets/<doc_id>/charts.json."
            ),
        ),
    ] = None,
    body_file: Annotated[
        Path | None,
        typer.Option(
            "--body-file",
            help=(
                "Read body from a file, or - for stdin. Body may include "
                "{{ chart:id }} placeholders."
            ),
        ),
    ] = None,
    run_ids: Annotated[
        list[str] | None,
        typer.Option("--run-id", help="Related run id. Can be used repeatedly."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    body = _resolve_text_option(body, body_file, "--body")
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _collection_id_exists(conn, collection_id)
        conn.execute(
            """
            INSERT INTO docs(
                id, collection_id, title, body, metadata_json, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, collection_id, title, body or "", "{}", ts, ts),
        )
        doc_links.doc_changed(conn, doc_id)
        seen_run_ids: set[str] = set()
        position = 1
        for run_id in run_ids or []:
            if run_id in seen_run_ids:
                continue
            _require_run_in_collection(conn, run_id, collection_id)
            seen_run_ids.add(run_id)
            conn.execute(
                """
                INSERT INTO doc_runs(
                    id, doc_id, run_id, position, role, note, created_at, updated_at
                )
                VALUES(?, ?, ?, ?, '', '', ?, ?)
                """,
                (new_id("docrun"), doc_id, run_id, position, ts, ts),
            )
            position += 1
        data = _doc_data(conn, doc_id)
    append_event(root, "doc.add", data, state_dir=state_dir)
    _emit(data, json_output)


AgentProductOption = Annotated[
    str | None,
    typer.Option(
        "--product",
        help="The agent program (claude-code, codex, gemini-cli, ...): a lowercase "
        "slug (default: $EXPNOTE_AGENT_PRODUCT, else detected). Two agents of one "
        "program: add a name, claude-code-reviewer.",
    ),
]


@doc_app.command(
    "inbox",
    help="Annotations the user made on documents that wait for you (read only): "
    "this workspace's Runs documents and, with --project, that project's Overview "
    "documents. Methodology rounds are not listed here. With --product (or "
    "$EXPNOTE_AGENT_PRODUCT), the threads awaiting that agent or any agent.",
)
def doc_inbox_command(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    project: Annotated[
        str | None,
        typer.Option(
            "--project",
            help="Also list this research project's plan/evidence/result/"
            "analysis annotations.",
        ),
    ] = None,
    product: AgentProductOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    from expnote.research import agent_products, doc_inbox
    from expnote.research.errors import ResearchError

    ctx = _workspace_context(workspace, workspace_dir)
    try:
        product = agent_products.resolve(product)
    except ResearchError as error:
        typer.echo(f"{error.code}: {error.message}", err=True)
        raise typer.Exit(error.exit_code) from None
    warnings: list[dict[str, str]] = []
    items = doc_inbox.workspace_items(
        ctx.root, ctx.workspace_dir, ctx.name, warnings=warnings, product=product
    )
    if project:
        from expnote.research.methodology_cli import _readonly_preview_store
        from expnote.research.registry import open_project

        try:
            context = open_project(project)
            # Read only: a pending two-store recovery refuses, and the store is
            # opened `mode=ro` and migrated in memory (nothing is recovered,
            # created or upgraded on disk).
            with _readonly_preview_store(context.entry.id) as store:
                items = (
                    doc_inbox.project_items(store, context.entry.id, product)
                    + items
                )
        except ResearchError as error:
            typer.echo(f"{error.code}: {error.message}", err=True)
            raise typer.Exit(error.exit_code) from None
    for warning in warnings:
        typer.echo(f"Warning: {warning['message']}", err=True)
    data = {"workspace": ctx.name, "project": project, "documentAnnotations": items}
    if json_output:
        _emit(data, True)
        return
    if not items:
        typer.echo("nothing waits for you on documents")
        return
    for item in items:
        where = item["workspace"] or f"project {project}"
        typer.echo(
            f"{item['address']} ({item['docKind']} {item['docRef']} "
            f"v{item['versionSeq']}, {where}) [{item['intent']}]: {item['preview']}"
        )


@doc_app.command(
    "reply",
    help="Reply, as the agent, to a user annotation on a Runs document of this "
    "workspace. Previews by default (exit 4, nothing written); --apply records "
    "the reply (author_type agent) in the workspace's annotations.sqlite and "
    "audits it in events.jsonl.",
)
def doc_reply_command(
    annotation_id: Annotated[
        str, typer.Argument(help="The annotation (ANN-0001 or DOC-0001/ANN-1).")
    ],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    body: Annotated[
        str,
        typer.Option("--body", help="The reply text (Markdown, LaTeX allowed)."),
    ] = "",
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Also move the thread: answered, open or dismissed.",
        ),
    ] = None,
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help="The acting agent (<model> or agent:<model>) named on the reply; "
            "default `agent`. The names user, web, gui and system are reserved.",
        ),
    ] = None,
    product: AgentProductOption = None,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Record the reply (default: preview, exit 4)."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    from expnote.research import agent_products, runs_docs
    from expnote.research.errors import ResearchError

    ctx = _workspace_context(workspace, workspace_dir)
    try:
        by = _runs_agent(agent)
        product = agent_products.resolve(product)
        runs_docs.check_agent_reply(body, status)
        with runs_docs.open_readonly(ctx.workspace_dir) as store:
            if store is None:
                raise ResearchError(
                    "NOT_FOUND",
                    f"{annotation_id} was not found: this workspace has no "
                    "document annotations",
                    exit_code=3,
                )
            ann, runs_id = runs_docs.runs_annotation(store, annotation_id)
        data = {
            "annotation": ann["id"],
            "document": runs_id,
            "workspace": ctx.name,
            "author_type": "agent",
            "author": by,
            "product": product,
            "status": status,
            "applied": False,
            **_mention_warnings(body, product),
        }
        if not apply:
            _emit(data, json_output)
            raise typer.Exit(4)
        with runs_docs.locked_doc(
            ctx.root, ctx.workspace_dir, runs_id, ctx.workspace_dir
        ) as (store, _row), agent_products.acting(product):
            done = runs_docs.agent_reply(
                store, ann["id"], body=body, by=by, status=status
            )
        data = {
            **data,
            "applied": True,
            "status": done["annotation"]["status"],
        }
    except ResearchError as error:
        typer.echo(f"{error.code}: {error.message}", err=True)
        raise typer.Exit(error.exit_code) from None
    try:
        append_event(
            ctx.root,
            "doc.reply",
            {
                "annotation": data["annotation"],
                "document": runs_id,
                "author_type": "agent",
                "author": by,
                "status": done["annotation"]["status"],
            },
            state_dir=ctx.workspace_dir,
        )
    except OSError as error:
        data["warnings"] = [
            *data.get("warnings", []),
            {"code": "AUDIT_WRITE_FAILED", "message": str(error)},
        ]
    _emit(data, json_output)


def _mention_warnings(body, product):
    from expnote.research import agent_products

    found = agent_products.self_mention_warnings(body, product)
    return {"warnings": found} if found else {}


def _runs_agent(agent):
    from expnote.research.errors import ResearchError

    by = (agent or "agent").strip()
    if by.removeprefix("agent:") in {"", "user", "web", "gui", "system"}:
        raise ResearchError(
            "USAGE_BAD_VALUE",
            f"{by!r} cannot be the agent's name",
            exit_code=2,
            remediation="pass --agent <model>",
        )
    return by


@doc_app.command(
    "annotate",
    help="Open a thread, as the agent, on a Runs document of this workspace: an "
    "annotation that waits for the user. Previews by default (exit 4); --apply "
    "writes it to the workspace's annotations.sqlite and audits it.",
)
def doc_annotate_command(
    doc_id: Annotated[str, typer.Argument(help="The Runs document id.")],
    anchor_json: Annotated[
        str,
        typer.Option(
            "--anchor-json",
            help="Anchor as a JSON object: exact (the quoted text), sectionPath.",
        ),
    ],
    body: Annotated[
        str, typer.Option("--body", help="The text (Markdown, LaTeX allowed).")
    ] = "",
    expected_sha: Annotated[
        str | None,
        typer.Option(
            "--expected-sha",
            help="SHA-256 of the body as read (printed by the preview); a stale "
            "value is a CONFLICT.",
        ),
    ] = None,
    kind: Annotated[
        str, typer.Option("--kind", help="comment or agent_question.")
    ] = "comment",
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    agent: Annotated[
        str | None,
        typer.Option("--agent", help="<model> or agent:<model>; default `agent`."),
    ] = None,
    product: AgentProductOption = None,
    apply: Annotated[
        bool, typer.Option("--apply", help="Write (default: preview, exit 4).")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    from expnote.research import agent_products, doc_capabilities, runs_docs
    from expnote.research.errors import ResearchError
    from expnote.research.refs import linked_project_id

    ctx = _workspace_context(workspace, workspace_dir)
    try:
        by = _runs_agent(agent)
        product = agent_products.resolve(product)
        try:
            anchor = json.loads(anchor_json)
        except ValueError:
            raise ResearchError(
                "USAGE_BAD_VALUE", "--anchor-json is a JSON object", exit_code=2
            ) from None
        if not body.strip():
            raise ResearchError(
                "USAGE_BAD_VALUE", "--body is required", exit_code=2
            )
        project_id = linked_project_id(ctx.name)
        layer = (
            doc_capabilities.read_project_layer(project_id) if project_id else {}
        )
        caps = runs_docs.capabilities(project_layer=layer)
        conn = runs_docs.open_runs_readonly(ctx.root, ctx.workspace_dir)
        try:
            sha = runs_docs.text_sha(runs_docs.live_doc(conn, doc_id)["body"])
        finally:
            conn.close()
        data = {
            "document": doc_id,
            "workspace": ctx.name,
            "author_type": "agent",
            "author": by,
            "product": product,
            "sha256": sha,
            "applied": False,
            **_mention_warnings(body, product),
        }
        if not apply:
            _emit(data, json_output)
            raise typer.Exit(4)
        with runs_docs.locked_doc(
            ctx.root, ctx.workspace_dir, doc_id, ctx.workspace_dir
        ) as (store, row), agent_products.acting(product):
            done = runs_docs.create_annotation(
                store,
                row,
                body=body,
                anchor=anchor,
                expected_sha256=expected_sha or sha,
                kind=kind,
                caps=caps,
                author_type="agent",
                author_id=by,
                author_model=None if by == "agent" else by.removeprefix("agent:"),
            )
        data = {**data, "applied": True, "annotation": done["annotation"]}
    except ResearchError as error:
        typer.echo(f"{error.code}: {error.message}", err=True)
        raise typer.Exit(error.exit_code) from None
    try:
        append_event(
            ctx.root,
            "doc.annotate",
            {
                "annotation": data["annotation"]["id"],
                "document": doc_id,
                "author_type": "agent",
                "author": by,
            },
            state_dir=ctx.workspace_dir,
        )
    except OSError as error:
        data["warnings"] = [
            *data.get("warnings", []),
            {"code": "AUDIT_WRITE_FAILED", "message": str(error)},
        ]
    _emit(data, json_output)


@doc_app.command("show", help="Show an analysis document and its linked runs.")
def doc_show(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        data = _doc_data(conn, doc_id)
    _emit(data, json_output)


@doc_app.command(
    "links",
    help="Show the [[links]] in a document and the live documents that link to it.",
)
def doc_links_command(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    from expnote.research.refs import project_refs

    ctx = _workspace_context(workspace, workspace_dir)
    # The page's own resolver: this workspace first, then the one linked research
    # project (a plan, a decision, a document), so a link is "missing" here only
    # when the rendered page shows it as plain text too.
    with (
        project_refs(ctx.name) as linked,
        readonly_transaction(ctx.root, state_dir=ctx.workspace_dir) as conn,
    ):
        row = _require_doc_row(conn, doc_id)
        resolver = doc_links.chain_refs(
            doc_links.local_ref_resolver(conn, workspace_name=ctx.name), linked
        )
        data: dict[str, object] = {
            "doc_id": doc_id,
            "title": row["title"],
            "links": doc_links.doc_outgoing_links(conn, doc_id, resolver),
            "backlinks": doc_links.doc_backlinks(conn, doc_id),
        }
    if json_output:
        _emit(data, True)
        return
    _emit(_format_doc_links(data), False)


def _format_doc_links(data: dict[str, Any]) -> str:
    lines = [f"{data['doc_id']}  {data['title']}", "", "Links:"]
    for link in data["links"]:
        written = f"[[{link['raw']}]]"
        if link["resolution"] == "ambiguous":
            options = ", ".join(c["id"] for c in link["candidates"])
            state = f"ambiguous ({options})"
        elif link["target_id"]:
            state = f"{link['target_kind']} {link['target_id']} ({link['resolution']})"
        else:
            state = "missing"
        lines.append(f"  line {link['line_no']}: {written} -> {state}")
    if not data["links"]:
        lines.append("  (none)")
    lines += ["", "Referenced by:"]
    for back in data["backlinks"]:
        lines.append(
            f"  {back['src_doc_id']}  {back['title']}  "
            f"line {back['line_no']}: [[{back['raw']}]]"
        )
    if not data["backlinks"]:
        lines.append("  (none)")
    return "\n".join(lines)


@doc_app.command("list", help="List analysis documents, optionally by collection.")
def doc_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Filter by collection id.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    params: list[object] = []
    collection_clause = ""
    if collection_id is not None:
        collection_clause = "AND docs.collection_id = ?"
        params.append(collection_id)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = conn.execute(
            f"""
            SELECT docs.*, collections.title AS collection_title
            FROM docs JOIN collections ON docs.collection_id = collections.id
            WHERE docs.deleted_at IS NULL {collection_clause}
            ORDER BY docs.updated_at DESC, docs.id DESC
            """,
            params,
        ).fetchall()
        data = [_doc_from_row(conn, row) for row in rows]
    _emit(data, json_output)


@doc_app.command("update", help="Update a document's title, body or metadata.")
def doc_update(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    title: Annotated[str | None, typer.Option(help="New document title.")] = None,
    body: Annotated[
        str | None,
        typer.Option(
            "--body",
            help=(
                "New Markdown body. Use {{ chart:id }} for Web-only doc charts "
                "defined in workspace-dir/doc-assets/<doc_id>/charts.json."
            ),
        ),
    ] = None,
    body_file: Annotated[
        Path | None,
        typer.Option(
            "--body-file",
            help=(
                "Read new body from a file, or - for stdin. Body may include "
                "{{ chart:id }} placeholders."
            ),
        ),
    ] = None,
    append_body: Annotated[
        str | None,
        typer.Option(
            "--append-body",
            help=(
                "Append to body, separated from existing text by one blank line. "
                "May include {{ chart:id }} placeholders."
            ),
        ),
    ] = None,
    append_body_file: Annotated[
        Path | None,
        typer.Option(
            "--append-body-file",
            help=(
                "Read text to append to body from a file, or - for stdin. "
                "May include {{ chart:id }} placeholders."
            ),
        ),
    ] = None,
    meta: Annotated[
        list[str] | None, typer.Option("--meta", help="Metadata key=value to merge.")
    ] = None,
    meta_json: Annotated[
        list[str] | None,
        typer.Option("--meta-json", help="Typed metadata key=json to merge."),
    ] = None,
    metadata_json: Annotated[
        str | None,
        typer.Option("--metadata-json", help="Metadata JSON object to merge."),
    ] = None,
    unset_meta: Annotated[
        list[str] | None,
        typer.Option("--unset-meta", help="Metadata key to delete."),
    ] = None,
    no_update_links: NoUpdateLinksOption = False,
    amend: Annotated[
        bool,
        typer.Option(
            "--amend",
            help="Fix the annotated document's current version in place (a "
            "small fix): its number stays and its annotations follow the edit. "
            "A body change of a document with a recorded version needs --amend "
            "or --new-version.",
        ),
    ] = False,
    new_version: Annotated[
        bool,
        typer.Option(
            "--new-version",
            help="Record the body change as the annotated document's next version.",
        ),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if (body is not None or body_file is not None) and (
        append_body is not None or append_body_file is not None
    ):
        raise typer.BadParameter("--body and --append-body cannot be used together")
    if amend and new_version:
        raise typer.BadParameter("--amend and --new-version cannot be used together")
    mode = "amend" if amend else "new-version" if new_version else None
    from expnote.research.errors import ResearchError

    body = _resolve_text_option(body, body_file, "--body")
    append_body = _resolve_text_option(append_body, append_body_file, "--append-body")
    ts = now_iso()
    recorded = None
    with contextlib.ExitStack() as stack:
        sidecar = None
        if body is not None or append_body is not None:
            sidecar = _versioned_sidecar(stack, state_dir, doc_id)
        conn = stack.enter_context(
            _doc_update_transaction(root, state_dir, sidecar)
        )
        row = _require_doc_row(conn, doc_id)
        changes_body = body is not None or append_body is not None
        if amend and sidecar is None and changes_body:
            _doc_update_refuse(
                ResearchError(
                    "NOTHING_TO_AMEND",
                    f"{doc_id}: no recorded version to amend",
                    exit_code=2,
                    remediation=(
                        f"expnote doc update {doc_id} --body-file <file> "
                        "(without --amend)"
                    ),
                ),
                json_output,
            )
        if append_body is not None:
            current_body = row["body"] or ""
            body = (
                append_body
                if current_body == ""
                else f"{current_body}\n\n{append_body}"
            )
        before = dict(row)
        if sidecar is not None and (body or "") != (row["body"] or "") and not mode:
            _doc_update_refuse(_version_choice_error(doc_id), json_output)
        link_hits = None
        if title is not None:
            outside = link_rewrite.outside_references(
                ctx.name, "wsdoc", doc_id, old_title=str(row["title"])
            )
            # A new body is the author's own text: only other documents follow.
            link_hits = link_rewrite.scan(
                conn, "doc", doc_id, skip=doc_id if body is not None else None
            )
            conn.execute(
                "UPDATE docs SET title = ?, updated_at = ? WHERE id = ?",
                (title, ts, doc_id),
            )
        if body is not None:
            conn.execute(
                "UPDATE docs SET body = ?, updated_at = ? WHERE id = ?",
                (body, ts, doc_id),
            )
        if meta or meta_json or metadata_json or unset_meta:
            metadata = json.loads(row["metadata_json"] or "{}")
            try:
                updates = _merge_metadata_options(meta, meta_json, metadata_json)
                _check_metadata_unset_conflicts(updates, unset_meta or [])
            except ValueError as exc:
                raise typer.BadParameter(str(exc)) from exc
            for key in unset_meta or []:
                metadata.pop(key, None)
            metadata.update(updates)
            conn.execute(
                "UPDATE docs SET metadata_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(metadata, ensure_ascii=False, sort_keys=True), ts, doc_id),
            )
        if title is not None or body is not None:
            doc_links.doc_changed(conn, doc_id, old_title=str(row["title"]))
        link_plan = link_written = None
        if link_hits is not None:
            link_plan = link_rewrite.plan(
                conn, link_hits, cause="doc.retitle", old=str(row["title"]),
                new=title, new_ident=doc_id, names=[title, doc_id],
            )  # fmt: skip
            link_written = (
                []
                if no_update_links
                else link_rewrite.apply(conn, link_plan, next_updated_at)
            )
        if sidecar is not None and mode:
            from expnote.research import runs_docs

            after = dict(
                conn.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
            )
            recorded = runs_docs.record_edit_in(
                sidecar, before, after, amend=mode == "amend", actor="cli"
            )
        data = _doc_data(conn, doc_id)
    if recorded:
        from expnote.research import runs_docs

        data = {**data, **runs_docs.version_fields(recorded)}
    elif mode:
        data = {**data, "version": None}
    append_event(root, "doc.update", data, state_dir=state_dir)
    if link_plan is None:
        _emit(data, json_output)
        return
    for warning in link_rewrite.append_events(root, state_dir, link_written, link_plan):
        typer.echo(f"Warning: {warning['message']}", err=True)
    link_updates = link_rewrite.summary(link_plan, enabled=not no_update_links)
    link_updates["outside"] = outside
    notes = _link_update_notes(link_updates, previewing=False, as_json=json_output)
    _emit_with_warnings({**data, "link_updates": link_updates}, notes, json_output)


def _versioned_sidecar(stack, state_dir, doc_id):
    """The annotation sidecar (open, no transaction yet) when it records a
    version of Runs document `doc_id` (a body change then amends that version
    or records the next); None otherwise."""
    from expnote.research import runs_docs

    with runs_docs.open_readonly(state_dir) as store:
        if not runs_docs.has_recorded_version(store, doc_id):
            return None
    return stack.enter_context(runs_docs.open_writable(state_dir))


@contextlib.contextmanager
def _doc_update_transaction(root, state_dir, sidecar):
    """The workspace database in a write transaction. With the annotation
    `sidecar`, both stores take the update as one commit (`atomic_two_store`:
    a backup of the sidecar and a commit marker, settled on the next open),
    the same two-store commit as the Web UI's edit (`runs_docs.edit_doc`)."""
    if sidecar is None:
        with transaction(root, state_dir=state_dir, immediate=True) as conn:
            yield conn
        return
    from expnote.db import connect, paths_for
    from expnote.research import runs_docs
    from expnote.research.annotation_store import atomic_two_store

    conn = connect(root, state_dir)
    try:
        primary = runs_docs._PrimaryStore(conn, paths_for(root, state_dir).db_path)
        with atomic_two_store(sidecar, primary):
            yield conn
    finally:
        conn.close()


def _version_choice_error(doc_id):
    from expnote.research.annotation_store import version_choice_required

    base = f"expnote doc update {doc_id} --body-file <file>"
    return version_choice_required(
        doc_id, amend_command=f"{base} --amend", new_command=f"{base} --new-version"
    )


def _doc_update_refuse(error, json_output):
    """Refuse `doc update` the way research commands do: the JSON error
    envelope on stdout under `--json`, else the code, message and remediation
    on stderr."""
    from expnote.research.envelope import dump_json, failure_envelope

    if json_output:
        typer.echo(dump_json(failure_envelope("doc update", error)))
    else:
        typer.echo(f"{error.code}: {error.message}", err=True)
        if error.remediation:
            typer.echo(f"  try: {error.remediation}", err=True)
    raise typer.Exit(error.exit_code)


@doc_app.command("link", help="Attach a run to a document at a position.")
def doc_link(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    role: Annotated[str, typer.Option(help="Run role in this document.")] = "",
    note: Annotated[str, typer.Option(help="Link note.")] = "",
    position: Annotated[
        int | None, typer.Option(help="Position in related runs.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        doc = _require_doc_row(conn, doc_id)
        _require_run_in_collection(conn, run_id, str(doc["collection_id"]))
        existing = conn.execute(
            "SELECT position, deleted_at FROM doc_runs WHERE doc_id = ? AND run_id = ?",
            (doc_id, run_id),
        ).fetchone()
        if position is None:
            if existing is not None and existing["deleted_at"] is None:
                position = int(existing["position"])
            else:
                position = _next_doc_run_position(conn, doc_id)
        conn.execute(
            """
            INSERT INTO doc_runs(
                id, doc_id, run_id, position, role, note, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id, run_id) DO UPDATE SET
                position = excluded.position,
                role = excluded.role,
                note = excluded.note,
                updated_at = excluded.updated_at,
                deleted_at = NULL
            """,
            (new_id("docrun"), doc_id, run_id, position, role, note, ts, ts),
        )
        _normalize_doc_run_positions(conn, doc_id, ts)
        data = _doc_data(conn, doc_id)
    append_event(root, "doc.link", data, state_dir=state_dir)
    _emit(data, json_output)


@doc_app.command("unlink", help="Detach a run from a document.")
def doc_unlink(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_doc_row(conn, doc_id)
        conn.execute(
            """
            UPDATE doc_runs
            SET deleted_at = ?, updated_at = ?
            WHERE doc_id = ? AND run_id = ?
            """,
            (ts, ts, doc_id, run_id),
        )
        _normalize_doc_run_positions(conn, doc_id, ts)
        data = _doc_data(conn, doc_id)
    append_event(
        root,
        "doc.unlink",
        {"doc_id": doc_id, "run_id": run_id},
        state_dir=state_dir,
    )
    _emit(data, json_output)


@doc_app.command("delete", help="Soft-delete an analysis document.")
def doc_delete(
    doc_id: Annotated[str, typer.Argument(help="Document id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir, immediate=True) as conn:
        row = _require_doc_row(conn, doc_id)
        conn.execute(
            "UPDATE docs SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, doc_id),
        )
        doc_links.doc_changed(conn, doc_id, old_title=str(row["title"]))
        conn.execute(
            """
            UPDATE doc_runs
            SET deleted_at = ?, updated_at = ?
            WHERE doc_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, doc_id),
        )
    payload = {"id": doc_id, "deleted_at": ts}
    append_event(root, "doc.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@relation_app.command("add", help="Add a typed relation from one run to another.")
def relation_add(
    src_run_id: Annotated[str, typer.Argument(help="Source run id.")],
    dst_run_id: Annotated[str, typer.Argument(help="Destination run id.")],
    kind: Annotated[str, typer.Option(help="Relation kind.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    note: Annotated[str, typer.Option(help="Relation note.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    rid = new_id("rel")
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            """
            INSERT INTO relations(id, src_run_id, dst_run_id, kind, note, created_at)
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (rid, src_run_id, dst_run_id, kind, note, ts),
        )
    payload = {
        "id": rid,
        "src_run_id": src_run_id,
        "dst_run_id": dst_run_id,
        "kind": kind,
    }
    append_event(root, "relation.add", payload, state_dir=state_dir)
    _emit(payload, json_output)


@relation_app.command("delete", help="Delete a run relation by id.")
def relation_delete(
    relation_id: Annotated[str, typer.Argument(help="Relation id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            "UPDATE relations SET deleted_at = ? WHERE id = ?",
            (ts, relation_id),
        )
    payload = {"id": relation_id, "deleted_at": ts}
    append_event(root, "relation.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def _local_artifact_path(root: Path, uri: str) -> Path:
    """The file an artifact URI names: `file:` or a plain path (relative paths
    resolve against the workspace root, as the media route does)."""
    if uri.startswith("file:"):
        path = Path(unquote(urlparse(uri).path))
    elif re.match(r"^[A-Za-z][A-Za-z0-9+.\-]+:", uri):
        raise typer.BadParameter("--hash needs a local file, not a remote URI")
    else:
        path = Path(uri).expanduser()
    return path if path.is_absolute() else root / path


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


@artifact_app.command("add", help="Attach an artifact (URI and kind) to a run.")
def artifact_add(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    uri: Annotated[str, typer.Argument(help="Artifact URI or path.")],
    kind: Annotated[str, typer.Option(help="Artifact kind.")] = "file",
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    note: Annotated[str, typer.Option(help="Artifact note.")] = "",
    sha256: Annotated[
        str | None,
        typer.Option("--sha256", help="Record this SHA-256 (64 hex) for the file."),
    ] = None,
    hash_file: Annotated[
        bool,
        typer.Option(
            "--hash",
            help="Stream the local file and record its SHA-256 and size "
            "(the file is not copied).",
        ),
    ] = False,
    meta_json: Annotated[
        str | None,
        typer.Option(
            "--meta-json",
            help="JSON object saved with the artifact (label, camera, t_start...).",
        ),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if sha256 is not None and hash_file:
        raise typer.BadParameter("--sha256 and --hash cannot be combined")
    digest: str | None = None
    size_bytes: int | None = None
    if sha256 is not None:
        if not _SHA256.match(sha256):
            raise typer.BadParameter("--sha256 must be 64 hexadecimal characters")
        digest = sha256.lower()
    if hash_file:
        path = _local_artifact_path(root, uri)
        if not path.is_file():
            raise typer.BadParameter(f"--hash needs an existing local file: {uri}")
        try:
            digest, size_bytes = _hash_file(path)
        except OSError as exc:
            raise typer.BadParameter(f"could not read {uri}: {exc.strerror}") from exc
    metadata: dict[str, object] = {}
    if meta_json is not None:
        try:
            parsed = json.loads(meta_json)
        except json.JSONDecodeError as exc:
            raise typer.BadParameter(f"--meta-json is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise typer.BadParameter("--meta-json must be a JSON object")
        metadata = parsed
    aid = new_id("art")
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            """
            INSERT INTO artifacts(
                id, run_id, kind, uri, note, created_at,
                sha256, size_bytes, metadata_json
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                run_id,
                kind,
                uri,
                note,
                ts,
                digest,
                size_bytes,
                json.dumps(metadata, ensure_ascii=False, sort_keys=True),
            ),
        )
    payload: dict[str, object] = {
        "id": aid,
        "run_id": run_id,
        "kind": kind,
        "uri": uri,
    }
    if digest is not None:
        payload["sha256"] = digest
    if size_bytes is not None:
        payload["size_bytes"] = size_bytes
    if metadata:
        payload["metadata"] = metadata
    append_event(root, "artifact.add", payload, state_dir=state_dir)
    _emit(payload, json_output)


@artifact_app.command("list", help="List a run's artifacts.")
def artifact_list(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM artifacts
                WHERE run_id = ? AND deleted_at IS NULL
                ORDER BY created_at DESC
                """,
                (run_id,),
            )
        ]
    _emit(rows, json_output)


@artifact_app.command("delete", help="Delete an artifact by id.")
def artifact_delete(
    artifact_id: Annotated[str, typer.Argument(help="Artifact id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            "UPDATE artifacts SET deleted_at = ? WHERE id = ?",
            (ts, artifact_id),
        )
    payload = {"id": artifact_id, "deleted_at": ts}
    append_event(root, "artifact.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@collection_app.command("add", help="Create a collection record.")
def sql_collection_add(
    collection_id: Annotated[
        str, typer.Option("--collection-id", help="Stable collection id.")
    ],
    title: Annotated[str, typer.Option("--title", help="Collection title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    summary: Annotated[str, typer.Option(help="Short collection summary.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            """
            INSERT INTO collections(id, title, summary, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?)
            """,
            (collection_id, title, summary, ts, ts),
        )
        doc_links.reresolve_targets(
            conn, target_kind="collection", target_id=collection_id
        )
        row = conn.execute(
            "SELECT * FROM collections WHERE id = ?", (collection_id,)
        ).fetchone()
    data = row_to_dict(row)
    append_event(root, "collection.add", data, state_dir=state_dir)
    _emit(data, json_output)


@collection_app.command("list", help="List collection records.")
def sql_collection_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    include_deleted: Annotated[
        bool, typer.Option(help="Include soft-deleted rows.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    where = "" if include_deleted else "WHERE deleted_at IS NULL"
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                f"SELECT * FROM collections {where} ORDER BY updated_at DESC, id ASC"
            )
        ]
    _emit(rows, json_output)


@collection_app.command("show", help="Show a collection with its topics and docs.")
def sql_collection_show(
    collection_id: Annotated[str, typer.Argument(help="collection id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        data = _collection_data(conn, collection_id)
    _emit(data, json_output)


@collection_app.command("update", help="Update a collection's title or summary.")
def sql_collection_update(
    collection_id: Annotated[str, typer.Argument(help="collection id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    title: Annotated[str | None, typer.Option("--title", help="New title.")] = None,
    summary: Annotated[str | None, typer.Option(help="New summary.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _collection_id_exists(conn, collection_id)
        if title is not None:
            conn.execute(
                "UPDATE collections SET title = ?, updated_at = ? WHERE id = ?",
                (title, ts, collection_id),
            )
        if summary is not None:
            conn.execute(
                "UPDATE collections SET summary = ?, updated_at = ? WHERE id = ?",
                (summary, ts, collection_id),
            )
        row = conn.execute(
            "SELECT * FROM collections WHERE id = ?", (collection_id,)
        ).fetchone()
    data = row_to_dict(row)
    append_event(root, "collection.update", data, state_dir=state_dir)
    _emit(data, json_output)


@collection_app.command("delete", help="Soft-delete a collection.")
def sql_collection_delete(
    collection_id: Annotated[str, typer.Argument(help="collection id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _collection_id_exists(conn, collection_id)
        conn.execute(
            "UPDATE collections SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, collection_id),
        )
        doc_links.reresolve_targets(
            conn, target_kind="collection", target_id=collection_id
        )
    payload = {"id": collection_id, "deleted_at": ts}
    append_event(root, "collection.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@collection_topic_app.command("add", help="Create a topic inside a collection.")
def collection_topic_add(
    collection_id: Annotated[str, typer.Argument(help="collection id.")],
    title: Annotated[str, typer.Option("--title", help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    summary: Annotated[str, typer.Option(help="Short topic summary.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    topic_add(
        title=title,
        workspace=workspace,
        workspace_dir=workspace_dir,
        collection_id=collection_id,
        summary=summary,
        json_output=json_output,
    )


@collection_topic_app.command("list", help="List topics inside a collection.")
def collection_topic_list(
    collection_id: Annotated[str, typer.Argument(help="collection id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    topic_list(
        workspace=workspace,
        workspace_dir=workspace_dir,
        collection_id=collection_id,
        include_deleted=False,
        json_output=json_output,
    )


@benchmark_app.command("add", help="Create a benchmark (task x algorithm matrix).")
def benchmark_add(
    benchmark_id: Annotated[
        str, typer.Option("--benchmark-id", help="Stable benchmark id.")
    ],
    title: Annotated[str, typer.Option("--title", help="Benchmark title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    summary: Annotated[str, typer.Option(help="Short benchmark summary.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            """
            INSERT INTO benchmarks(id, title, summary, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?)
            """,
            (benchmark_id, title, summary, ts, ts),
        )
        doc_links.reresolve_targets(
            conn, target_kind="benchmark", target_id=benchmark_id
        )
        row = conn.execute(
            "SELECT * FROM benchmarks WHERE id = ?", (benchmark_id,)
        ).fetchone()
    data = row_to_dict(row)
    append_event(root, "benchmark.add", data, state_dir=state_dir)
    _emit(data, json_output)


@benchmark_app.command("list", help="List benchmarks.")
def benchmark_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    include_deleted: Annotated[
        bool, typer.Option(help="Include soft-deleted rows.")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    where = "" if include_deleted else "WHERE deleted_at IS NULL"
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                f"SELECT * FROM benchmarks {where} ORDER BY updated_at DESC, id ASC"
            )
        ]
    _emit(rows, json_output)


@benchmark_app.command("show", help="Show a benchmark with tasks, algos and cells.")
def benchmark_show(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        data = _benchmark_data(conn, benchmark_id)
    _emit(data, json_output)


@benchmark_app.command("update", help="Update a benchmark's title or summary.")
def benchmark_update(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    title: Annotated[str | None, typer.Option("--title", help="New title.")] = None,
    summary: Annotated[str | None, typer.Option(help="New summary.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        if title is not None:
            conn.execute(
                "UPDATE benchmarks SET title = ?, updated_at = ? WHERE id = ?",
                (title, ts, benchmark_id),
            )
        if summary is not None:
            conn.execute(
                "UPDATE benchmarks SET summary = ?, updated_at = ? WHERE id = ?",
                (summary, ts, benchmark_id),
            )
        row = conn.execute(
            "SELECT * FROM benchmarks WHERE id = ?", (benchmark_id,)
        ).fetchone()
    data = row_to_dict(row)
    append_event(root, "benchmark.update", data, state_dir=state_dir)
    _emit(data, json_output)


@benchmark_app.command("delete", help="Soft-delete a benchmark.")
def benchmark_delete(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        conn.execute(
            "UPDATE benchmarks SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, benchmark_id),
        )
        doc_links.reresolve_targets(
            conn, target_kind="benchmark", target_id=benchmark_id
        )
        conn.execute(
            """
            UPDATE benchmark_tasks SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, benchmark_id),
        )
        conn.execute(
            """
            UPDATE benchmark_algos SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, benchmark_id),
        )
        conn.execute(
            """
            UPDATE benchmark_cells SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, benchmark_id),
        )
    payload = {"id": benchmark_id, "deleted_at": ts}
    append_event(root, "benchmark.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@benchmark_task_app.command("add", help="Add a task row to a benchmark.")
def benchmark_task_add(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    title: Annotated[str, typer.Option("--title", help="Task title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    task_id = new_id("benchtask")
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        position = _next_benchmark_task_position(conn, benchmark_id)
        conn.execute(
            """
            INSERT INTO benchmark_tasks(
                id, benchmark_id, title, position, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (task_id, benchmark_id, title, position, ts, ts),
        )
    payload = {
        "id": task_id,
        "benchmark_id": benchmark_id,
        "title": title,
        "position": position,
    }
    append_event(root, "benchmark_task.add", payload, state_dir=state_dir)
    _emit(payload, json_output)


@benchmark_task_app.command("list", help="List a benchmark's tasks.")
def benchmark_task_list(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM benchmark_tasks
                WHERE benchmark_id = ? AND deleted_at IS NULL
                ORDER BY position ASC, created_at ASC
                """,
                (benchmark_id,),
            )
        ]
    _emit(rows, json_output)


@benchmark_task_app.command(
    "delete", help="Soft-delete a benchmark task and its cells."
)
def benchmark_task_delete(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    title: Annotated[
        str | None,
        typer.Option(
            "--title", help="Task title (exactly one of --title/--task-id)."
        ),
    ] = None,
    task_id: Annotated[
        str | None,
        typer.Option(
            "--task-id", help="Task id (exactly one of --title/--task-id)."
        ),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        tid = _resolve_benchmark_task_id(conn, benchmark_id, title, task_id)
        conn.execute(
            "UPDATE benchmark_tasks SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, tid),
        )
        conn.execute(
            """
            UPDATE benchmark_cells SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND task_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, benchmark_id, tid),
        )
    payload = {"id": tid, "benchmark_id": benchmark_id, "deleted_at": ts}
    append_event(root, "benchmark_task.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@benchmark_algo_app.command("add", help="Add an algorithm column to a benchmark.")
def benchmark_algo_add(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    title: Annotated[str, typer.Option("--title", help="Algo title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    algo_id = new_id("benchalgo")
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        position = _next_benchmark_algo_position(conn, benchmark_id)
        conn.execute(
            """
            INSERT INTO benchmark_algos(
                id, benchmark_id, title, position, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (algo_id, benchmark_id, title, position, ts, ts),
        )
    payload = {
        "id": algo_id,
        "benchmark_id": benchmark_id,
        "title": title,
        "position": position,
    }
    append_event(root, "benchmark_algo.add", payload, state_dir=state_dir)
    _emit(payload, json_output)


@benchmark_algo_app.command("list", help="List a benchmark's algorithms.")
def benchmark_algo_list(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM benchmark_algos
                WHERE benchmark_id = ? AND deleted_at IS NULL
                ORDER BY position ASC, created_at ASC
                """,
                (benchmark_id,),
            )
        ]
    _emit(rows, json_output)


@benchmark_algo_app.command(
    "delete", help="Soft-delete a benchmark algorithm and its cells."
)
def benchmark_algo_delete(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    title: Annotated[
        str | None,
        typer.Option(
            "--title", help="Algo title (exactly one of --title/--algo-id)."
        ),
    ] = None,
    algo_id: Annotated[
        str | None,
        typer.Option(
            "--algo-id", help="Algo id (exactly one of --title/--algo-id)."
        ),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        aid = _resolve_benchmark_algo_id(conn, benchmark_id, title, algo_id)
        conn.execute(
            "UPDATE benchmark_algos SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, aid),
        )
        conn.execute(
            """
            UPDATE benchmark_cells SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND algo_id = ? AND deleted_at IS NULL
            """,
            (ts, ts, benchmark_id, aid),
        )
    payload = {"id": aid, "benchmark_id": benchmark_id, "deleted_at": ts}
    append_event(root, "benchmark_algo.delete", payload, state_dir=state_dir)
    _emit(payload, json_output)


@benchmark_app.command(
    "link",
    help="Link a finished/failed run into a benchmark cell (upserts).",
)
def benchmark_link(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    task: Annotated[str | None, typer.Option("--task", help="Task title.")] = None,
    task_id: Annotated[
        str | None,
        typer.Option("--task-id", help="Task id (exactly one of --task/--task-id)."),
    ] = None,
    algo: Annotated[str | None, typer.Option("--algo", help="Algo title.")] = None,
    algo_id: Annotated[
        str | None,
        typer.Option("--algo-id", help="Algo id (exactly one of --algo/--algo-id)."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    data = _insert_benchmark_cell(
        root,
        state_dir=state_dir,
        benchmark_id=benchmark_id,
        run_id=run_id,
        task=task,
        task_id=task_id,
        algo=algo,
        algo_id=algo_id,
    )
    _emit(data, json_output)


@benchmark_app.command("unlink", help="Clear one benchmark cell.")
def benchmark_unlink(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    task: Annotated[str | None, typer.Option("--task", help="Task title.")] = None,
    task_id: Annotated[
        str | None,
        typer.Option("--task-id", help="Task id (exactly one of --task/--task-id)."),
    ] = None,
    algo: Annotated[str | None, typer.Option("--algo", help="Algo title.")] = None,
    algo_id: Annotated[
        str | None,
        typer.Option("--algo-id", help="Algo id (exactly one of --algo/--algo-id)."),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        tid = _resolve_benchmark_task_id(conn, benchmark_id, task, task_id)
        aid = _resolve_benchmark_algo_id(conn, benchmark_id, algo, algo_id)
        conn.execute(
            """
            UPDATE benchmark_cells SET deleted_at = ?, updated_at = ?
            WHERE benchmark_id = ? AND task_id = ? AND algo_id = ?
            """,
            (ts, ts, benchmark_id, tid, aid),
        )
        data = _benchmark_data(conn, benchmark_id)
    append_event(
        root,
        "benchmark.unlink",
        {"benchmark_id": benchmark_id, "task_id": tid, "algo_id": aid},
        state_dir=state_dir,
    )
    _emit(data, json_output)


@benchmark_app.command("matrix", help="Print a benchmark as a task x algorithm matrix.")
def benchmark_matrix_command(
    benchmark_id: Annotated[str, typer.Argument(help="Benchmark id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        data = _benchmark_data(conn, benchmark_id)
    if json_output:
        _emit(data, True)
    else:
        _emit(_format_benchmark_matrix(data), False)


@markdown_table_app.command(
    "add", help="Add a run entry to a Markdown collection table."
)
def collection_add(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    _preflight_collection_section_target(root, collection_path)
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_run(conn, run_id)
        position = _next_collection_position(conn, collection_path, section)
        entry_id = new_id("collection")
        conn.execute(
            """
            INSERT INTO collection_entries(
                id, collection_path, section, run_id, position,
                created_at, updated_at, deleted_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, NULL)
            ON CONFLICT(collection_path, section, run_id) DO UPDATE SET
                position = excluded.position,
                updated_at = excluded.updated_at,
                deleted_at = NULL
            """,
            (entry_id, collection_path, section, run_id, position, ts, ts),
        )
        _normalize_collection_positions(conn, collection_path, section, ts)
    sync_result = _sync_collection_section_or_error(
        root, state_dir, collection_path, section
    )
    payload = {
        "collection_path": collection_path,
        "section": section,
        "run_id": run_id,
        "position": position,
    }
    append_event(root, "markdown.table.add", payload, state_dir=state_dir)
    _emit({**payload, "sync": sync_result}, json_output)


@markdown_table_app.command(
    "remove", help="Remove a run entry from a Markdown collection table."
)
def collection_remove(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    _preflight_collection_section_target(root, collection_path)
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        conn.execute(
            """
            UPDATE collection_entries
            SET deleted_at = ?, updated_at = ?
            WHERE collection_path = ? AND section = ? AND run_id = ?
            """,
            (ts, ts, collection_path, section, run_id),
        )
        _normalize_collection_positions(conn, collection_path, section, ts)
    sync_result = _sync_collection_section_or_error(
        root, state_dir, collection_path, section
    )
    payload = {"collection_path": collection_path, "section": section, "run_id": run_id}
    append_event(root, "markdown.table.remove", payload, state_dir=state_dir)
    _emit({**payload, "sync": sync_result}, json_output)


@markdown_table_app.command(
    "update", help="Move a run entry within a Markdown collection table."
)
def collection_update(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    position: Annotated[int, typer.Option(help="New table position.")] = 1,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    _preflight_collection_section_target(root, collection_path)
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _move_collection_entry(conn, collection_path, section, run_id, position, ts)
    sync_result = _sync_collection_section_or_error(
        root, state_dir, collection_path, section
    )
    payload = {
        "collection_path": collection_path,
        "section": section,
        "run_id": run_id,
        "position": position,
    }
    append_event(root, "markdown.table.update", payload, state_dir=state_dir)
    _emit({**payload, "sync": sync_result}, json_output)


@markdown_table_app.command(
    "list", help="List entries of a Markdown collection table."
)
def collection_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[
        str | None, typer.Option(help="Collection level-two heading.")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path:
        raise typer.BadParameter("--collection-path is required")
    params: list[object] = [collection_path]
    section_clause = ""
    if section is not None:
        section_clause = "AND collection_entries.section = ?"
        params.append(section)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                f"""
                SELECT
                    collection_entries.*,
                    runs.purpose,
                    runs.relation,
                    runs.result,
                    runs.status
                FROM collection_entries
                JOIN runs ON runs.id = collection_entries.run_id
                WHERE
                    collection_entries.collection_path = ?
                    {section_clause}
                    AND collection_entries.deleted_at IS NULL
                    AND runs.deleted_at IS NULL
                ORDER BY
                    collection_entries.section ASC,
                    collection_entries.position ASC,
                    collection_entries.created_at ASC
                """,
                params,
            )
        ]
    _emit(rows, json_output)


@markdown_table_app.command(
    "sections", help="List registered Markdown collection tables."
)
def collection_sections(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path:
        raise typer.BadParameter("--collection-path is required")
    _emit(
        _registered_collection_sections(
            root, state_dir, collection_path=collection_path
        ),
        json_output,
    )


@markdown_table_app.command(
    "add-topic", help="Add a topic entry to a Markdown collection table."
)
def collection_add_topic(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    topic: Annotated[
        str | None,
        typer.Option(
            "--topic",
            help="Topic title. Mutually exclusive with --topic-id.",
        ),
    ] = None,
    topic_id: Annotated[
        str | None,
        typer.Option("--topic-id", help="Topic id. Mutually exclusive with --topic."),
    ] = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    _preflight_collection_section_target(root, collection_path)
    ts = now_iso()
    added: list[str] = []
    skipped: list[str] = []
    with transaction(root, state_dir=state_dir) as conn:
        resolved_topic_id = _resolve_topic_id(conn, topic, topic_id)
        active_entries = {
            str(row["run_id"])
            for row in _active_collection_entries(conn, collection_path, section)
        }
        position = _next_collection_position(conn, collection_path, section)
        rows = conn.execute(
            """
            SELECT id FROM runs
            WHERE topic_id = ? AND deleted_at IS NULL
            ORDER BY started_at ASC, id ASC
            """,
            (resolved_topic_id,),
        ).fetchall()
        for row in rows:
            run_id = str(row["id"])
            if run_id in active_entries:
                skipped.append(run_id)
                continue
            conn.execute(
                """
                INSERT INTO collection_entries(
                    id, collection_path, section, run_id, position,
                    created_at, updated_at, deleted_at
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(collection_path, section, run_id) DO UPDATE SET
                    position = excluded.position,
                    updated_at = excluded.updated_at,
                    deleted_at = NULL
                """,
                (
                    new_id("collection"),
                    collection_path,
                    section,
                    run_id,
                    position,
                    ts,
                    ts,
                ),
            )
            added.append(run_id)
            position += 1
        _normalize_collection_positions(conn, collection_path, section, ts)
    sync_result = _sync_collection_section_or_error(
        root, state_dir, collection_path, section
    )
    payload = {
        "collection_path": collection_path,
        "section": section,
        "topic": topic,
        "topic_id": topic_id,
        "added": added,
        "skipped": skipped,
    }
    append_event(root, "markdown.table.add_topic", payload, state_dir=state_dir)
    _emit({**payload, "sync": sync_result}, json_output)


@markdown_table_app.command(
    "diff", help="Show pending changes to a Markdown collection table."
)
def collection_diff(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    try:
        result = diff_collection_section(root, state_dir, collection_path, section)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if json_output:
        _emit(result, True)
    else:
        _emit(_format_collection_diff(result), False)


@markdown_table_app.command(
    "sync", help="Write a Markdown collection table from SQLite."
)
def collection_sync(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_path: Annotated[
        str, typer.Option(help="Curated collection path relative to root.")
    ] = "",
    section: Annotated[str, typer.Option(help="Collection level-two heading.")] = "",
    allow_empty: Annotated[
        bool,
        typer.Option(
            "--allow-empty",
            help="Allow creating or syncing a section with no registered rows.",
        ),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    if not collection_path or not section:
        raise typer.BadParameter("--collection-path and --section are required")
    _preflight_collection_section_target(root, collection_path)
    if not allow_empty and not _collection_section_seen(
        root, state_dir, collection_path, section
    ):
        raise typer.BadParameter(
            "no registered collection entries for section. "
            "Use `expnote markdown table sections`, "
            "`expnote markdown table add`, or "
            "`expnote markdown table add-topic`; pass --allow-empty "
            "to create an empty section."
        )
    result = _sync_collection_section_or_error(
        root, state_dir, collection_path, section
    )
    _emit(result, json_output)


@sync_app.command(
    "markdown",
    help="Legacy: sync Markdown projections "
    "(--pull-docs errors; see `expnote guide agent`).",
)
def sync_markdown_command(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    pull_analysis: Annotated[
        bool, typer.Option("--pull-analysis", help="Import run note Analysis first.")
    ] = False,
    pull_docs: Annotated[
        bool,
        typer.Option(
            "--pull-docs",
            help="Deprecated; document body imports are disabled.",
        ),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite changed Analysis or document body."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    _reject_pull_docs(pull_docs)
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    try:
        result = sync_markdown(
            root,
            state_dir=state_dir,
            pull_analysis=pull_analysis,
            pull_docs=pull_docs,
            force=force,
        )
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    registered = _registered_collection_sections(root, state_dir)
    result["curated_collection_sections"] = {
        "registered": len(registered),
        "synced": 0,
        "hint": (
            "sync markdown does not update curated collection tables; "
            "use expnote sync all"
            if registered
            else ""
        ),
    }
    _emit(result, json_output)


@sync_app.command(
    "all",
    help=(
        "Legacy: sync projections and registered collection sections "
        "(--pull-docs errors)."
    ),
)
def sync_all_command(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    pull_analysis: Annotated[
        bool, typer.Option("--pull-analysis", help="Import run note Analysis first.")
    ] = False,
    pull_docs: Annotated[
        bool,
        typer.Option(
            "--pull-docs",
            help="Deprecated; document body imports are disabled.",
        ),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite changed Analysis or document body."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    _reject_pull_docs(pull_docs)
    ctx = _workspace_context(workspace, workspace_dir, require_obsidian=True)
    root = ctx.root
    state_dir = ctx.workspace_dir
    try:
        result = sync_markdown(
            root,
            state_dir=state_dir,
            pull_analysis=pull_analysis,
            pull_docs=pull_docs,
            force=force,
        )
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    sections = _registered_collection_sections(root, state_dir)
    synced = [
        _sync_collection_section_or_error(
            root, state_dir, str(item["collection_path"]), str(item["section"])
        )
        for item in sections
    ]
    result["curated_collection_sections"] = {
        "registered": len(sections),
        "synced": len(synced),
        "sections": synced,
    }
    _emit(result, json_output)


@sync_app.command(
    "wandb-status",
    help="Preview W&B status mismatches (exit 0); --apply writes suggestions.",
)
def sync_wandb_status_command(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Write suggested status changes to SQLite."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        candidates = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM runs
                WHERE deleted_at IS NULL AND metadata_json LIKE '%"wandb_url"%'
                """
            )
        ]
    mismatched = []
    skipped = []
    errors = []
    for run in candidates:
        wandb_url = run["metadata"].get("wandb_url")
        if not wandb_url:
            skipped.append({"run_id": run["id"], "reason": "no wandb_url"})
            continue
        try:
            state = fetch_wandb_run_state(wandb_url)
        except WandbLiveError as exc:
            errors.append({"run_id": run["id"], "reason": exc.message})
            continue
        suggested = map_wandb_state_to_status(state)
        if suggested != run["status"]:
            mismatched.append(
                {
                    "run_id": run["id"],
                    "local_status": run["status"],
                    "wandb_status": state,
                    "suggested_status": suggested,
                }
            )
    updated = []
    if apply and mismatched:
        ts = now_iso()
        with transaction(root, state_dir=state_dir) as conn:
            for item in mismatched:
                conn.execute(
                    "UPDATE runs SET status = ?, updated_at = ? WHERE id = ?",
                    (item["suggested_status"], ts, item["run_id"]),
                )
                append_event(
                    root,
                    "run.update",
                    {"id": item["run_id"], "status": item["suggested_status"]},
                    state_dir=state_dir,
                )
                updated.append(item["run_id"])
    result = {
        "mismatched": mismatched,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }
    _emit(result, json_output)


def _sync_collection_section_or_error(
    root: Path,
    state_dir: Path | None,
    collection_path: str,
    section: str,
) -> dict[str, Any]:
    try:
        return sync_collection_section(root, state_dir, collection_path, section)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _preflight_collection_section_target(root: Path, collection_path: str) -> None:
    try:
        preflight_collection_target(root, collection_path)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _reject_pull_docs(pull_docs: bool) -> None:
    if pull_docs:
        raise typer.BadParameter(
            "Document body imports are no longer supported. "
            "Use doc update --body-file to update SQLite, "
            "or pass --force to overwrite the Markdown projection."
        )


@markdown_app.command(
    "sync",
    help="Legacy alias of the projection sync (--pull-docs errors).",
)
def markdown_sync_command(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    pull_analysis: Annotated[
        bool, typer.Option("--pull-analysis", help="Import run note Analysis first.")
    ] = False,
    pull_docs: Annotated[
        bool,
        typer.Option(
            "--pull-docs",
            help="Deprecated; document body imports are disabled.",
        ),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite changed Analysis or document body."),
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    _reject_pull_docs(pull_docs)
    sync_markdown_command(
        workspace=workspace,
        workspace_dir=workspace_dir,
        pull_analysis=pull_analysis,
        pull_docs=pull_docs,
        force=force,
        json_output=json_output,
    )


@app.command(rich_help_panel="Setup and maintenance")
def validate(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    stale_running_days: Annotated[
        int,
        typer.Option(
            "--stale-running-days",
            help="Report running runs older than N days with empty result; 0 disables.",
        ),
    ] = 2,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Check a run-registry workspace: counts, stale running runs, missing metadata.

    Read-only. Research notes are checked with `expnote check`.
    """
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    with readonly_transaction(root, state_dir=state_dir) as conn:
        counts = {
            "topics": _count_active(conn, "topics"),
            "runs": _count_active(conn, "runs"),
            "artifacts": _count_active(conn, "artifacts"),
            "benchmarks": _count_active(conn, "benchmarks"),
        }
        stale_running_runs = (
            _stale_running_runs(conn, stale_running_days)
            if stale_running_days > 0
            else []
        )
        missing_required_metadata = _runs_missing_required_metadata(conn)
        template_report = _template_report(conn, state_dir)
    conflicts = (
        projection_conflicts(root, state_dir=state_dir)
        if ctx.obsidian_root is not None and ctx.projection_refusal is None
        else []
    )
    ok = not conflicts and not stale_running_runs and not missing_required_metadata
    result = {
        "ok": ok,
        "counts": counts,
        "projection_conflicts": conflicts,
        "stale_running_runs": stale_running_runs,
        "missing_required_metadata": missing_required_metadata,
    }
    if template_report:
        result["templates"] = template_report
    if ctx.projection_refusal is not None:
        result["projection_disabled"] = ctx.projection_refusal
    _emit(result, json_output)


def _template_report(
    conn: sqlite3.Connection, workspace_dir: Path | None
) -> list[dict[str, object]]:
    """Template field problems per non-default topic; empty (and so omitted from
    `validate`) while every topic uses the default template."""
    from expnote.run_templates import (
        DEFAULT_TEMPLATE_ID,
        load_catalog,
        topic_template,
        validate_metadata,
    )

    try:
        topics = conn.execute(
            """
            SELECT id, template FROM topics
            WHERE deleted_at IS NULL AND template IS NOT NULL AND template != ''
                AND template != ?
            ORDER BY id
            """,
            (DEFAULT_TEMPLATE_ID,),
        ).fetchall()
    except sqlite3.OperationalError:  # a workspace from before the column
        return []
    if not topics:
        return []
    catalog = load_catalog(workspace_dir)
    report: list[dict[str, object]] = []
    for topic in topics:
        shown = topic_template(topic["template"], catalog)
        runs = []
        for run in conn.execute(
            """
            SELECT id, metadata_json FROM runs
            WHERE topic_id = ? AND deleted_at IS NULL ORDER BY id
            """,
            (topic["id"],),
        ):
            problems = validate_metadata(
                shown.resolved, json.loads(run["metadata_json"] or "{}")
            )
            if problems:
                runs.append({"run_id": run["id"], "problems": problems})
        report.append(
            {
                "topic_id": topic["id"],
                "template": topic["template"],
                "error": shown.error,
                "runs": runs,
            }
        )
    return report


@theme_app.command("reset")
def theme_reset(
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Reset the Web UI theme to the default `cockpit` look.

    Clears saved color/font tokens, switches custom CSS off and empties it. The
    escape hatch when a theme makes Settings unusable (the page also opens in safe
    mode with `?safe_theme=1`). Writes `theme-config.json` and `custom.css` in the
    config home and one audit line to its `events.jsonl`.
    """
    from expnote.research import themes
    from expnote.research.errors import ResearchError

    try:
        result = themes.reset_theme()
    except ResearchError as error:
        typer.echo(error.message, err=True)
        raise typer.Exit(error.exit_code) from error
    if json_output:
        _emit(result, True)
    else:
        typer.echo("Theme reset to cockpit; custom CSS is off.")


@app.command(rich_help_panel="Setup and maintenance")
def web(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    host: Annotated[
        str | None,
        typer.Option(
            help="Server host (default: 127.0.0.1, or the remembered one with "
            "--restart)."
        ),
    ] = None,
    port: Annotated[int, typer.Option(help="Server port.")] = 8765,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the web UI in a browser.")
    ] = True,
    detach: Annotated[
        bool,
        typer.Option(
            "--detach",
            help="Start the web UI in the background and return immediately.",
        ),
    ] = False,
    restart: Annotated[
        bool,
        typer.Option(
            "--restart",
            help="Stop the expnote web server on --port (if any) and start a new "
            "background one, reusing the arguments of the last detached start "
            "on that port.",
        ),
    ] = False,
    no_research: Annotated[
        bool,
        typer.Option(
            "--no-research",
            help="Do not serve the research GUI (/research/) even if projects exist.",
        ),
    ] = False,
    sample: Annotated[
        bool,
        typer.Option(
            "--demo",
            help="Serve the built-in sample project (writes it first if missing).",
        ),
    ] = False,
) -> None:
    """Start the expnote web UI."""
    import uvicorn

    from expnote.research.web_routes import create_research_app, research_available
    from expnote.web import create_app

    if sample and (workspace is not None or workspace_dir is not None):
        raise typer.BadParameter(
            "--demo cannot be combined with --workspace or --workspace-dir"
        )
    if sample and restart:
        raise typer.BadParameter("--demo cannot be combined with --restart")
    if sample:
        from expnote.research.demo import materialize_or_exit, metadata

        initialized = materialize_or_exit()
        workspace = metadata()["workspace"]
        typer.echo(f"expnote demo: {initialized['root']}")

    if restart:
        # A restart reuses the arguments of the last detached start on this
        # port; anything given here wins.
        detach = True
        open_browser = False
        remembered = _web_server_record(port)
        if host is None:
            host = remembered.get("host") or "127.0.0.1"
        if workspace is None and workspace_dir is None:
            workspace = remembered.get("workspace")
            if workspace is None:
                remembered_dir = remembered.get("workspace_dir")
                if remembered_dir:
                    workspace_dir = Path(remembered_dir)
        if remembered.get("no_research"):
            no_research = True
    if host is None:
        host = "127.0.0.1"

    # With no active workspace the server can still serve registered research projects.
    research_only = False
    try:
        ctx = _workspace_context(workspace, workspace_dir)
    except typer.BadParameter:
        explicit = workspace is not None or workspace_dir is not None
        if explicit or no_research or not research_available():
            raise
        research_only = True
    url_host = "localhost" if host in {"127.0.0.1", "0.0.0.0"} else host
    url = f"http://{url_host}:{port}" + ("/research/" if research_only else "")
    if detach and os.environ.get("EXPNOTE_WEB_DETACHED_CHILD") != "1":
        # The detached child's bind error goes to /dev/null: refuse a busy
        # port here, or "started" would be printed for a server that exits.
        if _port_in_use(host, port):
            if restart:
                stopped = _stop_web_server(host=host, port=port)
                typer.echo(f"expnote web: stopped pid {stopped} on port {port}")
            else:
                typer.echo(
                    f"expnote web: port {port} is already in use (an earlier "
                    "`expnote web` may still be running); nothing was started.\n"
                    f"Restart it with: expnote web --restart --port {port}\n"
                    "If a non-expnote process holds the port, stop that one "
                    f"instead (find it with: ss -ltnp 'sport = :{port}').",
                    err=True,
                )
                raise typer.Exit(1)
        recorded_dir = workspace_dir
        if recorded_dir is None and workspace is None and not research_only:
            recorded_dir = ctx.workspace_dir
        pid = _spawn_detached_web(
            workspace=workspace,
            workspace_dir=None if research_only else ctx.workspace_dir,
            host=host,
            port=port,
            open_browser=open_browser,
            no_research=no_research,
        )
        _remember_web_server(
            pid=pid,
            host=host,
            port=port,
            workspace=workspace,
            workspace_dir=recorded_dir,
            no_research=no_research,
        )
        typer.echo(f"expnote web started in background: {url} (pid {pid})")
        return

    if research_only:
        app_obj = create_research_app()
    else:
        app_obj = create_app(
            ctx.root,
            state_dir=ctx.workspace_dir,
            research=not no_research,
            workspace_name=ctx.name,
        )
    typer.echo(f"expnote web: {url}")
    if open_browser and os.environ.get("EXPNOTE_NO_BROWSER") != "1":
        webbrowser.open(url)
    # A shared lock for as long as the server runs: `expnote backup pull` probes
    # it (LOCK_EX | LOCK_NB) and refuses while any foreground server holds it.
    web_lock = _hold_web_lock()
    from expnote.research import backup_auto

    schedule = backup_auto.start_schedule()
    try:
        uvicorn.run(app_obj, host=host, port=port, log_level="info")
    finally:
        schedule.set()
        web_lock.close()


def _hold_web_lock() -> Any:
    """Take a shared flock on `<data home>/.expnote-web.lock` (several servers
    can hold it together); closing the handle releases it."""
    import fcntl

    path = data_home() / ".expnote-web.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")  # noqa: SIM115 - held until the server exits
    fcntl.flock(handle, fcntl.LOCK_SH)
    return handle


def _web_servers_path() -> Path:
    return data_home() / "web-servers.json"


def _read_web_servers() -> dict[str, Any]:
    try:
        raw = json.loads(_web_servers_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _web_server_record(port: int) -> dict[str, Any]:
    record = _read_web_servers().get(str(port))
    return record if isinstance(record, dict) else {}


def _remember_web_server(
    *,
    pid: int,
    host: str,
    port: int,
    workspace: str | None,
    workspace_dir: Path | None,
    no_research: bool,
) -> None:
    """Record a detached start so `--restart` can reuse its arguments."""
    path = _web_servers_path()
    records = _read_web_servers()
    records[str(port)] = {
        "pid": int(pid),
        "host": host,
        "port": port,
        "workspace": workspace,
        "workspace_dir": None if workspace_dir is None else str(workspace_dir),
        "no_research": bool(no_research),
        "started_at": datetime.now(UTC).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(records, indent=2, sort_keys=True) + "\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _process_args(pid: int) -> list[str] | None:
    """The argv of pid (/proc on Linux, `ps` elsewhere); None if unreadable."""
    if sys.platform.startswith("linux"):
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            return None
        return [arg.decode("utf-8", "replace") for arg in raw.split(b"\0") if arg]
    try:
        out = subprocess.run(
            ["ps", "-o", "args=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
    except OSError:
        return None
    return shlex.split(out) if out else None


def _is_expnote_web_server(pid: int) -> bool:
    args = _process_args(pid)
    if not args:
        return False
    return any("expnote" in arg for arg in args) and "web" in args


def _listening_pid(port: int) -> int | None:
    """The pid that LISTENs on port, from /proc (Linux only)."""
    if not sys.platform.startswith("linux"):
        return None
    inodes: set[str] = set()
    for name in ("tcp", "tcp6"):
        try:
            lines = Path(f"/proc/net/{name}").read_text(
                encoding="ascii", errors="replace"
            ).splitlines()
        except OSError:
            continue
        for line in lines[1:]:
            fields = line.split()
            if len(fields) < 10 or fields[3] != "0A":
                continue
            try:
                local_port = int(fields[1].rsplit(":", 1)[1], 16)
            except (IndexError, ValueError):
                continue
            if local_port == port:
                inodes.add(fields[9])
    if not inodes:
        return None
    candidates: list[int] = []
    try:
        proc_entries = list(Path("/proc").iterdir())
    except OSError:
        return None
    for entry in proc_entries:
        if not entry.name.isdigit():
            continue
        try:
            fds = list((entry / "fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("socket:[") and target[8:-1] in inodes:
                pid = int(entry.name)
                if pid not in candidates:
                    candidates.append(pid)
                break
    for pid in candidates:
        if _is_expnote_web_server(pid):
            return pid
    return candidates[0] if candidates else None


def _terminate_process(pid: int) -> None:
    os.kill(pid, signal.SIGTERM)


def _stop_web_server(*, host: str, port: int) -> int:
    """Stop the expnote web server on port and return the pid that was stopped."""
    # The port's owner when the system shows it (Linux); otherwise the recorded
    # pid, only while it is still an expnote web server (a pid can be reused).
    pid = _listening_pid(port)
    if pid is None:
        recorded = _web_server_record(port).get("pid")
        if (
            isinstance(recorded, int)
            and _pid_alive(recorded)
            and _is_expnote_web_server(recorded)
        ):
            pid = recorded
    manual_hint = f"ss -ltnp 'sport = :{port}'"
    if pid is None:
        typer.echo(
            f"expnote web: cannot find the process listening on port {port}; "
            "nothing was stopped or started.\n"
            f"Find it with: {manual_hint}",
            err=True,
        )
        raise typer.Exit(1)
    if not _is_expnote_web_server(pid):
        typer.echo(
            f"expnote web: pid {pid} on port {port} is not an expnote web "
            "server; nothing was stopped or started.\n"
            f"Stop it yourself if it is stale: {manual_hint}",
            err=True,
        )
        raise typer.Exit(1)
    try:
        _terminate_process(pid)
    except OSError as exc:
        typer.echo(
            f"expnote web: could not stop pid {pid} on port {port} ({exc}); "
            "nothing was started.",
            err=True,
        )
        raise typer.Exit(1) from exc
    for _ in range(50):
        if not _port_in_use(host, port):
            return pid
        time.sleep(0.2)
    typer.echo(
        f"expnote web: pid {pid} was sent SIGTERM but port {port} is still in "
        "use; nothing new was started.",
        err=True,
    )
    raise typer.Exit(1)


def _port_in_use(host: str, port: int) -> bool:
    """True when (host, port) cannot be bound, as uvicorn would bind it.
    An unresolvable host is left for the server itself to report."""
    try:
        family, kind, _, _, address = socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )[0]
    except OSError:
        return False
    with socket.socket(family, kind) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(address)
        except OSError:
            return True
    return False


def _spawn_detached_web(
    *,
    workspace: str | None,
    workspace_dir: Path | None,
    host: str,
    port: int,
    open_browser: bool,
    no_research: bool = False,
) -> int:
    cmd = [
        sys.executable,
        "-m",
        "expnote.cli",
        "web",
        "--host",
        host,
        "--port",
        str(port),
    ]
    if workspace_dir is not None:
        cmd.extend(["--workspace-dir", str(workspace_dir)])
    if workspace is not None:
        cmd.extend(["--workspace", workspace])
    if no_research:
        cmd.append("--no-research")
    cmd.append("--open" if open_browser else "--no-open")
    env = dict(os.environ)
    env["EXPNOTE_WEB_DETACHED_CHILD"] = "1"
    process = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    return int(process.pid)


@import_app.command(
    "rlgarden",
    help="Create a run from an rl-garden resolved config (schema_version 3).",
)
def import_rlgarden(
    config_path: Annotated[
        Path, typer.Argument(help="rl-garden resolved config.json.")
    ],
    topic: Annotated[str, typer.Option(help="Topic title.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    collection_id: Annotated[
        str | None, typer.Option("--collection-id", help="Parent collection id.")
    ] = None,
    status: Annotated[str, typer.Option(help="Initial status.")] = "running",
    purpose: Annotated[str | None, typer.Option(help="Override purpose.")] = None,
    relation: Annotated[str, typer.Option(help="Relation summary.")] = "",
    result: Annotated[str, typer.Option(help=_RESULT_HELP)] = "",
    analysis: Annotated[str, typer.Option(help="Initial analysis.")] = "",
    run_id: Annotated[
        str | None,
        typer.Option("--run-id", help="Override the run id (e.g. the wandb run id)."),
    ] = None,
    wandb_url: Annotated[
        str | None,
        typer.Option(
            "--wandb-url", help="wandb run URL; stored as metadata.wandb_url."
        ),
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    ctx = _workspace_context(workspace, workspace_dir)
    root = ctx.root
    state_dir = ctx.workspace_dir
    try:
        fields = run_fields_from_config(load_config(config_path))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if wandb_url is not None:
        fields["metadata"]["wandb_url"] = wandb_url
    data = _insert_run(
        root,
        state_dir=state_dir,
        run_id=run_id if run_id is not None else fields["run_id"],
        topic=topic,
        collection_id=collection_id,
        purpose=purpose if purpose is not None else fields["purpose"],
        relation=relation,
        result=result,
        analysis=analysis,
        status=status,
        metadata=fields["metadata"],
    )
    append_event(
        root,
        "import.rlgarden",
        {"config_path": str(config_path), "run": data},
        state_dir=state_dir,
    )
    warnings = _run_creation_warnings(
        root,
        state_dir=state_dir,
        run_data=data,
        manual_metadata_count=0,
        imported=True,
    )
    _emit_with_warnings(data, warnings, json_output)


_RUN_QUERY_FIELDS = {
    "id": "runs.id",
    "purpose": "runs.purpose",
    "relation": "runs.relation",
    "result": "runs.result",
    "analysis": "runs.analysis",
    "status": "runs.status",
    "started_at": "runs.started_at",
    "updated_at": "runs.updated_at",
    "topic": "topics.title",
    "topic_title": "topics.title",
    "collection_id": "topics.collection_id",
    "collection_title": "collections.title",
}
_RUN_QUERY_OPERATORS = {"=", "!=", "<", "<=", ">", ">="}
_RUN_WHERE_RE = re.compile(
    r"""
    \s*
    (?P<field>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_.-]*)?)
    \s*
    (?P<op>!=|<=|>=|=|<|>)
    \s*
    (?P<value>'(?:''|[^'])*'|-?[0-9]+(?:\.[0-9]+)?|true|false|null)
    \s*
    """,
    re.VERBOSE,
)
_RUN_LEGACY_METADATA_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_RUN_METADATA_KEY_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*")
_RUN_SHOW_FIELDS = {
    "id",
    "topic_id",
    "topic_title",
    "topic",
    "collection_id",
    "collection_title",
    "purpose",
    "relation",
    "result",
    "analysis",
    "status",
    "metadata",
    "started_at",
    "updated_at",
    "deleted_at",
}


def _run_show_field(data: dict[str, object], field: str) -> object:
    if field == "topic":
        return data["topic_title"]
    if field not in _RUN_SHOW_FIELDS:
        fields = ", ".join(sorted(_RUN_SHOW_FIELDS))
        raise typer.BadParameter(f"supported fields: {fields}")
    return data[field]


def _resolve_text_option(
    value: str | None,
    file_value: Path | None,
    flag: str,
) -> str | None:
    """Resolve an inline string option against its `--<flag>-file` counterpart.

    `flag` is the canonical flag, e.g. "--body" (file flag is "--body-file").
    Returns None if neither was given, so callers can distinguish unset vs "".
    """
    if value is not None and file_value is not None:
        raise typer.BadParameter(f"{flag} and {flag}-file cannot be used together")
    if file_value is None:
        return value
    if str(file_value) == "-":
        content = sys.stdin.read()
    else:
        try:
            content = file_value.read_text(encoding="utf-8")
        except OSError as exc:
            raise typer.BadParameter(f"could not read {flag}-file: {exc}") from exc
    return content.rstrip("\n")


def _merge_metadata_options(
    meta: list[str] | None,
    meta_json: list[str] | None,
    metadata_json: str | None = None,
) -> dict[str, object]:
    metadata: dict[str, object] = {}
    metadata.update(parse_meta(meta or []))
    metadata.update(parse_meta_json(meta_json or []))
    if metadata_json is not None:
        parsed = json.loads(metadata_json)
        if not isinstance(parsed, dict):
            raise ValueError("--metadata-json must be a JSON object")
        metadata.update(parsed)
    return metadata


def _check_metadata_unset_conflicts(
    updates: dict[str, object],
    unset_keys: list[str],
) -> None:
    conflicts = sorted(set(updates).intersection(unset_keys))
    if conflicts:
        joined = ", ".join(conflicts)
        raise ValueError(f"metadata key cannot be set and unset: {joined}")


def _compile_run_where(where: str) -> tuple[str, list[object]]:
    expression = where.strip()
    if expression == "1 = 1":
        return "1 = 1", []

    parts = re.split(r"\s+AND\s+", expression, flags=re.IGNORECASE)
    clauses = []
    params: list[object] = []
    for part in parts:
        match = _RUN_WHERE_RE.fullmatch(part)
        if match is None:
            raise typer.BadParameter("unsupported query expression")
        field = match.group("field")
        op = match.group("op")
        if op not in _RUN_QUERY_OPERATORS:
            raise typer.BadParameter("unsupported query expression")
        sql_field = _compile_run_query_field(field)
        value = _parse_query_literal(match.group("value"))
        if value is None and op in {"=", "!="}:
            clauses.append(f"{sql_field} {'IS' if op == '=' else 'IS NOT'} NULL")
        else:
            clauses.append(f"{sql_field} {op} ?")
            params.append(value)

    return " AND ".join(clauses), params


def _compile_run_query_field(field: str) -> str:
    if field in _RUN_QUERY_FIELDS:
        return _RUN_QUERY_FIELDS[field]
    metadata_prefix = "metadata."
    if field.startswith(metadata_prefix):
        key = field.removeprefix(metadata_prefix)
        # The key is validated down to [A-Za-z0-9_.-], so the quoted JSON path
        # cannot be broken out of. Dotted keys are flat namespaced keys
        # (run-templates contract 2.1), not nested objects.
        if _RUN_LEGACY_METADATA_KEY_RE.fullmatch(key) or _RUN_METADATA_KEY_RE.fullmatch(
            key
        ):
            return f"json_extract(runs.metadata_json, '$.\"{key}\"')"
    raise typer.BadParameter("unsupported query expression")


def _compile_run_order_by(order_by: str) -> str:
    parts = order_by.strip().split()
    if len(parts) == 1:
        field = parts[0]
        direction = "ASC"
    elif len(parts) == 2:
        field, direction = parts
        direction = direction.upper()
    else:
        raise typer.BadParameter("unsupported query expression")

    if field not in _RUN_QUERY_FIELDS or direction not in {"ASC", "DESC"}:
        raise typer.BadParameter("unsupported query expression")
    return f"{_RUN_QUERY_FIELDS[field]} {direction}"


def _parse_query_literal(value: str) -> object:
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value == "true":
        return True
    if value == "false":
        return False
    if value == "null":
        return None
    if "." in value:
        return float(value)
    return int(value)


def _doc_data(conn: sqlite3.Connection, doc_id: str) -> dict[str, object]:
    row = _require_doc_row(conn, doc_id)
    return _doc_from_row(conn, row)


def _doc_from_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, object]:
    data = row_to_dict(row)
    data["runs"] = _doc_runs(conn, str(data["id"]))
    return data


def _doc_runs(conn: sqlite3.Connection, doc_id: str) -> list[dict[str, object]]:
    return [
        row_to_dict(row)
        for row in conn.execute(
            """
            SELECT
                doc_runs.id,
                doc_runs.doc_id,
                doc_runs.run_id,
                doc_runs.position,
                doc_runs.role,
                doc_runs.note,
                runs.status,
                runs.purpose,
                runs.result,
                topics.title AS topic_title,
                topics.collection_id
            FROM doc_runs
            JOIN runs ON runs.id = doc_runs.run_id
            JOIN topics ON topics.id = runs.topic_id
            WHERE
                doc_runs.doc_id = ?
                AND doc_runs.deleted_at IS NULL
                AND runs.deleted_at IS NULL
            ORDER BY doc_runs.position ASC, doc_runs.created_at ASC
            """,
            (doc_id,),
        )
    ]


def _require_doc_row(conn: sqlite3.Connection, doc_id: str) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT docs.*, collections.title AS collection_title
        FROM docs JOIN collections ON docs.collection_id = collections.id
        WHERE docs.id = ? AND docs.deleted_at IS NULL
        """,
        (doc_id,),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"doc not found: {doc_id}")
    return row


def _require_run(conn: sqlite3.Connection, run_id: str) -> None:
    row = conn.execute(
        "SELECT id FROM runs WHERE id = ? AND deleted_at IS NULL", (run_id,)
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"run not found: {run_id}")


def _require_run_in_collection(
    conn: sqlite3.Connection,
    run_id: str,
    collection_id: str,
) -> None:
    row = conn.execute(
        """
        SELECT runs.id
        FROM runs JOIN topics ON topics.id = runs.topic_id
        WHERE runs.id = ?
            AND topics.collection_id = ?
            AND runs.deleted_at IS NULL
            AND topics.deleted_at IS NULL
        """,
        (run_id, collection_id),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(
            f"run not found in collection {collection_id}: {run_id}"
        )


def _collection_data(conn: sqlite3.Connection, collection_id: str) -> dict[str, object]:
    row = conn.execute(
        "SELECT * FROM collections WHERE id = ? AND deleted_at IS NULL",
        (collection_id,),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"Collection not found: {collection_id}")
    data = row_to_dict(row)
    data["topics"] = [
        row_to_dict(topic)
        for topic in conn.execute(
            """
            SELECT * FROM topics
            WHERE collection_id = ? AND deleted_at IS NULL
            ORDER BY created_at DESC, title DESC
            """,
            (collection_id,),
        )
    ]
    data["docs"] = [
        row_to_dict(doc)
        for doc in conn.execute(
            """
            SELECT * FROM docs
            WHERE collection_id = ? AND deleted_at IS NULL
            ORDER BY updated_at DESC, id DESC
            """,
            (collection_id,),
        )
    ]
    return data


def _next_doc_run_position(conn: sqlite3.Connection, doc_id: str) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(position), 0) + 1
        FROM doc_runs
        WHERE doc_id = ? AND deleted_at IS NULL
        """,
        (doc_id,),
    ).fetchone()
    return int(row[0])


_BENCHMARK_LINKABLE_STATUSES = {"finished", "failed"}


def _require_benchmark_row(conn: sqlite3.Connection, benchmark_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM benchmarks WHERE id = ? AND deleted_at IS NULL",
        (benchmark_id,),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"benchmark not found: {benchmark_id}")
    return row


def _benchmark_data(conn: sqlite3.Connection, benchmark_id: str) -> dict[str, object]:
    data = row_to_dict(_require_benchmark_row(conn, benchmark_id))
    data["tasks"] = [
        row_to_dict(row)
        for row in conn.execute(
            """
            SELECT * FROM benchmark_tasks
            WHERE benchmark_id = ? AND deleted_at IS NULL
            ORDER BY position ASC, created_at ASC
            """,
            (benchmark_id,),
        )
    ]
    data["algos"] = [
        row_to_dict(row)
        for row in conn.execute(
            """
            SELECT * FROM benchmark_algos
            WHERE benchmark_id = ? AND deleted_at IS NULL
            ORDER BY position ASC, created_at ASC
            """,
            (benchmark_id,),
        )
    ]
    data["cells"] = [
        row_to_dict(row)
        for row in conn.execute(
            """
            SELECT
                benchmark_cells.task_id,
                benchmark_cells.algo_id,
                benchmark_cells.run_id,
                runs.status,
                runs.result
            FROM benchmark_cells
            JOIN runs ON runs.id = benchmark_cells.run_id
            WHERE benchmark_cells.benchmark_id = ?
                AND benchmark_cells.deleted_at IS NULL
                AND runs.deleted_at IS NULL
            """,
            (benchmark_id,),
        )
    ]
    return data


def _next_benchmark_task_position(conn: sqlite3.Connection, benchmark_id: str) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(position), 0) + 1
        FROM benchmark_tasks
        WHERE benchmark_id = ? AND deleted_at IS NULL
        """,
        (benchmark_id,),
    ).fetchone()
    return int(row[0])


def _next_benchmark_algo_position(conn: sqlite3.Connection, benchmark_id: str) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(position), 0) + 1
        FROM benchmark_algos
        WHERE benchmark_id = ? AND deleted_at IS NULL
        """,
        (benchmark_id,),
    ).fetchone()
    return int(row[0])


def _resolve_benchmark_task_id(
    conn: sqlite3.Connection,
    benchmark_id: str,
    task: str | None,
    task_id: str | None,
) -> str:
    if task is not None and task_id is not None:
        raise typer.BadParameter("--task and --task-id cannot be used together")
    if task is None and task_id is None:
        raise typer.BadParameter("--task or --task-id is required")
    if task_id is not None:
        row = conn.execute(
            """
            SELECT id FROM benchmark_tasks
            WHERE id = ? AND benchmark_id = ? AND deleted_at IS NULL
            """,
            (task_id, benchmark_id),
        ).fetchone()
        if row is None:
            raise typer.BadParameter(f"task not found: {task_id}")
        return str(row["id"])
    row = conn.execute(
        """
        SELECT id FROM benchmark_tasks
        WHERE benchmark_id = ? AND title = ? AND deleted_at IS NULL
        """,
        (benchmark_id, task),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"task not found: {task}")
    return str(row["id"])


def _resolve_benchmark_algo_id(
    conn: sqlite3.Connection,
    benchmark_id: str,
    algo: str | None,
    algo_id: str | None,
) -> str:
    if algo is not None and algo_id is not None:
        raise typer.BadParameter("--algo and --algo-id cannot be used together")
    if algo is None and algo_id is None:
        raise typer.BadParameter("--algo or --algo-id is required")
    if algo_id is not None:
        row = conn.execute(
            """
            SELECT id FROM benchmark_algos
            WHERE id = ? AND benchmark_id = ? AND deleted_at IS NULL
            """,
            (algo_id, benchmark_id),
        ).fetchone()
        if row is None:
            raise typer.BadParameter(f"algo not found: {algo_id}")
        return str(row["id"])
    row = conn.execute(
        """
        SELECT id FROM benchmark_algos
        WHERE benchmark_id = ? AND title = ? AND deleted_at IS NULL
        """,
        (benchmark_id, algo),
    ).fetchone()
    if row is None:
        raise typer.BadParameter(f"algo not found: {algo}")
    return str(row["id"])


def _insert_benchmark_cell(
    root: Path,
    *,
    state_dir: Path | None,
    benchmark_id: str,
    run_id: str,
    task: str | None,
    task_id: str | None,
    algo: str | None,
    algo_id: str | None,
) -> dict[str, object]:
    ts = now_iso()
    with transaction(root, state_dir=state_dir) as conn:
        _require_benchmark_row(conn, benchmark_id)
        tid = _resolve_benchmark_task_id(conn, benchmark_id, task, task_id)
        aid = _resolve_benchmark_algo_id(conn, benchmark_id, algo, algo_id)
        run = conn.execute(
            "SELECT id, status FROM runs WHERE id = ? AND deleted_at IS NULL",
            (run_id,),
        ).fetchone()
        if run is None:
            raise typer.BadParameter(f"run not found: {run_id}")
        if run["status"] not in _BENCHMARK_LINKABLE_STATUSES:
            raise typer.BadParameter(
                f"run {run_id} is not in a terminal state (status={run['status']!r}); "
                "only finished/failed runs can be linked into a benchmark cell"
            )
        conn.execute(
            """
            INSERT INTO benchmark_cells(
                id, benchmark_id, task_id, algo_id, run_id, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(benchmark_id, task_id, algo_id) DO UPDATE SET
                run_id = excluded.run_id,
                updated_at = excluded.updated_at,
                deleted_at = NULL
            """,
            (new_id("benchcell"), benchmark_id, tid, aid, run_id, ts, ts),
        )
        data = _benchmark_data(conn, benchmark_id)
    append_event(
        root,
        "benchmark.link",
        {
            "benchmark_id": benchmark_id,
            "task_id": tid,
            "algo_id": aid,
            "run_id": run_id,
        },
        state_dir=state_dir,
    )
    return data


def _normalize_doc_run_positions(
    conn: sqlite3.Connection,
    doc_id: str,
    ts: str,
) -> None:
    entries = [
        row
        for row in conn.execute(
            """
            SELECT id
            FROM doc_runs
            WHERE doc_id = ? AND deleted_at IS NULL
            ORDER BY position ASC, created_at ASC
            """,
            (doc_id,),
        )
    ]
    for position, entry in enumerate(entries, start=1):
        conn.execute(
            "UPDATE doc_runs SET position = ?, updated_at = ? WHERE id = ?",
            (position, ts, entry["id"]),
        )


def _next_collection_position(
    conn: sqlite3.Connection, collection_path: str, section: str
) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(MAX(position), 0) + 1
        FROM collection_entries
        WHERE collection_path = ? AND section = ? AND deleted_at IS NULL
        """,
        (collection_path, section),
    ).fetchone()
    return int(row[0])


def _move_collection_entry(
    conn: sqlite3.Connection,
    collection_path: str,
    section: str,
    run_id: str,
    position: int,
    ts: str,
) -> None:
    entries = _active_collection_entries(conn, collection_path, section)
    target = next((entry for entry in entries if entry["run_id"] == run_id), None)
    if target is None:
        raise typer.BadParameter(f"collection entry not found: {run_id}")

    entries = [entry for entry in entries if entry["run_id"] != run_id]
    insert_at = min(max(position, 1), len(entries) + 1) - 1
    entries.insert(insert_at, target)
    _write_collection_positions(conn, entries, ts)


def _normalize_collection_positions(
    conn: sqlite3.Connection,
    collection_path: str,
    section: str,
    ts: str,
) -> None:
    _write_collection_positions(
        conn, _active_collection_entries(conn, collection_path, section), ts
    )


def _active_collection_entries(
    conn: sqlite3.Connection,
    collection_path: str,
    section: str,
) -> list[sqlite3.Row]:
    return [
        row
        for row in conn.execute(
            """
            SELECT id, run_id
            FROM collection_entries
            WHERE collection_path = ? AND section = ? AND deleted_at IS NULL
            ORDER BY position ASC, created_at ASC
            """,
            (collection_path, section),
        )
    ]


def _write_collection_positions(
    conn: sqlite3.Connection,
    entries: list[sqlite3.Row],
    ts: str,
) -> None:
    for index, entry in enumerate(entries, start=1):
        conn.execute(
            "UPDATE collection_entries SET position = ?, updated_at = ? WHERE id = ?",
            (index, ts, entry["id"]),
        )


def _registered_collection_sections(
    root: Path,
    state_dir: Path | None,
    *,
    collection_path: str | None = None,
) -> list[dict[str, object]]:
    params: list[object] = []
    collection_clause = ""
    if collection_path is not None:
        collection_clause = "AND collection_path = ?"
        params.append(collection_path)
    with readonly_transaction(root, state_dir=state_dir) as conn:
        return [
            {
                "collection_path": str(row["collection_path"]),
                "section": str(row["section"]),
                "rows": int(row["rows"]),
            }
            for row in conn.execute(
                f"""
                SELECT collection_path, section, COUNT(*) AS rows
                FROM collection_entries
                WHERE deleted_at IS NULL {collection_clause}
                GROUP BY collection_path, section
                ORDER BY collection_path ASC, section ASC
                """,
                params,
            )
        ]


def _collection_section_seen(
    root: Path,
    state_dir: Path | None,
    collection_path: str,
    section: str,
) -> bool:
    with readonly_transaction(root, state_dir=state_dir) as conn:
        row = conn.execute(
            """
            SELECT 1 FROM collection_entries
            WHERE collection_path = ? AND section = ?
            LIMIT 1
            """,
            (collection_path, section),
        ).fetchone()
    return row is not None


def _format_collection_diff(result: dict[str, object]) -> str:
    lines = [
        f"Collection: {result['collection_path']}",
        f"Section: {result['section']}",
        f"Changed: {result['changed']}",
    ]
    for key in ["missing", "stale", "expected", "observed"]:
        values = result[key]
        lines.append(f"{key}: {', '.join(values) if values else '-'}")
    return "\n".join(lines)


def _format_run_stats(group_by: str, rows: list[dict[str, object]]) -> str:
    if not rows:
        return f"No runs match this query (grouped by {group_by})."
    width = max(len(str(row["group"])) for row in rows)
    lines = [f"{'group (' + group_by + ')':<{width}}  count"]
    for row in rows:
        lines.append(f"{str(row['group']):<{width}}  {row['count']}")
    return "\n".join(lines)


def _format_benchmark_matrix(data: dict[str, object]) -> str:
    tasks = data.get("tasks") or []
    algos = data.get("algos") or []
    if not tasks or not algos:
        return "No tasks/algos recorded for this benchmark."
    cells = {
        (cell["task_id"], cell["algo_id"]): cell for cell in data.get("cells") or []
    }
    rows = [[""] + [str(algo["title"]) for algo in algos]]
    for task in tasks:
        row = [str(task["title"])]
        for algo in algos:
            cell = cells.get((task["id"], algo["id"]))
            row.append("—" if cell is None else str(cell["run_id"]))
        rows.append(row)
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join(
        "  ".join(f"{cell:<{widths[i]}}" for i, cell in enumerate(row)) for row in rows
    )


def _stale_running_runs(
    conn: sqlite3.Connection,
    stale_running_days: int,
) -> list[dict[str, object]]:
    cutoff = datetime.now(UTC) - timedelta(days=stale_running_days)
    rows = conn.execute(
        """
        SELECT runs.*, topics.title AS topic_title, topics.collection_id
        FROM runs
        JOIN topics ON topics.id = runs.topic_id
        WHERE runs.deleted_at IS NULL
            AND topics.deleted_at IS NULL
            AND runs.status = 'running'
            AND TRIM(runs.result) = ''
        ORDER BY runs.started_at ASC, runs.id ASC
        """
    ).fetchall()
    stale = []
    for row in rows:
        started_at = _parse_iso_datetime(str(row["started_at"]))
        if started_at is None or started_at > cutoff:
            continue
        age_days = (datetime.now(UTC) - started_at).days
        stale.append(
            {
                "run_id": row["id"],
                "topic_id": row["topic_id"],
                "topic_title": row["topic_title"],
                "collection_id": row["collection_id"],
                "started_at": row["started_at"],
                "age_days": age_days,
            }
        )
    return stale


def _runs_missing_required_metadata(
    conn: sqlite3.Connection,
) -> list[dict[str, object]]:
    diagnostics = []
    rows = conn.execute(
        """
        SELECT runs.*, topics.title AS topic_title, topics.collection_id
        FROM runs
        JOIN topics ON topics.id = runs.topic_id
        WHERE runs.deleted_at IS NULL
            AND topics.deleted_at IS NULL
        ORDER BY runs.started_at DESC, runs.id DESC
        """
    ).fetchall()
    for row in rows:
        metadata = json.loads(row["metadata_json"] or "{}")
        missing = _missing_required_metadata(conn, str(row["topic_id"]), metadata)
        if missing:
            diagnostics.append(
                {
                    "run_id": row["id"],
                    "topic_id": row["topic_id"],
                    "topic_title": row["topic_title"],
                    "collection_id": row["collection_id"],
                    "missing_metadata": missing,
                }
            )
    return diagnostics


def _parse_iso_datetime(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _count_active(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE deleted_at IS NULL"
    ).fetchone()
    return int(row[0])


# Extensions plug in once every built-in command is registered (contract 8.1).
from expnote.ext_cli import register_extensions  # noqa: E402

register_extensions(
    app, groups={"artifact": artifact_app, "topic": topic_app, "run": run_app}
)


if __name__ == "__main__":
    app()

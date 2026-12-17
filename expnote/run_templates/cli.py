"""`run-template` Typer app (contract section 8): read-only in Phase 1."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Annotated, Any

import typer

from expnote.db import paths_for, readonly_transaction
from expnote.run_templates import (
    DEFAULT_TEMPLATE_ID,
    TemplateNotFound,
    topic_counts,
)
from expnote.run_templates.resolve import (
    Catalog,
    catalog_with_candidate,
    entry_or_error,
    load_catalog,
)
from expnote.workspace import resolve_workspace

run_template_app = typer.Typer(help="Inspect run templates.")

WorkspaceOption = Annotated[
    str | None,
    typer.Option("--workspace", "-w", help="Registered workspace name."),
]
WorkspaceDirOption = Annotated[
    Path | None,
    typer.Option("--workspace-dir", help="Workspace state directory."),
]
JsonOption = Annotated[bool, typer.Option("--json", help="Emit JSON.")]


def register(app: typer.Typer, groups: dict[str, Any]) -> None:
    """Add the `run-template` group (`topic`/`run`/`artifact` live in cli.py)."""
    app.add_typer(
        run_template_app, name="run-template", rich_help_panel="Run registry"
    )


def _workspace(
    workspace: str | None, workspace_dir: Path | None
) -> tuple[Path | None, Path | None]:
    """(root, workspace_dir). No workspace at all is fine: only the project layer
    and the topic counts are missing. An explicit choice that fails is an error."""
    try:
        ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    except typer.BadParameter:
        if workspace is not None or workspace_dir is not None:
            raise
        return None, None
    return ctx.root, ctx.workspace_dir


def _counts(
    root: Path | None, state_dir: Path | None, catalog: Catalog
) -> dict[str, int]:
    if root is None or not paths_for(root, state_dir).db_path.exists():
        return {}
    try:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return topic_counts(conn, catalog)
    except sqlite3.Error:
        return {}


def _echo(data: Any, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(data, ensure_ascii=False, sort_keys=True))
    else:
        typer.echo(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2))


@run_template_app.command("list", help="List the templates that resolve here.")
def run_template_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    root, state_dir = _workspace(workspace, workspace_dir)
    catalog = load_catalog(state_dir)
    counts = _counts(root, state_dir, catalog)
    rows = [
        {
            "id": entry.id,
            "source": entry.source,
            "shadows": entry.shadows,
            "topics": counts.get(entry.id, 0),
            "abstract": entry.abstract,
        }
        for entry in catalog.sorted_entries()
    ]
    if json_output:
        payload = {
            "default": DEFAULT_TEMPLATE_ID,
            "templates": rows,
            "errors": catalog.errors,
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    for row in rows:
        typer.echo(
            f"{row['id']:<28} {row['source']:<8} {row['shadows'] or '-':<8} "
            f"{row['topics']:>4}  {'abstract' if row['abstract'] else ''}".rstrip()
        )
    for error in catalog.errors:
        typer.echo(
            f"Warning: template '{error['id']}' ({error['source']}) skipped: "
            f"{error['message']}",
            err=True,
        )


@run_template_app.command("show", help="Show one resolved template.")
def run_template_show(
    template_id: Annotated[str, typer.Argument(help="Template id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, state_dir = _workspace(workspace, workspace_dir)
    try:
        entry = entry_or_error(load_catalog(state_dir), template_id)
    except TemplateNotFound as exc:
        raise typer.BadParameter(str(exc)) from exc
    _echo(entry.resolved, json_output)


@run_template_app.command(
    "validate",
    help="Check every template that loads here, or one JSON file (exit 1 on errors).",
)
def run_template_validate(
    path: Annotated[
        Path | None, typer.Argument(help="A template file to check on its own.")
    ] = None,
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, state_dir = _workspace(workspace, workspace_dir)
    if path is not None:
        result = _validate_file(path, state_dir)
        failed = bool(result["errors"])
        lines = [f"error: {message}" for message in result["errors"]]
        lines += [f"problem: {message}" for message in result["problems"]]
        if not lines:
            lines = ["ok"]
    else:
        catalog = load_catalog(state_dir)
        result = {
            "ok": not catalog.errors,
            "errors": catalog.errors,
            "templates": [
                {"id": e.id, "source": e.source, "problems": e.problems}
                for e in catalog.sorted_entries()
            ],
        }
        failed = bool(catalog.errors)
        lines = [
            f"error: {e['id']} ({e['source']}): {e['message']}" for e in catalog.errors
        ]
        lines += [
            f"problem: {t['id']}: {p}"
            for t in result["templates"]
            for p in t["problems"]
        ]
        if not lines:
            lines = ["ok"]
    if json_output:
        typer.echo(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        typer.echo("\n".join(lines))
    if failed:
        raise typer.Exit(1)


def _validate_file(path: Path, state_dir: Path | None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "path": str(path),
        "errors": [],
        "problems": [],
    }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        result["errors"] = ["file could not be read"]
        return result
    except ValueError:
        result["errors"] = ["not valid UTF-8 JSON"]
        return result
    entry, errors = catalog_with_candidate(state_dir, raw)
    if entry is None:
        result["errors"] = errors
        return result
    if path.stem != entry.id:
        result["errors"] = [f"id '{entry.id}' must equal the file name '{path.stem}'"]
        return result
    result["ok"] = True
    result["id"] = entry.id
    result["problems"] = entry.problems
    return result

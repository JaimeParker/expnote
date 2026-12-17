"""`run-media` Typer app and `artifact verify` (contract 6.1, 6.5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from expnote.db import readonly_transaction, row_to_dict
from expnote.run_media import roots
from expnote.run_media.hashing import verify_artifact
from expnote.workspace import resolve_workspace

run_media_app = typer.Typer(help="Manage run media roots.")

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
JsonOption = Annotated[bool, typer.Option("--json", help="Emit JSON.")]


def _emit(data: Any, as_json: bool, text: str) -> None:
    typer.echo(
        json.dumps(data, ensure_ascii=False, sort_keys=True) if as_json else text
    )


@run_media_app.command("roots", help="List the user-level media roots.")
def list_roots(json_output: JsonOption = False) -> None:
    found = [str(path) for path in roots.load_roots()]
    _emit({"roots": found}, json_output, "\n".join(found))


@run_media_app.command(
    "add-root", help="Allow serving registered media from a directory."
)
def add_root(
    path: Annotated[str, typer.Argument(help="Absolute directory to allow.")],
    json_output: JsonOption = False,
) -> None:
    try:
        known = roots.load_roots()
        root = roots.add_root(path)
    except roots.RootError as error:
        raise typer.BadParameter(str(error), param_hint="PATH") from None
    added = root not in known
    current = [str(item) for item in roots.load_roots()]
    if added:
        roots.audit("run-media.root.add", {"path": str(root), "roots": current})
    _emit(
        {"added": added, "path": str(root), "roots": current},
        json_output,
        f"{'Added' if added else 'Already a root'}: {root}",
    )


@run_media_app.command("remove-root", help="Stop serving media from a directory.")
def remove_root(
    path: Annotated[
        str, typer.Argument(help="A directory listed by `run-media roots`.")
    ],
    json_output: JsonOption = False,
) -> None:
    try:
        root = roots.remove_root(path)
    except roots.RootError as error:
        raise typer.BadParameter(str(error), param_hint="PATH") from None
    current = [str(item) for item in roots.load_roots()]
    roots.audit("run-media.root.remove", {"path": str(root), "roots": current})
    _emit(
        {"path": str(root), "removed": True, "roots": current},
        json_output,
        f"Removed: {root}",
    )


def verify(
    run_id: Annotated[str, typer.Argument(help="Run id.")],
    artifact_id: Annotated[
        str | None, typer.Option("--artifact-id", help="Verify only this artifact.")
    ] = None,
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    """Compare each local artifact with the digest and size recorded for it.

    Statuses: ok, missing, changed, no-hash, remote, unsupported. Read-only.
    """
    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    with readonly_transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        if (
            conn.execute(
                "SELECT 1 FROM runs WHERE id = ? AND deleted_at IS NULL", (run_id,)
            ).fetchone()
            is None
        ):
            raise typer.BadParameter(f"run not found: {run_id}")
        rows = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM artifacts
                WHERE run_id = ? AND deleted_at IS NULL
                ORDER BY id
                """,
                (run_id,),
            )
        ]
    if artifact_id is not None:
        rows = [row for row in rows if row["id"] == artifact_id]
        if not rows:
            raise typer.BadParameter(f"artifact not found: {artifact_id}")
    results = [verify_artifact(row, ctx.root) for row in rows]
    _emit(
        results,
        json_output,
        "\n".join(f"{r['id']} {r['status']} {r['uri']}" for r in results),
    )


def register(app: typer.Typer, groups: dict[str, Any]) -> None:
    """Add the `run-media` group and `artifact verify`."""
    app.add_typer(run_media_app, name="run-media", rich_help_panel="Run registry")
    artifact = groups["artifact"]
    artifact.command("verify", help="Check artifacts against recorded hashes.")(verify)
    # keep it listed first, where it sat when the hook ran before artifact add
    artifact.registered_commands.insert(0, artifact.registered_commands.pop())

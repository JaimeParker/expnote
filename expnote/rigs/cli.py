"""`rig` Typer app and `--rig` on `run add|update` (contract 5.3).

Mutating commands append `rig.add`, `rig.revise` and `rig.delete` to the
workspace `events.jsonl`. `--json` output is deterministic (sorted keys).
"""

from __future__ import annotations

import functools
import inspect
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

import typer

from expnote.db import append_event, paths_for, readonly_transaction, transaction
from expnote.rigs import store
from expnote.rigs.store import RigError
from expnote.workspace import resolve_workspace

rig_app = typer.Typer(help="Manage versioned rig records.")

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
ContentJsonOption = Annotated[
    str | None, typer.Option("--content-json", help="Rig content as a JSON object.")
]
ContentFileOption = Annotated[
    Path | None,
    typer.Option("--content-file", help="Read the rig content (JSON) from a file."),
]
NoteOption = Annotated[
    str, typer.Option("--note", help="Why this revision (recalibration, new gripper).")
]


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _emit(data: Any, as_json: bool, text: str) -> None:
    typer.echo(_dump(data) if as_json else text)


@contextmanager
def _guard() -> Iterator[None]:
    """Turn store errors into the usual exit-2 usage error."""
    try:
        yield
    except RigError as exc:
        raise typer.BadParameter(str(exc)) from None


def _read_content(content_json: str | None, content_file: Path | None) -> dict | None:
    if content_json is not None and content_file is not None:
        raise typer.BadParameter(
            "--content-json and --content-file cannot be used together"
        )
    if content_file is not None:
        try:
            content_json = content_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise typer.BadParameter(
                f"cannot read content file: {content_file}", param_hint="--content-file"
            ) from None
    if content_json is None:
        return None
    with _guard():
        return store.parse_content(content_json)


def _parse_set(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise typer.BadParameter(f"--set must use key=json syntax: {item!r}")
        try:
            out[key] = json.loads(raw)
        except json.JSONDecodeError:
            raise typer.BadParameter(
                f"--set value is not valid JSON: {item!r}"
            ) from None
    return out


def _readonly(workspace: str | None, workspace_dir: Path | None):
    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    return ctx, readonly_transaction(ctx.root, state_dir=ctx.workspace_dir)


def _require_tables(conn: sqlite3.Connection, rig_id: str) -> None:
    if not store.tables_exist(conn):  # a workspace from before the rig tables
        raise store.RigNotFound(f"rig not found: {rig_id}")


def _summary_line(view: dict[str, Any]) -> str:
    state = " [deleted]" if view["deleted_at"] else ""
    return f"{view['id']}  rev {view['rev']}  {view['title']}{state}"


@rig_app.command("add", help="Create a rig with revision 1.")
def rig_add(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id (slug).")],
    title: Annotated[str, typer.Option("--title", help="Rig title.")],
    summary: Annotated[str, typer.Option("--summary", help="One-line summary.")] = "",
    content_json: ContentJsonOption = None,
    content_file: ContentFileOption = None,
    note: NoteOption = "",
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    content = _read_content(content_json, content_file)
    if content is None:
        raise typer.BadParameter("one of --content-json or --content-file is required")
    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    with _guard(), transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        view = store.add_rig(
            conn, rig_id, title=title, summary=summary, content=content, note=note
        )
    append_event(ctx.root, "rig.add", store.event_payload(view), ctx.workspace_dir)
    _emit(view, json_output, f"Added rig {_summary_line(view)}")


@rig_app.command(
    "revise", help="Add a revision (replace the content, or --set top-level keys)."
)
def rig_revise(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id.")],
    content_json: ContentJsonOption = None,
    content_file: ContentFileOption = None,
    set_items: Annotated[
        list[str] | None,
        typer.Option("--set", help="Replace one top-level key: key=<json>."),
    ] = None,
    note: NoteOption = "",
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    content = _read_content(content_json, content_file)
    if content is not None and set_items:
        raise typer.BadParameter("--set cannot be combined with --content-*")
    if content is None and not set_items:
        raise typer.BadParameter(
            "one of --content-json, --content-file or --set is required"
        )
    set_keys = _parse_set(set_items or [])
    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    with _guard(), transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        view, changed = store.revise_rig(
            conn, rig_id, content=content, set_keys=set_keys, note=note
        )
    if changed:
        append_event(
            ctx.root, "rig.revise", store.event_payload(view), ctx.workspace_dir
        )
    text = (
        f"Revised rig {_summary_line(view)}"
        if changed
        else f"No change: rig {rig_id} stays at revision {view['rev']}"
    )
    _emit({**view, "changed": changed}, json_output, text)


@rig_app.command("list", help="List rigs (soft-deleted ones are hidden).")
def rig_list(
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, tx = _readonly(workspace, workspace_dir)
    with tx as conn:
        rows = store.list_rigs(conn) if store.tables_exist(conn) else []
    text = "\n".join(
        f"{row['id']}  rev {row['current_rev']}  {row['title']}" for row in rows
    )
    _emit(rows, json_output, text)


@rig_app.command("show", help="Show a rig revision (default: the current one).")
def rig_show(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id.")],
    rev: Annotated[
        int | None, typer.Option("--rev", min=1, help="Revision number.")
    ] = None,
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, tx = _readonly(workspace, workspace_dir)
    with _guard(), tx as conn:
        _require_tables(conn, rig_id)
        view = store.show_rig(conn, rig_id, rev)
    lines = [_summary_line(view), f"hash  {view['content_hash']}"]
    if view["note"]:
        lines.append(f"note  {view['note']}")
    lines.append(_dump(view["content"]))
    _emit(view, json_output, "\n".join(lines))


def rig_history(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, tx = _readonly(workspace, workspace_dir)
    with _guard(), tx as conn:
        _require_tables(conn, rig_id)
        rows = store.history(conn, rig_id)
    text = "\n".join(
        f"rev {row['rev']}  {row['created_at']}  {row['content_hash']}  {row['note']}"
        for row in rows
    )
    _emit(rows, json_output, text)


rig_app.command("history", help="List a rig's revisions.")(rig_history)
rig_app.command("revisions", help="Alias of `rig history`.")(rig_history)


@rig_app.command("diff", help="Top-level key diff between two revisions.")
def rig_diff(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id.")],
    from_rev: Annotated[int, typer.Option("--from", min=1, help="Older revision.")],
    to_rev: Annotated[int, typer.Option("--to", min=1, help="Newer revision.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    _, tx = _readonly(workspace, workspace_dir)
    with _guard(), tx as conn:
        _require_tables(conn, rig_id)
        result = store.diff_revisions(conn, rig_id, from_rev, to_rev)
    marks = {"added": "+", "removed": "-", "changed": "~"}
    lines = []
    for change in result["changes"]:
        line = f"{marks[change['change']]} {change['key']}"
        if "from" in change:
            line += f"  {_dump(change['from'])}"
        if "to" in change:
            arrow = "  -> " if "from" in change else "  "
            line += f"{arrow}{_dump(change['to'])}"
        lines.append(line)
    _emit(result, json_output, "\n".join(lines))


@rig_app.command("delete", help="Soft-delete a rig; its revisions stay readable.")
def rig_delete(
    rig_id: Annotated[str, typer.Argument(metavar="ID", help="Rig id.")],
    workspace: WorkspaceOption = None,
    workspace_dir: WorkspaceDirOption = None,
    json_output: JsonOption = False,
) -> None:
    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    with _guard(), transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        view = store.delete_rig(conn, rig_id)
    append_event(ctx.root, "rig.delete", store.event_payload(view), ctx.workspace_dir)
    _emit(view, json_output, f"Deleted rig {_summary_line(view)}")


# ---- `--rig ID[@REV]` on `run add|update` --------------------------------------


def _rig_value(
    workspace: str | None,
    workspace_dir: Path | None,
    rig: str,
    topic_lookup: Callable[[sqlite3.Connection], str | None],
) -> tuple[str, dict[str, Any]]:
    """(metadata key, pinned value) for `--rig`; exit 2 when it cannot apply."""
    from expnote.run_templates import load_catalog, topic_template

    ctx = resolve_workspace(workspace=workspace, workspace_dir=workspace_dir)
    with _guard():
        rig_id, rev = store.parse_ref(rig)
    with readonly_transaction(ctx.root, state_dir=ctx.workspace_dir) as conn:
        requested = topic_lookup(conn)
        shown = topic_template(
            requested, load_catalog(paths_for(ctx.root, ctx.workspace_dir).state_dir)
        )
        key = next(
            (
                field["key"]
                for field in shown.resolved.get("fields") or []
                if field.get("type") == "ref-rig"
            ),
            None,
        )
        if key is None:
            raise typer.BadParameter(
                f"template '{shown.id}' has no ref-rig field; --rig needs a "
                "robotics template",
                param_hint="--rig",
            )
        with _guard():
            if not store.tables_exist(conn):
                raise store.RigNotFound(f"rig not found: {rig_id}")
            view = store.show_rig(conn, rig_id, rev)
            if view["deleted_at"] is not None:
                raise RigError(f"rig is deleted: {rig_id}")
    return key, {"id": rig_id, "rev": view["rev"]}


def _with_rig(callback: Callable[..., Any], kind: str) -> Callable[..., Any]:
    """Wrap a `run add|update` callback with `--rig`, which is stored as the
    template's first ref-rig field through the callback's own `--meta-json`."""
    signature = inspect.signature(callback, eval_str=True)
    extra = inspect.Parameter(
        "rig",
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        default=None,
        annotation=Annotated[
            str | None,
            typer.Option(
                "--rig",
                help=(
                    "Pin a rig revision: ID or ID@REV (REV omitted = the current "
                    "one now). Needs a template with a ref-rig field."
                ),
            ),
        ],
    )
    params = [*signature.parameters.values()]
    params.append(extra.replace(kind=params[-1].kind))

    @functools.wraps(callback)
    def wrapper(*args: Any, rig: str | None = None, **kwargs: Any) -> Any:
        if rig is not None:

            def lookup(conn: sqlite3.Connection) -> str | None:
                return _topic_template_column(conn, kind, kwargs)

            key, value = _rig_value(
                kwargs.get("workspace"), kwargs.get("workspace_dir"), rig, lookup
            )
            pinned = f"{key}={_dump(value)}"
            kwargs["meta_json"] = [*(kwargs.get("meta_json") or []), pinned]
        return callback(*args, **kwargs)

    wrapper.__signature__ = signature.replace(  # type: ignore[attr-defined]
        parameters=params
    )
    wrapper.__annotations__ = {
        **getattr(callback, "__annotations__", {}),
        "rig": extra.annotation,
    }
    return wrapper


def _topic_template_column(
    conn: sqlite3.Connection, kind: str, kwargs: dict[str, Any]
) -> str | None:
    from expnote.cli import _resolve_topic_id  # the resolver `run add` itself uses

    if kind == "update":
        row = conn.execute(
            "SELECT topic_id FROM runs WHERE id = ?", (kwargs.get("run_id"),)
        ).fetchone()
        if row is None:
            raise typer.BadParameter(f"run not found: {kwargs.get('run_id')}")
        topic_id = row["topic_id"]
    else:
        topic, topic_id = kwargs.get("topic"), kwargs.get("topic_id")
        if topic is None and topic_id is None and kwargs.get("run_from"):
            source = conn.execute(
                "SELECT topic_id FROM runs WHERE id = ? AND deleted_at IS NULL",
                (kwargs["run_from"],),
            ).fetchone()
            if source is None:
                raise typer.BadParameter(
                    f"--from run not found: {kwargs['run_from']}"
                )
            topic_id = source["topic_id"]
        topic_id = _resolve_topic_id(
            conn, topic, topic_id, collection_id=kwargs.get("collection_id")
        )
    row = conn.execute(
        "SELECT template FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()
    return row["template"] if row is not None else None


def _rig_kind(command: Any) -> str | None:
    name = command.name or getattr(command.callback, "__name__", "")
    return {"add": "add", "create": "add", "update": "update"}.get(name)


def register(app: typer.Typer, groups: dict[str, Any]) -> None:
    """Add the `rig` group and `--rig` on `run add|update|create`.

    Runs after `cli.py` has registered every run command, so they are wrapped in
    place. `add` and `create` may share one callback; it is wrapped once.
    """
    app.add_typer(rig_app, name="rig", rich_help_panel="Run registry")
    run_app = groups.get("run")
    if run_app is None:
        return
    wrapped: dict[int, Callable[..., Any]] = {}
    for command in run_app.registered_commands:
        kind = _rig_kind(command)
        original = command.callback
        if kind is None or original is None:
            continue
        if id(original) not in wrapped:
            wrapped[id(original)] = _with_rig(original, kind)
        command.callback = wrapped[id(original)]

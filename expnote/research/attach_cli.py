"""`expnote attach`: the pictures, scripts and data files kept with a page."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from expnote.research import attachments
from expnote.research.cliutil import confirm_command
from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.envelope import CommandResult, run_command

attach_app = typer.Typer(
    no_args_is_help=True,
    help="Files kept with a page: pictures, scripts, data. A page is a methodology "
    "document or supplement (DOC-0001, DOC-0001/S01), or a plan, execution plan, "
    "evidence, result or analysis page that expnote stores. Publishing a page attaches "
    "its pictures; the files are never written into a vault.",
)

PageArgument = Annotated[
    str, typer.Argument(metavar="PAGE", help="Page id, for example DOC-0001.")
]
ApplyOption = Annotated[
    bool, typer.Option("--apply", help="Do it (default: dry run, exit 4).")
]
AgentOption = Annotated[
    str | None,
    typer.Option(
        "--agent", help="Your model name, recorded as who did it "
        "(default: $EXPNOTE_ACTOR, else cli)."
    ),
]  # fmt: skip


def _actor(agent: str | None) -> str | None:
    from expnote.research.methodology_cli import _agent

    return _agent(agent) if agent else None


def _with_view(project, action):
    from expnote.research.view import open_view

    with open_view(project) as view:
        return action(view)


def _render_change(data: dict) -> str:
    lines = [
        f"{item['action']:8}{item['name']}  {item['role']}  {item['size']} bytes"
        for item in data["attachments"]
    ]
    if data["dryRun"]:
        lines += ["dry-run: nothing was written. To apply, run:",
                  f"  {data['confirmCommand']}"]  # fmt: skip
    elif not lines:
        lines.append(f"{data['docId']} already has these files")
    return "\n".join(lines)


def _render_list(data: dict) -> str:
    lines = [
        f"{item['name']}  {item['role']}  {item['size']} bytes  {item['sha256'][:12]}"
        + (f"  until version {item['endVersion']}" if item["endVersion"] else "")
        + ("" if item["available"] else "  (bytes missing on this machine)")
        for item in data["attachments"]
    ]
    return "\n".join(lines) or f"{data['docId']} has no attachments"


@attach_app.command("add")
def add_command(
    page: PageArgument,
    files: Annotated[
        list[Path], typer.Argument(metavar="FILE...", help="Files to attach.")
    ],
    name: Annotated[
        str | None,
        typer.Option("--name", help="Name in the page (default: the file name)."),
    ] = None,
    role: Annotated[
        str | None,
        typer.Option(
            "--role", help="figure, script, data or other (default: by extension)."
        ),
    ] = None,
    agent: AgentOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
) -> None:
    """Attach files to a page; at most 50 MB each.

    A file whose name the page already has replaces it. The versions of the page
    before the next one keep the replaced file."""
    run_command(
        "attach add",
        as_json,
        lambda: _with_view(
            project,
            lambda view: attachments.add_files(
                view, page, files, name=name, role=role, apply=apply,
                confirm=confirm_command(), actor=_actor(agent),
            ),
        ),
        _render_change,
    )  # fmt: skip


@attach_app.command("list")
def list_command(
    page: PageArgument,
    all_rows: Annotated[
        bool, typer.Option("--all", help="Also replaced and removed files.")
    ] = False,
    project: ProjectOption = None,
    as_json: JsonOption = False,
) -> None:
    """The files of a page."""
    run_command(
        "attach list",
        as_json,
        lambda: _with_view(
            project,
            lambda view: CommandResult(
                attachments.list_files(view, page, all_rows=all_rows),
                meta={"project": view.project_id},
            ),
        ),
        _render_list,
    )


@attach_app.command("export")
def export_command(
    page: PageArgument,
    to: Annotated[Path, typer.Option("--to", help="Folder to copy the files into.")],
    name: Annotated[
        str | None, typer.Option("--name", help="Only this file.")
    ] = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
) -> None:
    """Copy the files of a page into a folder. An existing different file is never
    overwritten."""
    run_command(
        "attach export",
        as_json,
        lambda: _with_view(
            project,
            lambda view: CommandResult(
                attachments.export_files(view, page, to, name=name),
                meta={"project": view.project_id},
            ),
        ),
        lambda data: "\n".join(item["path"] for item in data["files"]),
    )


@attach_app.command("remove")
def remove_command(
    page: PageArgument,
    name: Annotated[str, typer.Argument(metavar="NAME", help="Name in the page.")],
    agent: AgentOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
) -> None:
    """Take a file off a page. Its bytes stay, for the versions that used it."""
    run_command(
        "attach remove",
        as_json,
        lambda: _with_view(
            project,
            lambda view: attachments.remove_file(
                view, page, name, apply=apply, confirm=confirm_command(),
                actor=_actor(agent),
            ),
        ),
        _render_change,
    )  # fmt: skip


@attach_app.command("adopt")
def adopt_command(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    expected_plan_hash: Annotated[
        str | None,
        typer.Option(
            "--expected-plan-hash",
            help="data.planHash from the dry run; required with --apply, refused "
                "(exit 5) on mismatch.",
        ),
    ] = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
) -> None:
    """Attach the pictures that the stored pages of a project already embed.

    For every version of every page: the figure kept when the page was registered or
    submitted, else the file in the images folder or the vault; also the local files a
    page links to, and the images of frozen revisions and of a plan's decisions. The
    dry run lists what each page gets, what it has, every embed without a file, files
    that may not be the original, and images in texts that belong to no page. No page
    text, receipt or original file changes. --apply writes a backup beside the store
    first."""
    from expnote.research.attachments_adopt import render, run_adopt

    run_command(
        "attach adopt",
        as_json,
        lambda: run_adopt(
            project_id, apply=apply, expected_plan_hash=expected_plan_hash
        ),
        render,
    )


def _render_verify(data: dict) -> str:
    lines = [f"{data['ok']} of {data['checked']} stored files are intact"]
    for state in ("missing", "corrupt"):
        for item in data[state]:
            lines.append(f"{state}: {item['sha256']}")
            lines += [f"  {where}" for where in item["usedBy"]]
    if data["missing"] or data["corrupt"]:
        lines.append("restore them with `expnote backup pull`, or attach them again")
    return "\n".join(lines)


@attach_app.command("verify")
def verify_command(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    as_json: JsonOption = False,
) -> None:
    """Hash every stored file of the attachments and registered figures again.

    Lists the missing and the damaged ones with what uses them; exit 1 when there is
    any. Reads only."""
    run_command(
        "attach verify",
        as_json,
        lambda: attachments.verify(project_id),
        _render_verify,
    )

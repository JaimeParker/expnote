"""Typer commands of the research layer: `project ...` and `check`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Annotated

import typer

from expnote.research.cliutil import confirm_command, render_init
from expnote.research.envelope import CommandResult, run_command, select_fields
from expnote.research.errors import ResearchError
from expnote.research.index import read_index_stats
from expnote.research.migrate_cli import migrate_app  # noqa: F401
from expnote.research.profile import read_profile_note
from expnote.research.project_init import project_init
from expnote.research.registry import (
    ResolvedProject,
    load_registry,
    profile_or_raise,
    rebase,
    register_project,
    registry_path,
    revalidate,
    save_registry,
    select_entry,
)

project_app = typer.Typer(
    help="Research projects: init, register, list, show, use, rebind, "
    "migrate-layout, restore-layout, storage, restore-storage, results-in-vault.",
    epilog="First step for a local research project: `expnote project init "
    "--project-dir PATH --images-dir PATH` (dry-run; add --apply), then "
    "`expnote check`.",
)

JsonOption = Annotated[bool, typer.Option("--json", help="Print the JSON envelope.")]
ProjectOption = Annotated[
    str | None, typer.Option("--project", help="Project id (default: active project).")
]


def _project_meta(project_id: str, path_note: str | None) -> dict:
    return {"project": project_id, "index": None, "pathNote": path_note}


def _resolved_paths(resolved: ResolvedProject) -> dict:
    from expnote.research.storage_paths import location_data

    profile = read_profile_note(resolved.profile_note).profile
    return {
        "absVaultRoot": str(resolved.vault_root),
        "absProjectDir": str(resolved.project_dir),
        **location_data(resolved, profile),
        "absResearchDir": str(resolved.research_dir) if resolved.research_dir else None,
        "absMaterialDir": str(resolved.material_dir),
        "absProfileNote": str(resolved.profile_note),
    }


# ---- project init / register / list / show / use / rebind --------------------


@project_app.command("init")
def project_init_command(
    project_dir: Annotated[
        Path,
        typer.Option(
            "--project-dir",
            help="The project's local Markdown folder: the root itself, or a "
                "directory under an explicitly selected --vault-root. Both "
                "'vault' and 'split' layouts accept any plain local folder "
                "(no .obsidian/ needed).",
        ),
    ],
    project_id: Annotated[
        str | None,
        typer.Option("--id", help="Default: the profile's id, else the folder slug."),
    ] = None,
    name: Annotated[
        str | None, typer.Option("--name", help="Default: the folder name.")
    ] = None,
    vault_root: Annotated[
        Path | None,
        typer.Option(
            "--vault-root",
            help="Optional local Markdown root (a plain folder; no .obsidian/ "
                "required; it can optionally be an Obsidian vault). Default: "
                "the nearest .obsidian/ ancestor if one exists, otherwise "
                "--project-dir itself.",
        ),
    ] = None,
    images_dir: Annotated[
        Path | None,
        typer.Option(
            "--images-dir", help="Figures folder (default: from the profile)."
        ),
    ] = None,
    profile_note: Annotated[
        Path | None,
        typer.Option("--profile-note", help="Use or create this profile note."),
    ] = None,
    workspace: Annotated[
        list[str] | None,
        typer.Option("--workspace", help="Linked workspace (repeatable)."),
    ] = None,
    layout: Annotated[
        str,
        typer.Option(
            "--layout",
            help="Layout: 'vault' (authored notes in the project's local "
                "Markdown folder; Obsidian optional) or 'split' (drafts in a "
                "shared folder, reviewed copies published to the project "
                "folder); both layouts accept any plain local folder without "
                ".obsidian/.",
        ),
    ] = "vault",
    apply: Annotated[
        bool, typer.Option("--apply", help="Create the profile note and register.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """First step: bind a plain local folder as a project (dry-run unless --apply).

    The folder is the root itself or a directory under an explicitly selected
    --vault-root; Obsidian is optional for both layouts.
    """

    def action() -> CommandResult:
        return project_init(
            project_dir=project_dir,
            layout=layout,
            project_id=project_id,
            name=name,
            vault_root=vault_root,
            images_dir=images_dir,
            profile_note=profile_note,
            workspaces=list(workspace or []),
            apply=apply,
            confirm_command=confirm_command(),
        )

    run_command("project init", as_json, action, render_init)


@project_app.command("migrate-layout")
def migrate_layout(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    manifest: Annotated[
        Path | None,
        typer.Option(
            "--manifest",
            help="JSON options file for the split migration "
                "(e.g. {}); omit for defaults.",
        ),
    ] = None,
    expect: Annotated[
        str | None,
        typer.Option(
            "--expect",
            help="Optional expected plan hash from a preview "
                "(data.planHash); refused on "
                "mismatch (exit 5). Not required for layout migration.",
        ),
    ] = None,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Move the project to the split layout "
                "(default: dry-run preview, exit 4).",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Move an existing project to the split Research layout.

    Preview first (exit 4): without --apply nothing moves. --manifest is a
    JSON options file; --expect is the optional data.planHash from that
    preview (unlike `project storage`, it is not required to apply).
    """
    from expnote.research.layout import migration

    run_command(
        "project migrate-layout",
        as_json,
        lambda: migration(project_id, manifest, apply, expect),
    )


@project_app.command("restore-layout")
def restore_project_layout(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Restore the verified split-migration backup "
                "(default: dry-run preview).",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Restore the verified backup from a layout migration."""
    from expnote.research.layout import restore_layout

    run_command(
        "project restore-layout", as_json, lambda: restore_layout(project_id, apply)
    )


@project_app.command("results-in-vault")
def results_in_vault(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Move editable results into the vault layout (default: "
                "dry-run preview; no --expect needed).",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Move editable results into the vault layout (no --expect needed)."""
    from expnote.research.storage import migrate_storage

    run_command(
        "project results-in-vault",
        as_json,
        lambda: migrate_storage(
            project_id, res="vault", apply=apply, expected_required=False
        ),
    )


@project_app.command("storage")
def project_storage(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    ev: Annotated[str | None, typer.Option("--ev", help="vault or research")] = None,
    res: Annotated[str | None, typer.Option("--res", help="vault or research")] = None,
    expect: Annotated[
        str | None,
        typer.Option(
            "--expect",
            help="Plan hash from a preview: run without --apply, copy "
                "data.planHash, then pass --expect "
                "<hash> --apply; required for storage apply, "
                    "refused on mismatch (exit 5).",
        ),
    ] = None,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Change EV/RES placement via --ev/--res "
                "(default: preview only, exit 4).",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Show, preview or change EV/RES placement independently.

    Preview (exit 4) prints data.planHash; pass it back as --expect with
    --apply (required for storage apply; optional for layout migration).
    """
    from expnote.research.storage import migrate_storage

    run_command(
        "project storage",
        as_json,
        lambda: migrate_storage(project_id, ev, res, apply=apply, expected=expect),
    )


@project_app.command("restore-storage")
def project_restore_storage(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Recover from an interrupted storage migration "
                "(default: dry-run preview).",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Recover a project from an interrupted storage migration."""
    from expnote.research.storage import restore_storage

    run_command(
        "project restore-storage", as_json, lambda: restore_storage(project_id, apply)
    )


@project_app.command("register")
def project_register(
    vault_root: Annotated[
        Path,
        typer.Option(
            "--vault-root",
            help="Vault/project root folder (plain local folder "
                "works; .obsidian/ not required).",
        ),
    ],
    project_dir: Annotated[
        Path,
        typer.Option("--project-dir", help="Project folder inside the vault root."),
    ],
    images_dir: Annotated[
        Path,
        typer.Option(
            "--images-dir",
            help="Figures/images folder inside the vault root "
                "(recorded in the registry).",
        ),
    ],
    profile_note: Annotated[
        Path,
        typer.Option(
            "--profile-note",
            help="Existing profile note to bind (must exist; see `new profile`).",
        ),
    ],
    project_id: Annotated[
        str | None, typer.Option("--id", help="Defaults to the profile's project_id.")
    ] = None,
    name: Annotated[
        str | None,
        typer.Option("--name", help="Display name (default: from the profile note)."),
    ] = None,
    workspace: Annotated[
        list[str] | None,
        typer.Option("--workspace", help="Linked workspace (repeatable)."),
    ] = None,
    alternate: Annotated[
        list[str] | None,
        typer.Option("--alternate", help="Alternate vault root (repeatable)."),
    ] = None,
    quiet_window_seconds: Annotated[
        int,
        typer.Option(
            "--quiet-window-seconds",
            help="Seconds of quiet before writes are allowed (default: 10).",
        ),
    ] = 10,
    as_json: JsonOption = False,
) -> None:
    """Bind a project to its vault and profile note (the note must exist)."""

    def action() -> CommandResult:
        data, resolved = register_project(
            vault_root=vault_root,
            project_dir=project_dir,
            images_dir=images_dir,
            profile_note=profile_note,
            project_id=project_id,
            name=name,
            workspaces=workspace,
            alternates=alternate,
            quiet_window_seconds=quiet_window_seconds,
        )
        return CommandResult(
            data, meta=_project_meta(data["project"], resolved.path_note)
        )

    run_command("project register", as_json, action)


@project_app.command("list")
def project_list(as_json: JsonOption = False) -> None:
    """List registered projects."""

    def action() -> CommandResult:
        registry = load_registry()
        projects = []
        for project_id in sorted(registry.projects):
            entry = registry.projects[project_id]
            try:
                revalidate(entry)
                reachable = True
            except ResearchError:
                reachable = False
            projects.append(
                {
                    "id": project_id,
                    "name": entry.name,
                    "active": registry.active_project == project_id,
                    "vaultOk": reachable,
                }
            )
        return CommandResult(
            {"projects": projects}, meta={"registry": str(registry_path())}
        )

    def render(data: dict) -> str:
        return "\n".join(
            f"{'*' if p['active'] else ' '} {p['id']}  {p['name']}"
            f"{'' if p['vaultOk'] else '  (vault unavailable)'}"
            for p in data["projects"]
        )

    run_command("project list", as_json, action, render)


@project_app.command("show")
def project_show(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    as_json: JsonOption = False,
) -> None:
    """Show a project's registry entry, resolved paths and profile status."""

    def action() -> CommandResult:
        entry = select_entry(load_registry(), project_id)
        resolved = revalidate(entry)
        note = read_profile_note(resolved.profile_note)
        data = {
            "project": dataclasses.asdict(entry),
            **_resolved_paths(resolved),
            "profile": {
                "found": note.found,
                "parsed": note.parsed,
                "projectId": note.profile.project_id if note.profile else None,
                "schema": note.profile.schema if note.profile else None,
                "problems": note.problems,
            },
            "profileSha256": note.sha256,
            "index": read_index_stats(resolved.index_id),
        }
        return CommandResult(data, meta=_project_meta(entry.id, resolved.path_note))

    run_command("project show", as_json, action)


@project_app.command("use")
def project_use(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    as_json: JsonOption = False,
) -> None:
    """Make a project the default for `--project`."""

    def action() -> CommandResult:
        registry = load_registry()
        select_entry(registry, project_id)
        registry.active_project = project_id
        save_registry(registry)
        return CommandResult(
            {"activeProject": project_id}, meta=_project_meta(project_id, None)
        )

    run_command("project use", as_json, action)


@project_app.command("rebind")
def project_rebind(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    vault_root: Annotated[
        Path,
        typer.Option(
            "--vault-root",
            help="New vault/project root folder (plain local folder "
                "works; .obsidian/ not required).",
        ),
    ],
    as_json: JsonOption = False,
) -> None:
    """Move a project to a new vault root (drive letter or mount change)."""

    def action() -> CommandResult:
        registry = load_registry()
        entry = select_entry(registry, project_id)
        new_root = str(vault_root.expanduser().absolute())
        rebound = dataclasses.replace(
            entry,
            vault_root=new_root,
            project_dir=rebase(entry.project_dir, entry.vault_root, new_root),
            images_dir=(
                entry.images_dir
                if entry.layout == "split"
                else rebase(entry.images_dir, entry.vault_root, new_root)
            ),
            profile_note=(
                entry.profile_note
                if entry.layout == "split"
                else rebase(entry.profile_note, entry.vault_root, new_root)
            ),
        )
        resolved = revalidate(rebound)
        profile_or_raise(read_profile_note(resolved.profile_note), entry.id)
        registry.projects[project_id] = rebound
        save_registry(registry)
        data = {
            "project": project_id,
            "previousVaultRoot": entry.vault_root,
            **_resolved_paths(resolved),
        }
        return CommandResult(data, meta=_project_meta(project_id, None))

    run_command("project rebind", as_json, action)


# ---- check ---------------------------------------------------------------------------


def _parse_levels(value: str | None) -> set[str] | None:
    if not value:
        return None
    levels = {part.strip().upper() for part in value.split(",") if part.strip()}
    unknown = levels - {"FAIL", "WARN", "INFO"}
    if unknown:
        raise ResearchError(
            "USAGE_BAD_LEVEL",
            f"unknown level(s) {sorted(unknown)}; use fail,warn,info",
            exit_code=2,
        )
    return levels


def check_data(
    result,
    *,
    levels: set[str] | None = None,
    codes: set[str] | None = None,
    compat: str | None = None,
    fields: str | None = None,
) -> tuple[dict, bool]:
    """(`check` data, whether any FAIL remains) for a `run_checks` result."""
    from expnote.research.checks import split_new_codes, summarize

    regular, new = split_new_codes(result.findings)
    if compat == "vault-py":
        new = []
    wanted = codes or set()

    def visible(findings):
        return [
            f.as_dict()
            for f in findings
            if (levels is None or f.level in levels)
            and (not wanted or f.code in wanted)
        ]

    data = {
        "summary": summarize(regular),
        "findings": select_fields(visible(regular), fields),
        "newCodes": select_fields(visible(new), fields),
        "newCodesSummary": summarize(new),
        "stats": result.stats,
        "scope": {
            **result.scope,
            "compat": compat,
            "filtered": bool(levels or wanted),
        },
    }
    failed = data["summary"]["fail"] + data["newCodesSummary"]["fail"] > 0
    return data, failed


def check_command(
    project: ProjectOption = None,
    plan: Annotated[
        str | None, typer.Option("--plan", help="Check one plan and its members.")
    ] = None,
    level: Annotated[
        str | None,
        typer.Option(
            "--level",
            help="Show only these levels: fail,warn,info (filter only; exit stays 1 "
                "while any FAIL remains, even if filtered out).",
        ),
    ] = None,
    code: Annotated[
        list[str] | None,
        typer.Option(
            "--code",
            help="Show only findings with this code (repeatable; "
                "filter only, FAIL still exits 1).",
        ),
    ] = None,
    compat: Annotated[
        str | None,
        typer.Option("--compat", help="'vault-py': hide codes vault.py never had."),
    ] = None,
    fields: Annotated[
        str | None,
        typer.Option(
            "--fields",
            help="Comma list of finding keys to print (e.g. level,code,where,message).",
        ),
    ] = None,
    no_refresh: Annotated[
        bool, typer.Option("--no-refresh", help="Read the index as it is.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Check the research notes of a project (read-only; never writes).

    --level/--code only filter what is printed: exit is 1 whenever any
    FAIL remains in the full result, 0 otherwise. See `doctor` for
    environment checks, `reindex` to refresh the index first.
    """

    def action() -> CommandResult:
        from expnote.research.checks import run_checks
        from expnote.research.view import open_view

        if compat not in (None, "vault-py"):
            raise ResearchError(
                "USAGE_BAD_COMPAT", "--compat accepts only 'vault-py'", exit_code=2
            )
        levels = _parse_levels(level)
        with open_view(project, refresh=not no_refresh) as view:
            result = run_checks(view.snapshot, plan)
            meta = view.meta()
        data, failed = check_data(
            result, levels=levels, codes=set(code or []), compat=compat, fields=fields
        )
        return CommandResult(data, meta=meta, exit_code=1 if failed else 0)

    def render(data: dict) -> str:
        lines = [
            f"{f['level']} {f['code']} {f['where']}: {f['message']}"
            for f in [*data["findings"], *data["newCodes"]]
            if "level" in f
        ]
        s = data["summary"]
        lines.append(f"FAIL {s['fail']}  WARN {s['warn']}  INFO {s['info']}")
        return "\n".join(lines)

    run_command("check", as_json, action, render)

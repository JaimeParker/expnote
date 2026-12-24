"""Typer commands of the research layer: `project ...` and `check`."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Annotated

import typer

from expnote.research.backup_cli import backup_app  # noqa: F401
from expnote.research.cliutil import confirm_command, render_init
from expnote.research.envelope import CommandResult, run_command, select_fields
from expnote.research.errors import ResearchError
from expnote.research.index import read_index_stats
from expnote.research.migrate_cli import migrate_app  # noqa: F401
from expnote.research.plan_ids import path_labels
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
    help="Research projects: init, register, list, show, use, brief, rebind, "
    "migrate-layout, restore-layout, storage, restore-storage, results-in-vault, "
    "detach, verify-vault, carrier, ids, doc-caps, mount.",
    epilog="First step for a local research project: `expnote project init "
    "--project-dir PATH --images-dir PATH` (dry-run; add --apply), then "
    "`expnote check`.",
)

doc_caps_app = typer.Typer(
    help="Which documents the Web UI can annotate and edit: show, set. The "
    "switches are the user's: `set --apply` runs only in an interactive "
    "terminal with a typed confirmation.",
)
project_app.add_typer(doc_caps_app, name="doc-caps")

mount_app = typer.Typer(
    help="External source roots: list, add, remove. A root is a directory whose "
    "files `file` source references may cite; `add` and `remove` are the "
    "user's: `--apply` runs only in an interactive terminal with a typed "
    "confirmation.",
)
project_app.add_typer(mount_app, name="mount")

export_app = typer.Typer(
    help="One-way exports of project landmarks to plain Markdown: landmarks.",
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
    name_arg: Annotated[
        str | None,
        typer.Argument(
            metavar="[NAME]",
            help="Standalone project name (also its id unless --id is given). "
                "With no --project-dir the project lives entirely under "
                "expnote's own state directory: no vault, no folder to create.",
        ),
    ] = None,
    project_dir: Annotated[
        Path | None,
        typer.Option(
            "--project-dir",
            help="The project's local Markdown folder: the root itself, or a "
                "directory under an explicitly selected --vault-root. Both "
                "'vault' and 'split' layouts accept any plain local folder "
                "(no .obsidian/ needed). Omit it for a standalone project.",
        ),
    ] = None,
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
        if project_dir is not None and name_arg is not None:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "a NAME names a standalone project; with --project-dir use "
                "--id and --name",
                exit_code=2,
            )
        return project_init(
            project_dir=project_dir,
            layout=layout,
            project_id=project_id or (name_arg if project_dir is None else None),
            name=name or (name_arg if project_dir is None else None),
            vault_root=vault_root,
            images_dir=images_dir,
            profile_note=profile_note,
            workspaces=list(workspace or []),
            apply=apply,
            confirm_command=confirm_command(),
        )

    run_command("project init", as_json, action, render_init)


@project_app.command("carrier")
def project_carrier_command(
    project: ProjectOption = None,
    to: Annotated[
        str | None,
        typer.Option("--to", help="Target carrier: sqlite (the only one)."),
    ] = None,
    kind: Annotated[
        str | None,
        typer.Option(
            "--kind",
            help="Document kinds to move, comma separated: plan, ev, res, "
                "analysis (default: all).",
        ),
    ] = None,
    retire_files: Annotated[
        bool,
        typer.Option(
            "--retire-files",
            help="Move the migrated source .md files into the backup (the "
                "user's act, with --apply).",
        ),
    ] = False,
    expected_plan_hash: Annotated[
        str | None,
        typer.Option(
            "--expected-plan-hash",
            help="data.planHash from the dry run; refused (exit 5) on mismatch.",
        ),
    ] = None,
    restore: Annotated[
        bool,
        typer.Option(
            "--restore",
            help="Put the store, registry entry and retired files back from "
                "the carrier-migrate backup (the user's act, with --apply).",
        ),
    ] = False,
    backup: Annotated[
        str | None,
        typer.Option("--backup", help="Backup directory (default: the latest)."),
    ] = None,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Do it (default: dry run, exit 4). Only in an interactive "
                "terminal, with the project id typed to confirm.",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Move a vault project's plan/evidence/result/analysis notes into SQLite.

    Dry run first: it prints the plan and a planHash. Originals stay on disk
    until --retire-files --apply; --restore --apply undoes it from the backup.
    """
    from expnote.research.carrier_migrate import run_carrier

    def action() -> CommandResult:
        return run_carrier(
            project=project,
            to=to,
            kinds=kind,
            retire_files=retire_files,
            expected_plan_hash=expected_plan_hash,
            restore=restore,
            backup=backup,
            apply=apply,
            confirm_command=confirm_command(),
        )

    run_command("project carrier", as_json, action)


@project_app.command("ids")
def project_ids_command(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    compact_from: Annotated[
        str | None,
        typer.Option(
            "--compact-from",
            metavar="DOC-nnnn",
            help="Also move the methodology documents numbered above this floor "
                "down, in order, into the free numbers at or above it. A document at "
                "or below the floor never moves: one that has the floor number keeps "
                "it, and the numbers after it are filled. Without this option no "
                "methodology document moves.",
        ),
    ] = None,
    expected_plan_hash: Annotated[
        str | None,
        typer.Option(
            "--expected-plan-hash",
            help="data.planHash from the dry run; required with --apply, refused "
                "(exit 5) on mismatch.",
        ),
    ] = None,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Do it (default: dry run, exit 4)."),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Give plan pages, evidence, results and other project pages their own ids.

    Only methodology documents keep a DOC number. The dry run starts with a summary:
    the pages renamed, the methodology documents moved, the ids that another document
    takes (with each text that names them), blockers and problems. Then it prints
    every old and new id, the pages whose own id cannot be used as it is, the
    counters, and each text that still names a replaced id (such text is not changed;
    a replaced id keeps leading to its page until another document has the number),
    and what was not searched for such text. --apply
    changes the store in one transaction and writes a backup beside it first; run it
    with the web server stopped.
    """
    from expnote.research.project_ids import render, run_ids

    run_command(
        "project ids",
        as_json,
        lambda: run_ids(
            project_id,
            compact_from=compact_from,
            expected_plan_hash=expected_plan_hash,
            apply=apply,
        ),
        render,
    )


@project_app.command("detach")
def project_detach_command(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    undo: Annotated[
        bool,
        typer.Option(
            "--undo",
            help="Bind the project to the vault it left again, while that folder "
                "still exists.",
        ),
    ] = False,
    allow_case_mismatch: Annotated[
        bool,
        typer.Option(
            "--allow-case-mismatch",
            help="Also copy a file under the name a stored path writes, when the disk "
                "spells it otherwise (summary.caseMismatch).",
        ),
    ] = False,
    expected_plan_hash: Annotated[
        str | None,
        typer.Option(
            "--expected-plan-hash",
            help="data.planHash from the dry run; required with --apply, refused "
                "(exit 5) on mismatch.",
        ),
    ] = None,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Do it (default: dry run, exit 4)."),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Move a project's files out of its Obsidian vault into expnote's own storage.

    For a split project whose pages are in SQLite. Every file of the project folder,
    and every file elsewhere in the vault that a page or a record refers to, is copied
    (checked by SHA-256) to the same relative path below expnote's data home; then the
    project is bound to that copy. No id, key, receipt or workflow state changes and
    the vault is only read. The dry run starts with a summary: the files, what is
    outside the project folder, references without a file, the registry and stored
    paths before and after, blockers. Run --apply with the web server stopped; check
    the result with `expnote project verify-vault` before you delete a folder.
    """
    from expnote.research.detach import render, run_detach

    run_command(
        "project detach",
        as_json,
        lambda: run_detach(
            project_id,
            undo=undo,
            allow_case_mismatch=allow_case_mismatch,
            expected_plan_hash=expected_plan_hash,
            apply=apply,
        ),
        render,
    )


@project_app.command("verify-vault")
def project_verify_vault_command(
    project_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="Project id (from `expnote project list`)."),
    ],
    folder: Annotated[
        Path, typer.Option("--from", help="The folder you want to delete.")
    ],
    any_folder: Annotated[
        bool,
        typer.Option(
            "--any-folder",
            help="Compare a folder that is not (in) the project folder of the vault "
                "the project left, such as a copy of it.",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Prove that expnote holds every file of a folder (read-only).

    Each file is hashed and compared with the file at the same relative path in the
    detached project's storage: held, differs or missing. Exit 0 only when every file
    is held, 1 otherwise; a folder without files is an error.
    """
    from expnote.research.verify_vault import render, verify

    run_command(
        "project verify-vault",
        as_json,
        lambda: verify(project_id, folder, any_folder=any_folder),
        render,
    )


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
                    **({"detached": True} if entry.detached else {}),
                }
            )
        return CommandResult(
            {"projects": projects}, meta={"registry": str(registry_path())}
        )

    def render(data: dict) -> str:
        return "\n".join(
            f"{'*' if p['active'] else ' '} {p['id']}  {p['name']}"
            + (
                ""
                if p["vaultOk"]
                else "  (files missing)"
                if p.get("detached")
                else "  (vault unavailable)"
            )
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


@project_app.command("brief")
def project_brief(
    project: ProjectOption = None,
    short: Annotated[
        bool, typer.Option("--short", help="Counts and the next steps only.")
    ] = False,
    fast: Annotated[
        bool,
        typer.Option("--fast", help="Skip the vault-wide checks and the doctor."),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """One read-only look at the project: plans, decisions, TODOs, methodology,
    linked workspaces (runs by status, recent and stale runs, docs, benchmarks,
    collections) and the first three next steps. Never writes."""

    def action() -> CommandResult:
        from expnote.research.brief import build_brief, short_brief
        from expnote.research.commands import _refuse_pending
        from expnote.research.view import open_view

        _refuse_pending(project)  # before any store is opened for reading
        with open_view(project) as view:
            data, warnings = build_brief(view, fast=fast)
            return CommandResult(
                short_brief(data) if short else data, warnings, meta=view.meta()
            )

    def render(data: dict) -> str:
        from expnote.research.brief import brief_text

        return brief_text(data)

    run_command("project brief", as_json, action, render)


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
        if entry.detached:
            raise ResearchError(
                "PROJECT_DETACHED",
                f"{project_id} has left its vault; its files are in {entry.vault_root}",
                exit_code=2,
                remediation=f"expnote project detach {project_id} --undo",
            )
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
        from expnote.research.plan_revise import revision_findings
        from expnote.research.view import open_view

        if compat not in (None, "vault-py"):
            raise ResearchError(
                "USAGE_BAD_COMPAT", "--compat accepts only 'vault-py'", exit_code=2
            )
        levels = _parse_levels(level)
        with open_view(project, refresh=not no_refresh) as view:
            result = run_checks(
                view.snapshot, plan, revisions=revision_findings(view, plan)
            )
            meta = view.meta()
            labels = path_labels(view)
        data, failed = check_data(
            result, levels=levels, codes=set(code or []), compat=compat, fields=fields
        )
        return CommandResult(
            data, meta=meta, exit_code=1 if failed else 0, labels=labels
        )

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


# ---- project doc-caps show / set -------------------------------------------


def _caps_project_id(project: str | None, *, required: bool) -> str | None:
    """The project the switches are read for; None (global only) when none is
    registered and the command does not need one."""
    from expnote.research.registry import open_project

    try:
        return open_project(project).entry.id
    except ResearchError:
        if required or project:
            raise
        return None


def _render_caps(data: dict) -> str:
    lines = []
    for row in data["kinds"]:
        parts = []
        for name in ("annotate", "edit"):
            cell = row[name]
            parts.append(
                f"{name}={'on' if cell['value'] else 'off'} ({cell['source']})"
            )
        lines.append(f"{row['kind']:<12} " + "  ".join(parts))
    if data.get("dryRun"):
        lines.append("dry-run: nothing was written. To apply, run:")
        lines.append(f"  {data['confirmCommand']}")
    return "\n".join(lines)


@doc_caps_app.command("show")
def doc_caps_show(project: ProjectOption = None, as_json: JsonOption = False) -> None:
    """Show each document kind's annotate/edit switch and where it comes from."""
    from expnote.research import doc_capabilities

    def action() -> CommandResult:
        pid = _caps_project_id(project, required=False)
        return CommandResult(doc_capabilities.show(pid), meta=_project_meta(pid, None))

    run_command("project doc-caps show", as_json, action, _render_caps)


@doc_caps_app.command("set")
def doc_caps_set(
    kind: Annotated[
        str,
        typer.Option(
            "--kind", help="plan, evidence, result, analysis or runs_doc."
        ),
    ],
    edit: Annotated[
        str | None, typer.Option("--edit", help="on, off or inherit.")
    ] = None,
    annotate: Annotated[
        str | None, typer.Option("--annotate", help="on, off or inherit.")
    ] = None,
    scope: Annotated[
        str,
        typer.Option(
            "--scope", help="project (this project only) or global (every project)."
        ),
    ] = "project",
    project: ProjectOption = None,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Do it (default: dry run, exit 4). Only in an interactive "
                "terminal, with the kind typed to confirm. Agents never use it.",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Switch annotating or editing of one document kind (the user's act)."""
    from expnote.research import discuss_cli, doc_capabilities

    def action() -> CommandResult:
        if scope not in ("project", "global"):
            raise ResearchError(
                "USAGE_BAD_VALUE", "--scope is project or global", exit_code=2
            )
        edit_value = doc_capabilities.parse_switch(edit)
        annotate_value = doc_capabilities.parse_switch(annotate)
        if edit_value is None and annotate_value is None:
            raise ResearchError(
                "USAGE_MISSING_OPTION",
                "give --edit and/or --annotate (on, off or inherit)",
                exit_code=2,
            )
        if kind not in doc_capabilities.KINDS or kind in doc_capabilities.FIXED_KINDS:
            raise ResearchError(
                "USAGE_BAD_VALUE",
                "--kind is one of "
                + ", ".join(
                    k
                    for k in doc_capabilities.KINDS
                    if k not in doc_capabilities.FIXED_KINDS
                ),
                exit_code=2,
            )
        pid = _caps_project_id(project, required=scope == "project")
        shown = doc_capabilities.show(pid)
        layer = shown["project" if scope == "project" else "global"]
        after = doc_capabilities.apply_change(
            layer, kind, edit=edit_value, annotate=annotate_value
        )
        if not apply:
            return CommandResult(
                {
                    **shown,
                    "scope": scope,
                    "kind": kind,
                    "before": layer,
                    "after": after,
                    "dryRun": True,
                    "confirmCommand": confirm_command(),
                },
                exit_code=4,
                meta=_project_meta(pid, None),
            )
        if not discuss_cli._interactive():
            raise ResearchError(
                "USER_ONLY",
                "the document switches are the user's decision: --apply runs "
                "only in an interactive terminal with a typed confirmation",
                exit_code=5,
                remediation="the user runs this command in their own terminal, "
                "or uses Settings > Project > Documents (or Personal > Defaults) "
                "in the Web UI; an agent only "
                "tells the user which switch to change",
            )
        typed = discuss_cli.prompt_confirmation(
            f"Type the kind ({kind}) to change its switches"
        )
        if typed.strip() != kind:
            raise ResearchError(
                "DOC_CAPS_NOT_CONFIRMED",
                "the typed text does not match the kind; nothing was changed",
                exit_code=5,
                remediation="run it again and type the kind exactly",
            )
        data = doc_capabilities.set_switches(
            scope,
            kind,
            edit=edit_value,
            annotate=annotate_value,
            project_id=pid,
            actor="cli-user",
        )
        return CommandResult(
            {**data, "scope": scope, "kind": kind, "applied": True},
            meta=_project_meta(pid, None),
        )

    run_command("project doc-caps set", as_json, action, _render_caps)


# ---- export landmarks -----------------------------------------------------------


@export_app.command("landmarks")
def export_landmarks(
    project: ProjectOption = None,
    dest: Annotated[
        Path | None,
        typer.Option(
            "--dest",
            help="A dedicated folder for the export (a subfolder of an Obsidian "
            "vault is fine). Refused: the project folder, the figures folder, "
            "expnote's config and data homes, the home folder, a symbolic link.",
        ),
    ] = None,
    pin: Annotated[
        list[str] | None,
        typer.Option(
            "--pin",
            help="Pin an Analysis document or a Runs DOC id (repeatable; "
            "`<workspace>:<id>` when the id repeats). Stored with --apply.",
        ),
    ] = None,
    unpin: Annotated[
        list[str] | None,
        typer.Option("--unpin", help="Unpin it again (repeatable; with --apply)."),
    ] = None,
    include_evidence: Annotated[
        bool, typer.Option("--include-evidence", help="Also export EV notes.")
    ] = False,
    include_superseded: Annotated[
        bool,
        typer.Option(
            "--include-superseded",
            help="Also export draft, superseded and archived PLANs and every RES.",
        ),
    ] = False,
    exported_at: Annotated[
        str | None,
        typer.Option(
            "--exported-at",
            help="The timestamp the files record (default: now); the same state "
            "and timestamp write the same bytes.",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option(
            "--force", help="Overwrite files edited since the last export."
        ),
    ] = False,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Write the files (default: a preview, exit 4)."),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Export the landmarks to Markdown: approved PLANs, confirmed RES, the
    settled METHODOLOGY.md, pinned Analysis and Runs DOC documents and an
    INDEX.md, with relative links and the figures they embed. One-way: nothing
    is read back; a file edited at the destination is skipped (EXPORT_DIVERGED)
    unless --force. `.expnote-export/MANIFEST.json` lists every file."""

    def action() -> CommandResult:
        from expnote.research import landmarks

        return landmarks.run(
            project,
            dest=dest,
            pin=pin,
            unpin=unpin,
            include_evidence=include_evidence,
            include_superseded=include_superseded,
            exported_at=exported_at,
            force=force,
            apply=apply,
        )

    def render(data: dict) -> str:
        from expnote.research import landmarks

        return landmarks.render_text(data)

    run_command("export landmarks", as_json, action, render)


# ---- project mount list / add / remove -------------------------------------


def _render_mounts(data: dict) -> str:
    lines = [
        f"{r['id']:<20} {r['path']}" + (f"  ({r['label']})" if r["label"] else "")
        for r in data["roots"]
    ]
    if not data["roots"]:
        lines.append("no external roots are registered")
    if data.get("dryRun"):
        lines.append("dry-run: nothing was written. To apply, run:")
        lines.append(f"  {data['confirmCommand']}")
    return "\n".join(lines)


def _mount_gate(root_id: str, what: str) -> None:
    """The user's act: an interactive terminal and the root id typed back."""
    from expnote.research import discuss_cli

    if not discuss_cli._interactive():
        raise ResearchError(
            "USER_ONLY",
            "external roots are the user's decision: --apply runs only in an "
            "interactive terminal with a typed confirmation",
            exit_code=5,
            remediation="the user runs this command in their own terminal; an "
            "agent only tells the user which root it needs",
        )
    typed = discuss_cli.prompt_confirmation(f"Type the root id ({root_id}) to {what}")
    if typed.strip() != root_id:
        raise ResearchError(
            "MOUNT_NOT_CONFIRMED",
            "the typed text does not match the root id; nothing was changed",
            exit_code=5,
            remediation="run it again and type the root id exactly",
        )


def _mount_audit(op: str, entry, warnings: list) -> None:
    from expnote.research import external_roots

    try:
        external_roots.audit(
            op,
            {
                "actor": "cli-user",
                "command": f"project mount {op.rsplit('.', 1)[-1]}",
                "root": entry.id,
                "path": str(entry.path),
                "label": entry.label,
            },
        )
    except OSError as error:
        warnings.append(
            {
                "code": "AUDIT_WRITE_FAILED",
                "message": f"the change was saved, but its audit line was not "
                f"written: {error}",
            }
        )


@mount_app.command("list")
def mount_list(as_json: JsonOption = False) -> None:
    """List the registered external roots (read only)."""
    from expnote.research import external_roots

    def action() -> CommandResult:
        return CommandResult(
            {"roots": [r.view() for r in external_roots.load_roots()]}
        )

    run_command("project mount list", as_json, action, _render_mounts)


@mount_app.command("add")
def mount_add(
    root_id: Annotated[
        str,
        typer.Argument(metavar="ROOT_ID", help="A short id: letters, digits, . _ -"),
    ],
    path: Annotated[
        str, typer.Argument(metavar="PATH", help="An absolute directory (no link).")
    ],
    label: Annotated[str, typer.Option("--label", help="A note for people.")] = "",
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Do it (default: dry run, exit 4). Only in an interactive "
            "terminal, with the root id typed to confirm. Agents never use it.",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Register an external root for `file` source references (the user's act)."""
    from expnote.research import external_roots

    def action() -> CommandResult:
        entry = external_roots.plan_add(root_id, path, label)
        current = [r.view() for r in external_roots.load_roots()]
        if not apply:
            return CommandResult(
                {
                    "roots": current,
                    "root": entry.view(),
                    "dryRun": True,
                    "confirmCommand": confirm_command(),
                },
                exit_code=4,
            )
        _mount_gate(entry.id, "register this root")
        saved = external_roots.add_root(root_id, path, label)
        warnings: list = []
        _mount_audit("external-root.add", saved, warnings)
        data = {
            "roots": [r.view() for r in external_roots.load_roots()],
            "root": saved.view(),
            "applied": True,
        }
        return CommandResult(data, warnings=warnings)

    run_command("project mount add", as_json, action, _render_mounts)


@mount_app.command("remove")
def mount_remove(
    root_id: Annotated[str, typer.Argument(metavar="ROOT_ID", help="A registered id.")],
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Do it (default: dry run, exit 4). Only in an interactive "
            "terminal, with the root id typed to confirm. Agents never use it.",
        ),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Forget an external root; its `file` references then read as missing."""
    from expnote.research import external_roots

    def action() -> CommandResult:
        entry = external_roots.find_root(root_id)
        if not apply:
            return CommandResult(
                {
                    "roots": [r.view() for r in external_roots.load_roots()],
                    "root": entry.view(),
                    "dryRun": True,
                    "confirmCommand": confirm_command(),
                },
                exit_code=4,
            )
        _mount_gate(entry.id, "remove this root")
        removed = external_roots.remove_root(root_id)
        warnings: list = []
        _mount_audit("external-root.remove", removed, warnings)
        data = {
            "roots": [r.view() for r in external_roots.load_roots()],
            "root": removed.view(),
            "applied": True,
        }
        return CommandResult(data, warnings=warnings)

    run_command("project mount remove", as_json, action, _render_mounts)

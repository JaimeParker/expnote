"""What the Settings page shows read-only: values the Web UI does not change.

Every row is `{id, value, change}`, where `change` names the CLI command or the
file that changes the value. Values come from the functions the rest of expnote
reads them with. Nothing is written, and no secret is returned: an API key is
only "present or not", a remote URL is the validated one (no credentials), and
a configuration that cannot be read is named by its error code, never quoted.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from expnote import __version__, user_store
from expnote.research import (
    appearance,
    backup,
    doc_capabilities,
    external_roots,
    semantic,
    templates,
    themes,
    webdav,
)
from expnote.research.annotation_store import store_path
from expnote.research.discuss_web import _preview_store
from expnote.research.discussions import signature_setting
from expnote.research.errors import ResearchError
from expnote.research.methodology_export import export_dir
from expnote.research.registry import (
    load_registry,
    open_project,
    registry_path,
    select_entry,
)
from expnote.research.storage_paths import document_dir
from expnote.run_media.roots import load_roots as load_media_roots
from expnote.run_media.roots import roots_path as media_roots_path
from expnote.workspace import config_home, data_home, list_workspaces


def _row(ident: str, value, *, command: str | None = None, file=None, **extra) -> dict:
    change = None
    if command:
        change = {"command": command}
    elif file:
        change = {"file": str(file)}
    return {"id": ident, "value": value, "change": change, **extra}


def _failed(error: ResearchError) -> dict:
    return {"rows": [], "error": error.code}


def _project(entry) -> tuple[dict, object]:
    """`(section, context)`; the context is None when the project cannot be opened."""
    ident = shlex.quote(entry.id)
    registry = registry_path().parent / "projects.toml"
    try:
        context, error = open_project(entry.id), None
    except ResearchError as raised:
        context, error = None, raised.code
    resolved = context.resolved if context else None
    discussions = None
    if context:
        discussions = str(document_dir(resolved, context.profile, "discuss"))
    workspaces = [str(name) for name in entry.workspaces]
    move = f"expnote project storage {ident}"
    move += " --ev <vault|research> --res <vault|research>"
    if entry.detached:
        move = None
    rows = [
        _row("id", entry.id, file=registry),
        _row("name", entry.name, file=registry),
        _row("contentRoot", entry.vault_root, file=registry)
        if entry.detached
        else _row(
            "vaultRoot",
            str(resolved.vault_root) if resolved else entry.vault_root,
            command=f"expnote project rebind {ident} --vault-root <path>",
        ),
        _row(
            "projectDir",
            str(resolved.project_dir) if resolved else entry.project_dir,
            file=registry,
        ),
        _row(
            "materialDir",
            str(resolved.material_dir) if resolved else None,
            command=f"expnote project migrate-layout {ident}",
        ),
        _row(
            "discussionsRoot",
            discussions,
            command=f"expnote discuss root --set <dir> --project {ident} --apply",
        ),
        _row(
            "layout", entry.layout, command=f"expnote project migrate-layout {ident}"
        ),
        _row(
            "carrier",
            entry.carrier,
            command=f"expnote project carrier --project {ident} --to sqlite",
        ),
        _row("evidenceStorage", entry.storage("ev"), command=move),
        _row("resultStorage", entry.storage("res"), command=move),
        _row(
            "profileNote",
            str(resolved.profile_note) if resolved else entry.profile_note,
            file=resolved.profile_note if resolved else entry.profile_note,
        ),
        _row("workspaces", workspaces, file=registry),
        _row("quietWindowSeconds", entry.quiet_window_seconds, file=registry),
    ]
    section = {
        "id": entry.id,
        "name": entry.name,
        "available": context is not None,
        "rows": rows,
    }
    if error:
        section["error"] = error
    return section, context


def _agents(entry, context) -> dict:
    command = (
        "expnote discuss signatures --set <name> "
        f"--project {shlex.quote(entry.id)} --apply"
    )
    try:
        with _preview_store(entry.id) as store:
            values, source = signature_setting(context, store)
    except ResearchError as error:
        return _failed(error)
    return {
        "rows": [_row("signatures", list(values), command=command, source=source)]
    }


def _sources(entry, context) -> dict:
    section: dict = {"rows": []}
    rows = section["rows"]
    if context:
        ident = shlex.quote(entry.id)
        rows.append(
            _row(
                "discussionsRoot",
                str(document_dir(context.resolved, context.profile, "discuss")),
                command=f"expnote discuss root --set <dir> --project {ident} --apply",
            )
        )
        try:
            with _preview_store(entry.id) as store:
                directory = export_dir(store)
            rows.append(
                _row(
                    "exportDir",
                    directory,
                    command=f"expnote discuss export-dir --set <dir> "
                    f"--project {ident} --apply",
                )
            )
        except ResearchError as error:
            section["error"] = error.code
    add = "expnote project mount add <id> <dir> --apply"
    try:
        found = [
            f"{root.id}: {root.path}" + (f" ({root.label})" if root.label else "")
            for root in external_roots.load_roots()
        ]
        rows.append(_row("externalRoots", found, command=add))
    except ResearchError as error:
        section["error"] = error.code
    rows.append(
        _row(
            "mediaRoots",
            [str(path) for path in load_media_roots()],
            command="expnote run-media add-root <dir>",
        )
    )
    return section


def _semantic(entry) -> dict:
    path = semantic.config_path()
    try:
        cfg = semantic.resolve_config()
    except ResearchError as error:
        return _failed(error)
    info = semantic.read_index(entry.id) if entry else None
    build = "expnote index semantic build"
    if entry:
        build += f" --project {shlex.quote(entry.id)}"
    rows = [
        _row("enabled", cfg.enabled, file=path),
        _row("provider", cfg.provider, file=path),
        _row("model", cfg.model or None, file=path),
        _row("keyPresent", bool(cfg.api_key), file=path),
    ]
    if entry:
        rows += [
            _row("indexBuilt", info is not None, command=build),
            _row("indexChunks", info.chunks if info else 0, command=build),
            _row("indexBuiltAt", info.meta.get("built_at") if info else None,
                 command=build),
            _row("indexCompatible",
                 semantic.compatible(info, cfg) if info else None, command=build),
        ]  # fmt: skip
    return {"rows": rows}


def _backup() -> dict:
    command = "expnote backup remote set https://HOST/PATH/ --username USER"
    try:
        config = webdav.load_config(required=False)
        state = backup.load_state(config) if config else None
    except ResearchError as error:
        return _failed(error)
    state = state or {}
    return {
        "rows": [
            _row("url", config.url if config else None, command=command),
            _row(
                "prefix", (config.prefix or None) if config else None, command=command
            ),
            _row("lastSyncedAt", state.get("lastSyncedAt"),
                 command="expnote backup push"),
            _row("lastSyncedRevision", state.get("lastSyncedRevision"),
                 command="expnote backup pull"),
        ]  # fmt: skip
    }


def _about(registry) -> dict:
    active = next((row["name"] for row in list_workspaces() if row["active"]), None)
    return {
        "rows": [
            _row("version", __version__),
            _row("configHome", str(config_home()), file="$EXPNOTE_CONFIG_HOME"),
            _row("dataHome", str(data_home()), file="$EXPNOTE_DATA_HOME"),
            _row(
                "activeProject",
                registry.active_project,
                command="expnote project use <id>",
            ),
            _row("activeWorkspace", active, command="expnote workspace use <name>"),
            _row("diagnostics", "expnote doctor", command="expnote doctor"),
        ]
    }


def _storage(entry, context) -> dict[str, list[str]]:
    """Where each section's values are stored, by section id."""
    config = config_home()
    layout = str(config / appearance.FILENAME)
    theme = str(config / themes.THEME_FILE)
    projects = str(registry_path().parent / "projects.toml")
    found = {
        "general": [layout],
        "appearance": [layout, theme],
        "typography": [layout],
        "avatars": [str(user_store.path())],
        "defaults": [
            str(doc_capabilities.global_path()),
            str(config / templates.GLOBAL_DIR),
        ],
        "semantic-search": [str(semantic.config_path())],
        "backup": [str(webdav.config_path())],
        "custom-css": [str(config / themes.CUSTOM_CSS_FILE), theme],
        "sources": [str(external_roots.roots_path()), str(media_roots_path())],
    }
    if entry:
        database = str(store_path(entry.id))
        found["overview"] = [projects]
        found["documents"] = [database]
        found["agents"] = [database]
        found["sources"] = [database, projects, *found["sources"]]
    if context:
        try:
            project = templates.ProjectTemplates(context)
            found["templates"] = [str(project.root), str(project.selection_path)]
        except ResearchError:
            pass  # the Templates section reports what is wrong with them
    return found


def read(project_id: str | None = None) -> dict:
    """The page's data for `project_id`, else the active project, else none."""
    registry = load_registry()
    entry = None
    if project_id or registry.active_project in registry.projects:
        entry = select_entry(registry, project_id)
    project, context = _project(entry) if entry else (None, None)
    agents = None
    if entry:
        agents = (
            _agents(entry, context)
            if context
            else {"rows": [], "error": project["error"]}
        )
    return {
        "about": _about(registry),
        "agents": agents,
        "backup": _backup(),
        "home": str(Path.home()),
        "project": project,
        "semantic": _semantic(entry),
        "sources": _sources(entry, context),
        "storage": _storage(entry, context),
    }

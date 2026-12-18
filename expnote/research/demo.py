"""The built-in sample project: materialize, reset, remove and open it.

The assets live in readable package data (``demo-data/<sample>/``): a vault with
the authored notes, a figure, a methodology-bundle export and the run-registry
seed. Every command writes only inside the sample's own root and the expnote
homes; nothing is taken from a user's project.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from expnote.path_guard import (
    PathGuardError,
    is_under,
    refuse_internal_homes,
    resolve_within,
)
from expnote.research.envelope import CommandResult, run_command
from expnote.research.errors import ResearchError

MARKER_FILE = ".expnote-demo.json"
METADATA_FILE = "demo.json"
ASSETS_DIR = "demo-data"
ACTIVE = "expnote demo init"

sample_app = typer.Typer(
    help="Built-in sample project (TRPO to PPO): init, reset, remove, open.",
    epilog=(
        "`expnote demo init` materializes the sample under the data home; "
        "`expnote demo open` materializes and registers the sample if needed, "
        "then starts the Web UI on it; `expnote demo reset` rebuilds it and "
        "`expnote demo remove` deletes it. The research commands need the "
        "research extra: pip install 'expnote[research]'. Set "
        "EXPNOTE_NO_BROWSER=1 to keep `demo open` / `web --demo` from "
        "opening a browser."
    ),
)

JsonOption = Annotated[bool, typer.Option("--json", help="Print the JSON envelope.")]


def assets_root() -> Path:
    return Path(__file__).parent / ASSETS_DIR / "trpo-to-ppo"


def metadata() -> dict:
    return json.loads((assets_root() / METADATA_FILE).read_text(encoding="utf-8"))


def default_root() -> Path:
    from expnote.workspace import data_home

    return data_home() / "demos" / "trpo-to-ppo"


def _usage(message: str, code: str) -> ResearchError:
    return ResearchError(code, message, exit_code=2)


def _require_pyyaml() -> None:
    try:
        import yaml  # noqa: F401
    except ModuleNotFoundError:
        raise ResearchError(
            "ENV_MISSING_DEPENDENCY",
            "PyYAML is required for the built-in research sample",
            exit_code=6,
            remediation='install the research extra: pip install "expnote[research]"',
        ) from None


def _read_marker(root: Path) -> dict | None:
    path = root / MARKER_FILE
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _usage(
            f"{path} is not a readable marker", "DEMO_MARKER_INVALID"
        ) from None


def _write_marker(root: Path, payload: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    (root / MARKER_FILE).write_text(text, encoding="utf-8")


def _paths(root: Path, meta: dict) -> dict:
    vault = root / meta["vaultRel"]
    return {
        "root": root,
        "vault": vault,
        "projectDir": vault / meta["projectDirRel"],
        "imagesDir": vault / meta["imagesDirRel"],
        "profile": vault / meta["profileRel"],
        "decisions": vault / meta["decisionsRel"],
        "bundle": root / meta["methodologyBundleRel"],
    }


def _copy_tree(source: Path, target: Path) -> None:
    for path in sorted(source.rglob("*")):
        if path.is_dir():
            continue
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)


def _unexpected_entries(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.name != MARKER_FILE)


def _registered_project(project_id: str) -> dict | None:
    from expnote.research.registry import load_registry

    entry = load_registry().projects.get(project_id)
    return None if entry is None else {
        "projectDir": entry.project_dir,
        "vaultRoot": entry.vault_root,
        "workspace": entry.workspaces[0] if entry.workspaces else None,
    }


def _refuse_registered_elsewhere(root: Path, project_id: str) -> None:
    entry = _registered_project(project_id)
    if entry is None:
        return
    if Path(entry["vaultRoot"]).resolve() != (root / "vault").resolve():
        raise ResearchError(
            "PROJECT_ID_TAKEN",
            f"project id {project_id!r} is already registered for "
            f"{entry['projectDir']}; the sample never overwrites a project",
            exit_code=5,
            remediation=f"choose another --dir, or move that project first ({ACTIVE})",
        )


def _refuse_inside_vault(root: Path, meta: dict) -> None:
    from expnote.workspace import ProjectionDisabled, research_vault_overlapping

    own = (root / meta["vaultRel"]).resolve()
    ancestors = [root, *root.parents]
    for candidate in ancestors:
        if (candidate / ".obsidian").is_dir() and candidate.resolve() != own:
            raise ResearchError(
                "DEMO_PATH_IN_VAULT",
                f"{root} lies inside the Obsidian vault {candidate}",
                exit_code=2,
                remediation=f"pass --dir outside the vault ({ACTIVE} --dir PATH)",
            )
    try:
        overlap = research_vault_overlapping(root)
    except ProjectionDisabled as error:
        raise ResearchError(
            "REGISTRY_INVALID",
            str(error),
            exit_code=6,
            remediation="repair projects.toml",
        ) from None
    if not overlap:
        return
    if Path(overlap).resolve() == own:
        return  # the sample's own vault from an interrupted run
    raise ResearchError(
        "DEMO_PATH_IN_VAULT",
        f"{root} lies inside research vault {overlap}",
        exit_code=2,
        remediation=f"pass --dir outside the vault ({ACTIVE} --dir PATH)",
    )


def _seed_workspace(assets: Path, seed: dict, workspace_dir: Path) -> dict:
    from expnote import doc_links
    from expnote.db import append_event, init_store, now_iso, transaction
    from expnote.rigs import store as rigs

    init_store(
        workspace_dir,
        state_dir=workspace_dir,
        notes_dir=seed["notesDir"],
        index_path="index.md",
        project=seed["project"],
    )
    stamp = now_iso()
    topic_ids = {topic["title"]: topic["id"] for topic in seed["topics"]}
    with transaction(workspace_dir, state_dir=workspace_dir) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO collections("
            "id, title, summary, created_at, updated_at) VALUES(?,?,?,?,?)",
            (
                seed["collection"]["id"],
                seed["collection"]["title"],
                seed["collection"]["summary"],
                stamp,
                stamp,
            ),
        )
        for topic in seed["topics"]:
            conn.execute(
                "INSERT OR REPLACE INTO topics(id, collection_id, title, summary, "
                "template, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (
                    topic["id"],
                    seed["collection"]["id"],
                    topic["title"],
                    topic["summary"],
                    topic.get("template"),
                    stamp,
                    stamp,
                ),
            )
        for run in seed["runs"]:
            conn.execute(
                "INSERT OR REPLACE INTO runs(id, topic_id, purpose, relation, result, "
                "status, started_at, updated_at, analysis, metadata_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    run["id"],
                    topic_ids[run["topic"]],
                    run["purpose"],
                    run["relation"],
                    run["result"],
                    run["status"],
                    stamp,
                    stamp,
                    run["analysis"],
                    json.dumps(run["metadata"], ensure_ascii=False, sort_keys=True),
                ),
            )
            for artifact in run.get("artifacts", []):
                source = assets / seed["runFiles"] / Path(artifact["uri"]).name
                data = source.read_bytes()
                conn.execute(
                    "INSERT OR REPLACE INTO artifacts(id, run_id, kind, uri, note, "
                    "created_at, sha256, size_bytes, metadata_json) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        artifact["id"],
                        run["id"],
                        artifact["kind"],
                        artifact["uri"],
                        artifact["note"],
                        stamp,
                        hashlib.sha256(data).hexdigest(),
                        len(data),
                        json.dumps(
                            artifact.get("metadata", {}), sort_keys=True
                        ),
                    ),
                )
        for rig in seed.get("rigs", []):
            for number, revision in enumerate(rig["revisions"], start=1):
                if number == 1:
                    rigs.add_rig(
                        conn,
                        rig["id"],
                        title=rig["title"],
                        summary=rig["summary"],
                        content=revision["content"],
                        note=revision["note"],
                    )
                else:
                    rigs.revise_rig(
                        conn,
                        rig["id"],
                        content=revision["content"],
                        note=revision["note"],
                    )
        for doc in seed["docs"]:
            body = (assets / doc["body"]).read_text(encoding="utf-8")
            conn.execute(
                "INSERT OR REPLACE INTO docs(id, collection_id, title, body, "
                "metadata_json, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (doc["id"], doc["collection"], doc["title"], body, "{}", stamp, stamp),
            )
            for position, run_id in enumerate(doc["runs"]):
                conn.execute(
                    "INSERT OR REPLACE INTO doc_runs(id, doc_id, run_id, position, "
                    "role, note, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        f"docrun-{doc['id']}-{run_id}",
                        doc["id"],
                        run_id,
                        position,
                        "",
                        "",
                        stamp,
                        stamp,
                    ),
                )
        for benchmark in seed["benchmarks"]:
            conn.execute(
                "INSERT OR REPLACE INTO benchmarks(id, title, summary, created_at, "
                "updated_at) VALUES(?,?,?,?,?)",
                (
                    benchmark["id"],
                    benchmark["title"],
                    benchmark["summary"],
                    stamp,
                    stamp,
                ),
            )
            tasks, algos = {}, {}
            for position, title in enumerate(benchmark["tasks"], start=1):
                task_id = f"benchtask-{benchmark['id']}-{position}"
                tasks[title] = task_id
                conn.execute(
                    "INSERT OR REPLACE INTO benchmark_tasks(id, benchmark_id, title, "
                    "position, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (task_id, benchmark["id"], title, position, stamp, stamp),
                )
            for position, title in enumerate(benchmark["algos"], start=1):
                algo_id = f"benchalgo-{benchmark['id']}-{position}"
                algos[title] = algo_id
                conn.execute(
                    "INSERT OR REPLACE INTO benchmark_algos(id, benchmark_id, title, "
                    "position, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (algo_id, benchmark["id"], title, position, stamp, stamp),
                )
            for cell in benchmark["cells"]:
                task_id, algo_id = tasks[cell["task"]], algos[cell["algo"]]
                conn.execute(
                    "INSERT OR REPLACE INTO benchmark_cells(id, benchmark_id, task_id, "
                    "algo_id, run_id, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                    (
                        f"benchcell-{benchmark['id']}-{task_id}-{algo_id}",
                        benchmark["id"],
                        task_id,
                        algo_id,
                        cell["runId"],
                        stamp,
                        stamp,
                    ),
                )
        # The seed writes rows directly: bring the document links up to date.
        doc_links.rebuild_all(conn)
    if seed.get("runFiles") and assets.joinpath(seed["runFiles"]).is_dir():
        _copy_tree(assets / seed["runFiles"], workspace_dir / seed["runFiles"])
    doc_assets = workspace_dir / "doc-assets"
    if seed.get("docAssets") and assets.joinpath("doc-assets").is_dir():
        _copy_tree(assets / "doc-assets", doc_assets)
    append_event(
        workspace_dir,
        "demo.seed",
        {
            "workspace": seed["workspace"],
            "runs": [run["id"] for run in seed["runs"]],
            "docs": [doc["id"] for doc in seed["docs"]],
            "benchmarks": [item["id"] for item in seed["benchmarks"]],
            "rigs": [rig["id"] for rig in seed.get("rigs", [])],
        },
        state_dir=workspace_dir,
    )
    return {"workspaceDir": str(workspace_dir)}


def _sync_annotations_export(meta: dict) -> None:
    """Regenerate the bundled annotations backup from the restored store.

    Bootstrap only: the file was just copied from the sample bundle and no
    user edit can have happened yet, so forcing the sync cannot mask a
    genuine external edit. It records the export hash that the first
    applied methodology write checks against, instead of leaving the
    bundled bytes looking diverged.
    """
    from expnote.research import annotation_export, discussions
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.registry import open_project
    from expnote.research.writeback import WriteContext

    context = open_project(meta["id"])
    ctx = WriteContext.for_project(context)
    target = discussions.annotations_export_path(context)
    with AnnotationStore.open(meta["id"]) as store:
        annotation_export.sync_export(
            store, ctx, target, command="demo init", force=True
        )


def _restore_decisions(paths: dict, meta: dict) -> int:
    from expnote.research.decision_export import (
        parse_export,
        restore_rows,
        sync_export,
        target_for,
    )
    from expnote.research.decision_store import DecisionStore
    from expnote.research.registry import open_project
    from expnote.research.writeback import WriteContext

    rows, events = parse_export(paths["decisions"].read_bytes())
    context = open_project(meta["id"])
    with DecisionStore.open(meta["id"]) as store:
        with store.transaction():
            restore_rows(store, rows, events, replace=False)
        sync_export(
            store,
            WriteContext.for_project(context),
            target_for(context),
            command="demo init",
        )
    return len(rows)


def _restore_methodology(paths: dict, meta: dict) -> dict:
    from expnote.research.methodology_export import apply_restore, plan_restore
    from expnote.research.registry import open_project

    context = open_project(meta["id"])
    plan = plan_restore(
        meta["id"],
        str(paths["bundle"]),
        plan_regex=context.profile.plan_id_regex,
    )
    apply_restore(plan)
    return plan["counts"]


def _audit(command: str, payload: dict) -> None:
    from expnote.research.registry import open_project
    from expnote.research.writeback import WriteContext, _append_audit

    try:
        context = open_project(metadata()["id"])
    except ResearchError:
        return
    _append_audit(WriteContext.for_project(context), {"command": command, **payload})


def _init_payload(
    root: Path,
    paths: dict,
    meta: dict,
    workspace_dir: str,
    *,
    already_initialized: bool,
    decisions_count: int | None = None,
    methodology_counts: dict | None = None,
    notes_count: int | None = None,
) -> dict:
    return {
        "alreadyInitialized": already_initialized,
        "initialized": not already_initialized,
        "project": meta["id"],
        "name": meta["name"],
        "root": str(root),
        "vault": str(paths["vault"]),
        "projectDir": str(paths["projectDir"]),
        "imagesDir": str(paths["imagesDir"]),
        "profile": str(paths["profile"]),
        "decisionsPath": str(paths["decisions"]),
        "bundle": str(paths["bundle"]),
        "workspace": meta["workspace"],
        "workspaceDir": workspace_dir,
        "counts": {
            "decisions": decisions_count,
            "methodology": methodology_counts,
            "notes": notes_count,
        },
        "nextCommands": [
            f"expnote check --project {meta['id']}",
            "expnote web --demo",
        ],
    }


def _already_initialized(root: Path, meta: dict) -> bool:
    marker = _read_marker(root)
    if (
        marker is None
        or marker.get("id") != meta["id"]
        or not marker.get("complete", True)
    ):
        return False
    paths = _paths(root, meta)
    entry = _registered_project(meta["id"])
    if entry is None:
        return False
    return (
        Path(entry["projectDir"]).resolve() == paths["projectDir"].resolve()
        and Path(entry["vaultRoot"]).resolve() == paths["vault"].resolve()
        and paths["profile"].is_file()
    )


def materialize(root: Path | None = None) -> dict:
    """Write the sample under ``root`` (the default demo dir) once."""
    _require_pyyaml()
    meta = metadata()
    root = (root or default_root()).expanduser().absolute()
    if root.exists() and not root.is_dir():
        raise _usage(f"{root} is not a directory", "USAGE_BAD_PATH")
    try:
        _clear_of_homes(root)
    except PathGuardError as error:
        raise _usage(str(error), "USAGE_BAD_PATH") from None
    paths = _paths(root, meta)
    assets = assets_root()
    seed = json.loads((assets / meta["workspaceRel"]).read_text(encoding="utf-8"))
    target_workspace_dir = str(default_workspace_dir_for(seed))
    if _already_initialized(root, meta):
        marker = _read_marker(root) or {}
        return _init_payload(
            root,
            paths,
            meta,
            marker.get("workspaceDir", target_workspace_dir),
            already_initialized=True,
        )
    _refuse_inside_vault(root, meta)
    _refuse_registered_elsewhere(root, meta["id"])
    marker = _read_marker(root)
    if marker is not None:
        if marker.get("id") != meta["id"]:
            raise _usage(
                f"{root} holds a different sample ({marker.get('id')!r})",
                "DEMO_DIR_NOT_EMPTY",
            )
        if not marker.get("complete", True):
            remove(root)
    entries = _unexpected_entries(root)
    if entries:
        raise ResearchError(
            "DEMO_DIR_NOT_EMPTY",
            f"{root} is not empty ({', '.join(entries[:4])})",
            exit_code=5,
            remediation=f"choose an empty --dir for the sample ({ACTIVE} --dir PATH)",
        )
    from expnote.research.writeback import project_state_dir

    marker_payload = {
        "id": meta["id"],
        "name": meta["name"],
        "version": meta["version"],
        "complete": False,
        "root": str(root),
        "vaultRoot": str(paths["vault"]),
        "projectDir": str(paths["projectDir"]),
        "workspace": meta["workspace"],
        "workspaceDir": target_workspace_dir,
        "initializedAt": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }
    _write_marker(root, marker_payload)
    vault_assets = assets / meta["vaultRel"]
    if vault_assets.is_dir():
        _copy_tree(vault_assets, paths["vault"])
    _copy_tree(assets / meta["imagesRel"], paths["imagesDir"])
    _copy_tree(assets / meta["methodologyBundleRel"], paths["bundle"])

    from expnote.research.project_init import project_init

    project_init(
        project_dir=paths["projectDir"],
        project_id=meta["id"],
        name=meta["name"],
        vault_root=paths["vault"],
        images_dir=paths["imagesDir"],
        profile_note=paths["profile"],
        workspaces=[meta["workspace"]],
        apply=True,
        layout=meta.get("layout", "vault"),
    )

    workspace_dir = _seed_workspace(assets, seed, Path(target_workspace_dir))
    from expnote.workspace import write_workspace_config

    write_workspace_config(
        workspace=meta["workspace"],
        workspace_dir=Path(workspace_dir["workspaceDir"]),
        set_active=False,
    )
    # The bundle restore refuses a store that already holds rows, and the
    # decision restore adds its review flags to that same store: order matters.
    counts = _restore_methodology(paths, meta)
    decisions = _restore_decisions(paths, meta)
    _sync_annotations_export(meta)

    from expnote.research.index import refresh_index
    from expnote.research.registry import open_project

    stats = refresh_index(open_project(meta["id"]))
    marker_payload["complete"] = True
    marker_payload["workspaceDir"] = workspace_dir["workspaceDir"]
    _write_marker(root, marker_payload)
    state = project_state_dir(meta["id"])
    state.mkdir(parents=True, exist_ok=True)
    (state / MARKER_FILE).write_text(
        json.dumps(marker_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    _audit(
        "demo init",
        {"op": "materialize", "root": str(root), "decisions": decisions},
    )
    return _init_payload(
        root,
        paths,
        meta,
        workspace_dir["workspaceDir"],
        already_initialized=False,
        decisions_count=decisions,
        methodology_counts=counts,
        notes_count=stats.notes,
    )


def materialize_or_exit(directory: Path | None = None) -> dict:
    """Run ``materialize`` for plain Typer commands without leaking tracebacks."""
    try:
        return materialize(directory)
    except ResearchError as error:
        typer.echo(f"{error.code}: {error.message}", err=True)
        if error.remediation:
            typer.echo(f"hint: {error.remediation}", err=True)
        raise typer.Exit(error.exit_code) from None


def default_workspace_dir_for(seed: dict) -> Path:
    from expnote.workspace import default_workspace_dir

    return default_workspace_dir(seed["workspace"])


def _refuse_target(target: Path, why: str) -> ResearchError:
    return ResearchError(
        "DEMO_MARKER_MISMATCH",
        f"refusing to delete {target}: {why}",
        exit_code=5,
        remediation="the sample marker names a path the sample does not own",
    )


def _clear_of_homes(root: Path) -> None:
    """`root` must not hold, sit in or equal an expnote home directory.

    The sample's own default place, `<data home>/demos`, is the one exception
    (it is inside the data home by design).
    """
    from expnote.workspace import data_home

    if is_under(root.resolve(), (data_home() / "demos").resolve()):
        return
    refuse_internal_homes(root)


def _remove_paths(marker: dict, root: Path, meta: dict) -> list[Path]:
    """The directories `remove` may delete, each resolved and checked first.

    The marker is a file in a user-chosen directory, so nothing in it is
    trusted. The sample workspace is derived from trusted metadata (the data
    home and the packaged workspace name), and the marker's `workspaceDir`
    must name exactly that directory; any other value is refused before
    anything is deleted. No target may be a symbolic link or hold a home.
    """
    from expnote.research.writeback import project_state_dir
    from expnote.workspace import data_home, default_workspace_dir

    data = data_home().resolve()
    if root.is_symlink():
        raise _refuse_target(root, "it is a symbolic link")
    try:
        _clear_of_homes(root)
    except PathGuardError as error:
        raise _refuse_target(root, str(error)) from None
    targets = [root]
    state = project_state_dir(meta["id"])
    try:
        targets.append(resolve_within(data, state.relative_to(data_home())))
    except (ValueError, PathGuardError):
        raise _refuse_target(state, "it is not inside the data home") from None
    expected_lexical = default_workspace_dir(meta["workspace"])
    try:
        expected = resolve_within(data, expected_lexical.relative_to(data_home()))
    except (ValueError, PathGuardError) as error:
        raise _refuse_target(expected_lexical, str(error)) from None
    declared_text = marker.get("workspaceDir")
    declared = None
    if isinstance(declared_text, str) and declared_text:
        declared = Path(declared_text).expanduser()
    if declared is None or not declared.is_absolute():
        mismatch = True
    else:
        try:
            resolved_declared = resolve_within(data_home(), declared)
        except PathGuardError:
            mismatch = True
        else:
            mismatch = resolved_declared != expected
    if mismatch:
        raise _refuse_target(
            declared_text,
            f"the sample's workspace is {expected}, and the marker names another path",
        )
    real_root = root.resolve()
    if is_under(real_root, expected) or is_under(expected, real_root):
        raise _refuse_target(expected, "it overlaps the sample directory")
    targets.append(expected)
    return targets


def _unregister(meta: dict) -> None:
    from expnote.research.registry import load_registry, save_registry
    from expnote.workspace import _read_registry, _write_registry

    registry = load_registry()
    if meta["id"] in registry.projects:
        registry.projects.pop(meta["id"])
        if registry.active_project == meta["id"]:
            registry.active_project = None
        save_registry(registry)
    settings = _read_registry()
    key = f"workspace.{meta['workspace']}.dir"
    changed = settings.pop(key, None) is not None
    if settings.get("active_workspace") == meta["workspace"]:
        settings.pop("active_workspace")
        changed = True
    if changed:
        _write_registry(settings)


def remove(root: Path | None = None) -> dict:
    """Delete the sample, but only when both the marker and the registry match."""
    meta = metadata()
    root = (root or default_root()).expanduser().absolute()
    marker = _read_marker(root)
    if marker is None:
        raise ResearchError(
            "DEMO_NOT_FOUND",
            f"no sample is initialized at {root}",
            exit_code=3,
            remediation=f"initialize it first: {ACTIVE} --dir PATH",
        )
    if marker.get("id") != meta["id"]:
        raise ResearchError(
            "DEMO_MARKER_MISMATCH",
            f"{root / MARKER_FILE} names sample {marker.get('id')!r}",
            exit_code=5,
            remediation="refusing to delete a directory this sample does not own",
        )
    paths = _paths(root, meta)
    entry = _registered_project(meta["id"])
    if entry is not None and (
        Path(entry["projectDir"]).resolve() != paths["projectDir"].resolve()
        or Path(marker.get("projectDir", "")).resolve()
        != paths["projectDir"].resolve()
    ):
        raise ResearchError(
            "DEMO_MARKER_MISMATCH",
            "the marker and the registered project disagree; refusing to delete",
            exit_code=5,
        )
    workspace_dir = Path(str(marker.get("workspaceDir", "")))
    for target in _remove_paths(marker, root, meta):
        if target.exists():
            shutil.rmtree(target)
    _unregister(meta)
    return {
        "removed": True,
        "project": meta["id"],
        "root": str(root),
        "workspace": meta["workspace"],
        "workspaceDir": str(workspace_dir),
    }


def _render(data: dict) -> str:
    if data.get("alreadyInitialized"):
        return f"sample already initialized at {data['root']}"
    if data.get("removed"):
        return f"sample removed: {data['root']}"
    return "\n".join(
        [
            f"sample ready: {data['root']}",
            f"project: {data['project']}  workspace: {data['workspace']}",
            "next: " + " ; ".join(data["nextCommands"]),
        ]
    )


@sample_app.command("init")
def command_init(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Where the sample lives (default: the data home)."),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Write the built-in sample project and register it."""

    def action() -> CommandResult:
        return CommandResult(
            materialize(directory), meta={"project": metadata()["id"]}
        )

    run_command("demo init", as_json, action, _render)


@sample_app.command("reset")
def command_reset(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Where the sample lives (default: the data home)."),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Delete the sample and write it again from the package assets."""

    def action() -> CommandResult:
        root = (directory or default_root()).expanduser().absolute()
        removed = None
        if _read_marker(root) is not None:
            removed = remove(root)
        data = materialize(root)
        data["removed"] = removed
        return CommandResult(data, meta={"project": metadata()["id"]})

    run_command("demo reset", as_json, action, _render)


@sample_app.command("remove")
def command_remove(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Where the sample lives (default: the data home)."),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Delete the sample, its state and its registrations."""

    def action() -> CommandResult:
        return CommandResult(remove(directory), meta={"project": metadata()["id"]})

    run_command("demo remove", as_json, action, _render)


@sample_app.command("open")
def command_open(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Where the sample lives (default: the data home)."),
    ] = None,
    host: Annotated[str, typer.Option(help="Server host.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Server port.")] = 8765,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the UI in a browser.")
    ] = True,
) -> None:
    """Initialize the sample if needed, register it, then serve the Web UI.

    Set EXPNOTE_NO_BROWSER=1 to skip opening a browser. Needs the research
    extra: pip install 'expnote[research]'.
    """
    import uvicorn

    from expnote.web import create_app
    from expnote.workspace import resolve_workspace

    data = materialize_or_exit(directory)
    meta = metadata()
    ctx = resolve_workspace(workspace=meta["workspace"])
    app_obj = create_app(ctx.root, state_dir=ctx.workspace_dir, research=True)
    url_host = "localhost" if host in {"127.0.0.1", "0.0.0.0"} else host
    url = f"http://{url_host}:{port}"
    typer.echo(
        f"expnote demo: {url} (runs) | {url}/research/ (methodology & plans)"
    )
    if data.get("alreadyInitialized"):
        typer.echo("the sample was already initialized")
    if open_browser and os.environ.get("EXPNOTE_NO_BROWSER") != "1":
        import webbrowser

        webbrowser.open(url)
    uvicorn.run(app_obj, host=host, port=port, log_level="info")

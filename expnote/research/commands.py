"""Read-only research commands: reindex, search, plan/decision/exec/ev/res/deviation
lists and shows, plan bundle, todo, next, doctor, guide research."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from expnote.research import adopt, entities
from expnote.research.bundle import (
    ALL_SECTIONS,
    DEFAULT_MAX_BYTES,
    build_bundle,
    byte_size,
    fit_sections,
    parse_sections,
    spill_path,
    write_spill,
)
from expnote.research.doctor import doctor_data, run_doctor
from expnote.research.doctor_writes import run_doctor_writes
from expnote.research.entities import paginate
from expnote.research.envelope import (
    CommandResult,
    run_command,
    select_fields,
    success_envelope,
)
from expnote.research.errors import ResearchError
from expnote.research.guide import RESEARCH_GUIDE, render_research_guide
from expnote.research.home import plan_rows
from expnote.research.index import refresh_index
from expnote.research.plan_ids import path_labels
from expnote.research.registry import open_project
from expnote.research.search import SearchFilters, search_notes
from expnote.research.todos import (
    all_todos,
    filter_todos,
    next_steps,
)
from expnote.research.view import ProjectView, open_view

JsonOption = Annotated[bool, typer.Option("--json", help="Print the JSON envelope.")]
DecisionScopeOption = Annotated[
    str | None, typer.Option("--scope", help="Decision scope: research or engineering.")
]
ContextScopeOption = Annotated[
    str | None,
    typer.Option(
        "--decision-scope", help="Decisions to include: research or engineering."
    ),
]

ProjectOption = Annotated[
    str | None, typer.Option("--project", help="Project id (default: active project).")
]
NoRefreshOption = Annotated[
    bool, typer.Option("--no-refresh", help="Read the index as it is.")
]
FieldsOption = Annotated[
    str | None, typer.Option("--fields", help="Comma list of item keys to print.")
]
LimitOption = Annotated[int, typer.Option("--limit", min=1, help="Items per page.")]
CursorOption = Annotated[
    str | None, typer.Option("--cursor", help="Continue from meta.nextCursor.")
]

index_app = typer.Typer(
    help="Derived search indexes (rebuildable caches, never backed up): "
    "`index semantic build|stats|clear|eval`.",
)
semantic_app = typer.Typer(
    help="Optional semantic (embedding) search: build, stats, clear, eval. Off until "
    "`enabled = true` in semantic.toml; see `expnote search --mode`.",
    epilog="API keys come from the environment (EXPNOTE_EMBEDDING_API_KEY, or "
    "the variable `api_key_env` names) and are never printed or stored. "
    "`build --dry-run` shows what would be embedded without any request.",
)
index_app.add_typer(semantic_app, name="semantic")

plan_app = typer.Typer(
    help="Plans: list, show, versions, bundle, submit, revise, checklist, condition, "
    "advance, close, withdraw, reopen, adopt, next-id.",
    epilog="Examples: `expnote plan bundle <PLAN_ID> --json` (all context of a plan); "
    "`expnote plan advance <PLAN_ID> --to running --apply`; "
    "`expnote plan reopen <PLAN_ID> --decision <DECISION_ID> --apply`. "
    "Writes are dry runs (exit 4) unless --apply.",
)
decision_app = typer.Typer(
    help="Decisions: list, show, new, set, export, restore, migrate-scopes.",
    epilog="Example: `expnote decision new --scope research "
    '--title "<T>" --layer <LAYER> '
    '--decided "<WHAT>" --reason "<WHY>" --plans <PLAN_ID> --apply`; '
    "`expnote decision set <DECISION_ID> --status confirmed --authorization "
    '"<USER_WORDS>" --apply`.',
)
exec_app = typer.Typer(
    help="Exec-plans: list, show, freeze, advance.",
    epilog="Example: `expnote exec freeze <EXEC_ID> --rules-decision <DECISION_ID> "
    "--apply`; `expnote exec advance <EXEC_ID> --to running --apply`.",
)
ev_app = typer.Typer(
    help="Evidence pages: list, split, register, publish, label (show, set, commit).",
    epilog="The agent fills and commits labels, citing the user's words or a "
    "confirmed decision; the user confirms them with the result: "
    "`expnote ev label show <EV> --json`.",
)
res_app = typer.Typer(
    help="Results: list, publish, submit, review (draft > first-read > confirmed).",
    epilog="Agent: `expnote res submit <RES_ID> --deviation-impact "
    "<none|weak|moderate|affects> --apply` hands the draft to the user (a running "
    "plan moves to read-out when its gates pass). The user reviews it in the GUI "
    "(pass or return with remarks); `res review` is the user-only CLI path and "
    'needs --authorization "<USER_WORDS>".',
)
analysis_app = typer.Typer(
    help="Analysis pages: set-plan (which plan owns the page). Create one with "
    "`expnote new analysis`.",
    epilog="Examples: `expnote analysis set-plan <ANALYSIS_ID> --plan <PLAN_ID> "
    "--apply`; `expnote analysis set-plan <ANALYSIS_ID> --clear --apply`.",
)
deviation_app = typer.Typer(
    help="Deviation register: list, show, add, close.",
    epilog="Example: `expnote deviation list --json`.",
)
template_app = typer.Typer(
    help="Templates: list, show (the Web UI template catalog).",
    epilog="Examples: `expnote template list --json`; "
    "`expnote template show plan --json`.",
)
note_app = typer.Typer(
    help="Notes: show (the note page data: outline, backlinks, history).",
)
todo_app = typer.Typer(
    help="TODOs, derived and manual: list, add, edit, done, drop, migrate, export, "
    "restore.",
    epilog="Manual TODOs live in a per-project SQLite store (never hand-edit the "
    "export or the old TODO file). Examples: `expnote todo list --owner agent "
    '--json`; `expnote todo add "<TEXT>" --owner agent --apply`; '
    "`expnote todo done T-0001 --apply`; `expnote todo drop T-0001 --reason "
    '"<WHY>" --apply`; hand a TODO to the user: `expnote todo edit T-0001 '
    "--owner user --apply`. A project that still has its TODOs in the old file "
    "reads them but refuses writes until `expnote todo migrate --apply`. Writes "
    "are dry runs (exit 4) unless --apply; --expected-version N refuses a "
    "stale row (exit 5).",
)


def _one_of(option: str, value: str | None, allowed: tuple[str, ...], optional=False):
    if value is None and optional:
        return
    if value not in allowed:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"{option} takes one of {', '.join(allowed)}",
            exit_code=2,
        )


def _table(rows: list[dict], columns: list[str]) -> str:
    return "\n".join(
        "\t".join("" if row.get(c) is None else str(row.get(c)) for c in columns)
        for row in rows
    )


def _list_command(
    command: str,
    key: str,
    columns: list[str],
    build: Callable[[ProjectView], list[dict]],
    *,
    project: str | None,
    as_json: bool,
    no_refresh: bool,
    fields: str | None,
    limit: int,
    cursor: str | None,
    warnings_of: Callable[[ProjectView], list[dict]] | None = None,
) -> None:
    def action() -> CommandResult:
        with open_view(project, refresh=not no_refresh) as view:
            items = build(view)
            page, next_cursor = entities.paginate(items, limit, cursor)
            return CommandResult(
                {key: select_fields(page, fields)},
                warnings=warnings_of(view) if warnings_of else [],
                meta=view.meta(total=len(items), limit=limit, nextCursor=next_cursor),
                labels=path_labels(view),
            )

    run_command(command, as_json, action, lambda data: _table(data[key], columns))


def _show_command(
    command: str,
    build: Callable[[ProjectView], dict],
    *,
    project: str | None,
    as_json: bool,
    no_refresh: bool,
) -> None:
    def action() -> CommandResult:
        with open_view(project, refresh=not no_refresh) as view:
            return CommandResult(
                build(view), meta=view.meta(), labels=path_labels(view)
            )

    run_command(command, as_json, action)


# ---- reindex and search -----------------------------------------------------------


def reindex_command(
    project: ProjectOption = None,
    full: Annotated[
        bool, typer.Option("--full", help="Rebuild the index from scratch.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Bring the research index up to date (it never touches the vault)."""

    def action() -> CommandResult:
        context = open_project(project)
        stats = refresh_index(context, full=full)
        data = {
            "files": stats.files,
            "notes": stats.notes,
            "linksResolved": stats.links_resolved,
            "linksUnresolved": stats.links_unresolved,
            "images": stats.images,
            "conflictFiles": stats.conflicts,
            "symlinkSkipped": stats.symlink_skipped,
            "elapsedMs": stats.elapsed_ms,
            "rebuilt": stats.rebuilt,
            "filesChanged": stats.files_changed,
        }
        meta = {
            "project": context.entry.id,
            "index": stats.meta(),
            "pathNote": context.resolved.path_note,
        }
        return CommandResult(data, warnings=stats.warnings, meta=meta)

    run_command("reindex", as_json, action)


@semantic_app.command("build")
def semantic_build_command(
    project: ProjectOption = None,
    force: Annotated[
        bool, typer.Option("--force", help="Embed every chunk again.")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Count what would be embedded; no request."),
    ] = False,
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="Override the configured provider."),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Override the configured model.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Embed new and changed chunks (unchanged ones are reused, vanished pruned)."""

    def action() -> CommandResult:
        from expnote.research import semantic

        semantic.check_provider(provider)
        cfg = semantic.resolve_config(provider=provider, model=model)
        _refuse_pending(project)
        with open_view(project) as view:
            data, warnings = semantic.build_semantic(
                view, cfg, force=force, dry_run=dry_run
            )
            return CommandResult(data, warnings=warnings, meta=view.meta())

    def render(data: dict) -> str:
        if data.get("dryRun"):
            cut = data["filtered"]
            lines = [
                f"dry-run: {data['toEmbed']} to embed ({data['estimatedChars']} "
                f"chars), {data['reused']} reused, {data['toPrune']} to prune "
                f"[{data['provider']}/{data['model']}]",
                f"removed by filters ({'on' if cut['enabled'] else 'off'}): "
                f"{cut['chunks']} chunks, {cut['chars']} chars",
            ]
            for ns, row in data["byNamespace"].items():
                lines.append(
                    f"  {ns}: {row['chunks']} chunks ({row['chars']} chars), "
                    f"{row['toEmbed']} to embed ({row['estimatedChars']} chars), "
                    f"filtered {row['filteredChunks']} ({row['filteredChars']} chars)"
                )
            return "\n".join(lines)
        ann = data.get("ann") or {}
        return (
            f"built {data['total']} chunks: {data['embedded']} embedded, "
            f"{data['reused']} reused, {data['pruned']} pruned "
            f"[{data['provider']}/{data['model']}, {data['dimensions']} dims]"
            + (f"; ANN {ann['built']}" if ann.get("built") else "")
        )

    run_command("index semantic build", as_json, action, render)


@semantic_app.command("stats")
def semantic_stats_command(
    project: ProjectOption = None, as_json: JsonOption = False
) -> None:
    """Configuration (never the API key) and the state of the semantic index."""

    def action() -> CommandResult:
        from expnote.research import semantic

        cfg = semantic.resolve_config()
        _refuse_pending(project)
        with open_view(project) as view:
            return CommandResult(semantic.semantic_stats(view, cfg), meta=view.meta())

    def render(data: dict) -> str:
        backend = data["vectorBackend"]
        ann = backend["ann"]
        line = f"backend: {backend['active']}"
        if ann:
            line += f" (ANN file, {ann['chunks']} vectors, {ann['sizeBytes']} bytes)"
        elif backend["annAvailable"]:
            line += f" (exact; ANN from {backend['annMinChunks']} chunks)"
        else:
            line += " (exact; no ANN package, `pip install 'expnote[semantic-ann]'`)"
        head = (
            f"semantic: {'enabled' if data['enabled'] else 'disabled'}, "
            f"{data['provider']}/{data['model']}, "
            + (f"{data['chunks']} chunks" if data["built"] else "not built")
        )
        return "\n".join([head, line])

    run_command("index semantic stats", as_json, action, render)


@semantic_app.command("eval")
def semantic_eval_command(
    queries: Annotated[
        Path,
        typer.Option(
            "--queries",
            help='JSONL file, one {"query": ..., "expected": [refs]} per line.',
        ),
    ],
    project: ProjectOption = None,
    k: Annotated[int, typer.Option("--k", min=1, max=200, help="Cutoff.")] = 10,
    modes: Annotated[
        str | None,
        typer.Option(
            "--modes", help="Comma list of lexical, semantic, hybrid (default: all)."
        ),
    ] = None,
    query_instruction: Annotated[
        str | None,
        typer.Option(
            "--query-instruction",
            help="Use this task as the query instruction ('' for none) instead "
            "of the configured one, to compare settings.",
        ),
    ] = None,
    details: Annotated[
        bool, typer.Option("--details", help="Add the ranks of every query.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """recall@k, MRR and hit@k of lexical, semantic and hybrid search."""

    def action() -> CommandResult:
        from expnote.research import semantic, semantic_eval

        chosen = semantic_eval.parse_modes(modes)
        items = semantic_eval.load_queries(queries)
        _refuse_pending(project)
        task = None if query_instruction is None else query_instruction.strip() or None
        with (
            semantic.query_task_override(task)
            if query_instruction is not None
            else contextlib.nullcontext(),
            open_view(project) as view,
        ):
            report = semantic_eval.evaluate(view, items, chosen, k, details=details)
            return CommandResult(report, meta=view.meta())

    run_command("index semantic eval", as_json, action, _render_eval)


def _render_eval(data: dict) -> str:
    from expnote.research import semantic_eval

    return semantic_eval.render(data)


@semantic_app.command("clear")
def semantic_clear_command(
    project: ProjectOption = None, as_json: JsonOption = False
) -> None:
    """Remove the semantic index file (a cache: `build` makes it again)."""

    def action() -> CommandResult:
        from expnote.research import semantic

        project_id = open_project(project).entry.id
        return CommandResult(
            semantic.clear_semantic(project_id), meta={"project": project_id}
        )

    run_command("index semantic clear", as_json, action)


def search_command(
    query: Annotated[
        str, typer.Argument(help="Words to find (3+ characters: full text).")
    ] = "",
    project: ProjectOption = None,
    note_type: Annotated[
        str | None,
        typer.Option(
            "--type",
            help="Note type: plan, exec-plan, evidence, evidence-appendix, "
                "result, decision, or a plain note type.",
        ),
    ] = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Status filter (per --type domain; e.g. plan: "
                "draft,approved,running,read-out,confirmed,closed; decision: "
                    "proposed,confirmed,superseded,rejected).",
        ),
    ] = None,
    linked_to: Annotated[
        str | None, typer.Option("--linked-to", help="Only notes that link to STEM.")
    ] = None,
    backlinks_of: Annotated[
        str | None,
        typer.Option("--backlinks-of", help="List the notes that link to STEM."),
    ] = None,
    images: Annotated[
        bool, typer.Option("--images", help="Search image files by name.")
    ] = False,
    all_vault: Annotated[
        bool, typer.Option("--all-vault", help="Search outside the project too.")
    ] = False,
    decision_scope: ContextScopeOption = None,
    scope: Annotated[
        str | None,
        typer.Option(
            "--scope",
            help="Search across stores: all, research (vault and legacy "
                "decisions), methodology (records, documents, annotations) or "
                "runs (linked workspaces). Without it only the vault is searched.",
        ),
    ] = None,
    ns: Annotated[
        list[str] | None,
        typer.Option("--ns", help="Only these namespaces (repeatable): plan, result, "
            "evidence, note, ruling, decision, question, finding, risk, agreement, "
            "term, annotation, doc, run, wsdoc, benchmark, collection, "
            "legacy-decision, todo."),
    ] = None,
    kind: Annotated[
        str | None,
        typer.Option("--kind", help="Only hits of this kind (e.g. a ruling set, a "
            "finding grade, a note type)."),
    ] = None,
    workspace: Annotated[
        str | None,
        typer.Option("--workspace", help="Only runs, docs, benchmarks and "
            "collections of this linked workspace."),
    ] = None,
    no_expand: Annotated[
        bool,
        typer.Option("--no-expand", help="Do not expand agreed glossary terms."),
    ] = False,
    mode: Annotated[
        str,
        typer.Option(
            "--mode",
            help="lexical (full text only), semantic (embeddings only, needs "
                "`index semantic build`), hybrid (both, fused; falls back to "
                "lexical with a warning) or auto (hybrid when semantic search "
                "is enabled and built, else lexical).",
        ),
    ] = "auto",
    fields: FieldsOption = None,
    limit: Annotated[
        int, typer.Option("--limit", min=1, help="Max hits per page (default: 50).")
    ] = 50,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Search notes (trigram full text; LIKE for terms shorter than 3 characters).

    --type/--plan/--status narrow by type, PLAN id and that type's status
    domain (see `plan list --status`); --linked-to/--backlinks-of take a
    note STEM; --images searches image file names. --scope/--ns/--kind/
    --workspace search the methodology store and linked workspaces too, and
    fuse the ranked lists (agreed glossary terms expand; --no-expand stops it).
    --mode semantic/hybrid (and auto, once semantic search is built) search
    all stores unless --scope says otherwise.
    """

    def action() -> CommandResult:
        filters = SearchFilters(
            note_type,
            plan,
            status,
            linked_to,
            backlinks_of,
            images,
            all_vault,
            decision_scope,
        )
        from expnote.research import xsearch

        if mode not in xsearch.MODES:  # checked even when --mode stands alone
            raise ResearchError(
                "USAGE_BAD_OPTION",
                f"--mode is one of {', '.join(xsearch.MODES)}",
                exit_code=2,
            )
        unified = bool(scope or ns or kind or workspace) or mode in (
            "semantic",
            "hybrid",
        )
        quiet_warnings: list[dict] = []
        if mode == "auto" and not unified:
            unified, quiet_warnings = _auto_semantic(project, filters)
        if unified:
            _refuse_pending(project)
            return _unified_search(
                project, query, filters, scope, ns, kind, workspace, no_expand, mode,
                fields, limit, cursor, no_refresh,
            )  # fmt: skip
        with open_view(project, refresh=not no_refresh) as view:
            found = search_notes(view, query, filters, limit=limit, cursor=cursor)
            next_cursor = found.pop("_nextCursor")
            total = found.pop("total")
            found["hits"] = select_fields(found["hits"], fields)
            return CommandResult(
                found,
                warnings=quiet_warnings,
                meta=view.meta(total=total, limit=limit, nextCursor=next_cursor),
                labels=path_labels(view),
            )

    run_command(
        "search",
        as_json,
        action,
        lambda d: "\n".join(h["snippet"] for h in d["hits"]),
    )


def _auto_semantic(project, filters) -> tuple[bool, list[dict]]:
    """`--mode auto` without a scope: use the unified engine only when semantic
    search is enabled and built (a corrupt `semantic.toml` is a warning)."""
    if filters.images or filters.whole_vault:
        return False, []
    from expnote.research import semantic

    try:
        project_id = open_project(project).entry.id
        return semantic.prepare(project_id, "auto") is not None, []
    except ResearchError as error:
        if error.code != "CONFIG_INVALID":
            raise
        return False, [{"code": error.code, "message": error.message}]


def _unified_search(
    project, query, filters, scope, ns, kind, workspace, no_expand, mode, fields,
    limit, cursor, no_refresh,
) -> CommandResult:  # fmt: skip
    from expnote.research import xsearch
    from expnote.research.refs import require_linked_workspace

    chosen = scope or ("runs" if workspace and not ns else "all")
    if chosen not in xsearch.SCOPES:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--scope is one of {', '.join(xsearch.SCOPES)}",
            exit_code=2,
        )
    unknown = [n for n in ns or [] if n not in xsearch.ALL_NS]
    if unknown:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"unknown namespace(s) {unknown}; one of {', '.join(xsearch.ALL_NS)}",
            exit_code=2,
        )
    options = xsearch.UnifiedOptions(
        scope=chosen, ns=list(ns) if ns else None, kind=kind, status=filters.status,
        workspace=workspace, expand=not no_expand, mode=mode, refresh=not no_refresh,
    )  # fmt: skip
    with open_view(project, refresh=not no_refresh) as view:
        if workspace:
            require_linked_workspace(view, workspace)
        found = xsearch.unified_search(view, query, filters, options)
        page, next_cursor = paginate(found["hits"], limit, cursor)
        data = {
            "matchMode": found["matchMode"],
            "mode": found["mode"],
            "scope": found["scope"],
            "hits": select_fields(page, fields),
        }
        return CommandResult(
            data,
            warnings=found["_warnings"],
            meta=view.meta(
                total=len(found["hits"]), limit=limit, nextCursor=next_cursor,
                **found["_meta"],
            ),
            labels=path_labels(view),
        )  # fmt: skip


# ---- read, links, backlinks --------------------------------------------------------


def _refuse_pending(project: str | None) -> None:
    """Before opening a view: a pending two-store recovery would be run (files
    restored or deleted) by opening the stores, so a read refuses first."""
    from expnote.research.refs import refuse_pending_recovery
    from expnote.research.registry import open_project

    refuse_pending_recovery(open_project(project).entry.id)


def read_command(
    ids: Annotated[
        list[str],
        typer.Argument(help="Ids to read: plan, RUL-, DSN-, DOC-, ANN-... ids, a note "
            "stem or a workspace run id (several ids are read as a batch)."),
    ],
    project: ProjectOption = None,
    workspace: Annotated[
        str | None,
        typer.Option("--workspace", help="Resolve run ids in this linked workspace."),
    ] = None,
    outline: Annotated[
        bool, typer.Option("--outline", help="Headings with ranges, not the text.")
    ] = False,
    section: Annotated[
        list[str] | None,
        typer.Option("--section", help="Only this section (repeatable): §1.2, a "
            "heading, or part of one."),
    ] = None,
    lines: Annotated[
        str | None, typer.Option("--lines", help="Only these lines, as a:b.")
    ] = None,
    max_bytes: Annotated[
        int | None,
        typer.Option("--max-bytes", help="Cut the text at a line boundary."),
    ] = None,
    meta_only: Annotated[
        bool, typer.Option("--meta-only", help="Sizes and hash only, no text.")
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Read anything an id names: text, outline, sections or a line range.

    Records and runs have no file; they are read as the Markdown composed from
    their fields. A failing id stays inline in its item; the exit code is 3
    only when every id failed.
    """

    def action() -> CommandResult:
        from expnote.research.reader import ReadOptions, read_many

        _refuse_pending(project)
        options = ReadOptions(outline, list(section or []), lines, max_bytes, meta_only)
        with open_view(project, refresh=not no_refresh) as view:
            found = read_many(view, ids, options, workspace=workspace)
            warnings = found.pop("_warnings", [])
            result = CommandResult(
                found,
                warnings=warnings,
                meta=view.meta(),
                labels=path_labels(view),
            )
        if found["failed"] == len(found["items"]):
            first = found["items"][0]["error"]
            result.exit_code = 3
            result.warnings = [
                *result.warnings,
                {
                    "code": first["code"],
                    "message": f"all {found['failed']} id(s) failed",
                },
            ]
        return result

    def render(data: dict) -> str:
        from expnote.research.reader import read_text

        return read_text(data)

    run_command("read", as_json, action, render)


def _stale_warnings(state) -> list[dict]:
    """Source warnings of the cross-store index, plus a stale note."""
    warnings = list(state.warnings)
    if state.stale:
        warnings.append(
            {"code": "XSEARCH_STALE", "message": "cross-store index is stale"}
        )
    return warnings


def _xconn(view, no_refresh: bool):
    from expnote.research import xsearch

    state = xsearch.ensure_xsearch(view, refresh=not no_refresh)
    if state.path is None:
        raise ResearchError(
            "INDEX_MISSING", "no cross-store index yet; run without --no-refresh"
        )
    return xsearch.open_reader(state.path), state


def _resolve_or_fail(view, token: str):
    from expnote.research.refs import resolve_ref

    found = resolve_ref(view, token)
    if found.resolution == "ambiguous":
        raise ResearchError(
            "AMBIGUOUS_REF",
            f"{token!r} names more than one item",
            exit_code=3,
            details={"candidates": found.candidates},
        )
    if not found.found:
        raise ResearchError(
            "ADDRESS_NOT_FOUND", f"nothing is named {token!r}", exit_code=3
        )
    return found


def links_command(
    ident: Annotated[
        str | None, typer.Argument(help="Id whose outgoing links to list.")
    ] = None,
    project: ProjectOption = None,
    broken: Annotated[
        bool, typer.Option("--broken", help="Only links that do not resolve.")
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List outgoing links (mentions and typed edges) of one id, or all of them.

    With no id every link in the project is listed; --broken keeps the links
    that are missing or ambiguous."""

    def action() -> CommandResult:
        from expnote.research import xsearch

        _refuse_pending(project)
        with open_view(project, refresh=not no_refresh) as view:
            found = _resolve_or_fail(view, ident) if ident else None
            conn, state = _xconn(view, no_refresh)
            try:
                rows = xsearch.links_from(
                    conn, found.key if found else None, broken=broken
                )
            finally:
                conn.close()
            data = {
                "ref": found.to_dict() if found else None,
                "count": len(rows),
                "links": rows,
            }
            return CommandResult(
                data,
                _stale_warnings(state),
                meta=view.meta(),
                labels=path_labels(view),
            )

    def render(data: dict) -> str:
        return "\n".join(
            f"{r['srcNs']}:{r['srcRef']}"
            + (f" [{r['srcPath']}]" if r["srcPath"] else "")
            + f" -> {r['dstNs'] or '?'}:{r['dstRef']} "
            f"({r['rel']}, {r['resolution']})"
            for r in data["links"]
        )

    run_command("links", as_json, action, render)


def backlinks_command(
    ident: Annotated[str, typer.Argument(help="Id whose incoming links to list.")],
    project: ProjectOption = None,
    ns: Annotated[
        list[str] | None,
        typer.Option("--ns", help="Only sources in these namespaces (repeatable)."),
    ] = None,
    rel: Annotated[
        str, typer.Option("--rel", help="mentions (links), typed (edges) or all.")
    ] = "all",
    depth: Annotated[
        int, typer.Option("--depth", help="1 (direct) or 2 (also their sources).")
    ] = 1,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List what links to an id: notes, records, runs, docs and typed edges."""

    def action() -> CommandResult:
        from expnote.research import xsearch

        if rel not in ("mentions", "typed", "all"):
            raise ResearchError(
                "USAGE_BAD_OPTION", "--rel is mentions, typed or all", exit_code=2
            )
        if depth not in (1, 2):
            raise ResearchError("USAGE_BAD_OPTION", "--depth is 1 or 2", exit_code=2)
        _refuse_pending(project)
        with open_view(project, refresh=not no_refresh) as view:
            found = _resolve_or_fail(view, ident)
            conn, state = _xconn(view, no_refresh)
            try:
                rows = xsearch.backlinks_to(
                    conn, found.key, rel=rel, depth=depth, ns=list(ns) if ns else None
                )
            finally:
                conn.close()
            data = {"ref": found.to_dict(), "count": len(rows), "backlinks": rows}
            return CommandResult(
                data,
                _stale_warnings(state),
                meta=view.meta(),
                labels=path_labels(view),
            )

    def render(data: dict) -> str:
        return "\n".join(
            f"{r['srcNs']}:{r['srcRef']} ({r['rel']}, depth {r['depth']})"
            for r in data["backlinks"]
        )

    run_command("backlinks", as_json, action, render)


# ---- plans ------------------------------------------------------------------------


@plan_app.command("list")
def plan_list(
    project: ProjectOption = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Plan status: draft, approved, running, read-out, "
                "confirmed, closed, superseded or withdrawn.",
        ),
    ] = None,
    legacy: Annotated[
        bool | None, typer.Option("--legacy/--no-legacy", help="Filter by legacy flag.")
    ] = None,
    include_archived: Annotated[
        bool,
        typer.Option("--include-archived", help="Also list archived plan pages."),
    ] = False,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List plans with counts and the status of their final result."""

    def build(view: ProjectView) -> list[dict]:
        return plan_rows(
            view, status=status, legacy=legacy, include_archived=include_archived
        )

    _list_command(
        "plan list",
        "plans",
        ["id", "status", "resStatus", "title"],
        build,
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@plan_app.command("next-id")
def plan_next_id(
    project: ProjectOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """The next free plan id (rule in the output; `id` is null if none fits)."""

    def build(view: ProjectView) -> dict:
        return {"id": adopt.next_plan_id(view), "rule": adopt.NEXT_ID_RULE}

    def action() -> CommandResult:
        with open_view(project, refresh=not no_refresh) as view:
            return CommandResult(
                build(view), meta=view.meta(), labels=path_labels(view)
            )

    def render(data: dict) -> str:
        return data["id"] or (
            "no id to suggest: there is no plan to continue from, or the next id "
            "would not fit ids.plan_regex"
        )

    run_command("plan next-id", as_json, action, render)


@plan_app.command("show")
def plan_show(
    plan_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="PLAN frontmatter id (from `plan list`)."),
    ],
    project: ProjectOption = None,
    include_body: Annotated[
        bool, typer.Option("--include-body", help="Include the plan note body text.")
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Show one plan: frontmatter, sha256, outline and what gates its next move."""

    def build(view: ProjectView) -> dict:
        page = entities.find_plan(view, plan_id)
        data = {
            "plan": entities.plan_core(view, page, include_body),
            "frontmatter": page.fm,
            "gates": entities.plan_gates(view, page),
        }
        if view.context.entry.workflow:
            current = view.cache.get("workflow", {}).get(plan_id, {})
            data["approvedRevision"] = current.get("revision")
            data["revisionOrigin"] = current.get("origin")
        return data

    _show_command(
        "plan show", build, project=project, as_json=as_json, no_refresh=no_refresh
    )


@plan_app.command("versions")
def plan_versions(
    plan_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="PLAN frontmatter id (from `plan list`)."),
    ],
    diff: Annotated[
        tuple[str, str] | None,
        typer.Option("--diff", metavar="FROM TO", help="Compare two versions."),
    ] = None,
    project: ProjectOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List the approved versions of a plan: date, approver, decision and reason."""
    from expnote.research.plan_revise import versions_data

    def render(data: dict) -> str:
        lines = [
            f"v{v['version']}{' *' if v['current'] else ''}  {v['at'][:10]}  "
            f"{v['decision'] or v['action']}  {v['confirmedBy'] or v['actor']}  "
            f"{v['revision'][:12]}  {v['reason'] or ''}".rstrip()
            for v in data["versions"]
        ] or ["no approved version yet"]
        lines += [
            f"pending: {p['decision']}  submission {p['submission']}  "
            f"{p['kind'] or 'plan submit'}  {p['reason'] or ''}".rstrip()
            for p in data["pending"]
        ]
        if "diff" in data:
            lines += ["", data["diff"]["text"] or "(same text)"]
        return "\n".join(lines)

    def action() -> CommandResult:
        with open_view(project, refresh=not no_refresh) as view:
            return CommandResult(
                versions_data(view, plan_id, diff),
                meta=view.meta(),
                labels=path_labels(view),
            )

    run_command("plan versions", as_json, action, render)


@plan_app.command("bundle")
def plan_bundle(
    plan_id: Annotated[
        str,
        typer.Argument(metavar="ID", help="PLAN frontmatter id (from `plan list`)."),
    ],
    project: ProjectOption = None,
    depth: Annotated[
        int,
        typer.Option(
            "--depth",
            min=1,
            max=2,
            help="Link depth: 1 = direct members, 2 = one more hop "
                "(with --include-body off by default).",
        ),
    ] = 1,
    include_body: Annotated[
        bool,
        typer.Option(
            "--include-body",
            help="Include note body texts (large; --max-bytes may spill).",
        ),
    ] = False,
    decision_scope: ContextScopeOption = None,
    sections: Annotated[
        str | None,
        typer.Option("--sections", help=f"Comma list from: {', '.join(ALL_SECTIONS)}."),
    ] = None,
    max_bytes: Annotated[
        int,
        typer.Option(
            "--max-bytes",
            min=1000,
            help="Byte budget for inline output; overflow spills "
                "automatically to a file named "
                "in meta.spillFile, continue with --cursor meta.nextCursor.",
        ),
    ] = DEFAULT_MAX_BYTES,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="Write the full bundle JSON envelope to FILE instead of "
                "truncating (meta.spillFile); no automatic spill then.",
        ),
    ] = None,
    fields: Annotated[
        str | None,
        typer.Option(
            "--fields",
            help="Comma list of bundle sections/keys to print "
                "(same names as --sections).",
        ),
    ] = None,
    cursor: Annotated[
        str | None, typer.Option("--cursor", help="Continue from meta.nextCursor.")
    ] = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """One call with all materials of a plan, bounded by --max-bytes.

    Auto-spill: when the bundle exceeds --max-bytes the full envelope is
    written to a spill file (meta.spillFile) and meta.nextCursor resumes
    the next section; --out writes the full bundle to FILE directly.
    """

    def action() -> CommandResult:
        chosen = parse_sections(sections)
        picked = parse_sections(fields, "--fields")
        if chosen and picked:
            chosen = [s for s in chosen if s in picked]
        else:
            chosen = chosen or picked
        with open_view(project, refresh=not no_refresh) as view:
            data, warnings = build_bundle(
                view,
                plan_id,
                depth=depth,
                include_body=include_body,
                sections=chosen,
                decision_scope=decision_scope,
            )
            full_meta = view.meta(bytes=byte_size(data), maxBytes=max_bytes)
            if out is not None:
                full = success_envelope(
                    "plan bundle", CommandResult(data, warnings, {**full_meta})
                )
                target = write_spill(out.expanduser().absolute(), full)
                meta = {
                    **full_meta,
                    "truncated": False,
                    "spillFile": str(target),
                    "nextCursor": None,
                    "sections": [],
                }
                return CommandResult({}, warnings, meta)
            shown, next_section = fit_sections(data, max_bytes, cursor)
            spill = None
            if next_section is not None:
                full = success_envelope(
                    "plan bundle",
                    CommandResult(
                        data,
                        warnings,
                        {**full_meta, "truncated": False, "sections": list(data)},
                    ),
                )
                spill = str(write_spill(spill_path(plan_id, full), full))
            meta = {
                **full_meta,
                "bytes": byte_size(shown),
                "truncated": next_section is not None,
                "spillFile": spill,
                "nextCursor": next_section,
                "sections": list(shown),
            }
            return CommandResult(shown, warnings, meta, labels=path_labels(view))

    run_command("plan bundle", as_json, action)


# ---- decisions, exec-plans, evidence, results, deviations -------------------------


@decision_app.command("list")
def decision_list(
    project: ProjectOption = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Decision status: proposed, confirmed, superseded or rejected.",
        ),
    ] = None,
    layer: Annotated[
        str | None,
        typer.Option(
            "--layer",
            help="Profile-defined layer (decisions.layers in the profile note; "
                "free text only if the profile defines none).",
        ),
    ] = None,
    scope: DecisionScopeOption = None,
    since: Annotated[str | None, typer.Option("--since", help="YYYY-MM-DD")] = None,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List decisions (decision files and, until migrated, the legacy table)."""
    _list_command(
        "decision list",
        "decisions",
        ["id", "date", "status", "layer", "title"],
        lambda view: entities.list_decisions(
            view, plan=plan, status=status, layer=layer, since=since, scope=scope
        ),
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@decision_app.command("show")
def decision_show(
    ident: Annotated[
        str,
        typer.Argument(
            metavar="ID",
            help="Decision id (e.g. from `decision list`) or #N legacy number.",
        ),
    ],
    project: ProjectOption = None,
    include_body: Annotated[
        bool, typer.Option("--include-body", help="Include the decision text body.")
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Show a decision and the notes that cite it."""
    _show_command(
        "decision show",
        lambda view: entities.decision_detail(view, ident, include_body),
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
    )


@exec_app.command("list")
def exec_list(
    project: ProjectOption = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Exec status: draft, frozen, running, done, "
                "aborted or closed (legacy).",
        ),
    ] = None,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List exec-plans with their freeze state."""

    def build(view: ProjectView) -> list[dict]:
        if plan:
            entities.find_plan(view, plan)
        rows = [
            entities.exec_item(view, n) for n in entities.notes_of(view, "exec-plan")
        ]
        rows.sort(key=lambda r: (str(r["plan"]), str(r["id"]), r["stem"]))
        return [
            r
            for r in rows
            if (not plan or r["plan"] == plan) and (not status or r["status"] == status)
        ]

    _list_command(
        "exec list",
        "execPlans",
        ["id", "plan", "status", "frozen", "stem"],
        build,
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@exec_app.command("show")
def exec_show(
    ident: Annotated[
        str,
        typer.Argument(metavar="ID", help="Exec id or file stem (from `exec list`)."),
    ],
    project: ProjectOption = None,
    include_body: Annotated[
        bool, typer.Option("--include-body", help="Include the exec-plan body text.")
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Show an exec-plan (by id or file stem) with its stored and recomputed hash."""
    _show_command(
        "exec show",
        lambda view: entities.exec_detail(view, ident, include_body),
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
    )


@ev_app.command("list")
def ev_list(
    project: ProjectOption = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status", help="Evidence status: rendered, labelled or label-na."
        ),
    ] = None,
    label_state: Annotated[
        str | None,
        typer.Option("--label-state", help="filled, partial, empty, missing or na."),
    ] = None,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List evidence pages with their label state."""

    def build(view: ProjectView) -> list[dict]:
        if plan:
            entities.find_plan(view, plan)
        rows = [entities.ev_item(view, n) for n in entities.notes_of(view, "evidence")]
        rows.sort(key=lambda r: (str(r["plan"]), r["stem"]))
        return [
            r
            for r in rows
            if (not plan or r["plan"] == plan)
            and (not status or r["status"] == status)
            and (not label_state or r["labelState"] == label_state)
        ]

    _list_command(
        "ev list",
        "ev",
        ["id", "stem", "plan", "status", "labelState"],
        build,
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@res_app.command("list")
def res_list(
    project: ProjectOption = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option(
            "--status",
            help="Result status: draft, first-read, "
                "confirmed, superseded or withdrawn.",
        ),
    ] = None,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List results (final read-outs) with their confirmation state."""

    def build(view: ProjectView) -> list[dict]:
        if plan:
            entities.find_plan(view, plan)
        rows = [
            entities.result_item(view, n) for n in entities.notes_of(view, "result")
        ]
        rows.sort(key=lambda r: (str(r["plan"]), r["stem"]))
        return [
            r
            for r in rows
            if (not plan or r["plan"] == plan) and (not status or r["status"] == status)
        ]

    _list_command(
        "res list",
        "results",
        ["id", "plan", "status", "stem"],
        build,
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@deviation_app.command("list")
def deviation_list(
    project: ProjectOption = None,
    plan: Annotated[
        str | None,
        typer.Option("--plan", help="PLAN frontmatter id (from `plan list`)."),
    ] = None,
    status: Annotated[
        str | None, typer.Option("--status", help="Deviation status: open or closed.")
    ] = None,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List the deviation register."""
    _list_command(
        "deviation list",
        "deviations",
        ["id", "date", "status", "found", "summary"],
        lambda view: entities.list_deviations(view, plan=plan, status=status),
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
    )


@deviation_app.command("show")
def deviation_show(
    ident: Annotated[
        str,
        typer.Argument(
            metavar="ID", help="Deviation id (from `deviation list`, e.g. D-001)."
        ),
    ],
    project: ProjectOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Show one deviation row."""
    _show_command(
        "deviation show",
        lambda view: entities.deviation_detail(view, ident),
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
    )


# ---- todos, next, doctor, guide ---------------------------------------------------


@todo_app.command("list")
def todo_list(
    project: ProjectOption = None,
    owner: Annotated[str | None, typer.Option("--owner", help="user or agent.")] = None,
    kind: Annotated[
        str | None,
        typer.Option(
            "--kind",
            help="TODO kind (e.g. plan-needs-checklist, "
                "plan-awaiting-approval, ev-unlabelled, "
                "res-awaiting-review, methodology-batch, manual; "
                    "full list in `guide research`).",
        ),
    ] = None,
    plan: Annotated[
        str | None, typer.Option("--plan", help="Plan id (PLAN frontmatter id).")
    ] = None,
    source: Annotated[
        str, typer.Option("--source", help="derived, manual or all.")
    ] = "all",
    include_done: Annotated[
        bool, typer.Option("--include-done", help="Also show ticked manual TODOs.")
    ] = False,
    include_dropped: Annotated[
        bool, typer.Option("--include-dropped", help="Also show dropped manual TODOs.")
    ] = False,
    fields: FieldsOption = None,
    limit: LimitOption = 200,
    cursor: CursorOption = None,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """List derived and manual TODOs, the user's first."""
    warnings: list[dict] = []

    def build(view: ProjectView) -> list[dict]:
        _one_of("--source", source, ("derived", "manual", "all"))
        _one_of("--owner", owner, ("user", "agent"), optional=True)
        items, found = all_todos(
            view,
            source=source,
            include_done=include_done,
            include_dropped=include_dropped,
        )
        warnings.extend(found)
        return filter_todos(items, owner=owner, kind=kind, plan=plan)

    _list_command(
        "todo list",
        "todos",
        ["id", "owner", "severity", "message"],
        build,
        project=project,
        as_json=as_json,
        no_refresh=no_refresh,
        fields=fields,
        limit=limit,
        cursor=cursor,
        warnings_of=lambda view: warnings,
    )


def next_command(
    project: ProjectOption = None,
    owner: Annotated[
        str, typer.Option("--owner", help="Whose steps to list: agent or user.")
    ] = "agent",
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Ordered next steps with the exact command to run.

    JSON data is {owner, steps, waiting}: steps are ordered items
    {order, kind, ref, plan, message, action, command} for --owner;
    waiting is {owner, count, items:[{id, kind, ref, message, action}]}
    for the other owner. Example: expnote next --project <ID> --json
    (add --owner user for the user's list).
    """

    def action() -> CommandResult:
        _one_of("--owner", owner, ("user", "agent"))
        with open_view(project, refresh=not no_refresh) as view:
            data, warnings = next_steps(view, owner)
            return CommandResult(
                data, warnings, view.meta(), labels=path_labels(view)
            )

    def render(data: dict) -> str:
        lines = [
            f"{s['order']}. [{s['kind']}] {s['message']}"
            + (f"\n   $ {s['command']}" if s["command"] else "")
            for s in data["steps"]
        ]
        waiting = data["waiting"]
        lines.append(f"waiting on {waiting['owner']}: {waiting['count']} item(s)")
        return "\n".join(lines)

    run_command("next", as_json, action, render)


def doctor_command(
    project: ProjectOption = None,
    fix_list: Annotated[
        bool, typer.Option("--fix-list", help="List every affected path.")
    ] = False,
    probe_sync: Annotated[
        bool,
        typer.Option(
            "--probe-sync",
            help="Write a dot-prefixed temp file and an ordinary file into the "
            "project folder to test your sync client (needs --apply).",
        ),
    ] = False,
    cleanup: Annotated[
        bool, typer.Option("--cleanup", help="With --probe-sync: remove the probe.")
    ] = False,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Delete stale .expnote.*.tmp files; with --probe-sync, write it.",
        ),
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Environment and hygiene checks (never content; see `check`).

    Exit 1 when any check FAILs, else 0 (dry-run writes exit 4 with
    --apply/--probe-sync). --fix-list lists every affected path.
    """

    def action() -> CommandResult:
        if cleanup and not probe_sync:
            raise ResearchError(
                "USAGE_BAD_OPTION", "--cleanup goes with --probe-sync", exit_code=2
            )
        checks, meta = run_doctor(project, refresh=not no_refresh)
        data = doctor_data(checks, fix_list)
        code = 1 if data["summary"]["fail"] else 0
        if apply or probe_sync:
            writes = run_doctor_writes(
                project, apply=apply, probe_sync=probe_sync, cleanup=cleanup
            )
            data.update(writes.data)
            if writes.exit_code:
                data["dryRun"] = writes.exit_code == 4
                code = writes.exit_code
        return CommandResult(data, meta=meta, exit_code=code)

    def render(data: dict) -> str:
        lines = [
            f"{c['status'].upper():5} {c['id']}: {c['message']}" for c in data["checks"]
        ]
        temps = data.get("staleTemps")
        if temps:
            verb = "removed" if temps["applied"] else "found (add --apply to remove)"
            count = len(temps["removed"] if temps["applied"] else temps["found"])
            lines.append(f"stale temp files {verb}: {count}")
        probe = data.get("probe")
        if probe and "removed" in probe:
            lines.append(f"probe files removed: {len(probe['removed'])}")
        elif probe:
            lines += [
                f"probe temp file:  {probe['tempFile']}",
                f"probe plain file: {probe['plainFile']}",
                probe["instructions"] if probe["applied"] else "dry-run: add --apply",
            ]
        return "\n".join(lines)

    run_command("doctor", as_json, action, render)


def _revision_files(view: ProjectView, sha: str) -> dict:
    """The archived files the Web UI revision page serves with `sha`."""
    files = {}
    for state in view.cache.get("workflow", {}).values():
        reviewed = state.get("reviewedEvidenceRevision")
        evidence = state.get("archivedEvidence", {})
        files.update(
            evidence.get(
                sha,
                evidence.get(state.get("revision"), {}) if sha == reviewed else {},
            )
        )
        files.update(state.get("revisionImages", {}).get(sha, {}))
    return files


def revision_command(
    sha: Annotated[
        str,
        typer.Argument(
            metavar="SHA",
            help="SHA: 64-char lowercase hex sha256 of a published revision (from "
                "publication history in `note show`/`ev show`; exit 6 if missing).",
        ),
    ],
    project: ProjectOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show a published revision's text by its sha256 hash.

    Example: expnote revision <SHA> --json  (data: {sha, title, text, files}).
    In text mode the text prints with 1-based line numbers, like a document."""

    def action() -> CommandResult:
        from expnote.research.model import parse_note
        from expnote.research.refs import refuse_pending_recovery
        from expnote.research.workflow import revision_text

        context = open_project(project)
        project_id = context.entry.id
        # A read never runs (or looks past) an interrupted two-store commit.
        refuse_pending_recovery(project_id)
        text = revision_text(project_id, sha)
        research_dir = context.resolved.research_dir
        path = (
            research_dir / "revisions" / (sha + ".md")
            if research_dir is not None
            else Path(sha + ".md")
        )
        parsed = parse_note(path, path.name, text)
        with open_view(context=context) as view:
            files = _revision_files(view, sha)
            meta = view.meta()
        data = {
            "sha": sha,
            "title": parsed.get("title") or "Research revision",
            "text": text,
            "files": files,
        }
        return CommandResult(data, meta=meta)

    def render(data: dict) -> str:
        return "\n".join(
            f"{n}: {line}" for n, line in enumerate(data["text"].splitlines(), 1)
        )

    run_command("revision", as_json, action, render)


@template_app.command("list")
def template_list(
    project: ProjectOption = None,
    as_json: JsonOption = False,
) -> None:
    """List the project's templates (the Web UI template catalog)."""
    from expnote.research import templates as templates_mod

    def action() -> CommandResult:
        return CommandResult(templates_mod.catalog(project))

    def render(data: dict) -> str:
        lines = [f"{t['id']} ({t['source']})" for t in data.get("templates", [])]
        lines += [f"{r['id']} (reference)" for r in data.get("references", [])]
        return "\n".join(lines)

    run_command("template list", as_json, action, render)


@template_app.command("show")
def template_show(
    kind: Annotated[
        str,
        typer.Argument(
            metavar="KIND",
            help="KIND: template kind from `template list` (plan, exec, "
                "ev, appendix, res) or a reference id.",
        ),
    ],
    project: ProjectOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show one template by kind (plan, exec, ev, appendix, res) or reference id."""
    from expnote.research import templates as templates_mod

    def action() -> CommandResult:
        catalog = templates_mod.catalog(project)
        for entry in catalog.get("templates", []):
            if entry["id"] == kind:
                return CommandResult({"template": entry})
        for entry in catalog.get("references", []):
            if entry["id"] == kind:
                return CommandResult({"template": entry})
        raise ResearchError("TEMPLATE_NOT_FOUND", f"no template {kind!r}", exit_code=3)

    def render(data: dict) -> str:
        entry = data["template"]
        text = entry.get("files", {}).get("project", {}).get("text", "")
        return text

    run_command("template show", as_json, action, render)


@note_app.command("show")
def note_show(
    stem: Annotated[
        str,
        typer.Argument(
            metavar="STEM",
            help="STEM: note file stem (file name without .md, "
                "e.g. from `search`/`plan bundle`).",
        ),
    ],
    project: ProjectOption = None,
    include_body: Annotated[
        bool,
        typer.Option("--include-body", help="Include the note's body text."),
    ] = False,
    no_refresh: NoRefreshOption = False,
    as_json: JsonOption = False,
) -> None:
    """Show a note page's metadata: outline, backlinks, publication history,
    whether its source changed since review, and any pending publication
    (a draft awaiting merge). --include-body adds the body text."""

    def action() -> CommandResult:
        from expnote.research.web_routes import note_page

        with open_view(project, refresh=not no_refresh) as view:
            page = note_page(view, False, view.project_id, stem)
            meta = view.meta()
            labels = path_labels(view)
        note = page["note"]
        data = {
            "note": note,
            "outline": note.get("outline", []),
            "backlinks": page.get("backlinks", []),
            "history": page.get("history", []),
            "sourceChanged": page.get("sourceChanged", False),
            "pendingPublication": page.get("pendingPublication"),
        }
        if include_body:
            data["body"] = page["_current"]
        return CommandResult(data, meta=meta, labels=labels)

    def render(data: dict) -> str:
        note = data["note"]
        lines = [
            f"{note.get('title') or note['stem']} ({note['stem']})",
            f"path: {note.get('path')}",
            f"type: {note.get('type')} status: {note.get('status')}",
            "outline:",
        ]
        lines += [
            f"{'  ' * (o.get('level', 1) - 1)}- {o.get('text')}"
            for o in data["outline"]
        ]
        lines.append(f"backlinks: {len(data['backlinks'])}")
        lines.append(f"history: {len(data['history'])}")
        lines.append(f"sourceChanged: {data['sourceChanged']}")
        if data.get("pendingPublication"):
            lines.append("pendingPublication: yes")
        if "body" in data:
            lines += ["", data["body"]]
        return "\n".join(lines)

    run_command("note show", as_json, action, render)


def guide_research(as_json: bool) -> None:
    """Print the research agent guide (called by `guide research`)."""
    run_command(
        "guide research",
        as_json,
        lambda: CommandResult(RESEARCH_GUIDE),
        lambda _: render_research_guide(),
    )

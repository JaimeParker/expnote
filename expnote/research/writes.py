"""Write planners: each turns a command into `FileEdit`s after checking its gate.

A planner reads a refreshed `ProjectView`, enforces the lifecycle gates of design
section 7.1 and the user-only rule of 7.2, and returns a `WritePlan`. It never
writes; `execute_plan` runs dry-run/apply through `writeback`. The GUI (P3b) calls
the same planners.
"""

from __future__ import annotations

import dataclasses
import re
import unicodedata
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC
from functools import partial
from pathlib import Path

from expnote.research import attachments, entities, plan_ids
from expnote.research.checks import (
    _check_exec_plan,
    _check_plan,
    _check_result,
    ambiguous_headings,
    finding_ui,
    label_state,
    rules_sha256,
)
from expnote.research.decision_export import plan_export, sync_export, target_for
from expnote.research.decision_store import (
    ENGINEERING,
    RESEARCH,
    DecisionStore,
    decision_id,
    store_path,
    validate_scope,
)
from expnote.research.decisions import decision_from_row, parse_decision_ref
from expnote.research.edits import (
    body_line_offset,
    edit_frontmatter,
    find_row,
    find_tables,
    format_row,
    replace_cell,
    yaml_list,
    yaml_quote,
)
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.model import FindingSink, Note
from expnote.research.schemas import DEVIATION_IMPACT, EV_LABELLED_STATUSES
from expnote.research.snapshot import earlier_cycle_links
from expnote.research.textkit import find_section, fold, link_stem, split_table_row
from expnote.research.view import ProjectView
from expnote.research.writeback import (
    FileEdit,
    WriteContext,
    _append_audit,
    _reindex,
    apply_changes,
    plan_changes,
    rename_path,
    vault_rel,
    write_lock,
)

DRY_RUN_EXIT = 4
PLAN_ORDER = entities.PLAN_ORDER
PLAN_TERMINAL = entities.PLAN_TERMINAL
EXEC_MOVES = {
    "draft": ("aborted",),
    "frozen": ("running", "aborted"),
    "running": ("done", "aborted"),
}


@dataclasses.dataclass(frozen=True)
class StoreBackend:
    """A SQLite store plus its vault export: what `_execute_store_plan` drives."""

    open: Callable  # (project_id) -> store, creating it
    open_for_preview: Callable  # (project_id) -> store; in memory before a first write
    path: Callable  # (project_id) -> Path
    plan_export: Callable
    sync_export: Callable
    export_target: Callable  # (view) -> Path
    export_command: str  # the repair command a stale export points at


DECISION_BACKEND = StoreBackend(
    DecisionStore.open,
    DecisionStore.open_for_preview,
    store_path,
    plan_export,
    sync_export,
    lambda view: target_for(view.context),
    "expnote decision export --apply",
)


ENGINEERING_BACKEND = dataclasses.replace(
    DECISION_BACKEND,
    plan_export=partial(plan_export, scope=ENGINEERING),
    sync_export=partial(sync_export, scope=ENGINEERING),
    export_target=lambda view: target_for(view.context, ENGINEERING),
    export_command="expnote decision export --scope engineering --apply",
)


def decision_backend(scope: str) -> StoreBackend:
    return ENGINEERING_BACKEND if scope == ENGINEERING else DECISION_BACKEND


def _check_store_layout(view: ProjectView, backend: StoreBackend, store) -> None:
    if (
        backend in (DECISION_BACKEND, ENGINEERING_BACKEND)
        and store.separated != view.snapshot.separated_decisions
    ):
        raise ResearchError(
            "CONFLICT", "decision storage changed, reload and retry", exit_code=5
        )


@dataclasses.dataclass
class StoreOp:
    """A change to a SQLite store, applied in one transaction with the edits."""

    name: str
    address: str
    summary: str  # what a dry-run shows
    apply: Callable[[DecisionStore, str, str], None]  # (store, actor, timestamp)
    backend: StoreBackend = DECISION_BACKEND


@dataclasses.dataclass
class WritePlan:
    edits: list[FileEdit]
    data: dict = dataclasses.field(default_factory=dict)
    authorization: str | None = None
    warnings: list[dict] = dataclasses.field(default_factory=list)
    # Fills data that only exists once the edits ran (an allocated id).
    finalize: Callable[[dict], None] | None = None
    store_op: StoreOp | None = None
    # (source, target) notes moved after the edits are applied (`plan adopt`).
    renames: list[tuple[Path, Path]] = dataclasses.field(default_factory=list)
    # Split-layout operations can update state and pin records they depend on.
    workflow_updates: dict[str, dict] = dataclasses.field(default_factory=dict)
    workflow_reads: set[str] = dataclasses.field(default_factory=set)
    workflow_files: dict[Path, str] = dataclasses.field(default_factory=dict)
    confirmed_result: tuple[str, str] | None = None  # (plan ID, result ID)
    closing_plan: str | None = None  # Recheck the Finding gate at commit.


def execute_plan(view: ProjectView, plan: WritePlan, **options) -> CommandResult:
    """Dry-run (exit 4) unless `apply`; no changes at all is a plain success.

    The options are those of `_execute_plan`. Changed plan-family pages held in the
    store also carry the name a reader sees (`pathLabel`, `pageId`)."""
    result = _execute_plan(view, plan, **options)
    data = result.data
    created = [c for c in data.get("changes", []) if c.get("requestedPath")]
    if created and view.context.entry.carrier == "sqlite":
        from expnote.research.view import open_view

        # A new page is named only once it is stored.
        with open_view(context=view.context) as fresh:
            result.labels = plan_ids.path_labels(fresh)
            names = {
                n.doc_id: plan_ids.page_id(fresh, n)
                for n in fresh.snapshot.notes
                if n.doc_id
            }
        for item in [data, *(data.get("created") or [])]:
            if names.get(item.get("docId")):
                item["pageId"] = names[item["docId"]]
    else:
        result.labels = plan_ids.path_labels(view)
    for change in data.get("changes", []):
        if label := result.labels.get(change["path"]):
            change["pathLabel"] = label
    return result


def _execute_plan(
    view: ProjectView,
    plan: WritePlan,
    *,
    command: str,
    apply: bool,
    no_quiet: bool = False,
    confirm_command: str | None = None,
    actor: str | None = None,
) -> CommandResult:
    if view.context.entry.workflow:
        from expnote.research.storage import require_storage_ready
        from expnote.research.workflow import prepare_write

        require_storage_ready(view.context)
        plan = prepare_write(view, plan, command, apply)
    context = WriteContext.for_project(view.context, actor)
    changes = plan_changes(context, plan.edits)
    data = dict(plan.data)
    attached = attachments.attach_to_changes(view, changes)
    plan.warnings.extend(attached.pop("warnings"))
    data.update({key: found for key, found in attached.items() if found})
    if plan.finalize is not None:
        plan.finalize(data)
    meta = view.meta()
    if plan.store_op is not None:
        result = _execute_store_plan(
            view, context, plan, changes, data, meta,
            command=command, apply=apply, no_quiet=no_quiet,
            confirm_command=confirm_command,
        )  # fmt: skip
        if apply:
            _sync_confirmed_result(view, plan, command, result.warnings)
        return result
    if not changes and not plan.renames:
        data.update(changes=[], applied=False, dryRun=False)
        return CommandResult(data, plan.warnings, meta)
    if not apply:
        data.update(
            changes=[
                *(c.as_dict() for c in changes),
                *(_rename_preview(context, s, t) for s, t in plan.renames),
            ],
            applied=False,
            dryRun=True,
            confirmCommand=confirm_command,
        )
        return CommandResult(data, plan.warnings, meta, exit_code=DRY_RUN_EXIT)
    warnings = list(plan.warnings)
    closing = plan.closing_plan is not None
    with write_lock(context) if closing else nullcontext():
        _recheck_close(view, plan, warnings)
        result = apply_changes(
            context,
            changes,
            command=command,
            authorization=plan.authorization,
            no_quiet=no_quiet,
            lock_held=closing,
        )
    applied = list(result.applied)
    warnings.extend(result.warnings)
    warnings.extend(_sync_plan_text(view, context, plan, command))
    for source, target in plan.renames:
        try:
            moved = rename_path(context, source, target, command=command)
        except ResearchError as error:
            error.details["applied"] = [a["path"] for a in applied]
            error.remediation = (
                error.remediation or "run the same command again: it finishes the move"
            )
            raise
        applied.append({**_rename_preview(context, source, target), **moved})
    if plan.renames and context.reindex is not None:
        try:
            context.reindex()
        except ResearchError as error:
            warnings.append({"code": "REINDEX_FAILED", "message": error.message})
    _sync_confirmed_result(view, plan, command, warnings)
    _report_canonical(data, applied)
    data.update(changes=applied, applied=True, dryRun=False)
    return CommandResult(data, warnings, meta)


def _report_canonical(data: dict, applied: list[dict]) -> None:
    """A document created in the store is named by the doc id it was assigned:
    report `@docs/DOC-nnnn.md`, not the slug path the plan asked for."""
    moved = {a["requestedPath"]: a for a in applied if a.get("requestedPath")}
    for item in data.get("created") or []:
        hit = moved.get(item.get("path"))
        if hit is not None:
            item.update(path=hit["path"], absPath=hit["absPath"], docId=hit["docId"])
    # A publication names its (absolute) provisional path at the top level.
    top = data.get("path")
    if isinstance(top, str):
        normal = top.replace("\\", "/")
        for requested, hit in moved.items():
            if normal == requested or normal.endswith("/" + requested):
                data.update(path=hit["absPath"], docId=hit["docId"])
                break


def _recheck_close(view, plan, warnings):
    if plan.closing_plan is not None:
        from expnote.research.methodology_plan import require_close_findings

        warnings[:] = [w for w in warnings if w["code"] != "LOOP.USER_PLAN_REMINDER"]
        warnings.extend(require_close_findings(view, plan.closing_plan))


def _sync_confirmed_result(view, plan, command, warnings):
    if plan.confirmed_result is not None:
        from expnote.research.methodology_plan import (
            REVIEW_SYNC_REMEDIATION,
            apply_plan_review_sync,
        )

        try:
            _, extra = apply_plan_review_sync(view, [plan.confirmed_result], command)
        except ResearchError as error:
            extra = [
                {
                    "code": "LOOP.REVIEW_MARK_MISSING",
                    "message": f"Result confirmed. {error.message}. Repair with "
                    "expnote methodology review --sync --apply.",
                    "remediation": REVIEW_SYNC_REMEDIATION,
                }
            ]
        warnings.extend(extra)


def _rename_preview(context: WriteContext, source: Path, target: Path) -> dict:
    """A change row for a move, shaped like `Change.as_dict` (no diff to show)."""
    return {
        "path": vault_rel(context, target),
        "absPath": str(target),
        "op": "rename",
        "address": f"from:{vault_rel(context, source)}",
        "beforeSha256": None,
        "afterSha256": None,
        "unifiedDiff": "",
        "diffTruncated": False,
    }


def export_target(view: ProjectView):
    return DECISION_BACKEND.export_target(view)


def written_at(view: ProjectView) -> str:
    return view.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _export_warning(
    error: ResearchError, repair: str = "expnote decision export --apply"
) -> dict:
    return {
        "code": error.code,
        "message": f"{error.message}; try: {error.remediation or repair}",
    }


def _execute_store_plan(
    view: ProjectView,
    context: WriteContext,
    plan: WritePlan,
    changes: list,
    data: dict,
    meta: dict,
    *,
    command: str,
    apply: bool,
    no_quiet: bool,
    confirm_command: str | None,
) -> CommandResult:
    """A plan that changes the decision store (and perhaps a note) plus the export."""
    op = plan.store_op
    assert op is not None
    backend = op.backend
    project_id = view.project_id
    target = backend.export_target(view)
    stamp = written_at(view)
    warnings = list(plan.warnings)
    store_change = {
        "path": backend.path(project_id).name,
        "absPath": str(backend.path(project_id)),
        "op": op.name,
        "address": op.address,
        "beforeSha256": None,
        "afterSha256": None,
        "unifiedDiff": op.summary,
        "diffTruncated": False,
    }
    if not apply:
        with backend.open_for_preview(project_id) as store, store.dry_run():
            _check_store_layout(view, backend, store)
            op.apply(store, context.actor, stamp)
            export = backend.plan_export(store, context, target)
        if export.problem is not None:
            warnings.append(_export_warning(export.problem, backend.export_command))
        listed = [store_change, *(c.as_dict() for c in changes)]
        if export.change is not None:
            listed.append(export.change.as_dict())
        data.update(
            changes=listed,
            applied=False,
            dryRun=True,
            confirmCommand=confirm_command,
        )
        return CommandResult(data, warnings, meta, exit_code=DRY_RUN_EXIT)
    applied = [store_change]
    held = [c for c in changes if c.carrier == "sqlite"]
    with backend.open(project_id) as store:
        if held:
            applied_docs = _two_store_apply(
                view, context, plan, changes, store, backend, op, stamp, warnings,
                command=command, no_quiet=no_quiet,
            )  # fmt: skip
            applied += applied_docs.applied
            warnings += applied_docs.warnings
            warnings += _sync_plan_text(view, context, plan, command)
        else:
            with write_lock(context), store.transaction():
                _recheck_close(view, plan, warnings)
                _check_store_layout(view, backend, store)
                op.apply(store, context.actor, stamp)
                if changes:
                    result = apply_changes(
                        context,
                        changes,
                        command=command,
                        authorization=plan.authorization,
                        no_quiet=no_quiet,
                        lock_held=True,
                    )
                    applied += result.applied
                    warnings += result.warnings
        if view.context.entry.workflow and op.name in {"workflow", "plan-submit"}:
            try:
                _append_audit(
                    context,
                    {
                        "command": command,
                        "path": backend.path(project_id).name,
                        "op": op.name,
                        "address": op.address,
                        "authorization": plan.authorization,
                    },
                )
            except OSError as error:
                warnings.append({"code": "AUDIT_LOG_IO", "message": str(error)})
        try:
            _, record = backend.sync_export(store, context, target, command=command)
        except ResearchError as error:
            # The change is committed; a stale export is repaired by `export`.
            warnings.append(_export_warning(error, backend.export_command))
        else:
            if record is not None:
                applied.append(record)
    _report_canonical(data, applied)
    data.update(changes=applied, applied=True, dryRun=False)
    return CommandResult(data, warnings, meta)


def _sync_plan_text(view, context, plan, command) -> list[dict]:
    """The export of the stored pages, after `plan revise` text went onto the page
    (as `doc edit` does); a failure is a warning, the change is committed."""
    if not any(edit.address == "plan-revision" for edit in plan.edits):
        return []
    return attachments.sync_export(view.context, context, command, "the plan page is")


def _two_store_apply(
    view, context, plan, changes, store, backend, op, stamp, warnings, *,
    command, no_quiet,
):  # fmt: skip
    """A plan that changes the decision store AND SQLite-carried documents: both
    commit through one coordinated `atomic_two_store` (marker + backup), so a
    decision-store or audit failure cannot leave a document version committed
    while the decisions rolled back (or the reverse). The audit lines and the
    reindex wait for the commit."""
    from expnote.research.annotation_store import AnnotationStore, atomic_two_store
    from expnote.research.writeback import flush_audit

    with write_lock(context), AnnotationStore.open(view.project_id) as docs:
        docs.actor = context.actor
        with atomic_two_store(docs, store):
            _recheck_close(view, plan, warnings)
            _check_store_layout(view, backend, store)
            op.apply(store, context.actor, stamp)
            result = apply_changes(
                context,
                changes,
                command=command,
                authorization=plan.authorization,
                no_quiet=no_quiet,
                lock_held=True,
                annotation_store=docs,
            )
    flush_audit(context, result)
    if result.applied:
        _reindex(context, result)
    return result


# ---- shared helpers ----------------------------------------------------------


def written_date(view: ProjectView) -> str:
    """Today's date in the user's time zone, for dates the tool writes into notes."""
    return view.clock().astimezone().date().isoformat()


def require_authorization(
    authorization: str | None, what: str, *, own_words: bool = False
) -> str:
    """`own_words`: an earlier decision would not do, so do not suggest one."""
    text = (authorization or "").strip()
    if not text:
        raise ResearchError(
            "USER_ONLY",
            f"{what} needs the user's words; an agent cannot do it on its own"
            if own_words
            else f"{what} needs the user's words or a confirmed decision; an agent "
            "cannot do it on its own",
            exit_code=7,
            remediation=(
                "pass --authorization with what the user said about this revision, or "
                "let the user click Approve in the GUI"
                if own_words
                else "pass --authorization with the user's own words (or the id of an "
                "earlier confirmed decision), or let the user click in the GUI"
            ),
        )
    return text


def gate_failed(
    message: str, gates: list[dict], remediation: str | None = None
) -> ResearchError:
    return ResearchError(
        "GATE_FAILED",
        message,
        exit_code=1,
        remediation=remediation,
        details={"gates": gates},
    )


def _gate(code: str, message: str) -> dict:
    return {"code": code, "ok": False, "message": message}


def _gate_rows(findings) -> list[dict]:
    return [
        {
            "code": f.code,
            "ok": False,
            "message": f.message,
            # Additive Web UI metadata; existing keys are unchanged.
            **({"ui": ui} if (ui := finding_ui(f)) is not None else {}),
        }
        for f in findings
        if f.level == "FAIL"
    ]


def _fm_edit(
    view: ProjectView,
    note: Note,
    items: list[tuple[str, str]],
    expected_sha256: str | None,
    remove: frozenset[str] = frozenset(),
    version_mode: str | None = "amend",
) -> FileEdit:
    """Set/remove frontmatter keys. A system write of a page's metadata: on a
    store-held page it amends the current version (its number and annotations
    stay); `version_mode=None` makes the next version instead (plan reopen,
    which starts a new cycle)."""
    keys = ",".join([key for key, _ in items] or sorted(remove))
    return view.edit(
        note,
        "set-key",
        f"frontmatter:{keys}",
        transform=lambda text: edit_frontmatter(text, items, remove),
        # The gates were checked against the indexed text: swap only if it is current.
        expected_sha256=expected_sha256 or view.file_sha256(note.rel),
        version_mode=version_mode,
    )


def decision_ref_text(view: ProjectView, note: Note, number: int) -> str:
    """The form this note's schema accepts: an id string for 3, a number for 2."""
    if note.schema == "3":
        return f"{view.profile.decision_id_prefix}-{number:04d}"
    return str(number)


def decision_ref_literal(view: ProjectView, note: Note, number: int) -> str:
    text = decision_ref_text(view, note, number)
    return yaml_quote(text) if note.schema == "3" else text


def _decision_number(view: ProjectView, ident: str) -> int:
    return entities.parse_decision_ident(view, ident)


def _decision(view: ProjectView, ident: str, *, scope: str | None = None):
    number = _decision_number(view, ident)
    row = view.snapshot.decisions.get(number)
    if row is None:
        raise ResearchError(
            "NOT_FOUND",
            f"no decision {ident!r}",
            exit_code=3,
            remediation="expnote decision list",
        )
    if scope is not None and (row.scope or RESEARCH) != scope:
        raise gate_failed(
            f"{ident} belongs to {row.scope}; this action requires {scope}",
            [_gate("DEC.SCOPE", ident)],
        )
    return number, row


def _stem_link(note: Note) -> str:
    return f"[[{note.stem}]]"


def _clone(note: Note, **fm) -> Note:
    return dataclasses.replace(note, fm={**note.fm, **fm})


# ---- decisions ---------------------------------------------------------------


def _split_list(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _wrap_link(target: str) -> str:
    return target if target.startswith("[[") else f"[[{target}]]"


def _record_summary(record: dict) -> str:
    """The new decision as text, for the dry-run (the store has no file to diff)."""
    lines = [
        f"+id: {record['id']}",
        f"+title: {record['title']}",
        f"+status: {record['status']}",
        f"+layer: {record['layer']}",
    ]
    for key in ("scope", "plans", "targets", "supersedes"):
        if record.get(key):
            lines.append(f"+{key}: {record[key]}")
    for key in ("decided", "reason", "options", "lands"):
        if record.get(key):
            lines.append(f"+{key}: {record[key]}")
    return "\n".join(lines)


def plan_decision_new(
    view: ProjectView,
    *,
    title: str,
    layer: str,
    decided: str,
    reason: str,
    options: str = "",
    lands: str = "",
    plans: str | None = None,
    targets: str | None = None,
    supersedes: str | None = None,
    review_by: str | None = None,
    status: str = "proposed",
    authorization: str | None = None,
    scope: str | None = None,
) -> WritePlan:
    """A proposed decision, or (`confirmed`) one the user already confirmed in chat."""
    profile, snap = view.profile, view.snapshot
    if scope is None and snap.separated_decisions:
        raise ResearchError(
            "USAGE_DECISION_SCOPE",
            "pass --scope research or --scope engineering",
            exit_code=2,
        )
    scope = validate_scope(scope, snap.separated_decisions)
    if status not in ("proposed", "confirmed"):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--status takes proposed, or confirmed for a decision the user "
            "already confirmed in chat",
            exit_code=2,
        )
    if status == "confirmed":
        authorization = require_authorization(
            authorization, "recording a decision as confirmed"
        )
        if snap.separated_decisions:
            _require_cited_decision_confirmed(view, authorization, scope=scope)
    required = (("--title", title), ("--decided", decided), ("--reason", reason))
    for name, text in required:
        if not text.strip():
            raise ResearchError("USAGE_EMPTY_TEXT", f"{name} is empty", exit_code=2)
    if profile.decision_layers and layer not in profile.decision_layers:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--layer takes one of {', '.join(profile.decision_layers)}",
            exit_code=2,
        )
    if review_by is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", review_by):
        raise ResearchError(
            "USAGE_BAD_OPTION", "--review-by takes YYYY-MM-DD", exit_code=2
        )
    plan_ids = _split_list(plans)
    for plan_id in plan_ids:
        entities.find_plan(view, plan_id)
    predecessors = [
        _decision(view, ident, scope=scope)[0] for ident in _split_list(supersedes)
    ]
    number = snap.last_decision_number + 1
    ident = decision_id(profile.decision_id_prefix, number)
    stamp = written_at(view)
    record = {
        "number": number,
        "id": ident,
        "title": " ".join(title.split()),
        "date": written_date(view),
        "status": status,
        "layer": layer,
        "decided": decided.strip(),
        "reason": reason.strip(),
        "options": options.strip(),
        "lands": lands.strip(),
        "plans": plan_ids,
        "targets": [_wrap_link(t) for t in _split_list(targets)],
        "supersedes": predecessors,
        "review_by": review_by,
        "status_raw": "",  # only migrated rows keep the old status cell
        "source": "chat" if status == "confirmed" else "cli",
    }
    if status == "confirmed":
        record |= {
            "confirmed_by": "agent-for-user",
            "confirmed_on": written_date(view),
            "authorization": authorization,
        }
    if snap.separated_decisions:
        record["scope"] = scope
    op = StoreOp(
        "decision-new",
        f"decision:{ident}",
        _record_summary(record),
        lambda store, actor, at: store.insert(record, actor=actor, at=at),
        backend=decision_backend(scope),
    )
    data = {"id": ident, "number": number, "status": status, "createdAt": stamp}
    if snap.separated_decisions:
        data["scope"] = scope
    return WritePlan([], data, authorization=authorization, store_op=op)


def plan_decision_set(
    view: ProjectView,
    ident: str,
    status: str,
    *,
    authorization: str | None = None,
    by: str | None = None,
    expected_version: int | None = None,
    expected_revision: str | None = None,
    by_user: bool = False,
    apply: bool = True,
    scope: str | None = None,
) -> WritePlan:
    """`by_user` is the GUI path: the user clicked, so no authorization is required.

    `authorization` then carries the user's optional note. `expected_revision` is the
    digest of the submission that the user read (`workflow.submission_digest`: text,
    kind, impact, claim); confirming a `plan revise` proposal needs it, so that an
    approval never covers one that replaced it.
    """
    expected_revision = (expected_revision or "").strip().lower() or None
    if status in ("confirmed", "rejected"):
        if by_user:
            authorization = (authorization or "").strip() or None
        else:
            authorization = require_authorization(
                authorization,
                f"marking a decision {status}",
                own_words=_names_revision(view, ident),
            )
    elif status != "superseded":
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--status takes confirmed, rejected or superseded",
            exit_code=2,
        )
    number, decision = _decision(view, ident)
    scope = validate_scope(
        decision.scope if by_user and scope is None else scope,
        view.snapshot.separated_decisions,
    )
    if (decision.scope or RESEARCH) != scope:
        raise gate_failed(
            f"{ident} belongs to {decision.scope}; pass --scope {decision.scope}",
            [_gate("DEC.SCOPE", ident)],
        )
    if not by_user and view.snapshot.separated_decisions and authorization:
        _require_cited_decision_confirmed(view, authorization, scope=scope)
    ident = entities.decision_id(view, decision)
    if decision.source != "db":
        raise ResearchError(
            "DECISION_NOT_EDITABLE",
            f"{ident} is a row of the legacy decision table, not of the store",
            exit_code=2,
            remediation="expnote migrate apply --step decisions",
        )
    current = decision.status
    base = {"id": ident, "from": current, "to": status}
    if current == status:
        return WritePlan([], base)
    if expected_version is not None and expected_version != decision.version:
        raise ResearchError(
            "CONFLICT",
            f"{ident} changed since it was read (expected version "
            f"{expected_version}, now {decision.version})",
            exit_code=5,
            remediation="reload the decision and decide again",
            details={
                "expectedVersion": expected_version,
                "currentVersion": decision.version,
            },
        )
    allowed = {
        "confirmed": ("proposed",),
        "rejected": ("proposed",),
        "superseded": ("confirmed",),
    }[status]
    if current not in allowed:
        raise gate_failed(
            f"{ident} is {current!r}; {status} needs {' or '.join(allowed)}",
            [_gate("DEC.TRANSITION", f"{current} -> {status}")],
        )
    version = decision.version if expected_version is None else expected_version
    warnings: list[dict] = []
    edits: list[FileEdit] = []
    revises = status != "superseded" and scope == RESEARCH and _revises_plan(
        view, number
    )
    if revises:
        if not by_user:
            _require_own_words(authorization, f"{status} for this revision")
        _require_revision_read(view, ident, number, status, expected_revision, by_user)
        if status == "confirmed":
            from expnote.research.workflow import revision_edits

            edits = revision_edits(view, number)
            warnings += _labels_again(view, number)
    successor: int | None = None
    if status == "superseded":
        successor, warnings = _check_successor(view, ident, number, by, scope=scope)
    confirmed_by = "user" if by_user else "agent-for-user"
    today = written_date(view)

    def transact(store: DecisionStore, actor: str, at: str) -> None:
        store.transition(
            number,
            status,
            expected_version=version,
            actor=actor,
            at=at,
            confirmed_by=confirmed_by if status != "superseded" else None,
            confirmed_on=today,
            authorization=authorization,
            superseded_by=successor,
        )

        if (
            status == "confirmed"
            and scope == RESEARCH
            and view.context.entry.workflow
        ):
            from expnote.research.workflow import confirm_submission

            confirm_submission(
                view, store, number, actor, at,
                apply=apply, expected_revision=expected_revision,
            )  # fmt: skip

    summary = [f"-status: {current}", f"+status: {status}"]
    if status == "superseded":
        summary.append(f"+superseded_by: {decision_id_of(view, successor)}")
    else:
        summary.append(f"+confirmed_by: {confirmed_by}")
        if authorization:
            summary.append(f"+authorization: {authorization}")
        if revises and expected_revision:
            summary.append(f"+submission: {expected_revision}")
    op = StoreOp(
        "decision-set",
        f"decision:{ident}",
        "\n".join(summary),
        transact,
        backend=decision_backend(scope),
    )
    return WritePlan(
        edits, base, authorization=authorization, warnings=warnings, store_op=op
    )


def _labels_again(view: ProjectView, number: int) -> list[dict]:
    """An approved revision sends evidence to review: say what is to be done."""
    impact = view.cache["proposals"][number].get("impact") or {}
    pages = []
    for ident, action in (impact.get("evidence") or {}).items():
        if action != "reuse" and action != "history":
            note = entities.find_by_id(view, "evidence", ident)
            pages.append(plan_ids.page_id(view, note) or note.stem)
    if not pages:
        return []
    return [
        {
            "code": "EVIDENCE_LABELS_AGAIN",
            "message": f"commit the labels of {', '.join(pages)} again (`expnote "
            "ev label commit`): this revision sends the evidence to review; until then "
            "`check` may report its labels or observation",
        }
    ]


def _revises_plan(view: ProjectView, number: int) -> bool:
    """Whether the decision holds a `plan revise` proposal."""
    from expnote.research.workflow import revision_kind

    return bool(revision_kind(view.cache.get("proposals", {}).get(number)))


def _names_revision(view: ProjectView, ident: str) -> bool:
    try:
        return _revises_plan(view, _decision(view, ident)[0])
    except ResearchError:
        return False  # reported where the decision is looked up


def _require_revision_read(view, ident, number, status, expected, by_user) -> None:
    """Confirming needs the digest of the submission that the user read."""
    from expnote.research.workflow import revision_changed, submission_digest

    plan_id, text = view.cache["submissions"][number]
    current = submission_digest(plan_id, text, view.cache["proposals"].get(number))
    if expected and expected != current:
        raise revision_changed(ident, expected, current)
    if status == "confirmed" and not expected:
        raise ResearchError(
            "REVISION_NOT_NAMED",
            f"{ident} holds a proposed revision of {plan_id}; an approval must name "
            "the submission that the user read",
            exit_code=2,
            remediation="open the plan page and approve the revision shown there"
            if by_user
            else f"`expnote plan versions {plan_id}` lists the pending revision; show "
            "the user what it changes and what happens to finished work, then pass "
            "--expected-revision <its submission digest>",
        )


_CITED = "\0"  # stands for a citation
# `DEC-0001` with a stage or not, a hash; `DEC 0001` with its capital words
# (`DEMO DEC 0001`).
_ID_RE = re.compile(r"[A-Z][A-Z0-9-]*-\d+[A-Z0-9-]*|\b(?=\w*\d)[0-9a-f]{7,64}\b", re.I)
_SPACED_ID_RE = re.compile(r"((?:\b[A-Z][A-Z0-9]*[ _]+)*)\b[A-Z][A-Z0-9]*[ _]?\d+\b")
_CJK = r"\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"


def _quotes_user(text: str) -> bool:
    """Whether an authorization says anything once its citations, and the words that
    only introduce them (`plan_words.json`), are gone. One short Latin word (`ok`,
    `yes`) does not: nobody can tell what it answers."""
    from expnote.research.plan_diff import WORDS

    skip, approval, cites = WORDS["not_words"], WORDS["approval"], WORDS["citation"]

    def spaced(match):  # `APPROVE DEC 0001`: the first word is no part of the id
        words = match[1].split()
        return " ".join(w for w in words if w.lower() in approval["en"]) + _CITED

    rest = _ID_RE.sub(_CITED, unicodedata.normalize("NFKC", text))
    rest = _SPACED_ID_RE.sub(spaced, rest)
    # `per the earlier decision` cites one without its id.
    rest = re.sub(
        rf"{cites['en']}|{cites['zh']}", _CITED, rest, flags=re.I
    )
    # The approval of the cited record: `approved in <id>`, or the verb after the id.
    latin, signs = "|".join(approval["en"]), "|".join(approval["zh"])
    link = "|".join(skip["en"])
    rest = re.sub(
        rf"\b(?:{latin})\s+(?:(?:{link})\s+)+{_CITED}"
        rf"|{_CITED}\s*(?:(?:is|was|{cites['zh_link']})\s*)*(?:(?:{latin})\b|{signs})",
        _CITED, rest, flags=re.I,
    )  # fmt: skip
    cited = _CITED in rest
    words = [
        word
        for word in re.findall(rf"[^\W\d_{_CJK}]+(?:['\u2019][a-z]+)?", rest)
        if word.lower() not in skip["en"]
        # A record type next to a citation: `DEC-0001 revision DEC`.
        and not (cited and len(word) > 1 and word.isupper()
                 and word.lower() not in approval["en"])
    ]  # fmt: skip
    left = re.sub("|".join(sorted(skip["zh"], key=len, reverse=True)), " ", rest)
    if re.search(f"[{_CJK}]", left):
        return True
    return len(words) > 1 or any(len(word) > 3 for word in words)


def _require_own_words(authorization: str, what: str) -> None:
    """Refuse an authorization that only cites records: an earlier one does not say
    anything about the text the user has to judge now."""
    if not _quotes_user(authorization):
        from expnote.research import lifecycle

        lifecycle.require(
            False,
            "REVISION_AUTHORIZATION",
            f"Quote what the user said ({what}): ids of earlier decisions or plans do "
            "not approve or reject a plan revision. After a one-word answer, quote "
            "the question too.",
        )


def decision_id_of(view: ProjectView, number: int | None) -> str:
    return decision_id(view.profile.decision_id_prefix, number or 0)


def _check_successor(view, ident: str, number: int, by: str | None, *, scope: str):
    if not by:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "superseding a decision needs --by <successor decision id>",
            exit_code=2,
        )
    successor_number, successor = _decision(view, by, scope=scope)
    successor_id = entities.decision_id(view, successor)
    warnings: list[dict] = []
    if not successor.refers_back_to(number):
        if successor.legacy or successor.source == "table":
            warnings.append(
                {
                    "code": "DEC.NO_BACKREF",
                    "message": f"{successor_id} does not list {ident}",
                }
            )
        else:
            raise gate_failed(
                f"{successor_id} must list {ident} in `supersedes`",
                [_gate("DEC.NO_BACKREF", successor_id)],
            )
    return successor_number, warnings


# ---- evidence labels ---------------------------------------------------------


def _label_predicate(view: ProjectView):
    keys = view.profile.heading_labels
    return lambda title: any(k in title for k in keys)


def _remark_prefix(view: ProjectView) -> str | None:
    labels = view.profile.raw.get("labels")
    value = labels.get("remark_prefix") if isinstance(labels, dict) else None
    return value if isinstance(value, str) and value else None


def _label_table_edit(view: ProjectView, row_key: str, values, remark: str | None):
    profile = view.profile
    predicate = _label_predicate(view)
    prefix = _remark_prefix(view)
    if remark is not None and prefix is None:
        raise ResearchError(
            "PROFILE_KEY_MISSING",
            "--remark needs labels.remark_prefix in the profile note",
            exit_code=2,
        )

    def transform(text: str) -> str:
        lines = text.split("\n")
        offset = body_line_offset(text)
        section = find_section("\n".join(lines[offset:]), predicate)
        if section is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND",
                f"the note has no section headed {profile.heading_labels[0]!r}",
                exit_code=3,
            )
        start, end = offset + section[0] + 1, offset + section[1]
        tables = find_tables(lines, start, end)
        if not tables:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", "the label section has no table", exit_code=3
            )
        table = tables[0]
        row_at = find_row(lines, table, 0, row_key)
        if row_at is None:
            known = [(split_table_row(lines[i]) or [""])[0] for i in table.row_lines()]
            raise ResearchError(
                "ADDRESS_NOT_FOUND",
                f"no label row {row_key!r}",
                exit_code=3,
                details={"rows": known},
            )
        for column, value in values:
            header = [h.strip() for h in table.header]
            if column.strip() not in header or header.index(column.strip()) == 0:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"no value column {column!r}",
                    exit_code=3,
                    details={"columns": header[1:]},
                )
            lines[row_at] = replace_cell(
                lines[row_at], header.index(column.strip()), value
            )
        if remark is not None:
            _set_remark(lines, table.last_line + 1, end, prefix or "", remark)
        return "\n".join(lines)

    return transform


def _set_remark(lines: list[str], start: int, end: int, prefix: str, text: str) -> None:
    if "\n" in text or "\r" in text:
        raise ResearchError(
            "USAGE_MULTILINE_VALUE", "--remark must be a single line", exit_code=2
        )
    pattern = re.compile(rf"^(\s*{re.escape(prefix)}(?:\s*[:\uff1a]\s*|\s+|$))(.*)$")
    for index in range(start, end):
        match = pattern.match(lines[index])
        if match:
            head = match.group(1)
            has_colon = re.search(r"[:\uff1a]", head) is not None
            lines[index] = head + text if has_colon else f"{head.rstrip()}: {text}"
            return
    lines[start:start] = ["", f"{prefix}: {text}"]


def _parse_values(values: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for item in values:
        column, sep, value = item.partition("=")
        if not sep or not column.strip():
            raise ResearchError(
                "USAGE_BAD_OPTION",
                f"--value takes COLUMN=TEXT, got {item!r}",
                exit_code=2,
            )
        pairs.append((column, value))
    return pairs


def _can_review_evidence_changes(view, note):
    from expnote.research.lifecycle import state_of, strict
    from expnote.research.results import reviewed_source_changed

    if not view.context.entry.workflow or strict(
        view, view.snapshot.plan_page_of(note)
    ):
        return False
    return reviewed_source_changed(view, note, state_of(view, note), evidence=True)


def plan_ev_label_set(
    view: ProjectView,
    ident: str,
    *,
    row: str,
    values: list[str],
    remark: str | None,
    authorization: str | None,
    expected_sha256: str | None = None,
) -> WritePlan:
    authorization = require_authorization(authorization, "filling the evidence labels")
    note = entities.find_by_id(view, "evidence", ident)
    if note.get("status") != "rendered" and not _can_review_evidence_changes(
        view, note
    ):
        raise gate_failed(
            f"{note.stem} is {note.get('status')!r}; labels are edited while it is "
            "rendered",
            [{"code": "EV.NOT_RENDERED", "ok": False, "message": note.stem}],
            remediation=_relabel_hint(note),
        )
    if not values and remark is None:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "give --value COLUMN=TEXT and/or --remark",
            exit_code=2,
        )
    transform = _label_table_edit(view, row, _parse_values(values), remark)
    edit = view.edit(
        note,
        "edit-row",
        f"label-row:{row}",
        transform=transform,
        expected_sha256=expected_sha256 or view.file_sha256(note.rel),
        version_mode="amend",  # labels are the page's metadata
    )
    from expnote.research.lifecycle import review_evidence

    data = {**_ev_name(view, note), "row": row}
    plan = WritePlan([edit], data, authorization=authorization)
    return review_evidence(view, note, plan, commit=False)


def _ev_name(view: ProjectView, note) -> dict:
    return {"ev": note.stem, "pageId": plan_ids.page_id(view, note)}


def plan_ev_label_commit(
    view: ProjectView,
    ident: str,
    *,
    authorization: str | None,
    not_applicable: str | None = None,
    expected_sha256: str | None = None,
) -> WritePlan:
    """Commit the filled labels, or (`not_applicable`: the reason) that none apply."""
    authorization = require_authorization(
        authorization, "committing the evidence labels"
    )
    note = entities.find_by_id(view, "evidence", ident)
    if not_applicable is not None:
        return _label_na_commit(
            view, note, not_applicable, authorization, expected_sha256
        )
    if note.get("status") == "labelled" and not _can_review_evidence_changes(
        view, note
    ):
        return WritePlan([], {**_ev_name(view, note), "to": "labelled"})
    if note.get("status") != "rendered" and not _can_review_evidence_changes(
        view, note
    ):
        raise gate_failed(
            f"{note.stem} is {note.get('status')!r}; only rendered pages are labelled",
            [{"code": "EV.NOT_RENDERED", "ok": False, "message": note.stem}],
            remediation=_relabel_hint(note),
        )
    state = label_state(note.body, view.profile)
    if state != "filled":
        raise gate_failed(
            f"the label table of {note.stem} is {state}; every row needs a value",
            [{"code": "EV.LABEL_NOT_FILLED", "ok": False, "message": state}],
        )
    _require_cited_decision_confirmed(view, authorization)
    items = [
        ("status", "labelled"),
        ("labelled_by", "agent-for-user"),
        ("labelled_on", written_date(view)),
        ("label_authorization", yaml_quote(authorization)),
    ]
    from expnote.research.lifecycle import review_evidence

    plan = WritePlan(
        [_fm_edit(view, note, items, expected_sha256, frozenset({"label_na_reason"}))],
        {**_ev_name(view, note), "from": "rendered", "to": "labelled"},
        authorization=authorization,
    )
    return review_evidence(view, note, plan, commit=True)


def _relabel_hint(note: Note) -> str | None:
    """How to undo or change a committed label status."""
    if note.get("status") not in EV_LABELLED_STATUSES:
        return None
    return (
        "to change it, change the page (`ev publish`), register it again "
        "(`ev register`), then commit the labels, or --not-applicable with the reason"
    )


def _label_na_commit(
    view: ProjectView,
    note: Note,
    reason: str,
    authorization: str,
    expected_sha256: str | None,
) -> WritePlan:
    """Record that no label applies to the page: the same review as a commit."""
    from expnote.research.lifecycle import review_evidence

    reason = " ".join(reason.split())
    if not reason:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--not-applicable needs the reason why no label applies",
            exit_code=2,
        )
    status = note.get("status")
    changed = _can_review_evidence_changes(view, note)
    if (
        status == "label-na"
        and note.get("label_na_reason") == reason
        and not changed
    ):
        return WritePlan([], {**_ev_name(view, note), "to": "label-na"})
    if status != "rendered" and not changed:
        raise gate_failed(
            f"{note.stem} is {status!r}; only rendered pages are marked not applicable",
            [{"code": "EV.NOT_RENDERED", "ok": False, "message": note.stem}],
            remediation=_relabel_hint(note),
        )
    if entities.ev_has_labels(view, note):
        raise gate_failed(
            f"the label table of {note.stem} holds labels; commit them, or remove "
            "them from the page before marking it not applicable",
            [{"code": "EV.LABELS_PRESENT", "ok": False, "message": note.stem}],
        )
    _require_cited_decision_confirmed(view, authorization)
    items = [
        ("status", "label-na"),
        ("label_na_reason", yaml_quote(reason)),
        ("labelled_on", written_date(view)),
        ("label_authorization", yaml_quote(authorization)),
    ]
    plan = WritePlan(
        [_fm_edit(view, note, items, expected_sha256, frozenset({"labelled_by"}))],
        {**_ev_name(view, note), "from": status, "to": "label-na", "reason": reason},
        authorization=authorization,
    )
    return review_evidence(view, note, plan, commit=True)


def remark_supported(view: ProjectView) -> bool:
    return _remark_prefix(view) is not None


def plan_ev_labels_by_user(
    view: ProjectView,
    ident: str,
    *,
    rows: list[tuple[str, list[tuple[str, str]]]],
    remark: str | None = None,
    commit: bool = False,
    expected_sha256: str | None = None,
) -> WritePlan:
    """The GUI path: several label rows (and optionally the commit) as one edit.

    `rows` is `[(row key, [(column, text)])]`. One `FileEdit` carries every row and the
    status flip, so the file is read, hashed and replaced once.
    """
    note = entities.find_by_id(view, "evidence", ident)
    base = {
        **_ev_name(view, note),
        "rows": [key for key, _ in rows],
        "committed": commit,
    }
    if (
        note.get("status") == "labelled"
        and commit
        and not rows
        and remark is None
        and not _can_review_evidence_changes(view, note)
    ):
        return WritePlan([], base)
    if note.get("status") != "rendered" and not _can_review_evidence_changes(
        view, note
    ):
        raise gate_failed(
            f"{note.stem} is {note.get('status')!r}; labels are edited while it is "
            "rendered",
            [{"code": "EV.NOT_RENDERED", "ok": False, "message": note.stem}],
            remediation=_relabel_hint(note),
        )
    if not rows and remark is None and not commit:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "give at least one row, a remark or commit",
            exit_code=2,
        )
    if remark is not None and not rows:
        raise ResearchError(
            "USAGE_MISSING_OPTION", "a remark is saved together with a row", exit_code=2
        )
    value_columns = _value_column_names(view, note)
    for _, pairs in rows:
        for column, _text in pairs:
            if column.strip() not in value_columns:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"{column!r} is not a label column",
                    exit_code=3,
                    details={"columns": sorted(value_columns)},
                )
    today = written_date(view)
    profile = view.profile

    def transform(text: str) -> str:
        for index, (key, pairs) in enumerate(rows):
            last = index == len(rows) - 1
            text = _label_table_edit(view, key, pairs, remark if last else None)(text)
        if commit:
            body = "\n".join(text.split("\n")[body_line_offset(text) :])
            state = label_state(body, profile)
            if state != "filled":
                raise gate_failed(
                    f"the label table of {note.stem} is {state}; every row needs a "
                    "value",
                    [{"code": "EV.LABEL_NOT_FILLED", "ok": False, "message": state}],
                )
            text = edit_frontmatter(
                text,
                [
                    ("status", "labelled"),
                    ("labelled_by", "user"),
                    ("labelled_on", today),
                ],
                {"label_na_reason"},
            )
        return text

    edit = view.edit(
        note,
        "edit-row",
        "label-rows:"
        + ",".join(key for key, _ in rows)
        + (":commit" if commit else ""),
        transform=transform,
        expected_sha256=expected_sha256 or view.file_sha256(note.rel),
        version_mode="amend",  # labels are the page's metadata
    )
    from expnote.research.lifecycle import review_evidence

    return review_evidence(view, note, WritePlan([edit], base), commit=commit)


def _value_column_names(view: ProjectView, note: Note) -> set[str]:
    table = entities.ev_tables(view, note)["labelTable"]
    if not table:
        return set()
    header = table["header"]
    return {header[i].strip() for i in table["valueColumns"] if 0 < i < len(header)}


# ---- plan / exec / result lifecycle ------------------------------------------


def _active_results(view: ProjectView, plan: Note) -> list[Note]:
    snap = view.snapshot
    return [
        m
        for m in entities.current_plan_members(view, plan)
        if snap.entity_type(m) == "result"
        and m.get("status") not in ("superseded", "withdrawn")
    ]


def plan_plan_advance(
    view: ProjectView,
    plan_id: str,
    to: str,
    *,
    decision: str | None = None,
    superseded_by: str | None = None,
    expected_sha256: str | None = None,
    apply: bool = False,
) -> WritePlan:
    page = entities.find_plan(view, plan_id)
    status = page.get("status")
    base = {"plan": plan_id, "from": status, "to": to}
    if status == to:
        return WritePlan([], {**base, "gates": []})
    from expnote.research import lifecycle

    strict = lifecycle.strict(view, page)
    if strict:
        lifecycle.require(
            to not in {"read-out", "confirmed", "closed", "withdrawn"},
            "DEDICATED_ACTION",
            "Use res submit, res review, plan close or plan withdraw.",
        )
        if to == "running":
            lifecycle.running_gate(view, page, lifecycle.approved(view, page))
    _check_transition(status, to)
    warnings = []
    if to == "closed":
        from expnote.research.methodology_plan import preflight_close

        warnings = preflight_close(view, plan_id, apply=apply, command="plan advance")
        warnings += _pending_revision_warnings(view, plan_id)
    updates: dict[str, str] = {"status": to}
    literals: dict[str, str] = {"status": to}
    if to in ("approved", "closed", "superseded", "withdrawn"):
        key = "approved_decision" if to == "approved" else "closed_decision"
        if decision:
            number, _ = _decision(view, decision, scope=RESEARCH)
            updates[key] = decision_ref_text(view, page, number)
            literals[key] = decision_ref_literal(view, page, number)
        elif not page.get(key):
            raise ResearchError(
                "USAGE_MISSING_OPTION",
                f"moving a plan to {to} needs --decision <decision id>",
                exit_code=2,
            )
    if to == "superseded":
        if not superseded_by:
            raise ResearchError(
                "USAGE_MISSING_OPTION",
                "superseding a plan needs --superseded-by <plan id>",
                exit_code=2,
            )
        link = _stem_link(entities.find_plan(view, superseded_by))
        updates["superseded_by"], literals["superseded_by"] = link, yaml_quote(link)
    if to == "confirmed":
        active = _active_results(view, page)
        if len(active) == 1:
            link = _stem_link(active[0])
            updates["result"], literals["result"] = link, yaml_quote(link)
    sink = FindingSink()
    _check_plan(view.snapshot, _clone(page, **updates), sink)
    unmet = _gate_rows(sink.items)
    if to == "read-out":  # a transition gate only: a draft result is not yet handed in
        unmet += [
            _gate(
                "LIFE.PLAN_RES_DRAFT",
                f"{r.get('id') or r.stem} is still draft; the agent submits it with "
                f"`expnote res submit {r.get('id') or r.stem}`",
            )
            for r in _active_results(view, page)
            if r.get("status") == "draft"
        ]
    if unmet:
        raise gate_failed(
            f"plan {plan_id} cannot move {status} -> {to}",
            unmet,
            remediation=f"expnote plan show {plan_id} --json",
        )
    if to == "approved":
        from expnote.research.methodology_plan import require_approval_link

        require_approval_link(view.project_id, plan_id)
    passed = [{"code": "LIFE.GATES", "ok": True, "message": f"gates for {to} pass"}]
    edit = _fm_edit(view, page, list(literals.items()), expected_sha256)
    plan = WritePlan(
        [edit], {**base, "gates": passed}, warnings=warnings,
        closing_plan=plan_id if to == "closed" else None,
    )
    if strict and to == "running":
        flow = lifecycle.flow_of(view, page)
        plan.workflow_reads.update(flow["checklist"])
        plan.workflow_files.update(
            {
                entities.find_by_id(view, "exec-plan", key).path: step["source"]
                for key, step in flow["checklist"].items()
            }
        )
    return plan


entities.DATE_PREFIX = re.compile(r"\d{4}-\d{2}-\d{2}")


def _reopen_decision(view: ProjectView, plan: Note, decision: str):
    plan_id = str(plan.get("id", ""))
    number, row = _decision(view, decision, scope=RESEARCH)
    if row.status != "confirmed":
        raise gate_failed(
            f"decision {decision} is {row.status or row.status_raw!r}; reopening "
            "needs a confirmed decision",
            [_gate("LIFE.REOPEN_DECISION_NOT_CONFIRMED", str(row.status))],
        )
    concerned = {d.number for d, _ in view.snapshot.decisions_for_plan(plan_id)}
    if number not in concerned:
        raise gate_failed(
            f"decision {decision} does not concern {plan_id}",
            [_gate("LIFE.REOPEN_DECISION_UNRELATED", decision)],
            remediation="record a decision whose plans/targets include the plan",
        )
    return number, row


def _cycle_links(plan: Note, members: list[Note]) -> list[str]:
    """Existing `earlier_cycle` entries plus links to `members`, no duplicates."""
    listed = [_wrap_link(stem) for stem in earlier_cycle_links(plan)]
    seen = {fold(stem) for stem in earlier_cycle_links(plan)}
    for member in members:
        if member.cstem not in seen:
            seen.add(member.cstem)
            listed.append(_stem_link(member))
    return listed


def plan_plan_reopen(
    view: ProjectView,
    plan_id: str,
    *,
    decision: str,
    mark_existing: bool = False,
    earlier: tuple[str, ...] = (),
    authorization: str | None = None,
    expected_sha256: str | None = None,
) -> WritePlan:
    """Start a new cycle of a closed/confirmed plan, or mark one reopened by hand.

    The confirmed decision is the user's word, so it doubles as the authorization
    unless the caller passes their own.
    """
    page = entities.find_plan(view, plan_id)
    from expnote.research import lifecycle

    lifecycle.require(
        not lifecycle.strict(view, page),
        "REOPEN_SUBMISSION",
        "Submit a new PLAN version with reopen=true for approval.",
    )
    status = page.get("status")
    number, row = _reopen_decision(view, page, decision)
    ident = decision_id_of(view, number)
    authorization = (authorization or "").strip() or ident
    members = entities.lifecycle_members(view, page)
    base = {"plan": plan_id, "from": status, "decision": ident}
    if mark_existing:
        return _plan_mark_reopened(
            view, page, row, number, members, base, earlier, authorization,
            expected_sha256,
        )  # fmt: skip
    if earlier:
        raise ResearchError(
            "USAGE_BAD_OPTION", "--earlier only goes with --mark-existing", exit_code=2
        )
    if status not in ("closed", "confirmed"):
        hint = (
            "use --mark-existing for a plan reopened by hand"
            if status in ("approved", "running") and not page.get("reopened_on")
            else None
        )
        raise gate_failed(
            f"plan {plan_id} is {status!r}; only a closed or confirmed plan reopens",
            [_gate("LIFE.REOPEN_STATUS", str(status))],
            remediation=hint,
        )
    today = written_date(view)
    items = [
        ("status", "approved"),
        ("approved_decision", decision_ref_literal(view, page, number)),
    ]
    for key in ("closed_decision", "result"):
        if key in page.fm:
            items.append((key, '""'))
    cycle = _cycle_links(page, members)
    items += [("reopened_on", today), ("earlier_cycle", yaml_list(cycle))]
    dropped = {"forced_close"} if "forced_close" in page.fm else set()
    edit = view.edit(
        page,
        "set-key",
        "frontmatter:" + ",".join(key for key, _ in items),
        transform=lambda text: edit_frontmatter(text, items, dropped),
        expected_sha256=expected_sha256 or view.file_sha256(page.rel),
    )
    data = {
        **base,
        "to": "approved",
        "reopenedOn": today,
        "earlierCycle": cycle,
        "dropped": sorted(dropped),
    }
    return WritePlan([edit], data, authorization=authorization)


def _plan_mark_reopened(
    view, page: Note, row, number: int, members, base, earlier, authorization, sha
) -> WritePlan:
    plan_id = str(page.get("id", ""))
    status = page.get("status")
    approved = parse_decision_ref(
        page.get("approved_decision"), view.profile, lenient=True
    )
    if status not in ("approved", "running") or approved != number:
        raise gate_failed(
            f"--mark-existing needs {plan_id} approved or running with "
            f"approved_decision {base['decision']}",
            [_gate("LIFE.REOPEN_MARK_STATE", f"{status}, approved by {approved}")],
        )
    if page.get("reopened_on"):
        return WritePlan([], {**base, "marked": False, "reason": "already marked"})
    cutoff = (row.date or "").strip()[:10]
    if not entities.DATE_PREFIX.fullmatch(cutoff):
        raise gate_failed(
            f"the date of decision {base['decision']} ({row.date!r}) is not a date",
            [_gate("LIFE.REOPEN_MARK_DATE", str(row.date))],
        )
    forced = {fold(link_stem(e)) for e in earlier}
    unknown = sorted(forced - {m.cstem for m in members})
    if unknown:
        raise ResearchError(
            "NOT_FOUND",
            "--earlier names no member of the plan: " + ", ".join(unknown),
            exit_code=3,
        )
    placed = []
    for member in members:
        date = entities.note_date(view, member)
        is_earlier = member.cstem in forced or (date is not None and date < cutoff)
        placed.append((member, date, is_earlier))
    undated = [m.stem for m, d, _ in placed if d is None and m.cstem not in forced]
    if undated:
        raise gate_failed(
            f"{len(undated)} member(s) of {plan_id} have no date: "
            + ", ".join(sorted(undated)),
            [_gate("LIFE.REOPEN_MARK_UNDATED", stem) for stem in sorted(undated)],
            remediation="place each with --earlier <stem> (repeatable)",
        )
    cycle = _cycle_links(page, [m for m, _, is_earlier in placed if is_earlier])
    items = [("reopened_on", cutoff), ("earlier_cycle", yaml_list(cycle))]
    split = {
        "earlier": [{"stem": m.stem, "date": d} for m, d, e in placed if e],
        "current": [{"stem": m.stem, "date": d} for m, d, e in placed if not e],
    }
    data = {
        **base,
        "to": status,
        "marked": True,
        "reopenedOn": cutoff,
        "earlierCycle": cycle,
        "split": split,
    }
    return WritePlan(
        [_fm_edit(view, page, items, sha, version_mode=None)],
        data,
        authorization=authorization,
    )


def _decisions_wording(view: ProjectView, key: str, default: str, plan_id: str) -> str:
    section = view.profile.raw.get("decisions")
    value = section.get(key) if isinstance(section, dict) else None
    text = value if isinstance(value, str) and value else default
    return text.replace("{plan}", plan_id)


def plan_plan_close(
    view: ProjectView,
    plan_id: str,
    *,
    reason: str,
    force: bool = False,
    withdrawn: bool = False,
    authorization: str | None = None,
    by_user: bool = False,
    expected_sha256: str | None = None,
    apply: bool = False,
) -> WritePlan:
    """Close a plan on the user's word: a confirmed decision plus the plan's keys.

    Without `force` the plan must be `confirmed` and pass the closed gates. With it the
    plan closes from any open status, `forced_close: true` records that the gates were
    skipped, and `check` keeps them visible as WARN.
    """
    from expnote.research import lifecycle

    verb = "Withdraw" if withdrawn else "Close"
    target = "withdrawn" if withdrawn else "closed"
    if by_user:
        authorization = (authorization or "").strip() or None
    else:
        authorization = require_authorization(authorization, f"{verb.lower()} a plan")
        if view.snapshot.separated_decisions:
            _require_cited_decision_confirmed(view, authorization)
    if not reason.strip():
        raise ResearchError("USAGE_EMPTY_TEXT", "--reason is empty", exit_code=2)
    profile, snap = view.profile, view.snapshot
    page = entities.find_plan(view, plan_id)
    status = page.get("status")
    strict = lifecycle.strict(view, page)
    if strict and force:
        lifecycle.require(False, "FORCE_CLOSE", "Withdraw the PLAN to stop early.")
    if (
        strict
        and not by_user
        and parse_decision_ref(authorization, profile, lenient=True) is not None
    ):
        lifecycle.require(
            False,
            "CONCLUSION_AUTHORIZATION",
            "Record the user's explicit words for this PLAN decision.",
        )
    base = {"plan": plan_id, "from": status, "to": target, "forced": force}
    if status == target:
        return WritePlan([], {**base, "gates": []})
    if status not in PLAN_ORDER:
        raise gate_failed(
            f"plan {plan_id} is {status!r}; only an open plan can be closed",
            [_gate("LIFE.TRANSITION", f"{status} -> closed")],
        )
    warnings = []
    if not withdrawn:
        from expnote.research.methodology_plan import preflight_close

        warnings = preflight_close(view, plan_id, apply=apply, command="plan close")
    warnings += _pending_revision_warnings(view, plan_id)
    number = snap.last_decision_number + 1
    ident = decision_id(profile.decision_id_prefix, number)
    today = written_date(view)
    default_decided = (
        f"Close {plan_id} without completing its gates."
        if force
        else f"Close {plan_id}."
    )
    decided = _decisions_wording(
        view,
        "close_forced_decided" if force else "close_decided",
        default_decided,
        plan_id,
    )
    if withdrawn:
        decided = f"Withdraw {plan_id}."
    record = {
        "number": number,
        "id": ident,
        "title": f"{verb} {plan_id}"
        if withdrawn
        else _decisions_wording(view, "close_title", f"Close {plan_id}", plan_id),
        "date": today,
        "status": "confirmed",
        "layer": profile.decision_layers[0] if profile.decision_layers else "",
        "decided": decided,
        "reason": reason.strip(),
        "options": _decisions_wording(view, "close_options", "", plan_id),
        "lands": "",
        "plans": [plan_id],
        "targets": [_stem_link(page)],
        "supersedes": [],
        "status_raw": "",
        "source": "gui" if by_user else "chat",
        "confirmed_by": "user" if by_user else "agent-for-user",
        "confirmed_on": today,
        "authorization": authorization,
    }
    updates = {
        "status": target,
        "closed_decision": decision_ref_text(view, page, number),
    }
    literals = {
        "status": target,
        "closed_decision": decision_ref_literal(view, page, number),
    }
    if strict and not withdrawn:
        lifecycle.close_guard(view, page, force)
    waived = [] if withdrawn else _close_gates(view, page, record, updates, status)
    if force:
        literals["forced_close"] = "true"
    if waived and not force:
        raise gate_failed(
            f"plan {plan_id} cannot be closed: {len(waived)} gate(s) are unmet",
            waived,
            remediation=(
                f"finish them, or close it anyway with `expnote plan close {plan_id} "
                "--force --reason <why> --authorization <the user's words> --apply`"
            ),
        )
    edit = _fm_edit(view, page, list(literals.items()), expected_sha256)
    op = StoreOp(
        "decision-new",
        f"decision:{ident}",
        _record_summary(record),
        lambda store, actor, at: store.insert(record, actor=actor, at=at),
    )
    data = {
        **base,
        "decision": ident,
        "gates": []
        if waived
        else [{"code": "LIFE.GATES", "ok": True, "message": "gates for closed pass"}],
        "waivedGates": waived,
    }
    plan = WritePlan(
        [edit], data, authorization=authorization, store_op=op, warnings=warnings,
        closing_plan=plan_id if not withdrawn else None,
    )
    return lifecycle.conclusion(view, page, plan, force=force, withdrawn=withdrawn)


def _pending_revision_warnings(view: ProjectView, plan_id: str) -> list[dict]:
    from expnote.research.workflow import pending_submissions

    if not view.context.entry.workflow:
        return []
    return [
        {
            "code": "REVISION_PENDING",
            "message": f"{decision_id_of(view, number)} holds a proposed revision of "
            f"{plan_id} that waits for the user; it cannot be approved once the plan "
            "is closed or withdrawn: reject it, or decide on it first",
        }
        for number in pending_submissions(view, plan_id)
        if _revises_plan(view, number)
    ]


def _snapshot_with_record(view: ProjectView, record: dict):
    """The snapshot as if the not-yet-written decision `record` already existed."""
    return dataclasses.replace(
        view.snapshot,
        decisions={
            **view.snapshot.decisions,
            record["number"]: decision_from_row(
                {
                    **record,
                    "legacy": False,
                    "superseded_by": None,
                    "review": None,
                    "review_by": None,
                    "version": 1,
                }
            ),
        },
    )


def _close_gates(view, page: Note, record: dict, updates: dict, status) -> list[dict]:
    """Gates a normal close would fail: the confirmed -> closed rule set."""
    synthetic = _snapshot_with_record(view, record)
    sink = FindingSink()
    _check_plan(synthetic, _clone(page, **updates), sink)
    unmet = _gate_rows(sink.items)
    if status != "confirmed":
        unmet.insert(
            0,
            _gate("LIFE.TRANSITION", f"plan is {status!r}; closing follows confirmed"),
        )
    return unmet


def _check_transition(status, to: str) -> None:
    if to in PLAN_TERMINAL and status not in PLAN_TERMINAL:
        return
    if status in PLAN_ORDER and to in PLAN_ORDER:
        if PLAN_ORDER.index(to) == PLAN_ORDER.index(status) + 1:
            return
    raise gate_failed(
        f"a plan moves one step forward (or to {'/'.join(PLAN_TERMINAL)}): "
        f"{status} -> {to} is not allowed",
        [{"code": "LIFE.TRANSITION", "ok": False, "message": f"{status} -> {to}"}],
    )


def _same_decision(view: ProjectView, note: Note, key: str, number: int) -> bool:
    stored = parse_decision_ref(note.get(key), view.profile, lenient=True)
    return stored == number


def plan_exec_freeze(
    view: ProjectView,
    ident: str,
    *,
    rules_decision: str | None = None,
    amend: str | None = None,
    self_approve: bool = False,
    no_new_rules: bool = False,
    expected_sha256: str | None = None,
) -> WritePlan:
    from expnote.research.lifecycle import freeze_exec

    profile = view.profile
    note = entities.find_by_id(view, "exec-plan", ident)
    if view.context.entry.workflow:
        from expnote.research.model import reparse
        from expnote.research.workflow import identity, note_raw, virtual_note

        key = identity(view.project_id, note)
        state = dict(view.cache["workflow"].get(key, {}))
        state.pop("revision", None)
        draft = reparse(note, note_raw(view.project_id, note).decode("utf-8-sig"))
        note = virtual_note(view.context, draft, {key: state})
    status = note.get("status")
    exec_id = note.get("id") or note.stem
    record = None
    if self_approve:
        record = _self_approval_record(
            view, note, exec_id, no_new_rules, rules_decision, amend
        )
    if status not in ("draft", "frozen", "running", "done"):
        raise gate_failed(
            f"{exec_id} is {status!r} and cannot be frozen",
            [_gate("LIFE.EXEC_TRANSITION", str(status))],
        )
    digest = rules_sha256(note.body, profile)
    if digest is None:
        raise gate_failed(
            f"{exec_id} has no rules section ({profile.heading_rules!r})",
            [_gate("EXEC.NO_RULES_SECTION", exec_id)],
        )
    stored = note.get("rules_sha256")
    frozen = status != "draft"
    if frozen and stored and stored != digest and not amend:
        raise gate_failed(
            f"the rules of {exec_id} changed after freezing",
            [_gate("EXEC.RULES_CHANGED", exec_id)],
            remediation="register a deviation, then freeze with --amend <D-id>",
        )
    matches_previous = frozen and stored == digest and not amend
    updates: dict = {}
    literals: dict[str, str] = {}
    if record is not None:
        number = record["number"]
        updates["rules_decision"] = decision_ref_text(view, note, number)
        literals["rules_decision"] = decision_ref_literal(view, note, number)
        for key, value in (("approved_by", "agent"), ("new_rules", "false")):
            updates[key] = literals[key] = value
    elif rules_decision:
        number, _ = _decision(view, rules_decision)
        updates["rules_decision"] = decision_ref_text(view, note, number)
        if not _same_decision(view, note, "rules_decision", number):
            literals["rules_decision"] = decision_ref_literal(view, note, number)
        if note.get("approved_by") != "user":
            updates["approved_by"] = literals["approved_by"] = "user"
        if note.get("new_rules") is None:
            updates["new_rules"] = literals["new_rules"] = "true"
    if stored != digest:
        updates["rules_sha256"] = literals["rules_sha256"] = digest
    if not matches_previous:
        if text := ambiguous_headings(note.body, profile.heading_rules):
            raise gate_failed(
                f"the rules section of {exec_id} is ambiguous: {text}",
                [_gate("EXEC.RULES_AMBIGUOUS", exec_id)],
                remediation="keep one heading for the rules section, then freeze",
            )
        updates["frozen_on"] = literals["frozen_on"] = written_date(view)
    if amend:
        previous = note.get("rules_amended_by")
        listed = list(previous) if isinstance(previous, list) else []
        if amend not in listed:
            listed.append(amend)
        updates["rules_amended_by"] = listed
        literals["rules_amended_by"] = yaml_list(listed)
    if status == "draft":
        updates["status"] = literals["status"] = "frozen"
    sink = FindingSink()
    snapshot = _snapshot_with_record(view, record) if record else view.snapshot
    _check_exec_plan(snapshot, _clone(note, **updates), sink)
    unmet = _gate_rows(sink.items)
    if unmet:
        raise gate_failed(f"{exec_id} cannot be frozen", unmet)
    order = (
        "rules_decision",
        "approved_by",
        "new_rules",
        "rules_sha256",
        "frozen_on",
        "rules_amended_by",
        "status",
    )
    items = [(key, literals[key]) for key in order if key in literals]
    data = {
        "id": exec_id,
        "rulesSha256": digest,
        "frozenOn": updates.get("frozen_on", note.get("frozen_on")),
        "matchesPrevious": bool(matches_previous),
    }
    edit = _fm_edit(view, note, items, expected_sha256)
    if record is None:
        return freeze_exec(view, note, WritePlan([edit], data))
    data |= {"decision": record["id"], "approvedBy": "agent"}
    scope = ENGINEERING if view.snapshot.separated_decisions else RESEARCH
    if view.snapshot.separated_decisions:
        record["scope"] = scope
    op = StoreOp(
        "decision-new",
        f"decision:{record['id']}",
        _record_summary(record),
        lambda store, actor, at: store.insert(record, actor=actor, at=at),
        backend=decision_backend(scope),
    )
    return freeze_exec(view, note, WritePlan([edit], data, store_op=op))


def _engineering_layer(profile) -> str:
    """The first profile layer whose decisions need no options section."""
    plain = [x for x in profile.decision_layers if x not in profile.options_warn_layers]
    layers = plain or list(profile.decision_layers)
    return layers[0] if layers else ""


def _self_approval_record(
    view: ProjectView,
    note: Note,
    exec_id: str,
    no_new_rules: bool,
    rules_decision: str | None,
    amend: str | None,
) -> dict:
    """The confirmed decision by which the agent approves an exec-plan itself."""
    if not no_new_rules:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--self-approve needs --no-new-rules: the agent may only approve an "
            "exec-plan that adds no judgement rules beyond the approved plan",
            exit_code=2,
        )
    if rules_decision or amend:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--self-approve records its own decision: drop --rules-decision/--amend",
            exit_code=2,
        )
    if note.get("new_rules") == "true":
        raise gate_failed(
            f"{exec_id} says new_rules: true; the user must confirm its rules",
            [_gate("LIFE.EXEC_RULES_NOT_USER", exec_id)],
            remediation="propose the rules decision for the user instead",
        )
    if note.get("status") != "draft":
        raise gate_failed(
            f"{exec_id} is {note.get('status')!r}; only a draft is self-approved",
            [_gate("LIFE.EXEC_TRANSITION", str(note.get("status")))],
        )
    plan_id = entities.plan_id_of(view, note)
    profile = view.profile
    number = view.snapshot.last_decision_number + 1
    today = written_date(view)
    return {
        "number": number,
        "id": decision_id(profile.decision_id_prefix, number),
        "title": f"Approve exec-plan {exec_id}: no new judgement rules",
        "date": today,
        "status": "confirmed",
        "layer": _engineering_layer(profile),
        "decided": f"The exec-plan {exec_id} adds no judgement rules beyond the "
        "approved plan; it is frozen by the agent.",
        "reason": "Judgement rules (thresholds, what counts as improvement) were "
        "decided with the plan; this exec-plan only says how to run it.",
        "options": "",
        "lands": "",
        "plans": [plan_id] if plan_id else [],
        "targets": [_stem_link(note)],
        "supersedes": [],
        "status_raw": "",
        "source": "cli",
        "confirmed_by": "agent",
        "confirmed_on": today,
        "authorization": None,
    }


def plan_exec_advance(
    view: ProjectView,
    ident: str,
    to: str,
    *,
    expected_sha256: str | None = None,
    runs: tuple[str, ...] = (),
) -> WritePlan:
    from expnote.research.lifecycle import change_exec, flow_of

    note = entities.find_by_id(view, "exec-plan", ident)
    status = note.get("status")
    exec_id = note.get("id") or note.stem
    base = {"id": exec_id, "from": status, "to": to}
    if status == to:
        plan = WritePlan([], base)
        return change_exec(view, note, to, runs, plan) if runs else plan
    retry = (
        status == "aborted"
        and to == "running"
        and flow_of(view, view.snapshot.plan_page_of(note))
    )
    if to not in EXEC_MOVES.get(status, ()) and not retry:
        raise gate_failed(
            f"{exec_id} cannot move {status} -> {to}",
            [_gate("LIFE.EXEC_TRANSITION", f"{status} -> {to}")],
        )
    sink = FindingSink()
    _check_exec_plan(view.snapshot, _clone(note, status=to), sink)
    unmet = _gate_rows(sink.items)
    if unmet:
        raise gate_failed(f"{exec_id} cannot move {status} -> {to}", unmet)
    plan = WritePlan([_fm_edit(view, note, [("status", to)], expected_sha256)], base)
    return change_exec(view, note, to, runs, plan)


def _result_edit(
    view: ProjectView,
    note: Note,
    items: list[tuple[str, str]],
    expected_sha256: str | None,
    *,
    remove: frozenset[str] = frozenset(),
    remark: str | None = None,
) -> FileEdit:
    """Set/remove frontmatter keys of a result and optionally log a review remark."""

    def transform(text: str) -> str:
        text = edit_frontmatter(text, items, remove)
        return text if remark is None else _append_review_remark(text, remark)

    keys = ",".join(key for key, _ in items)
    return view.edit(
        note,
        "set-key",
        f"frontmatter:{keys}",
        transform=transform,
        expected_sha256=expected_sha256 or view.file_sha256(note.rel),
        version_mode="amend",  # a review's edit of the result's metadata
    )


REVIEW_REMARKS_HEADING = "## Review remarks"


def _append_review_remark(text: str, bullet: str) -> str:
    """Add `bullet` to the end of the Review remarks section (created at the end)."""
    lines = text.split("\n")
    offset = body_line_offset(text)
    heading = next(
        (
            i
            for i in range(offset, len(lines))
            if lines[i].strip() == REVIEW_REMARKS_HEADING
        ),
        None,
    )
    if heading is None:
        return f"{text.rstrip()}\n\n{REVIEW_REMARKS_HEADING}\n\n{bullet}\n"
    end = next(
        (i for i in range(heading + 1, len(lines)) if re.match(r"#{1,2}\s", lines[i])),
        len(lines),
    )
    last = end
    while last > heading + 1 and not lines[last - 1].strip():
        last -= 1
    lines[last:last] = [bullet] if last > heading + 1 else ["", bullet]
    return "\n".join(lines)


def _check_deviation_impact(deviation_impact: str | None) -> str:
    if deviation_impact not in DEVIATION_IMPACT:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--deviation-impact takes one of {', '.join(DEVIATION_IMPACT)}",
            exit_code=2,
        )
    return deviation_impact


def plan_res_submit(
    view: ProjectView,
    ident: str,
    *,
    deviation_impact: str,
    expected_sha256: str | None = None,
) -> WritePlan:
    """Hand a drafted result to the user (draft -> first-read).

    A running plan moves on to read-out in the same write when its read-out gates
    pass; when they do not, the result is still submitted and the plan stays put.
    """
    from expnote.research import lifecycle

    deviation_impact = _check_deviation_impact(deviation_impact)
    note = entities.find_by_id(view, "result", ident)
    res_id = note.get("id") or note.stem
    status = note.get("status")
    page = view.snapshot.plan_page_of(note)
    plan_status = page.get("status") if page is not None else None
    strict = lifecycle.strict(view, page)
    revised = False
    if strict:
        flow = lifecycle.approved(view, page)
        if status in ("first-read", "confirmed"):
            stored = lifecycle.state_of(view, note).get("resultSubmission")
            revised = stored != lifecycle._package(view, page, note, flow)
            if not revised and status == "first-read":
                lifecycle._readout(view, page, flow)
                return WritePlan([], {"id": res_id, "from": status, "to": status})
    elif view.context.entry.workflow and status in ("first-read", "confirmed"):
        from expnote.research.results import reviewed_source_changed

        revised = reviewed_source_changed(view, note, lifecycle.state_of(view, note))
    if (
        status != "draft"
        and not revised
        and not (status == "first-read" and plan_status == "running")
    ):
        raise gate_failed(
            f"{res_id} is {status!r}; only a draft result is submitted",
            [_gate("RES.TRANSITION", str(status))],
            remediation=(
                "a returned result is a draft again; the user reviews a first-read "
                "result in the GUI"
            ),
        )
    items = [
        ("status", "first-read"),
        ("deviation_impact", deviation_impact),
        ("submitted_on", written_date(view)),
    ]
    remove = {"returned_on"}
    if revised:
        remove.update(
            {"reviewed_by", "reviewed_on", "review_authorization", "confirmed_decision"}
        )
    edits = [_result_edit(view, note, items, expected_sha256, remove=frozenset(remove))]
    data = {
        "id": res_id,
        **({"revised": True} if revised else {}),
        "from": status,
        "to": "first-read",
        "plan": page.get("id") if page is not None else None,
        "planAdvanced": False,
        "unmetGates": [],
    }
    if strict:
        if plan_status in {"running", "confirmed"}:
            edits.append(_fm_edit(view, page, [("status", "read-out")], None))
            data["planAdvanced"] = True
        return lifecycle.result_submit(view, note, page, WritePlan(edits, data))
    warnings: list[dict] = []
    if page is not None and plan_status == "running":
        current, _ = entities.plan_cycle_members(view, page)
        if note.cstem in {m.cstem for m in current}:
            sink = FindingSink()
            _check_plan(view.snapshot, _clone(page, status="read-out"), sink)
            unmet = _gate_rows(sink.items)
            if unmet:
                data["unmetGates"] = unmet
                warnings = [
                    {
                        "code": gate["code"],
                        "message": f"plan {page.get('id')} stays running: "
                        f"{gate['message']}",
                    }
                    for gate in unmet
                ]
            else:
                edits.append(_fm_edit(view, page, [("status", "read-out")], None))
                data["planAdvanced"] = True
    return WritePlan(edits, data, warnings=warnings)


def _require_cited_decision_confirmed(
    view: ProjectView, authorization: str, *, scope: str = RESEARCH
) -> None:
    reference = parse_decision_ref(authorization, view.profile, lenient=True)
    if reference is None:
        return
    cited = view.snapshot.decisions.get(reference)
    if cited is not None and (cited.scope or RESEARCH) != scope:
        raise gate_failed(
            f"authorization requires a {scope} decision",
            [_gate("DEC.SCOPE", authorization)],
        )
    if cited is None or cited.status != "confirmed":
        raise gate_failed(
            f"authorization cites decision {authorization}, which is not confirmed",
            [{"code": "DEC.NOT_CONFIRMED", "ok": False, "message": authorization}],
        )


def plan_res_review(
    view: ProjectView,
    ident: str,
    *,
    verdict: str,
    deviation_impact: str | None = None,
    remarks: str | None = None,
    authorization: str | None = None,
    by_user: bool = False,
    expected_sha256: str | None = None,
) -> WritePlan:
    """The user's review of a first-read result: pass it (confirmed) or return it.

    `by_user` is the GUI path; the CLI needs the user's own words as `authorization`.
    """
    from expnote.research import lifecycle

    if verdict not in ("pass", "return"):
        raise ResearchError(
            "USAGE_BAD_OPTION", "--verdict takes pass or return", exit_code=2
        )
    if not by_user:
        authorization = require_authorization(authorization, "reviewing a result")
    note = entities.find_by_id(view, "result", ident)
    page = view.snapshot.plan_page_of(note)
    strict = lifecycle.strict(view, page)
    res_id = note.get("id") or note.stem
    status = note.get("status")
    if status != "first-read":
        raise gate_failed(
            f"{res_id} is {status!r}; only a first-read result is reviewed",
            [_gate("RES.TRANSITION", str(status))],
            remediation="the agent submits a draft with `expnote res submit`",
        )
    if authorization:
        _require_cited_decision_confirmed(view, authorization)
    reviewer = "user" if by_user else "agent-for-user"
    today = written_date(view)
    if verdict == "return":
        text = " ".join((remarks or "").split())
        if not text:
            raise ResearchError(
                "USAGE_MISSING_OPTION",
                "returning a result needs the remarks: say what to revise",
                exit_code=2,
            )
        edit = _result_edit(
            view,
            note,
            [("status", "draft"), ("returned_on", today)],
            expected_sha256,
            remark=f"- {today} {reviewer}: {text}",
        )
        plan = WritePlan(
            [edit],
            {"id": res_id, "from": status, "to": "draft"},
            authorization=authorization,
        )
        if strict:
            lifecycle.review_result(view, note, page, plan, passed=False)
        return plan
    impact = _check_deviation_impact(deviation_impact or note.get("deviation_impact"))
    updates = {
        "status": "confirmed",
        "deviation_impact": impact,
        "reviewed_by": reviewer,
        "reviewed_on": today,
    }
    sink = FindingSink()
    _check_result(view.snapshot, _clone(note, **updates), sink)
    unmet = _gate_rows(sink.items)
    if unmet:
        raise gate_failed(f"{res_id} cannot be confirmed", unmet)
    items = list(updates.items())
    if authorization:
        items.append(("review_authorization", yaml_quote(authorization)))
    base = {"id": res_id, "from": status, "to": "confirmed"}
    edits = [_result_edit(view, note, items, expected_sha256)]
    superseded = _earlier_cycle_active_results(view, note)
    link = _stem_link(note)
    for earlier in superseded:
        edits.append(
            _fm_edit(
                view,
                earlier,
                [("status", "superseded"), ("superseded_by", yaml_quote(link))],
                None,
            )
        )
    base["supersedes"] = [e.get("id") or e.stem for e in superseded]
    if strict:
        edits.append(
            _fm_edit(
                view,
                page,
                [("result", yaml_quote(link)), ("status", "confirmed")],
                None,
            )
        )
    plan = WritePlan(edits, base, authorization=authorization)
    if page is not None and (plan_id := page.get("id")):
        plan.confirmed_result = (plan_id, res_id)
    return (
        lifecycle.review_result(view, note, page, plan, passed=True) if strict else plan
    )


def _earlier_cycle_active_results(view: ProjectView, result: Note) -> list[Note]:
    """Active results of earlier cycles that confirming `result` retires."""
    page = view.snapshot.plan_page_of(result)
    if page is None:
        return []
    current, earlier = entities.plan_cycle_members(view, page)
    if result.cstem not in {m.cstem for m in current}:
        return []
    return [
        m
        for m in earlier
        if view.snapshot.entity_type(m) == "result"
        and m.get("status") not in ("superseded", "withdrawn")
    ]


# ---- analyses ----------------------------------------------------------------


def plan_analysis_set_plan(
    view: ProjectView,
    ident: str,
    *,
    plan_id: str | None,
    expected_sha256: str | None = None,
) -> WritePlan:
    """Make a plan the owner of an analysis page, or (`plan_id` None) clear it.

    Only the page's `plan` link changes; the plan itself is not written."""
    note = entities.find_analysis(view, ident)
    data = {
        "id": note.doc_id,
        "stem": note.stem,
        "previousPlan": entities.plan_id_of(view, note),
        "plan": plan_id,
    }
    if plan_id is None:
        if "plan" not in note.fm:
            return WritePlan([], data)
        edit = _fm_edit(view, note, [], expected_sha256, frozenset({"plan"}))
    else:
        page = entities.find_plan(view, plan_id)
        if view.snapshot.plan_page_of(note) == page:
            return WritePlan([], data)
        link = yaml_quote(_stem_link(page))
        edit = _fm_edit(view, note, [("plan", link)], expected_sha256)
    return WritePlan([edit], data)


# ---- deviation register ------------------------------------------------------


def _deviation_file(view: ProjectView):
    return view.context.resolved.material_dir / view.profile.deviation_register


def _register_table(lines: list[str], id_column: str):
    for table in find_tables(lines):
        if id_column in table.header:
            return table
    raise ResearchError(
        "ADDRESS_NOT_FOUND",
        f"the deviation register has no table with a {id_column!r} column",
        exit_code=3,
    )


def _next_deviation_id(view: ProjectView, existing: list[str]) -> str:
    regex = view.profile.deviation_id_regex
    numbered = [m.groups() for i in existing if (m := re.fullmatch(r"(\D*)(\d+)", i))]
    if numbered:
        prefix = numbered[0][0]
        width = max(len(digits) for _, digits in numbered)
        top = max(int(digits) for _, digits in numbered)
    else:
        literal = re.split(r"[\\\[(.*+?{|]", regex.lstrip("^"), maxsplit=1)[0]
        head = re.match(r"[A-Za-z_-]*", literal)
        prefix, width, top = (head.group() if head else "") or "D-", 2, 0
    new_id = f"{prefix}{top + 1:0{width}d}"
    if not re.fullmatch(regex, new_id):
        raise ResearchError(
            "PROFILE_INVALID",
            f"generated id {new_id!r} does not match deviation.id_regex",
            exit_code=6,
        )
    return new_id


def plan_deviation_add(
    view: ProjectView,
    *,
    experiment: str,
    content: str,
    impact: str,
    disposition: str = "",
    cards: str = "",
    found: str | None = None,
    date: str | None = None,
    expected_sha256: str | None = None,
) -> WritePlan:
    profile = view.profile
    columns = profile.deviation_columns
    path = _deviation_file(view)
    if found is not None and found not in profile.deviation_found_values:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--found takes one of {', '.join(profile.deviation_found_values)}",
            exit_code=2,
        )
    if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ResearchError("USAGE_BAD_OPTION", "--date takes YYYY-MM-DD", exit_code=2)
    allocated: list[str] = []

    def transform(text: str) -> str:
        lines = text.split("\n")
        table = _register_table(lines, columns["id"])
        header = table.header
        if columns.get("found") in header and found is None:
            raise ResearchError(
                "USAGE_MISSING_OPTION",
                f"--found is required ({', '.join(profile.deviation_found_values)})",
                exit_code=2,
            )
        id_at = header.index(columns["id"])
        ids = [
            (split_table_row(lines[i]) or [])[id_at : id_at + 1]
            for i in table.row_lines()
        ]
        new_id = _next_deviation_id(view, [cell[0] for cell in ids if cell and cell[0]])
        allocated[:] = [new_id]
        values = {
            "id": new_id,
            "date": date or written_date(view),
            "experiment": experiment,
            "content": content,
            "impact": impact,
            "disposition": disposition,
            "cards": cards,
            "status": "open",
            "found": found or "",
        }
        by_column = {columns[f]: v for f, v in values.items() if f in columns}
        lines.insert(
            table.last_line + 1, format_row([by_column.get(h, "") for h in header])
        )
        return "\n".join(lines)

    edit = FileEdit(
        path,
        "add-row",
        "table-row:new",
        transform=transform,
        expected_sha256=expected_sha256,
    )

    def finalize(data: dict) -> None:
        data["id"] = allocated[0] if allocated else None

    return WritePlan([edit], {"id": None}, finalize=finalize)


def plan_deviation_close(
    view: ProjectView,
    ident: str,
    *,
    disposition: str | None = None,
    expected_sha256: str | None = None,
) -> WritePlan:
    profile = view.profile
    columns = profile.deviation_columns
    if ident not in view.snapshot.deviations:
        raise ResearchError(
            "NOT_FOUND",
            f"no deviation {ident!r}",
            exit_code=3,
            remediation="expnote deviation list",
        )
    path = _deviation_file(view)

    def transform(text: str) -> str:
        lines = text.split("\n")
        table = _register_table(lines, columns["id"])
        header = table.header
        at = find_row(lines, table, header.index(columns["id"]), ident)
        if at is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"no register row {ident!r}", exit_code=3
            )
        status_name, dispo_name = columns.get("status"), columns.get("disposition")
        dispo_at = header.index(dispo_name) if dispo_name in header else None
        if status_name in header:
            lines[at] = replace_cell(lines[at], header.index(status_name), "closed")
            if disposition is not None and dispo_at is not None:
                lines[at] = replace_cell(lines[at], dispo_at, disposition)
            return "\n".join(lines)
        marker = profile.deviation_closed_marker
        if not marker or dispo_at is None:
            raise ResearchError(
                "PROFILE_KEY_MISSING",
                "the register has no status column and the profile has no "
                "deviation.closed_marker",
                exit_code=2,
            )
        cells = split_table_row(lines[at]) or []
        current = cells[dispo_at] if len(cells) > dispo_at else ""
        merged = disposition if disposition is not None else current
        if marker not in merged:
            merged = f"{merged} {marker}".strip()
        lines[at] = replace_cell(lines[at], dispo_at, merged)
        return "\n".join(lines)

    edit = FileEdit(
        path,
        "edit-row",
        f"table-row:{ident}",
        transform=transform,
        expected_sha256=expected_sha256,
    )
    return WritePlan([edit], {"id": ident, "to": "closed"})

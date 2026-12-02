"""Research discussion CLI. Writes require an explicit --apply."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import typer

from expnote.research import annotation_export, discussions
from expnote.research.annotation_store import AnnotationStore, atomic_two_store
from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.envelope import CommandResult, run_command
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.writeback import WriteContext, write_lock

discuss_app = typer.Typer(
    help="Methodology discussions and version-bound annotation feedback before Plan.",
    epilog="Loop: round new / import -> publish-report -> Web UI draft review -> "
    "publish batch -> inbox -> reply / ask / decide -> publish-summary -> "
    "approve -> ack -> Decision -> Plan. Writes preview by "
    "default (exit 4); add --apply.",
)
round_app = typer.Typer(
    help="Create, list and inspect discussion rounds before planning."
)
discuss_app.add_typer(round_app, name="round")
discuss_app.add_typer(round_app, name="topic")


def _read(project, action, *, topic=None):
    context = open_project(project)
    ingested = discussions.ingest_drift(context, [topic] if topic else None)
    with AnnotationStore.open_for_preview(context.entry.id) as store:
        return CommandResult(
            action(store, context), meta={"ingested": [a["id"] for a in ingested]}
        )


def _write(
    project,
    apply,
    action,
    *,
    actor="cli",
    ingest=True,
    topic=None,
    on_commit=None,
    two_store=False,
):
    context = open_project(project)
    ingested = (
        discussions.ingest_drift(context, [topic] if topic else None) if ingest else []
    )
    if not apply:
        with AnnotationStore.open_for_preview(context.entry.id) as source:
            with AnnotationStore.memory() as preview:
                source.conn.backup(preview.conn)
                preview.actor = actor
                try:
                    with preview.transaction():
                        data = action(preview, context)
                except sqlite3.IntegrityError as error:
                    discussions.translate_integrity(error)
                if isinstance(data, dict):
                    data.pop("_rollbacks", None)
                return CommandResult(
                    {**(data or {}), "dryRun": True},
                    exit_code=4,
                    warnings=(data or {}).pop("_warnings", []),
                    meta={"ingested": [a["id"] for a in ingested]},
                )
    ctx = WriteContext.for_project(context)
    warnings = []
    rollbacks = []
    try:
        with write_lock(ctx), AnnotationStore.open(context.entry.id) as store:
            store.actor = actor
            if two_store:
                from expnote.research.decision_store import DecisionStore

                with DecisionStore.open(
                    context.entry.id, separated=context.entry.layout == "split"
                ) as decisions:
                    with atomic_two_store(store, decisions):
                        data = action(store, context, decisions)
                        if isinstance(data, dict):
                            rollbacks.extend(data.pop("_rollbacks", []))
            else:
                try:
                    with store.transaction():
                        data = action(store, context)
                        if isinstance(data, dict):
                            rollbacks.extend(data.pop("_rollbacks", []))
                except BaseException:
                    for undo in reversed(rollbacks):
                        undo()
                    raise
            if on_commit:
                on_commit()
    except sqlite3.IntegrityError as error:
        discussions.translate_integrity(error)
    warnings.extend((data or {}).pop("_warnings", []))
    from expnote.research.writeback import _append_audit

    try:
        _append_audit(
            ctx,
            {
                "command": "discuss",
                "op": "store-mutation",
                "actor": actor,
                "store": "annotations.sqlite",
            },
        )
    except OSError as error:
        warnings.append(
            {
                "code": "AUDIT_FAILED",
                "message": f"SQLite committed; audit write failed: {error}",
            }
        )
    with AnnotationStore.open(context.entry.id) as store:
        try:
            annotation_export.sync_export(
                store,
                ctx,
                context.resolved.material_dir / "ops/annotations.jsonl",
                command="discuss",
            )
        except (ResearchError, OSError) as error:
            warnings.append(
                {
                    "code": "EXPORT_FAILED",
                    "message": f"SQLite committed; export needs repair: {error}",
                }
            )
        for topic in store.rows("discussion_topics"):
            try:
                discussions.sync_feedback_export(context, store, topic["topic_id"])
                discussions.mainline_export(context, store, topic["topic_id"])
            except (ResearchError, OSError) as error:
                warnings.append(
                    {
                        "code": "EXPORT_FAILED",
                        "message": (
                            f"SQLite committed; feedback export needs repair: {error}"
                        ),
                    }
                )
    return CommandResult(
        data or {}, warnings=warnings, meta={"ingested": [a["id"] for a in ingested]}
    )


@round_app.command("new")
def round_new(
    round_id: str = typer.Argument(..., help="Discussion round slug."),
    title: str = typer.Option(..., help="Human-readable title."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Create a discussion round before publishing reports or a summary."""
    discussions.safe_slug(round_id)
    run_command(
        "discuss round new",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: discussions.create_round(s, c, round_id, title),
        ),
    )


@round_app.command("list")
def round_list(
    project: ProjectOption = None,
    as_json: JsonOption = False,
    status: str | None = typer.Option(
        None, help="Filter annotation statuses (comma-separated) or round status."
    ),
):
    """List discussion rounds and their review state."""
    run_command(
        "discuss round list",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": [
                    discussions.round_details(s, c, r["topic_id"])
                    for r in s.rows("discussion_topics")
                    if not status or r["status"] == status
                ]
            },
        ),
    )


@round_app.command("show")
def round_show(
    round_id: str = typer.Argument(..., help="Discussion round slug."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Show a round, its documents, approvals and open questions."""
    run_command(
        "discuss round show",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "round": discussions.round_details(s, c, round_id),
                "docs": [
                    d for d in s.rows("discussion_docs") if d["topic_id"] == round_id
                ],
            },
        ),
    )


def _bytes(path):
    import sys

    return sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()


@discuss_app.command("publish-report")
def publish_report(
    round_id: str = typer.Option(
        ..., "--topic", "--round", help="Discussion topic slug."
    ),
    slug: str = typer.Option(..., help="Filesystem-safe document slug."),
    file: str = typer.Option(..., help="UTF-8 Markdown file path, or - for stdin."),
    title: str = typer.Option(..., help="Human-readable title."),
    model: str = typer.Option(..., help="Author model name for provenance."),
    dispatcher: str = typer.Option(
        ..., help="Dispatching session or user for provenance."
    ),
    role: str | None = typer.Option(None, help="Author role for provenance."),
    doc_id: str | None = typer.Option(
        None, help="Stable document ID; publishing rewrites this report."
    ),
    expected_version: str | None = typer.Option(
        None, help="Document SHA-256 read by the agent; rejects stale reads."
    ),
    reader: str | None = typer.Option(None, "--reader"),
    force_unread: bool = typer.Option(False, "--force-unread"),
    note: str = typer.Option("", help="Version change note."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Publish a concurrent agent report, or rewrite a report by --doc-id."""
    run_command(
        "discuss publish-report",
        as_json,
        lambda: discussions.publish(
            open_project(project),
            round_id=round_id,
            slug=slug,
            title=title,
            raw=_bytes(file),
            model=model,
            dispatcher=dispatcher,
            role=role,
            doc_id=doc_id,
            expected_version=expected_version,
            reader=reader,
            force_unread=force_unread,
            note=note,
            apply=apply,
        ),
    )


@discuss_app.command("publish-summary")
def publish_summary(
    round_id: str = typer.Option(
        ..., "--topic", "--round", help="Discussion topic slug."
    ),
    file: str = typer.Option(..., help="UTF-8 Markdown file path, or - for stdin."),
    title: str = typer.Option(..., help="Human-readable title."),
    model: str = typer.Option(..., help="Author model name for provenance."),
    dispatcher: str = typer.Option(
        ..., help="Dispatching session or user for provenance."
    ),
    expected_version: str | None = typer.Option(
        None, help="Document SHA-256 read by the agent; rejects stale reads."
    ),
    reader: str | None = typer.Option(None, "--reader"),
    force_unread: bool = typer.Option(False, "--force-unread"),
    note: str = typer.Option("", help="Version change note."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Publish the single iterative summary; cite feedback with [[ANN-xxxx]]."""
    run_command(
        "discuss publish-summary",
        as_json,
        lambda: discussions.publish(
            open_project(project),
            round_id=round_id,
            slug="summary",
            kind="summary",
            title=title,
            raw=_bytes(file),
            model=model,
            dispatcher=dispatcher,
            expected_version=expected_version,
            reader=reader,
            force_unread=force_unread,
            note=note,
            apply=apply,
        ),
    )


@discuss_app.command("versions")
def version_list(
    doc_id: str = typer.Argument(
        ..., help="Stable document ID; publishing rewrites this report."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """List immutable document versions and provenance."""
    run_command(
        "discuss versions",
        as_json,
        lambda: _read(project, lambda s, c: {"items": discussions.versions(s, doc_id)}),
    )


@discuss_app.command("diff")
def version_diff(
    doc_id: str = typer.Argument(
        ..., help="Stable document ID; publishing rewrites this report."
    ),
    from_version: int | None = typer.Option(
        None,
        "--from",
        help="Source version sequence; defaults to the preceding version.",
    ),
    to_version: int | None = typer.Option(
        None, "--to", help="Target version sequence; defaults to the current version."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Compare two archived document versions as a unified diff."""
    run_command(
        "discuss diff",
        as_json,
        lambda: _read(
            project,
            lambda s, c: discussions.diff(
                c.entry.id, s, doc_id, from_version, to_version
            ),
        ),
    )


@discuss_app.command("inbox")
def inbox(
    reader: str = typer.Option(
        ...,
        help="Persistent reader identity; inbox is read-only, ack advances its cursor.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    all_items: bool = typer.Option(
        False, "--all", help="Include already acknowledged published feedback."
    ),
    round_id: str | None = typer.Option(None, "--round", help="Discussion round slug."),
    doc: str | None = typer.Option(None, help="Filter or target stable document ID."),
    since: str | None = typer.Option(
        None, help="Only feedback updated after this timestamp."
    ),
    status: str | None = typer.Option(
        None, help="Filter annotation statuses (comma-separated) or round status."
    ),
):
    """Read published feedback without changing state; use ack explicitly afterward."""
    run_command(
        "discuss inbox",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": discussions.inbox(
                    s,
                    c,
                    reader,
                    include_all=all_items,
                    round_id=round_id,
                    doc_id=doc,
                    since=since,
                    statuses=status.split(",") if status else None,
                )
            },
        ),
    )


@discuss_app.command("ack")
def ack(
    reader: str = typer.Option(
        ...,
        help="Persistent reader identity; inbox is read-only, ack advances its cursor.",
    ),
    ids: str = typer.Option(..., help="Comma-separated annotation IDs to acknowledge."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Advance the per-reader cursor for processed annotations."""
    run_command(
        "discuss ack",
        as_json,
        lambda: _write(project, apply, lambda s, c: s.ack(reader, ids.split(","))),
    )


@discuss_app.command("status")
def status(
    basis: str | None = typer.Option(
        None, help="User-origin annotation authorizing settlement."
    ),
    ann_id: str = typer.Argument(..., help="Annotation ID, such as ANN-0001."),
    value: str = typer.Option(
        ...,
        "--set",
        help="New status: open, needs_research, answered, settled or dismissed.",
    ),
    expected_ann_version: int | None = typer.Option(
        None,
        help="Annotation row version read by the agent; rejects concurrent changes.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Update an annotation status with optional stale-read protection."""
    run_command(
        "discuss status",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: s.status(
                ann_id,
                expected_version=expected_ann_version
                or s.get("annotations", ann_id)["version"],
                status=value,
                status_by="agent",
                basis=basis,
            ),
        ),
    )


@discuss_app.command("ask")
def ask(
    doc: str = typer.Option(..., help="Filter or target stable document ID."),
    expected_version: str = typer.Option(
        ..., help="Document SHA-256 read by the agent; rejects stale reads."
    ),
    body_file: str = typer.Option(
        ..., help="UTF-8 body file path, or - for stdin; text is preserved verbatim."
    ),
    anchor_exact: str = typer.Option(
        ..., help="Exact selected text or formula source for the anchor."
    ),
    model: str = typer.Option(..., help="Author model name for provenance."),
    section: str = typer.Option("", help="Heading containing the selected anchor."),
    target_kind: str = typer.Option(
        "text", help="Anchor kind: text, table_cell or formula."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Publish an agent question anchored to an exact document version."""
    run_command(
        "discuss ask",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "annotation": s.add_annotation(
                    doc,
                    expected_version=expected_version,
                    body=_bytes(body_file).decode("utf-8"),
                    anchor={
                        "exact": anchor_exact,
                        "sectionPath": [section] if section else [],
                        "targetKind": target_kind,
                    },
                    kind="agent_question",
                    author_type="agent",
                    author_id="agent",
                    author_model=model,
                )
            },
        ),
    )


@discuss_app.command("reply")
def reply(
    ann_id: str = typer.Argument(..., help="Annotation ID, such as ANN-0001."),
    body_file: str = typer.Option(
        ..., help="UTF-8 body file path, or - for stdin; text is preserved verbatim."
    ),
    model: str = typer.Option(..., help="Author model name for provenance."),
    expected_ann_version: int | None = typer.Option(
        None,
        help="Annotation row version read by the agent; rejects concurrent changes.",
    ),
    status: str | None = typer.Option(
        None, help="Filter annotation statuses (comma-separated) or round status."
    ),
    require_current: bool = typer.Option(
        False, help="Reject replies if the document has since been rewritten."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Reply verbatim to feedback on its original document version."""
    run_command(
        "discuss reply",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "reply": s.reply(
                    ann_id,
                    expected_version=s.get("annotations", ann_id)["version_sha256"],
                    expected_ann_version=expected_ann_version
                    or s.get("annotations", ann_id)["version"],
                    body=_bytes(body_file).decode("utf-8"),
                    author_id="agent",
                    author_model=model,
                    status=status,
                    require_current=require_current,
                )
            },
        ),
    )


@discuss_app.command("approve")
def approve(
    round_id: str = typer.Option(
        ..., "--topic", "--round", help="Discussion topic slug."
    ),
    summary: str = typer.Option(..., help="Approval summary."),
    annotations: str = typer.Option(
        ..., help="Comma-separated annotation IDs supporting approval."
    ),
    approved_by: str = typer.Option(
        "agent-for-user", help="Approval actor: user or agent-for-user."
    ),
    authorized_by: str | None = typer.Option(
        None,
        help="User authorization in their own words; required for agent "
        "approval or --confirm.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Record round approval with annotation references and user authorization."""
    run_command(
        "discuss approve",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "approval": s.approve(
                    round_id,
                    summary=summary,
                    annotation_ids=annotations.split(","),
                    approved_by=approved_by,
                    authorization=authorized_by,
                )
            },
        ),
    )


@discuss_app.command("export-store")
def export_store(
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
    force: bool = typer.Option(
        False, help="Explicitly overwrite a diverged export or conflicting destination."
    ),
):
    """Regenerate the deterministic ops/annotations.jsonl backup from SQLite."""

    def action():
        context = open_project(project)
        ctx = WriteContext.for_project(context)
        target = context.resolved.material_dir / "ops/annotations.jsonl"
        opener = AnnotationStore.open if apply else AnnotationStore.open_for_preview
        with opener(context.entry.id) as store:
            plan = annotation_export.plan_export(store, ctx, target, force=force)
            if plan.problem:
                raise plan.problem
            warnings = []
            if apply:
                annotation_export.sync_export(
                    store, ctx, target, command="discuss export-store", force=force
                )
                for topic in store.rows("discussion_topics"):
                    try:
                        discussions.sync_feedback_export(
                            context, store, topic["topic_id"], force=force
                        )
                        discussions.mainline_export(
                            context, store, topic["topic_id"], force=force
                        )
                    except (ResearchError, OSError) as error:
                        warnings.append(
                            {"code": "EXPORT_FAILED", "message": str(error)}
                        )
            return CommandResult(
                {"sha256": plan.sha256, "dryRun": not apply},
                warnings=warnings,
                exit_code=4 if not apply and plan.change else 0,
            )

    run_command("discuss export-store", as_json, action)


@discuss_app.command("restore-store")
def restore_store(
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
    source: str | None = typer.Option(
        None,
        "--from",
        help="External Markdown file/folder (import) or JSONL backup path (restore).",
    ),
    replace: bool = typer.Option(
        False, help="Replace existing annotation store rows during restore."
    ),
):
    """Restore the annotation store from a JSONL backup."""

    def action():
        context = open_project(project)
        target = (
            Path(source)
            if source
            else context.resolved.material_dir / "ops/annotations.jsonl"
        )
        records = annotation_export.parse_export(target.read_bytes())
        return _write(
            project,
            apply,
            lambda s, c: {
                "restored": annotation_export.restore_rows(s, records, replace=replace)
            },
        )

    run_command("discuss restore-store", as_json, action)


@discuss_app.command("import")
def import_docs(
    source_path: str | None = typer.Argument(None),
    source: str | None = typer.Option(None, "--source"),
    topic: str | None = typer.Option(None, "--topic", "--round"),
    title: str | None = typer.Option(None),
    map_file: str | None = typer.Option(None, "--map"),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False),
):
    """Plan a lossless folder import, then apply it atomically."""

    def action():
        import yaml

        selected = source_path or source
        if not selected:
            raise ResearchError("USAGE_BAD_OPTION", "source is required", exit_code=2)
        path = Path(selected)
        chosen = topic or path.name
        mapping = yaml.safe_load(Path(map_file).read_text()) if map_file else None
        context = open_project(project)
        with AnnotationStore.open_for_preview(context.entry.id) as store:
            plan = discussions.plan_import(store, context, path, chosen, title, mapping)
        if not apply:
            return CommandResult(
                {**discussions.import_plan_data(plan), "dryRun": True}, exit_code=4
            )
        created = []

        def mutate(store, context):
            # Revalidate against concurrent writers under the vault lock.
            current = discussions.plan_import(
                store, context, path, chosen, title, mapping
            )
            return discussions.apply_import(store, context, current, created)

        try:
            return _write(project, True, mutate, ingest=False, on_commit=created.clear)
        except BaseException:
            for item in reversed(created):
                target, expected_sha = (
                    item if isinstance(item, tuple) else (item, None)
                )
                if target.is_dir():
                    try:
                        target.rmdir()
                    except OSError:
                        pass
                elif expected_sha is None or (
                    target.is_file()
                    and discussions.digest(target.read_bytes()) == expected_sha
                ):
                    target.unlink(missing_ok=True)
            raise

    run_command("discuss import", as_json, action)


@discuss_app.command("export")
def export_docs(
    round_id: str = typer.Option(
        ..., "--topic", "--round", help="Discussion topic slug."
    ),
    dest: str = typer.Option(..., help="External destination directory."),
    include_annotations: bool = typer.Option(
        False,
        "--include-annotations",
        "--with-feedback",
        help="Include annotation records in the external export.",
    ),
    include_revisions: bool = typer.Option(
        False,
        "--include-revisions",
        "--with-revisions",
        help="Include immutable Markdown version snapshots in the export.",
    ),
    force: bool = typer.Option(
        False, help="Explicitly overwrite a diverged export or conflicting destination."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Export a round to an external directory."""
    run_command(
        "discuss export",
        as_json,
        lambda: discussions.export_round(
            open_project(project),
            round_id=round_id,
            dest=Path(dest),
            include_annotations=include_annotations,
            include_revisions=include_revisions,
            force=force,
            apply=apply,
        ),
    )


def _link(store, ann_id, decision, scope, settle, basis=None):
    old = store.get("annotations", ann_id)
    if old["visibility"] != "published":
        raise ResearchError("CONFLICT", "cannot link a draft", exit_code=5)
    store.conn.execute(
        "UPDATE annotations SET decision_scope=?,decision_number=?,"
        "version=version+1 WHERE id=?",
        (scope, decision["number"], ann_id),
    )
    if settle:
        if decision["status"] != "confirmed":
            raise ResearchError(
                "CONFLICT", "settling requires a confirmed Decision", exit_code=5
            )
        store.status(
            ann_id,
            expected_version=old["version"] + 1,
            status="settled",
            status_by="agent",
            basis=basis,
        )
    new = store.get("annotations", ann_id)
    store.event("annotation", ann_id, "link-decision", old, new)
    return {"annotation": new, "decision": decision}


@discuss_app.command("link-decision")
def link_decision(
    basis: str | None = typer.Option(
        None, help="User-origin annotation authorizing settlement."
    ),
    ann_id: str = typer.Argument(..., help="Annotation ID, such as ANN-0001."),
    decision: int = typer.Option(
        ..., help="Existing Decision number in the selected scope."
    ),
    scope: str = typer.Option(
        "research", help="Decision scope: research or engineering."
    ),
    settle: bool = typer.Option(
        False, help="Settle feedback; requires a confirmed Decision."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Link an existing Decision to feedback; optionally settle it."""

    def action(store, context):
        from expnote.research.decision_store import read_store

        with read_store(context.entry.id) as decisions:
            row = decisions.get(decision) if decisions else None
            if row is None or row.get("scope", "research") != scope:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND", "Decision not found in scope", exit_code=3
                )
            return _link(store, ann_id, row, scope, settle, basis)

    run_command(
        "discuss link-decision", as_json, lambda: _write(project, apply, action)
    )


@discuss_app.command("decide")
def decide(
    basis: str | None = typer.Option(
        None, help="User-origin annotation authorizing settlement."
    ),
    ann_id: str = typer.Argument(..., help="Annotation ID, such as ANN-0001."),
    title: str = typer.Option(..., help="Human-readable title."),
    decided: str = typer.Option(..., help="Decision ruling text."),
    reason: str = typer.Option("", help="Reason for the ruling."),
    scope: str = typer.Option(
        "research", help="Decision scope: research or engineering."
    ),
    layer: str = typer.Option(
        "methodology",
        help="Decision layer; defaults to methodology in decisions.sqlite.",
    ),
    confirm: bool = typer.Option(
        False,
        help="Confirm and settle; requires --authorized-by with actual "
        "user authorization.",
    ),
    authorized_by: str | None = typer.Option(
        None,
        help="User authorization in their own words; required for agent "
        "approval or --confirm.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Write changes; default is dry-run, exit code 4 when changes are pending.",
    ),
):
    """Create and link a methodology Decision; proposed unless explicitly confirmed."""

    def action():
        from expnote.db import now_iso
        from expnote.research import decision_export
        from expnote.research.decision_store import DecisionStore
        from expnote.research.writes import require_authorization

        if confirm:
            require_authorization(authorized_by, "confirming methodology Decision")
        context = open_project(project)
        if not apply:
            return CommandResult(
                {"status": "confirmed" if confirm else "proposed", "dryRun": True},
                exit_code=4,
            )

        def create(store, context):
            ann = store.get("annotations", ann_id)
            with DecisionStore.open(
                context.entry.id, separated=context.entry.layout == "split"
            ) as decisions:
                with decisions.transaction():
                    number = decisions.max_number() + 1
                    at = now_iso()
                    row = decisions.insert(
                        dict(
                            number=number,
                            id=f"{context.profile.decision_id_prefix}-{number:03d}",
                            title=title,
                            date=at[:10],
                            layer=layer,
                            decided=decided,
                            reason=reason,
                            plans=[],
                            targets=[ann["doc_id"], ann_id],
                            supersedes=[],
                            source="cli",
                            scope=scope,
                            status="confirmed" if confirm else "proposed",
                            confirmed_by="agent-for-user" if confirm else None,
                            confirmed_on=at[:10] if confirm else None,
                            authorization=authorized_by,
                        ),
                        actor="cli",
                    )
            return _link(store, ann_id, row, scope, confirm, basis)

        result = _write(project, True, create)
        with DecisionStore.open(
            context.entry.id, separated=context.entry.layout == "split"
        ) as decisions:
            try:
                decision_export.sync_export(
                    decisions,
                    WriteContext.for_project(context),
                    decision_export.target_for(context, scope),
                    command="discuss decide",
                    scope=scope,
                )
            except (ResearchError, OSError) as error:
                result.warnings.append(
                    {
                        "code": "EXPORT_FAILED",
                        "message": f"Decision committed; export needs repair: {error}",
                    }
                )
        return result

    run_command("discuss decide", as_json, action)


@discuss_app.command("show")
def show(
    doc: str = typer.Argument(..., help="Stable document ID."),
    version: int | None = typer.Option(None, help="Archived version sequence."),
    lines: str | None = typer.Option(None, help="Inclusive source line slice a:b."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Read an immutable document version with 1-based source line numbers."""
    run_command(
        "discuss show",
        as_json,
        lambda: _read(
            project,
            lambda s, c: discussions.show_document(
                s, c, doc, version=version, lines=lines
            ),
        ),
    )


@round_app.command("open")
def light_round_open(
    topic: str | None = typer.Option(None, help="Topic."),
    mode: str = typer.Option("terminal", help="Mode."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    run_command(
        "discuss round open",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "round": discussions.open_round(
                    s, discussions.infer_topic(s, c, topic), mode
                )
            },
        ),
    )


@round_app.command("close")
def light_round_close(
    topic: str | None = typer.Option(None, help="Topic."),
    note: str = typer.Option("", help="Note."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    run_command(
        "discuss round close",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: discussions.close_round(
                s, discussions.infer_topic(s, c, topic), note
            ),
        ),
    )


@discuss_app.command("read")
def light_read(
    topic: str | None = typer.Option(None, help="Topic."),
    reader: str | None = typer.Option(None, help="Reader."),
    all_items: bool = typer.Option(False, "--all", help="All items."),
    since_round: int | None = typer.Option(None, help="Since round."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        return discussions.read_items(
            s,
            c,
            selected,
            discussions.resolve_reader(s, selected, reader),
            all_items,
            since_round,
        )

    run_command("discuss read", as_json, lambda: _read(project, action, topic=topic))


@discuss_app.command("ack")
def light_ack(
    ids: list[str] = typer.Argument(None, help="Ids."),  # noqa: B008
    upto: int | None = typer.Option(None, help="Upto."),
    topic: str | None = typer.Option(None, help="Topic."),
    reader: str | None = typer.Option(None, help="Reader."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        active = discussions.resolve_reader(s, selected, reader)
        if not ids and upto is None:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "provide annotation IDs or --upto <cursor>",
                exit_code=2,
            )
        if ids:
            for ident in ids:
                ann = s.get("annotations", ident)
                if ann["topic_id"] != selected:
                    raise ResearchError(
                        "CONFLICT", "ack target belongs to another topic", exit_code=5
                    )
            chosen = ids
        else:
            chosen = [
                a["id"]
                for a in s.inbox(active)
                if a["topic_id"] == selected
                and upto is not None
                and a["user_rev"] <= upto
            ]
        s.ack(active, chosen, upto_rev=upto)
        return {"acked": chosen}

    run_command(
        "discuss ack", as_json, lambda: _write(project, apply, action, topic=topic)
    )


@discuss_app.command("relay")
def light_relay(
    quote: str = typer.Option(..., help="Quote."),
    about: str | None = typer.Option(None, help="About."),
    kind: str = typer.Option("comment", help="Kind."),
    topic: str | None = typer.Option(None, help="Topic."),
    model: str | None = typer.Option(None, help="Model."),
    reader: str | None = typer.Option(None, help="Reader."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        return {
            "annotation": discussions.relay_item(
                s,
                selected,
                discussions.resolve_reader(s, selected, reader),
                quote,
                kind,
                about,
                model,
            )
        }

    run_command(
        "discuss relay", as_json, lambda: _write(project, apply, action, topic=topic)
    )


@discuss_app.command("respond")
def light_respond(
    file: str = typer.Argument(..., help="File."),
    topic: str | None = typer.Option(None, help="Topic."),
    reader: str | None = typer.Option(None, help="Reader."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    def action():
        import yaml

        from expnote.research.decision_store import DecisionStore

        context = open_project(project)
        ingested = discussions.ingest_drift(context, [topic] if topic else None)
        payload = yaml.safe_load(_bytes(file))
        with (
            AnnotationStore.open_for_preview(context.entry.id) as annotations,
            DecisionStore.open_for_preview(
                context.entry.id, separated=context.entry.layout == "split"
            ) as decision_preview,
        ):
            selected = discussions.infer_topic(
                annotations, context, topic, reader=reader
            )
            discussions.validate_response(
                annotations,
                context,
                selected,
                discussions.resolve_reader(annotations, selected, reader),
                payload,
                decision_preview,
            )
        if not apply:
            with DecisionStore.open_for_preview(
                context.entry.id, separated=context.entry.layout == "split"
            ) as decisions:
                with decisions.dry_run():

                    def preview_mutate(s, c):
                        sel = discussions.infer_topic(s, c, topic, reader=reader)
                        return discussions.respond(
                            s,
                            c,
                            sel,
                            discussions.resolve_reader(s, sel, reader),
                            payload,
                            decisions,
                        )

                    result = _write(project, False, preview_mutate, ingest=False)
                    result.meta["ingested"] = [a["id"] for a in ingested]
                    return result

        # Acquire locks in canonical order: write_lock -> AnnotationStore
        # -> DecisionStore.
        ctx = WriteContext.for_project(context)
        warnings = []
        try:
            with (
                write_lock(ctx),
                AnnotationStore.open(context.entry.id) as store,
                DecisionStore.open(
                    context.entry.id, separated=context.entry.layout == "split"
                ) as decisions,
            ):
                store.actor = "cli"
                with atomic_two_store(store, decisions):
                    selected = discussions.infer_topic(
                        store, context, topic, reader=reader
                    )
                    data = discussions.respond(
                        store,
                        context,
                        selected,
                        discussions.resolve_reader(store, selected, reader),
                        payload,
                        decisions,
                    )
        except sqlite3.IntegrityError as error:
            discussions.translate_integrity(error)

        from expnote.research.writeback import _append_audit

        try:
            _append_audit(
                ctx,
                {
                    "command": "discuss respond",
                    "op": "store-mutation",
                    "actor": "cli",
                    "store": "annotations.sqlite",
                },
            )
        except OSError as error:
            warnings.append(
                {
                    "code": "AUDIT_FAILED",
                    "message": f"SQLite committed; audit write failed: {error}",
                }
            )
        with AnnotationStore.open(context.entry.id) as store:
            try:
                annotation_export.sync_export(
                    store,
                    ctx,
                    context.resolved.material_dir / "ops/annotations.jsonl",
                    command="discuss respond",
                )
            except (ResearchError, OSError) as error:
                warnings.append(
                    {
                        "code": "EXPORT_FAILED",
                        "message": f"SQLite committed; export needs repair: {error}",
                    }
                )
            try:
                discussions.sync_feedback_export(context, store, selected)
            except (ResearchError, OSError) as error:
                warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
            try:
                discussions.mainline_export(context, store, selected)
            except (ResearchError, OSError) as error:
                warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
        if payload.get("rulings"):
            from expnote.research import decision_export

            with DecisionStore.open(
                context.entry.id, separated=context.entry.layout == "split"
            ) as decisions:
                for scope in {r.get("scope", "research") for r in payload["rulings"]}:
                    try:
                        decision_export.sync_export(
                            decisions,
                            ctx,
                            decision_export.target_for(context, scope),
                            command="discuss respond",
                            scope=scope,
                        )
                    except (ResearchError, OSError) as error:
                        warnings.append(
                            {"code": "EXPORT_FAILED", "message": str(error)}
                        )
        return CommandResult(
            data,
            warnings=warnings,
            meta={"ingested": [a["id"] for a in ingested]},
        )

    run_command("discuss respond", as_json, action)


# The v2 surface replaces the individual v1 mutation commands.
_deprecated = {
    "publish-report",
    "publish-summary",
    "reply",
    "ask",
    "status",
    "approve",
    "decide",
    "link-decision",
    "inbox",
    "ack",
}
discuss_app.registered_commands[:] = [
    command
    for command in discuss_app.registered_commands
    if command.name not in _deprecated or command.callback is light_ack
]


@discuss_app.command("publish")
def light_publish(
    paths: list[str] = typer.Argument(..., help="Paths."),  # noqa: B008
    topic: str | None = typer.Option(None, help="Topic."),
    source: str | None = typer.Option(None, "--from", help="Source."),
    note: str = typer.Option("", help="Note."),
    allow_no_author_block: bool = typer.Option(False, help="Allow no author block."),
    force_unread: bool = typer.Option(False, help="Force unread."),
    as_note: bool = typer.Option(False, help="As note."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    run_command(
        "discuss publish",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: discussions.publish_paths(
                s,
                c,
                discussions.infer_topic(s, c, topic, paths),
                paths,
                source,
                allow_no_author_block,
                force_unread,
                note,
                as_note,
            ),
        ),
    )


@discuss_app.command("rulings")
def light_rulings(
    topic: str | None = typer.Option(None, help="Topic."),
    all_items: bool = typer.Option(False, "--all", help="All items."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    run_command(
        "discuss rulings",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": discussions.rulings(
                    c, discussions.infer_topic(s, c, topic), all_items
                )
            },
        ),
    )


@discuss_app.command("find")
def light_find(
    terms: str = typer.Argument(..., help="Terms."),
    topic: str | None = typer.Option(None, help="Topic."),
    versions: bool = typer.Option(False, help="Versions."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    run_command(
        "discuss find",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": discussions.find(
                    s, c, discussions.infer_topic(s, c, topic), terms, versions
                )
            },
        ),
    )


@discuss_app.command("map")
def light_map(
    topic: str | None = typer.Option(None, help="Topic."),
    since_round: int | None = typer.Option(None, help="Changes after this round."),
    format: str = typer.Option("json", help="json or mermaid."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    if format == "mermaid" and not as_json:
        result = _read(
            project,
            lambda s, c: discussions.map_read(
                s, c, discussions.infer_topic(s, c, topic), since_round=since_round
            ),
        )
        typer.echo(result.data["mermaid"], nl=False)
        return

    def action(s, c):
        if format not in ("json", "mermaid"):
            raise ResearchError(
                "USAGE_BAD_OPTION", "format must be json or mermaid", exit_code=2
            )
        return discussions.map_read(
            s, c, discussions.infer_topic(s, c, topic), since_round=since_round
        )

    run_command("discuss map", as_json, lambda: _read(project, action))

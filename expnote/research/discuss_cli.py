"""Research discussion CLI. Writes require an explicit --apply."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import typer

from expnote.research import annotation_export, discussions
from expnote.research.annotation_store import AnnotationStore, atomic_two_store
from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.envelope import CommandResult
from expnote.research.envelope import run_command as _run_command
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir
from expnote.research.writeback import WriteContext, write_lock

discuss_app = typer.Typer(
    help="Methodology discussions: topics, rounds, feedback, rulings, decisions, "
    "glossary, roadmap.",
    epilog="Documents round: read --json -> publish <paths> --apply -> respond "
    "<file> --apply (with brief:) -> turn check. Terminal round: read --json -> "
    "respond <file> --apply -> turn check. "
    "Guide: docs/guides/discussion-agent-guide.md. Writes preview by default "
    "(exit 4); add --apply.",
)
topic_app = typer.Typer(help="Create, list and show discussion topics (folders).")
round_app = typer.Typer(
    help="List rounds; open one with a note; close one on the user's words."
)
decision_app = typer.Typer(
    help="Questions for the user (2-4 options + free text): add, list, answer, "
    "withdraw, rule, reopen."
)
ruling_app = typer.Typer(
    help="Record a topic- or project-level ruling from user words."
)
roadmap_app = typer.Typer(
    help="The project roadmap (subject lanes, dated steps): show, apply.",
    invoke_without_command=True,
)
summary_app = typer.Typer(
    help="The round's summary: scaffold, check, template (required sections)."
)
diagram_app = typer.Typer(help="Store, list and export algorithm flow diagrams.")
glossary_app = typer.Typer(
    help="Terms agreed with the user (agents propose them in respond): list."
)
discuss_app.add_typer(round_app, name="round")
discuss_app.add_typer(topic_app, name="topic")
discuss_app.add_typer(decision_app, name="decision")
discuss_app.add_typer(ruling_app, name="ruling")
discuss_app.add_typer(roadmap_app, name="roadmap")
discuss_app.add_typer(summary_app, name="summary")
discuss_app.add_typer(diagram_app, name="diagram")
discuss_app.add_typer(glossary_app, name="glossary")
main_app = typer.Typer(
    help="Main decisions: methodology rulings grouped under one short statement "
    "(an agent summary), by roadmap subject."
)
discuss_app.add_typer(main_app, name="main")


def _notices():
    from expnote.research.annotation_store import drain_migration_notices

    ingest = list(discussions.INGEST_WARNINGS)
    discussions.INGEST_WARNINGS.clear()
    return drain_migration_notices() + ingest


def run_command(command, as_json, action, render=None):
    """The research envelope; every discussion error carries a remediation."""

    def guarded():
        try:
            return action()
        except ResearchError as error:
            raise discussions.with_remediation(error) from None
        except OSError as error:
            # A file expnote cannot read or write: a coded error, no traceback.
            code = (
                "FILE_UNREADABLE" if isinstance(error, PermissionError) else "IO_ERROR"
            )
            raise discussions.with_remediation(
                ResearchError(
                    code,
                    f"{error.filename or 'a file'}: {error.strerror or error}",
                    exit_code=6,
                )
            ) from None

    _run_command(command, as_json, guarded, render)


def _text(key):
    return lambda data: data[key]


def _read(project, action, *, topic=None):
    context = open_project(project)
    ingested = discussions.ingest_drift(context, [topic] if topic else None)
    with AnnotationStore.open_for_preview(context.entry.id) as store:
        from expnote.research.annotation_store import migrated_copy

        store = migrated_copy(store)
        data = action(store, context)
        extra = data.pop("_warnings", []) if isinstance(data, dict) else []
        exit_code = data.pop("_exit", 0) if isinstance(data, dict) else 0
        return CommandResult(
            data,
            warnings=_notices() + extra,
            meta={"ingested": [a["id"] for a in ingested]},
            exit_code=exit_code,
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
                    warnings=_notices() + (data or {}).pop("_warnings", []),
                    meta={"ingested": [a["id"] for a in ingested]},
                )
    ctx = WriteContext.for_project(context)
    warnings = _notices()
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
    # Re-read the project: the command may have changed its settings (root).
    context = open_project(project)
    ctx = WriteContext.for_project(context, actor=ctx.actor)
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
                discussions.annotations_export_path(context),
                command="discuss",
            )
        except (ResearchError, OSError) as error:
            warnings.append(
                {
                    "code": "EXPORT_FAILED",
                    "message": f"SQLite committed; export needs repair: {error}",
                }
            )
        if store.rows("discussion_topics"):
            try:
                discussions.sync_feedback_export(context, store)
            except (ResearchError, OSError) as error:
                warnings.append(
                    {
                        "code": "EXPORT_FAILED",
                        "message": (
                            f"SQLite committed; feedback export needs repair: {error}"
                        ),
                    }
                )
        warnings.extend(discussions.sync_records_export(context, store))
    return CommandResult(
        data or {}, warnings=warnings, meta={"ingested": [a["id"] for a in ingested]}
    )


def _diagram_topic(store, context, topic, slug=None):
    if topic:
        return discussions.infer_topic(store, context, topic)
    if slug:
        matches = [
            row
            for row in discussions.diagram_list(store, include_archived=True)
            if row["slug"] == slug
        ]
        if len(matches) == 1:
            return matches[0]["topic_id"]
        if len(matches) > 1:
            raise ResearchError(
                "USAGE_TOPIC_REQUIRED",
                "more than one topic has this diagram slug",
                exit_code=2,
            )
    return discussions.infer_topic(store, context, None)


@diagram_app.command("list")
def diagram_list(
    topic: str | None = typer.Option(None, help="Filter by discussion topic."),
    include_archived: bool = typer.Option(False, help="Include archived diagrams."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """List stored algorithm flow diagrams."""
    run_command(
        "discuss diagram list",
        as_json,
        lambda: _read(
            project,
            lambda store, context: {
                "diagrams": discussions.diagram_list(
                    store,
                    discussions.infer_topic(store, context, topic) if topic else None,
                    include_archived=include_archived,
                )
            },
        ),
    )


@diagram_app.command("show")
def diagram_show(
    slug: str = typer.Argument(..., help="Diagram slug."),
    topic: str | None = typer.Option(None, help="Discussion topic."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Show one stored diagram and its Mermaid source."""
    run_command(
        "discuss diagram show",
        as_json,
        lambda: _read(
            project,
            lambda store, context: {
                "diagram": discussions.diagram_show(
                    store, _diagram_topic(store, context, topic, slug), slug
                )
            },
        ),
    )


@diagram_app.command("set")
def diagram_set(
    slug: str = typer.Argument(..., help="Diagram slug."),
    title: str = typer.Option(..., help="Human-readable diagram title."),
    file: str | None = typer.Option(None, "--file", help="Mermaid source file path."),
    stdin: bool = typer.Option(
        False, "--stdin", help="Read Mermaid source from stdin."
    ),
    mermaid_source: str | None = typer.Option(
        None, "--mermaid", help="Mermaid source text."
    ),
    summary: str = typer.Option("", help="Optional diagram summary."),
    round_no: int | None = typer.Option(
        None, "--round", help="Discussion round number."
    ),
    topic: str | None = typer.Option(None, help="Discussion topic."),
    project: ProjectOption = None,
    apply: bool = typer.Option(
        False,
        help=(
            "Write changes; default is dry-run, exit code 4 when changes "
            "are pending."
        ),
    ),
    as_json: JsonOption = False,
):
    """Create or update a topic diagram; provide exactly one source option."""
    supplied = sum((file is not None, stdin, mermaid_source is not None))
    if supplied != 1:
        raise typer.BadParameter("provide exactly one of --file, --stdin, or --mermaid")
    if file is not None:
        raw = _bytes(file)
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ResearchError(
                "USAGE_BAD_OPTION", "Mermaid source file must be UTF-8", exit_code=2
            ) from error
    elif stdin:
        import sys

        try:
            source = sys.stdin.buffer.read().decode("utf-8")
        except UnicodeDecodeError as error:
            raise ResearchError(
                "USAGE_BAD_OPTION", "Mermaid stdin must be UTF-8", exit_code=2
            ) from error
    else:
        source = mermaid_source or ""

    def action(store, context):
        topic_id = _diagram_topic(store, context, topic)
        return {
            "diagram": discussions.diagram_set(
                store,
                context,
                topic_id,
                slug,
                title=title,
                mermaid=source,
                summary=summary,
                round_no=round_no,
                actor="cli",
            )
        }

    run_command(
        "discuss diagram set",
        as_json,
        lambda: _write(project, apply, action, actor="cli", topic=topic),
    )


def _diagram_archive_command(action_name, action):
    def command(
        slug: str = typer.Argument(..., help="Diagram slug."),
        topic: str | None = typer.Option(None, help="Discussion topic."),
        project: ProjectOption = None,
        apply: bool = typer.Option(
            False,
            help=(
                "Write changes; default is dry-run, exit code 4 when changes "
                "are pending."
            ),
        ),
        as_json: JsonOption = False,
    ):
        def mutate(store, context):
            topic_id = _diagram_topic(store, context, topic, slug)
            return {"diagram": action(store, topic_id, slug, actor="cli")}

        run_command(
            f"discuss diagram {action_name}",
            as_json,
            lambda: _write(project, apply, mutate, actor="cli", topic=topic),
        )

    diagram_app.command(action_name)(command)


_diagram_archive_command("archive", discussions.diagram_archive)
_diagram_archive_command("restore", discussions.diagram_restore)


@topic_app.command("new")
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
        "discuss topic new",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: discussions.create_round(s, c, round_id, title),
        ),
    )


@topic_app.command("list")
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


@topic_app.command("show")
def round_show(
    round_id: str | None = typer.Argument(None, help="Topic slug (inferred if one)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Show a topic: documents, rounds (mode, notes, who closed), open decisions."""
    from expnote.research.discuss_records import list_decisions

    def action(s, c):
        topic = discussions.infer_topic(s, c, round_id)
        return {
            "topic": discussions.round_details(s, c, topic),
            "docs": sorted(
                (d for d in s.rows("discussion_docs") if d["topic_id"] == topic),
                key=discussions.seq_key,
            ),
            "rounds": discussions.round_list(s, topic),
            "openDecisions": list_decisions(s, topic=topic, status="open"),
        }

    run_command("discuss topic show", as_json, lambda: _read(project, action))


@round_app.command("list")
def rounds_list(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """List rounds with mode, status, notes, who closed them and documents."""
    run_command(
        "discuss round list",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": discussions.round_list(s, discussions.infer_topic(s, c, topic))
            },
        ),
    )


def _bytes(path):
    import sys

    if path == "-":
        return sys.stdin.buffer.read()
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"cannot read {path}: {error.strerror}",
            exit_code=3,
            remediation="input files are relative to the shell's current directory",
        ) from None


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
        target = discussions.annotations_export_path(context)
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
                if store.rows("discussion_topics"):
                    try:
                        discussions.sync_feedback_export(context, store, force=force)
                    except (ResearchError, OSError) as error:
                        warnings.append(
                            {"code": "EXPORT_FAILED", "message": str(error)}
                        )
                warnings.extend(
                    discussions.sync_records_export(context, store, force=force)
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
            else discussions.annotations_export_path(context)
        )
        records = annotation_export.parse_export(_bytes(str(target)))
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
            data = discussions.import_plan_data(plan)
            warnings = data.pop("_warnings")
            return CommandResult(
                {**data, "dryRun": True}, warnings=warnings, exit_code=4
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
                            domain="methodology",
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
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    mode: str = typer.Option("terminal", help="terminal or documents."),
    note: str | None = typer.Option(None, help="What this round is about."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Open a round (or set the open round's mode and note)."""
    run_command(
        "discuss round open",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "round": discussions.open_round(
                    s, discussions.infer_topic(s, c, topic), mode, note
                )
            },
        ),
    )


@round_app.command("close")
def light_round_close(
    quote: str | None = typer.Option(
        None, help="The user's words that close the round, verbatim (required)."
    ),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    note: str = typer.Option("", help="Closing note (what the round settled)."),
    reader: str | None = typer.Option(None, help="Reader id (default: main)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Close the open round on the user's words; open decisions are carried."""

    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        if not quote or not quote.strip():
            raise ResearchError(
                "USER_WORDS_REQUIRED",
                "only the user closes a round; pass the user's words with --quote",
                exit_code=5,
                remediation="expnote discuss round close --quote '<the user's "
                "words>' --apply, or let the user close it in the Web UI",
            )
        basis = discussions.relay_item(
            s,
            selected,
            discussions.resolve_reader(s, selected, reader),
            quote,
            "approval",
        )
        data = discussions.close_round(
            s, selected, note, closed_by="relayed", basis=basis["id"]
        )
        return discussions.with_map_diagnostics(s, c, selected, data)

    run_command("discuss round close", as_json, lambda: _write(project, apply, action))


@discuss_app.command("read")
def light_read(
    topic: str | None = typer.Option(None, help="Topic."),
    reader: str | None = typer.Option(None, help="Reader."),
    all_items: bool = typer.Option(False, "--all", help="All items."),
    since_round: int | None = typer.Option(None, help="Since round."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Pending feedback (exact anchors, marked/assumed), answered decisions, cursor."""
    from expnote.research.discuss_turn import turn_findings

    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        data = discussions.read_items(
            s,
            c,
            selected,
            discussions.resolve_reader(s, selected, reader),
            all_items,
            since_round,
        )
        data["_warnings"] = turn_findings(s, c, selected)
        return discussions.with_map_diagnostics(s, c, selected, data)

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
    """Acknowledge items (and answered decisions with --upto) without replying."""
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
        answers = []
        terms = []
        if upto is not None:
            from expnote.research import glossary
            from expnote.research.discuss_records import ack_answers_upto

            answers = ack_answers_upto(s, active, selected, upto)
            terms = glossary.ack_upto(s, active, selected, upto)
        return {"acked": chosen, "ackedDecisions": answers, "ackedTerms": terms}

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
    adds: str | None = typer.Option(
        None,
        help="What your wording adds beyond the user's quoted words; puts it in "
        "the user's review queue (or, while delegated confirmation is on, "
        "records it as confirmed for the user). Leave out when it only "
        "restates them.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    """Record the user's terminal words verbatim (marked relayed)."""
    from expnote.research.discuss_records import delegated_flags

    def action(s, c):
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        ann = discussions.relay_item(
            s,
            selected,
            discussions.resolve_reader(s, selected, reader),
            quote,
            kind,
            about,
            model,
            adds=adds,
        )
        review = (
            None
            if adds is None
            else "delegated"
            if ann["id"] in delegated_flags(s)
            else "queued"
        )
        return {
            "annotation": ann,
            "needsReview": review == "queued",
            "confirmedForUser": review == "delegated",
            "adds": adds,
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
    """Apply one YAML file: replies, relayed, rulings, decisions, map, round."""
    def action():

        from expnote.research.decision_store import DecisionStore

        context = open_project(project)
        ingested = discussions.ingest_drift(context, [topic] if topic else None)
        payload = _load_yaml(file)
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
        warnings = _notices()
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
                    discussions.annotations_export_path(context),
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
                discussions.sync_feedback_export(context, store)
            except (ResearchError, OSError) as error:
                warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
            warnings.extend(discussions.sync_records_export(context, store))
        warnings.extend(data.pop("_warnings", []))
        if data.get("carriedDecisions"):
            warnings.append(
                {
                    "code": "DECISIONS_CARRIED",
                    "message": "round closed with open decisions carried forward: "
                    + ", ".join(d["id"] for d in data["carriedDecisions"]),
                }
            )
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
    append: str | None = typer.Option(
        None,
        "--append",
        help="Add this file's text at the end of the tracked document as a new "
        "version (correction note; not for summaries).",
    ),
    allow_summary_append: bool = typer.Option(
        False, help="Allow --append on a summary (normally refused)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Apply."),
):
    """Publish new documents, or a new version of a tracked one (--from/--append)."""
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
                append,
                allow_summary_append,
            ),
        ),
    )


@discuss_app.command("rulings")
def light_rulings(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    all_items: bool = typer.Option(
        False, "--all", help="Include proposed, superseded and withdrawn rulings."
    ),
    project_wide: bool = typer.Option(
        False,
        "--project-wide",
        help="Every topic's rulings plus project-level ones.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Rulings in force with category, level and review state."""
    run_command(
        "discuss rulings",
        as_json,
        lambda: _read(
            project,
            lambda s, c: {
                "items": discussions.rulings(
                    c,
                    None if project_wide else discussions.infer_topic(s, c, topic),
                    all_items,
                    store=s,
                    project=project_wide,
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
    """Search documents, feedback, replies, rulings (all), rounds, decisions."""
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
    """The topic main-line map (json or mermaid)."""
    if format == "mermaid" and not as_json:
        run_command(
            "discuss map",
            False,
            lambda: _read(
                project,
                lambda s, c: discussions.map_read(
                    s, c, discussions.infer_topic(s, c, topic), since_round=since_round
                ),
            ),
            render=_text("mermaid"),
        )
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


def _load_yaml(path):
    import yaml

    try:
        return yaml.safe_load(_bytes(path))
    except yaml.YAMLError as error:
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"invalid YAML in {path}: {error}",
            exit_code=2,
            remediation="use YAML block scalars (|) for text with backslashes or "
            "colons",
        ) from None


def _two_store_write(project, apply, action, *, scopes=("research",)):
    """Write both stores atomically, then regenerate exports."""
    from expnote.research import decision_export
    from expnote.research.decision_store import DecisionStore

    if not apply:
        with DecisionStore.open_for_preview(
            open_project(project).entry.id,
            separated=open_project(project).entry.layout == "split",
        ) as decisions:
            with decisions.dry_run():
                return _write(project, False, lambda s, c: action(s, c, decisions))
    result = _write(project, True, action, two_store=True)
    context = open_project(project)
    with DecisionStore.open(
        context.entry.id, separated=context.entry.layout == "split"
    ) as decisions:
        for scope in scopes:
            try:
                decision_export.sync_export(
                    decisions,
                    WriteContext.for_project(context),
                    decision_export.target_for(context, scope),
                    command="discuss",
                    scope=scope,
                )
            except (ResearchError, OSError) as error:
                result.warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
    return result


@decision_app.command("add")
def decision_add(
    file: str = typer.Argument(
        ...,
        help="YAML: question, summary, options [{label, description, recommended}], "
        "link.",
    ),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project_level: bool = typer.Option(
        False, "--project-level", help="A project-wide decision (no topic)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Register a question for the user; it stays listed until answered."""
    from expnote.research import discuss_records as records

    def action(s, c):
        payload = _load_yaml(file)
        if isinstance(payload, dict) and set(payload) == {"decisions"}:
            payload = payload["decisions"]
        entries = payload if isinstance(payload, list) else [payload]
        selected = discussions.infer_topic(s, c, topic)
        current = discussions.open_round(s, selected)
        out = []
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - {
                "question",
                "summary",
                "options",
                "link",
                "project",
            }:
                raise ResearchError(
                    "USAGE_BAD_OPTION",
                    "the file holds decisions: [{question, summary, options, link, "
                    "project}] (the respond format, without answer)",
                    exit_code=2,
                    remediation="see section (d) of "
                    "docs/guides/discussion-agent-guide.md",
                )
            out.append(
                records.add_decision(
                    s,
                    c,
                    raised_topic=selected,
                    topic=None if project_level or entry.get("project") else selected,
                    round_no=current["round_no"],
                    question=entry.get("question"),
                    options=entry.get("options"),
                    link=entry.get("link"),
                    summary=entry.get("summary"),
                )
            )
        return {"decisions": out, "_warnings": records.decision_notices(out)}

    run_command("discuss decision add", as_json, lambda: _write(project, apply, action))


@decision_app.command("list")
def decision_list(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project_wide: bool = typer.Option(False, "--project-wide", help="All topics."),
    round_no: int | None = typer.Option(None, "--round", help="Only this round."),
    status: str = typer.Option("open", help="open, answered, withdrawn or all."),
    format: str = typer.Option("json", help="json or markdown."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """List decisions grouped by round; open ones of closed rounds are carried."""
    from expnote.research import discuss_records as records

    def action(s, c):
        selected = None if project_wide else discussions.infer_topic(s, c, topic)
        if format == "markdown":
            return {"markdown": records.decisions_markdown(s, selected).decode()}
        items = records.list_decisions(
            s, topic=selected, project=project_wide, round_no=round_no, status=status
        )
        groups = {}
        for d in items:
            key = f"{d['topic'] or 'project'}#{d['round'] or 0}"
            groups.setdefault(key, []).append(d["id"])
        return {"items": items, "byRound": groups}

    run_command(
        "discuss decision list",
        as_json,
        lambda: _read(project, action),
        render=_text("markdown") if format == "markdown" else None,
    )


@glossary_app.command("list")
def glossary_list(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project_wide: bool = typer.Option(
        False, "--project-wide", help="Every topic's terms, not only one topic's."
    ),
    all_terms: bool = typer.Option(False, "--all", help="Include retired terms."),
    format: str = typer.Option("json", help="json or markdown (GLOSSARY.md)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Project-level terms and the topic's: agreed (use them) and proposed."""
    from expnote.research import glossary

    def action(s, c):
        if format == "markdown":
            return {"markdown": glossary.glossary_markdown(s).decode()}
        selected = None if project_wide else discussions.infer_topic(s, c, topic)
        return {
            "topic": selected,
            "items": glossary.terms(
                s, selected, project=project_wide, include_retired=all_terms
            ),
        }

    run_command(
        "discuss glossary list",
        as_json,
        lambda: _read(project, action),
        render=_text("markdown") if format == "markdown" else None,
    )


@decision_app.command("answer")
def decision_answer(
    ident: str = typer.Argument(..., help="Decision id, such as DQ-0003."),
    quote: str = typer.Option(..., help="The user's answer in their words, verbatim."),
    option: str | None = typer.Option(None, help="Label of the option chosen."),
    text: str | None = typer.Option(None, help="Free-text part of the answer."),
    reader: str | None = typer.Option(None, help="Reader id (default: main)."),
    adds: str | None = typer.Option(
        None,
        help="What your wording adds beyond the user's quoted words; puts it in "
        "the user's review queue. Leave out when it only restates them.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Record an answer the user gave in the terminal (marked as relayed)."""
    from expnote.research import discuss_records as records

    def action(s, c):
        row = s.get("user_decisions", ident)
        topic = row["topic_id"] or discussions.infer_topic(s, c, None)
        return {
            "decision": records.answer_decision(
                s,
                ident,
                option=option,
                text=text,
                by="relayed",
                quote=quote,
                round_no=s.open_round_no(topic),
                reader=discussions.resolve_reader(s, topic, reader),
                adds=adds,
            )
        }

    run_command(
        "discuss decision answer", as_json, lambda: _write(project, apply, action)
    )


@decision_app.command("withdraw")
def decision_withdraw(
    ident: str = typer.Argument(..., help="Decision id, such as DQ-0003."),
    reason: str = typer.Option(..., help="Why the question is no longer needed."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Withdraw an open decision (kept in history)."""
    from expnote.research import discuss_records as records

    run_command(
        "discuss decision withdraw",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "decision": records.withdraw_decision(s, ident, reason=reason)
            },
        ),
    )


@decision_app.command("rule")
def decision_rule(
    ident: str = typer.Argument(..., help="An answered decision, such as DQ-0003."),
    title: str = typer.Option(..., help="Ruling title."),
    category: str = typer.Option(
        "direction",
        help="constraint, definition, direction, rejected-route or process.",
    ),
    level: str = typer.Option("topic", help="topic or project."),
    decided: str | None = typer.Option(
        None, help="Own wording; default is the question and the answer verbatim."
    ),
    adds: str | None = typer.Option(
        None,
        help="What your wording adds beyond the user's quoted words; puts it in "
        "the user's review queue. Leave out when it only restates them.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Turn an answered decision into a ruling in one step (linked both ways)."""
    from expnote.research import discuss_records as records

    run_command(
        "discuss decision rule",
        as_json,
        lambda: _two_store_write(
            project,
            apply,
            lambda s, c, d: {
                "ruling": records.decision_to_ruling(
                    s,
                    c,
                    d,
                    ident,
                    title=title,
                    category=category,
                    level=level,
                    decided=decided,
                    adds=adds,
                )
            },
        ),
    )


@ruling_app.command("add")
def ruling_add(
    title: str = typer.Option(..., help="Ruling title."),
    decided: str = typer.Option(..., help="What is ruled."),
    quote: str = typer.Option(..., help="The user's words it rests on, verbatim."),
    category: str = typer.Option(
        "direction",
        help="constraint, definition, direction, rejected-route or process.",
    ),
    level: str = typer.Option("topic", help="topic, or project (visible everywhere)."),
    reason: str = typer.Option("", help="Why."),
    supersedes: str | None = typer.Option(None, help="Comma-separated ruling ids."),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    reader: str | None = typer.Option(None, help="Reader id (default: main)."),
    adds: str | None = typer.Option(
        None,
        help="What your wording adds beyond the user's quoted words; puts it in "
        "the user's review queue. Leave out when it only restates them.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Record a ruling from relayed user words (in force; queued only with --adds)."""
    from expnote.research import discuss_records as records

    def action(s, c, d):
        selected = discussions.infer_topic(s, c, topic)
        relayed = discussions.relay_item(
            s, selected, discussions.resolve_reader(s, selected, reader), quote
        )
        return {
            "ruling": records.record_ruling(
                s,
                c,
                d,
                topic=selected,
                round_no=s.open_round_no(selected),
                title=title,
                decided=decided,
                reason=reason,
                category=category,
                level=level,
                basis=dict(id=relayed["id"], quote=quote, user_typed=False),
                supersedes=[x for x in (supersedes or "").split(",") if x.strip()],
                adds=adds,
            ),
            "relayed": relayed["id"],
        }

    run_command(
        "discuss ruling add",
        as_json,
        lambda: _two_store_write(project, apply, action),
    )


@discuss_app.command("consensus")
def consensus(
    topic: str | None = typer.Option(None, help="Topic slug; default: whole project."),
    format: str = typer.Option("markdown", help="markdown or json."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """The consensus record: rulings in force by category, with history."""
    from expnote.research import discuss_records as records

    def action(s, c):
        if topic:
            s.get("discussion_topics", topic)
        if format == "json":
            return {
                "items": records.ruling_rows(
                    c, s, topic, include_all=True, project=topic is None
                )
            }
        return {"markdown": records.consensus_markdown(c, s, topic).decode()}

    run_command(
        "discuss consensus",
        as_json,
        lambda: _read(project, action),
        render=_text("markdown") if format == "markdown" else None,
    )


@roadmap_app.callback()
def roadmap_show(
    ctx: typer.Context,
    format: str = typer.Option("markdown", help="markdown, mermaid or json."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Show the roadmap: subject lanes, dated steps, status, needs next."""
    from expnote.research import discuss_records as records

    if ctx.invoked_subcommand:
        return

    def action(s, c):
        data = records.roadmap_read(c, s)
        if format == "json":
            return data
        if format == "mermaid":
            return {"text": records.roadmap_mermaid(data)}
        return {"text": records.roadmap_markdown(data).decode()}

    run_command(
        "discuss roadmap",
        as_json,
        lambda: _read(project, action),
        render=_text("text") if format != "json" else None,
    )


@roadmap_app.command("apply")
def roadmap_apply_cmd(
    file: str = typer.Argument(..., help="YAML with subjects: [...] and nodes: [...]."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Add or change subject lanes and coarse (project-level) roadmap steps."""
    from expnote.research import discuss_records as records

    run_command(
        "discuss roadmap apply",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {"aliases": records.roadmap_apply(s, c, _load_yaml(file))},
        ),
    )


@summary_app.command("scaffold")
def summary_scaffold(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    round_no: int | None = typer.Option(None, "--round", help="Default: open round."),
    title: str | None = typer.Option(None, help="Document title."),
    model: str | None = typer.Option(None, help="Author block: model."),
    dispatcher: str | None = typer.Option(None, help="Author block: dispatcher."),
    write: str | None = typer.Option(
        None, help="Create this file (inside the topic folder) with the scaffold."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """The round summary's outline: required sections; reports under Materials."""
    from expnote.research import discuss_records as records

    def action(s, c):
        selected = discussions.infer_topic(s, c, topic)
        data = records.summary_scaffold(
            s,
            c,
            selected,
            round_no=round_no,
            title=title,
            model=model,
            dispatcher=dispatcher,
        )
        if write:
            target = discussions.resolve_doc_path(c, s, selected, write)
            if target.exists():
                raise ResearchError(
                    "CONFLICT",
                    f"{target} exists; the scaffold never overwrites",
                    exit_code=5,
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(data["markdown"], encoding="utf-8")
            data["written"] = str(target)
        return data

    run_command(
        "discuss summary scaffold",
        as_json,
        lambda: _read(project, action),
        render=None if write else _text("markdown"),
    )


@summary_app.command("check")
def summary_check(
    path: str | None = typer.Argument(
        None, help="Summary file; default: the summary of the open or last round."
    ),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Report missing, out-of-order and not-top-level required sections."""
    from expnote.research import discuss_records as records
    from expnote.research.storage_paths import file_path

    def action(s, c):
        required = records.required_sections(c)
        absolute = bool(path) and Path(path).is_absolute()
        selected = (
            None
            if absolute
            else discussions.infer_topic(s, c, topic, [path] if path else ())
        )
        if path:
            target = (
                Path(path)
                if absolute
                else discussions.resolve_doc_path(c, s, selected, path)
            )
            if not target.is_file():
                raise ResearchError(
                    "ADDRESS_NOT_FOUND",
                    f"summary file missing: {target}",
                    exit_code=3,
                    remediation="paths are relative to the topic folder",
                )
            text = target.read_text(encoding="utf-8-sig")
            name = path
        else:
            docs = sorted(
                (
                    d
                    for d in s.rows("discussion_docs")
                    if d["topic_id"] == selected and d["doc_kind"] == "summary"
                ),
                key=lambda d: (d["round_no"] or 0, discussions.seq_key(d)),
            )
            if not docs:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND", "no summary published yet", exit_code=3
                )
            name = docs[-1]["file_key"]
            text = file_path(c.resolved, name).read_text(encoding="utf-8-sig")
        result = records.check_summary(text, required)
        result["path"] = name
        return result

    def run():
        result = _read(project, action)
        result.warnings.extend(records_warnings(result.data))
        if not result.data["ok"]:
            result.exit_code = 1
        return result

    def records_warnings(data):
        from expnote.research import discuss_records as records

        return records.summary_warnings(data, data["path"])

    run_command("discuss summary check", as_json, run)


@summary_app.command("template")
def summary_template(
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False, help="Create the editable template file if it does not exist."
    ),
):
    """Show the summary template; --apply writes it as an editable project reference."""
    from expnote.research import discuss_records as records

    def action():
        context = open_project(project)
        text, target, custom = records.summary_template(context)
        data = {
            "path": target,
            "custom": custom,
            "requiredSections": records.required_sections(context),
            "text": text,
        }
        if apply and not custom:
            from expnote.research.writeback import _apply_one, plan_owned_file

            ctx = WriteContext.for_project(context)
            with write_lock(ctx):
                change = plan_owned_file(ctx, Path(target), text.encode(), "template")
                if change:
                    Path(target).parent.mkdir(parents=True, exist_ok=True)
                    _apply_one(
                        ctx,
                        change,
                        command="discuss summary template",
                        authorization=None,
                        no_quiet=True,
                    )
            data["written"] = True
        return CommandResult(data, exit_code=4 if not apply and not custom else 0)

    run_command("discuss summary template", as_json, action)


@discuss_app.command("signatures")
def signatures_cmd(
    set_values: list[str] = typer.Option(  # noqa: B008
        None,
        "--set",
        help="An agent-reply signature (repeat for several); replaces the list.",
    ),
    clear: bool = typer.Option(False, help="Drop the stored list (use the profile)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Show or set the agent-reply signatures that end a `by user:` comment."""
    import json

    def show(s, c):
        values, source = discussions.signature_setting(c, s)
        return {"signatures": list(values), "source": source}

    if not set_values and not clear:
        run_command("discuss signatures", as_json, lambda: _read(project, show))
        return

    def change(s, c):
        if clear:
            s.conn.execute("DELETE FROM meta WHERE key='agent_signatures'")
        else:
            values = [v for v in set_values if v.strip()]
            if not values:
                raise ResearchError(
                    "USAGE_EMPTY_TEXT", "a signature is empty", exit_code=2
                )
            s.meta_set("agent_signatures", json.dumps(values, ensure_ascii=False))
        s.event("settings", "agent_signatures", "set", None, {"clear": clear})
        return show(s, c)

    run_command("discuss signatures", as_json, lambda: _write(project, apply, change))


@discuss_app.command("root")
def root_cmd(
    set_path: str | None = typer.Option(
        None, "--set", help="Absolute directory outside the vault for topic folders."
    ),
    clear: bool = typer.Option(
        False, help="Go back to the default root under the project."
    ),
    move: bool = typer.Option(
        False, help="Move the existing topic folders to the new root (no copies)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Show or set where the project's discussion topic folders live."""

    def show(s, c):
        root = document_dir(c.resolved, c.profile, "discuss")
        return {
            "root": str(root),
            "external": bool(c.resolved.discussions_dir),
            "setting": c.resolved.entry.discussions_dir or None,
            "annotationsExport": str(discussions.annotations_export_path(c)),
        }

    if not set_path and not clear:
        run_command("discuss root", as_json, lambda: _read(project, show))
        return
    if set_path and clear:
        raise typer.BadParameter("--set and --clear exclude each other")

    def change(s, c):
        plan = discussions.discussions_root_plan(c, s, None if clear else set_path)
        if plan["moves"] and not move:
            raise ResearchError(
                "CONFLICT",
                f"{len(plan['moves'])} existing folder(s) or file(s) live under "
                f"{plan['current']}; switching the root without moving them would "
                "leave tracked documents behind",
                exit_code=5,
                remediation="add --move to move them to the new root (no copy is "
                "kept), or move them yourself and import the folders in place",
            )
        if s.path.name == ":memory:":
            return {k: v for k, v in plan.items() if k not in ("entry", "resolved")}
        return discussions.apply_discussions_root(c, s, plan)

    run_command("discuss root", as_json, lambda: _write(project, apply, change))


def _interactive() -> bool:
    """True when a person is at the terminal (stdin is a TTY)."""
    import sys

    return sys.stdin.isatty()


@discuss_app.command("promote")
def promote_cmd(
    round_no: int = typer.Option(..., "--round", help="A closed round of the topic."),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        help="Copy into the vault; only in an interactive terminal, after typing "
        "the topic id. Agents never use it.",
    ),
):
    """Copy a closed round's summary and the records into the vault (user only)."""

    def plan_only(s, c):
        selected = discussions.infer_topic(s, c, topic)
        return discussions.promote_view(
            discussions.promote_plan(c, s, selected, round_no)
        )

    if not apply:
        run_command(
            "discuss promote",
            as_json,
            lambda: CommandResult(
                {**_read(project, plan_only).data, "dryRun": True}, exit_code=4
            ),
        )
        return

    def guarded():
        if not _interactive():
            raise ResearchError(
                "PROMOTE_USER_ONLY",
                "promotion into the vault is the user's decision: --apply runs only "
                "in an interactive terminal with a typed confirmation",
                exit_code=5,
                remediation="the user runs this command in their own terminal, or "
                "uses 'Promote to vault' on the closed round in the Web UI; an "
                "agent only tells the user the round can be promoted",
            )
        preview = _read(project, plan_only).data
        for item in preview["files"]:
            typer.echo(f"  {item['source']} -> {item['target']}", err=True)
        typed = typer.prompt(
            f"Type the topic id ({preview['topic']}) to copy these files into "
            "the vault",
            default="",
            show_default=False,
            err=True,
        )
        if typed.strip() != preview["topic"]:
            raise ResearchError(
                "PROMOTE_NOT_CONFIRMED",
                "the typed text does not match the topic id; nothing was copied",
                exit_code=5,
                remediation="run it again and type the topic id exactly",
            )

        def change(s, c):
            plan = discussions.promote_plan(c, s, preview["topic"], round_no)
            return discussions.apply_promote(c, s, plan, actor="cli-user")

        return _write(project, True, change, actor="cli-user")

    run_command("discuss promote", as_json, guarded)


# ---------------------------------------------------------------- main decisions


def _refs(values):
    return [x.strip() for v in values or [] for x in str(v).split(",") if x.strip()]


def _main_text(data):
    from expnote.research.main_decisions import STATEMENT_LABELS

    rows = [data["mainDecision"]] if "mainDecision" in data else data.get("groups", [])
    lines = []
    for g in rows:
        label = STATEMENT_LABELS.get(g.get("statementBy") or g.get("statement_by"), "")
        members = g.get("memberTargets") or g.get("members") or []
        lines.append(
            f"{g['id']}  {g.get('date') or g.get('settled_on')}  "
            f"[{g.get('subject') or g.get('subject_id')}]  {g['statement']}  "
            f"({label}; {len(members)} rulings)"
        )
    if "ungrouped" in data:
        lines.append(f"ungrouped rulings in force: {len(data['ungrouped'])}")
    return "\n".join(lines) or "no main decisions"


@main_app.command("list")
def main_list(
    topic: str | None = typer.Option(
        None, help="Only main decisions with rulings visible in this topic."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Main decisions by subject (lane order), newest first, with ungrouped rulings."""
    from expnote.research import main_decisions

    run_command(
        "discuss main list",
        as_json,
        lambda: _read(
            project, lambda s, c: main_decisions.view(c, s, topic=topic)
        ),
        render=_main_text,
    )


@main_app.command("show")
def main_show(
    ident: str = typer.Argument(..., help="Main decision id (MD-0001 or 1)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """One main decision with its member rulings."""
    from expnote.research import main_decisions

    def action(s, c):
        row = main_decisions._get(s, ident)
        groups = main_decisions.view(c, s)["groups"]
        return {"mainDecision": next(g for g in groups if g["id"] == row["id"])}

    run_command(
        "discuss main show", as_json, lambda: _read(project, action), render=_main_text
    )


@main_app.command("create")
def main_create(
    subject: str = typer.Option(..., help="Roadmap subject (lane) id, e.g. L2."),
    date: str = typer.Option(..., help="When the matter was settled (YYYY-MM-DD)."),
    statement: str = typer.Option(
        ..., help="Short statement: your summary of the rulings (agent summary)."
    ),
    members: list[str] = typer.Option(  # noqa: B008
        [], "--member", "-m", help="Ruling id (repeat or comma-separate), in order."
    ),
    author: str = typer.Option("agent", help="Author label, e.g. the model name."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Create a main decision grouping methodology rulings."""
    from expnote.research import main_decisions

    run_command(
        "discuss main create",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "mainDecision": main_decisions.create(
                    s,
                    c,
                    subject=subject,
                    date=date,
                    statement=statement,
                    members=_refs(members),
                    author=author,
                )
            },
        ),
    )


@main_app.command("edit")
def main_edit(
    ident: str = typer.Argument(..., help="Main decision id."),
    statement: str | None = typer.Option(None, help="New statement (agent summary)."),
    date: str | None = typer.Option(None, help="New settled date (YYYY-MM-DD)."),
    subject: str | None = typer.Option(None, help="New roadmap subject id."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Change a main decision's statement, date or subject."""
    from expnote.research import main_decisions

    run_command(
        "discuss main edit",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "mainDecision": main_decisions.edit(
                    s, c, ident, statement=statement, date=date, subject=subject
                )
            },
        ),
    )


@main_app.command("assign")
def main_assign(
    ident: str = typer.Argument(..., help="Main decision id."),
    rulings: list[str] = typer.Argument(..., help="Ruling ids to append, in order."),  # noqa: B008
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Append rulings to a main decision (a ruling joins at most one)."""
    from expnote.research import main_decisions

    run_command(
        "discuss main assign",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "mainDecision": main_decisions.assign(s, c, ident, _refs(rulings))
            },
        ),
    )


@main_app.command("unassign")
def main_unassign(
    rulings: list[str] = typer.Argument(..., help="Ruling ids to take out."),  # noqa: B008
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Take rulings out of their main decision (they become ungrouped)."""
    from expnote.research import main_decisions

    run_command(
        "discuss main unassign",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "changed": main_decisions.unassign(s, c, _refs(rulings))
            },
        ),
    )


@main_app.command("reorder")
def main_reorder(
    ident: str = typer.Argument(..., help="Main decision id."),
    rulings: list[str] = typer.Argument(..., help="All its rulings, in the new order."),  # noqa: B008
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Put a main decision's rulings in a new order."""
    from expnote.research import main_decisions

    run_command(
        "discuss main reorder",
        as_json,
        lambda: _write(
            project,
            apply,
            lambda s, c: {
                "mainDecision": main_decisions.reorder(s, c, ident, _refs(rulings))
            },
        ),
    )


@main_app.command("apply")
def main_apply(
    file: str = typer.Argument(
        ..., help="YAML/JSON: main_decisions: [...] and/or unassign: [...]."
    ),
    author: str = typer.Option(
        "agent", help="Author label for entries that do not give one."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Create and change many main decisions in one reviewed step."""
    from expnote.research import main_decisions

    def action(s, c):
        report = main_decisions.apply_batch(s, c, _load_yaml(file), author=author)
        return dict(report, groups=main_decisions.view(c, s)["groups"])

    run_command(
        "discuss main apply", as_json, lambda: _write(project, apply, action)
    )


# ---------------------------------------------------------------- review


review_app = typer.Typer(
    help="The user's review queue: list it, confirm items on the user's explicit "
    "instruction, flag an item for review."
)
discuss_app.add_typer(review_app, name="review")


def _review_scopes(context):
    return ("research", "engineering") if context.entry.layout == "split" else (
        "research",
    )


def _review_write(project, apply, action):
    """A two-store write whose action returns `_decision_scopes` (dropped)."""

    def wrapped(s, c, d):
        data = action(s, c, d)
        data.pop("_decision_scopes", None)
        return data

    return _two_store_write(
        project, apply, wrapped, scopes=_review_scopes(open_project(project))
    )


def _review_text(data):
    lines = []
    for item in data.get("items", []):
        lines.append(f"{item['target']}  [{item['kind']}]  {item['statement']}")
        if item.get("quote"):
            lines.append(f"    words: {item['quote']}")
        if item.get("adds"):
            lines.append(f"    agent added: {item['adds']}")
    if data.get("delegated"):
        return "\n".join(lines) or "nothing was confirmed for the user by an agent"
    return "\n".join(lines) or "nothing awaits the user's review"


@review_app.command("list")
def review_list_cmd(
    topic: str | None = typer.Option(None, help="Only this topic's queue."),
    delegated: bool = typer.Option(
        False,
        "--delegated",
        help="List instead the items confirmed for the user by an agent under "
        "the standing permission (delegated confirmation), newest first.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Items that need the user's review: target, statement, words, adds note."""
    from expnote.research import discuss_records, discuss_review

    def action(s, c):
        setting = discuss_records.review_delegation(s)
        if delegated:
            queue = discuss_review.review_list(c, s, topic)
            items = discuss_review.delegated_items(c, s, topic, queue=queue)
        else:
            items = discuss_review.review_list(c, s, topic)
        return {"items": items, "delegated": delegated, "reviewDelegation": setting}

    run_command(
        "discuss review list",
        as_json,
        lambda: _read(project, action),
        render=_review_text,
    )


@review_app.command("delegate")
def review_delegate_cmd(
    on: bool | None = typer.Option(
        None,
        "--on/--off",
        help="Turn delegated confirmation on or off for the project.",
    ),
    authorized_by: str | None = typer.Option(
        None,
        "--authorized-by",
        help="The user's own words instructing the change (required).",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Turn delegated confirmation on or off, only on the user's instruction.

    While it is on, an item an agent records with `adds` is confirmed for the
    user under that standing permission instead of entering the review queue;
    the user sees it on the page and can still reject it. Items already in the
    queue stay there.
    """
    from expnote.research import discuss_review

    def action(s, c):
        if on is None:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "say --on or --off",
                exit_code=2,
                remediation="expnote discuss review delegate --on --authorized-by "
                "'<the user's words>' --apply",
            )
        return discuss_review.delegate(s, on, authorized_by=authorized_by)

    run_command(
        "discuss review delegate",
        as_json,
        lambda: _write(project, apply, action, actor="agent-for-user"),
        render=_delegation_text,
    )


def _delegation_text(data):
    setting = data["reviewDelegation"]
    state = "on" if setting["on"] else "off"
    text = f"delegated confirmation is {state}"
    if setting.get("words"):
        text += f" (the user's words: {setting['words']})"
    return text + (" [dry run]" if data.get("dryRun") else "")


def _targets_file(path):
    payload = _load_yaml(path)
    if isinstance(payload, dict) and set(payload) == {"targets"}:
        payload = payload["targets"]
    if not isinstance(payload, list) or not all(
        isinstance(x, (str, int)) for x in payload
    ):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "the file is a YAML list of targets (or targets: [...])",
            exit_code=2,
            remediation="write one target per list item, e.g. - dq:DQ-0001",
        )
    return [str(x) for x in payload]


@review_app.command("confirm")
def review_confirm_cmd(
    targets: list[str] = typer.Argument(  # noqa: B008
        None,
        help="Targets: ANN-n, DQ-n or dq:DQ-n, decision:<scope>:<n>, a ruling id.",
    ),
    authorized_by: str | None = typer.Option(
        None,
        "--authorized-by",
        help="The user's own words instructing you to confirm (required).",
    ),
    file: str | None = typer.Option(
        None, "--file", help="YAML list of targets (or targets: [...])."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Confirm items for the user, only on the user's explicit instruction."""
    from expnote.research import discuss_review

    def action():
        refs = list(targets or []) + (_targets_file(file) if file else [])
        if not refs:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "name at least one target, or --file",
                exit_code=2,
                remediation="list them with expnote discuss review list",
            )
        return _review_write(
            project,
            apply,
            lambda s, c, d: discuss_review.confirm(
                c, s, d, refs, authorized_by=authorized_by
            ),
        )

    run_command("discuss review confirm", as_json, action)


@review_app.command("flag")
def review_flag_cmd(
    target: str = typer.Argument(..., help="The item to put in the review queue."),
    adds: str = typer.Option(
        ..., help="What the agent's wording adds beyond the user's words."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Flag an item for the user's review (sets or replaces its note)."""
    from expnote.research import discuss_review

    run_command(
        "discuss review flag",
        as_json,
        lambda: _write(
            project, apply, lambda s, c: discuss_review.flag(c, s, target, adds=adds)
        ),
    )


@ruling_app.command("supersede")
def ruling_supersede(
    old: str = typer.Argument(..., help="The ruling a later one restates."),
    by: str = typer.Option(..., "--by", help="The ruling in force that restates it."),
    reason: str = typer.Option(..., help="Why OLD is retired."),
    authorized_by: str | None = typer.Option(
        None, "--authorized-by", help="The user's own words (required)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Retire a ruling that a later ruling restates (on the user's instruction)."""
    from expnote.research import discuss_review

    run_command(
        "discuss ruling supersede",
        as_json,
        lambda: _review_write(
            project,
            apply,
            lambda s, c, d: discuss_review.supersede(
                c, s, d, old, by, reason=reason, authorized_by=authorized_by
            ),
        ),
    )


@ruling_app.command("reword")
def ruling_reword(
    target: str | None = typer.Argument(None, help="The ruling to reword."),
    title: str | None = typer.Option(None, help="New title."),
    decided: str | None = typer.Option(None, help="New ruled text."),
    reason: str | None = typer.Option(None, help="New reason."),
    why: str | None = typer.Option(None, help="Why the wording changes (required)."),
    clear_flag: bool = typer.Option(
        False, "--clear-flag", help="Drop the review flag and its adds note."
    ),
    adds: str | None = typer.Option(None, help="Set or replace the adds note."),
    file: str | None = typer.Option(
        None,
        "--file",
        help="YAML list (or reword: [...]) of {target, title, decided, reason, "
        "why, clear_flag, adds}; applied all or nothing.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Reword an unreviewed agent-worded ruling in place (same id, version + 1)."""
    from expnote.research import discuss_review

    def change(s, c, d):
        if (target is None) == (file is None):
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "name one ruling, or give --file",
                exit_code=2,
                remediation="expnote discuss ruling reword <ruling> --decided ... "
                "--why ...",
            )
        if file is not None:
            return {
                "reworded": discuss_review.reword_batch(c, s, d, _load_yaml(file))
            }
        return {
            "reworded": [
                discuss_review.reword(
                    c,
                    s,
                    d,
                    target,
                    title=title,
                    decided=decided,
                    reason=reason,
                    why=why,
                    clear_flag=clear_flag,
                    adds=adds,
                )
            ]
        }

    run_command(
        "discuss ruling reword",
        as_json,
        lambda: _review_write(project, apply, change),
    )


# ---------------------------------------------------------------- end of a turn


turn_app = typer.Typer(
    help="The end of an agent turn: check what would leave the page out of date."
)
discuss_app.add_typer(turn_app, name="turn")


def _turn_text(data):
    if not data["findings"]:
        return f"{data['topic']}: the page is up to date"
    lines = [f"{data['topic']}: {len(data['findings'])} finding(s)"]
    for finding in data["findings"]:
        lines.append(f"{finding['code']}: {finding['message']}")
        lines.append(f"  try: {finding['remediation']}")
    return "\n".join(lines)


@turn_app.command("check")
def turn_check(
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Read-only: unpublished documents, answers without follow-up, unreplied
    items, no brief since the user acted. Exit 0 when clean, 1 with findings."""
    from expnote.research.discuss_turn import turn_findings

    def action(s, c):
        selected = discussions.infer_topic(s, c, topic)
        findings = turn_findings(s, c, selected)
        return discussions.with_map_diagnostics(s, c, selected, {
            "topic": selected,
            "clean": not findings,
            "findings": findings,
            "_exit": 1 if findings else 0,
        })

    run_command(
        "discuss turn check",
        as_json,
        lambda: _read(project, action, topic=topic),
        render=_turn_text,
    )


@discuss_app.command("brief")
def brief_cmd(
    body_file: str = typer.Option(
        ..., "--body-file", help="Markdown file with the brief (short; see the guide)."
    ),
    model: str = typer.Option(..., help="Your model (recorded as the author)."),
    topic: str | None = typer.Option(None, help="Topic slug (inferred if one)."),
    reader: str | None = typer.Option(None, help="Reader id (default: main)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Store what this turn found as the topic's latest brief (shown on the page)."""
    from expnote.research.discuss_turn import write_brief

    def action(s, c):
        text = _bytes(body_file).decode("utf-8")
        selected = discussions.infer_topic(s, c, topic, reader=reader)
        return discussions.with_map_diagnostics(s, c, selected, {
            "brief": write_brief(
                s,
                c,
                selected,
                text,
                model=model,
                reader=discussions.resolve_reader(s, selected, reader),
            )
        })

    run_command(
        "discuss brief", as_json, lambda: _write(project, apply, action, topic=topic)
    )


@decision_app.command("reopen")
def decision_reopen(
    ident: str = typer.Argument(..., help="An answered decision, such as DQ-0007."),
    reason: str = typer.Option(..., help="Why: e.g. the answer is a question."),
    reply: str | None = typer.Option(
        None, help="Your reply, posted under the decision after the kept answer."
    ),
    model: str | None = typer.Option(None, help="Your model (recorded on the reply)."),
    reader: str | None = typer.Option(None, help="Reader id (default: main)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(False, help="Write; default is a dry run (exit 4)."),
):
    """Reopen a decision whose stored answer is really a question; the answer
    stays in the thread as the user's words."""
    from expnote.research.discuss_turn import reopen_decision

    def action(s, c):
        row = s.get("user_decisions", ident)
        topic = row["topic_id"] or row.get("raised_topic")
        return reopen_decision(
            s,
            c,
            ident,
            reason=reason,
            reply=reply,
            reader=discussions.resolve_reader(s, topic, reader) if topic else reader,
            model=model,
        )

    run_command(
        "discuss decision reopen", as_json, lambda: _write(project, apply, action)
    )

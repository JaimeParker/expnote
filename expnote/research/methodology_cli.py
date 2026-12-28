"""The methodology commands: reads over the record model and the agent's writes.

`expnote methodology` and `expnote discuss` are one Typer app (the discuss
app); this module registers the commands that act on the methodology store
(Rulings, Decisions, Questions, Findings, Risks, source references, links,
working agreements) on it. Three names the discuss app already had serve both
models, told apart by their arguments: `show` with an id that is not a
document, `decision withdraw` with a Decision id (`DSN-`), and `review`
without a subcommand.

Every write names the acting agent (`--agent <model>`, or `$EXPNOTE_ACTOR`
when it is `agent:<model>`; the names `user`, `web` and `system` are
reserved), previews by default on an in-memory copy of the store (exit 4,
`"applied": false`, nothing written) and writes with `--apply`. An applied
write runs through `discuss_cli._write`: one transaction, the `events.jsonl`
audit line, and the `_expnote` exports refreshed after the commit.

The user's own acts (5.4) are transcribed by the agent: answering or
reopening a Decision, approving or rejecting a Ruling text, agreeing to,
adding or retiring a working agreement or a term, dropping a Question,
closing a round. Each takes the user's words as exactly one of `--quote`
(the user's sentence, stored verbatim), `--choice` (the terminal dialog as
JSON) or `--choice-file` (the same JSON in a file). The store checks the
choice against the act and the text approved against the one the user saw;
this module only passes them through. An act settles at once: nothing is
queued for a later confirmation.

Source targets are only read (a regular file, for its title and sha256);
nothing is written to a vault or a markdown file, and Zotero is never
contacted.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated
from urllib.parse import quote

import typer

from expnote.research import (
    agent_products,
    annotation_outcomes,
    discuss_cli,
    doc_ids,
    doc_inbox,
    methodology_export,
    methodology_plan_cli,
    writing_rules,
)
from expnote.research import annotation_address as aa
from expnote.research import methodology_blueprint as blueprint
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    TWO_STORE_BACKUP,
    TWO_STORE_MARKER,
    AnnotationStore,
    annotation_awaiting,
    awaiting_agents,
    migrated_copy,
    store_path,
    version_choice_required,
    version_fact,
)
from expnote.research.checks import RULING_SOFT_LIMIT, methodology_warnings
from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.discuss_cli import (
    decision_app,
    discuss_app,
    glossary_app,
    review_app,
    ruling_app,
    run_command,
)
from expnote.research.envelope import CommandResult, select_fields
from expnote.research.errors import ResearchError
from expnote.research.methodology_names import BY_KIND
from expnote.research.registry import load_registry, open_project

methodology_app = discuss_app

question_app = typer.Typer(
    help="Questions: new, answer, convert; drop (on the user's words)."
)
finding_app = typer.Typer(help="Findings: add, no-consequence, retract.")
source_app = typer.Typer(
    help="Source references of a record: list, add, refresh, remove."
)
risk_app = typer.Typer(help="Risks and their fallbacks: add, set.")
link_app = typer.Typer(help="Typed links between records: add, remove.")
agreement_app = typer.Typer(
    help="Working agreements: propose (an agent's proposal); add, approve, "
    "retire (on the user's words)."
)
discuss_app.add_typer(question_app, name="question")
discuss_app.add_typer(finding_app, name="finding")
discuss_app.add_typer(source_app, name="source")
discuss_app.add_typer(risk_app, name="risk")
discuss_app.add_typer(link_app, name="link")
discuss_app.add_typer(agreement_app, name="agreement")
doc_app = typer.Typer(
    help="Documents, kept in the methodology store (not files): new, publish, "
    "show, versions, diff, record, annotate, export, import-comments, "
    "write-revisions. Overview documents (plan, evidence, result, "
    "analysis) are shown by DOC id, note_uid or path; `doc record` records "
    "the current body version and `doc annotate` publishes an annotation "
    "on it."
)
discuss_app.add_typer(doc_app, name="doc")
blueprint_app = typer.Typer(
    help="The Methodology Blueprint: the whole method as ordered steps "
    "(show, export-template, propose, diff, approve, reject)."
)
discuss_app.add_typer(blueprint_app, name="blueprint")

AgentOption = Annotated[
    str | None,
    typer.Option(
        "--agent",
        help="The acting agent: <model> or agent:<model> "
        "(default: $EXPNOTE_ACTOR when it is agent:<model>).",
    ),
]
ProductOption = Annotated[
    str | None,
    typer.Option(
        "--product",
        help="The agent program (claude-code, codex, gemini-cli, ...): a "
        "lowercase slug (default: $EXPNOTE_AGENT_PRODUCT, else detected). "
        "Two agents of one program: add a name, claude-code-reviewer.",
    ),
]
ApplyOption = Annotated[
    bool,
    typer.Option(
        "--apply", help="Write; default is a dry run on a copy (exit 4, applied false)."
    ),
]
ManyOption = list[str] | None
DocOption = Annotated[
    str | None,
    typer.Option(
        "--doc", help="Cite this document (DOC-n) as a source, so the page shows the "
        "record in it."
    ),
]
SectionOption = Annotated[
    str | None,
    typer.Option(
        "--section",
        help="The section of --doc: '§<heading number or title>' or '\"<words>\"' "
        "(an anchor the version does not hold is refused).",
    ),
]
DocVersionOption = Annotated[
    int | None,
    typer.Option(
        "--doc-version", help="The version of --doc cited (default: current)."
    ),
]
QuoteOption = Annotated[
    str | None,
    typer.Option(
        "--quote", help="The user's own sentence, verbatim (never your rewording)."
    ),
]
ChoiceOption = Annotated[
    str | None,
    typer.Option(
        "--choice",
        help='The terminal dialog as JSON: {"question": ..., "description": ..., '
        '"shown": [{"label": ..., "description": ..., "act": ...}, ...], '
        '"selected": <label>, "said_at": ...}; each shown option names the act it '
        "stands for; the dialog names the record acted on.",
    ),
]
ChoiceFileOption = Annotated[
    str | None,
    typer.Option("--choice-file", help="The same dialog JSON, in a UTF-8 file."),
]
StepOption = Annotated[
    str | None,
    typer.Option(
        "--step",
        help="Hint that this record belongs on this Blueprint step; it only "
        "records a hint and never changes the approved Blueprint.",
    ),
]

ForBatchOption = typer.Option(
    None,
    "--for-batch",
    help="Deliver this batch's instruction (BAT-...) with this document; the "
    "batch closes and its annotations are settled.",
)

DECISION_PREFIX = BY_KIND["decision"].prefix
RULING_PREFIX = BY_KIND["ruling"].prefix
LEVELS = ("FAIL", "WARN", "INFO")


# ---- plumbing -----------------------------------------------------------------------


def _usage(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _agent(value):
    """'agent:<model>' from --agent, else from $EXPNOTE_ACTOR. The reserved
    names (user, web, system) are refused, from either place."""
    raw = (value or "").strip()
    if raw and not raw.startswith("agent:"):
        raw = f"agent:{raw}"
    if not raw:
        raw = os.environ.get("EXPNOTE_ACTOR", "").strip()
        if raw and not ms.AGENT_RE.fullmatch(raw):
            raise _usage(
                f"EXPNOTE_ACTOR={raw!r} is malformed: it must read agent:<model>, "
                "the model made of letters, digits, '.', '_' or '-'",
                "set EXPNOTE_ACTOR=agent:<model>, or pass --agent <model> (which "
                "takes precedence)",
                code="USAGE_BAD_ACTOR",
            )
    if ms.reserved_agent(raw):
        raise _usage(
            f"{raw} is reserved: user, web and system are not agent names",
            "pass --agent <your model> (or EXPNOTE_ACTOR=agent:<your model>); the "
            "user's own acts take the user's words (--quote or --choice)",
            code="USAGE_BAD_ACTOR",
        )
    if not ms.AGENT_RE.fullmatch(raw):
        raise _usage(
            "a methodology write names the acting agent",
            "pass --agent <model> (stored as agent:<model>), or set "
            "EXPNOTE_ACTOR=agent:<model>",
            code="USAGE_BAD_ACTOR",
        )
    return raw


def _audit_agent(value):
    """`agent:<model>` for an optional, audit-only `--agent` (None: not given).
    A value given is checked like any agent name; $EXPNOTE_ACTOR is not read
    here, the audit line takes it by itself."""
    return _agent(value) if (value or "").strip() else None


def _many(values):
    return [v for v in values or () if v is not None]


def _outcomes_arg(outcomes, outcomes_file, outcome_notes):
    """The per-item outcomes of a delivery, or None when none was given
    (a legacy batch then delivers the old way). `--outcome <addr>=<kind>`
    repeats per annotation (the kind may be omitted after `=`), `--outcome-
    note <addr>=<text>` overrides one note, and `--outcomes-file` takes a
    JSON list of {annotation, kind?, note?, target?} (or {outcomes: [...]});
    the note defaults to the delivery's --note in the store."""
    notes = {}
    for raw in outcome_notes or ():
        ref, sep, note = raw.partition("=")
        if not sep or not ref.strip():
            raise _usage(
                "--outcome-note is <addr>=<text>",
                "--outcome-note DOC-0042/ANN-1=Read and answered.",
            )
        notes[ref.strip()] = note
    if not outcomes and not outcomes_file:
        if notes:
            raise _usage("--outcome-note needs --outcome or --outcomes-file")
        return None
    items = []
    for raw in outcomes or ():
        ref, _, kind = raw.partition("=")
        ref = ref.strip()
        if not ref:
            raise _usage(
                "--outcome is <addr>=<kind>", "--outcome DOC-0042/ANN-1=answered"
            )
        item = {"annotation": ref}
        if kind.strip():
            item["kind"] = annotation_outcomes.check_kind(kind.strip())
        items.append(item)
    if outcomes_file:
        try:
            data = json.loads(discuss_cli._bytes(outcomes_file).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise _usage(
                f"--outcomes-file {outcomes_file}: {error}",
                "a JSON list of {annotation, kind?, note?, target?}",
            ) from error
        if isinstance(data, dict):
            data = data.get("outcomes")
        if not isinstance(data, list):
            raise _usage(
                "--outcomes-file is a JSON list of outcomes, or {outcomes: [...]}"
            )
        for entry in data:
            if not isinstance(entry, dict):
                raise _usage("each outcome in --outcomes-file is an object")
            ref = (
                entry.get("annotation")
                or entry.get("annotation_id")
                or entry.get("id")
                or entry.get("addr")
                or entry.get("address")
            )
            if not isinstance(ref, str) or not ref.strip():
                raise _usage("each outcome in --outcomes-file names its annotation")
            unknown = set(entry) - {
                "annotation", "annotation_id", "id", "addr", "address",
                "kind", "note", "target",
            }  # fmt: skip
            if unknown:
                raise _usage(
                    f"an outcome has annotation, kind, note and target; "
                    f"not {sorted(unknown)}"
                )
            item = {"annotation": ref.strip()}
            if entry.get("kind"):
                item["kind"] = annotation_outcomes.check_kind(entry["kind"])
            if entry.get("note") is not None:
                item["note"] = entry["note"]
            if entry.get("target") is not None:
                item["target"] = entry["target"]
            items.append(item)
    for item in items:
        if item["annotation"] in notes:
            item["note"] = notes[item["annotation"]]
    return items


def _read_file(path, option):
    """The bytes of the regular file `path` named by `option`. A directory,
    FIFO or device is refused without being opened (so nothing blocks); a
    missing or unreadable file is a coded error."""
    try:
        info = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        raise _usage(f"{option}: no file {path}", code="USAGE_PATH_NOT_FOUND") from None
    except OSError as error:
        raise ResearchError(
            "FILE_UNREADABLE",
            f"{option}: {path}: {error.strerror or error}",
            exit_code=6,
        ) from None
    if not stat.S_ISREG(info.st_mode):
        raise _usage(
            f"{option}: {path} is not a regular file (a directory, FIFO or device); "
            "it is not read",
            "pass a regular file",
            code="USAGE_NOT_A_FILE",
        )
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        raise ResearchError(
            "FILE_UNREADABLE",
            f"{option}: {path}: {error.strerror or error}",
            exit_code=6,
        ) from None
    with os.fdopen(fd, "rb") as handle:
        # The path may have been swapped between stat and open.
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise _usage(
                f"{option}: {path} is not a regular file; it is not read",
                code="USAGE_NOT_A_FILE",
            )
        return handle.read()


def _read_text(path, option="--text-file"):
    """A UTF-8 text file (`_read_file`); other bytes are USAGE_NOT_UTF8."""
    raw = _read_file(path, option)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _usage(
            f"{option}: {path} is not UTF-8 text (byte {error.start})",
            "save the file as UTF-8",
            code="USAGE_NOT_UTF8",
        ) from None


def _choice_value(choice, choice_file):
    text = choice if choice is not None else _read_text(choice_file, "--choice-file")
    try:
        return json.loads(text)
    except ValueError as error:
        raise _usage(
            f"the choice is the dialog as JSON: {error}",
            '{"question": ..., "shown": [{"label": ..., "act": ...}], '
            '"selected": <label>}',
        ) from None


def _said(quote, choice, choice_file, by):
    """The user's words given on the command line (None when none are), as
    the agent `by` relays them: one of --quote, --choice, --choice-file."""
    given = [
        name
        for name, value in (
            ("--quote", quote),
            ("--choice", choice),
            ("--choice-file", choice_file),
        )
        if value is not None
    ]
    if len(given) > 1:
        raise _usage(
            f"the user's words are one of --quote, --choice, --choice-file, not "
            f"{' and '.join(given)}",
            "pass the sentence the user typed with --quote, or the dialog the user "
            "answered with --choice",
        )
    if not given:
        return None
    if quote is not None:
        return ms.relayed_words(quote=quote, relayed_by=by)
    return ms.relayed_words(
        choice=_choice_value(choice, choice_file), relayed_by=by
    )


def _words_required(what):
    return ResearchError(
        "USER_WORDS_REQUIRED",
        f"only the user {what}; relay the user's words",
        exit_code=7,
        remediation="pass the user's sentence verbatim with --quote '<words>', or "
        "the terminal dialog the user answered with --choice '<json>'",
    )


def _new_words(store, since):
    """The user's words recorded after `words_id` `since`."""
    return [
        words_view(r)
        for r in store.conn.execute(
            "SELECT * FROM user_words WHERE words_id>? ORDER BY words_id", (since,)
        )
    ]


def _last_words_id(store):
    return store.conn.execute(
        "SELECT COALESCE(MAX(words_id), 0) FROM user_words"
    ).fetchone()[0]


@contextlib.contextmanager
def _readonly_preview_store(project_id):
    """An in-memory, migrated copy of the project store, read without writes.

    Pending two-store recovery artifacts refuse preview instead of letting
    the normal opener restore or remove files on disk. With no pending
    artifacts the on-disk database is opened strictly read-only and backed
    up into memory; no recovery or migration touches the source file."""
    db_path = store_path(project_id)
    state_dir = db_path.parent
    pending = [
        name
        for name in (TWO_STORE_MARKER, TWO_STORE_BACKUP)
        if (state_dir / name).exists()
    ]
    if pending:
        raise ResearchError(
            "STORE_RECOVERY_PENDING",
            "the methodology store has an interrupted two-store commit waiting "
            f"for recovery ({', '.join(pending)})",
            exit_code=5,
            remediation="finish the interrupted recovery by opening the project "
            "store for a write (a methodology --apply command), then preview "
            "again",
        )
    if not db_path.is_file():
        with AnnotationStore.memory() as store:
            yield store
        return
    wal_path = Path(f"{db_path}-wal")
    shm_path = Path(f"{db_path}-shm")
    if wal_path.exists() or shm_path.exists():
        # Copy the database and live WAL sidecars into a private temporary
        # directory so reading active WAL frames never touches the source dir.
        with tempfile.TemporaryDirectory(prefix="expnote-preview-") as tmpdir:
            snap = Path(tmpdir) / db_path.name
            shutil.copy2(db_path, snap)
            if wal_path.exists():
                shutil.copy2(wal_path, Path(f"{snap}-wal"))
            if shm_path.exists():
                shutil.copy2(shm_path, Path(f"{snap}-shm"))
            source = sqlite3.connect(
                str(snap), timeout=5, isolation_level=None
            )
            try:
                copy = AnnotationStore(
                    sqlite3.connect(":memory:", isolation_level=None),
                    Path(":memory:"),
                )
                try:
                    source.backup(copy.conn)
                    store = migrated_copy(copy)
                    store.source_path = db_path
                    try:
                        yield store
                    finally:
                        if store is not copy:
                            store.conn.close()
                finally:
                    copy.conn.close()
            finally:
                source.close()
        return
    # Stable checkpointed database: immutable=1 guarantees SQLite never creates
    # -wal/-shm sidecars in the source directory, even for WAL-mode databases.
    uri = f"file:{quote(str(db_path))}?mode=ro&immutable=1"
    source = sqlite3.connect(
        uri,
        uri=True,
        timeout=5,
        isolation_level=None,
    )
    try:
        copy = AnnotationStore(
            sqlite3.connect(":memory:", isolation_level=None), Path(":memory:")
        )
        try:
            source.backup(copy.conn)
            store = migrated_copy(copy)
            store.source_path = db_path
            try:
                yield store
            finally:
                if store is not copy:
                    store.conn.close()
        finally:
            copy.conn.close()
    finally:
        source.close()


def _strict_read(project, action):
    """Run `action(store, context)` on an in-memory copy of the project store,
    read without a single write: a pending two-store recovery refuses
    (STORE_RECOVERY_PENDING), the store opens `mode=ro` and is migrated only in
    memory, and nothing is created, upgraded or recovered on disk."""
    context = open_project(project)
    with _readonly_preview_store(context.entry.id) as store:
        data = action(store, context)
    extra = data.pop("_warnings", []) if isinstance(data, dict) else []
    exit_code = data.pop("_exit", 0) if isinstance(data, dict) else 0
    return CommandResult(
        data, warnings=discuss_cli._notices() + extra, exit_code=exit_code
    )


def _preview(project, action):
    """Run `action(store, context)` on an in-memory copy, migrated to the
    current schema; nothing is written (exit 4)."""
    context = open_project(project)
    with _readonly_preview_store(context.entry.id) as store:
        with store.transaction():
            data = action(store, context)
    extra = data.pop("_warnings", [])
    return CommandResult(
        {**data, "applied": False},
        warnings=discuss_cli._notices() + extra,
        exit_code=4,
    )


def _apply(project, by, action, audit, on_commit=None):
    def act(store, context):
        return {**action(store, context), "applied": True}

    return discuss_cli._write(
        project, True, act, actor=by, audit=audit, on_commit=on_commit
    )


def _write_cmd(name, as_json, project, apply, agent, action, product=None):
    """A write: action(store, context, by) -> data."""

    def run():
        by = _agent(agent)
        bound = lambda s, c: action(s, c, by)  # noqa: E731
        with agent_products.acting(agent_products.resolve(product)):
            if not apply:
                return _preview(project, bound)
            return _apply(project, by, bound, f"discuss {name}")

    run_command(f"discuss {name}", as_json, run)


def _user_cmd(
    name,
    as_json,
    project,
    apply,
    agent,
    said,
    action,
    *,
    what=None,
    check=None,
    on_commit=None,
):
    """The user's act, relayed by the agent: action(store, context, by) ->
    data, where `by` is the user's words (`said`: quote, choice, choice file).
    With `what` the act is the user's alone and needs the words
    (USER_WORDS_REQUIRED); without it, no words make it the agent's own act,
    which the store allows or refuses. `data.words` lists the words stored.
    `check()` runs first (options the command refuses)."""

    def run():
        if check is not None:
            check()
        if what is not None and all(value is None for value in said):
            raise _words_required(what)
        agent_id = _agent(agent)
        words = _said(*said, agent_id)
        by = agent_id if words is None else words

        def bound(store, context):
            since = _last_words_id(store)
            data = action(store, context, by)
            return {**data, "words": _new_words(store, since)}

        if not apply:
            return _preview(project, bound)
        return _apply(project, agent_id, bound, f"discuss {name}", on_commit)

    run_command(f"discuss {name}", as_json, run)


def _read_cmd(name, as_json, project, action, render=None, *, prepare=True):
    run_command(
        f"discuss {name}", as_json,
        lambda: discuss_cli._read(project, action, prepare=prepare), render,
    )


def _with_step_hint(store, rec_id, step, actor, data):
    """Attach a Blueprint step hint to a newly created record's result."""
    if step is None:
        return data
    hint = blueprint.add_step_hint(store, rec_id, step, actor=actor)
    return {**data, "stepHint": hint}


@contextlib.contextmanager
def _materials(context, needed, *, refresh=True):
    """A plan-material resolver over the research index when `needed`.

    `refresh` is False where a preview must not rebuild the on-disk index
    (it builds a live in-memory index instead).
    """
    if not needed:
        yield None
        return
    from expnote.research.view import open_view

    with open_view(context=context, refresh=refresh, memory=not refresh) as view:
        yield ms.view_plan_material(view)


def _parse_json(text):
    try:
        return json.loads(text) if isinstance(text, str) else text
    except (TypeError, ValueError):
        return text


def _iso(text):
    if not text:
        return None
    at = datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _kind(store, rec_id):
    row = store.conn.execute(
        "SELECT kind FROM records WHERE rec_id=?", (rec_id,)
    ).fetchone()
    return row[0] if row else None


def _status_of(store, rec_id, kind):
    table, column = {
        "ruling": ("rulings", "state"),
        "decision": ("method_decisions", "status"),
        "question": ("questions", "status"),
        "finding": ("findings", "status"),
        "risk": ("risks", "status"),
    }.get(kind, (None, None))
    if table is None:
        return None
    row = store.conn.execute(
        f"SELECT {column} FROM {table} WHERE rec_id=?", (rec_id,)
    ).fetchone()
    return row[0] if row else None


def _table_exists(store, name):
    return bool(
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
    )


# ---- views --------------------------------------------------------------------------


def _q(text):
    return quote(str(text), safe="")


def source_url(ref, project):
    """The link the page opens for a source reference (3.8)."""
    kind, target, p = ref["kind"], ref["target"], _q(project)
    if kind == "document":
        # The document at the cited version, scrolled to the anchored section
        # and to the record's card when the page shows it there.
        query = f"?v={ref['version_seq']}"
        if ref.get("anchor"):
            query += f"&section={_q(ref['anchor'])}"
            if ref.get("rec_id"):
                query += f"&rec={_q(ref['rec_id'])}"
        return f"#/p/{p}/methodology/doc/{_q(target)}{query}"
    if kind == "markdown":
        return f"/api/research/projects/{p}/methodology/sources/{ref['ref_id']}/view"
    if kind == "file":
        # Served by the page's source viewer, read from the registered root.
        return f"/api/research/projects/{p}/methodology/sources/{ref['ref_id']}/view"
    if kind == "uri":
        from expnote.research.external_roots import safe_href

        return safe_href(target) or ""
    if kind == "zotero":
        library = ref.get("library") or ""
        if library.startswith("group:"):
            return f"zotero://select/groups/{_q(library[6:])}/items/{_q(target)}"
        return f"zotero://select/library/items/{_q(target)}"
    if kind == "obsidian":
        rel = PurePosixPath(target)
        location = Path(ref.get("location") or "")
        parts = location.parts
        vault = parts[-len(rel.parts) - 1] if len(parts) > len(rel.parts) else ""
        if ms.kept_location(ref):  # Obsidian knows the note in the vault it came from
            entry = load_registry().projects.get(project)
            if entry and entry.former_vault_roots:
                vault = Path(entry.former_vault_roots[0]).name
        return f"obsidian://open?vault={_q(vault)}&file={_q(rel.with_suffix(''))}"
    part = ref["plan_part"]
    if part == "analysis":
        # The workspace document page is the web server's own page at `/`
        # (`expnote web --workspace ...` serves it beside the research pages);
        # `target` is `<workspace>:<doc id>` and the workspace stays in the link.
        workspace, _, doc_id = target.partition(":")
        return f"/?workspace={_q(workspace)}#/doc/{_q(doc_id)}"
    stem = Path(ref["location"]).stem if ref.get("location") else target
    if part == "plan":
        return f"#/p/{p}/plan/{_q(target)}"
    if part == "evidence":
        # A stored page has no file: its location is only a name, and the target
        # is what the citer named it by (its id, as a rule).
        stored = ref.get("location") == f"{stem}.md"
        return f"#/p/{p}/ev/{_q(target if stored else stem)}"
    return f"#/p/{p}/note/{_q(stem)}"


def source_view(ref, project):
    """{ref, kind, planPart?, target, version?, anchor, title, citation?,
    library?, note, state, checkedAt, url, path?}"""
    out = {"ref": ref["ref_id"], "kind": ref["kind"]}
    if ref["kind"] == "plan-material":
        out["planPart"] = ref["plan_part"]
    out["target"] = ref["target"]
    if ref["kind"] == "document":
        out["version"] = ref["version_seq"]
    out["anchor"] = ref["anchor"]
    out["title"] = ref["title"]
    if ref["kind"] == "zotero":
        out["citation"] = ref["citation"]
        out["library"] = ref["library"]
    if ref["kind"] == "uri" and ref.get("library"):
        out["provider"] = ref["library"]
    out["note"] = ref["note"]
    out["state"] = ref["check_state"]
    out["checkedAt"] = ref["checked_at"]
    out["url"] = source_url(ref, project)
    if ref.get("location"):
        # A file or uri source's location is the words the citer gave (a line,
        # a section); for the others it is the path expnote read.
        out["location" if ref["kind"] in ("file", "uri") else "path"] = ref["location"]
    if ref["kind"] == "markdown" and ms.unrooted(ref):
        # A legacy markdown ref names an absolute path outside every registered
        # external root; still read as before (advisory only).
        out["unrooted"] = True
    if ref.get("removed_at"):
        out["removedAt"] = ref["removed_at"]
    return out


def words_view(row):
    description, shown = ms.shown_of(row)
    return {
        "wordsId": row["words_id"],
        "kind": row["kind"],
        "quote": row["quote"],
        "question": row["question"],
        "description": description,
        "shown": shown,
        "selected": _parse_json(row["selected_json"]),
        "archiveRef": row["archive_ref"],
        "standing": row["standing"],
        "saidAt": row["said_at"],
        "relayedBy": row["relayed_by"],
        "topic": row["topic_id"],
        "recordedAt": row["recorded_at"],
    }


def _words(store, ids):
    seen, out = set(), []
    for words_id in ids:
        if words_id is None or words_id in seen:
            continue
        seen.add(words_id)
        out.append(words_view(ms.words(store, words_id)))
    return out


def _pending_view(text):
    if text is None:
        return None
    return {
        "textId": text["text_id"],
        "action": text["action"],
        "body": text["body"],
        "reason": text["reason"],
        "proposedIn": text["proposed_in"],
        "proposedBy": text["proposed_by"],
    }


def ruling_view(store, rec_id):
    r = ms.ruling(store, rec_id)
    return {
        "id": r["rec_id"],
        "set": r["set_key"],
        "ordinal": r["ordinal"],
        "title": r["title"],
        "state": r["state"],
        "version": r["version"],
        "text": None if r["text"] is None else r["text"]["body"],
        "textId": None if r["text"] is None else r["text"]["text_id"],
        "pending": _pending_view(r["pending"]),
    }


def _mark_view(mark):
    return {
        "mark": mark["mark_id"],
        "reason": mark["reason"],
        "source": mark["source"],
        "markedBy": mark["marked_by"],
        "markedAt": mark["marked_at"],
    }


def _standing(store, d):
    """The standing of migrated words behind the current choice, else None."""
    if d["status"] not in ("decided", "review"):
        return None
    answer = ms.choice_answer(d)
    if answer is None or answer["words_id"] is None:
        return None
    words = ms.words(store, answer["words_id"])
    return words["standing"] if words["kind"] == "migrated" else None


def _answer_text(store, d):
    """The user's typed text behind the current choice, else None.

    `reasons` is the agent's note (empty for Web-UI answers); the user's
    own sentence lives in `user_words` and is surfaced here as
    `answerText`, next to `chosen`, so a reader sees both at once."""
    if d["chosen"] is None:
        return None
    answer = ms.choice_answer(d)
    if answer is None or answer["words_id"] is None:
        return None
    words = ms.words(store, answer["words_id"])
    if not words or words.get("kind") == "migrated":
        return None
    return words["quote"] or None


def decision_view(store, rec_id):
    d = ms.decision(store, rec_id)
    chosen = next((o for o in d["options"] if o["option_id"] == d["chosen"]), None)
    view = {
        "id": d["rec_id"],
        "title": d["title"],
        "question": d["question"],
        "status": d["status"],
        "decidedBy": d["decided_by"],
        "chosen": None
        if chosen is None
        else {"label": chosen["label"], "text": chosen["text"]},
        # The user's typed answer text, next to `chosen` (see _answer_text).
        "answerText": _answer_text(store, d),
        "options": [
            {
                "label": o["label"],
                "text": o["text"],
                "description": o["description"],
                "recommended": bool(o["recommended"]),
            }
            for o in d["options"]
        ],
        # The agent's note; empty ("") for Web-UI answers -- never the
        # user's words, which are in `answerText` / `words[].quote`.
        "reasons": d["reasons"],
        "methodRef": d["method_ref"],
        "version": d["version"],
        "standing": _standing(store, d),
        "reviewMarks": [_mark_view(m) for m in d["review_marks"]],
        "willSupersede": ms.will_supersede(store, rec_id)
        if d["status"] in ("open", "review")
        else [],
    }
    if d["status"] == "open":
        feedback = store.conn.execute(
            "SELECT w.quote FROM record_events e JOIN user_words w "
            "ON w.words_id=e.words_id WHERE e.rec_id=? AND e.action='request-options' "
            "ORDER BY e.seq DESC LIMIT 1",
            (rec_id,),
        ).fetchone()
        if feedback is not None:
            view["optionFeedback"] = feedback["quote"]
    return view


def _linked(store, rec_id, rel, side="out"):
    column, other = ("src", "dst") if side == "out" else ("dst", "src")
    return [
        r[0]
        for r in store.conn.execute(
            f"SELECT {other} FROM links WHERE {column}=? AND rel=? "
            "AND removed_at IS NULL ORDER BY link_id",
            (rec_id, rel),
        )
    ]


def question_view(store, rec_id):
    row = ms.question_row(store, rec_id)
    return {
        "id": rec_id,
        "text": row["text"],
        "status": row["status"],
        "answer": row["answer"],
        "closedBy": row["closed_by"],
        "closedAt": row["closed_at"],
        "version": row["version"],
        "raisedIn": _linked(store, rec_id, "raised-in"),
    }


def risk_view(store, rec_id):
    row = ms.risk_row(store, rec_id)
    return {
        "id": rec_id,
        "statement": row["statement"],
        "fallback": row["fallback"],
        "status": row["status"],
        "statusNote": row["status_note"],
        "version": row["version"],
        "dependsOn": _linked(store, rec_id, "depends-on"),
    }


def finding_view(store, rec_id, project):
    row = ms.finding_row(store, rec_id)
    return {
        "id": rec_id,
        "statement": row["statement"],
        "grade": row["grade"],
        "status": row["status"],
        "retractReason": row["retract_reason"],
        "noConsequence": row["no_consequence"] or None,
        "recordedBy": row["recorded_by"],
        "sources": [source_view(s, project) for s in ms.sources(store, rec_id)],
    }


def agreement_view(row):
    return {
        "id": row["wa_id"],
        "text": row["text"],
        "status": row["status"],
        "proposedBy": row["proposed_by"],
        "inForce": row["status"] == "agreed",
        "note": row["note"],
        "replaces": _parse_json(row["replaces_json"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _link_view(row, store, side):
    other = row["dst"] if side == "out" else row["src"]
    return {
        "link": row["link_id"],
        "src": row["src"],
        "rel": row["rel"],
        "dst": row["dst"],
        "otherKind": _kind(store, other),
        "note": row["note"],
        "createdBy": row["created_by"],
        "createdAt": row["created_at"],
    }


# ---- reads (5.2) --------------------------------------------------------------------


def status_data(store):
    from expnote.research.methodology_adopt import adoption_status

    def one(sql, *params):
        return store.conn.execute(sql, params).fetchone()[0]

    in_force = one("SELECT COUNT(*) FROM rulings WHERE state='in-force'")
    data = {
        "adoption": adoption_status(store),
        "rulings": {
            "inForce": in_force,
            "proposed": one("SELECT COUNT(*) FROM rulings WHERE state='proposed'"),
            "pendingTexts": one(
                "SELECT COUNT(*) FROM ruling_texts WHERE status='proposed'"
            ),
        },
        "decisions": {
            status: one("SELECT COUNT(*) FROM method_decisions WHERE status=?", status)
            for status in ("open", "decided", "review")
        },
        "questions": {
            "open": one("SELECT COUNT(*) FROM questions WHERE status='open'")
        },
        "risks": {"open": one("SELECT COUNT(*) FROM risks WHERE status='open'")},
        "batches": {
            "open": one("SELECT COUNT(*) FROM batch_instructions WHERE status='open'"),
            "uninstructed": sum(
                1
                for batch in store.conn.execute(
                    "SELECT * FROM review_batches WHERE status='published'"
                ).fetchall()
                if ms.instruction_row(store, batch["batch_id"]) is None
                and ms.uninstructed(store, dict(batch))
            ),
        },
    }
    # The Decisions an agent decided by a published method: the current state
    # only, never the answer rows (an agent's reopen also writes one).
    data["decisions"]["agentDefault"] = one(
        "SELECT COUNT(*) FROM method_decisions WHERE status='decided' "
        "AND decided_by='agent-default'"
    )
    warnings = []
    if in_force > RULING_SOFT_LIMIT:
        warnings.append(
            {
                "code": "METHOD.RULING_SOFT_LIMIT",
                "message": f"{in_force} Rulings in force (soft limit "
                f"{RULING_SOFT_LIMIT})",
            }
        )
    missing = _parse_json(store.meta_get("v13_missing_texts") or "[]") or []
    if missing:
        warnings.append(
            {
                "code": "STORE_MIGRATION_INCOMPLETE",
                "message": f"{len(missing)} document versions have no stored text",
            }
        )
    data["warnings"] = warnings
    from expnote.research import methodology_views as mv

    data["requestedPlans"] = mv.requested_plans(store)
    return data


def _status_text(data):
    lines = []
    adoption = data["adoption"]
    if adoption["adopted"]:
        lines.append(f"Adoption #{adoption['adoptionId']} recorded at {adoption['at']}")
        lines.append(f"Backup directory {adoption['backupDir']}")
        for table, counts in sorted(adoption["counts"].items()):
            lines.append(f"  {table}={counts}")
    else:
        lines.append("Adoption: not adopted")
    for group in ("rulings", "decisions", "questions", "risks", "batches"):
        counts = ", ".join(f"{key}={value}" for key, value in data[group].items())
        lines.append(f"{group.capitalize()}: {counts}")
    if data.get("requestedPlans"):
        ids = ", ".join(p["id"] for p in data["requestedPlans"])
        lines.append(f"Requested plans: {len(data['requestedPlans'])} ({ids})")
    lines.extend(f"{w['code']}: {w['message']}" for w in data["warnings"])
    return "\n".join(lines)


@discuss_app.command("status")
def status(
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Show adoption details and counts of active methodology records."""
    _read_cmd("status", as_json, project, lambda s, c: status_data(s), _status_text)


@ruling_app.command("list")
def ruling_list(
    all_items: bool = typer.Option(
        False, "--all", help="Include retired and rejected Rulings."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Rulings by set: in force and proposed, each with its pending text."""

    def action(store, context):
        states = None if all_items else ("in-force", "proposed")
        sets = []
        for key in ms.RULING_SETS:
            ids = [
                r[0]
                for r in store.conn.execute(
                    "SELECT rec_id FROM rulings WHERE set_key=? "
                    "ORDER BY ordinal, rec_id",
                    (key,),
                )
            ]
            views = [ruling_view(store, i) for i in ids]
            if states is not None:
                views = [
                    v for v in views if v["state"] in states or v["pending"] is not None
                ]
            sets.append({"key": key, "rulings": views})
        return {"sets": sets}

    _read_cmd("ruling list", as_json, project, action)


def _check_choice(value, allowed, what):
    if value not in allowed:
        raise _usage(f"{what} is one of {', '.join(allowed)}")
    return value


def _doc_placements(store, context, doc, section):
    """The section placements of the records citing `doc` (when `doc` is
    given): {rec_id: placement}, narrowed to `section` when given. Each
    placement carries `doc` and `section` beside the source placement."""
    if doc is None:
        if section is not None:
            raise _usage("--section needs --doc")
        return None
    from expnote.research import methodology_views as mv

    placements = mv.document_placements(store, context, doc)
    wanted = section.lstrip("\u00a7") if section else None
    out = {}
    for rec_id, place in placements.items():
        if wanted is not None and not (
            place["section"] == wanted or wanted in (place["anchor"] or "")
        ):
            continue
        out[rec_id] = {**place, "doc": doc}
    return out


def _placed(rows, placements):
    """Attach each row's document placement; keep only placed rows when a
    placement map is given."""
    if placements is None:
        return rows
    return [{**row, **placements[row["id"]]} for row in rows if row["id"] in placements]


@discuss_app.command("decisions")
def decisions_list(
    status: str | None = typer.Option(
        None,
        help="open, decided, review, superseded, withdrawn or all "
        "(default: open, decided and review).",
    ),
    decided_by: str | None = typer.Option(
        None, "--decided-by", help="user or agent-default (who decided it now)."
    ),
    doc: str | None = typer.Option(
        None,
        "--doc",
        help="Only Decisions citing this document (DOC-n); rows gain doc, "
        "section, ref, anchor, citedVersion, found and index.",
    ),
    section: str | None = typer.Option(
        None,
        "--section",
        help="Only Decisions citing --doc at this section (heading text).",
    ),
    fields: str | None = typer.Option(
        None, "--fields", help="Comma list of row keys to print."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Methodology Decisions: status, who decided, chosen option, options,
    standing of migrated words, open review marks, willSupersede, the user's
    words, sources, findings, plans, raisedIn, dependsOn, supersedes, topic,
    and any optionFeedback on an open Decision. --doc/--section: only the
    Decisions citing that document/section."""

    def action(store, context):
        from expnote.research import methodology_views as mv

        where, params = [], []
        if status is None:
            where.append("status IN ('open','decided','review')")
        elif status != "all":
            _check_choice(
                status,
                ("open", "decided", "review", "superseded", "withdrawn", "all"),
                "--status",
            )
            where.append("status=?")
            params.append(status)
        if decided_by is not None:
            _check_choice(decided_by, ("user", "agent-default"), "--decided-by")
            where.append("decided_by=?")
            params.append(decided_by)
        sql = "SELECT rec_id FROM method_decisions"
        if where:
            sql += " WHERE " + " AND ".join(where)
        ids = [r[0] for r in store.conn.execute(sql + " ORDER BY rec_id", params)]
        rows = [mv.decision_card(store, context, i) for i in ids]
        rows = _placed(rows, _doc_placements(store, context, doc, section))
        return {"decisions": select_fields(rows, fields)}

    _read_cmd("decisions", as_json, project, action)


def _listing(store, table, status, allowed, view, context=None):
    if status != "all":
        _check_choice(status, allowed, "--status")
    sql = f"SELECT rec_id FROM {table}"
    params = ()
    if status != "all":
        sql += " WHERE status=?"
        params = (status,)
    ids = [r[0] for r in store.conn.execute(sql + " ORDER BY rec_id", params)]
    return [
        view(store, context, i) if context is not None else view(store, i)
        for i in ids
    ]


@discuss_app.command("questions")
def questions_list(
    status: str = typer.Option(
        "open", help="open, answered, converted, dropped or all."
    ),
    doc: str | None = typer.Option(
        None,
        "--doc",
        help="Only Questions citing this document (DOC-n); rows gain doc, "
        "section, ref, anchor, citedVersion, found and index.",
    ),
    section: str | None = typer.Option(
        None,
        "--section",
        help="Only Questions citing --doc at this section (heading text).",
    ),
    fields: str | None = typer.Option(
        None, "--fields", help="Comma list of row keys to print."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Questions with their answers, where they were raised, their findings
    and sources. --doc/--section: only the Questions citing that document."""

    def action(store, context):
        from expnote.research import methodology_views as mv

        rows = _listing(
            store,
            "questions",
            status,
            ("open", "answered", "converted", "dropped", "all"),
            lambda s, c, i: mv.question_card(s, i, c.entry.id),
            context,
        )
        rows = _placed(rows, _doc_placements(store, context, doc, section))
        return {"questions": select_fields(rows, fields)}

    _read_cmd("questions", as_json, project, action)


@discuss_app.command("risks")
def risks_list(
    status: str = typer.Option("open", help="open, realized, retired or all."),
    fields: str | None = typer.Option(
        None, "--fields", help="Comma list of row keys to print."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Risks with their fallbacks, the Decisions they hang on, where they
    were raised and their sources."""

    def action(store, context):
        from expnote.research import methodology_views as mv

        rows = _listing(
            store,
            "risks",
            status,
            ("open", "realized", "retired", "all"),
            lambda s, c, i: mv.risk_item(s, i, c.entry.id),
            context,
        )
        return {"risks": select_fields(rows, fields)}

    _read_cmd("risks", as_json, project, action)


@discuss_app.command("agreements")
def agreements_list(
    all_items: bool = typer.Option(False, "--all", help="Include retired ones."),
    fields: str | None = typer.Option(
        None, "--fields", help="Comma list of row keys to print."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Working agreements: agreed ones are in force; proposed ones are an
    agent's proposal (inForce false) and wait for the user. Rows carry the
    user's words behind each agreement."""

    def action(store, context):
        from expnote.research import methodology_views as mv

        rows = [
            mv.agreement_item(store, r)
            for r in ms.agreements(store, include_retired=all_items)
        ]
        return {"agreements": select_fields(rows, fields)}

    _read_cmd("agreements", as_json, project, action)


@discuss_app.command("queue")
def queue(
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """The user's methodology queue: the waiting Blueprint proposal, pending
    Ruling texts and open or review Decisions. Counts include blueprintProposals,
    count, rulingTexts, openDecisions and reviewDecisions."""

    def action(store, context):
        from expnote.research import methodology_views as mv

        items = mv.queue_items(store)
        return {**mv.queue_counts(store), "items": items}

    def render(data):
        lines = [
            f"{i['queueKind']} {i['id']} {i.get('title') or ''}".rstrip()
            for i in data["items"]
        ]
        lines.append(
            f"count={data['count']} blueprintProposals={data['blueprintProposals']} "
            f"rulingTexts={data['rulingTexts']} "
            f"openDecisions={data['openDecisions']} "
            f"reviewDecisions={data['reviewDecisions']}"
        )
        return "\n".join(lines)

    _read_cmd("queue", as_json, project, action, render)


def review_data(store):
    rows = store.conn.execute(
        "SELECT m.*, r.kind FROM review_marks m JOIN records r ON r.rec_id=m.rec_id "
        "WHERE m.cleared_at IS NULL ORDER BY m.marked_at, m.mark_id"
    ).fetchall()
    return {
        "items": [{"id": r["rec_id"], "kind": r["kind"], **_mark_view(r)} for r in rows]
    }


@review_app.callback(invoke_without_command=True)
def review_items(
    ctx: typer.Context,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    sync: bool = typer.Option(
        False, "--sync", help="Find and repair missing plan review marks."
    ),
    agent: AgentOption = None,
    apply: ApplyOption = False,
):
    """Without a subcommand: the Decisions and Questions under review, one
    item per open review mark. With --sync, preview repairs and use --apply
    to write them. Pass options for a legacy subcommand after its name."""
    if ctx.invoked_subcommand is not None:
        given = [
            name
            for name, value in (
                ("--project", project), ("--json", as_json),
                ("--sync", sync), ("--agent", agent), ("--apply", apply),
            )
            if value
        ]
        if given:
            sub = ctx.invoked_subcommand

            def refuse():
                raise _usage(
                    f"{' and '.join(given)} before `review {sub}` would not apply "
                    "to it",
                    f"put them after the subcommand: review {sub} "
                    f"{' '.join(given)} ...",
                )

            run_command(f"discuss review {sub}", as_json, refuse)
        return
    if sync:
        methodology_plan_cli.review_sync(project, as_json, apply, agent)
        return
    if apply or agent is not None:
        def refuse():
            raise _usage("--apply and --agent require --sync", "use review --sync")
        run_command("discuss review", as_json, refuse)
        return
    _read_cmd("review", as_json, project, lambda s, c: review_data(s))


def _object_row(store, found):
    for _prefix, kind, table, column in ms.UNRECORDED:
        if kind == found["kind"]:
            row = store.conn.execute(
                f"SELECT * FROM {table} WHERE {column}=?", (found["id"],)
            ).fetchone()
            return dict(row)
    raise ResearchError("ADDRESS_NOT_FOUND", f"no {found['id']}", exit_code=3)


def _history(store, rec_id):
    return [
        {
            "seq": e["seq"],
            "action": e["action"],
            "actor": e["actor"],
            "wordsId": e["words_id"],
            "before": _parse_json(e["before"]),
            "after": _parse_json(e["after"]),
            "at": e["at"],
        }
        for e in ms.events(store, rec_id)
    ]


def _record_fields(store, kind, rec_id, project):
    if kind == "ruling":
        view = ruling_view(store, rec_id)
        view["texts"] = [
            {
                "textId": t["text_id"],
                "seq": t["seq"],
                "action": t["action"],
                "body": t["body"],
                "reason": t["reason"],
                "proposedBy": t["proposed_by"],
                "proposedIn": t["proposed_in"],
                "status": t["status"],
                "decidedWords": t["decided_words"],
                "decidedAt": t["decided_at"],
            }
            for t in ms.ruling(store, rec_id)["texts"]
        ]
        return view
    if kind == "decision":
        view = decision_view(store, rec_id)
        decision = ms.decision(store, rec_id)
        labels = {o["option_id"]: o["label"] for o in decision["options"]}
        answers = []
        for a in decision["answers"]:
            if a["words_id"] is not None:
                words = words_view(ms.words(store, a["words_id"]))
                quote, words_field = words["quote"] or None, words
            else:
                quote, words_field = None, None
            answers.append(
                {
                    "answer": a["answer_id"],
                    "outcome": a["outcome"],
                    "option": labels.get(a["option_id"]),
                    "decidedBy": a["decided_by"],
                    "wordsId": a["words_id"],
                    "quote": quote,
                    "words": words_field,
                    "reasons": a["reasons"],
                    "at": a["at"],
                }
            )
        view["answers"] = answers
        return view
    if kind == "question":
        return question_view(store, rec_id)
    if kind == "finding":
        view = finding_view(store, rec_id, project)
        view.pop("sources")
        return view
    if kind == "risk":
        return risk_view(store, rec_id)
    table, column = {
        "topic": ("discussion_topics", "topic_id"),
        "document": ("discussion_docs", "doc_id"),
        "annotation": ("annotations", "id"),
    }.get(kind, (None, None))
    if table is None:
        return {}
    row = store.conn.execute(
        f"SELECT * FROM {table} WHERE {column}=?", (rec_id,)
    ).fetchone()
    return {} if row is None else dict(row)


def _words_ids(store, kind, rec_id, history):
    ids = [e["wordsId"] for e in history]
    if kind == "decision":
        ids += [
            r[0]
            for r in store.conn.execute(
                "SELECT words_id FROM decision_answers WHERE rec_id=? "
                "ORDER BY answer_id",
                (rec_id,),
            )
        ]
    elif kind == "ruling":
        ids += [
            r[0]
            for r in store.conn.execute(
                "SELECT decided_words FROM ruling_texts WHERE rec_id=? ORDER BY seq",
                (rec_id,),
            )
        ]
    return ids


def _archive(store, context, rec_id, kind):
    """The old row an archive record stands for (3.15): its table, its old key
    and the row itself, read-only."""
    if kind not in ("archive", "annotation"):
        return None
    archive_of = store.conn.execute(
        "SELECT archive_of FROM records WHERE rec_id=?", (rec_id,)
    ).fetchone()[0]
    mark = store.conn.execute(
        "SELECT source_table, source_key FROM archive_marks WHERE rec_id=?", (rec_id,)
    ).fetchone()
    if mark is None and kind == "annotation":
        return None
    table = mark[0] if mark else archive_of
    key = mark[1] if mark else None
    from expnote.research import methodology_adopt as adopt

    row = None if not mark else adopt.archive_row(store, context, table, key)
    return {"table": table, "key": key, "row": row, "readOnly": True}


# The statuses in which a record has been replaced. Whether a record is
# superseded comes from its own status column: a `supersedes` link into a
# record that is still live (such as a Ruling in force) does not make it so.
REPLACED = {
    "ruling": ("retired",),
    "decision": ("superseded",),
    "question": ("converted",),
    "finding": ("retracted",),
}


def show_record(store, context, ident):
    """Any record or object by id (3.15 steps 1-3): its fields, links, sources,
    events, the user's words behind them, and what supersedes it."""
    from expnote.research import methodology_adopt as adopt

    # 3.15 steps 1-4: a record, an object, an alias, or an old id the archive
    # holds (the archive fallback lives in `resolve_id`, so every caller of it
    # resolves an old id the same way).
    found = ms.resolve_id(store, ident)
    project = context.entry.id
    rec_id, kind = found["id"], found["kind"]
    if kind == "annotation" and not store.conn.execute(
        "SELECT 1 FROM annotations WHERE id=?", (rec_id,)
    ).fetchone():
        # The `records` row outlives a row someone removed by hand: showing it
        # would name an annotation that is not there.
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"no annotation {rec_id}: the row it named is gone",
            exit_code=3,
        )
    record = {
        "id": rec_id,
        "kind": kind,
        "title": found["title"],
        "via": found["via"],
        "shadowed": found["shadowed"],
    }
    history = _history(store, rec_id)
    if found["via"] == "table":
        row = _object_row(store, found)
        record = {**row, **record}
        if kind == "batch":
            record["batch"] = ms.batch_view(store, rec_id)
        words_ids = [e["wordsId"] for e in history] + [row.get("words_id")]
        return {
            "record": record,
            "links": {"out": [], "in": []},
            "sources": [],
            "history": history,
            "words": _words(store, words_ids),
            "archive": None,
            "supersededBy": [],
        }
    meta = store.conn.execute(
        "SELECT created_at, created_by FROM records WHERE rec_id=? UNION ALL "
        "SELECT created_at, 'system' FROM discussion_docs WHERE doc_id=?",
        (rec_id, rec_id),
    ).fetchone()
    record.update(createdAt=meta[0], createdBy=meta[1])
    record = {**_record_fields(store, kind, rec_id, project), **record}
    links = ms.links(store, rec_id)
    data = {
        "record": record,
        "links": {
            side: [_link_view(r, store, side) for r in rows]
            for side, rows in links.items()
        },
        "sources": [source_view(s, project) for s in ms.sources(store, rec_id)],
        "history": history,
        "words": _words(store, _words_ids(store, kind, rec_id, history)),
        "archive": _archive(store, context, rec_id, kind),
        "successors": adopt.successors(store, rec_id),
        "supersededBy": [
            {"id": r["src"], "kind": _kind(store, r["src"])}
            for r in links["in"]
            if r["rel"] == "supersedes"
        ]
        if _status_of(store, rec_id, kind) in REPLACED.get(kind, ())
        else [],
    }
    _show_record_extras(store, context, kind, rec_id, record, data)
    return data


def _show_record_extras(store, context, kind, rec_id, record, data):
    """The Web UI's extra reads on a shown record, added in place: the
    section-anchored methodology records citing a document (`records`),
    the records raised in its topic (`raised`, for a topic, document or
    annotation) and an annotation's reply thread (`replies`)."""
    from expnote.research import discussions
    from expnote.research import methodology_views as mv

    if kind == "document":
        seq = record.get("current_version_seq")
        if seq is not None:
            text = mv._doc_version_text(store, context, rec_id, seq) or ""
            data["records"] = mv.document_records(store, context, rec_id, seq, text)
        try:
            doc_row = store.get("discussion_docs", rec_id)
        except ResearchError:
            doc_row = None
        if doc_row is not None:
            data["pageTarget"] = mv.doc_page_target(
                doc_row,
                project_id=context.entry.id,
                version=seq,
            )
    topic = None
    if kind == "topic":
        topic = rec_id
    elif kind == "document":
        topic = record.get("topic_id")
    elif kind == "annotation":
        topic = record.get("topic_id")
        try:
            ann_row = store.get("annotations", rec_id)
        except ResearchError:
            ann_row = None
        if ann_row is not None:
            try:
                fields = discussions.annotation_address_fields(ann_row)
            except Exception:  # noqa: BLE001 - a row without scope identity
                fields = {}
            record.update(fields)
            if ann_row.get("doc_id"):
                try:
                    doc_row = store.get("discussion_docs", ann_row["doc_id"])
                except ResearchError:
                    doc_row = None
                if doc_row is not None:
                    data["pageTarget"] = mv.doc_page_target(
                        doc_row,
                        project_id=context.entry.id,
                        version=ann_row.get("version_seq"),
                        ann=fields.get("address"),
                    )
        data["replies"] = [
            agent_products.with_author(dict(r))
            for r in store.conn.execute(
                "SELECT * FROM annotation_replies WHERE annotation_id=? "
                "ORDER BY created_at, reply_id",
                (rec_id,),
            )
        ]
    if topic:
        data["raised"] = mv.raised_in_topic(store, context, topic)


@source_app.command("list")
def source_list(
    ident: str = typer.Argument(..., help="A Finding, Decision, Question or Risk."),
    all_items: bool = typer.Option(False, "--all", help="Include removed ones."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """A record's source references, each with its state as last checked and
    the link the page opens."""

    def action(store, context):
        rec_id = ms.resolve_id(store, ident)["id"]
        return {
            "id": rec_id,
            "sources": [
                source_view(s, context.entry.id)
                for s in ms.sources(store, rec_id, include_removed=all_items)
            ],
        }

    _read_cmd("source list", as_json, project, action)


def trace_data(store, context, ident, depth=1):
    if not 1 <= depth <= 3:
        raise _usage("--depth is 1, 2 or 3")
    found = ms.resolve_id(store, ident)
    if found["kind"] != "decision":
        raise _usage(
            f"{found['id']} is a {found['kind']}; trace follows a Decision",
            "methodology show <id> shows any record",
        )
    rec_id, project = found["id"], context.entry.id
    view = decision_view(store, rec_id)
    d = ms.decision(store, rec_id)
    links = ms.links(store, rec_id)
    decision = {
        "id": rec_id,
        "title": view["title"],
        "status": view["status"],
        "chosen": view["chosen"],
        "answerText": _answer_text(store, d),
        # The agent's note; empty for Web-UI answers (see `answerText`).
        "reasons": d["reasons"],
        "decidedBy": view["decidedBy"],
        "words": _words(store, [a["words_id"] for a in d["answers"]]),
        "sources": [source_view(s, project) for s in ms.sources(store, rec_id)],
    }
    findings = []
    for row in links["in"]:
        if (
            row["rel"] in ("supports", "contradicts")
            and _kind(store, row["src"]) == "finding"
        ):
            f = finding_view(store, row["src"], project)
            findings.append(
                {
                    "id": f["id"],
                    "rel": row["rel"],
                    "grade": f["grade"],
                    "statement": f["statement"],
                    "status": f["status"],
                    "noConsequence": f["noConsequence"],
                    "sources": f["sources"],
                }
            )
    has_plan_links = _table_exists(store, "plan_links")
    plans = []
    for row in links["in"]:
        if row["rel"] != "tests":
            continue
        link = (
            store.conn.execute(
                "SELECT origin, prediction, recorded_by FROM plan_links "
                "WHERE plan_id=?",
                (row["src"],),
            ).fetchone()
            if has_plan_links
            else None
        )
        plans.append(
            {
                "id": row["src"],
                "origin": link[0] if link else None,
                "prediction": link[1] if link else None,
                "recordedBy": link[2] if link else None,
                "produced": _linked(store, row["src"], "produced"),
            }
        )
    dependents, frontier, seen = [], [rec_id], {rec_id}
    for level in range(1, depth + 1):
        following = []
        for current in frontier:
            for src in _linked(store, current, "depends-on", side="in"):
                if src in seen:
                    continue
                seen.add(src)
                following.append(src)
                kind = _kind(store, src)
                dependents.append(
                    {
                        "id": src,
                        "rel": "depends-on",
                        "kind": kind,
                        "status": _status_of(store, src, kind),
                        "depth": level,
                    }
                )
        frontier = following

    def out(rel):
        return [
            {
                "id": dst,
                "kind": _kind(store, dst),
                "status": _status_of(store, dst, _kind(store, dst)),
            }
            for dst in _linked(store, rec_id, rel)
        ]

    return {
        "decision": decision,
        "findings": findings,
        "plans": plans,
        "dependents": dependents,
        "dependsOn": [{**item, "rel": "depends-on"} for item in out("depends-on")],
        "supersedes": out("supersedes"),
        "raisedIn": out("raised-in"),
        "reviewMarks": view["reviewMarks"],
    }


@discuss_app.command("trace")
def trace(
    ident: str = typer.Argument(..., help="A Decision id (DSN-...)."),
    depth: int = typer.Option(1, help="Levels of dependents to follow (1 to 3)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """A Decision's chain: its words and sources, the Findings for and against
    it (with their sources), the plans that test it, what depends on it, what
    it depends on, supersedes and was raised in, and its review marks."""
    _read_cmd("trace", as_json, project, lambda s, c: trace_data(s, c, ident, depth))


# ---- check --------------------------------------------------------------------------


def _anchor_found(text, anchor):
    """Whether a document version holds the anchor (`render.locate_anchor`)."""
    from expnote.research.render import locate_anchor

    return locate_anchor(text, anchor)["found"]


def attach_document(store, context, rec_id, *, by, doc, section=None, version=None):
    """Cite document `doc` (at `version`, default its current one) on a record,
    with the section anchor `section`: the same source `source add` makes. An
    anchor the cited version does not hold is refused (SOURCE_ANCHOR_MISSING).
    Does nothing when `doc` is None; `section` and `version` need `doc`."""
    if doc is None:
        if section is not None or version is not None:
            raise _usage("--section and --doc-version need --doc")
        return None
    if version is None:
        row = store.conn.execute(
            "SELECT current_version_seq FROM discussion_docs WHERE doc_id=?", (doc,)
        ).fetchone()
        if row is None:
            raise ResearchError(
                "SOURCE_MISSING", f"the document {doc} does not exist", exit_code=3
            )
        version = row[0]
    anchor = (section or "").strip()
    with ms.write(store):
        ref = ms.add_source(
            store,
            rec_id,
            by=by,
            kind="document",
            target=doc,
            version_seq=version,
            anchor=anchor,
        )
        if anchor:
            text = _version_text(store, context, ref["content_sha256"])
            if text is not None and not _anchor_found(text, anchor):
                raise _usage(
                    f"the anchor {anchor} is not found in {doc} v{version}",
                    "name a heading (--section '§<number or title>') or words of the "
                    "text (--section '\"<words>\"') that the version holds",
                    code="SOURCE_ANCHOR_MISSING",
                )
    return ref


def _version_text(store, context, sha):
    row = store.conn.execute(
        "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
    ).fetchone()
    if row is not None:
        return bytes(row[0]).decode("utf-8", errors="replace")
    from expnote.research.workflow import revision_text

    try:
        return revision_text(context.entry.id, sha)
    except (OSError, ResearchError):
        return None


def _moved_to(context, sha):
    """Indexed notes with the same content (an Obsidian note moved)."""
    from expnote.research.index import ensure_index

    try:
        reader = ensure_index(context, refresh=False)
    except (ResearchError, OSError, sqlite3.Error):
        return []
    try:
        return [
            r[0]
            for r in reader.conn.execute(
                "SELECT rel FROM files WHERE sha256=? ORDER BY rel", (sha,)
            )
        ]
    except sqlite3.Error:
        return []
    finally:
        reader.close()


def _check_sources(store, context, add, record_by):
    refs = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM source_refs WHERE removed_at IS NULL ORDER BY ref_id"
        )
    ]
    needed = any(r["kind"] == "plan-material" for r in refs)
    with _materials(context, needed) as resolve:
        for ref in refs:
            where = f"{ref['rec_id']} source {ref['ref_id']}"
            if ref["kind"] in ("zotero", "uri"):
                continue
            try:
                if record_by is not None:
                    state = ms.check_source(
                        store,
                        ref["ref_id"],
                        by=record_by,
                        resolve_plan_material=resolve,
                    )
                else:
                    state = ms.inspect_source(
                        store, ref["ref_id"], resolve_plan_material=resolve
                    )["state"]
            except ResearchError as error:
                # One unreadable target (SOURCE_UNREADABLE, SOURCE_NOT_A_FILE, ...)
                # is that source's finding; the other sources are still checked.
                add(
                    "WARN", "SOURCE.UNREADABLE", where, f"{error.code}: {error.message}"
                )
                continue
            except OSError as error:
                add("WARN", "SOURCE.UNREADABLE", where, f"OSError: {error}")
                continue
            target = ref["target"] + (
                f" v{ref['version_seq']}" if ref["kind"] == "document" else ""
            )
            if state == "changed":
                add(
                    "WARN",
                    "SOURCE.CHANGED",
                    where,
                    f"the {ref['kind']} {target} changed since it was cited; "
                    f"methodology source refresh {ref['ref_id']} if the citation "
                    "holds, else remove it",
                )
            elif state == "missing":
                message = f"the {ref['kind']} {target} is not found"
                if ref["kind"] == "obsidian" and ref["content_sha256"]:
                    moved = _moved_to(context, ref["content_sha256"])
                    if moved:
                        message += f"; it may have moved to {', '.join(moved)}"
                add("WARN", "SOURCE.MISSING", where, message)
            if ref["kind"] == "document" and state == "ok":
                current = store.conn.execute(
                    "SELECT current_version_seq FROM discussion_docs WHERE doc_id=?",
                    (ref["target"],),
                ).fetchone()
                if current and current[0] and current[0] > ref["version_seq"]:
                    add(
                        "INFO",
                        "SOURCE.NEWER_VERSION",
                        where,
                        f"{ref['target']} has version {current[0]}; the source "
                        f"cites version {ref['version_seq']}",
                    )
                if ref["anchor"]:
                    text = _version_text(store, context, ref["content_sha256"])
                    if text is not None and not _anchor_found(text, ref["anchor"]):
                        add(
                            "WARN",
                            "SOURCE.MISSING",
                            where,
                            f"the anchor {ref['anchor']} is not found in "
                            f"{ref['target']} v{ref['version_seq']}",
                        )


def _check_structure(store, add, now):
    for (rec_id,) in store.conn.execute(
        "SELECT f.rec_id FROM findings f WHERE NOT EXISTS (SELECT 1 FROM source_refs s "
        "WHERE s.rec_id=f.rec_id AND s.removed_at IS NULL) ORDER BY f.rec_id"
    ):
        add("FAIL", "METHOD.FINDING_NO_SOURCE", rec_id, "a finding cites no source")
    for doc_id, seq in store.conn.execute(
        "SELECT v.doc_id, v.version_seq FROM doc_versions v WHERE NOT EXISTS "
        "(SELECT 1 FROM doc_texts t WHERE t.sha256=v.sha256) ORDER BY v.doc_id, "
        "v.version_seq"
    ):
        add("FAIL", "DOC.TEXT_MISSING", f"{doc_id} v{seq}", "no stored text")
    if store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='doc_version_amends'"
    ).fetchone():
        for doc_id, seq, rev in store.conn.execute(
            "SELECT a.doc_id, a.version_seq, a.rev FROM doc_version_amends a "
            "WHERE NOT EXISTS (SELECT 1 FROM doc_texts t WHERE t.sha256=a.sha256) "
            "ORDER BY a.doc_id, a.version_seq, a.rev"
        ):
            add(
                "FAIL", "DOC.TEXT_MISSING", f"{doc_id} v{seq} amendment {rev}",
                "no stored text",
            )  # fmt: skip
    for finding in methodology_warnings(store.conn, now):
        add(*finding)


def check_data(store, context, *, record_by=None, now=None):
    """Structure and source checks; `record_by` also records each source's
    state (an event only when it changes)."""
    findings = []

    def add(level, code, where, message):
        findings.append(
            {"level": level, "code": code, "where": where, "message": message}
        )

    from expnote.research.methodology_plan import plan_findings
    from expnote.research.view import open_view

    _check_structure(store, add, now or datetime.now(UTC))
    # The plans are read from the research index also when the store has no
    # plan link: an approved plan without one is reported.
    with open_view(context=context) as view:
        snapshot = view.snapshot
    for finding in plan_findings(
        store.conn, snapshot, exemptions=not store.exemptions_unseeded
    ):
        add(*finding)
    _check_sources(store, context, add, record_by)
    findings.sort(key=lambda f: (LEVELS.index(f["level"]), f["code"], f["where"]))
    counts = {level.lower(): 0 for level in LEVELS}
    for f in findings:
        counts[f["level"].lower()] += 1
    return {
        "findings": findings,
        "counts": counts,
        "clean": not (counts["fail"] or counts["warn"]),
        "_exit": 1 if counts["fail"] else 0,
    }


def _check_text(data):
    lines = [
        f"{f['level']}  {f['code']}  {f['where']}  {f['message']}"
        for f in data["findings"]
    ]
    return "\n".join(lines) or "methodology check: clean"


@discuss_app.command("check")
def check(
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Also record each source's state as checked (needs --agent).",
    ),
    agent: AgentOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Structure and source checks of the methodology records (FAIL, WARN,
    INFO). Read only unless --apply; exit 1 when a FAIL is found."""
    if not apply:
        _read_cmd(
            "check", as_json, project, check_data, _check_text, prepare=False
        )
        return

    def run():
        by = _agent(agent)
        result = _apply(
            project,
            by,
            lambda s, c: check_data(s, c, record_by=by),
            "discuss check",
        )
        result.exit_code = result.data.pop("_exit", 0)
        return result

    run_command("discuss check", as_json, run, _check_text)


# ---- writes: Rulings ----------------------------------------------------------------


@ruling_app.command("propose")
def ruling_propose(
    set_key: str = typer.Option(
        ..., "--set", help="subject, constraints, main-line or evaluation."
    ),
    title: str = typer.Option(..., help="One-line title."),
    text_file: str = typer.Option(..., "--text-file", help="File with the text."),
    topic: str = typer.Option(
        ..., help="The topic (or document id) the Ruling is proposed in."
    ),
    reason: str = typer.Option("", help="Why (the agent's words, not the user's)."),
    supersedes: ManyOption = typer.Option(  # noqa: B008
        None, "--supersedes", help="A Ruling or archived record it merges (repeat)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Propose a new Ruling; it is in force only once the user approves its text."""

    def action(store, context, by):
        rec_id = ms.propose_ruling(
            store,
            set_key=set_key,
            title=title,
            body=_read_text(text_file),
            proposed_in=topic,
            by=by,
            reason=reason,
            supersedes=_many(supersedes),
        )
        return {"ruling": ruling_view(store, rec_id)}

    _write_cmd("ruling propose", as_json, project, apply, agent, action)


@ruling_app.command("amend")
def ruling_amend(
    ident: str = typer.Argument(..., help="An in-force Ruling (RUL-...)."),
    text_file: str = typer.Option(..., "--text-file", help="File with the new text."),
    reason: str = typer.Option(..., help="Why the wording changes."),
    topic: str | None = typer.Option(None, help="Topic or document it is proposed in."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Propose new wording; the old text holds until the user approves."""

    def action(store, context, by):
        ms.amend_ruling(
            store,
            ident,
            body=_read_text(text_file),
            reason=reason,
            by=by,
            proposed_in=topic,
        )
        return {"ruling": ruling_view(store, ident)}

    _write_cmd("ruling amend", as_json, project, apply, agent, action)


@ruling_app.command("retire")
def ruling_retire(
    ident: str = typer.Argument(..., help="An in-force Ruling (RUL-...)."),
    reason: str = typer.Option(..., help="Why it should retire."),
    topic: str | None = typer.Option(None, help="Topic or document it is proposed in."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Propose retiring a Ruling; it holds until the user approves."""

    def action(store, context, by):
        ms.retire_ruling(store, ident, reason=reason, by=by, proposed_in=topic)
        return {"ruling": ruling_view(store, ident)}

    _write_cmd("ruling retire", as_json, project, apply, agent, action)


@ruling_app.command("withdraw")
def ruling_withdraw(
    ident: str = typer.Argument(..., help="A Ruling with a pending text."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Withdraw the pending text this agent proposed."""

    def action(store, context, by):
        ms.withdraw_ruling_text(store, ident, by=by)
        return {"ruling": ruling_view(store, ident)}

    _write_cmd("ruling withdraw", as_json, project, apply, agent, action)


# ---- the user's acts on Rulings (5.4) -----------------------------------------------

TextIdOption = Annotated[
    int,
    typer.Option(
        "--text-id",
        help="The pending text the user saw (pending.textId of ruling list); "
        "another pending text is a CONFLICT.",
    ),
]


def _ruling_act(name, ident, text_id, said, project, as_json, apply, agent, act):
    def action(store, context, by):
        act(store, ident, text_id=text_id, by=by)
        return {"ruling": ruling_view(store, ident)}

    _user_cmd(
        f"ruling {name}",
        as_json,
        project,
        apply,
        agent,
        said,
        action,
        what=f"{name}s a Ruling's text",
    )


@ruling_app.command("approve")
def ruling_approve(
    ident: str = typer.Argument(..., help="A Ruling with a pending text (RUL-...)."),
    text_id: TextIdOption = ...,
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user approves the pending text: a new Ruling comes into force, an
    amendment replaces the text in force, a retirement retires it. A choice
    shows the pending text verbatim."""
    _ruling_act(
        "approve", ident, text_id, (quote, choice, choice_file), project, as_json,
        apply, agent, ms.approve_ruling,
    )  # fmt: skip


@ruling_app.command("reject")
def ruling_reject(
    ident: str = typer.Argument(..., help="A Ruling with a pending text (RUL-...)."),
    text_id: TextIdOption = ...,
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user rejects the pending text; the text in force (if any) holds."""
    _ruling_act(
        "reject", ident, text_id, (quote, choice, choice_file), project, as_json,
        apply, agent, ms.reject_ruling,
    )  # fmt: skip


# ---- writes: Decisions --------------------------------------------------------------


def _pairs(values, what):
    """'label=text' values, in order."""
    out = []
    for value in values or ():
        label, sep, text = value.partition("=")
        if not sep or not label.strip():
            raise _usage(f"{what} is label=text: {value!r}")
        out.append((label.strip(), text))
    return out


@decision_app.command("new")
def decision_new(
    title: str = typer.Option(..., help="One-line title."),
    question: str = typer.Option(..., help="The question the Decision answers."),
    option: ManyOption = typer.Option(  # noqa: B008
        None, "--option", help="An option, label='text' (repeat; two or more)."
    ),
    describe: ManyOption = typer.Option(  # noqa: B008
        None, "--describe", help="An option's description, label='text' (repeat)."
    ),
    recommend: ManyOption = typer.Option(  # noqa: B008
        None, "--recommend", help="The label the agent recommends (repeat)."
    ),
    allow_single: bool = typer.Option(
        False, "--allow-single", help="Allow a single option."
    ),
    topic: str | None = typer.Option(None, help="Raised in this topic."),
    raised_in: ManyOption = typer.Option(  # noqa: B008
        None,
        "--raised-in",
        help="Raised in this topic, document, annotation or finding (repeat).",
    ),
    depends_on: ManyOption = typer.Option(  # noqa: B008
        None, "--depends-on", help="A Decision or Ruling it rests on (repeat)."
    ),
    supersedes: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supersedes",
        help="A Decision, Question or archived record it replaces once decided "
        "(repeat).",
    ),
    doc: DocOption = None,
    section: SectionOption = None,
    doc_version: DocVersionOption = None,
    step: StepOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Open a Decision with its options (the user answers it)."""

    def action(store, context, by):
        options = [
            {"label": label, "text": text} for label, text in _pairs(option, "--option")
        ]
        labels = {o["label"]: o for o in options}
        for label, text in _pairs(describe, "--describe"):
            if label not in labels:
                raise _usage(f"--describe names no option {label!r}")
            labels[label]["description"] = text
        for label in _many(recommend):
            if label not in labels:
                raise _usage(f"--recommend names no option {label!r}")
            labels[label]["recommended"] = True
        rec_id = ms.new_decision(
            store,
            title=title,
            question=question,
            options=options,
            by=by,
            allow_single=allow_single,
            raised_in=([topic] if topic else []) + _many(raised_in),
            depends_on=_many(depends_on),
            supersedes=_many(supersedes),
        )
        attach_document(
            store, context, rec_id, by=by, doc=doc, section=section, version=doc_version
        )
        return _with_step_hint(
            store, rec_id, step, by, {"decision": decision_view(store, rec_id)}
        )

    _write_cmd("decision new", as_json, project, apply, agent, action)


@decision_app.command("default")
def decision_default(
    ident: str = typer.Argument(..., help="An open Decision (DSN-...)."),
    option: str = typer.Option(..., help="The option label chosen."),
    method_ref: str = typer.Option(
        ..., "--method-ref", help="The published method followed (a citation)."
    ),
    reasons: str = typer.Option(..., help="Why this option."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Decide a minor design point by following a published method (the user
    can reopen it)."""

    def action(store, context, by):
        ms.default_decision(
            store, ident, option, method_ref=method_ref, reasons=reasons, by=by
        )
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision default", as_json, project, apply, agent, action)


@decision_app.command("flag")
def decision_flag(
    ident: str = typer.Argument(..., help="A decided Decision (DSN-...)."),
    reason: str = typer.Option(..., help="Why it needs another look."),
    source: str | None = typer.Option(
        None, help="The Finding (or plan) that prompted it."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Put a decided Decision under review."""

    def action(store, context, by):
        ms.flag_decision(store, ident, reason=reason, by=by, source=source)
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision flag", as_json, project, apply, agent, action)


@decision_app.command("keep")
def decision_keep(
    ident: str = typer.Argument(..., help="An agent-default Decision under review."),
    reasons: str = typer.Option("", help="Why it holds."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """End the review of an agent-default Decision, keeping its option."""

    def action(store, context, by):
        ms.keep_decision(store, ident, by=by, reasons=reasons)
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision keep", as_json, project, apply, agent, action)


@decision_app.command("change")
def decision_change(
    ident: str = typer.Argument(..., help="An agent-default Decision under review."),
    option: str = typer.Option(..., help="The other option chosen."),
    reasons: str = typer.Option(..., help="Why it changes."),
    method_ref: str | None = typer.Option(
        None, "--method-ref", help="The published method now followed."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """End the review of an agent-default Decision with another option."""

    def action(store, context, by):
        ms.change_decision(
            store, ident, option, reasons=reasons, by=by, method_ref=method_ref
        )
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision change", as_json, project, apply, agent, action)


@decision_app.command("option-add")
def decision_option_add(
    ident: str = typer.Argument(..., help="An open Decision or one under review."),
    option: str = typer.Option(..., help="The option, label='text'."),
    describe: str = typer.Option("", help="Its description."),
    recommend: bool = typer.Option(False, help="The agent recommends it."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Add an option to an open Decision or one under review."""

    def action(store, context, by):
        ((label, text),) = _pairs([option], "--option")
        ms.add_option(
            store,
            ident,
            label=label,
            text=text,
            by=by,
            description=describe,
            recommended=recommend,
        )
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision option-add", as_json, project, apply, agent, action)


def is_decision_id(ident):
    return ident.startswith(DECISION_PREFIX)


def decision_withdraw(ident, reason, project, as_json, apply, agent):
    """`decision withdraw DSN-...`: an open Decision whose question no longer
    stands."""

    def action(store, context, by):
        ms.withdraw_decision(store, ident, by=by, reason=reason)
        return {"decision": decision_view(store, ident)}

    _write_cmd("decision withdraw", as_json, project, apply, agent, action)


def decision_answer(
    ident, option, reasons, said, project, as_json, apply, agent, *, check=None
):
    """`decision answer DSN-...`: the user's answer decides an open Decision,
    or keeps or changes one under review. A choice selects that option."""

    def action(store, context, by):
        if option is None:
            raise _usage(
                "an answer names the option the user chose",
                "pass --option <label>",
                code="USAGE_MISSING_OPTION",
            )
        ms.answer_decision(store, ident, option, by=by, reasons=reasons or "")
        return {"decision": decision_view(store, ident)}

    _user_cmd(
        "decision answer",
        as_json,
        project,
        apply,
        agent,
        said,
        action,
        what="answers a Decision",
        check=check,
    )


def decision_reopen(ident, reason, said, project, as_json, apply, agent, *, check=None):
    """`decision reopen DSN-...`: back to open, on the user's words; without
    them an agent reopens only a Decision an agent decided."""

    def action(store, context, by):
        ms.reopen_decision(store, ident, by=by, reasons=reason or "")
        return {"decision": decision_view(store, ident)}

    _user_cmd(
        "decision reopen", as_json, project, apply, agent, said, action, check=check
    )


# ---- writes: Questions --------------------------------------------------------------


@question_app.command("new")
def question_new(
    text: str = typer.Option(..., help="The question."),
    raised_in: ManyOption = typer.Option(  # noqa: B008
        None, "--raised-in", help="Topic, document, annotation or finding (repeat)."
    ),
    doc: DocOption = None,
    section: SectionOption = None,
    doc_version: DocVersionOption = None,
    step: StepOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Open a Question that Findings will answer."""

    def action(store, context, by):
        rec_id = ms.new_question(store, text=text, by=by, raised_in=_many(raised_in))
        attach_document(
            store, context, rec_id, by=by, doc=doc, section=section, version=doc_version
        )
        return _with_step_hint(
            store, rec_id, step, by, {"question": question_view(store, rec_id)}
        )

    _write_cmd("question new", as_json, project, apply, agent, action)


@question_app.command("answer")
def question_answer(
    ident: str = typer.Argument(..., help="An open Question (QST-...)."),
    answer: str = typer.Option(..., help="The answer, one sentence."),
    finding: ManyOption = typer.Option(  # noqa: B008
        None,
        "--finding",
        help="A Finding that answers it (repeat); linked with supports unless it "
        "already supports or contradicts the Question.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Answer an open Question from recorded Findings."""

    def action(store, context, by):
        findings = _many(finding)
        if not findings:
            raise _usage(
                "an answer names the Findings it rests on",
                "pass --finding FND-... (repeat)",
                code="USAGE_MISSING_OPTION",
            )
        with ms.write(store):
            for fnd in findings:
                if not any(
                    ms.live_link(store, fnd, rel, ident)
                    for rel in ("supports", "contradicts")
                ):
                    ms.add_link(store, fnd, "supports", ident, by=by)
            ms.answer_question(store, ident, answer=answer, by=by)
        return {"question": question_view(store, ident)}

    _write_cmd("question answer", as_json, project, apply, agent, action)


@question_app.command("convert")
def question_convert(
    ident: str = typer.Argument(..., help="An open Question (QST-...)."),
    to: str = typer.Option(..., help="The Decision it becomes (DSN-...)."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Turn an open Question into an open Decision (which supersedes it)."""

    def action(store, context, by):
        # The store refuses a Decision that is not open (CONFLICT).
        ms.convert_question(store, ident, to=to, by=by)
        return {"question": question_view(store, ident)}

    _write_cmd("question convert", as_json, project, apply, agent, action)


@question_app.command("drop")
def question_drop(
    ident: str = typer.Argument(..., help="An open Question (QST-...)."),
    reason: str = typer.Option("", help="Why it no longer needs an answer (yours)."),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user drops an open Question; you add the reason."""

    def action(store, context, by):
        ms.drop_question(store, ident, by=by, reason=reason)
        return {"question": question_view(store, ident)}

    _user_cmd(
        "question drop",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="drops a Question",
    )


# ---- writes: Findings and sources ---------------------------------------------------


SOURCE_KEYS = {
    "kind": "kind",
    "target": "target",
    "plan_part": "plan_part",
    "planPart": "plan_part",
    "version": "version_seq",
    "version_seq": "version_seq",
    "anchor": "anchor",
    "title": "title",
    "citation": "citation",
    "library": "library",
    "vault_root": "vault_root",
    "vaultRoot": "vault_root",
    "note": "note",
    "location": "location",
    "provider": "provider",
}


def _source_spec(spec, context):
    """A source given on the command line, as add_source's options; an
    Obsidian note is in the project's vault unless vault_root says otherwise."""
    unknown = sorted(set(spec) - set(SOURCE_KEYS))
    if unknown:
        raise _usage(
            f"unknown source keys {unknown}; keys are {sorted(set(SOURCE_KEYS))}"
        )
    out = {SOURCE_KEYS[k]: v for k, v in spec.items() if v is not None}
    if "version_seq" in out and not (
        isinstance(out["version_seq"], int) and not isinstance(out["version_seq"], bool)
    ):
        raise _usage("a document source's version is an integer")
    if out.get("kind") == "obsidian" and not out.get("vault_root"):
        out["vault_root"] = str(context.resolved.vault_root)
    return out


def _source_json(text):
    try:
        value = json.loads(text)
    except ValueError as error:
        raise _usage(f"--source is a JSON object: {error}") from None
    if not isinstance(value, dict):
        raise _usage("--source is a JSON object")
    return value


@finding_app.command("add")
def finding_add(
    plan: str | None = typer.Option(None, help="The plan whose result this cites."),
    statement: str = typer.Option(..., help="One sentence."),
    grade: str = typer.Option(
        ..., help="real-training, toy, derivation or literature."
    ),
    source: ManyOption = typer.Option(  # noqa: B008
        None,
        "--source",
        help='A source as JSON, e.g. {"kind": "markdown", "target": "/abs/note.md"}; '
        "keys as for source add, e.g. a uri needs a title (repeat; at least one).",
    ),
    file: ManyOption = typer.Option(  # noqa: B008
        None,
        "--file",
        help="A file under a registered external root, <root-id>:<relpath> "
        "(repeat; shorthand for a file --source).",
    ),
    supports: ManyOption = typer.Option(  # noqa: B008
        None, "--supports", help="A Decision, Ruling, Question or Risk it supports."
    ),
    contradicts: ManyOption = typer.Option(  # noqa: B008
        None,
        "--contradicts",
        help="A Decision, Ruling, Question or Risk it contradicts.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Record a Finding: a statement, a grade and at least one source."""

    def action(store, context, by):
        specs = [_source_spec(_source_json(s), context) for s in _many(source)]
        specs += [
            _source_spec({"kind": "file", "target": t}, context) for t in _many(file)
        ]
        from expnote.research.methodology_plan import require_finding_source
        from expnote.research.view import open_view

        with contextlib.ExitStack() as stack:
            resolve = None
            if plan is not None or any(s.get("kind") == "plan-material" for s in specs):
                research = stack.enter_context(open_view(context=context))
                if plan is not None:
                    require_finding_source(store, research, plan, specs)
                resolve = ms.view_plan_material(research)
            rec_id = ms.add_finding(
                store,
                statement=statement,
                grade=grade,
                sources=specs,
                by=by,
                supports=_many(supports),
                contradicts=_many(contradicts),
                resolve_plan_material=resolve,
            )
            if plan is not None:
                ms.add_link(store, plan, "produced", rec_id, by=by)
        view = finding_view(store, rec_id, context.entry.id)
        view["supports"] = _linked(store, rec_id, "supports")
        view["contradicts"] = _linked(store, rec_id, "contradicts")
        return {"finding": view}

    _write_cmd("finding add", as_json, project, apply, agent, action)


@finding_app.command("no-consequence")
def finding_no_consequence(
    ident: str = typer.Argument(..., help="A Finding a plan produced (FND-...)."),
    reason: str | None = typer.Option(None, help="Why it does not bear on the method."),
    clear: bool = typer.Option(False, "--clear", help="Remove the mark."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Mark a Finding of no consequence for the method (with a reason), or clear it."""

    def action(store, context, by):
        if clear == (reason is not None):
            raise _usage("give either --reason or --clear")
        if clear:
            ms.clear_no_consequence(store, ident, by=by)
        else:
            ms.mark_no_consequence(store, ident, reason=reason, by=by)
        return {"finding": finding_view(store, ident, context.entry.id)}

    _write_cmd("finding no-consequence", as_json, project, apply, agent, action)


@finding_app.command("retract")
def finding_retract(
    ident: str = typer.Argument(..., help="A recorded Finding (FND-...)."),
    reason: str = typer.Option(..., help="Why it no longer holds."),
    superseded_by: str | None = typer.Option(
        None, "--superseded-by", help="The Finding that replaces it."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Retract a Finding; a replacement Finding supersedes it."""

    def action(store, context, by):
        ms.retract_finding(
            store, ident, reason=reason, by=by, superseded_by=superseded_by
        )
        return {"finding": finding_view(store, ident, context.entry.id)}

    _write_cmd("finding retract", as_json, project, apply, agent, action)


@source_app.command("add")
def source_add(
    ident: str = typer.Argument(..., help="A Finding, Decision, Question or Risk."),
    kind: str | None = typer.Option(
        None,
        help="plan-material, document, markdown, zotero, obsidian, file or uri "
        "(not with --file or --uri).",
    ),
    target: str | None = typer.Option(
        None,
        help="plan or note id (plan-material; <workspace>:<doc id> for an "
        "analysis), DOC id, absolute .md path, Zotero item key, vault-relative "
        "note path, <root-id>:<relpath> (file) or an allowed URI (uri).",
    ),
    file: str | None = typer.Option(
        None,
        "--file",
        help="A file under a registered external root, <root-id>:<relpath> "
        "(the user registers roots with `expnote project mount add`); its "
        "sha256 is snapshotted now.",
    ),
    uri: str | None = typer.Option(
        None,
        "--uri",
        help="A link (https, http, notion, obsidian or zotero); never fetched. "
        "Needs --title.",
    ),
    location: str = typer.Option(
        "", help="File or uri: where in the source (a line, a section)."
    ),
    provider: str = typer.Option("", help="Uri: the service it belongs to."),
    plan_part: str | None = typer.Option(
        None, "--plan-part", help="plan, evidence, result or analysis."
    ),
    version: int | None = typer.Option(None, help="The document version cited."),
    anchor: str = typer.Option(
        "", help="'§<heading number or title>' or '\"<words>\"'."
    ),
    title: str | None = typer.Option(
        None, help="Zotero or uri: the title; file: the title (default: file name)."
    ),
    citation: str = typer.Option("", help="Zotero: the citation text."),
    library: str = typer.Option("", help="Zotero: '' (personal) or group:<id>."),
    vault_root: str | None = typer.Option(
        None, "--vault-root", help="Obsidian: the vault (default: the project's)."
    ),
    note: str = typer.Option("", help="Why this source is cited."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Cite a source; expnote reads the target (never writes it) for its title
    and sha256. A Zotero item's title and citation are given here."""

    def action(store, context, by):
        shorthand = [(k, v) for k, v in (("file", file), ("uri", uri)) if v is not None]
        if shorthand:
            if kind is not None or target is not None or len(shorthand) > 1:
                raise _usage("give --file, --uri, or --kind with --target; not several")
            kind_, target_ = shorthand[0]
        elif kind is None or target is None:
            raise _usage("give --kind and --target, or --file, or --uri")
        else:
            kind_, target_ = kind, target
        options = _source_spec(
            {
                "kind": kind_,
                "target": target_,
                "location": location or None,
                "provider": provider or None,
                "plan_part": plan_part,
                "version_seq": version,
                "anchor": anchor,
                "title": title,
                "citation": citation or None,
                "library": library or None,
                "vault_root": vault_root,
                "note": note,
            },
            context,
        )
        del options["kind"]
        del options["target"]
        with _materials(context, kind_ == "plan-material") as resolve:
            row = ms.add_source(
                store,
                ms.resolve_id(store, ident)["id"],
                by=by,
                kind=kind_,
                target=target_,
                resolve_plan_material=resolve,
                **options,
            )
        return {"source": source_view(row, context.entry.id)}

    _write_cmd("source add", as_json, project, apply, agent, action)


@source_app.command("check")
def source_check(
    ref: int = typer.Argument(..., help="The source reference number."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Compare a source with its target and record ok, changed or missing (a
    file source is read through its registered root; a uri is never fetched,
    so it stays unchecked)."""

    def action(store, context, by):
        needed = _ref(store, ref)["kind"] == "plan-material"
        with _materials(context, needed) as resolve:
            try:
                state = ms.check_source(
                    store, ref, by=by, resolve_plan_material=resolve
                )
            except ResearchError as error:
                if error.code in ("SOURCE_NOT_A_FILE", "SOURCE_UNREADABLE"):
                    return {"_commit_and_raise": error}
                raise
        view = source_view(_ref(store, ref), context.entry.id)
        return {"source": view, "check": state}

    _write_cmd("source check", as_json, project, apply, agent, action)


def _ref(store, ref_id):
    return ms.source_row(store, ref_id)


@source_app.command("refresh")
def source_refresh(
    ref: int = typer.Argument(..., help="The source reference number."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Take a new snapshot of a changed target whose citation still holds."""

    def action(store, context, by):
        needed = _ref(store, ref)["kind"] == "plan-material"
        with _materials(context, needed) as resolve:
            row = ms.refresh_source(store, ref, by=by, resolve_plan_material=resolve)
        return {"source": source_view(row, context.entry.id)}

    _write_cmd("source refresh", as_json, project, apply, agent, action)


@source_app.command("remove")
def source_remove(
    ref: int = typer.Argument(..., help="The source reference number."),
    reason: str = typer.Option(..., help="Why the citation no longer holds."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Remove a source reference (a Finding keeps at least one)."""

    def action(store, context, by):
        ms.remove_source(store, ref, by=by, reason=reason)
        return {"source": source_view(_ref(store, ref), context.entry.id)}

    _write_cmd("source remove", as_json, project, apply, agent, action)


# ---- writes: Risks, links, agreements -----------------------------------------------


@risk_app.command("add")
def risk_add(
    statement: str = typer.Option(..., help="The risk."),
    fallback: str = typer.Option(..., help="What to do if it happens."),
    depends_on: ManyOption = typer.Option(  # noqa: B008
        None, "--depends-on", help="A Decision it hangs on (repeat)."
    ),
    step: StepOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Record a known risk and its fallback."""

    def action(store, context, by):
        rec_id = ms.add_risk(
            store,
            statement=statement,
            fallback=fallback,
            by=by,
            depends_on=_many(depends_on),
        )
        return _with_step_hint(
            store, rec_id, step, by, {"risk": risk_view(store, rec_id)}
        )

    _write_cmd("risk add", as_json, project, apply, agent, action)


@risk_app.command("set")
def risk_set(
    ident: str = typer.Argument(..., help="A Risk (RSK-...)."),
    status: str = typer.Option(..., help="realized, retired or open."),
    note: str = typer.Option("", help="What happened, or why."),
    evidence: str | None = typer.Option(
        None, help="realized: the Finding (or plan) that shows it."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Change a Risk's status; a realized Risk puts the Decisions it hangs on
    under review."""

    def action(store, context, by):
        _check_choice(status, ("realized", "retired", "open"), "--status")
        flagged = []
        if status == "realized":
            if evidence is None:
                raise _usage(
                    "a realized risk cites the Finding or plan that shows it",
                    "pass --evidence FND-...",
                    code="USAGE_MISSING_OPTION",
                )
            flagged = ms.realize_risk(
                store, ident, evidence=evidence, note=note, by=by
            )["flagged"]
        elif status == "retired":
            ms.retire_risk(store, ident, by=by, note=note)
        else:
            ms.reopen_risk(store, ident, by=by, note=note)
        return {"risk": risk_view(store, ident), "flagged": flagged}

    _write_cmd("risk set", as_json, project, apply, agent, action)


@link_app.command("add")
def link_add(
    src: str = typer.Argument(..., help="The source record."),
    rel: str = typer.Argument(
        ...,
        help="supports, contradicts, tests, produced, supersedes, depends-on or "
        "raised-in.",
    ),
    dst: str = typer.Argument(..., help="The target record."),
    note: str = typer.Option("", help="A note on the link."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Add a typed link allowed by the link rules."""

    def action(store, context, by):
        from expnote.research.methodology_plan import add_context_link

        link_id = add_context_link(store, context, src, rel, dst, by=by, note=note)
        return {
            "link": {"link": link_id, "src": src, "rel": rel, "dst": dst, "note": note}
        }

    _write_cmd("link add", as_json, project, apply, agent, action)


@link_app.command("remove")
def link_remove(
    src: str = typer.Argument(..., help="The source record."),
    rel: str = typer.Argument(..., help="The link type."),
    dst: str = typer.Argument(..., help="The target record."),
    reason: str = typer.Option(..., help="Why the link goes."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Mark a link removed (links are never deleted)."""

    def action(store, context, by):
        row = ms.live_link(store, src, rel, dst)
        ms.remove_link(store, src, rel, dst, by=by, reason=reason)
        return {
            "link": {
                "link": row["link_id"],
                "src": src,
                "rel": rel,
                "dst": dst,
                "removed": True,
            }
        }

    _write_cmd("link remove", as_json, project, apply, agent, action)


@agreement_app.command("propose")
def agreement_propose(
    text: str = typer.Option(..., help="The working agreement."),
    note: str = typer.Option("", help="Where it comes from."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Propose a working agreement: listed as the agent's proposal, not in
    force and not in the user's queue until the user agrees."""

    def action(store, context, by):
        row = ms.propose_agreement(store, text=text, by=by, note=note)
        return {"agreement": agreement_view(row)}

    _write_cmd("agreement propose", as_json, project, apply, agent, action)


# ---- the user's acts on agreements, terms and rounds (5.4) --------------------------


@agreement_app.command("add")
def agreement_add(
    text: str = typer.Option(..., help="The agreement, as the user said or saw it."),
    note: str = typer.Option("", help="Where it comes from."),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user's own working agreement: agreed and in force at once."""

    def action(store, context, by):
        row = ms.propose_agreement(store, text=text, by=by, note=note)
        return {"agreement": agreement_view(row)}

    _user_cmd(
        "agreement add",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="adds an agreement in force (yours is agreement propose)",
    )


@agreement_app.command("approve")
def agreement_approve(
    ident: str = typer.Argument(..., help="A proposed agreement (WA-...)."),
    expected_text: str = typer.Option(
        ...,
        "--expected-text",
        help="The agreement's text as the user saw it; another text is a CONFLICT.",
    ),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user agrees to an agreement an agent proposed; it is in force from
    now. A choice shows its text verbatim."""

    def action(store, context, by):
        row = ms.approve_agreement(store, ident, expected_text=expected_text, by=by)
        return {"agreement": agreement_view(row)}

    _user_cmd(
        "agreement approve",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="agrees to a working agreement",
    )


@agreement_app.command("retire")
def agreement_retire(
    ident: str = typer.Argument(..., help="An agreement (WA-...)."),
    reason: str = typer.Option("", help="Why (yours, not the user's words)."),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Retire an agreement on the user's words (an agreed one: act retire; a
    proposed one: act reject); without them, withdraw your own proposal."""

    def action(store, context, by):
        row = ms.retire_agreement(store, ident, by=by, reason=reason)
        return {"agreement": agreement_view(row)}

    _user_cmd(
        "agreement retire",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
    )


def _term_view(row):
    from expnote.research import glossary

    return glossary.view(row)


@glossary_app.command("agree")
def glossary_agree(
    ident: str = typer.Argument(..., help="A proposed project-level term (TERM-...)."),
    expected_version: int = typer.Option(
        ...,
        "--expected-version",
        help="The term's version the user saw (glossary list: version); another "
        "is a CONFLICT.",
    ),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user agrees to a term an agent proposed; it is in force from now. A
    choice shows its definition verbatim."""

    def action(store, context, by):
        row = ms.agree_term(store, ident, expected_version=expected_version, by=by)
        return {"term": _term_view(row)}

    _user_cmd(
        "glossary agree",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="agrees to a glossary term",
    )


@glossary_app.command("retire")
def glossary_retire(
    ident: str = typer.Argument(..., help="A project-level term (TERM-...)."),
    reason: str = typer.Option("", help="Why (yours, not the user's words)."),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Retire a term on the user's words (an agreed one: act retire; a
    proposed one: act reject); without them, withdraw your own proposal."""

    def action(store, context, by):
        row = ms.retire_term(store, ident, by=by, reason=reason)
        return {"term": _term_view(row)}

    _user_cmd(
        "glossary retire",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
    )


def round_close(topic, note, reader, said, project, as_json, apply, agent):
    """`round close`: the user closes the topic's open round. The words are
    stored in `user_words` and the round's `close_words` points at them; the
    open decisions of the round stay open and are reported as carried."""
    from expnote.research import discussions

    def action(store, context, by):
        selected = discussions.infer_topic(store, context, topic, reader=reader)
        row = ms.close_round(store, selected, by=by, note=note or "")
        data = {
            "round": row,
            "openDecisions": discussions.carried_decisions(
                store, selected, row["round_no"]
            ),
        }
        return discussions.with_map_diagnostics(store, context, selected, data)

    def export():
        # The bundle is written after the close commits (11.2); a missing or
        # unwritable directory only adds a warning.
        if not apply:
            return None
        data, warnings = methodology_export.after_round_close(project)
        return {**data, "_warnings": warnings}

    _user_cmd(
        "round close",
        as_json,
        project,
        apply,
        agent,
        said,
        action,
        what="closes a round",
        on_commit=export,
    )


# ---- documents (section 7 of the design) ----------------------------------------


def _doc_input(path, option="--from"):
    """A UTF-8 file named by `option` (`discuss_cli._bytes`: a regular file
    only, or '-' for standard input), as bytes."""
    raw = discuss_cli._bytes(path)
    discuss_cli._utf8(raw, path)
    return raw


@doc_app.command("template")
def doc_template(project: ProjectOption = None, as_json: JsonOption = False):
    """How to write a main document: the outline to start from (fill in its
    `{{...}}`), the notes on each section, and the user's writing rules. The user
    edits the template in Settings → Templates. It is a default: publishing does not
    check a document against it."""
    from expnote.research import newnote, templates, writing_rules
    from expnote.research.cliutil import writing_lines

    def action():
        context = open_project(project)
        text, _ = newnote.render_template_text(
            context.profile,
            "methodology",
            templates.active_text(context, "methodology"),
            {"date": datetime.now().astimezone().date().isoformat()},
        )
        writing, warnings = writing_rules.handout(context, "methodology")
        return CommandResult(
            {"markdown": text, "writing": writing},
            warnings,
            {"project": context.entry.id},
        )

    run_command(
        "discuss doc template",
        as_json,
        action,
        lambda data: "\n".join(
            [*writing_lines(data["writing"]), "", data["markdown"].rstrip("\n")]
        ),
    )


@doc_app.command("new")
def doc_new(
    source: str = typer.Option(
        ..., "--from", help="The text: a UTF-8 Markdown file anywhere (or - for stdin)."
    ),
    kind: str | None = typer.Option(None, "--kind", hidden=True),  # retired
    slug: str = typer.Option(
        ..., "--slug", help="Safe slug: letters, digits, _ and -."
    ),
    title: str = typer.Option(..., "--title", help="The document's title."),
    topic: str | None = typer.Option(None, "--topic", help="Topic (inferred if one)."),
    round_no: int | None = typer.Option(
        None, "--round", help="An existing round of the topic (default: the open one)."
    ),
    note: str = typer.Option("", "--note", help="Change note of the first version."),
    outcomes: ManyOption = typer.Option(  # noqa: B008
        None,
        "--outcome",
        help="With --for-batch on a per-item batch: <addr>=<kind> per annotation.",
    ),
    outcomes_file: str | None = typer.Option(
        None, "--outcomes-file", help="JSON list of per-item outcomes."
    ),
    outcome_notes: ManyOption = typer.Option(  # noqa: B008
        None, "--outcome-note", help="One outcome's note: <addr>=<text>."
    ),
    supplement: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplement",
        help="A supplement: a UTF-8 Markdown file published as "
        "<parent>/S<nn> in the next slot (S01=FILE names the slot). "
        "Repeatable; only declared files are read.",
    ),
    supplements_manifest: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplements-manifest",
        help="A YAML manifest: supplements: [{title, file} | {doc, version}, "
        "slot?]. Files are relative to the manifest. Repeatable.",
    ),
    for_batch: str | None = ForBatchOption,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """A new main document of the topic from --from: the next free number, path
    NN_slug.md. What supports it (a literature reading, a check, a derivation)
    is published with it as a --supplement. Stores the document text in
    annotations.sqlite (doc_texts) and creates no Markdown file for the
    document on disk. The author block is required. With --for-batch it delivers that
    batch's instruction (a new document, or `any`), which closes it."""
    from expnote.research import discussions

    def action(store, context, by):
        raw = _doc_input(source)
        if for_batch is not None:
            batch = ms.open_instruction(store, for_batch, "document")[0]
            selected = _batch_topic(store, batch, topic)
        else:
            selected = discussions.infer_topic(store, context, topic)
        if supplement or supplements_manifest:
            from expnote.research import doc_supplement_publish as dsp

            specs = dsp.collect_specs(supplement, supplements_manifest)
            data = dsp.publish_new_with_supplements(
                store,
                context,
                selected,
                slug=slug,
                title=title,
                raw=raw,
                round_no=round_no,
                note=note,
                specs=specs,
            )
        else:
            data = discussions.doc_new(
                store,
                context,
                selected,
                slug=slug,
                title=title,
                raw=raw,
                round_no=round_no,
                note=note,
            )
        if kind is not None:
            data["_warnings"] = [
                *data.get("_warnings", []),
                {
                    "code": "DOC_KIND_RETIRED",
                    "message": f"--kind {kind} is ignored: a topic holds main "
                    "documents and their supplements; this is a main document",
                },
            ]
        if for_batch is not None:
            data["delivered"] = ms.deliver_batch(
                store,
                for_batch,
                by=by,
                doc=data["document"]["doc_id"],
                version=data["document"]["current_version_seq"],
                note=note,
                outcomes=_outcomes_arg(outcomes, outcomes_file, outcome_notes),
            )
        return data

    _write_cmd("doc new", as_json, project, apply, agent, action)


@doc_app.command("publish")
def doc_publish(
    doc: str = typer.Argument(..., help="The document (DOC-...)."),
    source: str = typer.Option(
        ..., "--from", help="The full new text: a UTF-8 file anywhere (or - for stdin)."
    ),
    note: str = typer.Option("", "--note", help="One line for the change record."),
    force_unread: bool = typer.Option(
        False, "--force-unread", help="Publish although feedback on it is unread."
    ),
    outcomes: ManyOption = typer.Option(  # noqa: B008
        None,
        "--outcome",
        help="With --for-batch on a per-item batch: <addr>=<kind> per annotation.",
    ),
    outcomes_file: str | None = typer.Option(
        None, "--outcomes-file", help="JSON list of per-item outcomes."
    ),
    outcome_notes: ManyOption = typer.Option(  # noqa: B008
        None, "--outcome-note", help="One outcome's note: <addr>=<text>."
    ),
    supplement: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplement",
        help="A supplement file: S01=FILE revises that owned slot, a "
        "plain FILE appends a new slot. Repeatable. Without supplements the "
        "previous version's supplements and pinned versions are inherited.",
    ),
    supplements_manifest: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplements-manifest",
        help="A YAML manifest: supplements: [{title, file} | {doc, version}, "
        "slot?]. slot:S01 with a file revises the owned slot; with "
        "doc:/version: it switches the pin. Repeatable.",
    ),
    for_batch: str | None = ForBatchOption,
    amend: bool = discuss_cli.amend_option(),
    new_version: bool = discuss_cli.new_version_option(),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """A new version of a document from --from (--new-version), or a fix of
    its current version (--amend: the version number and its annotations
    stay; prefer it for small fixes and corrections). One of the two is
    required. Stores the document text in
    annotations.sqlite (doc_texts) and creates no Markdown file for the
    document on disk. With --for-batch it delivers that batch's instruction (a new
    version of the batch's document, or `any`), which closes it; the batch's
    own annotations do not count as unread feedback."""
    from expnote.research import discussions

    def action(store, context, by):
        mode = discuss_cli.version_mode(amend, new_version)
        discussions.refuse_overview_publish(
            store.get("discussion_docs", doc)
        )
        if mode == "amend" and (supplement or supplements_manifest):
            raise _usage(
                "--amend fixes the current version, whose supplements stay; "
                "--supplement and --supplements-manifest revise them in a new "
                "version",
                "publish the supplements with --new-version, or amend without them",
            )
        exempt = ()
        if for_batch is not None:
            ms.open_instruction(store, for_batch, "version")
            exempt = [a["id"] for a in ms.batch_annotations(store, for_batch)]
        from expnote.research import doc_supplement_publish as dsp

        if supplement or supplements_manifest:
            data = dsp.publish_version_with_supplements(
                store,
                context,
                doc,
                _doc_input(source),
                note=note,
                force_unread=force_unread,
                unread_exempt=exempt,
                specs=dsp.collect_specs(supplement, supplements_manifest),
                mode=mode,
            )
        else:
            data = discussions.doc_publish(
                store,
                context,
                doc,
                _doc_input(source),
                note=note,
                force_unread=force_unread,
                unread_exempt=exempt,
                mode=mode,
                command="expnote methodology doc publish {doc} --from <file>",
            )
            from expnote.research import doc_supplements

            data["supplements"] = doc_supplements.list_for(
                store, doc, data["document"]["current_version_seq"]
            )
        if for_batch is not None:
            data["delivered"] = ms.deliver_batch(
                store,
                for_batch,
                by=by,
                doc=data["document"]["doc_id"],
                version=data["document"]["current_version_seq"],
                note=note,
                outcomes=_outcomes_arg(outcomes, outcomes_file, outcome_notes),
            )
        return data

    _write_cmd("doc publish", as_json, project, apply, agent, action)


def _overview_document(store, context, ref):
    """`(doc, view)` for the Overview document `ref` names (DOC id, note_uid,
    stem or path), resolved as `doc show` does. Refuses a discussion document;
    the caller closes the view."""
    row, candidates = _overview_candidates(store, ref)
    if row is not None and row.get("doc_kind") not in discuss_cli.OVERVIEW_DOC_KINDS:
        raise ResearchError(
            "USAGE_BAD_VALUE",
            f"{ref!r} is a {row.get('doc_kind')} document, not an Overview document",
            exit_code=2,
            remediation="revise a discussion document with `expnote methodology "
            "doc publish`",
        )
    for doc_kind, ident in candidates:
        got = _model_document(context, doc_kind, ident, store=store)
        if got:
            return got
    aa.resolve_doc_ref(store, ref)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
    raise ResearchError("ADDRESS_NOT_FOUND", f"no document: {ref}", exit_code=3)


@doc_app.command("edit")
def doc_edit(
    doc: str = typer.Argument(
        ...,
        help="The Overview document: a DOC- id, note_uid, stem or path.",
    ),
    source: str = typer.Option(
        ...,
        "--from",
        help="The new body text, frontmatter excluded: a UTF-8 Markdown file "
        "anywhere (or - for stdin).",
    ),
    expected_sha256: str = typer.Option(
        ...,
        "--expected-sha256",
        help="The document's current sha256 from `methodology doc show REF "
        "--json` (field `sha256`); a stale value is CONFLICT (exit 5).",
    ),
    note: str = typer.Option("", "--note", help="One line for the change record."),
    amend: bool = discuss_cli.amend_option(),
    new_version: bool = discuss_cli.new_version_option(),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Replace the body of a SQLite-carried Overview document (plan,
    exec-plan, result or analysis), keeping its frontmatter byte for byte:
    --amend fixes the current version in place (its number and annotations
    stay; prefer it for small fixes), --new-version writes the next version
    with source `edit`; a document with a recorded version needs one of them.
    The body is given without frontmatter (the same as the Web editor);
    `--expected-sha256` is the `sha256` from `doc show REF --json`. The edit
    switches and per-document locks apply:
    plan and result are editable only while draft, evidence editing is off by
    default, and a file-carried document is locked. Reserved names stay
    refused. Requires --agent; without --apply it is a dry run (exit 4,
    applied false)."""
    def run():
        by = _agent(agent)
        mode = discuss_cli.version_mode(amend, new_version)
        if not (expected_sha256 or "").strip():
            raise _usage(
                "--expected-sha256 is empty",
                "pass the document's sha256 from `methodology doc show REF --json`",
            )

        def refuse(doc_id):
            base = (
                f"expnote methodology doc edit {doc} --from {source} "
                f"--expected-sha256 {expected_sha256}"
            )
            return version_choice_required(
                doc_id,
                amend_command=f"{base} --amend --apply",
                new_command=f"{base} --new-version --apply",
            )

        def change(store, context):
            raw = _doc_input(source)
            text = discuss_cli._utf8(raw, source)
            model, view = _overview_document(store, context, doc)
            try:
                kind = model.kind
                edit = model.edit_body(
                    store,
                    body=text,
                    expected_sha256=expected_sha256,
                    actor=by,
                    change_note=note,
                    folder=getattr(raw, "folder", None),
                    mode=mode,
                    choice_required=refuse,
                )
            finally:
                view.close()
            return {
                **{
                    k: edit[k]
                    for k in (
                        "attachments", "nameCollisions", "_warnings",
                        "annotationsFollow",
                    )
                    if k in edit
                },
                "kind": kind,
                "docId": edit["docId"],
                "versionSeq": edit["versionSeq"],
                "version": version_fact(edit["versionSeq"], edit.get("amendRev")),
                "amended": bool(edit.get("amended")),
                "sha256": edit["sha256"],
                "beforeSha256": edit["beforeSha256"],
                "applied": True,
            }

        if not apply:
            return _preview(project, change)
        result = discuss_cli._write(
            project,
            True,
            change,
            actor=by,
            audit="doc edit",
            projections=False,
        )
        edit = result.data
        if edit.get("docId"):
            from expnote.research.writeback import WriteContext, _append_audit

            try:
                context = open_project(project)
                _append_audit(
                    WriteContext.for_project(context, actor=by),
                    {
                        "command": "doc edit",
                        "op": "doc.amend" if edit.get("amended") else "doc.edit",
                        "kind": edit.get("kind"),
                        "docId": edit["docId"],
                        "versionSeq": edit["versionSeq"],
                        "amendRev": edit["version"]["amendRev"],
                        "beforeSha256": edit["beforeSha256"],
                        "afterSha256": edit["sha256"],
                    },
                )
            except OSError as error:
                result.warnings.append(
                    {
                        "code": "AUDIT_WRITE_FAILED",
                        "message": "the edit was saved, but its audit line was "
                        f"not written: {error}",
                    }
                )
        return result

    run_command("discuss doc edit", as_json, run)


@doc_app.command("supplement-add")
def doc_supplement_add(
    doc: str = typer.Argument(..., help="The parent document (DOC-...)."),
    version: int | None = typer.Option(
        None,
        "--version",
        help="The parent version to append to (required; may be an old "
        "version). Existing bindings are never overwritten.",
    ),
    supplement: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplement",
        help="A supplement file, published as <parent>/S<nn> in the "
        "next slot. Repeatable.",
    ),
    supplements_manifest: ManyOption = typer.Option(  # noqa: B008
        None,
        "--supplements-manifest",
        help="A YAML manifest: supplements: [{title, file} | {doc, version}, "
        "slot?]. Files are relative to the manifest. Repeatable.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Append supplements to one named version of an existing document
    (an old version included), without overwriting its existing bindings.
    A declared file becomes a report named after its slot, `<parent>/S<nn>`
    (stored as `<parent>-S<nn>`), and takes no DOC number; a declared DOC is
    pinned at its declared version and keeps its number (`doc
    supplement-move` makes it a real supplement). `--version` is required and
    at least one supplement must be declared; nothing is scanned for
    implicitly."""
    from expnote.research import doc_supplement_publish as dsp

    def action(store, context, by):
        if version is None:
            raise _usage(
                "doc supplement-add needs --version N",
                "name the version of the document to append the "
                "supplement to",
            )
        if not supplement and not supplements_manifest:
            raise _usage(
                "doc supplement-add needs --supplement or "
                "--supplements-manifest",
                "declare the supplement to append explicitly",
            )
        return dsp.add_supplements(
            store,
            context,
            doc,
            parent_version=version,
            specs=dsp.collect_specs(supplement, supplements_manifest),
        )

    _write_cmd("doc supplement-add", as_json, project, apply, agent, action)


@doc_app.command("supplement-move")
def doc_supplement_move(
    doc: str = typer.Argument(..., help="The published report to move (DOC-...)."),
    parent: str = typer.Option(
        ...,
        "--parent",
        help="The document of the same topic it becomes a supplement of (DOC-...).",
    ),
    release_number: bool = typer.Option(
        False,
        "--release-number",
        help="Give the DOC number back, so the next report takes it (only the last "
        "number given out). The old id then leads to that report. Default: the "
        "number is never used again and keeps leading to the moved document.",
    ),
    expected_plan_hash: str | None = typer.Option(
        None,
        "--expected-plan-hash",
        help="data.planHash from the dry run; required with --apply, refused "
        "(exit 5) on mismatch.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Make a published report a supplement of another document of its topic.

    The report is bound to the next slot of the parent's current version (one that
    the parent already cites keeps its slot) and its id changes from `DOC-nnnn`
    to `<parent>/S<nn>` (stored as `<parent>-S<nn>`), as if it had been published
    with `--supplement`. Its versions, annotations and attachments stay, every
    stored reference follows, and the old id keeps leading to it. Text that names
    the old id is listed, not changed.

    The dry run (exit 4) prints the new id, the rows that change, the old ids
    that still work, the counter, the mentions and a planHash. --apply needs
    that hash; it changes the store in one transaction, writes a backup beside
    it first and prints how to put that back. Refused for a document that
    already belongs to another as a supplement or has supplements, or that is
    not a document of the parent's topic."""
    from expnote.research.doc_supplement_move import render, run_move

    run_command(
        "discuss doc supplement-move",
        as_json,
        lambda: run_move(
            project,
            doc,
            parent,
            actor=_agent(agent),
            release_number=release_number,
            apply=apply,
            expected_plan_hash=expected_plan_hash,
        ),
        render,
    )


def _model_document(context, kind, ident, *, store=None):
    """`(doc, view)` for `document_model.load_document`, or None when
    the document does not resolve under `kind`. The caller closes the
    view. `store` lets a DOC-id ref resolve a registered document."""
    from expnote.research import document_model
    from expnote.research.view import open_view

    view = open_view(context=context)
    try:
        doc = document_model.load_document(view, kind, ident, store=store)
    except ResearchError as error:
        view.close()
        if error.code in ("ADDRESS_NOT_FOUND", "NOT_FOUND"):
            return None
        raise
    except BaseException:
        view.close()
        raise
    return doc, view


def _unregistered_overview_body(context, ref, *, store=None):
    """`{kind, body, file_key}` for an Overview ref with no recorded
    version, resolved through document_model's body selector, or None."""
    for kind in discuss_cli.OVERVIEW_DOC_KINDS:
        got = _model_document(context, kind, ref, store=store)
        if got:
            doc, view = got
            try:
                body = doc.body()
            finally:
                view.close()
            return {
                "kind": kind,
                "body": body,
                "file_key": doc.source_locator(),
            }
    return None


def _numbered_show(doc_id, file_key, version_seq, sha256, text, lines):
    start, end = 1, len(text.splitlines())
    if lines is not None:
        try:
            start, end = map(int, lines.split(":"))
            if start < 1 or end < start:
                raise ValueError
        except ValueError:
            raise ResearchError(
                "USAGE_BAD_OPTION", "lines must be a:b with 1 <= a <= b",
                exit_code=2,
            ) from None
    return {
        "doc_id": doc_id,
        "file_key": file_key,
        "versionSeq": version_seq,
        "sha256": sha256,
        "text": "\n".join(
            f"{n}: {line}"
            for n, line in enumerate(text.splitlines(), 1)
            if start <= n <= end
        ),
    }


def _overview_candidates(store, ref):
    """`(row, [(kind, ident), ...])`: document_model attempts for an
    Overview ref -- the registered row's idents when registered, else
    every Overview kind under the raw ref."""
    row = store.doc_for_ref(ref)
    if row is not None:
        if row.get("doc_kind") not in discuss_cli.OVERVIEW_DOC_KINDS:
            return row, []
        idents = [
            x
            for x in dict.fromkeys(
                [row.get("note_uid"), row["doc_id"], row.get("file_key"),
                 row.get("slug")]
            )
            if x
        ]
        return row, [(row["doc_kind"], ident) for ident in idents]
    return None, [(k, ref) for k in discuss_cli.OVERVIEW_DOC_KINDS]


def _record_overview(store, context, ref, *, mode=None, actor=None):
    """Register (when needed) and record the current body version of the
    document `ref` names (DOC id, note_uid or path), through
    document_model. Returns {docId, kind, versionSeq, version, sha256,
    created} in that order. A body that is not the current text of a document
    with a recorded version needs `mode` (`amend` or `new-version`). Caller
    holds the write transaction."""

    def done(doc_id, kind, ver):
        out = {
            "docId": doc_id,
            "kind": kind,
            "versionSeq": ver["versionSeq"],
            "version": version_fact(ver["versionSeq"], ver.get("amendRev")),
            "sha256": ver["sha256"],
            "created": ver["created"],
        }
        if ver.get("amended"):
            out["amended"] = True
        if "annotationsFollow" in ver:
            out["annotationsFollow"] = ver["annotationsFollow"]
        return out

    def refuse(doc_id):
        return version_choice_required(
            doc_id,
            amend_command=f"expnote methodology doc record {ref} --amend --apply",
            new_command=f"expnote methodology doc record {ref} --new-version --apply",
        )

    row = store.doc_for_ref(ref)
    if row is not None and row.get("doc_kind") not in discuss_cli.OVERVIEW_DOC_KINDS:
        got = _model_document(context, "methodology", row["doc_id"], store=store)
        if got:
            doc, view = got
            try:
                result = doc.record_version(
                    store, expected_sha256=doc.body_sha256()
                )
            finally:
                view.close()
            return done(result["docId"], row["doc_kind"], result)
        raise ResearchError(
            "ADDRESS_NOT_FOUND", "version not found", exit_code=3
        )
    _row, candidates = _overview_candidates(store, ref)
    for doc_kind, ident in candidates:
        got = _model_document(context, doc_kind, ident, store=store)
        if got:
            doc, view = got
            try:
                result = doc.record_version(
                    store,
                    expected_sha256=doc.body_sha256(),
                    mode=mode,
                    choice_required=refuse,
                    actor=actor,
                )
            finally:
                view.close()
            real = store.get("discussion_docs", result["docId"])
            return done(result["docId"], real["doc_kind"], result)
    aa.resolve_doc_ref(store, ref)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
    raise ResearchError("ADDRESS_NOT_FOUND", f"no document: {ref}", exit_code=3)


def _create_overview_annotation(store, context, ref, *, body, anchor,
                                expected_sha256, kind, author_type,
                                author_id, author_model, intent=None):  # fmt: skip
    """Publish one annotation on the current body of `ref`
    (publish-on-save): an Overview document through document_model, and, for
    an agent only, a methodology document. A stale `expected_sha256` is a
    CONFLICT."""
    row, candidates = _overview_candidates(store, ref)
    if row is not None and row.get("doc_kind") not in discuss_cli.OVERVIEW_DOC_KINDS:
        if author_type != "agent":
            raise ResearchError(
                "CONFLICT",
                "`doc annotate` publishes a user annotation only on Overview "
                "documents; annotate a methodology document in its discussion",
                exit_code=5,
                remediation="an agent opens a thread there with --as agent",
            )
        return _create_methodology_annotation(
            store, context, row, body=body, anchor=anchor,
            expected_sha256=expected_sha256, kind=kind, author_id=author_id,
            author_model=author_model, intent=intent,
        )
    for doc_kind, ident in candidates:
        got = _model_document(context, doc_kind, ident, store=store)
        if got:
            doc, view = got
            try:
                ann = doc.create_annotation(
                    store, body=body, anchor=dict(anchor),
                    expected_sha256=expected_sha256, kind=kind,
                    author_type=author_type, author_id=author_id,
                    author_model=author_model,
                    origin="agent" if author_type == "agent" else "ui",
                    intent=intent,
                )
            finally:
                view.close()
            return dict(ann)
    aa.resolve_doc_ref(store, ref)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
    raise ResearchError("ADDRESS_NOT_FOUND", f"no document: {ref}", exit_code=3)


def _create_methodology_annotation(store, context, row, *, body, anchor,
                                   expected_sha256, kind, author_id,
                                   author_model, intent=None):  # fmt: skip
    """An agent's thread on the current version of a methodology document:
    published at once and awaiting the user (never a "not sent" user item)."""
    from expnote.research import discussions
    from expnote.research.document_model import check_anchor

    doc = store._doc(row["doc_id"], expected_sha256)
    anchor = check_anchor(dict(anchor))
    anchor["source"] = discussions.source_locate(
        discussions.doc_text(store, expected_sha256, context.entry.id),
        {
            **anchor,
            "path": doc["file_key"],
            "versionSeq": doc["current_version_seq"],
            "sha256": expected_sha256,
        },
    )
    return store.add_annotation(
        doc["doc_id"],
        expected_version=expected_sha256,
        body=body,
        anchor=anchor,
        kind=kind,
        author_type="agent",
        author_id=author_id,
        author_model=author_model,
        intent=intent,
    )


def _annotation_span(item):
    """`lines 10-12` for an annotation or ask payload, `unplaced` when the
    anchor was never resolved."""
    lines_at = item.get("lines")
    if not lines_at:
        source = (item.get("anchor") or {}).get("source") or {}
        start = source.get("lineStart")
        lines_at = None if start is None else [start, source.get("lineEnd", start)]
    if not lines_at:
        return "unplaced"
    return f"lines {lines_at[0]}-{lines_at[1]}"


def _annotations_text(data):
    """Render the `--annotations` payload as readable text: the numbered
    document, then each annotation with its resolved line bounds, then the
    user's asks on the version (the JSON lists them under `asks`)."""
    if "annotations" not in data:
        return data.get("text", "")
    lines = [data.get("text", "")]
    lines.append("")
    lines.append(
        f"Annotations: {len(data['annotations'])} on version "
        f"{data.get('versionSeq')}; asks: {len(data.get('asks') or [])}; "
        f"carried open: {len(data['carriedOpen'])}; "
        f"pending drafts: {len(data['pendingDrafts'])}; "
        f"batches: {len(data['batches'])}; records: {len(data['records'])}"
    )
    for item in data["annotations"]:
        source = item.get("anchor", {}).get("source", {})
        lines.append(
            f"- {item.get('address') or item.get('id')} [{item.get('status')}] "
            f"lines {source.get('lineStart')}-{source.get('lineEnd')}: "
            f"{item.get('body', '')}"
        )
    asks = data.get("asks") or []
    if asks:
        lines.append("")
        lines.append(f"Asks: {len(asks)}")
        for item in asks:
            where = item.get("section")
            lines.append(
                f"- {item.get('addr') or item.get('id')} "
                f"[{item.get('status')}] {_annotation_span(item)}"
                + (f" in {where}" if where else "")
                + f": {_one_line(str(item.get('body') or ''))}"
            )
            if item.get("quote"):
                lines.append(f"  quote: {_one_line(str(item['quote']))}")
            lines.append(f"  replies: {len(item.get('replies') or [])}")
    supplements = data.get("supplements") or []
    if supplements:
        lines.append("")
        lines.append(f"Supplements: {len(supplements)} (read one with "
                     "`doc show <address>`; bodies are not flattened here)")
        for item in supplements:
            lines.append(
                f"- {item.get('address')} ({item.get('docId')} "
                f"v{item.get('versionSeq')}, "
                f"{'owned' if item.get('owned') else 'linked'}): "
                f"{item.get('title') or ''}"
            )
    parents = data.get("supplementParents") or []
    if parents:
        lines.append("")
        lines.append(f"Supplement parents: {len(parents)}")
        for item in parents:
            lines.append(
                f"- {item.get('address')} ({item.get('docId')} "
                f"v{item.get('versionSeq')}): {item.get('title') or ''}"
            )
    return "\n".join(lines)


def _supplement_meta(store, doc_id, version_seq):
    """`{supplements, supplementParents}` for `doc show --annotations`:
    metadata only (slot, address, pinned DOC/version, title, owned) --
    a supplement's body is read on demand through its own address. An
    unavailable bindings API reads as no bindings (legacy documents)."""
    from expnote.research import doc_supplements

    if version_seq is None:
        return {"supplements": [], "supplementParents": []}
    return {
        "supplements": doc_supplements.list_for(store, doc_id, version_seq),
        "supplementParents": doc_supplements.parents_for(store, doc_id, version_seq),
    }


@doc_app.command("show")
def doc_show(
    doc: str = typer.Argument(
        ...,
        help="The document: a DOC- id, a note_uid, or a path.",
    ),
    version: int | None = typer.Option(None, help="Version number (default: current)."),
    lines: str | None = typer.Option(None, help="Inclusive line slice a:b."),
    annotations: bool = typer.Option(
        False,
        "--annotations",
        help="Rich one-command payload: raw markdown, parsed anchors with "
        "resolved line bounds, replies, carried-open, pending-draft "
        "metadata (no draft bodies), batches and records. Without it the "
        "plain numbered-text output is unchanged.",
    ),
    all_versions: bool = typer.Option(
        False,
        "--all-versions",
        help="With --annotations: published annotations of every version "
        "(including settled ones), not only the shown version.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """A version of a document with 1-based line numbers (the same as
    `show DOC`). With --annotations: the document, its published
    annotations with parsed anchors and replies, carried-open items,
    batches and citing records in one payload (each annotation gains
    `address`, `label`, `scope`, `localNo`, `legacyId`, in that order).
    An Overview document (plan, evidence, result, analysis) may be named
    by its DOC id, note_uid or path, registered or not; `doc show
    <ref> --annotations` is the agent read path for its annotations."""
    from expnote.research import discussions

    def action(s, c):
        if all_versions and not annotations:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "--all-versions needs --annotations",
                exit_code=2,
                remediation="pass --annotations --all-versions, or drop "
                "--all-versions",
            )
        if doc_ids.is_slot_address(doc):
            # A supplement alias (`DOC-0047/S01`): --version, when given,
            # is the parent version pinning the slot; the payload is the
            # pinned child's, at its pinned version.
            from expnote.research import doc_supplements

            child_id, child_version = doc_supplements.resolve(
                s, doc, parent_version=version
            )
            if annotations:
                payload = discuss_cli._doc_annotations_payload(
                    s, c, child_id, version=child_version, lines=lines,
                    all_versions=all_versions,
                )
                payload.update(
                    _supplement_meta(
                        s, child_id, payload.get("versionSeq") or child_version
                    )
                )
                return payload
            return discussions.show_document(
                s, c, child_id, version=child_version, lines=lines
            )
        row = s.doc_for_ref(doc)
        if row is not None:
            canonical = row["doc_id"]
            if annotations:
                payload = discuss_cli._doc_annotations_payload(
                    s, c, canonical, version=version, lines=lines,
                    all_versions=all_versions,
                )
                payload.update(
                    _supplement_meta(s, canonical, payload.get("versionSeq"))
                )
                return payload
            if row.get("current_version_seq"):
                return discussions.show_document(
                    s, c, canonical, version=version, lines=lines
                )
            info = _unregistered_overview_body(
                c, row.get("note_uid") or row.get("file_key") or doc, store=s
            )
            if info is None:
                aa.resolve_doc_ref(s, doc)  # raises the coded error
            sha = hashlib.sha256(info["body"].encode()).hexdigest()
            return _numbered_show(
                canonical, row.get("file_key"), None, sha, info["body"], lines
            )
        info = _unregistered_overview_body(c, doc, store=s)
        if info is None:
            aa.resolve_doc_ref(s, doc)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
        sha = hashlib.sha256(info["body"].encode()).hexdigest()
        plain = _numbered_show(
            None, info["file_key"], None, sha, info["body"], lines
        )
        if annotations:
            if version is not None:
                raise ResearchError(
                    "ADDRESS_NOT_FOUND", "version not found", exit_code=3
                )
            return {
                **plain,
                "markdown": info["body"],
                "topicId": None,
                "versions": [],
                "annotations": [],
                "carriedOpen": [],
                "asks": [],
                "pendingDrafts": [],
                "batches": [],
                "records": [],
                "supplements": [],
                "supplementParents": [],
            }
        return plain

    _read_cmd(
        "doc show", as_json, project, action,
        render=_annotations_text if annotations else None,
    )


@doc_app.command("versions")
def doc_versions(
    doc: str = typer.Argument(
        ...,
        help="The document: a DOC- id, a note_uid or a path.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """List a document's immutable versions and provenance (alias of
    `methodology versions DOC`). An Overview document that is not
    registered yet has no versions (`doc record` records the first)."""
    from expnote.research import discussions

    def action(s, c):
        row = s.doc_for_ref(doc)
        if row is not None:
            return {"items": discussions.versions(s, row["doc_id"])}
        if _unregistered_overview_body(c, doc, store=s) is not None:
            return {"items": []}
        aa.resolve_doc_ref(s, doc)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
        return {"items": []}

    _read_cmd("doc versions", as_json, project, action)


@doc_app.command("diff")
def doc_diff(
    doc: str = typer.Argument(
        ...,
        help="The document: a DOC- id, a note_uid or a path.",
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
    """Unified diff of two versions of a document (alias of
    `methodology diff DOC`)."""
    from expnote.research import discussions

    def action(s, c):
        row = s.doc_for_ref(doc)
        if row is not None:
            return discussions.diff(
                c.entry.id, s, row["doc_id"], from_version, to_version
            )
        if _unregistered_overview_body(c, doc, store=s) is not None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", "version not found", exit_code=3
            )
        aa.resolve_doc_ref(s, doc)  # raises ADDRESS_NOT_FOUND / AMBIGUOUS
        raise ResearchError(
            "ADDRESS_NOT_FOUND", "version not found", exit_code=3
        )

    _read_cmd("doc diff", as_json, project, action)


@doc_app.command("record")
def doc_record(
    doc: str = typer.Argument(
        ...,
        help="Overview document: a DOC- id, a note_uid or a path.",
    ),
    amend: bool = discuss_cli.amend_option(),
    new_version: bool = discuss_cli.new_version_option(),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Write; default is a dry run (exit 4).",
    ),
):
    """Register an Overview document (plan, evidence, result, analysis)
    and record its current body as a version. A body that is already
    recorded returns its version (`created: false`); nothing is recorded
    twice. A changed body of a document that has a recorded version needs
    --amend (record it as a fix of the current version: its number and
    annotations stay) or --new-version. Allowed on an adopted project:
    Overview versions stay apart from the methodology records."""
    def act(s, c):
        mode = discuss_cli.version_mode(amend, new_version)
        return _record_overview(s, c, doc, mode=mode, actor=s.actor)

    run_command(
        "discuss doc record", as_json,
        lambda: discuss_cli._write(
            project, apply, act, audit="discuss doc record", projections=False
        ),
    )


@doc_app.command("annotate")
def doc_annotate(
    doc: str = typer.Argument(
        ...,
        help="Overview or (with --as agent) methodology document: a DOC- id, "
        "a note_uid or a path.",
    ),
    body_file: str = typer.Option(
        ...,
        "--body-file",
        help="UTF-8 annotation body file, or - for stdin; text is "
        "preserved verbatim.",
    ),
    anchor_json: str = typer.Option(
        ...,
        "--anchor-json",
        help="Anchor as JSON object: exact, sectionPath, targetKind."
    ),
    expected_sha: str = typer.Option(
        ...,
        "--expected-sha",
        help="SHA-256 of the body as read (the `sha256` of `doc show "
        "--annotations --json`); a stale value is a CONFLICT (exit 5).",
    ),
    kind: str = typer.Option(
        "comment",
        "--kind",
        help="Annotation kind: comment or agent_question.",
    ),
    as_: str = typer.Option(
        "user", "--as", help="Author: user or agent."
    ),
    model: str | None = typer.Option(
        None, "--model", help="Author model name (with --as agent)."
    ),
    intent: str | None = typer.Option(
        None,
        "--intent",
        help="What it is for: question (answer it), revision (revise the "
        "document, then reply), research (look into it, then reply with the "
        "findings) or comment (feedback).",
    ),
    product: ProductOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Write; default is a dry run (exit 4).",
    ),
):
    """Publish one annotation on a document's current body; with --as agent it
    opens a thread that waits for the user, on a methodology document too
    (publish-on-save: no draft, no batch). The annotation gets the next
    doc-scoped local number (`DOC-0042/ANN-1`). Allowed on an adopted
    project: it stays apart from the methodology records."""

    def run():
        if kind not in ("comment", "agent_question"):
            raise _usage("--kind is comment or agent_question")
        if as_ not in ("user", "agent"):
            raise _usage("--as is user or agent")
        try:
            anchor = json.loads(anchor_json)
        except ValueError as error:
            raise _usage(f"--anchor-json is JSON: {error}") from None
        if not isinstance(anchor, dict):
            raise _usage("--anchor-json is a JSON object")
        body = discuss_cli._utf8(
            discuss_cli._bytes(body_file), body_file
        )
        author_type = as_
        author_id = "agent" if as_ == "agent" else "user"
        author_model = model if as_ == "agent" else None
        if product is not None and as_ != "agent":
            raise _usage("--product goes with --as agent")

        def act(s, c):
            ann = _create_overview_annotation(
                s, c, doc, body=body, anchor=anchor,
                expected_sha256=expected_sha, kind=kind,
                author_type=author_type, author_id=author_id,
                author_model=author_model, intent=intent,
            )
            data = {
                "annotation": agent_products.with_author(ann),
                "_warnings": agent_products.self_mention_warnings(
                    body, agent_products.current()
                ),
            }
            if ann.get("doc_id"):
                discuss_cli._with_address_fields(
                    s, data["annotation"], aa.scope_for_doc(ann["doc_id"])
                )
            return data

        with agent_products.acting(
            agent_products.resolve(product) if as_ == "agent" else None
        ):
            return discuss_cli._write(
                project, apply, act, audit="discuss doc annotate",
                projections=False,
            )

    run_command("discuss doc annotate", as_json, run)


@doc_app.command("export")
def doc_export(
    doc: str = typer.Argument(..., help="The document (DOC-...)."),
    version: int | None = typer.Option(None, help="Version number (default: current)."),
    dest: str | None = typer.Option(
        None,
        "--dest",
        help="A file, or a directory for the document's file name (default: the "
        "document's own path in the topic folder).",
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite a file changed outside expnote."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False, "--apply", help="Write; default is a dry run (exit 4)."
    ),
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help="The acting agent (<model> or agent:<model>), named in the audit "
            "line; optional.",
        ),
    ] = None,
):
    """Write a version of a document to a file. At the document's own path a
    file changed since expnote last wrote it is EXPORT_DIVERGED (exit 5)
    unless --force; elsewhere, any different file there is. With --dest,
    expnote's own state directory (store, backups, revision files) is always
    refused, and another document's file is refused unless --force."""
    from expnote.research import annotation_export, discussions

    def run():
        actor = _audit_agent(agent)
        context = open_project(project)
        discussions.prepare_store(context, actor=actor)
        if not apply:
            with AnnotationStore.open_for_preview(context.entry.id) as store:
                plan = discussions.plan_doc_export(
                    migrated_copy(store),
                    context,
                    doc,
                    version=version,
                    dest=dest,
                    force=force,
                )
            return CommandResult(
                discussions.export_view(plan, False),
                warnings=discuss_cli._notices(),
                exit_code=4 if plan["before"] != plan["raw"] else 0,
            )
        plan = discussions.apply_doc_export(
            context, doc, version=version, dest=dest, force=force, actor=actor
        )
        warnings = discuss_cli._notices()
        if plan["tracked"]:
            from expnote.research.writeback import WriteContext

            with AnnotationStore.open(context.entry.id) as store:
                try:
                    annotation_export.sync_export(
                        store,
                        WriteContext.for_project(context, actor),
                        discussions.annotations_export_path(context),
                        command=discuss_cli.invoked("discuss doc export"),
                    )
                except (ResearchError, OSError) as error:
                    warnings.append(
                        {
                            "code": "EXPORT_FAILED",
                            "message": f"SQLite committed; export needs repair: "
                            f"{error}",
                        }
                    )
        return CommandResult(discussions.export_view(plan, True), warnings=warnings)

    run_command("discuss doc export", as_json, run)


@doc_app.command("import-comments")
def doc_import_comments(
    doc: str = typer.Argument(..., help="The document (DOC-...)."),
    source: str = typer.Option(
        ...,
        "--from",
        help="A copy of the document with the user's `by user:` comments added.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user's `by user:` comments in --from as feedback items on the
    document's current version (attribution marked); other changes in the
    file are ignored. Run it when the user asks."""
    from expnote.research import discussions

    def action(store, context, by):
        return discussions.import_comments(
            store, context, doc, _doc_input(source), Path(source).name
        )

    _write_cmd("doc import-comments", as_json, project, apply, agent, action)


@doc_app.command("write-revisions")
def doc_write_revisions(
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: bool = typer.Option(
        False, "--apply", help="Write; default is a dry run (exit 4)."
    ),
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help="The acting agent (<model> or agent:<model>), named in the audit "
            "line; optional.",
        ),
    ] = None,
):
    """Write revisions/<sha256>.md for every stored document text that has no
    such file, so that code reading only revisions/ reads every version.
    Files there are never replaced."""
    from expnote.research import discussions

    def run():
        actor = _audit_agent(agent)
        context = open_project(project)
        discussions.prepare_store(context, actor=actor)
        with AnnotationStore.open_for_preview(context.entry.id) as store:
            missing, present, unusable = discussions.plan_write_revisions(
                store, context.entry.id
            )
        warnings = discuss_cli._notices()
        if unusable:
            warnings.append(
                {
                    "code": "REVISION_UNUSABLE",
                    "message": f"{len(unusable)} revision file(s) or stored text(s) "
                    "do not match their sha256; nothing is written for them",
                }
            )
        data = {
            "missing": [sha for sha, _ in missing],
            "present": present,
            "unusable": unusable,
        }
        if not apply:
            return CommandResult(
                {**data, "written": [], "applied": False},
                warnings=warnings,
                exit_code=4 if missing else 0,
            )
        written = discussions.write_revisions(context, missing, actor)
        return CommandResult(
            {**data, "written": written, "applied": True}, warnings=warnings
        )

    run_command("discuss doc write-revisions", as_json, run)


# ---- annotation batches (sections 3.13 and 4.6 of the design) ------------------------

batch_app = typer.Typer(
    help="Batches of the user's annotations: instruct (on the user's words), "
    "deliver (records for a free instruction)."
)
batch_actions_app = typer.Typer(
    help="The options of the page's publish dialog: list; set (on the user's words)."
)
discuss_app.add_typer(batch_app, name="batch")
discuss_app.add_typer(batch_actions_app, name="batch-actions")


def _batch_topic(store, batch, topic):
    """The topic of a batch's document; a different --topic is refused."""
    found = store.get("discussion_docs", batch["doc_id"])["topic_id"]
    if topic is not None and topic != found:
        raise ResearchError(
            "BATCH_DELIVERY_MISMATCH",
            f"{batch['batch_id']} belongs to topic {found}, not {topic}",
            exit_code=5,
            remediation="leave --topic out: the new document goes to the batch's "
            "topic",
        )
    return found


def _annotation_view(ann, outcomes=None):
    anchor = _parse_json(ann["anchor_json"]) or {}
    return {
        "id": ann["id"],
        "status": ann["status"],
        "category": ms.annotation_category(ann),
        "intent": annotation_outcomes.intent_of(ann),
        "outcomes": outcomes or [],
        "ask": bool(ann.get("ask")),
        "body": ann["body"],
        "exact": anchor.get("exact"),
        "sectionPath": anchor.get("sectionPath"),
        "source": anchor.get("source"),
    }


def _batch_entry(store, batch_id, project=None):
    view = ms.batch_view(store, batch_id)
    anns = ms.batch_annotations(store, batch_id)
    by_id = annotation_outcomes.outcomes_by_annotation(store, [a["id"] for a in anns])
    view["annotations"] = [_annotation_view(a, by_id[a["id"]]) for a in anns]
    if view["wordsId"] is not None:
        view["words"] = _words(store, [view["wordsId"]])
    view.update(_rewrite_asks(store, view, project))
    return view


def _slim_annotation(ann, outcomes=None, with_intent=False, with_status=False):
    """One annotation of a batch, as `inbox` gives it: its address, where it
    sits (section and lines), what the user quoted and wrote. `intent` and
    `outcomes` ride along only when the annotation carries an explicit
    intent or recorded outcomes (or the batch is per-item), so a legacy
    batch's slim shape is unchanged. A per-item batch also carries
    `status` (`answered` = agent-delivered, pending the user)."""
    anchor = _parse_json(ann["anchor_json"]) or {}
    source = anchor.get("source") if isinstance(anchor, dict) else None
    source = source if isinstance(source, dict) else {}
    start = source.get("lineStart")
    path = anchor.get("sectionPath") if isinstance(anchor, dict) else None
    item = {
        "addr": _annotation_address(ann),
        # A row stored before the anchor was checked may hold any value here:
        # only a nonempty list of headings names a section (`None` otherwise).
        "section": str(path[-1]) if isinstance(path, list) and path else None,
        "lines": None if start is None else [start, source.get("lineEnd", start)],
        "quote": anchor.get("exact") if isinstance(anchor, dict) else None,
        "body": ann["body"],
    }
    if with_intent or outcomes:
        item["intent"] = annotation_outcomes.intent_of(ann)
        item["outcomes"] = outcomes or []
    if with_status:
        item["status"] = ann.get("status")
    return item


def _annotation_address(ann):
    from expnote.research.discussions import annotation_address_fields

    return annotation_address_fields(ann)["address"]


def _one_line(text):
    return " ".join(str(text).split())


def _slim_annotations(store, batch_id, view=None):
    """A batch's annotations slim, with intent/outcomes where they belong:
    a per-item batch, an explicit intent, or recorded outcomes."""
    anns = ms.batch_annotations(store, batch_id)
    by_id = annotation_outcomes.outcomes_by_annotation(store, [a["id"] for a in anns])
    per_item = bool(view and view.get("perItem"))
    return [
        _slim_annotation(
            a,
            by_id[a["id"]],
            with_intent=per_item or a.get("intent") in annotation_outcomes.INTENTS,
            with_status=per_item,
        )
        for a in anns
    ]


def _slim_batch_entry(store, batch_id, project=None):
    """A batch as `inbox` gives it by default: what it asks, where, the
    annotations themselves, the instruction the user wrote (a legacy
    free-form one) and the exact command(s) that close it. `project` names
    the store's project in those commands, so they act on it and not on the
    active one."""
    view = ms.batch_view(store, batch_id)
    entry = {
        "batch": view["batchId"],
        "doc": view["docId"],
        "version": view["versionSeq"],
        "topic": view["topic"],
        "request": view["request"],
        # The category a category batch asks about, else the option label the
        # user saw; nothing for a request (its `request` says what it asks).
        "action": (
            None
            if view["request"] is not None
            else view["category"]
            or (None if view["action"] is None else view["action"]["label"])
        ),
        "annotations": _slim_annotations(store, batch_id, view),
    }
    if view.get("progress") is not None:
        entry["progress"] = view["progress"]
        entry["perItem"] = True
    instruction = view["instruction"]
    if instruction is not None and instruction.strip():
        entry["instruction"] = instruction
    entry["close"] = ms.close_commands(view, project)
    entry.update(_rewrite_asks(store, view, project))
    return entry


def _rewrite_asks(store, view, project=None):
    """For a request to rewrite: how many asks the user put on that version
    (answered ones too) and the command that shows them. The asks are never
    part of the batch; the passages asked about are the unclear ones."""
    request = view["request"]
    if not request or not request.get("rewrite"):
        return {}
    archived = (
        "AND id NOT IN (SELECT rec_id FROM archive_marks) "
        if store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive_marks'"
        ).fetchone()
        else ""
    )
    (count,) = store.conn.execute(
        "SELECT COUNT(*) FROM annotations WHERE ask=1 "
        "AND visibility='published' AND doc_id=? AND version_seq=? " + archived,
        (view["docId"], view["versionSeq"]),
    ).fetchone()
    if not count:
        return {}
    flag = "" if not project else f" --project {project}"
    return {
        "asks": {
            "count": count,
            "show": f"expnote methodology doc show {view['docId']}{flag} "
            f"--version {view['versionSeq']} --annotations --json",
        }
    }


def _reply_command(addr, project=None):
    flag = "" if not project else f" --project {project}"
    return (
        f"expnote methodology reply {addr}{flag} --body-file <file> "
        "--agent <model> --apply"
    )


def _follow_up_entries(store, project=None, full=False):
    """Closed batches whose annotations are open again: the delivery is
    kept as history, and the follow-up (the user's new reply, or an item
    delivered as `needs_review`) waits as a linked to-do. Slim entries
    carry each annotation's status, intent, outcomes and reply command.
    An `answered` annotation is agent-delivered: it is never a follow-up
    for the agent (only `open`/`needs_research`
    items are), and a user follow-up requeues it here."""
    if store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='batch_instructions'"
    ).fetchone() is None:
        return []
    archived = (
        {r[0] for r in store.conn.execute("SELECT rec_id FROM archive_marks")}
        if store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive_marks'"
        ).fetchone()
        else set()
    )
    out = []
    for (batch_id,) in store.conn.execute(
        "SELECT batch_id FROM review_batches WHERE status='published' "
        "ORDER BY published_at, batch_id"
    ):
        row = ms.instruction_row(store, batch_id)
        if row is None or row["status"] != "closed":
            continue
        anns = [
            a
            for a in ms.batch_annotations(store, batch_id)
            if a["visibility"] == "published"
            and a["status"] in ("open", "needs_research")
            and a.get("confirmation") != "corrected"
            and a["id"] not in archived
        ]
        if not anns:
            continue
        if full:
            entry = _batch_entry(store, batch_id, project)
            wanted = {a["id"] for a in anns}
            entry["annotations"] = [
                item for item in entry["annotations"] if item["id"] in wanted
            ]
        else:
            entry = _slim_batch_entry(store, batch_id, project)
            entry.pop("close", None)
            by_id = annotation_outcomes.outcomes_by_annotation(
                store, [a["id"] for a in anns]
            )
            items = []
            for ann in anns:
                item = _slim_annotation(ann, by_id[ann["id"]], with_intent=True)
                item["status"] = ann["status"]
                item["reply"] = _reply_command(item["addr"], project)
                from expnote.research import methodology_views as mv

                item["awaitingAgents"] = awaiting_agents(
                    ann, mv._replies_of(store, ann["id"])
                )
                items.append(item)
            entry["annotations"] = items
        out.append(entry)
    return out


def inbox_data(store, since=0, full=False, project=None, product=None):
    """What waits for the agent at the start of a turn: the open instructions
    of published batches, the batches published without one after
    `meta.batch_instructions_since` (ask the user), the questions the user
    asked while reading (`asks`), the user's words recorded after words id
    `since` with the acts that cite them, and the records under review. A
    `migrated` standing written by `methodology load` is not the user's words
    and is not listed. `cursor` is the last words id; pass it as --since next
    time.

    The default shape is the slim one an agent reads (`_slim_batch_entry`,
    `mv.ask_payload`); `full` is the complete record of every batch and ask.
    `project` is the id of the store's project: it is named in every command
    the data prints, so that each acts on this project alone."""
    published = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM review_batches WHERE status='published' "
            "ORDER BY published_at, batch_id"
        )
    ]
    from expnote.research import methodology_views as mv

    entry = _batch_entry if full else _slim_batch_entry
    batches, waiting = [], []
    for batch in published:
        row = ms.instruction_row(store, batch["batch_id"])
        if row is None:
            if ms.uninstructed(store, batch):
                waiting.append(entry(store, batch["batch_id"], project))
        elif row["status"] == "open":
            batches.append(entry(store, batch["batch_id"], project))
    # An Overview question is listed once, under `documentAnnotations`.
    asks = [
        mv.ask_payload(row, replies, full=full, store=store)
        for row, replies in mv.open_asks(store, product=product)
        if row.get("topic_id") is not None
    ]
    blueprint_comments = blueprint.blueprint_comments_since(store, since)
    blueprint_comment_words = set()
    if blueprint._has_table(store, "blueprint_comments"):
        blueprint_comment_words = {
            r[0]
            for r in store.conn.execute(
                "SELECT DISTINCT words_id FROM blueprint_comments "
                "WHERE words_id IS NOT NULL"
            )
        }
    # Words that carry an act beyond a Blueprint comment stay in `answers`
    # too: a combined approval and comment shares one words_id.
    act_words = set()
    blueprint_acts = {}
    if blueprint._has_table(store, "blueprint_versions"):
        for row in store.conn.execute(
            "SELECT version_id, approved_version, seq, approved_at, "
            "approved_words_id, rejected_at, rejected_words_id "
            "FROM blueprint_versions "
            "WHERE approved_words_id IS NOT NULL OR rejected_words_id IS NOT NULL"
        ):
            for words_id, action, at in (
                (row["approved_words_id"], "approve_blueprint", row["approved_at"]),
                (row["rejected_words_id"], "reject_blueprint", row["rejected_at"]),
            ):
                if words_id is None:
                    continue
                act_words.add(words_id)
                blueprint_acts.setdefault(words_id, []).append(
                    {
                        "id": f"blueprint:{row['version_id']}",
                        "action": action,
                        "actor": "user",
                        "at": at,
                    }
                )
    for table, column in (
        ("record_events", "words_id"),
        ("decision_answers", "words_id"),
        ("ruling_texts", "decided_words"),
    ):
        if not blueprint._has_table(store, table):
            continue
        act_words.update(
            r[0]
            for r in store.conn.execute(
                f"SELECT DISTINCT {column} FROM {table} "
                f"WHERE {column} IS NOT NULL"
            )
        )
    in_review = _review_in_progress(store, project, product)
    answers = []
    for row in store.conn.execute(
        "SELECT * FROM user_words WHERE words_id>? AND kind<>'migrated' "
        "ORDER BY words_id",
        (since,),
    ):
        if (
            row["words_id"] in blueprint_comment_words
            and row["words_id"] not in act_words
        ):
            continue
        acts = [
            {"id": e["rec_id"], "action": e["action"], "actor": e["actor"],
             "at": e["at"]}  # fmt: skip
            for e in store.conn.execute(
                "SELECT rec_id, action, actor, at FROM record_events "
                "WHERE words_id=? ORDER BY seq",
                (row["words_id"],),
            )
        ]
        acts.extend(blueprint_acts.get(row["words_id"], []))
        answers.append({**words_view(row), "acts": acts})
    notices = []
    documents = doc_inbox.collect(
        store, project, warnings=notices, product=product
    )
    return {
        **({"_warnings": notices} if notices else {}),
        "writingRules": writing_rules.texts(store),
        "asks": asks,
        "batches": batches,
        "reviewInProgress": in_review,
        "agentThreads": _agent_threads(store, project, product),
        "followUps": _follow_up_entries(store, project, full=full),
        "uninstructed": waiting,
        "instructionsSince": ms.instructions_since(store),
        "answers": answers,
        "blueprintComments": blueprint_comments,
        "cursor": _last_words_id(store),
        "cursorKind": "user-words",
        "review": review_data(store)["items"],
        # Overview and Runs-document annotations are kept apart from the
        # methodology queues above: they never join a round or a batch.
        "documentAnnotations": documents,
    }


def _review_in_progress(store, project=None, product=None):
    """The user's saved annotations not yet handed over with "Review
    complete": the agent may read and reply to them, never revise for them."""
    from expnote.research.annotation_store import review_pending

    out = []
    for row, item in _threads(store, review_pending, project):
        if product and not agent_products.awaits(product, item["awaitingAgents"]):
            continue
        item["category"] = row.get("category") or "read"
        out.append(item)
    return out


def _agent_threads(store, project=None, product=None):
    """The threads agents opened on methodology documents that wait for an
    agent: for `product`, those that mention it or are its turn after a user's
    reply; without one, those the user replied to. (On an Overview or a Runs
    document such a thread is in `documentAnnotations`.)"""

    def opened(row):
        return (
            row.get("author_type") == "agent"
            and row.get("topic_id") is not None
            and row.get("visibility") == "published"
        )

    return [
        item
        for _row, item in _threads(store, opened, project)
        if (
            agent_products.awaits(product, item["awaitingAgents"])
            if product
            else item["awaiting"] == "agent"
        )
    ]


def _threads(store, wanted, project=None):
    """`(row, inbox item)` of every unarchived annotation `wanted(row)` keeps:
    where it is, the whole thread, whose turn it is and the reply command."""
    from expnote.research import methodology_views as mv

    archived = {
        r[0] for r in store.conn.execute("SELECT rec_id FROM archive_marks")
    }
    rows = [
        dict(r)
        for r in store.conn.execute("SELECT * FROM annotations ORDER BY number")
    ]
    out = []
    for row in rows:
        if row["id"] in archived or not wanted(row):
            continue
        replies = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM annotation_replies WHERE annotation_id=? "
                "ORDER BY reply_id",
                (row["id"],),
            )
        ]
        item = mv.ask_payload(row, replies)
        item.pop("outcomes", None)
        item.update(
            docRef=item.pop("doc"),
            intent=annotation_outcomes.intent_of(row),
            anchor=json.loads(row.get("anchor_json") or "{}"),
            awaiting=annotation_awaiting(row, replies),
            reply=_reply_command(item["addr"], project),
        )
        out.append((row, item))
    return out


def _document_annotation_lines(items, project=None):
    flag = "" if not project else f" --project {project}"
    lines = ["document annotations (awaiting you; not a methodology round):"]
    for item in items:
        where = item["workspace"] or "project"
        lines.append(
            f"  {item['address']} ({item['docKind']} {item['docRef']} "
            f"v{item['versionSeq']}, {where}) [{item['intent']}]: {item['preview']}"
        )
        if item.get("reply"):
            lines.append(f"    reply: {item['reply']}")
        elif item["source"] == "workspace":
            lines.append(
                f"    list: expnote doc inbox --workspace {item['workspace']}{flag}"
            )
    return lines


def _inbox_text(data, project=None):
    """The text form of `inbox`: the asks, the batches and the cursor, one
    line each (the JSON form carries every field). `project` is named in the
    reply command, as in every other printed command."""
    flag = "" if not project else f" --project {project}"
    lines = []
    if rules := data.get("writingRules"):
        lines.append("the user's writing rules (for every document you write):")
        lines.extend(f"  - {_one_line(rule)}" for rule in rules)
    asks = data.get("asks") or []
    if asks:
        lines.append("asks:")
        for item in asks:
            where = item.get("section") or "?"
            lines_at = item.get("lines")
            span = f"lines {lines_at[0]}-{lines_at[1]}" if lines_at else "unplaced"
            lines.append(
                f"  {item['addr']} ({item['doc']} v{item['version']}, "
                f"{where}, {span}): {_one_line(str(item['body']))}"
            )
            lines.append(
                f"    reply: expnote methodology reply {item['addr']}{flag} "
                "--body-file <file> --agent <model> --apply"
            )
    in_review = data.get("reviewInProgress") or []
    if in_review:
        lines.append(
            "review in progress (discuss by replying; do not revise until it "
            "arrives in a batch):"
        )
        for item in in_review:
            lines.append(
                f"  {item['addr']} ({item['docRef']} v{item['version']}, "
                f"{item['category']}/{item['intent']}, "
                f"{len(item['replies'])} replies): {_one_line(str(item['body']))}"
            )
            lines.append(f"    reply: {item['reply']}")
    threads = data.get("agentThreads") or []
    if threads:
        lines.append("agent threads (discuss by replying; nothing to deliver):")
        for item in threads:
            name = item["author"]["productName"] or item["author"]["model"] or "agent"
            lines.append(
                f"  {item['addr']} ({item['docRef']} v{item['version']}, "
                f"by {name}, {len(item['replies'])} replies): "
                f"{_one_line(str(item['body']))}"
            )
            lines.append(f"    reply: {item['reply']}")
    for key, title in (("batches", "batches"), ("uninstructed", "uninstructed")):
        items = data.get(key) or []
        if not items:
            continue
        lines.append(f"{title}:")
        for item in items:
            name = item.get("batch") or item.get("batchId")
            asked = item.get("request")
            what = (
                ms.request_summary(asked)
                if asked is not None
                else item.get("action")
                and (item["action"].get("label") if isinstance(item["action"], dict)
                     else item["action"])
            ) or "no instruction yet"
            count = len(item.get("annotations") or [])
            lines.append(
                f"  {name} ({item.get('doc') or item.get('docId')} "
                f"v{item.get('version') or item.get('versionSeq')}, {what}): "
                f"{count} annotation(s)"
            )
            if asked and asked.get("note"):
                lines.append(f"    note: {_one_line(asked['note'])}")
            if item.get("instruction"):
                lines.append(f"    instruction: {_one_line(item['instruction'])}")
            for ann in item.get("annotations") or []:
                body = ann.get("body") or ""
                addr = ann.get("addr") or ann.get("id")
                lines.append(f"    {addr}: {_one_line(str(body))}")
            close = item.get("close") or " or ".join(
                ms.delivery_commands(item, project)
            )
            if close:
                lines.append(f"    close: {close}")
            asks = item.get("asks")
            if asks:
                lines.append(
                    f"    asks on this version: {asks['count']} ({asks['show']})"
                )
    comments = data.get("blueprintComments") or []
    if comments:
        lines.append("blueprint comments:")
        for item in comments:
            kind = item.get("targetKind") or ""
            target = str(item.get("targetKey") or "")
            target_text = f"step:{target}" if kind == "step" else target
            title = item.get("targetTitle") or ""
            version = item.get("version")
            version_text = f" (version {version})" if version is not None else ""
            lines.append(
                f"  {target_text} {title}{version_text}: "
                f"{_one_line(str(item.get('body') or ''))}"
            )
    follow_ups = data.get("followUps") or []
    if follow_ups:
        lines.append("follow-ups (delivered batches, open again):")
        for item in follow_ups:
            name = item.get("batch") or item.get("batchId")
            lines.append(
                f"  {name} ({item.get('doc') or item.get('docId')} "
                f"v{item.get('version') or item.get('versionSeq')}): "
                f"{len(item.get('annotations') or [])} annotation(s)"
            )
            for ann in item.get("annotations") or []:
                addr = ann.get("addr") or ann.get("id")
                intent = ann.get("intent")
                lines.append(
                    f"    {addr}" + (f" ({intent})" if intent else "")
                    + f": {_one_line(str(ann.get('body') or ''))}"
                )
                if ann.get("reply"):
                    lines.append(f"    reply: {ann['reply']}")
    lines.append(
        f"answers: {len(data.get('answers') or [])}; "
        f"cursor {data.get('cursor')} ({data.get('cursorKind')})"
    )
    for item in data.get("answers") or []:
        acts = item.get("acts") or []
        head = ", ".join(
            f"{act.get('id')} {act.get('action')}"
            for act in acts
            if isinstance(act, dict)
        ) or f"words#{item.get('wordsId')}"
        selected = item.get("selected") or []
        labels = ", ".join(
            part
            for s in selected
            for part in (
                [str(s.get("label") or s.get("id") or "")]
                if isinstance(s, dict)
                else [str(s)]
            )
            if part
        )
        sel_part = f" ({labels})" if labels else ""
        quote = _one_line((item.get("quote") or "").strip())
        lines.append(
            f"  {head}{sel_part}: {quote}" if quote else f"  {head}{sel_part}"
        )
    review = data.get("review") or []
    if review:
        lines.append(f"review: {len(review)} item(s)")
    documents = data.get("documentAnnotations") or []
    if documents:
        lines.extend(_document_annotation_lines(documents, project))
    return "\n".join(lines)


@discuss_app.command("inbox")
def inbox(
    product: ProductOption = None,
    since: int = typer.Option(
        0, "--since", help="Words id from the last inbox's cursor (default: all)."
    ),
    full: bool = typer.Option(
        False,
        "--full",
        help="Every field of each batch and ask (the shape before requests and "
        "asks); the default is the slim one an agent reads.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """What waits for you at the start of a turn (read only): the user's open
    asks (`asks`: questions asked while reading), open batch instructions with
    their annotations and the command that closes them, `uninstructed` batches
    (published without an instruction: ask the user, then `batch instruct`),
    the user's answers since --since, and the records under review. `--full`
    gives every field of each batch and ask, in the shape `inbox` printed
    before asks and requests (the default text form stays slim).
    `agentThreads` are threads agents opened on methodology documents. With
    --product (or $EXPNOTE_AGENT_PRODUCT), `asks`, `reviewInProgress`,
    `agentThreads` and `documentAnnotations` list only threads awaiting that
    product or any agent (`awaitingAgents`)."""
    read = {}

    def action(store, context):
        read["project"] = context.entry.id
        return inbox_data(
            store,
            since,
            full=full,
            project=context.entry.id,
            product=agent_products.resolve(product),
        )

    def render(data):
        return _inbox_text(data, read.get("project"))

    run_command(
        "discuss inbox",
        as_json,
        lambda: _strict_read(project, action),
        # `--full` in text mode prints the whole record, as before the slim
        # shape existed; only the default stays compact.
        None if (as_json or full) else render,
    )


@batch_app.command("instruct")
def batch_instruct(
    batch: str = typer.Argument(..., help="The batch (BAT-...)."),
    action_key: str = typer.Option(
        ..., "--action", help="The option the user picked (batch-actions list)."
    ),
    instruction: str | None = typer.Option(
        None,
        "--instruction",
        help="For an option that takes text, with --choice: the text of the option "
        "the user picked; with --quote the quote is the instruction.",
    ),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user's instruction for a batch published without one (listed under
    `uninstructed` by `inbox`). A choice names the batch, and the option the
    user picked stands for the act <--action>."""

    def action(store, context, by):
        return ms.instruct_batch(
            store, batch, action_key, by=by, instruction=instruction
        )

    _user_cmd(
        "batch instruct",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="says what the agent is to do with a batch",
    )


@batch_app.command("deliver")
def batch_deliver(
    batch: str = typer.Argument(..., help="The batch (BAT-...)."),
    records: ManyOption = typer.Option(  # noqa: B008
        None,
        "--records",
        help="ID: a Ruling, Decision, Question, Finding or Risk made or changed "
        "after the batch was published.",
    ),
    ack: bool = typer.Option(
        False,
        "--ack",
        help="Acknowledge a `read` batch: its annotations were read (needs "
        "--note).",
    ),
    note: str = typer.Option(
        "", "--note", help="One line: what was done (your text, stored as such)."
    ),
    outcomes: ManyOption = typer.Option(  # noqa: B008
        None,
        "--outcome",
        help="Per annotation: <addr>=<kind> (repeatable; kind ack, answered, "
        "revised, researched, needs_review or linked; empty kind derives it). "
        "Required for a per-item batch.",
    ),
    outcomes_file: str | None = typer.Option(
        None,
        "--outcomes-file",
        help="JSON list of {annotation, kind?, note?, target?} outcomes.",
    ),
    outcome_notes: ManyOption = typer.Option(  # noqa: B008
        None, "--outcome-note", help="One outcome's note: <addr>=<text> (repeatable)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Deliver a free instruction (`any`) with records; the batch closes and
    its annotations are settled. A `read` batch is acknowledged with --ack.
    A document is delivered with `doc publish` or `doc new` and --for-batch.
    A per-item batch (`perItem`) is delivered with one --outcome per
    annotation: a bulk ack over it is refused, and a fulfilling outcome
    marks its annotation `answered` (delivered, not settled); a question's
    answer needs its own --outcome-note (or an existing reply), never the
    bulk --note alone."""

    def action(store, context, by):
        return ms.deliver_batch(
            store,
            batch,
            by=by,
            records=_many(records),
            note=note,
            ack=ack,
            outcomes=_outcomes_arg(outcomes, outcomes_file, outcome_notes),
        )

    _write_cmd("batch deliver", as_json, project, apply, agent, action)


def _action_view(row):
    return {
        "key": row["action_key"],
        "label": row["label"],
        "delivers": row["delivers"],
        "needsText": bool(row["needs_text"]),
        "ordinal": row["ordinal"],
        "enabled": bool(row["enabled"]),
    }


@batch_actions_app.command("list")
def batch_actions_list(
    include_disabled: bool = typer.Option(
        False, "--all", help="Include disabled options."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """The options of the publish dialog, in dialog order."""
    _read_cmd(
        "batch-actions list",
        as_json,
        project,
        lambda s, c: {
            "actions": [
                _action_view(r)
                for r in ms.batch_actions(s, include_disabled=include_disabled)
            ]
        },
    )


@batch_actions_app.command("set")
def batch_actions_set(
    key: str = typer.Argument(..., help="The option's key (lower case, digits, -)."),
    label: str | None = typer.Option(None, "--label", help="The text on the page."),
    delivers: str | None = typer.Option(
        None, "--delivers", help="version, document, any or none."
    ),
    needs_text: bool | None = typer.Option(
        None, "--needs-text/--no-needs-text", help="Whether the user writes text."
    ),
    ordinal: int | None = typer.Option(None, "--ordinal", help="Place in the dialog."),
    enabled: bool | None = typer.Option(
        None, "--enable/--disable", help="Show or hide the option."
    ),
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Add or change an option of the publish dialog, on the user's words. A
    choice names the key, shows a new label whole, and the option the user
    picked stands for the act `set`."""

    def action(store, context, by):
        row = ms.set_batch_action(
            store,
            key,
            by=by,
            label=label,
            delivers=delivers,
            needs_text=needs_text,
            ordinal=ordinal,
            enabled=enabled,
        )
        return {
            "action": _action_view(row),
            "actions": [
                _action_view(r) for r in ms.batch_actions(store, include_disabled=True)
            ],
        }

    _user_cmd(
        "batch-actions set",
        as_json,
        project,
        apply,
        agent,
        (quote, choice, choice_file),
        action,
        what="changes the options of the publish dialog",
    )


# ---- replying to an annotation ------------------------------------------------------


@discuss_app.command("reply")
def reply(
    address: str = typer.Argument(
        ...,
        help="The annotation: DOC-0042/ANN-1, topic:<topic_id>/ANN-3, or the "
        "legacy ANN-0171.",
    ),
    body_file: str = typer.Option(
        ...,
        "--body-file",
        help="A UTF-8 Markdown (and LaTeX) file; - reads standard input.",
    ),
    status: str | None = typer.Option(
        None,
        "--status",
        help="answered or settled: also move the annotation (settling needs a "
        "basis, the user's annotation itself).",
    ),
    outcome: str | None = typer.Option(
        None,
        "--outcome",
        help="The recorded outcome kind (ack, answered, revised, researched, "
        "needs_review, linked); default: answered, or the fulfilling kind "
        "when settling. On a workflow-v2 annotation a fulfilling reply "
        "marks it answered. confirm-delivered may settle it (optional).",
    ),
    outcome_doc: str | None = typer.Option(
        None, "--outcome-doc", help="Outcome target document (DOC-...)."
    ),
    outcome_version: int | None = typer.Option(
        None, "--outcome-version", help="Outcome target version number."
    ),
    outcome_record: str | None = typer.Option(
        None, "--outcome-record", help="Outcome target record (RUL-/DSN-/...)."
    ),
    outcome_plan: str | None = typer.Option(
        None, "--outcome-plan", help="Outcome target plan id."
    ),
    outcome_section: str | None = typer.Option(
        None, "--outcome-section", help="Outcome target section heading."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
    product: ProductOption = None,
):
    """Reply to a published annotation with Markdown (and LaTeX); the reply is
    append-only. `--status settled` settles a legacy annotation (a `read`
    batch closes when all its annotations are settled); on a workflow-v2
    annotation (explicit intent or per-item batch) a fulfilling reply marks
    it `answered` (delivered, not settled) instead, and can be recorded
    incrementally before the batch is delivered. The reply records
    an outcome (a `revised` target must be a newer version of the annotated
    document; a bare `linked` never fulfils a question or research);
    `--outcome needs_review` (no --status) records why it cannot be done.
    Previews by default (exit 4)."""

    def action(store, context, by):
        body = discuss_cli._utf8(discuss_cli._bytes(body_file), body_file)
        target = {
            key: value
            for key, value in (
                ("docId", outcome_doc),
                ("versionSeq", outcome_version),
                ("recordId", outcome_record),
                ("planId", outcome_plan),
                ("section", outcome_section),
            )
            if value is not None
        }
        data = ms.reply_to_annotation(
            store,
            address,
            body=body,
            by=by,
            status=status,
            outcome=outcome,
            target=target or None,
        )
        warned = agent_products.self_mention_warnings(
            body, agent_products.current()
        )
        return {**data, "_warnings": [*data.get("_warnings", []), *warned]}

    _write_cmd("reply", as_json, project, apply, agent, action, product)


@discuss_app.command("confirm-delivered")
def confirm_delivered(
    address: str = typer.Argument(
        ...,
        help="The delivered annotation: DOC-0042/ANN-1, topic:<topic_id>/ANN-3, "
        "or the legacy ANN-0171.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Settle an already-delivered annotation as the agent (optional
    housekeeping; nothing waits for it). It must be `answered` with a
    fulfilling outcome since the user's last word (a per-item delivery or a
    fulfilling reply, an ask-now included). The recorded outcome is the audit
    basis; no new reply is written. The annotation settles with `status_by`
    agent, never as the user's resolution. Previews by default (exit 4)."""

    def action(store, context, by):
        return ms.confirm_delivered_annotation(store, address, by=by)

    _write_cmd("confirm-delivered", as_json, project, apply, agent, action)


# ---- the Methodology Blueprint -------------------------------------------------------


_BLUEPRINT_REF_HELP = (
    "An approved version number (1, 2, ...), or current, proposal or baseline."
)

BlueprintRevisionOption = Annotated[
    int,
    typer.Option(
        "--revision",
        help="The waiting proposal's exact revision id "
        "(proposal.seq of `blueprint show` or `blueprint propose`); "
        "a replaced or non-waiting revision is refused.",
    ),
]


def _blueprint_revision(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not (1 <= value <= blueprint._MAX_SQLITE_INT)
    ):
        raise _usage(
            f"--revision must be a positive integer, not {value!r}",
            "pass --revision <proposal.seq> from `blueprint show` or "
            "`blueprint propose`",
        )
    return value


def _blueprint_diff_ref(value, option):
    if value is None:
        return None
    return blueprint.parse_public_version_ref(value)


def _blueprint_ref_label(info, fallback):
    if not info:
        return fallback
    if info.get("version") is not None:
        return f"version {info['version']}"
    if info.get("ref") == "proposal" or info.get("status") == "proposed":
        rev = info.get("seq")
        return f"proposal revision {rev}"
    return str(info.get("ref") or fallback)


def _blueprint_diff_text(diff):
    """Plain-text step-by-step Blueprint diff."""
    from_label = _blueprint_ref_label(diff.get("from"), "baseline")
    to_label = _blueprint_ref_label(diff.get("to"), "baseline")
    lines = [
        f"Blueprint diff: {from_label} -> {to_label}",
        f"{diff.get('added', 0)} added, {diff.get('removed', 0)} removed, "
        f"{diff.get('moved', 0)} moved, {diff.get('reworded', 0)} reworded, "
        f"{diff.get('stateChanged', 0)} state changed, "
        f"{diff.get('recordsChanged', 0)} records changed; "
        f"{diff.get('unchangedCount', 0)} unchanged",
    ]
    changes = diff.get("changes") or []
    if not changes:
        lines.append("No step changes.")
    else:
        for change in changes:
            key = change.get("stepKey") or change.get("key") or "?"
            if change.get("added"):
                label = "added"
            elif change.get("removed"):
                label = "removed"
            else:
                parts = [
                    text
                    for field, text in (
                        ("moved", "moved"),
                        ("reworded", "reworded"),
                        ("stateChanged", "state changed"),
                        ("recordsChanged", "records changed"),
                    )
                    if change.get(field)
                ]
                label = ", ".join(parts) or str(change.get("change") or "changed")
            lines.append(f"- {key}: {label}")
            before, after = change.get("from") or {}, change.get("to") or {}
            for side in ("from", "to"):
                view = change.get(side)
                if not view:
                    continue
                detail = ""
                if change.get("moved"):
                    detail += f" #{view['position']} ({view['scope']})"
                if before.get("summary") != after.get("summary"):
                    summary = " ".join((view.get("summary") or "").split())
                    detail += " " + (
                        summary if len(summary) <= 120 else summary[:119] + "…"
                    )
                lines.append(
                    f"    {side}: {view.get('title') or ''} "
                    f"[{view.get('phase')}/{view.get('part')}, "
                    f"{view.get('state') or '?'}]{detail}"
                )
    if diff.get("recordGroupsChanged"):
        lines.append(f"Record group changes: {diff['recordGroupsChanged']}")
    if diff.get("recordTitlesChanged"):
        lines.append(f"Record title changes: {diff['recordTitlesChanged']}")
    return "\n".join(lines)


def _blueprint_propose_text(data):
    """Short step-by-step diff for `blueprint propose` (preview and apply)."""
    applied = bool(data.get("applied"))
    rev = (data.get("proposal") or {}).get("seq")
    if rev is None:
        rev = data.get("version")
    reason = ((data.get("proposal") or {}).get("reason") or "").strip()
    if applied:
        header = f"Proposed Blueprint revision {rev} (stored, waiting for approval)."
    else:
        header = (
            f"Preview: Blueprint proposal revision {rev} "
            "(not saved; pass --apply to store)."
        )
    lines = [header]
    if reason:
        lines.append(f"Reason: {reason}")
    lines.append(_blueprint_diff_text(data.get("diff") or {}))
    if applied and rev is not None:
        lines.append(
            f"Approve with: expnote methodology blueprint approve "
            f"--revision {rev} --agent <model> (--quote ... | --choice ...) --apply"
        )
    return "\n".join(lines)


def _blueprint_choice_error(message, *, code="CHOICE_MISMATCH"):
    return ResearchError(
        code,
        message,
        exit_code=7,
        remediation="show the user a choice dialog that declares this exact "
        "act and names the waiting Blueprint revision",
    )


def _check_blueprint_choice(words, act, proposal_row):
    """A terminal choice on a Blueprint proposal declares the act and names
    the exact waiting revision, never a stale or unnumbered one."""
    if not isinstance(words, ms.Words) or words.kind != "choice":
        return
    if words.shown is None:
        raise _blueprint_choice_error(
            "the choice does not list the options the dialog showed with "
            f"their acts, so it does not authorize {act!r}"
        )
    selected_text = []
    for item in words.selected:
        option = words.shown_option(item)
        selected_text.extend((option.get("label"), option.get("description")))
        declared = option.get("act")
        if declared is None:
            raise _blueprint_choice_error(
                f"the selected option {item['label']!r} declares no act, so "
                f"it does not authorize {act!r}"
            )
        if str(declared).strip().casefold() != str(act).strip().casefold():
            raise _blueprint_choice_error(
                f"the selected option {item['label']!r} stands for "
                f"{declared!r}, not {act!r}"
            )
    parts = [words.question, words.description, *selected_text]
    exact_id = proposal_row["seq"]
    pattern = re.compile(
        r"\b(?:blueprint\s+(?:version|proposal|revision)|proposal\s+revision)\s*#?\s*"
        r"([0-9]{1,19})(?!\w|[.]\d)", re.IGNORECASE,
    )
    mentioned = {
        int(m.group(1)) for part in parts for m in pattern.finditer(str(part or ""))
    }
    # An abbreviated option can contradict the prompt, but cannot by itself
    # authorize an action on an otherwise unnamed Blueprint.
    option_refs = {
        int(m.group(1))
        for part in selected_text
        for m in re.finditer(
            r"(?:\b(?:revision|proposal)\s*#?\s*|"
            r"\b(?:approve|reject)\s+(?:version\s*|v|#))([0-9]{1,19})(?!\w|[.]\d)",
            str(part or ""),
            re.I,
        )
    }
    stale = sorted((mentioned | option_refs) - {exact_id})
    if stale:
        raise _blueprint_choice_error(
            "the dialog names Blueprint revision "
            + ", ".join(str(number) for number in stale)
            + f", but the waiting proposal is revision {exact_id}",
            code="CHOICE_TEXT_MISMATCH",
        )
    if exact_id not in mentioned:
        raise _blueprint_choice_error(
            "the dialog names neither the waiting Blueprint proposal nor its "
            "exact revision",
            code="CHOICE_TEXT_MISMATCH",
        )


def _blueprint_act(
    name, revision, said, project, as_json, apply, agent, act, what
):
    def action(store, context, by):
        rev = _blueprint_revision(revision)
        row = store.conn.execute(
            "SELECT version_id FROM blueprint_versions WHERE seq=?", (rev,)
        ).fetchone()
        if row is None:
            raise ResearchError(
                "BLUEPRINT_VERSION_NOT_FOUND",
                f"no blueprint revision {rev}",
                exit_code=3,
            )
        version_id = row["version_id"]
        target = blueprint._resolve_proposed(store, version_id)
        _check_blueprint_choice(by, act, target)
        words_id = ms.record_words(store, by)
        if act == "approve_blueprint":
            row = blueprint.approve_blueprint(
                store, version_id, words_id=words_id, actor=_agent(agent)
            )
        else:
            row = blueprint.reject_blueprint(
                store, version_id, words_id=words_id, actor=_agent(agent)
            )
        return {
            "blueprint": row,
            "version": row.get("approved_version"),
            "revision": row.get("seq"),
            "versionId": row.get("version_id"),
            "status": row.get("status"),
        }

    _user_cmd(
        f"blueprint {name}",
        as_json,
        project,
        apply,
        agent,
        said,
        action,
        what=what,
        check=lambda: _blueprint_revision(revision),
    )


@blueprint_app.command("show")
def blueprint_show(
    version: int | None = typer.Option(
        None, "--version", help="Show this approved historical version number."
    ),
    fmt: str = typer.Option(
        "markdown", "--format", help="markdown or json."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Read the Methodology Blueprint: the current approved version (or the
    waiting proposal until one is approved), or a historical approved
    version with --version N. Step states are computed, never stored."""

    def action(store, context):
        if fmt not in ("markdown", "json"):
            raise _usage(
                f"unknown blueprint format {fmt!r}",
                "use --format markdown or --format json",
            )
        if version is not None:
            return blueprint.build_historical_version(store, version)
        return blueprint.build_blueprint_payload(store)

    def render(data):
        if fmt == "json":
            return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
        text = blueprint.render_blueprint_markdown(data)
        proposal = data.get("proposal")
        if proposal:
            rev = proposal.get("seq")
            text = text.rstrip("\n") + (
                f"\n\nWaiting proposal revision {rev} — review "
                "the step-by-step changes with: expnote methodology blueprint "
                "diff --to proposal\n"
            )
        return text

    _read_cmd("blueprint show", as_json, project, action, render=render)


@blueprint_app.command("export-template")
def blueprint_export_template(
    proposal: bool = typer.Option(
        False,
        "--proposal",
        help="Export the waiting proposal when one exists (else the current "
        "approved version, else an empty starter).",
    ),
    out: str | None = typer.Option(
        None, "--out", help="Write the YAML to this file instead of stdout."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Export a valid YAML Blueprint proposal file, ready to edit and pass
    to `blueprint propose`: the current approved version, the waiting
    proposal with --proposal, or an empty starter when none exists. Any
    withdrawn or otherwise terminal records are left out and reported."""

    def action(store, context):
        omitted = []
        text = blueprint.export_template_yaml(store, proposal=proposal, omitted=omitted)
        if out is not None:
            Path(out).write_text(text, encoding="utf-8")
        result = {"yaml": text, "out": out, "omittedRecords": omitted}
        if omitted:
            summary = ", ".join(
                f"{item['id']} ({item['status']})" for item in omitted
            )
            result["_warnings"] = [
                {
                    "code": "BLUEPRINT_TEMPLATE_OMITTED_RECORDS",
                    "message": (
                        f"omitted {len(omitted)} non-live record(s) from "
                        f"exported template: {summary}"
                    ),
                }
            ]
        return result

    def render(data):
        if data.get("out"):
            lines = [f"wrote {data['out']}"]
            omitted = data.get("omittedRecords") or []
            if omitted:
                lines.append(
                    "omitted non-live records: "
                    + ", ".join(
                        f"{item['id']} ({item['status']})" for item in omitted
                    )
                )
            return "\n".join(lines)
        return data["yaml"]

    _read_cmd("blueprint export-template", as_json, project, action, render=render)


@blueprint_app.command("propose")
def blueprint_propose(
    file: str = typer.Argument(..., help="YAML or JSON Blueprint proposal file."),
    reason: str | None = typer.Option(
        None, "--reason", help="Why this proposal (defaults to the file's reason)."
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Validate a Blueprint proposal file and print its step-by-step diff
    against the current approved version (pass --json for JSON output).
    Previews without --apply (exit 4, nothing written); with --apply stores a
    waiting proposal (replacing any prior waiting proposal, which stays in
    history)."""

    def run():
        by = _agent(agent)

        def action(store, context):
            data = blueprint.parse_proposal_file(Path(file))
            blueprint.validate_proposal(store, data)
            previous = blueprint.current_approved(store)
            from_ref = (
                previous.get("approved_version") if previous else "baseline"
            )
            row = blueprint.propose_blueprint(
                store, data, author=by, reason=reason or ""
            )
            diff = blueprint.diff_versions(store, from_ref, "proposal")
            return {
                "proposal": row,
                "version": row.get("seq"),
                "versionId": row.get("version_id"),
                "diff": diff,
            }

        if not apply:
            return _preview(project, action)
        return _apply(project, by, action, "discuss blueprint propose")

    run_command(
        "discuss blueprint propose", as_json, run, render=_blueprint_propose_text
    )


@blueprint_app.command("diff")
def blueprint_diff(
    from_v: str | None = typer.Option(
        None, "--from", help=f"From version. {_BLUEPRINT_REF_HELP}"
    ),
    to_v: str | None = typer.Option(
        None, "--to", help=f"To version. {_BLUEPRINT_REF_HELP}"
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """Compare two Blueprint versions step by step: added, removed, moved,
    reworded, state_changed and records_changed. Defaults to previous
    approved -> current approved (or baseline -> proposal)."""

    def action(store, context):
        from_ref = _blueprint_diff_ref(from_v, "--from")
        to_ref = _blueprint_diff_ref(to_v, "--to")
        for option, value, ref in (
            ("--from", from_v, from_ref),
            ("--to", to_v, to_ref),
        ):
            if ref is None or ref == "baseline":
                continue
            if blueprint._resolve_version(store, ref) is None:
                if ref == "proposal":
                    raise ResearchError(
                        "BLUEPRINT_NO_PROPOSAL",
                        "no Blueprint proposal is waiting",
                        exit_code=2,
                        remediation="propose a Blueprint with: expnote methodology "
                        "blueprint propose <file> --agent <model> --apply",
                    )
                raise ResearchError(
                    "BLUEPRINT_VERSION_NOT_FOUND",
                    f"{option} {value!r} names no Blueprint version",
                    exit_code=3,
                    remediation="pass an approved version number (1, 2, ...), "
                    "current, proposal or baseline",
                )
        return blueprint.diff_versions(store, from_ref=from_ref, to_ref=to_ref)

    _read_cmd(
        "blueprint diff", as_json, project, action, render=_blueprint_diff_text
    )


@blueprint_app.command("approve")
def blueprint_approve(
    revision: BlueprintRevisionOption = ...,
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user approves the exact waiting Blueprint proposal named by
    --revision N (matching proposal.seq): it becomes the next approved
    version. If another proposal has replaced it, the act is refused. Takes
    the user's words (a choice declares the act approve_blueprint and names
    that exact revision). Previews without --apply (exit 4); never mutates
    any Ruling, Decision, Question or Risk."""
    _blueprint_act(
        "approve",
        revision,
        (quote, choice, choice_file),
        project,
        as_json,
        apply,
        agent,
        "approve_blueprint",
        "approves a Blueprint proposal",
    )


@blueprint_app.command("reject")
def blueprint_reject(
    revision: BlueprintRevisionOption = ...,
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """The user rejects the exact waiting Blueprint proposal named by
    --revision N (matching proposal.seq); it stays in history and the
    current approved version (if any) holds. If another proposal has replaced
    it, the act is refused. Takes the user's words (a choice declares the act
    reject_blueprint and names that exact revision). Previews without --apply
    (exit 4)."""
    _blueprint_act(
        "reject",
        revision,
        (quote, choice, choice_file),
        project,
        as_json,
        apply,
        agent,
        "reject_blueprint",
        "rejects a Blueprint proposal",
    )


# ---- loading an adopted project's records -------------------------------------------


@discuss_app.command("load")
def load(
    file: str = typer.Argument(
        ...,
        help="YAML file of records to load: rulings, decisions, "
        "questions, risks, agreements, glossary, links (see "
        "`expnote guide methodology`).",
    ),
    agent: AgentOption = None,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    allow_second_load: bool = typer.Option(
        False,
        "--allow-second-load",
        help="Load this file although the store holds a load of another file "
        "(every record of this file is created again).",
    ),
):
    """Load a batch of records from a YAML file (after adoption): Rulings as
    proposals, decided Decisions with their standing, Questions, Risks,
    agreements, terms and links. Dry run by default (exit 4). Running the same
    file again does nothing; another file on a store that holds a load is
    refused (LOAD_ALREADY_DONE) unless --allow-second-load."""
    from expnote.research import methodology_adopt as adopt_store
    from expnote.research import methodology_load

    def run():
        by = _agent(agent)
        # The file's own shape is checked first (a malformed file keeps its
        # usage error), then adoption is read without opening a store for
        # writing: a refusal creates no `annotations.sqlite`.
        payload, sha = methodology_load.read(file)
        if not methodology_load.adopted_read_only(project):
            raise methodology_load.not_adopted()

        def action(store, context, *, dry_run=False):
            # Re-checked inside the write lock (and the preview transaction).
            if not adopt_store.adopted(store):
                raise methodology_load.not_adopted()
            return methodology_load.apply(
                store,
                context,
                payload,
                sha,
                by,
                dry_run=dry_run,
                allow_second=allow_second_load,
            )

        if not apply:
            return _preview(
                project,
                lambda store, context: action(store, context, dry_run=True),
            )

        def written(store, context):
            data = action(store, context)
            return {
                **data,
                "applied": True,
                "_skip_mutation_audit": data["alreadyLoaded"],
            }

        return discuss_cli._write(
            project, True, written, actor=by, audit="discuss load"
        )

    run_command("discuss load", as_json, run)


# ---- adoption (10.3) -----------------------------------------------------------------


@discuss_app.command("adopt")
def adopt(
    quote: QuoteOption = None,
    choice: ChoiceOption = None,
    choice_file: ChoiceFileOption = None,
    topic: ManyOption = typer.Option(  # noqa: B008
        None,
        "--topic",
        help="Only this topic (repeatable); default: every topic of the store.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: ApplyOption = False,
    agent: AgentOption = None,
):
    """Archive the old model and switch the project to the new one: the
    Rulings, the user's decisions, the topic maps, the roadmap and the main
    decisions become read-only records; takes the user's words."""
    from expnote.research import methodology_adopt as adopt_store
    from expnote.research.decision_store import DecisionStore

    topics = _many(topic)

    def dry_run():
        by = _agent(agent)

        def action(store, context):
            # Adoption is one project-level switch: a partial --topic list is a
            # usage error before the user's words are read (10.3, 15 B20).
            adopt_store.refuse_partial_topics(store, topics)
            said = _said(quote, choice, choice_file, by)
            if said is None:
                raise _words_required("adopts a project into the new model")
            # A choice stands for the act `adopt` in the preview too (9).
            adopt_store.check_words(said)
            with DecisionStore.open_for_preview(
                context.entry.id, separated=context.entry.layout == "split"
            ) as decisions:
                return adopt_store.plan(store, decisions, context, topics)

        return _preview(project, action)

    def run():
        if not apply:
            return dry_run()
        by = _agent(agent)
        said = _said(quote, choice, choice_file, by)
        if said is None:
            raise _words_required("adopts a project into the new model")
        made = {}

        def before(context, store, decisions):
            # A partial --topic list is refused before the backup is written,
            # and a project adopted before writes nothing at all.
            adopt_store.refuse_partial_topics(store, topics)
            if adopt_store.adopted(store):
                raise adopt_store.already_adopted(store)
            # The act and the stored texts are checked before the backup:
            # a refused adopt writes nothing.
            adopt_store.check_words(said)
            adopt_store.check_texts(store)
            made["backup"] = adopt_store.write_backup(context)

        def action(store, context, decisions):
            return adopt_store.adopt(
                store,
                decisions,
                context,
                words=said,
                chosen_topics=topics,
                backup_dir=made["backup"],
            )

        return discuss_cli._write(
            project,
            True,
            action,
            actor=by,
            two_store=True,
            before=before,
            audit="discuss adopt",
        )

    run_command("discuss adopt", as_json, run)


def map_data(store, *, fmt="json", with_sources=False, include_all=False):
    """The generated map; `fmt` mermaid adds the flowchart text as `mermaid`."""
    from expnote.research import methodology_map

    if fmt not in ("json", "mermaid"):
        raise _usage(f"unknown format {fmt!r}", "use --format json or mermaid")
    data = methodology_map.build(
        store, include_all=include_all, with_sources=with_sources
    )
    if fmt == "mermaid":
        data["mermaid"] = methodology_map.mermaid(data)
    return data


# The kinds of record only the new model writes (topics, documents and
# annotations are records of both models).
NEW_MODEL_KINDS = ("ruling", "decision", "question", "finding", "risk")


def _topic_map_is_default(store):
    """Whether `map` with no option reads a topic's map (the old model's):
    the project is not adopted (`methodology_adopt.adopted`), holds no
    record of a NEW_MODEL_KINDS kind, and has a topic. Otherwise, a fresh
    project included, it reads the generated map."""
    from expnote.research import methodology_adopt as adopt_store

    if adopt_store.adopted(store):
        return False
    marks = ",".join("?" for _ in NEW_MODEL_KINDS)
    if store.conn.execute(
        f"SELECT 1 FROM records WHERE kind IN ({marks}) LIMIT 1", NEW_MODEL_KINDS
    ).fetchone():
        return False
    return store.conn.execute(
        "SELECT 1 FROM discussion_topics LIMIT 1"
    ).fetchone() is not None


def topic_map_data(store, context, topic, since_round, fmt):
    """A topic's map (`discussions.map_read`), marked `archived` once the
    project is adopted (5.6)."""
    from expnote.research import discussions

    if fmt not in ("json", "mermaid"):
        raise ResearchError(
            "USAGE_BAD_OPTION", "format must be json or mermaid", exit_code=2
        )
    return {
        **discussions.map_read(
            store,
            context,
            discussions.infer_topic(store, context, topic),
            since_round=since_round,
        ),
        **discuss_cli.archived_flag(store),
    }


@discuss_app.command("map")
def map_command(
    topic: str | None = typer.Option(
        None, help="Read this topic's map (the old model's)."
    ),
    since_round: int | None = typer.Option(
        None, help="The topic map's changes after this round."
    ),
    fmt: str = typer.Option("json", "--format", help="json or mermaid."),
    with_sources: bool = typer.Option(
        False,
        "--with-sources",
        help="Add each node's source references (generated map only).",
    ),
    include_all: bool = typer.Option(
        False,
        "--all",
        help="Include superseded, withdrawn and retired records (generated map "
        "only).",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
):
    """A map, read only, in two uses.

    With --topic or --since-round: a topic's map, as the topic's rounds wrote
    it (marked `archived` once the project is adopted).

    Otherwise: the mind map generated from the records and their live links,
    `{nodes, edges, orphans}`; orphans are the nodes without an edge. A
    project that is not adopted, has a topic and holds no Ruling, Decision,
    Question, Finding or Risk still uses the old model: there it reads the
    topic's map, the topic inferred, unless --with-sources or --all asks
    for the generated map.

    --format mermaid prints a flowchart (with --json: also in `mermaid`)."""
    topic_asked = topic is not None or since_round is not None
    read = {"topic": False}

    def action(s, c):
        if topic_asked and (with_sources or include_all):
            raise _usage(
                "--with-sources and --all belong to the generated map, not to a "
                "topic's map (--topic, --since-round)",
                "drop --topic and --since-round to read the generated map",
            )
        if not (with_sources or include_all) and (
            topic_asked or _topic_map_is_default(s)
        ):
            read["topic"] = True
            return topic_map_data(s, c, topic, since_round, fmt)
        return map_data(
            s, fmt=fmt, with_sources=with_sources, include_all=include_all
        )

    def render(data):
        if fmt == "mermaid":
            return data["mermaid"]
        return None if read["topic"] else json.dumps(data, indent=2)

    _read_cmd("map", as_json, project, action, render=render)


# The commands of the old model answer RETIRED_COMMAND once their project is
# adopted (5.6). They are wrapped here, after all of them are registered.
from expnote.research import methodology_adopt as _methodology_adopt  # noqa: E402

methodology_plan_cli.register(discuss_app)
_methodology_adopt.retire_commands(discuss_app)
discuss_cli.apply_help_panels(discuss_app)

"""`doctor`: environment and hygiene checks (never content; see `check` for that)."""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import datetime
from pathlib import PurePosixPath

from expnote.db import read_config
from expnote.research.errors import MissingDependency, ResearchError
from expnote.research.frontmatter import import_yaml
from expnote.research.index import (
    INDEX_SCHEMA,
    ensure_index,
    linked_workspaces,
    open_reader,
    rel_prefix,
    trigram_supported,
    walk_project,
)
from expnote.research.profile import read_profile_note
from expnote.research.registry import (
    ProjectContext,
    ProjectEntry,
    ResolvedProject,
    load_registry,
    profile_or_raise,
    revalidate,
    select_entry,
)
from expnote.research.runs import open_workspace
from expnote.research.textkit import nfc
from expnote.workspace import resolve_workspace

LIST_LIMIT = 20
STALE_TEMP_SECONDS = 3600
CODE_EXTS = frozenset({"py", "pyc", "pyo", "sh", "js", "ts", "rs", "c", "cpp", "h"})
CODE_DIRS = frozenset({"__pycache__", "node_modules"})
ILLEGAL_NAME_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
TEMP_NAME = re.compile(r"^\..*expnote.*\.tmp$")


@dataclasses.dataclass
class Check:
    id: str
    status: str  # ok | warn | fail | info
    message: str
    remediation: str | None = None
    items: list[str] = dataclasses.field(default_factory=list)
    # Additive, locale-neutral Web UI metadata (see `as_dict`): an optional
    # catalog key + params so the GUI can render this check in en/zh without
    # reparsing `message`. CLI output and the existing fields never change.
    ui: dict | None = None

    def as_dict(self, full: bool) -> dict:
        shown = self.items if full else self.items[:LIST_LIMIT]
        out = {
            "id": self.id,
            "status": self.status,
            "message": self.message,
            "remediation": self.remediation,
            "count": len(self.items),
            "items": shown,
        }
        if self.ui is not None:
            out["ui"] = self.ui
        if len(shown) < len(self.items):
            out["truncated"] = True
        return out


def _ok(
    check_id: str,
    message: str,
    ui_params: dict | None = None,
    ui_key: str | None = None,
) -> Check:
    # Additive Web UI metadata only: `message`/`remediation` (and therefore
    # every CLI rendering) stay byte-identical; the GUI localizes from `ui`.
    check = Check(check_id, "ok", message)
    check.ui = {
        "message": {
            "key": ui_key or f"core.diag.doctor.{check_id}.ok",
            "params": dict(ui_params or {}),
        }
    }
    return check


def _list_check(
    check_id: str,
    items: list[str],
    ok_message: str,
    warn_message: str,
    remediation: str,
    status: str = "warn",
    ui_params: dict | None = None,
) -> Check:
    if not items:
        check = _ok(check_id, ok_message)
        check.ui = {
            "message": {
                "key": f"core.diag.doctor.{check_id}.ok",
                "params": dict(ui_params or {}),
            }
        }
        return check
    return Check(
        check_id,
        status,
        f"{len(items)} {warn_message}",
        remediation,
        items,
        ui={
            "message": {
                "key": f"core.diag.doctor.{check_id}",
                "params": {"count": len(items), **(ui_params or {})},
            }
        },
    )


def doctor_data(checks: list[Check], full: bool = False) -> dict:
    """The `doctor` data block: every check plus a status summary."""
    summary = {
        s: sum(1 for c in checks if c.status == s)
        for s in ("ok", "warn", "fail", "info")
    }
    return {"checks": [c.as_dict(full) for c in checks], "summary": summary}


def pending_changes(context: ProjectContext) -> int | None:
    """Files that differ from the index by (size, mtime), without writing anything."""
    try:
        conn = open_reader(context.resolved.index_id)
    except ResearchError:
        return None
    try:
        known = {
            rel: (size, mtime)
            for rel, size, mtime in conn.execute(
                "SELECT rel, size, mtime_ns FROM files"
            )
        }
    finally:
        conn.close()
    entries, _ = walk_project(context)
    walked = {e.rel: (e.size, e.mtime_ns) for e in entries}
    changed = sum(1 for rel, stat in walked.items() if known.get(rel) != stat)
    return changed + sum(1 for rel in known if rel not in walked)


def run_doctor(
    project_id: str | None,
    *,
    refresh: bool = True,
    now: datetime | None = None,
    check_freshness: bool = True,
    health_findings=None,
) -> tuple[list[Check], dict]:
    """(checks, meta). Unreachable vaults are a failed check, not an exception."""
    entry = select_entry(load_registry(), project_id)
    checks: list[Check] = []
    meta: dict = {"project": entry.id, "index": None, "pathNote": None}
    try:
        resolved = revalidate(entry)
    except ResearchError as error:
        checks.append(
            Check("vault-reachable", "fail", error.message, error.remediation)
        )
        return checks, meta
    meta["pathNote"] = resolved.path_note
    checks.append(
        _ok(
            "vault-reachable",
            f"vault root {resolved.vault_root}",
            {"path": str(resolved.vault_root)},
        )
    )
    context = _profile_checks(entry, resolved, checks)
    checks += _environment_checks()
    if context is None:
        return checks, meta
    checks += _workspace_checks(context)
    index_check, stats = _index_checks(context, refresh, checks, check_freshness)
    if stats is not None:
        meta["index"] = stats.meta()
    if index_check:
        checks += _hygiene_checks(context, now or datetime.now().astimezone())
    checks += _todo_store_checks(context)
    detached = _detached_docs_check(context)
    if detached is not None:
        checks.append(detached)
    carried = _carried_docs_check(context)
    if carried is not None:
        checks.append(carried)
    if health_findings is None:
        from expnote.research.discussions import health

        health_findings = health(context)
    checks += [
        Check(
            code,
            "warn",
            f"{where}: {message}",
            "expnote discuss export-store --apply"
            if code == "DISCUSS_TOPIC_EXPORT_LEFTOVER"
            else None,
        )
        for code, where, message in health_findings
    ]
    checks += _decision_store_checks(context)
    return _own_storage(checks) if entry.detached else checks, meta


def _own_storage(checks: list[Check]) -> list[Check]:
    """The same checks of a detached project: its files are in expnote's own
    storage, so no text speaks of a vault (`ui` texts do; `message` is shown)."""
    for check in checks:
        texts = check.message, check.remediation
        check.message, check.remediation = (
            text
            and text.replace("vault root", "project storage").replace(
                "the vault", "the project's storage"
            )
            for text in texts
        )
        if (check.message, check.remediation) != texts:
            check.ui = None
    return checks


def _profile_checks(
    entry: ProjectEntry, resolved: ResolvedProject, checks: list[Check]
) -> ProjectContext | None:
    note = read_profile_note(resolved.profile_note)
    if not note.found:
        checks.append(
            Check("profile-note", "fail", note.problems[0], "expnote new profile")
        )
        return None
    try:
        profile = profile_or_raise(note, entry.id)
    except ResearchError as error:
        checks.append(Check("profile-note", "fail", error.message, None, note.problems))
        return None
    checks.append(
        _ok(
            "profile-note",
            f"profile parsed (project_id {profile.project_id!r})",
            {"projectId": profile.project_id},
        )
    )
    if profile.unknown_keys:
        checks.append(
            Check(
                "profile-keys",
                "warn",
                f"{len(profile.unknown_keys)} profile key(s) the tool does not know",
                "check spelling in the profile note",
                list(profile.unknown_keys),
            )
        )
    return ProjectContext(resolved, profile, note.sha256 or "")


def _environment_checks() -> list[Check]:
    checks = []
    try:
        import_yaml()
        checks.append(_ok("pyyaml", "PyYAML is installed"))
    except MissingDependency as error:
        checks.append(Check("pyyaml", "fail", error.message, error.remediation))
    if trigram_supported():
        checks.append(
            _ok("fts-trigram", "SQLite FTS5 trigram tokenizer available")
        )
    else:
        checks.append(
            Check(
                "fts-trigram",
                "warn",
                "ENV_FTS_TRIGRAM_MISSING: search degrades to LIKE",
                "use SQLite >= 3.34",
            )
        )
    return checks


def _workspace_checks(context: ProjectContext) -> list[Check]:
    names = linked_workspaces(context)
    if not names:
        return [Check("workspaces", "info", "no workspace linked to this project")]
    problems = []
    for name in names:
        try:
            open_workspace(name)[0].close()
        except Exception as error:  # noqa: BLE001 - any failure is a finding
            problems.append(f"{name}: {error}")
    return [
        _list_check(
            "workspaces",
            problems,
            f"{len(names)} linked workspace database(s) readable",
            "linked workspace(s) not readable",
            "expnote workspace list; fix the path or re-run import",
            ui_params={"count": len(names)},
        )
    ]


def _index_checks(
    context: ProjectContext,
    refresh: bool,
    checks: list[Check],
    check_freshness: bool = True,
) -> tuple[bool, object | None]:
    from expnote.research.index import _meta_get

    stats = None
    try:
        if refresh:
            reader = ensure_index(context)
            stats = reader.stats
        else:
            reader = ensure_index(context, refresh=False)
            if check_freshness:  # walking the vault is what costs on slow mounts
                pending = pending_changes(context)
                checks.append(
                    _ok("index-fresh", "index is current")
                    if not pending
                    else Check(
                        "index-fresh",
                        "warn",
                        f"{pending} file(s) changed since the last build",
                        "expnote reindex",
                    )
                )
    except ResearchError as error:
        checks.append(Check("index", "fail", error.message, error.remediation))
        return False, None
    try:
        recorded = _meta_get(reader.conn, f"profile_sha256:{context.entry.id}")
        built_at = _meta_get(reader.conn, "built_at")
    finally:
        reader.conn.close()
    checks.append(
        _ok(
            "index",
            f"index schema {INDEX_SCHEMA}, built {built_at}",
            {"schema": INDEX_SCHEMA, "builtAt": built_at},
        )
    )
    if recorded != context.profile_sha256:
        checks.append(
            Check(
                "profile-sha",
                "warn",
                "profile note changed since the index was built",
                "expnote reindex",
            )
        )
    else:
        checks.append(_ok("profile-sha", "profile sha256 matches the index"))
    if stats is not None:
        checks.append(
            _ok(
                "index-fresh",
                f"refreshed now: {stats.files_changed} file(s) changed, "
                f"{stats.elapsed_ms} ms",
                {"changed": stats.files_changed, "elapsed": stats.elapsed_ms},
                ui_key="core.diag.doctor.index-fresh.refreshed",
            )
        )
    return True, stats


def detached_overview_docs(context) -> list[dict]:
    """Registered Overview docs whose `file_key` path no longer exists.

    Each entry: {docId, docKind, fileKey, annotations (their addresses),
    annotationIds (internal)}. Discussion docs are never listed here: a
    missing discussion file is `health`'s concern, not a detached Overview
    doc. Read-only; a store that cannot be opened lists nothing."""
    from expnote.research import annotation_address
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.discussions import OVERVIEW_DOC_KINDS
    from expnote.research.storage_paths import file_path

    try:
        store_context = AnnotationStore.open_for_preview(context.entry.id)
    except Exception:  # noqa: BLE001 - a broken store is another check's finding
        return []
    out = []
    with store_context as store:
        docs = store.rows("discussion_docs")
        anns = store.rows("annotations")
        for doc in docs:
            if doc.get("doc_kind") not in OVERVIEW_DOC_KINDS:
                continue
            if doc.get("carrier") == "sqlite":
                continue  # its text is in the store: there is no file to lose
            try:
                path = file_path(context.resolved, doc["file_key"])
                exists = path.is_file()
            except Exception:  # noqa: BLE001 - an unresolvable key is detached
                exists = False
            if not exists and not str(doc["file_key"]).startswith("@"):
                # Legacy rows registered with a bare vault-relative path
                # (before storage_paths.file_key standardisation):
                # resolve against the vault root before calling the
                # document detached.
                legacy = context.resolved.vault_root / doc["file_key"]
                exists = legacy.is_file() and legacy.resolve().is_relative_to(
                    context.resolved.vault_root.resolve()
                )
            if exists:
                continue
            mine = sorted(
                (a for a in anns if a.get("doc_id") == doc["doc_id"]),
                key=lambda a: a.get("number") or 0,
            )
            out.append(
                {
                    "docId": doc["doc_id"],
                    "docKind": doc.get("doc_kind"),
                    "fileKey": doc.get("file_key"),
                    "annotations": [
                        annotation_address.render_address(
                            a["scope_kind"], a["scope_id"], int(a["local_no"])
                        )
                        if a.get("local_no") is not None
                        else a.get("id")
                        for a in mine
                    ],
                    "annotationIds": [a.get("id") for a in mine],
                }
            )
    return sorted(out, key=lambda d: d["docId"])


def _detached_docs_check(context) -> Check | None:
    """`DOC_DETACHED`: a registered Overview doc whose file is gone, with
    the annotations still on it. Absent (no check) when nothing detached."""
    detached = detached_overview_docs(context)
    if not detached:
        return None
    items = [
        f"{d['docId']} ({d['docKind']}) {d['fileKey']}: "
        + (", ".join(d["annotations"]) if d["annotations"] else "no annotations")
        for d in detached
    ]
    return Check(
        "DOC_DETACHED",
        "warn",
        f"{len(detached)} registered Overview document(s) no longer exist "
        "at their file path (detached)",
        "restore the note at its path, or re-register it from its new path; "
        "its annotations stay on the registered document until then",
        items,
    )


def _carried_docs_check(context) -> Check | None:
    """`DOC_STORE_DAMAGED`: a SQLite-carried document whose current text, or any
    recorded version's (or amendment's) text, is missing from `doc_texts` or no
    longer hashes to its key. None when the store has no carried document or
    all verify."""
    import hashlib

    from expnote.research.carriers import readonly_conn

    problems: list[str] = []
    try:
        with readonly_conn(context.entry.id) as conn:
            if conn is None:
                return None
            docs = conn.execute(
                "SELECT doc_id, current_sha256 FROM discussion_docs "
                "WHERE carrier='sqlite' AND topic_id IS NULL ORDER BY doc_id"
            ).fetchall()
            if not docs:
                return None
            amended = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='doc_version_amends'"
            ).fetchone()
            for doc_id, current in docs:
                shas = {current} | {
                    r[0]
                    for r in conn.execute(
                        "SELECT sha256 FROM doc_versions WHERE doc_id=?", (doc_id,)
                    )
                }
                if amended:  # and the text of each amendment of a version
                    shas |= {
                        r[0]
                        for r in conn.execute(
                            "SELECT sha256 FROM doc_version_amends WHERE doc_id=?",
                            (doc_id,),
                        )
                    }
                for sha in sorted(shas):
                    row = conn.execute(
                        "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
                    ).fetchone()
                    if row is None:
                        problems.append(f"{doc_id}: text {sha[:12]} is missing")
                    elif hashlib.sha256(bytes(row[0])).hexdigest() != sha:
                        problems.append(
                            f"{doc_id}: text {sha[:12]} does not hash to it"
                        )
    except ResearchError as error:
        return Check("DOC_STORE_DAMAGED", "warn", error.message, error.remediation)
    except Exception as error:  # noqa: BLE001 - an unreadable store is a finding
        return Check("DOC_STORE_DAMAGED", "fail", f"cannot verify documents: {error}")
    if not problems:
        return None
    return Check(
        "DOC_STORE_DAMAGED",
        "fail",
        f"{len(problems)} stored document text(s) are missing or damaged",
        "restore annotations.sqlite from a backup (`expnote project carrier "
        "--restore`, or a `.bak` file beside the store)",
        problems,
    )


def _decision_store_checks(context: ProjectContext) -> list[Check]:
    """The decision store: where it is, how many rows, and is the export current."""
    from expnote.research.decision_export import export_state
    from expnote.research.writeback import WriteContext

    target = context.resolved.material_dir / context.profile.decision_export
    try:
        state = export_state(
            context.entry.id, WriteContext.for_project(context), target
        )
    except ResearchError as error:
        return [Check("decision-store", "fail", error.message, error.remediation)]
    if not state["exists"]:
        return [
            Check(
                "decision-store",
                "info",
                "no decision store yet (created by the first `decision new` or "
                "`migrate apply --step decisions`)",
            )
        ]
    where = f"{state['rows']} decision(s) in {state['store']}"
    if state["status"] == "in-sync":
        return [
            _ok(
                "decision-store",
                f"{where}; export {target.name} is current",
                {
                    "count": state["rows"],
                    "store": state["store"],
                    "export": target.name,
                },
            )
        ]
    message = {
        "diverged": f"{where}; {target.name} was changed outside expnote",
        "missing": f"{where}; {target.name} does not exist yet",
        "stale": f"{where}; {target.name} is behind the store",
    }[state["status"]]
    remediation = (
        "inspect it, then `expnote decision export --apply --force`"
        if state["status"] == "diverged"
        else "expnote decision export --apply"
    )
    code = f"EXPORT_{state['status'].upper()}"
    return [Check("decision-store", "warn", f"{code}: {message}", remediation)]


def _todo_store_checks(context: ProjectContext) -> list[Check]:
    """The manual TODO store: rows and export, or an old TODO file left to migrate."""
    from expnote.research.todo_export import export_state
    from expnote.research.todo_writes import NOT_MIGRATED_REMEDIATION
    from expnote.research.writeback import WriteContext

    target = context.resolved.material_dir / context.profile.todo_export
    try:
        state = export_state(
            context.entry.id, WriteContext.for_project(context), target
        )
    except ResearchError as error:
        return [Check("todo-store", "fail", error.message, error.remediation)]
    if not state["exists"]:
        old = context.profile.todo_file
        old_path = context.resolved.project_dir / old if old else None
        if old_path is not None and old_path.is_file():
            from expnote.research.extract import parse_todo_lines

            if parse_todo_lines(old_path.read_text(encoding="utf-8")):
                return [
                    Check(
                        "todo-store",
                        "warn",
                        f"TODO_NOT_MIGRATED: manual TODOs are still in {old_path.name}",
                        NOT_MIGRATED_REMEDIATION,
                    )
                ]
        return [
            Check(
                "todo-store",
                "info",
                "no TODO store yet (created by the first `todo add`)",
            )
        ]
    where = f"{state['rows']} TODO(s) in {state['store']}"
    if state["status"] == "in-sync":
        return [
            _ok(
                "todo-store",
                f"{where}; export {target.name} is current",
                {
                    "count": state["rows"],
                    "store": state["store"],
                    "export": target.name,
                },
            )
        ]
    message = {
        "diverged": f"{where}; {target.name} was changed outside expnote",
        "missing": f"{where}; {target.name} does not exist yet",
        "stale": f"{where}; {target.name} is behind the store",
    }[state["status"]]
    remediation = (
        "inspect it, then `expnote todo export --apply --force`"
        if state["status"] == "diverged"
        else "expnote todo export --apply"
    )
    code = f"EXPORT_{state['status'].upper()}"
    return [Check("todo-store", "warn", f"{code}: {message}", remediation)]


def _external_stale_temps(context: ProjectContext) -> list[str]:
    """Stale temp files in the project's external discussions root, if any."""
    from expnote.research.writeback import stale_temp_files

    root = context.resolved.discussions_dir
    if root is None or not root.is_dir():
        return []
    return [context.resolved.logical_path(p) for p in stale_temp_files(root)]


def _hygiene_checks(context: ProjectContext, now: datetime) -> list[Check]:
    profile = context.profile
    prefix = rel_prefix(context)
    conn = open_reader(context.resolved.index_id)
    try:
        files = conn.execute(
            "SELECT rel, kind, mtime_ns, is_conflict FROM files ORDER BY nrel"
        ).fetchall()
        pruned = json.loads(
            conn.execute("SELECT value FROM meta WHERE key='pruned_dirs'").fetchone()[0]
        )
        plan_rows = conn.execute(
            "SELECT f.rel, n.entity_id FROM notes n JOIN files f ON f.id = n.file_id "
            "WHERE n.type = 'plan' AND f.is_conflict = 0 "
            "AND substr(f.rel, 1, ?) = ? ORDER BY f.nrel",
            (len(prefix), prefix),
        ).fetchall()
        marker_hits: list[str] = []
        for marker in profile.forbidden_markers:
            marker_hits += [
                r[0]
                for r in conn.execute(
                    "SELECT f.rel FROM notes n JOIN files f ON f.id = n.file_id "
                    "WHERE instr(n.fm_raw || n.body, ?) > 0 "
                    "AND COALESCE(n.type, '') != 'project-profile' "
                    "AND substr(f.rel, 1, ?) = ? ORDER BY f.nrel",
                    (marker, len(prefix), prefix),
                )
            ]
    finally:
        conn.close()
    templates = profile.template_dirs
    marker_hits = [
        rel
        for rel in marker_hits
        if not templates & set(rel[len(prefix) :].split("/")[:-1])
    ]
    now_ns = int(now.timestamp() * 1e9)
    checks = []
    checks.append(
        _list_check(
            "sync-conflicts",
            [r["rel"] for r in files if r["is_conflict"]],
            "no sync-conflict files",
            "sync-conflict file(s) (excluded from the index)",
            "review conflict copies in your editor, merge any changes to keep, "
            "and remove the resolved copies",
        )
    )
    checks.append(
        _list_check(
            "stale-temps",
            [
                r["rel"]
                for r in files
                if TEMP_NAME.match(r["rel"].rsplit("/", 1)[-1])
                and "/expnote-probe/" not in "/" + r["rel"]
                and now_ns - r["mtime_ns"] > STALE_TEMP_SECONDS * 1e9
            ]
            + _external_stale_temps(context),
            "no stale expnote temp files",
            "stale expnote temp file(s) older than 1 hour",
            "delete them (a crashed write left them behind)",
        )
    )
    dot_dirs = [
        p
        for p in pruned
        if p.rsplit("/", 1)[-1].startswith(".")
        and p.rsplit("/", 1)[-1] not in profile.skip_dirs
    ]
    checks.append(
        _list_check(
            "dot-directories",
            dot_dirs,
            "no stray dot-directories",
            "dot-director(ies) in the vault (never indexed; may hold credentials)",
            "delete them or move them out of the vault",
        )
    )
    code = [
        r["rel"]
        for r in files
        if r["kind"] == "attachment"
        and r["rel"].rsplit(".", 1)[-1].lower() in CODE_EXTS
    ] + [p for p in pruned if p.rsplit("/", 1)[-1] in CODE_DIRS]
    checks.append(
        _list_check(
            "code-files",
            sorted(code),
            "no code files in the vault",
            "code file(s)/director(ies) in the vault (the vault is storage only)",
            "move code out of the vault, e.g. into the expnote package",
        )
    )
    checks.append(
        _list_check(
            "status-markers",
            marker_hits,
            "no generated status markers",
            "note(s) carry forbidden generated-block markers",
            "remove the generated block by hand (plan bodies are human-owned)",
        )
    )
    checks.append(_projection_check(context, files))
    checks.append(_generated_notes_check(profile, prefix, files))
    checks.append(_untyped_plans_check(profile, prefix, plan_rows))
    illegal = [
        r["rel"]
        for r in files
        if any(
            ILLEGAL_NAME_CHARS.search(part) or part.endswith((".", " "))
            for part in r["rel"].split("/")
        )
    ]
    checks.append(
        _list_check(
            "windows-filenames",
            illegal,
            "no Windows-illegal file names",
            "file name(s) Windows cannot hold",
            "rename them",
        )
    )
    window = context.entry.quiet_window_seconds
    recent = [
        r["rel"]
        for r in files
        if r["kind"] == "md"
        and r["rel"].startswith(prefix)
        and 0 <= now_ns - r["mtime_ns"] < window * 1e9
    ]
    checks.append(
        _list_check(
            "recently-modified",
            recent,
            f"no note modified in the last {window} s",
            f"note(s) modified within the {window} s quiet window (writes would wait)",
            "wait and retry",
            status="info",
            ui_params={"window": window},
        )
    )
    return checks


def _generated_notes_check(profile, prefix: str, files) -> Check:
    if not profile.generated_notes:
        return Check(
            "generated-notes",
            "info",
            "the profile names no generated notes (forbidden.generated_notes)",
        )
    wanted = {nfc(f"{prefix}{name}") for name in profile.generated_notes}
    return _list_check(
        "generated-notes",
        [r["rel"] for r in files if nfc(r["rel"]) in wanted],
        "no generated notes (e.g. a decision research view) in the vault",
        "generated note(s) in the vault (they go stale; the GUI replaces them)",
        "delete them; browse the same view in the GUI",
    )


def _untyped_plans_check(profile, prefix: str, plan_rows) -> Check:
    if not profile.plan_id_regex:
        return Check(
            "untyped-plans", "info", "the profile has no plan id regex (ids.plan_regex)"
        )
    shape = re.compile(profile.plan_id_regex)
    odd = [
        r["rel"]
        for r in plan_rows
        if not (r["entity_id"] and shape.fullmatch(r["entity_id"]))
        and not profile.template_dirs & set(r["rel"][len(prefix) :].split("/")[:-1])
    ]
    return _list_check(
        "untyped-plans",
        odd,
        "every note with type: plan has a plan id",
        "note(s) with type: plan but no plan id (left out of `plan list`)",
        "give them a plan id (`expnote plan adopt <note> --id <PLAN_ID>`), or "
        "change their type",
    )


def _projection_check(context: ProjectContext, files) -> Check:
    found = []
    vault_root = context.resolved.vault_root.resolve()
    for name in linked_workspaces(context):
        try:
            workspace = resolve_workspace(workspace=name)
            config = read_config(
                workspace.workspace_dir, state_dir=workspace.workspace_dir
            )
        except Exception:  # noqa: BLE001 - unreadable workspace is reported elsewhere
            continue
        root = config.get("obsidian_root") or config.get("root")
        if not root or not str(root).startswith(str(vault_root)):
            continue
        base = PurePosixPath(root).relative_to(str(vault_root)).as_posix()
        for key in ("notes_dir", "docs_dir"):
            rel = config.get(key)
            if not rel:
                continue
            folder = (PurePosixPath(base) / rel).as_posix().lstrip("./")
            count = sum(1 for r in files if r["rel"].startswith(folder + "/"))
            if count:
                found.append(f"{folder} ({count} files, workspace {name})")
    return _list_check(
        "projection-folder",
        sorted(set(found)),
        "no expnote projection folder inside the vault",
        "expnote projection folder(s) inside the vault (generated files)",
        "turn the projection off for the bound workspace, then delete the folder",
    )

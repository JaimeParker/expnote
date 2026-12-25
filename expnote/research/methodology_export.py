"""The export bundle of the methodology store.

`methodology export-dir` stores the bundle's directory in the store's
`meta.export_dir` (never in `projects.toml`); the directory must lie
outside the vault, the project and expnote's own folders, the check
`discuss root` makes. `methodology export` writes the bundle:

    MANIFEST.json            schema version, export time, counts, sha256 of
                             every other file of the bundle
    METHODOLOGY.md           Rulings (four sets), Decisions (three states and
                             the agent's defaults), Questions, Risks, working
                             agreements, glossary
    records.jsonl            every row the new model writes, one object per
                             line, sorted by (table, primary key)
    topics/<topic>/<NN>_<slug>.md          the current version of a document
    topics/<topic>/versions/<NN>_<slug>.v<k>.md   every version
    topics/<topic>/annotations.jsonl       the topic's annotations, replies
                             and batches (with the batch instructions)
    archive/archive.jsonl    every row of the old tables, in the format
                             `annotation_export.export_bytes` writes, drafts
                             and the `sqlite_sequence` marks included

A round the user closes writes the bundle once, after the close commits
(11.2): `methodology round close`, `discuss round close`, a `respond` file
with `round: {close: true, quote|choice}` and the page's close button. An
unset directory is a WARN `EXPORT_DIR_UNSET`, a bundle that cannot be written
a WARN `EXPORT_FAILED`; the close stands either way, and
`methodology export --apply` writes the bundle afterwards.

`methodology restore-export DIR` verifies the manifest and every checksum
before it touches SQLite, refuses a target store that holds rows, and loads
the bundle into the target database under an exclusive SQLite lock, so a
connection already holding the store sees the restored rows instead of a
file swapped out from under it. Export, restore into an empty store, export
again gives the same bytes (§13, C11).

Every file is written to a `.tmp` sibling, fsync'd and renamed; stale files of
an earlier export under `topics/` are removed, so the bundle mirrors the store
exactly. A bundle is written and read without following a symlink anywhere
along its own paths, one export at a time per destination (a `flock` beside
the bundle). expnote never runs git: the user commits and pushes the bundle.

The bundle is written for an adopted project; before adoption it holds the
old rows alone (the archive file) and no methodology records.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import functools
import hashlib
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from expnote.research import annotation_export, discuss_cli
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    INSTRUCTIONS_SINCE,
    SCHEMA_VERSION,
    TABLES,
    V13_SEEDED_TABLES,
    AnnotationStore,
    effective_sha,
    migrated_copy,
    seed_workflow_exemptions,
    store_path,
)
from expnote.research.commands import JsonOption, ProjectOption
from expnote.research.discuss_cli import discuss_app, run_command
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project, user_vault_roots
from expnote.research.writeback import WriteContext, _append_audit, write_lock
from expnote.workspace import config_home, data_home

EXPORT_DIR_META = "export_dir"
MANIFEST_FILE = "MANIFEST.json"
METHODOLOGY_FILE = "METHODOLOGY.md"
RECORDS_FILE = "records.jsonl"
TOPICS_DIR = "topics"
VERSIONS_DIR = "versions"
ANNOTATIONS_FILE = "annotations.jsonl"
ARCHIVE_FILE = "archive/archive.jsonl"
TEMP_SUFFIX = ".tmp"
# One export at a time per destination: the flock taken before the store is
# read and held until the manifest is published. It lives beside the bundle,
# outside the files the manifest names.
LOCK_FILE = ".expnote-export.lock"
# A bundle may be a Git checkout root; the files git keeps are not the
# bundle's, so the inventory ignores them.
VCS_DIR = ".git"
# The paths the bundle owns: every other entry of the directory is ignored by
# the inventory, and a symlink anywhere along one of them is refused.
OWNED_PATHS = (MANIFEST_FILE, METHODOLOGY_FILE, RECORDS_FILE, TOPICS_DIR, "archive")

# The old tables whose v13 columns are not in `archive/archive.jsonl`
# (`annotation_export` writes the old shape); `records.jsonl` carries the
# whole rows and the restore writes those two columns back.
LEGACY_EXTRA = ("glossary_terms", "discussion_rounds")
# Where a restored row goes: the records first (so the old tables' insert
# triggers find them), then the user's words, then the old tables themselves,
# then the rows that name them. A Decision's `chosen` option and the option
# both name each other; the Decision goes in without it and is updated after.
# The Blueprint snapshot tables need their own restore: snapshot child rows
# accept INSERT only while their version is still `proposed`, and a version
# row moves from `proposed` in one transition. `_restore_blueprint_snapshots`
# loads each version as proposed, inserts its children, then moves it to its
# final status (non-proposed versions first, the waiting proposal last).
BLUEPRINT_CHILD_ORDER = (
    "blueprint_phases",
    "blueprint_parts",
    "blueprint_steps",
    "blueprint_step_phases",
    "blueprint_step_records",
    "blueprint_record_groups",
    "blueprint_record_titles",
)
BLUEPRINT_SNAPSHOT_TABLES = ("blueprint_versions", *BLUEPRINT_CHILD_ORDER)
RESTORE_ORDER = (
    "rulings",
    "ruling_texts",
    "method_decisions",
    "decision_options",
    "decision_answers",
    "questions",
    "findings",
    "risks",
    "source_refs",
    "working_agreements",
    "batch_actions",
    "batch_instructions",
    "adoptions",
    "archive_marks",
    "record_aliases",
    "doc_texts",
    "record_events",
    "review_marks",
    "links",
    # The Methodology Blueprint (v21): versions first (their self
    # references are deferred by `_load`), then the snapshot rows, hints
    # and comments. All name records/user_words already loaded above.
    "blueprint_versions",
    "blueprint_phases",
    "blueprint_parts",
    "blueprint_steps",
    "blueprint_step_phases",
    "blueprint_step_records",
    "blueprint_record_groups",
    "blueprint_record_titles",
    "blueprint_step_hints",
    "blueprint_comments",
    # After the legacy rows: a supplement names two document versions the
    # archive restore has just loaded (v19; also in `_record_tables()`).
    "doc_supplements",
    "doc_attachments",
)
# Schema version is in the manifest. Local export signatures are tied to
# files on the exporting machine. Every other meta key travels with the rows.
META_OF_OPEN = ("schema_version", INSTRUCTIONS_SINCE)
LOCAL_META = frozenset(("schema_version", "export_sha256"))
LOCAL_META_PREFIXES = ("promote_sha256:",)
# Sort keys of the topics' annotations files. The workflow tables ride
# with the annotation they name, between its replies and its batch.
WORKFLOW_TABLES = annotation_export.WORKFLOW_TABLES
NOTES_TABLES = (
    "annotations",
    "annotation_replies",
    *WORKFLOW_TABLES,
    "review_batches",
)

RULING_SETS = ms.RULING_SETS
RULING_SET_TITLES = {
    "subject": "Research subject",
    "constraints": "Hard constraints",
    "main-line": "Main line and rejected routes",
    "evaluation": "Evaluation principles",
}
ENTITY_IDENTITIES = (
    "round",
    "topic",
    "doc",
    "version",
    "annotation",
    "batch",
    "reply",
    "cursor",
)


# ---- errors and small helpers --------------------------------------------------------


def _usage(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _conflict(message, remediation=None, code="CONFLICT"):
    return ResearchError(code, message, exit_code=5, remediation=remediation)


def _bundle_invalid(message):
    return ResearchError(
        "BUNDLE_INVALID", message, exit_code=5,
        remediation="use an intact bundle from expnote methodology export",
    )


def _restore_invalid(message):
    return ResearchError(
        "RESTORE_INVALID", message, exit_code=5,
        remediation="repair the reported issue in the source store, then run "
        "expnote methodology export again and restore the new bundle",
    )


def unset():
    return ResearchError(
        "EXPORT_DIR_UNSET",
        "no export directory is set",
        exit_code=5,
        remediation="expnote methodology export-dir --set <dir> --apply "
        "(outside the vault), or pass --dest <dir>",
    )


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inline(text) -> str:
    """One line of `text`, its words unchanged (whitespace runs collapsed)."""
    return " ".join(str(text or "").split())


def _exported_at(value) -> str:
    """The bundle's timestamp: the given one (tests replay an export), else the
    current UTC time in seconds."""
    if value is None:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise _usage("--exported-at is an ISO timestamp")
    return value.strip()


def _safe_name(value, what) -> str:
    name = str(value or "")
    if (
        not name
        or name in (".", "..")
        or "/" in name
        or "\\" in name
        or "\x00" in name
    ):
        raise _conflict(
            f"{what} {name!r} cannot name a bundle directory or file",
            code="BUNDLE_UNSAFE_NAME",
        )
    return name


def _outside(context, directory) -> Path:
    """`directory` as an absolute path outside the vault, the project, expnote's
    config and data folders (the check `discuss root` makes)."""
    path = Path(str(directory)).expanduser()
    if not path.is_absolute():
        raise _usage(
            f"the export directory must be an absolute path: {directory}",
            "pass the full path, e.g. /home/me/research/methodology-export",
        )
    real = Path(os.path.realpath(path))
    resolved = context.resolved
    forbidden = [Path(r) for r in user_vault_roots(resolved.entry)] + [
        resolved.project_dir,
        data_home(),
        config_home(),
    ]
    for root in forbidden:
        root_real = Path(os.path.realpath(root))
        if real.is_relative_to(root_real) or root_real.is_relative_to(real):
            raise ResearchError(
                "USAGE_PATH_INSIDE_VAULT",
                f"{path} overlaps {root}; the export directory must lie outside "
                "the vault, the project and expnote's own folders",
                exit_code=2,
                remediation="choose a directory outside the vault, e.g. a private "
                "research repository",
            )
    if real.exists() and not real.is_dir():
        raise _usage(
            f"{path} is not a directory",
            "pass a directory (it is created when missing)",
            code="USAGE_NOT_A_DIRECTORY",
        )
    return real


def export_dir(store) -> str | None:
    """The configured export directory, or None."""
    return store.meta_get(EXPORT_DIR_META)


def _checked_dir(store, context, dest=None) -> Path:
    """The bundle's directory: --dest, else `meta.export_dir`; checked."""
    if dest is not None:
        return _outside(context, dest)
    configured = export_dir(store)
    if configured is None:
        raise unset()
    return _outside(context, configured)


# ---- the bundle's files --------------------------------------------------------------


def _topic_ids(store) -> list[str]:
    return [
        r[0]
        for r in store.conn.execute(
            "SELECT topic_id FROM discussion_topics ORDER BY topic_id"
        )
    ]


def _documents(store) -> list[dict]:
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM discussion_docs ORDER BY topic_id, seq, sub_seq"
        )
    ]


def _versions(store, doc_id) -> list[dict]:
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM doc_versions WHERE doc_id=? ORDER BY version_seq",
            (doc_id,),
        )
    ]


def _doc_stem(doc) -> str:
    """`NN_slug` (`17-1_slug` for a sub-sequence), as the bundle names it."""
    from expnote.research.discussions import seq_label

    return f"{seq_label(doc)}_{_safe_name(doc['slug'], 'a document slug')}"


def _doc_name(doc) -> str:
    """`<NN>_<slug>.md`: the current version of a document."""
    return f"{_doc_stem(doc)}.md"


def _version_name(doc, version_seq) -> str:
    """`<NN>_<slug>.v<k>.md`: one historical version."""
    return f"{_doc_stem(doc)}.v{int(version_seq)}.md"


def _doc_bytes(store, context, sha, doc_id) -> bytes:
    """The exact bytes of a version: `doc_texts`, else `revisions/<sha>.md`.

    Never decoded: a BOM or any other byte is part of the document, and the
    sha256 the store keeps is the sha256 of these bytes.
    """
    from expnote.research import discussions

    try:
        raw = discussions._stored_body(store, sha)
        if raw is not None:
            return raw
        from expnote.research.writeback import project_state_dir

        raw = (
            project_state_dir(context.entry.id) / "revisions" / f"{sha}.md"
        ).read_bytes()
    except (ResearchError, OSError) as error:
        raise _conflict(
            f"{doc_id} has no stored text for version {str(sha)[:12]}",
            code="DOC_TEXTS_MISSING",
        ) from error
    if _digest(raw) != sha:
        raise _conflict(
            f"{doc_id} version {str(sha)[:12]} does not match its sha256",
            code="DOC_TEXTS_MISSING",
        )
    return raw


def _topic_files(store, context) -> dict[str, bytes]:
    """Every topic file: the current version, all versions, the annotations."""
    files: dict[str, bytes] = {}
    for doc in _documents(store):
        if doc["topic_id"] is None:
            # Overview docs (plan/evidence/result/analysis) are not topic
            # files; they ride in archive.jsonl / records.jsonl.
            continue
        topic = _safe_name(doc["topic_id"], "a topic id")
        files[f"{TOPICS_DIR}/{topic}/{_doc_name(doc)}"] = _doc_bytes(
            store, context, doc["current_sha256"], doc["doc_id"]
        )
        for version in _versions(store, doc["doc_id"]):
            relative = (
                f"{TOPICS_DIR}/{topic}/{VERSIONS_DIR}/"
                f"{_version_name(doc, version['version_seq'])}"
            )
            # A version reads as its latest amendment left it.
            sha = effective_sha(store.conn, doc["doc_id"], version["version_seq"])
            files[relative] = _doc_bytes(store, context, sha, doc["doc_id"])
    for topic, data in _annotations_files(store).items():
        files[f"{TOPICS_DIR}/{_safe_name(topic, 'a topic id')}/"
              f"{ANNOTATIONS_FILE}"] = data
    return files


def _archive_rows(store, *, include_drafts=False) -> list[dict]:
    """Every row of the old tables, as `annotation_export` writes them."""
    data = annotation_export.export_bytes(
        store, include_drafts=include_drafts, exclude_overview=True
    )
    return [
        json.loads(line) for line in data.decode("utf-8").split("\n") if line.strip()
    ]


def _annotations_files(store) -> dict[str, bytes]:
    """Per topic: its annotations, replies and batches, sorted deterministically.

    A row of the old tables that belongs to a topic through its document, its
    annotation or the batch it names; the batch instructions come from the
    new model's `batch_instructions`. Drafts are carried (the bundle is the
    whole store, not the published-only backup).
    """
    rows = _archive_rows(store, include_drafts=True)
    out: dict[str, list[dict]] = {}
    for topic in _topic_ids(store):
        docs = {
            r["doc_id"]
            for r in rows
            if r.get("recordType") == "discussion_docs" and r.get("topic_id") == topic
        }
        anns = {
            r["id"]
            for r in rows
            if r.get("recordType") == "annotations" and r.get("topic_id") == topic
        }
        batches = {
            r["batch_id"]
            for r in rows
            if r.get("recordType") == "review_batches" and r.get("doc_id") in docs
        }
        picked = []
        for row in rows:
            kind = row.get("recordType")
            if kind == "annotations" and row.get("topic_id") == topic:
                picked.append(row)
            elif kind == "annotation_replies" and row.get("annotation_id") in anns:
                picked.append(row)
            elif kind in WORKFLOW_TABLES and row.get("annotation_id") in anns:
                picked.append(row)
            elif kind == "review_batches" and row.get("doc_id") in docs:
                picked.append(row)
        for instruction in store.conn.execute(
            "SELECT * FROM batch_instructions ORDER BY batch_id"
        ):
            row = dict(instruction)
            if row["batch_id"] in batches:
                picked.append({"recordType": "batch_instructions", **row})
        order = {name: index for index, name in enumerate(NOTES_TABLES)}
        picked.sort(
            key=lambda r: (
                order.get(r.get("recordType"), len(NOTES_TABLES)),
                _row_key(r, _legacy_keys(r)),
            )
        )
        out[topic] = picked
    return {
        topic: "".join(_json_line(row) for row in picked).encode("utf-8")
        for topic, picked in out.items()
    }


def _row_key(row: dict, keys) -> tuple:
    return tuple(str(row.get(key, "")) for key in keys)


def _legacy_keys(row: dict) -> tuple:
    """The primary key of a row of the old tables, by its record type."""
    from expnote.research.annotation_store import KEYS

    table = row.get("recordType")
    if table == "batch_instructions":
        return ("batch_id", "action_key")
    key = KEYS.get(table)
    return (key,) if key else tuple(sorted(row))


def _json_line(row: dict) -> str:
    """One JSONL line: U+2028/U+2029 are escaped, so a reader splitting on
    lines never splits a row on a character inside it. The text a reader gets
    back is the same."""
    text = json.dumps(row, ensure_ascii=False, sort_keys=True)
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text + "\n"


def _body_value(value):
    """The bytes of a document version as JSON: the exact text when it is
    UTF-8 (a BOM kept in the string, never stripped), else base64."""
    raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"base64": base64.b64encode(raw).decode("ascii")}


def _body_bytes(value) -> bytes:
    """The bytes a `records.jsonl` `doc_texts.body` carries (the inverse of
    `_body_value`)."""
    if isinstance(value, dict):
        if set(value) != {"base64"} or not isinstance(value["base64"], str):
            raise _bundle_invalid('a doc_texts body carries text or {"base64": ...}')
        try:
            return base64.b64decode(value["base64"], validate=True)
        except (ValueError, TypeError) as error:
            raise _bundle_invalid(f"a doc_texts body is not base64: {error}") from None
    if isinstance(value, str):
        return value.encode("utf-8")
    raise _bundle_invalid('a doc_texts body is text or {"base64": ...}')


def _missing_texts(store, context, scope) -> list[dict]:
    """The `doc_texts` rows the store lacks but `revisions/<sha>.md` holds: a
    version published before the store kept its text."""
    found = []
    for row in store.conn.execute(
        "SELECT v.sha256 AS sha256, min(v.created_at) AS stored_at "
        "FROM doc_versions v WHERE NOT EXISTS "
        "(SELECT 1 FROM doc_texts t WHERE t.sha256=v.sha256) "
        "GROUP BY v.sha256 ORDER BY v.sha256"
    ):
        sha = row["sha256"]
        if sha in scope.shas:
            continue
        raw = _doc_bytes(store, context, sha, "a document version")
        found.append(
            {
                "sha256": sha,
                "body": _body_value(raw),
                "size": len(raw),
                "stored_at": row["stored_at"],
            }
        )
    return found


def _records_rows(store, context) -> list[dict]:
    """Every row `records.jsonl` carries, each with the table it belongs to."""
    rows: list[dict] = []
    # Overview and Runs documents (no topic) and their annotations are not
    # methodology content (R7), and `document_capabilities` is the user's own
    # switch: neither travels in a bundle.
    scope = annotation_export.OverviewScope(store)
    for table in _record_tables():
        keys = _schema()[table][0]
        order = ",".join(keys)
        for row in store.conn.execute(f"SELECT * FROM {table} ORDER BY {order}"):
            values = dict(row)
            if scope.owns(table, values):
                continue
            if table == "doc_texts":
                values["body"] = _body_value(values["body"])
            rows.append({"table": table, **values})
    rows.extend(
        {"table": "doc_texts", **row}
        for row in _missing_texts(store, context, scope)
    )
    for row in store.conn.execute("SELECT * FROM meta ORDER BY key"):
        key = row["key"]
        if key == annotation_export.CAPABILITIES_META:
            continue
        if (
            key not in LOCAL_META
            and not key.startswith(LOCAL_META_PREFIXES)
            and not key.split(":", 1)[0].endswith("_export_sha256")
        ):
            rows.append({"table": "meta", "key": key, "value": row["value"]})
    rows.sort(key=lambda r: (r["table"], _row_key(r, _schema()[r["table"]][0])))
    return rows


def _records_bytes(store, context) -> bytes:
    return "".join(_json_line(row) for row in _records_rows(store, context)).encode(
        "utf-8"
    )


def _counts(store) -> dict:
    """Rows per table, and per kind of record."""
    scope = annotation_export.OverviewScope(store)
    tables = {}
    for table in _record_tables():
        tables[table] = sum(
            1
            for row in store.conn.execute(f"SELECT * FROM {table}")
            if not scope.owns(table, dict(row))
        )
    if "doc_texts" in tables:
        # The bundle also carries a version's text the store keeps only as a
        # revision file.
        tables["doc_texts"] = sum(
            1
            for (sha,) in store.conn.execute(
                "SELECT sha256 FROM doc_texts UNION SELECT sha256 FROM doc_versions"
            )
            if sha not in scope.shas
        )
    kinds: dict[str, int] = {}
    for rec_id, kind in store.conn.execute(
        "SELECT rec_id, kind FROM records ORDER BY kind, rec_id"
    ):
        if rec_id in scope.records:
            continue
        kinds[kind] = kinds.get(kind, 0) + 1
    topics = _topic_ids(store)
    documents = [d for d in _documents(store) if d["topic_id"] is not None]
    versions = sum(len(_versions(store, doc["doc_id"])) for doc in documents)
    return {
        "topics": len(topics),
        "documents": len(documents),
        "documentVersions": versions,
        "tables": tables,
        "recordsByKind": kinds,
    }


def _manifest(store, files: dict[str, bytes], counts: dict, exported_at: str) -> bytes:
    manifest = {
        "schemaVersion": int(store.meta_get("schema_version") or SCHEMA_VERSION),
        "exportedAt": exported_at,
        "counts": counts,
        "files": {name: _digest(data) for name, data in sorted(files.items())},
    }
    return (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def bundle(store, context) -> tuple[dict[str, bytes], dict]:
    """The bundle's files (MANIFEST.json excluded) and its counts."""
    files = {
        METHODOLOGY_FILE: render_methodology(store).encode("utf-8"),
        RECORDS_FILE: _records_bytes(store, context),
        ARCHIVE_FILE: annotation_export.export_bytes(
            store, include_drafts=True, exclude_overview=True
        ),
    }
    files.update(_topic_files(store, context))
    return files, _counts(store)


# ---- writing -------------------------------------------------------------------------


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _bundle_root(directory, *, create=False) -> Path:
    """The bundle directory itself: a plain directory, never a symlink."""
    path = Path(str(directory)).expanduser()
    if create:
        path.mkdir(parents=True, exist_ok=True)
    try:
        info = os.lstat(path)
    except OSError as error:
        raise _conflict(
            f"the bundle directory {path} cannot be read: {error}",
            code="BUNDLE_UNREADABLE",
        ) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise _conflict(
            f"{path} is not a plain directory; a bundle is written in place, "
            "never through a symlink",
            code="BUNDLE_NOT_REGULAR",
        )
    return path


def _owned_path(root: Path, relative: str, *, kind="file") -> Path:
    """`relative` under `root`; a symlink at any component is refused."""
    current = root
    parts = relative.split("/")
    for index, part in enumerate(parts):
        current = current / part
        last = index == len(parts) - 1
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            # The checked components above are plain; the rest is created.
            return root / relative
        except OSError as error:
            raise _conflict(
                f"{relative} cannot be read: {error}", code="BUNDLE_UNREADABLE"
            ) from None
        if stat.S_ISLNK(info.st_mode):
            raise _conflict(
                f"{relative}: {current.name} is a symlink; a bundle holds "
                "regular files and plain directories only",
                code="BUNDLE_NOT_REGULAR",
            )
        if last:
            wanted = (
                stat.S_ISDIR(info.st_mode)
                if kind == "dir"
                else stat.S_ISREG(info.st_mode)
            )
            what = "a directory" if kind == "dir" else "a regular file"
        else:
            wanted = stat.S_ISDIR(info.st_mode)
            what = "a directory"
        if not wanted:
            raise _conflict(
                f"{relative}: {current.name} is not {what}",
                code="BUNDLE_NOT_REGULAR",
            )
    return current


def _guard_owned(root: Path) -> None:
    """Refuse a symlink anywhere along a bundle-owned path before writing."""
    for name in (MANIFEST_FILE, METHODOLOGY_FILE, RECORDS_FILE):
        _owned_path(root, name)
    for name in (TOPICS_DIR, "archive"):
        _owned_path(root, name, kind="dir")


def _owned_files(root: Path) -> list[str]:
    """Every regular file under `root`, recursively; a symlink, FIFO or other
    special file anywhere below it is refused."""
    out: list[str] = []

    def walk(directory: Path, prefix: str) -> None:
        try:
            with os.scandir(directory) as entries:
                listed = sorted(entries, key=lambda entry: entry.name)
        except OSError as error:
            raise _conflict(
                f"{prefix or '.'} cannot be listed: {error}", code="BUNDLE_UNREADABLE"
            ) from None
        for entry in listed:
            relative = f"{prefix}{entry.name}"
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                raise _conflict(
                    f"{relative} is a symlink; a bundle holds regular files only",
                    code="BUNDLE_NOT_REGULAR",
                )
            if entry.is_dir(follow_symlinks=False):
                walk(Path(entry.path), relative + "/")
            elif stat.S_ISREG(info.st_mode):
                out.append(relative)
            else:
                raise _conflict(
                    f"{relative} is not a regular file", code="BUNDLE_NOT_REGULAR"
                )

    walk(root, "")
    return sorted(out)


def _write_file(root: Path, relative: str, data: bytes) -> None:
    target = _owned_path(root, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + TEMP_SUFFIX)
    try:
        info = os.lstat(temporary)
    except FileNotFoundError:
        info = None
    except OSError as error:
        raise _conflict(
            f"{relative} cannot be written: {error}", code="BUNDLE_UNREADABLE"
        ) from None
    if info is not None and (
        stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)
    ):
        raise _conflict(
            f"{relative}{TEMP_SUFFIX} is not a regular file",
            code="BUNDLE_NOT_REGULAR",
        )
    fd = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644
    )
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)


def _stale(directory: Path, files) -> list[str]:
    """Files of an earlier export under `topics/` that this one does not write."""
    root = directory / TOPICS_DIR
    try:
        info = os.lstat(root)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise _conflict(
            f"{TOPICS_DIR} cannot be read: {error}", code="BUNDLE_UNREADABLE"
        ) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise _conflict(
            f"{TOPICS_DIR} is not a plain directory", code="BUNDLE_NOT_REGULAR"
        )
    return [
        f"{TOPICS_DIR}/{relative}"
        for relative in _owned_files(root)
        if f"{TOPICS_DIR}/{relative}" not in files
    ]


def _prune_empty(root: Path) -> None:
    if not root.is_dir() or os.path.islink(root):
        return
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_symlink() or not path.is_dir():
            continue
        if not any(path.iterdir()):
            path.rmdir()


def write_bundle(directory: Path, files: dict[str, bytes]) -> list[str]:
    """Write every file (each through a `.tmp` sibling), remove stale files
    under `topics/`, and publish MANIFEST.json last. Returns the relative
    paths written."""
    root = _bundle_root(directory, create=True)
    _guard_owned(root)
    written = []
    for name, data in sorted(files.items()):
        if name == MANIFEST_FILE:
            continue
        _write_file(root, name, data)
        written.append(name)
    for relative in _stale(root, set(files)):
        _owned_path(root, relative).unlink(missing_ok=True)
    _prune_empty(root / TOPICS_DIR)
    _write_file(root, MANIFEST_FILE, files[MANIFEST_FILE])
    _fsync_dir(root)
    return [MANIFEST_FILE, *written]


@contextlib.contextmanager
def export_lock(directory):
    """One export at a time per destination: the flock is taken before the
    store is read and held until MANIFEST.json is published."""
    root = _bundle_root(directory, create=True)
    path = root / LOCK_FILE
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    except OSError as error:
        raise _conflict(
            f"{LOCK_FILE} cannot be read: {error}", code="BUNDLE_UNREADABLE"
        ) from None
    if info is not None and (
        stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)
    ):
        raise _conflict(
            f"{LOCK_FILE} is not a regular file", code="BUNDLE_NOT_REGULAR"
        )
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield root
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def plan_export(store, context, *, dest=None, exported_at=None) -> dict:
    """What `export` would write: the directory, the files, the stale ones."""
    directory = _checked_dir(store, context, dest)
    files, counts = bundle(store, context)
    stamp = _exported_at(exported_at)
    files[MANIFEST_FILE] = _manifest(store, files, counts, stamp)
    return {
        "directory": directory,
        "files": files,
        "counts": counts,
        "exportedAt": stamp,
        "removes": _stale(directory, set(files)),
    }


def plan_view(plan: dict, applied: bool) -> dict:
    files = plan["files"]
    return {
        "exportDir": str(plan["directory"]),
        "exportedAt": plan["exportedAt"],
        "files": sorted(files),
        "bytes": sum(
            len(data) for name, data in files.items() if name != MANIFEST_FILE
        ),
        "removes": plan["removes"],
        "counts": plan["counts"],
        "applied": applied,
    }


def apply_export(plan: dict) -> dict:
    written = write_bundle(plan["directory"], plan["files"])
    return {**plan_view(plan, True), "written": written}


def export_result(plan: dict) -> dict:
    """What a round close's response says about the bundle it wrote."""
    result = apply_export(plan)
    return {
        "written": True,
        "exportDir": result["exportDir"],
        "exportedAt": result["exportedAt"],
        "files": result["written"],
        "counts": result["counts"],
        "removes": result["removes"],
    }


def _audit(context, command, payload) -> None:
    with contextlib.suppress(OSError):
        _append_audit(
            WriteContext.for_project(context), {"command": command, **payload}
        )


def after_round_close(context) -> tuple[dict, list[dict]]:
    """Write the bundle after a committed round close (11.2).

    `context` is a ProjectContext, or the project id. Returns the data to merge
    into the command's response and the warnings to add: `EXPORT_DIR_UNSET`
    without a directory, `EXPORT_FAILED` when the bundle cannot be written
    (the project itself included). Neither undoes the close.

    The whole phase is one error boundary: a snapshot the store refuses, bytes
    that are not UTF-8, a serialisation error, a lock or a failed write all
    become `EXPORT_FAILED`, never a failed close.
    """
    try:
        if not hasattr(context, "entry"):
            context = open_project(context)
        with AnnotationStore.open_for_preview(context.entry.id) as probe:
            directory = export_dir(probe)
            if directory is None:
                return (
                    {"export": {"written": False, "reason": "EXPORT_DIR_UNSET"}},
                    [
                        {
                            "code": "EXPORT_DIR_UNSET",
                            "message": "the round is closed and no export "
                            "directory is set; run `expnote methodology export "
                            "--apply` after `export-dir --set`",
                        }
                    ],
                )
            root = _checked_dir(probe, context, dest=directory)
        # Take the database snapshot inside the destination lock so an older
        # snapshot can never publish after a newer one.
        with (
            export_lock(root),
            AnnotationStore.open_for_preview(context.entry.id) as source,
        ):
            store = migrated_copy(source)
            plan = plan_export(store, context, dest=str(root))
            return {"export": export_result(plan)}, []
    except Exception as error:
        return _failed(error)


def _failed(error) -> tuple[dict, list[dict]]:
    return (
        {"export": {"written": False, "error": str(error)}},
        [
            {
                "code": "EXPORT_FAILED",
                "message": f"the round is closed; the export bundle was not "
                f"written: {error}",
            }
        ],
    )


# ---- METHODOLOGY.md ------------------------------------------------------------------


def _words_lines(label: str, row) -> list[str]:
    """The user's words of a `user_words` row, or the standing of migrated
    words. Read through `shown_of` (16 item 61); a migrated standing gets its
    own label and is never shown as the user's own sentence (rule 5.10).

    Only words the user actually gave are blockquoted: the agent's dialog
    question is not the user's sentence, so it stays in the line that names
    what the user chose.
    """
    description, shown = ms.shown_of(row)
    kind = row["kind"]
    if kind == "migrated":
        return [f"- **Migrated standing:** {_inline(row['standing'])}"]
    if kind == "quote":
        lines = [f"- **{label}:**"]
        text = row["quote"] or ""
    elif kind == "choice":
        selected = _selected_labels(row)
        lines = [
            f"- **{label}:** chose {selected} in the dialog "
            f"\"{_inline(row['question'])}\""
        ]
        if description:
            lines.append(f"  - the dialog said: {_inline(description)}")
        text = ""
    else:
        buttons = _selected_labels(row)
        lines = [f"- **{label}:** pressed {buttons} on the page"]
        text = row["quote"] or ""
    if text:
        lines.extend(f"  > {line}" if line else "  >" for line in text.splitlines())
    return lines


def _selected_labels(row) -> str:
    selected = row.get("selected_json")
    try:
        values = json.loads(selected) if selected else []
    except (TypeError, ValueError):
        values = []
    labels = [
        item.get("label") if isinstance(item, dict) else str(item)
        for item in values or []
    ]
    return ", ".join(f'"{label}"' for label in labels if label) or "a button"


def _words_of(store, words_id):
    if words_id is None:
        return None
    return ms.words(store, words_id)


def _links_line(store, rec_id) -> str:
    out = []
    for row in store.conn.execute(
        "SELECT rel, dst FROM links WHERE src=? AND removed_at IS NULL "
        "ORDER BY link_id",
        (rec_id,),
    ):
        out.append(f"{row['rel']} → {row['dst']}")
    return ", ".join(out)


def _sources_line(store, rec_id) -> str:
    """The record's live sources, one entry each: kind, target, version,
    anchor and title."""
    out = []
    for row in ms.sources(store, rec_id):
        parts = [row["kind"], row["target"]]
        if row["version_seq"] is not None:
            parts.append(f"v{row['version_seq']}")
        if row["anchor"]:
            parts.append(f"anchor {_inline(row['anchor'])}")
        if row["title"]:
            parts.append(f"“{_inline(row['title'])}”")
        out.append(" ".join(parts))
    return "; ".join(out)


def _rulings_md(store, settled: bool = False) -> list[str]:
    lines: list[str] = []
    for set_key in RULING_SETS:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT rec_id FROM rulings WHERE set_key=? "
                + ("AND state='in-force' " if settled else "")
                + "ORDER BY rec_id",
                (set_key,),
            )
        ]
        if settled and not rows:
            continue
        lines.extend([f"### {RULING_SET_TITLES[set_key]}", ""])
        if not rows:
            lines.extend(["Nothing recorded in this set.", ""])
            continue
        for row in rows:
            lines.extend(_ruling_lines(store, row["rec_id"], settled))
    return [] if settled and not lines else ["## Rulings", "", *lines]


def _ruling_lines(store, rec_id, settled: bool = False) -> list[str]:
    ruling = ms.ruling(store, rec_id)
    lines = [f"#### {ruling['rec_id']} {_inline(ruling['title'])}", ""]
    lines.append(f"- **State:** {ruling['state']}")
    text = ruling["text"]
    retirement = None
    if ruling["state"] == "retired":
        for version in reversed(ruling["texts"]):
            if version["status"] != "approved":
                continue
            if version["action"] == "retire":
                retirement = version
            else:
                text = version
                break
    if text is not None:
        lines.append(f"- **Text:** {_inline(text['body'])}")
        if text["reason"]:
            lines.append(f"- **Why:** {_inline(text['reason'])}")
        words = _words_of(store, text["decided_words"])
        if words is not None:
            lines.extend(_words_lines("The user's approval", words))
    if retirement is not None:
        lines.append(f"- **Retirement reason:** {_inline(retirement['body'])}")
        words = _words_of(store, retirement["decided_words"])
        if words is not None:
            lines.extend(_words_lines("The user's retirement words", words))
    pending = None if settled else ruling["pending"]
    if pending is not None:
        lines.append(
            f"- **Pending proposal ({pending['action']}, "
            f"{pending['proposed_by']}):** {_inline(pending['body'])}"
        )
        if pending["reason"]:
            lines.append(f"- **Proposed because:** {_inline(pending['reason'])}")
        words = _words_of(store, pending["decided_words"])
        if words is not None:
            lines.extend(_words_lines("The user's words on it", words))
    links = _links_line(store, rec_id)
    if links:
        lines.append(f"- **Links:** {links}")
    lines.append("")
    return lines


def _decision_sections() -> list[tuple[str, str]]:
    return [
        ("open", "Open"),
        ("review", "Under review"),
        ("decided-user", "Decided by the user"),
        ("decided-migrated", "Decided (migrated; not the user's words here)"),
        ("decided-agent", "Decided by the agent under a published method"),
        ("superseded", "Superseded"),
        ("withdrawn", "Withdrawn"),
    ]


def _migrated_standing(store, decision) -> bool:
    """Whether the words behind the current choice are a migrated standing: the
    old record's own label, not words the user gave in this store. A restored
    Decision is read through the answer it was restored to (`choice_answer`)."""
    answer = ms.choice_answer(decision)
    if answer is None:
        return False
    words = _words_of(store, answer["words_id"])
    return words is not None and words["kind"] == "migrated"


def _decision_group(store, decision) -> str:
    if decision["status"] != "decided":
        return decision["status"]
    if decision["decided_by"] == "agent-default":
        return "decided-agent"
    if _migrated_standing(store, decision):
        return "decided-migrated"
    return "decided-user"


def _decisions_md(store, settled: bool = False) -> list[str]:
    lines = ["## Decisions", ""]
    grouped: dict[str, list] = {}
    for row in store.conn.execute(
        "SELECT rec_id FROM method_decisions ORDER BY rec_id"
    ):
        decision = ms.decision(store, row["rec_id"])
        grouped.setdefault(_decision_group(store, decision), []).append(decision)
    for key, title in _decision_sections():
        items = grouped.get(key, [])
        if settled and not key.startswith("decided"):
            continue
        if settled and not items:
            continue
        lines.extend([f"### {title}", ""])
        if not items:
            lines.extend(["No Decision here.", ""])
            continue
        for decision in items:
            lines.extend(_decision_lines(store, decision))
    return [] if settled and len(lines) == 2 else lines


def _decision_lines(store, decision) -> list[str]:
    lines = [f"#### {decision['rec_id']} {_inline(decision['question'])}", ""]
    status = decision["status"]
    by = decision["decided_by"]
    if by and status == "decided" and _migrated_standing(store, decision):
        by = "migration"
    lines.append(f"- **Status:** {status}" + (f" (by {by})" if by else ""))
    if decision["title"] and decision["title"] != decision["question"]:
        lines.append(f"- **Title:** {_inline(decision['title'])}")
    options = []
    for option in decision["options"]:
        mark = " (recommended)" if option["recommended"] else ""
        marker = " — **chosen**" if option["option_id"] == decision["chosen"] else ""
        options.append(
            f"{option['label']}: {_inline(option['text'])}{mark}{marker}"
        )
    if options:
        lines.append("- **Options:** " + "; ".join(options))
    chosen = next(
        (o for o in decision["options"] if o["option_id"] == decision["chosen"]), None
    )
    if chosen is not None:
        lines.append(f"- **Chosen:** {chosen['label']}")
    if decision["reasons"]:
        lines.append(f"- **Reasons:** {_inline(decision['reasons'])}")
    if decision["method_ref"]:
        lines.append(f"- **Method:** {_inline(decision['method_ref'])}")
    if decision["provenance"]:
        lines.append(f"- **Provenance:** {_inline(decision['provenance'])}")
    for mark in decision["review_marks"]:
        lines.append(
            f"- **To re-examine:** {_inline(mark['reason'])} "
            f"(marked by {mark['marked_by']})"
        )
    for answer in decision["answers"]:
        words = _words_of(store, answer["words_id"])
        if words is not None:
            lines.extend(
                _words_lines(f"The user's words ({answer['outcome']})", words)
            )
    sources = _sources_line(store, decision["rec_id"])
    if sources:
        lines.append(f"- **Sources:** {sources}")
    links = _links_line(store, decision["rec_id"])
    if links:
        lines.append(f"- **Links:** {links}")
    lines.append("")
    return lines


def _questions_md(store, settled: bool = False) -> list[str]:
    lines = ["## Questions", ""]
    rows = list(
        store.conn.execute(
            "SELECT * FROM questions "
            + ("WHERE status='answered' " if settled else "")
            + "ORDER BY rec_id"
        )
    )
    if settled and not rows:
        return []
    if not rows:
        lines.extend(["No Question recorded.", ""])
    for row in rows:
        lines.append(f"#### {row['rec_id']}")
        lines.append("")
        lines.append(f"- **Status:** {row['status']}")
        lines.append(f"- **Question:** {_inline(row['text'])}")
        if row["answer"]:
            lines.append(f"- **Answer:** {_inline(row['answer'])}")
        if row["closed_by"]:
            lines.append(f"- **Closed by:** {_inline(row['closed_by'])}")
        sources = _sources_line(store, row["rec_id"])
        if sources:
            lines.append(f"- **Sources:** {sources}")
        links = _links_line(store, row["rec_id"])
        if links:
            lines.append(f"- **Links:** {links}")
        lines.append("")
    return lines


def _risks_md(store) -> list[str]:
    lines = ["## Risks", ""]
    rows = list(store.conn.execute("SELECT * FROM risks ORDER BY rec_id"))
    if not rows:
        lines.extend(["No Risk recorded.", ""])
    for row in rows:
        lines.append(f"#### {row['rec_id']} {_inline(row['statement'])}")
        lines.append("")
        lines.append(f"- **Status:** {row['status']}")
        lines.append(f"- **Fallback:** {_inline(row['fallback'])}")
        if row["status_note"]:
            lines.append(f"- **Note:** {_inline(row['status_note'])}")
        sources = _sources_line(store, row["rec_id"])
        if sources:
            lines.append(f"- **Sources:** {sources}")
        links = _links_line(store, row["rec_id"])
        if links:
            lines.append(f"- **Links:** {links}")
        lines.append("")
    return lines


def _agreements_md(store, settled: bool = False) -> list[str]:
    lines = ["## Working agreements", ""]
    rows = ms.agreements(store, include_retired=not settled)
    if settled:
        rows = [row for row in rows if row["status"] == "agreed"]
        if not rows:
            return []
    if not rows:
        lines.extend(["No working agreement recorded.", ""])
    for row in rows:
        lines.append(f"#### {row['wa_id']} ({row['status']})")
        lines.append("")
        lines.append(f"- **Agreement:** {_inline(row['text'])}")
        if row["proposed_by"]:
            lines.append(f"- **Proposed by:** {row['proposed_by']}")
        if row["note"]:
            lines.append(f"- **Note:** {_inline(row['note'])}")
        words = _words_of(store, row["words_id"])
        if words is not None:
            lines.extend(_words_lines("The user's words", words))
        if row["replaces"]:
            lines.append("- **Replaces:** " + ", ".join(row["replaces"]))
        lines.append("")
    return lines


def _glossary_md(store, settled: bool = False) -> list[str]:
    lines = ["## Glossary", ""]
    rows = ms.terms(store, include_retired=not settled)
    if settled:
        rows = [row for row in rows if row["status"] == "agreed"]
        if not rows:
            return []
    if not rows:
        lines.extend(["No term recorded.", ""])
    for row in rows:
        lines.append(f"#### {row['id']} {_inline(row['term'])} ({row['status']})")
        lines.append("")
        lines.append(f"- **Definition:** {_inline(row['definition'])}")
        aliases = json.loads(row["aliases_json"] or "[]")
        if aliases:
            lines.append("- **Aliases:** " + ", ".join(_inline(a) for a in aliases))
        if row["retired_reason"]:
            lines.append(f"- **Retired:** {_inline(row['retired_reason'])}")
        words = _words_of(store, row["words_id"])
        if words is not None:
            lines.extend(_words_lines("The user's words", words))
        lines.append("")
    return lines


def _plans_md(store) -> list[str]:
    from expnote.research.methodology_plan import plan_methodology

    plans = [
        row[0]
        for row in store.conn.execute("SELECT plan_id FROM plan_links ORDER BY plan_id")
    ]
    if not plans:
        return []
    lines = ["## Plans", ""]
    for plan_id in plans:
        plan = plan_methodology(store.conn, plan_id)
        lines.extend([f"### {plan_id}", "", f"- Origin: {plan['origin']}"])
        requested = plan["origin"] == "user-request"
        if requested:
            words = _words_of(store, plan.get("wordsId"))
            if words is not None:
                lines.extend(_words_lines("Requested by the user", words))
        # The prediction and the tests links are the agent's own wording, also
        # when the user asked for the plan: they are labelled with its name.
        by = f" (by {plan['recordedBy']})" if requested else ""
        if plan["prediction"]:
            lines.append(f"- Prediction{by}: {_inline(plan['prediction'])}")
        for rel in ("tests", "produced"):
            if plan[rel]:
                suffix = by if rel == "tests" else ""
                lines.append(f"- {rel.title()}{suffix}: " + ", ".join(plan[rel]))
        lines.append("")
    return lines


def _findings_md(store) -> list[str]:
    """The recorded (not retracted) Findings: only the settled rendering shows
    them, so the full METHODOLOGY.md stays as it was."""
    rows = list(
        store.conn.execute(
            "SELECT * FROM findings WHERE status='recorded' ORDER BY rec_id"
        )
    )
    if not rows:
        return []
    lines = ["## Findings", ""]
    for row in rows:
        lines.append(f"#### {row['rec_id']} {_inline(row['statement'])}")
        lines.append("")
        lines.append(f"- **Grade:** {row['grade']}")
        lines.append(f"- **Recorded by:** {row['recorded_by']}")
        sources = _sources_line(store, row["rec_id"])
        if sources:
            lines.append(f"- **Sources:** {sources}")
        links = _links_line(store, row["rec_id"])
        if links:
            lines.append(f"- **Links:** {links}")
        lines.append("")
    return lines


def render_methodology(store, *, only_settled: bool = False) -> str:
    """METHODOLOGY.md: the store's own rendering, in a fixed order.

    With `only_settled` only what is in force is rendered: in-force Rulings,
    decided Decisions, answered Questions, agreed working agreements and
    glossary terms, recorded Findings and the approved Blueprint. Drafts,
    proposals, open Questions, Risks and the Plans section are left out, and
    a section with nothing settled is omitted."""
    lines = [
        "# Methodology",
        "",
        "A rendering of this project's methodology store. Ids and statuses are",
        "the store's own. A blockquote under a record is the user's words as the",
        "store keeps them; a **Migrated** standing is what the old records said",
        "about a Decision, not a sentence the user wrote today.",
        "",
    ]
    # The approved Blueprint is the first section of METHODOLOGY.md,
    # before the Rulings; omitted cleanly when no version is approved.
    from expnote.research import methodology_blueprint as blueprint

    if blueprint.current_approved(store) is not None:
        bp_payload = blueprint.build_blueprint_payload(store)
        if only_settled and isinstance(bp_payload, dict):
            bp_payload = {**bp_payload, "proposal": None}
        lines.extend(
            blueprint.render_blueprint_markdown(bp_payload).splitlines()
        )
        lines.append("")
    settled = only_settled
    lines.extend(_rulings_md(store, settled))
    lines.extend(_decisions_md(store, settled))
    lines.extend(_questions_md(store, settled))
    if settled:
        lines.extend(_findings_md(store))
    else:
        lines.extend(_risks_md(store))
    lines.extend(_agreements_md(store, settled))
    lines.extend(_glossary_md(store, settled))
    if not settled:
        lines.extend(_plans_md(store))
    return "\n".join(lines).rstrip("\n") + "\n"


# ---- reading a bundle back -----------------------------------------------------------


def _hex64(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        c in "0123456789abcdef" for c in value
    )


def _bundle_parts(name) -> list[str]:
    """The components of a bundle path the manifest names; a name that leaves
    the directory, or is not a plain relative path, is refused."""
    if not isinstance(name, str) or not name or name.startswith("/"):
        raise _conflict(
            f"the manifest names {name!r}, which is not a bundle path",
            code="MANIFEST_INVALID",
        )
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts) or "\\" in name:
        raise _conflict(
            f"the manifest names {name!r}, which is not a bundle path",
            code="MANIFEST_INVALID",
        )
    return parts


def _read_all(fd: int) -> bytes:
    chunks = []
    while True:
        chunk = os.read(fd, 1 << 20)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _read_no_follow(root: Path, relative: str) -> bytes:
    """The bytes of `relative` under `root`, opened component by component
    with `O_NOFOLLOW` and checked as a regular file on the opened descriptor
    (never by path a second time)."""
    parts = _bundle_parts(relative)
    fd = None
    try:
        try:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            for part in parts[:-1]:
                below = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
                os.close(fd)
                fd = below
            file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        except OSError as error:
            raise _conflict(
                f"{relative} cannot be read as a regular file: {error}",
                code="BUNDLE_NOT_REGULAR",
            ) from None
        try:
            if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                raise _conflict(
                    f"{relative} is not a regular file", code="BUNDLE_NOT_REGULAR"
                )
            return _read_all(file_fd)
        finally:
            os.close(file_fd)
    finally:
        if fd is not None:
            os.close(fd)


def _inventory(root: Path) -> list[str]:
    """Every file the bundle owns, by relative path: a regular file only, no
    symlink, FIFO or other special file anywhere along it. `.git` (a bundle
    may be a Git checkout) and the export lock are outside the bundle's files."""
    out: list[str] = []

    def walk(directory: Path, prefix: str) -> None:
        try:
            with os.scandir(directory) as entries:
                listed = sorted(entries, key=lambda entry: entry.name)
        except OSError as error:
            raise _conflict(
                f"{prefix or '.'} cannot be listed: {error}", code="BUNDLE_UNREADABLE"
            ) from None
        for entry in listed:
            relative = f"{prefix}{entry.name}"
            if not prefix and entry.name in (VCS_DIR, LOCK_FILE):
                continue
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                raise _conflict(
                    f"{relative} is a symlink; a bundle holds regular files only",
                    code="BUNDLE_NOT_REGULAR",
                )
            if entry.is_dir(follow_symlinks=False):
                walk(Path(entry.path), relative + "/")
            elif stat.S_ISREG(info.st_mode):
                out.append(relative)
            else:
                raise _conflict(
                    f"{relative} is not a regular file", code="BUNDLE_NOT_REGULAR"
                )

    walk(root, "")
    return sorted(out)


def read_bundle(directory) -> tuple[dict, dict[str, bytes]]:
    """Verify the bundle (`MANIFEST.json` and every checksum) and read it.

    Nothing is written and no store is touched: a tampered or incomplete
    bundle is refused here, before the store is opened.
    """
    root = Path(str(directory)).expanduser()
    try:
        info = os.lstat(root)
    except OSError:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"no bundle directory {directory}",
            exit_code=3,
            remediation="pass the directory an earlier `methodology export` "
            "wrote",
        ) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise _conflict(
            f"{root} is not a plain directory; a bundle is read in place, not "
            "through a symlink",
            code="BUNDLE_NOT_REGULAR",
        )
    try:
        os.lstat(root / MANIFEST_FILE)
    except OSError:
        raise _conflict(
            f"{root} has no {MANIFEST_FILE}", code="MANIFEST_INVALID"
        ) from None
    try:
        manifest = json.loads(_read_no_follow(root, MANIFEST_FILE).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise _conflict(
            f"{MANIFEST_FILE} is not UTF-8 JSON: {error}", code="MANIFEST_INVALID"
        ) from None
    if not isinstance(manifest, dict):
        raise _conflict(f"{MANIFEST_FILE} is a JSON object", code="MANIFEST_INVALID")
    version = manifest.get("schemaVersion")
    if not isinstance(version, int) or isinstance(version, bool):
        raise _conflict(
            f"{MANIFEST_FILE} needs an integer schemaVersion",
            code="MANIFEST_INVALID",
        )
    if version > SCHEMA_VERSION:
        raise _conflict(
            f"the bundle is schema {version}; this expnote knows {SCHEMA_VERSION}",
            code="MANIFEST_INVALID",
            remediation="restore it with the expnote that wrote it",
        )
    if not isinstance(manifest.get("exportedAt"), str):
        raise _conflict(
            f"{MANIFEST_FILE} needs an exportedAt string", code="MANIFEST_INVALID"
        )
    if not isinstance(manifest.get("counts"), dict):
        raise _conflict(
            f"{MANIFEST_FILE} needs a counts object", code="MANIFEST_INVALID"
        )
    listed = manifest.get("files")
    if not isinstance(listed, dict) or not listed:
        raise _conflict(
            f"{MANIFEST_FILE} needs a files object", code="MANIFEST_INVALID"
        )
    files: dict[str, bytes] = {}
    for name, digest in sorted(listed.items()):
        if not _hex64(digest):
            raise _conflict(
                f"{MANIFEST_FILE}: {name} has no sha256", code="MANIFEST_INVALID"
            )
        parts = _bundle_parts(name)
        if name != MANIFEST_FILE and parts[-1] == MANIFEST_FILE:
            raise _conflict(
                f"the manifest names a nested {MANIFEST_FILE} ({name})",
                code="MANIFEST_INVALID",
            )
        try:
            data = _read_no_follow(root, name)
        except ResearchError as error:
            if error.code == "BUNDLE_NOT_REGULAR":
                raise
            raise _conflict(
                f"the bundle is missing {name}", code="BUNDLE_INCOMPLETE"
            ) from None
        if _digest(data) != digest:
            raise ResearchError(
                "CHECKSUM_MISMATCH",
                f"{name} does not match the manifest; the bundle was changed "
                "after it was written",
                exit_code=5,
                remediation="export the store again; nothing was restored",
            )
        files[name] = data
    on_disk = _inventory(root)
    extra = sorted(
        name
        for name in on_disk
        if name not in files and name != MANIFEST_FILE
    )
    if extra:
        raise _conflict(
            "the bundle holds files the manifest does not name: "
            + ", ".join(extra[:5]),
            code="MANIFEST_INVALID",
        )
    for needed in (RECORDS_FILE, METHODOLOGY_FILE, ARCHIVE_FILE):
        if needed not in files:
            raise _conflict(
                f"the bundle has no {needed}", code="BUNDLE_INCOMPLETE"
            )
    return manifest, files


@functools.lru_cache(maxsize=1)
def _schema():
    """Enumerate the schema's tables and primary keys from an empty store."""
    with AnnotationStore.memory() as store:
        schema = {}
        for (table,) in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ):
            info = store.conn.execute(f"PRAGMA table_info({table})").fetchall()
            keys = tuple(
                row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]
            )
            schema[table] = (keys, frozenset(row[1] for row in info))
        return schema


def _record_tables():
    """Tables carried by records.jsonl, apart from meta.

    The workflow tables are never carried here: they ride in the archive
    (`archive/archive.jsonl`, through `annotation_export`) with the
    annotation they name, so a
    bundle carries each such row exactly once.
    """
    return tuple(
        table for table in _schema()
        if table not in ("meta", "link_rules", *WORKFLOW_TABLES)
        and (table not in TABLES or table in LEGACY_EXTRA)
    )


def _unknown_columns(table: str, row: dict) -> list[str]:
    return sorted(set(row) - _schema()[table][1])


def parse_records(data: bytes) -> dict[str, list[dict]]:
    """`records.jsonl` as {table: rows}, checking every row's shape.

    Lines are split on LF only (a row may hold U+2028/U+2029), and each row's
    columns must be ones the schema has: a tampered or foreign row is a
    structured `BUNDLE_INVALID` before any SQL is built.
    """
    known = {*_record_tables(), "meta"}
    seen = set()
    tables: dict[str, list[dict]] = {}
    for number, line in enumerate(data.decode("utf-8").split("\n"), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as error:
            raise _bundle_invalid(
                f"{RECORDS_FILE} line {number} is not JSON: {error}"
            ) from None
        if not isinstance(row, dict):
            raise _bundle_invalid(f"{RECORDS_FILE} line {number} is a JSON object")
        table = row.pop("table", None)
        if not isinstance(table, str) or table not in known:
            raise _bundle_invalid(
                f"{RECORDS_FILE} line {number} names the table {table!r}",
            )
        keys = _schema()[table][0]
        missing = [key for key in keys if key not in row]
        if missing:
            raise _bundle_invalid(
                f"{RECORDS_FILE} line {number} (a {table} row) has no "
                + ", ".join(missing),
            )
        unknown = _unknown_columns(table, row)
        if unknown:
            raise _bundle_invalid(
                f"{RECORDS_FILE} line {number} (a {table} row) names columns "
                "the schema does not have: " + ", ".join(unknown),
            )
        key = (table, *(row[column] for column in keys))
        if any(not isinstance(part, (int, str)) for part in key) or key in seen:
            raise _bundle_invalid(
                f"{RECORDS_FILE} line {number} has an invalid or duplicate {table} key",
            )
        seen.add(key)
        tables.setdefault(table, []).append(row)
    return tables


def _legacy_rows(files: dict[str, bytes]) -> dict[str, list[dict]]:
    try:
        return annotation_export.parse_export(files[ARCHIVE_FILE])
    except ResearchError:
        raise
    except (ValueError, KeyError, TypeError) as error:
        raise _bundle_invalid(
            f"{ARCHIVE_FILE} is not an annotations export: {error}"
        ) from None


# ---- restoring -----------------------------------------------------------------------


SEEDED_TABLES = frozenset((*V13_SEEDED_TABLES, "counters"))


def _held(store, *, own_migration=False) -> list[str]:
    """The tables of a target store that hold rows (the `meta` rows opening
    a store writes, `META_OF_OPEN`, aside).

    Schema-aware: only the tables the store actually has are queried (an old
    store has no `records` yet), and the rows the schema seeds itself (link
    rules, batch actions, document text) are not user rows. `own_migration`
    also gives the `store migrate` event this process's open just wrote.
    """
    present = {
        r[0]
        for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    found = []
    for table in (*TABLES, *_record_tables()):
        if table in SEEDED_TABLES or table not in present or table in found:
            continue
        if table == "annotation_events" and own_migration:
            user_rows = store.conn.execute(
                "SELECT 1 FROM annotation_events WHERE NOT "
                "(entity_type='store' AND action='migrate') LIMIT 1"
            ).fetchone()
            if user_rows is None:
                continue
        if store.conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            found.append(table)
    if "meta" in present and store.conn.execute(
        "SELECT 1 FROM meta WHERE key NOT IN (?, ?) LIMIT 1", META_OF_OPEN
    ).fetchone():
        found.append("meta")
    return found


def _validate_plan_links(records, plan_regex):
    from expnote.research.methodology_plan import check_request_choice

    words = {row["words_id"]: row for row in records.get("user_words", [])}
    for row in records.get("plan_links", []):
        plan_id = row["plan_id"]
        origin, words_id = row.get("origin"), row.get("words_id")
        if origin == "methodology" and words_id is None:
            continue
        if origin != "user-request" or type(words_id) is not int:
            raise _restore_invalid(f"{plan_id} has invalid plan link provenance")
        saved = words.get(words_id, {})
        if saved.get("kind") == "quote":
            continue
        if saved.get("kind") != "choice":
            raise _restore_invalid(f"{plan_id} requires a user quote or choice")
        try:
            description, shown = ms.shown_of(saved)
            choice = ms.chosen(
                saved["question"],
                json.loads(saved["selected_json"]),
                description=description,
                shown=shown,
                relayed_by=saved["relayed_by"],
            )
            check_request_choice(choice, plan_id, plan_regex)
        except (KeyError, TypeError, ValueError, ResearchError) as error:
            raise _restore_invalid(
                f"{plan_id} has an invalid request choice: {error}"
            ) from error


def plan_restore(project, directory, *, plan_regex="") -> dict:
    """Verify the bundle and the target, without writing anything."""
    manifest, files = read_bundle(directory)
    records = parse_records(files[RECORDS_FILE])
    if manifest["schemaVersion"] < 14 and records.get("plan_exemptions"):
        raise _restore_invalid("plan exemptions require a schema v14 bundle")
    _validate_plan_links(records, plan_regex)
    legacy = _legacy_rows(files)
    target = store_path(project)
    held: list[str] = []
    if target.is_file():
        with AnnotationStore.open_for_preview(project) as store:
            held = _held(store)
    if held:
        raise ResearchError(
            "STORE_NOT_EMPTY",
            "the target store already holds rows ("
            + ", ".join(held[:6])
            + "); a bundle is restored into an empty store only",
            exit_code=5,
            remediation="use a project whose store is empty, or restore a store "
            "backup over it by hand",
        )
    legacy_counts = {table: len(rows) for table, rows in sorted(legacy.items())}
    new_counts = {
        table: len(rows) for table, rows in sorted(records.items()) if table != "meta"
    }
    return {
        "project": project,
        "directory": Path(str(directory)).expanduser(),
        "target": target,
        "manifest": manifest,
        "files": files,
        "records": records,
        "legacy": legacy,
        "counts": {"archive": legacy_counts, "records": new_counts},
    }


def _insert(conn, table, row, *, mode="") -> None:
    """One row, only if every column it names is one the schema has."""
    unknown = _unknown_columns(table, row)
    if unknown:
        raise _bundle_invalid(
            f"a {table} row names columns the schema does not have: "
            + ", ".join(unknown),
        )
    columns = list(row)
    conn.execute(
        f"INSERT {mode}INTO {table} ({','.join(columns)}) VALUES "
        f"({','.join('?' for _ in columns)})",
        tuple(row[column] for column in columns),
    )


def _check_text(row, body: bytes) -> None:
    """A `doc_texts` row's body is the sha256 and the byte length it names."""
    sha = row.get("sha256")
    if _digest(body) != sha:
        raise _restore_invalid(
            f"a doc_texts row {str(sha)[:12]} does not match its body's sha256",
        )
    if row.get("size") != len(body):
        raise _restore_invalid(
            f"a doc_texts row {str(sha)[:12]} says {row.get('size')} bytes; "
            f"its body is {len(body)}",
        )


def _restore_blueprint_snapshots(conn, records) -> None:
    """Load Blueprint versions and their immutable child snapshots.

    Child rows may be inserted only while their version is `proposed`, and a
    version row may move only from `proposed` to its final status, so each
    version is inserted as proposed, its child rows are inserted, and then
    the version is updated to its stored status. Non-proposed versions go
    first (ordered by version_id) and any waiting proposed version last, so
    the partial unique index on proposed versions is never violated.
    """
    versions = sorted(
        records.get("blueprint_versions", []),
        key=lambda row: (1 if row.get("status") == "proposed" else 0,
                         row.get("version_id") or 0),
    )
    children = {
        table: records.get(table, []) for table in BLUEPRINT_CHILD_ORDER
    }
    for row in versions:
        vid = row.get("version_id")
        waiting = row.get("status") == "proposed"
        if waiting:
            _insert(conn, "blueprint_versions", row)
        else:
            _insert(
                conn,
                "blueprint_versions",
                {
                    **row,
                    "status": "proposed",
                    "approved_version": None,
                    "approved_at": None,
                    "approved_words_id": None,
                    "rejected_at": None,
                    "rejected_words_id": None,
                    "replaced_at": None,
                    "replaced_by_version": None,
                },
            )
        for table in BLUEPRINT_CHILD_ORDER:
            for child in children[table]:
                if child.get("version_id") == vid:
                    _insert(conn, table, child)
        if not waiting:
            conn.execute(
                "UPDATE blueprint_versions SET status=?, approved_version=?, "
                "approved_at=?, approved_words_id=?, rejected_at=?, "
                "rejected_words_id=?, replaced_at=?, replaced_by_version=?, "
                "approved_event_seq=? WHERE version_id=?",
                (
                    row.get("status"),
                    row.get("approved_version"),
                    row.get("approved_at"),
                    row.get("approved_words_id"),
                    row.get("rejected_at"),
                    row.get("rejected_words_id"),
                    row.get("replaced_at"),
                    row.get("replaced_by_version"),
                    row.get("approved_event_seq"),
                    vid,
                ),
            )


def _check_restored_source(row: dict) -> None:
    """Enforce external file/uri invariants on restored bundle rows."""
    from expnote.research import external_roots

    kind = row.get("kind")
    if kind == "file":
        try:
            external_roots.split_file_ref(row.get("target"))
        except ResearchError as error:
            raise _restore_invalid(
                f"bundle holds an invalid file source target: {error.message}"
            ) from None
        if not _hex64(row.get("content_sha256")):
            raise _restore_invalid(
                "bundle holds a file source without a valid sha256 digest"
            )
    elif kind == "uri":
        try:
            external_roots.validate_uri(row.get("target"))
        except ResearchError as error:
            raise _restore_invalid(
                f"bundle holds an invalid uri source: {error.message}"
            ) from None
        if (
            row.get("content_sha256") is not None
            or row.get("check_state") != "unchecked"
            or row.get("checked_at") is not None
        ):
            raise _restore_invalid(
                "bundle holds a uri source with a fabricated hash or check state"
            )


def _load(store, plan: dict) -> None:
    """Every row of the bundle into `store`, inside the caller's transaction.

    Foreign keys are deferred (a Decision and the option it chose name each
    other, and a `user_words` row names the archive record it stands for).
    `batch_actions` goes in before `batch_instructions`, and a decided
    Decision as open until its options are in (the schema's insert trigger
    refuses a Decision created decided).
    """
    conn = store.conn
    conn.execute("PRAGMA defer_foreign_keys=ON")
    records = plan["records"]
    decided: dict[str, tuple] = {}
    for table in ("records", "user_words"):
        for row in records.get(table, []):
            _insert(conn, table, row)
    annotation_export.restore_rows(store, plan["legacy"], checked=True)
    ordered = (*RESTORE_ORDER, *(
        table for table in _record_tables()
        if table not in ("records", "user_words", *LEGACY_EXTRA, *RESTORE_ORDER)
    ))
    for table in ordered:
        if table == "blueprint_versions":
            _restore_blueprint_snapshots(conn, records)
            continue
        if table in BLUEPRINT_CHILD_ORDER:
            continue
        for row in records.get(table, []):
            if table == "method_decisions":
                decided[row["rec_id"]] = (
                    row["status"],
                    row.get("decided_by"),
                    row.get("chosen"),
                )
                values = {**row, "status": "open", "decided_by": None}
                values.pop("chosen", None)
                _insert(conn, table, values)
            elif table == "doc_texts":
                body = _body_bytes(row["body"])
                _check_text(row, body)
                saved = conn.execute(
                    "SELECT body, size, stored_at FROM doc_texts WHERE sha256=?",
                    (row["sha256"],),
                ).fetchone()
                if saved is None:
                    _insert(conn, table, {**row, "body": body})
                elif tuple(saved) != (body, row["size"], row["stored_at"]):
                    raise _restore_invalid(
                        "a stored document text differs from the bundle",
                    )
            elif table == "batch_actions":
                # The schema seeds its own actions; a custom one replaces or
                # joins them before any batch instruction names it.
                _insert(conn, table, row, mode="OR REPLACE ")
            elif table == "source_refs":
                _check_restored_source(row)
                _insert(conn, table, row)
            else:
                _insert(conn, table, row)
    for rec_id, (status, decided_by, option_id) in decided.items():
        conn.execute(
            "UPDATE method_decisions SET status=?, decided_by=?, chosen=? "
            "WHERE rec_id=?",
            (status, decided_by, option_id, rec_id),
        )
    # The two columns `annotation_export` does not carry: the words a round
    # was closed on and the words a term was agreed on (item 49).
    for row in records.get("discussion_rounds", []):
        conn.execute(
            "UPDATE discussion_rounds SET close_words=? WHERE topic_id=? "
            "AND round_no=?",
            (row.get("close_words"), row["topic_id"], row["round_no"]),
        )
    for row in records.get("glossary_terms", []):
        conn.execute(
            "UPDATE glossary_terms SET words_id=? WHERE id=?",
            (row.get("words_id"), row["id"]),
        )
    for row in records.get("meta", []):
        if row["key"] == annotation_export.CAPABILITIES_META:
            # The user's own document switches: a bundle never installs them
            # (they are set only through the user's Settings or doc-caps).
            continue
        store.meta_set(row["key"], row["value"])
    store.meta_set("schema_version", str(SCHEMA_VERSION))


def _restored(plan: dict) -> AnnotationStore:
    """The bundle in a fresh current-schema store, with every row in it."""
    store = AnnotationStore.memory()
    conn = store.conn
    conn.execute("BEGIN")
    try:
        _load(store, plan)
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return store


def _check_restored(store) -> None:
    integrity = store.conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise _restore_invalid(
            f"the restored store fails its integrity check: {integrity}",
        )
    broken = store.conn.execute("PRAGMA foreign_key_check").fetchall()
    if broken:
        first = tuple(broken[0])
        raise _restore_invalid(
            f"the restored store breaks {len(broken)} foreign key(s); the first "
            f"is {first}",
        )
    # Every version's text is in the store, and each row's bytes are exactly
    # the sha256 and the byte length it names.
    missing = store.conn.execute(
        "SELECT count(*) FROM doc_versions v WHERE NOT EXISTS "
        "(SELECT 1 FROM doc_texts t WHERE t.sha256=v.sha256)"
    ).fetchone()[0]
    if missing:
        raise _restore_invalid(
            f"the restored store has {missing} document version(s) without text",
        )
    if store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='doc_version_amends'"
    ).fetchone():
        missing = store.conn.execute(
            "SELECT count(*) FROM doc_version_amends a WHERE NOT EXISTS "
            "(SELECT 1 FROM doc_texts t WHERE t.sha256=a.sha256)"
        ).fetchone()[0]
        if missing:
            raise _restore_invalid(
                f"the restored store has {missing} amendment(s) without text",
            )
    for row in store.conn.execute("SELECT sha256, body, size FROM doc_texts"):
        body = bytes(row["body"])
        if _digest(body) != row["sha256"] or len(body) != row["size"]:
            raise _restore_invalid(
                f"the restored store's text {str(row['sha256'])[:12]} is not "
                "its own sha256 and byte length",
            )


def apply_restore(plan: dict) -> dict:
    """Load the bundle into the target database under an exclusive lock.

    The restored store is built and checked in memory first; the rows then go
    into the target's own database file inside `BEGIN EXCLUSIVE`, after the
    emptiness check is repeated under that lock. No file is swapped: a
    connection already holding the store sees the restored rows, and a `-wal`
    cannot be replayed into an orphaned inode.
    """
    target: Path = plan["target"]
    target.parent.mkdir(parents=True, exist_ok=True)
    checked = _restored(plan)
    try:
        _check_restored(checked)
    finally:
        checked.conn.close()
    with AnnotationStore.open(plan["project"], seed_plan_exemptions=False) as store:
        conn = store.conn
        conn.execute("BEGIN EXCLUSIVE")
        try:
            held = _held(store, own_migration=True)
            if held:
                raise ResearchError(
                    "STORE_NOT_EMPTY",
                    "the target store already holds rows ("
                    + ", ".join(held[:6])
                    + "); a bundle is restored into an empty store only",
                    exit_code=5,
                    remediation="use a project whose store is empty, or restore "
                    "a store backup over it by hand",
                )
            _load(store, plan)
            if plan["manifest"]["schemaVersion"] < 14:
                seed_workflow_exemptions(store)
            _check_restored(store)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return {
        "store": str(target),
        "restored": True,
        "counts": plan["counts"],
        "exportedAt": plan["manifest"].get("exportedAt"),
    }


# ---- the commands --------------------------------------------------------------------


def _show_dir(store, context):
    configured = export_dir(store)
    return {"exportDir": configured, "configured": configured is not None}


@discuss_app.command("export-dir")
def export_dir_cmd(
    set_path: str | None = typer.Option(
        None, "--set", help="Absolute directory outside the vault for the bundle."
    ),
    clear: bool = typer.Option(False, "--clear", help="Remove the setting."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply", help="Write; default is a dry run (exit 4, applied false)."
        ),
    ] = False,
):
    """Show or set where the export bundle is written: a directory
    outside the vault, kept in the store (not in projects.toml). See
    `expnote guide methodology` for the bundle round-trip."""
    if set_path is not None and clear:
        raise typer.BadParameter("--set and --clear exclude each other")
    if set_path is None and not clear:
        run_command(
            "discuss export-dir", as_json, lambda: discuss_cli._read(project, _show_dir)
        )
        return

    def change(store, context):
        previous = export_dir(store)
        if clear:
            store.conn.execute("DELETE FROM meta WHERE key=?", (EXPORT_DIR_META,))
            return {"exportDir": None, "previous": previous, "applied": apply}
        directory = _outside(context, set_path)
        store.meta_set(EXPORT_DIR_META, str(directory))
        return {
            "exportDir": str(directory),
            "previous": previous,
            "applied": apply,
        }

    run_command(
        "discuss export-dir",
        as_json,
        lambda: discuss_cli._write(
            project, apply, change, audit="discuss export-dir"
        ),
    )


@discuss_app.command("export")
def export_cmd(
    round_id: str | None = typer.Option(
        None,
        "--topic",
        "--round",
        help="A round of the old model: export its documents as files (the old "
        "form of this command).",
    ),
    dest: str | None = typer.Option(
        None,
        "--dest",
        help="A directory outside the vault: the bundle's (default: the one "
        "export-dir set), or the round export's.",
    ),
    include_annotations: bool = typer.Option(
        False,
        "--include-annotations",
        "--with-feedback",
        help="Old form: include annotation records in the round export.",
    ),
    include_revisions: bool = typer.Option(
        False,
        "--include-revisions",
        "--with-revisions",
        help="Old form: include the document versions in the round export.",
    ),
    force: bool = typer.Option(
        False,
        help="Old form: overwrite a diverged export or a conflicting destination.",
    ),
    exported_at: str | None = typer.Option(
        None,
        "--exported-at",
        help="The timestamp MANIFEST.json records (default: now); replaying it "
        "writes the same bytes.",
    ),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply",
            help="Write the bundle (or the round export); default is a dry run "
            "(exit 4).",
        ),
    ] = False,
):
    """Write the export bundle: the manifest, METHODOLOGY.md, the
    records, every topic's documents and annotations, and the archive. With
    --topic it exports that round's documents as files (the old form). See
    `expnote guide methodology`."""
    from expnote.research import discussions

    if round_id is not None:
        if dest is None:

            def missing():
                raise _usage(
                    "--topic needs --dest", "pass the destination directory"
                )

            run_command("discuss export", as_json, missing)
            return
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
        return
    if include_annotations or include_revisions or force:

        def old_form():
            raise _usage(
                "--include-annotations, --include-revisions and --force belong "
                "to the round export",
                "pass --topic <round> for the old form, or none of them for the "
                "export bundle",
                code="USAGE_MISSING_OPTION",
            )

        run_command("discuss export", as_json, old_form)
        return

    def run():
        context = open_project(project)
        discussions.prepare_store(context)
        if not apply:
            with AnnotationStore.open_for_preview(context.entry.id) as source:
                plan = plan_export(
                    migrated_copy(source),
                    context,
                    dest=dest,
                    exported_at=exported_at,
                )
            return CommandResult(
                {**plan_view(plan, False), "dryRun": True},
                warnings=discuss_cli._notices(),
                exit_code=4,
            )
        ctx = WriteContext.for_project(context)
        with write_lock(ctx):
            if dest is not None:
                root = _outside(context, dest)
            else:
                with AnnotationStore.open_for_preview(context.entry.id) as probe:
                    root = _checked_dir(probe, context, dest)
            # The flock is taken before the store snapshot is read, and held
            # until the manifest is published, so snapshot and publication
            # order match for every writer of one directory.
            with (
                export_lock(root),
                AnnotationStore.open_for_preview(context.entry.id) as source,
            ):
                store = migrated_copy(source)
                plan = plan_export(
                    store, context, dest=str(root), exported_at=exported_at
                )
                result = apply_export(plan)
        _audit(
            context,
            discuss_cli.invoked("discuss export"),
            {
                "op": "export-bundle",
                "dir": result["exportDir"],
                "files": len(result["written"]),
                "removes": result["removes"],
            },
        )
        return CommandResult(
            result, warnings=discuss_cli._notices(), exit_code=0
        )

    run_command("discuss export", as_json, run)


@discuss_app.command("restore-export")
def restore_export(
    directory: str = typer.Argument(..., help="The bundle directory to restore."),
    project: ProjectOption = None,
    as_json: JsonOption = False,
    apply: Annotated[
        bool,
        typer.Option(
            "--apply", help="Write the store; default is a dry run (exit 4)."
        ),
    ] = False,
):
    """Restore a bundle into this project's store: verify the manifest and
    every checksum first, then build the store beside the target and swap it
    in. The target store must be empty."""
    def run():
        context = open_project(project)
        plan = plan_restore(
            context.entry.id, directory, plan_regex=context.profile.plan_id_regex
        )
        view = {
            "exportDir": str(plan["directory"]),
            "store": str(plan["target"]),
            "exportedAt": plan["manifest"].get("exportedAt"),
            "schemaVersion": plan["manifest"].get("schemaVersion"),
            "files": len(plan["files"]),
            "counts": plan["counts"],
            "applied": apply,
        }
        if not apply:
            return CommandResult(
                {**view, "dryRun": True},
                warnings=discuss_cli._notices(),
                exit_code=4,
            )
        result = apply_restore(plan)
        _audit(
            context,
            discuss_cli.invoked("discuss restore-export"),
            {
                "op": "restore-bundle",
                "dir": str(plan["directory"]),
                "files": len(plan["files"]),
            },
        )
        return CommandResult(
            {**view, **result}, warnings=discuss_cli._notices(), exit_code=0
        )

    run_command("discuss restore-export", as_json, run)

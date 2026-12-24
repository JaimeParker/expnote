"""`project carrier`: move a project's Overview documents between carriers.

`--to sqlite` reads the plan / exec-plan / evidence / appendix / result /
analysis notes of a vault- or split-layout project and stores each, byte for
byte, in `annotations.sqlite` (schema v23): an already registered document
keeps its `doc_id`, versions and annotations and only changes carrier (and the
identity of the note as it is now: path, name, title, note id); an unregistered
note becomes a new document whose first version has `source = 'migration'`.
Workflow state (`decisions.sqlite`) is left as it is. The originals stay on
disk, untouched and hidden from the index, until `--retire-files --apply` moves
them into the backup. `--restore --apply` puts the stores, the registry entry
and any retired file back from the backup.

Every `--apply` is the user's act: an interactive terminal and a typed project
id. A dry run (exit 4) prints the plan and its `planHash`.

Safety rules this module keeps:

* the backup manifest is untrusted input: before any mutation of a live path,
  every store checksum, integrity check and archived file checksum is verified,
  and every live destination is derived from the project (never from the
  manifest) and checked for containment and links;
* the manifest records a durable `phase`, so an interrupted retirement or
  restore resumes (or refuses) instead of reporting success;
* the whole plan is recomputed under the write lock, so what runs is what the
  `planHash` names;
* a recovery marker is only removed once the rollback it stands for succeeded.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from expnote.db import now_iso
from expnote.path_guard import (
    PathGuardError,
    is_under,
    open_regular_nofollow,
    resolve_within,
)
from expnote.research.carriers import (
    KIND_OF_TYPE,
    SqliteCarrier,
    kind_for_type,
    sha256_bytes,
)
from expnote.research.doc_ids import current_id
from expnote.research.entities import plan_id_of
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError

DRY_RUN_EXIT = 4
BACKUP_PREFIX = "carrier-migrate-"
MANIFEST = "manifest.json"
MANIFEST_VERSION = 2
PENDING = "carrier-migrate.pending.json"
ALLOWED_STORES = ("annotations.sqlite", "decisions.sqlite", "todos.sqlite")
REGISTRY_COPY = "projects.toml"
PHASES = ("migrating", "migrated", "retiring", "retired", "restoring", "restored")
HEX64 = re.compile(r"[0-9a-f]{64}")
KIND_TYPES = {
    "plan": ("plan", "exec-plan"),
    "ev": ("evidence", "evidence-appendix"),
    "res": ("result",),
    "analysis": ("research-analysis", "research-guide"),
}
ALL_KINDS = tuple(KIND_TYPES)
SUPPORTED_LAYOUTS = ("vault", "split")


# ---- helpers -------------------------------------------------------------------


def parse_kinds(value: str | None) -> list[str]:
    if not value:
        return list(ALL_KINDS)
    kinds = [k.strip() for k in value.split(",") if k.strip()]
    unknown = [k for k in kinds if k not in KIND_TYPES]
    if unknown or not kinds:
        raise ResearchError(
            "USAGE_BAD_VALUE",
            f"--kind takes {', '.join(ALL_KINDS)} (comma separated), not "
            f"{value!r}",
            exit_code=2,
        )
    return [k for k in ALL_KINDS if k in kinds]


def _user_gate(project_id: str, what: str) -> None:
    """The user's act: an interactive terminal, then the project id typed."""
    from expnote.research import discuss_cli

    if not discuss_cli._interactive():
        raise ResearchError(
            "USER_ONLY",
            f"{what} is the user's decision: --apply runs only in an interactive "
            "terminal with a typed confirmation",
            exit_code=5,
            remediation="the user runs this command in their own terminal; an "
            "agent only shows the dry run and its planHash",
        )
    typed = discuss_cli.prompt_confirmation(
        f"Type the project id ({project_id}) to {what}"
    )
    if typed.strip() != project_id:
        raise ResearchError(
            "NOT_CONFIRMED",
            "the typed text does not match the project id; nothing was changed",
            exit_code=5,
            remediation="run it again and type the project id exactly",
        )


def _state_dir(project_id: str) -> Path:
    from expnote.research.writeback import project_state_dir

    return project_state_dir(project_id)


def _backups_dir(project_id: str) -> Path:
    return _state_dir(project_id) / "backups"


def _pending_path(project_id: str) -> Path:
    return _state_dir(project_id) / PENDING


def _plan_hash(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _rejected(what: str, error: Exception) -> ResearchError:
    return ResearchError(
        "CARRIER_PATH_REJECTED",
        f"{what}: {error}",
        exit_code=5,
        remediation="a link, a directory or an unreadable file is where a "
        "regular file should be; fix it and run the command again",
    )


def _read_file(path: Path, what: str | None = None) -> bytes | None:
    """The bytes of a regular file, or None when NOTHING is there.

    A link, a directory, a device or an unreadable file is an error, never
    "missing": the two must not be conflated."""
    try:
        return open_regular_nofollow(path)
    except PathGuardError as error:
        raise _rejected(what or str(path), error) from None
    except OSError as error:
        raise _rejected(what or str(path), error) from None


def _within(root: Path, rel: str, what: str) -> Path:
    """`root/rel`, contained and with no link below `root`."""
    if (
        not isinstance(rel, str)
        or not rel
        or rel.startswith("/")
        or "\\" in rel
        or "\0" in rel
    ):
        raise _rejected(what, PathGuardError(f"unsafe path {rel!r}"))
    try:
        return resolve_within(root, rel)
    except PathGuardError as error:
        raise _rejected(what, error) from None


# A directory cannot always be fsynced (Windows, some network and FUSE
# filesystems): only these errors from a DIRECTORY mean "unsupported here".
_DIR_FSYNC_UNSUPPORTED = {
    errno.EINVAL,
    errno.EBADF,
    errno.EPERM,
    errno.EACCES,
    errno.EISDIR,
    getattr(errno, "ENOTSUP", errno.EINVAL),
}


def _fsync_path(path: Path) -> None:
    """Flush a file (or a directory entry) to disk.

    A failed fsync of a regular file is NEVER swallowed: the data is not known to
    be durable and the caller must stop before it deletes anything else. Only a
    directory whose filesystem cannot fsync it is ignored."""
    directory = path.is_dir()
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError as error:
        if directory and error.errno in _DIR_FSYNC_UNSUPPORTED:
            return
        raise
    try:
        os.fsync(fd)
    except OSError as error:
        if not (directory and error.errno in _DIR_FSYNC_UNSUPPORTED):
            raise
    finally:
        os.close(fd)


def _write_atomic(path: Path, data: bytes) -> None:
    """Write `data` beside `path`, fsync it and move it into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    _fsync_path(path.parent)


def _copy_db(source: Path, target: Path) -> None:
    """A consistent copy of a live SQLite store (`Connection.backup`), written
    beside the target and moved into place."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
    finally:
        src.close()
    _fsync_path(tmp)
    os.replace(tmp, target)
    _fsync_path(target.parent)


def _verify_db(path: Path, name: str) -> None:
    """A backed-up store is only restorable when it is whole."""
    from expnote.research.annotation_store import SCHEMA_VERSION

    def bad(why: str) -> ResearchError:
        return ResearchError(
            "CARRIER_BACKUP_INVALID",
            f"backup store {name} is not usable: {why}",
            exit_code=5,
            remediation="nothing was changed; pick another backup (--backup)",
        )

    try:
        conn = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True
        )
    except sqlite3.Error as error:
        raise bad(str(error)) from None
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise bad("integrity_check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise bad("foreign_key_check failed")
        if name == "annotations.sqlite":
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if row is None or int(row[0]) > SCHEMA_VERSION:
                raise bad("its schema is newer than this expnote understands")
    except sqlite3.Error as error:
        raise bad(str(error)) from None
    except ValueError:
        raise bad("its schema version is unreadable") from None
    finally:
        conn.close()


def _move_verified(source: Path, target: Path, sha: str) -> None:
    """Move a regular file to `target` without losing it: copy, fsync, verify the
    copy's checksum, then remove the original."""
    raw = _read_file(source, str(source))
    if raw is None or sha256_bytes(raw) != sha:
        raise ResearchError(
            "CARRIER_SOURCE_CHANGED",
            f"{source} is not the file that was backed up",
            exit_code=5,
        )
    _write_atomic(target, raw)
    copied = _read_file(target, str(target))
    if copied is None or sha256_bytes(copied) != sha:
        target.unlink(missing_ok=True)
        raise ResearchError(
            "CARRIER_VERIFY_FAILED",
            f"the copy at {target} does not verify",
            exit_code=5,
        )
    source.unlink()
    _fsync_path(source.parent)


# ---- the plan --------------------------------------------------------------------


_CREATE_ORDER = {"plan": 0, "exec-plan": 1, "evidence": 2, "evidence-appendix": 3}


@dataclasses.dataclass
class Item:
    rel: str  # vault-relative path of the source note
    path: Path
    file_key: str
    kind: str
    slug: str
    title: str
    uid: str | None
    sha256: str
    size: int
    action: str  # relink | create
    doc_id: str | None
    head: dict | None = None  # registered row: docId, versionSeq, sha256, carrier
    raw: bytes = b""
    plan: str | None = None  # the id of its plan, for the id it is stored under
    rank: int = 0  # pages that others are named after are stored first

    def as_dict(self) -> dict:
        return {
            "rel": self.rel,
            "kind": self.kind,
            "slug": self.slug,
            "action": self.action,
            "docId": self.doc_id,
            "noteId": self.uid,
            "sha256": self.sha256,
            "size": self.size,
            "fileKey": self.file_key,
            "head": self.head,
        }


@dataclasses.dataclass
class Plan:
    items: list[Item]
    revisions: dict[str, bytes]  # sha256 -> verified bytes
    facts: dict
    payload: dict
    full: bool

    @property
    def hash(self) -> str:
        return _plan_hash(self.payload)


def _check_layout(context) -> None:
    layout = context.entry.layout
    if layout not in SUPPORTED_LAYOUTS:
        raise ResearchError(
            "CARRIER_UNSUPPORTED_LAYOUT",
            f"project {context.entry.id!r} uses the {layout!r} layout; only a "
            "vault or split project moves to the SQLite carrier",
            exit_code=2,
            remediation="a standalone project already starts on the SQLite "
            "carrier (`expnote project init NAME`)",
        )


_DOCS_COLLISION = re.compile(r"(^|/)@docs/(DOC|EV|AN)-[^/]+\.md$")


def _layout_migration_pending(project_id: str) -> bool:
    """An interrupted `project migrate-layout`, not a finished one.

    A completed conversion keeps its `split-backup/` (the way back, with the
    final store hashes) and must not block a carrier migration; only a journal
    that was never completed, explicitly marks a non-complete state, holds
    corrupt/invalid store hashes, or cannot be read waits to be restored."""
    journal = _state_dir(project_id) / "migration" / "split-backup" / "journal.json"
    if not journal.exists() and not journal.is_symlink():
        return False
    try:
        data = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(data, dict):
        return True
    state = data.get("state")
    if state is not None and state != "complete":
        return True
    stores = data.get("stores")
    if not isinstance(stores, dict):
        return True
    if not (set(stores) <= {"decisions.sqlite", "todos.sqlite"}):
        return True
    if not all(isinstance(v, str) and HEX64.fullmatch(v) for v in stores.values()):
        return True
    if state is None:
        if not (
            isinstance(data.get("vault"), str)
            and isinstance(data.get("sources"), dict)
            and isinstance(data.get("targets"), dict)
        ):
            return True
    return False


def _preflight(context, view) -> dict:
    """Refuse a project that is not clean enough to move; the facts otherwise."""
    from expnote.research.refs import refuse_pending_recovery

    project_id = context.entry.id
    refuse_pending_recovery(project_id)
    if _pending_path(project_id).exists():
        raise ResearchError(
            "CARRIER_MIGRATION_PENDING",
            "an earlier carrier migration did not finish",
            exit_code=5,
            remediation="expnote project carrier --restore --apply",
        )
    if _layout_migration_pending(project_id):
        raise ResearchError(
            "CARRIER_LAYOUT_MIGRATION_PENDING",
            "an interrupted layout migration waits to be restored",
            exit_code=5,
            remediation=f"expnote project restore-layout {project_id} --apply",
        )
    from expnote.research.storage import require_storage_ready

    try:
        require_storage_ready(context)
    except ResearchError as error:
        raise ResearchError(
            "CARRIER_STORAGE_MIGRATION_PENDING",
            "an interrupted storage migration waits to be restored",
            exit_code=5,
            remediation=error.remediation
            or f"expnote project restore-storage {project_id} --apply",
        ) from None
    conflicts = view.conn.execute(
        "SELECT COUNT(*) FROM files WHERE is_conflict=1"
    ).fetchone()[0]
    if conflicts:
        raise ResearchError(
            "CARRIER_SYNC_CONFLICTS",
            f"{conflicts} sync-conflict file(s) in the vault; resolve them first",
            exit_code=5,
            remediation="expnote check --level warn",
        )
    # The files on DISK, before the index hides any entry that sits at a
    # virtual path: a physical `@docs/<doc id>.md` collides with the store's listing.
    from expnote.research.index import walk_physical

    on_disk, _ = walk_physical(context)
    collisions = [
        e.rel for e in on_disk if e.kind == "md" and _DOCS_COLLISION.search(e.rel)
    ]
    if collisions:
        raise ResearchError(
            "CARRIER_VIRTUAL_COLLISION",
            "the vault holds file(s) at a path the SQLite carrier lists documents "
            f"under ({', '.join(sorted(collisions)[:5])})",
            exit_code=5,
            remediation="rename or move those files out of an `@docs/` folder",
            details={"paths": sorted(collisions)},
        )
    result = view.checks()
    fails = [f for f in result.findings if f.level == "FAIL"]
    if fails:
        raise ResearchError(
            "CARRIER_CHECK_FAILS",
            f"`expnote check` reports {len(fails)} FAIL finding(s); fix them first",
            exit_code=5,
            remediation="expnote check --level fail",
            details={"first": [f.as_dict() for f in fails[:5]]},
        )
    return {
        "checkFails": 0,
        "syncConflicts": 0,
        "pendingRecovery": False,
        "pendingMigration": False,
        "pendingLayoutMigration": False,
        "pendingStorageMigration": False,
    }


def _row_for(rows: list[dict], kind: str, key: str, uid: str | None, rel: str):
    """The registered row a note IS, by stable identity only: its note id, else
    its exact file key. Never by a loose stem match; an ambiguous or conflicting
    mapping is refused, not guessed."""
    by_uid = [r for r in rows if uid and r.get("note_uid") == uid]
    by_key = [r for r in rows if r["file_key"] == key]
    if len(by_uid) > 1:
        raise ResearchError(
            "CARRIER_AMBIGUOUS_IDENTITY",
            f"{rel}: note id {uid!r} is registered for {len(by_uid)} documents",
            exit_code=5,
            details={"candidates": [r["doc_id"] for r in by_uid]},
        )
    row = by_uid[0] if by_uid else (by_key[0] if by_key else None)
    if by_uid and by_key and by_uid[0]["doc_id"] != by_key[0]["doc_id"]:
        raise ResearchError(
            "CARRIER_CONFLICTING_IDENTITY",
            f"{rel}: its note id names {by_uid[0]['doc_id']} but its path is "
            f"registered as {by_key[0]['doc_id']}",
            exit_code=5,
            details={"candidates": [by_uid[0]["doc_id"], by_key[0]["doc_id"]]},
        )
    if row is not None and row["doc_kind"] != kind:
        raise ResearchError(
            "CARRIER_CONFLICTING_IDENTITY",
            f"{rel}: registered as {row['doc_id']} ({row['doc_kind']}), not {kind}",
            exit_code=5,
        )
    if row is not None and row.get("carrier") != "file":
        raise ResearchError(
            "CARRIER_CONFLICTING_IDENTITY",
            f"{rel}: {row['doc_id']} is already SQLite-carried; a second note "
            "with the same identity is in the vault",
            exit_code=5,
        )
    return row


def _read_revisions(project_id: str) -> dict[str, bytes]:
    """Every `revisions/<sha>.md`, verified against its own file name.

    A file that does not hash to its name is refused (never silently skipped):
    the bytes returned are the verified ones the backup and the import use."""
    directory = _state_dir(project_id) / "revisions"
    if not directory.is_dir():
        return {}
    out: dict[str, bytes] = {}
    bad: list[str] = []
    for path in sorted(directory.iterdir()):
        if path.suffix != ".md":
            continue
        if not HEX64.fullmatch(path.stem):
            bad.append(path.name)
            continue
        raw = _read_file(path, f"revision {path.name}")
        if raw is None or sha256_bytes(raw) != path.stem:
            bad.append(path.name)
            continue
        out[path.stem] = raw
    if bad:
        raise ResearchError(
            "CARRIER_REVISION_INVALID",
            f"{len(bad)} revision file(s) do not hash to their name: "
            f"{', '.join(bad[:5])}",
            exit_code=5,
            remediation="remove or repair them (`expnote doctor`), then run the "
            "dry run again",
            details={"files": bad},
        )
    return out


def _uid_of(note) -> str | None:
    uid = note.get("id") or note.get("record_id")
    return uid if isinstance(uid, str) and uid else None


def _shared_uids(resolved, notes, rows: list[dict]) -> set[str]:
    """Note ids carried by more than one candidate note. Such an id is refused
    when a registered document is named by it but none of the notes sits at that
    document's registered path (which note is the document would be a guess)."""
    from expnote.research.storage_paths import file_key

    groups: dict[str, list] = {}
    for note in notes:
        uid = _uid_of(note)
        if uid:
            groups.setdefault(uid, []).append(note)
    shared: set[str] = set()
    for uid, group in groups.items():
        if len(group) < 2:
            continue
        shared.add(uid)
        registered = [r for r in rows if r.get("note_uid") == uid]
        keys = {file_key(resolved, n.path) for n in group}
        for row in registered:
            if row["file_key"] not in keys:
                raise ResearchError(
                    "CARRIER_DUPLICATE_MAPPING",
                    f"note id {uid!r} is carried by {len(group)} notes "
                    f"({', '.join(sorted(n.rel for n in group)[:4])}) and none is "
                    f"at the registered path of {row['doc_id']}",
                    exit_code=5,
                    remediation="rename or remove the extra notes, or give each "
                    "its own id",
                )
    return shared


def build_plan(context, view, kinds: list[str], retire_files: bool = False) -> Plan:
    """The whole migration plan, with the bytes it will store."""
    from expnote.research.methodology_cli import _readonly_preview_store
    from expnote.research.storage_paths import file_key
    from expnote.research.workflow import digest

    resolved = context.resolved
    project_id = context.entry.id
    types = {t for k in kinds for t in KIND_TYPES[k]}
    items: list[Item] = []
    claimed: dict[str, str] = {}
    with _readonly_preview_store(project_id) as store:
        rows = [
            r for r in store.rows("discussion_docs") if r.get("topic_id") is None
        ]
        file_rows = [r for r in rows if r.get("carrier") == "file"]
        carried_slugs = {
            (r["slug"] or "").casefold(): r["doc_id"]
            for r in rows
            if r.get("carrier") == "sqlite"
        }
        taken_keys = {r["file_key"]: r["doc_id"] for r in rows}
        candidates = [
            n
            for n in sorted(view.snapshot.registry, key=lambda n: n.rel)
            if n.type in KIND_OF_TYPE and n.type in types and n.carrier != "sqlite"
        ]
        shared = _shared_uids(resolved, candidates, file_rows)
        for note in candidates:
            raw = _read_file(note.path, view.vault_rel(note))
            if raw is None:
                raise ResearchError(
                    "CARRIER_SOURCE_UNREADABLE",
                    f"cannot read {note.rel} (a missing file)",
                    exit_code=5,
                )
            kind = kind_for_type(note.type)
            key = file_key(resolved, note.path)
            uid = _uid_of(note)
            rel = view.vault_rel(note)
            # A note id several notes carry (an archived draft of a plan) cannot
            # identify one of them: only the exact registered path does.
            row = _row_for(file_rows, kind, key, None if uid in shared else uid, rel)
            if row is not None:
                if row["doc_id"] in claimed:
                    raise ResearchError(
                        "CARRIER_DUPLICATE_MAPPING",
                        f"{rel} and {claimed[row['doc_id']]} both map to "
                        f"{row['doc_id']}",
                        exit_code=5,
                    )
                claimed[row["doc_id"]] = rel
            other = taken_keys.get(key)
            if other is not None and (row is None or row["doc_id"] != other):
                raise ResearchError(
                    "CARRIER_CONFLICTING_IDENTITY",
                    f"{rel}: its path is already registered as {other}",
                    exit_code=5,
                )
            title = note.get("title")
            slug = note.stem
            clash = carried_slugs.get(slug.casefold())
            if clash is not None:
                raise ResearchError(
                    "CARRIER_SLUG_CLASH",
                    f"{rel}: a SQLite document named {slug!r} already exists "
                    f"({clash})",
                    exit_code=5,
                )
            items.append(
                Item(
                    rel=rel,
                    path=note.path,
                    file_key=key,
                    kind=kind,
                    slug=slug,
                    title=title if isinstance(title, str) and title else slug,
                    uid=uid,
                    sha256=digest(raw),
                    size=len(raw),
                    action="relink" if row else "create",
                    doc_id=row["doc_id"] if row else None,
                    head=(
                        {
                            "docId": row["doc_id"],
                            "versionSeq": row["current_version_seq"],
                            "sha256": row["current_sha256"],
                            "carrier": row["carrier"],
                        }
                        if row
                        else None
                    ),
                    raw=raw,
                    plan=plan_id_of(view, note),
                    rank=_CREATE_ORDER.get(note.type or "", 4),
                )
            )
    seen: dict[str, str] = {}
    for item in items:
        folded = item.slug.casefold()
        if folded in seen:
            raise ResearchError(
                "CARRIER_SLUG_CLASH",
                f"{item.rel} and {seen[folded]} would both be named {item.slug!r}",
                exit_code=5,
            )
        seen[folded] = item.rel
    revisions = _read_revisions(project_id)
    planned = {item.rel for item in items}
    remaining = sum(
        1
        for note in view.snapshot.registry
        if note.type in KIND_OF_TYPE
        and note.carrier != "sqlite"
        and view.vault_rel(note) not in planned
    )
    entry = context.entry
    payload = {
        "project": project_id,
        "to": "sqlite",
        "kinds": kinds,
        "retireFiles": bool(retire_files),
        "layout": entry.layout,
        "binding": {
            "carrier": entry.carrier,
            "vaultRoot": entry.vault_root,
            "projectDir": entry.project_dir,
        },
        "documents": [item.as_dict() for item in items],
        "revisions": sorted(revisions),
        # Whether this run flips the project's carrier: part of what is reviewed.
        "completes": remaining == 0,
    }
    return Plan(items, revisions, {}, payload, remaining == 0)


def compute_plan(context, kinds: list[str], retire_files: bool) -> Plan:
    """A fresh plan from a refreshed index (every preflight check runs)."""
    from expnote.research.refs import refuse_pending_recovery
    from expnote.research.view import open_view

    refuse_pending_recovery(context.entry.id)
    with open_view(context=context) as view:
        facts = _preflight(context, view)
        plan = build_plan(context, view, kinds, retire_files)
    plan.facts = facts
    return plan


# ---- backup, manifest ----------------------------------------------------------


def _save_manifest(directory: Path, manifest: dict) -> None:
    _write_atomic(
        directory / MANIFEST,
        (
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
    )


def _set_phase(directory: Path, manifest: dict, phase: str) -> None:
    manifest["phase"] = phase
    _save_manifest(directory, manifest)


def _write_backup(context, plan: Plan) -> tuple[Path, dict]:
    from expnote.research.registry import registry_path

    project_id = context.entry.id
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory = _backups_dir(project_id) / f"{BACKUP_PREFIX}{stamp}"
    directory.mkdir(parents=True)
    state = _state_dir(project_id)
    stores: dict[str, dict] = {}
    for name in ALLOWED_STORES:
        live = state / name
        if _read_file(live, name) is not None:
            _copy_db(live, directory / name)
            stores[name] = {
                "existed": True,
                "sha256": sha256_bytes((directory / name).read_bytes()),
            }
        else:
            stores[name] = {"existed": False}
    registry: dict = {"file": None}
    if registry_path().is_file():
        data = registry_path().read_bytes()
        _write_atomic(directory / REGISTRY_COPY, data)
        registry = {"file": REGISTRY_COPY, "sha256": sha256_bytes(data)}
    files = []
    for item in plan.items:
        _write_atomic(directory / "files" / item.rel, item.raw)
        files.append(
            {
                "rel": item.rel,
                "sha256": item.sha256,
                "docId": item.doc_id,
                "retired": False,
            }
        )
    revisions = sorted(plan.revisions)
    for sha, raw in plan.revisions.items():
        _write_atomic(directory / "revisions" / f"{sha}.md", raw)
    manifest = {
        "kind": "carrier-migrate",
        "version": MANIFEST_VERSION,
        "project": project_id,
        "createdAt": now_iso(),
        "planHash": plan.hash,
        "phase": "migrating",
        "backupId": uuid.uuid4().hex,
        "layout": context.entry.layout,
        "carrierBefore": context.entry.carrier,
        "stores": stores,
        "registry": registry,
        "files": files,
        "revisions": revisions,
    }
    _save_manifest(directory, manifest)
    return directory, manifest


def _backup_dirs(project_id: str) -> list[Path]:
    root = _backups_dir(project_id)
    if not root.is_dir() or root.is_symlink():
        return []
    return sorted(
        p
        for p in root.iterdir()
        if p.name.startswith(BACKUP_PREFIX) and p.is_dir() and not p.is_symlink()
    )


def _load_backup(project_id: str, given: str | None) -> tuple[Path, dict]:
    """The backup directory (always one of this project's own) and its manifest."""
    root = _backups_dir(project_id)
    if given:
        wanted = Path(given).expanduser()
        try:
            rel = wanted.relative_to(root) if wanted.is_absolute() else wanted
        except ValueError:
            raise ResearchError(
                "CARRIER_BACKUP_PATH",
                f"{given} is not inside this project's backups ({root})",
                exit_code=5,
            ) from None
        if len(rel.parts) != 1 or not rel.name.startswith(BACKUP_PREFIX):
            raise ResearchError(
                "CARRIER_BACKUP_PATH",
                f"{given} does not name a carrier-migrate backup of this project",
                exit_code=5,
            )
        directory = _within(root, rel.name, "backup directory")
    else:
        found = _backup_dirs(project_id)
        if not found:
            raise ResearchError(
                "NOT_FOUND",
                f"project {project_id!r} has no carrier-migrate backup",
                exit_code=3,
            )
        directory = found[-1]
    raw = _read_file(directory / MANIFEST, "backup manifest")
    if raw is None:
        raise ResearchError(
            "NOT_FOUND", f"{directory} is not a carrier-migrate backup", exit_code=3
        )
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ResearchError(
            "CARRIER_BACKUP_INVALID",
            f"{directory / MANIFEST} is not valid JSON",
            exit_code=5,
        ) from None
    if (
        not isinstance(manifest, dict)
        or manifest.get("kind") != "carrier-migrate"
        or manifest.get("project") != project_id
    ):
        raise ResearchError(
            "NOT_FOUND",
            f"{directory} is not a carrier-migrate backup of {project_id!r}",
            exit_code=3,
        )
    return directory, manifest


def _live_roots(context) -> list[Path]:
    """The folders a source note can live in: the project's own, never a
    sibling folder of a shared vault."""
    resolved = context.resolved
    roots = [resolved.project_dir]
    if resolved.research_dir is not None:
        roots.append(resolved.research_dir)
    return roots


def _live_path(context, source: str, what: str) -> Path:
    """Where a source note lives now, derived from the project (never from the
    manifest's say-so), inside the project's own folders, link-free."""
    physical = context.resolved.physical_path(source)
    lexical = Path(os.path.abspath(physical))
    for root in _live_roots(context):
        base = Path(os.path.abspath(root))
        if is_under(lexical, base):
            return _within(root, str(lexical.relative_to(base)), what)
    raise _rejected(what, PathGuardError(f"{source} lies outside the project"))


def _real_dir(path: Path, what: str) -> bool:
    """Whether `path` is a real directory; a link or a file there is an error.

    `resolve_within` resolves its ROOT before it inspects what is below, so a
    linked `files/` or `retired/` must be refused before anything is read
    through it."""
    if path.is_symlink():
        raise _rejected(what, PathGuardError(f"{path} is a symbolic link"))
    if not os.path.lexists(path):
        return False
    if not path.is_dir():
        raise _rejected(what, PathGuardError(f"{path} is not a directory"))
    return True


_TEMP_NAME = re.compile(r"\..+\.\d+\.tmp")


def _scan_tree(root: Path, what: str) -> set[str]:
    """The regular files below `root` (relative POSIX paths), links refused.

    The staging names `_write_atomic` leaves after a crash are not content."""
    found: set[str] = set()
    if not _real_dir(root, what):
        return found
    for base, dirs, names in os.walk(root, followlinks=False):
        for name in [*dirs, *names]:
            if os.path.islink(os.path.join(base, name)):
                raise _rejected(
                    what, PathGuardError(f"{Path(base) / name} is a symbolic link")
                )
        for name in names:
            path = Path(base) / name
            if _TEMP_NAME.fullmatch(name):
                continue
            if not path.is_file():
                raise _rejected(what, PathGuardError(f"{path} is not a regular file"))
            found.add(path.relative_to(root).as_posix())
    return found


@dataclasses.dataclass
class Verified:
    """A manifest checked end to end, with every path derived from the project."""

    directory: Path
    manifest: dict
    stores: dict[str, dict]  # name -> {existed, backup, live, sha256}
    files: list[dict]  # entry + live / archive / copy paths + state
    registry: Path | None
    registry_entry: object | None = None  # the project's backed-up ProjectEntry
    backup_id: str = ""


def _verify_manifest(context, directory: Path, manifest: dict) -> Verified:
    """Validate the whole manifest BEFORE anything is mutated.

    Checks structure and completeness, the allowlist of store names, containment
    and links of every path (the backup directory and its `files/` and
    `retired/` folders first), the checksum of every backed-up store and file,
    store integrity (`integrity_check`, `foreign_key_check`, schema version), the
    manifest against what the backup really holds, and the backed-up registry
    (valid TOML with this project's entry)."""
    from expnote.research.registry import load_registry

    project_id = context.entry.id
    state = _state_dir(project_id)

    def bad(why: str) -> ResearchError:
        return ResearchError(
            "CARRIER_BACKUP_INVALID",
            f"{directory.name}: {why}",
            exit_code=5,
            remediation="nothing was changed; pick another backup (--backup)",
        )

    if manifest.get("version") != MANIFEST_VERSION:
        raise bad(f"unsupported manifest version {manifest.get('version')!r}")
    phase = manifest.get("phase")
    if phase not in PHASES:
        raise bad(f"unknown phase {phase!r}")
    backup_id = manifest.get("backupId")
    if not isinstance(backup_id, str) or not re.fullmatch(r"[0-9a-f]{32}", backup_id):
        raise bad("the manifest has no backup id")
    # The directories themselves, before anything is resolved through them.
    if not _real_dir(_backups_dir(project_id), "backups directory"):
        raise bad("the backups directory is missing")
    directory = _within(_backups_dir(project_id), directory.name, "backup directory")
    if not _real_dir(directory, "backup directory"):
        raise bad("the backup directory is missing")
    for sub in ("files", "retired", "revisions"):
        _real_dir(directory / sub, f"backup {sub} directory")

    stores_in = manifest.get("stores")
    if not isinstance(stores_in, dict) or set(stores_in) != set(ALLOWED_STORES):
        raise bad("the store list is not the complete allowed one")
    stores: dict[str, dict] = {}
    for name in ALLOWED_STORES:
        info = stores_in[name]
        if not isinstance(info, dict) or not isinstance(info.get("existed"), bool):
            raise bad(f"store {name}: `existed` is not recorded")
        live = state / name  # strictly the project's own state directory
        entry = {"existed": info["existed"], "live": live, "backup": None}
        backup = _within(directory, name, f"backup store {name}")
        raw = _read_file(backup, f"backup store {name}")
        if info["existed"]:
            sha = info.get("sha256")
            if not isinstance(sha, str) or not HEX64.fullmatch(sha):
                raise bad(f"store {name}: no checksum")
            if raw is None:
                raise bad(f"store {name} is missing from the backup")
            if sha256_bytes(raw) != sha:
                raise bad(f"store {name} does not match its checksum")
            _verify_db(backup, name)
            entry.update(backup=backup, sha256=sha)
        elif raw is not None:
            raise bad(
                f"store {name} is in the backup but the manifest says it did not "
                "exist"
            )
        stores[name] = entry
    reg_info = manifest.get("registry")
    reg_sha = reg_info.get("sha256") if isinstance(reg_info, dict) else None
    if (
        not isinstance(reg_info, dict)
        or reg_info.get("file") != REGISTRY_COPY
        or not isinstance(reg_sha, str)
        or not HEX64.fullmatch(reg_sha)
    ):
        raise bad("the registry record is missing or incomplete")
    registry = _within(directory, REGISTRY_COPY, "backup registry")
    raw = _read_file(registry, "backup registry")
    if raw is None or sha256_bytes(raw) != reg_sha:
        raise bad("the registry copy is missing or does not match its checksum")
    try:
        old = load_registry(registry).projects.get(project_id)
    except ResearchError as error:
        raise bad(f"the registry copy is not valid: {error.message}") from None
    if (
        old is None
        or old.id != project_id
        or old.vault_id != context.entry.vault_id
        or old.layout != manifest.get("layout")
        or old.carrier != manifest.get("carrierBefore")
    ):
        raise bad("the registry copy has no valid entry for this project")
    from expnote.research.registry import revalidate

    try:
        revalidate(old)
    except ResearchError as error:
        raise bad(
            f"the backed-up project binding is invalid: {error.message}"
        ) from None
    files_in = manifest.get("files")
    if not isinstance(files_in, list):
        raise bad("no file list")
    declared: set[str] = set()
    for entry in files_in:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("rel"), str)
            or not isinstance(entry.get("retired"), bool)
            or not isinstance(entry.get("sha256"), str)
            or not HEX64.fullmatch(entry["sha256"])
            or not (entry.get("docId") is None or isinstance(entry["docId"], str))
            or ".." in PurePosixPath(entry["rel"]).parts
        ):
            raise bad("a file entry is malformed")
        if entry["rel"] in declared:
            raise bad(f"{entry['rel']} is listed twice")
        declared.add(entry["rel"])
    on_disk = _scan_tree(directory / "files", "backup file copies")
    if on_disk != declared:
        raise bad("the file list does not match the files the backup holds")
    archived_names = _scan_tree(directory / "retired", "backup archive")
    if archived_names - declared:
        raise bad("the archive holds a file the manifest does not list")
    files: list[dict] = []
    for entry in files_in:
        rel = entry["rel"]
        live = _live_path(context, rel, rel)
        copy = _within(directory, f"files/{rel}", f"backup copy of {rel}")
        archive = _within(directory, f"retired/{rel}", f"archive of {rel}")
        copied = _read_file(copy, f"backup copy of {rel}")
        if copied is None or sha256_bytes(copied) != entry["sha256"]:
            raise bad(f"the backup copy of {rel} is missing or does not match")
        archived = _read_file(archive, f"archive of {rel}")
        if archived is not None and sha256_bytes(archived) != entry["sha256"]:
            raise bad(f"the archived file {rel} does not match its checksum")
        files.append(
            {
                "entry": entry,
                "rel": rel,
                "live": live,
                "copy": copy,
                "archive": archive,
                "archived": archived is not None,
            }
        )
    return Verified(directory, manifest, stores, files, registry, old, backup_id)


# ---- migrate ---------------------------------------------------------------------


def _import_revisions(store, revisions: dict[str, bytes]) -> int:
    """Copy the verified `revisions/<sha>.md` bytes into `doc_texts` (a stored
    text is never rewritten)."""
    imported = 0
    for sha, raw in sorted(revisions.items()):
        known = store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
        ).fetchone()
        if known is None:
            store.conn.execute(
                "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES(?,?,?,?)",
                (sha, raw, len(raw), now_iso()),
            )
            imported += 1
        elif sha256_bytes(bytes(known[0])) != sha:
            raise ResearchError(
                "REVISION_INVALID",
                f"the stored text for {sha[:12]} does not hash to its key",
                exit_code=6,
            )
    return imported


def _migrate(context, plan: Plan) -> dict:
    """Run the plan. The caller holds the project write lock and made `plan`
    (and checked it) under that lock."""
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.index import refresh_index
    from expnote.research.registry import load_registry, save_registry
    from expnote.research.writeback import WriteContext, _append_audit

    project_id = context.entry.id
    ctx = WriteContext.for_project(context)
    items = plan.items
    backup, manifest = _write_backup(context, plan)
    _write_atomic(
        _pending_path(project_id),
        json.dumps(
            {
                "backup": backup.name,
                "backupId": manifest["backupId"],
                "at": now_iso(),
            }
        ).encode("utf-8"),
    )
    try:
        results = []
        store = AnnotationStore.open(project_id)
        try:
            with store.transaction():
                carrier = SqliteCarrier(store, actor=ctx.actor)
                for item in sorted(items, key=lambda i: i.rank):
                    if item.action == "relink":
                        done = carrier.adopt(
                            item.doc_id,
                            item.raw,
                            expected_sha256=(item.head or {}).get("sha256"),
                            file_key=item.file_key,
                            slug=item.slug,
                            title=item.title,
                            note_uid=item.uid,
                            source_rel=item.rel,
                        )
                    else:
                        done = carrier.create(
                            kind=item.kind,
                            slug=item.slug,
                            title=item.title,
                            data=item.raw,
                            note_uid=item.uid,
                            file_key=item.file_key,
                            source_rel=item.rel,
                            source="migration",
                            change_note="migrated to the SQLite carrier",
                            plan=item.plan,
                        )
                    results.append((item, done))
                imported = _import_revisions(store, plan.revisions)
                for item, done in results:
                    stored = SqliteCarrier(store).text_by_sha(done["sha256"])
                    if stored is None or sha256_bytes(stored) != item.sha256:
                        raise ResearchError(
                            "CARRIER_VERIFY_FAILED",
                            f"{item.rel}: the stored text does not hash to the "
                            "original",
                            exit_code=5,
                        )
        finally:
            store.conn.close()
        if plan.full:
            registry = load_registry()
            registry.projects[project_id].carrier = "sqlite"
            save_registry(registry)
        _append_audit(
            ctx,
            {
                "command": "project carrier",
                "op": "carrier-migrate",
                "path": None,
                "to": "sqlite",
                "planHash": plan.hash,
                "documents": [
                    {"rel": i.rel, "docId": d["docId"], "sha256": i.sha256}
                    for i, d in results
                ],
                "revisionsImported": imported,
                "backup": str(backup),
                "carrier": "sqlite" if plan.full else "file",
            },
        )
        # Every document the backup stands for is named, so a later retirement
        # can tell whether the store still carries it.
        by_rel = {entry["rel"]: entry for entry in manifest["files"]}
        for item, done in results:
            by_rel[item.rel]["docId"] = done["docId"]
        _set_phase(backup, manifest, "migrated")
    except BaseException as error:
        _rollback(context, backup, manifest, error)
        raise
    _pending_path(project_id).unlink(missing_ok=True)
    refresh_index(context)
    return {
        "backup": str(backup),
        "documents": [
            {**i.as_dict(), "docId": d["docId"], "versionSeq": d["versionSeq"]}
            for i, d in results
        ],
        "revisionsImported": imported,
        "carrier": "sqlite" if plan.full else "file",
        "originalsOnDisk": len(items),
    }


def _restore_stores(verified: Verified, state: Path) -> None:
    """Put the backed-up stores back (no process may hold them).

    Replacements are staged first (copy, fsync, checksum), then moved into
    place; a store that did not exist before the migration is removed with its
    sidecars, so it cannot shadow the restored file-backed notes."""
    staged: list[tuple[dict, Path]] = []
    stagings: list[Path] = []  # every name created, verified or not
    try:
        for name, info in verified.stores.items():
            if not info["existed"]:
                continue
            live: Path = info["live"]
            live.parent.mkdir(parents=True, exist_ok=True)
            tmp = live.with_name(f".{live.name}.restore-{os.getpid()}.tmp")
            tmp.unlink(missing_ok=True)
            stagings.append(tmp)
            shutil.copyfile(info["backup"], tmp)
            _fsync_path(tmp)
            if sha256_bytes(tmp.read_bytes()) != info["sha256"]:
                raise ResearchError(
                    "CARRIER_VERIFY_FAILED",
                    f"the staged copy of {name} does not verify",
                    exit_code=5,
                )
            staged.append((info, tmp))
    except BaseException:
        for tmp in stagings:
            tmp.unlink(missing_ok=True)
        raise
    for info in verified.stores.values():
        live = info["live"]
        if info["existed"]:
            continue
        for suffix in ("", "-wal", "-shm"):
            Path(f"{live}{suffix}").unlink(missing_ok=True)
    for info, tmp in staged:
        live = info["live"]
        for suffix in ("-wal", "-shm"):
            Path(f"{live}{suffix}").unlink(missing_ok=True)
        os.replace(tmp, live)
    _fsync_path(state)


def _restore_registry(context, verified: Verified) -> None:
    from expnote.research.registry import load_registry, save_registry

    old = verified.registry_entry  # parsed and validated before any mutation
    if old is None:
        return
    registry = load_registry()
    registry.projects[context.entry.id] = old
    save_registry(registry)


def _rollback(context, backup: Path, manifest: dict, cause: BaseException) -> None:
    """Undo an interrupted migration from its backup.

    A failed rollback is never swallowed and its recovery marker stays: the
    stores may be half restored, and `--restore --apply` is the way out."""
    try:
        verified = _verify_manifest(context, backup, manifest)
        _restore_stores(verified, _state_dir(context.entry.id))
        _restore_registry(context, verified)
        _set_phase(backup, manifest, "restored")
    except BaseException as error:  # noqa: BLE001 - surfaced below, marker kept
        raise ResearchError(
            "CARRIER_ROLLBACK_FAILED",
            f"the migration failed ({cause}) and rolling it back also failed: "
            f"{error}",
            exit_code=5,
            remediation="expnote project carrier --restore --apply "
            f"--backup {backup.name}",
            details={"backup": str(backup)},
        ) from cause
    _clear_pending(context.entry.id, manifest.get("backupId", ""))


# ---- retire / restore ----------------------------------------------------------------


def _inactive(phase, for_retire: bool, why: str = "") -> ResearchError:
    return ResearchError(
        "CARRIER_BACKUP_INACTIVE",
        f"this backup is {phase!r}, not an active migration"
        + (": --retire-files needs a migrated project" if for_retire else "")
        + (f" ({why})" if why else ""),
        exit_code=5,
        remediation="run `expnote project carrier --to sqlite` for a new backup",
    )


def _active_backup(context, verified: Verified, *, for_retire: bool) -> None:
    """The backup must describe the project as it is NOW.

    A phase says what the backup was when it last ran; for a retirement it must
    also still be true that the live store carries every document the backup
    stands for (same source identity and verified readable stored text, so
    restoring an earlier backup and reusing a DOC id cannot retire an uncarried
    original). For a restore, an already-`restored` backup is still accepted
    when it owns a stranded pending marker so cleanup can finish idempotently."""
    from expnote.research.carriers import readonly_conn, source_rel_of

    manifest = verified.manifest
    phase = manifest.get("phase")
    backup_id = manifest.get("backupId")
    ok = (
        ("migrated", "retiring", "retired")
        if for_retire
        else ("migrating", "migrated", "retiring", "retired", "restoring")
    )
    stranded_cleanup = False
    if not for_retire and phase == "restored" and backup_id:
        exists, marker = _pending_marker(context.entry.id)
        stranded_cleanup = (
            exists
            and isinstance(marker, dict)
            and marker.get("backupId") == backup_id
        )
    if (phase not in ok and not stranded_cleanup) or not backup_id:
        raise _inactive(phase, for_retire)
    if not for_retire:
        return
    ids = [f["entry"].get("docId") for f in verified.files]
    if not ids or any(not isinstance(i, str) or not i for i in ids):
        raise _inactive(phase, for_retire, "it records no document ids")
    rows_by_id: dict[str, tuple] = {}
    with readonly_conn(context.entry.id) as conn:
        if conn is not None:
            # `project ids` may have replaced an id the backup recorded.
            now = {current_id(conn, i) or i: i for i in ids}
            marks = ",".join("?" for _ in now)
            for row in conn.execute(
                "SELECT d.doc_id, d.fmt_json, d.current_sha256, t.body "
                "FROM discussion_docs d "
                "LEFT JOIN doc_texts t ON t.sha256 = d.current_sha256 "
                f"WHERE d.carrier='sqlite' AND d.topic_id IS NULL "
                f"AND d.doc_id IN ({marks})",
                list(now),
            ):
                rows_by_id[now[row[0]]] = row
    problems: list[str] = []
    for f in verified.files:
        doc_id = f["entry"]["docId"]
        row = rows_by_id.get(doc_id)
        if row is None:
            problems.append(f"{doc_id} is no longer carried")
            continue
        if source_rel_of(row[1]) != f["rel"]:
            problems.append(f"{doc_id} now belongs to a different document")
            continue
        if row[3] is None or sha256_bytes(bytes(row[3])) != row[2]:
            problems.append(f"{doc_id} has missing or damaged stored text")
    if problems:
        raise _inactive(
            phase,
            for_retire,
            "; ".join(problems[:5]),
        )


def _pending_marker(project_id: str):
    """(exists, marker dict or None when unreadable)."""
    path = _pending_path(project_id)
    if not os.path.lexists(path):
        return False, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True, None
    return True, data if isinstance(data, dict) else None


def _require_pending_owner(project_id: str, backup_id: str) -> None:
    """A pending-migration marker is cleared only by the backup that owns it."""
    exists, marker = _pending_marker(project_id)
    if not exists:
        return
    if marker is None:
        raise ResearchError(
            "CARRIER_PENDING_UNREADABLE",
            "the pending-migration marker cannot be read, so no backup can be "
            "shown to own it",
            exit_code=5,
            remediation=f"check and remove {_pending_path(project_id)}, then "
            "restore again",
        )
    if marker.get("backupId") != backup_id:
        raise ResearchError(
            "CARRIER_PENDING_OTHER_BACKUP",
            f"an unfinished migration ({marker.get('backup')}) owns the pending "
            "marker, not this backup",
            exit_code=5,
            remediation="expnote project carrier --restore --apply --backup "
            f"{marker.get('backup')}",
            details={"owner": marker.get("backup")},
        )


def _clear_pending(project_id: str, backup_id: str) -> None:
    exists, marker = _pending_marker(project_id)
    if exists and marker is not None and marker.get("backupId") == backup_id:
        _pending_path(project_id).unlink(missing_ok=True)


def _retire(context, given: str | None, *, apply: bool) -> dict:
    from expnote.research.index import refresh_index
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    ctx = WriteContext.for_project(context)
    retired, skipped = [], []
    with write_lock(ctx) if apply else contextlib.nullcontext():
        # Read, verified and judged under the lock: what runs is what is checked.
        backup, manifest = _load_backup(context.entry.id, given)
        verified = _verify_manifest(context, backup, manifest)
        _active_backup(context, verified, for_retire=True)
        backup, manifest = verified.directory, verified.manifest
        todo = [f for f in verified.files if not f["entry"]["retired"]]
        plan_rows = [
            {"rel": f["rel"], "to": f["archive"].relative_to(backup).as_posix()}
            for f in todo
        ]
        if apply and todo:
            # The durable plan first: a crash from here on resumes, not forgets.
            manifest["retirement"] = plan_rows
            _set_phase(backup, manifest, "retiring")
        for f in todo:
            entry = f["entry"]
            live: Path = f["live"]
            raw = _read_file(live, f["rel"])
            if raw is None and f["archived"]:
                # Moved before a crash: only the manifest lagged behind.
                retired.append({"rel": f["rel"], "to": str(f["archive"])})
                if apply:
                    entry["retired"] = True
                    _save_manifest(backup, manifest)
                continue
            if raw is None:
                skipped.append({"rel": f["rel"], "reason": "missing"})
            elif sha256_bytes(raw) != entry["sha256"]:
                skipped.append(
                    {"rel": f["rel"], "reason": "edited since the migration"}
                )
            else:
                retired.append({"rel": f["rel"], "to": str(f["archive"])})
                if apply:
                    _move_verified(live, f["archive"], entry["sha256"])
                    entry["retired"] = True
                    _save_manifest(backup, manifest)
        if apply and todo:
            if all(e["retired"] for e in manifest["files"]):
                _set_phase(backup, manifest, "retired")
            _append_audit(
                ctx,
                {
                    "command": "project carrier",
                    "op": "carrier-retire",
                    "path": None,
                    "files": [r["rel"] for r in retired],
                    "backup": str(backup),
                },
            )
    if apply and retired:
        refresh_index(context)
    return {
        "retired": retired,
        "skipped": skipped,
        "backup": str(backup),
        "phase": manifest.get("phase"),
    }


def _restore_file(f: dict) -> None:
    """Put one original back by COPYING it (the archive and the backup copy stay
    until the whole restore is durable): stage beside the target, fsync, verify,
    move into place. A file that is already there with the right bytes is left
    alone, which is what makes an interrupted restore safe to run again."""
    entry, live, rel = f["entry"], f["live"], f["rel"]
    sha = entry["sha256"]
    current = _read_file(live, rel)
    if current is not None:
        if sha256_bytes(current) != sha:
            raise ResearchError(
                "CARRIER_RESTORE_CONFLICT",
                f"{rel} is now a different file",
                exit_code=5,
                details={"files": [rel]},
            )
        return
    raw = _read_file(f["archive"], f"archive of {rel}") if f["archived"] else None
    if raw is None or sha256_bytes(raw) != sha:
        raw = _read_file(f["copy"], f"backup copy of {rel}")
    if raw is None or sha256_bytes(raw) != sha:
        raise ResearchError(
            "CARRIER_BACKUP_INVALID",
            f"neither the archive nor the backup copy of {rel} verifies",
            exit_code=5,
        )
    live.parent.mkdir(parents=True, exist_ok=True)
    tmp = live.with_name(f".{live.name}.restore-{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if _read_file(live, rel) is not None:
            raise ResearchError(
                "CARRIER_RESTORE_CONFLICT",
                f"{rel} appeared while it was being restored",
                exit_code=5,
                details={"files": [rel]},
            )
        os.replace(tmp, live)
    finally:
        tmp.unlink(missing_ok=True)
    _fsync_path(live.parent)


def _restore(context, given: str | None, *, apply: bool) -> dict:
    from expnote.research.index import refresh_index
    from expnote.research.registry import open_project
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    project_id = context.entry.id
    ctx = WriteContext.for_project(context)
    with write_lock(ctx) if apply else contextlib.nullcontext():
        # Loaded and verified under the lock, and everything is verified before
        # the first live path is touched.
        backup, manifest = _load_backup(project_id, given)
        verified = _verify_manifest(context, backup, manifest)
        _active_backup(context, verified, for_retire=False)
        backup, manifest = verified.directory, verified.manifest
        _require_pending_owner(project_id, verified.backup_id)
        # An original must come back when the manifest says it was retired AND
        # when the archive holds it (retired, manifest not yet updated).
        back = [f for f in verified.files if f["entry"]["retired"] or f["archived"]]
        conflicts = []
        for f in back:
            existing = _read_file(f["live"], f["rel"])
            if existing is not None and sha256_bytes(existing) != f["entry"]["sha256"]:
                conflicts.append(f["rel"])
        if conflicts:
            raise ResearchError(
                "CARRIER_RESTORE_CONFLICT",
                f"{len(conflicts)} retired file(s) would overwrite a different "
                f"file: {', '.join(conflicts[:5])}",
                exit_code=5,
                remediation="move or rename those files, then restore again; "
                "nothing was changed",
                details={"files": conflicts},
            )
        data = {
            "backup": str(backup),
            "stores": sorted(verified.stores),
            "registry": manifest.get("registry", {}).get("file"),
            "filesToRestore": [f["rel"] for f in back],
            "removesStores": sorted(
                n for n, i in verified.stores.items() if not i["existed"]
            ),
            "warning": "the store returns to its state at the backup: work saved "
            "in it since then is discarded",
        }
        if not apply:
            return data
        _set_phase(backup, manifest, "restoring")
        _restore_stores(verified, _state_dir(project_id))
        _restore_registry(context, verified)
        for f in back:
            _restore_file(f)
        for f in back:  # every original is back and verified: only now record it
            copied = _read_file(f["live"], f["rel"])
            if copied is None or sha256_bytes(copied) != f["entry"]["sha256"]:
                raise ResearchError(
                    "CARRIER_VERIFY_FAILED",
                    f"the restored {f['rel']} does not verify",
                    exit_code=5,
                )
        for f in back:
            f["entry"]["retired"] = False
        manifest["restoredAt"] = now_iso()
        _set_phase(backup, manifest, "restored")
        for f in back:  # the archive is dropped only once the manifest says so
            f["archive"].unlink(missing_ok=True)
        if (backup / "retired").is_dir():
            _fsync_path(backup / "retired")
        _append_audit(
            ctx,
            {
                "command": "project carrier",
                "op": "carrier-restore",
                "path": None,
                "backup": str(backup),
                "files": [f["rel"] for f in back],
            },
        )
        _clear_pending(project_id, verified.backup_id)
    refresh_index(open_project(project_id))
    return {**data, "skipped": [], "applied": True}


# ---- the command ----


def run_carrier(
    *,
    project: str | None,
    to: str | None,
    kinds: str | None,
    retire_files: bool,
    expected_plan_hash: str | None,
    restore: bool,
    backup: str | None,
    apply: bool,
    confirm_command: str | None = None,
) -> CommandResult:
    from expnote.research.refs import refuse_pending_recovery
    from expnote.research.registry import open_project

    if restore and (to or retire_files or kinds or expected_plan_hash):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            "--restore stands alone (with --backup and --apply)",
            exit_code=2,
        )
    if not restore and to is None and not retire_files:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "say what to do: --to sqlite, --retire-files or --restore",
            exit_code=2,
        )
    if to is not None and to != "sqlite":
        raise ResearchError("USAGE_BAD_VALUE", "--to takes sqlite", exit_code=2)
    context = open_project(project)
    project_id = context.entry.id
    if apply:
        what = (
            "restore the project from its carrier backup"
            if restore
            else "move the project's documents into the SQLite store"
            if to
            else "move the migrated source files into the backup"
        )
        _user_gate(project_id, what)
    # No read path may run (or look past) an interrupted two-store commit.
    refuse_pending_recovery(project_id)
    meta = {"project": project_id}
    if restore:
        data = _restore(context, backup, apply=apply)
        data.update(project=project_id, dryRun=not apply, applied=apply)
        if not apply:
            data["confirmCommand"] = confirm_command
            return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)
        return CommandResult(data, meta=meta)

    _check_layout(context)
    if to is None:  # --retire-files alone, after a migration
        data = _retire(context, backup, apply=apply)
        data.update(project=project_id, dryRun=not apply, applied=apply)
        if not apply:
            data["confirmCommand"] = confirm_command
            return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)
        return CommandResult(data, meta=meta)

    selected = parse_kinds(kinds)
    if not apply:
        plan = compute_plan(context, selected, retire_files)
        data = _plan_data(context, plan, selected, retire_files, apply=False)
        if not plan.items:
            data.update(nothingToDo=True, dryRun=False)
            return CommandResult(data, meta=meta)
        data["confirmCommand"] = confirm_command
        return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)

    from expnote.research.writeback import WriteContext, write_lock

    ctx = WriteContext.for_project(context)
    with write_lock(ctx):
        # The plan is made again under the lock, from a fresh index: what runs is
        # exactly what the planHash names, whatever changed since the dry run.
        context = open_project(project_id)
        plan = compute_plan(context, selected, retire_files)
        if expected_plan_hash and expected_plan_hash != plan.hash:
            raise ResearchError(
                "CONFLICT",
                "the project changed since this plan was made "
                f"(planHash {plan.hash[:12]}, expected {expected_plan_hash[:12]})",
                exit_code=5,
                remediation="run the dry run again and review the new plan",
                details={"planHash": plan.hash},
            )
        data = _plan_data(context, plan, selected, retire_files, apply=True)
        if not plan.items:
            data.update(nothingToDo=True, dryRun=False, applied=False)
            return CommandResult(data, meta=meta)
        done = _migrate(context, plan)
    data.update(done, applied=True, dryRun=False)
    if retire_files:
        context = open_project(project_id)
        data["retire"] = _retire(context, done["backup"], apply=True)
    return CommandResult(data, meta=meta)


def _plan_data(context, plan: Plan, selected, retire_files, *, apply: bool) -> dict:
    return {
        "project": context.entry.id,
        "from": context.entry.carrier,
        "to": "sqlite",
        "kinds": selected,
        "planHash": plan.hash,
        "preflight": plan.facts,
        "documents": plan.payload["documents"],
        "revisions": len(plan.revisions),
        "retireFiles": retire_files,
        "completes": plan.full,
        "dryRun": not apply,
        "applied": False,
    }


"""WebDAV backup and the sequential single-writer multi-machine switch.

One machine at a time holds the baton: `backup push` publishes a strict
whitelist of the local state as a new revision; the next machine runs
`backup pull`, works, and pushes again. A revision counter in the remote
`manifest.json` (written with `If-Match`) detects a machine that pushed or
pulled out of turn.

What a bundle holds (and nothing else):

- per project: `annotations.sqlite`, `decisions.sqlite`, `todos.sqlite` (each a
  consistent `Connection.backup()` copy, rollback journal, integrity-checked),
  `events.jsonl`, `profile.md`, `revisions/*.md`, `image-index.json` (the figures)
  and `asset-index.json` (`revisions/assets`: attachments of pages and registered
  figures) and `material-index.json` (the documents in its state folder: `ops/`,
  `templates/`, ...); of a detached project also `content-index.json` (its content
  root); the files live once per SHA-256 in packs on the remote (`backup_packs`);
- per linked workspace: `expnote.sqlite`, the sidecar `annotations.sqlite`,
  `config.toml`, `doc-assets/**`;
- `projects-manifest.json` (portable fields only, no host path),
  `config/document-capabilities.toml`, `research/events.jsonl`.

Never: derived indexes, `*.bak`, `*.pre-*.sqlite`, journals, migration folders,
spill, `*-wal`, `*-shm`, locks, `web-servers.json`, caches,
`backup-state.json`, `backup.toml`, `external-roots.json`, `run-media.json`
or the machine-local `projects.toml`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import tarfile
import tempfile
import time
import uuid
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from expnote.path_guard import (
    NotRegularFileError,
    PathGuardError,
    UnreadableFileError,
    open_regular_fd,
    resolve_within,
)
from expnote.research import backup_content, backup_material, backup_packs, webdav
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.registry import (
    ProjectEntry,
    Registry,
    ResolvedProject,
    load_registry,
    registry_path,
    revalidate,
    save_registry,
)
from expnote.research.webdav import (
    BackupConfig,
    HashingFile,
    WebDavClient,
    WebDavError,
    resolve_credentials,
)
from expnote.workspace import config_home, data_home

KIND = "expnote-webdav-backup"
STATE_KIND = "expnote-backup-state"
SCHEMA = 1
# The manifests' schema once a snapshot has a content root: an expnote that does not
# know `content-index.json` would prune those files, so it must refuse the remote.
CONTENT_SCHEMA = 2
# Likewise once a snapshot has a `material-index.json` or its files are in packs.
MATERIAL_SCHEMA = 3
STATE_FILE = "backup-state.json"
MANIFEST = "manifest.json"
GLOBAL_FILES = {
    "config/document-capabilities.toml": ("config", "document-capabilities.toml"),
    "research/events.jsonl": ("data", "research/events.jsonl"),
}
DRY_RUN_EXIT = 4
LOCK_TIMEOUT = 15.0
HASH_CHUNK = 1 << 20
MAX_UNPACKED_BYTES = 16 * 1024**3
MAX_MEMBER_BYTES = 8 * 1024**3
MAX_MEMBERS = 200_000
STALE_TMP_SECONDS = 24 * 3600

_ID = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_ALLOWED = re.compile(
    r"projects-manifest\.json"
    r"|config/document-capabilities\.toml"
    r"|research/events\.jsonl"
    rf"|projects/{_ID}/(?:annotations\.sqlite|decisions\.sqlite|todos\.sqlite"
    r"|events\.jsonl|profile\.md|(?:image|asset|content|material)-index\.json"
    r"|revisions/[^/]+\.md)"
    rf"|workspaces/{_ID}/(?:expnote\.sqlite|annotations\.sqlite|config\.toml"
    r"|doc-assets/[^/]+(?:/[^/]+)*)"
)
_EXCLUDED_LEAF = re.compile(
    r"(?:\.bak|-wal|-shm|\.lock|\.tmp|\.txbak)$|\.pre-.*\.sqlite$", re.IGNORECASE
)
# Machine-local or transient names that never travel, wherever they sit in a
# path (a nested `doc-assets/x/backup.toml` or `images/ops/a.png` included).
EXCLUDED_NAMES = frozenset(
    {
        "backup.toml",
        "projects.toml",
        "backup-state.json",
        "backup-auto.json",
        "webdav.key",
        "web-servers.json",
        "external-roots.json",
        "run-media.json",
    }
)
EXCLUDED_DIRS = frozenset({"index", "journal", "migration", "ops", "backups", "spill"})
SAFE_ID = re.compile(_ID)
WORKSPACE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SNAPSHOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
BUNDLE_PATH = re.compile(r"snapshots/[A-Za-z0-9][A-Za-z0-9._-]*\.tar\.gz")
LAYOUTS = frozenset({"vault", "split", "managed"})
CARRIERS = frozenset({"file", "sqlite"})
WEB_LOCK = ".expnote-web.lock"
SWAP_JOURNAL = "swap-journal.json"
# annotation/decision/todo stores, per arcname leaf
_SQLITE_LEAVES = {
    "annotations.sqlite": "annotations",
    "decisions.sqlite": "decisions",
    "todos.sqlite": "todos",
    "expnote.sqlite": "workspace",
}
# files that belong to an interrupted two-store commit of a replaced store
_RECOVERY_FILES = (".two_store_pending.json", ".annotations.sqlite.txbak")
PROJECT_STORES = ("annotations.sqlite", "decisions.sqlite", "todos.sqlite")


def excluded_segment(name: str) -> bool:
    """Whether one path segment is transient or machine-local (never bundled)."""
    low = name.lower()
    return (
        _EXCLUDED_LEAF.search(name) is not None
        or low in EXCLUDED_NAMES
        or low in EXCLUDED_DIRS
        or low.endswith("-cache")
    )


def allowed_member(name: str) -> bool:
    """Whether `name` is a path a bundle may hold (the strict whitelist)."""
    if not isinstance(name, str) or not name or len(name) > 1024:
        return False
    if name.startswith("/") or "\\" in name or "\0" in name:
        return False
    parts = name.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return False
    if _ALLOWED.fullmatch(name) is None:
        return False
    return not any(excluded_segment(p) for p in parts[2:]) and not (
        len(parts) == 1 and excluded_segment(parts[0])
    )


def safe_rel(rel: str) -> bool:
    """A relative POSIX path with no `.`/`..`/hidden/excluded component."""
    if not isinstance(rel, str) or not rel or "\0" in rel or "\\" in rel:
        return False
    if rel.startswith("/") or len(rel) > 1024:
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return False
    return not any(excluded_segment(p) for p in parts)


def _hex64(value: object) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def portable_id(value: object) -> bool:
    """A project id that is safe in a path and a bundle member name."""
    return (
        isinstance(value, str)
        and SAFE_ID.fullmatch(value) is not None
        and ".." not in value
        and len(value) <= 128
    )


def portable_workspace(value: object) -> bool:
    return (
        isinstance(value, str)
        and WORKSPACE_NAME.fullmatch(value) is not None
        and ".." not in value
    )


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _corrupt(message: str, **details) -> ResearchError:
    return ResearchError(
        "BACKUP_CORRUPT",
        message,
        exit_code=5,
        remediation="nothing local was changed; push again from the machine that "
        "holds the good state, or pull another revision with --rev",
        details=details,
    )


def _too_new(message: str, **details) -> ResearchError:
    return ResearchError(
        "BACKUP_SCHEMA_TOO_NEW",
        message,
        exit_code=5,
        remediation="upgrade expnote on this machine, then try again; nothing "
        "local was changed",
        details=details,
    )


# ---- the human gate ------------------------------------------------------------------


def require_user(verb: str) -> None:
    """`--apply` is the user's act: an interactive terminal and the verb typed."""
    from expnote.research import discuss_cli

    if not discuss_cli._interactive():
        raise ResearchError(
            "USER_ONLY",
            f"`backup {verb}` is the user's decision: --apply runs only in an "
            "interactive terminal with a typed confirmation",
            exit_code=5,
            remediation="the user runs this command in their own terminal; an "
            "agent only shows the dry run",
        )
    typed = discuss_cli.prompt_confirmation(f"Type '{verb}' to confirm")
    if typed.strip() != verb:
        raise ResearchError(
            "BACKUP_NOT_CONFIRMED",
            "the typed text does not match; nothing was changed",
            exit_code=5,
            remediation=f"run it again and type {verb} exactly",
        )


# ---- locks and the running-writer probe ----------------------------------------------


@contextlib.contextmanager
def _flock(
    path: Path, *, create: bool, timeout: float = LOCK_TIMEOUT
) -> Iterator[None]:
    """Hold `flock(path)`; without `create` a missing lock file is no lock."""
    if not create and not path.exists():
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")  # noqa: SIM115
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ResearchError(
                        "ENV_WRITE_LOCKED",
                        f"another expnote process holds {path.name}",
                        exit_code=6,
                        retryable=True,
                        remediation="retry in a few seconds",
                    ) from None
                time.sleep(0.05)
        yield
    finally:
        handle.close()


def web_servers_path() -> Path:
    return data_home() / "web-servers.json"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def live_web_servers() -> list[dict]:
    """Recorded `expnote web` servers whose pid is alive."""
    try:
        raw = json.loads(web_servers_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    live = []
    for record in raw.values() if isinstance(raw, dict) else []:
        pid = record.get("pid") if isinstance(record, dict) else None
        if isinstance(pid, int) and pid > 0 and _pid_alive(pid):
            live.append({"pid": pid, "port": record.get("port")})
    return sorted(live, key=lambda r: r["pid"])


def _server_running(message: str, **details) -> ResearchError:
    return ResearchError(
        "SYNC_SERVER_RUNNING",
        message,
        exit_code=5,
        remediation="stop `expnote web` and any other expnote command that writes "
        "(a stale web-servers.json can be removed), then try again; --force does "
        "not override this",
        details=details,
    )


def _known_workspaces(extra: list[str] | None = None) -> list[str]:
    names = set(extra or [])
    try:
        names.update(_workspace_names(load_registry()))
    except ResearchError:
        pass
    return sorted(n for n in names if portable_workspace(n))


def lock_files(
    extra_workspaces: list[str] | None = None,
    *,
    extra_projects: list[str] | None = None,
    include_missing: bool = False,
) -> list[Path]:
    """Every writer lock file: write locks, two-store locks of the project
    stores and of the workspaces, and the workspace migration locks (local and
    named in `extra_*`). When `include_missing` is set (pull apply), lock files
    for targets without one yet are included too so a first-time writer cannot
    start mid-pull."""
    found: set[Path] = set()
    state = _research_dir()
    found.update(state.glob("*/write.lock"))
    found.update((state / "projects").glob("*/.two_store.lock"))
    if include_missing:
        pids: set[str] = set(extra_projects or ())
        with contextlib.suppress(ResearchError):
            pids.update(load_registry().projects)
        if (state / "projects").is_dir():
            for child in (state / "projects").iterdir():
                if child.is_dir() and not child.is_symlink():
                    pids.add(child.name)
        for pid in pids:
            safe = pid.replace("/", "_")
            found.add(state / safe / "write.lock")
            found.add(state / "projects" / safe / ".two_store.lock")
    for name in _known_workspaces(extra_workspaces):
        wdir = _workspace_dir(name)
        if name not in (extra_workspaces or ()) and not wdir.is_dir():
            continue  # a registered workspace whose folder is gone has no writer
        found.add(wdir / ".two_store.lock")
        found.add(wdir / ".expnote.sqlite.migrate.lock")
    if include_missing:
        return sorted(found)
    return sorted(p for p in found if p.is_file())


def _store_files(extra_workspaces: list[str] | None = None) -> list[Path]:
    """The live SQLite stores a writer could hold a transaction on."""
    found: set[Path] = set()
    for leaf in PROJECT_STORES:
        found.update((_research_dir() / "projects").glob(f"*/{leaf}"))
    for name in _known_workspaces(extra_workspaces):
        wdir = _workspace_dir(name)
        found.update(wdir / leaf for leaf in ("expnote.sqlite", "annotations.sqlite"))
    return sorted(p for p in found if p.is_file() and not p.is_symlink())


def _probe_store_idle(path: Path) -> None:
    """Open a write transaction without waiting and roll it back: a store whose
    writer is mid-transaction is `SYNC_SERVER_RUNNING`."""
    try:
        conn = sqlite3.connect(path, timeout=0, isolation_level=None)
    except sqlite3.Error:
        return
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")
    except sqlite3.OperationalError as error:
        text = str(error).lower()
        if "locked" in text or "busy" in text:
            raise _server_running(
                f"{path.name} is being written by another process",
                store=path.name,
                dir=path.parent.name,
            ) from None
    except sqlite3.Error:
        pass  # not a readable database: the staged verification reports it
    finally:
        conn.close()


def _open_lock_nofollow(path: Path, *, create: bool) -> int | None:
    """Open a lock file without crossing symlinks (refusing non-regular files)."""
    root = _state_root(path, path.parent)
    try:
        resolve_within(root, path.relative_to(root))
    except (PathGuardError, ValueError):
        raise _unsafe_path(
            f"lock path {path.name} is unsafe or crosses a link"
        ) from None
    if create:
        _mkdir_safe(root, path.parent)
    elif not path.is_file():
        return None
    flags = os.O_RDWR | (os.O_CREAT if create else 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _unsafe_path(f"cannot open lock {path.name}: {error.strerror}") from None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise _unsafe_path(f"lock {path.name} is not a regular file")
    return fd


@contextlib.contextmanager
def hold_no_writers(
    extra_workspaces: list[str] | None = None,
    *,
    extra_projects: list[str] | None = None,
    probe_stores: bool = False,
    create_locks: bool = False,
) -> Iterator[None]:
    """Refuse (SYNC_SERVER_RUNNING) while a server runs or any writer lock is
    held; otherwise hold every lock for the duration (so nothing starts).

    Detected: detached servers (`web-servers.json` pids), any foreground
    `expnote web` (a shared flock on `.expnote-web.lock`), the project write and
    two-store locks, the workspace two-store and migration locks and, with
    `probe_stores`, an open write transaction on a store."""
    servers = live_web_servers()
    if servers:
        raise _server_running(
            "an expnote web server is running (pid "
            + ", ".join(str(s["pid"]) for s in servers)
            + ")",
            servers=servers,
        )
    with contextlib.ExitStack() as stack:
        web = data_home() / WEB_LOCK
        web_fd = _open_lock_nofollow(web, create=create_locks)
        if web_fd is not None:
            handle = stack.enter_context(os.fdopen(web_fd, "r+b"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise _server_running(
                    "a foreground `expnote web` is running", lock=WEB_LOCK
                ) from None
        for path in lock_files(
            extra_workspaces,
            extra_projects=extra_projects,
            include_missing=create_locks,
        ):
            fd = _open_lock_nofollow(path, create=create_locks)
            if fd is None:
                continue
            handle = stack.enter_context(os.fdopen(fd, "r+b"))
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise _server_running(
                    f"{path.name} is held by another process",
                    lock=path.name,
                    dir=path.parent.name,
                ) from None
        if probe_stores:
            for path in _store_files(extra_workspaces):
                _probe_store_idle(path)
        yield


# ---- locations -----------------------------------------------------------------------


def _research_dir() -> Path:
    return data_home() / "research"


def _project_dir(pid: str) -> Path:
    return _research_dir() / "projects" / pid.replace("/", "_")


def state_path() -> Path:
    return data_home() / STATE_FILE


def _workspace_dir(name: str) -> Path:
    from expnote.workspace import default_workspace_dir, list_workspaces

    for row in list_workspaces():
        if row["name"] == name:
            return Path(str(row["workspace_dir"])).expanduser()
    return default_workspace_dir(name)


def _workspace_names(registry: Registry) -> list[str]:
    from expnote.workspace import list_workspaces

    names: set[str] = set()
    for entry in registry.projects.values():
        names.update(entry.workspaces)
    names.update(str(row["name"]) for row in list_workspaces())
    root = data_home() / "workspaces"
    if root.is_dir():
        names.update(p.name for p in root.iterdir() if (p / "expnote.sqlite").is_file())
    return sorted(n for n in names if SAFE_ID.fullmatch(n))


# ---- hashing and staging -------------------------------------------------------------


def _unsafe_path(message: str, **details) -> ResearchError:
    return ResearchError(
        "BACKUP_PATH_UNSAFE",
        message,
        exit_code=5,
        remediation="replace the symbolic link or special file with a real folder "
        "or file (or remove it), then try again; nothing was changed",
        details=details,
    )


def _state_root(path: Path, fallback: Path) -> Path:
    """The expnote home `path` lives under (links below it are refused), or
    `fallback` for a folder elsewhere (a workspace kept outside the data home)."""
    for home in (data_home(), config_home()):
        try:
            path.relative_to(home)
        except ValueError:
            continue
        return home
    return fallback


def _check_plain(root: Path, path: Path, label: str) -> None:
    """No symbolic link between `root` and `path`, `path` itself included."""
    try:
        resolve_within(root, path.relative_to(root))
    except (PathGuardError, ValueError):
        raise _unsafe_path(f"{label} is, or sits behind, a symbolic link") from None


def _hash_regular(path: Path) -> tuple[str, int] | None:
    """(sha256, size) of a regular, non-symlink file; None if absent or not one."""
    try:
        fd = open_regular_fd(path)
    except (NotRegularFileError, UnreadableFileError):
        return None
    if fd is None:
        return None
    digest = hashlib.sha256()
    size = 0
    with os.fdopen(fd, "rb") as handle:
        while chunk := handle.read(HASH_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _stage_file(src: Path, dest: Path) -> tuple[str, int] | None:
    try:
        fd = open_regular_fd(src)
    except (NotRegularFileError, UnreadableFileError):
        return None
    if fd is None:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with os.fdopen(fd, "rb") as handle, open(dest, "wb") as out:
        while chunk := handle.read(HASH_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            out.write(chunk)
    return digest.hexdigest(), size


def _normalized_digest(path: Path) -> str:
    """SHA-256 of a SQLite file with the header fields that change on every
    copy (change counter, version-valid-for, library version) zeroed."""
    data = bytearray(path.read_bytes())
    if len(data) >= 100:
        data[24:28] = b"\0\0\0\0"
        data[92:100] = b"\0" * 8
    return hashlib.sha256(bytes(data)).hexdigest()


# ---- SQLite snapshots and verification -----------------------------------------------


def _supported_schema(kind: str) -> int:
    if kind == "annotations":
        from expnote.research import annotation_store

        return annotation_store.SCHEMA_VERSION
    if kind == "workspace":
        from expnote import db

        return db.SCHEMA_VERSION
    if kind == "decisions":
        from expnote.research import decision_store

        return decision_store.SCOPED_SCHEMA
    from expnote.research import todo_store

    return todo_store.STORE_SCHEMA


def _schema_of(conn: sqlite3.Connection, kind: str) -> tuple[str, int | None]:
    """("ok", n), ("missing", None) or ("malformed", None) for the schema number
    in the store's `meta` table (`schema_version`, or `schema` for the
    decision and todo stores)."""
    key = "schema_version" if kind in ("annotations", "workspace") else "schema"
    try:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    except sqlite3.Error:
        return "missing", None
    if row is None or row[0] is None:
        return "missing", None
    value = row[0]
    if isinstance(value, bytes):
        return "malformed", None
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,9}", text) or isinstance(value, float):
        return "malformed", None
    return "ok", int(text)


def verify_sqlite(path: Path, kind: str, label: str, *, strict: bool = False) -> None:
    """integrity_check, foreign_key_check, rollback journal and schema bound of
    a staged copy; BACKUP_CORRUPT or BACKUP_SCHEMA_TOO_NEW otherwise. `strict`
    (a pulled bundle) also demands a valid integer schema version 1..supported."""
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as error:
        raise _corrupt(f"{label} cannot be opened: {error}", file=label) from None
    try:
        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            raise _corrupt(f"{label} fails integrity_check", file=label)
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise _corrupt(f"{label} fails foreign_key_check", file=label)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "delete":
            raise _corrupt(f"{label} is not in rollback-journal mode", file=label)
        state, version = _schema_of(conn, kind)
        supported = _supported_schema(kind)
        if version is not None and version > supported:
            raise _too_new(
                f"{label} has schema version {version}, newer than the "
                f"{supported} this expnote understands",
                file=label,
                version=version,
                supported=supported,
            )
        if strict and (state != "ok" or version is None or version < 1):
            raise _corrupt(f"{label} has no valid schema version ({state})", file=label)
    except sqlite3.Error as error:
        raise _corrupt(f"{label} cannot be read: {error}", file=label) from None
    finally:
        conn.close()


def _snapshot_sqlite(src: Path, dest: Path, kind: str, label: str, root: Path) -> None:
    """A consistent `Connection.backup()` copy of `src`, as a rollback-journal
    file at `dest`, verified. Never migrates or writes `src`, never follows a
    link to it (pinning the descriptor across the backup to detect swaps), and
    never falls back to a writable connection."""
    _check_plain(root, src, label)
    try:
        fd = open_regular_fd(src)
    except PathGuardError:
        raise _unsafe_path(f"{label} is not a regular file") from None
    if fd is None:
        return
    try:
        pinned = os.fstat(fd)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.unlink(missing_ok=True)
        try:
            _check_plain(root, src, label)
            before = os.lstat(src)
            if not stat.S_ISREG(before.st_mode) or (before.st_dev, before.st_ino) != (
                pinned.st_dev,
                pinned.st_ino,
            ):
                raise _unsafe_path(f"{label} changed or became a symbolic link")
            source = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)
            try:
                source.execute("SELECT 1 FROM sqlite_master LIMIT 1")
                target = sqlite3.connect(dest)
                try:
                    source.backup(target)
                    target.execute("PRAGMA journal_mode=DELETE").fetchone()
                finally:
                    target.close()
            finally:
                source.close()
            _check_plain(root, src, label)
            after = os.lstat(src)
            if not stat.S_ISREG(after.st_mode) or (after.st_dev, after.st_ino) != (
                pinned.st_dev,
                pinned.st_ino,
            ):
                dest.unlink(missing_ok=True)
                raise _unsafe_path(f"{label} was replaced while being snapshotted")
        except ResearchError:
            dest.unlink(missing_ok=True)
            raise
        except sqlite3.OperationalError as error:
            raise ResearchError(
                "BACKUP_CORRUPT",
                f"{label} cannot be read without writing to it: {error}",
                exit_code=5,
                remediation="stop the expnote processes that use this store (a WAL "
                "database needs its -shm file), then try again",
                details={"file": label},
            ) from None
        except sqlite3.Error as error:
            raise _corrupt(f"{label} cannot be copied: {error}", file=label) from None
    finally:
        os.close(fd)
    verify_sqlite(dest, kind, label, strict=True)


# ---- collection ----------------------------------------------------------------------


@dataclasses.dataclass
class Member:
    arc: str
    path: Path
    sha256: str
    size: int
    digest: str  # what the fingerprint uses (normalized for SQLite)


@dataclasses.dataclass
class Collected:
    stage: Path
    assets: bool
    members: dict[str, Member] = dataclasses.field(default_factory=dict)
    images: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)
    # project -> the hashes in `revisions/assets`: attachments, registered figures
    assets_held: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    # detached project -> path below its content root -> hash
    contents: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)
    # project -> path of a document below its state folder -> hash
    materials: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)
    blob_sources: dict[str, Path] = dataclasses.field(default_factory=dict)
    blob_sizes: dict[str, int] = dataclasses.field(default_factory=dict)
    projects: list[dict] = dataclasses.field(default_factory=list)
    workspaces: list[str] = dataclasses.field(default_factory=list)
    warnings: list[dict] = dataclasses.field(default_factory=list)
    # vault projects restored here but not bound to a vault yet: their state is
    # still carried into every push (see `unresolvedProjects` in the state file)
    unresolved: dict[str, dict] = dataclasses.field(default_factory=dict)

    def warn(self, code: str, message: str) -> None:
        self.warnings.append({"code": code, "message": message})

    @property
    def has_state(self) -> bool:
        return bool(
            self.projects
            or self.workspaces
            or any(a.startswith(("projects/", "workspaces/")) for a in self.members)
        )

    @property
    def schema(self) -> int:
        """The oldest manifest schema that knows everything in this snapshot."""
        if self.materials and self.assets:
            return MATERIAL_SCHEMA
        return CONTENT_SCHEMA if self.contents else SCHEMA

    @property
    def fingerprint(self) -> str:
        lines = [
            f"{m.arc}\0{m.digest}"
            for m in self.members.values()
            if m.arc not in ("research/events.jsonl", "projects-manifest.json")
            and not m.arc.endswith(
                (
                    "/image-index.json",
                    "/asset-index.json",
                    f"/{backup_content.INDEX}",
                    f"/{backup_material.INDEX}",
                )
            )
        ]
        lines += [
            f"projects/{pid}/revisions/assets/{sha}"
            for pid, hashes in self.assets_held.items()
            for sha in hashes
        ]
        lines += [
            f"projects/{pid}/images/{rel}\0{sha}"
            for pid, files in self.images.items()
            for rel, sha in files.items()
        ]
        lines += [
            f"projects/{pid}/content/{rel}\0{sha}"
            for pid, files in self.contents.items()
            for rel, sha in files.items()
        ]
        lines += [
            f"projects/{pid}/material/{rel}\0{sha}"
            for pid, files in self.materials.items()
            for rel, sha in files.items()
        ]
        manifest = self.members.get("projects-manifest.json")
        if manifest:
            lines.append(f"projects-manifest.json\0{manifest.digest}")
        return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def _add_member(
    out: Collected,
    arc: str,
    src: Path,
    *,
    root: Path,
    sqlite_kind: str | None = None,
):
    if not allowed_member(arc):
        out.warn("WHITELIST_SKIPPED", f"{arc} is outside the backup whitelist")
        return
    dest = out.stage / "bundle" / arc
    if sqlite_kind:
        if not os.path.lexists(src):
            return
        _snapshot_sqlite(src, dest, sqlite_kind, arc, root)
        if not dest.is_file():
            return
        digest = _normalized_digest(dest)
        info = (hashlib.sha256(dest.read_bytes()).hexdigest(), dest.stat().st_size)
    else:
        try:
            _check_plain(root, src, arc)
        except ResearchError:
            if os.path.lexists(src):
                out.warn("NOT_REGULAR_SKIPPED", f"{arc}: sits behind a link")
            return
        info = _stage_file(src, dest)
        if info is None:
            if os.path.lexists(src):
                out.warn("NOT_REGULAR_SKIPPED", f"{arc}: a link or special file")
            return
        digest = info[0]
    out.members[arc] = Member(arc, dest, info[0], info[1], digest)


def _add_bytes(out: Collected, arc: str, body: bytes) -> None:
    dest = out.stage / "bundle" / arc
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    sha = hashlib.sha256(body).hexdigest()
    out.members[arc] = Member(arc, dest, sha, len(body), sha)


def _walk_regular(root: Path) -> Iterator[tuple[str, Path]]:
    """Regular, non-symlink files below `root` with no hidden or excluded
    (transient, machine-local) component."""
    if not root.is_dir() or root.is_symlink():
        return
    for base, dirs, files in os.walk(root, followlinks=False):
        here = Path(base)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and not excluded_segment(d)
            and not (here / d).is_symlink()
        )
        for name in sorted(files):
            path = here / name
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if (
                name.startswith(".")
                or excluded_segment(name)
                or not stat.S_ISREG(info.st_mode)
            ):
                continue
            yield path.relative_to(root).as_posix(), path


def _project_item(item: object) -> dict | None:
    """The portable fields of a project record, or None when it is not valid
    (an id or workspace name that is unsafe in a path, an unknown layout)."""
    if not isinstance(item, dict) or not portable_id(item.get("id")):
        return None
    layout, carrier = item.get("layout", "vault"), item.get("carrier", "file")
    workspaces = item.get("workspaces", [])
    if (
        not isinstance(layout, str)
        or not isinstance(carrier, str)
        or layout not in LAYOUTS
        or carrier not in CARRIERS
        or not isinstance(workspaces, list)
        or not all(portable_workspace(w) for w in workspaces)
        or not isinstance(item.get("name", item["id"]), str)
    ):
        return None
    return {
        "id": item["id"],
        "name": item.get("name") or item["id"],
        "layout": layout,
        "carrier": carrier,
        "workspaces": list(workspaces),
        **backup_content.clean({**item, "layout": layout}),
    }


def _unresolved_entry(item: dict) -> ProjectEntry:
    """A registry-shaped stand-in for a vault project that is not bound here."""
    if "content" in item:  # restored without its files
        return backup_content.entry_of(item)
    state = _project_dir(item["id"])
    return ProjectEntry(
        id=item["id"],
        name=item["name"],
        vault_id="",
        vault_root="",
        project_dir=str(state),
        images_dir=str(state / "images-restored"),
        profile_note=str(state / "profile.md"),
        workspaces=list(item["workspaces"]),
        layout=item["layout"],
        carrier=item["carrier"],
    )


def _project_images_dir(entry: ProjectEntry, out: Collected) -> Path | None:
    state = _project_dir(entry.id)
    restored = state / "images-restored"
    if entry.layout in ("managed", "split"):
        return state / "images"
    if not entry.vault_id:  # not bound to a vault: the restored figures
        return restored if restored.is_dir() else None
    try:
        resolved: ResolvedProject = revalidate(entry)
    except ResearchError as error:
        if restored.is_dir() and not restored.is_symlink():
            return restored
        out.warn(
            "IMAGES_SKIPPED",
            f"{entry.id}: the vault is unreachable, so its figures are not "
            f"included ({error.code})",
        )
        return None
    return resolved.images_dir


def _collect_project(
    out: Collected, entry: ProjectEntry, create_locks: bool, assume_locked: bool
) -> None:
    from expnote.research.refs import refuse_pending_recovery
    from expnote.research.writeback import WriteContext, write_lock

    pid = entry.id
    state = _project_dir(pid)
    out.projects.append(
        {
            "id": pid,
            "name": entry.name,
            "layout": entry.layout,
            "carrier": entry.carrier,
            "workspaces": list(entry.workspaces),
            **backup_content.binding(entry),
        }
    )
    if entry.detached:
        backup_content.collect(out, entry)
    if not state.is_dir():
        out.warn("PROJECT_STATE_MISSING", f"{pid}: no local state directory")
        return
    root = _state_root(state, state)
    prefix = f"projects/{pid}"
    with contextlib.ExitStack() as stack:
        if not assume_locked:
            if entry.vault_id:
                key = entry.vault_id.replace("/", "_")
                if create_locks:
                    context = WriteContext(pid, entry.vault_id, Path(entry.vault_root))
                    stack.enter_context(write_lock(context))
                else:
                    stack.enter_context(
                        _flock(_research_dir() / key / "write.lock", create=False)
                    )
            stack.enter_context(_flock(state / ".two_store.lock", create=create_locks))
        # inside the locks: a writer cannot start an interrupted commit between
        # this check and the copies below
        refuse_pending_recovery(pid)
        for leaf, kind in (
            ("annotations.sqlite", "annotations"),
            ("decisions.sqlite", "decisions"),
            ("todos.sqlite", "todos"),
        ):
            _add_member(
                out, f"{prefix}/{leaf}", state / leaf, root=root, sqlite_kind=kind
            )
        _add_member(out, f"{prefix}/events.jsonl", state / "events.jsonl", root=root)
        _add_member(out, f"{prefix}/profile.md", state / "profile.md", root=root)
        revisions = state / "revisions"
        if not os.path.lexists(revisions):
            _warn_lost_assets(out, pid, set())
        if revisions.is_dir() and not revisions.is_symlink():
            for name in sorted(os.listdir(revisions)):
                if name.endswith(".md"):
                    _add_member(
                        out, f"{prefix}/revisions/{name}", revisions / name, root=root
                    )
            _collect_assets(out, pid, revisions / "assets", root)
        backup_material.collect(out, pid, state)
    images_dir = _project_images_dir(entry, out)
    files: dict[str, str] = {}
    if images_dir is not None:
        try:
            if images_dir.is_relative_to(state):
                _check_plain(root, images_dir, f"{pid} figures")
            base = images_dir.resolve()
            for rel, path in _walk_regular(images_dir):
                try:
                    resolve_within(base, rel)
                except PathGuardError:
                    continue
                hashed = _hash_regular(path)
                if hashed is None or not safe_rel(rel):
                    continue
                files[rel] = hashed[0]
                out.blob_sources.setdefault(hashed[0], path)
                out.blob_sizes[hashed[0]] = hashed[1]
        except ResearchError:
            out.warn("IMAGES_SKIPPED", f"{pid}: the figures folder is behind a link")
        except OSError as error:
            out.warn("IMAGES_SKIPPED", f"{pid}: figures unreadable ({error.strerror})")
    out.images[pid] = files
    if out.assets and files:
        _add_bytes(
            out,
            f"{prefix}/image-index.json",
            (json.dumps(files, sort_keys=True, indent=1) + "\n").encode(),
        )


def _fields(item: dict, *names: str) -> dict:
    """These fields of a project, and `content` when it is detached."""
    return {k: item[k] for k in (*names, "content") if k != "content" or k in item}


def _held_assets(directory: Path) -> Iterator[tuple[str, int]]:
    """`(sha256, size)` of the files of `revisions/assets`, each named by its hash."""
    if not directory.is_dir() or directory.is_symlink():
        return
    for name in sorted(os.listdir(directory)):
        if SHA256.fullmatch(name):
            hashed = _hash_regular(directory / name)
            if hashed is not None and hashed[0] == name:
                yield hashed


def _warn_lost_assets(out: Collected, pid: str, held: set[str]) -> None:
    """Name the attachments and registered figures whose bytes are not in the backup."""
    from expnote.research import attachments
    from expnote.research.carriers import readonly_conn

    with readonly_conn(pid) as conn:
        needed = attachments.referenced(conn, pid)
    lost = sorted(needed.keys() - held)
    if lost:
        uses = "; ".join(f"{needed[sha][0]} ({sha[:12]})" for sha in lost[:5])
        out.warn(
            "ATTACHMENT_BYTES_MISSING",
            f"{pid}: {len(lost)} stored file(s) are missing or damaged and are not in "
            f"the snapshot: {uses}. `expnote attach verify {pid}` lists them all",
        )


def _collect_assets(out: Collected, pid: str, directory: Path, root: Path) -> None:
    """The attachments of the pages and the figures of registered evidence travel
    like the images: one blob per content, listed in `asset-index.json`."""
    if not os.path.lexists(directory):
        _warn_lost_assets(out, pid, set())
        return
    _check_plain(root, directory, f"{pid} attachments")
    held = []
    for sha, size in _held_assets(directory):
        held.append(sha)
        out.blob_sources.setdefault(sha, directory / sha)
        out.blob_sizes[sha] = size
    out.assets_held[pid] = held
    _warn_lost_assets(out, pid, set(held))
    if out.assets and held:
        _add_bytes(
            out,
            f"projects/{pid}/asset-index.json",
            (json.dumps({sha: sha for sha in held}, indent=1) + "\n").encode(),
        )


def _refuse_pending_workspace(wdir: Path, name: str) -> None:
    from expnote.research.annotation_store import TWO_STORE_BACKUP, TWO_STORE_MARKER

    pending = [n for n in (TWO_STORE_MARKER, TWO_STORE_BACKUP) if (wdir / n).exists()]
    if pending:
        raise ResearchError(
            "STORE_RECOVERY_PENDING",
            f"workspace {name}: an interrupted two-store commit waits for "
            f"recovery ({', '.join(pending)}); backup leaves it untouched",
            exit_code=5,
            remediation="run any expnote command that writes to the workspace "
            "(it completes the commit), then run backup again",
        )


def _collect_workspace(
    out: Collected, name: str, create_locks: bool, assume_locked: bool
) -> None:
    wdir = _workspace_dir(name)
    if not (wdir / "expnote.sqlite").is_file():
        return
    root = _state_root(wdir, wdir)
    prefix = f"workspaces/{name}"
    out.workspaces.append(name)
    with contextlib.ExitStack() as stack:
        if not assume_locked:
            stack.enter_context(_flock(wdir / ".two_store.lock", create=create_locks))
        _refuse_pending_workspace(wdir, name)
        _add_member(
            out, f"{prefix}/expnote.sqlite", wdir / "expnote.sqlite",
            root=root, sqlite_kind="workspace",
        )  # fmt: skip
        _add_member(
            out, f"{prefix}/annotations.sqlite", wdir / "annotations.sqlite",
            root=root, sqlite_kind="annotations",
        )  # fmt: skip
    _add_member(out, f"{prefix}/config.toml", wdir / "config.toml", root=root)
    for rel, path in _walk_regular(wdir / "doc-assets"):
        if safe_rel(rel):
            _add_member(out, f"{prefix}/doc-assets/{rel}", path, root=root)


def collect(
    stage: Path,
    *,
    assets: bool,
    create_locks: bool,
    assume_locked: bool = False,
    unresolved: dict | None = None,
) -> Collected:
    """Snapshot the whitelisted local state into `stage` (nothing live is
    written; `create_locks` is for an applying command, `assume_locked` when the
    caller already holds every writer lock). `unresolved` are the vault projects
    restored here and not bound yet: their state is carried along."""
    from expnote.research.runs import never_migrate

    registry = load_registry()
    out = Collected(stage=stage, assets=assets)
    kept: dict[str, dict] = {}
    for pid, item in sorted((unresolved or {}).items()):
        clean = _project_item(item)
        if clean is not None and clean["id"] == pid and pid not in registry.projects:
            kept[pid] = clean
    out.unresolved = kept
    with never_migrate():
        for pid in sorted(registry.projects):
            if not portable_id(pid):
                out.warn("PROJECT_ID_SKIPPED", f"project id {pid!r} is not portable")
                continue
            _collect_project(out, registry.projects[pid], create_locks, assume_locked)
        for pid in sorted(kept):
            _collect_project(
                out, _unresolved_entry(kept[pid]), create_locks, assume_locked
            )
        extra = {w for item in kept.values() for w in item["workspaces"]}
        for name in sorted(set(_workspace_names(registry)) | extra):
            _collect_workspace(out, name, create_locks, assume_locked)
    projects_dir = _research_dir() / "projects"
    if projects_dir.is_dir():
        for path in sorted(projects_dir.iterdir()):
            if (
                path.is_dir()
                and path.name not in registry.projects
                and path.name not in kept
            ):
                out.warn(
                    "UNREGISTERED_STATE_SKIPPED",
                    f"{path.name}: state without a registered project is not "
                    "included (register it, then push again)",
                )
    manifest = {
        "schemaVersion": out.schema,
        "activeProject": (
            registry.active_project
            if registry.active_project in registry.projects
            else None
        ),  # fmt: skip
        "projects": sorted(
            (
                _fields(p, "id", "name", "layout", "carrier", "workspaces")
                for p in out.projects
            ),
            key=lambda p: p["id"],
        ),
    }
    _add_bytes(
        out,
        "projects-manifest.json",
        (json.dumps(manifest, sort_keys=True, indent=1) + "\n").encode(),
    )
    for arc, (where, rel) in GLOBAL_FILES.items():
        home = config_home() if where == "config" else data_home()
        _add_member(out, arc, home / rel, root=home)
    return out


# ---- the bundle ----------------------------------------------------------------------


def build_bundle(collected: Collected, dest: Path) -> tuple[str, int]:
    """A deterministic `.tar.gz` of the collected members: (sha256, bytes)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as raw:
        gz = gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6
        )
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for arc in sorted(collected.members):
                member = collected.members[arc]
                if not allowed_member(arc):
                    raise _corrupt(f"{arc} is outside the backup whitelist")
                info = tarfile.TarInfo(arc)
                info.size = member.size
                info.mtime = 0
                info.mode = 0o644
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                with open(member.path, "rb") as handle:
                    tar.addfile(info, handle)
        gz.close()
    return _file_sha(dest), dest.stat().st_size


def _file_sha(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(HASH_CHUNK):
            sha.update(chunk)
    return sha.hexdigest()


def safe_extract(bundle: Path, dest: Path) -> dict[str, int]:
    """Extract a downloaded bundle into `dest`, refusing anything that is not a
    plain whitelisted regular file (links, devices, absolute or `..` names)."""
    sizes: dict[str, int] = {}
    total = 0
    try:
        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar:
                name = member.name
                if not member.isreg():
                    raise _corrupt(f"the bundle holds a non-file member ({name!r})")
                if not allowed_member(name):
                    raise _corrupt("the bundle holds a member outside the whitelist")
                if name in sizes or len(sizes) >= MAX_MEMBERS:
                    raise _corrupt("the bundle repeats a member or holds too many")
                if member.size > MAX_MEMBER_BYTES:
                    raise _corrupt("a bundle member is implausibly large")
                target = dest / name
                try:
                    resolve_within(dest, name)
                except PathGuardError:
                    raise _corrupt(
                        "the bundle holds a member that leaves its folder"
                    ) from None
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise _corrupt(f"cannot read member {name!r}")
                written = 0
                with source, open(target, "xb") as out:
                    while chunk := source.read(HASH_CHUNK):
                        written += len(chunk)
                        total += len(chunk)
                        if written > member.size or total > MAX_UNPACKED_BYTES:
                            raise _corrupt("the bundle expands beyond its stated size")
                        out.write(chunk)
                if written != member.size:
                    raise _corrupt(f"member {name!r} is truncated")
                sizes[name] = written
    except (tarfile.TarError, EOFError, OSError, gzip.BadGzipFile) as error:
        if isinstance(error, ResearchError):
            raise
        raise _corrupt(f"the bundle cannot be read: {error}") from None
    return sizes


def read_image_index(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _corrupt("an image-index.json is not valid JSON") from None
    if not isinstance(data, dict):
        raise _corrupt("an image-index.json is not an object")
    for rel, sha in data.items():
        if not safe_rel(rel) or not isinstance(sha, str) or not SHA256.fullmatch(sha):
            raise _corrupt("an image-index.json holds an unsafe path or hash")
    return data


# ---- the local sync state ------------------------------------------------------------


def load_state(config: BackupConfig | None = None) -> dict | None:
    """The local sync state, None if never synced with this remote; a corrupt
    file is CONFIG_INVALID (a pull would otherwise skip its dirty check)."""
    path = state_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise _state_invalid(f"cannot be read: {error}") from None
    try:
        data = json.loads(text)
    except ValueError as error:
        raise _state_invalid(f"is not valid JSON: {error}") from None
    if (
        not isinstance(data, dict)
        or data.get("kind") != STATE_KIND
        or type(data.get("lastSyncedRevision")) is not int
    ):
        raise _state_invalid("is not a backup state file")
    if config is not None and data.get("remoteUrl") != config.remote_id:
        return None
    return data


def _state_invalid(why: str) -> ResearchError:
    return ResearchError(
        "CONFIG_INVALID",
        f"{STATE_FILE} {why}",
        exit_code=6,
        remediation=f"remove {state_path()} to treat this machine as never "
        "synced, then run `expnote backup status`",
        details={"path": str(state_path())},
    )


def save_state(config: BackupConfig, **fields) -> dict:
    state = {
        "kind": STATE_KIND,
        "schemaVersion": SCHEMA,
        "remoteUrl": config.remote_id,
        **fields,
    }
    webdav.write_private(
        state_path(), (json.dumps(state, sort_keys=True, indent=2) + "\n").encode()
    )
    return state


def audit(op: str, payload: dict) -> list[dict]:
    """One line in the research-wide events.jsonl; a failure is a warning."""
    from expnote.research import external_roots

    try:
        external_roots.audit(op, {"actor": "cli-user", **payload})
    except OSError as error:
        return [
            {
                "code": "AUDIT_WRITE_FAILED",
                "message": f"the change was made, but its audit line was not "
                f"written: {error}",
            }
        ]
    return []


# ---- the remote ----------------------------------------------------------------------


def connect(*, need_password: bool = True) -> tuple[BackupConfig, WebDavClient]:
    config = webdav.load_config()
    assert config is not None
    credentials = resolve_credentials(config)
    client = WebDavClient(config, credentials)
    return config, client


def _validate_snapshot(entry: object, where: str) -> dict:
    """A snapshot record (the manifest head or a history row), fully checked."""
    if not isinstance(entry, dict):
        raise _corrupt(f"the remote manifest.json {where} is malformed")
    revision = entry.get("revision")
    bytes_ = entry.get("bundleBytes")
    snapshot = entry.get("snapshotId")
    bundle = entry.get("bundlePath")
    if (
        type(revision) is not int
        or revision < 1
        or not isinstance(snapshot, str)
        or SNAPSHOT_ID.fullmatch(snapshot) is None
        or not isinstance(bundle, str)
        or BUNDLE_PATH.fullmatch(bundle) is None
        or not _hex64(entry.get("bundleSha256"))
        or not isinstance(entry.get("assetsIncluded"), bool)
        or (bytes_ is not None and (type(bytes_) is not int or bytes_ < 0))
    ):
        raise _corrupt(f"the remote manifest.json {where} is malformed")
    projects = entry.get("projects")
    if projects is not None:
        if not isinstance(projects, list) or any(
            _project_item(p) is None for p in projects
        ):
            raise _corrupt(f"the remote manifest.json {where} projects are malformed")
    workspaces = entry.get("workspaces")
    if workspaces is not None:
        if not isinstance(workspaces, list) or not all(
            portable_workspace(w) for w in workspaces
        ):
            raise _corrupt(f"the remote manifest.json {where} workspaces are malformed")
    return entry


def _sanitize_manifest(manifest: dict, client: WebDavClient) -> dict:
    """Redact any server-supplied display fields before they reach output/logs."""
    out = dict(manifest)
    for key in ("deviceId", "hostname", "createdAt", "prunedBy", "prunedAt"):
        if isinstance(out.get(key), str):
            out[key] = client.redact(out[key])
    if isinstance(out.get("history"), list):
        cleaned = []
        for row in out["history"]:
            if isinstance(row, dict):
                copy = dict(row)
                for key in ("deviceId", "hostname", "createdAt"):
                    if isinstance(copy.get(key), str):
                        copy[key] = client.redact(copy[key])
                cleaned.append(copy)
            else:
                cleaned.append(row)
        out["history"] = cleaned
    return out


def _parse_manifest(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _corrupt("the remote manifest.json is not valid JSON") from None
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise _corrupt("the remote manifest.json is not an expnote backup manifest")
    version = data.get("schemaVersion")
    if type(version) is not int:
        raise _corrupt("the remote manifest.json is malformed")
    if version > MATERIAL_SCHEMA:
        raise _too_new("the remote backup uses a newer manifest schema")
    if version < SCHEMA:
        raise _corrupt("the remote manifest.json is malformed")
    _validate_snapshot(data, "head")
    if not isinstance(data.get("deviceId"), str):
        raise _corrupt("the remote manifest.json is malformed")
    history = data.get("history", [])
    if not isinstance(history, list):
        raise _corrupt("the remote manifest.json history is malformed")
    seen = {data["revision"]}
    for row in history:
        _validate_snapshot(row, "history")
        if row["revision"] >= data["revision"] or row["revision"] in seen:
            raise _corrupt(
                "the remote manifest.json history has a repeated or future revision"
            )
        seen.add(row["revision"])
    packs = data.get("packs", {})
    if not backup_packs.valid(packs):
        raise _corrupt("the remote manifest.json packs are malformed")
    where = backup_packs.locate(packs)
    blobs = data.get("blobs", {})
    if not isinstance(blobs, dict):
        raise _corrupt("the remote manifest.json blobs are malformed")
    for sha, info in blobs.items():
        if (
            not _hex64(sha)
            or not isinstance(info, dict)
            or info.get("path")
            != (backup_packs.path_of(where[sha]) if sha in where else _blob_path(sha))
            or type(info.get("bytes")) is not int
            or info["bytes"] < 0
        ):
            raise _corrupt("the remote manifest.json blobs are malformed")
    return data


def fetch_manifest(client: WebDavClient) -> tuple[dict | None, str | None]:
    """(manifest, etag), or (None, None) when the remote holds none yet."""
    try:
        raw, etag = client.get(MANIFEST, max_bytes=webdav.MAX_MANIFEST_BYTES)
    except WebDavError as error:
        if error.status == 404:
            return None, None
        raise
    manifest = _sanitize_manifest(_parse_manifest(raw), client)
    if not etag:
        raise ResearchError(
            "BACKUP_REMOTE_UNSUPPORTED",
            "the server returns no ETag for manifest.json, so two machines cannot "
            "be told apart safely",
            exit_code=6,
            remediation="run `expnote backup doctor`; a WebDAV server with ETag "
            "and If-Match support is required",
        )
    return manifest, etag


def _history_entry(manifest: dict) -> dict:
    keys = (
        "revision", "snapshotId", "deviceId", "hostname", "createdAt",
        "bundlePath", "bundleSha256", "bundleBytes", "assetsIncluded",
        "projects", "workspaces",
    )  # fmt: skip
    entry = {k: manifest.get(k) for k in keys}
    # The packs it needs, so that a later clean-up need not download it to know.
    names = {
        backup_packs.name_of(info["path"].rsplit("/", 1)[-1])
        for info in (manifest.get("blobs") or {}).values()
    }
    if None not in names:
        entry["packs"] = sorted(names)
    return entry


def _all_snapshots(manifest: dict) -> list[dict]:
    rows = [e for e in manifest.get("history", []) if isinstance(e, dict)]
    rows.append(_history_entry(manifest))
    return sorted(rows, key=lambda e: e.get("revision") or 0)


def _verify_remote_blob_content(
    client: WebDavClient, dest: str, *, expect_sha: str, expect_size: int
) -> None:
    """Download a remote blob and verify both its length and SHA-256."""
    with tempfile.NamedTemporaryFile(prefix="expnote-blob-verify-", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        got_sha, got_size, _ = _fetch_file(
            client, dest, tmp_path, webdav.MAX_PACK_BYTES, "a remote figure"
        )
    finally:
        tmp_path.unlink(missing_ok=True)
    if got_size != expect_size:
        raise _remote_blob_damaged(dest, got_size, expect_size)
    if got_sha != expect_sha:
        raise ResearchError(
            "BACKUP_CORRUPT",
            f"the remote figure {dest} failed SHA-256 verification",
            exit_code=5,
            remediation="remove or repair the damaged remote figure and push again",
            details={"path": dest, "expected": expect_sha, "got": got_sha},
        )


def _upload(
    client: WebDavClient,
    source: Path,
    dest: str,
    *,
    expect_sha: str,
    expect_size: int | None = None,
    immutable: bool = False,
) -> None:
    """PUT `source` to `tmp/<uuid>`, check what was sent, then MOVE it to `dest`
    with `Overwrite: F`. For an immutable file a `412`, or the `409` some servers
    answer instead, is accepted only when the file is there and its length AND SHA-256
    are verified."""
    tmp = f"tmp/{uuid.uuid4().hex}"
    fd = open_regular_fd(source)
    if fd is None:
        raise ResearchError(
            "BACKUP_SOURCE_CHANGED",
            f"{source.name} disappeared while it was being uploaded",
            exit_code=5,
        )
    with os.fdopen(fd, "rb") as handle:
        hashing = HashingFile(handle)
        client.put(tmp, hashing)
    try:
        if hashing.hexdigest() != expect_sha:
            raise ResearchError(
                "BACKUP_SOURCE_CHANGED",
                f"{source.name} changed while it was being uploaded; nothing was "
                "published",
                exit_code=5,
                remediation="run the push again when nothing is writing",
            )
        client.move(tmp, dest, overwrite=False)
    except WebDavError as error:
        with contextlib.suppress(ResearchError):
            client.delete(tmp)
        if immutable and error.status in (409, 412):
            info = client.head(dest)
            if info is None:
                raise
            if (
                expect_size is not None
                and info["bytes"] is not None
                and info["bytes"] != expect_size
            ):
                raise _remote_blob_damaged(dest, info["bytes"], expect_size) from None
            if expect_size is not None:
                _verify_remote_blob_content(
                    client, dest, expect_sha=expect_sha, expect_size=expect_size
                )
            return
        raise
    except BaseException:
        with contextlib.suppress(ResearchError):
            client.delete(tmp)
        raise


def _remote_blob_damaged(path: str, got: int, want: int) -> ResearchError:
    return ResearchError(
        "BACKUP_CORRUPT",
        f"the remote figure {path} is {got} bytes, expected {want}: it is "
        "truncated or damaged",
        exit_code=5,
        remediation="delete that file on the remote (it is only a cache of the "
        "figure), then push again",
        details={"path": path},
    )


def _blob_path(sha: str) -> str:
    return f"blobs/{sha[:2]}/{sha}"


# ---- status --------------------------------------------------------------------------


def _unresolved(state: dict | None) -> dict:
    """The vault projects this machine restored but has not bound to a vault."""
    raw = (state or {}).get("unresolvedProjects")
    return raw if isinstance(raw, dict) else {}


def _is_dirty(collected: Collected, state: dict | None) -> bool:
    """Whether local state differs from what this machine last synced."""
    if state is None:
        return collected.has_state
    return state.get("lastLocalFingerprint") != collected.fingerprint


def _sync_state(
    remote: dict | None, state: dict | None, dirty: bool, has_state: bool
) -> str:
    if remote is None:
        return "uninitialized"
    if state is None:
        return "diverged" if has_state else "behind"
    last = state["lastSyncedRevision"]
    if last == remote["revision"]:
        return "ahead" if dirty else "in-sync"
    if last < remote["revision"]:
        return "diverged" if dirty else "behind"
    return "diverged"


def _remote_view(remote: dict | None) -> dict | None:
    if remote is None:
        return None
    return {
        "revision": remote["revision"],
        "snapshotId": remote.get("snapshotId"),
        "deviceId": remote.get("deviceId"),
        "hostname": remote.get("hostname"),
        "createdAt": remote.get("createdAt"),
    }


def status() -> CommandResult:
    config, client = connect()
    state = load_state(config)
    remote, _ = fetch_manifest(client)
    with tempfile.TemporaryDirectory(prefix="expnote-backup-") as tmp:
        col = collect(
            Path(tmp), assets=True, create_locks=False, unresolved=_unresolved(state)
        )
        dirty = _is_dirty(col, state)
        condition = _sync_state(remote, state, dirty, col.has_state)
        data = {
            "state": condition,
            "remote": _remote_view(remote),
            "local": {
                "deviceId": config.device_id,
                "lastSyncedRevision": state["lastSyncedRevision"] if state else None,
                "lastSnapshotId": state.get("lastSnapshotId") if state else None,
                "lastSyncedAt": state.get("lastSyncedAt") if state else None,
                "dirty": dirty,
                "projects": sorted(p["id"] for p in col.projects),
                "workspaces": col.workspaces,
            },
            "credentialSource": client.credential_source,
            "remoteUrl": config.remote_id,
            "next": {
                "uninitialized": "expnote backup push",
                "behind": "expnote backup pull",
                "ahead": "expnote backup push",
                "diverged": "pull (--force) or push (--force) deliberately; the "
                "other side holds changes this machine lacks",
                "in-sync": "nothing to do",
            }[condition],
        }
        return CommandResult(data, warnings=col.warnings + interrupted_swaps())


# ---- push ----------------------------------------------------------------------------


def _remote_changed(message: str, **details) -> ResearchError:
    return ResearchError(
        "SYNC_REMOTE_CHANGED",
        message,
        exit_code=5,
        remediation="run `expnote backup status`; `expnote backup pull` takes the "
        "remote revision first (--force pushes over it on purpose)",
        details=details,
    )


def _guard_remote(remote: dict | None, state: dict | None, force: bool) -> None:
    last = state["lastSyncedRevision"] if state else None
    if remote is None:
        if last and not force:
            raise _remote_changed(
                f"this machine last synced revision {last}, but the remote holds "
                "no manifest any more",
                lastSyncedRevision=last,
            )
        return
    if last != remote["revision"] and not force:
        raise _remote_changed(
            f"the remote is at revision {remote['revision']} "
            f"(device {str(remote.get('deviceId'))[:8]}), this machine last "
            f"synced {last if last is not None else 'nothing'}",
            remoteRevision=remote["revision"],
            lastSyncedRevision=last,
        )


def push(
    *,
    apply: bool,
    no_assets: bool,
    force: bool,
    confirm_command: str | None,
    actor: str | None = None,
    only_if_changed: bool = False,
) -> CommandResult:
    """`actor` names who asked when it was not the command line: the Settings page
    (`gui`) or the schedule the user turned on there (`auto`)."""
    if apply and actor is None:
        require_user("push")
    config, client = connect()
    state = load_state(config)
    remote, etag = fetch_manifest(client)
    _guard_remote(remote, state, force)
    with tempfile.TemporaryDirectory(prefix="expnote-backup-") as tmp:
        stage = Path(tmp)
        col = collect(
            stage / "state",
            assets=not no_assets,
            create_locks=apply,
            unresolved=_unresolved(state),
        )
        if only_if_changed and remote is not None and not _is_dirty(col, state):
            return CommandResult(
                {"applied": False, "unchanged": True, "revision": remote["revision"]},
                warnings=col.warnings,
            )
        referenced = [] if no_assets else sorted(col.blob_sources)
        for sha in referenced:
            if col.blob_sizes[sha] > webdav.MAX_BLOB_BYTES:
                raise ResearchError(
                    "BACKUP_TOO_LARGE",
                    f"a figure ({col.blob_sizes[sha]} bytes) exceeds the maximum "
                    f"restorable figure size ({webdav.MAX_BLOB_BYTES} bytes)",
                    exit_code=5,
                    remediation="use --no-assets or reduce the figure size",
                    details={
                        "bytes": col.blob_sizes[sha],
                        "limit": webdav.MAX_BLOB_BYTES,
                    },
                )
        known = (remote or {}).get("packs") or {}
        packs, listed = backup_packs.present(client, known)
        lost = [
            {
                "code": "BACKUP_PACK_LOST",
                "message": f"{len(known) - len(packs)} pack(s) of figures and "
                "documents are gone from the remote: what this machine still has is "
                "sent again, "
                "older snapshots may not restore completely",
            }
        ] * (len(packs) < len(known))
        held = backup_packs.locate(packs)
        missing = [sha for sha in referenced if sha not in held]
        to_pack = backup_packs.groups(missing, col.blob_sizes)
        new_rev = (remote["revision"] if remote else 0) + 1
        moment = _now()
        snapshot_id = (
            f"rev-{new_rev:06d}-{moment.strftime('%Y%m%dT%H%M%SZ')}-"
            f"{uuid.uuid4().hex[:8]}"
        )
        data = {
            "revision": new_rev,
            "previousRevision": remote["revision"] if remote else None,
            "snapshotId": snapshot_id,
            "deviceId": config.device_id,
            "assetsIncluded": not no_assets,
            "projects": [_fields(p, "id", "layout", "carrier") for p in col.projects],
            "workspaces": col.workspaces,
            "files": len(col.members),
            "stagedBytes": sum(m.size for m in col.members.values()),
            "blobs": {
                "referenced": len(referenced),
                "alreadyRemote": len(referenced) - len(missing),
                "toUpload": len(missing),
                "bytesToUpload": sum(col.blob_sizes[s] for s in missing),
                "packs": len(to_pack),
            },
            "remote": _remote_view(remote),
            "local": {
                "lastSyncedRevision": state["lastSyncedRevision"] if state else None,
                "fingerprint": col.fingerprint,
            },
            "forced": bool(force and (remote is not None)),
            "keep": config.keep,
        }
        if not apply:
            data.update(dryRun=True, applied=False, confirmCommand=confirm_command)
            return CommandResult(
                data, warnings=col.warnings + lost, exit_code=DRY_RUN_EXIT
            )
        bundle = stage / "bundle.tar.gz"
        bundle_sha, bundle_bytes = build_bundle(col, bundle)
        if bundle_bytes > webdav.MAX_BUNDLE_BYTES:
            raise ResearchError(
                "BACKUP_TOO_LARGE",
                f"the snapshot bundle ({bundle_bytes} bytes) exceeds the maximum "
                f"restorable bundle size ({webdav.MAX_BUNDLE_BYTES} bytes)",
                exit_code=5,
                remediation="prune stale data or pass --no-assets",
                details={"bytes": bundle_bytes, "limit": webdav.MAX_BUNDLE_BYTES},
            )
        bundle_rel = f"snapshots/{snapshot_id}.tar.gz"
        for folder in ("tmp", "snapshots", backup_packs.FOLDER):
            client.ensure_dirs(folder)
        for shas in to_pack:
            local = stage / "pack.tar.gz"
            name, entry = backup_packs.build(
                shas, col.blob_sources, col.blob_sizes, local
            )
            if listed.get(name) != entry["bytes"]:  # else a push broke off after it
                _upload(
                    client, local, backup_packs.path_of(name),
                    expect_sha=name, expect_size=entry["bytes"], immutable=True,
                )  # fmt: skip
            packs[name] = entry
        where = backup_packs.locate(packs)
        _upload(client, bundle, bundle_rel, expect_sha=bundle_sha)
        from expnote import db
        from expnote.research import annotation_store

        manifest = {
            "schemaVersion": max(
                col.schema,
                MATERIAL_SCHEMA if packs else SCHEMA,
                remote["schemaVersion"] if remote else SCHEMA,
            ),
            "kind": KIND,
            "revision": new_rev,
            "snapshotId": snapshot_id,
            "deviceId": config.device_id,
            "hostname": socket.gethostname(),
            "createdAt": _iso(moment),
            "bundlePath": bundle_rel,
            "bundleSha256": bundle_sha,
            "bundleBytes": bundle_bytes,
            "assetsIncluded": not no_assets,
            "blobs": {
                sha: {
                    "path": backup_packs.path_of(where[sha]),
                    "bytes": col.blob_sizes[sha],
                }
                for sha in referenced
            },
            "packs": packs,
            "schemas": {
                "annotationsMax": annotation_store.SCHEMA_VERSION,
                "expnoteMax": db.SCHEMA_VERSION,
            },
            "projects": [_fields(p, "id", "layout", "carrier") for p in col.projects],
            "workspaces": col.workspaces,
            "history": [*(_all_snapshots(remote) if remote else [])],
        }
        body = (json.dumps(manifest, sort_keys=True, indent=1) + "\n").encode()
        if len(body) > webdav.MAX_MANIFEST_BYTES:
            raise ResearchError(
                "BACKUP_TOO_LARGE",
                f"manifest.json ({len(body)} bytes) exceeds the maximum "
                f"restorable manifest size ({webdav.MAX_MANIFEST_BYTES} bytes)",
                exit_code=5,
                remediation="run `expnote backup prune` before pushing again",
                details={"bytes": len(body), "limit": webdav.MAX_MANIFEST_BYTES},
            )
        # Not every server obeys `If-None-Match`, so the first push looks once more.
        if remote is None and fetch_manifest(client)[0] is not None:
            raise _remote_changed(
                "another machine published while this push was uploading; "
                "nothing was published",
            )
        try:
            if remote is None:
                client.put(MANIFEST, body, if_none_match="*")
            else:
                client.put(MANIFEST, body, if_match=etag)
        except WebDavError as error:
            if error.status in (409, 412):
                raise _remote_changed(
                    "another machine published while this push was uploading; "
                    "nothing was published",
                ) from None
            raise
        verified, _ = fetch_manifest(client)
        if (
            verified is None
            or verified.get("deviceId") != config.device_id
            or verified["revision"] != new_rev
            or verified.get("snapshotId") != snapshot_id
        ):
            raise _remote_changed(
                "the remote manifest does not show this push after writing it "
                "(another machine published at the same time)"
            )
        save_state(
            config,
            lastSyncedRevision=new_rev,
            lastSnapshotId=snapshot_id,
            lastSyncedAt=_iso(_now()),
            lastLocalFingerprint=col.fingerprint,
            unresolvedProjects=col.unresolved,
        )
        warnings = col.warnings + lost + audit(
            "backup.push",
            {
                "command": "backup push",
                "revision": new_rev,
                "snapshotId": snapshot_id,
                "deviceId": config.device_id,
                "remote": config.remote_id,
                "assetsIncluded": not no_assets,
                "blobsUploaded": len(missing),
                "forced": data["forced"],
                **({"actor": actor} if actor else {}),
            },
        )
        try:  # the push stands, whatever becomes of the older snapshots
            pruned = _prune(config, client, config.keep, quick=True, actor=actor)
            warnings += pruned.warnings
            data["deletedSnapshots"] = pruned.data["deletedSnapshots"]
        except ResearchError as error:
            warnings.append(
                {
                    "code": "PRUNE_FAILED",
                    "message": "the push is complete, but older snapshots were not "
                    f"removed: {error.message}",
                }
            )
        data.update(dryRun=False, applied=True, bundleBytes=bundle_bytes)
        return CommandResult(data, warnings=warnings)


# ---- pull ----------------------------------------------------------------------------


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _check_target(root: Path, dst: Path) -> None:
    """Refuse a restore target that is, or sits behind, a symbolic link below
    `root`, or that exists as anything but a regular file or a folder."""
    try:
        resolve_within(root, dst.relative_to(root))
    except (PathGuardError, ValueError):
        raise _unsafe_path(
            f"a restore target ({dst.name}) is, or sits behind, a symbolic link "
            "or leaves its folder"
        ) from None
    try:
        info = os.lstat(dst)
    except FileNotFoundError:
        return
    except OSError as error:
        raise _unsafe_path(
            f"{dst.name} cannot be inspected: {error.strerror}"
        ) from None
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise _unsafe_path(f"{dst.name} is a link or special file")


def _mkdir_safe(root: Path, parent: Path) -> None:
    """Create `parent` below `root` one folder at a time, never crossing a link."""
    try:
        parts = parent.relative_to(root).parts
    except ValueError:
        raise _unsafe_path(f"{parent.name} is outside its folder") from None
    root.mkdir(parents=True, exist_ok=True)
    current = root
    for part in parts:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            os.mkdir(current)
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise _unsafe_path(f"{current.name} is a link or file, not a folder")


def _open_dir_nofollow(root: Path, parent: Path, *, create: bool = False) -> int:
    """Open `parent` under `root` one path component at a time with `O_NOFOLLOW`
    so parent-directory substitution with a symlink cannot escape `root`."""
    try:
        rel = parent.relative_to(root)
    except ValueError:
        raise _unsafe_path(f"{parent.name} is outside its folder") from None
    if create:
        root.mkdir(parents=True, exist_ok=True)
    dir_flags = (
        os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        cur = os.open(root, dir_flags)
    except OSError as error:
        raise _unsafe_path(
            f"root folder {root.name} cannot be opened safely: {error.strerror}"
        ) from None
    try:
        for part in rel.parts:
            if part in ("", "."):
                continue
            try:
                nxt = os.open(part, dir_flags, dir_fd=cur)
            except FileNotFoundError:
                if not create:
                    raise _unsafe_path(f"{part} disappeared during restore") from None
                os.mkdir(part, dir_fd=cur)
                nxt = os.open(part, dir_flags, dir_fd=cur)
            except OSError:
                raise _unsafe_path(
                    f"{part} is a symbolic link or not a folder"
                ) from None
            os.close(cur)
            cur = nxt
        return cur
    except BaseException:
        os.close(cur)
        raise


def _copy_exclusive(src: Path, tmp: Path, root: Path) -> None:
    """Copy into a brand-new file (`O_EXCL | O_NOFOLLOW`) inside a pinned parent
    directory descriptor, then fsync it."""
    pfd = _open_dir_nofollow(root, tmp.parent, create=True)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(tmp.name, flags, 0o666, dir_fd=pfd)
        with os.fdopen(fd, "wb") as out, open(src, "rb") as handle:
            shutil.copyfileobj(handle, out, HASH_CHUNK)
            out.flush()
            os.fsync(out.fileno())
    finally:
        os.close(pfd)


def _remove_path(path: Path) -> None:
    if not os.path.lexists(path):
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _restore_entries(entries: list[dict]) -> None:
    """Undo a swap from its journal: every original is moved back, every file
    the swap installed where nothing was before is removed."""
    for entry in reversed(entries):
        dst, aside = Path(entry["dst"]), Path(entry["aside"])
        if entry.get("hadOriginal"):
            if os.path.lexists(aside):
                _remove_path(dst)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(aside), str(dst))
        else:
            _remove_path(dst)


class Swapper:
    """Replace files and folders, moving whatever was there into
    `backups/pre-pull-<UTC>-<id>/` first. `begin` writes `swap-journal.json`
    (every destination and where its original goes) before anything live is
    touched; `commit` marks it done, `rollback` (or, after a crash,
    `recover_interrupted_swaps`) puts everything back from it."""

    def __init__(self) -> None:
        self.root: Path | None = None
        self.moved = False
        self._entries: list[dict] = []
        self._tmps: list[Path] = []

    def _make_root(self) -> Path:
        if self.root is None:
            stamp = _now().strftime("%Y%m%dT%H%M%SZ")
            base = data_home() / "backups"
            base.mkdir(parents=True, exist_ok=True)
            self.root = base / f"pre-pull-{stamp}-{uuid.uuid4().hex[:8]}"
            self.root.mkdir()
        return self.root

    def _drop_root(self) -> None:
        if self.root is not None:
            shutil.rmtree(self.root, ignore_errors=True)
            with contextlib.suppress(OSError):  # only while it is empty
                self.root.parent.rmdir()
            self.root = None

    def _aside(self, dst: Path) -> Path:
        root = self._make_root()
        for label, home in (("data", data_home()), ("config", config_home())):
            with contextlib.suppress(ValueError):
                return root / label / dst.relative_to(home)
        key = hashlib.sha256(str(dst.parent).encode()).hexdigest()[:8]
        return root / "other" / key / dst.name

    def _write_journal(self, state: str) -> None:
        root = self._make_root()
        body = {
            "kind": "expnote-pull-swap",
            "state": state,
            "updatedAt": _iso(_now()),
            "entries": self._entries,
        }
        webdav.write_private(
            root / SWAP_JOURNAL,
            (json.dumps(body, sort_keys=True, indent=1) + "\n").encode(),
        )
        _fsync_dir(root)

    def begin(self, dsts: list[Path]) -> None:
        self._make_root()
        self._entries = [
            {
                "dst": str(dst),
                "aside": str(self._aside(dst)),
                "hadOriginal": os.path.lexists(dst),
            }
            for dst in sorted({Path(d) for d in dsts}, key=str)
        ]
        self._write_journal("in-progress")

    def prepare(self, src: Path, dst: Path, root: Path) -> Path:
        _check_target(root, dst)
        _mkdir_safe(root, dst.parent)
        tmp = dst.with_name(f".{dst.name}.expnote-pull-{uuid.uuid4().hex[:8]}.tmp")
        self._tmps.append(tmp)
        if src.is_dir():
            shutil.copytree(src, tmp)
        else:
            _copy_exclusive(src, tmp, root)
        return tmp

    def remove(self, dst: Path) -> None:
        if not os.path.lexists(dst):
            return
        aside = self._aside(dst)
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(aside))
        self.moved = True

    def install(self, tmp: Path, dst: Path, root: Path) -> None:
        _check_target(root, dst)  # a link swapped in since planning is refused
        pfd = _open_dir_nofollow(root, dst.parent, create=False)
        try:
            try:
                info = os.lstat(dst.name, dir_fd=pfd)
            except FileNotFoundError:
                info = None
            if info is not None and not (
                stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
            ):
                raise _unsafe_path(f"{dst.name} is a link or special file")
            if info is not None:
                self.remove(dst)
            os.replace(tmp.name, dst.name, src_dir_fd=pfd, dst_dir_fd=pfd)
            with contextlib.suppress(OSError):
                os.fsync(pfd)
        finally:
            os.close(pfd)

    def copy_aside(self, path: Path) -> None:
        if path.is_file():
            aside = self._aside(path)
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, aside)
            self.moved = True

    def commit(self) -> None:
        if self.root is None:
            return
        self._write_journal("committed")
        if not self.moved:  # nothing was replaced: no backup worth keeping
            self._drop_root()

    def cleanup(self) -> None:
        for tmp in self._tmps:
            _remove_path(tmp)

    def rollback(self) -> None:
        if self.root is None:
            self.cleanup()
            return
        _restore_entries(self._entries)
        with contextlib.suppress(OSError):
            self._write_journal("rolled-back")
        if not self.moved:
            self._drop_root()
        self.cleanup()


def _pending_swaps() -> list[tuple[Path, dict]]:
    found = []
    base = data_home() / "backups"
    if not base.is_dir():
        return found
    for folder in sorted(base.glob("pre-pull-*")):
        try:
            body = json.loads((folder / SWAP_JOURNAL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(body, dict) and body.get("state") == "in-progress":
            found.append((folder, body))
    return found


def interrupted_swaps() -> list[dict]:
    """Warnings for pulls that were interrupted half way (read only)."""
    return [
        {
            "code": "SWAP_INTERRUPTED",
            "message": f"an earlier pull was interrupted ({folder.name}); the next "
            "`backup pull --apply` puts the replaced files back first",
        }
        for folder, _body in _pending_swaps()
    ]


def _allowed_recovery_roots() -> list[Path]:
    """Roots a swap-journal `dst` may legally reside under."""
    roots = [data_home(), config_home()]
    with contextlib.suppress(ResearchError):
        reg = load_registry()
        for entry in reg.projects.values():
            if entry.layout != "managed":
                with contextlib.suppress(ResearchError):
                    roots.append(revalidate(entry).images_dir)
    return roots


def _validate_journal_entries(folder: Path, entries: list[dict]) -> None:
    """Verify every journal `dst` and `aside` stays inside allowed roots with
    no symlink escape before touching anything on disk."""
    allowed = _allowed_recovery_roots()
    for entry in entries:
        dst_raw, aside_raw = entry.get("dst"), entry.get("aside")
        if not isinstance(dst_raw, str) or not isinstance(aside_raw, str):
            raise _corrupt(f"the swap journal in {folder.name} is unreadable")
        dst, aside = Path(dst_raw), Path(aside_raw)
        if not dst.is_absolute() or not aside.is_absolute():
            raise _corrupt(f"the swap journal in {folder.name} holds a relative path")
        try:
            resolve_within(folder, aside.relative_to(folder))
        except (PathGuardError, ValueError):
            raise _corrupt(
                f"the swap journal in {folder.name} names an unsafe backup path"
            ) from None
        ok = False
        for root in allowed:
            try:
                resolve_within(root, dst.relative_to(root))
                ok = True
                break
            except (PathGuardError, ValueError):
                continue
        if not ok:
            raise _corrupt(
                f"the swap journal in {folder.name} names a destination outside "
                "expnote's managed roots"
            )


def recover_interrupted_swaps() -> list[dict]:
    """Roll back every interrupted pull from its journal (call while holding
    the writer locks); returns warnings naming what was recovered."""
    warnings = []
    for folder, body in _pending_swaps():
        raw_entries = body.get("entries")
        if not isinstance(raw_entries, list) or not all(
            isinstance(e, dict) for e in raw_entries
        ):
            raise _corrupt(f"the swap journal in {folder.name} is unreadable")
        _validate_journal_entries(folder, raw_entries)
        _restore_entries(raw_entries)
        body["state"] = "recovered"
        webdav.write_private(
            folder / SWAP_JOURNAL,
            (json.dumps(body, sort_keys=True, indent=1) + "\n").encode(),
        )
        warnings.append(
            {
                "code": "SWAP_RECOVERED",
                "message": f"an interrupted pull ({folder.name}) was rolled back "
                "before this one",
            }
        )
    return warnings


def _sqlite_kind_of(arc: str) -> str | None:
    return _SQLITE_LEAVES.get(arc.rsplit("/", 1)[-1])


def _pick_target(manifest: dict, rev: int | None) -> dict:
    if rev is None or rev == manifest["revision"]:
        return _history_entry(manifest)
    for entry in _all_snapshots(manifest):
        if entry.get("revision") == rev:
            return entry
    raise ResearchError(
        "BACKUP_REV_NOT_FOUND",
        f"the remote holds no revision {rev}",
        exit_code=3,
        remediation="`expnote backup list` shows the revisions that are kept",
    )


def _rebind_entry(pid: str, layout: str, carrier: str, known: bool) -> dict:
    register = (
        f"expnote project register --id {pid} --vault-root <VAULT> "
        "--project-dir <PROJECT_DIR> --images-dir <IMAGES_DIR> "
        "--profile-note <PROFILE_NOTE>"
    )
    rebind = f"expnote project rebind {pid} --vault-root <VAULT>"
    return {
        "project": pid,
        "layout": layout,
        "carrier": carrier,
        "reason": "the project lives in a vault folder that only the user can "
        "place on this machine; no host path was invented",
        "command": rebind if known else register,
        "instructions": [
            f"If {pid} is already registered here and only its folder moved: {rebind}",
            f"Otherwise bind the folder you copied or synced here: {register}",
            "The project's stores were restored under this machine's expnote "
            "data home and are used once the project is bound.",
        ],
    }


def _images_target(pid: str, layout: str, registry: Registry) -> Path:
    state = _project_dir(pid)
    if layout in ("managed", "split"):
        return state / "images"
    entry = registry.projects.get(pid)
    if entry is not None:
        with contextlib.suppress(ResearchError):
            return revalidate(entry).images_dir
    return state / "images-restored"


def _plan_projects(entries: list[dict], registry: Registry) -> list[dict]:
    rows = []
    for item in entries:
        pid, layout = item["id"], item.get("layout", "vault")
        carrier = item.get("carrier", "file")
        local = registry.projects.get(pid)
        if layout == "managed":
            action = "update" if local is not None else "register"
        elif "content" in item and (local is None or not _reachable(local)):
            action = "register" if local is None else "update"
        else:
            reachable = False
            if local is not None:
                try:
                    revalidate(local)
                    reachable = True
                except ResearchError:
                    reachable = False
            action = "restore" if reachable else "rebind-required"
        rows.append({"id": pid, "layout": layout, "carrier": carrier, "action": action})
    return rows


def _sanitized_config(text: str, workspace_dir: Path) -> str:
    kept = []
    for line in text.splitlines():
        key = line.partition("=")[0].strip()
        if key not in ("obsidian_root", "root", "state_dir"):
            kept.append(line)
    kept.append(f"state_dir = {json.dumps(str(workspace_dir))}")
    return "\n".join(kept) + "\n"


def _dirty_error(state: dict | None) -> ResearchError:
    return ResearchError(
        "SYNC_LOCAL_DIRTY",
        "local state changed since the last sync"
        if state is not None
        else "this machine holds projects but has never synced",
        exit_code=5,
        remediation="`expnote backup push` first if this machine's state "
        "should win; --force pulls over it (the replaced files are kept "
        "under backups/pre-pull-*)",
    )


def pull(
    *, rev: int | None, force: bool, apply: bool, confirm_command: str | None
) -> CommandResult:
    if apply:
        require_user("pull")
    config, client = connect()
    state = load_state(config)
    remote, _ = fetch_manifest(client)
    if remote is None:
        raise ResearchError(
            "SYNC_REMOTE_EMPTY",
            "the remote holds no backup yet",
            exit_code=3,
            remediation="`expnote backup push` publishes this machine's state",
        )
    target = _validate_snapshot(_pick_target(remote, rev), "snapshot")
    bundle_rel, bundle_sha = target["bundlePath"], target["bundleSha256"]
    registry = load_registry()
    prior = _unresolved(state)
    with hold_no_writers():  # early refusal; the swap re-checks while holding
        pass
    with tempfile.TemporaryDirectory(prefix="expnote-backup-") as tmp:
        stage = Path(tmp)
        local = collect(
            stage / "local", assets=True, create_locks=False, unresolved=prior
        )
        dirty = _is_dirty(local, state)
        has_pending_swap = bool(_pending_swaps())
        # When an interrupted pull journal waits on disk, `--apply` rolls it
        # back under the locks first and then re-checks dirtiness on the
        # recovered state instead of failing before recovery can run.
        if dirty and not force and not (apply and has_pending_swap):
            raise _dirty_error(state)
        entries = [c for e in (target.get("projects") or []) if (c := _project_item(e))]
        rows = _plan_projects(entries, registry)
        rebind = [
            _rebind_entry(
                r["id"], r["layout"], r["carrier"], r["id"] in registry.projects
            )
            for r in rows
            if r["action"] == "rebind-required"
        ]
        data = {
            "revision": target.get("revision"),
            "snapshotId": target.get("snapshotId"),
            "fromDeviceId": target.get("deviceId"),
            "hostname": target.get("hostname"),
            "isHead": target.get("revision") == remote["revision"],
            "projects": rows,
            "workspaces": list(target.get("workspaces") or []),
            "assetsIncluded": bool(target.get("assetsIncluded")),
            "localDirty": dirty,
            "forced": bool(force and dirty),
            "rebindRequired": rebind,
            "serversRunning": [],
        }
        if not apply:
            data.update(dryRun=True, applied=False, confirmCommand=confirm_command)
            return CommandResult(
                data,
                warnings=local.warnings + interrupted_swaps(),
                exit_code=DRY_RUN_EXIT,
            )
        applied = _pull_apply(
            client, config, target, bundle_rel, bundle_sha, stage, state, force, prior,
            remote.get("packs") or {},
        )  # fmt: skip
        data.update(applied)
        data.update(dryRun=False, applied=True)
        warnings = local.warnings + applied.pop("warnings", [])
        data.pop("warnings", None)
        return CommandResult(data, warnings=warnings)


def _verify_extracted(root: Path, sizes: dict[str, int]) -> None:
    for arc in sizes:
        kind = _sqlite_kind_of(arc)
        if kind and arc.endswith(".sqlite"):
            # staged bundle copies are rollback-journal files by construction
            verify_sqlite(root / arc, kind, arc, strict=True)


def _fetch_file(client: WebDavClient, rel: str, dest: Path, cap: int, what: str):
    """Download `rel` to `dest` (at most `cap` bytes); a missing file is a
    damaged backup, not a network problem."""
    try:
        return client.get_to_file(rel, dest, max_bytes=cap)
    except WebDavError as error:
        if error.status == 404:
            raise _corrupt(f"{what} is missing on the remote", path=rel) from None
        raise


def _read_projects_manifest(path: Path) -> tuple[list[dict], str | None]:
    try:
        meta = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        raise _corrupt("the bundle's projects-manifest.json is unreadable") from None
    if (
        not isinstance(meta, dict)
        or type(meta.get("schemaVersion")) is not int
        or not SCHEMA <= meta["schemaVersion"] <= MATERIAL_SCHEMA
        or not isinstance(meta.get("projects"), list)
    ):
        raise _corrupt("the bundle's projects-manifest.json is malformed")
    projects: list[dict] = []
    seen: set[str] = set()
    for raw in meta["projects"]:
        clean = _project_item(raw)
        if (
            clean is None
            or "layout" not in raw
            or "carrier" not in raw
            or clean["id"] in seen
        ):
            raise _corrupt(
                "the bundle's projects-manifest.json names an unsafe or repeated "
                "project, layout or workspace"
            )
        seen.add(clean["id"])
        projects.append(clean)
    active = meta.get("activeProject")
    if active is not None and not portable_id(active):
        raise _corrupt("the bundle's projects-manifest.json names an unsafe id")
    return projects, active


def _plan_figures(
    indexes: dict[str, dict[str, str]], layouts: dict[str, str], registry: Registry
) -> dict[str, list[tuple[str, Path, Path]]]:
    """blob -> [(project, destination, guard root)] for every figure this
    machine lacks; a link anywhere on the way to any figure refuses the pull."""
    needed: dict[str, list[tuple[str, Path, Path]]] = {}
    for pid, files in indexes.items():
        base = _images_target(pid, layouts.get(pid, "vault"), registry)
        root = _state_root(base, base)
        for rel, blob in files.items():
            dst = base / rel
            _check_target(root, dst)
            current = _hash_regular(dst)
            if current is None or current[0] != blob:
                needed.setdefault(blob, []).append((pid, dst, root))
    return needed


def _missing_assets(held: dict[str, dict[str, str]]) -> set[str]:
    """The contents of `asset-index.json` files that this machine lacks."""
    missing: set[str] = set()
    for pid, files in held.items():
        if any(name != sha for name, sha in files.items()):
            raise _corrupt("an asset-index.json names a file by another hash")
        here = {
            sha for sha, _ in _held_assets(_project_dir(pid) / "revisions" / "assets")
        }
        missing |= files.keys() - here
    return missing


def _stage_assets(
    root: Path, pids: list[str], held: dict[str, dict[str, str]], blob_dir: Path
) -> None:
    """Complete each staged `revisions` folder, which replaces the local one as a
    whole, with its `assets`: those the snapshot lists, or, when it lists none (an
    older one, or one made with --no-assets), those this machine has."""
    for pid in pids:
        local = _project_dir(pid) / "revisions" / "assets"
        here = {sha for sha, _ in _held_assets(local)}
        staged = root / "projects" / pid / "revisions" / "assets"
        for sha in held.get(pid) or sorted(here):
            staged.mkdir(parents=True, exist_ok=True)
            shutil.copyfile((local if sha in here else blob_dir) / sha, staged / sha)


def _download_blobs(
    client: WebDavClient, needed: Iterable, blob_dir: Path, packs: dict
) -> None:
    for blob in sorted(backup_packs.fetch(client, needed, packs, blob_dir)):
        path = blob_dir / blob
        if path.is_file():
            continue
        got, _size, _ = _fetch_file(
            client, _blob_path(blob), path, webdav.MAX_BLOB_BYTES, "a figure"
        )
        if got != blob:
            path.unlink(missing_ok=True)
            raise _corrupt("a downloaded figure does not match its SHA-256", blob=blob)


def _pull_apply(
    client: WebDavClient,
    config: BackupConfig,
    target: dict,
    bundle_rel: str,
    bundle_sha: str,
    stage: Path,
    state: dict | None,
    force: bool,
    prior: dict,
    packs: dict,
) -> dict:
    warnings: list[dict] = []
    downloaded = stage / "bundle.tar.gz"
    sha, size, _ = _fetch_file(
        client, bundle_rel, downloaded, webdav.MAX_BUNDLE_BYTES, "the snapshot"
    )
    if sha != bundle_sha or (
        target.get("bundleBytes") is not None and size != target["bundleBytes"]
    ):
        raise _corrupt(
            "the downloaded bundle does not match the manifest's SHA-256",
            expected=bundle_sha,
            got=sha,
        )
    root = stage / "x"
    sizes = safe_extract(downloaded, root)
    _verify_extracted(root, sizes)
    if "projects-manifest.json" not in sizes:
        raise _corrupt("the bundle holds no projects-manifest.json")
    manifest_projects, active = _read_projects_manifest(root / "projects-manifest.json")
    bundle_pids = sorted(
        {m.group(1) for a in sizes if (m := re.match(r"projects/([^/]+)/", a))}
    )
    workspace_names = sorted(
        {m.group(1) for a in sizes if (m := re.match(r"workspaces/([^/]+)/", a))}
    )
    if not all(portable_id(p) for p in bundle_pids) or not all(
        portable_workspace(w) for w in workspace_names
    ):
        raise _corrupt("the bundle names an unsafe project or workspace folder")
    indexes: dict[str, dict[str, str]] = {}
    asset_indexes: dict[str, dict[str, str]] = {}
    contents: dict[str, dict[str, str]] = {}
    materials: dict[str, dict[str, str]] = {}
    for arc in sizes:
        if arc.endswith(f"/{backup_content.INDEX}"):
            contents[arc.split("/")[1]] = backup_content.read_index(root / arc)
        if arc.endswith(f"/{backup_material.INDEX}"):
            materials[arc.split("/")[1]] = backup_content.read_index(root / arc)
        match = re.fullmatch(r"projects/([^/]+)/(image|asset)-index\.json", arc)
        if match:
            kept = indexes if match.group(2) == "image" else asset_indexes
            kept[match.group(1)] = read_image_index(root / arc)
    layouts = {p["id"]: p["layout"] for p in manifest_projects}
    assets = bool(target.get("assetsIncluded"))
    blob_dir = stage / "blobs"
    # download figures before taking the locks (the network may be slow); the
    # plan is made again under the locks and only fetches what is still missing
    registry = load_registry()
    needed = _plan_figures(indexes, layouts, registry)
    backup_content.plan(contents, needed)
    backup_material.plan(materials, needed)
    _download_blobs(client, needed, blob_dir, packs)
    _download_blobs(client, _missing_assets(asset_indexes), blob_dir, packs)
    swapper = Swapper()
    fingerprint = None
    with hold_no_writers(
        workspace_names,
        extra_projects=bundle_pids,
        probe_stores=True,
        create_locks=True,
    ):
        warnings += recover_interrupted_swaps()
        registry = load_registry()
        held = collect(
            stage / "held",
            assets=True,
            create_locks=False,
            assume_locked=True,
            unresolved=prior,
        )
        if not force and _is_dirty(held, state):
            raise _dirty_error(state)  # edited while the bundle was downloading
        needed = _plan_figures(indexes, layouts, registry)
        content_files = backup_content.plan(contents, needed)
        material_files = backup_material.plan(materials, needed)
        _download_blobs(client, needed, blob_dir, packs)
        _download_blobs(client, _missing_assets(asset_indexes), blob_dir, packs)
        _stage_assets(root, bundle_pids, asset_indexes, blob_dir)
        try:
            _swap_in(
                swapper, root, sizes, indexes, needed, blob_dir,
                projects=manifest_projects, layouts=layouts, registry=registry,
                assets=assets, workspaces=workspace_names, contents=contents,
                materials=materials,
            )  # fmt: skip
            outcome = _register_projects(
                swapper, manifest_projects, active, registry, warnings
            )
            _merge_events(
                root / "research" / "events.jsonl", _research_dir() / "events.jsonl"
            )
            swapper.commit()
        except BaseException as error:
            swapper.rollback()  # the locks stay held until the rollback is done
            if isinstance(error, ResearchError):
                raise
            raise ResearchError(
                "BACKUP_PULL_FAILED",
                f"the pull failed and was rolled back: {error}",
                exit_code=6,
                remediation="local state is as it was; fix the cause and try again",
            ) from error
        finally:
            swapper.cleanup()
        warnings += _refresh_derived(set(bundle_pids))
        warnings += backup_content.repairs(bundle_pids)
        warnings += _unset_roots(bundle_pids)
        try:
            after = collect(
                stage / "after",
                assets=True,
                create_locks=False,
                assume_locked=True,
                unresolved=outcome["unresolved"],
            )
            fingerprint = after.fingerprint
        except ResearchError as error:
            warnings.append(
                {
                    "code": "FINGERPRINT_UNAVAILABLE",
                    "message": f"the local fingerprint could not be taken "
                    f"({error.code})",
                }
            )
        save_state(
            config,
            lastSyncedRevision=target["revision"],
            lastSnapshotId=target.get("snapshotId"),
            lastSyncedAt=_iso(_now()),
            lastLocalFingerprint=fingerprint,
            unresolvedProjects=outcome["unresolved"],
        )
    warnings += audit(
        "backup.pull",
        {
            "command": "backup pull",
            "revision": target["revision"],
            "snapshotId": target.get("snapshotId"),
            "deviceId": config.device_id,
            "remote": config.remote_id,
            "registered": outcome["registered"],
            "rebindRequired": [r["project"] for r in outcome["rebindRequired"]],
        },
    )
    return {
        "registered": outcome["registered"],
        "updated": outcome["updated"],
        "rebindRequired": outcome["rebindRequired"],
        "preBackup": str(swapper.root) if swapper.root else None,
        "figuresRestored": sum(len(v) for v in needed.values())
        - content_files
        - material_files,
        **({"contentFilesRestored": content_files} if contents else {}),
        **({"materialFilesRestored": material_files} if materials else {}),
        "warnings": warnings,
    }


def _swap_in(
    swapper: Swapper,
    root: Path,
    sizes: dict[str, int],
    indexes: dict[str, dict[str, str]],
    needed: dict[str, list[tuple[str, Path, Path]]],
    blob_dir: Path,
    *,
    projects: list[dict],
    layouts: dict[str, str],
    registry: Registry,
    assets: bool,
    workspaces: list[str],
    contents: dict[str, dict[str, str]],
    materials: dict[str, dict[str, str]],
) -> None:
    plan: list[tuple[Path, Path, Path]] = []  # (staged, destination, guard root)
    dirs: dict[Path, tuple[Path, Path]] = {}  # destination dir -> (staged, root)
    stale: list[tuple[Path, Path]] = []  # (destination, guard root) to move aside
    have = set(sizes)

    def sqlite_extras(dst: Path, groot: Path, recovery_base: Path | None) -> None:
        stale.extend(
            (dst.with_name(dst.name + suffix), groot)
            for suffix in ("-wal", "-shm", "-journal")
        )
        if recovery_base is not None:
            stale.extend((recovery_base / name, groot) for name in _RECOVERY_FILES)

    for arc in sorted(sizes):
        parts = arc.split("/")
        src = root / arc
        if parts[0] == "projects" and len(parts) > 2:
            base = _project_dir(parts[1])
            groot = _state_root(base, base)
            rel = "/".join(parts[2:])
            if rel in (
                "image-index.json",
                "asset-index.json",
                backup_content.INDEX,
                backup_material.INDEX,
            ):
                continue
            if parts[2] == "revisions":
                dirs[base / "revisions"] = (
                    root / "projects" / parts[1] / "revisions",
                    groot,
                )
                continue
            dst = base / rel
            plan.append((src, dst, groot))
            if rel.endswith(".sqlite"):
                sqlite_extras(dst, groot, base if rel == "annotations.sqlite" else None)
        elif parts[0] == "workspaces" and len(parts) > 2:
            base = _workspace_dir(parts[1])
            groot = _state_root(base, base)
            rel = "/".join(parts[2:])
            if parts[2] == "doc-assets":
                dirs[base / "doc-assets"] = (
                    root / "workspaces" / parts[1] / "doc-assets",
                    groot,
                )
                continue
            if rel == "config.toml":
                dst = base / "config.toml"
                if not dst.exists():
                    sanitized = root / "workspaces" / parts[1] / ".config.sanitized"
                    sanitized.write_text(
                        _sanitized_config(src.read_text("utf-8"), base), "utf-8"
                    )
                    plan.append((sanitized, dst, groot))
                continue
            dst = base / rel
            plan.append((src, dst, groot))
            if rel.endswith(".sqlite"):
                sqlite_extras(dst, groot, base if rel == "annotations.sqlite" else None)
        elif arc == "config/document-capabilities.toml":
            plan.append(
                (src, config_home() / "document-capabilities.toml", config_home())
            )
        # `research/events.jsonl` is merged afterwards (see `_merge_events`)

    # mirror what the bundle lacks: nothing deleted upstream survives the pull
    # (moved aside with the other replaced files, so it is never lost)
    for item in projects:
        pid = item["id"]
        base = _project_dir(pid)
        groot = _state_root(base, base)
        if not any(a.startswith(f"projects/{pid}/") for a in have):
            continue
        for leaf in PROJECT_STORES:
            if f"projects/{pid}/{leaf}" not in have:
                stale.append((base / leaf, groot))
                sqlite_extras(base / leaf, groot, None)
        staged = root / "projects" / pid / "revisions"
        if staged.is_dir():  # it may hold nothing but `assets`, which are no members
            dirs[base / "revisions"] = (staged, groot)
        else:
            stale.append((base / "revisions", groot))
        if assets:
            images = _images_target(pid, layouts.get(pid, "vault"), registry)
            img_root = _state_root(images, images)
            if images.is_dir() and not images.is_symlink():
                kept = indexes.get(pid, {})
                stale.extend(
                    (path, img_root)
                    for rel, path in _walk_regular(images)
                    if rel not in kept
                )
    for name in workspaces:
        base = _workspace_dir(name)
        groot = _state_root(base, base)
        if f"workspaces/{name}/annotations.sqlite" not in have:
            stale.append((base / "annotations.sqlite", groot))
            sqlite_extras(base / "annotations.sqlite", groot, base)
        if not any(a.startswith(f"workspaces/{name}/doc-assets/") for a in have):
            stale.append((base / "doc-assets", groot))

    stale += backup_content.stale(contents) + backup_material.stale(materials)
    for dst, groot in stale:
        _check_target(groot, dst)
    prepared = [
        (swapper.prepare(src, dst, groot), dst, groot) for src, dst, groot in plan
    ]
    prepared += [
        (swapper.prepare(src, dst, groot), dst, groot)
        for dst, (src, groot) in dirs.items()
    ]
    figures = [
        (swapper.prepare(blob_dir / blob, dst, groot), dst, groot)
        for blob, targets in sorted(needed.items())
        for _pid, dst, groot in targets
    ]
    journal = [dst for _tmp, dst, _root in prepared + figures]
    journal += [dst for dst, _root in stale]
    # Always journal `projects.toml` (even when initially absent) so rollback
    # removes a freshly created registry if a first-time pull fails mid-swap.
    journal.append(registry_path())
    swapper.begin(journal)
    for tmp, dst, groot in prepared:
        swapper.install(tmp, dst, groot)
    for dst, _groot in stale:
        swapper.remove(dst)
    for tmp, dst, groot in figures:
        swapper.install(tmp, dst, groot)


def _merge_events(src: Path, dst: Path) -> None:
    """Append the research-wide audit records `dst` lacks (by record id): this
    machine's own trail is never replaced, only completed. Refuses symlinks."""
    if not src.is_file():
        return
    _check_target(data_home(), dst)
    seen: set[str] = set()
    existing_fd = open_regular_fd(dst)
    if existing_fd is not None:
        with os.fdopen(existing_fd, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                with contextlib.suppress(ValueError, AttributeError):
                    seen.add(json.loads(line).get("id"))
    fresh = []
    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ident = json.loads(line).get("id")
        except (ValueError, AttributeError):
            continue
        if ident not in seen:
            seen.add(ident)
            fresh.append(line)
    if fresh:
        pfd = _open_dir_nofollow(data_home(), dst.parent, create=True)
        try:
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_APPEND
                | getattr(os, "O_NOFOLLOW", 0)
            )
            fd = os.open(dst.name, flags, 0o644, dir_fd=pfd)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise _unsafe_path(f"{dst.name} is not a regular file")
            except BaseException:
                os.close(fd)
                raise
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write("\n".join(fresh) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(pfd)


def _register_projects(
    swapper: Swapper,
    projects: list[dict],
    active: object,
    registry: Registry,
    warnings: list[dict],
) -> dict:
    import dataclasses as dc

    registered: list[str] = []
    updated: list[str] = []
    rebind: list[dict] = []
    unresolved: dict[str, dict] = {}
    changed = False
    for item in sorted(projects, key=lambda p: p["id"]):
        pid = item["id"]
        layout, carrier = item["layout"], item["carrier"]
        existing = registry.projects.get(pid)
        if layout == "managed":
            state = _project_dir(pid)
            if existing is not None and existing.layout != "managed":
                warnings.append(
                    {
                        "code": "PROJECT_ID_TAKEN",
                        "message": f"{pid} is a vault project here; the managed "
                        "project of the same id was restored but not registered",
                    }
                )
                continue
            if not (state / "profile.md").is_file():
                warnings.append(
                    {
                        "code": "PROJECT_NOT_REGISTERED",
                        "message": f"{pid}: the bundle holds no profile.md, so the "
                        "project was not registered",
                    }
                )
                continue
            entry = ProjectEntry(
                id=pid,
                name=str(item.get("name") or pid),
                vault_id=existing.vault_id if existing else str(uuid.uuid4()),
                vault_root=str(state),
                project_dir=str(state),
                images_dir=str(state / "images"),
                profile_note=str(state / "profile.md"),
                workspaces=list(item["workspaces"]),
                quiet_window_seconds=existing.quiet_window_seconds if existing else 10,
                layout="managed",
                carrier="sqlite",
                discussions_dir=existing.discussions_dir if existing else "",
            )
            if existing is None:
                registered.append(pid)
            elif dc.asdict(existing) != dc.asdict(entry):
                updated.append(pid)
            else:
                continue
            registry.projects[pid] = entry
            changed = True
        elif "content" in item:
            entry = backup_content.register(item, existing, warnings)
            if entry is None:
                if existing is None:
                    unresolved[pid] = item
            elif entry != existing:
                (updated if existing else registered).append(pid)
                registry.projects[pid] = entry
                changed = True
        elif existing is None or not _reachable(existing):
            rebind.append(_rebind_entry(pid, layout, carrier, existing is not None))
            if existing is None:
                # remembered, so the next push still carries its stores/figures
                unresolved[pid] = item
    if registry.active_project is None and active in registry.projects:
        registry.active_project = active  # type: ignore[assignment]
        changed = True
    if changed:
        swapper.copy_aside(registry_path())
        save_registry(registry)
    return {
        "registered": registered,
        "updated": updated,
        "rebindRequired": rebind,
        "unresolved": unresolved,
    }


def _unset_roots(pids: list[str]) -> list[dict]:
    """A warning for each project here whose discussions are in a folder outside
    expnote: it is no part of a backup, and only the user knows where it is."""
    from expnote.research.carriers import readonly_conn
    from expnote.research.discussions import root_unset_count

    found = []
    projects = load_registry().projects
    for pid in pids:
        if pid not in projects:
            continue
        with contextlib.suppress(ResearchError, sqlite3.Error), readonly_conn(
            pid
        ) as conn:
            if conn and (count := root_unset_count(conn, projects[pid])):
                found.append(
                    {
                        "code": "DISCUSS_ROOT_UNSET",
                        "message": f"{pid}: {count} document(s) belong to a "
                        "discussions folder outside expnote, which is not in the "
                        "backup. Copy or clone it here, then run `expnote methodology "
                        f"root --project {pid} --set DIR --apply`",
                    }
                )
    return found


def _reachable(entry: ProjectEntry) -> bool:
    try:
        revalidate(entry)
    except ResearchError:
        return False
    return True


def _refresh_derived(bundle_pids: set[str]) -> list[dict]:
    """Drop the derived indexes of every managed project (registered before or
    not) and of every bound vault project the bundle holds, then rebuild the
    managed ones."""
    from expnote.research.index import index_dir, refresh_index
    from expnote.research.registry import open_project
    from expnote.research.xsearch import xsearch_dir

    warnings: list[dict] = []
    registry = load_registry()
    managed = sorted(p for p, e in registry.projects.items() if e.layout == "managed")
    for pid, entry in registry.projects.items():
        if entry.layout != "managed" and pid not in bundle_pids:
            continue
        resolved = ResolvedProject(
            entry,
            Path(entry.vault_root),
            Path(entry.project_dir),
            Path(entry.images_dir),
            Path(entry.profile_note),
        )
        for path in (index_dir(resolved.index_id), xsearch_dir(pid)):
            shutil.rmtree(path, ignore_errors=True)
    for pid in managed:
        try:
            refresh_index(open_project(pid), full=True)
        except Exception as error:  # noqa: BLE001 - derived data, never fatal
            warnings.append(
                {
                    "code": "INDEX_REBUILD_FAILED",
                    "message": f"{pid}: the derived index was not rebuilt "
                    f"({type(error).__name__}); `expnote reindex` rebuilds it",
                }
            )
    return warnings


# ---- list and prune ------------------------------------------------------------------


def _listing(client: WebDavClient, path: str) -> list[dict]:
    try:
        return [
            r
            for r in client.propfind(path, "1")
            if r["path"].strip("/") != "" and r["path"].strip("/") != path.strip("/")
        ]
    except WebDavError as error:
        if error.status == 404:
            return []
        raise


def list_snapshots() -> CommandResult:
    config, client = connect()
    remote, _ = fetch_manifest(client)
    if remote is None:
        return CommandResult({"snapshots": [], "orphans": [], "head": None})
    present = {r["path"].rsplit("/", 1)[-1] for r in _listing(client, "snapshots")}
    rows = []
    for entry in reversed(_all_snapshots(remote)):
        name = str(entry.get("bundlePath") or "").rsplit("/", 1)[-1]
        rows.append(
            {
                "revision": entry.get("revision"),
                "snapshotId": entry.get("snapshotId"),
                "createdAt": entry.get("createdAt"),
                "deviceId": entry.get("deviceId"),
                "hostname": entry.get("hostname"),
                "bundleBytes": entry.get("bundleBytes"),
                "assetsIncluded": entry.get("assetsIncluded"),
                "current": entry.get("revision") == remote["revision"],
                "present": name in present,
            }
        )
    known = {
        str(e.get("bundlePath") or "").rsplit("/", 1)[-1]
        for e in _all_snapshots(remote)
    }
    orphans = sorted(n for n in present if n not in known)
    return CommandResult(
        {"snapshots": rows, "orphans": orphans, "head": remote["revision"]}
    )


def _referenced_blobs(
    client: WebDavClient, retained: list[dict], head: dict, stage: Path
) -> set[str]:
    """Every figure any retained snapshot references: the head manifest's
    `blobs` plus the image, asset, content and material index of every retained
    bundle. A snapshot that is malformed, missing or does not verify refuses the
    prune: skipping it would delete figures it still needs."""
    referenced: set[str] = set(head.get("blobs") or {})
    for index, entry in enumerate(retained):
        _validate_snapshot(entry, "retained snapshot")
        local = stage / f"retained-{index}.tar.gz"
        sha, size, _ = _fetch_file(
            client,
            entry["bundlePath"],
            local,
            webdav.MAX_BUNDLE_BYTES,
            f"retained snapshot {entry['snapshotId']}",
        )
        if sha != entry["bundleSha256"] or (
            entry.get("bundleBytes") is not None and size != entry["bundleBytes"]
        ):
            raise _corrupt(
                f"snapshot {entry['snapshotId']} does not match its SHA-256; "
                "nothing was pruned"
            )
        try:
            with tarfile.open(local, "r:gz") as tar:
                for member in tar:
                    if not re.fullmatch(
                        r"projects/[^/]+/(?:image|asset|content|material)-index\.json",
                        member.name,
                    ):
                        continue
                    handle = tar.extractfile(member)
                    if handle is None or member.size > 64 * 1024 * 1024:
                        raise _corrupt("a retained snapshot has an unreadable index")
                    files = json.loads(handle.read())
                    if not isinstance(files, dict) or not all(
                        _hex64(v) for v in files.values()
                    ):
                        raise _corrupt("a retained snapshot has a malformed index")
                    referenced.update(files.values())
        except (tarfile.TarError, OSError, ValueError, EOFError):
            raise _corrupt(
                "a retained snapshot cannot be read; nothing was pruned"
            ) from None
    return referenced


def _remote_blobs(client: WebDavClient) -> dict[str, int]:
    found: dict[str, int] = {}
    for top in _listing(client, "blobs"):
        if not top["isDir"]:
            continue
        for row in _listing(client, f"blobs/{top['path'].rsplit('/', 1)[-1]}"):
            name = row["path"].rsplit("/", 1)[-1]
            if not row["isDir"] and SHA256.fullmatch(name):
                found[name] = row["bytes"] or 0
    return found


def _stale_tmp(client: WebDavClient) -> list[str]:
    stale = []
    for row in _listing(client, "tmp"):
        try:
            modified = (
                parsedate_to_datetime(row["modified"]) if row["modified"] else None
            )
        except (TypeError, ValueError):
            modified = None
        if (
            modified
            and (datetime.now(UTC) - modified).total_seconds() > STALE_TMP_SECONDS
        ):
            stale.append(row["path"].rsplit("/", 1)[-1])
    return stale


def _prune_view(keep: int, apply: bool, confirm_command: str | None, **fields) -> dict:
    data = {
        "keep": keep,
        "retained": [],
        "droppedRevisions": [],
        "deleteSnapshots": [],
        "deleteBlobs": 0,
        "deleteBlobBytes": 0,
        "deletePacks": 0,
        "staleTmp": [],
        "deletedSnapshots": [],
        "deletedBlobs": [],
    }
    data.update(fields)
    if apply:
        data.update(dryRun=False, applied=True)
    else:
        data.update(dryRun=True, applied=False, confirmCommand=confirm_command)
    return data


def _known_blobs(
    client: WebDavClient, retained: list[dict], head: dict, listed: dict, stage: Path
) -> set[str]:
    """As `_referenced_blobs`, without downloading a snapshot whose packs are on
    record: that each is there in full size is enough to go on."""
    packs = head.get("packs") or {}
    referenced: set[str] = set(head.get("blobs") or {})
    unknown = []
    for entry in retained:
        size = listed.get(entry["bundlePath"].rsplit("/", 1)[-1], -1)
        if size is not None and size != entry.get("bundleBytes"):
            raise _corrupt(
                f"snapshot {entry['snapshotId']} is missing or incomplete on the "
                "remote; nothing was pruned"
            )
        needs = entry.get("packs")
        if isinstance(needs, list) and all(
            isinstance(n, str) and n in packs for n in needs
        ):
            referenced.update(sha for n in needs for sha in packs[n]["blobs"])
        else:
            unknown.append(entry)
    if unknown:
        referenced |= _referenced_blobs(client, unknown, head, stage)
    return referenced


def prune(
    *, keep: int | None, apply: bool, confirm_command: str | None
) -> CommandResult:
    if keep is not None and keep < 1:
        raise ResearchError("USAGE_BAD_VALUE", "--keep must be at least 1", exit_code=2)
    if apply:
        require_user("prune")
    config, client = connect()
    return _prune(
        config,
        client,
        keep or config.keep,
        apply=apply,
        confirm_command=confirm_command,
    )


def _prune(
    config: BackupConfig,
    client: WebDavClient,
    keep: int,
    *,
    apply: bool = True,
    confirm_command: str | None = None,
    quick: bool = False,
    actor: str | None = None,
) -> CommandResult:
    """`quick` is the clean-up after each push: it does nothing while there is no
    snapshot to drop, and does not download the ones it keeps."""
    remote, etag = fetch_manifest(client)
    if quick and (remote is None or len(_all_snapshots(remote)) <= keep):
        return CommandResult(_prune_view(keep, True, None))
    if remote is None:  # nothing to prune: the same shape as any other result
        data = _prune_view(keep, apply, confirm_command)
        if apply:
            data["applied"] = False
        return CommandResult(data, exit_code=0 if apply else DRY_RUN_EXIT)
    snapshots = _all_snapshots(remote)
    retained = snapshots[-keep:]
    dropped = snapshots[:-keep]
    keep_names = {str(e["bundlePath"]).rsplit("/", 1)[-1] for e in retained}
    present = {
        r["path"].rsplit("/", 1)[-1]: r["bytes"] for r in _listing(client, "snapshots")
    }
    with tempfile.TemporaryDirectory(prefix="expnote-backup-") as tmp:
        if quick:
            referenced = _known_blobs(client, retained, remote, present, Path(tmp))
        else:
            referenced = _referenced_blobs(client, retained, remote, Path(tmp))
    delete_snaps = sorted(n for n in present if n not in keep_names)
    packs = dict(remote.get("packs") or {})
    _, listed = backup_packs.present(client, {})
    drop_packs = backup_packs.unused(packs, referenced, listed)
    pack_bytes = sum(
        listed[n] if listed.get(n) is not None else packs.get(n, {}).get("bytes", 0)
        for n in drop_packs
    )
    dead = {sha for n in drop_packs for sha in packs.get(n, {}).get("blobs", ())}
    blobs = _remote_blobs(client)
    orphans = {sha: size for sha, size in blobs.items() if sha not in referenced}
    stale = _stale_tmp(client)
    data = _prune_view(
        keep,
        apply,
        confirm_command,
        retained=[e["snapshotId"] for e in retained],
        droppedRevisions=[e["revision"] for e in dropped],
        deleteSnapshots=delete_snaps,
        deleteBlobs=len(orphans.keys() | dead),
        deleteBlobBytes=sum(orphans.values()) + pack_bytes,
        deletePacks=len(drop_packs),
        staleTmp=stale,
    )
    if not apply:
        return CommandResult(data, exit_code=DRY_RUN_EXIT)
    manifest = dict(remote)
    manifest["history"] = [
        e for e in retained if e.get("revision") != remote["revision"]
    ]
    if packs:
        manifest["packs"] = {n: e for n, e in packs.items() if n not in drop_packs}
    prune_token = uuid.uuid4().hex
    manifest["prunedAt"] = _iso(_now())
    manifest["prunedBy"] = config.device_id
    manifest["pruneToken"] = prune_token
    body = (json.dumps(manifest, sort_keys=True, indent=1) + "\n").encode()
    try:
        new_etag = client.put(MANIFEST, body, if_match=etag)
    except WebDavError as error:
        if error.status in (409, 412):
            raise _remote_changed(
                "the remote changed while pruning; nothing was deleted"
            ) from None
        raise
    warnings: list[dict] = []
    for name in delete_snaps:
        client.delete(f"snapshots/{name}")
    # a push that ran meanwhile may reference a figure that looked unreferenced:
    # the manifest must still be the exact one just written (matching both
    # pruneToken and ETag when returned by PUT) before any figure goes
    now, now_etag = fetch_manifest(client)
    deleted_blobs: list[str] = []
    same_manifest = (
        now is not None
        and now.get("pruneToken") == prune_token
        and now.get("revision") == remote["revision"]
        and now.get("snapshotId") == remote["snapshotId"]
        and (new_etag is None or now_etag == new_etag)
    )
    if same_manifest:
        for name in sorted(drop_packs):
            client.delete(backup_packs.path_of(name))
        for sha in sorted(orphans):
            client.delete(_blob_path(sha))
        deleted_blobs = sorted(orphans.keys() | dead)
    else:
        warnings.append(
            {
                "code": "PRUNE_BLOBS_SKIPPED",
                "message": "another machine published while this prune ran, so no "
                "figure was deleted; run the prune again",
            }
        )
    for name in stale:
        client.delete(f"tmp/{name}", collection=True)
    warnings += audit(
        "backup.prune",
        {
            "command": "backup prune",
            "keep": keep,
            "deviceId": config.device_id,
            "remote": config.remote_id,
            "snapshotsDeleted": len(delete_snaps),
            "blobsDeleted": len(deleted_blobs),
            **({"actor": actor} if actor else {}),
        },
    )
    data.update(deletedSnapshots=delete_snaps, deletedBlobs=deleted_blobs)
    return CommandResult(data, warnings=warnings)


# ---- remote show / test / doctor -----------------------------------------------------


def remote_show() -> CommandResult:
    config = webdav.load_config()
    assert config is not None
    credentials = resolve_credentials(config)
    warnings = []
    if config.url.startswith("http://") and not webdav.is_loopback(config.host):
        warnings.append(
            {
                "code": "INSECURE_HTTP",
                "message": "this remote uses plain http: the Basic credentials "
                "travel in clear text",
            }
        )
    data = config.view()
    data.update(
        credentialSource=credentials.source,
        passwordSet=credentials.password is not None,
        tls="https (certificate verified)"
        if config.url.startswith("https://")
        else "none (http)",
        configFile=str(webdav.config_path()),
    )
    return CommandResult(data, warnings=warnings)


def remote_test() -> CommandResult:
    config, client = connect()
    client.ensure_dirs("")
    info = client.options("")
    client.propfind("", "0")
    probe = f".expnote-probe-{uuid.uuid4().hex[:12]}"
    payload = uuid.uuid4().bytes
    try:
        client.put(probe, payload)
        got, _ = client.get(probe)
    finally:
        with contextlib.suppress(ResearchError):
            client.delete(probe)
    if got != payload:
        raise ResearchError(
            "BACKUP_REMOTE_UNSUPPORTED",
            "the remote returned different bytes than were written",
            exit_code=6,
        )
    return CommandResult(
        {
            "ok": True,
            "remote": config.remote_id,
            "dav": info["dav"],
            "credentialSource": client.credential_source,
            "wrote": True,
            "read": True,
        }
    )


def doctor() -> CommandResult:
    config = webdav.load_config()
    assert config is not None
    credentials = resolve_credentials(config)
    client = WebDavClient(config, credentials)
    checks: list[dict] = []
    stop = False

    def probe(name: str, action) -> None:
        nonlocal stop
        if stop:
            checks.append({"name": name, "ok": False, "detail": "skipped"})
            return
        try:
            detail = action()
            checks.append({"name": name, "ok": True, "detail": detail or "ok"})
        except WebDavError as error:
            checks.append({"name": name, "ok": False, "detail": error.message})
            if error.code in ("WEBDAV_AUTH_FAILED", "WEBDAV_UNREACHABLE"):
                stop = True
        except ResearchError as error:
            checks.append({"name": name, "ok": False, "detail": error.message})

    tls_ok = config.url.startswith("https://") or webdav.is_loopback(config.host)
    checks.append(
        {
            "name": "tls",
            "ok": tls_ok,
            "detail": "https, certificate verified"
            if config.url.startswith("https://")
            else (
                "http on a loopback host"
                if tls_ok
                else "plain http sends credentials in clear text"
            ),
        }
    )
    checks.append(
        {
            "name": "credentials",
            "ok": credentials.password is not None,
            "detail": f"source: {credentials.source}",
        }
    )
    # files below `tmp`, no folder of their own: some servers delete no folder
    run = f"tmp/doctor-{uuid.uuid4().hex[:10]}"
    etag: list[str] = []

    def options() -> str:
        client.ensure_dirs("")
        info = client.options("")
        return client._display(f"DAV: {info['dav'] or '-'}")

    def propfind() -> str:
        rows = client.propfind("", "0")
        return f"{len(rows)} resource(s)"

    def mkcol() -> str:
        client.ensure_dirs("tmp")
        return "collections can be created"

    def put_etag() -> str:
        answered = client.put(f"{run}-a", b"one")
        body, seen = client.get(f"{run}-a")
        if body != b"one" or not seen:
            raise ResearchError(
                "DOCTOR", "a file read back has other bytes or no ETag", exit_code=6
            )
        etag.append(seen)
        if answered:
            return "PUT returns an ETag"
        return "GET returns an ETag (PUT does not)"

    def if_match() -> str:
        try:
            client.put(f"{run}-a", b"two", if_match='"expnote-not-the-etag"')
        except WebDavError as error:
            if error.status not in (409, 412):
                raise
        else:
            raise ResearchError(
                "DOCTOR", "the server ignored If-Match (it overwrote the file)",
                exit_code=6,
            )  # fmt: skip
        try:
            client.put(f"{run}-a", b"two", if_match=etag[0])
        except WebDavError as error:
            if error.status not in (409, 412):
                raise
            raise ResearchError(
                "DOCTOR", "the server refuses If-Match with the ETag it gave itself",
                exit_code=6,
            ) from None  # fmt: skip
        return "If-Match is enforced"

    def if_none_match() -> str:
        try:
            client.put(f"{run}-a", b"three", if_none_match="*")
        except WebDavError as error:
            if error.status not in (409, 412):
                raise
            return "If-None-Match: * is enforced"
        return (
            "If-None-Match: * is ignored. Only the very first push uses it, and it "
            "looks again right before it writes: do not make it from two machines at "
            "the same time"
        )

    def move() -> str:
        client.put(f"{run}-b", b"b")
        client.move(f"{run}-b", f"{run}-c", overwrite=False)
        try:
            client.move(f"{run}-a", f"{run}-c", overwrite=False)
        except WebDavError as error:
            if error.status not in (409, 412):
                raise
            if client.get(f"{run}-c")[0] == b"b":
                return "MOVE with Overwrite: F is enforced"
        raise ResearchError(
            "DOCTOR", "MOVE overwrote an existing file despite Overwrite: F",
            exit_code=6,
        )  # fmt: skip

    def cleanup() -> str:
        for name in "abc":
            client.delete(f"{run}-{name}")
        return "probe files removed"

    probe("options", options)
    probe("propfind", propfind)
    probe("mkcol", mkcol)
    probe("put-etag", put_etag)
    probe("if-match", if_match)
    probe("if-none-match", if_none_match)
    probe("move-overwrite-false", move)
    if not stop or checks and any(c["name"] == "mkcol" and c["ok"] for c in checks):
        with contextlib.suppress(ResearchError):
            stop = False
            probe("delete", cleanup)
    servers = live_web_servers()
    checks.append(
        {
            "name": "local-writers",
            "ok": not servers,
            "detail": "no expnote web server is running"
            if not servers
            else "a web server is running (pid "
            f"{servers[0]['pid']}): a pull would be refused",
        }
    )
    ok = all(c["ok"] for c in checks)
    return CommandResult(
        {
            "ok": ok,
            "checks": checks,
            "credentialSource": credentials.source,
            "remote": config.remote_id,
        },
        exit_code=0 if ok else 1,
    )

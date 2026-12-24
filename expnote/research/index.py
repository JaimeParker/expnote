"""Vault index: an SQLite mirror of the vault walk, notes, links and search text.

Disposable and rebuildable (`reindex --full`). It lives under the expnote data
home, never in the vault. One writer at a time (flock); readers open it with
`mode=ro`. `snapshot_from_index` rebuilds a `VaultSnapshot` from it without
reading any note from disk, so `checks.py` is unchanged.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from expnote.path_guard import PathGuardError, open_regular_nofollow
from expnote.research.errors import ResearchError
from expnote.research.extract import (
    aliases_of,
    extract_decision_refs,
    extract_links,
    first_h1,
    nodes_from_quote_map,
    parse_todo_lines,
    quote_map,
)
from expnote.research.model import Note, parse_note
from expnote.research.profile import Profile
from expnote.research.registry import ProjectContext, load_registry
from expnote.research.runs import ids_in_workspaces
from expnote.research.snapshot import (
    VaultSnapshot,
    _alias_index,
    _read_within,
    _registry,
    build_decisions_and_deviations,
)
from expnote.research.textkit import (
    fold,
    glob_to_regex,
    headings,
    is_attachment_name,
    nfc,
    sha256_text,
)
from expnote.workspace import data_home

INDEX_SCHEMA = 2
ENGINE_VERSION = "research-index-1"
IMAGE_EXTS = frozenset({"png", "jpg", "jpeg", "gif", "svg", "webp", "bmp"})
DEFAULT_CONFLICT_GLOBS = ("*.sync-conflict-*", "*conflicted copy*", "* (conflict *)*")
LOCK_TIMEOUT_SECONDS = 15.0
STAT_WORKERS = 16

DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE files(
  id INTEGER PRIMARY KEY,
  rel TEXT NOT NULL UNIQUE,
  nrel TEXT NOT NULL,
  kind TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  sha256 TEXT,
  project_id TEXT,
  is_conflict INTEGER NOT NULL DEFAULT 0,
  ignored_reason TEXT,
  carrier TEXT NOT NULL DEFAULT 'file',
  doc_id TEXT,
  logical_rel TEXT,
  stamp TEXT
);
CREATE INDEX files_nrel ON files(nrel);
CREATE TABLE notes(
  file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
  stem TEXT NOT NULL,
  cstem TEXT NOT NULL,
  type TEXT,
  entity_id TEXT,
  schema TEXT,
  status TEXT,
  title TEXT NOT NULL,
  plan_link TEXT,
  plan_id TEXT,
  fm_json TEXT NOT NULL,
  fm_quote TEXT NOT NULL,
  fm_error TEXT,
  fm_error_kind TEXT,
  has_fm INTEGER NOT NULL,
  fm_raw TEXT NOT NULL,
  body TEXT NOT NULL,
  body_sha256 TEXT NOT NULL
);
CREATE INDEX notes_cstem ON notes(cstem);
CREATE INDEX notes_type ON notes(type);
CREATE TABLE aliases(
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  alias_cstem TEXT NOT NULL
);
CREATE INDEX aliases_cstem ON aliases(alias_cstem);
CREATE TABLE headings(
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  level INTEGER NOT NULL,
  text TEXT NOT NULL,
  line INTEGER NOT NULL
);
CREATE INDEX headings_file ON headings(file_id);
CREATE TABLE links(
  id INTEGER PRIMARY KEY,
  src_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  raw TEXT NOT NULL,
  target TEXT NOT NULL,
  target_stem TEXT NOT NULL,
  resolved_file_id INTEGER,
  resolution TEXT NOT NULL,
  line INTEGER NOT NULL,
  in_frontmatter INTEGER NOT NULL
);
CREATE INDEX links_src ON links(src_file_id);
CREATE INDEX links_dst ON links(resolved_file_id);
CREATE INDEX links_stem ON links(target_stem);
CREATE TABLE decision_refs(
  src_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  number INTEGER NOT NULL,
  form TEXT NOT NULL,
  line INTEGER NOT NULL
);
CREATE INDEX decision_refs_number ON decision_refs(number);
CREATE INDEX decision_refs_src ON decision_refs(src_file_id);
CREATE TABLE todos(
  src_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  todo_id TEXT NOT NULL,
  synthetic INTEGER NOT NULL,
  state TEXT NOT NULL,
  line INTEGER NOT NULL,
  line_sha TEXT NOT NULL,
  text TEXT NOT NULL,
  fields_json TEXT NOT NULL
);
CREATE INDEX todos_src ON todos(src_file_id);
CREATE VIRTUAL TABLE fts_notes USING fts5(
  stem, title, headings, body, tokenize='trigram'
);
"""


# ---- locations and errors -----------------------------------------------------


def index_dir(vault_id: str) -> Path:
    return data_home() / "research" / "index" / vault_id.replace("/", "_")


def index_path(vault_id: str) -> Path:
    return index_dir(vault_id) / "index.sqlite"


def trigram_supported() -> bool:
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(a, tokenize='trigram')")
        conn.close()
        return True
    except sqlite3.Error:
        return False


def _locked_error(path: Path) -> ResearchError:
    return ResearchError(
        "ENV_INDEX_LOCKED",
        f"another process is writing the index ({path})",
        exit_code=6,
        retryable=True,
        remediation="retry in a few seconds",
    )


@contextlib.contextmanager
def _writer_lock(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / "index.lock", "a+")  # noqa: SIM115
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    try:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise _locked_error(directory) from None
                time.sleep(0.1)
        yield
    finally:
        handle.close()


# ---- walk ---------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class VirtualRef:
    """Where a SQLite-carried document lives (schema v23)."""

    project_id: str
    doc_id: str
    slug: str
    logical_rel: str | None = None  # vault-relative path of the migrated source
    stamp: str = ""  # full digest of everything that shapes the listing
    raw: bytes = b""  # the stored text, read in the same snapshot as the stamp


@dataclasses.dataclass(frozen=True)
class WalkEntry:
    rel: str  # as stored on disk, POSIX
    nrel: str  # NFC
    kind: str  # md | attachment
    size: int
    mtime_ns: int
    # Set for `@docs/<doc_id>.md`: no file exists, the text is in the store.
    virtual: VirtualRef | None = None


def walk_vault(
    vault_root: Path, profile: Profile, symlinks: list[str] | None = None
) -> tuple[list[WalkEntry], list[str]]:
    """Every file outside pruned directories; also the pruned directories.

    Mirrors `snapshot._walk_names`: directories named in `skip_dirs` or starting
    with a dot are pruned, dot-files are kept, `.md` matches case-insensitively and
    symlinked directories and files are neither listed nor entered (a link could
    point outside the vault); their paths are appended to `symlinks`. The
    stats run on a thread pool because a serial `stat` costs about a millisecond
    per file on a drvfs mount.
    """
    pending: list[tuple[str, os.DirEntry]] = []
    pruned: list[str] = []
    stack = [("", str(vault_root))]
    while stack:
        rel_dir, path = stack.pop()
        with os.scandir(path) as listing:
            for entry in listing:
                rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                if entry.is_symlink():
                    # Checked first: a link to a directory also answers
                    # `is_dir()`, and none is entered, listed or pruned by name.
                    if symlinks is not None:
                        symlinks.append(rel)
                elif entry.is_dir():
                    if (
                        entry.name in profile.skip_dirs
                        or entry.name == "_expnote"
                        or entry.name.startswith(".")
                    ):
                        pruned.append(rel)
                    else:
                        stack.append((rel, entry.path))
                else:
                    pending.append((rel, entry))

    def stat(item: tuple[str, os.DirEntry]) -> WalkEntry | None:
        rel, entry = item
        try:
            info = entry.stat()
        except OSError:
            return None  # broken symlink or vanished file
        kind = "md" if entry.name.lower().endswith(".md") else "attachment"
        return WalkEntry(rel, nfc(rel), kind, info.st_size, info.st_mtime_ns)

    with ThreadPoolExecutor(max_workers=STAT_WORKERS) as pool:
        entries = [e for e in pool.map(stat, pending) if e is not None]
    return entries, sorted(pruned)


class ConflictMatcher:
    """Sync-conflict file names: core patterns plus the profile's `conflict_globs`."""

    def __init__(self, profile: Profile):
        patterns = [*DEFAULT_CONFLICT_GLOBS, *profile.conflict_globs]
        self._name = [glob_to_regex(g) for g in patterns if "/" not in g]
        self._path = [glob_to_regex(g) for g in patterns if "/" in g]

    def matches(self, rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return any(rx.match(name) for rx in self._name) or any(
            rx.match(rel) for rx in self._path
        )


def project_prefixes(context: ProjectContext) -> list[tuple[str, str]]:
    """(vault-relative project dir, project id) for projects sharing this vault."""
    found = {}
    with contextlib.suppress(ResearchError):
        for entry in load_registry().projects.values():
            if entry.vault_id != context.entry.vault_id:
                continue
            base = entry.vault_root.replace("\\", "/").rstrip("/")
            path = entry.project_dir.replace("\\", "/").rstrip("/")
            if path == base:
                found[""] = entry.id
            elif path.startswith(base + "/"):
                found[path[len(base) + 1 :]] = entry.id
    found[project_rel(context)] = context.entry.id
    return sorted(found.items(), key=lambda item: -len(item[0]))


def project_rel(context: ProjectContext) -> str:
    """Vault-relative project directory (POSIX); "" when it is the vault root."""
    resolved = context.resolved
    try:
        rel = resolved.project_dir.relative_to(resolved.vault_root).as_posix()
    except ValueError:
        return resolved.project_dir.as_posix()
    return "" if rel == "." else rel


def rel_prefix(context: ProjectContext) -> str:
    """Prefix every vault-relative path of the project starts with.

    `""` for a plain folder (project dir == vault root), else `"<rel>/"`.
    """
    rel = project_rel(context)
    return f"{rel}/" if rel else ""


def _project_of(rel: str, prefixes: list[tuple[str, str]]) -> str | None:
    for prefix, project_id in prefixes:
        if rel.startswith(f"{prefix}/" if prefix else ""):
            return project_id
    return None


# ---- link resolution -------------------------------------------------------------


class Resolver:
    """Vault-wide name resolution, same rules as `VaultSnapshot.resolve`."""

    def __init__(self, files: list[tuple[int, str, str]], aliases, exts):
        self.exts = exts
        self.md: dict[str, list[int]] = {}
        self.attach: dict[str, list[int]] = {}
        self.noext: dict[str, list[int]] = {}
        self.att_rel: dict[str, list[int]] = {}
        self.alias: dict[str, list[int]] = {}
        for fid, nrel, kind in sorted(files, key=lambda f: f[1]):
            name = nrel.rsplit("/", 1)[-1]
            if kind == "md":
                self.md.setdefault(name[:-3].casefold(), []).append(fid)
                self.noext.setdefault(nrel[:-3].casefold(), []).append(fid)
            else:
                self.attach.setdefault(name.casefold(), []).append(fid)
                self.att_rel.setdefault(nrel.casefold(), []).append(fid)
        for fid, alias_cstem in aliases:
            self.alias.setdefault(alias_cstem, []).append(fid)

    def resolve(self, target: str, src_id: int) -> tuple[int | None, str]:
        if not target:
            return src_id, "file"
        key = fold(target)
        if "/" in key:
            for table in (self.noext, self.att_rel):
                for path, ids in table.items():
                    if path == key or path.endswith("/" + key):
                        return ids[0], "file"
            return None, "none"
        if is_attachment_name(key, self.exts):
            ids = self.attach.get(key)
            return (ids[0], "file") if ids else (None, "none")
        ids = self.md.get(key)
        if ids:
            return ids[0], "file"
        ids = self.alias.get(key)
        if ids:
            return ids[0], "alias"
        return None, "none"


# ---- refresh -----------------------------------------------------------------------


@dataclasses.dataclass
class RefreshStats:
    files: int = 0
    notes: int = 0
    added: int = 0
    changed: int = 0
    removed: int = 0
    reparsed: int = 0
    rebuilt: bool = False
    links_resolved: int = 0
    links_unresolved: int = 0
    images: int = 0
    conflicts: int = 0
    symlink_skipped: int = 0
    elapsed_ms: int = 0
    refreshed: bool = True
    warnings: list[dict] = dataclasses.field(default_factory=list)

    @property
    def files_changed(self) -> int:
        return self.added + self.changed + self.removed

    def meta(self) -> dict:
        return {"refreshed": self.refreshed, "filesChanged": self.files_changed}


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, value))


def _remove_database(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(path) + suffix)


def _create_database(path: Path, vault_id: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(DDL)
    _meta_set(conn, "index_schema", str(INDEX_SCHEMA))
    _meta_set(conn, "vault_id", vault_id)
    _meta_set(conn, "engine_version", ENGINE_VERSION)
    # Names this database: a full reindex starts content_rev over, so derived
    # indexes compare the generation as well as the revision.
    _meta_set(conn, "generation", uuid.uuid4().hex)
    conn.commit()
    return conn


def _open_writer(
    path: Path, vault_id: str, full: bool
) -> tuple[sqlite3.Connection, bool]:
    if full:
        _remove_database(path)
    elif path.exists():
        try:
            conn = sqlite3.connect(path)
            if _meta_get(conn, "index_schema") == str(INDEX_SCHEMA):
                conn.execute("PRAGMA foreign_keys=ON")
                return conn, False
            conn.close()
        except sqlite3.DatabaseError:
            pass
        _remove_database(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = _create_database(path, vault_id)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn, True


@dataclasses.dataclass
class _Existing:
    id: int
    size: int
    mtime_ns: int
    sha256: str | None
    kind: str
    project_id: str | None
    is_conflict: int
    stamp: str | None = None
    carrier: str = "file"


def _drop_note_rows(conn: sqlite3.Connection, file_id: int) -> None:
    for table in ("notes", "aliases", "headings", "links", "decision_refs", "todos"):
        column = (
            "file_id" if table in ("notes", "aliases", "headings") else "src_file_id"
        )
        conn.execute(f"DELETE FROM {table} WHERE {column}=?", (file_id,))
    conn.execute("DELETE FROM fts_notes WHERE rowid=?", (file_id,))


def refresh_index(
    context: ProjectContext, *, full: bool = False, workspaces: list[str] | None = None
) -> RefreshStats:
    """Bring the index up to date with the vault (single writer, atomic)."""
    started = time.perf_counter()
    vault_id = context.resolved.index_id
    directory = index_dir(vault_id)
    # Fail closed BEFORE the writer may delete the existing index (`--full`): a
    # pending two-store recovery makes the carried documents unknowable, and the
    # cache that is there is the only record of them.
    refuse_pending_projects(context)
    with _writer_lock(directory):
        conn, rebuilt = _open_writer(directory / "index.sqlite", vault_id, full)
        try:
            stats = _refresh(conn, context, rebuilt, workspaces)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    stats.elapsed_ms = int((time.perf_counter() - started) * 1000)
    return stats


# State-directory folders that hold copies and bookkeeping, not live notes.
# "backups" is the folder `methodology_adopt.BACKUP_DIR` names (kept as a literal
# so the index does not import the adoption module and its stores).
STATE_DIRS_NOT_INDEXED = frozenset(
    {"journal", "migration", "revisions", "exports", "proposals", "backups"}
)


def _is_managed_state(rel: str) -> bool:
    """Bookkeeping of a standalone project's state directory: never notes."""
    first, _, rest = rel.partition("/")
    if rest:
        return first in STATE_DIRS_NOT_INDEXED
    return (
        ".sqlite" in first or first.endswith(".jsonl") or first.startswith(".two_store")
    )


def _shadow_rel(prefix: str, file_key: str, source_rel: str | None) -> str | None:
    """The vault-relative path of the file a migrated document was read from
    (None for a document born in the store)."""
    from expnote.research.carriers import VIRTUAL_DIR

    if source_rel:
        return source_rel
    if file_key.startswith(f"{VIRTUAL_DIR}/") or file_key.startswith("@discuss/"):
        return None
    if file_key.startswith("@vault/"):
        return file_key[len("@vault/") :]
    return f"{prefix}/{file_key}" if prefix else file_key


def refuse_pending_projects(context: ProjectContext) -> None:
    """`STORE_RECOVERY_PENDING` when any project sharing this vault has an
    interrupted two-store commit: whatever its carrier, a store that waits for
    recovery cannot be listed (a partly migrated project keeps `carrier=file`
    and still has `@docs/` documents)."""
    from expnote.research.refs import refuse_pending_recovery

    for _, project_id in project_prefixes(context):
        refuse_pending_recovery(project_id)


def virtual_entries(context: ProjectContext) -> tuple[list[WalkEntry], set[str]]:
    """`@docs/<doc_id>.md` for every SQLite-carried Overview document.

    Read-only: the store is never opened for writing, recovered or migrated.
    Each entry carries the full stamp of its document and the text read in the
    same snapshot, so what the index stamps is what it parses. While a
    two-store recovery is pending the store cannot be trusted: a project that
    has (or lists) carried documents fails closed with `STORE_RECOVERY_PENDING`
    (the existing index stays as it is) rather than pruning them.
    """
    from expnote.research.carriers import carried_docs, virtual_rel

    out: list[WalkEntry] = []
    shadowed: set[str] = set()
    refuse_pending_projects(context)
    for prefix, project_id in project_prefixes(context):
        for doc in carried_docs(project_id):
            # The file a migrated document came from may still sit in the
            # vault until it is retired; the store copy is the one indexed.
            shadow = _shadow_rel(prefix, doc.file_key, doc.source_rel)
            if shadow:
                shadowed.add(shadow)
            rel = virtual_rel(prefix, doc.doc_id)
            out.append(
                WalkEntry(
                    rel,
                    nfc(rel),
                    "md",
                    doc.size,
                    0,
                    VirtualRef(
                        project_id,
                        doc.doc_id,
                        doc.slug,
                        nfc(doc.source_rel) if doc.source_rel else None,
                        doc.stamp,
                        doc.raw,
                    ),
                )
            )
    return out, shadowed


def walk_physical(
    context: ProjectContext, symlinks: list[str] | None = None
) -> tuple[list[WalkEntry], list[str]]:
    """The files on disk (no SQLite-carried document), as the index sees them."""
    profile = context.profile
    vault_root = context.resolved.vault_root
    entries, pruned = walk_vault(vault_root, profile, symlinks)
    resolved = context.resolved
    if resolved.entry.layout == "managed":
        entries = [e for e in entries if not _is_managed_state(e.rel)]
        pruned = [p for p in pruned if p not in STATE_DIRS_NOT_INDEXED]
    if resolved.research_dir:
        prefix = resolved.logical_path(resolved.research_dir)
        for folder in sorted(resolved.research_dir.iterdir()):
            if folder.is_symlink():
                if symlinks is not None:
                    symlinks.append(f"{prefix}/{folder.name}")
                continue
            if (
                not folder.is_dir()
                or folder.name in STATE_DIRS_NOT_INDEXED
                or folder.name.startswith(".")
            ):
                continue
            managed, _ = walk_vault(folder, profile, symlinks)
            for item in managed:
                rel = f"{prefix}/{folder.name}/{item.rel}"
                if resolved.physical_path(rel).is_symlink():
                    if symlinks is not None:
                        symlinks.append(rel)
                else:
                    entries.append(dataclasses.replace(item, rel=rel, nrel=nfc(rel)))
    return entries, pruned


def walk_project(
    context: ProjectContext, symlinks: list[str] | None = None
) -> tuple[list[WalkEntry], list[str]]:
    """Use the same input set for indexing and freshness diagnostics."""
    entries, pruned = walk_physical(context, symlinks)
    virtual, shadowed = virtual_entries(context)
    # A real file at a path the store lists a document under is a collision,
    # detected here while the physical entry still exists (never hidden): the
    # index would otherwise show the store's document and silently lose the file.
    virtual_rels = {e.rel for e in virtual}
    collisions = sorted(e.rel for e in entries if e.rel in virtual_rels)
    if collisions:
        raise ResearchError(
            "CARRIER_VIRTUAL_COLLISION",
            "the vault holds file(s) at a path the SQLite carrier lists documents "
            f"under ({', '.join(collisions[:5])})",
            exit_code=5,
            remediation="rename or move those files out of an `@docs/` folder",
            details={"paths": collisions},
        )
    if shadowed:
        entries = [e for e in entries if e.rel not in shadowed]
    entries += virtual
    return entries, pruned


def _refresh(
    conn: sqlite3.Connection,
    context: ProjectContext,
    rebuilt: bool,
    workspaces: list[str] | None,
) -> RefreshStats:
    profile = context.profile
    stats = RefreshStats(rebuilt=rebuilt)
    conflicts = ConflictMatcher(profile)
    prefixes = project_prefixes(context)
    symlinks: list[str] = []
    entries, pruned = walk_project(context, symlinks)
    stats.symlink_skipped = len(symlinks)
    resolved = context.resolved
    existing = {
        row[0]: _Existing(*row[1:])
        for row in conn.execute(
            "SELECT rel, id, size, mtime_ns, sha256, kind, project_id, is_conflict, "
            "stamp, carrier FROM files"
        )
    }
    profile_key = f"profile_sha256:{context.entry.id}"
    profile_changed = _meta_get(conn, profile_key) != context.profile_sha256
    walked = {e.rel for e in entries}
    name_set_changed = False
    parsed: dict[int, Note] = {}
    texts: dict[int, str] = {}
    derive_only: set[int] = set()

    for rel, old in existing.items():
        if rel in walked:
            continue
        _drop_note_rows(conn, old.id)
        conn.execute("DELETE FROM files WHERE id=?", (old.id,))
        stats.removed += 1
        name_set_changed = name_set_changed or not old.is_conflict

    wanted = [
        e
        for e in entries
        if e.kind == "md"
        and not conflicts.matches(e.rel)
        and _may_need_parse(existing.get(e.rel), e)
    ]
    contents = _read_many(resolved, [e.rel for e in wanted if e.virtual is None])
    contents.update(_read_virtual([e for e in wanted if e.virtual is not None]))
    # A document the store now carries is never parsed from a stale row, nor
    # a file from a virtual one: the carrier is part of the row's identity.
    for entry in sorted(entries, key=lambda e: e.rel):
        is_conflict = int(conflicts.matches(entry.rel))
        project_id = _project_of(entry.nrel, prefixes)
        reason = "conflict" if is_conflict else None
        old = existing.get(entry.rel)
        parse = False
        if old is None:
            cursor = conn.execute(
                "INSERT INTO files(rel, nrel, kind, size, mtime_ns, project_id, "
                "is_conflict, ignored_reason, carrier, doc_id, logical_rel, stamp) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (entry.rel, entry.nrel, entry.kind, entry.size, entry.mtime_ns,
                 project_id, is_conflict, reason, *_carrier_columns(entry)),
            )  # fmt: skip
            file_id = cursor.lastrowid
            stats.added += 1
            name_set_changed = name_set_changed or not is_conflict
            parse = entry.kind == "md" and not is_conflict
        else:
            file_id = old.id
            flipped = bool(old.is_conflict) != bool(is_conflict)
            stat_changed = _stat_changed(old, entry)
            if not (stat_changed or flipped or old.project_id != project_id):
                if profile_changed and entry.kind == "md" and not is_conflict:
                    derive_only.add(file_id)
                continue
            carrier, doc_id, logical_rel, stamp = _carrier_columns(entry)
            conn.execute(
                "UPDATE files SET size=?, mtime_ns=?, project_id=?, is_conflict=?, "
                "ignored_reason=?, carrier=?, doc_id=?, logical_rel=?, stamp=? "
                "WHERE id=?",
                (entry.size, entry.mtime_ns, project_id, is_conflict, reason,
                 carrier, doc_id, logical_rel, stamp, file_id),
            )  # fmt: skip
            if flipped:
                name_set_changed = True
                _drop_note_rows(conn, file_id)
            if entry.kind == "md" and not is_conflict:
                if flipped or old.sha256 is None or entry.virtual is not None:
                    # A carried document is re-listed whenever its stamp moved
                    # (a rename changes the listing without changing the text).
                    parse = True
                elif stat_changed:
                    raw = contents.get(entry.rel)
                    if raw is None:
                        continue
                    if (
                        hashlib.sha256(raw).hexdigest() == old.sha256
                    ):  # touched, not edited
                        if profile_changed:
                            derive_only.add(file_id)
                        continue
                    parse = True
            else:
                stats.changed += 1  # attachment edited, or a conflict-file flip
        if parse:
            if old is not None:
                stats.changed += 1
            if _store_parsed(
                conn, file_id, entry, parsed, texts, contents.get(entry.rel)
            ):
                name_set_changed = True
            stats.reparsed += 1

    _write_parsed_notes(conn, parsed)
    resolver = _build_resolver(conn, profile)
    link_rows = 0
    for file_id, note in parsed.items():
        link_rows += _write_links(conn, file_id, note, texts[file_id], resolver)
    if name_set_changed:
        _reresolve_links(conn, resolver, skip=set(parsed))
    run_warnings = _resolve_run_links(conn, context, workspaces)
    stats.warnings += run_warnings
    content_changed = (
        rebuilt
        or profile_changed
        or name_set_changed
        or bool(parsed)
        or bool(derive_only)
        or stats.files_changed > 0
    )
    if content_changed:
        conn.execute(
            "UPDATE notes SET plan_id = CASE WHEN type='plan' THEN entity_id ELSE "
            "(SELECT p.entity_id FROM notes p WHERE p.type='plan' "
            "AND p.cstem=notes.plan_link "
            "LIMIT 1) END"
        )
    derive_ids = set(parsed) | derive_only
    if profile_changed:
        derive_ids |= {r[0] for r in conn.execute("SELECT file_id FROM notes")}
    if derive_ids:
        _write_derived(conn, context, derive_ids, parsed)
    rev = int(_meta_get(conn, "content_rev") or 0)
    if content_changed or rev == 0:
        _meta_set(conn, "content_rev", str(rev + 1))
    _meta_set(conn, profile_key, context.profile_sha256)
    _meta_set(conn, "built_at", datetime.now(UTC).replace(microsecond=0).isoformat())
    _meta_set(conn, "pruned_dirs", json.dumps(pruned, ensure_ascii=False))
    stats.files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    stats.notes = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
    stats.conflicts = conn.execute(
        "SELECT COUNT(*) FROM files WHERE is_conflict=1"
    ).fetchone()[0]
    stats.links_resolved = conn.execute(
        "SELECT COUNT(*) FROM links WHERE resolution != 'none'"
    ).fetchone()[0]
    stats.links_unresolved = conn.execute(
        "SELECT COUNT(*) FROM links WHERE resolution = 'none'"
    ).fetchone()[0]
    exts = tuple(IMAGE_EXTS)
    stats.images = sum(
        1
        for (rel,) in conn.execute(
            "SELECT rel FROM files WHERE kind='attachment' AND is_conflict=0"
        )
        if rel.rsplit(".", 1)[-1].lower() in exts
    )
    del link_rows
    return stats


def _carrier_columns(
    entry: WalkEntry,
) -> tuple[str, str | None, str | None, str | None]:
    """(carrier, doc_id, logical_rel, stamp) of a walk entry."""
    virtual = entry.virtual
    if virtual is None:
        return "file", None, None, None
    return "sqlite", virtual.doc_id, virtual.logical_rel, virtual.stamp


def _stat_changed(old: _Existing, entry: WalkEntry) -> bool:
    if entry.virtual is not None:
        return old.carrier != "sqlite" or old.stamp != entry.virtual.stamp
    return old.carrier != "file" or (old.size, old.mtime_ns) != (
        entry.size,
        entry.mtime_ns,
    )


def _may_need_parse(old: _Existing | None, entry: WalkEntry) -> bool:
    return old is None or bool(old.is_conflict) or _stat_changed(old, entry)


def _read_virtual(entries: list[WalkEntry]) -> dict[str, bytes]:
    """The stored text of SQLite-carried documents, by their `@docs/` path:
    the bytes the walk read in the same snapshot as the stamp."""
    return {entry.rel: entry.virtual.raw for entry in entries}


def _read_many(resolved, rels: list[str]) -> dict[str, bytes]:
    """File bytes by relative path, read on a thread pool (drvfs reads are slow)."""

    def read(rel: str) -> tuple[str, bytes | None]:
        # Never through a link: the walk skipped links, but a file may have
        # been swapped for one since it was listed.
        try:
            return rel, open_regular_nofollow(resolved.physical_path(rel))
        except (PathGuardError, OSError):
            return rel, None

    with ThreadPoolExecutor(max_workers=STAT_WORKERS) as pool:
        return {rel: raw for rel, raw in pool.map(read, rels) if raw is not None}


def _store_parsed(
    conn: sqlite3.Connection,
    file_id: int,
    entry: WalkEntry,
    parsed: dict[int, Note],
    texts: dict[int, str],
    raw: bytes | None,
) -> bool:
    """Parse one file into memory and drop its old rows; True if its aliases changed."""
    raw = raw or b""
    note = parse_note(Path(entry.rel), entry.rel, raw.decode("utf-8", errors="replace"))
    if entry.virtual is not None:
        note.stem_override = entry.virtual.slug
        note.carrier = "sqlite"
        note.doc_id = entry.virtual.doc_id
    parsed[file_id] = note
    texts[file_id] = note.text
    old_aliases = {
        row[0]
        for row in conn.execute(
            "SELECT alias_cstem FROM aliases WHERE file_id=?", (file_id,)
        )
    }
    conn.execute(
        "UPDATE files SET sha256=? WHERE id=?",
        (hashlib.sha256(raw).hexdigest(), file_id),
    )
    _drop_note_rows(conn, file_id)
    return old_aliases != {fold(a) for a in aliases_of(note)}


def _write_parsed_notes(conn: sqlite3.Connection, parsed: dict[int, Note]) -> None:
    for file_id, note in parsed.items():
        text, body = note.text, note.body
        fm_raw = text[: len(text) - len(body)]
        offset = fm_raw.count("\n")
        heads = headings(body)
        entity_id = note.fm.get("id") if isinstance(note.fm.get("id"), str) else None
        title = note.fm.get("title")
        title = title if isinstance(title, str) and title else None
        title = title or first_h1(body) or note.stem
        status = note.fm.get("status")
        plan_link = note.link_field("plan")
        conn.execute(
            "INSERT INTO notes(file_id, stem, cstem, type, entity_id, schema, status, "
            "title, plan_link, fm_json, fm_quote, fm_error, fm_error_kind, has_fm, "
            "fm_raw, body, body_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (file_id, note.stem, note.cstem, note.type, entity_id, note.schema,
             status if isinstance(status, str) else None, title, plan_link,
             json.dumps(note.fm, ensure_ascii=False),
             json.dumps(quote_map(note.fm_nodes)), note.fm_error,
             note.fm_error_kind, int(note.has_fm), fm_raw, body, sha256_text(body)),
        )  # fmt: skip
        conn.executemany(
            "INSERT INTO aliases(file_id, alias_cstem) VALUES(?,?)",
            [(file_id, fold(a)) for a in aliases_of(note)],
        )
        conn.executemany(
            "INSERT INTO headings(file_id, level, text, line) VALUES(?,?,?,?)",
            [(file_id, level, text_, offset + idx + 1) for idx, level, text_ in heads],
        )
        conn.execute(
            "INSERT INTO fts_notes(rowid, stem, title, headings, body) "
            "VALUES(?,?,?,?,?)",
            (file_id, note.stem, title, "\n".join(h[2] for h in heads), body),
        )


def _project_logical(logical_rel: str | None, prefix: str) -> str | None:
    """`logical_rel` relative to the project prefix (like `Note.rel`)."""
    if not logical_rel:
        return None
    return logical_rel[len(prefix) :] if logical_rel.startswith(prefix) else logical_rel


def _named(nrel: str, carrier: str, logical_rel: str | None, stem: str | None) -> str:
    """The path links resolve a note by: `nrel` for a file; for a SQLite-carried
    document the path it was migrated from (so `[[plans/Old]]` keeps working),
    else a name its slug gives it (`@docs/<doc_id>.md` is not one)."""
    if carrier != "sqlite":
        return nrel
    if logical_rel:
        return logical_rel
    if stem:
        return f"{nrel.rsplit('/', 1)[0]}/{stem}.md"
    return nrel


def _build_resolver(conn: sqlite3.Connection, profile: Profile) -> Resolver:
    files = [
        (fid, _named(nrel, carrier, logical, stem), kind)
        for fid, nrel, kind, carrier, logical, stem in conn.execute(
            "SELECT f.id, f.nrel, f.kind, f.carrier, f.logical_rel, n.stem "
            "FROM files f LEFT JOIN notes n ON n.file_id = f.id "
            "WHERE f.is_conflict=0"
        )
    ]
    aliases = conn.execute(
        "SELECT a.file_id, a.alias_cstem FROM aliases a JOIN files f ON f.id=a.file_id "
        "WHERE f.is_conflict=0 ORDER BY f.nrel"
    ).fetchall()
    return Resolver(files, aliases, profile.attachment_exts)


def _write_links(
    conn: sqlite3.Connection, file_id: int, note: Note, text: str, resolver: Resolver
) -> int:
    fm_len = len(text) - len(note.body)
    rows = []
    for link in extract_links(text, fm_len):
        resolved, resolution = resolver.resolve(link.target, file_id)
        rows.append(
            (file_id, link.kind, link.raw, link.target, link.target_stem, resolved,
             resolution, link.line, int(link.in_frontmatter))
        )  # fmt: skip
    conn.executemany(
        "INSERT INTO links(src_file_id, kind, raw, target, target_stem, "
        "resolved_file_id, resolution, line, in_frontmatter) VALUES(?,?,?,?,?,?,?,?,?)",
        rows,
    )
    return len(rows)


def _reresolve_links(
    conn: sqlite3.Connection, resolver: Resolver, skip: set[int]
) -> None:
    updates = []
    for link_id, src, target, old_id, old_resolution in conn.execute(
        "SELECT id, src_file_id, target, resolved_file_id, resolution FROM links"
    ).fetchall():
        if src in skip:
            continue
        resolved, resolution = resolver.resolve(target, src)
        if resolution == "none" and old_resolution in ("run", "doc"):
            continue  # settled by the run pass
        if (resolved, resolution) != (old_id, old_resolution):
            updates.append((resolved, resolution, link_id))
    conn.executemany(
        "UPDATE links SET resolved_file_id=?, resolution=? WHERE id=?", updates
    )


def _resolve_run_links(
    conn: sqlite3.Connection, context: ProjectContext, workspaces: list[str] | None
) -> list[dict]:
    """Mark `[[run_id]]` / `[[doc_id]]` links that only the workspace DB knows."""
    regex = context.profile.run_id_regex
    names = workspaces if workspaces is not None else linked_workspaces(context)
    if not regex or not names:
        return []
    pattern = re.compile(regex)
    candidates = {
        stem
        for (stem,) in conn.execute(
            "SELECT DISTINCT target_stem FROM links "
            "WHERE resolution IN ('none', 'run', 'doc')"
        )
        if pattern.fullmatch(stem)
    }
    if not candidates:
        return []
    found, problems = ids_in_workspaces(names, candidates)
    warnings = [
        {"code": "RUNS_UNAVAILABLE", "message": f"workspace {w}: {why}"}
        for w, why in problems.items()
    ]
    if len(problems) == len(names):
        return warnings  # nothing readable: keep the previous resolution
    for stem in candidates:
        resolution = found.get(stem, "none")
        conn.execute(
            "UPDATE links SET resolution=? WHERE target_stem=? "
            "AND resolved_file_id IS NULL "
            "AND resolution IN ('none', 'run', 'doc')",
            (resolution, stem),
        )
    return warnings


def linked_workspaces(context: ProjectContext) -> list[str]:
    names = list(context.entry.workspaces)
    with contextlib.suppress(ResearchError):
        for entry in load_registry().projects.values():
            if entry.vault_id == context.entry.vault_id:
                names += [w for w in entry.workspaces if w not in names]
    return names


def _write_derived(
    conn: sqlite3.Connection,
    context: ProjectContext,
    file_ids: set[int],
    parsed: dict[int, Note],
) -> None:
    profile = context.profile
    todo_rel = None
    if profile.todo_file:
        todo_rel = nfc(
            (PurePosixPath(project_rel(context)) / profile.todo_file).as_posix()
        )
    for file_id in file_ids:
        row = conn.execute(
            "SELECT f.nrel, n.fm_json, n.fm_raw, n.body FROM notes n "
            "JOIN files f ON f.id = n.file_id WHERE n.file_id=?",
            (file_id,),
        ).fetchone()
        if row is None:
            continue
        nrel, fm_json, fm_raw, body = row
        note = parsed.get(file_id)
        if note is None:
            note = Note(
                Path(nrel),
                nrel,
                fm_raw + body,
                body,
                json.loads(fm_json),
                {},
                None,
                None,
                True,
            )
        conn.execute("DELETE FROM decision_refs WHERE src_file_id=?", (file_id,))
        conn.executemany(
            "INSERT INTO decision_refs(src_file_id, number, form, line) "
            "VALUES(?,?,?,?)",
            [
                (file_id, n, form, line)
                for n, form, line in extract_decision_refs(note, fm_raw + body, profile)
            ],
        )
        if todo_rel is not None and nrel == todo_rel:
            conn.execute("DELETE FROM todos WHERE src_file_id=?", (file_id,))
            conn.executemany(
                "INSERT INTO todos(src_file_id, todo_id, synthetic, state, line, "
                "line_sha, text, fields_json) VALUES(?,?,?,?,?,?,?,?)",
                [
                    (file_id, t.todo_id, int(t.synthetic), t.state, t.line, t.line_sha,
                     t.text, json.dumps(t.fields, ensure_ascii=False))
                    for t in parse_todo_lines(fm_raw + body)
                ],
            )  # fmt: skip


# ---- readers -----------------------------------------------------------------------


def open_reader(vault_id: str) -> sqlite3.Connection:
    path = index_path(vault_id)
    if not path.exists():
        raise ResearchError(
            "INDEX_MISSING",
            "the research index has not been built",
            exit_code=6,
            remediation="expnote reindex",
        )
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        version = _meta_get(conn, "index_schema")
    except sqlite3.DatabaseError:
        version = None
    if version != str(INDEX_SCHEMA):
        conn.close()
        raise ResearchError(
            "INDEX_SCHEMA",
            "the research index has an incompatible schema",
            exit_code=6,
            remediation="expnote reindex --full",
        )
    return conn


def read_index_stats(vault_id: str) -> dict:
    """Counts and build time of the index as it is on disk (no refresh, no writes)."""
    path = str(index_path(vault_id))
    try:
        conn = open_reader(vault_id)
    except ResearchError as error:
        return {"built": False, "path": path, "problem": error.code}
    try:

        def count(sql: str) -> int:
            return conn.execute(sql).fetchone()[0]

        return {
            "built": True,
            "path": path,
            "builtAt": _meta_get(conn, "built_at"),
            "files": count("SELECT COUNT(*) FROM files"),
            "notes": count("SELECT COUNT(*) FROM notes"),
            "linksResolved": count(
                "SELECT COUNT(*) FROM links WHERE resolution != 'none'"
            ),
            "linksUnresolved": count(
                "SELECT COUNT(*) FROM links WHERE resolution = 'none'"
            ),
            "conflictFiles": count("SELECT COUNT(*) FROM files WHERE is_conflict=1"),
        }
    finally:
        conn.close()


@dataclasses.dataclass
class IndexReader:
    conn: sqlite3.Connection
    stats: RefreshStats

    def close(self) -> None:
        self.conn.close()


def ensure_index(
    context: ProjectContext, *, refresh: bool = True, full: bool = False
) -> IndexReader:
    """Refresh (unless told not to) and open a read-only connection."""
    if refresh or full:
        stats = refresh_index(context, full=full)
    else:
        stats = RefreshStats(refreshed=False)
    return IndexReader(open_reader(context.resolved.index_id), stats)


def memory_index(context: ProjectContext) -> IndexReader:
    """Build a live index in memory without opening or modifying the on-disk index."""
    vault_id = context.resolved.index_id
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(DDL)
        _meta_set(conn, "index_schema", str(INDEX_SCHEMA))
        _meta_set(conn, "vault_id", vault_id)
        _meta_set(conn, "engine_version", ENGINE_VERSION)
        conn.execute("PRAGMA foreign_keys=ON")
        stats = _refresh(conn, context, True, None)
        conn.commit()
    except BaseException:
        conn.close()
        raise
    return IndexReader(conn, stats)


# ---- snapshot from the index --------------------------------------------------------


def snapshot_from_index(
    context: ProjectContext, conn: sqlite3.Connection, workflow: dict | None = None
) -> VaultSnapshot:
    """Same facts as `scan_vault`, read from the index (conflict files excluded)."""
    resolved, profile = context.resolved, context.profile
    vault_root, project_dir = resolved.vault_root, resolved.project_dir
    prefix = rel_prefix(context)
    images_dir = resolved.images_dir
    try:
        images_rel = resolved.logical_path(images_dir)
    except ValueError:
        images_rel = images_dir.as_posix()

    md_index: dict[str, list[str]] = {}
    attach_index: dict[str, list[str]] = {}
    attachment_paths: dict[str, Path] = {}
    rel_noext: set[str] = set()
    rel_attach: set[str] = set()
    image_names: list[str] = []
    images_prefix = images_rel + "/"
    for rel, nrel, kind, carrier, logical, stem in conn.execute(
        "SELECT f.rel, f.nrel, f.kind, f.carrier, f.logical_rel, n.stem FROM files f "
        "LEFT JOIN notes n ON n.file_id = f.id WHERE f.is_conflict=0 ORDER BY f.id"
    ):
        named = _named(nrel, carrier, logical, stem)
        name = named.rsplit("/", 1)[-1]
        if kind == "md":
            md_index.setdefault(name[:-3].casefold(), []).append(named)
            rel_noext.add(named[:-3].casefold())
        else:
            attach_index.setdefault(name.casefold(), []).append(nrel)
            if resolved.research_dir or context.entry.workflow:
                attachment_paths[nrel] = resolved.physical_path(rel)
            rel_attach.add(nrel.casefold())
        if rel.startswith(images_prefix) and "/" not in rel[len(images_prefix) :]:
            image_names.append(rel[len(images_prefix) :])

    notes: list[Note] = []
    rows = conn.execute(
        "SELECT f.rel, f.carrier, f.doc_id, f.logical_rel, n.stem, n.fm_json, "
        "n.fm_quote, n.fm_error, n.fm_error_kind, "
        "n.has_fm, n.fm_raw, n.body FROM notes n JOIN files f ON f.id = n.file_id "
        "WHERE substr(f.rel, 1, ?) = ?",
        (len(prefix), prefix),
    ).fetchall()
    start = len(prefix)
    rows = [r for r in rows if r["rel"].endswith(".md")]
    rows.sort(key=lambda r: PurePosixPath(r["rel"][start:]).parts)
    for row in rows:
        rel = row["rel"][start:]
        if any(
            p in profile.skip_dirs
            or p == "_expnote"
            or (p.startswith(".") and p != ".research")
            for p in rel.split("/")[:-1]
        ):
            continue
        notes.append(
            Note(
                path=resolved.physical_path(row["rel"]),
                rel=rel,
                text=row["fm_raw"] + row["body"],
                body=row["body"],
                fm=json.loads(row["fm_json"]),
                fm_nodes=nodes_from_quote_map(json.loads(row["fm_quote"])),
                fm_error=row["fm_error"],
                fm_error_kind=row["fm_error_kind"],
                has_fm=bool(row["has_fm"]),
                stem_override=row["stem"] if row["carrier"] == "sqlite" else None,
                carrier=row["carrier"],
                doc_id=row["doc_id"],
                logical_rel=_project_logical(row["logical_rel"], prefix),
            )
        )
    if workflow is not None:
        from expnote.research.workflow import virtual_note

        notes = [virtual_note(context, note, workflow) for note in notes]
    registry = _registry(notes, profile)
    by_rel = {n.rel: n for n in notes}
    table_name = profile.legacy_decision_table
    table_text = None
    if table_name:
        note = by_rel.get(table_name)
        table_text = note.text if note else _read_within(project_dir, table_name)
    deviation_note = by_rel.get(profile.deviation_register)
    deviation_text = (
        deviation_note.text
        if deviation_note
        else _read_within(project_dir, profile.deviation_register)
    )
    if workflow is not None:
        deviation_text = workflow.get(".deviations", {}).get("text") or _read_within(
            resolved.material_dir, profile.deviation_register
        )
    decisions, problems, deviations, separated, last_number = (
        build_decisions_and_deviations(
            profile, context.entry.id, table_text, deviation_text
        )
    )
    return VaultSnapshot(
        profile=profile,
        vault_root=vault_root,
        project_dir=project_dir,
        images_rel=images_rel,
        notes=notes,
        registry=registry,
        md_index=md_index,
        attach_index=attach_index,
        previously_confirmed_results=frozenset(
            ident
            for ident, state in (workflow or {}).items()
            if state.get("previousConfirmed")
        ),
        strict_plans=frozenset(
            ident for ident, state in (workflow or {}).items() if state.get("lifecycle")
        ),
        managed_images_dir=images_dir if resolved.research_dir else None,
        storage="the project's storage" if context.entry.detached else "the vault",
        attachment_paths=attachment_paths,
        rel_noext=rel_noext,
        rel_attach=rel_attach,
        alias_index=_alias_index(notes),
        images=sorted(image_names) if images_dir.is_dir() else None,
        decisions=decisions,
        separated_decisions=separated,
        last_decision_number=last_number,
        decision_problems=problems,
        deviations=deviations,
    )

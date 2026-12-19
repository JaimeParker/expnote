from __future__ import annotations

import contextvars
import fcntl
import json
import os
import sqlite3
import stat
import uuid
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from expnote.path_guard import resolve_within

SCHEMA_VERSION = 8

_STRICT_READ: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "expnote_strict_workspace_read", default=False
)
_FIXED_CLOCK: contextvars.ContextVar = contextvars.ContextVar(
    "expnote_fixed_clock", default=None
)

_BACKUP_TAG = "pre-collection"
_BACKUP_TAG_V8 = "pre-v8"
_LEGACY_SEED_SUMMARY = "Migrated default MOC."
_SEED_SUMMARY = "Migrated default collection."


class DatabaseSchemaError(RuntimeError):
    """The workspace database cannot be opened by this expnote."""


@dataclass(frozen=True)
class ExpnotePaths:
    root: Path
    state_dir: Path
    db_path: Path
    events_path: Path
    config_path: Path


@contextmanager
def fixed_clock(start: datetime):
    """Freeze `now_iso()` and yield a clock that advances by one second a call."""
    current = start.astimezone(UTC).replace(microsecond=0)

    def tick() -> datetime:
        nonlocal current
        at = current
        current = current + timedelta(seconds=1)
        return at

    token = _FIXED_CLOCK.set(tick)
    try:
        yield tick
    finally:
        _FIXED_CLOCK.reset(token)


def now_iso() -> str:
    tick = _FIXED_CLOCK.get()
    if tick is not None:
        return tick().astimezone(UTC).replace(microsecond=0).isoformat()
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def next_updated_at(old: object) -> str:
    """A `docs.updated_at` strictly after `old`.

    `now_iso()` has a one second resolution, so two edits inside one second
    would otherwise share a token and the second writer's stale
    `expected_updated_at` would pass. The stamp moves forward by a second when
    the clock has not."""
    at = now_iso()
    if old and at <= str(old):
        try:
            return (datetime.fromisoformat(str(old)) + timedelta(seconds=1)).isoformat()
        except ValueError:
            return at
    return at


def paths_for(root: Path, state_dir: Path | None = None) -> ExpnotePaths:
    state_dir = state_dir or root / ".expnote"
    return ExpnotePaths(
        root=root,
        state_dir=state_dir,
        db_path=state_dir / "expnote.sqlite",
        events_path=state_dir / "events.jsonl",
        config_path=state_dir / "config.toml",
    )


def connect(root: Path, state_dir: Path | None = None) -> sqlite3.Connection:
    paths = paths_for(root, state_dir)
    conn = sqlite3.connect(paths.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _refuse_newer_schema(conn, paths.db_path)
        migrated = migrate(conn)
    except BaseException:
        conn.close()
        raise
    if migrated is not None:
        append_event(root, "schema.migrate", migrated, state_dir=state_dir)
    return conn


def connect_readonly(root: Path, state_dir: Path | None = None) -> sqlite3.Connection:
    if _STRICT_READ.get():
        return connect_readonly_strict(root, state_dir)
    paths = paths_for(root, state_dir)
    uri = f"{paths.db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        _refuse_newer_schema(conn, paths.db_path)
        legacy = _has_legacy_collection_shape(conn)
        stale = not legacy and _needs_doc_links(conn)
    except BaseException:
        conn.close()
        raise
    if legacy or stale:
        # A read must see the new names (and a v7 database gets its `doc_links`):
        # upgrade (with a backup) first, in one short read-write open.
        conn.close()
        if not _is_writable(paths.db_path):
            if legacy:
                raise DatabaseSchemaError(
                    f"{paths.db_path} uses the pre-collection schema (MOC) and "
                    "is not writable, so it cannot be upgraded here. Make the "
                    "file and its directory writable and run any expnote command "
                    "once (for example `expnote validate`)."
                )
            # A v7 file nobody can write still reads: its links are parsed on
            # the fly until a writable open upgrades it.
        else:
            connect(root, state_dir).close()
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_readonly_strict(
    root: Path, state_dir: Path | None = None
) -> sqlite3.Connection:
    """Read-only (`mode=ro`) and never migrating: a legacy schema is refused.

    Unlike `connect_readonly` this never upgrades (and so never writes to or
    backs up) the database; the caller reports the refusal as a warning.
    """
    paths = paths_for(root, state_dir)
    conn = sqlite3.connect(f"{paths.db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        _refuse_newer_schema(conn, paths.db_path)
        if _has_legacy_collection_shape(conn):
            raise DatabaseSchemaError(
                f"{paths.db_path} uses the pre-collection schema (MOC); run any "
                "expnote command in that workspace once to upgrade it"
            )
    except BaseException:
        conn.close()
        raise
    return conn


def _needs_doc_links(conn: sqlite3.Connection) -> bool:
    """True for a database from before schema 8: it has docs but no `doc_links`."""
    tables = _table_names(conn)
    return "docs" in tables and "doc_links" not in tables


def _is_writable(db_path: Path) -> bool:
    return os.access(db_path, os.W_OK) and os.access(db_path.parent, os.W_OK)


def _refuse_newer_schema(conn: sqlite3.Connection, db_path: Path) -> None:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
    ).fetchone()
    if exists is None:
        return
    row = conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    try:
        version = int(row[0]) if row is not None else 0
    except (TypeError, ValueError):
        return
    if version > SCHEMA_VERSION:
        raise DatabaseSchemaError(
            f"{db_path} has schema version {version}, newer than the "
            f"{SCHEMA_VERSION} this expnote understands. Upgrade expnote."
        )


@contextmanager
def transaction(
    root: Path, state_dir: Path | None = None, *, immediate: bool = False
):
    conn = connect(root, state_dir)
    try:
        if immediate:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def readonly_transaction(root: Path, state_dir: Path | None = None):
    conn = connect_readonly(root, state_dir)
    try:
        yield conn
    finally:
        conn.close()


def init_store(
    root: Path,
    *,
    state_dir: Path | None = None,
    notes_dir: str,
    docs_dir: str | None = None,
    index_path: str,
    project: str | None = None,
    obsidian_enabled: bool = True,
) -> None:
    paths = paths_for(root, state_dir)
    docs_dir = docs_dir or default_docs_dir(notes_dir)
    if obsidian_enabled:
        from expnote.workspace import (
            ProjectionDisabled,
            research_vault_overlapping,
            research_vault_refusal,
        )

        # Checked before the first directory is made: notes, docs and index
        # stay inside their roots without symbolic links or research-vault overlap.
        notes_path = resolve_within(root, notes_dir)
        docs_path = resolve_within(root, docs_dir)
        index_target = resolve_within(paths.state_dir, index_path)
        for target in (root.resolve(), notes_path, docs_path, index_target):
            vault = research_vault_overlapping(target)
            if vault is not None:
                raise ProjectionDisabled(research_vault_refusal(vault))
    else:
        resolve_within(paths.state_dir, index_path)
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    if obsidian_enabled:
        notes_path.mkdir(parents=True, exist_ok=True)
        docs_path.mkdir(parents=True, exist_ok=True)
    if not paths.events_path.exists():
        paths.events_path.write_text("", encoding="utf-8")
    if not paths.config_path.exists():
        project_name = project or root.name
        paths.config_path.write_text(
            "\n".join(
                [
                    f'project = "{_toml_string(project_name)}"',
                    f'state_dir = "{_toml_string(str(paths.state_dir))}"',
                    *(
                        [
                            f'obsidian_root = "{_toml_string(str(root))}"',
                            f'notes_dir = "{_toml_string(notes_dir)}"',
                            f'docs_dir = "{_toml_string(docs_dir)}"',
                        ]
                        if obsidian_enabled
                        else []
                    ),
                    f'index_path = "{_toml_string(index_path)}"',
                    "",
                ]
            ),
            encoding="utf-8",
        )
    with transaction(root, state_dir=paths.state_dir) as conn:
        migrate(conn)


@contextmanager
def _migration_lock(conn: sqlite3.Connection):
    """Serialize concurrent schema upgrades (and their pre-DDL backups) per DB."""
    row = conn.execute("PRAGMA database_list").fetchone()
    file = row[2] if row is not None else ""
    if not file:
        yield
        return
    source = Path(file)
    lock_path = source.with_name(f".{source.name}.migrate.lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DatabaseSchemaError(f"{lock_path} is not a regular file")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def migrate(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Bring the schema up to date. Idempotent.

    Returns the ``schema.migrate`` event payload when the MOC -> collection
    rename (or v7 -> v8 doc_links upgrade) ran in this call, else None.
    """
    needs_lock = _has_legacy_collection_shape(conn) or _needs_doc_links(conn)
    if needs_lock:
        with _migration_lock(conn):
            return _migrate_unlocked(conn)
    return _migrate_unlocked(conn)


def _migrate_unlocked(conn: sqlite3.Connection) -> dict[str, Any] | None:
    conn.execute("PRAGMA foreign_keys = OFF")
    tables_before = _table_names(conn)
    migrated = _rename_moc_to_collection(conn)
    v8_from: int | None = None
    v8_backup: Path | None = None
    if "docs" in tables_before and "doc_links" not in tables_before:
        v8_from = _stored_schema_version(conn)
        if migrated is None:  # the rename step has already taken a backup
            v8_backup = _backup_database(conn, _BACKUP_TAG_V8)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS collections (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        );

        CREATE TABLE IF NOT EXISTS topics (
            id TEXT PRIMARY KEY,
            collection_id TEXT NOT NULL REFERENCES collections(id),
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(collection_id, title)
        );

        CREATE TABLE IF NOT EXISTS topic_schemas (
            id TEXT PRIMARY KEY,
            topic_id TEXT NOT NULL REFERENCES topics(id),
            algorithm TEXT NOT NULL DEFAULT '',
            required_metadata_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(topic_id, algorithm)
        );

        CREATE TABLE IF NOT EXISTS topic_history (
            id TEXT PRIMARY KEY,
            topic_id TEXT NOT NULL REFERENCES topics(id),
            changed_at TEXT NOT NULL,
            fields_json TEXT NOT NULL,
            old_values_json TEXT NOT NULL,
            new_values_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            topic_id TEXT NOT NULL REFERENCES topics(id),
            purpose TEXT NOT NULL DEFAULT '',
            relation TEXT NOT NULL DEFAULT '',
            result TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'running',
            started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            analysis TEXT NOT NULL DEFAULT '',
            analysis_rendered_hash TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS collection_entries (
            id TEXT PRIMARY KEY,
            collection_path TEXT NOT NULL,
            section TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES runs(id),
            position INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(collection_path, section, run_id)
        );

        CREATE TABLE IF NOT EXISTS relations (
            id TEXT PRIMARY KEY,
            src_run_id TEXT NOT NULL REFERENCES runs(id),
            dst_run_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            deleted_at TEXT
        );

        CREATE TABLE IF NOT EXISTS artifacts (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES runs(id),
            kind TEXT NOT NULL,
            uri TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            deleted_at TEXT
        );

        CREATE TABLE IF NOT EXISTS docs (
            id TEXT PRIMARY KEY,
            collection_id TEXT NOT NULL REFERENCES collections(id),
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            body_rendered_hash TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        );

        CREATE TABLE IF NOT EXISTS doc_runs (
            id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL REFERENCES docs(id),
            run_id TEXT NOT NULL REFERENCES runs(id),
            position INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(doc_id, run_id)
        );

        CREATE TABLE IF NOT EXISTS benchmarks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        );

        CREATE TABLE IF NOT EXISTS benchmark_tasks (
            id TEXT PRIMARY KEY,
            benchmark_id TEXT NOT NULL REFERENCES benchmarks(id),
            title TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(benchmark_id, title)
        );

        CREATE TABLE IF NOT EXISTS benchmark_algos (
            id TEXT PRIMARY KEY,
            benchmark_id TEXT NOT NULL REFERENCES benchmarks(id),
            title TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(benchmark_id, title)
        );

        CREATE TABLE IF NOT EXISTS benchmark_cells (
            id TEXT PRIMARY KEY,
            benchmark_id TEXT NOT NULL REFERENCES benchmarks(id),
            task_id TEXT NOT NULL REFERENCES benchmark_tasks(id),
            algo_id TEXT NOT NULL REFERENCES benchmark_algos(id),
            run_id TEXT NOT NULL REFERENCES runs(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(benchmark_id, task_id, algo_id)
        );
        """
    )
    _ensure_default_collection(conn)
    _add_column_if_missing(conn, "topics", "collection_id", "TEXT")
    _assign_legacy_collections(conn)
    _rebuild_topics_if_needed(conn)
    _add_column_if_missing(conn, "docs", "collection_id", "TEXT")
    _assign_legacy_doc_collections(conn)
    _rebuild_docs_if_needed(conn)
    _add_column_if_missing(conn, "runs", "analysis", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(
        conn,
        "runs",
        "analysis_rendered_hash",
        "TEXT NOT NULL DEFAULT ''",
    )
    created_links = _migrate_doc_links(conn)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    _migrate_run_templates(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    if migrated is None and created_links and v8_from is not None:
        # v7 -> v8 of an existing database (a fresh one has no `docs` before
        # this call, so it takes no backup and logs no event).
        migrated = {
            "from": v8_from,
            "to": SCHEMA_VERSION,
            "backup": str(v8_backup) if v8_backup is not None else None,
        }
    return migrated


def _migrate_doc_links(conn: sqlite3.Connection) -> bool:
    """Schema 7 -> 8: add `doc_links` and backfill it from the live docs.

    Purely additive (one table, three indexes, one view) and in one
    transaction together with the version bump: either the whole step is
    there or none of it. Returns True when it ran, False when already done."""
    if "doc_links" in _table_names(conn):
        return False
    from expnote import doc_links

    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        created = "doc_links" not in _table_names(conn)  # re-check under the lock
        if created:
            for statement in doc_links.V8_DDL:
                conn.execute(statement)
            doc_links.rebuild_all(conn)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) "
                "VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return created


def _table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _column_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _can_drop_columns() -> bool:
    return sqlite3.sqlite_version_info >= (3, 35, 0)


def _has_legacy_collection_shape(conn: sqlite3.Connection) -> bool:
    """True when the database still carries the pre-collection (MOC) names:
    the old tables, or a stray ``moc_id`` column an older expnote added."""
    tables = _table_names(conn)
    if "mocs" in tables or "moc_entries" in tables:
        return True
    for table in ("topics", "docs"):
        if table not in tables:
            continue
        columns = _column_names(conn, table)
        if "moc_id" not in columns:
            continue
        # A stray column next to collection_id can only be dropped on 3.35+.
        if "collection_id" not in columns or _can_drop_columns():
            return True
    return False


def _rename_moc_to_collection(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Step 0 of migrate(): MOC -> collection, schema 6 -> 7.

    Every rename is shape-detected, so the step is idempotent and resumable,
    and it runs in one transaction. The file is copied first. Tables and
    columns that an older expnote re-created after an earlier migration
    ("shadow" state) are merged into the new ones and dropped.
    """
    if not _has_legacy_collection_shape(conn):
        return None
    from_version = _stored_schema_version(conn)
    backup = _backup_database(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _has_legacy_collection_shape(conn):  # re-check under the lock
            _rename_tables_and_columns(conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {
        "from": from_version,
        "to": SCHEMA_VERSION,
        "backup": str(backup) if backup is not None else None,
    }


def _stored_schema_version(conn: sqlite3.Connection) -> int:
    if "meta" not in _table_names(conn):
        return 6
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 6


def _backup_database(
    conn: sqlite3.Connection, tag: str = _BACKUP_TAG
) -> Path | None:
    """Copy the database next to itself before the first DDL; None for an
    in-memory or temporary database.

    The copy is written under a temporary name and moved into place with
    `os.replace`, so a backup that exists is a complete one."""
    row = conn.execute("PRAGMA database_list").fetchone()
    file = row[2] if row is not None else ""
    if not file:
        return None
    source = Path(file)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = source.with_name(f"{source.stem}.{tag}-{stamp}{source.suffix}")
    counter = 1
    while target.exists():
        counter += 1
        target = source.with_name(
            f"{source.stem}.{tag}-{stamp}-{counter}{source.suffix}"
        )
    partial = target.with_name(
        f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.partial"
    )
    fd = os.open(
        partial,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    os.close(fd)
    copy = sqlite3.connect(partial)
    try:
        conn.backup(copy)
    except BaseException:
        copy.close()
        partial.unlink(missing_ok=True)
        raise
    copy.close()
    os.replace(partial, target)
    return target


def _rename_tables_and_columns(conn: sqlite3.Connection) -> None:
    tables = _table_names(conn)
    if "mocs" in tables:
        if "collections" in tables:
            conn.execute(
                """
                INSERT INTO collections(
                    id, title, summary, created_at, updated_at, deleted_at
                )
                SELECT id, title, summary, created_at, updated_at, deleted_at
                FROM mocs WHERE true
                ON CONFLICT DO NOTHING
                """
            )
            conn.execute("DROP TABLE mocs")
        else:
            conn.execute("ALTER TABLE mocs RENAME TO collections")
    for table in ("topics", "docs"):
        if table not in tables:
            continue
        columns = _column_names(conn, table)
        if "moc_id" not in columns:
            continue
        if "collection_id" in columns:
            if _can_drop_columns():
                conn.execute(f"ALTER TABLE {table} DROP COLUMN moc_id")
        else:
            conn.execute(f"ALTER TABLE {table} RENAME COLUMN moc_id TO collection_id")
    if "moc_entries" in tables:
        if "collection_entries" in tables:
            conn.execute(
                """
                INSERT INTO collection_entries(
                    id, collection_path, section, run_id, position,
                    created_at, updated_at, deleted_at
                )
                SELECT id, moc_path, section, run_id, position,
                    created_at, updated_at, deleted_at
                FROM moc_entries WHERE true
                ON CONFLICT DO NOTHING
                """
            )
            conn.execute("DROP TABLE moc_entries")
        else:
            conn.execute("ALTER TABLE moc_entries RENAME TO collection_entries")
            conn.execute(
                "ALTER TABLE collection_entries "
                "RENAME COLUMN moc_path TO collection_path"
            )
    if "collections" in _table_names(conn):
        conn.execute(
            "UPDATE collections SET summary = ? WHERE id = 'default' AND summary = ?",
            (_SEED_SUMMARY, _LEGACY_SEED_SUMMARY),
        )


def _migrate_run_templates(conn: sqlite3.Connection) -> None:
    """Additive schema for run templates, rigs and artifact hashes (see
    docs/design/run-templates.md section 2.2). Idempotent."""
    _add_column_if_missing(conn, "topics", "template", "TEXT")
    _add_column_if_missing(conn, "artifacts", "sha256", "TEXT")
    _add_column_if_missing(conn, "artifacts", "size_bytes", "INTEGER")
    _add_column_if_missing(
        conn, "artifacts", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"
    )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS rigs (
            id          TEXT PRIMARY KEY,
            title       TEXT NOT NULL,
            summary     TEXT NOT NULL DEFAULT '',
            created_at  TEXT NOT NULL,
            updated_at  TEXT NOT NULL,
            deleted_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS rig_revisions (
            id           TEXT PRIMARY KEY,
            rig_id       TEXT NOT NULL REFERENCES rigs(id),
            rev          INTEGER NOT NULL,
            content_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            note         TEXT NOT NULL DEFAULT '',
            created_at   TEXT NOT NULL,
            UNIQUE(rig_id, rev)
        );
        """
    )


def _ensure_default_collection(conn: sqlite3.Connection) -> None:
    ts = now_iso()
    conn.execute(
        """
        INSERT INTO collections(id, title, summary, created_at, updated_at)
        VALUES('default', 'Default', ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (_SEED_SUMMARY, ts, ts),
    )


def _assign_legacy_collections(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(topics)")}
    if "collection_id" not in columns:
        return
    ts = now_iso()
    legacy_rows = conn.execute(
        """
        SELECT DISTINCT
            collection_entries.collection_path,
            collection_entries.section,
            runs.topic_id
        FROM collection_entries
        JOIN runs ON runs.id = collection_entries.run_id
        JOIN topics ON topics.id = runs.topic_id
        WHERE collection_entries.deleted_at IS NULL
            AND topics.collection_id IS NULL
        ORDER BY collection_entries.collection_path ASC, collection_entries.section ASC
        """
    ).fetchall()
    seen_topics: set[str] = set()
    for row in legacy_rows:
        topic_id = str(row["topic_id"])
        if topic_id in seen_topics:
            continue
        collection_id = _slug_collection_id(str(row["collection_path"]))
        conn.execute(
            """
            INSERT INTO collections(id, title, summary, created_at, updated_at)
            VALUES(?, ?, '', ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                collection_id,
                _collection_title_from_path(str(row["collection_path"])),
                ts,
                ts,
            ),
        )
        conn.execute(
            "UPDATE topics SET collection_id = ?, title = ? WHERE id = ?",
            (collection_id, str(row["section"]), topic_id),
        )
        seen_topics.add(topic_id)
    conn.execute(
        "UPDATE topics SET collection_id = 'default' WHERE collection_id IS NULL"
    )


def _assign_legacy_doc_collections(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(docs)")}
    if "collection_id" not in columns:
        return
    doc_columns = {row["name"] for row in conn.execute("PRAGMA table_info(docs)")}
    if "topic_id" in doc_columns:
        conn.execute(
            """
            UPDATE docs
            SET collection_id = (
                SELECT topics.collection_id FROM topics WHERE topics.id = docs.topic_id
            )
            WHERE collection_id IS NULL
            """
        )
    conn.execute(
        "UPDATE docs SET collection_id = 'default' WHERE collection_id IS NULL"
    )


def _rebuild_topics_if_needed(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(topics)")}
    if "collection_id" not in columns:
        return
    indexes = conn.execute("PRAGMA index_list(topics)").fetchall()
    has_legacy_unique_title = False
    for index in indexes:
        if not index["unique"]:
            continue
        fields = [
            row["name"]
            for row in conn.execute(f"PRAGMA index_info({index['name']})")
        ]
        if fields == ["title"]:
            has_legacy_unique_title = True
    if not has_legacy_unique_title:
        return
    conn.executescript(
        """
        CREATE TABLE topics_new (
            id TEXT PRIMARY KEY,
            collection_id TEXT NOT NULL REFERENCES collections(id),
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            UNIQUE(collection_id, title)
        );
        INSERT INTO topics_new(
            id, collection_id, title, summary, created_at, updated_at, deleted_at
        )
        SELECT
            id,
            COALESCE(collection_id, 'default'),
            title,
            summary,
            created_at,
            updated_at,
            deleted_at
        FROM topics;
        DROP TABLE topics;
        ALTER TABLE topics_new RENAME TO topics;
        """
    )


def _rebuild_docs_if_needed(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(docs)")}
    if "topic_id" not in columns:
        return
    conn.executescript(
        """
        CREATE TABLE docs_new (
            id TEXT PRIMARY KEY,
            collection_id TEXT NOT NULL REFERENCES collections(id),
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            body_rendered_hash TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        );
        INSERT INTO docs_new(
            id, collection_id, title, body, body_rendered_hash, metadata_json,
            created_at, updated_at, deleted_at
        )
        SELECT
            id,
            COALESCE(collection_id, 'default'),
            title,
            body,
            body_rendered_hash,
            metadata_json,
            created_at,
            updated_at,
            deleted_at
        FROM docs;
        DROP TABLE docs;
        ALTER TABLE docs_new RENAME TO docs;
        """
    )


def _slug_collection_id(path: str) -> str:
    stem = PurePosixPath(path).stem or path
    slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in stem)
    slug = "-".join(part for part in slug.split("-") if part)
    return slug or "default"


def _collection_title_from_path(path: str) -> str:
    return PurePosixPath(path).stem or path or "Default"


def _add_column_if_missing(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    definition: str,
) -> None:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def read_config(root: Path, state_dir: Path | None = None) -> dict[str, str]:
    path = paths_for(root, state_dir).config_path
    if not path.exists():
        raise FileNotFoundError(
            f"{path} does not exist. Run `expnote init` first."
        )
    config: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        config[key.strip()] = value.strip().strip('"')
    if "docs_dir" not in config and "notes_dir" in config:
        config["docs_dir"] = default_docs_dir(config["notes_dir"])
    if "obsidian_root" not in config and "root" in config:
        config["obsidian_root"] = config["root"]
    return config


def append_event(
    root: Path,
    event_type: str,
    payload: dict[str, Any],
    state_dir: Path | None = None,
) -> None:
    paths = paths_for(root, state_dir)
    record = {
        "id": uuid.uuid4().hex,
        "type": event_type,
        "ts": now_iso(),
        "payload": payload,
    }
    with paths.events_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def row_to_dict(
    row: sqlite3.Row,
    *,
    include_internal: bool = False,
) -> dict[str, Any]:
    data = dict(row)
    # Run-template columns are omitted while empty so every pinned output of
    # an untemplated workspace stays byte-identical (contract section 2.2).
    if data.get("template", 0) is None:
        del data["template"]
    is_artifact = "sha256" in data
    if is_artifact:
        for key in ("sha256", "size_bytes"):
            if data[key] is None:
                del data[key]
    if "metadata_json" in data:
        metadata = json.loads(data.pop("metadata_json") or "{}")
        if not (is_artifact and not metadata):
            data["metadata"] = metadata
    if not include_internal:
        data.pop("analysis_rendered_hash", None)
        data.pop("body_rendered_hash", None)
    return data


def default_docs_dir(notes_dir: str) -> str:
    path = PurePosixPath(notes_dir)
    parent = path.parent
    if str(parent) == ".":
        return "analyses"
    return str(parent / "analyses")


def parse_meta(items: Iterable[str]) -> dict[str, str]:
    meta: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"metadata must use key=value syntax: {item!r}")
        meta[key] = value
    return meta


def parse_meta_json(items: Iterable[str]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"metadata must use key=json syntax: {item!r}")
        parsed = json.loads(value)
        if key == "metadata" and isinstance(parsed, dict):
            raise ValueError(
                "metadata={...} creates a nested metadata key. "
                "Use --metadata-json '{...}' to merge an object."
            )
        meta[key] = parsed
    return meta


def _toml_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"

"""The decision store: one SQLite file per project, the truth for decisions.

Research and engineering decisions live in separate tables when enabled, in
`<data home>/research/projects/<project id>/decisions.sqlite`, not in vault notes. The
vault only gets a derived JSONL export (`decision_export.py`). Every rule about what may
change is enforced here, in one place: text columns never change once a row exists
(also by trigger, so a stray UPDATE fails too), status moves only along
proposed -> confirmed|rejected and confirmed -> superseded, and every transition is
checked against the row's `version` (optimistic concurrency).
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from expnote.db import now_iso
from expnote.research.errors import ResearchError
from expnote.research.schemas import DECISION_STATUS
from expnote.research.writeback import project_state_dir

STORE_SCHEMA = 1
SCOPED_SCHEMA = 2
RESEARCH = "research"
ENGINEERING = "engineering"
SCOPES = (RESEARCH, ENGINEERING)
TABLES = {
    RESEARCH: ("decisions", "decision_events"),
    ENGINEERING: ("engineering_decisions", "engineering_decision_events"),
}
STORE_FILE = "decisions.sqlite"
# What a decision is about. Rulings recorded through `expnote discuss` are
# methodology; every other decision (plans, results, engineering) is execution.
EXECUTION = "execution"
METHODOLOGY = "methodology"
DOMAINS = (EXECUTION, METHODOLOGY)
BUSY_TIMEOUT_SECONDS = 15
CONFIRMERS = ("user", "agent-for-user", "agent", "legacy")
SOURCES = ("migrated", "cli", "chat", "gui")
FLOW = {
    "proposed": ("confirmed", "rejected"),
    "confirmed": ("superseded",),
    "rejected": (),
    "superseded": (),
}
ACTIONS = {"confirmed": "approve", "rejected": "reject", "superseded": "supersede"}
JSON_COLUMNS = ("plans", "targets", "supersedes")
TEXT_COLUMNS = ("decided", "reason", "options", "lands")
IMMUTABLE_COLUMNS = (
    "number",
    "id",
    "title",
    "date",
    "layer",
    *TEXT_COLUMNS,
    *JSON_COLUMNS,
    "legacy",
    "status_raw",
    "review",
    "review_by",
    "source",
    "created_at",
)
COLUMNS = (
    "number",
    "id",
    "title",
    "date",
    "status",
    "layer",
    *TEXT_COLUMNS,
    *JSON_COLUMNS,
    "superseded_by",
    "confirmed_by",
    "confirmed_on",
    "authorization",
    "legacy",
    "status_raw",
    "review",
    "review_by",
    "source",
    "created_at",
    "updated_at",
    "version",
    "domain",
)
EVENT_COLUMNS = ("seq", "number", "at", "actor", "action", "before", "after")

_STATUS_LIST = ", ".join(repr(s) for s in DECISION_STATUS)


def _schema(scope: str) -> tuple[str, ...]:
    decisions, events = TABLES[scope]
    return (
        f"""
CREATE TABLE {decisions}(
    number INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ({_STATUS_LIST})),
    layer TEXT NOT NULL,
    decided TEXT NOT NULL,
    reason TEXT NOT NULL,
    options TEXT NOT NULL,
    lands TEXT NOT NULL,
    plans TEXT NOT NULL,
    targets TEXT NOT NULL,
    supersedes TEXT NOT NULL,
    superseded_by INTEGER,
    confirmed_by TEXT,
    confirmed_on TEXT,
    authorization TEXT,
    legacy INTEGER NOT NULL,
    status_raw TEXT NOT NULL,
    review TEXT,
    review_by TEXT,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL,
    domain TEXT NOT NULL DEFAULT 'execution'
        CHECK(domain IN ('execution', 'methodology'))
);
""",
        f"""
CREATE TABLE {events}(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    number INTEGER NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    before TEXT,
    after TEXT
);
""",
        f"""
CREATE INDEX {events}_number ON {events}(number);
""",
        _immutable_trigger(decisions),
        f"""
CREATE TRIGGER {decisions}_status_flow
BEFORE UPDATE OF status ON {decisions}
WHEN NOT (
    OLD.status = NEW.status
    OR (OLD.status = 'proposed' AND NEW.status IN ('confirmed', 'rejected'))
    OR (OLD.status = 'confirmed' AND NEW.status = 'superseded')
)
BEGIN SELECT RAISE(ABORT, 'illegal decision status transition'); END;
""",
    )


# The one change to a decision's text that is allowed in place: an agent
# rewording a methodology ruling it recorded for the user that the user has
# not reviewed yet (in force, `confirmed_by='agent-for-user'`). Only title,
# decided and reason change, the version goes up by one, and the event log
# keeps the previous wording (`DecisionStore.reword`).
REWORDABLE = ("title", "decided", "reason")
REWORD_MARK = "-- reword: agent-for-user methodology rulings"


def _immutable_trigger(decisions: str) -> str:
    fixed = [c for c in IMMUTABLE_COLUMNS if c not in REWORDABLE]
    same = "\n    AND ".join(f"NEW.{c} IS OLD.{c}" for c in fixed)
    return f"""
CREATE TRIGGER {decisions}_text_immutable
BEFORE UPDATE OF {", ".join(IMMUTABLE_COLUMNS)} ON {decisions}
WHEN NOT (
    {REWORD_MARK}
    OLD.domain = 'methodology' AND OLD.status = 'confirmed'
    AND NEW.status = 'confirmed'
    AND OLD.confirmed_by = 'agent-for-user' AND NEW.confirmed_by = 'agent-for-user'
    AND NEW.version = OLD.version + 1
    AND {same}
)
BEGIN SELECT RAISE(ABORT, 'decision text is immutable; supersede it instead'); END;
"""


def _ensure_reword_trigger(store: DecisionStore) -> None:
    """Replace an older text trigger (no reword exception) on each table.

    Schema only, idempotent: no row changes, so no backup is written.
    """
    conn = store.conn
    if not _has_domain(conn):
        return
    stale = []
    for scope in store._scopes(None):
        decisions = TABLES[scope][0]
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
            (f"{decisions}_text_immutable",),
        ).fetchone()
        if row is None or REWORD_MARK not in (row[0] or ""):
            stale.append(decisions)
    if not stale:
        return
    with store.transaction():
        for decisions in stale:
            conn.execute(f"DROP TRIGGER IF EXISTS {decisions}_text_immutable")
            conn.execute(_immutable_trigger(decisions))


_INIT = ("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);", *_schema(RESEARCH))
SCHEMA_SQL = "\n".join(_INIT)


def _title_from(text: str) -> str:
    first = " ".join(str(text).strip().splitlines()[0].split()) if text.strip() else ""
    return first if len(first) <= 80 else first[:79] + "\u2026"


def store_path(project_id: str) -> Path:
    return project_state_dir(project_id) / STORE_FILE


def decision_id(prefix: str, number: int) -> str:
    return f"{prefix}-{number:04d}"


def store_exists(project_id: str) -> bool:
    return store_path(project_id).is_file()


def _row_dict(row: sqlite3.Row) -> dict:
    out = {key: row[key] for key in row.keys()}  # noqa: SIM118 - sqlite3.Row
    for key in JSON_COLUMNS:
        out[key] = json.loads(out[key])
    out["legacy"] = bool(out["legacy"])
    return out


def _event_dict(row: sqlite3.Row) -> dict:
    out = {key: row[key] for key in row.keys()}  # noqa: SIM118 - sqlite3.Row
    for key in ("before", "after"):
        out[key] = json.loads(out[key]) if out[key] is not None else None
    return out


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def legacy_ruling_targets(targets) -> bool:
    """The rule used before decisions had a domain: it targets a topic or the project.

    Only the domain backfill reads it (`backfill_domain`).
    """
    return any(
        str(t).strip("[]").startswith(("topic:", "round:"))
        or str(t).strip("[]") == "project"
        for t in targets
    )


def referenced_rulings(state_dir: Path) -> set[tuple[str, int]]:
    """(scope, number) of every decision the discussion store records as a ruling.

    Read-only; an absent or unreadable discussion store references nothing.
    """
    path = state_dir / "annotations.sqlite"
    if not path.is_file():
        return set()
    try:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ruling_meta'"
            ).fetchone():
                return set()
            return {
                (str(scope), int(number))
                for scope, number in conn.execute(
                    "SELECT decision_scope, decision_number FROM ruling_meta"
                )
            }
        finally:
            conn.close()
    except sqlite3.Error:
        return set()


def backfill_domain(row: dict, scope: str, referenced: set[tuple[str, int]]) -> str:
    """The domain of a decision stored before decisions had one.

    Methodology when the discussion store references it as a ruling; else, for
    a research decision, when it targets a topic, a round or the project (the
    earlier rule); else execution.
    """
    if (scope, int(row["number"])) in referenced:
        return METHODOLOGY
    if scope == RESEARCH and legacy_ruling_targets(row.get("targets") or []):
        return METHODOLOGY
    return EXECUTION


def _has_domain(conn: sqlite3.Connection) -> bool:
    return any(
        r[1] == "domain" for r in conn.execute("PRAGMA table_info(decisions)")
    )


def _free_backup(path: Path, schema: str) -> Path:
    candidate = Path(f"{path}.v{schema}.bak")
    n = 1
    while candidate.exists():
        candidate = Path(f"{path}.v{schema}.bak.{n}")
        n += 1
    return candidate


def _migrate_domain(store: DecisionStore) -> Path | None:
    """Add the `domain` column to every decision table and backfill it.

    Additive and idempotent: a store that has the column is left alone. The
    store is copied to `decisions.sqlite.v<schema>.bak` first.
    """
    conn = store.conn
    if _has_domain(conn):
        return None
    schema = store.meta_get("schema") or str(STORE_SCHEMA)
    backup_path = _free_backup(store.path, schema)
    backup = sqlite3.connect(backup_path)
    try:
        conn.backup(backup)
        backup.execute("PRAGMA journal_mode=DELETE")
    finally:
        backup.close()
    referenced = referenced_rulings(store.path.parent)
    with store.transaction():
        if _has_domain(conn):
            return None
        for scope in store._scopes(None):
            table = TABLES[scope][0]
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN domain TEXT NOT NULL "
                "DEFAULT 'execution' CHECK(domain IN ('execution', 'methodology'))"
            )
            for row in conn.execute(f"SELECT number, targets FROM {table}").fetchall():
                record = {"number": row[0], "targets": json.loads(row[1])}
                if backfill_domain(record, scope, referenced) == METHODOLOGY:
                    conn.execute(
                        f"UPDATE {table} SET domain=? WHERE number=?",
                        (METHODOLOGY, row[0]),
                    )
        store.meta_set("domain_backup", str(backup_path))
    try:
        from expnote.research.annotation_store import MIGRATION_NOTICES

        MIGRATION_NOTICES.append(
            {
                "code": "STORE_MIGRATED",
                "message": (
                    "decision store: every decision now has a domain "
                    f"(execution or methodology); backup written to {backup_path}"
                ),
            }
        )
    except ImportError:  # pragma: no cover - the module is part of the package
        pass
    return backup_path


def ensure_domain(project_id: str) -> None:
    """Run the domain migration on an existing store that has not had it."""
    path = store_path(project_id)
    if not path.is_file():
        return
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        done = not _has_schema(conn) or _has_domain(conn)
    finally:
        conn.close()
    if not done:
        DecisionStore.open(project_id).close()


def _maybe_recover_two_store(state_dir: Path) -> None:
    if (state_dir / ".two_store_pending.json").is_file():
        from expnote.research.annotation_store import recover_two_store

        recover_two_store(state_dir)


@contextlib.contextmanager
def read_store(project_id: str) -> Iterator[DecisionStore | None]:
    """Read a consistent store snapshot without creating a missing database."""
    path = store_path(project_id)
    _maybe_recover_two_store(path.parent)
    if not path.is_file():
        yield None
        return
    try:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        with DecisionStore(conn, path) as store:
            conn.execute("BEGIN")
            if not _has_domain(conn):
                # Not migrated yet (it is on the first write open): derive the
                # domain the migration would store, without writing.
                store.derived_domains = referenced_rulings(path.parent)
            yield store
    except sqlite3.Error as error:
        raise _unreadable(path, error) from None


def read_rows(project_id: str) -> tuple[list[dict], list[dict]] | None:
    """Rows and events from both tables for migration and low-level consumers."""
    with read_store(project_id) as store:
        return (store.rows(), store.events()) if store else None


def validate_scope(scope: str | None, separated: bool) -> str:
    scope = RESEARCH if scope is None else scope
    if scope not in SCOPES:
        raise ResearchError(
            "USAGE_DECISION_SCOPE", "choose research or engineering", exit_code=2
        )
    if scope == ENGINEERING and not separated:
        raise ResearchError(
            "DECISION_SCOPES_REQUIRED",
            "this project still uses the combined decision store",
            exit_code=2,
            remediation="expnote decision migrate-scopes --from-file <manifest>",
        )
    return scope


def _unreadable(path: Path, error: Exception) -> ResearchError:
    return ResearchError(
        "ENV_DECISION_STORE",
        f"cannot read the decision store {path}: {error}",
        exit_code=6,
        remediation="expnote decision restore --from <ops/decisions.jsonl> --apply",
    )


def _conflict(number: int, expected: int, current: int) -> ResearchError:
    return ResearchError(
        "CONFLICT",
        f"decision #{number} changed since it was read "
        f"(expected version {expected}, now {current})",
        exit_code=5,
        remediation="reload the decision and decide again",
        details={"expectedVersion": expected, "currentVersion": current},
    )


def _not_found(number: int) -> ResearchError:
    return ResearchError(
        "NOT_FOUND",
        f"no decision #{number}",
        exit_code=3,
        remediation="expnote decision list",
    )


def _gate(message: str, code: str = "DEC.TRANSITION") -> ResearchError:
    return ResearchError(
        "GATE_FAILED",
        message,
        exit_code=1,
        details={"gates": [{"code": code, "ok": False, "message": message}]},
    )


def _refuse_frozen(store: DecisionStore, decisions: str, rows=()) -> None:
    """Refuse a whole-table reload that would touch the adopted project's
    methodology rulings (10.3 step 5).

    Adopt freezes those rows with triggers; this refuses before anything is
    deleted instead of failing halfway. It looks at both the rows already
    stored and the rows the reload would write (their domains normalized the
    way the migration stores them), so a reload that would bring a
    methodology row in from an export is refused too.
    """
    frozen = store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='trigger' "
        "AND name='methodology_rows_frozen_u' AND tbl_name=?",
        (decisions,),
    ).fetchone()
    if frozen is None:
        return
    held = store.conn.execute(
        f"SELECT count(*) FROM {decisions} WHERE domain='methodology'"
    ).fetchone()[0]
    incoming = sum(1 for row in rows if row.get("domain") == METHODOLOGY)
    if not held and not incoming:
        return
    raise ResearchError(
        "ARCHIVED",
        f"{held} methodology ruling(s) of this project are archived, and the "
        f"reload carries {incoming}: they are read-only, so the table is not "
        "reloaded",
        exit_code=5,
        remediation="reload only decisions this project still keeps, or restore "
        "the store from the backup make adopt wrote",
        details={"methodologyRows": held, "incomingMethodologyRows": incoming},
    )


class DecisionStore:
    """Read/write handle; opening for write creates the file and the schema."""

    def __init__(self, conn: sqlite3.Connection, path: Path):
        self.conn = conn
        self.path = path
        # Set on a read of a store that has no domain column yet.
        self.derived_domains: set[tuple[str, int]] | None = None

    @classmethod
    def open(cls, project_id: str, *, separated: bool = False) -> DecisionStore:
        path = store_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        _maybe_recover_two_store(path.parent)
        conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
        conn.row_factory = sqlite3.Row
        store = cls(conn, path)
        try:
            if not _has_schema(conn):
                with store.transaction():
                    if not _has_schema(conn):
                        store._initialize(project_id, separated)
            _migrate_domain(store)
            _ensure_reword_trigger(store)
        except BaseException:
            store.close()
            raise
        return store

    @classmethod
    def open_for_preview(
        cls, project_id: str, *, separated: bool = False
    ) -> DecisionStore:
        """The store as it is, or an empty in-memory one before the first write."""
        if store_exists(project_id):
            return cls.open(project_id)
        conn = sqlite3.connect(":memory:", isolation_level=None)
        conn.row_factory = sqlite3.Row
        store = cls(conn, Path(":memory:"))
        store._initialize(project_id, separated)
        return store

    def _initialize(self, project_id: str, separated: bool) -> None:
        for statement in _INIT:
            self.conn.execute(statement)
        self.meta_set("schema", str(STORE_SCHEMA))
        self.meta_set("project", project_id)
        if separated:
            self.split(set(), {})

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> DecisionStore:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """One writer at a time; everything inside commits or rolls back together."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    @contextlib.contextmanager
    def dry_run(self) -> Iterator[None]:
        """A transaction that is always rolled back (for previews)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        finally:
            self.conn.execute("ROLLBACK")

    # ---- meta ----
    def meta_get(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def meta_set(self, key: str, value: str | None) -> None:
        if value is None:
            self.conn.execute("DELETE FROM meta WHERE key=?", (key,))
        else:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    # ---- reads ----
    @property
    def separated(self) -> bool:
        return self.meta_get("schema") == str(SCOPED_SCHEMA)

    def _scopes(self, scope: str | None) -> tuple[str, ...]:
        if scope is not None:
            return (validate_scope(scope, self.separated),)
        return SCOPES if self.separated else (RESEARCH,)

    def count(self, scope: str | None = None) -> int:
        return sum(
            self.conn.execute(f"SELECT COUNT(*) FROM {TABLES[key][0]}").fetchone()[0]
            for key in self._scopes(scope)
        )

    def get(self, number: int) -> dict | None:
        for scope in self._scopes(None):
            decisions, _ = TABLES[scope]
            row = self.conn.execute(
                f"SELECT * FROM {decisions} WHERE number=?", (number,)
            ).fetchone()
            if row is not None:
                out = self._domain(_row_dict(row), scope)
                return out | ({"scope": scope} if self.separated else {})
        return None

    def _domain(self, row: dict, scope: str) -> dict:
        if "domain" not in row:
            row["domain"] = backfill_domain(row, scope, self.derived_domains or set())
        return row

    def rows(self, scope: str | None = None) -> list[dict]:
        separated = self.separated
        rows = [
            self._domain(_row_dict(row), key) | ({"scope": key} if separated else {})
            for key in self._scopes(scope)
            for row in self.conn.execute(f"SELECT * FROM {TABLES[key][0]}")
        ]
        return sorted(rows, key=lambda row: row["number"])

    def events(
        self, number: int | None = None, *, scope: str | None = None
    ) -> list[dict]:
        clause = "" if number is None else " WHERE number=?"
        params = () if number is None else (number,)
        rows = [
            _event_dict(row)
            for key in self._scopes(scope)
            for row in self.conn.execute(
                f"SELECT * FROM {TABLES[key][1]}{clause}", params
            )
        ]
        return sorted(rows, key=lambda row: row["seq"])

    def events_by_action(self, action: str) -> list[dict]:
        """Events of one kind across the scopes, with their scope, by seq."""
        rows = [
            _event_dict(row) | {"scope": key}
            for key in self._scopes(None)
            for row in self.conn.execute(
                f"SELECT * FROM {TABLES[key][1]} WHERE action=?", (action,)
            )
        ]
        return sorted(rows, key=lambda row: row["seq"])

    def max_number(self) -> int:
        return max(
            int(self.meta_get("last_decision_number") or 0),
            *(
                self.conn.execute(
                    f"SELECT COALESCE(MAX(number), 0) FROM {TABLES[key][0]}"
                ).fetchone()[0]
                for key in self._scopes(None)
            ),
        )

    def archives(self, scope: str) -> dict[int, str]:
        if not self.separated:
            return {}
        decisions, _ = TABLES[scope]
        return dict(
            self.conn.execute(
                f"SELECT number, markdown FROM decision_sources "
                f"JOIN {decisions} USING(number)"
            )
        )

    def archive(self, number: int) -> str | None:
        if not self.separated:
            return None
        row = self.conn.execute(
            "SELECT markdown FROM decision_sources WHERE number=?", (number,)
        ).fetchone()
        return row[0] if row else None

    def split(self, engineering: set[int], sources: dict[int, str]) -> None:
        """Partition the original rows and events in the caller's transaction."""
        for statement in _schema(ENGINEERING):
            self.conn.execute(statement)
        self.conn.execute(
            "CREATE TABLE decision_sources("
            "number INTEGER PRIMARY KEY, markdown TEXT NOT NULL)"
        )
        for number in sorted(engineering):
            self.conn.execute(
                "INSERT INTO engineering_decisions "
                "SELECT * FROM decisions WHERE number=?",
                (number,),
            )
            self.conn.execute(
                "INSERT INTO engineering_decision_events "
                "SELECT * FROM decision_events WHERE number=?",
                (number,),
            )
            self.conn.execute("DELETE FROM decision_events WHERE number=?", (number,))
            self.conn.execute("DELETE FROM decisions WHERE number=?", (number,))
        self.conn.executemany(
            "INSERT INTO decision_sources VALUES (?, ?)", sorted(sources.items())
        )
        self.meta_set("schema", str(SCOPED_SCHEMA))
        self.meta_set("last_decision_number", str(self.max_number()))

    # ---- writes (call inside `transaction()`) ----
    def _add_event(
        self,
        number: int,
        at: str,
        actor: str,
        action: str,
        before,
        after,
        *,
        scope: str,
    ) -> None:
        _, events = TABLES[scope]
        self.conn.execute(
            f"INSERT INTO {events}(number, at, actor, action, before, after) "
            "VALUES(?,?,?,?,?,?)",
            (
                number,
                at,
                actor,
                action,
                _dump(before) if before is not None else None,
                _dump(after) if after is not None else None,
            ),
        )

    def insert(self, record, *, actor, at=None, action=None):
        """Insert a successor and supersede predecessors as one atomic operation."""
        self.conn.execute("SAVEPOINT decision_insert")
        try:
            row = self._insert(record, actor=actor, at=at, action=action)
        except BaseException:
            self.conn.execute("ROLLBACK TO decision_insert")
            self.conn.execute("RELEASE decision_insert")
            raise
        self.conn.execute("RELEASE decision_insert")
        return row

    def _insert(
        self,
        record: dict,
        *,
        actor: str,
        at: str | None = None,
        action: str | None = None,
    ) -> dict:
        """Add a decision as proposed, or as confirmed when recorded from chat.

        `record` carries the immutable columns plus, for a confirmed record,
        `confirmed_by`/`confirmed_on`/`authorization`. The number must be free.
        """
        at = at or now_iso()
        status = record.get("status", "proposed")
        if status not in ("proposed", "confirmed"):
            raise _gate(f"a new decision starts proposed or confirmed, not {status!r}")
        if status == "confirmed" and record.get("confirmed_by") not in CONFIRMERS:
            raise _gate("a confirmed record needs confirmed_by", "DEC.AGENT_NO_AUTH")
        if (
            status == "confirmed"
            and record.get("confirmed_by") == "agent-for-user"
            and not str(record.get("authorization") or "").strip()
        ):
            raise _gate(
                "an agent-recorded confirmation needs the user's words",
                "DEC.AGENT_NO_AUTH",
            )
        number = record["number"]
        if self.get(number) is not None or (
            self.separated and number <= self.max_number()
        ):
            raise ResearchError(
                "CONFLICT",
                f"decision #{number} already exists",
                exit_code=5,
                remediation="run the command again to take the next number",
            )
        fresh = {
            k: v
            for k, v in record.items()
            if k not in ("created_at", "updated_at", "version")
        }
        row = self._complete(fresh, status, at)
        scope = validate_scope(record.get("scope"), self.separated)
        self._write_row(row, scope)
        if self.separated:
            row["scope"] = scope
            self.meta_set("last_decision_number", str(self.max_number()))
        self._add_event(
            number,
            at,
            actor,
            "record" if status == "confirmed" else "propose",
            None,
            {"status": status, "version": row["version"]},
            scope=scope,
        )
        if status == "confirmed":
            for predecessor in record.get("supersedes", []):
                old = self.get(predecessor)
                if old and old["status"] == "confirmed":
                    self.transition(
                        predecessor,
                        "superseded",
                        expected_version=old["version"],
                        actor=actor,
                        at=at,
                        superseded_by=number,
                    )
        return row

    def insert_imported(
        self, record: dict, *, actor: str, at: str | None = None
    ) -> dict:
        """A row from the legacy table in any status (migration only)."""
        at = at or now_iso()
        row = self._complete(record, record["status"], at)
        scope = validate_scope(record.get("scope"), self.separated)
        if self.separated and self.get(row["number"]) is not None:
            raise ResearchError(
                "CONFLICT", f"decision #{row['number']} exists", exit_code=5
            )
        self._write_row(row, scope)
        if self.separated:
            row["scope"] = scope
            self.meta_set("last_decision_number", str(self.max_number()))
        self._add_event(
            row["number"],
            at,
            actor,
            "import",
            None,
            {"status": row["status"], "version": row["version"]},
            scope=scope,
        )
        return row

    @staticmethod
    def _complete(record: dict, status: str, at: str) -> dict:
        row = {
            "superseded_by": None,
            "confirmed_by": None,
            "confirmed_on": None,
            "authorization": None,
            "options": "",
            "lands": "",
            "review": None,
            "review_by": None,
            "status_raw": status,
            "legacy": False,
            "created_at": at,
            "updated_at": at,
            "version": 1,
            "domain": EXECUTION,
            **record,
            "status": status,
        }
        missing = [c for c in COLUMNS if c not in row]
        if missing:
            raise ValueError(f"decision record lacks {missing}")
        return row

    def _write_row(self, row: dict, scope: str) -> None:
        decisions, _ = TABLES[scope]
        values = [
            _dump(row[c])
            if c in JSON_COLUMNS
            else int(row[c])
            if c == "legacy"
            else row[c]
            for c in COLUMNS
        ]
        marks = ",".join("?" * len(COLUMNS))
        self.conn.execute(
            f"INSERT INTO {decisions}({','.join(COLUMNS)}) VALUES({marks})", values
        )

    def transition(
        self,
        number: int,
        to: str,
        *,
        expected_version: int,
        actor: str,
        at: str | None = None,
        confirmed_by: str | None = None,
        confirmed_on: str | None = None,
        authorization: str | None = None,
        superseded_by: int | None = None,
    ) -> dict:
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        if row["version"] != expected_version:
            raise _conflict(number, expected_version, row["version"])
        if to not in FLOW[row["status"]]:
            raise _gate(
                f"decision #{number} is {row['status']!r}; it cannot become {to}"
            )
        changes: dict = {"status": to}
        if to in ("confirmed", "rejected"):
            if confirmed_by not in ("user", "agent-for-user"):
                raise _gate(
                    "confirming or rejecting needs confirmed_by", "DEC.AGENT_NO_AUTH"
                )
            if confirmed_by == "agent-for-user" and not (authorization or "").strip():
                raise _gate(
                    "an agent-recorded decision needs the user's words",
                    "DEC.AGENT_NO_AUTH",
                )
            changes |= {
                "confirmed_by": confirmed_by,
                "confirmed_on": confirmed_on or at[:10],
                "authorization": (authorization or "").strip() or None,
            }
        else:
            if superseded_by is None or superseded_by == number:
                raise _gate(
                    f"superseding #{number} needs a successor decision",
                    "DEC.SUPERSEDED_NO_SUCCESSOR",
                )
            changes["superseded_by"] = superseded_by
        changes |= {"updated_at": at, "version": row["version"] + 1}
        scope = row.get("scope", RESEARCH)
        decisions, _ = TABLES[scope]
        assignments = ", ".join(f"{key}=?" for key in changes)
        self.conn.execute(
            f"UPDATE {decisions} SET {assignments} WHERE number=? AND version=?",
            (*changes.values(), number, expected_version),
        )
        self._add_event(
            number,
            at,
            actor,
            ACTIONS[to],
            {"status": row["status"], "version": row["version"]},
            {k: v for k, v in changes.items() if k != "updated_at"},
            scope=scope,
        )
        if to == "confirmed":
            for predecessor in row.get("supersedes", []):
                old = self.get(predecessor)
                if old and old["status"] == "confirmed":
                    self.transition(
                        predecessor,
                        "superseded",
                        expected_version=old["version"],
                        actor=actor,
                        at=at,
                        superseded_by=number,
                    )
        return self.get(number) or {}

    def correct_agent_ruling(
        self,
        number: int,
        *,
        replacement: str,
        prefix: str,
        actor: str,
        at: str | None = None,
        title: str | None = None,
    ) -> dict:
        """Supersede an agent-recorded Decision with the user's corrected wording.

        The title follows the corrected text unless one is given.
        """
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        if row.get("confirmed_by") != "agent-for-user" or row["status"] != "confirmed":
            raise ResearchError(
                "CONFLICT",
                f"decision #{number} is not an active agent-recorded ruling "
                f"(status={row['status']}, confirmed_by={row.get('confirmed_by')})",
                exit_code=5,
            )
        scope = row.get("scope", RESEARCH)
        new_number = self.max_number() + 1
        new_prefix = "ED" if scope == ENGINEERING else prefix
        return self.insert(
            dict(
                number=new_number,
                id=decision_id(new_prefix, new_number),
                title=title or _title_from(replacement),
                date=at[:10],
                layer=row["layer"],
                decided=replacement,
                reason=f"User correction of agent-recorded {row['id']}",
                plans=list(row.get("plans", [])),
                targets=list(row.get("targets", [])),
                supersedes=[number],
                source="gui",
                scope=scope,
                domain=row.get("domain", EXECUTION),
                status="confirmed",
                confirmed_by="user",
                confirmed_on=at[:10],
            ),
            actor=actor,
            at=at,
        )

    def reword(
        self,
        number: int,
        *,
        title: str | None,
        decided: str | None,
        reason: str | None,
        why: str,
        actor: str,
        at: str | None = None,
    ) -> dict:
        """Reword an unreviewed agent-recorded ruling in place (same number).

        The version goes up by one; the event keeps the previous title,
        decided and reason, and `why`.
        """
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        changes = {
            k: v
            for k, v in (("title", title), ("decided", decided), ("reason", reason))
            if v is not None and v != row[k]
        }
        if not changes:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                f"decision #{number}: the new wording is the same as the current one",
                exit_code=2,
                remediation="give a different --title, --decided or --reason",
            )
        scope = row.get("scope", RESEARCH)
        decisions, _ = TABLES[scope]
        changes |= {"updated_at": at, "version": row["version"] + 1}
        assignments = ", ".join(f"{key}=?" for key in changes)
        self.conn.execute(
            f"UPDATE {decisions} SET {assignments} WHERE number=? AND version=?",
            (*changes.values(), number, row["version"]),
        )
        self._add_event(
            number,
            at,
            actor,
            "reword",
            {k: row[k] for k in (*REWORDABLE, "version")},
            {
                **{k: v for k, v in changes.items() if k in REWORDABLE},
                "version": row["version"] + 1,
                "why": why,
            },
            scope=scope,
        )
        return self.get(number) or {}

    def mark_user_reviewed(
        self, number: int, *, actor: str, at: str | None = None
    ) -> dict:
        """The user reviewed an agent-recorded ruling: confirmed_by becomes user.

        The relayed quote stays in `authorization`; the event keeps the change.
        """
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        if row["status"] != "confirmed" or row.get("confirmed_by") != "agent-for-user":
            raise ResearchError(
                "CONFLICT",
                f"decision #{number} is not an unreviewed agent-recorded ruling "
                f"(status={row['status']}, confirmed_by={row.get('confirmed_by')})",
                exit_code=5,
            )
        scope = row.get("scope", RESEARCH)
        decisions, _ = TABLES[scope]
        self.conn.execute(
            f"UPDATE {decisions} SET confirmed_by='user', updated_at=?, "
            "version=version+1 WHERE number=? AND version=?",
            (at, number, row["version"]),
        )
        self._add_event(
            number,
            at,
            actor,
            "review",
            {"confirmed_by": "agent-for-user", "version": row["version"]},
            {"confirmed_by": "user", "version": row["version"] + 1},
            scope=scope,
        )
        return self.get(number) or {}

    def reinstate(
        self,
        number: int,
        *,
        prefix: str,
        actor: str,
        reason: str,
        at: str | None = None,
    ) -> dict:
        """Put a superseded ruling back in force as a user-confirmed copy."""
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        scope = row.get("scope", RESEARCH)
        new_number = self.max_number() + 1
        new_prefix = "ED" if scope == ENGINEERING else prefix
        return self.insert(
            dict(
                number=new_number,
                id=decision_id(new_prefix, new_number),
                title=row["title"],
                date=at[:10],
                layer=row["layer"],
                decided=row["decided"],
                reason=reason,
                plans=list(row.get("plans", [])),
                targets=list(row.get("targets", [])),
                supersedes=[],
                source="gui",
                scope=scope,
                domain=row.get("domain", EXECUTION),
                status="confirmed",
                confirmed_by="user",
                confirmed_on=at[:10],
            ),
            actor=actor,
            at=at,
        )

    def withdraw_ruling(
        self,
        number: int,
        *,
        prefix: str,
        actor: str,
        reason: str = "",
        at: str | None = None,
    ) -> dict:
        """The user rejects a ruling: a user-confirmed withdrawal supersedes it."""
        at = at or now_iso()
        row = self.get(number)
        if row is None:
            raise _not_found(number)
        if row["status"] != "confirmed":
            raise ResearchError(
                "CONFLICT",
                f"decision #{number} is {row['status']}; only a ruling in force "
                "can be withdrawn",
                exit_code=5,
            )
        scope = row.get("scope", RESEARCH)
        new_number = self.max_number() + 1
        new_prefix = "ED" if scope == ENGINEERING else prefix
        return self.insert(
            dict(
                number=new_number,
                id=decision_id(new_prefix, new_number),
                title=f"Withdrawn: {row['title']}",
                date=at[:10],
                layer=row["layer"],
                decided=f"{row['id']} is withdrawn by the user and no longer in force.",
                reason=reason.strip() or f"User rejected {row['id']}",
                plans=list(row.get("plans", [])),
                targets=list(row.get("targets", [])),
                supersedes=[number],
                source="gui",
                scope=scope,
                domain=row.get("domain", EXECUTION),
                status="confirmed",
                confirmed_by="user",
                confirmed_on=at[:10],
            ),
            actor=actor,
            at=at,
        )

    def _with_domains(self, table_scope: str, rows: list[dict]) -> list[dict]:
        """Each row with a domain: an export written before decisions had one
        is given the domain the migration would store."""
        found, referenced = [], None
        for row in rows:
            if row.get("domain") is None:
                if referenced is None:
                    referenced = referenced_rulings(self.path.parent)
                row = dict(
                    row, domain=backfill_domain(row, table_scope, referenced)
                )
            found.append(row)
        return found

    def replace_all(
        self,
        rows: list[dict],
        events: list[dict],
        *,
        scope: str | None = None,
        sources: dict[int, str] | None = None,
    ) -> None:
        """Reload one table while retaining the other and the shared ID sequence."""
        table_scope = validate_scope(scope, self.separated)
        decisions, history = TABLES[table_scope]
        rows = self._with_domains(table_scope, rows)
        _refuse_frozen(self, decisions, rows)
        if self.separated:
            self.conn.execute(
                f"DELETE FROM decision_sources WHERE number IN "
                f"(SELECT number FROM {decisions})"
            )
        self.conn.execute(f"DELETE FROM {history}")
        self.conn.execute(f"DELETE FROM {decisions}")
        for row in rows:
            self._write_row(row, table_scope)
        for event in events:
            self.conn.execute(
                f"INSERT INTO {history}(seq, number, at, actor, action, before, after) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    event["seq"],
                    event["number"],
                    event["at"],
                    event["actor"],
                    event["action"],
                    _dump(event["before"]) if event["before"] is not None else None,
                    _dump(event["after"]) if event["after"] is not None else None,
                ),
            )
        if self.separated:
            self.conn.executemany(
                "INSERT INTO decision_sources VALUES (?, ?)",
                sorted((sources or {}).items()),
            )
            self.meta_set("last_decision_number", str(self.max_number()))


def _has_schema(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decisions'"
        ).fetchone()
        is not None
    )

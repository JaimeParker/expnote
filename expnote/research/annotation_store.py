"""Per-project discussion truth, immutable versions and published feedback.

Methods participate in the caller's transaction; use transaction() to commit a
logical operation together with its events. Read services can use read_store().
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
import sqlite3
import threading
from pathlib import Path

from expnote.db import now_iso
from expnote.research.errors import ResearchError
from expnote.research.writeback import project_state_dir

BUSY_TIMEOUT_SECONDS = 15
STORE_FILE = "annotations.sqlite"
SCHEMA_V1_SQL = r"""
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);


CREATE TABLE discussion_rounds (
    round_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    folder_rel TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'settled', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE discussion_docs (
    doc_id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL REFERENCES discussion_rounds(round_id),
    doc_kind TEXT NOT NULL CHECK(doc_kind IN ('summary', 'report', 'note')),
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    file_key TEXT NOT NULL UNIQUE,
    report_seq INTEGER,
    current_version_seq INTEGER NOT NULL,
    current_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);


CREATE UNIQUE INDEX idx_one_summary_per_round
    ON discussion_docs(round_id)
    WHERE doc_kind = 'summary';

CREATE UNIQUE INDEX idx_unique_report_seq
    ON discussion_docs(round_id, report_seq)
    WHERE doc_kind = 'report' AND report_seq IS NOT NULL;

CREATE TABLE doc_versions (
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    parent_sha256 TEXT,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent', 'system')),
    author_model TEXT,
    dispatcher TEXT,
    author_role TEXT,
    source TEXT NOT NULL CHECK(source IN ('publish',
    'import',
    'external_snapshot',
    'initial')),
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (doc_id, version_seq)
);

CREATE INDEX idx_doc_versions_sha ON doc_versions(doc_id, sha256);

CREATE TABLE review_batches (
    batch_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    version_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft', 'published')),
    author_id TEXT NOT NULL,
    summary_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE TABLE annotations (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    version_sha256 TEXT NOT NULL,
    batch_id TEXT REFERENCES review_batches(batch_id),
    kind TEXT NOT NULL CHECK(kind IN ('comment', 'agent_question')),
    visibility TEXT NOT NULL CHECK(visibility IN ('draft', 'published')),
    status TEXT NOT NULL CHECK(status IN (
        'draft', 'open', 'needs_research', 'answered', 'settled', 'dismissed'
    )),
    anchor_json TEXT NOT NULL,
    body TEXT NOT NULL,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    decision_scope TEXT CHECK(decision_scope IS NULL OR decision_scope IN ('research',
    'engineering')),
    decision_number INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE INDEX idx_annotations_doc_ver ON annotations(doc_id,
    version_seq,
    visibility,
    status);
CREATE INDEX idx_annotations_batch ON annotations(batch_id);

CREATE TABLE annotation_replies (
    reply_id INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    body TEXT NOT NULL,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    target_version_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_replies_ann ON annotation_replies(annotation_id, reply_id);

CREATE TABLE round_approvals (
    approval_id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id TEXT NOT NULL REFERENCES discussion_rounds(round_id),
    summary TEXT NOT NULL,
    annotation_ids_json TEXT NOT NULL,
    approved_by TEXT NOT NULL CHECK(approved_by IN ('user', 'agent-for-user')),
    authorization TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE reader_cursors (
    reader_id TEXT NOT NULL,
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    acked_version INTEGER NOT NULL,
    acked_reply_id INTEGER NOT NULL DEFAULT 0,
    acked_at TEXT NOT NULL,
    PRIMARY KEY (reader_id, annotation_id)
);

CREATE TABLE annotation_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    before TEXT,
    after TEXT
);


CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id,
    doc_id,
    version_seq,
    version_sha256,
    kind,
    anchor_json,
    body,
    author_type,
    author_id,
    author_model,
    created_at
ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation text and anchor are immutable');
END;


CREATE TRIGGER annotations_no_unpublish
BEFORE UPDATE OF visibility ON annotations
WHEN OLD.visibility = 'published' AND NEW.visibility != 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot revert to draft');
END;

CREATE TRIGGER annotations_no_delete_published
BEFORE DELETE ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot be deleted');
END;


CREATE TRIGGER replies_immutable
BEFORE UPDATE ON annotation_replies
BEGIN
    SELECT RAISE(ABORT, 'annotation replies are immutable');
END;


CREATE TRIGGER doc_versions_immutable
BEFORE UPDATE ON doc_versions
BEGIN
    SELECT RAISE(ABORT, 'doc_versions are immutable');
END;


CREATE TRIGGER annotations_status_flow
BEFORE UPDATE OF status ON annotations
WHEN NOT (
    OLD.status = NEW.status
    OR (OLD.status = 'draft' AND NEW.status = 'open')
    OR (OLD.status IN ('open', 'needs_research', 'answered')
        AND NEW.status IN ('open',
    'needs_research',
    'answered',
    'settled',
    'dismissed'))
    OR (OLD.status IN ('settled', 'dismissed') AND NEW.status = 'open')
)
BEGIN
    SELECT RAISE(ABORT, 'illegal annotation status transition');
END;
"""

SCHEMA_VERSION = 12
# The v3 DDL; fresh stores run the v3 -> v4 step after it, like existing stores.
SCHEMA_SQL = r"""

CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);


CREATE TABLE discussion_topics (
    topic_id TEXT PRIMARY KEY,
    owner_reader TEXT NOT NULL DEFAULT 'main',
    title TEXT NOT NULL,
    folder_rel TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'settled', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE discussion_docs (
    doc_id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    doc_kind TEXT NOT NULL CHECK(doc_kind IN ('summary', 'report', 'note')),
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    file_key TEXT NOT NULL UNIQUE,
    seq INTEGER NOT NULL,
    round_no INTEGER,
    disk_sha256 TEXT NOT NULL,
    current_version_seq INTEGER NOT NULL,
    current_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(topic_id, seq)
);



CREATE TABLE discussion_rounds (
 topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
 round_no INTEGER NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('terminal','documents')),
 status TEXT NOT NULL CHECK(status IN ('open','closed')), opened_by TEXT NOT NULL,
 close_note TEXT NOT NULL DEFAULT '', opened_at TEXT NOT NULL, closed_at TEXT,
 version INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(topic_id, round_no));
CREATE UNIQUE INDEX one_open_round ON discussion_rounds(topic_id) WHERE status='open';
CREATE UNIQUE INDEX idx_one_summary_per_round ON discussion_docs(topic_id,
round_no) WHERE doc_kind='summary';
CREATE TABLE doc_versions (
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    parent_sha256 TEXT,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent', 'system')),
    author_model TEXT,
    dispatcher TEXT,
    author_role TEXT,
    source TEXT NOT NULL CHECK(source IN ('publish',
    'import',
    'external_edit',
    'external_snapshot',
    'initial')),
    canonical INTEGER NOT NULL DEFAULT 1,
    author_status TEXT,
    round_no INTEGER,
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (doc_id, version_seq)
);

CREATE INDEX idx_doc_versions_sha ON doc_versions(doc_id, sha256);

CREATE TABLE review_batches (
    batch_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    version_seq INTEGER NOT NULL,
    version_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft', 'published')),
    author_id TEXT NOT NULL,
    summary_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE TABLE annotations (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    doc_id TEXT REFERENCES discussion_docs(doc_id),
    version_seq INTEGER,
    version_sha256 TEXT,
    topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    target TEXT NOT NULL DEFAULT 'doc',
    origin TEXT NOT NULL DEFAULT 'ui' CHECK(origin IN
    ('ui','external_edit','relayed','import','agent')),
    confirmation TEXT NOT NULL DEFAULT 'n/a' CHECK(confirmation
IN ('n/a','unconfirmed','confirmed','corrected')),
    recorded_by TEXT, corrects TEXT, edit_json TEXT, ingest_key TEXT UNIQUE,
    user_rev INTEGER NOT NULL DEFAULT 1,
    status_by TEXT NOT NULL DEFAULT 'user' CHECK(status_by IN ('user','agent')),
    status_basis TEXT, round_no INTEGER,
    batch_id TEXT REFERENCES review_batches(batch_id),
    kind TEXT NOT NULL CHECK(kind IN ('comment', 'edit_suggestion',
'agent_question', 'approval')),
    visibility TEXT NOT NULL CHECK(visibility IN ('draft', 'published')),
    status TEXT NOT NULL CHECK(status IN (
        'draft', 'open', 'needs_research', 'answered', 'settled', 'dismissed'
    )),
    anchor_json TEXT NOT NULL,
    body TEXT NOT NULL,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    decision_scope TEXT CHECK(decision_scope IS NULL OR decision_scope IN ('research',
    'engineering')),
    decision_number INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK ((target='doc' AND doc_id IS NOT NULL AND version_seq
IS NOT NULL AND version_sha256 IS NOT NULL) OR (target!='doc'
AND doc_id IS NULL AND version_seq IS NULL AND version_sha256
IS NULL)),
    CHECK (kind='edit_suggestion' OR length(trim(body)) > 0),
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
);

CREATE INDEX idx_annotations_doc_ver ON annotations(doc_id,
    version_seq,
    visibility,
    status);
CREATE INDEX idx_annotations_batch ON annotations(batch_id);

CREATE TABLE annotation_replies (
    reply_id INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    body TEXT NOT NULL,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent')),
    author_id TEXT NOT NULL,
    author_model TEXT,
    author_reader TEXT, refs_json TEXT NOT NULL DEFAULT '[]', round_no INTEGER,
    doc_current_version_seq INTEGER,
    target_version_sha256 TEXT,
    created_at TEXT NOT NULL, CHECK(length(trim(body)) > 0)
);

CREATE INDEX idx_replies_ann ON annotation_replies(annotation_id, reply_id);

CREATE TABLE user_confirmations(target TEXT PRIMARY KEY,
state TEXT NOT NULL CHECK(state IN ('confirmed','corrected')),
replacement TEXT, at TEXT NOT NULL);
CREATE TABLE reader_cursors (
    reader_id TEXT NOT NULL,
    annotation_id TEXT NOT NULL REFERENCES annotations(id),
    acked_user_rev INTEGER NOT NULL,
    acked_at TEXT NOT NULL,
    PRIMARY KEY (reader_id, annotation_id)
);

CREATE TABLE annotation_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    before TEXT,
    after TEXT
);


CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id,
    doc_id,
    version_seq,
    version_sha256,
    kind,
    anchor_json,
    body,
    author_type,
    author_id,
    author_model,
    created_at
ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation text and anchor are immutable');
END;


CREATE TRIGGER annotations_no_unpublish
BEFORE UPDATE OF visibility ON annotations
WHEN OLD.visibility = 'published' AND NEW.visibility != 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot revert to draft');
END;

CREATE TRIGGER annotations_no_delete_published
BEFORE DELETE ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot be deleted');
END;


CREATE TRIGGER replies_immutable
BEFORE UPDATE ON annotation_replies
BEGIN
    SELECT RAISE(ABORT, 'annotation replies are immutable');
END;


CREATE TRIGGER doc_versions_immutable
BEFORE UPDATE ON doc_versions
BEGIN
    SELECT RAISE(ABORT, 'doc_versions are immutable');
END;


CREATE TRIGGER annotations_status_flow
BEFORE UPDATE OF status ON annotations
WHEN NOT (
    OLD.status = NEW.status
    OR (OLD.status = 'draft' AND NEW.status = 'open')
    OR (OLD.status IN ('open', 'needs_research', 'answered')
        AND NEW.status IN ('open',
    'needs_research',
    'answered',
    'settled',
    'dismissed'))
    OR (OLD.status IN ('settled', 'dismissed') AND NEW.status = 'open')
)
BEGIN
    SELECT RAISE(ABORT, 'illegal annotation status transition');
END;

CREATE TRIGGER annotations_agent_settle_requires_basis BEFORE
UPDATE OF status, status_by, status_basis ON annotations
WHEN NEW.status IN ('settled','dismissed') AND NEW.status_by='agent' AND
(NEW.status_basis IS NULL OR NOT EXISTS (SELECT 1 FROM annotations
b WHERE b.id=NEW.status_basis AND b.topic_id=NEW.topic_id
AND b.visibility='published' AND b.confirmation!='corrected'
AND b.origin IN ('ui','external_edit','relayed','import')))
BEGIN SELECT RAISE(ABORT, 'agent cannot settle or dismiss without a user-origin basis');
END;
CREATE TRIGGER annotations_insert_agent_settle_requires_basis BEFORE
INSERT ON annotations
WHEN NEW.status IN ('settled','dismissed') AND NEW.status_by='agent' AND
(NEW.status_basis IS NULL OR NOT (
(NEW.status_basis=NEW.id AND NEW.visibility='published'
AND NEW.confirmation!='corrected'
AND NEW.origin IN ('ui','external_edit','relayed','import'))
OR EXISTS (SELECT 1 FROM annotations
b WHERE b.id=NEW.status_basis AND b.topic_id=NEW.topic_id
AND b.visibility='published' AND b.confirmation!='corrected'
AND b.origin IN ('ui','external_edit','relayed','import'))))
BEGIN SELECT RAISE(ABORT, 'agent cannot settle or dismiss without a user-origin basis');
END;
CREATE TRIGGER annotations_reopen_user_only BEFORE UPDATE OF status ON annotations
WHEN OLD.status IN ('settled','dismissed') AND NEW.status='open'
AND NEW.status_by!='user'
BEGIN SELECT RAISE(ABORT, 'only user may reopen a settled or dismissed item'); END;
"""

MAP_SCHEMA_SQL = """

CREATE TABLE map_nodes(topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    node_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN
    ('claim','question','ruling','route','risk','definition')),
    statement TEXT NOT NULL CHECK(length(trim(statement))>0),
    own_status TEXT NOT NULL DEFAULT 'open'
    CHECK(own_status IN ('open','unconfirmed','supported')),
    main_line INTEGER NOT NULL DEFAULT 1,
    parent_node TEXT,
    evidence_json TEXT NOT NULL DEFAULT '[]',
    decision_scope TEXT,
    decision_number INTEGER,
    created_round INTEGER NOT NULL,
    updated_round INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(topic_id,node_id));

CREATE TABLE map_edges(topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    src TEXT NOT NULL,
    rel TEXT NOT NULL CHECK(rel IN
    ('supports','depends-on','contradicts','supersedes','answers','raises')),
    dst TEXT NOT NULL,
    created_round INTEGER NOT NULL,
    removed_round INTEGER,
    PRIMARY KEY(topic_id,src,rel,dst));

CREATE TABLE map_rulings(topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    node_id TEXT NOT NULL,
    decision_scope TEXT NOT NULL,
    decision_number INTEGER NOT NULL,
    effect TEXT NOT NULL CHECK(effect IN ('ruled','rejected','parked')),
    PRIMARY KEY(topic_id,node_id,decision_scope,decision_number));

CREATE TABLE map_changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    round_no INTEGER NOT NULL,
    actor_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    op TEXT NOT NULL,
    target TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    at TEXT NOT NULL);
"""
SCHEMA_SQL += MAP_SCHEMA_SQL

V4_TABLES_SQL = """
CREATE TABLE roadmap_subjects(subject_id TEXT PRIMARY KEY,
    ordinal INTEGER NOT NULL,
    title TEXT NOT NULL CHECK(length(trim(title))>0),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL);

CREATE TABLE roadmap_nodes(node_id TEXT PRIMARY KEY,
    subject_id TEXT REFERENCES roadmap_subjects(subject_id),
    kind TEXT NOT NULL CHECK(kind IN
    ('claim','question','ruling','route','risk','definition','result')),
    statement TEXT NOT NULL CHECK(length(trim(statement))>0),
    own_status TEXT NOT NULL DEFAULT 'open'
    CHECK(own_status IN ('open','in_progress','established')),
    node_date TEXT,
    round_ref TEXT,
    folder TEXT,
    decision_ref TEXT,
    needs_next TEXT NOT NULL DEFAULT '',
    links_json TEXT NOT NULL DEFAULT '[]',
    deps_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL);

CREATE TABLE ruling_meta(target TEXT PRIMARY KEY,
    decision_scope TEXT NOT NULL,
    decision_number INTEGER NOT NULL,
    topic_id TEXT,
    level TEXT NOT NULL DEFAULT 'topic' CHECK(level IN ('topic','project')),
    category TEXT NOT NULL DEFAULT 'direction' CHECK(category IN
    ('constraint','definition','direction','rejected-route','process','withdrawal')),
    origin TEXT NOT NULL CHECK(origin IN ('user','relayed','agent')),
    basis_id TEXT,
    basis_quote TEXT,
    round_no INTEGER,
    decision_ref TEXT,
    withdraws TEXT,
    created_at TEXT NOT NULL);

CREATE TABLE user_decisions(number INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    topic_id TEXT,
    round_no INTEGER,
    question TEXT NOT NULL CHECK(length(trim(question))>0),
    options_json TEXT NOT NULL,
    link TEXT,
    asked_via TEXT NOT NULL DEFAULT 'expnote'
    CHECK(asked_via IN ('expnote','terminal')),
    status TEXT NOT NULL DEFAULT 'open'
    CHECK(status IN ('open','answered','withdrawn')),
    answer_option TEXT,
    answer_text TEXT,
    answered_by TEXT CHECK(answered_by IS NULL OR answered_by IN ('user','relayed')),
    answer_quote TEXT,
    answer_review TEXT NOT NULL DEFAULT 'n/a'
    CHECK(answer_review IN ('n/a','unreviewed','reviewed')),
    answered_at TEXT,
    answered_round INTEGER,
    withdrawn_reason TEXT,
    ruling_target TEXT,
    created_by TEXT NOT NULL,
    user_rev INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1);

CREATE TABLE decision_cursors(reader_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    acked_rev INTEGER NOT NULL,
    acked_at TEXT NOT NULL,
    PRIMARY KEY(reader_id, decision_id));
"""

DOCS_V4_SQL = """
CREATE TABLE discussion_docs_v4 (
    doc_id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
    doc_kind TEXT NOT NULL CHECK(doc_kind IN ('summary', 'report', 'note')),
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    file_key TEXT NOT NULL UNIQUE,
    seq INTEGER NOT NULL,
    sub_seq INTEGER NOT NULL DEFAULT 0,
    round_no INTEGER,
    disk_sha256 TEXT NOT NULL,
    current_version_seq INTEGER NOT NULL,
    current_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(topic_id, seq, sub_seq)
);
"""

# Columns added by the v3 -> v4 step: (table, column, declaration).
V4_COLUMNS = (
    ("annotations", "attribution", "TEXT CHECK(attribution IS NULL OR "
     "attribution IN ('marked','assumed'))"),
    ("discussion_rounds", "open_note", "TEXT NOT NULL DEFAULT ''"),
    ("discussion_rounds", "closed_by", "TEXT"),
    ("discussion_rounds", "close_basis", "TEXT"),
    ("map_nodes", "subject_id", "TEXT"),
    ("map_nodes", "node_date", "TEXT"),
    ("map_nodes", "decision_ref", "TEXT"),
    ("map_nodes", "needs_next", "TEXT NOT NULL DEFAULT ''"),
    ("map_nodes", "links_json", "TEXT NOT NULL DEFAULT '[]'"),
)

# Backup notices of migrations run by this process, drained into command output.
MIGRATION_NOTICES: list[dict] = []

TABLES = (
    "discussion_topics",
    "discussion_rounds",
    "discussion_docs",
    "doc_versions",
    "review_batches",
    "annotations",
    "annotation_replies",
    "user_confirmations",
    "reader_cursors",
    "annotation_events",
    "map_nodes",
    "map_edges",
    "map_rulings",
    "map_changes",
    "roadmap_subjects",
    "roadmap_nodes",
    "ruling_meta",
    "user_decisions",
    "decision_cursors",
    "main_decisions",
    "main_decision_members",
    "review_flags",
    "decision_thread",
    "discussion_briefs",
    "discussion_diagrams",
    "glossary_terms",
    "glossary_cursors",
    "review_delegation",
)
KEYS = dict(
    zip(
        TABLES,
        (
            "topic_id",
            "topic_id",
            "doc_id",
            "version_seq",
            "batch_id",
            "id",
            "reply_id",
            "target",
            "reader_id",
            "seq",
            "node_id",
            "src",
            "node_id",
            "seq",
            "subject_id",
            "node_id",
            "target",
            "id",
            "reader_id",
            "id",
            "target",
            "target",
            "number",
            "number",
            "diagram_id",
            "id",
            "reader_id",
            "number",
        ),
        strict=True,
    )
)


def store_path(project_id: str) -> Path:
    return project_state_dir(project_id) / STORE_FILE


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def conflict(message):
    return ResearchError("CONFLICT", message, exit_code=5)


def annotation_awaiting(ann, replies):
    """Single source of truth for whether an annotation owes agent or user action."""
    if ann.get("visibility") != "published":
        return None
    if ann.get("status") in ("settled", "dismissed"):
        return None
    if ann.get("confirmation") == "corrected":
        return None
    if ann.get("handled_at"):
        # The user marked it as handled: it waits for nobody.
        return None
    if replies:
        last = replies[-1]["author_type"]
        if last == "agent":
            if ann.get("status_by") == "user" and ann.get("status") in (
                "open",
                "needs_research",
            ):
                return "agent"
            return "user"
        return "agent"
    return "user" if ann.get("author_type") == "agent" else "agent"


BASIS_TRIGGER_SQL = """
CREATE TRIGGER annotations_agent_settle_requires_basis BEFORE
UPDATE OF status, status_by, status_basis ON annotations
WHEN NEW.status IN ('settled','dismissed') AND NEW.status_by='agent' AND
(NEW.status_basis IS NULL OR NOT EXISTS (SELECT 1 FROM annotations
b WHERE b.id=NEW.status_basis AND b.topic_id=NEW.topic_id
AND b.visibility='published' AND b.confirmation!='corrected'
AND b.origin IN ('ui','external_edit','relayed','import')))
BEGIN SELECT RAISE(ABORT, 'agent cannot settle or dismiss without a user-origin basis');
END;
"""

INSERT_BASIS_TRIGGER_SQL = """
CREATE TRIGGER annotations_insert_agent_settle_requires_basis BEFORE
INSERT ON annotations
WHEN NEW.status IN ('settled','dismissed') AND NEW.status_by='agent' AND
(NEW.status_basis IS NULL OR NOT (
(NEW.status_basis=NEW.id AND NEW.visibility='published'
AND NEW.confirmation!='corrected'
AND NEW.origin IN ('ui','external_edit','relayed','import'))
OR EXISTS (SELECT 1 FROM annotations
b WHERE b.id=NEW.status_basis AND b.topic_id=NEW.topic_id
AND b.visibility='published' AND b.confirmation!='corrected'
AND b.origin IN ('ui','external_edit','relayed','import'))))
BEGIN SELECT RAISE(ABORT, 'agent cannot settle or dismiss without a user-origin basis');
END;
"""

TWO_STORE_MARKER = ".two_store_pending.json"
TWO_STORE_BACKUP = ".annotations.sqlite.txbak"
TWO_STORE_LOCK = ".two_store.lock"
_TWO_STORE_TLS = threading.local()


def _active_two_store_dirs() -> set[Path]:
    dirs = getattr(_TWO_STORE_TLS, "dirs", None)
    if dirs is None:
        dirs = set()
        _TWO_STORE_TLS.dirs = dirs
    return dirs


@contextlib.contextmanager
def _two_store_lock(state_dir: Path):
    key = state_dir.resolve()
    active = _active_two_store_dirs()
    if key in active:
        yield
        return
    lock_path = state_dir / TWO_STORE_LOCK
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        active.add(key)
        try:
            yield
        finally:
            active.discard(key)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _fsync_dir(directory: Path) -> None:
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write_marker(marker: Path, payload: dict) -> None:
    tmp = marker.with_name(f"{marker.name}.{os.getpid()}.tmp")
    data = json.dumps(payload, sort_keys=True).encode("utf-8")
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, marker)
    _fsync_dir(marker.parent)


def _backup_to_file(src_conn: sqlite3.Connection, dest_path: Path) -> None:
    dest_path.unlink(missing_ok=True)
    bak = sqlite3.connect(dest_path)
    try:
        src_conn.backup(bak)
    finally:
        bak.close()
    with contextlib.suppress(OSError):
        fd = os.open(dest_path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    _fsync_dir(dest_path.parent)


def _restore_from_file(backup_path: Path, dst_conn: sqlite3.Connection) -> None:
    bak = sqlite3.connect(backup_path)
    try:
        bak.backup(dst_conn)
    finally:
        bak.close()


def recover_two_store(state_dir: Path) -> None:
    """Resolve an interrupted two-store commit left behind by a process crash."""
    marker = state_dir / TWO_STORE_MARKER
    if not marker.is_file():
        return
    if state_dir.resolve() in _active_two_store_dirs():
        return
    with _two_store_lock(state_dir):
        if not marker.is_file():
            return
        try:
            info = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            marker.unlink(missing_ok=True)
            return
        tx_id = info.get("tx_id")
        store_file = Path(info["store_path"])
        backup_file = Path(info["backup_path"])
        decisions_file = Path(info["decisions_path"])
        committed = False
        if tx_id and decisions_file.is_file():
            try:
                conn = sqlite3.connect(
                    f"file:{decisions_file}?mode=ro",
                    uri=True,
                    timeout=BUSY_TIMEOUT_SECONDS,
                )
                try:
                    row = conn.execute(
                        "SELECT value FROM meta WHERE key='last_two_store_tx'"
                    ).fetchone()
                    committed = bool(row and row[0] == tx_id)
                finally:
                    conn.close()
            except sqlite3.Error:
                committed = False
        if not committed and backup_file.is_file() and store_file.is_file():
            dst = sqlite3.connect(
                store_file, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None
            )
            try:
                _restore_from_file(backup_file, dst)
            finally:
                dst.close()
        backup_file.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
        _fsync_dir(state_dir)


@contextlib.contextmanager
def atomic_two_store(store, decisions):
    """Coordinate AnnotationStore and DecisionStore commits atomically."""
    tx_id = secrets.token_hex(16)
    on_disk = store.path.name != ":memory:" and decisions.path.name != ":memory:"
    if not on_disk:
        pre_store = sqlite3.connect(":memory:")
        store.conn.backup(pre_store)
        store_committed = False
        try:
            store.conn.execute("BEGIN IMMEDIATE")
            try:
                decisions.conn.execute("BEGIN IMMEDIATE")
            except BaseException:
                if store.conn.in_transaction:
                    store.conn.execute("ROLLBACK")
                raise
            try:
                yield
            except BaseException:
                for conn in (decisions.conn, store.conn):
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                raise
            try:
                store.conn.execute("COMMIT")
                store_committed = True
            except BaseException:
                for conn in (decisions.conn, store.conn):
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                raise
            try:
                decisions.conn.execute("COMMIT")
            except BaseException:
                if decisions.conn.in_transaction:
                    decisions.conn.execute("ROLLBACK")
                if store_committed:
                    pre_store.backup(store.conn)
                raise
        finally:
            pre_store.close()
        return

    state_dir = store.path.parent
    recover_two_store(state_dir)
    marker = state_dir / TWO_STORE_MARKER
    backup_path = state_dir / TWO_STORE_BACKUP
    with _two_store_lock(state_dir):
        _backup_to_file(store.conn, backup_path)
        store_committed = False
        store.conn.execute("BEGIN IMMEDIATE")
        try:
            decisions.conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            if store.conn.in_transaction:
                store.conn.execute("ROLLBACK")
            backup_path.unlink(missing_ok=True)
            raise
        try:
            yield
            decisions.meta_set("last_two_store_tx", tx_id)
        except BaseException:
            for conn in (decisions.conn, store.conn):
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
            backup_path.unlink(missing_ok=True)
            raise
        _write_marker(
            marker,
            {
                "tx_id": tx_id,
                "store_path": str(store.path),
                "backup_path": str(backup_path),
                "decisions_path": str(decisions.path),
            },
        )
        try:
            store.conn.execute("COMMIT")
            store_committed = True
        except BaseException:
            for conn in (decisions.conn, store.conn):
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
            marker.unlink(missing_ok=True)
            backup_path.unlink(missing_ok=True)
            _fsync_dir(state_dir)
            raise
        try:
            decisions.conn.execute("COMMIT")
        except BaseException:
            if decisions.conn.in_transaction:
                decisions.conn.execute("ROLLBACK")
            if store_committed and backup_path.is_file():
                _restore_from_file(backup_path, store.conn)
            marker.unlink(missing_ok=True)
            backup_path.unlink(missing_ok=True)
            _fsync_dir(state_dir)
            raise
        marker.unlink(missing_ok=True)
        backup_path.unlink(missing_ok=True)
        _fsync_dir(state_dir)


class AnnotationStore:
    def __init__(self, conn, path):
        self.conn, self.path = conn, path
        self.actor = "cli"
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")

    @classmethod
    def memory(cls):
        store = cls(sqlite3.connect(":memory:", isolation_level=None), Path(":memory:"))
        store.conn.executescript(SCHEMA_SQL)
        store.meta_set("schema_version", "3")
        _migrate_v3_to_v4(store, record_event=False)
        _migrate_v4_to_v5(store, record_event=False)
        _migrate_v5_to_v6(store, record_event=False)
        _migrate_v6_to_v7(store, record_event=False)
        _migrate_v7_to_v8(store, record_event=False)
        _migrate_v8_to_v9(store, record_event=False)
        _migrate_v9_to_v10(store, record_event=False)
        _migrate_v10_to_v11(store, record_event=False)
        _migrate_v11_to_v12(store, record_event=False)
        return store

    @classmethod
    def open(cls, project_id):
        path = store_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        recover_two_store(path.parent)
        store = cls(
            sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None),
            path,
        )
        store.conn.execute("PRAGMA journal_mode=WAL")
        if not store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='meta'"
        ).fetchone():
            store.conn.executescript(SCHEMA_SQL)
            store.meta_set("schema_version", "3")
            _migrate_v3_to_v4(store, record_event=False)
            _migrate_v4_to_v5(store, record_event=False)
            _migrate_v5_to_v6(store, record_event=False)
            _migrate_v6_to_v7(store, record_event=False)
            _migrate_v7_to_v8(store, record_event=False)
            _migrate_v8_to_v9(store, record_event=False)
            _migrate_v9_to_v10(store, record_event=False)
            _migrate_v10_to_v11(store, record_event=False)
            _migrate_v11_to_v12(store, record_event=False)
        store.migrated = False
        version = int(store.meta_get("schema_version") or 1)
        while version < SCHEMA_VERSION:
            backup_path = Path(str(path) + f".v{version}.bak")
            store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            backup = sqlite3.connect(backup_path)
            try:
                store.conn.backup(backup)
                # A rollback-journal backup leaves no -wal/-shm beside it.
                backup.execute("PRAGMA journal_mode=DELETE")
            finally:
                backup.close()
            MIGRATION_NOTICES.append(
                {
                    "code": "STORE_MIGRATED",
                    "message": (
                        f"discussion store migrated from schema {version}; "
                        f"backup written to {backup_path}"
                    ),
                }
            )
            MIGRATIONS[version](store)
            store.migrated = True
            version = int(store.meta_get("schema_version") or version + 1)
        trig = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' "
            "AND name='annotations_agent_settle_requires_basis'"
        ).fetchone()
        insert_trig = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' "
            "AND name='annotations_insert_agent_settle_requires_basis'"
        ).fetchone()
        need_update_trig = trig and "UPDATE OF status, status_by, status_basis" not in (
            trig[0] or ""
        )
        need_insert_trig = (
            not insert_trig or "NEW.status_basis=NEW.id" not in (insert_trig[0] or "")
        )
        if need_update_trig or need_insert_trig:
            with store.transaction():
                if need_update_trig:
                    store.conn.execute(
                        "DROP TRIGGER IF EXISTS annotations_agent_settle_requires_basis"
                    )
                    store.conn.execute(BASIS_TRIGGER_SQL)
                if need_insert_trig:
                    store.conn.execute(
                        "DROP TRIGGER IF EXISTS "
                        "annotations_insert_agent_settle_requires_basis"
                    )
                    store.conn.execute(INSERT_BASIS_TRIGGER_SQL)
        return store

    @classmethod
    def open_for_preview(cls, project_id):
        path = store_path(project_id)
        recover_two_store(path.parent)
        if not path.is_file():
            return cls.memory()
        return cls(
            sqlite3.connect(
                f"file:{path}?mode=ro",
                uri=True,
                timeout=BUSY_TIMEOUT_SECONDS,
                isolation_level=None,
            ),
            path,
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.close()

    @contextlib.contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def meta_get(self, key):
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def meta_set(self, key, value):
        self.conn.execute(
            "INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE "
            "SET value=excluded.value",
            (key, value),
        )

    def rows(self, table):
        if table not in TABLES:
            raise ValueError(table)
        return [
            dict(r)
            for r in self.conn.execute(f"SELECT * FROM {table} ORDER BY {KEYS[table]}")
        ]

    def get(self, table, ident):
        if table not in TABLES:
            raise ValueError(table)
        row = self.conn.execute(
            f"SELECT * FROM {table} WHERE {KEYS[table]}=?", (ident,)
        ).fetchone()
        if row is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"no {table}: {ident}", exit_code=3
            )
        return dict(row)

    def insert(self, table, values):
        if table not in TABLES:
            raise ValueError(table)
        columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        if not set(values) <= columns:
            raise ValueError("unknown columns")
        return self.conn.execute(
            f"INSERT INTO {table} ({','.join(values)}) VALUES "
            f"({','.join('?' for _ in values)})",
            tuple(values.values()),
        )

    def event(self, entity, ident, action, before, after, actor=None):
        self.insert(
            "annotation_events",
            dict(
                entity_type=entity,
                entity_id=str(ident),
                at=now_iso(),
                actor=actor or self.actor,
                action=action,
                before=dump(before) if before is not None else None,
                after=dump(after) if after is not None else None,
            ),
        )

    def _check(self, row, expected):
        if expected != row["version"]:
            raise conflict(f"expected version {expected}; current {row['version']}")

    def create_round(self, round_id, *, title):
        at = now_iso()
        row = dict(
            topic_id=round_id,
            title=title,
            folder_rel=round_id,
            status="open",
            created_at=at,
            updated_at=at,
            version=1,
        )
        self.insert("discussion_topics", row)
        self.insert(
            "discussion_rounds",
            dict(
                topic_id=round_id,
                round_no=1,
                mode="terminal",
                status="open",
                opened_by=self.actor,
                opened_at=at,
            ),
        )
        self.event("round", round_id, "create", None, row)
        return row

    def create_doc(
        self,
        doc_id,
        *,
        round_id,
        doc_kind,
        slug,
        title,
        file_key,
        sha256,
        report_seq=None,
        **provenance,
    ):
        at = now_iso()
        row = dict(
            doc_id=doc_id,
            topic_id=round_id,
            doc_kind=doc_kind,
            slug=slug,
            title=title,
            file_key=file_key,
            seq=report_seq
            if report_seq is not None
            else self.conn.execute(
                "SELECT COALESCE(MAX(seq),0)+1 FROM discussion_docs WHERE topic_id=?",
                (round_id,),
            ).fetchone()[0],
            round_no=1,
            disk_sha256=sha256,
            current_version_seq=1,
            current_sha256=sha256,
            created_at=at,
            updated_at=at,
            version=1,
        )
        self.conn.execute(
            "UPDATE discussion_rounds SET mode='documents' WHERE "
            "topic_id=? AND status='open'",
            (round_id,),
        )
        self.insert("discussion_docs", row)
        self._version(row, sha256, None, **provenance)
        self.event("doc", doc_id, "create", None, row)
        return row

    def _version(
        self,
        doc,
        sha,
        parent,
        *,
        author_type="agent",
        author_model=None,
        dispatcher=None,
        author_role=None,
        source="publish",
        change_note="",
        author_status=None,
        round_no=None,
    ):
        row = dict(
            doc_id=doc["doc_id"],
            version_seq=doc["current_version_seq"],
            sha256=sha,
            parent_sha256=parent,
            author_type=author_type,
            author_model=author_model,
            dispatcher=dispatcher,
            author_role=author_role,
            author_status=author_status,
            round_no=round_no if round_no is not None else doc.get("round_no"),
            source=source,
            change_note=change_note,
            created_at=now_iso(),
        )
        self.insert("doc_versions", row)
        self.event("version", doc["doc_id"], "create", None, row)

    def add_version(self, doc_id, *, expected_version, sha256, **provenance):
        old = self.get("discussion_docs", doc_id)
        if old["current_sha256"] != expected_version:
            raise conflict("document SHA changed")
        new = {
            **old,
            "current_sha256": sha256,
            "current_version_seq": self.conn.execute(
                "SELECT MAX(version_seq)+1 FROM doc_versions WHERE doc_id=?",
                (doc_id,),
            ).fetchone()[0],
            "disk_sha256": sha256,
            "version": old["version"] + 1,
            "updated_at": now_iso(),
        }
        self.conn.execute(
            "UPDATE discussion_docs SET disk_sha256=?, current_sha256=?, "
            "current_version_seq=?,version=?,updated_at=? WHERE doc_id=?",
            (
                sha256,
                sha256,
                new["current_version_seq"],
                new["version"],
                new["updated_at"],
                doc_id,
            ),
        )
        self._version(new, sha256, expected_version, **provenance)
        self.event("doc", doc_id, "rewrite", old, new)
        return new

    def _doc(self, doc_id, sha, *, allow_historical=False):
        doc = self.get("discussion_docs", doc_id)
        if doc["current_sha256"] != sha:
            historical = (
                self.conn.execute(
                    "SELECT version_seq FROM doc_versions WHERE doc_id=? AND sha256=? "
                    "ORDER BY version_seq DESC LIMIT 1",
                    (doc_id, sha),
                ).fetchone()
                if allow_historical
                else None
            )
            if historical is None:
                raise conflict("document SHA changed")
            return {**doc, "current_sha256": sha, "current_version_seq": historical[0]}
        return doc

    def create_batch(self, doc_id, *, expected_version, author_id):
        doc = self._doc(doc_id, expected_version, allow_historical=True)
        n = self.conn.execute("SELECT COUNT(*) FROM review_batches").fetchone()[0] + 1
        row = dict(
            batch_id=f"BAT-{n:04d}",
            doc_id=doc_id,
            version_seq=doc["current_version_seq"],
            version_sha256=expected_version,
            status="draft",
            author_id=author_id,
            summary_note="",
            created_at=now_iso(),
            published_at=None,
            version=1,
        )
        self.insert("review_batches", row)
        self.event("batch", row["batch_id"], "create", None, row)
        return row

    def next_user_rev(self):
        current = int(self.meta_get("user_rev_seq") or 0)
        floor = self.conn.execute(
            "SELECT COALESCE(MAX(user_rev), 0) FROM annotations"
        ).fetchone()[0]
        nxt = max(current, floor) + 1
        self.meta_set("user_rev_seq", str(nxt))
        return nxt

    def open_round_no(self, topic_id):
        row = self.conn.execute(
            "SELECT round_no FROM discussion_rounds "
            "WHERE topic_id=? AND status='open'",
            (topic_id,),
        ).fetchone()
        return row["round_no"] if row else None

    def add_annotation(
        self,
        doc_id,
        *,
        expected_version,
        body,
        anchor,
        batch_id=None,
        kind="comment",
        author_type="user",
        author_id="user",
        author_model=None,
        round_no=None,
    ):
        doc = self._doc(doc_id, expected_version, allow_historical=True)
        if batch_id:
            batch = self.get("review_batches", batch_id)
            if (batch["doc_id"], batch["version_sha256"], batch["status"]) != (
                doc_id,
                expected_version,
                "draft",
            ):
                raise conflict("batch is not a draft on this version")
        n = (
            max(
                self.conn.execute(
                    "SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence "
                    "WHERE name='annotations'"
                ).fetchone()[0],
                self.conn.execute(
                    "SELECT COALESCE(MAX(number),0) FROM annotations"
                ).fetchone()[0],
            )
            + 1
        )
        published = batch_id is None
        at = now_iso()
        row = dict(
            topic_id=doc["topic_id"],
            origin="ui" if author_type == "user" else "agent",
            number=n,
            id=f"ANN-{n:04d}",
            doc_id=doc_id,
            version_seq=doc["current_version_seq"],
            version_sha256=expected_version,
            batch_id=batch_id,
            round_no=(
                round_no
                if round_no is not None
                else self.open_round_no(doc["topic_id"])
            ),
            kind=kind,
            visibility="published" if published else "draft",
            status="open" if published else "draft",
            user_rev=self.next_user_rev() if published else 0,
            anchor_json=dump(anchor),
            body=body,
            author_type=author_type,
            author_id=author_id,
            author_model=author_model,
            decision_scope=None,
            decision_number=None,
            created_at=at,
            updated_at=at,
            published_at=at if published else None,
            version=1,
        )
        self.insert("annotations", row)
        if batch_id:
            self.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (batch_id,),
            )
        self.event("annotation", row["id"], "create", None, row)
        return row

    def ingest(
        self,
        doc_id,
        *,
        base_sha,
        edited_sha,
        hunk_no,
        body,
        anchor,
        kind="comment",
        edit=None,
        edited_seq=None,
        base_seq=None,
        attribution="assumed",
    ):
        base_doc = self._doc(doc_id, base_sha, allow_historical=True)
        resolved_base_seq = (
            base_seq if base_seq is not None else base_doc["current_version_seq"]
        )
        if edited_seq is None:
            ver = self.conn.execute(
                "SELECT version_seq FROM doc_versions "
                "WHERE doc_id=? AND sha256=? ORDER BY version_seq DESC LIMIT 1",
                (doc_id, edited_sha),
            ).fetchone()
            resolved_edited_seq = ver["version_seq"] if ver else resolved_base_seq
        else:
            resolved_edited_seq = edited_seq
        key = (
            f"{doc_id}:{resolved_base_seq}:{base_sha}:"
            f"{resolved_edited_seq}:{edited_sha}:{hunk_no}"
        )
        if self.conn.execute(
            "SELECT 1 FROM annotations WHERE ingest_key=?", (key,)
        ).fetchone():
            return None
        target_sha = (
            edited_sha
            if self.conn.execute(
                "SELECT 1 FROM doc_versions "
                "WHERE doc_id=? AND version_seq=? AND sha256=?",
                (doc_id, resolved_edited_seq, edited_sha),
            ).fetchone()
            else base_sha
        )
        stored_anchor = {
            **anchor,
            "baseVersionSeq": resolved_base_seq,
            "baseSha256": base_sha,
        }
        n = (
            max(
                self.conn.execute(
                    "SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence "
                    "WHERE name='annotations'"
                ).fetchone()[0],
                self.conn.execute(
                    "SELECT COALESCE(MAX(number),0) FROM annotations"
                ).fetchone()[0],
            )
            + 1
        )
        at = now_iso()
        row = dict(
            number=n,
            id=f"ANN-{n:04d}",
            topic_id=base_doc["topic_id"],
            doc_id=doc_id,
            version_seq=resolved_edited_seq,
            version_sha256=target_sha,
            round_no=self.open_round_no(base_doc["topic_id"]),
            kind=kind,
            origin="external_edit",
            attribution=attribution,
            author_type="user",
            author_id="user",
            status="open",
            visibility="published",
            confirmation="n/a",
            user_rev=self.next_user_rev(),
            anchor_json=dump(stored_anchor),
            edit_json=dump(edit) if edit else None,
            ingest_key=key,
            body=body,
            created_at=at,
            updated_at=at,
            published_at=at,
            version=1,
        )
        self.insert("annotations", row)
        self.event("annotation", row["id"], "ingest", None, row)
        return row

    def publish_batch(self, batch_id, *, expected_version):
        old = self.get("review_batches", batch_id)
        self._check(old, expected_version)
        if old["status"] != "draft":
            raise conflict("batch already published")
        at = now_iso()
        draft_ids = [
            r["id"]
            for r in self.conn.execute(
                "SELECT id FROM annotations WHERE batch_id=? ORDER BY number",
                (batch_id,),
            )
        ]
        for ann_id in draft_ids:
            self.conn.execute(
                "UPDATE annotations SET visibility='published',status='open',"
                "user_rev=?,published_at=?,updated_at=?,version=version+1 WHERE id=?",
                (self.next_user_rev(), at, at, ann_id),
            )
        self.conn.execute(
            "UPDATE review_batches SET status='published',published_at=?,"
            "version=version+1 WHERE batch_id=?",
            (at, batch_id),
        )
        self.event(
            "batch", batch_id, "publish", old, self.get("review_batches", batch_id)
        )

    def status(self, ann_id, *, expected_version, status, status_by="user", basis=None):
        old = self.get("annotations", ann_id)
        self._check(old, expected_version)
        new_rev = self.next_user_rev() if status_by == "user" else old["user_rev"]
        self.conn.execute(
            "UPDATE annotations SET "
            "status=?,status_by=?,status_basis=?,user_rev=?,updated_at=?,"
            "version=version+1 WHERE id=?",
            (status, status_by, basis, new_rev, now_iso(), ann_id),
        )
        self.event("annotation", ann_id, "status", old, self.get("annotations", ann_id))

    def reply(
        self,
        ann_id,
        *,
        expected_version,
        expected_ann_version,
        body,
        author_type="agent",
        author_id="agent",
        author_model=None,
        status=None,
        require_current=False,
        refs=None,
        reader=None,
        round_no=None,
    ):
        if not isinstance(body, str) or not body.strip():
            raise ResearchError(
                "USAGE_BAD_OPTION", "nonempty reply body required", exit_code=2
            )
        ann = self.get("annotations", ann_id)
        if require_current:
            self._doc(ann["doc_id"], expected_version)
        self._check(ann, expected_ann_version)
        if (
            ann["visibility"] != "published"
            or ann["version_sha256"] != expected_version
        ):
            raise conflict("reply target changed or is unpublished")
        row = dict(
            annotation_id=ann_id,
            refs_json=dump(refs or []),
            author_reader=reader,
            round_no=(
                round_no
                if round_no is not None
                else self.open_round_no(ann["topic_id"])
            ),
            body=body,
            author_type=author_type,
            author_id=author_id,
            author_model=author_model,
            target_version_sha256=expected_version,
            created_at=now_iso(),
        )
        cursor = self.insert("annotation_replies", row)
        self.event("reply", cursor.lastrowid, "reply", None, row)
        if author_type == "user" and ann["status"] == "answered":
            status = "open"
        if status:
            self.status(
                ann_id,
                expected_version=expected_ann_version,
                status=status,
                status_by=author_type,
            )
        else:
            new_rev = (
                self.next_user_rev() if author_type == "user" else ann["user_rev"]
            )
            self.conn.execute(
                "UPDATE annotations SET user_rev=?, "
                "version=version+1, updated_at=? WHERE id=?",
                (new_rev, now_iso(), ann_id),
            )
        return {**row, "reply_id": cursor.lastrowid}

    def ack(self, reader_id, ids, *, upto_rev=None):
        for ident in sorted(set(ids)):
            ann = self.get("annotations", ident)
            if ann["visibility"] != "published":
                raise conflict("cannot ack a draft")
            target_rev = (
                min(ann["user_rev"], int(upto_rev))
                if upto_rev is not None
                else ann["user_rev"]
            )
            self.conn.execute(
                "INSERT INTO reader_cursors VALUES (?,?,?,?) ON "
                "CONFLICT(reader_id,annotation_id) DO UPDATE SET "
                "acked_user_rev=MAX(reader_cursors.acked_user_rev,"
                "excluded.acked_user_rev),acked_at=excluded.acked_at",
                (reader_id, ident, target_rev, now_iso()),
            )
            self.event(
                "cursor",
                ident,
                "ack",
                None,
                {"reader": reader_id, "user_rev": target_rev},
            )

    def inbox(self, reader_id, *, include_all=False):
        items = []
        for ann in self.rows("annotations"):
            if ann["visibility"] != "published":
                continue
            replies = [
                r
                for r in self.rows("annotation_replies")
                if r["annotation_id"] == ann["id"]
            ]
            cursor = self.conn.execute(
                "SELECT * FROM reader_cursors WHERE reader_id=? AND annotation_id=?",
                (reader_id, ann["id"]),
            ).fetchone()
            awaiting = annotation_awaiting(ann, replies)
            if include_all or (
                awaiting == "agent"
                and (cursor is None or cursor["acked_user_rev"] < ann["user_rev"])
            ):
                items.append(
                    {
                        **ann,
                        "awaiting": awaiting,
                        "anchor": json.loads(ann["anchor_json"]),
                        "replies": replies,
                    }
                )
        return items

    def approve(
        self,
        round_id,
        *,
        summary,
        annotation_ids,
        approved_by,
        authorization=None,
        created_at=None,
        round_no=None,
    ):
        self.get("discussion_topics", round_id)
        if approved_by == "agent-for-user" and not (authorization or "").strip():
            raise ResearchError(
                "AUTHORIZATION_REQUIRED", "user authorization required", exit_code=2
            )
        for ident in annotation_ids:
            if self.get("annotations", ident)["topic_id"] != round_id:
                raise conflict("annotation belongs to another topic")
        n = (
            max(
                self.conn.execute(
                    "SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence "
                    "WHERE name='annotations'"
                ).fetchone()[0],
                self.conn.execute(
                    "SELECT COALESCE(MAX(number),0) FROM annotations"
                ).fetchone()[0],
            )
            + 1
        )
        at = created_at or now_iso()
        anchor = {}
        if annotation_ids:
            anchor["annotationIds"] = list(annotation_ids)
        if approved_by == "agent-for-user":
            if (summary or "").strip():
                anchor["summary"] = summary
            body_text = authorization
        else:
            body_text = summary
        row = dict(
            number=n,
            id=f"ANN-{n:04d}",
            topic_id=round_id,
            target="topic",
            round_no=(
                round_no
                if round_no is not None
                else self.open_round_no(round_id)
            ),
            kind="approval",
            origin="ui" if approved_by == "user" else "relayed",
            confirmation="n/a" if approved_by == "user" else "unconfirmed",
            body=body_text,
            visibility="published",
            status="open",
            user_rev=self.next_user_rev(),
            anchor_json=dump(anchor),
            author_type="user",
            author_id=approved_by,
            created_at=at,
            updated_at=at,
            published_at=at,
        )
        self.insert("annotations", row)
        self.event("annotation", row["id"], "approve", None, row)
        return row

    def edit_draft(self, ann_id, *, expected_version, body, anchor):
        old = self.get("annotations", ann_id)
        self._check(old, expected_version)
        if old["visibility"] != "draft":
            raise conflict("only drafts can be edited")
        self.conn.execute(
            "UPDATE annotations SET body=?,anchor_json=?,updated_at=?,"
            "version=version+1 WHERE id=?",
            (body, dump(anchor), now_iso(), ann_id),
        )
        if old.get("batch_id"):
            self.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (old["batch_id"],),
            )
        new = self.get("annotations", ann_id)
        self.event("annotation", ann_id, "edit-draft", old, new)
        return new

    def delete_draft(self, ann_id, *, expected_version):
        old = self.get("annotations", ann_id)
        self._check(old, expected_version)
        if old["visibility"] != "draft":
            raise conflict("only drafts can be deleted")
        self.conn.execute("DELETE FROM annotations WHERE id=?", (ann_id,))
        if old.get("batch_id"):
            self.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (old["batch_id"],),
            )
        self.event("annotation", ann_id, "delete-draft", old, None)


def _execute_schema(conn, sql):
    """Execute DDL without executescript's implicit transaction commit."""
    statement = ""
    for line in sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""


def _migrate_v1_to_v2(store):
    import re

    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with store.transaction():
            names = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name "
                    "NOT LIKE 'sqlite_%'"
                )
            ]
            old = {
                name: [dict(r) for r in conn.execute(f"SELECT * FROM {name}")]
                for name in names
            }
            for name in names:
                conn.execute(f"DROP TABLE {name}")
            _execute_schema(conn, SCHEMA_SQL.removesuffix(MAP_SCHEMA_SQL))
            for row in old["meta"]:
                store.meta_set(row["key"], row["value"])
            for row in old["discussion_rounds"]:
                row = dict(row)
                topic = row.pop("round_id")
                store.insert("discussion_topics", dict(row, topic_id=topic))
                store.insert(
                    "discussion_rounds",
                    dict(
                        topic_id=topic,
                        round_no=1,
                        mode="documents"
                        if any(d["round_id"] == topic for d in old["discussion_docs"])
                        else "terminal",
                        status="open",
                        opened_by="migration",
                        opened_at=row["created_at"],
                    ),
                )
            used = {}
            assigned = {}
            # Reserve all explicit prefixes before allocating unnumbered documents.
            for row in old["discussion_docs"]:
                match = re.match(r"(\d+)_", Path(row["file_key"]).name)
                if match:
                    used.setdefault(row["round_id"], set()).add(int(match[1]))
            for row in old["discussion_docs"]:
                row = dict(row)
                topic = row.pop("round_id")
                row.pop("report_seq")
                match = re.match(r"(\d+)_", Path(row["file_key"]).name)
                seq = int(match[1]) if match else 1
                taken = used.setdefault(topic, set())
                placed = assigned.setdefault(topic, set())
                if not match or seq in placed:
                    while seq in taken or seq in placed:
                        seq += 1
                taken.add(seq)
                placed.add(seq)
                store.insert(
                    "discussion_docs",
                    dict(
                        row,
                        topic_id=topic,
                        seq=seq,
                        round_no=1,
                        disk_sha256=row["current_sha256"],
                    ),
                )
            for table in (
                "doc_versions",
                "review_batches",
                "annotations",
                "annotation_replies",
            ):
                for row in old[table]:
                    row = dict(row)
                    if table == "annotations":
                        row.update(
                            topic_id=store.get("discussion_docs", row["doc_id"])[
                                "topic_id"
                            ],
                            origin="ui" if row["author_type"] == "user" else "agent",
                            user_rev=row["version"],
                            status_by="user"
                            if row["status"] in ("settled", "dismissed")
                            else row["author_type"],
                        )
                    store.insert(table, row)
            for row in old["round_approvals"]:
                store.approve(
                    row["round_id"],
                    summary=row["summary"],
                    annotation_ids=json.loads(row["annotation_ids_json"]),
                    approved_by=row["approved_by"],
                    authorization=row["authorization"],
                    created_at=row["created_at"],
                    round_no=1,
                )
            for row in old["reader_cursors"]:
                store.insert(
                    "reader_cursors",
                    dict(
                        reader_id=row["reader_id"],
                        annotation_id=row["annotation_id"],
                        acked_user_rev=row["acked_version"],
                        acked_at=row["acked_at"],
                    ),
                )
            # Preserve event sequence numbers before adding the migration event.
            conn.execute("DELETE FROM annotation_events")
            for row in old["annotation_events"]:
                store.insert("annotation_events", row)
            store.meta_set("schema_version", "2")
            store.event(
                "store",
                "schema",
                "migrate",
                {"schema_version": 1},
                {"schema_version": 2},
            )
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _migrate_v2_to_v3(store):
    with store.transaction():
        _execute_schema(store.conn, MAP_SCHEMA_SQL)
        store.meta_set("schema_version", "3")
        store.event(
            "store",
            "annotations",
            "migrate",
            {"schema_version": 2},
            {"schema_version": 3},
        )


@contextlib.contextmanager
def _raw_transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _columns(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate_v3_to_v4(store, *, record_event=True):
    """Additive, idempotent: new columns and tables; relax the document seq key.

    `discussion_docs` is rebuilt once to replace UNIQUE(topic_id, seq) by
    UNIQUE(topic_id, seq, sub_seq); every row and value is copied unchanged.
    """
    import re

    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with _raw_transaction(conn):
            if "sub_seq" not in _columns(conn, "discussion_docs"):
                conn.execute("DROP TABLE IF EXISTS discussion_docs_v4")
                _execute_schema(conn, DOCS_V4_SQL)
                old_cols = [
                    c for c in _columns(conn, "discussion_docs") if c != "sub_seq"
                ]
                cols = ",".join(sorted(old_cols))
                conn.execute(
                    f"INSERT INTO discussion_docs_v4 ({cols}) "
                    f"SELECT {cols} FROM discussion_docs"
                )
                conn.execute("DROP TABLE discussion_docs")
                conn.execute("ALTER TABLE discussion_docs_v4 RENAME TO discussion_docs")
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_one_summary_per_round "
                    "ON discussion_docs(topic_id, round_no) WHERE doc_kind='summary'"
                )
                for row in conn.execute(
                    "SELECT doc_id, file_key FROM discussion_docs"
                ).fetchall():
                    match = re.match(
                        r"\d+-(\d+)_", Path(row["file_key"]).name
                    )
                    if match:
                        conn.execute(
                            "UPDATE discussion_docs SET sub_seq=? WHERE doc_id=?",
                            (int(match[1]), row["doc_id"]),
                        )
            for table, column, declaration in V4_COLUMNS:
                if column not in _columns(conn, table):
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
                    )
            existing = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            statement = ""
            for line in V4_TABLES_SQL.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    name = re.search(r"CREATE TABLE (\w+)", statement)
                    if name and name[1] not in existing:
                        conn.execute(statement)
                    statement = ""
            conn.execute(
                "UPDATE annotations SET attribution='marked' WHERE attribution IS NULL "
                "AND origin='import'"
            )
            for row in conn.execute(
                "SELECT id, body FROM annotations WHERE attribution IS NULL "
                "AND origin='external_edit'"
            ).fetchall():
                marked = re.search(r"(?i)\bby\s*user\s*[:\uff1a]", row["body"] or "")
                conn.execute(
                    "UPDATE annotations SET attribution=? WHERE id=?",
                    ("marked" if marked else "assumed", row["id"]),
                )
            store.meta_set("schema_version", "4")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 3},
                    {"schema_version": 4},
                )
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def migrated_copy(store):
    """An in-memory copy of a read-only store, migrated to the current schema."""
    version = int(store.meta_get("schema_version") or 1)
    if version >= SCHEMA_VERSION:
        return store
    mem = AnnotationStore(
        sqlite3.connect(":memory:", isolation_level=None), Path(":memory:")
    )
    store.conn.backup(mem.conn)
    mem.source_path = store.path
    while version < SCHEMA_VERSION:
        MIGRATIONS[version](mem)
        version = int(mem.meta_get("schema_version") or version + 1)
    return mem


# Columns added by the v4 -> v5 step.
V5_COLUMNS = (
    # How a ruling relates to the one it acts on: withdrawal, correction or
    # reinstatement (`withdraws` names that ruling's target).
    ("ruling_meta", "relation", "TEXT"),
    # The topic in which a project-wide decision was raised (its round's topic).
    ("user_decisions", "raised_topic", "TEXT"),
)


def _migrate_v4_to_v5(store, *, record_event=True):
    """Additive and idempotent: two columns."""
    conn = store.conn
    with _raw_transaction(conn):
        for table, column, declaration in V5_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        conn.execute(
            "UPDATE user_decisions SET raised_topic=topic_id WHERE raised_topic IS NULL"
        )
        conn.execute(
            "UPDATE ruling_meta SET relation='withdrawal' WHERE relation IS NULL "
            "AND category='withdrawal'"
        )
        store.meta_set("schema_version", "5")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 4},
                {"schema_version": 5},
            )


# Columns added by the v5 -> v6 step.
V6_COLUMNS = (
    # The user's own attribution of an unmarked direct edit in the Web UI:
    # 'mine' (counts as words the user wrote) or 'not-mine'.
    ("annotations", "user_attributed", "TEXT"),
    # Where a ruling's basis words come from: relayed (terminal words relayed by
    # the agent), user-comment (a marked or user-attributed comment in a file)
    # or user-ui (typed in the Web UI).
    ("ruling_meta", "basis_source", "TEXT"),
)


def _migrate_v5_to_v6(store, *, record_event=True):
    """Additive and idempotent: two columns."""
    conn = store.conn
    with _raw_transaction(conn):
        for table, column, declaration in V6_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        conn.execute(
            "UPDATE ruling_meta SET basis_source='relayed' WHERE basis_source IS NULL "
            "AND origin='relayed'"
        )
        store.meta_set("schema_version", "6")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 5},
                {"schema_version": 6},
            )


# Tables added by the v6 -> v7 step: main decisions group methodology rulings.
# The statement is an agent's summary (`statement_by='agent'`) until the user
# edits it in the Web UI; it is never the user's words and never a basis.
V7_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS main_decisions(id TEXT PRIMARY KEY,
    number INTEGER NOT NULL UNIQUE,
    statement TEXT NOT NULL CHECK(length(trim(statement))>0),
    statement_by TEXT NOT NULL DEFAULT 'agent'
        CHECK(statement_by IN ('agent','user')),
    subject_id TEXT NOT NULL,
    settled_on TEXT NOT NULL,
    author TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS main_decision_members(target TEXT PRIMARY KEY,
    main_id TEXT NOT NULL REFERENCES main_decisions(id),
    ordinal INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS main_decision_members_main
    ON main_decision_members(main_id, ordinal);
"""


def _migrate_v6_to_v7(store, *, record_event=True):
    """Additive and idempotent: two tables for main decisions."""
    conn = store.conn
    with _raw_transaction(conn):
        for statement in V7_TABLES_SQL.split(";"):
            if statement.strip():
                conn.execute(statement)
        store.meta_set("schema_version", "7")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 6},
                {"schema_version": 7},
            )


# Added by the v7 -> v8 step: review by exception. A row in `review_flags`
# marks an item the agent recorded on the user's behalf (a ruling
# `decision:<scope>:<n>`, a relayed decision answer `dq:<id>`, relayed words
# `ANN-n`) as needing the user's review (`needs_review=1`), with `adds`: what
# the agent's wording adds beyond the user's quoted words. An item without a
# row, or with needs_review=0, is in force and not queued. `user_confirmations`
# records who confirmed: the user in the Web UI (`user`), or an agent on the
# user's explicit instruction (`agent-for-user`, `authorization` holds the
# user's words).
V8_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS review_flags(target TEXT PRIMARY KEY,
    needs_review INTEGER NOT NULL DEFAULT 0 CHECK(needs_review IN (0,1)),
    adds TEXT,
    flagged_at TEXT NOT NULL,
    flagged_by TEXT NOT NULL,
    cleared_at TEXT)
"""
V8_COLUMNS = (
    (
        "user_confirmations",
        "confirmed_by",
        "TEXT NOT NULL DEFAULT 'user' "
        "CHECK(confirmed_by IN ('user','agent-for-user'))",
    ),
    ("user_confirmations", "authorization", "TEXT"),
)


def _decision_rows_beside(store):
    """(scope, number, status, confirmed_by) of the decisions next to `store`.

    Read-only; None when the store is in memory without a source file, or the
    decision store is absent or unreadable.
    """
    source = getattr(store, "source_path", None) or store.path
    if not source or str(source) == ":memory:":
        return None
    path = Path(source).parent / "decisions.sqlite"
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            out = []
            for scope, table in (
                ("research", "decisions"),
                ("engineering", "engineering_decisions"),
            ):
                if table in tables:
                    out += [
                        (scope, int(n), status, by)
                        for n, status, by in conn.execute(
                            f"SELECT number, status, confirmed_by FROM {table}"
                        )
                    ]
            return out
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _migrate_v7_to_v8(store, *, record_event=True):
    """Additive and idempotent: `review_flags` and two confirmation columns.

    Every item that was in the confirmation queue before this step keeps
    needing review (`needs_review=1`): relayed words not yet confirmed or
    corrected, relayed decision answers not yet reviewed, and agent-worded
    rulings not yet reviewed (from `ruling_meta`, and from the decision store
    beside this one when it can be read). Items no longer in force may be
    flagged too; the queue shows only items in force.
    """
    conn = store.conn
    decisions = _decision_rows_beside(store)
    with _raw_transaction(conn):
        conn.execute(V8_TABLES_SQL)
        for table, column, declaration in V8_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        at = now_iso()
        settled = {r[0] for r in conn.execute("SELECT target FROM user_confirmations")}
        targets = {
            r[0]
            for r in conn.execute(
                "SELECT id FROM annotations WHERE origin='relayed' "
                "AND visibility='published' AND confirmation='unconfirmed'"
            )
        }
        targets |= {
            f"dq:{r[0]}"
            for r in conn.execute(
                "SELECT id FROM user_decisions WHERE status='answered' "
                "AND answered_by='relayed' AND answer_review='unreviewed'"
            )
        }
        targets |= {
            r[0]
            for r in conn.execute(
                "SELECT target FROM ruling_meta WHERE origin='relayed'"
            )
        }
        if decisions is not None:
            targets |= {
                f"decision:{scope}:{number}"
                for scope, number, status, by in decisions
                if status == "confirmed" and by == "agent-for-user"
            }
        for target in sorted(targets - settled):
            conn.execute(
                "INSERT OR IGNORE INTO review_flags(target, needs_review, adds, "
                "flagged_at, flagged_by) VALUES(?,1,NULL,?,'migration')",
                (target, at),
            )
        store.meta_set("schema_version", "8")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 7},
                {"schema_version": 8},
            )


# Added by the v8 -> v9 step: the end of an agent turn on the page.
# `decision_thread`: entries under a user decision (`DQ-n`) that are not
# feedback items: an agent's reply posted under the decision, and the user's
# previous answer kept when an agent reopens a decision whose answer was really
# a question (`previous-answer`, `answer_json` holds the answer as it stood).
# A user's ask-back on an open decision is an ordinary feedback item whose
# target is `dq:DQ-n`. `discussion_briefs`: what an agent found in one turn
# (`BR-n`), with the documents published in the round since the previous
# brief, the open decisions and the items to confirm at that moment, and
# `event_seq`, the store's event counter when it was written (what happened
# after it is newer). `annotations.handled_at` / `handled_by`: the user marked
# the item as handled in the Web UI; it then waits for nobody.
V9_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS decision_thread(number INTEGER PRIMARY KEY,
    decision_id TEXT NOT NULL,
    topic_id TEXT,
    entry_kind TEXT NOT NULL CHECK(entry_kind IN ('reply','previous-answer')),
    author_type TEXT NOT NULL CHECK(author_type IN ('user','agent')),
    body TEXT NOT NULL CHECK(length(trim(body))>0),
    refs_json TEXT NOT NULL DEFAULT '[]',
    answer_json TEXT,
    reason TEXT,
    author_model TEXT,
    author_reader TEXT,
    round_no INTEGER,
    event_seq INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS decision_thread_decision
    ON decision_thread(decision_id, number)""",
    """CREATE TRIGGER IF NOT EXISTS decision_thread_immutable
BEFORE UPDATE ON decision_thread
BEGIN
    SELECT RAISE(ABORT, 'decision thread entries are immutable');
END""",
    """CREATE TABLE IF NOT EXISTS discussion_briefs(number INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    topic_id TEXT NOT NULL,
    round_no INTEGER,
    body TEXT NOT NULL CHECK(length(trim(body))>0),
    author_model TEXT,
    author_reader TEXT,
    documents_json TEXT NOT NULL DEFAULT '[]',
    open_decisions_json TEXT NOT NULL DEFAULT '[]',
    to_confirm_json TEXT NOT NULL DEFAULT '[]',
    event_seq INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL)""",
    """CREATE TRIGGER IF NOT EXISTS discussion_briefs_immutable
BEFORE UPDATE ON discussion_briefs
BEGIN
    SELECT RAISE(ABORT, 'briefs are immutable');
END""",
)
V9_COLUMNS = (
    ("annotations", "handled_at", "TEXT"),
    ("annotations", "handled_by", "TEXT"),
)


def _migrate_v8_to_v9(store, *, record_event=True):
    """Additive and idempotent: two tables and two annotation columns."""
    conn = store.conn
    with _raw_transaction(conn):
        for statement in V9_STATEMENTS:
            conn.execute(statement)
        for table, column, declaration in V9_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        store.meta_set("schema_version", "9")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 8},
                {"schema_version": 9},
            )


def _migrate_v9_to_v10(store, *, record_event=True):
    """Add the per-topic algorithm diagram store."""
    with _raw_transaction(store.conn):
        store.conn.execute(
            """CREATE TABLE IF NOT EXISTS discussion_diagrams (
                diagram_id TEXT PRIMARY KEY,
                topic_id TEXT NOT NULL REFERENCES discussion_topics(topic_id),
                slug TEXT NOT NULL,
                title TEXT NOT NULL,
                mermaid TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                round_no INTEGER,
                version INTEGER NOT NULL DEFAULT 1,
                updated_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                archived_at TEXT,
                UNIQUE(topic_id, slug)
            )"""
        )
        store.meta_set("schema_version", "10")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 9},
                {"schema_version": 10},
            )


def _migrate_v10_to_v11(store, *, record_event=True):
    """Add explicit missing input/output explanations, preserving existing maps."""
    with _raw_transaction(store.conn):
        for column in ("missing_upstream", "missing_downstream"):
            if column not in _columns(store.conn, "map_nodes"):
                store.conn.execute(
                    f"ALTER TABLE map_nodes ADD COLUMN {column} "
                    "TEXT NOT NULL DEFAULT ''"
                )
        store.meta_set("schema_version", "11")
        if record_event:
            store.event(
                "store", "annotations", "migrate",
                {"schema_version": 10}, {"schema_version": 11},
            )


# Added by the v11 -> v12 step. `user_decisions.summary`: one line naming the
# decision, listed in the Undecided panel (NULL for decisions written before).
# `glossary_terms`: the terms of a project (`topic_id` NULL) or of a topic,
# `TERM-n`. An agent proposes (`proposed`); a term is `agreed` by the user in
# the Web UI (`agreed_by='user'`) or on the user's words cited as basis
# (`agreed_by` = the basis source, `basis_id`/`basis_quote` hold them);
# `retired` ends it. One live (not retired) entry per term per scope, compared
# case-insensitively (`term_key`). `glossary_cursors`: what each reader has
# acknowledged of the user's glossary actions (`user_rev`).
# `review_delegation`: the project's delegated-confirmation setting, one row per
# change (the latest row holds; no row is off). Set by the user in the Web UI
# (`set_by='user-ui'`) or by an agent on the user's words (`agent-for-user`,
# `words` holds them). While it is on, an item that would enter the user's
# review queue is recorded in `review_flags` with `needs_review=0`,
# `delegated_at` and `delegation` (the setting row): confirmed for the user by
# the agent under the standing permission, kept with its `adds` note.
V12_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS glossary_terms(number INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    topic_id TEXT,
    term TEXT NOT NULL CHECK(length(trim(term))>0),
    term_key TEXT NOT NULL,
    definition TEXT NOT NULL CHECK(length(trim(definition))>0),
    aliases_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK(status IN ('proposed','agreed','retired')),
    proposed_by TEXT NOT NULL,
    agreed_by TEXT CHECK(agreed_by IS NULL OR agreed_by IN
        ('user','relayed','user-comment','user-ui')),
    basis_id TEXT,
    basis_quote TEXT,
    retired_reason TEXT,
    round_no INTEGER,
    user_rev INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    agreed_at TEXT,
    retired_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK(status!='agreed' OR (agreed_by IS NOT NULL AND
        (agreed_by='user' OR basis_id IS NOT NULL))))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS glossary_live_term
    ON glossary_terms(COALESCE(topic_id, ''), term_key) WHERE status!='retired'""",
    """CREATE TABLE IF NOT EXISTS glossary_cursors(reader_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    acked_rev INTEGER NOT NULL,
    acked_at TEXT NOT NULL,
    PRIMARY KEY(reader_id, term_id))""",
    """CREATE TABLE IF NOT EXISTS review_delegation(number INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    set_by TEXT NOT NULL CHECK(set_by IN ('user-ui','agent-for-user')),
    words TEXT,
    at TEXT NOT NULL,
    CHECK(set_by='user-ui' OR length(trim(COALESCE(words,'')))>0))""",
)
V12_COLUMNS = (
    ("review_flags", "delegated_at", "TEXT"),
    ("review_flags", "delegation", "INTEGER"),
)


def _migrate_v11_to_v12(store, *, record_event=True):
    """Additive and idempotent: a decision summary column, the glossary tables,
    the delegated-confirmation setting and its two `review_flags` columns."""
    conn = store.conn
    with _raw_transaction(conn):
        if "summary" not in _columns(conn, "user_decisions"):
            conn.execute("ALTER TABLE user_decisions ADD COLUMN summary TEXT")
        for statement in V12_STATEMENTS:
            conn.execute(statement)
        for table, column, declaration in V12_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        store.meta_set("schema_version", "12")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 11},
                {"schema_version": 12},
            )


def drain_migration_notices():
    notices = list(MIGRATION_NOTICES)
    MIGRATION_NOTICES.clear()
    return notices


MIGRATIONS = {
    1: _migrate_v1_to_v2,
    2: _migrate_v2_to_v3,
    3: _migrate_v3_to_v4,
    4: _migrate_v4_to_v5,
    5: _migrate_v5_to_v6,
    6: _migrate_v6_to_v7,
    7: _migrate_v7_to_v8,
    8: _migrate_v8_to_v9,
    9: _migrate_v9_to_v10,
    10: _migrate_v10_to_v11,
    11: _migrate_v11_to_v12,
}

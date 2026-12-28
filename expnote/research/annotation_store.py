"""Per-project discussion truth, immutable versions and published feedback.

Methods participate in the caller's transaction; use transaction() to commit a
logical operation together with its events. Read services can use read_store().
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from expnote.db import now_iso
from expnote.research import agent_products, attachments, doc_ids, writing_rules
from expnote.research.doc_kinds import RETIRED_DOC_KINDS
from expnote.research.errors import ResearchError
from expnote.research.methodology_names import KIND_NAMES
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

SCHEMA_VERSION = 31
# What an annotation's category asks of the agent: `read` (the agent reads it),
# `dispatch` (its body is work for the agent), `revise` (revise the document),
# `note` (the user's own note, nothing is asked).
ANNOTATION_CATEGORIES = ("read", "dispatch", "revise", "note")
DEFAULT_ANNOTATION_CATEGORY = "read"
# The reader's chosen intent for an annotation (workflow v2): ordinary
# feedback, a question for the agent, a revision, or research. Nullable:
# a row written before v18 (or with no choice made) carries no intent, and
# `note` is not an intent -- it stays the `category='note'` record-only
# routing.
ANNOTATION_INTENTS = ("comment", "question", "revision", "research")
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
    "doc_version_amends",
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
    "counters",
    "annotation_outcomes",
    "annotation_reads",
    "doc_id_aliases",
)
KEYS = dict(
    zip(
        TABLES,
        (
            "topic_id",
            "topic_id",
            "doc_id",
            "version_seq",
            "doc_id, version_seq, rev",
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
            "name",
            "seq",
            "annotation_id",
            "old_id",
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


def check_annotation_category(category):
    """A category name from `ANNOTATION_CATEGORIES`; None reads as the
    default (`read`). An unknown name is ANNOTATION_CATEGORY_UNKNOWN."""
    if category is None:
        return DEFAULT_ANNOTATION_CATEGORY
    if category not in ANNOTATION_CATEGORIES:
        raise ResearchError(
            "ANNOTATION_CATEGORY_UNKNOWN",
            f"category is one of {', '.join(ANNOTATION_CATEGORIES)}, not "
            f"{category!r}",
            exit_code=2,
            remediation="pick the category that says what the annotation asks "
            "of the agent: read, dispatch, revise or note",
        )
    return category


def check_annotation_intent(intent):
    """An intent name from `ANNOTATION_INTENTS`; None stays None (no intent
    chosen -- legacy rows and rows whose reader never picked one). An unknown
    name is ANNOTATION_INTENT_UNKNOWN. `note` is never an intent: record-only
    is `category='note'`."""
    if intent is None:
        return None
    if intent not in ANNOTATION_INTENTS:
        raise ResearchError(
            "ANNOTATION_INTENT_UNKNOWN",
            f"intent is one of {', '.join(ANNOTATION_INTENTS)}, not "
            f"{intent!r}",
            exit_code=2,
            remediation="pick the intent that says what the annotation is for: "
            "comment, question, revision or research (a record-only note is "
            "category=note, not an intent)",
        )
    return intent


def review_pending(ann):
    """Whether `ann` is one of the user's saved annotations on a methodology
    document that has not been handed over with "Review complete": agents may
    read and reply to it, but the document is not revised for it. Notes, asks
    (already a request) and closed threads are never pending."""
    return bool(
        ann.get("visibility") == "published"
        and ann.get("topic_id")
        and ann.get("doc_id")
        and not ann.get("batch_id")
        and not ann.get("ask")
        and ann.get("author_type") == "user"
        and ann.get("origin") == "ui"
        and ann.get("kind") == "comment"
        and (ann.get("category") or "read") != "note"
        and ann.get("status") not in ("settled", "dismissed")
        and ann.get("confirmation") != "corrected"
        and not ann.get("handled_at")
    )


def user_editable(store, ann, replies):
    """Whether the user may still edit or delete `ann`: their own page
    annotation, one message only, not handed over (a draft batch is not)."""
    if (
        ann.get("author_type") != "user"
        or ann.get("origin") != "ui"
        or ann.get("kind") != "comment"
        or (ann.get("target") or "doc") != "doc"
        or ann.get("confirmation") == "corrected"
        or ann.get("decision_number") is not None
        or replies
    ):
        return False
    if not ann.get("batch_id"):
        return True
    return store.get("review_batches", ann["batch_id"])["status"] == "draft"


def _closed(ann):
    """Whether the thread is out of everyone's queue: unpublished, settled,
    dismissed, corrected, or marked as handled by the user."""
    return bool(
        ann.get("visibility") != "published"
        or ann.get("status") in ("settled", "dismissed")
        or ann.get("confirmation") == "corrected"
        or ann.get("handled_at")
    )


def replies_by_annotation(store, annotation_ids):
    """The replies of `annotation_ids`, grouped by annotation id, from one
    query (in the order they were written). Payloads built from many
    annotations load them once instead of once per row."""
    ids = [ident for ident in dict.fromkeys(annotation_ids) if ident]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    grouped: dict[str, list] = {}
    for reply in store.conn.execute(
        f"SELECT * FROM annotation_replies WHERE annotation_id IN ({marks}) "
        "ORDER BY rowid",
        ids,
    ):
        row = dict(reply)
        grouped.setdefault(row["annotation_id"], []).append(row)
    return grouped


def annotation_awaiting(ann, replies):
    """Single source of truth for whether an annotation owes agent or user action."""
    if _closed(ann):
        return None
    if review_pending(ann):
        # Nothing is owed until the user hands it over; a thread waits on
        # whoever did not write the last message.
        if not replies:
            return None
        return "user" if replies[-1]["author_type"] == "agent" else "agent"
    if ann.get("status") == "answered" and not (
        replies and replies[-1]["author_type"] == "user"
    ):
        # Delivered: nobody owes a move. The user's own message still goes to
        # the agent (the answer to an agent's question is sent as answered).
        return None
    if replies:
        last = replies[-1]["author_type"]
        if last == "agent":
            # A user's request stays the agent's until answered; a thread an
            # agent opened asks nothing of anyone, so it goes back to the user.
            if (
                ann.get("author_type") != "agent"
                and ann.get("status_by") == "user"
                and ann.get("status") in ("open", "needs_research")
            ):
                return "agent"
            return "user"
        return "agent"
    return "user" if ann.get("author_type") == "agent" else "agent"


def awaiting_agents(ann, replies):
    """The agent products that owe a message in this thread (`["*"]`: any
    agent; `[]`: none). Each agent keeps its own turn:

    * a user message asks the products it mentions, else every product that
      has written in the thread, else any agent;
    * a product's reply ends its own turn (a reply of an unknown product ends
      them all) and adds the other products it mentions.
    """
    # A delivery with no reply leaves no message to answer. An answered thread
    # with replies is still read through: an agent's `@codex` hands it on.
    # A not-handed-over item with no reply owes nothing but agents may discuss
    # it, so its turn is computed like any user message.
    if _closed(ann) or (
        not replies and ann.get("status") == "answered" and not review_pending(ann)
    ):
        return []
    seen: set[str] = set()
    pending: set[str] = set()
    for message in (ann, *replies):
        body = message.get("body")
        if message.get("author_type") == "user":
            pending = set(agent_products.mentions(body, seen)) or set(seen) or {"*"}
            continue
        product = agent_products.product_of(message)
        if product is None:
            pending = set()
        else:
            seen.add(product)
            pending -= {product, "*"}
        pending |= set(agent_products.mentions(body, seen)) - {product}
    return sorted(pending)


def _acting_product(author_type, given):
    if author_type != "agent":
        return None
    return given or agent_products.current()


BASIS_TRIGGER_SQL = """
CREATE TRIGGER annotations_agent_settle_requires_basis BEFORE
UPDATE OF status, status_by, status_basis ON annotations
WHEN NEW.status IN ('settled','dismissed') AND NEW.status_by='agent' AND
(NEW.status_basis IS NULL OR NOT EXISTS (SELECT 1 FROM annotations
b WHERE b.id=NEW.status_basis AND (
(NEW.topic_id IS NOT NULL AND b.topic_id=NEW.topic_id)
OR (NEW.topic_id IS NULL AND b.scope_kind=NEW.scope_kind AND b.scope_id=NEW.scope_id))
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
b WHERE b.id=NEW.status_basis AND (
(NEW.topic_id IS NOT NULL AND b.topic_id=NEW.topic_id)
OR (NEW.topic_id IS NULL AND b.scope_kind=NEW.scope_kind AND b.scope_id=NEW.scope_id))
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


def _decisions_committed(decisions_file: Path, tx_id: str) -> bool:
    """Whether `decisions.sqlite` holds the commit marker `tx_id`.

    Fails closed: a store that cannot be read raises, and the caller keeps the
    recovery marker and the backup, because restoring the annotations backup
    would undo a commit that may have landed.
    """
    conn = sqlite3.connect(
        f"file:{decisions_file}?mode=ro",
        uri=True,
        timeout=BUSY_TIMEOUT_SECONDS,
    )
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key='last_two_store_tx'"
        ).fetchone()
    finally:
        conn.close()
    return bool(row and row[0] == tx_id)


def recover_two_store(state_dir: Path) -> None:
    """Resolve an interrupted two-store commit left behind by a process crash.

    The pre-adopt annotations backup is restored only once reading
    `decisions.sqlite` proves its transaction did not commit. A read that
    fails (a lock, a transient IO error) proves nothing, so both the recovery
    marker and the backup stay where they are and the error is raised.
    """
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
        if tx_id:
            if not decisions_file.is_file():
                raise ResearchError(
                    "RECOVERY_UNPROVEN",
                    "a two-store commit was interrupted and its decisions store "
                    "is gone, so whether it committed cannot be read",
                    exit_code=5,
                    remediation="restore the decisions store from the backup make "
                    "adopt wrote, then open the project again; the recovery "
                    "marker and its backup are kept",
                    details={"decisionsPath": str(decisions_file)},
                )
            committed = _decisions_committed(decisions_file, tx_id)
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
        try:
            _write_marker(
                marker,
                {
                    "tx_id": tx_id,
                    "store_path": str(store.path),
                    "backup_path": str(backup_path),
                    "decisions_path": str(decisions.path),
                },
            )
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


def _backup_version(path: Path):
    """The schema version recorded in a backup file, or None if unreadable."""
    try:
        conn = sqlite3.connect(
            f"{Path(path).absolute().as_uri()}?mode=ro", uri=True, timeout=5
        )
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
        finally:
            conn.close()
    except (sqlite3.Error, UnicodeDecodeError):
        return None  # damaged pages can fail as text decoding, not as SQLite
    try:
        return int(row[0]) if row else None
    except (TypeError, ValueError):
        return None


def _backup_intact(path: Path) -> bool:
    """Whether a backup file passes SQLite's own consistency check."""
    try:
        conn = sqlite3.connect(
            f"{Path(path).absolute().as_uri()}?mode=ro", uri=True, timeout=5
        )
        try:
            rows = conn.execute("PRAGMA quick_check").fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, UnicodeDecodeError):
        return False
    return len(rows) == 1 and rows[0][0] == "ok"


def _write_backup(store, version):
    """Copy the store to `<store>.v<version>.bak` before migrating from `version`.

    Returns `(backup path, written)`, or None when the copy shows the store
    already past `version` (another process migrated it meanwhile; the copy is
    discarded). A backup already holding `version` is kept (`written` False),
    so a later open never replaces it with a copy of a store another process
    has changed since.
    """
    backup_path = Path(f"{store.path}.v{version}.bak")
    tmp = Path(f"{backup_path}.{os.getpid()}-{threading.get_ident()}.tmp")
    store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    tmp.unlink(missing_ok=True)
    try:
        backup = sqlite3.connect(tmp)
        try:
            store.conn.backup(backup)
            # A rollback-journal backup leaves no -wal/-shm beside it.
            backup.execute("PRAGMA journal_mode=DELETE")
            row = backup.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
        finally:
            backup.close()
        if int(row[0] if row else 1) != version:
            return None
        try:
            os.link(tmp, backup_path)
        except OSError:
            if not backup_path.exists():
                os.replace(tmp, backup_path)
            elif _backup_version(backup_path) == version and _backup_intact(
                backup_path
            ):
                return backup_path, False
            else:
                # An existing file that cannot be read as this version may be the
                # only good copy: keep it and stop before the migration changes
                # the store.
                raise ResearchError(
                    "STORE_BACKUP_UNVERIFIED",
                    f"{backup_path} exists but cannot be verified as a schema "
                    f"v{version} backup; it was left untouched and the store was "
                    "not migrated. Move it aside after checking it, then retry.",
                    exit_code=6,
                ) from None
        return backup_path, True
    finally:
        tmp.unlink(missing_ok=True)


def _old_columns(table, row):
    """A row of an old table as a dict, without the columns the v13 step added.

    `rows()` and `get()` feed the existing payloads and the JSONL backup; the
    v13 columns point into `user_words`, which neither carries. Read them with
    SQL.
    """
    row = dict(row)
    for name, column, _ in V13_COLUMNS:
        if name == table:
            row.pop(column, None)
    return row


def _open_snapshot(stack, path, *, immutable=False):
    uri = f"{path.as_uri()}?mode=ro" + ("&immutable=1" if immutable else "")
    conn = stack.enter_context(
        contextlib.closing(
            sqlite3.connect(
                uri, uri=True, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None
            )
        )
    )
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
    return conn


def _file_state(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"{path.name} is not a regular file")
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _open_readonly_snapshot(stack, path):
    files = (path, Path(f"{path}-wal"), Path(f"{path}-shm"))
    before = tuple(_file_state(file) for file in files)
    wal_state = before[1]
    if wal_state is not None and wal_state[1] > 0:
        # Immutable opens ignore WAL frames. A private copy lets SQLite read
        # them and rebuild the WAL index if needed.
        directory = Path(stack.enter_context(TemporaryDirectory()))
        for file, state in zip(files, before, strict=True):
            if state is not None:
                shutil.copyfile(file, directory / file.name)
        conn = _open_snapshot(stack, directory / path.name)
    else:
        conn = _open_snapshot(stack, path, immutable=True)
    if before != tuple(_file_state(file) for file in files):
        raise OSError("the methodology store changed while opening its snapshot")
    return conn


def _unreadable_store_error(error):
    return ResearchError(
        "LOOP.PLAN_STORE_UNREADABLE",
        f"cannot read the methodology store: {error}",
        exit_code=5,
        remediation="make annotations.sqlite and its SQLite sidecars readable, "
        "or checkpoint the store from a writable directory and retry",
    )


@contextlib.contextmanager
def readonly_snapshot(path):
    """Read an existing SQLite store, including committed WAL frames."""
    with contextlib.ExitStack() as stack:
        try:
            conn = None
            if _file_state(path) is not None:
                try:
                    with contextlib.ExitStack() as direct:
                        conn = _open_snapshot(direct, path)
                        stack.enter_context(direct.pop_all())
                except sqlite3.OperationalError as error:
                    name = getattr(error, "sqlite_errorname", "")
                    if not (_read_only(error) or name.startswith("SQLITE_CANTOPEN")):
                        raise
                    conn = _open_readonly_snapshot(stack, path)
        except (OSError, sqlite3.Error) as error:
            raise _unreadable_store_error(error) from error
        try:
            yield conn
        except sqlite3.Error as error:
            raise _unreadable_store_error(error) from error


OVERVIEW_KINDS = ("plan", "evidence", "result", "analysis")
# A Runs workspace document: registered only in that workspace's own sidecar.
RUNS_DOC_KIND = "runs_doc"


class AnnotationStore:
    # True on an in-memory copy that `migrated_copy` moved past schema 13: its
    # `plan_exemptions` table was created empty, not seeded.
    exemptions_unseeded = False

    def __init__(self, conn, path, *, actor="cli"):
        self.conn, self.path = conn, path
        self.actor = actor or "cli"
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
        _migrate_v12_to_v13(store, record_event=False)
        _migrate_v13_to_v14(store, record_event=False)
        _migrate_v14_to_v15(store, record_event=False)
        _migrate_v15_to_v16(store, record_event=False)
        _migrate_v16_to_v17(store, record_event=False)
        _migrate_v17_to_v18(store, record_event=False)
        _migrate_v18_to_v19(store, record_event=False)
        _migrate_v19_to_v20(store, record_event=False)
        _migrate_v20_to_v21(store, record_event=False)
        _migrate_v21_to_v22(store, record_event=False)
        _migrate_v22_to_v23(store, record_event=False)
        _migrate_v23_to_v24(store, record_event=False)
        _migrate_v24_to_v25(store, record_event=False)
        _migrate_v25_to_v26(store, record_event=False)
        _migrate_v26_to_v27(store, record_event=False)
        _migrate_v27_to_v28(store, record_event=False)
        _migrate_v28_to_v29(store, record_event=False)
        _migrate_v29_to_v30(store, record_event=False)
        _migrate_v30_to_v31(store, record_event=False)
        return store

    @classmethod
    def open(cls, project_id, *, seed_plan_exemptions=True, actor="cli"):
        path = store_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        recover_two_store(path.parent)
        return cls._open_file(
            path, seed_plan_exemptions=seed_plan_exemptions, actor=actor
        )

    @classmethod
    def open_at(cls, path, *, actor="cli"):
        """The store file at `path`, created and migrated like a project's.

        Used for a workspace-local `<workspace_dir>/annotations.sqlite` (the
        sidecar of a Runs document's annotations). It never touches a
        project's store, and `expnote.sqlite` is not changed."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # An interrupted workspace two-store commit (the sidecar and
        # `expnote.sqlite`, see `runs_docs.edit_doc`) is settled before a write.
        recover_two_store(path.parent)
        return cls._open_file(path, seed_plan_exemptions=False, actor=actor)

    @classmethod
    def open_at_readonly(cls, path):
        """A read-only store at `path`, or None when no file exists there.

        Never creates, migrates or recovers anything: a store older than the
        current schema is read through an in-memory migrated copy."""
        path = Path(path)
        if not path.is_file():
            return None
        conn = sqlite3.connect(
            f"{path.absolute().as_uri()}?mode=ro",
            uri=True,
            timeout=BUSY_TIMEOUT_SECONDS,
            isolation_level=None,
        )
        store = cls(conn, path)
        try:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='meta'"
            ).fetchone():
                conn.close()
                return None
            return migrated_copy(store)
        except sqlite3.Error:
            conn.close()
            return None

    @classmethod
    def _open_file(cls, path, *, seed_plan_exemptions=True, actor="cli"):
        store = cls(
            sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None),
            path,
            actor=actor,
        )
        try:
            _enable_wal(store.conn)
        except sqlite3.OperationalError as error:
            # A store this process may only read keeps the journal mode it has.
            if not _read_only(error):
                raise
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
            _migrate_v12_to_v13(store, record_event=False)
            _migrate_v13_to_v14(
                store, record_event=False, seed_exemptions=seed_plan_exemptions
            )
            _migrate_v14_to_v15(store, record_event=False)
            _migrate_v15_to_v16(store, record_event=False)
            _migrate_v16_to_v17(store, record_event=False)
            _migrate_v17_to_v18(store, record_event=False)
            _migrate_v18_to_v19(store, record_event=False)
            _migrate_v19_to_v20(store, record_event=False)
            _migrate_v20_to_v21(store, record_event=False)
            _migrate_v21_to_v22(store, record_event=False)
            _migrate_v22_to_v23(store, record_event=False)
            _migrate_v23_to_v24(store, record_event=False)
            _migrate_v24_to_v25(store, record_event=False)
            _migrate_v25_to_v26(store, record_event=False)
            _migrate_v26_to_v27(store, record_event=False)
            _migrate_v27_to_v28(store, record_event=False)
            _migrate_v28_to_v29(store, record_event=False)
            _migrate_v29_to_v30(store, record_event=False)
            _migrate_v30_to_v31(store, record_event=False)
        store.migrated = False
        version = int(store.meta_get("schema_version") or 1)
        while version < SCHEMA_VERSION:
            backup = _write_backup(store, version)
            if backup is not None:
                backup_path, written = backup
                at = len(MIGRATION_NOTICES)
                # A step returns False when, under its write lock, it finds
                # the store migrated by another process: no notice then.
                if version == 13:
                    migrated = _migrate_v13_to_v14(
                        store, seed_exemptions=seed_plan_exemptions
                    )
                else:
                    migrated = MIGRATIONS[version](store)
                if migrated is not False:
                    MIGRATION_NOTICES.insert(
                        at,
                        {
                            "code": "STORE_MIGRATED",
                            "message": (
                                f"discussion store migrated from schema {version}; "
                                + (
                                    f"backup written to {backup_path}"
                                    if written
                                    else f"backup kept at {backup_path}"
                                )
                            ),
                        },
                    )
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
        need_update_trig = trig and (
            "UPDATE OF status, status_by, status_basis" not in (trig[0] or "")
            or "b.scope_kind=NEW.scope_kind" not in (trig[0] or "")
        )
        need_insert_trig = (
            not insert_trig
            or "NEW.status_basis=NEW.id" not in (insert_trig[0] or "")
            or "b.scope_kind=NEW.scope_kind" not in (insert_trig[0] or "")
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
        _ensure_guards(store)
        _backfill_scopes_at_open(store)
        backfill_doc_texts(store)
        mark_instructions_since(store)
        return store

    @classmethod
    @contextlib.contextmanager
    def read_snapshot(cls, project_id):
        path = store_path(project_id)
        recover_two_store(path.parent)
        with readonly_snapshot(path) as conn:
            if conn is None:
                with cls.memory() as store:
                    yield store
            else:
                yield cls(conn, path)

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
            _old_columns(table, r)
            for r in self.conn.execute(f"SELECT * FROM {table} ORDER BY {KEYS[table]}")
        ]

    def get(self, table, ident):
        if table not in TABLES:
            raise ValueError(table)
        row = self.conn.execute(
            f"SELECT * FROM {table} WHERE {KEYS[table]}=?", (ident,)
        ).fetchone()
        if row is None and table == "discussion_docs":
            # A replaced id or a supplement's `<parent>/S<nn>` form.
            current = doc_ids.current_id(self.conn, ident)
            if current is not None:
                return self.get(table, current)
        if row is None:
            raise ResearchError(
                "ADDRESS_NOT_FOUND", f"no {table}: {ident}", exit_code=3
            )
        return _old_columns(table, row)

    def insert(self, table, values):
        if table not in TABLES:
            raise ValueError(table)
        columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        if table == "annotations":
            self._fill_annotation_scope(values, columns)
            for column in ("category", "ask", "intent"):
                if column not in columns:
                    # A pre-v16/v17/v18 schema has no category/ask/intent; the
                    # step adds it with its default, so a stored legacy row
                    # needs none.
                    values.pop(column, None)
        if "author_product" not in columns:
            values.pop("author_product", None)
        if table == "annotations" and "anchor_rev" not in columns:
            values.pop("anchor_rev", None)
        if not set(values) <= columns:
            raise ValueError("unknown columns")
        return self.conn.execute(
            f"INSERT INTO {table} ({','.join(values)}) VALUES "
            f"({','.join('?' for _ in values)})",
            tuple(values.values()),
        )

    def _fill_annotation_scope(self, row, columns):
        """Fill a v15 annotation row that arrives without scope fields.

        This is the single choke point every writer (converted or not)
        passes through: a row missing scope_kind/scope_id/local_no gets
        its scope derived from doc_id/topic_id and its local number
        reserved from `counters`, mutating the caller's dict. A caller
        that already reserved (add_annotation/ingest/approve, the
        restore normaliser) passes complete fields and is untouched.
        On a pre-v15 schema (no scope columns, no counters) this is a
        no-op, so the legacy migrations that insert through here keep
        working.
        """
        if not {"scope_kind", "scope_id", "local_no"} <= columns:
            return
        tables = {
            r[0]
            for r in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "counters" not in tables:
            return
        if (
            row.get("scope_kind")
            and row.get("scope_id")
            and row.get("local_no") is not None
        ):
            return
        doc_id, topic_id = row.get("doc_id"), row.get("topic_id")
        kind, ident = row.get("scope_kind"), row.get("scope_id")
        if not kind:
            if row.get("target", "doc") == "doc" and doc_id:
                kind, ident = "doc", ident or doc_id
            elif topic_id:
                kind, ident = "topic", ident or topic_id
            elif doc_id:
                kind, ident = "doc", ident or doc_id
            else:
                raise ValueError("annotation row needs doc_id or topic_id")
        if not ident:
            ident = doc_id if kind == "doc" else topic_id
        row["scope_kind"], row["scope_id"] = kind, ident
        if row.get("local_no") is None:
            reserved = self.reserve_annotation(kind, ident)
            row["local_no"] = reserved["local_no"]
            if row.get("number") is None:
                row["number"] = reserved["number"]
            if not row.get("id"):
                row["id"] = reserved["id"]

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
        disk_sha256="",
        **provenance,
    ):
        """A new document whose first version is `sha256`. `disk_sha256` is
        what expnote last wrote at `file_key` (empty: nothing yet); only an
        export of the document changes it."""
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
            disk_sha256=disk_sha256,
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

    def add_version(
        self, doc_id, *, expected_version, sha256,
        inherit_supplements=True, **provenance,
    ):
        """The document's next version. `disk_sha256` is left as it is: it
        changes only when the document is exported."""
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
            "version": old["version"] + 1,
            "updated_at": now_iso(),
        }
        self.conn.execute(
            "UPDATE discussion_docs SET current_sha256=?, "
            "current_version_seq=?,version=?,updated_at=? WHERE doc_id=?",
            (
                sha256,
                new["current_version_seq"],
                new["version"],
                new["updated_at"],
                doc_id,
            ),
        )
        self._version(new, sha256, expected_version, **provenance)
        # All revision paths inherit the exact pins unless the publisher
        # supplies its own complete list in the same transaction.
        if inherit_supplements:
            from expnote.research import doc_supplements

            doc_supplements.inherit(
                self, doc_id, old["current_version_seq"], new["current_version_seq"]
            )
        self.event("doc", doc_id, "rewrite", old, new)
        return new

    def _doc(self, doc_id, sha, *, allow_historical=False):
        doc = self.get("discussion_docs", doc_id)
        if doc["current_sha256"] != sha:
            # A text of an earlier version, or an earlier revision of an
            # amended one (the current version first).
            historical = (
                locate_revision(self.conn, doc["doc_id"], sha)
                if allow_historical
                else None
            )
            if historical is None:
                raise conflict("document SHA changed")
            return {**doc, "current_sha256": sha, "current_version_seq": historical[0]}
        return doc

    def _on_current_version(self, ann, sha) -> bool:
        """Whether `ann` is on its document's current version, `sha` being that
        version's own text: an amendment since leaves it current."""
        doc = self.get("discussion_docs", ann["doc_id"])
        seq = doc["current_version_seq"]
        return bool(
            seq
            and ann.get("version_seq") == seq
            and revision_shas(self.conn, doc["doc_id"], seq).get(0) == sha
        )

    def _revision_of(self, doc_id, version_seq, sha):
        """`(original sha, rev)` of the text `sha` within version `version_seq`:
        what an annotation or batch on that text records (`version_sha256` is
        always the version's own sha, `anchor_rev` the revision)."""
        shas = revision_shas(self.conn, doc_id, version_seq)
        revs = [rev for rev, value in shas.items() if value == sha]
        if not revs:
            raise conflict("no stored version of this text at that number")
        return shas[0], max(revs)

    def amend_version(
        self,
        doc_id,
        *,
        expected_sha256,
        sha256,
        author_type="agent",
        author_id=None,
        author_model=None,
        author_product=None,
        note="",
    ):
        """Fix the text of the current version in place: an insert-only
        `doc_version_amends` row (the next `rev`), `current_sha256` points at
        the new text, and the version number, its annotations, batches and
        supplements stay. The text must already be in `doc_texts`; nothing is
        overwritten. Compare-and-swap on the current text (`expected_sha256`).
        Returns `{docId, versionSeq, amendRev, sha256, parentSha256, created}`;
        the same text again is a no-op (`created` False)."""
        old = self.get("discussion_docs", doc_id)
        doc_id = old["doc_id"]
        seq = old["current_version_seq"]
        if not seq:
            raise conflict(f"{doc_id} has no recorded version to amend")
        if expected_sha256 is not None and old["current_sha256"] != expected_sha256:
            raise conflict("document SHA changed")
        parent = effective_sha(self.conn, doc_id, seq)
        if parent != old["current_sha256"]:
            raise conflict(
                f"{doc_id}: the current text is not the latest text of v{seq}"
            )
        rev = amend_rev(self.conn, doc_id, seq)
        if sha256 == parent:
            return {
                "docId": doc_id,
                "versionSeq": int(seq),
                "amendRev": rev,
                "sha256": sha256,
                "parentSha256": parent,
                "created": False,
            }
        if not self.conn.execute(
            "SELECT 1 FROM doc_texts WHERE sha256=?", (sha256,)
        ).fetchone():
            raise conflict("the amended text is not stored")
        at = now_iso()
        row = dict(
            doc_id=doc_id,
            version_seq=int(seq),
            rev=rev + 1,
            sha256=sha256,
            parent_sha256=parent,
            author_type=author_type,
            author_id=author_id,
            author_model=author_model,
            author_product=author_product,
            note=note or "",
            created_at=at,
        )
        self.insert("doc_version_amends", row)
        self.conn.execute(
            "UPDATE discussion_docs SET current_sha256=?, version=version+1, "
            "updated_at=? WHERE doc_id=?",
            (sha256, at, doc_id),
        )
        new = self.get("discussion_docs", doc_id)
        self.event("version", doc_id, "amend", None, row)
        self.event("doc", doc_id, "amend", old, new)
        return {
            "docId": doc_id,
            "versionSeq": int(seq),
            "amendRev": rev + 1,
            "sha256": sha256,
            "parentSha256": parent,
            "created": True,
        }

    # -- schema v15: counters, allocators, Overview doc registry --------

    def _seed_counter(self, name, minimum_next):
        self.conn.execute(
            "INSERT INTO counters(name, next_no) VALUES (?,?) "
            "ON CONFLICT(name) DO UPDATE SET "
            "next_no=MAX(next_no, excluded.next_no)",
            (name, int(minimum_next)),
        )

    def _take_counter(self, name, seed_next):
        self._seed_counter(name, seed_next)
        self.conn.execute(
            "UPDATE counters SET next_no=next_no+1 WHERE name=?", (name,)
        )
        return int(
            self.conn.execute(
                "SELECT next_no FROM counters WHERE name=?", (name,)
            ).fetchone()[0]
        ) - 1

    def reserve_annotation(self, scope_kind, scope_id):
        """The next (number, id, local_no) of one scope. Caller holds a
        transaction. The per-scope counter only moves forward, so a
        deleted draft's local number is never reused; the global number
        stays max(sqlite_sequence, MAX(number)) + 1 as before."""
        if scope_kind not in ("doc", "topic"):
            raise ValueError(scope_kind)
        if not str(scope_id or "").strip():
            raise ValueError("a scope id is required")
        seed = int(
            self.conn.execute(
                "SELECT COALESCE(MAX(local_no),0)+1 FROM annotations "
                "WHERE scope_kind=? AND scope_id=?",
                (scope_kind, scope_id),
            ).fetchone()[0]
        )
        local_no = self._take_counter(f"ann:{scope_kind}:{scope_id}", seed)
        number = (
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
        return {
            "number": number,
            "id": f"ANN-{number:04d}",
            "local_no": local_no,
            "scope_kind": scope_kind,
            "scope_id": scope_id,
        }

    def _annotation_identity(self, scope_kind, scope_id):
        """reserve_annotation on a v15 schema; the legacy global number
        alone before it (the v1->v2 migration and pre-v15 fixtures call
        add_annotation/ingest/approve on stores without scope columns).
        Scope keys are present only on v15, so rows built from this dict
        insert unchanged on either schema."""
        cols = _columns(self.conn, "annotations")
        tables = {
            r[0]
            for r in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if {"scope_kind", "scope_id", "local_no"} <= cols and "counters" in tables:
            return self.reserve_annotation(scope_kind, scope_id)
        number = (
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
        return {"number": number, "id": f"ANN-{number:04d}"}

    def allocate_doc_id(self):
        """The next DOC-nnnn from the shared `doc` counter (one namespace
        for discussion and Overview docs). Caller holds a transaction."""
        seed = 1
        for (doc_id,) in self.conn.execute(
            "SELECT doc_id FROM discussion_docs WHERE doc_id LIKE 'DOC-%'"
        ).fetchall():
            suffix = str(doc_id)[4:]
            if suffix.isdigit():
                seed = max(seed, int(suffix) + 1)
        return f"DOC-{self._take_counter('doc', seed):04d}"

    def allocate_page_id(self, facts):
        """The id of a new page that is not a methodology document, by the rules of
        `plan_ids.name_page`. Caller holds a transaction."""
        from expnote.research import plan_ids

        return plan_ids.name_page(
            facts, taken=plan_ids.taken_ids(self, facts), take=self._take_counter
        )

    def doc_for_ref(self, ref, *, kind=None):
        """Read-only lookup of a registered doc by note_uid, DOC id,
        file_key or slug/stem. None when absent or ambiguous."""
        if ref is None or not str(ref).strip():
            return None
        from expnote.research.annotation_address import _find_doc

        row, _ambiguous = _find_doc(self, ref, kind=kind)
        return row

    def ensure_doc(
        self,
        kind,
        *,
        file_key,
        title,
        slug,
        note_uid=None,
        disk_sha256="",
        facts=None,
    ):
        """Register (or relink) an Overview doc. In the caller's write
        transaction. Relinking happens only by a note_uid that names
        exactly one live doc of this kind, or by an exact file_key;
        an ambiguous note_uid or stem is refused, never guessed.

        `facts` (`plan_ids.PageFacts`) names a new document; without them the
        kind and `note_uid` do."""
        if kind not in OVERVIEW_KINDS and kind != RUNS_DOC_KIND:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                f"not an Overview doc kind: {kind!r}",
                exit_code=2,
            )
        if not str(file_key or "").strip():
            raise ResearchError(
                "USAGE_BAD_OPTION", "a file_key is required", exit_code=2
            )
        docs = list(self.rows("discussion_docs"))
        existing = None
        if note_uid:
            hits = [
                d
                for d in docs
                if d.get("note_uid") == note_uid and d["doc_kind"] == kind
            ]
            # More than one hit (archived copies share a note_uid) cannot
            # relink: fall through to file_key/create. An address alias
            # over such a uid is AMBIGUOUS at resolution time instead.
            if len(hits) == 1:
                existing = hits[0]
        if existing is None:
            by_file = [d for d in docs if d["file_key"] == file_key]
            if by_file:
                existing = by_file[0]
                if existing["doc_kind"] != kind:
                    raise conflict(
                        f"{file_key} is already registered as "
                        f"{existing['doc_id']} ({existing['doc_kind']})"
                    )
        if existing is None:
            stem = Path(file_key).stem
            stem_hits = [
                d
                for d in docs
                if d["doc_kind"] == kind
                and (d["slug"] == slug or Path(d["file_key"]).stem == stem)
            ]
            if len(stem_hits) > 1:
                raise ResearchError(
                    "AMBIGUOUS",
                    f"the stem of {file_key!r} matches {len(stem_hits)} documents",
                    exit_code=5,
                    remediation="pass the full file path",
                    details={"candidates": [d["doc_id"] for d in stem_hits]},
                )
            from expnote.research.plan_ids import PageFacts

            at = now_iso()
            row = dict(
                doc_id=self.allocate_page_id(facts or PageFacts(kind, note_uid)),
                topic_id=None,
                doc_kind=kind,
                slug=slug,
                title=title,
                file_key=file_key,
                seq=0,
                sub_seq=0,
                round_no=None,
                disk_sha256=disk_sha256 or "",
                current_version_seq=0,
                current_sha256="",
                created_at=at,
                updated_at=at,
                version=1,
                note_uid=note_uid,
            )
            if "carrier" in _columns(self.conn, "discussion_docs"):
                row["carrier"] = "file"
            self.insert("discussion_docs", row)
            self.event("doc", row["doc_id"], "create", None, row)
            return self.get("discussion_docs", row["doc_id"])
        changes = {}
        if existing["file_key"] != file_key:
            clash = [d for d in docs if d["file_key"] == file_key]
            if clash:
                raise ResearchError(
                    "CONFLICT",
                    f"{file_key} is already registered as {clash[0]['doc_id']}; "
                    f"{existing['doc_id']} cannot relink to it",
                    exit_code=5,
                    details={"candidates": [existing["doc_id"], clash[0]["doc_id"]]},
                )
            changes["file_key"] = file_key
        for field, value in (
            ("slug", slug),
            ("title", title),
            ("note_uid", note_uid),
            ("disk_sha256", disk_sha256 or None),
        ):
            if value and existing.get(field) != value:
                changes[field] = value
        if not changes:
            return existing
        at = now_iso()
        assignments = ",".join(f"{field}=?" for field in changes)
        self.conn.execute(
            f"UPDATE discussion_docs SET {assignments},updated_at=?,version=version+1 "
            "WHERE doc_id=?",
            (*changes.values(), at, existing["doc_id"]),
        )
        new = self.get("discussion_docs", existing["doc_id"])
        self.event("doc", existing["doc_id"], "relink", existing, new)
        return new

    def ensure_version(
        self,
        doc,
        *,
        sha256,
        text,
        disk_sha256=None,
        source="external_snapshot",
        author_type="system",
        change_note="",
        append=False,
        amend=False,
        author_id=None,
        author_model=None,
        author_product=None,
    ):
        """Record `text` as a version of `doc` unless its sha is already
        recorded for the doc. One version row per distinct sha per doc:
        a known sha returns its versionSeq (created False) and never
        moves the current pointer. New versions are
        source='external_snapshot', author_type='system', round_no NULL
        (a body edited in the Web UI passes source='edit', author_type='user').

        With `append` (an actual edit) a sha that is recorded but is not the
        document's head still gets a NEW version row, so A -> B -> A is three
        versions and the current one is the last, never the first; only the
        head's own sha is idempotent. The text itself is stored once.

        With `amend` (an actual edit that fixes the current version) a text
        that is not the head's is recorded as the next amendment of the
        current version instead (`amend_version`): the version number stays.
        Returns {"versionSeq", "sha256", "created", "amendRev",
        "originalSha256"} (`amendRev`: the revision of the version that holds
        this text; `originalSha256`: the version's own text)."""
        doc_id = doc["doc_id"] if isinstance(doc, dict) else doc
        current = self.get("discussion_docs", doc_id)
        doc_id = current["doc_id"]
        raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)

        def result(seq, rev, created):
            shas = revision_shas(self.conn, doc_id, seq)
            return {
                "versionSeq": int(seq),
                "sha256": sha256,
                "created": created,
                "amendRev": int(rev),
                "originalSha256": shas.get(0, sha256),
            }

        if current["current_version_seq"] and current["current_sha256"] == sha256:
            known = (int(current["current_version_seq"]), None)
        elif append or amend:
            known = None
        else:
            known = locate_revision(self.conn, doc_id, sha256)
        if known:
            if disk_sha256 is not None and disk_sha256 != current.get("disk_sha256"):
                self.conn.execute(
                    "UPDATE discussion_docs SET disk_sha256=? WHERE doc_id=?",
                    (disk_sha256, doc_id),
                )
            seq, rev = known
            if rev is None:
                rev = amend_rev(self.conn, doc_id, seq)
            return result(seq, rev, False)
        self.conn.execute(
            "INSERT INTO doc_texts(sha256, body, size, stored_at) "
            "SELECT ?,?,?,? WHERE NOT EXISTS "
            "(SELECT 1 FROM doc_texts WHERE sha256=?)",
            (sha256, raw, len(raw), now_iso(), sha256),
        )
        if amend and current["current_version_seq"]:
            done = self.amend_version(
                doc_id,
                expected_sha256=current["current_sha256"],
                sha256=sha256,
                author_type=author_type,
                author_id=author_id,
                author_model=author_model,
                author_product=author_product,
                note=change_note,
            )
            if disk_sha256 is not None and disk_sha256 != current.get("disk_sha256"):
                self.conn.execute(
                    "UPDATE discussion_docs SET disk_sha256=? WHERE doc_id=?",
                    (disk_sha256, doc_id),
                )
            return result(done["versionSeq"], done["amendRev"], done["created"])
        new_seq = int(
            self.conn.execute(
                "SELECT COALESCE(MAX(version_seq),0)+1 FROM doc_versions "
                "WHERE doc_id=?",
                (doc_id,),
            ).fetchone()[0]
        )
        at = now_iso()
        new = {
            **current,
            "current_sha256": sha256,
            "current_version_seq": new_seq,
            "disk_sha256": disk_sha256
            if disk_sha256 is not None
            else current.get("disk_sha256", ""),
            "version": current["version"] + 1,
            "updated_at": at,
        }
        self.conn.execute(
            "UPDATE discussion_docs SET current_sha256=?, current_version_seq=?, "
            "disk_sha256=?, version=?, updated_at=? WHERE doc_id=?",
            (
                sha256,
                new_seq,
                new["disk_sha256"],
                new["version"],
                at,
                doc_id,
            ),
        )
        self._version(
            new,
            sha256,
            current["current_sha256"] or None,
            author_type=author_type,
            source=source,
            change_note=change_note,
            round_no=None,
        )
        self.event("doc", doc_id, "rewrite", current, new)
        return result(new_seq, 0, True)

    def _stored_version(self, doc, version_seq, sha):
        if sha not in revision_shas(self.conn, doc["doc_id"], version_seq).values():
            raise conflict("no stored version of this text at that number")
        return {**doc, "current_version_seq": version_seq}

    def next_batch_id(self):
        # Send-now can retire a batch. Never recycle a retired address.
        highest = 0
        if int(self.meta_get("schema_version") or 1) >= 18:
            row = self.conn.execute(
                "SELECT next_no FROM counters WHERE name='batch'"
            ).fetchone()
            if row:
                highest = row[0] - 1
        for (ident,) in self.conn.execute("SELECT batch_id FROM review_batches"):
            number = ident.removeprefix("BAT-")
            if number.isdigit():
                highest = max(highest, int(number))
        return f"BAT-{highest + 1:04d}"

    def create_batch(self, doc_id, *, expected_version, author_id, version_seq=None):
        doc = self._doc(doc_id, expected_version, allow_historical=True)
        if doc.get("doc_kind") in (*OVERVIEW_KINDS, RUNS_DOC_KIND):
            raise conflict(
                "review batches are not available for Overview documents"
            )
        if version_seq is not None:
            doc = self._stored_version(doc, version_seq, expected_version)
        # A batch is on the version, whatever amendments it has (or gets).
        original, _rev = self._revision_of(
            doc["doc_id"], doc["current_version_seq"], expected_version
        )
        row = dict(
            batch_id=self.next_batch_id(),
            doc_id=doc["doc_id"],
            version_seq=doc["current_version_seq"],
            version_sha256=original,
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
        category=None,
        ask=False,
        intent=None,
        version_seq=None,
        author_product=None,
    ):
        """One annotation on `doc_id`'s `expected_version`: a draft in the
        batch `batch_id`, or -- with no batch -- a published one at once
        (`ask`: the user's question, which the agent sees without publishing
        anything). `version_seq` names the stored version when the same text
        is stored more than once (the page sends the one the user asked on);
        without it, the latest version of that text is annotated."""
        doc = self._doc(doc_id, expected_version, allow_historical=True)
        if version_seq is not None:
            doc = self._stored_version(doc, version_seq, expected_version)
        # `version_sha256` is the version's own text; `anchor_rev` says which
        # revision of it (an amended version's) the anchor was made on.
        original, rev = self._revision_of(
            doc["doc_id"], doc["current_version_seq"], expected_version
        )
        if batch_id:
            batch = self.get("review_batches", batch_id)
            if (
                batch["doc_id"],
                batch["version_sha256"],
                batch["version_seq"],
                batch["status"],
            ) != (
                doc_id,
                original,
                doc["current_version_seq"],
                "draft",
            ):
                raise conflict("batch is not a draft on this version")
        reserved = self._annotation_identity("doc", doc_id)
        published = batch_id is None
        at = now_iso()
        row = dict(
            topic_id=doc["topic_id"],
            origin="ui" if author_type == "user" else "agent",
            number=reserved["number"],
            id=reserved["id"],
            **{
                k: reserved[k]
                for k in ("scope_kind", "scope_id", "local_no")
                if k in reserved
            },
            doc_id=doc_id,
            version_seq=doc["current_version_seq"],
            version_sha256=original,
            anchor_rev=rev,
            batch_id=batch_id,
            round_no=(
                round_no
                if round_no is not None
                else self.open_round_no(doc["topic_id"])
            ),
            kind=kind,
            visibility="published" if published else "draft",
            # A record-only note owes nobody anything: it settles on save.
            status="draft" if not published else "settled"
            if category == "note" and author_type == "user" and not ask else "open",
            user_rev=self.next_user_rev() if published else 0,
            anchor_json=dump(anchor),
            body=body,
            author_type=author_type,
            author_id=author_id,
            author_model=author_model,
            author_product=_acting_product(author_type, author_product),
            category=check_annotation_category(category),
            ask=1 if ask and not batch_id else 0,
            intent=None if category == "note" else check_annotation_intent(intent),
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
            ver = locate_revision(self.conn, base_doc["doc_id"], edited_sha)
            resolved_edited_seq = ver[0] if ver else resolved_base_seq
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
        # The version's own text, and the revision of it the comment is on.
        shas = revision_shas(self.conn, base_doc["doc_id"], resolved_edited_seq)
        on = [rev for rev, value in shas.items() if value == edited_sha] or [
            rev for rev, value in shas.items() if value == base_sha
        ]
        target_sha = shas.get(0, base_sha) if on else base_sha
        target_rev = max(on) if on else 0
        stored_anchor = {
            **anchor,
            "baseVersionSeq": resolved_base_seq,
            "baseSha256": base_sha,
        }
        reserved = self._annotation_identity("doc", doc_id)
        at = now_iso()
        row = dict(
            number=reserved["number"],
            id=reserved["id"],
            **{
                k: reserved[k]
                for k in ("scope_kind", "scope_id", "local_no")
                if k in reserved
            },
            topic_id=base_doc["topic_id"],
            doc_id=doc_id,
            version_seq=resolved_edited_seq,
            version_sha256=target_sha,
            anchor_rev=target_rev,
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
        rows = self.conn.execute(
            "SELECT id, visibility FROM annotations WHERE batch_id=? ORDER BY number",
            (batch_id,),
        ).fetchall()
        for ann_id, visibility in [(r["id"], r["visibility"]) for r in rows]:
            if visibility == "draft":
                self.conn.execute(
                    "UPDATE annotations SET visibility='published',status='open',"
                    "user_rev=?,published_at=?,updated_at=?,version=version+1 "
                    "WHERE id=?",
                    (self.next_user_rev(), at, at, ann_id),
                )
            else:
                # A saved annotation handed over with its review: it asks the
                # agent again, whatever was said in its thread meanwhile.
                self.conn.execute(
                    "UPDATE annotations SET status='open',status_by='user',"
                    "status_basis=NULL,user_rev=?,updated_at=?,version=version+1 "
                    "WHERE id=?",
                    (self.next_user_rev(), at, ann_id),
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
        if status_by == "agent" and review_pending(old):
            raise ResearchError(
                "REVIEW_NOT_COMPLETE",
                f"{ann_id} is part of a review the user has not completed; an "
                "agent does not move its status",
                exit_code=5,
                remediation="reply in its thread and wait for Review complete",
            )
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
        basis=None,
        author_product=None,
    ):
        """Append a reply; `status` also sets the annotation's status, by the
        reply's author. An agent settling needs `basis` (the user-origin
        annotation it settles on, as `methodology_store._settle_batch` uses)."""
        if not isinstance(body, str) or not body.strip():
            raise ResearchError(
                "USAGE_BAD_OPTION", "nonempty reply body required", exit_code=2
            )
        ann = self.get("annotations", ann_id)
        if require_current and not self._on_current_version(ann, expected_version):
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
            author_product=_acting_product(author_type, author_product),
            target_version_sha256=expected_version,
            created_at=now_iso(),
        )
        if author_type == "agent" and review_pending(ann):
            status, basis = None, None  # discussion, never delivery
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
                basis=basis,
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
                        **agent_products.with_author(ann),
                        "awaiting": awaiting,
                        "awaitingAgents": awaiting_agents(ann, replies),
                        "anchor": json.loads(ann["anchor_json"]),
                        "replies": [agent_products.with_author(r) for r in replies],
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
        reserved = self._annotation_identity("topic", round_id)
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
            number=reserved["number"],
            id=reserved["id"],
            **{
                k: reserved[k]
                for k in ("scope_kind", "scope_id", "local_no")
                if k in reserved
            },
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

    def edit_draft(
        self,
        ann_id,
        *,
        expected_version,
        body,
        anchor,
        category=None,
        intent=None,
        anchor_sha256=None,
    ):
        """A draft's body, anchor and (when given) category and intent; a
        published annotation is immutable, category and intent included.
        Notes clear intent. Otherwise None preserves the existing intent.

        A new anchor was made on the text `anchor_sha256` (the text the page
        showed, one of the version's revisions): `anchor_rev` becomes that
        revision. Without it, a changed anchor is taken to be on the version's
        latest text."""
        old = self.get("annotations", ann_id)
        self._check(old, expected_version)
        if old["visibility"] != "draft":
            raise conflict("only drafts can be edited")
        anchor_rev = int(old.get("anchor_rev") or 0)
        if old.get("doc_id") and (
            anchor_sha256 is not None or anchor != json.loads(old["anchor_json"])
        ):
            if anchor_sha256 is not None:
                anchor_rev = self._revision_of(
                    old["doc_id"], old["version_seq"], anchor_sha256
                )[1]
            else:
                anchor_rev = amend_rev(self.conn, old["doc_id"], old["version_seq"])
        category = check_annotation_category(
            category if category is not None else old.get("category")
        )
        intent = check_annotation_intent(
            intent if intent is not None else old.get("intent")
        )
        self.conn.execute(
            "UPDATE annotations SET body=?,anchor_json=?,anchor_rev=?,category=?,"
            "intent=?,updated_at=?,version=version+1 WHERE id=?",
            (
                body,
                dump(anchor),
                anchor_rev,
                category,
                None if category == "note" else intent,
                now_iso(),
                ann_id,
            ),
        )
        if old.get("batch_id"):
            self.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (old["batch_id"],),
            )
        new = self.get("annotations", ann_id)
        self.event("annotation", ann_id, "edit-draft", old, new)
        return new

    def _own_unsent(self, ann_id, expected_version):
        """The published annotation the user may still change, or a refusal."""
        old = self.get("annotations", ann_id)
        self._check(old, expected_version)
        replies = self.conn.execute(
            "SELECT 1 FROM annotation_replies WHERE annotation_id=?", (old["id"],)
        ).fetchone()
        if old["visibility"] != "published" or not user_editable(self, old, replies):
            raise ResearchError(
                "ANNOTATION_LOCKED",
                f"{ann_id} can no longer be changed: it has replies, was handed "
                "over, or is not your own",
                exit_code=5,
                remediation="add a reply in its thread instead",
            )
        return old

    def edit_own(
        self, ann_id, *, expected_version, body, category=None, intent=None
    ):
        """The user rewrites a saved annotation nobody has answered. Only the
        final text is kept (the event row is the audit trail). An ask keeps its
        `category` and `intent`, and an Overview or Runs annotation does not
        become one: a question is sent as such."""
        old = self._own_unsent(ann_id, expected_version)
        if not isinstance(body, str) or not body.strip():
            raise ResearchError(
                "USAGE_EMPTY_TEXT", "nonempty body required", exit_code=2
            )
        old_category = old.get("category") or "read"
        new_category = check_annotation_category(category or old_category)
        new_intent = (
            check_annotation_intent(intent) if intent is not None else old.get("intent")
        )
        if new_category == "note":
            new_intent = None
        if (new_category, new_intent) != (old_category, old.get("intent")) and (
            old.get("ask") or (not old.get("topic_id") and new_intent == "question")
        ):
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "only the text of this annotation can be edited",
                exit_code=2,
            )
        self.conn.execute(
            "UPDATE annotations SET body=?,category=?,intent=?,user_rev=?,"
            "updated_at=?,version=version+1 WHERE id=?",
            (
                body,
                new_category,
                new_intent,
                self.next_user_rev(),
                now_iso(),
                old["id"],
            ),
        )
        if (new_category == "note") != (old_category == "note"):
            if new_category == "note":
                status = "settled"
            elif old["status"] == "settled" and old.get("status_by") == "user":
                status = "open"
            else:
                status = old["status"]
            if status != old["status"]:
                current = self.get("annotations", old["id"])
                self.status(
                    old["id"],
                    expected_version=current["version"],
                    status=status,
                    status_by="user",
                )
        new = self.get("annotations", old["id"])
        self.event("annotation", old["id"], "edit", old, new)
        return new

    def delete_own(self, ann_id, *, expected_version):
        """The user removes a saved annotation nobody has answered or linked."""
        old = self._own_unsent(ann_id, expected_version)
        ident = old["id"]
        if self.conn.execute(
            "SELECT 1 FROM annotation_outcomes WHERE annotation_id=? "
            "UNION ALL SELECT 1 FROM links WHERE src=? OR dst=? "
            "UNION ALL SELECT 1 FROM annotations WHERE id!=? AND "
            "(status_basis=? OR corrects=?) "
            "UNION ALL SELECT 1 FROM review_marks WHERE rec_id=? OR source=? "
            "UNION ALL SELECT 1 FROM user_words WHERE archive_ref=?",
            (ident,) * 9,
        ).fetchone():
            raise ResearchError(
                "ANNOTATION_LOCKED",
                f"{ann_id} is referenced by other records and cannot be deleted",
                exit_code=5,
                remediation="edit its text, or dismiss it",
            )
        for table in ("reader_cursors", "annotation_reads"):
            self.conn.execute(f"DELETE FROM {table} WHERE annotation_id=?", (ident,))
        self.conn.execute("DELETE FROM annotations WHERE id=?", (ident,))
        if old.get("batch_id"):
            self.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (old["batch_id"],),
            )
        self.event("annotation", ident, "delete", old, None)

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


def _quote_ident(name):
    """A SQLite identifier, quoted: an embedded `"` is doubled."""
    return '"' + str(name).replace('"', '""') + '"'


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
    mem.exemptions_unseeded = version < 14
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


# Added by the v12 -> v13 step: the methodology record model. `records` holds
# every linkable record (one id namespace); each kind's table keys on
# `records.rec_id` and a trigger checks the kind. Topics, documents and
# published annotations get their `records` row from triggers on the existing
# tables, so a process running older code adds them too. `links` are typed
# edges allowed by `link_rules`; records, links, source references and user
# words are never deleted, and their identifying fields are never edited.
# `doc_texts` holds every document version's bytes, keyed by sha256. The
# archive triggers refuse writes to archived rows; they act only once
# `archive_marks` or `adoptions` has rows.
_KINDS_SQL = ",".join(f"'{kind}'" for kind in KIND_NAMES)
RECORD_PROJECTIONS = (
    """CREATE TRIGGER IF NOT EXISTS topics_to_records
AFTER INSERT ON discussion_topics
BEGIN INSERT INTO records(rec_id, kind, title, created_at, created_by)
    SELECT NEW.topic_id, 'topic', NEW.title, NEW.created_at, 'system'
    WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.topic_id); END""",
    """CREATE TRIGGER IF NOT EXISTS docs_to_records
AFTER INSERT ON discussion_docs
BEGIN INSERT INTO records(rec_id, kind, title, created_at, created_by)
    SELECT NEW.doc_id, 'document', NEW.title, NEW.created_at, 'system'
    WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.doc_id); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_to_records_i
AFTER INSERT ON annotations WHEN NEW.visibility='published'
BEGIN INSERT INTO records(rec_id, kind, title, created_at, created_by)
    SELECT NEW.id, 'annotation', '', NEW.created_at, 'system'
    WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.id); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_to_records_u
AFTER UPDATE OF visibility ON annotations WHEN NEW.visibility='published'
BEGIN INSERT INTO records(rec_id, kind, title, created_at, created_by)
    SELECT NEW.id, 'annotation', '', NEW.created_at, 'system'
    WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.id); END""",
)


V13_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS records(
    rec_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN (""" + _KINDS_SQL + """)),
    archive_of TEXT,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    CHECK((kind='archive') = (archive_of IS NOT NULL)))""",
    """CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records
BEGIN SELECT RAISE(ABORT, 'records are never deleted'); END""",
    """CREATE TRIGGER IF NOT EXISTS records_kind_fixed
BEFORE UPDATE OF rec_id, kind ON records
BEGIN SELECT RAISE(ABORT, 'record id and kind are fixed'); END""",
    *RECORD_PROJECTIONS,
    # Links.
    """CREATE TABLE IF NOT EXISTS link_rules(
    rel TEXT NOT NULL,
    src_kind TEXT NOT NULL,
    dst_kind TEXT NOT NULL,
    PRIMARY KEY(rel, src_kind, dst_kind))""",
    """CREATE TABLE IF NOT EXISTS links(
    link_id INTEGER PRIMARY KEY,
    src TEXT NOT NULL REFERENCES records(rec_id),
    rel TEXT NOT NULL CHECK(rel IN ('supports','contradicts','tests',
        'produced','supersedes','depends-on','raised-in')),
    dst TEXT NOT NULL REFERENCES records(rec_id),
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    removed_at TEXT,
    removed_by TEXT,
    CHECK(src != dst))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS links_live ON links(src, rel, dst)
    WHERE removed_at IS NULL""",
    "CREATE INDEX IF NOT EXISTS links_dst ON links(dst, rel)",
    """CREATE TRIGGER IF NOT EXISTS links_rule BEFORE INSERT ON links
WHEN NOT EXISTS (SELECT 1 FROM link_rules r
    WHERE r.rel=NEW.rel
    AND r.src_kind=(SELECT kind FROM records WHERE rec_id=NEW.src)
    AND r.dst_kind=(SELECT kind FROM records WHERE rec_id=NEW.dst))
BEGIN SELECT RAISE(ABORT, 'link kind rule violated'); END""",
    """CREATE TRIGGER IF NOT EXISTS links_immutable
BEFORE UPDATE OF src, rel, dst ON links
BEGIN SELECT RAISE(ABORT, 'a link is removed and re-added, not edited'); END""",
    """CREATE TRIGGER IF NOT EXISTS links_no_delete BEFORE DELETE ON links
BEGIN SELECT RAISE(ABORT, 'links are removed by setting removed_at'); END""",
    # The user's words.
    """CREATE TABLE IF NOT EXISTS user_words(
    words_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('quote','choice','page','migrated')),
    quote TEXT,
    question TEXT,
    shown_json TEXT,
    selected_json TEXT,
    archive_ref TEXT REFERENCES records(rec_id),
    standing TEXT,
    said_at TEXT,
    relayed_by TEXT NOT NULL,
    topic_id TEXT REFERENCES discussion_topics(topic_id),
    recorded_at TEXT NOT NULL,
    CHECK(kind!='quote' OR length(trim(coalesce(quote,'')))>0),
    CHECK(kind!='choice' OR (length(trim(coalesce(question,'')))>0
        AND selected_json IS NOT NULL)),
    CHECK(kind!='page' OR selected_json IS NOT NULL),
    CHECK(kind!='migrated' OR archive_ref IS NOT NULL))""",
    """CREATE TRIGGER IF NOT EXISTS user_words_immutable BEFORE UPDATE ON user_words
BEGIN SELECT RAISE(ABORT, 'user words are never edited'); END""",
    """CREATE TRIGGER IF NOT EXISTS user_words_no_delete BEFORE DELETE ON user_words
BEGIN SELECT RAISE(ABORT, 'user words are never deleted'); END""",
    # Rulings.
    """CREATE TABLE IF NOT EXISTS rulings(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    set_key TEXT NOT NULL CHECK(set_key IN
        ('subject','constraints','main-line','evaluation')),
    ordinal INTEGER NOT NULL,
    title TEXT NOT NULL CHECK(length(trim(title))>0),
    state TEXT NOT NULL DEFAULT 'proposed'
        CHECK(state IN ('proposed','in-force','retired','rejected')),
    version INTEGER NOT NULL DEFAULT 1)""",
    """CREATE TABLE IF NOT EXISTS ruling_texts(
    text_id INTEGER PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES rulings(rec_id),
    seq INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('create','amend','retire')),
    body TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    proposed_by TEXT NOT NULL,
    proposed_in TEXT REFERENCES records(rec_id),
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK(status IN ('proposed','approved','rejected','withdrawn')),
    decided_words INTEGER REFERENCES user_words(words_id),
    decided_at TEXT,
    UNIQUE(rec_id, seq),
    CHECK(status IN ('proposed','withdrawn') OR decided_words IS NOT NULL),
    CHECK(action!='create' OR length(trim(body))>0))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_pending_text ON ruling_texts(rec_id)
    WHERE status='proposed'""",
    """CREATE TRIGGER IF NOT EXISTS ruling_texts_frozen
BEFORE UPDATE OF body, action, rec_id, seq ON ruling_texts
BEGIN SELECT RAISE(ABORT, 'a ruling text is never edited; propose a new one'); END""",
    # Decisions.
    """CREATE TABLE IF NOT EXISTS method_decisions(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    title TEXT NOT NULL CHECK(length(trim(title))>0),
    question TEXT NOT NULL CHECK(length(trim(question))>0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open','decided','review','superseded','withdrawn')),
    decided_by TEXT CHECK(decided_by IS NULL OR decided_by IN
        ('user','agent-default')),
    chosen INTEGER REFERENCES decision_options(option_id),
    reasons TEXT NOT NULL DEFAULT '',
    method_ref TEXT NOT NULL DEFAULT '',
    provenance TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    CHECK((status IN ('decided','review')) = (chosen IS NOT NULL)),
    CHECK((status IN ('decided','review')) = (decided_by IS NOT NULL)),
    CHECK(decided_by IS NOT 'agent-default' OR length(trim(method_ref))>0))""",
    """CREATE TABLE IF NOT EXISTS decision_options(
    option_id INTEGER PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES method_decisions(rec_id),
    label TEXT NOT NULL,
    text TEXT NOT NULL CHECK(length(trim(text))>0),
    description TEXT NOT NULL DEFAULT '',
    recommended INTEGER NOT NULL DEFAULT 0 CHECK(recommended IN (0,1)),
    added_at TEXT NOT NULL,
    UNIQUE(rec_id, label))""",
    """CREATE TRIGGER IF NOT EXISTS decision_options_frozen
BEFORE UPDATE OF rec_id, label, text ON decision_options
BEGIN SELECT RAISE(ABORT, 'an option is never edited; add another'); END""",
    """CREATE TABLE IF NOT EXISTS decision_answers(
    answer_id INTEGER PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES method_decisions(rec_id),
    outcome TEXT NOT NULL CHECK(outcome IN
        ('decided','kept','changed','reopened','superseded','withdrawn')),
    option_id INTEGER REFERENCES decision_options(option_id),
    decided_by TEXT NOT NULL CHECK(decided_by IN ('user','agent-default','system')),
    words_id INTEGER REFERENCES user_words(words_id),
    reasons TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL,
    CHECK(decided_by!='user' OR words_id IS NOT NULL),
    CHECK(outcome NOT IN ('decided','kept','changed') OR option_id IS NOT NULL))""",
    """CREATE TRIGGER IF NOT EXISTS decision_answers_immutable
BEFORE UPDATE ON decision_answers
BEGIN SELECT RAISE(ABORT, 'answers are history'); END""",
    """CREATE TRIGGER IF NOT EXISTS method_decisions_open_first
BEFORE INSERT ON method_decisions WHEN NEW.chosen IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'a decision is created open, without a chosen option');
END""",
    """CREATE TRIGGER IF NOT EXISTS method_decisions_chosen_own
BEFORE UPDATE OF chosen ON method_decisions
WHEN NEW.chosen IS NOT NULL AND (SELECT rec_id FROM decision_options
    WHERE option_id=NEW.chosen) IS NOT NEW.rec_id
BEGIN SELECT RAISE(ABORT, 'chosen option belongs to another decision'); END""",
    """CREATE TRIGGER IF NOT EXISTS decision_answers_option_own
BEFORE INSERT ON decision_answers
WHEN NEW.option_id IS NOT NULL AND (SELECT rec_id FROM decision_options
    WHERE option_id=NEW.option_id) IS NOT NEW.rec_id
BEGIN SELECT RAISE(ABORT, 'answer option belongs to another decision'); END""",
    # Questions, findings, risks.
    """CREATE TABLE IF NOT EXISTS questions(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    text TEXT NOT NULL CHECK(length(trim(text))>0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open','answered','converted','dropped')),
    answer TEXT NOT NULL DEFAULT '',
    closed_by TEXT NOT NULL DEFAULT '',
    closed_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK(status!='answered' OR length(trim(answer))>0))""",
    """CREATE TABLE IF NOT EXISTS findings(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    statement TEXT NOT NULL CHECK(length(trim(statement))>0),
    grade TEXT NOT NULL CHECK(grade IN
        ('real-training','toy','derivation','literature')),
    status TEXT NOT NULL DEFAULT 'recorded' CHECK(status IN ('recorded','retracted')),
    retract_reason TEXT NOT NULL DEFAULT '',
    no_consequence TEXT NOT NULL DEFAULT '',
    no_consequence_by TEXT,
    no_consequence_at TEXT,
    recorded_by TEXT NOT NULL)""",
    """CREATE TRIGGER IF NOT EXISTS findings_frozen
BEFORE UPDATE OF statement, grade ON findings
BEGIN SELECT RAISE(ABORT, 'a finding is retracted and superseded, not edited'); END""",
    """CREATE TABLE IF NOT EXISTS risks(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    statement TEXT NOT NULL CHECK(length(trim(statement))>0),
    fallback TEXT NOT NULL CHECK(length(trim(fallback))>0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open','realized','retired')),
    status_note TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1)""",
    # Source references: read-only pointers to material a record rests on.
    """CREATE TABLE IF NOT EXISTS source_refs(
    ref_id INTEGER PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    kind TEXT NOT NULL CHECK(kind IN
        ('plan-material','document','markdown','zotero','obsidian')),
    plan_part TEXT CHECK(plan_part IS NULL OR plan_part IN
        ('plan','evidence','result','analysis')),
    target TEXT NOT NULL CHECK(length(trim(target))>0),
    version_seq INTEGER,
    anchor TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL CHECK(length(trim(title))>0),
    citation TEXT NOT NULL DEFAULT '',
    library TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT,
    location TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    check_state TEXT NOT NULL DEFAULT 'ok'
        CHECK(check_state IN ('ok','changed','missing','unchecked')),
    checked_at TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    removed_at TEXT,
    removed_by TEXT,
    CHECK((kind='plan-material') = (plan_part IS NOT NULL)),
    CHECK(kind!='document' OR version_seq IS NOT NULL),
    CHECK(kind NOT IN ('plan-material','markdown','obsidian')
        OR content_sha256 IS NOT NULL),
    CHECK(kind!='zotero' OR length(trim(citation))>0))""",
    """CREATE INDEX IF NOT EXISTS source_refs_rec ON source_refs(rec_id)
    WHERE removed_at IS NULL""",
    """CREATE UNIQUE INDEX IF NOT EXISTS source_refs_live ON source_refs(rec_id, kind,
    target, coalesce(version_seq, 0), anchor) WHERE removed_at IS NULL""",
    """CREATE TRIGGER IF NOT EXISTS source_refs_owner BEFORE INSERT ON source_refs
WHEN (SELECT kind FROM records WHERE rec_id=NEW.rec_id)
    NOT IN ('finding','decision','question','risk')
BEGIN SELECT RAISE(ABORT,
    'only findings, decisions, questions and risks cite sources'); END""",
    """CREATE TRIGGER IF NOT EXISTS source_refs_document BEFORE INSERT ON source_refs
WHEN NEW.kind='document' AND NOT EXISTS (SELECT 1 FROM doc_versions
    WHERE doc_id=NEW.target AND version_seq=NEW.version_seq)
BEGIN SELECT RAISE(ABORT, 'document version does not exist'); END""",
    """CREATE TRIGGER IF NOT EXISTS source_refs_pointer_fixed
BEFORE UPDATE OF rec_id, kind, plan_part, target, version_seq, anchor ON source_refs
BEGIN SELECT RAISE(ABORT,
    'a source pointer is removed and re-added, not edited'); END""",
    """CREATE TRIGGER IF NOT EXISTS source_refs_no_delete BEFORE DELETE ON source_refs
BEGIN SELECT RAISE(ABORT,
    'source references are removed by setting removed_at'); END""",
    # Working agreements.
    """CREATE TABLE IF NOT EXISTS working_agreements(
    wa_id TEXT PRIMARY KEY,
    text TEXT NOT NULL CHECK(length(trim(text))>0),
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK(status IN ('proposed','agreed','retired')),
    proposed_by TEXT NOT NULL,
    words_id INTEGER REFERENCES user_words(words_id),
    note TEXT NOT NULL DEFAULT '',
    replaces_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(status!='agreed' OR words_id IS NOT NULL))""",
    # Annotation batches: what the user asked the agent to do on publishing.
    # `ack` (the reserved `category:read` row) belongs in the CHECK: the seeds
    # here are the four editable options, and the v16 step widens an older
    # store's narrower CHECK and adds the reserved category rows.
    """CREATE TABLE IF NOT EXISTS batch_actions(
    action_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    delivers TEXT NOT NULL CHECK(delivers IN ('version','document','any','none',
        'ack')),
    needs_text INTEGER NOT NULL DEFAULT 0 CHECK(needs_text IN (0,1)),
    ordinal INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)))""",
    """CREATE TABLE IF NOT EXISTS batch_instructions(
    batch_id TEXT PRIMARY KEY REFERENCES review_batches(batch_id),
    action_key TEXT NOT NULL REFERENCES batch_actions(action_key),
    instruction TEXT NOT NULL DEFAULT '',
    words_id INTEGER NOT NULL REFERENCES user_words(words_id),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
    delivered_doc TEXT REFERENCES discussion_docs(doc_id),
    delivered_seq INTEGER,
    delivered_records_json TEXT NOT NULL DEFAULT '[]',
    delivery_note TEXT NOT NULL DEFAULT '',
    closed_by TEXT,
    closed_at TEXT,
    created_at TEXT NOT NULL,
    CHECK(status='open' OR closed_at IS NOT NULL),
    FOREIGN KEY(delivered_doc, delivered_seq)
        REFERENCES doc_versions(doc_id, version_seq))""",
    # Document text, content-addressed.
    """CREATE TABLE IF NOT EXISTS doc_texts(
    sha256 TEXT PRIMARY KEY CHECK(length(sha256)=64),
    body BLOB NOT NULL,
    size INTEGER NOT NULL,
    stored_at TEXT NOT NULL)""",
    """CREATE TRIGGER IF NOT EXISTS doc_texts_immutable BEFORE UPDATE ON doc_texts
BEGIN SELECT RAISE(ABORT, 'stored text is immutable'); END""",
    # Archive and old ids.
    """CREATE TABLE IF NOT EXISTS adoptions(
    adoption_id INTEGER PRIMARY KEY,
    topics_json TEXT NOT NULL,
    backup_dir TEXT NOT NULL,
    counts_json TEXT NOT NULL,
    at TEXT NOT NULL,
    by_words INTEGER REFERENCES user_words(words_id))""",
    """CREATE TABLE IF NOT EXISTS archive_marks(
    rec_id TEXT PRIMARY KEY REFERENCES records(rec_id),
    source_table TEXT NOT NULL,
    source_key TEXT NOT NULL,
    adoption_id INTEGER NOT NULL REFERENCES adoptions(adoption_id),
    marked_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS record_aliases(
    alias TEXT PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES records(rec_id))""",
    # Events and review marks.
    """CREATE TABLE IF NOT EXISTS record_events(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    rec_id TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    words_id INTEGER REFERENCES user_words(words_id),
    before TEXT,
    after TEXT,
    at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS review_marks(
    mark_id INTEGER PRIMARY KEY,
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    reason TEXT NOT NULL,
    source TEXT REFERENCES records(rec_id),
    marked_by TEXT NOT NULL,
    marked_at TEXT NOT NULL,
    cleared_by_answer INTEGER REFERENCES decision_answers(answer_id),
    cleared_at TEXT)""",
)

# Each kind table accepts only rec_ids of its own kind.
V13_KIND_TABLES = (
    ("rulings", ("ruling",)),
    ("method_decisions", ("decision",)),
    ("questions", ("question",)),
    ("findings", ("finding",)),
    ("risks", ("risk",)),
    ("archive_marks", ("annotation", "archive")),
)
for _table, _kinds in V13_KIND_TABLES:
    V13_STATEMENTS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_kind BEFORE INSERT ON {_table}\n"
        f"WHEN (SELECT kind FROM records WHERE rec_id=NEW.rec_id) IS NULL OR "
        f"(SELECT kind FROM records WHERE rec_id=NEW.rec_id) NOT IN "
        f"({','.join(repr(k) for k in _kinds)})\n"
        f"BEGIN SELECT RAISE(ABORT, '{_table}.rec_id must be a "
        f"{' or '.join(_kinds)} record'); END",
    )

# Archived rows are read-only: (table, the archived record's id in OLD).
_ARCHIVED_ID = "EXISTS (SELECT 1 FROM archive_marks WHERE rec_id={})"
V13_ARCHIVED_ROWS = (
    ("annotations", _ARCHIVED_ID.format("OLD.id")),
    ("annotation_replies", _ARCHIVED_ID.format("OLD.annotation_id")),
    ("user_decisions", _ARCHIVED_ID.format("OLD.id")),
    (
        "ruling_meta",
        "EXISTS (SELECT 1 FROM record_aliases a JOIN archive_marks m "
        "ON m.rec_id=a.rec_id WHERE a.alias=OLD.target)",
    ),
    ("decision_thread", _ARCHIVED_ID.format("OLD.decision_id")),
    ("main_decisions", _ARCHIVED_ID.format("OLD.id")),
    ("main_decision_members", _ARCHIVED_ID.format("OLD.main_id")),
)
# After adoption no new rows of the old decision model.
V13_CLOSED_ON_ADOPTION = (
    "user_decisions",
    "ruling_meta",
    "decision_thread",
    "main_decisions",
    "main_decision_members",
)
# After adoption the hand-kept maps are read-only as a whole.
V13_FROZEN_ON_ADOPTION = (
    "map_nodes",
    "map_edges",
    "map_rulings",
    "map_changes",
    "roadmap_subjects",
    "roadmap_nodes",
)
_ADOPTED = "EXISTS (SELECT 1 FROM adoptions)"
for _table, _when in V13_ARCHIVED_ROWS:
    for _op, _suffix in (("UPDATE", "u"), ("DELETE", "d")):
        V13_STATEMENTS += (
            f"CREATE TRIGGER IF NOT EXISTS {_table}_archived_ro_{_suffix}\n"
            f"BEFORE {_op} ON {_table} WHEN {_when}\n"
            "BEGIN SELECT RAISE(ABORT, 'archived record is read-only'); END",
        )
for _table in V13_CLOSED_ON_ADOPTION:
    V13_STATEMENTS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_adopted_no_insert\n"
        f"BEFORE INSERT ON {_table} WHEN {_ADOPTED}\n"
        "BEGIN SELECT RAISE(ABORT, 'the old decision records are archived'); END",
    )
for _table in V13_FROZEN_ON_ADOPTION:
    for _op, _suffix in (("INSERT", "i"), ("UPDATE", "u"), ("DELETE", "d")):
        V13_STATEMENTS += (
            f"CREATE TRIGGER IF NOT EXISTS {_table}_adopted_ro_{_suffix}\n"
            f"BEFORE {_op} ON {_table} WHEN {_ADOPTED}\n"
            "BEGIN SELECT RAISE(ABORT, 'the hand-kept maps are archived'); END",
        )

# Guards that hold for every connection, raw sqlite3 and older code included.
#
# SQLite resolves the conflict of an `INSERT OR REPLACE`, `REPLACE INTO` or
# `UPDATE OR REPLACE` by deleting the row in the way without firing its DELETE
# triggers (recursive_triggers is off), and the INSERT fires no UPDATE trigger:
# a row that is never deleted or edited could be swapped for another. So each
# table below, which is every v13 table whose rows are never deleted, refuses a
# write whose new row would collide with another row on the rowid, the primary
# key or a UNIQUE key. A plain write that collides fails as before, with this
# message instead of the UNIQUE one; `INSERT OR IGNORE` fails too, except on
# `records` and `doc_texts`, where the second insert of a key is skipped (the
# triggers on topics, documents and annotations, the migration and the text
# backfill insert those with `INSERT OR IGNORE`). The migration inserts only
# the link rules a store does not have yet.
_SAME_LIVE_LINK = (
    "EXISTS (SELECT 1 FROM links WHERE src=NEW.src AND rel=NEW.rel "
    "AND dst=NEW.dst AND removed_at IS NULL{})"
)
_SAME_LIVE_SOURCE = (
    "EXISTS (SELECT 1 FROM source_refs WHERE rec_id=NEW.rec_id AND kind=NEW.kind "
    "AND target=NEW.target AND coalesce(version_seq, 0)=coalesce(NEW.version_seq, 0) "
    "AND anchor=NEW.anchor AND removed_at IS NULL{})"
)
_OTHER_PENDING_TEXT = (
    "EXISTS (SELECT 1 FROM ruling_texts WHERE rec_id=NEW.rec_id "
    "AND status='proposed'{})"
)
_NOT_OLD = " AND rowid IS NOT OLD.rowid"
# (table, the new row collides on INSERT, the changed row collides on UPDATE).
# An UPDATE that changes the rowid is refused on every table listed that
# allows an UPDATE at all; columns a table already freezes need no UPDATE
# check here.
V13_NO_REPLACE = (
    (
        "records",
        "EXISTS (SELECT 1 FROM records WHERE rowid=NEW.rowid "
        "AND rec_id IS NOT NEW.rec_id)",
        None,
    ),
    (
        "doc_texts",
        "EXISTS (SELECT 1 FROM doc_texts WHERE rowid=NEW.rowid "
        "AND sha256 IS NOT NEW.sha256)",
        None,
    ),
    (
        "links",
        "EXISTS (SELECT 1 FROM links WHERE link_id=NEW.link_id) OR "
        "(NEW.removed_at IS NULL AND " + _SAME_LIVE_LINK.format("") + ")",
        "NEW.removed_at IS NULL AND " + _SAME_LIVE_LINK.format(_NOT_OLD),
    ),
    (
        "source_refs",
        "EXISTS (SELECT 1 FROM source_refs WHERE ref_id=NEW.ref_id) OR "
        "(NEW.removed_at IS NULL AND " + _SAME_LIVE_SOURCE.format("") + ")",
        "NEW.removed_at IS NULL AND " + _SAME_LIVE_SOURCE.format(_NOT_OLD),
    ),
    (
        "user_words",
        "EXISTS (SELECT 1 FROM user_words WHERE words_id=NEW.words_id)",
        None,
    ),
    *(
        (
            _kind_table,
            f"EXISTS (SELECT 1 FROM {_kind_table} WHERE rec_id=NEW.rec_id "
            "OR rowid=NEW.rowid)",
            None,
        )
        for _kind_table in (
            "rulings",
            "method_decisions",
            "questions",
            "findings",
            "risks",
        )
    ),
    (
        "ruling_texts",
        "EXISTS (SELECT 1 FROM ruling_texts WHERE text_id=NEW.text_id "
        "OR (rec_id=NEW.rec_id AND seq=NEW.seq)) OR "
        "(NEW.status='proposed' AND " + _OTHER_PENDING_TEXT.format("") + ")",
        "NEW.status='proposed' AND " + _OTHER_PENDING_TEXT.format(_NOT_OLD),
    ),
    (
        "decision_options",
        "EXISTS (SELECT 1 FROM decision_options WHERE option_id=NEW.option_id "
        "OR (rec_id=NEW.rec_id AND label=NEW.label))",
        None,
    ),
    (
        "decision_answers",
        "EXISTS (SELECT 1 FROM decision_answers WHERE answer_id=NEW.answer_id)",
        None,
    ),
    (
        "record_events",
        "EXISTS (SELECT 1 FROM record_events WHERE seq=NEW.seq)",
        None,
    ),
    (
        "link_rules",
        "EXISTS (SELECT 1 FROM link_rules WHERE rowid=NEW.rowid OR (rel=NEW.rel "
        "AND src_kind=NEW.src_kind AND dst_kind=NEW.dst_kind))",
        None,
    ),
)
# Tables whose UPDATE is refused outright need no rowid check.
_UPDATE_REFUSED = (
    "doc_texts",
    "user_words",
    "decision_answers",
    "record_events",
    "link_rules",
)
V13_GUARDS = (
    # A second insert of a record id or a text's sha256 changes nothing.
    """CREATE TRIGGER IF NOT EXISTS records_insert_once BEFORE INSERT ON records
WHEN EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.rec_id)
BEGIN SELECT RAISE(IGNORE); END""",
    """CREATE TRIGGER IF NOT EXISTS doc_texts_insert_once BEFORE INSERT ON doc_texts
WHEN EXISTS (SELECT 1 FROM doc_texts WHERE sha256=NEW.sha256)
BEGIN SELECT RAISE(IGNORE); END""",
)
for _table, _insert, _update in V13_NO_REPLACE:
    V13_GUARDS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_no_replace BEFORE INSERT ON {_table}\n"
        f"WHEN {_insert}\n"
        f"BEGIN SELECT RAISE(ABORT, 'a {_table} row is never replaced'); END",
    )
    if _table in _UPDATE_REFUSED:
        continue
    _when = "NEW.rowid IS NOT OLD.rowid" + (f" OR ({_update})" if _update else "")
    V13_GUARDS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_key_fixed BEFORE UPDATE ON {_table}\n"
        f"WHEN {_when}\n"
        f"BEGIN SELECT RAISE(ABORT, 'a {_table} row is never replaced'); END",
    )
# History, and the rows of the methodology records, are never deleted.
for _table in (
    "doc_texts",
    "decision_answers",
    "ruling_texts",
    "record_events",
    "rulings",
    "method_decisions",
    "questions",
    "findings",
    "risks",
    "decision_options",
):
    V13_GUARDS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_no_delete BEFORE DELETE ON {_table}\n"
        f"BEGIN SELECT RAISE(ABORT, '{_table} rows are never deleted'); END",
    )
V13_GUARDS += (
    """CREATE TRIGGER IF NOT EXISTS record_events_immutable
BEFORE UPDATE ON record_events
BEGIN SELECT RAISE(ABORT, 'record events are never edited'); END""",
    # A ruling text changes only from `proposed` (approved, rejected or
    # withdrawn); after that it is history.
    """CREATE TRIGGER IF NOT EXISTS ruling_texts_decided_fixed
BEFORE UPDATE ON ruling_texts WHEN OLD.status!='proposed'
BEGIN SELECT RAISE(ABORT, 'a ruling text is edited only while it is proposed'); END""",
    # Link rules are written by migrations only. INSERT of a new rule stays
    # open, so a later migration can add one; an insert that collides with a
    # rule on its key or its rowid is refused (link_rules_no_replace).
    """CREATE TRIGGER IF NOT EXISTS link_rules_no_update BEFORE UPDATE ON link_rules
BEGIN SELECT RAISE(ABORT, 'link rules are changed by a migration only'); END""",
    """CREATE TRIGGER IF NOT EXISTS link_rules_no_delete BEFORE DELETE ON link_rules
BEGIN SELECT RAISE(ABORT, 'link rules are changed by a migration only'); END""",
    # An archive record names its old table when it is created.
    """CREATE TRIGGER IF NOT EXISTS records_archive_of_fixed
BEFORE UPDATE OF archive_of ON records WHEN NEW.archive_of IS NOT OLD.archive_of
BEGIN SELECT RAISE(ABORT, 'an archive record keeps its old table'); END""",
)
# A kind row, and a review mark, stay with the record they were written for:
# the kind triggers check the kind on INSERT only.
for _table in (*(t for t, _ in V13_KIND_TABLES), "review_marks"):
    V13_GUARDS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_rec_fixed\n"
        f"BEFORE UPDATE OF rec_id ON {_table} WHEN NEW.rec_id IS NOT OLD.rec_id\n"
        f"BEGIN SELECT RAISE(ABORT, '{_table}.rec_id is fixed'); END",
    )
# A row of the old model that the archive holds keeps its place, also against
# `INSERT OR REPLACE` and `UPDATE OR REPLACE`: that conflict would delete the
# stored row without firing its read-only DELETE trigger and write another row
# in its place (an UPDATE or REPLACE takes another row's keys the same way).
# The guard names the archived row the new one would take the place of, on
# every unique key the old table has, so the old code writes old rows as
# before until the project is adopted.
_V13_LEGACY_ARCHIVED = _ARCHIVED_ID.format("NEW.id")
_ANN_ARCHIVED_TAKEN = (
    "EXISTS (SELECT 1 FROM annotations a JOIN archive_marks m ON m.rec_id=a.id "
    "WHERE a.rowid=NEW.rowid OR a.id=NEW.id "
    "OR (NEW.ingest_key IS NOT NULL AND a.ingest_key=NEW.ingest_key))"
)
_REPLY_ARCHIVED_TAKEN = (
    "EXISTS (SELECT 1 FROM archive_marks WHERE rec_id=NEW.annotation_id) OR "
    "EXISTS (SELECT 1 FROM annotation_replies r JOIN archive_marks m "
    "ON m.rec_id=r.annotation_id WHERE r.reply_id=NEW.reply_id)"
)
# (table, the archived row an INSERT would take the place of, and an UPDATE).
_V13_LEGACY_NO_REPLACE = (
    (
        "annotations",
        _ANN_ARCHIVED_TAKEN,
        "NEW.rowid IS NOT OLD.rowid OR EXISTS (SELECT 1 FROM annotations a "
        "JOIN archive_marks m ON m.rec_id=a.id WHERE a.rowid IS NOT OLD.rowid "
        "AND (a.rowid=NEW.rowid OR a.id=NEW.id OR (NEW.ingest_key IS NOT NULL "
        "AND a.ingest_key=NEW.ingest_key)))",
    ),
    (
        "annotation_replies",
        _REPLY_ARCHIVED_TAKEN,
        "NEW.rowid IS NOT OLD.rowid OR EXISTS (SELECT 1 FROM archive_marks "
        "WHERE rec_id=NEW.annotation_id) OR EXISTS (SELECT 1 FROM "
        "annotation_replies r JOIN archive_marks m ON m.rec_id=r.annotation_id "
        "WHERE r.reply_id IS NOT OLD.reply_id AND r.reply_id=NEW.reply_id)",
    ),
    ("user_decisions", _V13_LEGACY_ARCHIVED, None),
    (
        "ruling_meta",
        "EXISTS (SELECT 1 FROM record_aliases a JOIN archive_marks m "
        "ON m.rec_id=a.rec_id WHERE a.alias=NEW.target)",
        None,
    ),
    ("decision_thread", _ARCHIVED_ID.format("NEW.decision_id"), None),
    ("main_decisions", _V13_LEGACY_ARCHIVED, None),
    ("main_decision_members", _ARCHIVED_ID.format("NEW.main_id"), None),
)
for _table, _replaces_archived, _replaces_archived_u in _V13_LEGACY_NO_REPLACE:
    V13_GUARDS += (
        f"CREATE TRIGGER IF NOT EXISTS {_table}_no_replace BEFORE INSERT ON {_table}\n"
        f"WHEN {_replaces_archived}\n"
        f"BEGIN SELECT RAISE(ABORT, 'an archived {_table} row is never replaced'); END",
    )
    if _replaces_archived_u is not None:
        V13_GUARDS += (
            f"CREATE TRIGGER IF NOT EXISTS {_table}_no_replace_u "
            f"BEFORE UPDATE ON {_table}\n"
            f"WHEN {_replaces_archived_u}\n"
            f"BEGIN SELECT RAISE(ABORT, 'an archived {_table} row is never "
            "replaced'); END",
        )
V13_GUARDS += (
    # An archive mark records which old row was archived, in which adoption,
    # and it is history: no edit, no delete, no replace.
    """CREATE TRIGGER IF NOT EXISTS archive_marks_immutable
BEFORE UPDATE ON archive_marks
BEGIN SELECT RAISE(ABORT, 'an archive mark is never edited'); END""",
    """CREATE TRIGGER IF NOT EXISTS archive_marks_no_delete
BEFORE DELETE ON archive_marks
BEGIN SELECT RAISE(ABORT, 'an archive mark is never deleted'); END""",
    """CREATE TRIGGER IF NOT EXISTS archive_marks_replace_refused
BEFORE INSERT ON archive_marks
WHEN EXISTS (SELECT 1 FROM archive_marks WHERE rec_id=NEW.rec_id
    OR rowid=NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'an archived archive_marks row is never replaced'); END""",
    # The alias that names an archived ruling is how `ruling_meta`, `#101` and
    # `decision:<scope>:<n>` find it: deleting or replacing it would unlock the
    # frozen row.
    """CREATE TRIGGER IF NOT EXISTS record_aliases_pinned_no_delete
BEFORE DELETE ON record_aliases
WHEN OLD.alias LIKE 'decision:%'
    OR OLD.rec_id IN (SELECT rec_id FROM archive_marks)
BEGIN SELECT RAISE(ABORT, 'an archived ruling keeps its alias'); END""",
    """CREATE TRIGGER IF NOT EXISTS record_aliases_pinned_no_update
BEFORE UPDATE ON record_aliases
WHEN OLD.alias LIKE 'decision:%'
    OR OLD.rec_id IN (SELECT rec_id FROM archive_marks)
    OR EXISTS (SELECT 1 FROM record_aliases a WHERE a.rowid IS NOT OLD.rowid
        AND (a.alias=NEW.alias OR a.rowid=NEW.rowid)
        AND (a.alias LIKE 'decision:%'
            OR a.rec_id IN (SELECT rec_id FROM archive_marks)))
BEGIN SELECT RAISE(ABORT, 'an archived ruling keeps its alias'); END""",
    """CREATE TRIGGER IF NOT EXISTS record_aliases_pinned_no_replace
BEFORE INSERT ON record_aliases
WHEN EXISTS (SELECT 1 FROM record_aliases a WHERE (a.alias=NEW.alias
    OR a.rowid=NEW.rowid) AND (a.alias LIKE 'decision:%'
    OR a.rec_id IN (SELECT rec_id FROM archive_marks)))
BEGIN SELECT RAISE(ABORT, 'an archived ruling keeps its alias'); END""",
)
V13_GUARD_TRIGGERS = tuple(statement.split()[5] for statement in V13_GUARDS)
V13_STATEMENTS += V13_GUARDS

V13_COLUMNS = (
    # The user's words a round was closed on (NULL for rounds closed before).
    (
        "discussion_rounds",
        "close_words",
        "INTEGER REFERENCES user_words(words_id)",
    ),
    # The user's words a glossary term was agreed on.
    ("glossary_terms", "words_id", "INTEGER REFERENCES user_words(words_id)"),
)

# (rel, source kind, destination kind) a link may have.
_REVIEWED = ("ruling", "decision", "question", "risk")
LINK_RULES = tuple(
    [
        (rel, "finding", dst)
        for rel in ("supports", "contradicts")
        for dst in ("decision", "ruling", "question", "risk")
    ]
    + [("tests", "plan", dst) for dst in ("decision", "question")]
    + [("produced", "plan", "finding")]
    + [("supersedes", kind, kind) for kind in (*_REVIEWED, "finding")]
    + [("supersedes", "decision", "question")]
    + [("supersedes", kind, "archive") for kind in _REVIEWED]
    + [
        ("depends-on", "decision", "decision"),
        ("depends-on", "decision", "ruling"),
        ("depends-on", "risk", "decision"),
        ("depends-on", "question", "decision"),
    ]
    + [
        ("raised-in", src, dst)
        for src in (*_REVIEWED, "finding")
        for dst in ("topic", "document", "annotation", "finding", "plan")
    ]
)

# The choices the user makes when publishing a batch of annotations. The
# labels are page text, kept as data beside the code.
BATCH_ACTIONS_FILE = Path(__file__).parent / "methodology_data" / "batch_actions.json"
BATCH_ACTION_COLUMNS = (
    "action_key",
    "label",
    "delivers",
    "needs_text",
    "ordinal",
    "enabled",
)

# Publishing by category has fixed delivery rules, so its instructions use
# reserved internal keys instead of the user's editable options. Keys outside
# ACTION_KEY's alphabet can never be created or changed by `batch-actions set`;
# the rows exist so `batch_instructions.action_key`'s foreign key holds, and
# the dialog never lists them (their keys start with `category:`).
CATEGORY_ACTIONS = {
    "read": "category:read",
    "dispatch": "category:dispatch",
    "revise": "category:revise",
    "note": "category:note",
}
CATEGORY_DELIVERIES = {
    "read": "ack",
    "dispatch": "any",
    "revise": "version",
    "note": "none",
}
CATEGORY_ACTION_ROWS = {
    key: {
        "action_key": key,
        "label": name,
        "delivers": CATEGORY_DELIVERIES[name],
        "needs_text": 0,
        "enabled": 1,
    }
    for name, key in CATEGORY_ACTIONS.items()
}
# Publishing with the request dialog (rewrite / research / a note) uses one
# reserved row too: its instruction carries the request itself
# (`batch_instructions.request_json`), and any delivery kind closes it. The
# key has a colon, so it can never collide with a user's option (`ACTION_KEY`
# in methodology_store: `[a-z][a-z0-9-]*`).
REQUEST_ACTION = "request:send"
REQUEST_ACTION_ROW = {
    "action_key": REQUEST_ACTION,
    "label": "request",
    "delivers": "any",
    "needs_text": 0,
    "enabled": 1,
}
# Every reserved key: never an option of the dialog, never taken by a user's
# option, its delivery rules fixed in code.
RESERVED_ACTION_ROWS = {**CATEGORY_ACTION_ROWS, REQUEST_ACTION: REQUEST_ACTION_ROW}


def batch_actions():
    """The initial `batch_actions` rows, in BATCH_ACTION_COLUMNS order."""
    rows = json.loads(BATCH_ACTIONS_FILE.read_text(encoding="utf-8"))
    return [tuple(row[c] for c in BATCH_ACTION_COLUMNS) for row in rows]


# Tables whose rows the v13 step writes by itself: configuration and copies of
# document text. Rows in any other v13 table were written by the new model.
V13_SEEDED_TABLES = ("link_rules", "batch_actions", "doc_texts")
V13_TABLES = tuple(
    name
    for statement in V13_STATEMENTS
    if statement.startswith("CREATE TABLE")
    for name in [statement.split()[5].split("(")[0]]
)


_TEXTLESS_VERSIONS = (
    "FROM doc_versions v WHERE NOT EXISTS "
    "(SELECT 1 FROM doc_texts t WHERE t.sha256=v.sha256)"
)


def _regular_file_bytes(path):
    """The bytes of the regular file at `path`, or None when it is missing,
    cannot be read or is not a regular file (a FIFO, directory or device is
    never read, so reading never blocks)."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    except (OSError, ValueError):
        return None
    with os.fdopen(fd, "rb") as handle:
        try:
            # The path may have been swapped between stat and open.
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            return handle.read()
        except OSError:
            return None


# The open-time steps (`_ensure_guards`, `backfill_doc_texts`,
# `mark_instructions_since`) wait at most this long for the write lock; a store
# another connection is writing, or one this process may only read, is left
# for a later open.
OPEN_LOCK_SECONDS = 0.25
_LOCK_REFUSED = ("SQLITE_BUSY", "SQLITE_LOCKED", "SQLITE_READONLY")


def _enable_wal(conn):
    """`PRAGMA journal_mode=WAL`, retried while another connection switches the
    same file at the same moment: SQLite then answers "database is locked" at
    once, without waiting for the busy timeout."""
    deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as error:
            busy = str(getattr(error, "sqlite_errorname", "")).startswith(
                "SQLITE_BUSY"
            )
            if not busy or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def _read_only(error):
    """Whether a sqlite3 error says the store (its file or its directory)
    cannot be written by this connection."""
    return str(getattr(error, "sqlite_errorname", "")).startswith("SQLITE_READONLY")


def _write_if_free(conn, work):
    """Run `work()` in a `BEGIN IMMEDIATE` transaction taken within
    OPEN_LOCK_SECONDS. Returns `(True, its result)` once committed, or
    `(False, None)` with nothing written when the lock is held elsewhere or a
    statement (BEGIN, any in `work`, COMMIT) finds the store read-only;
    another error is rolled back and raised."""
    timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute(f"PRAGMA busy_timeout={int(OPEN_LOCK_SECONDS * 1000)}")
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        if not str(getattr(error, "sqlite_errorname", "")).startswith(_LOCK_REFUSED):
            raise
        return False, None
    finally:
        conn.execute(f"PRAGMA busy_timeout={int(timeout)}")
    try:
        result = work()
        conn.execute("COMMIT")
    except BaseException as error:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(error, sqlite3.OperationalError) and _read_only(error):
            return False, None
        raise
    return True, result


def _read_revisions(store):
    """The revision files of the versions that have no stored text.

    Returns `(texts, missing)`: the bytes by sha256 of every file that matches
    its sha256, and the versions whose file is missing or does not match.
    """
    revisions = Path(store.path).parent / "revisions"
    texts, missing = {}, []
    for row in store.conn.execute(
        f"SELECT doc_id, version_seq, sha256 {_TEXTLESS_VERSIONS} "
        "ORDER BY doc_id, version_seq"
    ).fetchall():
        doc_id, seq, sha = row[0], row[1], row[2]
        if sha in texts:
            continue
        problem = None
        raw = _regular_file_bytes(revisions / f"{sha}.md")
        if raw is None:
            problem = "missing"
        elif hashlib.sha256(raw).hexdigest() != sha:
            problem = "sha-mismatch"
        if problem:
            missing.append(
                {"doc_id": doc_id, "version_seq": seq, "sha256": sha, "reason": problem}
            )
        else:
            texts[sha] = raw
    return texts, missing


def _v13_backfill_texts(store):
    """Copy the bytes of each version without stored text from
    `revisions/<sha>.md` into `doc_texts`; a stored text is never rewritten.

    Returns the versions whose file is missing or does not match its sha256,
    or None for a store in memory (no state directory to read).
    """
    if str(store.path) == ":memory:":
        return None
    texts, missing = _read_revisions(store)
    at = now_iso()
    store.conn.executemany(
        "INSERT INTO doc_texts(sha256, body, size, stored_at) "
        "SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM doc_texts WHERE sha256=?)",
        [(sha, raw, len(raw), at, sha) for sha, raw in texts.items()],
    )
    return missing


def _missing_texts_value(missing):
    """`meta.v13_missing_texts` for these versions: absent when none is."""
    return dump(missing) if missing else None


def _record_missing_texts(store, missing):
    """Make `meta.v13_missing_texts` list `missing`; True if it changed."""
    value = _missing_texts_value(missing)
    if store.meta_get("v13_missing_texts") == value:
        return False
    if value is None:
        store.conn.execute("DELETE FROM meta WHERE key='v13_missing_texts'")
    else:
        store.meta_set("v13_missing_texts", value)
    return True


def _texts_incomplete(missing):
    MIGRATION_NOTICES.append(
        {
            "code": "STORE_MIGRATION_INCOMPLETE",
            "message": (
                f"{len(missing)} document version(s) have no stored text: the "
                "revision file is missing or does not match its sha256; "
                "listed in meta v13_missing_texts"
            ),
        }
    )


def backfill_doc_texts(store):
    """Store the text of every document version that has none yet.

    `AnnotationStore.open` runs this on every v13 store, so versions published
    by code that writes only `revisions/`, versions brought in by
    `restore-store`, and revision files repaired after
    STORE_MIGRATION_INCOMPLETE get their text, and `meta.v13_missing_texts`
    stays current. A normal open costs one query. Only regular files are
    read. The write lock is taken only when there is a text to store or the
    missing list changed, and only if it is free within OPEN_LOCK_SECONDS;
    otherwise, or when the store is read-only to this process, nothing is
    written and a later open does the work. Under the lock the work is done
    again, so two processes opening at once store each text once.
    """
    if str(store.path) == ":memory:":
        return
    conn = store.conn
    if (
        store.meta_get("v13_missing_texts") is None
        and not conn.execute(f"SELECT 1 {_TEXTLESS_VERSIONS} LIMIT 1").fetchone()
    ):
        return
    texts, missing = _read_revisions(store)
    if not texts and _missing_texts_value(missing) == store.meta_get(
        "v13_missing_texts"
    ):
        return

    def work():
        missing = _v13_backfill_texts(store)
        return missing, _record_missing_texts(store, missing)

    done, result = _write_if_free(conn, work)
    if not done:
        return
    missing, changed = result
    if missing and changed:
        _texts_incomplete(missing)


def _ensure_guards(store):
    """Create guards added after the current store was migrated.

    A store that predates the guards gains them here through
    `CREATE TRIGGER IF NOT EXISTS`, without a backup or schema version change.
    A store that has them all costs one query. The write lock is
    taken only if it is free within OPEN_LOCK_SECONDS; otherwise, or when
    the store is read-only to this process, the store is left as it is for a
    later open (returns False).
    """
    conn = store.conn
    # Guards are installed only once the store has reached the version
    # that introduced them: the v15 guards reference columns/tables of
    # the v15 rebuild, so installing them on a pre-v15 store (e.g. one
    # whose version was rolled back for a migration test) breaks that
    # rebuild's DROP/RENAME.
    version = int(store.meta_get("schema_version") or 1)
    guard_groups = [
        group
        for minimum, group in (
            (13, (V13_GUARDS, V13_GUARD_TRIGGERS)),
            (14, (V14_GUARDS, V14_GUARD_TRIGGERS)),
            (15, (V15_GUARDS, V15_GUARD_TRIGGERS)),
        )
        if version >= minimum
    ]
    guards = tuple(
        statement for statements, _ in guard_groups for statement in statements
    )
    triggers = tuple(name for _, names in guard_groups for name in names)
    names = ",".join("?" for _ in triggers)
    present = conn.execute(
        "SELECT count(*) FROM sqlite_master "
        f"WHERE type='trigger' AND name IN ({names})",
        triggers,
    ).fetchone()[0]
    if present == len(triggers):
        return False

    def work():
        for statement in guards:
            conn.execute(statement)

    return _write_if_free(conn, work)[0]


# When code that asks for an instruction on publishing first opened the store:
# a batch of annotations published from then on without an instruction (by a
# process running older code, which shows no options dialog) is listed as
# uninstructed; one published before is history.
INSTRUCTIONS_SINCE = "batch_instructions_since"


def mark_instructions_since(store):
    """Write `meta.batch_instructions_since` (the time now) when the store has
    none. `AnnotationStore.open` runs this; the write lock is taken only if
    it is free within OPEN_LOCK_SECONDS, otherwise, or when the store is
    read-only to this process, a later open writes it. A store that has it
    costs one query."""
    if store.meta_get(INSTRUCTIONS_SINCE) is not None:
        return

    def work():
        if store.meta_get(INSTRUCTIONS_SINCE) is None:
            store.meta_set(INSTRUCTIONS_SINCE, now_iso())

    _write_if_free(store.conn, work)


def _migrate_v12_to_v13(store, *, record_event=True):
    """Additive and idempotent: the methodology record model.

    The schema version is read again under the write lock, so a store another
    process migrated meanwhile is left alone (returns False). Existing rows are
    never changed; topics, documents and published annotations get their
    `records` rows.
    """
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 13:
            return False
        for statement in V13_STATEMENTS:
            conn.execute(statement)
        for table, column, declaration in V13_COLUMNS:
            if column not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        conn.executemany(
            "INSERT INTO link_rules(rel, src_kind, dst_kind) SELECT ?,?,? "
            "WHERE NOT EXISTS (SELECT 1 FROM link_rules WHERE rel=? AND src_kind=? "
            "AND dst_kind=?)",
            [rule + rule for rule in LINK_RULES],
        )
        conn.executemany(
            f"INSERT OR IGNORE INTO batch_actions({','.join(BATCH_ACTION_COLUMNS)}) "
            "VALUES(?,?,?,?,?,?)",
            batch_actions(),
        )
        for sql in (
            "SELECT topic_id, 'topic', title, created_at FROM discussion_topics "
            "ORDER BY topic_id",
            "SELECT doc_id, 'document', title, created_at FROM discussion_docs "
            "ORDER BY doc_id",
            "SELECT id, 'annotation', '', created_at FROM annotations "
            "WHERE visibility='published' ORDER BY number",
        ):
            conn.executemany(
                "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
                "SELECT ?,?,?,?,'migration' WHERE NOT EXISTS "
                "(SELECT 1 FROM records WHERE rec_id=?)",
                [(*r, r[0]) for r in conn.execute(sql).fetchall()],
            )
        missing = _v13_backfill_texts(store)
        if missing is not None:
            _record_missing_texts(store, missing)
        store.meta_set("schema_version", "13")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 12},
                {"schema_version": 13},
            )
    if missing:
        _texts_incomplete(missing)
    return True


V14_GUARDS = (
    """CREATE TRIGGER IF NOT EXISTS plan_links_methodology_words_insert
BEFORE INSERT ON plan_links
WHEN NEW.origin='methodology' AND NEW.words_id IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'methodology plan links cannot carry user words'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_methodology_words_update
BEFORE UPDATE ON plan_links
WHEN NEW.origin='methodology' AND NEW.words_id IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'methodology plan links cannot carry user words'); END""",
)
V14_GUARD_TRIGGERS = tuple(statement.split()[5] for statement in V14_GUARDS)

V14_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS plan_links(
    plan_id TEXT NOT NULL PRIMARY KEY REFERENCES records(rec_id),
    origin TEXT NOT NULL CHECK(origin IN ('methodology','user-request')),
    prediction TEXT NOT NULL DEFAULT '',
    words_id INTEGER REFERENCES user_words(words_id),
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    CHECK(origin!='methodology' OR length(trim(prediction))>0),
    CHECK(origin!='methodology' OR words_id IS NULL),
    CHECK(origin!='user-request' OR words_id IS NOT NULL))""",
    """CREATE TABLE IF NOT EXISTS plan_exemptions(
    note_id TEXT NOT NULL PRIMARY KEY,
    noted_at TEXT NOT NULL)""",
    """CREATE TRIGGER IF NOT EXISTS plan_exemptions_frozen
BEFORE UPDATE ON plan_exemptions
BEGIN SELECT RAISE(ABORT, 'exemptions are fixed at migration'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_exemptions_no_delete
BEFORE DELETE ON plan_exemptions
BEGIN SELECT RAISE(ABORT, 'exemptions are fixed at migration'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_exemptions_insert_once
BEFORE INSERT ON plan_exemptions
WHEN EXISTS (SELECT 1 FROM plan_exemptions
             WHERE note_id=NEW.note_id OR rowid=NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'exemptions are fixed at migration'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_frozen
BEFORE UPDATE ON plan_links
BEGIN SELECT RAISE(ABORT, 'plan link provenance is fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_no_delete
BEFORE DELETE ON plan_links
BEGIN SELECT RAISE(ABORT, 'plan link provenance is fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_insert_once
BEFORE INSERT ON plan_links
WHEN EXISTS (SELECT 1 FROM plan_links WHERE plan_id=NEW.plan_id OR rowid=NEW.rowid)
BEGIN SELECT RAISE(ABORT, 'plan link provenance is fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_plan
BEFORE INSERT ON plan_links
WHEN NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.plan_id AND kind='plan')
  OR EXISTS (SELECT 1 FROM plan_exemptions WHERE note_id=NEW.plan_id)
BEGIN SELECT RAISE(ABORT, 'plan links require a nonexempt plan record'); END""",
    """CREATE TRIGGER IF NOT EXISTS plan_links_user_words
BEFORE INSERT ON plan_links
WHEN NEW.origin='user-request' AND NOT EXISTS (
    SELECT 1 FROM user_words WHERE words_id=NEW.words_id AND kind IN ('quote','choice'))
BEGIN SELECT RAISE(ABORT, 'a plan request requires the user quote or choice'); END""",
    *V14_GUARDS,
)

PLAN_EXEMPTION_WARNING = (
    "The migration found no workflow IDs to exempt. Check the sibling decision "
    "store. Before approving an existing plan, record its methodology link or "
    "the user's request."
)


def workflow_note_ids(directory: Path) -> list[str]:
    """Read the existing workflow identities without opening a decision writer."""
    path = directory / "decisions.sqlite"
    if not path.is_file():
        return []
    uri = f"{path.as_uri()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow'"
        ).fetchone():
            return []
        return [row[0] for row in conn.execute("SELECT id FROM workflow ORDER BY id")]


def seed_workflow_exemptions(store):
    """Freeze the sibling decision store's current workflow IDs."""
    note_ids = workflow_note_ids(store.path.parent)
    at = now_iso()
    store.conn.executemany(
        "INSERT INTO plan_exemptions(note_id, noted_at) SELECT ?,? "
        "WHERE NOT EXISTS (SELECT 1 FROM plan_exemptions WHERE note_id=?)",
        [(note_id, at, note_id) for note_id in note_ids],
    )
    return note_ids


def _migrate_v13_to_v14(store, *, record_event=True, seed_exemptions=True):
    """Freeze the existing workflow identities and add plan link provenance."""
    conn = store.conn
    seed = seed_exemptions and store.path != Path(":memory:")
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 14:
            return False
        for statement in V14_STATEMENTS:
            conn.execute(statement)
        # Older projections try inserting records already supplied by restore
        # or by a prior publication, which the insert guards reject.
        for statement in RECORD_PROJECTIONS:
            name = statement.split()[5]
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            conn.execute(statement)
        note_ids = seed_workflow_exemptions(store) if seed else []
        if record_event:
            store.event(
                "store", "annotations", "migrate",
                {"schema_version": 13}, {"schema_version": 14},
            )
        store.meta_set("schema_version", "14")
    if record_event and seed and not note_ids:
        MIGRATION_NOTICES.append(
            {"code": "LOOP.EXEMPTION_EMPTY", "message": PLAN_EXEMPTION_WARNING}
        )
    return True


def methodology_rows(store):
    """The methodology tables with rows that a legacy restore cannot carry.

    The step's own rows do not count: link rules, batch actions, copies of
    document text, and the `records` rows of topics, documents and annotations.
    Legacy replacement preserves plan exemptions in place.
    """
    tables = {
        r[0] for r in store.conn.execute("SELECT name FROM sqlite_master")
    }
    found = []
    for table in (
        *V13_TABLES, "plan_links", "blueprint_versions",
        "blueprint_comments", "blueprint_step_hints", "doc_attachments",
        "writing_rules",
    ):
        if table not in tables or table in V13_SEEDED_TABLES:
            continue
        where = (
            " WHERE kind NOT IN ('topic','document','annotation')"
            if table == "records"
            else ""
        )
        if store.conn.execute(f"SELECT 1 FROM {table}{where} LIMIT 1").fetchone():
            found.append(table)
    return found


def drain_migration_notices():
    notices = list(MIGRATION_NOTICES)
    MIGRATION_NOTICES.clear()
    return notices


V15_ANNOTATION_COLUMNS = (
    "number", "id", "doc_id", "version_seq", "version_sha256", "topic_id",
    "target", "scope_kind", "scope_id", "local_no", "origin", "confirmation",
    "recorded_by", "corrects", "edit_json", "ingest_key", "user_rev",
    "status_by", "status_basis", "round_no", "batch_id", "kind", "visibility",
    "status", "anchor_json", "body", "author_type", "author_id",
    "author_model", "decision_scope", "decision_number", "created_at",
    "updated_at", "published_at", "version", "attribution", "user_attributed",
    "handled_at", "handled_by",
)
V15_DOC_COLUMNS = (
    "doc_id", "topic_id", "doc_kind", "slug", "title", "file_key", "seq",
    "sub_seq", "round_no", "disk_sha256", "current_version_seq",
    "current_sha256", "created_at", "updated_at", "version", "note_uid",
)
V15_DOCS_DDL = """CREATE TABLE discussion_docs_v15(
    doc_id TEXT PRIMARY KEY,
    topic_id TEXT REFERENCES discussion_topics(topic_id),
    doc_kind TEXT NOT NULL CHECK(doc_kind IN ('summary','report','note',
        'plan','evidence','result','analysis')),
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
    note_uid TEXT,
    UNIQUE(topic_id, seq, sub_seq),
    CHECK((doc_kind IN ('summary','report','note')) = (topic_id IS NOT NULL)))"""
V15_COUNTERS_DDL = """CREATE TABLE IF NOT EXISTS counters(
    name TEXT NOT NULL PRIMARY KEY CHECK(length(trim(name)) > 0),
    next_no INTEGER NOT NULL CHECK(next_no >= 1))"""
V15_ANNOTATIONS_DDL = """CREATE TABLE annotations_v15(
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    doc_id TEXT REFERENCES discussion_docs(doc_id),
    version_seq INTEGER,
    version_sha256 TEXT,
    topic_id TEXT REFERENCES discussion_topics(topic_id),
    target TEXT NOT NULL DEFAULT 'doc',
    scope_kind TEXT NOT NULL CHECK(scope_kind IN ('doc','topic')),
    scope_id TEXT NOT NULL CHECK(length(trim(scope_id)) > 0),
    local_no INTEGER NOT NULL CHECK(local_no >= 1),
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
    attribution TEXT CHECK(attribution IS NULL OR attribution IN ('marked','assumed')),
    user_attributed TEXT, handled_at TEXT, handled_by TEXT,
    CHECK ((target='doc' AND doc_id IS NOT NULL AND version_seq
IS NOT NULL AND version_sha256 IS NOT NULL) OR (target!='doc'
AND doc_id IS NULL AND version_seq IS NULL AND version_sha256
IS NULL)),
    CHECK (kind='edit_suggestion' OR length(trim(body)) > 0),
    CHECK ((scope_kind='doc') = (doc_id IS NOT NULL)),
    CHECK (scope_id = CASE WHEN doc_id IS NOT NULL THEN doc_id ELSE topic_id END),
    CHECK (doc_id IS NOT NULL OR topic_id IS NOT NULL),
    CHECK (target='doc' OR scope_kind='topic'),
    UNIQUE (scope_kind, scope_id, local_no),
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
)"""
V15_PUBLISHED_IMMUTABLE_SQL = """CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id,
    doc_id,
    version_seq,
    version_sha256,
    scope_kind,
    scope_id,
    local_no,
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
END"""
CHANGED_TRIGGERS_V15 = frozenset(
    {
        "annotations_published_immutable",
        "annotations_agent_settle_requires_basis",
        "annotations_insert_agent_settle_requires_basis",
    }
)


V15_GUARDS = (
    """CREATE TRIGGER IF NOT EXISTS annotations_scope_immutable
BEFORE UPDATE OF scope_kind, scope_id, local_no ON annotations
WHEN NEW.scope_kind IS NOT OLD.scope_kind
    OR NEW.scope_id IS NOT OLD.scope_id
    OR NEW.local_no IS NOT OLD.local_no
BEGIN SELECT RAISE(ABORT, 'annotation scope is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_doc_topic_match_i
BEFORE INSERT ON annotations
WHEN NEW.doc_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM discussion_docs d
    WHERE d.doc_id=NEW.doc_id AND d.topic_id IS NEW.topic_id)
BEGIN SELECT RAISE(ABORT, 'annotation topic_id must match its document'); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_doc_topic_match_u
BEFORE UPDATE OF doc_id, topic_id ON annotations
WHEN NEW.doc_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM discussion_docs d
    WHERE d.doc_id=NEW.doc_id AND d.topic_id IS NEW.topic_id)
BEGIN SELECT RAISE(ABORT, 'annotation topic_id must match its document'); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_version_sha_match_i
BEFORE INSERT ON annotations
WHEN NEW.doc_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM doc_versions v
    WHERE v.doc_id=NEW.doc_id AND v.version_seq=NEW.version_seq
    AND v.sha256=NEW.version_sha256)
BEGIN SELECT RAISE(ABORT, 'annotation version_sha256 must match its version'); END""",
    """CREATE TRIGGER IF NOT EXISTS annotations_version_sha_match_u
BEFORE UPDATE OF doc_id, version_seq, version_sha256 ON annotations
WHEN NEW.doc_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM doc_versions v
    WHERE v.doc_id=NEW.doc_id AND v.version_seq=NEW.version_seq
    AND v.sha256=NEW.version_sha256)
BEGIN SELECT RAISE(ABORT, 'annotation version_sha256 must match its version'); END""",
    """CREATE TRIGGER IF NOT EXISTS counters_no_delete BEFORE DELETE ON counters
BEGIN SELECT RAISE(ABORT, 'counters only move forward'); END""",
    """CREATE TRIGGER IF NOT EXISTS counters_forward_only
BEFORE UPDATE OF next_no ON counters
WHEN NEW.next_no < OLD.next_no
BEGIN SELECT RAISE(ABORT, 'counters only move forward'); END""",
)
V15_GUARD_TRIGGERS = tuple(statement.split()[5] for statement in V15_GUARDS)


def _migrate_v14_to_v15(store, *, record_event=True):
    """Rebuild annotations and discussion_docs for doc-scoped numbering.

    Trigger carry-over: every trigger on the rebuilt tables is recreated
    from sqlite_master verbatim except the three in CHANGED_TRIGGERS_V15
    (published-immutable gains the scope columns; the two basis triggers
    gain the same-scope arm for NULL-topic Overview annotations). The
    sqlite_sequence high-water of annotations is preserved across the
    rebuild. Local numbers are backfilled in Python ordered by `number`
    within each scope, and `counters` is seeded from them.
    """
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 15:
                return False
            seq_row = conn.execute(
                "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
            ).fetchone()
            seq_high = int(seq_row[0]) if seq_row else 0
            # Drop every trigger on -- or referencing -- the rebuilt
            # tables before DROP/RENAME: a trigger left behind (above
            # all a v15 guard installed by an earlier open of a store
            # since rolled back below v15) makes the rename fail with
            # "no such table: main.discussion_docs". They are recreated
            # verbatim below, once both tables exist again.
            import re as _re

            dropped_triggers = [
                (name, sql)
                for name, tbl_name, sql in conn.execute(
                    "SELECT name, tbl_name, sql FROM sqlite_master "
                    "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
                )
                if tbl_name in ("discussion_docs", "annotations")
                or _re.search(r"\b(?:discussion_docs|annotations)\b", sql or "", _re.I)
            ]
            for trigger_name, _statement in dropped_triggers:
                conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(trigger_name)}")
            docs_indexes = [
                r[0]
                for r in conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' "
                    "AND tbl_name='discussion_docs' AND sql IS NOT NULL "
                    "ORDER BY name"
                )
            ]
            # discussion_docs: widened kinds, nullable topic, note_uid.
            conn.execute(V15_DOCS_DDL)
            old_doc_cols = [
                r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)")
            ]
            doc_copy = [c for c in old_doc_cols if c in V15_DOC_COLUMNS]
            conn.execute(
                f"INSERT INTO discussion_docs_v15 ({','.join(doc_copy)}) "
                f"SELECT {','.join(doc_copy)} FROM discussion_docs"
            )
            conn.execute("DROP TABLE discussion_docs")
            conn.execute("ALTER TABLE discussion_docs_v15 RENAME TO discussion_docs")
            for statement in docs_indexes:
                conn.execute(statement)
            # counters
            conn.execute(V15_COUNTERS_DDL)
            # annotations: backfill scopes in Python, ordered by number.
            old_ann_cols = [
                r[1] for r in conn.execute("PRAGMA table_info(annotations)")
            ]
            rows = [
                dict(r)
                for r in conn.execute("SELECT * FROM annotations ORDER BY number")
            ]
            per_scope = {}
            scope_by_number = {}
            for row in rows:
                if row.get("doc_id") is not None:
                    key = ("doc", row["doc_id"])
                else:
                    key = ("topic", row["topic_id"])
                per_scope[key] = per_scope.get(key, 0) + 1
                scope_by_number[row["number"]] = (*key, per_scope[key])
            conn.execute(V15_ANNOTATIONS_DDL)
            copy_cols = [c for c in old_ann_cols if c in V15_ANNOTATION_COLUMNS]
            value_cols = copy_cols + [
                c
                for c in ("scope_kind", "scope_id", "local_no")
                if c not in copy_cols
            ]
            # A store rolled back below v15 already carries scope
            # columns: keep their (authoritative) values, filling only
            # gaps from the backfill computed above.
            merged_rows = []
            for row in rows:
                computed = dict(
                    zip(
                        ("scope_kind", "scope_id", "local_no"),
                        scope_by_number[row["number"]],
                        strict=True,
                    )
                )
                merged = {
                    c: computed[c]
                    if c in computed and row.get(c) is None
                    else row.get(c)
                    for c in value_cols
                }
                merged_rows.append(tuple(merged[c] for c in value_cols))
            conn.executemany(
                f"INSERT INTO annotations_v15 ({','.join(value_cols)}) VALUES "
                f"({','.join('?' for _ in value_cols)})",
                merged_rows,
            )
            conn.execute("DROP TABLE annotations")
            conn.execute("ALTER TABLE annotations_v15 RENAME TO annotations")
            conn.execute(
                "CREATE INDEX idx_annotations_doc_ver ON annotations(doc_id, "
                "version_seq, visibility, status)"
            )
            conn.execute(
                "CREATE INDEX idx_annotations_batch ON annotations(batch_id)"
            )
            conn.execute(
                "CREATE INDEX idx_annotations_scope ON annotations(scope_kind, "
                "scope_id, status)"
            )
            for trigger_name, statement in dropped_triggers:
                if trigger_name not in CHANGED_TRIGGERS_V15:
                    conn.execute(statement)
            conn.execute(V15_PUBLISHED_IMMUTABLE_SQL)
            conn.execute(BASIS_TRIGGER_SQL)
            conn.execute(INSERT_BASIS_TRIGGER_SQL)
            for statement in V15_GUARDS:
                conn.execute(statement)
            # Seed counters from the backfilled data.
            for (scope_kind, scope_id), highest in sorted(per_scope.items()):
                store._seed_counter(f"ann:{scope_kind}:{scope_id}", highest + 1)
            doc_seed = 1
            for (doc_id,) in conn.execute(
                "SELECT doc_id FROM discussion_docs WHERE doc_id LIKE 'DOC-%'"
            ).fetchall():
                suffix = str(doc_id)[4:]
                if suffix.isdigit():
                    doc_seed = max(doc_seed, int(suffix) + 1)
            store._seed_counter("doc", doc_seed)
            # Preserve the AUTOINCREMENT high-water across the rebuild.
            max_number = int(
                conn.execute(
                    "SELECT COALESCE(MAX(number),0) FROM annotations"
                ).fetchone()[0]
            )
            restored_seq = max(seq_high, max_number)
            changed = conn.execute(
                "UPDATE sqlite_sequence SET seq=? WHERE name='annotations'",
                (restored_seq,),
            )
            if changed.rowcount == 0:
                conn.execute(
                    "INSERT INTO sqlite_sequence(name, seq) VALUES('annotations', ?)",
                    (restored_seq,),
                )
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            store.meta_set("schema_version", "15")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 14},
                    {"schema_version": 15},
                )
        return True
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


V16_CATEGORY_COLUMN = (
    "category TEXT DEFAULT 'read' CHECK(category IS NULL OR category IN "
    "('read','dispatch','revise','note'))"
)
# `delivers` gains `ack`: the reserved `category:read` row closes when the
# agent acknowledges it.
V16_BATCH_ACTIONS_DDL = """CREATE TABLE batch_actions_v16(
    action_key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    delivers TEXT NOT NULL CHECK(delivers IN ('version','document','any','none',
        'ack')),
    needs_text INTEGER NOT NULL DEFAULT 0 CHECK(needs_text IN (0,1)),
    ordinal INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)))"""
V16_PUBLISHED_IMMUTABLE_SQL = """CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id,
    doc_id,
    version_seq,
    version_sha256,
    scope_kind,
    scope_id,
    local_no,
    kind,
    anchor_json,
    body,
    author_type,
    author_id,
    author_model,
    category,
    created_at
ON annotations
WHEN OLD.visibility = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published annotation text and anchor are immutable');
END"""


def _migrate_v15_to_v16(store, *, record_event=True):
    """The annotation's category, and the reserved category options.

    `annotations.category` is additive and nullable with a default, so a row
    written before this step (or restored from an old backup) reads `read`.
    It joins the published-immutable trigger: a published annotation's
    category never changes. `batch_actions.delivers` gains `ack` for the
    reserved `category:read` row; a CHECK cannot be relaxed in place, so the
    table is rebuilt keeping every row (a user's renamed label stays), the
    seed file's rows and the reserved category rows are added with
    `INSERT OR IGNORE`, and every trigger on -- or referencing --
    `batch_actions` is recreated verbatim. The reserved rows take ordinals of
    their own below every option (a store may keep a UNIQUE index on
    `ordinal`, where one shared ordinal would drop three of them), and the
    step raises -- rolling back -- when a reserved row cannot be added.
    """
    conn = store.conn
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    legacy_alter_table = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 16:
                return False
            if "category" not in _columns(conn, "annotations"):
                conn.execute(
                    f"ALTER TABLE annotations ADD COLUMN {V16_CATEGORY_COLUMN}"
                )
            # Triggers on -- or referencing -- batch_actions are dropped before
            # the rebuild and recreated verbatim after it. A trigger left on
            # batch_actions disappears with the old table, and one on another
            # table (batch_instructions) that queries batch_actions makes the
            # ALTER TABLE ... RENAME fail.
            import re as _re

            dropped_triggers = [
                (name, sql)
                for name, tbl_name, sql in conn.execute(
                    "SELECT name, tbl_name, sql FROM sqlite_master "
                    "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
                )
                if tbl_name == "batch_actions"
                or _re.search(r"\bbatch_actions\b", sql or "", _re.I)
            ]
            for trigger_name, _statement in dropped_triggers:
                conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(trigger_name)}")
            indexes = [
                row[0]
                for row in conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' "
                    "AND tbl_name='batch_actions' AND sql IS NOT NULL"
                )
            ]
            old_columns = [
                r[1] for r in conn.execute("PRAGMA table_info(batch_actions)")
            ]
            conn.execute(V16_BATCH_ACTIONS_DDL)
            kept = [c for c in old_columns if c in BATCH_ACTION_COLUMNS]
            conn.execute(
                f"INSERT INTO batch_actions_v16 ({','.join(kept)}) "
                f"SELECT {','.join(kept)} FROM batch_actions"
            )
            conn.execute("DROP TABLE batch_actions")
            conn.execute("ALTER TABLE batch_actions_v16 RENAME TO batch_actions")
            for statement in indexes:
                conn.execute(statement)
            conn.executemany(
                f"INSERT OR IGNORE INTO batch_actions({','.join(BATCH_ACTION_COLUMNS)})"
                " VALUES(?,?,?,?,?,?)",
                batch_actions(),
            )
            # The reserved rows sit below every option in use and each takes an
            # ordinal of its own: a shared one would leave only the first of
            # them in a store with a UNIQUE index on `ordinal`.
            lowest = conn.execute(
                "SELECT COALESCE(MIN(ordinal), 0) FROM batch_actions"
            ).fetchone()[0]
            conn.executemany(
                f"INSERT OR IGNORE INTO batch_actions({','.join(BATCH_ACTION_COLUMNS)})"
                " VALUES(?,?,?,?,?,?)",
                [
                    (
                        key,
                        row["label"],
                        row["delivers"],
                        row["needs_text"],
                        lowest - len(CATEGORY_ACTION_ROWS) + index,
                        row["enabled"],
                    )
                    for index, (key, row) in enumerate(CATEGORY_ACTION_ROWS.items())
                ],
            )
            present = {
                row[0]
                for row in conn.execute(
                    "SELECT action_key FROM batch_actions WHERE action_key IN "
                    f"({','.join('?' for _ in CATEGORY_ACTION_ROWS)})",
                    tuple(CATEGORY_ACTION_ROWS),
                )
            }
            if present != set(CATEGORY_ACTION_ROWS):
                # Every category publish writes an instruction under its
                # reserved key, whose foreign key needs the row: a store
                # without all four cannot publish by category.
                raise sqlite3.IntegrityError(
                    "migration could not add the reserved category options: "
                    + ", ".join(sorted(set(CATEGORY_ACTION_ROWS) - present))
                )
            for _trigger_name, statement in dropped_triggers:
                conn.execute(statement)
            conn.execute("DROP TRIGGER IF EXISTS annotations_published_immutable")
            conn.execute(V16_PUBLISHED_IMMUTABLE_SQL)
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            store.meta_set("schema_version", "16")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 15},
                    {"schema_version": 16},
                )
        return True
    finally:
        conn.execute(f"PRAGMA legacy_alter_table={int(legacy_alter_table)}")
        conn.execute(f"PRAGMA foreign_keys={int(foreign_keys)}")


V17_ASK_COLUMN = "ask INTEGER NOT NULL DEFAULT 0"
# The reserved `request:send` publish row: its instruction carries the request
# itself, so no written text is needed and any delivery closes it.
V17_REQUEST_COLUMN = "request_json TEXT"
V17_PUBLISHED_IMMUTABLE_SQL = V16_PUBLISHED_IMMUTABLE_SQL.replace(
    "    category,\n    created_at",
    "    category,\n    ask,\n    created_at",
)


def _migrate_v16_to_v17(store, *, record_event=True):
    """The “ask now” annotation, the publish request and its reserved row.

    Three additive changes, no table is rebuilt: `annotations.ask` (a
    published annotation the user asked a question with, so the agent sees it
    at once instead of in a draft batch; it joins the published-immutable
    trigger, a published annotation's `ask` never changes),
    `batch_instructions.request_json` (the dialog's request:
    {"rewrite": bool, "research": bool, "note": str}), and the reserved
    `request:send` row of `batch_actions` the request instruction's foreign key
    needs. The row takes an ordinal below every option, as the category rows
    do (a store may keep a UNIQUE index on `ordinal`). A user's option keyed
    `request` is left untouched as an ordinary option: the reserved key has a
    colon, so the two can never name the same row.
    """
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 17:
            return False
        if "ask" not in _columns(conn, "annotations"):
            conn.execute(f"ALTER TABLE annotations ADD COLUMN {V17_ASK_COLUMN}")
        if "request_json" not in _columns(conn, "batch_instructions"):
            conn.execute(
                f"ALTER TABLE batch_instructions ADD COLUMN {V17_REQUEST_COLUMN}"
            )
        row = RESERVED_ACTION_ROWS[REQUEST_ACTION]
        if not conn.execute(
            "SELECT 1 FROM batch_actions WHERE action_key=?",
            (REQUEST_ACTION,),
        ).fetchone():
            lowest = conn.execute(
                "SELECT COALESCE(MIN(ordinal), 0) FROM batch_actions"
            ).fetchone()[0]
            columns = ",".join(BATCH_ACTION_COLUMNS)
            marks = ",".join("?" for _ in BATCH_ACTION_COLUMNS)
            conn.execute(
                f"INSERT OR IGNORE INTO batch_actions({columns}) VALUES({marks})",
                (
                    row["action_key"],
                    row["label"],
                    row["delivers"],
                    row["needs_text"],
                    lowest - 1,
                    row["enabled"],
                ),
            )
            if not conn.execute(
                "SELECT 1 FROM batch_actions WHERE action_key=?",
                (REQUEST_ACTION,),
            ).fetchone():
                raise sqlite3.IntegrityError(
                    "migration could not add the reserved request option"
                )
        conn.execute("DROP TRIGGER IF EXISTS annotations_published_immutable")
        conn.execute(V17_PUBLISHED_IMMUTABLE_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "17")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 16},
                {"schema_version": 17},
            )
    return True


V18_INTENT_COLUMN = (
    "intent TEXT CHECK(intent IS NULL OR intent IN "
    "('comment','question','revision','research'))"
)
V18_PUBLISHED_IMMUTABLE_SQL = V17_PUBLISHED_IMMUTABLE_SQL.replace(
    "    category,\n    ask,\n    created_at",
    "    category,\n    ask,\n    intent,\n    created_at",
)
# Per-annotation delivery outcomes (workflow v2 C) and the reader's per-
# thread read progress (workflow v2 D): `annotation_outcomes.seq` is the
# stable append order parallel to `annotation_replies.reply_id`;
# `annotation_reads.reply_seq` is the last reply the reader actually saw.
V18_TABLES_SQL = """CREATE TABLE IF NOT EXISTS annotation_outcomes(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT NOT NULL,
    target_json TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    user_rev INTEGER);
CREATE INDEX IF NOT EXISTS idx_outcomes_ann ON annotation_outcomes(annotation_id, seq);
CREATE TABLE IF NOT EXISTS annotation_reads(
    annotation_id TEXT PRIMARY KEY,
    reply_seq INTEGER NOT NULL);"""


def _migrate_v17_to_v18(store, *, record_event=True):
    """The annotation intent and the outcome/read tables (workflow v2).

    Additive only: `annotations.intent` (nullable; a legacy row reads NULL,
    no intent is backfilled from its category or the `ask` flag), the two
    new tables C and D append to/read from, and `intent` joining the
    published-immutable trigger (a published annotation's intent never
    changes, like its category and `ask`)."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 18:
            return False
        if "intent" not in _columns(conn, "annotations"):
            conn.execute(f"ALTER TABLE annotations ADD COLUMN {V18_INTENT_COLUMN}")
        _execute_schema(conn, V18_TABLES_SQL)
        conn.execute("DROP TRIGGER IF EXISTS annotations_published_immutable")
        conn.execute(V18_PUBLISHED_IMMUTABLE_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "18")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 17},
                {"schema_version": 18},
            )
    return True


# A document version's attached documents (schema v19): one row per slot of
# one parent version, pinning one fixed child version. The table is not a
# legacy table (`TABLES`): `methodology_export._record_tables()` carries it
# in `records.jsonl`, so a bundle restores it beside the documents it names.
# All link logic lives in `doc_supplements`; this step only adds the table.
V19_TABLES_SQL = """CREATE TABLE IF NOT EXISTS doc_supplements(
    parent_doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    parent_version_seq INTEGER NOT NULL,
    slot_no INTEGER NOT NULL CHECK(slot_no > 0),
    child_doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    child_version_seq INTEGER NOT NULL,
    owned INTEGER NOT NULL DEFAULT 0 CHECK(owned IN (0, 1)),
    PRIMARY KEY(parent_doc_id, parent_version_seq, slot_no),
    FOREIGN KEY(parent_doc_id, parent_version_seq)
        REFERENCES doc_versions(doc_id, version_seq),
    FOREIGN KEY(child_doc_id, child_version_seq)
        REFERENCES doc_versions(doc_id, version_seq),
    CHECK(child_doc_id != parent_doc_id));
CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_supplements_target
    ON doc_supplements(parent_doc_id, parent_version_seq,
        child_doc_id, child_version_seq);
CREATE INDEX IF NOT EXISTS idx_doc_supplements_child
    ON doc_supplements(child_doc_id, child_version_seq);"""


def _migrate_v18_to_v19(store, *, record_event=True):
    """The doc-supplements table (an attached-Markdown document's storage).

    Purely additive: one new table, no column, row or index of any existing
    table changes, so every pre-v19 store opens with its documents exactly
    as they were and simply has no supplements yet.
    """
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 19:
            return False
        _execute_schema(conn, V19_TABLES_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "19")
        if record_event:
            store.event(
                "store",
                "doc_supplements",
                "migrate",
                {"schema_version": 18},
                {"schema_version": 19},
            )
    return True


# The Ask recall exception (schema v20): one narrow, bound hole in the
# three published-annotation triggers. A published, independent
# (`batch_id IS NULL`), ui-origin, user-authored, open ask (`ask=1`) on a
# document version — with no reply, outcome, link, archive mark or record
# reference, not handled, not tied to a decision, not corrected, and not
# on an Overview document — may return to a draft in a draft batch on its
# own version, but only in the exact recall shape (same id, number,
# scope, document version, anchor, body, author and category; visibility
# and status draft, ask cleared, published_at cleared, version moved by
# exactly one) and only while the `recall-ask` annotation event that
# binds this row's before/after versions, intent and batch is present in
# the same transaction. The event is written first by `recall_ask`; its
# version binding makes it single-use (a published row never returns to
# the bound version), so a bare or unbound SQL rewrite still aborts, as
# does deleting a published annotation. Nothing else about a published
# row changes: the triggers are replaced, never disabled at runtime.
_RECALL_EVENT_SQL = """EXISTS (SELECT 1 FROM annotation_events e
    WHERE e.entity_type = 'annotation' AND e.entity_id = OLD.id
    AND e.action = 'recall-ask'
    AND json_extract(e.before, '$.version') = OLD.version
    AND json_extract(e.before, '$.visibility') = 'published'
    AND json_extract(e.after, '$.version') = NEW.version
    AND json_extract(e.after, '$.batch_id') = NEW.batch_id
    AND json_extract(e.after, '$.intent') IS NEW.intent
    AND json_extract(e.after, '$.visibility') = 'draft'
    AND json_extract(e.after, '$.status') = 'draft'
    AND json_extract(e.after, '$.ask') = 0)"""

RECALLABLE_ASK_SQL = """OLD.visibility = 'published' AND OLD.status = 'open'
    AND OLD.ask = 1 AND OLD.origin = 'ui' AND OLD.author_type = 'user'
    AND OLD.batch_id IS NULL AND OLD.target = 'doc'
    AND OLD.doc_id IS NOT NULL AND OLD.version_seq IS NOT NULL
    AND OLD.version_sha256 IS NOT NULL
    AND OLD.handled_at IS NULL AND OLD.decision_number IS NULL
    AND OLD.confirmation != 'corrected'
    AND NOT EXISTS (SELECT 1 FROM annotation_replies r
        WHERE r.annotation_id = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM annotation_outcomes o
        WHERE o.annotation_id = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM links l
        WHERE l.src = OLD.id OR l.dst = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM archive_marks m WHERE m.rec_id = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM records rc WHERE rc.archive_of = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM user_words w WHERE w.archive_ref = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM annotations a WHERE a.id != OLD.id
        AND (a.status_basis = OLD.id OR a.corrects = OLD.id))
    AND NOT EXISTS (SELECT 1 FROM review_marks rm
        WHERE rm.rec_id = OLD.id OR rm.source = OLD.id)
    AND EXISTS (SELECT 1 FROM discussion_docs d
        WHERE d.doc_id = OLD.doc_id
        AND d.doc_kind NOT IN ('plan', 'evidence', 'result', 'analysis'))"""

_RECALL_ELIGIBLE_SQL = RECALLABLE_ASK_SQL + """
    AND EXISTS (SELECT 1 FROM review_batches b
        WHERE b.batch_id = NEW.batch_id AND b.status = 'draft'
        AND b.doc_id = OLD.doc_id AND b.version_seq = OLD.version_seq
        AND b.version_sha256 = OLD.version_sha256)"""

_RECALL_RESULT_SQL = """NEW.visibility = 'draft' AND NEW.status = 'draft'
    AND NEW.ask = 0 AND NEW.published_at IS NULL
    AND NEW.version = OLD.version + 1
    AND NEW.intent IN ('comment', 'question', 'revision', 'research')
    AND NEW.id = OLD.id AND NEW.number = OLD.number AND NEW.doc_id = OLD.doc_id
    AND NEW.version_seq = OLD.version_seq
    AND NEW.version_sha256 = OLD.version_sha256
    AND NEW.scope_kind = OLD.scope_kind AND NEW.scope_id = OLD.scope_id
    AND NEW.local_no = OLD.local_no AND NEW.kind = OLD.kind
    AND NEW.anchor_json = OLD.anchor_json AND NEW.body = OLD.body
    AND NEW.author_type = OLD.author_type AND NEW.author_id = OLD.author_id
    AND NEW.author_model IS OLD.author_model
    AND NEW.category IS OLD.category
    AND NEW.created_at = OLD.created_at"""

_RECALL_OK_SQL = (
    f"COALESCE(({_RECALL_ELIGIBLE_SQL}\n    AND {_RECALL_RESULT_SQL}"
    f"\n    AND {_RECALL_EVENT_SQL}), 0)"
)

V20_PUBLISHED_IMMUTABLE_SQL = f"""CREATE TRIGGER annotations_published_immutable
BEFORE UPDATE OF id,
    doc_id,
    version_seq,
    version_sha256,
    scope_kind,
    scope_id,
    local_no,
    kind,
    anchor_json,
    body,
    author_type,
    author_id,
    author_model,
    category,
    ask,
    intent,
    created_at
ON annotations
WHEN OLD.visibility = 'published' AND NOT {_RECALL_OK_SQL}
BEGIN
    SELECT RAISE(ABORT, 'published annotation text and anchor are immutable');
END"""

V20_NO_UNPUBLISH_SQL = f"""CREATE TRIGGER annotations_no_unpublish
BEFORE UPDATE OF visibility ON annotations
WHEN OLD.visibility = 'published' AND NEW.visibility != 'published'
    AND NOT {_RECALL_OK_SQL}
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot revert to draft');
END"""

V20_STATUS_FLOW_SQL = f"""CREATE TRIGGER annotations_status_flow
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
    OR (OLD.status = 'open' AND NEW.status = 'draft' AND {_RECALL_OK_SQL})
)
BEGIN
    SELECT RAISE(ABORT, 'illegal annotation status transition');
END"""


def _migrate_v19_to_v20(store, *, record_event=True):
    """The Ask recall exception: the three published-annotation triggers.

    No table, column or row changes — only the bodies of
    `annotations_published_immutable`, `annotations_no_unpublish` and
    `annotations_status_flow` gain the single bound recall exception
    above, so every other published rewrite (text, anchor, intent, ask,
    visibility, status, deletion) still aborts exactly as before.
    """
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 20:
            return False
        for statement in (
            V20_PUBLISHED_IMMUTABLE_SQL,
            V20_NO_UNPUBLISH_SQL,
            V20_STATUS_FLOW_SQL,
        ):
            name = statement.split()[2]
            conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(name)}")
            conn.execute(statement)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "20")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 19},
                {"schema_version": 20},
            )
    return True


# Schema v21: the Methodology Blueprint. Ten additive tables only; no
# existing table, constraint or row changes. Snapshot child rows are
# immutable once written (a proposal edit is a new version row), a
# version row may move only proposed -> approved/rejected/replaced in a
# single transition, and child rows may be inserted only while their
# version is still proposed (restore loads each version as proposed,
# inserts its snapshot, then moves it to its final status).
V21_TABLES_SQL = """CREATE TABLE IF NOT EXISTS blueprint_versions(
    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    seq INTEGER NOT NULL UNIQUE,
    approved_version INTEGER UNIQUE,
    status TEXT NOT NULL CHECK(status IN
        ('proposed', 'approved', 'rejected', 'replaced')),
    based_on_version INTEGER REFERENCES blueprint_versions(version_id),
    author TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_event_seq INTEGER,
    approved_words_id INTEGER REFERENCES user_words(words_id),
    rejected_at TEXT,
    rejected_words_id INTEGER REFERENCES user_words(words_id),
    replaced_at TEXT,
    replaced_by_version INTEGER REFERENCES blueprint_versions(version_id),
    CHECK(status != 'approved' OR approved_words_id IS NOT NULL),
    CHECK(status != 'rejected' OR rejected_words_id IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_blueprint_one_proposed
    ON blueprint_versions(status) WHERE status='proposed';
CREATE TABLE IF NOT EXISTS blueprint_phases(
    version_id INTEGER NOT NULL REFERENCES blueprint_versions(version_id),
    phase_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    PRIMARY KEY(version_id, phase_key),
    UNIQUE(version_id, position));
CREATE TABLE IF NOT EXISTS blueprint_parts(
    version_id INTEGER NOT NULL REFERENCES blueprint_versions(version_id),
    part_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    PRIMARY KEY(version_id, part_key),
    UNIQUE(version_id, position));
CREATE TABLE IF NOT EXISTS blueprint_steps(
    version_id INTEGER NOT NULL REFERENCES blueprint_versions(version_id),
    step_key TEXT NOT NULL,
    phase_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    part_key TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    formula TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL CHECK(scope IN ('now', 'later')),
    extends_step_key TEXT,
    doc_id TEXT,
    doc_version_seq INTEGER,
    doc_section TEXT NOT NULL DEFAULT '',
    disagreement TEXT NOT NULL DEFAULT '',
    not_needed_reason TEXT NOT NULL DEFAULT '',
    text_confirmed_at TEXT,
    text_confirmed_event_seq INTEGER,
    PRIMARY KEY(version_id, step_key),
    UNIQUE(version_id, scope, phase_key, position),
    FOREIGN KEY(version_id, phase_key)
        REFERENCES blueprint_phases(version_id, phase_key),
    FOREIGN KEY(version_id, part_key) REFERENCES blueprint_parts(version_id, part_key),
    FOREIGN KEY(version_id, extends_step_key)
        REFERENCES blueprint_steps(version_id, step_key));
CREATE TABLE IF NOT EXISTS blueprint_step_phases(
    version_id INTEGER NOT NULL,
    step_key TEXT NOT NULL,
    phase_key TEXT NOT NULL,
    PRIMARY KEY(version_id, step_key, phase_key),
    FOREIGN KEY(version_id, step_key) REFERENCES blueprint_steps(version_id, step_key),
    FOREIGN KEY(version_id, phase_key)
        REFERENCES blueprint_phases(version_id, phase_key));
CREATE TABLE IF NOT EXISTS blueprint_step_records(
    version_id INTEGER NOT NULL,
    step_key TEXT NOT NULL,
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    role TEXT NOT NULL CHECK(role IN ('settles', 'constrains', 'open', 'risk')),
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(version_id, step_key, rec_id),
    FOREIGN KEY(version_id, step_key) REFERENCES blueprint_steps(version_id, step_key));
CREATE TABLE IF NOT EXISTS blueprint_record_groups(
    version_id INTEGER NOT NULL REFERENCES blueprint_versions(version_id),
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    group_key TEXT NOT NULL CHECK(group_key IN ('parked', 'principle', 'overtaken')),
    short_title TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(version_id, rec_id));
CREATE TABLE IF NOT EXISTS blueprint_record_titles(
    version_id INTEGER NOT NULL REFERENCES blueprint_versions(version_id),
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    short_title TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(version_id, rec_id));
CREATE TABLE IF NOT EXISTS blueprint_step_hints(
    hint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    rec_id TEXT NOT NULL REFERENCES records(rec_id),
    step_key TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(rec_id, step_key));
CREATE TABLE IF NOT EXISTS blueprint_comments(
    comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER REFERENCES blueprint_versions(version_id),
    target_kind TEXT NOT NULL CHECK(target_kind IN ('step', 'record')),
    target_key TEXT NOT NULL,
    words_id INTEGER NOT NULL REFERENCES user_words(words_id),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS blueprint_versions_no_delete
BEFORE DELETE ON blueprint_versions
BEGIN SELECT RAISE(ABORT, 'blueprint versions are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_phases_sealed_insert
BEFORE INSERT ON blueprint_phases
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_parts_sealed_insert
BEFORE INSERT ON blueprint_parts
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_steps_sealed_insert
BEFORE INSERT ON blueprint_steps
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_phases_sealed_insert
BEFORE INSERT ON blueprint_step_phases
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_records_sealed_insert
BEFORE INSERT ON blueprint_step_records
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_groups_sealed_insert
BEFORE INSERT ON blueprint_record_groups
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_titles_sealed_insert
BEFORE INSERT ON blueprint_record_titles
WHEN (SELECT status FROM blueprint_versions
      WHERE version_id = NEW.version_id) != 'proposed'
BEGIN SELECT RAISE(ABORT, 'blueprint snapshot is sealed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_versions_transition
BEFORE UPDATE ON blueprint_versions
WHEN OLD.status != 'proposed'
    OR NEW.status NOT IN ('approved', 'rejected', 'replaced')
    OR NEW.version_id IS NOT OLD.version_id
    OR NEW.seq IS NOT OLD.seq
    OR NEW.based_on_version IS NOT OLD.based_on_version
    OR NEW.author IS NOT OLD.author
    OR NEW.reason IS NOT OLD.reason
    OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT,
    'a blueprint version changes only from proposed'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_phases_immutable
BEFORE UPDATE ON blueprint_phases
BEGIN SELECT RAISE(ABORT, 'blueprint phases are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_phases_no_delete
BEFORE DELETE ON blueprint_phases
BEGIN SELECT RAISE(ABORT, 'blueprint phases are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_parts_immutable
BEFORE UPDATE ON blueprint_parts
BEGIN SELECT RAISE(ABORT, 'blueprint parts are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_parts_no_delete
BEFORE DELETE ON blueprint_parts
BEGIN SELECT RAISE(ABORT, 'blueprint parts are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_steps_immutable
BEFORE UPDATE ON blueprint_steps
BEGIN SELECT RAISE(ABORT, 'blueprint steps are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_steps_no_delete
BEFORE DELETE ON blueprint_steps
BEGIN SELECT RAISE(ABORT, 'blueprint steps are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_phases_immutable
BEFORE UPDATE ON blueprint_step_phases
BEGIN SELECT RAISE(ABORT, 'blueprint step phases are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_phases_no_delete
BEFORE DELETE ON blueprint_step_phases
BEGIN SELECT RAISE(ABORT, 'blueprint step phases are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_records_immutable
BEFORE UPDATE ON blueprint_step_records
BEGIN SELECT RAISE(ABORT, 'blueprint step records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_step_records_no_delete
BEFORE DELETE ON blueprint_step_records
BEGIN SELECT RAISE(ABORT, 'blueprint step records are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_groups_immutable
BEFORE UPDATE ON blueprint_record_groups
BEGIN SELECT RAISE(ABORT, 'blueprint record groups are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_groups_no_delete
BEFORE DELETE ON blueprint_record_groups
BEGIN SELECT RAISE(ABORT, 'blueprint record groups are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_titles_immutable
BEFORE UPDATE ON blueprint_record_titles
BEGIN SELECT RAISE(ABORT, 'blueprint record titles are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_record_titles_no_delete
BEFORE DELETE ON blueprint_record_titles
BEGIN SELECT RAISE(ABORT, 'blueprint record titles are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_comments_immutable
BEFORE UPDATE ON blueprint_comments
BEGIN SELECT RAISE(ABORT, 'blueprint comments are immutable'); END;
CREATE TRIGGER IF NOT EXISTS blueprint_comments_no_delete
BEFORE DELETE ON blueprint_comments
BEGIN SELECT RAISE(ABORT, 'blueprint comments are never deleted'); END;"""


def _migrate_v20_to_v21(store, *, record_event=True):
    """The Methodology Blueprint tables (schema v21). Purely additive."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 21:
            return False
        _execute_schema(conn, V21_TABLES_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "21")
        if record_event:
            store.event(
                "store",
                "blueprint",
                "migrate",
                {"schema_version": 20},
                {"schema_version": 21},
            )
    return True


def _migrate_v21_to_v22(store, *, record_event=True):
    """An optional short label on each Blueprint step (schema v22).

    One additive column: `blueprint_steps.short_label`, empty for every step
    already stored. The snapshot triggers only forbid UPDATE and DELETE, so the
    stored versions (and a waiting proposal) keep every value they had."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 22:
            return False
        if "short_label" not in _columns(conn, "blueprint_steps"):
            conn.execute(
                "ALTER TABLE blueprint_steps "
                "ADD COLUMN short_label TEXT NOT NULL DEFAULT ''"
            )
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "22")
        if record_event:
            store.event(
                "store",
                "blueprint",
                "migrate",
                {"schema_version": 21},
                {"schema_version": 22},
            )
    return True


V23_SOURCE_CHECK = (
    "CHECK(source IN ('publish','import','external_edit','external_snapshot',"
    "'initial','migration'))"
)


def _widen_version_source(create_sql):
    """`doc_versions` DDL with `source` widened to accept 'migration'."""
    widened, n = re.subn(
        r"CHECK\s*\(\s*source\s+IN\s*\([^)]*\)\s*\)",
        V23_SOURCE_CHECK,
        create_sql,
        count=1,
        flags=re.I,
    )
    if n != 1:
        raise sqlite3.IntegrityError("doc_versions source CHECK not found")
    renamed, n = re.subn(
        r'CREATE\s+TABLE\s+"?doc_versions"?',
        "CREATE TABLE doc_versions_v23",
        widened,
        count=1,
        flags=re.I,
    )
    if n != 1:
        raise sqlite3.IntegrityError("doc_versions DDL not recognised")
    return renamed


def _migrate_v22_to_v23(store, *, record_event=True):
    """The document carrier (schema v23).

    `discussion_docs` gains `carrier` ('file': the text lives in a vault
    file; 'sqlite': in `doc_texts`) and `fmt_json` (optional BOM/EOL
    metadata). Existing Overview rows (no topic) stay `file`; Methodology
    rows are `sqlite`. Status, plan id and note type are deliberately NOT
    columns: the frontmatter inside `doc_texts` stays the one source.
    `doc_versions.source` is widened to accept 'migration'; that table is
    rebuilt, with every index and trigger on or naming it recreated
    verbatim. `AnnotationStore.open` writes the `.v22.bak` copy first."""
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 23:
                return False
            cols = _columns(conn, "discussion_docs")
            if "carrier" not in cols:
                conn.execute(
                    "ALTER TABLE discussion_docs ADD COLUMN carrier TEXT NOT NULL "
                    "DEFAULT 'sqlite' CHECK(carrier IN ('sqlite','file'))"
                )
                conn.execute(
                    "UPDATE discussion_docs SET carrier='file' WHERE topic_id IS NULL"
                )
            if "fmt_json" not in cols:
                conn.execute(
                    "ALTER TABLE discussion_docs ADD COLUMN fmt_json TEXT NOT NULL "
                    "DEFAULT '{}'"
                )
            create_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='doc_versions'"
            ).fetchone()[0]
            if "'migration'" not in create_sql:
                dropped_triggers = [
                    (name, sql)
                    for name, tbl_name, sql in conn.execute(
                        "SELECT name, tbl_name, sql FROM sqlite_master "
                        "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
                    )
                    if tbl_name == "doc_versions"
                    or re.search(r"\bdoc_versions\b", sql or "", re.I)
                ]
                for trigger_name, _statement in dropped_triggers:
                    conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(trigger_name)}")
                indexes = [
                    r[0]
                    for r in conn.execute(
                        "SELECT sql FROM sqlite_master WHERE type='index' "
                        "AND tbl_name='doc_versions' AND sql IS NOT NULL "
                        "ORDER BY name"
                    )
                ]
                conn.execute("DROP TABLE IF EXISTS doc_versions_v23")
                conn.execute(_widen_version_source(create_sql))
                conn.execute(
                    "INSERT INTO doc_versions_v23 SELECT * FROM doc_versions"
                )
                conn.execute("DROP TABLE doc_versions")
                conn.execute("ALTER TABLE doc_versions_v23 RENAME TO doc_versions")
                for statement in indexes:
                    conn.execute(statement)
                for _name, statement in dropped_triggers:
                    conn.execute(statement)
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.IntegrityError("migration integrity check failed")
            store.meta_set("schema_version", "23")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 22},
                    {"schema_version": 23},
                )
        return True
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


V24_DOC_KIND_CHECK = (
    "CHECK(doc_kind IN ('summary','report','note','plan','evidence','result',"
    "'analysis','runs_doc'))"
)
V24_SOURCE_CHECK = (
    "CHECK(source IN ('publish','import','external_edit','external_snapshot',"
    "'initial','migration','edit'))"
)


def _rebuilt_ddl(create_sql, table, check_pattern, check_sql):
    """`CREATE TABLE <table>_v24` DDL with one CHECK clause replaced."""
    widened, n = re.subn(check_pattern, check_sql, create_sql, count=1, flags=re.I)
    if n != 1:
        raise sqlite3.IntegrityError(f"{table} CHECK not found")
    renamed, n = re.subn(
        rf'CREATE\s+TABLE\s+"?{table}"?',
        f"CREATE TABLE {table}_v24",
        widened,
        count=1,
        flags=re.I,
    )
    if n != 1:
        raise sqlite3.IntegrityError(f"{table} DDL not recognised")
    return renamed


def _migrate_v23_to_v24(store, *, record_event=True):
    """Edit and Runs-document kinds (schema v24).

    `discussion_docs.doc_kind` accepts 'runs_doc' (an analysis document of a
    run workspace, annotated in that workspace's own sidecar store) and
    `doc_versions.source` accepts 'edit' (a body edited in place). Both tables
    are rebuilt with every column, index, foreign key and trigger on or naming
    them recreated verbatim. `AnnotationStore.open` writes the `.v23.bak` copy
    first."""
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 24:
                return False
            tables = {
                name: sql
                for name, sql in conn.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='table' "
                    "AND name IN ('discussion_docs','doc_versions')"
                )
            }
            rebuild = {}
            if "'runs_doc'" not in tables["discussion_docs"]:
                rebuild["discussion_docs"] = _rebuilt_ddl(
                    tables["discussion_docs"],
                    "discussion_docs",
                    r"CHECK\s*\(\s*doc_kind\s+IN\s*\([^)]*\)\s*\)",
                    V24_DOC_KIND_CHECK,
                )
            if "'edit'" not in tables["doc_versions"]:
                rebuild["doc_versions"] = _rebuilt_ddl(
                    tables["doc_versions"],
                    "doc_versions",
                    r"CHECK\s*\(\s*source\s+IN\s*\([^)]*\)\s*\)",
                    V24_SOURCE_CHECK,
                )
            if rebuild:
                names = tuple(rebuild)
                dropped_triggers = [
                    (name, sql)
                    for name, tbl_name, sql in conn.execute(
                        "SELECT name, tbl_name, sql FROM sqlite_master "
                        "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
                    )
                    if tbl_name in names
                    or re.search(r"\b(?:discussion_docs|doc_versions)\b", sql, re.I)
                ]
                for trigger_name, _statement in dropped_triggers:
                    conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(trigger_name)}")
                indexes = [
                    r[0]
                    for r in conn.execute(
                        "SELECT sql FROM sqlite_master WHERE type='index' "
                        "AND tbl_name IN ({}) AND sql IS NOT NULL ORDER BY name".format(
                            ",".join("?" for _ in names)
                        ),
                        names,
                    )
                ]
                for table, ddl in rebuild.items():
                    conn.execute(f"DROP TABLE IF EXISTS {table}_v24")
                    conn.execute(ddl)
                    conn.execute(f"INSERT INTO {table}_v24 SELECT * FROM {table}")
                    conn.execute(f"DROP TABLE {table}")
                    conn.execute(f"ALTER TABLE {table}_v24 RENAME TO {table}")
                for statement in indexes:
                    conn.execute(statement)
                for _name, statement in dropped_triggers:
                    conn.execute(statement)
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.IntegrityError("migration integrity check failed")
            store.meta_set("schema_version", "24")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 23},
                    {"schema_version": 24},
                )
        return True
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


V25_SOURCE_KIND_CHECK = (
    "CHECK(kind IN ('plan-material','document','markdown','zotero','obsidian',"
    "'file','uri'))"
)
# A file ref snapshots its bytes at attach time (a uri ref is never fetched).
V25_SOURCE_SHA_CHECK = (
    "CHECK(kind NOT IN ('plan-material','markdown','obsidian','file') "
    "OR content_sha256 IS NOT NULL)"
)


def _migrate_v24_to_v25(store, *, record_event=True):
    """External source kinds (schema v25).

    `source_refs.kind` accepts 'file' (`<root-id>:<relpath>` under a registered
    external root; its sha256 is snapshotted at attach time) and 'uri' (an
    allowlisted link that is never fetched, so it has no sha256). The table is
    rebuilt with every index and trigger on or naming it recreated verbatim.
    `AnnotationStore.open` writes the `.v24.bak` copy first."""
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 25:
                return False
            create_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='source_refs'"
            ).fetchone()[0]
            if "'uri'" not in create_sql:
                ddl = _rebuilt_ddl(
                    create_sql,
                    "source_refs",
                    r"CHECK\s*\(\s*kind\s+IN\s*\([^)]*\)\s*\)",
                    V25_SOURCE_KIND_CHECK,
                )
                ddl, n = re.subn(
                    r"CHECK\s*\(\s*kind\s+NOT\s+IN\s*\([^)]*\)\s*"
                    r"OR\s+content_sha256\s+IS\s+NOT\s+NULL\s*\)",
                    V25_SOURCE_SHA_CHECK,
                    ddl,
                    count=1,
                    flags=re.I,
                )
                if n != 1:
                    raise sqlite3.IntegrityError("source_refs sha CHECK not found")
                ddl = ddl.replace("source_refs_v24", "source_refs_v25", 1)
                triggers = [
                    (name, sql)
                    for name, tbl_name, sql in conn.execute(
                        "SELECT name, tbl_name, sql FROM sqlite_master "
                        "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
                    )
                    if tbl_name == "source_refs"
                    or re.search(r"\bsource_refs\b", sql, re.I)
                ]
                for name, _statement in triggers:
                    conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(name)}")
                indexes = [
                    r[0]
                    for r in conn.execute(
                        "SELECT sql FROM sqlite_master WHERE type='index' "
                        "AND tbl_name='source_refs' AND sql IS NOT NULL "
                        "ORDER BY name"
                    )
                ]
                conn.execute("DROP TABLE IF EXISTS source_refs_v25")
                conn.execute(ddl)
                conn.execute("INSERT INTO source_refs_v25 SELECT * FROM source_refs")
                conn.execute("DROP TABLE source_refs")
                conn.execute("ALTER TABLE source_refs_v25 RENAME TO source_refs")
                for statement in indexes:
                    conn.execute(statement)
                for _name, statement in triggers:
                    conn.execute(statement)
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.IntegrityError("migration integrity check failed")
            store.meta_set("schema_version", "25")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {"schema_version": 24},
                    {"schema_version": 25},
                )
        return True
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def backfill_annotation_scopes(store):
    """Assign scopes/local numbers to any annotation row missing them and
    seed/raise counters to max(used)+1 per scope. Deterministic (ordered
    by `number`), writes no events (restore byte-identity), and assumes
    the caller holds the transaction (or autocommit). A no-op on a
    pre-v15 schema. Returns how many rows were assigned."""
    conn = store.conn
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "counters" not in tables or "annotations" not in tables:
        return 0
    cols = _columns(conn, "annotations")
    if not {"scope_kind", "scope_id", "local_no"} <= cols:
        return 0
    counters = dict(
        conn.execute("SELECT name, next_no FROM counters").fetchall()
    )
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT number, doc_id, topic_id, scope_kind, scope_id, local_no "
            "FROM annotations ORDER BY number"
        )
    ]
    per_scope = {}
    for row in rows:
        if row["scope_kind"] and row["scope_id"] and row["local_no"] is not None:
            key = (row["scope_kind"], row["scope_id"])
            per_scope[key] = max(per_scope.get(key, 0), int(row["local_no"]))
    assigned = 0
    for row in rows:
        if row["scope_kind"] and row["scope_id"] and row["local_no"] is not None:
            continue
        kind = row["scope_kind"] or ("doc" if row["doc_id"] else "topic")
        ident = row["scope_id"] or (row["doc_id"] if kind == "doc" else row["topic_id"])
        key = (kind, ident)
        floor = counters.get(f"ann:{kind}:{ident}", 1) - 1
        local_no = max(per_scope.get(key, 0), floor) + 1
        per_scope[key] = local_no
        conn.execute(
            "UPDATE annotations SET scope_kind=?, scope_id=?, local_no=? "
            "WHERE number=?",
            (kind, ident, local_no, row["number"]),
        )
        assigned += 1
    for (kind, ident), highest in sorted(per_scope.items()):
        store._seed_counter(f"ann:{kind}:{ident}", highest + 1)
    return assigned


def _scopes_need_backfill(store):
    conn = store.conn
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "counters" not in tables or "annotations" not in tables:
        return False
    if not {"scope_kind", "scope_id", "local_no"} <= _columns(conn, "annotations"):
        return False
    if conn.execute(
        "SELECT 1 FROM annotations WHERE scope_kind IS NULL OR scope_id IS NULL "
        "OR local_no IS NULL LIMIT 1"
    ).fetchone():
        return True
    return bool(
        conn.execute(
            "SELECT 1 FROM annotations a WHERE NOT EXISTS "
            "(SELECT 1 FROM counters c WHERE c.name='ann:' || a.scope_kind || ':' "
            "|| a.scope_id AND c.next_no > a.local_no) LIMIT 1"
        ).fetchone()
    )


def _backfill_scopes_at_open(store):
    if str(store.path) == ":memory:":
        return
    if _scopes_need_backfill(store):
        _write_if_free(store.conn, lambda: backfill_annotation_scopes(store))


# The user's own unanswered, not-handed-over annotation (schema v26): the one
# other hole in the published-annotation triggers. Its text, category and
# intent may change, and it may be deleted, while the user wrote it on the
# page, its thread is a single message and it has not been handed over (no
# batch, or a draft one). Identity, anchor, author and `ask` never change.
_OWN_UNSENT_SQL = """OLD.author_type = 'user' AND OLD.origin = 'ui'
    AND OLD.kind = 'comment' AND OLD.target = 'doc'
    AND OLD.confirmation != 'corrected' AND OLD.decision_number IS NULL
    AND (OLD.batch_id IS NULL OR EXISTS (SELECT 1 FROM review_batches b
        WHERE b.batch_id = OLD.batch_id AND b.status = 'draft'))
    AND NOT EXISTS (SELECT 1 FROM annotation_replies r
        WHERE r.annotation_id = OLD.id)"""

_OWN_EDIT_SQL = f"""COALESCE(({_OWN_UNSENT_SQL}
    AND NEW.id IS OLD.id AND NEW.doc_id IS OLD.doc_id
    AND NEW.version_seq IS OLD.version_seq
    AND NEW.version_sha256 IS OLD.version_sha256
    AND NEW.scope_kind IS OLD.scope_kind AND NEW.scope_id IS OLD.scope_id
    AND NEW.local_no IS OLD.local_no AND NEW.kind IS OLD.kind
    AND NEW.anchor_json IS OLD.anchor_json
    AND NEW.author_type IS OLD.author_type AND NEW.author_id IS OLD.author_id
    AND NEW.author_model IS OLD.author_model AND NEW.ask IS OLD.ask
    AND NEW.created_at IS OLD.created_at), 0)"""

_OWN_DELETE_SQL = f"""COALESCE(({_OWN_UNSENT_SQL}
    AND NOT EXISTS (SELECT 1 FROM annotation_outcomes o
        WHERE o.annotation_id = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM links l
        WHERE l.src = OLD.id OR l.dst = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM annotations a WHERE a.id != OLD.id
        AND (a.status_basis = OLD.id OR a.corrects = OLD.id))
    AND NOT EXISTS (SELECT 1 FROM review_marks rm
        WHERE rm.rec_id = OLD.id OR rm.source = OLD.id)
    AND NOT EXISTS (SELECT 1 FROM user_words w WHERE w.archive_ref = OLD.id)), 0)"""

V26_PUBLISHED_IMMUTABLE_SQL = V20_PUBLISHED_IMMUTABLE_SQL.replace(
    f"AND NOT {_RECALL_OK_SQL}\n",
    f"AND NOT {_RECALL_OK_SQL}\n    AND NOT {_OWN_EDIT_SQL}\n",
)

V26_NO_DELETE_SQL = f"""CREATE TRIGGER annotations_no_delete_published
BEFORE DELETE ON annotations
WHEN OLD.visibility = 'published' AND NOT {_OWN_DELETE_SQL}
BEGIN
    SELECT RAISE(ABORT, 'published annotation cannot be deleted');
END"""


def _migrate_v25_to_v26(store, *, record_event=True):
    """The user's edit/delete of an unanswered, not-handed-over annotation:
    only the bodies of `annotations_published_immutable` and
    `annotations_no_delete_published` change; no table, column or row does."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 26:
            return False
        for statement in (V26_PUBLISHED_IMMUTABLE_SQL, V26_NO_DELETE_SQL):
            name = statement.split()[2]
            conn.execute(f"DROP TRIGGER IF EXISTS {_quote_ident(name)}")
            conn.execute(statement)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "26")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 25},
                {"schema_version": 26},
            )
    return True


# A published annotation's product is as fixed as its model (schema v27).
V27_PUBLISHED_IMMUTABLE_SQL = V26_PUBLISHED_IMMUTABLE_SQL.replace(
    "    author_model,\n    category,",
    "    author_model,\n    author_product,\n    category,",
).replace(
    "NEW.author_model IS OLD.author_model AND NEW.ask IS OLD.ask",
    "NEW.author_model IS OLD.author_model AND NEW.ask IS OLD.ask\n"
    "    AND NEW.author_product IS OLD.author_product",
)


def _migrate_v26_to_v27(store, *, record_event=True):
    """The agent product of an annotation and of a reply: a nullable
    `author_product` column on both (no backfill; the product of an older row is
    inferred when shown), fixed once published like `author_model`."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 27:
            return False
        for table in ("annotations", "annotation_replies"):
            if "author_product" not in _columns(conn, table):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN author_product TEXT")
        conn.execute("DROP TRIGGER IF EXISTS annotations_published_immutable")
        conn.execute(V27_PUBLISHED_IMMUTABLE_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "27")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 26},
                {"schema_version": 27},
            )
    return True


V28_DOCS_TO_RECORDS_SQL = """CREATE TRIGGER docs_to_records
AFTER INSERT ON discussion_docs WHEN NEW.doc_kind != 'plan'
BEGIN INSERT INTO records(rec_id, kind, title, created_at, created_by)
    SELECT NEW.doc_id, 'document', NEW.title, NEW.created_at, 'system'
    WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=NEW.doc_id); END"""


def _migrate_v27_to_v28(store, *, record_event=True):
    """Ids that `project ids` replaced (`doc_id_aliases`), and a plan page that has
    its plan's id: such a page is the plan's own record (kind `plan`), so it is not
    projected into `records` as a document, and a record may be raised in a plan.
    No id changes here."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 28:
            return False
        conn.execute(doc_ids.ALIAS_TABLE_SQL)
        conn.execute("DROP TRIGGER IF EXISTS docs_to_records")
        conn.execute(V28_DOCS_TO_RECORDS_SQL)
        conn.executemany(
            "INSERT INTO link_rules(rel, src_kind, dst_kind) SELECT ?,?,? WHERE NOT "
            "EXISTS (SELECT 1 FROM link_rules WHERE rel=? AND src_kind=? "
            "AND dst_kind=?)",
            [rule + rule for rule in LINK_RULES if rule[0] == "raised-in"],
        )
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "28")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 27},
                {"schema_version": 28},
            )
    return True


def _migrate_v28_to_v29(store, *, record_event=True):
    """The attachments of a page (`doc_attachments`, see `attachments`). A new, empty
    table: no existing row changes."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 29:
            return False
        for statement in attachments.TABLE_SQL:
            conn.execute(statement)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "29")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 28},
                {"schema_version": 29},
            )
    return True


# A small fix of a version's text (schema v30): the version keeps its number and
# its annotations; each amendment is one insert-only row whose text lives in
# `doc_texts`. `rev` counts 1, 2, ... per version and each row amends the text
# the version had just before (`parent_sha256`): the latest row's text, else the
# version's own.
AMENDS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS doc_version_amends (
    doc_id TEXT NOT NULL,
    version_seq INTEGER NOT NULL,
    rev INTEGER NOT NULL CHECK(rev >= 1),
    sha256 TEXT NOT NULL,
    parent_sha256 TEXT NOT NULL,
    author_type TEXT NOT NULL CHECK(author_type IN ('user', 'agent', 'system')),
    author_id TEXT,
    author_model TEXT,
    author_product TEXT,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (doc_id, version_seq, rev),
    FOREIGN KEY (doc_id, version_seq) REFERENCES doc_versions(doc_id, version_seq)
)"""
AMENDS_TRIGGERS_SQL = (
    """CREATE TRIGGER IF NOT EXISTS doc_version_amends_immutable
BEFORE UPDATE ON doc_version_amends
BEGIN
    SELECT RAISE(ABORT, 'doc_version_amends are immutable');
END""",
    """CREATE TRIGGER IF NOT EXISTS doc_version_amends_no_delete
BEFORE DELETE ON doc_version_amends
BEGIN
    SELECT RAISE(ABORT, 'doc_version_amends cannot be deleted');
END""",
    """CREATE TRIGGER IF NOT EXISTS doc_version_amends_chain
BEFORE INSERT ON doc_version_amends
WHEN NEW.rev != (SELECT COALESCE(MAX(a.rev), 0) + 1 FROM doc_version_amends a
        WHERE a.doc_id = NEW.doc_id AND a.version_seq = NEW.version_seq)
    OR NEW.parent_sha256 IS NOT COALESCE(
        (SELECT a.sha256 FROM doc_version_amends a
            WHERE a.doc_id = NEW.doc_id AND a.version_seq = NEW.version_seq
            ORDER BY a.rev DESC LIMIT 1),
        (SELECT v.sha256 FROM doc_versions v
            WHERE v.doc_id = NEW.doc_id AND v.version_seq = NEW.version_seq))
BEGIN
    SELECT RAISE(ABORT, 'an amendment follows the latest text of its version');
END""",
)
AMENDS_TRIGGERS = tuple(statement.split()[5] for statement in AMENDS_TRIGGERS_SQL)

# The text revision of its version an annotation's anchor was made on (v30):
# fixed once published, like the anchor itself.
V30_PUBLISHED_IMMUTABLE_SQL = (
    V27_PUBLISHED_IMMUTABLE_SQL.replace(
        "    anchor_json,\n", "    anchor_json,\n    anchor_rev,\n", 1
    )
    .replace(
        "AND NEW.anchor_json IS OLD.anchor_json",
        "AND NEW.anchor_json IS OLD.anchor_json\n"
        "    AND NEW.anchor_rev IS OLD.anchor_rev",
    )
    .replace(
        "AND NEW.anchor_json = OLD.anchor_json AND NEW.body = OLD.body",
        "AND NEW.anchor_json = OLD.anchor_json AND NEW.body = OLD.body\n"
        "    AND NEW.anchor_rev IS OLD.anchor_rev",
    )
)


def _migrate_v29_to_v30(store, *, record_event=True):
    """Amendments of a version (`doc_version_amends`, insert-only) and the text
    revision an annotation was anchored on (`annotations.anchor_rev`, 0 for
    every existing row: each was made on its version's own text). Only the
    published-immutable trigger is rebuilt, to freeze `anchor_rev` too."""
    conn = store.conn
    with _raw_transaction(conn):
        if int(store.meta_get("schema_version") or 1) >= 30:
            return False
        conn.execute(AMENDS_TABLE_SQL)
        for statement in AMENDS_TRIGGERS_SQL:
            conn.execute(statement)
        if "anchor_rev" not in _columns(conn, "annotations"):
            conn.execute(
                "ALTER TABLE annotations ADD COLUMN "
                "anchor_rev INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute("DROP TRIGGER IF EXISTS annotations_published_immutable")
        conn.execute(V30_PUBLISHED_IMMUTABLE_SQL)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("migration foreign key check failed")
        store.meta_set("schema_version", "30")
        if record_event:
            store.event(
                "store",
                "annotations",
                "migrate",
                {"schema_version": 29},
                {"schema_version": 30},
            )
    return True


def _migrate_v30_to_v31(store, *, record_event=True):
    """The user's writing rules (`writing_rules`, a new, empty table), and one kind
    of methodology document.

    `discussion_docs.doc_kind` 'summary', 'report' and 'note' become 'document', and
    a round may hold any number of them (`idx_one_summary_per_round` goes). Ids,
    paths, numbers, versions and annotations stay; the event keeps each document's
    old kind. The table is rebuilt as in v24, with its triggers verbatim."""
    conn = store.conn
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        with _raw_transaction(conn):
            if int(store.meta_get("schema_version") or 1) >= 31:
                return False
            conn.execute(writing_rules.TABLE_SQL)
            marks = ",".join("?" for _ in RETIRED_DOC_KINDS)
            old_kinds = dict(
                conn.execute(
                    "SELECT doc_id, doc_kind FROM discussion_docs "
                    f"WHERE doc_kind IN ({marks}) ORDER BY doc_id",
                    RETIRED_DOC_KINDS,
                ).fetchall()
            )
            _one_methodology_kind(conn)
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check failed")
            store.meta_set("schema_version", "31")
            if record_event:
                store.event(
                    "store",
                    "annotations",
                    "migrate",
                    {
                        "schema_version": 30,
                        **({"doc_kinds": old_kinds} if old_kinds else {}),
                    },
                    {"schema_version": 31},
                )
        return True
    finally:
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute("PRAGMA foreign_keys=ON")


def _one_methodology_kind(conn):
    """Rebuild `discussion_docs` with the kind `document` for the three old ones."""
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='discussion_docs'"
    ).fetchone()[0]
    if "'summary'" not in ddl:
        return
    ddl = _rebuilt_ddl(
        ddl,
        "discussion_docs",
        r"CHECK\s*\(\s*doc_kind\s+IN\s*\([^)]*\)\s*\)",
        "CHECK(doc_kind IN ('document','plan','evidence','result','analysis',"
        "'runs_doc'))",
    )
    ddl, n = re.subn(
        r"\(\s*doc_kind\s+IN\s*\(\s*'summary'\s*,\s*'report'\s*,\s*'note'\s*\)\s*\)",
        "(doc_kind = 'document')",
        ddl,
    )
    if n != 1:
        raise sqlite3.IntegrityError("discussion_docs topic CHECK not found")
    triggers = [
        (name, sql)
        for name, table, sql in conn.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master "
            "WHERE type='trigger' AND sql IS NOT NULL ORDER BY name"
        )
        if table == "discussion_docs" or re.search(r"\bdiscussion_docs\b", sql, re.I)
    ]
    for name, _sql in triggers:
        conn.execute(f"DROP TRIGGER {_quote_ident(name)}")
    indexes = [
        r[0]
        for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL "
            "AND tbl_name='discussion_docs' AND name!='idx_one_summary_per_round' "
            "ORDER BY name"
        )
    ]
    columns = ", ".join(
        "CASE WHEN doc_kind IN ('summary','report','note') THEN 'document' "
        "ELSE doc_kind END"
        if name == "doc_kind"
        else _quote_ident(name)
        for name in (r[1] for r in conn.execute("PRAGMA table_info(discussion_docs)"))
    )
    conn.execute(ddl)
    conn.execute(
        f"INSERT INTO discussion_docs_v24 SELECT {columns} FROM discussion_docs"
    )
    conn.execute("DROP TABLE discussion_docs")
    conn.execute("ALTER TABLE discussion_docs_v24 RENAME TO discussion_docs")
    for statement in indexes:
        conn.execute(statement)
    for _name, statement in triggers:
        conn.execute(statement)


# ---- amendments (schema v30) ----------------------------------------------------


def _has_amends(conn) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='doc_version_amends'"
        ).fetchone()
    )


def _dict_rows(cursor) -> list[dict]:
    """The rows of `cursor` as dicts, whatever the connection's row factory."""
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, tuple(r), strict=True)) for r in cursor]


def version_amends(conn, doc_id, version_seq) -> list[dict]:
    """The amendments of version `version_seq` of `doc_id`, oldest first."""
    if version_seq is None or not _has_amends(conn):
        return []
    return _dict_rows(
        conn.execute(
            "SELECT * FROM doc_version_amends WHERE doc_id=? AND version_seq=? "
            "ORDER BY rev",
            (doc_id, int(version_seq)),
        )
    )


def amends_by_version(conn, doc_ids=None) -> dict[tuple, list[dict]]:
    """`{(doc_id, version_seq): [amend rows, oldest first]}` in one query."""
    if not _has_amends(conn):
        return {}
    out: dict[tuple, list[dict]] = {}
    for row in _dict_rows(
        conn.execute(
            "SELECT * FROM doc_version_amends ORDER BY doc_id, version_seq, rev"
        )
    ):
        if doc_ids is not None and row["doc_id"] not in doc_ids:
            continue
        out.setdefault((row["doc_id"], int(row["version_seq"])), []).append(row)
    return out


def revision_shas(conn, doc_id, version_seq) -> dict[int, str]:
    """`{rev: sha256}` of one version: rev 0 is the version's own text."""
    row = conn.execute(
        "SELECT sha256 FROM doc_versions WHERE doc_id=? AND version_seq=?",
        (doc_id, version_seq),
    ).fetchone()
    if row is None:
        return {}
    out = {0: row[0]}
    for amend in version_amends(conn, doc_id, version_seq):
        out[int(amend["rev"])] = amend["sha256"]
    return out


def effective_sha(conn, doc_id, version_seq) -> str | None:
    """The text of version `version_seq` now: its latest amendment's, else its own."""
    shas = revision_shas(conn, doc_id, version_seq)
    return shas[max(shas)] if shas else None


def amend_rev(conn, doc_id, version_seq) -> int:
    """The latest amendment number of a version (0: never amended)."""
    if version_seq is None or not _has_amends(conn):
        return 0
    return int(
        conn.execute(
            "SELECT COALESCE(MAX(rev), 0) FROM doc_version_amends "
            "WHERE doc_id=? AND version_seq=?",
            (doc_id, int(version_seq)),
        ).fetchone()[0]
    )


def anchor_sha(conn, ann) -> str | None:
    """The sha of the text an annotation's anchor was made on: its version's
    own text (`anchor_rev` 0), else that amendment's. A revision the store does
    not hold (a partial restore) falls back to the version's own text."""
    rev = int(ann.get("anchor_rev") or 0)
    if not rev or ann.get("doc_id") is None:
        return ann.get("version_sha256")
    shas = revision_shas(conn, ann["doc_id"], ann["version_seq"])
    return shas.get(rev) or ann.get("version_sha256")


def locate_revision(conn, doc_id, sha, version_seq=None):
    """`(version_seq, rev)` of the text `sha` of `doc_id`, or None.

    With `version_seq` only that version is searched. Otherwise the current
    version wins, then the latest version and, within one, the latest revision
    holding that text."""
    if not sha:
        return None
    rows = [
        (int(r[0]), 0)
        for r in conn.execute(
            "SELECT version_seq FROM doc_versions WHERE doc_id=? AND sha256=?",
            (doc_id, sha),
        )
    ]
    if _has_amends(conn):
        rows += [
            (int(r[0]), int(r[1]))
            for r in conn.execute(
                "SELECT version_seq, rev FROM doc_version_amends "
                "WHERE doc_id=? AND sha256=?",
                (doc_id, sha),
            )
        ]
    if version_seq is not None:
        rows = [r for r in rows if r[0] == int(version_seq)]
    if not rows:
        return None
    head = conn.execute(
        "SELECT current_version_seq FROM discussion_docs WHERE doc_id=?", (doc_id,)
    ).fetchone()
    current = int(head[0]) if head and head[0] is not None else None
    return max(rows, key=lambda r: (r[0] == current, r[0], r[1]))


def amend_view(row) -> dict:
    """One amendment as a payload entry (camelCase, deterministic)."""
    return {
        "rev": int(row["rev"]),
        "sha256": row["sha256"],
        "parentSha256": row["parent_sha256"],
        "authorType": row["author_type"],
        "authorId": row.get("author_id"),
        "authorModel": row.get("author_model"),
        "authorProduct": row.get("author_product"),
        "note": row.get("note") or "",
        "createdAt": row["created_at"],
    }


VERSION_CHOICES = ("amend", "new-version")


def check_version_choice(choice) -> str | None:
    """`amend`, `new-version` or None; anything else is a usage error."""
    if choice is None or choice in VERSION_CHOICES:
        return choice
    raise ResearchError(
        "USAGE_BAD_VALUE",
        f"mode must be one of {', '.join(VERSION_CHOICES)}, not {choice!r}",
        exit_code=2,
    )


def version_choice_required(doc_label, *, amend_command, new_command, web=False):
    """The refusal of a text change on a document that has a recorded version
    when neither `--amend` nor `--new-version` (`mode` on the web) was given."""
    if web:
        message = (
            f"{doc_label} already has a recorded version: the save names its "
            'mode, "amend" (fix this version: its number and annotations stay) or '
            '"new-version"'
        )
        remediation = 'send mode: "amend" or mode: "new-version"'
    else:
        message = (
            f"{doc_label} already has a recorded version: say whether this change "
            "fixes it in place (--amend: the version number and its annotations "
            "stay) or is a new version (--new-version)"
        )
        remediation = (
            f"a small fix or correction: {amend_command}; a substantive "
            f"rewrite: {new_command}"
        )
    return ResearchError(
        "VERSION_CHOICE_REQUIRED",
        message,
        exit_code=2,
        remediation=remediation,
        details={"choices": list(VERSION_CHOICES)},
    )


def version_fact(seq, rev) -> dict:
    """`{"seq": n, "amendRev": k}`: the deterministic version fact of a write."""
    return {"seq": int(seq) if seq is not None else None, "amendRev": int(rev or 0)}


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
    12: _migrate_v12_to_v13,
    13: _migrate_v13_to_v14,
    14: _migrate_v14_to_v15,
    15: _migrate_v15_to_v16,
    16: _migrate_v16_to_v17,
    17: _migrate_v17_to_v18,
    18: _migrate_v18_to_v19,
    19: _migrate_v19_to_v20,
    20: _migrate_v20_to_v21,
    21: _migrate_v21_to_v22,
    22: _migrate_v22_to_v23,
    23: _migrate_v23_to_v24,
    24: _migrate_v24_to_v25,
    25: _migrate_v25_to_v26,
    26: _migrate_v26_to_v27,
    27: _migrate_v27_to_v28,
    28: _migrate_v28_to_v29,
    29: _migrate_v29_to_v30,
    30: _migrate_v30_to_v31,
}

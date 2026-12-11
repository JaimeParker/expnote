"""`methodology adopt` (spec 10.3) and the archive it leaves behind (3.15).

Adoption is one project-level switch, run once, on the user's words: it backs
both stores up, writes a `records` row and an `archive_marks` row for every
row of the old model, names the old ids in `record_aliases`, freezes the
methodology rulings of `decisions.sqlite` with triggers, and writes the
`adoptions` row that marks the project as adopted. Nothing is deleted: the old
tables keep their rows and their counts, and the v13 triggers make them
read-only from then on.

Afterwards this module answers what the old model can no longer answer:
`resolve` finds a legacy id (`N5`, `R1`, `#101`) in the archive,
`successors` names the records that replace it, `archived_flag` marks the old
read commands as reading the archive, `retired` refuses the old commands and
the old `respond` keys, and `refuse_frozen` lets `DecisionStore` refuse a
whole-table reload before it touches a frozen row.

Every count and table name here is the shape of the model, not a project:
nothing in this module knows the research project it was written for.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from expnote.db import now_iso
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    AnnotationStore,
    _fsync_dir,
    dump,
    store_path,
)
from expnote.research.errors import ResearchError

# The tables of the old model whose rows adoption archives, and the record id
# each row gets. Rows of `annotation_replies`, `ruling_meta`, `decision_thread`
# and `main_decision_members` are covered by the mark of the row they belong
# to (the v13 triggers look it up).
ANNOTATION_TABLE = "annotations"
USER_DECISION_TABLE = "user_decisions"
DECISION_TABLE = "decisions"
MAIN_DECISION_TABLE = "main_decisions"
MAP_NODE_TABLE = "map_nodes"
ROADMAP_NODE_TABLE = "roadmap_nodes"
ARCHIVED_TABLES = (
    ANNOTATION_TABLE,
    USER_DECISION_TABLE,
    DECISION_TABLE,
    MAIN_DECISION_TABLE,
    MAP_NODE_TABLE,
    ROADMAP_NODE_TABLE,
)

# The old tables adoption leaves as they are (briefs are per-round summaries,
# not conclusions; draft batches and their annotations stay usable).
KEPT_TABLES = ("discussion_briefs", "review_batches")

ADOPTED_META = "methodology_adopted_at"
METHODOLOGY = "methodology"
BACKUP_DIR = "backups"

# Old CLI commands that no longer mean anything once the project is adopted,
# and the command that does the same work now. Paths are as `discuss` spells
# them; `methodology` runs the same commands.
RETIRED_COMMANDS = {
    "decision add": "methodology decision new",
    "decision answer": "methodology decision answer",
    "decision rule": "methodology ruling propose",
    "decision reopen": "methodology decision reopen",
    "decision withdraw": "methodology decision withdraw",
    "ruling add": "methodology ruling propose",
    "ruling supersede": "methodology ruling propose --supersedes",
    "ruling reword": "methodology ruling amend",
    "relay": "methodology respond (answers: [...], each with the user's "
    "quote or choice)",
    "review list": "methodology review",
    "review delegate": "methodology review",
    "review confirm": "the user's own act on the record (methodology "
    "decision answer, ruling approve, agreement approve or glossary "
    "agree)",
    "review flag": "methodology decision flag",
    "main create": "methodology decisions (main decisions are archived)",
    "main edit": "methodology decisions (main decisions are archived)",
    "main assign": "methodology decisions (main decisions are archived)",
    "main unassign": "methodology decisions (main decisions are archived)",
    "main reorder": "methodology decisions (main decisions are archived)",
    "main apply": "methodology decisions (main decisions are archived)",
    "roadmap apply": "methodology link (the roadmap is archived)",
    "ack": "methodology inbox",
}

# Old `respond` keys the user's words no longer use (5.5), and the new key.
RETIRED_RESPOND_KEYS = {
    "rulings": "records: [{ruling: ...}] and answers: [{ruling: ...}]",
    "decisions": "records: [{decision: ...}] and answers: [{decision: ...}]",
    "relayed": "answers, each with its own quote or choice",
    "settle": "answers, on the user's words",
    "ack": "the cursor key, or methodology inbox",
    "map": "links",
    "roadmap": "links",
    "replies": "methodology doc publish (a reply is a new version)",
    "questions": "records: [{question: ...}]",
    "glossary.basis": "a glossary entry's quote or choice, or neither (an agent's "
    "own proposal)",
}

# Old page write endpoints that change records the archive holds, or that the
# page no longer offers once the project is adopted. Each value is what the
# caller does instead, as a sentence: it is the remediation and `useInstead`.
RETIRED_ENDPOINTS = {
    "map-comment": "The topic map is archived; record the point with "
    "`methodology question new` or `methodology decision new`.",
    "map-rule": "The topic map is archived; propose a Ruling with "
    "`methodology ruling propose`.",
    "decision-answer": "Use `methodology decision answer`.",
    "ask-back": "Use `methodology decision new` for an open Decision, or "
    "`methodology question new` for a Question.",
    "main-statement": "Main decisions are archived; use `methodology decisions`.",
    "review-delegation": "Confirmation is retired; the user answers or approves "
    "each record on the methodology page.",
    "review-flag": "Use `methodology decision flag`.",
    "confirm-all": "Confirmation is retired; the user answers or approves each "
    "record on the methodology page.",
    "confirmations": "Confirmation is retired; the user answers or approves each "
    "record on the methodology page.",
    "approve": "An approval is retired; use `methodology doc publish`.",
    "reply": "A reply is a new version of the document; use "
    "`methodology doc publish`.",
    "decide": "Use `methodology decision answer`.",
    "comments-approval": "An approval is retired; the user's words close a round "
    "(`methodology round close`).",
    "handled": "Handled marks are retired; an annotation is settled when its "
    "batch is delivered (`methodology batch deliver`).",
    "topic-handled": "Handled marks are retired; an annotation is settled when "
    "its batch is delivered (`methodology batch deliver`).",
    "attribute": "Attribution marks are retired; the user's words are recorded "
    "with each act on the methodology page.",
    # Overview annotation actions (new with doc-scoped annotations): an
    # adopted project's refusal list is per action, so both are refused
    # here like every other retired page write.
    "overview-annotate": "Overview annotations are not offered on an adopted "
    "project; annotate the document where it lives.",
    "overview-record-version": "Recording an Overview version is not offered "
    "on an adopted project.",
}

MAP_SHORT = re.compile(r"(?:map:)?(N\d+)$")
ROADMAP_SHORT = re.compile(r"R\d+$")
RULING_REF = re.compile(r"(?:(?:D|DEC)-|#)(\d+)$")


# ---- errors -------------------------------------------------------------------------


def _bad(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _conflict(message, remediation=None, code="CONFLICT", details=None):
    return ResearchError(
        code, message, exit_code=5, remediation=remediation, details=details
    )


def _not_found(message):
    return ResearchError("ADDRESS_NOT_FOUND", message, exit_code=3)


def already_adopted(store):
    """The refusal of a second adoption, naming the counts of the first."""
    previous = adoption_status(store)
    return _conflict(
        "this project is already adopted",
        "nothing was written; `methodology status` shows the archive",
        code="ALREADY_ADOPTED",
        details={
            "at": previous["at"],
            "counts": previous["counts"],
        },
    )


def words_required():
    return ResearchError(
        "USER_WORDS_REQUIRED",
        "only the user adopts the project into the new model: it takes the old "
        "rulings and the user's decisions out of force",
        exit_code=7,
        remediation="pass the user's sentence verbatim with --quote '<words>', or "
        "the terminal dialog the user answered with --choice '<json>'",
    )


def retired_command(path):
    """The error an old command returns once its project is adopted."""
    new = RETIRED_COMMANDS.get(path, "methodology")
    return ResearchError(
        "RETIRED_COMMAND",
        f"`{path}` is retired: this project is adopted into the new model",
        exit_code=2,
        remediation=f"use {new}; the old records are shown by `methodology show`",
        details={"retired": path, "useInstead": new},
    )


def retired_key(key):
    new = RETIRED_RESPOND_KEYS.get(key, "records, links and answers")
    return ResearchError(
        "USAGE_RETIRED_KEY",
        f"respond key `{key}` is retired: this project is adopted into the new model",
        exit_code=2,
        remediation=f"use {new}; only the user's words are relayed, as quote or "
        "choice, in answers",
        details={"retired": key, "useInstead": new},
    )


def retired_endpoint(action):
    new = RETIRED_ENDPOINTS.get(action, "Use the methodology page.")
    return ResearchError(
        "RETIRED_ENDPOINT",
        "this page action is retired: the project is adopted into the new model",
        exit_code=2,
        remediation=new,
        details={"retired": action, "useInstead": new},
    )


# ---- is the project adopted? --------------------------------------------------------


def adopted(store):
    """Whether this project is adopted (one `adoptions` row; 10.3 step 6)."""
    if not store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='adoptions'"
    ).fetchone():
        return False
    return store.conn.execute("SELECT 1 FROM adoptions LIMIT 1").fetchone() is not None


def adopted_row(store):
    if not adopted(store):
        return None
    row = store.conn.execute(
        "SELECT * FROM adoptions ORDER BY adoption_id LIMIT 1"
    ).fetchone()
    return dict(row)


def adoption_status(store):
    row = adopted_row(store)
    if row is None:
        return {"adopted": False}
    return {
        "adopted": True,
        "at": row["at"],
        "adoptionId": row["adoption_id"],
        "counts": json.loads(row["counts_json"]),
        "backupDir": row["backup_dir"],
    }


def archived_flag(store):
    """`{"archived": True}` for an adopted project's read commands, else {}."""
    return {"archived": True} if adopted(store) else {}


def project_adopted(project):
    """`adopted` for a project id or an option value, read-only (None: false)."""
    try:
        from expnote.research.registry import open_project

        context = open_project(project)
        with AnnotationStore.open_for_preview(context.entry.id) as store:
            return adopted(store)
    except ResearchError:
        # A project that does not resolve is reported by the command itself.
        return False


def refuse_endpoint(project_id, action):
    """Refuse an old page write on an adopted project (raises)."""
    if action in RETIRED_ENDPOINTS and project_adopted(project_id):
        raise retired_endpoint(action)


def refuse_page_write(project_id, action, body):
    """Refuse an old page write once its body is read (raises).

    `refuse_endpoint` answers before the body exists; this adds the writes
    whose retirement depends on what they carry: a topic comment that is an
    approval is the old confirmation (5.6)."""
    if not project_adopted(project_id):
        return
    if action in RETIRED_ENDPOINTS:
        raise retired_endpoint(action)
    if action == "comments" and isinstance(body, dict):
        if body.get("kind") == "approval":
            raise retired_endpoint("comments-approval")


# ---- the backup (10.3 step 1) -------------------------------------------------------


def _sha256(path):
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _fsync_file(path):
    """fsync one file's bytes: they are on disk when this returns."""
    with open(path, "rb") as handle:
        os.fsync(handle.fileno())


def _copied_files(copied):
    """Every regular file a copy holds, in a stable order."""
    return sorted(p for p in Path(copied).rglob("*") if p.is_file())


def _fsync_copy(copied):
    """fsync every file and every directory a copy holds (10.3 step 1)."""
    copied = Path(copied)
    for path in _copied_files(copied):
        _fsync_file(path)
    directories = [p for p in copied.rglob("*") if p.is_dir()]
    for path in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        _fsync_dir(path)
    _fsync_dir(copied)


def _backup_db(source, target):
    """A consistent copy of the SQLite file `source` at `target` (backup API).

    The copy is a rollback-journal database, so it stands alone: no `-wal` or
    `-shm` beside it, and restoring it means copying one file.
    """
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=15)
    try:
        dst = sqlite3.connect(target, isolation_level=None)
        try:
            src.backup(dst)
            # The copy carries the source's WAL flag; switching it to a
            # rollback journal checkpoints it, so the one file stands alone.
            dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
    finally:
        src.close()


def _table_counts(path):
    if not Path(path).is_file():
        return {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    try:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            if not r[0].startswith("sqlite_")
        ]
        return {name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                for name in names}
    finally:
        conn.close()


def backup_dir_for(state_dir, at=None):
    """The directory adoption writes its backup to: `backups/adopt-<UTC ts>`.

    A second attempt in the same second (an aborted one leaves its backup
    behind) takes the next free name rather than writing into that backup.
    """
    moment = datetime.now(UTC) if at is None else at
    stem = f"adopt-{moment.strftime('%Y%m%dT%H%M%SZ')}"
    parent = Path(state_dir) / BACKUP_DIR
    candidate, n = parent / stem, 1
    while candidate.exists():
        n += 1
        candidate = parent / f"{stem}-{n}"
    return candidate


def write_backup(context, at=None):
    """Write the pre-adopt backup and fsync it (10.3 step 1); its directory.

    The two stores are copied through the SQLite backup API from their own
    read-only connections, `revisions/` and `events.jsonl` are copied as they
    are, and `manifest.json` records each copied file's sha256 and each
    table's row count. Every copied file and every directory of the backup is
    fsynced before the manifest is written, and the manifest before the
    transaction starts. The revisions hashes are those of the copied files, so
    the manifest describes the backup itself.
    """
    state_dir = Path(store_path(context.entry.id)).parent
    target = backup_dir_for(state_dir, at)
    target.mkdir(parents=True, exist_ok=False)
    files = {}
    for name in ("annotations.sqlite", "decisions.sqlite"):
        source = state_dir / name
        if not source.is_file():
            files[name] = {"present": False}
            continue
        _backup_db(source, target / name)
        _fsync_file(target / name)
        files[name] = {
            "present": True,
            "sha256": _sha256(target / name),
            "tables": _table_counts(target / name),
        }
    revisions = state_dir / "revisions"
    copied = target / "revisions"
    if revisions.is_dir():
        shutil.copytree(revisions, copied)
        _fsync_copy(copied)
        files["revisions"] = {
            "present": True,
            "files": sorted(
                f"{p.relative_to(copied).as_posix()}:{_sha256(p)}"
                for p in _copied_files(copied)
            ),
        }
    else:
        files["revisions"] = {"present": False}
    events = state_dir / "events.jsonl"
    if events.is_file():
        shutil.copy2(events, target / "events.jsonl")
        _fsync_file(target / "events.jsonl")
        files["events.jsonl"] = {
            "present": True,
            "sha256": _sha256(target / "events.jsonl"),
        }
    else:
        files["events.jsonl"] = {"present": False}
    manifest = {"at": now_iso(), "project": context.entry.id, "files": files}
    manifest_path = target / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _fsync_file(manifest_path)
    _fsync_dir(target)
    _fsync_dir(target.parent)
    return target

# ---- what the archive holds (10.3 steps 2 and 4) ------------------------------------


def _one_line(text, limit=80):
    first = " ".join(str(text or "").strip().splitlines()[0].split(" ")) if text else ""
    return first if len(first) <= limit else first[: limit - 1] + "\u2026"


def refuse_partial_topics(store, chosen):
    """Adoption is one project-level switch (10.3, 15 B20): a `--topic` list
    must name every topic of the store, or no topic at all."""
    if not chosen:
        return
    known = [
        r[0]
        for r in store.conn.execute(
            "SELECT topic_id FROM discussion_topics ORDER BY topic_id"
        )
    ]
    chosen = set(chosen)
    missing = [topic for topic in known if topic not in chosen]
    if missing:
        raise _bad(
            f"--topic names {len(chosen)} topic(s), but the store holds "
            f"{len(known)}: adoption covers the whole project, so the other "
            f"{len(missing)} would stay outside the archive",
            "omit --topic (every topic is adopted), or pass --topic for every "
            "topic of the store: " + ", ".join(known),
        )


def topics_of(store, chosen=()):
    """The topics adoption covers: those named, or every topic of the store."""
    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT topic_id, title FROM discussion_topics ORDER BY topic_id"
        )
    ]
    if not chosen:
        return rows
    refuse_partial_topics(store, chosen)
    known = {r["topic_id"] for r in rows}
    unknown = [t for t in chosen if t not in known]
    if unknown:
        raise _not_found(f"no topic {unknown[0]}")
    return [r for r in rows if r["topic_id"] in set(chosen)]


def _marks(topic_ids):
    return ",".join("?" for _ in topic_ids) or "NULL"


def _decisions_rows(decisions):
    """Every row of `decisions.sqlite`, its scope, of the methodology domain."""
    rows = []
    for scope in decisions._scopes(None):
        for row in decisions.rows(scope):
            if row.get("domain") == METHODOLOGY:
                rows.append({**row, "scope": scope})
    return rows


def _ruling_topics(store):
    """`ruling_meta.topic_id` by the alias adopt writes (`decision:<scope>:<n>`)."""
    return {
        r[0]: (r[1] or "")
        for r in store.conn.execute(
            "SELECT target, topic_id FROM ruling_meta"
        )
    }


def archive_items(store, decisions, topic_ids):
    """Every row adoption archives: dicts of table, key, rec_id, title, topic.

    The order is stable (table, then the old order) so two runs of the same
    project archive the same rows.
    """
    marks = _marks(topic_ids)
    items = []

    def add(table, key, rec_id, title, topic):
        items.append(
            {
                "table": table,
                "key": key,
                "id": rec_id,
                "title": _one_line(title),
                "topic": topic,
            }
        )

    for row in store.conn.execute(
        "SELECT id, body, topic_id FROM annotations WHERE visibility='published' "
        f"AND topic_id IN ({marks}) ORDER BY number",
        tuple(topic_ids),
    ):
        add(ANNOTATION_TABLE, row["id"], row["id"], row["body"], row["topic_id"])
    for row in store.conn.execute(
        "SELECT id, question, topic_id, raised_topic FROM user_decisions "
        f"WHERE topic_id IN ({marks}) OR raised_topic IN ({marks}) ORDER BY number",
        tuple(topic_ids) * 2,
    ):
        add(
            USER_DECISION_TABLE,
            row["id"],
            row["id"],
            row["question"],
            row["topic_id"] or row["raised_topic"],
        )
    ruling_topics = _ruling_topics(store)
    for row in _decisions_rows(decisions):
        alias = f"decision:{row['scope']}:{row['number']}"
        add(
            DECISION_TABLE,
            row["id"],
            row["id"],
            row.get("title"),
            ruling_topics.get(alias, ""),
        )
    for row in store.conn.execute(
        "SELECT id, statement FROM main_decisions ORDER BY number"
    ):
        add(MAIN_DECISION_TABLE, row["id"], row["id"], row["statement"], "")
    for row in store.conn.execute(
        "SELECT topic_id, node_id, statement FROM map_nodes "
        f"WHERE topic_id IN ({marks}) ORDER BY topic_id, node_id",
        tuple(topic_ids),
    ):
        add(
            MAP_NODE_TABLE,
            f"{row['topic_id']}:{row['node_id']}",
            f"map:{row['topic_id']}:{row['node_id']}",
            row["statement"],
            row["topic_id"],
        )
    for row in store.conn.execute(
        "SELECT node_id, statement FROM roadmap_nodes ORDER BY node_id"
    ):
        add(
            ROADMAP_NODE_TABLE,
            row["node_id"],
            f"roadmap:{row['node_id']}",
            row["statement"],
            "",
        )
    return items


def table_counts(store, decisions):
    """How many rows each old table holds, per topic where it has one."""
    counts = {}
    for table, column in (
        ("annotations", "topic_id"),
        ("annotation_replies", None),
        ("user_decisions", "coalesce(topic_id, raised_topic)"),
        ("map_nodes", "topic_id"),
        ("map_edges", "topic_id"),
        ("map_rulings", "topic_id"),
        ("map_changes", "topic_id"),
        ("main_decisions", None),
        ("main_decision_members", None),
        ("roadmap_subjects", None),
        ("roadmap_nodes", None),
        ("ruling_meta", "topic_id"),
        ("decision_thread", None),
        ("discussion_briefs", None),
        ("review_batches", None),
        ("discussion_topics", None),
        ("discussion_docs", None),
    ):
        total = store.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        entry = {"rows": total}
        if column is not None:
            by_topic = {}
            for row in store.conn.execute(
                f"SELECT {column} AS t, count(*) FROM {table} GROUP BY t"
            ):
                if row[0]:
                    by_topic[row[0]] = row[1]
                else:
                    entry["rowsWithoutTopic"] = row[1]
            entry["byTopic"] = by_topic
        counts[table] = entry
    for scope in decisions._scopes(None):
        counts[f"decisions({scope})"] = {
            "rows": len(decisions.rows(scope)),
            "methodology": sum(
                1
                for row in decisions.rows(scope)
                if row.get("domain") == METHODOLOGY
            ),
        }
    return counts


def _highest_annotation_number(store):
    """The highest `ANN-` number this store ever used.

    The rows that are still there are the first witness; the AUTOINCREMENT
    sequence and the events of the rows someone removed are the rest, so a
    removed tail is a gap too (a number no annotation holds).
    """
    high = store.conn.execute(
        "SELECT COALESCE(MAX(number),0) FROM annotations"
    ).fetchone()[0]
    try:
        row = store.conn.execute(
            "SELECT seq FROM sqlite_sequence WHERE name='annotations'"
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    if row is not None:
        high = max(high, row[0])
    for (ident,) in store.conn.execute(
        "SELECT entity_id FROM annotation_events WHERE entity_type='annotation'"
    ):
        match = re.fullmatch(r"ANN-(\d+)", ident or "")
        if match:
            high = max(high, int(match.group(1)))
    return high


def annotation_gaps(store):
    """`ANN-` numbers that no annotation holds: rows someone removed by hand.

    A number is unique across the whole store (the column is AUTOINCREMENT),
    so a missing number up to the highest one ever used is a row that used to
    exist -- including at the end, where the sequence or the row's event
    still knows the number.
    """
    highest = _highest_annotation_number(store)
    if not highest:
        return []
    present = {
        r[0]
        for r in store.conn.execute("SELECT number FROM annotations ORDER BY number")
    }
    return [
        f"ANN-{n:04d}" for n in range(1, highest + 1) if n not in present
    ]


def missing_texts(store):
    """Versions that have no stored text (10.3 step 3): adoption stops for them."""
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT v.doc_id, v.version_seq, v.sha256 FROM doc_versions v "
            "WHERE NOT EXISTS (SELECT 1 FROM doc_texts t WHERE t.sha256=v.sha256) "
            "ORDER BY v.doc_id, v.version_seq"
        )
    ]


def plan(store, decisions, context, chosen_topics=()):
    """What adoption would do, without writing anything (the dry run)."""
    if adopted(store):
        raise already_adopted(store)
    topics = topics_of(store, chosen_topics)
    ids = [t["topic_id"] for t in topics]
    items = archive_items(store, decisions, ids)
    per_table = {}
    for item in items:
        per_table[item["table"]] = per_table.get(item["table"], 0) + 1
    return {
        "topics": [{"topic": t["topic_id"], "title": t["title"]} for t in topics],
        "backupDir": str(backup_dir_for(Path(store_path(context.entry.id)).parent)),
        "counts": {"before": table_counts(store, decisions)},
        "wouldArchive": per_table,
        "archiveRecords": len(items),
        "gaps": annotation_gaps(store),
        "missingTexts": missing_texts(store),
        "kept": list(KEPT_TABLES),
    }


# ---- adoption (10.3) ----------------------------------------------------------------


def _insert_once(store, rec_id, kind, archive_of, title):
    """A `records` row for `rec_id` if there is none (16 item 28)."""
    if store.conn.execute("SELECT 1 FROM records WHERE rec_id=?", (rec_id,)).fetchone():
        return
    store.conn.execute(
        "INSERT INTO records(rec_id, kind, archive_of, title, created_at, created_by) "
        "VALUES(?,?,?,?,?,'system')",
        (rec_id, kind, archive_of, title, now_iso()),
    )


def _mark(store, adoption_id, item, at):
    """One `archive_marks` row, written only if the record has none (16 item 28)."""
    if store.conn.execute(
        "SELECT 1 FROM archive_marks WHERE rec_id=?", (item["id"],)
    ).fetchone():
        return False
    store.conn.execute(
        "INSERT INTO archive_marks(rec_id, source_table, source_key, adoption_id, "
        "marked_at) VALUES(?,?,?,?,?)",
        (item["id"], item["table"], item["key"], adoption_id, at),
    )
    return True


def _alias(store, alias, rec_id):
    if not store.conn.execute(
        "SELECT 1 FROM record_aliases WHERE alias=?", (alias,)
    ).fetchone():
        store.conn.execute(
            "INSERT INTO record_aliases(alias, rec_id) VALUES(?,?)", (alias, rec_id)
        )


def _archive(store, items, adoption_id, at):
    """Step 4: a record, its mark and its alias for every old row."""
    for item in items:
        kind = "annotation" if item["table"] == ANNOTATION_TABLE else "archive"
        _insert_once(store, item["id"], kind, item["table"], item["title"])
        _mark(store, adoption_id, item, at)
        ms._event(
            store, item["id"], "archive", "system", after={"table": item["table"]}
        )


def _decision_aliases(store, decisions, items):
    """`decision:<scope>:<number>` for each archived `decisions.sqlite` row."""
    wanted = {item["id"] for item in items if item["table"] == DECISION_TABLE}
    for row in _decisions_rows(decisions):
        if row["id"] in wanted:
            _alias(store, f"decision:{row['scope']}:{row['number']}", row["id"])


def _freeze(decisions):
    """Step 5: freeze the methodology rulings of `decisions.sqlite`.

    Only the three triggers of the `decisions` table are installed: the
    `execution` domain and `engineering_decisions` stay writable (10.3 step
    5). Each guard names the `domain='methodology'` row an incoming write
    would take the place of, so `INSERT OR REPLACE` and `UPDATE OR REPLACE`
    cannot displace a frozen ruling without firing a freeze trigger.
    """
    conflict = (
        "EXISTS (SELECT 1 FROM decisions d WHERE d.domain='" + METHODOLOGY + "' "
        "AND (d.rowid=NEW.rowid OR d.id=NEW.id){})"
    )
    not_old = " AND d.rowid IS NOT OLD.rowid"
    for suffix, operation, when in (
        ("_i", "INSERT", f"NEW.domain='{METHODOLOGY}' OR " + conflict.format("")),
        (
            "_u",
            "UPDATE",
            f"OLD.domain='{METHODOLOGY}' OR NEW.domain='{METHODOLOGY}' OR "
            + conflict.format(not_old),
        ),
        ("_d", "DELETE", f"OLD.domain='{METHODOLOGY}'"),
    ):
        decisions.conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS methodology_rows_frozen{suffix} "
            f"BEFORE {operation} ON decisions WHEN {when} "
            "BEGIN SELECT RAISE(ABORT, 'methodology rulings are archived'); END"
        )


def check_texts(store):
    """Refuse (DOC_TEXTS_MISSING) while a document version has no stored text."""
    absent = missing_texts(store)
    if absent:
        raise _conflict(
            "adoption stops: document versions with no stored text",
            "run `methodology doc write-revisions --apply`, or repair the "
            "revisions it reads, then adopt again",
            code="DOC_TEXTS_MISSING",
            details={"versions": absent},
        )


def adopt(store, decisions, context, *, words, chosen_topics=(), backup_dir=None):
    """Archive the old model and mark the project adopted (10.3, steps 2-7).

    The caller holds one `atomic_two_store` transaction, writes the backup
    before it starts and passes its directory. Every step checks what is
    there before writing, so a second run finds the work done rather than
    failing on a trigger; `adoptions` is written last, so a failure anywhere
    leaves the project un-adopted and both stores as they were.
    """
    if adopted(store):
        raise already_adopted(store)
    if words is None:
        raise words_required()
    ms._check_act(words, "adopt")
    topics = topics_of(store, chosen_topics)
    ids = [t["topic_id"] for t in topics]
    at = now_iso()
    words_id = ms.record_words(store, words)
    before = table_counts(store, decisions)
    check_texts(store)
    items = archive_items(store, decisions, ids)
    if backup_dir is None:
        raise _bad(
            "adoption writes its backup first; pass the directory it made",
            "the command writes the backup before the transaction starts",
            code="USAGE_BAD_OPTION",
        )
    backup_dir = str(backup_dir)
    cursor = store.conn.execute(
        "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at, by_words) "
        "VALUES(?,?,?,?,?)",
        (dump(ids), backup_dir, "{}", at, words_id),
    )
    adoption_id = cursor.lastrowid
    _archive(store, items, adoption_id, at)
    _decision_aliases(store, decisions, items)
    _freeze(decisions)
    store.meta_set(ADOPTED_META, at)
    # Step 7: the old tables keep their rows; every old id now resolves.
    after = table_counts(store, decisions)
    changed = {
        table: (before[table]["rows"], after[table]["rows"])
        for table in before
        if before[table]["rows"] != after[table]["rows"]
        and not table.startswith("decisions(")
    }
    if changed:
        raise _conflict(
            "adoption changed a count of the old tables; nothing was written",
            details={"tables": changed},
            code="ADOPT_COUNT_CHANGED",
        )
    marks = store.conn.execute("SELECT count(*) FROM archive_marks").fetchone()[0]
    if marks != len(items):
        raise _conflict(
            "the archive does not hold one mark per archived row; nothing was written",
            details={"expected": len(items), "marks": marks},
            code="ADOPT_ARCHIVE_MISMATCH",
        )
    unresolved = [item["id"] for item in items if not _resolves(store, item["id"])]
    if unresolved:
        raise _conflict(
            "an archived id does not resolve; nothing was written",
            details={"ids": unresolved[:20]},
            code="ADOPT_UNRESOLVED",
        )
    per_table = {}
    for item in items:
        per_table[item["table"]] = per_table.get(item["table"], 0) + 1
    counts = {
        "before": before,
        "after": after,
        "archived": per_table,
        "archiveRecords": len(items),
        "topics": ids,
        "gaps": annotation_gaps(store),
    }
    store.conn.execute(
        "UPDATE adoptions SET counts_json=? WHERE adoption_id=?",
        (dump(counts), adoption_id),
    )
    return {
        "adoption": {
            "id": adoption_id,
            "at": at,
            "topics": ids,
            "backupDir": backup_dir,
            "byWords": words_id,
        },
        "counts": counts,
        "gaps": counts["gaps"],
        "applied": True,
    }


def _resolves(store, rec_id):
    try:
        ms.resolve_id(store, rec_id)
    except ResearchError:
        return False
    return True


# ---- resolving a legacy id in the archive (3.15 step 4) -----------------------------


def _archive_records(store, **where):
    """Archive records matching an `archive_of` and a rec_id pattern."""
    clause = " AND ".join(f"{name}=?" for name in where)
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT rec_id, kind, archive_of, title FROM records "
            f"WHERE kind='archive' AND {clause} ORDER BY rec_id",
            tuple(where.values()),
        )
    ]


def _found(store, rec_id, via="archive"):
    row = store.conn.execute(
        "SELECT rec_id, kind, title FROM records WHERE rec_id=?", (rec_id,)
    ).fetchone()
    if row is None:
        return None
    title = row["title"]
    if row["kind"] == "document":
        title = store.conn.execute(
            "SELECT title FROM discussion_docs WHERE doc_id=?", (rec_id,)
        ).fetchone()[0]
    return dict(
        id=row["rec_id"], kind=row["kind"], via=via, title=title,
        table="records", shadowed=[],
    )  # fmt: skip


def resolve(store, ident, decisions=None):
    """A legacy id of the archive (3.15 step 4), or None.

    `map:N5` and `N5` look for `map:%:N5`; one hit is returned and several are
    `AMBIGUOUS`. `R1` is the roadmap node `roadmap:R1`. `#101`, `D-101` and
    `DEC-101` are the ruling `decisions.sqlite` holds as number 101, by its
    id or its `decision:<scope>:101` alias.
    """
    short = MAP_SHORT.fullmatch(str(ident).strip())
    if short:
        node = short.group(1)
        hits = [
            row
            for row in _archive_records(store, archive_of=MAP_NODE_TABLE)
            if row["rec_id"].endswith(f":{node}")
        ]
        if len(hits) > 1:
            raise ResearchError(
                "AMBIGUOUS",
                f"{node} is a node of {len(hits)} adopted topics",
                exit_code=3,
                remediation="name the topic too: map:<topic>:" + node,
                details={"candidates": [row["rec_id"] for row in hits]},
            )
        return None if not hits else _found(store, hits[0]["rec_id"])
    if ROADMAP_SHORT.fullmatch(str(ident).strip()):
        return _found(store, f"roadmap:{ident}")
    ruling = RULING_REF.fullmatch(str(ident).strip())
    if ruling:
        number = int(ruling.group(1))
        for alias in ("research", "engineering"):
            hit = store.conn.execute(
                "SELECT rec_id FROM record_aliases WHERE alias=?",
                (f"decision:{alias}:{number}",),
            ).fetchone()
            if hit:
                return _found(store, hit["rec_id"])
        return None
    return None


def successors(store, rec_id):
    """What replaced an archive record (3.15): links, agreements and terms."""
    links = [
        dict(r)
        for r in store.conn.execute(
            "SELECT l.src, r.kind FROM links l JOIN records r ON r.rec_id=l.src "
            "WHERE l.dst=? AND l.rel='supersedes' AND l.removed_at IS NULL "
            "ORDER BY l.src",
            (rec_id,),
        )
    ]
    agreements = [
        {"id": r["wa_id"], "status": r["status"], "text": _one_line(r["text"])}
        for r in store.conn.execute(
            "SELECT wa_id, status, text, replaces_json FROM working_agreements "
            "ORDER BY wa_id"
        )
        if rec_id in _json_list(r["replaces_json"])
    ]
    terms = [
        {"id": r["id"], "term": r["term"]}
        for r in store.conn.execute(
            "SELECT id, term, basis_id FROM glossary_terms ORDER BY id"
        )
        if r["basis_id"] == rec_id
    ]
    return {
        "supersedes": [{"id": r["src"], "kind": r["kind"]} for r in links],
        "agreements": agreements,
        "terms": terms,
        "none": not (links or agreements or terms),
    }


def _json_list(raw):
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def archive_row(store, context, table, key):
    """The old row an archive record stands for, read-only (None if gone)."""
    if table == DECISION_TABLE:
        from expnote.research.decision_store import read_store

        with read_store(context.entry.id) as decisions:
            if decisions is None:
                return None
            for scope in decisions._scopes(None):
                for row in decisions.rows(scope):
                    if row["id"] == key:
                        return {**row, "scope": scope}
        return None
    if not store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone():
        return None
    from expnote.research.annotation_store import KEYS

    if table == MAP_NODE_TABLE:
        topic, _, node = str(key).partition(":")
        found = store.conn.execute(
            "SELECT * FROM map_nodes WHERE topic_id=? AND node_id=?", (topic, node)
        ).fetchone()
        return None if found is None else dict(found)
    column = KEYS.get(table)
    if column is None:
        return None
    found = store.conn.execute(
        f"SELECT * FROM {table} WHERE {column}=?", (key,)
    ).fetchone()
    return None if found is None else dict(found)


# ---- the old commands, keys and endpoints (5.5, 5.6) --------------------------------


# The old commands that also answer the new model's ids. Their path is
# retired for an old id only (a `DQ-`); a `DSN-` id still answers, reopens,
# withdraws or is ruled on through the same command after adoption.
ID_AWARE_COMMANDS = (
    "decision answer",
    "decision reopen",
    "decision withdraw",
)


def _new_model_id(args, kwargs) -> bool:
    """Whether the command was given an id the new model owns (`DSN-`)."""
    from expnote.research.methodology_cli import is_decision_id

    ident = kwargs.get("ident")
    if ident is None and args:
        ident = args[0]
    return isinstance(ident, str) and is_decision_id(ident)


def retire_commands(app):
    """Make each retired command of the `discuss` app return RETIRED_COMMAND on
    an adopted project, and run as before on a project that is not adopted.

    The command reads its arguments first (a missing option is still a usage
    error, and writes nothing); the refusal then goes out in the usual
    envelope, naming the command instead of writing it. A command the new
    model shares (`decision answer|reopen|withdraw`) is retired for an old
    `DQ-` id alone; given a `DSN-` id it runs (C11a, the C9 over-reach).
    """
    from expnote.research.discuss_cli import invoked, run_command

    def guard(path, callback):
        @functools.wraps(callback)
        def run(*args, **kwargs):
            if path in ID_AWARE_COMMANDS and _new_model_id(args, kwargs):
                return callback(*args, **kwargs)
            if project_adopted(kwargs.get("project")):
                error = retired_command(path)

                def refuse():
                    raise error

                run_command(
                    invoked(f"discuss {path}"), bool(kwargs.get("as_json")), refuse
                )
            return callback(*args, **kwargs)

        return run

    for path, info in _command_infos(app):
        if path in RETIRED_COMMANDS:
            info.callback = guard(path, info.callback)


def _command_infos(app, prefix=""):
    """(path, CommandInfo) for every command of a Typer app, nested included."""
    for info in getattr(app, "registered_commands", ()):
        name = info.name or (info.callback.__name__.replace("_", "-"))
        yield f"{prefix}{name}", info
    for group in getattr(app, "registered_groups", ()):
        inner = getattr(group, "typer_instance", None)
        if inner is None:
            continue
        name = f"{group.name} " if group.name else ""
        yield from _command_infos(inner, f"{prefix}{name}")


def check_words(words, act="adopt"):
    """The user's words authorize `act` (5.6), checked by the preview too.

    The store holds the rule; this names it for the command, so a wrong-act
    choice fails with CHOICE_MISMATCH before anything is planned or written.
    """
    if words is None:
        raise words_required()
    ms._check_act(words, act)
    return words


def refuse_respond_keys(store, payload):
    """Refuse the old `respond` keys on an adopted project (5.5, 16 item 50).

    A retired key is refused by its presence: `rulings: []` and
    `rulings: null` are the old surface too, not an empty new one. So is a
    glossary entry resting on an old annotation (`basis`), which the archive
    cannot answer for.
    """
    if not isinstance(payload, dict) or not adopted(store):
        return
    for key in RETIRED_RESPOND_KEYS:
        if key in payload:
            raise retired_key(key)
    for entry in payload.get("glossary") or []:
        if isinstance(entry, dict) and "basis" in entry:
            raise retired_key("glossary.basis")
    round_options = payload.get("round")
    if isinstance(round_options, dict) and round_options.get("basis"):
        raise ResearchError(
            "USAGE_RETIRED_KEY",
            "round.basis is retired: a round closes on the user's words",
            exit_code=2,
            remediation="round: {close: true, quote: '<the user's words>'}",
            details={"retired": "round.basis", "useInstead": "round.quote/choice"},
        )

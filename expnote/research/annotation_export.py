"""Deterministic, published-only discussion backup using Research writeback."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from expnote.db import now_iso
from expnote.research.annotation_store import (
    INSTRUCTIONS_SINCE,
    TABLES,
    AnnotationStore,
    backfill_annotation_scopes,
    methodology_rows,
)
from expnote.research.decision_export import ExportPlan, sha256_bytes
from expnote.research.errors import ResearchError
from expnote.research.writeback import _apply_one, plan_owned_file, write_lock

RESTORE_PARTIAL = {
    "code": "STORE_RESTORE_PARTIAL",
    "message": (
        "this JSONL backup carries the discussion tables only. It does not "
        "carry the methodology records (rulings, Decisions, Questions, Risks, "
        "findings, working agreements, links, source references, record "
        "events), the user's words (`user_words`), batch instructions, plan "
        "links and exemptions, document texts, document supplements (which "
        "documents are attached to which version), or the columns "
        "`discussion_rounds.close_words` and `glossary_terms.words_id`; none "
        "of them is restored. A published batch left without an instruction "
        "stays history and asks for nothing. The export bundle carries all of "
        "them: restore it into an empty store with `expnote methodology "
        "restore-export DIR --apply`."
    ),
    "remediation": "expnote methodology restore-export DIR --apply",
}


WORKFLOW_TABLES = ("annotation_reads", "annotation_outcomes")

# The store's `document_capabilities` switch is the user's own UI/edit policy,
# not methodology content: no export carries it, no restore installs it.
CAPABILITIES_META = "document_capabilities"


class OverviewScope:
    """The rows that belong to Overview (and Runs) documents, which carry no
    topic: their documents, versions, texts, annotations and what hangs off
    them. A methodology export leaves every one of them out (R7), and a bundle
    without them restores whole: nothing it keeps names one of them."""

    def __init__(self, store):
        conn = store.conn
        self.docs = {
            r[0]
            for r in conn.execute(
                "SELECT doc_id FROM discussion_docs WHERE topic_id IS NULL"
            )
        }
        self.anns = {
            r[0]
            for r in conn.execute(
                "SELECT id, doc_id, topic_id FROM annotations"
            )
            if r[2] is None or r[1] in self.docs
        }
        self.replies = {
            str(r[0])
            for r in conn.execute(
                "SELECT reply_id, annotation_id FROM annotation_replies"
            )
            if r[1] in self.anns
        }
        used = {
            r[0]
            for r in conn.execute("SELECT sha256, doc_id FROM doc_versions")
            if r[1] not in self.docs
        }
        self.shas = {
            r[0]
            for r in conn.execute("SELECT sha256, doc_id FROM doc_versions")
            if r[1] in self.docs and r[0] not in used
        }
        self.records = self.anns | self.docs
        self.batches = {
            r[0]
            for r in conn.execute("SELECT batch_id, doc_id FROM review_batches")
            if r[1] in self.docs
        }
        self.outcomes = set()
        if "annotation_outcomes" in _present_tables(store):
            self.outcomes = {
                str(r[0])
                for r in conn.execute(
                    "SELECT seq, annotation_id FROM annotation_outcomes"
                )
                if r[1] in self.anns
            }

    def owns(self, table, row) -> bool:
        """Whether `row` of `table` (a mapping) belongs to an Overview doc."""
        if table in ("discussion_docs", "doc_versions", "review_batches"):
            return row.get("doc_id") in self.docs
        if table == "batch_instructions":
            return (
                row.get("batch_id") in self.batches
                or row.get("delivered_doc") in self.docs
            )
        if table == "doc_supplements":
            return (
                row.get("parent_doc_id") in self.docs
                or row.get("child_doc_id") in self.docs
            )
        if table == "annotations":
            return row.get("id") in self.anns
        if table in (
            "annotation_replies",
            "reader_cursors",
            *WORKFLOW_TABLES,
        ):
            return row.get("annotation_id") in self.anns
        if table == "doc_texts":
            return row.get("sha256") in self.shas
        if table in (
            "records",
            "record_aliases",
            "archive_marks",
            "record_events",
            "blueprint_record_groups",
            "blueprint_record_titles",
            "blueprint_step_hints",
            "blueprint_step_records",
        ):
            return row.get("rec_id") in self.records
        if table == "links":
            return row.get("src") in self.records or row.get("dst") in self.records
        if table == "review_marks":
            return (
                row.get("rec_id") in self.records
                or row.get("source") in self.records
            )
        if table == "source_refs":
            return row.get("rec_id") in self.records or (
                row.get("kind") == "document" and row.get("target") in self.docs
            )
        if table == "counters":
            name = str(row.get("name") or "")
            return any(name.endswith(f":{d}") for d in self.docs)
        if table == "annotation_events":
            kind, ident = row.get("entity_type"), str(row.get("entity_id"))
            if kind == "annotation" or kind in ("cursor", "read"):
                return ident in self.anns
            if kind in ("doc", "version"):
                return ident in self.docs
            if kind == "reply":
                return ident in self.replies
            if kind == "outcome":
                return ident in self.outcomes
            return kind == "store" and ident == CAPABILITIES_META
        if table == "meta":
            return row.get("key") == CAPABILITIES_META
        return False


def _present_tables(store) -> set[str]:
    return {
        r[0]
        for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def restore_warnings() -> list[dict]:
    """The warning `restore-store` reports with every restore of this JSONL."""
    return [dict(RESTORE_PARTIAL)]


def _json_line(row: dict) -> str:
    """One JSONL line; U+2028/U+2029 escaped so no reader splits a row there."""
    text = json.dumps(row, ensure_ascii=False, sort_keys=True)
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text + "\n"


def export_bytes(
    store: AnnotationStore,
    *,
    round_id=None,
    include_drafts=False,
    exclude_overview=False,
):
    """The store's rows as JSONL: published only, or (the bundle's mode) the
    whole store, drafts, every event and the `sqlite_sequence` marks too.
    `exclude_overview` leaves out every row of an Overview or Runs document
    (a methodology bundle carries none)."""
    scope = OverviewScope(store) if exclude_overview else None
    records = []
    published = {
        a["id"] for a in store.rows("annotations") if a["visibility"] == "published"
    }
    batches = {
        b["batch_id"]
        for b in store.rows("review_batches")
        if b["status"] == "published"
    }
    present = _present_tables(store)
    for table in TABLES:
        if table not in present:
            continue
        for row in store.rows(table):
            if scope is not None and scope.owns(table, row):
                continue
            if not include_drafts:
                if table == "annotations" and row["id"] not in published:
                    continue
                if table == "review_batches" and row["batch_id"] not in batches:
                    continue
                if (
                    table
                    in ("annotation_replies", "reader_cursors", *WORKFLOW_TABLES)
                    and row.get("annotation_id") not in published
                ):
                    continue
                if table == "annotation_events":
                    if (
                        row["entity_type"] == "annotation"
                        and row["entity_id"] not in published
                    ):
                        continue
                    if (
                        row["entity_type"] == "batch"
                        and row["entity_id"] not in batches
                    ):
                        continue
                    if row["entity_type"] in ("batch", "annotation"):
                        after = json.loads(row["after"]) if row["after"] else None
                        field = (
                            "visibility"
                            if row["entity_type"] == "annotation"
                            else "status"
                        )
                        if not after or after.get(field) != "published":
                            continue
                        before = json.loads(row["before"]) if row["before"] else None
                        if before and before.get(field) == "draft":
                            row = {**row, "before": None}
            records.append({"recordType": table, **row})
    if include_drafts:
        # The high-water marks of the AUTOINCREMENT tables, so a restored row
        # never reuses the id of a row that was deleted.
        for name, seq in store.conn.execute(
            "SELECT name, seq FROM sqlite_sequence ORDER BY name"
        ):
            records.append({"recordType": "sqlite_sequence", "name": name, "seq": seq})
    if round_id is not None:
        docs = {
            r["doc_id"]
            for r in records
            if r["recordType"] == "discussion_docs" and r["topic_id"] == round_id
        }
        anns = {
            r["id"]
            for r in records
            if r["recordType"] == "annotations" and r["topic_id"] == round_id
        }
        batches = {
            r["batch_id"]
            for r in records
            if r["recordType"] == "review_batches" and r["doc_id"] in docs
        }
        replies = {
            str(r["reply_id"])
            for r in records
            if r["recordType"] == "annotation_replies" and r["annotation_id"] in anns
        }
        identities = {
            "round": {round_id},
            "doc": docs,
            "version": docs,
            "annotation": anns,
            "batch": batches,
            "reply": replies,
            "topic": {round_id},
            "cursor": anns,
            "read": anns,
            "outcome": {
                str(r["seq"])
                for r in records
                if r["recordType"] == "annotation_outcomes"
                and r.get("annotation_id") in anns
            },
        }
        records = [
            r
            for r in records
            if (
                r.get("topic_id") == round_id
                or r.get("doc_id") in docs
                or r.get("annotation_id") in anns
                or (
                    r["recordType"] == "annotation_events"
                    and r["entity_id"] in identities.get(r["entity_type"], set())
                )
            )
        ]
    return "".join(_json_line(r) for r in records).encode("utf-8")


def parse_export(data: bytes) -> dict[str, list[dict]]:
    # A v17 backup names neither workflow table (and its annotation rows
    # carry no `intent`); both start empty here, so it parses unchanged
    # into a v18 store. A record type this build does not know is still
    # refused below (KeyError -> EXPORT_INVALID), never silently dropped.
    records = {
        table: [] for table in (*TABLES, "round_approvals")
    }
    try:
        for line in data.decode("utf-8").split("\n"):
            if not line.strip():
                continue
            row = json.loads(line)
            table = row.pop("recordType")
            if table == "sqlite_sequence":
                records.setdefault("sqlite_sequence", []).append(row)
                continue
            records[table].append(row)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ResearchError(
            "EXPORT_INVALID", f"invalid annotations export: {error}", exit_code=2
        ) from None
    return _upgrade_records(records)


def plan_export(store, ctx, target, *, force=False):
    data = export_bytes(store)
    # Nothing to back up before the first topic exists: no file is created.
    if not store.rows("discussion_topics") and not target.exists():
        return ExportPlan(None, data, sha256_bytes(data), None)
    change = plan_owned_file(ctx, target, data, "annotations-export")
    problem = None
    if change is not None and change.before_sha256 is not None and not force:
        if change.before_sha256 != store.meta_get("export_sha256"):
            problem = ResearchError(
                "EXPORT_DIVERGED",
                f"{target} changed outside expnote",
                exit_code=5,
                remediation="expnote discuss export-store --apply --force",
            )
    return ExportPlan(change, data, sha256_bytes(data), problem)


def sync_export(store, ctx, target, *, command, force=False):
    with write_lock(ctx), store.transaction():
        plan = plan_export(store, ctx, target, force=force)
        if plan.problem:
            raise plan.problem
        record = (
            _apply_one(
                ctx, plan.change, command=command, authorization=None, no_quiet=True
            )
            if plan.change
            else None
        )
        store.meta_set("export_sha256", plan.sha256)
    return plan, record


def _normalise_annotation_rows(rows, *, scoped=True):
    """Assign scope_kind/scope_id/local_no to pre-v15 rows, in memory.

    Rows are copies; the caller's backup data is not mutated. Rows that
    already carry complete scope fields keep them (and seed the used
    set); the rest are numbered by `number` within their derived scope
    (doc_id when present, else topic_id), which is exactly the v15
    migration's backfill, so a restored pre-v15 backup exports the same
    scopes the migration would have assigned.
    """
    rows = [dict(r) for r in rows]
    if not scoped:
        return rows

    def order(row):
        number = row.get("number")
        return (number if isinstance(number, int) else 0, str(row.get("id", "")))

    per_scope = {}
    for row in rows:
        if (
            row.get("scope_kind")
            and row.get("scope_id")
            and row.get("local_no") is not None
        ):
            key = (row["scope_kind"], row["scope_id"])
            per_scope[key] = max(per_scope.get(key, 0), int(row["local_no"]))
    for row in sorted(rows, key=order):
        if (
            row.get("scope_kind")
            and row.get("scope_id")
            and row.get("local_no") is not None
        ):
            continue
        kind = row.get("scope_kind") or ("doc" if row.get("doc_id") else "topic")
        ident = row.get("scope_id") or (
            row.get("doc_id") if kind == "doc" else row.get("topic_id")
        )
        if not ident:
            raise ResearchError(
                "BUNDLE_INVALID",
                f"annotation {row.get('id')} has neither a document nor a topic",
                exit_code=5,
            )
        key = (kind, ident)
        per_scope[key] = per_scope.get(key, 0) + 1
        row["scope_kind"] = kind
        row["scope_id"] = ident
        row["local_no"] = per_scope[key]
    return rows


def _basis_is_valid(row, basis):
    """The basis rule restore enforces: same topic for methodology rows;
    same document for NULL-topic (Overview) rows."""
    if (
        basis is None
        or basis.get("visibility") != "published"
        or basis.get("confirmation") == "corrected"
        or basis.get("origin") not in ("ui", "external_edit", "relayed", "import")
    ):
        return False
    if row.get("topic_id") is not None:
        return basis.get("topic_id") == row.get("topic_id")
    return row.get("doc_id") is not None and basis.get("doc_id") == row.get("doc_id")


def restore_rows(store, records, *, replace=False, checked=False):
    records = _upgrade_records(records)
    if "discussion_docs" in records:
        doc_columns = {
            r[1] for r in store.conn.execute("PRAGMA table_info(discussion_docs)")
        }
        if "carrier" in doc_columns:
            # Pre-v23 backups/bundles carry no `carrier` column: mirror
            # `_migrate_v22_to_v23` so Overview docs (topic_id IS NULL) stay
            # file-backed instead of falling into the column default `'sqlite'`.
            records = {
                **records,
                "discussion_docs": [
                    (
                        {
                            **row,
                            "carrier": (
                                "file" if row.get("topic_id") is None else "sqlite"
                            ),
                        }
                        if row.get("carrier") is None
                        else row
                    )
                    for row in records.get("discussion_docs", [])
                ],
            }
    if "annotations" in records:
        ann_columns = {
            r[1] for r in store.conn.execute("PRAGMA table_info(annotations)")
        }
        records = {
            **records,
            "annotations": _normalise_annotation_rows(
                records.get("annotations", []), scoped="scope_kind" in ann_columns
            ),
        }
    ann_rows = records.get("annotations", [])
    by_id = {r["id"]: r for r in ann_rows if "id" in r}
    for row in ann_rows:
        if (
            row.get("status") in ("settled", "dismissed")
            and row.get("status_by") == "agent"
        ):
            basis_id = row.get("status_basis")
            basis = by_id.get(basis_id) if basis_id else None
            if not _basis_is_valid(row, basis):
                raise ResearchError(
                    "USER_ONLY",
                    "cannot restore agent-settled annotation without a valid "
                    "user-origin basis",
                    exit_code=5,
                )
    # Workflow rows name an annotation the backup must carry (in a
    # `replace` their target can only be a restored row; otherwise a row
    # already in the store counts too). The v18 columns may or may not
    # declare a foreign key, so the check is made here, before any row is
    # written, rather than left to whatever the schema happened to say.
    known_annotations = set(by_id)
    if not replace:
        present = _present_tables(store)
        if "annotations" in present:
            known_annotations.update(
                r[0]
                for r in store.conn.execute("SELECT id FROM annotations")
            )
    for table in WORKFLOW_TABLES:
        for row in records.get(table, []) or []:
            if row.get("annotation_id") not in known_annotations:
                raise ResearchError(
                    "BUNDLE_INVALID",
                    f"a {table} row names annotation "
                    f"{row.get('annotation_id')!r}, which the backup does "
                    "not carry",
                    exit_code=5,
                )
    held = methodology_rows(store) if replace else []
    if held:
        raise ResearchError(
            "RESTORE_NEEDS_BUNDLE",
            "the store holds methodology records ("
            + ", ".join(held)
            + "), which this JSONL backup does not carry; replacing would lose "
            "them or fail midway",
            exit_code=5,
            remediation=(
                "stop the web server and copy a store backup "
                "(annotations.sqlite.v<N>.bak) over annotations.sqlite"
            ),
        )
    # Counters alone do not make a store non-empty: a fresh v15 store
    # seeds the `doc` counter, and restoring into it merges by max below.
    held = any(store.rows(t) for t in TABLES if t != "counters")
    if held and not replace and not checked:
        raise ResearchError(
            "STORE_NOT_EMPTY", "annotations store is not empty", exit_code=5
        )
    existing_counters = {}
    counter_trigger = None
    if held:
        # `replace` empties every row; `checked` means the caller verified the
        # store is empty under its own lock, so the rows left are the schema's
        # own (a `store migrate` event) and are cleared first. Counter
        # high-water marks survive a replace: they are captured here and
        # merged back (max) after the restore, in this same transaction,
        # without tripping counters_no_delete.
        if store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='counters'"
        ).fetchone():
            existing_counters = dict(
                store.conn.execute("SELECT name, next_no FROM counters").fetchall()
            )
            trigger_row = store.conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='counters_no_delete'"
            ).fetchone()
            counter_trigger = trigger_row[0] if trigger_row else None
            if counter_trigger:
                store.conn.execute("DROP TRIGGER counters_no_delete")
        trigger = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='annotations_no_delete_published'"
        ).fetchone()[0]
        store.conn.execute("DROP TRIGGER annotations_no_delete_published")
        present_tables = _present_tables(store)
        for table in reversed(TABLES):
            if table in present_tables:
                store.conn.execute(f"DELETE FROM {table}")
        store.conn.execute(trigger)
        if counter_trigger:
            store.conn.execute(counter_trigger)
    present = _present_tables(store)
    for table in TABLES:
        # A v17 backup (or a records dict built by hand) has no workflow
        # keys; a missing key is an empty table, never a KeyError. Rows
        # for a table the target schema does not have are refused by
        # _insert_row, not silently dropped.
        rows = records.get(table, []) or []
        if table not in present and rows:
            raise ResearchError(
                "BUNDLE_INVALID",
                f"the backup carries {table} rows but the target schema "
                "has no such table",
                exit_code=5,
            )
        if table not in present:
            continue
        if table == "annotations":
            _restore_annotations(store, rows)
            continue
        if table == "counters":
            for row in rows:
                store.conn.execute(
                    "INSERT INTO counters(name, next_no) VALUES (?,?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "next_no=MAX(next_no, excluded.next_no)",
                    (row["name"], int(row["next_no"])),
                )
            continue
        for row in rows:
            _insert_row(store, table, row)
    # Scopes/counters for rows a pre-v15 backup did not carry (the rows
    # were normalised in memory above; this seeds counters and raises
    # any counter a backup left below the numbers it uses).
    backfill_annotation_scopes(store)
    for name, next_no in sorted(existing_counters.items()):
        store.conn.execute(
            "INSERT INTO counters(name, next_no) VALUES (?,?) "
            "ON CONFLICT(name) DO UPDATE SET "
            "next_no=MAX(next_no, excluded.next_no)",
            (name, int(next_no)),
        )
    _restore_sequences(store, records.get("sqlite_sequence", []))
    if not checked:
        _hold_batches_as_history(store)
    return sum(len(rows) for rows in records.values())


def _hold_batches_as_history(store) -> None:
    """A restored published batch without an instruction reads as history.

    This JSONL carries no `batch_instructions`, so such a batch had its
    instruction in the backed-up store and must not wait for one again. A
    batch is uninstructed when it was published at or after
    `meta.batch_instructions_since`; that mark moves to just after the latest
    such publication when it lies at or before it.
    """
    latest = store.conn.execute(
        "SELECT MAX(published_at) FROM review_batches b WHERE status='published' "
        "AND NOT EXISTS (SELECT 1 FROM batch_instructions i "
        "WHERE i.batch_id=b.batch_id)"
    ).fetchone()[0]
    since = store.meta_get(INSTRUCTIONS_SINCE)
    if latest is None or since is None or since > latest:
        return
    try:
        after = (datetime.fromisoformat(latest) + timedelta(seconds=1)).isoformat()
    except ValueError:
        after = latest + " "
    store.meta_set(INSTRUCTIONS_SINCE, max(now_iso(), after))


def _insert_row(store, table, row) -> None:
    """Report invalid columns and constraint violations as bundle errors."""
    try:
        store.insert(table, row)
    except (ValueError, sqlite3.IntegrityError) as error:
        raise ResearchError(
            "BUNDLE_INVALID",
            f"a {table} row does not match the schema: {error}",
            exit_code=5,
        ) from None


def _restore_annotations(store, rows) -> None:
    """Every annotation, its settled `basis` only once all rows are in.

    A published annotation settled on another settled one forms a chain; the
    schema's insert trigger checks the basis row exists, so each settled row
    is inserted open and its status applied after the whole set is present.
    """
    settled = []
    for row in rows:
        if row.get("status") in ("settled", "dismissed") and (
            row.get("status_by") == "agent"
        ):
            settled.append(row)
            _insert_row(
                store,
                "annotations",
                {
                    **row,
                    "status": "open",
                    "status_by": "user",
                    "status_basis": None,
                },
            )
        else:
            _insert_row(store, "annotations", row)
    for row in settled:
        try:
            store.conn.execute(
                "UPDATE annotations SET status=?, status_by=?, status_basis=? "
                "WHERE id=?",
                (row["status"], "agent", row.get("status_basis"), row["id"]),
            )
        except sqlite3.IntegrityError as error:
            raise ResearchError(
                "RESTORE_INVALID",
                f"annotation {row['id']} cannot take its settled state: {error}",
                exit_code=5,
            ) from None


def _restore_sequences(store, rows) -> None:
    """The AUTOINCREMENT high-water marks, so a restored id is never reused."""
    tables = {
        r[0]
        for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    has_sequence = "sqlite_sequence" in tables
    for row in rows:
        name, seq = row.get("name"), row.get("seq")
        if not isinstance(name, str) or not isinstance(seq, int):
            raise ResearchError(
                "BUNDLE_INVALID",
                "a sqlite_sequence row needs a table name and an integer seq",
                exit_code=5,
            )
        if name not in tables or not has_sequence:
            # Nothing was inserted into that table, so no mark was made.
            continue
        changed = store.conn.execute(
            "UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, name)
        )
        if changed.rowcount == 0:
            store.conn.execute(
                "INSERT INTO sqlite_sequence(name, seq) VALUES(?, ?)", (name, seq)
            )


def _upgrade_records(records):
    if not any("folder_rel" in r for r in records.get("discussion_rounds", [])):
        # The modern path: rows pass through unchanged (a v17 annotation
        # row simply has no `intent`; a v18 row keeps its own), and every
        # known table is present in the result, workflow tables included.
        return {
            **{t: records.get(t, []) or [] for t in TABLES},
            "sqlite_sequence": records.get("sqlite_sequence", []),
        }
    if any(records.get(t) for t in WORKFLOW_TABLES):
        # A v1 backup predates the workflow tables by many versions; rows
        # for them in such a backup are not a v1 backup at all, and are
        # refused rather than dropped by the legacy upgrade below.
        raise ResearchError(
            "BUNDLE_INVALID",
            "a pre-v2 backup cannot carry annotation_reads or "
            "annotation_outcomes rows",
            exit_code=5,
        )
    from pathlib import Path

    from expnote.research.annotation_store import (
        SCHEMA_V1_SQL,
        _migrate_v1_to_v2,
        _migrate_v2_to_v3,
        _migrate_v3_to_v4,
        _migrate_v4_to_v5,
        _migrate_v5_to_v6,
        _migrate_v6_to_v7,
        _migrate_v7_to_v8,
        _migrate_v8_to_v9,
        _migrate_v9_to_v10,
        _migrate_v10_to_v11,
        _migrate_v11_to_v12,
    )

    with AnnotationStore(
        sqlite3.connect(":memory:", isolation_level=None), Path(":memory:")
    ) as legacy:
        legacy.conn.executescript(SCHEMA_V1_SQL)
        legacy.meta_set("schema_version", "1")
        for table, rows in records.items():
            if table == "sqlite_sequence":
                continue
            for row in rows:
                columns = ",".join(row)
                legacy.conn.execute(
                    f"INSERT INTO {table} ({columns}) "
                    f"VALUES ({','.join('?' for _ in row)})",
                    tuple(row.values()),
                )
        _migrate_v1_to_v2(legacy)
        _migrate_v2_to_v3(legacy)
        _migrate_v3_to_v4(legacy)
        _migrate_v4_to_v5(legacy)
        _migrate_v5_to_v6(legacy)
        _migrate_v6_to_v7(legacy)
        _migrate_v7_to_v8(legacy)
        _migrate_v8_to_v9(legacy)
        _migrate_v9_to_v10(legacy)
        _migrate_v10_to_v11(legacy)
        _migrate_v11_to_v12(legacy)
        legacy_tables = {
            r[0]
            for r in legacy.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        return {
            **{
                t: (
                    legacy.rows(t)
                    if t in TABLES and t in legacy_tables
                    else []
                )
                for t in TABLES
            },
            "sqlite_sequence": records.get("sqlite_sequence", []),
        }

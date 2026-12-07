"""Deterministic, published-only discussion backup using Research writeback."""

from __future__ import annotations

import json

from expnote.research.annotation_store import TABLES, AnnotationStore
from expnote.research.decision_export import ExportPlan, sha256_bytes
from expnote.research.errors import ResearchError
from expnote.research.writeback import _apply_one, plan_owned_file, write_lock


def export_bytes(store: AnnotationStore, *, round_id=None) -> bytes:
    records = []
    published = {
        a["id"] for a in store.rows("annotations") if a["visibility"] == "published"
    }
    batches = {
        b["batch_id"]
        for b in store.rows("review_batches")
        if b["status"] == "published"
    }
    for table in TABLES:
        for row in store.rows(table):
            if table == "annotations" and row["id"] not in published:
                continue
            if table == "review_batches" and row["batch_id"] not in batches:
                continue
            if (
                table in ("annotation_replies", "reader_cursors")
                and row["annotation_id"] not in published
            ):
                continue
            if table == "annotation_events":
                if (
                    row["entity_type"] == "annotation"
                    and row["entity_id"] not in published
                ):
                    continue
                if row["entity_type"] == "batch" and row["entity_id"] not in batches:
                    continue
                if row["entity_type"] in ("batch", "annotation"):
                    after = json.loads(row["after"]) if row["after"] else None
                    field = (
                        "visibility" if row["entity_type"] == "annotation" else "status"
                    )
                    if not after or after.get(field) != "published":
                        continue
                    before = json.loads(row["before"]) if row["before"] else None
                    if before and before.get(field) == "draft":
                        row = {**row, "before": None}
            records.append({"recordType": table, **row})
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
    return "".join(
        json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records
    ).encode("utf-8")


def parse_export(data: bytes) -> dict[str, list[dict]]:
    records = {table: [] for table in (*TABLES, "round_approvals")}
    try:
        for line in data.decode("utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            table = row.pop("recordType")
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


def restore_rows(store, records, *, replace=False):
    records = _upgrade_records(records)
    ann_rows = records.get("annotations", [])
    by_id = {r["id"]: r for r in ann_rows if "id" in r}
    for row in ann_rows:
        if (
            row.get("status") in ("settled", "dismissed")
            and row.get("status_by") == "agent"
        ):
            basis_id = row.get("status_basis")
            basis = by_id.get(basis_id) if basis_id else None
            if (
                basis is None
                or basis.get("topic_id") != row.get("topic_id")
                or basis.get("visibility") != "published"
                or basis.get("confirmation") == "corrected"
                or basis.get("origin")
                not in ("ui", "external_edit", "relayed", "import")
            ):
                raise ResearchError(
                    "USER_ONLY",
                    "cannot restore agent-settled annotation without a valid "
                    "user-origin basis",
                    exit_code=5,
                )
    if any(store.rows(t) for t in TABLES):
        if not replace:
            raise ResearchError(
                "STORE_NOT_EMPTY", "annotations store is not empty", exit_code=5
            )
        trigger = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='annotations_no_delete_published'"
        ).fetchone()[0]
        store.conn.execute("DROP TRIGGER annotations_no_delete_published")
        for table in reversed(TABLES):
            store.conn.execute(f"DELETE FROM {table}")
        store.conn.execute(trigger)
    for table in TABLES:
        rows = records[table]
        if table == "annotations":
            rows = sorted(
                rows,
                key=lambda r: (
                    1
                    if r.get("status") in ("settled", "dismissed")
                    and r.get("status_by") == "agent"
                    else 0
                ),
            )
        for row in rows:
            store.insert(table, row)
    return sum(len(rows) for rows in records.values())


def _upgrade_records(records):
    if not any("folder_rel" in r for r in records.get("discussion_rounds", [])):
        return {t: records.get(t, []) for t in TABLES}
    import sqlite3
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
        return {t: legacy.rows(t) for t in TABLES}

"""Deterministic, published-only discussion backup using Research writeback."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from expnote.db import now_iso
from expnote.research.annotation_store import (
    INSTRUCTIONS_SINCE,
    TABLES,
    AnnotationStore,
    backfill_annotation_scopes,
    methodology_rows,
)
from expnote.research.decision_export import sha256_bytes
from expnote.research.doc_kinds import METHODOLOGY_DOC, RETIRED_DOC_KINDS
from expnote.research.errors import ResearchError
from expnote.research.writeback import (
    _append_audit,
    _busy,
    _create_no_clobber,
    _journal_copy,
    _replace_with_retry,
    _write_temp,
    cas_mismatch,
    vault_rel,
    write_lock,
)

# Meta keys (machine-local: the bundle leaves every `*_export_sha256` out).
# `{relative path: sha256}` of the export files expnote wrote, and of the files
# the running write is about to produce; `export_sha256` is the hash of the
# single `annotations.jsonl` that earlier versions wrote.
EXPORT_META = "annotations_export_sha256"
PENDING_META = "annotations_pending_export_sha256"
LEGACY_META = "export_sha256"

PROJECT_FILE = "project.jsonl"
# Full primary key of each table: the order of the rows within one export file.
SORT_KEYS = {
    "discussion_topics": ("topic_id",),
    "discussion_rounds": ("topic_id", "round_no"),
    "discussion_docs": ("doc_id",),
    "doc_versions": ("doc_id", "version_seq"),
    "doc_version_amends": ("doc_id", "version_seq", "rev"),
    "review_batches": ("batch_id",),
    "annotations": ("number", "id"),
    "annotation_replies": ("reply_id",),
    "user_confirmations": ("target",),
    "reader_cursors": ("reader_id", "annotation_id"),
    "annotation_events": ("seq",),
    "map_nodes": ("topic_id", "node_id"),
    "map_edges": ("topic_id", "src", "rel", "dst"),
    "map_rulings": ("topic_id", "node_id", "decision_scope", "decision_number"),
    "map_changes": ("seq",),
    "roadmap_subjects": ("subject_id",),
    "roadmap_nodes": ("node_id",),
    "ruling_meta": ("target",),
    "user_decisions": ("number", "id"),
    "decision_cursors": ("reader_id", "decision_id"),
    "main_decisions": ("id",),
    "main_decision_members": ("target",),
    "review_flags": ("target",),
    "decision_thread": ("number",),
    "discussion_briefs": ("number", "id"),
    "discussion_diagrams": ("diagram_id",),
    "glossary_terms": ("number", "id"),
    "glossary_cursors": ("reader_id", "term_id"),
    "review_delegation": ("number",),
    "counters": ("name",),
    "annotation_outcomes": ("seq",),
    "annotation_reads": ("annotation_id",),
    "doc_id_aliases": ("old_id", "new_id"),
}

RESTORE_PARTIAL = {
    "code": "STORE_RESTORE_PARTIAL",
    "message": (
        "this JSONL backup carries the discussion tables only. It does not "
        "carry the methodology records (rulings, Decisions, Questions, Risks, "
        "findings, working agreements, links, source references, record "
        "events), the user's words (`user_words`), batch instructions, plan "
        "links and exemptions, document texts, document supplements (which "
        "documents are attached to which version), page attachments, or the columns "
        "`discussion_rounds.close_words` and `glossary_terms.words_id`; none "
        "of them is restored. A published batch left without an instruction "
        "stays history and asks for nothing. The export bundle carries all of "
        "them (of an attachment its row; the file is in `expnote backup`): restore "
        "it into an empty store with `expnote methodology "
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
        texts = list(conn.execute("SELECT sha256, doc_id FROM doc_versions"))
        if "doc_version_amends" in _present_tables(store):
            texts += conn.execute("SELECT sha256, doc_id FROM doc_version_amends")
        used = {r[0] for r in texts if r[1] not in self.docs}
        self.shas = {r[0] for r in texts if r[1] in self.docs and r[0] not in used}
        # A plan page is stored under its plan's id, and that record is the plan's.
        plans = set()
        if "records" in _present_tables(store):
            plans = {
                r[0]
                for r in conn.execute("SELECT rec_id FROM records WHERE kind='plan'")
            }
        self.records = self.anns | (self.docs - plans)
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
        if table in (
            "discussion_docs",
            "doc_versions",
            "doc_version_amends",
            "review_batches",
            "doc_attachments",
        ):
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
            if name in ("an", "ev", "rdoc") or name.startswith("ev:"):
                return True
            return any(name.endswith(f":{d}") for d in self.docs)
        if table == "doc_id_aliases":
            return row.get("new_id") in self.docs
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
    records = _export_records(
        store,
        round_id=round_id,
        include_drafts=include_drafts,
        exclude_overview=exclude_overview,
    )
    return "".join(_json_line(r) for r in records).encode("utf-8")


def _export_records(
    store, *, round_id=None, include_drafts=False, exclude_overview=False
) -> list[dict]:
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
    return records


# The tables `Owners` looks a record's owner up in.
_OWNER_INDEX = (
    "annotations",
    "annotation_replies",
    "annotation_outcomes",
    "review_batches",
    "user_decisions",
    "ruling_meta",
    "glossary_terms",
    "discussion_briefs",
    "discussion_diagrams",
)


class Owners:
    """Which export file holds each record: its document, else its topic, else
    the project file. Every record has exactly one owner."""

    def __init__(self, rows: dict[str, list[dict]]):
        def index(table, key, value):
            return {str(r[key]): r.get(value) for r in rows.get(table, [])}

        self.annotations = {
            str(r["id"]): (r.get("doc_id"), r.get("topic_id"))
            for r in rows.get("annotations", [])
        }
        self.replies = index("annotation_replies", "reply_id", "annotation_id")
        self.outcomes = index("annotation_outcomes", "seq", "annotation_id")
        self.batches = index("review_batches", "batch_id", "doc_id")
        self.decisions = index("user_decisions", "id", "topic_id")
        self.rulings = index("ruling_meta", "target", "topic_id")
        self.terms = index("glossary_terms", "id", "topic_id")
        self.briefs = index("discussion_briefs", "id", "topic_id")
        self.diagrams = index("discussion_diagrams", "diagram_id", "topic_id")

    @classmethod
    def of_store(cls, store):
        present = _present_tables(store)
        return cls({t: store.rows(t) for t in _OWNER_INDEX if t in present})

    def file_of(self, record) -> str:
        """The relative path of the file that holds `record` (with its
        `recordType`)."""
        table = record["recordType"]
        if table in (
            "discussion_docs",
            "doc_versions",
            "doc_version_amends",
            "review_batches",
        ):
            return _doc_file(record["doc_id"])
        if table == "annotations":
            if record.get("doc_id"):
                return _doc_file(record["doc_id"])
            return _topic_file(record.get("topic_id"))
        if table in ("annotation_replies", "reader_cursors", *WORKFLOW_TABLES):
            return self._annotation(record.get("annotation_id"))
        if table in ("user_confirmations", "review_flags"):
            return self._target(record.get("target"))
        if table == "counters":
            # `ann:doc:DOC-x` and `ann:topic:x` number annotations.
            prefix, _, scope = str(record.get("name")).partition(":")
            kind, _, ident = scope.partition(":")
            if prefix == "ann" and kind == "doc":
                return _doc_file(ident)
            if prefix == "ann" and kind == "topic":
                return _topic_file(ident)
            return PROJECT_FILE
        if table == "decision_cursors":
            return _topic_file(self.decisions.get(str(record.get("decision_id"))))
        if table == "glossary_cursors":
            return _topic_file(self.terms.get(str(record.get("term_id"))))
        if table == "annotation_events":
            return self._event(record["entity_type"], str(record["entity_id"]))
        # Topic-owned rows name their topic; project-wide ones (main decisions,
        # the roadmap, the review delegation) have no `topic_id`.
        return _topic_file(record.get("topic_id"))

    def _annotation(self, ident):
        doc_id, topic = self.annotations.get(str(ident), (None, None))
        return _doc_file(doc_id) if doc_id else _topic_file(topic)

    def _target(self, target):
        target = str(target)
        if target.startswith("ANN-"):
            return self._annotation(target)
        if target.startswith("dq:"):
            return _topic_file(self.decisions.get(target[3:]))
        return _topic_file(self.rulings.get(target))

    def _event(self, kind, ident):
        if kind in ("annotation", "cursor", "read"):
            return self._annotation(ident)
        if kind in ("doc", "version"):
            return _doc_file(ident)
        if kind == "reply":
            return self._annotation(self.replies.get(ident))
        if kind == "outcome":
            return self._annotation(self.outcomes.get(ident))
        if kind == "batch":
            doc_id = self.batches.get(ident)
            return _doc_file(doc_id) if doc_id else PROJECT_FILE
        if kind in ("topic", "round"):
            return _topic_file(None if ident == "None" else ident)
        if kind == "promotion":
            return _topic_file(ident.rpartition("#")[0])
        if kind in ("confirmation", "review-flag", "ruling"):
            return self._target(ident)
        lookup = {
            "brief": self.briefs,
            "diagram": self.diagrams,
            "glossary": self.terms,
            "decision-request": self.decisions,
            "decision-thread": self.decisions,
        }.get(kind, {})
        return _topic_file(lookup.get(ident))


def _doc_file(doc_id) -> str:
    return f"docs/{doc_id}.jsonl"


def _topic_file(topic_id) -> str:
    return PROJECT_FILE if topic_id is None else f"topics/{topic_id}.jsonl"


def _sort_key(table, row):
    return tuple(
        (row.get(c) is not None, 0 if row.get(c) is None else row.get(c))
        for c in SORT_KEYS[table]
    )


def export_files(store) -> dict[str, bytes]:
    """The published rows of `export_bytes`, one JSONL file per owner; each in
    `TABLES` order, then primary key."""
    owners = Owners.of_store(store)
    order = {table: n for n, table in enumerate(TABLES)}
    grouped: dict[str, list[dict]] = {}
    for record in _export_records(store):
        grouped.setdefault(owners.file_of(record), []).append(record)
    return {
        name: "".join(
            _json_line(r)
            for r in sorted(
                records,
                key=lambda r: (
                    order[r["recordType"]],
                    _sort_key(r["recordType"], r),
                ),
            )
        ).encode("utf-8")
        for name, records in sorted(grouped.items())
    }


_UNSAFE_CHARS = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_RESERVED_NAMES = frozenset(
    ("con", "prn", "aux", "nul")
    + tuple(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))
)


def unsafe_names(files) -> list[str]:
    """The export paths whose id cannot safely name a file on every system."""
    bad, seen = [], {}
    for name in sorted(files):
        if name == PROJECT_FILE:
            continue
        folder, _, rest = name.partition("/")
        ident = rest.removesuffix(".jsonl")
        folded = (folder, ident.casefold())
        if (
            ident in ("", ".")
            or ".." in ident
            or _UNSAFE_CHARS.search(ident)
            or ident.split(".")[0].rstrip().casefold() in _RESERVED_NAMES
            or len(rest.encode("utf-8")) > 240
        ):
            bad.append(name)
        elif folded in seen:
            bad += [seen[folded], name]
        seen.setdefault(folded, name)
    return bad


def export_sources(directory: Path) -> list[Path]:
    """The export files of a directory, in the order a restore reads them."""
    paths = [directory / PROJECT_FILE]
    for folder in ("topics", "docs"):
        paths += sorted((directory / folder).glob("*.jsonl"))
    return [p for p in paths if p.name[:1] != "." and os.path.lexists(p)]


def read_export(path: Path, read=Path.read_bytes) -> dict[str, list[dict]]:
    """The records of an export: a directory of per-owner files, or one JSONL
    file. `read` returns the bytes of one file."""
    path = Path(path)
    if not path.is_dir():
        return parse_export(read(path))
    sources = export_sources(path)
    if not sources:
        raise ResearchError(
            "EXPORT_INVALID",
            f"{path} holds no annotations export files",
            exit_code=2,
        )
    records = parse_export(b"\n".join(read(p) for p in sources))
    try:
        for table, rows in records.items():
            if table in SORT_KEYS:
                rows.sort(key=lambda r, table=table: _sort_key(table, r))
    except TypeError as error:
        raise ResearchError(
            "EXPORT_INVALID", f"invalid annotations export: {error}", exit_code=2
        ) from None
    return records


def check_complete(store, directory: Path) -> None:
    """Refuse to restore the project's own export while files expnote wrote are
    missing from it: a restore would drop their rows. After an interrupted write
    the files it was writing count, not the ones it was replacing or removing."""
    expected = store.meta_get(PENDING_META) or store.meta_get(EXPORT_META) or "{}"
    missing = [n for n in json.loads(expected) if not (directory / n).is_file()]
    if missing:
        raise ResearchError(
            "EXPORT_INCOMPLETE",
            f"{directory} is missing export files: {_capped(missing)}",
            exit_code=2,
            remediation="put the files back (your sync client or git), or write "
            "them again from the store: expnote discuss export-store --apply",
            details={"paths": sorted(missing)[:10]},
        )


def dropped_docs(store, records) -> list[str]:
    """The documents of the store that a replacing restore would not bring back."""
    restored = {r.get("doc_id") for r in records.get("discussion_docs", [])}
    return sorted(
        r["doc_id"]
        for r in store.rows("discussion_docs")
        if r["doc_id"] not in restored
    )


def legacy_export_path(target: Path) -> Path:
    """The single JSONL file that the export directory `target` replaces."""
    return target.with_name(f"{target.name}.jsonl")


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


@dataclass
class StoreExportPlan:
    """What a sync would do to the export directory `target`."""

    target: Path
    # The export files the store produces now, and their hashes.
    files: dict[str, bytes] = field(default_factory=dict)
    hashes: dict[str, str] = field(default_factory=dict)
    # Hashes of the files on disk that the sync replaces or keeps.
    found: dict[str, str] = field(default_factory=dict)
    write: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    # Files edited outside expnote; `--force` overwrites or removes them.
    diverged: list[str] = field(default_factory=list)
    # The single file of earlier versions, when this sync deletes it.
    legacy: tuple[Path, str] | None = None
    # Nothing to back up: no topic yet and no export on disk.
    skip: bool = False
    # Blocks the whole export.
    problem: ResearchError | None = None
    # The edited single file, kept: reported after the export is written.
    legacy_problem: ResearchError | None = None

    @property
    def change(self) -> bool:
        return bool(self.write or self.remove or self.legacy)

    @property
    def sha256(self) -> str:
        return _digest(self.hashes)


def _digest(hashes) -> str:
    return sha256_bytes(_hash_map(hashes).encode("utf-8"))


def _hash_map(hashes) -> str:
    return json.dumps(hashes, ensure_ascii=False, sort_keys=True)


def _capped(paths, limit=10) -> str:
    paths = sorted(paths)
    more = f" (+{len(paths) - limit} more)" if len(paths) > limit else ""
    return ", ".join(paths[:limit]) + more


def _diverged(message, **details) -> ResearchError:
    return ResearchError(
        "EXPORT_DIVERGED",
        message,
        exit_code=5,
        remediation="expnote discuss export-store --apply --force",
        details=details,
    )


def _read(ctx, path: Path) -> bytes:
    vault_rel(ctx, path)
    try:
        return path.read_bytes()
    except OSError as error:
        raise ResearchError(
            "VAULT_UNAVAILABLE", f"cannot read {path}: {error}", exit_code=6
        ) from None


def _files_on_disk(ctx, target: Path) -> dict[str, str]:
    """`{relative path: sha256}` of the directory; hidden files (temporary
    files, sync and desktop clutter) are not export files."""
    found = {}
    for path in sorted(target.rglob("*")):
        rel = path.relative_to(target)
        if any(part.startswith(".") for part in rel.parts) or not path.is_file():
            continue
        found[rel.as_posix()] = sha256_bytes(_read(ctx, path))
    return found


def plan_export(store, ctx, target, *, force=False) -> StoreExportPlan:
    """The files a sync writes and removes under `target`, and what stops it.

    Writes nothing. A file is expnote's own when it holds what the store
    produces now, what the last sync wrote, or what an interrupted sync was
    writing."""
    plan = StoreExportPlan(target)
    legacy = legacy_export_path(target)
    vault_rel(ctx, target)
    if (
        not store.rows("discussion_topics")
        and not target.exists()
        and not legacy.exists()
    ):
        plan.skip = True
        return plan
    plan.files = export_files(store)
    plan.hashes = {name: sha256_bytes(data) for name, data in plan.files.items()}
    bad = unsafe_names(plan.files)
    if bad:
        plan.problem = ResearchError(
            "EXPORT_UNSAFE_ID",
            f"these ids cannot name an export file, so nothing is written: "
            f"{_capped(bad)}",
            exit_code=5,
            details={"paths": sorted(bad)[:10]},
        )
        return plan
    if target.exists() and not target.is_dir():
        plan.problem = ResearchError(
            "EXPORT_DIVERGED",
            f"{target} is not a directory, so the export cannot be written there",
            exit_code=5,
            remediation="move that file aside, then run the command again",
        )
        return plan
    known = json.loads(store.meta_get(EXPORT_META) or "{}")
    pending = json.loads(store.meta_get(PENDING_META) or "{}")
    plan.found = _files_on_disk(ctx, target)
    for name in sorted(set(plan.hashes) | set(plan.found)):
        current = plan.found.get(name)
        wanted = plan.hashes.get(name)
        if current == wanted:
            continue
        if current is not None and current not in (known.get(name), pending.get(name)):
            plan.diverged.append(name)
        (plan.remove if wanted is None else plan.write).append(name)
    edited_legacy = False
    if legacy.is_file():
        current = sha256_bytes(_read(ctx, legacy))
        if (
            force
            or current == store.meta_get(LEGACY_META)
            or current == sha256_bytes(export_bytes(store))
        ):
            plan.legacy = (legacy, current)
        else:
            edited_legacy = True
    if plan.diverged and not force:
        paths = plan.diverged + ([str(legacy)] if edited_legacy else [])
        plan.problem = _diverged(
            f"{target} changed outside expnote: {_capped(paths)}",
            paths=sorted(paths)[:10],
        )
    elif edited_legacy:
        plan.legacy_problem = _diverged(
            f"{legacy} changed outside expnote; the export is one file per "
            f"document under {target}. Keep what you need from the old file, "
            "then --force removes it",
            paths=[str(legacy)],
            legacyOnly=True,
        )
    return plan


def _put(path: Path, data: bytes, expected: str | None) -> None:
    """Atomically create or replace one export file that still holds the
    planned bytes (`expected`, None: absent)."""
    if expected is None:
        _create_no_clobber(path, data)
        return
    current = sha256_bytes(path.read_bytes())
    if current != expected:
        raise cas_mismatch(path, expected, current)
    mode = path.stat().st_mode & 0o7777
    _replace_with_retry(_write_temp(path, data, mode), path)


def _delete(path: Path, expected: str) -> None:
    current = sha256_bytes(path.read_bytes())
    if current != expected:
        raise cas_mismatch(path, expected, current)
    try:
        path.unlink()
    except PermissionError:
        raise _busy(path) from None


def _write_export(ctx, plan, *, command) -> dict:
    """Carry out `plan` under the caller's write lock; one audit event."""
    target = plan.target
    # Copies first of everything expnote did not write itself, and of the
    # single file it replaces.
    journals = [
        str(_journal_copy(ctx, vault_rel(ctx, path), path.read_bytes()))
        for path in [target / name for name in plan.diverged]
        + ([plan.legacy[0]] if plan.legacy else [])
    ]
    record = {
        "command": command,
        "path": vault_rel(ctx, target),
        "op": "export",
        "address": "annotations-export",
        "beforeSha256": _digest(plan.found) if plan.found else None,
        "afterSha256": plan.sha256,
        "authorization": None,
        "noQuiet": True,
        "journal": None,
        "journals": journals,
        "written": [],
        "removed": [],
    }
    try:
        for name in plan.write:
            path = target / name
            rel = vault_rel(ctx, path)
            _put(path, plan.files[name], plan.found.get(name))
            record["written"].append(rel)
        for name in plan.remove:
            path = target / name
            rel = vault_rel(ctx, path)
            _delete(path, plan.found[name])
            record["removed"].append(rel)
        # Last, once every new file is in place.
        if plan.legacy:
            path, digest = plan.legacy
            _delete(path, digest)
            record["removed"].append(vault_rel(ctx, path))
    finally:
        if record["written"] or record["removed"]:
            _append_audit(ctx, record)
    return record


def sync_export(store, ctx, target, *, command, force=False):
    """Bring the export directory up to date; returns (plan, audit record).

    The planned hashes are committed as pending before any file is written, so
    a sync interrupted between files is finished by the next one."""
    with write_lock(ctx):
        record = None
        with store.transaction():
            plan = plan_export(store, ctx, target, force=force)
            if plan.problem:
                raise plan.problem
            if plan.change:
                store.meta_set(EXPORT_META, _hash_map(plan.found))
                store.meta_set(PENDING_META, _hash_map(plan.hashes))
        if not plan.skip:
            if plan.change:
                record = _write_export(ctx, plan, command=command)
            with store.transaction():
                store.meta_set(EXPORT_META, _hash_map(plan.hashes))
                dropped = [PENDING_META]
                if not legacy_export_path(target).exists():
                    dropped.append(LEGACY_META)
                for key in dropped:
                    store.conn.execute("DELETE FROM meta WHERE key=?", (key,))
    if plan.legacy_problem:
        raise plan.legacy_problem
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


def _apply_replaced_ids(store, records):
    """The rows of an export written before `project ids` replaced ids that `store`
    replaced since: brought up to the ids of now, so a restore neither brings an old
    id back nor raises the `doc` counter again. The store's aliases are kept.

    Two documents can have had one number; the exported row says which one it is by
    the time it was created."""
    from expnote.research.project_ids import Rename, rename_records

    if "doc_id_aliases" not in _present_tables(store):
        return records
    known = store.rows("doc_id_aliases")
    exported = records.get("doc_id_aliases", [])
    have = {(r["old_id"], r["new_id"]) for r in exported}
    pending: dict[str, list[str]] = {}
    for row in known:
        if (row["old_id"], row["new_id"]) not in have:
            pending.setdefault(row["old_id"], []).append(row["new_id"])
    if not pending:
        return records
    live = {r["doc_id"]: r for r in store.rows("discussion_docs")}
    rename = Rename({}, {})
    for row in records.get("discussion_docs", []):
        targets = [t for t in pending.get(row["doc_id"], ()) if t in live]
        same = [t for t in targets if live[t]["created_at"] == row.get("created_at")]
        new = next(iter(same or targets), None)
        if new is not None:
            page = row.get("topic_id") is None
            (rename.pages if page else rename.reports)[row["doc_id"]] = new
    records = rename_records(records, rename)
    records["counters"] = [
        r for r in records.get("counters", []) if r["name"] != "doc"
    ]
    # An exported alias can have become one of `known` by the renaming above.
    records["doc_id_aliases"] = list(
        {
            (r["old_id"], r["new_id"]): r
            for r in [*records.get("doc_id_aliases", []), *known]
        }.values()
    )
    return records


def restore_rows(store, records, *, replace=False, checked=False):
    records = _apply_replaced_ids(store, _upgrade_records(records))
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
        # Amendments are insert-only too; a replace empties them with the rest.
        amends_trigger = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='doc_version_amends_no_delete'"
        ).fetchone()
        if amends_trigger:
            store.conn.execute("DROP TRIGGER doc_version_amends_no_delete")
        present_tables = _present_tables(store)
        for table in reversed(TABLES):
            if table in present_tables:
                store.conn.execute(f"DELETE FROM {table}")
        store.conn.execute(trigger)
        if amends_trigger:
            store.conn.execute(amends_trigger[0])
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
        if table == "doc_version_amends":
            # Each amendment follows the one before it (the chain trigger).
            rows = sorted(
                rows, key=lambda r: (r["doc_id"], r["version_seq"], r["rev"])
            )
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
    if (
        table == "discussion_docs"
        and row.get("doc_kind") in RETIRED_DOC_KINDS
        and int(store.meta_get("schema_version") or 1) >= 31
    ):
        row = {**row, "doc_kind": METHODOLOGY_DOC}  # a backup from before v31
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

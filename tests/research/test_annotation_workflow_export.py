"""Workflow v2 (schema v18) columns in the backups.

`annotations.intent`, `annotation_reads` and `annotation_outcomes` must
survive the published-only JSONL backup (`annotation_export`) and the full
export bundle (`methodology_export`: archive plus per-topic annotations),
and a v17 backup -- no `intent` column values, no workflow rows, manifest
schemaVersion 17 -- must still restore into a v18 store, with orphans
refused before anything is written.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import test_methodology_export as export_tests
from test_methodology_export import applied, m, scalar, second_project

from expnote.research import annotation_export
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

rich = export_tests.rich

WORKFLOW_TABLES = ("annotation_reads", "annotation_outcomes")
AT = "2026-01-03T00:00:00"
BODY = b"# Invented\n"
BODY_SHA = hashlib.sha256(BODY).hexdigest()


def _set_intent(conn, annotation_id):
    conn.execute(
        "UPDATE annotations SET intent='question' WHERE id=?", (annotation_id,)
    )
    return "question"


def _insert_outcome(conn, seq, annotation_id):
    conn.execute(
        "INSERT INTO annotation_outcomes"
        "(seq, annotation_id, kind, note, target_json, actor, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (seq, annotation_id, "answered", "Invented outcome.", "{}", "agent", AT),
    )
    return "answered"


def _add_workflow(conn, annotation_id, *, seq):
    """A read mark and an outcome on one annotation; returns (kind,)."""
    conn.execute(
        "INSERT INTO annotation_reads(annotation_id, reply_seq) VALUES (?, 1)",
        (annotation_id,),
    )
    return _insert_outcome(conn, seq, annotation_id)


def seeded():
    """A memory store: one published and one draft annotation, each with a
    read mark and an outcome; only the published one carries an intent."""
    store = AnnotationStore.memory()
    conn = store.conn
    conn.execute(
        "INSERT INTO discussion_topics(topic_id, title, folder_rel, created_at,"
        " updated_at) VALUES ('toy-topic', 'Invented', 'toy', ?, ?)",
        (AT, AT),
    )
    conn.execute(
        "INSERT INTO discussion_docs(doc_id, topic_id, doc_kind, slug, title,"
        " file_key, seq, disk_sha256, current_version_seq, current_sha256,"
        " created_at, updated_at) VALUES ('DOC-1', 'toy-topic', 'document',"
        " 'toy', 'Invented', 'toy-1', 1, ?, 1, ?, ?, ?)",
        (BODY_SHA, BODY_SHA, AT, AT),
    )
    conn.execute(
        "INSERT INTO doc_versions(doc_id, version_seq, sha256, author_type,"
        " source, created_at) VALUES ('DOC-1', 1, ?, 'user', 'initial', ?)",
        (BODY_SHA, AT),
    )
    conn.execute(
        "INSERT INTO doc_texts(sha256, body, size, stored_at) VALUES (?, ?, ?, ?)",
        (BODY_SHA, BODY, len(BODY), AT),
    )
    # Both annotations start as drafts so ANN-1's intent can be set before
    # it is published (a published annotation's intent is immutable).
    for label, visibility, status in (
        ("ANN-1", "draft", "draft"),
        ("ANN-2", "draft", "draft"),
    ):
        store.insert(
            "annotations",
            {
                "id": label,
                "doc_id": "DOC-1",
                "version_seq": 1,
                "version_sha256": BODY_SHA,
                "topic_id": "toy-topic",
                "kind": "comment",
                "visibility": visibility,
                "status": status,
                "anchor_json": "{}",
                "body": "Invented annotation.",
                "author_type": "user",
                "author_id": "user",
                "created_at": AT,
                "updated_at": AT,
            },
        )
    intent = _set_intent(conn, "ANN-1")
    conn.execute(
        "UPDATE annotations SET visibility='published', status='open',"
        " published_at=? WHERE id='ANN-1'",
        (AT,),
    )
    _add_workflow(conn, "ANN-1", seq=1)
    _add_workflow(conn, "ANN-2", seq=2)
    return store, intent


def _lines(data: bytes) -> list[dict]:
    return [json.loads(line) for line in data.decode().splitlines() if line.strip()]


def _workflow_of(store, annotation_id):
    reads = store.conn.execute(
        "SELECT annotation_id, reply_seq FROM annotation_reads WHERE annotation_id=?",
        (annotation_id,),
    ).fetchall()
    outcomes = [
        dict(r)
        for r in store.conn.execute(
            "SELECT seq, annotation_id, kind, note, target_json, actor,"
            " created_at FROM annotation_outcomes WHERE annotation_id=?"
            " ORDER BY seq",
            (annotation_id,),
        )
    ]
    return [tuple(r) for r in reads], outcomes


def _intent_of(store, annotation_id):
    return store.conn.execute(
        "SELECT intent FROM annotations WHERE id=?", (annotation_id,)
    ).fetchone()[0]


def test_full_backup_round_trips_intent_reads_and_outcomes():
    store, intent = seeded()
    with store:
        data = annotation_export.export_bytes(store, include_drafts=True)
        lines = _lines(data)
        assert {line["recordType"] for line in lines} >= set(WORKFLOW_TABLES)
        anns = {
            line["id"]: line for line in lines if line["recordType"] == "annotations"
        }
        assert anns["ANN-1"]["intent"] == intent
        assert anns["ANN-2"]["intent"] is None
        with AnnotationStore.memory() as fresh:
            annotation_export.restore_rows(fresh, annotation_export.parse_export(data))
            assert _intent_of(fresh, "ANN-1") == intent
            assert _intent_of(fresh, "ANN-2") is None
            for ann in ("ANN-1", "ANN-2"):
                assert _workflow_of(fresh, ann) == _workflow_of(store, ann)
            assert annotation_export.export_bytes(fresh, include_drafts=True) == data


def test_published_backup_carries_workflow_rows_for_published_only():
    store, intent = seeded()
    with store:
        data = annotation_export.export_bytes(store)
        lines = _lines(data)
        ann_ids = {line["id"] for line in lines if line["recordType"] == "annotations"}
        assert ann_ids == {"ANN-1"}
        for table in WORKFLOW_TABLES:
            owners = {
                line["annotation_id"] for line in lines if line["recordType"] == table
            }
            assert owners == {"ANN-1"}
        with AnnotationStore.memory() as fresh:
            annotation_export.restore_rows(fresh, annotation_export.parse_export(data))
            assert _intent_of(fresh, "ANN-1") == intent
            assert _workflow_of(fresh, "ANN-1") == _workflow_of(store, "ANN-1")
            assert (
                fresh.conn.execute("SELECT count(*) FROM annotation_reads").fetchone()[
                    0
                ]
                == 1
            )
            assert (
                fresh.conn.execute(
                    "SELECT count(*) FROM annotation_outcomes"
                ).fetchone()[0]
                == 1
            )


def _v17_bytes(data: bytes) -> bytes:
    """A v17-shaped backup: workflow rows dropped, `intent` removed."""
    rows = []
    for line in _lines(data):
        if line["recordType"] in WORKFLOW_TABLES:
            continue
        line.pop("intent", None)
        rows.append(line)
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
    ).encode()


def test_v17_backup_restores_into_v18_with_null_intent():
    store, _intent = seeded()
    with store:
        data = _v17_bytes(annotation_export.export_bytes(store, include_drafts=True))
        with AnnotationStore.memory() as fresh:
            annotation_export.restore_rows(fresh, annotation_export.parse_export(data))
            assert _intent_of(fresh, "ANN-1") is None
            assert _intent_of(fresh, "ANN-2") is None
            for table in WORKFLOW_TABLES:
                assert (
                    fresh.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    == 0
                )
            assert fresh.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert fresh.conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_orphan_workflow_row_is_refused_before_any_write():
    store, _intent = seeded()
    with store:
        records = annotation_export.parse_export(
            annotation_export.export_bytes(store, include_drafts=True)
        )
    for table, row in (
        ("annotation_reads", {"annotation_id": "ANN-missing", "reply_seq": 1}),
        (
            "annotation_outcomes",
            {
                "seq": 99,
                "annotation_id": "ANN-missing",
                "kind": "answered",
                "note": "Invented orphan.",
                "target_json": "{}",
                "actor": "agent",
                "created_at": AT,
            },
        ),
    ):
        tampered = {**records, table: [*records.get(table, []), row]}
        with AnnotationStore.memory() as fresh:
            with pytest.raises(ResearchError) as refused:
                annotation_export.restore_rows(fresh, {**tampered})
            assert refused.value.code == "BUNDLE_INVALID"
            assert (
                fresh.conn.execute("SELECT count(*) FROM annotations").fetchone()[0]
                == 0
            )


def _third_project(tmp_path):
    """A second empty project, `third`, beside `second_project`'s."""
    from minivault import PROFILE_FIXTURE
    from readkit import invoke, register

    root = tmp_path / "vault"
    project = root / "10 Projects" / "Third"
    project.mkdir(parents=True)
    text = PROFILE_FIXTURE.read_text(encoding="utf-8").replace(
        'project_id: "mockid"', 'project_id: "third"'
    )
    (project / PROFILE_FIXTURE.name).write_text(text, encoding="utf-8")
    register(root, project)
    invoke("project", "use", "mockid", "--json")
    return "third"


def _make_v17_bundle(source: Path, dest: Path) -> Path:
    """A copy of a v18 bundle as a v17 writer would have left it: schema 17,
    no workflow rows, no `intent` values; manifest digests recomputed."""
    shutil.copytree(source, dest)
    manifest = json.loads((dest / "MANIFEST.json").read_text("utf-8"))
    manifest["schemaVersion"] = 17
    # Only the archive and the per-topic annotations carry workflow rows
    # or `intent`; records.jsonl never does, and is left byte-identical.
    targets = [dest / "archive" / "archive.jsonl"]
    targets += sorted(dest.glob("topics/*/annotations.jsonl"))
    for path in targets:
        rows = []
        for line in _lines(path.read_bytes()):
            if line.get("recordType") in WORKFLOW_TABLES:
                continue
            line.pop("intent", None)
            rows.append(line)
        data = "".join(annotation_export._json_line(row) for row in rows).encode(
            "utf-8"
        )
        path.write_bytes(data)
        rel = path.relative_to(dest).as_posix()
        manifest["files"][rel] = hashlib.sha256(data).hexdigest()
    (dest / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return dest


def test_bundle_round_trips_workflow_and_accepts_a_v17_bundle(rich, tmp_path):
    published = scalar(
        "SELECT id FROM annotations WHERE visibility='published' ORDER BY number"
        " LIMIT 1"
    )
    # A fresh draft under the published annotation's document: the bundle
    # carries drafts whole, and a draft's intent is settable even if a
    # published annotation's metadata were immutable.
    ann = "ANN-workflow-bundle-test"
    with AnnotationStore.open("mockid") as store, store.transaction():
        source = dict(
            store.conn.execute(
                "SELECT * FROM annotations WHERE id=?", (published,)
            ).fetchone()
        )
        store.insert(
            "annotations",
            {
                "id": ann,
                "doc_id": source["doc_id"],
                "version_seq": source["version_seq"],
                "version_sha256": source["version_sha256"],
                "topic_id": source["topic_id"],
                "kind": source["kind"],
                "visibility": "draft",
                "status": "draft",
                "anchor_json": source["anchor_json"],
                "body": "Invented workflow annotation.",
                "author_type": "user",
                "author_id": "user",
                "created_at": AT,
                "updated_at": AT,
            },
        )
        intent = _set_intent(store.conn, ann)
        _add_workflow(store.conn, ann, seq=1)
        _add_workflow(store.conn, published, seq=2)
    bundle = tmp_path / "bundle"
    applied("export-dir", "--set", str(bundle))
    applied("export")
    archive = _lines((bundle / "archive" / "archive.jsonl").read_bytes())
    assert {line["recordType"] for line in archive} >= set(WORKFLOW_TABLES)
    topic_files = list(bundle.glob("topics/*/annotations.jsonl"))
    assert topic_files and any(
        line["recordType"] in WORKFLOW_TABLES
        for path in topic_files
        for line in _lines(path.read_bytes())
    )
    # The full (current-schema) bundle restores into an empty project.
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open_for_preview(project) as restored:
        assert _intent_of(restored, ann) == intent
        assert _workflow_of(restored, ann)[0] == [(ann, 1)]
        assert _workflow_of(restored, ann)[1][0]["annotation_id"] == ann
        assert _workflow_of(restored, published)[0] == [(published, 1)]
    # The same bundle in its v17 shape restores too, intent NULL, no
    # workflow rows -- nothing dropped silently, integrity intact.
    v17 = _make_v17_bundle(bundle, tmp_path / "bundle-v17")
    other = _third_project(tmp_path)
    m("restore-export", str(v17), "--project", other, "--apply")
    with AnnotationStore.open_for_preview(other) as restored:
        assert _intent_of(restored, ann) is None
        for table in WORKFLOW_TABLES:
            assert (
                restored.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                == 0
            )
        assert restored.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restored.conn.execute("PRAGMA foreign_key_check").fetchall() == []

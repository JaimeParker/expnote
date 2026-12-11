"""CLI annotation addresses (Track T4): every ANN argument accepts
`DOC-0042/ANN-1` (legacy `ANN-0171` still resolves), a short `ANN-1`
with `--doc`, and `methodology doc show/versions/diff/record/annotate`
accept Overview refs (DOC id, note_uid).

All content is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from readkit import invoke
from test_document_records import TOPIC, World
from writekit import audit_records

from expnote.research.annotation_store import AnnotationStore, store_path

PLAN_TEXT = "# PLAN-900A：演示\n\n## 1. 问题\n\n人写正文。\n"


def run(*args, code=0, name="methodology"):
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def add_annotation(world, body="Placeholder remark."):
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        return store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body=body,
            anchor={
                "exact": "Widgets are placed on the bench",
                "sectionPath": ["1. Setup"],
                "targetKind": "text",
            },
        )


def seed_overview(world):
    """Register the vault plan as an Overview doc with one recorded version."""
    sha = hashlib.sha256(PLAN_TEXT.encode()).hexdigest()
    with world.store() as store, store.transaction():
        doc = store.ensure_doc(
            "plan",
            file_key="10 Projects/Demo/PLAN-900A--demo.md",
            title="PLAN-900A：演示",
            slug="PLAN-900A--demo",
            note_uid="PLAN-900A",
        )
        store.ensure_version(doc, sha256=sha, text=PLAN_TEXT)
        return store.get("discussion_docs", doc["doc_id"])


def doc_row(doc_id):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute(
            "SELECT * FROM discussion_docs WHERE doc_id=?", (doc_id,)
        ).fetchone())
    finally:
        conn.close()


def version_count(doc_id):
    conn = sqlite3.connect(store_path("mockid"))
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM doc_versions WHERE doc_id=?", (doc_id,)
        ).fetchone()[0]
    finally:
        conn.close()


def audit_commands():
    return [
        (line.get("payload") or {}).get("command", "")
        for line in audit_records("mockid")
    ]


# ---- address fields on doc show --annotations --------------------------------


def test_doc_show_annotations_gain_address_fields(world):
    ann = add_annotation(world)
    data = run("doc", "show", world.doc, "--annotations")["data"]
    (item,) = data["annotations"]
    assert item["id"] == ann["id"]
    assert item["address"] == f"{world.doc}/ANN-1"
    assert item["label"] == "ANN-1"
    assert item["scope"] == {"kind": "doc", "id": world.doc}
    assert item["localNo"] == 1
    assert item["legacyId"] == ann["id"]
    # The five keys are present with their values (the envelope sorts
    # JSON keys on the wire; the payload builds them in this order).
    assert {"address", "label", "scope", "localNo", "legacyId"} <= set(item)
    assert list(item) == sorted(item)  # deterministic on the wire


def test_show_doc_annotations_same_payload(world):
    ann = add_annotation(world)
    data = run("show", world.doc, "--annotations")["data"]
    assert data["annotations"][0]["address"] == f"{world.doc}/ANN-1"
    assert data["annotations"][0]["legacyId"] == ann["id"]


# ---- methodology show with an address ----------------------------------------


def test_show_accepts_address_legacy_and_short_with_doc(world):
    ann = add_annotation(world)
    by_address = run("show", f"{world.doc}/ANN-1")["data"]["record"]
    by_legacy = run("show", ann["id"])["data"]["record"]
    by_short = run("show", "ANN-1", "--doc", world.doc)["data"]["record"]
    assert by_address["id"] == by_legacy["id"] == by_short["id"] == ann["id"]
    assert by_address["kind"] == "annotation"


def test_show_short_address_without_doc_needs_scope(world):
    add_annotation(world)
    out = run("show", "ANN-1", code=3)
    assert out["error"]["code"] == "ADDRESS_NEEDS_SCOPE"
    assert f"{world.doc}/ANN-1" in out["error"]["details"]["candidates"]


def add_draft(world, body="Placeholder draft."):
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        batch = store.create_batch(
            world.doc, expected_version=doc["current_sha256"], author_id="user"
        )
        return store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body=body,
            anchor={
                "exact": "Widgets are placed on the bench",
                "sectionPath": ["1. Setup"],
                "targetKind": "text",
            },
            batch_id=batch["batch_id"],
        )


def test_show_draft_annotation_is_not_found_not_a_crash(world):
    # A draft has no `records` row (published annotations only): show
    # refuses it as not found, by address and by legacy id, as before v15.
    ann = add_draft(world)
    assert ann["visibility"] != "published"
    by_address = run("show", f"{world.doc}/ANN-1", code=3)
    by_legacy = run("show", ann["id"], code=3)
    assert by_address["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert by_legacy["error"]["code"] == "ADDRESS_NOT_FOUND"


# ---- ack with an address ------------------------------------------------------


def test_ack_accepts_address_and_short_with_doc(world):
    ann = add_annotation(world)
    out = run("ack", f"{world.doc}/ANN-1", "--apply", name="discuss")
    assert out["data"]["acked"] == [ann["id"]]
    out = run("ack", "ANN-1", "--doc", world.doc, code=4, name="discuss")
    assert out["data"]["dryRun"] is True


def test_ack_short_without_doc_needs_scope(world):
    add_annotation(world)
    out = run("ack", "ANN-1", code=3, name="discuss")
    assert out["error"]["code"] == "ADDRESS_NEEDS_SCOPE"


# ---- review confirm / flag with an address ------------------------------------


def relayed(world, quote="Placeholder words."):
    out = run(
        "relay", "--quote", quote, "--adds", "Placeholder adds.",
        "--topic", TOPIC, "--apply", name="discuss",
    )
    return out["data"]["annotation"]


def test_review_confirm_and_flag_accept_topic_address(world):
    ann = relayed(world)
    address = f"topic:{ann['topic_id']}/ANN-{ann['local_no']}"
    flagged = run(
        "review", "flag", address, "--adds", "Placeholder flag.",
        "--apply", name="discuss",
    )
    assert flagged["data"]["flagged"]["target"] == ann["id"]
    confirmed = run(
        "review", "confirm", address,
        "--authorized-by", "Yes, confirmed.", "--apply", name="discuss",
    )
    assert [c["target"] for c in confirmed["data"]["confirmed"]] == [ann["id"]]


def test_review_flag_short_needs_scope(world):
    relayed(world)
    out = run(
        "review", "flag", "ANN-1", "--adds", "Placeholder.", code=3, name="discuss"
    )
    assert out["error"]["code"] == "ADDRESS_NEEDS_SCOPE"


# ---- Overview docs: show / versions / diff by ref ------------------------------


def test_doc_commands_accept_note_uid_ref(world):
    add_annotation(world)
    doc = seed_overview(world)
    by_uid = run("doc", "versions", "PLAN-900A")["data"]
    by_id = run("doc", "versions", doc["doc_id"])["data"]
    assert by_uid == by_id
    assert [v["version_seq"] for v in by_uid["items"]] == [1]
    diff_uid = run("doc", "diff", "PLAN-900A", "--from", "1", "--to", "1")["data"]
    diff_id = run("doc", "diff", doc["doc_id"], "--from", "1", "--to", "1")["data"]
    assert diff_uid == diff_id


# ---- doc record -----------------------------------------------------------------


def test_doc_record_dry_run_then_apply_is_idempotent(world):
    doc = seed_overview(world)
    before = version_count(doc["doc_id"])
    dry = run("doc", "record", "PLAN-900A", code=4)
    assert dry["data"]["dryRun"] is True
    assert version_count(doc["doc_id"]) == before
    first = run("doc", "record", "PLAN-900A", "--apply")["data"]
    assert first["docId"] == doc["doc_id"]
    after_first = version_count(doc["doc_id"])
    second = run("doc", "record", "PLAN-900A", "--apply")["data"]
    assert second["created"] is False
    assert version_count(doc["doc_id"]) == after_first
    assert any("doc record" in command for command in audit_commands())


# ---- doc annotate ----------------------------------------------------------------


def annotate(world, doc, text="Placeholder overview remark.", code=0, **extra):
    body_file = world.file("ann-body.md", text)
    sha = doc_row(doc["doc_id"])["current_sha256"]
    return run(
        "doc", "annotate", "PLAN-900A",
        "--body-file", body_file,
        "--anchor-json", json.dumps({
            "exact": "人写正文",
            "sectionPath": ["1. 问题"],
            "targetKind": "text",
        }),
        "--expected-sha", sha,
        *(["--apply"] if code == 0 else []),
        *(x for pair in extra.items() for x in pair),
        code=code,
    )


def count_annotations(doc_id):
    conn = sqlite3.connect(store_path("mockid"))
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM annotations WHERE doc_id=?", (doc_id,)
        ).fetchone()[0]
    finally:
        conn.close()


def test_doc_annotate_dry_run_creates_nothing(world):
    doc = seed_overview(world)
    # Record the current body first, so the expected sha is the body's sha.
    run("doc", "record", "PLAN-900A", "--apply")
    out = annotate(world, doc, code=4)
    assert out["data"]["dryRun"] is True
    assert count_annotations(doc["doc_id"]) == 0


def test_doc_annotate_publishes_with_local_number_and_audit(world):
    doc = seed_overview(world)
    run("doc", "record", "PLAN-900A", "--apply")
    out = annotate(world, doc, **{"--as": "agent", "--model": "model-x"})["data"]
    ann = out["annotation"]
    assert ann["local_no"] == 1
    assert ann["visibility"] == "published" and ann["status"] == "open"
    assert ann["topic_id"] is None
    assert ann["address"] == f"{doc['doc_id']}/ANN-1"
    assert ann["author_type"] == "agent" and ann["author_model"] == "model-x"
    assert any("doc annotate" in command for command in audit_commands())
    # The agent read path shows it, with the address fields.
    shown = run("doc", "show", "PLAN-900A", "--annotations")["data"]
    (item,) = shown["annotations"]
    assert item["address"] == f"{doc['doc_id']}/ANN-1"
    assert item["localNo"] == 1 and item["legacyId"] == ann["id"]
    assert {"address", "label", "scope", "localNo", "legacyId"} <= set(item)


def test_doc_annotate_wrong_expected_sha_conflicts(world):
    doc = seed_overview(world)
    run("doc", "record", "PLAN-900A", "--apply")
    body_file = world.file("ann-body.md", "Placeholder.")
    out = run(
        "doc", "annotate", "PLAN-900A",
        "--body-file", body_file,
        "--anchor-json", json.dumps({"exact": "人写正文"}),
        "--expected-sha", "0" * 64,
        "--apply", code=5,
    )
    assert out["error"]["code"] == "CONFLICT"
    assert count_annotations(doc["doc_id"]) == 0


# ---- topic projections untouched by Overview writes (F6) ----------


def test_doc_annotate_leaves_topic_projections_byte_unchanged(world):
    from expnote.research import discussions
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    doc = seed_overview(world)
    run("doc", "record", "PLAN-900A", "--apply")
    context = open_project("mockid")
    # Materialise the topic projections once, through the normal path.
    with AnnotationStore.open("mockid") as store:
        discussions.sync_feedback_export(context, store)
        discussions.sync_records_export(context, store)
    discuss_root = document_dir(context.resolved, context.profile, "discuss")
    expnote_dir = discuss_root / "_expnote"
    feedback = expnote_dir / "FEEDBACK.md"
    assert feedback.is_file()

    def snapshot():
        if not expnote_dir.is_dir():
            return {}
        return {
            p.relative_to(expnote_dir).as_posix(): p.read_bytes()
            for p in sorted(expnote_dir.rglob("*"))
            if p.is_file()
        }

    before = snapshot()
    annotate(world, doc)
    assert snapshot() == before
    assert count_annotations(doc["doc_id"]) == 1
    # Stronger proof the projections did not run: a deleted FEEDBACK.md
    # is not recreated by an Overview-only write.
    feedback.unlink()
    annotate(world, doc, text="Second placeholder remark.")
    assert not feedback.exists()
    assert {
        k: v for k, v in snapshot().items() if k != "FEEDBACK.md"
    } == {k: v for k, v in before.items() if k != "FEEDBACK.md"}
    assert count_annotations(doc["doc_id"]) == 2


# ---- show_record: Overview cards link to the right page (F4) --------


def test_show_overview_document_record_carries_plan_page_target(world):
    doc = seed_overview(world)
    data = run("show", doc["doc_id"], "--record")["data"]
    assert data["record"]["kind"] == "document"
    target = data["pageTarget"]
    assert target["docKind"] == "plan"
    assert target["docId"] == doc["doc_id"]
    assert target["path"] == "plan/PLAN-900A"
    assert "/plan/PLAN-900A" in target["href"]


def test_show_overview_annotation_record_carries_address_and_page_target(world):
    doc = seed_overview(world)
    run("doc", "record", "PLAN-900A", "--apply")
    ann = annotate(world, doc)["data"]["annotation"]
    data = run("show", f"{doc['doc_id']}/ANN-1")["data"]
    record = data["record"]
    assert record["kind"] == "annotation"
    assert record["address"] == f"{doc['doc_id']}/ANN-1"
    assert record["scope"] == {"kind": "doc", "id": doc["doc_id"]}
    assert record["localNo"] == 1
    assert record["legacyId"] == ann["id"]
    target = data["pageTarget"]
    assert target["docKind"] == "plan"
    assert target["ann"] == f"{doc['doc_id']}/ANN-1"
    assert target["path"] == "plan/PLAN-900A"

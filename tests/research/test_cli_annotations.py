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
from test_document_records import TOPIC, P, World
from writekit import audit_records

from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.errors import ResearchError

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


def test_doc_show_and_inbox_carry_the_category(world):
    """`category` is on every annotation payload; a row without one reads `read`."""
    add_annotation(world)
    (item,) = run("doc", "show", world.doc, "--annotations")["data"]["annotations"]
    assert item["category"] == "read"
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body="Revise this placeholder.",
            anchor={"exact": "Widgets are placed on the bench"},
            category="revise",
        )
        # An unknown category is refused before anything is written.
        with pytest.raises(ResearchError) as refused:
            store.add_annotation(
                world.doc,
                expected_version=doc["current_sha256"],
                body="An unknown category.",
                anchor={},
                category="shout",
            )
        assert refused.value.code == "ANNOTATION_CATEGORY_UNKNOWN"
    shown = run("doc", "show", world.doc, "--annotations")["data"]
    assert [a["category"] for a in shown["annotations"]] == ["read", "revise"]
    assert run("show", f"{world.doc}/ANN-2")["data"]["record"]["category"] == (
        "revise"
    )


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


# ---- "ask now": an annotation the user publishes at once ---------------------


def ask(world, *, body="Why does the zeta rule hold here?", anchor=None, sha=None,
        doc=None):  # fmt: skip
    from test_document_records import P

    doc_id = doc or world.doc
    page = world.client.get(f"{P}/docs/{doc_id}").json()["data"]
    return world.client.post(
        f"{P}/docs/{doc_id}/asks",
        headers={"X-Expnote-Token": world.client.app.state.research.write_token},
        json={
            "expectedSha256": sha or page["sha256"],
            "anchor": anchor
            or {
                "exact": "zeta rule",
                "sectionPath": ["Widget calibration", "1. Setup"],
                "targetKind": "text",
            },
            "body": body,
        },
    )


ZETA_ANCHOR = {
    "exact": "zeta rule",
    "sectionPath": ["Widget calibration", "1. Setup"],
    "targetKind": "text",
}


def test_ask_publishes_the_question_at_once(world):
    """The user's question is a published annotation with `ask: true`, no
    batch and no draft: the agent sees it in the next inbox, with its lines."""
    response = ask(world)
    assert response.status_code == 200, response.text
    payload = response.json()["data"]["annotation"]
    assert payload["ask"] is True
    assert payload["visibility"] == "published"
    assert payload["status"] == "open"
    assert payload["batch_id"] is None
    assert payload["author_type"] == "user"
    assert payload["address"] == f"{world.doc}/ANN-1"
    # The anchor is resolved to the version's lines, as a publish does.
    assert payload["anchor"]["source"]["lineStart"] == 10
    assert payload["anchor"]["source"]["lineEnd"] == 10
    with world.store() as store:
        (row,) = store.rows("annotations")
        assert (row["ask"], row["visibility"], row["batch_id"]) == (
            1,
            "published",
            None,
        )
        assert store.rows("review_batches") == []
        assert store.rows("annotation_events")[-1]["actor"] == "gui"
    # The agent's inbox lists it, with the address and the command that answers.
    inbox = run("inbox")["data"]
    (item,) = inbox["asks"]
    assert item["addr"] == f"{world.doc}/ANN-1"
    assert item["doc"] == world.doc
    assert item["version"] == 1
    assert item["section"] == "1. Setup"
    assert item["lines"] == [10, 10]
    assert item["quote"] == "zeta rule"
    assert item["body"] == "Why does the zeta rule hold here?"
    assert item["replies"] == []
    # `doc show --annotations` lists asks apart, never among the annotations.
    shown = run("doc", "show", world.doc, "--annotations")["data"]
    assert shown["annotations"] == []
    assert shown["carriedOpen"] == []
    (in_doc,) = shown["asks"]
    # The document payload adds the stored row (id, status, anchor); the slim
    # fields the inbox gives are the same.
    assert {k: in_doc[k] for k in item} == item
    assert shown["pendingDrafts"] == []


def test_a_batch_published_later_never_holds_the_ask(world):
    """A batch published on the same document keeps its own annotations: the
    ask is not in its list, nor among the document's annotations."""
    ask(world)
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        batch = store.create_batch(
            world.doc, expected_version=doc["current_sha256"], author_id="user"
        )
        store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body="Revise this placeholder.",
            anchor=dict(ZETA_ANCHOR),
            batch_id=batch["batch_id"],
        )
        store.publish_batch(
            batch["batch_id"],
            expected_version=store.get("review_batches", batch["batch_id"])["version"],
        )
    shown = run("doc", "show", world.doc, "--annotations")["data"]
    (batch_view,) = shown["batches"]
    assert len(batch_view["annotations"]) == 1
    assert shown["annotations"][0]["id"] == batch_view["annotations"][0]
    assert [a["ask"] for a in shown["annotations"]] == [False]
    assert [a["addr"] for a in shown["asks"]] == [f"{world.doc}/ANN-1"]


def test_ask_refusals_write_nothing(world):
    from test_document_records import P

    with world.store() as store:
        sha = store.get("discussion_docs", world.doc)["current_sha256"]
    url = f"{P}/docs/{world.doc}/asks"
    headers = {"X-Expnote-Token": world.client.app.state.research.write_token}
    cases = [
        ({"anchor": ZETA_ANCHOR, "body": "Why?"}, 422, "USAGE_BAD_VALUE",
         "expectedSha256 is required"),
        ({"expectedSha256": sha, "body": "Why?"}, 422, "USAGE_BAD_VALUE",
         "anchor and nonempty body"),
        ({"expectedSha256": sha, "anchor": ZETA_ANCHOR, "body": "  "}, 422,
         "USAGE_BAD_VALUE", "nonempty"),
        ({"expectedSha256": "0" * 64, "anchor": ZETA_ANCHOR, "body": "Why?"},
         409, "CONFLICT", None),
    ]
    for body, status, code, message in cases:
        refused = world.client.post(url, headers=headers, json=body)
        assert refused.status_code == status, (body, refused.text)
        error = refused.json()["error"]
        assert error["code"] == code, body
        if message:
            assert message in error["message"], body
    with world.store() as store:
        assert store.rows("annotations") == []


def test_ask_on_an_older_version_is_allowed(world):
    """An ask is as legible on a published, no-longer-current version as a
    draft there: the annotate capability does not depend on being current."""
    from test_document_records import V1

    world.revise(world.doc, V1 + "\n## 5. Appendix\n\nExtra.\n")
    with world.store() as store:
        (v1,) = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM doc_versions WHERE version_seq=1"
            )
        ]
    response = ask(world, sha=v1["sha256"])
    assert response.status_code == 200, response.text
    payload = response.json()["data"]["annotation"]
    assert payload["version_seq"] == 1
    assert payload["version_sha256"] == v1["sha256"]
    shown = run("doc", "show", world.doc, "--annotations", "--version", "1")["data"]
    assert [a["addr"] for a in shown["asks"]] == [f"{world.doc}/ANN-1"]


def test_an_ask_names_its_version_when_the_text_repeats(world):
    """The same text stored as more than one version (v1 A, v2 B, v3 A) makes
    `expectedSha256` ambiguous; `versionSeq` names the one the reader asked on,
    and a number that is not a stored version of that text is a CONFLICT."""
    from test_document_records import V1, V2, P

    world.revise(world.doc, V2)
    world.revise(world.doc, V1)
    with world.store() as store:
        versions = {
            r["version_seq"]: dict(r)
            for r in store.conn.execute(
                "SELECT * FROM doc_versions WHERE doc_id=?", (world.doc,)
            )
        }
    assert versions[1]["sha256"] == versions[3]["sha256"]
    headers = {"X-Expnote-Token": world.client.app.state.research.write_token}
    url = f"{P}/docs/{world.doc}/asks"
    response = world.client.post(
        url,
        headers=headers,
        json={
            "expectedSha256": versions[1]["sha256"],
            "versionSeq": 1,
            "anchor": ZETA_ANCHOR,
            "body": "Which one is this?",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]["annotation"]
    assert payload["version_seq"] == 1
    assert payload["version_sha256"] == versions[1]["sha256"]
    with world.store() as store:
        (row,) = store.rows("annotations")
        assert (row["version_seq"], row["ask"]) == (1, 1)
    # The version number must name this text's own stored version.
    for version_seq, status, code in (
        (2, 409, "CONFLICT"),
        (99, 409, "CONFLICT"),
        ("1", 422, "USAGE_BAD_VALUE"),
        (True, 422, "USAGE_BAD_VALUE"),
    ):
        refused = world.client.post(
            url,
            headers=headers,
            json={
                "expectedSha256": versions[1]["sha256"],
                "versionSeq": version_seq,
                "anchor": ZETA_ANCHOR,
                "body": "Which one is this?",
            },
        )
        assert refused.status_code == status, (version_seq, refused.text)
        assert refused.json()["error"]["code"] == code, version_seq


def test_replying_to_an_ask_answers_it_and_leaves_the_asks(world):
    """`methodology reply` answers an ask by default: it leaves the agent's
    list (still open for the user), and the user's own reply puts it back."""
    from test_document_records import P

    payload = ask(world).json()["data"]["annotation"]
    body = world.file("reply.md", "**Because the bench is level.**\n")
    answered = run(
        "reply", payload["address"], "--body-file", body,
        "--agent", "model-x", "--apply",
    )["data"]  # fmt: skip
    assert answered["annotation"]["status"] == "answered"
    assert answered["annotation"]["status_by"] == "agent"
    assert answered["closedBatchIds"] == []
    assert run("inbox")["data"]["asks"] == []
    # The user replies from the page: the ask waits for the agent again.
    ann = answered["annotation"]
    replied = world.client.post(
        f"{P}/annotations/{payload['id']}/reply",
        headers={"X-Expnote-Token": world.client.app.state.research.write_token},
        json={"expectedVersion": ann["version"], "body": "Not the whole story."},
    )
    assert replied.status_code == 200, replied.text
    (item,) = run("inbox")["data"]["asks"]
    assert [r["by"] for r in item["replies"]] == ["agent", "user"]
    assert item["replies"][1]["body"] == "Not the whole story."
    # Settling it from the page closes it for good.
    current = replied.json()["data"]["annotation"]
    settled = world.client.post(
        f"{P}/annotations/{payload['id']}/status",
        headers={"X-Expnote-Token": world.client.app.state.research.write_token},
        json={"expectedVersion": current["version"], "status": "settled"},
    )
    assert settled.status_code == 200, settled.text
    assert run("inbox")["data"]["asks"] == []


def test_an_ask_is_one_todo_and_an_archived_ask_is_none(world):
    """A fresh ask is one item (`methodology-ask`), never also generic
    discussion feedback; once the project is adopted and the ask archived,
    neither list names it again (`methodology reply` refuses the archive)."""
    from expnote.research import todos
    from expnote.research.view import open_view

    payload = ask(world).json()["data"]["annotation"]

    def listed_and_steps():
        with open_view("mockid", refresh=False) as view:
            listed, _ = todos.all_todos(view, source="derived")
            steps, _ = todos.next_steps(view)
        return listed, steps["steps"]

    listed, steps = listed_and_steps()
    assert [i["kind"] for i in listed if i["ref"] == payload["address"]] == [
        "methodology-ask"
    ]
    assert [i for i in listed if i["kind"] == "discussion"] == []
    assert [
        s["kind"]
        for s in steps
        if s["kind"] in ("methodology-ask", "discussion")
    ] == ["methodology-ask"]
    # Adoption archives the project's annotations, the ask included.
    with world.store() as store, store.transaction():
        store.conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
            "VALUES('[]', '/tmp/placeholder-backup', '{}', '2026-01-01')"
        )
        store.conn.execute(
            "INSERT OR IGNORE INTO records(rec_id, kind, title, created_at, "
            "created_by) VALUES(?, 'annotation', '', '2026-01-01', 'user')",
            (payload["id"],),
        )
        store.conn.execute(
            "INSERT INTO archive_marks(rec_id, source_table, source_key, "
            "adoption_id, marked_at) VALUES(?, 'annotations', ?, 1, '2026-01-01')",
            (payload["id"], payload["id"]),
        )
    listed, steps = listed_and_steps()
    assert [i for i in listed if i["kind"] == "methodology-ask"] == []
    assert [i for i in listed if i["kind"] == "discussion"] == []
    assert [s for s in steps if s["ref"] in (payload["address"], payload["id"])] == []


def test_the_todo_names_the_reply_command(world):
    from expnote.research import todos
    from expnote.research.view import open_view

    payload = ask(world).json()["data"]["annotation"]
    with open_view("mockid", refresh=False) as view:
        listed, _ = todos.all_todos(view, source="derived")
        steps, _ = todos.next_steps(view)
    # `expnote todo list` shows it too, and `expnote next` adds the command.
    (item,) = [i for i in listed if i["kind"] == "methodology-ask"]
    assert item["owner"] == "agent" and item["ref"] == payload["address"]
    (step,) = [s for s in steps["steps"] if s["kind"] == "methodology-ask"]
    assert step["ref"] == payload["address"]
    assert f"methodology reply {payload['address']} --body-file" in step["action"]
    assert f"methodology reply {payload['address']} --body-file" in step["command"]
    # Both name the project, so they act on this store's project.
    assert "--project mockid" in step["action"]
    assert "--project mockid" in step["command"]


# ---- anchors the page sends --------------------------------------------------


def token(world):
    return {"X-Expnote-Token": world.client.app.state.research.write_token}


def draft(world, body="A placeholder comment.", anchor=None):
    page = world.client.get(f"{P}/docs/{world.doc}").json()["data"]
    return world.client.post(
        f"{P}/docs/{world.doc}/annotations",
        headers=token(world),
        json={
            "expectedSha256": page["sha256"],
            "body": body,
            "anchor": anchor or dict(ZETA_ANCHOR),
        },
    )


BAD_PATHS = [{"Part": 0}, "Part", [1, 2], [], 3]


@pytest.mark.parametrize("path", [{"Part": 0}, "Part", [1, 2], 3])
def test_an_ask_refuses_a_section_path_that_is_not_a_list_of_headings(world, path):
    """`anchor.sectionPath` is a list of headings (absent or null for none):
    anything else is 422 USAGE_BAD_VALUE and nothing is stored, instead of an
    ask the readers crash on."""
    response = ask(world, anchor={"exact": "zeta rule", "sectionPath": path})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "USAGE_BAD_VALUE"
    with world.store() as store:
        assert store.rows("annotations") == []


@pytest.mark.parametrize("path", [{"Part": 0}, "Part", [1, 2], 3])
def test_a_draft_refuses_a_section_path_that_is_not_a_list_of_headings(world, path):
    response = draft(world, anchor={"exact": "zeta rule", "sectionPath": path})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "USAGE_BAD_VALUE"
    with world.store() as store:
        assert store.rows("annotations") == []


def test_a_draft_patch_refuses_a_section_path_that_is_not_a_list(world):
    made = draft(world).json()["data"]["annotation"]
    response = world.client.patch(
        f"{P}/annotations/{made['id']}",
        headers=token(world),
        json={
            "expectedVersion": 1,
            "anchor": {"exact": "zeta rule", "sectionPath": {"Part": 0}},
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "USAGE_BAD_VALUE"
    with world.store() as store:
        (row,) = store.rows("annotations")
    assert json.loads(row["anchor_json"])["sectionPath"] == ["Widget calibration",
                                                             "1. Setup"]  # fmt: skip


def test_an_ask_accepts_a_null_section_path_as_no_section(world):
    """`sectionPath: null` reads as absent: the ask publishes, the anchor is
    stored without the key, and the readers show no section (never a 500)."""
    response = ask(world, anchor={"exact": "zeta rule", "sectionPath": None})
    assert response.status_code == 200, response.text
    with world.store() as store:
        (row,) = store.rows("annotations")
    stored = json.loads(row["anchor_json"])
    assert "sectionPath" not in stored
    assert stored["exact"] == "zeta rule"
    assert stored["source"]["lineStart"] == 10
    (item,) = run("inbox")["data"]["asks"]
    assert item["section"] is None
    assert item["lines"] == [10, 10]
    shown = run("doc", "show", world.doc, "--annotations")["data"]
    assert shown["asks"][0]["section"] is None


def test_rows_stored_with_a_non_list_section_path_do_not_break_the_readers(world):
    """A row written before the check (or by an older build) may hold any
    `sectionPath`: the slim renderers give `section: null` and never crash."""
    payload = ask(world).json()["data"]["annotation"]
    bad = json.dumps(
        {"exact": "zeta rule", "sectionPath": {"Part": 0}}, ensure_ascii=False
    )
    with world.store() as store, store.transaction():
        # The row stands for one an older build wrote: let the test write it.
        store.conn.execute("DROP TRIGGER annotations_published_immutable")
        store.conn.execute(
            "UPDATE annotations SET anchor_json=? WHERE id=?", (bad, payload["id"])
        )
    (item,) = run("inbox")["data"]["asks"]
    assert item["section"] is None
    assert item["quote"] == "zeta rule"
    shown = run("doc", "show", world.doc, "--annotations")["data"]
    assert shown["asks"][0]["section"] is None
    # The same value in a published batch's annotation: the slim inbox entry
    # still lists the annotation, with no section.
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        batch = store.create_batch(
            world.doc, expected_version=doc["current_sha256"], author_id="user"
        )
        store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body="A placeholder comment.",
            anchor={"exact": "zeta rule"},
            batch_id=batch["batch_id"],
        )
        current = store.get("review_batches", batch["batch_id"])
        store.publish_batch(batch["batch_id"], expected_version=current["version"])
        store.conn.execute(
            "UPDATE annotations SET anchor_json=? WHERE batch_id=?",
            (bad, batch["batch_id"]),
        )
    (waiting,) = run("inbox")["data"]["uninstructed"]
    (annotation,) = waiting["annotations"]
    assert annotation["section"] is None
    assert annotation["body"] == "A placeholder comment."


def test_doc_show_annotations_text_lists_the_asks(world):
    """`doc show DOC --annotations` without --json prints the asks the JSON
    lists, as their own section: address, status, lines, quote, body and the
    reply count."""
    payload = ask(world).json()["data"]["annotation"]
    out = invoke("methodology", "doc", "show", world.doc, "--annotations")
    assert out.exit_code == 0, out.output
    assert "asks: 1" in out.stdout
    assert f"- {payload['address']} [open] lines 10-10 in 1. Setup" in out.stdout
    assert "Why does the zeta rule hold here?" in out.stdout
    assert "quote: zeta rule" in out.stdout
    assert "replies: 0" in out.stdout

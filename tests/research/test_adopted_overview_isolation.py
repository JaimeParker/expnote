"""R7: Overview document annotations never enter methodology rounds.

An adopted project still annotates, records versions of, and edits its plan /
evidence / result / analysis documents (they are not rounds). Those
annotations stay out of every methodology flow: batch, deliver, ruling,
decision, settle and export. They surface only in `inbox`'s
`documentAnnotations`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from test_adopt import AGENT, MAP_TOPIC, WORDS, adopted, scalar, world
from test_discussion_v3 import web
from test_discussions import command

from expnote.research import annotation_activity, discussions
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.decision_store import store_path as decisions_path
from expnote.research.errors import ResearchError
from expnote.research.methodology_cli import inbox_data
from expnote.research.registry import open_project

PLAN = "PLAN-900A"
BASE = f"/api/research/projects/mockid/documents/plan/{PLAN}"
# What an Overview annotation legitimately writes; every other table of the
# store belongs to a methodology flow and must not move.
OVERVIEW_TABLES = {
    "discussion_docs",
    "doc_versions",
    "doc_texts",
    "annotations",
    "annotation_replies",
    "annotation_events",
    "annotation_reads",
    "meta",
    "sqlite_sequence",
    # the id allocators and the address registry a new document or annotation
    # takes its number from
    "counters",
    "records",
}


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _methodology_snapshot():
    with closing(sqlite3.connect(store_path("mockid"))) as conn:
        tables = [
            name
            for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            if name not in OVERVIEW_TABLES
        ]
        return {
            name: conn.execute(f"SELECT * FROM {name} ORDER BY 1, 2").fetchall()
            for name in tables
        }


@pytest.fixture
def adopted_world(tmp_path):
    adopted(tmp_path)
    client, headers = web()
    block = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    return client, headers, block


def _annotate(client, headers, block, body="note on the plan"):
    return client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={
            "body": body,
            "anchor": {"exact": "问题"},
            "expectedSha256": block["sha256"],
        },
    )


def test_an_adopted_project_still_annotates_and_records_versions(adopted_world):
    client, headers, block = adopted_world
    assert block["capabilities"]["annotate"] is True
    made = _annotate(client, headers, block)
    assert made.status_code == 200, made.text
    recorded = client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": block["sha256"]}
    )
    assert recorded.status_code == 200, recorded.text


def test_overview_annotations_leave_every_methodology_table_alone(adopted_world):
    client, headers, block = adopted_world
    before = _methodology_snapshot()
    decisions_before = _digest(decisions_path("mockid"))
    assert _annotate(client, headers, block).status_code == 200
    client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": block["sha256"]}
    )
    assert _methodology_snapshot() == before
    assert _digest(decisions_path("mockid")) == decisions_before


def test_an_overview_annotation_carries_no_round_batch_or_topic(adopted_world):
    client, headers, block = adopted_world
    ident = _annotate(client, headers, block).json()["data"]["annotation"]["id"]
    with AnnotationStore.open_for_preview("mockid") as store:
        row = store.get("annotations", ident)
    assert row["topic_id"] is None
    assert row["batch_id"] is None
    assert row["round_no"] is None
    assert row["visibility"] == "published"
    assert row["decision_scope"] is None and row["decision_number"] is None
    assert (
        scalar("SELECT COUNT(*) FROM review_batches WHERE doc_id=?", row["doc_id"]) == 0
    )


def test_it_surfaces_only_in_document_annotations_of_the_inbox(adopted_world):
    client, headers, block = adopted_world
    quiet = command("inbox")["data"]
    assert quiet["documentAnnotations"] == []
    assert (
        _annotate(client, headers, block, body="look at section one").status_code == 200
    )
    loud = command("inbox")["data"]
    assert [i["body"] for i in loud["documentAnnotations"]] == ["look at section one"]
    for key in ("batches", "uninstructed", "asks", "answers"):
        assert loud.get(key) == quiet.get(key), key
    assert loud["documentAnnotations"][0]["docKind"] == "plan"
    # the methodology-side activity counts do not include it either
    with AnnotationStore.open_for_preview("mockid") as store:
        methodology = annotation_activity.activity(store)
        documents = annotation_activity.activity(store, documents=True)
    assert documents != methodology or documents == {}
    assert json.dumps(methodology).count("look at section one") == 0


def test_no_methodology_flow_can_take_an_overview_annotation(adopted_world):
    client, headers, block = adopted_world
    made = _annotate(client, headers, block).json()["data"]["annotation"]
    doc_id = made["doc_id"]
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store:
        # batch: no review batch can be opened on an Overview document
        with pytest.raises(ResearchError):
            with store.transaction():
                store.create_batch(
                    doc_id,
                    expected_version=block["sha256"],
                    author_id="user",
                )
        # round projections never list the document or its annotation
        details = discussions.round_details(store, context, MAP_TOPIC)
        assert all(d["doc_id"] != doc_id for d in details["docs"])
        assert json.dumps(details, default=str).count(made["id"]) == 0
    # ruling / decision / settle: the decision surface has no Overview target
    caps = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]["capabilities"]
    # the dead batches/decide keys are gone; neither may come back as true
    assert not caps.get("batches") and not caps.get("decide")
    for action in ("decide", "settle", "ruling"):
        refused = client.post(
            f"{BASE}/annotations/{made['id']}/{action}", headers=headers, json={}
        )
        assert refused.status_code in (404, 405), (action, refused.status_code)


def test_deliver_and_export_ignore_overview_annotations(adopted_world, tmp_path):
    client, headers, block = adopted_world
    methodology_before = _methodology_snapshot()
    exported_before = command("inbox")["data"]
    assert _annotate(client, headers, block).status_code == 200
    again = command("inbox")["data"]
    # what an agent is told to deliver or what methodology exports reads is the
    # same as before: the new annotation only adds a documentAnnotations entry
    assert {k: v for k, v in again.items() if k != "documentAnnotations"} == {
        k: v for k, v in exported_before.items() if k != "documentAnnotations"
    }
    assert _methodology_snapshot() == methodology_before
    with AnnotationStore.open_for_preview("mockid") as store:
        assert inbox_data(store, project="mockid")["documentAnnotations"]


# ---- the real methodology flows refuse an Overview annotation ----------


def _overview_annotation(client, headers, block, body="note on the plan"):
    made = _annotate(client, headers, block, body=body)
    assert made.status_code == 200, made.text
    return made.json()["data"]["annotation"]


def _refused(error):
    assert error.value.code == "OVERVIEW_ANNOTATION_ISOLATED", error.value


def test_a_decision_cannot_be_raised_from_an_overview_annotation(adopted_world):
    from expnote.research import methodology_store as ms

    client, headers, block = adopted_world
    ident = _overview_annotation(client, headers, block)["id"]
    with AnnotationStore.open("mockid") as store:
        before = store.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        with pytest.raises(ResearchError) as error:
            ms.new_decision(
                store,
                title="Placeholder decision",
                question="Which invented option?",
                options=[("a", "First option."), ("b", "Second option.")],
                by=f"agent:{AGENT}",
                raised_in=[ident],
            )
        _refused(error)
        assert (
            store.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == before
        )
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM links WHERE src=? OR dst=?", (ident, ident)
            ).fetchone()[0]
            == 0
        )


def test_a_ruling_and_a_link_cannot_name_an_overview_annotation(adopted_world):
    from expnote.research import methodology_store as ms

    client, headers, block = adopted_world
    ident = _overview_annotation(client, headers, block)["id"]
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(ResearchError) as error:
            ms.propose_ruling(
                store,
                set_key="subject",
                title="Placeholder ruling",
                body="An invented ruling.",
                proposed_in=ident,
                by=f"agent:{AGENT}",
            )
        _refused(error)
        decision = ms.new_decision(
            store,
            title="Placeholder decision",
            question="Which invented option?",
            options=[("a", "First option."), ("b", "Second option.")],
            by=f"agent:{AGENT}",
        )
        for src, dst in ((decision, ident), (ident, decision)):
            with pytest.raises(ResearchError) as error:
                ms.add_link(store, src, "raised-in", dst, by=f"agent:{AGENT}")
            _refused(error)


def test_an_agent_cannot_settle_an_overview_annotation(adopted_world):
    from expnote.research import methodology_store as ms

    client, headers, block = adopted_world
    ident = _overview_annotation(client, headers, block)["id"]
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(ResearchError) as error:
            ms.reply_to_annotation(
                store, ident, body="Handled.", by=f"agent:{AGENT}", status="settled"
            )
        _refused(error)
        with pytest.raises(ResearchError) as error:
            ms.confirm_delivered_annotation(store, ident, by=f"agent:{AGENT}")
        _refused(error)
        row = store.get("annotations", ident)
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM annotation_replies WHERE annotation_id=?",
                (ident,),
            ).fetchone()[0]
            == 0
        )
    assert row["status"] == "open" and row["status_by"] == "user"


def test_a_real_delivery_and_a_real_export_leave_the_overview_annotation_out(
    adopted_world, tmp_path
):
    from expnote.research import methodology_export
    from expnote.research import methodology_store as ms
    from expnote.research.annotation_store import AnnotationStore as Store

    client, headers, block = adopted_world
    marker = "OVERVIEW-ONLY-WORDS-7731"
    ident = _overview_annotation(client, headers, block, body=marker)["id"]
    context = open_project("mockid")
    with Store.open("mockid") as store:
        batches = [r["batch_id"] for r in store.rows("review_batches")]
        for batch in batches:
            try:
                ms.deliver_batch(
                    store, batch, by=f"agent:{AGENT}", ack=True, note="Read."
                )
            except ResearchError:
                continue  # a batch the world cannot deliver says nothing here
        row = store.get("annotations", ident)
        assert row["status"] == "open" and row["status_by"] == "user"
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM annotation_outcomes WHERE annotation_id=?",
                (ident,),
            ).fetchone()[0]
            == 0
        )
        files, counts = methodology_export.bundle(store, context)
    for name, data in files.items():
        assert marker.encode() not in data, name
        assert ident.encode() not in data or name == "METHODOLOGY.md", name
    assert counts["documents"] == scalar(
        "SELECT COUNT(*) FROM discussion_docs WHERE topic_id IS NOT NULL"
    )
    records = [
        json.loads(line)
        for line in files["records.jsonl"].decode().splitlines()
        if line.strip()
    ]
    assert not [
        r for r in records if r.get("table") == "annotations" and r.get("id") == ident
    ]
    assert not [r for r in records if r.get("table") == "document_capabilities"]
    assert not [
        r
        for r in records
        if r.get("table") == "meta" and r.get("key") == "document_capabilities"
    ]


def test_an_overview_thread_survives_adoption_and_keeps_taking_replies(tmp_path):
    from expnote.research import methodology_store as ms

    world(tmp_path)
    client, headers = web()
    block = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    first = _overview_annotation(client, headers, block, body="before adoption")
    thread = "/api/research/projects/mockid/discussions/annotations"
    replied = client.post(
        f"{thread}/{first['id']}/reply",
        headers=headers,
        json={"body": "user reply before", "expectedVersion": first["version"],
              "expectedSha256": first["version_sha256"]},
    )  # fmt: skip
    assert replied.status_code == 200, replied.text
    recorded = client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": block["sha256"]}
    )
    assert recorded.status_code == 200, recorded.text
    from test_discussions import command

    adoption = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    assert adoption["ok"], adoption
    # after adoption the same annotation, thread and body are intact ...
    after = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    mine = [a for a in after["annotations"] if a["id"] == first["id"]]
    assert [a["body"] for a in mine] == ["before adoption"]
    assert [r["body"] for r in mine[0]["replies"]] == ["user reply before"]
    assert after["capabilities"]["annotate"] is True
    # ... and still takes a user reply, an edit and an agent reply
    again = client.post(
        f"{thread}/{first['id']}/reply",
        headers=headers,
        json={"body": "user reply after", "expectedVersion": mine[0]["version"],
              "expectedSha256": mine[0]["version_sha256"]},
    )  # fmt: skip
    assert again.status_code == 200, again.text
    with AnnotationStore.open("mockid") as store:
        ms.reply_to_annotation(
            store,
            first["id"],
            body="agent reply after",
            by=f"agent:{AGENT}",
            status="answered",
        )
    final = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    last = [a for a in final["annotations"] if a["id"] == first["id"]][0]
    thread_url = thread
    assert [(r["author_type"], r["body"]) for r in last["replies"]] == [
        ("user", "user reply before"),
        ("user", "user reply after"),
        ("agent", "agent reply after"),
    ]
    assert last["status"] == "answered"
    # an annotation published on save is not edited: the thread grows by replies
    refused = client.patch(
        f"{thread_url}/{first['id']}",
        headers=headers,
        json={"body": "edited after adoption", "expectedVersion": last["version"],
              "expectedSha256": last["version_sha256"]},
    )  # fmt: skip
    assert refused.status_code == 409, refused.text
    rerecorded = client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": block["sha256"]}
    )
    assert rerecorded.status_code == 200, rerecorded.text


def test_inbox_and_capability_reads_leave_a_pending_recovery_untouched(adopted_world):
    from expnote.research import doc_capabilities
    from expnote.research.annotation_store import TWO_STORE_MARKER

    client, headers, block = adopted_world
    assert _annotate(client, headers, block).status_code == 200
    state_dir = store_path("mockid").parent
    marker = state_dir / TWO_STORE_MARKER
    marker.write_text("{}", encoding="utf-8")
    snapshot = {
        p.name: p.read_bytes()
        for p in state_dir.iterdir()
        if p.is_file() and p.suffix != ".jsonl"
    }
    try:
        from readkit import invoke

        invoke("inbox", "--project", "mockid", "--json")
    except Exception:  # a refusal is as good as an answer: nothing may be written
        pass
    try:
        doc_capabilities.show("mockid")
    except ResearchError:
        pass
    client.get("/api/research/projects/mockid/document-capabilities")
    after = {
        p.name: p.read_bytes()
        for p in state_dir.iterdir()
        if p.is_file() and p.suffix != ".jsonl"
    }
    assert marker.is_file() and marker.read_text() == "{}"
    for name, data in snapshot.items():
        assert after.get(name) == data, name
    assert set(after) - set(snapshot) <= {
        p.name for p in state_dir.iterdir() if p.name.endswith(("-shm", "-wal"))
    }


def test_inbox_refuses_a_pending_recovery_instead_of_opening_the_store(adopted_world):
    from readkit import invoke

    from expnote.research.annotation_store import TWO_STORE_MARKER

    client, headers, block = adopted_world
    marker = store_path("mockid").parent / TWO_STORE_MARKER
    marker.write_text("{}", encoding="utf-8")
    result = invoke("inbox", "--project", "mockid", "--json")
    assert result.exit_code != 0, result.output
    assert marker.is_file()


def test_a_corrupt_project_override_fails_closed(adopted_world):
    from expnote.research import doc_capabilities

    client, headers, block = adopted_world
    with AnnotationStore.open("mockid") as store:
        store.meta_set("document_capabilities", "{not json")
    with pytest.raises(ResearchError) as error:
        doc_capabilities.read_project_layer("mockid")
    assert error.value.code == "CAPABILITIES_INVALID"
    shown = client.get("/api/research/projects/mockid/document-capabilities")
    assert shown.status_code >= 400 and "CAPABILITIES_INVALID" in shown.text
    caps = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]["capabilities"]
    assert caps["annotate"] is False and caps["edit"] is False
    refused = _annotate(client, headers, block)
    assert refused.status_code in (403, 422), refused.text
    written = client.put(
        "/api/research/projects/mockid/document-capabilities",
        headers=headers,
        json={"kind": "plan", "annotate": True},
    )
    assert written.status_code >= 400
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.meta_get("document_capabilities") == "{not json"


@pytest.mark.parametrize(
    "anchor",
    [{"exact": "问题", "sectionPath": None}, {"exact": 3}, "问题", []],
)
def test_a_malformed_overview_anchor_is_422_and_stores_nothing(adopted_world, anchor):
    client, headers, block = adopted_world
    response = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={"body": "x", "anchor": anchor, "expectedSha256": block["sha256"]},
    )
    assert response.status_code == 422, response.text
    assert scalar("SELECT COUNT(*) FROM annotations WHERE topic_id IS NULL") == 0


def test_overview_payload_exposes_unread_count_and_last_agent_reply_id(adopted_world):
    from expnote.research import methodology_store as ms

    client, headers, block = adopted_world
    created = _overview_annotation(client, headers, block, body="Check reply badge")
    with AnnotationStore.open("mockid") as store:
        ms.reply_to_annotation(
            store, created["id"], body="Agent answer.", by=f"agent:{AGENT}"
        )
    loaded = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    ann = next(a for a in loaded["annotations"] if a["id"] == created["id"])
    assert ann["unreadCount"] == 1
    assert isinstance(ann["lastAgentReplyId"], int) and ann["lastAgentReplyId"] > 0
    marked = client.post(
        f"/api/research/projects/mockid/discussions/annotations/{created['id']}/read",
        headers=headers,
        json={"replySeq": ann["lastAgentReplyId"]},
    )
    assert marked.status_code == 200, marked.text
    after = client.get(
        f"/api/research/projects/mockid/plans/{PLAN}",
        params={"annotations": "1", "refresh": "true"},
    ).json()["data"]["annotation"]
    ann_after = next(a for a in after["annotations"] if a["id"] == created["id"])
    assert ann_after["unreadCount"] == 0


def test_export_filters_dependent_references_to_excluded_overview_docs(adopted_world):
    from expnote.research import methodology_export
    from expnote.research import methodology_store as ms

    client, headers, block = adopted_world
    created = _overview_annotation(client, headers, block, body="Overview target")
    doc_id = created["doc_id"]
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store:
        finding = ms.add_finding(
            store,
            statement="Temp finding.",
            grade="toy",
            sources=[{"kind": "document", "target": doc_id, "version_seq": 1}],
            by=f"agent:{AGENT}",
        )
        with store.transaction():
            # A plan page has no document record of its own; an analysis has one.
            page_id = store.ensure_doc(
                "analysis", file_key="notes/a.md", title="Analysis", slug="a"
            )["doc_id"]
            store.conn.execute(
                "INSERT INTO record_aliases(alias, rec_id) VALUES (?, ?)",
                ("overview-alias-99", page_id),
            )
        files, counts = methodology_export.bundle(store, context)
    rows = [
        json.loads(line)
        for line in files["records.jsonl"].decode("utf-8").splitlines()
        if line.strip()
    ]
    assert not [
        r
        for r in rows
        if r.get("table") == "record_aliases" and r.get("rec_id") == page_id
    ]
    assert not [
        r
        for r in rows
        if r.get("table") == "source_refs"
        and r.get("rec_id") == finding
        and r.get("target") == doc_id
    ]
    exported_records = [r for r in rows if r.get("table") == "records"]
    by_kind: dict[str, int] = {}
    for rec in exported_records:
        by_kind[rec["kind"]] = by_kind.get(rec["kind"], 0) + 1
    assert counts["recordsByKind"] == by_kind

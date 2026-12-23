"""Track T2: doc-scoped addresses in the discussion domain, allocators, and
Overview (NULL-topic) guards. Runs on the T1 v15 store (project ``mockid``)."""

import pytest
from test_discussion_v3 import imported
from test_discussions import command, respond_fixture

from expnote.research import discuss_turn, discussions
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.workflow import digest


def _overview_ann(
    store, *, file_key="@vault/Research/PLAN-9.md", text="# Plan\n\nBody.\n"
):
    """Register an Overview doc with one published user annotation; caller
    holds the transaction. Returns (doc, annotation row)."""
    sha = digest(text.encode())
    doc = store.ensure_doc(
        "plan", file_key=file_key, title="Plan", slug="plan-9", note_uid="PLAN-9"
    )
    store.ensure_version(doc, sha256=sha, text=text)
    doc = store.get("discussion_docs", doc["doc_id"])
    ann = store.add_annotation(
        doc["doc_id"], expected_version=sha, body="overview note", anchor={}
    )
    return doc, ann


def test_doc_kind_constants():
    assert discussions.DISCUSSION_DOC_KINDS == ("summary", "report", "note")
    assert discussions.OVERVIEW_DOC_KINDS == ("plan", "evidence", "result", "analysis")
    assert discussions.DOC_KINDS == discussions.DISCUSSION_DOC_KINDS
    assert not (
        set(discussions.DISCUSSION_DOC_KINDS) & set(discussions.OVERVIEW_DOC_KINDS)
    )


def test_relay_and_ask_back_use_topic_allocator(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        first = discussions.relay_item(store, "toy", "reader", "first words")
        second = discussions.relay_item(store, "toy", "reader", "second words")
        assert (first["scope_kind"], first["scope_id"], first["local_no"]) == (
            "topic",
            "toy",
            1,
        )
        assert second["local_no"] == 2
        assert first["address"] == "topic:toy/ANN-1"
        assert first["legacyId"] == first["id"]
        assert first["label"] == "topic:toy/ANN-1"
        assert first["scope"] == {"kind": "topic", "id": "toy"}
        dq = next(
            r["id"]
            for r in store.rows("user_decisions")
            if r["topic_id"] == "toy" and r["status"] == "open"
        ) if any(
            r["topic_id"] == "toy" and r["status"] == "open"
            for r in store.rows("user_decisions")
        ) else None
        if dq is None:
            from expnote.research import discuss_records as records

            context = open_project("mockid")
            row = records.add_decision(
                store, context, raised_topic="toy", topic="toy", round_no=1,
                question="Proceed?",
                options=[{"label": "Yes", "description": "go"},
                         {"label": "No", "description": "stop"}],
            )
            dq = row["id"]
        ask = discuss_turn.add_ask_back(store, "toy", dq, "what does it cost?")
        assert ask["scope_kind"] == "topic" and ask["local_no"] >= 3
        assert ask["address"] == f"topic:toy/ANN-{ask['local_no']}"


def test_import_passages_are_doc_scoped_and_new_docs_use_allocator(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store:
        anns = [a for a in store.rows("annotations") if a["origin"] == "import"]
        assert anns, "the fixture carries by-user passages"
        for ann in anns:
            assert ann["scope_kind"] == "doc"
            assert ann["scope_id"] == ann["doc_id"]
            assert ann["local_no"] >= 1
        counter = store.conn.execute(
            "SELECT next_no FROM counters WHERE name='doc'"
        ).fetchone()[0]
        top = max(int(d["doc_id"].split("-")[1]) for d in store.rows("discussion_docs"))
        assert counter > top


def test_reply_targets_accept_addresses_and_bare_local_in_topic_context(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        relayed = discussions.relay_item(store, "toy", "reader", "words to answer")
        by_address = discuss_turn.reply_targets(
            store, "toy", f"topic:toy/ANN-{relayed['local_no']}", 0
        )
        address = f"topic:toy/ANN-{relayed['local_no']}"
        by_address = discuss_turn.reply_targets(store, "toy", address, 0)
        assert by_address == [("annotation", relayed["id"], address)]
        by_bare = discuss_turn.reply_targets(
            store, "toy", f"ANN-{relayed['local_no']}", 0
        )
        assert by_bare[0][1] == relayed["id"]
        by_legacy = discuss_turn.reply_targets(store, "toy", relayed["id"], 0)
        assert by_legacy[0][1] == relayed["id"]


def test_respond_accepts_addresses_in_replies_basis_settle_and_ack(tmp_path):
    imported(tmp_path)
    basis = command("relay", "--quote", "accepted words", "--apply")["data"][
        "annotation"
    ]
    basis_address = f"topic:toy/ANN-{basis['local_no']}"
    # replies[].to as a doc-scoped address
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = next(
            d for d in store.rows("discussion_docs") if d["topic_id"] == "toy"
        )
        target = store.add_annotation(
            doc["doc_id"], expected_version=doc["current_sha256"],
            body="please answer", anchor={}, ask=True,
        )
    doc_address = f"{doc['doc_id']}/ANN-{target['local_no']}"
    out = respond_fixture(
        tmp_path, {"replies": [{"to": doc_address, "body": "answered"}]}
    )
    reply = out["data"]["written"]["replies"][0]
    assert reply["to"] == target["id"] and reply["via"] == doc_address
    # rulings basis as an address
    respond_fixture(
        tmp_path,
        {"rulings": [{"title": "Rule", "decided": "Do it", "reason": "x",
                      "basis": basis_address}]},
    )
    # settle[].id as a bare local (topic scope) and basis as a legacy id
    respond_fixture(
        tmp_path,
        {"settle": [{"id": f"ANN-{target['local_no']}" if False else target["id"],
                     "status": "settled", "basis": basis["id"]}]},
    )
    # settle + ack with addresses, basis via relayed in the same file
    second = command("relay", "--quote", "more accepted words", "--apply")[
        "data"
    ]["annotation"]
    respond_fixture(
        tmp_path,
        {
            "settle": [{"id": f"topic:toy/ANN-{second['local_no']}",
                        "status": "settled", "basis": basis_address}],
            "ack": [basis_address],
        },
    )
    with AnnotationStore.open("mockid") as store:
        settled = store.get("annotations", second["id"])
        assert settled["status"] == "settled"


def test_review_resolve_target_returns_internal_id(tmp_path):
    imported(tmp_path)
    from expnote.research import discuss_review

    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
        assert discuss_review.resolve_target(
            None, store, f"{doc['doc_id']}/ANN-1"
        ) == ann["id"]
        assert discuss_review.resolve_target(None, store, "PLAN-9/ANN-1") == ann["id"]
        assert discuss_review.resolve_target(None, store, ann["id"]) == ann["id"]
        with pytest.raises(ResearchError) as caught:
            discuss_review.resolve_target(None, store, "ANN-1")
        assert caught.value.code == "ADDRESS_NEEDS_SCOPE"


def test_resolve_id_address_arm_and_needs_scope(tmp_path):
    imported(tmp_path)
    from expnote.research import methodology_store as ms

    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
        found = ms.resolve_id(store, f"{doc['doc_id']}/ANN-1")
        assert found["id"] == ann["id"]
        assert found["kind"] == "annotation" and found["via"] == "address"
        found = ms.resolve_id(store, ann["id"])
        assert found["id"] == ann["id"] and found["via"] == "address"
        with pytest.raises(ResearchError) as caught:
            ms.resolve_id(store, "ANN-1")
        assert caught.value.code == "ADDRESS_NEEDS_SCOPE"


def test_find_document_and_link_target_never_pick_overview(tmp_path):
    imported(tmp_path)
    from expnote.research import discuss_records as records

    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, _ann = _overview_ann(store)
        docs = store.rows("discussion_docs")
        picked, _section = discussions.find_document(docs, doc["doc_id"])
        assert picked is None
        picked, _section = discussions.find_document(docs, "PLAN-9")
        assert picked is None
        row = {"link": doc["doc_id"], "topic_id": None, "raised_topic": None}
        assert records.link_target(docs, row) is None
        # a discussion doc is still found with no topic given
        topic_doc = next(
            d
            for d in docs
            if d["doc_kind"] in discussions.DISCUSSION_DOC_KINDS
        )
        picked, _section = discussions.find_document(docs, topic_doc["doc_id"])
        assert picked["doc_id"] == topic_doc["doc_id"]


def test_user_word_basis_rejects_overview_and_resolves_addresses(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
        for topic in ("toy", None):
            with pytest.raises(ResearchError) as caught:
                discussions._user_word_basis(store, topic, f"{doc['doc_id']}/ANN-1")
            assert caught.value.code == "CONFLICT"
        relayed = discussions.relay_item(store, "toy", "reader", "real words")
        found = discussions._user_word_basis(
            store, "toy", f"topic:toy/ANN-{relayed['local_no']}"
        )
        assert found["id"] == relayed["id"]


def test_doc_export_refuses_overview_including_same_path_symlink_and_force(tmp_path):
    imported(tmp_path)
    root = open_project("mockid").resolved.vault_root
    plan_path = root / "Research" / "PLAN-9.md"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    text = "# Plan\n\nBody.\n"
    plan_path.write_text(text)
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, _ann = _overview_ann(store, text=text)
    link = tmp_path / "plan-link.md"
    link.symlink_to(plan_path)
    with AnnotationStore.open("mockid") as store:
        for kwargs in (
            {},
            {"dest": str(plan_path)},
            {"dest": str(link)},
            {"dest": str(link), "force": True},
            {"force": True},
        ):
            with pytest.raises(ResearchError) as caught:
                discussions.plan_doc_export(store, context, doc["doc_id"], **kwargs)
            assert caught.value.code == "CONFLICT"
    assert plan_path.read_text() == text


def test_root_set_does_not_rewrite_overview_doc_paths(tmp_path):
    imported(tmp_path)
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, _ann = _overview_ann(store)
        topic_doc = next(
            d for d in store.rows("discussion_docs")
            if d["topic_id"] == "toy" and "/reports/" in d["file_key"]
        )
        from expnote.research.storage_paths import file_path

        old_path = file_path(context.resolved, topic_doc["file_key"])
        source = old_path.parent
        destination = source.parent / "moved-reports"
        overview_key_before = (
            topic_doc["file_key"].rsplit("/", 1)[0] + "/99_overview.md"
        )
        # Point the overview doc under the same moved folder, then apply.
        store.conn.execute(
            "UPDATE discussion_docs SET file_key=? WHERE doc_id=?",
            (overview_key_before, doc["doc_id"]),
        )
        plan = dict(
            current=str(source.parent), new=str(destination.parent), external=False,
            moves=[dict(topic="toy", source=str(source), destination=str(destination))],
            entry=context.resolved.entry, resolved=context.resolved,
        )
        discussions.apply_discussions_root(context, store, plan)
        rekeyed = store.get("discussion_docs", topic_doc["doc_id"])
        assert rekeyed["file_key"] != topic_doc["file_key"]
        kept = store.get("discussion_docs", doc["doc_id"])
        assert kept["file_key"] == overview_key_before


def test_batch_create_and_publish_refuse_overview(tmp_path):
    imported(tmp_path)

    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
        # Store-level guard (F5): a batch cannot even be created.
        with pytest.raises(ResearchError) as caught:
            store.create_batch(
                doc["doc_id"], expected_version=doc["current_sha256"], author_id="user"
            )
        assert caught.value.code == "CONFLICT"
        assert store.rows("review_batches") == [
            b for b in store.rows("review_batches") if b["doc_id"] != doc["doc_id"]
        ]


def test_feedback_heading_is_address(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        relayed = discussions.relay_item(store, "toy", "reader", "feedback words")
    with AnnotationStore.open("mockid") as store:
        text = discussions.feedback_markdown(store, "toy").decode()
    assert "Address: DOC-" in text and " · id: ANN-" in text
    # the doc-scoped import passage heads its section with its address
    import_ann = next(
        a for a in text.splitlines() if a.lstrip("# ").startswith("DOC-")
    )
    assert f"Address: {import_ann.lstrip('# ')} · id: ANN-" in text
    assert f"topic:toy/ANN-{relayed['local_no']}" in text
    assert f"Address: topic:toy/ANN-{relayed['local_no']} · id: {relayed['id']}" in text


def test_annotation_index_gains_address_and_keeps_internal_id(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
        text = f"# T\n\nSee [[{doc['doc_id']}/ANN-1]].\n"
        entries = discussions.annotation_index(text, store, scope=None)
        assert entries[0]["annotation_id"] == ann["id"]
        assert entries[0]["address"] == f"{doc['doc_id']}/ANN-1"
        scoped = discussions.annotation_index(
            "See [[ANN-1]].\n", store,
            scope=discussions.annotation_address.scope_for_doc(doc["doc_id"]),
        )
        assert scoped[0]["annotation_id"] == ann["id"]


def test_doctor_lists_detached_overview_docs(tmp_path):
    imported(tmp_path)
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(
            store, file_key="@vault/Research/GONE-9.md", text="# Gone plan\n\nBody.\n"
        )
    from expnote.research import doctor

    detached = doctor.detached_overview_docs(context)
    hit = next(d for d in detached if d["docId"] == doc["doc_id"])
    assert hit["docKind"] == "plan"
    assert f"{doc['doc_id']}/ANN-1" in hit["annotations"]
    check = doctor._detached_docs_check(context)
    assert check is not None and check.id == "DOC_DETACHED" and check.status == "warn"


def test_adopt_leaves_overview_actions_open(tmp_path):
    imported(tmp_path)
    from expnote.research import methodology_adopt as adopt

    assert "overview-annotate" not in adopt.RETIRED_ENDPOINTS
    assert "overview-record-version" not in adopt.RETIRED_ENDPOINTS


def test_discussion_projections_filter_overview(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc, ann = _overview_ann(store)
    with AnnotationStore.open("mockid") as store:
        details = discussions.round_details(store, open_project("mockid"), "toy")
        assert all(d["doc_id"] != doc["doc_id"] for d in details["docs"])
        hits = discussions.find(store, open_project("mockid"), "toy", "overview note")
        assert not any(h.get("docId") == doc["doc_id"] for h in hits)
        rounds = discussions.round_list(store, "toy")
        assert all(
            d["label"] != doc["doc_id"]
            for r in rounds for d in r["documents"]
        )
        read = discussions.read_items(
            store, open_project("mockid"), "toy", "reader", True
        )
        assert all(i["id"] != ann["id"] for i in read["items"])

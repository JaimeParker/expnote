"""Discussion storage invariants, independent of the web interface."""

import sqlite3

import pytest

from expnote.research.annotation_store import AnnotationStore


def seeded():
    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("round", title="Round")
        store.create_doc(
            "DOC-0001",
            round_id="round",
            doc_kind="report",
            slug="test",
            title="Test",
            file_key="discussions/round/reports/01_test.md",
            sha256="abc",
            report_seq=1,
        )
    return store


def test_batch_publish_locks_text_and_inbox_ack():
    with seeded() as store:
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version="abc", author_id="user"
            )
            ann = store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body="“quote” $$x$$ |",
                anchor={"exact": "$$x$$ |"},
                batch_id=batch["batch_id"],
            )
        assert store.inbox("agent") == []
        with store.transaction():
            store.publish_batch(
                batch["batch_id"],
                expected_version=store.get("review_batches", batch["batch_id"])[
                    "version"
                ],
            )
        assert store.inbox("agent") == store.inbox("agent")
        assert store.inbox("agent")[0]["body"] == "“quote” $$x$$ |"
        for sql in (
            'UPDATE annotations SET body="changed"',
            "DELETE FROM annotations",
            'UPDATE annotations SET status="draft"',
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(sql)
        with store.transaction():
            store.ack("agent", [ann["id"]])
        assert store.inbox("agent") == []
        assert len(store.inbox("other")) == 1
        with store.transaction():
            store.reply(
                ann["id"],
                expected_version="abc",
                expected_ann_version=2,
                body="reply",
                author_id="user",
                author_type="user",
            )
        assert len(store.inbox("agent")) == 1
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute('UPDATE annotation_replies SET body="changed"')


def test_single_summary_and_version_immutable():
    with seeded() as store:
        with store.transaction():
            store.create_doc(
                "summary",
                round_id="round",
                doc_kind="summary",
                slug="summary",
                title="Summary",
                file_key="summary.md",
                sha256="def",
            )
        with pytest.raises(sqlite3.IntegrityError), store.transaction():
            store.create_doc(
                "other",
                round_id="round",
                doc_kind="summary",
                slug="other",
                title="Other",
                file_key="other.md",
                sha256="def",
            )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute('UPDATE doc_versions SET sha256="changed"')


def test_draft_edit_delete_and_conflicts():
    from expnote.research.errors import ResearchError

    with seeded() as store:
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version="abc", author_id="user"
            )
            ann = store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body="draft",
                anchor={},
                batch_id=batch["batch_id"],
            )
            store.edit_draft(
                ann["id"], expected_version=1, body="edited", anchor={"exact": "x"}
            )
        with pytest.raises(ResearchError), store.transaction():
            store.delete_draft(ann["id"], expected_version=1)
        with store.transaction():
            store.delete_draft(ann["id"], expected_version=2)
        assert store.rows("annotations") == []


def test_user_revision_and_agent_settle_basis():
    with seeded() as store:
        # An ask owes the agent at once (a saved comment waits for Review complete).
        ann = store.add_annotation(
            "DOC-0001", expected_version="abc", body="Question", anchor={}, ask=True
        )
        store.ack("main", [ann["id"]])
        store.reply(
            ann["id"],
            expected_version="abc",
            expected_ann_version=1,
            body="Answer",
            status="answered",
        )
        assert store.get("annotations", ann["id"])["user_rev"] == 1
        assert store.inbox("main") == []
        store.reply(
            ann["id"],
            expected_version="abc",
            expected_ann_version=2,
            body="Follow up",
            author_type="user",
        )
        item = store.inbox("main")[0]
        assert (item["status"], item["awaiting"], item["user_rev"]) == (
            "open",
            "agent",
            2,
        )
        with pytest.raises(sqlite3.IntegrityError, match="without a user-origin basis"):
            store.status(
                ann["id"], expected_version=3, status="settled", status_by="agent"
            )
        basis = store.add_annotation(
            "DOC-0001", expected_version="abc", body="Accepted", anchor={}
        )
        store.status(
            ann["id"],
            expected_version=3,
            status="settled",
            status_by="agent",
            basis=basis["id"],
        )
        assert store.get("annotations", ann["id"])["status_by"] == "agent"
        with pytest.raises(sqlite3.IntegrityError, match="only user"):
            store.status(
                ann["id"], expected_version=4, status="open", status_by="agent"
            )


def legacy_store(path):
    from expnote.research.annotation_store import SCHEMA_V1_SQL

    conn = sqlite3.connect(path, isolation_level=None)
    conn.executescript(SCHEMA_V1_SQL)
    conn.execute("INSERT INTO meta VALUES ('schema_version','1')")
    conn.execute(
        "INSERT INTO discussion_rounds VALUES "
        "('topic','Topic','topic','open','at','at',1)"
    )
    for n, filename in ((1, "02_doc.md"), (2, "summary.md")):
        conn.execute(
            "INSERT INTO discussion_docs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"d{n}",
                "topic",
                "report" if n == 1 else "summary",
                f"d{n}",
                "Doc",
                filename,
                n,
                1,
                "sha",
                "at",
                "at",
                1,
            ),
        )
        conn.execute(
            "INSERT INTO doc_versions VALUES "
            "(?,1,'sha',NULL,'agent',NULL,NULL,NULL,'initial','','at')",
            (f"d{n}",),
        )
    for n in range(1, 4):
        conn.execute(
            "INSERT INTO annotations "
            "(id,doc_id,version_seq,version_sha256,kind,visibility,status,anchor_json,body,author_type,author_id,created_at,updated_at,version)"
            " VALUES (?, "
            "'d1',1,'sha','comment','published','open','{}','body','user','user','at','at',2)",
            (f"ANN-{n:04d}",),
        )
    conn.execute("INSERT INTO reader_cursors VALUES ('main','ANN-0001',2,0,'at')")
    conn.execute(
        "INSERT INTO round_approvals VALUES "
        "(1,'topic','Approved','[]','user',NULL,'at')"
    )
    return conn


def test_v1_file_migration_and_export_restore(tmp_path, monkeypatch):
    import json

    from expnote.research import annotation_store
    from expnote.research.annotation_export import parse_export, restore_rows

    path = tmp_path / "annotations.sqlite"
    conn = legacy_store(path)
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name "
            "NOT LIKE 'sqlite_%' AND name!='meta'"
        )
    ]
    conn.row_factory = sqlite3.Row
    data = "".join(
        json.dumps({"recordType": t, **dict(r)}) + "\n"
        for t in tables
        for r in conn.execute(f"SELECT * FROM {t}")
    ).encode()
    conn.close()
    monkeypatch.setattr(annotation_store, "store_path", lambda _: path)
    with AnnotationStore.open_for_preview("p") as preview:
        assert preview.meta_get("schema_version") == "1"
    with AnnotationStore.open("p") as store:
        assert store.migrated is True
        assert store.meta_get("schema_version") == str(annotation_store.SCHEMA_VERSION)
        assert [d["seq"] for d in store.rows("discussion_docs")] == [2, 1]
        assert store.rows("discussion_rounds")[0]["mode"] == "documents"
        assert store.rows("reader_cursors")[0]["acked_user_rev"] == 2
        assert "ANN-0001" not in {a["id"] for a in store.inbox("main")}
        assert sum(a["kind"] == "approval" for a in store.rows("annotations")) == 1
    assert path.with_name("annotations.sqlite.v1.bak").exists()
    with AnnotationStore.memory() as restored:
        restore_rows(restored, parse_export(data))
        assert len(restored.rows("annotations")) == 4
        assert restored.conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ---- schema v15: allocators, Overview registry, export/restore ----


def test_reserve_annotation_per_scope_never_reuses():
    with seeded() as store:
        with store.transaction():
            a1 = store.add_annotation(
                "DOC-0001", expected_version="abc", body="one", anchor={}
            )
            approval = store.approve(
                "round", summary="ok", annotation_ids=[], approved_by="user"
            )
        assert (a1["scope_kind"], a1["scope_id"], a1["local_no"]) == (
            "doc",
            "DOC-0001",
            1,
        )
        assert (approval["scope_kind"], approval["scope_id"], approval["local_no"]) == (
            "topic",
            "round",
            1,
        )
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version="abc", author_id="user"
            )
            draft = store.add_annotation(
                "DOC-0001",
                expected_version="abc",
                body="draft",
                anchor={},
                batch_id=batch["batch_id"],
            )
            assert draft["local_no"] == 2
            store.delete_draft(draft["id"], expected_version=1)
        with store.transaction():
            nxt = store.add_annotation(
                "DOC-0001", expected_version="abc", body="next", anchor={}
            )
            reserved = store.reserve_annotation("topic", "round")
        assert nxt["local_no"] == 3  # 2 was freed but is never reused
        assert reserved == {
            "number": nxt["number"] + 1,
            "id": f"ANN-{nxt['number'] + 1:04d}",
            "local_no": 2,
            "scope_kind": "topic",
            "scope_id": "round",
        }


def test_allocate_doc_id_never_reuses():
    with seeded() as store:  # DOC-0001 exists
        with store.transaction():
            assert store.allocate_doc_id() == "DOC-0002"
            assert store.allocate_doc_id() == "DOC-0003"
            doc = store.ensure_doc(
                "plan", file_key="plans/p.md", title="P", slug="p", note_uid="PLAN-1"
            )
            assert doc["doc_id"] == "PLAN-1"  # a plan page takes no DOC number
            assert store.allocate_doc_id() == "DOC-0004"


def test_ensure_doc_and_version_idempotence_and_relink():
    import hashlib

    with seeded() as store:
        text = "Overview body\n"
        sha = hashlib.sha256(text.encode()).hexdigest()
        with store.transaction():
            doc = store.ensure_doc(
                "plan",
                file_key="plans/old.md",
                title="Plan",
                slug="old",
                note_uid="PLAN-001",
            )
            again = store.ensure_doc(
                "plan",
                file_key="plans/old.md",
                title="Plan",
                slug="old",
                note_uid="PLAN-001",
            )
            assert again["doc_id"] == doc["doc_id"]
            assert again["version"] == doc["version"]
            first = store.ensure_version(doc, sha256=sha, text=text)
            doc = store.get("discussion_docs", doc["doc_id"])
            second = store.ensure_version(doc, sha256=sha, text=text)
            plain = {"amendRev": 0, "originalSha256": sha}
            assert first == {"versionSeq": 1, "sha256": sha, "created": True, **plain}
            assert second == {
                "versionSeq": 1, "sha256": sha, "created": False, **plain
            }
            assert len(store.rows("doc_versions")) == 2  # DOC-0001's + this one
            # A changed body records one new external_snapshot version.
            text2 = "Overview body, edited\n"
            sha2 = hashlib.sha256(text2.encode()).hexdigest()
            third = store.ensure_version(
                store.get("discussion_docs", doc["doc_id"]),
                sha256=sha2,
                text=text2,
            )
            assert third["versionSeq"] == 2 and third["created"] is True
            current = store.get("discussion_docs", doc["doc_id"])
            assert current["current_sha256"] == sha2
            # Reverting to the first body returns its recorded version and
            # does not move the current pointer or add a row.
            fourth = store.ensure_version(current, sha256=sha, text=text)
            assert fourth == {
                "versionSeq": 1, "sha256": sha, "created": False, **plain
            }
            assert store.get("discussion_docs", doc["doc_id"])["current_sha256"] == sha2
            # The stored text is the version body.
            raw = store.conn.execute(
                "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
            ).fetchone()[0]
            assert bytes(raw).decode() == text
            version_row = [
                r for r in store.rows("doc_versions") if r["doc_id"] == doc["doc_id"]
            ][0]
            assert version_row["source"] == "external_snapshot"
            assert version_row["author_type"] == "system"
            assert version_row["round_no"] is None
            # A rename relinks by note_uid only: same DOC id, no new version.
            relinked = store.ensure_doc(
                "plan",
                file_key="plans/new-home.md",
                title="Plan",
                slug="new-home",
                note_uid="PLAN-001",
            )
            assert relinked["doc_id"] == doc["doc_id"]
            assert relinked["file_key"] == "plans/new-home.md"
            assert len([
                r for r in store.rows("doc_versions") if r["doc_id"] == doc["doc_id"]
            ]) == 2
            assert store.doc_for_ref("PLAN-001")["doc_id"] == doc["doc_id"]
            assert store.doc_for_ref("DOC-9999") is None


def test_export_restore_export_byte_identity_with_scopes_and_counters():
    from expnote.research.annotation_export import (
        export_bytes,
        parse_export,
        restore_rows,
    )

    with seeded() as store:
        with store.transaction():
            store.add_annotation(
                "DOC-0001", expected_version="abc", body="one", anchor={}
            )
            store.approve("round", summary="ok", annotation_ids=[], approved_by="user")
            store.allocate_doc_id()
        first = export_bytes(store, include_drafts=True)
    assert b'"counters"' in first or b"recordType\": \"counters\"" in first
    with AnnotationStore.memory() as restored:
        with restored.transaction():
            restore_rows(restored, parse_export(first))
        second = export_bytes(restored, include_drafts=True)
    assert second == first


def test_replace_restore_merges_counter_high_water():
    from expnote.research.annotation_export import (
        export_bytes,
        parse_export,
        restore_rows,
    )

    with seeded() as store:
        with store.transaction():
            store.add_annotation(
                "DOC-0001", expected_version="abc", body="one", anchor={}
            )
            store.reserve_annotation("doc", "DOC-0001")
            store.reserve_annotation("doc", "DOC-0001")
        data = export_bytes(store, include_drafts=True)
    with AnnotationStore.memory() as restored:
        with restored.transaction():
            # A store whose counters ran ahead (deleted drafts) keeps them.
            restored.reserve_annotation("doc", "DOC-0001")
            restored.reserve_annotation("doc", "DOC-0001")
            restored.reserve_annotation("doc", "DOC-0001")
            restore_rows(restored, parse_export(data), replace=True)
            counters = {r["name"]: r["next_no"] for r in restored.rows("counters")}
            assert counters["ann:doc:DOC-0001"] >= 4
            nxt = restored.reserve_annotation("doc", "DOC-0001")
            assert nxt["local_no"] >= 4


def test_pre_v15_jsonl_restore_assigns_scopes():
    import json

    from expnote.research.annotation_export import parse_export, restore_rows

    with seeded() as store:
        with store.transaction():
            store.add_annotation(
                "DOC-0001", expected_version="abc", body="one", anchor={}
            )
            store.add_annotation(
                "DOC-0001", expected_version="abc", body="two", anchor={}
            )
        rows = store.rows("annotations")
    lines = []
    # Rebuild the pre-v15 lines by hand from a seeded store's rows.
    with seeded() as store:
        tables = (
            "discussion_topics",
            "discussion_rounds",
            "discussion_docs",
            "doc_versions",
        )
        for table in tables:
            for row in store.rows(table):
                lines.append(json.dumps({"recordType": table, **row}, sort_keys=True))
    for row in rows:
        legacy = {
            k: v
            for k, v in row.items()
            if k not in ("scope_kind", "scope_id", "local_no")
        }
        lines.append(
            json.dumps({"recordType": "annotations", **legacy}, sort_keys=True)
        )
    data = ("\n".join(lines) + "\n").encode()
    with AnnotationStore.memory() as restored:
        with restored.transaction():
            restore_rows(restored, parse_export(data))
        got = restored.rows("annotations")
        assert [(r["scope_kind"], r["scope_id"], r["local_no"]) for r in got] == [
            ("doc", "DOC-0001", 1),
            ("doc", "DOC-0001", 2),
        ]
        counters = {r["name"]: r["next_no"] for r in restored.rows("counters")}
        assert counters["ann:doc:DOC-0001"] == 3


def test_replies_by_annotation_groups_in_written_order():
    """The one grouped reply loader: each annotation's replies in the order
    they were written, one query, unknown and empty ids skipped."""
    from expnote.research.annotation_store import replies_by_annotation

    with seeded() as store:
        with store.transaction():
            first, second = (
                store.add_annotation(
                    "DOC-0001", expected_version="abc", body=text, anchor={"exact": "x"}
                )["id"]
                for text in ("one", "two")
            )
            for ann_id, body in ((second, "b1"), (first, "a1"), (second, "b2")):
                store.reply(
                    ann_id,
                    expected_version="abc",
                    expected_ann_version=store.get("annotations", ann_id)["version"],
                    body=body,
                )
        grouped = replies_by_annotation(store, [first, second, second, "", "nope"])
        assert {k: [r["body"] for r in v] for k, v in grouped.items()} == {
            first: ["a1"],
            second: ["b1", "b2"],
        }
        assert replies_by_annotation(store, []) == {}

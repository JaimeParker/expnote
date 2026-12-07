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
        ann = store.add_annotation(
            "DOC-0001", expected_version="abc", body="Question", anchor={}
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
        assert store.meta_get("schema_version") == "10"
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

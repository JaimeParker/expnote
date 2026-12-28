"""Amend a version in place (schema v30): the version number and its annotations
stay, every amendment is an insert-only row, and `current_sha256` is the text of
the current version now."""

from __future__ import annotations

import sqlite3

import pytest
from test_annotation_store import legacy_store

from expnote.research import annotation_store as st
from expnote.research import discussions
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.errors import ResearchError

PID = "mockid"
V1 = b"# Report\n\nThe first line.\n\nA second paragraph.\n"
V1_FIXED = b"# Report\n\nThe first line, fixed.\n\nA second paragraph.\n"
V1_FIXED_AGAIN = b"# Report\n\nThe first line, fixed twice.\n\nA second paragraph.\n"


def _seeded():
    store = AnnotationStore.memory()
    with store.transaction():
        store.create_round("round", title="Round")
        sha = discussions.store_text(store, V1)
        store.create_doc(
            "DOC-0001",
            round_id="round",
            doc_kind="document",
            slug="invented",
            title="Invented",
            file_key="discussions/round/reports/01_invented.md",
            sha256=sha,
            report_seq=1,
        )
    return store, sha


def _amend(store, raw, *, expected, note="typo"):
    with store.transaction():
        sha = discussions.store_text(store, raw)
        return store.amend_version(
            "DOC-0001", expected_sha256=expected, sha256=sha, note=note,
            author_model="model-x",
        )


def test_fresh_store_has_the_v30_table_triggers_and_column():
    with AnnotationStore.memory() as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION) == "31"
        names = {
            r[0]
            for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE tbl_name='doc_version_amends'"
            )
        }
        assert set(st.AMENDS_TRIGGERS) <= names
        assert "anchor_rev" in st._columns(store.conn, "annotations")
        trigger = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='annotations_published_immutable'"
        ).fetchone()[0]
        assert "anchor_rev" in trigger


def test_v29_store_migrates_with_a_backup_and_keeps_rows(tmp_path):
    path = store_path(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy_store(path).close()
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    version = int(store.meta_get("schema_version"))
    while version < 29:
        if version == 13:
            st._migrate_v13_to_v14(store)
        else:
            st.MIGRATIONS[version](store)
        version = int(store.meta_get("schema_version"))
    annotations = store.conn.execute("SELECT count(*) FROM annotations").fetchone()[0]
    store.conn.close()
    st.drain_migration_notices()
    with AnnotationStore.open(PID) as store:
        assert store.migrated
        assert store.meta_get("schema_version") == "31"
        assert st._has_amends(store.conn)
        assert (
            store.conn.execute("SELECT count(*) FROM annotations").fetchone()[0]
            == annotations
        )
        assert {
            r[0] for r in store.conn.execute("SELECT anchor_rev FROM annotations")
        } <= {0}
    notices = st.drain_migration_notices()
    assert any("schema 29" in n["message"] for n in notices)
    assert path.with_name(path.name + ".v29.bak").is_file()


def test_amend_keeps_the_version_number_and_moves_the_current_text():
    store, sha1 = _seeded()
    with store:
        done = _amend(store, V1_FIXED, expected=sha1)
        assert (done["versionSeq"], done["amendRev"], done["created"]) == (1, 1, True)
        doc = store.get("discussion_docs", "DOC-0001")
        assert doc["current_version_seq"] == 1
        assert doc["current_sha256"] == done["sha256"] != sha1
        # The version row is untouched; the effective text is the amendment's.
        assert store.conn.execute(
            "SELECT sha256 FROM doc_versions WHERE doc_id='DOC-0001'"
        ).fetchone()[0] == sha1
        assert st.effective_sha(store.conn, "DOC-0001", 1) == done["sha256"]
        again = _amend(store, V1_FIXED_AGAIN, expected=done["sha256"])
        assert (again["amendRev"], again["parentSha256"]) == (2, done["sha256"])
        same = _amend(store, V1_FIXED_AGAIN, expected=again["sha256"])
        assert (same["created"], same["amendRev"]) == (False, 2)
        history = discussions.versions(store, "DOC-0001")
        assert [v["sha256"] for v in history] == [again["sha256"]]
        assert history[0]["original_sha256"] == sha1
        assert history[0]["amendRev"] == 2
        assert [a["rev"] for a in history[0]["amends"]] == [1, 2]
        actions = [
            (r["entity_type"], r["action"])
            for r in store.conn.execute(
                "SELECT entity_type, action FROM annotation_events ORDER BY seq"
            )
        ]
        assert actions.count(("version", "amend")) == 2


def test_amend_is_compare_and_swap_on_the_current_text():
    store, sha1 = _seeded()
    with store:
        _amend(store, V1_FIXED, expected=sha1)
        with pytest.raises(ResearchError) as error:
            _amend(store, V1_FIXED_AGAIN, expected=sha1)
        assert error.value.code == "CONFLICT"


def test_amends_are_insert_only_and_follow_the_latest_text():
    store, sha1 = _seeded()
    with store:
        done = _amend(store, V1_FIXED, expected=sha1)
        for sql in (
            "UPDATE doc_version_amends SET note='changed'",
            "DELETE FROM doc_version_amends",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store.conn.execute(sql)
        row = dict(
            doc_id="DOC-0001", version_seq=1, author_type="agent",
            created_at="2026-12-25T00:00:00", sha256=done["sha256"],
        )
        with pytest.raises(sqlite3.IntegrityError, match="latest text"):
            store.insert(
                "doc_version_amends",
                {**row, "rev": 3, "parent_sha256": done["sha256"]},
            )
        with pytest.raises(sqlite3.IntegrityError, match="latest text"):
            store.insert("doc_version_amends", {**row, "rev": 2, "parent_sha256": sha1})


def test_annotations_stay_on_the_version_and_record_the_revision():
    store, sha1 = _seeded()
    with store:
        with store.transaction():
            before = store.add_annotation(
                "DOC-0001", expected_version=sha1, body="On the first text.",
                anchor={"exact": "first line"},
            )
        done = _amend(store, V1_FIXED, expected=sha1)
        with store.transaction():
            after = store.add_annotation(
                "DOC-0001", expected_version=done["sha256"], body="On the fix.",
                anchor={"exact": "fixed"},
            )
            # The page loaded before the fix still annotates the original text.
            late = store.add_annotation(
                "DOC-0001", expected_version=sha1, body="Late, on the original.",
                anchor={"exact": "first line"},
            )
        for row, rev in ((before, 0), (after, 1), (late, 0)):
            stored = store.get("annotations", row["id"])
            assert (stored["version_seq"], stored["version_sha256"]) == (1, sha1)
            assert stored["anchor_rev"] == rev
            assert st.anchor_sha(store.conn, stored) == (
                sha1 if rev == 0 else done["sha256"]
            )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "UPDATE annotations SET anchor_rev=1 WHERE id=?", (before["id"],)
            )


def test_a_batch_stays_valid_across_amendments():
    store, sha1 = _seeded()
    with store:
        with store.transaction():
            batch = store.create_batch(
                "DOC-0001", expected_version=sha1, author_id="user"
            )
        done = _amend(store, V1_FIXED, expected=sha1)
        with store.transaction():
            ann = store.add_annotation(
                "DOC-0001", expected_version=done["sha256"], body="In the batch.",
                anchor={"exact": "fixed"}, batch_id=batch["batch_id"],
            )
            second = store.create_batch(
                "DOC-0001", expected_version=done["sha256"], author_id="user"
            )
        assert ann["batch_id"] == batch["batch_id"]
        assert second["version_sha256"] == sha1


def test_ensure_version_amends_or_appends():
    store, sha1 = _seeded()
    with store:
        with store.transaction():
            fixed = st.hashlib.sha256(V1_FIXED).hexdigest()
            done = store.ensure_version(
                "DOC-0001", sha256=fixed, text=V1_FIXED, amend=True,
                author_type="user", source="edit",
            )
        assert (done["versionSeq"], done["amendRev"], done["created"]) == (1, 1, True)
        assert done["originalSha256"] == sha1
        with store.transaction():
            same = store.ensure_version("DOC-0001", sha256=fixed, text=V1_FIXED)
        assert (same["versionSeq"], same["amendRev"], same["created"]) == (1, 1, False)
        with store.transaction():
            nxt = store.ensure_version(
                "DOC-0001", sha256=st.hashlib.sha256(V1_FIXED_AGAIN).hexdigest(),
                text=V1_FIXED_AGAIN, append=True,
            )
        assert (nxt["versionSeq"], nxt["amendRev"]) == (2, 0)
        # The new version's parent is the text people saw: the amendment.
        assert store.conn.execute(
            "SELECT parent_sha256 FROM doc_versions WHERE version_seq=2"
        ).fetchone()[0] == fixed


def test_version_choice_refusal_names_both_commands():
    error = st.version_choice_required(
        "DOC-0001", amend_command="x --amend", new_command="x --new-version"
    )
    assert error.code == "VERSION_CHOICE_REQUIRED"
    assert "--amend" in error.remediation and "--new-version" in error.remediation
    with pytest.raises(ResearchError):
        st.check_version_choice("both")


def test_migrated_copy_of_a_read_only_store_reaches_v30(tmp_path):
    path = tmp_path / "annotations.sqlite"
    legacy_store(path).close()
    with AnnotationStore.open_at_readonly(path) as copy:
        assert copy.meta_get("schema_version") == "31"


def test_ids_exports_and_backups_know_the_amend_table():
    from expnote.research import annotation_export as ax
    from expnote.research import project_ids

    assert ("doc_version_amends", "doc_id") in project_ids.ID_COLUMNS
    assert ax.SORT_KEYS["doc_version_amends"] == ("doc_id", "version_seq", "rev")
    assert st.TABLES.index("doc_version_amends") > st.TABLES.index("doc_versions")

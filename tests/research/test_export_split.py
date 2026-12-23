"""The store export: one JSONL file per document, per topic and for the project.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter

import pytest
import test_methodology_export as export_tests
from test_discussion_root import make_topic, setup_external
from test_discussions import command, publish_fixture
from writekit import registered_vault

from expnote.research import annotation_export as ax
from expnote.research.annotation_store import TABLES, AnnotationStore
from expnote.research.discussions import annotations_export_path, health
from expnote.research.registry import open_project
from expnote.research.writeback import WriteContext, journal_dir, read_audit

rich = export_tests.rich

AUTHOR = "> - Model: m\n> - Dispatcher: main\n> - Date: 2026-12-03\n> - Status: done\n"


def seeded(tmp_path):
    """A topic with two published reports and one relayed annotation."""
    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "source.md"
    for body in ("First", "Second"):
        source.write_text(f"# {body}\n\n{AUTHOR}\n## 1 A\n\n{body}.\n")
        publish_fixture(source) if body == "First" else command(
            "doc",
            "new",
            "--topic",
            "20261207_round",
            "--slug",
            "second",
            "--title",
            "Second",
            "--agent",
            "m",
            "--kind",
            "report",
            "--from",
            str(source),
            "--apply",
        )
    relay("A first question")


def relay(text):
    return command("relay", "--quote", text, "--apply")


def context():
    return open_project("mockid")


def target():
    return annotations_export_path(context())


def legacy():
    return ax.legacy_export_path(target())


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def whole():
    with AnnotationStore.open_for_preview("mockid") as store:
        return ax.export_bytes(store)


def lines(files):
    return Counter(line for data in files.values() for line in data.splitlines())


def meta(key):
    with AnnotationStore.open_for_preview("mockid") as store:
        return store.meta_get(key)


def export_events():
    return [
        r["payload"]
        for r in read_audit(WriteContext.for_project(context()))
        if r["payload"].get("address") == "annotations-export"
    ]


def journalled():
    directory = journal_dir(WriteContext.for_project(context()))
    return [p.read_bytes() for p in directory.iterdir()]


def export_warnings(result):
    return [w["message"] for w in result["warnings"] if w["code"] == "EXPORT_FAILED"]


def as_single_file_project(data=None, *, recorded=True):
    """Put the project in the state the single-file export left it in."""
    data = whole() if data is None else data
    shutil.rmtree(target())
    legacy().write_bytes(data)
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(
            "DELETE FROM meta WHERE key IN (?,?,?)",
            (ax.EXPORT_META, ax.PENDING_META, ax.LEGACY_META),
        )
        if recorded:
            store.meta_set(ax.LEGACY_META, ax.sha256_bytes(data))


# ---- what goes where ---------------------------------------------------------


def test_every_line_lands_in_exactly_one_file_with_its_owner(rich):
    with AnnotationStore.open_for_preview("mockid") as store:
        files = ax.export_files(store)
        old = ax.export_bytes(store)
        owners = ax.Owners.of_store(store)
        doc_ids = {d["doc_id"] for d in store.rows("discussion_docs")}
    assert lines(files) == Counter(old.splitlines())
    assert {name for name in files if name.startswith("docs/")} == {
        f"docs/{doc_id}.jsonl" for doc_id in doc_ids
    }
    assert "project.jsonl" in files and any(f.startswith("topics/") for f in files)
    order = {table: n for n, table in enumerate(TABLES)}
    for name, data in files.items():
        rows = [json.loads(line) for line in data.decode().split("\n") if line]
        for row in rows:
            assert owners.file_of(row) == name
            if row.get("doc_id"):
                assert name == f"docs/{row['doc_id']}.jsonl"
        ranks = [order[r["recordType"]] for r in rows]
        assert ranks == sorted(ranks)
        seqs = [r["seq"] for r in rows if r["recordType"] == "annotation_events"]
        assert seqs == sorted(seqs)


def test_owner_of_every_record_type():
    owners = ax.Owners(
        {
            "annotations": [
                {"id": "ANN-0001", "doc_id": "DOC-0001", "topic_id": "t"},
                {"id": "ANN-0002", "doc_id": None, "topic_id": "t"},
            ],
            "annotation_replies": [{"reply_id": 7, "annotation_id": "ANN-0001"}],
            "annotation_outcomes": [{"seq": 3, "annotation_id": "ANN-0002"}],
            "review_batches": [{"batch_id": "BAT-1", "doc_id": "DOC-0001"}],
            "user_decisions": [
                {"id": "DQ-0001", "topic_id": "t"},
                {"id": "DQ-0002", "topic_id": None},
            ],
            "ruling_meta": [{"target": "decision:research:1", "topic_id": "t"}],
            "glossary_terms": [
                {"id": "TERM-1", "topic_id": "t"},
                {"id": "TERM-2", "topic_id": None},
            ],
            "discussion_briefs": [{"id": "BR-1", "topic_id": "t"}],
            "discussion_diagrams": [{"diagram_id": "DIA-1", "topic_id": "t"}],
        }
    )
    doc, topic, project = "docs/DOC-0001.jsonl", "topics/t.jsonl", "project.jsonl"

    def of(table, **row):
        return owners.file_of({"recordType": table, **row})

    for table in ("discussion_docs", "doc_versions", "review_batches"):
        assert of(table, doc_id="DOC-0001") == doc
    assert of("annotations", doc_id="DOC-0001", topic_id="t") == doc
    assert of("annotations", doc_id=None, topic_id="t") == topic
    for table in (
        "annotation_replies",
        "reader_cursors",
        "annotation_reads",
        "annotation_outcomes",
    ):
        assert of(table, annotation_id="ANN-0001") == doc
        assert of(table, annotation_id="ANN-0002") == topic
    for table in ("user_confirmations", "review_flags"):
        assert of(table, target="ANN-0001") == doc
        assert of(table, target="dq:DQ-0001") == topic
        assert of(table, target="dq:DQ-0002") == project
        assert of(table, target="decision:research:1") == topic
        assert of(table, target="decision:research:9") == project
    assert of("counters", name="ann:doc:DOC-0001") == doc
    assert of("counters", name="ann:topic:t") == topic
    assert of("counters", name="doc") == project
    for table in (
        "discussion_topics",
        "discussion_rounds",
        "map_nodes",
        "map_edges",
        "map_rulings",
        "map_changes",
        "discussion_briefs",
        "decision_thread",
        "discussion_diagrams",
    ):
        assert of(table, topic_id="t") == topic
    for table in ("user_decisions", "ruling_meta", "glossary_terms"):
        assert of(table, topic_id="t") == topic
        assert of(table, topic_id=None) == project
    assert of("decision_cursors", decision_id="DQ-0001") == topic
    assert of("decision_cursors", decision_id="DQ-0002") == project
    assert of("glossary_cursors", term_id="TERM-1") == topic
    assert of("glossary_cursors", term_id="TERM-2") == project
    for table in (
        "main_decisions",
        "main_decision_members",
        "roadmap_subjects",
        "roadmap_nodes",
        "review_delegation",
    ):
        assert of(table) == project

    def event(kind, ident):
        return of("annotation_events", entity_type=kind, entity_id=ident)

    for kind, ident in (
        ("doc", "DOC-0001"),
        ("version", "DOC-0001"),
        ("annotation", "ANN-0001"),
        ("cursor", "ANN-0001"),
        ("read", "ANN-0001"),
        ("reply", "7"),
        ("batch", "BAT-1"),
        ("confirmation", "ANN-0001"),
        ("review-flag", "ANN-0001"),
    ):
        assert event(kind, ident) == doc, kind
    for kind, ident in (
        ("annotation", "ANN-0002"),
        ("outcome", "3"),
        ("topic", "t"),
        ("round", "t"),
        ("promotion", "t#2"),
        ("brief", "BR-1"),
        ("diagram", "DIA-1"),
        ("glossary", "TERM-1"),
        ("decision-request", "DQ-0001"),
        ("decision-thread", "DQ-0001"),
        ("confirmation", "dq:DQ-0001"),
        ("ruling", "decision:research:1"),
    ):
        assert event(kind, ident) == topic, kind
    for kind, ident in (
        ("glossary", "TERM-2"),
        ("roadmap", "S1"),
        ("main_decision", "MD-1"),
        ("store", "annotations"),
        ("settings", "agent_signatures"),
        ("review-delegation", "project"),
        ("annotation", "ANN-9999"),
        ("something-new", "x"),
    ):
        assert event(kind, ident) == project, kind


def test_the_sort_keys_are_the_primary_keys():
    assert set(ax.SORT_KEYS) == set(TABLES)
    with AnnotationStore.memory() as store:
        for table in TABLES:
            info = store.conn.execute(f"PRAGMA table_info({table})").fetchall()
            pk = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
            wanted = list(ax.SORT_KEYS[table])
            assert wanted[: len(pk)] == pk, table


# ---- writing -----------------------------------------------------------------


def test_writes_keep_one_file_per_owner_and_a_second_run_is_a_no_op(tmp_path):
    seeded(tmp_path)
    files = tree(target())
    assert set(files) == {
        "docs/DOC-0001.jsonl",
        "docs/DOC-0002.jsonl",
        "topics/20261207_round.jsonl",
        "project.jsonl",
    }
    assert lines(files) == Counter(whole().splitlines())
    assert not legacy().exists()
    assert set(json.loads(meta(ax.EXPORT_META))) == set(files)
    assert meta(ax.PENDING_META) is None
    before = {p: p.stat().st_mtime_ns for p in target().rglob("*.jsonl")}
    events = len(export_events())
    preview = command("export-store")["data"]
    applied = command("export-store", "--apply")["data"]
    assert preview["sha256"] == applied["sha256"]
    assert preview["files"] == applied["files"] == len(files)
    assert {p: p.stat().st_mtime_ns for p in target().rglob("*.jsonl")} == before
    assert len(export_events()) == events


def test_one_audit_event_per_sync_and_only_changed_files_are_written(tmp_path):
    seeded(tmp_path)
    before = tree(target())
    events = len(export_events())
    relay("Another question")
    (event,) = export_events()[events:]
    after = tree(target())
    changed = sorted(n for n in after if after[n] != before.get(n))
    assert changed and not any(n.startswith("docs/") for n in changed)
    assert [w.split("annotations/")[1] for w in event["written"]] == changed
    assert event["removed"] == []


# ---- restoring ---------------------------------------------------------------


def test_restore_from_the_directory_re_exports_the_same_bytes(rich):
    command("export-store", "--apply", "--force")
    files = tree(target())
    records = ax.read_export(target())
    with AnnotationStore.memory() as fresh:
        ax.restore_rows(fresh, records)
        assert ax.export_files(fresh) == files


def test_restore_store_reads_the_directory_by_default(tmp_path):
    seeded(tmp_path)
    files, data = tree(target()), whole()
    command("restore-store", "--replace", "--apply")
    assert whole() == data and tree(target()) == files


def test_a_legacy_single_file_restores_and_is_then_replaced(tmp_path):
    seeded(tmp_path)
    data = whole()
    as_single_file_project()
    result = command("restore-store", "--replace", "--apply")
    assert not export_warnings(result)
    assert whole() == data
    assert not legacy().exists()
    assert lines(tree(target())) == Counter(data.splitlines())


def test_restore_refuses_to_pick_between_two_sources(tmp_path):
    seeded(tmp_path)
    legacy().write_bytes(whole())
    error = command("restore-store", "--replace", code=2)["error"]
    assert "--from" in error["remediation"]
    for source in (target(), legacy()):
        command("restore-store", "--replace", "--from", str(source), code=4)


def test_restore_refuses_a_directory_without_export_files(tmp_path):
    seeded(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    error = command("restore-store", "--replace", "--from", str(empty), code=2)
    assert error["error"]["code"] == "EXPORT_INVALID"


def store_rows():
    with AnnotationStore.open_for_preview("mockid") as store:
        return {t: store.rows(t) for t in TABLES}


@pytest.mark.parametrize("named", [False, True])
def test_restoring_the_own_directory_refuses_missing_files(tmp_path, named):
    seeded(tmp_path)
    (target() / "docs/DOC-0002.jsonl").unlink()
    (target() / "docs/DOC-0001.jsonl").unlink()
    rows = store_rows()
    # However the directory is named.
    alias = tmp_path / "alias"
    alias.symlink_to(target(), target_is_directory=True)
    args = ["--from", str(alias)] if named else []
    for extra, code in (([], 2), (["--apply"], 2)):
        error = command("restore-store", "--replace", *args, *extra, code=code)
        error = error["error"]
        assert error["code"] == "EXPORT_INCOMPLETE" and error["remediation"]
        assert "docs/DOC-0001.jsonl, docs/DOC-0002.jsonl" in error["message"]
    assert store_rows() == rows


def test_an_unfinished_write_with_missing_files_is_not_restored(
    tmp_path, monkeypatch
):
    seeded(tmp_path)
    change_every_file("one")
    (target() / "docs/DOC-0001.jsonl").unlink()

    def put(*args):
        raise OSError("disk gone")

    with monkeypatch.context() as patch:
        patch.setattr(ax, "_put", put)
        with pytest.raises(OSError):
            sync()
    # Only the pending map still names the file the write was about to create.
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("DELETE FROM meta WHERE key=?", (ax.EXPORT_META,))
    error = command("restore-store", "--replace", code=2)["error"]
    assert error["code"] == "EXPORT_INCOMPLETE"
    assert "docs/DOC-0001.jsonl" in error["message"]


def test_replace_lists_the_documents_it_would_drop(tmp_path):
    seeded(tmp_path)
    complete = command("restore-store", "--replace", code=4)["data"]
    assert complete["droppedDocs"] == []
    copy = tmp_path / "partial"
    shutil.copytree(target(), copy)
    (copy / "docs/DOC-0002.jsonl").unlink()
    rows = store_rows()
    preview = command("restore-store", "--replace", "--from", str(copy), code=4)
    assert preview["data"]["droppedDocs"] == ["DOC-0002"]
    assert store_rows() == rows
    applied = command("restore-store", "--replace", "--from", str(copy), "--apply")
    assert applied["data"]["droppedDocs"] == ["DOC-0002"]
    assert [d["doc_id"] for d in store_rows()["discussion_docs"]] == ["DOC-0001"]


# ---- the single file of earlier versions -------------------------------------


@pytest.mark.parametrize("recorded", [True, False])
def test_the_first_write_removes_an_unedited_single_file(tmp_path, recorded):
    seeded(tmp_path)
    as_single_file_project(recorded=recorded)
    old = legacy().read_bytes()
    events = len(export_events())
    if recorded:
        # The store moves on: the file still is the last export.
        result = relay("Another question")
        assert not export_warnings(result)
    else:
        # No recorded hash: the file is the current whole store.
        command("export-store", "--apply")
    assert not legacy().exists()
    assert lines(tree(target())) == Counter(whole().splitlines())
    assert meta(ax.LEGACY_META) is None
    (event,) = export_events()[events:]
    assert any(p.endswith("annotations.jsonl") for p in event["removed"])
    assert old in journalled()


def test_an_edited_single_file_is_kept_and_reported(tmp_path):
    seeded(tmp_path)
    as_single_file_project()
    edited = legacy().read_bytes() + b"my note\n"
    legacy().write_bytes(edited)
    result = relay("Another question")
    (message,) = export_warnings(result)
    assert str(legacy()) in message
    # The new files are written; the edited file stays.
    assert legacy().read_bytes() == edited
    assert lines(tree(target())) == Counter(whole().splitlines())
    findings = [f for f in health(context()) if f[0] == "DISCUSS_EXPORT_DIVERGED"]
    assert len(findings) == 1 and str(legacy()) in findings[0][2]
    assert command("export-store", code=5)["error"]["code"] == "EXPORT_DIVERGED"
    command("export-store", "--apply", code=5)
    assert legacy().read_bytes() == edited
    command("export-store", "--apply", "--force")
    assert not legacy().exists()
    assert edited in journalled()
    command("export-store")


# ---- divergence --------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["docs/DOC-0001.jsonl", "docs/DOC-0001 (copy).jsonl", "notes.txt"]
)
def test_an_edited_or_unknown_file_blocks_the_whole_export(tmp_path, name):
    seeded(tmp_path)
    path = target() / name
    path.write_bytes(b"my own words\n")
    before = tree(target())
    result = relay("Another question")
    (message,) = export_warnings(result)
    assert name in message
    assert tree(target()) == before
    error = command("export-store", "--apply", code=5)["error"]
    assert error["code"] == "EXPORT_DIVERGED" and name in error["message"]
    assert error["remediation"].endswith("--force")
    findings = [f for f in health(context()) if f[0] == "DISCUSS_EXPORT_DIVERGED"]
    assert len(findings) == 1 and name in findings[0][2]
    command("export-store", "--apply", "--force")
    assert lines(tree(target())) == Counter(whole().splitlines())
    assert b"my own words\n" in journalled()


def test_the_reported_paths_are_sorted_and_capped(tmp_path):
    seeded(tmp_path)
    for n in range(14):
        (target() / f"x{n:02d}.txt").write_text("x")
    message = command("export-store", code=5)["error"]["message"]
    assert "x00.txt, x01.txt" in message and "x13.txt" not in message
    assert "+4 more" in message


def test_hidden_files_and_missing_files_are_not_divergence(tmp_path):
    seeded(tmp_path)
    (target() / "docs/.DOC-0001.jsonl.expnote.1.abcd1234.tmp").write_text("x")
    (target() / ".DS_Store").write_text("x")
    (target() / "project.jsonl").unlink()
    result = relay("Another question")
    assert not export_warnings(result)
    assert (target() / "project.jsonl").is_file()


def test_a_file_expnote_no_longer_writes_is_removed_only_unedited(tmp_path):
    seeded(tmp_path)
    stale = target() / "docs/DOC-9999.jsonl"

    def list_stale():
        stale.write_bytes(b"old line\n")
        with AnnotationStore.open("mockid") as store:
            known = json.loads(store.meta_get(ax.EXPORT_META))
            known["docs/DOC-9999.jsonl"] = ax.sha256_bytes(b"old line\n")
            store.meta_set(ax.EXPORT_META, json.dumps(known))

    list_stale()
    command("export-store", "--apply")
    assert not stale.exists()
    assert "docs/DOC-9999.jsonl" not in json.loads(meta(ax.EXPORT_META))
    list_stale()
    stale.write_bytes(b"edited\n")
    command("export-store", "--apply", code=5)
    assert stale.read_bytes() == b"edited\n"


def change_every_file(title):
    """A store change that rewrites all four files of `seeded`."""
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute("UPDATE discussion_docs SET title=?", (title,))
        store.conn.execute("UPDATE discussion_topics SET title=?", (title,))
        store.event("settings", "test", "set", None, {"title": title})


def sync():
    ctx = WriteContext.for_project(context())
    with AnnotationStore.open("mockid") as store:
        return ax.sync_export(store, ctx, target(), command="test sync")


@pytest.mark.parametrize("after", [0, 1, 2, 3])
def test_a_crash_between_files_recovers_without_force(tmp_path, monkeypatch, after):
    seeded(tmp_path)

    def failing():
        done = []
        real = ax._put

        def put(*args):
            if len(done) >= after:
                raise OSError("disk gone")
            done.append(1)
            real(*args)

        return put

    # Two crashes in a row, the store changing in between.
    for title in ("one", "two"):
        change_every_file(title)
        events = len(export_events())
        with monkeypatch.context() as patch:
            patch.setattr(ax, "_put", failing())
            with pytest.raises(OSError):
                sync()
        assert meta(ax.PENDING_META)
        # What was written before the crash is on the audit trail.
        written = [e["written"] for e in export_events()[events:]]
        assert [len(w) for w in written] == ([after] if after else [])
    change_every_file("three")
    sync()
    assert lines(tree(target())) == Counter(whole().splitlines())
    assert meta(ax.PENDING_META) is None
    assert not list(target().rglob("*.tmp"))


def test_a_crash_before_the_final_commit_recovers(tmp_path, monkeypatch):
    seeded(tmp_path)
    change_every_file("one")
    real = ax._write_export

    def die(*args, **kwargs):
        real(*args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(ax, "_write_export", die)
        with pytest.raises(KeyboardInterrupt):
            sync()
    change_every_file("two")
    sync()
    assert lines(tree(target())) == Counter(whole().splitlines())


def test_a_crash_during_migration_keeps_the_single_file(tmp_path, monkeypatch):
    seeded(tmp_path)
    as_single_file_project()
    old = legacy().read_bytes()
    with monkeypatch.context() as patch:
        real, done = ax._put, []

        def put(*args):
            if done:
                raise OSError("disk gone")
            done.append(1)
            real(*args)

        patch.setattr(ax, "_put", put)
        with pytest.raises(OSError):
            sync()
    assert legacy().read_bytes() == old
    sync()
    assert not legacy().exists()
    assert lines(tree(target())) == Counter(whole().splitlines())


# ---- names -------------------------------------------------------------------


@pytest.mark.parametrize(
    "names",
    [
        ["a/b"],
        ["a\\b"],
        [".."],
        ["a..b"],
        ["."],
        [""],
        ["CON"],
        ["nul.v2"],
        ["com1"],
        ["a:b"],
        ["Topic", "topic"],
    ],
)
def test_unsafe_ids_are_refused(names):
    assert ax.unsafe_names([f"topics/{n}.jsonl" for n in names])


def test_ordinary_ids_are_safe():
    assert not ax.unsafe_names(
        ["project.jsonl", "docs/DOC-0001.jsonl", "topics/20261207_round.jsonl"]
        + ["topics/主题.jsonl", "docs/topic.jsonl", "topics/Topic.jsonl"]
    )


def test_an_unsafe_id_writes_nothing_even_with_force(tmp_path):
    seeded(tmp_path)
    before = tree(target())
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("INSERT INTO counters VALUES ('ann:doc:../../out', 1)")
    result = relay("Another question")
    assert export_warnings(result)
    command("export-store", "--apply", "--force", code=5)
    assert tree(target()) == before
    assert not list(target().parent.rglob("out.jsonl"))
    assert any(f[0] == "DISCUSS_EXPORT_DIVERGED" for f in health(context()))


# ---- an external discussions root --------------------------------------------


def test_the_export_follows_an_external_root(tmp_path):
    vault, _, external = setup_external(tmp_path)
    command("root", "--set", str(external), "--apply")
    topic = make_topic(external / "toy_discussion_20261201")
    command("import", str(topic), "--apply")
    export = external / "_expnote/annotations"
    assert target() == export
    assert (export / "topics/toy_discussion_20261201.jsonl").is_file()
    assert not list(vault.rglob("annotations*"))
    assert lines(tree(export)) == Counter(whole().splitlines())


@pytest.mark.parametrize("single", [False, True])
def test_a_root_move_carries_the_export(tmp_path, single):
    _, _, external = setup_external(tmp_path)
    seeded_root = target()
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    relay("Question")
    if single:
        as_single_file_project()
    result = command("root", "--set", str(external), "--move", "--apply")
    assert not export_warnings(result)
    assert target() == external / "_expnote/annotations"
    assert not seeded_root.exists() and not legacy().exists()
    assert not seeded_root.with_name("annotations.jsonl").exists()
    assert lines(tree(target())) == Counter(whole().splitlines())
    command("root", "--clear", "--move", "--apply")
    assert target() == seeded_root
    assert not (external / "_expnote/annotations").exists()
    assert lines(tree(target())) == Counter(whole().splitlines())

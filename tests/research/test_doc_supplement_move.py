"""`methodology doc supplement-move`: a published report becomes a supplement.

All content is invented placeholder text. Fixture project id is `mockid`."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from test_batches import OTHER, TOPIC, P, World, instruction, rows, run
from writekit import audit_records, invoke

from expnote.research import (
    annotation_export,
    discuss_turn,
    discussions,
    doc_ids,
    doc_supplements,
    project_ids,
)
from expnote.research.annotation_address import resolve_annotation
from expnote.research.annotation_store import AnnotationStore, store_path

AGENT = ("--agent", "model-x")
STATIC = Path(project_ids.__file__).parent / "static"


def move(doc, parent, *extra, code=4):
    return run(
        "doc", "supplement-move", doc, "--parent", parent, *AGENT, *extra, code=code
    )


def apply(doc, parent, *extra):
    planned = move(doc, parent, *extra)["data"]["planHash"]
    return move(
        doc, parent, *extra, "--apply", "--expected-plan-hash", planned, code=0
    )


def execute(sql, *params):
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(sql, params)


def names(pattern):
    return {p.name for p in store_path("mockid").parent.glob(pattern)}


def dump():
    with AnnotationStore.open_for_preview("mockid") as store:
        return list(store.conn.iterdump())


def exports():
    from expnote.research.discussions import annotations_export_path
    from expnote.research.registry import open_project

    root = annotations_export_path(open_project("mockid"))
    return {p.stem for p in root.rglob("*") if p.is_file()}


def current(ident):
    with AnnotationStore.open_for_preview("mockid") as store:
        return doc_ids.current_id(store.conn, ident)


def counter():
    return rows("SELECT next_no FROM counters WHERE name='doc'")[0]["next_no"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """DOC-0001 has one supplement; DOC-0002 answers a batch on DOC-0001, has two
    versions, an attachment and an annotation, and is named by a brief, a batch, an
    outcome and an earlier id; DOC-0003 mentions it."""
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    world = World(tmp_path)
    extra = world.source("extra.md", "Extra.", title="Extra")
    run("doc", "supplement-add", "DOC-0001", "--version", "1", "--supplement", extra,
        *AGENT, "--apply")  # fmt: skip
    batch = world.batch("research", "Please write it up.")
    note = rows("SELECT * FROM annotations WHERE batch_id=?", batch)[0]
    made = world.new_doc("second", "Second text.", "--for-batch", batch)
    assert made["doc_id"] == "DOC-0002"
    world.publish("DOC-0002", "Second text, revised.")
    figure = tmp_path / "curve.csv"
    figure.write_text("step,value\n0,1\n")
    attached = invoke("attach", "add", "DOC-0002", str(figure), "--apply", "--json")
    assert attached.exit_code == 0, attached.output
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = store.get("discussion_docs", "DOC-0002")
        at = "2026-12-08T00:00:00+00:00"
        ids = store.reserve_annotation("doc", "DOC-0002")
        store.insert(
            "annotations",
            dict(
                **ids, doc_id="DOC-0002", version_seq=2, topic_id=TOPIC, target="doc",
                version_sha256=doc["current_sha256"], kind="comment", body="A remark.",
                visibility="published", status="open", anchor_json="{}",
                author_type="user", author_id="user", created_at=at, updated_at=at,
                published_at=at,
            ),
        )  # fmt: skip
        store.insert(
            "annotation_outcomes",
            dict(
                annotation_id=note["id"], kind="revised", note="",
                target_json='{"docId": "DOC-0002", "versionSeq": 2}',
                actor="agent:model-x", created_at=at,
            ),
        )  # fmt: skip
        store.insert(
            "discussion_briefs",
            dict(
                number=1, id="BR-0001", topic_id=TOPIC, round_no=1,
                body="DOC-0002 is ready; read DOC-0002/ANN-1.", author_model="model-x",
                author_reader="agent:model-x", documents_json=json.dumps(
                    [{"docId": "DOC-0002", "title": "Second", "versionSeq": 2,
                      "path": doc["file_key"], "kind": "report", "label": "03"}]
                ),
                open_decisions_json="[]", to_confirm_json="[]", created_at=at,
                event_seq=1,
            ),
        )  # fmt: skip
        store.conn.executemany(
            "INSERT INTO doc_id_aliases VALUES(?,?,?)",
            [
                ("DOC-0091", "DOC-0002", "2026-12-01T00:00:00+00:00"),
                # Another document had the number, and was replaced "later".
                ("DOC-0002", "DOC-0001", "2099-01-01T00:00:00+00:00"),
            ],
        )
    assert world.new_doc("third", "See [[DOC-0002]].")["doc_id"] == "DOC-0003"
    world.batch_id, world.note_id = batch, note["id"]
    return world


# ---- the dry run --------------------------------------------------------------------


def test_the_dry_run_says_everything_and_writes_nothing(world):
    before, files = dump(), names("*.bak")
    dry = move("DOC-0002", "DOC-0001")
    data = dry["data"]
    assert move("doc-2", "DOC-0001") == dry  # deterministic
    assert dump() == before and names("*.bak") == files
    assert data["applied"] is False and data["problems"] == []
    assert (data["newId"], data["address"], data["slot"]) == (
        "DOC-0001-S02", "DOC-0001/S02", "S02"
    )  # fmt: skip
    assert (data["parent"], data["parentVersion"]) == ("DOC-0001", 1)
    assert data["counter"] == {"name": "doc", "before": 4, "after": 4}
    changed = {(r["table"], r["column"]): r["rows"] for r in data["rewrites"]}
    assert changed[("discussion_docs", "doc_id")] == 1
    assert changed[("doc_versions", "doc_id")] == 2
    assert changed[("annotations", "scope_id")] == 1
    assert changed[("doc_attachments", "doc_id")] == 1
    assert changed[("batch_instructions", "delivered_doc")] == 1
    assert changed[("annotation_outcomes", "target_json")] >= 1
    assert changed[("discussion_briefs", "documents_json")] == 1
    assert changed[("counters", "name")] == 1
    assert {a["oldId"]: a["leadsTo"] for a in data["aliases"]} == {
        "DOC-0002": "DOC-0001-S02", "DOC-0091": "DOC-0001-S02"
    }  # fmt: skip
    assert data["otherAliases"] == [{"oldId": "DOC-0002", "newId": "DOC-0001"}]
    said = {(m["table"], m["column"], m["key"]): m["count"] for m in data["mentions"]}
    assert said[("discussion_briefs", "body", "1")] == 2
    assert said[("doc_versions", "text", "DOC-0003 v1")] == 1
    assert "warnings" not in dry or not dry["warnings"]

    plain = invoke(
        "methodology", "doc", "supplement-move", "DOC-0002", "--parent", "DOC-0001",
        *AGENT,
    )  # fmt: skip
    assert plain.exit_code == 4
    for part in (
        "DOC-0001/S02, stored as DOC-0001-S02", "slot S02 of DOC-0001 version 1",
        "batch_instructions.delivered_doc: 1", "counter doc: 4 -> 4",
        "discussion_briefs.body 1 x2", data["planHash"], data["confirmCommand"],
    ):  # fmt: skip
        assert part in plain.stdout, part


def test_the_rows_of_the_dry_run_are_the_rows_that_change(world, monkeypatch):
    """`rewrites` counts what `project_ids.rewrite` does."""
    data = move("DOC-0002", "DOC-0001")["data"]
    with AnnotationStore.open_for_preview("mockid") as store:
        tables = {
            t: [
                dict(r)
                for r in store.conn.execute(f"SELECT * FROM {t} ORDER BY rowid")
            ]
            for t, _ in project_ids.ID_COLUMNS + project_ids.JSON_COLUMNS
        }
    apply("DOC-0002", "DOC-0001")
    for table, was in tables.items():
        now = rows(f"SELECT * FROM {table} ORDER BY rowid")
        changed = {}
        for a, b in zip(was, now, strict=False):
            for column in a:
                if a[column] != b[column]:
                    changed[column] = changed.get(column, 0) + 1
        assert changed == {
            r["column"]: r["rows"] for r in data["rewrites"] if r["table"] == table
        }, table


def test_apply_needs_the_hash_of_the_current_plan(world):
    dry = move("DOC-0002", "DOC-0001")["data"]["planHash"]
    before = dump()
    refused = move("DOC-0002", "DOC-0001", "--apply", code=2)
    assert refused["error"]["code"] == "USAGE_MISSING_OPTION"
    assert dump() == before
    world.publish("DOC-0001", "A new version of the parent.", "--force-unread")
    before = dump()
    stale = ("--apply", "--expected-plan-hash", dry)
    assert move("DOC-0002", "DOC-0001", *stale, code=5)["error"]["code"] == "CONFLICT"
    # The plan of one mode is not the plan of the other.
    run("doc", "supplement-move", "DOC-0003", "--parent", "DOC-0001", *AGENT, code=4)
    kept = move("DOC-0003", "DOC-0001")["data"]["planHash"]
    move("DOC-0003", "DOC-0001", "--release-number", "--apply",
         "--expected-plan-hash", kept, code=5)  # fmt: skip
    assert dump() == before and not names("*.ids-*.bak")


# ---- applied ------------------------------------------------------------------------


def test_everything_that_named_the_report_follows_it(world):
    history = rows("SELECT * FROM annotation_events ORDER BY seq")
    was = rows("SELECT * FROM discussion_docs WHERE doc_id='DOC-0002'")[0]
    versions = rows("SELECT * FROM doc_versions WHERE doc_id='DOC-0002'")
    before = world.page("DOC-0002")
    assert "DOC-0002" in exports()
    done = apply("DOC-0002", "DOC-0001")["data"]
    new = "DOC-0001-S02"
    assert done["applied"] and Path(done["backup"]).is_file()

    # Only the id is another one.
    now = rows("SELECT * FROM discussion_docs WHERE doc_id=?", new)[0]
    assert now == {**was, "doc_id": new}
    assert rows("SELECT * FROM doc_versions WHERE doc_id=?", new) == [
        {**v, "doc_id": new} for v in versions
    ]
    kept = ("seq", "at", "actor", "action", "before", "after")
    after = rows("SELECT * FROM annotation_events ORDER BY seq")
    assert [[r[k] for k in kept] for r in after[: len(history)]] == [
        [r[k] for k in kept] for r in history
    ]
    (event,) = after[len(history) :]
    assert (event["entity_id"], event["action"]) == (new, "supplement-move")
    assert event["actor"] == "agent:model-x"
    assert "methodology doc supplement-move" in {
        r["payload"].get("command") for r in audit_records()
    }

    # Every spelling, in the commands and in the web routes.
    for ident in ("DOC-0002", "doc-2", "DOC-0091", "DOC-0001/S02", new):
        assert current(ident) == new
        shown = run("doc", "show", ident, "--annotations")["data"]
        assert shown["doc_id"] == new and "Second text, revised." in shown["markdown"]
        page = world.client.get(f"{P}/docs/{ident.replace('/', '-')}")
        assert page.status_code == 200, page.text
        page = page.json()["data"]
        assert page["doc_id"] == new
        assert page["sha256"] == before["sha256"]
        assert [v["version_seq"] for v in page["versions"]] == [
            v["version_seq"] for v in before["versions"]
        ]
    old_text = run("doc", "show", new, "--version", "1")["data"]["text"]
    assert "Second text." in old_text

    # References.
    assert instruction(world.batch_id)["delivered_doc"] == new
    assert new in [
        json.loads(r["target_json"])["docId"]
        for r in rows("SELECT target_json FROM annotation_outcomes WHERE "
                      "annotation_id=?", world.note_id)
    ]  # fmt: skip
    (brief,) = rows("SELECT * FROM discussion_briefs")
    assert json.loads(brief["documents_json"])[0]["docId"] == new
    assert brief["body"] == "DOC-0002 is ready; read DOC-0002/ANN-1."

    # Annotations and attachments.
    with AnnotationStore.open_for_preview("mockid") as store:
        for ref in ("DOC-0002/ANN-1", f"{new}/ANN-1", "DOC-0001/S02/ANN-1"):
            row = resolve_annotation(store, ref)
            assert (row["body"], row["scope_id"]) == ("A remark.", new)
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
    for ident in ("DOC-0002", "DOC-0001/S02"):
        listed = json.loads(invoke("attach", "list", ident, "--json").stdout)["data"]
        assert [a["name"] for a in listed["attachments"]] == ["curve.csv"]

    # The export file of the document has its new name.
    assert new in exports() and "DOC-0002" not in exports()
    assert not run("doc", "show", "DOC-0001", "--annotations")["warnings"]


def test_it_is_listed_as_a_supplement_published_with_the_parent(world):
    apply("DOC-0002", "DOC-0001")
    data = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    docs = {d["doc_id"]: d for d in data["docs"]}
    first, second = docs["DOC-0001"]["supplements"]
    assert second == {
        "slot": "S02", "address": "DOC-0001/S02", "docId": "DOC-0001-S02",
        "versionSeq": 2, "title": "Second", "owned": True,
    }  # fmt: skip
    assert first["docId"] == "DOC-0001-S01" and set(first) == set(second)
    (parent,) = docs["DOC-0001-S02"]["supplementParents"]
    assert (parent["docId"], parent["owned"]) == ("DOC-0001", True)
    # Its first version was published on its own; it is history of the supplement.
    shown = [d["doc_id"] for r in data["rounds"] for d in r["docs"]]
    assert shown == ["DOC-0001", "DOC-0003"]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    script = (
        "import {installDom} from './dom_shim.mjs'; installDom();"
        "const {visibleTopicDocs} = await import('/research/doc-supplements.js');"
        "const docs = JSON.parse(process.argv[1]);"
        "console.log(JSON.stringify(visibleTopicDocs(docs).map(d => d.doc_id)));"
    )
    out = subprocess.run(
        [node, "--import", "./register.mjs", "--input-type=module", "-e", script,
         json.dumps(data["docs"])],
        capture_output=True, text=True, cwd=Path(__file__).parent / "js",
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    assert sorted(json.loads(out.stdout)) == ["DOC-0001", "DOC-0003"]


def round_docs(world):
    data = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    return [[d["doc_id"] for d in r["docs"]] for r in data["rounds"]]


def test_a_moved_report_leaves_the_round_lists(world):
    assert round_docs(world) == [["DOC-0001", "DOC-0002", "DOC-0003"]]
    apply("DOC-0003", "DOC-0001")  # one version
    assert round_docs(world) == [["DOC-0001", "DOC-0002"]]
    # Published in another round than the version of the parent that holds it.
    execute(
        "INSERT INTO discussion_rounds(topic_id, round_no, mode, status, opened_by, "
        "opened_at) VALUES(?, 2, 'documents', 'closed', 'user', '2026-12-09')", TOPIC
    )  # fmt: skip
    with AnnotationStore.open("mockid") as store:
        for (name,) in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='doc_versions'"
        ).fetchall():
            store.conn.execute(f'DROP TRIGGER "{name}"')
        for table in ("discussion_docs", "doc_versions"):
            store.conn.execute(
                f"UPDATE {table} SET round_no=2 WHERE doc_id='DOC-0001-S02'"
            )
    assert sorted(round_docs(world)) == [[], ["DOC-0001", "DOC-0002"]]
    # A version published past the slot is a document of its round again.
    world.publish("DOC-0001-S02", "Third text, on its own.")
    assert "DOC-0001-S02" in [doc for docs in round_docs(world) for doc in docs]


def published():
    """The documents `turn check` wants a brief for, and those a brief would list."""
    found = invoke("methodology", "turn", "check", "--topic", TOPIC, "--json")
    items = [
        text
        for f in json.loads(found.stdout)["data"]["findings"]
        if f["code"] == "NO_BRIEF_SINCE_USER_ACTIVITY"
        for text in f["items"]
    ]
    wanted = {t.split()[1] for t in items if t.startswith("published ")}
    with AnnotationStore.open_for_preview("mockid") as store:
        listed = discuss_turn._docs_published_since(store, TOPIC, 1)
    assert wanted == {d["docId"] for d in listed}
    return wanted


def test_turn_check_names_the_moved_report(world):
    before = published()
    assert "DOC-0003" in before
    apply("DOC-0003", "DOC-0001")
    assert published() == before - {"DOC-0003"} | {"DOC-0001-S02"}


def test_a_parent_with_supplements_that_have_numbers_of_their_own(world):
    """Earlier versions gave each supplement a DOC number, which it keeps."""
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc_supplements.bind(
            store, "DOC-0002", 2,
            [{"slot": "S01", "docId": "DOC-0003", "versionSeq": 1, "owned": True}],
        )  # fmt: skip
    assert world.new_doc("fourth", "Fourth.")["doc_id"] == "DOC-0004"
    assert apply("DOC-0004", "DOC-0002")["data"]["newId"] == "DOC-0002-S02"
    listed = run("doc", "show", "DOC-0002", "--annotations")["data"]["supplements"]
    assert [(s["address"], s["docId"]) for s in listed] == [
        ("DOC-0002/S01", "DOC-0003"), ("DOC-0002/S02", "DOC-0002-S02")
    ]  # fmt: skip
    assert round_docs(world) == [["DOC-0001", "DOC-0002"]]


def pin(parent, version, slot, child, child_version=1):
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc_supplements.bind(
            store, parent, version,
            [{"slot": slot, "docId": child, "versionSeq": child_version,
              "owned": False}],
        )  # fmt: skip


def settle(address):
    """The user is done with the remark, which would hold a new version up."""
    with AnnotationStore.open("mockid") as store, store.transaction():
        note = resolve_annotation(store, address)
        store.status(
            note["id"], expected_version=note["version"], status="settled",
            status_by="user",
        )  # fmt: skip


def slots(child):
    return [
        (r["parent_doc_id"], r["parent_version_seq"], r["slot_no"], r["owned"],
         r["child_version_seq"])
        for r in rows(
            "SELECT * FROM doc_supplements WHERE child_doc_id=? "
            "ORDER BY parent_doc_id, parent_version_seq, slot_no", child,
        )
    ]  # fmt: skip


def test_a_document_the_parent_already_cites_keeps_its_slot(world):
    """Cited by both versions of the parent, in another slot each time."""
    pin("DOC-0002", 1, "S01", "DOC-0003")
    pin("DOC-0002", 2, "S04", "DOC-0003")
    data = move("DOC-0003", "DOC-0002")["data"]
    assert (data["slot"], data["newId"]) == ("S04", "DOC-0002-S04")
    assert data["problems"] == []
    assert {r["table"] for r in data["rowsAdded"]} == {"doc_id_aliases"}
    assert {"table": "doc_supplements", "column": "owned", "rows": 2} in data[
        "rewrites"
    ]
    assert slots("DOC-0003") == [("DOC-0002", 1, 1, 0, 1), ("DOC-0002", 2, 4, 0, 1)]

    apply("DOC-0003", "DOC-0002")
    assert slots("DOC-0002-S04") == [
        ("DOC-0002", 1, 1, 1, 1), ("DOC-0002", 2, 4, 1, 1)
    ]  # fmt: skip
    for ident in ("DOC-0003", "DOC-0002/S04", "DOC-0002/S01"):
        assert current(ident) == "DOC-0002-S04", ident
    assert round_docs(world) == [["DOC-0001", "DOC-0002"]]
    refused("DOC-0002/S04", "DOC-0001", "already-supplement")


def test_a_citation_by_another_document_stays_a_citation(world):
    pin("DOC-0002", 2, "S01", "DOC-0003")
    data = apply("DOC-0003", "DOC-0001")["data"]
    assert data["newId"] == "DOC-0001-S02"
    assert slots("DOC-0001-S02") == [
        ("DOC-0001", 1, 2, 1, 1), ("DOC-0002", 2, 1, 0, 1)
    ]  # fmt: skip


def test_a_document_only_an_earlier_version_cites_takes_the_next_slot(world):
    pin("DOC-0002", 1, "S01", "DOC-0003")
    assert apply("DOC-0003", "DOC-0002")["data"]["newId"] == "DOC-0002-S02"
    assert slots("DOC-0002-S02") == [
        ("DOC-0002", 1, 1, 1, 1), ("DOC-0002", 2, 2, 1, 1)
    ]  # fmt: skip


def test_a_slot_that_holds_an_older_version_stays_on_it_and_says_so(world):
    world.publish("DOC-0003", "Third text, revised.")
    pin("DOC-0002", 2, "S01", "DOC-0003", 1)
    done = apply("DOC-0003", "DOC-0002")
    assert done["data"]["versionSeq"] == 1
    assert [w["code"] for w in done["warnings"]] == ["SLOT_HOLDS_OLDER_VERSION"]
    assert slots("DOC-0002-S01") == [("DOC-0002", 2, 1, 1, 1)]
    # What the warning advises.
    entry = "{slot: S01, doc: DOC-0002/S01, version: 2}"
    assert entry in done["warnings"][0]["message"]
    settle("DOC-0002/ANN-1")
    manifest = world.scratch / "newer.yaml"
    manifest.write_text(f"supplements:\n  - {entry}\n")
    run("doc", "publish", "--new-version", "DOC-0002", "--from",
        world.source("p3.md", "Parent 3."), "--supplements-manifest", str(manifest),
        *AGENT, "--force-unread", "--apply")  # fmt: skip
    assert slots("DOC-0002-S01")[-1] == ("DOC-0002", 3, 1, 1, 2)


def test_the_backup_is_the_store_before_the_move(world):
    before = dump()
    planned = move("DOC-0002", "DOC-0001")["data"]["planHash"]
    done = invoke(
        "methodology", "doc", "supplement-move", "DOC-0002", "--parent", "DOC-0001",
        *AGENT, "--apply", "--expected-plan-hash", planned,
    )  # fmt: skip
    assert done.exit_code == 0, done.output
    (backup,) = store_path("mockid").parent.glob("*.ids-*.bak")
    with contextlib.closing(sqlite3.connect(backup)) as conn:
        assert list(conn.iterdump()) == before
    # The printed steps bring it back.
    store = store_path("mockid")
    for part in (str(backup), f"{store}-wal", f"{store}-shm", "stop the web server"):
        assert part in done.stdout
    for suffix in ("-wal", "-shm"):
        Path(f"{store}{suffix}").unlink(missing_ok=True)
    shutil.copyfile(backup, store)
    assert dump() == before and current("DOC-0002") == "DOC-0002"


def test_another_writer_keeps_it_out(world, monkeypatch):
    from expnote.research import writeback
    from expnote.research.registry import open_project

    planned = move("DOC-0002", "DOC-0001")["data"]["planHash"]
    args = ("--apply", "--expected-plan-hash", planned)
    before = dump()
    monkeypatch.setattr(writeback, "LOCK_TIMEOUT_SECONDS", 0.1)
    ctx = writeback.WriteContext.for_project(open_project("mockid"), actor="cli")
    with writeback.write_lock(ctx):
        error = move("DOC-0002", "DOC-0001", *args, code=6)["error"]
    assert error["code"] == "ENV_WRITE_LOCKED" and dump() == before
    move("DOC-0002", "DOC-0001", *args, code=0)


@pytest.mark.parametrize(
    "where", ["sync_export", "sync_feedback_export", "sync_records_export"]
)
def test_a_locked_store_after_the_commit_is_a_warning(world, monkeypatch, where):
    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    module = annotation_export if where == "sync_export" else discussions
    monkeypatch.setattr(module, where, locked)
    done = apply("DOC-0002", "DOC-0001")
    assert done["data"]["applied"] and current("DOC-0002") == "DOC-0001-S02"
    assert [w["code"] for w in done["warnings"]] == ["EXPORT_FAILED"]
    assert "database is locked" in done["warnings"][0]["message"]
    # Every other write of a discussion goes the same way.
    text = world.source("next.md", "Fourth.")
    made = run("doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "fourth",
               "--title", "Fourth", "--from", text, *AGENT, "--apply")  # fmt: skip
    assert "EXPORT_FAILED" in {w["code"] for w in made["warnings"]}


def test_the_parent_inherits_and_revises_the_moved_document(world):
    apply("DOC-0002", "DOC-0001")
    force = ("--force-unread",)
    world.publish("DOC-0001", "Parent, second version.", *force)
    listed = run("doc", "show", "DOC-0001", "--annotations")["data"]["supplements"]
    assert [(s["docId"], s["versionSeq"]) for s in listed] == [
        ("DOC-0001-S01", 1), ("DOC-0001-S02", 2)
    ]  # fmt: skip
    settle("DOC-0001/S02/ANN-1")
    revised = world.source("second-v3.md", "Second text, third version.")
    added = world.source("later.md", "Later.", title="Later")
    done = run(
        "doc", "publish", "--new-version",
        "DOC-0001", "--from", world.source("p3.md", "Parent 3."),
        "--supplement", f"S02={revised}", "--supplement", added, *AGENT, *force,
        "--apply",
    )["data"]  # fmt: skip
    assert [(s["docId"], s["versionSeq"]) for s in done["supplements"]] == [
        ("DOC-0001-S01", 1), ("DOC-0001-S02", 3), ("DOC-0001-S03", 1)
    ]  # fmt: skip
    assert "third version" in run("doc", "show", "DOC-0002")["data"]["text"]
    # What the parent's first version bound stays what it was.
    old = run("doc", "show", "DOC-0001/S02", "--version", "1", "--annotations")["data"]
    assert "Second text, revised." in old["markdown"]


def test_an_export_from_before_the_move_keeps_the_new_id(world):
    with AnnotationStore.open_for_preview("mockid") as store:
        exported = annotation_export.parse_export(annotation_export.export_bytes(store))
    apply("DOC-0002", "DOC-0001")
    with AnnotationStore.open_for_preview("mockid") as store:
        read = annotation_export._apply_replaced_ids(store, exported)
        ids = {r["doc_id"] for r in store.rows("discussion_docs")}
        aliases = store.rows("doc_id_aliases")
    assert {r["doc_id"] for r in read["discussion_docs"]} == ids

    # DOC-0091, replaced before, was exported with the id the move replaced.
    def pairs(found):
        return sorted((r["old_id"], r["new_id"]) for r in found)

    assert pairs(read["doc_id_aliases"]) == pairs(aliases)


# ---- the counter --------------------------------------------------------------------


def test_the_number_is_not_used_again(world):
    done = apply("DOC-0003", "DOC-0001")
    assert done["data"]["counter"]["after"] == counter() == 4
    assert world.new_doc("fourth", "Fourth.")["doc_id"] == "DOC-0004"
    assert current("DOC-0003") == "DOC-0001-S02"


def test_a_missing_counter_does_not_give_the_number_away(world):
    """Imported documents are counted by their own numbers until one is created."""
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("DROP TRIGGER counters_no_delete")
        store.conn.execute("DELETE FROM counters WHERE name='doc'")
    apply("DOC-0003", "DOC-0001")
    assert world.new_doc("fourth", "Fourth.")["doc_id"] == "DOC-0004"


def test_a_released_number_names_the_next_report(world):
    world.new_doc("fourth", "As DOC-0003 says.")
    refused = move("DOC-0003", "DOC-0001", "--release-number", code=2)["error"]
    assert refused["details"]["reason"] == "number-not-last"
    dry = move("DOC-0004", "DOC-0001", "--release-number")
    assert dry["data"]["counter"] == {"name": "doc", "before": 5, "after": 4}
    assert [w["code"] for w in dry["warnings"]] == ["NUMBER_RELEASED"]
    assert "no longer leads to DOC-0001/S02" in dry["warnings"][0]["message"]
    done = apply("DOC-0004", "DOC-0001", "--release-number")
    assert [w["code"] for w in done["warnings"]] == ["NUMBER_RELEASED"]
    assert counter() == 4 and current("DOC-0004") == "DOC-0001-S02"
    assert world.new_doc("fifth", "Fifth.")["doc_id"] == "DOC-0004"
    assert current("DOC-0004") == "DOC-0004"
    assert world.page("DOC-0004")["title"] == "Fifth"
    assert current("DOC-0001/S02") == "DOC-0001-S02"
    # The second document with the number moves too: the id leads to the last one.
    apply("DOC-0004", "DOC-0001")
    assert current("DOC-0004") == "DOC-0001-S03"


def test_a_number_kept_by_an_earlier_move_is_not_released_with_a_lower_one(world):
    apply("DOC-0003", "DOC-0001")
    refused = move("DOC-0002", "DOC-0001", "--release-number", code=2)["error"]
    assert "DOC-0003" in refused["message"]


def project_ids_apply(*args):
    dry = json.loads(invoke("project", "ids", "mockid", *args, "--json").stdout)["data"]
    done = invoke("project", "ids", "mockid", *args, "--apply", "--expected-plan-hash",
                  dry["planHash"], "--json")  # fmt: skip
    assert done.exit_code == 0, done.output
    return json.loads(done.stdout)["data"]


def test_project_ids_does_not_give_a_kept_number_away(world):
    apply("DOC-0003", "DOC-0001")
    execute("UPDATE counters SET next_no=6 WHERE name='doc'")
    assert world.new_doc("sixth", "Sixth.")["doc_id"] == "DOC-0006"
    assert world.new_doc("seventh", "Seventh.")["doc_id"] == "DOC-0007"
    apply("DOC-0007", "DOC-0001")
    assert "DOC-0006" in published()
    data = project_ids_apply("--compact-from", "DOC-0003")
    said = data["summary"]["methodologyDocuments"]
    assert said["firstFree"] == "DOC-0004"
    assert [(d["oldId"], d["newId"]) for d in said["documents"]] == [
        ("DOC-0006", "DOC-0004")
    ]
    assert "DOC-0004" in published() and "DOC-0006" not in published()
    assert counter() == 8
    assert current("DOC-0003") == "DOC-0001-S02"
    assert current("DOC-0007") == "DOC-0001-S03"


def test_which_numbers_are_kept(world):
    def kept():
        with AnnotationStore.open_for_preview("mockid") as store:
            return project_ids.kept_numbers(store.conn)

    apply("DOC-0003", "DOC-0001", "--release-number")
    assert kept() == set()
    apply("DOC-0002", "DOC-0001")
    assert kept() == {2}
    # An event of the first version of the command does not say; it kept the number.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.event("doc", "DOC-0001-S09", "supplement-move", {"docId": "DOC-0009"},
                    {"docId": "DOC-0001-S09"})  # fmt: skip
    assert kept() == {2, 9}


# ---- refusals -----------------------------------------------------------------------


def refused(doc, parent, reason):
    before = dump()
    for extra in ((), ("--apply", "--expected-plan-hash", "0" * 64)):
        error = move(doc, parent, *extra, code=2)["error"]
        assert error["code"] == "DOC_SUPPLEMENT_INVALID"
        assert error["details"]["reason"] == reason and error["remediation"]
    assert dump() == before


def test_what_cannot_become_a_supplement_is_refused(world):
    run("topic", "new", OTHER, "--title", "Elsewhere", "--apply")
    aside = world.source("s.md", "Aside.")
    run("doc", "new", "--topic", TOPIC, "--kind", "note", "--slug", "aside", "--title",
        "Aside", "--from", aside, *AGENT, "--apply")  # fmt: skip
    assert world.new_doc("far", "Far away.", topic=OTHER)["doc_id"] == "DOC-0005"
    pin = world.scratch / "pin.yaml"
    pin.write_text("supplements:\n  - {doc: DOC-0003, version: 1}\n")
    page = run("doc", "supplement-add", "DOC-0002", "--version", "1",
               "--supplements-manifest", str(pin), *AGENT, "--apply")  # fmt: skip
    assert page["data"]["added"][0]["owned"] is False

    refused("DOC-0002", "doc-2", "same-document")
    refused("DOC-0001/S01", "DOC-0002", "already-supplement")
    refused("DOC-0002", "DOC-0001", "has-supplements")
    move("DOC-0004", "DOC-0001", code=4)  # what was a note is a document too
    refused("DOC-0005", "DOC-0001/S01", "parent-is-supplement")
    refused("DOC-0005", "DOC-0001", "another-topic")
    # A document that is only cited by another one is still a parent.
    move("DOC-0002", "DOC-0003", code=2)
    assert world.new_doc("sixth", "Sixth.")["doc_id"] == "DOC-0006"
    move("DOC-0006", "DOC-0003", code=4)
    for pair in (("DOC-0999", "DOC-0001"), ("DOC-0006", "DOC-0999")):
        assert move(*pair, code=3)["error"]["code"] == "ADDRESS_NOT_FOUND"


def test_a_project_page_is_neither_moved_nor_a_parent(world):
    made = invoke("new", "plan", "--id", "PLAN-900", "--title", "Plan", "--apply",
                  "--json")  # fmt: skip
    assert made.exit_code == 0, made.output
    recorded = invoke("methodology", "doc", "record", "PLAN-900", "--apply", "--json")
    assert recorded.exit_code == 0, recorded.output
    plan = rows("SELECT * FROM discussion_docs WHERE doc_kind='plan'")[-1]["doc_id"]
    refused(plan, "DOC-0001", "not-methodology")
    refused("DOC-0003", plan, "parent-not-methodology")


def test_a_document_without_a_version_is_refused(world):
    execute("UPDATE discussion_docs SET current_version_seq=0 WHERE doc_id='DOC-0001'")
    refused("DOC-0003", "DOC-0001", "no-version")


def test_a_second_run_is_refused(world):
    planned = move("DOC-0002", "DOC-0001")["data"]["planHash"]
    args = ("--apply", "--expected-plan-hash", planned)
    move("DOC-0002", "DOC-0001", *args, code=0)
    before = dump()
    error = move("DOC-0002", "DOC-0001", *args, code=2)["error"]
    assert error["details"]["reason"] == "already-supplement"
    assert "DOC-0001/S02" in error["message"] and dump() == before


@pytest.mark.parametrize("way", ["problem", "sqlite", "crash"])
def test_a_failure_rolls_everything_back(world, monkeypatch, way):
    planned = move("DOC-0002", "DOC-0001")["data"]["planHash"]
    before, files = dump(), exports()
    real = project_ids.rewrite

    def broken(store, plan, at):
        problems = real(store, plan, at)
        if way == "sqlite":
            store.conn.execute("INSERT INTO no_such_table VALUES(1)")
        if way == "crash":
            raise RuntimeError("stopped")
        return [*problems, "a problem"]

    monkeypatch.setattr(project_ids, "rewrite", broken)
    result = invoke(
        "methodology", "doc", "supplement-move", "DOC-0002", "--parent", "DOC-0001",
        *AGENT, "--apply", "--expected-plan-hash", planned, "--json",
    )  # fmt: skip
    assert result.exit_code == (1 if way == "crash" else 5), result.output
    if way != "crash":
        assert json.loads(result.stdout)["error"]["code"] == "IDS_NOT_CONSISTENT"
    assert dump() == before and exports() == files
    monkeypatch.setattr(project_ids, "rewrite", real)
    apply("DOC-0002", "DOC-0001")

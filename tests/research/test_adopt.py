"""`methodology adopt` (10.3) and the archive (3.15): the old records become
read-only archive records, every old id resolves, the old commands, respond
keys and page endpoints are retired, and the methodology rulings of
`decisions.sqlite` are frozen while execution decisions stay writable.

The store holds two invented topics; every id, title and sentence here is
placeholder text.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from readkit import invoke
from test_discussion_v3 import AUTHOR, imported, web, write
from test_discussions import command
from writekit import run

from expnote.research import methodology_adopt as adopt
from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)
from expnote.research.decision_store import DecisionStore, read_store
from expnote.research.decision_store import store_path as decisions_path
from expnote.research.errors import ResearchError
from expnote.research.writeback import project_state_dir

AGENT = "test-model"
WORDS = "Switch this project to the new model; the old rulings become archive."
MAP_TOPIC = "toy"
LAYER = "\u7814\u7a76"  # the profile fixture's research layer
OTHER_TOPIC = "20261207_placeholder"

DECISION_FILE = "decisions: [{question: 'Which placeholder?', options: "
DECISION_FILE += "[{label: a, description: 'First placeholder.'}, "
DECISION_FILE += "{label: b, description: 'Second placeholder.'}]}]\n"

ROADMAP = (
    "subjects:\n  - add: {ref: a, title: Placeholder objective}\n"
    "nodes:\n  - add: {ref: r1, subject: a, kind: claim, statement: Placeholder one}\n"
    "  - add: {ref: r2, subject: a, kind: risk, statement: Placeholder step two}\n"
)


def m(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def rows(sql, *params):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def scalar(sql, *params):
    found = rows(sql, *params)
    return found[0][list(found[0])[0]] if found else None


OLD_TABLES = (
    "annotations",
    "annotation_replies",
    "user_decisions",
    "ruling_meta",
    "decision_thread",
    "main_decisions",
    "main_decision_members",
    "map_nodes",
    "map_edges",
    "map_rulings",
    "map_changes",
    "roadmap_subjects",
    "roadmap_nodes",
    "discussion_briefs",
    "review_batches",
    "discussion_topics",
    "discussion_docs",
)


def old_counts():
    return {t: scalar(f"SELECT count(*) FROM {t}") for t in OLD_TABLES}


def decision_counts():
    with read_store("mockid") as decisions:
        return {scope: len(decisions.rows(scope)) for scope in decisions._scopes(None)}


def world(tmp_path):
    """Two topics with the rows of the old model adoption archives.

    Documents and one published annotation come from `import`; the rest is
    written the way the old commands write it, plus the drafts, the batch and
    the hole a hand-deleted row leaves.
    """
    imported(tmp_path)
    command("topic", "new", OTHER_TOPIC, "--title", "Other placeholder", "--apply")
    _publish(OTHER_TOPIC, "reports/01_other.md")
    roadmap = _yaml(tmp_path, "roadmap.yaml", ROADMAP)
    command("roadmap", "apply", str(roadmap), "--apply")
    command(
        "decision", "add", str(_yaml(tmp_path, "decisions.yaml", DECISION_FILE)),
        "--topic", OTHER_TOPIC, "--apply",
    )  # fmt: skip
    ruling = command(
        "ruling", "add", "--title", "Placeholder ruling", "--decided",
        "Use the placeholder.", "--quote", "use the placeholder", "--topic", MAP_TOPIC,
        "--apply",
    )["data"]["ruling"]  # fmt: skip
    command(
        "main", "create", "--subject", "L1", "--date", "2026-12-02", "--statement",
        "Placeholder summary of the ruling.", "--member", ruling["id"], "--apply",
    )  # fmt: skip
    made = run(
        "decision", "new", "--layer", LAYER, "--title", "Placeholder execution",
        "--decided", "Run the placeholder.", "--reason", "invented", "--targets",
        "project", "--apply",
    )  # fmt: skip
    assert made["_exit"] == 0, made
    with AnnotationStore.open("mockid") as store, store.transaction():
        docs = {d["topic_id"]: d for d in store.rows("discussion_docs")}
        toy, other_doc = docs[MAP_TOPIC], docs[OTHER_TOPIC]
        # A draft batch (one remark stays a draft, the user still publishes it
        # with the new dialog) and a published batch without instructions.
        draft = store.create_batch(
            toy["doc_id"], expected_version=toy["current_sha256"], author_id="user"
        )
        store.add_annotation(
            toy["doc_id"],
            expected_version=toy["current_sha256"],
            body="A draft remark that stays usable.",
            anchor={},
            batch_id=draft["batch_id"],
        )
        doomed = store.add_annotation(
            toy["doc_id"],
            expected_version=toy["current_sha256"],
            body="A draft remark someone removed by hand.",
            anchor={},
            batch_id=draft["batch_id"],
        )
        store.add_annotation(
            toy["doc_id"],
            expected_version=toy["current_sha256"],
            body="Invented remark on the placeholder.",
            anchor={},
        )
        published = store.create_batch(
            other_doc["doc_id"],
            expected_version=other_doc["current_sha256"],
            author_id="user",
        )
        store.add_annotation(
            other_doc["doc_id"],
            expected_version=other_doc["current_sha256"],
            body="Invented remark in a published batch.",
            anchor={},
            batch_id=published["batch_id"],
        )
        store.publish_batch(
            published["batch_id"],
            expected_version=store.get("review_batches", published["batch_id"])[
                "version"
            ],
        )
        # The hole: a draft row removed by hand leaves its number behind.
        store.conn.execute("DELETE FROM annotations WHERE id=?", (doomed["id"],))
        for topic, node, statement in (
            (MAP_TOPIC, "N1", "Placeholder claim of the first topic."),
            (MAP_TOPIC, "N2", "Placeholder claim only this topic holds."),
            (OTHER_TOPIC, "N1", "Placeholder claim of the second topic."),
        ):
            store.conn.execute(
                "INSERT INTO map_nodes(topic_id, node_id, kind, statement, "
                "created_round, updated_round) VALUES(?,?,?,?,1,1)",
                (topic, node, "claim", statement),
            )
        store.conn.execute(
            "INSERT INTO map_edges(topic_id, src, rel, dst, created_round) "
            "VALUES(?,?,?,?,1)",
            (MAP_TOPIC, "N1", "supports", "N2"),
        )
    # The revisions of this store, as a store kept by an older version has them.
    command("doc", "write-revisions", "--apply")
    return {
        "ruling": ruling,
        "execution": made["data"]["number"],
        "gap": doomed["id"],
    }


def _yaml(tmp_path, name, text):
    return write(tmp_path / name, text)


def _publish(topic, name):
    """A document of `topic`, written where the publisher reads it."""
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    context = open_project("mockid")
    target = document_dir(context.resolved, context.profile, "discuss") / topic / name
    write(target, "# Placeholder\n\n" + AUTHOR + "\n## 1 Part\n\nInvented.\n")
    command(
        "publish", str(target), "--topic", topic, "--allow-no-author-block", "--apply"
    )


def adopted(tmp_path):
    """The world, adopted on the user's words (the command under test)."""
    made = world(tmp_path)
    body = command(
        "adopt", "--quote", WORDS, "--agent", AGENT, "--apply"
    )
    assert body["ok"], body
    return made, body["data"]


@pytest.fixture
def project(tmp_path):
    imported(tmp_path)
    return tmp_path


# ---------------------------------------------------------------- the switch


def test_dry_run_shows_the_work_and_writes_nothing(tmp_path):
    made = world(tmp_path)
    before = old_counts()
    body = command("adopt", "--quote", WORDS, "--agent", AGENT, code=4)["data"]
    assert body["applied"] is False
    assert sorted(t["topic"] for t in body["topics"]) == [OTHER_TOPIC, MAP_TOPIC]
    assert body["archiveRecords"] > 0
    assert body["wouldArchive"]["annotations"] > 0
    assert body["wouldArchive"]["user_decisions"] == 1
    assert body["wouldArchive"]["decisions"] == 1
    assert body["wouldArchive"]["main_decisions"] == 1
    assert body["wouldArchive"]["map_nodes"] == 3
    assert body["wouldArchive"]["roadmap_nodes"] == 2
    assert body["gaps"] == [made["gap"]]
    assert body["missingTexts"] == []
    assert old_counts() == before
    assert scalar("SELECT count(*) FROM archive_marks") == 0
    assert scalar("SELECT count(*) FROM adoptions") == 0
    assert not list((project_state_dir("mockid") / "backups").glob("adopt-*"))


def test_adopt_backs_up_archives_and_keeps_every_row(tmp_path):
    made = world(tmp_path)
    before = old_counts()
    decisions_before = decision_counts()
    data = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")["data"]
    # No old row is deleted: the tables keep their counts.
    assert old_counts() == before
    assert decision_counts() == decisions_before
    # One mark per archived row, and a record for each.
    counts = data["counts"]["archived"]
    assert scalar("SELECT count(*) FROM archive_marks") == sum(counts.values())
    assert counts["annotations"] == before["annotations"] - 1  # the draft stays
    for table, number in counts.items():
        assert (
            scalar(
                "SELECT count(*) FROM archive_marks WHERE source_table=?", table
            )
            == number
        )
    # The draft batch and its annotation stay usable; the published batch is
    # archived with its annotation.
    assert scalar(
        "SELECT count(*) FROM annotations WHERE visibility='draft'"
    ) == 1
    assert scalar(
        "SELECT count(*) FROM archive_marks m JOIN annotations a ON a.id=m.rec_id "
        "WHERE a.visibility='draft'"
    ) == 0
    # Briefs are not archived (B19).
    assert counts.get("discussion_briefs") is None
    # The adoption row, its words and the marker.
    adoption = rows("SELECT * FROM adoptions")[0]
    assert sorted(json.loads(adoption["topics_json"])) == sorted(
        [MAP_TOPIC, OTHER_TOPIC]
    )
    words = rows("SELECT * FROM user_words WHERE words_id=?", adoption["by_words"])[0]
    assert (words["kind"], words["quote"]) == ("quote", WORDS)
    assert scalar("SELECT value FROM meta WHERE key='methodology_adopted_at'")
    assert json.loads(adoption["counts_json"])["archived"] == counts
    # The user's words are not the agent's wording: nothing else was stored.
    assert scalar("SELECT count(*) FROM user_words") == 1
    # The backup: both stores, revisions, the manifest, fsynced before the
    # transaction.
    backup = Path(data["adoption"]["backupDir"])
    assert backup.name.startswith("adopt-") and backup.is_dir()
    assert (backup / "annotations.sqlite").is_file()
    assert (backup / "decisions.sqlite").is_file()
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"]["annotations.sqlite"]["tables"]["annotations"] == (
        before["annotations"]
    )
    assert manifest["files"]["revisions"]["present"] is True
    assert (backup / "revisions").is_dir()
    assert manifest["files"]["events.jsonl"]["present"] is True
    assert made["gap"] in data["gaps"]


def test_adopt_takes_the_user_s_words(tmp_path):
    world(tmp_path)
    before = old_counts()
    missing = command("adopt", "--agent", AGENT, "--apply", code=7)
    assert missing["error"]["code"] == "USER_WORDS_REQUIRED"
    both = command(
        "adopt", "--quote", WORDS, "--choice", '{"question": "q", "selected": "a"}',
        "--agent", AGENT, "--apply", code=2,
    )  # fmt: skip
    assert both["error"]["code"] == "USAGE_BAD_OPTION"
    # A choice stands for the act `adopt`, and only that.
    wrong = command(
        "adopt", "--choice", json.dumps(
            {
                "question": "Adopt this project?",
                "shown": [{"label": "Adopt", "act": "close"}],
                "selected": "Adopt",
            }
        ),
        "--agent", AGENT, "--apply", code=7,
    )  # fmt: skip
    assert wrong["error"]["code"] == "CHOICE_MISMATCH"
    assert old_counts() == before
    assert scalar("SELECT count(*) FROM adoptions") == 0
    # A refused act writes no backup, and neither does a missing one.
    assert not list((project_state_dir("mockid") / "backups").glob("adopt-*"))
    right = command(
        "adopt", "--choice", json.dumps(
            {
                "question": "Adopt this project?",
                "shown": [{"label": "Adopt", "act": "adopt"}],
                "selected": "Adopt",
            }
        ),
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert right["ok"]
    assert scalar("SELECT kind FROM user_words") == "choice"


def test_a_second_adopt_changes_nothing(tmp_path):
    world(tmp_path)
    assert m("status")["data"]["adoption"] == {"adopted": False}
    before = invoke("methodology", "status")
    assert before.exit_code == 0 and "Adoption: not adopted" in before.output
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    first = rows("SELECT * FROM adoptions")[0]
    details = m("status")["data"]["adoption"]
    assert details == {
        "adopted": True, "at": first["at"], "adoptionId": first["adoption_id"],
        "counts": json.loads(first["counts_json"]), "backupDir": first["backup_dir"],
    }
    status = invoke("methodology", "status")
    assert status.exit_code == 0 and first["at"] in status.output
    for key, value in details["counts"].items():
        assert f"{key}={value}" in status.output

    backups = sorted((project_state_dir("mockid") / "backups").glob("adopt-*"))
    marks = scalar("SELECT count(*) FROM archive_marks")
    records = scalar("SELECT count(*) FROM records")
    again = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply", code=5)
    assert again["error"]["code"] == "ALREADY_ADOPTED"
    assert again["error"]["details"]["counts"] == json.loads(first["counts_json"])
    assert scalar("SELECT count(*) FROM adoptions") == 1
    assert scalar("SELECT count(*) FROM archive_marks") == marks
    assert scalar("SELECT count(*) FROM records") == records
    assert sorted((project_state_dir("mockid") / "backups").glob("adopt-*")) == backups
    preview = command("adopt", "--quote", WORDS, "--agent", AGENT, code=5)
    assert preview["error"]["code"] == "ALREADY_ADOPTED"


def test_a_failure_midway_leaves_both_stores_unchanged(tmp_path, monkeypatch):
    world(tmp_path)
    before = old_counts()
    decisions_before = decision_counts()
    records = scalar("SELECT count(*) FROM records")

    def explode(*_args, **_kwargs):
        raise RuntimeError("invented failure after the archive was written")

    monkeypatch.setattr(adopt, "_decision_aliases", explode)
    result = invoke(
        "methodology", "adopt", "--quote", WORDS, "--agent", AGENT, "--apply", "--json"
    )
    assert result.exit_code != 0
    assert old_counts() == before
    assert decision_counts() == decisions_before
    assert scalar("SELECT count(*) FROM records") == records
    assert scalar("SELECT count(*) FROM archive_marks") == 0
    assert scalar("SELECT count(*) FROM adoptions") == 0
    assert scalar("SELECT count(*) FROM record_aliases") == 0
    assert scalar("SELECT value FROM meta WHERE key='methodology_adopted_at'") is None
    assert scalar("SELECT count(*) FROM user_words") == 0
    # The freeze trigger of decisions.sqlite did not stay behind.
    with sqlite3.connect(decisions_path("mockid")) as conn:
        assert conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='trigger' "
            "AND name LIKE 'methodology_rows_frozen%'"
        ).fetchone()[0] == 0
        conn.execute("UPDATE decisions SET updated_at='2026-12-03' "
                     "WHERE domain='execution'")
    # The backup of the attempt stays (it is written before the transaction).
    assert list((project_state_dir("mockid") / "backups").glob("adopt-*"))


# ---------------------------------------------------------------- the archive


def test_every_old_id_resolves(tmp_path):
    made, data = adopted(tmp_path)
    archived = rows("SELECT rec_id, source_table FROM archive_marks ORDER BY rec_id")
    assert archived
    for row in archived:
        body = m("show", row["rec_id"])["data"]
        assert body["record"]["id"] == row["rec_id"]
        if body["record"]["kind"] == "archive":
            assert body["archive"]["readOnly"] is True
            assert body["archive"]["table"] == row["source_table"]
            assert body["archive"]["row"] is not None
    # A short map node id: unique in the store, the topic need not be named.
    assert m("show", "N2")["data"]["record"]["id"] == f"map:{MAP_TOPIC}:N2"
    assert m("show", "map:N2")["data"]["record"]["id"] == f"map:{MAP_TOPIC}:N2"
    # Two topics hold N1: the id is ambiguous and both candidates are listed.
    ambiguous = m("show", "N1", code=3)["error"]
    assert ambiguous["code"] == "AMBIGUOUS"
    assert ambiguous["details"]["candidates"] == [
        f"map:{OTHER_TOPIC}:N1",
        f"map:{MAP_TOPIC}:N1",
    ]
    assert m("show", f"map:{MAP_TOPIC}:N1")["data"]["record"]["id"] == (
        f"map:{MAP_TOPIC}:N1"
    )
    # The roadmap node, and the ruling by its number in the old forms.
    assert m("show", "R1")["data"]["record"]["id"] == "roadmap:R1"
    number = int(made["ruling"]["id"].rsplit("-", 1)[1])
    for spelling in (f"#{number}", f"D-{number}", f"DEC-{number}"):
        assert m("show", spelling)["data"]["record"]["id"] == made["ruling"]["id"]
    alias = f"decision:research:{number}"
    assert m("show", alias)["data"]["record"]["id"] == made["ruling"]["id"]
    assert m("show", made["ruling"]["id"])["data"]["archive"]["row"]["domain"] == (
        "methodology"
    )
    # A row someone removed by hand is not an error, here or in `check`.
    gone = m("show", made["gap"], code=3)["error"]
    # A deleted legacy id no longer resolves to a row: with no scope left
    # to name it in, the resolver asks for one (ADDRESS_NEEDS_SCOPE).
    assert gone["code"] == "ADDRESS_NEEDS_SCOPE"
    checked = m("check")["data"]
    assert not [f for f in checked["findings"] if f.get("where") == made["gap"]]
    assert not [f for f in checked["findings"] if f["level"] == "FAIL"]
    assert data["gaps"] == [made["gap"]]


def test_the_archive_names_its_successors(tmp_path):
    made, _data = adopted(tmp_path)
    body = m("show", made["ruling"]["id"])["data"]
    assert body["successors"] == {
        "supersedes": [],
        "agreements": [],
        "terms": [],
        "none": True,
    }
    # A new Decision that replaces the old ruling is a successor, and so is a
    # working agreement and a term that rest on the old record.
    made_decision = invoke(
        "methodology", "decision", "new", "--title", "Placeholder successor",
        "--question", "Which placeholder next?", "--option", "a=First placeholder.",
        "--option", "b=Second placeholder.", "--agent", AGENT, "--apply", "--json",
    )  # fmt: skip
    assert made_decision.exit_code == 0, made_decision.output
    successor = json.loads(made_decision.stdout)["data"]["decision"]["id"]
    linked = invoke(
        "methodology", "link", "add", successor, "supersedes", made["ruling"]["id"],
        "--agent", AGENT, "--apply", "--json",
    )  # fmt: skip
    assert linked.exit_code == 0, linked.output
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO working_agreements(wa_id, text, status, proposed_by, "
            "words_id, replaces_json, created_at, updated_at) VALUES("
            "'WA-9001', 'Placeholder agreement.', 'retired', 'agent', NULL, ?, "
            "'2026-12-03', '2026-12-03')",
            (json.dumps([made["ruling"]["id"]]),),
        )
        store.conn.execute(
            "INSERT INTO glossary_terms(id, term, term_key, definition, "
            "proposed_by, basis_id, created_at, updated_at) VALUES("
            "'TERM-9001', 'placeholder', 'placeholder', 'An invented term.', "
            "'agent', ?, '2026-12-03', '2026-12-03')",
            (made["ruling"]["id"],),
        )
    after = m("show", made["ruling"]["id"])["data"]["successors"]
    assert [s["id"] for s in after["supersedes"]] == [successor]
    assert [a["id"] for a in after["agreements"]] == ["WA-9001"]
    assert [t["id"] for t in after["terms"]] == ["TERM-9001"]
    assert after["none"] is False


# ---------------------------------------------------------------- the freezes


def test_execution_decisions_stay_writable(tmp_path):
    made, _data = adopted(tmp_path)
    runnable = run(
        "decision", "new", "--layer", LAYER, "--title", "Placeholder second",
        "--decided", "Placeholder decision.", "--reason", "invented",
        "--targets", "project", "--apply",
    )  # fmt: skip
    assert runnable["_exit"] == 0, runnable
    with DecisionStore.open("mockid") as decisions, decisions.transaction():
        number = decisions.max_number() + 1
        decisions.insert(
            dict(
                number=number,
                id=f"EXEC-{number:04d}",
                title="Placeholder execution",
                date="2026-12-03",
                layer=LAYER,
                decided="Placeholder.",
                reason="invented",
                plans=[],
                targets=[],
                supersedes=[],
                source="cli",
                scope="research",
                status="proposed",
            ),
            actor="cli",
        )
    with read_store("mockid") as decisions:
        assert decisions.get(number)["domain"] == "execution"
    # The frozen methodology row takes update, delete and insert from nobody.
    conn = sqlite3.connect(decisions_path("mockid"))
    try:
        for sql, params in (
            (
                "UPDATE decisions SET title='Changed' WHERE id=?",
                (made["ruling"]["id"],),
            ),
            ("DELETE FROM decisions WHERE id=?", (made["ruling"]["id"],)),
            (
                "INSERT INTO decisions(number, id, title, date, status, layer, "
                "decided, reason, options, lands, plans, targets, supersedes, "
                "legacy, status_raw, source, created_at, updated_at, version, "
                "domain) VALUES(9000, 'PLACEHOLDER-9000', 'Placeholder', "
                "'2026-12-03', 'confirmed', 'research', 'x', 'x', '[]', '[]', "
                "'[]', '[]', '[]', 0, 'x', 'cli', '2026-12-03', '2026-12-03', 1, "
                "'methodology')",
                (),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="archived"):
                conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def test_a_whole_table_reload_of_frozen_rows_is_refused(tmp_path):
    _made, _data = adopted(tmp_path)
    state = decisions_path("mockid")
    before = sqlite3.connect(state).execute(
        "SELECT count(*) FROM decisions"
    ).fetchone()[0]
    with read_store("mockid") as decisions:
        rows = decisions.rows("research")
        events = decisions.events(scope="research")
    with DecisionStore.open("mockid") as decisions:
        with pytest.raises(Exception) as error:
            with decisions.transaction():
                decisions.replace_all(rows, events, scope="research")
        assert getattr(error.value, "code", "") == "ARCHIVED"
    conn = sqlite3.connect(state)
    try:
        assert conn.execute("SELECT count(*) FROM decisions").fetchone()[0] == before
    finally:
        conn.close()


def test_archived_rows_are_read_only(tmp_path):
    made, _data = adopted(tmp_path)
    archived_ann = scalar(
        "SELECT rec_id FROM archive_marks WHERE source_table='annotations' LIMIT 1"
    )
    dq = scalar(
        "SELECT rec_id FROM archive_marks WHERE source_table='user_decisions' LIMIT 1"
    )
    main = scalar(
        "SELECT rec_id FROM archive_marks WHERE source_table='main_decisions' LIMIT 1"
    )
    conn = sqlite3.connect(store_path("mockid"))
    try:
        for sql, params in (
            ("UPDATE annotations SET body='Changed' WHERE id=?", (archived_ann,)),
            ("DELETE FROM annotations WHERE id=?", (archived_ann,)),
            (
                "INSERT OR REPLACE INTO annotations(id, doc_id, version_seq, "
                "version_sha256, topic_id, kind, visibility, status, anchor_json, "
                "body, author_type, author_id, created_at, updated_at, "
                "scope_kind, scope_id, local_no) "
                "VALUES(?, NULL, NULL, NULL, 'toy', 'comment', 'published', 'open', "
                "'{}', 'Replaced', 'user', 'user', 'at', 'at', 'topic', 'toy', "
                "987654321)",
                (archived_ann,),
            ),
            ("UPDATE user_decisions SET question='Changed' WHERE id=?", (dq,)),
            ("DELETE FROM user_decisions WHERE id=?", (dq,)),
            (
                "INSERT OR REPLACE INTO user_decisions(id, question, options_json, "
                "created_by, created_at, updated_at) VALUES(?, 'Q?', '[]', 'agent', "
                "'at', 'at')",
                (dq,),
            ),
            (
                "INSERT INTO user_decisions(id, question, options_json, created_by, "
                "created_at, updated_at) VALUES('DQ-9001', 'Q?', '[]', 'agent', "
                "'at', 'at')",
                (),
            ),
            ("UPDATE main_decisions SET statement='Changed' WHERE id=?", (main,)),
            ("DELETE FROM archive_marks WHERE rec_id=?", (archived_ann,)),
            (
                "INSERT INTO archive_marks VALUES(?, 'annotations', ?, "
                "(SELECT adoption_id FROM adoptions), 'at')",
                (archived_ann, archived_ann),
            ),
            (
                "INSERT INTO ruling_meta(target, decision_scope, decision_number, "
                "origin, created_at) VALUES(?, 'research', 1, 'user', 'at')",
                (f"decision:research:{int(made['ruling']['id'].rsplit('-', 1)[1])}",),
            ),
            ("DELETE FROM map_nodes", ()),
            ("UPDATE roadmap_nodes SET statement='Changed'", ()),
        ):
            # A mutation is refused either by the archive guard or by the
            # published-annotation immutability trigger (v15 carry-over
            # order); both are IntegrityErrors refusing the write.
            with pytest.raises(
                sqlite3.IntegrityError, match="archiv|immutable|cannot be deleted"
            ):
                conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- retired surface


def test_old_commands_are_retired_after_adopt(tmp_path):
    adopted(tmp_path)
    dialogs = _yaml(
        tmp_path,
        "retired.yaml",
        "question: Placeholder?\noptions:\n  - {label: a, description: First.}\n"
        "  - {label: b, description: Second.}\n",
    )
    for args in (
        ("decision", "add", str(dialogs), "--topic", MAP_TOPIC),
        ("decision", "answer", "DQ-0001", "--quote", "the placeholder"),
        ("decision", "rule", "DQ-0001", "--title", "Placeholder"),
        ("decision", "reopen", "DQ-0001", "--reason", "invented"),
        ("decision", "withdraw", "DQ-0001", "--reason", "invented"),
        ("ruling", "add", "--title", "Placeholder", "--decided", "x", "--quote", "y"),
        ("ruling", "supersede", "1", "--by", "2", "--reason", "invented"),
        ("ruling", "reword", "1", "--why", "invented"),
        ("relay", "--quote", "the placeholder"),
        ("review", "list"),
        ("review", "delegate"),
        ("review", "confirm", "ANN-0001"),
        ("review", "flag", "ANN-0001", "--adds", "invented"),
        ("main", "create", "--subject", "L1", "--date", "2026-12-03", "--statement",
         "Placeholder."),
        ("main", "edit", "MD-0001", "--statement", "Placeholder changed."),
        ("main", "apply", str(dialogs)),
        ("roadmap", "apply", str(dialogs)),
        ("ack", "ANN-0001"),
    ):
        result = invoke("discuss", *args, "--json")
        body = json.loads(result.stdout)
        assert body["error"]["code"] == "RETIRED_COMMAND", (args, body)
        assert body["error"]["details"]["useInstead"]
        assert result.exit_code == 2
    # The read-only old commands still answer, marked as the archive.
    for args in (
        ("rulings", "--topic", MAP_TOPIC),
        ("consensus", "--format", "json"),
        ("roadmap", "--format", "json"),
        ("map", "--topic", MAP_TOPIC, "--format", "json"),
        ("decision", "list", "--topic", MAP_TOPIC),
        ("main", "list"),
        ("main", "show", "MD-0001"),
    ):
        body = command(*args)
        assert body["data"]["archived"] is True, args
    assert command("main", "show", "MD-0001")["data"]["archived"] is True


def test_old_commands_run_before_adopt(tmp_path):
    world(tmp_path)
    dialogs = _yaml(
        tmp_path,
        "before.yaml",
        "question: Another placeholder?\n"
        "options:\n  - {label: a, description: First.}\n"
        "  - {label: b, description: Second.}\n",
    )
    body = command("decision", "add", str(dialogs), "--topic", MAP_TOPIC, "--apply")
    assert body["ok"]
    assert scalar("SELECT count(*) FROM user_decisions") == 2
    assert "archived" not in command("rulings", "--topic", MAP_TOPIC)["data"]


def test_old_respond_keys_are_retired_after_adopt(tmp_path):
    adopted(tmp_path)
    for key in (
        "rulings",
        "decisions",
        "relayed",
        "settle",
        "ack",
        "map",
        "roadmap",
        "replies",
        "questions",
    ):
        path = _yaml(
            tmp_path, f"{key}.yaml", f"{key}: [{{title: Placeholder, decided: x}}]\n"
        )
        result = invoke(
            "discuss", "respond", str(path), "--topic", MAP_TOPIC, "--apply", "--json"
        )
        body = json.loads(result.stdout)
        assert body["error"]["code"] == "USAGE_RETIRED_KEY", (key, body)
        assert result.exit_code == 2
        assert body["error"]["details"]["useInstead"]
    # The keys of the new model still work.
    path = _yaml(
        tmp_path,
        "records.yaml",
        "records:\n  - question:\n      text: Placeholder question\n",
    )
    body = command("respond", str(path), "--topic", MAP_TOPIC, "--agent", AGENT,
                   "--apply")  # fmt: skip
    assert body["ok"], body
    # A round closes on the user's words only, and the exit code says which
    # rule applies (16 item 45).
    basis = _yaml(tmp_path, "close.yaml", "round: {close: true}\n")
    refused = command(
        "respond", str(basis), "--topic", MAP_TOPIC, "--agent", AGENT, "--apply",
        code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    old = _yaml(
        tmp_path,
        "basis.yaml",
        "round: {close: true, basis: 'ANN-0001'}\n",
    )
    retired = json.loads(
        invoke(
            "discuss", "respond", str(old), "--topic", MAP_TOPIC, "--agent", AGENT,
            "--apply", "--json",
        ).stdout
    )  # fmt: skip
    assert retired["error"]["code"] == "USAGE_RETIRED_KEY"


def test_old_page_writes_are_retired(tmp_path):
    adopted(tmp_path)
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    for path, body in (
        (f"{base}/topics/{MAP_TOPIC}/map/N1/comment", {"body": "Placeholder."}),
        (f"{base}/topics/{MAP_TOPIC}/map/N1/rule", {"node": "N1"}),
        (f"{base}/topics/{MAP_TOPIC}/decisions/DQ-0001/answer", {"option": "a"}),
        (f"{base}/main-decisions/MD-0001/statement", {"statement": "Placeholder.",
                                                     "expectedVersion": 1}),
        (f"{base}/review-flags", {"target": "decision:research:1"}),
        (f"{base}/review-delegation", {"on": True}),
        (f"{base}/topics/{MAP_TOPIC}/confirm-all", {}),
    ):
        answer = client.post(path, headers=headers, json=body)
        payload = answer.json()
        assert payload["ok"] is False, (path, payload)
        assert payload["error"]["code"] == "RETIRED_ENDPOINT", path
    # Reading the pages still works, on the archive.
    assert client.get(f"{base}/topics/{MAP_TOPIC}").status_code == 200
    assert client.get(f"{base}/topics/{MAP_TOPIC}/map").status_code == 200
    assert client.get(f"{base}/docs/DOC-0001").status_code == 200
    assert client.get("/api/research/projects/mockid/home").status_code == 200


def test_promote_copies_only_the_summary(tmp_path):
    from test_discussion_root import _closed_round_with_summary, setup_external

    _vault, _proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    rounds = command("round", "list")["data"]["items"]
    closed = next(
        r["round"]
        for r in rounds
        if any(d["path"].endswith("02_summary.md") for d in r["documents"])
    )
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    applied = client.post(
        f"{base}/topics/promo/rounds/{closed}/promote", headers=headers, json={}
    ).json()
    assert applied["ok"], applied
    settled = _proj / "discussions-settled"
    assert (settled / "promo" / "02_summary.md").is_file()
    for name in ("ROADMAP.md", "CONSENSUS.md", "DECISIONS.md"):
        assert not (settled / name).exists()


def test_adopt_names_the_missing_document_text(tmp_path):
    made = world(tmp_path)
    conn = sqlite3.connect(store_path("mockid"))
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(
            "INSERT INTO doc_versions(doc_id, version_seq, sha256, author_type, "
            "source, created_at) SELECT doc_id, 99, ?, 'agent', 'publish', "
            "'2026-12-03' FROM discussion_docs LIMIT 1",
            ("0" * 64,),
        )
        conn.commit()
    finally:
        conn.close()
    result = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply", code=5)
    assert result["error"]["code"] == "DOC_TEXTS_MISSING"
    assert result["error"]["details"]["versions"][0]["sha256"] == "0" * 64
    assert not list((project_state_dir("mockid") / "backups").glob("adopt-*"))
    assert scalar("SELECT count(*) FROM adoptions") == 0
    assert scalar("SELECT count(*) FROM archive_marks") == 0
    assert made["gap"]


# --------------------------------------------------------- C9a: the reviews' probes


def _published_annotation(topic=MAP_TOPIC):
    return scalar(
        "SELECT id FROM annotations WHERE visibility='published' AND topic_id=? "
        "ORDER BY number LIMIT 1",
        topic,
    )


def _archived_annotation():
    return scalar(
        "SELECT rec_id FROM archive_marks WHERE source_table='annotations' "
        "ORDER BY rec_id LIMIT 1"
    )


def _insert_annotation(conn, ident, number=None, ingest_key=None, topic=MAP_TOPIC):
    """`INSERT OR REPLACE` of a published annotation, by the key under test."""
    columns = (
        "id", "doc_id", "version_seq", "version_sha256", "topic_id", "kind",
        "visibility", "status", "anchor_json", "body", "author_type", "author_id",
        "created_at", "updated_at", "ingest_key",
    )  # fmt: skip
    values = [
        ident, None, None, None, topic, "comment", "published", "open", "{}",
        "Replaced", "user", "user", "at", "at", ingest_key,
    ]  # fmt: skip
    if number is not None:
        columns, values = ("number", *columns), [number, *values]
    conn.execute(
        f"INSERT OR REPLACE INTO annotations({', '.join(columns)}) "
        f"VALUES({', '.join('?' for _ in values)})",
        tuple(values),
    )


# ---- C9a item 1: the backup fsyncs and hashes its own copies


def test_the_backup_is_fsynced_file_by_file_and_hashes_the_copied_files(
    tmp_path, monkeypatch
):
    import hashlib
    import os
    import shutil

    from expnote.research import methodology_adopt as module

    world(tmp_path)
    seen = []
    real = os.fsync

    def record(fd):
        try:
            seen.append(Path(os.readlink(f"/proc/self/fd/{fd}")))
        except OSError:
            seen.append(None)
        return real(fd)

    monkeypatch.setattr(module.os, "fsync", record)
    real_copy = shutil.copytree
    drifted = {}

    def copy_then_change(source, target, **kwargs):
        # What the manifest hashes is the copy on disk, not the live file.
        made = real_copy(source, target, **kwargs)
        victim = sorted(Path(target).rglob("*.md"))[0]
        victim.write_bytes(victim.read_bytes() + b"\n<!-- placeholder drift -->\n")
        drifted["path"] = victim
        drifted["source"] = Path(source) / victim.relative_to(target)
        return made

    monkeypatch.setattr(module.shutil, "copytree", copy_then_change)
    data = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")["data"]
    backup = Path(data["adoption"]["backupDir"])
    copied = [p for p in backup.rglob("*") if p.is_file()]
    # Every copied file and the backup's own directories were fsynced.
    for path in copied:
        assert path in seen, f"{path} was not fsynced"
    for directory in (backup / "revisions", backup):
        assert directory in seen, f"{directory} was not fsynced"
    # The revisions hashes are the bytes of the backup, not of the live files.
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    hashes = dict(
        entry.rsplit(":", 1) for entry in manifest["files"]["revisions"]["files"]
    )
    victim = drifted["path"]
    assert victim.is_file()
    assert hashes[victim.relative_to(backup / "revisions").as_posix()] == (
        hashlib.sha256(victim.read_bytes()).hexdigest()
    )
    assert hashlib.sha256(victim.read_bytes()).hexdigest() != (
        hashlib.sha256(drifted["source"].read_bytes()).hexdigest()
    )


# ---- C9a item 2: adoption is a project-level switch


def test_a_partial_topic_list_is_refused_before_the_backup_or_the_words(tmp_path):
    world(tmp_path)
    backups = project_state_dir("mockid") / "backups"
    for apply in (True, False):
        args = ["adopt", "--topic", MAP_TOPIC, "--quote", WORDS, "--agent", AGENT]
        body = command(*(args + (["--apply"] if apply else [])), code=2)
        assert body["error"]["code"] == "USAGE_BAD_OPTION"
        assert "whole project" in body["error"]["message"]
        assert "omit --topic" in body["error"]["remediation"]
    assert not list(backups.glob("adopt-*"))
    assert scalar("SELECT count(*) FROM adoptions") == 0
    assert scalar("SELECT count(*) FROM user_words") == 0
    assert scalar("SELECT count(*) FROM archive_marks") == 0
    # Every topic named is the same as none: the whole project is adopted.
    data = command(
        "adopt", "--topic", MAP_TOPIC, "--topic", OTHER_TOPIC,
        "--quote", WORDS, "--agent", AGENT, "--apply",
    )["data"]  # fmt: skip
    assert sorted(data["adoption"]["topics"]) == sorted([MAP_TOPIC, OTHER_TOPIC])


# ---- C9a item 3: the SQLite REPLACE loopholes on archived rows


def test_no_replace_takes_an_archived_annotation_by_any_key(tmp_path):
    world(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        ident = _published_annotation()
        store.conn.execute(
            "UPDATE annotations SET ingest_key='placeholder-ingest-1' WHERE id=?",
            (ident,),
        )
    body = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    assert body["ok"], body
    number = scalar("SELECT number FROM annotations WHERE id=?", ident)
    conn = sqlite3.connect(store_path("mockid"))
    try:
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            _insert_annotation(conn, ident)  # by id
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            _insert_annotation(conn, "ANN-9001", number=number)  # by number
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            _insert_annotation(  # by ingest_key
                conn, "ANN-9002", ingest_key="placeholder-ingest-1"
            )
        # UPDATE OR REPLACE takes an archived key the same way.
        live = scalar("SELECT id FROM annotations WHERE visibility='draft' LIMIT 1")
        for sql, params in (
            ("UPDATE OR REPLACE annotations SET id=? WHERE id=?", (ident, live)),
            (
                "UPDATE OR REPLACE annotations SET number=? WHERE id=?",
                (number, live),
            ),
            (
                "UPDATE OR REPLACE annotations SET ingest_key=? WHERE id=?",
                ("placeholder-ingest-1", live),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="archived"):
                conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
    # The archived row and its keys are unchanged.
    assert scalar("SELECT id FROM annotations WHERE number=?", number) == ident
    assert scalar("SELECT ingest_key FROM annotations WHERE id=?", ident) == (
        "placeholder-ingest-1"
    )


def test_no_replace_takes_an_archived_reply_or_moves_one(tmp_path):
    world(tmp_path)
    ident = _published_annotation()
    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.get("annotations", ident)
        store.reply(
            ident,
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body="Placeholder reply.",
            author_type="user",
            author_id="user",
        )
    body = command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    assert body["ok"], body
    reply_id = scalar(
        "SELECT reply_id FROM annotation_replies WHERE annotation_id=?", ident
    )
    assert reply_id
    conn = sqlite3.connect(store_path("mockid"))
    try:
        # A reply of an archived annotation is not displaced by its rowid.
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            conn.execute(
                "INSERT OR REPLACE INTO annotation_replies(reply_id, annotation_id, "
                "body, author_type, author_id, created_at) VALUES(?, ?, "
                "'Replaced.', 'user', 'user', 'at')",
                (reply_id, _archived_annotation()),
            )
        # Nor is a new reply added under one.
        with pytest.raises(sqlite3.IntegrityError, match="archived"):
            conn.execute(
                "INSERT INTO annotation_replies(annotation_id, body, author_type, "
                "author_id, created_at) VALUES(?, 'New.', 'user', 'user', 'at')",
                (ident,),
            )
        conn.commit()
    finally:
        conn.close()
    assert scalar("SELECT body FROM annotation_replies WHERE reply_id=?", reply_id) == (
        "Placeholder reply."
    )


def test_archive_marks_and_ruling_aliases_are_immutable(tmp_path):
    made, _data = adopted(tmp_path)
    marks = rows("SELECT rowid, rec_id FROM archive_marks ORDER BY rec_id LIMIT 2")
    alias = f"decision:research:{int(made['ruling']['id'].rsplit('-', 1)[1])}"
    alias_row = rows("SELECT rowid FROM record_aliases WHERE alias=?", alias)[0]
    conn = sqlite3.connect(store_path("mockid"))
    try:
        for sql, params in (
            # A mark is history: no edit, no delete, no replace.
            ("UPDATE archive_marks SET marked_at='changed'", ()),
            ("DELETE FROM archive_marks WHERE rec_id=?", (marks[0]["rec_id"],)),
            (
                "INSERT OR REPLACE INTO archive_marks(rec_id, source_table, "
                "source_key, adoption_id, marked_at) VALUES(?, 'annotations', "
                "'x', (SELECT adoption_id FROM adoptions), 'at')",
                (marks[0]["rec_id"],),
            ),
            (
                "INSERT OR REPLACE INTO archive_marks(rowid, rec_id, source_table, "
                "source_key, adoption_id, marked_at) VALUES(?, ?, 'annotations', "
                "'x', (SELECT adoption_id FROM adoptions), 'at')",
                (marks[0]["rowid"], marks[1]["rec_id"]),
            ),
            # The alias that names an archived ruling stays where it is.
            ("DELETE FROM record_aliases WHERE alias=?", (alias,)),
            (
                "UPDATE record_aliases SET alias='placeholder:changed' WHERE alias=?",
                (alias,),
            ),
            (
                "UPDATE record_aliases SET rec_id='toy' WHERE alias=?",
                (alias,),
            ),
            (
                "INSERT OR REPLACE INTO record_aliases(alias, rec_id) "
                "VALUES(?, 'toy')",
                (alias,),
            ),
            (
                "INSERT OR REPLACE INTO record_aliases(rowid, alias, rec_id) "
                "VALUES(?, 'placeholder:free', 'toy')",
                (alias_row["rowid"],),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="archiv|alias"):
                conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
    # The ruling still answers by its alias, so `ruling_meta` stays locked.
    assert m("show", f"#{int(made['ruling']['id'].rsplit('-', 1)[1])}")["data"][
        "record"
    ]["id"] == made["ruling"]["id"]


def test_the_guard_installer_updates_guards_without_bumping_the_version(tmp_path):
    adopted(tmp_path)
    conn = sqlite3.connect(store_path("mockid"))
    try:
        conn.execute("DROP TRIGGER archive_marks_immutable")
        conn.execute("DROP TRIGGER record_aliases_pinned_no_delete")
        conn.commit()
    finally:
        conn.close()
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
    names = {
        r["name"]
        for r in rows("SELECT name FROM sqlite_master WHERE type='trigger'")
    }
    assert {"archive_marks_immutable", "record_aliases_pinned_no_delete"} <= names
    assert scalar(
        "SELECT value FROM meta WHERE key='schema_version'"
    ) == str(SCHEMA_VERSION)


def test_ruling_meta_replace_still_works_before_adopt(tmp_path):
    world(tmp_path)
    conn = sqlite3.connect(store_path("mockid"))
    try:
        sql = (
            "INSERT OR REPLACE INTO ruling_meta(target, decision_scope, "
            "decision_number, origin, created_at) VALUES('decision:research:999', "
            "'research', 999, ?, 'at')"
        )
        conn.execute(sql, ("user",))
        conn.execute(sql, ("agent",))
        conn.commit()
    finally:
        conn.close()
    assert scalar(
        "SELECT origin FROM ruling_meta WHERE target='decision:research:999'"
    ) == "agent"


# ---- C9a item 4: the decisions freeze and the reload preflight


def test_no_insert_or_update_takes_a_frozen_methodology_ruling(tmp_path):
    made, _data = adopted(tmp_path)
    number = int(made["ruling"]["id"].rsplit("-", 1)[1])
    conn = sqlite3.connect(decisions_path("mockid"))
    try:
        execution = conn.execute(
            "SELECT id FROM decisions WHERE domain='execution' "
            "ORDER BY number LIMIT 1"
        ).fetchone()[0]
        conn.execute("UPDATE decisions SET domain='execution' WHERE id=?", (execution,))
        conn.commit()
        before = rows_decisions(conn)
        # INSERT OR REPLACE: an execution row that names the frozen row's key.
        for number_key, id_key in (
            (number, "PLACEHOLDER-9001"),  # by number (the rowid)
            (9002, made["ruling"]["id"]),  # by id
        ):
            with pytest.raises(sqlite3.IntegrityError, match="archived"):
                conn.execute(
                    f"INSERT OR REPLACE INTO decisions({insert_columns()}) "
                    f"VALUES({','.join('?' for _ in range(20))})",
                    insert_values(number_key, id_key, "execution"),
                )
        # UPDATE OR REPLACE: takes the frozen row's key, or turns a row into
        # a methodology one.
        for sql, params in (
            (
                "UPDATE OR REPLACE decisions SET id=? WHERE id=?",
                (made["ruling"]["id"], execution),
            ),
            (
                "UPDATE OR REPLACE decisions SET number=? WHERE id=?",
                (number, execution),
            ),
            ("UPDATE decisions SET domain='methodology' WHERE id=?", (execution,)),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="archived"):
                conn.execute(sql, params)
        conn.commit()
        assert rows_decisions(conn) == before
    finally:
        conn.close()


def insert_columns():
    return (
        "number, id, title, date, status, layer, decided, reason, options, lands, "
        "plans, targets, supersedes, legacy, status_raw, source, created_at, "
        "updated_at, version, domain"
    )


def insert_values(number, ident, domain):
    return (
        number, ident, "Placeholder", "2026-12-03", "confirmed", "research", "x",
        "x", "[]", "[]", "[]", "[]", "[]", 0, "x", "cli", "2026-12-03",
        "2026-12-03", 1, domain,
    )  # fmt: skip


def rows_decisions(conn):
    conn.row_factory = sqlite3.Row
    try:
        return sorted(
            (dict(r) for r in conn.execute("SELECT * FROM decisions")),
            key=lambda r: r["number"],
        )
    finally:
        conn.row_factory = None


def test_engineering_decisions_stay_writable_and_carry_no_freeze(tmp_path):
    from expnote.research.decision_store import _schema

    world(tmp_path)
    conn = sqlite3.connect(decisions_path("mockid"))
    try:
        for statement in _schema("engineering"):
            conn.execute(statement)
        conn.execute("UPDATE meta SET value='2' WHERE key='schema'")
        conn.commit()
    finally:
        conn.close()
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    conn = sqlite3.connect(decisions_path("mockid"))
    try:
        on_decisions = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' "
                "AND tbl_name='decisions'"
            )
        }
        assert {n for n in on_decisions if n.startswith("methodology_rows_frozen")} == {
            "methodology_rows_frozen_d",
            "methodology_rows_frozen_i",
            "methodology_rows_frozen_u",
        }
        assert not [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' "
                "AND tbl_name='engineering_decisions'"
            )
            if "methodology" in r[0]
        ]
        conn.execute(
            f"INSERT INTO engineering_decisions({insert_columns()}) VALUES("
            + ",".join("?" for _ in range(20))
            + ")",
            insert_values(1, "PLACEHOLDER-ED-0001", "execution"),
        )
        conn.execute("UPDATE engineering_decisions SET updated_at='2026-12-04'")
        conn.commit()
        assert conn.execute(
            "SELECT updated_at FROM engineering_decisions"
        ).fetchone()[0] == "2026-12-04"
    finally:
        conn.close()


def test_a_reload_bringing_a_methodology_row_is_refused_before_deleting(tmp_path):
    imported(tmp_path)
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    with read_store("mockid") as decisions:
        assert decisions.count() == 0
    columns = insert_columns().replace(" ", "").split(",")
    incoming = dict(
        zip(columns, insert_values(1, "PLACEHOLDER-9001", "methodology"), strict=True)
    )
    with DecisionStore.open("mockid") as decisions:
        with pytest.raises(ResearchError) as error:
            with decisions.transaction():
                decisions.replace_all([incoming], [], scope="research")
        assert error.value.code == "ARCHIVED"
        assert error.value.details == {
            "methodologyRows": 0,
            "incomingMethodologyRows": 1,
        }
    with read_store("mockid") as decisions:
        assert decisions.count() == 0
    # A row written before decisions had a domain is normalized before the check.
    older = {"number": 2, "targets": ["project"], "title": "Placeholder"}
    with DecisionStore.open("mockid") as decisions:
        with pytest.raises(ResearchError) as error:
            with decisions.transaction():
                decisions.replace_all([older], [], scope="research")
        assert error.value.details["incomingMethodologyRows"] == 1


# ---- C9a item 5: crash recovery fails closed


def test_crash_recovery_fails_closed_when_the_decisions_store_cannot_be_read(
    tmp_path,
):
    from expnote.research.annotation_store import (
        TWO_STORE_BACKUP,
        TWO_STORE_MARKER,
        recover_two_store,
    )

    world(tmp_path)
    state = Path(store_path("mockid")).parent
    marker = state / TWO_STORE_MARKER
    backup = state / TWO_STORE_BACKUP
    src = sqlite3.connect(store_path("mockid"))
    dst = sqlite3.connect(backup)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    conn = sqlite3.connect(store_path("mockid"))
    try:
        # Written after the backup: a restore would take it away.
        conn.execute("INSERT INTO meta(key, value) VALUES('placeholder_late', 'kept')")
        conn.commit()
    finally:
        conn.close()

    def pending(decisions_path):
        marker.write_text(
            json.dumps(
                {
                    "tx_id": "0" * 32,
                    "store_path": str(store_path("mockid")),
                    "backup_path": str(backup),
                    "decisions_path": str(decisions_path),
                }
            ),
            encoding="utf-8",
        )

    garbage = tmp_path / "not_a_store.sqlite"
    garbage.write_bytes(b"not a database")
    pending(garbage)
    with pytest.raises(sqlite3.Error):
        recover_two_store(state)
    assert marker.is_file() and backup.is_file()
    assert scalar("SELECT value FROM meta WHERE key='placeholder_late'") == "kept"
    # A store that is not there proves nothing either.
    pending(tmp_path / "missing.sqlite")
    with pytest.raises(ResearchError, match="cannot be read"):
        recover_two_store(state)
    assert marker.is_file() and backup.is_file()
    assert scalar("SELECT value FROM meta WHERE key='placeholder_late'") == "kept"
    # A successful read that shows no commit restores the backup.
    pending(decisions_path("mockid"))
    recover_two_store(state)
    assert not marker.exists() and not backup.exists()
    assert scalar("SELECT value FROM meta WHERE key='placeholder_late'") is None


# ---- C9a item 6: the legacy post-adopt write paths


def test_post_adopt_respond_refuses_the_old_glossary_basis(tmp_path):
    adopted(tmp_path)
    path = _yaml(
        tmp_path,
        "basis-term.yaml",
        "glossary:\n  - term: placeholder\n    definition: An invented term.\n"
        "    basis: 'ANN-0001'\n",
    )
    result = invoke(
        "discuss", "respond", str(path), "--topic", MAP_TOPIC, "--agent", AGENT,
        "--apply", "--json",
    )  # fmt: skip
    body = json.loads(result.stdout)
    assert body["error"]["code"] == "USAGE_RETIRED_KEY", body
    assert body["error"]["details"]["retired"] == "glossary.basis"
    assert "quote" in body["error"]["remediation"]
    assert result.exit_code == 2


def test_post_adopt_retired_keys_are_refused_by_presence(tmp_path):
    adopted(tmp_path)
    for key, raw in (("rulings", "[]"), ("rulings", "null"), ("map", "[]"),
                     ("decisions", "null")):  # fmt: skip
        path = _yaml(tmp_path, f"{key}-{raw}.yaml", f"{key}: {raw}\n")
        result = invoke(
            "discuss", "respond", str(path), "--topic", MAP_TOPIC, "--agent", AGENT,
            "--apply", "--json",
        )  # fmt: skip
        body = json.loads(result.stdout)
        assert body["error"]["code"] == "USAGE_RETIRED_KEY", (key, raw, body)
        assert body["error"]["details"]["retired"] == key


def test_post_adopt_page_approvals_and_decides_are_retired(tmp_path):
    adopted(tmp_path)
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    ann = _archived_annotation()
    for path, body in (
        (f"{base}/rounds/{MAP_TOPIC}/approve", {}),
        (f"{base}/topics/{MAP_TOPIC}/comments", {"body": "Placeholder.",
                                                 "kind": "approval"}),
        (f"{base}/annotations/{ann}/decide", {"decided": "Placeholder."}),
    ):
        answer = client.post(path, headers=headers, json=body)
        payload = answer.json()
        assert payload["ok"] is False, (path, payload)
        assert payload["error"]["code"] == "RETIRED_ENDPOINT", path
        assert payload["error"]["details"]["useInstead"]
    # A plain topic comment is not an approval: it still works.
    kept = client.post(
        f"{base}/topics/{MAP_TOPIC}/comments",
        headers=headers,
        json={"body": "A placeholder remark.", "kind": "comment"},
    )
    assert kept.status_code == 200, kept.text


def test_an_adopted_projects_page_reply_box_works(tmp_path):
    """Replies are not retired: the annotation's reply box writes on the page."""
    adopted(tmp_path)
    from expnote.research.annotation_address import render_address

    with AnnotationStore.open("mockid") as store, store.transaction():
        ann = store.add_annotation(
            "DOC-0001",
            expected_version=store.get("discussion_docs", "DOC-0001")[
                "current_sha256"
            ],
            body="A placeholder remark after adoption.",
            anchor={},
        )
        address = render_address(ann["scope_kind"], ann["scope_id"], ann["local_no"])
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    answered = client.post(
        f"{base}/annotations/{ann['id']}/reply",
        headers=headers,
        json={"expectedVersion": ann["version"], "body": "An answer **here**."},
    )
    assert answered.status_code == 200, answered.text
    page = client.get(f"{base}/docs/DOC-0001").json()["data"]
    (item,) = [a for a in page["annotations"] if a["address"] == address]
    assert [r["body"] for r in item["replies"]] == ["An answer **here**."]
    assert "<strong>here</strong>" in item["replies"][0]["bodyHtml"]
    assert m("show", address)["data"]["replies"][0]["body"] == (
        "An answer **here**."
    )


def test_an_archived_annotation_refuses_a_page_reply(tmp_path):
    """A reply to an archived annotation is refused as ARCHIVED (not a raw
    SQLite conflict), and nothing is appended."""
    adopted(tmp_path)
    ann = _archived_annotation()
    version = scalar("SELECT version FROM annotations WHERE id=?", ann)
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    answer = client.post(
        f"{base}/annotations/{ann}/reply",
        headers=headers,
        json={"expectedVersion": version, "body": "A placeholder answer."},
    )
    payload = answer.json()
    assert payload["ok"] is False, payload
    assert payload["error"]["code"] == "ARCHIVED", payload
    assert payload["error"]["remediation"]
    assert not rows(
        "SELECT * FROM annotation_replies WHERE annotation_id=?", ann
    )


def test_an_archived_annotation_refuses_a_cli_reply(tmp_path):
    adopted(tmp_path)
    ann = _archived_annotation()
    body = tmp_path / "reply.md"
    body.write_text("A placeholder answer.\n", encoding="utf-8")
    result = invoke(
        "methodology", "reply", ann, "--body-file", str(body), "--agent", AGENT,
        "--apply", "--json",
    )  # fmt: skip
    assert result.exit_code == 5, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "ARCHIVED", payload
    assert payload["error"]["remediation"]
    assert not rows(
        "SELECT * FROM annotation_replies WHERE annotation_id=?", ann
    )


def test_post_adopt_overview_writes_are_retired(tmp_path):
    """F5: the single RETIRED_ENDPOINTS list refuses both Overview
    write actions on an adopted project (web mutate pipeline)."""
    adopted(tmp_path)
    client, headers = web()
    base = "/api/research/projects/mockid/documents/plan/PLAN-900A"
    for path in (f"{base}/annotations", f"{base}/versions"):
        answer = client.post(path, headers=headers, json={})
        payload = answer.json()
        assert payload["ok"] is False, (path, payload)
        assert payload["error"]["code"] == "RETIRED_ENDPOINT", path


# ---- C9a item 7: the archive surface of every caller


def test_consensus_and_roadmap_name_the_archive_in_every_format(tmp_path):
    adopted(tmp_path)
    for args, key in (
        (("consensus", "--topic", MAP_TOPIC), "markdown"),
        (("consensus", "--topic", MAP_TOPIC, "--format", "json"), "items"),
        (("roadmap",), "text"),
        (("roadmap", "--format", "mermaid"), "text"),
        (("roadmap", "--format", "json"), "subjects"),
    ):
        data = command(*args)["data"]
        assert data["archived"] is True, args
        assert key in data, args


def test_the_shared_resolver_answers_old_ids(tmp_path):
    from expnote.research import methodology_store as ms

    made, _data = adopted(tmp_path)
    number = int(made["ruling"]["id"].rsplit("-", 1)[1])
    with AnnotationStore.open("mockid") as store:
        assert ms.resolve_id(store, "N2")["id"] == f"map:{MAP_TOPIC}:N2"
        assert ms.resolve_id(store, "map:N2")["id"] == f"map:{MAP_TOPIC}:N2"
        assert ms.resolve_id(store, "R1")["id"] == "roadmap:R1"
        for spelling in (f"#{number}", f"D-{number}", f"DEC-{number}"):
            assert ms.resolve_id(store, spelling)["id"] == made["ruling"]["id"]
        with pytest.raises(ResearchError) as error:
            ms.resolve_id(store, "N1")
        assert error.value.code == "AMBIGUOUS"
    # A command that is not `show` resolves the same old ids.
    assert command("source", "list", "R1")["data"]["id"] == "roadmap:R1"


def test_a_physically_deleted_annotation_is_not_shown(tmp_path):
    made, _data = adopted(tmp_path)
    ann = _archived_annotation()
    conn = sqlite3.connect(store_path("mockid"))
    try:
        for trigger in ("annotations_archived_ro_d", "annotations_no_delete_published"):
            conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        conn.execute("DELETE FROM annotations WHERE id=?", (ann,))
        conn.commit()
    finally:
        conn.close()
    gone = m("show", ann, code=3)["error"]
    # The legacy id names no row any more, so it needs a scope (see above).
    assert gone["code"] == "ADDRESS_NEEDS_SCOPE"
    with AnnotationStore.open("mockid") as store:
        assert ann in adopt.annotation_gaps(store)


def test_a_deleted_tail_annotation_is_a_gap(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = store.rows("discussion_docs")[0]
        batch = store.create_batch(
            doc["doc_id"], expected_version=doc["current_sha256"], author_id="user"
        )
        store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="A placeholder remark that stays.",
            anchor={},
            batch_id=batch["batch_id"],
        )
        tail = store.add_annotation(
            doc["doc_id"],
            expected_version=doc["current_sha256"],
            body="A placeholder remark someone removed.",
            anchor={},
            batch_id=batch["batch_id"],
        )
        store.conn.execute("DELETE FROM annotations WHERE id=?", (tail["id"],))
    body = command("adopt", "--quote", WORDS, "--agent", AGENT, code=4)["data"]
    assert tail["id"] in body["gaps"]


# ---- C9a item 8: the frozen legacy exports


def test_the_frozen_record_exports_do_not_change_after_adopt(tmp_path):
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    adopted(tmp_path)
    context = open_project("mockid")
    root = document_dir(context.resolved, context.profile, "discuss")
    frozen = [
        root / "_expnote" / name
        for name in ("ROADMAP.md", "CONSENSUS.md", "DECISIONS.md")
    ]
    assert all(path.is_file() for path in frozen)
    before = {path: path.read_bytes() for path in frozen}
    command(
        "topic", "new", "20261208_placeholder", "--title", "Placeholder fresh",
        "--apply",
    )  # fmt: skip
    assert {path: path.read_bytes() for path in frozen} == before
    # The feedback and glossary exports keep working.
    assert (root / "_expnote" / "FEEDBACK.md").is_file()


def test_the_main_decisions_backup_is_frozen_after_adopt(tmp_path):
    from test_discussion_root import _closed_round_with_summary, setup_external

    _vault, _proj, external = setup_external(tmp_path)
    _closed_round_with_summary(tmp_path, external)
    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    path = external / "_expnote" / "main-decisions.jsonl"
    assert path.is_file()
    before = path.read_bytes()
    command(
        "topic", "new", "20261208_placeholder", "--title", "Placeholder fresh",
        "--apply",
    )  # fmt: skip
    assert path.read_bytes() == before


# ---- C9a item 9: the preview checks the choice too


def test_the_preview_refuses_a_choice_for_another_act(tmp_path):
    world(tmp_path)
    before = old_counts()
    wrong = command(
        "adopt", "--choice", json.dumps(
            {
                "question": "Adopt this project?",
                "shown": [{"label": "Adopt", "act": "close"}],
                "selected": "Adopt",
            }
        ),
        "--agent", AGENT, code=7,
    )  # fmt: skip
    assert wrong["error"]["code"] == "CHOICE_MISMATCH"
    assert old_counts() == before
    assert scalar("SELECT count(*) FROM user_words") == 0


def test_a_new_model_decision_still_answers_after_adopt(tmp_path):
    """C11a: the C9 retirement is for the old `DQ-` ids only. A `DSN-` Decision
    answers, reopens and withdraws through the same command after adoption."""
    adopted(tmp_path)
    made = m(
        "decision", "new", "--title", "Placeholder decision after adopt",
        "--question", "Which invented option after adopt?",
        "--option", "a=First invented option.",
        "--option", "b=Second invented option.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    ident = made["data"]["decision"]["id"]
    assert ident.startswith("DSN-")
    answered = m(
        "decision", "answer", ident, "--option", "a",
        "--quote", "Take the first invented option after adopt.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert answered["data"]["decision"]["status"] == "decided"
    reopened = m(
        "decision", "reopen", ident,
        "--quote", "Reopen it on my words after adopt.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert reopened["data"]["decision"]["status"] == "open"
    withdrawn = m(
        "decision", "withdraw", ident,
        "--reason", "The invented question no longer stands.",
        "--agent", AGENT, "--apply",
    )  # fmt: skip
    assert withdrawn["ok"] is True
    # The old ids are retired as before; `decision add` and `decision rule` too.
    for args in (
        ("decision", "answer", "DQ-0001", "--quote", "the placeholder"),
        ("decision", "reopen", "DQ-0001", "--reason", "invented"),
        ("decision", "withdraw", "DQ-0001", "--reason", "invented"),
    ):
        body = m(*args, code=2)
        assert body["error"]["code"] == "RETIRED_COMMAND", args
        assert body["error"]["details"]["useInstead"]


def test_new_model_page_acts_work_after_adopt(tmp_path):
    """Adopted, the page's acts on the new model's records keep working, each
    on one row of the user's words, and the page closes a round on the
    user's click; the old page writes stay retired."""
    from expnote.research import methodology_store as ms

    adopted(tmp_path)
    with AnnotationStore.open("mockid") as store:
        rul = ms.propose_ruling(
            store,
            set_key="subject",
            title="Placeholder ruling after adopt",
            body="The invented subject after adopt.",
            proposed_in=MAP_TOPIC,
            by=f"agent:{AGENT}",
        )
        dsn = ms.new_decision(
            store,
            title="Placeholder decision after adopt",
            question="Which invented option after adopt?",
            options=[("a", "First invented option."), ("b", "Second invented option.")],
            by=f"agent:{AGENT}",
        )
    client, headers = web()
    page_url = "/api/research/projects/mockid/methodology"
    page = client.get(page_url).json()["data"]
    assert page["adopted"] is True
    card = next(
        c for s in page["rulings"]["sets"] for c in s["rulings"] if c["id"] == rul
    )
    shown = {
        **{
            key: card["pending"][key]
            for key in ("textId", "action", "body", "reason", "proposedIn", "merges")
        },
        "text": card["text"],
    }

    def words_count():
        return rows("SELECT count(*) AS n FROM user_words")[0]["n"]

    before = words_count()
    approved = client.post(
        f"{page_url}/rulings/{rul}/approve", headers=headers, json={"shown": shown}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["ruling"]["state"] == "in-force"
    card = next(c for c in page["decisions"]["open"] if c["id"] == dsn)
    answered = client.post(
        f"{page_url}/decisions/{dsn}/answer",
        headers=headers,
        json={
            "option": "a",
            "shown": {
                "version": card["version"],
                "status": card["status"],
                "question": card["question"],
                "chosen": None,
                "options": [
                    {"label": o["label"], "text": o["text"]} for o in card["options"]
                ],
                "willSupersede": card["willSupersede"],
            },
        },
    )
    assert answered.status_code == 200, answered.text
    assert words_count() == before + 2
    # The page's round close: one row of words, the round points at it, and
    # the bundle step runs after the commit (no directory set: a warning).
    base = "/api/research/projects/mockid/discussions"
    open_round = rows(
        "SELECT round_no FROM discussion_rounds WHERE topic_id=? AND status='open'",
        MAP_TOPIC,
    )
    if not open_round:
        command("round", "open", "--topic", MAP_TOPIC, "--apply")
        open_round = rows(
            "SELECT round_no FROM discussion_rounds WHERE topic_id=? AND status='open'",
            MAP_TOPIC,
        )
    closed = client.post(
        f"{base}/topics/{MAP_TOPIC}/rounds/close",
        headers=headers,
        json={"round": open_round[0]["round_no"], "note": "done"},
    )
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert words_count() == before + 3
    assert body["data"]["round"]["close_words"] == body["data"]["words"]["wordsId"]
    assert body["data"]["export"] == {"written": False, "reason": "EXPORT_DIR_UNSET"}
    assert any(w["code"] == "EXPORT_DIR_UNSET" for w in body["warnings"])
    # The old model's page writes stay retired.
    refused = client.post(
        f"{base}/topics/{MAP_TOPIC}/decisions/DQ-0001/answer",
        headers=headers,
        json={"option": "a"},
    ).json()
    assert refused["error"]["code"] == "RETIRED_ENDPOINT"
    assert words_count() == before + 3


# ---- C8b: the pages of an adopted project


def test_adopted_pages_count_no_archived_row_and_show_the_archive(tmp_path):
    """Adopted, nothing archived waits for the user: the topic and home
    payloads count no archived row, an archived old question or ruling is
    marked with what replaced it, a document's archived annotations stay on
    their version marked read-only, a record's thread comes with it, and an
    old ruling's detail names its archive record and offers no review. The
    pages render it all read-only (`archive_pages.mjs`)."""
    from test_load import batch, write_file
    from test_methodology_split import _node

    made = world(tmp_path)
    client, headers = web()
    base = "/api/research/projects/mockid"
    p = f"{base}/discussions"
    before = client.get(f"{p}/topics/{OTHER_TOPIC}").json()["data"]
    (dq,) = before["decisions"]
    assert (dq["status"], dq["archived"]) == ("open", False)
    assert before["needs_you"]["decisions"] == [dq["id"]]
    home = client.get(f"{base}/home").json()["data"]["methodology"]
    assert {t["id"]: t["needsYou"] for t in home["topics"]}[OTHER_TOPIC] >= 1

    command("adopt", "--quote", WORDS, "--agent", AGENT, "--apply")
    loaded = m("load", str(write_file(tmp_path, batch(made))), "--agent", AGENT,
               "--apply")  # fmt: skip
    assert loaded["ok"], loaded
    old = made["ruling"]["id"]
    (dsn,) = [
        r["rec_id"]
        for r in rows(
            "SELECT rec_id FROM method_decisions WHERE title=?", "Placeholder decision"
        )
    ]
    topics = {
        t: client.get(f"{p}/topics/{t}").json()["data"]
        for t in (MAP_TOPIC, OTHER_TOPIC)
    }
    for topic in topics.values():
        assert topic["needs_you"]["count"] == 0
        assert topic["awaiting_user_count"] == 0
        assert topic["unconfirmed"] == []
        archived = {r["rec_id"] for r in rows("SELECT rec_id FROM archive_marks")}
        assert not [a for a in topic["open_feedback"] if a["id"] in archived]
    (dq,) = topics[OTHER_TOPIC]["decisions"]
    assert dq["archived"] is True and dq["archiveId"] == dq["id"]
    assert dq["successors"]["none"] is True
    ruling = next(
        r
        for r in topics[MAP_TOPIC]["ruling_history"] + topics[MAP_TOPIC]["rulings"]
        if r["id"] == old
    )
    assert ruling["archived"] is True and ruling["archiveId"] == old
    successors = ruling["successors"]
    assert dsn in [s["id"] for s in successors["supersedes"]]
    assert len(successors["supersedes"]) == 2
    assert successors["agreements"] and successors["terms"]
    home = client.get(f"{base}/home").json()["data"]["methodology"]
    for t in home["topics"]:
        assert (t["needsYou"], t["undecided"], t["toConfirm"]) == (0, 0, 0), t
    for t in client.get(p).json()["data"]["rounds"]:
        assert (t["awaiting_user_count"], t["unconfirmed_count"]) == (0, 0), t

    # A document page: the annotations of the version shown, archived ones marked.
    ann = _archived_annotation()
    (where,) = rows("SELECT doc_id, version_seq FROM annotations WHERE id=?", ann)
    document = client.get(
        f"{p}/docs/{where['doc_id']}", params={"version": where["version_seq"]}
    ).json()
    shown = {a["id"]: a for a in document["data"]["annotations"]}
    assert shown[ann]["archived"] is True
    assert all(a["archived"] for a in shown.values() if a["visibility"] == "published")

    # A record's page: an annotation with its thread; the archive and successors.
    record = client.get(f"{base}/methodology/records/{ann}").json()["data"]
    assert record["archive"]["table"] == "annotations"
    assert len(record["replies"]) == scalar(
        "SELECT count(*) FROM annotation_replies WHERE annotation_id=?", ann
    )

    # An old ruling's detail names its archive record and offers no review.
    number = int(old.rsplit("-", 1)[1])
    detail = client.get(f"{base}/decisions/{number}").json()["data"]["decision"]
    assert detail["methodology"]["archive"] == old
    assert "review" not in detail["methodology"]
    # A retired confirmation says what to use instead.
    refused = client.post(
        f"{p}/confirmations", headers=headers,
        json={"target": f"decision:research:{number}", "state": "rejected"},
    ).json()  # fmt: skip
    assert refused["error"]["code"] == "RETIRED_ENDPOINT"
    assert "confirmation is retired" not in refused["error"]["remediation"]
    assert "methodology page" in refused["error"]["remediation"]

    m_url = f"{base}/methodology"
    path = tmp_path / "archive_pages.json"
    path.write_text(
        json.dumps(
            {
                "ids": {
                    "dq": dq["id"],
                    "old": old,
                    "dsn": dsn,
                    "ann": ann,
                    "number": number,
                    "otherTopic": OTHER_TOPIC,
                    "mapTopic": MAP_TOPIC,
                },
                "topics": topics,
                "page": client.get(m_url).json(),
                "document": document,
                "detail": client.get(f"{base}/decisions/{number}").json(),
                "records": {
                    ident: client.get(f"{m_url}/records/{ident}").json()
                    for ident in (dq["id"], old, ann, dsn)
                },
                "trace": client.get(f"{m_url}/trace/{dsn}").json(),
            }
        )  # fmt: skip
    )
    _node("archive_pages.mjs", {"PAGES_PAYLOAD": str(path)})


# ---------------------------------------------------------------- map


def test_map_without_options_reads_the_topic_map_before_adopt(tmp_path):
    # Not adopted, no record of the new model: `map` keeps reading a topic's
    # map, its topic inferred as before (two topics here: it must be named).
    world(tmp_path)
    bare = command("map", code=2)
    assert bare["error"]["code"] == "USAGE_TOPIC_REQUIRED"
    named = command("map", "--topic", MAP_TOPIC)["data"]
    assert [n["node_id"] for n in named["nodes"]] == ["N1", "N2"]
    assert "archived" not in named and "orphans" not in named
    # Asking for the generated map by its own options reads it.
    generated = command("map", "--all")["data"]
    assert set(generated) == {"nodes", "edges", "orphans"}


def test_map_after_adopt_reads_the_generated_map_and_the_archived_topic_map(
    tmp_path,
):
    adopted(tmp_path)
    generated = command("map")["data"]
    assert set(generated) == {"nodes", "edges", "orphans"}
    assert generated == m("map")["data"]
    text = invoke("discuss", "map", "--format", "mermaid")
    assert text.exit_code == 0 and text.stdout.startswith("flowchart TD")
    old = command("map", "--topic", MAP_TOPIC)["data"]
    assert old["archived"] is True
    assert [n["node_id"] for n in old["nodes"]] == ["N1", "N2"]
    since = command("map", "--topic", MAP_TOPIC, "--since-round", "1")["data"]
    assert since["archived"] is True


def test_map_refuses_generated_map_options_with_a_topic(tmp_path):
    world(tmp_path)
    for args in (
        ("--topic", MAP_TOPIC, "--with-sources"),
        ("--topic", MAP_TOPIC, "--all"),
        ("--since-round", "1", "--with-sources"),
        ("--since-round", "1", "--all"),
    ):
        body = command("map", *args, code=2)
        assert body["error"]["code"] == "USAGE_BAD_OPTION", args


def test_map_of_a_fresh_project_is_the_generated_map(tmp_path):
    from writekit import registered_vault

    registered_vault(tmp_path)
    assert command("map")["data"] == {"nodes": [], "edges": [], "orphans": []}


def test_the_old_page_marks_are_retired_by_name_and_the_rest_stays_live(tmp_path):
    adopted(tmp_path)
    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    ann = _archived_annotation()
    for path, body in (
        (f"{base}/annotations/{ann}/handled", {"handled": True}),
        (f"{base}/topics/{MAP_TOPIC}/handled", {"handled": True}),
        (f"{base}/annotations/{ann}/attribute", {"mine": True}),
    ):
        payload = client.post(path, headers=headers, json=body).json()
        assert payload["ok"] is False, (path, payload)
        assert payload["error"]["code"] == "RETIRED_ENDPOINT", (path, payload)
        assert payload["error"]["details"]["useInstead"]
    # `status` and `comments` are not retired by name: an archived annotation
    # is still refused by the archive's own rule, a plain comment still works.
    status = client.post(
        f"{base}/annotations/{ann}/status", headers=headers, json={"status": "done"}
    ).json()
    assert status["ok"] is False
    assert status["error"]["code"] != "RETIRED_ENDPOINT"
    comment = client.post(
        f"{base}/topics/{MAP_TOPIC}/comments",
        headers=headers,
        json={"body": "A placeholder remark.", "kind": "comment"},
    )
    assert comment.status_code == 200, comment.text


def test_every_retired_endpoint_says_what_to_do_in_a_sentence():
    from expnote.research.methodology_adopt import (
        RETIRED_COMMANDS,
        RETIRED_ENDPOINTS,
        retired_command,
        retired_endpoint,
    )

    for action, text in RETIRED_ENDPOINTS.items():
        error = retired_endpoint(action)
        assert error.remediation == text == error.details["useInstead"]
        assert text[0].isupper() and text.endswith("."), action
        assert not text.startswith("use ") and " is retired is" not in text
        for broken in ("use confirmation", "use an approval", "use the topic map"):
            assert broken not in error.remediation, action
    fallback = retired_endpoint("nothing-like-it")
    assert fallback.remediation == "Use the methodology page."
    for path in RETIRED_COMMANDS:
        assert not retired_command(path).remediation.startswith("use the roadmap")


def test_a_retired_page_endpoint_answers_with_its_sentence_over_http(tmp_path):
    adopted(tmp_path)
    from expnote.research.methodology_adopt import RETIRED_ENDPOINTS

    client, headers = web()
    base = "/api/research/projects/mockid/discussions"
    ann = _archived_annotation()
    sent = {
        "map-comment": (f"/topics/{MAP_TOPIC}/map/N1/comment", {}),
        "map-rule": (f"/topics/{MAP_TOPIC}/map/N1/rule", {}),
        "decision-answer": (f"/topics/{MAP_TOPIC}/decisions/D1/answer", {}),
        "ask-back": (f"/topics/{MAP_TOPIC}/decisions/D1/ask-back", {}),
        "main-statement": ("/main-decisions/M1/statement", {}),
        "review-delegation": ("/review-delegation", {}),
        "review-flag": ("/review-flags", {}),
        "confirm-all": (f"/topics/{MAP_TOPIC}/confirm-all", {}),
        "confirmations": ("/confirmations", {}),
        "approve": (f"/rounds/{MAP_TOPIC}/approve", {}),
        "decide": (f"/annotations/{ann}/decide", {"decided": "Placeholder."}),
        "comments-approval": (
            f"/topics/{MAP_TOPIC}/comments",
            {"body": "Placeholder.", "kind": "approval"},
        ),
        "handled": (f"/annotations/{ann}/handled", {"handled": True}),
        "topic-handled": (f"/topics/{MAP_TOPIC}/handled", {"handled": True}),
        "attribute": (f"/annotations/{ann}/attribute", {"mine": True}),
    }
    # Every old endpoint is retired; the Overview actions are retired too
    # (they have no old HTTP route in `sent`, so they are not posted here).
    assert set(sent) <= set(RETIRED_ENDPOINTS)
    assert {"overview-annotate", "overview-record-version"} <= set(
        RETIRED_ENDPOINTS
    )
    for action, (path, body) in sent.items():
        payload = client.post(base + path, headers=headers, json=body).json()
        error = payload["error"]
        assert error["code"] == "RETIRED_ENDPOINT", (action, payload)
        text = RETIRED_ENDPOINTS[action]
        assert error["remediation"] == text == error["details"]["useInstead"], action
        assert error["details"]["retired"] == action
        assert text[0].isupper() and text.endswith("."), action

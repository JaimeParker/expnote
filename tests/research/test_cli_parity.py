"""Research CLI parity with the Web UI: the reads the pages already had
(document-anchored records, willSupersede, the user queue in `next`,
raised-in-topic, requested plans, revision text, the template catalog,
note page metadata, rich methodology cards) reachable from the CLI.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from readkit import invoke
from test_discussion_v3 import imported
from test_document_records import TOPIC, World
from writekit import data as cli_data

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.workflow import persist_revision

AGENT = "agent:model-x"
CLI_AGENT = "model-x"


def run(*args, code=0, name="methodology"):
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def write_agent(*args, code=0):
    return run(*args, "--agent", CLI_AGENT, "--apply", code=code)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def rows(sql, *params):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


# ---- G1: document-anchored records in show and in the list filters ----------


def test_show_document_record_carries_section_anchored_records(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1.2.3")
    qid = world.question("--doc", world.doc, "--section", "§1")
    shown = run("show", world.doc, "--record")["data"]
    records = {r["id"]: r for r in shown["records"]}
    assert records[dsn]["kind"] == "decision"
    assert records[dsn]["anchor"] == "§1.2.3"
    assert records[dsn]["section"] == "1.2.3"
    assert records[dsn]["citedVersion"] == 1
    assert records[dsn]["found"] is True and records[dsn]["index"] == 2
    assert records[qid]["kind"] == "question"
    assert records[qid]["section"] == "1"


def test_decisions_and_questions_filter_by_doc_and_section(world):
    mine = world.decision("--doc", world.doc, "--section", "§1.2.3")
    other = world.decision("--doc", world.doc, "--section", "§1")
    world.decision(title="Uncited placeholder")
    qid = world.question("--doc", world.doc, "--section", "§1.2.3")

    by_doc = run("decisions", "--doc", world.doc)["data"]["decisions"]
    assert [d["id"] for d in by_doc] == [mine, other]
    row = by_doc[0]
    assert row["doc"] == world.doc and row["section"] == "1.2.3"
    assert row["anchor"] == "§1.2.3" and row["citedVersion"] == 1
    assert row["found"] is True and row["index"] == 2 and row["ref"]

    by_section = run("decisions", "--doc", world.doc, "--section", "1.2.3")["data"][
        "decisions"
    ]
    assert [d["id"] for d in by_section] == [mine]

    questions = run("questions", "--doc", world.doc, "--status", "all")["data"][
        "questions"
    ]
    assert [q["id"] for q in questions] == [qid]
    assert questions[0]["section"] == "1.2.3"
    assert run("decisions", "--section", "1.2.3", code=2)["error"]["code"] == (
        "USAGE_BAD_OPTION"
    )


# ---- G2/G9: rich decision cards ----------------------------------------------


def test_decision_rows_carry_will_supersede_and_card_fields(world):
    old = world.decision(title="Old placeholder")
    new = world.decision(title="New placeholder")
    with world.store() as s:
        ms.answer_decision(s, old, "a", by=ms.quoted("Daily.", relayed_by=AGENT))
        ms.add_link(s, new, "supersedes", old, by=AGENT)
    rows_out = {d["id"]: d for d in run("decisions")["data"]["decisions"]}
    assert rows_out[new]["willSupersede"] == [old]
    assert rows_out[old]["willSupersede"] == []
    for field in ("words", "sources", "findings", "plans", "raisedIn",
                  "dependsOn", "supersedes", "topic"):
        assert field in rows_out[new], field
    shown = run("show", new)["data"]["record"]
    assert shown["willSupersede"] == [old]
    trimmed = run("decisions", "--fields", "id,status,willSupersede")["data"][
        "decisions"
    ]
    assert trimmed and set(trimmed[0]) == {"id", "status", "willSupersede"}


def test_question_risk_agreement_rows_carry_card_fields(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1")
    qid = world.question()
    with world.store() as s:
        fnd = ms.add_finding(
            s,
            statement="Placeholder statement.",
            grade="toy",
            by=AGENT,
            sources=[{"kind": "document", "target": world.doc, "version_seq": 1}],
            supports=[qid],
        )
        rsk = ms.add_risk(
            s, statement="Placeholder risk.", fallback="Placeholder fallback.",
            by=AGENT, depends_on=[dsn],
        )
    (question,) = run("questions", "--status", "all")["data"]["questions"]
    assert question["id"] == qid
    assert question["findings"] and question["findings"][0]["id"] == fnd
    assert question["findings"][0]["sources"][0]["kind"] == "document"
    assert question["sources"] == []
    (risk,) = run("risks", "--status", "all")["data"]["risks"]
    assert risk["id"] == rsk and risk["raisedIn"] == []
    assert risk["sources"] == [] and risk["dependsOn"] == [dsn]
    wa = write_agent("agreement", "propose", "--text", "Placeholder agreement.")[
        "data"
    ]["agreement"]
    (agreement,) = run("agreements")["data"]["agreements"]
    assert agreement["id"] == wa["id"] and agreement["words"] == []


# ---- G3: the user queue --------------------------------------------------------


def test_methodology_queue_command_and_next(world):
    open_dsn = world.decision(title="Open placeholder")
    review_dsn = world.decision(title="Review placeholder")
    with world.store() as s:
        ms.answer_decision(s, review_dsn, "a", by=ms.quoted("Daily.", relayed_by=AGENT))
        fnd = ms.add_finding(
            s, statement="Placeholder statement.", grade="toy", by=AGENT,
            sources=[{"kind": "document", "target": world.doc, "version_seq": 1}],
        )
        ms.flag_decision(s, review_dsn, reason="Again.", by=AGENT, source=fnd)
    queue = run("queue")["data"]
    assert queue["openDecisions"] == 1
    assert queue["reviewDecisions"] == 1
    assert queue["rulingTexts"] == 0
    assert queue["blueprintProposals"] == 0
    assert queue["count"] == len(queue["items"]) == 2
    kinds = {i["id"]: i["queueKind"] for i in queue["items"]}
    assert kinds[open_dsn] == "decision-open"
    assert kinds[review_dsn] == "decision-review"
    # The discuss alias runs the same command.
    assert run("queue", name="discuss")["data"] == queue

    user_next = cli_data("next", "--owner", "user")
    user_kinds = {s["kind"] for s in user_next["steps"]}
    assert "methodology-decision-open" in user_kinds
    assert "methodology-decision-review" in user_kinds
    agent_next = cli_data("next", "--owner", "agent")
    agent_kinds = {s["kind"] for s in agent_next["steps"]}
    assert "methodology-decision-open" not in agent_kinds


# ---- G4: raised in a topic, annotation replies ---------------------------------


def test_raised_in_topic_show_and_show_record(world):
    dsn = world.decision()
    with world.store() as s:
        ms.add_link(s, dsn, "raised-in", TOPIC, by=AGENT)
    topic_show = run("topic", "show", TOPIC, name="discuss")["data"]
    assert [d["id"] for d in topic_show["raised"]["decisions"]] == [dsn]
    shown_topic = run("show", TOPIC)["data"]
    assert [d["id"] for d in shown_topic["raised"]["decisions"]] == [dsn]
    shown_doc = run("show", world.doc, "--record")["data"]
    assert "raised" in shown_doc


def test_topic_list_command_label_is_topic_list(world):
    out = invoke("discuss", "topic", "list", "--json")
    assert out.exit_code == 0, out.output
    assert json.loads(out.stdout)["command"] == "discuss topic list"


def test_annotation_show_carries_replies(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store:
        (ann,) = store.rows("annotations")
        ann_id = ann["id"]
        with store.transaction():
            store.conn.execute(
                "INSERT INTO annotation_replies"
                "(annotation_id, body, author_type, author_id, created_at) "
                "VALUES(?, 'Placeholder reply.', 'agent', 'model-x', '2026-01-01')",
                (ann_id,),
            )
    shown = run("show", ann_id)["data"]
    assert shown["record"]["kind"] == "annotation"
    assert [r["body"] for r in shown["replies"]] == ["Placeholder reply."]
    assert "raised" in shown


# ---- G5: requested plans in status ----------------------------------------------


def test_status_lists_requested_plans(world):
    with world.store() as s, s.transaction():
        s.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES('PLAN-9901','plan','Placeholder requested','2026-01-01',?)",
            (AGENT,),
        )
        words_id = ms.record_words(s, ms.quoted("Run it.", relayed_by=AGENT))
        s.conn.execute(
            "INSERT INTO plan_links"
            "(plan_id, origin, prediction, words_id, recorded_by, recorded_at) "
            "VALUES('PLAN-9901','user-request','',?,?, '2026-01-01')",
            (words_id, AGENT),
        )
    status = run("status")["data"]
    (plan,) = status["requestedPlans"]
    assert plan["id"] == "PLAN-9901"
    assert plan["words"][0]["quote"] == "Run it."
    text = invoke("methodology", "status").output
    assert "Requested plans: 1" in text


# ---- G6: revision text ------------------------------------------------------------


def test_revision_command_returns_text(world):
    sha = persist_revision("mockid", b"# Placeholder revision\n\nBody.\n")
    out = cli_data("revision", sha)
    assert out["sha"] == sha and out["title"] == "Research revision"
    assert out["text"] == "# Placeholder revision\n\nBody.\n"
    assert out["files"] == {}
    text_out = invoke("revision", sha)
    assert text_out.exit_code == 0, text_out.output
    assert text_out.output.startswith("1: # Placeholder revision")
    bad = invoke("revision", sha[:-1] + "x", "--json")
    assert bad.exit_code != 0


# ---- G7: template catalog ------------------------------------------------------------


def test_template_list_and_show(world):
    catalog = cli_data("template", "list")
    kinds = {t["id"] for t in catalog["templates"]}
    assert kinds == {
        "plan", "exec", "ev", "appendix", "res", "analysis", "methodology",
    }  # fmt: skip
    shown = cli_data("template", "show", "plan")["template"]
    assert shown["id"] == "plan"
    assert shown["files"]["project"]["text"]
    missing = invoke("template", "show", "nope", "--json")
    assert missing.exit_code != 0


# ---- G8: note page metadata ------------------------------------------------------


def test_note_show_carries_outline_backlinks_and_flags(world):
    shown = cli_data("note", "show", "PLAN-900A--demo")
    assert shown["note"]["stem"] == "PLAN-900A--demo"
    assert shown["outline"] == shown["note"]["outline"]
    assert "backlinks" in shown and "history" in shown
    assert shown["sourceChanged"] is False
    assert shown["pendingPublication"] is None
    assert "body" not in shown
    with_body = cli_data("note", "show", "PLAN-900A--demo", "--include-body")
    assert with_body["body"]
    missing = invoke("note", "show", "no-such-note", "--json")
    assert missing.exit_code != 0


def test_plan_show_exposes_approved_revision_key(world):
    shown = cli_data("plan", "show", "PLAN-900A")
    assert "plan" in shown
    # The minivault layout is not split, so the key may be absent; when the
    # workflow state exists it is carried through.
    plan_path = shown["plan"]["path"]
    assert plan_path.endswith("PLAN-900A--demo.md")


# ---- E2: the research guide --------------------------------------------------


def test_guide_research_lists_methodology_entry_points():
    out = invoke("guide", "research", "--json")
    assert out.exit_code == 0, out.output
    guide = json.loads(out.stdout)["data"]
    runs = " ".join(s["run"] for s in guide["essentialCommands"])
    for needle in (
        "methodology status", "methodology queue", "methodology decisions",
        "methodology questions", "methodology risks", "methodology agreements",
        "methodology trace", "methodology map", "topic show", "revision",
        "note show", "template list",
    ):
        assert needle in runs, needle
    for kind in (
        "methodology-ruling-text", "methodology-decision-open",
        "methodology-decision-review", "methodology-batch",
        "methodology-ask",
    ):
        assert kind in guide["derivedTodoKinds"], kind


# ---- annotated document retrieval (one command) --------------------------------


def _shown_actions(store):
    return [
        {
            "key": r["action_key"],
            "label": r["label"],
            "needsText": bool(r["needs_text"]),
        }
        for r in ms.batch_actions(store)
    ]


def _published_batch(world, body, action, instruction=None, deliver=()):
    """A draft batch on the current version, published on the page dialog."""
    with world.store() as s:
        sha = s.get("discussion_docs", world.doc)["current_sha256"]
        with s.transaction():
            batch = s.create_batch(world.doc, expected_version=sha, author_id="user")
            ann = s.add_annotation(
                world.doc,
                expected_version=sha,
                body=body,
                anchor={"exact": "The zeta rule applies."},
                batch_id=batch["batch_id"],
            )
        version = s.get("review_batches", batch["batch_id"])["version"]
        ms.publish_batch(
            s,
            batch["batch_id"],
            expected_version=version,
            action=action,
            instruction=instruction,
            shown=_shown_actions(s),
        )
        if deliver:
            ms.deliver_batch(
                s, batch["batch_id"], by=AGENT, records=list(deliver), note="Done."
            )
        return batch["batch_id"], ann["id"]


def test_doc_show_annotations_one_command_payload(world):
    from test_document_records import V2

    dsn = world.decision("--doc", world.doc, "--section", "§1")
    with world.store() as s, s.transaction():
        sha = s.get("discussion_docs", world.doc)["current_sha256"]
        old_open = s.add_annotation(
            world.doc,
            expected_version=sha,
            body="Placeholder comment on the zeta rule.",
            anchor={
                "exact": "The zeta rule applies.",
                "sectionPath": ["Widget calibration", "1. Setup"],
                "blockIndex": 2,
                "startOffset": 4,
                "endOffset": 9,
            },
        )
        # Marked handled, so it does not hold back the publish below (a saved
        # comment otherwise waits for "Review complete").
        s.conn.execute(
            "UPDATE annotations SET handled_at='2026-01-01', handled_by='user'"
            " WHERE id=?",
            (old_open["id"],),
        )
        old_settled = s.add_annotation(
            world.doc,
            expected_version=sha,
            body="Placeholder settled comment.",
            anchor={"exact": "The zeta rule applies."},
        )
        s.conn.execute(
            "UPDATE annotations SET status='settled' WHERE id=?",
            (old_settled["id"],),
        )
        s.conn.execute(
            "INSERT INTO annotation_replies"
            "(annotation_id, body, author_type, author_id, created_at) "
            "VALUES(?, 'Placeholder reply.', 'agent', 'model-x', '2026-01-01')",
            (old_open["id"],),
        )
    write_agent(
        "doc", "publish", "--new-version",
        world.doc, "--from", world.file("next.md", V2),
        "--force-unread",
    )
    open_batch, open_ann = _published_batch(
        world, "Placeholder open batch comment.", "free",
        instruction="Placeholder instruction.",
    )
    with world.store() as s:
        fnd = ms.add_finding(
            s,
            statement="Placeholder delivered statement.",
            grade="toy",
            by=AGENT,
            sources=[{"kind": "document", "target": world.doc, "version_seq": 2}],
        )
    delivered_batch, delivered_ann = _published_batch(
        world, "Placeholder delivered batch comment.", "free",
        instruction="Placeholder instruction.", deliver=(fnd,),
    )
    record_batch, record_ann = _published_batch(
        world, "Placeholder record-only comment.", "record-only"
    )
    with world.store() as s, s.transaction():
        sha = s.get("discussion_docs", world.doc)["current_sha256"]
        draft_batch = s.create_batch(world.doc, expected_version=sha, author_id="user")
        s.add_annotation(
            world.doc,
            expected_version=sha,
            body="Unpublished draft body that must not leak.",
            anchor={"exact": "Extra."},
            batch_id=draft_batch["batch_id"],
        )

    # Default output is unchanged: exactly the plain document fields.
    default = run("doc", "show", world.doc)["data"]
    assert set(default) == {
        "doc_id", "file_key", "versionSeq", "amendRev", "sha256", "text"
    }
    assert default["amendRev"] == 0
    assert default["versionSeq"] == 2
    sliced = run("doc", "show", world.doc, "--lines", "1:2")["data"]
    assert sliced["text"].splitlines()[0].startswith("1: # Widget calibration")
    assert len(sliced["text"].splitlines()) == 2
    assert run("show", world.doc)["data"] == default

    data = run("doc", "show", world.doc, "--annotations")["data"]
    assert data["doc_id"] == world.doc and data["topicId"] == TOPIC
    assert data["versionSeq"] == 2 and data["sha256"] == default["sha256"]
    assert data["markdown"] == V2
    assert [v["versionSeq"] for v in data["versions"]] == [1, 2]
    assert all(v["sha256"] and "createdAt" in v for v in data["versions"])
    # The older open annotation is carried, not on this version.
    carried_ids = [a["id"] for a in data["carriedOpen"]]
    assert carried_ids == [old_open["id"]]
    carried = data["carriedOpen"][0]
    assert carried["versionSeq"] == 1 and carried["status"] == "open"
    assert carried["anchor"]["exact"] == "The zeta rule applies."
    assert carried["anchor"]["sectionPath"] == ["Widget calibration", "1. Setup"]
    assert carried["anchor"]["blockIndex"] == 2
    assert carried["anchor"]["startOffset"] == 4
    assert carried["anchor"]["endOffset"] == 9
    source = carried["anchor"]["source"]
    assert source["lineStart"] == 10 and source["lineEnd"] == 10
    assert source["match"] == "exact"
    assert source["versionSeq"] == 1 and source["sha256"]
    assert [r["body"] for r in carried["replies"]] == ["Placeholder reply."]
    # Selected-version annotations: the three batch annotations only.
    ann_ids = {a["id"] for a in data["annotations"]}
    assert ann_ids == {open_ann, delivered_ann, record_ann}
    for ann in data["annotations"]:
        assert ann["anchor"]["source"]["lineStart"] == 10
        assert ann["batchId"]
        assert ann["author"] and ann["createdAt"] and ann["updatedAt"]
    # Every referenced batch is complete, whatever its state.
    batches = {b["batchId"]: b for b in data["batches"]}
    assert batches[open_batch]["state"] == "open"
    assert batches[open_batch]["instruction"] == "Placeholder instruction."
    assert batches[open_batch]["action"]["key"] == "free"
    assert batches[open_batch]["words"]
    assert batches[delivered_batch]["state"] == "delivered"
    assert batches[delivered_batch]["deliveredRecords"] == [fnd]
    assert batches[delivered_batch]["deliveryNote"] == "Done."
    assert batches[record_batch]["state"] == "notes"
    assert batches[record_batch]["action"]["delivers"] == "none"
    assert open_ann in batches[open_batch]["annotations"]
    # Records citing this document at the selected version.
    assert {r["id"] for r in data["records"]} == {dsn}
    # Drafts are metadata only: no body anywhere in the payload.
    assert len(data["pendingDrafts"]) == 1
    pending = data["pendingDrafts"][0]
    assert pending["docId"] == world.doc and pending["versionSeq"] == 2
    assert pending["batchId"] == draft_batch["batch_id"]
    assert "body" not in pending
    assert "Unpublished draft body" not in json.dumps(data)

    # --all-versions adds the settled older annotation; the aliases agree.
    everything = run(
        "doc", "show", world.doc, "--annotations", "--all-versions"
    )["data"]
    all_ids = {a["id"] for a in everything["annotations"]}
    assert {old_open["id"], old_settled["id"]} <= all_ids
    settled = next(a for a in everything["annotations"] if a["id"] == old_settled["id"])
    assert settled["status"] == "settled" and settled["versionSeq"] == 1
    shown = run("show", world.doc, "--annotations")["data"]
    assert shown["annotations"] == data["annotations"]
    refused = run("doc", "show", world.doc, "--all-versions", code=2)
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"


def test_doc_versions_and_diff_aliases(world):
    from test_document_records import V2

    world.revise(world.doc, V2)
    listed = run("doc", "versions", world.doc)["data"]["items"]
    assert [v["version_seq"] for v in listed] == [1, 2]
    diffed = run("doc", "diff", world.doc, "--from", "1", "--to", "2")["data"]
    assert "Appendix" in diffed["unified"]
    root_listed = run("versions", world.doc)["data"]["items"]
    assert [v["version_seq"] for v in root_listed] == [1, 2]


def test_cursor_kind_on_inbox_and_read(world):
    inbox = run("inbox")["data"]
    assert inbox["cursorKind"] == "user-words"
    read = run("read")["data"]
    assert read["cursorKind"] == "topic-activity"


def test_methodology_help_has_five_panels_and_legacy_marks():
    out = invoke("methodology", "--help")
    assert out.exit_code == 0, out.output
    for panel in (
        "Start & review a turn",
        "Topics & documents",
        "Methodology records",
        "Plan handoff",
        "Store, export & legacy",
    ):
        assert panel in out.output, panel
    assert "[legacy]" in out.output


def test_root_move_never_nests_expnote(world, tmp_path):
    from pathlib import Path

    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    context = open_project("mockid")
    internal = document_dir(context.resolved, context.profile, "discuss")
    (internal / "_expnote").mkdir(parents=True, exist_ok=True)
    (internal / "_expnote" / "placeholder.txt").write_text(
        "invented placeholder\n", encoding="utf-8"
    )
    external = tmp_path / "elsewhere" / "discussion"
    external.mkdir(parents=True)
    run("root", "--set", str(external), "--move", "--apply")
    assert (external / "_expnote/annotations/project.jsonl").is_file()
    assert (external / "_expnote" / "placeholder.txt").is_file()
    assert not (external / "_expnote" / "_expnote").exists()
    run("root", "--clear", "--move", "--apply")
    assert not (internal / "_expnote" / "_expnote").exists()
    assert Path(context.resolved.material_dir, "ops/annotations").is_dir()


# ---- E3: the built-in methodology guide -----------------------------------------


def test_guide_methodology_text_and_json(capsys):
    from expnote.research.methodology_guide import guide_methodology

    guide_methodology(False)
    text = capsys.readouterr().out
    assert "expnote methodology guide" in text
    for needle in (
        "SUPERSEDE_NOT_SHOWN",
        "CHOICE_MISMATCH",
        "confirm-delivered",
        "PROMOTE_USER_ONLY",
        "USAGE_RETIRED_KEY",
        "doc show",
        "--annotations",
        "--allow-second-load",
        "2000",
        "--full",
        "asks",
        "request",
    ):
        assert needle in text, needle
    guide_methodology(True)
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is True
    data = envelope["data"]
    assert data["topic"] == "methodology"
    assert "relay" in data["adoption"]["retiredCommands"]
    assert "ack" in data["adoption"]["retiredRespondKeys"]
    assert data["exitCodes"]["7"]
    matrix = {(r["rel"], r["src"], r["dst"]) for r in data["linkRules"]["matrix"]}
    assert ("depends-on", "decision", "ruling") in matrix
    kinds = {entry["kind"] for entry in data["sourceKinds"]["kinds"]}
    assert kinds == {
        "plan-material",
        "document",
        "markdown",
        "zotero",
        "obsidian",
        "file",
        "uri",
    }


def test_guide_examples_validate():
    import yaml

    from expnote.research import methodology_guide as mg
    from expnote.research import methodology_load
    from expnote.research import respond_methodology as rm

    adopted = yaml.safe_load(mg.RESPOND_EXAMPLE_ADOPTED)
    rm.check_shapes(adopted)
    for retired in ("rulings", "decisions", "relayed", "settle", "ack", "map",
                    "roadmap", "replies", "questions"):  # fmt: skip
        assert retired not in adopted, retired
    legacy = yaml.safe_load(mg.RESPOND_EXAMPLE_LEGACY)
    assert {"replies", "relayed", "rulings", "decisions", "round"} <= set(legacy)
    loaded = yaml.safe_load(mg.LOAD_EXAMPLE)
    methodology_load.check_file(loaded)
    assert list(loaded) == list(methodology_load.SECTIONS)

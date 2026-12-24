"""The Blueprint's flow data, short labels, edits from the approved version and the
fixes found in the second check of the first delivery.

All content is a purely synthetic invented project (the helpers of
test_methodology_blueprint.py) with invented ids and sentences.
"""

from __future__ import annotations

import copy
import sqlite3
from contextlib import closing

import pytest
from test_methodology_blueprint import (
    AGENT,
    approval_words,
    approve_current,
    decide_user,
    make_decision,
    proposal_data,
    proposed_and_approved,
    quote,
    step_by_key,
    world,  # noqa: F401  (fixture)
)

from expnote.research import annotation_store as st
from expnote.research import methodology_blueprint as bp
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError


def labelled(ids, labels):
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] in labels:
            step["short_label"] = labels[step["key"]]
    return data


# ---- the short label --------------------------------------------------------------


def test_short_label_is_part_of_the_file_the_json_and_the_template(world):  # noqa: F811
    store, ids = world
    row = bp.propose_blueprint(
        store, labelled(ids, {"dedup": "Deduplicate", "arch": "Network"}), author=AGENT
    )
    approve_current(store, row["versionId"])
    payload = bp.build_blueprint_payload(store)
    steps = step_by_key(payload)
    assert steps["dedup"]["shortLabel"] == "Deduplicate"
    assert steps["score"]["shortLabel"] == ""
    # The starting file carries it, and proposing that file again changes nothing.
    import yaml

    template = bp.export_template_yaml(store)
    labels = {s["key"]: s["short_label"] for s in yaml.safe_load(template)["steps"]}
    assert labels["dedup"] == "Deduplicate" and labels["score"] == ""
    again = bp.propose_blueprint(store, template, author=AGENT)
    diff = bp.diff_versions(store, "current", "proposal")
    assert diff["changes"] == [] and again["status"] == "proposed"
    # The step in the historical version shows what it had then.
    assert (
        step_by_key(bp.build_historical_version(store, 1))["dedup"]["shortLabel"]
        == "Deduplicate"
    )


@pytest.mark.parametrize("label", ["x" * 41, "two\nlines"])
def test_short_label_is_one_short_line(world, label):  # noqa: F811
    store, ids = world
    with pytest.raises(ResearchError) as caught:
        bp.propose_blueprint(store, labelled(ids, {"dedup": label}), author=AGENT)
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert "short_label" in str(caught.value)


def test_adding_a_short_label_changes_that_step_and_no_other(world):  # noqa: F811
    store, ids = proposed_and_approved(world)
    row = bp.propose_blueprint(
        store, labelled(ids, {"dedup": "Deduplicate"}), author=AGENT
    )
    diff = bp.diff_versions(store, "current", "proposal")
    assert [c["stepKey"] for c in diff["changes"]] == ["dedup"]
    change = diff["changes"][0]
    assert change["reworded"] is True and change["moved"] is False
    assert (
        change["to"]["shortLabel"] == "Deduplicate"
        and change["from"]["shortLabel"] == ""
    )
    assert diff["reworded"] == 1 and diff["added"] == 0 and diff["removed"] == 0
    approve_current(store, row["versionId"])
    # A label is not step text: it does not mark the text as out of date or clear a
    # mark.
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["stale"] is False


# ---- editing from the approved version ---------------------------------------------


def test_an_edit_starts_a_proposal_from_the_approved_version(world):  # noqa: F811
    store, ids = proposed_and_approved(world)
    assert bp.current_proposal(store) is None
    row = bp.edit_proposal(
        store, edits={"dedup": {"short_label": "Deduplicate"}}, author="gui"
    )
    proposal = bp.current_proposal(store)
    assert proposal["version_id"] == row["versionId"]
    assert proposal["based_on_version"] == bp.current_approved(store)["version_id"]
    diff = bp.diff_versions(store, "current", "proposal")
    assert [c["stepKey"] for c in diff["changes"]] == ["dedup"]
    # The approved version is untouched until the user approves.
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["shortLabel"] == ""
    approve_current(store, row["versionId"])
    assert (
        step_by_key(bp.build_blueprint_payload(store))["dedup"]["shortLabel"]
        == "Deduplicate"
    )


def test_an_edit_from_the_approved_version_keeps_the_stale_marks(world, monkeypatch):  # noqa: F811
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, row["versionId"])
    clock["now"] = "2026-03-01T00:00:00"
    decide_user(store, ids["dec_open"])
    assert step_by_key(bp.build_blueprint_payload(store))["score"]["stale"] is True
    clock["now"] = "2026-04-01T00:00:00"
    # Editing another step must not make an unrelated, outdated step look confirmed.
    edited = bp.edit_proposal(
        store, edits={"dedup": {"title": "Remove copies"}}, author="gui"
    )
    approve_current(store, edited["versionId"])
    steps = step_by_key(bp.build_blueprint_payload(store))
    assert steps["score"]["stale"] is True
    assert steps["dedup"]["stale"] is False


def test_nothing_to_edit_from_when_there_is_no_blueprint(world):  # noqa: F811
    store, _ = world
    with pytest.raises(ResearchError) as caught:
        bp.edit_proposal(store, edits={"dedup": {"title": "x"}}, author="gui")
    assert caught.value.code == "BLUEPRINT_NO_PROPOSAL"


def test_the_place_in_a_phase_can_be_edited(world):  # noqa: F811
    store, ids = proposed_and_approved(world)
    # Phase "clean" holds score, threshold, conflict-step, missing-step (now) in file
    # order.
    flow = bp.build_blueprint_payload(store)["flow"]
    clean = next(p for p in flow["phases"] if p["phaseKey"] == "clean")
    keys_in_order = sorted(
        (
            s
            for s in bp.build_blueprint_payload(store)["steps"]
            if s["phase"] == "clean" and s["scope"] == "now"
        ),
        key=lambda s: s["position"],
    )
    assert [s["key"] for s in keys_in_order] == [
        "score",
        "threshold",
        "conflict-step",
        "missing-step",
    ]
    assert clean["total"] == 4
    row = bp.edit_proposal(store, edits={"missing-step": {"position": 1}}, author="gui")
    approve_current(store, row["versionId"])
    after = sorted(
        (
            s
            for s in bp.build_blueprint_payload(store)["steps"]
            if s["phase"] == "clean" and s["scope"] == "now"
        ),
        key=lambda s: s["position"],
    )
    assert [s["key"] for s in after] == [
        "missing-step",
        "score",
        "threshold",
        "conflict-step",
    ]
    assert [s["position"] for s in after] == [1, 2, 3, 4]
    with pytest.raises(ResearchError):
        bp.edit_proposal(store, edits={"score": {"position": 0}}, author="gui")


# ---- the flow, the carried-over steps and the later band ---------------------------


def test_flow_lists_each_now_step_once_with_carried_over_states(world):  # noqa: F811
    store, ids = proposed_and_approved(world)
    payload = bp.build_blueprint_payload(store)
    flow = payload["flow"]
    assert [p["phaseKey"] for p in flow["phases"]] == [
        "prepare",
        "warm",
        "clean",
        "eval",
    ]
    own = [k for p in flow["phases"] for g in p["parts"] for k in g["stepKeys"]]
    now_keys = [s["key"] for s in payload["steps"] if s["scope"] == "now"]
    assert sorted(own) == sorted(now_keys) and len(own) == len(set(own))
    prepare = flow["phases"][0]
    assert [g["partKey"] for g in prepare["parts"]] == ["data", "model"], (
        "only parts that have steps"
    )
    assert prepare["total"] == 2 and prepare["settled"] == 2
    # A step that also applies to another phase is there with its real state.
    clean = next(p for p in flow["phases"] if p["phaseKey"] == "clean")
    assert clean["carriedOver"] == [
        {
            "stepKey": "loss-warm",
            "partKey": "loss",
            "fromPhase": "warm",
            "state": "settled_unconfirmed",
            "states": ["settled_unconfirmed"],
        }
    ]
    assert clean["total"] == 4
    assert "loss-warm" not in [k for g in clean["parts"] for k in g["stepKeys"]]
    cell = next(
        c
        for c in payload["grid"]["cells"]
        if c["partKey"] == "loss" and c["phaseKey"] == "clean"
    )
    assert cell["carriedOver"][0]["stepKey"] == "loss-warm"
    assert flow["later"] == [
        {
            "stepKey": "later-threshold",
            "partKey": "loss",
            "extends": "threshold",
            "state": "postponed",
        }
    ]
    assert flow["laterOnlyParts"] == []


def test_a_part_with_only_later_steps_has_no_row(world):  # noqa: F811
    store, ids = world
    data = copy.deepcopy(proposal_data(ids))
    data["parts"].append({"key": "extra", "title": "Extra part"})
    data["steps"].append(
        {
            "key": "extra-later",
            "phase": "eval",
            "part": "extra",
            "title": "Later extra",
            "summary": "Invented later step.",
            "scope": "later",
            "extends": "dedup",
            "records": [],
        }
    )
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    flow = bp.build_blueprint_payload(store)["flow"]
    assert flow["laterOnlyParts"] == ["extra"]
    text = bp.render_blueprint_markdown(bp.build_blueprint_payload(store))
    assert "Only later steps, so no row: Extra part." in text
    assert "| Extra part |" not in text


# ---- left over from the second check -----------------------------------------------


def test_a_converted_question_makes_the_step_follow_the_new_decision(world):  # noqa: F811
    store, ids = world
    question = ms.new_question(store, text="Invented converted question?", by=AGENT)
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["records"] = [{"id": question, "role": "settles", "note": ""}]
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["state"] == "open"
    successor = make_decision(store, "Successor of the question")
    ms.convert_question(store, question, to=successor, by=quote("Make it a decision."))
    # The Decision is still open: the step is open, not settled.
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["state"] == "open"
    decide_user(store, successor)
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["state"] == "settled"


def test_a_relinked_record_is_not_flagged_for_changes_made_while_unlinked(
    world,  # noqa: F811
    monkeypatch,
):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    record = ids["dec_open"]

    def version(records):
        data = copy.deepcopy(proposal_data(ids))
        for step in data["steps"]:
            if step["key"] == "dedup":
                step["records"] = records
            if step["key"] == "score":
                step["records"] = []
        row = bp.propose_blueprint(store, data, author=AGENT)
        approve_current(store, row["versionId"])

    link = [{"id": record, "role": "open", "note": ""}]
    version(link)  # v1 links the record
    clock["now"] = "2026-03-01T00:00:00"
    version([])  # v2 unlinks it
    clock["now"] = "2026-04-01T00:00:00"
    decide_user(store, record)  # changed while unlinked
    clock["now"] = "2026-05-01T00:00:00"
    version(link)  # v3 links it again
    step = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert step["stale"] is False, step["staleReasons"]
    # A change after the link was restored is still flagged.
    clock["now"] = "2026-06-01T00:00:00"
    ms.reopen_decision(store, record, reasons="invented reopen", by=quote("Reopen it."))
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["stale"] is True


def test_markdown_numbers_phases_once_names_parts_and_separates_lists(world):  # noqa: F811
    store, ids = world
    data = copy.deepcopy(proposal_data(ids))
    data["phases"][0]["title"] = "1 Preparation"
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    text = bp.render_blueprint_markdown(bp.build_blueprint_payload(store))
    assert "### 1 Preparation (" in text and "### 1 1 Preparation" not in text
    assert "### 2 Warm-up (" in text
    # The grid's rows carry the part titles, not the part keys.
    assert "| Label filtering |" in text and "| filter |" not in text
    # A part heading never follows a list item directly.
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("**") and index:
            assert not lines[index - 1].startswith("- "), lines[index - 1 : index + 1]
    # Carried-over steps are marked, with their own state and where they come from.
    assert "- → ◐ Cross-entropy warm-up (from Warm-up)" in text
    assert "| → ◐ |" in text or "→◐" in text


@pytest.mark.parametrize(
    ("title", "heading"),
    [
        ("3D scans", "### 1 3D scans ("),
        ("3. Train", "### 3. Train ("),
        ("3) Train", "### 3) Train ("),
        ("3 Train", "### 3 Train ("),
        ("2nd pass", "### 1 2nd pass ("),
    ],
)
def test_only_a_number_label_stops_the_phase_being_numbered(world, title, heading):  # noqa: F811
    store, ids = world
    data = copy.deepcopy(proposal_data(ids))
    data["phases"][0]["title"] = title
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    text = bp.render_blueprint_markdown(bp.build_blueprint_payload(store))
    assert heading in text, text


def test_refusing_a_replaced_revision_names_the_revision(world):  # noqa: F811
    store, ids = world
    first = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    with pytest.raises(ResearchError) as caught:
        bp.approve_blueprint(store, first["versionId"], words_id=approval_words(store))
    assert caught.value.code == "BLUEPRINT_NOT_PROPOSED"
    assert "blueprint revision 1 is replaced" in str(caught.value)
    assert "blueprint version" not in str(caught.value)


# ---- the migration to schema 22 ----------------------------------------------------


def test_a_v21_store_with_versions_and_a_proposal_migrates_intact(tmp_path):
    path = st.store_path("mockid")
    with AnnotationStore.open("mockid") as store:
        ids = {}
        store.create_round("toy", title="Toy topic")
        ids["d"] = decide_user(store, make_decision(store, "Migrated-store decision"))
        data = {
            "reason": "Invented v21 blueprint",
            "phases": [{"key": "p", "title": "Phase"}],
            "parts": [{"key": "a", "title": "Part"}],
            "steps": [
                {
                    "key": "s",
                    "phase": "p",
                    "part": "a",
                    "title": "Invented step",
                    "summary": "Invented summary.",
                    "scope": "now",
                    "records": [{"id": ids["d"], "role": "settles", "note": ""}],
                }
            ],
        }
        approved = bp.propose_blueprint(store, data, author=AGENT)
        approve_current(store, approved["versionId"])
        data["steps"][0]["summary"] = "Invented waiting summary."
        bp.propose_blueprint(store, data, author=AGENT)
        before = bp.build_blueprint_payload(store)
    # Take the store back to what schema 21 held: no short_label column.
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("ALTER TABLE blueprint_steps DROP COLUMN short_label")
        conn.execute("UPDATE meta SET value='21' WHERE key='schema_version'")
    st.drain_migration_notices()
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION) == "29"
        after = bp.build_blueprint_payload(store)
        assert after["proposal"]["steps"][0]["summary"] == "Invented waiting summary."
        for key in ("current", "versions", "shown", "generatedLine", "attention"):
            assert after[key] == before[key], key
        assert [s["shortLabel"] for s in after["steps"]] == [""]
        # Both versions are still immutable.
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute("UPDATE blueprint_steps SET short_label='x'")
    notices = st.drain_migration_notices()
    assert [n["code"] for n in notices] == ["STORE_MIGRATED"] * (st.SCHEMA_VERSION - 21)
    assert "schema 21" in notices[0]["message"]
    assert "schema 22" in notices[1]["message"]
    assert "schema 23" in notices[2]["message"]
    backup = path.with_name("annotations.sqlite.v21.bak")
    assert st._backup_version(backup) == 21
    with closing(sqlite3.connect(backup)) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(blueprint_steps)")}
        assert "short_label" not in columns
        assert (
            conn.execute("SELECT count(*) FROM blueprint_versions").fetchone()[0] == 2
        )


def test_the_table_box_contains_the_screen_reader_text_of_its_steps():
    # `.sr-only` is absolutely positioned: unless the scrolling box is a positioned
    # ancestor, the hidden state words of far-right cells escape its overflow and the
    # whole page can scroll sideways on a narrow window.
    from pathlib import Path

    css = (Path(bp.__file__).parent / "static" / "research.css").read_text()
    rule = css[css.index(".bp-grid-wrap {") :].split("}", 1)[0]
    assert "overflow-x: auto" in rule and "position: relative" in rule

"""Stage A: Methodology Blueprint store, computed states, diffs, export.

All content is a purely synthetic invented project (a noisy-label image
classifier method) with invented ids and sentences.
"""

from __future__ import annotations

import copy
import sqlite3

import pytest
import yaml

from expnote.research import methodology_blueprint as bp
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

AGENT = "agent:testmodel"
AT = "2026-01-01T00:00:00"


def quote(text):
    return ms.quoted(text, relayed_by=AGENT)


def approval_words(store, text="Approve the invented blueprint."):
    return ms.record_words(store, quote(text))


def make_decision(store, title):
    return ms.new_decision(
        store,
        title=title,
        question=f"Which invented option for {title}? invented question here",
        options=[("a", "First invented option."), ("b", "Second invented option.")],
        by=AGENT,
    )


def decide_user(store, rec_id, label="a"):
    ms.answer_decision(
        store, rec_id, label, by=quote(f"I choose {label} for the invented decision.")
    )
    return rec_id


def make_migrated(store, rec_id):
    """Turn an open Decision into a migrated, unconfirmed decided one."""
    with store.transaction():
        archive_id = f"{rec_id}-archive"
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, archive_of, title, created_at, "
            "created_by) VALUES(?, 'archive', 'user_decisions', '', ?, 'migration')",
            (archive_id, AT),
        )
        cur = store.conn.execute(
            "INSERT INTO user_words(kind, archive_ref, standing, relayed_by, "
            "recorded_at) VALUES('migrated', ?, ?, 'migration', ?)",
            (archive_id, "invented migrated standing", AT),
        )
        words_id = cur.lastrowid
        option_id = store.conn.execute(
            "SELECT option_id FROM decision_options WHERE rec_id=? AND label='a'",
            (rec_id,),
        ).fetchone()[0]
        store.conn.execute(
            "INSERT INTO decision_answers(rec_id, outcome, option_id, decided_by, "
            "words_id, reasons, at) VALUES(?, 'decided', ?, 'user', ?, '', ?)",
            (rec_id, option_id, words_id, AT),
        )
        store.conn.execute(
            "UPDATE method_decisions SET status='decided', chosen=?, "
            "decided_by='user' WHERE rec_id=?",
            (option_id, rec_id),
        )
        store.conn.execute(
            "INSERT INTO record_events(rec_id, action, actor, words_id, at) "
            "VALUES(?, 'answer', 'migration', ?, ?)",
            (rec_id, words_id, AT),
        )
    return rec_id


def make_ruling(store, title, *, approve=False):
    rec_id = ms.propose_ruling(
        store,
        set_key="subject",
        title=title,
        body=f"The invented ruling text for {title} is long enough to bind.",
        proposed_in="toy",
        by=AGENT,
        reason="invented reason",
    )
    if approve:
        pending = ms.ruling(store, rec_id)["pending"]
        ms.approve_ruling(
            store,
            rec_id,
            text_id=pending["text_id"],
            by=quote(f"Approve the invented ruling {title}."),
        )
    return rec_id


def make_doc(store):
    sha = "a" * 64
    with store.transaction():
        store.conn.execute(
            "INSERT INTO discussion_docs(doc_id, topic_id, doc_kind, slug, title, "
            "file_key, seq, sub_seq, disk_sha256, current_version_seq, "
            "current_sha256, created_at, updated_at) VALUES('DOC-9001', 'toy', "
            "'report', 'invented-doc', 'Invented doc', 'toy/01_invented.md', 91, "
            "0, ?, 1, ?, ?, ?)",
            (sha, sha, AT, AT),
        )
        store.conn.execute(
            "INSERT INTO doc_versions(doc_id, version_seq, sha256, author_type, "
            "source, created_at) VALUES('DOC-9001', 1, ?, 'agent', 'publish', ?)",
            (sha, AT),
        )
    return "DOC-9001"


def build_world(store):
    store.create_round("toy", title="Toy topic")
    ids = {}
    ids["rul_force"] = make_ruling(store, "Invented ruling in force", approve=True)
    ids["rul_prop"] = make_ruling(store, "Invented proposed ruling")
    ids["dec_settled"] = decide_user(store, make_decision(store, "Dedup decision"))
    constrains = make_decision(store, "Constrains decision")
    decide_user(store, constrains)
    ids["dec_constrains"] = constrains
    agent_default = make_decision(store, "Agent default decision")
    ms.default_decision(
        store,
        agent_default,
        "a",
        method_ref="invented published method 1",
        reasons="invented reasons",
        by=AGENT,
    )
    ids["dec_agentdefault"] = agent_default
    ids["dec_migrated"] = make_migrated(
        store, make_decision(store, "Migrated decision")
    )
    ids["dec_open"] = make_decision(store, "Open scoring decision")
    conflict = decide_user(store, make_decision(store, "Conflict decision"))
    ids["dec_conflict"] = conflict
    review = make_decision(store, "Review decision")
    ms.default_decision(
        store,
        review,
        "a",
        method_ref="invented published method 2",
        reasons="invented reasons",
        by=AGENT,
    )
    ms.flag_decision(store, review, reason="invented review reason", by=AGENT)
    ids["dec_review"] = review
    ids["dec_later"] = make_decision(store, "Later threshold decision")
    threshold = decide_user(store, make_decision(store, "Threshold decision"))
    ids["dec_threshold"] = threshold
    ids["risk_open"] = ms.add_risk(
        store,
        statement="Invented risk statement.",
        fallback="Invented fallback.",
        by=AGENT,
    )
    ids["q_open"] = ms.new_question(store, text="Invented open question?", by=AGENT)
    ids["dec_principle1"] = decide_user(store, make_decision(store, "Principle one"))
    ids["dec_principle2"] = decide_user(store, make_decision(store, "Principle two"))
    ids["dec_parked"] = make_decision(store, "Parked decision")
    ids["dec_overtaken"] = decide_user(
        store, make_decision(store, "Overtaken decision")
    )
    ids["doc"] = make_doc(store)
    fillers = []
    for i in range(22):
        kind = i % 3
        if kind == 0:
            fillers.append(make_decision(store, f"Filler decision {i}"))
        elif kind == 1:
            fillers.append(
                ms.new_question(store, text=f"Invented filler question {i}?", by=AGENT)
            )
        else:
            fillers.append(
                ms.add_risk(
                    store,
                    statement=f"Invented filler risk {i}.",
                    fallback="Invented filler fallback.",
                    by=AGENT,
                )
            )
    ids["fillers"] = fillers
    return ids


def proposal_data(ids):
    return {
        "reason": "Initial invented blueprint",
        "phases": [
            {"key": "prepare", "title": "Preparation"},
            {"key": "warm", "title": "Warm-up"},
            {"key": "clean", "title": "Cleaning"},
            {"key": "eval", "title": "Evaluation"},
        ],
        "parts": [
            {"key": "data", "title": "Data"},
            {"key": "model", "title": "Model"},
            {"key": "loss", "title": "Loss"},
            {"key": "filter", "title": "Label filtering"},
            {"key": "measure", "title": "Measurement"},
        ],
        "steps": [
            {
                "key": "dedup",
                "phase": "prepare",
                "part": "data",
                "title": "Remove duplicates",
                "summary": "Remove duplicate records once at loading.",
                "scope": "now",
                "records": [{"id": ids["dec_settled"], "role": "settles", "note": ""}],
            },
            {
                "key": "arch",
                "phase": "prepare",
                "part": "model",
                "title": "Residual network",
                "summary": "One residual network of the invented size.",
                "scope": "now",
                "records": [
                    {"id": ids["rul_force"], "role": "settles", "note": ""},
                    {"id": ids["dec_constrains"], "role": "constrains", "note": ""},
                ],
            },
            {
                "key": "loss-warm",
                "phase": "warm",
                "part": "loss",
                "title": "Cross-entropy warm-up",
                "summary": "Cross-entropy on all invented samples.",
                "scope": "now",
                "also_phases": ["clean"],
                "records": [
                    {"id": ids["dec_agentdefault"], "role": "settles", "note": ""}
                ],
            },
            {
                "key": "migrated-step",
                "phase": "warm",
                "part": "data",
                "title": "Migrated standing step",
                "summary": "Invented step resting on a migrated decision.",
                "scope": "now",
                "records": [{"id": ids["dec_migrated"], "role": "settles", "note": ""}],
            },
            {
                "key": "not-needed",
                "phase": "warm",
                "part": "filter",
                "title": "Standard filtering",
                "summary": "Invented standard practice step.",
                "scope": "now",
                "not_needed_because": "invented standard practice",
                "records": [],
            },
            {
                "key": "score",
                "phase": "clean",
                "part": "filter",
                "title": "Score each sample",
                "summary": "How each invented sample is scored.",
                "scope": "now",
                "records": [
                    {"id": ids["dec_open"], "role": "settles", "note": ""},
                ],
            },
            {
                "key": "threshold",
                "phase": "clean",
                "part": "loss",
                "title": "Threshold on kept samples",
                "summary": "Cross-entropy on the kept invented samples.",
                "scope": "now",
                "records": [
                    {"id": ids["dec_threshold"], "role": "settles", "note": ""},
                    {"id": ids["risk_open"], "role": "risk", "note": ""},
                ],
            },
            {
                "key": "conflict-step",
                "phase": "clean",
                "part": "data",
                "title": "Conflicting sources step",
                "summary": "Invented step where two sources disagree.",
                "scope": "now",
                "disagreement": "Invented source A and source B disagree here.",
                "records": [{"id": ids["dec_conflict"], "role": "settles", "note": ""}],
            },
            {
                "key": "missing-step",
                "phase": "clean",
                "part": "filter",
                "title": "Nobody thought of this",
                "summary": "Invented step with no record behind it.",
                "scope": "now",
                "records": [],
            },
            {
                "key": "review-step",
                "phase": "eval",
                "part": "measure",
                "title": "Under review step",
                "summary": "Invented step whose decision is under review.",
                "scope": "now",
                "records": [{"id": ids["dec_review"], "role": "settles", "note": ""}],
            },
            {
                "key": "doc-only",
                "phase": "eval",
                "part": "model",
                "title": "Documented only step",
                "summary": "Invented step described only in a document.",
                "scope": "now",
                "document": {"doc_id": ids["doc"], "version": 1, "section": "2"},
                "records": [],
            },
            {
                "key": "later-threshold",
                "phase": "clean",
                "part": "loss",
                "title": "Threshold schedule",
                "summary": "Invented later threshold schedule.",
                "scope": "later",
                "extends": "threshold",
                "records": [{"id": ids["dec_later"], "role": "settles", "note": ""}],
            },
        ],
        "record_groups": [
            {
                "id": ids["dec_principle1"],
                "group": "principle",
                "short_title": "What counts as invented noise",
                "reason": "Applies to all invented phases",
            },
            {
                "id": ids["dec_principle2"],
                "group": "principle",
                "short_title": "Second invented principle",
                "reason": "Invented reason",
            },
            {
                "id": ids["dec_parked"],
                "group": "parked",
                "short_title": "Parked invented decision",
                "reason": "Come back after the invented evaluation",
            },
            {
                "id": ids["dec_overtaken"],
                "group": "overtaken",
                "short_title": "Overtaken invented decision",
                "reason": "No longer used since the invented decision",
            },
        ],
        "record_titles": [
            {"id": ids["dec_settled"], "short_title": "Duplicates removed at loading"},
            {"id": ids["rul_force"], "short_title": "Invented architecture"},
        ],
    }


@pytest.fixture
def world():
    with AnnotationStore.memory() as store:
        ids = build_world(store)
        yield store, ids


def approve_current(store, version_id):
    return bp.approve_blueprint(store, version_id, words_id=approval_words(store))


def proposed_and_approved(world):
    store, ids = world
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, row["versionId"])
    return store, ids


def step_by_key(payload):
    return {s["key"]: s for s in payload["steps"]}


# ---------------------------------------------------------------- schema v21/v22


def test_memory_store_is_v22_with_all_blueprint_tables():
    with AnnotationStore.memory() as store:
        assert store.meta_get("schema_version") == "27"
        tables = {
            r[0]
            for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert set(bp.BLUEPRINT_TABLES) <= tables
        index = store.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND name='idx_blueprint_one_proposed'"
        ).fetchone()
        assert index and "status='proposed'" in index[0]


def test_blueprint_snapshot_rows_are_immutable(world):
    store, ids = world
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    vid = row["versionId"]
    # A second waiting proposal would break the partial unique index only
    # after the first is replaced; a raw proposed insert is refused.
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "INSERT INTO blueprint_versions(seq, status, author, created_at) "
            "VALUES(999, 'proposed', 'agent:x', ?)",
            (AT,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "UPDATE blueprint_steps SET title='Nope' WHERE version_id=?", (vid,)
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM blueprint_phases WHERE version_id=?", (vid,))
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "UPDATE blueprint_versions SET author='agent:other' WHERE version_id=?",
            (vid,),
        )
    approve_current(store, vid)
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute(
            "UPDATE blueprint_versions SET status='rejected' WHERE version_id=?",
            (vid,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM blueprint_versions WHERE version_id=?", (vid,))


def test_no_blueprint_payload_is_explained_and_warns_nothing(world):
    store, ids = world
    payload = bp.build_blueprint_payload(store)
    assert payload["exists"] is False
    assert payload["current"] is None and payload["proposal"] is None
    assert payload["emptyCommand"]
    assert payload["steps"] == []
    assert bp.blueprint_warnings(store) == []
    text = bp.render_blueprint_markdown(payload)
    assert text.startswith("# Blueprint")
    assert "No approved blueprint yet." in text


# ------------------------------------------------------------- propose/approve


def test_propose_then_approve_shows_all_states(world):
    store, ids = world
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    assert row["status"] == "proposed" and row["seq"] == 1
    waiting = bp.build_blueprint_payload(store)
    # Until approval nothing is current; the proposal is shown instead.
    assert waiting["current"] is None
    assert waiting["proposal"]["versionId"] == row["versionId"]
    approve_current(store, row["versionId"])
    payload = bp.build_blueprint_payload(store)
    assert payload["exists"] is True
    assert payload["current"]["version"] == 1
    steps = step_by_key(payload)
    assert steps["dedup"]["state"] == "settled"
    assert steps["arch"]["state"] == "settled"
    assert steps["loss-warm"]["state"] == "settled_unconfirmed"
    # A migrated unconfirmed decision is never plainly settled (acceptance 6).
    assert steps["migrated-step"]["state"] == "settled_unconfirmed"
    assert steps["migrated-step"]["state"] != "settled"
    assert steps["not-needed"]["state"] == "settled"
    assert steps["score"]["state"] == "open"
    assert steps["threshold"]["state"] == "settled"
    assert [r["id"] for r in steps["threshold"]["risks"]] == [ids["risk_open"]]
    assert steps["conflict-step"]["state"] == "in_conflict"
    assert steps["missing-step"]["state"] == "missing"
    assert steps["review-step"]["state"] == "under_review"
    assert steps["doc-only"]["state"] == "only_in_document"
    # Later steps are postponed first, with secondary states retained.
    assert steps["later-threshold"]["state"] == "postponed"
    assert steps["later-threshold"]["states"][0] == "postponed"
    assert "open" in steps["later-threshold"]["states"][1:]
    line = payload["generatedLine"]
    assert line["scope"] == "now" and line["total"] == 11
    assert line["settled"] == 4 and line["notConfirmed"] == 2
    assert line["open"] == 1 and line["underReview"] == 1
    assert line["inConflict"] == 1 and line["onlyInDocument"] == 1
    assert line["missing"] == 1 and line["postponedLater"] == 1
    assert set(payload["attention"]) == {"score", "conflict-step", "missing-step"}
    grid = payload["grid"]
    assert grid["phases"] == ["prepare", "warm", "clean", "eval"]
    cells = {(c["partKey"], c["phaseKey"]): c for c in grid["cells"]}
    assert cells[("loss", "clean")]["sameAs"] == ["warm"]
    assert cells[("data", "prepare")]["stepKeys"] == ["dedup"]
    markdown = bp.render_blueprint_markdown(payload)
    assert markdown.startswith("# Blueprint")
    assert "Version to build first: 4 of 11 steps settled" in markdown
    assert "Remove duplicates" in markdown
    assert ids["dec_settled"] in markdown


def test_all_records_places_every_live_record_exactly_once(world):
    store, ids = proposed_and_approved(world)
    payload = bp.build_blueprint_payload(store)
    groups = payload["allRecords"]["groups"]
    seen = []
    for name in payload["allRecords"]["order"]:
        seen.extend(e["id"] for e in groups[name])
    assert len(seen) == len(set(seen))
    live = {
        r[0]
        for r in store.conn.execute("SELECT rec_id FROM records")
        if bp.record_info(store, r[0])
        and bp.record_info(store, r[0])["kind"] in bp.LINKABLE_KINDS
    }
    live_only = {rid for rid in live if bp.record_info(store, rid)["live"]}
    placed = set(seen) - {e["id"] for e in groups["closed"]}
    assert placed == live_only
    now_ids = {e["id"] for e in groups["now"]}
    assert ids["dec_settled"] in now_ids
    assert ids["dec_later"] in {e["id"] for e in groups["later"]}
    assert ids["dec_later"] not in now_ids
    assert {e["id"] for e in groups["principle"]} == {
        ids["dec_principle1"],
        ids["dec_principle2"],
    }
    assert [e["id"] for e in groups["parked"]] == [ids["dec_parked"]]
    assert [e["id"] for e in groups["overtaken"]] == [ids["dec_overtaken"]]
    not_placed = {e["id"] for e in groups["not_placed"]}
    assert set(ids["fillers"]) <= not_placed
    assert ids["rul_prop"] in not_placed
    # Sorting changed nothing in the records themselves.
    assert ms.decision(store, ids["dec_overtaken"])["status"] == "decided"


@pytest.mark.parametrize("act", [bp.approve_blueprint, bp.reject_blueprint])
def test_deciding_a_proposal_requires_a_concrete_version_id(world, act):
    store, ids = world
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    words_id = approval_words(store)
    for ref in ("proposal", True, 1.0):
        with pytest.raises(ResearchError):
            act(store, ref, words_id=words_id)
    assert bp.current_proposal(store)["version_id"] == row["versionId"]


def test_approve_and_reject_require_user_words(world):
    store, ids = world
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    with pytest.raises(ResearchError) as caught:
        bp.approve_blueprint(store, row["versionId"], words_id=None)
    assert caught.value.code == "USER_WORDS_REQUIRED"
    assert caught.value.exit_code == 7
    with pytest.raises(ResearchError) as caught:
        bp.reject_blueprint(store, row["versionId"], words_id=None)
    assert caught.value.code == "USER_WORDS_REQUIRED"
    assert caught.value.exit_code == 7
    approved = approve_current(store, row["versionId"])
    assert approved["approvedVersion"] == 1
    # Approving again: nothing is waiting any more.
    with pytest.raises(ResearchError) as caught:
        bp.approve_blueprint(store, row["versionId"], words_id=approval_words(store))
    assert caught.value.code == "BLUEPRINT_NO_PROPOSAL"
    # Approving never mutated the records behind the steps.
    assert ms.decision(store, ids["dec_open"])["status"] == "open"


def test_reject_preserves_the_proposal_in_history(world):
    store, ids = proposed_and_approved(world)
    data = copy.deepcopy(proposal_data(ids))
    data["steps"][0]["summary"] = "Reworded invented summary."
    row = bp.propose_blueprint(store, data, author=AGENT)
    bp.reject_blueprint(store, row["versionId"], words_id=approval_words(store))
    payload = bp.build_blueprint_payload(store)
    assert payload["current"]["version"] == 1
    assert payload["proposal"] is None
    status = store.conn.execute(
        "SELECT status, rejected_words_id FROM blueprint_versions WHERE version_id=?",
        (row["versionId"],),
    ).fetchone()
    assert status[0] == "rejected" and status[1] is not None


def test_new_proposal_replaces_the_waiting_one(world):
    store, ids = world
    first = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    second_data = copy.deepcopy(proposal_data(ids))
    second_data["reason"] = "Second invented proposal"
    second = bp.propose_blueprint(store, second_data, author=AGENT)
    rows = {
        r["version_id"]: dict(r)
        for r in store.conn.execute("SELECT * FROM blueprint_versions")
    }
    assert rows[first["versionId"]]["status"] == "replaced"
    assert rows[first["versionId"]]["replaced_by_version"] == second["versionId"]
    assert rows[first["versionId"]]["replaced_at"]
    assert rows[second["versionId"]]["status"] == "proposed"
    assert rows[second["versionId"]]["based_on_version"] is None


# ---------------------------------------------------------------- validation


def _bad_cases(ids):
    base = proposal_data(ids)
    cases = {}
    data = copy.deepcopy(base)
    data["steps"][0]["records"][0]["id"] = "DSN-9999"
    cases["unknown_record"] = (data, "BLUEPRINT_UNKNOWN_RECORD")
    data = copy.deepcopy(base)
    data["steps"][1]["key"] = data["steps"][0]["key"]
    cases["duplicate_step"] = (data, "BLUEPRINT_DUPLICATE_STEP")
    data = copy.deepcopy(base)
    data["record_groups"].append(
        {
            "id": ids["dec_settled"],
            "group": "principle",
            "short_title": "X",
            "reason": "Y",
        }
    )
    cases["record_conflict"] = (data, "BLUEPRINT_RECORD_CONFLICT")
    data = copy.deepcopy(base)
    for step in data["steps"]:
        if step["key"] == "later-threshold":
            step["extends"] = None
    cases["later_without_extends"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    data["steps"][2]["also_phases"] = ["nope"]
    cases["bad_also_phase"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    data["steps"][2]["also_phases"] = ["warm"]
    cases["also_own_phase"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    data["steps"][0]["records"][0]["role"] = "bogus"
    cases["bad_role"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    for step in data["steps"]:
        if step["key"] == "doc-only":
            step["document"] = {"doc_id": ids["doc"], "version": 99, "section": "2"}
    cases["bad_doc_version"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    data["steps"][0]["records"].append(dict(data["steps"][0]["records"][0]))
    cases["duplicate_record_on_step"] = (data, "BLUEPRINT_DUPLICATE_RECORD")
    data = copy.deepcopy(base)
    data["phases"] = []
    cases["empty_phases"] = (data, "BLUEPRINT_INVALID")
    data = copy.deepcopy(base)
    data["steps"][0]["scope"] = "whenever"
    cases["bad_scope"] = (data, "BLUEPRINT_INVALID")
    return cases


def test_validation_rejects_bad_proposals(world):
    store, ids = world
    for name, (data, code) in _bad_cases(ids).items():
        with pytest.raises(ResearchError) as caught:
            bp.validate_proposal(store, data)
        assert caught.value.code == code, name
        assert caught.value.exit_code == 2, name
    text = yaml.safe_dump(proposal_data(ids), allow_unicode=True, sort_keys=False)
    parsed = bp.parse_proposal_file(text)
    assert bp.validate_proposal(store, parsed)["steps"][0]["key"] == "dedup"
    with pytest.raises(ResearchError) as caught:
        bp.parse_proposal_file("- just\n- a list\n")
    assert caught.value.code == "BLUEPRINT_INVALID"


def test_validation_rejects_terminal_records(world):
    store, ids = world
    terminal = make_decision(store, "Terminal decision")
    ms.withdraw_decision(
        store, terminal, by=quote(f"Withdraw invented {terminal}."), reason="invented"
    )
    data = proposal_data(ids)
    data["steps"][0]["records"] = [{"id": terminal, "role": "settles", "note": ""}]
    with pytest.raises(ResearchError) as caught:
        bp.validate_proposal(store, data)
    assert caught.value.code == "BLUEPRINT_INVALID"


# ------------------------------------------------------------------- editing


def test_edit_proposal_rewords_and_moves_records(world):
    store, ids = world
    first = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    edited = bp.edit_proposal(
        store,
        edits={
            "dedup": {
                "title": "Remove duplicates once",
                "summary": "Reworded invented summary.",
            }
        },
        moves=[
            {
                "id": ids["fillers"][0],
                "group": "principle",
                "short_title": "Filler principle",
                "reason": "invented",
            },
            {
                "id": ids["dec_settled"],
                "group": "parked",
                "short_title": "Parked dedup",
                "reason": "invented",
            },
        ],
        author="gui",
    )
    assert edited["versionId"] != first["versionId"]
    old = dict(
        store.conn.execute(
            "SELECT * FROM blueprint_versions WHERE version_id=?", (first["versionId"],)
        ).fetchone()
    )
    assert old["status"] == "replaced"
    assert old["replaced_by_version"] == edited["versionId"]
    payload = bp.build_blueprint_payload(store)
    proposal_steps = {s["step_key"]: s for s in payload["proposal"]["steps"]}
    assert proposal_steps["dedup"]["title"] == "Remove duplicates once"
    assert proposal_steps["dedup"]["records"] == []
    groups = {g["rec_id"]: g for g in payload["proposal"]["recordGroups"]}
    assert groups[ids["fillers"][0]]["group_key"] == "principle"
    assert groups[ids["dec_settled"]]["group_key"] == "parked"


def test_edit_moves_a_grouped_record_back_to_a_step(world):
    store, ids = proposed_and_approved(world)
    bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    bp.edit_proposal(store, moves={ids["dec_principle1"]: "step:dedup"}, author="gui")
    payload = bp.build_blueprint_payload(store)
    proposal_steps = {s["step_key"]: s for s in payload["proposal"]["steps"]}
    assert ids["dec_principle1"] in {
        r["rec_id"] for r in proposal_steps["dedup"]["records"]
    }
    grouped = {g["rec_id"] for g in payload["proposal"]["recordGroups"]}
    assert ids["dec_principle1"] not in grouped


# ------------------------------------------------------- states, staleness


def test_answering_open_decision_settles_and_marks_stale(world, monkeypatch):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, row["versionId"])
    before = step_by_key(bp.build_blueprint_payload(store))
    assert before["score"]["state"] == "open"
    assert before["score"]["stale"] is False
    clock["now"] = "2026-03-01T00:00:00"
    decide_user(store, ids["dec_open"])
    after = step_by_key(bp.build_blueprint_payload(store))
    assert after["score"]["state"] == "settled"
    assert after["score"]["stale"] is True
    reasons = after["score"]["staleReasons"]
    assert any(
        r["recordId"] == ids["dec_open"] and r["change"] == "answer" for r in reasons
    )
    clock["now"] = "2026-04-01T00:00:00"
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "score":
            step["summary"] = "Scoring decided by the invented answer."
    row2 = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row2["versionId"])
    cleared = step_by_key(bp.build_blueprint_payload(store))
    assert cleared["score"]["stale"] is False


def test_text_still_right_advances_the_watermark(world, monkeypatch):
    store, ids = proposed_and_approved(world)
    clock = {"now": "2999-05-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    store.conn.execute(
        "INSERT INTO record_events(rec_id, action, actor, at) "
        "VALUES(?, 'answer', 'agent:testmodel', '2800-01-01T00:00:00')",
        (ids["dec_settled"],),
    )
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["stale"] is True
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["text_still_right"] = True
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    step = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert step["textConfirmedAt"] == "2999-05-01T00:00:00"
    assert step["stale"] is False
    assert step["state"] == "settled"


def test_flagging_a_settler_shows_under_review(world, monkeypatch):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, row["versionId"])
    clock["now"] = "2026-03-01T00:00:00"
    ms.flag_decision(store, ids["dec_agentdefault"], reason="invented review", by=AGENT)
    steps = step_by_key(bp.build_blueprint_payload(store))
    assert steps["loss-warm"]["state"] == "under_review"


def test_superseded_record_is_shown_not_swapped(world):
    store, ids = proposed_and_approved(world)
    successor = make_decision(store, "Successor decision")
    with store.transaction():
        store.conn.execute(
            "INSERT INTO links(src, rel, dst, note, created_by, created_at) "
            "VALUES(?, 'supersedes', ?, '', 'agent:testmodel', ?)",
            (successor, ids["dec_settled"], AT),
        )
        store.conn.execute(
            "UPDATE method_decisions SET status='superseded', chosen=NULL, "
            "decided_by=NULL WHERE rec_id=?",
            (ids["dec_settled"],),
        )
    steps = step_by_key(bp.build_blueprint_payload(store))
    assert steps["dedup"]["superseded"] == [
        {"recordId": ids["dec_settled"], "supersededBy": [successor]}
    ]
    assert [r["id"] for r in steps["dedup"]["records"]] == [ids["dec_settled"]]


def test_hints_do_not_change_the_approved_blueprint(world):
    store, ids = proposed_and_approved(world)
    hint = bp.add_step_hint(store, ids["fillers"][0], "dedup", actor=AGENT)
    again = bp.add_step_hint(store, ids["fillers"][0], "dedup", actor=AGENT)
    assert again["hint_id"] == hint["hint_id"]
    payload = bp.build_blueprint_payload(store)
    steps = step_by_key(payload)
    assert [n["id"] for n in steps["dedup"]["newRecords"]] == [ids["fillers"][0]]
    assert ids["fillers"][0] in {
        e["id"] for e in payload["allRecords"]["groups"]["not_placed"]
    }
    with pytest.raises(ResearchError) as caught:
        bp.add_step_hint(store, ids["fillers"][0], "no-such-step", actor=AGENT)
    assert caught.value.code == "BLUEPRINT_STEP_NOT_FOUND"


def test_comments_reach_the_inbox_cursor(world):
    store, ids = proposed_and_approved(world)
    words_step = approval_words(store, "Invented comment words on a step.")
    bp.add_comment(
        store,
        target_kind="step",
        target_key="dedup",
        body="Invented step comment.",
        words_id=words_step,
    )
    words_rec = approval_words(store, "Invented comment words on a record.")
    bp.add_comment(
        store,
        target_kind="record",
        target_key=ids["fillers"][1],
        body="Invented record comment.",
        words_id=words_rec,
    )
    comments = bp.blueprint_comments_since(store, since_words_id=words_step - 1)
    assert [c["targetKey"] for c in comments] == ["dedup", ids["fillers"][1]]
    assert comments[0]["targetKind"] == "step"
    assert comments[0]["wordsId"] == words_step
    steps = step_by_key(bp.build_blueprint_payload(store))
    assert steps["dedup"]["comments"][0]["body"] == "Invented step comment."
    with pytest.raises(ResearchError):
        bp.add_comment(
            store, target_kind="step", target_key="dedup", body=" ", words_id=words_step
        )


# --------------------------------------------------------------------- diffs


def _v2_data(ids):
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["summary"] = "Reworded invented dedup summary."
        if step["key"] == "arch":
            step["part"] = "loss"
            step["phase"] = "warm"
    data["steps"].append(
        {
            "key": "extra-step",
            "phase": "eval",
            "part": "measure",
            "title": "Extra invented step",
            "summary": "Invented extra step.",
            "scope": "now",
            "not_needed_because": "invented reason",
            "records": [],
        }
    )
    return data


def test_diff_shows_exactly_reword_move_and_add(world):
    store, ids = proposed_and_approved(world)
    bp.propose_blueprint(store, _v2_data(ids), author=AGENT)
    # Until approval the current version is still 1.
    payload = bp.build_blueprint_payload(store)
    assert payload["current"]["version"] == 1
    assert payload["proposal"]["diff"]["added"] == 1
    diff = bp.diff_versions(store, "current", "proposal")
    assert diff["added"] == 1 and diff["removed"] == 0
    assert diff["moved"] == 1 and diff["reworded"] == 1
    assert diff["recordsChanged"] == 0
    assert diff["unchangedCount"] == 10
    changed = {c["stepKey"]: c for c in diff["changes"]}
    assert set(changed) == {"dedup", "arch", "extra-step"}
    assert changed["extra-step"]["change"] == "added"
    assert changed["arch"]["moved"] is True
    assert changed["dedup"]["reworded"] is True


def test_historical_version_keeps_its_exact_text(world):
    store, ids = proposed_and_approved(world)
    row2 = bp.propose_blueprint(store, _v2_data(ids), author=AGENT)
    approve_current(store, row2["versionId"])
    data3 = _v2_data(ids)
    for step in data3["steps"]:
        if step["key"] == "dedup":
            step["summary"] = "Third invented dedup summary."
    row3 = bp.propose_blueprint(store, data3, author=AGENT)
    approve_current(store, row3["versionId"])
    historical = bp.build_historical_version(store, 1)
    assert historical["version"] == 1
    steps = step_by_key(historical)
    assert steps["dedup"]["summary"] == "Remove duplicate records once at loading."
    assert "extra-step" not in steps
    diff = bp.diff_versions(store, 1, 2)
    assert diff["added"] == 1 and diff["moved"] == 1 and diff["reworded"] == 1
    default = bp.diff_versions(store)
    assert default["toVersion"] == 3 and default["fromVersion"] == 2
    with pytest.raises(ResearchError) as caught:
        bp.build_historical_version(store, 99)
    assert caught.value.code == "BLUEPRINT_VERSION_NOT_FOUND"


def test_export_template_round_trips(world):
    store, ids = proposed_and_approved(world)
    text = bp.export_template_yaml(store)
    parsed = bp.parse_proposal_file(text)
    assert parsed["steps"][0]["key"] == "dedup"
    row = bp.propose_blueprint(store, parsed, author=AGENT)
    assert row["status"] == "proposed"
    # The proposal variant exports the same waiting proposal.
    assert "later-threshold" in bp.export_template_yaml(store, proposal=True)


def test_template_drops_withdrawn_links_without_rewriting_history(world):
    store, ids = proposed_and_approved(world)
    rec_id = ids["dec_open"]
    ms.withdraw_decision(store, rec_id, by=quote("Withdraw."), reason="invented")
    text = bp.export_template_yaml(store)
    assert rec_id not in text
    bp.validate_proposal(store, bp.parse_proposal_file(text))
    assert store.conn.execute(
        "SELECT 1 FROM blueprint_step_records WHERE rec_id=?", (rec_id,)
    ).fetchone()


def test_compute_step_state_directly(world):
    store, ids = world
    step = {
        "key": "x",
        "scope": "later",
        "disagreement": "",
        "document": None,
        "records": [{"id": ids["dec_open"], "role": "settles"}],
    }
    primary, states, risks = bp.compute_step_state(store, step, {})
    assert primary == "postponed"
    assert states[0] == "postponed" and "open" in states[1:]
    assert risks == []
    stale, reasons, superseded = bp.compute_step_staleness(
        store, {"approved_at": AT}, step, [ids["dec_open"]]
    )
    assert stale is False and reasons == [] and superseded == []


# ---------------------------------------------------------------- turn check


def test_turn_blueprint_warnings_are_non_blocking(world, monkeypatch):
    from expnote.research import discuss_turn

    store, ids = world
    assert bp.blueprint_warnings(store) == []
    assert discuss_turn.blueprint_turn_warnings(store) == []
    proposed_and_approved(world)
    bp.propose_blueprint(store, _v2_data(ids), author=AGENT)
    store.conn.execute(
        "INSERT INTO record_events(rec_id, action, actor, at) "
        "VALUES(?, 'answer', 'agent:testmodel', '2999-01-01T00:00:00')",
        (ids["dec_settled"],),
    )
    warnings = bp.blueprint_warnings(store)
    codes = [w["code"] for w in warnings]
    assert "BLUEPRINT_STEP_TEXT_STALE" in codes
    assert "BLUEPRINT_UNPLACED_RECORDS" in codes
    assert "BLUEPRINT_PROPOSAL_WAITING" in codes
    data = discuss_turn.with_blueprint_warnings(store, {"findings": []})
    assert data["findings"] == []
    assert {w["code"] for w in data["blueprintWarnings"]} == set(codes)
    monkeypatch.setattr(
        discuss_turn, "unpublished_documents", lambda *args, **kwargs: []
    )
    payload = discuss_turn.turn_check_payload(store, None, "toy")
    assert payload["blueprintWarnings"]
    assert payload["findings"] == [] or all(
        not f["code"].startswith("BLUEPRINT_") for f in payload["findings"]
    )
    assert payload["clean"] == (not payload["findings"])


# ------------------------------------------------- audit regression fixes


def test_edit_text_still_right_clears_the_stale_watermark(world, monkeypatch):
    store, ids = proposed_and_approved(world)
    clock = {"now": "2999-05-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    store.conn.execute(
        "INSERT INTO record_events(rec_id, action, actor, at) "
        "VALUES(?, 'answer', 'agent:testmodel', '2800-01-01T00:00:00')",
        (ids["dec_settled"],),
    )
    assert step_by_key(bp.build_blueprint_payload(store))["dedup"]["stale"] is True
    bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    edited = bp.edit_proposal(
        store, edits={"dedup": {"text_still_right": True}}, author="gui"
    )
    approve_current(store, edited["versionId"])
    step = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert step["stale"] is False
    assert step["textConfirmedAt"] == "2999-05-01T00:00:00"
    assert step["state"] == "settled"


def test_same_second_record_change_marks_step_stale(world, monkeypatch):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    row = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, row["versionId"])
    before = step_by_key(bp.build_blueprint_payload(store))["score"]
    assert before["state"] == "open" and before["stale"] is False
    decide_user(store, ids["dec_open"])
    after = step_by_key(bp.build_blueprint_payload(store))["score"]
    assert after["state"] == "settled"
    assert after["stale"] is True
    assert any(
        r["recordId"] == ids["dec_open"] and r["change"] == "answer"
        for r in after["staleReasons"]
    )


def test_reopened_decision_shows_under_review(world):
    store, ids = proposed_and_approved(world)
    assert step_by_key(bp.build_blueprint_payload(store))["score"]["state"] == "open"
    decide_user(store, ids["dec_open"])
    assert (
        step_by_key(bp.build_blueprint_payload(store))["score"]["state"] == "settled"
    )
    ms.reopen_decision(
        store, ids["dec_open"], by=quote("Reopen the invented decision.")
    )
    step = step_by_key(bp.build_blueprint_payload(store))["score"]
    assert step["state"] == "under_review"
    assert "open" not in step["states"]


def test_all_records_now_entry_keeps_its_later_step_references(world):
    store, ids = world
    data = proposal_data(ids)
    for step in data["steps"]:
        if step["key"] in ("dedup", "arch"):
            step["records"].append(
                {"id": ids["dec_later"], "role": "constrains", "note": ""}
            )
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    groups = bp.build_blueprint_payload(store)["allRecords"]["groups"]
    now_entries = {e["id"]: e for e in groups["now"]}
    assert ids["dec_later"] in now_entries
    entry = now_entries[ids["dec_later"]]
    assert entry["stepKeys"] == ["dedup", "arch", "later-threshold"]
    assert entry["stepLabels"] == [
        "Remove duplicates",
        "Residual network",
        "Threshold schedule",
    ]
    assert ids["dec_later"] not in {e["id"] for e in groups["later"]}


def test_markdown_pipeline_groups_by_part_in_step_order(world):
    store, ids = world
    data = {
        "reason": "Ordered invented pipeline",
        "phases": [{"key": "run", "title": "Run"}],
        "parts": [
            {"key": "data", "title": "Data"},
            {"key": "model", "title": "Model"},
        ],
        "steps": [
            {
                "key": "first",
                "phase": "run",
                "part": "data",
                "position": 1,
                "title": "First invented step",
                "summary": "First invented summary.",
                "scope": "now",
                "records": [],
            },
            {
                "key": "second",
                "phase": "run",
                "part": "model",
                "position": 2,
                "title": "Second invented step",
                "summary": "Second invented summary.",
                "scope": "now",
                "records": [],
            },
            {
                "key": "third",
                "phase": "run",
                "part": "data",
                "position": 3,
                "title": "Third invented step",
                "summary": "Third invented summary.",
                "scope": "now",
                "records": [],
            },
        ],
        "record_groups": [],
        "record_titles": [],
    }
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    text = bp.render_blueprint_markdown(bp.build_blueprint_payload(store))
    first = text.index("First invented step")
    second = text.index("Second invented step")
    third = text.index("Third invented step")
    # As in the flow view: each part once, in the blueprint's order of parts,
    # its steps below it in position order.
    assert first < third < second
    assert text.count("**Data**") == 1
    assert text.index("**Data**") < text.index("**Model**")


def _v2_with_fields(ids):
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["records"][0]["note"] = "Invented note change."
        if step["key"] == "doc-only":
            step["document"]["section"] = "3"
    data["record_groups"][0]["reason"] = "Changed invented reason."
    return data


def test_diff_reports_document_note_and_record_groups(world):
    store, ids = proposed_and_approved(world)
    bp.propose_blueprint(store, _v2_with_fields(ids), author=AGENT)
    diff = bp.diff_versions(store, 1, "proposal")
    changed = {c["stepKey"]: c for c in diff["changes"]}
    assert changed["doc-only"]["documentChanged"] is True
    assert changed["dedup"]["recordsChanged"] is True
    assert diff["documentChanged"] == 1
    assert diff["recordsChanged"] == 1
    assert diff["recordGroupsChanged"] == 1
    assert diff["recordGroupChanges"] == [
        {
            "recordId": ids["dec_principle1"],
            "rec_id": ids["dec_principle1"],
            "change": "changed",
            "added": False,
            "removed": False,
            "changed": True,
            "fields": ["reason"],
            "from": {
                "id": ids["dec_principle1"],
                "rec_id": ids["dec_principle1"],
                "group": "principle",
                "group_key": "principle",
                "short_title": "What counts as invented noise",
                "reason": "Applies to all invented phases",
            },
            "to": {
                "id": ids["dec_principle1"],
                "rec_id": ids["dec_principle1"],
                "group": "principle",
                "group_key": "principle",
                "short_title": "What counts as invented noise",
                "reason": "Changed invented reason.",
            },
        }
    ]


def test_diff_changing_only_record_groups_is_not_no_changes(world):
    store, ids = proposed_and_approved(world)
    data = copy.deepcopy(proposal_data(ids))
    data["record_groups"][0]["short_title"] = "Renamed invented principle"
    bp.propose_blueprint(store, data, author=AGENT)
    diff = bp.diff_versions(store, 1, "proposal")
    assert diff["recordGroupsChanged"] == 1
    assert diff["recordGroupChanges"][0]["fields"] == ["short_title"]
    assert diff["recordGroupsChanged"] != 0


def test_diff_uses_state_at_each_approvals_event_sequence(world):
    store, ids = world
    first = bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    approve_current(store, first["versionId"])
    decide_user(store, ids["dec_open"])
    second = bp.propose_blueprint(
        store, copy.deepcopy(proposal_data(ids)), author=AGENT
    )
    approve_current(store, second["versionId"])
    diff = bp.diff_versions(store, 1, 2)
    change = next(c for c in diff["changes"] if c["stepKey"] == "score")
    assert change["stateChanged"] is True
    assert change["from"]["state"] == "open"
    assert change["to"]["state"] == "settled"
    assert diff["stateChanged"] == 1
    assert diff["reworded"] == 0


def test_diff_refuses_unknown_refs_but_accepts_baseline(world):
    store, ids = proposed_and_approved(world)
    for from_ref, to_ref in ((999, 1), (1, "bogus")):
        with pytest.raises(ResearchError) as caught:
            bp.diff_versions(store, from_ref, to_ref)
        assert caught.value.code == "BLUEPRINT_VERSION_NOT_FOUND"
        assert caught.value.exit_code == 3
    diff = bp.diff_versions(store, "baseline", 1)
    assert diff["added"] == len(proposal_data(ids)["steps"])
    assert diff["from"] is None


def test_malformed_proposal_and_edit_inputs_are_blueprint_invalid(world):
    store, ids = world
    base = proposal_data(ids)
    bad_payloads = []
    for field, value in (
        ("phases", "oops"),
        ("parts", 1),
        ("steps", {"x": 1}),
        ("record_groups", "oops"),
        ("record_titles", 3),
    ):
        data = copy.deepcopy(base)
        data[field] = value
        bad_payloads.append(data)
    data = copy.deepcopy(base)
    data["steps"][0]["records"] = 5
    bad_payloads.append(data)
    data = copy.deepcopy(base)
    data["steps"][0]["also_phases"] = 7
    bad_payloads.append(data)
    for data in bad_payloads:
        with pytest.raises(ResearchError) as caught:
            bp.validate_proposal(store, data)
        assert caught.value.code == "BLUEPRINT_INVALID"
        assert caught.value.exit_code == 2
    with pytest.raises(ResearchError) as caught:
        bp._normalize({"phases": "oops"})
    assert caught.value.code == "BLUEPRINT_INVALID"
    bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    for edits in (
        {"dedup": {"also_phases": 7}},
        {"dedup": "not-a-dict"},
        "not-a-dict",
        [{"step": "dedup", "fields": "bad"}],
        [1],
    ):
        with pytest.raises(ResearchError) as caught:
            bp.edit_proposal(store, edits=edits, author="gui")
        assert caught.value.code == "BLUEPRINT_INVALID"
        assert caught.value.exit_code == 2
    for moves in ([1], [{"group": "parked"}], "bad"):
        with pytest.raises(ResearchError) as caught:
            bp.edit_proposal(store, moves=moves, author="gui")
        assert caught.value.code == "BLUEPRINT_INVALID"
        assert caught.value.exit_code == 2


def test_risk_badge_requires_a_risk_kind_record(world):
    store, ids = world
    data = proposal_data(ids)
    for step in data["steps"]:
        if step["key"] == "threshold":
            for rec in step["records"]:
                if rec["role"] == "risk":
                    rec["id"] = ids["dec_open"]
    with pytest.raises(ResearchError) as caught:
        bp.validate_proposal(store, data)
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert caught.value.exit_code == 2
    step = {
        "key": "invented",
        "scope": "now",
        "disagreement": "",
        "document": None,
        "records": [{"id": ids["dec_open"], "role": "risk"}],
    }
    states = {
        ids["dec_open"]: {
            "id": ids["dec_open"],
            "kind": "decision",
            "status": "open",
        }
    }
    _primary, _all_states, risks = bp.compute_step_state(store, step, states)
    assert risks == []


def test_scope_edit_reassigns_occupied_position_and_move_enforces_reason(world):
    store, ids = world
    data = proposal_data(ids)
    bp.propose_blueprint(store, data, author="agent-a", reason="v1")
    # Switching a now step to later in a phase where later position 1 is occupied
    # must reassign a free position instead of failing duplicate position validation.
    edited = bp.edit_proposal(
        store,
        edits={"score": {"scope": "later", "extends": "dedup"}},
        author="gui",
    )
    loaded = bp.load_version(store, edited["versionId"])
    score = next(s for s in loaded["steps"] if s["step_key"] == "score")
    assert score["scope"] == "later"
    assert score["extends"] == "dedup"
    # Blank reason for parked/overtaken moves must be rejected.
    for group in ("parked", "overtaken"):
        with pytest.raises(ResearchError) as caught:
            bp.edit_proposal(
                store,
                moves={ids["dec_open"]: {"group": group, "reason": "  "}},
                author="gui",
            )
        assert caught.value.code == "BLUEPRINT_INVALID"


def test_historical_diff_reopened_survives_option_add_and_public_ref_bounds(world):
    store, ids = world
    # Approve v1 with dec_open currently open.
    p1 = bp.propose_blueprint(store, proposal_data(ids), author="agent-a")
    w1 = ms.record_words(
        store, ms.relayed_words(quote="Approve v1.", relayed_by="agent:agent-a")
    )
    bp.approve_blueprint(store, p1["versionId"], words_id=w1, actor="agent-a")
    # Answer dec_open, reopen it, then add a new option before approving v2.
    ms.answer_decision(
        store,
        ids["dec_open"],
        "a",
        by=ms.relayed_words(quote="Pick option a.", relayed_by="agent:agent-a"),
    )
    ms.reopen_decision(
        store,
        ids["dec_open"],
        by=ms.relayed_words(quote="Reopen to check.", relayed_by="agent:agent-a"),
    )
    ms.add_option(
        store,
        ids["dec_open"],
        label="c",
        text="Third invented option",
        by="agent:agent-a",
    )
    p2 = bp.propose_blueprint(store, proposal_data(ids), author="agent-a", reason="v2")
    w2 = ms.record_words(
        store, ms.relayed_words(quote="Approve v2.", relayed_by="agent:agent-a")
    )
    bp.approve_blueprint(store, p2["versionId"], words_id=w2, actor="agent-a")
    diff = bp.diff_versions(store, 1, 2)
    # The step linked to dec_open moved from open -> under_review despite option add!
    changed = [c for c in diff["changes"] if c.get("stateChanged")]
    assert any(
        c["from"]["state"] == "open" and c["to"]["state"] == "under_review"
        for c in changed
    )
    # Public diff ref rejects non-ASCII superscript, huge ints, and waiting proposal id.
    p3 = bp.propose_blueprint(store, proposal_data(ids), author="agent-a", reason="v3")
    for bad in ("²", "999999999999999999999999", p3["versionId"]):
        with pytest.raises(ResearchError) as caught:
            bp.diff_versions(store, bad, "proposal")
        assert caught.value.code == "BLUEPRINT_VERSION_NOT_FOUND"
        assert caught.value.exit_code == 3


# --------------------------------------- audit regression fixes (2, 3, 4, 10)


def test_answered_open_role_decision_settles_and_is_stale_without_write(
    world, monkeypatch
):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["records"] = [
                {"id": ids["dec_open"], "role": "open", "note": ""}
            ]
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    before = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert before["state"] == "open"
    assert before["stale"] is False
    versions_before = [
        tuple(r)
        for r in store.conn.execute(
            "SELECT * FROM blueprint_versions ORDER BY version_id"
        )
    ]
    steps_before = [
        tuple(r)
        for r in store.conn.execute(
            "SELECT * FROM blueprint_steps ORDER BY version_id, step_key"
        )
    ]
    clock["now"] = "2026-03-01T00:00:00"
    decide_user(store, ids["dec_open"])
    after = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert after["state"] == "settled"
    assert after["stale"] is True
    assert any(
        r["recordId"] == ids["dec_open"] and r["change"] == "answer"
        for r in after["staleReasons"]
    )
    assert [
        tuple(r)
        for r in store.conn.execute(
            "SELECT * FROM blueprint_versions ORDER BY version_id"
        )
    ] == versions_before
    assert [
        tuple(r)
        for r in store.conn.execute(
            "SELECT * FROM blueprint_steps ORDER BY version_id, step_key"
        )
    ] == steps_before


def test_closed_question_never_leaves_a_step_missing(world, monkeypatch):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    q_drop = ms.new_question(store, text="Invented dropped question?", by=AGENT)
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["records"] = [
                {"id": ids["q_open"], "role": "settles", "note": ""}
            ]
        if step["key"] == "missing-step":
            step["records"] = [{"id": q_drop, "role": "open", "note": ""}]
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    before = step_by_key(bp.build_blueprint_payload(store))
    assert before["dedup"]["state"] == "open"
    assert before["missing-step"]["state"] == "open"
    clock["now"] = "2026-03-01T00:00:00"
    ms.add_finding(
        store,
        statement="Invented finding answers the open question.",
        grade="toy",
        by=AGENT,
        supports=[ids["q_open"]],
        sources=[
            {"kind": "document", "target": ids["doc"], "version_seq": 1}
        ],
    )
    ms.answer_question(
        store, ids["q_open"], answer="Yes, invented level.", by=AGENT
    )
    ms.drop_question(
        store,
        q_drop,
        by=quote("Drop the invented dropped question."),
        reason="invented drop reason",
    )
    after = step_by_key(bp.build_blueprint_payload(store))
    assert after["dedup"]["state"] != "missing"
    assert after["dedup"]["state"] == "settled"
    assert after["missing-step"]["state"] != "missing"
    assert after["missing-step"]["state"] == "settled"
    assert after["dedup"]["stale"] is True
    assert after["missing-step"]["stale"] is True
    assert any(
        r["recordId"] == ids["q_open"] and r["change"] == "answer"
        for r in after["dedup"]["staleReasons"]
    )
    assert any(
        r["recordId"] == q_drop and r["change"] == "drop"
        for r in after["missing-step"]["staleReasons"]
    )


def test_new_link_ignores_older_changes_but_old_link_stays_stale(
    world, monkeypatch
):
    store, ids = world
    clock = {"now": "2026-02-01T00:00:00"}
    monkeypatch.setattr(ms, "now_iso", lambda: clock["now"])
    monkeypatch.setattr(bp, "now_iso", lambda: clock["now"])
    new_record = ids["fillers"][0]
    data = copy.deepcopy(proposal_data(ids))
    for step in data["steps"]:
        if step["key"] == "dedup":
            step["records"] = [
                {"id": ids["dec_open"], "role": "open", "note": ""}
            ]
    first = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, first["versionId"])
    # An older link changes after version 1 was approved.
    clock["now"] = "2026-03-01T00:00:00"
    decide_user(store, ids["dec_open"])
    # The record linked only in version 2 changes before version 2 is approved.
    clock["now"] = "2026-03-02T00:00:00"
    decide_user(store, new_record)
    clock["now"] = "2026-04-01T00:00:00"
    second_data = copy.deepcopy(data)
    for step in second_data["steps"]:
        if step["key"] == "dedup":
            step["records"].append(
                {"id": new_record, "role": "constrains", "note": ""}
            )
    second = bp.propose_blueprint(store, second_data, author=AGENT)
    approve_current(store, second["versionId"])
    step = step_by_key(bp.build_blueprint_payload(store))["dedup"]
    assert step["stale"] is True
    reasons = step["staleReasons"]
    assert any(
        r["recordId"] == ids["dec_open"] and r["change"] == "answer"
        for r in reasons
    )
    assert all(r["recordId"] != new_record for r in reasons)


def test_nested_unknown_keys_and_invalid_inputs_are_refused(world):
    store, ids = world
    base = proposal_data(ids)
    cases = []
    data = copy.deepcopy(base)
    data["nope"] = 1
    cases.append(("top-level nope", data, "nope"))
    data = copy.deepcopy(base)
    data["phases"][0]["nope"] = 1
    cases.append(("phase nope", data, "nope"))
    data = copy.deepcopy(base)
    data["parts"][0]["nope"] = 1
    cases.append(("part nope", data, "nope"))
    data = copy.deepcopy(base)
    data["steps"][0]["disagrement"] = "Invented sources disagree."
    cases.append(("step disagrement", data, "disagrement"))
    data = copy.deepcopy(base)
    for step in data["steps"]:
        if step["key"] == "doc-only":
            step["document"]["nope"] = 1
    cases.append(("document nope", data, "nope"))
    data = copy.deepcopy(base)
    data["steps"][0]["records"][0]["nope"] = 1
    cases.append(("step record nope", data, "nope"))
    data = copy.deepcopy(base)
    data["record_groups"][0]["nope"] = 1
    cases.append(("record group nope", data, "nope"))
    data = copy.deepcopy(base)
    data["record_titles"][0]["nope"] = 1
    cases.append(("record title nope", data, "nope"))
    for name, payload, key in cases:
        with pytest.raises(ResearchError) as caught:
            bp.validate_proposal(store, payload)
        assert caught.value.code == "BLUEPRINT_INVALID", name
        assert caught.value.exit_code == 2, name
        assert key in caught.value.message, name
    typo = copy.deepcopy(base)
    typo["steps"][0]["disagrement"] = "Invented sources disagree."
    with pytest.raises(ResearchError) as caught:
        bp.parse_proposal_file(yaml.safe_dump(typo, sort_keys=False))
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert "disagrement" in caught.value.message
    # Parked without a reason is refused with a clear message.
    data = copy.deepcopy(base)
    for group in data["record_groups"]:
        if group["group"] == "parked":
            group["reason"] = ""
    with pytest.raises(ResearchError) as caught:
        bp.validate_proposal(store, data)
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert "parked" in caught.value.message and "reason" in caught.value.message
    # A Risk record cannot carry role settles; only role risk.
    data = copy.deepcopy(base)
    for step in data["steps"]:
        if step["key"] == "threshold":
            for record in step["records"]:
                if record["id"] == ids["risk_open"]:
                    record["role"] = "settles"
    with pytest.raises(ResearchError) as caught:
        bp.validate_proposal(store, data)
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert "risk" in caught.value.message and "role" in caught.value.message
    # A now step cannot set extends.
    data = copy.deepcopy(base)
    data["steps"][0]["extends"] = "arch"
    with pytest.raises(ResearchError) as caught:
        bp.validate_proposal(store, data)
    assert caught.value.code == "BLUEPRINT_INVALID"
    assert "now" in caught.value.message and "extends" in caught.value.message


def test_moving_one_step_to_front_reports_only_that_step(world):
    store, ids = world

    def pipeline(order):
        return {
            "reason": "Invented ordered pipeline",
            "phases": [{"key": "run", "title": "Run"}],
            "parts": [{"key": "data", "title": "Data"}],
            "steps": [
                {
                    "key": key,
                    "phase": "run",
                    "part": "data",
                    "position": position,
                    "title": f"Invented step {key}",
                    "summary": f"Invented summary for {key}.",
                    "scope": "now",
                    "records": [],
                }
                for position, key in enumerate(order, start=1)
            ],
            "record_groups": [],
            "record_titles": [],
        }

    first = bp.propose_blueprint(
        store, pipeline(["first", "second", "third"]), author=AGENT
    )
    approve_current(store, first["versionId"])
    bp.propose_blueprint(store, pipeline(["third", "first", "second"]), author=AGENT)
    diff = bp.diff_versions(store, 1, "proposal")
    assert diff["moved"] == 1
    moved = [c for c in diff["changes"] if c["moved"]]
    assert [c["stepKey"] for c in moved] == ["third"]
    assert diff["unchangedCount"] == 2


def test_step_text_confirmation_requires_a_boolean(world):
    store, ids = world
    data = proposal_data(ids)
    data["steps"][0]["text_still_right"] = "false"
    with pytest.raises(ResearchError, match="text_still_right"):
        bp.validate_proposal(store, data)


def test_adding_a_now_step_does_not_move_later_steps(world):
    store, ids = world
    data = proposal_data(ids)
    first = data["steps"][0]
    later = dict(first, key="later", scope="later", extends=first["key"], records=[])
    data["steps"] = [first, later]
    row = bp.propose_blueprint(store, data, author=AGENT)
    approve_current(store, row["versionId"])
    data["steps"] = [dict(first, key="new", records=[]), dict(first, position=2), later]
    bp.propose_blueprint(store, data, author=AGENT)
    assert bp.diff_versions(store, 1, "proposal")["moved"] == 0


def test_record_move_from_unplaced_risk_uses_risk_role(world):
    store, ids = world
    risk = ms.add_risk(
        store, statement="Invented extra risk.", fallback="Defer.", by=AGENT
    )
    bp.propose_blueprint(store, proposal_data(ids), author=AGENT)
    bp.edit_proposal(store, moves={risk: "step:dedup"}, author="gui")
    steps = bp.build_blueprint_payload(store)["proposal"]["steps"]
    step = next(s for s in steps if s["step_key"] == "dedup")
    assert any(r["rec_id"] == risk and r["role"] == "risk" for r in step["records"])

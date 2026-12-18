"""The methodology store API: ids, links, sources, user words and the state
machines of Rulings, Decisions, Questions, Findings, Risks, working
agreements, glossary terms and rounds.

All content is invented placeholder text.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest
from minivault import build_vault, make_context, make_workspace, write

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError

AGENT = "agent:test-model"
OTHER = "agent:other-model"
TOPIC = "20260101_alpha"
DOC_TEXT = b"# Alpha report\n\nInvented text.\n"
OPTIONS = [("a", "Placeholder option a"), ("b", "Placeholder option b")]
REF = "Invented Author, Placeholder Title, 2026."


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def said(text="Placeholder words of the user.", topic=None):
    return ms.quoted(text, relayed_by=AGENT, topic=topic)


def naming(*ids):
    """The user's words naming the records a link joins (spec 16 item 65)."""
    return said(f"Placeholder words about {', '.join(ids)}.")


def replacing(*ids):
    """The user's answer naming the Decisions it supersedes (spec 16 item 65)."""
    return said(f"Placeholder answer, replacing {', '.join(ids)}.")


@pytest.fixture
def store():
    s = AnnotationStore.memory()
    with s.transaction():
        s.create_round(TOPIC, title="Alpha placeholder")
        s.create_doc(
            "DOC-0001",
            round_id=TOPIC,
            doc_kind="report",
            slug="alpha",
            title="Alpha report",
            file_key=f"{TOPIC}/reports/01_alpha.md",
            sha256=sha(DOC_TEXT),
            report_seq=1,
        )
    yield s
    s.conn.close()


@pytest.fixture
def note(tmp_path):
    path = tmp_path / "notes" / "placeholder.md"
    write(path, "# Placeholder note\n\nInvented content.\n")
    return path


def refused(code, fn, *args, **kwargs):
    with pytest.raises(ResearchError) as info:
        fn(*args, **kwargs)
    assert info.value.code == code, (info.value.code, info.value.message)
    return info.value


def count(store, table, where="1"):
    return store.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[
        0
    ]


def tally(store):
    tables = ("records", "record_events", "user_words", "links", "source_refs", "meta")
    return {t: count(store, t) for t in tables}


def last_event(store, rec_id):
    return ms.events(store, rec_id)[-1]


def plan_record(store, plan_id="PLAN-0901"):
    # Plan records are created when a plan is first linked (a later stage);
    # the test writes one directly.
    store.conn.execute(
        "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
        "VALUES(?, 'plan', 'Placeholder plan', '2026-01-01T00:00:00', 'system')",
        (plan_id,),
    )
    return plan_id


def finding(store, note, **links):
    return ms.add_finding(
        store,
        statement="Placeholder statement.",
        grade="toy",
        sources=[{"kind": "markdown", "target": str(note)}],
        by=AGENT,
        **links,
    )


def decided(store, *, by=None):
    rec = ms.new_decision(
        store,
        title="Placeholder decision",
        question="Which one?",
        options=OPTIONS,
        by=AGENT,
    )
    if by == "agent":
        ms.default_decision(
            store, rec, "a", method_ref=REF, reasons="Placeholder reasons.", by=AGENT
        )
    else:
        ms.answer_decision(store, rec, "a", by=said())
    return rec


# ---- ids -----------------------------------------------------------------------------


def test_ids_come_from_one_counter_per_prefix_created_on_first_use(store, note):
    assert store.meta_get("seq:RUL") is None and store.meta_get("seq:DSN") is None
    r1 = ms.propose_ruling(
        store,
        set_key="subject",
        title="Placeholder subject",
        body="Invented text.",
        proposed_in=TOPIC,
        by=AGENT,
    )
    q1 = ms.new_question(store, text="Placeholder question one?", by=AGENT)
    q2 = ms.new_question(store, text="Placeholder question two?", by=AGENT)
    f1 = finding(store, note)
    k1 = ms.add_risk(
        store, statement="Placeholder risk.", fallback="Fallback.", by=AGENT
    )
    d1 = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    wa = ms.propose_agreement(store, text="Placeholder agreement.", by=AGENT)
    assert (r1, q1, q2, f1, k1, d1, wa["wa_id"]) == (
        "RUL-0001",
        "QST-0001",
        "QST-0002",
        "FND-0001",
        "RSK-0001",
        "DSN-0001",
        "WA-0001",
    )
    assert store.meta_get("seq:QST") == "2" and store.meta_get("seq:WA") == "1"
    kinds = dict(store.conn.execute("SELECT rec_id, kind FROM records").fetchall())
    assert kinds[r1] == "ruling" and kinds[d1] == "decision" and kinds[f1] == "finding"


def test_ids_are_never_reused_and_a_refused_write_takes_none(store):
    q1 = ms.new_question(store, text="Placeholder?", by=AGENT)
    ms.new_question(store, text="Placeholder two?", by=AGENT)
    before = tally(store)
    refused(
        "ADDRESS_NOT_FOUND",
        ms.new_question,
        store,
        text="Placeholder three?",
        by=AGENT,
        raised_in=["NO-SUCH-ID"],
    )
    assert tally(store) == before and store.meta_get("seq:QST") == "2"
    assert ms.new_question(store, text="Placeholder four?", by=AGENT) == "QST-0003"
    assert q1 == "QST-0001"


def test_api_joins_the_callers_transaction(store):
    with store.transaction():
        q = ms.new_question(store, text="Placeholder?", by=AGENT)
        refused("CONFLICT", ms.reopen_question, store, q, by=AGENT)
        assert ms.resolve_id(store, q)["kind"] == "question"
    assert count(store, "questions") == 1


# ---- the user's words ----------------------------------------------------------------


def test_user_words_are_stored_verbatim_and_validated(store):
    quote = ms.quoted(
        "  Placeholder sentence.  ", relayed_by=AGENT, said_at="2026-01-02"
    )
    choice = ms.chosen(
        "Pick one?",
        "a: first",
        relayed_by=AGENT,
        description="Placeholder.",
        shown=["a: first", "b: second"],
    )
    page = ms.clicked("approve", quote="Typed on the page.", topic=TOPIC)
    ids = [ms.record_words(store, w) for w in (quote, choice, page)]
    rows = [ms.words(store, i) for i in ids]
    assert (
        rows[0]["kind"] == "quote" and rows[0]["quote"] == "  Placeholder sentence.  "
    )
    assert rows[0]["said_at"] == "2026-01-02" and rows[0]["relayed_by"] == AGENT
    assert rows[1]["question"] == "Pick one?"
    # The dialog's description is stored with the options shown, not with
    # the selection.
    assert json.loads(rows[1]["selected_json"]) == [{"label": "a: first"}]
    assert json.loads(rows[1]["shown_json"]) == {
        "description": "Placeholder.",
        "options": [{"label": "a: first"}, {"label": "b: second"}],
    }
    assert ms.shown_of(rows[1]) == (
        "Placeholder.",
        [{"label": "a: first"}, {"label": "b: second"}],
    )
    assert rows[2]["relayed_by"] == "web" and rows[2]["topic_id"] == TOPIC
    assert json.loads(rows[2]["selected_json"]) == ["approve"]
    refused("USER_WORDS_REQUIRED", ms.quoted, "   ", relayed_by=AGENT)
    refused("USER_WORDS_REQUIRED", ms.chosen, "", "a", relayed_by=AGENT)
    refused("USAGE_BAD_ACTOR", ms.quoted, "Words.", relayed_by="someone")
    refused("USAGE_BAD_OPTION", ms.Words, "migrated", "agent:x")
    refused("USAGE_BAD_OPTION", ms.Words, "page", AGENT, selected=("x",))
    refused("ADDRESS_NOT_FOUND", ms.record_words, store, said(topic="20991231_none"))
    refused("USER_WORDS_REQUIRED", ms.record_words, store, "Agent text.")
    refused("USAGE_BAD_ACTOR", ms.new_question, store, text="Q?", by="user")


def test_agent_text_is_never_stored_as_user_words(store, note):
    rul = ms.propose_ruling(
        store,
        set_key="constraints",
        title="Placeholder",
        body="Agent wording.",
        reason="Agent reason.",
        proposed_in=TOPIC,
        by=AGENT,
    )
    dsn = ms.new_decision(
        store,
        title="T",
        question="Q?",
        options=OPTIONS,
        reasons="Agent reasons.",
        by=AGENT,
    )
    ms.default_decision(store, dsn, "a", method_ref=REF, reasons="Agent.", by=AGENT)
    ms.flag_decision(store, dsn, reason="Agent reason.", by=AGENT)
    fnd = finding(store, note, supports=[dsn])
    ms.propose_agreement(store, text="Agent agreement.", by=AGENT)
    ms.propose_term(store, term="Placeholder", definition="Agent definition.", by=AGENT)
    ms.withdraw_ruling_text(store, rul, by=AGENT)
    ms.retract_finding(store, fnd, reason="Agent reason.", by=AGENT)
    assert count(store, "user_words") == 0
    assert count(store, "record_events", "words_id IS NOT NULL") == 0
    assert {e["actor"] for e in ms.events(store, dsn)} == {AGENT}


# ---- links ---------------------------------------------------------------------------


def test_link_add_and_remove_are_events(store, note):
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    fnd = finding(store, note)
    link_id = ms.add_link(store, fnd, "supports", dsn, by=AGENT, note="Placeholder.")
    assert ms.links(store, dsn)["in"][0]["link_id"] == link_id
    assert last_event(store, fnd)["action"] == "link-add"
    refused("LINK_EXISTS", ms.add_link, store, fnd, "supports", dsn, by=AGENT)
    refused(
        "USAGE_EMPTY_TEXT",
        ms.remove_link,
        store,
        fnd,
        "supports",
        dsn,
        by=AGENT,
        reason=" ",
    )
    ms.remove_link(store, fnd, "supports", dsn, by=AGENT, reason="Placeholder.")
    assert ms.links(store, dsn)["in"] == []
    assert len(ms.links(store, dsn, include_removed=True)["in"]) == 1
    assert last_event(store, fnd)["action"] == "link-remove"
    refused(
        "ADDRESS_NOT_FOUND",
        ms.remove_link,
        store,
        fnd,
        "supports",
        dsn,
        by=AGENT,
        reason="Again.",
    )
    assert ms.add_link(store, fnd, "supports", dsn, by=AGENT) != link_id


def test_link_rules_and_bad_ids_are_typed_errors(store, note):
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    qst = ms.new_question(store, text="Q?", by=AGENT)
    fnd = finding(store, note)
    before = tally(store)
    error = refused(
        "LINK_RULE_VIOLATED", ms.add_link, store, dsn, "supports", fnd, by=AGENT
    )
    assert "finding -> decision" in error.details["allowed"]
    refused("LINK_RULE_VIOLATED", ms.add_link, store, dsn, "depends-on", dsn, by=AGENT)
    refused("LINK_RULE_VIOLATED", ms.add_link, store, qst, "raised-in", dsn, by=AGENT)
    refused("USAGE_BAD_OPTION", ms.add_link, store, fnd, "answers", qst, by=AGENT)
    refused(
        "ADDRESS_NOT_FOUND", ms.add_link, store, fnd, "supports", "DSN-9999", by=AGENT
    )
    assert tally(store) == before


def test_raised_in_pointing_at_a_plan_is_refused(store, note):
    plan = plan_record(store)
    qst = ms.new_question(store, text="Q?", by=AGENT)
    refused("LINK_RULE_VIOLATED", ms.add_link, store, qst, "raised-in", plan, by=AGENT)
    before = tally(store)
    refused(
        "LINK_RULE_VIOLATED",
        ms.new_question,
        store,
        text="Q2?",
        by=AGENT,
        raised_in=[plan],
    )
    assert tally(store) == before
    fnd = finding(store, note)
    ms.add_link(store, plan, "produced", fnd, by=AGENT)
    ms.add_link(store, qst, "raised-in", fnd, by=AGENT)
    ms.add_link(store, qst, "raised-in", TOPIC, by=AGENT)
    ms.add_link(store, qst, "raised-in", "DOC-0001", by=AGENT)
    assert {x["dst"] for x in ms.links(store, qst)["out"]} == {fnd, TOPIC, "DOC-0001"}


# ---- Rulings (4.1) -------------------------------------------------------------------


def propose(store, by=AGENT, **extra):
    return ms.propose_ruling(
        store,
        set_key=extra.pop("set_key", "main-line"),
        title=extra.pop("title", "Placeholder ruling"),
        body=extra.pop("body", "Invented ruling text."),
        proposed_in=extra.pop("proposed_in", TOPIC),
        by=by,
        **extra,
    )


def pending(store, rul):
    return ms.ruling(store, rul)["pending"]["text_id"]


def approve(store, rul, by):
    return ms.approve_ruling(store, rul, text_id=pending(store, rul), by=by)


def reject(store, rul, by):
    return ms.reject_ruling(store, rul, text_id=pending(store, rul), by=by)


def test_ruling_proposed_then_approved_by_the_user_is_in_force(store):
    rul = propose(store, reason="Placeholder reason.")
    view = ms.ruling(store, rul)
    assert view["state"] == "proposed" and view["text"] is None
    assert view["pending"]["action"] == "create"
    assert view["pending"]["proposed_by"] == AGENT and view["ordinal"] == 1
    assert (
        propose(store, title="Second") and ms.ruling(store, "RUL-0002")["ordinal"] == 2
    )
    view = approve(store, rul, by=said("Approve it."))
    assert (
        view["state"] == "in-force" and view["text"]["body"] == "Invented ruling text."
    )
    assert view["pending"] is None and view["text"]["decided_words"] is not None
    event = last_event(store, rul)
    assert event["action"] == "approve" and event["actor"] == "user"
    assert ms.words(store, event["words_id"])["quote"] == "Approve it."
    refused(
        "CONFLICT",
        ms.approve_ruling,
        store,
        rul,
        text_id=view["text"]["text_id"],
        by=said(),
    )


def test_ruling_approval_and_rejection_need_the_users_words(store):
    rul = propose(store)
    before = tally(store)
    text_id = pending(store, rul)
    for fn in (ms.approve_ruling, ms.reject_ruling):
        refused("USER_WORDS_REQUIRED", fn, store, rul, text_id=text_id, by=AGENT)
    assert tally(store) == before and ms.ruling(store, rul)["state"] == "proposed"
    refused("USAGE_BAD_OPTION", propose, store, set_key="elsewhere")
    refused("USAGE_BAD_OPTION", propose, store, proposed_in=rul)
    refused("USAGE_MISSING_OPTION", propose, store, proposed_in=None)
    assert tally(store) == before


def test_ruling_rejected_by_the_user(store):
    rul = propose(store)
    view = reject(store, rul, by=ms.clicked("reject"))
    assert view["state"] == "rejected" and view["texts"][0]["status"] == "rejected"
    assert last_event(store, rul)["actor"] == "web"
    refused("CONFLICT", ms.amend_ruling, store, rul, body="New.", reason="R.", by=AGENT)


def test_ruling_amend_keeps_the_old_text_until_approved(store):
    rul = propose(store)
    refused("CONFLICT", ms.amend_ruling, store, rul, body="New.", reason="R.", by=AGENT)
    approve(store, rul, by=said())
    ms.amend_ruling(store, rul, body="Amended text.", reason="Narrower.", by=AGENT)
    view = ms.ruling(store, rul)
    assert view["text"]["body"] == "Invented ruling text." and view["version"] == 1
    assert view["pending"]["action"] == "amend"
    refused("CONFLICT", ms.retire_ruling, store, rul, reason="Again.", by=AGENT)
    view = approve(store, rul, by=said())
    assert view["text"]["body"] == "Amended text." and view["version"] == 2
    ms.amend_ruling(store, rul, body="Third text.", reason="R.", by=AGENT)
    view = reject(store, rul, by=said())
    assert view["state"] == "in-force" and view["text"]["body"] == "Amended text."


def test_ruling_retired_on_the_users_approval(store):
    rul = propose(store)
    approve(store, rul, by=said())
    text = ms.retire_ruling(store, rul, reason="No longer holds.", by=AGENT)
    assert text["action"] == "retire" and ms.ruling(store, rul)["state"] == "in-force"
    view = approve(store, rul, by=said())
    assert view["state"] == "retired" and view["text"] is None
    refused("CONFLICT", ms.retire_ruling, store, rul, reason="R.", by=AGENT)


def test_ruling_text_withdrawn_by_its_agent_or_the_user(store):
    rul = propose(store)
    refused("USER_WORDS_REQUIRED", ms.withdraw_ruling_text, store, rul, by=OTHER)
    view = ms.withdraw_ruling_text(store, rul, by=AGENT)
    assert view["state"] == "rejected" and view["texts"][0]["status"] == "withdrawn"
    assert last_event(store, rul)["action"] == "withdraw"
    refused("CONFLICT", ms.withdraw_ruling_text, store, rul, by=AGENT)
    other = propose(store, by=OTHER)
    approve(store, other, by=said())
    ms.amend_ruling(store, other, body="New.", reason="R.", by=OTHER)
    view = ms.withdraw_ruling_text(store, other, by=said("Drop that change."))
    assert view["state"] == "in-force" and view["pending"] is None


def test_ruling_merge_retires_the_merged_rulings_on_approval(store):
    old = [propose(store, title=f"Old {n}") for n in (1, 2)]
    for rul in old:
        approve(store, rul, by=said())
    new = propose(store, title="Merged", supersedes=old)
    assert [ms.ruling(store, r)["pending"]["action"] for r in old] == ["retire"] * 2
    approve(store, new, by=said("Merge them."))
    states = [ms.ruling(store, r)["state"] for r in (new, *old)]
    assert states == ["in-force", "retired", "retired"]
    words = {ms.ruling(store, r)["texts"][-1]["decided_words"] for r in (new, *old)}
    assert len(words) == 1 and count(store, "user_words") == 3


def test_ruling_merge_rejected_or_withdrawn_keeps_the_merged_rulings(store):
    old = propose(store, title="Old")
    approve(store, old, by=said())
    first = propose(store, title="Merged once", supersedes=[old])
    reject(store, first, by=ms.clicked("reject"))
    view = ms.ruling(store, old)
    assert view["state"] == "in-force" and view["pending"] is None
    assert view["texts"][-1]["status"] == "rejected"
    # The rejected merger supersedes nothing: its link is marked removed.
    assert ms.links(store, old)["in"] == []
    (gone,) = ms.links(store, old, include_removed=True)["in"]
    assert gone["src"] == first and gone["removed_by"] == "system"
    second = propose(store, title="Merged twice", supersedes=[old])
    ms.withdraw_ruling_text(store, second, by=AGENT)
    view = ms.ruling(store, old)
    assert view["state"] == "in-force" and view["texts"][-1]["status"] == "withdrawn"
    assert ms.ruling(store, second)["state"] == "rejected"
    assert ms.links(store, old)["in"] == []
    page = propose(store, title="From the page", by=ms.clicked("propose"))
    assert ms.ruling(store, page)["pending"]["proposed_by"] == "user"
    created_by = store.conn.execute(
        "SELECT created_by FROM records WHERE rec_id=?", (page,)
    ).fetchone()[0]
    assert created_by == "user"


# ---- Decisions (4.2) -----------------------------------------------------------------


def test_decision_opens_with_two_options_or_an_explicit_single(store):
    refused(
        "DECISION_OPTIONS",
        ms.new_decision,
        store,
        title="T",
        question="Q?",
        options=OPTIONS[:1],
        by=AGENT,
    )
    rec = ms.new_decision(
        store,
        title="T",
        question="Q?",
        options=OPTIONS[:1],
        allow_single=True,
        by=AGENT,
    )
    view = ms.decision(store, rec)
    assert view["status"] == "open" and len(view["options"]) == 1
    assert last_event(store, rec)["action"] == "create"
    refused(
        "CONFLICT",
        ms.new_decision,
        store,
        title="T",
        question="Q?",
        options=[("a", "x"), ("a", "y")],
        by=AGENT,
    )


def test_decision_answered_by_the_user_is_decided_at_once(store):
    rec = ms.new_decision(
        store,
        title="T",
        question="Q?",
        by=AGENT,
        options=[{"label": "a", "text": "One", "recommended": True}, ("b", "Two")],
    )
    # "Q?" is too short to name the Decision (spec 16 item 57): its id does.
    choice = ms.chosen(
        f"Q? ({rec})",
        "a: One",
        relayed_by=AGENT,
        shown=[{"label": "a: One", "act": "a"}, {"label": "b: Two", "act": "b"}],
    )
    view = ms.answer_decision(store, rec, "a", by=choice)
    assert view["status"] == "decided" and view["decided_by"] == "user"
    assert view["chosen_label"] == "a"
    answer = view["answers"][-1]
    assert answer["outcome"] == "decided" and answer["words_id"] is not None
    assert last_event(store, rec)["action"] == "answer"


def test_decision_answer_refuses_an_agent_and_a_decided_decision(store):
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    refused("USER_WORDS_REQUIRED", ms.answer_decision, store, rec, "a", by=AGENT)
    refused("ADDRESS_NOT_FOUND", ms.answer_decision, store, rec, "z", by=said())
    assert count(store, "user_words") == 0
    ms.answer_decision(store, rec, "a", by=said())
    refused("CONFLICT", ms.answer_decision, store, rec, "b", by=said())


def test_decision_agent_default_needs_a_method_ref_and_an_agent(store):
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    refused(
        "USAGE_EMPTY_TEXT",
        ms.default_decision,
        store,
        rec,
        "a",
        method_ref=" ",
        reasons="R.",
        by=AGENT,
    )
    refused(
        "USAGE_AGENT_ACT",
        ms.default_decision,
        store,
        rec,
        "a",
        method_ref=REF,
        reasons="R.",
        by=said(),
    )
    view = ms.default_decision(store, rec, "b", method_ref=REF, reasons="R.", by=AGENT)
    assert view["decided_by"] == "agent-default" and view["method_ref"] == REF
    assert view["chosen_label"] == "b"
    refused(
        "CONFLICT",
        ms.default_decision,
        store,
        rec,
        "a",
        method_ref=REF,
        reasons="R.",
        by=AGENT,
    )


def test_decision_review_kept_or_changed(store, note):
    user = decided(store)
    fnd = finding(store, note)
    open_one = ms.new_decision(
        store, title="T", question="Q?", options=OPTIONS, by=AGENT
    )
    refused("CONFLICT", ms.flag_decision, store, open_one, reason="R.", by=AGENT)
    refused("USAGE_EMPTY_TEXT", ms.flag_decision, store, user, reason="", by=AGENT)
    view = ms.flag_decision(store, user, reason="New finding.", source=fnd, by=AGENT)
    assert view["status"] == "review" and view["review_marks"][0]["source"] == fnd
    ms.flag_decision(store, user, reason="New finding.", source=fnd, by=AGENT)
    assert count(store, "review_marks") == 1
    refused("USER_WORDS_REQUIRED", ms.keep_decision, store, user, by=AGENT)
    view = ms.answer_decision(store, user, "a", by=said("Keep a."))
    assert view["status"] == "decided" and view["answers"][-1]["outcome"] == "kept"
    assert view["review_marks"] == [] and last_event(store, user)["action"] == "keep"
    refused(
        "REVIEW_NEEDS_FINDING", ms.flag_decision, store, user, reason="R.", by=AGENT
    )
    ms.retract_finding(store, fnd, reason="Placeholder.", by=AGENT)
    refused(
        "REVIEW_NEEDS_FINDING",
        ms.flag_decision,
        store,
        user,
        reason="R.",
        source=fnd,
        by=AGENT,
    )
    fnd = finding(store, note)
    ms.flag_decision(store, user, reason="Another.", source=fnd, by=AGENT)
    view = ms.answer_decision(store, user, "b", by=said("Switch to b."))
    assert view["answers"][-1]["outcome"] == "changed" and view["chosen_label"] == "b"

    agent = decided(store, by="agent")
    refused("CONFLICT", ms.keep_decision, store, agent, by=AGENT)
    ms.flag_decision(store, agent, reason="R.", by=AGENT)
    view = ms.keep_decision(store, agent, by=AGENT, reasons="Still holds.")
    assert view["answers"][-1]["outcome"] == "kept" and view["status"] == "decided"
    ms.flag_decision(store, agent, reason="R2.", by=AGENT)
    refused("CONFLICT", ms.change_decision, store, agent, "a", reasons="R.", by=AGENT)
    view = ms.change_decision(store, agent, "b", reasons="Better.", by=AGENT)
    assert view["chosen_label"] == "b" and view["decided_by"] == "agent-default"


def test_decision_reopened_by_the_user_or_an_agent_for_its_own(store):
    user = decided(store)
    agent = decided(store, by="agent")
    refused("USER_WORDS_REQUIRED", ms.reopen_decision, store, user, by=AGENT)
    view = ms.reopen_decision(store, user, by=said("Reopen it."))
    assert view["status"] == "open" and view["chosen"] is None
    assert view["answers"][-1]["outcome"] == "reopened"
    refused("CONFLICT", ms.reopen_decision, store, user, by=said())
    ms.flag_decision(store, agent, reason="R.", by=AGENT)
    view = ms.reopen_decision(store, agent, by=AGENT, reasons="Unclear.")
    assert view["status"] == "open" and view["review_marks"] == []


def test_decided_decision_supersedes_the_old_one(store):
    old_user = decided(store)
    old_agent = decided(store, by="agent")
    new = ms.new_decision(
        store,
        title="New",
        question="Q?",
        options=OPTIONS,
        by=AGENT,
        supersedes=[old_user, old_agent],
    )
    assert ms.decision(store, old_user)["status"] == "decided"
    before = tally(store)
    refused(
        "USER_WORDS_REQUIRED",
        ms.default_decision,
        store,
        new,
        "a",
        method_ref=REF,
        reasons="R.",
        by=AGENT,
    )
    assert tally(store) == before
    ms.answer_decision(store, new, "a", by=replacing(old_user))
    for old in (old_user, old_agent):
        view = ms.decision(store, old)
        assert view["status"] == "superseded" and view["chosen"] is None
        assert view["answers"][-1]["decided_by"] == "system"
        assert last_event(store, old)["action"] == "supersede"
    later = decided(store)
    before = tally(store)
    refused(
        "USER_WORDS_REQUIRED", ms.add_link, store, later, "supersedes", new, by=AGENT
    )
    assert tally(store) == before and ms.decision(store, new)["status"] == "decided"


def test_decision_withdrawn_while_open(store):
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    refused("USAGE_EMPTY_TEXT", ms.withdraw_decision, store, rec, by=AGENT)
    view = ms.withdraw_decision(store, rec, by=AGENT, reason="Question gone.")
    assert view["status"] == "withdrawn"
    assert view["answers"][-1]["outcome"] == "withdrawn"
    refused("CONFLICT", ms.withdraw_decision, store, decided(store), by=said())
    other = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    assert ms.withdraw_decision(store, other, by=said())["status"] == "withdrawn"


def test_decision_option_added_while_open_or_under_review(store, note):
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ms.add_option(store, rec, label="c", text="Option c", by=AGENT)
    refused("CONFLICT", ms.add_option, store, rec, label="c", text="Again", by=AGENT)
    ms.answer_decision(store, rec, "c", by=said())
    refused("CONFLICT", ms.add_option, store, rec, label="d", text="D", by=AGENT)
    ms.flag_decision(store, rec, reason="R.", source=finding(store, note), by=AGENT)
    ms.add_option(store, rec, label="d", text="Option d", by=AGENT)
    assert [o["label"] for o in ms.decision(store, rec)["options"]] == list("abcd")


# ---- Questions (4.3) -----------------------------------------------------------------


def test_question_answered_only_with_a_finding(store, note):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT, raised_in=[TOPIC])
    refused(
        "QUESTION_NEEDS_FINDING",
        ms.answer_question,
        store,
        qst,
        answer="Placeholder.",
        by=AGENT,
    )
    fnd = finding(store, note, contradicts=[qst])
    refused("USAGE_AGENT_ACT", ms.answer_question, store, qst, answer="A.", by=said())
    row = ms.answer_question(store, qst, answer="Placeholder answer.", by=AGENT)
    assert row["status"] == "answered" and row["closed_by"] == AGENT
    refused("CONFLICT", ms.answer_question, store, qst, answer="Again.", by=AGENT)
    ms.retract_finding(store, fnd, reason="Wrong.", by=AGENT)
    other = ms.new_question(store, text="Other?", by=AGENT)
    # A retracted Finding is linked to nothing new (spec 16, item 33).
    before = tally(store)
    refused("FINDING_RETRACTED", ms.add_link, store, fnd, "supports", other, by=AGENT)
    refused("FINDING_RETRACTED", ms.add_link, store, other, "raised-in", fnd, by=AGENT)
    assert tally(store) == before
    refused(
        "QUESTION_NEEDS_FINDING",
        ms.answer_question,
        store,
        other,
        answer="A.",
        by=AGENT,
    )


def test_question_converted_into_a_decision(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    refused("USAGE_BAD_OPTION", ms.convert_question, store, qst, to=TOPIC, by=AGENT)
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    row = ms.convert_question(store, qst, to=dsn, by=AGENT)
    assert row["status"] == "converted"
    assert ms.links(store, qst)["in"][0]["src"] == dsn
    refused("CONFLICT", ms.convert_question, store, qst, to=dsn, by=said())
    other = ms.new_question(store, text="Other?", by=AGENT)
    assert ms.convert_question(store, other, to=dsn, by=said())["closed_by"] == "user"


def test_question_dropped_only_on_the_users_words(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    refused(
        "USER_WORDS_REQUIRED",
        ms.drop_question,
        store,
        qst,
        by=AGENT,
        reason="Not needed.",
    )
    refused("USAGE_EMPTY_TEXT", ms.drop_question, store, qst, by=said())
    row = ms.drop_question(store, qst, by=said("Drop it."), reason="User dropped it.")
    assert row["status"] == "dropped" and row["closed_by"] == "user"
    assert last_event(store, qst)["words_id"] is not None
    other = ms.new_question(store, text="Other?", by=AGENT)
    assert ms.drop_question(store, other, by=ms.clicked("drop"))["status"] == "dropped"


def test_question_reopened_after_an_answer_or_a_drop(store, note):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    refused("CONFLICT", ms.reopen_question, store, qst, by=AGENT)
    finding(store, note, supports=[qst])
    ms.answer_question(store, qst, answer="Placeholder.", by=AGENT)
    row = ms.reopen_question(store, qst, by=AGENT, reason="New data.")
    assert row["status"] == "open" and row["answer"] == "" and row["closed_at"] is None
    ms.drop_question(store, qst, by=said(), reason="R.")
    assert ms.reopen_question(store, qst, by=said())["status"] == "open"
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ms.convert_question(store, qst, to=dsn, by=AGENT)
    refused("CONFLICT", ms.reopen_question, store, qst, by=said())


# ---- Findings (4.4) ------------------------------------------------------------------


def test_finding_without_a_source_is_refused(store):
    before = tally(store)
    refused(
        "FINDING_NEEDS_SOURCE",
        ms.add_finding,
        store,
        statement="S.",
        grade="toy",
        sources=[],
        by=AGENT,
    )
    refused(
        "SOURCE_MISSING",
        ms.add_finding,
        store,
        statement="S.",
        grade="toy",
        sources=[{"kind": "markdown", "target": "/nonexistent/x.md"}],
        by=AGENT,
    )
    refused(
        "USAGE_BAD_OPTION",
        ms.add_finding,
        store,
        statement="S.",
        grade="guess",
        sources=[{"kind": "zotero"}],
        by=AGENT,
    )
    refused(
        "USAGE_AGENT_ACT",
        ms.add_finding,
        store,
        statement="S.",
        grade="toy",
        sources=[{"kind": "zotero"}],
        by=said(),
    )
    assert tally(store) == before


def test_last_source_of_a_finding_cannot_be_removed(store, note):
    fnd = finding(store, note)
    (only,) = ms.sources(store, fnd)
    refused(
        "FINDING_NEEDS_SOURCE",
        ms.remove_source,
        store,
        only["ref_id"],
        by=AGENT,
        reason="Placeholder.",
    )
    second = ms.add_source(
        store,
        fnd,
        by=AGENT,
        kind="zotero",
        target="ABCD2345",
        title="Placeholder",
        citation=REF,
    )
    ms.remove_source(store, only["ref_id"], by=AGENT, reason="Replaced.")
    assert [s["ref_id"] for s in ms.sources(store, fnd)] == [second["ref_id"]]
    assert last_event(store, fnd)["action"] == "source-remove"
    refused(
        "FINDING_NEEDS_SOURCE",
        ms.remove_source,
        store,
        second["ref_id"],
        by=said(),
        reason="R.",
    )
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ref = ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(note))
    ms.remove_source(store, ref["ref_id"], by=AGENT, reason="A decision may cite none.")
    assert ms.sources(store, dsn) == []


def test_no_consequence_only_on_a_finding_a_plan_produced(store, note):
    fnd = finding(store, note)
    refused(
        "NOT_A_PLAN_FINDING",
        ms.mark_no_consequence,
        store,
        fnd,
        reason="Placeholder.",
        by=AGENT,
    )
    ms.add_link(store, plan_record(store), "produced", fnd, by=AGENT)
    refused(
        "USAGE_AGENT_ACT", ms.mark_no_consequence, store, fnd, reason="R.", by=said()
    )
    row = ms.mark_no_consequence(store, fnd, reason="Does not bear on it.", by=AGENT)
    assert row["no_consequence"] == "Does not bear on it."
    assert row["no_consequence_by"] == AGENT
    row = ms.clear_no_consequence(store, fnd, by=said())
    assert row["no_consequence"] == "" and row["no_consequence_by"] is None
    refused("CONFLICT", ms.clear_no_consequence, store, fnd, by=AGENT)


def test_finding_retracted_and_superseded(store, note):
    old = finding(store, note)
    new = finding(store, note)
    refused("USAGE_EMPTY_TEXT", ms.retract_finding, store, old, reason="", by=AGENT)
    row = ms.retract_finding(
        store, old, reason="Wrong run.", superseded_by=new, by=AGENT
    )
    assert row["status"] == "retracted" and row["retract_reason"] == "Wrong run."
    assert ms.links(store, old)["in"][0]["src"] == new
    refused("CONFLICT", ms.retract_finding, store, old, reason="Again.", by=said())
    assert (
        ms.retract_finding(store, new, reason="R.", by=said())["status"] == "retracted"
    )


# ---- Risks (4.5) ---------------------------------------------------------------------


def test_realized_risk_puts_the_decisions_it_depends_on_under_review(store, note):
    dsn = decided(store)
    still_open = ms.new_decision(
        store, title="T", question="Q?", options=OPTIONS, by=AGENT
    )
    rsk = ms.add_risk(
        store,
        statement="Placeholder risk.",
        fallback="Placeholder fallback.",
        depends_on=[dsn, still_open],
        by=AGENT,
    )
    refused(
        "USAGE_BAD_OPTION",
        ms.realize_risk,
        store,
        rsk,
        evidence=dsn,
        note="N.",
        by=AGENT,
    )
    refused(
        "USAGE_AGENT_ACT",
        ms.realize_risk,
        store,
        rsk,
        evidence=dsn,
        note="N.",
        by=said(),
    )
    fnd = finding(store, note)
    row = ms.realize_risk(store, rsk, evidence=fnd, note="It happened.", by=AGENT)
    assert row["status"] == "realized" and row["flagged"] == [dsn]
    view = ms.decision(store, dsn)
    assert view["status"] == "review"
    assert view["review_marks"][0]["source"] == fnd
    assert view["review_marks"][0]["marked_by"] == "system"
    assert last_event(store, dsn)["actor"] == "system"
    assert ms.decision(store, still_open)["status"] == "open"
    refused("CONFLICT", ms.realize_risk, store, rsk, evidence=fnd, note="N.", by=AGENT)
    refused("CONFLICT", ms.retire_risk, store, rsk, by=said())


def test_risk_retired_and_reopened(store):
    rsk = ms.add_risk(store, statement="Risk.", fallback="Fallback.", by=AGENT)
    refused("USAGE_EMPTY_TEXT", ms.retire_risk, store, rsk, by=AGENT)
    row = ms.retire_risk(store, rsk, by=AGENT, note="No longer relevant.")
    assert row["status"] == "retired"
    refused("CONFLICT", ms.retire_risk, store, rsk, by=said())
    assert ms.reopen_risk(store, rsk, by=AGENT)["status"] == "open"
    refused("CONFLICT", ms.reopen_risk, store, rsk, by=said())
    assert ms.retire_risk(store, rsk, by=said())["status"] == "retired"
    assert ms.reopen_risk(store, rsk, by=said())["status"] == "open"
    assert [e["action"] for e in ms.events(store, rsk)] == [
        "create",
        "retire",
        "reopen",
        "retire",
        "reopen",
    ]


# ---- sources -------------------------------------------------------------------------


def mtimes(*paths):
    return [p.stat().st_mtime_ns for p in paths]


def test_five_source_kinds_are_snapshotted_and_targets_left_alone(
    store, tmp_path, note
):
    vault = tmp_path / "obsidian-vault"
    vault_note = vault / "Folder" / "Placeholder Note.md"
    write(vault_note, "---\nkind: x\n---\n# Heading\n\nInvented.\n")
    root, proj = build_vault(tmp_path)
    ev = proj / "evidence" / "EV-MOCK-0001.md"
    write(ev, "---\ntype: evidence\nid: EV-MOCK-0001\n---\n# Placeholder evidence\n")
    plan_file = proj / "plans" / "PLAN-900A--demo.md"
    make_workspace(
        "w1",
        runs=[{"id": "0012345", "topic": "placeholder"}],
        docs=[{"id": "doc00001", "title": "Placeholder analysis", "body": "Invented."}],
    )
    context = make_context(root, proj)
    context.entry.workspaces.append("w1")
    targets = (note, vault_note, plan_file, ev)
    before = mtimes(*targets)

    from expnote.research.view import open_view

    with open_view(context=context) as view:
        resolve = ms.view_plan_material(view)
        fnd = ms.add_finding(
            store,
            statement="Placeholder statement.",
            grade="literature",
            by=AGENT,
            resolve_plan_material=resolve,
            sources=[
                {"kind": "markdown", "target": str(note), "anchor": "§1"},
                {
                    "kind": "obsidian",
                    "target": "Folder/Placeholder Note",
                    "vault_root": str(vault),
                },
                {
                    "kind": "document",
                    "target": "DOC-0001",
                    "version_seq": 1,
                    "anchor": '"Invented text"',
                },
                {
                    "kind": "zotero",
                    "target": "ABCD2345",
                    "title": "Placeholder paper",
                    "citation": REF,
                    "library": "group:42",
                },
                {"kind": "plan-material", "plan_part": "plan", "target": "PLAN-900A"},
                {
                    "kind": "plan-material",
                    "plan_part": "evidence",
                    "target": "EV-MOCK-0001",
                },
                {
                    "kind": "plan-material",
                    "plan_part": "analysis",
                    "target": "w1:doc00001",
                },
            ],
        )
        refused(
            "SOURCE_MISSING",
            ms.add_source,
            store,
            fnd,
            by=AGENT,
            kind="plan-material",
            plan_part="result",
            target="RES-NONE",
            resolve_plan_material=resolve,
        )
        result = ms.add_source(
            store,
            fnd,
            by=AGENT,
            kind="plan-material",
            plan_part="result",
            target="RES-PLAN-900A",
            resolve_plan_material=resolve,
        )
        assert (
            ms.inspect_source(store, result["ref_id"], resolve_plan_material=resolve)[
                "state"
            ]
            == "ok"
        )

    assert mtimes(*targets) == before
    refs = {(s["kind"], s["plan_part"]): s for s in ms.sources(store, fnd)}
    assert len(refs) == 8
    md = refs[("markdown", None)]
    assert md["title"] == "Placeholder note" and md["target"] == str(note.resolve())
    assert md["content_sha256"] == sha(note.read_bytes())
    assert md["location"] == str(note.resolve()) and md["check_state"] == "ok"
    ob = refs[("obsidian", None)]
    assert ob["target"] == "Folder/Placeholder Note.md"
    assert ob["title"] == "Placeholder Note"
    assert ob["location"] == str(vault_note.resolve())
    assert ob["content_sha256"] == sha(vault_note.read_bytes())
    doc = refs[("document", None)]
    assert doc["title"] == "Alpha report" and doc["content_sha256"] == sha(DOC_TEXT)
    assert doc["version_seq"] == 1 and doc["anchor"] == '"Invented text"'
    zot = refs[("zotero", None)]
    assert zot["check_state"] == "unchecked" and zot["content_sha256"] is None
    assert zot["citation"] == REF and zot["library"] == "group:42"
    plan = refs[("plan-material", "plan")]
    assert Path(plan["location"]).resolve() == plan_file.resolve() and plan["title"]
    assert plan["content_sha256"] == sha(plan_file.read_bytes())
    assert refs[("plan-material", "evidence")]["title"] == "Placeholder evidence"
    analysis = refs[("plan-material", "analysis")]
    assert analysis["title"] == "Placeholder analysis"
    assert analysis["content_sha256"] == sha(b"Invented.")
    assert analysis["location"] == ""
    assert refs[("plan-material", "result")]["content_sha256"]


def test_source_inputs_are_validated(store, tmp_path, note):
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    rul = propose(store)
    text = tmp_path / "plain.txt"
    write(text, "Invented.")
    cases = [
        ("SOURCE_OWNER", rul, dict(kind="markdown", target=str(note))),
        ("SOURCE_OWNER", TOPIC, dict(kind="markdown", target=str(note))),
        ("USAGE_BAD_OPTION", dsn, dict(kind="web", target="x")),
        ("USAGE_BAD_OPTION", dsn, dict(kind="markdown", target=str(text))),
        ("USAGE_BAD_OPTION", dsn, dict(kind="markdown", target="notes/x.md")),
        ("USAGE_BAD_OPTION", dsn, dict(kind="markdown", target=str(note), title="T")),
        ("USAGE_BAD_OPTION", dsn, dict(kind="obsidian", target="x.md")),
        (
            "USAGE_BAD_OPTION",
            dsn,
            dict(
                kind="obsidian", target="../escape.md", vault_root=str(tmp_path / "v")
            ),
        ),
        (
            "SOURCE_MISSING",
            dsn,
            dict(kind="obsidian", target="none.md", vault_root=str(tmp_path)),
        ),
        (
            "USAGE_BAD_OPTION",
            dsn,
            dict(kind="zotero", target="abcd2345", title="T", citation=REF),
        ),
        ("USAGE_EMPTY_TEXT", dsn, dict(kind="zotero", target="ABCD2345", title="T")),
        (
            "USAGE_BAD_OPTION",
            dsn,
            dict(
                kind="zotero",
                target="ABCD2345",
                title="T",
                citation=REF,
                library="shared",
            ),
        ),
        ("USAGE_BAD_OPTION", dsn, dict(kind="document", target="DOC-0001")),
        (
            "SOURCE_MISSING",
            dsn,
            dict(kind="document", target="DOC-0001", version_seq=9),
        ),
        ("USAGE_BAD_OPTION", dsn, dict(kind="plan-material", target="PLAN-1")),
        (
            "USAGE_BAD_OPTION",
            dsn,
            dict(kind="plan-material", plan_part="plan", target="PLAN-1"),
        ),
        (
            "USAGE_BAD_OPTION",
            dsn,
            dict(kind="plan-material", plan_part="draft", target="PLAN-1"),
        ),
    ]
    before = tally(store)
    for code, owner, options in cases:
        refused(code, ms.add_source, store, owner, by=AGENT, **options)
    assert tally(store) == before
    ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(note))
    refused(
        "SOURCE_EXISTS",
        ms.add_source,
        store,
        dsn,
        by=AGENT,
        kind="markdown",
        target=str(note),
    )
    ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(note), anchor="§2")


def test_source_inspected_checked_and_refreshed(store, tmp_path, note):
    fnd = finding(store, note)
    (ref,) = ms.sources(store, fnd)
    zot = ms.add_source(
        store,
        fnd,
        by=AGENT,
        kind="zotero",
        target="WXYZ6789",
        title="Placeholder",
        citation=REF,
    )
    assert ms.inspect_source(store, ref["ref_id"])["state"] == "ok"
    assert ms.check_source(store, zot["ref_id"], by=AGENT) == "unchecked"
    write(note, "# Renamed note\n\nChanged content.\n")
    found = ms.inspect_source(store, ref["ref_id"])
    assert found["state"] == "changed" and found["current"]["title"] == "Renamed note"
    assert ms.sources(store, fnd)[0]["check_state"] == "ok"
    assert ms.check_source(store, ref["ref_id"], by=AGENT) == "changed"
    assert ms.sources(store, fnd)[0]["check_state"] == "changed"
    assert last_event(store, fnd)["action"] == "source-check"
    new = ms.refresh_source(store, ref["ref_id"], by=AGENT)
    assert new["title"] == "Renamed note" and new["check_state"] == "ok"
    assert new["content_sha256"] == sha(note.read_bytes())
    assert last_event(store, fnd)["action"] == "source-refresh"
    refused("USAGE_BAD_OPTION", ms.refresh_source, store, zot["ref_id"], by=AGENT)
    note.unlink()
    assert ms.inspect_source(store, ref["ref_id"])["state"] == "missing"
    refused("SOURCE_MISSING", ms.refresh_source, store, ref["ref_id"], by=AGENT)
    refused("ADDRESS_NOT_FOUND", ms.inspect_source, store, 999)


# ---- working agreements and glossary terms (4.7) -------------------------------------


def test_agent_proposed_agreement_is_proposed_and_not_in_force(store):
    row = ms.propose_agreement(store, text="Placeholder agreement.", by=AGENT)
    assert row["status"] == "proposed" and row["in_force"] is False
    assert row["proposed_by"] == AGENT and row["words_id"] is None
    assert [a["in_force"] for a in ms.agreements(store)] == [False]
    assert last_event(store, row["wa_id"])["action"] == "propose"
    text = "Placeholder agreement."
    refused(
        "USER_WORDS_REQUIRED",
        ms.approve_agreement,
        store,
        row["wa_id"],
        expected_text=text,
        by=AGENT,
    )
    row = ms.approve_agreement(
        store, row["wa_id"], expected_text=text, by=said("Agreed.")
    )
    assert row["status"] == "agreed" and row["in_force"] is True
    assert ms.words(store, row["words_id"])["quote"] == "Agreed."
    refused(
        "CONFLICT",
        ms.approve_agreement,
        store,
        row["wa_id"],
        expected_text=text,
        by=said(),
    )


def test_agreement_in_the_users_words_is_agreed_at_once(store):
    row = ms.propose_agreement(store, text="Placeholder rule.", by=said("Do this."))
    assert row["status"] == "agreed" and row["in_force"] is True
    assert row["proposed_by"] == "user" and row["words_id"] is not None
    assert last_event(store, row["wa_id"])["action"] == "agree"
    refused(
        "USAGE_BAD_OPTION",
        ms.propose_agreement,
        store,
        text="T.",
        by=AGENT,
        replaces=[TOPIC],
    )


def test_agreement_retired_by_the_user_or_withdrawn_by_its_agent(store):
    agreed = ms.propose_agreement(store, text="Rule one.", by=said())
    refused(
        "USER_WORDS_REQUIRED", ms.retire_agreement, store, agreed["wa_id"], by=AGENT
    )
    row = ms.retire_agreement(store, agreed["wa_id"], by=said("Retire it."))
    assert row["status"] == "retired" and row["in_force"] is False
    assert row["words_id"] != agreed["words_id"]
    refused("CONFLICT", ms.retire_agreement, store, agreed["wa_id"], by=said())
    proposed = ms.propose_agreement(store, text="Rule two.", by=AGENT)
    refused(
        "USER_WORDS_REQUIRED", ms.retire_agreement, store, proposed["wa_id"], by=OTHER
    )
    row = ms.retire_agreement(store, proposed["wa_id"], by=AGENT, reason="Mine.")
    assert row["status"] == "retired" and row["words_id"] is None
    assert last_event(store, proposed["wa_id"])["action"] == "withdraw"
    rejected = ms.propose_agreement(store, text="Rule three.", by=AGENT)
    assert (
        ms.retire_agreement(store, rejected["wa_id"], by=ms.clicked("reject"))["status"]
        == "retired"
    )
    assert ms.agreements(store) == []


def test_agent_proposed_term_is_not_in_force_and_user_words_term_is_agreed(store):
    agent = ms.propose_term(
        store, term="Placeholder term", definition="Invented.", by=AGENT
    )
    assert agent["status"] == "proposed" and agent["in_force"] is False
    assert agent["topic_id"] is None and agent["proposed_by"] == AGENT
    refused(
        "CONFLICT",
        ms.propose_term,
        store,
        term="placeholder  TERM",
        definition="Again.",
        by=said(),
    )
    user = ms.propose_term(
        store, term="Other term", definition="Invented.", by=said("Call it this.")
    )
    assert user["status"] == "agreed" and user["in_force"] is True
    assert user["agreed_by"] == "relayed"
    assert user["basis_id"] == f"words:{user['words_id']}"
    assert user["basis_quote"] == "Call it this."
    assert [t["id"] for t in ms.terms(store)] == [user["id"], agent["id"]]
    assert count(store, "annotation_events", "entity_type='glossary'") == 2


def test_term_agreed_by_the_user_and_retired(store):
    term = ms.propose_term(store, term="Placeholder", definition="Invented.", by=AGENT)
    refused(
        "USER_WORDS_REQUIRED",
        ms.agree_term,
        store,
        term["id"],
        expected_version=1,
        by=AGENT,
    )
    row = ms.agree_term(store, term["id"], expected_version=1, by=ms.clicked("agree"))
    assert row["status"] == "agreed" and row["agreed_by"] == "user"
    assert ms.words(store, row["words_id"])["kind"] == "page"
    other = ms.propose_term(store, term="Second", definition="Invented.", by=AGENT)
    choice = ms.chosen(
        f"Agree that Second ({other['id']}) means: Invented.?",
        "yes",
        relayed_by=AGENT,
        shown=[{"label": "yes", "act": "agree"}, {"label": "no", "act": "reject"}],
    )
    row2 = ms.agree_term(store, other["id"], expected_version=1, by=choice)
    assert row2["agreed_by"] == "relayed" and row2["basis_quote"] is None
    refused("USER_WORDS_REQUIRED", ms.retire_term, store, term["id"], by=AGENT)
    assert ms.retire_term(store, term["id"], by=said())["status"] == "retired"
    mine = ms.propose_term(store, term="Third", definition="Invented.", by=AGENT)
    refused("USER_WORDS_REQUIRED", ms.retire_term, store, mine["id"], by=OTHER)
    row = ms.retire_term(store, mine["id"], by=AGENT)
    assert row["status"] == "retired" and row["user_rev"] == 0
    assert last_event(store, mine["id"])["action"] == "withdraw"
    refused(
        "CONFLICT",
        ms.agree_term,
        store,
        mine["id"],
        expected_version=mine["version"] + 1,
        by=said(),
    )


# ---- rounds (4.8) --------------------------------------------------------------------


def round_row(store, topic=TOPIC, round_no=1):
    return dict(
        store.conn.execute(
            "SELECT * FROM discussion_rounds WHERE topic_id=? AND round_no=?",
            (topic, round_no),
        ).fetchone()
    )


def test_round_close_without_the_users_words_is_refused(store):
    before = tally(store)
    refused("USER_WORDS_REQUIRED", ms.close_round, store, TOPIC, by=AGENT)
    refused("USER_WORDS_REQUIRED", ms.close_round, store, TOPIC, by=None)
    assert tally(store) == before and round_row(store)["status"] == "open"


def test_round_close_points_at_the_users_words(store):
    row = ms.close_round(store, TOPIC, by=said("Close this round."), note="Done.")
    assert row["status"] == "closed" and row["closed_by"] == "relayed"
    assert row["close_note"] == "Done." and row["close_basis"] is None
    words = ms.words(store, round_row(store)["close_words"])
    assert words["quote"] == "Close this round." and words["topic_id"] == TOPIC
    event = last_event(store, f"{TOPIC}#1")
    assert event["action"] == "close" and event["words_id"] == words["words_id"]
    refused("CONFLICT", ms.close_round, store, TOPIC, by=said())
    refused("ADDRESS_NOT_FOUND", ms.close_round, store, "20991231_none", by=said())


def test_round_closed_on_the_page(store):
    store.create_round("20260102_beta", title="Beta placeholder")
    row = ms.close_round(store, "20260102_beta", by=ms.clicked("close round"))
    assert row["closed_by"] == "user-ui"
    assert ms.words(store, row["close_words"])["kind"] == "page"


# ---- id resolution (3.15 steps 1-3) --------------------------------------------------


def test_resolve_id_finds_records_tables_and_aliases(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    wa = ms.propose_agreement(store, text="Rule.", by=AGENT)["wa_id"]
    term = ms.propose_term(store, term="Placeholder", definition="D.", by=AGENT)["id"]
    store.conn.execute(
        "INSERT INTO record_aliases(alias, rec_id) VALUES('decision:research:7', ?)",
        (qst,),
    )
    store.conn.execute("UPDATE discussion_topics SET title='Renamed placeholder'")
    assert ms.resolve_id(store, qst) == dict(
        id=qst,
        kind="question",
        via="record",
        title="Placeholder?",
        table="records",
        shadowed=[],
    )
    assert ms.resolve_id(store, TOPIC)["title"] == "Renamed placeholder"
    assert ms.resolve_id(store, "DOC-0001")["kind"] == "document"
    assert ms.resolve_id(store, wa)["kind"] == "agreement"
    assert ms.resolve_id(store, term) == dict(
        id=term,
        kind="term",
        via="table",
        title="Placeholder",
        table="glossary_terms",
        shadowed=[],
    )
    alias = ms.resolve_id(store, "decision:research:7")
    assert alias == dict(
        id=qst,
        kind="question",
        via="alias",
        title="Placeholder?",
        table="records",
        shadowed=[],
    )
    assert set(ms.resolve_id(store, wa)) == set(alias)
    refused("ADDRESS_NOT_FOUND", ms.resolve_id, store, "WA-0099")
    refused("ADDRESS_NOT_FOUND", ms.resolve_id, store, "N5")


def test_module_never_replaces_or_deletes_rows():
    # REPLACE conflict resolution skips the never-deleted triggers; the API only
    # inserts rows and updates the columns that may change. The scan reads the
    # code and its SQL strings, not comments, and matches whole SQL phrases.
    path = Path(ms.__file__)
    with path.open("rb") as handle:
        code = "\n".join(
            token.string
            for token in tokenize.tokenize(handle.readline)
            if token.type != tokenize.COMMENT
        ).upper()
    for phrase in (r"OR\s+REPLACE", r"REPLACE\s+INTO", r"ON\s+CONFLICT"):
        assert not re.search(rf"\b{phrase}\b", code), phrase
    # Records, links, answers, words and events are never deleted. The only rows
    # removed are bookkeeping: a draft batch once its last draft is sent, and a
    # reader's cursor on an Ask that is recalled.
    deleted = set(re.findall(r"\bDELETE\s+FROM\s+(\w+)", code))
    assert deleted <= {"REVIEW_BATCHES", "READER_CURSORS"}, deleted
    # The scan can see a real clause: it would catch one in a SQL string.
    sample = "conn.execute('INSERT OR REPLACE INTO t VALUES (1)')  # ON CONFLICT"
    assert re.search(r"\bOR\s+REPLACE\b", sample.upper())


# ---- supersedes: only the user takes a record out of force (spec 16, items 7-10) ----


def test_supersedes_link_from_a_decided_decision_needs_the_users_words(store):
    old = decided(store)
    new = decided(store)
    before = tally(store)
    refused("USER_WORDS_REQUIRED", ms.add_link, store, new, "supersedes", old, by=AGENT)
    assert tally(store) == before and ms.decision(store, old)["status"] == "decided"
    ms.add_link(store, new, "supersedes", old, by=said(f"{new} replaces {old}."))
    assert ms.decision(store, old)["status"] == "superseded"
    assert last_event(store, new)["words_id"] is not None
    refused(
        "USER_WORDS_REQUIRED",
        ms.remove_link,
        store,
        new,
        "supersedes",
        old,
        by=AGENT,
        reason="Placeholder.",
    )
    refused("CONFLICT", ms.add_link, store, old, "supersedes", new, by=naming(new))
    # The user removes the link: no Decision supersedes `old` any more.
    ms.remove_link(store, new, "supersedes", old, by=naming(old), reason="Placeholder.")
    view = ms.decision(store, old)
    assert view["status"] == "decided" and view["chosen_label"] == "a"
    assert view["decided_by"] == "user"


def test_open_decision_supersedes_link_takes_effect_when_decided(store):
    old = decided(store)
    new = ms.new_decision(store, title="New", question="Q?", options=OPTIONS, by=AGENT)
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    assert ms.decision(store, old)["status"] == "decided"
    ms.remove_link(store, new, "supersedes", old, by=AGENT, reason="Not yet.")
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    before = tally(store)
    refused(
        "USER_WORDS_REQUIRED",
        ms.default_decision,
        store,
        new,
        "a",
        method_ref=REF,
        reasons="R.",
        by=AGENT,
    )
    assert tally(store) == before and ms.decision(store, new)["status"] == "open"
    ms.answer_decision(store, new, "b", by=replacing(old))
    assert ms.decision(store, old)["status"] == "superseded"
    refused(
        "USER_WORDS_REQUIRED",
        ms.remove_link,
        store,
        new,
        "supersedes",
        old,
        by=AGENT,
        reason="Placeholder.",
    )


def test_withdrawn_decision_supersedes_nothing(store):
    old = decided(store)
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    ms.convert_question(store, qst, to=new, by=AGENT)
    ms.withdraw_decision(store, new, by=AGENT, reason="Question gone.")
    assert ms.links(store, old)["in"] == []
    (gone,) = ms.links(store, old, include_removed=True)["in"]
    assert gone["src"] == new and gone["removed_by"] == "system"
    assert ms.decision(store, old)["status"] == "decided"
    # `new` was never decided: the Question converted into it is open again.
    assert ms.links(store, qst)["in"] == []
    assert ms.question_row(store, qst)["status"] == "open"
    refused("CONFLICT", ms.add_link, store, new, "supersedes", old, by=naming(old))


def test_ruling_supersedes_a_ruling_only_by_a_merge_the_user_approves(store):
    old = propose(store, title="Old")
    approve(store, old, by=said())
    other = propose(store, title="Other")
    before = tally(store)
    for by in (AGENT, naming(old)):
        refused("USAGE_BAD_OPTION", ms.add_link, store, other, "supersedes", old, by=by)
    assert tally(store) == before
    new = propose(store, title="Merged", supersedes=[old])
    refused(
        "CONFLICT",
        ms.remove_link,
        store,
        new,
        "supersedes",
        old,
        by=naming(old),
        reason="Placeholder.",
    )
    approve(store, new, by=said())
    assert ms.ruling(store, old)["state"] == "retired"
    refused(
        "USER_WORDS_REQUIRED",
        ms.remove_link,
        store,
        new,
        "supersedes",
        old,
        by=AGENT,
        reason="Placeholder.",
    )


def test_merge_is_refused_when_a_merged_ruling_has_a_pending_text(store):
    old = propose(store, title="Old")
    approve(store, old, by=said())
    ms.retire_ruling(
        store, old, reason="The user's own retirement.", by=said("Drop it.")
    )
    before = tally(store)
    refused("CONFLICT", propose, store, title="Merged", supersedes=[old])
    assert tally(store) == before
    assert ms.ruling(store, old)["pending"]["proposed_by"] == "user"


def test_merge_cascade_acts_only_on_the_retire_texts_the_merge_proposed(store):
    # A merge's retire text withdrawn on its own takes that Ruling out of the
    # merge; a retire text proposed afterwards by another agent is left alone.
    old = propose(store, title="Old")
    approve(store, old, by=said())
    new = propose(store, title="Merger", supersedes=[old])
    assert last_event(store, new)["action"] == "merge"
    ms.withdraw_ruling_text(store, old, by=AGENT)
    assert ms.links(store, old)["in"] == []
    ms.retire_ruling(store, old, reason="Unrelated.", by=OTHER)
    approve(store, new, by=said("Approve the merger."))
    view = ms.ruling(store, old)
    assert view["state"] == "in-force" and view["pending"]["proposed_by"] == OTHER
    # Withdrawing a merger does not withdraw the user's own retire text.
    kept = propose(store, title="Kept")
    approve(store, kept, by=said())
    merger = propose(store, title="Second merger", supersedes=[kept])
    reject(store, kept, by=said("Do not retire it in this merge."))
    assert ms.links(store, kept)["in"] == []
    ms.retire_ruling(store, kept, reason="The user's reason.", by=said("Retire it."))
    ms.withdraw_ruling_text(store, merger, by=AGENT)
    view = ms.ruling(store, kept)
    assert view["state"] == "in-force"
    assert view["pending"]["proposed_by"] == "user"
    assert view["pending"]["status"] == "proposed"


# ---- approvals name what the user saw (spec 16, item 8) ------------------------------


def three_kinds(text="Placeholder text."):
    return (
        said("Approve."),
        ms.chosen(f"Approve this? {text}", "Approve", relayed_by=AGENT),
        ms.clicked("approve"),
    )


def test_stale_ruling_approval_is_refused_for_every_kind_of_words(store):
    rul = propose(store)
    approve(store, rul, by=said())
    ms.amend_ruling(
        store, rul, body="Amended text the user saw.", reason="R.", by=AGENT
    )
    seen = pending(store, rul)
    ms.withdraw_ruling_text(store, rul, by=AGENT)
    ms.amend_ruling(store, rul, body="Different text.", reason="R.", by=AGENT)
    current = pending(store, rul)
    before = tally(store)
    for by in three_kinds("Amended text the user saw."):
        for fn in (ms.approve_ruling, ms.reject_ruling):
            error = refused("CONFLICT", fn, store, rul, text_id=seen, by=by)
            assert error.details == {"expected": seen, "pending": current}
    for bad in (str(current), True, None):
        refused(
            "USAGE_BAD_OPTION", ms.approve_ruling, store, rul, text_id=bad, by=said()
        )
    assert tally(store) == before
    assert ms.ruling(store, rul)["text"]["body"] == "Invented ruling text."
    view = ms.approve_ruling(store, rul, text_id=current, by=said())
    assert view["text"]["body"] == "Different text." and view["version"] == 2


def test_agent_cannot_approve_or_reject_an_amend_or_a_retire_text(store):
    rul = propose(store)
    approve(store, rul, by=said())
    for make in (
        lambda: ms.amend_ruling(store, rul, body="New.", reason="R.", by=AGENT),
        lambda: ms.retire_ruling(store, rul, reason="R.", by=AGENT),
    ):
        text = make()
        before = tally(store)
        for fn in (ms.approve_ruling, ms.reject_ruling):
            refused(
                "USER_WORDS_REQUIRED", fn, store, rul, text_id=text["text_id"], by=AGENT
            )
        assert tally(store) == before
        ms.withdraw_ruling_text(store, rul, by=AGENT)
    view = ms.ruling(store, rul)
    assert view["state"] == "in-force" and view["version"] == 1


def test_stale_term_and_agreement_approvals_are_refused(store):
    term = ms.propose_term(store, term="Placeholder", definition="First.", by=AGENT)
    # Another writer changes the proposed term after the user saw version 1.
    store.conn.execute(
        "UPDATE glossary_terms SET definition='Second.', version=2 WHERE id=?",
        (term["id"],),
    )
    before = tally(store)
    for by in three_kinds():
        error = refused(
            "CONFLICT", ms.agree_term, store, term["id"], expected_version=1, by=by
        )
        assert error.exit_code == 5 and error.details == {"expected": 1, "current": 2}
    refused(
        "USAGE_BAD_OPTION",
        ms.agree_term,
        store,
        term["id"],
        expected_version="2",
        by=said(),
    )
    assert tally(store) == before
    assert ms.agree_term(store, term["id"], expected_version=2, by=said())["in_force"]
    wa = ms.propose_agreement(store, text="Placeholder rule A.", by=AGENT)["wa_id"]
    for by in three_kinds():
        refused(
            "CONFLICT",
            ms.approve_agreement,
            store,
            wa,
            expected_text="Placeholder rule B.",
            by=by,
        )
    refused(
        "USAGE_BAD_OPTION",
        ms.approve_agreement,
        store,
        wa,
        expected_text=None,
        by=said(),
    )
    row = ms.approve_agreement(
        store, wa, expected_text="  Placeholder\n rule A. ", by=ms.clicked("agree")
    )
    assert row["in_force"] is True


# ---- terminal choices are checked in the store (spec 16, item 12) --------------------


def picks(selected, shown=None, question="Pick? Q?"):
    """A dialog over OPTIONS, each shown option standing for its own label."""
    if shown is None:
        shown = [
            {"label": label, "description": text, "act": label}
            for label, text in OPTIONS
        ]
    return ms.chosen(question, selected, relayed_by=AGENT, shown=shown)


def test_choice_selects_only_shown_options_and_names_the_option(store):
    refused(
        "CHOICE_MISMATCH",
        ms.chosen,
        "Pick? Q?",
        "c",
        relayed_by=AGENT,
        shown=["a", "b"],
    )
    refused(
        "CHOICE_MISMATCH",
        ms.chosen,
        "Pick? Q?",
        ["a", "c"],
        relayed_by=AGENT,
        shown=[{"label": "a"}, {"label": "b"}],
    )
    assert ms.chosen("Pick? Q?", " A ", relayed_by=AGENT, shown=["a", "b"]).selected
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    before = tally(store)
    for by in (
        picks("b: Placeholder option b"),
        picks(["a", "b"]),
        picks("b", [{"label": "a", "act": "a"}, {"label": "b", "act": "a"}]),
        picks("a", [{"label": "a", "act": "b"}, {"label": "b", "act": "b"}]),
        picks("a", [{"label": "a"}, {"label": "b", "act": "b"}]),
        ms.chosen("Pick? Q?", "a", relayed_by=AGENT),
    ):
        refused("CHOICE_MISMATCH", ms.answer_decision, store, rec, "a", by=by)
    for selected in ("c", "ab", "a b"):
        refused("CHOICE_MISMATCH", picks, selected)
    assert tally(store) == before
    view = ms.answer_decision(
        store, rec, "a", by=picks("A) Placeholder option a", question=f"Pick {rec}?")
    )
    assert view["chosen_label"] == "a"
    other = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    by_text = picks("placeholder  option b", question=f"Pick {other}?")
    assert ms.answer_decision(store, other, "b", by=by_text)["chosen_label"] == "b"


def test_a_label_prefix_never_selects_an_option(store):
    rec = ms.new_decision(
        store,
        title="T",
        question="Q?",
        options=[("1", "Option one"), ("1.5", "Option one and a half")],
        by=AGENT,
    )
    shown = [
        {"label": "1", "description": "Option one", "act": "1"},
        {"label": "1.5", "description": "Option one and a half", "act": "1.5"},
    ]
    # The selection names the shown option "1.5" only, never "1".
    assert ms.chosen("Pick? Q?", "1.5", relayed_by=AGENT, shown=shown).selected
    refused(
        "CHOICE_MISMATCH",
        ms.answer_decision,
        store,
        rec,
        "1",
        by=ms.chosen("Pick? Q?", "1.5", relayed_by=AGENT, shown=shown),
    )
    for selected in ("opt. two", "1.5 Option one", "1) Option one and a half"):
        refused(
            "CHOICE_MISMATCH",
            ms.chosen,
            "Pick? Q?",
            selected,
            relayed_by=AGENT,
            shown=[{"label": "1", "description": "Option one", "act": "1"}],
        )
    for selected in (
        "1",
        "1. Option one",
        "1 - option ONE",
        "Option one",
        "1:Option one",
    ):
        by = ms.chosen(
            "Pick? Q?",
            selected,
            relayed_by=AGENT,
            shown=[{"label": "1", "description": "Option one", "act": "1"}],
        )
        assert ms._check_act(by, "1") is None
    view = ms.answer_decision(
        store,
        rec,
        "1",
        by=ms.chosen(f"Pick {rec}?", "1: Option one", relayed_by=AGENT, shown=shown),
    )
    assert view["chosen_label"] == "1"


def test_choice_on_a_ruling_text_must_show_that_text(store):
    rul = propose(store, body="Invented ruling\ntext.")
    text_id = pending(store, rul)
    before = tally(store)
    acts = [
        {"label": "Approve", "act": "approve"},
        {"label": "Reject", "act": "reject"},
    ]
    for fn, label in ((ms.approve_ruling, "Approve"), (ms.reject_ruling, "Reject")):
        refused(
            "CHOICE_TEXT_MISMATCH",
            fn,
            store,
            rul,
            text_id=text_id,
            by=ms.chosen("Approve the ruling?", label, relayed_by=AGENT, shown=acts),
        )
    assert tally(store) == before
    shown = ms.chosen(
        "Approve this text?\n\nInvented   ruling text.",
        "Approve",
        relayed_by=AGENT,
        shown=acts,
    )
    assert ms.approve_ruling(store, rul, text_id=text_id, by=shown)["state"] == (
        "in-force"
    )
    second = propose(store, title="Second", body="Second invented text.")
    described = ms.chosen(
        "Approve?",
        "Reject",
        relayed_by=AGENT,
        shown=[
            {
                "label": "Approve",
                "description": "Second invented text.",
                "act": "approve",
            },
            {"label": "Reject", "act": "reject"},
        ],
    )
    view = ms.reject_ruling(store, second, text_id=pending(store, second), by=described)
    assert view["state"] == "rejected"
    # The text shown only as an option's label counts too.
    third = propose(store, title="Third", body="Third text.")
    labelled = ms.chosen(
        f"Approve {third}?",
        "Third text.",
        relayed_by=AGENT,
        shown=[
            {"label": "Third text.", "act": "approve"},
            {"label": "No", "act": "reject"},
        ],
    )
    view = ms.approve_ruling(store, third, text_id=pending(store, third), by=labelled)
    assert view["state"] == "in-force"


# ---- decisions: who decided (spec 16, items 15 and 18) -------------------------------


def test_users_answer_on_an_agent_default_decision_clears_method_ref(store):
    rec = decided(store, by="agent")
    ms.flag_decision(store, rec, reason="Placeholder.", by=AGENT)
    view = ms.answer_decision(store, rec, "b", by=said("Use b."))
    assert view["decided_by"] == "user" and view["method_ref"] == ""
    assert any(
        json.loads(e["after"] or "{}").get("method_ref") == REF
        for e in ms.events(store, rec)
    )


def test_agent_reopen_is_history_not_an_agent_default_decision(store):
    rec = decided(store, by="agent")
    view = ms.reopen_decision(store, rec, by=AGENT, reasons="Unclear.")
    assert view["decided_by"] is None and view["status"] == "open"
    assert view["answers"][-1]["outcome"] == "reopened"
    assert view["answers"][-1]["decided_by"] == "agent-default"


def test_user_cannot_flag_and_agent_cannot_change_the_users_decision(store, note):
    user = decided(store)
    fnd = finding(store, note)
    before = tally(store)
    refused("USAGE_AGENT_ACT", ms.flag_decision, store, user, reason="R.", by=said())
    assert tally(store) == before
    ms.flag_decision(store, user, reason="Placeholder.", source=fnd, by=AGENT)
    before = tally(store)
    refused(
        "USER_WORDS_REQUIRED",
        ms.change_decision,
        store,
        user,
        "b",
        reasons="R.",
        by=AGENT,
    )
    assert tally(store) == before and ms.decision(store, user)["chosen_label"] == "a"


def test_empty_texts_are_refused(store, note):
    fnd = finding(store, note)
    ms.add_link(store, plan_record(store), "produced", fnd, by=AGENT)
    before = tally(store)
    refused(
        "USAGE_EMPTY_TEXT", ms.mark_no_consequence, store, fnd, reason=" ", by=AGENT
    )
    refused(
        "USAGE_EMPTY_TEXT", ms.add_risk, store, statement=" ", fallback="F.", by=AGENT
    )
    refused(
        "USAGE_EMPTY_TEXT", ms.add_risk, store, statement="R.", fallback="", by=AGENT
    )
    assert tally(store) == before


# ---- sources (spec 16, items 13-14) --------------------------------------------------


def test_source_check_writes_an_event_only_when_the_state_changes(store, note):
    fnd = finding(store, note)
    (ref,) = ms.sources(store, fnd)
    count_events = len(ms.events(store, fnd))
    for _ in range(5):
        assert ms.check_source(store, ref["ref_id"], by=AGENT) == "ok"
    assert len(ms.events(store, fnd)) == count_events
    assert ms.sources(store, fnd)[0]["checked_at"] is not None
    write(note, "# Changed\n")
    for _ in range(3):
        assert ms.check_source(store, ref["ref_id"], by=AGENT) == "changed"
    note.unlink()
    for _ in range(2):
        assert ms.check_source(store, ref["ref_id"], by=AGENT) == "missing"
    checks = [e for e in ms.events(store, fnd) if e["action"] == "source-check"]
    assert [json.loads(e["after"])["state"] for e in checks] == ["changed", "missing"]


@contextlib.contextmanager
def deadline(seconds):
    """Fail instead of hanging (a FIFO opened for reading blocks)."""

    def expire(*_):
        raise TimeoutError("the source target was opened and blocked")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def test_non_regular_and_unreadable_targets_are_typed_errors(store, tmp_path, note):
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    fifo = tmp_path / "pipe.md"
    os.mkfifo(fifo)
    folder = tmp_path / "folder.md"
    folder.mkdir()
    vault = tmp_path / "vault"
    vault.mkdir()
    os.mkfifo(vault / "Pipe.md")
    before = tally(store)
    with deadline(10):
        for target in (fifo, folder):
            refused(
                "SOURCE_NOT_A_FILE",
                ms.add_source,
                store,
                dsn,
                by=AGENT,
                kind="markdown",
                target=str(target),
            )
        refused(
            "SOURCE_NOT_A_FILE",
            ms.add_source,
            store,
            dsn,
            by=AGENT,
            kind="obsidian",
            target="Pipe",
            vault_root=str(vault),
        )
        assert tally(store) == before
        ref = ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(note))
        note.unlink()
        os.mkfifo(note)
        refused("SOURCE_NOT_A_FILE", ms.inspect_source, store, ref["ref_id"])
        refused("SOURCE_NOT_A_FILE", ms.check_source, store, ref["ref_id"], by=AGENT)
        refused("SOURCE_NOT_A_FILE", ms.refresh_source, store, ref["ref_id"], by=AGENT)
    if os.geteuid() == 0:
        pytest.skip("root reads a file without read permission")
    locked = tmp_path / "locked.md"
    write(locked, "# Locked\n")
    locked.chmod(0)
    try:
        error = refused(
            "SOURCE_UNREADABLE",
            ms.add_source,
            store,
            dsn,
            by=AGENT,
            kind="markdown",
            target=str(locked),
        )
        assert error.exit_code == 3
    finally:
        locked.chmod(0o644)


def test_obsidian_targets_are_normalised_and_stay_in_the_vault(store, tmp_path):
    vault = tmp_path / "vault"
    write(vault / "F" / "Note.md", "# Note\n\nInvented.\n")
    write(tmp_path / "outside.md", "# Outside\n")
    write(tmp_path / "elsewhere" / "X.md", "# Elsewhere\n")
    (vault / "link.md").symlink_to(tmp_path / "outside.md")
    (vault / "Out").symlink_to(tmp_path / "elsewhere")
    (vault / "Alias").symlink_to(vault / "F")
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)

    def cite(target):
        return ms.add_source(
            store, dsn, by=AGENT, kind="obsidian", target=target, vault_root=str(vault)
        )

    before = tally(store)
    for target in (str(vault / "F" / "Note.md"), "link.md", "Out/X.md", "../outside"):
        refused("USAGE_BAD_OPTION", cite, target)
    assert tally(store) == before
    ref = cite("F/../F/./Note")
    assert ref["target"] == "F/Note.md"
    for spelling in ("F//Note.md", "Alias/Note.md", "./F/Note"):
        refused("SOURCE_EXISTS", cite, spelling)


# ---- id resolution and allocation ----------------------------------------------------


def test_resolve_id_reports_a_shadowed_alias(store):
    first = ms.new_question(store, text="First?", by=AGENT)
    second = ms.new_question(store, text="Second?", by=AGENT)
    store.conn.execute(
        "INSERT INTO record_aliases(alias, rec_id) VALUES(?, ?)", (second, first)
    )
    found = ms.resolve_id(store, second)
    assert found["id"] == second and found["shadowed"] == [first]
    store.conn.execute(
        "INSERT INTO record_aliases(alias, rec_id) VALUES('TERM-0001', ?)", (first,)
    )
    assert ms.resolve_id(store, "TERM-0001")["via"] == "alias"
    term = ms.propose_term(store, term="Placeholder", definition="D.", by=AGENT)
    found = ms.resolve_id(store, term["id"])
    assert found["via"] == "table" and found["shadowed"] == [first]


CONCURRENT_WRITER = """
import sqlite3, sys
from pathlib import Path
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
path = Path(sys.argv[1])
store = AnnotationStore(
    sqlite3.connect(path, timeout=60, isolation_level=None), path
)
ids = []
for k in range(int(sys.argv[2])):
    if k % 2:
        ids.append(ms.new_question(store, text=f"Placeholder {k}?", by="agent:x"))
    else:
        row = ms.propose_agreement(store, text=f"Placeholder {k}.", by="agent:x")
        ids.append(row["wa_id"])
print(" ".join(ids))
"""


def test_concurrent_processes_allocate_distinct_ids(tmp_path):
    path = tmp_path / "store.sqlite"
    source = AnnotationStore.memory()
    target = sqlite3.connect(path)
    source.conn.backup(target)
    target.close()
    source.conn.close()
    root = Path(ms.__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": str(root)}
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", CONCURRENT_WRITER, str(path), "12"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for _ in range(4)
    ]
    outs = [p.communicate(timeout=180) for p in procs]
    assert [p.returncode for p in procs] == [0] * 4, [err for _, err in outs]
    ids = [i for out, _ in outs for i in out.split()]
    assert len(ids) == 48 and len(set(ids)) == 48
    check = sqlite3.connect(path)
    try:
        seq = dict(check.execute("SELECT key, value FROM meta WHERE key LIKE 'seq:%'"))
        assert seq == {"seq:QST": "24", "seq:WA": "24"}
        assert check.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        check.close()


# ---- every user act checks a terminal choice's act (spec 16, items 20-21) ------------

BODY = "Placeholder text the user saw."
OTHER_ACT = "placeholder-other-act"


def dialog(act, picked="Go", text=""):
    """A terminal dialog offering `act` (Go), another act (Other) and an option
    that declares none (Later); `text` is shown in the question."""
    return ms.chosen(
        f"Placeholder dialog? {text}".strip(),
        picked,
        relayed_by=AGENT,
        shown=[
            {"label": "Go", "description": "Placeholder.", "act": act},
            {"label": "Other", "act": OTHER_ACT},
            {"label": "Later"},
        ],
    )


def in_force(store, **extra):
    rul = propose(store, **extra)
    approve(store, rul, by=said())
    return rul


def produced_finding(store, note):
    fnd = finding(store, note)
    ms.add_link(store, plan_record(store), "produced", fnd, by=AGENT)
    ms.mark_no_consequence(store, fnd, reason="Placeholder.", by=AGENT)
    return fnd


def under_review(store, note):
    rec = decided(store)
    ms.flag_decision(
        store, rec, reason="Placeholder.", source=finding(store, note), by=AGENT
    )
    return rec


def proposed_term(store):
    return ms.propose_term(store, term="Placeholder", definition=BODY, by=AGENT)["id"]


def agreed_term(store):
    return ms.propose_term(store, term="Placeholder", definition=BODY, by=said())["id"]


def proposed_agreement(store):
    return ms.propose_agreement(store, text=BODY, by=AGENT)["wa_id"]


def agreed_agreement(store):
    return ms.propose_agreement(store, text=BODY, by=said())["wa_id"]


# name -> (setup(store, note) -> act(by), the act's name, the text it shows: the
# text acted on, or the id or text of the record acted on)
USER_ACTS = {
    "approve_ruling": (
        lambda s, n: (
            lambda r: lambda by: ms.approve_ruling(s, r, text_id=pending(s, r), by=by)
        )(propose(s, body=BODY)),
        "approve",
        BODY,
    ),
    "approve_ruling (amend)": (
        lambda s, n: (
            lambda r: (
                ms.amend_ruling(s, r, body=BODY, reason="R.", by=AGENT),
                lambda by: ms.approve_ruling(s, r, text_id=pending(s, r), by=by),
            )[1]
        )(in_force(s)),
        "approve",
        BODY,
    ),
    "approve_ruling (retire)": (
        lambda s, n: (
            lambda r: (
                ms.retire_ruling(s, r, reason=BODY, by=AGENT),
                lambda by: ms.approve_ruling(s, r, text_id=pending(s, r), by=by),
            )[1]
        )(in_force(s)),
        "approve",
        f"Retire RUL-0001? {BODY}",
    ),
    "reject_ruling": (
        lambda s, n: (
            lambda r: lambda by: ms.reject_ruling(s, r, text_id=pending(s, r), by=by)
        )(propose(s, body=BODY)),
        "reject",
        BODY,
    ),
    "withdraw_ruling_text": (
        lambda s, n: (lambda r: lambda by: ms.withdraw_ruling_text(s, r, by=by))(
            propose(s)
        ),
        "withdraw",
        "Withdraw RUL-0001?",
    ),
    "propose_ruling": (
        lambda s, n: lambda by: propose(s, by=by),
        "propose",
        "Invented ruling text.",
    ),
    "amend_ruling": (
        lambda s, n: (
            lambda r: lambda by: ms.amend_ruling(s, r, body="New.", reason="R.", by=by)
        )(in_force(s)),
        "amend",
        "Amend RUL-0001?",
    ),
    "retire_ruling": (
        lambda s, n: (lambda r: lambda by: ms.retire_ruling(s, r, reason="R.", by=by))(
            in_force(s)
        ),
        "retire",
        "Retire RUL-0001?",
    ),
    "answer_decision": (
        lambda s, n: (lambda d: lambda by: ms.answer_decision(s, d, "Go", by=by))(
            ms.new_decision(
                s,
                title="T",
                question="Q?",
                options=[("Go", "Placeholder."), ("Other", "Another.")],
                by=AGENT,
            )
        ),
        "Go",
        "Answer DSN-0001?",
    ),
    "reopen_decision": (
        lambda s, n: (lambda d: lambda by: ms.reopen_decision(s, d, by=by))(decided(s)),
        "reopen",
        "Reopen DSN-0001?",
    ),
    "withdraw_decision": (
        lambda s, n: (lambda d: lambda by: ms.withdraw_decision(s, d, by=by))(
            ms.new_decision(s, title="T", question="Q?", options=OPTIONS, by=AGENT)
        ),
        "withdraw",
        "Withdraw DSN-0001?",
    ),
    "new_decision": (
        lambda s, n: (
            lambda by: ms.new_decision(
                s, title="T", question="Q?", options=OPTIONS, by=by
            )
        ),
        "create",
        "Q?",
    ),
    "add_option": (
        lambda s, n: (
            lambda d: lambda by: ms.add_option(s, d, label="c", text="C.", by=by)
        )(under_review(s, n)),
        "option-add",
        "Add an option to DSN-0001?",
    ),
    "add_link": (
        lambda s, n: (
            lambda f: lambda by: ms.add_link(s, f, "raised-in", TOPIC, by=by)
        )(finding(s, n)),
        "link-add",
        f"Link FND-0001 to {TOPIC}?",
    ),
    "remove_link": (
        lambda s, n: (
            lambda f: (
                ms.add_link(s, f, "raised-in", TOPIC, by=AGENT),
                lambda by: ms.remove_link(s, f, "raised-in", TOPIC, by=by, reason="R."),
            )[1]
        )(finding(s, n)),
        "link-remove",
        f"Unlink FND-0001 from {TOPIC}?",
    ),
    "add_source": (
        lambda s, n: (
            lambda d: (
                lambda by: ms.add_source(s, d, by=by, kind="markdown", target=str(n))
            )
        )(ms.new_decision(s, title="T", question="Q?", options=OPTIONS, by=AGENT)),
        "source-add",
        "Cite it for DSN-0001?",
    ),
    "refresh_source": (
        lambda s, n: (
            lambda f: (
                lambda by: ms.refresh_source(s, ms.sources(s, f)[0]["ref_id"], by=by)
            )
        )(finding(s, n)),
        "source-refresh",
        "Refresh the source of FND-0001?",
    ),
    "remove_source": (
        lambda s, n: (
            lambda d: (
                ms.add_source(s, d, by=AGENT, kind="markdown", target=str(n)),
                lambda by: ms.remove_source(
                    s, ms.sources(s, d)[0]["ref_id"], by=by, reason="R."
                ),
            )[1]
        )(ms.new_decision(s, title="T", question="Q?", options=OPTIONS, by=AGENT)),
        "source-remove",
        "Remove the source of DSN-0001?",
    ),
    "new_question": (
        lambda s, n: lambda by: ms.new_question(s, text="Q?", by=by),
        "create",
        "Q?",
    ),
    "convert_question": (
        lambda s, n: (lambda q, d: lambda by: ms.convert_question(s, q, to=d, by=by))(
            ms.new_question(s, text="Q?", by=AGENT),
            ms.new_decision(s, title="T", question="Q?", options=OPTIONS, by=AGENT),
        ),
        "convert",
        "Convert QST-0001 into DSN-0001?",
    ),
    "drop_question": (
        lambda s, n: (lambda q: lambda by: ms.drop_question(s, q, by=by, reason="R."))(
            ms.new_question(s, text="Q?", by=AGENT)
        ),
        "drop",
        "Drop QST-0001?",
    ),
    "reopen_question": (
        lambda s, n: (
            lambda q: (
                ms.drop_question(s, q, by=said(), reason="R."),
                lambda by: ms.reopen_question(s, q, by=by),
            )[1]
        )(ms.new_question(s, text="Q?", by=AGENT)),
        "reopen",
        "Reopen QST-0001?",
    ),
    "clear_no_consequence": (
        lambda s, n: (lambda f: lambda by: ms.clear_no_consequence(s, f, by=by))(
            produced_finding(s, n)
        ),
        "no-consequence-clear",
        "Clear the mark of FND-0001?",
    ),
    "retract_finding": (
        lambda s, n: (
            lambda f: lambda by: ms.retract_finding(s, f, reason="R.", by=by)
        )(finding(s, n)),
        "retract",
        "Retract FND-0001?",
    ),
    "add_risk": (
        lambda s, n: lambda by: ms.add_risk(s, statement="R.", fallback="F.", by=by),
        "create",
        "R.",
    ),
    "retire_risk": (
        lambda s, n: (lambda r: lambda by: ms.retire_risk(s, r, by=by))(
            ms.add_risk(s, statement="R.", fallback="F.", by=AGENT)
        ),
        "retire",
        "Retire RSK-0001?",
    ),
    "reopen_risk": (
        lambda s, n: (
            lambda r: (
                ms.retire_risk(s, r, by=said()),
                lambda by: ms.reopen_risk(s, r, by=by),
            )[1]
        )(ms.add_risk(s, statement="R.", fallback="F.", by=AGENT)),
        "reopen",
        "Reopen RSK-0001?",
    ),
    "propose_agreement": (
        lambda s, n: lambda by: ms.propose_agreement(s, text=BODY, by=by),
        "add",
        BODY,
    ),
    "approve_agreement": (
        lambda s, n: (
            lambda wa: lambda by: ms.approve_agreement(s, wa, expected_text=BODY, by=by)
        )(proposed_agreement(s)),
        "approve",
        BODY,
    ),
    "retire_agreement (agreed)": (
        lambda s, n: (lambda wa: lambda by: ms.retire_agreement(s, wa, by=by))(
            agreed_agreement(s)
        ),
        "retire",
        "Retire WA-0001?",
    ),
    "retire_agreement (proposed)": (
        lambda s, n: (lambda wa: lambda by: ms.retire_agreement(s, wa, by=by))(
            proposed_agreement(s)
        ),
        "reject",
        "Reject WA-0001?",
    ),
    "propose_term": (
        lambda s, n: (
            lambda by: ms.propose_term(s, term="Invented term", definition=BODY, by=by)
        ),
        "add",
        f"Invented term: {BODY}",
    ),
    "agree_term": (
        lambda s, n: (
            lambda t: lambda by: ms.agree_term(s, t, expected_version=1, by=by)
        )(proposed_term(s)),
        "agree",
        BODY,
    ),
    "retire_term (agreed)": (
        lambda s, n: (lambda t: lambda by: ms.retire_term(s, t, by=by))(agreed_term(s)),
        "retire",
        "Retire TERM-0001?",
    ),
    "retire_term (proposed)": (
        lambda s, n: (lambda t: lambda by: ms.retire_term(s, t, by=by))(
            proposed_term(s)
        ),
        "reject",
        "Reject TERM-0001?",
    ),
    "close_round": (
        lambda s, n: lambda by: ms.close_round(s, TOPIC, by=by),
        "close",
        "",
    ),
}


def everything(store):
    """Every row of every table, to show a refused act changed nothing."""
    names = [
        r[0]
        for r in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {
        t: sorted(map(tuple, store.conn.execute(f"SELECT * FROM {t}")), key=repr)
        for t in names
    }


@pytest.mark.parametrize("name", sorted(USER_ACTS))
def test_every_user_act_takes_only_a_choice_that_names_it(store, note, name):
    setup, act, text = USER_ACTS[name]
    perform = setup(store, note)
    before = everything(store)
    for picked in ("Other", "Later"):
        error = refused("CHOICE_MISMATCH", perform, dialog(act, picked, text))
        assert ("declares no act" in error.message) == (picked == "Later")
    no_options = ms.chosen(f"Placeholder dialog? {text}", "Go", relayed_by=AGENT)
    refused("CHOICE_MISMATCH", perform, no_options)
    assert everything(store) == before
    perform(dialog(act, "Go", text))
    stored = store.conn.execute(
        "SELECT shown_json, selected_json FROM user_words ORDER BY words_id DESC"
    ).fetchone()
    assert json.loads(stored[0]) == [
        {"label": "Go", "description": "Placeholder.", "act": act},
        {"label": "Other", "act": OTHER_ACT},
        {"label": "Later"},
    ]
    assert json.loads(stored[1]) == [{"label": "Go"}]


@pytest.mark.parametrize(
    "name",
    [
        "approve_ruling",
        "approve_agreement",
        "agree_term",
        "reject_ruling",
        # The user's own agreement or term, added by a choice (review E1).
        "propose_agreement",
        "propose_term",
    ],
)
def test_an_act_on_a_text_needs_the_text_shown(store, note, name):
    setup, act, text = USER_ACTS[name]
    perform = setup(store, note)
    before = everything(store)
    for hidden in ("", "Placeholder text the user", "placeholder text the user saw."):
        refused("CHOICE_TEXT_MISMATCH", perform, dialog(act, "Go", hidden))
    assert everything(store) == before
    # A description the selected option carries alone was not shown.
    refused(
        "CHOICE_MISMATCH",
        ms.chosen,
        "Placeholder dialog?",
        {"label": "Go", "description": text},
        relayed_by=AGENT,
        shown=[{"label": "Go", "act": act}],
    )
    shown_in_option = ms.chosen(
        "Placeholder dialog?",
        "Go",
        relayed_by=AGENT,
        shown=[{"label": "Go", "description": f"Agree: {text}", "act": act}],
    )
    perform(shown_in_option)


def test_approving_with_a_reject_option_leaves_the_ruling_proposed(store):
    rul = propose(store, body=BODY)
    choice = ms.chosen(
        f"Approve this ruling? {BODY}",
        "Reject",
        relayed_by=AGENT,
        shown=[
            {"label": "Approve", "act": "approve"},
            {"label": "Reject", "act": "reject"},
        ],
    )
    refused(
        "CHOICE_MISMATCH",
        ms.approve_ruling,
        store,
        rul,
        text_id=pending(store, rul),
        by=choice,
    )
    assert ms.ruling(store, rul)["state"] == "proposed"
    assert count(store, "user_words") == 0


def test_closing_with_a_keep_open_option_leaves_the_round_open(store):
    choice = ms.chosen(
        "Close this round?",
        "No, keep it open",
        relayed_by=AGENT,
        shown=[
            {"label": "Yes, close it", "act": "close"},
            {"label": "No, keep it open", "act": "keep-open"},
        ],
    )
    refused("CHOICE_MISMATCH", ms.close_round, store, TOPIC, by=choice)
    assert (
        round_row(store)["status"] == "open" and round_row(store)["close_words"] is None
    )


# ---- merges, conversions and supersession (spec 16, items 22-24) ---------------------


def test_a_merge_supersedes_only_rulings_in_force(store):
    proposed = propose(store, title="Proposed")
    rejected = propose(store, title="Rejected")
    reject(store, rejected, by=said())
    retired = in_force(store, title="Retired")
    ms.retire_ruling(store, retired, reason="R.", by=AGENT)
    approve(store, retired, by=said())
    before = everything(store)
    for old, state in (
        (proposed, "proposed"),
        (rejected, "rejected"),
        (retired, "retired"),
    ):
        error = refused("CONFLICT", propose, store, title="Merger", supersedes=[old])
        assert state in error.message
    assert everything(store) == before
    kept = in_force(store, title="Kept")
    merger = propose(store, title="Merger", supersedes=[kept])
    approve(store, merger, by=said())
    assert ms.ruling(store, kept)["state"] == "retired"
    assert ms.ruling(store, proposed)["state"] == "proposed"


def test_a_question_converts_only_into_an_open_decision(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    withdrawn = ms.new_decision(
        store, title="T", question="Q?", options=OPTIONS, by=AGENT
    )
    ms.withdraw_decision(store, withdrawn, by=AGENT, reason="R.")
    before = everything(store)
    for target, status in ((withdrawn, "withdrawn"), (decided(store), "decided")):
        before = everything(store)
        for by in (AGENT, said()):
            error = refused(
                "CONFLICT", ms.convert_question, store, qst, to=target, by=by
            )
            assert status in error.message
        assert everything(store) == before
    assert ms.question_row(store, qst)["status"] == "open"


def test_a_decision_withdrawn_undecided_gives_its_question_back(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ms.convert_question(store, qst, to=dsn, by=AGENT)
    ms.withdraw_decision(store, dsn, by=AGENT, reason="Not a decision after all.")
    row = ms.question_row(store, qst)
    assert (
        row["status"] == "open" and row["closed_by"] == "" and row["closed_at"] is None
    )
    event = last_event(store, qst)
    assert event["action"] == "reopen" and event["actor"] == "system"
    assert ms.links(store, qst)["in"] == []
    # The Question converts again, and is no longer stuck.
    again = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    assert ms.convert_question(store, qst, to=again, by=AGENT)["status"] == "converted"


def test_a_decision_decided_once_gives_its_question_back_when_withdrawn(store):
    # Review E3: convert, default, reopen, withdraw, by agents alone.
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    dsn = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ms.convert_question(store, qst, to=dsn, by=AGENT)
    ms.default_decision(store, dsn, "a", method_ref=REF, reasons="R.", by=AGENT)
    ms.reopen_decision(store, dsn, by=AGENT)
    assert ms.question_row(store, qst)["status"] == "converted"
    ms.withdraw_decision(store, dsn, by=AGENT, reason="Placeholder.")
    row = ms.question_row(store, qst)
    assert row["status"] == "open" and row["closed_at"] is None
    event = last_event(store, qst)
    assert (event["action"], event["actor"]) == ("reopen", "system")
    assert ms.links(store, qst)["in"] == []
    assert [
        x["removed_by"] for x in ms.links(store, qst, include_removed=True)["in"]
    ] == ["system"]
    # The Question is usable again: dropped and reopened, then converted.
    ms.drop_question(store, qst, by=said(), reason="R.")
    ms.reopen_question(store, qst, by=AGENT)
    again = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    assert ms.convert_question(store, qst, to=again, by=AGENT)["status"] == "converted"
    # The user's decision decided once, reopened and withdrawn, likewise.
    ms.answer_decision(store, again, "a", by=said())
    ms.reopen_decision(store, again, by=said())
    ms.withdraw_decision(store, again, by=said())
    assert ms.question_row(store, qst)["status"] == "open"


def test_a_question_another_live_decision_supersedes_stays_converted(store):
    qst = ms.new_question(store, text="Placeholder?", by=AGENT)
    first, second = (
        ms.new_decision(store, title=t, question="Q?", options=OPTIONS, by=AGENT)
        for t in ("First", "Second")
    )
    ms.convert_question(store, qst, to=first, by=AGENT)
    ms.add_link(store, second, "supersedes", qst, by=AGENT)
    ms.default_decision(store, first, "a", method_ref=REF, reasons="R.", by=AGENT)
    ms.reopen_decision(store, first, by=AGENT)
    ms.withdraw_decision(store, first, by=AGENT, reason="Placeholder.")
    assert ms.question_row(store, qst)["status"] == "converted"
    assert [x["src"] for x in ms.links(store, qst)["in"]] == [second]


def test_a_withdrawn_successor_gives_the_superseded_decision_back(store):
    old = decided(store)
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.answer_decision(store, new, "b", by=replacing(old))
    assert ms.decision(store, old)["status"] == "superseded"
    ms.reopen_decision(store, new, by=said("Reopen the new one."))
    # Reopened only: the old one stays superseded, and the link is in effect.
    assert ms.decision(store, old)["status"] == "superseded"
    refused(
        "USER_WORDS_REQUIRED",
        ms.remove_link,
        store,
        new,
        "supersedes",
        old,
        by=AGENT,
        reason="Placeholder.",
    )
    ms.withdraw_decision(store, new, by=AGENT, reason="Placeholder.")
    view = ms.decision(store, old)
    assert view["status"] == "decided" and view["decided_by"] == "user"
    assert view["chosen_label"] == "a"
    answer = view["answers"][-1]
    assert (answer["outcome"], answer["decided_by"]) == ("kept", "system")
    event = last_event(store, old)
    assert event["action"] == "restore" and event["actor"] == "system"


def test_a_superseded_decision_another_successor_holds_stays_superseded(store):
    old = decided(store)
    first, second = (
        ms.new_decision(
            store, title=t, question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
        )
        for t in ("First", "Second")
    )
    ms.answer_decision(store, first, "a", by=replacing(old))
    ms.answer_decision(store, second, "a", by=replacing(old))
    ms.remove_link(
        store, first, "supersedes", old, by=naming(old), reason="Placeholder."
    )
    assert ms.decision(store, old)["status"] == "superseded"
    ms.remove_link(
        store, second, "supersedes", old, by=naming(old), reason="Placeholder."
    )
    assert ms.decision(store, old)["status"] == "decided"


def test_an_agent_default_decision_comes_back_with_its_method_ref(store):
    old = decided(store, by="agent")
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.default_decision(store, new, "a", method_ref=REF, reasons="R.", by=AGENT)
    ms.reopen_decision(store, new, by=AGENT)
    ms.withdraw_decision(store, new, by=AGENT, reason="R.")
    view = ms.decision(store, old)
    assert view["status"] == "decided" and view["decided_by"] == "agent-default"
    assert view["method_ref"] == REF


def test_a_reopened_successor_of_a_users_decision_is_settled_by_the_user_only(
    store, note
):
    # Review E2, spec 16 item 35.
    old = decided(store)
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.answer_decision(store, new, "b", by=replacing(old))
    ms.reopen_decision(store, new, by=said("Reopen the new one."))
    assert ms.decision(store, old)["status"] == "superseded"
    before = everything(store)
    error = refused(
        "USER_WORDS_REQUIRED",
        ms.default_decision,
        store,
        new,
        "a",
        method_ref=REF,
        reasons="R.",
        by=AGENT,
    )
    assert old in error.message
    assert everything(store) == before
    # An agent's flag needs a decided Decision; there is none to keep.
    refused(
        "CONFLICT",
        ms.flag_decision,
        store,
        new,
        reason="R.",
        source=finding(store, note),
        by=AGENT,
    )
    before = everything(store)
    refused("CONFLICT", ms.keep_decision, store, new, by=AGENT)
    refused("CONFLICT", ms.change_decision, store, new, "a", reasons="R.", by=AGENT)
    assert everything(store) == before
    # The user's answer settles it; the old one stays superseded, once.
    ms.answer_decision(store, new, "a", by=said())
    view = ms.decision(store, new)
    assert (view["status"], view["decided_by"]) == ("decided", "user")
    assert ms.decision(store, old)["status"] == "superseded"
    supersedes = [e for e in ms.events(store, old) if e["action"] == "supersede"]
    assert len(supersedes) == 1
    # The user reopens and withdraws it: the old one is decided again.
    ms.reopen_decision(store, new, by=said("Reopen it again."))
    ms.withdraw_decision(store, new, by=said("Withdraw it."))
    view = ms.decision(store, old)
    assert (view["status"], view["decided_by"]) == ("decided", "user")
    assert store.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    # Nor does the user's link from an agent's Decision take it out of force,
    # in force or superseded.
    third = decided(store, by="agent")
    refused(
        "USER_WORDS_REQUIRED", ms.add_link, store, third, "supersedes", old,
        by=naming(old),
    )
    ms.answer_decision(
        store,
        ms.new_decision(
            store, title="T", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
        ),
        "a",
        by=replacing(old),
    )
    assert ms.decision(store, old)["status"] == "superseded"
    refused(
        "USER_WORDS_REQUIRED", ms.add_link, store, third, "supersedes", old,
        by=naming(old),
    )


def test_an_agent_default_successor_left_by_earlier_code_is_not_kept_by_an_agent(
    store,
):
    # A successor decided by an agent while it supersedes the user's Decision,
    # as earlier code allowed, under review: keeping or changing it is the
    # user's act.
    old = decided(store)
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.answer_decision(store, new, "b", by=replacing(old))
    ms.reopen_decision(store, new, by=said("Reopen the new one."))
    option = ms.decision(store, new)["options"][1]["option_id"]
    store.conn.execute(
        "UPDATE method_decisions SET status='review', chosen=?, "
        "decided_by='agent-default', method_ref=? WHERE rec_id=?",
        (option, REF, new),
    )
    before = everything(store)
    refused("USER_WORDS_REQUIRED", ms.keep_decision, store, new, by=AGENT)
    refused(
        "USER_WORDS_REQUIRED",
        ms.change_decision,
        store,
        new,
        "a",
        reasons="R.",
        by=AGENT,
    )
    assert everything(store) == before
    ms.answer_decision(store, new, "b", by=said())
    assert ms.decision(store, new)["decided_by"] == "user"


def test_a_successor_of_an_agent_default_decision_may_be_an_agent_default(store):
    old = decided(store, by="agent")
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.default_decision(store, new, "a", method_ref=REF, reasons="R.", by=AGENT)
    ms.reopen_decision(store, new, by=AGENT)
    ms.default_decision(store, new, "b", method_ref=REF, reasons="R.", by=AGENT)
    assert ms.decision(store, new)["decided_by"] == "agent-default"
    assert ms.decision(store, old)["status"] == "superseded"


def test_a_decision_superseded_under_review_comes_back_under_review(store, note):
    # Review N4, spec 16 item 40.
    old = under_review(store, note)
    mark = ms.decision(store, old)["review_marks"][0]
    new = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.answer_decision(store, new, "b", by=replacing(old))
    view = ms.decision(store, old)
    assert view["status"] == "superseded" and view["review_marks"] == []
    ms.remove_link(store, new, "supersedes", old, by=naming(old), reason="Placeholder.")
    view = ms.decision(store, old)
    assert (view["status"], view["decided_by"], view["chosen_label"]) == (
        "review",
        "user",
        "a",
    )
    [again] = view["review_marks"]
    assert {k: again[k] for k in ("reason", "source", "marked_by", "marked_at")} == {
        k: mark[k] for k in ("reason", "source", "marked_by", "marked_at")
    }
    # A decided one comes back decided.
    other = decided(store)
    third = ms.new_decision(
        store, title="T", question="Q?", options=OPTIONS, by=AGENT, supersedes=[other]
    )
    ms.answer_decision(store, third, "a", by=replacing(other))
    ms.reopen_decision(store, third, by=said())
    ms.withdraw_decision(store, third, by=said())
    view = ms.decision(store, other)
    assert view["status"] == "decided" and view["review_marks"] == []


def merging(store):
    """Two Rulings in force and a pending Ruling that merges them."""
    first, second = (in_force(store, title=t) for t in ("First", "Second"))
    merger = propose(store, title="Merger", body=BODY, supersedes=[first, second])
    return merger, first, second


def approve_dialog(question, *, description="Placeholder."):
    return ms.chosen(
        question,
        "Approve",
        relayed_by=AGENT,
        shown=[
            {"label": "Approve", "description": description, "act": "approve"},
            {"label": "Reject", "act": "reject"},
        ],
    )


def test_approving_a_merge_by_a_choice_names_each_retired_ruling(store):
    # Review N3, spec 16 item 39.
    merger, first, second = merging(store)
    before = everything(store)
    longer = f"{first}0"
    for question in (
        f"Approve {merger}? {BODY}",
        f"Approve {merger}? {BODY} It retires {first}.",
        f"Approve {merger}? {BODY} It retires {longer} and {second}.",
    ):
        error = refused(
            "CHOICE_TEXT_MISMATCH",
            approve,
            store,
            merger,
            by=approve_dialog(question),
        )
        assert "retires" in error.message
    # Naming the merged Rulings and not the merging one (spec 16 item 64).
    error = refused(
        "CHOICE_TEXT_MISMATCH",
        approve,
        store,
        merger,
        by=approve_dialog(f"Approve? {BODY} It retires {first} and {second}."),
    )
    assert "another record" in error.message
    assert everything(store) == before
    # Named in the question and in an option's description.
    approve(
        store,
        merger,
        by=approve_dialog(
            f"Approve {merger}? {BODY} It retires {first}.",
            description=f"Retires {second} as well.",
        ),
    )
    assert [ms.ruling(store, r)["state"] for r in (merger, first, second)] == [
        "in-force",
        "retired",
        "retired",
    ]


def test_approving_a_merge_by_a_quote_or_on_the_page_names_nothing_more(store):
    merger, first, _ = merging(store)
    approve(store, merger, by=said("Yes, approve it."))
    assert ms.ruling(store, first)["state"] == "retired"
    merger, first, _ = merging(store)
    approve(store, merger, by=ms.clicked("approve"))
    assert ms.ruling(store, first)["state"] == "retired"


def test_recording_a_source_check_is_an_agents_act(store, note):
    fnd = finding(store, note)
    ref = ms.sources(store, fnd)[0]["ref_id"]
    before = everything(store)
    for words in three_kinds():
        refused("USAGE_AGENT_ACT", ms.check_source, store, ref, by=words)
    assert everything(store) == before
    assert ms.check_source(store, ref, by=AGENT) == "ok"


def test_words_of_the_wrong_type_are_a_usage_error():
    good = dict(kind="choice", relayed_by=AGENT, question="Q?")
    for fields in (
        dict(good, selected=("a",)),
        dict(good, selected=["a"]),
        dict(good, selected=({"label": "a"},), shown=[{"label": "a"}]),
        dict(good, selected=({"label": 1},)),
        dict(good, selected=({"label": "a", "act": 2},)),
        dict(good, selected=({"label": "a", "recommended": "yes"},)),
        dict(good, selected=({"label": "a"},), question=3),
        dict(kind=1, relayed_by=AGENT, quote="Q."),
        dict(kind="quote", relayed_by=None, quote="Q."),
        dict(kind="quote", relayed_by=AGENT, quote=["Q."]),
        dict(kind="page", relayed_by="web", selected=({"label": "approve"},)),
    ):
        refused("USAGE_BAD_OPTION", ms.Words, **fields)
    refused("USAGE_BAD_OPTION", ms.chosen, "Q?", "a", relayed_by=AGENT, description=4)
    assert ms.Words(**good, selected=({"label": "a"},)).kind == "choice"


def test_an_option_with_another_key_is_refused_not_dropped(store):
    decision = ms.new_decision(
        store, title="T", question="Q?", options=OPTIONS, by=AGENT
    )
    shown = [
        {"label": "a", "description": "Placeholder.", "act": "a"},
        {"label": "b", "act": "b"},
    ]
    for bad in (
        [{**shown[0], "recommended": True}, shown[1]],
        [shown[0], {**shown[1], "note": "Placeholder."}],
    ):
        refused("USAGE_BAD_OPTION", ms.chosen, "Q?", "a", relayed_by=AGENT, shown=bad)
        refused(
            "USAGE_BAD_OPTION",
            ms.relayed_words,
            choice={"question": "Q?", "selected": "a", "shown": bad},
            relayed_by=AGENT,
        )
    refused(
        "USAGE_BAD_OPTION",
        ms.chosen,
        "Q?",
        {"label": "a", "extra": "x"},
        relayed_by=AGENT,
        shown=shown,
    )
    # The documented shape: question, selected, description, shown.
    words = ms.relayed_words(
        choice={
            "question": f"Answer {decision}?",
            "selected": "a",
            "description": "Placeholder.",
            "shown": shown,
        },
        relayed_by=AGENT,
    )
    ms.answer_decision(store, decision, "a", by=words)
    stored = store.conn.execute(
        "SELECT shown_json, selected_json FROM user_words ORDER BY words_id DESC"
    ).fetchone()
    assert json.loads(stored[0]) == {"description": "Placeholder.", "options": shown}
    assert json.loads(stored[1]) == [{"label": "a"}]


# ---- Obsidian notes under two spellings (B10) ----------------------------------------


def test_two_spellings_of_one_obsidian_note_are_one_source(store, tmp_path):
    vault = tmp_path / "vault"
    write(vault / "Folder" / "Note.md", "# Note\n\nInvented content.\n")
    # A second name for the same file, as a case-insensitive mount shows it.
    os.link(vault / "Folder" / "Note.md", vault / "Folder" / "note.md")
    first = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    second = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    cite = dict(by=AGENT, kind="obsidian", vault_root=vault)
    ms.add_source(store, first, target="Folder/Note.md", **cite)
    before = tally(store)
    refused("SOURCE_EXISTS", ms.add_source, store, first, target="Folder/note", **cite)
    assert tally(store) == before
    row = ms.add_source(store, second, target="folder/../Folder/note.md", **cite)
    assert row["target"] == "Folder/Note.md"
    # A different note keeps its own target.
    write(vault / "Folder" / "Other.md", "# Other\n\nInvented content.\n")
    assert ms.add_source(store, second, target="Folder/Other", **cite)["target"] == (
        "Folder/Other.md"
    )


def test_a_hard_link_in_another_vault_root_is_its_own_note(store, tmp_path):
    first_vault, second_vault = tmp_path / "vault1", tmp_path / "vault2"
    write(first_vault / "Folder" / "Note.md", "# Note\n\nInvented content.\n")
    (second_vault / "Elsewhere").mkdir(parents=True)
    os.link(first_vault / "Folder" / "Note.md", second_vault / "Elsewhere" / "Copy.md")
    first = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    second = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    ms.add_source(
        store,
        first,
        by=AGENT,
        kind="obsidian",
        target="Folder/Note.md",
        vault_root=first_vault,
    )
    row = ms.add_source(
        store,
        second,
        by=AGENT,
        kind="obsidian",
        target="Elsewhere/Copy",
        vault_root=second_vault,
    )
    assert row["target"] == "Elsewhere/Copy.md"
    assert row["location"] == str((second_vault / "Elsewhere" / "Copy.md").resolve())


# ---- what a choice stores and what it names (spec 16, items 43, 44, 46) -------------


def test_a_selected_option_carries_only_what_the_dialog_showed(store):
    rec = ms.new_decision(store, title="T", question="Q?", options=OPTIONS, by=AGENT)
    shown = [
        {"label": "a", "description": "Shown for a.", "act": "a"},
        {"label": "b", "act": "b"},
    ]
    for selected in (
        {"label": "a", "description": "Never shown."},
        {"label": "b", "description": "Never shown."},
        {"label": "b", "description": ""},
    ):
        refused("CHOICE_MISMATCH", ms.chosen, "Q?", selected, relayed_by=AGENT,
                shown=shown)  # fmt: skip
        refused(
            "CHOICE_MISMATCH",
            ms.relayed_words,
            choice={"question": "Q?", "selected": [selected], "shown": shown},
            relayed_by=AGENT,
        )
    before = tally(store)
    # A choice that lists no options is never stored.
    refused("CHOICE_MISMATCH", ms.record_words, store, ms.chosen("Q?", "a",
            relayed_by=AGENT))  # fmt: skip
    assert tally(store) == before
    # The shown description, spaces aside, is what was shown; it is stored
    # as the dialog showed it (spec 16 item 58).
    same = ms.chosen(
        f"Q? {rec}",
        {"label": "a", "description": " Shown  for a. ", "act": "a"},
        relayed_by=AGENT,
        shown=shown,
    )
    ms.answer_decision(store, rec, "a", by=same)
    stored = ms.words(store, count(store, "user_words"))
    assert json.loads(stored["selected_json"]) == [
        {"label": "a", "description": "Shown for a.", "act": "a"}
    ]


def test_the_dialogs_description_is_stored_beside_its_question(store):
    rul = propose(store, body=BODY)
    words = ms.relayed_words(
        choice={
            "question": "Approve this ruling?",
            "description": f"The text: {BODY}",
            "selected": "Approve",
            "shown": [
                {"label": "Approve", "act": "approve"},
                {"label": "Reject", "act": "reject"},
            ],
        },
        relayed_by=AGENT,
    )
    assert words.description == f"The text: {BODY}"
    assert words.selected == ({"label": "Approve"},)
    # The text shown in the dialog's description counts as shown.
    approve(store, rul, by=words)
    row = ms.words(store, count(store, "user_words"))
    assert row["question"] == "Approve this ruling?"
    assert ms.shown_of(row)[0] == f"The text: {BODY}"
    assert json.loads(row["selected_json"]) == [{"label": "Approve"}]


@pytest.mark.parametrize(
    "choice",
    [
        {"question": "Q?", "selected": 1, "shown": ["a"]},
        {"question": "Q?", "selected": True, "shown": ["a"]},
        {"question": "Q?", "selected": 1.5, "shown": ["a"]},
        {"question": "Q?", "selected": [1], "shown": ["a"]},
        {"question": "Q?", "selected": {"label": 1}, "shown": ["a"]},
        {"question": "Q?", "selected": "a", "shown": 3},
        {"question": "Q?", "selected": "a", "shown": [{"label": "a", "act": 1}]},
        {"question": 1, "selected": "a", "shown": ["a"]},
        {"question": "Q?", "description": ["x"], "selected": "a", "shown": ["a"]},
    ],
)
def test_a_choice_field_of_the_wrong_type_is_a_usage_error(choice):
    refused("USAGE_BAD_OPTION", ms.relayed_words, choice=choice, relayed_by=AGENT)


def test_a_choice_answers_only_the_decision_it_names(store):
    # Two Decisions sharing a label: one dialog answers the one it names.
    first = ms.new_decision(
        store, title="T", question="First placeholder question?", options=OPTIONS,
        by=AGENT,
    )  # fmt: skip
    second = ms.new_decision(
        store, title="T", question="Second placeholder question?", options=OPTIONS,
        by=AGENT,
    )  # fmt: skip
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    naming_first = ms.chosen(f"Which for {first}?", "a", relayed_by=AGENT, shown=shown)
    before = everything(store)
    for target, words in (
        (second, naming_first),
        (second, ms.chosen("Which one?", "a", relayed_by=AGENT, shown=shown)),
        # An id inside a longer one does not name it.
        (second, ms.chosen(f"Which for {second}0?", "a", relayed_by=AGENT,
                           shown=shown)),
    ):  # fmt: skip
        error = refused("CHOICE_TEXT_MISMATCH", ms.answer_decision, store, target,
                        "a", by=words)  # fmt: skip
        assert target in error.message
    assert everything(store) == before
    assert ms.answer_decision(store, first, "a", by=naming_first)["status"] == "decided"
    # The Decision's question, spaces normalised, names it too.
    by_text = ms.chosen(
        "Answer:  Second placeholder\nquestion?", "b", relayed_by=AGENT, shown=shown
    )
    assert ms.answer_decision(store, second, "b", by=by_text)["chosen_label"] == "b"


def test_a_choice_reopens_only_the_decision_it_names(store):
    first, second = decided(store, by="user"), decided(store, by="user")
    shown = [{"label": "Reopen", "act": "reopen"}, {"label": "Keep"}]
    before = everything(store)
    refused(
        "CHOICE_TEXT_MISMATCH",
        ms.reopen_decision,
        store,
        second,
        by=ms.chosen(f"Reopen {first}?", "Reopen", relayed_by=AGENT, shown=shown),
    )
    assert everything(store) == before
    view = ms.reopen_decision(
        store,
        second,
        by=ms.chosen(f"Reopen {second}?", "Reopen", relayed_by=AGENT, shown=shown),
    )
    assert view["status"] == "open"
    assert ms.decision(store, first)["status"] == "decided"


def test_a_choice_drops_only_the_question_it_names(store):
    first = ms.new_question(store, text="First placeholder question?", by=AGENT)
    second = ms.new_question(store, text="Second placeholder question?", by=AGENT)
    shown = [{"label": "Drop it", "act": "drop"}, {"label": "Keep it"}]
    vague = ms.chosen("Drop it?", "Drop it", relayed_by=AGENT, shown=shown)
    before = everything(store)
    for words in (
        vague,
        ms.chosen(f"Drop {first}?", "Drop it", relayed_by=AGENT, shown=shown),
    ):
        refused("CHOICE_TEXT_MISMATCH", ms.drop_question, store, second, by=words,
                reason="R.")  # fmt: skip
    assert everything(store) == before
    by_text = ms.chosen(
        "Drop it?",
        "Drop it",
        relayed_by=AGENT,
        shown=[
            {"label": "Drop it", "description": "Second placeholder question?",
             "act": "drop"},
            {"label": "Keep it"},
        ],
    )  # fmt: skip
    assert ms.drop_question(store, second, by=by_text, reason="R.")["status"] == (
        "dropped"
    )
    assert ms.question_row(store, first)["status"] == "open"


@pytest.mark.parametrize(
    "name",
    sorted(
        name
        for name, (_, _, text) in USER_ACTS.items()
        if text and name != "close_round"
    ),
)
def test_a_choice_that_does_not_name_its_target_is_refused(store, note, name):
    setup, act, _ = USER_ACTS[name]
    perform = setup(store, note)
    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", perform, dialog(act, "Go", ""))
    assert everything(store) == before


@pytest.mark.parametrize(
    "name",
    ["agent:user", "agent:Web", "agent:SYSTEM", "agent:agent:user", "agent:Agent:web"],
)
def test_the_store_refuses_reserved_agent_names(store, name):
    before = everything(store)
    refused("USAGE_BAD_ACTOR", ms.new_question, store, text="Q?", by=name)
    refused("USAGE_BAD_ACTOR", ms.quoted, "Placeholder.", relayed_by=name)
    refused("USAGE_BAD_ACTOR", ms.chosen, "Q?", "a", relayed_by=name, shown=["a"])
    assert not ms.is_agent(name) and ms.reserved_agent(name)
    for bare in ("user", "system", "User"):
        refused("USAGE_BAD_ACTOR", ms.new_question, store, text="Q?", by=bare)
        refused("USAGE_BAD_ACTOR", ms.quoted, "Placeholder.", relayed_by=bare)
    assert everything(store) == before
    assert ms.is_agent(AGENT) and ms.new_question(store, text="Q?", by=AGENT)


def test_a_page_click_still_acts_as_web(store):
    closed = ms.close_round(store, TOPIC, by=ms.clicked("close"))
    assert closed["closed_by"] == "user-ui"
    event = last_event(store, f"{TOPIC}#1")
    assert event["actor"] == "web"
    assert ms.words(store, event["words_id"])["relayed_by"] == "web"
    typed = ms.quoted("Typed on the page.", relayed_by="web")
    assert typed.actor == "web"


# ---- the store's names the CLI uses --------------------------------------------------


def test_the_cli_uses_no_private_name_of_the_store():
    from expnote.research import methodology_cli

    source = Path(methodology_cli.__file__).read_text(encoding="utf-8")
    assert "ms._" not in source
    for name in ("write", "live_link", "question_row", "risk_row", "finding_row"):
        assert callable(getattr(ms, name))
    assert callable(ms.source_row)


# ---- supersession held by decided successors only; binding a choice (spec 16, 55-59)


def test_an_open_successor_does_not_keep_a_restored_decision_superseded(store):
    # Review F1: an agent's link from a Decision reopened after an agent
    # default, then the user's successor withdrawn or unlinked.
    for undo in ("withdraw", "unlink"):
        old = decided(store)
        held = decided(store, by="agent")
        ms.reopen_decision(store, held, by=AGENT)
        ms.add_link(store, held, "supersedes", old, by=AGENT)
        assert ms.decision(store, old)["status"] == "decided"
        actual = ms.new_decision(
            store, title="New", question="Q?", options=OPTIONS, by=AGENT,
            supersedes=[old],
        )  # fmt: skip
        ms.answer_decision(store, actual, "b", by=replacing(old))
        assert ms.decision(store, old)["status"] == "superseded"
        if undo == "withdraw":
            ms.reopen_decision(store, actual, by=said("Reopen it."))
            ms.withdraw_decision(store, actual, by=said("Withdraw it."))
        else:
            ms.remove_link(
                store, actual, "supersedes", old, by=naming(old), reason="R."
            )
        view = ms.decision(store, old)
        assert (view["status"], view["decided_by"]) == ("decided", "user")
        # The agent's link never took effect: the agent removes it.
        ms.remove_link(store, held, "supersedes", old, by=AGENT, reason="R.")
    # The same with a successor the user answered and reopened, linked by an
    # agent while open; the link takes effect when the user answers it.
    old = decided(store)
    held = decided(store)
    ms.reopen_decision(store, held, by=said("Reopen it."))
    ms.add_link(store, held, "supersedes", old, by=AGENT)
    actual = ms.new_decision(
        store, title="New", question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
    )
    ms.answer_decision(store, actual, "a", by=replacing(old))
    ms.remove_link(store, actual, "supersedes", old, by=naming(old), reason="R.")
    assert ms.decision(store, old)["status"] == "decided"
    refused(
        "USER_WORDS_REQUIRED",
        ms.default_decision,
        store,
        held,
        "a",
        method_ref=REF,
        reasons="R.",
        by=AGENT,
    )
    refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, held, "b", by=said())
    ms.answer_decision(store, held, "b", by=replacing(old))
    assert ms.decision(store, old)["status"] == "superseded"


def test_a_successor_under_review_still_holds_the_decision_it_superseded(store, note):
    old = decided(store)
    first, second = (
        ms.new_decision(
            store, title=t, question="Q?", options=OPTIONS, by=AGENT, supersedes=[old]
        )
        for t in ("First", "Second")
    )
    ms.answer_decision(store, first, "a", by=replacing(old))
    ms.answer_decision(store, second, "a", by=replacing(old))
    ms.flag_decision(store, first, reason="R.", source=finding(store, note), by=AGENT)
    ms.remove_link(store, second, "supersedes", old, by=naming(old), reason="R.")
    assert ms.decision(store, old)["status"] == "superseded"


def in_force_with(store, title, body):
    rul = propose(store, title=title, body=body)
    approve(store, rul, by=said())
    return rul


def retire_dialog(question, label="Go"):
    return ms.chosen(
        question,
        label,
        relayed_by=AGENT,
        shown=[{"label": "Go", "act": "approve"}, {"label": "No", "act": "reject"}],
    )


def test_a_choice_on_a_retire_text_names_the_ruling(store):
    # Review F2, spec 16 item 56: the retire texts of one merge are the same.
    first = in_force_with(store, "First", "First placeholder ruling text.")
    second = in_force_with(store, "Second", "Second placeholder ruling text.")
    merger = propose(store, title="Merger", body=BODY, supersedes=[first, second])
    retire = f"merged into {merger}"
    before = everything(store)
    about_second = retire_dialog(f"Retire {second}? {retire}")
    refused("CHOICE_TEXT_MISMATCH", approve, store, first, by=about_second)
    about_first = ms.chosen(
        f"Retire {first}? {retire}",
        "No",
        relayed_by=AGENT,
        shown=[{"label": "Go", "act": "approve"}, {"label": "No", "act": "reject"}],
    )
    refused("CHOICE_TEXT_MISMATCH", reject, store, second, by=about_first)
    # A longer id, or the id followed by '.' and a digit, does not name it.
    for question in (f"Retire {first}0? {retire}", f"Retire {first}.5? {retire}"):
        refused("CHOICE_TEXT_MISMATCH", approve, store, first,
                by=retire_dialog(question))  # fmt: skip
    assert everything(store) == before
    # Named by its id. Its text in force does not bind it here: the retire
    # text names the merging Ruling, another Ruling (spec 16 item 64).
    approve(store, first, by=retire_dialog(f"Retire {first}? {retire}"))
    assert ms.ruling(store, first)["state"] == "retired"
    by_text = f"Retire the ruling 'Second placeholder ruling text.'? {retire}"
    refused("CHOICE_TEXT_MISMATCH", reject, store, second,
            by=retire_dialog(by_text, "No"))  # fmt: skip
    reject(store, second, by=retire_dialog(f"{by_text} ({second})", "No"))
    assert ms.ruling(store, second)["state"] == "in-force"
    # Plain retire texts with the same reason likewise.
    third = in_force_with(store, "Third", "Third placeholder ruling text.")
    fourth = in_force_with(store, "Fourth", "Fourth placeholder ruling text.")
    for rul in (third, fourth):
        ms.retire_ruling(store, rul, reason="Obsolete.", by=AGENT)
    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", approve, store, fourth,
            by=retire_dialog(f"Retire {third}? Obsolete."))  # fmt: skip
    assert everything(store) == before
    approve(store, fourth, by=retire_dialog(f"Retire {fourth}? Obsolete."))
    # A plain retire text is bound by the Ruling's text in force.
    reject(store, third, by=retire_dialog(
        "Retire the ruling 'Third placeholder ruling text.'? Obsolete.", "No"))
    assert [ms.ruling(store, r)["state"] for r in (third, fourth)] == [
        "in-force",
        "retired",
    ]


def test_a_short_text_does_not_bind_a_choice_and_an_id_is_matched_whole(store):
    # Spec 16 item 57.
    short = ms.new_decision(
        store, title="T", question="Use Adam?", options=OPTIONS, by=AGENT
    )
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    before = everything(store)
    for question in (
        "Use Adam? With warmup",
        f"Answer {short}0?",
        f"Answer {short}a?",
        f"Answer {short}.5?",
    ):
        refused(
            "CHOICE_TEXT_MISMATCH",
            ms.answer_decision,
            store,
            short,
            "a",
            by=ms.chosen(question, "a", relayed_by=AGENT, shown=shown),
        )
    assert everything(store) == before
    ms.answer_decision(
        store, short, "a", by=ms.chosen(f"Answer {short}.", "a", relayed_by=AGENT,
                                        shown=shown),
    )  # fmt: skip
    # A text of twelve characters or more binds by itself.
    long = ms.new_decision(
        store, title="T", question="Use Adam here?", options=OPTIONS, by=AGENT
    )
    ms.answer_decision(
        store, long, "b",
        by=ms.chosen("Answer: Use Adam here?", "b", relayed_by=AGENT, shown=shown),
    )  # fmt: skip
    # A short Ruling text, agreement text or term definition needs the id.
    approve_shown = [{"label": "Go", "act": "approve"}, {"label": "No"}]
    rul = propose(store, body="Use Adam.")
    wa = ms.propose_agreement(store, text="Seed 0.", by=AGENT)["wa_id"]
    term = ms.propose_term(store, term="Rate", definition="A rate.", by=AGENT)["id"]
    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", approve, store, rul,
            by=ms.chosen("Approve? Use Adam.", "Go", relayed_by=AGENT,
                         shown=approve_shown))  # fmt: skip
    refused(
        "CHOICE_TEXT_MISMATCH",
        ms.approve_agreement,
        store,
        wa,
        expected_text="Seed 0.",
        by=ms.chosen("Agree? Seed 0.", "Go", relayed_by=AGENT, shown=approve_shown),
    )
    agree_shown = [{"label": "Go", "act": "agree"}, {"label": "No"}]
    refused(
        "CHOICE_TEXT_MISMATCH",
        ms.agree_term,
        store,
        term,
        expected_version=1,
        by=ms.chosen("Agree? A rate.", "Go", relayed_by=AGENT, shown=agree_shown),
    )
    assert everything(store) == before
    named = ms.chosen(
        f"Approve {rul}? Use Adam.", "Go", relayed_by=AGENT, shown=approve_shown
    )
    approve(store, rul, by=named)
    ms.approve_agreement(
        store, wa, expected_text="Seed 0.",
        by=ms.chosen(f"Agree {wa}? Seed 0.", "Go", relayed_by=AGENT,
                     shown=approve_shown),
    )  # fmt: skip
    ms.agree_term(
        store, term, expected_version=1,
        by=ms.chosen(f"Agree {term}? A rate.", "Go", relayed_by=AGENT,
                     shown=agree_shown),
    )  # fmt: skip


def test_a_selected_description_is_stored_as_the_dialog_showed_it(store):
    # Spec 16 item 58.
    rec = ms.new_decision(
        store, title="T", question="Placeholder question?", options=OPTIONS, by=AGENT
    )
    words = ms.relayed_words(
        choice={
            "question": f"Which for {rec}?",
            "selected": [{"label": "b", "description": "Shown\n  for b."}],
            "shown": [
                {"label": "a", "act": "a"},
                {"label": "b", "description": "Shown for b.", "act": "b"},
            ],
        },
        relayed_by=AGENT,
    )
    assert words.selected == ({"label": "b", "description": "Shown for b."},)
    ms.answer_decision(store, rec, "b", by=words)
    stored = ms.words(store, count(store, "user_words"))
    assert json.loads(stored["selected_json"]) == [
        {"label": "b", "description": "Shown for b."}
    ]


@pytest.mark.parametrize(
    "name",
    [
        "agent:\uff55\uff53\uff45\uff52",  # full-width "user"
        "agent:user\u200b",
        "agent:us\u200ber",
        "agent:\ufeffweb",
        "agent:agent:",
        "agent:model x",
        "agent:mod\u00e8le",
        "agent:model/x",
        "agent:",
    ],
)
def test_agent_names_are_ascii_and_look_alikes_of_reserved_names_are_reserved(
    store, name
):
    # Spec 16 item 59.
    before = everything(store)
    assert not ms.is_agent(name)
    refused("USAGE_BAD_ACTOR", ms.new_question, store, text="Q?", by=name)
    refused("USAGE_BAD_ACTOR", ms.quoted, "Placeholder.", relayed_by=name)
    assert everything(store) == before


def test_reserved_names_are_compared_after_nfkc_without_zero_width_characters():
    for name in (
        "agent:\uff55\uff53\uff45\uff52",
        "agent:user\u200b",
        "\u200bsystem",
        "agent:\uff37\uff45\uff42",
    ):
        assert ms.reserved_agent(name), name
    for name in (
        "agent:claude-opus-5.5",
        "agent:Model.2-X",
        "agent:a_b",
        "agent:userx",
    ):
        assert ms.is_agent(name) and not ms.reserved_agent(name), name


def open_decision(store, question):
    return ms.new_decision(
        store, title="Placeholder", question=question, options=OPTIONS, by=AGENT
    )


@pytest.mark.parametrize("undo", ["withdraw", "unlink"])
def test_an_agent_default_successor_does_not_hold_the_users_decision(store, undo):
    # Spec 16 item 62 (review R1, scenarios S2 and S2b): an agent's link from
    # an agent-default Decision, added while the user's Decision was open.
    # A successor the user decided, or a link in the user's words, still holds.
    users = open_decision(store, "First placeholder question?")
    agents = open_decision(store, "Second placeholder question?")
    ms.add_link(store, agents, "supersedes", users, by=AGENT)
    ms.default_decision(
        store, agents, "a", method_ref=REF, reasons="Placeholder.", by=AGENT
    )
    ms.answer_decision(store, users, "a", by=said())
    actual = ms.new_decision(
        store, title="Placeholder", question="Third placeholder question?",
        options=OPTIONS, by=said(f"Replace {users}."), supersedes=[users],
    )  # fmt: skip
    ms.answer_decision(store, actual, "b", by=said(f"b, replacing {users}."))
    assert ms.decision(store, users)["status"] == "superseded"
    if undo == "withdraw":
        ms.reopen_decision(store, actual, by=said("Reopen it."))
        ms.withdraw_decision(store, actual, by=said("Withdraw it."))
    else:
        ms.remove_link(
            store, actual, "supersedes", users, by=naming(users), reason="R."
        )
    view = ms.decision(store, users)
    assert (view["status"], view["decided_by"]) == ("decided", "user")
    assert last_event(store, users)["action"] == "restore"
    # The agent's link never took effect: the agent removes it.
    ms.remove_link(store, agents, "supersedes", users, by=AGENT, reason="R.")
    assert ms.decision(store, users)["status"] == "decided"
    holds_the_users_decision(store)


def holds_the_users_decision(store):
    """A successor the user decided, or a link in the user's words, holds the
    user's Decision; an agent-default Decision holds an agent-default one."""
    users = open_decision(store, "First placeholder question?")
    linked = open_decision(store, "Second placeholder question?")
    ms.add_link(store, linked, "supersedes", users, by=said(f"Replace {users}."))
    ms.default_decision(
        store, linked, "a", method_ref=REF, reasons="Placeholder.", by=AGENT
    )
    ms.answer_decision(store, users, "a", by=said())
    answered = open_decision(store, "Third placeholder question?")
    ms.add_link(store, answered, "supersedes", users, by=AGENT)
    ms.answer_decision(store, answered, "a", by=said(f"a, replacing {users}."))
    second = open_decision(store, "Fourth placeholder question?")
    ms.add_link(store, second, "supersedes", users, by=AGENT)
    ms.answer_decision(store, second, "a", by=said(f"a, replacing {users}."))
    ms.remove_link(store, answered, "supersedes", users, by=naming(users), reason="R.")
    assert ms.decision(store, users)["status"] == "superseded"
    ms.reopen_decision(store, second, by=said("Reopen it."))
    ms.withdraw_decision(store, second, by=said("Withdraw it."))
    assert ms.decision(store, users)["status"] == "superseded"
    refused("USER_WORDS_REQUIRED", ms.remove_link, store, linked, "supersedes",
            users, by=AGENT, reason="R.")  # fmt: skip
    ms.remove_link(store, linked, "supersedes", users, by=naming(users), reason="R.")
    assert ms.decision(store, users)["status"] == "decided"
    # An agent-default Decision superseded by two agent-default successors.
    agents_old = decided(store, by="agent")
    successors = [open_decision(store, f"Placeholder question {n}?") for n in (5, 6)]
    for successor in successors:
        ms.add_link(store, successor, "supersedes", agents_old, by=AGENT)
        ms.default_decision(
            store, successor, "a", method_ref=REF, reasons="Placeholder.", by=AGENT
        )
    ms.reopen_decision(store, successors[0], by=AGENT)
    ms.withdraw_decision(store, successors[0], by=AGENT, reason="Placeholder.")
    assert ms.decision(store, agents_old)["status"] == "superseded"


def test_an_id_is_named_next_to_non_ascii_text(store):
    # Spec 16 item 63: only ASCII neighbours keep an id from being whole.
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    for template in (
        "回答{}吗？",
        "回答{}？",
        "{}éa?",
        "{}１?",
        "{}.５?",
    ):
        rec = open_decision(store, "Q?")
        ms.answer_decision(
            store, rec, "a",
            by=ms.chosen(template.format(rec), "a", relayed_by=AGENT, shown=shown),
        )  # fmt: skip
        assert ms.decision(store, rec)["status"] == "decided", template
    rec = open_decision(store, "Q?")
    before = everything(store)
    for template in ("回答{}0吗？", "回答{}x吗？", "回答{}_吗？", "回答{}-吗？",
                     "回答x{}吗？", "回答-{}吗？", "回答{}.5吗？"):  # fmt: skip
        refused(
            "CHOICE_TEXT_MISMATCH",
            ms.answer_decision,
            store,
            rec,
            "a",
            by=ms.chosen(template.format(rec), "a", relayed_by=AGENT, shown=shown),
        )
    assert everything(store) == before


def test_a_dialog_naming_another_record_of_the_kind_does_not_bind_by_text(store):
    # Spec 16 item 64 (review R3).
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    question = "Which placeholder optimizer?"
    first, second = open_decision(store, question), open_decision(store, question)
    go = [{"label": "Go", "act": "approve"}, {"label": "No", "act": "reject"}]
    text = "Identical invented ruling text."
    rul_one, rul_two = propose(store, body=text), propose(store, body=text)
    wa_one, wa_two = (
        ms.propose_agreement(store, text="Identical invented agreement.", by=AGENT)[
            "wa_id"
        ]
        for _ in range(2)
    )
    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", ms.answer_decision, store, second, "a",
            by=ms.chosen(f"{first}: {question}", "a", relayed_by=AGENT,
                         shown=shown))  # fmt: skip
    refused("CHOICE_TEXT_MISMATCH", approve, store, rul_two,
            by=ms.chosen(f"Approve {rul_one}? {text}", "Go", relayed_by=AGENT,
                         shown=go))  # fmt: skip
    refused(
        "CHOICE_TEXT_MISMATCH", ms.approve_agreement, store, wa_two,
        expected_text="Identical invented agreement.",
        by=ms.chosen(f"Agree {wa_one}? Identical invented agreement.", "Go",
                     relayed_by=AGENT, shown=go),
    )  # fmt: skip
    assert everything(store) == before
    # An id of another kind does not count; the record's own id binds.
    ms.answer_decision(
        store, second, "a",
        by=ms.chosen(f"After {rul_one}: {question}", "a", relayed_by=AGENT,
                     shown=shown),
    )  # fmt: skip
    approve(store, rul_two,
            by=ms.chosen(f"Approve {rul_two} (not {rul_one})? {text}", "Go",
                         relayed_by=AGENT, shown=go))  # fmt: skip
    assert [ms.decision(store, r)["status"] for r in (first, second)] == [
        "open",
        "decided",
    ]
    assert [ms.ruling(store, r)["state"] for r in (rul_one, rul_two)] == [
        "proposed",
        "in-force",
    ]


def test_answering_a_decision_that_supersedes_the_users_needs_its_id(store):
    # Spec 16 item 65 (review N1): the agent's link takes the user's Decision
    # out of force when the user answers; the user's words name it.
    old = decided(store)
    new = open_decision(store, "Second placeholder question?")
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    before = everything(store)
    for words in (
        ms.chosen(f"Answer {new}: Second placeholder question?", "a",
                  relayed_by=AGENT, shown=shown),
        said(f"a for {new}."),
        said(f"a, replacing {old}0."),
    ):  # fmt: skip
        error = refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, new, "a",
                        by=words)  # fmt: skip
        assert error.exit_code == 7
        assert error.details == {"supersedes": [old]}
        assert "remove" in error.remediation and old in error.remediation
    assert everything(store) == before
    ms.answer_decision(
        store, new, "a",
        by=ms.chosen(f"Answer {new}? It replaces {old}.", "a", relayed_by=AGENT,
                     shown=shown),
    )  # fmt: skip
    assert ms.decision(store, old)["status"] == "superseded"
    # The other way out: the agent removes its link, the same answer goes in.
    old = decided(store)
    new = open_decision(store, "Third placeholder question?")
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, new, "b",
            by=said("b."))  # fmt: skip
    ms.remove_link(store, new, "supersedes", old, by=AGENT, reason="R.")
    ms.answer_decision(store, new, "b", by=said("b."))
    assert ms.decision(store, old)["status"] == "decided"
    # A link in the user's words, or to an agent-default Decision, needs
    # nothing more.
    for target, by in ((decided(store), naming), (decided(store, by="agent"), None)):
        new = open_decision(store, "Fourth placeholder question?")
        ms.add_link(store, new, "supersedes", target, by=by(target) if by else AGENT)
        ms.answer_decision(store, new, "a", by=said("a."))
        assert ms.decision(store, target)["status"] == "superseded"


@pytest.mark.parametrize("path", ["flag-keep", "agent-reopen", "user-reopen"])
def test_every_user_act_that_supersedes_the_users_decision_names_it(store, path):
    # Spec 16 item 73 (review A1: RE2d, RE2, RE2c): the agent's link was there
    # when the successor was decided while its target was still open, so it
    # took nothing out of force; the user's later keep, change or answer does.
    first = open_decision(store, "First placeholder question?")
    second = open_decision(store, "Second placeholder question?")
    ms.add_link(store, second, "supersedes", first, by=AGENT)
    if path == "user-reopen":
        ms.answer_decision(store, second, "a", by=said())
    else:
        ms.default_decision(
            store, second, "a", method_ref=REF, reasons="Placeholder.", by=AGENT
        )
    assert ms.will_supersede(store, second) == []
    ms.answer_decision(store, first, "a", by=said())
    assert ms.decision(store, first)["status"] == "decided"
    if path == "flag-keep":
        ms.flag_decision(store, second, reason="Placeholder review.", by=AGENT)
    elif path == "agent-reopen":
        ms.reopen_decision(store, second, by=AGENT)
    else:
        ms.reopen_decision(store, second, by=said(f"Reopen {second}."))
    assert ms.will_supersede(store, second) == [first]
    before = everything(store)
    for option, words in (("a", said("Keep it.")), ("b", said("Take b."))):
        error = refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, second,
                        option, by=words)  # fmt: skip
        assert error.details == {"supersedes": [first]}
    assert everything(store) == before
    ms.answer_decision(store, second, "a", by=replacing(first))
    assert ms.decision(store, first)["status"] == "superseded"
    assert ms.will_supersede(store, second) == []


def test_an_agent_link_is_in_effect_only_while_its_source_supersedes_the_target(
    store,
):
    # Spec 16 item 73: `first` is superseded by `third`; `second`'s link,
    # there since before `first` was decided, never took it out of force.
    # Deciding `second` again keeps `first` out of force once `third` is
    # gone, so the user's words name it.
    first = open_decision(store, "First placeholder question?")
    second = open_decision(store, "Second placeholder question?")
    third = open_decision(store, "Third placeholder question?")
    for src in (second, third):
        ms.add_link(store, src, "supersedes", first, by=AGENT)
    ms.answer_decision(store, second, "a", by=said())
    ms.answer_decision(store, first, "a", by=said())
    ms.answer_decision(store, third, "a", by=replacing(first))
    assert ms.decision(store, first)["status"] == "superseded"
    assert ms.will_supersede(store, second) == [first]
    assert ms.will_supersede(store, third) == []
    ms.reopen_decision(store, second, by=said(f"Reopen {second}."))
    before = everything(store)
    error = refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, second,
                    "b", by=said("Take b."))  # fmt: skip
    assert error.details == {"supersedes": [first]}
    # `second` was answered while `first` was open, without naming it: its
    # link does not hold `first` (item 80), so the message also offers the
    # agent's way out, removing the link that has not taken effect.
    assert "remove" in error.remediation
    assert everything(store) == before
    ms.answer_decision(store, second, "b", by=replacing(first))
    ms.reopen_decision(store, third, by=said(f"Reopen {third}."))
    ms.withdraw_decision(store, third, by=said(f"Withdraw {third}."))
    assert ms.decision(store, first)["status"] == "superseded"


def test_supersede_not_shown_says_to_show_both_ids(store):
    # Spec 16 item 74 (review W1): a dialog that shows the superseded id
    # binds the answered Decision only by its own id (item 72).
    old = decided(store)
    new = open_decision(store, "Second placeholder question?")
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]

    def dialog(question):
        return ms.chosen(question, "a", relayed_by=AGENT, shown=shown)

    error = refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, new, "a",
                    by=dialog("Second placeholder question?"))  # fmt: skip
    assert f"shows both {new} itself and {old}" in error.remediation
    refused("CHOICE_TEXT_MISMATCH", ms.answer_decision, store, new, "a",
            by=dialog(f"Second placeholder question? (replaces {old})"))  # fmt: skip
    ms.answer_decision(store, new, "a",
                       by=dialog(f"{new}: Second placeholder question? "
                                 f"(replaces {old})"))  # fmt: skip
    assert ms.decision(store, old)["status"] == "superseded"


# ---- C7a: spec 16 items 76, 77, 79, 80 -----------------------------------------------


def test_a_page_click_does_not_settle_a_retire_text_of_a_pending_merge(store):
    # Spec 16 item 76: the merge settles its retire texts; a quote or a
    # terminal choice still settles one alone.
    old = [propose(store, title=f"Old {n}") for n in (1, 2)]
    for rul in old:
        approve(store, rul, by=said())
    new = propose(store, title="Merged", supersedes=old)
    assert [ms.merged_into(store, r) for r in (*old, new)] == [new, new, None]
    before = everything(store)
    buttons = [{"label": "approve", "act": "approve"},
               {"label": "reject", "act": "reject"}]  # fmt: skip
    for act in (approve, reject):
        click = ms.page_words((act.__name__,), shown=buttons)
        error = refused("MERGE_PENDING", act, store, old[0], click)
        assert error.details == {"mergedInto": new} and new in error.remediation
    assert everything(store) == before
    reject(store, old[1], by=said(f"Keep {old[1]}."))
    assert ms.merges(store, new) == [old[0]]
    approve(store, new, by=ms.page_words(("approve",), shown=buttons))
    assert ms.ruling(store, old[0])["state"] == "retired"
    assert ms.merged_into(store, old[0]) is None


def test_a_page_click_selects_only_what_the_page_showed(store):
    # Spec 16 item 79: every button pressed is among the buttons stored.
    refused("USAGE_BAD_OPTION", ms.page_words, ("keep", "a"),
            shown=[{"label": "a", "act": "a"}])  # fmt: skip
    words = ms.page_words(
        ("keep", "a"), shown=[{"label": "a", "act": "a"}, {"label": "keep"}]
    )
    assert words.selected == ("keep", "a")


def test_a_term_is_agreed_in_the_users_wording_only_on_a_page_edit_agree(store):
    # Spec 16 item 77.
    term = ms.propose_term(store, term="placeholder", definition="Invented.", by=AGENT)
    typed = "  The user's own placeholder wording.\n"
    buttons = [{"label": b, "act": b} for b in ("agree", "edit-agree", "reject")]
    before = everything(store)
    for by in (
        said(typed),
        ms.page_words(("agree",), shown=buttons, quote=typed),
        ms.page_words(("edit-agree",), shown=buttons, quote="Other words."),
    ):
        refused("USAGE_BAD_OPTION", ms.agree_term, store, term["id"],
                expected_version=term["version"], by=by, definition=typed)  # fmt: skip
    assert everything(store) == before
    click = ms.page_words(("edit-agree",), shown=buttons, quote=typed)
    agreed = ms.agree_term(store, term["id"], expected_version=term["version"],
                           by=click, definition=typed)  # fmt: skip
    assert agreed["definition"] == typed.strip() and agreed["status"] == "agreed"
    assert ms.words(store, agreed["words_id"])["quote"] == typed


def test_a_successor_holds_the_users_decision_only_where_the_user_named_it(
    store, note
):
    # Spec 16 item 80: `second` was answered by the user while `first` was
    # open, without naming it; `third` named `first`. When `third` goes,
    # `first` comes back: `second` does not hold it.
    first = open_decision(store, "First placeholder question?")
    second = open_decision(store, "Second placeholder question?")
    ms.add_link(store, second, "supersedes", first, by=AGENT)
    ms.answer_decision(store, second, "a", by=said())
    ms.answer_decision(store, first, "a", by=said())
    third = open_decision(store, "Third placeholder question?")
    ms.add_link(store, third, "supersedes", first, by=AGENT)
    ms.answer_decision(store, third, "a", by=replacing(first))
    assert ms.decision(store, first)["status"] == "superseded"
    ms.reopen_decision(store, third, by=said(f"Reopen {third}."))
    ms.withdraw_decision(store, third, by=said(f"Withdraw {third}."))
    view = ms.decision(store, first)
    assert (view["status"], view["decided_by"]) == ("decided", "user")
    assert ms.decision(store, second)["status"] == "decided"
    assert last_event(store, first)["action"] == "restore"
    # (b): the user's words that decided `new` named `old`; deciding `new`
    # again, which need not name `old` (it is in effect), does not let it
    # go, and neither does a keep.
    old = decided(store)
    new = open_decision(store, "Second placeholder question?")
    ms.add_link(store, new, "supersedes", old, by=AGENT)
    ms.answer_decision(store, new, "a", by=replacing(old))
    ms.reopen_decision(store, new, by=said(f"Reopen {new}."))
    ms.answer_decision(store, new, "b", by=said(f"Take b for {new}."))
    ms.flag_decision(store, new, reason="Placeholder.", by=AGENT,
                     source=finding(store, note))  # fmt: skip
    ms.answer_decision(store, new, "b", by=said(f"Keep b for {new}."))
    assert ms.decision(store, old)["status"] == "superseded"
    refused("USER_WORDS_REQUIRED", ms.remove_link, store, new, "supersedes", old,
            by=AGENT, reason="Placeholder.")  # fmt: skip
    other = open_decision(store, "Third placeholder question?")
    ms.add_link(store, other, "supersedes", old, by=AGENT)
    ms.answer_decision(store, other, "a", by=replacing(old))
    ms.reopen_decision(store, other, by=said(f"Reopen {other}."))
    ms.withdraw_decision(store, other, by=said(f"Withdraw {other}."))
    assert ms.decision(store, old)["status"] == "superseded"
    ms.remove_link(store, new, "supersedes", old, by=naming(old), reason="Placeholder.")
    assert ms.decision(store, old)["status"] == "decided"


def test_words_said_before_the_user_decided_the_target_do_not_hold_it(store):
    # Spec 16 item 82 (review F1): `second` was answered by the user with
    # `first`'s id while `first` was still open; the user decided `first`
    # afterwards. When `third`, which named `first`, goes, `first` comes
    # back, and the agent may remove `second`'s link.
    first = open_decision(store, "First placeholder question?")
    second = open_decision(store, "Second placeholder question?")
    ms.add_link(store, second, "supersedes", first, by=AGENT)
    ms.answer_decision(store, second, "a", by=said(f"Take a; {first} can wait."))
    ms.answer_decision(store, first, "a", by=said())
    third = open_decision(store, "Third placeholder question?")
    ms.add_link(store, third, "supersedes", first, by=AGENT)
    ms.answer_decision(store, third, "a", by=replacing(first))
    ms.reopen_decision(store, third, by=said(f"Reopen {third}."))
    ms.withdraw_decision(store, third, by=said(f"Withdraw {third}."))
    view = ms.decision(store, first)
    assert (view["status"], view["decided_by"]) == ("decided", "user")
    assert last_event(store, first)["action"] == "restore"
    ms.remove_link(store, second, "supersedes", first, by=AGENT, reason="Placeholder.")
    assert ms.live_link(store, second, "supersedes", first) is None
    assert ms.decision(store, first)["status"] == "decided"


def test_words_said_after_the_user_decided_the_target_hold_it(store):
    # Spec 16 items 81 (i) and 82: `second`'s first answer named `first`
    # before the user decided it and does not count; the user reopens
    # `second` and answers it again naming `first` after deciding it: those
    # words hold `first`. Every act here shares one second of wall time in
    # the test, so the order is the store's answer sequence.
    first = open_decision(store, "First placeholder question?")
    second = open_decision(store, "Second placeholder question?")
    ms.add_link(store, second, "supersedes", first, by=AGENT)
    ms.answer_decision(store, second, "a", by=said(f"Take a; {first} can wait."))
    ms.answer_decision(store, first, "a", by=said())
    ms.reopen_decision(store, second, by=said(f"Reopen {second}."))
    refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, second, "b",
            by=said(f"Take b for {second}."))  # fmt: skip
    ms.answer_decision(store, second, "b", by=replacing(second, first))
    assert ms.decision(store, first)["status"] == "superseded"
    third = open_decision(store, "Third placeholder question?")
    ms.add_link(store, third, "supersedes", first, by=AGENT)
    ms.answer_decision(store, third, "a", by=replacing(first))
    ms.reopen_decision(store, third, by=said(f"Reopen {third}."))
    ms.withdraw_decision(store, third, by=said(f"Withdraw {third}."))
    assert ms.decision(store, first)["status"] == "superseded"
    refused("USER_WORDS_REQUIRED", ms.remove_link, store, second, "supersedes",
            first, by=AGENT, reason="Placeholder.")  # fmt: skip


# ---- final fix round: words, names, links, terms, sources ----------------------------


def test_a_selection_is_stored_in_the_shown_options_spelling(store):
    shown = [
        {"label": "Go", "description": "Placeholder option go.", "act": "approve"},
        {"label": "Stop", "act": "reject"},
    ]
    for picked in (
        {"label": "  go  ", "act": "APPROVE"},
        {"label": "GO) placeholder  option go.", "act": " approve "},
        {"label": "placeholder option GO.", "description": "Placeholder  option go."},
    ):
        words = ms.chosen("Pick one?", picked, relayed_by=AGENT, shown=shown)
        (item,) = words.selected
        assert item["label"] == "Go", picked
        assert item.get("act", "approve") == "approve"
        assert set(item) == set(picked)
    rul = propose(store, body="Invented ruling text for the stored spelling.")
    text_id = pending(store, rul)
    words = ms.chosen(
        f"Approve {rul}: Invented ruling text for the stored spelling.?",
        {"label": " GO ", "act": "Approve"},
        relayed_by=AGENT,
        shown=shown,
    )
    ms.approve_ruling(store, rul, text_id=text_id, by=words)
    stored = store.conn.execute(
        "SELECT selected_json FROM user_words ORDER BY words_id DESC LIMIT 1"
    ).fetchone()[0]
    assert json.loads(stored) == [{"act": "approve", "label": "Go"}]


@pytest.mark.parametrize(
    "name",
    [
        "agent:user.",
        "agent:user_",
        "agent:user-",
        "agent:.web",
        "agent:_system_",
        "agent:-",
        "agent:...",
        "agent:_",
        "agent:agent:user.",
    ],
)
def test_punctuated_look_alikes_and_names_without_a_letter_are_refused(store, name):
    before = everything(store)
    assert not ms.is_agent(name)
    refused("USAGE_BAD_ACTOR", ms.new_question, store, text="Q?", by=name)
    refused("USAGE_BAD_ACTOR", ms.quoted, "Placeholder.", relayed_by=name)
    assert everything(store) == before


def test_names_with_a_letter_or_digit_and_no_reserved_core_are_agents():
    for name in ("agent:users", "agent:user.x", "agent:x-web", "agent:_1", "agent:a."):
        assert ms.is_agent(name) and not ms.reserved_agent(name), name


def test_a_decision_created_on_words_naming_its_predecessor_needs_no_second_naming(
    store,
):
    # Spec 16 items 65, 80 (a): the user's words that created the Decision
    # name the one it replaces, so its link rests on them.
    old = decided(store)
    new = ms.new_decision(
        store,
        title="New",
        question="Which placeholder now?",
        options=OPTIONS,
        by=said(f"Open a new question replacing {old}."),
        supersedes=[old],
    )
    link = ms.live_link(store, new, "supersedes", old)
    add = [e for e in ms.events(store, new) if e["action"] == "link-add"]
    assert [e["words_id"] for e in add] == [ms.events(store, new)[0]["words_id"]]
    assert ms.will_supersede(store, new) == []
    ms.answer_decision(store, new, "b", by=said("Take b."))
    assert ms.decision(store, old)["status"] == "superseded"
    assert ms.live_link(store, new, "supersedes", old)["link_id"] == link["link_id"]


def test_a_decision_created_on_words_not_naming_its_predecessor_links_it_as_the_agent(
    store,
):
    old = decided(store)
    new = ms.new_decision(
        store,
        title="New",
        question="Which placeholder now?",
        options=OPTIONS,
        by=said("Open a new question."),
        supersedes=[old],
    )
    add = [e for e in ms.events(store, new) if e["action"] == "link-add"]
    assert [e["words_id"] for e in add] == [None]
    assert ms.will_supersede(store, new) == [old]
    before = everything(store)
    refused("SUPERSEDE_NOT_SHOWN", ms.answer_decision, store, new, "b", by=said("b."))
    assert everything(store) == before
    ms.answer_decision(store, new, "b", by=replacing(old))
    assert ms.decision(store, old)["status"] == "superseded"


def test_a_wrong_type_for_an_id_or_a_text_is_a_usage_error(store):
    dsn = decided(store)
    before = everything(store)
    for value in ([dsn], 7, {"id": dsn}, None):
        refused("USAGE_BAD_OPTION", ms.decision, store, value)
        refused("USAGE_BAD_OPTION", ms.reopen_decision, store, value, by=said())
    refused("USAGE_BAD_OPTION", ms.new_question, store, text=["Q?"], by=AGENT)
    refused(
        "USAGE_BAD_OPTION",
        ms.flag_decision,
        store,
        dsn,
        reason=["R."],
        by=AGENT,
    )
    refused("USAGE_EMPTY_TEXT", ms.new_question, store, text="  ", by=AGENT)
    assert everything(store) == before


def test_link_words_must_name_the_link(store, note):
    fnd = finding(store, note)
    dsn = decided(store)
    before = everything(store)
    for by in (said("Fine."), said(f"Fine, {dsn}0."), ms.page_words(
        ["link"], shown=[{"label": "link"}], description="Placeholder card."
    )):  # fmt: skip
        refused("CHOICE_TEXT_MISMATCH", ms.add_link, store, fnd, "supports", dsn,
                by=by)  # fmt: skip
    assert everything(store) == before
    ms.add_link(store, fnd, "supports", dsn, by=said(f"{fnd} backs this."))
    refused("CHOICE_TEXT_MISMATCH", ms.remove_link, store, fnd, "supports", dsn,
            by=said("Fine."), reason="R.")  # fmt: skip
    ms.remove_link(store, fnd, "supports", dsn, by=said(f"Not {dsn}."), reason="R.")
    # A supersedes link names the Decision it takes out of force.
    old, new = decided(store), decided(store)
    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", ms.add_link, store, new, "supersedes", old,
            by=said(f"{new} is the one."))  # fmt: skip
    assert everything(store) == before
    ms.add_link(store, new, "supersedes", old, by=said(f"{new} replaces {old}."))
    assert ms.decision(store, old)["status"] == "superseded"
    refused("CHOICE_TEXT_MISMATCH", ms.remove_link, store, new, "supersedes", old,
            by=said(f"Undo {new}."), reason="R.")  # fmt: skip
    ms.remove_link(store, new, "supersedes", old, by=naming(old), reason="R.")
    assert ms.decision(store, old)["status"] == "decided"


@pytest.mark.parametrize("act", ["reject", "retire"])
def test_rejecting_or_retiring_a_term_points_it_at_those_words(store, act):
    term = proposed_term(store) if act == "reject" else agreed_term(store)
    agreed = ms.terms(store, include_retired=True)[0]["words_id"]
    ms.retire_term(store, term, by=said(f"Drop {term}."), reason="")
    row = ms.terms(store, include_retired=True)[0]
    words = ms.words(store, row["words_id"])
    assert words["quote"] == f"Drop {term}."
    history = {e["action"]: e["words_id"] for e in ms.events(store, term)}
    assert history[act] == row["words_id"]
    if act == "retire":
        assert history["agree"] == agreed and agreed != row["words_id"]
    # An agent withdrawing its own proposal leaves the term's words alone.
    own = proposed_term_of(store, "Another placeholder")
    ms.retire_term(store, own, by=AGENT)
    assert ms._term(store, own)["words_id"] is None


def proposed_term_of(store, term):
    return ms.propose_term(store, term=term, definition=BODY, by=AGENT)["id"]


def test_a_term_is_named_by_its_id_or_whole_definition_not_its_name(store):
    # Decided: no change (final fix list D11); a short definition needs the id.
    term = ms.propose_term(
        store, term="Unique placeholder name", definition="Short.", by=AGENT
    )["id"]
    version = ms._term(store, term)["version"]

    def agree(question):
        return ms.chosen(
            question,
            "Agree",
            relayed_by=AGENT,
            shown=[{"label": "Agree", "act": "agree"}, {"label": "No", "act": "no"}],
        )

    before = everything(store)
    refused("CHOICE_TEXT_MISMATCH", ms.agree_term, store, term,
            expected_version=version,
            by=agree("Agree to Unique placeholder name: Short.?"))  # fmt: skip
    assert everything(store) == before
    ms.agree_term(store, term, expected_version=version,
                  by=agree(f"Agree to {term}: Short.?"))  # fmt: skip
    assert ms._term(store, term)["status"] == "agreed"


def test_rejecting_a_draft_ruling_removes_its_supersedes_links_to_archive_records(
    store,
):
    # Decided: no change (final fix list D35, spec 16 item 10): a rejected
    # Ruling replaces nothing, so its links to archive records go too.
    store.conn.execute(
        "INSERT INTO records(rec_id, kind, archive_of, title, created_at, "
        "created_by) VALUES('ANN-0901', 'archive', 'annotations', 'Invented', "
        "'2026-01-01T00:00:00+00:00', 'system')"
    )
    rul = propose(store, title="Draft", supersedes=["ANN-0901"])
    assert [link["src"] for link in ms.links(store, "ANN-0901")["in"]] == [rul]
    reject(store, rul, by=said(f"No to {rul}."))
    assert ms.links(store, "ANN-0901")["in"] == []
    (gone,) = ms.links(store, "ANN-0901", include_removed=True)["in"]
    assert gone["src"] == rul and gone["removed_by"] == "system"
    removed = [e for e in ms.events(store, rul) if e["action"] == "link-remove"]
    assert [e["actor"] for e in removed] == ["system"]


def test_a_source_file_is_read_without_following_a_symlink_at_its_end(
    store, tmp_path, note, monkeypatch
):
    real = tmp_path / "real.md"
    real.write_text("# Real\n\nInvented.\n", encoding="utf-8")
    link = tmp_path / "link.md"
    link.symlink_to(real)
    refused("SOURCE_NOT_A_FILE", ms._read, link)
    assert ms._read(real) == real.read_bytes()
    # A symlink swapped in after the check is not followed: the open refuses.
    regular = os.lstat(real)
    monkeypatch.setattr(ms.os, "lstat", lambda path: regular)
    refused("SOURCE_NOT_A_FILE", ms._read, link)
    monkeypatch.undo()
    # `source add` resolves the path it is given, so a symlinked path and an
    # ordinary file are both cited by the file they lead to.
    dsn = decided(store)
    row = ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(link))
    assert row["target"] == str(real.resolve())
    ms.add_source(store, dsn, by=AGENT, kind="markdown", target=str(note))

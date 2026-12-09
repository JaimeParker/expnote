"""The user's acts relayed by an agent (5.4), the methodology keys of a respond
file (5.5), and the follow-ups that close the edges of the command surface.

A user act takes the user's words as a quote or a choice; a choice settles at
once and nothing is queued. All content is invented placeholder text.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sqlite3

import pytest
import yaml
from readkit import invoke
from test_discussion_v3 import imported
from test_methodology_cli import (
    AGENT,
    REF,
    m,
    new_decision,
    new_finding,
    note_file,
    rows,
    w,
)

from expnote.research.annotation_store import store_path

QUEUES = (
    "user_confirmations",
    "review_flags",
    "review_delegation",
    "review_marks",
    "annotations",
)
OLD_WRITTEN = {
    "relayed",
    "replies",
    "questions",
    "settled",
    "decisions",
    "rulings",
    "glossary",
    "mapOps",
    "roadmap",
    "roundClosed",
    "brief",
    "confirmedForUser",
}


@pytest.fixture
def project(tmp_path):
    imported(tmp_path)
    return tmp_path


def queues():
    return {t: rows(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in QUEUES}


def counts():
    tables = (
        "records", "links", "user_words", "record_events", "working_agreements",
        "glossary_terms", "ruling_texts", "decision_answers", "source_refs",
        "discussion_rounds", "annotations", "user_decisions",
    )  # fmt: skip
    return {t: rows(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in tables}


def dialog(question, selected, *shown):
    """A terminal dialog: shown options are (label, act, description)."""
    return json.dumps(
        {
            "question": question,
            "selected": selected,
            "shown": [
                {"label": label, "act": act, **({"description": d} if d else {})}
                for label, act, d in shown
            ],
        }
    )


def respond(tmp_path, payload, *extra, code=0, apply=True):
    path = tmp_path / "respond.yaml"
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    result = invoke(
        "discuss", "respond", str(path), "--topic", "toy", *extra,
        *(["--apply"] if apply else []), "--json",
    )  # fmt: skip
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def proposed_ruling(tmp_path, text="Placeholder ruling text."):
    body = tmp_path / "ruling.txt"
    body.write_text(text + "\n", encoding="utf-8")
    rul = w(
        "ruling", "propose", "--set", "subject", "--title", "Placeholder ruling",
        "--text-file", str(body), "--topic", "toy",
    )["data"]["ruling"]  # fmt: skip
    return rul["id"], rul["pending"]["textId"]


def words_of(words_id):
    return rows("SELECT * FROM user_words WHERE words_id=?", words_id)[0]


@contextlib.contextmanager
def deadline(seconds=20):
    """Fail instead of hanging (a FIFO read would block)."""

    def expired(*_):
        raise TimeoutError("the command blocked")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


# ---- a choice settles at once --------------------------------------------------------


def test_a_choice_settles_directly_and_nothing_enters_a_queue(project):
    dsn = new_decision()
    before = queues()
    choice = dialog(
        f"Which placeholder option for {dsn}?", "a",
        ("a", "a", "Placeholder option a"), ("b", "b", "Placeholder option b"),
    )  # fmt: skip
    preview = m("decision", "answer", dsn, "--option", "a", "--choice", choice,
                "--agent", AGENT, code=4)  # fmt: skip
    assert preview["data"]["applied"] is False
    assert rows("SELECT status FROM method_decisions WHERE rec_id=?", dsn)[0][
        "status"
    ] == "open"
    data = w("decision", "answer", dsn, "--option", "a", "--choice", choice)["data"]
    assert data["decision"]["status"] == "decided"
    (said,) = data["words"]
    stored = words_of(said["wordsId"])
    assert stored["kind"] == "choice" and stored["relayed_by"] == f"agent:{AGENT}"
    # The choice is stored as shown.
    assert json.loads(stored["shown_json"]) == json.loads(choice)["shown"]
    assert queues() == before


def test_a_choice_that_selects_another_option_or_hides_the_text_is_refused(
    project, tmp_path
):
    dsn = new_decision()
    before = counts()
    wrong = dialog("Which?", "b", ("a", "a", ""), ("b", "b", ""))
    refused = w("decision", "answer", dsn, "--option", "a", "--choice", wrong, code=7)
    assert refused["error"]["code"] == "CHOICE_MISMATCH"
    rul, text_id = proposed_ruling(tmp_path)
    before = counts()
    hidden = dialog("Approve the ruling?", "Yes", ("Yes", "approve", "As proposed"))
    refused = w("ruling", "approve", rul, "--text-id", str(text_id), "--choice", hidden,
                code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert counts() == before


def test_quote_and_choice_exclude_each_other_and_one_is_required(project, tmp_path):
    dsn = new_decision()
    choice = dialog(f"Which for {dsn}?", "a", ("a", "a", ""), ("b", "b", ""))
    before = counts()
    both = w("decision", "answer", dsn, "--option", "a", "--quote", "a",
             "--choice", choice, code=2)  # fmt: skip
    assert both["error"]["code"] == "USAGE_BAD_OPTION"
    neither = w("decision", "answer", dsn, "--option", "a", code=7)
    assert neither["error"]["code"] == "USER_WORDS_REQUIRED"
    path = tmp_path / "choice.json"
    path.write_text(choice, encoding="utf-8")
    both = w("decision", "answer", dsn, "--option", "a", "--choice", choice,
             "--choice-file", str(path), code=2)  # fmt: skip
    assert both["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before
    data = w("decision", "answer", dsn, "--option", "a", "--choice-file", str(path))
    assert data["data"]["decision"]["status"] == "decided"


def test_a_quote_is_stored_verbatim(project):
    dsn = new_decision()
    quote = "  Take a , and keep  the spacing.  "
    data = w("decision", "answer", dsn, "--option", "a", "--quote", quote)["data"]
    assert words_of(data["words"][0]["wordsId"])["quote"] == quote


def test_an_agent_default_needs_a_method_ref(project):
    dsn = new_decision()
    missing = invoke(
        "methodology", "decision", "default", dsn, "--option", "a", "--reasons",
        "R.", "--agent", AGENT, "--apply", "--json",
    )  # fmt: skip
    assert missing.exit_code == 2
    blank = w("decision", "default", dsn, "--option", "a", "--method-ref", "  ",
              "--reasons", "R.", code=2)  # fmt: skip
    assert blank["error"]["code"].startswith("USAGE")
    assert rows("SELECT status FROM method_decisions WHERE rec_id=?", dsn)[0][
        "status"
    ] == "open"
    w("decision", "default", dsn, "--option", "a", "--method-ref", REF,
      "--reasons", "R.")  # fmt: skip


def test_a_ruling_comes_into_force_only_on_the_users_words(project, tmp_path):
    rul, text_id = proposed_ruling(tmp_path)
    refused = w("ruling", "approve", rul, "--text-id", str(text_id), code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    other = w("ruling", "approve", rul, "--text-id", str(text_id + 1),
              "--quote", "Approve it.", code=5)  # fmt: skip
    assert other["error"]["code"] == "CONFLICT"
    assert m("show", rul)["data"]["record"]["state"] != "in-force"
    shown = dialog(
        "Approve this text? Placeholder ruling text.", "Yes",
        ("Yes", "approve", ""), ("No", "reject", ""),
    )  # fmt: skip
    w("ruling", "approve", rul, "--text-id", str(text_id), "--choice", shown)
    assert m("show", rul)["data"]["record"]["state"] == "in-force"


def test_the_users_own_agreement_and_term_are_agreed_at_once(project, tmp_path):
    before = queues()
    added = w("agreement", "add", "--text", "Placeholder agreement.",
              "--quote", "Placeholder agreement.")["data"]["agreement"]  # fmt: skip
    assert added["status"] == "agreed"
    term = respond(tmp_path, {"glossary": [{
        "term": "Invented term", "definition": "An invented definition.",
        "quote": "Invented term means an invented definition.",
    }]}, "--agent", AGENT)["data"]["written"]["glossary"][0]  # fmt: skip
    assert term["status"] == "agreed"
    assert queues() == before


def test_an_agents_proposal_is_in_force_only_after_the_user_agrees(project, tmp_path):
    before = queues()
    wa = w("agreement", "propose", "--text", "Placeholder rule.")["data"]["agreement"]
    wa_id = wa.get("id") or wa.get("waId") or wa.get("wa_id")
    assert wa["status"] == "proposed"
    respond(tmp_path, {"glossary": [
        {"term": "Agent term", "definition": "Agent definition.", "level": "project"},
    ]})  # fmt: skip
    (term,) = rows("SELECT id, status, version FROM glossary_terms")
    assert term["status"] == "proposed"
    assert queues() == before
    listed = {a["id"]: a for a in m("agreements")["data"]["agreements"]}
    assert listed[wa_id]["inForce"] is False
    stale = w("agreement", "approve", wa_id, "--expected-text", "Another text.",
              "--quote", "Yes.", code=5)  # fmt: skip
    assert stale["error"]["code"] == "CONFLICT"
    choice = dialog("Agree to: Placeholder rule.", "Agree", ("Agree", "approve", ""))
    agreed = w("agreement", "approve", wa_id, "--expected-text", "Placeholder rule.",
               "--choice", choice)["data"]["agreement"]  # fmt: skip
    assert agreed["status"] == "agreed"
    w("glossary", "agree", term["id"], "--expected-version", str(term["version"]),
      "--quote", "Yes, that term.")  # fmt: skip
    assert rows("SELECT status FROM glossary_terms")[0]["status"] == "agreed"
    assert queues() == before


def test_a_users_agreement_or_term_by_choice_needs_its_text_shown(project, tmp_path):
    """Review E1: a choice adds only a text the dialog showed."""
    before = counts()
    vague = dialog("Add the agreement we discussed?", "Add", ("Add", "add", ""))
    refused = w("agreement", "add", "--text", "Placeholder agreement.",
                "--choice", vague, code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    term = {"term": "Invented term", "definition": "An invented definition."}
    refused = respond(tmp_path, {"glossary": [{**term, "choice": json.loads(
        dialog("Add the term?", "Add", ("Add", "add", "Invented term"))
    )}]}, "--agent", AGENT, code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    wa = w("agreement", "propose", "--text", "Placeholder rule.")["data"]["agreement"]
    wa_id = wa.get("id") or wa.get("waId") or wa.get("wa_id")
    after_propose = counts()
    refused = respond(tmp_path, {"answers": [{
        "agreement": wa_id, "approve": True, "expected_text": "Placeholder rule.",
        "choice": json.loads(dialog("Agree?", "Agree", ("Agree", "approve", ""))),
    }]}, "--agent", AGENT, code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert counts() == after_propose
    before["working_agreements"] += 1
    before["records"] = after_propose["records"]
    before["record_events"] = after_propose["record_events"]
    assert counts() == before
    shown = dialog("Add: Placeholder agreement.", "Add", ("Add", "add", ""))
    added = w("agreement", "add", "--text", "Placeholder agreement.",
              "--choice", shown)["data"]["agreement"]  # fmt: skip
    assert added["status"] == "agreed"
    shown_term = dialog("Add the term?", "Add",
                        ("Add", "add", "Invented term: An invented definition."))
    written = respond(tmp_path, {"glossary": [{**term, "choice": json.loads(
        shown_term)}]}, "--agent", AGENT)["data"]["written"]  # fmt: skip
    assert written["glossary"][0]["status"] == "agreed"


# ---- closing a round ----------------------------------------------------------------


def test_round_close_needs_the_users_words_and_stores_them(project, tmp_path):
    m("round", "open", "--topic", "toy", "--apply", name="discuss")
    refused = w("round", "close", "--topic", "toy", code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    data = w("round", "close", "--topic", "toy", "--quote", "Close this round.")[
        "data"
    ]
    closed = rows(
        "SELECT close_words, closed_by FROM discussion_rounds "
        "WHERE topic_id='toy' AND status='closed'"
    )[-1]
    assert closed["close_words"] == data["words"][0]["wordsId"]
    assert words_of(closed["close_words"])["quote"] == "Close this round."
    listed = m("round", "list", "--topic", "toy", name="discuss")["data"]["items"]
    assert listed[-1]["closeBasisQuote"] == "Close this round."
    # In a respond file.
    respond(tmp_path, {"round": {"note": "Second round."}}, "--agent", AGENT)
    refused = respond(tmp_path, {"round": {"close": True}}, code=5)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    choice = {"question": "Close the round?", "selected": "Close",
              "shown": [{"label": "Close", "act": "close"}, {"label": "Not yet"}]}
    written = respond(tmp_path, {"round": {"close": True, "choice": choice}},
                      "--agent", AGENT)["data"]  # fmt: skip
    assert written["written"]["roundClosed"] is True
    last = rows(
        "SELECT close_words FROM discussion_rounds WHERE topic_id='toy' "
        "ORDER BY round_no DESC LIMIT 1"
    )[0]
    assert json.loads(words_of(last["close_words"])["shown_json"]) == choice["shown"]


def test_after_adoption_round_close_with_basis_is_refused(project, tmp_path):
    conn = sqlite3.connect(store_path("mockid"))
    with conn:
        conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
            "VALUES('[]', '/placeholder', '{}', '2026-01-01T00:00:00')"
        )
    conn.close()
    payload = {
        "relayed": [{"quote": "Close it."}],
        "round": {"close": True, "basis": "relayed[0]"},
    }
    refused = respond(tmp_path, payload, code=2, apply=False)
    assert refused["error"]["code"] == "USAGE_RETIRED_KEY"
    refused = respond(tmp_path, {"round": {"close": True}}, code=7, apply=False)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"


# ---- respond: records, links, answers ------------------------------------------------


def test_respond_records_links_and_answers_with_local_keys(project, tmp_path):
    md = note_file(tmp_path)
    payload = {
        "records": [
            {"key": "d1", "decision": {
                "title": "Placeholder decision", "question": "Which?",
                "options": [{"label": "a", "text": "A"}, {"label": "b", "text": "B"}],
                "recommend": "a",
            }},
            {"key": "f1", "finding": {
                "statement": "Placeholder finding.", "grade": "toy",
                "sources": [{"kind": "markdown", "target": str(md)}],
                "supports": "@d1",
            }},
            {"key": "q1", "question": {"text": "Placeholder question?"}},
        ],
        "links": [["@f1", "supports", "@q1"]],
        "answers": [{"decision": "@d1", "option": "a", "quote": "Take a."}],
    }  # fmt: skip
    refused = respond(tmp_path, payload, code=2)
    assert refused["error"]["code"] == "USAGE_BAD_ACTOR"
    data = respond(tmp_path, payload, "--agent", AGENT)["data"]["written"]
    ids = {r["key"]: r["id"] for r in data["records"]}
    assert ids["d1"].startswith("DSN-") and ids["f1"].startswith("FND-")
    assert data["links"] == [[ids["f1"], "supports", ids["q1"]]]
    (answer,) = data["answers"]
    assert answer["target"] == ids["d1"] and answer["outcome"] == "decided"
    assert words_of(answer["wordsId"])["quote"] == "Take a."
    assert rows("SELECT decided_by FROM method_decisions WHERE rec_id=?", ids["d1"])[
        0
    ]["decided_by"] == "user"


def test_a_respond_file_that_fails_anywhere_writes_nothing(project, tmp_path):
    before = counts()
    payload = {
        "relayed": [{"quote": "Placeholder relayed words."}],
        "records": [
            {"key": "d1", "decision": {
                "title": "T", "question": "Q?",
                "options": [{"label": "a", "text": "A"}, {"label": "b", "text": "B"}],
            }},
        ],
        "answers": [{"decision": "@d1", "option": "c", "quote": "Take c."}],
    }  # fmt: skip
    refused = respond(tmp_path, payload, "--agent", AGENT, code=3)
    assert refused["ok"] is False
    unknown = {"records": [{"question": {"text": "Q?"}}], "links": [["@nope",
               "supports", "toy"]]}  # fmt: skip
    refused = respond(tmp_path, unknown, "--agent", AGENT, code=2)
    assert refused["error"]["code"] == "USAGE_BAD_REF"
    assert counts() == before


def test_an_old_respond_file_works_as_before(project, tmp_path):
    payload = {
        "relayed": [{"quote": "Placeholder relayed words."}],
        "decisions": [{"question": "Keep the placeholder?", "options": [
            {"label": "Keep", "description": "as is"},
            {"label": "Drop", "description": "remove"},
        ]}],
        "round": {"close": True, "basis": "relayed[0]"},
    }  # fmt: skip
    preview = respond(tmp_path, payload, code=4, apply=False)
    assert set(preview["data"]["written"]) == OLD_WRITTEN
    data = respond(tmp_path, payload)["data"]
    assert set(data["written"]) == OLD_WRITTEN
    assert data["written"]["roundClosed"] is True
    closed = rows(
        "SELECT close_basis, close_words, closed_by FROM discussion_rounds "
        "WHERE topic_id='toy' AND status='closed'"
    )[-1]
    assert closed["close_basis"] == data["written"]["relayed"][0]
    assert closed["close_words"] is None and closed["closed_by"] == "relayed"


# ---- follow-ups (spec 16, item 33) ---------------------------------------------------


def test_review_group_options_before_a_subcommand_are_refused(project):
    result = invoke("discuss", "review", "--json", "list")
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "USAGE_BAD_OPTION"
    result = invoke("methodology", "review", "--project", "mockid", "list", "--json")
    assert result.exit_code == 2 and "USAGE_BAD_OPTION" in result.output
    assert m("review")["ok"] is True


@pytest.mark.parametrize("kind", ["fifo", "directory", "latin-1"])
def test_file_options_refuse_what_is_not_a_utf8_regular_file(project, tmp_path, kind):
    target = tmp_path / f"input-{kind}"
    if kind == "fifo":
        os.mkfifo(target)
    elif kind == "directory":
        target.mkdir()
    else:
        target.write_bytes("café placeholder".encode("latin-1"))
    expected = "USAGE_NOT_UTF8" if kind == "latin-1" else "USAGE_NOT_A_FILE"
    before = counts()
    with deadline():
        refused = w(
            "ruling", "propose", "--set", "s", "--title", "T", "--text-file",
            str(target), "--topic", "toy", code=2,
        )  # fmt: skip
        assert refused["error"]["code"] == expected
        dsn = new_decision()
        refused = w("decision", "answer", dsn, "--option", "a", "--choice-file",
                    str(target), code=2)  # fmt: skip
        assert refused["error"]["code"] == expected
        result = invoke("discuss", "respond", str(target), "--topic", "toy", "--json")
        assert result.exit_code == 2, result.output
    assert counts()["ruling_texts"] == before["ruling_texts"]


def test_old_commands_refuse_methodology_ids_and_name_the_new_command(
    project, tmp_path
):
    rul, _ = proposed_ruling(tmp_path)
    dsn = new_decision()
    cases = (
        (("ruling", "reword", rul, "--why", "W", "--decided", "D"), "ruling amend"),
        (("review", "flag", dsn, "--adds", "A."), "decision flag"),
        (("review", "confirm", rul), "ruling approve"),
        (("review", "confirm", dsn), "decision answer"),
    )
    for args, new in cases:
        refused = m(*args, "--apply", code=2, name="discuss")
        assert refused["error"]["code"] == "USAGE_BAD_ID", args
        assert new in refused["error"]["remediation"], args


def test_show_a_document_as_text_or_as_its_record(project):
    doc = rows("SELECT doc_id FROM discussion_docs ORDER BY doc_id")[0]["doc_id"]
    text = m("show", doc, name="discuss")["data"]
    record = m("show", doc, "--record", name="discuss")["data"]
    assert text != record and record["record"]["id"] == doc
    refused = m("show", doc, "--record", "--version", "1", code=2, name="discuss")
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"


def test_decision_change_needs_reasons(project):
    dsn = new_decision()
    result = invoke("methodology", "decision", "change", dsn, "--option", "b",
                    "--agent", AGENT, "--json")  # fmt: skip
    assert result.exit_code == 2 and "--reasons" in result.output


def test_flagging_the_users_decision_needs_a_finding(project, tmp_path):
    dsn = new_decision()
    w("decision", "answer", dsn, "--option", "a", "--quote", "Take a.")
    refused = w("decision", "flag", dsn, "--reason", "R.", code=2)
    assert refused["error"]["code"] == "REVIEW_NEEDS_FINDING"
    fnd = new_finding({"kind": "markdown", "target": str(note_file(tmp_path))})
    w("decision", "flag", dsn, "--reason", "R.", "--source", fnd)
    assert rows("SELECT status FROM method_decisions WHERE rec_id=?", dsn)[0][
        "status"
    ] == "review"


def test_a_retracted_finding_is_not_linked(project, tmp_path):
    fnd = new_finding({"kind": "markdown", "target": str(note_file(tmp_path))})
    dsn = new_decision()
    w("finding", "retract", fnd, "--reason", "Placeholder.")
    refused = w("link", "add", fnd, "supports", dsn, code=5)
    assert refused["error"]["code"] == "FINDING_RETRACTED"


def test_check_apply_records_an_unreadable_or_odd_target(project, tmp_path):
    folder = note_file(tmp_path, "folder.md")
    locked = note_file(tmp_path, "locked.md")
    ids = [
        new_finding({"kind": "markdown", "target": str(p)}, statement=f"{n}.")
        for n, p in (("Folder", folder), ("Locked", locked))
    ]
    folder.unlink()
    folder.mkdir()
    locked.chmod(0)
    try:
        m("check", "--apply", "--agent", AGENT)
        states = {
            r["rec_id"]: r["check_state"]
            for r in rows("SELECT rec_id, check_state FROM source_refs")
        }
        assert states[ids[0]] == "missing"
        if os.geteuid() != 0:
            assert states[ids[1]] == "unchecked"
    finally:
        locked.chmod(0o644)


@pytest.mark.parametrize(
    "agent", ["user", "agent:user", "web", "agent:web", "system", "Agent:System"]
)
def test_reserved_agent_names_are_refused(project, agent, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    refused = m("question", "new", "--text", "Q?", "--agent", agent, "--apply", code=2)
    assert refused["error"]["code"] == "USAGE_BAD_ACTOR"
    monkeypatch.setenv("EXPNOTE_ACTOR", agent if ":" in agent else f"agent:{agent}")
    refused = m("question", "new", "--text", "Q?", "--apply", code=2)
    assert refused["error"]["code"] == "USAGE_BAD_ACTOR"


# ---- what a choice stores, what it names, and the file options (spec 16, 43-48) ----


@pytest.mark.parametrize(
    "bad",
    [
        {"question": "Which?", "selected": 1, "shown": [{"label": "a", "act": "a"}]},
        {"question": "Which?", "selected": "a", "shown": 2},
        {"question": "Which?", "selected": [True], "shown": ["a"]},
    ],
)
def test_a_choice_of_the_wrong_type_is_an_envelope_never_a_traceback(
    project, tmp_path, bad
):
    dsn = new_decision()
    before = counts()
    refused = w("decision", "answer", dsn, "--option", "a", "--choice",
                json.dumps(bad), code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"
    path = tmp_path / "choice.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    refused = w("decision", "answer", dsn, "--option", "a", "--choice-file",
                str(path), code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"
    refused = respond(tmp_path, {"answers": [
        {"decision": dsn, "option": "a", "choice": bad},
    ]}, "--agent", AGENT, code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"
    assert counts() == before
    good = dialog(f"Which for {dsn}?", "a", ("a", "a", ""), ("b", "b", ""))
    w("decision", "answer", dsn, "--option", "a", "--choice", good)


def test_a_selected_description_that_was_not_shown_is_refused(project):
    dsn = new_decision()
    shown = [{"label": "a", "description": "Shown a.", "act": "a"},
             {"label": "b", "act": "b"}]  # fmt: skip
    before = counts()
    unshown = {"question": f"Which for {dsn}?", "shown": shown,
               "selected": [{"label": "a", "description": "Not shown."}]}  # fmt: skip
    refused = w("decision", "answer", dsn, "--option", "a", "--choice",
                json.dumps(unshown), code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_MISMATCH"
    assert counts() == before
    # The dialog's own description is stored with it, the selection as given.
    described = {"question": f"Which for {dsn}?", "description": "Placeholder.",
                 "shown": shown, "selected": "a"}  # fmt: skip
    data = w("decision", "answer", dsn, "--option", "a", "--choice",
             json.dumps(described))["data"]  # fmt: skip
    (said,) = data["words"]
    assert said["description"] == "Placeholder." and said["shown"] == shown
    assert said["selected"] == [{"label": "a"}]


def test_a_cli_choice_must_name_the_decision_it_answers(project):
    first, second = new_decision(), new_decision(title="Second placeholder")
    names_first = dialog(f"Which for {first}?", "a", ("a", "a", ""), ("b", "b", ""))
    before = counts()
    refused = w("decision", "answer", second, "--option", "a", "--choice",
                names_first, code=7)  # fmt: skip
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert counts() == before
    data = w("decision", "answer", first, "--option", "a", "--choice", names_first)
    assert data["data"]["decision"]["status"] == "decided"


def write_raw(tmp_path, text, name="respond.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def respond_raw(path, *extra, code=0):
    result = invoke("discuss", "respond", str(path), "--topic", "toy", *extra,
                    "--json")  # fmt: skip
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def test_one_dialog_reused_by_an_alias_answers_only_the_decision_it_names(
    project, tmp_path
):
    """Review N3: two Decisions sharing a label, one dialog through an alias."""
    first, second = new_decision(), new_decision(title="Second placeholder")
    both = write_raw(tmp_path, f"""\
answers:
  - decision: {first}
    option: a
    choice: &said
      question: "Which for {first}?"
      selected: a
      shown:
        - {{label: a, act: a}}
        - {{label: b, act: b}}
  - decision: {second}
    option: a
    choice: *said
""")  # fmt: skip
    before = counts()
    refused = respond_raw(both, "--agent", AGENT, "--apply", code=7)
    assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert second in refused["error"]["message"]
    assert counts() == before
    one = write_raw(tmp_path, f"""\
answers:
  - decision: {first}
    option: a
    choice: &said
      question: "Which for {first}?"
      selected: a
      shown: [{{label: a, act: a}}, {{label: b, act: b}}]
""", name="one.yaml")  # fmt: skip
    written = respond_raw(one, "--agent", AGENT, "--apply")["data"]["written"]
    assert written["answers"][0]["target"] == first
    statuses = {r["rec_id"]: r["status"] for r in rows(
        "SELECT rec_id, status FROM method_decisions")}  # fmt: skip
    assert statuses == {first: "decided", second: "open"}


def test_user_words_required_exit_codes_for_a_round_close(project, tmp_path):
    """5.4 commands exit 7; respond round.close 5 before adoption, 7 after."""
    m("round", "open", "--topic", "toy", "--apply", name="discuss")
    for name in ("methodology", "discuss"):
        refused = w("round", "close", "--topic", "toy", code=7, name=name)
        assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
        refused = w("decision", "answer", new_decision(), "--option", "a", code=7,
                    name=name)  # fmt: skip
        assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    before = respond(tmp_path, {"round": {"close": True}}, code=5)
    assert before["error"]["code"] == "USER_WORDS_REQUIRED"
    conn = sqlite3.connect(store_path("mockid"))
    with conn:
        conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
            "VALUES('[]', '/placeholder', '{}', '2026-01-01T00:00:00')"
        )
    conn.close()
    after = respond(tmp_path, {"round": {"close": True}}, code=7)
    assert after["error"]["code"] == "USER_WORDS_REQUIRED"


@pytest.mark.parametrize(
    "text, key, line",
    [
        ("answers: []\nround: {note: A}\nanswers: []\n", "answers", 3),
        ("round:\n  note: First.\n  note: Second.\n", "note", 3),
        ("decisions:\n  - question: Keep?\n    question: Drop?\n", "question", 3),
    ],
)
def test_a_respond_file_with_a_key_given_twice_is_refused(
    project, tmp_path, text, key, line
):
    before = counts()
    refused = respond_raw(write_raw(tmp_path, text), "--agent", AGENT, "--apply",
                          code=2)  # fmt: skip
    error = refused["error"]
    assert error["code"] == "USAGE_DUPLICATE_KEY"
    assert error["details"] == {"key": key, "line": line}
    assert repr(key) in error["message"] and f"line {line}" in error["message"]
    assert counts() == before
    # Each key once (an alias and a merge are not duplicates): applied.
    once = write_raw(tmp_path, "base: &b {note: Placeholder.}\n", name="base.yaml")
    assert respond_raw(once, code=2)["error"]["code"] == "USAGE_BAD_OPTION"
    ok = write_raw(tmp_path, "round:\n  <<: {note: Merged.}\n  note: Mine.\n",
                   name="ok.yaml")  # fmt: skip
    assert respond_raw(ok, "--apply")["ok"] is True


def test_the_audit_line_names_the_group_invoked(project):
    from test_methodology_cli import audit_lines

    m("round", "open", "--topic", "toy", "--apply", name="discuss")
    start = len(audit_lines())
    w("round", "close", "--topic", "toy", "--quote", "Close it.", name="discuss")
    m("round", "open", "--topic", "toy", "--apply", name="methodology")
    w("round", "close", "--topic", "toy", "--quote", "Close it.")
    commands = [json.loads(line)["payload"].get("command")
                for line in audit_lines()[start:]]  # fmt: skip
    assert "discuss round close" in commands
    assert "methodology round close" in commands
    assert "methodology round open" not in commands
    assert "methodology" in commands  # an old command invoked as methodology


@pytest.mark.parametrize("kind", ["fifo", "directory", "latin-1", "utf-16"])
def test_every_yaml_or_text_file_option_refuses_odd_input(project, tmp_path, kind):
    target = tmp_path / f"input-{kind}"
    if kind == "fifo":
        os.mkfifo(target)
    elif kind == "directory":
        target.mkdir()
    elif kind == "latin-1":
        target.write_bytes("note: café placeholder\n".encode("latin-1"))
    else:
        target.write_bytes("note: placeholder\n".encode("utf-16"))
    expected = "USAGE_NOT_A_FILE" if kind in ("fifo", "directory") else "USAGE_NOT_UTF8"
    source = imported(tmp_path / "second", topic="second")
    commands = [
        ("respond", str(target), "--topic", "toy"),
        ("ruling", "reword", "--file", str(target)),
        ("review", "confirm", "--file", str(target), "--authorized-by", "Yes."),
        ("roadmap", "apply", str(target)),
        ("main", "apply", str(target)),
        ("decision", "add", str(target)),
        ("import", str(source), "--topic", "third", "--map", str(target)),
        ("diagram", "set", "placeholder", "--title", "T", "--file", str(target),
         "--topic", "toy"),
    ]  # fmt: skip
    before = counts()
    with deadline():
        for args in commands:
            for name in ("discuss", "methodology"):
                result = invoke(name, *args, "--json")
                assert result.exit_code == 2, (args, result.output)
                assert json.loads(result.stdout)["error"]["code"] == expected, args
    assert counts() == before


def test_methodology_glossary_agrees_project_level_terms_only(project, tmp_path):
    respond(tmp_path, {"glossary": [
        {"term": "Topic term", "definition": "A topic-level placeholder."},
    ]})  # fmt: skip
    (term,) = rows("SELECT id, version, topic_id FROM glossary_terms")
    assert term["topic_id"] == "toy"
    before = counts()
    refused = w("glossary", "agree", term["id"], "--expected-version",
                str(term["version"]), "--quote", "Yes.", code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"
    assert "project-level" in refused["error"]["message"]
    assert counts() == before


# ---- stored descriptions, agent names, odd input, audit names (spec 16, 58-60) -------


def test_a_cli_choice_stores_the_description_as_shown(project):
    dsn = new_decision()
    shown = [{"label": "a", "description": "Shown a.", "act": "a"},
             {"label": "b", "act": "b"}]  # fmt: skip
    spaced = {"question": f"Which for {dsn}?", "shown": shown,
              "selected": [{"label": "a", "description": "  Shown\n a. "}]}  # fmt: skip
    data = w("decision", "answer", dsn, "--option", "a", "--choice",
             json.dumps(spaced))["data"]  # fmt: skip
    (said,) = data["words"]
    assert said["selected"] == [{"label": "a", "description": "Shown a."}]


@pytest.mark.parametrize(
    "agent", ["\uff55\uff53\uff45\uff52", "user\u200b", "agent:web\u2060", "model x",
              "mod\u00e8le"],
)  # fmt: skip
def test_an_agent_name_is_ascii_and_no_look_alike_of_a_reserved_name(
    project, agent, monkeypatch
):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    before = counts()
    refused = m("question", "new", "--text", "Placeholder question?", "--agent",
                agent, "--apply", code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_ACTOR"
    assert counts() == before


LONE = "Placeholder \ud800 text."


def test_a_lone_surrogate_in_the_input_is_a_typed_error(project, tmp_path):
    dsn = new_decision()
    before = counts()
    shown = [{"label": "a", "act": "a"}, {"label": "b", "act": "b"}]
    choice = {"question": f"Which for {dsn}? {LONE}", "selected": "a", "shown": shown}
    path = tmp_path / "choice.json"
    path.write_text(json.dumps(choice), encoding="utf-8")  # ASCII: a \ud800 escape
    for words in (
        ("--choice", json.dumps(choice)),
        ("--choice-file", str(path)),
        ("--quote", LONE),
    ):
        refused = w("decision", "answer", dsn, "--option", "a", *words, code=2)
        assert refused["error"]["code"] == "USAGE_NOT_UTF8", words
        assert "surrogate" in refused["error"]["message"]
    refused = w("question", "new", "--text", LONE, code=2)
    assert refused["error"]["code"] == "USAGE_NOT_UTF8"
    escaped = write_raw(tmp_path, f"""\
answers:
  - decision: {dsn}
    option: a
    quote: "Placeholder \\ud800 text."
""")  # fmt: skip
    refused = respond_raw(escaped, "--agent", AGENT, "--apply", code=2)
    assert refused["error"]["code"] == "USAGE_NOT_UTF8"
    # Bytes that are not UTF-8 on the command line arrive as lone surrogates.
    refused = w("decision", "reopen", "DSN-9\udcff", "--quote", "Reopen.", code=2)
    assert refused["error"]["code"] == "USAGE_NOT_UTF8"
    assert counts() == before


def test_an_error_quoting_a_lone_surrogate_prints_it_escaped(capsys):
    import typer

    from expnote.research import discuss_cli
    from expnote.research.errors import ResearchError

    def action():
        raise ResearchError("ADDRESS_NOT_FOUND", "no record DSN-9\udcff", exit_code=3)

    with pytest.raises(typer.Exit):
        discuss_cli.run_command("discuss show", True, action)
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == "ADDRESS_NOT_FOUND"
    assert error["message"] == "no record DSN-9\\udcff"


def test_keys_of_one_spelling_and_two_types_are_a_duplicate(project, tmp_path):
    before = counts()
    for text in ('1: a\n"1": b\n', 'round:\n  true: a\n  "true": b\n'):
        refused = respond_raw(write_raw(tmp_path, text), "--agent", AGENT, "--apply",
                              code=2)  # fmt: skip
        assert refused["error"]["code"] == "USAGE_DUPLICATE_KEY", text
        assert refused["error"]["details"]["line"] == text.count("\n")
    assert counts() == before


def test_export_and_import_audit_lines_name_the_group_invoked(project, tmp_path):
    from test_discussion_v3 import make_source
    from test_methodology_cli import audit_lines

    start = len(audit_lines())
    m("import", str(make_source(tmp_path / "third")), "--topic", "third", "--apply")
    glossary = write_raw(tmp_path, "glossary:\n  - {term: Placeholder, definition: "
                         "A placeholder term.}\n")  # fmt: skip
    m("respond", str(glossary), "--topic", "toy", "--apply")
    m("export-store", "--apply", "--force")
    commands = [json.loads(line)["payload"].get("command")
                for line in audit_lines()[start:]]  # fmt: skip
    kinds = {c for c in commands if c}
    assert "methodology import" in kinds and any(
        c.endswith("-export") or c.endswith("feedback") for c in kinds
    ), kinds
    assert not [c for c in kinds if c.startswith("discuss")], kinds


def test_an_answer_that_supersedes_the_users_decision_names_it(project, tmp_path):
    """Spec 16 item 65: through `decision answer` and `respond`."""
    old = new_decision()
    w("decision", "answer", old, "--option", "a", "--quote", "a.")
    new = new_decision("--supersedes", old, title="Second placeholder")
    names_new = dialog(f"Which for {new}?", "a", ("a", "a", ""), ("b", "b", ""))
    before = counts()
    for name in ("methodology", "discuss"):
        error = w("decision", "answer", new, "--option", "a", "--choice", names_new,
                  code=7, name=name)["error"]  # fmt: skip
        assert error["code"] == "SUPERSEDE_NOT_SHOWN"
        assert old in error["message"] and "remove" in error["remediation"]
    refused = respond(
        tmp_path,
        {"answers": [{"decision": new, "option": "a", "quote": "a."}]},
        "--agent", AGENT, code=7,
    )  # fmt: skip
    assert refused["error"]["code"] == "SUPERSEDE_NOT_SHOWN"
    assert counts() == before
    named = {"decision": new, "option": "a", "quote": f"a, replacing {old}."}
    data = respond(tmp_path, {"answers": [named]}, "--agent", AGENT)
    assert data["ok"] is True
    statuses = {r["rec_id"]: r["status"] for r in rows(
        "SELECT rec_id, status FROM method_decisions")}  # fmt: skip
    assert statuses == {old: "superseded", new: "decided"}


def test_keeping_a_decision_that_supersedes_the_users_names_it(project, tmp_path):
    """Spec 16 items 73, 74 (review A1, RE2d): the agent's link took nothing
    out of force when the agent decided the new Decision, its target being
    open; the user's keep does, through `decision answer` and `respond`."""
    old = new_decision()
    new = new_decision("--supersedes", old, title="Second placeholder")
    w("decision", "default", new, "--option", "a", "--method-ref", REF,
      "--reasons", "R.")  # fmt: skip
    w("decision", "answer", old, "--option", "a", "--quote", "a.")
    w("decision", "flag", new, "--reason", "Placeholder review.")
    keep = dialog(f"Keep {new}?", "a", ("a", "a", ""), ("b", "b", ""))
    before = counts()
    for name in ("methodology", "discuss"):
        error = w("decision", "answer", new, "--option", "a", "--choice", keep,
                  code=7, name=name)["error"]  # fmt: skip
        assert error["code"] == "SUPERSEDE_NOT_SHOWN"
        assert f"both {new} itself and {old}" in error["remediation"]
    for option in ("a", "b"):
        refused = respond(
            tmp_path,
            {"answers": [{"decision": new, "option": option, "quote": "Keep it."}]},
            "--agent", AGENT, code=7,
        )  # fmt: skip
        assert refused["error"]["code"] == "SUPERSEDE_NOT_SHOWN"
    assert counts() == before
    statuses = {r["rec_id"]: r["status"] for r in rows(
        "SELECT rec_id, status FROM method_decisions")}  # fmt: skip
    assert statuses == {old: "decided", new: "review"}
    both = dialog(f"Keep {new}? It replaces {old}.", "a", ("a", "a", ""),
                  ("b", "b", ""))  # fmt: skip
    w("decision", "answer", new, "--option", "a", "--choice", both)
    statuses = {r["rec_id"]: r["status"] for r in rows(
        "SELECT rec_id, status FROM method_decisions")}  # fmt: skip
    assert statuses == {old: "superseded", new: "decided"}


@pytest.mark.parametrize(
    "text",
    [
        "1: a\nx: b\n",
        "true: a\nx: b\n",
        "null: a\nx: b\n",
        "decisions:\n  - 1: a\n    x: b\n",
        "answers:\n  - decision: DSN-0001\n    1: a\n    x: b\n",
        "records:\n  - 1: {}\n    x: {}\n",
    ],
)
def test_unknown_respond_keys_of_two_types_are_a_typed_error(project, tmp_path, text):
    """Spec 16 item 66."""
    before = counts()
    refused = respond_raw(write_raw(tmp_path, text), "--agent", AGENT, "--apply",
                          code=2)  # fmt: skip
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"
    assert "x" in refused["error"]["message"]
    assert counts() == before

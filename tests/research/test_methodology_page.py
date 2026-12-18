"""The methodology page's backend (spec 6.1-6.4): the page payload, the user's
queue, the records and sources the page links, and the user's acts on it.

All content is invented placeholder text. Records are made with the store
API; the page acts through `/api/research/projects/{p}/methodology`. Every
act sends what the page showed, which must be the state now; it is stored
as `user_words(kind='page')`: the buttons pressed, what the card showed and
the sentence typed, nothing else.
"""

import json
import os

import pytest
from fastapi.testclient import TestClient
from writekit import invoke, registered_vault

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.web_routes import create_research_app

TOPIC = "20261208_placeholder"
AGENT = "agent:model-x"
CLI_AGENT = ("--agent", "model-x")
OPTIONS = [("a", "Placeholder option a"), ("b", "Placeholder option b")]
REF = "Invented Author, Placeholder Title, 2026."
M = "/api/research/projects/mockid/methodology"
P = "/api/research/projects/mockid/discussions"


def run(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def authored(title, body):
    return (
        f"# {title}\n\n> - Model: model-x\n> - Dispatcher: main\n"
        f"> - Date: 2026-12-08\n> - Status: draft\n\n## Part\n\n{body}\n"
    )


def said(text="Placeholder words of the user."):
    return ms.quoted(text, relayed_by=AGENT)


def rows(sql, *params):
    with AnnotationStore.open_for_preview("mockid") as store:
        return [dict(r) for r in store.conn.execute(sql, params)]


def tally():
    tables = (
        "user_words",
        "record_events",
        "ruling_texts",
        "decision_answers",
        "working_agreements",
        "glossary_terms",
        "discussion_rounds",
        "annotation_events",
        "batch_actions",
    )
    return {t: rows(f"SELECT * FROM {t}") for t in tables}


def page_words():
    return rows("SELECT * FROM user_words WHERE kind='page' ORDER BY words_id")


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        self.tmp = tmp_path
        run("topic", "new", TOPIC, "--title", "Placeholder topic", "--apply")
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.headers = {"X-Expnote-Token": app.state.research.write_token}

    def store(self):
        return AnnotationStore.open("mockid")

    def page(self):
        response = self.client.get(M)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def post(self, path, body, headers=None):
        return self.client.post(
            M + path, headers=self.headers if headers is None else headers, json=body
        )

    def note(self, name="note.md", body="# Placeholder note\n\nInvented.\n"):
        path = self.tmp / "notes" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def ruling(world, title="Placeholder ruling", body="Placeholder ruling text."):
    with world.store() as s:
        return ms.propose_ruling(
            s, set_key="subject", title=title, body=body, proposed_in=TOPIC, by=AGENT
        )


def decision(world, *, answer=None, supersedes=(), title="Placeholder decision"):
    with world.store() as s:
        rec = ms.new_decision(
            s,
            title=title,
            question="Which placeholder?",
            options=OPTIONS,
            by=AGENT,
            raised_in=[TOPIC],
            supersedes=supersedes,
        )
        if answer:
            ms.answer_decision(s, rec, answer, by=said())
    return rec


def finding_against(world, rec):
    note = world.note(f"{rec}.md")
    with world.store() as s:
        return ms.add_finding(
            s,
            statement="Placeholder statement.",
            grade="literature",
            by=AGENT,
            contradicts=[rec],
            sources=[{"kind": "markdown", "target": str(note)}],
        )


def under_review(world):
    rec = decision(world, answer="a", title="Reviewed placeholder")
    fnd = finding_against(world, rec)
    with world.store() as s:
        ms.flag_decision(s, rec, reason="Placeholder reason.", by=AGENT, source=fnd)
    return rec


def shown_decision(world, rec):
    """What the Decision card shows, as the page sends it back."""
    card = find(world.page(), rec)
    return {
        "version": card["version"],
        "status": card["status"],
        "question": card["question"],
        "chosen": card["chosen"]["label"] if card["chosen"] else None,
        "options": [{"label": o["label"], "text": o["text"]} for o in card["options"]],
        "willSupersede": card["willSupersede"],
    }


def find(page, rec):
    cards = (
        page["decisions"]["open"]
        + page["decisions"]["review"]
        + page["decisions"]["agentDefault"]
        + [c for g in page["decisions"]["decided"] for c in g["decisions"]]
    )
    return next(c for c in cards if c["id"] == rec)


def ruling_card(page, rec):
    return next(
        c for s in page["rulings"]["sets"] for c in s["rulings"] if c["id"] == rec
    )


RULING_SHOWN = ("textId", "action", "body", "reason", "proposedIn", "merges")


def shown_ruling(world, rec):
    """What the Ruling card shows of its pending text and its text in force."""
    card = ruling_card(world.page(), rec)
    return {**{k: card["pending"][k] for k in RULING_SHOWN}, "text": card["text"]}


def stored(words):
    """(selected, description, shown options, quote) of a stored page click."""
    description, options = ms.shown_of(words)
    return json.loads(words["selected_json"]), description, options, words["quote"]


# ---- payload ----


def test_payload_of_empty_methodology_tables(world):
    page = world.page()
    assert set(page) == {
        "adopted",
        "rulings",
        "decisions",
        "questions",
        "risks",
        "requestedPlans",
        "topics",
        "agreements",
        "glossary",
        "queue",
    }
    assert page["adopted"] is False
    assert [s["key"] for s in page["rulings"]["sets"]] == list(ms.RULING_SETS)
    assert [s["letter"] for s in page["rulings"]["sets"]] == list("abcd")
    assert all(s["rulings"] == [] for s in page["rulings"]["sets"])
    assert page["rulings"]["inForce"] == 0 and page["rulings"]["overLimit"] is False
    assert page["decisions"] == {
        "open": [],
        "review": [],
        "decided": [],
        "agentDefault": [],
    }
    assert page["questions"] == page["risks"] == page["requestedPlans"] == []
    assert page["agreements"] == page["glossary"] == []
    assert page["queue"] == {
        "count": 0,
        "blueprintProposals": 0,
        "rulingTexts": 0,
        "openDecisions": 0,
        "reviewDecisions": 0,
        "items": [],
    }
    (topic,) = page["topics"]
    assert topic["id"] == TOPIC and topic["title"] == "Placeholder topic"
    assert set(topic) == {
        "id",
        "title",
        "rounds",
        "openRound",
        "documents",
        "openBatches",
        "uninstructedBatches",
        "updated",
    }


def test_payload_shape(world):
    rul = ruling(world)
    with world.store() as s:
        ms.approve_ruling(
            s, rul, text_id=ms.ruling(s, rul)["pending"]["text_id"], by=said()
        )
    draft = ruling(world, title="Second placeholder", body="Another ruling text.")
    open_dsn = decision(world)
    mine = decision(world, answer="b", title="Decided placeholder")
    default = decision(world, title="Defaulted placeholder")
    with world.store() as s:
        ms.default_decision(s, default, "a", method_ref=REF, reasons="R.", by=AGENT)
        qst = ms.new_question(s, text="Placeholder question?", by=AGENT)
        risk = ms.add_risk(
            s, statement="Placeholder risk.", fallback="Fall back.", by=AGENT
        )
    page = world.page()
    subject = page["rulings"]["sets"][0]
    assert [c["id"] for c in subject["rulings"]] == [rul, draft]
    first, second = subject["rulings"]
    assert (first["label"], first["draft"], first["state"]) == ("a1", False, "in-force")
    assert first["text"] == "Placeholder ruling text." and first["pending"] is None
    assert (second["label"], second["draft"]) == ("a2", True)
    assert second["pending"]["body"] == "Another ruling text."
    assert second["pending"]["merges"] == []
    assert page["rulings"]["inForce"] == 1
    assert [c["id"] for c in page["decisions"]["open"]] == [open_dsn]
    ((group),) = page["decisions"]["decided"]
    assert group["topic"] == TOPIC and group["title"] == "Placeholder topic"
    (card,) = group["decisions"]
    assert card["id"] == mine and card["chosen"]["label"] == "b"
    for key in (
        "willSupersede",
        "words",
        "sources",
        "findings",
        "plans",
        "raisedIn",
        "dependsOn",
        "supersedes",
        "topic",
    ):
        assert key in card, key
    (words,) = card["words"]
    assert words["quote"] == "Placeholder words of the user."
    assert [c["id"] for c in page["decisions"]["agentDefault"]] == [default]
    assert [q["id"] for q in page["questions"]] == [qst]
    assert [r["id"] for r in page["risks"]] == [risk]
    # The same JSON as `methodology show` and `methodology trace`; the page's
    # record view only adds the annotations that link to a Decision (none here).
    shown = run("show", mine)["data"]
    got = world.client.get(f"{M}/records/{mine}").json()["data"]
    assert got.pop("annotationSources") == []
    assert got == shown
    assert (
        world.client.get(f"{M}/trace/{mine}").json()["data"]
        == (run("trace", mine)["data"])
    )
    missing = world.client.get(f"{M}/records/DSN-9999")
    assert missing.json()["ok"] is False
    assert (
        missing.json()["error"]["code"]
        == run("show", "DSN-9999", code=3)["error"]["code"]
    )


def test_queue_holds_three_classes_and_only_those(world):
    rul = ruling(world)
    open_dsn = decision(world)
    reviewed = under_review(world)
    agent_review = decision(world, title="Agent reviewed")
    with world.store() as s:
        ms.default_decision(
            s, agent_review, "a", method_ref=REF, reasons="R.", by=AGENT
        )
    fnd = finding_against(world, agent_review)
    with world.store() as s:
        ms.flag_decision(s, agent_review, reason="Placeholder.", by=AGENT, source=fnd)
        ms.propose_agreement(s, text="A proposed placeholder agreement.", by=AGENT)
        ms.propose_term(s, term="placeholder term", definition="Invented.", by=AGENT)
        ms.new_question(s, text="Placeholder question?", by=AGENT)
    page = world.page()
    queue = page["queue"]
    assert [(i["queueKind"], i["id"]) for i in queue["items"]] == [
        ("ruling-text", rul),
        ("decision-open", open_dsn),
        ("decision-review", reviewed),
    ]
    assert (
        queue["count"],
        queue["blueprintProposals"],
        queue["rulingTexts"],
        queue["openDecisions"],
        queue["reviewDecisions"],
    ) == (3, 0, 1, 1, 1)
    # An agent's review stays on the page, not in the queue.
    assert {c["id"] for c in page["decisions"]["review"]} == {reviewed, agent_review}
    # Agents' proposals are listed with who proposed them, not queued.
    (agreement,) = page["agreements"]
    assert agreement["proposedBy"] == AGENT and agreement["inForce"] is False
    assert agreement["note"] == ""
    (term,) = page["glossary"]
    assert term["proposedBy"] == AGENT and term["inForce"] is False
    assert term["note"] == ""
    home = world.client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"]["queue"] == {
        "count": 3,
        "blueprintProposals": 0,
        "rulingTexts": 1,
        "openDecisions": 1,
        "reviewDecisions": 1,
    }


# ---- the user's acts ----


def test_ruling_approve_and_reject_store_what_was_shown_clicked_and_typed(world):
    rul = ruling(world)
    other = ruling(world, title="Other", body="Other placeholder ruling text.")
    shown = shown_ruling(world, rul)
    response = world.post(
        f"/rulings/{rul}/approve",
        {"textId": shown["textId"], "shown": shown, "words": "  Fine as written.\n"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ruling"]["state"] == "in-force"
    (words,) = page_words()
    assert stored(words) == (
        ["approve"],
        "Placeholder ruling text.",
        [{"label": "approve", "act": "approve"}, {"label": "reject", "act": "reject"}],
        "  Fine as written.\n",
    )
    assert words["relayed_by"] == "web" and words["question"] is None
    event = rows("SELECT * FROM record_events WHERE rec_id=? ORDER BY seq", rul)[-1]
    assert (event["action"], event["words_id"]) == ("approve", words["words_id"])
    shown = shown_ruling(world, other)
    response = world.post(f"/rulings/{other}/reject", {"shown": shown})
    assert response.status_code == 200, response.text
    _, words = page_words()
    assert stored(words)[0] == ["reject"] and words["quote"] is None


def test_ruling_merge_shows_the_rulings_it_retires(world):
    old = ruling(world, title="Old", body="Old placeholder ruling text.")
    with world.store() as s:
        ms.approve_ruling(
            s, old, text_id=ms.ruling(s, old)["pending"]["text_id"], by=said()
        )
        new = ms.propose_ruling(
            s,
            set_key="subject",
            title="New",
            body="Merged placeholder text.",
            proposed_in=TOPIC,
            by=AGENT,
            supersedes=[old],
        )
    shown = shown_ruling(world, new)
    assert shown["merges"] == [old]
    stale = {**shown, "merges": []}
    before = tally()
    refused = world.post(f"/rulings/{new}/approve", {"shown": stale})
    assert (
        refused.status_code == 409 and refused.json()["error"]["code"] == "PAGE_STALE"
    )
    assert tally() == before
    assert world.post(f"/rulings/{new}/approve", {"shown": shown}).status_code == 200
    (words,) = page_words()
    assert stored(words)[2][-1] == {"label": old, "act": "retires"}
    assert old not in [c["id"] for c in world.page()["rulings"]["sets"][0]["rulings"]]
    with world.store() as s:
        assert ms.ruling(s, old)["state"] == "retired"


def test_decision_answer_keep_change_reopen(world):
    rec = decision(world)
    shown = shown_decision(world, rec)
    answered = world.post(
        f"/decisions/{rec}/answer",
        {"option": "b", "shown": shown, "words": "B, plainly."},
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["data"]["decision"]["chosen"]["label"] == "b"
    (words,) = page_words()
    options = [
        {"label": "a", "description": "Placeholder option a", "act": "a"},
        {"label": "b", "description": "Placeholder option b", "act": "b"},
        {"label": "None of the above", "act": "request-options"},
    ]
    assert stored(words) == (["b"], "Which placeholder?", options, "B, plainly.")
    fnd = finding_against(world, rec)
    with world.store() as s:
        ms.flag_decision(s, rec, reason="Placeholder.", by=AGENT, source=fnd)
    shown = shown_decision(world, rec)
    kept = world.post(f"/decisions/{rec}/keep", {"shown": shown})
    assert kept.status_code == 200, kept.text
    assert stored(page_words()[-1])[0] == ["keep", "b"]
    with world.store() as s:
        ms.flag_decision(
            s, rec, reason="Again.", by=AGENT, source=finding_against(world, rec)
        )
    shown = shown_decision(world, rec)
    same = world.post(f"/decisions/{rec}/change", {"option": "b", "shown": shown})
    assert same.status_code == 409
    changed = world.post(f"/decisions/{rec}/change", {"option": "a", "shown": shown})
    assert changed.status_code == 200, changed.text
    assert stored(page_words()[-1])[0] == ["change", "a"]
    shown = shown_decision(world, rec)
    reopened = world.post(f"/decisions/{rec}/reopen", {"shown": shown})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["data"]["decision"]["status"] == "open"
    assert stored(page_words()[-1])[0] == ["reopen"]
    assert len(page_words()) == 4


def test_decision_requests_other_options_with_verbatim_feedback(world):
    old = decision(world, answer="a", title="Current decision")
    rec = decision(world, supersedes=[old])
    path = f"/decisions/{rec}/request-options"
    shown = shown_decision(world, rec)
    before = tally()
    for body in ({"shown": shown}, {"shown": shown, "words": " \n "}):
        response = world.post(path, body)
        assert response.status_code == 422, response.text
    assert tally() == before

    typed = "  Both options miss the constraint.\nPlease include C.  "
    response = world.post(path, {"shown": shown, "words": typed})
    assert response.status_code == 200, response.text
    card = find(world.page(), rec)
    assert card["status"] == "open"
    assert card["chosen"] is None
    assert [(o["label"], o["text"]) for o in card["options"]] == OPTIONS
    assert card["optionFeedback"] == typed
    assert find(world.page(), old)["status"] == "decided"
    listed = run("decisions", "--status", "open")["data"]["decisions"]
    assert next(d for d in listed if d["id"] == rec)["optionFeedback"] == typed

    data = run("show", rec, "--record")["data"]
    event = data["history"][-1]
    assert event["action"] == "request-options"
    (words,) = [w for w in data["words"] if w["wordsId"] == event["wordsId"]]
    assert words["selected"] == ["None of the above"]
    assert words["quote"] == typed
    assert data["record"]["answers"] == []

    saved = tally()
    duplicate = world.post(path, {"shown": shown, "words": typed})
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "PAGE_STALE"
    assert tally() == saved

    # An independently authored option can use the same label. The built-in
    # act and that option remain distinct in both the request and the audit.
    with world.store() as s:
        ms.add_option(
            s, rec, label="None of the above", text="Try C instead.", by=AGENT
        )
    updated = shown_decision(world, rec)
    retry = world.post(path, {"shown": updated, "words": "Please offer D."})
    assert retry.status_code == 200, retry.text
    selected, _, options, _ = stored(page_words()[-1])
    assert [(o["label"], o["act"]) for o in options if o["label"] in selected] == [
        ("None of the above (built-in)", "request-options")
    ]


def test_will_supersede_must_be_shown(world):
    old = decision(world, answer="a", title="Old placeholder")
    new = decision(world, title="New placeholder")
    with world.store() as s:
        ms.add_link(s, new, "supersedes", old, by=AGENT)
    card = find(world.page(), new)
    assert card["willSupersede"] == [old]
    assert find(world.page(), old)["willSupersede"] == []
    shown = shown_decision(world, new)
    before = tally()
    hidden = world.post(
        f"/decisions/{new}/answer",
        {"option": "a", "shown": {**shown, "willSupersede": []}},
    )
    assert hidden.status_code == 400, hidden.text
    assert hidden.json()["error"]["code"] == "SUPERSEDE_NOT_SHOWN"
    assert tally() == before
    done = world.post(f"/decisions/{new}/answer", {"option": "a", "shown": shown})
    assert done.status_code == 200, done.text
    (words,) = page_words()
    assert {"label": old, "act": "supersedes"} in stored(words)[2]
    with world.store() as s:
        assert ms.decision(s, old)["status"] == "superseded"


def test_store_refuses_a_page_click_that_does_not_show_the_superseded(world):
    old = decision(world, answer="a", title="Old placeholder")
    new = decision(world, title="New placeholder")
    with world.store() as s:
        ms.add_link(s, new, "supersedes", old, by=AGENT)
        click = ms.page_words(("a",), shown=[{"label": "a"}], description="Which?")
        with pytest.raises(ms.ResearchError) as info:
            ms.answer_decision(s, new, "a", by=click)
        assert info.value.code == "SUPERSEDE_NOT_SHOWN"
        named = ms.page_words(
            ("a",), shown=[{"label": "a"}, {"label": old, "act": "supersedes"}]
        )
        ms.answer_decision(s, new, "a", by=named)


def test_a_page_keep_names_the_users_decision_it_supersedes(world):
    # Spec 16 item 73 (review A1, RE2d): the agent decided `new` while `old`
    # was open, so its link took nothing out of force; keeping `new` does.
    old = decision(world, title="Old placeholder")
    new = decision(world, title="New placeholder")
    with world.store() as s:
        ms.add_link(s, new, "supersedes", old, by=AGENT)
        ms.default_decision(s, new, "a", method_ref=REF, reasons="R.", by=AGENT)
    assert find(world.page(), new)["willSupersede"] == []
    with world.store() as s:
        ms.answer_decision(s, old, "a", by=said())
        ms.flag_decision(s, new, reason="Placeholder review.", by=AGENT)
    assert find(world.page(), new)["willSupersede"] == [old]
    shown = shown_decision(world, new)
    assert shown["willSupersede"] == [old]
    before = tally()
    for act, body in (("keep", {}), ("change", {"option": "b"})):
        hidden = world.post(
            f"/decisions/{new}/{act}",
            {**body, "shown": {**shown, "willSupersede": []}},
        )
        assert hidden.status_code == 400, hidden.text
        assert hidden.json()["error"]["code"] == "SUPERSEDE_NOT_SHOWN"
    assert tally() == before
    with world.store() as s:
        click = ms.page_words(("keep", "a"), shown=[{"label": "a", "act": "a"},
                              {"label": "keep", "act": "keep"}],
                              description="Which placeholder?")  # fmt: skip
        with pytest.raises(ms.ResearchError) as info:
            ms.answer_decision(s, new, "a", by=click)
        assert info.value.code == "SUPERSEDE_NOT_SHOWN"
        assert ms.decision(s, old)["status"] == "decided"
    kept = world.post(f"/decisions/{new}/keep", {"shown": shown})
    assert kept.status_code == 200, kept.text
    assert {"label": old, "act": "supersedes"} in stored(page_words()[-1])[2]
    with world.store() as s:
        assert ms.decision(s, old)["status"] == "superseded"


def test_agreement_approve_and_retire(world):
    with world.store() as s:
        wa = ms.propose_agreement(s, text="A placeholder agreement.", by=AGENT)["wa_id"]
    shown = {"status": "proposed", "text": "A placeholder agreement.", "note": ""}
    stale = world.post(
        f"/agreements/{wa}/approve", {"shown": {**shown, "text": "Another text."}}
    )
    assert stale.status_code == 409 and page_words() == []
    approved = world.post(f"/agreements/{wa}/approve", {"shown": shown})
    assert approved.status_code == 200, approved.text
    item = approved.json()["data"]["agreement"]
    assert item["inForce"] is True and item["words"][0]["kind"] == "page"
    (words,) = page_words()
    assert stored(words) == (
        ["approve"],
        "A placeholder agreement.",
        [{"label": "approve", "act": "approve"}, {"label": "reject", "act": "reject"}],
        None,
    )
    retired = world.post(
        f"/agreements/{wa}/retire",
        {"shown": {**shown, "status": "agreed"}, "words": "Done."},
    )
    assert retired.status_code == 200, retired.text
    assert stored(page_words()[-1]) == (
        ["retire"],
        "A placeholder agreement.",
        [{"label": "retire", "act": "retire"}],
        "Done.",
    )


def test_methodology_glossary_agree_and_retire(world):
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    term_id = term["id"]
    row = world.page()["glossary"][0]
    shown = {
        "version": row["version"],
        "status": "proposed",
        "term": "placeholder",
        "definition": "Invented.",
    }
    stale = world.post(
        f"/glossary/{term_id}/agree",
        {"shown": {**shown, "version": row["version"] + 1}},
    )
    assert stale.status_code == 409 and page_words() == []
    agreed = world.post(f"/glossary/{term_id}/agree", {"shown": shown})
    assert agreed.status_code == 200, agreed.text
    assert agreed.json()["data"]["term"]["inForce"] is True
    (words,) = page_words()
    assert stored(words) == (
        ["agree"],
        "Invented.",
        [
            {"label": "placeholder", "act": "term"},
            {"label": "agree", "act": "agree"},
            {"label": "edit-agree", "act": "edit-agree"},
            {"label": "reject", "act": "reject"},
        ],
        None,
    )
    (agreed_row,) = rows("SELECT agreed_by, words_id FROM glossary_terms")
    assert agreed_row == {"agreed_by": "user", "words_id": words["words_id"]}


def test_a_rejected_term_has_the_same_note_on_both_pages(world):
    # Rejecting a proposed term notes "rejected by the user" on the
    # methodology page and on the topic page; retiring an agreed one,
    # "retired by the user".
    with world.store() as s:
        first = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
        second = ms.propose_term(s, term="other", definition="Invented two.", by=AGENT)
        third = ms.propose_term(s, term="third", definition="Invented three.", by=AGENT)
    on_page = world.post(f"/glossary/{first['id']}/retire", {"shown": term_card(first)})
    assert on_page.status_code == 200, on_page.text
    on_topic = world.client.post(
        f"{P}/glossary/{second['id']}/reject",
        headers=world.headers,
        json={"shown": term_card(second)},
    )
    assert on_topic.status_code == 200, on_topic.text
    agreed = world.post(f"/glossary/{third['id']}/agree", {"shown": term_card(third)})
    assert agreed.status_code == 200, agreed.text
    (row,) = rows("SELECT * FROM glossary_terms WHERE id=?", third["id"])
    retired = world.post(f"/glossary/{third['id']}/retire", {"shown": term_card(row)})
    assert retired.status_code == 200, retired.text
    notes = {
        r["id"]: r["retired_reason"]
        for r in rows("SELECT id, retired_reason FROM glossary_terms")
    }
    assert notes == {
        first["id"]: "rejected by the user",
        second["id"]: "rejected by the user",
        third["id"]: "retired by the user",
    }


def test_old_glossary_agree_writes_the_users_page_click(world):
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    response = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(term)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["term"]["status"] == "agreed"
    (words,) = page_words()
    assert stored(words)[:2] == (["agree"], "Invented.")
    assert words["quote"] is None
    (row,) = rows("SELECT words_id FROM glossary_terms")
    assert row["words_id"] == words["words_id"]
    event = rows("SELECT * FROM record_events WHERE rec_id=?", term["id"])[-1]
    assert (event["action"], event["words_id"]) == ("agree", words["words_id"])


def test_round_close_is_the_users_page_click(world):
    (rnd,) = rows("SELECT * FROM discussion_rounds")
    before = tally()
    stale = world.client.post(
        f"{P}/topics/{TOPIC}/rounds/close",
        headers=world.headers,
        json={"round": rnd["round_no"] + 1, "note": "done"},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PAGE_STALE"
    missing = world.client.post(
        f"{P}/topics/{TOPIC}/rounds/close", headers=world.headers, json={"note": "done"}
    )
    assert missing.status_code == 422
    assert tally() == before
    closed = world.client.post(
        f"{P}/topics/{TOPIC}/rounds/close",
        headers=world.headers,
        json={"round": rnd["round_no"], "note": "done", "words": "Enough for now."},
    )
    assert closed.status_code == 200, closed.text
    (words,) = page_words()
    label = {"label": "close", "description": f"#{rnd['round_no']}", "act": "close"}
    assert stored(words) == (["close"], None, [label], "Enough for now.")
    assert words["topic_id"] == TOPIC
    (after,) = rows("SELECT * FROM discussion_rounds")
    assert (after["closed_by"], after["close_note"], after["close_words"]) == (
        "user-ui",
        "done",
        words["words_id"],
    )
    topic = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    (shown,) = [r for r in topic["rounds"] if r["round_no"] == rnd["round_no"]]
    assert shown["closeWords"]["wordsId"] == words["words_id"]
    assert shown["closeWords"]["quote"] == "Enough for now."
    assert shown["closeWords"]["shown"] == [label]


def test_round_closed_from_the_terminal_shows_its_words(world):
    run(
        "round",
        "close",
        "--topic",
        TOPIC,
        "--quote",
        "Close the round.",
        *CLI_AGENT,
        "--apply",
    )
    topic = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    (closed,) = [r for r in topic["rounds"] if r["status"] == "closed"]
    assert closed["closeWords"]["kind"] == "quote"
    assert closed["closeWords"]["quote"] == "Close the round."
    opened = [r for r in topic["rounds"] if r["status"] == "open"]
    assert all(r["closeWords"] is None for r in opened)


def test_batch_actions_list_and_set(world):
    listed = world.client.get(f"{M}/batch-actions").json()["data"]["actions"]
    assert [a["key"] for a in listed][:4] == [
        "rewrite",
        "research",
        "free",
        "record-only",
    ]
    body = {"key": "rewrite", "label": "Rewrite it", "shownActions": listed}
    stale = world.post("/batch-actions", {**body, "shownActions": listed[:-1]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "BATCH_ACTIONS_CHANGED"
    assert page_words() == []
    done = world.post("/batch-actions", body)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["action"]["label"] == "Rewrite it"
    (words,) = page_words()
    selected, _, options, quote = stored(words)
    assert selected == ["set", "rewrite"] and quote == "Rewrite it"
    assert options[0] == {"label": "set", "act": "set"}
    assert options[1 : len(listed) + 1] == [
        {"label": a["key"], "description": a["label"]} for a in listed
    ]


def test_page_acts_need_the_token_and_what_was_shown(world):
    rul = ruling(world)
    shown = shown_ruling(world, rul)
    before = tally()
    no_token = world.post(f"/rulings/{rul}/approve", {"shown": shown}, headers={})
    assert no_token.status_code == 403
    no_shown = world.post(f"/rulings/{rul}/approve", {})
    assert no_shown.status_code == 422
    assert no_shown.json()["error"]["code"] == "PAGE_SHOWN_REQUIRED"
    bad_words = world.post(f"/rulings/{rul}/approve", {"shown": shown, "words": 3})
    assert bad_words.status_code == 422
    stale = world.post(
        f"/rulings/{rul}/approve", {"shown": {**shown, "body": "What it said before."}}
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PAGE_STALE"
    rec = decision(world)
    old = shown_decision(world, rec)
    with world.store() as s:
        ms.add_option(s, rec, label="c", text="A late option.", by=AGENT)
    late = world.post(f"/decisions/{rec}/answer", {"option": "a", "shown": old})
    assert late.status_code == 409 and late.json()["error"]["code"] == "PAGE_STALE"
    before["decision_answers"] = rows("SELECT * FROM decision_answers")
    before["record_events"] = rows("SELECT * FROM record_events")
    before["annotation_events"] = rows("SELECT * FROM annotation_events")
    assert tally() == before
    assert page_words() == []


# ---- sources ----


def test_five_source_kinds_link_shapes(world, tmp_path):
    rec = decision(world)
    note = world.note()
    vault = tmp_path / "Placeholder Vault"
    (vault / "Folder").mkdir(parents=True)
    (vault / "Folder" / "Placeholder Note.md").write_text("# Note\n", encoding="utf-8")
    run(
        "doc",
        "new",
        "--topic",
        TOPIC,
        "--kind",
        "report",
        "--slug",
        "alpha",
        "--title",
        "Alpha",
        "--from",
        str(world.note("alpha.md", authored("Alpha", "x."))),
        *CLI_AGENT,
        "--apply",
    )
    (doc,) = rows("SELECT doc_id FROM discussion_docs")
    plan_file = tmp_path / "PLAN-0901--placeholder.md"
    plan_file.write_text("# Placeholder plan\n", encoding="utf-8")

    def resolve(part, target):
        return ms.Material("Placeholder plan", b"# plan\n", str(plan_file))

    with world.store() as s:
        for source in (
            {"kind": "markdown", "target": str(note)},
            {
                "kind": "obsidian",
                "target": "Folder/Placeholder Note",
                "vault_root": str(vault),
            },
            {"kind": "document", "target": doc["doc_id"], "version_seq": 1},
            {
                "kind": "zotero",
                "target": "ABCD2345",
                "title": "Paper",
                "citation": REF,
                "library": "group:42",
            },
            {"kind": "zotero", "target": "WXYZ2345", "title": "Paper", "citation": REF},
            {
                "kind": "plan-material",
                "plan_part": "plan",
                "target": "PLAN-0901",
                "resolve_plan_material": resolve,
            },
        ):
            ms.add_source(s, rec, by=AGENT, **source)
    urls = {
        (src["kind"], src["target"]): src["url"]
        for src in find(world.page(), rec)["sources"]
    }
    (md_ref,) = rows("SELECT ref_id FROM source_refs WHERE kind='markdown'")
    assert urls == {
        ("markdown", str(note.resolve())): f"{M}/sources/{md_ref['ref_id']}/view",
        (
            "obsidian",
            "Folder/Placeholder Note.md",
        ): "obsidian://open?vault=Placeholder%20Vault&file=Folder%2FPlaceholder%20Note",
        ("document", doc["doc_id"]): f"#/p/mockid/methodology/doc/{doc['doc_id']}?v=1",
        ("zotero", "ABCD2345"): "zotero://select/groups/42/items/ABCD2345",
        ("zotero", "WXYZ2345"): "zotero://select/library/items/WXYZ2345",
        ("plan-material", "PLAN-0901"): "#/p/mockid/plan/PLAN-0901",
    }


def test_markdown_view_serves_only_registered_paths(world, tmp_path):
    rec = decision(world)
    note = world.note(body="# Placeholder note\n\nInvented **text**.\n")
    linked = world.note("linked.md", "# Linked\n")
    alias = tmp_path / "alias.md"
    os.symlink(linked, alias)
    with world.store() as s:
        md = ms.add_source(s, rec, by=AGENT, kind="markdown", target=str(note))
        via_link = ms.add_source(s, rec, by=AGENT, kind="markdown", target=str(alias))
        zot = ms.add_source(
            s,
            rec,
            by=AGENT,
            kind="zotero",
            target="ABCD2345",
            title="Paper",
            citation=REF,
        )
        removed = ms.add_source(
            s,
            rec,
            by=AGENT,
            kind="markdown",
            target=str(world.note("gone.md", "# Gone\n")),
        )
        ms.remove_source(s, removed["ref_id"], by=AGENT, reason="Placeholder.")
    view = world.client.get(f"{M}/sources/{md['ref_id']}/view")
    assert view.status_code == 200, view.text
    data = view.json()["data"]
    assert data["path"] == str(note.resolve()) and data["state"] == "ok"
    assert "<strong>text</strong>" in data["html"]
    # The symlink was resolved when it was registered: the file it led to.
    assert via_link["location"] == str(linked.resolve())
    assert world.client.get(f"{M}/sources/{via_link['ref_id']}/view").status_code == 200
    for ref in (zot["ref_id"], removed["ref_id"], 9999, "..%2F..%2Fetc", "1;2"):
        refused = world.client.get(f"{M}/sources/{ref}/view")
        assert refused.status_code == 404, (ref, refused.text)
    # A registered path that now leads through a symbolic link is refused.
    linked.unlink()
    os.symlink(note, linked)
    assert world.client.get(f"{M}/sources/{via_link['ref_id']}/view").status_code == 404
    note.write_text("# Changed\n", encoding="utf-8")
    changed = world.client.get(f"{M}/sources/{md['ref_id']}/view").json()["data"]
    assert changed["state"] == "changed"


# ---- batches: the label the user saw (ruling 70) ----


def test_batch_label_comes_from_what_was_shown(world):
    run(
        "doc",
        "new",
        "--topic",
        TOPIC,
        "--kind",
        "report",
        "--slug",
        "alpha",
        "--title",
        "Alpha",
        "--from",
        str(world.note("alpha.md", authored("Alpha", "A placeholder line."))),
        *CLI_AGENT,
        "--apply",
    )
    (doc,) = rows("SELECT * FROM discussion_docs")
    page = world.client.get(f"{P}/docs/{doc['doc_id']}").json()["data"]
    draft = world.client.post(
        f"{P}/docs/{doc['doc_id']}/drafts",
        headers=world.headers,
        json={
            "expectedSha256": page["sha256"],
            "body": "A comment.",
            "anchor": {"exact": "placeholder"},
        },
    ).json()["data"]
    shown = [
        {"key": a["key"], "label": a["label"], "needsText": a["needsText"]}
        for a in page["batchActions"]
    ]
    saw = next(a["label"] for a in shown if a["key"] == "rewrite")
    published = world.client.post(
        f"{P}/batches/{draft['batch']['batch_id']}/publish",
        headers=world.headers,
        json={
            "expectedVersion": draft["batch"]["version"],
            "action": "rewrite",
            "shownActions": shown,
        },
    )
    assert published.status_code == 200, published.text
    listed = world.client.get(f"{M}/batch-actions").json()["data"]["actions"]
    assert (
        world.post(
            "/batch-actions",
            {"key": "rewrite", "label": "Renamed later", "shownActions": listed},
        ).status_code
        == 200
    )
    page = world.client.get(f"{P}/docs/{doc['doc_id']}").json()["data"]
    (batch,) = page["batches"]
    assert batch["action"]["label"] == saw and batch["action"]["labelFrom"] == "words"
    topic = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    assert topic["batches"][0]["action"]["label"] == saw
    inbox = run("inbox", "--full")["data"]
    assert inbox["batches"][0]["action"]["label"] == saw


# ---- old endpoints ----


def test_old_endpoints_keep_working(world):
    listed = world.client.get(P)
    assert listed.status_code == 200 and listed.json()["ok"] is True
    topic = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    (rnd,) = topic["rounds"]
    columns = {r["name"] for r in rows("PRAGMA table_info(discussion_rounds)")}
    # A round lists its columns but `close_words` (as before) and, added,
    # the words it was closed with.
    assert {"closeWords", "map_diff"} <= set(rnd)
    assert columns - set(rnd) == {"close_words"}
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    shown = {k: term[k] for k in ("version", "status", "term", "definition")}
    rejected = world.client.post(
        f"{P}/glossary/{term['id']}/reject",
        headers=world.headers,
        json={"shown": shown, "reason": "Not needed."},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["term"]["status"] == "retired"
    (words,) = page_words()
    assert stored(words)[0] == ["reject"]


# ---- C7a: spec 16 items 76-79 ----


def merge(world):
    olds = []
    for n in (1, 2):
        rul = ruling(world, title=f"Old {n}", body=f"Old placeholder ruling text {n}.")
        with world.store() as s:
            ms.approve_ruling(
                s, rul, text_id=ms.ruling(s, rul)["pending"]["text_id"], by=said()
            )
        olds.append(rul)
    with world.store() as s:
        new = ms.propose_ruling(
            s,
            set_key="subject",
            title="New",
            body="Merged placeholder text.",
            proposed_in=TOPIC,
            by=AGENT,
            supersedes=olds,
        )
    return olds, new


@pytest.mark.parametrize("verb", ["approve", "reject"])
def test_a_merge_is_one_queue_item_and_settles_its_retire_texts(world, verb):
    olds, new = merge(world)
    page = world.page()
    assert [(i["queueKind"], i["id"]) for i in page["queue"]["items"]] == [
        ("ruling-text", new)
    ]
    assert page["queue"]["count"] == page["queue"]["rulingTexts"] == 1
    for rul in olds:
        pending = ruling_card(page, rul)["pending"]
        assert (pending["action"], pending["mergedInto"]) == ("retire", new)
    card = ruling_card(page, new)["pending"]
    assert card["merges"] == olds and card["mergedInto"] is None
    home = world.client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"]["queue"]["rulingTexts"] == 1
    before = tally()
    for act in ("approve", "reject"):
        refused = world.post(
            f"/rulings/{olds[0]}/{act}", {"shown": shown_ruling(world, olds[0])}
        )
        assert refused.status_code == 409, refused.text
        error = refused.json()["error"]
        assert error["code"] == "MERGE_PENDING" and new in error["remediation"]
    assert tally() == before
    done = world.post(f"/rulings/{new}/{verb}", {"shown": shown_ruling(world, new)})
    assert done.status_code == 200, done.text
    (words,) = page_words()
    status = {"approve": "approved", "reject": "rejected"}[verb]
    texts = rows("SELECT rec_id, status, decided_words FROM ruling_texts "
                 "WHERE action != 'create' OR rec_id=?", new)  # fmt: skip
    settled = [t for t in texts if t["status"] == status]
    assert {t["rec_id"] for t in settled} == {new, *olds}
    assert {t["decided_words"] for t in settled} == {words["words_id"]}
    assert world.page()["queue"]["count"] == 0


def term_card(term):
    """What a term's card on the topic page shows and sends back (`shown`)."""
    return {k: term[k] for k in ("version", "status", "term", "definition")}


def term_shown(world):
    row = world.page()["glossary"][0]
    return {k: row[k] for k in ("version", "status", "term", "definition")}


def test_agreeing_to_a_term_in_the_users_own_wording(world):
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    typed = " The user's own placeholder definition.\n"
    shown = term_shown(world)
    before = tally()
    both = world.post(
        f"/glossary/{term['id']}/agree",
        {"shown": shown, "definition": typed, "words": "And a sentence."},
    )
    assert both.status_code == 422, both.text
    empty = world.post(f"/glossary/{term['id']}/agree",
                       {"shown": shown, "definition": "  "})  # fmt: skip
    assert empty.status_code == 422, empty.text
    assert tally() == before
    agreed = world.post(
        f"/glossary/{term['id']}/agree", {"shown": shown, "definition": typed}
    )
    assert agreed.status_code == 200, agreed.text
    assert agreed.json()["data"]["term"]["definition"] == typed.strip()
    (words,) = page_words()
    assert stored(words) == (
        ["edit-agree"],
        "placeholder — Invented.",
        [
            {"label": "placeholder", "act": "term"},
            {"label": "agree", "act": "agree"},
            {"label": "edit-agree", "act": "edit-agree"},
            {"label": "reject", "act": "reject"},
        ],
        typed,
    )
    (row,) = rows("SELECT definition, words_id FROM glossary_terms")
    assert row == {"definition": typed.strip(), "words_id": words["words_id"]}


def test_the_old_glossary_edit_agree_stores_the_definition_typed(world):
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    typed = "The user's own placeholder definition."
    # The body the topic page's "保存并同意" sends.
    response = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={
            "shown": term_card(term),
            "term": "placeholder",
            "definition": typed,
            "aliases": [],
        },
    )
    assert response.status_code == 200, response.text
    (words,) = page_words()
    selected, description, options, quote = stored(words)
    assert (selected, description, quote) == (
        ["edit-agree"],
        "placeholder — Invented.",
        typed,
    )
    assert {"label": "edit-agree", "act": "edit-agree"} in options
    (row,) = rows("SELECT definition FROM glossary_terms")
    assert row["definition"] == typed


def test_the_topic_page_lists_the_records_raised_in_it(world):
    run("topic", "new", "20261209_other", "--title", "Other topic", "--apply")
    run("doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "alpha",
        "--title", "Alpha", "--from",
        str(world.note("alpha.md", authored("Alpha", "x."))),
        *CLI_AGENT, "--apply")  # fmt: skip
    (doc,) = rows("SELECT doc_id FROM discussion_docs")
    rul = ruling(world, body="A ruling text proposed in the topic.")
    dsn = decision(world)
    with world.store() as s:
        qst = ms.new_question(s, text="Placeholder question?", by=AGENT,
                              raised_in=[doc["doc_id"]])  # fmt: skip
        elsewhere = ms.new_question(s, text="Other question?", by=AGENT,
                                    raised_in=["20261209_other"])  # fmt: skip
        risk = ms.add_risk(s, statement="Placeholder risk.", fallback="F.", by=AGENT)
        ms.add_link(s, risk, "raised-in", TOPIC, by=AGENT)
    note = world.note()
    with world.store() as s:
        fnd = ms.add_finding(
            s,
            statement="Placeholder statement.",
            grade="toy",
            by=AGENT,
            raised_in=[TOPIC],
            supports=[dsn],
            sources=[{"kind": "markdown", "target": str(note)}],
        )
    topic = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]
    raised = topic["raised"]
    assert set(raised) == {"rulingTexts", "decisions", "questions", "risks",
                           "findings"}  # fmt: skip
    (text,) = raised["rulingTexts"]
    assert (text["ruling"], text["status"], text["proposedIn"]) == (
        rul,
        "proposed",
        TOPIC,
    )
    assert [d["id"] for d in raised["decisions"]] == [dsn]
    assert [q["id"] for q in raised["questions"]] == [qst]
    assert [r["id"] for r in raised["risks"]] == [risk]
    assert [f["id"] for f in raised["findings"]] == [fnd]
    assert raised["risks"][0]["raisedIn"] == [TOPIC]
    assert raised["findings"][0]["raisedIn"] == [TOPIC]
    other = world.client.get(f"{P}/topics/20261209_other").json()["data"]["raised"]
    assert [q["id"] for q in other["questions"]] == [elsewhere]
    assert other["rulingTexts"] == other["decisions"] == other["risks"] == []
    page = world.page()
    assert page["risks"][0]["raisedIn"] == [TOPIC]
    assert find(page, dsn)["findings"][0]["raisedIn"] == [TOPIC]


def test_every_button_pressed_is_stored_among_those_shown(world):
    rec = under_review(world)
    # Under review the card shows keep, change and reopen; decided, reopen.
    for act, selected, buttons in (
        ("keep", ["keep", "a"], {"keep", "change", "reopen"}),
        ("reopen", ["reopen"], {"reopen"}),
    ):
        done = world.post(
            f"/decisions/{rec}/{act}", {"shown": shown_decision(world, rec)}
        )
        assert done.status_code == 200, done.text
        got, _, options, _ = stored(page_words()[-1])
        assert got == selected
        labels = {o["label"] for o in options}
        assert set(got) <= labels and labels - {"a", "b"} == buttons
    changed = under_review(world)
    body = {"option": "b", "shown": shown_decision(world, changed)}
    done = world.post(f"/decisions/{changed}/change", body)
    assert done.status_code == 200, done.text
    got, _, options, _ = stored(page_words()[-1])
    assert got == ["change", "b"] and set(got) <= {o["label"] for o in options}


def test_changing_a_dialog_option_stores_the_label_typed_and_the_fields_shown(world):
    listed = world.client.get(f"{M}/batch-actions").json()["data"]["actions"]
    rewrite = next(a for a in listed if a["key"] == "rewrite")
    typed = "  Rewrite it, placeholder.\n"
    before = tally()
    body = {"key": "rewrite", "label": typed, "shownActions": listed}
    both = world.post("/batch-actions", {**body, "words": "A sentence."})
    assert both.status_code == 422 and tally() == before
    done = world.post("/batch-actions", body)
    assert done.status_code == 200, done.text
    (words,) = page_words()
    selected, _, options, quote = stored(words)
    assert selected == ["set", "rewrite"] and quote == typed
    labels = {o["label"] for o in options}
    assert set(selected) <= labels
    fields = {o["label"]: o["description"] for o in options if "." in o["label"]}
    assert fields == {
        "rewrite.label": rewrite["label"],
        "rewrite.delivers": rewrite["delivers"],
        "rewrite.needsText": json.dumps(rewrite["needsText"]),
        "rewrite.ordinal": json.dumps(rewrite["ordinal"]),
        "rewrite.enabled": json.dumps(rewrite["enabled"]),
    }


def test_the_stale_check_covers_every_field_the_card_showed(world):
    rul = ruling(world)
    with world.store() as s:
        wa = ms.propose_agreement(s, text="A placeholder agreement.", by=AGENT,
                                  note="Placeholder standing.")["wa_id"]  # fmt: skip
    shown = shown_ruling(world, rul)
    assert (shown["reason"], shown["proposedIn"], shown["text"]) == ("", TOPIC, None)
    before = tally()
    partial = {k: shown[k] for k in ("textId", "action", "body", "merges")}
    assert world.post(f"/rulings/{rul}/approve", {"shown": partial}).status_code == 409
    for key, value in (("reason", "Another reason."), ("proposedIn", None),
                       ("text", "Another text in force.")):  # fmt: skip
        stale = world.post(f"/rulings/{rul}/approve",
                           {"shown": {**shown, key: value}})  # fmt: skip
        assert stale.status_code == 409, (key, stale.text)
        assert stale.json()["error"]["code"] == "PAGE_STALE"
    agreement = {"status": "proposed", "text": "A placeholder agreement."}
    for sent in (agreement, {**agreement, "note": "Another standing."}):
        stale = world.post(f"/agreements/{wa}/approve", {"shown": sent})
        assert stale.status_code == 409, stale.text
    assert tally() == before
    shown_wa = {**agreement, "note": "Placeholder standing."}
    approved = world.post(f"/agreements/{wa}/approve", {"shown": shown_wa})
    assert approved.status_code == 200, approved.text
    assert world.post(f"/rulings/{rul}/approve", {"shown": shown}).status_code == 200


# ---- what the user typed on a term's card (spec 16 item 83) ----

TERM_BUTTONS = [
    {"label": "agree", "act": "agree"},
    {"label": "edit-agree", "act": "edit-agree"},
    {"label": "reject", "act": "reject"},
]


def old_agree(world, term_id, body):
    return world.client.post(
        f"{P}/glossary/{term_id}/agree", headers=world.headers, json=body
    )


def test_a_definition_equal_to_the_one_shown_is_not_typed(world):
    # Item 83 (a), both agree endpoints.
    with world.store() as s:
        first = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
        second = ms.propose_term(s, term="other", definition="Invented two.", by=AGENT)
    agreed = world.post(
        f"/glossary/{first['id']}/agree",
        {"shown": term_shown(world), "definition": " Invented.\n"},
    )
    assert agreed.status_code == 200, agreed.text
    old = old_agree(
        world,
        second["id"],
        {"shown": term_card(second), "definition": "Invented two. "},
    )
    assert old.status_code == 200, old.text
    new_words, old_words = page_words()
    assert stored(new_words) == (
        ["agree"],
        "Invented.",
        [{"label": "placeholder", "act": "term"}, *TERM_BUTTONS],
        None,
    )
    assert stored(old_words) == (
        ["agree"],
        "Invented two.",
        [{"label": "other", "act": "term"}, *TERM_BUTTONS],
        None,
    )
    assert [r["definition"] for r in rows("SELECT definition FROM glossary_terms "
                                          "ORDER BY id")] == [  # fmt: skip
        "Invented.",
        "Invented two.",
    ]


def test_the_topic_pages_form_sent_unchanged_is_a_plain_agree(world):
    # Item 83 (b): "保存并同意" sends term, definition and aliases, all
    # prefilled; nothing changed is the plain agree, with no quote.
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.",
                               aliases=["old name", "older"], by=AGENT)  # fmt: skip
    response = old_agree(
        world,
        term["id"],
        {
            "shown": term_card(term),
            "term": "placeholder",
            "definition": "Invented.",
            "aliases": ["old name", "older"],
        },
    )
    assert response.status_code == 200, response.text
    (words,) = page_words()
    assert stored(words) == (
        ["agree"],
        "Invented.",
        [{"label": "placeholder", "act": "term"}, *TERM_BUTTONS],
        None,
    )


def test_a_term_or_aliases_typed_on_the_topic_page_are_the_users_words(world):
    # Item 83 (b): only the fields changed count as typed; a changed term
    # and aliases are stored in `shown` as typed, the changes still apply.
    with world.store() as s:
        first = ms.propose_term(s, term="placeholder", definition="Invented.",
                                aliases=["old name"], by=AGENT)  # fmt: skip
        second = ms.propose_term(s, term="other", definition="Invented two.",
                                 by=AGENT)  # fmt: skip
    renamed = old_agree(
        world,
        first["id"],
        {
            "shown": term_card(first),
            "term": "renamed placeholder",
            "definition": "Invented.",
            "aliases": ["old name", "typed alias"],
        },
    )
    assert renamed.status_code == 200, renamed.text
    typed = "The user's own definition two."
    defined = old_agree(
        world,
        second["id"],
        {
            "shown": term_card(second),
            "term": "other",
            "definition": typed,
            "aliases": ["alias-typed"],
        },
    )
    assert defined.status_code == 200, defined.text
    first_words, second_words = page_words()
    assert stored(first_words) == (
        ["edit-agree"],
        "placeholder — Invented.",
        [
            {"label": "placeholder", "act": "term"},
            *TERM_BUTTONS,
            {"label": "term", "act": "typed", "text": "renamed placeholder"},
            {"label": "aliases", "act": "typed", "text": "old name, typed alias"},
        ],
        None,
    )
    assert stored(second_words) == (
        ["edit-agree"],
        "other — Invented two.",
        [
            {"label": "other", "act": "term"},
            *TERM_BUTTONS,
            {"label": "aliases", "act": "typed", "text": "alias-typed"},
        ],
        typed,
    )
    terms = rows("SELECT term, definition, aliases_json FROM glossary_terms "
                 "ORDER BY id")  # fmt: skip
    assert [(t["term"], t["definition"], json.loads(t["aliases_json"]))
            for t in terms] == [  # fmt: skip
        ("renamed placeholder", "Invented.", ["old name", "typed alias"]),
        ("other", typed, ["alias-typed"]),
    ]


def test_a_definition_typed_on_the_topic_page_takes_no_sentence_with_it(world):
    # Item 83 (c): a changed definition with `words` is refused, nothing
    # written; with the definition unchanged the sentence is the quote.
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    before = tally()
    both = old_agree(
        world,
        term["id"],
        {
            "shown": term_card(term),
            "term": "placeholder",
            "definition": "Typed placeholder definition.",
            "aliases": [],
            "words": "A sentence typed too.",
        },
    )
    assert both.status_code == 422, both.text
    assert both.json()["error"]["code"] == "USAGE_BAD_OPTION"
    assert tally() == before
    agreed = old_agree(
        world,
        term["id"],
        {
            "shown": term_card(term),
            "definition": "Invented.",
            "words": "A sentence typed too.",
        },
    )
    assert agreed.status_code == 200, agreed.text
    (words,) = page_words()
    assert (stored(words)[0], words["quote"]) == (["agree"], "A sentence typed too.")


def test_a_definition_sent_to_retire_or_reject_a_term_is_refused(world):
    # Item 83 (d): on the methodology page's retire and the topic page's
    # reject and retire.
    with world.store() as s:
        proposed = ms.propose_term(s, term="placeholder", definition="Invented.",
                                   by=AGENT)  # fmt: skip
        agreed = ms.propose_term(s, term="other", definition="Invented two.",
                                 by=said())  # fmt: skip
    row = next(t for t in world.page()["glossary"] if t["id"] == proposed["id"])
    shown = {k: row[k] for k in ("version", "status", "term", "definition")}
    before = tally()
    page = world.post(
        f"/glossary/{proposed['id']}/retire",
        {"shown": shown, "definition": "New placeholder."},
    )
    assert page.status_code == 422, page.text
    assert page.json()["error"]["code"] == "USAGE_BAD_OPTION"
    for verb, term in (("reject", proposed), ("retire", agreed)):
        old = world.client.post(
            f"{P}/glossary/{term['id']}/{verb}",
            headers=world.headers,
            json={"expectedVersion": term["version"], "definition": "New."},
        )
        assert old.status_code == 422, (verb, old.text)
        assert old.json()["error"]["code"] == "USAGE_BAD_OPTION"
    assert tally() == before


def test_the_topic_pages_ruling_texts_carry_merged_into(world):
    # Item 83 (e): as on the methodology page's cards.
    olds, new = merge(world)
    cards = world.page()
    texts = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]["raised"][
        "rulingTexts"
    ]
    pending = {
        ruling_card(cards, r)["pending"]["textId"]: ruling_card(cards, r)["pending"]
        for r in (*olds, new)
    }
    assert {t["textId"] for t in texts} >= set(pending)
    for text in texts:
        if text["textId"] in pending:
            assert text["mergedInto"] == pending[text["textId"]]["mergedInto"]
        else:
            assert text["mergedInto"] is None
    assert {t["ruling"]: t["mergedInto"] for t in texts
            if t["textId"] in pending} == {olds[0]: new, olds[1]: new,
                                           new: None}  # fmt: skip


def test_records_raised_in_a_document_or_an_annotation_of_the_topic(world):
    # Item 78: `raised-in` a document or an annotation of the topic, and a
    # Ruling text proposed in a document of it.
    run("doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "alpha",
        "--title", "Alpha", "--from",
        str(world.note("alpha.md", authored("Alpha", "x."))),
        *CLI_AGENT, "--apply")  # fmt: skip
    (doc,) = rows("SELECT doc_id FROM discussion_docs")
    note = world.note()
    with world.store() as s:
        (version,) = s.conn.execute(
            "SELECT sha256 FROM doc_versions WHERE doc_id=? "
            "ORDER BY version_seq DESC LIMIT 1",
            (doc["doc_id"],),
        ).fetchone()
        ann = s.add_annotation(doc["doc_id"], expected_version=version,
                               body="Invented.", anchor={"quote": "x."})  # fmt: skip
        ann_id = ann["id"] if isinstance(ann, dict) else ann
        risk = ms.add_risk(s, statement="Placeholder risk.", fallback="F.", by=AGENT)
        ms.add_link(s, risk, "raised-in", ann_id, by=AGENT)
        fnd = ms.add_finding(
            s,
            statement="Placeholder statement.",
            grade="toy",
            by=AGENT,
            raised_in=[doc["doc_id"]],
            sources=[{"kind": "markdown", "target": str(note)}],
        )
        rul = ms.propose_ruling(s, set_key="subject", title="Placeholder ruling",
                                body="Placeholder ruling text.",
                                proposed_in=doc["doc_id"], by=AGENT)  # fmt: skip
    raised = world.client.get(f"{P}/topics/{TOPIC}").json()["data"]["raised"]
    assert [(r["id"], r["raisedIn"]) for r in raised["risks"]] == [(risk, [ann_id])]
    assert [(f["id"], f["raisedIn"]) for f in raised["findings"]] == [
        (fnd, [doc["doc_id"]])
    ]
    assert [(t["ruling"], t["proposedIn"]) for t in raised["rulingTexts"]] == [
        (rul, doc["doc_id"])
    ]


def test_a_definition_differing_only_in_line_ends_is_not_typed(world):
    # Item 84 (a): line ends are compared as `\n`; nothing is stored as typed
    # and the stored definition is not rewritten.
    crlf = "Line one.\r\nLine two."
    with world.store() as s:
        first = ms.propose_term(s, term="placeholder", definition=crlf, by=AGENT)
        second = ms.propose_term(s, term="other", definition=crlf, by=AGENT)
    row = {t["id"]: t for t in world.page()["glossary"]}[first["id"]]
    shown = {k: row[k] for k in ("version", "status", "term", "definition")}
    sql = "SELECT id, definition FROM glossary_terms"
    before = {r["id"]: r["definition"] for r in rows(sql)}
    agreed = world.post(
        f"/glossary/{first['id']}/agree",
        {"shown": shown, "definition": "Line one.\nLine two."},
    )
    assert agreed.status_code == 200, agreed.text
    old = old_agree(
        world,
        second["id"],
        {
            "shown": term_card(second),
            "term": "other",
            "definition": "Line one.\nLine two.",
            "aliases": [],
        },
    )
    assert old.status_code == 200, old.text
    for words in page_words():
        selected, _, _, quote = stored(words)
        assert (selected, quote) == (["agree"], None)
    assert {r["id"]: r["definition"] for r in rows(sql)} == before


def test_aliases_equal_to_the_stored_ones_are_not_typed(world):
    # Item 84 (b): the old endpoint counts `aliases` as changed only when the
    # set differs from the stored one.
    with world.store() as s:
        plain = ms.propose_term(s, term="placeholder", definition="Invented.",
                                aliases=["old name", "second"], by=AGENT)  # fmt: skip
        comma = ms.propose_term(s, term="other", definition="Invented two.",
                                aliases=["alpha, beta"], by=AGENT)  # fmt: skip
    for term, aliases in ((plain, ["old name", "second"]), (comma, ["alpha, beta"])):
        response = old_agree(
            world,
            term["id"],
            {
                "shown": term_card(term),
                "term": term["term"],
                "definition": term["definition"],
                "aliases": aliases,
            },
        )
        assert response.status_code == 200, response.text
    for words in page_words():
        selected, _, _, quote = stored(words)
        assert (selected, quote) == (["agree"], None)
    terms = rows("SELECT aliases_json FROM glossary_terms ORDER BY id")
    assert [json.loads(t["aliases_json"]) for t in terms] == [
        ["old name", "second"],
        ["alpha, beta"],
    ]


# ---- the topic page's glossary Agree, Reject and Retire (one row of words each) ----


def test_topic_page_glossary_reject_and_retire_write_the_users_page_click(world):
    """The topic page's Agree, Reject (a proposed term) and Retire (an agreed
    one, here a term of the topic) are the user's acts as on the methodology
    page: one `user_words(kind='page')` row each, carried by the term's
    record event; a stale card or a card that sent nothing writes nothing."""
    from expnote.research import glossary

    with world.store() as s:
        proposed = ms.propose_term(
            s, term="placeholder", definition="Invented.", by=AGENT
        )
        with s.transaction():
            local = glossary.propose(
                s, topic=TOPIC, term="local placeholder", definition="Invented two."
            )
    agreed = world.client.post(
        f"{P}/glossary/{local['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(local)},
    )
    assert agreed.status_code == 200, agreed.text

    def shown(term_id):
        (row,) = rows("SELECT * FROM glossary_terms WHERE id=?", term_id)
        return {k: row[k] for k in ("version", "status", "term", "definition")}

    def post(verb, term_id, body):
        return world.client.post(
            f"{P}/glossary/{term_id}/{verb}", headers=world.headers, json=body
        )

    before = tally()
    stale = {**shown(proposed["id"]), "version": proposed["version"] + 1}
    for verb, body, code, error in (
        ("reject", {"expectedVersion": proposed["version"]}, 422,
         "PAGE_SHOWN_REQUIRED"),
        ("reject", {"shown": stale}, 409, "PAGE_STALE"),
        ("agree", {"expectedVersion": proposed["version"]}, 422,
         "PAGE_SHOWN_REQUIRED"),
        ("agree", {"shown": stale}, 409, "PAGE_STALE"),
        ("agree", {"shown": stale, "definition": "Typed."}, 409, "PAGE_STALE"),
    ):  # fmt: skip
        refused = post(verb, proposed["id"], body)
        assert refused.status_code == code, refused.text
        assert refused.json()["error"]["code"] == error
    # Reject acts on a proposed term only, retire on an agreed one.
    wrong = post("retire", proposed["id"], {"shown": shown(proposed["id"])})
    assert wrong.status_code == 409, wrong.text
    assert tally() == before

    rejected = post("reject", proposed["id"], {"shown": shown(proposed["id"])})
    assert rejected.status_code == 200, rejected.text
    retired = post(
        "retire", local["id"], {"shown": shown(local["id"]), "reason": "Unused."}
    )
    assert retired.status_code == 200, retired.text
    _agree, reject_words, retire_words = page_words()
    assert stored(reject_words) == (
        ["reject"],
        "Invented.",
        [
            {"label": "placeholder", "act": "term"},
            {"label": "agree", "act": "agree"},
            {"label": "edit-agree", "act": "edit-agree"},
            {"label": "reject", "act": "reject"},
        ],
        None,
    )
    assert stored(retire_words) == (
        ["retire"],
        "Invented two.",
        [
            {"label": "local placeholder", "act": "term"},
            {"label": "retire", "act": "retire"},
        ],
        None,
    )
    assert retire_words["topic_id"] == TOPIC
    assert rejected.json()["data"]["words"][0]["wordsId"] == reject_words["words_id"]
    for term_id, action, words in (
        (proposed["id"], "reject", reject_words),
        (local["id"], "retire", retire_words),
    ):
        event = rows("SELECT * FROM record_events WHERE rec_id=?", term_id)[-1]
        assert (event["action"], event["words_id"]) == (action, words["words_id"])
        (term,) = rows("SELECT status FROM glossary_terms WHERE id=?", term_id)
        assert term["status"] == "retired"
    (term,) = rows("SELECT retired_reason FROM glossary_terms WHERE id=?", local["id"])
    assert term["retired_reason"] == "Unused."


# ---- the page's fixes: typed aliases, source size, one "adopted", raised-in ----


def test_typed_aliases_are_stored_as_typed(world):
    # The page sends the text as typed (`aliasesText`) beside the parsed list;
    # the typed item holds exactly that text.
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    typed = "  alias one；alias two,  third ,, "
    before = tally()
    refused = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(term), "aliases": ["x"], "aliasesText": ["x"]},
    )
    assert refused.status_code == 422, refused.text
    assert tally() == before
    response = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={
            "shown": term_card(term),
            "aliases": ["alias one", "alias two", "third"],
            "aliasesText": typed,
        },
    )
    assert response.status_code == 200, response.text
    (words,) = page_words()
    _, _, options, quote = stored(words)
    assert quote is None
    assert {"label": "aliases", "act": "typed", "text": typed} in options
    (row,) = rows("SELECT aliases_json FROM glossary_terms")
    assert json.loads(row["aliases_json"]) == ["alias one", "alias two", "third"]


def test_typed_aliases_without_the_text_keep_the_joined_list(world):
    with world.store() as s:
        term = ms.propose_term(s, term="placeholder", definition="Invented.", by=AGENT)
    response = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(term), "aliases": ["alias one", "alias two"]},
    )
    assert response.status_code == 200, response.text
    (words,) = page_words()
    assert {"label": "aliases", "act": "typed", "text": "alias one, alias two"} in (
        stored(words)[2]
    )


def test_unchanged_aliases_text_stores_nothing_typed(world):
    with world.store() as s:
        term = ms.propose_term(
            s, term="placeholder", definition="Invented.", aliases=["alpha"], by=AGENT
        )
    response = world.client.post(
        f"{P}/glossary/{term['id']}/agree",
        headers=world.headers,
        json={"shown": term_card(term), "aliases": ["alpha"], "aliasesText": " alpha "},
    )
    assert response.status_code == 200, response.text
    (words,) = page_words()
    assert not [o for o in stored(words)[2] if o.get("act") == "typed"]


def test_a_markdown_source_over_the_limit_is_refused(world, monkeypatch):
    from expnote.research import discuss_web

    note = world.note("big.md", "# Big\n\n" + "x" * 64 + "\n")
    with world.store() as s:
        rec = ms.add_risk(s, statement="Placeholder risk.", fallback="F.", by=AGENT)
        ref = ms.add_source(s, rec, by=AGENT, kind="markdown", target=str(note))
    url = f"{M}/sources/{ref['ref_id']}/view"
    assert world.client.get(url).status_code == 200
    monkeypatch.setattr(discuss_web, "MARKDOWN_SOURCE_LIMIT", 32)
    refused = world.client.get(url)
    assert refused.status_code == 422, refused.text
    error = refused.json()["error"]
    assert error["code"] == "SOURCE_TOO_LARGE"
    assert error["details"]["limit"] == 32 and error["details"]["size"] > 32
    # A file that grows after the stat is refused by the size read.
    monkeypatch.setattr(discuss_web, "MARKDOWN_SOURCE_LIMIT", 2 * 1024 * 1024)
    note.write_text("# Big\n\n" + "x" * (2 * 1024 * 1024 + 1), encoding="utf-8")
    assert world.client.get(url).json()["error"]["code"] == "SOURCE_TOO_LARGE"


def test_the_page_and_the_map_read_adopted_from_one_place(world):
    from expnote.research import methodology_adopt as adopt

    assert world.page()["adopted"] is False
    base = M + "/map"
    assert world.client.get(base).json()["data"]["archive"] is None
    # Only the adoptions row: the page and the map agree with `adopt.adopted`.
    with world.store() as s:
        s.conn.execute(
            "INSERT INTO adoptions(topics_json, backup_dir, counts_json, at) "
            "VALUES('[]', 'none', '{}', '2026-01-01T00:00:00')"
        )
        s.conn.commit()
        assert adopt.adopted(s) is True
        assert s.meta_get("methodology_adopted_at") is None
    assert world.page()["adopted"] is True
    data = world.client.get(base).json()["data"]
    assert data["adopted"] is True
    assert set(data["archive"]) == {"topics", "roadmap"}


def test_a_questions_payload_lists_where_it_was_raised(world):
    run("doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "alpha",
        "--title", "Alpha", "--from",
        str(world.note("alpha.md", authored("Alpha", "x."))),
        *CLI_AGENT, "--apply")  # fmt: skip
    (doc,) = rows("SELECT doc_id FROM discussion_docs")
    with world.store() as s:
        qst = ms.new_question(s, text="Placeholder question?", by=AGENT,
                              raised_in=[TOPIC, doc["doc_id"]])  # fmt: skip
    shown = world.client.get(f"{M}/records/{qst}").json()["data"]["record"]
    assert shown["raisedIn"] == [TOPIC, doc["doc_id"]]


def test_page_errors_carry_additive_ui_metadata():
    # The Web UI localizes a shown error from `ui` metadata; the code, message,
    # remediation, details and exit code are exactly as before (additive only).
    from expnote.research.discuss_web import _sent_shown, _text_field, check_shown

    with pytest.raises(Exception) as stale:
        check_shown({"a": 1}, {"a": 2}, "the card")
    error = stale.value
    assert error.code == "PAGE_STALE"
    assert error.message == "the card changed since the page was loaded"
    assert error.remediation == "reload the page and act again"
    assert error.details == {"shown": {"a": 1}, "current": {"a": 2}}
    assert error.ui == {
        "message": {
            "key": "meth.error.pageStale.message",
            "params": {"what": "the card"},
        },
        "remediation": {
            "key": "meth.error.pageStale.remediation",
            "params": {"what": "the card"},
        },
    }
    with pytest.raises(Exception) as missing_shown:
        _sent_shown({})
    assert missing_shown.value.code == "PAGE_SHOWN_REQUIRED"
    assert missing_shown.value.ui["message"] == {
        "key": "meth.error.pageShownRequired.message",
        "params": {"key": "shown"},
    }
    with pytest.raises(Exception) as missing_field:
        _text_field({}, "option", required=True)
    assert missing_field.value.code == "USAGE_MISSING_OPTION"
    assert missing_field.value.ui["message"]["params"] == {"key": "option"}

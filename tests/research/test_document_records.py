"""Methodology Decisions and Questions in a document: the document route's
payload, the one rule that matches a section anchor to a heading, the source
link that scrolls to it, `--doc/--section` on the creating commands, the
`METHOD.DECISION_DOC_NO_SECTION` check and the export's source lines.

All content is invented placeholder text (a project about widget calibration).
"""

import json

import pytest
from fastapi.testclient import TestClient
from writekit import invoke, registered_vault

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore
from expnote.research.checks import methodology_warnings
from expnote.research.render import locate_anchor, section_headings
from expnote.research.web_routes import create_research_app

TOPIC = "20261209_widgets"
AGENT = "agent:model-x"
OPTIONS = [("a", "Calibrate daily"), ("b", "Calibrate weekly")]
P = "/api/research/projects/mockid/discussions"
M = "/api/research/projects/mockid/methodology"

V1 = """# Widget calibration

> - Model: model-x
> - Dispatcher: main
> - Date: 2026-12-09
> - Status: draft

## 1. Setup

Widgets are placed on the bench. The zeta rule applies.

```
# not a heading
```

#### 1.2.3 Probe `gain` and *drift*

Probe text.

## Loss $L_{a}$ terms

Formula text.

### 方法说明

CJK text.
"""
V2 = V1 + "\n## 5. Appendix\n\nExtra.\n"


def run(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def write_agent(*args, code=0):
    return run(*args, "--agent", "model-x", "--apply", code=code)


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        self.tmp = tmp_path
        run("topic", "new", TOPIC, "--title", "Widget topic", "--apply")
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.doc = self.new_doc("alpha", V1)

    def file(self, name, text):
        path = self.tmp / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def new_doc(self, slug, text):
        before = {r["doc_id"] for r in self.rows("SELECT doc_id FROM discussion_docs")}
        write_agent(
            "doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", slug,
            "--title", slug.title(), "--from", self.file(f"{slug}.md", text),
        )  # fmt: skip
        (new,) = {
            r["doc_id"] for r in self.rows("SELECT doc_id FROM discussion_docs")
        } - before
        return new

    def revise(self, doc, text):
        write_agent("doc", "publish", "--new-version",
                    doc, "--from", self.file("next.md", text))

    def rows(self, sql, *params):
        with AnnotationStore.open("mockid") as store:
            return [dict(r) for r in store.conn.execute(sql, params)]

    def store(self):
        return AnnotationStore.open("mockid")

    def decision(self, *extra, title="Placeholder decision"):
        data = write_agent(
            "decision", "new", "--title", title, "--question", "Which cadence?",
            "--option", "a=Calibrate daily", "--option", "b=Calibrate weekly",
            *extra,
        )  # fmt: skip
        return data["data"]["decision"]["id"]

    def question(self, *extra):
        data = write_agent("question", "new", "--text", "Is the bench level?", *extra)
        return data["data"]["question"]["id"]

    def payload(self, doc=None, **params):
        response = self.client.get(f"{P}/docs/{doc or self.doc}", params=params)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def records(self, doc=None, **params):
        return {r["id"]: r for r in self.payload(doc, **params)["records"]}


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# ---- one rule for matching an anchor to a heading ----


def test_section_headings_follow_the_rendered_page():
    names = [h["name"] for h in section_headings(V1)]
    assert names == [
        "Widget calibration",
        "1. Setup",
        "1.2.3 Probe gain and drift",
        "Loss L_{a} terms",
        "方法说明",
    ]
    assert [h["level"] for h in section_headings(V1)] == [1, 2, 4, 2, 3]


@pytest.mark.parametrize(
    ("anchor", "index"),
    [
        ("§1", 1),  # a number matches the heading that starts with it
        ("§1. Setup", 1),
        ("§setup", 1),  # a title, any case
        ("§1.2.3", 2),  # an h4 heading
        ("§probe gain and drift", 2),  # inline code and emphasis are plain text
        ("§Probe `gain`", 2),  # marks in the anchor do not matter either
        ("§Loss $L_{a}$ terms", 3),  # math
        ("§方法", 4),  # CJK
        ("§ 方法说明", 4),
        ("§Widget", 0),
    ],
)
def test_a_section_anchor_names_one_heading(anchor, index):
    assert locate_anchor(V1, anchor) == {"found": True, "index": index}


def test_an_anchor_that_names_no_heading_is_not_found():
    for anchor in ("§nowhere", "§", "§# not a heading", "", "§6"):
        assert locate_anchor(V1, anchor) == {"found": False, "index": None}


def test_an_exact_heading_beats_one_that_only_holds_the_words():
    text = "# T\n\n## Setup notes\n\n## Setup\n\n## 1 Setup later\n"
    assert locate_anchor(text, "§setup")["index"] == 2


def test_quoted_words_place_at_the_section_that_holds_them():
    assert locate_anchor(V1, '"zeta  rule"') == {"found": True, "index": 1}
    assert locate_anchor(V1, '"CJK text"') == {"found": True, "index": 4}
    assert locate_anchor(V1, '"not in the text"') == {"found": False, "index": None}
    # Before the first heading: found, placed nowhere.
    assert locate_anchor("Intro words.\n\n# T\n", '"intro words"') == {
        "found": True,
        "index": None,
    }


# ---- the document route's payload ----


def test_open_decision_at_its_section(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1.2.3")
    rec = world.records()[dsn]
    assert (rec["kind"], rec["status"], rec["index"], rec["found"]) == (
        "decision", "open", 2, True,
    )  # fmt: skip
    assert rec["anchor"] == "§1.2.3" and rec["citedVersion"] == 1
    assert rec["record"]["id"] == dsn and rec["record"]["version"] == 1
    assert [o["label"] for o in rec["record"]["options"]] == ["a", "b"]
    (source,) = rec["record"]["sources"]
    assert source["kind"] == "document" and source["target"] == world.doc


def test_cited_later_and_earlier_versions(world):
    world.revise(world.doc, V2)
    dsn = world.decision("--doc", world.doc, "--section", "§1", "--doc-version", "1")
    late = world.decision("--doc", world.doc, "--section", "§5. Appendix")
    # The default version is the current one (2).
    assert world.records()[late]["citedVersion"] == 2
    # Version 1 cited: shown on version 1 and later; version 2 cited: not on version 1.
    assert set(world.records(version=1)) == {dsn}
    assert set(world.records(version=2)) == {dsn, late}
    # On the later version the section is looked up in that version's text.
    assert world.records(version=2)[dsn]["index"] == 1


def test_anchor_not_found_in_the_shown_version(world):
    world.revise(world.doc, V2)
    dsn = world.decision(
        "--doc", world.doc, "--section", "§1.2.3", "--doc-version", "1"
    )
    # The next version drops the heading.
    world.revise(world.doc, V2.replace("#### 1.2.3 Probe `gain` and *drift*", "Probe"))
    rec = world.records()[dsn]
    assert (rec["found"], rec["index"]) == (False, None)
    assert world.records(version=1)[dsn]["found"] is True


def test_source_without_an_anchor_has_no_section(world):
    dsn = world.decision("--doc", world.doc)
    rec = world.records()[dsn]
    assert (rec["anchor"], rec["found"], rec["index"]) == ("", False, None)


def test_decided_under_review_and_removed_sources(world):
    decided = world.decision("--doc", world.doc, "--section", "§1")
    review = world.decision("--doc", world.doc, "--section", "§1")
    open_ = world.decision("--doc", world.doc, "--section", "§1")
    gone = world.decision("--doc", world.doc, "--section", "§1")
    with world.store() as s:
        for rec in (decided, review):
            ms.answer_decision(s, rec, "a", by=ms.quoted("Daily.", relayed_by=AGENT))
        fnd = ms.add_finding(
            s, statement="Drift seen.", grade="toy", by=AGENT, contradicts=[review],
            sources=[{"kind": "document", "target": world.doc, "version_seq": 1}],
        )  # fmt: skip
        ms.flag_decision(s, review, reason="Look again.", by=AGENT, source=fnd)
    (ref,) = [
        r["ref_id"]
        for r in world.rows("SELECT ref_id FROM source_refs WHERE rec_id=?", gone)
    ]
    write_agent("source", "remove", str(ref), "--reason", "Not cited.")
    records = world.records()
    assert set(records) == {decided, review, open_}
    assert records[decided]["status"] == "decided"
    assert records[decided]["record"]["chosen"]["label"] == "a"
    assert records[review]["status"] == "review"
    assert records[open_]["status"] == "open"


def test_questions_open_and_answered(world):
    open_q = world.question("--doc", world.doc, "--section", '"zeta rule"')
    answered = world.question("--doc", world.doc, "--section", "§1")
    other = world.question()
    assert other not in world.records()
    with world.store() as s:
        fnd = ms.add_finding(
            s, statement="Bench is level.", grade="toy", by=AGENT, supports=[answered],
            sources=[{"kind": "document", "target": world.doc, "version_seq": 1}],
        )  # fmt: skip
        ms.answer_question(s, answered, answer="Yes, level.", by=AGENT)
    records = world.records()
    assert records[open_q]["kind"] == "question" and records[open_q]["index"] == 1
    assert records[answered]["status"] == "answered"
    assert records[answered]["record"]["answer"] == "Yes, level."
    assert fnd


def test_card_answers_through_the_methodology_endpoint(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1")
    rec = world.records()[dsn]["record"]
    app = world.client.app
    answered = world.client.post(
        f"{M}/decisions/{dsn}/answer",
        headers={"X-Expnote-Token": app.state.research.write_token},
        json={
            "option": "b",
            "shown": {
                "version": rec["version"], "status": rec["status"],
                "question": rec["question"], "chosen": None,
                "options": [
                    {"label": o["label"], "text": o["text"]} for o in rec["options"]
                ],
                "willSupersede": rec["willSupersede"],
            },
        },
    )  # fmt: skip
    assert answered.status_code == 200, answered.text
    after = world.records()[dsn]
    assert after["status"] == "decided" and after["record"]["chosen"]["label"] == "b"


def test_old_decision_cards_carry_the_resolved_position(world):
    payload = world.payload()
    assert payload["decisions"] == []
    assert payload["sectionTarget"] is None


# ---- ?section= and the source link ----


def test_section_parameter_resolves_every_heading_depth(world):
    for section, index in (("1.2.3", 2), ("Setup", 1), ("§Loss", 3), ("方法", 4)):
        target = world.payload(section=section)["sectionTarget"]
        assert (target["found"], target["index"]) == (True, index), section
    quoted = world.payload(section='"zeta rule"')["sectionTarget"]
    assert quoted["index"] == 1
    assert world.payload(section="absent")["sectionTarget"]["found"] is False


def test_source_link_opens_the_document_at_the_section(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1.2.3")
    (source,) = run("source", "list", dsn)["data"]["sources"]
    assert source["url"] == (
        f"#/p/mockid/methodology/doc/{world.doc}?v=1&section=%C2%A71.2.3&rec={dsn}"
    )
    plain = world.decision("--doc", world.doc)
    (bare,) = run("source", "list", plain)["data"]["sources"]
    assert bare["url"] == f"#/p/mockid/methodology/doc/{world.doc}?v=1"
    quoted = world.question("--doc", world.doc, "--section", '"zeta rule"')
    (qs,) = run("source", "list", quoted)["data"]["sources"]
    assert "section=%22zeta%20rule%22" in qs["url"]


# ---- --doc / --section / --doc-version ----


def test_decision_new_with_a_document_reference(world):
    dsn = world.decision("--doc", world.doc, "--section", "§Setup")
    (ref,) = world.rows("SELECT * FROM source_refs WHERE rec_id=?", dsn)
    assert (ref["kind"], ref["target"], ref["version_seq"], ref["anchor"]) == (
        "document", world.doc, 1, "§Setup",
    )  # fmt: skip
    world.revise(world.doc, V2)
    old = world.decision("--doc", world.doc, "--doc-version", "1")
    (ref,) = world.rows(
        "SELECT version_seq, anchor FROM source_refs WHERE rec_id=?", old
    )
    assert (ref["version_seq"], ref["anchor"]) == (1, "")


def test_an_anchor_not_found_is_refused_and_nothing_is_written(world):
    before = world.rows("SELECT COUNT(*) AS n FROM records")[0]["n"]
    refused = write_agent(
        "decision", "new", "--title", "T", "--question", "Q?",
        "--option", "a=A", "--option", "b=B",
        "--doc", world.doc, "--section", "§Nowhere", code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "SOURCE_ANCHOR_MISSING"
    refused = write_agent(
        "question", "new", "--text", "Q?", "--doc", world.doc, "--section", '"absent"',
        code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "SOURCE_ANCHOR_MISSING"
    assert world.rows("SELECT COUNT(*) AS n FROM records")[0]["n"] == before
    assert world.rows("SELECT COUNT(*) AS n FROM source_refs")[0]["n"] == 0


def test_doc_options_need_a_document_and_a_real_one(world):
    for extra in (["--section", "§1"], ["--doc-version", "1"]):
        data = write_agent(
            "decision", "new", "--title", "T", "--question", "Q?",
            "--option", "a=A", "--option", "b=B", *extra, code=2,
        )  # fmt: skip
        assert data["error"]["code"] == "USAGE_BAD_OPTION"
    missing = write_agent(
        "question", "new", "--text", "Q?", "--doc", "DOC-9999", code=3
    )
    assert missing["error"]["code"] == "SOURCE_MISSING"
    wrong_version = write_agent(
        "question", "new", "--text", "Q?", "--doc", world.doc, "--doc-version", "9",
        code=3,
    )  # fmt: skip
    assert wrong_version["error"]["code"] == "SOURCE_MISSING"


def test_without_apply_nothing_is_created(world):
    data = run(
        "decision", "new", "--title", "T", "--question", "Q?",
        "--option", "a=A", "--option", "b=B", "--doc", world.doc,
        "--section", "§1", "--agent", "model-x", code=4,
    )  # fmt: skip
    assert data["data"]["applied"] is False
    # A dry run also refuses an anchor the document does not hold.
    refused = run(
        "question", "new", "--text", "Q?", "--doc", world.doc, "--section", "§Nowhere",
        "--agent", "model-x", code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "SOURCE_ANCHOR_MISSING"
    assert world.rows("SELECT COUNT(*) AS n FROM source_refs")[0]["n"] == 0
    assert world.rows("SELECT COUNT(*) AS n FROM method_decisions")[0]["n"] == 0


def test_respond_creates_a_record_with_its_document_reference(world):
    from expnote.research import respond_methodology as respond

    respond.check_shapes(
        {
            "records": [
                {"decision": {
                    "title": "T", "question": "Q?",
                    "options": [
                        {"label": "a", "text": "A"}, {"label": "b", "text": "B"},
                    ],
                    "doc": world.doc, "section": "§1", "doc_version": 1,
                }},
                {"question": {"text": "Q?", "doc": world.doc}},
            ]
        }
    )  # fmt: skip
    with pytest.raises(Exception, match="doc_version is"):
        respond.check_shapes(
            {
                "records": [
                    {"question": {"text": "Q?", "doc": "DOC-1", "doc_version": "1"}}
                ]
            }
        )


# ---- the check ----


def codes(world):
    with world.store() as store:
        from datetime import UTC, datetime

        return [
            (c, w)
            for lvl, c, w, _ in methodology_warnings(store.conn, datetime.now(UTC))
            if c == "METHOD.DECISION_DOC_NO_SECTION"
        ]


def test_check_flags_a_document_source_without_a_section(world):
    dsn = world.decision("--doc", world.doc)
    assert codes(world) == [("METHOD.DECISION_DOC_NO_SECTION", dsn)]
    result = run("check")
    assert any(
        f["code"] == "METHOD.DECISION_DOC_NO_SECTION" and f["where"] == dsn
        for f in result["data"]["findings"]
    )


def test_check_flags_raised_in_a_document_without_an_anchored_source(world):
    dsn = world.decision("--raised-in", world.doc)
    qst = world.question("--raised-in", world.doc)
    assert [w for _, w in codes(world)] == [dsn, qst]
    fixed = world.decision(
        "--raised-in", world.doc, "--doc", world.doc, "--section", "§1"
    )
    assert fixed not in [w for _, w in codes(world)]


def test_check_flags_an_anchor_the_current_version_lost(world):
    dsn = world.decision("--doc", world.doc, "--section", "§1.2.3")
    assert codes(world) == []
    world.revise(world.doc, V1.replace("1.2.3 Probe", "Probe"))
    assert codes(world) == [("METHOD.DECISION_DOC_NO_SECTION", dsn)]


def test_check_ignores_records_with_no_document_and_decided_ones(world):
    plain = world.decision()
    topic_only = world.decision("--topic", TOPIC)
    plain_q = world.question()
    decided = world.decision("--doc", world.doc)
    with world.store() as s:
        ms.answer_decision(s, decided, "a", by=ms.quoted("Daily.", relayed_by=AGENT))
    assert codes(world) == []
    assert plain and topic_only and plain_q


# ---- export ----


def test_export_prints_sources_of_decisions_questions_and_risks(world):
    from expnote.research import methodology_export as export

    dsn = world.decision("--doc", world.doc, "--section", "§1")
    qst = world.question("--doc", world.doc)
    plain = world.decision()
    with world.store() as store:
        text = export.render_methodology(store)
    section = text.split(f"#### {dsn}")[1].split("####")[0]
    assert f"- **Sources:** document {world.doc} v1 anchor §1 “Alpha”" in section
    question = text.split(f"#### {qst}")[1]
    assert f"- **Sources:** document {world.doc} v1 “Alpha”" in question
    assert "Sources" not in text.split(f"#### {plain}")[1].split("####")[0]


# ---- the page (run under Node on the real payload)


def test_the_document_page_places_and_answers_cards(world, tmp_path):
    import os
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not found")
    ids = {}
    ids["open"] = world.decision("--doc", world.doc, "--section", "§1.2.3")
    ids["review"] = world.decision("--doc", world.doc, "--section", "§setup")
    ids["decided"] = world.decision("--doc", world.doc, "--section", "§setup")
    ids["question"] = world.question("--doc", world.doc, "--section", '"zeta rule"')
    ids["bare"] = world.decision("--doc", world.doc)
    ids["gone"] = world.decision()
    with world.store() as s:
        ms.add_source(
            s, ids["gone"], by=AGENT, kind="document", target=world.doc,
            version_seq=1, anchor="§Gone",
        )  # fmt: skip
        ms.answer_decision(
            s, ids["decided"], "a", by=ms.quoted("Daily.", relayed_by=AGENT)
        )
        ms.answer_decision(
            s, ids["review"], "a", by=ms.quoted("Daily.", relayed_by=AGENT)
        )
        fnd = ms.add_finding(
            s, statement="Drift seen.", grade="toy", by=AGENT,
            contradicts=[ids["review"]],
            sources=[{"kind": "document", "target": world.doc, "version_seq": 1}],
        )  # fmt: skip
        ms.flag_decision(s, ids["review"], reason="Look again.", by=AGENT, source=fnd)
    payload = world.client.get(f"{P}/docs/{world.doc}").json()
    by_id = {r["id"]: r for r in payload["data"]["records"]}
    # Placed after a heading: (id, heading position), in the payload's order.
    ids["placed"] = [
        [ids["open"], 2], [ids["review"], 1], [ids["decided"], 1], [ids["question"], 1],
    ]  # fmt: skip
    ids["top"] = [ids["bare"], ids["gone"]]
    assert {i: by_id[i]["index"] for i, _ in ids["placed"]} == dict(ids["placed"])
    path = tmp_path / "doc.json"
    path.write_text(json.dumps({"document": payload, "ids": ids}))
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "document_records.mjs"],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            "PAGES_PAYLOAD": str(path),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout

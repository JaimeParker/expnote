"""A small plan walked through its pages: plan, execution page, evidence, result.

The templates have numbered headings, rule ids and links by page id, as a project
may write them; labels and observation are published with the evidence page.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from test_write_commands import confirm
from writekit import invoke
from writekit import run as _run

from expnote.research import templates, writes
from expnote.research.annotation_store import AnnotationStore
from expnote.research.carriers import SqliteCarrier
from expnote.research.decision_store import store_path
from expnote.research.errors import ResearchError
from expnote.research.plan_ids import page_id
from expnote.research.view import open_view
from expnote.research.web_routes import note_page
from expnote.research.workflow import identity

PID = "chain"
PLAN = "PLAN-001"
STAGE = "PLAN-001-S1"
RES = "RES-PLAN-001"
EV = "EV-PLAN-001-1"
AUDIT = "EV-PLAN-001-2"

DOC = (
    "<!-- template-doc:start -->\nHow to write this page: | a | b |\n"
    "<!-- template-doc:end -->\n"
)
AUTHOR = "- Model:\n- Date: {{date}}\n"
HEAD = "---\nschema: 3\ntype: %s\n%s\n---\n" + DOC + "\n" + AUTHOR + "\n# {{title}}\n"

TEMPLATES = {
    "plan": HEAD
    % (
        "plan",
        'id: "{{id}}"\ntitle: "{{title}}"\ncreated: "{{date}}"\n'
        'aliases: ["template--plan"]',
    )
    + """
## 1. Question

## 2. Scope

## 3. What to test

- **Q1**: is the score of method A above the baseline?

## 4. Read-out rules

### 4.1 Rules

| Rule | Question | Quantity and where it is read | Condition | Verdict wording |
|---|---|---|---|---|
| R1 | Q1 | final score, endpoint table | difference ≥ 2.0 | above / not above |

### 4.2 Figure labels

| Label column | Figure | Values | Used for |
|---|---|---|---|
| Trend | 1 | rising, flat, falling | Q1 |

## 5. Alternatives
""",
    "exec": HEAD
    % (
        "exec-plan",
        'id: "{{id}}"\nplan: "[[{{plan}}]]"\nstage: "{{stage}}"\n'
        'aliases: ["template--exec"]',
    )
    + """
Plan: [[{{plan_id}}]].

## 1. Setup

## 2. Materials and commands

## 3. {{rules_heading}}

The rules are those of [[{{plan_id}}]] §4; this section fixes how they are computed.

| Rule | Data source | Window and aggregation | Script |
|---|---|---|---|
| R1 | eval/score | mean of the last 5 evaluations | endpoint.py |

## 4. Risks
""",
    "ev": HEAD
    % (
        "evidence",
        'plan: "[[{{plan}}]]"\nexec_plan: ""\nquestion: ""\nfigures: []\nruns: []\n'
        'appendix: "[[{{appendix}}]]"\naliases: ["template--ev"]',
    )
    + """
Answers: Q1 (rule R1), see [[{{plan_id}}]].

## 1. Figures

## 2. Endpoint table

## 3. {{label_heading}}

| run | Trend | Stable |
|---|---|---|
|  |  |  |

## 4. {{observation_heading}}
""",
    "appendix": HEAD
    % (
        "evidence-appendix",
        'plan: "[[{{plan}}]]"\nparent: "[[{{ev}}]]"\nruns: []\n'
        "aliases:\n  - template--appendix",
    )
    + "\n## 1. Runs\n\n## 2. Tables\n",
    "res": HEAD
    % (
        "result",
        'id: "{{id}}"\nplan: "[[{{plan}}]]"\nevidence: []\ndecisions: []\n'
        'aliases: ["template--res"]',
    )
    + """
## 1. Summary

## 2. Execution and deviations

## 3. Verdicts by rule

| Rule | Condition | Observed | Verdict | Evidence |
|---|---|---|---|---|

## 4. Interpretation

## 5. Exploratory analysis

## 6. Scope and limits
""",
    "analysis": HEAD
    % (
        "research-analysis",
        'title: "{{title}}"\nresults: []\naliases: ["template--analysis"]',
    )
    + """
## 1. Question

## 2. Results compared

| Result | Plan | Status |
|---|---|---|
{{results_table}}
""",
}
NAMES = {
    'plan: "{id}--{title}"': 'plan: "{id}"',
    'exec: "exec--{pid} {title}"': 'exec: "{id}"',
    'ev: "EV--{pid} {title}"': 'ev: "{title}"',
    'res: "RES--{pid} {title}"': 'res: "{id}"',
}
ENDPOINT = (
    "| run | metric | final |\n|---|---|---|\n"
    "| method A | score | 12.0 |\n| baseline | score | 9.5 |"
)


def run(*args):
    return _run(*args, "--project", PID)


def ok(*args):
    response = run(*args, "--apply")
    assert response["_exit"] == 0, response
    return response["data"]


def refused(*args):
    response = run(*args, "--apply")
    assert response["_exit"] in (1, 5, 7), response
    return str(response)


def page(ident):
    """(stored text, its sha256) of a carried page."""
    with open_view(PID) as view:
        note = next(
            n for n in view.snapshot.notes if ident in (n.doc_id, n.stem, n.get("id"))
        )
        doc_id = note.doc_id
    with AnnotationStore.open(PID) as store:
        row = store.get("discussion_docs", doc_id)
        return SqliteCarrier(store).read(doc_id).decode(), row["current_sha256"]


def edit(ident, change):
    with open_view(PID) as view:
        doc_id = next(
            n.doc_id
            for n in view.snapshot.notes
            if ident in (n.doc_id, n.stem, n.get("id"))
        )
    text, sha = page(doc_id)
    with AnnotationStore.open(PID) as store, store.transaction():
        SqliteCarrier(store, actor="cli").write(
            doc_id, change(text).encode(), expected_sha256=sha, source="publish"
        )


def publish(tmp_path, command, ident, change):
    text, sha = page(ident)
    new = change(text)
    assert new != text
    candidate = tmp_path / "candidate.md"
    candidate.write_text(new, encoding="utf-8")
    ok(
        command, "publish", ident, "--from-file", candidate,
        "--expected-sha256", sha, "--new-version",
    )


def swap(*pairs):
    def change(text):
        for old, new in pairs:
            assert text.count(old) == 1, (old, text)
            text = text.replace(old, new)
        return text

    return change


def failures():
    response = run("check", "--plan", PLAN)
    found = [*response["data"]["findings"], *response["data"].get("newCodes", [])]
    return {f["code"] for f in found if f["level"] == "FAIL"}, {
        f["code"] for f in found if f["code"].startswith("PROSE")
    }


def workflow():
    """(state of every page, {evidence id: the id its state is kept under})."""
    with open_view(PID) as view:
        idents = {
            page_id(view, note): identity(PID, note)
            for note in view.snapshot.notes
            if note.type == "evidence" and note.doc_id  # not the template
        }
        return view.cache["workflow"], idents


@pytest.fixture
def project():
    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    with open_view(PID) as view:
        resolved = view.context.resolved
        folder = resolved.material_dir / "templates"
        profile = resolved.profile_note
        for kind, text in TEMPLATES.items():
            templates.preview(view, kind, "project", text)
    text = profile.read_text(encoding="utf-8")
    for old, new in NAMES.items():
        assert old in text, old
        text = text.replace(old, new)
    profile.write_text(text, encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    for kind, body in TEMPLATES.items():
        (folder / f"{kind}.md").write_text(body, encoding="utf-8")
    return PID


def decide(title, plan=PLAN):
    made = ok(
        "decision", "new", "--scope", "research", "--title", title, "--layer",
        "research", "--decided", title, "--reason", "Agreed", "--plans", plan,
    )["id"]  # fmt: skip
    return made


def test_plan_to_reviewed_result_with_a_return(project, tmp_path):
    ok("new", "plan", "--id", PLAN, "--title", "Method A vs baseline")
    text, _ = page(PLAN)
    assert "How to write" not in text and "aliases" not in text
    ok("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    decision = decide("Approve the plan; the agent fills the labels")
    contract = {
        "deliverables": [
            {
                "id": name, "question": f"Q{n}?", "files": [name],
                "criteria": f"PLAN-001 §4, R{n}", "review": "user",
            }
            for n, name in enumerate(("comparison", "audit"), 1)
        ]
    }  # fmt: skip
    spec = tmp_path / "workflow.json"
    spec.write_text(json.dumps(contract))
    ok("plan", "submit", PLAN, "--decision", decision, "--workflow", spec)
    assert confirm(decision)["_exit"] == 0

    assert (
        ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "Runs")["id"]
        == STAGE
    )
    ok("exec", "freeze", STAGE, "--self-approve", "--no-new-rules")
    spec.write_text(json.dumps({STAGE: {"deliverables": ["comparison", "audit"]}}))
    ok("plan", "checklist", PLAN, "--from-file", spec)
    ok("plan", "advance", PLAN, "--to", "running")
    ok("exec", "advance", STAGE, "--to", "running")

    # The figure page: labels and observation are published with the page.
    ok("new", "ev", "--plan", PLAN, "--exec", STAGE, "--title", "Scores of both runs")
    (tmp_path / "score.png").write_bytes(b"a figure")
    publish(
        tmp_path, "ev", EV,
        swap(
            ("figures: []", 'figures: ["score.png"]'),
            ("## 1. Figures\n", "## 1. Figures\n\n![[score.png]]\n"),
            ("## 2. Endpoint table\n", f"## 2. Endpoint table\n\n{ENDPOINT}\n"),
            ("|  |  |  |", "| method A | rising | yes |\n| baseline | flat | yes |"),
            ("## 4. Observation\n", "## 4. Observation\n\nMethod A keeps rising.\n"),
        ),
    )  # fmt: skip
    publish(
        tmp_path, "ev", EV + "-A",
        swap(("## 2. Tables\n", f"## 2. Tables\n\n{ENDPOINT}\n")),
    )  # fmt: skip
    assert "aliases: [\"Scores of both runs\"]" in page(EV)[0]
    # An audit: no figure and no label applies.
    ok("new", "ev", "--plan", PLAN, "--exec", STAGE, "--title", "Audit of the logs")
    publish(
        tmp_path, "ev", AUDIT,
        swap(("## 4. Observation\n", "## 4. Observation\n\nAll logs read.\n")),
    )  # fmt: skip
    assert failures()[0] >= {"EV.OBSERVATION_BEFORE_LABEL", "SCHEMA.MISSING_FIELD"}

    with open_view(PID) as view:
        material = view.context.resolved.material_dir / "evidence"
    material.mkdir(parents=True, exist_ok=True)
    for ident, name in ((EV, "comparison"), (AUDIT, "audit")):
        (material / f"{name}.json").write_text("{}")
        spec.write_text(json.dumps({name: {name: f"evidence/{name}.json"}}))
        ok("ev", "register", ident, "--exec", STAGE, "--from-file", spec)
    ok("exec", "advance", STAGE, "--to", "done")

    assert ok("new", "res", "--plan", PLAN, "--title", "Read-out")["id"] == RES
    publish(
        tmp_path, "res", RES,
        swap(
            # A page id also resolves in the YAML list.
            ("evidence: []", f'evidence: ["[[{EV}]]", "[[Audit of the logs]]"]'),
            ("## 1. Summary\n", "## 1. Summary\n\n- **Q1**: above (R1).\n"),
            (
                "|---|---|---|---|---|\n",
                "|---|---|---|---|---|\n"
                f"| R1 | difference ≥ 2.0 | 2.5 | above | [[{EV}]] |\n",
            ),
        ),
    )  # fmt: skip
    submit = ("res", "submit", RES, "--deviation-impact", "none")
    assert "FLOW.EVIDENCE_REVIEW" in refused(*submit)
    commit = ("ev", "label", "commit")
    ok(*commit, EV, "--authorization", decision)
    reason = "The page audits logs; it has no figure to read."
    na = (*commit, AUDIT, "--not-applicable", reason)
    assert "USER_ONLY" in refused(*na)
    ok(*na, "--authorization", decision)
    shown = run("ev", "label", "show", AUDIT)["data"]["ev"]
    assert shown["status"] == "label-na" and shown["labelNaReason"] == reason
    assert shown["title"] == "Audit of the logs"
    assert run(*na, "--authorization", decision, "--apply")["data"]["changes"] == []
    states, idents = workflow()
    assert all(states[i]["reviewedEvidenceRevision"] for i in idents.values())
    # Every page, filled and committed, passes; rule tables are not raw numbers.
    assert failures() == (set(), set())

    ok(*submit)
    first, idents = workflow()
    labels = first[RES]["resultSubmission"]["labels"]
    assert labels == {
        ident: first[ident]["reviewedEvidenceRevision"] for ident in idents.values()
    }
    review = ("res", "review", RES, "--authorization", "I read it", "--verdict")
    ok(*review, "return", "--remarks", "The baseline falls at the end.")

    # Revise the labels: publish, register again (it resets the page), commit.
    publish(
        tmp_path, "ev", EV,
        swap(("| baseline | flat | yes |", "| baseline | falling | no |")),
    )  # fmt: skip
    assert "FLOW.EVIDENCE_CHANGED" in refused(*submit)
    spec.write_text(
        json.dumps({"comparison": {"comparison": "evidence/comparison.json"}})
    )
    ok("ev", "register", EV, "--exec", STAGE, "--from-file", spec)
    assert "FLOW.EVIDENCE_REVIEW" in refused(*submit)
    ok(*commit, EV, "--authorization", decision)
    ok(*submit)
    second, _ = workflow()
    revised = second[RES]["resultSubmission"]["labels"]
    changed = {ident for ident in labels if labels[ident] != revised[ident]}
    assert changed == {idents[EV]}
    ok(*review, "pass")
    assert failures() == (set(), set())
    final, _ = workflow()
    assert final[RES]["reviewedResult"]["labels"] == revised
    ok("plan", "close", PLAN, "--reason", "Answered", "--authorization", "Close it")


def test_every_kind_drops_the_alias_of_its_template(project):
    from expnote.research.newnote import render_template, template_subs

    with open_view(PID) as view:
        for kind in TEMPLATES:
            subs = template_subs(view.context, "2026-01-02")
            text, _ = render_template(view, kind, subs)
            assert "aliases" not in text and "template--" not in text, kind


def register(tmp_path):
    with open_view(PID) as view:
        material = view.context.resolved.material_dir / "evidence"
    material.mkdir(parents=True, exist_ok=True)
    (material / "comparison.json").write_text("{}")
    spec = tmp_path / "outputs.json"
    spec.write_text(
        json.dumps({"comparison": {"comparison": "evidence/comparison.json"}})
    )
    ok("ev", "register", EV, "--exec", STAGE, "--from-file", spec)


CONTRACT = {
    "id": "comparison", "question": "Q1?", "files": ["comparison"], "criteria": "R1",
}  # fmt: skip
SUBMIT = ("res", "submit", RES, "--deviation-impact", "none")
REVIEW = ("res", "review", RES, "--authorization", "I read it", "--verdict")
COMMIT = ("ev", "label", "commit", EV, "--authorization")
CLOSE = ("plan", "close", PLAN, "--reason", "Answered", "--authorization", "Close it")
FILLED = "| method A | rising | yes |"


def read_out(tmp_path, *, review="user", labels=FILLED):
    """A plan whose only stage is done and whose result is written; the decision."""
    ok("new", "plan", "--id", PLAN, "--title", "Method A vs baseline")
    ok("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    decision = decide("Approve the plan; the agent fills the labels")
    spec = tmp_path / "workflow.json"
    spec.write_text(json.dumps({"deliverables": [{**CONTRACT, "review": review}]}))
    ok("plan", "submit", PLAN, "--decision", decision, "--workflow", spec)
    assert confirm(decision)["_exit"] == 0
    ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "Runs")
    ok("exec", "freeze", STAGE, "--self-approve", "--no-new-rules")
    spec.write_text(json.dumps({STAGE: {"deliverables": ["comparison"]}}))
    ok("plan", "checklist", PLAN, "--from-file", spec)
    ok("plan", "advance", PLAN, "--to", "running")
    ok("exec", "advance", STAGE, "--to", "running")
    ok("new", "ev", "--plan", PLAN, "--exec", STAGE, "--title", "Scores")
    publish(
        tmp_path, "ev", EV,
        swap(("## 2. Endpoint table\n", f"## 2. Endpoint table\n\n{ENDPOINT}\n"),
             *([("|  |  |  |", labels)] if labels else [])),
    )  # fmt: skip
    register(tmp_path)
    ok("exec", "advance", STAGE, "--to", "done")
    ok("new", "res", "--plan", PLAN, "--title", "Read-out")
    publish(
        tmp_path, "res", RES,
        swap(("evidence: []", f'evidence: ["[[{EV}]]"]'),
             ("## 1. Summary\n", "## 1. Summary\n\nAbove (R1).\n")),
    )  # fmt: skip
    return decision


def submitted():
    return workflow()[0][RES]["resultSubmission"]


def test_an_old_submission_is_returned_and_submitted_again(project, tmp_path):
    decision = read_out(tmp_path)
    ok(*COMMIT, decision)
    ok(*SUBMIT)
    with sqlite3.connect(store_path(PID)) as conn:  # as an earlier version stored it
        (text,) = conn.execute(
            "SELECT state FROM workflow WHERE id=?", (RES,)
        ).fetchone()
        state = json.loads(text)
        del state["resultSubmission"]["labels"]
        conn.execute(
            "UPDATE workflow SET state=? WHERE id=?", (json.dumps(state), RES)
        )
    assert run(*SUBMIT, "--apply")["data"]["changes"] == []
    ok(*REVIEW, "return", "--remarks", "Say more.")
    ok(*SUBMIT)
    assert set(submitted()["labels"]) == set(workflow()[1].values())
    ok(*REVIEW, "pass")
    ok(*CLOSE)


def test_a_late_label_on_agent_reviewed_evidence_keeps_the_submission(
    project, tmp_path
):
    decision = read_out(tmp_path, review="agent")
    ok(*SUBMIT)
    assert submitted()["labels"] == {}
    ok(*COMMIT, decision)
    ok(*REVIEW, "pass")
    ok(*CLOSE)


def test_the_web_shows_and_keeps_evidence_without_labels(project, tmp_path):
    decision = read_out(tmp_path, labels=None)
    ok(*COMMIT, decision, "--not-applicable", "No figure to read.")
    ok(*SUBMIT)
    with open_view(PID) as view:
        note = note_page(view, False, PID, RES)["note"]
        assert note["labelsNotApplicable"] == [
            {"id": EV, "reason": "No figure to read."}
        ]
        for rows in ([], [("", [("Trend", "flat")])]):
            with pytest.raises(ResearchError) as caught:
                writes.plan_ev_labels_by_user(view, EV, rows=rows, commit=True)
            (gate,) = caught.value.details["gates"]
            assert gate["code"] == "EV.NOT_RENDERED"
            assert "register it again" in caught.value.remediation


def test_exec_freeze_refuses_two_rules_headings(project, tmp_path):
    ok("new", "plan", "--id", PLAN, "--title", "Method A vs baseline")
    ok("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    decision = decide("Approve the plan")
    spec = tmp_path / "workflow.json"
    spec.write_text(json.dumps({"deliverables": [{**CONTRACT, "review": "user"}]}))
    ok("plan", "submit", PLAN, "--decision", decision, "--workflow", spec)
    assert confirm(decision)["_exit"] == 0
    ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "Runs")
    with open_view(PID) as view:
        heading = view.profile.heading_rules
    freeze = ("exec", "freeze", STAGE, "--self-approve", "--no-new-rules")
    edit(STAGE, lambda text: text + f"\n## 5. {heading}\n\nOther rules.\n")
    said = refused(*freeze)
    assert "EXEC.RULES_AMBIGUOUS" in said
    assert f"3. {heading}" in said and f"5. {heading}" in said
    edit(STAGE, lambda text: text.replace(f"## 5. {heading}", "## 5. Notes"))
    ok(*freeze)


def test_a_reopened_versioned_plan_rewrites_its_one_result(project, tmp_path):
    decision = read_out(tmp_path)
    ok(*COMMIT, decision)
    ok(*SUBMIT)
    ok(*REVIEW, "pass")
    ok(*CLOSE)
    again = decide("Reopen the plan for a second cycle")
    spec = tmp_path / "again.json"
    spec.write_text(
        json.dumps({
            "deliverables": [{**CONTRACT, "review": "user"}],
            "impact": {"result": "rewrite"},
            "reopen": True,
        })
    )  # fmt: skip
    ok("plan", "submit", PLAN, "--decision", again, "--workflow", spec)
    assert confirm(again)["_exit"] == 0
    second = run("new", "res", "--plan", PLAN, "--title", "Read-out", "--apply")
    assert second["error"]["code"] == "ID_EXISTS"
    assert workflow()[0][RES]["fields"]["status"] == "draft"

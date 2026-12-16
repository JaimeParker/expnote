"""Methodology Blueprint CLI: `blueprint show|export-template|propose|diff|
approve|reject`, `--step` hints on record creation, `inbox` blueprint comments
and non-blocking `turn check` blueprint warnings.

All content is a purely synthetic invented project (duplicate rows, scoring
rules and placeholder risks).
"""

from __future__ import annotations

import json
import sqlite3

import pytest
import yaml
from writekit import invoke, registered_vault

from expnote.research import methodology_blueprint as bp
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.writeback import project_state_dir

AGENT = "agent:model-x"
CLI_AGENT = "model-x"


def run(*args, code=0, name="methodology"):
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def write_agent(*args, code=0):
    return run(*args, "--agent", CLI_AGENT, "--apply", code=code)


def rows(sql, *params):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def audit_payloads():
    path = project_state_dir("mockid") / "events.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line).get("payload", {})
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


@pytest.fixture
def project(tmp_path):
    registered_vault(tmp_path)
    return tmp_path


def new_decision(title, question):
    data = write_agent(
        "decision",
        "new",
        "--title",
        title,
        "--question",
        question,
        "--option",
        "a=First invented option",
        "--option",
        "b=Second invented option",
    )["data"]["decision"]
    return data["id"]


@pytest.fixture
def seeded(project):
    ids = {
        "dedup": new_decision(
            "Dedup decision", "Should duplicate rows be removed once at loading?"
        ),
        "open": new_decision(
            "Scoring decision", "Which scoring rule should the invented model use?"
        ),
        "principle": new_decision(
            "Principle decision", "Which invented principle always applies?"
        ),
    }
    write_agent(
        "decision",
        "answer",
        ids["dedup"],
        "--option",
        "a",
        "--quote",
        "Remove duplicate rows once at loading.",
    )
    write_agent(
        "decision",
        "answer",
        ids["principle"],
        "--option",
        "a",
        "--quote",
        "Keep the invented principle everywhere.",
    )
    ids["question"] = write_agent(
        "question", "new", "--text", "Is the invented widget bench level?"
    )["data"]["question"]["id"]
    ids["risk"] = write_agent(
        "risk",
        "add",
        "--statement",
        "Invented risk statement about overlap.",
        "--fallback",
        "Invented fallback: drop the overlapping rows.",
    )["data"]["risk"]["id"]
    return ids


def proposal_data(ids, *, summary="Remove duplicate rows once at loading."):
    return {
        "reason": "Initial invented blueprint",
        "phases": [
            {"key": "prepare", "title": "Preparation"},
            {"key": "train", "title": "Training"},
        ],
        "parts": [
            {"key": "data", "title": "Data"},
            {"key": "model", "title": "Model"},
        ],
        "steps": [
            {
                "key": "dedup",
                "phase": "prepare",
                "part": "data",
                "title": "Remove duplicates",
                "summary": summary,
                "scope": "now",
                "records": [{"id": ids["dedup"], "role": "settles"}],
            },
            {
                "key": "score",
                "phase": "train",
                "part": "model",
                "title": "Choose scoring rule",
                "summary": "Pick the invented scoring rule.",
                "scope": "now",
                "records": [{"id": ids["open"], "role": "settles"}],
            },
            {
                "key": "later-threshold",
                "phase": "train",
                "part": "model",
                "title": "Tune threshold later",
                "summary": "Tune the threshold after the first build.",
                "scope": "later",
                "extends": "score",
                "records": [{"id": ids["principle"], "role": "settles"}],
            },
            {
                "key": "not-needed",
                "phase": "prepare",
                "part": "data",
                "title": "Skip invented extra cleanup",
                "summary": "No extra cleanup is needed.",
                "scope": "now",
                "not_needed_because": "The invented dataset is already clean.",
                "records": [],
            },
        ],
        "record_groups": [
            {
                "id": ids["risk"],
                "group": "principle",
                "short_title": "Overlap risk",
                "reason": "Applies to every phase.",
            }
        ],
    }


def write_proposal(tmp_path, ids, *, name="proposal.yaml", summary=None, reason=None):
    data = proposal_data(ids, **({"summary": summary} if summary is not None else {}))
    if reason is not None:
        data["reason"] = reason
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return str(path)


def approved_blueprint(tmp_path, ids):
    path = write_proposal(tmp_path, ids)
    proposed = write_agent("blueprint", "propose", path)
    approved = write_agent(
        "blueprint",
        "approve",
        "--revision",
        str(proposed["data"]["proposal"]["seq"]),
        "--quote",
        "Approve the invented blueprint.",
    )
    assert approved["data"]["version"] == 1
    return path


# ---- show / export-template / propose ------------------------------------------------


def test_blueprint_show_empty_text_json_and_alias(project):
    listed = run("blueprint", "show")["data"]
    assert listed["exists"] is False
    assert listed["current"] is None and listed["proposal"] is None
    assert listed["steps"] == []
    assert "blueprint propose" in listed["emptyCommand"]
    # The discuss alias runs the same command under its own name.
    alias = run("blueprint", "show", name="discuss")
    assert alias["command"] == "discuss blueprint show"
    assert alias["data"] == listed
    text = invoke("methodology", "blueprint", "show")
    assert text.exit_code == 0, text.output
    assert "# Blueprint" in text.output
    assert "No approved blueprint yet." in text.output
    assert "blueprint propose" in text.output
    # --format json prints the payload itself, without the envelope.
    direct = invoke("methodology", "blueprint", "show", "--format", "json")
    assert direct.exit_code == 0, direct.output
    assert json.loads(direct.stdout)["exists"] is False
    refused = run("blueprint", "show", "--format", "bogus", code=2)
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"


def test_blueprint_propose_previews_without_writing_then_applies(seeded, tmp_path):
    path = write_proposal(tmp_path, seeded)
    preview = run(
        "blueprint",
        "propose",
        path,
        "--agent",
        CLI_AGENT,
        code=4,
    )
    assert preview["ok"] is True
    data = preview["data"]
    assert data["applied"] is False
    assert data["proposal"]["status"] == "proposed"
    assert data["version"] == 1
    assert data["diff"]["added"] == 4 and data["diff"]["from"] is None
    # Nothing was written in preview mode.
    assert rows("SELECT * FROM blueprint_versions") == []

    applied = write_agent("blueprint", "propose", path)
    assert applied["data"]["applied"] is True
    assert applied["data"]["proposal"]["status"] == "proposed"
    assert applied["data"]["diff"]["added"] == 4
    stored = rows("SELECT * FROM blueprint_versions")
    assert len(stored) == 1 and stored[0]["status"] == "proposed"
    assert stored[0]["author"] == AGENT
    assert stored[0]["reason"] == "Initial invented blueprint"

    shown = run("blueprint", "show")["data"]
    assert shown["exists"] is True
    assert shown["current"] is None
    assert shown["proposal"]["seq"] == 1
    steps = {s["key"]: s for s in shown["steps"]}
    assert steps["dedup"]["state"] == "settled"
    assert steps["score"]["state"] == "open"
    assert steps["later-threshold"]["state"] == "postponed"
    assert steps["not-needed"]["state"] == "settled"
    line = shown["generatedLine"]
    assert (line["total"], line["settled"], line["open"], line["postponedLater"]) == (
        3,
        2,
        1,
        1,
    )
    assert shown["allRecords"]["groups"]["not_placed"][0]["id"] == seeded["question"]
    assert [
        e["id"] for e in shown["allRecords"]["groups"]["principle"]
    ] == [seeded["risk"]]

    markdown = invoke("methodology", "blueprint", "show")
    assert markdown.exit_code == 0, markdown.output
    assert "# Blueprint" in markdown.output
    assert "Proposed version waiting" in markdown.output
    assert "blueprint diff --to proposal" in markdown.output
    assert "Remove duplicates" in markdown.output
    assert seeded["dedup"] in markdown.output


def test_blueprint_propose_replaces_prior_proposal_and_reports_validation(
    seeded, tmp_path
):
    first = write_agent(
        "blueprint", "propose", write_proposal(tmp_path, seeded, name="first.yaml")
    )
    second = write_agent(
        "blueprint",
        "propose",
        write_proposal(
            tmp_path, seeded, name="second.yaml", reason="Second invented proposal"
        ),
    )
    assert first["data"]["version"] == 1
    assert second["data"]["version"] == 2
    stored = {
        r["version_id"]: r for r in rows("SELECT * FROM blueprint_versions")
    }
    assert stored[1]["status"] == "replaced"
    assert stored[1]["replaced_by_version"] == 2
    assert stored[2]["status"] == "proposed"

    bad = proposal_data(seeded)
    bad["steps"][0]["records"][0]["id"] = "DSN-9999"
    bad_path = tmp_path / "bad.yaml"
    bad_path.write_text(yaml.safe_dump(bad, sort_keys=False), encoding="utf-8")
    refused = run(
        "blueprint", "propose", str(bad_path), "--agent", CLI_AGENT, "--apply",
        code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "BLUEPRINT_UNKNOWN_RECORD"

    duplicate = proposal_data(seeded)
    duplicate["steps"][1]["key"] = duplicate["steps"][0]["key"]
    dup_path = tmp_path / "dup.yaml"
    dup_path.write_text(yaml.safe_dump(duplicate, sort_keys=False), encoding="utf-8")
    refused = run(
        "blueprint", "propose", str(dup_path), "--agent", CLI_AGENT, "--apply",
        code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "BLUEPRINT_DUPLICATE_STEP"

    malformed = tmp_path / "malformed.yaml"
    malformed.write_text("steps: [unclosed\n", encoding="utf-8")
    refused = run(
        "blueprint", "propose", str(malformed), "--agent", CLI_AGENT, "--apply",
        code=2,
    )  # fmt: skip
    assert refused["error"]["code"] == "BLUEPRINT_INVALID"


# ---- approve / reject and the user's words ---------------------------------------


def test_blueprint_approve_requires_user_words_previews_and_applies(seeded, tmp_path):
    before = {
        r["rec_id"]: r for r in rows("SELECT rec_id, kind, title FROM records")
    }
    statuses = {
        r["rec_id"]: r["status"]
        for r in rows("SELECT rec_id, status FROM method_decisions")
    }
    path = write_proposal(tmp_path, seeded)
    write_agent("blueprint", "propose", path)

    refused = run(
        "blueprint", "approve", "--revision", "1", "--agent", CLI_AGENT, code=7
    )
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    words_before = rows("SELECT * FROM user_words")
    preview = run(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--quote",
        "Approve the invented blueprint.",
        "--agent",
        CLI_AGENT,
        code=4,
    )
    assert preview["data"]["applied"] is False
    assert [w["quote"] for w in preview["data"]["words"]] == [
        "Approve the invented blueprint."
    ]
    assert rows("SELECT * FROM user_words") == words_before
    assert rows("SELECT status, approved_version FROM blueprint_versions") == [
        {"status": "proposed", "approved_version": None}
    ]

    approved = write_agent(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--quote",
        "Approve the invented blueprint.",
    )
    assert approved["data"]["applied"] is True
    assert approved["data"]["version"] == 1
    assert approved["data"]["status"] == "approved"
    stored = rows(
        "SELECT * FROM blueprint_versions WHERE approved_version=1"
    )
    assert len(stored) == 1
    assert stored[0]["status"] == "approved"
    assert stored[0]["approved_words_id"] is not None
    words = rows("SELECT * FROM user_words")
    assert len(words) == len(words_before) + 1
    assert words[-1]["quote"] == "Approve the invented blueprint."
    assert words[-1]["relayed_by"] == AGENT
    # Approving touches no Ruling, Decision, Question or Risk.
    assert {
        r["rec_id"]: r for r in rows("SELECT rec_id, kind, title FROM records")
    } == before
    assert {
        r["rec_id"]: r["status"]
        for r in rows("SELECT rec_id, status FROM method_decisions")
    } == statuses
    events = audit_payloads()
    assert events[-1]["command"] == "methodology blueprint approve"
    assert events[-1]["op"] == "store-mutation"
    assert events[-1]["actor"] == AGENT

    shown = run("blueprint", "show")["data"]
    assert shown["current"]["version"] == 1
    assert shown["proposal"] is None
    historical = run("blueprint", "show", "--version", "1")["data"]
    assert historical["version"] == 1
    assert {s["key"] for s in historical["steps"]} == {
        "dedup",
        "score",
        "later-threshold",
        "not-needed",
    }
    missing = run("blueprint", "show", "--version", "99", code=3)
    assert missing["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"
    again = run(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--quote",
        "Approve it again.",
        "--agent",
        CLI_AGENT,
        "--apply",
        code=2,
    )
    assert again["error"]["code"] == "BLUEPRINT_NO_PROPOSAL"


def test_blueprint_choice_act_and_proposal_binding(seeded, tmp_path):
    write_agent("blueprint", "propose", write_proposal(tmp_path, seeded))

    def choice(act, question, label="Approve"):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    wrong_act = run(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--choice",
        choice("approve_ruling", "Approve blueprint proposal 1?"),
        "--agent",
        CLI_AGENT,
        code=7,
    )
    assert wrong_act["error"]["code"] == "CHOICE_MISMATCH"
    unnamed = run(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--choice",
        choice("approve_blueprint", "Approve it?"),
        "--agent",
        CLI_AGENT,
        code=7,
    )
    assert unnamed["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    preview = run(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--choice",
        choice("approve_blueprint", "Approve blueprint version 1?"),
        "--agent",
        CLI_AGENT,
        code=4,
    )
    assert preview["data"]["applied"] is False
    approved = write_agent(
        "blueprint",
        "approve",
        "--revision",
        "1",
        "--choice",
        choice("approve_blueprint", "Approve blueprint proposal 1?"),
    )
    assert approved["data"]["status"] == "approved"
    assert approved["data"]["version"] == 1


@pytest.mark.parametrize(
    ("verb", "act", "label"),
    [
        ("approve", "approve_blueprint", "Approve"),
        ("reject", "reject_blueprint", "Reject"),
    ],
)
def test_blueprint_choice_requires_exact_waiting_revision(
    seeded, tmp_path, verb, act, label
):
    def choice(question):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    for n in range(1, 4):
        write_agent(
            "blueprint",
            "propose",
            write_proposal(
                tmp_path,
                seeded,
                name=f"revision-{n}.yaml",
                summary=f"Invented summary for revision {n}.",
            ),
        )
    waiting = run("blueprint", "show")["data"]["proposal"]
    assert waiting["seq"] == 3
    for ref in ("revision 2", "proposal 2", "version 2", "v2", "#2"):
        selected = f"{label} {ref}"
        dialog = json.dumps({
            "question": f"Blueprint revision 3 is waiting. Which revision to {verb}?",
            "shown": [{"label": selected, "act": act}],
            "selected": selected,
        })
        conflict = run(
            "blueprint", verb, "--revision", "3", "--choice", dialog,
            "--agent", CLI_AGENT, "--apply", code=7,
        )
        assert conflict["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    assert run("blueprint", "show")["data"]["proposal"]["seq"] == 3
    refused_questions = (
        f"{label} blueprint revision 1?",
        f"{label} blueprint version 1?",
        f"{label} blueprint proposal 1?",
        f"{label} this blueprint proposal?",
    )
    for question in refused_questions:
        refused = run(
            "blueprint",
            verb,
            "--revision",
            str(waiting["seq"]),
            "--choice",
            choice(question),
            "--agent",
            CLI_AGENT,
            code=7,
        )
        assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH", question
    assert rows("SELECT status FROM blueprint_versions ORDER BY seq") == [
        {"status": "replaced"},
        {"status": "replaced"},
        {"status": "proposed"},
    ]
    preview = run(
        "blueprint",
        verb,
        "--revision",
        str(waiting["seq"]),
        "--choice",
        choice(f"{label} blueprint revision 3?"),
        "--agent",
        CLI_AGENT,
        code=4,
    )
    assert preview["data"]["applied"] is False
    applied = write_agent(
        "blueprint",
        verb,
        "--revision",
        str(waiting["seq"]),
        "--choice",
        choice(f"{label} blueprint revision 3?"),
    )
    status = "approved" if verb == "approve" else "rejected"
    assert applied["data"]["applied"] is True
    assert applied["data"]["status"] == status


def test_blueprint_reject_preserves_history(seeded, tmp_path):
    approved_blueprint(tmp_path, seeded)
    second = write_proposal(
        tmp_path, seeded, name="v2.yaml", summary="Reworded invented summary."
    )
    write_agent("blueprint", "propose", second)
    refused = run(
        "blueprint", "reject", "--revision", "2", "--agent", CLI_AGENT, code=7
    )
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    preview = run(
        "blueprint",
        "reject",
        "--revision",
        "2",
        "--quote",
        "Reject this invented proposal.",
        "--agent",
        CLI_AGENT,
        code=4,
    )
    assert preview["data"]["applied"] is False
    assert rows(
        "SELECT status FROM blueprint_versions WHERE version_id=2"
    ) == [{"status": "proposed"}]
    rejected = write_agent(
        "blueprint",
        "reject",
        "--revision",
        "2",
        "--quote",
        "Reject this invented proposal.",
    )
    assert rejected["data"]["applied"] is True
    assert rejected["data"]["status"] == "rejected"
    stored = rows("SELECT status, rejected_words_id FROM blueprint_versions "
                  "WHERE version_id=2")
    assert stored[0]["status"] == "rejected"
    assert stored[0]["rejected_words_id"] is not None
    shown = run("blueprint", "show")["data"]
    assert shown["current"]["version"] == 1
    assert shown["proposal"] is None
    events = audit_payloads()
    assert events[-1]["command"] == "methodology blueprint reject"
    assert events[-1]["op"] == "store-mutation"


# ---- diff / export-template -------------------------------------------------------


def test_blueprint_diff_versions_and_proposal(seeded, tmp_path):
    approved_blueprint(tmp_path, seeded)
    data = proposal_data(seeded, summary="Reworded invented dedup summary.")
    for step in data["steps"]:
        if step["key"] == "score":
            step["phase"] = "prepare"
            step["part"] = "data"
    v2 = tmp_path / "v2.yaml"
    v2.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    write_agent("blueprint", "propose", str(v2))
    # Default while a proposal waits is still previous -> current approved
    # (baseline -> version 1 here).
    listed = run("blueprint", "diff")["data"]
    assert listed["fromVersion"] is None and listed["toVersion"] == 1
    assert listed["added"] == 4
    # Waiting proposal diff explicitly.
    to_proposal = run("blueprint", "diff", "--to", "proposal")["data"]
    assert to_proposal["fromVersion"] == 1 and to_proposal["to"]["ref"] == "proposal"
    assert to_proposal["reworded"] == 1 and to_proposal["moved"] == 1
    changed = {c["stepKey"]: c for c in to_proposal["changes"]}
    assert changed["dedup"]["reworded"] is True
    assert changed["score"]["moved"] is True
    explicit_proposal = run(
        "blueprint", "diff", "--from", "1", "--to", "proposal"
    )["data"]
    assert explicit_proposal["fromVersion"] == 1
    assert explicit_proposal["reworded"] == 1
    assert explicit_proposal["moved"] == 1
    assert [c["stepKey"] for c in explicit_proposal["changes"]] == [
        c["stepKey"] for c in to_proposal["changes"]
    ]
    # Apply and approve v2, then compare two approved versions.
    write_agent(
        "blueprint",
        "approve",
        "--revision",
        "2",
        "--quote",
        "Approve version two.",
    )
    default = run("blueprint", "diff")["data"]
    assert default["fromVersion"] == 1 and default["toVersion"] == 2
    assert default["reworded"] == 1 and default["moved"] == 1
    explicit = run("blueprint", "diff", "--from", "1", "--to", "2")["data"]
    assert explicit["fromVersion"] == 1 and explicit["toVersion"] == 2
    for field in (
        "added",
        "removed",
        "moved",
        "reworded",
        "stateChanged",
        "recordsChanged",
        "unchangedCount",
        "changes",
    ):
        assert explicit[field] == default[field], field
    text = invoke("methodology", "blueprint", "diff")
    assert text.exit_code == 0, text.output
    assert "Blueprint diff: version 1 -> version 2" in text.output
    assert "- dedup: reworded" in text.output
    assert "- score: moved" in text.output
    missing = run("blueprint", "diff", "--from", "99", code=3)
    assert missing["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"
    refused = run("blueprint", "diff", "--from", "nope", code=3)
    assert refused["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"
    assert run("blueprint", "diff", "--to", "proposal", code=2)["error"][
        "code"
    ] == "BLUEPRINT_NO_PROPOSAL"


def test_blueprint_export_template_empty_approved_proposal_and_out(
    seeded, tmp_path
):
    empty = run("blueprint", "export-template")["data"]
    assert empty["out"] is None
    assert "first-step" in empty["yaml"]
    parsed = bp.parse_proposal_file(empty["yaml"])
    assert parsed["phases"][0]["key"] == "prepare"
    text = invoke("methodology", "blueprint", "export-template")
    assert text.exit_code == 0, text.output
    assert "steps:" in text.output and "first-step" in text.output

    out = tmp_path / "exported.yaml"
    written = run("blueprint", "export-template", "--out", str(out))["data"]
    assert written["out"] == str(out)
    assert out.read_text(encoding="utf-8") == written["yaml"]
    confirm = invoke(
        "methodology", "blueprint", "export-template", "--out", str(out)
    )
    assert confirm.exit_code == 0, confirm.output
    assert "wrote" in confirm.output

    approved_blueprint(tmp_path, seeded)
    approved_yaml = run("blueprint", "export-template")["data"]["yaml"]
    parsed = bp.parse_proposal_file(approved_yaml)
    assert {s["key"] for s in parsed["steps"]} == {
        "dedup",
        "score",
        "later-threshold",
        "not-needed",
    }
    assert parsed["steps"][0]["key"] == "dedup"

    rewritten = write_proposal(
        tmp_path, seeded, name="rewritten.yaml", summary="Waiting proposal summary."
    )
    write_agent("blueprint", "propose", rewritten)
    proposal_yaml = run("blueprint", "export-template", "--proposal")[
        "data"
    ]["yaml"]
    assert "Waiting proposal summary." in proposal_yaml
    assert bp.parse_proposal_file(proposal_yaml)["steps"][0]["key"] == "dedup"


# ---- --step hints ----------------------------------------------------------------


def test_step_hints_on_decision_question_and_risk_never_change_blueprint(
    seeded, tmp_path
):
    approved_blueprint(tmp_path, seeded)
    versions_before = rows("SELECT * FROM blueprint_versions")
    steps_before = rows("SELECT * FROM blueprint_steps ORDER BY step_key")
    decisions_before = rows("SELECT COUNT(*) AS c FROM method_decisions")[0]["c"]

    decision = write_agent(
        "decision",
        "new",
        "--title",
        "Hinted decision",
        "--question",
        "Should this hinted decision belong to the dedup step?",
        "--option",
        "a=First invented option",
        "--option",
        "b=Second invented option",
        "--step",
        "dedup",
    )["data"]
    decision_id = decision["decision"]["id"]
    hint = decision["stepHint"]
    assert hint["rec_id"] == decision_id
    assert hint["step_key"] == "dedup"
    assert hint["created_by"] == AGENT

    question = write_agent(
        "question",
        "new",
        "--text",
        "Should this hinted question also belong to dedup?",
        "--step",
        "dedup",
    )["data"]
    question_id = question["question"]["id"]
    assert question["stepHint"]["step_key"] == "dedup"

    risk = write_agent(
        "risk",
        "add",
        "--statement",
        "Invented hinted risk statement.",
        "--fallback",
        "Invented hinted fallback.",
        "--step",
        "score",
    )["data"]
    risk_id = risk["risk"]["id"]
    assert risk["stepHint"]["step_key"] == "score"

    preview = run(
        "decision",
        "new",
        "--title",
        "Preview hinted decision",
        "--question",
        "Should a preview hint create nothing?",
        "--option",
        "a=First invented option",
        "--option",
        "b=Second invented option",
        "--step",
        "dedup",
        "--agent",
        CLI_AGENT,
        code=4,
    )["data"]
    assert preview["stepHint"]["step_key"] == "dedup"
    assert rows("SELECT COUNT(*) AS c FROM blueprint_step_hints")[0]["c"] == 3

    bad = run(
        "decision",
        "new",
        "--title",
        "Refused decision",
        "--question",
        "Should an unknown step refuse creation?",
        "--option",
        "a=First invented option",
        "--option",
        "b=Second invented option",
        "--step",
        "no-such-step",
        "--agent",
        CLI_AGENT,
        "--apply",
        code=3,
    )
    assert bad["error"]["code"] == "BLUEPRINT_STEP_NOT_FOUND"
    assert (
        rows("SELECT COUNT(*) AS c FROM method_decisions")[0]["c"]
        == decisions_before + 1
    )

    # The approved Blueprint rows are untouched; only hints were added.
    assert rows("SELECT * FROM blueprint_versions") == versions_before
    assert rows("SELECT * FROM blueprint_steps ORDER BY step_key") == steps_before
    hints = rows("SELECT rec_id, step_key FROM blueprint_step_hints ORDER BY hint_id")
    assert hints == [
        {"rec_id": decision_id, "step_key": "dedup"},
        {"rec_id": question_id, "step_key": "dedup"},
        {"rec_id": risk_id, "step_key": "score"},
    ]
    shown = run("blueprint", "show")["data"]
    steps = {s["key"]: s for s in shown["steps"]}
    assert {r["id"] for r in steps["dedup"]["newRecords"]} == {
        decision_id,
        question_id,
    }
    assert [r["id"] for r in steps["score"]["newRecords"]] == [risk_id]
    not_placed = {e["id"] for e in shown["allRecords"]["groups"]["not_placed"]}
    assert {decision_id, question_id, risk_id, seeded["question"]} <= not_placed


# ---- inbox and turn check --------------------------------------------------------


def test_inbox_keeps_combined_blueprint_approval_and_comment(
    seeded, tmp_path
):
    proposed = write_agent("blueprint", "propose", write_proposal(tmp_path, seeded))
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            words_id = ms.record_words(
                store,
                ms.quoted(
                    "Approve the invented blueprint with this note.",
                    relayed_by=AGENT,
                ),
            )
            approved = bp.approve_blueprint(
                store,
                proposed["data"]["versionId"],
                words_id=words_id,
                actor=AGENT,
            )
            bp.add_comment(
                store,
                target_kind="step",
                target_key="dedup",
                body="Keep the invented review note.",
                words_id=words_id,
                version_id=approved["version_id"],
            )
    data = run("inbox")["data"]
    comments = data["blueprintComments"]
    assert [c["wordsId"] for c in comments] == [words_id]
    assert comments[0]["body"] == "Keep the invented review note."
    answers = [a for a in data["answers"] if a["wordsId"] == words_id]
    assert len(answers) == 1
    assert answers[0]["quote"] == "Approve the invented blueprint with this note."
    assert [act["action"] for act in answers[0]["acts"]] == ["approve_blueprint"]


def test_inbox_includes_blueprint_comments_and_excludes_them_from_answers(
    seeded, tmp_path
):
    approved_blueprint(tmp_path, seeded)
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            words_step = ms.record_words(
                store,
                ms.quoted("Invented comment words on a step.", relayed_by=AGENT),
            )
            bp.add_comment(
                store,
                target_kind="step",
                target_key="dedup",
                body="Tighten the dedup step wording.",
                words_id=words_step,
            )
            words_record = ms.record_words(
                store,
                ms.quoted("Invented comment words on a record.", relayed_by=AGENT),
            )
            bp.add_comment(
                store,
                target_kind="record",
                target_key=seeded["open"],
                body="Pick an invented scoring option soon.",
                words_id=words_record,
            )
    data = run("inbox")["data"]
    comments = data["blueprintComments"]
    assert [c["targetKind"] for c in comments] == ["step", "record"]
    assert [c["targetKey"] for c in comments] == ["dedup", seeded["open"]]
    assert comments[0]["targetTitle"] == "Remove duplicates"
    assert comments[0]["version"] == 1
    assert comments[0]["body"] == "Tighten the dedup step wording."
    assert comments[0]["wordsId"] == words_step
    assert comments[0]["at"]
    assert comments[1]["targetTitle"] == "Scoring decision"
    assert comments[1]["body"] == "Pick an invented scoring option soon."
    assert comments[1]["wordsId"] == words_record

    answers = data["answers"]
    assert all(a["wordsId"] not in {words_step, words_record} for a in answers)
    # The user's blueprint approval stays in answers with its act.
    approval = [
        a for a in answers if a["quote"] == "Approve the invented blueprint."
    ]
    assert approval and [act["action"] for act in approval[0]["acts"]] == [
        "approve_blueprint"
    ]

    text = invoke("methodology", "inbox")
    assert text.exit_code == 0, text.output
    assert "blueprint comments:" in text.output
    expected = (
        "step:dedup Remove duplicates (version 1): "
        "Tighten the dedup step wording."
    )
    assert expected in text.output
    assert seeded["open"] in text.output
    assert "Scoring decision" in text.output
    assert "Pick an invented scoring option soon." in text.output

    after = run("inbox", "--since", str(words_record))["data"]
    assert after["blueprintComments"] == []
    assert all(
        a["wordsId"] not in {words_step, words_record} for a in after["answers"]
    )
    one = run("inbox", "--since", str(words_step - 1))["data"]
    assert [c["wordsId"] for c in one["blueprintComments"]] == [
        words_step,
        words_record,
    ]


def test_blueprint_preview_refuses_pending_recovery_without_disk_writes(
    seeded, tmp_path
):
    from expnote.research.annotation_store import (
        TWO_STORE_BACKUP,
        TWO_STORE_MARKER,
    )

    path = write_proposal(tmp_path, seeded)
    db = store_path("mockid")
    state = db.parent
    marker = state / TWO_STORE_MARKER
    backup = state / TWO_STORE_BACKUP
    src = sqlite3.connect(db)
    dst = sqlite3.connect(backup)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('invented_late_write', 'kept')"
        )
        conn.commit()
    finally:
        conn.close()
    marker.write_text(
        json.dumps(
            {
                "tx_id": None,
                "store_path": str(db),
                "backup_path": str(backup),
                "decisions_path": str(state / "decisions.sqlite"),
            }
        ),
        encoding="utf-8",
    )
    marker_before = marker.read_bytes()
    backup_before = backup.read_bytes()
    db_before = db.read_bytes()
    files_before = sorted(p.name for p in state.iterdir())

    refused = run(
        "blueprint", "propose", path, "--agent", CLI_AGENT, code=5
    )
    assert refused["error"]["code"] == "STORE_RECOVERY_PENDING"
    assert refused["error"]["remediation"]
    assert marker.is_file() and backup.is_file()
    assert marker.read_bytes() == marker_before
    assert backup.read_bytes() == backup_before
    assert db.read_bytes() == db_before
    assert sorted(p.name for p in state.iterdir()) == files_before
    assert rows("SELECT value FROM meta WHERE key='invented_late_write'") == [
        {"value": "kept"}
    ]


def test_turn_check_blueprint_warnings_are_non_blocking(seeded, tmp_path):
    run("topic", "new", "20261209_widgets", "--title", "Widget topic", "--apply")
    clean = run("turn", "check")
    assert clean["data"]["findings"] == []
    assert clean["data"]["clean"] is True
    assert clean["data"]["blueprintWarnings"] == []

    approved_blueprint(tmp_path, seeded)
    write_proposal(
        tmp_path, seeded, name="waiting.yaml", summary="Waiting invented summary."
    )
    write_agent("blueprint", "propose", str(tmp_path / "waiting.yaml"))
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            store.conn.execute(
                "INSERT INTO record_events(rec_id, action, actor, at) "
                "VALUES(?, 'answer', 'agent:model-x', '2999-01-01T00:00:00')",
                (seeded["dedup"],),
            )
    checked = run("turn", "check", code=0)["data"]
    assert checked["clean"] is True
    assert checked["findings"] == []
    codes = {w["code"] for w in checked["blueprintWarnings"]}
    assert codes == {
        "BLUEPRINT_STEP_TEXT_STALE",
        "BLUEPRINT_UNPLACED_RECORDS",
        "BLUEPRINT_PROPOSAL_WAITING",
    }
    text = invoke("methodology", "turn", "check")
    assert text.exit_code == 0, text.output
    assert "non-blocking blueprint warnings" in text.output
    assert "BLUEPRINT_STEP_TEXT_STALE" in text.output
    assert "BLUEPRINT_UNPLACED_RECORDS" in text.output
    assert "BLUEPRINT_PROPOSAL_WAITING" in text.output


def test_blueprint_choice_ignores_unrelated_numbers(seeded, tmp_path):
    def choice(act, question, label="Approve"):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    for rev in range(1, 4):
        p = write_proposal(
            tmp_path,
            seeded,
            name=f"rev{rev}.yaml",
            summary=f"Invented revision {rev} summary.",
        )
        write_agent("blueprint", "propose", str(p))
    # Unrelated number "3 datasets" without an explicit revision ref is rejected.
    bad = run(
        "blueprint",
        "approve",
        "--revision",
        "3",
        "--agent",
        "agent-x",
        "--choice",
        choice("approve_blueprint", "Approve the proposal tested on 3 datasets?"),
        "--apply",
        code=7,
    )
    assert bad["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    for question in (
        "Approve the Blueprint based on DOC-0042 version 3?",
        "Approve Blueprint revision 3.5?",
        "Approve Blueprint revision 3_draft?",
    ):
        refused = run(
            "blueprint", "approve", "--revision", "3", "--agent", CLI_AGENT,
            "--choice", choice("approve_blueprint", question), code=7,
        )
        assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    for other in ("3", "v3", "#3", "Blueprint revision 3"):
        dialog = json.dumps({
            "question": "Approve the proposal?",
            "shown": [
                {"label": "Approve", "act": "approve_blueprint"},
                {"label": other, "act": "reject_blueprint"},
            ],
            "selected": "Approve",
        })
        refused = run(
            "blueprint", "approve", "--revision", "3", "--agent", CLI_AGENT,
            "--choice", dialog, code=7,
        )
        assert refused["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    # Explicit revision 3 alongside unrelated "12 datasets" is accepted.
    ok = run(
        "blueprint",
        "approve",
        "--revision",
        "3",
        "--agent",
        "agent-x",
        "--choice",
        choice(
            "approve_blueprint",
            "Approve Blueprint revision 3 based on DOC-0042 version 2 and 12 datasets?",
        ),
        "--apply",
        code=0,
    )
    assert ok["data"]["status"] == "approved"
    assert ok["data"]["version"] == 1


def test_blueprint_preview_creates_no_wal_sidecars_in_source_dir(
    seeded, tmp_path
):
    from pathlib import Path

    from expnote.research.annotation_store import store_path

    db_path = store_path("mockid")
    # Put the DB in WAL mode and checkpoint so no sidecars exist before preview.
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("PRAGMA journal_mode=WAL")
        store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            sidecar.unlink()
    before = sorted(p.name for p in db_path.parent.iterdir())
    prop = write_proposal(tmp_path, seeded, name="wal_preview.yaml")
    res = run("blueprint", "propose", str(prop), "--agent", "agent-x", code=4)
    assert res["data"]["applied"] is False
    after = sorted(p.name for p in db_path.parent.iterdir())
    assert after == before


@pytest.mark.parametrize(
    ("verb", "act", "label"),
    [
        ("approve", "approve_blueprint", "Approve"),
        ("reject", "reject_blueprint", "Reject"),
    ],
)
def test_blueprint_approve_and_reject_require_exact_revision_for_quote_and_choice(
    seeded, tmp_path, verb, act, label
):
    def choice(question):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    for n in range(1, 4):
        write_agent(
            "blueprint",
            "propose",
            write_proposal(
                tmp_path,
                seeded,
                name=f"rev-{n}.yaml",
                summary=f"Invented revision {n} wording.",
            ),
        )

    # Missing --revision and positional/wildcard 'proposal' are refused.
    for bad_args in (
        ("blueprint", verb, "--quote", f"{label} it.", "--agent", CLI_AGENT, "--apply"),
        (
            "blueprint",
            verb,
            "proposal",
            "--quote",
            f"{label} it.",
            "--agent",
            CLI_AGENT,
            "--apply",
        ),
        (
            "blueprint",
            verb,
            "--revision",
            "proposal",
            "--quote",
            f"{label} it.",
            "--agent",
            CLI_AGENT,
            "--apply",
        ),
    ):
        res = invoke("methodology", *bad_args)
        assert res.exit_code == 2, (bad_args, res.output)

    zero = run(
        "blueprint",
        verb,
        "--revision",
        "0",
        "--quote",
        f"{label} zero.",
        "--agent",
        CLI_AGENT,
        "--apply",
        code=2,
    )
    assert zero["error"]["code"] == "USAGE_BAD_OPTION"

    # User saw revision 2, agent replaced it with revision 3: refusing revision 2
    # holds for both --quote and --choice.
    stale_quote = run(
        "blueprint",
        verb,
        "--revision",
        "2",
        "--quote",
        f"{label} blueprint revision 2.",
        "--agent",
        CLI_AGENT,
        "--apply",
        code=2,
    )
    assert stale_quote["error"]["code"] == "BLUEPRINT_NOT_PROPOSED"

    stale_choice = run(
        "blueprint",
        verb,
        "--revision",
        "2",
        "--choice",
        choice(f"{label} blueprint revision 2?"),
        "--agent",
        CLI_AGENT,
        "--apply",
        code=2,
    )
    assert stale_choice["error"]["code"] == "BLUEPRINT_NOT_PROPOSED"

    missing = run(
        "blueprint",
        verb,
        "--revision",
        "99",
        "--quote",
        f"{label} blueprint revision 99.",
        "--agent",
        CLI_AGENT,
        "--apply",
        code=3,
    )
    assert missing["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"

    # Revision 3 is still waiting untouched.
    assert rows(
        "SELECT version_id, status FROM blueprint_versions ORDER BY version_id"
    ) == [
        {"version_id": 1, "status": "replaced"},
        {"version_id": 2, "status": "replaced"},
        {"version_id": 3, "status": "proposed"},
    ]

    ok = write_agent(
        "blueprint",
        verb,
        "--revision",
        "3",
        "--quote",
        f"{label} blueprint revision 3.",
    )
    expected_status = "approved" if verb == "approve" else "rejected"
    assert ok["data"]["applied"] is True
    assert ok["data"]["status"] == expected_status
    assert ok["data"]["versionId"] == 3


@pytest.mark.parametrize(
    ("verb", "act", "label"),
    [
        ("approve", "approve_blueprint", "Approve"),
        ("reject", "reject_blueprint", "Reject"),
    ],
)
def test_blueprint_approve_and_reject_match_shown_revision_even_if_row_id_differs(
    seeded, tmp_path, verb, act, label
):
    def choice(question):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    approved_blueprint(tmp_path, seeded)
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            store.conn.execute(
                "UPDATE sqlite_sequence SET seq=10 WHERE name='blueprint_versions'"
            )
    proposed = write_agent(
        "blueprint",
        "propose",
        write_proposal(
            tmp_path,
            seeded,
            name="diverged.yaml",
            summary="Invented summary with diverged database id.",
        ),
    )
    assert proposed["data"]["versionId"] == 11
    assert proposed["data"]["proposal"]["seq"] == 2

    # The page and queue both show revision 2. Never accept the unrelated
    # SQLite row number as a second way of authorizing this proposal.
    assert run("blueprint", "show")["data"]["shown"]["proposalRevision"] == 2
    wrong = run(
        "blueprint", verb, "--revision", "11", "--quote", f"{label} revision 11.",
        "--agent", CLI_AGENT, "--apply", code=3,
    )
    assert wrong["error"]["code"] == "BLUEPRINT_VERSION_NOT_FOUND"
    stale = run(
        "blueprint", verb, "--revision", "2", "--choice",
        choice(f"{label} blueprint revision 11?"), "--agent", CLI_AGENT, code=7,
    )
    assert stale["error"]["code"] == "CHOICE_TEXT_MISMATCH"
    applied = write_agent(
        "blueprint", verb, "--revision", "2", "--choice",
        choice(f"{label} blueprint revision 2?"),
    )
    expected_status = "approved" if verb == "approve" else "rejected"
    assert applied["data"]["applied"] is True
    assert applied["data"]["status"] == expected_status
    assert applied["data"]["versionId"] == 11


def test_blueprint_choice_act_names_agree_with_guides(seeded, tmp_path):
    from pathlib import Path

    from expnote.research.methodology_guide import METHODOLOGY_GUIDE

    write_agent("blueprint", "propose", write_proposal(tmp_path, seeded))

    def choice(act, question, label):
        return json.dumps(
            {
                "question": question,
                "shown": [{"label": label, "act": act}],
                "selected": label,
            }
        )

    for verb, short_act, full_act, label in (
        ("approve", "approve", "approve_blueprint", "Approve"),
        ("reject", "reject", "reject_blueprint", "Reject"),
    ):
        refused = run(
            "blueprint",
            verb,
            "--revision",
            "1",
            "--choice",
            choice(short_act, f"{label} blueprint revision 1?", label),
            "--agent",
            CLI_AGENT,
            code=7,
        )
        assert refused["error"]["code"] == "CHOICE_MISMATCH"
        ok = run(
            "blueprint",
            verb,
            "--revision",
            "1",
            "--choice",
            choice(full_act, f"{label} blueprint revision 1?", label),
            "--agent",
            CLI_AGENT,
            code=4,
        )
        assert ok["data"]["applied"] is False

    guide_cmds = " ".join(METHODOLOGY_GUIDE["blueprint"]["commands"])
    assert "approve_blueprint" in guide_cmds
    assert "reject_blueprint" in guide_cmds
    assert "blueprint approve --revision" in guide_cmds
    assert "blueprint reject --revision" in guide_cmds

    agent_guide = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "guides"
        / "discussion-agent-guide.md"
    ).read_text(encoding="utf-8")
    assert "approve_blueprint" in agent_guide
    assert "reject_blueprint" in agent_guide
    assert "blueprint approve --revision" in agent_guide
    assert "blueprint reject --revision" in agent_guide


def test_blueprint_export_template_excludes_withdrawn_and_terminal_records_and_reports(
    seeded, tmp_path
):
    data = proposal_data(seeded)
    data["record_titles"] = [
        {"id": seeded["open"], "short_title": "Scoring rule choice"}
    ]
    v1_path = tmp_path / "v1.yaml"
    v1_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    proposed = write_agent("blueprint", "propose", str(v1_path))
    write_agent(
        "blueprint",
        "approve",
        "--revision",
        str(proposed["data"]["proposal"]["seq"]),
        "--quote",
        "Approve version one.",
    )

    write_agent(
        "decision",
        "withdraw",
        seeded["open"],
        "--reason",
        "Invented withdrawal after approval.",
    )
    write_agent(
        "risk",
        "set",
        seeded["risk"],
        "--status",
        "retired",
        "--note",
        "Invented retirement after approval.",
    )

    exported = run("blueprint", "export-template")
    omitted = {item["id"]: item for item in exported["data"]["omittedRecords"]}
    assert set(omitted) == {seeded["open"], seeded["risk"]}
    assert omitted[seeded["open"]]["status"] == "withdrawn"
    assert "step:score" in omitted[seeded["open"]]["where"]
    assert "record_titles" in omitted[seeded["open"]]["where"]
    assert omitted[seeded["risk"]]["status"] == "retired"
    assert "group:principle" in omitted[seeded["risk"]]["where"]
    assert any(
        w["code"] == "BLUEPRINT_TEMPLATE_OMITTED_RECORDS"
        for w in exported["warnings"]
    )
    yaml_text = exported["data"]["yaml"]
    assert seeded["open"] not in yaml_text
    assert seeded["risk"] not in yaml_text
    assert seeded["dedup"] in yaml_text

    # The exported file can be proposed unchanged.
    clean_file = tmp_path / "clean_exported.yaml"
    clean_file.write_text(yaml_text, encoding="utf-8")
    preview = run(
        "blueprint", "propose", str(clean_file), "--agent", CLI_AGENT, code=4
    )
    assert preview["data"]["applied"] is False

    # Stdout stays valid YAML while warnings report the omitted records.
    stdout_res = invoke("methodology", "blueprint", "export-template")
    assert stdout_res.exit_code == 0, stdout_res.output
    parsed_stdout = yaml.safe_load(stdout_res.stdout)
    assert isinstance(parsed_stdout, dict)
    assert seeded["open"] not in stdout_res.stdout
    assert seeded["risk"] not in stdout_res.stdout
    assert seeded["open"] in stdout_res.output
    assert seeded["risk"] in stdout_res.output

    # --out writes clean YAML and reports omitted records in CLI output.
    out_file = tmp_path / "out_exported.yaml"
    out_res = invoke(
        "methodology", "blueprint", "export-template", "--out", str(out_file)
    )
    assert out_res.exit_code == 0, out_res.output
    assert "wrote" in out_res.stdout
    assert seeded["open"] in out_res.output and seeded["risk"] in out_res.output
    out_text = out_file.read_text(encoding="utf-8")
    assert seeded["open"] not in out_text and seeded["risk"] not in out_text
    out_preview = run(
        "blueprint", "propose", str(out_file), "--agent", CLI_AGENT, code=4
    )
    assert out_preview["data"]["applied"] is False

    # --proposal also excludes records withdrawn after the waiting proposal was saved.
    extra = new_decision("Extra decision", "Should the extra invented option apply?")
    prop_data = yaml.safe_load(yaml_text)
    for step in prop_data["steps"]:
        if step["key"] == "score":
            step["records"] = [{"id": extra, "role": "open", "note": ""}]
    prop_file = tmp_path / "with_extra.yaml"
    prop_file.write_text(yaml.safe_dump(prop_data, sort_keys=False), encoding="utf-8")
    write_agent("blueprint", "propose", str(prop_file))
    write_agent(
        "decision",
        "withdraw",
        extra,
        "--reason",
        "Invented withdrawal after proposal.",
    )
    prop_exported = run("blueprint", "export-template", "--proposal")
    assert [item["id"] for item in prop_exported["data"]["omittedRecords"]] == [extra]
    assert extra not in prop_exported["data"]["yaml"]
    prop_clean = tmp_path / "prop_clean.yaml"
    prop_clean.write_text(prop_exported["data"]["yaml"], encoding="utf-8")
    assert (
        run("blueprint", "propose", str(prop_clean), "--agent", CLI_AGENT, code=4)[
            "data"
        ]["applied"]
        is False
    )


def test_blueprint_propose_text_output_is_short_diff_not_json(seeded, tmp_path):
    approved_blueprint(tmp_path, seeded)
    data = proposal_data(seeded, summary="Reworded invented dedup summary.")
    for step in data["steps"]:
        if step["key"] == "score":
            step["phase"] = "prepare"
            step["part"] = "data"
    v2 = tmp_path / "v2.yaml"
    v2.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    preview = invoke(
        "methodology", "blueprint", "propose", str(v2), "--agent", CLI_AGENT
    )
    assert preview.exit_code == 4, preview.output
    assert not preview.stdout.lstrip().startswith("{"), preview.stdout
    assert '"applied"' not in preview.stdout
    assert "Preview:" in preview.stdout
    assert "Blueprint diff: version 1 -> proposal revision 2" in preview.stdout
    assert "- dedup: reworded" in preview.stdout
    assert "Remove duplicate rows once at loading." in preview.stdout
    assert "Reworded invented dedup summary." in preview.stdout
    assert "- score: moved" in preview.stdout

    applied = invoke(
        "methodology",
        "blueprint",
        "propose",
        str(v2),
        "--agent",
        CLI_AGENT,
        "--apply",
    )
    assert applied.exit_code == 0, applied.output
    assert not applied.stdout.lstrip().startswith("{"), applied.stdout
    assert "- dedup: reworded" in applied.stdout
    assert "- score: moved" in applied.stdout
    assert "--revision 2" in applied.stdout

    as_json = invoke(
        "methodology",
        "blueprint",
        "propose",
        str(v2),
        "--agent",
        CLI_AGENT,
        "--json",
    )
    assert as_json.exit_code == 4, as_json.output
    body = json.loads(as_json.stdout)
    assert body["ok"] is True and body["data"]["applied"] is False
    assert body["data"]["diff"]["reworded"] == 1
    assert body["data"]["diff"]["moved"] == 1

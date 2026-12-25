"""`plan revise`: a new version of an approved PLAN's text, on the user's approval."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from readkit import run
from revisekit import (
    BODY,
    CONTRACT,
    PID,
    PLAN,
    R1_CHANGED,
    R1_ROW,
    RES,
    S1,
    TYPO,
    WORDS,
    approve,
    approve_first,
    checklist,
    cmd,
    decide,
    do,
    evidence,
    fake_runs,
    fill,
    fill_labels,
    found_body,
    frozen_stage,
    head_body,
    label,
    ok,
    proposed,
    reach,
    refused,
    review,
    revise,
    sha,
    start_project,
    states,
    status,
    submit,
    write,
)

from expnote.research.writeback import project_state_dir

COMPARED = Path(__file__).parent / "js" / "plan_versions.fixture.json"
REUSED = {S1: "The runs are the same"}


def _db():
    return project_state_dir(PID) / "decisions.sqlite"


def _error(result, code, exit_code=None):
    assert result["ok"] is False, result
    assert result["error"]["code"] == code, result
    if exit_code is not None:
        assert result["_exit"] == exit_code, result
    return result["error"]


def _without_text(all_states):
    """Every state, less what a text revision is allowed to change."""
    plan = all_states[PLAN]
    text = ("revision", "history", "submission")
    kept = {k: v for k, v in plan.items() if k not in text}
    kept["fields"] = {k: v for k, v in plan["fields"].items()
                      if k != "approved_decision"}  # fmt: skip
    return {**all_states, PLAN: kept}


# ---- text revisions ----------------------------------------------------------


@pytest.mark.parametrize("state", ["approved", "running", "read-out", "confirmed"])
def test_a_typo_moves_nothing_downstream(tmp_path, state):
    reach(tmp_path, state)
    before = states()
    made = proposed(tmp_path, TYPO)
    assert made["kind"] == "text" and made["flagged"] is False
    # What the tool detected is not the proposer's claim.
    assert made["unaffected"] is None
    assert made["detected"] == (
        "expnote detected no change to a rule id, table, number, comparison, name or "
        "rule section; wording was not judged."
    )
    # Until the user approves, the approved text is the one on the page and in force.
    assert states() == before
    assert head_body() == found_body() == BODY

    approve(made["decision"])
    after = states()
    assert head_body() == found_body() == TYPO
    assert _without_text(after) == _without_text(before)
    old, new = before[PLAN], after[PLAN]
    assert new["revision"] == made["revision"] == sha()
    assert new["history"] == [old["revision"]]
    assert new["fields"]["approved_decision"] == made["decision"]
    assert new["lifecycle"]["revision"] == old["revision"]
    if state == "read-out":  # the submitted result is still the one to pass
        review()
        do("plan", "advance", PLAN, "--to", "confirmed")
    if state in ("read-out", "confirmed"):
        do("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close it")
        assert status() == "closed"


def test_stages_frozen_after_a_text_revision_name_the_new_text(tmp_path):
    first, _ = reach(tmp_path, "approved-empty")
    made = proposed(tmp_path, TYPO)
    approve(made["decision"])
    frozen_stage(first)
    checklist(tmp_path, S1)
    do("plan", "advance", PLAN, "--to", "running")
    do("exec", "advance", S1, "--to", "running")
    stage = states()[S1]
    assert stage["planRevision"] == made["revision"]
    assert stage["start"]["planRevision"] == made["revision"]


def test_flagged_text_needs_a_claim_and_keeps_the_result(tmp_path):
    reach(tmp_path, "read-out")
    error = _error(revise(tmp_path, R1_CHANGED), "REVISION_IMPACT_REQUIRED", 1)
    assert error["details"]["changed"]["ids"] == ["R1"]
    assert error["details"]["changed"]["tables"] == ["1. Rules"]
    before = states()
    made = proposed(tmp_path, R1_CHANGED, "--unaffected", "The old cell was a slip")
    assert made["kind"] == "text" and made["flagged"] is True
    assert made["unaffected"] == "The old cell was a slip"
    with closing(sqlite3.connect(_db())) as conn:
        (spec,) = conn.execute(
            "SELECT spec FROM workflow_proposals ORDER BY decision DESC LIMIT 1"
        ).fetchone()
    assert '"The old cell was a slip"' in spec and '"R1"' in spec
    assert '"agent:test-model"' in spec
    approve(made["decision"])
    assert _without_text(states()) == _without_text(before)
    review()


# ---- contract revisions ------------------------------------------------------


def test_threshold_change_end_to_end(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    v1 = states()[PLAN]
    error = _error(revise(tmp_path, R1_CHANGED), "REVISION_IMPACT_REQUIRED", 1)
    suggested = error["details"]["suggestedImpact"]
    assert suggested == {
        "exec": {S1: "reuse"},
        "running": {},
        "evidence": {ev: "review"},
        "result": "rewrite",
        "unaffected": {S1: ""},  # its rule table names R1: the agent says why it holds
    }
    impact = {**suggested, "result": "reuse-body", "unaffected": REUSED}
    impact = write(tmp_path, impact, "json")
    made = proposed(tmp_path, R1_CHANGED, "--impact", impact, reason="Stricter R1")
    assert made["kind"] == "contract"
    assert head_body() == found_body() == BODY
    assert states()[PLAN] == v1
    # The result can still be passed while the revision waits (a dry run here).
    passing = ("res", "review", RES, "--verdict", "pass", "--authorization", "Yes")
    assert cmd(*passing)["_exit"] == 4

    approve(made["decision"])
    now = states()
    flow = now[PLAN]["lifecycle"]
    assert head_body() == found_body() == R1_CHANGED
    assert now[PLAN]["fields"]["status"] == "running"
    assert flow["checklist"] == v1["lifecycle"]["checklist"]
    assert now[S1]["fields"]["status"] == "done"
    assert now[ev]["reviewedEvidence"] is None
    assert now[RES]["fields"]["status"] == "draft"
    refused(*passing, "--apply", code="RES.TRANSITION")
    refused("res", "submit", RES, "--deviation-impact", "none", "--apply",
            code="FLOW.EVIDENCE_REVIEW")  # fmt: skip

    label(ev)
    submit()
    review()
    do("plan", "advance", PLAN, "--to", "confirmed")
    do("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close it")
    end = states()
    assert end[RES]["planRevision"] == made["revision"]
    assert end[RES]["reviewedResult"]["planRevision"] == made["revision"]
    # Version 1 stays readable.
    listed = ok("plan", "versions", PLAN, "--diff", "1", "2")
    assert [v["revision"] for v in listed["versions"]] == [
        v1["revision"], made["revision"],
    ]  # fmt: skip
    assert listed["versions"][1]["reason"] == "Stricter R1"
    assert listed["versions"][1]["confirmedBy"] == "agent-for-user"
    assert listed["versions"][1]["authorization"] == WORDS
    assert [v["current"] for v in listed["versions"]] == [False, True]
    assert listed["diff"]["changed"]["ids"] == ["R1"]
    assert f"-{R1_ROW}" in listed["diff"]["text"]
    refused("plan", "versions", PLAN, "--diff", "1", "9", code="VERSION_NOT_FOUND")


def test_a_confirmed_plan_returns_to_running_and_keeps_the_confirmation(tmp_path):
    _, ev = reach(tmp_path, "confirmed")
    confirmed = states()[RES]["revision"]
    impact = {"exec": {S1: "reuse"}, "evidence": {ev: "review"}, "result": "rewrite",
              "unaffected": REUSED}  # fmt: skip
    made = proposed(tmp_path, R1_CHANGED, "--impact", write(tmp_path, impact, "json"))
    approve(made["decision"])
    now = states()
    assert now[PLAN]["fields"]["status"] == "running"
    assert "result" not in now[PLAN]["fields"]
    assert now[RES]["fields"]["status"] == "draft"
    assert confirmed in now[RES]["history"]


def test_a_reused_running_stage_takes_new_runs_and_a_stage_is_added(
    tmp_path, monkeypatch
):
    reach(tmp_path, "approved")
    fake_runs(monkeypatch, {"run-1": "running", "run-2": "planned"})
    do("plan", "advance", PLAN, "--to", "running")
    do("exec", "advance", S1, "--to", "running", "--run", "run-1")
    body = BODY.replace("3 seeds", "4 seeds")
    impact = {"exec": {S1: "reuse"}, "running": {S1: "finish"}}
    made = proposed(tmp_path, body, "--impact", write(tmp_path, impact, "json"),
                    reason="Add a seed")  # fmt: skip
    approve(made["decision"])
    assert status() == "running"
    done = do("exec", "advance", S1, "--to", "running", "--run", "run-2")
    assert set(done["runBinding"]["runs"]) == {"run-1", "run-2"}
    assert done["runBinding"]["planRevision"] == made["revision"]
    frozen_stage(made["decision"], "S2")
    checklist(tmp_path, S1, "PLAN-001-S2")
    assert status() == "running"
    do("exec", "advance", "PLAN-001-S2", "--to", "running")


def test_a_dropped_stage_leaves_the_plan_approved(tmp_path):
    reach(tmp_path, "running")
    impact = {"exec": {S1: "redo"}, "running": {S1: "stop"}}
    made = proposed(tmp_path, R1_CHANGED, "--impact", write(tmp_path, impact, "json"))
    approve(made["decision"])
    now = states()[PLAN]
    assert now["fields"]["status"] == "approved"
    assert now["lifecycle"]["checklist"] == {}


def test_impact_must_name_every_page_and_explain_reuse(tmp_path):
    _, ev = reach(tmp_path, "read-out")

    def attempt(impact):
        path = write(tmp_path, impact, "json")
        return revise(tmp_path, R1_CHANGED, "--impact", path)

    error = _error(attempt({"result": "rewrite"}), "REVISION_IMPACT_INCOMPLETE", 1)
    assert error["details"]["missing"] == {"exec": [S1], "evidence": [ev]}
    full = {"exec": {S1: "reuse"}, "evidence": {ev: "reuse"}, "result": "rewrite"}
    error = _error(attempt(full), "REVISION_REUSE_REASON", 1)
    assert error["details"]["citing"] == {ev: ["R1"], S1: ["R1"]}
    reasons = {ev: "The curve does not depend on the threshold", **REUSED}
    why = {**full, "unaffected": reasons}
    assert attempt({**why, "unaffected": {**why["unaffected"], RES: "x"}})[
        "error"
    ]["code"] == "WORKFLOW_INVALID"  # fmt: skip
    made = attempt(why)["data"]
    assert made["impact"]["unaffected"] == why["unaffected"]
    approve(made["decision"])
    assert states()[ev]["reviewedEvidence"]  # reused: the review stands


def test_new_deliverables_come_with_an_impact(tmp_path):
    first, _ = reach(tmp_path, "approved")
    more = {**CONTRACT["deliverables"][0], "id": "stability", "question": "Stable?"}
    workflow = {"deliverables": [*CONTRACT["deliverables"], more]}
    path = write(tmp_path, workflow, "json")
    _error(revise(tmp_path, TYPO, "--workflow", path), "REVISION_IMPACT_REQUIRED")
    workflow["impact"] = {"exec": {S1: "reuse"}}
    made = proposed(
        tmp_path, None, "--workflow", write(tmp_path, workflow, "json")
    )  # only the contract changes: no text file
    assert made["revision"] == states()[PLAN]["revision"] and made["diff"] == ""
    approve(made["decision"])
    flow = states()[PLAN]["lifecycle"]
    assert set(flow["deliverables"]) == {"comparison", "stability"}
    assert list(flow["checklist"]) == [S1] and status() == "approved"
    versions = ok("plan", "versions", PLAN)["versions"]
    assert [v["version"] for v in versions] == [1, 2]


def test_a_flagged_change_before_any_work_needs_no_option(tmp_path):
    reach(tmp_path, "approved-empty")
    made = proposed(tmp_path, R1_CHANGED)
    assert made["kind"] == "contract" and made["impact"]["exec"] == {}
    approve(made["decision"])
    assert status() == "approved" and found_body() == R1_CHANGED


# ---- who decides -------------------------------------------------------------


def test_rejection_changes_nothing_and_frees_the_plan(tmp_path):
    reach(tmp_path, "read-out")
    before = states()
    made = proposed(tmp_path, TYPO)
    _error(revise(tmp_path, TYPO), "REVISION_PENDING", 1)
    assert decide(made["decision"], "rejected")["_exit"] == 0
    assert states() == before and head_body() == BODY
    assert proposed(tmp_path, TYPO)["decision"] != made["decision"]


def test_an_agent_cannot_approve_or_edit(tmp_path):
    first, _ = reach(tmp_path, "approved")
    made = proposed(tmp_path, TYPO)
    _error(decide(made["decision"], words=None), "USER_ONLY", 7)
    number = str(int(first.rsplit("-", 1)[1]))
    for cited in (first, number, f"#{number}", f"{first}, {first}."):
        for to in ("confirmed", "rejected"):
            result = decide(made["decision"], to, words=cited)
            assert "FLOW.REVISION_AUTHORIZATION" in str(result), result
    assert found_body() == BODY
    source = write(tmp_path, TYPO)
    error = refused(
        "methodology", "doc", "edit", PLAN, "--new-version",
        "--from", source, "--expected-sha256",
        sha(), "--agent", "test-model", "--apply", code="DOC_LOCKED", exit_code=7,
    )  # fmt: skip
    assert f"expnote plan revise {PLAN}" in error["remediation"]
    error = refused(
        "methodology", "doc", "publish", "--new-version",
        PLAN, "--from", source, "--agent",
        "test-model", "--apply", code="USAGE_BAD_VALUE",
    )  # fmt: skip
    assert "expnote plan revise" in error["remediation"]
    no_agent = cmd("plan", "revise", PLAN, "--from-file", source, "--reason", "x",
                   "--expected-sha256", sha())  # fmt: skip
    assert no_agent["ok"] is False


# ---- conflicts ---------------------------------------------------------------


def test_stale_page_and_replaced_proposal(tmp_path):
    reach(tmp_path, "approved")
    path = write(tmp_path, TYPO)
    stale = cmd("plan", "revise", PLAN, "--from-file", path, "--reason", "x",
                "--agent", "test-model", "--expected-sha256", "0" * 64)  # fmt: skip
    _error(stale, "CAS_MISMATCH", 5)
    made = proposed(tmp_path, TYPO)
    seen = ok("decision", "show", made["decision"])["decision"]["version"]
    again = proposed(tmp_path, TYPO + "\nOne extra sentence.\n", "--replace",
                     "--decision", made["decision"])  # fmt: skip
    assert again["decision"] == made["decision"]
    late = decide(made["decision"], "confirmed", WORDS, "--expected-version", str(seen))
    _error(late, "CONFLICT", 5)
    approve(made["decision"])
    assert found_body().endswith("One extra sentence.\n")


def test_plan_submit_does_not_overwrite_a_pending_revision(tmp_path):
    reach(tmp_path, "approved-empty")
    made = proposed(tmp_path, TYPO)
    spec = write(tmp_path, {**CONTRACT, "impact": {}}, "json")
    refused("plan", "submit", PLAN, "--decision", made["decision"], "--workflow", spec,
            "--replace", "--apply", code="REVISION_PENDING")  # fmt: skip


@pytest.mark.parametrize("kind", ["text", "contract"])
def test_evidence_registered_while_a_revision_waits(tmp_path, kind):
    reach(tmp_path, "running")
    if kind == "text":
        made = proposed(tmp_path, TYPO)
    else:
        impact = {"exec": {S1: "reuse"}, "running": {S1: "finish"},
                  "unaffected": REUSED}  # fmt: skip
        made = proposed(tmp_path, R1_CHANGED, "--impact",
                        write(tmp_path, impact, "json"))  # fmt: skip
    codes = {f["code"] for f in cmd("check")["data"]["newCodes"]}
    assert "FLOW.REVISION_PENDING" in codes and "FLOW.REVISION_STALE" not in codes
    ident = evidence(tmp_path)
    if kind == "text":
        approve(made["decision"])
        assert ident in states()[PLAN]["lifecycle"]["evidence"]
        return
    codes = {f["code"] for f in cmd("check")["data"]["newCodes"]}
    assert "FLOW.REVISION_STALE" in codes
    _error(decide(made["decision"]), "CONFLICT", 5)
    impact["evidence"] = {ident: "review"}
    proposed(tmp_path, R1_CHANGED, "--impact", write(tmp_path, impact, "json"),
             "--replace", "--decision", made["decision"])  # fmt: skip
    approve(made["decision"])


def test_a_failure_between_the_stores_changes_neither(tmp_path, monkeypatch):
    from expnote.research import annotation_store

    reach(tmp_path, "read-out")
    made = proposed(tmp_path, TYPO)
    before = states()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(annotation_store, "_write_marker", boom)
        with pytest.raises(BaseException):  # noqa: B017 - whatever the CLI makes of it
            approve(made["decision"])
    assert states() == before and head_body() == BODY
    assert ok("decision", "show", made["decision"])["decision"]["status"] == "proposed"
    approve(made["decision"])
    assert head_body() == found_body() == TYPO


# ---- what cannot be revised --------------------------------------------------


def test_refusals(tmp_path):
    start_project()
    _error(revise(tmp_path, TYPO), "PLAN_DRAFT", 1)
    approve_first(tmp_path)
    _error(revise(tmp_path, BODY), "REVISION_EMPTY", 1)
    _error(revise(tmp_path, "---\ntitle: New\n---\n" + TYPO), "REVISION_FRONTMATTER", 2)
    _error(revise(tmp_path, TYPO + "\n![[new.png]]\n"), "REVISION_NEW_IMAGE", 2)
    _error(revise(tmp_path, TYPO, "--unaffected", " "), "USAGE_EMPTY_TEXT", 2)
    _error(revise(tmp_path, TYPO, "--replace"), "USAGE_MISSING_OPTION", 2)
    empty = write(tmp_path, {}, "json")
    both = revise(tmp_path, TYPO, "--unaffected", "x", "--impact", empty)
    _error(both, "USAGE_BAD_OPTION", 2)
    do("plan", "withdraw", PLAN, "--reason", "Stop", "--authorization", "Stop it")
    error = _error(revise(tmp_path, TYPO), "PLAN_STATE", 1)
    assert "expnote new plan" in error["remediation"]


def test_a_file_carried_plan_is_refused(tmp_path):
    from test_strict_lifecycle import _approve, _contract, _init_split, _ok

    _init_split(tmp_path)
    _ok("new", "plan", "--id", PLAN, "--title", "Comparison")
    _approve(tmp_path, PLAN, _contract())
    result = run("plan", "revise", PLAN, "--from-file", write(tmp_path, TYPO),
                 "--expected-sha256", "0", "--reason", "x", "--agent", "m")  # fmt: skip
    _error(result, "CARRIER_NOT_SQLITE", 2)


# ---- plans and proposals from before -----------------------------------------


def test_plan_submit_revisions_behave_as_before(tmp_path):
    """A proposal without `kind` clears the checklist, returns to `approved`, leaves
    the page alone and accepts the id of a confirmed decision."""
    first, ev = reach(tmp_path, "read-out")
    old = states()
    decision = do(
        "decision", "new", "--title", "Again", "--layer", "research", "--decided", "x",
        "--reason", "y", "--plans", PLAN,
    )["id"]  # fmt: skip
    spec = {**CONTRACT, "impact": {"exec": {S1: "reuse"}, "evidence": {ev: "reuse"},
                                   "result": "reuse-body"}}  # fmt: skip
    do("plan", "submit", PLAN, "--decision", decision, "--workflow",
       write(tmp_path, spec, "json"))  # fmt: skip
    with closing(sqlite3.connect(_db())) as conn:
        (stored,) = conn.execute(
            "SELECT spec FROM workflow_proposals ORDER BY decision DESC LIMIT 1"
        ).fetchone()
    assert '"kind"' not in stored and '"continues"' not in stored
    assert decide(decision, words=first)["_exit"] == 0
    now = states()[PLAN]
    assert now["fields"]["status"] == "approved"
    assert now["lifecycle"] == {
        "approval": int(decision.rsplit("-", 1)[1]),
        "revision": old[PLAN]["revision"],
        "deliverables": old[PLAN]["lifecycle"]["deliverables"],
        "carry": {S1: {"revision": old[S1]["revision"],
                       "source": old[S1]["revision"]}},
        "evidence": old[PLAN]["lifecycle"]["evidence"],
        "running": {},
        "checklist": {},
        "conditions": {},
    }  # fmt: skip


def test_an_older_submitted_result_survives_a_text_revision(tmp_path):
    """State written before this feature: no `planRevision` on evidence and result."""
    import json

    _, ev = reach(tmp_path, "read-out")
    with closing(sqlite3.connect(_db())) as conn, conn:
        for ident in (ev, RES):
            (raw,) = conn.execute(
                "SELECT state FROM workflow WHERE id=?", (ident,)
            ).fetchone()
            state = json.loads(raw)
            del state["planRevision"]
            conn.execute(
                "UPDATE workflow SET state=? WHERE id=?",
                (json.dumps(state, sort_keys=True, ensure_ascii=False), ident),
            )
    dry = ("res", "review", RES, "--authorization", "User: ok", "--verdict")
    assert cmd(*dry, "pass")["_exit"] == 4
    assert cmd(*dry, "return", "--remarks", "Redo")["_exit"] == 4
    package = states()[RES]["resultSubmission"]
    approve(proposed(tmp_path, TYPO)["decision"])
    assert states()[RES]["resultSubmission"] == package
    review()


def test_check_headline_does_not_move(tmp_path):
    reach(tmp_path, "read-out")

    def headline():
        data = cmd("check")["data"]
        return data["summary"], [f["code"] for f in data["findings"]]

    before = headline()
    codes = {f["code"] for f in cmd("check")["data"]["newCodes"]}
    assert not {c for c in codes if c.startswith("FLOW.REVISION")}
    proposed(tmp_path, TYPO)
    assert headline() == before
    pending = [f for f in cmd("check", "--plan", PLAN)["data"]["newCodes"]
               if f["code"] == "FLOW.REVISION_PENDING"]  # fmt: skip
    assert len(pending) == 1 and pending[0]["level"] == "INFO"


def test_a_plan_without_a_contract_takes_text_only(tmp_path):
    """An older plan that is approved without deliverables, and an imported closed
    one."""
    import json

    reach(tmp_path, "approved-empty")

    def rewrite(change):
        with closing(sqlite3.connect(_db())) as conn, conn:
            (raw,) = conn.execute(
                "SELECT state FROM workflow WHERE id=?", (PLAN,)
            ).fetchone()
            state = json.loads(raw)
            change(state)
            conn.execute(
                "UPDATE workflow SET state=? WHERE id=?", (json.dumps(state), PLAN)
            )

    def imported(state):
        del state["lifecycle"]
        state["origin"] = "imported-baseline"

    rewrite(imported)
    empty = write(tmp_path, {}, "json")
    result = revise(tmp_path, R1_CHANGED, "--impact", empty)
    _error(result, "REVISION_NO_CONTRACT", 1)
    made = proposed(tmp_path, R1_CHANGED)
    assert made["kind"] == "text" and made["unaffected"] is None and made["flagged"]
    approve(made["decision"])
    assert status() == "approved" and head_body() == R1_CHANGED
    rewrite(lambda state: state["fields"].update(status="closed"))
    _error(revise(tmp_path, TYPO), "PLAN_CLOSED", 1)


# ---- pure parts ------------------------------------------------------------------


def test_kept_progress_follows_the_impact():
    from expnote.research.lifecycle import _kept_progress

    def step(*names, after=()):
        return {"deliverables": list(names), "after": list(after), "revision": "r",
                "source": "s"}  # fmt: skip

    deliverables = {"a": {"question": "A?"}, "b": {"question": "B?"}, "c": {}}
    old = {
        "deliverables": deliverables,
        "checklist": {"S1": step("a"), "S2": step("gone"), "S3": step("a"),
                      "S4": step("a", after=["S3"]), "S5": step("b", after=["S4"]),
                      "S6": step("b", after=["S1"])},
        "conditions": {"a": {"evidence": ["E1"]}, "b": {"evidence": ["E1"]},
                       "c": {"evidence": ["E1", "E2"]}},
    }  # fmt: skip
    carried = {"revision": "r", "source": "s", "continues": True}
    proposed = {
        "deliverables": {"a": {"question": "A?"}, "b": {"question": "New?"}, "c": {}},
        "carry": {ident: carried for ident in ("S1", "S2", "S4", "S5", "S6")},
        "impact": {"evidence": {"E1": "reuse", "E2": "review"}},
    }
    nothing = {"checklist": {}, "conditions": {}}
    assert _kept_progress(old, proposed) == nothing
    kept = _kept_progress(old, {**proposed, "kind": "contract"})
    # S2 lost its deliverable, S3 was not reused, S4 and S5 came after it.
    assert kept["checklist"] == {k: old["checklist"][k] for k in ("S1", "S6")}
    assert list(kept["conditions"]) == ["a"]


# ---- the Web side ----------------------------------------------------------------


class Web:
    def __init__(self):
        from fastapi.testclient import TestClient

        from expnote.research.web_routes import create_research_app

        self.client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
        self.base = f"/api/research/projects/{PID}"
        page = self.client.get("/research").text
        token = re.search(r'name="expnote-token" content="([^"]+)"', page)
        self.headers = {
            "X-Expnote-Token": token.group(1),
            "Origin": "http://127.0.0.1:8812",
        }

    def get(self, path, status=200):
        response = self.client.get(self.base + path)
        assert response.status_code == status, response.text[:400]
        return response.json().get("data")

    def post(self, path, body, status=200):
        response = self.client.post(self.base + path, json=body, headers=self.headers)
        assert response.status_code == status, response.text[:600]
        payload = response.json()
        return payload["data"] if status == 200 else payload["error"]


def test_the_users_edit_is_proposed_and_approved_in_the_browser(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    web = Web()
    page = web.get(f"/plans/{PLAN}?annotations=1")
    caps = page["annotation"]["capabilities"]
    assert caps["edit"] is False and caps["revise"] is True
    assert page["submissions"] == [] and len(page["versions"]) == 1
    stage = web.get(f"/note/{S1}")
    assert stage["madeUnder"]["version"] == 1 and stage["madeUnder"]["current"] is True

    source = web.get(f"/documents/plan/{PLAN}/body")
    assert source["body"] == BODY and source["sha256"] == sha()
    edit = {"body": R1_CHANGED, "expectedSha256": source["sha256"]}
    web.post(f"/plans/{PLAN}/revise", edit, 422)  # a reason is needed
    made = web.post(f"/plans/{PLAN}/revise", {**edit, "reason": "Stricter R1"})
    assert made["kind"] == "contract"  # flagged: the suggested impact is filled in
    assert made["impact"]["evidence"] == {ev: "review"}
    assert "not judged" in made["impact"]["unaffected"][S1]

    # Edit the pending one again, now as a change that affects nothing.
    again = {**edit, "reason": "A slip", "decision": made["decision"],
             "unaffected": "The old cell was a slip"}  # fmt: skip
    again = web.post(f"/plans/{PLAN}/revise", again)
    assert again["decision"] == made["decision"] and again["kind"] == "text"
    page = web.get(f"/plans/{PLAN}?annotations=1")
    (pending,) = page["submissions"]
    facts, row = pending["revise"], pending["decisionRow"]
    assert facts["author"] == "user" and facts["reason"] == "A slip"
    assert facts["flagged"] and facts["changed"]["ids"] == ["R1"]
    assert facts["unaffected"] == "The old cell was a slip" and facts["stale"] == []
    assert facts["body"] == R1_CHANGED and f"-{R1_ROW}" in facts["diff"]
    assert "8%" not in page["html"] and "5%" in page["html"]
    shown = web.get(f"/decisions/{made['decision']}")["submission"]
    assert shown["revise"]["kind"] == "text" and shown["diff"] == facts["diff"]

    approve_path = f"/decisions/{row['id']}/approve"
    read = {"version": row["version"], "submission": row["submission"]}
    assert row["submission"] == facts["submission"] == again["submission"]
    web.post(approve_path, {**read, "version": row["version"] - 1}, 409)
    error = web.post(approve_path, {"version": row["version"]}, 422)
    assert error["code"] == "REVISION_NOT_NAMED"
    web.post(approve_path, {**read, "submission": made["submission"]}, 409)
    preview = web.post(approve_path, {**read, "dryRun": True})
    assert any("+| R1" in c["unifiedDiff"] for c in preview["changes"])
    assert head_body() == BODY
    web.post(approve_path, read)
    assert head_body() == R1_CHANGED and status() == "read-out"
    page = web.get(f"/plans/{PLAN}?annotations=1")
    assert "8%" in page["html"] and page["submissions"] == []
    first, second = page["versions"]
    assert (second["author"], second["confirmedBy"]) == ("user", "user")
    assert second["current"] and not first["current"]
    diff = web.get(f"/plans/{PLAN}/versions?from=1&to=2")["diff"]
    assert diff["changed"]["ids"] == ["R1"]
    # The payload that the JS test of "Compare with the previous version" uses.
    assert diff == json.loads(COMPARED.read_text(encoding="utf-8"))["diff"]
    assert web.get(f"/note/{S1}")["madeUnder"] == {
        "plan": PLAN, "version": 1, "revision": first["revision"], "current": False,
        "latest": 2, "later": [{"version": 2, "change": "claimed"}], "labelled": None,
    }  # fmt: skip
    evidence_page = web.get("/ev/EV-PLAN-001-1")
    assert evidence_page["madeUnder"]["version"] == 1
    assert web.get(f"/note/{RES}")["madeUnder"]["version"] == 1


def test_a_pending_typo_edited_into_a_rule_change_carries_no_claim(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    web = Web()
    edit = {"body": TYPO, "expectedSha256": sha(), "reason": "Typo"}
    first = web.post(f"/plans/{PLAN}/revise", edit)
    facts = web.get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["unaffected"] is None and "wording was not judged" in facts["detected"]

    edit |= {"body": R1_CHANGED, "decision": first["decision"]}
    for sentence in (facts["detected"], "Expnote  detected no change",
                     "suggested by expnote, not judged: x"):  # fmt: skip
        error = web.post(f"/plans/{PLAN}/revise", {**edit, "unaffected": sentence}, 422)
        assert error["code"] == "REVISION_CLAIM_AUTOMATIC"
    made = web.post(f"/plans/{PLAN}/revise", edit)
    assert made["kind"] == "contract" and made["flagged"]
    assert made["unaffected"] is None and made["detected"] is None
    assert made["impact"]["evidence"] == {ev: "review"}


def test_a_claim_belongs_to_the_text_it_was_made_for(tmp_path):
    reach(tmp_path, "read-out")
    made = proposed(tmp_path, R1_CHANGED, "--unaffected", "The old cell was a slip")
    other = R1_CHANGED.replace("3 seeds", "4 seeds")
    replace = ("--replace", "--decision", made["decision"])
    _error(revise(tmp_path, other, *replace), "REVISION_IMPACT_REQUIRED", 1)
    impact = {"exec": {S1: "reuse"}, "unaffected": {S1: made["detected"] or
              "Suggested by expnote, not judged: the page names R1"}}  # fmt: skip
    result = revise(tmp_path, other, *replace, "--impact",
                    write(tmp_path, impact, "json"))  # fmt: skip
    _error(result, "REVISION_CLAIM_AUTOMATIC", 2)


def test_an_approval_covers_only_the_text_that_was_read(tmp_path):
    reach(tmp_path, "read-out")
    dry = revise(tmp_path, TYPO, apply=False)["data"]
    made = proposed(tmp_path, TYPO)
    assert made["revision"] == dry["revision"]
    assert made["submission"] == dry["submission"] != made["revision"]
    assert f"--expected-revision {made['submission']} " in made["approveCommand"]
    again = proposed(tmp_path, R1_CHANGED, "--unaffected", "A slip", "--replace",
                     "--decision", made["decision"])  # fmt: skip

    words = "User said: yes to the typo"
    error = _error(decide(made["decision"], words=words, revision=None),
                   "REVISION_NOT_NAMED", 2)  # fmt: skip
    assert "plan versions" in error["remediation"]
    error = _error(decide(made["decision"], words=words, revision=made["submission"]),
                   "CONFLICT", 5)  # fmt: skip
    assert "does not cover the new text" in error["message"]
    assert head_body() == BODY
    result = decide(made["decision"], words=words, revision=again["submission"])
    assert result["_exit"] == 0 and head_body() == R1_CHANGED
    # The words and what they cover are on record together.
    last = ok("plan", "versions", PLAN)["versions"][-1]
    assert (last["authorization"], last["submission"]) == (words, again["submission"])
    assert last["revision"] == again["revision"]


def test_a_proposal_replaced_inside_the_approval_is_not_approved(tmp_path):
    """The sha is compared again in the transaction that approves."""
    from expnote.research import writes
    from expnote.research.errors import ResearchError
    from expnote.research.view import open_view

    reach(tmp_path, "read-out")
    made = proposed(tmp_path, TYPO)
    with open_view(PID) as view:
        plan = writes.plan_decision_set(
            view, made["decision"], "confirmed", authorization=WORDS,
            expected_revision=made["submission"],
        )  # fmt: skip
        with closing(sqlite3.connect(_db())) as conn, conn:
            conn.execute(
                "UPDATE plan_submissions SET revision=? WHERE plan=? AND revision=?",
                ("0" * 64, PLAN, made["revision"]),
            )
        with pytest.raises(ResearchError, match="does not cover the new text"):
            writes.execute_plan(
                view, plan, command="decision set", apply=True, no_quiet=True,
                actor="agent:test-model",
            )  # fmt: skip
    assert head_body() == BODY


def test_a_page_never_pairs_an_old_text_with_a_new_version(tmp_path, monkeypatch):
    from expnote.research import web_routes

    reach(tmp_path, "read-out")
    made = proposed(tmp_path, TYPO)
    web, done = Web(), []
    real = web_routes.snapshot_from_index

    def replaced_meanwhile(*args, **kwargs):
        if not done:
            done.append(1)
            proposed(tmp_path, R1_CHANGED, "--unaffected", "A slip", "--replace",
                     "--decision", made["decision"])  # fmt: skip
        return real(*args, **kwargs)

    monkeypatch.setattr(web_routes, "snapshot_from_index", replaced_meanwhile)
    (item,) = web.get(f"/plans/{PLAN}?annotations=1")["submissions"]
    assert done and item["revise"]["body"] == R1_CHANGED


@pytest.mark.parametrize(
    "words, enough",
    [
        # Citations, and what only introduces them.
        ("per {d}", False), ("{d}.", False), ("{d} _", False), ("see DSN-0001", False),
        ("approved in {d}", False), ("approved in the decision {d}", False),
        ("confirmed by {d}", False), ("PLAN-001-S1", False), ("User said: {d}", False),
        ("as in {d}, cf. PLAN-001", False), ("0123456789abcdef", False),
        ("按 {d}", False), ("依据 {d} 的决策", False), ("{d} 批准", False),
        ("用户已在 {d} 中批准", False), ("依据 {d} 的授权执行", False),
        ("遵照 {d} 执行", False), ("pursuant to {d}", False),
        ("authorised under {d}", False), ("依据之前的决策批准", False),
        ("as per DEMO DEC 0001", False), ("DEC 0001, RUL 0018", False),
        ("PLAN-001 revision DEC", False), ("{d} authorization granted", False),
        # One short word: nobody can tell what it answers.
        ("ok", False), ("yes", False), ("x", False), ("User said: yes", False),
        # What users say.
        ("批准", True), ("同意", True), ("好", True), ("可以", True),
        ("Yes, approved.", True), ("好的，批准", True), ("行，批准吧", True),
        ("可以，改吧", True), ("不行，退回", True), ("用户说：同意这个版本", True),
        ("I approve", True), ("approved", True), ("User said: approved", True),
        ("yes, use it", True), ("User: go ahead with this", True),
        ("User said yes to: apply the typo fix?", True),
        ("批准 {d}", True), ("APPROVE DEC 0001", True), ("按你说的改", True),
    ],
)  # fmt: skip
def test_citations_are_not_the_users_words(words, enough):
    from expnote.research.writes import _quotes_user

    assert _quotes_user(words.format(d="DEMO-REVISE-DEC-0001")) is enough


def test_the_approver_sees_what_moved_outside_the_approved_text(tmp_path):
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.carriers import SqliteCarrier
    from expnote.research.view import open_view

    reach(tmp_path, "approved-empty")
    web = Web()
    with open_view(PID) as view:
        doc = next(n.doc_id for n in view.snapshot.notes if n.get("id") == PLAN)
    with AnnotationStore.open(PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        old = carrier.read(doc).decode()
        new = old.replace("Method A vs baseline", "Another title", 1)
        new += "\nAdded.\n"
        carrier.write(doc, new.encode(), expected_sha256=None)
    warned = {w["code"] for w in revise(tmp_path, TYPO)["warnings"]}
    assert {"PLAN_PAGE_DRIFT", "PLAN_FRONTMATTER_DRIFT"} <= warned
    facts = web.get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["pageDrift"] is True
    assert "+title: Another title" in facts["frontmatterDiff"].replace('"', "")


def test_undisturbed_pages_have_no_drift(tmp_path):
    reach(tmp_path, "read-out")
    result = revise(tmp_path, TYPO)
    assert not {w["code"] for w in result["warnings"]} & {
        "PLAN_PAGE_DRIFT", "PLAN_FRONTMATTER_DRIFT"
    }  # fmt: skip
    facts = Web().get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["pageDrift"] is False and facts["frontmatterDiff"] == ""


# ---- a plan that ends, or moves on, with revisions ----------------------------------


@pytest.mark.parametrize(
    "verb, state", [("close", "confirmed"), ("withdraw", "running")]
)
def test_a_plan_ends_with_a_revision_pending(tmp_path, verb, state):
    reach(tmp_path, state)
    made = proposed(tmp_path, TYPO)
    ended = cmd("plan", verb, PLAN, "--reason", "Done", "--authorization",
                "User said: end it", "--apply")  # fmt: skip
    assert ended["ok"], ended
    (warning,) = [w for w in ended["warnings"] if w["code"] == "REVISION_PENDING"]
    assert made["decision"] in warning["message"]
    error = _error(decide(made["decision"]), "PLAN_CLOSED", 1)
    assert "can no longer be approved" in error["message"]
    assert "reject" in error["remediation"] and head_body() == BODY
    facts = Web().get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["stale"]
    assert decide(made["decision"], "rejected")["_exit"] == 0


def test_plan_submit_checks_for_a_revision_in_its_transaction(tmp_path):
    from expnote.research import workflow, writes
    from expnote.research.errors import ResearchError
    from expnote.research.view import open_view

    reach(tmp_path, "approved-empty")
    other = do("decision", "new", "--title", "Again", "--layer", "research",
               "--decided", "x", "--reason", "y", "--plans", PLAN)["id"]  # fmt: skip
    with open_view(PID) as view:
        plan = workflow.plan_submission(
            view, PLAN, other, True, {**CONTRACT, "impact": {}}
        )
        proposed(tmp_path, TYPO)
        with pytest.raises(ResearchError) as caught:
            writes.execute_plan(
                view, plan, command="plan submit", apply=True, no_quiet=True,
                actor="agent:test-model",
            )  # fmt: skip
    assert caught.value.code == "REVISION_PENDING"


def test_a_chain_of_revisions_to_the_end(tmp_path):
    _, ev = reach(tmp_path, "read-out")

    def failures():
        findings = cmd("check")["data"]["findings"]
        return {f["code"] for f in findings if f["level"] == "FAIL"}

    before = failures()
    approve(proposed(tmp_path, TYPO)["decision"])
    assert status() == "read-out"
    body = TYPO.replace("baseline | 5% |", "baseline | 8% |")
    impact = {"exec": {S1: "reuse"}, "evidence": {ev: "reuse"},
              "result": "reuse-body",
              "unaffected": {S1: "Same runs", ev: "Same curve"}}  # fmt: skip
    approve(proposed(tmp_path, body, "--impact", write(tmp_path, impact, "json"))[
        "decision"
    ])  # fmt: skip
    assert status() == "running"
    approve(proposed(tmp_path, body + "\nExtra.\n")["decision"])
    assert status() == "running"
    submit()
    approve(proposed(tmp_path, body + "\nOther.\n")["decision"])
    review()
    do("plan", "advance", PLAN, "--to", "confirmed")
    approve(proposed(tmp_path, body + "\nFurther.\n")["decision"])
    do("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close it")
    assert status() == "closed" and head_body() == body + "\nFurther.\n"
    assert len(ok("plan", "versions", PLAN)["versions"]) == 6
    assert failures() <= before


def test_the_edit_switch_and_drafts_have_no_web_revision(tmp_path):
    from expnote.research.doc_capabilities import set_switches

    reach(tmp_path, "approved")
    set_switches("project", "plan", edit=False, project_id=PID)
    web = Web()
    caps = web.get(f"/plans/{PLAN}?annotations=1")["annotation"]["capabilities"]
    assert caps["revise"] is False
    body = {"body": TYPO, "expectedSha256": sha(), "reason": "x"}
    error = web.post(f"/plans/{PLAN}/revise", body, 403)
    assert error["code"] == "EDIT_DISABLED"
    set_switches("project", "plan", edit=True, project_id=PID)
    web.post(f"/plans/{PLAN}/revise", body)
    old = web.get(f"/plans/{PLAN}?annotations=1&version=1")
    assert "revise" not in old["annotation"]["capabilities"]


def test_evidence_from_before_says_not_recorded(tmp_path):
    from expnote.research import entities
    from expnote.research.plan_revise import made_under
    from expnote.research.view import open_view

    _, ev = reach(tmp_path, "read-out")
    with open_view(PID) as view:
        view.cache["workflow"][ev].pop("planRevision")
        view.cache["workflow"][RES].pop("planRevision")
        evidence_note = entities.find_by_id(view, "evidence", ev)
        assert made_under(view, evidence_note)["version"] is None
        # The submitted result names its plan revision already.
        result = entities.find_by_id(view, "result", RES)
        assert made_under(view, result)["version"] == 1
        assert made_under(view, entities.find_plan(view, PLAN)) is None


# ---- the list that expnote suggests ----------------------------------------------


def put_page(body):
    """Another text on the page, as an expnote without `plan revise` would leave it."""
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.carriers import SqliteCarrier
    from expnote.research.view import open_view

    with open_view(PID) as view:
        doc = next(n.doc_id for n in view.snapshot.notes if n.get("id") == PLAN)
    with AnnotationStore.open(PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        head = carrier.read(doc).decode()
        new = head.replace(head_body(), body, 1)
        assert new != head
        carrier.write(doc, new.encode(), expected_sha256=None)


def test_a_change_without_an_id_sends_all_evidence_to_review(tmp_path):
    _, ev = reach(tmp_path, "read-out", evidence_text="It applies R2.")
    unnamed = BODY.replace("a tpyo.", "a tpyo. Use at most 5 seeds.")
    for body, action in (
        (R1_CHANGED, "reuse"),  # the page names R2 only
        (unnamed, "review"),
        (unnamed.replace("| 5% |", "| 8% |"), "review"),
    ):
        error = _error(revise(tmp_path, body), "REVISION_IMPACT_REQUIRED", 1)
        suggested = error["details"]["suggestedImpact"]
        assert suggested["evidence"] == {ev: action}, body
        assert suggested["result"] == "rewrite"


def test_the_suggestion_says_what_to_fill_in(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    error = _error(revise(tmp_path, R1_CHANGED), "REVISION_IMPACT_REQUIRED", 1)
    assert f"fill in the reason for each reused page: {S1}" in error["remediation"]
    suggested = error["details"]["suggestedImpact"]
    again = revise(tmp_path, R1_CHANGED, "--impact", write(tmp_path, suggested, "json"))
    error = _error(again, "REVISION_REUSE_REASON", 1)
    assert "fill in the reason for each reused page" in error["remediation"]
    suggested["unaffected"][S1] = "The runs are the same"
    # The id that the evidence page shows names it too.
    suggested["evidence"] = {"EV-PLAN-001-1": "review"}
    made = proposed(
        tmp_path, R1_CHANGED, "--impact", write(tmp_path, suggested, "json")
    )
    assert made["impact"]["evidence"] == {ev: "review"}


def test_a_refusal_without_json_shows_the_changes_and_the_list(tmp_path):
    from typer.testing import CliRunner

    from expnote.cli import app

    reach(tmp_path, "read-out")
    result = CliRunner().invoke(
        app,
        ["plan", "revise", PLAN, "--project", PID, "--expected-sha256", sha(),
         "--reason", "Stricter", "--agent", "test-model",
         "--from-file", write(tmp_path, R1_CHANGED)],
    )  # fmt: skip
    assert result.exit_code == 1
    assert "changed ids: R1" in result.output and "| 8% |" in result.output
    assert "suggested impact:" in result.output and f'"{S1}": "reuse"' in result.output


# ---- a page that lost its approved text --------------------------------------------


def test_a_drifted_page_is_reported_and_restored(tmp_path):
    from expnote.research.plan_revise import revision_findings
    from expnote.research.view import open_view

    reach(tmp_path, "read-out")

    def drift():
        found = cmd("check")["data"]
        rows = found["newCodes"]
        return [f for f in rows if f["code"] == "FLOW.PLAN_PAGE_DRIFT"]

    assert drift() == []
    approve(proposed(tmp_path, TYPO)["decision"])
    before, history = states(), ok("plan", "versions", PLAN)["versions"]
    put_page(BODY)
    (finding,) = drift()
    assert finding["level"] == "WARN" and f"plan revise {PLAN}" in finding["message"]
    with open_view(PID) as view:
        assert revision_findings(view)
        view.cache["workflow"][PLAN]["origin"] = "imported-baseline"
        assert revision_findings(view) == []  # nobody approved that text
    # A refusal says that some of the listed changes were made on the page.
    error = _error(revise(tmp_path, R1_CHANGED), "REVISION_IMPACT_REQUIRED", 1)
    assert "differs from its approved text" in error["message"]
    assert error["details"]["pageDrift"] is True

    # Not beside a proposal, which would become stale.
    made = proposed(tmp_path, TYPO + "\nExtra.\n")
    _error(revise(tmp_path, TYPO), "REVISION_PENDING", 1)
    replaced = revise(tmp_path, TYPO, "--replace", "--decision", made["decision"])
    _error(replaced, "REVISION_PENDING", 1)
    decide(made["decision"], "rejected")

    dry = revise(tmp_path, None, apply=False)
    assert dry["_exit"] == 4 and "+This paragraph has a typo." in dry["data"]["diff"]
    done = proposed(tmp_path, TYPO)  # or without --from-file, as in the dry run
    assert done["restored"] == before[PLAN]["revision"] and "decision" not in done
    assert head_body() == TYPO and drift() == []
    assert states() == before
    assert ok("plan", "versions", PLAN)["versions"] == history
    _error(revise(tmp_path, TYPO), "REVISION_EMPTY", 1)


@pytest.mark.parametrize("args", [(), ("--impact",)])
def test_an_older_expnote_does_not_match_the_base_of_a_revision(tmp_path, args):
    """It compares `baseApproval` with the approval in force, refuses (CONFLICT) and
    so cannot approve a text that it would not write onto the page."""
    reach(tmp_path, "approved")
    if args:
        args = ("--impact", write(tmp_path, {"exec": {S1: "redo"}}, "json"))
    proposed(tmp_path, TYPO, *args)
    with closing(sqlite3.connect(_db())) as conn:
        (spec,) = conn.execute(
            "SELECT spec FROM workflow_proposals ORDER BY decision DESC LIMIT 1"
        ).fetchone()
    assert json.loads(spec)["baseApproval"] != states()[PLAN]["lifecycle"]["approval"]


# ---- details of a proposal ----------------------------------------------------------


def test_the_users_edit_keeps_the_agents_list_while_the_flags_stay(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    more = {**CONTRACT["deliverables"][0], "id": "stability", "question": "Stable?"}
    impact = {"exec": {S1: "redo"}, "evidence": {ev: "history"}, "result": "rewrite"}
    workflow = {"deliverables": [*CONTRACT["deliverables"], more], "impact": impact}
    made = proposed(
        tmp_path, R1_CHANGED, "--workflow", write(tmp_path, workflow, "json")
    )
    web = Web()

    def edit(body, **extra):
        payload = {"body": body, "expectedSha256": sha(), "reason": "Mine",
                   "decision": made["decision"], **extra}  # fmt: skip
        web.post(f"/plans/{PLAN}/revise", payload)
        return web.get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]

    facts = edit(R1_CHANGED.replace("tpyo", "typo"))
    assert facts["impact"] == made["impact"] and facts["impactReplaced"] is False
    assert set(facts["deliverables"]) == {"comparison", "stability"}
    facts = edit(R1_CHANGED.replace("3 seeds", "4 seeds"))
    assert facts["impact"]["exec"] == {S1: "reuse"}
    assert facts["impactReplaced"] is True
    facts = edit(R1_CHANGED, unaffected="The old cell was a slip")
    assert facts["impact"] is None and facts["impactReplaced"] is True


def test_a_new_reason_is_shown_though_the_decision_keeps_its_own(tmp_path):
    reach(tmp_path, "approved")
    made = proposed(tmp_path, TYPO, reason="First")
    replace = ("--replace", "--decision", made["decision"])
    again = revise(tmp_path, TYPO + "\nExtra.\n", *replace, reason="Second")
    assert "DECISION_REASON_KEPT" in {w["code"] for w in again["warnings"]}
    assert ok("plan", "versions", PLAN)["pending"][0]["reason"] == "Second"


def test_pages_say_what_later_versions_changed(tmp_path):
    from expnote.research import entities
    from expnote.research.plan_revise import made_under
    from expnote.research.view import open_view

    _, ev = reach(tmp_path, "read-out")

    def made():
        with open_view(PID) as view:
            return made_under(view, entities.find_by_id(view, "evidence", ev))

    assert made()["labelled"] == 1 and made()["later"] == []
    approve(proposed(tmp_path, TYPO)["decision"])
    body = TYPO.replace("| 5% |", "| 8% |")
    impact = {"exec": {S1: "reuse"}, "evidence": {ev: "review"}, "result": "rewrite",
              "unaffected": REUSED}  # fmt: skip
    approve(proposed(tmp_path, body, "--impact", write(tmp_path, impact, "json"))[
        "decision"
    ])  # fmt: skip
    assert made()["version"] == 1 and made()["labelled"] is None
    assert made()["later"] == [
        {"version": 2, "change": "wording"}, {"version": 3, "change": "contract"},
    ]  # fmt: skip
    label(ev)
    assert made()["version"] == 1 and made()["labelled"] == 3


def test_an_approved_revision_is_exported(tmp_path):
    from expnote.research.discussions import annotations_export_path, health
    from expnote.research.registry import open_project

    def codes():
        return {code for code, _, _ in health(open_project(PID))}

    reach(tmp_path, "approved")
    # A project without a topic keeps an export once it has the folder.
    annotations_export_path(open_project(PID)).mkdir(parents=True)
    do("discuss", "export-store")
    assert "DISCUSS_EXPORT_DIVERGED" not in codes()
    approve(proposed(tmp_path, TYPO)["decision"])
    assert "DISCUSS_EXPORT_DIVERGED" not in codes()
    put_page(BODY)
    assert "DISCUSS_EXPORT_DIVERGED" in codes()
    proposed(tmp_path, TYPO)  # the page gets its approved text back
    assert "DISCUSS_EXPORT_DIVERGED" not in codes()


def test_refusals_name_the_plan_and_the_way_on(tmp_path):
    reach(tmp_path, "confirmed")
    for ident in (S1, "EV-PLAN-001-1", RES):
        error = refused("plan", "show", ident, code="PLAN_NOT_FOUND", exit_code=3)
        assert f"the plan it belongs to is {PLAN}" in error["message"]
        assert error["remediation"] == f"use {PLAN}"
    do("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close it")
    error = _error(revise(tmp_path, TYPO), "PLAN_CLOSED", 1)
    assert '"reopen": true' in error["remediation"]
    assert "plan reopen" not in error["remediation"]


def test_the_wording_keys_of_a_revision_are_known():
    from expnote.research.schemas import PROFILE_KEYS

    for key in ("revise_title", "revise_decided", "revise_options"):
        assert f"decisions.{key}" in PROFILE_KEYS


# ---- an approval covers the whole submission --------------------------------------


@pytest.mark.parametrize("swap", ["impact", "claim", "reason"])
def test_an_approval_does_not_cover_another_impact_kind_or_claim(tmp_path, swap):
    """The text stays the same, so its sha says nothing: the digest does."""
    _, ev = reach(tmp_path, "read-out")
    read = {"exec": {S1: "reuse"}, "evidence": {ev: "review"}, "result": "rewrite",
            "unaffected": REUSED}  # fmt: skip
    made = proposed(tmp_path, R1_CHANGED, "--impact", write(tmp_path, read, "json"))
    if swap == "impact":
        other = {**read, "evidence": {ev: "reuse"}, "result": "reuse-body",
                 "unaffected": {**REUSED, ev: "Same curve"}}  # fmt: skip
        args = ("--impact", write(tmp_path, other, "json"))
    elif swap == "reason":
        other = {**read, "unaffected": {S1: "Another reason"}}
        args = ("--impact", write(tmp_path, other, "json"))
    else:
        args = ("--unaffected", "Nothing moves")
    again = proposed(tmp_path, R1_CHANGED, *args, "--replace", "--decision",
                     made["decision"])  # fmt: skip
    assert again["revision"] == made["revision"]
    before = states()
    error = _error(decide(made["decision"], revision=made["submission"]), "CONFLICT", 5)
    assert "does not cover the new text, impact list or claim" in error["message"]
    _error(decide(made["decision"], revision=made["revision"]), "CONFLICT", 5)
    assert states() == before and head_body() == BODY
    assert decide(made["decision"], revision=again["submission"])["_exit"] == 0


def test_an_impact_replaced_inside_the_approval_is_not_approved(tmp_path):
    from expnote.research import writes
    from expnote.research.errors import ResearchError
    from expnote.research.view import open_view

    reach(tmp_path, "read-out")
    made = proposed(tmp_path, R1_CHANGED, "--unaffected", "A slip")
    with open_view(PID) as view:
        plan = writes.plan_decision_set(
            view, made["decision"], "confirmed", authorization=WORDS,
            expected_revision=made["submission"],
        )  # fmt: skip
        with closing(sqlite3.connect(_db())) as conn, conn:
            conn.execute(
                "UPDATE workflow_proposals SET spec=replace(spec, 'A slip', 'Other')"
            )
        with pytest.raises(ResearchError, match="does not cover the new text"):
            writes.execute_plan(
                view, plan, command="decision set", apply=True, no_quiet=True,
                actor="agent:test-model",
            )  # fmt: skip
    assert head_body() == BODY


def test_the_digest_is_the_documented_one():
    import hashlib

    from expnote.research.workflow import submission_digest

    text = '{"plan":"PLAN-001","proposal":{"a":"é","kind":"text"},"text":"ab"}'
    assert (
        submission_digest("PLAN-001", "ab", {"kind": "text", "a": "é"})
        == hashlib.sha256(text.encode("utf-8")).hexdigest()
    )


def test_the_printed_command_works_as_it_is(tmp_path):
    """Without `--decision`, on an existing decision, and after `--replace`."""
    import shlex

    reach(tmp_path, "approved-empty")

    def paste(made):
        argv = shlex.split(made["approveCommand"].replace("<the user's words>", WORDS))
        assert argv[0] == "expnote"
        result = cmd(*argv[1:])
        assert result["ok"] and result["_exit"] == 0, result

    paste(proposed(tmp_path, TYPO))
    given = do(
        "decision", "new", "--title", "Again", "--layer", "research", "--decided",
        "Change it.", "--reason", "Clearer.", "--plans", PLAN,
    )["id"]  # fmt: skip
    first = proposed(tmp_path, TYPO + "\nExtra.\n", "--decision", given)
    replace = ("--replace", "--decision", given)
    paste(proposed(tmp_path, TYPO + "\nOther.\n", *replace))
    assert first["decision"] == given and head_body().endswith("Other.\n")
    body = TYPO + "\nOther. Hello.\n"
    given = do(
        "decision", "new", "--title", "Third", "--layer", "research", "--decided",
        "Change it.", "--reason", "Clearer.", "--plans", PLAN,
    )["id"]  # fmt: skip
    paste(proposed(tmp_path, body, "--decision", given))
    assert head_body() == body


def test_a_list_is_not_kept_for_a_change_beyond_the_shown_excerpt(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    long = "".join(f" word{i}" for i in range(60))
    body = BODY.replace("| 5% |", f"| 8%{long} |").replace("3 seeds", "4 seeds")
    impact = {"exec": {S1: "reuse"}, "evidence": {ev: "reuse"}, "result": "reuse-body",
              "unaffected": {S1: "Same runs", ev: "Same curve"}}  # fmt: skip
    made = proposed(tmp_path, body, "--impact", write(tmp_path, impact, "json"))
    web = Web()
    edit = {"body": body.replace("4 seeds", "1 seeds"), "expectedSha256": sha(),
            "reason": "Mine", "decision": made["decision"]}  # fmt: skip
    again = web.post(f"/plans/{PLAN}/revise", edit)
    assert again["changed"]["lines"] == made["changed"]["lines"]  # cut alike
    assert again["impact"]["evidence"] == {ev: "review"}
    facts = web.get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["impactReplaced"] is True


def test_the_restored_version_says_who_and_why(tmp_path):
    from expnote.research.annotation_store import AnnotationStore

    reach(tmp_path, "approved")
    approve(proposed(tmp_path, TYPO)["decision"])
    put_page(BODY)
    for option in (("--unaffected", "x"), ("--decision", "DEMO-REVISE-DEC-0001")):
        result = revise(tmp_path, None, *option)
        assert result["error"]["code"] in ("USAGE_BAD_OPTION", "DECISION_NOT_PROPOSED")
        assert head_body() == BODY
    revise(tmp_path, None, reason="An old tool lost it")
    assert head_body() == TYPO
    with AnnotationStore.read_snapshot(PID) as store:
        notes = [r["change_note"] for r in store.rows("doc_versions")]
    assert (
        "plan revise: agent:test-model put the approved text back: An old tool lost it"
        in notes
    )


# ---- a suggestion that the checks accept ------------------------------------------


def test_labels_filled_after_registration_send_evidence_to_review(tmp_path):
    _, ev = reach(tmp_path, "read-out", evidence_text="It applies R2.",
                  label=fill_labels)  # fmt: skip
    body = BODY.replace("Does method A help?", "Does method A hurt?")
    error = _error(revise(tmp_path, body), "REVISION_IMPACT_REQUIRED", 1)
    suggested = error["details"]["suggestedImpact"]
    assert error["details"]["changed"]["ids"] == ["Q1"]
    assert suggested["evidence"] == {ev: "review"}

    wrong = {**suggested, "evidence": {ev: "reuse"}}
    result = revise(tmp_path, body, "--impact", write(tmp_path, wrong, "json"))
    error = _error(result, "GATE_FAILED", 1)
    assert error["details"]["gates"][0]["code"] == "FLOW.EV_REVIEW"
    assert "EV-PLAN-001-1" in error["message"]
    assert "as `review`" in error["remediation"]
    assert "ev label commit" in error["remediation"]

    # The user's own edit is saved, with the suggestion on it.
    web = Web()
    edit = {"body": body, "expectedSha256": sha(), "reason": "Clearer question"}
    made = web.post(f"/plans/{PLAN}/revise", edit)
    assert made["impact"]["evidence"] == {ev: "review"}
    facts = web.get(f"/plans/{PLAN}?annotations=1")["submissions"][0]["revise"]
    assert facts["impact"]["evidence"] == {ev: "review"}
    done = decide(made["decision"])
    assert done["_exit"] == 0
    (warning,) = [w for w in done["warnings"] if w["code"] == "EVIDENCE_LABELS_AGAIN"]
    assert "EV-PLAN-001-1" in warning["message"]
    do("ev", "label", "commit", ev, "--authorization", "User said: it is flat")
    assert states()[ev]["reviewedEvidence"]


def test_the_browser_saves_an_edit_whatever_happened_to_the_pages(tmp_path):
    _, ev = reach(tmp_path, "read-out")
    fill(S1, "## Rules", "\n\nChanged after the freeze.")
    (project_state_dir(PID) / "evidence" / "curve.json").unlink()
    web = Web()
    edit = {"body": R1_CHANGED, "expectedSha256": sha(), "reason": "Stricter"}
    made = web.post(f"/plans/{PLAN}/revise", edit)
    assert made["impact"]["exec"] == {S1: "redo"}
    assert made["impact"]["evidence"] == {ev: "history"}


def test_a_refusal_shows_digests_that_differ(tmp_path):
    reach(tmp_path, "approved")
    made = proposed(tmp_path, TYPO)
    short = made["submission"][:12]
    error = _error(decide(made["decision"], revision=short), "CONFLICT", 5)
    assert f"expected {short}, now {made['submission']}" in error["message"]

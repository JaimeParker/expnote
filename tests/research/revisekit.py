"""A stored (vault-free) project whose PLAN-001 is taken to any state of its life."""

from __future__ import annotations

import itertools
import json

from readkit import data, run

from expnote.research import lifecycle
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view
from expnote.research.writeback import project_state_dir

PID = "demo-revise"
PLAN = "PLAN-001"
S1 = "PLAN-001-S1"
RES = "RES-PLAN-001"
WORDS = "User said: yes, use this version"
BODY = """
# Method A vs baseline

## 1. Rules

| Id | Rule | Threshold |
|---|---|---|
| R1 | Method A beats the baseline | 5% |
| R2 | The runs are stable | 3 seeds |

## 2. Questions

- **Q1.** Does method A help?

## 3. Background

This paragraph has a tpyo.
"""
R1_ROW = "| R1 | Method A beats the baseline | 5% |"
TYPO = BODY.replace("tpyo", "typo")
R1_CHANGED = BODY.replace("baseline | 5% |", "baseline | 8% |")
CONTRACT = {
    "deliverables": [
        {"id": "comparison", "question": "Does A help?", "files": ["curve"],
         "criteria": "Apply R1", "review": "user"},
    ]
}  # fmt: skip
counter = itertools.count()


def cmd(*args):
    return run(*args, "--project", PID)


def ok(*args):
    return data(*args, "--project", PID)


def do(*args):
    return ok(*args, "--apply")


def refused(*args, code, exit_code=None):
    result = cmd(*args)
    assert result["ok"] is False, result
    assert code in json.dumps(result["error"]), result
    if exit_code is not None:
        assert result["_exit"] == exit_code, result
    return result["error"]


def write(tmp_path, content, suffix="md"):
    path = tmp_path / f"file{next(counter)}.{suffix}"
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    path.write_text(content, encoding="utf-8")
    return str(path)


def sha():
    return ok("methodology", "doc", "show", PLAN)["sha256"]


def head_body():
    """The body of the page as it is stored, without the workflow overlay."""
    with open_view(PID) as view:
        row = view.conn.execute(
            "SELECT body FROM notes WHERE type='plan' AND entity_id=?", (PLAN,)
        ).fetchone()
        return row[0]


def states():
    with open_view(PID) as view:
        return json.loads(json.dumps(view.cache["workflow"]))


def status():
    return states()[PLAN]["fields"]["status"]


def found_body():
    from expnote.research import entities

    with open_view(PID) as view:
        return entities.find_plan(view, PLAN).body


def revise(tmp_path, body=None, *args, reason="Correct the text", apply=True):
    argv = ["plan", "revise", PLAN, "--expected-sha256", sha(), "--reason", reason,
            "--agent", "test-model"]  # fmt: skip
    if body is not None:
        argv += ["--from-file", write(tmp_path, body)]
    argv += [str(a) for a in args]
    return cmd(*argv, *(["--apply"] if apply else []))


def proposed(tmp_path, body=None, *args, **options):
    result = revise(tmp_path, body, *args, **options)
    assert result["ok"] and result["_exit"] == 0, result
    return result["data"]


def pending_revision(decision):
    """The digest of what `plan revise` holds in `decision`, else None."""
    for item in ok("plan", "versions", PLAN)["pending"]:
        if item["decision"] == decision and item["kind"]:
            return item["submission"]
    return None


def decide(decision, to="confirmed", words=WORDS, *extra, revision="pending"):
    """`revision`: the submission that the user read; the one that waits now unless
    given."""
    args = ["decision", "set", decision, "--status", to, *extra, "--apply"]
    if revision == "pending":
        revision = pending_revision(decision)
    if revision:
        args += ["--expected-revision", revision]
    if words:
        args += ["--authorization", words]
    return cmd(*args)


def approve(decision):
    result = decide(decision)
    assert result["ok"] and result["_exit"] == 0, result
    return result["data"]


def start_project(body=BODY):
    assert run("project", "init", PID, "--apply")["ok"]
    do("new", "plan", "--id", PLAN, "--title", "Method A vs baseline")
    do_edit(body)


def do_edit(body):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        path = Path(folder) / "body.md"
        path.write_text(body, encoding="utf-8")
        do("methodology", "doc", "edit", PLAN, "--new-version",
           "--from", path, "--expected-sha256",
           sha(), "--agent", "test-model")  # fmt: skip


def approve_first(tmp_path, contract=CONTRACT):
    do("methodology", "plan", "request", PLAN, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    made = do(
        "decision", "new", "--title", "Approve the plan", "--layer", "research",
        "--decided", "Run it.", "--reason", "It answers Q1.", "--plans", PLAN,
    )["id"]  # fmt: skip
    do("plan", "submit", PLAN, "--decision", made, "--workflow",
       write(tmp_path, contract, "json"))  # fmt: skip
    approve(made)
    return made


def frozen_stage(decision, stage="S1"):
    ident = do("new", "exec", "--plan", PLAN, "--stage", stage, "--title", stage)["id"]
    fill(ident, "## Rules", "\n\nUse the approved protocol.")
    do("exec", "freeze", ident, "--rules-decision", decision)
    return ident


def fill(ident, heading, text):
    """Write into a stored page through its carrier, as `doc edit` would."""
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.carriers import SqliteCarrier

    with open_view(PID) as view:
        note = next(
            n for n in view.snapshot.notes if ident in (n.get("id"), n.doc_id, n.stem)
        )
        heading = heading.replace("Rules", view.profile.heading_rules)
    with AnnotationStore.open(PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        old = carrier.read(note.doc_id).decode()
        new = old.replace(heading, heading + text, 1) if heading else old + text
        assert new != old
        carrier.write(note.doc_id, new.encode(), expected_sha256=None)


def checklist(tmp_path, *stages):
    source = {ident: {"deliverables": ["comparison"]} for ident in stages}
    return do("plan", "checklist", PLAN, "--from-file", write(tmp_path, source, "json"))


def fake_runs(monkeypatch, status_of):
    monkeypatch.setattr(
        lifecycle,
        "join_runs",
        lambda _workspaces, ids: RunsJoin(
            [RunRow(i, "study", "replication", status_of[i], "", "") for i in ids],
            [], {}, [],
        ),  # fmt: skip
    )


def evidence(tmp_path, text="It applies R1 and R2."):
    """Registered evidence of S1: its record id."""
    made = do("new", "ev", "--plan", PLAN, "--exec", S1, "--title", "Curve")
    doc_id = made["created"][0]["docId"]
    fill(doc_id, "", f"\n{text}\n")
    output = project_state_dir(PID) / "evidence" / "curve.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text('{"return": 10}')
    receipt = {"comparison": {"curve": "evidence/curve.json"}}
    done = do("ev", "register", doc_id, "--exec", S1, "--from-file",
              write(tmp_path, receipt, "json"))  # fmt: skip
    return done["evidenceId"]


def label(ident):
    do("ev", "label", "commit", ident, "--not-applicable", "No figure.",
       "--authorization", "User said: no labels")  # fmt: skip


def fill_labels(ident):
    """The labels as they are filled in use: after the page was registered."""
    said = ("--authorization", "User said: it is flat")
    do("ev", "label", "set", ident, "--row", "...", "--value", "Value=flat", *said)
    do("ev", "label", "commit", ident, *said)


def reach(tmp_path, state, *, evidence_text="It applies R1 and R2.", label=label):
    """PLAN-001 in `state`; returns `(first decision, evidence record id)`."""
    start_project()
    first = approve_first(tmp_path)
    if state == "approved-empty":
        return first, None
    frozen_stage(first)
    checklist(tmp_path, S1)
    if state == "approved":
        return first, None
    do("plan", "advance", PLAN, "--to", "running")
    do("exec", "advance", S1, "--to", "running")
    if state == "running":
        return first, None
    ident = evidence(tmp_path, evidence_text)
    label(ident)
    do("exec", "advance", S1, "--to", "done")
    do("new", "res", "--plan", PLAN, "--title", "Result")
    fill(RES, "", "\nMethod A helps.\n")
    submit()
    if state == "read-out":
        return first, ident
    review()
    do("plan", "advance", PLAN, "--to", "confirmed")
    assert state == "confirmed"
    return first, ident


def submit():
    return do("res", "submit", RES, "--deviation-impact", "none")


def review(verdict="pass"):
    return do("res", "review", RES, "--verdict", verdict, "--authorization",
              "User said: I confirm")  # fmt: skip

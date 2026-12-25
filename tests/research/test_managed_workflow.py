"""The plan -> exec -> evidence -> result lifecycle on a managed (zero-vault)
project: the workflow state lives in decisions.sqlite and every document is
carried by annotations.sqlite."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from test_write_commands import confirm
from writekit import invoke
from writekit import run as _run

from expnote.research import entities, lifecycle
from expnote.research.annotation_store import AnnotationStore
from expnote.research.carriers import SqliteCarrier
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view

PID = "wf-managed"
PLAN = "PLAN-001"


def run(*args):
    return _run(*args, "--project", PID)


def ok(*args):
    response = run(*args, "--apply")
    assert response["_exit"] == 0, response
    return response["data"]


def gate(*args, code=None):
    response = run(*args, "--apply")
    assert response["_exit"] in (1, 7), response
    if code:
        assert code in str(response), response


def edit_doc(doc_id, change):
    """A user edit of a carried document: new text through the carrier."""
    with AnnotationStore.open(PID) as store, store.transaction():
        carrier = SqliteCarrier(store, actor="cli")
        old = carrier.read(doc_id).decode()
        new = change(old)
        assert new != old
        head = store.get("discussion_docs", doc_id)["current_sha256"]
        carrier.write(doc_id, new.encode(), expected_sha256=head, source="publish")


def doc_of(stem_part):
    with AnnotationStore.open(PID) as store:
        rows = [r for r in store.rows("discussion_docs") if r["topic_id"] is None]
    (hit,) = [r for r in rows if stem_part in r["slug"]]
    return hit["doc_id"]


def receipts_of(exec_id):
    """{evidence id: (receipt, still fresh?)} of the stage's registered evidence."""
    with open_view(PID) as view:
        flow = lifecycle.flow_of(view, entities.find_plan(view, PLAN))
        found = lifecycle._all_receipts(flow, exec_id)
        return {i: (r, lifecycle._fresh(view, r)) for i, r in found.items()}


def revision_image(sha, name):
    """The bytes the web UI serves for an archived image, or None (404)."""
    from fastapi.testclient import TestClient

    from expnote.research.web_routes import create_research_app

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    response = client.get(f"/api/research/projects/{PID}/revision-image/{sha}/{name}")
    if response.status_code == 404:
        return None
    assert response.status_code == 200, response.text
    return response.content


def spec(path, content):
    path.write_text(json.dumps(content), encoding="utf-8")
    return str(path)


def approve(tmp_path, plan=PLAN):
    ok("methodology", "plan", "request", plan, "--quote", "Please run this plan.",
       "--agent", "test-model")  # fmt: skip
    made = ok(
        "decision", "new", "--scope", "research", "--title", "Approve workflow",
        "--layer", "research", "--decided", "Run it.", "--reason", "Verify",
        "--plans", plan,
    )  # fmt: skip
    contract = {
        "deliverables": [
            {
                "id": "comparison",
                "question": "Does the run reproduce the result?",
                "files": ["curve"],
                "criteria": "Use the plotted return",
                "review": "agent",
            }
        ]
    }
    ok("plan", "submit", plan, "--decision", made["id"], "--workflow",
       spec(tmp_path / "plan.json", contract))  # fmt: skip
    confirmed = confirm(made["id"])
    assert confirmed["_exit"] == 0, confirmed
    return made["id"]


def test_managed_project_runs_the_whole_lifecycle(tmp_path, monkeypatch):
    statuses = {"current-run": "running"}

    def runs(_workspaces, ids):
        rows = [RunRow(k, "study", "replication", statuses[k], "", "") for k in ids]
        return RunsJoin(rows, [], {}, [])

    monkeypatch.setattr(lifecycle, "join_runs", runs)
    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    ok("new", "plan", "--id", PLAN, "--title", "Comparison")
    gate("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "Early",
         code="FLOW.APPROVAL")  # fmt: skip
    decision = approve(tmp_path)
    with open_view(PID) as view:
        states = view.cache["workflow"]
        assert states[PLAN]["fields"]["status"] == "approved"

    created = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "S1")
    exec_id = created["id"]
    exec_doc = created["created"][0]["docId"]
    assert created["created"][0]["path"] == f"@docs/{exec_doc}.md"
    with open_view(PID) as view:
        heading = f"## {view.profile.heading_rules}"
    edit_doc(
        exec_doc,
        lambda t: t.replace(heading, heading + "\n\nUse the approved protocol."),
    )
    ok("exec", "freeze", exec_id, "--rules-decision", decision)
    stages = spec(tmp_path / "stages.json", {exec_id: {"deliverables": ["comparison"]}})
    ok("plan", "checklist", PLAN, "--from-file", stages)
    ok("plan", "advance", PLAN, "--to", "running")
    start = ("exec", "advance", exec_id, "--to", "running", "--run", "current-run")
    assert ok(*start)["runBinding"]["runs"] == {"current-run": "study"}

    made_res = ok("new", "res", "--plan", PLAN, "--title", "Result")
    result, res_doc = made_res["id"], made_res["created"][0]["docId"]
    made_ev = ok("new", "ev", "--plan", PLAN, "--exec", exec_id, "--title", "Curve")
    ev_ident, ev_doc = None, made_ev["created"][0]["docId"]
    with open_view(PID) as view:
        ev_note = next(n for n in view.snapshot.notes if n.doc_id == ev_doc)
        ev_ident = ev_note.get("record_id")
        artifact = view.context.resolved.material_dir / "evidence" / "curve.json"
        images = view.context.resolved.images_dir
    images.mkdir(parents=True, exist_ok=True)
    (images / "curve.png").write_bytes(b"reviewed image")
    edit_doc(ev_doc, lambda t: t + "\n![[curve.png]]\n")
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text('{"return": 10}')
    receipt = spec(
        tmp_path / "outputs.json", {"comparison": {"curve": "evidence/curve.json"}}
    )
    ok("ev", "register", ev_ident, "--exec", exec_id, "--from-file", receipt)
    # The embedded image is part of what the receipt pins: its hash is recorded,
    # a snapshot of it is served by the revision-image route, and a change of the
    # image makes the receipt stale.
    image_sha = hashlib.sha256(b"reviewed image").hexdigest()
    receipts = receipts_of(exec_id)
    assert len(receipts) == 1
    ((registered, fresh),) = receipts.values()
    assert fresh
    pinned = {k: v for k, v in registered["files"].items() if k.endswith("curve.png")}
    assert list(pinned.values()) == [image_sha], registered["files"]
    assert revision_image(image_sha, "curve.png") == b"reviewed image"
    assert revision_image("0" * 64, "curve.png") is None  # nothing else is served
    (images / "curve.png").write_bytes(b"swapped image")
    assert [fresh for _, fresh in receipts_of(exec_id).values()] == [False]
    assert revision_image(image_sha, "curve.png") == b"reviewed image"  # archived
    (images / "curve.png").write_bytes(b"reviewed image")
    assert [fresh for _, fresh in receipts_of(exec_id).values()] == [True]
    statuses["current-run"] = "finished"
    ok("exec", "advance", exec_id, "--to", "done")
    # `res publish` stages the candidate, then registers it against the head.
    with AnnotationStore.open(PID) as store:
        head = store.get("discussion_docs", res_doc)["current_sha256"]
        current = SqliteCarrier(store).read(res_doc).decode()
    candidate = tmp_path / "result.md"
    candidate.write_text(
        current + f"\nRead [[{ev_note.stem}#Figures|the evidence]].\n", encoding="utf-8"
    )
    cmd = ("res", "publish", "--new-version",
    result, "--from-file", str(candidate), "--no-quiet")
    staged = ok(*cmd)
    assert staged["pending"] and staged["currentSha256"] == head
    published = ok(*cmd, "--expected-sha256", head)
    assert not published["pending"]
    with AnnotationStore.open(PID) as store:
        row = store.get("discussion_docs", res_doc)
        assert row["current_version_seq"] == 2 and row["current_sha256"] != head
    submit = ("res", "submit", result, "--deviation-impact", "none")
    ok(*submit)
    review = (
        "res",
        "review",
        result,
        "--verdict",
        "pass",
        "--authorization",
        "I confirm",
    )
    ok(*review)
    ok("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close this plan")
    with open_view(PID) as view:
        state = view.cache["workflow"][PLAN]
        assert state["fields"]["status"] == "closed"
        assert state["conclusion"]["revision"] == state["revision"]
    state = {"revisions", "proposals", "backups"}
    assert not [
        p
        for p in Path(view.context.resolved.vault_root).rglob("*.md")
        if p.name != "profile.md" and not state & set(p.parts)
    ]


def test_managed_attachment_route_serves_data_and_rejects_symlink_or_state_file(
    tmp_path,
):
    from fastapi.testclient import TestClient

    from expnote.research.web_routes import create_research_app

    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    with open_view(PID) as view:
        root = view.context.resolved.project_dir
    data_file = root / "evidence" / "metrics.json"
    data_file.parent.mkdir(parents=True, exist_ok=True)
    data_file.write_text('{"score": 1}\n', encoding="utf-8")
    events_file = root / "events.jsonl"
    if not events_file.exists():
        events_file.write_text('{"secret": true}\n', encoding="utf-8")
    with open_view(PID, refresh=True):
        pass
    client = TestClient(create_research_app())
    ok_resp = client.get(f"/api/research/projects/{PID}/attachment/metrics.json")
    assert ok_resp.status_code == 200 and ok_resp.json() == {"score": 1}
    # Internal state files are never served.
    ev_resp = client.get(f"/api/research/projects/{PID}/attachment/events.jsonl")
    assert ev_resp.status_code == 404
    # Swapping an already-indexed attachment with a symlink to events.jsonl is
    # rejected even before the index refreshes.
    data_file.unlink()
    data_file.symlink_to(events_file)
    swapped = client.get(f"/api/research/projects/{PID}/attachment/metrics.json")
    assert swapped.status_code == 404

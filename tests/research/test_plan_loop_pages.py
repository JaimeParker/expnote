"""Where the pages and the plan loop meet on one store.

The generated map and the METHOD.ORPHAN check agree on plans (a plan is a
node once a live link touches it, unless it is exempt); the methodology page,
record pages and queue read a store holding plan links and plan review marks;
the approval and close gates reach the page with a remediation it shows; the
plan commands do not link archive records; and an export of a store holding
page acts, archive records, plan links and exemptions restores to the same
bundle.

Every id, title and sentence here is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json

import test_plan_loop_gate2 as gate2
from minivault import PROJECT_REL
from readkit import run
from test_adopt import adopted
from test_discussion_v3 import web
from test_gates import PLAN, PLAN_STEM, put, set_plan
from test_methodology_export import bundle_files, second_project
from test_plan_loop_gate1 import AT, PREDICTION, m, split_submission
from test_plan_loop_gate2 import (
    AGENT,
    decision,
    finding,
    link_plan,
    result_note,
    review_pass,
)

from expnote.research import discuss_web, methodology_map
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore

# The plan-loop world of test_plan_loop_gate2: a confirmed plan with evidence
# and a confirmed result note.
world = gate2.world
P = "/api/research/projects/mockid"
EXEMPT = "PLAN-990Z"


def orphan_check():
    out = run("methodology", "check")
    return {f["where"] for f in out["data"]["findings"] if f["code"] == "METHOD.ORPHAN"}


def test_map_and_orphan_check_agree_on_plans(world):
    with AnnotationStore.open("mockid") as store:
        tested = decision(store)
        lone = ms.new_question(store, text="Does the placeholder recur?", by=AGENT)
    link_plan(tested)
    produced = finding()
    # A plan that was exempt when the store moved to v14 and still holds a
    # record and a link (as a restored store may): not a map node.
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO plan_exemptions(note_id, noted_at) VALUES(?,?)", (EXEMPT, AT)
        )
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES(?,'plan',?,?,?)",
            (EXEMPT, "Placeholder exempt plan", AT, AGENT),
        )
        ms.add_link(store, EXEMPT, "tests", lone, by=AGENT)
    with AnnotationStore.open("mockid") as store:
        data = methodology_map.build(store)
    nodes = {n["id"]: n["kind"] for n in data["nodes"]}
    assert nodes[PLAN] == "plan" and EXEMPT not in nodes
    edges = {(e["src"], e["rel"], e["dst"]) for e in data["edges"]}
    assert {(PLAN, "tests", tested), (PLAN, "produced", produced)} <= edges
    assert all(EXEMPT not in (e["src"], e["dst"]) for e in data["edges"])
    assert lone in data["orphans"]
    found = orphan_check()
    assert found == set(data["orphans"]), (found, data["orphans"])
    client, _ = web()
    page = client.get(f"{P}/methodology/map").json()["data"]
    assert {n["id"] for n in page["nodes"]} == set(nodes)
    assert page["orphans"] == data["orphans"]


def test_pages_read_a_store_with_plan_links_and_review_marks(world):
    with AnnotationStore.open("mockid") as store:
        tested = decision(store)
    link_plan(tested)
    put(world, "results/r1.md", result_note("first-read"))
    done = review_pass()
    assert done["_exit"] == 0, done
    client, headers = web()
    page = client.get(f"{P}/methodology")
    assert page.status_code == 200, page.text
    data = page.json()["data"]
    assert {"queueKind": "decision-review", "id": tested} == {
        k: v for k, v in data["queue"]["items"][-1].items() if k != "title"
    }
    assert data["queue"]["reviewDecisions"] == 1
    (card,) = data["decisions"]["review"]
    (plan,) = card["plans"]
    # The agent that wrote the prediction is named beside it.
    assert plan.pop("recordedBy").startswith("agent:")
    assert plan == {
        "id": PLAN, "origin": "methodology", "prediction": PREDICTION, "produced": [],
    }
    record = client.get(f"{P}/methodology/records/{PLAN}")
    assert record.status_code == 200, record.text
    shown = record.json()["data"]
    assert shown["record"]["kind"] == "plan"
    assert shown["words"] == []  # an agent's link carries no words of the user
    assert {link["rel"] for link in shown["links"]["out"]} == {"tests"}
    home = client.get(f"{P}/home")
    assert home.status_code == 200, home.text
    # The user keeps the choice on the page: one page row, the Decision decided.
    with AnnotationStore.open("mockid") as store:
        sent = discuss_web.decision_shown(store, tested)
        before = store.conn.execute("SELECT count(*) FROM user_words").fetchone()[0]
    kept = client.post(
        f"{P}/methodology/decisions/{tested}/keep", headers=headers,
        json={"shown": sent},
    )  # fmt: skip
    assert kept.status_code == 200, kept.text
    with AnnotationStore.open("mockid") as store:
        kinds = [
            r[0] for r in store.conn.execute(
                "SELECT kind FROM user_words ORDER BY words_id"
            )
        ][before:]  # fmt: skip
        status = ms.decision(store, tested)["status"]
    assert kinds == ["page"] and status == "decided"


def test_gates_reach_the_page_with_a_remediation(world, tmp_path):
    client, headers = web()
    path = world / "plans" / f"{PLAN_STEM}.md"
    token = hashlib.sha256(path.read_bytes()).hexdigest()
    closed = client.post(
        f"{P}/plans/{PLAN}/close", headers=headers,
        json={"reason": "Study complete.", "expectedSha256": token},
    )  # fmt: skip
    assert closed.status_code == 409, closed.text
    error = closed.json()["error"]
    assert error["code"] == "LOOP.PLAN_UNLINKED"
    assert "methodology plan link" in error["remediation"]
    with AnnotationStore.open("mockid") as store:
        tested = decision(store)
    link_plan(tested)
    finding()
    closed = client.post(
        f"{P}/plans/{PLAN}/close", headers=headers,
        json={"reason": "Study complete.", "expectedSha256": token},
    )  # fmt: skip
    assert closed.status_code == 409, closed.text
    error = closed.json()["error"]
    assert error["code"] == "LOOP.FINDING_UNRESOLVED"
    assert "finding no-consequence" in error["remediation"]


def test_a_refused_web_close_names_the_review_marks_it_wrote(world):
    client, headers = web()
    path = world / "plans" / f"{PLAN_STEM}.md"
    token = hashlib.sha256(path.read_bytes()).hexdigest()
    with AnnotationStore.open("mockid") as store:
        tested = decision(store)
    link_plan(tested)  # the confirmed result has no review mark yet
    finding()  # unresolved: the close is refused
    with AnnotationStore.open("mockid") as store:
        assert not store.conn.execute("SELECT 1 FROM review_marks").fetchall()
    body = {"reason": "Study complete.", "expectedSha256": token}
    # A dry run writes nothing and so reports no marks.
    dry = client.post(
        f"{P}/plans/{PLAN}/close", headers=headers, json={**body, "dryRun": True}
    )
    assert dry.status_code == 409, dry.text
    assert "reviewMarksWritten" not in dry.json()["error"].get("details", {})
    closed = client.post(f"{P}/plans/{PLAN}/close", headers=headers, json=body)
    assert closed.status_code == 409, closed.text
    error = closed.json()["error"]
    assert error["code"] == "LOOP.FINDING_UNRESOLVED"
    (written,) = error["details"]["reviewMarksWritten"]
    assert written["id"] == tested
    assert f"already written review marks for {tested}" in error["remediation"]
    assert "finding no-consequence" in error["remediation"]
    with AnnotationStore.open("mockid") as store:
        marks = [r[0] for r in store.conn.execute("SELECT rec_id FROM review_marks")]
    assert marks == [tested]


def test_web_approval_of_a_plan_without_a_live_link_names_the_way_out(tmp_path):
    from minivault import build_vault
    from readkit import register

    root, project = build_vault(tmp_path)
    register(root, project, "--quiet-window-seconds", "0")
    set_plan(project, "draft")
    with AnnotationStore.open("mockid"):
        pass
    submission = split_submission(tmp_path)
    number = submission[4]
    ref = m("question", "new", "--text", "Does the pattern repeat?", apply=True)[
        "data"
    ]["question"]["id"]
    m("plan", "link", PLAN, "--tests", ref, "--prediction", PREDICTION, apply=True)
    assert run(*submission, "--apply")["_exit"] == 0
    m("link", "remove", PLAN, "tests", ref, "--reason", "Removed.", apply=True)
    from expnote.research.decision_store import read_rows

    version = next(r for r in read_rows("mockid")[0] if r["id"] == number)["version"]
    client, headers = web()
    approved = client.post(
        f"{P}/decisions/{number}/approve", headers=headers,
        json={"note": "Please approve this plan.", "version": version},
    )  # fmt: skip
    assert approved.status_code == 409, approved.text
    error = approved.json()["error"]
    assert error["code"] == "LOOP.PLAN_UNLINKED"
    assert "methodology plan link" in error["remediation"]


def test_plan_commands_do_not_link_archive_records(tmp_path):
    made, _ = adopted(tmp_path)
    set_plan(tmp_path / "vault" / PROJECT_REL, "draft")
    archive = made["ruling"]["id"]
    with AnnotationStore.open("mockid") as store:
        before = store.conn.execute("SELECT count(*) FROM links").fetchone()[0]
        rec_id = ms.resolve_id(store, archive)["id"]
        assert ms._kind(store, rec_id) == "archive"
    for args in (
        ("plan", "link", PLAN, "--tests", archive, "--prediction", PREDICTION),
        ("plan", "link", PLAN, "--tests", rec_id, "--prediction", PREDICTION),
        ("plan", "request", PLAN, "--quote", "Run it.", "--tests", rec_id),
    ):
        out = run("methodology", *args, "--agent", AGENT, "--apply")
        assert out["_exit"] != 0, out
    with AnnotationStore.open("mockid") as store:
        after = store.conn.execute("SELECT count(*) FROM links").fetchone()[0]
        rows = store.conn.execute("SELECT count(*) FROM plan_links").fetchone()[0]
    assert (after, rows) == (before, 0)


def test_round_trip_with_page_acts_archive_records_and_plan_links(tmp_path):
    adopted(tmp_path)
    project = tmp_path / "vault" / PROJECT_REL
    set_plan(project, "draft")
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute(
            "INSERT INTO plan_exemptions(note_id, noted_at) VALUES(?,?)", (EXEMPT, AT)
        )
        rec = ms.new_decision(
            store, title="Placeholder page choice", question="Which placeholder?",
            options=[("a", "First"), ("b", "Second")], by=AGENT,
        )  # fmt: skip
    client, headers = web()
    with AnnotationStore.open("mockid") as store:
        sent = discuss_web.decision_shown(store, rec)
    answered = client.post(
        f"{P}/methodology/decisions/{rec}/answer", headers=headers,
        json={"option": "a", "shown": sent},
    )  # fmt: skip
    assert answered.status_code == 200, answered.text
    m("plan", "request", PLAN, "--quote", "Please run this plan.", "--tests", rec,
      apply=True)  # fmt: skip
    first, second = tmp_path / "bundle-one", tmp_path / "bundle-two"
    args = ("methodology", "export", "--exported-at", AT, "--apply", "--dest")
    exported = run(*args, first)
    assert exported["_exit"] == 0, exported
    files = bundle_files(first)
    counts = json.loads(files["MANIFEST.json"])["counts"]
    assert counts["tables"]["plan_links"] == 1
    assert counts["tables"]["plan_exemptions"] == 1
    assert counts["recordsByKind"]["archive"] > 0
    words = [
        row for line in files["records.jsonl"].splitlines()
        if (row := json.loads(line))["table"] == "user_words"
    ]  # fmt: skip
    assert {"page", "quote"} <= {w["kind"] for w in words}
    restored_project = second_project(tmp_path)
    restore = ("methodology", "restore-export", first, "--project", restored_project)
    restored = run(*restore, "--apply")
    assert restored["_exit"] == 0, restored
    assert run(*args, second, "--project", restored_project)["_exit"] == 0
    assert bundle_files(second) == files

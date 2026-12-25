"""`expnote project ids`: a project whose pages were all stored under DOC numbers
gets plan-owned ids, and everything that named a page by its number still finds it.

The old project is made by today's commands with the page allocator of earlier
versions put back, so its rows, receipts and listing paths are the old ones."""

from __future__ import annotations

import dataclasses
import json
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_discussion_v3 import AUTHOR
from test_managed_workflow import PID, PLAN, approve, edit_doc, ok, receipts_of, spec
from writekit import invoke, run

from expnote.research import (
    annotation_export,
    annotation_store,
    checks,
    doc_ids,
    entities,
    lifecycle,
    plan_ids,
    project_ids,
)
from expnote.research.annotation_address import resolve_annotation
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.carriers import SqliteCarrier
from expnote.research.plan_ids import PageFacts, name_page, safe_id
from expnote.research.render import render_markdown
from expnote.research.runs import RunRow, RunsJoin
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app

EV = f"EV-{PLAN}-1"
RES = f"RES-{PLAN}"


# ---- naming -------------------------------------------------------------------------


def _name(facts, taken=(), counters=None):
    counters = {} if counters is None else counters

    def take(name, seed):
        counters[name] = max(counters.get(name, 1), seed) + 1
        return counters[name] - 1

    return name_page(facts, taken={t.casefold() for t in taken}, take=take)


def test_a_page_is_named_by_its_type_plan_and_own_id():
    plan = "PLAN-9A"
    assert _name(PageFacts("plan", plan)) == plan
    assert _name(PageFacts("exec-plan", f"{plan}-S1")) == f"{plan}-S1"
    assert _name(PageFacts("result", None, plan)) == f"RES-{plan}"
    assert _name(PageFacts("result", f"RES-{plan}"), [f"res-{plan}"]) == (
        f"RES-{plan}-2"
    )
    counters = {}
    page = PageFacts("evidence", None, plan)
    assert _name(page, counters=counters) == f"EV-{plan}-1"
    # The number of a deleted page is not given again.
    assert _name(page, counters=counters) == f"EV-{plan}-2"
    appendix = PageFacts("evidence-appendix", None, plan, f"EV-{plan}-2")
    assert _name(appendix, counters=counters) == f"EV-{plan}-2-A"
    assert _name(appendix, counters=counters) == f"EV-{plan}-2-A2"
    assert _name(PageFacts("evidence")) == "EV-0001"
    assert _name(PageFacts("research-guide", "Guide")) == "AN-0001"
    assert _name(PageFacts("runs_doc", "note")) == "RDOC-0001"


@pytest.mark.parametrize(
    ("own", "stored"),
    [
        ("RES-结果（一）", "RES-结果（一）"),  # any script, any ending
        ("RES a/b #1", "RES-a-b-1"),
        ("DOC-0007", None),  # never a number of the methodology documents
        ("///", None),
        (None, None),
    ],
)
def test_an_id_is_made_safe_for_paths_and_links(own, stored):
    assert safe_id(own) == stored
    assert stored is None or plan_ids.is_safe(stored)


# ---- an old project -----------------------------------------------------------------


def _store():
    return AnnotationStore.open(PID)


def _rows(table):
    with _store() as store:
        return [dict(r) for r in store.conn.execute(f"SELECT * FROM {table}")]


def _annotate(doc_id, body):
    with _store() as store, store.transaction():
        doc = store.get("discussion_docs", doc_id)
        ids = store.reserve_annotation("doc", doc["doc_id"])
        at = "2026-01-01T00:00:00"
        # An amended version (`ev label set` amends the page): the version's
        # own sha, and the revision the annotation is on.
        original, rev = store._revision_of(
            doc["doc_id"], doc["current_version_seq"], doc["current_sha256"]
        )
        store.insert(
            "annotations",
            dict(
                **ids, doc_id=doc["doc_id"], version_seq=doc["current_version_seq"],
                version_sha256=original, anchor_rev=rev, topic_id=doc["topic_id"],
                target="doc", kind="comment", visibility="published", status="open",
                anchor_json=json.dumps({"path": doc["file_key"], "exact": doc_id}),
                body=body, author_type="user", author_id="user", created_at=at,
                updated_at=at, published_at=at,
            ),
        )  # fmt: skip
    return f"{doc_id}/ANN-{ids['local_no']}"


def _report(tmp_path, slug, body, *extra):
    text = tmp_path / f"{slug}.md"
    text.write_text(f"# {slug}\n\n{AUTHOR}\n{body}\n", encoding="utf-8")
    done = ok(
        "methodology", "doc", "new", "--topic", "toy", "--kind", "report", "--slug",
        slug, "--title", slug, "--from", str(text), "--agent", "test-model", *extra,
    )  # fmt: skip
    return done["document"]["doc_id"]


@pytest.fixture
def old(tmp_path, monkeypatch):
    """Report DOC-0001; plan, execution, result, evidence and appendix under the
    next DOC numbers; a report above them. The evidence is registered and reviewed,
    the result has passed its review, pages are annotated and linked."""
    statuses = {"current-run": "running"}

    def runs(_workspaces, ids):
        rows = [RunRow(k, "study", "replication", statuses[k], "", "") for k in ids]
        return RunsJoin(rows, [], {}, [])

    monkeypatch.setattr(lifecycle, "join_runs", runs)
    earlier = pytest.MonkeyPatch()
    earlier.setattr(
        AnnotationStore, "allocate_page_id", lambda self, facts: self.allocate_doc_id()
    )
    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    with _store() as store, store.transaction():
        store.create_round("toy", title="Toy")
    first = _report(tmp_path, "first", "A plan follows.")
    ok("new", "plan", "--id", PLAN, "--title", "Comparison")
    decision = approve(tmp_path)
    made = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "S1")
    exec_id, exec_doc = made["id"], made["created"][0]["docId"]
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
    ok("exec", "advance", exec_id, "--to", "running", "--run", "current-run")
    ok("new", "res", "--plan", PLAN, "--title", "Result")
    made = ok("new", "ev", "--plan", PLAN, "--exec", exec_id, "--title", "Curve")
    ev, appendix = (c["docId"] for c in made["created"])
    with open_view(PID) as view:
        root = view.context.resolved.material_dir
        ident = next(
            n.get("record_id") for n in view.snapshot.notes if n.doc_id == ev
        )
    (root / "evidence").mkdir(parents=True, exist_ok=True)
    (root / "evidence" / "curve.json").write_text('{"return": 10}')
    receipt = spec(
        tmp_path / "outputs.json", {"comparison": {"curve": "evidence/curve.json"}}
    )
    ok("ev", "register", ident, "--exec", exec_id, "--from-file", receipt)
    said = ("--authorization", "Use this label")
    ok("ev", "label", "set", ident, "--row", "...", "--value", "Value=reviewed", *said)
    ok("ev", "label", "commit", ident, *said)
    statuses["current-run"] = "finished"
    ok("exec", "advance", exec_id, "--to", "done")
    ok("res", "submit", RES, "--deviation-impact", "none")
    ok("res", "review", RES, "--verdict", "pass", "--authorization", "I confirm")
    last = _report(tmp_path, "last", f"See [[{ev}]] and {ev}/ANN-1, not DOC-9999.")
    earlier.undo()
    docs = {r["note_uid"]: r["doc_id"] for r in _rows("discussion_docs")}
    plan_doc = docs[PLAN]
    # Earlier versions also kept a document record of each plan page.
    with _store() as store:
        for doc_id in (plan_doc, exec_doc):
            store.conn.execute(
                "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
                "SELECT ?, 'document', '', '2026-01-01', 'system' WHERE NOT EXISTS "
                "(SELECT 1 FROM records WHERE rec_id=?)",
                (doc_id, doc_id),
            )
    from expnote.research import methodology_store as ms

    with _store() as store:
        ms.new_question(
            store, text="Does it hold?", by="agent:test-model",
            raised_in=[plan_doc, ev],
        )  # fmt: skip
        question = store.conn.execute("SELECT rec_id FROM questions").fetchone()[0]
    _annotate(ev, "First remark.")
    _annotate(ev, f"Second remark on {ev}.")
    _annotate(last, "On the report.")
    assert all(doc_id.startswith("DOC-") for doc_id in docs.values())
    return {
        "first": first, "last": last, "plan": plan_doc, "ev": ev,
        "appendix": appendix, "exec": exec_id, "docs": docs,
        "question": question, "tmp": tmp_path,
    }  # fmt: skip


def _ids(*args):
    done = invoke("project", "ids", PID, *args, "--json")
    return {**json.loads(done.stdout), "_exit": done.exit_code}


def _apply(*args):
    dry = _ids(*args)
    assert dry["_exit"] == 4, dry
    done = _ids(*args, "--apply", "--expected-plan-hash", dry["data"]["planHash"])
    assert done["_exit"] == 0, done.get("error")
    return done["data"]


def _mapping(data):
    return {p["oldId"]: p["newId"] for g in data["mapping"].values() for p in g}


def _bytes():
    return {
        p.name: p.read_bytes()
        for p in store_path(PID).parent.iterdir()
        if p.name.startswith(("annotations.sqlite", "decisions.sqlite", "events"))
        and not p.name.endswith(("-shm", "-wal"))
    }


def _flow_issues():
    with open_view(PID) as view:
        page = entities.find_plan(view, PLAN)
        return lifecycle.readout_issues(view, page, lifecycle.flow_of(view, page))


# ---- dry run ------------------------------------------------------------------------


def test_the_dry_run_lists_everything_and_writes_nothing(old):
    before = _bytes()
    dry = _ids()
    assert dry["_exit"] == 4 and _ids() == dry  # deterministic
    assert _bytes() == before
    data = dry["data"]
    ev, last = old["ev"], old["last"]
    assert _mapping(data) == {
        old["plan"]: PLAN,
        old["docs"][old["exec"]]: old["exec"],
        old["docs"][RES]: RES,
        ev: EV,
        old["appendix"]: f"{EV}-A",
    }
    assert set(data["mapping"]) == {
        "plan", "exec-plan", "result", "evidence", "evidence-appendix"
    }  # fmt: skip
    assert (data["idNotes"], data["blockers"], data["problems"]) == ([], [], [])
    after = data["counters"]["after"]
    assert after["doc"] == int(last[4:]) + 1  # the report above keeps its number
    assert after[f"ev:{PLAN}"] == 2 and after[f"ev:{EV}"] == 2
    said = {
        (m["table"], m["column"], m["key"], m["oldId"]): m["count"]
        for m in data["mentions"]
    }
    assert said[("doc_versions", "text", f"{last} v1", ev)] == 2
    assert said[("annotations", "body", f"{ev}/ANN-2", ev)] == 1
    assert not any(m["willBeReused"] for m in data["mentions"])
    text = invoke("project", "ids", PID).stdout
    assert f"{ev} -> {EV}" in text and data["planHash"] in text


def test_apply_needs_the_hash_of_the_current_plan(old):
    before = _bytes()
    assert _ids("--apply")["_exit"] == 2
    assert _ids("--apply", "--expected-plan-hash", "0" * 64)["_exit"] == 5
    assert _bytes() == before


# ---- applied ------------------------------------------------------------------------


def test_everything_that_named_a_page_still_finds_it(old):
    ev = old["ev"]
    receipts = receipts_of(old["exec"])
    assert [fresh for _, fresh in receipts.values()] == [True]
    files = [key for receipt, _ in receipts.values() for key in receipt["files"]]
    assert any(f"@docs/{ev}.md" in key for key in files)
    issues = _flow_issues()
    history = _rows("annotation_events")
    done = _apply()
    assert store_path(PID).with_name(done["backup"].rsplit("/", 1)[-1]).is_file()

    # Receipts are the same bytes and lead to the same pages: nothing is stale.
    assert receipts_of(old["exec"]) == receipts
    assert _flow_issues() == issues == []
    ok("plan", "close", PLAN, "--reason", "Done", "--authorization", "Close it")

    # New and old ids, and annotation addresses, name the page.
    for ident in (EV, ev, ev.lower()):
        shown = _run("ev", "label", "show", ident)
        assert shown["_exit"] == 0 and shown["data"]["ev"]["id"] == EV
    refs = _run("read", f"[[{ev}/ANN-1]]", f"{EV}/ANN-1", ev)["data"]["items"]
    assert [r["ref"]["ref"] for r in refs[:2]] == [f"{EV}/ANN-1"] * 2
    assert refs[0]["ref"]["href"].endswith(f"/ev/{EV}?ann={EV}%2FANN-1")
    with _store() as store:
        assert store.get("discussion_docs", ev)["doc_id"] == EV
        for ref in (f"{EV}/ANN-2", f"{ev}/ANN-2"):
            row = resolve_annotation(store, ref)
            assert row["scope_id"] == row["doc_id"] == EV
        # The text keeps what was written; the anchor's path is a key and moved.
        assert row["body"] == f"Second remark on {ev}."
        anchor = json.loads(row["anchor_json"])
        assert anchor == {"path": f"@docs/{EV}.md", "exact": ev}
        links = {
            r[0]
            for r in store.conn.execute(
                "SELECT dst FROM links WHERE src=? AND rel='raised-in'",
                (old["question"],),
            )
        }
        assert links == {PLAN, EV}
        kinds = dict(store.conn.execute("SELECT rec_id, kind FROM records"))
        assert kinds[PLAN] == "plan" and old["plan"] not in kinds
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
        assert store.allocate_doc_id() == f"DOC-{int(old['last'][4:]) + 1:04d}"

    # Event payloads are history.
    now = _rows("annotation_events")[: len(history)]
    strip = ("before", "after", "seq", "action", "at")
    assert [[r[k] for k in strip] for r in now] == [
        [r[k] for k in strip] for r in history
    ]

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    api = f"/api/research/projects/{PID}"
    for path in (f"ev/{EV}", f"ev/{ev}"):
        got = client.get(f"{api}/{path}", params={"annotations": True})
        assert got.status_code == 200, got.text
        assert got.json()["data"]["annotation"]["docId"] == EV
    for args in (("ev", "list"), ("doctor",), ("plan", "bundle", PLAN), ("check",)):
        text = invoke(*args, "--project", PID).stdout
        assert not any(f"{old[k]}" in text for k in ("ev", "plan", "appendix")), args

    # A link by a new or a replaced id is not a broken link.
    sink = checks.FindingSink()
    with open_view(PID) as view:
        note = entities.find_plan(view, PLAN)
        text = f"[[{EV}]] [[{ev}]] [[EV-{PLAN}-77]]"
        checks._check_links(
            view.snapshot, [dataclasses.replace(note, text=text)], sink, {}
        )
    broken = [f.message for f in sink.items if f.code == "LINK.UNRESOLVED"]
    assert broken == [f"link not found: [[EV-{PLAN}-77]]"]

    # A second run has nothing to do, and a new page takes the next number.
    again = _ids()
    assert again["_exit"] == 0 and again["data"]["nothingToDo"]


def _run(*args):
    return run(*args, "--project", PID)


def test_a_new_page_before_and_after_the_change_takes_the_next_number(old):
    with _store() as store, store.transaction():
        facts = PageFacts("evidence", None, PLAN)
        assert store.allocate_page_id(facts) == f"EV-{PLAN}-2"
    data = _apply()
    assert data["counters"]["after"][f"ev:{PLAN}"] == 3
    with _store() as store, store.transaction():
        assert store.allocate_page_id(facts) == f"EV-{PLAN}-3"


def test_reports_move_down_only_when_asked(old):
    ev, last = old["ev"], old["last"]
    gap = old["plan"]  # the first freed number
    floor = ("--compact-from", gap)
    dry = _ids(*floor)["data"]
    assert _mapping(dry)[last] == gap
    said = {(m["oldId"], m["reusedBy"], m["willBeReused"]) for m in dry["mentions"]}
    assert (ev, None, True) in said
    data = _apply(*floor)
    assert data["counters"]["after"]["doc"] == int(gap[4:]) + 1
    with _store() as store:
        assert store.get("discussion_docs", last)["doc_id"] == gap
        # The number names its new document; the page that had it, its own id.
        assert store.get("discussion_docs", gap)["slug"] == "last"
        assert resolve_annotation(store, f"{last}/ANN-1")["scope_id"] == gap
        assert resolve_annotation(store, f"{gap}/ANN-1")["scope_id"] == gap
    assert [fresh for _, fresh in receipts_of(old["exec"]).values()] == [True]
    assert _flow_issues() == []
    again = _ids(*floor)["data"]
    assert again["nothingToDo"] and not again["mentions"]
    assert again["summary"]["reusedIds"] == []


def test_reports_can_move_down_later(old):
    _apply()
    floor = ("--compact-from", old["plan"])
    dry = _ids(*floor)
    assert _mapping(dry["data"]) == {old["last"]: old["plan"]}
    _apply(*floor)
    assert [fresh for _, fresh in receipts_of(old["exec"]).values()] == [True]


def _labels(ident):
    with open_view(PID) as view:
        note = entities.find_by_id(view, "evidence", ident)
        state = lifecycle.state_of(view, note)
        flow = lifecycle.flow_of(view, entities.find_plan(view, PLAN))
        return state, flow["evidence"]


def test_registering_unchanged_evidence_again_keeps_its_review(old):
    ident = next(iter(receipts_of(old["exec"])))
    outputs = str(old["tmp"] / "outputs.json")
    again = ("ev", "register", ident, "--exec", old["exec"], "--from-file", outputs)
    # The label edit changed the page: this registration takes the labelled text.
    ok(*again)
    said = ("--authorization", "Use this label")
    ok("ev", "label", "commit", ident, *said)
    before = _labels(ident)
    assert before[0]["reviewedEvidence"]
    ok(*again)
    assert _labels(ident) == before  # so it was before the ids were replaced
    _apply()
    ok(*again)
    assert _labels(ident) == before


def test_a_plan_revision_can_reuse_evidence_registered_under_a_replaced_id(old):
    ident = next(iter(receipts_of(old["exec"])))
    outputs = str(old["tmp"] / "outputs.json")
    ok("ev", "register", ident, "--exec", old["exec"], "--from-file", outputs)
    ok("ev", "label", "commit", ident, "--authorization", "Use this label")
    receipt = _labels(ident)[1][ident]
    _apply()
    edit_doc(PLAN, lambda t: t + "\nApply it to a second case.\n")
    contract = {
        "deliverables": [
            {
                "id": "comparison",
                "question": "Does the run reproduce the result?",
                "files": ["curve"],
                "criteria": "Use the plotted return",
                "review": "agent",
            }
        ],
        "impact": {
            "exec": {old["exec"]: "reuse"},
            "evidence": {ident: "reuse"},
            "result": "reuse-body",
        },
    }
    with open_view(PID) as view:
        page = entities.find_plan(view, PLAN)
        proposed = lifecycle.proposal(view, page, contract)
    assert proposed["evidence"][ident] == receipt


# ---- moving the methodology documents down ------------------------------------------


@pytest.fixture
def mixed(tmp_path):
    """DOC numbers 1 and 4, 5, 7, 9 on analysis pages, 2, 3, 6, 8 on reports."""
    earlier = pytest.MonkeyPatch()
    earlier.setattr(
        AnnotationStore, "allocate_page_id", lambda self, facts: self.allocate_doc_id()
    )
    assert invoke("project", "init", PID, "--apply", "--json").exit_code == 0
    with _store() as store, store.transaction():
        store.create_round("toy", title="Toy")

    def page(name):
        with _store() as store, store.transaction():
            SqliteCarrier(store, actor="cli").create(
                kind="analysis", slug=name, title=name,
                data=f"---\ntype: research-analysis\n---\n# {name}\n".encode(),
            )  # fmt: skip

    page("stray")
    _report(tmp_path, "a", "First.")
    _report(tmp_path, "b", "Second.")
    page("page-4")
    page("page-5")
    _report(tmp_path, "c", "See [[DOC-0004]].")
    page("page-7")
    _report(tmp_path, "d", "See [[DOC-0004]], [[DOC-0004/ANN-1]] and [[DOC-0009]].")
    page("page-9")
    earlier.undo()
    _annotate("DOC-0004", "On the page.")
    _annotate("DOC-0006", "On the report.")
    return tmp_path


def _slugs():
    return {r["slug"]: r["doc_id"] for r in _rows("discussion_docs")}


def _reports():
    return {slug: ident for slug, ident in _slugs().items() if slug in "abcd"}


STAY = {"a": "DOC-0002", "b": "DOC-0003", "c": "DOC-0006", "d": "DOC-0008"}


@pytest.mark.parametrize(
    ("floor", "first_free", "moved"),
    [
        ("DOC-0004", 4, {"c": 4, "d": 5}),
        ("4", 4, {"c": 4, "d": 5}),
        ("doc-3", 4, {"c": 4, "d": 5}),  # b holds the floor number and keeps it
        ("DOC-0005", 5, {"c": 5, "d": 6}),  # the free number 4 stays a hole
        ("DOC-0006", 7, {"d": 7}),
        ("DOC-0050", 50, {}),
    ],
)
def test_only_reports_above_the_floor_move(mixed, floor, first_free, moved):
    dry = _ids("--compact-from", floor)["data"]
    expected = {**STAY, **{k: f"DOC-{n:04d}" for k, n in moved.items()}}
    said = dry["summary"]["methodologyDocuments"]
    assert said["floor"] == f"DOC-{int(floor[-2:].strip('-')):04d}"
    assert said["firstFree"] == f"DOC-{first_free:04d}"
    assert said["moved"] == len(moved)
    assert {(d["oldId"], d["newId"], d["title"]) for d in said["documents"]} == {
        (STAY[k], expected[k], k) for k in moved
    }
    after = _apply("--compact-from", floor)["counters"]["after"]
    assert _reports() == expected
    assert after["doc"] == max(int(i[4:]) for i in expected.values()) + 1
    with _store() as store:
        assert store.allocate_doc_id() == f"DOC-{after['doc']:04d}"


def test_a_supplement_moves_with_its_report(mixed):
    extra = mixed / "extra.md"
    extra.write_text(f"# Extra\n\n{AUTHOR}\nMore.\n", encoding="utf-8")
    parent = _report(mixed, "e", "With more.", "--supplement", str(extra))
    assert parent == "DOC-0010"
    mapping = _mapping(_ids("--compact-from", "4")["data"])
    assert (mapping[parent], mapping[f"{parent}-S01"]) == ("DOC-0006", "DOC-0006-S01")
    _apply("--compact-from", "4")
    with _store() as store:
        assert doc_ids.current_id(store.conn, f"{parent}/S01") == "DOC-0006-S01"


def test_no_report_moves_without_a_floor(mixed):
    dry = _ids()["data"]
    assert dry["summary"]["methodologyDocuments"] == {
        "floor": None, "firstFree": None, "moved": 0, "documents": []
    }  # fmt: skip
    assert _apply()["counters"]["after"]["doc"] == 9
    assert _reports() == STAY
    assert set(_slugs().values()) - set(STAY.values()) == {
        f"AN-000{n}" for n in range(1, 6)
    }


def test_a_floor_must_be_a_number(mixed):
    for floor in ("0", "PLAN-9A", "DOC-0004-S01", ""):
        assert _ids("--compact-from", floor)["_exit"] == 2, floor


def test_the_summary_says_which_ids_change_their_meaning(mixed):
    dry = _ids("--compact-from", "DOC-0004")["data"]
    summary = dry["summary"]
    assert summary["pagesRenamed"] == {"analysis": 5}
    assert (summary["blockers"], summary["problems"]) == (0, 0)
    reused = {r["id"]: r for r in summary["reusedIds"]}
    assert set(reused) == {
        "DOC-0004", "DOC-0005", "DOC-0006", "DOC-0007", "DOC-0008", "DOC-0009"
    }  # fmt: skip
    four = reused["DOC-0004"]
    assert four["was"] == {"id": "AN-0002", "title": "page-4"}
    assert four["becomes"] == {"oldId": "DOC-0006", "title": "c"}
    assert [(m["key"], m["count"]) for m in four["mentions"]] == [
        ("DOC-0004/ANN-1", 1), ("DOC-0006 v1", 1), ("DOC-0008 v1", 2)
    ]  # fmt: skip
    assert reused["DOC-0006"]["was"] == {"id": "DOC-0004", "title": "c"}
    assert reused["DOC-0006"]["becomes"] is None  # a later document takes it
    text = invoke("project", "ids", PID, "--compact-from", "4").stdout
    head = text.split("planHash")[0]
    assert text.startswith("SUMMARY")
    assert 'DOC-0004: was AN-0002 "page-4", becomes "c" (DOC-0006)' in head
    assert "floor DOC-0004, first free number DOC-0004" in head


def test_a_later_move_reports_ids_an_earlier_run_replaced(mixed):
    _apply()
    dry = _ids("--compact-from", "4")["data"]
    reused = {r["id"]: r for r in dry["summary"]["reusedIds"]}
    assert reused["DOC-0004"]["was"] == {"id": "AN-0002", "title": "page-4"}
    assert [m["count"] for m in reused["DOC-0004"]["mentions"]] == [1, 1, 2]


def _hrefs(text):
    with open_view(PID) as view:
        return re.findall(r'href="([^"]*)"', render_markdown(text, view))


def test_a_number_that_is_used_again_opens_its_new_document(mixed):
    page = f"/p/{PID}/methodology/doc"
    assert _hrefs("[[DOC-0004]]")[0].endswith("/note/page-4")
    _apply("--compact-from", "4")
    link, ann = _hrefs("[[DOC-0004]] [[DOC-0004/ANN-1]]")
    assert link.endswith(f"{page}/DOC-0004")
    assert ann.endswith(f"{page}/DOC-0004?ann=DOC-0004%2FANN-1")
    with _store() as store:
        row = resolve_annotation(store, "DOC-0004/ANN-1")
        assert row["body"] == "On the report."
        assert resolve_annotation(store, "AN-0002/ANN-1")["body"] == "On the page."
    # A replaced number that nothing took again still leads to its page.
    assert _hrefs("[[DOC-0009]]")[0].endswith("/note/page-9")
    # DOC-0006 was a report's number only; it never named a page.
    assert _hrefs("[[DOC-0006]]")[0].endswith(f"{page}/DOC-0004")


def test_a_new_report_that_takes_a_replaced_number_wins_the_link(mixed):
    _apply()
    assert _hrefs("[[DOC-0009]]")[0].endswith("/note/page-9")
    assert _report(mixed, "e", "A later report.") == "DOC-0009"
    assert _hrefs("[[DOC-0009]]")[0].endswith("/methodology/doc/DOC-0009")


def test_a_number_two_documents_had_leads_to_the_last_one(mixed):
    _apply()
    assert _report(mixed, "e", "A later report.") == "DOC-0009"
    _apply("--compact-from", "4")  # c, d, e -> 4, 5, 6
    with _store() as store:
        assert doc_ids.current_id(store.conn, "DOC-0009") == "DOC-0006"
    assert _hrefs("[[DOC-0009]]")[0].endswith("/methodology/doc/DOC-0006")


# ---- ids stored inside other values -------------------------------------------------


def test_landmark_pins_and_ingest_keys_follow_the_document(mixed):
    edit = dict(
        base_sha="b" * 64, edited_sha="e" * 64, hunk_no=1, body="An edit.", anchor={},
        base_seq=1, edited_seq=1,
    )  # fmt: skip
    pins = ["DOC-0004", "w1:DOC-0004", "Guide"]
    with _store() as store, store.transaction():
        shas = {r["doc_id"]: r["current_sha256"] for r in store.rows("discussion_docs")}
        for ident in ("DOC-0004", "DOC-0006"):
            assert store.ingest(ident, **{**edit, "base_sha": shas[ident]})
        store.meta_set("landmark_pins", json.dumps(pins))
    data = _apply("--compact-from", "4")
    assert not any(m["column"] == "ingest_key" for m in data["mentions"])
    with _store() as store, store.transaction():
        assert json.loads(store.meta_get("landmark_pins")) == [
            "AN-0002", "Guide", "w1:DOC-0004"
        ]  # fmt: skip
        for old_id, ident in (("DOC-0004", "AN-0002"), ("DOC-0006", "DOC-0004")):
            retried = {**edit, "base_sha": shas[old_id]}
            assert store.ingest(ident, **retried) is None


def test_mentions_in_decisions_and_todos_are_listed(mixed):
    ok(
        "decision", "new", "--scope", "research", "--title", "Keep it", "--layer",
        "research", "--decided", "As DOC-0004 says.", "--reason", "See DOC-0004.",
    )  # fmt: skip
    ok("todo", "add", "Read DOC-0009 again", "--owner", "user")
    dry = _ids()["data"]
    said = {
        (m["store"], m["column"], m["oldId"]): m["count"]
        for m in dry["mentions"]
        if m["store"] != "annotations"
    }
    assert said == {
        ("decisions", "decided", "DOC-0004"): 1,
        ("decisions", "reason", "DOC-0004"): 1,
        ("todos", "text", "DOC-0009"): 1,
    }
    assert any("workflow" in line for line in dry["notScanned"])
    text = invoke("project", "ids", PID).stdout
    assert all(line in text for line in dry["notScanned"])


def test_a_store_that_cannot_be_read_is_named_as_not_scanned(mixed):
    store_path(PID).with_name("todos.sqlite").write_bytes(b"not a database" * 100)
    dry = _ids()["data"]
    assert any(line.startswith("todos.sqlite") for line in dry["notScanned"])


@pytest.mark.parametrize("plan", [PLAN, "PLAN-002"])
def test_a_ruling_can_be_proposed_in_a_plan_page(old, plan):
    _apply()
    if plan != PLAN:  # a new page has no record until something refers to it
        ok("new", "plan", "--id", plan, "--title", "Next")
        assert plan not in {r["rec_id"] for r in _rows("records")}
    text = old["tmp"] / "ruling.txt"
    text.write_text("Report every seed.")
    made = ok(
        "methodology", "ruling", "propose", "--set", "constraints", "--title", "Seeds",
        "--text-file", str(text), "--topic", plan, "--agent", "test-model",
    )  # fmt: skip
    assert _rows("ruling_texts")[0]["proposed_in"] == plan, made
    # A plan record without a page is still not a place to propose in.
    from expnote.research import methodology_store as ms
    from expnote.research.errors import ResearchError

    with _store() as store:
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES('PLAN-9A', 'plan', '', '2026-01-01', 'system')"
        )
        with pytest.raises(ResearchError):
            ms._proposed_in(store, "PLAN-9A")


def test_a_problem_rolls_the_whole_change_back(old, monkeypatch):
    dry = _ids()["data"]
    rows = _rows("discussion_docs")
    monkeypatch.setattr(
        project_ids, "ID_COLUMNS",
        tuple(c for c in project_ids.ID_COLUMNS if c != ("doc_versions", "doc_id")),
    )  # fmt: skip
    failed = _ids("--apply", "--expected-plan-hash", dry["planHash"])
    assert failed["_exit"] == 5 and "foreign key" in str(failed)
    assert _rows("discussion_docs") == rows and _rows("doc_id_aliases") == []


def test_an_older_export_keeps_the_new_ids(old):
    # The JSONL restore refuses a store with methodology records; drop them here.
    with _store() as store:
        exported = annotation_export.parse_export(annotation_export.export_bytes(store))
    assert any(r["doc_id"] == old["ev"] for r in exported["discussion_docs"])
    _apply("--compact-from", old["plan"])
    with _store() as store:
        counter = dict(store.conn.execute("SELECT name, next_no FROM counters"))
        ids = {r["doc_id"] for r in store.rows("discussion_docs")}
        moved = annotation_export._apply_replaced_ids(store, exported)
        assert {r["doc_id"] for r in moved["discussion_docs"]} == ids
        assert {r["doc_id"] for r in moved["annotations"]} <= ids
        assert "doc" not in {r["name"] for r in moved["counters"]}
        assert len(moved["doc_id_aliases"]) == len(store.rows("doc_id_aliases"))
        # An export of now is read as it is.
        fresh = annotation_export.parse_export(annotation_export.export_bytes(store))
        assert annotation_export._apply_replaced_ids(store, fresh) == fresh
        assert counter["doc"] == int(old["plan"][4:]) + 1


# ---- the columns --------------------------------------------------------------------


def test_every_reference_to_a_document_or_record_is_rewritten():
    """A new column that references one of these tables must be added to the list."""
    own = {  # the records of other kinds: their ids are never document ids
        "findings", "method_decisions", "questions", "risks", "rulings", "plan_links",
    }  # fmt: skip
    known = set(project_ids.ID_COLUMNS) | {
        ("user_words", "archive_ref"),  # an archive, never a document
    }
    with AnnotationStore.memory() as store:
        for (table,) in store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            for row in store.conn.execute(f'PRAGMA foreign_key_list("{table}")'):
                target, column, to = row[2], row[3], row[4]
                if to in ("doc_id", "rec_id") and target in (
                    "discussion_docs", "doc_versions", "records",
                ) and table not in own:  # fmt: skip
                    assert (table, column) in known
        for table, column in project_ids.ID_COLUMNS + project_ids.JSON_COLUMNS:
            store.conn.execute(f"SELECT {column} FROM {table}")


def test_the_store_of_the_previous_schema_is_migrated_without_new_ids(old):
    path = store_path(PID)
    ids = [r["doc_id"] for r in _rows("discussion_docs")]
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE doc_id_aliases")
    conn.execute("UPDATE meta SET value='27' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    dry = _ids()  # reads the old schema without migrating the file
    assert dry["_exit"] == 4
    assert sqlite3.connect(path).execute(
        "SELECT value FROM meta WHERE key='schema_version'"
    ).fetchone() == ("27",)
    assert [r["doc_id"] for r in _rows("discussion_docs")] == ids
    assert path.with_name(path.name + ".v27.bak").is_file()
    assert _rows("doc_id_aliases") == []
    assert annotation_store.SCHEMA_VERSION == 30
    assert _ids()["data"]["planHash"] == dry["data"]["planHash"]

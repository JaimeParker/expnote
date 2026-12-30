"""Result reviews, repair, and methodology close gates."""

import fcntl
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
import yaml
from minivault import build_vault
from readkit import register, run
from test_discussion_v3 import web
from test_gates import (
    CONFIRMED,
    PLAN,
    PLAN_STEM,
    add_decision,
    confirmed_plan,
    ev_text,
    put,
    result_text,
)
from test_methodology_export import bundle_files, second_project
from test_plan_loop_gate1 import AT, PREDICTION, m

from expnote.research import methodology_plan, writeback, writes
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.decision_store import DecisionStore
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project

RES = "RES-PLAN-910A"
AGENT = "agent:placeholder"


def result_note(status="confirmed", *, extra=""):
    return result_text(status, extra=extra).replace(
        "evidence: []", 'evidence: ["[[comparison]]"]'
    )


@pytest.fixture
def world(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project, "--quiet-window-seconds", "0")
    add_decision(project, 9, CONFIRMED, f"[[{PLAN_STEM}]]")
    confirmed_plan(project)
    put(project, "evidence/comparison.md", ev_text("labelled").replace(
        "figures: []", "legacy: true\nlabelled_by: user\nlabelled_on: 2026-01-02",
    ))
    put(
        project, "results/r1.md",
        result_note(extra="reviewed_by: user\nreviewed_on: 2026-01-02\n"
                    "deviation_impact: none\n"),
    )
    return project


def decision(store, *, decided=True):
    ident = ms.new_decision(
        store, title="Placeholder comparison", question="Which setting?",
        options=[("a", "First"), ("b", "Second")], by=AGENT,
    )
    if decided:
        ms.answer_decision(store, ident, "a", by=ms.quoted("First.", relayed_by=AGENT))
    return ident


def link_plan(*targets, requested=False):
    opts = (
        ("request", PLAN, "--quote", "Please run this study.") if requested
        else ("link", PLAN, "--prediction", PREDICTION)
    )
    return m("plan", *opts, *(arg for t in targets for arg in ("--tests", t)),
             apply=True)


def close(path="close", *, apply=True, force=False):
    if path == "advance":
        args = ("--to", "closed", "--decision", "9")
    else:
        args = ("--reason", "Study complete.", "--authorization", "Close the study.")
    return run("plan", path, PLAN, *args, *(("--force",) if force else ()),
               *(("--apply",) if apply else ()))


def sync(*args, apply=False, group="methodology"):
    return run(group, "review", "--sync", *args, *(("--apply",) if apply else ()))


def checks():
    for args in (("methodology", "check"), ("check",)):
        result = run(*args)
        data = result["data"]
        yield result["_exit"], [*data["findings"], *data.get("newCodes", [])]


def select(sql, *params):
    with AnnotationStore.open("mockid") as store:
        return [tuple(row) for row in store.conn.execute(sql, params)]


def finding(*, source=None, attach=True):
    ref = source or {"kind": "plan-material", "plan_part": "result", "target": RES}
    return m(
        "finding", "add", "--statement", "The measures agreed.", "--grade", "toy",
        "--source", json.dumps(ref), *(("--plan", PLAN) if attach else ()), apply=True,
    )["data"]["finding"]["id"]


def review_pass():
    return run("res", "review", RES, "--verdict", "pass", "--deviation-impact", "none",
               "--authorization", "Pass the result.", "--apply")


def test_pass_records_marks_once_and_round_trips(world, tmp_path):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
        opened = decision(store, decided=False)
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    link_plan(dsn, qst, opened)
    put(world, "results/r1.md", result_note("first-read"))
    before = select("SELECT * FROM user_words")
    done = review_pass()
    assert done["_exit"] == 0, done

    marks = select("SELECT rec_id, source, reason, marked_by FROM review_marks")
    assert {r[0] for r in marks} == {dsn, qst}
    assert all(p == PLAN and PLAN in why and RES in why and why.isascii()
               and by == "system" for _, p, why, by in marks)
    assert select("SELECT status FROM method_decisions WHERE rec_id=?", dsn) == [
        ("review",)
    ]
    assert select("SELECT actor, words_id FROM record_events WHERE action='flag'") == [
        ("system", None)
    ]
    assert select("SELECT * FROM user_words") == before
    assert sync(apply=True)["_exit"] == 0
    assert select("SELECT rec_id, source, reason, marked_by FROM review_marks") == marks

    first, second = tmp_path / "first", tmp_path / "second"
    export = ("methodology", "export", "--exported-at", AT, "--apply", "--dest")
    assert run(*export, first)["_exit"] == 0
    target = second_project(tmp_path)
    assert run("methodology", "restore-export", first, "--project", target,
               "--apply")["_exit"] == 0
    restored = AnnotationStore.open_for_preview(target)
    with restored as store:
        assert [tuple(r) for r in store.conn.execute(
            "SELECT rec_id, source, reason, marked_by FROM review_marks ORDER BY rec_id"
        )] == list(marks)
        assert [tuple(r) for r in store.conn.execute(
            "SELECT status FROM method_decisions WHERE rec_id=?", (dsn,)
        )] == [("review",)]
    assert run(*export, second, "--project", target)["_exit"] == 0
    assert bundle_files(first) == bundle_files(second)

    m("decision", "answer", dsn, "--option", "a", "--quote",
      "Keep the first option.", apply=True)
    assert sync(apply=True)["data"]["items"] == []
    assert select("SELECT status FROM method_decisions WHERE rec_id=?", dsn) == [
        ("decided",)
    ]


@pytest.mark.parametrize("repair", ["sync", "close", "advance"])
def test_repair_a_committed_result_without_marks(world, repair):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
        qst = ms.new_question(store, text="How reliable is it?", by=AGENT)
    link_plan(dsn, qst)
    if repair != "sync":
        finding()  # unresolved, so the close is refused after the repair
    for code, rows in checks():
        assert code == 1, rows
        missing = {
            row["where"] for row in rows
            if row["code"] == "LOOP.REVIEW_MARK_MISSING" and row["level"] == "FAIL"
        }
        assert missing == {dsn, qst}

    before = select("SELECT * FROM user_words")
    preview = sync()
    assert preview["_exit"] == 4, preview
    assert {item["id"] for item in preview["data"]["items"]} == {dsn, qst}
    assert not select("SELECT * FROM review_marks")
    if repair == "sync":
        result = sync("--agent", "placeholder", apply=True, group="discuss")
        assert result["_exit"] == 0, result
        assert set(select("SELECT DISTINCT marked_by FROM review_marks")) == {(AGENT,)}
    else:
        dry = close(repair, apply=False)
        assert dry["error"]["code"] == "LOOP.FINDING_UNRESOLVED", dry
        assert not select("SELECT * FROM review_marks")
        refused = close(repair)
        assert refused["error"]["code"] == "LOOP.FINDING_UNRESOLVED", refused
    assert len(select("SELECT * FROM review_marks")) == 2
    assert select("SELECT status FROM method_decisions WHERE rec_id=?", dsn) == [
        ("review",)
    ]
    assert select("SELECT * FROM user_words") == before
    for code, rows in checks():
        assert code == 0, [row for row in rows if row["level"] == "FAIL"]


def test_a_returned_result_records_no_marks(world):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
    link_plan(dsn)
    put(world, "results/r1.md", result_note("first-read"))
    returned = run("res", "review", RES, "--verdict", "return", "--remarks",
                   "Revise the second comparison.", "--authorization",
                   "Return it for another look.", "--apply")
    assert returned["_exit"] == 0, returned
    assert not select("SELECT * FROM review_marks")
    assert select("SELECT status FROM method_decisions WHERE rec_id=?", dsn) == [
        ("decided",)
    ]


@pytest.mark.parametrize("path", ["close", "advance", "gui"])
@pytest.mark.parametrize("requested", [False, True])
def test_a_tested_plan_closes_without_a_finding(world, path, requested):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
    link_plan(dsn, requested=requested)
    result = gui_close(world) if path == "gui" else close(path)
    assert result["ok"], result
    assert not [w for w in result["warnings"] if w["code"].startswith("LOOP.")]
    # The Decision it tested is still handed to the user for review.
    assert select("SELECT status FROM method_decisions WHERE rec_id=?", dsn) == [
        ("review",)
    ]
    for code, rows in checks():
        assert code == 0, [row for row in rows if row["level"] == "FAIL"]
        assert not [row for row in rows if row["code"].startswith("LOOP.")]


def test_a_retracted_finding_does_not_block_the_close(world):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    link_plan(qst)
    one = finding()
    m("finding", "retract", one, "--reason", "Redundant.", apply=True)
    result = close()
    assert result["_exit"] == 0, result


@pytest.mark.parametrize("path", ["close", "advance"])
@pytest.mark.parametrize("resolution", ["supports", "contradicts", "raised-in",
                                        "no-consequence"])
def test_tested_plan_close_gate(world, path, resolution):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    link_plan(qst, requested=resolution == "contradicts")
    one, two = finding(), finding()
    if path == "close":
        forced = close(path, force=True)
        assert forced["error"]["code"] == "LOOP.FINDING_UNRESOLVED", forced
    refused = close(path)
    assert refused["error"]["code"] == "LOOP.FINDING_UNRESOLVED", refused
    assert refused["error"]["details"]["findings"] == [one, two]
    m("finding", "retract", two, "--reason", "Redundant.", apply=True)
    if resolution == "raised-in":
        m("question", "new", "--text", "Why did it recur?", "--raised-in", one,
          apply=True)
    elif resolution == "no-consequence":
        m("finding", "no-consequence", one, "--reason", "Already known.", apply=True)
        assert select("SELECT words_id FROM record_events "
                      "WHERE action='no-consequence'") == [(None,)]
    else:
        m("link", "add", one, resolution, qst, apply=True)
    result = close(path)
    assert result["_exit"] == 0, result


@pytest.mark.parametrize("path", ["close", "advance"])
@pytest.mark.parametrize("findings", [False, True])
def test_user_plan_without_live_tests_only_warns_of_an_unresolved_finding(
    world, path, findings,
):
    link_plan(requested=True)
    if findings:
        finding()
    result = close(path)
    assert result["_exit"] == 0, result
    reminder = "LOOP.USER_PLAN_REMINDER"
    assert (reminder in {w["code"] for w in result["warnings"]}) is findings
    for code, rows in checks():
        assert code == 0, [row for row in rows if row["level"] == "FAIL"]
        assert ((reminder, "WARN") in {
            (row["code"], row["level"]) for row in rows
        }) is findings


@pytest.mark.parametrize("path", ["close", "advance"])
def test_unlinked_close_and_withdraw(world, path):
    result = close(path)
    assert result["error"]["code"] == "LOOP.PLAN_UNLINKED", result
    assert "methodology plan link" in result["error"]["remediation"]
    result = close("withdraw")
    assert result["_exit"] == 0, result


def test_exempt_plan_never_triggers_review_or_close_gate(world):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
    link_plan(dsn)
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("INSERT INTO plan_exemptions VALUES (?,?)", (PLAN, AT))
    put(world, "results/r1.md", result_note("first-read"))
    assert review_pass()["_exit"] == 0
    assert not select("SELECT * FROM review_marks")
    assert sync()["data"]["items"] == []
    assert sync(apply=True)["data"]["items"] == []
    for code, rows in checks():
        assert code == 0, [row for row in rows if row["level"] == "FAIL"]
        assert not [row for row in rows if row["code"].startswith("LOOP.")]
    result = close()
    assert result["_exit"] == 0, result
    assert not [warn for warn in result["warnings"] if warn["code"].startswith("LOOP.")]


def test_generic_produced_link_requires_same_source(world, tmp_path):
    link_plan(requested=True)
    note = tmp_path / "note.md"
    note.write_text("# Placeholder\n", encoding="utf-8")
    unsupported = finding(
        source={"kind": "markdown", "target": str(note)}, attach=False
    )
    args = ("link", "add", PLAN, "produced", unsupported)
    for apply in (False, True):
        refused = m(*args, apply=apply, code=2)
        assert refused["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert not select("SELECT * FROM links WHERE rel='produced'")
    supported = finding(attach=False)
    m("link", "add", PLAN, "produced", supported, apply=True)


def test_a_produced_link_to_an_exempt_plan_is_refused(world):
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("INSERT INTO plan_exemptions VALUES (?,?)", (PLAN, AT))
    found = finding(attach=False)
    refused = m("link", "add", PLAN, "produced", found, apply=True, code=5)
    assert refused["error"]["code"] == "PLAN_EXEMPT", refused
    assert not select("SELECT * FROM links WHERE rel='produced'")


def test_warning_codes_are_non_blocking_in_both_checks(world, monkeypatch):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
        qst = ms.new_question(store, text="Will it recur?", by=AGENT)
        recent = ms.new_question(store, text="Was it measured?", by=AGENT)
        risk = ms.add_risk(store, statement="The count may vary.",
                           fallback="Repeat the study.", by=AGENT)
        store.conn.execute("UPDATE records SET created_at=? WHERE rec_id IN (?,?)",
                           ("2000-01-01", qst, recent))
        ms.add_link(store, recent, "depends-on", dsn, by=AGENT)
        ms.remove_link(store, recent, "depends-on", dsn, by=AGENT, reason="Revised.")
        with monkeypatch.context() as patch:
            patch.setattr(ms, "now_iso", lambda: "2000-01-01T00:00:00Z")
            ms._flag(store, dsn, "Review the result.", None, "system")
        store.conn.execute(
            "INSERT INTO records(rec_id,kind,title,created_at,created_by) "
            "VALUES('toy','topic','Placeholder',?,'system')", (AT,),
        )
        for i in range(16):
            rec = ms.propose_ruling(
                store, set_key="subject", title=f"Placeholder {i}",
                body="Use a sample.",
                proposed_in="toy", by=AGENT,
            )
            text_id = store.conn.execute(
                "SELECT text_id FROM ruling_texts WHERE rec_id=?", (rec,)
            ).fetchone()[0]
            ms.approve_ruling(store, rec, text_id=text_id,
                              by=ms.quoted("Use a sample.", relayed_by=AGENT))
    link_plan(requested=True)
    finding()
    assert close()["_exit"] == 0
    expected = {
        ("METHOD.DECISION_NO_FINDING", dsn), ("METHOD.QUESTION_STALE", qst),
        ("METHOD.RISK_NO_LINK", risk), ("METHOD.ORPHAN", risk),
        ("METHOD.RULING_SOFT_LIMIT", "rulings"), ("LOOP.REVIEW_OPEN", dsn),
        ("LOOP.USER_PLAN_REMINDER", PLAN),
    }
    for code, rows in checks():
        assert code == 0, [row for row in rows if row["level"] == "FAIL"]
        warnings = {
            (row["code"], row["where"]) for row in rows if row["level"] == "WARN"
        }
        assert expected <= warnings
        assert ("METHOD.QUESTION_STALE", recent) not in warnings


@pytest.mark.parametrize("apply", [False, True])
def test_respond_produced_links_validate_the_plan_and_source(world, tmp_path, apply):
    topic = "20260102_placeholder"
    setup = run("methodology", "topic", "new", topic, "--title",
                "Placeholder topic", "--apply")
    assert setup["_exit"] == 0, setup
    link_plan(requested=True)
    note = tmp_path / "citation.md"
    note.write_text("# Placeholder citation", encoding="utf-8")
    unsupported = finding(
        source={"kind": "markdown", "target": str(note)}, attach=False
    )
    supported = finding(attach=False)
    batch = tmp_path / "response.yaml"

    def respond(finding_id, plan_id=PLAN):
        batch.write_text(
            yaml.safe_dump({"links": [[plan_id, "produced", finding_id]]}),
            encoding="utf-8",
        )
        return run(
            "methodology", "respond", batch, "--topic", topic, "--agent", "placeholder",
            *(("--apply",) if apply else ()),
        )

    refused = respond(unsupported)
    assert refused["_exit"] == 2, refused
    assert refused["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert not select("SELECT * FROM links WHERE rel='produced'")
    succeeded = respond(supported)
    assert succeeded["_exit"] == (0 if apply else 4), succeeded
    exempt_plan = "PLAN-900B"
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(
            "INSERT INTO plan_exemptions VALUES (?,?)", (exempt_plan, AT)
        )
    refused = respond(unsupported, exempt_plan)
    assert refused["_exit"] == 5, refused
    assert refused["error"]["code"] == "PLAN_EXEMPT"


@pytest.mark.parametrize("path", ["close", "advance"])
def test_removing_the_last_plan_citation_blocks_close(world, tmp_path, path):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    link_plan(qst)
    valid = finding()
    rec_id = finding()
    m("finding", "no-consequence", valid, "--reason", "Already known.", apply=True)
    m("finding", "no-consequence", rec_id, "--reason", "Already known.", apply=True)
    note = tmp_path / "citation.md"
    note.write_text("# Placeholder citation", encoding="utf-8")
    m("source", "add", rec_id, "--kind", "markdown", "--target", str(note), apply=True)
    [(ref_id,)] = select(
        "SELECT ref_id FROM source_refs WHERE rec_id=? AND kind='plan-material'", rec_id
    )
    m("source", "remove", ref_id, "--reason", "Wrong attribution.", apply=True)
    refused = close(path)
    assert refused["_exit"] == 5, refused
    assert refused["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    assert rec_id in refused["error"]["message"]


@pytest.mark.parametrize("path", ["close", "advance"])
def test_withdrawn_test_target_still_requires_resolved_findings(world, path):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store, decided=False)
    link_plan(dsn, requested=True)
    with AnnotationStore.open("mockid") as store:
        ms.withdraw_decision(store, dsn, by=AGENT, reason="Placeholder withdrawal.")
    finding()
    result = close(path)
    assert result["error"]["code"] == "LOOP.FINDING_UNRESOLVED", result


@pytest.mark.parametrize("repair", ["pass", "sync"])
def test_converted_question_gets_its_review_mark(world, repair):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
        dsn = decision(store, decided=False)
        ms.convert_question(store, qst, to=dsn, by=AGENT)
    link_plan(qst)
    if repair == "pass":
        put(world, "results/r1.md", result_note("first-read"))
        assert review_pass()["_exit"] == 0
    else:
        for code, rows in checks():
            assert code == 1
            assert any(
                row["code"] == "LOOP.REVIEW_MARK_MISSING"
                and row["where"] == qst and row["level"] == "FAIL"
                for row in rows
            )
        assert [item["id"] for item in sync()["data"]["items"]] == [qst]
        assert sync(apply=True)["_exit"] == 0
    assert select("SELECT rec_id, source FROM review_marks") == [(qst, PLAN)]
    empty = sync()
    assert empty["_exit"] == 4 and empty["data"]["items"] == []
    empty = sync(apply=True)
    assert empty["_exit"] == 0 and empty["data"]["items"] == []


@pytest.mark.parametrize(
    ("error", "exit_code", "error_code"),
    [
        (
            sqlite3.OperationalError("database is readonly"),
            5,
            "LOOP.REVIEW_MARK_MISSING",
        ),
        (OSError("placeholder write failure"), 5, "LOOP.REVIEW_MARK_MISSING"),
        (
            ResearchError("ENV_WRITE_LOCKED", "store is locked", exit_code=6),
            6,
            "ENV_WRITE_LOCKED",
        ),
    ],
)
def test_review_sync_io_failure_after_pass_keeps_applied_result(
    world, monkeypatch, error, exit_code, error_code
):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
    link_plan(dsn)
    put(world, "results/r1.md", result_note("first-read"))

    def fail(*args, **kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(methodology_plan, "sync_review_marks", fail)
        done = review_pass()
        assert done["_exit"] == 0 and done["data"]["applied"], done
        warning = next(
            w for w in done["warnings"] if w["code"] == "LOOP.REVIEW_MARK_MISSING"
        )
        assert "expnote methodology review --sync --apply" in warning["remediation"]
        assert "expnote methodology review --sync --apply" in warning["message"]
        for refused in (sync(apply=True), close(), close("advance")):
            assert refused["_exit"] == exit_code, refused
            assert refused["error"]["code"] == error_code
            assert "review --sync --apply" in refused["error"]["remediation"]
    assert "status: confirmed" in (world / "results/r1.md").read_text(encoding="utf-8")
    assert not select("SELECT * FROM review_marks")
    assert sync(apply=True)["_exit"] == 0
    assert select("SELECT rec_id FROM review_marks") == [(dsn,)]


def test_review_sync_preview_store_io_failure_is_structured(world, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("placeholder read failure")

    monkeypatch.setattr(methodology_plan, "missing_review_marks", fail)
    with AnnotationStore.open("mockid"):
        pass
    refused = sync()
    assert refused["_exit"] == 5, refused
    assert refused["error"]["code"] == "LOOP.REVIEW_MARK_MISSING"
    assert "review --sync --apply" in refused["error"]["remediation"]


def gui_close(world):
    client, headers = web()
    path = world / "plans" / f"{PLAN_STEM}.md"
    token = hashlib.sha256(path.read_bytes()).hexdigest()
    return client.post(
        f"/api/research/projects/mockid/plans/{PLAN}/close",
        json={"reason": "Study complete.", "expectedSha256": token}, headers=headers,
    ).json()


@pytest.mark.parametrize("path", ["close", "advance", "gui"])
@pytest.mark.parametrize("unresolve_before_commit", [False, True])
def test_close_checks_and_commits_under_the_methodology_lock(
    world, monkeypatch, path, unresolve_before_commit,
):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    link_plan(qst)
    rec_id = finding()
    m("finding", "no-consequence", rec_id, "--reason", "Already known.", apply=True)
    assert sync(apply=True)["_exit"] == 0
    context = writeback.WriteContext.for_project(open_project("mockid"))
    plan_changes = writes.plan_changes
    apply_one = writeback._apply_one
    transaction = DecisionStore.transaction
    writes_checked = []
    commits_checked = []

    def race(*args, **kwargs):
        with writeback.write_lock(context), AnnotationStore.open("mockid") as store:
            ms.clear_no_consequence(store, rec_id, by=AGENT)
        return plan_changes(*args, **kwargs)

    def require_lock():
        lock_path = writeback.research_state_dir() / context.vault_key.replace("/", "_")
        with (lock_path / "write.lock").open("rb") as lock:
            with pytest.raises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def apply_under_lock(ctx, *args, **kwargs):
        require_lock()
        writes_checked.append(1)
        return apply_one(ctx, *args, **kwargs)

    @contextmanager
    def commit_under_lock(store):
        before = len(writes_checked)
        with transaction(store):
            yield
            if len(writes_checked) != before:
                require_lock()
                commits_checked.append(1)

    if unresolve_before_commit:
        monkeypatch.setattr(writes, "plan_changes", race)
    else:
        monkeypatch.setattr(writeback, "_apply_one", apply_under_lock)
        monkeypatch.setattr(DecisionStore, "transaction", commit_under_lock)
    result = gui_close(world) if path == "gui" else close(path)
    if unresolve_before_commit:
        assert result["error"]["code"] == "LOOP.FINDING_UNRESOLVED", result
    else:
        assert result["ok"] and writes_checked, result
        if path != "advance":
            assert commits_checked


@pytest.mark.parametrize("with_wal", [False, True])
def test_both_checks_read_a_wal_store_in_a_read_only_directory(
    world, tmp_path, with_wal
):
    with AnnotationStore.open("mockid") as store:
        qst = ms.new_question(store, text="Does it recur?", by=AGENT)
    path = store_path("mockid")
    assert not Path(f"{path}-wal").exists()
    if with_wal:
        base = tmp_path / "store-before-link.sqlite"
        pending = tmp_path / "pending-wal"
        wal = Path(f"{path}-wal")
        shutil.copyfile(path, base)
        with closing(sqlite3.connect(path)) as reader:
            reader.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            link_plan(qst)
            assert wal.stat().st_size > 0
            shutil.copyfile(wal, pending)
        shutil.copyfile(base, path)
        shutil.copyfile(pending, wal)
    assert not Path(f"{path}-shm").exists()
    path.chmod(0o444)
    path.parent.chmod(0o555)
    try:
        for code, rows in checks():
            assert code == (1 if with_wal else 0), rows
            assert any(
                row["code"] == "LOOP.REVIEW_MARK_MISSING" and row["where"] == qst
                for row in rows
            ) is with_wal
        assert not Path(f"{path}-shm").exists()
    finally:
        path.parent.chmod(0o755)
        path.chmod(0o600)


def _corrupt_table_page(path, table):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        rootpage = conn.execute(
            "SELECT rootpage FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()[0]
    raw = bytearray(path.read_bytes())
    start = (rootpage - 1) * page_size
    raw[start : start + page_size] = b"\xff" * page_size
    path.write_bytes(raw)


@pytest.mark.parametrize("args", [("methodology", "check"), ("check",)])
def test_open_failure_is_a_typed_diagnostic(world, args):
    with AnnotationStore.open("mockid"):
        pass
    path = store_path("mockid")
    path.chmod(0o000)
    try:
        result = run(*args)
        assert result["_exit"] == 5, result
        assert result["error"]["code"] == "LOOP.PLAN_STORE_UNREADABLE"
        assert result["error"]["remediation"]
    finally:
        path.chmod(0o600)


@pytest.mark.parametrize("args", [("methodology", "check"), ("check",)])
def test_corrupt_meta_page_is_a_typed_diagnostic(world, args):
    with AnnotationStore.open("mockid"):
        pass
    _corrupt_table_page(store_path("mockid"), "meta")
    result = run(*args)
    assert result["_exit"] == 5, result
    assert result["error"]["code"] == "LOOP.PLAN_STORE_UNREADABLE"
    assert result["error"]["remediation"]


def test_corrupt_review_marks_page_returns_structured_output(world):
    with AnnotationStore.open("mockid") as store:
        dsn = decision(store)
    link_plan(dsn)
    put(world, "results/r1.md", result_note("first-read"))
    _corrupt_table_page(store_path("mockid"), "review_marks")
    done = review_pass()
    assert done["_exit"] == 0 and done["data"]["applied"], done
    assert "status: confirmed" in (world / "results/r1.md").read_text(encoding="utf-8")
    warning = next(
        w for w in done["warnings"] if w["code"] == "LOOP.REVIEW_MARK_MISSING"
    )
    assert "expnote methodology review --sync --apply" in warning["remediation"]
    for refused in (sync(), sync(apply=True)):
        assert refused["_exit"] == 5, refused
        assert refused["error"]["code"] == "LOOP.REVIEW_MARK_MISSING"
        assert "review --sync --apply" in refused["error"]["remediation"]

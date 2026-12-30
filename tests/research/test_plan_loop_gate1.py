"""Schema v14 and the methodology requirements for approving a plan."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from minivault import build_vault, make_workspace
from readkit import register, run
from test_gates import CONFIRMED, PLAN, PLAN_STEM, add_decision, result_text, set_plan
from test_methodology_export import (
    bundle_files,
    empty_v12_store,
    retampered,
    second_project,
)
from test_methodology_schema import make_v12
from test_write_commands import confirm, new_decision

from expnote.research import annotation_store as schema
from expnote.research import discussions
from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)
from expnote.research.errors import ResearchError

AGENT = "test-model"
AT = "2026-01-02T03:04:05Z"
PREDICTION = "The invented measure will increase."


def m(*args, apply=False, code=0, group="methodology"):
    args = (*args, "--agent", AGENT, *(("--apply",) if apply else ()))
    out = run(group, *args)
    assert out["_exit"] == code, out
    return out


def old_store():
    path = store_path("mockid")
    path.parent.mkdir(parents=True, exist_ok=True)
    with make_v12(path) as store:
        schema._migrate_v12_to_v13(store)
    schema.drain_migration_notices()
    return path


@pytest.mark.parametrize(
    ("workflow", "decision_store"),
    [
        (None, False),
        (None, True),
        ((), True),
        (("PLAN-977Q", "EV-002", "RES-003"), True),
    ],
)
def test_v14_migration(workflow, decision_store):
    path = old_store()
    decision_path = path.with_name("decisions.sqlite")
    if decision_store:
        with closing(sqlite3.connect(decision_path)) as conn, conn:
            conn.execute("CREATE TABLE placeholder(id TEXT PRIMARY KEY)")
            if workflow is not None:
                conn.execute("CREATE TABLE workflow(id TEXT PRIMARY KEY, state TEXT)")
                conn.executemany(
                    "INSERT INTO workflow VALUES (?,'{}')", [(key,) for key in workflow]
                )
    before = decision_path.read_bytes() if decision_path.exists() else None
    with AnnotationStore.open_for_preview("mockid") as preview:
        with schema.migrated_copy(preview) as copy:
            assert copy.meta_get("schema_version") == str(SCHEMA_VERSION)
            assert copy.conn.execute("SELECT * FROM plan_exemptions").fetchall() == []
    assert schema.drain_migration_notices() == []
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        assert {
            row[0] for row in store.conn.execute("SELECT note_id FROM plan_exemptions")
        } == set(workflow or ())
    # One STORE_MIGRATED per step, from the v13 store up to the current schema,
    # and the v13 -> v14 step's exemption notice right after its own.
    notices = schema.drain_migration_notices()
    steps = [n for n in notices if n["code"] == "STORE_MIGRATED"]
    assert [n["message"].split(";")[0] for n in steps] == [
        f"discussion store migrated from schema {version}"
        for version in range(13, SCHEMA_VERSION)
    ]
    others = [n["code"] for n in notices if n["code"] != "STORE_MIGRATED"]
    assert others == ([] if workflow else ["LOOP.EXEMPTION_EMPTY"])
    if others:
        assert notices.index(steps[0]) + 1 == next(
            i for i, n in enumerate(notices) if n["code"] == others[0]
        )
    backup = Path(f"{path}.v13.bak")
    saved = backup.read_bytes(), backup.stat().st_mtime_ns
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone() == ("13",)
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated
        assert schema._migrate_v13_to_v14(store) is False
    assert (backup.read_bytes(), backup.stat().st_mtime_ns) == saved
    assert (decision_path.read_bytes() if decision_path.exists() else None) == before
    assert schema.drain_migration_notices() == []


def assert_frozen(conn, note_id):
    rowid = conn.execute(
        "SELECT rowid FROM plan_exemptions WHERE note_id=?", (note_id,)
    ).fetchone()[0]
    for sql, values in (
        ("UPDATE plan_exemptions SET noted_at='changed' WHERE note_id=?", (note_id,)),
        ("DELETE FROM plan_exemptions WHERE note_id=?", (note_id,)),
        ("INSERT OR REPLACE INTO plan_exemptions VALUES (?,'changed')", (note_id,)),
        (
            "INSERT OR REPLACE INTO plan_exemptions(rowid,note_id,noted_at) "
            "VALUES (?,?,'changed')",
            (rowid, "unused"),
        ),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="exemptions are fixed"):
            conn.execute(sql, values)


def test_duplicate_projection_and_text_writes():
    with AnnotationStore.memory() as store, store.transaction():
        store.conn.execute(
            "INSERT INTO records VALUES "
            "('placeholder','topic',NULL,'Saved',?,'system')",
            (AT,),
        )
        store.create_round("placeholder", title="Placeholder")
        stored = store.conn.execute(
            "SELECT title FROM records WHERE rec_id='placeholder'"
        )
        assert stored.fetchone()[0] == "Saved"
        raw = b"Example document."
        sha = hashlib.sha256(raw).hexdigest()
        assert discussions.store_text(store, raw) == sha
        old = tuple(store.conn.execute("SELECT * FROM doc_texts").fetchone())
        assert discussions.store_text(store, raw) == sha
        assert tuple(store.conn.execute("SELECT * FROM doc_texts").fetchone()) == old


@pytest.fixture(params=["submit", "advance"])
def approval(tmp_path, request):
    root, project = build_vault(tmp_path)
    register(root, project, "--quiet-window-seconds", "0")
    set_plan(project, "draft")
    with AnnotationStore.open("mockid"):
        pass
    if request.param == "advance":
        add_decision(project, 9, CONFIRMED, f"[[{PLAN_STEM}]]")
        return ("plan", "advance", PLAN, "--to", "approved", "--decision", "9")
    return split_submission(tmp_path)


def split_submission(tmp_path):
    result = run("project", "migrate-layout", "mockid", "--apply")
    assert result["_exit"] == 0, result
    workflow = tmp_path / "workflow.json"
    workflow.write_text(
        '{"deliverables":[{"id":"sample","question":"Does it replicate?",'
        '"criteria":"Apply the plan criterion","review":"agent","files":["output"]}]}'
    )
    decision = new_decision("Approve the invented plan", PLAN)
    assert decision["_exit"] == 0, decision
    return (
        "plan",
        "submit",
        PLAN,
        "--decision",
        decision["data"]["id"],
        "--workflow",
        workflow,
    )


def choice(*, act="request", question=None, selected="Try it"):
    return json.dumps(
        {
            "question": question or f"Should we run {PLAN}?",
            "description": "An invented dialog.",
            "shown": [{"label": "Try it", "description": "Run the plan.", "act": act}],
            "selected": selected,
        }
    )


def assert_blocked(approval):
    path = store_path("mockid")
    before = path.read_bytes() if path.exists() else None
    out = run(*approval, "--apply")
    assert out["_exit"] == 5, out
    assert out["error"]["code"] == "LOOP.PLAN_UNLINKED"
    for command in ("link", "request"):
        assert f"expnote methodology plan {command}" in out["error"]["remediation"]
    assert (path.read_bytes() if path.exists() else None) == before


@pytest.mark.parametrize("origin", ["link", "quote", "choice"])
def test_two_approval_paths(approval, origin):
    assert_blocked(approval)
    if origin == "link":
        question = m(
            "question", "new", "--text", "Does the pattern repeat?", apply=True
        )
        ref = question["data"]["question"]["id"]
        args = ("link", PLAN, "--tests", ref, "--prediction", PREDICTION)
    elif origin == "quote":
        args = ("request", PLAN, "--quote", "I want this experiment run.")
    else:
        args = ("request", PLAN, "--choice", choice())
    m("plan", *args, code=4, group="discuss")
    m("plan", *args, apply=True)
    done = run(*approval, "--apply")
    assert done["_exit"] == 0, done
    bundle = run("plan", "bundle", PLAN, "--sections", "methodology")
    method = bundle["data"]["methodology"]
    assert method["produced"] == []
    if origin == "link":
        assert method["origin"] == "methodology"
        assert method["prediction"] == PREDICTION
        assert method["tests"] == [ref]
    else:
        assert method["origin"] == "user-request"
        assert method["prediction"] == "" and method["tests"] == []
        assert method["wordsId"] > 0


def test_plan_gate_without_discussion_store():
    from expnote.research.methodology_plan import require_approval_link

    with pytest.raises(ResearchError, match="record a methodology link") as error:
        require_approval_link("mockid", PLAN)
    assert error.value.code == "LOOP.PLAN_UNLINKED"
    assert not store_path("mockid").exists()


def test_link_validation_and_approved_backfill(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "approved")
    question = m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    ref = question["data"]["question"]["id"]

    def link(plan, *tail, code=0):
        return m("plan", "link", plan, *tail, code=code, apply=True)

    link(PLAN, "--prediction", PREDICTION, code=2)
    link(PLAN, "--tests", ref, "--prediction", "  ", code=2)
    link("PLAN-missing", "--tests", ref, "--prediction", PREDICTION, code=3)
    link(PLAN, "--tests", "FND-0001", "--prediction", PREDICTION, code=3)
    with AnnotationStore.open("mockid") as store:
        assert not store.conn.execute(
            "SELECT 1 FROM records WHERE kind='plan'"
        ).fetchone()
    link(PLAN, "--tests", ref, "--prediction", PREDICTION)
    rejected = link(PLAN, "--tests", ref, "--prediction", PREDICTION, code=5)
    assert rejected["error"]["code"] == "PLAN_ALREADY_APPROVED"
    rejected = m("plan", "request", PLAN, "--quote", "Run it.", apply=True, code=5)
    assert rejected["error"]["code"] == "PLAN_ALREADY_APPROVED"


@pytest.mark.parametrize(
    ("args", "expected", "code"),
    [
        ((), "USER_WORDS_REQUIRED", 7),
        (("--quote", "Run it.", "--choice", choice()), "USAGE_BAD_OPTION", 2),
        (("--choice", choice(act="approve")), "CHOICE_MISMATCH", 7),
        (("--choice", choice(question=f"Try {PLAN}.5?")), "CHOICE_TEXT_MISMATCH", 7),
        (("--choice", choice(selected="Try")), "CHOICE_MISMATCH", 7),
    ],
)
def test_plan_request_validates_words(tmp_path, args, expected, code):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    out = m("plan", "request", PLAN, *args, code=code)
    assert out["error"]["code"] == expected
    assert not store_path("mockid").exists()


def test_exempt_plans_keep_both_approval_paths(approval):
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute("INSERT INTO plan_exemptions VALUES (?,?)", (PLAN, AT))
        assert_frozen(store.conn, PLAN)
    for apply in (False, True):
        link = m(
            "plan",
            "link",
            PLAN,
            "--tests",
            "QST-0001",
            "--prediction",
            PREDICTION,
            apply=apply,
            code=5,
        )
        request = m("plan", "request", PLAN, "--quote", "Run it.", apply=apply, code=5)
        assert link["error"]["code"] == request["error"]["code"] == "PLAN_EXEMPT"
    assert run(*approval, "--apply")["_exit"] == 0
    assert "methodology" not in run("plan", "bundle", PLAN)["data"]


def test_finding_plan_and_checks(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    result_id = "RES-PLAN-910A"
    (project / "results").mkdir(exist_ok=True)
    (project / "results" / "placeholder.md").write_text(
        f"---\nschema: 3\ntype: result\nid: {result_id}\n"
        f'plan: "[[{PLAN_STEM}]]"\nstatus: confirmed\nevidence: []\n---\n'
        "# Invented result\n"
    )
    question = m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    ref = question["data"]["question"]["id"]
    m("plan", "link", PLAN, "--tests", ref, "--prediction", PREDICTION, apply=True)
    root_args = (
        "finding",
        "add",
        "--plan",
        PLAN,
        "--statement",
        "The pattern repeated.",
        "--grade",
        "toy",
    )
    for opts in (
        (),
        (
            "--source",
            json.dumps(
                {"kind": "plan-material", "plan_part": "evidence", "target": "EV-001"}
            ),
        ),
    ):
        refused = m(*root_args, *opts, apply=True, code=2)
        assert refused["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    args = (
        *root_args,
        "--source",
        json.dumps(
            {"kind": "plan-material", "plan_part": "result", "target": result_id}
        ),
    )
    m(*args, code=4)
    finding = m(*args, apply=True)["data"]["finding"]["id"]
    section = run("plan", "bundle", PLAN, "--sections", "methodology")["data"][
        "methodology"
    ]
    assert section["produced"] == [finding]
    with AnnotationStore.open("mockid") as store, store.transaction():
        conn = store.conn
        assert not conn.execute("SELECT 1 FROM user_words").fetchone()
        conn.execute(
            "UPDATE links SET removed_at=?, removed_by='agent:test' "
            "WHERE src=? AND rel='tests'",
            (AT, PLAN),
        )
    (project / "plans" / f"{PLAN_STEM}.md").unlink()
    for args, keys in (
        (("check",), ("findings", "newCodes")),
        (("methodology", "check"), ("findings",)),
    ):
        out = run(*args)
        assert out["_exit"] == 1, out
        codes = {row["code"] for key in keys for row in out["data"][key]}
        assert {"METHOD.PLAN_DANGLING", "LOOP.PLAN_UNTESTED"} <= codes


def test_schema_enumeration_and_v14_round_trip(tmp_path):
    from expnote.research.annotation_store import TABLES
    from expnote.research.methodology_export import _record_tables

    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    with AnnotationStore.open("mockid") as store, store.transaction():
        conn = store.conn
        all_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert all_tables == {*TABLES, *_record_tables(), "meta", "link_rules"}
        conn.execute("INSERT INTO plan_exemptions VALUES (?,?)", ("PLAN-123", AT))
        store.meta_set("invented_extra_key", "invented portable state")
    question = m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    ref = question["data"]["question"]["id"]
    m(
        "plan",
        "request",
        PLAN,
        "--quote",
        "Please run this plan.",
        "--tests",
        ref,
        apply=True,
    )
    result_id = "RES-PLAN-910A"
    (project / "results" / "r1.md").write_text(
        result_text("draft", rid=result_id), encoding="utf-8"
    )
    finding = m(
        "finding",
        "add",
        "--statement",
        "The pattern repeated.",
        "--grade",
        "toy",
        "--source",
        json.dumps(
            {"kind": "plan-material", "plan_part": "result", "target": result_id}
        ),
        apply=True,
    )["data"]["finding"]["id"]
    m("link", "add", PLAN, "produced", finding, apply=True)

    first, second = tmp_path / "bundle-one", tmp_path / "bundle-two"
    args = ("methodology", "export", "--exported-at", AT, "--apply", "--dest")
    exported = run(*args, first)
    assert exported["_exit"] == 0, exported
    files = bundle_files(first)
    manifest = json.loads(files["MANIFEST.json"])
    assert manifest["counts"]["tables"]["plan_links"] == 1
    assert manifest["counts"]["tables"]["plan_exemptions"] == 1
    assert b"Please run this plan." in files["METHODOLOGY.md"]
    assert b'"invented_extra_key"' in files["records.jsonl"]
    assert {
        row["rel"]
        for line in files["records.jsonl"].splitlines()
        if (row := json.loads(line))["table"] == "links"
    } == {"tests", "produced"}

    restored_project = second_project(tmp_path)
    restore = ("methodology", "restore-export", first, "--project", restored_project)
    assert run(*restore)["_exit"] == 4
    restored = run(*restore, "--apply")
    assert restored["_exit"] == 0, restored
    with AnnotationStore.open(restored_project) as store:
        assert_frozen(store.conn, "PLAN-123")
    assert run(*args, second, "--project", restored_project)["_exit"] == 0
    assert bundle_files(second) == files


def request_dialog(*, selected, question="Which plan should we run?", description=""):
    return json.dumps({
        "question": question,
        "description": description,
        "shown": [
            {"label": f"Run {PLAN}", "act": "request"},
            {"label": "Run PLAN-911B", "act": "request"},
            {"label": "Run it", "act": "request"},
        ],
        "selected": selected,
    })


def test_request_choice_uses_shared_prompt_and_selected_options(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    for payload in (
        request_dialog(selected="Run it"),
        request_dialog(selected="Run PLAN-911B"),
        request_dialog(selected="Run PLAN-911B", question=f"Should we run {PLAN}?"),
        request_dialog(selected=[f"Run {PLAN}", "Run PLAN-911B"]),
    ):
        result = m("plan", "request", PLAN, "--choice", payload, code=7, apply=True)
        assert result["error"]["code"] == "CHOICE_TEXT_MISMATCH"

    for payload in (
        request_dialog(selected=f"Run {PLAN}"),
        request_dialog(selected="Run it", description=f"Run the study in {PLAN}."),
    ):
        m("plan", "request", PLAN, "--choice", payload, code=4)


@pytest.mark.parametrize("tamper", ["origin", "selected"])
def test_restore_rejects_invalid_plan_words(tmp_path, tamper):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    payload = request_dialog(selected=f"Run {PLAN}", question=f"Should we run {PLAN}?")
    m("plan", "request", PLAN, "--choice", payload, apply=True)
    bundle = tmp_path / "bundle"
    assert run("methodology", "export", "--dest", bundle, "--apply")["_exit"] == 0
    records = bundle / "records.jsonl"
    rows = [json.loads(line) for line in records.read_text().splitlines()]
    for row in rows:
        if tamper == "origin" and row["table"] == "plan_links":
            row.update(origin="methodology", prediction=PREDICTION)
        if tamper == "selected" and row["table"] == "user_words":
            row["selected_json"] = json.dumps([{"label": "Run PLAN-911B"}])
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    retampered(bundle, records.name, data)
    target = second_project(tmp_path)
    for flags in ((), ("--apply",)):
        result = run(
            "methodology", "restore-export", bundle, "--project", target, *flags
        )
        assert result["_exit"] == 5, result
        assert result["error"]["code"] == "RESTORE_INVALID"
        assert not store_path(target).exists()


@pytest.mark.parametrize("existing_v14", [False, True])
def test_plan_words_schema_and_open_time_guards(existing_v14):
    from expnote.research import methodology_store as ms

    with AnnotationStore.open("mockid") as store:
        conn = store.conn
        if existing_v14:
            ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='plan_links'"
            ).fetchone()[0]
            conn.execute("DROP TABLE plan_links")
            check = "CHECK(origin!='methodology' OR words_id IS NULL),"
            conn.execute(ddl.replace(check, ""))
        conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES (?, 'plan', 'Placeholder', ?, 'system')",
            (PLAN, AT),
        )
        words_id = ms.record_words(store, ms.quoted("Run it.", relayed_by="web"))

    with AnnotationStore.open("mockid") as store:
        conn = store.conn
        if not existing_v14:
            # Isolate the table CHECK from the open-time trigger.
            conn.execute("DROP TRIGGER IF EXISTS plan_links_methodology_words_insert")
        row = (PLAN, "methodology", PREDICTION, words_id, "system", AT)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO plan_links VALUES (?, ?, ?, ?, ?, ?)", row)
        conn.execute(
            "INSERT INTO plan_links VALUES (?, ?, ?, NULL, ?, ?)",
            (PLAN, "methodology", PREDICTION, "system", AT),
        )
        if existing_v14:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE plan_links SET words_id=?", (words_id,))
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)


def test_render_ignores_words_on_old_methodology_origin_rows():
    from expnote.research import methodology_store as ms
    from expnote.research.methodology_export import render_methodology

    with AnnotationStore.memory() as store:
        conn = store.conn
        conn.execute("DROP TRIGGER IF EXISTS plan_links_methodology_words_insert")
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES (?, 'plan', 'Placeholder', ?, 'system')",
            (PLAN, AT),
        )
        words = ms.quoted("Run the invented plan.", relayed_by="web")
        words_id = ms.record_words(store, words)
        conn.execute(
            "INSERT INTO plan_links VALUES (?, 'methodology', ?, ?, 'system', ?)",
            (PLAN, PREDICTION, words_id, AT),
        )
        rendered = render_methodology(store)
    assert PREDICTION in rendered
    assert "Requested by the user" not in rendered
    assert "Run the invented plan." not in rendered


def test_confirm_rechecks_test_link_and_rolls_back(tmp_path):
    from expnote.research.decision_store import read_rows
    from expnote.research.workflow import read_state

    root, project = build_vault(tmp_path)
    register(root, project, "--quiet-window-seconds", "0")
    set_plan(project, "draft")
    with AnnotationStore.open("mockid"):
        pass
    submission = split_submission(tmp_path)
    decision = submission[4]
    question = m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    ref = question["data"]["question"]["id"]
    m("plan", "link", PLAN, "--tests", ref, "--prediction", PREDICTION, apply=True)
    assert run(*submission, "--apply")["_exit"] == 0
    m("link", "remove", PLAN, "tests", ref, "--reason", "Removed.", apply=True)
    decisions, workflow = read_rows("mockid"), read_state("mockid")
    result = confirm(decision, "Please approve this plan.")
    assert result["_exit"] == 5, result
    assert result["error"]["code"] in {"LOOP.PLAN_UNLINKED", "LOOP.PLAN_UNTESTED"}
    assert read_rows("mockid") == decisions
    assert read_state("mockid") == workflow
    assert run("plan", "show", PLAN)["data"]["plan"]["status"] == "draft"


@pytest.mark.parametrize("wal_mode", ["checkpointed", "pending", "unreadable"])
def test_gate_reads_readonly_wal_store(tmp_path, wal_mode):
    from expnote.research.methodology_plan import require_approval_link

    with AnnotationStore.open("mockid") as store:
        path = store.path
        assert store.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    wal = Path(f"{path}-wal")
    if wal_mode != "checkpointed":
        source = tmp_path / "annotations.sqlite"
        shutil.copyfile(path, source)
        with closing(sqlite3.connect(source)) as writer, writer:
            writer.execute("INSERT INTO plan_exemptions VALUES (?, ?)", (PLAN, AT))
            writer.commit()
            shutil.copyfile(f"{source}-wal", wal)
    else:
        with AnnotationStore.open("mockid") as store:
            store.conn.execute("INSERT INTO plan_exemptions VALUES (?, ?)", (PLAN, AT))
        assert not wal.exists()
    assert not Path(f"{path}-shm").exists()
    path.chmod(0o444)
    path.parent.chmod(0o555)
    try:
        if os.access(path.parent, os.W_OK):
            pytest.skip("filesystem permissions do not restrict this process")
        if wal_mode == "unreadable":
            wal.chmod(0o000)
            with pytest.raises(ResearchError) as error:
                require_approval_link("mockid", PLAN)
            assert error.value.code == "LOOP.PLAN_STORE_UNREADABLE"
            assert "sidecars readable" in error.value.remediation
        else:
            require_approval_link("mockid", PLAN)
        assert not Path(f"{path}-shm").exists()
    finally:
        path.parent.chmod(0o755)
        path.chmod(0o644)
        if wal_mode == "unreadable":
            wal.chmod(0o600)


def test_finding_requires_plan_run_link_in_workspace_analysis(tmp_path):
    root, project = build_vault(tmp_path)
    workspace = "mock-workspace"
    run_id = "0012345"
    make_workspace(
        workspace,
        runs=[{"id": run_id, "topic": "Placeholder"}],
        docs=[
            {"id": run_id, "title": "Unlinked", "body": "Placeholder."},
            {
                "id": "doc00001", "title": "Linked", "body": "Placeholder.",
                "runs": [run_id],
            },
        ],
    )
    register(root, project, "--workspace", workspace)
    plan_id = "PLAN-900A"
    m("plan", "request", plan_id, "--quote", "Please run it.", apply=True)

    def finding(doc, code=0):
        source = {
            "kind": "plan-material",
            "plan_part": "analysis",
            "target": f"{workspace}:{doc}",
        }
        return m(
            "finding", "add", "--plan", plan_id, "--statement", "The pattern repeated.",
            "--grade", "toy", "--source", json.dumps(source), code=code, apply=True,
        )

    assert finding(run_id, code=2)["error"]["code"] == "FINDING_NEEDS_PLAN_SOURCE"
    finding("doc00001")


@pytest.mark.parametrize("version", [13, 14])
@pytest.mark.parametrize("existing_v13", [False, True])
def test_restore_bundle_with_existing_split_workflow(tmp_path, version, existing_v13):
    from expnote.research.workflow import schema as workflow_schema
    from expnote.research.workflow import store_path as workflow_path

    root, project = build_vault(tmp_path)
    register(root, project)
    with AnnotationStore.open("mockid") as store:
        store.conn.execute("INSERT INTO plan_exemptions VALUES ('PLAN-912C', ?)", (AT,))
    bundle = tmp_path / "bundle"
    assert run("methodology", "export", "--dest", bundle, "--apply")["_exit"] == 0
    if version == 13:
        records = bundle / "records.jsonl"
        data = b"".join(
            line for line in records.read_bytes().splitlines(keepends=True)
            if json.loads(line)["table"] != "plan_exemptions"
        )
        retampered(bundle, records.name, data)
        manifest_path = bundle / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["schemaVersion"] = 13
        del manifest["counts"]["tables"]["plan_exemptions"]
        manifest_path.write_text(json.dumps(manifest))

    target = second_project(tmp_path)
    migrated = run("project", "migrate-layout", target, "--apply")
    assert migrated["_exit"] == 0, migrated
    with closing(sqlite3.connect(workflow_path(target))) as conn, conn:
        workflow_schema(conn)
        conn.execute("INSERT INTO workflow VALUES ('PLAN-913D', '{}')")
    target_path = store_path(target)
    assert not target_path.exists()
    if existing_v13:
        empty_v12_store(target)
        conn = sqlite3.connect(target_path, isolation_level=None)
        with AnnotationStore(conn, target_path) as store:
            schema._migrate_v12_to_v13(store, record_event=False)
    restored = run(
        "methodology", "restore-export", bundle, "--project", target, "--apply"
    )
    assert restored["_exit"] == 0, restored.get("error", restored)
    with AnnotationStore.open(target) as store:
        rows = store.conn.execute("SELECT * FROM plan_exemptions")
        exemptions = [tuple(row) for row in rows]
        if version == 14:
            assert exemptions == [("PLAN-912C", AT)]
        else:
            assert len(exemptions) == 1 and exemptions[0][0] == "PLAN-913D"


def test_legacy_replace_preserves_migration_exemptions(tmp_path):
    from expnote.research.annotation_export import export_bytes

    root, project = build_vault(tmp_path)
    register(root, project)
    empty_v12_store("mockid")
    path = store_path("mockid")
    with closing(sqlite3.connect(path.with_name("decisions.sqlite"))) as conn, conn:
        conn.execute("CREATE TABLE workflow(id TEXT PRIMARY KEY, state TEXT)")
        conn.execute("INSERT INTO workflow VALUES (?, '{}')", (PLAN,))
    archive = tmp_path / "archive.jsonl"
    with AnnotationStore.memory() as store:
        archive.write_bytes(export_bytes(store))
    with AnnotationStore.open("mockid") as store:
        before = tuple(store.conn.execute("SELECT * FROM plan_exemptions").fetchone())
    result = run("discuss", "restore-store", "--replace", "--from", archive, "--apply")
    assert result["_exit"] == 0, result
    with AnnotationStore.open("mockid") as store:
        after = tuple(store.conn.execute("SELECT * FROM plan_exemptions").fetchone())
    assert after == before


def test_check_reports_nested_frontmatter(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft", example="{variant: toy}")
    result = run("check")
    assert result["_exit"] == 0, result
    assert "FM.NESTED_MAP" in {row["code"] for row in result["data"]["newCodes"]}


def test_request_choice_refuses_custom_dotted_plan_id_mismatch():
    from expnote.research import methodology_store as ms
    from expnote.research.errors import ResearchError
    from expnote.research.methodology_plan import check_request_choice

    choice = ms.chosen(
        "Should we run PLAN.910A?",
        "Run PLAN.911B",
        shown=[
            {"label": "Run PLAN.910A", "act": "request"},
            {"label": "Run PLAN.911B", "act": "request"},
        ],
        relayed_by="agent:mock",
    )
    with pytest.raises(ResearchError) as exc:
        check_request_choice(choice, "PLAN.910A", r"^PLAN\.[0-9]+[A-Z]$")
    assert exc.value.code == "CHOICE_TEXT_MISMATCH"


def test_restore_refuses_wikilink_plan_id_mismatch(tmp_path):
    from test_methodology_export import retampered, second_project

    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    choice = json.dumps(
        {
            "question": f"Run {PLAN}?",
            "shown": [
                {"label": f"Run {PLAN}", "act": "request"},
                {"label": "Skip", "act": "skip"},
            ],
            "selected": f"Run {PLAN}",
        }
    )
    req = run(
        "methodology",
        "plan",
        "request",
        PLAN,
        "--choice",
        choice,
        "--agent",
        "agent:mock",
        "--apply",
    )
    assert req["_exit"] == 0, req
    bundle = tmp_path / "bundle_wikilink"
    exp = run(
        "methodology",
        "export",
        "--dest",
        bundle,
        "--exported-at",
        AT,
        "--apply",
    )
    assert exp["_exit"] == 0, exp
    records = bundle / "records.jsonl"
    tampered_lines = []
    for line in records.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["table"] == "user_words" and row.get("kind") == "choice":
            alt = "Run [[PLAN-911B--t|the alternative]]"
            row["shown_json"] = json.dumps(
                [
                    {"label": alt, "act": "request"},
                    {"label": "Skip", "act": "skip"},
                ]
            )
            row["selected_json"] = json.dumps([alt])
        tampered_lines.append(json.dumps(row, sort_keys=True))
    retampered(bundle, records.name, ("\n".join(tampered_lines) + "\n").encode("utf-8"))
    target = second_project(tmp_path)
    refused = run(
        "methodology", "restore-export", bundle, "--project", target, "--apply"
    )
    assert refused["_exit"] == 5, refused
    assert refused["error"]["code"] == "RESTORE_INVALID"


def test_exempt_plan_whose_note_is_missing_answers_plan_exempt(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    with AnnotationStore.open("mockid") as store, store.transaction():
        store.conn.execute("INSERT INTO plan_exemptions VALUES ('PLAN-777Z', ?)", (AT,))
    held = store_path("mockid").read_bytes()
    for apply in (False, True):
        link = m(
            "plan", "link", "PLAN-777Z", "--tests", "QST-0001",
            "--prediction", PREDICTION, apply=apply, code=5,
        )  # fmt: skip
        request = m(
            "plan", "request", "PLAN-777Z", "--quote", "Run it.", apply=apply, code=5
        )
        assert link["error"]["code"] == request["error"]["code"] == "PLAN_EXEMPT"
    # A plan that is neither exempt nor a note is still not found.
    missing = m("plan", "request", "PLAN-778Z", "--quote", "Run it.", code=3)
    assert missing["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert store_path("mockid").read_bytes() == held


def test_request_events_keep_the_agents_words_out_of_the_users_event(tmp_path):
    from expnote.research.methodology_export import render_methodology

    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "draft")
    question = m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    ref = question["data"]["question"]["id"]
    done = m(
        "plan", "request", PLAN, "--quote", "Run it.", "--tests", ref,
        "--prediction", PREDICTION, apply=True,
    )  # fmt: skip
    assert done["data"]["methodology"]["recordedBy"] == f"agent:{AGENT}"
    with AnnotationStore.open("mockid") as store:
        events = [
            dict(row)
            for row in store.conn.execute(
                "SELECT * FROM record_events WHERE rec_id=? ORDER BY seq", (PLAN,)
            )
        ]
        by_actor = {}
        for event in events:
            by_actor.setdefault(event["actor"], []).append(event)
        user = by_actor.pop("user")
        assert [e["action"] for e in user] == ["plan-link"]
        assert user[0]["words_id"] is not None
        assert json.loads(user[0]["after"]) == {
            "origin": "user-request",
            "wordsId": user[0]["words_id"],
        }
        (agent_events,) = by_actor.values()
        assert [e["action"] for e in agent_events] == ["link-add", "plan-prediction"]
        assert [e["words_id"] for e in agent_events] == [None, None]
        assert json.loads(agent_events[-1]["after"]) == {
            "prediction": PREDICTION,
            "tests": [ref],
        }
        # No event of the user holds the prediction or the tests link.
        assert PREDICTION not in " ".join(str(e["after"]) for e in user)
        assert ref not in " ".join(str(e["after"]) for e in user)
        text = render_methodology(store)
    section = text[text.index(f"### {PLAN}") :]
    assert f"- Prediction (by agent:{AGENT}): {PREDICTION}" in section
    assert f"- Tests (by agent:{AGENT}): {ref}" in section
    assert section.index("Requested by the user") < section.index("- Prediction")


def test_request_choice_scans_a_generic_plan_id_without_a_profile_pattern():
    from expnote.research import methodology_store as ms
    from expnote.research.methodology_plan import check_request_choice

    shown = [
        {"label": "Run TOY-910A", "act": "request"},
        {"label": "Run TOY-911B", "act": "request"},
    ]
    both = ms.chosen(
        "Should we run TOY-910A?", "Run TOY-911B", shown=shown, relayed_by="agent:m"
    )
    with pytest.raises(ResearchError) as refused:
        check_request_choice(both, "TOY-910A")
    assert refused.value.code == "CHOICE_TEXT_MISMATCH"
    own = ms.chosen(
        "Should we run TOY-910A?", "Run TOY-910A", shown=shown, relayed_by="agent:m"
    )
    check_request_choice(own, "TOY-910A")


@pytest.mark.parametrize("with_store", [True, False])
def test_gates_treat_workflow_plans_as_exempt_before_the_move(with_store):
    from types import SimpleNamespace

    from expnote.research.methodology_plan import (
        require_approval_link,
        require_close_findings,
    )

    path = old_store() if with_store else store_path("mockid")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path.with_name("decisions.sqlite"))) as conn, conn:
        conn.execute("CREATE TABLE workflow(id TEXT PRIMARY KEY, state TEXT)")
        conn.execute("INSERT INTO workflow VALUES ('PLAN-977Q', '{}')")
    before = path.read_bytes() if with_store else None
    view = SimpleNamespace(project_id="mockid")
    # The plan the move would freeze as exempt passes both gates ...
    require_approval_link("mockid", "PLAN-977Q")
    assert require_close_findings(view, "PLAN-977Q") == []
    # ... and any other plan is still unlinked.
    with pytest.raises(ResearchError) as error:
        require_approval_link("mockid", "PLAN-978R")
    assert error.value.code == "LOOP.PLAN_UNLINKED"
    with pytest.raises(ResearchError) as error:
        require_close_findings(view, "PLAN-978R")
    assert error.value.code == "LOOP.PLAN_UNLINKED"
    assert (path.read_bytes() if with_store else None) == before
    assert with_store or not path.exists()


def test_methodology_check_warns_about_an_approved_plan_without_a_link(tmp_path):
    root, project = build_vault(tmp_path)
    register(root, project)
    set_plan(project, "approved")
    m("question", "new", "--text", "Does the pattern repeat?", apply=True)
    checked = run("methodology", "check")
    assert checked["_exit"] == 0, checked
    findings = checked["data"]["findings"]
    found = [f for f in findings if f["code"] == "LOOP.PLAN_UNLINKED"]
    assert {f["level"] for f in found} == {"WARN"}
    assert PLAN in {f["where"] for f in found}
    # A plan is not reported once it is linked, nor when it is exempt.
    m("plan", "request", PLAN, "--quote", "Run it.", apply=True)
    with AnnotationStore.open("mockid") as store, store.transaction():
        for other in {f["where"] for f in found} - {PLAN}:
            store.conn.execute("INSERT INTO plan_exemptions VALUES (?,?)", (other, AT))
    again = run("methodology", "check")["data"]["findings"]
    assert not [f for f in again if f["code"] == "LOOP.PLAN_UNLINKED"]


def test_a_refused_close_names_the_review_marks_it_already_wrote(monkeypatch):
    from types import SimpleNamespace

    from expnote.research import methodology_plan as mp

    marks = [{"id": "DSN-0001", "reason": "invented", "plan": PLAN, "kind": "decision"}]
    monkeypatch.setattr(mp, "apply_plan_review_sync", lambda *a, **k: (marks, []))
    monkeypatch.setattr(mp, "confirmed_results", lambda *a, **k: [])

    def refuse(view, plan_id):
        raise ResearchError(
            "LOOP.FINDING_UNRESOLVED", "unresolved", exit_code=5,
            remediation="link it",
            details={"x": 1},
        )

    monkeypatch.setattr(mp, "require_close_findings", refuse)
    view = SimpleNamespace(snapshot=None)
    with pytest.raises(ResearchError) as error:
        mp.preflight_close(view, PLAN, apply=True, command="plan close")
    assert error.value.code == "LOOP.FINDING_UNRESOLVED"
    assert error.value.exit_code == 5
    assert error.value.remediation.startswith("link it")
    assert "already written review marks for DSN-0001" in error.value.remediation
    assert error.value.details == {"x": 1, "reviewMarksWritten": marks}
    # A dry run, and a repair that wrote nothing, leave the refusal as it is.
    with pytest.raises(ResearchError) as plain:
        mp.preflight_close(view, PLAN, apply=False, command="plan close")
    assert plain.value.remediation == "link it" and "reviewMarksWritten" not in (
        plain.value.details
    )

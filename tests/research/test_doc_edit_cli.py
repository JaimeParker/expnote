"""`methodology doc edit`: body-only edits of SQLite-carried Overview
documents from the CLI, through the same path as the Web editor."""

from __future__ import annotations

import hashlib
import json

import pytest
from readkit import invoke
from test_split_carrier_migration import PLAN, _carrier, _split_world
from typer.testing import CliRunner

from expnote.cli import app
from expnote.research import discuss_cli
from expnote.research.annotation_store import AnnotationStore
from expnote.research.document_model import load_document
from expnote.research.view import open_view
from expnote.research.writeback import project_state_dir

PID = "ppo"
EV_STEM = "EV--PLAN-001 Two-arm comparison"


def run(*args):
    result = invoke(*args, "--json")
    assert result.stdout, result.output
    body = json.loads(result.stdout)
    body["_exit"] = result.exit_code
    return body


def ok(*args):
    body = run(*args)
    assert body["ok"] is True and body["_exit"] == 0, body
    return body["data"]


def events():
    path = project_state_dir(PID) / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def shown(doc):
    return ok(
        "methodology", "doc", "show", doc, "--annotations", "--project", PID
    )


def body_file(tmp_path, text):
    path = tmp_path / "body.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def split_frontmatter(raw):
    lines = raw.split("\n")
    end = lines.index("---", 1)
    head = "\n".join(lines[: end + 1]) + "\n"
    return head, "\n".join(lines[end + 1 :])


def test_doc_edit_replaces_body_and_keeps_frontmatter_on_draft_plan(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    raw = shown("PLAN-002")["markdown"]
    head, body = split_frontmatter(raw)
    new_body = body + "\nAdded by doc edit.\n"
    done = ok(
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(tmp_path, new_body),
        "--expected-sha256", before["sha256"],
        "--note", "tighten the question",
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert done["applied"] is True
    assert done["kind"] == "plan" and done["docId"] == "PLAN-002"
    assert done["beforeSha256"] == before["sha256"]
    assert done["versionSeq"] == 3
    assert done["sha256"] == hashlib.sha256((head + new_body).encode()).hexdigest()
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert after["versionSeq"] == 3
    assert after["sha256"] == done["sha256"]
    assert shown("PLAN-002")["markdown"] == head + new_body
    with AnnotationStore.open(PID) as store:
        versions = store.conn.execute(
            "SELECT version_seq, source, change_note, author_type, author_model "
            "FROM doc_versions WHERE doc_id='PLAN-002' ORDER BY version_seq"
        ).fetchall()
    assert [tuple(row) for row in versions][-1][:3] == (
        3,
        "edit",
        "tighten the question",
    )
    assert versions[-1]["author_type"] == "agent"
    assert versions[-1]["author_model"] == "agent:test-model"
    payloads = [e["payload"] for e in events()]
    assert any(
        p.get("command") == "doc edit" and p.get("op") == "store-mutation"
        for p in payloads
    )
    edits = [p for p in payloads if p.get("op") == "doc.edit"]
    assert edits and edits[-1]["docId"] == "PLAN-002"
    assert edits[-1]["kind"] == "plan"
    assert edits[-1]["beforeSha256"] == before["sha256"]
    assert edits[-1]["afterSha256"] == done["sha256"]


def test_doc_edit_dry_run_writes_nothing(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    edits_before = len([e for e in events() if e["payload"].get("op") == "doc.edit"])
    result = run(
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(
            tmp_path, "# PLAN-002: Clip epsilon ablation\n\nDry run.\n"
        ),
        "--expected-sha256", before["sha256"],
        "--project", PID,
        "--agent", "test-model",
    )
    assert result["_exit"] == 4, result
    assert result["data"]["applied"] is False
    assert result["data"]["versionSeq"] == 3
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert after["versionSeq"] == 2 and after["sha256"] == before["sha256"]
    assert len([e for e in events() if e["payload"].get("op") == "doc.edit"]) == (
        edits_before
    )


def test_doc_edit_refuses_a_stale_sha(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    result = run(
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(tmp_path, "# PLAN-002\n\nStale.\n"),
        "--expected-sha256", "0" * 64,
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert result["_exit"] == 5, result
    assert result["error"]["code"] == "CONFLICT"
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert after["sha256"] == before["sha256"] and after["versionSeq"] == 2


def test_doc_edit_refuses_when_edit_is_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    switched = CliRunner().invoke(
        app,
        [
            "project", "doc-caps", "set", "--kind", "plan", "--edit", "off",
            "--project", PID, "--apply", "--json",
        ],
        input="plan\n",
    )
    assert switched.exit_code == 0, switched.output
    result = run(
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(tmp_path, "# PLAN-002\n\nSwitched off.\n"),
        "--expected-sha256", before["sha256"],
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert result["_exit"] == 7, result
    assert result["error"]["code"] == "EDIT_DISABLED"
    assert "Settings > Project > Documents" in result["error"]["remediation"]
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert after["sha256"] == before["sha256"]


def test_doc_edit_refuses_a_plan_past_draft(tmp_path):
    ok("demo", "init")
    closed = ok("methodology", "doc", "show", "DOC-0004", "--project", PID)
    result = run(
        "methodology", "doc", "edit", "DOC-0004", "--new-version",
        "--from", body_file(tmp_path, "# PLAN-001\n\nLocked.\n"),
        "--expected-sha256", closed["sha256"],
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert result["_exit"] == 7, result
    assert result["error"]["code"] == "DOC_LOCKED"
    assert result["error"]["details"]["editLock"] == "status_not_draft"
    after = ok("methodology", "doc", "show", "DOC-0004", "--project", PID)
    assert after["sha256"] == closed["sha256"]


@pytest.fixture
def exec_world(tmp_path, monkeypatch):
    """A split-layout project carried by SQLite, with an approved plan and two
    draft exec-plans: S1 migrated from a file, S2 made by `new exec` after the
    migration. `{project, decision, S1, S2}`, a stage being `(exec id, doc id)`."""
    _project, decision = _split_world(tmp_path)
    with open_view() as view:
        pid = view.project_id
    first = ok("new", "exec", "--plan", PLAN, "--stage", "S1", "--title", "One",
               "--apply")  # fmt: skip
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    plan_hash = _carrier("--to", "sqlite")["data"]["planHash"]
    done = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", plan_hash,
        confirm_id=pid,
    )  # fmt: skip
    assert done["_exit"] == 0, done
    second = ok("new", "exec", "--plan", PLAN, "--stage", "S2", "--title", "Two",
                "--apply")  # fmt: skip
    with open_view(pid) as view:
        docs = {n.get("id"): n.doc_id for n in view.snapshot.notes}
    return {
        "project": pid,
        "decision": decision,
        "S1": (first["id"], docs[first["id"]]),
        "S2": (second["id"], docs[second["id"]]),
    }


def exec_shown(world, ref):
    return ok(
        "methodology", "doc", "show", ref, "--annotations",
        "--project", world["project"],
    )  # fmt: skip


def exec_edit(world, tmp_path, ref, body, sha, *extra):
    return run(
        "methodology", "doc", "edit", ref, "--new-version",
        "--from", body_file(tmp_path, body),
        "--expected-sha256", sha, "--project", world["project"],
        "--agent", "test-model", *extra,
    )  # fmt: skip


@pytest.mark.parametrize("stage", ["S1", "S2"])
def test_doc_edit_edits_a_draft_exec_plan_by_every_ref(tmp_path, exec_world, stage):
    exec_id, doc_id = exec_world[stage]
    with AnnotationStore.open(exec_world["project"]) as store:
        row = store.get("discussion_docs", doc_id)
    file_key = row["file_key"]
    if stage == "S1":
        assert file_key.startswith("ops/")
    else:
        assert file_key == f"@docs/{doc_id}.md"
    # What the Web editor does: the loader alone, under the `plan` kind.
    with (
        open_view(exec_world["project"]) as view,
        AnnotationStore.open(exec_world["project"]) as store,
    ):
        for ref in (exec_id, doc_id):
            model = load_document(view, "plan", ref, store=store)
            assert model.note.get("id") == exec_id
            assert model.capabilities(store)["edit"] is True
    for ref in (exec_id, doc_id, file_key, row["slug"]):
        before = exec_shown(exec_world, doc_id)
        head, body = split_frontmatter(before["markdown"])
        new_body = body + f"\nEdited through {ref}.\n"
        dry = exec_edit(exec_world, tmp_path, ref, new_body, before["sha256"])
        assert dry["_exit"] == 4, (ref, dry)
        assert dry["data"]["applied"] is False
        assert exec_shown(exec_world, doc_id)["sha256"] == before["sha256"]
        done = exec_edit(
            exec_world, tmp_path, ref, new_body, before["sha256"], "--apply"
        )
        assert done["_exit"] == 0, (ref, done)
        assert done["data"]["kind"] == "plan" and done["data"]["docId"] == doc_id
        assert done["data"]["versionSeq"] == before["versionSeq"] + 1
        assert exec_shown(exec_world, doc_id)["markdown"] == head + new_body


@pytest.mark.parametrize("stage", ["S1", "S2"])
def test_exec_freeze_hashes_the_edited_rules_and_locks_the_page(
    tmp_path, exec_world, stage
):
    pid = exec_world["project"]
    exec_id, doc_id = exec_world[stage]
    with open_view(pid) as view:
        heading = f"## {view.profile.heading_rules}"
    before = ok("exec", "show", exec_id, "--project", pid)["exec"]
    page = exec_shown(exec_world, doc_id)
    _head, body = split_frontmatter(page["markdown"])
    assert heading in body
    edited = exec_edit(
        exec_world, tmp_path, exec_id,
        body.replace(heading, heading + "\n\nUse the approved protocol."),
        page["sha256"], "--apply",
    )  # fmt: skip
    assert edited["_exit"] == 0, edited
    after = ok("exec", "show", exec_id, "--project", pid)["exec"]
    assert after["rulesSha256Computed"] != before["rulesSha256Computed"]
    frozen = ok(
        "exec", "freeze", exec_id, "--rules-decision", exec_world["decision"],
        "--project", pid, "--apply",
    )  # fmt: skip
    assert frozen["rulesSha256"] == after["rulesSha256Computed"]

    locked = exec_shown(exec_world, doc_id)
    for ref in (exec_id, doc_id):
        refused = exec_edit(
            exec_world, tmp_path, ref, "# Changed\n", locked["sha256"], "--apply"
        )
        assert refused["_exit"] == 7, refused
        assert refused["error"]["code"] == "DOC_LOCKED"
        assert refused["error"]["details"]["editLock"] == "status_not_draft"
    assert exec_shown(exec_world, doc_id)["sha256"] == locked["sha256"]


def test_doc_edit_requires_an_agent(tmp_path, monkeypatch):
    ok("demo", "init")
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    args = (
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(tmp_path, "# PLAN-002\n\nNo agent.\n"),
        "--expected-sha256", before["sha256"],
        "--project", PID,
        "--apply",
    )
    missing = run(*args)
    assert missing["_exit"] == 2, missing
    assert missing["error"]["code"] == "USAGE_BAD_ACTOR"
    reserved = run(*args, "--agent", "user")
    assert reserved["_exit"] == 2, reserved
    assert reserved["error"]["code"] == "USAGE_BAD_ACTOR"
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert after["sha256"] == before["sha256"]


def test_doc_publish_refuses_overview_documents_cleanly(tmp_path):
    ok("demo", "init")
    body = body_file(tmp_path, "# PLAN-002\n\nWrong command.\n")
    cases = {
        "PLAN-002": "methodology doc edit",
        "EV-PLAN-001-1": "ev publish",
        "RES-PLAN-001": "res publish",
    }
    for doc, command in cases.items():
        before = ok("methodology", "doc", "show", doc, "--project", PID)
        result = run(
            "methodology", "doc", "publish", "--new-version", doc,
            "--from", body,
            "--project", PID,
            "--agent", "test-model",
            "--apply",
        )
        assert result["_exit"] == 2, result
        assert result["error"]["code"] == "USAGE_BAD_VALUE"
        assert command in result["error"]["remediation"]
        assert "IntegrityError" not in json.dumps(result)
        after = ok("methodology", "doc", "show", doc, "--project", PID)
        assert after["sha256"] == before["sha256"]


def test_ev_publish_figure_paths_do_not_warn_unembedded(tmp_path):
    ok("demo", "init")
    base = ok("methodology", "doc", "show", "EV-PLAN-001-1", "--project", PID)["sha256"]
    raw = shown("EV-PLAN-001-1")["markdown"]
    candidate = tmp_path / "ev.md"
    candidate.write_text(raw + "\nPublished through ev publish.\n", encoding="utf-8")
    published = ok(
        "ev", "publish", "--new-version", EV_STEM,
        "--from-file", str(candidate),
        "--expected-sha256", base,
        "--project", PID,
        "--apply", "--no-quiet",
    )
    assert not published["pending"]
    rewritten = shown("EV-PLAN-001-1")["markdown"]
    assert "images/trpo-vs-ppo.svg" in rewritten
    findings = ok("check", "--project", PID)["findings"]
    assert not [
        f for f in findings if f["code"] == "EV.FIGURE_NOT_EMBEDDED"
    ], findings
    # Removing the embed (while the figure stays declared) still warns.
    unembedded = rewritten.replace("![[images/trpo-vs-ppo.svg]]", "")
    assert unembedded != rewritten
    candidate.write_text(unembedded, encoding="utf-8")
    base = ok("methodology", "doc", "show", "EV-PLAN-001-1", "--project", PID)["sha256"]
    ok(
        "ev", "publish", "--new-version", EV_STEM,
        "--from-file", str(candidate),
        "--expected-sha256", base,
        "--project", PID,
        "--apply", "--no-quiet",
    )
    findings = ok("check", "--project", PID)["findings"]
    assert [
        f for f in findings if f["code"] == "EV.FIGURE_NOT_EMBEDDED"
    ], findings


def test_doc_edit_names_its_version_mode_and_an_amend_keeps_the_number(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    head, body = split_frontmatter(shown("PLAN-002")["markdown"])
    args = (
        "methodology", "doc", "edit", "PLAN-002",
        "--from", body_file(tmp_path, body + "\nA small fix.\n"),
        "--expected-sha256", before["sha256"],
        "--project", PID, "--agent", "test-model",
    )  # fmt: skip
    refused = run(*args, "--apply")
    assert refused["_exit"] == 2
    assert refused["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    assert "--amend --apply" in refused["error"]["remediation"]
    done = ok(*args, "--amend", "--apply")
    assert done["versionSeq"] == before["versionSeq"] == 2
    assert done["version"] == {"seq": 2, "amendRev": 1} and done["amended"] is True
    after = ok("methodology", "doc", "show", "PLAN-002", "--project", PID)
    assert (after["versionSeq"], after["amendRev"]) == (2, 1)
    assert after["sha256"] == done["sha256"] != before["sha256"]
    edits = [e["payload"] for e in events() if e["payload"].get("op") == "doc.amend"]
    assert edits and edits[-1]["amendRev"] == 1

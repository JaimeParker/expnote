"""`methodology doc edit`: body-only edits of SQLite-carried Overview
documents from the CLI, through the same path as the Web editor."""

from __future__ import annotations

import hashlib
import json

from readkit import invoke
from typer.testing import CliRunner

from expnote.cli import app
from expnote.research import discuss_cli
from expnote.research.annotation_store import AnnotationStore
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
    before = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    raw = shown("DOC-0009")["markdown"]
    head, body = split_frontmatter(raw)
    new_body = body + "\nAdded by doc edit.\n"
    done = ok(
        "methodology", "doc", "edit", "DOC-0009",
        "--from", body_file(tmp_path, new_body),
        "--expected-sha256", before["sha256"],
        "--note", "tighten the question",
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert done["applied"] is True
    assert done["kind"] == "plan" and done["docId"] == "DOC-0009"
    assert done["beforeSha256"] == before["sha256"]
    assert done["versionSeq"] == 3
    assert done["sha256"] == hashlib.sha256((head + new_body).encode()).hexdigest()
    after = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    assert after["versionSeq"] == 3
    assert after["sha256"] == done["sha256"]
    assert shown("DOC-0009")["markdown"] == head + new_body
    with AnnotationStore.open(PID) as store:
        versions = store.conn.execute(
            "SELECT version_seq, source, change_note, author_type, author_model "
            "FROM doc_versions WHERE doc_id='DOC-0009' ORDER BY version_seq"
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
    assert edits and edits[-1]["docId"] == "DOC-0009"
    assert edits[-1]["kind"] == "plan"
    assert edits[-1]["beforeSha256"] == before["sha256"]
    assert edits[-1]["afterSha256"] == done["sha256"]


def test_doc_edit_dry_run_writes_nothing(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    edits_before = len([e for e in events() if e["payload"].get("op") == "doc.edit"])
    result = run(
        "methodology", "doc", "edit", "DOC-0009",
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
    after = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    assert after["versionSeq"] == 2 and after["sha256"] == before["sha256"]
    assert len([e for e in events() if e["payload"].get("op") == "doc.edit"]) == (
        edits_before
    )


def test_doc_edit_refuses_a_stale_sha(tmp_path):
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    result = run(
        "methodology", "doc", "edit", "DOC-0009",
        "--from", body_file(tmp_path, "# PLAN-002\n\nStale.\n"),
        "--expected-sha256", "0" * 64,
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert result["_exit"] == 5, result
    assert result["error"]["code"] == "CONFLICT"
    after = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    assert after["sha256"] == before["sha256"] and after["versionSeq"] == 2


def test_doc_edit_refuses_when_edit_is_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: True)
    ok("demo", "init")
    before = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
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
        "methodology", "doc", "edit", "DOC-0009",
        "--from", body_file(tmp_path, "# PLAN-002\n\nSwitched off.\n"),
        "--expected-sha256", before["sha256"],
        "--project", PID,
        "--agent", "test-model",
        "--apply",
    )
    assert result["_exit"] == 7, result
    assert result["error"]["code"] == "EDIT_DISABLED"
    assert "Settings > Documents" in result["error"]["remediation"]
    after = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    assert after["sha256"] == before["sha256"]


def test_doc_edit_refuses_a_plan_past_draft(tmp_path):
    ok("demo", "init")
    closed = ok("methodology", "doc", "show", "DOC-0004", "--project", PID)
    result = run(
        "methodology", "doc", "edit", "DOC-0004",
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


def test_doc_edit_requires_an_agent(tmp_path, monkeypatch):
    ok("demo", "init")
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    before = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    args = (
        "methodology", "doc", "edit", "DOC-0009",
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
    after = ok("methodology", "doc", "show", "DOC-0009", "--project", PID)
    assert after["sha256"] == before["sha256"]


def test_doc_publish_refuses_overview_documents_cleanly(tmp_path):
    ok("demo", "init")
    body = body_file(tmp_path, "# PLAN-002\n\nWrong command.\n")
    cases = {
        "DOC-0009": "methodology doc edit",
        "DOC-0006": "ev publish",
        "DOC-0008": "res publish",
    }
    for doc, command in cases.items():
        before = ok("methodology", "doc", "show", doc, "--project", PID)
        result = run(
            "methodology", "doc", "publish", doc,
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
    base = ok("methodology", "doc", "show", "DOC-0006", "--project", PID)["sha256"]
    raw = shown("DOC-0006")["markdown"]
    candidate = tmp_path / "ev.md"
    candidate.write_text(raw + "\nPublished through ev publish.\n", encoding="utf-8")
    published = ok(
        "ev", "publish", EV_STEM,
        "--from-file", str(candidate),
        "--expected-sha256", base,
        "--project", PID,
        "--apply", "--no-quiet",
    )
    assert not published["pending"]
    rewritten = shown("DOC-0006")["markdown"]
    assert "images/trpo-vs-ppo.svg" in rewritten
    findings = ok("check", "--project", PID)["findings"]
    assert not [
        f for f in findings if f["code"] == "EV.FIGURE_NOT_EMBEDDED"
    ], findings
    # Removing the embed (while the figure stays declared) still warns.
    unembedded = rewritten.replace("![[images/trpo-vs-ppo.svg]]", "")
    assert unembedded != rewritten
    candidate.write_text(unembedded, encoding="utf-8")
    base = ok("methodology", "doc", "show", "DOC-0006", "--project", PID)["sha256"]
    ok(
        "ev", "publish", EV_STEM,
        "--from-file", str(candidate),
        "--expected-sha256", base,
        "--project", PID,
        "--apply", "--no-quiet",
    )
    findings = ok("check", "--project", PID)["findings"]
    assert [
        f for f in findings if f["code"] == "EV.FIGURE_NOT_EMBEDDED"
    ], findings

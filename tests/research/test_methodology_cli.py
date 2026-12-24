"""The methodology commands (`expnote methodology`, alias `expnote discuss`):
the JSON shape of each read and agent write, one implementation under both
names, `trace` over a small graph, `check` over changed and missing sources,
and dry runs that write nothing.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
import typer.main
from readkit import invoke
from test_discussion_v3 import imported, write
from test_discussions import respond_fixture

from expnote.cli import app
from expnote.research.annotation_store import store_path
from expnote.research.registry import open_project
from expnote.research.writeback import project_state_dir

AGENT = "test-model"
REF = "Invented Author, Placeholder Title, 2026."


def m(*args, code=0, name="methodology"):
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def w(*args, code=0, name="methodology"):
    """An applied write by the test agent."""
    return m(*args, "--agent", AGENT, "--apply", code=code, name=name)


def rows(sql, *params):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def table_counts():
    names = [
        r["name"]
        for r in rows("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    ]
    return {n: rows(f"SELECT COUNT(*) AS c FROM {n}")[0]["c"] for n in names}


def audit_lines():
    path = project_state_dir("mockid") / "events.jsonl"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


@pytest.fixture
def project(tmp_path):
    imported(tmp_path)
    return tmp_path


def doc_ids():
    return [
        r["doc_id"] for r in rows("SELECT doc_id FROM discussion_docs ORDER BY doc_id")
    ]


def note_file(
    tmp_path, name="placeholder.md", text="# Placeholder note\n\nInvented.\n"
):
    path = tmp_path / "notes" / name
    write(path, text)
    return path


def new_decision(*extra, title="Placeholder decision"):
    data = w(
        "decision", "new", "--title", title, "--question", "Which one?",
        "--option", "a=Placeholder option a", "--option", "b=Placeholder option b",
        *extra,
    )["data"]  # fmt: skip
    return data["decision"]["id"]


def new_finding(source, *extra, statement="Placeholder statement."):
    data = w(
        "finding", "add", "--statement", statement, "--grade", "toy",
        "--source", json.dumps(source), *extra,
    )["data"]  # fmt: skip
    return data["finding"]["id"]


def graph(tmp_path):
    """A small graph: two Decisions (one depends on the other), a Finding with
    four kinds of sources supporting the first, a Question, a Risk, a Ruling."""
    vault = tmp_path / "vault"
    write(vault / "Folder" / "Placeholder Note.md", "# Heading\n\nInvented note.\n")
    md = note_file(tmp_path)
    doc = doc_ids()[0]
    dsn = new_decision("--topic", "toy", "--recommend", "a", "--describe", "a=First")
    other = new_decision("--depends-on", dsn, title="Placeholder dependent")
    fnd = w(
        "finding", "add", "--statement", "Placeholder statement.", "--grade", "toy",
        "--source", json.dumps({"kind": "markdown", "target": str(md), "anchor": "§1"}),
        "--source", json.dumps({"kind": "document", "target": doc, "version": 1}),
        "--source", json.dumps({
            "kind": "zotero", "target": "ABCD2345", "title": "Placeholder paper",
            "citation": REF, "library": "group:42",
        }),
        "--source", json.dumps({
            "kind": "obsidian", "target": "Folder/Placeholder Note",
            "vaultRoot": str(vault),
        }),
        "--supports", dsn,
    )["data"]["finding"]["id"]  # fmt: skip
    qst = w("question", "new", "--text", "Placeholder question?", "--raised-in", "toy")[
        "data"
    ]["question"]["id"]
    rsk = w(
        "risk", "add", "--statement", "Placeholder risk.", "--fallback",
        "Placeholder fallback.", "--depends-on", dsn,
    )["data"]["risk"]["id"]  # fmt: skip
    text = tmp_path / "ruling.txt"
    text.write_text("Placeholder ruling text.\n", encoding="utf-8")
    rul = w(
        "ruling", "propose", "--set", "subject", "--title", "Placeholder ruling",
        "--text-file", text, "--topic", "toy", "--reason", "Placeholder reason.",
    )["data"]["ruling"]["id"]  # fmt: skip
    return dict(dsn=dsn, other=other, fnd=fnd, qst=qst, rsk=rsk, rul=rul, md=md,
                vault=vault, doc=doc)  # fmt: skip


# ---- the command group -------------------------------------------------------------


def test_methodology_is_listed_and_discuss_is_a_hidden_alias(project):
    root = typer.main.get_command(app)
    assert root.commands["discuss"].hidden and not root.commands["methodology"].hidden
    assert root.commands["discuss"].commands.keys() == (
        root.commands["methodology"].commands.keys()
    )
    out = " ".join(invoke("--help").output.replace("│", " ").split())
    assert "methodology" in out
    for name in ("trace", "decisions", "questions", "risks", "agreements", "check"):
        assert name in invoke("methodology", "--help").output, name
    # The user's acts (5.4) are commands the agent runs with the user's words.
    for user_act in (
        ("ruling", "approve"), ("ruling", "reject"), ("agreement", "approve"),
        ("agreement", "retire"), ("agreement", "add"), ("glossary", "agree"),
        ("glossary", "retire"), ("question", "drop"), ("decision", "answer"),
        ("decision", "reopen"), ("round", "close"), ("batch", "instruct"),
        ("batch-actions", "set"),
    ):  # fmt: skip
        group = root.commands["methodology"].commands[user_act[0]]
        assert user_act[1] in group.commands, user_act


def test_discuss_and_methodology_run_one_implementation(project, tmp_path):
    g = graph(tmp_path)
    invocations = [
        ("status",),
        ("ruling", "list"),
        ("decisions", "--status", "all"),
        ("questions", "--status", "all"),
        ("risks", "--status", "all"),
        ("agreements", "--all"),
        ("review",),
        ("show", g["dsn"]),
        ("show", g["doc"]),
        ("source", "list", g["fnd"]),
        ("trace", g["dsn"], "--depth", "2"),
        ("check",),
        ("topic", "list"),
        ("glossary", "list", "--project-wide"),
        ("decision", "new", "--title", "Preview", "--question", "Q?",
         "--option", "a=One", "--option", "b=Two", "--agent", AGENT),
        ("decision", "flag", g["dsn"], "--reason", "R", "--agent", AGENT),
    ]  # fmt: skip
    for args in invocations:
        a = invoke("methodology", *args, "--json")
        b = invoke("discuss", *args, "--json")
        assert a.exit_code == b.exit_code, (args, a.output, b.output)
        ea, eb = json.loads(a.stdout), json.loads(b.stdout)
        assert ea["command"].startswith("methodology "), ea["command"]
        assert eb["command"] == "discuss" + ea["command"][len("methodology") :]
        ea.pop("command"), eb.pop("command")
        assert ea == eb, args


# ---- reads -------------------------------------------------------------------------


def test_read_commands_have_their_json_shape(project, tmp_path):
    g = graph(tmp_path)
    status = m("status")["data"]
    assert status == {
        "adoption": {"adopted": False},
        "rulings": {"inForce": 0, "proposed": 1, "pendingTexts": 1},
        "decisions": {"open": 2, "decided": 0, "review": 0, "agentDefault": 0},
        "questions": {"open": 1},
        "risks": {"open": 1},
        "batches": {"open": 0, "uninstructed": 0},
        "warnings": [],
        "requestedPlans": [],
    }
    sets = m("ruling", "list")["data"]["sets"]
    assert [s["key"] for s in sets] == [
        "subject",
        "constraints",
        "main-line",
        "evaluation",
    ]
    (ruling,) = sets[0]["rulings"]
    assert set(ruling) == {
        "id", "set", "ordinal", "title", "state", "version", "text", "textId",
        "pending",
    }  # fmt: skip
    assert ruling["text"] is None and ruling["pending"]["action"] == "create"
    assert set(ruling["pending"]) == {
        "textId", "action", "body", "reason", "proposedIn", "proposedBy",
    }  # fmt: skip
    decisions = m("decisions")["data"]["decisions"]
    assert [d["id"] for d in decisions] == [g["dsn"], g["other"]]
    assert set(decisions[0]) == {
        "id", "title", "question", "status", "decidedBy", "chosen", "answerText",
        "options", "reasons", "methodRef", "version", "standing", "reviewMarks",
        "willSupersede", "words", "sources", "findings", "plans", "raisedIn",
        "dependsOn", "supersedes", "topic",
    }  # fmt: skip
    assert decisions[0]["options"][0] == {
        "label": "a", "text": "Placeholder option a", "description": "First",
        "recommended": True,
    }  # fmt: skip
    assert m("decisions", "--decided-by", "user")["data"]["decisions"] == []
    (question,) = m("questions")["data"]["questions"]
    assert question["raisedIn"] == ["toy"] and set(question) == {
        "id", "text", "status", "answer", "closedBy", "closedAt", "version", "raisedIn",
        "findings", "sources",
    }  # fmt: skip
    (risk,) = m("risks")["data"]["risks"]
    assert (
        risk["dependsOn"] == [g["dsn"]] and risk["fallback"] == "Placeholder fallback."
    )
    assert m("review")["data"] == {"items": []}
    sources = m("source", "list", g["fnd"])["data"]["sources"]
    assert [s["kind"] for s in sources] == [
        "markdown",
        "document",
        "zotero",
        "obsidian",
    ]
    for source in sources:
        assert {"ref", "kind", "target", "anchor", "title", "state", "url"} <= set(
            source
        )
    shown = m("show", g["fnd"])["data"]
    assert set(shown) == {
        "record", "links", "sources", "history", "words", "archive", "successors",
        "supersededBy",
    }  # fmt: skip
    assert shown["record"]["kind"] == "finding" and shown["record"]["grade"] == "toy"
    assert [link["dst"] for link in shown["links"]["out"]] == [g["dsn"]]
    assert shown["history"][0]["action"] == "record" and shown["words"] == []
    assert m("show", "toy")["data"]["record"]["kind"] == "topic"
    assert m("show", "NOPE-1", code=3)["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert m("show", g["dsn"], "--lines", "1:2", code=2)["error"]["code"] == (
        "USAGE_BAD_OPTION"
    )
    assert m("decisions", "--status", "maybe", code=2)["error"]["code"] == (
        "USAGE_BAD_OPTION"
    )


def test_agreements_list_and_show_by_object_id(project):
    wa = w("agreement", "propose", "--text", "Placeholder agreement.", "--note", "N")[
        "data"
    ]["agreement"]
    assert wa == {
        "id": "WA-0001", "text": "Placeholder agreement.", "status": "proposed",
        "proposedBy": f"agent:{AGENT}", "inForce": False, "note": "N", "replaces": [],
        "createdAt": wa["createdAt"], "updatedAt": wa["updatedAt"],
    }  # fmt: skip
    assert m("agreements")["data"]["agreements"] == [{**wa, "words": []}]
    shown = m("show", "WA-0001")["data"]
    assert shown["record"]["kind"] == "agreement" and shown["record"]["via"] == "table"
    assert [e["action"] for e in shown["history"]] == ["propose"]
    terms = m("glossary", "list", "--project-wide")["data"]["items"]
    assert terms == []


# ---- trace -------------------------------------------------------------------------


def test_trace_follows_a_small_graph_with_sources(project, tmp_path):
    g = graph(tmp_path)
    third = new_decision("--depends-on", g["other"], title="Placeholder third")
    w("link", "add", g["dsn"], "depends-on", g["other"], code=0)
    trace = m("trace", g["other"], "--depth", "2")["data"]
    assert trace["decision"]["id"] == g["other"]
    assert trace["dependsOn"] == [
        {"id": g["dsn"], "kind": "decision", "status": "open", "rel": "depends-on"}
    ]
    assert [(d["id"], d["depth"]) for d in trace["dependents"]] == [
        (third, 1), (g["dsn"], 1), (g["rsk"], 2),
    ]  # fmt: skip
    trace = m("trace", g["dsn"])["data"]
    assert set(trace) == {
        "decision", "findings", "plans", "dependents", "dependsOn", "supersedes",
        "raisedIn", "reviewMarks",
    }  # fmt: skip
    assert trace["raisedIn"] == [{"id": "toy", "kind": "topic", "status": None}]
    assert [(d["id"], d["kind"]) for d in trace["dependents"]] == [
        (g["other"], "decision"), (g["rsk"], "risk"),
    ]  # fmt: skip
    (finding,) = trace["findings"]
    assert finding["id"] == g["fnd"] and finding["rel"] == "supports"
    assert finding["noConsequence"] is None and finding["grade"] == "toy"
    by_kind = {s["kind"]: s for s in finding["sources"]}
    assert by_kind["markdown"]["path"] == str(g["md"].resolve())
    assert by_kind["markdown"]["url"].endswith(
        f"/methodology/sources/{by_kind['markdown']['ref']}/view"
    )
    assert by_kind["markdown"]["title"] == "Placeholder note"
    assert by_kind["document"]["version"] == 1
    assert by_kind["document"]["url"] == (f"#/p/mockid/methodology/doc/{g['doc']}?v=1")
    assert by_kind["zotero"]["url"] == "zotero://select/groups/42/items/ABCD2345"
    assert by_kind["zotero"]["state"] == "unchecked"
    assert by_kind["zotero"]["citation"] == REF
    assert by_kind["obsidian"]["url"] == (
        "obsidian://open?vault=vault&file=Folder%2FPlaceholder%20Note"
    )
    assert by_kind["obsidian"]["state"] == "ok"
    assert m("trace", g["fnd"], code=2)["error"]["code"] == "USAGE_BAD_OPTION"
    assert m("trace", g["dsn"], "--depth", "4", code=2)["error"]["code"] == (
        "USAGE_BAD_OPTION"
    )


def test_a_web_ui_answer_surfaces_chosen_and_typed_text_everywhere(project):
    """Mirror of the DSN-0036 flow: a Web-UI answer's typed sentence reads
    back next to `chosen` (`answerText` / `quote` / `words[].quote`) on
    `decisions`, `show`, `trace` and plain-text `inbox`, while `reasons`
    (the agent's note) stays empty -- the user's words are never copied
    into `reasons`."""
    from expnote.research import methodology_store as ms
    from expnote.research.annotation_store import AnnotationStore

    rec = new_decision("--option", "c=Placeholder option c")
    typed = "Placeholder typed sentence for a."
    with AnnotationStore.open("mockid") as store:
        shown = [
            {"label": o["label"], "description": o["text"], "act": o["label"]}
            for o in ms.decision(store, rec)["options"]
        ]
        words = ms.page_words(
            ("a",), shown=shown, description="Which one?", quote=typed
        )
        ms.answer_decision(store, rec, "a", by=words)
        stored = ms.decision(store, rec)
    # The attribution invariant: `reasons` is the agent's note, untouched.
    assert stored["reasons"] == ""
    assert stored["answers"][-1]["reasons"] == ""
    # `decisions`: chosen + answerText + words[].quote at the top level.
    (card,) = [d for d in m("decisions")["data"]["decisions"] if d["id"] == rec]
    assert card["chosen"]["label"] == "a"
    assert card["reasons"] == ""
    assert card["answerText"] == typed
    assert card["words"][0]["quote"] == typed
    # `show`: record.answerText, record.answers[].quote / words.quote, and
    # the top-level `words` of the show payload.
    shown_data = m("show", rec)["data"]
    record = shown_data["record"]
    assert record["chosen"]["label"] == "a"
    assert record["answerText"] == typed
    assert record["answers"][0]["quote"] == typed
    assert record["answers"][0]["words"]["quote"] == typed
    assert record["answers"][0]["reasons"] == ""
    assert any(w["quote"] == typed for w in shown_data["words"])
    # `trace`: the decision sub-object carries the same pair.
    traced = m("trace", rec)["data"]["decision"]
    assert traced["answerText"] == typed
    assert traced["reasons"] == ""
    # Plain-text `inbox` (no --json) names the DSN, the option and the text.
    out = invoke("methodology", "inbox")
    assert out.exit_code == 0, out.output
    assert rec in out.stdout
    assert "(a)" in out.stdout
    assert typed in out.stdout


# ---- check -------------------------------------------------------------------------


def snapshot(*roots):
    """{path: (mtime_ns, bytes)} of every file under the roots."""
    out = {}
    for root in roots:
        for path in sorted(Path(root).rglob("*")):
            if path.is_file():
                out[str(path)] = (path.stat().st_mtime_ns, path.read_bytes())
    return out


def test_check_reports_changed_and_missing_sources_and_writes_no_target(
    project, tmp_path
):
    g = graph(tmp_path)
    vault_root = open_project("mockid").resolved.vault_root
    note = g["vault"] / "Folder" / "Placeholder Note.md"
    assert m("check")["data"]["counts"]["warn"] == m("check")["data"]["counts"]["warn"]
    first = {f["code"] for f in m("check")["data"]["findings"]}
    assert not first & {"SOURCE.CHANGED", "SOURCE.MISSING"}
    g["md"].write_text("# Placeholder note\n\nChanged text.\n", encoding="utf-8")
    note.unlink()
    targets = snapshot(g["md"].parent, g["vault"], vault_root)
    events = rows("SELECT COUNT(*) AS c FROM record_events")[0]["c"]

    result = m("check")
    found = {(f["code"], f["where"]) for f in result["data"]["findings"]}
    refs = {
        s["kind"]: s["ref"] for s in m("source", "list", g["fnd"])["data"]["sources"]
    }
    assert ("SOURCE.CHANGED", f"{g['fnd']} source {refs['markdown']}") in found
    assert ("SOURCE.MISSING", f"{g['fnd']} source {refs['obsidian']}") in found
    assert result["data"]["counts"]["fail"] == 0
    assert snapshot(g["md"].parent, g["vault"], vault_root) == targets
    assert rows("SELECT COUNT(*) AS c FROM record_events")[0]["c"] == events
    stored = {
        s["kind"]: s["state"] for s in m("source", "list", g["fnd"])["data"]["sources"]
    }
    assert stored["markdown"] == "ok" and stored["obsidian"] == "ok"

    recorded = m("check", "--apply", "--agent", AGENT)
    assert recorded["data"]["applied"] is True
    stored = {
        s["kind"]: s["state"] for s in m("source", "list", g["fnd"])["data"]["sources"]
    }
    assert stored == {
        "markdown": "changed", "document": "ok", "zotero": "unchecked",
        "obsidian": "missing",
    }  # fmt: skip
    after = rows("SELECT COUNT(*) AS c FROM record_events")[0]["c"]
    assert after == events + 2
    m("check", "--apply", "--agent", AGENT)
    assert rows("SELECT COUNT(*) AS c FROM record_events")[0]["c"] == after
    assert snapshot(g["md"].parent, g["vault"], vault_root) == targets

    refreshed = w("source", "refresh", str(refs["markdown"]))["data"]["source"]
    assert refreshed["state"] == "ok"
    found = {(f["code"], f["where"]) for f in m("check")["data"]["findings"]}
    assert ("SOURCE.CHANGED", f"{g['fnd']} source {refs['markdown']}") not in found


def test_check_reports_document_anchors_and_newer_versions(project, tmp_path):
    md = note_file(tmp_path)
    doc = doc_ids()[0]
    new_finding(
        {"kind": "document", "target": doc, "version": 1, "anchor": '"no such words"'}
    )
    new_finding(
        {"kind": "markdown", "target": str(md)}, statement="Second placeholder."
    )
    found = {f["code"]: f for f in m("check")["data"]["findings"]}
    assert "anchor" in found["SOURCE.MISSING"]["message"]
    assert found["METHOD.ORPHAN"]["level"] == "WARN"


def test_check_structure_findings_and_exit_code(project, tmp_path):
    g = graph(tmp_path)
    conn = sqlite3.connect(store_path("mockid"))
    with conn:
        conn.execute(
            "UPDATE records SET created_at='2020-01-01T00:00:00+00:00' WHERE rec_id=?",
            (g["qst"],),
        )
        conn.execute(
            "UPDATE links SET created_at='2020-01-01T00:00:00+00:00' WHERE src=?",
            (g["qst"],),
        )
    conn.close()
    found = {(f["code"], f["where"]) for f in m("check")["data"]["findings"]}
    assert ("METHOD.QUESTION_STALE", g["qst"]) in found
    assert ("METHOD.ORPHAN", g["rul"]) in found
    assert ("METHOD.ORPHAN", g["dsn"]) not in found
    rsk = w("risk", "add", "--statement", "Lonely risk.", "--fallback", "F.")["data"][
        "risk"
    ]["id"]
    found = {(f["code"], f["where"]) for f in m("check")["data"]["findings"]}
    assert ("METHOD.RISK_NO_LINK", rsk) in found
    # A Finding without a source cannot be written through the store; the
    # check finds one made behind its back.
    conn = sqlite3.connect(store_path("mockid"))
    with conn:
        conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES('FND-0900', 'finding', 'x', '2026-01-01T00:00:00', 'system')"
        )
        conn.execute(
            "INSERT INTO findings(rec_id, statement, grade, recorded_by) "
            "VALUES('FND-0900', 'Bare.', 'toy', 'system')"
        )
    conn.close()
    result = m("check", code=1)
    assert result["data"]["counts"]["fail"] == 1 and result["data"]["clean"] is False
    assert result["data"]["findings"][0]["code"] == "METHOD.FINDING_NO_SOURCE"


# ---- writes ------------------------------------------------------------------------


def test_agent_writes_have_their_json_shape(project, tmp_path):
    g = graph(tmp_path)
    md2 = note_file(tmp_path, "second.md", "# Second\n\nInvented.\n")
    before = len(audit_lines())

    decision = w(
        "decision",
        "default",
        g["other"],
        "--option",
        "a",
        "--method-ref",
        REF,
        "--reasons",
        "Placeholder reasons.",
    )["data"]
    assert decision["applied"] is True
    assert decision["decision"]["status"] == "decided"
    assert decision["decision"]["decidedBy"] == "agent-default"
    assert decision["decision"]["chosen"] == {
        "label": "a",
        "text": "Placeholder option a",
    }
    assert m("status")["data"]["decisions"]["agentDefault"] == 1

    flagged = w(
        "decision", "flag", g["other"], "--reason", "Placeholder.", "--source", g["fnd"]
    )["data"]["decision"]
    assert (
        flagged["status"] == "review"
        and flagged["reviewMarks"][0]["source"] == g["fnd"]
    )
    (item,) = m("review")["data"]["items"]
    assert item["id"] == g["other"] and item["kind"] == "decision"
    assert set(item) == {
        "id",
        "kind",
        "mark",
        "reason",
        "source",
        "markedBy",
        "markedAt",
    }
    changed = w(
        "decision", "change", g["other"], "--option", "b", "--reasons", "Placeholder."
    )["data"]["decision"]
    assert changed["chosen"]["label"] == "b" and changed["reviewMarks"] == []
    w("decision", "flag", g["other"], "--reason", "Again.")
    kept = w("decision", "keep", g["other"])["data"]["decision"]
    assert kept["status"] == "decided"
    added = w(
        "decision",
        "option-add",
        g["dsn"],
        "--option",
        "c=Third option",
        "--describe",
        "Desc",
        "--recommend",
    )["data"]["decision"]
    assert added["options"][-1] == {
        "label": "c",
        "text": "Third option",
        "description": "Desc",
        "recommended": True,
    }
    gone = w(
        "decision",
        "new",
        "--title",
        "T",
        "--question",
        "Q?",
        "--option",
        "only=Single",
        "--allow-single",
    )["data"]["decision"]
    withdrawn = w("decision", "withdraw", gone["id"], "--reason", "Placeholder.")
    assert withdrawn["command"] == "methodology decision withdraw"
    assert withdrawn["data"]["decision"]["status"] == "withdrawn"

    source = w(
        "source",
        "add",
        g["dsn"],
        "--kind",
        "markdown",
        "--target",
        md2,
        "--note",
        "Why.",
    )["data"]["source"]
    assert source["kind"] == "markdown" and source["title"] == "Second"
    assert source["note"] == "Why." and source["state"] == "ok"
    removed = w("source", "remove", str(source["ref"]), "--reason", "Gone.")["data"]
    assert removed["source"]["removedAt"]
    refs = m("source", "list", g["fnd"])["data"]["sources"]
    for ref in refs[1:]:
        w("source", "remove", str(ref["ref"]), "--reason", "Trim.")
    last = w("source", "remove", str(refs[0]["ref"]), "--reason", "No.", code=2)
    assert last["error"]["code"] == "FINDING_NEEDS_SOURCE"

    answered = w(
        "question",
        "answer",
        g["qst"],
        "--answer",
        "Placeholder answer.",
        "--finding",
        g["fnd"],
    )["data"]["question"]
    assert answered["status"] == "answered"
    assert m("show", g["qst"])["data"]["links"]["in"][0]["src"] == g["fnd"]
    qst2 = w("question", "new", "--text", "Second?")["data"]["question"]["id"]
    w("link", "add", g["dsn"], "supersedes", qst2)
    converted = w("question", "convert", qst2, "--to", g["dsn"])["data"]["question"]
    assert converted["status"] == "converted"

    fnd2 = new_finding({"kind": "markdown", "target": str(md2)}, statement="Second.")
    retracted = w(
        "finding",
        "retract",
        g["fnd"],
        "--reason",
        "Placeholder.",
        "--superseded-by",
        fnd2,
    )["data"]["finding"]
    assert retracted["status"] == "retracted"
    refused = w("finding", "no-consequence", fnd2, "--reason", "R.", code=5)
    assert refused["error"]["code"] == "NOT_A_PLAN_FINDING"

    realized = w(
        "risk",
        "set",
        g["rsk"],
        "--status",
        "realized",
        "--note",
        "N.",
        "--evidence",
        fnd2,
    )["data"]
    assert realized["risk"]["status"] == "realized" and realized["flagged"] == []
    reopened = w("risk", "set", g["rsk"], "--status", "open")["data"]["risk"]
    assert reopened["status"] == "open"
    retired = w("risk", "set", g["rsk"], "--status", "retired", "--note", "N.")
    assert retired["data"]["risk"]["status"] == "retired"

    link = w("link", "add", fnd2, "supports", g["other"], "--note", "n")["data"]["link"]
    assert link == {"link": link["link"], "src": fnd2, "rel": "supports",
                    "dst": g["other"], "note": "n"}  # fmt: skip
    unlinked = w("link", "remove", fnd2, "supports", g["other"], "--reason", "r")
    assert unlinked["data"]["link"]["removed"] is True

    text = tmp_path / "amend.txt"
    text.write_text("Amended placeholder text.\n", encoding="utf-8")
    withdrawn = w("ruling", "withdraw", g["rul"])["data"]["ruling"]
    assert withdrawn["state"] == "rejected" and withdrawn["pending"] is None
    refused = w("ruling", "amend", g["rul"], "--text-file", text, "--reason", "r",
                code=5)  # fmt: skip
    assert refused["error"]["code"] == "CONFLICT"
    refused = w("ruling", "retire", g["rul"], "--reason", "r", code=5)
    assert refused["error"]["code"] == "CONFLICT"

    payloads = [json.loads(line)["payload"] for line in audit_lines()[before:]]
    ours = [p for p in payloads if p.get("command", "").startswith("methodology ")]
    assert "methodology decision default" in {p["command"] for p in ours}
    assert {p["actor"] for p in ours} == {f"agent:{AGENT}"}
    from expnote.research import discussions

    codes = {f[0] for f in discussions.health(open_project("mockid"))}
    assert "DISCUSS_EXPORT_DIVERGED" not in codes


def test_dry_run_writes_nothing(project, tmp_path):
    g = graph(tmp_path)
    md = note_file(tmp_path, "dry.md")
    counts, lines = table_counts(), audit_lines()
    store_file = store_path("mockid")
    mtime = store_file.stat().st_mtime_ns
    text = tmp_path / "ruling.txt"
    previews = [
        ("ruling", "propose", "--set", "evaluation", "--title", "T", "--text-file",
         text, "--topic", "toy"),
        ("ruling", "withdraw", g["rul"]),
        ("decision", "new", "--title", "T", "--question", "Q?", "--option", "a=A",
         "--option", "b=B"),
        ("decision", "default", g["dsn"], "--option", "a", "--method-ref", REF,
         "--reasons", "R."),
        ("decision", "option-add", g["dsn"], "--option", "z=Z"),
        ("decision", "withdraw", g["dsn"], "--reason", "R."),
        ("question", "new", "--text", "Q?"),
        ("finding", "add", "--statement", "S.", "--grade", "toy", "--source",
         json.dumps({"kind": "markdown", "target": str(md)})),
        ("finding", "retract", g["fnd"], "--reason", "R."),
        ("source", "add", g["dsn"], "--kind", "markdown", "--target", md),
        ("risk", "add", "--statement", "S.", "--fallback", "F."),
        ("risk", "set", g["rsk"], "--status", "retired", "--note", "N."),
        ("link", "add", g["fnd"], "supports", g["other"]),
        ("agreement", "propose", "--text", "T."),
    ]  # fmt: skip
    for args in previews:
        result = m(*args, "--agent", AGENT, code=4)
        assert result["data"]["applied"] is False, args
    assert table_counts() == counts
    assert audit_lines() == lines
    assert store_file.stat().st_mtime_ns == mtime
    preview = m(
        "decision",
        "new",
        "--title",
        "T",
        "--question",
        "Q?",
        "--option",
        "a=A",
        "--option",
        "b=B",
        "--agent",
        AGENT,
        code=4,
    )["data"]
    applied = w("decision", "new", "--title", "T", "--question", "Q?", "--option",
                "a=A", "--option", "b=B")["data"]  # fmt: skip
    assert {**preview, "applied": True} == applied


def test_writes_name_the_agent_and_user_acts_stay_with_the_user(
    project, tmp_path, monkeypatch
):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    refused = m("question", "new", "--text", "Q?", "--apply", code=2)
    assert refused["error"]["code"] == "USAGE_BAD_ACTOR"
    monkeypatch.setenv("EXPNOTE_ACTOR", "cli")
    malformed = m("question", "new", "--text", "Q?", code=2)["error"]
    assert malformed["code"] == "USAGE_BAD_ACTOR"
    # A malformed variable is called malformed, not reported as a missing agent.
    assert "malformed" in malformed["message"] and "'cli'" in malformed["message"]
    assert "EXPNOTE_ACTOR=agent:<model>" in malformed["remediation"]
    # --agent wins over the variable.
    assert m("question", "new", "--text", "Q2?", "--agent", AGENT, code=4)["ok"] is True
    monkeypatch.setenv("EXPNOTE_ACTOR", "agent:user")
    assert m("question", "new", "--text", "Q?", code=2)["error"]["code"] == (
        "USAGE_BAD_ACTOR"
    )
    monkeypatch.setenv("EXPNOTE_ACTOR", "agent:env-model")
    made = m("question", "new", "--text", "Q?", "--apply")["data"]["question"]
    shown = m("show", made["id"])["data"]
    assert shown["record"]["createdBy"] == "agent:env-model"

    old = new_decision()
    respond_answer = rows("SELECT 1 FROM method_decisions WHERE rec_id=?", old)
    assert respond_answer
    # The user's answer is C4's command; the store's own path decides it here.
    from expnote.research import methodology_store as ms
    from expnote.research.annotation_store import AnnotationStore

    with AnnotationStore.open("mockid") as store:
        ms.answer_decision(
            store, old, "a", by=ms.quoted("Placeholder words.", relayed_by="agent:x")
        )
    new = new_decision(title="Successor")
    w("decision", "default", new, "--option", "a", "--method-ref", REF,
      "--reasons", "R.")  # fmt: skip
    refused = w("link", "add", new, "supersedes", old, code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"
    refused = w("link", "add", "toy", "supports", old, code=2)
    assert refused["error"]["code"] == "LINK_RULE_VIOLATED"
    # A user act without the user's words is refused before anything else.
    refused = w("ruling", "approve", "RUL-0001", "--text-id", "1", code=7)
    assert refused["error"]["code"] == "USER_WORDS_REQUIRED"


# ---- the old commands under shared names ---------------------------------------------


def test_old_commands_under_shared_names_keep_working(project, tmp_path):
    doc = doc_ids()[0]
    shown = m("show", doc, name="discuss")
    assert shown["command"] == "discuss show" and shown["data"]["doc_id"] == doc
    respond_fixture(
        tmp_path,
        {"decisions": [{"question": "Which placeholder?", "options": [
            {"label": "A", "description": "first"},
            {"label": "B", "description": "second"},
        ]}]},
    )  # fmt: skip
    dq = rows("SELECT id FROM user_decisions ORDER BY id")[-1]["id"]
    withdrawn = m("decision", "withdraw", dq, "--reason", "Placeholder.", "--apply",
                  name="discuss")  # fmt: skip
    assert withdrawn["command"] == "discuss decision withdraw"
    assert "applied" not in withdrawn["data"]
    listed = m("review", "list", name="discuss")
    assert listed["command"] == "discuss review list" and "items" in listed["data"]
    assert m("review", name="discuss")["command"] == "discuss review"


# ---- review findings: unreadable targets, status columns, conversion -----------------


def test_check_reports_an_unreadable_target_and_checks_the_others(project, tmp_path):
    folder = note_file(tmp_path, "folder.md")
    locked = note_file(tmp_path, "locked.md")
    changed = note_file(tmp_path, "changed.md")
    ids = [
        new_finding({"kind": "markdown", "target": str(path)}, statement=f"{n}.")
        for n, path in (("Folder", folder), ("Locked", locked), ("Changed", changed))
    ]
    folder.unlink()
    folder.mkdir()
    changed.write_text("# Placeholder note\n\nOther text.\n", encoding="utf-8")
    locked.chmod(0)
    try:
        for args in ((), ("--apply", "--agent", AGENT)):
            found = {
                (f["code"], f["where"].split(" ")[0]): f["message"]
                for f in m("check", *args)["data"]["findings"]
            }
            assert "SOURCE_NOT_A_FILE" in found[("SOURCE.UNREADABLE", ids[0])]
            assert ("SOURCE.CHANGED", ids[2]) in found
            if os.geteuid() != 0:
                assert "SOURCE_UNREADABLE" in found[("SOURCE.UNREADABLE", ids[1])]
        assert m("source", "list", ids[2])["data"]["sources"][0]["state"] == "changed"
    finally:
        locked.chmod(0o644)


def _in_force_ruling(title):
    from expnote.research import methodology_store as ms
    from expnote.research.annotation_store import AnnotationStore

    with AnnotationStore.open("mockid") as store:
        rul = ms.propose_ruling(
            store, set_key="main-line", title=title, body=f"{title} text.",
            proposed_in="toy", by=f"agent:{AGENT}",
        )  # fmt: skip
        text_id = ms.ruling(store, rul)["pending"]["text_id"]
        ms.approve_ruling(
            store, rul, text_id=text_id,
            by=ms.quoted("Placeholder approval.", relayed_by=f"agent:{AGENT}"),
        )  # fmt: skip
    return rul


def test_superseded_comes_from_the_record_status_not_a_link(project):
    first, second = _in_force_ruling("First"), _in_force_ruling("Second")
    # Two Rulings in force joined by a supersedes link, made behind the store.
    conn = sqlite3.connect(store_path("mockid"))
    with conn:
        conn.execute(
            "INSERT INTO links(src, rel, dst, created_by, created_at) "
            "VALUES(?, 'supersedes', ?, 'system', '2026-01-01T00:00:00')",
            (second, first),
        )
    conn.close()
    shown = m("show", first)["data"]
    assert shown["record"]["state"] == "in-force" and shown["supersededBy"] == []
    assert [link["src"] for link in shown["links"]["in"]] == [second]
    assert m("status")["data"]["rulings"]["inForce"] == 2
    listed = {
        r["id"]: r["state"] for r in m("ruling", "list")["data"]["sets"][2]["rulings"]
    }
    assert listed == {first: "in-force", second: "in-force"}
    dsn = new_decision()
    qst = w("question", "new", "--text", "Placeholder?")["data"]["question"]["id"]
    w("question", "convert", qst, "--to", dsn)
    shown = m("show", qst)["data"]
    assert shown["record"]["status"] == "converted"
    assert shown["supersededBy"] == [{"id": dsn, "kind": "decision"}]


def test_question_converts_only_into_an_open_decision(project):
    withdrawn, decided = new_decision(), new_decision(title="Decided")
    w("decision", "withdraw", withdrawn, "--reason", "Placeholder.")
    w("decision", "default", decided, "--option", "a", "--method-ref", REF,
      "--reasons", "R.")  # fmt: skip
    qst = w("question", "new", "--text", "Placeholder?")["data"]["question"]["id"]
    counts = table_counts()
    for target, status in ((withdrawn, "withdrawn"), (decided, "decided")):
        for extra, code in (((), 5), (("--apply",), 5)):
            refused = m("question", "convert", qst, "--to", target, "--agent", AGENT,
                        *extra, code=code)  # fmt: skip
            assert refused["error"]["code"] == "CONFLICT"
            assert status in refused["error"]["message"]
    assert table_counts() == counts
    assert m("show", qst)["data"]["record"]["status"] == "open"


def test_an_analysis_source_links_to_the_workspace_document_page():
    from expnote.research.methodology_cli import source_url

    ref = {
        "kind": "plan-material",
        "plan_part": "analysis",
        "target": "toy space:doc00007",
        "ref_id": 3,
        "location": None,
    }
    url = source_url(ref, "mockid")
    # The web server serves the workspace's document page at `/`, beside the
    # research pages at `/research/`; the link is absolute so it works from
    # them, and the workspace of the target stays in it.
    assert url == "/?workspace=toy%20space#/doc/doc00007"
    other = {**ref, "plan_part": "result", "target": "RES-1", "location": None}
    assert source_url(other, "mockid") == "#/p/mockid/note/RES-1"


def test_an_evidence_source_links_to_the_id_of_a_stored_page():
    from expnote.research.methodology_cli import source_url

    ref = {
        "kind": "plan-material",
        "plan_part": "evidence",
        "target": "EV-PLAN-001-1",
        "ref_id": 3,
        "location": "EV--PLAN-001 Demo page.md",
    }
    assert source_url(ref, "mockid") == "#/p/mockid/ev/EV-PLAN-001-1"
    held = {**ref, "location": "/vault/Study/EV--PLAN-001 Demo page.md"}
    assert source_url(held, "mockid") == "#/p/mockid/ev/EV--PLAN-001%20Demo%20page"


def test_one_web_server_serves_the_research_pages_and_the_workspace_page(
    project, tmp_path
):
    from fastapi.testclient import TestClient

    from expnote.web import create_app

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = create_app(workspace)
    client = TestClient(app)
    index = client.get("/")
    assert index.status_code == 200 and "/research/research.js" in index.text
    assert client.get("/research/").status_code == 200
    # The shell's Runs views open an analysis at `#/doc/<id>`.
    runs_routes = client.get("/research/runs/index.js")
    assert runs_routes.status_code == 200 and "#/doc/" in runs_routes.text
    # The page the analysis link opens reads `/api/docs/<id>` of this server.
    assert "/api/docs/{doc_id}" in {getattr(r, "path", None) for r in app.routes}

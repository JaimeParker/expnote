"""Links follow a rename: `run rename` and a retitled document rewrite the
`[[...]]` / `![[...]]` links that pointed at them.

Every name, id and body is invented placeholder text.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.db import connect
from expnote.research import runs_docs
from expnote.research.textkit import retarget_raw, rewrite_wikilinks
from expnote.web import create_app

# The research world (a vault, linked workspaces, a project) is shared with the
# research suite.
_RESEARCH = Path(__file__).parent / "research"
if str(_RESEARCH) not in sys.path:
    sys.path.insert(0, str(_RESEARCH))
from minivault import write  # noqa: E402
from test_xsearch_brief_read_links import world, x_rows, x_state  # noqa: E402, F401

runner = CliRunner()


# ---- the text helpers ---------------------------------------------------------------


def test_retarget_raw_keeps_section_label_and_escaped_pipe():
    assert retarget_raw("old", "new") == "new"
    assert retarget_raw("old#Part", "new") == "new#Part"
    assert retarget_raw("old|shown", "new") == "new|shown"
    assert retarget_raw("old#Part|shown", "new") == "new#Part|shown"
    assert retarget_raw("old\\|shown", "new") == "new\\|shown"
    assert retarget_raw("old#Part\\|shown", "new") == "new#Part\\|shown"
    assert retarget_raw(" old # Part | shown ", "new") == " new # Part | shown "
    assert retarget_raw("a b", "c d e") == "c d e"
    assert retarget_raw("a\\b", "new") is None  # a shape that is not understood


def test_rewrite_wikilinks_skips_code_and_keeps_every_other_byte():
    text = (
        "Intro [[old]] and ![[old#S|l]].\n\n"
        "| a | b |\n| - | - |\n| [[old\\|shown]] | `[[old]]` |\n\n"
        "```\n[[old]]\n```\n\n~~~\n![[old]]\n~~~\n[[other]] [[old]]"
    )
    seen = []

    def mapper(embed, raw, line):
        seen.append((embed, raw))
        return (
            retarget_raw(raw, "new")
            if raw.split("#")[0].split("|")[0].split("\\")[0] == "old"
            else None
        )

    new, count = rewrite_wikilinks(text, mapper)
    assert count == 4
    assert seen == [
        (False, "old"), (True, "old#S|l"), (False, "old\\|shown"),
        (False, "other"), (False, "old"),
    ]  # fmt: skip
    assert new == (
        "Intro [[new]] and ![[new#S|l]].\n\n"
        "| a | b |\n| - | - |\n| [[new\\|shown]] | `[[old]]` |\n\n"
        "```\n[[old]]\n```\n\n~~~\n![[old]]\n~~~\n[[other]] [[new]]"
    )


# ---- fixtures -----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _homes(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(tmp_path / ".cfg"))
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(tmp_path / ".data"))


def _state(tmp_path):
    state = tmp_path / ".expnote"
    assert (
        runner.invoke(cli_app, ["init", "--workspace-dir", str(state)]).exit_code == 0
    )
    return state


def _cli(state, *args):
    return runner.invoke(cli_app, [*args, "--workspace-dir", str(state)])


def _ok(state, *args):
    result = _cli(state, *args)
    assert result.exit_code == 0, result.output
    return result


def _doc(state, ident, title, body):
    _ok(
        state, "doc", "add", "--doc-id", ident, "--collection-id", "default",
        "--title", title, "--body", body,
    )  # fmt: skip


def _body(tmp_path, state, ident):
    conn = connect(tmp_path, state)
    try:
        return conn.execute("SELECT body FROM docs WHERE id = ?", (ident,)).fetchone()[
            0
        ]
    finally:
        conn.close()


def _links(tmp_path, state, ident):
    conn = connect(tmp_path, state)
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT target_raw, target_kind, target_id, resolution, link_kind "
                "FROM doc_links WHERE src_doc_id = ? ORDER BY line_no, position",
                (ident,),
            )
        ]
    finally:
        conn.close()


def _events(state, kind):
    lines = (state / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e["type"] == kind]


def _json(result):
    return json.loads(result.output.strip().splitlines()[-1])


@pytest.fixture
def ws(tmp_path):
    state = _state(tmp_path)
    _ok(state, "topic", "add", "T", "--collection-id", "default")
    _ok(state, "run", "add", "--run-id", "run-old", "--topic", "T", "--purpose", "p")
    _ok(state, "run", "add", "--run-id", "run-old-s0", "--topic", "T", "--purpose", "q")
    return tmp_path, state


RUN_BODY = (
    "Plain [[run-old]], section [[run-old#Part]], label [[run-old|the run]], "
    "both [[run-old#Part|the run]], longer [[run-old-s0]], none [[nothing]].\n\n"
    "![[run-old]]\n\n"
    "| col | col |\n| --- | --- |\n| [[run-old\\|in a table]] | `[[run-old]]` |\n\n"
    "```\n[[run-old]]\n```\n"
)
RUN_BODY_AFTER = (
    RUN_BODY.replace("[[run-old", "[[run-new")
    .replace("[[run-new-s0]]", "[[run-old-s0]]")
    .replace("`[[run-new]]`", "`[[run-old]]`")
    .replace("```\n[[run-new]]", "```\n[[run-old]]")
)


# ---- run rename ---------------------------------------------------------------------


def test_run_rename_rewrites_links_and_keeps_everything_else(ws):
    tmp_path, state = ws
    _doc(state, "src", "Source", RUN_BODY)
    _doc(state, "other", "Other", "Cites [[run-old-s0]] only.")
    result = _ok(state, "run", "rename", "run-old", "run-new", "--json")
    data = _json(result)
    assert data["link_updates"]["links"] == 6
    assert data["link_updates"]["documents"] == 1
    assert [d["doc_id"] for d in data["link_updates"]["details"]] == ["src"] * 6
    first = data["link_updates"]["details"][0]
    assert (first["line"], first["from"], first["to"]) == (
        1,
        "[[run-old]]",
        "[[run-new]]",
    )
    assert _body(tmp_path, state, "src") == RUN_BODY_AFTER
    assert _body(tmp_path, state, "other") == "Cites [[run-old-s0]] only."
    # the derived table follows: every rewritten link is a live run link
    rows = _links(tmp_path, state, "src")
    assert all(r[3] == "ok" for r in rows if r[0] in ("run-new",))
    assert {r[0] for r in rows} == {"run-new", "run-old-s0", "nothing"}
    assert [r[4] for r in rows].count("embed") == 1
    # the audit trail: the rename, and one doc.update per rewritten document
    assert len(_events(state, "run.rename")) == 1
    updates = _events(state, "doc.update")
    assert [u["payload"]["id"] for u in updates] == ["src"]
    assert updates[0]["payload"]["link_rewrite"] == {
        "cause": "run.rename",
        "from": "run-old",
        "to": "run-new",
        "links": 6,
    }


def test_run_rename_text_output_names_the_summary(ws):
    tmp_path, state = ws
    _doc(state, "src", "Source", "[[run-old]] and [[run-old]].")
    result = _ok(state, "run", "rename", "run-old", "run-new")
    assert "updated 2 links in 1 document" in result.output.lower()


def test_run_rename_dry_run_lists_the_rewrites_and_writes_nothing(ws):
    tmp_path, state = ws
    _doc(state, "src", "Source", "See [[run-old#Part|x]].")
    events = (state / "events.jsonl").read_text(encoding="utf-8")
    result = _ok(state, "run", "rename", "run-old", "run-new", "--dry-run", "--json")
    detail = _json(result)["link_updates"]
    assert detail["links"] == 1 and detail["documents"] == 1
    assert detail["details"][0]["to"] == "[[run-new#Part|x]]"
    assert _body(tmp_path, state, "src") == "See [[run-old#Part|x]]."
    assert (state / "events.jsonl").read_text(encoding="utf-8") == events


def test_run_rename_opt_out_leaves_the_bodies_and_counts_what_breaks(ws):
    tmp_path, state = ws
    _doc(state, "src", "Source", "See [[run-old]].")
    result = _ok(
        state, "run", "rename", "run-old", "run-new", "--no-update-links", "--json"
    )
    detail = _json(result)["link_updates"]
    assert detail["enabled"] is False and detail["links"] == 0
    assert detail["left"] == 1
    assert _body(tmp_path, state, "src") == "See [[run-old]]."
    assert _links(tmp_path, state, "src")[0][3] == "missing"
    assert _events(state, "doc.update") == []


def test_run_rename_leaves_a_link_that_never_named_the_run(ws):
    tmp_path, state = ws
    # `shared` is a document id as well as the text of a link to something else
    _doc(state, "shared", "Shared", "x")
    _doc(state, "src", "Source", "See [[shared]] and [[Shared]] and [[run-old]].")
    _ok(state, "run", "rename", "run-old", "shared")  # the new id is a doc's id
    # `[[shared]]` already meant the doc and now also names the run: ambiguous,
    # so the run link is not rewritten (it could not point at the run), and said so
    assert _body(tmp_path, state, "src") == (
        "See [[shared]] and [[Shared]] and [[run-old]]."
    )


def test_run_rename_reports_a_link_it_could_not_rewrite(ws):
    tmp_path, state = ws
    _doc(state, "shared", "Shared", "x")
    _doc(state, "src", "Source", "See [[run-old]].")
    result = _ok(state, "run", "rename", "run-old", "shared", "--json")
    detail = _json(result)["link_updates"]
    assert detail["links"] == 0
    assert detail["unresolved"] == [
        {"doc_id": "src", "line": 1, "link": "[[run-old]]",
         "reason": "the new name would be ambiguous"}
    ]  # fmt: skip


# ---- retitling a document -----------------------------------------------------------


def test_doc_retitle_rewrites_title_links_only(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(
        state, "src", "Source",
        "By title [[Old Title]], by id [[t]], section [[Old Title#Part]], "
        "label [[old title|shown]], embed ![[Old Title]], other [[Else]].",
    )  # fmt: skip
    result = _ok(state, "doc", "update", "t", "--title", "New Title", "--json")
    data = _json(result)
    assert data["title"] == "New Title"
    assert data["link_updates"]["links"] == 4
    assert data["link_updates"]["documents"] == 1
    assert _body(tmp_path, state, "src") == (
        "By title [[New Title]], by id [[t]], section [[New Title#Part]], "
        "label [[New Title|shown]], embed ![[New Title]], other [[Else]]."
    )
    rows = _links(tmp_path, state, "src")
    assert [(r[0], r[3]) for r in rows] == [
        ("New Title", "title"), ("t", "ok"), ("New Title", "title"),
        ("New Title", "title"), ("New Title", "title"), ("Else", "missing"),
    ]  # fmt: skip
    # a back link of the retitled document follows
    backs = json.loads(_ok(state, "doc", "links", "t", "--json").output)["backlinks"]
    assert {b["src_doc_id"] for b in backs} == {"src"} and len(backs) == 5


def test_doc_retitle_rewrites_self_links_when_the_body_stays(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "I am [[Old Title]].")
    _ok(state, "doc", "update", "t", "--title", "New Title")
    assert _body(tmp_path, state, "t") == "I am [[New Title]]."


def test_doc_retitle_with_a_new_body_keeps_the_authors_own_text(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "I am [[Old Title]].")
    _ok(
        state,
        "doc",
        "update",
        "t",
        "--title",
        "New Title",
        "--body",
        "Still [[Old Title]].",
    )
    assert _body(tmp_path, state, "t") == "Still [[Old Title]]."


def test_doc_retitle_to_an_unsafe_name_links_by_id(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "src", "Source", "[[Old Title]] and [[Old Title#P|x]]")
    result = _ok(
        state, "doc", "update", "t", "--title", "Plan A | draft [v2]", "--json"
    )
    assert _json(result)["link_updates"]["links"] == 2
    assert _body(tmp_path, state, "src") == "[[t]] and [[t#P|x]]"
    assert [r[3] for r in _links(tmp_path, state, "src")] == ["ok", "ok"]


def test_doc_retitle_to_a_shared_name_links_by_id(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "twin", "Taken", "Another.")
    _doc(state, "src", "Source", "[[Old Title]]")
    _ok(state, "doc", "update", "t", "--title", "Taken")
    assert _body(tmp_path, state, "src") == "[[t]]"
    assert _links(tmp_path, state, "src")[0][:4] == ("t", "doc", "t", "ok")


def test_doc_retitle_that_only_changes_case_rewrites_nothing(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "src", "Source", "[[Old Title]]")
    data = _json(_ok(state, "doc", "update", "t", "--title", "old title", "--json"))
    assert data["link_updates"]["links"] == 0
    assert _body(tmp_path, state, "src") == "[[Old Title]]"
    assert _links(tmp_path, state, "src")[0][3] == "title"


def test_doc_retitle_leaves_ambiguous_links_alone(ws):
    tmp_path, state = ws
    _doc(state, "a", "Shared Name", "A.")
    _doc(state, "b", "shared name", "B.")
    _doc(state, "src", "Source", "[[Shared Name]]")
    data = _json(_ok(state, "doc", "update", "a", "--title", "Unique A", "--json"))
    # before the change the link named two documents: it never pointed at `a`
    assert data["link_updates"]["links"] == 0
    assert _body(tmp_path, state, "src") == "[[Shared Name]]"


def test_doc_retitle_opt_out_and_body_only_edits(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "src", "Source", "[[Old Title]]")
    _ok(state, "doc", "update", "t", "--body", "New text only.")
    assert _body(tmp_path, state, "src") == "[[Old Title]]"
    data = _json(
        _ok(
            state,
            "doc",
            "update",
            "t",
            "--title",
            "New Title",
            "--no-update-links",
            "--json",
        )
    )
    assert (
        data["link_updates"]["enabled"] is False and data["link_updates"]["left"] == 1
    )
    assert _body(tmp_path, state, "src") == "[[Old Title]]"
    # a command that does not touch the title has no link summary
    plain = _json(_ok(state, "doc", "update", "t", "--body", "again", "--json"))
    assert "link_updates" not in plain


def test_doc_retitle_skips_soft_deleted_documents(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "gone", "Gone", "[[Old Title]]")
    _ok(state, "doc", "delete", "gone")
    data = _json(_ok(state, "doc", "update", "t", "--title", "New Title", "--json"))
    assert data["link_updates"]["links"] == 0
    assert _body(tmp_path, state, "gone") == "[[Old Title]]"


# ---- the web: PATCH and PUT ---------------------------------------------------------


@pytest.fixture
def web(ws):
    tmp_path, state = ws
    _doc(state, "t", "Old Title", "Target.")
    _doc(state, "src", "Source", "Cites [[Old Title#Part|shown]] and [[run-old]].")
    client = TestClient(
        create_app(tmp_path, state_dir=state, research=False),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    return client, {"X-Expnote-Token": token}, tmp_path, state


def test_patch_title_rewrites_links_and_answers_with_the_summary(web):
    client, headers, tmp_path, state = web
    stamp = client.get("/api/docs/t").json()["updated_at"]
    before = client.get("/api/docs/src").json()["updated_at"]
    done = client.patch(
        "/api/docs/t", headers=headers,
        json={"expected_updated_at": stamp, "title": "New Title"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    summary = done.json()["link_updates"]
    assert summary["links"] == 1 and summary["documents"] == 1
    assert summary["details"][0]["to"] == "[[New Title#Part|shown]]"
    assert _body(tmp_path, state, "src") == (
        "Cites [[New Title#Part|shown]] and [[run-old]]."
    )
    after = client.get("/api/docs/src").json()
    assert after["updated_at"] > before
    assert [b["src_doc_id"] for b in client.get("/api/docs/t").json()["backlinks"]] == [
        "src"
    ]
    updates = [e for e in _events(state, "doc.update") if e["payload"]["id"] == "src"]
    assert updates[-1]["payload"]["link_rewrite"]["cause"] == "doc.retitle"


def test_patch_title_can_opt_out(web):
    client, headers, tmp_path, state = web
    stamp = client.get("/api/docs/t").json()["updated_at"]
    done = client.patch(
        "/api/docs/t", headers=headers,
        json={"expected_updated_at": stamp, "title": "New Title", "updateLinks": False},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    assert done.json()["link_updates"]["enabled"] is False
    assert _body(tmp_path, state, "src") == (
        "Cites [[Old Title#Part|shown]] and [[run-old]]."
    )


def test_patch_without_a_title_has_no_summary(web):
    client, headers, _tmp, _state = web
    stamp = client.get("/api/docs/t").json()["updated_at"]
    done = client.patch(
        "/api/docs/t", headers=headers, json={"expected_updated_at": stamp, "body": "x"}
    )
    assert done.status_code == 200 and "link_updates" not in done.json()


def test_put_body_with_a_title_rewrites_links_too(web):
    client, headers, tmp_path, state = web
    done = client.put(
        "/api/research/workspaces/current/documents/runs_doc/t/body", headers=headers,
        json={"mode": "new-version", "body": "Target again.", "title": "Other Title",
              "expectedSha256": hashlib.sha256(b"Target.").hexdigest()},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    assert done.json()["data"]["linkUpdates"]["links"] == 1
    assert "[[Other Title#Part|shown]]" in _body(tmp_path, state, "src")
    off = client.put(
        "/api/research/workspaces/current/documents/runs_doc/t/body", headers=headers,
        json={"mode": "new-version",
            "body": "x", "title": "Third", "updateLinks": False,
              "expectedSha256": hashlib.sha256(b"Target again.").hexdigest()},
    )  # fmt: skip
    assert off.json()["data"]["linkUpdates"]["enabled"] is False
    assert "[[Other Title#Part|shown]]" in _body(tmp_path, state, "src")


def test_a_rewritten_document_the_sidecar_tracks_gets_a_version(web):
    client, headers, tmp_path, state = web
    base = "/api/research/workspaces/current/documents/runs_doc"
    source = _body(tmp_path, state, "src")
    # editing `src` once registers it in the annotation sidecar
    first = client.put(
        f"{base}/src/body", headers=headers,
        json={"mode": "new-version", "body": source + " More.",
              "expectedSha256": hashlib.sha256(source.encode()).hexdigest()},
    )  # fmt: skip
    assert first.status_code == 200, first.text
    stamp = client.get("/api/docs/t").json()["updated_at"]
    patched = client.patch(
        "/api/docs/t", headers=headers,
        json={"expected_updated_at": stamp, "title": "New Title"},
    )  # fmt: skip
    assert patched.status_code == 200, patched.text
    rewritten = _body(tmp_path, state, "src")
    assert "[[New Title#Part|shown]]" in rewritten
    with runs_docs.open_readonly(state) as store:
        doc = runs_docs.registered(store, "src")
        texts = [
            row[0]
            for row in store.conn.execute(
                "SELECT sha256 FROM doc_versions WHERE doc_id = ? ORDER BY version_seq",
                (doc["doc_id"],),
            )
        ]
    assert texts[-1] == hashlib.sha256(rewritten.encode()).hexdigest()
    assert len(texts) >= 2


# ---- what is outside the workspace is reported, not rewritten -----------------------


def _mentions(vault):
    note = vault.proj / "notes/Mentions.md"
    write(
        note,
        "# Mentions\n\nRun [[run00001]], doc [[doc00001]], title [[Analysis one]].\n",
    )
    x_state()  # the cross-search index knows the note now
    return note


def test_a_run_rename_lists_the_project_notes_that_name_the_run(world):  # noqa: F811
    note = _mentions(world)
    text = note.read_text(encoding="utf-8")
    done = runner.invoke(
        cli_app,
        ["run", "rename", "run00001", "run77777", "--workspace", "w1", "--json"],
    )
    assert done.exit_code == 0, done.output
    updates = json.loads(done.output.strip().splitlines()[-1])["link_updates"]
    assert [o["source"] for o in updates["outside"]] == [
        "10 Projects/Demo/notes/Mentions.md"
    ]
    assert updates["outside"][0]["link"] == "[[run00001]]"
    assert any(
        "Mentions.md" in w
        for w in json.loads(done.output.strip().splitlines()[-1])["warnings"]
    )
    assert (
        note.read_text(encoding="utf-8") == text
    )  # a vault file is never written here


def test_a_retitle_lists_only_the_project_links_written_by_title(world):  # noqa: F811
    add = runner.invoke(
        cli_app,
        ["doc", "add", "--doc-id", "citing", "--collection-id", "default",
         "--title", "Citing", "--body", "See [[Analysis one]].", "--workspace", "w1"],
    )  # fmt: skip
    assert add.exit_code == 0, add.output
    note = _mentions(world)
    text = note.read_text(encoding="utf-8")
    done = runner.invoke(
        cli_app,
        [
            "doc",
            "update",
            "doc00001",
            "--title",
            "Analysis uno",
            "--workspace",
            "w1",
            "--json",
        ],
    )
    assert done.exit_code == 0, done.output
    data = json.loads(done.output.strip().splitlines()[-1])
    # the workspace's own link by title followed; the note's by title is reported,
    # its link by id needs nothing
    assert data["link_updates"]["links"] == 1
    assert [o["link"] for o in data["link_updates"]["outside"]] == ["[[Analysis one]]"]
    assert note.read_text(encoding="utf-8") == text


def test_the_cross_search_index_follows_a_rewrite(world):  # noqa: F811
    x_state()
    done = runner.invoke(
        cli_app,
        ["run", "rename", "abcd1234", "ab777777", "--workspace", "w1", "--json"],
    )
    assert done.exit_code == 0, done.output
    assert (
        json.loads(done.output.strip().splitlines()[-1])["link_updates"]["links"] == 1
    )
    x_state()  # the changed workspace file makes the derived index stale: it is rebuilt
    rows = x_rows(
        "SELECT raw, dst_ns, dst_ref, resolution FROM xlinks "
        "WHERE src_ns = 'wsdoc' AND src_ref = 'w1:doc00001'"
    )
    assert [(r["raw"], r["dst_ns"], r["dst_ref"], r["resolution"]) for r in rows] == [
        ("ab777777", "run", "w1:ab777777", "ok")
    ]

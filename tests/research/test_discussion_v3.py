"""Discussion workflow v3: verification regressions and the new records.

All document text here is invented placeholder content.
"""

import json
import re
import sqlite3

import pytest
import yaml
from fastapi.testclient import TestClient
from test_discussions import command, respond_fixture
from writekit import registered_vault

from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)
from expnote.research.discuss_marks import parse_marks
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir

P = "/api/research/projects/mockid/discussions"
AUTHOR = "> - Model: m\n> - Dispatcher: main\n> - Date: 2026-12-03\n> - Status: done\n"


def topic_root(topic):
    context = open_project("mockid")
    return document_dir(context.resolved, context.profile, "discuss") / topic


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_source(tmp_path):
    """An invented topic folder shaped like the user's: summaries and reports."""
    src = tmp_path / "src" / "20261201_toy"
    write(
        src / "10_opening.md", "# Opening\n\n" + AUTHOR + "\n## 1 Question\n\nWhy a?\n"
    )
    write(
        src / "14_summary.md",
        "# Summary one\n\n" + AUTHOR + "\n## 1 Recap\n\nSee 11 §1 and 17-1 §2.\n\n"
        "- First bullet about $x_i$。by user：what does x mean here?\n",
    )
    write(
        src / "reports/11_alpha.md", "# Alpha\n\n" + AUTHOR + "\n## 1 Part\n\nText.\n"
    )
    write(src / "reports/17_beta.md", "# Beta\n\n" + AUTHOR + "\n## 1 Part\n\nBeta.\n")
    write(
        src / "reports/17-1_followup.md",
        "# Follow-up\n\n" + AUTHOR + "\n## 2 Detail\n\nA follow-up detail.\n",
    )
    write(src / "reports/17-2_more.md", "# More\n\n" + AUTHOR + "\n## 1 X\n\nMore.\n")
    write(src / "18_summary.md", "# Summary two\n\n" + AUTHOR + "\n## 1 Next\n\nOk.\n")
    return src


def imported(tmp_path, topic="toy"):
    registered_vault(tmp_path)
    src = make_source(tmp_path)
    command("import", str(src), "--topic", topic, "--apply")
    return src


def doc_at(suffix):
    with AnnotationStore.open_for_preview("mockid") as store:
        return next(
            d["doc_id"]
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith(suffix)
        )


def import_comments(doc_id, path, code=0):
    """The user's `by user:` comments typed into a copy of a document."""
    return command(
        "doc", "import-comments", doc_id, "--from", str(path), "--agent", "m",
        "--apply", code=code,
    )  # fmt: skip


def assumed_item(suffix, body):
    """An unmarked direct-edit item (`assumed`), as an older store may hold;
    no expnote command makes one."""
    from expnote.research.workflow import digest

    with AnnotationStore.open("mockid") as store, store.transaction():
        doc = next(
            d
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith(suffix)
        )
        store.ingest(
            doc["doc_id"],
            base_sha=doc["current_sha256"],
            edited_sha=digest(body.encode()),
            hunk_no=0,
            body=body,
            anchor={},
            base_seq=doc["current_version_seq"],
            edited_seq=doc["current_version_seq"],
        )


def web(tmp_path=None):
    from expnote.research.web_routes import create_research_app

    app = create_research_app()
    return (
        TestClient(app, base_url="http://127.0.0.1:8812"),
        {"X-Expnote-Token": app.state.research.write_token},
    )


# ---------------------------------------------------------------- A(i) marks

MARK_CASES = [
    (
        "full-width colon",
        "Para.\n\nby user\uff1a\u4e2d\u6587\n",
        [("paragraph", "\u4e2d\u6587", (1, 1))],
    ),
    (
        "end of line",
        "- bullet text\u3002by user\uff1aa question\n",
        [("eol", "a question", (1, 1))],
    ),
    (
        "end of a table row: the row's | is not part of the comment",
        "| a | b |\n|---|---|\n| 1 | 2 by user: question |\n",
        [("eol", "question", (3, 3))],
    ),
    (
        "case and spaces",
        "Text.\n\nBy User : shout\n",
        [("paragraph", "shout", (1, 1))],
    ),
    (
        "bare marker, blank line, paragraphs and a list up to the next heading",
        "## Background\n\nPara A.\n\nby user:  \n\nFirst paragraph.\n\n"
        "Second paragraph.\n\n- bullet\n\n### Next\n\nAgent text.\n",
        [("paragraph", "First paragraph.\n\nSecond paragraph.\n\n- bullet", (3, 3))],
    ),
    (
        "marker with text, blank line, plain paragraph",
        "Text.\n\nby user: question:\n\nplain paragraph.\n",
        [("paragraph", "question:\n\nplain paragraph.", (1, 1))],
    ),
    (
        "list directly under",
        "Text.\n\nby user:\n1. first\n2. second\n",
        [("paragraph", "1. first\n2. second", (1, 1))],
    ),
    (
        "ends at a horizontal rule",
        "Text.\n\nby user: a\n\nb\n\n---\n\nAgent text.\n",
        [("paragraph", "a\n\nb", (1, 1))],
    ),
    (
        "ends at an agent-reply signature",
        "Text.\n\nby user: a\n\nby agent: the reply\n",
        [("paragraph", "a", (1, 1))],
    ),
    (
        "fence inside the comment, heading inside the fence does not end it",
        "Text.\n\nby user: see\n\n```\n# not a heading\n```\n\nmore\n## H\n",
        [("paragraph", "see\n\n```\n# not a heading\n```\n\nmore", (1, 1))],
    ),
    (
        "inside a blockquote ends with the blockquote",
        "> quoted\n>\n> by user: inside\n> more\n\nAfter.\n",
        [("paragraph", "inside\nmore", (1, 1))],
    ),
    ("prose mention, no colon", "Written by user request.\n", []),
    ("inside a code fence", "```\nby user: not a mark\n```\n", []),
    (
        "two marker lines in one block",
        "Text.\n\nby user: one\nby user: two\n",
        [("paragraph", "one", (1, 1)), ("paragraph", "two", (1, 1))],
    ),
]


@pytest.mark.parametrize(("name", "text", "expected"), MARK_CASES)
def test_inline_marks_table(name, text, expected):
    marks = parse_marks(text.splitlines())
    got = [(m["kind"], m["body"], (m["anchorStart"], m["anchorEnd"])) for m in marks]
    if name == "two marker lines in one block":
        assert [g[:2] for g in got] == [e[:2] for e in expected]
        return
    assert got == expected, name


def test_empty_marker_is_kept_with_a_warning(tmp_path):
    registered_vault(tmp_path)
    src = tmp_path / "src" / "t"
    write(
        src / "10_a.md",
        "# A\n\n" + AUTHOR + "\n## 1 X\n\nText.\n\nby user:\n\n## 2 Y\n",
    )
    plan = command("import", str(src), "--topic", "t", code=4)
    assert plan["data"]["byUserPassages"] == 1
    assert [w["code"] for w in plan["warnings"]] == ["EMPTY_USER_COMMENT"]
    assert "10_a.md:12" in plan["warnings"][0]["message"]
    done = command("import", str(src), "--topic", "t", "--apply")
    assert [w["code"] for w in done["warnings"]] == ["EMPTY_USER_COMMENT"]
    item = command("read", "--all")["data"]["items"][0]
    assert item["body"] == "by user:" and item["anchor"]["emptyComment"] is True


FIXTURE_DIRS = ("fixtures/discussion_topic",)


def test_every_marker_line_becomes_one_item(tmp_path):
    """Guard: imported items == marker lines outside fences, for every fixture."""
    from pathlib import Path

    from expnote.research.discuss_marks import marker_lines

    registered_vault(tmp_path)
    sources = [Path(__file__).parent / d for d in FIXTURE_DIRS]
    sources.append(make_source(tmp_path))
    for index, src in enumerate(sources):
        expected = sum(
            len(marker_lines(p.read_text(encoding="utf-8").splitlines()))
            for p in src.rglob("*.md")
        )
        command("import", str(src), "--topic", f"guard{index}", "--apply")
        with AnnotationStore.open("mockid") as store:
            got = [
                a for a in store.rows("annotations") if a["topic_id"] == f"guard{index}"
            ]
        assert len(got) == expected, src
        for case_no, (_name, text, _exp) in enumerate(MARK_CASES):
            lines = text.splitlines()
            assert len(parse_marks(lines)) == len(marker_lines(lines)), case_no


def test_bare_marker_comment_import_and_edit(tmp_path):
    """D1: one marked item, whole body, anchored at the marker line."""
    registered_vault(tmp_path)
    comment = (
        "by user\uff1a  \n\nFirst paragraph of the comment.\n\nSecond paragraph.\n\n"
        "- bullet\n\n```\ncode\n```\n"
    )
    base = "# A\n\n" + AUTHOR + "\n## Background\n\nPara A.\n\n"
    src = tmp_path / "src" / "t"
    write(src / "10_a.md", base + comment + "\n### Next\n\nAgent text.\n")
    command("import", str(src), "--topic", "t", "--apply")
    items = command("read", "--all")["data"]["items"]
    body = (
        "First paragraph of the comment.\n\nSecond paragraph.\n\n- bullet\n\n"
        "```\ncode\n```"
    )
    assert [(a["attribution"], a["body"]) for a in items] == [("marked", body)]
    assert items[0]["anchor"]["lineStart"] == 12
    assert items[0]["anchor"]["about"]["excerpt"] == "Para A."
    # The same comment typed into a copy of a published document.
    command("ack", "--upto", "999", "--apply")
    root = topic_root("t")
    write(root / "reports/11_b.md", base + "### Next\n\nAgent text.\n")
    command("publish", str(root / "reports/11_b.md"), "--apply")
    path = write(tmp_path / "b.md", base + comment + "\n### Next\n\nAgent text.\n")
    import_comments(doc_at("11_b.md"), path)
    new = [
        a
        for a in command("read")["data"]["items"]
        if a["doc"]["path"].endswith("11_b.md")
    ]
    assert [(a["attribution"], a["body"]) for a in new] == [("marked", body)]
    # Anchored to the current version, at the block the comment follows.
    assert new[0]["anchor"]["lineStart"] == 10
    assert new[0]["anchor"]["about"]["excerpt"] == "Para A."
    # Variant: text after the marker, then a plain paragraph: still one item;
    # the comment imported before is not imported again.
    command("ack", "--upto", "999", "--apply")
    path.write_text(
        path.read_text().replace(
            "Agent text.\n", "Agent text.\n\nby user: why:\n\nplain paragraph.\n"
        )
    )
    import_comments(doc_at("11_b.md"), path)
    new = command("read")["data"]["items"]
    assert [(a["attribution"], a["body"]) for a in new] == [
        ("marked", "why:\n\nplain paragraph.")
    ]


def test_table_row_marker_edit_has_no_spurious_edit(tmp_path):
    """D2: trailing | stripped; no assumed edit for the rest of the row."""
    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    root = topic_root("20261207_t")
    text = "# A\n\n" + AUTHOR + "\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    write(root / "reports/10_a.md", text)
    command("publish", str(root / "reports/10_a.md"), "--apply")
    copy = write(
        tmp_path / "a.md", text.replace("| 1 | 2 |", "| 1 | 2 by user: question |")
    )
    import_comments(doc_at("10_a.md"), copy)
    items = command("read")["data"]["items"]
    assert [(a["kind"], a["attribution"], a["body"]) for a in items] == [
        ("comment", "marked", "question")
    ]


# ---------------------------------------------------------------- §4.1 names


def test_subsequence_import_publish_order(tmp_path):
    imported(tmp_path)
    with AnnotationStore.open("mockid") as store:
        docs = sorted(
            store.rows("discussion_docs"), key=lambda d: (d["seq"], d["sub_seq"])
        )
    from expnote.research.discussions import seq_label

    assert [seq_label(d) for d in docs] == [
        "10",
        "11",
        "14",
        "17",
        "17-1",
        "17-2",
        "18",
    ]
    root = topic_root("toy")
    assert (root / "reports/17-1_followup.md").is_file()
    write(root / "reports/17-3_late.md", "# Late\n\n" + AUTHOR + "\n## 1 A\n\nLate.\n")
    result = command("publish", str(root / "reports/17-3_late.md"), "--apply")
    doc = result["data"]["documents"][0]
    assert (doc["seq"], doc["sub_seq"]) == (17, 3)
    assert doc["file_key"].endswith("reports/17-3_late.md")
    taken = write(root / "reports/17-1_dup.md", "# Dup\n\n" + AUTHOR)
    error = command("publish", str(taken), "--apply", code=5)["error"]
    assert "17-1" in error["message"] and error["remediation"]
    ann = command("relay", "--quote", "where is the detail?", "--apply")["data"][
        "annotation"
    ]
    respond_fixture(
        tmp_path,
        {"replies": [{"to": ann["id"], "body": "See 17-1.", "refs": ["17-1 §2"]}]},
    )
    hits = command("find", "follow-up detail")["data"]["items"]
    assert hits and hits[0]["label"] == "17-1"


# ---------------------------------------------------------------- §4.3 anchors


def test_read_delivers_stored_anchor(tmp_path):
    imported(tmp_path)
    items = command("read", "--all")["data"]["items"]
    eol = next(a for a in items if a["body"] == "what does x mean here?")
    assert eol["anchor"]["match"] == "exact"
    assert eol["anchor"]["lineStart"] == 12
    assert eol["anchor"]["insertAt"]["line"] == 12
    assert eol["anchor"]["path"].endswith("14_summary.md")
    assert eol["attribution"] == "marked"
    respond_fixture(
        tmp_path,
        {"questions": [{"at": "18 §1", "exact": "Ok.", "body": "Is this final?"}]},
    )
    items = command("read", "--all")["data"]["items"]
    question = next(a for a in items if a["kind"] == "agent_question")
    assert question["anchor"]["lineStart"] == 10
    assert question["anchor"]["match"] == "exact"


# ---------------------------------------------------------------- §4.4 find


def test_find_rulings_rounds_decisions(tmp_path):
    imported(tmp_path)
    command("round", "open", "--note", "wave schedule question", "--apply")
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "use the step-size rule"}],
            "rulings": [
                {
                    "title": "Step-size rule",
                    "decided": "Use eta from report 11.",
                    "reason": "Agreed.",
                    "basis": "relayed[0]",
                }
            ],
            "decisions": [
                {
                    "question": "Which wave interval?",
                    "options": [
                        {"label": "Short", "description": "100 steps"},
                        {
                            "label": "Long",
                            "description": "1000 steps",
                            "recommended": True,
                        },
                    ],
                }
            ],
        },
    )
    hits = command("find", "Step-size")["data"]["items"]
    assert hits[0]["type"] == "ruling" and not hits[0]["superseded"]
    first = hits[0]["decisionId"]
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "replace it"}],
            "rulings": [
                {
                    "title": "Step-size rule v2",
                    "decided": "Use eta from report 17.",
                    "reason": "Replaced.",
                    "basis": "relayed[0]",
                    "supersedes": [first],
                }
            ],
        },
    )
    hits = [
        h
        for h in command("find", "Step-size")["data"]["items"]
        if h["type"] == "ruling"
    ]
    assert {h["decisionId"]: h["superseded"] for h in hits} == {
        first: True,
        hits[0]["decisionId"]: False,
    }
    assert hits[0]["superseded"] is False
    assert [h["type"] for h in command("find", "wave schedule")["data"]["items"]] == [
        "round"
    ]
    assert command("find", "wave interval")["data"]["items"][0]["type"] == "decision"


# ---------------------------------------------------------------- §4.5, §4.7


def test_single_topic_inference_and_round_list(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_solo", "--title", "Solo", "--apply")
    command("round", "open", "--note", "first question", "--apply")
    command(
        "round", "close", "--quote", "ok, this round is done", "--agent", "m",
        "--apply",
    )  # fmt: skip
    # No open round and one topic: the topic is inferred.
    command("find", "anything")
    ann = command("relay", "--quote", "next point", "--apply")["data"]["annotation"]
    respond_fixture(tmp_path, {"replies": [{"to": ann["id"], "body": "Noted."}]})
    rounds = command("round", "list")["data"]["items"]
    assert rounds[0]["openNote"] == "first question"
    assert rounds[0]["closedBy"] == "relayed"
    # Closed on relayed words with no adds note: in effect, not queued.
    assert rounds[0]["closeReview"] == "relayed"
    assert rounds[0]["closeBasisQuote"] == "ok, this round is done"
    assert rounds[1]["mode"] == "terminal" and rounds[1]["status"] == "open"
    shown = command("topic", "show")["data"]
    assert [r["round"] for r in shown["rounds"]] == [1, 2]


# ---------------------------------------------------------------- §4.6 errors


def test_errors_name_items_and_remediation(tmp_path):
    imported(tmp_path)
    root = topic_root("toy")
    summary = root / "14_summary.md"
    new = write(tmp_path / "new14.md", summary.read_text() + "\nMore.\n")
    error = command("publish", str(summary), "--from", str(new), "--apply", code=5)[
        "error"
    ]
    assert error["code"] == "FEEDBACK_UNREAD"
    assert re.search(r"ANN-\d{4}", error["message"]) and error["remediation"]
    command("round", "open", "--mode", "documents", "--apply")
    write(root / "20_summary.md", "# S\n\n" + AUTHOR)
    command("publish", str(root / "20_summary.md"), "--apply")
    write(root / "21_summary.md", "# S2\n\n" + AUTHOR)
    error = command("publish", str(root / "21_summary.md"), "--apply", code=5)["error"]
    assert "20_summary.md" in error["message"]
    assert "--from" in error["remediation"]
    dry = respond_fixture(tmp_path, {"relayed": [{"quote": "x"}]}, code=4, apply=False)
    assert dry["data"]["written"]["relayed"]
    error = respond_fixture(tmp_path, {"round": {"close": True}}, code=5)["error"]
    assert error["code"] == "USER_WORDS_REQUIRED" and error["remediation"]


# ---------------------------------------------------------------- §4.8 map


def test_mainline_natural_sort_and_classes(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    respond_fixture(
        tmp_path,
        {
            "map": [
                {"add": {"kind": "claim", "statement": f"Claim {i}"}} for i in range(11)
            ]
            + [{"link": ["N2", "supersedes", "N10"]}]
        },
    )
    # The topic's map is a section of the root's ROADMAP.md (no MAINLINE.md).
    assert not (topic_root("20261207_topic") / "_expnote").exists()
    text = (topic_root("20261207_topic").parent / "_expnote/ROADMAP.md").read_text()
    text = text.split("## Topic maps")[1].split("### 20261207_topic")[1]
    table = re.findall(r"^\| (N\d+) \|", text, re.M)
    assert table.index("N2") < table.index("N10")
    mermaid = text.split("```mermaid\n")[1].split("```")[0]
    assert 'N10["Claim 9"]:::rejected' in mermaid
    assert mermaid.index("    N2[") < mermaid.index("    N10[")
    assert "classDef rejected" in mermaid


# ---------------------------------------------------------------- §4.8 banner


def test_banner_count_matches_carried(tmp_path):
    imported(tmp_path)
    client, headers = web()
    root = topic_root("toy")
    with AnnotationStore.open("mockid") as store:
        doc = next(
            d
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith("18_summary.md")
        )
    path = root / "18_summary.md"
    original = path.read_text()
    copy = write(tmp_path / "c18.md", original + "\nby user: is this the last step?\n")
    import_comments(doc["doc_id"], copy)
    command("ack", "--upto", "999", "--apply")
    new = write(tmp_path / "n18.md", original + "\nv2\n")
    command("publish", str(root / "18_summary.md"), "--from", str(new), "--apply")
    payload = client.get(f"{P}/docs/{doc['doc_id']}").json()["data"]
    own = [a for a in payload["carriedOpen"] if a["fromThisDocument"]]
    assert [a["body"] for a in own] == ["is this the last step?"]
    assert payload["previousVersionBanner"]["openCount"] == len(own)
    assert all("versionSeq" in a for a in payload["carriedOpen"])


# ---------------------------------------------------------------- §4.9 export


def test_export_roundtrip_has_no_extra_files(tmp_path):
    src = imported(tmp_path)
    dest = tmp_path / "out"
    command("export", "--topic", "toy", "--dest", str(dest), "--apply")
    exported = {
        p.relative_to(dest).as_posix()
        for p in dest.rglob("*")
        if p.is_file() and "_expnote" not in p.relative_to(dest).parts
    }
    original = {p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file()}
    assert exported == original
    assert (dest / "_expnote/export-manifest.json").is_file()
    # A second export with no change writes nothing and does not diverge.
    command("export", "--topic", "toy", "--dest", str(dest), "--apply")


# ---------------------------------------------------------------- A(ii), A(iii)


def test_import_comments_takes_marked_only(tmp_path):
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    path = topic_root("toy") / "18_summary.md"
    text = path.read_text()
    text = text.replace("Ok.\n", "Ok. by user: why ok?\n")
    text = text.replace(
        "# Summary two\n", "# Summary two\nAn unmarked sentence the user typed.\n"
    )
    text += "\nby user: points:\n\n- p1\n- p2\n"
    copy = write(tmp_path / "18.md", text)
    # A file changed on disk is not read.
    path.write_text(text)
    assert command("read")["data"]["items"] == []
    out = import_comments(doc_at("18_summary.md"), copy)
    assert out["data"]["ignoredChanges"] == 1
    assert "UNMARKED_CHANGES_IGNORED" in [w["code"] for w in out["warnings"]]
    data = command("read")["data"]
    items = {a["body"]: a for a in data["items"]}
    assert set(items) == {"why ok?", "points:\n\n- p1\n- p2"}
    assert {a["attribution"] for a in items.values()} == {"marked"}
    assert items["why ok?"]["anchor"]["about"]["excerpt"] == "Ok."
    feedback = (topic_root("toy").parent / "_expnote/FEEDBACK.md").read_text()
    assert "attribution: marked" in feedback
    assert "attribution: assumed" not in feedback


def test_publish_append_correction_note(tmp_path):
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    path = topic_root("toy") / "reports/11_alpha.md"
    before = path.read_text()
    note = write(tmp_path / "note.md", "> Correction (2026-12-03): the text means y.\n")
    command("publish", str(path), "--append", str(note), "--apply")
    assert path.read_text() == before  # the new version is stored, not written
    assert "ingested" not in command("read")["meta"]
    with AnnotationStore.open("mockid") as store:
        doc = next(
            d
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith("11_alpha.md")
        )
        assert doc["current_version_seq"] == 2
        from expnote.research.discussions import doc_text

        after = doc_text(store, doc["current_sha256"], "mockid")
    assert after.startswith(before.rstrip("\n")) and after.endswith("means y.\n")


# ---------------------------------------------------------------- decision 1


def _relayed_ruling(tmp_path, **extra):
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "never overwrite an archived response"}],
            "rulings": [
                {
                    "title": "No overwrite",
                    "decided": "The archive never overwrites a stored response.",
                    "reason": "User constraint.",
                    "basis": "relayed[0]",
                    "category": "constraint",
                    **extra,
                }
            ],
        },
    )
    return command("rulings")["data"]["items"][-1]


def test_relayed_ruling_review_states(tmp_path):
    from expnote.research.decision_store import DecisionStore

    imported(tmp_path)
    ruling = _relayed_ruling(tmp_path, adds="names the archive store")
    assert ruling["review"] == "relayed-unreviewed"
    assert ruling["basisQuote"] == "never overwrite an archived response"
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "relayed-unreviewed" in consensus and "never overwrite" in consensus
    client, headers = web()
    detail = client.get(f"{P}/topics/toy").json()["data"]
    target = next(
        u["target"] for u in detail["unconfirmed"] if u["queueKind"] == "ruling"
    )
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": target, "state": "confirmed"},
    )
    assert response.status_code == 200, response.text
    with DecisionStore.open("mockid") as decisions:
        row = decisions.get(ruling["number"])
        assert row["confirmed_by"] == "user"
        assert row["authorization"].endswith("never overwrite an archived response")
    assert command("rulings")["data"]["items"][-1]["review"] == "relayed-reviewed"


def test_reject_withdraws_ruling(tmp_path):
    imported(tmp_path)
    respond_fixture(
        tmp_path, {"map": [{"add": {"ref": "a", "kind": "claim", "statement": "Edit"}}]}
    )
    ruling = _relayed_ruling(tmp_path, map=[{"node": "N1", "effect": "rejected"}])
    assert command("map")["data"]["nodes"][0]["status"] == "rejected"
    client, headers = web()
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": ruling["target"], "state": "rejected"},
    )
    assert response.status_code == 200, response.text
    assert command("map")["data"]["nodes"][0]["status"] == "open"
    assert command("rulings")["data"]["items"] == []
    history = command("rulings", "--all")["data"]["items"]
    old = next(r for r in history if r["number"] == ruling["number"])
    assert old["withdrawn"] and not old["inForce"]
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert f"withdrawn by the user ({old['withdrawnBy']})" in consensus


# ---------------------------------------------------------------- B2


def test_consensus_record(tmp_path):
    imported(tmp_path)
    command("topic", "new", "20261207_other", "--title", "Other", "--apply")
    command(
        "ruling",
        "add",
        "--topic",
        "toy",
        "--title",
        "Archive constraint",
        "--decided",
        "Never overwrite an archived response.",
        "--quote",
        "不能覆盖已归档的回复",
        "--category",
        "constraint",
        "--level",
        "project",
        "--apply",
    )
    other = command("rulings", "--topic", "20261207_other")["data"]["items"]
    assert [r["title"] for r in other] == ["Archive constraint"]
    assert other[0]["level"] == "project" and other[0]["category"] == "constraint"
    project = command("rulings", "--project-wide")["data"]["items"]
    assert len(project) == 1
    text = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "## Constraints" in text and "不能覆盖已归档的回复" in text
    assert "project-wide" in text
    assert "## History (superseded, corrected and withdrawn)" in text
    # One set of generated files, in the root: none inside a topic folder.
    assert text.count("#### ") and text.count("Archive constraint") == 1
    assert not (topic_root("20261207_other") / "_expnote").exists()
    assert not (topic_root("toy") / "_expnote").exists()


# ---------------------------------------------------------------- B3


def test_round_close_requires_user_words(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    error = command("round", "close", "--apply", code=7)["error"]
    assert error["code"] == "USER_WORDS_REQUIRED"
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Keep the clipping?",
                    "options": [
                        {"label": "Keep", "description": "as is"},
                        {"label": "Drop", "description": "remove"},
                    ],
                }
            ]
        },
    )
    result = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "this round is settled"}],
            "round": {"close": True, "basis": "relayed[0]", "note": "settled A"},
        },
    )
    assert [d["id"] for d in result["data"]["carriedDecisions"]] == ["DQ-0001"]
    assert any(w["code"] == "DECISIONS_CARRIED" for w in result["warnings"])
    listed = command("decision", "list")["data"]["items"]
    assert listed[0]["carried"] is True and listed[0]["round"] == 1
    client, headers = web()
    # The user closes a round in the Web UI without any quote.
    command("round", "open", "--apply")
    response = client.post(
        f"{P}/topics/20261207_t/rounds/close",
        headers=headers,
        json={"round": 2, "note": "done"},
    )
    assert response.status_code == 200, response.text
    rounds = command("round", "list")["data"]["items"]
    assert rounds[1]["closedBy"] == "user-ui" and rounds[1]["closeReview"] == "user"


def test_summary_scaffold_and_check(tmp_path):
    imported(tmp_path)
    root = topic_root("toy")
    command("round", "open", "--mode", "documents", "--apply")
    write(root / "reports/19_gamma.md", "# Gamma\n\n" + AUTHOR + "\n## 1 A\n\nG.\n")
    command("publish", str(root / "reports/19_gamma.md"), "--apply")
    target = root / "20_summary.md"
    data = command(
        "summary",
        "scaffold",
        "--title",
        "Round summary",
        "--model",
        "m",
        "--dispatcher",
        "main",
        "--write",
        str(target),
    )["data"]
    text = target.read_text()
    headings = re.findall(r"^## (.+)$", text, re.M)
    assert headings == [
        "Background",
        "Goal",
        "Materials",
        "Methodology",
        "Results",
        "Discussion",
        "Conclusions",
        "Open decisions",
    ]
    materials = text.split("## Materials")[1].split("##")[0]
    assert "[19 Gamma](reports/19_gamma.md)" in materials
    assert data["suggestedPath"] == "20_summary.md"
    check = command("summary", "check", str(target))["data"]
    assert check["ok"] is True
    bad = write(
        tmp_path / "bad.md",
        "# S\n\n## 2.5 Reply to ANN-0001\n\n## Goal\n\n## Background\n",
    )
    result = command("summary", "check", str(bad), code=1)
    assert "Materials" in result["data"]["missing"]
    assert result["data"]["outOfOrder"] == ["Goal"]
    assert {w["code"] for w in result["warnings"]} == {
        "SUMMARY_SECTIONS_MISSING",
        "SUMMARY_SECTIONS_ORDER",
    }
    # Chinese headings through the editable template reference file.
    written = command("summary", "template", "--apply")["data"]
    from pathlib import Path

    Path(written["path"]).write_text(
        "# {{title}}\n\n## 背景\n\n## 目标\n\n## 材料\n\n{{reports}}\n",
        encoding="utf-8",
    )
    assert command("summary", "template")["data"]["requiredSections"] == [
        "背景",
        "目标",
        "材料",
    ]
    zh = write(root / "21_note.md", "")
    zh.unlink()
    published = command("publish", str(target), "--apply")
    assert any(w["code"] == "SUMMARY_SECTIONS_MISSING" for w in published["warnings"])
    good = write(
        tmp_path / "zh.md",
        "# S\n\n## 一、背景\n\n## 2. 目标\n\n## 材料\n",
    )
    assert command("summary", "check", str(good))["data"]["ok"] is True


# ---------------------------------------------------------------- B4


def test_decisions_cli_flow(tmp_path):
    imported(tmp_path)
    one = write(
        tmp_path / "one.yaml",
        yaml.safe_dump(
            {"question": "Q?", "options": [{"label": "A", "description": "a"}]}
        ),
    )
    assert (
        command("decision", "add", str(one), "--apply", code=2)["error"]["code"]
        == "USAGE_BAD_OPTION"
    )
    two_rec = write(
        tmp_path / "rec.yaml",
        yaml.safe_dump(
            {
                "question": "Q?",
                "options": [
                    {"label": "A", "description": "a", "recommended": True},
                    {"label": "B", "description": "b", "recommended": True},
                ],
            }
        ),
    )
    command("decision", "add", str(two_rec), "--apply", code=2)
    good = write(
        tmp_path / "good.yaml",
        yaml.safe_dump(
            {
                "question": "Which normalisation?",
                "link": "17-1 §2",
                "options": [
                    {"label": "Per wave", "description": "simple"},
                    {
                        "label": "Per respondent",
                        "description": "stable",
                        "recommended": True,
                    },
                    {"label": "None", "description": "baseline"},
                ],
            }
        ),
    )
    added = command("decision", "add", str(good), "--apply")["data"]["decisions"][0]
    assert added["id"] == "DQ-0001" and added["freeText"] is True
    # A question asked and answered in the terminal, recorded in one step.
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Store dates as ISO strings?",
                    "options": [
                        {"label": "Yes", "description": "sortable"},
                        {"label": "No", "description": "fast"},
                    ],
                    "answer": {"option": "No", "quote": "no, a plain year is fine"},
                }
            ]
        },
    )
    listed = command("decision", "list", "--status", "all")["data"]
    terminal = next(d for d in listed["items"] if d["id"] == "DQ-0002")
    assert terminal["askedVia"] == "terminal"
    # A relayed answer without an adds note is in effect, not flagged.
    assert terminal["answer"]["review"] == "relayed"
    assert terminal["answer"]["needsReview"] is False
    assert list(listed["byRound"]) == ["toy#4"]
    markdown = command("decision", "list", "--format", "markdown", "--status", "all")[
        "data"
    ]["markdown"]
    assert "**Per respondent** (Recommended): stable" in markdown
    assert "**Per wave**: simple" in markdown
    ruling = command(
        "decision",
        "rule",
        "DQ-0002",
        "--title",
        "Precision",
        "--category",
        "definition",
        "--apply",
    )["data"]["ruling"]
    assert (
        ruling["status"] == "confirmed" and ruling["confirmed_by"] == "agent-for-user"
    )
    rulings = command("rulings")["data"]["items"]
    assert rulings[-1]["decisionRef"] == "DQ-0002"
    assert command("decision", "list", "--status", "answered")["data"]["items"][0][
        "ruling"
    ]
    command(
        "decision", "withdraw", "DQ-0001", "--reason", "settled elsewhere", "--apply"
    )
    assert command("decision", "list")["data"]["items"] == []
    assert (topic_root("toy").parent / "_expnote/DECISIONS.md").is_file()


def test_decision_web_answer(tmp_path):
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Pick a schedule",
                    "options": [
                        {"label": "Cosine", "description": "smooth"},
                        {"label": "Step", "description": "simple"},
                    ],
                }
            ]
        },
    )
    client, headers = web()
    panel = client.get(f"{P}/topics/toy").json()["data"]["decisions"]
    assert panel[0]["status"] == "open" and panel[0]["options"][0]["label"] == "Cosine"
    response = client.post(
        f"{P}/topics/toy/decisions/DQ-0001/answer",
        headers=headers,
        json={"option": "Step", "text": "but with a pilot wave"},
    )
    assert response.status_code == 200, response.text
    data = command("read")["data"]
    answered = data["answeredDecisions"]
    assert answered[0]["answer"] == {
        **answered[0]["answer"],
        "option": "Step",
        "text": "but with a pilot wave",
        "by": "user",
        "review": "user",
    }
    command("ack", "--upto", str(data["cursor"]), "--apply")
    assert command("read")["data"]["answeredDecisions"] == []
    ruling = command("decision", "rule", "DQ-0001", "--title", "Schedule", "--apply")[
        "data"
    ]["ruling"]
    assert ruling["confirmed_by"] == "user"
    assert command("rulings")["data"]["items"][-1]["review"] == "user"


def test_relayed_decision_answer_rejected_reopens(tmp_path):
    imported(tmp_path)
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Keep A?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                    "answer": {"option": "Yes", "quote": "yes"},
                }
            ]
        },
    )
    command("decision", "rule", "DQ-0001", "--title", "Keep A", "--apply")
    client, headers = web()
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": "dq:DQ-0001", "state": "rejected"},
    )
    assert response.status_code == 200, response.text
    reopened = command("decision", "list")["data"]["items"][0]
    assert reopened["status"] == "open" and reopened["ruling"] is None
    assert command("rulings")["data"]["items"] == []
    history = command("rulings", "--all")["data"]["items"]
    assert [r["review"] for r in history] == ["rejected"]


# ---------------------------------------------------------------- B1


def test_roadmap_export(tmp_path):
    imported(tmp_path)
    roadmap = write(
        tmp_path / "roadmap.yaml",
        yaml.safe_dump(
            {
                "subjects": [
                    {"add": {"ref": "def", "title": "Definition of the target"}},
                    {"add": {"ref": "form", "title": "Form of the model"}},
                ],
                "nodes": [
                    {
                        "add": {
                            "ref": "r1",
                            "subject": "def",
                            "kind": "result",
                            "statement": "Earlier folder: target defined as y",
                            "status": "established",
                            "date": "2026-11-20",
                            "folder": "20261110_earlier",
                        }
                    },
                    {
                        "add": {
                            "subject": "def",
                            "kind": "question",
                            "statement": "Second step, same day",
                            "date": "2026-11-20",
                        }
                    },
                    {
                        "add": {
                            "subject": "form",
                            "kind": "route",
                            "statement": "Linear form",
                            "date": "2026-11-25",
                            "depends_on": [{"node": "r1", "label": "needs"}],
                        }
                    },
                    {
                        "add": {
                            "kind": "risk",
                            "statement": "No subject yet, cost $x$",
                            "decision": "DQ-0001",
                        }
                    },
                ],
            }
        ),
    )
    error = command("roadmap", "apply", str(roadmap), "--apply", code=3)["error"]
    assert error["code"] == "ADDRESS_NOT_FOUND" and error["remediation"]
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Lane order?",
                    "options": [
                        {"label": "A", "description": "a"},
                        {"label": "B", "description": "b"},
                    ],
                }
            ]
        },
    )
    command("roadmap", "apply", str(roadmap), "--apply")
    error = command(
        "roadmap",
        "apply",
        str(
            write(
                tmp_path / "bad.yaml",
                "nodes:\n  - add: {kind: claim, statement: s, status: settled}\n",
            )
        ),
        "--apply",
        code=5,
    )["error"]
    assert error["code"] == "MAP_STATUS_DERIVED"
    respond_fixture(
        tmp_path,
        {
            "map": [
                {
                    "add": {
                        "kind": "claim",
                        "statement": "Result from report 17-1",
                        "subject": "L1",
                        "date": "2026-12-01",
                        "evidence": ["17-1 §2"],
                        "own_status": "supported",
                    }
                }
            ]
        },
    )
    data = command("roadmap", "--format", "json")["data"]
    lanes = [lane["title"] for lane in data["subjects"]]
    assert lanes == ["Definition of the target", "Form of the model", "Unassigned"]
    first = data["subjects"][0]["nodes"]
    assert first == ["R1", "R2", "toy:N1"]
    statuses = {n["key"]: n["status"] for n in data["nodes"]}
    assert statuses["toy:N1"] == "established" and statuses["R1"] == "established"
    text = (topic_root("toy").parent / "_expnote/ROADMAP.md").read_text()
    mermaid = text.split("```mermaid\n")[1].split("```")[0]
    lines = mermaid.splitlines()
    assert lines[0] == "flowchart LR"
    grammar = re.compile(
        r'    subgraph L_\w+\["[^"]*"\]'
        r'|        \w+\["[^"]*"\]:::(settled|established|in_progress|open|rejected)'
        r"|    end"
        r"|    \w+ ~~~ \w+"
        r"|    \w+ -\.->(\|[^|]*\|)? \w+"
        r"|    classDef \w+ .+"
    )
    assert all(grammar.fullmatch(line) for line in lines[1:]), mermaid
    assert "direction" not in mermaid
    assert "R3 -.->|needs| R1" in mermaid
    # In-lane time order is fixed by ordering links between consecutive steps.
    assert "    R1 ~~~ R2" in lines and "    R2 ~~~ t1_N1" in lines
    assert mermaid.index("2026-11-20 · R1") < mermaid.index("2026-11-20 · R2")
    # The open decision appears in the diagram; $ renders literally.
    assert "decision DQ-0001 (open)" in mermaid
    assert "cost #36;x#36;" in mermaid
    sections = re.findall(r"^## (.+)$", text, re.M)
    assert sections == [
        "Definition of the target",
        "Form of the model",
        "Unassigned",
        "Topic maps",
    ]
    assert "### toy" in text.split("## Topic maps")[1]
    table = text.split("## Definition of the target")[1].split("## Form")[0]
    assert table.index("| 2026-11-20 | R1") < table.index("| 2026-12-01 | toy:N1")


# ---------------------------------------------------------------- C


V2_ROWS = """
INSERT INTO discussion_topics VALUES('legacy','main','Legacy','legacy','open',
 '2026-12-01T00:00:00','2026-12-01T00:00:00',1);
INSERT INTO discussion_rounds VALUES('legacy',1,'documents','open','cli','',
 '2026-12-01T00:00:00',NULL,1);
INSERT INTO discussion_docs VALUES('DOC-0001','legacy','report','x','X',
 'discussions/legacy/reports/17-1_x.md',17,1,'aa',1,'aa',
 '2026-12-01T00:00:00','2026-12-01T00:00:00',1);
INSERT INTO doc_versions(doc_id,version_seq,sha256,author_type,source,created_at)
 VALUES('DOC-0001',1,'aa','agent','import','2026-12-01T00:00:00');
INSERT INTO annotations(number,id,doc_id,version_seq,version_sha256,topic_id,
 origin,kind,visibility,status,anchor_json,body,author_type,author_id,created_at,
 updated_at) VALUES(1,'ANN-0001','DOC-0001',1,'aa','legacy','external_edit',
 'comment','published','open','{}','by user： invented note','user','user',
 '2026-12-01T00:00:00','2026-12-01T00:00:00');
"""


def test_v2_store_fixture_migrates_to_v4(tmp_path):
    from expnote.research.annotation_store import (
        MAP_SCHEMA_SQL,
        SCHEMA_SQL,
        drain_migration_notices,
    )

    registered_vault(tmp_path)
    path = store_path("mockid")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_SQL.removesuffix(MAP_SCHEMA_SQL))
    conn.execute("INSERT INTO meta VALUES('schema_version','2')")
    conn.executescript(V2_ROWS)
    conn.commit()
    conn.close()
    drain_migration_notices()
    result = command("topic", "list")
    notices = [w for w in result["warnings"] if w["code"] == "STORE_MIGRATED"]
    assert len(notices) == 14 and "annotations.sqlite.v2.bak" in notices[0]["message"]
    assert path.with_name("annotations.sqlite.v2.bak").is_file()
    assert path.with_name("annotations.sqlite.v3.bak").is_file()
    assert path.with_name("annotations.sqlite.v4.bak").is_file()
    assert path.with_name("annotations.sqlite.v5.bak").is_file()
    assert path.with_name("annotations.sqlite.v6.bak").is_file()
    assert path.with_name("annotations.sqlite.v7.bak").is_file()
    assert path.with_name("annotations.sqlite.v8.bak").is_file()
    assert path.with_name("annotations.sqlite.v9.bak").is_file()
    assert path.with_name("annotations.sqlite.v10.bak").is_file()
    assert path.with_name("annotations.sqlite.v11.bak").is_file()
    assert path.with_name("annotations.sqlite.v12.bak").is_file()
    assert path.with_name("annotations.sqlite.v13.bak").is_file()
    assert path.with_name("annotations.sqlite.v14.bak").is_file()
    assert path.with_name("annotations.sqlite.v15.bak").is_file()
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        doc = store.get("discussion_docs", "DOC-0001")
        assert (doc["seq"], doc["sub_seq"]) == (17, 1)
        ann = store.get("annotations", "ANN-0001")
        assert ann["attribution"] == "marked" and ann["body"].endswith("invented note")
        assert store.rows("user_decisions") == []
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
    # Opening again is a no-op: no new backup, no new notice.
    drain_migration_notices()
    assert not [
        w for w in command("topic", "list")["warnings"] if w["code"] == "STORE_MIGRATED"
    ]
    # D11: no -wal/-shm beside a backup, also after it is read.
    for version in (2, 3, 4, 5, 6, 7):
        bak = path.with_name(f"annotations.sqlite.v{version}.bak")
        reader = sqlite3.connect(bak)
        reader.execute("SELECT count(*) FROM meta").fetchone()
        reader.close()
        assert not list(path.parent.glob(f"{bak.name}-*")), version
    backup = sqlite3.connect(path.with_name("annotations.sqlite.v2.bak"))
    assert (
        backup.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[
            0
        ]
        == "2"
    )
    backup.close()
    assert (
        json.loads(json.dumps(command("rulings", "--topic", "legacy")["data"]))["items"]
        == []
    )


# ---------------------------------------------------------------- act-out findings


def test_terminal_round_reply_to_relayed_and_bad_yaml(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    path = tmp_path / "terminal.yaml"
    path.write_text(
        "round:\n  mode: terminal\n  close: true\n  basis: relayed[1]\n"
        "relayed:\n  - quote: does it hold?\n  - quote: thanks, done\n"
        "replies:\n  - to: relayed[0]\n    body: Yes, see the bound.\n"
    )
    result = command("respond", str(path), "--apply")
    assert result["data"]["written"]["replies"][0]["status"] == "answered"
    rounds = command("round", "list")["data"]["items"]
    assert rounds[0]["mode"] == "terminal" and rounds[0]["status"] == "closed"
    assert rounds[0]["replies"] == 1
    # Flow style needs quotes around relayed[0]; the error is reported, not raised.
    path.write_text("round: {close: true, basis: relayed[0]}\n")
    error = command("respond", str(path), "--apply", code=2)["error"]
    assert error["code"] == "USAGE_BAD_OPTION" and error["remediation"]


def test_unquoted_yaml_dates_in_roadmap(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    path = write(
        tmp_path / "r.yaml",
        "subjects:\n  - add: {ref: a, title: Lane}\n"
        "nodes:\n  - add: {subject: a, kind: claim, statement: S, date: 2026-12-03}\n",
    )
    command("roadmap", "apply", str(path), "--apply")
    node = command("roadmap", "--format", "json")["data"]["nodes"][0]
    assert node["date"] == "2026-12-03"


# ---------------------------------------------------------------- verification 2


def _user_typed_ruling(tmp_path, client, headers, title="User rule"):
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": f"{title}?",
                    "options": [
                        {"label": "A", "description": "a"},
                        {"label": "B", "description": "b"},
                    ],
                }
            ]
        },
    )
    dq = command("decision", "list")["data"]["items"][-1]["id"]
    response = client.post(
        f"{P}/topics/toy/decisions/{dq}/answer", headers=headers, json={"option": "A"}
    )
    assert response.status_code == 200, response.text
    ruling = command("decision", "rule", dq, "--title", title, "--apply")["data"][
        "ruling"
    ]
    assert command("rulings")["data"]["items"][-1]["review"] == "user"
    return ruling


def test_close_basis_must_be_user_authored(tmp_path):
    """D3a: an assumed or agent item cannot close a round; marked/ui/relayed can."""
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    assumed_item("18_summary.md", "An unmarked line.")
    assumed = command("read")["data"]["items"][0]
    assert assumed["attribution"] == "assumed"
    error = respond_fixture(
        tmp_path, {"round": {"close": True, "basis": assumed["id"]}}, code=5
    )["error"]
    assert error["code"] == "USER_WORDS_REQUIRED" and error["remediation"]
    marked = command("read", "--all")["data"]["items"][0]
    assert marked["attribution"] == "marked"
    respond_fixture(tmp_path, {"round": {"close": True, "basis": marked["id"]}})
    assert command("round", "list")["data"]["items"][-1]["status"] == "closed"


def test_relayed_ruling_over_user_ruling_is_flagged_and_reject_restores(tmp_path):
    """D3b."""
    imported(tmp_path)
    client, headers = web()
    user_rule = _user_typed_ruling(tmp_path, client, headers)
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "use B instead"}],
            "rulings": [
                {
                    "title": "Agent rule",
                    "decided": "Use B.",
                    "reason": "Relayed.",
                    "basis": "relayed[0]",
                    "supersedes": [user_rule["id"]],
                }
            ],
        },
    )
    current = command("rulings")["data"]["items"]
    assert [r["title"] for r in current] == ["Agent rule"]
    assert "supersedes a ruling you typed" in current[0]["warning"]
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    item = next(u for u in queue if u["queueKind"] == "ruling")
    assert user_rule["id"] in item["warning"]
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "Attention: this ruling supersedes a ruling you typed" in consensus
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": item["target"], "state": "rejected"},
    )
    assert response.status_code == 200, response.text
    current = command("rulings")["data"]["items"]
    assert [(r["title"], r["review"], r["relation"]) for r in current] == [
        ("User rule", "user", "reinstatement")
    ]
    assert current[0]["decided"] == user_rule["decided"]
    history = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    assert history[item["id"]]["review"] == "rejected"


def test_project_decision_is_carried_on_close(tmp_path):
    """D4."""
    registered_vault(tmp_path)
    command("topic", "new", "20261207_t", "--title", "T", "--apply")
    options = [
        {"label": "A", "description": "a"},
        {"label": "B", "description": "b"},
    ]
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {"question": "Topic question?", "options": options},
                {"question": "Project question?", "options": options, "project": True},
            ]
        },
    )
    result = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "done for now"}],
            "round": {"close": True, "basis": "relayed[0]"},
        },
    )
    assert [d["id"] for d in result["data"]["carriedDecisions"]] == [
        "DQ-0001",
        "DQ-0002",
    ]
    warning = next(w for w in result["warnings"] if w["code"] == "DECISIONS_CARRIED")
    assert "DQ-0002" in warning["message"]
    items = command("decision", "list")["data"]["items"]
    assert all(d["carried"] for d in items)


def test_review_queue_contract_with_node(tmp_path):
    """D5: every queue kind renders its verbatim quote and warning."""
    import os
    import shutil
    import subprocess
    from pathlib import Path

    imported(tmp_path)
    client, headers = web()
    user_rule = _user_typed_ruling(tmp_path, client, headers)
    respond_fixture(
        tmp_path,
        {
            "relayed": [
                {"quote": "replace the user rule"},
                {"quote": "round done", "adds": "closes the open round"},
                {"quote": "a remark with no ruling", "adds": "files it under toy"},
            ],
            "rulings": [
                {
                    "title": "Relayed",
                    "decided": "Do C.",
                    "reason": "r",
                    "basis": "relayed[0]",
                    "supersedes": [user_rule["id"]],
                }
            ],
            "decisions": [
                {
                    "question": "Q?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                    "answer": {
                        "option": "No",
                        "quote": "no, thanks",
                        "adds": "reads it as option No",
                    },
                }
            ],
            "round": {"close": True, "basis": "relayed[1]"},
        },
    )
    payload = client.get(f"{P}/topics/toy").json()["data"]
    kinds = {u["queueKind"] for u in payload["unconfirmed"]}
    assert kinds == {"relayed-words", "ruling", "decision-answer", "round-close"}
    if not shutil.which("node"):
        pytest.skip("node not found")
    path = tmp_path / "payload.json"
    path.write_text(json.dumps(payload))
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "queue_contract.mjs"],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            "QUEUE_PAYLOAD": str(path),
            "QUEUE_KINDS": json.dumps(sorted(kinds)),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr


def _relay_state(ident):
    with AnnotationStore.open("mockid") as store:
        confirmations = {c["target"]: c for c in store.rows("user_confirmations")}
        return store.get("annotations", ident)["confirmation"], confirmations.get(ident)


def _ruling_on_relay_and_remark(tmp_path):
    """A ruling on relayed words, plus relayed words no ruling rests on."""
    respond_fixture(
        tmp_path,
        {
            "relayed": [
                {"quote": "never overwrite an archived response"},
                {"quote": "a remark with no ruling", "adds": "files it under toy"},
            ],
            "rulings": [
                {
                    "title": "No overwrite",
                    "decided": "The archive never overwrites a stored response.",
                    "reason": "User constraint.",
                    "basis": "relayed[0]",
                    "category": "constraint",
                    "adds": "says stored",
                }
            ],
        },
    )
    client, headers = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    ruling = next(u for u in data["unconfirmed"] if u["queueKind"] == "ruling")
    remark = next(u for u in data["unconfirmed"] if u["queueKind"] == "relayed-words")
    return client, headers, data, ruling, remark


def test_ruling_card_stands_for_its_relayed_words(tmp_path):
    """One card per ruling: its relayed basis has no card of its own."""
    imported(tmp_path)
    client, headers, data, ruling, remark = _ruling_on_relay_and_remark(tmp_path)
    queue = data["unconfirmed"]
    assert [(u["queueKind"], u["quote"]) for u in queue] == [
        ("relayed-words", "a remark with no ruling"),
        ("ruling", "never overwrite an archived response"),
    ]
    assert data["unconfirmed_count"] == len(queue) == 2
    assert ruling["mergedRelay"] == ruling["basisId"] != remark["target"]
    assert _relay_state(ruling["basisId"]) == ("unconfirmed", None)
    # The agent-facing read lists the same queue as `review list`: the ruling's
    # card stands for its relayed words.
    read = command("read", "--all")["data"]
    assert [u["target"] for u in read["unconfirmed"]] == [
        x["target"] for x in command("review", "list")["data"]["items"]
    ]
    card = next(u for u in read["unconfirmed"] if u["target"] == ruling["target"])
    assert card["mergedRelay"] == ruling["basisId"]
    assert [r["id"] for r in read["unreviewedRulings"]] == [ruling["id"]]
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": ruling["target"], "state": "confirmed"},
    )
    assert response.status_code == 200, response.text
    state, row = _relay_state(ruling["basisId"])
    assert state == "confirmed" and row["state"] == "confirmed"
    assert command("rulings")["data"]["items"][-1]["review"] == "relayed-reviewed"
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert [u["target"] for u in queue] == [remark["target"]]
    read = command("read", "--all")["data"]
    assert ruling["target"] not in {a["target"] for a in read["unconfirmed"]}
    assert ruling["basisId"] not in {a["id"] for a in read["unconfirmed"]}
    assert read["unreviewedRulings"] == []


def test_relayed_words_of_a_ruling_out_of_force_keep_their_card(tmp_path):
    imported(tmp_path)
    old = _relayed_ruling(tmp_path)
    command("review", "flag", old["basisId"], "--adds", "an archive", "--apply")
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "edit only the newest wave"}],
            "rulings": [
                {
                    "title": "Newest wave",
                    "decided": "Edit only the newest wave.",
                    "reason": "Replaces the old rule.",
                    "basis": "relayed[0]",
                    "supersedes": [old["id"]],
                    "adds": "replaces the old rule",
                }
            ],
        },
    )
    client, _ = web()
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert [(u["queueKind"], u["quote"]) for u in queue] == [
        ("relayed-words", "never overwrite an archived response"),
        ("ruling", "edit only the newest wave"),
    ]
    assert queue[0]["target"] == old["basisId"]


def test_confirm_all_settles_merged_relayed_words(tmp_path):
    imported(tmp_path)
    client, headers, data, ruling, remark = _ruling_on_relay_and_remark(tmp_path)
    stale = [u["target"] for u in data["unconfirmed"]] + [ruling["basisId"]]
    response = client.post(
        f"{P}/topics/toy/confirm-all", headers=headers, json={"expectedTargets": stale}
    )
    assert response.status_code == 409, response.text
    response = client.post(
        f"{P}/topics/toy/confirm-all",
        headers=headers,
        json={"expectedTargets": [u["target"] for u in data["unconfirmed"]]},
    )
    assert response.status_code == 200, response.text
    assert not client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    for ident in (ruling["basisId"], remark["target"]):
        assert _relay_state(ident)[0] == "confirmed"
    assert command("rulings")["data"]["items"][-1]["review"] == "relayed-reviewed"


def test_rejecting_a_merged_card_rejects_ruling_and_words(tmp_path):
    imported(tmp_path)
    client, headers, _, ruling, remark = _ruling_on_relay_and_remark(tmp_path)
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": ruling["target"], "state": "rejected"},
    )
    assert response.status_code == 200, response.text
    assert command("rulings")["data"]["items"] == []
    history = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    assert history[ruling["id"]]["review"] == "rejected"
    state, row = _relay_state(ruling["basisId"])
    assert state == "corrected" and row["state"] == "corrected"
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert [u["target"] for u in queue] == [remark["target"]]


def test_correcting_a_merged_card_corrects_ruling_and_words(tmp_path):
    imported(tmp_path)
    client, headers, _, ruling, remark = _ruling_on_relay_and_remark(tmp_path)
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": ruling["target"],
            "state": "corrected",
            "replacement": "Edit at most one wave.",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["annotations"] == []
    current = command("rulings")["data"]["items"]
    assert [(r["review"], r["corrects"]) for r in current] == [("user", ruling["id"])]
    state, row = _relay_state(ruling["basisId"])
    assert state == "corrected"
    assert row["replacement"] == "Edit at most one wave."
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert [u["target"] for u in queue] == [remark["target"]]


def test_comment_based_ruling_card_is_unchanged(tmp_path):
    imported(tmp_path)
    marked = next(
        a for a in command("read", "--all")["data"]["items"] if a["origin"] == "import"
    )
    before = _relay_state(marked["id"])
    respond_fixture(
        tmp_path,
        {
            "rulings": [
                {
                    "title": "T",
                    "decided": "D",
                    "reason": "R",
                    "basis": marked["id"],
                    "adds": "a title",
                }
            ]
        },
    )
    client, headers = web()
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    item = next(u for u in queue if u["queueKind"] == "ruling")
    assert item["review"] == "comment-unreviewed" and item["mergedRelay"] is None
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": item["target"], "state": "confirmed"},
    )
    assert response.status_code == 200, response.text
    assert _relay_state(marked["id"]) == before
    assert command("rulings")["data"]["items"][-1]["review"] == "comment-reviewed"


def test_correction_records(tmp_path):
    """D9: title follows the correction; quotes kept; history rows; decisions."""
    imported(tmp_path)
    ruling = _relayed_ruling(tmp_path)
    client, headers = web()
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={
            "target": ruling["target"],
            "state": "corrected",
            "replacement": (
                "The archive overwrites one response only through a dated correction."
            ),
        },
    )
    assert response.status_code == 200, response.text
    current = command("rulings")["data"]["items"]
    assert [r["title"] for r in current] == [
        "The archive overwrites one response only through a dated correction."
    ]
    assert current[0]["basisQuote"].startswith("The archive overwrites")
    assert current[0]["relation"] == "correction" and current[0]["review"] == "user"
    history = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    old = history[ruling["id"]]
    assert old["review"] == "corrected" and old["corrected"]
    assert old["basisQuote"] == "never overwrite an archived response"
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    hist = consensus.split("## History")[1]
    assert f"{ruling['id']} · No overwrite — corrected by the user" in hist
    assert "never overwrite an archived response" in hist
    assert hist.count("\n- ") == 1


def test_document_paths_are_relative_to_the_topic_folder(tmp_path, monkeypatch):
    """D6: --write and publish paths resolve against the topic folder."""
    imported(tmp_path)
    monkeypatch.chdir(tmp_path)
    error = command("summary", "scaffold", "--write", "30_summary.md", code=2)["error"]
    assert "--model" in error["message"] and error["remediation"]
    command(
        "summary", "scaffold", "--model", "m", "--dispatcher", "main",
        "--write", "30_summary.md",
    )  # fmt: skip
    target = topic_root("toy") / "30_summary.md"
    assert target.is_file() and not (tmp_path / "30_summary.md").exists()
    assert "<model>" not in target.read_text()
    write(topic_root("toy") / "reports/29_x.md", "# 29 X\n\n" + AUTHOR)
    # A report written but not yet published is listed under Materials.
    draft = command("summary", "scaffold", "--model", "m", "--dispatcher", "d")
    assert "[29 X](reports/29_x.md)" in draft["data"]["markdown"]
    command("round", "open", "--mode", "documents", "--apply")
    published = command("publish", "reports/29_x.md", "--apply")["data"]["documents"]
    assert published[0]["file_key"].endswith("reports/29_x.md")
    text = command("summary", "scaffold", "--model", "m", "--dispatcher", "d")
    assert "[29 X](reports/29_x.md)" in text["data"]["markdown"]


def test_usage_errors_have_no_traceback(tmp_path):
    """D7: text mode with several topics prints the error, not a traceback."""
    from writekit import invoke

    imported(tmp_path)
    command("topic", "new", "20261207_second", "--title", "Second", "--apply")
    for args in (
        ("summary", "scaffold", "--model", "m", "--dispatcher", "d"),
        ("summary", "check", "x.md"),
        ("consensus", "--topic", "missing"),
        ("roadmap", "--format", "mermaid", "--project", "nope"),
    ):
        result = invoke("discuss", *args)
        assert result.exit_code in (2, 3), (args, result.output)
        assert "Traceback" not in result.output, args
    result = invoke(
        "discuss", "summary", "scaffold", "--model", "m", "--dispatcher", "d"
    )
    assert "USAGE_TOPIC_REQUIRED" in result.output and "try:" in result.output
    third = command("topic", "new", "20261207_third", "--title", "T", "--apply")
    assert third["command"] == "discuss topic new"


DISCUSSION_MODULES = (
    "discussions.py",
    "discuss_cli.py",
    "discuss_records.py",
    "discuss_marks.py",
    "annotation_store.py",
    "decision_store.py",
    "annotation_export.py",
    "main_decisions.py",
    "discuss_review.py",
    "methodology_plan.py",
    "methodology_plan_cli.py",
    "methodology_export.py",
)


def _raised_codes():
    """Error codes the discussion modules raise (ResearchError, conflict, _bad)."""
    import ast
    from pathlib import Path

    import expnote.research

    codes = set()
    root = Path(expnote.research.__file__).parent
    for name in DISCUSSION_MODULES:
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if func == "ResearchError" and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    codes.add(first.value)
            elif func in ("conflict", "_conflict"):
                codes.add("CONFLICT")
            elif func == "_bad":
                code = next(
                    (k.value.value for k in node.keywords if k.arg == "code"),
                    "USAGE_BAD_OPTION",
                )
                codes.add(code)
            elif func in ("_gate",):
                codes.add("DEC.TRANSITION")
                codes.update(
                    a.value for a in node.args[1:] if isinstance(a, ast.Constant)
                )
    return codes


def test_every_error_code_has_a_remediation(tmp_path):
    """D8: the catalogue covers every code; named errors carry one at runtime."""
    from expnote.research.discussions import REMEDIATIONS

    codes = _raised_codes()
    assert {"CONFLICT", "USAGE_BAD_OPTION", "USER_WORDS_REQUIRED"} <= codes
    assert codes <= set(REMEDIATIONS), sorted(codes - set(REMEDIATIONS))
    imported(tmp_path)
    failures = []
    bad_kind = write(
        tmp_path / "k.yaml", "nodes:\n  - add: {kind: decision, statement: s}\n"
    )
    failures.append(command("roadmap", "apply", str(bad_kind), "--apply", code=2))
    failures.append(
        respond_fixture(
            tmp_path,
            {"questions": [{"at": "18 §1", "exact": "absent", "body": "Q?"}]},
            code=5,
        )
    )
    root = topic_root("toy")
    write(root / "reports/30_r.md", "# R\n\n" + AUTHOR)
    command("publish", str(root / "reports/30_r.md"), "--apply")
    failures.append(command("round", "open", "--mode", "terminal", "--apply", code=5))
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Q?",
                    "options": [
                        {"label": "A", "description": "a"},
                        {"label": "B", "description": "b"},
                    ],
                    "answer": {"option": "A", "quote": "A"},
                }
            ]
        },
    )
    failures.append(
        command("decision", "answer", "DQ-0001", "--quote", "B", "--option", "B",
                "--apply", code=5)
    )  # fmt: skip
    failures.append(command("rulings", "--topic", "absent", code=3))
    failures.append(
        command("decision", "withdraw", "DQ-0001", "--reason", "x", "--apply", code=5)
    )
    for failure in failures:
        assert failure["error"]["remediation"], failure


def test_suite_is_independent_of_caller_homes():
    """The root conftest removes caller EXPNOTE_* homes; research pins its own."""
    import os

    assert "pytest" in os.environ["EXPNOTE_CONFIG_HOME"]
    assert "pytest" in os.environ["EXPNOTE_DATA_HOME"]


def test_hand_edited_generated_file_warns_and_force_repairs(tmp_path):
    imported(tmp_path)
    path = topic_root("toy").parent / "_expnote/CONSENSUS.md"
    path.write_text("hand edit\n")
    result = command("relay", "--quote", "a remark", "--apply")
    assert any(
        w["code"] == "EXPORT_FAILED" and "CONSENSUS.md" in w["message"]
        for w in result["warnings"]
    )
    assert path.read_text() == "hand edit\n"
    command("export-store", "--apply", "--force")
    assert path.read_text().startswith("# Consensus record (project)")


# ---------------------------------------------------------------- re-verification


def test_reinstated_ruling_is_followed_by_links(tmp_path):
    """R5.1: links to the original resolve to the reinstated record."""
    imported(tmp_path)
    client, headers = web()
    user_rule = _user_typed_ruling(tmp_path, client, headers)
    roadmap = write(
        tmp_path / "r.yaml",
        yaml.safe_dump(
            {
                "subjects": [{"add": {"ref": "s", "title": "Lane"}}],
                "nodes": [
                    {
                        "add": {
                            "subject": "s",
                            "kind": "ruling",
                            "statement": "By id",
                            "links": [user_rule["id"]],
                        }
                    },
                    {
                        "add": {
                            "subject": "s",
                            "kind": "ruling",
                            "statement": "By number",
                            "links": [f"#{user_rule['number']}"],
                        }
                    },
                ],
            }
        ),
    )
    command("roadmap", "apply", str(roadmap), "--apply")
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "use B"}],
            "rulings": [
                {
                    "title": "B",
                    "decided": "B.",
                    "reason": "r",
                    "basis": "relayed[0]",
                    "supersedes": [user_rule["id"]],
                }
            ],
        },
    )
    nodes = command("roadmap", "--format", "json")["data"]["nodes"]
    assert [n["status"] for n in nodes] == ["rejected", "rejected"]
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    target = next(u["target"] for u in queue if u["queueKind"] == "ruling")
    client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": target, "state": "rejected"},
    )
    nodes = command("roadmap", "--format", "json")["data"]["nodes"]
    assert [n["status"] for n in nodes] == ["settled", "settled"]
    history = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    original = history[user_rule["id"]]
    copy = history[original["reinstatedBy"]]
    assert original["resolvesTo"] == copy["id"] and copy["reinstates"] == original["id"]
    assert nodes[0]["rulings"] == [copy["id"]]
    hit = next(
        h
        for h in command("find", user_rule["decided"])["data"]["items"]
        if h.get("decisionId") == user_rule["id"]
    )
    assert hit["resolvesTo"] == copy["id"]
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert f"reinstated as {copy['id']}" in consensus
    assert f"Reinstates: {original['id']}" in consensus


def test_assumed_edit_is_no_basis_until_the_user_claims_it(tmp_path):
    """R5.2 and item 6: rulings, settle and close need user-authored words."""
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    assumed_item("18_summary.md", "Use 200 steps.")
    assumed = command("read")["data"]["items"][0]
    assert assumed["attribution"] == "assumed"
    marked = next(
        a for a in command("read", "--all")["data"]["items"] if a["origin"] == "import"
    )
    ruling = {
        "title": "T",
        "decided": "D",
        "reason": "R",
        "basis": assumed["id"],
        "adds": "a title",
    }
    for payload in (
        {"rulings": [ruling]},
        {"settle": [{"id": marked["id"], "status": "settled", "basis": assumed["id"]}]},
        {"round": {"close": True, "basis": assumed["id"]}},
    ):
        error = respond_fixture(tmp_path, payload, code=5)["error"]
        assert error["code"] == "USER_WORDS_REQUIRED", payload
        assert "this edit is mine" in error["remediation"]
    client, headers = web()
    response = client.post(
        f"{P}/annotations/{assumed['id']}/attribute",
        headers=headers,
        json={"mine": True},
    )
    assert response.status_code == 200, response.text
    respond_fixture(tmp_path, {"rulings": [ruling]})
    current = command("rulings")["data"]["items"][-1]
    assert current["review"] == "comment-unreviewed"
    assert "relayed" not in current["reviewLabel"]
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert any(u["target"] == current["target"] for u in queue)
    # A close on the user's own marked comment is labelled as such.
    respond_fixture(tmp_path, {"round": {"close": True, "basis": marked["id"]}})
    closed = command("round", "list")["data"]["items"][-1]
    assert closed["closedBy"] == "user-comment" and closed["closeReview"] == "user"
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert not any(u["queueKind"] == "round-close" for u in queue)


EXTENT_CASES = [
    (
        "unmarked paragraph before the marker is its own assumed item",
        "## A\n\nPara.\n\n## B\n",
        "## A\n\nPara.\n\nUnmarked paragraph.\n\nby user: why?\n\n"
        "more of it.\n\n## B\n",
        [
            ("marked", "comment", "why?\n\nmore of it."),
            ("assumed", "comment", "Unmarked paragraph."),
        ],
    ),
    (
        "text after a heading ends the comment",
        "## A\n\nPara.\n",
        "## A\n\nPara.\n\nby user: q\n\n### Sub\n\nafter.\n",
        [("marked", "comment", "q"), ("assumed", "comment", "### Sub\n\nafter.")],
    ),
    (
        "rewrite plus marker keeps both wordings",
        "- bullet end\n- other\n",
        "- bullet rewritten by user: but why\n- other\n",
        [
            ("marked", "comment", "but why"),
            ("assumed", "edit_suggestion", "- bullet rewritten"),
        ],
    ),
    (
        "marker on the last row of a new table",
        "Para.\n",
        "Para.\n\n| a | b |\n|---|---|\n| row | q by user: what is q? |\n",
        [
            ("marked", "comment", "what is q?"),
            ("assumed", "comment", "| a | b |\n|---|---|\n| row | q"),
        ],
    ),
    (
        "marker added to an existing row",
        "| a | b |\n|---|---|\n| 1 | 2 |\n",
        "| a | b |\n|---|---|\n| 1 | 2 by user: header q |\n",
        [("marked", "comment", "header q")],
    ),
    (
        "paragraphs separated by blank lines after a bare marker",
        "Para.\n",
        "Para.\n\nby user:\n\none\n\n\n\ntwo\n",
        [("marked", "comment", "one\n\ntwo")],
    ),
]


@pytest.mark.parametrize(("name", "old", "new", "expected"), EXTENT_CASES)
def test_disk_edit_extent_rule(name, old, new, expected):
    """Items 3-5: what belongs to a comment in a disk edit."""
    from expnote.research.discussions import edit_items

    items = edit_items(old.splitlines(), new.splitlines(), {}, {})
    got = [(i["attribution"], i["kind"], i["body"]) for i in items]
    assert got == expected, name
    rewrite = next((i for i in items if i["kind"] == "edit_suggestion"), None)
    if rewrite:
        assert rewrite["edit"] == {
            **rewrite["edit"],
            "before": "- bullet end",
            "after": "- bullet rewritten",
        }


def test_signatures_setting_plan_and_warnings(tmp_path):
    """Item 7: normalised matching, plan extents, warnings, setting command."""
    registered_vault(tmp_path)
    src = tmp_path / "src" / "t"
    write(
        src / "10_a.md",
        "# A\n\n" + AUTHOR + "\n## 1 X\n\nText.\n\nby user:\n\nmy point.\n\n"
        "> **Agent note** a reply.\n\n## 2 Y\n",
    )
    plan = command("import", str(src), "--topic", "t", code=4)
    comment = plan["data"]["documents"][0]["comments"][0]
    assert comment["extent"] == [12, 16] and comment["endedBy"] == "heading"
    assert comment["suspectReplyLines"] == [16]
    assert "POSSIBLE_AGENT_REPLY" in {w["code"] for w in plan["warnings"]}
    assert plan["data"]["signatures"]["source"] == "default"
    shown = command("signatures")["data"]
    assert shown["source"] == "default"
    command("signatures", "--set", "> **Agent note", "--set", "**Never used", "--apply")
    assert command("signatures")["data"] == {
        "signatures": ["> **Agent note", "**Never used"],
        "source": "store",
    }
    plan = command("import", str(src), "--topic", "t", code=4)
    comment = plan["data"]["documents"][0]["comments"][0]
    assert comment["extent"] == [12, 14]
    assert comment["endedBy"] == "signature:> **Agent note"
    report = plan["data"]["signatures"]
    assert report["terminatedComments"] == {"> **Agent note": 1, "**Never used": 0}
    codes = [w["code"] for w in plan["warnings"]]
    assert (
        codes == ["SIGNATURE_UNUSED"]
        and "**Never used" in plan["warnings"][0]["message"]
    )
    # "> **X" and "**X" behave the same.
    from expnote.research.discuss_marks import parse_marks

    lines = ["by user: a", "", "> **X reply"]
    assert (
        parse_marks(lines, ("> **X",))[0]["end"]
        == parse_marks(lines, ("**X",))[0]["end"]
        == 1
    )
    command("signatures", "--clear", "--apply")
    assert command("signatures")["data"]["source"] == "default"


def test_append_refused_on_summary(tmp_path):
    """Item 8."""
    imported(tmp_path)
    command("ack", "--upto", "999", "--apply")
    note = write(tmp_path / "note.md", "Correction.\n")
    error = command(
        "publish", "18_summary.md", "--append", str(note), "--apply", code=5
    )["error"]
    assert "--from" in error["remediation"]
    assert "--allow-summary-append" in error["remediation"]
    command("publish", "reports/11_alpha.md", "--append", str(note), "--apply")
    command(
        "publish", "18_summary.md", "--append", str(note), "--allow-summary-append",
        "--apply",
    )  # fmt: skip


def test_decision_add_accepts_the_respond_format(tmp_path):
    imported(tmp_path)
    path = write(
        tmp_path / "d.yaml",
        yaml.safe_dump(
            {
                "decisions": [
                    {
                        "question": "Q?",
                        "options": [
                            {"label": "A", "description": "a"},
                            {"label": "B", "description": "b"},
                        ],
                    },
                    {
                        "question": "P?",
                        "project": True,
                        "options": [
                            {"label": "A", "description": "a"},
                            {"label": "B", "description": "b"},
                        ],
                    },
                ]
            }
        ),
    )
    added = command("decision", "add", str(path), "--apply")["data"]["decisions"]
    assert [(d["topic"], d["raisedIn"]) for d in added] == [
        ("toy", "toy"),
        (None, "toy"),
    ]


def test_missing_input_file_is_an_error_not_a_traceback(tmp_path):
    from writekit import invoke

    imported(tmp_path)
    for args in (
        ("decision", "add", "missing.yaml", "--apply"),
        ("roadmap", "apply", "missing.yaml", "--apply"),
        ("respond", "missing.yaml", "--apply"),
    ):
        result = invoke("discuss", *args)
        assert result.exit_code == 3, args
        assert "Traceback" not in result.output and "ADDRESS_NOT_FOUND" in result.output


# ---------------------------------------------------------------- review by exception


def _restating_ruling(tmp_path, adds=None, title="No overwrite"):
    entry = {
        "title": title,
        "decided": "The archive never overwrites a stored response.",
        "basis": "relayed[0]",
        "category": "constraint",
    }
    if adds:
        entry["adds"] = adds
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "never overwrite an archived response"}],
            "rulings": [entry],
        },
    )
    return command("rulings")["data"]["items"][-1]


def test_a_restating_ruling_is_in_force_without_review(tmp_path):
    imported(tmp_path)
    ruling = _restating_ruling(tmp_path)
    assert ruling["review"] == "relayed" and ruling["inForce"]
    assert ruling["needsReview"] is False and ruling["adds"] is None
    client, _ = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    # Neither the ruling nor the relayed words it rests on are queued.
    assert data["unconfirmed"] == [] and data["unconfirmed_count"] == 0
    home = client.get("/api/research/projects/mockid/home").json()["data"]
    assert home["methodology"]["topics"][0]["toConfirm"] == 0
    assert command("review", "list")["data"]["items"] == []
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "`relayed` (relayed by agent from your words; not flagged" in consensus


def test_a_ruling_with_adds_is_queued_with_its_note(tmp_path):
    imported(tmp_path)
    ruling = _restating_ruling(tmp_path, adds="names the archive store explicitly")
    assert ruling["review"] == "relayed-unreviewed" and ruling["needsReview"]
    client, headers = web()
    data = client.get(f"{P}/topics/toy").json()["data"]
    (card,) = data["unconfirmed"]
    assert card["target"] == ruling["target"] and card["mergedRelay"]
    assert card["adds"] == "names the archive store explicitly"
    listed = command("review", "list")["data"]["items"]
    assert [(i["target"], i["adds"]) for i in listed] == [
        (ruling["target"], "names the archive store explicitly")
    ]
    assert listed[0]["quote"] == "never overwrite an archived response"
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "- Agent added: names the archive store explicitly" in consensus
    # Confirming in the Web UI clears the need.
    done = client.post(
        f"{P}/confirmations", headers=headers, json={"target": ruling["target"]}
    )
    assert done.status_code == 200, done.text
    after = command("rulings")["data"]["items"][-1]
    assert after["review"] == "relayed-reviewed" and not after["needsReview"]
    assert after["reviewedBy"] == "user"


def test_adds_on_every_recording_path(tmp_path):
    imported(tmp_path)
    ruling = command(
        "ruling", "add", "--title", "T", "--decided", "D.", "--quote", "q",
        "--adds", "a scope", "--apply",
    )["data"]["ruling"]  # fmt: skip
    assert ruling["needsReview"] and ruling["adds"] == "a scope"
    out = command("relay", "--quote", "words", "--adds", "an about", "--apply")
    relayed = out["data"]["annotation"]
    assert out["data"]["needsReview"] and out["data"]["adds"] == "an about"
    respond_fixture(
        tmp_path,
        {
            "decisions": [
                {
                    "question": "Keep A?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                }
            ]
        },
    )
    answered = command(
        "decision", "answer", "DQ-0001", "--option", "Yes", "--quote", "yes",
        "--adds", "reads yes as keep", "--apply",
    )["data"]["decision"]  # fmt: skip
    assert answered["answer"]["review"] == "relayed-unreviewed"
    assert answered["answer"]["adds"] == "reads yes as keep"
    rule = command(
        "decision", "rule", "DQ-0001", "--title", "Keep A", "--decided",
        "A is kept everywhere.", "--adds", "everywhere", "--apply",
    )["data"]["ruling"]  # fmt: skip
    assert rule["adds"] == "everywhere"
    targets = {i["target"] for i in command("review", "list")["data"]["items"]}
    # The rule's card stands for the answer; the relayed words stand alone.
    assert targets == {ruling["target"], relayed["id"], rule["target"]}
    empty = command(
        "ruling", "add", "--title", "T", "--decided", "D.", "--quote", "q",
        "--adds", " ", code=2,
    )["error"]  # fmt: skip
    assert empty["code"] == "USAGE_EMPTY_TEXT"


def test_review_confirm_on_the_users_instruction(tmp_path):
    imported(tmp_path)
    flagged = _restating_ruling(tmp_path, adds="an extra scope")
    plain = _restating_ruling(tmp_path, title="Second")
    missing = command("review", "confirm", flagged["id"], "--apply", code=7)
    assert missing["error"]["code"] == "USER_ONLY"
    dry = command(
        "review", "confirm", flagged["id"], "--authorized-by", "yes, confirm it",
        code=4,
    )["data"]  # fmt: skip
    assert dry["dryRun"] and [c["target"] for c in dry["confirmed"]] == [
        flagged["target"]
    ]
    assert command("rulings")["data"]["items"][-2]["needsReview"]
    # Plain decision ids, ruling targets and unflagged rulings are accepted.
    done = command(
        "review", "confirm", flagged["target"], str(plain["number"]),
        "--authorized-by", "yes, confirm both", "--apply",
    )["data"]  # fmt: skip
    assert {c["target"] for c in done["confirmed"]} == {
        flagged["target"],
        plain["target"],
    }
    states = {r["id"]: r for r in command("rulings")["data"]["items"]}
    assert states[flagged["id"]]["review"] == "relayed-reviewed"
    assert states[flagged["id"]]["reviewedBy"] == "agent-for-user"
    assert states[flagged["id"]]["reviewAuthorization"] == "yes, confirm both"
    # The event log tells an agent's confirmation from the user's click.
    with AnnotationStore.open("mockid") as store:
        events = [
            e
            for e in store.rows("annotation_events")
            if e["entity_type"] == "confirmation"
            and e["entity_id"] == flagged["target"]
        ]
        assert [e["actor"] for e in events] == ["agent-for-user"]
        assert "yes, confirm both" in events[0]["after"]
        row = store.get("user_confirmations", flagged["target"])
        assert (row["confirmed_by"], row["authorization"]) == (
            "agent-for-user",
            "yes, confirm both",
        )
    from expnote.research.decision_store import DecisionStore

    with DecisionStore.open("mockid") as decisions:
        last = decisions.events(flagged["number"])[-1]
        assert (last["action"], last["actor"]) == ("review", "agent-for-user")
    # Settled items are refused.
    again = command(
        "review", "confirm", flagged["id"], "--authorized-by", "again", code=5
    )["error"]
    assert again["code"] == "REVIEW_NOT_PENDING" and again["remediation"]
    unknown = command("review", "confirm", "DQ-0099", "--authorized-by", "x", code=3)
    assert unknown["error"]["code"] == "ADDRESS_NOT_FOUND"


def test_review_flag_puts_an_item_in_the_queue(tmp_path):
    imported(tmp_path)
    plain = _restating_ruling(tmp_path)
    command("review", "flag", plain["id"], "--adds", "the word stored", code=4)
    assert command("review", "list")["data"]["items"] == []
    command("review", "flag", plain["id"], "--adds", "the word stored", "--apply")
    command("review", "flag", plain["target"], "--adds", "replaced note", "--apply")
    (item,) = command("review", "list")["data"]["items"]
    assert (item["target"], item["adds"]) == (plain["target"], "replaced note")
    client, headers = web()
    group = client.post(
        f"{P}/topics/toy/confirm-all",
        headers=headers,
        json={"expectedTargets": [plain["target"]]},
    )
    assert group.status_code == 200, group.text
    assert command("review", "list")["data"]["items"] == []
    refused = command("review", "flag", plain["id"], "--adds", "x", code=5)
    assert refused["error"]["code"] == "REVIEW_NOT_PENDING"


def test_unflagged_ruling_can_be_corrected_where_it_is_shown(tmp_path):
    imported(tmp_path)
    plain = _restating_ruling(tmp_path)
    client, headers = web()
    response = client.post(
        f"{P}/confirmations",
        headers=headers,
        json={"target": plain["target"], "state": "corrected", "replacement": "Mine."},
    )
    assert response.status_code == 200, response.text
    rows = {r["id"]: r for r in command("rulings", "--all")["data"]["items"]}
    assert rows[plain["id"]]["review"] == "corrected"


def test_migration_keeps_the_old_queue(tmp_path):
    """A v7 store: every item queued before stays queued; new ones are not."""
    imported(tmp_path)
    old = _restating_ruling(tmp_path)
    reviewed = _restating_ruling(tmp_path, title="Reviewed")
    client, headers = web()
    client.post(
        f"{P}/confirmations", headers=headers, json={"target": reviewed["target"]}
    )
    path = store_path("mockid")
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE review_flags")
        conn.execute("UPDATE meta SET value='7' WHERE key='schema_version'")
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        flags = {r["target"]: r for r in store.rows("review_flags")}
    assert path.with_name("annotations.sqlite.v7.bak").is_file()
    assert flags[old["target"]]["needs_review"] == 1
    assert flags[old["target"]]["flagged_by"] == "migration"
    assert reviewed["target"] not in flags
    # Its relayed words were unconfirmed too: flagged, merged into the card.
    assert flags[old["basisId"]]["needs_review"] == 1
    queue = client.get(f"{P}/topics/toy").json()["data"]["unconfirmed"]
    assert [u["target"] for u in queue] == [old["target"]]
    new = _restating_ruling(tmp_path, title="New")
    assert not command("rulings")["data"]["items"][-1]["needsReview"]
    assert new["review"] == "relayed"


# ---------------------------------------------------------------- reword in place


def test_reword_an_unreviewed_ruling_in_place(tmp_path):
    from expnote.research.decision_store import DecisionStore

    imported(tmp_path)
    ruling = _restating_ruling(tmp_path, adds="adds the word stored")
    dry = command(
        "ruling", "reword", ruling["id"], "--decided",
        "The archive never overwrites a response.", "--why", "back to the words",
        code=4,
    )["data"]  # fmt: skip
    assert dry["dryRun"] and dry["reworded"][0]["version"] == ruling["version"] + 1
    done = command(
        "ruling", "reword", ruling["id"], "--decided",
        "The archive never overwrites a response.", "--why", "back to the words",
        "--clear-flag", "--apply",
    )["data"]["reworded"][0]  # fmt: skip
    assert done["flag"] == "dropped" and done["id"] == ruling["id"]
    now = command("rulings")["data"]["items"][-1]
    assert (now["id"], now["number"]) == (ruling["id"], ruling["number"])
    assert now["decided"] == "The archive never overwrites a response."
    assert now["version"] == ruling["version"] + 1
    assert now["review"] == "relayed" and not now["needsReview"]
    assert now["adds"] is None and now["rewordedAt"]
    (previous,) = now["previousWording"]
    assert previous["decided"] == "The archive never overwrites a stored response."
    assert previous["why"] == "back to the words" and previous["actor"] == "agent"
    with DecisionStore.open("mockid") as decisions:
        event = decisions.events(ruling["number"])[-1]
        assert (event["action"], event["actor"]) == ("reword", "agent")
    with AnnotationStore.open("mockid") as store:
        assert any(
            e["action"] == "reword" and e["actor"] == "agent"
            for e in store.rows("annotation_events")
        )
    consensus = (topic_root("toy").parent / "_expnote/CONSENSUS.md").read_text()
    assert "- Reworded by agent on" in consensus
    # --adds sets the note again; the two options exclude each other.
    command(
        "ruling", "reword", ruling["id"], "--title", "No overwrite of archives",
        "--why", "shorter", "--adds", "says archives", "--apply",
    )  # fmt: skip
    assert command("rulings")["data"]["items"][-1]["adds"] == "says archives"
    both = command(
        "ruling", "reword", ruling["id"], "--title", "X", "--why", "w",
        "--adds", "a", "--clear-flag", code=2,
    )["error"]  # fmt: skip
    assert both["code"] == "USAGE_BAD_OPTION"
    no_why = command("ruling", "reword", ruling["id"], "--title", "Y", code=2)
    assert no_why["error"]["code"] == "USAGE_EMPTY_TEXT"


def test_reword_is_refused_on_the_users_words_and_reviewed_rulings(tmp_path):
    imported(tmp_path)
    ruling = _restating_ruling(tmp_path)
    command(
        "review", "confirm", ruling["id"], "--authorized-by", "yes", "--apply"
    )
    reviewed = command(
        "ruling", "reword", ruling["id"], "--title", "X", "--why", "w", code=5
    )["error"]
    assert reviewed["code"] == "RULING_NOT_REWORDABLE" and reviewed["remediation"]
    client, headers = web()
    typed = _user_typed_ruling(tmp_path, client, headers)
    own = command(
        "ruling", "reword", typed["id"], "--title", "X", "--why", "w", code=5
    )["error"]
    assert own["code"] == "RULING_NOT_REWORDABLE"
    # The decision store refuses a direct text change of a reviewed ruling.
    from expnote.research.decision_store import DecisionStore

    with DecisionStore.open("mockid") as decisions:
        with pytest.raises(sqlite3.IntegrityError):
            decisions.conn.execute(
                "UPDATE decisions SET title='X', version=version+1 WHERE number=?",
                (ruling["number"],),
            )


def test_reword_batch_file_is_all_or_nothing(tmp_path):
    imported(tmp_path)
    a = _restating_ruling(tmp_path, title="A")
    b = _restating_ruling(tmp_path, title="B")
    good = write(
        tmp_path / "reword.yaml",
        yaml.safe_dump(
            {
                "reword": [
                    {"target": a["id"], "title": "A2", "why": "w"},
                    {"target": b["target"], "decided": "B2.", "why": "w"},
                ]
            }
        ),
    )
    bad = write(
        tmp_path / "bad.yaml",
        yaml.safe_dump(
            [
                {"target": a["id"], "title": "A3", "why": "w"},
                {"target": "TOY-DEC-0999", "title": "Z", "why": "w"},
            ]
        ),
    )
    command("ruling", "reword", "--file", str(bad), "--apply", code=3)
    assert command("rulings")["data"]["items"][-2]["title"] == "A"
    done = command("ruling", "reword", "--file", str(good), "--apply")["data"]
    assert [r["id"] for r in done["reworded"]] == [a["id"], b["id"]]
    titles = [r["title"] for r in command("rulings")["data"]["items"][-2:]]
    assert titles == ["A2", "B"]


def test_expnote_folder_name_is_reserved_for_generated_files(tmp_path):
    registered_vault(tmp_path)
    error = command("topic", "new", "_expnote", "--title", "X", "--apply", code=2)
    assert error["error"]["code"] == "USAGE_BAD_OPTION"
    assert "reserved" in error["error"]["message"]

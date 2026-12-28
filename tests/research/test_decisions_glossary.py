"""Decision summaries and document links (the Undecided panel lists, the
document holds the card), the glossary (agents propose, the user agrees) and
the v11 -> v12 store migration.

All content is invented placeholder text.
"""

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from old_schema import as_v30
from test_discussion_v3 import P, imported, topic_root, web
from test_discussions import command, respond_fixture

from expnote.research.annotation_store import (
    SCHEMA_VERSION,
    AnnotationStore,
    store_path,
)

OPTIONS = [
    {"label": "LRU", "description": "evict the least recently used entry"},
    {"label": "LFU", "description": "evict the least frequently used entry"},
]


def _decide(tmp_path, **extra):
    entry = {"question": "Which cache eviction policy?\nDetails follow.", **extra}
    respond_fixture(tmp_path, {"decisions": [{**entry, "options": OPTIONS}]})
    return command("decision", "list", "--status", "all")["data"]["items"][-1]


def _codes(result):
    return {w["code"] for w in result["warnings"]}


def _docs(client):
    data = client.get(f"{P}/topics/toy").json()["data"]
    return {d["file_key"].rsplit("/", 1)[-1]: d for d in data["docs"]}


def _topic(client):
    return client.get(f"{P}/topics/toy").json()["data"]


def _card(term):
    """What a term's card on the topic page showed (`shown`)."""
    return {k: term[k] for k in ("version", "status", "term", "definition")}


# ---------------------------------------------------------------- migration


def test_v11_store_migrates_keeping_decisions(tmp_path):
    imported(tmp_path)
    dq = _decide(tmp_path, link="11 §1")
    path = store_path("mockid")
    as_v30(path)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE glossary_terms")
        conn.execute("DROP TABLE glossary_cursors")
        conn.execute("DROP TABLE review_delegation")
        conn.execute("ALTER TABLE user_decisions DROP COLUMN summary")
        conn.execute("ALTER TABLE review_flags DROP COLUMN delegated_at")
        conn.execute("ALTER TABLE review_flags DROP COLUMN delegation")
        conn.execute("UPDATE meta SET value='11' WHERE key='schema_version'")
        conn.row_factory = sqlite3.Row
        old = [dict(r) for r in conn.execute("SELECT * FROM user_decisions")]
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        assert store.migrated
        rows = store.rows("user_decisions")
        assert [{k: r[k] for k in old[0]} for r in rows] == old
        assert all(r["summary"] is None for r in rows)
        assert store.rows("glossary_terms") == store.rows("glossary_cursors") == []
        assert store.rows("review_delegation") == []
        columns = {r[1] for r in store.conn.execute("PRAGMA table_info(review_flags)")}
        assert {"delegated_at", "delegation"} <= columns
    assert path.with_name("annotations.sqlite.v11.bak").is_file()
    # An old decision without a summary still lists, with its document link.
    (view,) = command("decision", "list")["data"]["items"]
    assert view["id"] == dq["id"] and view["summary"] is None
    assert view["linkTarget"]["section"] == "1"
    # The new column and tables work on the migrated store.
    respond_fixture(tmp_path, {"glossary": [{"term": "TTL", "definition": "x"}]})
    assert command("glossary", "list")["data"]["items"][0]["term"] == "TTL"


# ---------------------------------------------------------------- summary


def test_summary_is_validated_stored_and_exported(tmp_path):
    imported(tmp_path)
    bad = respond_fixture(
        tmp_path,
        {"decisions": [{"question": "Q?", "summary": "  ", "options": OPTIONS}]},
        code=2,
    )
    assert bad["error"]["code"] == "USAGE_EMPTY_TEXT"
    long = respond_fixture(
        tmp_path,
        {"decisions": [{"question": "Q?", "summary": "x" * 121, "options": OPTIONS}]},
        code=2,
    )
    assert "at most 120" in long["error"]["message"]
    dq = _decide(tmp_path, summary="Eviction  policy\nfor the cache", link="11 §1")
    assert dq["summary"] == "Eviction policy for the cache"
    read = command("read")["data"]
    (open_dq,) = read["openDecisions"]
    assert open_dq["summary"] == dq["summary"] and open_dq["link"] == "11 §1"
    md = (topic_root("toy").parent / "_expnote/DECISIONS.md").read_text()
    assert "- Summary: Eviction policy for the cache" in md
    # decision add takes the same key.
    path = tmp_path / "dq.yaml"
    path.write_text(
        json.dumps(
            {"question": "Retry budget?", "summary": "Retry budget", "options": OPTIONS}
        )
    )
    added = command("decision", "add", str(path), "--apply")["data"]["decisions"][0]
    assert added["summary"] == "Retry budget"


def test_notices_for_decisions_without_summary_or_document_link(tmp_path):
    imported(tmp_path)
    plain = {"question": "Q?", "options": OPTIONS}
    dry = respond_fixture(tmp_path, {"decisions": [plain]}, code=4, apply=False)
    assert {"DECISION_WITHOUT_SUMMARY", "DECISION_WITHOUT_DOCUMENT_LINK"} <= _codes(
        dry
    )
    assert dry["data"]["dryRun"] is True
    good = {**plain, "summary": "One line", "link": "11 §1"}
    dry = respond_fixture(tmp_path, {"decisions": [good]}, code=4, apply=False)
    assert not _codes(dry) & {
        "DECISION_WITHOUT_SUMMARY",
        "DECISION_WITHOUT_DOCUMENT_LINK",
    }
    # Asked and answered in the terminal: nothing to show in the panel.
    answered = {**plain, "answer": {"option": "LRU", "quote": "LRU"}}
    dry = respond_fixture(tmp_path, {"decisions": [answered]}, code=4, apply=False)
    assert "DECISION_WITHOUT_SUMMARY" not in _codes(dry)
    path = tmp_path / "dq.yaml"
    path.write_text(json.dumps(plain))
    result = command("decision", "add", str(path), code=4)
    assert "DECISION_WITHOUT_DOCUMENT_LINK" in _codes(result)
    # A notice, not an error: the decision is written with --apply.
    applied = respond_fixture(tmp_path, {"decisions": [plain]})
    assert "DECISION_WITHOUT_SUMMARY" in _codes(applied)
    assert applied["data"]["written"]["decisions"]


# ---------------------------------------------------------------- document link


def test_link_target_names_the_document_and_section(tmp_path):
    imported(tmp_path)
    client, _ = web()
    docs = _docs(client)
    sectioned = _decide(tmp_path, link="11 §1")
    whole = _decide(tmp_path, link="reports/17_beta.md")
    unlinked = _decide(tmp_path)
    assert sectioned["linkTarget"] == {
        "docId": docs["11_alpha.md"]["doc_id"],
        "topic": "toy",
        "label": "11",
        "title": docs["11_alpha.md"]["title"],
        "section": "1",
    }
    assert whole["linkTarget"]["docId"] == docs["17_beta.md"]["doc_id"]
    assert whole["linkTarget"]["section"] is None
    assert unlinked["linkTarget"] is None
    from expnote.research.discussions import find_document

    rows = list(docs.values())
    assert find_document(rows, "#4") == (None, None)
    assert find_document(rows, "N3") == (None, None)
    assert find_document(rows, "11 §1")[0]["doc_id"] == docs["11_alpha.md"]["doc_id"]


def test_document_payload_carries_its_linked_decisions(tmp_path):
    imported(tmp_path)
    client, headers = web()
    docs = _docs(client)
    alpha = docs["11_alpha.md"]["doc_id"]
    at_section = _decide(tmp_path, link="11 §1", summary="Eviction policy")
    at_top = _decide(tmp_path, link="11")
    elsewhere = _decide(tmp_path, link="17 §1")
    withdrawn = _decide(tmp_path, link="11 §1")
    command(
        "decision", "withdraw", withdrawn["id"], "--reason", "duplicate", "--apply"
    )
    doc = client.get(f"{P}/docs/{alpha}").json()["data"]
    linked = {d["id"]: d for d in doc["decisions"]}
    assert set(linked) == {at_section["id"], at_top["id"]}
    assert elsewhere["id"] not in linked
    assert linked[at_section["id"]]["linkSection"] == "1"
    assert linked[at_section["id"]]["sectionFound"] is True
    assert linked[at_section["id"]]["summaryHtml"]
    assert linked[at_section["id"]]["questionHtml"]
    assert linked[at_top["id"]]["linkSection"] is None
    assert linked[at_top["id"]]["sectionFound"] is False
    # Answered from the document page: the existing endpoint and version check.
    stale = client.post(
        f"{P}/topics/{doc['round_id']}/decisions/{at_section['id']}/answer",
        headers=headers,
        json={"option": "LRU", "expectedVersion": at_section["version"] + 5},
    )
    assert stale.status_code >= 400
    ok = client.post(
        f"{P}/topics/{doc['round_id']}/decisions/{at_section['id']}/answer",
        headers=headers,
        json={"option": "LRU", "expectedVersion": at_section["version"]},
    )
    assert ok.status_code == 200, ok.text
    doc = client.get(f"{P}/docs/{alpha}").json()["data"]
    answered = next(d for d in doc["decisions"] if d["id"] == at_section["id"])
    assert answered["status"] == "answered" and answered["answer"]["option"] == "LRU"
    # The topic page lists the decisions with their link target.
    open_ids = [d["id"] for d in _topic(client)["decisions"] if d["status"] == "open"]
    assert at_top["id"] in open_ids


def test_section_not_found_is_reported(tmp_path):
    imported(tmp_path)
    client, _ = web()
    alpha = _docs(client)["11_alpha.md"]["doc_id"]
    dq = _decide(tmp_path, link="11 §1")
    # The document changes and loses the heading the link names.
    path = topic_root("toy") / "reports/11_alpha.md"
    new = tmp_path / "alpha.md"
    new.write_text(path.read_text().replace("## 1 Part", "## Part"))
    command("publish", "--new-version", str(path), "--from", str(new), "--apply")
    doc = client.get(f"{P}/docs/{alpha}").json()["data"]
    (linked,) = [d for d in doc["decisions"] if d["id"] == dq["id"]]
    assert linked["linkSection"] == "1" and linked["sectionFound"] is False


# ---------------------------------------------------------------- glossary


def _term(tmp_path, term, definition="a definition", **extra):
    entry = {"term": term, "definition": definition, **extra}
    return respond_fixture(tmp_path, {"glossary": [entry]})


def _terms(topic="toy"):
    return {t["id"]: t for t in command("glossary", "list")["data"]["items"]}


def test_agent_proposes_and_the_dry_run_writes_nothing(tmp_path):
    imported(tmp_path)
    entry = {
        "term": "eviction policy",
        "definition": "The rule that picks the cache entry to drop.",
        "aliases": ["replacement rule", "eviction policy"],
    }
    dry = respond_fixture(tmp_path, {"glossary": [entry]}, code=4, apply=False)
    assert dry["data"]["written"]["glossary"] == [
        {"id": "TERM-0001", "status": "proposed"}
    ]
    assert command("glossary", "list")["data"]["items"] == []
    done = respond_fixture(
        tmp_path, {"glossary": [entry], "brief": {"model": "toy-model", "body": "b"}}
    )
    assert done["data"]["written"]["glossary"][0]["status"] == "proposed"
    (term,) = command("glossary", "list")["data"]["items"]
    assert term["status"] == "proposed" and term["level"] == "topic"
    assert term["aliases"] == ["replacement rule"]
    assert term["proposedBy"] == "toy-model"
    read = command("read")["data"]
    assert [t["id"] for t in read["glossary"]] == [term["id"]]
    md = (topic_root("toy").parent / "_expnote/GLOSSARY.md").read_text()
    assert "## Project" in md and "## Topic toy" in md
    assert "Proposed, not agreed by the user:" in md
    assert "**eviction policy** (not agreed" in md
    # An agent never writes `agreed` itself: no such key.
    refused = respond_fixture(
        tmp_path, {"glossary": [{**entry, "status": "agreed"}]}, code=2
    )
    assert refused["error"]["code"] == "USAGE_BAD_OPTION"


def test_uniqueness_is_per_scope_and_case_insensitive(tmp_path):
    imported(tmp_path)
    _term(tmp_path, "Retry Budget")
    dup = respond_fixture(
        tmp_path,
        {"glossary": [{"term": "retry  budget", "definition": "again"}]},
        code=5,
    )
    assert dup["error"]["code"] == "CONFLICT"
    # The same name at project level is a different scope.
    _term(tmp_path, "retry budget", "project-wide meaning", level="project")
    items = list(_terms().values())
    assert {(t["level"], t["term"]) for t in items} == {
        ("project", "retry budget"),
        ("topic", "Retry Budget"),
    }
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "INSERT INTO glossary_terms(number,id,topic_id,term,term_key,"
                "definition,status,proposed_by,created_at,updated_at) VALUES "
                "(99,'TERM-0099','toy','RETRY BUDGET','retry budget','d',"
                "'proposed','agent','t','t')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "INSERT INTO glossary_terms(number,id,topic_id,term,term_key,"
                "definition,status,proposed_by,created_at,updated_at) VALUES "
                "(98,'TERM-0098','toy','x','x','d','agreed','agent','t','t')"
            )


def test_user_agrees_edits_rejects_and_retires_in_the_web_ui(tmp_path):
    imported(tmp_path)
    _term(tmp_path, "cache line", "unit of transfer")
    _term(tmp_path, "warm cache", "filled cache")
    _term(tmp_path, "cold start", "empty cache")
    client, headers = web()
    topic = _topic(client)
    terms = {t["term"]: t for t in topic["glossary"]}
    assert terms["cache line"]["definitionHtml"]

    def post(ident, action, **body):
        return client.post(f"{P}/glossary/{ident}/{action}", headers=headers, json=body)

    line, warm, cold = terms["cache line"], terms["warm cache"], terms["cold start"]

    # Every act sends what the card showed (a page click, the user's).
    missing = post(line["id"], "agree", expectedVersion=line["version"])
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "PAGE_SHOWN_REQUIRED"
    stale = post(line["id"], "agree", shown={**_card(line), "version": 99})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PAGE_STALE"
    ok = post(line["id"], "agree", shown=_card(line))
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["term"]["agreedBy"] == "user"
    edited = post(
        warm["id"],
        "agree",
        shown=_card(warm),
        term="primed cache",
        definition="A cache filled before traffic arrives.",
        aliases=["warm cache", "hot cache"],
    ).json()["data"]["term"]
    assert edited["term"] == "primed cache"
    assert edited["aliases"] == ["warm cache", "hot cache"]

    refused = post(cold["id"], "retire", shown=_card(cold))
    assert refused.status_code >= 400
    rejected = post(cold["id"], "reject", shown=_card(cold))
    assert rejected.json()["data"]["term"]["status"] == "retired"
    assert rejected.json()["data"]["term"]["retiredReason"] == "rejected by the user"
    # Agents see the user's actions through the read cursor.
    read = command("read")["data"]
    changed = {t["id"] for t in read["glossaryChanges"]}
    assert changed == {line["id"], warm["id"], cold["id"]}
    assert read["cursor"] >= max(t["userRev"] for t in read["glossaryChanges"])
    assert {t["id"] for t in read["glossary"]} == {line["id"], warm["id"]}
    respond_fixture(tmp_path, {"cursor": read["cursor"], "ack": "upto"})
    assert command("read")["data"]["glossaryChanges"] == []
    # Retire an agreed term; a stale page is refused.
    current = _terms()[line["id"]]
    retired = post(line["id"], "retire", shown=_card(current))
    assert retired.json()["data"]["term"]["status"] == "retired"
    assert command("read")["data"]["glossaryChanges"][0]["id"] == line["id"]
    md = (topic_root("toy").parent / "_expnote/GLOSSARY.md").read_text()
    assert (
        "| primed cache | A cache filled before traffic arrives. "
        "| warm cache, hot cache |"
    ) in md
    assert "cache line" not in md and "cold start" not in md
    listed = command("glossary", "list", "--all")["data"]["items"]
    assert {t["status"] for t in listed} == {"agreed", "retired"}


def test_agreement_on_the_users_words_and_refused_bases(tmp_path):
    imported(tmp_path)
    _term(tmp_path, "retry budget", "how many retries a request may use")
    agreed = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "yes, retry budget is the right name"}],
            "glossary": [
                {
                    "term": "Retry budget",
                    "definition": "How many retries one request may use.",
                    "basis": "relayed[0]",
                }
            ],
        },
    )
    (written,) = agreed["data"]["written"]["glossary"]
    term = _terms()[written["id"]]
    assert term["status"] == "agreed" and term["agreedBy"] == "relayed"
    assert term["basisQuote"] == "yes, retry budget is the right name"
    assert term["term"] == "Retry budget"
    # Already agreed: an agent cannot replace it.
    again = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "ok"}],
            "glossary": [
                {"term": "retry budget", "definition": "x", "basis": "relayed[0]"}
            ],
        },
        code=5,
    )
    assert again["error"]["code"] == "CONFLICT"
    # The same bases as a ruling: an unanswered decision is refused, and so is
    # an index past the relayed words.
    dq = _decide(tmp_path)
    for basis, code in ((dq["id"], 5), ("relayed[3]", 5)):
        refused = respond_fixture(
            tmp_path,
            {"glossary": [{"term": "backoff", "definition": "d", "basis": basis}]},
            code=code,
        )
        assert refused["error"]["code"] == "CONFLICT"
    # An agent's own question is not the user's words.
    client, headers = web()
    alpha = _docs(client)["11_alpha.md"]
    respond_fixture(tmp_path, {"questions": [{"at": "11 §1", "body": "Which?"}]})
    question = next(
        a["id"]
        for a in _topic(client)["annotations"]
        if a["kind"] == "agent_question" and a["doc_id"] == alpha["doc_id"]
    )
    refused = respond_fixture(
        tmp_path,
        {"glossary": [{"term": "backoff", "definition": "d", "basis": question}]},
        code=5,
    )
    assert refused["error"]["code"] == "USER_ONLY"


def test_a_topic_term_refines_a_project_term(tmp_path):
    imported(tmp_path)
    _term(tmp_path, "latency", "time to first byte", level="project")
    _term(tmp_path, "Latency", "time to last byte, in this topic")
    client, headers = web()
    for t in _topic(client)["glossary"]:
        client.post(
            f"{P}/glossary/{t['id']}/agree",
            headers=headers,
            json={"shown": _card(t)},
        )
    items = {t["level"]: t for t in command("read")["data"]["glossary"]}
    assert items["topic"]["refines"] == items["project"]["id"]
    assert items["project"]["refinedBy"] == items["topic"]["id"]
    assert items["topic"]["inForce"] and not items["project"]["inForce"]
    every = command("glossary", "list", "--project-wide")["data"]["items"]
    project = next(t for t in every if t["level"] == "project")
    assert project["inForce"] and project["refinedIn"] == ["toy"]
    md = (topic_root("toy").parent / "_expnote/GLOSSARY.md").read_text()
    project_part, topic_part = md.split("## Topic toy")
    assert "| latency | time to first byte |" in project_part
    assert f"Latency (refines {items['project']['id']})" in topic_part


def test_glossary_export_is_protected_from_hand_edits(tmp_path):
    imported(tmp_path)
    _term(tmp_path, "shard", "one partition of the data")
    path = topic_root("toy").parent / "_expnote/GLOSSARY.md"
    path.write_text(path.read_text() + "\nhand edit\n")
    result = _term(tmp_path, "replica", "a copy of a shard")
    assert any(
        w["code"] == "EXPORT_FAILED" and "GLOSSARY.md" in w["message"]
        for w in result["warnings"]
    )
    assert "hand edit" in path.read_text()
    command("export-store", "--apply", "--force")
    assert "replica" in path.read_text() and "hand edit" not in path.read_text()


# ---------------------------------------------------------------- pages (node)


def _node(script, env):
    if not shutil.which("node"):
        pytest.skip("node not found")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout


def test_pages_list_decisions_and_show_them_in_the_document(tmp_path):
    imported(tmp_path)
    linked = _decide(tmp_path, link="11 §1", summary="Eviction policy for the cache")
    unlinked = _decide(tmp_path)
    _term(tmp_path, "eviction policy", "The rule that picks the entry to drop.")
    _term(tmp_path, "cache line", "unit of transfer", level="project")
    client, headers = web()
    first = next(t for t in _topic(client)["glossary"] if t["term"] == "cache line")
    client.post(
        f"{P}/glossary/{first['id']}/agree",
        headers=headers,
        json={"shown": _card(first)},
    )
    alpha = _docs(client)["11_alpha.md"]["doc_id"]
    payload = {
        "topic": client.get(f"{P}/topics/toy").json(),
        "document": client.get(f"{P}/docs/{alpha}").json(),
        "expect": {
            "linked": linked["id"],
            "unlinked": unlinked["id"],
            "docId": alpha,
            "proposed": next(
                t["id"] for t in _topic(client)["glossary"] if t["status"] == "proposed"
            ),
        },
    }
    path = tmp_path / "pages.json"
    path.write_text(json.dumps(payload))
    _node("decision_glossary_pages.mjs", {"PAGES_PAYLOAD": str(path)})

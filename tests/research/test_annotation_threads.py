"""Multi-party annotation threads: the agent product, @mentions, whose turn it
is per agent, agent-opened threads, and discussion replies.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest
import test_cli_annotations as overview
import test_runs_doc_annotations as runs
from readkit import invoke
from test_annotation_review import save
from test_annotation_store import legacy_store
from test_batches import AGENT, P, World, rows, run
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import agent_products as ap
from expnote.research import annotation_activity, doc_inbox
from expnote.research import annotation_store as st
from expnote.research.annotation_store import AnnotationStore, awaiting_agents
from expnote.research.errors import ResearchError

CODEX = ("--agent", "gpt-x", "--product", "codex")
CLAUDE = ("--agent", "claude-x", "--product", "claude-code")

world_runs = runs.world


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    return World(tmp_path)


def row(ident):
    return rows("SELECT * FROM annotations WHERE id=?", ident)[0]


def replies(ident):
    return rows(
        "SELECT * FROM annotation_replies WHERE annotation_id=? ORDER BY reply_id",
        ident,
    )


def turn(ident):
    return awaiting_agents(row(ident), replies(ident))


def outcomes(ident):
    return rows("SELECT * FROM annotation_outcomes WHERE annotation_id=?", ident)


def reply(world, ann, *extra, text="Discussing it.", code=0):
    path = world.scratch / "reply.md"
    path.write_text(text, encoding="utf-8")
    return run(
        "reply", ann["address"], "--body-file", str(path), *extra, "--apply",
        code=code,
    )  # fmt: skip


def user_reply(world, ann, text):
    current = row(ann["id"])
    response = world.client.post(
        f"{P}/annotations/{ann['id']}/reply",
        headers=world.headers,
        json={
            "expectedVersion": current["version"],
            "expectedSha256": current["version_sha256"],
            "body": text,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def ask(world, body):
    doc = world.page()
    response = world.client.post(
        f"{P}/docs/{doc['doc_id']}/asks",
        headers=world.headers,
        json={
            "expectedSha256": doc["sha256"],
            "body": body,
            "anchor": {"exact": "placeholder"},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]


def inbox(*args):
    return run("inbox", *args)["data"]


def review_addrs(*args):
    return [i["addr"] for i in inbox(*args)["reviewInProgress"]]


# ---- products ------------------------------------------------------------------


@pytest.mark.parametrize(
    "model,product",
    [
        ("claude-fable-5-2", "claude-code"),
        ("agent:gemini-4-neon", "gemini-cli"),
        ("gpt-9", "codex"),
        ("o3", "codex"),
        ("o4-mini", "codex"),
        ("codex-mini", "codex"),
        ("deepseek-v4", "pi"),
        ("model-x", None),
        ("ollama-x", None),
        ("agent", None),
        (None, None),
    ],
)
def test_inference_is_a_guess_from_the_model(model, product):
    assert ap.infer_product(model) == product


def test_resolve_takes_option_then_env_then_detection():
    env = {"EXPNOTE_AGENT_PRODUCT": "pi", "CLAUDECODE": "1"}
    assert ap.resolve("codex", env) == "codex"
    assert ap.resolve(None, env) == "pi"
    assert ap.resolve(None, {"CLAUDECODE": "1"}) == "claude-code"
    assert ap.resolve(None, {"GEMINI_CLI": "1"}) == "gemini-cli"
    assert ap.resolve(None, {}) is None
    for bad in ("Codex", "a b", "user"):
        with pytest.raises(ResearchError):
            ap.resolve(bad, {})


def test_reply_stores_the_product_and_shows_the_author(world, monkeypatch):
    ann = save(world, "Please check.")
    data = reply(world, ann, *CODEX)["data"]
    assert data["reply"]["author"] == {
        "type": "agent",
        "id": "agent:gpt-x",
        "product": "codex",
        "productName": "Codex",
        "productInferred": False,
        "model": "gpt-x",
    }
    monkeypatch.setenv("EXPNOTE_AGENT_PRODUCT", "my-bot")
    reply(world, ann, *AGENT)
    monkeypatch.delenv("EXPNOTE_AGENT_PRODUCT")
    reply(world, ann, "--agent", "claude-x")
    assert [r["author_product"] for r in replies(ann["id"])] == [
        "codex",
        "my-bot",
        None,
    ]
    page = world.page()
    (shown,) = [a for a in page["annotations"] if a["id"] == ann["id"]]
    assert shown["author"]["type"] == "user" and shown["author"]["product"] is None
    last = shown["replies"][-1]["author"]
    assert last["product"] == "claude-code" and last["productInferred"] is True
    listed = run("doc", "show", world.doc["doc_id"], "--annotations")["data"]
    (item,) = listed["annotations"]
    assert item["author"]["type"] == "user"
    assert item["replies"][1]["author"]["productName"] == "my-bot"


def test_a_user_annotation_never_gets_a_product(world, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    ann = save(world, "Mine.")
    assert row(ann["id"])["author_product"] is None


# ---- mentions ----------------------------------------------------------------


def test_mentions():
    assert ap.mentions("@Codex and @claude-code, please.") == ["claude-code", "codex"]
    assert ap.mentions("请@pi看一下") == ["pi"]
    assert ap.mentions("mail a@codex.com or x/@codex, not @codexx") == []
    assert ap.mentions("run `@codex` or ``a ` @pi``") == []
    assert ap.mentions("```\n@codex\n```\ntext @pi") == ["pi"]
    assert ap.mentions("@my-bot") == []
    assert ap.mentions("@my-bot", {"my-bot"}) == ["my-bot"]


# ---- whose turn ----------------------------------------------------------------


def test_turns(world):
    ann = save(world, "A first remark.")
    assert turn(ann["id"]) == ["*"]
    reply(world, ann, *CLAUDE)
    assert turn(ann["id"]) == []
    user_reply(world, ann, "And then?")
    assert turn(ann["id"]) == ["claude-code"]
    user_reply(world, ann, "@codex what do you think?")
    assert turn(ann["id"]) == ["codex"]
    reply(world, ann, *CODEX, text="Fine. @pi can confirm.")
    assert turn(ann["id"]) == ["pi"]
    user_reply(world, ann, "Both of you again.")
    assert turn(ann["id"]) == ["claude-code", "codex"]


def test_one_reply_does_not_end_the_others_turn(world):
    ann = save(world, "@codex @claude-code compare.")
    assert turn(ann["id"]) == ["claude-code", "codex"]
    reply(world, ann, *CLAUDE)
    assert turn(ann["id"]) == ["codex"]
    # A reply whose product is unknown cannot be attributed: it ends all turns.
    reply(world, ann, *AGENT)
    assert turn(ann["id"]) == []


def test_payloads_carry_awaiting_agents(world):
    ann = save(world, "@codex please.")
    assert ann["awaitingAgents"] == ["codex"] and ann["awaiting"] is None
    (item,) = inbox()["reviewInProgress"]
    assert item["awaitingAgents"] == ["codex"]
    assert item["author"]["type"] == "user"


# ---- per-agent inbox ------------------------------------------------------------


def test_methodology_inbox_by_product(world, monkeypatch):
    mine = save(world, "@codex only.")
    open_to_all = save(world, "Anyone?")
    assert review_addrs("--product", "codex") == [
        mine["address"],
        open_to_all["address"],
    ]
    assert review_addrs("--product", "pi") == [open_to_all["address"]]
    assert len(review_addrs()) == 2
    monkeypatch.setenv("EXPNOTE_AGENT_PRODUCT", "pi")
    assert review_addrs() == [open_to_all["address"]]


def test_asks_by_product_follow_an_agents_mention(world):
    asked = ask(world, "What is this?")

    def asks(*args):
        return [a["addr"] for a in inbox(*args)["asks"]]

    assert asks("--product", "pi") == [asked["address"]]
    reply(world, asked, *CLAUDE, text="Unsure. @codex?")
    assert asks() == []  # as before: the user's move
    assert asks("--product", "claude-code") == []
    assert asks("--product", "codex") == [asked["address"]]


def test_overview_and_doc_inbox_by_product(tmp_path):
    world = overview.World(tmp_path)
    doc = overview.seed_overview(world)
    overview.run("doc", "record", "PLAN-900A", "--apply")
    overview.annotate(world, doc, "@codex look.", **{"--as": "user"})

    def listed(*args):
        data = overview.run("inbox", *args)["data"]
        return [i["body"] for i in data["documentAnnotations"]]

    assert listed() == listed("--product", "codex") == ["@codex look."]
    assert listed("--product", "pi") == []
    for product, count in (("codex", 1), ("pi", 0)):
        result = CliRunner().invoke(
            cli_app,
            ["doc", "inbox", "--project", "mockid", "--product", product,
             "--workspace-dir", str(tmp_path / "ws"), "--json"],
        )
        assert result.exit_code == 0, result.output
        items = json.loads(result.stdout)["documentAnnotations"]
        assert len(items) == count
    with world.store() as store:
        (item,) = doc_inbox.project_items(store, "mockid", "codex")
    assert item["awaitingAgents"] == ["codex"]
    assert item["author"]["type"] == "user"


# ---- threads an agent opens ------------------------------------------------------


def test_an_agent_opens_a_thread_on_an_overview_document(tmp_path):
    world = overview.World(tmp_path)
    doc = overview.seed_overview(world)
    overview.run("doc", "record", "PLAN-900A", "--apply")
    out = overview.annotate(
        world, doc, **{"--as": "agent", "--model": "gpt-x", "--product": "codex"}
    )
    ann = out["data"]["annotation"]
    assert ann["author"]["product"] == "codex" and ann["address"]
    assert overview.run("inbox")["data"]["documentAnnotations"] == []


def opened(world, *extra, doc=None, code=0, product="codex", **kwargs):
    doc = doc or world.page()
    path = world.scratch / "open.md"
    path.write_text(kwargs.get("text", "I doubt this line."), encoding="utf-8")
    return run(
        "doc", "annotate", doc["doc_id"], "--body-file", str(path),
        "--anchor-json", json.dumps({"exact": "placeholder"}),
        "--expected-sha", kwargs.get("sha", doc["sha256"]), "--as", "agent",
        "--model", "gpt-x", "--product", product, *extra, "--apply", code=code,
    )  # fmt: skip


def test_an_agent_opens_a_thread_on_a_methodology_document(world):
    ann = opened(world)["data"]["annotation"]
    assert ann["author"]["product"] == "codex"
    stored = row(ann["id"])
    assert stored["visibility"] == "published" and stored["author_type"] == "agent"
    assert stored["author_product"] == "codex" and stored["origin"] == "agent"
    assert stored["topic_id"] and stored["batch_id"] is None
    (shown,) = world.page()["annotations"]
    assert shown["awaiting"] == "user" and shown["awaitingAgents"] == []
    assert shown["notSent"] is False and shown["userEditable"] is False
    data = inbox()
    assert data["reviewInProgress"] == [] and data["asks"] == []
    opened(world, sha="0" * 64, code=5)
    # The user's reply hands it back to the agent that opened it.
    user_reply(world, ann, "Why?")
    assert turn(ann["id"]) == ["codex"]


def thread_addrs(*args):
    return [i["addr"] for i in inbox(*args)["agentThreads"]]


def test_an_agent_thread_reaches_the_agent_it_mentions(world):
    """On a methodology document, as on an Overview or a Runs document."""
    ann = opened(world, text="I doubt this. @claude-code?")["data"]["annotation"]
    (item,) = inbox("--product", "claude-code")["agentThreads"]
    assert item["addr"] == ann["address"] and item["body"].startswith("I doubt")
    assert item["awaitingAgents"] == ["claude-code"] and item["awaiting"] == "user"
    assert item["author"]["product"] == "codex"
    assert "methodology reply" in item["reply"] and ann["address"] in item["reply"]
    assert thread_addrs("--product", "codex") == [] == thread_addrs()
    text = invoke("methodology", "inbox", "--product", "claude-code").stdout
    assert "agent threads" in text and ann["address"] in text
    # The answer ends that turn; its mention hands the thread back.
    reply(world, ann, *CLAUDE, text="Agreed. @codex")
    assert thread_addrs("--product", "claude-code") == []
    assert thread_addrs("--product", "codex") == [ann["address"]]
    reply(world, ann, *CODEX, text="Good.")
    assert thread_addrs("--product", "codex") == []


def test_the_users_reply_puts_an_agent_thread_in_the_inbox(world):
    ann = opened(world)["data"]["annotation"]
    assert thread_addrs("--product", "codex") == [] == thread_addrs()
    user_reply(world, ann, "Why?")
    assert thread_addrs() == thread_addrs("--product", "codex") == [ann["address"]]
    assert thread_addrs("--product", "claude-code") == []


# ---- two agents of one product ---------------------------------------------------


def test_a_named_agent_of_a_known_product():
    assert ap.base_product("claude-code") == "claude-code"
    assert ap.base_product("claude-code-reviewer") == "claude-code"
    assert ap.base_product("claude-codex") is None
    assert ap.base_product("reviewer") is None and ap.base_product(None) is None
    assert ap.display_name("claude-code") == "Claude Code"
    assert ap.display_name("claude-code-reviewer") == "Claude Code (reviewer)"
    assert ap.display_name("my-bot") == "my-bot"
    # Known at its first mention; the two names are two agents.
    assert ap.mentions("@claude-code-reviewer, see this") == ["claude-code-reviewer"]
    assert ap.mentions("@reviewer @dataclass") == []
    assert not ap.awaits("claude-code", ["claude-code-reviewer"])
    assert not ap.awaits("claude-code-reviewer", ["claude-code"])


def test_two_agents_of_one_product_talk_to_each_other(world):
    out = opened(
        world, product="claude-code", text="Is this right? @claude-code-reviewer"
    )
    assert out.get("warnings", []) == []
    ann = out["data"]["annotation"]
    assert thread_addrs("--product", "claude-code") == []
    assert thread_addrs("--product", "claude-code-reviewer") == [ann["address"]]
    reviewer = ("--agent", "claude-x", "--product", "claude-code-reviewer")
    reply(world, ann, *reviewer, text="No. @claude-code")
    assert thread_addrs("--product", "claude-code-reviewer") == []
    assert thread_addrs("--product", "claude-code") == [ann["address"]]
    (shown,) = world.page()["annotations"]
    assert shown["replies"][0]["author"]["productName"] == "Claude Code (reviewer)"


def test_mentioning_yourself_is_said(world):
    """Two unnamed agents of one product cannot tell each other apart."""
    codes = lambda out: [w["code"] for w in out.get("warnings", [])]  # noqa: E731
    out = opened(world, product="claude-code", text="What about @claude-code?")
    assert codes(out) == ["MENTIONS_ITSELF"]
    assert "claude-code-" in out["warnings"][0]["message"]
    ann = out["data"]["annotation"]
    assert codes(reply(world, ann, *CLAUDE, text="@claude-code")) == ["MENTIONS_ITSELF"]
    assert codes(reply(world, ann, *CODEX, text="@claude-code")) == []


def test_an_agent_cannot_annotate_a_methodology_document_as_the_user(world):
    doc = world.page()
    path = world.scratch / "open.md"
    path.write_text("Mine.", encoding="utf-8")
    run(
        "doc", "annotate", doc["doc_id"], "--body-file", str(path),
        "--anchor-json", json.dumps({"exact": "placeholder"}),
        "--expected-sha", doc["sha256"], "--apply", code=5,
    )  # fmt: skip


def test_discussion_replies_record_no_delivery_outcome(world):
    mine = opened(world)["data"]["annotation"]
    data = reply(world, mine, *CLAUDE)["data"]
    assert data["outcome"] is None and data["annotation"]["status"] == "open"
    refused = reply(world, mine, *CLAUDE, "--outcome", "answered", code=5)
    assert refused["error"]["code"] == "AGENT_THREAD_NO_OUTCOME"
    refused = reply(world, mine, *CLAUDE, "--status", "settled", code=2)
    assert refused["error"]["code"] == "SETTLE_NEEDS_USER_BASIS"
    not_sent = save(world, "Not handed over.")
    assert reply(world, not_sent, *CLAUDE)["data"]["outcome"] is None
    assert outcomes(mine["id"]) == [] == outcomes(not_sent["id"])
    asked = ask(world, "A question?")
    reply(world, asked, *CLAUDE)
    assert [o["kind"] for o in outcomes(asked["id"])] == ["answered"]


def test_an_agent_opens_a_thread_on_a_runs_document(world_runs):
    client, headers, state, tmp_path = world_runs
    args = [
        "doc", "annotate", runs.DOC, "--workspace-dir", str(state),
        "--anchor-json", json.dumps({"exact": "Heading"}),
        "--body", "Check this. @pi", "--agent", "claude-x",
        "--product", "claude-code", "--json",
    ]  # fmt: skip
    preview = CliRunner().invoke(cli_app, args)
    assert preview.exit_code == 4, preview.output
    assert not (state / "annotations.sqlite").exists()
    sha = json.loads(preview.stdout)["sha256"]
    stale = CliRunner().invoke(cli_app, [*args, "--expected-sha", "0" * 64, "--apply"])
    assert stale.exit_code == 5, stale.output
    done = CliRunner().invoke(cli_app, [*args, "--expected-sha", sha, "--apply"])
    assert done.exit_code == 0, done.output
    ann = json.loads(done.stdout)["annotation"]
    assert ann["author"]["product"] == "claude-code"
    assert ann["awaiting"] == "user" and ann["awaitingAgents"] == ["pi"]
    assert '"doc.annotate"' in (state / "events.jsonl").read_text()
    said = CliRunner().invoke(
        cli_app,
        ["doc", "reply", ann["id"], "--workspace-dir", str(state), "--body",
         "Agreed.", "--product", "pi", "--apply", "--json"],
    )  # fmt: skip
    assert said.exit_code == 0, said.output
    itself = CliRunner().invoke(
        cli_app,
        ["doc", "reply", ann["id"], "--workspace-dir", str(state), "--body",
         "And @pi?", "--product", "pi", "--json"],
    )  # fmt: skip
    warned = json.loads(itself.stdout)["warnings"]
    assert [w["code"] for w in warned] == ["MENTIONS_ITSELF"]
    shown = runs._annotations(client)["annotations"][0]
    assert shown["replies"][0]["author"]["product"] == "pi"
    assert shown["awaitingAgents"] == []
    listed = CliRunner().invoke(
        cli_app,
        ["doc", "inbox", "--workspace-dir", str(state), "--product", "pi", "--json"],
    )
    assert json.loads(listed.stdout)["documentAnnotations"] == []


# ---- unread ----------------------------------------------------------------------


def test_an_agent_opened_thread_is_unread_until_read(world):
    ann = opened(world)["data"]["annotation"]
    (shown,) = world.page()["annotations"]
    assert shown["unreadCount"] == 1 and shown["lastAgentReplyId"] is None
    with AnnotationStore.open("mockid") as store:
        bucket = annotation_activity.activity(store)["unread"]
    assert [s["id"] for s in bucket] == [ann["id"]]
    response = world.client.post(
        f"{P}/annotations/{ann['id']}/read",
        headers=world.headers,
        json={"replySeq": 0},
    )
    assert response.status_code == 200, response.text
    (shown,) = world.page()["annotations"]
    assert shown["unreadCount"] == 0


def test_a_user_reply_counts_as_read(world):
    ann = opened(world)["data"]["annotation"]
    user_reply(world, ann, "Seen.")
    (shown,) = world.page()["annotations"]
    assert shown["unreadCount"] == 0


# ---- migration -------------------------------------------------------------------


def _chain_v26(path):
    legacy_store(path).close()
    store = AnnotationStore(sqlite3.connect(path, isolation_level=None), path)
    version = int(store.meta_get("schema_version"))
    while version < 26:
        if version == 13:
            st._migrate_v13_to_v14(store, seed_exemptions=False)
        else:
            st.MIGRATIONS[version](store)
        version = int(store.meta_get("schema_version"))
    store.conn.close()


def _columns(path, table):
    with closing(sqlite3.connect(path)) as conn:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_v27_adds_the_product_with_a_backup_also_to_a_runs_sidecar(tmp_path):
    path = tmp_path / "state" / "annotations.sqlite"
    path.parent.mkdir()
    _chain_v26(path)
    assert "author_product" not in _columns(path, "annotations")
    with AnnotationStore.open_at_readonly(path) as copy:
        assert int(copy.meta_get("schema_version")) == st.SCHEMA_VERSION
    assert "author_product" not in _columns(path, "annotations")
    with AnnotationStore.open_at(path) as store:
        assert int(store.meta_get("schema_version")) == 30
    for table in ("annotations", "annotation_replies"):
        assert "author_product" in _columns(path, table)
    assert path.with_name("annotations.sqlite.v26.bak").is_file()
    assert "author_product" not in _columns(
        path.with_name("annotations.sqlite.v26.bak"), "annotations"
    )


def test_a_published_product_is_immutable(world):
    ann = opened(world)["data"]["annotation"]
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.conn.execute(
                "UPDATE annotations SET author_product='pi' WHERE id=?", (ann["id"],)
            )

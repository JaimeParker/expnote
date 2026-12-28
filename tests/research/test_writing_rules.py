"""The user's writing rules: none at first, written only on the page, given to
agents by `new`, `methodology inbox` and `project brief`, and apart from the
working agreements. All content is invented placeholder text."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from writekit import invoke, registered_vault

from expnote.research import annotation_store as st
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.web_routes import create_research_app

TOPIC = "20261208_placeholder"
PROJECT = "/api/research/projects/mockid"
RULE = "State the conclusion first."


class World:
    def __init__(self, tmp_path):
        registered_vault(tmp_path)
        self.tmp = tmp_path
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.headers = {"X-Expnote-Token": app.state.research.write_token}

    def rules(self):
        response = self.client.get(f"{PROJECT}/writing-rules")
        assert response.status_code == 200, response.text
        return response.json()["data"]["rules"]

    def post(self, path="", code=200, headers=None, **body):
        response = self.client.post(
            f"{PROJECT}/writing-rules{path}",
            headers=self.headers if headers is None else headers,
            json=body,
        )
        assert response.status_code == code, response.text
        return response.json()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def cli(*args, code=0):
    result = invoke(*args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)["data"]


def given():
    """The rules as each of the three commands gives them."""
    new = cli("new", "plan", "--id", "PLAN-77", "--title", "Placeholder", code=4)
    return (
        new["writing"]["rules"],
        cli("methodology", "inbox")["writingRules"],
        cli("project", "brief")["methodology"]["writingRules"],
    )


def test_a_project_starts_with_no_rule_and_agreements_are_not_rules(world):
    assert world.rules() == []
    cli("methodology", "topic", "new", TOPIC, "--title", "Placeholder", "--apply")
    with AnnotationStore.open("mockid") as store:
        ms.propose_agreement(
            store,
            text="A placeholder working agreement.",
            by=ms.quoted("Placeholder words.", relayed_by="agent:model-x"),
        )
        assert [a["in_force"] for a in ms.agreements(store)] == [True]
    assert world.rules() == []
    assert given() == ([], [], [])


def test_the_user_adds_edits_and_removes_a_rule_and_agents_get_it(world):
    (rule,) = world.post(text=f"  {RULE} ")["data"]["rules"]
    assert (rule["text"], rule["source"], rule["version"]) == (RULE, "", 1)
    assert given() == ([RULE], [RULE], [RULE])
    text = invoke("methodology", "inbox").output
    assert RULE in text
    with AnnotationStore.open_for_preview("mockid") as store:
        assert ms.agreements(store) == []

    path = f"/{rule['id']}"
    (edited,) = world.post(path, text="Conclusion first.", version=1)["data"]["rules"]
    assert (edited["text"], edited["version"]) == ("Conclusion first.", 2)
    # A page that shows the older text neither overwrites nor removes the newer.
    for stale in (path, f"{path}/remove"):
        refused = world.post(stale, code=409, text="Other.", version=1)
        assert refused["error"]["code"] == "CAS_MISMATCH"
    assert world.post(f"{path}/remove", version=2)["data"]["rules"] == []
    assert given() == ([], [], [])
    # What was removed stays in the store's history.
    with AnnotationStore.open_for_preview("mockid") as store:
        events = store.conn.execute(
            "SELECT action, actor FROM annotation_events "
            "WHERE entity_type='writing_rule' ORDER BY seq"
        )
        assert [tuple(e) for e in events] == [
            ("add", "gui"), ("edit", "gui"), ("remove", "gui"),
        ]


def test_a_rule_needs_words_a_token_and_a_known_id(world):
    world.post(text="  ", code=422)
    world.post(code=422)
    world.post("/9", text=RULE, version=1, code=422)
    world.post("/9", text=RULE, code=422)
    assert world.client.post(
        f"{PROJECT}/writing-rules", json={"text": RULE}
    ).status_code == 403
    assert world.rules() == []


def test_a_rule_made_from_an_annotation_keeps_its_address(world):
    cli("methodology", "topic", "new", TOPIC, "--title", "Placeholder", "--apply")
    draft = world.tmp / "draft.md"
    draft.write_text(
        "# Placeholder\n\n> - Model: model-x\n> - Dispatcher: main\n"
        "> - Date: 2026-12-08\n> - Status: draft\n\n## Part\n\nPlaceholder body.\n",
        encoding="utf-8",
    )
    cli(
        "methodology", "doc", "new", "--topic", TOPIC, "--kind", "report", "--slug",
        "alpha", "--title", "Placeholder", "--from", str(draft), "--agent", "model-x",
        "--apply",
    )  # fmt: skip
    with AnnotationStore.open("mockid") as store:
        doc = store.rows("discussion_docs")[0]
        with store.transaction():
            ident = store.add_annotation(
                doc["doc_id"], expected_version=doc["current_sha256"],
                body="Conclusion first here.", anchor={"exact": "Placeholder body."},
            )["id"]  # fmt: skip
    (rule,) = world.post(text=RULE, annotation=ident)["data"]["rules"]
    assert rule["source"].startswith(f"{doc['doc_id']}/ANN-")
    world.post(text=RULE, annotation="ANN-9999", code=422)


def test_the_export_bundle_carries_the_rules(world):
    world.post(text=RULE)
    bundle = world.tmp / "bundle"
    cli("methodology", "export", "--dest", str(bundle), "--apply")
    assert invoke("project", "init", "mock-second", "--apply", "--json").exit_code == 0
    cli(
        "methodology", "restore-export", str(bundle), "--project", "mock-second",
        "--apply",
    )  # fmt: skip
    data = world.client.get("/api/research/projects/mock-second/writing-rules").json()
    assert [r["text"] for r in data["data"]["rules"]] == [RULE]


def test_a_v30_store_migrates_to_no_rules(world):
    cli("methodology", "topic", "new", TOPIC, "--title", "Placeholder", "--apply")
    path = store_path("mockid")
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE writing_rules")
    conn.execute("UPDATE meta SET value='30' WHERE key='schema_version'")
    conn.commit()
    conn.close()
    # Reading works on a copy and leaves the file as it was.
    assert world.rules() == []
    assert sqlite3.connect(path).execute(
        "SELECT value FROM meta WHERE key='schema_version'"
    ).fetchone() == ("30",)
    world.post(text=RULE)
    assert path.with_name(f"{path.name}.v30.bak").is_file()
    with AnnotationStore.open_for_preview("mockid") as store:
        assert store.meta_get("schema_version") == str(st.SCHEMA_VERSION)
        assert len(store.rows("discussion_topics")) == 1

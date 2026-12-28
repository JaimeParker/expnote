"""A topic holds main documents and their supplements, nothing else: one stored kind,
any number of main documents in a round, older stores and backups moved over. All
content is invented placeholder text."""

import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from old_schema import as_v30
from writekit import invoke, registered_vault

from expnote.research import discuss_cli
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.web_routes import create_research_app

TOPIC = "20261208_placeholder"
PROJECT = "/api/research/projects/mockid"


def cli(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


class World:
    def __init__(self, tmp_path):
        self.vault = registered_vault(tmp_path)
        self.tmp = tmp_path
        cli("topic", "new", TOPIC, "--title", "Placeholder", "--apply")
        cli("round", "open", "--topic", TOPIC, "--mode", "documents", "--apply")
        app = create_research_app()
        self.client = TestClient(app, base_url="http://127.0.0.1:8812")
        self.headers = {"X-Expnote-Token": app.state.research.write_token}

    def file(self, name):
        path = self.tmp / f"{name}.md"
        path.write_text(
            f"# {name.title()}\n\n> - Model: model-x\n> - Dispatcher: main\n"
            f"> - Date: 2026-12-08\n> - Status: draft\n\n## Part\n\nBody {name}.\n",
            encoding="utf-8",
        )
        return str(path)

    def new(self, slug, *extra):
        return cli(
            "doc", "new", "--topic", TOPIC, "--slug", slug, "--title", slug.title(),
            "--from", self.file(slug), *extra, "--agent", "model-x", "--apply",
        )  # fmt: skip

    def topic(self):
        response = self.client.get(f"{PROJECT}/discussions/topics/{TOPIC}")
        assert response.status_code == 200, response.text
        return response.json()["data"]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def close_round():
    cli("round", "close", "--topic", TOPIC, "--quote", "Close it.", "--agent",
        "model-x", "--apply")  # fmt: skip


def docs():
    with AnnotationStore.open_for_preview("mockid") as store:
        return {d["doc_id"]: d for d in store.rows("discussion_docs")}


def test_a_round_holds_several_main_documents_with_their_supplements(world):
    world.new("alpha", "--supplement", world.file("check"))
    made = world.new("beta")
    assert made["warnings"] == []  # no outline is demanded, no kind asked for
    stored = docs()
    assert {d["doc_kind"] for d in stored.values()} == {"document"}
    assert {d["round_no"] for d in stored.values()} == {1}
    assert [d["file_key"].split(f"{TOPIC}/")[1] for d in stored.values()] == [
        "01_alpha.md", "supplements/02_check.md", "03_beta.md",
    ]  # fmt: skip
    roles = {d["doc_id"]: d["role"] for d in world.topic()["docs"]}
    main = [i for i in stored if "-S" not in i]
    assert roles == {main[0]: "main", f"{main[0]}-S01": "supplement", main[1]: "main"}
    listed = json.dumps(cli("round", "list", "--topic", TOPIC)["data"])
    assert listed.count('"kind": "main"') == 2
    assert listed.count('"kind": "supplement"') == 1


def test_the_old_kind_option_is_ignored_with_a_warning(world):
    made = world.new("alpha", "--kind", "report")
    assert [w["code"] for w in made["warnings"]] == ["DOC_KIND_RETIRED"]
    assert made["data"]["document"]["doc_kind"] == "document"
    assert made["data"]["document"]["file_key"].endswith(f"{TOPIC}/01_alpha.md")


def test_a_correction_note_goes_on_a_supplement_not_on_a_main_document(world):
    main = world.new("alpha", "--supplement", world.file("check"))["data"]
    note = world.tmp / "note.md"
    note.write_text("Correction.\n", encoding="utf-8")
    append = ("--append", str(note), "--topic", TOPIC, "--new-version", "--apply")
    refused = cli("publish", "01_alpha.md", *append, code=5)
    assert "main document" in refused["error"]["message"]
    cli("publish", "supplements/02_check.md", *append)
    cli("publish", "01_alpha.md", *append, "--allow-append")
    child = docs()[f"{main['document']['doc_id']}-S01"]
    assert child["current_version_seq"] == 2


def test_promote_copies_the_main_documents_the_user_chose(world, monkeypatch):
    world.new("alpha", "--supplement", world.file("check"))
    beta = world.new("beta")["data"]["document"]["doc_id"]
    close_round()
    plan = ("promote", "--round", "1", "--topic", TOPIC)

    def names(result):
        return [
            f["target"].rsplit("/", 1)[1]
            for f in result["data"]["files"]
            if TOPIC in f["target"]
        ]

    several = cli(*plan, code=2)["error"]
    assert beta in several["remediation"] and "-S01" not in several["remediation"]
    assert names(cli(*plan, "--doc", beta, code=4)) == ["03_beta.md"]
    # A supplement is not promoted on its own.
    alpha = next(i for i in docs() if i.endswith("-S01"))
    cli(*plan, "--doc", alpha, code=3)
    route = f"{PROJECT}/discussions/topics/{TOPIC}/rounds/1/promote"
    for bad, code in (([], 422), ("x", 422), ([alpha], 422)):
        response = world.client.post(route, headers=world.headers, json={"docs": bad})
        assert response.status_code == code, response.text
    done = world.client.post(route, headers=world.headers, json={"docs": [beta]})
    assert done.status_code == 200, done.text
    copied = {p.name for p in world.tmp.rglob("discussions-settled/*/*.md")}
    assert copied == {"03_beta.md"}
    # The command itself stays the user's: not from a pipe.
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: False)
    assert cli(*plan, "--apply", code=5)["error"]["code"] == "PROMOTE_USER_ONLY"


def schema(path):
    with closing(sqlite3.connect(path)) as conn:
        return {
            r[0]: " ".join(r[1].replace('"', "").split())
            for r in conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL"
            )
        }


def test_a_v30_store_keeps_every_document_under_the_one_kind(world):
    alpha = world.new("alpha", "--supplement", world.file("check"))["data"]
    alpha = alpha["document"]["doc_id"]
    beta = world.new("beta")["data"]["document"]["doc_id"]
    path = store_path("mockid")
    before, shape = docs(), schema(path)
    kinds = {alpha: "summary", f"{alpha}-S01": "report", beta: "note"}
    as_v30(path, kinds)
    assert {i: d["doc_kind"] for i, d in docs().items()} == kinds
    # Pages and commands read the old store as it is, without writing to it.
    roles = {d["doc_id"]: d["role"] for d in world.topic()["docs"]}
    assert roles == {alpha: "main", f"{alpha}-S01": "supplement", beta: "main"}
    with AnnotationStore.open("mockid") as store:
        assert store.migrated
        event = store.conn.execute(
            "SELECT before FROM annotation_events WHERE action='migrate' "
            "ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        assert json.loads(event[0])["doc_kinds"] == kinds
        assert store.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
    assert docs() == before
    assert schema(path) == shape  # the shape a new store has, triggers included
    assert path.with_name(f"{path.name}.v30.bak").is_file()
    with AnnotationStore.open("mockid") as store:
        assert not store.migrated


def test_a_bundle_from_before_v31_restores(world):
    from expnote.research import annotation_export

    world.new("alpha")
    row = next(iter(docs().values()))
    with AnnotationStore.memory() as store, store.transaction():
        store.create_round(TOPIC, title="Placeholder")
        annotation_export._insert_row(
            store, "discussion_docs", {**row, "doc_kind": "summary"}
        )
        assert store.rows("discussion_docs")[0]["doc_kind"] == "document"

"""Rig store, `rig` CLI, `--rig` on `run add|update`, `/api/rigs` (contract 5, 7.3)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app
from expnote.db import paths_for
from expnote.rigs import store
from expnote.web import create_app

runner = CliRunner()
CONTENT = {"platform": {"name": "mock-arm", "serial": "SN0"}, "safety": "estop"}


def cli(*args, ok: bool = True):
    result = runner.invoke(app, [str(a) for a in args])
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


def cli_json(*args):
    return json.loads(cli(*args, "--json").stdout)


def events(state: Path, kind: str | None = None) -> list[dict]:
    lines = (state / "events.jsonl").read_text().splitlines()
    found = [json.loads(line) for line in lines]
    return [e for e in found if kind is None or e["type"] == kind]


@pytest.fixture
def ws(tmp_path):
    state = tmp_path / ".expnote"
    cli("init", "--workspace-dir", state, "--obsidian-root", tmp_path,
        "--notes-dir", "Notes")  # fmt: skip
    cli("collection", "add", "--workspace-dir", state, "--collection-id", "m",
        "--title", "M")  # fmt: skip
    cli("topic", "add", "MlTopic", "--workspace-dir", state, "--collection-id", "m")
    cli("topic", "add", "RobotTopic", "--workspace-dir", state, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    return tmp_path, state


def add_rig(state, rig_id="rig-a", content=CONTENT, *extra):
    return cli_json(
        "rig", "add", rig_id, "--title", "Arm A", "--summary", "mock rig",
        "--content-json", json.dumps(content), "--note", "first", *extra,
        "--workspace-dir", state,
    )  # fmt: skip


# ---- store -------------------------------------------------------------------


def test_canonical_json_and_hash_are_stable():
    a = {"b": [1, {"y": 2, "x": "é"}], "a": 1}
    b = {"a": 1, "b": [1, {"x": "é", "y": 2}]}
    text = '{"a":1,"b":[1,{"x":"é","y":2}]}'
    assert store.canonical_json(a) == store.canonical_json(b) == text
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert store.content_hash(a) == store.content_hash(b) == f"sha256:{digest}"


@pytest.mark.parametrize("bad", ["", "Rig", "-a", "a b", "a/b", "x" * 65, "é"])
def test_bad_rig_ids_are_rejected(bad):
    with pytest.raises(store.RigError):
        store.check_rig_id(bad)


@pytest.mark.parametrize("good", ["a", "rig-a", "arm.v2_x", "0a", "x" * 64])
def test_good_rig_ids(good):
    assert store.check_rig_id(good) == good


def test_content_must_be_a_small_json_object():
    for bad in ([], "x", 3, None):
        with pytest.raises(store.RigError):
            store.check_content(bad)
    with pytest.raises(store.RigError):
        store.check_content({"x": float("nan")})
    with pytest.raises(store.RigError):
        store.check_content({"x": "a" * store.MAX_CONTENT_BYTES})
    with pytest.raises(store.RigError):
        store.parse_content("{nope")
    assert store.check_content({"x": "é" * 1000})


def test_parse_ref():
    assert store.parse_ref("rig-a") == ("rig-a", None)
    assert store.parse_ref("rig-a@3") == ("rig-a", 3)
    for bad in ("rig-a@", "rig-a@0", "rig-a@x", "Rig@1", "rig-a@1@2"):
        with pytest.raises(store.RigError):
            store.parse_ref(bad)


# ---- CLI ---------------------------------------------------------------------


def test_add_creates_revision_one_and_writes_an_event(ws):
    _, state = ws
    out = add_rig(state)
    assert out["rev"] == out["current_rev"] == 1
    assert out["content"] == CONTENT
    assert out["content_hash"] == store.content_hash(CONTENT)
    assert out["deleted_at"] is None and out["note"] == "first"
    [event] = events(state, "rig.add")
    payload = event["payload"]
    for key in ("id", "title", "summary", "created_at", "updated_at", "deleted_at",
                "rev", "content_hash", "note", "content"):  # fmt: skip
        assert payload[key] == out[key]
    assert "current_rev" not in payload


def test_add_from_file_and_errors(ws, tmp_path):
    _, state = ws
    path = tmp_path / "rig.json"
    path.write_text(json.dumps(CONTENT))
    out = cli_json("rig", "add", "rig-f", "--title", "F", "--content-file", path,
                   "--workspace-dir", state)  # fmt: skip
    assert out["content"] == CONTENT
    base = ["rig", "add", "rig-b", "--title", "B", "--workspace-dir", state]
    assert cli(*base, ok=False).exit_code == 2  # no content
    assert cli(*base, "--content-json", "[]", ok=False).exit_code == 2
    assert cli(*base, "--content-json", "{bad", ok=False).exit_code == 2
    both = [*base, "--content-json", "{}", "--content-file", path]
    assert cli(*both, ok=False).exit_code == 2
    missing = [*base, "--content-file", tmp_path / "nope.json"]
    assert cli(*missing, ok=False).exit_code == 2
    dup = ["rig", "add", "rig-f", "--title", "F", "--content-json", "{}",
           "--workspace-dir", state]  # fmt: skip
    assert cli(*dup, ok=False).exit_code == 2
    assert len(events(state, "rig.add")) == 1


def test_revise_creates_immutable_revisions(ws):
    _, state = ws
    first = add_rig(state)
    new = {**CONTENT, "safety": "light curtain"}
    second = cli_json("rig", "revise", "rig-a", "--content-json", json.dumps(new),
                      "--note", "recalibrated", "--workspace-dir", state)  # fmt: skip
    assert second["changed"] is True and second["rev"] == second["current_rev"] == 2
    assert second["note"] == "recalibrated"
    old = cli_json("rig", "show", "rig-a", "--rev", 1, "--workspace-dir", state)
    assert old["content"] == CONTENT and old["content_hash"] == first["content_hash"]
    assert old["current_rev"] == 2
    current = cli_json("rig", "show", "rig-a", "--workspace-dir", state)
    assert current["rev"] == 2 and current["content"] == new
    assert current["updated_at"] >= first["updated_at"]
    [event] = events(state, "rig.revise")
    assert event["payload"]["rev"] == 2 and event["payload"]["content"] == new


def test_revise_with_same_hash_is_a_noop(ws):
    _, state = ws
    add_rig(state)
    shuffled = json.dumps(
        {"safety": "estop", "platform": {"serial": "SN0", "name": "mock-arm"}}
    )
    out = cli_json("rig", "revise", "rig-a", "--content-json", shuffled,
                   "--note", "ignored", "--workspace-dir", state)  # fmt: skip
    assert out["changed"] is False and out["rev"] == out["current_rev"] == 1
    assert out["note"] == "first"
    same_set = cli_json("rig", "revise", "rig-a", "--set", 'safety="estop"',
                        "--workspace-dir", state)  # fmt: skip
    assert same_set["changed"] is False
    assert events(state, "rig.revise") == []
    history = cli_json("rig", "history", "rig-a", "--workspace-dir", state)
    assert [row["rev"] for row in history] == [1]


def test_revise_set_replaces_top_level_keys(ws):
    _, state = ws
    add_rig(state)
    out = cli_json("rig", "revise", "rig-a", "--set", 'safety="x"',
                   "--set", 'calibration=[{"name":"cam","date":"2026-01-02"}]',
                   "--workspace-dir", state)  # fmt: skip
    assert out["content"]["platform"] == CONTENT["platform"]
    assert out["content"]["safety"] == "x"
    assert out["content"]["calibration"][0]["name"] == "cam"
    base = ["rig", "revise", "rig-a", "--workspace-dir", state]
    assert cli(*base, "--set", "nojson", ok=False).exit_code == 2
    assert cli(*base, "--set", "k=notjson", ok=False).exit_code == 2
    assert cli(*base, ok=False).exit_code == 2
    mixed = [*base, "--set", "k=1", "--content-json", "{}"]
    assert cli(*mixed, ok=False).exit_code == 2
    assert cli("rig", "revise", "nope", "--set", "k=1", "--workspace-dir", state,
               ok=False).exit_code == 2  # fmt: skip


def test_history_diff_and_list(ws):
    _, state = ws
    add_rig(state)
    add_rig(state, "rig-b", {"platform": {"name": "b"}})
    cli("rig", "revise", "rig-a", "--workspace-dir", state, "--note", "n2",
        "--content-json", json.dumps({"platform": {"name": "mock-arm", "serial": "SN1"},
                                      "sensors": [{"id": "cam"}]}))  # fmt: skip
    history = cli_json("rig", "history", "rig-a", "--workspace-dir", state)
    assert [(r["rev"], r["note"]) for r in history] == [(1, "first"), (2, "n2")]
    assert history == cli_json("rig", "revisions", "rig-a", "--workspace-dir", state)
    diff = cli_json("rig", "diff", "rig-a", "--from", 1, "--to", 2,
                    "--workspace-dir", state)  # fmt: skip
    assert [(c["key"], c["change"]) for c in diff["changes"]] == [
        ("platform", "changed"), ("safety", "removed"), ("sensors", "added"),
    ]  # fmt: skip
    assert diff["changes"][1]["from"] == "estop"
    assert diff["changes"][2]["to"] == [{"id": "cam"}]
    text = cli("rig", "diff", "rig-a", "--from", 1, "--to", 2, "--workspace-dir", state)
    assert "~ platform" in text.stdout and "- safety" in text.stdout
    rows = cli_json("rig", "list", "--workspace-dir", state)
    assert [(r["id"], r["current_rev"]) for r in rows] == [("rig-a", 2), ("rig-b", 1)]
    assert set(rows[0]) == {"id", "title", "summary", "current_rev", "updated_at",
                            "deleted_at"}  # fmt: skip
    again = cli("rig", "list", "--json", "--workspace-dir", state).stdout
    assert again == cli("rig", "list", "--json", "--workspace-dir", state).stdout
    assert json.loads(again) == rows
    assert cli("rig", "show", "rig-a", "--rev", 9, "--workspace-dir", state,
               ok=False).exit_code == 2  # fmt: skip
    assert cli("rig", "show", "nope", "--workspace-dir", state, ok=False).exit_code == 2


def test_soft_delete_hides_the_rig_but_keeps_revisions_readable(ws):
    _, state = ws
    add_rig(state)
    cli("rig", "revise", "rig-a", "--set", "safety=1", "--workspace-dir", state)
    out = cli_json("rig", "delete", "rig-a", "--workspace-dir", state)
    assert out["deleted_at"] and out["rev"] == 2
    [event] = events(state, "rig.delete")
    assert event["payload"]["id"] == "rig-a" and event["payload"]["deleted_at"]
    assert cli_json("rig", "list", "--workspace-dir", state) == []
    for rev in (1, 2):
        shown = cli_json("rig", "show", "rig-a", "--rev", rev, "--workspace-dir", state)
        assert shown["rev"] == rev and shown["deleted_at"]
    assert len(cli_json("rig", "history", "rig-a", "--workspace-dir", state)) == 2
    again = cli("rig", "delete", "rig-a", "--workspace-dir", state, ok=False)
    assert again.exit_code == 2
    revise = ["rig", "revise", "rig-a", "--set", "k=1", "--workspace-dir", state]
    assert cli(*revise, ok=False).exit_code == 2
    readd = ["rig", "add", "rig-a", "--title", "T", "--content-json", "{}",
             "--workspace-dir", state]  # fmt: skip
    assert cli(*readd, ok=False).exit_code == 2  # an id is never reused
    conn = sqlite3.connect(paths_for(Path(state).parent, state).db_path)
    assert conn.execute("SELECT COUNT(*) FROM rig_revisions").fetchone()[0] == 2


def test_rig_commands_work_on_a_database_without_rig_tables(ws):
    root, state = ws
    conn = sqlite3.connect(paths_for(root, state).db_path)
    conn.execute("DROP TABLE rig_revisions")
    conn.execute("DROP TABLE rigs")
    conn.commit()
    conn.close()
    assert cli_json("rig", "list", "--workspace-dir", state) == []
    shown = cli("rig", "show", "rig-a", "--workspace-dir", state, ok=False)
    assert shown.exit_code == 2
    client = TestClient(create_app(root, state))
    assert client.get("/api/rigs").json() == []
    assert client.get("/api/rigs/rig-a").status_code == 404


# ---- --rig on run add|update ---------------------------------------------------


def test_run_add_rig_pins_the_current_revision(ws):
    _, state = ws
    add_rig(state)
    cli("rig", "revise", "rig-a", "--set", "safety=2", "--workspace-dir", state)
    run = cli_json("run", "add", "--run-id", "r1", "--topic", "RobotTopic",
                   "--collection-id", "m", "--rig", "rig-a",
                   "--workspace-dir", state)  # fmt: skip
    assert run["metadata"]["robotics.rig"] == {"id": "rig-a", "rev": 2}
    by_id = cli_json("run", "add", "--run-id", "r2", "--topic", "RobotTopic",
                     "--collection-id", "m", "--rig", "rig-a@1", "--meta", "k=v",
                     "--workspace-dir", state)  # fmt: skip
    assert by_id["metadata"] == {"k": "v", "robotics.rig": {"id": "rig-a", "rev": 1}}
    alias = cli_json("run", "create", "--run-id", "r3", "--topic", "RobotTopic",
                     "--collection-id", "m", "--rig", "rig-a@2",
                     "--workspace-dir", state)  # fmt: skip
    assert alias["metadata"]["robotics.rig"]["rev"] == 2


def test_run_update_rig_repins(ws):
    _, state = ws
    add_rig(state)
    cli("run", "add", "--run-id", "r1", "--topic", "RobotTopic", "--collection-id", "m",
        "--rig", "rig-a@1", "--workspace-dir", state)  # fmt: skip
    cli("rig", "revise", "rig-a", "--set", "safety=2", "--workspace-dir", state)
    out = cli_json("run", "update", "r1", "--rig", "rig-a", "--workspace-dir", state)
    assert out["metadata"]["robotics.rig"] == {"id": "rig-a", "rev": 2}
    shown = cli_json("run", "show", "r1", "--workspace-dir", state)
    assert shown["metadata"]["robotics.rig"] == {"id": "rig-a", "rev": 2}


def test_run_rig_errors_are_exit_2_and_write_nothing(ws):
    _, state = ws
    add_rig(state)
    base = ["run", "add", "--collection-id", "m", "--workspace-dir", state, "--run-id"]
    # a template without a ref-rig field
    no_field = cli(*base, "r1", "--topic", "MlTopic", "--rig", "rig-a", ok=False)
    assert no_field.exit_code == 2 and "ref-rig" in no_field.output
    # unknown rig, unknown revision, bad syntax
    for ref in ("nope", "rig-a@9", "rig-a@x", "Rig"):
        bad = cli(*base, "r1", "--topic", "RobotTopic", "--rig", ref, ok=False)
        assert bad.exit_code == 2, ref
    cli("rig", "delete", "rig-a", "--workspace-dir", state)
    gone = cli(*base, "r1", "--topic", "RobotTopic", "--rig", "rig-a", ok=False)
    assert gone.exit_code == 2 and "deleted" in gone.output
    assert cli("run", "update", "nope", "--rig", "rig-a", "--workspace-dir", state,
               ok=False).exit_code == 2  # fmt: skip
    assert cli_json("run", "list", "--workspace-dir", state) == []
    assert events(state, "run.add") == []


def test_run_without_rig_is_unchanged(ws):
    _, state = ws
    run = cli_json("run", "add", "--run-id", "r1", "--topic", "MlTopic",
                   "--collection-id", "m", "--meta", "seed=1",
                   "--workspace-dir", state)  # fmt: skip
    assert run["metadata"] == {"seed": "1"}


# ---- web ---------------------------------------------------------------------


def test_rig_routes_match_the_contract(ws):
    root, state = ws
    add_rig(state)
    cli("rig", "revise", "rig-a", "--set", "safety=2", "--note", "n2",
        "--workspace-dir", state)  # fmt: skip
    add_rig(state, "rig-b", {"x": 1})
    client = TestClient(create_app(root, state))
    listing = client.get("/api/rigs").json()
    assert [r["id"] for r in listing] == ["rig-a", "rig-b"]
    assert set(listing[0]) == {"id", "title", "summary", "current_rev", "updated_at",
                               "deleted_at"}  # fmt: skip
    head = client.get("/api/rigs/rig-a").json()
    assert set(head) == {
        "id", "title", "summary", "current_rev", "deleted", "revisions",
    }  # fmt: skip
    assert head["current_rev"] == 2 and head["deleted"] is False
    assert [r["rev"] for r in head["revisions"]] == [1, 2]
    assert set(head["revisions"][0]) == {"rev", "content_hash", "note", "created_at"}
    revision = client.get("/api/rigs/rig-a/revisions/1").json()
    assert set(revision) == {
        "id", "rev", "content_hash", "note", "created_at", "content",
    }  # fmt: skip
    assert revision["content"] == CONTENT and revision["rev"] == 1
    assert revision["content_hash"] == head["revisions"][0]["content_hash"]
    for url in (
        "/api/rigs/nope",
        "/api/rigs/rig-a/revisions/3",
        "/api/rigs/rig-a/revisions/0",
        "/api/rigs/nope/revisions/1",
    ):
        assert client.get(url).status_code == 404, url
    assert client.get("/api/rigs?ws=nope").status_code == 404
    assert client.post("/api/rigs").status_code in (404, 405)


def test_deleted_rig_is_hidden_from_the_list_but_resolves_by_id(ws):
    root, state = ws
    add_rig(state)
    cli("rig", "delete", "rig-a", "--workspace-dir", state)
    client = TestClient(create_app(root, state))
    assert client.get("/api/rigs").json() == []
    head = client.get("/api/rigs/rig-a").json()
    assert head["deleted"] is True and head["current_rev"] == 1
    assert client.get("/api/rigs/rig-a/revisions/1").json()["content"] == CONTENT

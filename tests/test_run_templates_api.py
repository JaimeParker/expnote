"""`GET /api/run-templates` and the additive `template_id` keys (contract 7)."""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_run_templates_cli import (
    BLOCKS,
    cli,
    install_doc_builtins,
    make_workspace,
    put_project_template,
)

from expnote.db import paths_for
from expnote.run_templates.web import media_for
from expnote.web import create_app
from expnote.workspace import config_home


@pytest.fixture(autouse=True)
def _doc_builtins(tmp_path_factory, monkeypatch):
    install_doc_builtins(tmp_path_factory.mktemp("builtin-templates"), monkeypatch)


@pytest.fixture
def ws(tmp_path):
    state = make_workspace(tmp_path)
    (state / "run-templates").mkdir()
    return state


@pytest.fixture
def web(ws):
    return TestClient(create_app(ws.parent, state_dir=ws, research=False))


def add_run(state, run_id, topic="MockTopic", *extra):
    cli("run", "add", "--workspace-dir", state, "--collection-id", "m",
        "--topic", topic, "--run-id", run_id, "--purpose", "p", *extra)  # fmt: skip


def entry(web, template_id):
    data = web.get("/api/run-templates").json()
    return next(t for t in data["templates"] if t["id"] == template_id)


def test_endpoint_matches_the_contract_shape(web, ws):
    response = web.get("/api/run-templates")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {
        "schema_version",
        "default",
        "templates",
        "field_types",
        "errors",
    }
    assert data["schema_version"] == 1 and data["default"] == "ml-rl"
    assert data["errors"] == []
    ids = [t["id"] for t in data["templates"]]
    assert ids == sorted(ids)
    assert {"ml-rl", "robotics", "robotics-policy-eval"} <= set(ids)
    ml = entry(web, "ml-rl")
    assert set(ml) == {
        "id", "version", "label", "description", "abstract", "preset", "source",
        "shadows", "extends", "topics", "problems", "resolved",
    }  # fmt: skip
    assert (ml["source"], ml["shadows"], ml["topics"], ml["problems"]) == (
        "builtin", None, 1, [],
    )  # fmt: skip
    assert ml["label"] == ["ML / RL training", "ML / RL 训练"]  # as written
    assert (
        ml["abstract"] is False and ml["description"] is None and ml["preset"] is None
    )
    resolved = ml["resolved"]
    assert set(resolved) == {
        "kind",
        "schema_version",
        "id",
        "version",
        "label",
        "description",
        "preset",
        "namespace",
        "validation",
        "labels",
        "hide",
        "statuses",
        "fields",
        "list",
        "sections",
        "benchmark",
        "projection",
        "rig",
    }  # every key of 3.1 except abstract/extends
    robotics = entry(web, "robotics")
    assert robotics["abstract"] is True and robotics["topics"] == 0
    preset = entry(web, "robotics-policy-eval")
    assert preset["extends"] == "robotics" and preset["preset"] == "policy_eval"
    assert all("use" not in s for s in preset["resolved"]["sections"])
    types = [t["id"] for t in data["field_types"]]
    assert types == sorted(types) and {"ratio", "qty", "kv", "ref-rig"} <= set(types)
    assert data["field_types"][0] == {"id": types[0]}


def test_endpoint_is_deterministic(web, ws):
    first = web.get("/api/run-templates").content
    assert web.get("/api/run-templates").content == first
    put_project_template(ws, {**BLOCKS["ml-rl"], "id": "zz"})
    put_project_template(ws, {**BLOCKS["ml-rl"], "id": "aa"})
    one = web.get("/api/run-templates").content
    assert web.get("/api/run-templates").content == one != first


def test_endpoint_reports_layers_shadows_errors_and_topic_counts(web, ws):
    user = config_home() / "run-templates"
    user.mkdir(parents=True)
    (user / "ml-rl.json").write_text(json.dumps({**BLOCKS["ml-rl"], "label": "User"}))
    put_project_template(ws, {**BLOCKS["ml-rl"], "label": "Project"})
    (ws / "run-templates" / "bad.json").write_text(
        json.dumps({**BLOCKS["ml-rl"], "id": "bad", "colour": 1})
    )
    (user / "worse.json").write_text("{")
    cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    data = web.get("/api/run-templates").json()
    ml = next(t for t in data["templates"] if t["id"] == "ml-rl")
    assert (ml["source"], ml["shadows"], ml["label"]) == ("project", "user", "Project")
    assert ml["topics"] == 1
    assert (
        next(t for t in data["templates"] if t["id"] == "robotics-policy-eval")[
            "topics"
        ]
        == 1
    )
    errors = {(e["id"], e["source"]): e["message"] for e in data["errors"]}
    assert "unknown key 'colour'" in errors[("bad", "project")]
    assert errors[("worse", "user")] == "not valid UTF-8 JSON"
    assert [e["id"] for e in data["errors"]] == sorted(e["id"] for e in data["errors"])


def test_edits_show_up_without_a_restart(web, ws):
    assert entry(web, "ml-rl")["source"] == "builtin"
    path = put_project_template(ws, {**BLOCKS["ml-rl"], "label": "Edited"})
    assert entry(web, "ml-rl")["label"] == "Edited"
    path.unlink()
    assert entry(web, "ml-rl")["source"] == "builtin"


def test_unknown_workspace_key_is_a_404(web):
    assert web.get("/api/run-templates?ws=nope").status_code == 404


def test_run_detail_has_template_id_and_no_error_by_default(web, ws):
    add_run(ws, "r1")
    data = web.get("/api/runs/r1").json()
    assert data["template_id"] == "ml-rl"
    assert "template_error" not in data and "template" not in data


def test_run_detail_names_the_topics_template(web, ws):
    cli("topic", "update", "MockTopic", "--workspace-dir", ws,
        "--template", "robotics-field-trial")  # fmt: skip
    add_run(ws, "r1")
    data = web.get("/api/runs/r1").json()
    assert data["template_id"] == "robotics-field-trial"
    assert "template_error" not in data and "template" not in data


def test_unresolvable_template_renders_as_default_and_says_so(web, ws):
    lab = put_project_template(ws, {**BLOCKS["robotics-field-trial"], "id": "lab"})
    cli("topic", "update", "MockTopic", "--workspace-dir", ws, "--template", "lab")
    add_run(ws, "r1")
    assert web.get("/api/runs/r1").json()["template_id"] == "lab"
    lab.unlink()
    data = web.get("/api/runs/r1").json()
    assert data["template_id"] == "ml-rl"
    assert data["template_error"]["requested"] == "lab"
    assert "unknown template 'lab'" in data["template_error"]["message"]
    assert set(data["template_error"]) == {"requested", "message"}


def test_abstract_template_in_the_database_is_an_error_too(web, ws):
    conn = sqlite3.connect(paths_for(ws.parent, ws).db_path)
    conn.execute("UPDATE topics SET template = 'robotics'")
    conn.commit()
    conn.close()
    add_run(ws, "r1")
    data = web.get("/api/runs/r1").json()
    assert (
        data["template_id"] == "ml-rl"
        and "abstract" in data["template_error"]["message"]
    )


def test_list_payloads_carry_template_id_and_hide_the_raw_column(web, ws):
    cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    add_run(ws, "r-plain")
    add_run(ws, "r-arm", "Arm")
    rows = {r["id"]: r for r in web.get("/api/runs").json()}
    assert rows["r-plain"]["template_id"] == "ml-rl"
    assert rows["r-arm"]["template_id"] == "robotics-policy-eval"
    assert all("template" not in r for r in rows.values())
    topics = {t["title"]: t for t in web.get("/api/collections/m/topics").json()}
    assert topics["MockTopic"]["template_id"] == "ml-rl"
    assert topics["Arm"]["template_id"] == "robotics-policy-eval"
    assert all("template" not in t for t in topics.values())
    collection = web.get("/api/collections/m").json()
    assert {t["title"]: t["template_id"] for t in collection["topics"]} == {
        "MockTopic": "ml-rl", "Arm": "robotics-policy-eval",
    }  # fmt: skip
    arm = topics["Arm"]["id"]
    by_topic = web.get(f"/api/topics/{arm}/runs").json()
    assert [r["template_id"] for r in by_topic] == ["robotics-policy-eval"]
    assert web.get("/api/runs?status=finished").json() == []


def test_patch_response_carries_template_id_and_stays_otherwise_the_same(web, ws):
    add_run(ws, "r1")
    run = web.get("/api/runs/r1").json()
    ok = web.patch(
        "/api/runs/r1", json={"result": "x", "expected_updated_at": run["updated_at"]}
    )
    assert ok.status_code == 200 and ok.json()["template_id"] == "ml-rl"
    assert web.patch("/api/runs/r1", json={"result": "y"}).status_code == 400


def benchmark(ws, runs):
    cli(
        "benchmark", "add", "--workspace-dir", ws, "--benchmark-id", "b", "--title", "B"
    )
    cli("benchmark", "algo", "add", "b", "--workspace-dir", ws, "--title", "algo")
    for index, run_id in enumerate(runs):
        cli(
            "benchmark",
            "task",
            "add",
            "b",
            "--workspace-dir",
            ws,
            "--title",
            f"t{index}",
        )
        cli("benchmark", "link", "b", run_id, "--workspace-dir", ws,
            "--task", f"t{index}", "--algo", "algo")  # fmt: skip


def test_benchmark_template_id_is_the_shared_template_else_null(web, ws):
    cli("topic", "add", "Arm", "--workspace-dir", ws, "--collection-id", "m",
        "--template", "robotics-policy-eval")  # fmt: skip
    add_run(ws, "a1", "Arm", "--status", "finished")
    add_run(ws, "a2", "Arm", "--status", "finished")
    add_run(ws, "m1", "MockTopic", "--status", "finished")
    cli(
        "benchmark",
        "add",
        "--workspace-dir",
        ws,
        "--benchmark-id",
        "empty",
        "--title",
        "E",
    )
    assert web.get("/api/benchmarks/empty").json()["template_id"] is None
    benchmark(ws, ["a1", "a2"])
    assert web.get("/api/benchmarks/b").json()["template_id"] == "robotics-policy-eval"
    cli("benchmark", "task", "add", "b", "--workspace-dir", ws, "--title", "t-mixed")
    cli("benchmark", "link", "b", "m1", "--workspace-dir", ws, "--task", "t-mixed",
        "--algo", "algo")  # fmt: skip
    detail = web.get("/api/benchmarks/b").json()
    assert detail["template_id"] is None and "template" not in detail
    assert (
        "template_id" not in web.get("/api/benchmarks").json()[0]
    )  # the list is untouched


def test_artifact_payload_has_hash_metadata_and_media(web, ws, tmp_path):
    add_run(ws, "r1")
    (tmp_path / "frames").mkdir()
    (tmp_path / "clip.mp4").write_bytes(b"clip")
    for args in (
        ("clip.mp4", "--kind", "video", "--hash", "--meta-json", '{"label":"front"}'),
        ("shot.PNG", "--kind", "plot"),
        ("doc.pdf", "--kind", "pdf"),
        ("https://example.invalid/v.mp4", "--kind", "video"),
        ("run.bag", "--kind", "bag"),
        ("frames", "--kind", "video"),
        ("s3://bucket/x.mp4", "--kind", "video"),
    ):
        cli("artifact", "add", "r1", *args, "--workspace-dir", ws)
    artifacts = {a["uri"]: a for a in web.get("/api/runs/r1").json()["artifacts"]}
    clip = artifacts["clip.mp4"]
    assert (
        clip["sha256"]
        and clip["size_bytes"] == 4
        and clip["metadata"] == {"label": "front"}
    )
    assert clip["media"] == {
        "url": f"/api/runs/r1/artifacts/{clip['id']}/file",
        "mime": "video/mp4",
        "kind": "video",
    }  # fmt: skip
    assert artifacts["shot.PNG"]["media"]["mime"] == "image/png"
    assert artifacts["shot.PNG"]["media"]["kind"] == "image"
    assert (
        "sha256" not in artifacts["shot.PNG"]
        and "metadata" not in artifacts["shot.PNG"]
    )
    assert artifacts["doc.pdf"]["media"]["kind"] == "pdf"
    assert artifacts["https://example.invalid/v.mp4"]["media"] == {
        "link": "https://example.invalid/v.mp4"
    }
    assert (
        "media" not in artifacts["run.bag"]
        and "media" not in artifacts["s3://bucket/x.mp4"]
    )
    assert artifacts["frames"]["media"]["kind"] == "directory"


def test_media_for_handles_file_uris_linked_workspaces_and_odd_ids():
    art = {"id": "art_1", "uri": "file:///data/a%20b/clip.WEBM"}
    assert media_for(art, "r1", "ws-x") == {
        "url": "/api/runs/r1/artifacts/art_1/file?ws=ws-x",
        "mime": "video/webm",
        "kind": "video",
    }  # fmt: skip
    odd = media_for({"id": "a/b", "uri": "x.png"}, "run 1", None)
    assert odd["url"] == "/api/runs/run%201/artifacts/a%2Fb/file"
    drive = media_for({"id": "a", "uri": "C:\\data\\x.png"}, "r", None)
    assert drive["kind"] == "image"  # a drive letter is a local path, not a scheme
    assert media_for({"id": "a", "uri": ""}, "r", None)["kind"] == "directory"
    assert media_for({"id": "a", "uri": "notes.txt"}, "r", None) is None


def test_old_workspace_without_the_column_still_serves_every_payload(ws, tmp_path):
    add_run(ws, "r1")
    conn = sqlite3.connect(paths_for(ws.parent, ws).db_path)
    conn.execute("ALTER TABLE topics DROP COLUMN template")
    conn.commit()
    conn.close()
    client = TestClient(create_app(ws.parent, state_dir=ws, research=False))
    assert client.get("/api/runs/r1").json()["template_id"] == "ml-rl"
    assert client.get("/api/runs").json()[0]["template_id"] == "ml-rl"
    assert client.get("/api/collections/m/topics").json()[0]["template_id"] == "ml-rl"
    assert client.get("/api/run-templates").json()["templates"]


def test_soft_deleted_runs_stay_hidden(web, ws):
    add_run(ws, "r1")
    cli("run", "delete", "r1", "--workspace-dir", ws)
    assert web.get("/api/runs/r1").status_code == 404
    assert web.get("/api/runs").json() == []

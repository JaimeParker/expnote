"""Main line maps: derived states, durable changes and guarded exports."""

import json
import re

import pytest
from test_discussions import command, respond_fixture
from writekit import registered_vault

from expnote.research.annotation_store import AnnotationStore
from expnote.research.discussions import health, map_apply, map_read
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir


def setup_map(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "topic", "--title", "Topic", "--apply")
    respond_fixture(
        tmp_path,
        {
            "map": [
                {"add": {"ref": "claim", "kind": "claim", "statement": "Claim"}},
                {
                    "add": {
                        "kind": "question",
                        "statement": "Question",
                        "evidence": ["05 §9"],
                    }
                },
                {"link": ["claim", "raises", "N2"]},
            ]
        },
    )
    return open_project("off2on")


def test_map_rounds_export_and_health(tmp_path):
    context = setup_map(tmp_path)
    data = command("map")["data"]
    assert len(data["nodes"]) == 2
    assert data["nodes"][0]["created_round"] == 1
    assert len(data["edges"]) == 1
    assert command("map", "--since-round", "1")["data"]["nodes"] == []
    from expnote.research.discuss_web import round_payload

    with AnnotationStore.open("off2on") as store:
        payload = round_payload(store, context, "topic")
        assert len(payload["rounds"][0]["map_diff"]) == 3
    root = document_dir(context.resolved, context.profile, "discuss")
    # The topic's map is a section of the root's ROADMAP.md; no topic-level file.
    assert not (root / "topic/_expnote").exists()
    text = (root / "_expnote/ROADMAP.md").read_text()
    text = text.split("## Topic maps")[1].split("### topic\n")[1]
    assert "| id | kind | status |" in text
    mermaid = text.split("```mermaid\n")[1].split("```")[0]
    assert mermaid.startswith("graph LR\n")
    assert all(
        re.fullmatch(
            r'    N\d+\["[^"]*"\]:::[a-z_]+|    N\d+ -->\|[a-z-]+\| N\d+'
            r"|    classDef [a-z_]+ .+",
            line,
        )
        for line in mermaid.splitlines()[1:]
    ), mermaid
    assert any(c[0] == "DISCUSS_MAP_BROKEN_EVIDENCE" for c in health(context))
    # Files an older version generated in the topic folder are reported, then
    # removed by the next export; anything else there stays.
    legacy = root / "topic/_expnote"
    legacy.mkdir()
    (legacy / "MAINLINE.md").write_text("# Main line: topic\n\nold\n")
    (legacy / "CONSENSUS.md").write_text("# Consensus record: topic\n\nold\n")
    (legacy / "FEEDBACK.md").write_text("my own notes\n")
    leftovers = {
        c[1] for c in health(context) if c[0] == "DISCUSS_TOPIC_EXPORT_LEFTOVER"
    }
    assert leftovers == {str(legacy / "MAINLINE.md"), str(legacy / "CONSENSUS.md")}
    command("export-store", "--apply")
    assert sorted(p.name for p in legacy.iterdir()) == ["FEEDBACK.md"]
    (legacy / "FEEDBACK.md").unlink()
    (legacy / "DECISIONS.md").write_text("# Decisions: topic\n\nold\n")
    command("export-store", "--apply")
    assert not legacy.exists()
    assert not [c for c in health(context) if c[0] == "DISCUSS_TOPIC_EXPORT_LEFTOVER"]


def test_derived_status_and_supersession(tmp_path):
    context = setup_map(tmp_path)
    with AnnotationStore.open("off2on") as store:
        with pytest.raises(ResearchError) as err, store.transaction():
            map_apply(
                store,
                context,
                "topic",
                1,
                [{"set": {"id": "N1", "own_status": "rejected"}}],
            )
        assert err.value.code == "MAP_STATUS_DERIVED"
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Reject claim"}],
            "rulings": [
                {
                    "title": "Reject",
                    "decided": "Reject claim",
                    "reason": "User",
                    "basis": "relayed[0]",
                    "map": [{"node": "N1", "effect": "rejected"}],
                }
            ],
        },
    )
    with AnnotationStore.open("off2on") as store:
        assert map_read(store, context, "topic")["nodes"][0]["status"] == "rejected"
    respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Replace rule"}],
            "rulings": [
                {
                    "title": "Replace",
                    "decided": "Replace rule",
                    "reason": "User",
                    "basis": "relayed[0]",
                    "supersedes": [1],
                }
            ],
        },
    )
    with AnnotationStore.open("off2on") as store:
        assert map_read(store, context, "topic")["nodes"][0]["status"] == "open"
        assert json.loads(store.rows("map_nodes")[1]["evidence_json"]) == [
            {"seq": 5, "section": "9"}
        ]


def test_v2_migration(tmp_path):
    registered_vault(tmp_path)
    with AnnotationStore.open("off2on") as store:
        for table in ("map_nodes", "map_edges", "map_rulings", "map_changes"):
            store.conn.execute(f"DROP TABLE {table}")
        store.meta_set("schema_version", "2")
        store.meta_set("preserved", "yes")
        path = store.path
    with AnnotationStore.open("off2on") as store:
        assert store.meta_get("schema_version") == "10"
        assert store.meta_get("preserved") == "yes"
        assert store.rows("map_nodes") == []
    assert path.with_name(path.name + ".v2.bak").is_file()


def test_gui_map_rule_and_comment(tmp_path):
    from fastapi.testclient import TestClient

    from expnote.research.decision_store import DecisionStore
    from expnote.research.web_routes import create_research_app

    context = setup_map(tmp_path)
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    headers = {"X-Expnote-Token": app.state.research.write_token}
    base = "/api/research/projects/off2on/discussions/topics/topic/map"
    for action in ("rule", "comment"):
        assert client.post(base + "/N1/" + action, json={}).status_code == 403
    response = client.post(
        base + "/N1/comment", headers=headers, json={"body": "User comment"}
    )
    assert response.status_code == 200, response.text
    ann = response.json()["data"]["annotation"]
    assert ann["target"] == "map:N1" and ann["origin"] == "ui"
    response = client.post(
        base + "/N1/rule",
        headers=headers,
        json={"decided": "Reject", "effect": "rejected"},
    )
    assert response.status_code == 200, response.text
    assert client.get(base).json()["data"]["nodes"][0]["status"] == "rejected"
    assert client.get(base + "?since_round=1").json()["data"]["changes"] == []
    with DecisionStore.open("off2on") as decisions:
        row = decisions.rows()[0]
        assert row["confirmed_by"] == "user" and row["source"] == "gui"
        assert row["layer"] in context.profile.decision_layers
    assert (context.resolved.material_dir / "ops/decisions.jsonl").is_file()


def test_map_export_restore_and_edge_states(tmp_path):
    from expnote.research.annotation_export import (
        export_bytes,
        parse_export,
        restore_rows,
    )

    context = setup_map(tmp_path)
    with AnnotationStore.open("off2on") as store:
        with store.transaction():
            map_apply(
                store, context, "topic", 2, [{"link": ["N2", "supersedes", "N1"]}]
            )
        assert map_read(store, context, "topic")["nodes"][0]["status"] == "superseded"
        with store.transaction():
            map_apply(
                store, context, "topic", 3, [{"unlink": ["N2", "supersedes", "N1"]}]
            )
        assert map_read(store, context, "topic")["nodes"][0]["status"] == "open"
        changes = map_read(store, context, "topic", since_round=2)
        assert changes["edges"][0]["removed_round"] == 3
        with AnnotationStore.memory() as restored:
            restore_rows(restored, parse_export(export_bytes(store)))
            for table in ("map_nodes", "map_edges", "map_changes", "map_rulings"):
                assert restored.rows(table) == store.rows(table)


def test_respond_same_payload_alias_numbered_heading_and_bad_kind(tmp_path):
    registered_vault(tmp_path)
    context = open_project("off2on")
    command("topic", "new", "topic", "--title", "Topic", "--apply")
    doc_path = (
        document_dir(context.resolved, context.profile, "discuss")
        / "topic/01_summary.md"
    )
    doc_path.write_text(
        "# Summary\n\n> Model: test\n> Dispatcher: main\n> Date: 2026-12-02\n"
        "> Status: draft\n\n## 1. Key Heading\n\nBody.\n",
        encoding="utf-8",
    )
    command("publish", str(doc_path), "--topic", "topic", "--apply")

    out = respond_fixture(
        tmp_path,
        {
            "relayed": [{"quote": "Reject bad route"}],
            "map": [
                {
                    "add": {
                        "ref": "n_bad",
                        "kind": "route",
                        "statement": "Rejected route",
                        "evidence": ["01 §1"],
                    }
                }
            ],
            "rulings": [
                {
                    "title": "Reject route",
                    "decided": "Do not take bad route",
                    "reason": "Evidence",
                    "basis": "relayed[0]",
                    "map": [{"node": "n_bad", "effect": "rejected"}],
                }
            ],
        },
    )
    assert out["ok"] is True
    with AnnotationStore.open("off2on") as store:
        nodes = map_read(store, context, "topic")["nodes"]
        assert nodes[0]["status"] == "rejected"
    mainline = (
        document_dir(context.resolved, context.profile, "discuss")
        / "_expnote/ROADMAP.md"
    ).read_text(encoding="utf-8")
    assert "| 01 §1 |" in mainline

    bad = respond_fixture(
        tmp_path,
        {"map": [{"add": {"kind": "not_a_kind", "statement": "Bad"}}]},
        code=2,
    )
    assert bad["error"]["code"] == "USAGE_BAD_OPTION"

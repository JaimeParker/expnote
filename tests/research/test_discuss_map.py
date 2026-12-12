"""Main line maps: derived states, durable changes and guarded exports."""

import json
import re

import pytest
from test_discussions import command, respond_fixture
from writekit import registered_vault

from expnote.research.annotation_store import SCHEMA_VERSION, AnnotationStore
from expnote.research.discussions import health, map_apply, map_read
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir


def setup_map(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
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
    return open_project("mockid")


def test_map_rounds_export_and_health(tmp_path):
    context = setup_map(tmp_path)
    data = command("map")["data"]
    assert len(data["nodes"]) == 2
    assert data["nodes"][0]["created_round"] == 1
    assert len(data["edges"]) == 1
    assert command("map", "--since-round", "1")["data"]["nodes"] == []
    from expnote.research.discuss_web import round_payload

    with AnnotationStore.open("mockid") as store:
        payload = round_payload(store, context, "20261207_topic")
        assert len(payload["rounds"][0]["map_diff"]) == 3
    root = document_dir(context.resolved, context.profile, "discuss")
    # The topic's map is a section of the root's ROADMAP.md; no topic-level file.
    assert not (root / "20261207_topic/_expnote").exists()
    text = (root / "_expnote/ROADMAP.md").read_text()
    text = text.split("## Topic maps")[1].split("### 20261207_topic\n")[1]
    assert "| id | kind | status |" in text
    mermaid = text.split("```mermaid\n")[1].split("```")[0]
    assert mermaid.startswith("graph LR\n")
    assert all(
        re.fullmatch(
            r'    N\d+\["[^"]*"\]:::[a-z_]+|    N\d+ -->\|[a-z-]+\| N\d+'
            r"|    classDef [a-z_]+ .+|    %% .+",
            line,
        )
        for line in mermaid.splitlines()[1:]
    ), mermaid
    assert any(c[0] == "DISCUSS_MAP_BROKEN_EVIDENCE" for c in health(context))
    # Files an older version generated in the topic folder are reported, then
    # removed by the next export; anything else there stays.
    legacy = root / "20261207_topic/_expnote"
    legacy.mkdir()
    (legacy / "MAINLINE.md").write_text(
        "# Main line: 20261207_topic\n\nold\n"
    )
    (legacy / "CONSENSUS.md").write_text(
        "# Consensus record: 20261207_topic\n\nold\n"
    )
    (legacy / "FEEDBACK.md").write_text("my own notes\n")
    leftovers = {
        c[1] for c in health(context) if c[0] == "DISCUSS_TOPIC_EXPORT_LEFTOVER"
    }
    assert leftovers == {str(legacy / "MAINLINE.md"), str(legacy / "CONSENSUS.md")}
    command("export-store", "--apply")
    assert sorted(p.name for p in legacy.iterdir()) == ["FEEDBACK.md"]
    (legacy / "FEEDBACK.md").unlink()
    (legacy / "DECISIONS.md").write_text("# Decisions: 20261207_topic\n\nold\n")
    command("export-store", "--apply")
    assert not legacy.exists()
    assert not [c for c in health(context) if c[0] == "DISCUSS_TOPIC_EXPORT_LEFTOVER"]


def test_derived_status_and_supersession(tmp_path):
    context = setup_map(tmp_path)
    with AnnotationStore.open("mockid") as store:
        with pytest.raises(ResearchError) as err, store.transaction():
            map_apply(
                store,
                context,
                "20261207_topic",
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
    with AnnotationStore.open("mockid") as store:
        nodes = map_read(store, context, "20261207_topic")["nodes"]
        assert nodes[0]["status"] == "rejected"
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
    with AnnotationStore.open("mockid") as store:
        nodes = map_read(store, context, "20261207_topic")["nodes"]
        assert nodes[0]["status"] == "open"
        assert json.loads(store.rows("map_nodes")[1]["evidence_json"]) == [
            {"seq": 5, "section": "9"}
        ]


def test_v2_migration(tmp_path):
    registered_vault(tmp_path)
    with AnnotationStore.open("mockid") as store:
        for table in ("map_nodes", "map_edges", "map_rulings", "map_changes"):
            store.conn.execute(f"DROP TABLE {table}")
        store.meta_set("schema_version", "2")
        store.meta_set("preserved", "yes")
        path = store.path
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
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
    base = "/api/research/projects/mockid/discussions/topics/20261207_topic/map"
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
    with DecisionStore.open("mockid") as decisions:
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
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            map_apply(
                store,
                context,
                "20261207_topic",
                2,
                [{"link": ["N2", "supersedes", "N1"]}],
            )
        nodes = map_read(store, context, "20261207_topic")["nodes"]
        assert nodes[0]["status"] == "superseded"
        with store.transaction():
            map_apply(
                store,
                context,
                "20261207_topic",
                3,
                [{"unlink": ["N2", "supersedes", "N1"]}],
            )
        nodes = map_read(store, context, "20261207_topic")["nodes"]
        assert nodes[0]["status"] == "open"
        changes = map_read(store, context, "20261207_topic", since_round=2)
        assert changes["edges"][0]["removed_round"] == 3
        with AnnotationStore.memory() as restored:
            restore_rows(restored, parse_export(export_bytes(store)))
            for table in ("map_nodes", "map_edges", "map_changes", "map_rulings"):
                assert restored.rows(table) == store.rows(table)


def test_respond_same_payload_alias_numbered_heading_and_bad_kind(tmp_path):
    registered_vault(tmp_path)
    context = open_project("mockid")
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    doc_path = (
        document_dir(context.resolved, context.profile, "discuss")
        / "20261207_topic/01_summary.md"
    )
    doc_path.write_text(
        "# Summary\n\n> Model: test\n> Dispatcher: main\n> Date: 2026-12-02\n"
        "> Status: draft\n\n## 1. Key Heading\n\nBody.\n",
        encoding="utf-8",
    )
    command("publish", str(doc_path), "--topic", "20261207_topic", "--apply")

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
    with AnnotationStore.open("mockid") as store:
        nodes = map_read(store, context, "20261207_topic")["nodes"]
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


@pytest.mark.parametrize("count", [0, 1, 2, 12])
def test_connectivity_diagnostics_natural_order(count):
    from expnote.research.discussions import map_diagnostics

    nodes = [dict(node_id=f"N{i}", main_line=1, status="open")
             for i in range(count, 0, -1)]
    data = map_diagnostics(nodes, [], topic_id="20261207_topic")
    ids = [f"N{i}" for i in range(1, count + 1)]
    assert data["components"] == [[n] for n in ids]
    assert data["unlinked"] == (ids if count > 1 else [])
    assert [w["code"] for w in data["warnings"]] == (
        ["MAP_UNLINKED_NODES", "MAP_DISCONNECTED_COMPONENTS"] if count > 1 else []
    )


def test_connectivity_uses_only_active_main_line_edges():
    from expnote.research.discussions import map_diagnostics

    nodes = [dict(node_id=f"N{i}", main_line=1, status="open")
             for i in range(1, 9)]
    nodes[2]["missing_upstream"] = "await proof"
    nodes[3]["main_line"] = 0
    nodes[4]["status"] = "parked"
    nodes[5]["status"] = "superseded"
    nodes[6]["status"] = "rejected"
    edges = [dict(src="N1", dst=n, rel="contradicts", removed_round=None)
             for n in ["N1", "N4", "N5", "N6", "N7"]]
    edges.append(dict(src="N1", dst="N2", removed_round=1))
    data = map_diagnostics(nodes, edges, topic_id="20261207_topic")
    assert data["unlinked"] == ["N1", "N2", "N8"]
    assert data["pending"] == ["N3"]
    assert data["nodeFlags"]["N5"]["component"] is None
    edges += [dict(src="N1", dst="N2"), dict(src="N2", dst="N8")]
    data = map_diagnostics(nodes, edges)
    assert data["warnings"] == []  # pending singleton does not split the graph
    assert data["reminders"][0]["code"] == "MAP_PENDING_LINKS"
    edges.append(dict(src="N3", dst="N8"))
    assert map_diagnostics(nodes, edges)["pending"] == ["N3"]
    nodes[3]["main_line"] = 1
    edges.append(dict(src="N3", dst="N4"))
    edges = [e for e in edges if e["src"] != "N1" and e["src"] != "N2"]
    edges += [dict(src="N1", dst="N2")]
    data = map_diagnostics(nodes, edges)
    assert data["components"] == [["N1", "N2"], ["N3", "N4", "N8"]]
    assert [w["code"] for w in data["warnings"]] == ["MAP_DISCONNECTED_COMPONENTS"]


@pytest.mark.parametrize("bad", [1, True, [], {}])
@pytest.mark.parametrize("field", ["missing_upstream", "missing_downstream"])
def test_missing_io_validation(tmp_path, bad, field):
    context = setup_map(tmp_path)
    with AnnotationStore.open("mockid") as store:
        for op in ({"set": {"id": "N1", field: bad}},
                   {"add": {"kind": "claim", "statement": "x", field: bad}}):
            with pytest.raises(ResearchError) as err, store.transaction():
                map_apply(store, context, "20261207_topic", 1, [op])
            assert err.value.code == "USAGE_BAD_OPTION"
            assert err.value.exit_code == 2


def test_missing_io_persistence_and_full_topic_diagnostics(tmp_path):
    context = setup_map(tmp_path)
    respond_fixture(tmp_path, {"map": [
        {"set": {"id": "N1", "missing_upstream": "  proof | x\nnext  "}},
        {"unlink": ["N1", "raises", "N2"]},
    ]})
    with AnnotationStore.open("mockid") as store:
        data = map_read(store, context, "20261207_topic", since_round=99)
        assert data["nodes"] == []
        assert data["diagnostics"]["unlinked"] == ["N2"]
        assert data["diagnostics"]["pending"] == ["N1"]
        assert "proof" not in data["mermaid"]
        assert "%% MAP_PENDING_LINKS: 1 N1" in data["mermaid"]
        from expnote.research.discussions import topic_map_lines
        text = "\n".join(topic_map_lines(context, store, "20261207_topic"))
        assert "Missing upstream | Missing downstream" in text
        assert r"proof \| x next" in text
    respond_fixture(tmp_path, {"map": [{"link": ["N1", "supports", "N2"]}]})
    data = command("map")["data"]
    assert data["nodes"][0]["missing_upstream"] == "proof | x\nnext"
    assert data["diagnostics"]["pending"] == ["N1"]
    for clear in [None, "", "  "]:
        respond_fixture(tmp_path, {"map": [
            {"set": {"id": "N1", "missing_upstream": clear}}
        ]})
        assert command("map")["data"]["nodes"][0]["missing_upstream"] == ""


def test_v11_migration_idempotent_and_preview(tmp_path):
    from expnote.research.annotation_store import (
        _migrate_v10_to_v11,
        migrated_copy,
        store_path,
    )

    setup_map(tmp_path)
    with AnnotationStore.open("mockid") as store:
        for column in ("missing_upstream", "missing_downstream"):
            store.conn.execute(f"ALTER TABLE map_nodes DROP COLUMN {column}")
        store.meta_set("schema_version", "10")
    with AnnotationStore.open_for_preview("mockid") as source:
        with migrated_copy(source) as preview:
            assert preview.meta_get("schema_version") == str(SCHEMA_VERSION)
            assert preview.rows("map_nodes")[0]["missing_upstream"] == ""
        assert source.meta_get("schema_version") == "10"
    with AnnotationStore.open("mockid") as store:
        assert store.meta_get("schema_version") == str(SCHEMA_VERSION)
        with store.transaction():
            store.conn.execute("UPDATE map_nodes SET missing_upstream='keep'")
        _migrate_v10_to_v11(store)
        assert store.rows("map_nodes")[0]["missing_upstream"] == "keep"
    assert store_path("mockid").with_suffix(".sqlite.v10.bak").is_file()


def test_map_warnings_propagate_without_blocking_or_persisting(tmp_path):
    from writekit import invoke

    registered_vault(tmp_path)
    command("topic", "new", "20261207_topic", "--title", "Topic", "--apply")
    linked = respond_fixture(tmp_path, {"map": [
        {"add": {"ref": "first", "kind": "claim", "statement": "First"}},
        {"add": {"ref": "second", "kind": "claim", "statement": "Second"}},
        {"link": ["first", "supports", "second"]},
    ]})
    assert not [w for w in linked["warnings"] if w["code"].startswith("MAP_")]
    unlinked = respond_fixture(tmp_path, {"map": [
        {"unlink": ["N1", "supports", "N2"]}
    ]})

    def assert_warnings(result):
        codes = [w["code"] for w in result["warnings"] if w["code"].startswith("MAP_")]
        assert codes == ["MAP_UNLINKED_NODES", "MAP_DISCONNECTED_COMPONENTS"]
        assert result["data"]["diagnostics"]["unlinked"] == ["N1", "N2"]

    assert_warnings(unlinked)
    assert_warnings(command("read"))
    checked = command("turn", "check")
    assert checked["data"]["clean"] is True
    assert checked["data"]["findings"] == []
    assert_warnings(checked)
    text = tmp_path / "brief.md"
    text.write_text("Found two claims.")
    assert_warnings(command(
        "brief", "--body-file", str(text), "--model", "test", "--apply"
    ))
    context = open_project("mockid")
    expected = {"MAP_UNLINKED_NODES", "MAP_DISCONNECTED_COMPONENTS"}
    assert {c for c, w, m in health(context) if c.startswith("MAP_")} == expected
    assert all(w == "topic:20261207_topic" for c, w, m in health(context)
               if c.startswith("MAP_"))
    for cmd in ("check", "doctor"):
        result = invoke(cmd, "--json")
        assert result.exit_code in (0, 1), result.output
        payload = json.loads(result.stdout)
        rows = payload["data"].get("findings", payload["data"].get("checks", []))
        found = [r for r in rows if r.get("code", r.get("id")) in expected]
        assert {r.get("code", r.get("id")) for r in found} == expected, payload
        assert all(r.get("level", r.get("status", "")).lower() == "warn" for r in found)
    # Existing unpublished-document findings remain blocking.
    root = document_dir(context.resolved, context.profile, "discuss") / "20261207_topic"
    report = root / "reports/01_draft.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("# Draft\n")
    blocking = command("turn", "check", code=1)
    assert_warnings(blocking)
    assert "UNPUBLISHED_DOCUMENTS" in {f["code"] for f in blocking["data"]["findings"]}
    report.unlink()
    assert_warnings(
        command(
            "round", "close", "--quote", "Close this round", "--agent", "m",
            "--apply",
        )  # fmt: skip
    )
    # Combined paths emit each diagnostic only once, after all map operations.
    combined = respond_fixture(tmp_path, {
        "relayed": [{"quote": "Close the next round"}],
        "round": {"close": True, "basis": "relayed[0]"},
        "brief": {"body": "Recorded two claims.", "model": "test"},
    })
    assert_warnings(combined)
    with AnnotationStore.open("mockid") as store:
        assert all("MAP_" not in b["body"] for b in store.rows("discussion_briefs"))
        assert all("MAP_" not in r["close_note"]
                   for r in store.rows("discussion_rounds"))
    respond_fixture(tmp_path, {"map": [
        {"set": {"id": "N1", "missing_upstream": "Waiting"}},
        {"set": {"id": "N2", "missing_downstream": "Next"}},
    ]})
    assert not [c for c, _, _ in health(context) if c.startswith("MAP_")]
    reminders = command("read")["data"]["diagnostics"]["reminders"]
    assert reminders[0]["code"] == "MAP_PENDING_LINKS"


def test_gap_html_versions_and_same_transaction_derived_status(tmp_path):
    from test_discussion_v3 import P, web

    context = setup_map(tmp_path)
    response = respond_fixture(tmp_path, {"map": [
        {"set": {"id": "N1", "missing_upstream": " **Proof** $x$ ",
                 "missing_downstream": "Next $y$", "needs_next": "Test $z$"}},
        {"set": {"id": "N1", "statement": "Updated claim"}},
    ]})
    assert response["data"]["diagnostics"]["pending"] == ["N1"]
    with AnnotationStore.open("mockid") as store:
        node = map_read(store, context, "20261207_topic")["nodes"][0]
        assert node["missing_upstream"] == "**Proof** $x$"
        assert node["version"] == 3
        changes = [c for c in store.rows("map_changes") if c["op"] == "set"]
        assert json.loads(changes[0]["before_json"])["missing_upstream"] == ""
        after = json.loads(changes[0]["after_json"])
        assert after["missing_upstream"] == "**Proof** $x$"
    client, _ = web()
    node = client.get(f"{P}/topics/20261207_topic/map").json()["data"]["nodes"][0]
    for key, tex in [("missingUpstreamHtml", "x"),
                     ("missingDownstreamHtml", "y"), ("needsNextHtml", "z")]:
        assert f'data-tex="{tex}"' in node[key]
    assert "<strong>Proof</strong>" in node["missingUpstreamHtml"]
    response = respond_fixture(tmp_path, {
        "map": [{"unlink": ["N1", "raises", "N2"]}],
        "relayed": [{"quote": "Park the claim"}],
        "rulings": [{"title": "Park", "decided": "Park claim", "reason": "User",
                     "basis": "relayed[0]",
                     "map": [{"node": "N1", "effect": "parked"}]}],
    })
    # The new ruling already excludes N1 inside respond's uncommitted transaction.
    assert response["data"]["diagnostics"]["warnings"] == []
    assert response["data"]["diagnostics"]["pending"] == []
    assert response["data"]["diagnostics"]["components"] == [["N2"]]

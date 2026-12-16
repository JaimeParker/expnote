"""The generated mind map: nodes and edges only from records and live links,
orphans, hidden retired records, sources as leaves, the Mermaid output, the
endpoint and the page.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_discussion_v3 import web
from test_methodology_cli import (  # noqa: F401  (fixture)
    graph,
    m,
    new_decision,
    project,
    rows,
    w,
)

from expnote.research import methodology_map
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import AnnotationStore

BASE = "/api/research/projects/mockid/methodology/map"


def edge_set(data):
    return {(e["src"], e["rel"], e["dst"]) for e in data["edges"]}


def test_nodes_and_edges_come_only_from_links(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    data = m("map")["data"]
    assert {n["id"] for n in data["nodes"]} == {
        g["dsn"], g["other"], g["fnd"], g["qst"], g["rsk"], g["rul"],
    }  # fmt: skip
    assert edge_set(data) == {
        (g["other"], "depends-on", g["dsn"]),
        (g["fnd"], "supports", g["dsn"]),
        (g["rsk"], "depends-on", g["dsn"]),
    }
    assert all(e["label"] == e["rel"] for e in data["edges"])
    node = next(n for n in data["nodes"] if n["id"] == g["dsn"])
    assert set(node) == {
        "id", "kind", "title", "state", "group", "sourceCount", "raisedIn",
    }  # fmt: skip
    assert (node["kind"], node["title"], node["state"]) == (
        "decision", "Placeholder decision", "open",
    )  # fmt: skip
    # The same map from the same links, in any order they were added.
    assert m("map")["data"] == data
    # An edge is exactly a live link between two nodes; raised-in is not drawn.
    live = rows(
        "SELECT src, rel, dst FROM links WHERE removed_at IS NULL AND rel!='raised-in'"
    )
    assert edge_set(data) == {(r["src"], r["rel"], r["dst"]) for r in live}
    # A removed link is no edge.
    w("link", "remove", g["rsk"], "depends-on", g["dsn"], "--reason", "Placeholder.")
    data = m("map")["data"]
    assert (g["rsk"], "depends-on", g["dsn"]) not in edge_set(data)
    assert g["rsk"] in data["orphans"]


def test_orphans_are_the_nodes_without_an_edge(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    data = m("map")["data"]
    assert sorted(data["orphans"]) == sorted([g["qst"], g["rul"]])
    w("link", "add", g["fnd"], "supports", g["qst"])
    assert m("map")["data"]["orphans"] == [g["rul"]]


def test_a_withdrawn_decision_and_a_retired_risk_are_hidden_unless_asked(
    project,  # noqa: F811
    tmp_path,
):
    g = graph(tmp_path)
    gone = new_decision(title="Placeholder withdrawn")
    with AnnotationStore.open("mockid") as store:
        ms.withdraw_decision(store, gone, by="agent:test", reason="Placeholder.")
        ms.retire_risk(store, g["rsk"], by="agent:test", note="Placeholder.")
    hidden = {g["rsk"], gone}
    default = m("map")["data"]
    assert not hidden & {n["id"] for n in default["nodes"]}
    assert not any(hidden & {e["src"], e["dst"]} for e in default["edges"])
    everything = m("map", "--all")["data"]
    assert hidden <= {n["id"] for n in everything["nodes"]}
    state = {n["id"]: n["state"] for n in everything["nodes"]}
    assert (state[gone], state[g["rsk"]]) == ("withdrawn", "retired")
    assert (g["rsk"], "depends-on", g["dsn"]) in edge_set(everything)


def test_sources_are_leaves_only_when_asked(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    plain = m("map")["data"]
    assert all("sources" not in n for n in plain["nodes"])
    asked = m("map", "--with-sources")["data"]
    assert [n["id"] for n in asked["nodes"]] == [n["id"] for n in plain["nodes"]]
    assert asked["edges"] == plain["edges"] and asked["orphans"] == plain["orphans"]
    by_id = {n["id"]: n for n in asked["nodes"]}
    assert {s["kind"] for s in by_id[g["fnd"]]["sources"]} == {
        "markdown", "document", "zotero", "obsidian",
    }  # fmt: skip
    assert by_id[g["dsn"]]["sources"] == []
    # A source is a leaf: it is not a node, an edge end or an orphan.
    refs = {str(s["ref"]) for s in by_id[g["fnd"]]["sources"]}
    assert not refs & {n["id"] for n in asked["nodes"]}
    assert not refs & set(asked["orphans"])


def test_mermaid_is_a_valid_flowchart_for_a_small_case(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    data = m("map", "--format", "mermaid")["data"]
    lines = data["mermaid"].splitlines()
    assert lines[0] == "flowchart TD"
    declared = {}
    for line in lines[1:]:
        text = line.strip()
        if "-->" in text:
            continue
        name, label = text.split("[", 1)
        assert label.startswith('"') and label.endswith('"]')
        assert label.count('"') == 2
        declared[name] = label[1:-2]
    assert len(declared) == len(data["nodes"])
    arrows = [ln.strip() for ln in lines[1:] if "-->" in ln]
    assert len(arrows) == len(data["edges"])
    for arrow in arrows:
        head, rel, tail = arrow.replace("-->|", " ").replace("| ", " ").split()
        assert head in declared and tail in declared
        assert rel in {e["rel"] for e in data["edges"]}
    assert any(g["dsn"] in label for label in declared.values())
    assert m("map", "--format", "nope", code=2)["error"]["code"] == "USAGE_BAD_OPTION"
    plain = invoke_text("map", "--format", "mermaid")
    assert plain.startswith("flowchart TD\n")


def invoke_text(*args):
    from readkit import invoke

    result = invoke("methodology", *args)
    assert result.exit_code == 0, result.output
    return result.stdout


def test_the_map_ignores_an_annotation_added_elsewhere(project, tmp_path):  # noqa: F811
    graph(tmp_path)
    before = m("map", "--with-sources")["data"]
    doc, sha = (
        rows("SELECT doc_id, current_sha256 FROM discussion_docs ORDER BY doc_id")[0][k]
        for k in ("doc_id", "current_sha256")
    )
    with AnnotationStore.open("mockid") as store:
        with store.transaction():
            store.add_annotation(
                doc, expected_version=sha, body="Placeholder.", anchor={"exact": "x"}
            )
    assert m("map", "--with-sources")["data"] == before


def test_the_endpoint_answers_with_the_map_and_the_archive(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    client, _ = web()
    body = client.get(BASE).json()
    assert body["ok"] is True
    data = body["data"]
    cli = m("map")["data"]
    assert {k: data[k] for k in ("nodes", "edges", "orphans")} == cli
    # A project that is not adopted has no archive.
    assert data["archive"] is None
    assert data["adopted"] is False
    with_sources = client.get(BASE, params={"with_sources": "true"}).json()["data"]
    assert any(n.get("sources") for n in with_sources["nodes"])
    shown = client.get(BASE, params={"include_all": "true"}).json()["data"]
    assert g["dsn"] in {n["id"] for n in shown["nodes"]}
    assert client.get("/api/research/projects/nope/methodology/map").status_code >= 400


def test_the_archive_lists_the_older_maps_read_only(project, tmp_path):  # noqa: F811
    with AnnotationStore.open("mockid") as store:
        topic = store.conn.execute(
            "SELECT topic_id FROM discussion_topics LIMIT 1"
        ).fetchone()[0]
        store.conn.execute(
            "INSERT INTO map_nodes(topic_id, node_id, kind, statement, created_round, "
            "updated_round) VALUES(?,?,?,?,1,1)",
            (topic, "N1", "claim", "Placeholder claim."),
        )
        store.conn.execute(
            "INSERT INTO map_nodes(topic_id, node_id, kind, statement, created_round, "
            "updated_round) VALUES(?,?,?,?,1,1)",
            (topic, "N2", "question", "Placeholder question."),
        )
        store.conn.execute(
            "INSERT INTO map_edges(topic_id, src, rel, dst, created_round) "
            "VALUES(?,?,?,?,1)",
            (topic, "N1", "supports", "N2"),
        )
        store.conn.commit()
        archive = methodology_map.archive(store)
    (entry,) = archive["topics"]
    assert entry["topic"] == topic
    assert [n["id"] for n in entry["nodes"]] == ["N1", "N2"]
    assert entry["edges"] == [{"src": "N1", "rel": "supports", "dst": "N2"}]
    assert archive["roadmap"] == {"subjects": [], "nodes": []}
    # The generated map does not take the older nodes in.
    with AnnotationStore.open_for_preview("mockid") as store:
        assert methodology_map.build(store)["nodes"] == []
    assert m("map", "--all")["data"]["nodes"] == []
    # Not adopted and no record of the new model: `map` alone reads the
    # topic's map, as the old model did.
    assert [n["node_id"] for n in m("map")["data"]["nodes"]] == ["N1", "N2"]


def test_the_page_draws_the_map(project, tmp_path):  # noqa: F811
    if not shutil.which("node"):
        pytest.skip("node not found")
    g = graph(tmp_path)
    client, _ = web()
    payloads = {
        "default": client.get(BASE).json(),
        "sources": client.get(BASE, params={"with_sources": "true"}).json(),
        "all": client.get(BASE, params={"include_all": "true"}).json(),
    }
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"payloads": payloads, "ids": g}, default=str))
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "methodology_map.mjs"],
        cwd=Path(__file__).parent / "js",
        env={
            **os.environ,
            "RESEARCH_STATIC": str(root / "expnote/research/static"),
            "MAP_PAYLOAD": str(path),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_methodology_page_links_to_the_blueprint_and_map():
    root = Path(__file__).resolve().parents[2] / "expnote/research/static"
    methodology = (root / "methodology.js").read_text()
    pages = (root / "pages.js").read_text()
    blueprint = (root / "methodology-blueprint.js").read_text()
    map_js = (root / "methodology-map.js").read_text()
    request = (root / "request.js").read_text()
    # The Blueprint is the primary whole-picture view; the map stays a secondary route.
    assert "methodologyBlueprint" in methodology
    assert 'part === "blueprint"' in pages
    assert 'part === "map"' in pages
    assert "methodologyMap" in blueprint
    assert "methodologyBlueprint" in map_js
    # The blueprint and its historical/diff reads navigate through the cache.
    assert 'rest[1] === "blueprint"' in request
    assert 'rest[2] === "diff"' in request


def test_nodes_carry_their_group_source_count_and_raised_in(project, tmp_path):  # noqa: F811
    g = graph(tmp_path)
    by_id = {n["id"]: n for n in m("map")["data"]["nodes"]}
    # A Ruling is grouped by its set; any other record by the topic it was raised in.
    assert by_id[g["rul"]]["group"] == "subject"
    assert by_id[g["qst"]]["group"] == "toy" and by_id[g["qst"]]["raisedIn"] == ["toy"]
    assert by_id[g["dsn"]]["group"] == "toy"
    assert by_id[g["rsk"]]["group"] is None and by_id[g["rsk"]]["raisedIn"] == []
    # The source count is there without `--with-sources`; sources are no edges.
    assert by_id[g["fnd"]]["sourceCount"] == 4
    assert by_id[g["dsn"]]["sourceCount"] == 0
    assert all("sources" not in n for n in by_id.values())
    asked = {n["id"]: n for n in m("map", "--with-sources")["data"]["nodes"]}
    assert len(asked[g["fnd"]]["sources"]) == asked[g["fnd"]]["sourceCount"]
    # `raised-in` is shown in the details, never drawn.
    assert not [e for e in m("map")["data"]["edges"] if e["rel"] == "raised-in"]


def test_a_plan_with_a_live_link_to_a_hidden_record_is_an_orphan_node(
    project,  # noqa: F811
    tmp_path,
):
    # A plan a live link touches is a node even when the record at the other
    # end is not drawn, so it can be an orphan.
    g = graph(tmp_path)
    plan = "PLAN-0901"
    with AnnotationStore.open("mockid") as store:
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "VALUES(?, 'plan', 'Placeholder plan', '2026-01-01T00:00:00', 'system')",
            (plan,),
        )
        ms.add_link(store, plan, "produced", g["fnd"], by="agent:test")
        ms.retract_finding(store, g["fnd"], reason="Placeholder.", by="agent:test")
    data = m("map")["data"]
    assert g["fnd"] not in {n["id"] for n in data["nodes"]}
    node = next(n for n in data["nodes"] if n["id"] == plan)
    assert node["kind"] == "plan"
    assert plan in data["orphans"]
    assert not any(plan in (e["src"], e["dst"]) for e in data["edges"])


def test_mermaid_labels_escape_entities_and_arrows():
    node = {"id": "DSN-0001", "state": "open", "kind": "decision"}
    title = "heart #9829; and a --> b and #quot;x and <b> | [c]"
    flow = methodology_map.mermaid({
        "nodes": [{**node, "title": title}], "edges": [], "orphans": [],
    })  # fmt: skip
    label = flow.splitlines()[1].split('["', 1)[1].rsplit('"]', 1)[0]
    # No `#name;` entity of the title survives as one, and no arrow is left.
    assert "#9829;" not in label.replace("#35;9829;", "")
    assert "#quot;" not in label.replace("#35;quot;", "")
    assert "-->" not in label and "<" not in label and "|" not in label
    entities = label.count("#35;") + label.count("#62;") + label.count("#60;")
    assert label.count("#") == entities
    assert "--#62;" in label

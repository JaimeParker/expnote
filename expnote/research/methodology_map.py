"""The generated mind map of a project's methodology.

`build` computes the map on every call from the records and their live links;
nothing is stored and nothing is positioned. `archive` reads the hand-made
topic maps and the roadmap of the older model, read only.
"""

from __future__ import annotations

import json
import re

from expnote.research.doc_kinds import DISCUSSION_DOC_KINDS

# (table, title column, visible states, state column) per record kind. A plan has
# no table: it is a node once a live link touches it, unless it is exempt.
_KINDS = {
    "ruling": ("rulings", "title", "state", ("proposed", "in-force")),
    "decision": (
        "method_decisions",
        "title",
        "status",
        ("open", "decided", "review"),
    ),  # fmt: skip
    "question": ("questions", "text", "status", ("open",)),
    "risk": ("risks", "statement", "status", ("open", "realized")),
    "finding": ("findings", "statement", "status", ("recorded",)),
}
# Top to bottom on the page; the page lays out one band per entry.
LAYERS = ("ruling", "decision", "question", "risk", "plan", "finding")
# `raised-in` points at topics, documents and annotations: it is shown in a
# node's detail, not drawn.
_NOT_DRAWN = {"raised-in"}
_TITLE_LIMIT = 120


def _short(text):
    text = " ".join(str(text or "").split())
    return text if len(text) <= _TITLE_LIMIT else text[: _TITLE_LIMIT - 1] + "…"


def _kind_rows(store, kind):
    table, title_column, state_column, _ = _KINDS[kind]
    return store.conn.execute(
        f"SELECT t.rec_id, t.{title_column} AS title, t.{state_column} AS state, "
        f"r.title AS record_title FROM {table} t JOIN records r USING(rec_id) "
        "ORDER BY t.rec_id"
    )


def _nodes(store, include_all):
    nodes = {}
    for kind, (_, _, _, shown) in _KINDS.items():
        for row in _kind_rows(store, kind):
            if not include_all and row["state"] not in shown:
                continue
            nodes[row["rec_id"]] = {
                "id": row["rec_id"],
                "kind": kind,
                "title": _short(row["title"] or row["record_title"]),
                "state": row["state"],
            }
    return nodes


def _links(store):
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT l.link_id, l.src, l.rel, l.dst, l.note, "
            "rs.kind AS src_kind, rd.kind AS dst_kind, "
            "rs.title AS src_title, rd.title AS dst_title "
            "FROM links l JOIN records rs ON rs.rec_id=l.src "
            "JOIN records rd ON rd.rec_id=l.dst "
            "WHERE l.removed_at IS NULL ORDER BY l.link_id"
        )
    ]


def _sources(store, rec_id):
    return [
        {
            "ref": r["ref_id"],
            "kind": r["kind"],
            "title": r["title"],
            "anchor": r["anchor"],
            "state": r["check_state"],
        }
        for r in store.conn.execute(
            "SELECT ref_id, kind, title, anchor, check_state FROM source_refs "
            "WHERE rec_id=? AND removed_at IS NULL ORDER BY ref_id",
            (rec_id,),
        )
    ]


def _exempt_plans(store):
    """The plan ids frozen as exempt by the v14 migration (8.5); empty on a
    store without the table."""
    if not store.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_exemptions'"
    ).fetchone():
        return set()
    return {r[0] for r in store.conn.execute("SELECT note_id FROM plan_exemptions")}


def _topic_of(store, kind, ident):
    """The topic a `raised-in` target belongs to: a topic itself, or the topic
    of a document or an annotation; None otherwise. An Overview document
    (plan/evidence/result/analysis, NULL topic) and an annotation on one
    have no topic: the node simply has no group, never a crash or a
    ``topic:None`` group."""
    if kind == "topic":
        return ident
    if kind == "document":
        row = store.conn.execute(
            "SELECT topic_id, doc_kind FROM discussion_docs WHERE doc_id=?",
            (ident,),
        ).fetchone()
        if row is None or row[1] not in DISCUSSION_DOC_KINDS:
            return None
        return row[0] or None
    table, column = {
        "annotation": ("annotations", "id"),
    }.get(kind, (None, None))
    if table is None:
        return None
    row = store.conn.execute(
        f"SELECT topic_id FROM {table} WHERE {column}=?", (ident,)
    ).fetchone()
    return row[0] if row and row[0] else None


def _describe(store, nodes, links):
    """The details of each node (spec 9.1), for the page to group by and show:
    `group` (a Ruling's set, otherwise the topic the record was raised in, or
    None), `sourceCount` (the live source references it cites) and `raisedIn`
    (the targets of its `raised-in` links, which are not drawn)."""
    sets = {
        r["rec_id"]: r["set_key"]
        for r in store.conn.execute("SELECT rec_id, set_key FROM rulings")
    }
    counts = {
        r["rec_id"]: r["n"]
        for r in store.conn.execute(
            "SELECT rec_id, count(*) AS n FROM source_refs "
            "WHERE removed_at IS NULL GROUP BY rec_id"
        )
    }
    raised = {}
    for link in links:
        if link["rel"] == "raised-in":
            raised.setdefault(link["src"], []).append(
                (link["dst"], link["dst_kind"])
            )
    for node in nodes.values():
        targets = raised.get(node["id"], [])
        node["raisedIn"] = [dst for dst, _ in targets]
        node["sourceCount"] = counts.get(node["id"], 0)
        group = sets.get(node["id"])
        if group is None:
            group = next(
                (
                    topic
                    for dst, kind in targets
                    if (topic := _topic_of(store, kind, dst))
                ),
                None,
            )
        node["group"] = group


def build(store, *, include_all=False, with_sources=False):
    """`{nodes, edges, orphans}` from the records and their live links.

    A node is a Ruling (proposed or in force), a Decision (open, decided or
    under review), an open Question, an open or realized Risk, a recorded
    Finding, or a Plan that is not exempt (8.5) and that a live link touches
    (its `tests` and `produced` links). Superseded, withdrawn, retired,
    rejected and retracted records are left out unless `include_all`. An
    edge is a live link whose two ends are both nodes; `raised-in` is not
    drawn. `orphans` are the nodes without an edge; they are the records
    `methodology check` reports as METHOD.ORPHAN. Each node carries `group`,
    `sourceCount` and `raisedIn` (`_describe`); with `with_sources` it also
    carries `sources`: the read-only references it cites, as leaves that are
    neither nodes nor counted as edges.
    """
    nodes = _nodes(store, include_all)
    links = _links(store)
    exempt = _exempt_plans(store)
    for link in links:
        if link["rel"] in _NOT_DRAWN:
            continue
        for end, kind, title in (
            (link["src"], link["src_kind"], link["src_title"]),
            (link["dst"], link["dst_kind"], link["dst_title"]),
        ):
            if kind == "plan" and end not in nodes and end not in exempt:
                nodes[end] = {
                    "id": end,
                    "kind": "plan",
                    "title": _short(title or end),
                    "state": "linked",
                }
    _describe(store, nodes, links)
    edges = []
    for link in links:
        if link["rel"] in _NOT_DRAWN:
            continue
        if link["src"] in nodes and link["dst"] in nodes:
            edges.append(
                {
                    "id": link["link_id"],
                    "src": link["src"],
                    "dst": link["dst"],
                    "rel": link["rel"],
                    "label": link["rel"],
                }
            )
    connected = {e["src"] for e in edges} | {e["dst"] for e in edges}
    order = {kind: i for i, kind in enumerate(LAYERS)}
    listed = sorted(nodes.values(), key=lambda n: (order[n["kind"]], n["id"]))
    if with_sources:
        for node in listed:
            plan = node["kind"] == "plan"
            node["sources"] = [] if plan else _sources(store, node["id"])
    return {
        "nodes": listed,
        "edges": edges,
        "orphans": [n["id"] for n in listed if n["id"] not in connected],
    }


# Mermaid reads `#name;` and `#number;` inside a label as an entity, and `>`
# can end an arrow; both are written as numeric entities so the label shows
# the text that was recorded.
_MERMAID_ENTITIES = {"#": "#35;", "<": "#60;", ">": "#62;"}


def _mermaid_label(node):
    text = f"{node['id']}: {node['title']}"
    text = re.sub(r"[#<>]", lambda m: _MERMAID_ENTITIES[m.group()], text)
    return re.sub(r'["\[\]{}|]', "'", text)


def mermaid(data):
    """The map as a Mermaid flowchart. Node names are positional, so record ids
    never need escaping."""
    names = {n["id"]: f"n{i}" for i, n in enumerate(data["nodes"], 1)}
    lines = ["flowchart TD"]
    for node in data["nodes"]:
        lines.append(f'    {names[node["id"]]}["{_mermaid_label(node)}"]')
    for edge in data["edges"]:
        arrow = "-.->" if edge["rel"] == "contradicts" else "-->"
        lines.append(
            f"    {names[edge['src']]} {arrow}|{edge['label']}| {names[edge['dst']]}"
        )
    return "\n".join(lines) + "\n"


def archive(store):
    """The older hand-made maps, read only: each topic's map nodes and live
    edges, and the roadmap's subjects and nodes. Empty lists where the older
    tables hold nothing."""
    conn = store.conn
    topics = []
    for topic in conn.execute(
        "SELECT topic_id, title FROM discussion_topics ORDER BY topic_id"
    ):
        nodes = [
            {
                "id": r["node_id"],
                "kind": r["kind"],
                "statement": r["statement"],
                "state": r["own_status"],
            }
            for r in conn.execute(
                "SELECT node_id, kind, statement, own_status FROM map_nodes "
                "WHERE topic_id=? ORDER BY rowid",
                (topic["topic_id"],),
            )
        ]
        if not nodes:
            continue
        edges = [
            dict(r)
            for r in conn.execute(
                "SELECT src, rel, dst FROM map_edges WHERE topic_id=? "
                "AND removed_round IS NULL ORDER BY rowid",
                (topic["topic_id"],),
            )
        ]
        topics.append(
            {
                "topic": topic["topic_id"],
                "title": topic["title"],
                "nodes": nodes,
                "edges": edges,
            }
        )
    subjects = [
        {"id": r["subject_id"], "title": r["title"]}
        for r in conn.execute(
            "SELECT subject_id, title FROM roadmap_subjects ORDER BY ordinal"
        )
    ]
    roadmap = []
    for r in conn.execute(
        "SELECT node_id, subject_id, kind, statement, own_status, node_date, "
        "deps_json FROM roadmap_nodes ORDER BY rowid"
    ):
        try:
            deps = json.loads(r["deps_json"] or "[]")
        except ValueError:
            deps = []
        roadmap.append(
            {
                "id": r["node_id"],
                "subject": r["subject_id"],
                "kind": r["kind"],
                "statement": r["statement"],
                "state": r["own_status"],
                "date": r["node_date"],
                "deps": deps if isinstance(deps, list) else [],
            }
        )
    return {"topics": topics, "roadmap": {"subjects": subjects, "nodes": roadmap}}

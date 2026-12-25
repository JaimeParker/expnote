"""Document annotations that wait for the agent (`documentAnnotations`).

Two kinds of document carry annotations that are not part of a methodology
round, and both land here and nowhere else:

* a project's Overview documents (plan, evidence, result, analysis;
  `topic_id IS NULL`), in the project's own annotation store;
* a Runs workspace document (`runs_doc`), in that workspace's sidecar
  `annotations.sqlite` (`runs_docs`).

An item is an annotation the user published that the agent owes the next move
on (`annotation_awaiting` says `agent`). The methodology topic queues
(`asks`, `batches`, ...) are separate and never include these. Reads open the
sidecars read-only: asking never creates a file.
"""

from __future__ import annotations

import sqlite3

from expnote.research import agent_products, discussions, runs_docs
from expnote.research.annotation_outcomes import intent_of
from expnote.research.annotation_store import (
    RUNS_DOC_KIND,
    annotation_awaiting,
    awaiting_agents,
    replies_by_annotation,
)
from expnote.research.doc_kinds import OVERVIEW_DOC_KINDS
from expnote.research.errors import ResearchError

PREVIEW = 160


def _one_line(text):
    return " ".join(str(text or "").split())[:PREVIEW]


def _replies(store, ids):
    grouped: dict[str, list] = {}
    if not ids:
        return grouped
    marks = ",".join("?" for _ in ids)
    for reply in store.conn.execute(
        f"SELECT * FROM annotation_replies WHERE annotation_id IN ({marks}) "
        "ORDER BY annotation_id, reply_id",
        ids,
    ):
        grouped.setdefault(reply["annotation_id"], []).append(dict(reply))
    return grouped


def awaiting_agent(store, kinds, product=None):
    """`(annotation row, doc row, awaiting agents)` awaiting the agent on
    documents of `kinds` that belong to no topic, oldest first. With `product`,
    the threads awaiting that product (or any agent) instead."""
    marks = ",".join("?" for _ in kinds)
    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT a.* FROM annotations a JOIN discussion_docs d "
            "ON d.doc_id=a.doc_id "
            "WHERE a.visibility='published' AND a.topic_id IS NULL "
            f"AND d.topic_id IS NULL AND d.doc_kind IN ({marks}) "
            "AND a.status NOT IN ('settled','dismissed') "
            "ORDER BY d.doc_kind, d.doc_id, a.number",
            list(kinds),
        )
    ]
    replies = replies_by_annotation(store, [r["id"] for r in rows])
    docs = {d["doc_id"]: d for d in store.rows("discussion_docs")}
    out = []
    for row in rows:
        thread = replies.get(row["id"], [])
        agents = awaiting_agents(row, thread)
        if (
            agent_products.awaits(product, agents)
            if product
            else annotation_awaiting(row, thread) == "agent"
        ):
            out.append((row, docs[row["doc_id"]], agents))
    return out


def _item(row, doc, agents, *, source, workspace=None, project=None):
    fields = discussions.annotation_address_fields(row)
    item = {
        "id": row["id"],
        "address": fields["address"],
        "label": fields["label"],
        "source": source,
        "docId": row["doc_id"],
        "docKind": doc["doc_kind"],
        "docTitle": doc["title"],
        "docRef": doc.get("note_uid") or doc["slug"],
        "versionSeq": row["version_seq"],
        "status": row["status"],
        "intent": intent_of(row),
        "ask": bool(row.get("ask")),
        "awaiting": "agent",
        "awaitingAgents": agents,
        "author": agent_products.author_object(row),
        "createdAt": row["created_at"],
        "preview": _one_line(row["body"]),
        "body": row["body"],
        "workspace": workspace,
    }
    if source == "project" and project:
        item["reply"] = (
            f"expnote methodology reply {fields['address']} --project {project} "
            "--body-file <file> --agent <model> --apply"
        )
    return item


def project_items(store, project=None, product=None):
    """The project's Overview annotations awaiting the agent."""
    return [
        _item(row, doc, agents, source="project", project=project)
        for row, doc, agents in awaiting_agent(store, OVERVIEW_DOC_KINDS, product)
    ]


def _live_doc_ids(root, state_dir):
    """The ids of the workspace's live (not deleted) Runs documents, read from
    a read-only connection that never upgrades the database; None when the
    database cannot be read that way."""
    try:
        conn = runs_docs.open_runs_readonly(root, state_dir)
    except ResearchError:
        return None
    try:
        return {
            r[0] for r in conn.execute("SELECT id FROM docs WHERE deleted_at IS NULL")
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def workspace_items(root, state_dir, name=None, *, warnings=None, product=None):
    """A workspace sidecar's Runs-document annotations awaiting the agent.

    Only annotations of a document that is still live in the workspace's
    `expnote.sqlite` are listed: one whose document was soft-deleted (or is
    gone) is dropped. A workspace database that cannot be read read-only (a
    legacy one is never upgraded here) lists nothing and adds a warning to
    `warnings`."""
    with runs_docs.open_readonly(state_dir) as store:
        if store is None:
            return []
        found = awaiting_agent(store, (RUNS_DOC_KIND,), product)
    if not found:
        return []
    live = _live_doc_ids(root, state_dir)
    if live is None:
        if warnings is not None:
            warnings.append(
                {
                    "code": "WORKSPACE_UNREADABLE",
                    "message": f"workspace {name or state_dir}: its database cannot "
                    "be read without upgrading it; its document annotations are "
                    "not listed",
                }
            )
        return []
    return [
        _item(row, doc, agents, source="workspace", workspace=name)
        for row, doc, agents in found
        if str(doc.get("file_key", "")).removeprefix(runs_docs.file_key("")) in live
    ]


def linked_workspace_items(project_id, *, warnings=None, product=None):
    """Items of every registered workspace the project links to (an unreachable
    or unregistered workspace is skipped, not an error: this is a read for the
    agent's turn)."""
    import typer

    from expnote.research.registry import open_project
    from expnote.workspace import list_workspaces, resolve_workspace

    try:
        names = set(open_project(project_id).entry.workspaces)
        registered = {str(row["name"]) for row in list_workspaces()}
    except (ResearchError, OSError):
        return []
    items = []
    for name in sorted(names & registered):
        try:
            context = resolve_workspace(workspace=name)
        except (typer.BadParameter, OSError, ResearchError):
            continue
        items.extend(
            workspace_items(
                context.root,
                context.workspace_dir,
                name,
                warnings=warnings,
                product=product,
            )
        )
    return items


def collect(store, project_id=None, *, warnings=None, product=None):
    """Project items first, then each linked workspace's."""
    items = project_items(store, project_id, product)
    if project_id:
        items += linked_workspace_items(
            project_id, warnings=warnings, product=product
        )
    return items

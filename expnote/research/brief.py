"""The project brief: one read-only look an agent takes at the start of a turn.

`build_brief` reuses the project home (`home.build_home`), the methodology home,
status, queue and inbox, the linked workspaces' run, doc, benchmark and
collection state, and the first three next steps. Nothing is written: linked
workspaces open `mode=ro` (a legacy schema is reported, never upgraded) and a
pending two-store recovery is refused rather than run. With `fast` the
vault-wide checks, the doctor and `view.checks()` itself are skipped.
"""

from __future__ import annotations

import sqlite3

from expnote.research.errors import ResearchError
from expnote.research.home import build_home
from expnote.research.index import linked_workspaces
from expnote.research.refs import refuse_pending_recovery
from expnote.research.runs import (
    never_migrate,
    stale_running_runs,
    workspace_connections,
)
from expnote.research.view import ProjectView

NEXT_STEPS = 3
RECENT_RUNS = 3
# Sections of `build_home` the brief replaces with richer ones or does not need.
HOME_DROPPED = ("runs", "display")


def build_brief(view: ProjectView, *, fast: bool = False) -> tuple[dict, list[dict]]:
    """(brief data, warnings) for one project."""
    refuse_pending_recovery(view.project_id)
    with never_migrate():
        return _build(view, fast)


def _build(view: ProjectView, fast: bool) -> tuple[dict, list[dict]]:
    home, warnings = build_home(view, fast=fast)
    data = {k: v for k, v in home.items() if k not in HOME_DROPPED}
    data["methodology"], method_warnings = _methodology(view)
    data["workspaces"], ws_warnings = _workspaces(view)
    steps, step_warnings = _next_steps(view, fast)
    data["nextSteps"] = steps["steps"][:NEXT_STEPS]
    data["waiting"] = {
        "owner": steps["waiting"]["owner"],
        "count": steps["waiting"]["count"],
    }
    return data, [*warnings, *method_warnings, *ws_warnings, *step_warnings]


def _next_steps(view: ProjectView, fast: bool) -> tuple[dict, list[dict]]:
    from expnote.research.todos import next_steps

    return next_steps(view, fast=fast)


def _methodology(view: ProjectView) -> tuple[dict, list[dict]]:
    """Counts of the methodology store: status, the user's queue and the inbox."""
    from expnote.research import methodology_views as mv
    from expnote.research.annotation_store import store_path
    from expnote.research.methodology_cli import (
        _readonly_preview_store,
        inbox_data,
        status_data,
    )

    empty = {
        "present": False,
        "status": None,
        "queue": None,
        "inbox": None,
        "writingRules": [],
        "topics": [],
    }
    if not store_path(view.project_id).is_file():
        return empty, []
    try:
        with _readonly_preview_store(view.project_id) as store:
            status = status_data(store)
            inbox = inbox_data(store, project=view.project_id)
            queue = mv.queue_counts(store)
            topics = [
                {"id": t["topic_id"], "title": t["title"], "status": t["status"]}
                for t in store.rows("discussion_topics")
            ]
    except (ResearchError, sqlite3.Error, OSError) as error:
        return empty, [{"code": "BRIEF_METHODOLOGY_UNAVAILABLE", "message": str(error)}]
    warnings = list(status.get("warnings", []))
    summary = {
        "present": True,
        "status": {k: v for k, v in status.items() if k != "warnings"},
        "queue": queue,
        "inbox": {
            "asks": len(inbox["asks"]),
            "batches": len(inbox["batches"]),
            "uninstructed": len(inbox["uninstructed"]),
            "followUps": len(inbox["followUps"]),
            "answers": len(inbox["answers"]),
            "review": len(inbox["review"]),
            "cursor": inbox["cursor"],
        },
        "writingRules": inbox["writingRules"],
        "topics": topics,
    }
    return summary, warnings


def _workspaces(view: ProjectView) -> tuple[list[dict], list[dict]]:
    names = linked_workspaces(view.context)
    if not names:
        return [], []
    stale, _ = stale_running_runs(names)
    out, warnings = [], []
    with workspace_connections(names) as (connections, problems):
        for name in names:
            conn = connections.get(name)
            if conn is None:
                reason = problems.get(name, "unavailable")
                out.append({"name": name, "available": False, "reason": reason})
                warnings.append(
                    {
                        "code": "RUNS_UNAVAILABLE",
                        "message": f"workspace {name}: {reason}",
                    }
                )
                continue
            try:
                out.append(
                    _one_workspace(
                        name, conn, [s for s in stale if s["workspace"] == name]
                    )
                )
            except sqlite3.Error as error:
                out.append({"name": name, "available": False, "reason": str(error)})
                warnings.append(
                    {
                        "code": "RUNS_UNAVAILABLE",
                        "message": f"workspace {name}: {error}",
                    }
                )
    return out, warnings


def _count(conn, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]


def _one_workspace(name: str, conn, stale: list[dict]) -> dict:
    from expnote.research.runs import one_line

    by_status = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT status, COUNT(*) FROM runs WHERE deleted_at IS NULL "
            "GROUP BY status ORDER BY status"
        )
    }
    recent = [
        {
            "id": row["id"],
            "status": row["status"],
            "topic": row["topic"],
            "result": one_line(row["result"]),
            "updatedAt": row["updated_at"],
        }
        for row in conn.execute(
            "SELECT r.id, r.status, r.result, r.updated_at, "
            "COALESCE(t.title, '') AS topic FROM runs r "
            "LEFT JOIN topics t ON t.id = r.topic_id WHERE r.deleted_at IS NULL "
            "ORDER BY r.updated_at DESC, r.id LIMIT ?",
            (RECENT_RUNS,),
        )
    ]
    return {
        "name": name,
        "available": True,
        "runs": {"total": sum(by_status.values()), "byStatus": by_status},
        "recent": recent,
        "staleRuns": [
            {"id": s["runId"], "topic": s["topic"], "ageDays": s["ageDays"]}
            for s in stale
        ],
        "docs": _count(conn, "SELECT COUNT(*) FROM docs WHERE deleted_at IS NULL"),
        "benchmarks": _count(
            conn, "SELECT COUNT(*) FROM benchmarks WHERE deleted_at IS NULL"
        ),
        "collections": _count(
            conn, "SELECT COUNT(*) FROM collections WHERE deleted_at IS NULL"
        ),
    }


# ---- shapes for the CLI ------------------------------------------------------------


def short_brief(data: dict) -> dict:
    """The counts only: what fits in a few lines."""
    plans = data["plans"]
    methodology = data["methodology"]
    return {
        "project": data["project"],
        "today": data["today"],
        "plans": {"total": plans["total"], "byStatus": plans["byStatus"]},
        "decisionsAwaiting": len(data["decisions"]["awaiting"]),
        "todos": {k: data["todos"][k] for k in ("total", "user", "agent")},
        "methodology": {
            "present": methodology["present"],
            "queue": (methodology["queue"] or {}).get("count", 0),
        },
        "workspaces": [
            {
                "name": w["name"],
                "available": w["available"],
                "runs": w.get("runs", {}).get("byStatus", {}),
                "staleRuns": len(w.get("staleRuns", [])),
            }
            for w in data["workspaces"]
        ],
        "nextSteps": [
            {k: s[k] for k in ("order", "kind", "ref", "message")}
            for s in data["nextSteps"]
        ],
    }


def brief_text(data: dict) -> str:
    """Human rendering of a full or a short brief: one line per fact."""
    short = "decisionsAwaiting" in data
    view = data if short else short_brief(data)
    project, plans = view["project"], view["plans"]
    lines = [f"Project {project['id']} ({project['name']}) \u2014 {view['today']}"]
    by_status = ", ".join(f"{k}={v}" for k, v in plans["byStatus"].items()) or "none"
    lines.append(f"Plans: {plans['total']} ({by_status})")
    todos = view["todos"]
    lines.append(f"Decisions awaiting the user: {view['decisionsAwaiting']}")
    lines.append(
        f"TODOs: {todos['total']} (user {todos['user']}, agent {todos['agent']})"
    )
    if view["methodology"]["present"]:
        lines.append(f"Methodology queue: {view['methodology']['queue']}")
    for ws in view["workspaces"]:
        if not ws["available"]:
            lines.append(f"Workspace {ws['name']}: unavailable")
            continue
        counts = ", ".join(f"{k}={v}" for k, v in ws["runs"].items()) or "no runs"
        lines.append(f"Workspace {ws['name']}: {counts}; stale {ws['staleRuns']}")
    if not short and data["doctor"].get("skipped"):
        lines.append("Checks and doctor: skipped (--fast)")
    steps = view["nextSteps"]
    lines.append("Next steps:" if steps else "Next steps: none")
    for step in steps:
        lines.append(
            f"  {step['order']}. [{step['kind']}] {step['ref']}: {step['message']}"
        )
    return "\n".join(lines)

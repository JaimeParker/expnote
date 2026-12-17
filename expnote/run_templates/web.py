"""`/api/run-templates` router and payload helpers (contract 7.1, 7.2)."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote, urlparse

from fastapi import APIRouter

from expnote.db import paths_for, readonly_transaction
from expnote.run_templates import (
    DEFAULT_TEMPLATE_ID,
    Catalog,
    TopicTemplate,
    load_catalog,
    topic_counts,
    topic_template,
)
from expnote.run_templates.fields import field_types

if TYPE_CHECKING:
    from expnote.ext_web import ExtContext

SCHEMA_VERSION = 1

# Contract 6.3: the extensions `/file` serves, and the type each is served as.
MEDIA_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".ogv": "video/ogg",
    ".pdf": "application/pdf",
}
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]+:")


def build_router(ctx: ExtContext) -> APIRouter:
    router = APIRouter()

    @router.get("/api/run-templates")
    def api_run_templates(ws: str | None = None) -> dict[str, Any]:
        root, state_dir, _ = ctx.workspace_for(ws)
        workspace_dir = paths_for(root, state_dir).state_dir
        catalog = load_catalog(workspace_dir)
        try:
            with readonly_transaction(root, state_dir=state_dir) as conn:
                counts = topic_counts(conn, catalog)
        except sqlite3.Error:
            counts = {}
        templates = []
        for entry in catalog.sorted_entries():
            row = entry.listing()
            row["topics"] = counts.get(entry.id, 0)
            templates.append(row)
        return {
            "schema_version": SCHEMA_VERSION,
            "default": DEFAULT_TEMPLATE_ID,
            "templates": templates,
            "field_types": [{"id": ft.id} for ft in field_types()],
            "errors": catalog.errors,
        }

    return router


# ---- additive payload keys (contract 7.2) ------------------------------------


class TemplateIds:
    """Which template each topic renders with, resolved once per request."""

    def __init__(self, workspace_dir: Path | None) -> None:
        self.workspace_dir = workspace_dir
        self._catalog: Catalog | None = None
        self._shown: dict[str | None, TopicTemplate] = {}

    def shown(self, requested: str | None) -> TopicTemplate:
        requested = requested or None
        if requested not in self._shown:
            if self._catalog is None:
                self._catalog = load_catalog(self.workspace_dir)
            self._shown[requested] = topic_template(requested, self._catalog)
        return self._shown[requested]

    def id_for(self, requested: str | None) -> str:
        if not requested:
            return DEFAULT_TEMPLATE_ID  # nothing to read for an untemplated topic
        return self.shown(requested).id


def template_column(conn: sqlite3.Connection) -> str:
    """`topics.template`, or NULL for a workspace from before the column."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(topics)")}
    return "topics.template" if "template" in columns else "NULL"


def status_counts_by_template(
    conn: sqlite3.Connection, workspace_dir: Path | None
) -> list[dict[str, Any]]:
    """Runs per (template id, status): the Runs home picks each status's tone."""
    ids = TemplateIds(workspace_dir)
    counts: dict[tuple[str, str], int] = {}
    for row in conn.execute(
        f"""
        SELECT {template_column(conn)} AS template, runs.status AS status,
            COUNT(*) AS count
        FROM runs JOIN topics ON topics.id = runs.topic_id
        WHERE runs.deleted_at IS NULL AND topics.deleted_at IS NULL
        GROUP BY template, runs.status
        """
    ):
        key = (ids.id_for(row["template"]), row["status"])
        counts[key] = counts.get(key, 0) + row["count"]
    return [
        {"template_id": template_id, "status": status, "count": count}
        for (template_id, status), count in sorted(counts.items())
    ]


def annotate_rows(
    rows: list[dict[str, Any]], workspace_dir: Path | None
) -> list[dict[str, Any]]:
    """Replace each row's raw `template` with `template_id`."""
    ids = TemplateIds(workspace_dir)
    for row in rows:
        row["template_id"] = ids.id_for(row.pop("template", None))
    return rows


def benchmark_template_id(
    conn: sqlite3.Connection, benchmark_id: str, workspace_dir: Path | None
) -> str | None:
    """The one template every linked run shares, else None."""
    rows = conn.execute(
        f"""
        SELECT DISTINCT {template_column(conn)} AS template
        FROM benchmark_cells
        JOIN runs ON runs.id = benchmark_cells.run_id
        JOIN topics ON topics.id = runs.topic_id
        WHERE benchmark_cells.benchmark_id = ?
            AND benchmark_cells.deleted_at IS NULL
            AND runs.deleted_at IS NULL
        """,
        (benchmark_id,),
    ).fetchall()
    ids = TemplateIds(workspace_dir)
    shared = {ids.id_for(row["template"]) for row in rows}
    return shared.pop() if len(shared) == 1 else None


def annotate_run_detail(
    data: dict[str, Any], workspace_dir: Path | None, ws_key: str | None
) -> dict[str, Any]:
    requested = data.pop("template", None)
    shown = TemplateIds(workspace_dir).shown(requested) if requested else None
    data["template_id"] = shown.id if shown else DEFAULT_TEMPLATE_ID
    if shown is not None and shown.error:
        data["template_error"] = {"requested": requested, "message": shown.error}
    for artifact in data.get("artifacts") or []:
        media = media_for(artifact, str(data["id"]), ws_key)
        if media is not None:
            artifact["media"] = media
    return data


def media_for(
    artifact: dict[str, Any], run_id: str, ws_key: str | None
) -> dict[str, Any] | None:
    """How the page may show this artifact; no file is touched (contract 7.2)."""
    uri = str(artifact.get("uri") or "")
    lowered = uri.lower()
    if lowered.startswith(("http://", "https://")):
        return {"link": uri}
    if lowered.startswith("file:"):
        path = unquote(urlparse(uri).path)
    elif _SCHEME.match(uri):
        return None
    else:
        path = uri
    suffix = PurePosixPath(path.replace("\\", "/")).suffix.lower()
    run_part = quote(run_id, safe="")
    artifact_part = quote(str(artifact["id"]), safe="")
    url = f"/api/runs/{run_part}/artifacts/{artifact_part}/file"
    if ws_key:
        url += f"?ws={quote(ws_key, safe='')}"
    if suffix in MEDIA_MIME:
        mime = MEDIA_MIME[suffix]
        kind = "pdf" if mime == "application/pdf" else mime.split("/")[0]
        return {"url": url, "mime": mime, "kind": kind}
    if suffix == "":
        return {"url": url, "mime": None, "kind": "directory"}
    return None

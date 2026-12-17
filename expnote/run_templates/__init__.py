"""Run templates (contract: docs/design/run-templates.md).

A template is declarative JSON that extends today's run record with typed
metadata fields, labels, list columns and page sections. It is resolved in
layers (project > user > built-in) and read at call time. The base run record
and every stored key are unchanged; types validate and format, never rewrite.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from expnote.run_templates.fields import validate_value
from expnote.run_templates.resolve import (
    DEFAULT_TEMPLATE_ID,
    Catalog,
    TemplateNotFound,
    entry_or_error,
    load_catalog,
)
from expnote.run_templates.resolve import resolve as _resolve

__all__ = [
    "DEFAULT_TEMPLATE_ID",
    "Catalog",
    "TemplateNotFound",
    "TopicTemplate",
    "list_templates",
    "load_catalog",
    "resolve_template",
    "template_for_topic",
    "topic_counts",
    "topic_template",
    "validate_metadata",
]


def list_templates(workspace_dir: Path | None) -> list[dict[str, Any]]:
    """Every loadable template, sorted by id (`/api/run-templates` entries,
    without the per-workspace topic count)."""
    return [entry.listing() for entry in load_catalog(workspace_dir).sorted_entries()]


def resolve_template(
    template_id: str | None, workspace_dir: Path | None
) -> dict[str, Any]:
    """The resolved template; None or '' is the default. Raises TemplateNotFound."""
    return _resolve(template_id, workspace_dir).resolved


@dataclass(frozen=True)
class TopicTemplate:
    requested: str | None
    id: str
    resolved: dict[str, Any]
    error: str | None = None


def topic_template(requested: str | None, catalog: Catalog) -> TopicTemplate:
    """What a topic's `template` column renders as. An unknown, broken or
    abstract id falls back to the default and says why (contract 3.3)."""
    wanted = requested or DEFAULT_TEMPLATE_ID
    error: str | None = None
    try:
        entry = entry_or_error(catalog, wanted)
        if entry.abstract:
            error = f"template '{wanted}' is abstract; use one of its presets"
    except TemplateNotFound as exc:
        error = str(exc)
    if error is not None:
        entry = entry_or_error(catalog, DEFAULT_TEMPLATE_ID)
        return TopicTemplate(requested or None, entry.id, entry.resolved, error)
    return TopicTemplate(requested or None, entry.id, entry.resolved)


def template_for_topic(
    conn: Any, topic_id: str, workspace_dir: Path | None
) -> dict[str, Any]:
    """The resolved template a topic renders with (`ml-rl` when NULL/unresolved)."""
    row = conn.execute(
        "SELECT template FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()
    requested = row["template"] if row is not None else None
    return topic_template(requested, load_catalog(workspace_dir)).resolved


def _present(metadata: dict[str, Any], key: str) -> bool:
    return metadata.get(key) is not None


def validate_metadata(resolved: dict[str, Any], metadata: dict[str, Any]) -> list[str]:
    """Problems for a run's metadata against a resolved template (warnings only).

    Empty when the template has `validation: "off"` (the `ml-rl` default).
    """
    if resolved.get("validation", "warn") == "off":
        return []
    problems: list[str] = []
    for field in resolved.get("fields") or []:
        key = field["key"]
        if not _present(metadata, key):
            if field.get("required"):
                problems.append(f"{key}: required field is missing")
            continue
        problems += [f"{key}: {p}" for p in validate_value(metadata[key], field)]
        for other in field.get("requires") or []:
            if not _present(metadata, other):
                problems.append(f"{key}: also needs {other}")
    return problems


def topic_counts(conn: Any, catalog: Catalog) -> dict[str, int]:
    """Live topics per template id, counting each as the template it renders with."""
    try:
        rows = conn.execute(
            "SELECT template FROM topics WHERE deleted_at IS NULL"
        ).fetchall()
    except Exception:  # a workspace from before the `template` column
        rows = conn.execute(
            "SELECT NULL AS template FROM topics WHERE deleted_at IS NULL"
        ).fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        shown = topic_template(row["template"], catalog).id
        counts[shown] = counts.get(shown, 0) + 1
    return counts

"""The one registry of annotatable document kinds.

Discussion documents (`summary`, `report`, `note`) live in the methodology
root; Overview documents (`plan`, `evidence`, `result`, `analysis`) are vault
notes registered lazily in the annotation store. Every module that needs the
kind tuples, the hash-route prefix of a kind's page or the model class name
reads them here instead of repeating the literals.

This is a leaf module (no expnote imports) so any layer may import it.
"""

from __future__ import annotations

DISCUSSION_DOC_KINDS = ("summary", "report", "note")
OVERVIEW_DOC_KINDS = ("plan", "evidence", "result", "analysis")

# kind -> (page kind used by the GUI router, hash-route prefix, document class).
# `load_document` kinds are `methodology` plus the Overview kinds; discussion
# document rows all load through `MethodologyDoc`.
_PAGES = {
    "methodology": ("methodology", "methodology/doc", "MethodologyDoc"),
    "plan": ("plan", "plan", "PlanDoc"),
    "evidence": ("evidence", "ev", "EvidenceDoc"),
    "result": ("note", "note", "ResultDoc"),
    "analysis": ("note", "note", "AnalysisDoc"),
}
LOADABLE_KINDS = tuple(_PAGES)


def is_discussion_kind(kind) -> bool:
    return kind in DISCUSSION_DOC_KINDS


def is_overview_kind(kind) -> bool:
    return kind in OVERVIEW_DOC_KINDS


def page_kind(kind) -> str:
    """The GUI page kind of a document kind (a discussion kind is `methodology`)."""
    if kind in DISCUSSION_DOC_KINDS:
        kind = "methodology"
    entry = _PAGES.get(kind)
    return entry[0] if entry else str(kind)


def route_prefix(kind) -> str | None:
    """The in-app route prefix of a document kind's page, or None if unknown."""
    if kind in DISCUSSION_DOC_KINDS:
        kind = "methodology"
    entry = _PAGES.get(kind)
    return entry[1] if entry else None


def class_name(kind) -> str | None:
    entry = _PAGES.get(kind)
    return entry[2] if entry else None

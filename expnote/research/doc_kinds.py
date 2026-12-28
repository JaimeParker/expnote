"""The one registry of annotatable document kinds.

Methodology documents have one kind, `document`. A topic holds main documents
and their supplements: a supplement is a document that a main document owns
(`doc_supplements.owned`), so the difference is that link, never a stored kind.
Overview documents (`plan`, `evidence`, `result`, `analysis`) are vault
notes registered lazily in the annotation store. Every module that needs the
kind tuples, the hash-route prefix of a kind's page or the model class name
reads them here instead of repeating the literals.

This is a leaf module (no expnote imports) so any layer may import it.
"""

from __future__ import annotations

METHODOLOGY_DOC = "document"
# What a store before schema v31 (and an older backup) calls it.
RETIRED_DOC_KINDS = ("summary", "report", "note")
DISCUSSION_DOC_KINDS = (METHODOLOGY_DOC, *RETIRED_DOC_KINDS)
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

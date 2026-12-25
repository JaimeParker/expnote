"""Reader and run-record layout: no implicit, blank or overflowing grid tracks."""
from __future__ import annotations

import re
from pathlib import Path

from tests.research.test_plan_reader_columns import rules

STATIC = Path(__file__).parents[2] / "expnote/research/static"
RUNS = re.sub(
    r"/\*.*?\*/", "", (STATIC / "runs/runs.css").read_text(encoding="utf-8"), flags=re.S
)
RUNS_DOC = ".runs-view .runs-doc .doc-reader"
NOTE = ".note-page .doc-reader:not(.is-resizable):not(:has(> .annotation-panel))"


def runs_rules(css=RUNS):
    found: dict[str, str] = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for selector in selectors.split(","):
            found[selector.strip()] = found.get(selector.strip(), "") + body
    return found


def test_runs_doc_annotations_sit_under_the_document():
    # The reader-wide `grid-column: 3` would open an implicit track beside it.
    panel = runs_rules()[f"{RUNS_DOC} > .annotation-panel"]
    assert "grid-column: 2" in panel
    assert "position: static" in panel
    narrow = runs_rules(RUNS.split("@media (max-width: 1080px) {")[-1])
    assert "grid-column: 1" in narrow[f"{RUNS_DOC} > .annotation-panel"]
    for state in (".is-outline-hidden", ".is-no-outline"):
        panel = runs_rules()[f"{RUNS_DOC}{state} > .annotation-panel"]
        assert "grid-column: 1" in panel


def test_runs_doc_hide_contents_hides_the_side_outline():
    for state in (".is-outline-hidden", ".is-no-outline"):
        assert "display: none" in runs_rules()[f"{RUNS_DOC}{state} > .outline-side"]


def test_run_sections_track_cannot_outgrow_its_column():
    # A wide table's min-content would widen the implicit track and the page.
    sections = runs_rules()[".runs-view .run-sections"]
    assert "grid-template-columns: minmax(0, 1fr)" in sections


def test_note_reader_without_annotations_reserves_no_track_for_them():
    mid = rules("(min-width: 1100px)")
    assert "grid-template-columns: minmax(0, 1fr);" in mid[NOTE]
    wide = rules("(min-width: 1180px)")
    assert "grid-template-columns: 210px minmax(0, 1fr);" in wide[NOTE]
    for state in (".is-outline-hidden", ".is-no-outline"):
        selector = NOTE.replace(".doc-reader", f".doc-reader{state}")
        assert "grid-template-columns: minmax(0, 1fr);" in wide[selector]


def test_an_open_figure_review_drops_the_resizable_main_floor_and_handles():
    # The review's reading pane is about half the page: a 420px floor overflows it.
    text = (STATIC / "research.css").read_text(encoding="utf-8")
    found = runs_rules(re.sub(r"/\*.*?\*/", "", text, flags=re.S))
    reader = ".review-layout[data-open] .doc-reader.is-resizable"
    assert "--reader-main-min: 0px" in found[reader]
    assert "display: none" in found[f"{reader} > .reader-resize-handle"]
    floor = "minmax(var(--reader-main-min, 420px), 1fr)"
    templates = [
        body
        for selector, body in found.items()
        if selector.startswith(".doc-reader.is-resizable") and "grid-template" in body
    ]
    assert templates and all(floor in body for body in templates)

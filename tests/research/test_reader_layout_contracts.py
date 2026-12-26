"""Reader and run-record layout: no implicit, blank or overflowing grid tracks."""
from __future__ import annotations

import re
from pathlib import Path

from tests.research.test_plan_reader_columns import columns, rules

STATIC = Path(__file__).parents[2] / "expnote/research/static"
RUNS = re.sub(
    r"/\*.*?\*/", "", (STATIC / "runs/runs.css").read_text(encoding="utf-8"), flags=re.S
)
RUNS_DOC = ".runs-view .runs-doc .doc-reader.is-resizable"
FLOOR = "minmax(var(--reader-main-min, 420px), 1fr)"
NOTE = ".note-page .doc-reader:not(.is-resizable):not(:has(> .annotation-panel))"


def runs_rules(css=RUNS):
    found: dict[str, str] = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for selector in selectors.split(","):
            found[selector.strip()] = found.get(selector.strip(), "") + body
    return found


def test_runs_doc_annotations_sit_under_the_document_below_1400():
    # The base rule keeps the panel in the flow under the document, at every width.
    base = runs_rules()[".runs-view .runs-doc .doc-reader > .annotation-panel"]
    assert "position: static" in base and "max-height: none" in base
    mid = rules("(min-width: 1081px)", RUNS)
    assert columns(mid[RUNS_DOC]) == ["var(--reader-outline-w, 200px)", "12px", FLOOR]
    assert "column-gap: 0" in mid[RUNS_DOC] and "row-gap: 1.5rem" in mid[RUNS_DOC]
    for cell, column in (
        (".outline-side", 1),
        (".reader-resize-handle.is-outline", 2),
        (".discussion-main", 3),
        (".annotation-panel", 3),
    ):
        assert f"grid-column: {column}" in mid[f"{RUNS_DOC} > {cell}"], cell
    assert "display: block" in mid[f"{RUNS_DOC} > .reader-resize-handle.is-outline"]
    assert "display: none" in mid[f"{RUNS_DOC} > .reader-resize-handle.is-annotations"]
    for state in (".is-outline-hidden", ".is-no-outline"):
        reader = f"{RUNS_DOC}{state}"
        assert columns(mid[reader]) == [FLOOR]
        assert "grid-column: 1" in mid[f"{reader} > .discussion-main"]
        assert "grid-column: 1" in mid[f"{reader} > .annotation-panel"]
        assert "display: none" in mid[f"{reader} > .reader-resize-handle.is-outline"]


def test_runs_doc_annotations_sit_beside_the_document_and_stick_from_1400():
    wide = rules("(min-width: 1400px)", RUNS)
    assert columns(wide[RUNS_DOC]) == [
        "var(--reader-outline-w, 200px)",
        "12px",
        FLOOR,
        "12px",
        "var(--reader-annotations-w, 340px)",
    ]
    handle = wide[f"{RUNS_DOC} > .reader-resize-handle.is-annotations"]
    assert "display: block" in handle and "grid-column: 4" in handle
    panel = wide[f"{RUNS_DOC} > .annotation-panel"]
    assert "grid-column: 5" in panel and "position: sticky" in panel
    assert "top: calc(var(--bar-h) + 1rem)" in panel
    assert (
        "max-height: calc(100dvh - var(--bar-h) - 2rem)" in panel
        and "overflow-y: auto" in panel
    )
    for state in (".is-outline-hidden", ".is-no-outline"):
        reader = f"{RUNS_DOC}{state}"
        assert columns(wide[reader]) == [
            FLOOR,
            "12px",
            "var(--reader-annotations-w, 340px)",
        ]
        # The document keeps column 1 from the 1081px rules.
        for cell, column in (
            (".reader-resize-handle.is-annotations", 2),
            (".annotation-panel", 3),
        ):
            assert f"grid-column: {column}" in wide[f"{reader} > {cell}"], cell


def test_runs_doc_hidden_handles_stay_hidden():
    # runs.css outranks research.css (@layer runs), and its handle rules set
    # `display: block`. The Runs view's own `[hidden]` rule is `!important`, so it
    # beats them for every hidden node of the view, the handles included; a
    # handle-specific repeat would add nothing.
    rules = runs_rules()
    assert "display: none !important" in rules[".runs-view [hidden]"]
    assert f"{RUNS_DOC} > .reader-resize-handle[hidden]" not in rules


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
    families = (
        ".doc-reader.is-resizable",
        ".plan-page .doc-reader.is-resizable",
        RUNS_DOC,
    )
    templates = {
        selector: body
        for selector, body in {**found, **runs_rules()}.items()
        if selector.startswith(families) and "grid-template-columns" in body
    }
    assert {next(f for f in families if s.startswith(f)) for s in templates} == set(
        families
    )
    assert all(floor in body for body in templates.values()), templates


def test_a_figure_takes_its_width_from_the_rule_of_the_text():
    css = (STATIC / "research.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for box, width in ((".prose", "var(--measure)"), (".discuss-md", "none")):
        found = re.findall(re.escape(box) + r" > :is\((p, .*)\) \{([^}]*)\}", css)
        assert len(found) == 1, box
        tags, body = found[0]
        assert "figure" in tags.split(", ") and "div:where(.figure-block)" in tags
        assert f"max-inline-size: {width}" in body
    # No width of its own, which would win over the shared rule.
    own = re.findall(r"^\.prose figure \{([^}]*)\}", css, flags=re.M)
    assert len(own) == 1 and "inline-size" not in own[0]

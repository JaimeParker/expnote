"""Plan reader columns: CSS contracts per viewport range.

The plan reader is resizable (PlanDocPage.readerResize): the outline and the right
column (the rail above the annotations) are dragged by 12px handle tracks.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS = (Path(__file__).parents[2] / "expnote/research/static/research.css").read_text(
    encoding="utf-8"
)
READER = ".plan-page .doc-reader.is-resizable"
FLOOR = "minmax(var(--reader-main-min, 420px), 1fr)"
SIDE = "var(--reader-annotations-w, 480px)"
MID = "(min-width: 1100px) and (max-width: 1799.98px)"
WIDE = "(min-width: 1800px)"
TWO_UP = "(min-width: 1100px)"  # every width with a right column


def rules(query, css=CSS):
    """{selector: declarations} over every `@media <query>` block, comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found: dict[str, str] = {}
    head = "@media " + query + " {"
    start = css.find(head)
    while start != -1:
        depth, pos = 1, start + len(head)
        while depth:
            depth += {"{": 1, "}": -1}.get(css[pos], 0)
            pos += 1
        block = css[start + len(head) : pos - 1]
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
            for selector in selectors.split(","):
                found[selector.strip()] = found.get(selector.strip(), "") + body
        start = css.find(head, pos)
    return found


def columns(body):
    """Track list of the last grid-template-columns, one item per track."""
    value = re.findall(r"grid-template-columns:\s*([^;]+)", body)[-1].strip()
    return re.findall(r"[\w-]+\((?:[^()]|\([^()]*\))*\)|\S+", value)


def test_mid_width_shows_the_fold_instead_of_the_side_outline():
    mid = rules(MID)
    for cell in (
        ".outline-side",
        ".doc-outline-toggle",
        ".reader-resize-handle.is-outline",
    ):
        assert "display: none" in mid[f"{READER} > {cell}"], cell
    assert "display: block" in mid[".plan-page .doc-reader .outline-fold"]


def test_rail_and_annotations_stack_beside_the_document_after_one_handle():
    css = rules(TWO_UP)
    reader = css[READER]
    assert columns(reader) == [FLOOR, "12px", SIDE]
    assert "grid-template-rows: auto 1fr" in reader
    # The handle track replaces the column gap; the rail and panel keep their row gap.
    assert "column-gap: 0" in reader and "row-gap: 1.5rem" in reader
    main = css[f"{READER} > .discussion-main"]
    assert "grid-column: 1" in main and "grid-row: 1 / span 2" in main
    handle = css[f"{READER} > .reader-resize-handle.is-annotations"]
    assert "grid-column: 2" in handle and "grid-row: 1 / span 2" in handle
    rail = css[f"{READER} > .rail"]
    assert "grid-column: 3" in rail and "grid-row: 1;" in rail
    panel = css[f"{READER} > .annotation-panel"]
    assert "grid-column: 3" in panel and "grid-row: 2" in panel
    # Both stick in one column: the panel must stick below the tallest rail.
    assert "max-height: 55dvh" in rail
    assert "top: calc(var(--bar-h) + 32px + 55dvh)" in panel
    assert "max-height: calc(45dvh - var(--bar-h) - 88px)" in panel


def test_wide_is_outline_two_handles_body_and_one_right_column():
    wide = rules(WIDE)
    assert columns(wide[READER]) == [
        "var(--reader-outline-w, 210px)",
        "12px",
        FLOOR,
        "12px",
        SIDE,
    ]
    for cell, column in (
        (".outline-side", 1),
        (".reader-resize-handle.is-outline", 2),
        (".discussion-main", 3),
        (".reader-resize-handle.is-annotations", 4),
        (".rail", 5),
        (".annotation-panel", 5),
    ):
        assert f"grid-column: {column}" in wide[f"{READER} > {cell}"], cell
    for cell in (".outline-side", ".reader-resize-handle.is-outline"):
        assert "grid-row: 1 / span 2" in wide[f"{READER} > {cell}"], cell
    # The side outline and its toggle stay; the fold stays hidden.
    assert "display" not in wide[f"{READER} > .doc-outline-toggle"]
    assert ".plan-page .doc-reader .outline-fold" not in wide


def test_wide_toggle_row_sits_above_the_columns_and_the_handles_span_both_rows():
    # Explicit rows: without its own row the toggle auto-places below them all.
    wide = rules(WIDE)
    shown = f"{READER}:has(> .doc-outline-toggle)"
    assert "grid-template-rows: auto auto 1fr" in wide[shown]
    assert "grid-row: 1;" in wide[f"{READER} > .doc-outline-toggle"]
    for cell, row in (
        (".outline-side", "2 / span 2"),
        (".reader-resize-handle", "2 / span 2"),
        (".discussion-main", "2 / span 2"),
        (".rail", "2;"),
        (".annotation-panel", "3;"),
    ):
        assert f"grid-row: {row}" in wide[f"{shown} > {cell}"], cell


def test_wide_without_outline_is_body_handle_and_right_column():
    wide = rules(WIDE)
    for state in (".is-outline-hidden", ".is-no-outline"):
        reader = f"{READER}{state}"
        assert columns(wide[reader]) == [FLOOR, "12px", SIDE]
        assert "grid-column: 1" in wide[f"{reader} > .discussion-main"]
        assert (
            "grid-column: 2" in wide[f"{reader} > .reader-resize-handle.is-annotations"]
        )
        assert "grid-column: 3" in wide[f"{reader} > .rail"]
        assert "grid-column: 3" in wide[f"{reader} > .annotation-panel"]


def test_plan_templates_follow_the_shared_resizable_rules():
    # Equal-specificity ties with the shared `.doc-reader.is-resizable` rules go to
    # the plan, and no fixed plan template is left to fight them.
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert css.rindex("\n  .doc-reader.is-resizable") < css.index(READER)
    fixed = re.findall(
        r"\.plan-page \.doc-reader(?!\.is-resizable)[^{,]*\{[^}]*grid-template", css
    )
    assert fixed == []

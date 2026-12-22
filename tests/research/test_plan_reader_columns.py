"""Plan reader columns: CSS contracts per viewport range."""
from __future__ import annotations

import re
from pathlib import Path

CSS = (Path(__file__).parents[2] / "expnote/research/static/research.css").read_text(
    encoding="utf-8"
)
READER = ".plan-page .doc-reader"
MID = "(min-width: 1100px) and (max-width: 1799.98px)"
WIDE = "(min-width: 1800px)"
TWO_UP = "(min-width: 1100px)"  # every width with a right column


def rules(query):
    """{selector: declarations} over every `@media <query>` block, comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    found: dict[str, str] = {}
    head = "@media " + query + " {"
    start = css.find(head)
    while start != -1:
        depth, pos = 1, start + len(head)
        while depth:
            depth += {"{": 1, "}": -1}.get(css[pos], 0)
            pos += 1
        block = css[start + len(head):pos - 1]
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block):
            for selector in selectors.split(","):
                found[selector.strip()] = found.get(selector.strip(), "") + body
        start = css.find(head, pos)
    return found


def test_mid_width_shows_the_fold_instead_of_the_side_outline():
    mid = rules(MID)
    assert "display: none" in mid[f"{READER} > .outline-side"]
    assert "display: block" in mid[f"{READER} .outline-fold"]
    assert "display: none" in mid[f"{READER} > .doc-outline-toggle"]


def test_rail_and_annotations_stack_beside_the_document():
    css = rules(TWO_UP)
    assert "grid-template-rows: auto 1fr" in css[READER]
    main = css[f"{READER} > .discussion-main"]
    assert "grid-column: 1" in main and "grid-row: 1 / span 2" in main
    rail = css[f"{READER} > .rail"]
    assert "grid-column: 2" in rail and "grid-row: 1;" in rail
    panel = css[f"{READER} > .annotation-panel"]
    assert "grid-column: 2" in panel and "grid-row: 2" in panel
    # Both stick in one column: the panel must stick below the tallest rail.
    assert "max-height: 55dvh" in rail
    assert "top: calc(var(--bar-h) + 32px + 55dvh)" in panel
    assert "max-height: calc(45dvh - var(--bar-h) - 88px)" in panel


def columns(body):
    """Track list of the last grid-template-columns, one item per track."""
    value = re.findall(r"grid-template-columns:\s*([^;]+)", body)[-1].strip()
    return re.findall(r"[\w-]+\((?:[^()]|\([^()]*\))*\)|\S+", value)


def test_wide_is_outline_body_and_one_right_column():
    wide = rules(WIDE)
    assert len(columns(wide[READER])) == 3
    outline = wide[f"{READER} > .outline-side"]
    assert "grid-column: 1" in outline and "grid-row: 1 / span 2" in outline
    assert "grid-column: 2" in wide[f"{READER} > .discussion-main"]
    for cell in ("rail", "annotation-panel"):
        assert "grid-column: 3" in wide[f"{READER} > .{cell}"]
    # The side outline and its toggle stay; the fold stays hidden.
    assert "display" not in wide[f"{READER} > .doc-outline-toggle"]
    assert f"{READER} .outline-fold" not in wide


def test_wide_toggle_row_sits_above_the_columns():
    # Explicit rows: without its own row the toggle auto-places below them all.
    wide = rules(WIDE)
    shown = f"{READER}:has(> .doc-outline-toggle)"
    assert "grid-template-rows: auto auto 1fr" in wide[shown]
    assert "grid-row: 1;" in wide[f"{READER} > .doc-outline-toggle"]
    for cell, row in (("outline-side", "2 / span 2"), ("discussion-main", "2 / span 2"),
                      ("rail", "2;"), ("annotation-panel", "3;")):
        assert f"grid-row: {row}" in wide[f"{shown} > .{cell}"]


def test_wide_without_outline_is_body_and_right_column():
    wide = rules(WIDE)
    for state in (".is-outline-hidden", ":has(> .outline-side:empty)"):
        reader = f"{READER}{state}"
        assert len(columns(wide[reader])) == 2
        assert "210px" not in wide[reader]
        assert "grid-column: 1" in wide[f"{reader} > .discussion-main"]
        assert "grid-column: 2" in wide[f"{reader} > .rail"]
        assert "grid-column: 2" in wide[f"{reader} > .annotation-panel"]
    empty = f"{READER}:has(> .outline-side:empty)"
    assert "display: none" in wide[f"{empty} > .outline-side"]

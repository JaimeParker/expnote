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


def test_mid_width_stacks_rail_and_annotations_beside_the_document():
    mid = rules(MID)
    assert "grid-template-rows: auto 1fr" in mid[READER]
    main = mid[f"{READER} > .discussion-main"]
    assert "grid-column: 1" in main and "grid-row: 1 / span 2" in main
    rail = mid[f"{READER} > .rail"]
    assert "grid-column: 2" in rail and "grid-row: 1;" in rail
    panel = mid[f"{READER} > .annotation-panel"]
    assert "grid-column: 2" in panel and "grid-row: 2" in panel
    # Both stick in one column: the panel must stick below the tallest rail.
    assert "max-height: 55dvh" in rail
    assert "top: calc(var(--bar-h) + 32px + 55dvh)" in panel
    assert "max-height: calc(45dvh - var(--bar-h) - 88px)" in panel


def test_wide_annotations_share_the_document_row():
    # DOM order is main, rail, annotations: without dense flow the panel,
    # whose column precedes the rail's, drops to a row below the document.
    assert "grid-auto-flow: row dense" in rules(WIDE)[READER]


def test_wide_plan_without_headings_has_no_blank_outline_track():
    wide = rules(WIDE)
    empty = f"{READER}:has(> .outline-side:empty)"
    assert "210px" not in wide[empty]
    assert "display: none" in wide[f"{empty} > .outline-side"]
    assert "grid-column: 1" in wide[f"{empty} > .discussion-main"]
    assert "grid-column: 2" in wide[f"{empty} > .annotation-panel"]
    assert "grid-column: 3" in wide[f"{empty} > .rail"]

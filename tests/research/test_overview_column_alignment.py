"""Overview default layout: column bottoms stay aligned at wide widths."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSS_PATH = ROOT / "expnote" / "research" / "static" / "research.css"
WIDE_QUERIES = (
    "(min-width: 1100px) and (max-width: 1799.98px)",
    "(min-width: 1800px)",
)
COLUMNS = (".col-left", ".col-mid", ".col-right")


def media_block(css, query):
    start = css.index("@media " + query + " {")
    brace = css.index("{", start)
    depth = 0
    for pos in range(brace, len(css)):
        if css[pos] == "{":
            depth += 1
        elif css[pos] == "}":
            depth -= 1
            if depth == 0:
                return css[brace + 1:pos]
    raise AssertionError(query)


def rule_bodies(text):
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        yield m.group(1).strip(), m.group(2)


def grows(body):
    if re.search(r"flex-grow:\s*1\b", body):
        return True
    return bool(re.search(r"(?:^|[;\s])flex:\s*1\b", body))


def test_wide_overview_grid_stretches_columns():
    css = CSS_PATH.read_text(encoding="utf-8")
    for query in WIDE_QUERIES:
        block = media_block(css, query)
        bodies = [b for s, b in rule_bodies(block) if s == ".overview-grid"]
        assert bodies, query
        assert any(re.search(r"align-items:\s*stretch", b) for b in bodies), query
        assert not any(re.search(r"align-items:\s*start", b) for b in bodies), query


def test_wide_columns_are_flex_columns_with_growing_last_panel():
    css = CSS_PATH.read_text(encoding="utf-8")
    shared = media_block(css, "(min-width: 1100px)")
    col_bodies = [
        b for s, b in rule_bodies(shared)
        if all(c in s for c in COLUMNS) and ".overview-grid" in s
    ]
    assert col_bodies, "overview columns rule missing in min-width:1100px block"
    joined = " ".join(col_bodies)
    assert re.search(r"display:\s*flex", joined)
    assert re.search(r"flex-direction:\s*column", joined)
    assert re.search(r"gap:\s*16px", joined)


def test_last_panel_grows_scoped_to_overview_grid():
    css = CSS_PATH.read_text(encoding="utf-8")
    grow_selectors = [
        s for s, b in rule_bodies(css) if grows(b) and ":last-child" in s
    ]
    assert grow_selectors, "no last-child growth rule found"
    for column in COLUMNS:
        assert any(
            column in s and ".overview-grid" in s for s in grow_selectors
        ), column
        assert all(".overview-sections" not in s for s in grow_selectors)


def test_alternate_layouts_and_single_column_unchanged():
    css = CSS_PATH.read_text(encoding="utf-8")
    assert ".col-left, .col-mid, .col-right { display: contents; }" in css
    bodies = [
        b for s, b in rule_bodies(css)
        if ".overview-sections" in s and "overview-primary" in s
    ]
    assert bodies and any(re.search(r"align-items:\s*start", b) for b in bodies)
    assert not any(grows(b) for s, b in rule_bodies(css) if ".overview-sections" in s)


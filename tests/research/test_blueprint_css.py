"""CSS contracts of the Blueprint page that no Node run can see."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parents[2] / "expnote/research/static/research.css").read_text(
    encoding="utf-8"
)


def rule(selector: str) -> str:
    """The declarations of the first rule whose selector list is exactly `selector`."""
    for match in re.finditer(r"(?m)^([^{}\n@/][^{}]*)\{([^{}]*)\}", CSS):
        if selector in [s.strip() for s in match.group(1).split(",")]:
            return match.group(2)
    raise AssertionError(f"no rule for {selector}")


def test_comment_composer_is_bounded_and_the_send_button_is_compact():
    assert "max-inline-size: 48rem" in rule(".bp-comment-form")
    submit = rule(".bp-comment-submit")
    assert "flex: none" in submit
    assert "background: var(--accent)" in submit
    assert "width" not in submit.replace("inline-size", "")
    assert "justify-content: flex-end" in rule(".bp-comment-bar")


def test_comment_pill_has_a_draft_state():
    assert re.search(r'\.bp-comment-trigger\[data-draft="true"\]\s*\{[^}]*--amber', CSS)


def test_step_rows_use_a_fixed_track_grid():
    line = rule(".bp-step-line")
    assert "display: grid" in line
    assert "8.6rem" in line
    assert "cursor: pointer" in line


def test_flow_keeps_a_minimum_column_and_scrolls():
    assert "overflow-x: auto" in rule(".bp-flow")


def test_the_bars_that_end_a_page_have_one_disclosure_arrow():
    bars = ":is(.discuss-legacy, .discuss-glossary-agreed, .bp-records-fold)"
    closed = CSS.split(f"\n{bars} > summary::before {{")[1].split("}")[0]
    assert "rotate(-45deg)" in closed and "order: 1" in closed  # at the bar's end
    opened = CSS.split(f"\n{bars}[open] > summary::before {{")[1].split("}")[0]
    assert "rotate(45deg)" in opened


def test_the_page_foot_is_as_wide_as_the_text():
    foot = CSS.split("\n.doc-foot {")[1].split("}")[0]
    assert "max-inline-size: var(--measure)" in foot
    assert re.search(r"margin: \S+ auto", foot)


@pytest.mark.parametrize("selector", [".bp-comment-submit", ".bp-comment-trigger"])
def test_no_drop_shadow_on_the_comment_controls(selector):
    assert "box-shadow" not in rule(selector)


def test_compare_versions_counts_have_room_above_and_below():
    # Pickers, then the count chips, then the change list: each gets a 12px gap.
    panel = rule(".bp-diff-panel")
    assert "display: grid" in panel and "gap: 12px" in panel
    assert "gap: 12px" in rule(".bp-diff")

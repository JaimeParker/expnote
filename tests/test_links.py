from __future__ import annotations

import time

from expnote.links import render_html_run_links, render_obsidian_run_links


def test_obsidian_links_active_wikilinks_and_bare_ids():
    text = "compare [[run1]] with run2 and missing"

    rendered = render_obsidian_run_links(text, {"run1", "run2"})

    assert rendered == "compare [[run1]] with [[run2]] and missing"


def test_obsidian_does_not_link_deleted_or_missing_wikilinks():
    text = "compare [[deleted]] with active"

    rendered = render_obsidian_run_links(text, {"active"})

    assert rendered == "compare deleted with [[active]]"


def test_run_links_skip_code_urls_and_paths():
    text = (
        "`run1` https://example.test/run1 /tmp/run1 checkpoint-run1.pt "
        "plain run1\n\n```text\nrun1\n```"
    )

    rendered = render_obsidian_run_links(text, {"run1"})

    assert rendered == (
        "`run1` https://example.test/run1 /tmp/run1 checkpoint-run1.pt "
        "plain [[run1]]\n\n```text\nrun1\n```"
    )


def test_bare_links_ignore_short_ids():
    rendered = render_obsidian_run_links("[[a]] a run123", {"a", "run123"})

    assert rendered == "[[a]] a [[run123]]"


def test_html_links_wikilinks_and_bare_ids():
    text = "compare [[run1]] with run2 and [[missing]]"

    rendered = render_html_run_links(text, {"run1", "run2"})

    assert '<a href="#/run/run1" data-run-link="run1">run1</a>' in rendered
    assert '<a href="#/run/run2" data-run-link="run2">run2</a>' in rendered
    assert "[[missing]]" not in rendered
    assert "missing" in rendered


def test_bare_links_preserve_boundaries_for_nonstandard_ids():
    # Longest match at a position wins, even across a nonstandard id that
    # contains a boundary-class separator.
    assert (
        render_obsidian_run_links("abcd:extra end", {"abcd", "abcd:extra"})
        == "[[abcd:extra]] end"
    )
    assert (
        render_obsidian_run_links("ab:cdx ab:cd", {"ab:cd"}) == "ab:cdx [[ab:cd]]"
    )
    # Boundary-class neighbours (., /, -) block a bare match.
    text = "run-1 run-12 xrun-1 run-1.pt /run-1 run-1. (run-1)"
    assert render_obsidian_run_links(text, {"run-1", "run-12"}) == (
        "[[run-1]] [[run-12]] xrun-1 run-1.pt /run-1 run-1. ([[run-1]])"
    )
    # Unicode, spaces and regex-special characters survive as literal ids.
    assert (
        render_obsidian_run_links(
            "ünïcode-1 sp ace plus+sign",
            {"ünïcode-1", "sp ace", "plus+sign"},
        )
        == "[[ünïcode-1]] [[sp ace]] [[plus+sign]]"
    )


def test_html_bare_links_escape_nonstandard_ids():
    rendered = render_html_run_links("see x<y>zzzz end", {"x<y>zzzz"})
    assert 'href="#/run/x%3Cy%3Ezzzz"' in rendered
    assert 'data-run-link="x&lt;y&gt;zzzz"' in rendered
    assert "<y>" not in rendered


def test_bare_link_partition_tracks_mutated_active_set():
    active = {"run1"}
    assert render_obsidian_run_links("run1 run2", active) == "[[run1]] run2"
    active.add("run2")
    assert render_obsidian_run_links("run1 run2", active) == "[[run1]] [[run2]]"


def test_bare_run_link_rendering_scales_with_active_ids():
    active_ids = {f"run-{i:06d}-abcdef" for i in range(20_000)}
    text = " ".join(f"run-{i % 500:06d}-abcdef" for i in range(2_000))
    start = time.perf_counter()
    for _ in range(20):
        rendered = render_html_run_links(text, active_ids)
    elapsed = time.perf_counter() - start
    assert rendered.count("<a ") == 2_000
    # The former per-render alternation compile+scan took >0.1s per call at
    # this size (measured ~112ms); the token scan is two orders faster.
    assert elapsed < 1.0

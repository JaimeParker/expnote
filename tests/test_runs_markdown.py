"""Golden tests for the `runs_doc` Markdown profile (workspace Analysis / Docs)."""

from __future__ import annotations

import pytest  # noqa: F401  (imports turn the home guard on)

from expnote.research.render import (
    RESEARCH_FULL,
    RUNS_DOC,
    doc_asset_image_url,
    render_runs_markdown,
)
from expnote.web import render_doc_markdown, render_inline_text, render_markdown

RUNS = {"run1", "run2"}


def test_profiles_are_distinct_and_frozen():
    assert RUNS_DOC.name == "runs_doc" and RESEARCH_FULL.name == "research_full"
    assert RUNS_DOC.doc_charts and not RESEARCH_FULL.doc_charts
    assert not RUNS_DOC.strip_comments and RESEARCH_FULL.strip_comments


def test_raw_html_is_text_and_quotes_survive():
    rendered = render_markdown(
        "> quoted\n\n<script>alert(1)</script>\n\n`<b>`\n\n**ok**"
    )
    assert "<blockquote>" in rendered  # the old html.escape broke `>` quotes
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<code>&lt;b&gt;</code>" in rendered
    assert "<strong>ok</strong>" in rendered


def test_comments_and_task_lists_are_left_as_written():
    rendered = render_markdown("note <!-- keep -->\n\n- [ ] todo\n- [x] done")
    assert "&lt;!-- keep --&gt;" in rendered
    assert "[ ] todo" in rendered and "[x] done" in rendered


def test_math_is_stashed_for_katex_and_dollar_prose_is_not():
    rendered = render_markdown(
        "Set $HOME/$USER and cost $5 or $6.\n\n"
        "Inline $x^2$ and block:\n\n$$\\sum_i a_i$$"
    )
    assert "$HOME/$USER" in rendered
    assert "$5 or $6" in rendered
    assert (
        '<span class="math" data-display="0" data-math-index="0" data-tex="x^2">'
        in rendered
    )
    assert 'data-display="1"' in rendered
    assert "\\sum_i a_i" in rendered


def test_math_inside_code_is_literal():
    rendered = render_markdown("`$a$`\n\n```\n$b$\n```")
    assert 'class="math"' not in rendered
    assert "<code>$a$</code>" in rendered


def test_run_links_keep_the_legacy_anchor_shape():
    rendered = render_markdown(
        "compare [[run1]] with run2, [[missing]], `run1`, [run1](https://x.io) "
        "and https://h/run2 /tmp/run2",
        RUNS,
    )
    assert '<a href="#/run/run1" data-run-link="run1">run1</a>' in rendered
    assert '<a href="#/run/run2" data-run-link="run2">run2</a>' in rendered
    assert "<code>run1</code>" in rendered
    assert "[[missing]]" not in rendered and "missing" in rendered
    assert rendered.count("data-run-link") == 2
    assert "/tmp/run2" in rendered


def test_doc_chart_line_becomes_a_block_section():
    rendered = render_doc_markdown("Before\n\n{{ chart:eval_return }}\n\nAfter", RUNS)
    assert (
        '<section class="doc-chart" data-chart-id="eval_return">'
        '<div class="doc-chart-title"><code>eval_return</code></div>'
        '<div class="doc-chart-body">Loading chart...</div></section>'
    ) in rendered
    assert "<p><section" not in rendered
    assert "Before" in rendered and "After" in rendered


def test_doc_chart_is_skipped_in_code_headings_and_inline_text():
    text = (
        "```\n{{chart:in_code}}\n```\n\n"
        "# Title {{chart:in_heading}}\n\n"
        "see {{chart:inline}} here\n\n"
        "{{chart:real}}\n"
    )
    rendered = render_doc_markdown(text)
    assert rendered.count("doc-chart") == 3  # section class, title, body of `real`
    assert 'data-chart-id="real"' in rendered
    assert "{{chart:in_code}}" in rendered
    assert "{{chart:inline}}" in rendered
    assert "in_heading" in rendered and 'data-chart-id="in_heading"' not in rendered


def test_headings_carry_ids_for_the_outline_and_mermaid_fences_are_marked():
    rendered = render_doc_markdown("## Setup\n\n```mermaid\ngraph TD; A-->B\n```\n")
    assert '<h2 id="setup">Setup</h2>' in rendered
    assert 'class="language-mermaid"' in rendered


def test_images_resolve_to_the_doc_asset_endpoint():
    rendered = render_doc_markdown(
        "![curve](plots/a b.png) ![x](https://e.io/x.png) ![up](../secret.png)",
        doc_id="summary",
    )
    assert doc_asset_image_url("summary", "plots/a b.png") in rendered
    assert 'class="embed"' in rendered
    assert 'href="https://e.io/x.png"' in rendered  # a remote image is a link
    assert rendered.count("<img") == 1
    assert "../secret.png" not in rendered  # shown as text, never as an image
    assert 'class="wl missing"' in rendered


def test_unsafe_links_lose_their_href():
    rendered = render_markdown("[x](javascript:alert(1)) [y](#/doc/a) [z](/api/x)")
    assert "javascript" not in rendered.replace("link target is not allowed", "")
    assert 'href="#/doc/a"' in rendered and 'href="/api/x"' in rendered


@pytest.mark.parametrize(
    "target",
    ["/\\evil.com", "/%5Cevil.com", "/%5cevil.com", "//evil.com", "/%2F/evil.com"],
)
def test_slash_backslash_links_are_external_and_lose_their_href(target):
    rendered = render_markdown(f"[d]({target})")
    assert "href" not in rendered
    assert 'class="wl missing"' in rendered
    assert "evil.com" not in rendered.replace("link target is not allowed", "")


def test_inline_run_text_stays_light():
    html = render_inline_text("see run1\nnext **bold** <i>", RUNS)
    assert html == (
        'see <a href="#/run/run1" data-run-link="run1">run1</a><br>'
        "next **bold** &lt;i&gt;"
    )


def test_empty_input():
    assert render_runs_markdown("") == ""
    assert render_doc_markdown("   ") == ""

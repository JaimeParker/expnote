"""LaTeX math is kept away from Markdown and handed to the client as escaped TeX."""

from __future__ import annotations

import re

import pytest
from minivault import IMAGES_REL, build_vault, make_context

from expnote.research import render
from expnote.research.render import (
    MATH_RE,
)
from expnote.research.render import (
    render_inline_cells as _cells,
)
from expnote.research.render import (
    render_markdown as _markdown,
)
from expnote.research.view import open_view


def legacy_attributes(text):
    # Existing syntax assertions ignore the new metadata; the web tests assert it.
    return re.sub(r' data-(?:tex|math-index)="[^"]*"', "", text)


def render_markdown(*args, **kwargs):
    return legacy_attributes(_markdown(*args, **kwargs))


def render_inline_cells(*args, **kwargs):
    return [legacy_attributes(s) for s in _cells(*args, **kwargs)]


@pytest.fixture
def view(tmp_path):
    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        yield view


def inline(tex: str) -> str:
    return f'<span class="math" data-display="0">{tex}</span>'


def display(tex: str) -> str:
    return f'<span class="math" data-display="1">{tex}</span>'


def test_inline_math_survives_markdown_syntax(view):
    html = render_markdown(
        r"甲 $a*b*c$ 乙 $\{x\} \\ y$ 丙 $[a](b)$ 丁 $a<b$ 戊 $x_{a} + y_{b}$", view
    )
    assert inline("a*b*c") in html and "<em>" not in html
    assert inline(r"\{x\} \\ y") in html
    assert inline("[a](b)") in html and "<a " not in html
    assert inline("a&lt;b") in html
    assert inline("x_{a} + y_{b}") in html


def test_cjk_next_to_dollars_is_math(view):
    html = render_markdown(r"用 离线$Q_{off}$、在线 $Q_t$，按照 $\gamma$ 计算", view)
    assert inline("Q_{off}") in html and inline("Q_t") in html
    assert inline(r"\gamma") in html


@pytest.mark.parametrize(
    "text",
    [
        "set $OUT and $PATH first",
        "costs $5 and $6 later",
        "it is $x $ with a space",
        "it is $ x$ with a space",
        r"a literal \$5 here",
        "`echo $HOME$` in code",
        "spans\n\n$a\n\nb$ a blank line",
    ],
)
def test_dollars_that_are_not_math(view, text):
    assert 'class="math"' not in render_markdown(text, view)


def test_escaped_dollar_is_a_plain_dollar(view):
    html = render_markdown(r"price \$5 and $x$", view)
    assert "price $5 and" in html and inline("x") in html


def test_math_in_fenced_code_is_left_alone(view):
    html = render_markdown("```\n$a*b$\n```\n", view)
    assert 'class="math"' not in html and "$a*b$" in html


def test_display_blocks_on_own_lines_and_inline(view):
    html = render_markdown(
        '前文\n\n$$\n\\boxed{a} \\\\\nb*c*d\n$$\n\n- quote: "$$\\text{x}$$ 后"\n',
        view,
    )
    assert display("\\boxed{a} \\\\\nb*c*d") in html and "<em>" not in html
    assert display(r"\text{x}") in html and "<li>" in html


def test_escaped_pipe_in_a_table_row_is_a_pipe(view):
    html = render_markdown("| h | k |\n|---|---|\n| $\\|\\rho\\|$ | $a$ |\n", view)
    assert inline(r"|\rho|") in html and inline("a") in html
    assert html.count("<td>") == 2


def test_unescaped_pipe_splits_the_table_row_like_obsidian(view):
    html = render_markdown("| h | k |\n|---|---|\n| $a | b$ |\n", view)
    assert 'class="math"' not in html and html.count("<td>") == 2


def test_escaped_pipe_outside_tables_is_a_norm(view):
    assert inline(r"\|x\|") in render_markdown(r"norm $\|x\|$", view)


def test_table_cells_render_math(view):
    [cell] = render_inline_cells([r"$k_{\text{rec}}$<br>$C\|D$ **粗**"], view)
    assert inline(r"k_{\text{rec}}") + "<br>" + inline("C|D") in cell
    assert "<strong>粗</strong>" in cell


def test_tex_cannot_inject_markup(view):
    result = _markdown(r'$<script>alert(1)</script>" onload="x$', view)
    html = legacy_attributes(result)
    assert "<script" not in html
    assert inline('&lt;script&gt;alert(1)&lt;/script&gt;" onload="x') in html
    assert (
        'data-tex="&lt;script&gt;alert(1)&lt;/script&gt;&quot; onload=&quot;x"'
        in result
    )


def test_a_long_backtick_run_does_not_backtrack():
    # Python-Markdown's own backtick pattern is slow on such runs; this pins ours.
    import time

    start = time.monotonic()
    MATH_RE.sub("", "`" * 20000 + "\n\n" + "`a` $x$ " * 2000)
    assert time.monotonic() - start < 1


def test_display_math_in_a_blockquote_drops_the_markers(view):
    html = render_markdown("> [!note]\n> $$\n> a+b\n> > c\n> $$\n", view)
    assert display("a+b\nc") in html


def test_escaped_backslash_before_math_and_empty_display(view):
    html = render_markdown(r"x \\$a$ and $$ $$ end", view)
    assert inline("a") in html and "$$ $$" in html


def test_math_in_link_and_image_attributes_is_literal(view):
    result = _markdown(
        '[example](https://example.org/$x$ "$title$") '
        "[$label$](https://example.org/) "
        "![$alt$](https://example.org/$image$) "
        "[unsafe](javascript:$x$)",
        view,
    )
    assert 'href="https://example.org/$x$"' in result
    assert 'title="$title$"' in result
    assert 'data-tex="label"' in result
    assert 'href="https://example.org/$image$"' in result
    assert ">$alt$</a>" in result
    assert 'href="javascript:' not in result
    assert result.count('class="math"') == 1


def test_math_in_local_image_attributes_is_literal(tmp_path):
    root, proj = build_vault(tmp_path)
    (root / IMAGES_REL / "figure-$a&b$.png").write_bytes(b"png")
    with open_view(context=make_context(root, proj)) as view:
        result = _markdown('![$alt$](figure-$a&b$.png "$title$")', view)
    assert '<img alt="$alt$"' in result
    assert 'src="/api/research/projects/mockid/image/figure-%24a%26b%24.png"' in result
    assert 'title="$title$"' in result
    assert 'class="math"' not in result


@pytest.mark.parametrize(
    "marker,tag", [("-", "ul"), ("*", "ul"), ("+", "ul"), ("3.", "ol")]
)
def test_topic_tight_list_boundaries(view, marker, tag):
    source = (
        f"Question **with context**\n{marker} First $x$\n{marker} Second `code`\n"
        "    continued with *emphasis*\n"
        "    - nested\n"
        "Trailing prose $y$"
    )
    result = render.render_topic_markdown(source, view)
    opening = '<ol start="3">' if tag == "ol" else "<ul>"
    assert f"<p>Question <strong>with context</strong></p>\n{opening}" in result
    assert f"</{tag}>\n<p>Trailing prose" in result
    assert result.count("<li>") >= 2
    assert "continued with <em>emphasis</em>" in result
    assert result.count('class="math"') == 2
    assert opening not in _markdown(source, view)


def test_topic_lists_preserve_fences_display_math_tables_and_quotes(view):
    source = (
        "Intro\n- One\n- Two\nAfter\n"
        "1. Three\nEnd\n\n"
        "````text\ncode $z$\n- literal\n```\n````\n"
        "~~~\ncode\n1. literal\n~~~\n\n"
        "    code\n    - literal $z$\n\n"
        "    $$\n    - still code\n    $$\n\n"
        "$$\n- x\n+ y\n$$\n\n"
        "| Heading | Other |\n|---|---|\n| $z$ | row |\n\n"
        "> quote\n> - line\n\n"
        "Conclusion\n+ Last\nDone"
    )
    result = render.render_topic_markdown(source, view)
    assert result.count("<ul>") == 2
    assert result.count("<ol>") == 1
    assert result.count("<pre>") == 3
    assert "code $z$\n- literal\n```\n" in result
    assert "- literal $z$\n" in result
    assert "$$\n- still code\n$$\n</code>" in result
    assert 'data-tex="- x\n+ y"' in result
    assert "<table>" in result and 'data-tex="z"' in result
    assert "<blockquote>\n<p>quote\n- line</p>" in result


def test_topic_normalization_preserves_list_like_table_rows(view):
    table = "- heading | other\n--- | ---\n- row | value"
    result = render.render_topic_markdown(table, view)
    assert result == _markdown(table, view)
    assert "<td>- row</td>" in result


def test_topic_list_boundaries_do_not_change_document_block_indices(view):
    source = "Paragraph\n- Item $x$\nMore prose\n\n## Heading\n\nFollowing text"
    result = render.render_discussion(source, view, None)
    assert "<ul>" not in result
    assert result.count("data-block-idx") == 3
    assert 'data-block-idx="2" data-section-path="[&quot;Heading&quot;]"' in result


def test_topic_inline_rendering_is_phrasing_only(view):
    source = (
        "# **Heading**\n\n> - *Item* and `x`\n\n"
        "[**Link** $x$](https://example.org/$q$) <strong>raw</strong>\n\n"
        "Find excerpt $$x^2"
    )
    allowed = render.render_topic_inline(source, view)
    result = render.render_topic_inline(source, view, allow_links=False)
    for fragment in (result, allowed):
        assert not re.search(r"<(?:p|h[1-6]|ul|ol|li|blockquote|pre)\b", fragment)
        assert "<strong>Heading</strong>" in fragment
        assert "<em>Item</em>" in fragment
        assert "<code>x</code>" in fragment
        assert "<strong>Link</strong>" in fragment
        assert 'data-tex="x"' in fragment
        assert "&lt;strong&gt;raw&lt;/strong&gt;" in fragment
        assert "Find excerpt $$x^2" in fragment
    assert 'href="https://example.org/$q$"' in allowed
    assert "<a " not in result

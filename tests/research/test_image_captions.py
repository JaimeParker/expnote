"""An image's caption is its own text, not body text: `![[fig.png|caption]]`,
`![caption](fig.png)`, or the line right under the image (drawn by the page, see
`js/image_captions.mjs`)."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from minivault import IMAGES_REL, build_vault, make_context

from expnote.research import render
from expnote.research.render import render_markdown as _markdown
from expnote.research.render import render_runs_markdown
from expnote.research.view import open_view

PAIR = '<span class="embed-figure"><img '


@pytest.fixture
def view(tmp_path):
    root, proj = build_vault(tmp_path)
    (root / IMAGES_REL / "loss.png").write_bytes(b"png")
    with open_view(context=make_context(root, proj)) as opened:
        yield opened


@pytest.mark.parametrize(
    "source, caption, width",
    [
        ("![[loss.png|Loss, first 100 updates]]", "Loss, first 100 updates", None),
        ("![[loss.png|Loss|600]]", "Loss", "600"),
        ("![[loss.png|Loss|600x400]]", "Loss", "600"),
        ("![Loss](loss.png)", "Loss", None),
        ("![Loss curve|600](loss.png)", "Loss curve", "600"),
        ("![[loss.png|**图 1** loss]]", "<strong>图 1</strong> loss", None),
        ("![**图 1** loss](loss.png)", "<strong>图 1</strong> loss", None),
    ],
)
def test_caption_in_the_image_syntax(view, source, caption, width):
    html = _markdown(source, view)
    assert PAIR in html
    assert f'<span class="embed-caption">{caption}</span></span>' in html
    assert (f'width="{width}"' in html) if width else ("width=" not in html)


@pytest.mark.parametrize(
    "source",
    [
        "![[loss.png]]",
        "![[loss.png|600]]",
        "![[loss.png|600x400]]",
        "![](loss.png)",
        "![image.png](loss.png)",
        "![image](loss.png)",
        "![loss](loss.png)",
        "![300](loss.png)",
    ],
)
def test_a_width_or_a_file_name_is_not_a_caption(view, source):
    html = _markdown(source, view)
    assert "<img" in html and "embed-caption" not in html


def test_math_in_a_caption_may_hold_a_pipe(view):
    html = _markdown("![[loss.png|Density $p(a|s)$ per step|400]]", view)
    assert 'data-tex="p(a|s)"' in html and 'width="400"' in html
    assert "per step</span></span>" in html


def test_escaped_pipes_in_a_table_cell(view):
    html = _markdown("| a |\n| --- |\n| ![[loss.png\\|Loss\\|300]] |", view)
    assert '<span class="embed-caption">Loss</span>' in html and 'width="300"' in html


def test_an_image_that_is_not_shown_says_its_words_once(view):
    html = _markdown("![Remote curve](https://example.org/x.png)", view)
    assert html.count("Remote curve") == 1 and "embed-caption" not in html


def test_a_caption_is_escaped(view):
    html = _markdown("![[loss.png|a <b onclick=x>b</b>]]", view)
    assert "<b" not in html and "&lt;b" in html


def test_a_caption_does_not_hide_the_image_from_the_attachments():
    found = render.embedded_files("![[loss.png|Loss|600]]\n\n![Curve](curve.png)")
    assert list(found.images) == ["loss.png", "curve.png"]


def test_runs_documents_caption_their_assets():
    source = "![Loss $x$](assets/loss.png)"
    html = render_runs_markdown(source, doc_id="d", annotate=True)
    assert PAIR in html and '<span class="embed-caption">Loss ' in html
    assert 'data-tex="x"' in html


def test_the_page_draws_figures_and_keeps_the_text(view):
    """The rendered HTML goes through the page's `prose()`: the figures come out, and
    the canonical text the annotations count in stays what the server counts."""
    sources = {
        "syntax": "Before.\n\n![[loss.png|Loss $x$|600]]\n\nAfter.",
        "plain": "![[loss.png]]\nFigure 1: *mean* loss\nover two lines.\n\nAfter.",
        "emphasis": "![[loss.png]]\n*Figure 1.*\n\nAfter.",
        "sameLineEmphasis": "![[loss.png]] *Figure 1.*",
        "hardBreak": "![[loss.png]]  \nFigure 1.",
        "both": "![[loss.png|Loss]]\nMore.",
        "several": "![[loss.png]]\nfirst\n![[loss.png]]\n![[loss.png|third]]",
        "bare": "![[loss.png]]",
        "blankLine": "![[loss.png]]\n\nBody text.",
        "inSentence": "See ![[loss.png]] here.",
        "leadIn": "Early part:\n![[loss.png]]",
        "sameLineText": "![[loss.png]] is the loss.",
        "list": "![[loss.png]]\n- not a caption",
        "displayMath": "![[loss.png]]\n$$x$$",
    }
    pages = {}
    for name, source in sources.items():
        html = _markdown(source, view)
        pages[name] = {"html": html, "text": render.canonical_html_stream(html)[0]}
    here = os.path.dirname(__file__)
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "image_captions.mjs"],
        cwd=os.path.join(here, "js"),
        env={
            **os.environ,
            "RESEARCH_STATIC": str(Path(render.__file__).parent / "static"),
        },
        input=json.dumps(pages),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")

"""Rendered text on the annotation rows a payload carries.

Every annotation payload builder (methodology, Overview and Runs documents) ends
with `render_rows`, so each annotator card has the `bodyHtml` of its body and of
every reply and never shows the Markdown source."""

from __future__ import annotations

from expnote.research.discuss_web import TopicMarkup
from expnote.research.render import render_runs_markdown

# The lists of annotation rows a payload hands the annotator.
ROW_KEYS = ("annotations", "carriedOpen", "earlierOpen")


def render_rows(payload, markup):
    """Render every row of `ROW_KEYS` in `payload` (body, additions, warning and
    replies) with `markup.annotation`; returns `payload`."""
    for key in ROW_KEYS:
        for row in payload.get(key) or ():
            markup.annotation(row)
    return payload


def _one_paragraph(html):
    return html.removeprefix("<p>").removesuffix("</p>")


class RunsMarkup(TopicMarkup):
    """TopicMarkup's annotation fields over the Runs renderer: a workspace
    document is drawn without a research project, and so are its cards."""

    def __init__(self):
        # No ProjectView to build a TopicRenderer from: the Runs engine instead.
        self.block = lambda text, frontmatter=False: render_runs_markdown(text)
        self.inline = lambda text: _one_paragraph(render_runs_markdown(text))
        self.label = self.inline

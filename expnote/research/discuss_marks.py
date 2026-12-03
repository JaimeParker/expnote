"""Find `by user:` annotations that the user typed directly into a Markdown file.

Rules (also in docs/guides/discussion-agent-guide.md, "How `by user:` is read"):

- The marker is `by user` followed by `:` or the full-width colon (U+FF1A),
  case-insensitive, with optional spaces, not preceded by a letter or digit.
  "by user" without a colon is prose. Lines inside fenced code blocks are never
  scanned. Every line that holds a marker yields exactly one comment.
- Blockquote prefixes (`>`) and one list marker are stripped before deciding
  where the marker sits.
- Own paragraph (the marker starts the stripped line, possibly alone on it):
  the comment is the text after the marker plus every following line up to,
  not including, the next heading of any level, the next line holding a
  marker, a horizontal rule, or a line that starts with an agent-reply
  signature (configurable, see `signatures`). Blank lines, paragraphs, lists,
  fenced blocks and `$$` blocks in between belong to the comment. Inside a
  blockquote the comment also ends where the blockquote ends. Trailing blank
  lines are dropped. Anchor: the marker line; `about` is the block before it.
- End of line (the marker follows other text on the line): the comment is the
  rest of that line; for a table row the row's closing `|` is not part of it.
  If nothing follows the marker, the own-paragraph rule supplies the body.
- A marker whose comment has no text is still returned, with `empty=True`.
"""

from __future__ import annotations

import re

MARKER = re.compile(r"(?i)(?<![0-9A-Za-z_])by[ \t]*user[ \t]*[:\uff1a]")
DEFAULT_SIGNATURES = ("by agent:", "agent reply:", "reply by agent:")
_QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)*")
_LIST = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")


def _split(line):
    quote = _QUOTE.match(line)[0]
    depth = quote.count(">")
    rest = line[len(quote) :]
    listed = _LIST.match(rest)
    lead = quote + (listed[0] if listed else "")
    return depth, quote, lead, line[len(lead) :], bool(listed)


def _fence_open(content):
    match = _FENCE.match(content)
    return match[1] if match else None


def _fence_closes(content, fence):
    stripped = content.strip()
    return (
        stripped.startswith(fence[0] * len(fence))
        and not stripped.strip(fence[0]).strip()
    )


def _strip_quote(line, depth):
    out = line
    for _ in range(depth):
        out = re.sub(r"^[ \t]*>[ \t]?", "", out, count=1)
    return out


def _normal(text):
    return " ".join(text.replace("\uff1a", ":").casefold().split())


def normal_signature(text):
    """A signature or line with blockquote, list markers and spaces removed."""
    text = _QUOTE.sub("", text, count=1)
    text = _LIST.sub("", text, count=1)
    return _normal(text)


def signature_of(content, signatures):
    """The configured signature a line starts with, or None."""
    text = normal_signature(content)
    for sig in signatures:
        norm = normal_signature(sig)
        if norm and text.startswith(norm):
            return sig
    return None


def _signed(content, signatures):
    return signature_of(content, signatures) is not None


def is_terminator(line, signatures=DEFAULT_SIGNATURES):
    """A line that ends a comment: heading, horizontal rule or agent signature."""
    stripped = _strip_quote(line, _split(line)[0])
    return bool(
        _HEADING.match(stripped)
        or _RULE.match(stripped)
        or (stripped.strip() and _signed(stripped, signatures))
    )


def own_line_marker(text, match):
    """True when only blockquote/list prefixes precede the marker."""
    lead = _split(text)[2]
    before = text[: match.start()]
    return len(before) <= len(lead) or not before[len(lead) :].strip()


def previous_block(lines, before):
    """1-based (start, end) of the block ending before line `before` (1-based)."""

    def empty(line):
        return not line[len(_QUOTE.match(line)[0]) :].strip()

    end = before - 1
    while end >= 1 and empty(lines[end - 1]):
        end -= 1
    if end < 1:
        return None
    start = end
    while start > 1 and not empty(lines[start - 2]):
        if _HEADING.match(lines[start - 1]):
            break
        start -= 1
    return start, end


def marker_lines(lines):
    """1-based numbers of the lines that hold a marker outside fenced code."""
    found = []
    fence = None
    for number, line in enumerate(lines, 1):
        content = line[len(_QUOTE.match(line)[0]) :]
        if fence:
            if _fence_closes(content, fence):
                fence = None
            continue
        opened = _fence_open(content)
        if opened:
            fence = opened
            continue
        if MARKER.search(line):
            found.append(number)
    return found


def strip_row_end(before, text):
    """The comment text of an end-of-line marker, without a table row's `|`."""
    text = text.rstrip()
    if before.lstrip(" \t>").startswith("|"):
        text = re.sub(r"[ \t]*\|[ \t]*$", "", text).rstrip()
    return text


def parse_marks(lines, signatures=DEFAULT_SIGNATURES):
    """Return the `by user:` comments of a document as dictionaries.

    Keys: kind (`paragraph` or `eol`), line (marker line), start/end (comment
    lines), anchorStart/anchorEnd (the block before a paragraph comment, or
    the line itself for `eol`), column (marker column, 1-based), body, raw
    (the comment's source lines), before (the line's text before the marker),
    empty (no comment text). Lines are 1-based.
    """
    marks = []
    fence = None
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        depth, quote, lead, _content, _listed = _split(line)
        if fence:
            if _fence_closes(line[len(quote) :], fence):
                fence = None
            i += 1
            continue
        opened = _fence_open(line[len(quote) :])
        if opened:
            fence = opened
            i += 1
            continue
        match = MARKER.search(line)
        if not match:
            i += 1
            continue
        column = match.start() + 1
        before = line[: match.start()]
        text = line[match.end() :].strip(" \t\r\n")
        own = len(before) <= len(lead) or not before[len(lead) :].strip()
        if not own:
            body = strip_row_end(before, text)
            if body:
                marks.append(
                    dict(
                        kind="eol",
                        line=i + 1,
                        start=i + 1,
                        end=i + 1,
                        anchorStart=i + 1,
                        anchorEnd=i + 1,
                        column=column,
                        before=before.rstrip(),
                        body=body,
                        raw=line,
                        empty=False,
                        endedBy="end of line",
                        suspect=[],
                    )
                )
                i += 1
                continue
        parts, end, ended = _extent(lines, i, depth, signatures)
        if text and own:
            parts.insert(0, text)
        body = "\n".join(parts).strip("\n")
        anchor = (previous_block(lines, i + 1) if own else None) or (i + 1, i + 1)
        marks.append(
            dict(
                kind="paragraph" if own else "eol",
                line=i + 1,
                start=i + 1,
                end=end,
                anchorStart=anchor[0],
                anchorEnd=anchor[1],
                column=column,
                before="" if own else before.rstrip(),
                body=body,
                raw="\n".join(lines[i:end]),
                empty=not body.strip(),
                endedBy=ended,
                suspect=_suspect_replies(lines, i + 1, end),
            )
        )
        i = end
    return marks


def _suspect_replies(lines, start, end):
    """Lines (1-based) inside a comment's extent that may begin an agent reply.

    A blockquote block that starts after the comment's first block and opens
    with bold text is how agent replies are often written.
    """
    found = []
    seen_gap = False
    for number in range(start + 1, end + 1):
        line = lines[number - 1]
        previous = lines[number - 2] if number >= 2 else ""
        if not line.strip():
            seen_gap = True
            continue
        content = _QUOTE.sub("", line, count=1).strip()
        if (
            seen_gap
            and line.lstrip().startswith(">")
            and not previous.strip()
            and content.startswith("**")
        ):
            found.append(number)
    return found


def _extent(lines, i, depth, signatures):
    """Lines after line i (0-based) that belong to the comment opened there.

    Returns (parts, end, ended): `end` is the 1-based number of the comment's
    last line, trailing blank lines excluded; `ended` names what ended it
    (heading, rule, marker, `signature:<value>`, blockquote end, end of file).
    """
    n = len(lines)
    parts = []
    last = i + 1
    j = i + 1
    fence = None
    ended = "end of file"
    while j < n:
        line = lines[j]
        content = _strip_quote(line, depth) if depth else line
        if fence:
            parts.append(content)
            last = j + 1
            if _fence_closes(content, fence):
                fence = None
            j += 1
            continue
        d = _split(line)[0]
        if depth and (not line.strip() or d < depth):
            ended = "blockquote end"
            break
        stripped = _strip_quote(line, d)
        signed = signature_of(stripped, signatures) if stripped.strip() else None
        if _HEADING.match(stripped):
            ended = "heading"
            break
        if _RULE.match(stripped):
            ended = "rule"
            break
        if MARKER.search(line):
            ended = "marker"
            break
        if signed is not None:
            ended = f"signature:{signed}"
            break
        parts.append(content)
        if content.strip():
            last = j + 1
        fence = _fence_open(content)
        j += 1
    return parts[: last - (i + 1)], last, ended

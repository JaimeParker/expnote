"""Annotations follow an amendment (schema v30), in Markdown source space.

An amendment changes the text of a version in place; its annotations stay on the
version and were anchored on an earlier revision of its text (`anchor_rev`). This
module maps such an anchor onto the text the version has now, by diffing the two
texts and mapping character offsets through the diff (never by searching for the
old quote): inside an unchanged run an offset shifts; a boundary inside a replaced
run goes to the bounds of its replacement; a span that lies wholly in deleted text
collapses to where that text was (`passageRemoved`).

The page does the same in its rendered text (phase B, `static/`); this is what the
CLI and the agents read (`doc show --annotations`, dry runs).

Lines are split on "\n" only (a "\r\n" line keeps its "\r"; U+2028, NEL, form
feed and a lone "\r" are characters inside a line), so line numbers agree with
counting "\n"; `source_lines` is that rule for every source line number
(`source_locate`, `doc show`). Offsets (`startOffset`, `endOffset`) are Python
string indexes, i.e. Unicode code points of the Markdown source, not UTF-16
units or bytes; the page maps by quote and context, never by these raw offsets.
"""

from __future__ import annotations

import difflib
import functools
import os
from collections import Counter

# The diff gives up on detail above these and keeps one coarse replacement.
_CHAR_LIMIT = 4000  # old + new characters one character diff takes
_PAIR_LIMIT = 2500  # old lines x new lines a changed block pairs by likeness
_LIKE = 0.5  # likeness two changed lines need to be diffed by character


def _split_lines(text: str) -> list[str]:
    """The lines of `text`, each with its "\n", split on "\n" only."""
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def source_lines(text: str) -> list[str]:
    """The numbered lines of a Markdown source: split on "\n" only, without
    the "\n" and a "\r" before it. Every source line number (anchors,
    `doc show`, this module) counts these."""
    return [
        line.removesuffix("\n").removesuffix("\r") for line in _split_lines(text)
    ]


def _line_starts(text: str) -> list[int]:
    starts, at = [0], 0
    for line in _split_lines(text):
        at += len(line)
        starts.append(at)
    return starts


def _tag(a: str, b: str) -> str:
    return "replace" if a and b else "delete" if a else "insert"


def _char_ops(a: str, b: str, a0: int, b0: int) -> list[tuple]:
    """Character opcodes turning `a` (at `a0`) into `b` (at `b0`): the common
    prefix and suffix are cut first, and a middle over `_CHAR_LIMIT` stays one
    coarse replacement."""
    p = len(os.path.commonprefix([a, b]))
    s = len(os.path.commonprefix([a[p:][::-1], b[p:][::-1]]))
    x, y = a[p : len(a) - s], b[p : len(b) - s]
    xa, yb = a0 + p, b0 + p
    ops: list[tuple] = [("equal", a0, xa, b0, yb)] if p else []
    if x and y and len(x) + len(y) <= _CHAR_LIMIT:
        inner = difflib.SequenceMatcher(None, x, y, autojunk=False)
        for tag, i1, i2, j1, j2 in inner.get_opcodes():
            ops.append((tag, xa + i1, xa + i2, yb + j1, yb + j2))
    elif x or y:
        ops.append((_tag(x, y), xa, xa + len(x), yb, yb + len(y)))
    if s:
        a_end, b_end = a0 + len(a), b0 + len(b)
        ops.append(("equal", a_end - s, a_end, b_end - s, b_end))
    return ops


def _bigrams(line: str) -> Counter:
    line = line.rstrip("\r\n")
    return Counter(line[i : i + 2] for i in range(len(line) - 1))


def _likeness(x: Counter, y: Counter) -> float:
    """Dice coefficient of two lines' character bigrams."""
    total = sum(x.values()) + sum(y.values())
    return 2 * sum((x & y).values()) / total if total else 0.0


def _pairs(old_lines: list[str], new_lines: list[str]) -> list[tuple]:
    """A changed block of lines cut into `(i1, i2, j1, j2)` pieces, in order:
    one old and one new line alike enough to diff by character, lines on one
    side only (pure deletions and insertions), and leftovers too unlike to
    pair. The most alike pair is taken first, then each side of it
    (difflib's fancy replace); this keeps letters from matching by chance
    across lines, so a deleted line reads as deleted."""
    n, m = len(old_lines), len(new_lines)
    if n * m > _PAIR_LIMIT:
        return [(i, i + 1, i, i + 1) for i in range(n)] if n == m else [(0, n, 0, m)]
    olds = [_bigrams(line) for line in old_lines]
    news = [_bigrams(line) for line in new_lines]
    like = [[_likeness(x, y) for y in news] for x in olds]
    out: list[tuple] = []

    def split(i1: int, i2: int, j1: int, j2: int) -> None:
        if i1 == i2 or j1 == j2 or (i2 - i1 == 1 and j2 - j1 == 1):
            if i1 < i2 or j1 < j2:
                out.append((i1, i2, j1, j2))
            return
        best, at = _LIKE, None
        for i in range(i1, i2):
            for j in range(j1, j2):
                if like[i][j] > best:
                    best, at = like[i][j], (i, j)
        if at is None:
            out.append((i1, i2, j1, j2))
            return
        i, j = at
        split(i1, i, j1, j)
        out.append((i, i + 1, j, j + 1))
        split(i + 1, i2, j + 1, j2)

    split(0, n, 0, m)
    return out


@functools.lru_cache(maxsize=32)
def char_opcodes(old: str, new: str) -> tuple[tuple[str, int, int, int, int], ...]:
    """`(tag, i1, i2, j1, j2)` in character offsets turning `old` into `new`.

    Lines are diffed first; in a changed block of lines, lines are paired by
    likeness (`_pairs`) and only a pair is diffed by character, so a diff stays
    fast however many lines change. Cached per pair of texts: every annotation
    of one amendment maps through the same diff."""
    old_lines = _split_lines(old)
    new_lines = _split_lines(new)
    old_at, new_at = _line_starts(old), _line_starts(new)
    ops: list[tuple] = []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            ops.append((tag, old_at[i1], old_at[i2], new_at[j1], new_at[j2]))
            continue
        for x1, x2, y1, y2 in _pairs(old_lines[i1:i2], new_lines[j1:j2]):
            a1, a2 = old_at[i1 + x1], old_at[i1 + x2]
            b1, b2 = new_at[j1 + y1], new_at[j1 + y2]
            if x2 - x1 == 1 and y2 - y1 == 1:
                ops.extend(_char_ops(old[a1:a2], new[b1:b2], a1, b1))
            else:
                ops.append((_tag(old[a1:a2], new[b1:b2]), a1, a2, b1, b2))
    return tuple(ops)


def map_span(ops, start: int, end: int) -> tuple[int, int, bool]:
    """`(new start, new end, removed)` of the old span `[start, end)`.

    `removed`: no character of a non-empty span survived; it collapses to the
    point where the deleted text stood."""
    new_start = new_end = None
    survived = False
    for tag, i1, i2, j1, j2 in ops:
        if i1 == i2:
            continue
        if new_start is None and i1 <= start < i2:
            new_start = j1 + (start - i1) if tag == "equal" else j1
        if new_end is None and i1 < end <= i2:
            new_end = j1 + (end - i1) if tag == "equal" else j2
        if tag == "equal" and i1 < end and start < i2:
            survived = True
    tail = max((op[4] for op in ops), default=0)
    if new_start is None:
        new_start = tail if start > 0 else 0
    if new_end is None:
        new_end = new_start if end > 0 else 0
    removed = end > start and not survived and new_end <= new_start
    if removed or new_end < new_start:
        new_end = new_start
    return new_start, new_end, removed


def _span_in(text: str, anchor: dict, located: dict | None) -> tuple[int, int]:
    """The character span of an anchor in the text it was made on: its exact
    quote within the located lines, else the occurrence of the quote nearest
    to them, else those whole lines."""
    from expnote.research.discussions import source_locate

    if located is None or located.get("lineStart") is None:
        located = source_locate(text, anchor)
    starts = _line_starts(text)
    first = max(1, int(located.get("lineStart") or 1))
    last = max(first, int(located.get("lineEnd") or first))
    lo = starts[min(first - 1, len(starts) - 1)]
    hi = starts[min(last, len(starts) - 1)]
    region = text[lo:hi]
    exact = anchor.get("exact") or ""
    if exact and exact in region:
        hits, at = [], region.find(exact)
        while at != -1:
            hits.append(lo + at)
            at = region.find(exact, at + 1)
        at = _by_context(text, hits, exact, anchor)
        return at, at + len(exact)
    if exact and exact in text:
        hits, at = [], text.find(exact)
        while at != -1:
            hits.append(at)
            at = text.find(exact, at + 1)
        at = min(hits, key=lambda hit: (abs(hit - lo), hit))
        return at, at + len(exact)
    return lo, lo + len(region.rstrip("\r\n"))


def _by_context(text: str, hits: list[int], exact: str, anchor: dict) -> int:
    """The occurrence of `exact` (offsets `hits`) whose surroundings best
    match the anchor's `prefix` / `suffix` (as `source_locate` scores them);
    the first one on a tie or without context."""
    prefix = anchor.get("prefix") or ""
    suffix = anchor.get("suffix") or ""
    if len(hits) == 1 or not (prefix or suffix):
        return hits[0]

    def score(at: int) -> int:
        value = 0
        if prefix:
            window = text[max(0, at - len(prefix) - 4) : at]
            if window.endswith(prefix) or prefix in window:
                value += 2
        if suffix:
            end = at + len(exact)
            window = text[end : end + len(suffix) + 4]
            if window.startswith(suffix) or suffix in window:
                value += 2
        return value

    return max(hits, key=lambda at: (score(at), -at))


def _location(text: str, start: int, end: int) -> dict:
    lines = source_lines(text) or [""]
    first = text.count("\n", 0, start) + 1
    last = text.count("\n", 0, max(start, end - 1)) + 1 if end > start else first
    first = min(first, len(lines))
    last = min(max(last, first), len(lines))
    return {
        "lineStart": first,
        "lineEnd": last,
        "excerpt": "\n".join(lines[first - 1 : last])[:800],
    }


def reanchor(old_text: str, new_text: str, anchor: dict, located=None) -> dict:
    """Where an anchor made on `old_text` stands in `new_text`.

    `{lineStart, lineEnd, excerpt, startOffset, endOffset}` in the new text, plus
    `quoteChange: {before, after}` when the quoted source text changed, or
    `passageRemoved: true` when all of it was deleted (it then points at where
    it was). Deterministic: the same texts and anchor give the same result."""
    start, end = _span_in(old_text, anchor or {}, located)
    new_start, new_end, removed = map_span(char_opcodes(old_text, new_text), start, end)
    out = {
        **_location(new_text, new_start, new_end),
        "startOffset": new_start,
        "endOffset": new_end,
    }
    before, after = old_text[start:end], new_text[new_start:new_end]
    if removed:
        out["passageRemoved"] = True
    elif before != after:
        out["quoteChange"] = {"before": before, "after": after}
    return out


_OFFSETS = ("startOffset", "endOffset", "start", "end")


def passage_now(
    old_text: str, new_text: str, anchor: dict, located, shown: dict
) -> tuple[dict, dict]:
    """Where an annotation's passage is now, as a reader is shown it.

    `shown` is the source location a reader gets, in `old_text` (the revision
    the annotation was made on); it comes back with the lines and excerpt of
    `new_text` and without its character offsets, which named `old_text`. The
    flags say what became of the passage: `passageRemoved`, or its
    `quoteChange`. `doc show --annotations` and the agent read feed both use
    it."""
    moved = reanchor(old_text, new_text, anchor, located)
    now = {
        **{key: value for key, value in shown.items() if key not in _OFFSETS},
        "lineStart": moved["lineStart"],
        "lineEnd": moved["lineEnd"],
        "excerpt": moved["excerpt"],
    }
    flags = {}
    if moved.get("passageRemoved"):
        flags["passageRemoved"] = True
    elif moved.get("quoteChange"):
        flags["quoteChange"] = moved["quoteChange"]
    return now, flags


def amend_effects(
    store, project, doc_id, version_seq, old_text, new_text
) -> list[dict]:
    """What amending version `version_seq` of `doc_id` from `old_text` to
    `new_text` does to its published annotations (a dry run's report): each
    one's new location, and its `quoteChange` or `passageRemoved`; `moved` is
    false when its quote stays byte for byte where it was."""
    import json

    from expnote.research import annotation_address, discussions
    from expnote.research.annotation_store import anchor_sha

    rows = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM annotations WHERE doc_id=? AND version_seq=? "
            "AND visibility='published' ORDER BY local_no, number",
            (doc_id, version_seq),
        )
    ]
    texts: dict[str, str] = {}
    scope = annotation_address.scope_for_doc(doc_id)
    out = []
    for row in rows:
        try:
            anchor = json.loads(row.get("anchor_json") or "{}")
        except (TypeError, ValueError):
            anchor = {}
        if not isinstance(anchor, dict):
            anchor = {}
        sha = anchor_sha(store.conn, row)
        if sha not in texts:
            texts[sha] = discussions.doc_text(store, sha, project)
        made_on = texts[sha]
        # Mapped in two steps: to the text the version has now, then through
        # this amendment; the second step alone says what this write changes.
        stored = anchor.get("source")
        stored = stored if isinstance(stored, dict) else None
        now = (
            reanchor(made_on, old_text, anchor, stored)
            if made_on != old_text
            else None
        )
        here = (
            {"lineStart": now["lineStart"], "lineEnd": now["lineEnd"]}
            if now
            else stored
        )
        moved_anchor = (
            {**anchor, "exact": old_text[now["startOffset"]:now["endOffset"]]}
            if now and not now.get("passageRemoved")
            else anchor
        )
        after = reanchor(old_text, new_text, moved_anchor, here)
        # Where the quote stands in the text before this amendment (a stored
        # `source` may be missing or stale): the line `moved` compares with.
        was_start, _was_end = _span_in(old_text, moved_anchor, here)
        was_line = old_text.count("\n", 0, was_start) + 1
        fields = discussions.annotation_address_fields(row, context_scope=scope)
        item = {
            "id": row["id"],
            "address": fields.get("address"),
            "label": fields.get("label"),
            "status": row.get("status"),
            "lineStart": after["lineStart"],
            "lineEnd": after["lineEnd"],
            "moved": bool(after.get("quoteChange") or after.get("passageRemoved"))
            or was_line != after["lineStart"],
        }
        if after.get("passageRemoved"):
            item["passageRemoved"] = True
        elif after.get("quoteChange"):
            item["quoteChange"] = after["quoteChange"]
        out.append(item)
    return out

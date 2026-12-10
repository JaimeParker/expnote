from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable
from functools import lru_cache
from urllib.parse import quote

_PROTECTED_RE = re.compile(
    r"(```.*?```|~~~.*?~~~|`[^`\n]+`|\[[^\]]+\]\([^)]+\)|https?://\S+)",
    re.DOTALL,
)
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
# A bare run id only matches when flanked by characters outside this class
# (or the string edges), so a maximal run of these characters -- a "token" --
# can only match a run id equal to the whole token. Ids containing any other
# character are "nonstandard" and keep the original alternation semantics.
_TOKEN_RE = re.compile(r"[A-Za-z0-9._/#-]+")
_BOUNDARY_CLASS = "A-Za-z0-9._/#-"


def render_obsidian_run_links(text: str, active_run_ids: Iterable[str]) -> str:
    return _render_run_links(
        text,
        active_run_ids,
        active_wikilink=lambda run_id: f"[[{run_id}]]",
        active_bare=lambda run_id: f"[[{run_id}]]",
        inactive_wikilink=lambda run_id: run_id,
    )


def render_html_run_links(text: str, active_run_ids: Iterable[str]) -> str:
    return _render_run_links(
        text,
        active_run_ids,
        active_wikilink=_html_run_link,
        active_bare=_html_run_link,
        inactive_wikilink=html.escape,
    )


def _render_run_links(
    text: str,
    active_run_ids: Iterable[str],
    *,
    active_wikilink: Callable[[str], str],
    active_bare: Callable[[str], str],
    inactive_wikilink: Callable[[str], str],
) -> str:
    if isinstance(active_run_ids, (set, frozenset)):
        # Membership/length checks below never match an empty id (wikilink
        # targets are non-empty and bare ids need length >= 4), so reusing
        # the caller's set preserves semantics without a rebuild per call.
        active_ids = active_run_ids
    else:
        active_ids = {run_id for run_id in active_run_ids if run_id}
    if not text or not active_ids:
        return _WIKILINK_RE.sub(lambda match: inactive_wikilink(match.group(1)), text)

    parts = _split_protected(text)
    return "".join(
        part
        if protected
        else _render_unprotected(
            part,
            active_ids,
            active_wikilink=active_wikilink,
            active_bare=active_bare,
            inactive_wikilink=inactive_wikilink,
        )
        for part, protected in parts
    )


def _split_protected(text: str) -> list[tuple[str, bool]]:
    parts: list[tuple[str, bool]] = []
    pos = 0
    for match in _PROTECTED_RE.finditer(text):
        if match.start() > pos:
            parts.append((text[pos : match.start()], False))
        parts.append((match.group(0), True))
        pos = match.end()
    if pos < len(text):
        parts.append((text[pos:], False))
    return parts


def _render_unprotected(
    text: str,
    active_ids: set[str] | frozenset[str],
    *,
    active_wikilink: Callable[[str], str],
    active_bare: Callable[[str], str],
    inactive_wikilink: Callable[[str], str],
) -> str:
    chunks: list[tuple[str, bool]] = []
    pos = 0
    for match in _WIKILINK_RE.finditer(text):
        if match.start() > pos:
            chunks.append((text[pos : match.start()], False))
        run_id = match.group(1)
        renderer = active_wikilink if run_id in active_ids else inactive_wikilink
        chunks.append((renderer(run_id), True))
        pos = match.end()
    if pos < len(text):
        chunks.append((text[pos:], False))
    return "".join(
        chunk if protected else _render_bare_run_links(chunk, active_ids, active_bare)
        for chunk, protected in chunks
    )


@lru_cache(maxsize=4)
def _bare_partition(
    bare_ids: frozenset[str],
) -> tuple[frozenset[str], re.Pattern[str] | None]:
    standard: set[str] = set()
    nonstandard: list[str] = []
    for run_id in bare_ids:
        if _TOKEN_RE.fullmatch(run_id):
            standard.add(run_id)
        else:
            nonstandard.append(run_id)
    pattern = None
    if nonstandard:
        pattern = re.compile(
            r"(?<![" + _BOUNDARY_CLASS + r"])("
            + "|".join(
                re.escape(run_id)
                for run_id in sorted(nonstandard, key=len, reverse=True)
            )
            + r")(?![" + _BOUNDARY_CLASS + r"])"
        )
    return frozenset(standard), pattern


def _render_bare_run_links(
    text: str,
    active_ids: Iterable[str],
    active_bare: Callable[[str], str],
) -> str:
    if not text:
        return text
    # Partitions are cached by the (hash-priced) frozenset of eligible ids;
    # callers reuse one active-id set across many fields/rows per request.
    bare_ids = frozenset(
        run_id for run_id in active_ids if run_id and len(run_id) >= 4
    )
    if not bare_ids:
        return text
    standard, nonstandard_pattern = _bare_partition(bare_ids)
    if nonstandard_pattern is None:
        if not standard:
            return text
        return _TOKEN_RE.sub(
            lambda match: active_bare(match.group(0))
            if match.group(0) in standard
            else match.group(0),
            text,
        )
    # Mixed case: merge whole-token standard matches with nonstandard
    # alternation matches under the original leftmost, longest-at-position
    # scan. A nonstandard match overlapping a token must start at or before
    # the token (its lookbehind forbids starting inside one), so resolving
    # ties by (start, -length) and skipping overlaps reproduces that scan.
    candidates: list[tuple[int, int, str]] = [
        (match.start(), match.end(), match.group(0))
        for match in _TOKEN_RE.finditer(text)
        if match.group(0) in standard
    ]
    candidates.extend(
        (match.start(), match.end(), match.group(1))
        for match in nonstandard_pattern.finditer(text)
    )
    if not candidates:
        return text
    candidates.sort(key=lambda item: (item[0], -item[1]))
    pieces: list[str] = []
    pos = 0
    for start, end, run_id in candidates:
        if start < pos:
            continue
        pieces.append(text[pos:start])
        pieces.append(active_bare(run_id))
        pos = end
    pieces.append(text[pos:])
    return "".join(pieces)


def _html_run_link(run_id: str) -> str:
    escaped = html.escape(run_id)
    href = "#/run/" + quote(run_id, safe="")
    return f'<a href="{href}" data-run-link="{escaped}">{escaped}</a>'

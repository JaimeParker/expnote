"""`expnote read`: the text, outline or one section of anything an id names.

Any reference `refs.resolve_ref` accepts can be read: vault notes, methodology
records and documents, annotations, legacy decisions, workspace runs, docs,
benchmarks and collections. Records and runs have no file, so they are shown
as the Markdown `ref_text` composes from their fields; outlines, sections and
line ranges then work the same everywhere. Several ids are read as a batch: a
failure stays inline in its item and the other ids are still read.
"""

from __future__ import annotations

import dataclasses
import json
import re
import sqlite3

from expnote.research import ref_text
from expnote.research.errors import ResearchError
from expnote.research.refs import (
    RefResolver,
    ResolvedRef,
    benchmark_extra,
    require_linked_workspace,
)

LINES = re.compile(r"(\d+):(\d+)")


@dataclasses.dataclass
class ReadOptions:
    outline: bool = False
    sections: list[str] = dataclasses.field(default_factory=list)
    lines: str | None = None
    max_bytes: int | None = None
    meta_only: bool = False

    def validate(self) -> tuple[int, int] | None:
        """The parsed `--lines` range; raises a usage error for bad flags."""
        if self.max_bytes is not None and self.max_bytes < 1:
            raise ResearchError(
                "USAGE_BAD_OPTION", "--max-bytes must be at least 1", exit_code=2
            )
        if self.lines is None:
            return None
        if self.outline or self.sections:
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "--lines cannot be combined with --outline or --section",
                exit_code=2,
            )
        match = LINES.fullmatch(self.lines.strip())
        start, end = (int(match[1]), int(match[2])) if match else (0, 0)
        if not match or start < 1 or end < start:
            raise ResearchError(
                "USAGE_BAD_OPTION", "lines must be a:b with 1 <= a <= b", exit_code=2
            )
        return start, end


def _error(token: str, code: str, message: str, **extra) -> dict:
    return {
        "id": token,
        "ok": False,
        "error": {"code": code, "message": message, **extra},
    }


# ---- loading the text of a resolved ref --------------------------------------------


def _rows(conn, sql, *params) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params)]


def _store_text(view, resolver: RefResolver, found: ResolvedRef) -> str | None:
    store = resolver.store
    if store is None:
        return None
    c, ref, ns = store.conn, found.ref, found.ns
    if ns == "doc":
        from expnote.research import doc_supplements
        from expnote.research.discussions import doc_text

        doc_id, version = ref, None
        if "/" in ref:
            doc_id, version = doc_supplements.resolve(store, ref)
        row = c.execute(
            "SELECT current_sha256, current_version_seq FROM discussion_docs "
            "WHERE doc_id=?",
            (doc_id,),
        ).fetchone()
        sha = row["current_sha256"]
        if version is not None:
            sha = c.execute(
                "SELECT sha256 FROM doc_versions WHERE doc_id=? AND version_seq=?",
                (doc_id, version),
            ).fetchone()[0]
        return doc_text(store, sha, view.project_id)
    if ns == "annotation":
        from expnote.research.annotation_address import resolve_annotation

        row = dict(resolve_annotation(store, ref, published=True))
        replies = _rows(
            c,
            "SELECT * FROM annotation_replies WHERE annotation_id=? ORDER BY reply_id",
            row["id"],
        )
        return ref_text.annotation_text(ref, row, replies)
    if ns == "ruling":
        rec = _rows(c, "SELECT * FROM rulings WHERE rec_id=?", ref)[0]
        texts = _rows(c, "SELECT * FROM ruling_texts WHERE rec_id=? ORDER BY seq", ref)
        return ref_text.ruling_text(rec, texts)
    if ns == "decision":
        rec = _rows(c, "SELECT * FROM method_decisions WHERE rec_id=?", ref)[0]
        options = _rows(
            c, "SELECT * FROM decision_options WHERE rec_id=? ORDER BY option_id", ref
        )
        answers = _rows(
            c, "SELECT * FROM decision_answers WHERE rec_id=? ORDER BY answer_id", ref
        )
        return ref_text.decision_text(rec, options, answers)
    if ns == "question":
        rec = _rows(c, "SELECT * FROM questions WHERE rec_id=?", ref)[0]
        return ref_text.question_text(rec, ref_text.one_line(rec["text"]))
    if ns == "finding":
        rec = _rows(c, "SELECT * FROM findings WHERE rec_id=?", ref)[0]
        return ref_text.finding_text(rec, ref_text.one_line(rec["statement"]))
    if ns == "risk":
        rec = _rows(c, "SELECT * FROM risks WHERE rec_id=?", ref)[0]
        return ref_text.risk_text(rec, ref_text.one_line(rec["statement"]))
    if ns == "agreement":
        return ref_text.agreement_text(
            _rows(c, "SELECT * FROM working_agreements WHERE wa_id=?", ref)[0]
        )
    if ns == "term":
        return ref_text.term_text(
            _rows(c, "SELECT * FROM glossary_terms WHERE id=?", ref)[0]
        )
    if ns == "brief":
        return ref_text.brief_text(
            _rows(c, "SELECT * FROM discussion_briefs WHERE id=?", ref)[0]
        )
    if ns == "todo":
        item = resolver.todo_items().get(ref.casefold())
        return None if item is None else ref_text.todo_text(item)
    return ref_text.fields_markdown(
        f"{ref} {found.title or ''}".strip(), [("status", found.status)]
    )


def _workspace_text(resolver: RefResolver, found: ResolvedRef) -> str | None:
    conn = resolver.connections().get(found.workspace or "")
    if conn is None:
        return None
    ref, ns = found.ref, found.ns
    live = "deleted_at IS NULL"  # the same rule the resolver applies
    if ns == "run":
        rows = _rows(
            conn,
            "SELECT r.*, COALESCE(t.title, '') AS topic FROM runs r "
            "LEFT JOIN topics t ON t.id = r.topic_id "
            "WHERE r.id=? AND r.deleted_at IS NULL",
            ref,
        )
        return ref_text.run_text(rows[0]) if rows else None
    if ns == "wsdoc":
        rows = _rows(conn, f"SELECT * FROM docs WHERE id=? AND {live}", ref)
        return ref_text.wsdoc_text(rows[0]) if rows else None
    table = "benchmarks" if ns == "benchmark" else "collections"
    rows = _rows(conn, f"SELECT * FROM {table} WHERE id=? AND {live}", ref)
    if not rows:
        return None
    extra = benchmark_extra(conn, ref) if ns == "benchmark" else ""
    return ref_text.named_text(rows[0], extra)


def load_text(view, resolver: RefResolver, found: ResolvedRef) -> str | None:
    """The Markdown text of a found ref (None when its source cannot be read)."""
    ns = found.ns
    if ns in ("note", "plan", "result", "evidence"):
        effective = resolver.effective_note(found.source)
        if effective is not None:  # split layout: the state the view shows
            return effective.text
        row = view.conn.execute(
            "SELECT n.fm_raw, n.body FROM notes n JOIN files f ON f.id = n.file_id "
            "WHERE f.rel = ?",
            (found.source,),
        ).fetchone()
        return None if row is None else row["fm_raw"] + row["body"]
    if ns == "legacy-decision":
        decision = next(
            d for d in view.snapshot.decisions.values() if d.decision_id == found.ref
        )
        return ref_text.legacy_decision_text(decision)
    if ns == "todo":
        item = resolver.todo_items().get(found.ref.casefold())
        return None if item is None else ref_text.todo_text(item)
    if ns in ("run", "wsdoc", "benchmark", "collection"):
        return _workspace_text(resolver, found)
    return _store_text(view, resolver, found)


# ---- shaping one item ---------------------------------------------------------------


def _cut(lines: list[str], start: int, end: int, budget: int | None):
    """(text, last line shown, truncated, min bytes) of lines[start-1:end].

    Whole lines only: a line that does not fit is never clipped, so the next
    page can start exactly at it. When not even the first line fits, nothing is
    shown (`last` = start - 1) and `min bytes` is the size `--max-bytes` needs
    for that line; otherwise it is None.
    """
    shown: list[str] = []
    used = 0
    for number in range(start, end + 1):
        line = lines[number - 1]
        size = len(line.encode("utf-8")) + (1 if shown else 0)
        if budget is not None and used + size > budget:
            if not shown:
                return "", number - 1, True, len(line.encode("utf-8"))
            return "\n".join(shown), number - 1, True, None
        shown.append(line)
        used += size
    return "\n".join(shown), end, False, None


def _next(last: int, end: int, section, min_bytes) -> dict:
    """Where to continue; `lines` is always a valid `a:b` with a <= b."""
    out: dict = {"lines": f"{last + 1}:{end}", "section": section}
    if min_bytes is not None:
        out["minBytes"] = min_bytes
        out["reason"] = "line_exceeds_max_bytes"
    return out


def _meta(text: str, found: ResolvedRef) -> dict:
    return {**ref_text.text_meta(text), "source": found.source or found.workspace}


def read_item(
    view, resolver: RefResolver, token: str, options: ReadOptions, lines_range
) -> dict:
    try:
        found = resolver.resolve(token)
    except (ResearchError, sqlite3.Error, OSError, OverflowError, ValueError) as error:
        code = error.code if isinstance(error, ResearchError) else "READ_UNAVAILABLE"
        return _error(token, code, f"cannot resolve {token}: {error}")
    if found.resolution == "ambiguous":
        return _error(
            token, "AMBIGUOUS_REF", found.reason or "the reference is ambiguous",
            candidates=found.candidates,
        )  # fmt: skip
    if not found.found:
        return _error(
            token, "ADDRESS_NOT_FOUND", f"no such reference: {token}",
            reason=found.reason,
        )  # fmt: skip
    try:
        text = load_text(view, resolver, found)
    except (
        ResearchError,
        sqlite3.Error,
        OSError,
        IndexError,
        StopIteration,
        OverflowError,
        ValueError,
        TypeError,
    ) as error:
        return _error(token, "READ_UNAVAILABLE", f"cannot read {token}: {error}")
    if text is None:
        return _error(
            token, "READ_UNAVAILABLE", f"the source of {token} is unavailable"
        )
    item: dict = {"id": token, "ok": True, "ref": found.to_dict(), **_meta(text, found)}
    if options.meta_only:
        return item
    lines = ref_text.split_lines(text)
    total = len(lines)
    entries = ref_text.outline(text)
    if options.outline:
        item["outline"] = entries
    # An explicit --lines range (for example following `next.lines` from a
    # truncated `#section` read) overrides an implicit `#section` in the token.
    selectors = options.sections or (
        [] if lines_range else ([found.section] if found.section else [])
    )
    if selectors:
        return _sections(item, token, lines, entries, selectors, options)
    if options.outline:
        return item
    start, end = lines_range if lines_range else (1, total)
    if start > max(total, 1):
        return _error(
            token, "LINES_OUT_OF_RANGE", f"{token} has {total} lines, not {start}"
        )
    end = min(end, total)
    body, last, truncated, min_bytes = (
        _cut(lines, start, end, options.max_bytes) if total else ("", 0, False, None)
    )
    item.update(
        text=body, startLine=start if total else 0, endLine=last, truncated=truncated
    )
    if truncated:
        item["next"] = _next(last, end, None, min_bytes)
    return item


def _sections(item, token, lines, entries, selectors, options) -> dict:
    chosen = []
    for selector in selectors:
        matches = ref_text.select_sections(entries, selector)
        if not matches:
            return _error(
                token, "SECTION_NOT_FOUND", f"no section {selector!r} in {token}",
                headings=[e["section"] + " " + e["text"] for e in entries],
            )  # fmt: skip
        if len(matches) > 1:
            return _error(
                token, "SECTION_AMBIGUOUS",
                f"{selector!r} names {len(matches)} sections of {token}; use §n.m",
                candidates=[
                    {
                        "section": e["section"],
                        "text": e["text"],
                        "startLine": e["startLine"],
                    }
                    for e in matches
                ],
            )  # fmt: skip
        chosen.append((selector, matches[0]))
    budget = options.max_bytes
    out, truncated = [], False
    for index, (selector, entry) in enumerate(chosen):
        body, last, cut, min_bytes = _cut(
            lines, entry["startLine"], entry["endLine"], budget
        )
        piece = {
            "section": entry["section"], "heading": entry["text"],
            "startLine": entry["startLine"], "endLine": last, "text": body,
            "truncated": cut,
        }  # fmt: skip
        out.append(piece)
        if cut:
            truncated = True
            piece["next"] = _next(last, entry["endLine"], selector, min_bytes)
            item["next"] = dict(piece["next"])
            rest = [name for name, _ in chosen[index + 1 :]]
            if rest:  # sections after the cut were not read at all
                item["next"]["remainingSections"] = rest
            break
        if budget is not None:
            budget = max(budget - len(body.encode("utf-8")) - 1, 0)
    item["sections"] = out
    item["truncated"] = truncated
    return item


def read_many(
    view, ids: list[str], options: ReadOptions, *, workspace: str | None = None
) -> dict:
    """`{items, failed}`; a failed id stays in its item and does not stop the rest."""
    lines_range = options.validate()
    if workspace:
        require_linked_workspace(view, workspace)
    items = []
    with RefResolver(view, workspaces=[workspace] if workspace else None) as resolver:
        for token in ids:
            items.append(read_item(view, resolver, token, options, lines_range))
        warnings = [
            {"code": "READ_SOURCE_UNAVAILABLE", "message": problem}
            for problem in dict.fromkeys(resolver.problems)
        ]
    return {
        "items": items,
        "failed": sum(1 for i in items if not i["ok"]),
        "_warnings": warnings,
    }


def read_text(data: dict) -> str:
    """Human rendering: each item under a rule line; failures as one line."""
    blocks = []
    for item in data["items"]:
        if not item["ok"]:
            error = item["error"]
            blocks.append(f"=== {item['id']} ===\n{error['code']}: {error['message']}")
            for candidate in error.get("candidates", []):
                blocks.append(
                    "  " + json.dumps(candidate, ensure_ascii=False, sort_keys=True)
                )
            continue
        ref = item["ref"]
        head = f"=== {item['id']} ({ref['ns']} {ref['ref']}) ==="
        if "outline" in item:
            body = "\n".join(
                f"{e['section']:<8}{'  ' * (e['level'] - 1)}{e['text']}"
                f"  [{e['startLine']}-{e['endLine']}]"
                for e in item["outline"]
            )
        elif "sections" in item:
            body = "\n\n".join(s["text"] for s in item["sections"])
        else:
            body = item.get(
                "text", f"{item['totalLines']} lines, {item['totalBytes']} bytes"
            )
        blocks.append(f"{head}\n{body}")
        if item.get("next"):
            blocks.append(f"[truncated; continue with --lines {item['next']['lines']}]")
    return "\n".join(blocks)

"""The text of every addressable thing as Markdown: one shape for `read` and xsearch.

Vault notes and documents are text already. Records, runs, workspace docs and the
like are composed from their fields (`## field` blocks under a `# id title`
line), so outlines, sections and line ranges work the same way for all of them.
Pure functions of rows and text; nothing here opens a database.
"""

from __future__ import annotations

import json
import re

from expnote.research.textkit import fold, headings, sha256_text

# Text longer than this is split into one search row per heading.
CHUNK_MIN_BYTES = 1500
SECTION_NUMBER = re.compile(r"§\s*(\d+(?:\.\d+)*)")


def split_lines(text: str) -> list[str]:
    """Lines of `text` (a final newline does not start another line)."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def one_line(text: str, limit: int = 80) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            line = " ".join(line.split())
            return line if len(line) <= limit else line[: limit - 1] + "\u2026"
    return ""


def fields_markdown(head: str, fields: list[tuple[str, str | None]]) -> str:
    """`# head`, then one `## name` block per non-empty field (stable order)."""
    parts = [f"# {head}".rstrip()]
    for name, value in fields:
        if value is None or not str(value).strip():
            continue
        parts.append(f"## {name}\n\n{str(value).strip()}")
    return "\n\n".join(parts) + "\n"


def metadata_lines(raw: str | None) -> str:
    """`key: value` lines of a JSON object (nested values as compact JSON)."""
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return (raw or "").strip()
    if not isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    out = []
    for key in sorted(value):
        item = value[key]
        text = (
            item
            if isinstance(item, str)
            else json.dumps(item, ensure_ascii=False, sort_keys=True)
        )
        out.append(f"{key}: {text}")
    return "\n".join(out)


# ---- outline and sections ---------------------------------------------------------


def outline(text: str) -> list[dict]:
    """Headings with `§n.m` numbers and inclusive 1-based line ranges.

    A section runs to the line before the next heading of the same or a higher
    level, so it contains its sub-sections.
    """
    lines = split_lines(text)
    heads = headings("\n".join(lines))
    entries: list[dict] = []
    stack: list[tuple[int, int]] = []
    counts: dict[tuple[int, ...], int] = {}
    for position, (index, level, title) in enumerate(heads):
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = tuple(n for _, n in stack)
        counts[parent] = counts.get(parent, 0) + 1
        stack.append((level, counts[parent]))
        path = (*parent, counts[parent])
        end = len(lines)
        for index2, level2, _ in heads[position + 1 :]:
            if level2 <= level:
                end = index2
                break
        entries.append(
            {
                "level": level,
                "text": title,
                "section": "§" + ".".join(str(n) for n in path),
                "startLine": index + 1,
                "endLine": end,
                "bytes": len("\n".join(lines[index:end]).encode("utf-8")),
            }
        )
    return entries


def select_sections(entries: list[dict], selector: str) -> list[dict]:
    """The outline entries `selector` names: `§1.2`, or heading text.

    Heading text matches exactly (case-folded) first, then as a substring; the
    caller treats more than one entry as an ambiguity.
    """
    wanted = " ".join(selector.split())
    number = SECTION_NUMBER.fullmatch(wanted)
    if number:
        key = "§" + number.group(1)
        return [e for e in entries if e["section"] == key]
    key = fold(wanted)
    exact = [e for e in entries if fold(" ".join(e["text"].split())) == key]
    if exact:
        return exact
    return [e for e in entries if key and key in fold(e["text"])]


def chunks(text: str) -> list[dict]:
    """Search rows of a text: the whole text, or one row per heading when long.

    Each row: `section` (`""` for the whole text or the lead before the first
    heading, else `§n.m`), `heading`, `start`, `end` (inclusive lines), `text`.
    """
    lines = split_lines(text)
    if len("\n".join(lines).encode("utf-8")) <= CHUNK_MIN_BYTES:
        return [
            {"section": "", "heading": "", "start": 1, "end": max(len(lines), 1),
             "text": text}
        ]  # fmt: skip
    entries = outline(text)
    if not entries:
        return [
            {"section": "", "heading": "", "start": 1, "end": max(len(lines), 1),
             "text": text}
        ]  # fmt: skip
    starts = [e["startLine"] for e in entries]
    out = []
    if starts[0] > 1 and "\n".join(lines[: starts[0] - 1]).strip():
        out.append(
            {"section": "", "heading": "", "start": 1, "end": starts[0] - 1,
             "text": "\n".join(lines[: starts[0] - 1])}
        )  # fmt: skip
    for position, entry in enumerate(entries):
        end = starts[position + 1] - 1 if position + 1 < len(starts) else len(lines)
        out.append(
            {"section": entry["section"], "heading": entry["text"],
             "start": entry["startLine"], "end": end,
             "text": "\n".join(lines[entry["startLine"] - 1 : end])}
        )  # fmt: skip
    return out


def slice_lines(text: str, start: int, end: int) -> str:
    """Inclusive 1-based line slice."""
    return "\n".join(split_lines(text)[max(start, 1) - 1 : end])


def text_meta(text: str) -> dict:
    lines = split_lines(text)
    return {
        "totalLines": len(lines),
        "totalBytes": len(text.encode("utf-8")),
        "sha256": sha256_text(text),
    }


# ---- composers: one per kind of thing ---------------------------------------------


def ruling_text(rec: dict, texts: list[dict]) -> str:
    """A Ruling with the body of its latest approved create/amend text."""
    approved = [
        t for t in texts if t["status"] == "approved" and t["action"] != "retire"
    ]
    body = approved[-1]["body"] if approved else ""
    return fields_markdown(
        f"{rec['rec_id']} {rec['title']}",
        [
            (
                "status",
                f"{rec['state']} (set {rec['set_key']}, version {rec['version']})",
            ),
            ("text", body),
        ],
    )


def decision_text(rec: dict, options: list[dict], answers: list[dict]) -> str:
    option_lines = [
        f"- {o['label']}: {o['text']}"
        + (f" ({o['description']})" if o["description"] else "")
        for o in options
    ]
    answer_lines = [
        f"- {a['outcome']} by {a['decided_by']} at {a['at']}"
        + (f": {a['reasons']}" if a["reasons"] else "")
        for a in answers
    ]
    chosen = next((o["label"] for o in options if o["option_id"] == rec["chosen"]), "")
    return fields_markdown(
        f"{rec['rec_id']} {rec['title']}",
        [
            ("status", rec["status"] + (f" (chosen {chosen})" if chosen else "")),
            ("question", rec["question"]),
            ("options", "\n".join(option_lines)),
            ("reasons", rec["reasons"]),
            ("answers", "\n".join(answer_lines)),
        ],
    )


def question_text(rec: dict, title: str) -> str:
    return fields_markdown(
        f"{rec['rec_id']} {title}",
        [("status", rec["status"]), ("text", rec["text"]), ("answer", rec["answer"])],
    )


def finding_text(rec: dict, title: str) -> str:
    return fields_markdown(
        f"{rec['rec_id']} {title}",
        [
            ("status", f"{rec['status']} (grade {rec['grade']})"),
            ("statement", rec["statement"]),
            ("retracted", rec["retract_reason"]),
            ("no consequence", rec["no_consequence"]),
        ],
    )


def risk_text(rec: dict, title: str) -> str:
    return fields_markdown(
        f"{rec['rec_id']} {title}",
        [
            ("status", rec["status"]),
            ("statement", rec["statement"]),
            ("fallback", rec["fallback"]),
            ("note", rec["status_note"]),
        ],
    )


def agreement_text(rec: dict) -> str:
    return fields_markdown(
        f"{rec['wa_id']} {one_line(rec['text'])}",
        [("status", rec["status"]), ("text", rec["text"]), ("note", rec["note"])],
    )


def term_text(rec: dict) -> str:
    try:
        aliases = json.loads(rec["aliases_json"] or "[]")
    except ValueError:
        aliases = []
    return fields_markdown(
        f"{rec['id']} {rec['term']}",
        [
            ("status", rec["status"]),
            ("definition", rec["definition"]),
            ("aliases", "\n".join(f"- {a}" for a in aliases)),
        ],
    )


def annotation_text(address: str, row: dict, replies: list[dict]) -> str:
    try:
        anchor = json.loads(row["anchor_json"] or "{}")
    except ValueError:
        anchor = {}
    quote = anchor.get("exact") if isinstance(anchor, dict) else None
    reply_lines = [f"- {r['author_id']}: {r['body']}" for r in replies]
    return fields_markdown(
        f"{address} {one_line(row['body'])}",
        [
            ("status", f"{row['status']} ({row['kind']})"),
            ("quote", quote),
            ("body", row["body"]),
            ("replies", "\n".join(reply_lines)),
        ],
    )


def brief_text(row: dict) -> str:
    return fields_markdown(
        f"{row['id']} {one_line(row['body'])}", [("body", row["body"])]
    )


def run_text(row: dict) -> str:
    return fields_markdown(
        f"{row['id']} {row['topic'] or ''}".strip(),
        [
            ("status", row["status"]),
            ("purpose", row["purpose"]),
            ("relation", row["relation"]),
            ("result", row["result"]),
            ("analysis", row["analysis"]),
            ("metadata", metadata_lines(row["metadata_json"])),
        ],
    )


def wsdoc_text(row: dict) -> str:
    """A workspace doc is already Markdown: its title, then its body as written."""
    return f"# {row['title']}\n\n{row['body'] or ''}".rstrip() + "\n"


def named_text(row: dict, extra: str = "") -> str:
    """Benchmarks and collections: a title, a summary and what they list."""
    return fields_markdown(
        f"{row['id']} {row['title']}",
        [("summary", row["summary"]), ("contents", extra)],
    )


def todo_text(item: dict) -> str:
    title = one_line(item["message"])
    return fields_markdown(
        f"{item['id']} {title}", [("message", item["message"])]
    )


def legacy_decision_text(decision) -> str:
    ident = decision.decision_id or str(decision.number)
    return fields_markdown(
        f"{ident} {decision.title}",
        [
            ("status", decision.status),
            ("decided", decision.decision_text),
            ("reason", decision.reason_text),
            ("options", decision.options_text),
            ("lands", decision.lands_raw),
        ],
    )

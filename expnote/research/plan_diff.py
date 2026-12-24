"""What a proposed PLAN text changes, as far as a program can see it.

Pure functions over two Markdown bodies. They report what they detected and never that
a change is harmless: the user judges the diff. They lean towards flagging, because a
false alarm costs the proposer one sentence and a miss misleads the approver.

A changed, added, removed or moved block is flagged when it

- is a table row (also in a callout, without outer pipes, or HTML) or a code line;
- holds a rule or question id;
- stands in a rule section: a heading's whole part that defines an id, has a table or is
  named like one ("Rules", "Pass if"); a lone level-1 title does not count, and
  neither does a section named as one of questions ("Questions");
- moved to another section, or is a heading above any such block.

Any other block is flagged for what changed in it: the changed words, or one next to
them, hold a digit, a comparison, a formula, a comment or strike-through marker, or a
word that negates, counts, limits, conditions or judges (`plan_words.json`); or the
changed words are part of a name (`task-medium-v2`, `ABC`, inline code)."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from expnote.research.textkit import (
    HEADING_RE,
    is_separator_row,
    normalize_text,
    split_table_row,
    strip_section_number,
)

WORDS = json.loads(
    (Path(__file__).parent / "methodology_data" / "plan_words.json").read_text("utf-8")
)

# `R1`, `RULE1`, `R-1`. ASCII edges: an id directly after a Chinese word is still an
# id; the `S1` of `<plan id>-S1` is not one, and neither is a padded `DEC-0001`.
ID = r"(?:[A-Z]{1,8}\d+|[A-Z]{1,3}-[1-9]\d{0,2})[a-z]?"
ID_RE = re.compile(rf"(?<![A-Za-z0-9_-]){ID}(?![A-Za-z0-9_])")
_LABEL = "|".join(WORDS["rule_label"])
LEADING_RE = re.compile(
    rf"^(?:\[.\]\s*)?[\s*_~`(\[]*(?:(?P<label>{_LABEL})\s*)?"
    rf"(?:(?P<id>{ID})(?![A-Za-z0-9_])|(?P<number>\d+))",
    re.I,
)
BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")
QUOTE_RE = re.compile(r"^\s*(?:>\s?)+")
# "3. ", "3.1 ", not the "10 " of "10 seeds".
HEADING_NUMBER_RE = re.compile(r"^\d+(?:(?:\.\d+)+[.)]?|[.)])\s+")
# A heading written as an underlined paragraph, or as a line that is bold throughout.
UNDERLINE_RE = re.compile(r"^ {0,3}(=+|-{2,})\s*$")
BOLD_LINE_RE = re.compile(r"^(\*\*|__)(?!\s)((?:(?!\1).)+?)\1\s*[:\uff1a]?$")
SENTENCE_END = ".!?;\u3002\uff01\uff1f\uff1b"
BOLD_LEVEL = 7  # below every `#` heading
PIPELESS_RE = re.compile(r"^\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+$")
HTML_ROW_RE = re.compile(r"<\s*/?\s*(?:table|thead|tbody|tr|td|th)\b", re.I)
TAG_RE = re.compile(r"<[^>]*>")
MARKER_RE = re.compile(r"~~|<!--|-->|%%|<\s*/?\s*(?:s|del|details|summary)\b", re.I)
COMPARISON_RE = re.compile(
    r"[<>=≤≥≠≈≡∈∉⊂⊆±≪≫∀∃¬×÷∞$]|->|=>|\\\(|\\\[|"
    r"\\(?:[lg]e(?:q|qslant)?|[lg]t|neq?|approx|sim|equiv|in|notin|pm|ll|gg|not|neg|"
    r"forall|exists|max|min|sup|inf|frac)\b"
)


def _words_re(words) -> re.Pattern:
    english = "|".join(re.escape(w) for w in words["en"])
    parts = [rf"\b(?:{english})\b|n't\b", *map(re.escape, words["zh"])]
    if number := words.get("zh_number"):
        parts.append(number)
    return re.compile("|".join(parts), re.I)


DECISIVE_RE = _words_re(WORDS["decisive"])
RULE_HEADING_RE = _words_re(WORDS["rule_heading"])
QUESTION_HEADING_RE = _words_re(WORDS["question_heading"])
SAMPLE = 200
_CJK = r"\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
FORMULA = r"\$\$.+?\$\$|\$[^$]+\$|\\\(.+?\\\)|\\\[.+?\\\]"
# A formula, a number, a word, a CJK character or a sign.
TOKEN_RE = re.compile(
    rf"{FORMULA}|\d+(?:[.,:]\d+)*|[{_CJK}]|(?:(?![{_CJK}_])\w)+(?:['\u2019][a-z]+)?|\S",
    re.S,
)
CJK_RE = re.compile(f"[{_CJK}]")
# What names a thing: joined words, a word with a digit, inline code, an acronym, and
# the lone capital of "method A".
NAME_RE = re.compile(
    r"`[^`]+`|(?<![A-Za-z0-9])[A-Za-z0-9]*(?:[-_]+[A-Za-z0-9]+)+"
    r"|[A-Za-z]+\d[A-Za-z0-9]*|\d+[A-Za-z][A-Za-z0-9]*|[A-Za-z]*[A-Z][a-z]*[A-Z][A-Za-z]*"
    rf"|(?:(?<=[a-z{_CJK}]\s)|(?<=[{_CJK}]))[A-HJ-Z](?![A-Za-z])"
)
# Brackets and emphasis do not separate a word from its number.
WRAP = frozenset("()[]{}*_`~\"'\u2018\u2019\u201c\u201d")
OPERATORS = frozenset("+^%")
MAX_TOKENS = 4_000_000  # old times new; above it all of a change counts as changed
# What the tool says of a change that it does not flag. Never the proposer's claim.
DETECTED_NONE = (
    "expnote detected no change to a rule id, table, number, comparison, name or "
    "rule section; wording was not judged."
)
# Full-width ASCII and dashes that render as a minus sign.
WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
WIDTH |= {0x3000: 0x20, 0x2212: 0x2D, 0x2013: 0x2D, 0x2014: 0x2D}


@dataclass(frozen=True)
class Block:
    """A heading, a paragraph or rule line, a list item, a code line or a table row."""

    section: str
    kind: str  # heading | text | code | row
    text: str
    key: tuple = ()  # what counts as the same block: no spacing, no full width
    ids: tuple[str, ...] = ()  # the ids it is about, else the ones it names
    defines: bool = False  # it starts with, or stands for, a rule or question
    table: int = -1
    head: str = ""  # of a table row: the first row
    path: tuple[int, ...] = ()  # the headings above it, and itself
    names: tuple[str, ...] = ()  # their words, less the title
    hidden: bool = False  # inside a comment
    number: str = ""  # of an ordered list item


def _squash(text: str) -> str:
    return " ".join(text.split())


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _ids(text: str) -> list[str]:
    return [i.replace("-", "") for i in ID_RE.findall(_plain(text))]


def _defined(text: str) -> list[str]:
    """The ids a line is about: the one it starts with, and the bold ones."""
    plain = _plain(text)
    match = LEADING_RE.match(plain)
    # The label ignores case; an id does not (`h2` is no id).
    found = _ids(match["id"]) if match and match["id"] else []
    for bold in BOLD_RE.findall(plain):
        found += _ids(bold[0] or bold[1])
    return found


def _starts_rule(text: str) -> bool:
    match = LEADING_RE.match(_plain(text))
    if not match:
        return False
    named = match["id"] and _ids(match["id"])
    return bool(named or (match["label"] and match["number"]))


@dataclass
class _Reader:
    out: list[Block] = field(default_factory=list)
    heads: list[tuple[int, int, str, tuple[str, ...]]] = field(default_factory=list)
    items: list[tuple[int, tuple[str, ...]]] = field(default_factory=list)
    pending: list[tuple[str, bool]] = field(default_factory=list)  # (line, quoted)
    section: str = ""
    count: int = 0
    table: int = -1
    head: str = ""
    hidden: bool = False

    def inherited(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(i for *_, ids in self.heads for i in ids))

    def add(self, kind, text, own=(), *, defines=False, extra=(), quoted=False,
            number=""):  # fmt: skip
        ids = tuple(dict.fromkeys([*self.inherited(), *own]))
        self.out.append(
            Block(
                self.section, kind, text,
                (kind, *extra, quoted, text.translate(WIDTH)),
                ids or tuple(dict.fromkeys(_ids(text))),
                defines,
                self.table if kind == "row" else -1,
                self.head if kind == "row" else "",
                tuple(node for _, node, _, _ in self.heads),
                tuple(name for level, _, name, _ in self.heads if level > 1),
                self.hidden,
                number,
            )
        )  # fmt: skip

    def flush(self):
        if not self.pending:
            return
        (first, quoted), *rest = self.pending
        match = ITEM_RE.match(first)
        text = _squash(" ".join([ITEM_RE.sub("", first), *(line for line, _ in rest)]))
        own = _defined(text)
        indent = len(first) - len(first.lstrip())
        while self.items and (self.items[-1][0] >= indent if match else indent == 0):
            self.items.pop()
        parents = self.items[-1][1] if self.items else ()
        ids = tuple(dict.fromkeys([*parents, *own]))
        if match:
            self.items.append((indent, ids))
        number = re.match(r"\s*(\d+)", first) if match else None
        self.add("text", text, ids, defines=bool(own) or _starts_rule(text),
                 quoted=quoted, number=number[1] if number else "")  # fmt: skip
        self.pending.clear()

    def titled(self) -> bool:
        """Whether an underline makes the paragraph before it a heading."""
        return bool(self.pending) and not (
            self.pending[0][1] or ITEM_RE.match(self.pending[0][0])
        )

    def row(self, cells, *, new):
        if new:
            self.table, self.head = self.table + 1, ""
        text = "| " + " | ".join(_squash(cell) for cell in cells) + " |"
        self.head = self.head or text.translate(WIDTH)
        own = _ids(cells[0]) if cells else []
        own += [
            ident
            for cell in cells[1:]
            if ID_RE.fullmatch(_plain(cell).strip(" *_`~"))
            for ident in _ids(cell)
        ]
        self.add("row", text, own, defines=bool(own))

    def heading(self, level, title):
        self.items.clear()
        self.section = title
        while self.heads and self.heads[-1][0] >= level:
            self.heads.pop()
        named = tuple(_defined(strip_section_number(title)))
        words = HEADING_NUMBER_RE.sub("", title).translate(WIDTH)
        self.count += 1
        self.heads.append((level, self.count, words, named))
        self.out.append(
            Block(
                title, "heading", title, ("heading", level, words), self.inherited(),
                bool(named), path=tuple(node for _, node, _, _ in self.heads),
                names=tuple(name for n, _, name, _ in self.heads if n > 1),
                hidden=self.hidden,
            )
        )  # fmt: skip


def blocks(body: str) -> list[Block]:
    reader = _Reader()
    lines = normalize_text(body).split("\n")
    fence = ""
    in_table = html = pipeless = False
    for index, raw in enumerate(lines):
        quote = QUOTE_RE.match(raw)
        line = raw[quote.end() :] if quote else raw
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                fence = ""
            elif stripped:
                reader.add("code", line.rstrip())
            continue
        if stripped.startswith(("```", "~~~")):
            reader.flush()
            in_table = html = pipeless = False
            fence = stripped[:3]
            continue
        if "<!--" in stripped:
            reader.flush()
            reader.hidden = True
        after = lines[index + 1] if index + 1 < len(lines) else ""
        after = QUOTE_RE.sub("", after)
        cells = split_table_row(line)
        if cells is None and "|" in line:
            starts = bool(PIPELESS_RE.match(after)) and stripped
            if starts or pipeless:
                if starts:
                    in_table = False
                pipeless = True
                cells = split_table_row(f"|{line.strip().strip('|')}|")
        if cells is None and (html or HTML_ROW_RE.search(line)):
            if re.search(r"<\s*table\b", line, re.I):
                html, in_table = True, False
            if re.search(r"<\s*/\s*table\b", line, re.I):
                html = False
            if stripped:
                reader.flush()
                named = _ids(_squash(TAG_RE.sub(" ", line)))[:1]
                if not in_table:
                    reader.table, reader.head = reader.table + 1, ""
                    in_table = True
                reader.add("row", _squash(line), named, defines=bool(named))
        elif cells is not None:
            reader.flush()
            if not is_separator_row(cells):
                reader.row(cells, new=not in_table)
            in_table = True
        else:
            in_table = pipeless = False
            heading = HEADING_RE.match(line)
            underline = UNDERLINE_RE.match(line)
            bold = None if reader.pending else BOLD_LINE_RE.match(stripped)
            if heading:
                reader.flush()
                reader.heading(len(heading.group(1)), _squash(heading.group(2)))
            elif underline and reader.titled():
                title = _squash(" ".join(text for text, _ in reader.pending))
                reader.pending.clear()
                reader.heading(1 if underline[1][0] == "=" else 2, title)
            elif bold and len(bold[2]) <= 60 and bold[2][-1] not in SENTENCE_END:
                reader.heading(BOLD_LEVEL, _squash(bold[2]).rstrip(":\uff1a"))
            elif not stripped:
                reader.flush()
            else:
                if ITEM_RE.match(line) or _starts_rule(stripped):
                    reader.flush()
                reader.pending.append((line, bool(quote)))
        if reader.hidden and "-->" in stripped:
            reader.flush()
            reader.hidden = False
    reader.flush()
    return reader.out


def _rule_blocks(items: list[Block]) -> set[int]:
    """The blocks (by `id()`) that stand in a rule section."""
    tops = [b for b in items if b.kind == "heading" and b.key[1] == 1]
    title = tops[0].path[-1] if len(tops) == 1 else None
    rules, asks, bare = set(), set(), False
    for block in items:
        text = _plain(block.text)
        named = block.kind == "heading" and bool(RULE_HEADING_RE.search(text))
        if block.kind == "heading" and not named and QUESTION_HEADING_RE.search(text):
            asks.add(block.path[-1])
        if block.defines or block.kind == "row" or named:
            # The title of the page holds everything: only its own text counts. A
            # question section lists questions: it is no rule, and in none for them.
            nodes = [n for n in block.path if n != title or block.path[-1] == title]
            last = max((i for i, n in enumerate(nodes) if n in asks), default=-1)
            rules.update(nodes[last + 1 :] if named or last < 0 else [])
            bare = bare or not block.path
    return {
        id(block)
        for block in items
        if (bare and not block.path)
        or any(n in rules and (n != title or block.path[-1] == n) for n in block.path)
    }


# What flags a block wherever in it the change is.
WHOLE = ("table", "code", "id", "section")


def _reasons(block: Block, rules: set[int]) -> list[str]:
    """What a rule may consist of in the whole block."""
    text = _plain(block.text)
    words = HEADING_NUMBER_RE.sub("", text) if block.kind == "heading" else text
    found = {
        "table": block.kind == "row",
        "code": block.kind == "code",
        "id": bool(block.ids),
        "number": any(c.isdigit() for c in words),
        "comparison": bool(COMPARISON_RE.search(text)),
        "marker": bool(MARKER_RE.search(text)),
        "word": bool(DECISIVE_RE.search(text)),
        "section": id(block) in rules,
    }
    return [name for name, hit in found.items() if hit]


def _tokens(items: list[Block]) -> tuple[list, list[tuple[int, int, int]]]:
    """The words of some blocks with their places `(block, start, end)`; an entry for
    its kind stands before each block."""
    keys, places = [], []
    for index, block in enumerate(items):
        keys.append(block.key[:-1])
        places.append((index, 0, 0))
        for match in TOKEN_RE.finditer(block.text.translate(WIDTH)):
            keys.append(match[0])
            places.append((index, *match.span()))
    return keys, places


def _next_to(keys, places, at: int, step: int, signs: int) -> int:
    """Past what stands next to a change at `at`: the next word (or `signs` CJK
    characters), past brackets, in the same block."""
    index = places[at][0] if 0 <= at < len(keys) else None
    left = signs
    while 0 <= at < len(keys) and places[at][0] == index and left > 0:
        key = keys[at]
        at += step
        if isinstance(key, str) and key not in WRAP:
            left -= 1 if CJK_RE.fullmatch(key) else signs
    return at


def _touched(was: list[Block], now: list[Block]) -> tuple[dict, dict]:
    """The reasons that lie in, or next to, the words that differ between two runs of
    blocks: for each run `{index of the block: reasons}`."""
    old, new = _tokens(was), _tokens(now)
    if len(old[0]) * len(new[0]) > MAX_TOKENS:
        codes = [("replace", 0, len(old[0]), 0, len(new[0]))]
    else:
        codes = difflib.SequenceMatcher(
            None, old[0], new[0], autojunk=False
        ).get_opcodes()
    found: tuple[dict, dict] = ({}, {})
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal":
            continue
        for side, (keys, places), first, last, items in (
            (0, old, i1, i2, was), (1, new, j1, j2, now),
        ):  # fmt: skip
            # A number may stand before a measure word: `10 <measure> seeds`.
            near, wide = (
                range(_next_to(keys, places, first - 1, -1, signs) + 1,
                      _next_to(keys, places, last, 1, signs))
                for signs in (1, 2)
            )  # fmt: skip
            for index in {places[k][0] for k in wide}:
                spans = []
                for reach in (range(first, last), near, wide):
                    inside = [k for k in reach if places[k][0] == index]
                    spans.append(
                        (places[inside[0]][1], places[inside[-1]][2])
                        if inside
                        else (0, 0)
                    )
                hits = _span_reasons(
                    items[index].text,
                    *spans,
                    [k for k in keys[first:last] if isinstance(k, str)],
                )
                found[side].setdefault(index, []).extend(hits)
    return found


def _span_reasons(raw: str, core, near, wide, changed: list[str]) -> list[str]:
    """`core`: where the changed words of a block stand; `near` and `wide`: with their
    neighbours; `changed`: the words."""
    text = raw.translate(WIDTH)

    def meets(pattern, span=near, within=text):
        return any(
            m.start() < span[1] and m.end() > span[0] for m in pattern.finditer(within)
        )

    # The digit of a name (`task-v2`) is no number that a word next to it counts with.
    counts = NAME_RE.sub(
        lambda m: m[0] if m[0][0].isdigit() else " " * len(m[0]), raw
    )
    found = {
        "number": any(c.isdigit() for c in counts[wide[0] : wide[1]]),
        "comparison": meets(COMPARISON_RE)
        or any(key in OPERATORS or re.fullmatch(FORMULA, key, re.S) for key in changed),
        "marker": meets(MARKER_RE),
        "word": meets(DECISIVE_RE),
        # In the text as written: a dash between two words joins no name.
        "name": meets(NAME_RE, core, raw),
    }
    return [name for name, hit in found.items() if hit]


def _tables(items: list[Block]) -> list[tuple[str, tuple]]:
    rows: dict[int, list[Block]] = {}
    for block in items:
        if block.kind == "row":
            rows.setdefault(block.table, []).append(block)
    return [(r[0].section, tuple(b.key for b in r)) for r in rows.values()]


def _by_id(items: list[Block]) -> dict[str, Counter]:
    """What is said of each id, where, under which table head, and whether hidden."""
    found: dict[str, Counter] = {}
    for block in items:
        for ident in block.ids:
            said = (block.key, block.names, block.head, block.hidden)
            found.setdefault(ident, Counter())[said] += 1
    return found


def _natural(ident: str):
    match = re.match(r"([A-Z]+)(\d+)(.*)", ident)
    return (match[1], int(match[2]), match[3]) if match else (ident, 0, "")


def plan_diff(before: str, after: str) -> dict:
    """`{ids, tables, lines, digest, unmapped, sections}` that differ between two PLAN
    bodies.

    `ids`: rule and question ids whose row, line, section or table head changed.
    `tables`: the headings of tables whose cells changed. `lines`: the flagged changes,
    `{section, before, after, why}`, cut for display; `digest`: the sha256 of their full
    texts. `unmapped`: one of them names no id, so nobody can
    tell which pages rest on it. `sections`: every heading something changed under.
    Reflowed text, table padding and full-width digits are no change."""
    old, new = blocks(before), blocks(after)
    old_ids, new_ids = _by_id(old), _by_id(new)
    ids = [
        ident
        for ident in old_ids.keys() | new_ids.keys()
        if old_ids.get(ident) != new_ids.get(ident)
    ]
    old_tables, new_tables = _tables(old), _tables(new)
    gone = Counter(rows for _, rows in old_tables)
    came = Counter(rows for _, rows in new_tables)
    tables = [
        section
        for section, rows in [*old_tables, *new_tables]
        if gone[rows] != came[rows]
    ]

    matcher = difflib.SequenceMatcher(
        None, [b.key for b in old], [b.key for b in new], autojunk=False
    )
    hunks, sections, same = [], [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            hunks.append((old[i1:i2], new[j1:j2]))
            sections += [b.section for b in [*old[i1:i2], *new[j1:j2]]]
        else:
            pairs = list(zip(old[i1:i2], new[j1:j2], strict=True))
            same += pairs
            # The same but for full-width characters.
            sections += [b.section for a, b in pairs if a.text != b.text]

    places = [{}, {}]
    for hunk in hunks:
        for side, items in enumerate(hunk):
            for block in items:
                places[side].setdefault(block.key, set()).add(block.names)
    ruled = _rule_blocks(old), _rule_blocks(new)
    rules = ruled[0] | ruled[1]

    # Blocks with the same words that joined or left a rule section, or that stand
    # under another heading and say something a rule may consist of.
    shifted = [
        (a, b)
        for a, b in same
        if a.kind != "heading"
        and (
            (id(a) in ruled[0]) != (id(b) in ruled[1])
            or (a.names != b.names and (_reasons(a, rules) or _reasons(b, rules)))
        )
    ]
    moved = {id(block) for pair in shifted for block in pair}
    titles = set()  # the flagged headings

    def why(block, side, touched):
        out = [name for name in _reasons(block, rules) if name in WHOLE]
        out += [name for name in dict.fromkeys(touched) if name not in out]
        elsewhere = places[1 - side].get(block.key, set())
        if elsewhere and elsewhere != {block.names}:
            out.append("moved")
        if block.kind == "heading" and any(
            block.path[-1] in other.path and other is not block
            and (id(other) in moved or _reasons(other, rules))
            for other in (old, new)[side]
        ):  # fmt: skip
            out.append("heading")
            titles.add((side, block.path[-1]))
        return out

    flagged_lines, texts, unmapped = [], [], False

    def flag(section, before, after, reasons):
        texts.append((section, before, after))
        cut = _samples(before, after)
        flagged_lines.append(
            {
                "section": section,
                "before": cut[0],
                "after": cut[1],
                "why": list(dict.fromkeys(reasons)),
            }
        )

    def joined(items):
        return " / ".join(block.text for block in items)

    for hunk in hunks:
        touched = _touched(*hunk)
        hits = [
            [
                (b, reasons)
                for i, b in enumerate(items)
                if (reasons := why(b, side, touched[side].get(i, [])))
            ]
            for side, items in enumerate(hunk)
        ]
        if not any(hits):
            continue
        unmapped = unmapped or any(not b.ids for side in hits for b, _ in side)
        flag(
            (hits[1] or hits[0])[0][0].section,
            # What the other side says, also when nothing in it was a reason.
            joined([b for b, _ in hits[0]] or hunk[0]),
            joined([b for b, _ in hits[1]] or hunk[1]),
            [name for side in hits for _, names in side for name in names],
        )
    for a, b in shifted:
        if not any(
            (side, node) in titles
            for side, block in enumerate((a, b))
            for node in block.path
        ):
            unmapped = unmapped or not (a.ids and b.ids)
            sections.append(b.section)
            flag(b.section, a.text, b.text, ["moved"])
    # A list in a rule section whose items got other numbers.
    renumbered = [
        (a, b) for a, b in same if a.number != b.number and {id(a), id(b)} & rules
    ]
    if renumbered:
        unmapped = unmapped or any(not b.ids for _, b in renumbered)
        sections += [b.section for _, b in renumbered]
        flag(
            renumbered[0][1].section,
            *(
                " / ".join(f"{b.number}. {b.text}".removeprefix(". ") for b in side)
                for side in zip(*renumbered, strict=True)
            ),
            ["number", "section"],
        )
    return {
        "ids": sorted(ids, key=_natural),
        "tables": list(dict.fromkeys(tables)),
        "lines": flagged_lines,
        "digest": hashlib.sha256(
            json.dumps(texts, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "unmapped": unmapped,
        "sections": list(dict.fromkeys(sections)),
    }


def _samples(before: str, after: str) -> list[str]:
    """Both texts, cut to a window that shows where they start to differ."""
    same = 0
    for left, right in zip(before, after, strict=False):
        if left != right:
            break
        same += 1
    start = max(0, same - SAMPLE // 4) if max(map(len, (before, after))) > SAMPLE else 0
    return [
        ("…" if start and text else "")
        + text[start : start + SAMPLE]
        + ("…" if len(text) > start + SAMPLE else "")
        for text in (before, after)
    ]


def flagged(changed: dict) -> bool:
    """Whether the change touches anything that a rule may consist of."""
    return bool(changed["ids"] or changed["tables"] or changed["lines"])


def changed_lines(changed: dict) -> list[str]:
    """What changed, for a reader without --json."""
    return [
        *(
            f"changed {name}: {', '.join(changed[name])}"
            for name in ("ids", "tables", "sections")
            if changed[name]
        ),
        *(
            f"flagged ({', '.join(n['why'])}): {n['before'] or '(none)'} -> "
            f"{n['after'] or '(none)'}"
            for n in changed["lines"]
        ),
    ]


def cites(text: str, ids) -> list[str]:
    """Which of `ids` the text names (`R1` in `R10` or `X-R1` does not count)."""
    found = set(_ids(text))
    return [ident for ident in ids if ident in found]


def known_ids(body: str) -> list[str]:
    """The rule and question ids a PLAN body defines."""
    items = [b for b in blocks(body) if b.defines]
    return sorted({i for b in items for i in b.ids}, key=_natural)


def unified(before: str, after: str, old: str, new: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            before.splitlines(), after.splitlines(), old, new, lineterm=""
        )
    )

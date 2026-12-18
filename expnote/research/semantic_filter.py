"""Rule-based text filters that keep the semantic index to prose meaning.

Lexical search (FTS5) already finds exact ids, numbers and paths, and a hybrid
search fuses both, so the embedding leg only needs what a sentence means. Two
filters keep wasted text out of a (paid) embedding request:

- `strip_numeric` drops Markdown table rows whose cells are mostly numbers (a
  table keeps its header row) and runs of numeric-dominated lines such as a
  pasted metric dump; prose with numbers in it is left alone;
- `split_run` composes one compact text per experiment run from the fields of
  `ref_text.run_text`: status, the short human-written fields and the
  descriptive metadata, without paths, commands, URLs, hashes, timestamps,
  host or container names or very long machine values. Long human-written
  fields are reported as kept apart, so the caller gives them their own
  chunks.

Pure functions of text; nothing here reads a database or the network.
"""

from __future__ import annotations

import dataclasses
import re

# A human-written field longer than this (characters) gets chunks of its own.
INLINE_MAX = 400
# A value of one token (no spaces) longer than this is a machine value.
TOKEN_MAX = 48
# Nested JSON in a metadata value is kept only when it is this short.
JSON_MAX = 120
# A table row is numeric at this share of numeric, empty or dash cells.
ROW_RATIO = 0.6
# A dump line is numeric at this share of numeric tokens; at least this many
# consecutive lines make a dump.
LINE_RATIO = 0.5
DUMP_LINES = 4
DEFAULT_MIN_CHARS = 40

FIELDS = ("status", "purpose", "relation", "result", "analysis", "metadata")
HUMAN_FIELDS = ("purpose", "relation", "result", "analysis")

# ---- numeric tables and dumps -----------------------------------------------------

_NUM = r"[<>~≈≤≥±+\-−–]?\s?\d[\d,._]*(?:[eE][+\-]?\d+)?"
_NUMERIC_CELL = re.compile(
    rf"^{_NUM}(?:\s*±\s*{_NUM})?(?:\s*\(\s*{_NUM}\s*%?\s*\))?\s*%?\s*"
    r"[A-Za-zµμ/²³]{0,5}$"
)
_BLANK_CELL = re.compile(r"^(?:[-–—−_.]*|n/?a|nan|[-+]?inf)$", re.IGNORECASE)
_KEYED_NUMBER = re.compile(rf"^[^\W\d][\w./-]*[=:]\s*{_NUM}\s*%?$")
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_SEPARATOR_CELL = re.compile(r"^\s*:?-+:?\s*$")
_SPLIT_TOKENS = re.compile(r"[\s,;]+")
_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_EXCESS_BLANKS = re.compile(r"\n{3,}")


def _cells(line: str) -> list[str]:
    return line.strip()[1:-1].split("|")


def _numeric_cell(cell: str) -> bool:
    text = cell.strip().strip("*_`").strip()
    return bool(_BLANK_CELL.match(text) or _NUMERIC_CELL.match(text))


def _numeric_row(line: str) -> bool:
    cells = _cells(line)
    if len(cells) < 2:
        return False
    return sum(map(_numeric_cell, cells)) / len(cells) >= ROW_RATIO


def _separator(line: str) -> bool:
    cells = _cells(line)
    return bool(cells) and all(_SEPARATOR_CELL.match(c) for c in cells)


def _dump_line(line: str) -> bool:
    tokens = [t for t in _SPLIT_TOKENS.split(_LIST_MARK.sub("", line).strip()) if t]
    if len(tokens) < 3:
        return False
    hits = sum(
        bool(_NUMERIC_CELL.match(t.strip("*_`")) or _KEYED_NUMBER.match(t))
        for t in tokens
    )
    return hits / len(tokens) >= LINE_RATIO


def _drop_tables(lines: list[str], drop: list[bool]) -> None:
    index = 0
    while index < len(lines):
        if not _TABLE_ROW.match(lines[index]):
            index += 1
            continue
        end = index
        while end < len(lines) and _TABLE_ROW.match(lines[end]):
            end += 1
        block = range(index, end)
        header = len(block) > 1 and _separator(lines[index + 1])
        body = block[2:] if header else block
        gone = [i for i in body if _numeric_row(lines[i])]
        for i in gone:
            drop[i] = True
        if header and len(gone) == len(body):
            drop[index + 1] = True  # nothing left to separate from the header
        index = end


def _drop_dumps(lines: list[str], drop: list[bool]) -> None:
    run: list[int] = []

    def flush() -> None:
        if len(run) >= DUMP_LINES:
            for i in run:
                drop[i] = True
        run.clear()

    for i, line in enumerate(lines):
        if not drop[i] and not _TABLE_ROW.match(line) and _dump_line(line):
            run.append(i)
        else:
            flush()
    flush()


def _drop_empty_fences(lines: list[str], drop: list[bool]) -> None:
    opener = None
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("```"):
            continue
        if opener is None:
            opener = i
        else:
            inner = range(opener + 1, i)
            if (
                inner
                and all(drop[j] or not lines[j].strip() for j in inner)
                and any(drop[j] for j in inner)
            ):
                for j in (opener, i, *inner):
                    drop[j] = True
            opener = None


def strip_numeric(text: str) -> str:
    """`text` without numeric table rows and numeric dumps (else unchanged).

    A table keeps its header row (and its separator while data rows remain); a
    dump needs `DUMP_LINES` consecutive lines in which half of the tokens are
    numbers or `key=number`, so a sentence with numbers in it is never cut.
    """
    lines = text.split("\n")
    drop = [False] * len(lines)
    _drop_tables(lines, drop)
    _drop_dumps(lines, drop)
    _drop_empty_fences(lines, drop)
    if not any(drop):
        return text
    survivors = [line for line, gone in zip(lines, drop, strict=True) if not gone]
    kept = _EXCESS_BLANKS.sub("\n\n", "\n".join(survivors)).strip("\n")
    return kept + "\n" if kept and text.endswith("\n") else kept


def meaningful_chars(text: str) -> int:
    """Letters in `text` (any script): digits, punctuation and table syntax do
    not carry meaning."""
    return sum(c.isalpha() for c in text)


# ---- run records ------------------------------------------------------------------

_MACHINE_KEYS = frozenset(
    "path paths dir dirs directory folder file files filename log logs cmd command "
    "cmdline argv args cwd url uri link host hostname container image pid ip port "
    "node pod commit sha sha1 sha256 md5 hash checksum digest uuid token secret "
    "password".split()
)  # fmt: skip
_TIME_SUFFIX = frozenset("at time timestamp date datetime ts tz".split())
_COMMANDS = frozenset(
    "python python3 bash sh zsh docker docker-compose podman kubectl torchrun "
    "accelerate deepspeed mpirun srun sbatch nohup conda pip uv git make export cd "
    "ssh scp rsync tmux nvidia-smi uvicorn npm node java".split()
)  # fmt: skip
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://|^git@\S+:")
_ENV_PREFIX = re.compile(r"^(?:[A-Z_][A-Z0-9_]*=\S*\s+)+\S")
_FLAG = re.compile(r"\s--[A-Za-z][\w-]*(?:[= ]|$)")
_CHAIN = re.compile(r"\s(?:&&|\|\||\|)\s")
_FILE_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_HEX_ID = re.compile(r"^(?:[A-Za-z0-9]+[:=])?[0-9a-fA-F]{12,}$")
_SHORT_HASH = re.compile(r"^(?=.*\d)(?=.*[a-f])[0-9a-f]{7,11}$")
_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_STAMP = re.compile(
    r"^(?:\d{4}[-/]\d{2}[-/]\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    r"(?:Z|[+-]\d{2}:?\d{2})?)?|\d{1,2}:\d{2}(?::\d{2})?|\d{10}(?:\d{3})?)$"
)
_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?$")
_HOST_PORT = re.compile(r"^[A-Za-z][\w.\-]*:\d{2,5}$")
_NAMED_HASH = re.compile(r"^[A-Za-z][\w.]*-[0-9a-f]{6,}$")
_ANYWHERE = re.compile(
    r"\w+://|(?:^|[\s\"\[,])(?:/|~/|\./|\.\./)[\w.\-]|\b[0-9a-f]{16,}\b"
    r"|\d{4}-\d{2}-\d{2}T"
)
_KEY_LINE = re.compile(r"^([^\s:]+): ?(.*)$")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_CJK = re.compile("[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _key_tokens(key: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", _CAMEL.sub("_", key).lower()) if t]


def _prose(value: str) -> bool:
    """Human-written text: mostly letters, in sentences."""
    letters = meaningful_chars(value)
    if letters < 40 or letters / len(value) < 0.6:
        return False
    return value.count(" ") >= 4 or bool(_CJK.search(value))


def _machine_value(value: str) -> bool:
    head = value.split(None, 1)[0] if value.split() else ""
    single = len(value.split()) == 1
    if _URL.match(value) or (single and "://" in value):
        return True
    if _HEX_ID.match(value) or _UUID.match(value) or _SHORT_HASH.match(value):
        return True
    if _STAMP.match(value) or _IPV4.match(value) or _HOST_PORT.match(value):
        return True
    if value.startswith(("/", "~/", "./", "../")) or re.match(r"^[A-Za-z]:\\", value):
        return True
    if single and ("/" in value or "\\" in value):
        parts = [p for p in re.split(r"[/\\]", value) if p]
        if len(parts) >= 3 or (len(parts) == 2 and _FILE_EXT.search(parts[-1])):
            return True
    if single and _NAMED_HASH.match(value):
        return True
    if head.rsplit("/", 1)[-1] in _COMMANDS and not single:
        return True
    if _ENV_PREFIX.match(value) or _FLAG.search(value) or _CHAIN.search(value):
        return True
    return False


def _classify(key: str, value: str) -> str:
    """`keep`, `long` (human-written, kept apart) or `drop` for one metadata entry."""
    text = value.strip()
    tokens = _key_tokens(key)
    if not text or (
        tokens and (tokens[-1] in _TIME_SUFFIX or _MACHINE_KEYS & set(tokens))
    ):
        return "drop"
    if text[0] in "{[":
        return "drop" if len(text) > JSON_MAX or _ANYWHERE.search(text) else "keep"
    if _machine_value(text):
        return "drop"
    if len(text) > INLINE_MAX:
        return "long" if _prose(text) else "drop"
    if len(text.split()) == 1 and len(text) > TOKEN_MAX:
        return "drop"
    return "keep"


def _entries(raw: str) -> list[tuple[str, str]]:
    """`key: value` lines of a run's metadata (a line that is no `key:` continues
    the value before it)."""
    out: list[list[str]] = []
    for line in raw.split("\n"):
        found = _KEY_LINE.match(line)
        if found:
            out.append([found.group(1), found.group(2)])
        elif out:
            out[-1][1] += "\n" + line
    return [(key, value) for key, value in out]


def parse_run(text: str) -> dict[str, str]:
    """The fields of a `ref_text.run_text` text: `head` (the `# id topic` line),
    then `status`, `purpose`, ..., `metadata` where present.

    Field headings are looked for in their fixed order, so a `## result` line
    inside a purpose is the start of the result field (text is never lost, only
    attributed to the field that follows).
    """
    lines = text.split("\n")
    fields = {"head": lines[0] if lines else ""}
    name: str | None = None
    buffer: list[str] = []
    after = 0
    for line in lines[1:]:
        heading = field_heading(line, after)
        if heading:
            if name:
                fields[name] = "\n".join(buffer).strip()
            name, buffer, after = heading, [], FIELDS.index(heading) + 1
        else:
            buffer.append(line)
    if name:
        fields[name] = "\n".join(buffer).strip()
    return fields


def field_heading(line: str, after: int = 0) -> str | None:
    """The run field `line` opens (`## name`), when it is one at or past `after`."""
    if line.startswith("## "):
        name = line[3:].strip()
        if name in FIELDS and FIELDS.index(name) >= after:
            return name
    return None


@dataclasses.dataclass(frozen=True)
class RunParts:
    compact: str  # the one chunk body of the run
    long_fields: frozenset[str]  # human-written fields kept apart
    long_meta: str  # long human-written metadata values, kept apart ("" none)


def split_run(text: str, apart: frozenset[str] | None = None) -> RunParts:
    """One compact body for a run, and what is kept apart.

    `apart` names the fields the caller can give chunks of their own (`metadata`
    stands for its long values); everything else stays in the compact body
    whatever its length. `None` keeps everything inline (a short run).
    """
    apart = apart or frozenset()
    fields = parse_run(text)
    lines: list[str] = []
    if fields.get("status"):
        lines.append(f"status: {fields['status']}")
    long_fields = set()
    for name in HUMAN_FIELDS:
        value = fields.get(name, "")
        if not value:
            continue
        if len(value) > INLINE_MAX and name in apart:
            long_fields.add(name)
        else:
            lines.append(f"{name}: {value}")
    long_meta: list[str] = []
    for key, value in _entries(fields.get("metadata", "")):
        kind = _classify(key, value)
        if kind == "long" and "metadata" not in apart:
            kind = "keep"
        if kind == "keep":
            lines.append(f"{key}: {value.strip()}")
        elif kind == "long":
            long_meta.append(f"{key}: {value.strip()}")
    return RunParts("\n".join(lines), frozenset(long_fields), "\n".join(long_meta))

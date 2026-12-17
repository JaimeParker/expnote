"""Parsed `.jsonl` / `.csv` rows for the `table` component (contract 6.2)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

MAX_BYTES = 16 * 1024 * 1024
MAX_LIMIT = 2000
DEFAULT_LIMIT = 500
EXTENSIONS = {".jsonl": "jsonl", ".csv": "csv"}


class TooLarge(Exception):
    """The file is over `MAX_BYTES` (the route answers 413)."""


class Unreadable(Exception):
    """The file is not valid CSV (the route answers 422)."""


class _Page:
    def __init__(self, offset: int, limit: int) -> None:
        self.offset = offset
        self.limit = limit
        self.rows: list[dict[str, Any]] = []
        self.columns: list[str] = []
        self.total = 0
        self.invalid = 0

    def add(self, row: dict[str, Any]) -> None:
        for key in row:
            if key not in self.columns:
                self.columns.append(key)
        if self.offset <= self.total < self.offset + self.limit:
            self.rows.append(row)
        self.total += 1


def _no_constant(name: str) -> Any:
    raise ValueError(name)  # NaN / Infinity are not JSON


def _jsonl(handle: Any, page: _Page) -> None:
    for line in handle:
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line, parse_constant=_no_constant)
        except ValueError:
            page.invalid += 1
            continue
        page.add(value if isinstance(value, dict) else {"value": value})


def _csv(handle: Any, page: _Page) -> None:
    reader = csv.DictReader(handle, restkey="_extra", restval=None)
    try:
        for record in reader:
            page.add(dict(record))
    except csv.Error as error:
        raise Unreadable("invalid CSV") from error
    for name in reader.fieldnames or []:
        if name not in page.columns:
            page.columns.append(name)


def read_rows(
    path: Path, offset: int = 0, limit: int = DEFAULT_LIMIT
) -> dict[str, Any]:
    """One page of rows as objects; `columns` and `total` cover the whole file.

    JSONL lines that are not valid JSON are skipped and counted in `invalid`;
    a line that is not an object becomes `{"value": ...}`. CSV values stay
    strings. Raises `TooLarge` over `MAX_BYTES`.
    """
    fmt = EXTENSIONS[path.suffix.lower()]
    if path.stat().st_size > MAX_BYTES:
        raise TooLarge
    limit = max(1, min(limit, MAX_LIMIT))
    page = _Page(max(0, offset), limit)
    encoding = "utf-8-sig" if fmt == "csv" else "utf-8"
    with path.open(encoding=encoding, errors="replace", newline="") as handle:
        (_csv if fmt == "csv" else _jsonl)(handle, page)
    return {
        "format": fmt,
        "columns": page.columns,
        "rows": page.rows,
        "total": page.total,
        "offset": page.offset,
        "limit": page.limit,
        "invalid": page.invalid,
    }

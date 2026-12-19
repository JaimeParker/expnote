#!/usr/bin/env python3
"""Check that the English and Simplified Chinese documentation trees mirror.

Every published page under ``docs/`` has an exact counterpart under
``docs/zh/``, and the same page paths are used on both sides. Three English
pages are intentionally English-only (they predate the bilingual tree):

* ``research-vault``
* ``agent-quickstart``
* ``guides/discussion-agent-guide``

The script also checks MyST/RST target labels: no label may be defined twice
in one language, and no label may be shared across the two languages (Sphinx
aborts the build on a duplicate label anyway; this says which files).

Usage::

    python docs/scripts/check_parity.py           # human-readable report
    python docs/scripts/check_parity.py --json    # machine-readable report

Exit status is 0 when the trees mirror and the labels are unique, 1 otherwise.
Standard library only, so it runs in the Read the Docs build environment and
in a bare checkout.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Published sections, each mirrored under docs/zh/<section>/.
SECTIONS = (
    "start",
    "runs",
    "sop",
    "concepts",
    "tutorials",
    "guides",
    "reference",
    "templates",
)
# Root pages: docs/index.rst and the English-only legacy pages that still live
# at the top level (docs/research-vault.md, docs/agent-quickstart.md).
SKIP_ROOT_PAGES = frozenset({"README"})
# English-only pages, relative to the page root and without a suffix.
ENGLISH_ONLY = frozenset(
    {
        "research-vault",
        "agent-quickstart",
        "guides/discussion-agent-guide",
    }
)
PAGE_SUFFIXES = (".md", ".rst")

MYST_LABEL = re.compile(r"^\(([A-Za-z0-9][A-Za-z0-9._:-]*)\)=\s*$")
RST_LABEL = re.compile(r"^\.\. _([^:`]+):\s*$")


def page_key(path: Path, root: Path) -> str:
    """The page's identity: its path below the root, without the suffix."""
    return path.relative_to(root).with_suffix("").as_posix()


def collect(root: Path) -> dict[str, list[Path]]:
    """Map page key to the files that define it (normally exactly one)."""
    pages: dict[str, list[Path]] = {}
    for section in SECTIONS:
        directory = root / section
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            if path.is_file() and path.suffix in PAGE_SUFFIXES:
                pages.setdefault(page_key(path, root), []).append(path)
    for path in sorted(root.iterdir()):
        key = path.stem
        if (
            path.is_file()
            and path.suffix in PAGE_SUFFIXES
            and key not in SKIP_ROOT_PAGES
        ):
            pages.setdefault(key, []).append(path)
    return pages


def labels_of(path: Path) -> list[str]:
    """Target labels defined by one page, in file order."""
    labels = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        match = MYST_LABEL.match(line) or RST_LABEL.match(line)
        if match:
            labels.append((f"{path}:{number}", match.group(1).strip()))
    return labels


def display(path: Path, docs: Path) -> str:
    return path.relative_to(docs.parent).as_posix()


def check(docs: Path) -> tuple[list[str], list[str], int, int]:
    """Return (problems, warnings, english page count, chinese page count)."""
    english = collect(docs)
    chinese = collect(docs / "zh")
    problems: list[str] = []
    warnings: list[str] = []

    for key in sorted(english):
        chinese_files = chinese.get(key)
        if key in ENGLISH_ONLY:
            if chinese_files:
                problems.append(
                    f"{key}: English-only page also exists in Chinese "
                    f"({', '.join(display(p, docs) for p in chinese_files)})"
                )
            continue
        if not chinese_files:
            problems.append(
                f"{key}: missing Chinese mirror "
                f"({', '.join(display(p, docs) for p in english[key])})"
            )
            continue
        english_suffixes = {p.suffix for p in english[key]}
        chinese_suffixes = {p.suffix for p in chinese_files}
        if english_suffixes != chinese_suffixes:
            warnings.append(
                f"{key}: language trees use different source formats "
                f"({sorted(english_suffixes)} vs {sorted(chinese_suffixes)})"
            )
    for key in sorted(chinese):
        if key not in english:
            problems.append(
                f"{key}: Chinese page without an English original "
                f"({', '.join(display(p, docs) for p in chinese[key])})"
            )

    seen: dict[str, list[str]] = {"en": [], "zh": []}
    where: dict[tuple[str, str], str] = {}
    for language, pages in (("en", english), ("zh", chinese)):
        for key in sorted(pages):
            for path in pages[key]:
                for location, label in labels_of(path):
                    if (language, label) in where:
                        problems.append(
                            f"duplicate {language} label {label}: "
                            f"{where[(language, label)]} and {location}"
                        )
                    else:
                        where[(language, label)] = location
                    seen[language].append(label)

    shared = sorted(set(seen["en"]) & set(seen["zh"]))
    for label in shared:
        problems.append(
            f"label {label} is defined in both languages "
            f"({where[('en', label)]} and {where[('zh', label)]}); "
            f"prefix it, for example (en-{label}) and (zh-{label})"
        )

    return problems, warnings, len(english), len(chinese)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the English/Chinese documentation mirror."
    )
    parser.add_argument(
        "--docs",
        type=Path,
        default=None,
        help="the docs directory (default: the parent of this script)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print the report as JSON"
    )
    args = parser.parse_args(argv)
    docs = (args.docs or Path(__file__).resolve().parents[1]).resolve()
    if not (docs / "zh").is_dir():
        print(f"docs/zh/ not found under {docs}", file=sys.stderr)
        return 1

    problems, warnings, english_count, chinese_count = check(docs)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": not problems,
                    "english": english_count,
                    "chinese": chinese_count,
                    "warnings": warnings,
                    "problems": problems,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
        return 0 if not problems else 1

    print(f"english pages: {english_count}")
    print(f"chinese pages: {chinese_count}")
    for warning in warnings:
        print(f"warning: {warning}")
    for problem in problems:
        print(f"problem: {problem}")
    if problems:
        print(f"FAIL: {len(problems)} problem(s)")
        return 1
    print("OK: every page mirrors across languages and every label is unique")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

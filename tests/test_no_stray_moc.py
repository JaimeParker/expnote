# ruff: noqa: E501
"""Guard: the MOC -> Collection rename leaves no stray MOC name behind.

Walks every tracked (and not-yet-ignored new) file and fails on a MOC
reference that is not in ``ALLOWED``. Each allow-list entry is a regex matched
against the offending *line* of that one file, with the reason it stays.
A stale entry (one that no longer matches any line) fails too, so the list
cannot outlive the thing it excuses.

Not MOC references, so never hit: ``mock*``, ``moccasin``, ``demoComments``,
``numoctaves`` and the vendored ``expnote/research/static/{mermaid,katex}/``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# A MOC name: the word MOC(s) in any case; `moc_x`, `x_moc`, `moc-x`;
# camel/Pascal forms (`mocNavHtml`, `ensureMocs`, `MocPage`).
MOC_RE = re.compile(
    r"(?i:\bmocs?\b|moc_|_mocs?(?![a-z0-9])|(?<![a-z])moc-)"
    r"|(?<=[a-z])Mocs?(?![a-z])"
    r"|(?<![A-Za-z])mocs?[A-Z]"
    r"|Moc[A-Z]",
    re.ASCII,
)

VENDORED = ("expnote/research/static/mermaid/", "expnote/research/static/katex/")

# Whole-file exceptions: the file exists to talk about the old names.
WHOLE_FILE = {
    "tests/test_collection_rename.py": "builds the legacy schema/config and tests the migration",
    "tests/test_no_stray_moc.py": "this guard names the old patterns",
    "docs/guides/collection-rename.md": "upgrade note: old name -> new name",
    "docs/zh/guides/collection-rename.md": "upgrade note: old name -> new name",
}

# Per-file, per-line exceptions: path -> [(line regex, reason)].
ALLOWED: dict[str, list[tuple[str, str]]] = {
    # --- migration and legacy reads --------------------------------------
    "expnote/db.py": [
        (r"Migrated default MOC\.", "old seed summary, exact-match UPDATE of the legacy row"),
        (r"pre-collection schema \(MOC\)", "error message naming the old schema"),
        (r"the MOC -> collection\s*$", "migrate() docstring"),
        (r"pre-collection \(MOC\) names", "legacy-shape detector docstring"),
        (r"_rename_moc_to_collection", "the migration step"),
        (r"\bmocs\b", "old table name"),
        (r"moc_entries", "old table name"),
        (r"moc_id", "old column name"),
        (r"moc_path", "old column name"),
        (r"MOC -> collection", "migration docstring"),
    ],
    "expnote/cli.py": [
        (r"moc_path", "legacy config key: read as fallback / dropped when index_path is set"),
    ],
    "expnote/markdown.py": [
        (r'expnote:moc-table', "legacy marker, still read and converted in place"),
        (r'config\["moc_path"\]', "legacy config key read"),
    ],
    "expnote/research/migrate_backup.py": [
        (r'"moc_path"', "legacy config key listed among the projection keys to back up"),
    ],
    "AGENTS.md": [
        (r"expnote:moc-table", "the rule that legacy markers are still read"),
    ],
    "expnote/research/static/nav.js": [
        (r"#/mocs?\b|\(mocs\?\)|legacy\[1\] === \"mocs\"|mocs\?", "old-hash redirect (bookmarks)"),
    ],
    "tests/research/js/nav_cache.mjs": [
        (r"old MOC name|#/mocs?\b|baseline-moc|moccasin|mocsx|topic/moc|q=moc", "tests the old-hash redirect"),
    ],
    # --- the user's own Obsidian hub notes (`*MOC.md`, type project-moc) ---
    "expnote/research/migrate.py": [(r"project-moc", "hub note type")],
    "expnote/research/migrate_plan.py": [
        (r"\*MOC\.md|\bmoc\b|moc-wording|propose_moc_wording", "hub note glob and proposal file"),
    ],
    "expnote/research/migrate_templates.py": [
        (r"propose_moc_wording|MOC lines|MOC wording|\bmoc_text\b|\bMOC\b", "hub note wording proposal"),
    ],
    "tests/research/migkit.py": [
        (r'^MOC = |type: project-moc|# Off MOC|"Off MOC\.md": MOC|Baseline MOC\.md|"# moc\\n"',
         "hub note fixtures"),
    ],
    "tests/research/test_migration.py": [
        (r"proposed--moc-wording|Off MOC\.md|\bmoc\b", "hub note fixtures and proposal file"),
    ],
    # --- tests of the legacy marker and the legacy config key -------------
    "tests/test_markdown.py": [
        (r"moc_path", "legacy config key stays readable"),
        (r"expnote:moc-table|^# --- legacy", "legacy marker tests"),
        (r"Experiment MOC", "the old generated heading must be gone"),
    ],
    "tests/test_cli.py": [
        (r"moc_path|notes/moc\.md|Project MOC\.md", "legacy config key: read as fallback, never written"),
    ],
    # --- docs: pointers to the upgrade note, and old names kept on purpose --
    "docs/guides/index.md": [(r"MOC is now Collection", "pointer to the upgrade note")],
    "docs/zh/guides/index.md": [(r"MOC 改名为合集", "pointer to the upgrade note")],
    "docs/guides/backup-and-restore.md": [(r"MOC → Collection upgrade", "pointer to the upgrade note")],
    "docs/zh/guides/backup-and-restore.md": [(r"MOC 改名为合集", "pointer to the upgrade note")],
    "docs/guides/upgrade-and-rollback.md": [(r"MOC → Collection", "pointer to the upgrade note")],
    "docs/zh/guides/upgrade-and-rollback.md": [(r"MOC 改名为合集", "pointer to the upgrade note")],
    "docs/reference/storage-layout.md": [
        (r"MOC → Collection rename|`moc\.(add|update|delete)`|`moc_id`", "old event names in pre-rename log lines"),
    ],
    "docs/zh/reference/storage-layout.md": [
        (r"MOC 改名为合集|`moc\.(add|update|delete)`|`moc_id`", "old event names in pre-rename log lines"),
    ],
    "docs/guides/web-ui-research.md": [(r"`MOC`,", "MOC in the list of untranslated research ids")],
    "docs/zh/guides/web-ui-research.md": [(r"`MOC`、", "MOC in the list of untranslated research ids")],
    "docs/design/run-templates.md": [
        (r"moc_columns|/api/mocs|\bMOC\b|expnote:moc-table", "historical design doc, kept as written"),
    ],
}


def _tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    names = [n for n in result.stdout.decode("utf-8").split("\0") if n]
    return [n for n in names if not n.startswith(VENDORED) and (ROOT / n).is_file()]


def _lines(rel: str) -> list[str]:
    try:
        return (ROOT / rel).read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        return []  # binary file


def test_pattern_matches_moc_but_not_lookalikes():
    for hit in [
        "MOC", "mocs", "an MOC.", "moc_path", "moc_id", "_moc", "ensure_moc_x", "moc-nav",
        "data-cell=\"moc\"", "mocNavHtml", "ensureMocs", "forgetMocs", "MocPage", "MOC_TTL_MS",
        "mocsPromise", "#/mocs", "runs.moc.x", "合集 (MOC)", "MOC改名", "/api/mocs/{id}",
    ]:
        assert MOC_RE.search(hit), hit
    for miss in [
        "mock", "mocked", "_mock", "mock_x", "moccasin", "demoComments", "numoctaves",
        "democracy", "monocle", "Mock-up", "collection", "collections",
    ]:
        assert not MOC_RE.search(miss), miss


def test_no_stray_moc_names():
    stray: list[str] = []
    used: set[tuple[str, str]] = set()
    for rel in _tracked_files():
        if rel in WHOLE_FILE:
            continue
        if MOC_RE.search(rel):
            stray.append(f"{rel}: file name")
        allowed = ALLOWED.get(rel, [])
        for number, line in enumerate(_lines(rel), start=1):
            if not MOC_RE.search(line):
                continue
            matched = [pat for pat, _ in allowed if re.search(pat, line)]
            used.update((rel, pat) for pat in matched)
            if not matched:
                stray.append(f"{rel}:{number}: {line.strip()[:140]}")
    assert not stray, "stray MOC names (rename them, or allow-list with a reason):\n" + "\n".join(stray)

    stale = [
        f"{rel}: {pat}"
        for rel, entries in ALLOWED.items()
        for pat, _ in entries
        if (rel, pat) not in used
    ]
    assert not stale, "allow-list entries that no longer match a line:\n" + "\n".join(stale)

    tracked = set(_tracked_files())
    missing = [rel for rel in [*WHOLE_FILE, *ALLOWED] if rel not in tracked]
    assert not missing, f"allow-listed files that do not exist: {missing}"

"""The documents a project keeps in its state folder, in a backup.

A split or standalone project has its execution plans, templates, protocols and
proposals as files next to its stores (`ops/`, `templates/`, ...). They travel like the
figures: one blob per content on the remote, and a `material-index.json`
(`{path below the state folder: sha256}`) in the bundle.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from expnote.research.backup_content import read_index, safe_path  # noqa: F401
from expnote.research.layout import MATERIAL_FOLDERS
from expnote.research.newnote import DEFAULT_FOLDERS

INDEX = "material-index.json"
FILES = ("template-sources.toml",)
FOLDERS = frozenset({*MATERIAL_FOLDERS, *DEFAULT_FOLDERS.values(), "proposals"})
# What a push takes in another way, or leaves out on purpose: the figures and
# revisions, copies, bookkeeping, and the record of a detach on this machine.
KNOWN = frozenset(
    {
        "annotations.sqlite", "decisions.sqlite", "todos.sqlite", "events.jsonl",
        "profile.md", "images", "images-restored", "revisions", "index", "journal",
        "migration", "backups", "spill", "exports", "template-backups", "detach.json",
    }
)  # fmt: skip


def folders(state: Path) -> set[str]:
    """The material folders of a project: the usual ones and those its profile names."""
    from expnote.research.errors import ResearchError
    from expnote.research.frontmatter import (
        FrontmatterError,
        load_frontmatter,
        split_frontmatter,
    )

    named: list[object] = []
    try:
        head = split_frontmatter((state / "profile.md").read_text("utf-8-sig"))[0]
        data = load_frontmatter(head)[0] if head else {}
        for section, keys in (("folders", None), ("templates", ("dir",))):
            value = data.get(section)
            if isinstance(value, dict):
                named += [value.get(k) for k in keys] if keys else value.values()
    except (OSError, UnicodeError, ResearchError, FrontmatterError):
        pass  # the profile is another check's concern: the usual folders still travel
    first = {v.split("/")[0] for v in named if safe_path(v)}
    return set(FOLDERS) | {n for n in first - KNOWN if not n.startswith(".")}


def _files(state: Path, tops: set[str]) -> tuple[list[Path], list[tuple[Path, str]]]:
    from expnote.research.backup import _EXCLUDED_LEAF
    from expnote.research.detach import walk

    found: list[Path] = []
    other: list[tuple[Path, str]] = []
    for top in sorted(tops):
        path = state / top
        if path.is_symlink():
            other.append((path, "symbolic link"))
        elif path.is_dir():
            files, skipped = walk(path)
            found += files
            other += skipped
    for name in FILES:
        path = state / name
        if path.is_symlink():
            other.append((path, "symbolic link"))
        elif path.is_file():
            found.append(path)
    return [p for p in found if not _EXCLUDED_LEAF.search(p.name)], other


def collect(out, pid: str, state: Path) -> None:
    """Add the material of a project to what a push takes, and name what stays."""
    from expnote.research.backup import _EXCLUDED_LEAF, _add_bytes, _hash_regular

    tops = folders(state)
    paths, other = _files(state, tops)
    files: dict[str, str] = {}
    skipped = [f"{path.relative_to(state)} ({why})" for path, why in other]
    for path in paths:
        rel = path.relative_to(state).as_posix()
        hashed = _hash_regular(path)
        if hashed is None or not safe_path(rel):
            why = "unreadable" if hashed is None else "its name cannot be stored"
            skipped.append(f"{rel} ({why})")
            continue
        files[rel] = hashed[0]
        out.blob_sources.setdefault(hashed[0], path)
        out.blob_sizes[hashed[0]] = hashed[1]
    skipped += [
        name
        for name in sorted(os.listdir(state))
        if name not in tops | KNOWN | set(FILES)
        and not name.startswith(".")
        and not _EXCLUDED_LEAF.search(name)
    ]
    if skipped:
        out.warn(
            "STATE_NOT_INCLUDED",
            f"{pid}: not in the snapshot: {', '.join(skipped[:10])}"
            + (f" and {len(skipped) - 10} more" if len(skipped) > 10 else "")
            + f". They stay in {state} on this machine only",
        )
    out.materials[pid] = files
    if out.assets:
        body = json.dumps(files, sort_keys=True, indent=1) + "\n"
        _add_bytes(out, f"projects/{pid}/{INDEX}", body.encode())


def _allowed_tops(state: Path, files: dict[str, str]) -> set[str]:
    """The top folders a snapshot may write to: its profile may name other ones than
    the profile here, but never one that holds something else (`images`, ...)."""
    from expnote.research.backup import _corrupt

    tops = {rel.split("/")[0] for rel in files if rel not in FILES}
    if any(
        "/" not in rel or rel.startswith(".") or rel.split("/")[0] in KNOWN
        for rel in files
        if rel not in FILES
    ):
        raise _corrupt(f"a {INDEX} names a file outside the material folders")
    return tops | folders(state)


def plan(materials: dict[str, dict[str, str]], needed: dict) -> int:
    """Add the files this machine lacks to `needed` (see `backup._plan_figures`)."""
    from expnote.research.backup import (
        _check_target,
        _hash_regular,
        _project_dir,
        _state_root,
    )

    count = 0
    for pid, files in materials.items():
        base = _project_dir(pid)
        root = _state_root(base, base)
        _allowed_tops(base, files)
        for rel, blob in files.items():
            _check_target(root, base / rel)
            current = _hash_regular(base / rel)
            if current is None or current[0] != blob:
                needed.setdefault(blob, []).append((pid, base / rel, root))
                count += 1
    return count


def stale(materials: dict[str, dict[str, str]]) -> list[tuple[Path, Path]]:
    """`(file, guard root)` of the local files that the snapshot lacks."""
    from expnote.research.backup import _project_dir, _state_root

    found = []
    for pid, files in materials.items():
        base = _project_dir(pid)
        root = _state_root(base, base)
        found += [
            (path, root)
            for path in _files(base, _allowed_tops(base, files))[0]
            if path.relative_to(base).as_posix() not in files
        ]
    return found

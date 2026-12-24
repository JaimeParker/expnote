"""The content root of a detached project in a backup.

Its files travel like the figures: one blob per content on the remote, and a
`content-index.json` (`{path below the content root: sha256}`) in the bundle. The
projects manifest says how the project is bound (`content`), so a pull can register it
on a new machine: unlike a vault, the content root has the same place everywhere.
"""

from __future__ import annotations

import contextlib
import json
import uuid
from pathlib import Path

from expnote.research.errors import ResearchError
from expnote.research.registry import ProjectEntry, content_root, revalidate

INDEX = "content-index.json"


def safe_path(rel: object) -> bool:
    """A relative POSIX path without `.`, `..` or empty parts. Hidden files and names
    such as `ops` are the user's own files here, so they are allowed."""
    if not isinstance(rel, str) or not rel or len(rel) > 1024:
        return False
    if "\0" in rel or "\\" in rel:
        return False
    return not any(part in ("", ".", "..") for part in rel.split("/"))


def binding(entry: ProjectEntry) -> dict:
    """The manifest field of a detached project, `{}` for any other."""
    if not entry.detached:
        return {}
    return {
        "content": {
            "projectDir": Path(entry.project_dir)
            .relative_to(entry.vault_root)
            .as_posix(),
            "evidenceInVault": entry.evidence_in_vault,
            "resultsInVault": entry.results_in_vault,
        }
    }


def clean(item: dict) -> dict:
    """`binding` as a manifest gives it, `{}` when it has none or a bad one."""
    value = item.get("content")
    if (
        item.get("layout") != "split"
        or not isinstance(value, dict)
        or not safe_path(value.get("projectDir"))
        or not isinstance(value.get("evidenceInVault"), bool)
        or not isinstance(value.get("resultsInVault"), bool)
    ):
        return {}
    keys = ("projectDir", "evidenceInVault", "resultsInVault")
    return {"content": {k: value[k] for k in keys}}


def entry_of(item: dict, existing: ProjectEntry | None = None) -> ProjectEntry:
    """The registry entry of a detached project of a backup on this machine."""
    from expnote.research.backup import _project_dir

    pid, content = item["id"], item["content"]
    state, root = _project_dir(pid), content_root(pid)
    return ProjectEntry(
        id=pid,
        name=item["name"],
        vault_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"expnote-content/{pid}")),
        vault_root=str(root),
        project_dir=str(root / content["projectDir"]),
        images_dir=str(state / "images"),
        profile_note=str(state / "profile.md"),
        workspaces=list(item["workspaces"]),
        quiet_window_seconds=existing.quiet_window_seconds if existing else 10,
        layout="split",
        carrier=item["carrier"],
        evidence_in_vault=content["evidenceInVault"],
        results_in_vault=content["resultsInVault"],
        discussions_dir=existing.discussions_dir if existing else "",
        former_vault_roots=existing.former_vault_roots if existing else [],
    )


def collect(out, entry: ProjectEntry) -> None:
    """Add the content root of `entry` to what a push takes."""
    from expnote.research.backup import _add_bytes, _check_plain, _hash_regular
    from expnote.research.backup import _state_root as state_root
    from expnote.research.detach import walk

    root = Path(entry.vault_root)
    if not root.is_dir():
        out.warn("CONTENT_SKIPPED", f"{entry.id}: its folder is missing: {root}")
        return
    _check_plain(state_root(root, root), root, f"{entry.id} content")
    files: dict[str, str] = {}
    paths, other = walk(root)
    for path, why in other:
        out.warn("CONTENT_SKIPPED", f"{entry.id}: {path}: {why}")
    for path in paths:
        rel = path.relative_to(root).as_posix()
        hashed = _hash_regular(path)
        if hashed is None or not safe_path(rel):
            why = "unreadable" if hashed is None else "its name cannot be stored"
            out.warn("CONTENT_SKIPPED", f"{entry.id}: {rel}: {why}")
            continue
        files[rel] = hashed[0]
        out.blob_sources.setdefault(hashed[0], path)
        out.blob_sizes[hashed[0]] = hashed[1]
    out.contents[entry.id] = files
    if out.assets:
        body = json.dumps(files, sort_keys=True, indent=1) + "\n"
        _add_bytes(out, f"projects/{entry.id}/{INDEX}", body.encode())


def read_index(path: Path) -> dict[str, str]:
    from expnote.research.backup import _corrupt, _hex64

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _corrupt(f"a {INDEX} is not valid JSON") from None
    if not isinstance(data, dict) or not all(
        safe_path(rel) and _hex64(sha) for rel, sha in data.items()
    ):
        raise _corrupt(f"a {INDEX} holds an unsafe path or hash")
    return data


def plan(contents: dict[str, dict[str, str]], needed: dict) -> int:
    """Add the content files this machine lacks to `needed` (see `_plan_figures`)."""
    from expnote.research.backup import _check_target, _hash_regular, _state_root

    count = 0
    for pid, files in contents.items():
        base = content_root(pid)
        root = _state_root(base, base)
        for rel, blob in files.items():
            _check_target(root, base / rel)
            current = _hash_regular(base / rel)
            if current is None or current[0] != blob:
                needed.setdefault(blob, []).append((pid, base / rel, root))
                count += 1
    return count


def stale(contents: dict[str, dict[str, str]]) -> list[tuple[Path, Path]]:
    """`(file, guard root)` of the local content files that the snapshot lacks; they
    are moved aside like every other replaced file."""
    from expnote.research.backup import _state_root
    from expnote.research.detach import walk

    found = []
    for pid, files in contents.items():
        base = content_root(pid)
        if base.is_dir() and not base.is_symlink():
            root = _state_root(base, base)
            found += [
                (path, root)
                for path in walk(base)[0]
                if path.relative_to(base).as_posix() not in files
            ]
    return found


def register(item: dict, existing: ProjectEntry | None, warnings: list[dict]):
    """The entry to register for a detached project of the snapshot, or None: it stays
    in a vault that this machine can reach, or its files are not here."""
    pid = item["id"]
    if existing is not None and not existing.detached:
        with contextlib.suppress(ResearchError):
            revalidate(existing)
            warnings.append(
                {
                    "code": "PROJECT_STILL_IN_VAULT",
                    "message": f"{pid} left its vault on the machine that pushed, but "
                    f"is bound to one here ({existing.vault_root}); its files were "
                    f"restored in {content_root(pid)} and are not used yet: "
                    f"`expnote project detach {pid}` binds it to them",
                }
            )
            return None
    entry = entry_of(item, existing)
    if not Path(entry.project_dir).is_dir():
        warnings.append(
            {
                "code": "CONTENT_MISSING",
                "message": f"{pid}: the snapshot was made without figures and files "
                "(--no-assets), so the project was not registered; pull one that has "
                "them",
            }
        )
        return None
    return entry


def repairs(pids: list[str]) -> list[dict]:
    """A warning for each detached project whose restored stores name files in the
    vault it left, or in the content root of the machine that pushed."""
    from expnote.research.detach import repair_needed
    from expnote.research.registry import load_registry

    projects = load_registry().projects
    return [
        {
            "code": "DETACH_REPAIR_NEEDED",
            "message": f"{pid}: the restored stores name files where this machine does "
            f"not keep them; `expnote project detach {pid}` shows and repairs that",
        }
        for pid in pids
        if pid in projects and repair_needed(projects[pid])
    ]

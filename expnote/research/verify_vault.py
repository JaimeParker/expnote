"""`expnote project verify-vault`: does expnote hold every file of a folder?

The proof before a folder is deleted. Each file below the folder is hashed and
compared with the file at the same relative path in the detached project's content
root, which is hashed as well: no index, size or time is trusted, no symbolic link is
followed there, and one file under two names proves nothing. Nothing is written.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

from expnote.research import registry as reg
from expnote.research.detach import extension, hashes, tally, walk
from expnote.research.detach_refs import _read_only, under
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError

STATES = ("held", "differs", "missing")


def _stored(project_id: str) -> tuple[dict[str, list], dict[str, list]]:
    """By sha256: the attachment rows with these bytes, the versions (and
    amendments) with that text."""
    from expnote.research.annotation_store import store_path

    files: dict[str, list] = {}
    texts: dict[str, list] = {}
    with _read_only(store_path(project_id)) as conn:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master")
        } if conn else set()  # fmt: skip
        if "doc_attachments" in tables:
            for sha, page, name in conn.execute(
                "SELECT DISTINCT sha256, doc_id, name FROM doc_attachments "
                "ORDER BY 2, 3"
            ):
                files.setdefault(sha, []).append({"page": page, "name": name})
        if "doc_versions" in tables:
            for sha, page, seq in conn.execute(
                "SELECT sha256, doc_id, version_seq FROM doc_versions ORDER BY 2, 3"
            ):
                texts.setdefault(sha, []).append({"page": page, "version": seq})
        if "doc_version_amends" in tables:
            # An amendment's text is the text its version reads now.
            for sha, page, seq, rev in conn.execute(
                "SELECT sha256, doc_id, version_seq, rev FROM doc_version_amends "
                "ORDER BY 2, 3, 4"
            ):
                texts.setdefault(sha, []).append(
                    {"page": page, "version": seq, "amendRev": rev}
                )
    return files, texts


def _counterpart(entry: reg.ProjectEntry, folder: Path) -> Path:
    """The folder of the content root that `folder` was copied to: the same path
    below the vault it left, else (a copy of the project folder) the project's own."""
    rel = under(str(folder), entry.former_vault_roots)
    if rel is None:
        real = [os.path.realpath(r) for r in entry.former_vault_roots]
        rel = under(os.path.realpath(folder), real)
    return Path(entry.project_dir) if rel is None else Path(entry.vault_root) / rel


def _own(kept: Path, twin: Path, path: Path) -> str | None:
    """Why `twin`, which exists, is no copy of `path` that expnote keeps itself."""
    if os.path.realpath(twin) != str(kept / twin.relative_to(kept)):
        return "expnote's file is, or sits behind, a symbolic link"
    if not twin.is_file():
        return "expnote has no regular file at this path"
    if os.path.samefile(path, twin):
        return "this is the same file that expnote has, not a copy"
    return None


def _is_project_folder(entry: reg.ProjectEntry, folder: Path) -> bool:
    """Whether `folder` is, or lies under, the project folder of the vault it left."""
    project = Path(entry.project_dir).relative_to(entry.vault_root)
    olds = [Path(root) / project for root in entry.former_vault_roots]
    return any(
        folder.is_relative_to(old)
        or Path(os.path.realpath(folder)).is_relative_to(os.path.realpath(old))
        for old in olds
    )


def _when(path: Path) -> str | None:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="seconds")


def verify(project: str, folder: Path, *, any_folder: bool = False) -> CommandResult:
    entry = reg.select_entry(reg.load_registry(), project)
    if not entry.detached:
        raise ResearchError(
            "PROJECT_NOT_DETACHED",
            f"{entry.id} still uses its vault ({entry.vault_root}): deleting a folder "
            "there would delete the project's own files",
            exit_code=5,
            remediation=f"expnote project detach {entry.id}",
        )
    folder = Path(os.path.abspath(folder.expanduser()))
    if not folder.is_dir():
        raise ResearchError(
            "NOT_FOUND",
            f"the folder {folder} does not exist, so there is nothing to compare; "
            f"{entry.id} keeps its files in {entry.vault_root}",
            exit_code=3,
        )
    reg.revalidate(entry)
    here, kept = (
        Path(os.path.realpath(folder)),
        Path(os.path.realpath(entry.vault_root)),
    )
    if here.is_relative_to(kept) or kept.is_relative_to(here):
        raise ResearchError(
            "USAGE_BAD_VALUE",
            f"{folder} is, or holds, the storage it would be compared with",
            exit_code=2,
        )
    if not any_folder and not _is_project_folder(entry, folder):
        raise ResearchError(
            "VERIFY_OTHER_FOLDER",
            f"{here} is not the project folder that {entry.id} left "
            f"({', '.join(entry.former_vault_roots) or 'no vault is recorded'})",
            exit_code=2,
            remediation="check the path; --any-folder compares another folder, such "
            "as a copy of it",
        )
    base = kept / _counterpart(entry, folder).relative_to(entry.vault_root)
    paths, other = walk(folder)
    if not paths and not other:
        raise ResearchError(
            "VERIFY_NO_FILES",
            f"{here} holds 0 files, so this proves nothing about the project's files",
            exit_code=3,
            remediation="check the path and that the disk is mounted",
        )
    twins = [base / p.relative_to(folder) for p in paths]
    refused = [
        _own(kept, twin, path) if os.path.lexists(twin) else None
        for path, twin in zip(paths, twins, strict=True)
    ]
    attached, texts = _stored(entry.id)
    items = []
    for path, twin, sha, there, why in zip(
        paths, twins, hashes(paths), hashes(twins), refused, strict=True
    ):
        there = None if why else there
        same = sha is not None and sha == there
        item = {
            "rel": path.relative_to(folder).as_posix(),
            "size": path.stat().st_size,
            "sha256": sha,
            "state": "held" if same else "missing" if there is None else "differs",
        }
        if sha is None:
            item.update(state="missing", reason="the file cannot be read")
        elif why:
            item["reason"] = why
        elif same:
            item["heldAt"] = str(twin)
        elif there is not None:
            item.update(
                heldSha256=there, heldAt=str(twin), modifiedAt=_when(path),
                heldModifiedAt=_when(twin),
            )  # fmt: skip
        if sha in attached:
            item["attachmentOf"] = attached[sha]
        if sha in texts:
            item["textOf"] = texts[sha]
        items.append(item)
    items += [
        {
            "rel": path.relative_to(folder).as_posix(), "size": 0, "sha256": None,
            "state": "missing", "reason": why,
        }
        for path, why in other
    ]  # fmt: skip
    items.sort(key=lambda i: i["rel"])

    def totals(key) -> dict:
        return {
            state: tally((i for i in items if i["state"] == state), key)
            for state in STATES
        }

    counts = {s: sum(i["state"] == s for i in items) for s in STATES}
    data = {
        "project": entry.id,
        "folder": str(here),
        "comparedWith": str(base),
        "allHeld": counts["held"] == len(items),
        "files": len(items),
        "bytes": sum(i["size"] for i in items),
        "counts": counts,
        "byFolder": totals(lambda rel: rel.split("/")[0] + "/" if "/" in rel else "."),
        "byExtension": totals(extension),
        "items": items,
    }
    return CommandResult(
        data, meta={"project": entry.id}, exit_code=0 if data["allHeld"] else 1
    )


def render(data: dict) -> str:
    counts = data["counts"]
    lines = [
        f"{data['folder']}: {data['files']} files, {data['bytes']} bytes",
        f"compared with {data['comparedWith']}",
        ", ".join(f"{state}: {counts[state]}" for state in STATES),
    ]
    for title in ("byFolder", "byExtension"):
        lines.append("by folder:" if title == "byFolder" else "by extension:")
        lines += [
            f"  {state} {name}: {row['files']} files, {row['bytes']} bytes"
            for state in STATES
            for name, row in data[title][state].items()
        ]
    for item in data["items"]:
        if item["state"] == "missing":
            why = item.get("reason", "expnote has no file at this path")
            lines.append(f"MISSING {item['rel']}: {why}")
        elif item["state"] == "differs":
            lines.append(
                f"DIFFERS {item['rel']}: {item['sha256'][:12]} ({item['modifiedAt']}), "
                f"held {item['heldSha256'][:12]} ({item['heldModifiedAt']})"
            )
    lines.append(
        "every file is held: the folder can be deleted"
        if data["allHeld"]
        else "NOT every file is held: do not delete the folder"
    )
    return "\n".join(lines)

"""`expnote project detach`: a project leaves its Obsidian vault.

The project folder, and every file elsewhere in the vault that a page or a record
refers to, is copied to the same vault-relative path below `content_root(<id>)`; then
the registry entry is bound to that root. `@vault/<path>` keys, identities, receipts
and workflow states therefore stay as they are and resolve in the copy. The layout
stays `split` for the same reason, and evidence and results keep their location: what
the entry calls the vault now is the content root. The vault is only read.

The order of an apply makes an interrupted one repeatable: files, rollback record
(its `state` says what was under way), stored paths, registry, audit line, index.
`--undo` binds the project to the old folder again while that exists; it copies nothing.
A detached project whose stores came from a backup can name paths of the vault, or of
another machine, again: running `detach` once more repairs those.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from expnote.db import now_iso
from expnote.research import registry as reg
from expnote.research.detach_refs import (
    References,
    other_content_roots,
    stored_paths,
    stores,
    under,
)
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.storage_media import sha_file
from expnote.research.writeback import (
    WriteContext,
    _append_audit,
    project_state_dir,
    write_lock,
)
from expnote.workspace import data_home

DRY_RUN_EXIT = 4
RECORD = "detach.json"
DETACHING, DETACHED, UNDOING = "detaching", "detached", "undoing"
# What `--undo` takes back from the entry as it was; the rest may have changed since.
BINDING = (
    "vault_id", "vault_root", "vault_root_alternates", "project_dir", "images_dir",
    "profile_note", "discussions_dir", "evidence_in_vault", "results_in_vault",
    "former_vault_roots",
)  # fmt: skip


@dataclasses.dataclass
class Plan:
    data: dict
    after: reg.ProjectEntry
    copies: list[dict]  # rel, source (its name on the disk), size, sha256, present
    paths: list[dict]  # the stored paths that change
    root: Path  # where the files are read from


def record_path(project_id: str) -> Path:
    return project_state_dir(project_id) / RECORD


def _record(project_id: str) -> dict:
    try:
        found = json.loads(record_path(project_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _server() -> str | None:
    """The `expnote web` server of this data home that runs, if any."""
    from expnote.research.backup import WEB_LOCK, live_web_servers

    if live := live_web_servers():
        return "an expnote web server runs (pid " + ", ".join(
            str(s["pid"]) for s in live
        ) + ")"  # fmt: skip
    path = data_home() / WEB_LOCK
    if path.is_file():
        with path.open("rb") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return "an expnote web server runs in a terminal"
    return None


@contextlib.contextmanager
def _no_server():
    """Refuse while a web server runs, and let none start meanwhile (it takes a shared
    lock on the same file)."""
    from expnote.research.backup import WEB_LOCK, live_web_servers

    path = data_home() / WEB_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            free = not live_web_servers()
        except OSError:
            free = False
        if not free:
            raise _error(
                "DETACH_SERVER_RUNNING",
                "an expnote web server is running; nothing was written",
                "stop it, then run the same command again (a stale "
                "web-servers.json in the data home can be removed)",
            )
        yield


def _error(code: str, message: str, remediation: str | None = None, **details):
    return ResearchError(
        code, message, exit_code=5, remediation=remediation, details=details
    )


# ---- files --------------------------------------------------------------------------


def walk(folder: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Every regular file below `folder`, hidden ones too, and what is none (symbolic
    links, special files, unreadable folders) with the reason."""
    files: list[Path] = []
    other: list[tuple[Path, str]] = []

    def failed(error: OSError) -> None:
        other.append((Path(error.filename), f"unreadable: {error.strerror}"))

    for base, dirs, names in os.walk(folder, onerror=failed):
        here = Path(base)
        for name in [d for d in dirs if (here / d).is_symlink()]:
            dirs.remove(name)
            other.append((here / name, "symbolic link"))
        for name in names:
            path = here / name
            if path.is_symlink():
                other.append((path, "symbolic link"))
            elif path.is_file():
                files.append(path)
            else:
                other.append((path, "not a regular file"))
    return sorted(files), sorted(other)


def hashes(paths: list[Path]) -> list[str | None]:
    """SHA-256 of each file, None for one that is absent or cannot be read."""

    def one(path: Path) -> str | None:
        try:
            return sha_file(path)
        except OSError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, paths))


def tally(items, key) -> dict[str, dict]:
    """`{group: {files, bytes}}` of items with `rel` and `size`."""
    out: dict[str, dict] = {}
    for item in items:
        row = out.setdefault(key(item["rel"]), {"files": 0, "bytes": 0})
        row["files"] += 1
        row["bytes"] += item["size"]
    return dict(sorted(out.items()))


def extension(rel: str) -> str:
    return Path(rel).suffix.lower() or "(none)"


def _copy(source: Path, target: Path, sha: str) -> None:
    """Copy one file with its times; the copy is read back before it gets its name."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.parent / f".{uuid.uuid4().hex}.expnote.tmp"
    try:
        shutil.copyfile(source, temp)
        with temp.open("rb") as handle:
            os.fsync(handle.fileno())
        if sha_file(temp) != sha:
            raise _error(
                "DETACH_COPY_FAILED",
                f"{source} changed while it was copied, or the copy is damaged; the "
                "project is still bound to its vault",
                "run the dry run again",
            )
        info = source.stat()
        os.utime(temp, ns=(info.st_atime_ns, info.st_mtime_ns))
        os.replace(temp, target)
        folder = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    finally:
        temp.unlink(missing_ok=True)


# ---- the plan -----------------------------------------------------------------------


def _roots(entry: reg.ProjectEntry, root: Path | None = None) -> list[str]:
    """Every spelling of the entry's root, without a slash at the end."""
    found = reg._candidate_roots(entry)
    if root is not None:
        found += [str(root), os.path.realpath(root)]
    return list(dict.fromkeys(reg._slashes(r) for r in found))


def _rebound(entry: reg.ProjectEntry, roots: list[str], new: Path) -> reg.ProjectEntry:
    """The entry with every path of the old root below the new one."""

    def moved(value: str) -> str:
        rel = under(value, roots) if value else None
        return value if rel is None else (new / rel).as_posix()

    return dataclasses.replace(
        entry,
        # Another root is another vault: its own index and write lock, and no page of
        # the projects that stay. Backups of the old binding no longer apply to it.
        vault_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"expnote-content/{entry.id}")),
        vault_root=str(new),
        vault_root_alternates=[],
        project_dir=moved(entry.project_dir),
        images_dir=moved(entry.images_dir),
        profile_note=moved(entry.profile_note),
        discussions_dir=moved(entry.discussions_dir),
        former_vault_roots=roots,
    )


def _hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _registry_view(before: reg.ProjectEntry, after: reg.ProjectEntry) -> dict:
    old, new = dataclasses.asdict(before), dataclasses.asdict(after)
    return {
        "before": {k: old[k] for k in BINDING},
        "after": {k: new[k] for k in BINDING},
    }


def _refuse_other(entry: reg.ProjectEntry) -> None:
    if entry.layout == "managed":
        raise ResearchError(
            "PROJECT_HAS_NO_VAULT",
            f"{entry.id} is a standalone project: expnote already keeps all of it",
            exit_code=2,
        )
    if entry.layout != "split" or entry.carrier != "sqlite":
        raise ResearchError(
            "DETACH_UNSUPPORTED",
            f"{entry.id} still keeps pages as files (layout {entry.layout}, carrier "
            f"{entry.carrier})",
            exit_code=2,
            remediation=f"expnote project migrate-layout {entry.id}, then expnote "
            f"project carrier --project {entry.id} --to sqlite",
        )


def _links(root: Path, new: Path) -> list[str]:
    """What makes the content root another place than it says: a link on the way to it
    or in it, which could make a copy and its source one file."""
    real = Path(os.path.realpath(new))
    found = []
    if str(real) != os.path.join(
        os.path.realpath(data_home()), new.relative_to(data_home())
    ):
        return [f"{new} is, or sits behind, a symbolic link"]
    vault = Path(os.path.realpath(root))
    if real.is_relative_to(vault) or vault.is_relative_to(real):
        found.append(f"{new} and the vault {root} lie in each other")
    if new.is_dir():
        found += [f"{path}: {why}: remove it" for path, why in walk(new)[1]]
    return found


def _notes(entry: reg.ProjectEntry) -> list[str]:
    """What the change means for things it does not touch."""
    notes = []
    if server := _server():
        notes.append(f"{server}: stop the web server before --apply, which refuses")
    notes.append(
        "a carrier backup made before this change (`project carrier --restore`) can be "
        "restored only after `project detach --undo`"
    )
    for other in reg.load_registry().projects.values():
        if other.id != entry.id and other.vault_id == entry.vault_id:
            theirs = [w for w in other.workspaces if w not in entry.workspaces]
            ours = [w for w in entry.workspaces if w not in other.workspaces]
            notes.append(
                f"project {other.id} shares this vault; the two no longer show each "
                f"other's linked workspaces and runs (theirs: "
                f"{', '.join(theirs) or 'none'}; ours: {', '.join(ours) or 'none'})"
            )
    return notes


def make_plan(context, *, allow_case_mismatch: bool = False) -> Plan:
    from expnote.research.carrier_migrate import _pending_path
    from expnote.research.project_ids import _memory_copy
    from expnote.research.storage import require_storage_ready
    from expnote.research.view import open_view

    entry, resolved = context.entry, context.resolved
    require_storage_ready(context)
    root, new = resolved.vault_root, reg.content_root(entry.id)
    roots = _roots(entry, root)
    after = _rebound(entry, roots, new)
    blockers = _links(root, new)
    if os.path.lexists(_pending_path(entry.id)):
        blockers.append("a carrier migration is unfinished (`expnote project carrier`)")
    files, other = walk(resolved.project_dir)
    skipped = [
        {"path": p.relative_to(root).as_posix(), "reason": why} for p, why in other
    ]
    with (
        open_view(context=context, memory=True) as view,
        _memory_copy(entry.id) as store,
    ):
        refs = References(view, store.conn, roots)
        refs.collect()
        paths = stored_paths(entry, store.conn, roots, new)
        indexed = [
            r for r in refs.files.values()
            if r["carrier"] == "file" and not r["rel"].startswith(refs.prefix)
        ]  # fmt: skip
    discussions = under(entry.discussions_dir, roots) if entry.discussions_dir else None
    if discussions is not None and not Path(entry.discussions_dir).is_relative_to(
        entry.project_dir
    ):
        blockers.append(
            f"the discussions root {entry.discussions_dir} is in the vault but outside "
            "the project folder: move it first (`expnote discuss root --set`)"
        )
    outside = []
    for rel in sorted(refs.outside):
        if (root / rel).is_symlink() or not (root / rel).resolve().is_relative_to(
            root.resolve()
        ):
            skipped.append({"path": rel, "reason": "symbolic link"})
        else:
            outside.append(root / rel)
    mismatches = [
        {"written": written, "onDisk": disk, "referencedBy": by}
        for (written, disk), by in sorted(refs.mismatches.items())
    ]
    if mismatches and not allow_case_mismatch:
        blockers.append(
            f"{len(mismatches)} stored path(s) spell a name otherwise than the disk "
            "(caseMismatch) and would lead nowhere in the copy; --allow-case-mismatch "
            "also copies each file under the name that is stored"
        )
    copies = []
    sources = files + outside
    names = [p.relative_to(root).as_posix() for p in sources]
    if allow_case_mismatch:
        for item in mismatches:
            if item["written"] not in names:
                sources.append(root / item["onDisk"])
                names.append(item["written"])
    targets = [new / name for name in names]
    for path, rel, target, sha, there in zip(
        sources, names, targets, hashes(sources), hashes(targets), strict=True
    ):
        if sha is None:
            blockers.append(f"cannot read {path}")
            continue
        if target.is_symlink() or (there is None and os.path.lexists(target)):
            blockers.append(f"{target} is in the way")
        elif there not in (None, sha):
            blockers.append(
                f"{target} already exists with other contents: move it away"
            )
        copies.append(
            {"rel": rel, "source": path.relative_to(root).as_posix(),
             "size": path.stat().st_size, "sha256": sha, "present": there == sha}
        )  # fmt: skip
    need = sum(c["size"] for c in copies if not c["present"])
    parent = next(p for p in new.parents if p.exists())
    if need > shutil.disk_usage(parent).free:
        blockers.append(f"{need} bytes to copy, and less is free in {parent}")
    prefix = refs.prefix
    copied = {c["rel"] for c in copies}
    dropped = [r for r in indexed if r["rel"] not in copied]
    changing = [p for p in paths if p.get("after")]
    registry = _registry_view(entry, after)

    def folder(rel: str) -> str:
        if not rel.startswith(prefix):
            return f"{rel.split('/')[0]}/ (outside the project folder)"
        first, sep, _ = rel[len(prefix) :].partition("/")
        return f"{first}/" if sep else "(project folder)"

    data = {
        "project": entry.id,
        "action": "detach",
        "from": str(root),
        "to": str(new),
        "projectDir": {"before": str(resolved.project_dir), "after": after.project_dir},
        "planHash": _hash(
            {
                "files": sorted((c["rel"], c["sha256"]) for c in copies),
                "skipped": skipped,
                "caseMismatch": [mismatches, allow_case_mismatch],
                "registry": registry,
                "paths": changing,
            }
        ),
        "summary": {
            "files": len(copies),
            "bytes": sum(c["size"] for c in copies),
            "alreadyCopied": sum(c["present"] for c in copies),
            "byFolder": tally(copies, folder),
            "byExtension": tally(copies, extension),
            "outsideFiles": [
                {"path": rel, "referencedBy": refs.outside[rel]}
                for rel in sorted(refs.outside)
                if rel in copied
            ],
            "linksOfOutsideNotesNotCopied": dict(sorted(refs.not_followed.items())),
            "unresolved": refs.unresolved,
            "notCopied": skipped,
            "caseMismatch": mismatches,
            "noLongerIndexed": {
                "notes": sum(r["kind"] == "md" for r in dropped),
                "otherFiles": sum(r["kind"] != "md" for r in dropped),
            },
            "registry": registry,
            "storedPaths": [p for p in paths if "before" in p],
            "otherMentions": [p for p in paths if "before" not in p],
            "notes": _notes(entry),
            "blockers": blockers,
        },
    }
    return Plan(data, after, copies, changing, root)


def _repair_plan(entry: reg.ProjectEntry) -> Plan:
    """The stored paths of a detached project that name the vault it left, or the
    content root of another machine: its stores were restored from a backup."""
    new = Path(entry.vault_root)
    with stores(entry.id) as found:
        conn = found.get("annotations")
        roots = [*entry.former_vault_roots]
        if conn is not None:
            roots += other_content_roots(conn, entry)
        paths = stored_paths(entry, conn, roots, new) if conn is not None else []
    for item in paths:
        # A cited file that was never copied stays named where it was.
        if item.get("after") and item["table"] == "source_refs":
            if not os.path.isfile(item["after"]):
                item["after"] = None
    changing = [p for p in paths if p.get("after")]
    data = {
        "project": entry.id,
        "action": "repair",
        "from": ", ".join(roots),
        "to": entry.vault_root,
        "projectDir": {"before": entry.project_dir, "after": entry.project_dir},
        "planHash": _hash({"repair": changing}),
        "summary": {
            "registry": _registry_view(entry, entry),
            "storedPaths": [p for p in paths if "before" in p],
            "otherMentions": [],
            "notes": [],
            "blockers": [],
        },
    }
    return Plan(data, entry, [], changing, new)


def repair_needed(entry: reg.ProjectEntry) -> bool:
    return entry.detached and bool(_repair_plan(entry).paths)


def _undo_plan(entry: reg.ProjectEntry) -> Plan:
    path = record_path(entry.id)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        old = record["registry"]["before"]
        after = dataclasses.replace(entry, **{k: old[k] for k in BINDING})
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _error(
            "DETACH_NO_RECORD",
            f"{entry.id} has no usable record of the vault it left ({path}): {error}",
        ) from None
    try:
        back = reg.revalidate(after)
    except ResearchError as error:
        raise _error(
            "DETACH_VAULT_GONE",
            f"the folder that {entry.id} left ({after.project_dir}) does not exist, so "
            "the project cannot be bound to it again; its files are in "
            f"{entry.vault_root}",
            "nothing needs to be done: the project works without it",
            cause=error.message,
        ) from None
    root = Path(entry.vault_root)
    roots = _roots(entry, root)
    with stores(entry.id) as found:
        paths = (
            stored_paths(entry, found["annotations"], roots, back.vault_root)
            if "annotations" in found
            else []
        )
    # A path that `detach` changed gets the very text back that it had.
    had = {_place(p, "after"): p for p in record["storedPaths"]}
    for item in paths:
        if "before" in item and (prior := had.get(_place(item, "before"))):
            item["after"] = prior["before"]
    files, _ = walk(root)
    olds = [back.vault_root / p.relative_to(root) for p in files]
    copied = record.get("files") or {}
    differs = []
    for new, here, there in zip(files, hashes(files), hashes(olds), strict=True):
        rel = new.relative_to(root).as_posix()
        if here != there:
            differs.append(
                {"path": rel, "state": "missing" if there is None else "differs",
                 "writtenSinceDetach": copied.get(rel) != here}
            )  # fmt: skip
    lacking = sum(item["state"] == "missing" for item in differs)
    changing = [p for p in paths if p.get("after")]
    registry = _registry_view(entry, after)
    data = {
        "project": entry.id,
        "action": "undo",
        "from": entry.vault_root,
        "to": str(back.vault_root),
        "projectDir": {"before": entry.project_dir, "after": str(back.project_dir)},
        "planHash": _hash(
            {"registry": registry, "paths": changing, "differs": differs}
        ),
        "summary": {
            "differentInVault": differs,
            "registry": registry,
            "storedPaths": [p for p in paths if "before" in p],
            "otherMentions": [],
            "notes": [],
            "blockers": [
                f"{back.vault_root} lacks {lacking} file(s) that the project has now "
                "(differentInVault, state missing): copy them there first"
            ]
            if lacking
            else [],
        },
    }
    return Plan(data, after, [], changing, back.vault_root)


def _place(item: dict, side: str) -> tuple:
    """What identifies a stored path whose value is `item[side]`."""
    key = item[side] if item["column"] == "key" else item["key"]
    return item["table"], item["column"], key, item[side]


# ---- the command --------------------------------------------------------------------


def _change_stores(project_id: str, plan: Plan, actor: str, action: str) -> None:
    from expnote.research.annotation_store import AnnotationStore

    if not plan.paths:
        return
    with AnnotationStore.open(project_id) as store:
        store.actor = actor
        with store.transaction():
            for item in plan.paths:
                key = "key" if item["table"] == "meta" else "ref_id"
                done = store.conn.execute(
                    # a hash kept for a file already promoted to the new place goes
                    f"UPDATE OR REPLACE {item['table']} SET {item['column']}=? "
                    f"WHERE {key}=? AND {item['column']}=?",
                    (item["after"], item["key"], item["before"]),
                )
                if done.rowcount != 1:
                    raise _error("CONFLICT", f"{item['before']} changed meanwhile")
            store.event(
                "store", "stored_paths", action, None,
                {"planHash": plan.data["planHash"], "changed": len(plan.paths)},
            )  # fmt: skip


def _start_record(project_id: str, plan: Plan, prior: list[dict]) -> None:
    """`prior`: the stored paths that an interrupted run may have changed already."""
    known = {_place(p, "before") for p in plan.paths}
    _write_record(
        project_id,
        {
            "state": DETACHING,
            "detachedAt": now_iso(),
            "planHash": plan.data["planHash"],
            "registry": plan.data["summary"]["registry"],
            "storedPaths": plan.paths
            + [p for p in prior if _place(p, "before") not in known],
            "files": {c["rel"]: c["sha256"] for c in plan.copies},
        },
    )


def _write_record(project_id: str, body: dict) -> None:
    from expnote.research.layout import atomic_bytes

    raw = json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_bytes(record_path(project_id), raw.encode())


def _bind(entry: reg.ProjectEntry, after: reg.ProjectEntry) -> None:
    registry = reg.load_registry()
    if registry.projects.get(entry.id) != entry:
        raise _error("CONFLICT", f"the registry entry of {entry.id} changed meanwhile")
    registry.projects[entry.id] = after
    reg.save_registry(registry)


def run_detach(
    project: str,
    *,
    undo: bool = False,
    allow_case_mismatch: bool = False,
    apply: bool = False,
    expected_plan_hash: str | None = None,
    actor: str | None = None,
) -> CommandResult:
    """Dry run (exit 4), or `apply` the plan whose hash is `expected_plan_hash`."""
    from expnote.research.refs import refuse_pending_recovery

    if apply and not expected_plan_hash:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--apply needs --expected-plan-hash",
            exit_code=2,
            remediation="run the dry run, read it, and pass its data.planHash",
        )
    entry = reg.select_entry(reg.load_registry(), project)
    meta = {"project": entry.id}
    if not undo:
        _refuse_other(entry)
    record = _record(entry.id)
    # What an interrupted run was doing. (After the registry was written, an apply is
    # done but for its record: DETACHING of a detached project means nothing.)
    state = record.get("state")
    halted = state if state == (UNDOING if entry.detached else DETACHING) else None
    if halted and undo != (halted == UNDOING):
        raise _error(
            "DETACH_INTERRUPTED",
            f"an earlier `project detach{' --undo' if halted == UNDOING else ''}` of "
            f"{entry.id} was interrupted; finish it first",
            f"expnote project detach {entry.id}"
            + (" --undo" if halted == UNDOING else ""),
        )
    repair = entry.detached and not undo
    if (undo and not entry.detached) or (repair and not repair_needed(entry)):
        why = "has not left a vault" if undo else "has already left its vault"
        data = {
            "project": entry.id, "detached": entry.detached,
            "vaultRoot": entry.vault_root, "applied": False, "nothingToDo": why,
        }  # fmt: skip
        return CommandResult(data, meta=meta)
    refuse_pending_recovery(entry.id)

    def plan_now() -> Plan:
        if undo or repair:
            plan = _undo_plan(entry) if undo else _repair_plan(entry)
        else:
            plan = make_plan(
                reg.open_project(entry.id), allow_case_mismatch=allow_case_mismatch
            )
        plan.data["resuming"] = halted is not None
        return plan

    if not apply:
        plan = plan_now()
        flag = " --undo" if undo else ""
        flag += " --allow-case-mismatch" if allow_case_mismatch else ""
        data = {
            **plan.data, "applied": False, "dryRun": True,
            "confirmCommand": f"expnote project detach {entry.id}{flag} --apply "
            f"--expected-plan-hash {plan.data['planHash']}",
        }  # fmt: skip
        return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)

    ctx = WriteContext(
        entry.id, entry.vault_id, Path(entry.vault_root),
        actor=actor or os.environ.get("EXPNOTE_ACTOR") or "cli",
    )  # fmt: skip
    with _no_server(), write_lock(ctx):
        plan = plan_now()
        found = plan.data["planHash"]
        if found != expected_plan_hash:
            raise _error(
                "CONFLICT",
                f"the project changed since this plan was made (planHash {found[:12]}, "
                f"expected {expected_plan_hash[:12]})",
                "run the dry run again and review the new plan",
                planHash=found,
            )
        if blockers := plan.data["summary"]["blockers"]:
            raise _error(
                "DETACH_BLOCKED",
                f"{len(blockers)} blocker(s) stop the change; nothing was written",
                "read data.summary.blockers of the dry run",
                blockers=blockers[:20],
            )
        if undo:
            _write_record(entry.id, {**record, "state": UNDOING})
        elif not repair:
            new = Path(plan.after.vault_root)
            Path(plan.after.project_dir).mkdir(parents=True, exist_ok=True)
            for item in plan.copies:
                if not item["present"]:
                    _copy(plan.root / item["source"], new / item["rel"], item["sha256"])
            prior = record.get("storedPaths", []) if halted else []
            _start_record(entry.id, plan, prior)
        _change_stores(entry.id, plan, ctx.actor, plan.data["action"])
        if not repair:
            _bind(entry, plan.after)
        _append_audit(
            ctx,
            {
                "command": "project detach" + (" --undo" if undo else ""),
                "op": plan.data["action"],
                "path": reg.REGISTRY_FILE,
                "address": f"projects.{entry.id}",
                "authorization": None,
                "planHash": found,
                "files": len(plan.copies),
                "registry": plan.data["summary"]["registry"],
                "storedPaths": plan.paths,
            },
        )
        if undo:
            record_path(entry.id).unlink(missing_ok=True)
        elif not repair:
            _write_record(entry.id, {**_record(entry.id), "state": DETACHED})
    warnings = _rebuild(entry.id, ctx, exported=bool(plan.paths))
    data = {**plan.data, "applied": True, "dryRun": False}
    return CommandResult(data, warnings, meta)


def _rebuild(project_id: str, ctx: WriteContext, *, exported: bool) -> list[dict]:
    """The index of the new root, and the JSONL export when a stored path changed.
    Both are derived: a failure is a warning, the project is bound already."""
    from expnote.research import annotation_export, annotation_store, discussions
    from expnote.research.index import refresh_index

    warnings = []
    context = reg.open_project(project_id)
    try:
        refresh_index(context, full=True)
    except (ResearchError, OSError) as error:
        warnings.append({"code": "INDEX_REBUILD_FAILED", "message": str(error)})
    if exported:
        try:
            with annotation_store.AnnotationStore.open(project_id) as store:
                annotation_export.sync_export(
                    store,
                    WriteContext.for_project(context, ctx.actor),
                    discussions.annotations_export_path(context),
                    command="project detach",
                )
        except (ResearchError, OSError) as error:
            warnings.append({"code": "EXPORT_FAILED", "message": str(error)})
    return warnings


# ---- text ---------------------------------------------------------------------------


def render(data: dict) -> str:
    if why := data.get("nothingToDo"):
        return f"nothing to do: {data['project']} {why} ({data['vaultRoot']})"
    summary = data["summary"]
    lines = ["SUMMARY"]
    if data.get("resuming"):
        lines.append("  resuming: an earlier run was interrupted; --apply finishes it")
    if data["action"] == "repair":
        lines.append("  repair: a restored store names files where they no longer are")
    lines.append(f"  blockers: {len(summary['blockers'])}")
    lines += [f"    {text}" for text in summary["blockers"]]
    lines += [f"  note: {text}" for text in summary["notes"]]
    lines += [f"  from: {data['from']}", f"  to:   {data['to']}"]
    if data["action"] == "detach":
        lines += _detach_lines(summary)
    elif data["action"] == "undo":
        items = summary["differentInVault"]
        lines.append(f"  files that the vault lacks or has otherwise: {len(items)}")
        lines += [
            f"    {i['state']}: {i['path']}"
            + (" (written since the project left)" if i["writtenSinceDetach"] else "")
            for i in items
        ]
    lines.append("  registry:")
    before, after = summary["registry"]["before"], summary["registry"]["after"]
    lines += [
        f"    {key}: {before[key]!r} -> {after[key]!r}"
        for key in BINDING
        if before[key] != after[key]
    ]
    stored = summary["storedPaths"]
    lines.append(f"  absolute paths in the stores: {len(stored)}")
    for item in stored:
        where = f"{item['store']}.{item['table']}.{item['column']} {item['key']}"
        change = f" -> {item['after']}" if item["after"] else " (stays)"
        lines.append(f"    {where}: {item['before']}{change}")
    if others := summary["otherMentions"]:
        lines.append(
            f"  other places that name the old folder, unchanged: {len(others)}"
        )
    lines += [
        f"    {i['store']}.{i['where']} x{i['count']}, first {i['first']}: {i['kept']}"
        + "".join(f"\n      {path}" for path in i["paths"])
        for i in others
    ]
    lines += ["", f"planHash {data['planHash']}"]
    if data.get("confirmCommand"):
        lines.append(f"dry run; to apply: {data['confirmCommand']}")
    elif data["action"] == "detach":
        lines.append(
            "applied; before you delete the folder: expnote project verify-vault "
            f"{data['project']} --from {data['projectDir']['before']!r}"
        )
    elif data["action"] == "repair":
        lines.append("applied")
    else:
        lines.append(f"applied; {data['from']} is no longer used and was not deleted")
    return "\n".join(lines)


def _detach_lines(summary: dict) -> list[str]:
    def groups(title, rows):
        return [f"  {title}:"] + [
            f"    {name}: {row['files']} files, {row['bytes']} bytes"
            for name, row in rows.items()
        ]

    lines = [
        f"  files to copy: {summary['files']} ({summary['bytes']} bytes), "
        f"{summary['alreadyCopied']} of them already copied",
        *groups("by folder", summary["byFolder"]),
        *groups("by extension", summary["byExtension"]),
    ]
    outside = summary["outsideFiles"]
    lines.append(f"  files outside the project folder that pages use: {len(outside)}")
    for item in outside:
        by = item["referencedBy"]
        more = f" and {len(by) - 1} more" if len(by) > 1 else ""
        lines.append(f"    {item['path']} (by {by[0]['page']}{more})")
    if left := summary["linksOfOutsideNotesNotCopied"]:
        lines.append(
            "  links of those notes to other vault notes, which are not copied: "
            f"{sum(left.values())} in {len(left)} note(s)"
        )
    lost = summary["unresolved"]
    lines.append(f"  references that lead nowhere already: {len(lost)}")
    lines += [f"    {i['page']}: {i['reference']} ({i['reason']})" for i in lost]
    if summary["notCopied"]:
        lines.append(f"  not copied: {len(summary['notCopied'])}")
        lines += [f"    {i['path']}: {i['reason']}" for i in summary["notCopied"]]
    if spelled := summary["caseMismatch"]:
        lines.append(f"  stored names that the disk spells otherwise: {len(spelled)}")
        lines += [
            f"    {i['written']} is {i['onDisk']} (by {i['referencedBy'][0]})"
            for i in spelled
        ]
    gone = summary["noLongerIndexed"]
    lines.append(
        "  no longer in the index (nothing refers to them): "
        f"{gone['notes']} notes, {gone['otherFiles']} other files"
    )
    return lines

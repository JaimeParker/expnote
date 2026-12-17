"""User-level media roots (contract 6.5).

`config_home()/run-media.json` lists the extra directories the media routes may
serve from. Only the user adds roots (the `run-media` CLI); a workspace never
does, so a packed workspace cannot widen file access.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

from expnote.db import now_iso
from expnote.workspace import config_home

ROOTS_FILE = "run-media.json"
EVENTS_FILE = "events.jsonl"
KIND = "expnote-run-media"
SCHEMA_VERSION = 1


class RootError(ValueError):
    """A root was refused; the message is safe to show the user."""


def roots_path() -> Path:
    return config_home() / ROOTS_FILE


def is_under(path: Path, base: Path) -> bool:
    """True when `path` is `base` or inside it (a path-component test)."""
    try:
        return os.path.commonpath([path, base]) == str(base)
    except ValueError:
        return False


def _check(path: Path) -> Path:
    """The refusal rules for one resolved directory; returns it."""
    if not path.is_dir():
        raise RootError("the root must be an existing directory")
    if len(path.parts) < 3:  # "/", "/one" and the like
        raise RootError("the root must be at least two path components deep")
    if path == Path.home().resolve():
        raise RootError("the home directory cannot be a media root")
    if is_under(path, config_home().resolve()):
        raise RootError("the expnote config home cannot be a media root")
    return path


def validate_root(text: str) -> Path:
    """The resolved directory for `text`, or `RootError`."""
    if not text or "\0" in text:
        raise RootError("the root must be an absolute directory path")
    path = Path(text)
    if not path.is_absolute():
        raise RootError("the root must be an absolute directory path")
    try:
        return _check(path.resolve())
    except OSError:
        raise RootError("the root must be an existing directory") from None


def _stored() -> list[str]:
    try:
        data = json.loads(roots_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("kind") != KIND:
        return []
    items = data.get("roots")
    return (
        [item for item in items if isinstance(item, str)]
        if isinstance(items, list)
        else []
    )


def load_roots() -> list[Path]:
    """The usable roots: stale, relative or forbidden entries are dropped."""
    found: list[Path] = []
    for text in _stored():
        try:
            path = validate_root(text)
        except (RootError, RuntimeError):
            continue
        if path not in found:
            found.append(path)
    return sorted(found)


def _save(paths: list[str]) -> None:
    target = roots_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    document = {"kind": KIND, "schema_version": SCHEMA_VERSION, "roots": sorted(paths)}
    body = json.dumps(document, indent=2, sort_keys=True) + "\n"
    fd, temp = tempfile.mkstemp(prefix=".run-media-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def add_root(text: str) -> Path:
    """Register a root (idempotent) and return its resolved path."""
    path = validate_root(text)
    current = [str(p) for p in load_roots()]
    if str(path) not in current:
        _save([*current, str(path)])
    return path


def remove_root(text: str) -> Path:
    """Forget a root, even one whose directory is gone; `RootError` if unknown."""
    candidates = {os.path.abspath(os.path.expanduser(text))}
    try:
        candidates.add(str(Path(text).expanduser().resolve()))
    except OSError:
        pass
    stored = _stored()
    kept = [item for item in stored if item not in candidates]
    if len(kept) == len(stored):
        raise RootError("that path is not a registered media root")
    removed = next(item for item in stored if item in candidates)
    _save(kept)
    return Path(removed)


def audit(event_type: str, payload: dict[str, Any]) -> None:
    """One audit line in `config_home()/events.jsonl` (best effort, like themes)."""
    record = {
        "id": uuid.uuid4().hex,
        "type": event_type,
        "ts": now_iso(),
        "payload": payload,
    }
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    try:
        path = config_home() / EVENTS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as events:
            events.write(line)
    except OSError:
        pass

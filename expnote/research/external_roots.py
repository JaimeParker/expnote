"""External source roots and URIs (schema v25).

`config_home()/external-roots.json` lists the directories whose files a `file`
source reference may cite, each under a short root id; a reference is
`<root-id>:<relpath>`. The file is the user's: a workspace never adds a root,
and it is separate from `run-media.json` (media roots widen what the media
routes serve; these widen what a citation may read). An unreadable or corrupt
file is `CONFIG_INVALID`, never an empty registry: the next save would
overwrite it.

A `uri` source reference is validated here and never fetched.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from expnote.db import now_iso
from expnote.path_guard import (
    NotRegularFileError,
    PathGuardError,
    UnreadableFileError,
    is_under,
    refuse_internal_homes,
    resolve_within,
)
from expnote.research.errors import ResearchError
from expnote.workspace import config_home

ROOTS_FILE = "external-roots.json"
LOCK_FILE = ".external-roots.lock"
KIND = "expnote-external-roots"
SCHEMA_VERSION = 1
ROOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
URI_SCHEMES = ("https", "http", "notion", "obsidian", "zotero")
MAX_URI_LENGTH = 2048
_UNSAFE_URI_CHARS = re.compile(r"[\x00-\x20\x7f-\x9f\\]")
_DARWIN_SYS_LINKS = frozenset({"/var", "/tmp", "/etc"})
_HASH_CHUNK = 65536


@dataclass(frozen=True)
class RootEntry:
    id: str
    path: Path
    label: str = ""
    added_at: str = ""

    def view(self) -> dict:
        return {
            "id": self.id,
            "path": str(self.path),
            "label": self.label,
            "addedAt": self.added_at,
        }


def roots_path() -> Path:
    return config_home() / ROOTS_FILE


def _invalid(message: str, *, path: Path | None = None) -> ResearchError:
    return ResearchError(
        "CONFIG_INVALID",
        message,
        exit_code=6,
        remediation=f"fix or remove {path or roots_path()}, then try again",
        details={"path": str(path or roots_path())},
    )


def _usage(code: str, message: str, remediation: str | None = None) -> ResearchError:
    return ResearchError(code, message, exit_code=2, remediation=remediation)


# ---- root validation --------------------------------------------------------


def check_root_id(root_id: str) -> str:
    if not isinstance(root_id, str) or not ROOT_ID.fullmatch(root_id):
        raise _usage(
            "EXTERNAL_ROOT_ID",
            "a root id is 1 to 64 letters, digits, '.', '_' or '-', starting "
            "with a letter or digit",
        )
    return root_id


def validate_root_path(text: str) -> Path:
    """The resolved directory for `text`, or `EXTERNAL_ROOT_REFUSED`."""

    def refuse(why: str) -> ResearchError:
        return _usage(
            "EXTERNAL_ROOT_REFUSED",
            why,
            "choose a real project directory, not a link, a shallow system "
            "directory, the home directory or an expnote home",
        )

    if not isinstance(text, str) or not text or "\0" in text:
        raise refuse("the root must be an absolute directory path")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise refuse("the root must be an absolute directory path")
    absolute = Path(os.path.abspath(path))
    try:
        for ancestor in (absolute, *absolute.parents):
            if sys.platform == "darwin" and str(ancestor) in _DARWIN_SYS_LINKS:
                continue
            if os.path.islink(ancestor):
                raise refuse("the root and its parent directories cannot be symlinks")
        resolved = absolute.resolve()
        if not resolved.is_dir():
            raise refuse("the root must be an existing directory")
    except ResearchError:
        raise
    except (OSError, RuntimeError):
        raise refuse("the root must be an existing directory") from None
    if len(resolved.parts) < 3:  # "/", "/one" and the like
        raise refuse("the root must be at least two path components deep")
    home = Path.home().resolve()
    if resolved == home or is_under(home, resolved):
        raise refuse("the home directory (or a directory holding it) cannot be a root")
    try:
        refuse_internal_homes(resolved)
    except PathGuardError as error:
        raise refuse(str(error)) from None
    return resolved


# ---- the registry file ------------------------------------------------------


def load_roots() -> list[RootEntry]:
    """The registered roots, sorted by id. A missing file is empty; an
    unreadable or malformed one is `CONFIG_INVALID`."""
    path = roots_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as error:
        raise _invalid(f"{ROOTS_FILE} cannot be read: {error}") from error
    try:
        data = json.loads(text)
    except ValueError as error:
        raise _invalid(f"{ROOTS_FILE} is not valid JSON: {error}") from error
    items = data.get("roots") if isinstance(data, dict) else None
    version = data.get("schema_version") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("kind") != KIND
        or type(version) is not int
        or version != SCHEMA_VERSION
        or not isinstance(items, list)
    ):
        raise _invalid(f"{ROOTS_FILE} is not a supported expnote external-roots file")
    found: dict[str, RootEntry] = {}
    for item in items:
        if not isinstance(item, dict):
            raise _invalid(f"{ROOTS_FILE} holds an entry that is not an object")
        root_id, where = item.get("id"), item.get("path")
        label, added = item.get("label", ""), item.get("addedAt", "")
        if (
            not isinstance(root_id, str)
            or not ROOT_ID.fullmatch(root_id)
            or not isinstance(where, str)
            or not where
            or "\0" in where
            or not Path(where).is_absolute()
            or not isinstance(label, str)
            or not isinstance(added, str)
            or root_id in found
        ):
            raise _invalid(f"{ROOTS_FILE} holds a malformed or duplicate entry")
        found[root_id] = RootEntry(root_id, Path(where), label, added)
    return [found[key] for key in sorted(found)]


@contextlib.contextmanager
def _registry_lock():
    """Serialize read-modify-save mutations of `external-roots.json`."""
    lock = config_home() / LOCK_FILE
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        info = os.lstat(lock)
    except FileNotFoundError:
        info = None
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise _invalid(f"{LOCK_FILE} is not a regular file", path=lock)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(lock, flags, 0o600)
    except OSError as error:
        raise ResearchError(
            "CONFIG_SAVE_FAILED",
            f"could not lock {ROOTS_FILE}: {error.strerror or error}",
            exit_code=6,
        ) from error
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _save(entries: list[RootEntry]) -> None:
    from expnote.research.layout import atomic_bytes

    document = {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "roots": [e.view() for e in sorted(entries, key=lambda e: e.id)],
    }
    body = json.dumps(document, indent=2, sort_keys=True) + "\n"
    try:
        atomic_bytes(roots_path(), body.encode("utf-8"))
    except OSError as error:
        raise ResearchError(
            "CONFIG_SAVE_FAILED",
            f"could not save {ROOTS_FILE}: {error.strerror or error}",
            exit_code=6,
        ) from error


def plan_add(root_id: str, path_text: str, label: str = "") -> RootEntry:
    """The entry `add_root` would write (validates; writes nothing)."""
    check_root_id(root_id)
    if "\0" in (label or "") or "\n" in (label or ""):
        raise _usage("USAGE_BAD_VALUE", "the label is one line of text")
    resolved = validate_root_path(path_text)
    if any(e.id == root_id for e in load_roots()):
        raise _usage(
            "EXTERNAL_ROOT_EXISTS",
            f"the root id {root_id!r} is already registered",
            "choose another id, or remove the old root first",
        )
    return RootEntry(root_id, resolved, (label or "").strip(), now_iso())


def add_root(root_id: str, path_text: str, label: str = "") -> RootEntry:
    with _registry_lock():
        entry = plan_add(root_id, path_text, label)
        _save([*load_roots(), entry])
        return entry


def find_root(root_id: str) -> RootEntry:
    for entry in load_roots():
        if entry.id == root_id:
            return entry
    raise _usage(
        "EXTERNAL_ROOT_UNKNOWN",
        f"no external root {root_id!r} is registered",
        "the user adds one with `expnote project mount add`",
    )


def remove_root(root_id: str) -> RootEntry:
    """Forget a root, even one whose directory is gone."""
    with _registry_lock():
        entry = find_root(root_id)
        _save([e for e in load_roots() if e.id != root_id])
        return entry


# ---- `file` references ------------------------------------------------------


def split_file_ref(target: str) -> tuple[str, str]:
    """`(root id, normalised relpath)` of a `<root-id>:<relpath>` target."""
    if not isinstance(target, str) or "\0" in target:
        raise _usage("FILE_REF_INVALID", "a file source is <root-id>:<relpath>")
    root_id, sep, rel = target.partition(":")
    if not sep or not ROOT_ID.fullmatch(root_id) or not rel.strip():
        raise _usage("FILE_REF_INVALID", "a file source is <root-id>:<relpath>")
    if rel.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", rel) or "\\" in rel:
        raise _usage(
            "FILE_REF_INVALID", "the relpath of a file source is relative, with '/'"
        )
    parts = PurePosixPath(rel).parts
    if not parts or ".." in parts:
        raise _usage(
            "FILE_REF_INVALID", "the relpath of a file source stays in its root"
        )
    return root_id, PurePosixPath(*parts).as_posix()


def resolve_file_ref(target: str) -> tuple[RootEntry, Path, str]:
    """`(root, absolute path, relpath)` for `<root-id>:<relpath>`.

    The path stays inside the root with no symbolic link below it (readers
    should use `open_file_ref_fd` for TOCTOU-safe descriptor traversal). The
    file need not exist. An unknown root is `EXTERNAL_ROOT_UNKNOWN`, a root
    whose directory is gone or no longer acceptable `EXTERNAL_ROOT_REFUSED`,
    and a path that leaves the root or crosses a link `FILE_REF_OUTSIDE_ROOT`.
    """
    root_id, rel = split_file_ref(target)
    entry = find_root(root_id)
    root = validate_root_path(str(entry.path))
    try:
        path = resolve_within(root, rel)
    except PathGuardError:
        raise _usage(
            "FILE_REF_OUTSIDE_ROOT",
            f"{target} does not stay inside root {root_id}",
        ) from None
    if path == root:
        raise _usage("FILE_REF_INVALID", "a file source names a file, not its root")
    return entry, path, rel


def _open_dir_chain(root: Path, root_id: str) -> int:
    """Open `root` by walking each path component from `/` with O_NOFOLLOW."""
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    cur = os.open("/", dir_flags)
    try:
        parts = root.parts[1:]
        prefix = Path("/")
        for idx, part in enumerate(parts):
            prefix = prefix / part
            flags = dir_flags
            if not (
                sys.platform == "darwin"
                and idx == 0
                and str(prefix) in _DARWIN_SYS_LINKS
            ):
                flags |= nofollow
            try:
                nxt = os.open(part, flags, dir_fd=cur)
            except OSError:
                raise _usage(
                    "EXTERNAL_ROOT_REFUSED",
                    f"external root {root_id!r} is no longer an acceptable directory",
                ) from None
            os.close(cur)
            cur = nxt
        return cur
    except BaseException:
        os.close(cur)
        raise


def open_file_ref_fd(target: str) -> tuple[RootEntry, int | None, str]:
    """Open `<root-id>:<relpath>` via descriptor-relative `O_NOFOLLOW` steps.

    Returns `(root_entry, fd_or_None, normalised_relpath)`. Every ancestor of
    the root and every component of `relpath` is opened with `O_NOFOLLOW`, so
    swapping any directory or leaf with a symlink cannot escape the root.
    Error messages carry only the logical target/root id, never host paths.
    """
    root_id, rel = split_file_ref(target)
    entry = find_root(root_id)
    root = validate_root_path(str(entry.path))
    parts = PurePosixPath(rel).parts
    if not parts or parts == (".",):
        raise _usage("FILE_REF_INVALID", "a file source names a file, not its root")
    dir_flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    file_flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOCTTY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    cur = _open_dir_chain(root, root_id)
    try:
        for part in parts[:-1]:
            if part in ("", "."):
                continue
            try:
                nxt = os.open(part, dir_flags, dir_fd=cur)
            except FileNotFoundError:
                return entry, None, rel
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise _usage(
                        "FILE_REF_OUTSIDE_ROOT",
                        f"{target} crosses a symbolic link or non-directory "
                        f"inside root {root_id}",
                    ) from None
                raise UnreadableFileError(target, error) from None
            os.close(cur)
            cur = nxt
        leaf = parts[-1]
        if leaf in ("", "."):
            raise _usage("FILE_REF_INVALID", "a file source names a file, not its root")
        try:
            fd = os.open(leaf, file_flags, dir_fd=cur)
        except FileNotFoundError:
            return entry, None, rel
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise _usage(
                    "FILE_REF_OUTSIDE_ROOT",
                    f"{target} crosses a symbolic link inside root {root_id}",
                ) from None
            if error.errno == errno.EISDIR:
                raise NotRegularFileError(target) from None
            raise UnreadableFileError(target, error) from None
    finally:
        os.close(cur)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotRegularFileError(target)
    except BaseException:
        os.close(fd)
        raise
    return entry, fd, rel


def hash_file_ref(target: str) -> str | None:
    """Stream SHA-256 of `<root-id>:<relpath>` from its guarded descriptor."""
    _, fd, _ = open_file_ref_fd(target)
    if fd is None:
        return None
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


# Codes that mean "the file cannot be reached now" when a reference is checked.
UNREACHABLE_CODES = frozenset(
    {"EXTERNAL_ROOT_UNKNOWN", "EXTERNAL_ROOT_REFUSED", "FILE_REF_OUTSIDE_ROOT"}
)


def is_rooted(path: str | os.PathLike) -> bool:
    """Whether `path` lies under a valid registered root (False if the registry
    cannot be read or `path` is invalid: an advisory, never an error)."""
    if not isinstance(path, (str, os.PathLike)) or "\0" in str(path):
        return False
    try:
        roots = load_roots()
        target = Path(os.path.realpath(path))
    except (ResearchError, OSError, ValueError):
        return False
    for r in roots:
        try:
            valid = validate_root_path(str(r.path))
        except ResearchError:
            continue
        if is_under(target, valid):
            return True
    return False


# ---- `uri` references -------------------------------------------------------


def validate_uri(uri: str) -> str:
    """The URI itself when its scheme is allowed and it is well formed; never
    fetched. `file:`, `javascript:`, `data:`, `vbscript:` and relative URIs
    are refused."""

    def refuse(why: str) -> ResearchError:
        return _usage(
            "URI_REFUSED",
            f"a uri source is refused: {why}",
            "allowed schemes: " + ", ".join(URI_SCHEMES),
        )

    if not isinstance(uri, str) or not uri:
        raise refuse("it is empty")
    if len(uri) > MAX_URI_LENGTH:
        raise refuse(f"it is longer than {MAX_URI_LENGTH} characters")
    if _UNSAFE_URI_CHARS.search(uri) or any(
        unicodedata.category(ch) == "Cf" for ch in uri
    ):
        raise refuse("it holds a space, control, format or backslash character")
    try:
        parts = urlsplit(uri)
    except ValueError:
        raise refuse("it cannot be parsed") from None
    scheme = parts.scheme.lower()
    if not scheme:
        raise refuse("it is not absolute (no scheme)")
    if scheme not in URI_SCHEMES:
        raise refuse(f"the scheme {scheme!r} is not allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise refuse("it must not carry userinfo or credentials")
    try:
        _ = parts.port
    except ValueError:
        raise refuse("it has an invalid port") from None
    if scheme in ("http", "https"):
        try:
            host = parts.hostname
        except ValueError:
            host = None
        if not host:
            raise refuse("it has no host")
    elif not (parts.netloc or parts.path.strip("/") or parts.query):
        raise refuse("it names nothing after the scheme")
    return uri


def safe_href(uri: str) -> str | None:
    """`uri` when a page may link to it, else None."""
    try:
        return validate_uri(uri)
    except ResearchError:
        return None


# ---- audit ------------------------------------------------------------------


def audit(op: str, payload: dict) -> None:
    """One line in the research-wide `events.jsonl` (the roots belong to no
    project). `OSError` is the caller's to turn into a warning."""
    import uuid

    from expnote.research.writeback import AUDIT_TYPE, research_state_dir

    path = research_state_dir() / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": uuid.uuid4().hex,
        "type": AUDIT_TYPE,
        "ts": now_iso(),
        "payload": {"op": op, **payload},
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())

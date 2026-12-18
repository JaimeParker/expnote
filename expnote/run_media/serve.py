"""Confined file serving with HTTP Range (contract 6.3, 6.4).

A request names a registered artifact; this module turns the artifact's `uri`
(and an optional `?path=`) into a file that is a regular file, lies under an
allowed root and has an allowlisted extension. Anything else raises
`NotServable`, which the routes turn into one fixed 404.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path
from typing import IO

from fastapi import Response
from fastapi.responses import StreamingResponse

from expnote.path_guard import is_under
from expnote.run_media.hashing import local_path
from expnote.run_media.roots import load_roots
from expnote.workspace import config_home, data_home

CHUNK = 64 * 1024

MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".ogv": "video/ogg",
    ".pdf": "application/pdf",
}
_DRIVE = re.compile(r"^[A-Za-z]:")
_SEPARATORS = re.compile(r"[\\/]")
_RANGE = re.compile(r"^(\d*)-(\d*)$")


class NotServable(Exception):
    """Any confinement failure. Carries no detail on purpose."""


def mime_for(path: Path) -> str | None:
    return MIME_TYPES.get(path.suffix.lower())


def media_kind(mime: str | None) -> str | None:
    """`image`, `video` or `pdf` for an allowlisted MIME type."""
    if mime is None:
        return None
    return "pdf" if mime == "application/pdf" else mime.split("/", 1)[0]


def clean_relative(rel: str) -> str:
    """The `?path=` of a directory artifact: relative, no `..`, NUL or drive."""
    if (
        not rel
        or "\0" in rel
        or rel[0] in "/\\"
        or _DRIVE.match(rel)
        or ".." in _SEPARATORS.split(rel)
    ):
        raise NotServable
    return rel


def allowed_roots(root: Path, state_dir: Path | None) -> list[Path]:
    """Workspace root, workspace dir and the user-level roots (all resolved)."""
    workspace_dir = state_dir if state_dir is not None else root / ".expnote"
    return [root.resolve(), workspace_dir.resolve(), *load_roots()]


@dataclass(frozen=True)
class Located:
    path: Path  # resolved; the file may not exist when `strict` was False
    exists: bool


def locate(
    uri: str,
    rel: str | None,
    root: Path,
    state_dir: Path | None,
    *,
    must_exist: bool = True,
) -> Located:
    """Rules 2-6 of contract 6.3. With `must_exist=False` a missing file that
    would lie inside the roots is returned with `exists=False` (for `/info`)."""
    base = local_path(uri, root)
    if base is None:
        raise NotServable
    directory: Path | None = None
    if rel is not None:
        rel = clean_relative(rel)
        try:
            directory = base.resolve(strict=True)
        except (OSError, RuntimeError):
            if must_exist:
                raise NotServable from None
            directory = base.resolve()
        if directory.exists() and not directory.is_dir():
            raise NotServable
        candidate = directory / rel
    else:
        candidate = base
    try:
        final = candidate.resolve(strict=True)
        exists = True
    except FileNotFoundError:
        if must_exist:
            raise NotServable from None
        final, exists = candidate.resolve(), False
    except (OSError, RuntimeError):  # symlink loops, permissions, over-long names
        raise NotServable from None
    roots = allowed_roots(root, state_dir)
    if not any(is_under(final, allowed) for allowed in roots):
        raise NotServable
    if is_under(final, config_home().resolve()):
        raise NotServable
    # The data home holds every workspace's database and logs. A file there is
    # served only from the state directory of one workspace
    # (`<data home>/workspaces/<name>`), never because a configured root, or a
    # user root, happens to be the data home or a folder of it.
    data = data_home().resolve()
    if is_under(final, data):
        workspaces = data / "workspaces"
        own = state_dir.resolve() if state_dir is not None else None
        if (
            own is None
            or own.parent != workspaces
            or not is_under(final, own)
        ):
            raise NotServable
    if directory is not None and not is_under(final, directory):
        raise NotServable
    if exists and not final.is_file():
        raise NotServable
    return Located(final, exists)


# --- responses --------------------------------------------------------------


def media_headers(mime: str, size: int, mtime_ns: int) -> dict[str, str]:
    headers = {
        "Content-Type": mime,
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Cache-Control": "private, no-cache",
        "Accept-Ranges": "bytes",
        "ETag": f'"{mtime_ns:x}-{size:x}"',
        "Last-Modified": formatdate(mtime_ns / 1e9, usegmt=True),
    }
    if mime != "application/pdf":
        headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return headers


def _etag_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _not_modified(request_headers, etag: str, mtime_ns: int) -> bool:
    match = request_headers.get("if-none-match")
    if match is not None:
        tags = _etag_list(match)
        return "*" in tags or any(tag.removeprefix("W/") == etag for tag in tags)
    since = request_headers.get("if-modified-since")
    if since:
        try:
            moment = parsedate_to_datetime(since)
        except (TypeError, ValueError, IndexError):
            return False
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return mtime_ns // 1_000_000_000 <= int(moment.timestamp())
    return False


def _if_range_ok(request_headers, etag: str, last_modified: str) -> bool:
    value = request_headers.get("if-range")
    if value is None:
        return True
    value = value.strip()
    return value == etag or value == last_modified  # a weak tag never matches


def parse_range(value: str, size: int) -> tuple[int, int] | str | None:
    """(start, end) inclusive, `"unsatisfiable"`, or None to ignore the header."""
    if not value.lower().startswith("bytes="):
        return None
    spec = value[6:].strip()
    if "," in spec:
        return None
    match = _RANGE.match(spec)
    if match is None or (not match.group(1) and not match.group(2)):
        return None
    first, last = match.groups()
    if not first:  # suffix: the last n bytes
        count = int(last)
        if count == 0 or size == 0:
            return "unsatisfiable"
        return max(0, size - count), size - 1
    start = int(first)
    end = int(last) if last else size - 1
    if last and end < start:
        return None
    if start >= size:
        return "unsatisfiable"
    return start, min(end, size - 1)


def _open(path: Path) -> tuple[IO[bytes], os.stat_result]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise NotServable from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise NotServable
        return os.fdopen(fd, "rb"), info
    except BaseException:
        os.close(fd)
        raise


def _stream(handle: IO[bytes], start: int, length: int) -> Iterator[bytes]:
    try:
        handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        handle.close()


def file_response(
    path: Path, mime: str, request_headers, *, head: bool = False
) -> Response:
    """200 / 206 / 304 / 416 for one confined file (contract 6.4)."""
    handle, info = _open(path)
    size = info.st_size
    headers = media_headers(mime, size, info.st_mtime_ns)
    etag, modified = headers["ETag"], headers["Last-Modified"]
    if _not_modified(request_headers, etag, info.st_mtime_ns):
        handle.close()
        return Response(status_code=304, headers=headers)
    status, start, length = 200, 0, size
    requested = request_headers.get("range")
    if requested and _if_range_ok(request_headers, etag, modified):
        parsed = parse_range(requested, size)
        if parsed == "unsatisfiable":
            handle.close()
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status_code=416, headers=headers)
        if isinstance(parsed, tuple):
            status, start, length = 206, parsed[0], parsed[1] - parsed[0] + 1
            headers["Content-Range"] = f"bytes {parsed[0]}-{parsed[1]}/{size}"
    headers["Content-Length"] = str(length)
    if head:
        handle.close()
        return Response(status_code=status, headers=headers)
    return StreamingResponse(
        _stream(handle, start, length), status_code=status, headers=headers
    )


def iso_mtime(mtime_ns: int) -> str:
    moment = datetime.fromtimestamp(mtime_ns // 1_000_000_000, tz=UTC)
    return moment.isoformat()

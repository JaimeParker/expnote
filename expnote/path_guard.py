"""Path guards shared by every feature that reads or writes user-chosen paths.

A leaf module: it imports nothing from expnote at import time (the home
directories are imported lazily), so Runs, Research, Demo, Export and Run Media
can all use it without import cycles.
"""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path


class PathGuardError(ValueError):
    """A path was refused; the message is safe to show the user."""


class NotRegularFileError(PathGuardError):
    """The path is a directory, FIFO, socket, device or symbolic link."""

    def __init__(self, path: os.PathLike | str):
        self.path = Path(path)
        super().__init__(f"{self.path} is not a regular file")


class UnreadableFileError(PathGuardError):
    """The path is a regular file that cannot be read."""

    def __init__(self, path: os.PathLike | str, error: OSError):
        self.path = Path(path)
        self.error = error
        super().__init__(f"cannot read {self.path}: {error.strerror or error}")


def is_under(path: Path, base: Path) -> bool:
    """True when `path` is `base` or inside it (a path-component test)."""
    try:
        return os.path.commonpath([path, base]) == str(base)
    except ValueError:
        return False


def resolve_within(
    root: Path, rel: Path | str, *, allow_symlinks: bool = False
) -> Path:
    """`root / rel`, resolved, when it stays inside `root`; else `PathGuardError`.

    An absolute `rel` is accepted only if it already lies inside `root`. Unless
    `allow_symlinks`, no existing component below `root` may be a symbolic link;
    the components are inspected as written (never collapsed with `..` first),
    so a link followed by `..` cannot hide where the path really goes. The
    target need not exist. Returns the resolved path.
    """
    if "\0" in str(rel):
        raise PathGuardError("the path contains a NUL byte")
    base = root.resolve()
    lexical_root = Path(os.path.abspath(root))
    candidate = Path(rel) if Path(rel).is_absolute() else lexical_root / rel
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError):
        raise PathGuardError(f"{rel} cannot be resolved") from None
    if not is_under(resolved, base):
        raise PathGuardError(f"{rel} lies outside {base}")
    if not allow_symlinks:
        try:
            parts = candidate.relative_to(lexical_root).parts
        except ValueError:  # absolute `rel` spelled through another route
            lexical_root = base
            try:
                parts = candidate.relative_to(base).parts
            except ValueError:
                raise PathGuardError(
                    f"{rel} reaches {base} through a symbolic link or alias"
                ) from None
        probe = lexical_root
        for part in parts:
            if part in ("", "."):
                continue
            # No link has been walked through yet, so `..` is the real parent.
            probe = probe.parent if part == ".." else probe / part
            if not is_under(probe, lexical_root):
                raise PathGuardError(f"{rel} lies outside {base}")
            if probe.is_symlink():
                raise PathGuardError(f"{probe} is a symbolic link")
    return resolved


def refuse_internal_homes(path: Path) -> None:
    """Refuse a path equal to, containing or inside the config or data home."""
    from expnote.workspace import config_home, data_home

    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError):
        raise PathGuardError(f"{path} cannot be resolved") from None
    for name, home in (("config", config_home()), ("data", data_home())):
        home = home.resolve()
        if is_under(target, home) or is_under(home, target):
            raise PathGuardError(
                f"{path} overlaps the expnote {name} home and cannot be used here"
            )


def open_regular_fd(path: os.PathLike | str) -> int | None:
    """A read-only descriptor for the regular file at `path`; None when absent.

    The caller closes it. The final component is never followed (`lstat`, then
    `O_NOFOLLOW`, then an `fstat` of the descriptor, so a path swapped in
    between is caught; without `O_NOFOLLOW` the descriptor must be the very
    file `lstat` saw). `NotRegularFileError` for a directory, FIFO, socket,
    device or link; `UnreadableFileError` when it cannot be opened.
    """
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise UnreadableFileError(path, error) from None
    if not stat.S_ISREG(info.st_mode):
        raise NotRegularFileError(path)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOCTTY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        fd = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise NotRegularFileError(path) from None
        raise UnreadableFileError(path, error) from None
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise NotRegularFileError(path)
        if not hasattr(os, "O_NOFOLLOW") and (opened.st_dev, opened.st_ino) != (
            info.st_dev,
            info.st_ino,
        ):
            raise NotRegularFileError(path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_regular_nofollow(path: os.PathLike | str) -> bytes | None:
    """The bytes of the regular file at `path`; None when nothing is there.

    Never follows the final component (see `open_regular_fd`). Reading leaves
    the file and its mtime alone.
    """
    fd = open_regular_fd(path)
    if fd is None:
        return None
    with os.fdopen(fd, "rb") as handle:
        try:
            return handle.read()
        except OSError as error:
            raise UnreadableFileError(path, error) from None

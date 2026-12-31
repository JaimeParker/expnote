"""The figures and documents of a backup, sent as a few packs.

Many WebDAV services limit how often they may be called, so the files do not travel one
by one. A push puts the ones the remote lacks into packs: deterministic `.tar.gz` files
below `packs/`, each named by its own SHA-256, whose members are named by theirs.
`manifest.json` lists what every pack holds (`packs`), which is how a pull finds a file
and a push knows, without asking for each, what is already there. A remote written by an
earlier expnote has one file per content below `blobs/`; those are still read.
"""

from __future__ import annotations

import gzip
import hashlib
import re
import tarfile
from collections.abc import Iterable, Iterator
from pathlib import Path

from expnote.path_guard import open_regular_fd
from expnote.research import webdav
from expnote.research.errors import ResearchError

FOLDER = "packs"
# Small enough to repeat after a broken upload, large enough to need few requests.
PACK_BYTES = 32 * 1024 * 1024
_NAME = re.compile(r"([0-9a-f]{64})\.tar\.gz")


def path_of(name: str) -> str:
    return f"{FOLDER}/{name}.tar.gz"


def name_of(filename: str) -> str | None:
    match = _NAME.fullmatch(filename)
    return match.group(1) if match else None


def valid(packs: object) -> bool:
    """Whether `packs` of a manifest is `{pack: {bytes, blobs: {sha256: bytes}}}`."""
    from expnote.research.backup import _hex64

    def count(value: object) -> bool:
        return type(value) is int and value >= 0

    return isinstance(packs, dict) and all(
        _hex64(name)
        and isinstance(info, dict)
        and count(info.get("bytes"))
        and isinstance(info.get("blobs"), dict)
        and bool(info["blobs"])
        and all(_hex64(sha) and count(size) for sha, size in info["blobs"].items())
        for name, info in packs.items()
    )


def locate(packs: dict) -> dict[str, str]:
    """`{sha256 of a file: the pack that holds it}`."""
    return {sha: name for name in sorted(packs) for sha in packs[name]["blobs"]}


def groups(shas: Iterable[str], sizes: dict[str, int]) -> list[list[str]]:
    """The files of each pack to make; the same files always give the same packs, so a
    push that broke off finds what it already sent."""
    out: list[list[str]] = []
    room = 0
    for sha in sorted(shas):
        if not out or sizes[sha] > room:
            out.append([])
            room = PACK_BYTES
        out[-1].append(sha)
        room -= sizes[sha]
    return out


class _Hashing:
    def __init__(self, handle):
        self.handle, self.digest = handle, hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        chunk = self.handle.read(size)
        self.digest.update(chunk)
        return chunk


def build(
    shas: list[str], sources: dict[str, Path], sizes: dict[str, int], dest: Path
) -> tuple[str, dict]:
    """Write the pack of `shas` to `dest`: (its name, its entry in the manifest)."""
    from expnote.research.backup import _file_sha

    def changed(path: Path) -> ResearchError:
        return ResearchError(
            "BACKUP_SOURCE_CHANGED",
            f"{path.name} changed while it was being packed; nothing was published",
            exit_code=5,
            remediation="run the push again when nothing is writing",
        )

    with (
        open(dest, "wb") as raw,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6
        ) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar,
    ):
        for sha in shas:
            fd = open_regular_fd(sources[sha])
            if fd is None:
                raise changed(sources[sha])
            info = tarfile.TarInfo(sha)
            info.size, info.mode = sizes[sha], 0o644
            with open(fd, "rb") as handle:
                reader = _Hashing(handle)
                try:
                    tar.addfile(info, reader)
                except OSError:  # shorter than it was
                    raise changed(sources[sha]) from None
                if reader.digest.hexdigest() != sha or handle.read(1):
                    raise changed(sources[sha])
    entry = {"bytes": dest.stat().st_size, "blobs": {sha: sizes[sha] for sha in shas}}
    return _file_sha(dest), entry


def present(client, packs: dict) -> tuple[dict, dict[str, int | None]]:
    """(the packs of the manifest that are on the remote, every pack in the folder with
    its size). One listing answers both; a pack a long listing leaves out is
    asked for."""
    from expnote.research.backup import _listing, _remote_blob_damaged

    listed: dict[str, int | None] = {}
    for row in _listing(client, FOLDER):
        name = name_of(row["path"].rsplit("/", 1)[-1])
        if name and not row["isDir"]:
            listed[name] = row["bytes"]
    there = {}
    for name, entry in packs.items():
        if name not in listed:
            info = client.head(path_of(name))
            if info is None:
                continue
            listed[name] = info["bytes"]
        size = listed[name]
        if size is not None and size != entry["bytes"]:
            raise _remote_blob_damaged(path_of(name), size, entry["bytes"])
        there[name] = entry
    return there, listed


def fetch(client, wanted: Iterable[str], packs: dict, blob_dir: Path) -> set[str]:
    """Unpack the files of `wanted` that a pack holds into `blob_dir`, each verified;
    returns the ones no pack holds."""
    from expnote.research.backup import _fetch_file

    where = locate(packs)
    left = {sha for sha in wanted if not (blob_dir / sha).is_file()}
    by_pack: dict[str, set[str]] = {}
    for sha in left & where.keys():
        by_pack.setdefault(where[sha], set()).add(sha)
    blob_dir.mkdir(parents=True, exist_ok=True)
    for name, shas in sorted(by_pack.items()):
        local = blob_dir / f"{name}.pack"
        got, _size, _ = _fetch_file(
            client, path_of(name), local, webdav.MAX_PACK_BYTES, "a pack of figures"
        )
        try:
            _unpack(local, name, got, shas, packs[name]["blobs"], blob_dir)
        finally:
            local.unlink(missing_ok=True)
        left -= shas
    return left


def _unpack(local: Path, name: str, got: str, shas, sizes: dict, blob_dir: Path):
    from expnote.research.backup import HASH_CHUNK, _corrupt

    if got != name:
        raise _corrupt("a downloaded pack does not match its SHA-256", pack=name)
    todo = set(shas)
    try:
        with tarfile.open(local, "r:gz") as tar:
            for member in tar:
                sha = member.name
                if not member.isreg() or member.size != sizes.get(sha):
                    raise _corrupt("a pack holds something else than listed", pack=name)
                if sha not in todo:
                    continue
                digest, target = hashlib.sha256(), blob_dir / sha
                with tar.extractfile(member) as source, open(target, "wb") as out:
                    while chunk := source.read(HASH_CHUNK):
                        digest.update(chunk)
                        out.write(chunk)
                if digest.hexdigest() != sha:
                    target.unlink()
                    raise _corrupt(
                        "a downloaded figure does not match its SHA-256", blob=sha
                    )
                todo.discard(sha)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise _corrupt(f"a pack cannot be read: {error}", pack=name) from None
    if todo:
        raise _corrupt("a pack lacks a figure it should hold", pack=name)


def unused(packs: dict, referenced: set[str], listed: Iterator[str]) -> set[str]:
    """The packs, listed in the manifest or left by a push that broke off, that hold no
    file a retained snapshot needs. A pack with one such file stays as it is."""
    needed = {n for n, entry in packs.items() if referenced & entry["blobs"].keys()}
    return (packs.keys() | set(listed)) - needed

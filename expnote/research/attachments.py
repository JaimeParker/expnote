"""The attachments of a stored page: its pictures and its other files.

A row of `doc_attachments` names one file of a document held in `annotations.sqlite`;
the bytes are in `<state>/revisions/assets/<sha256>`, once per content, the store that
also keeps the figures of a registered evidence page. Nothing here writes a vault.

Which file a document version shows is on the row: the versions `first_version` up to,
not including, `end_version` (NULL: still in use). Replacing or removing a name ends
its row and keeps it, so an older version of the page keeps the bytes it had. The
current version always shows the live rows (`removed_at` NULL).

`embeds` lists the paths by which the page's text names the file, so two files with
one file name are two attachments and each embed shows its own. A row with a `place`
(`text:<sha256>`, `decision:<number>`) belongs to a text that is no version of the
document: a frozen revision, or a decision of the plan.

`render.find_image` is the one place that resolves an embedded image: the page's
attachment, then the registered snapshot (first for a registered revision), then the
indexed file.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import mimetypes
import posixpath
import shlex
import sqlite3
import stat
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from expnote.db import now_iso
from expnote.research.errors import ResearchError
from expnote.research.textkit import fold, nfc

MAX_BYTES = 50 * 1024 * 1024
ROLES = ("figure", "script", "data", "other")
KEY_PREFIX = "@attach/"  # a receipt names a figure `@attach/<document id>/<name>`
SCRIPT_EXTS = {"py", "ipynb", "sh", "r", "jl", "m", "js", "ts", "c", "cpp", "sql"}
DATA_EXTS = {
    "csv", "tsv", "json", "jsonl", "yaml", "yml", "toml", "npy", "npz", "parquet",
    "pkl", "h5", "hdf5", "xlsx", "txt", "log", "zip", "gz",
}  # fmt: skip

TABLE_SQL = (
    """CREATE TABLE IF NOT EXISTS doc_attachments(
    attachment_id INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES discussion_docs(doc_id),
    name TEXT NOT NULL CHECK(name != ''),
    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
    size INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('figure', 'script', 'data', 'other')),
    first_version INTEGER NOT NULL,
    end_version INTEGER,
    added_at TEXT NOT NULL,
    added_by TEXT NOT NULL,
    removed_at TEXT,
    embeds TEXT NOT NULL DEFAULT '[]',
    place TEXT,
    CHECK(place IS NULL OR removed_at IS NOT NULL),
    CHECK((end_version IS NULL) = (removed_at IS NULL)))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS doc_attachments_live
    ON doc_attachments(doc_id, name COLLATE NOCASE) WHERE removed_at IS NULL""",
)
COLUMNS = (
    "attachment_id, doc_id, name, sha256, size, media_type, role, first_version, "
    "end_version, added_at, added_by, removed_at, embeds, place"
)


class FileBytes(bytes):
    """The bytes of a file a command reads, with the folder its images are next to."""

    folder: Path | None = None

    @classmethod
    def of(cls, raw: bytes, folder: Path | None) -> FileBytes:
        out = cls(raw)
        out.folder = folder
        return out


@dataclasses.dataclass(frozen=True)
class File:
    """A file on disk that becomes an attachment."""

    name: str  # the attachment's name; of an embedded file, set by `plan_files`
    path: Path
    sha256: str
    size: int
    role: str
    beside: bool = False  # named by the author (next to the text, or on a command line)
    # The paths by which the text names it; None: the author gave the name.
    embeds: tuple[str, ...] | None = None
    # `render.differing` files of the name, when the index had to pick one of them.
    differing: tuple[tuple[str, str | None], ...] = ()


class Files(list):
    """The `File`s found for a text, with every image path the text embeds."""

    def __init__(self, files=(), embeds: Iterable[str] = ()):
        super().__init__(files)
        self.embeds = list(embeds)


def page_ids(view, doc_id: str) -> list[str]:
    """The documents that `doc_id` can name in a stored key: the one that has the id,
    and those that had it before `project ids` gave it to another."""
    from expnote.research.plan_ids import _aliases

    return list(
        dict.fromkeys([doc_id, *(n for o, n in _aliases(view)[0] if o == doc_id)])
    )


def assets_dir(project_id: str) -> Path:
    from expnote.research.writeback import project_state_dir

    return project_state_dir(project_id) / "revisions" / "assets"


def media_type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def default_role(name: str) -> str:
    from expnote.research.storage_media import is_image

    extension = PurePosixPath(name).suffix.lower().lstrip(".")
    if is_image(name):
        return "figure"
    if extension in SCRIPT_EXTS:
        return "script"
    return "data" if extension in DATA_EXTS else "other"


def clean_name(name: str) -> str:
    """`name` as a relative path without `.`, `..` and empty parts."""
    parts = nfc(name).replace("\\", "/").split("/")
    kept = "/".join(p for p in parts if p not in ("", ".", ".."))
    if not kept or any(ord(c) < 32 for c in kept):
        raise ResearchError(
            "USAGE_BAD_VALUE", f"{name!r} is not a file name", exit_code=2
        )
    return kept


def read_file(name: str, path: Path, role: str | None = None, *, beside=False) -> File:
    """`path` measured and hashed; too large a file is refused."""
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise ResearchError(
                "ATTACHMENT_TOO_LARGE",
                f"{path} is {size / 2**20:.1f} MB; an attachment has at most "
                f"{MAX_BYTES // 2**20} MB",
                exit_code=2,
                remediation="attach a smaller file, or name its location in the text",
            )
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise ResearchError(
            "NOT_FOUND", f"cannot read {path}: {error.strerror}", exit_code=3
        ) from None
    return File(name, path, sha, size, role or default_role(name), beside)


# ---- reading ------------------------------------------------------------------------


def _rows(conn, where="", values=()) -> list[dict]:
    """Rows in the order they were added; [] before schema v29."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_attachments'"
    ).fetchone():
        return []
    names = COLUMNS.split(", ")
    found = conn.execute(
        f"SELECT {COLUMNS} FROM doc_attachments {where} ORDER BY attachment_id", values
    )
    rows = [dict(zip(names, tuple(row), strict=True)) for row in found]
    return [{**row, "embeds": json.loads(row["embeds"])} for row in rows]


def rows_of(conn, doc_id: str) -> list[dict]:
    return _rows(conn, "WHERE doc_id=?", (doc_id,))


def in_version(row: dict, seq: int) -> bool:
    end = row["end_version"]
    return row["first_version"] <= seq and (end is None or seq < end)


def by_name(rows: Iterable[dict]) -> dict[str, dict]:
    return {fold(row["name"]): row for row in rows}


def _project(view) -> dict:
    """The rows and the version numbers of every document that has attachments.

    The web server keeps them until a store changes: each picture of a page is one
    request, which then opens no store."""
    shared = view.cache.get("_cached_project")
    if "attachments" not in view.cache and shared is not None and shared.attachments:
        view.cache["attachments"] = shared.attachments
    if "attachments" not in view.cache:
        from expnote.research.annotation_store import amends_by_version
        from expnote.research.carriers import readonly_conn

        rows: dict[str, list[dict]] = {}
        versions: dict[str, list[tuple[int, str]]] = {}
        current: dict[str, int] = {}
        with readonly_conn(view.project_id) as conn:
            for row in _rows(conn) if conn else ():
                rows.setdefault(row["doc_id"], []).append(row)
            if rows:
                have = "WHERE doc_id IN (SELECT doc_id FROM doc_attachments)"
                for doc_id, seq in conn.execute(
                    f"SELECT doc_id, current_version_seq FROM discussion_docs {have}"
                ):
                    current[doc_id] = int(seq or 1)
                versions = {doc_id: [] for doc_id in rows}
                for doc_id, seq, sha in conn.execute(
                    f"SELECT doc_id, version_seq, sha256 FROM doc_versions {have} "
                    "ORDER BY version_seq"
                ):
                    versions[doc_id].append((int(seq), sha))
                # The text an amendment gave a version is a text of that version.
                for (doc_id, seq), fixes in amends_by_version(conn, rows).items():
                    versions[doc_id] += [(seq, a["sha256"]) for a in fixes]
                for listed in versions.values():
                    listed.sort(key=lambda item: item[0])
        view.cache["attachments"] = {
            "rows": rows, "versions": versions, "current": current
        }  # fmt: skip
        if shared is not None:
            shared.attachments = view.cache["attachments"]
    return view.cache["attachments"]


def page_files(
    view, doc_id: str | None, *, version=None, sha256: str | None = None
) -> dict[str, dict]:
    """`{folded name: row}`: the attachments a page shows, `{}` when it has none.

    Default: the current version. `version` is a version number and `sha256` the hash
    of a text: the current version when it has that text, else its last version, else
    the text kept outside the versions."""
    known = _project(view)
    rows = known["rows"].get(doc_id)
    if not rows:
        return {}
    current = known["current"][doc_id]
    if sha256 is not None and version is None:
        having = [seq for seq, sha in known["versions"][doc_id] if sha == sha256]
        if not having:
            return placed_files(view, doc_id, f"text:{sha256}")
        version = current if current in having else having[-1]
    if version is None or int(version) == current:
        return by_name(r for r in rows if r["removed_at"] is None)
    return by_name(r for r in rows if in_version(r, int(version)))


def placed_files(view, doc_id: str | None, place: str) -> dict[str, dict]:
    """The attachments of a text of the document that is none of its versions."""
    rows = _project(view)["rows"].get(doc_id, [])
    return by_name(r for r in rows if r["place"] == place)


def decision_files(view, number: int) -> dict[str, dict]:
    """The attachments of the texts of a decision, kept with its plan page."""
    for doc_id in _project(view)["rows"]:
        if files := placed_files(view, doc_id, f"decision:{number}"):
            return files
    return {}


def is_old_version(view, doc_id: str | None, version: int | None) -> bool:
    """Whether `version` (None: the current one) is an earlier one of the document."""
    current = _project(view)["current"].get(doc_id)
    return version is not None and current is not None and int(version) != current


def text_files(view, sha256: str) -> dict[str, dict]:
    """The attachments of the text with this hash: of a document version, else of a
    text kept outside the versions."""
    for doc_id in _project(view)["rows"]:
        if files := page_files(view, doc_id, sha256=sha256):
            return files
    return {}


def revision_files(view, doc_id: str | None, sha256: str, recorded=None) -> dict:
    """The attachments of the registered or submitted text `sha256` of a document.

    A text that is no version of the document has the ones kept for it, then the files
    that its record names, then the document's own. `recorded` (file key -> sha256) is
    that record: an attachment with other bytes than it has for the file name is not
    the figure of this text."""
    known = _project(view)
    if any(sha == sha256 for _, sha in known["versions"].get(doc_id, ())):
        return page_files(view, doc_id, sha256=sha256)
    recorded = recorded or {}
    shas: dict[str, set[str]] = {}
    for key, sha in recorded.items():
        shas.setdefault(basename(key), set()).add(sha)
    own: dict[str, dict] = {}
    rows = [r for r in known["rows"].get(doc_id, []) if not r["place"]]
    for row in sorted(rows, key=lambda r: r["removed_at"] is None):
        wanted = shas.get(basename(row["name"]))
        if wanted is None or row["sha256"] in wanted:
            own[fold(row["name"])] = row
    files = {**own, **recorded_files(view, recorded)}
    placed = text_files(view, sha256)
    # A path has one file: the one kept for the text comes before the page's.
    return {**placed, **{k: v for k, v in files.items() if k not in placed}}


def recorded_files(view, files: dict[str, str]) -> dict[str, dict]:
    """The attachments that the record `files` (file key -> sha256) of a registered
    text names, with the paths by which the page embedded them."""
    known, found = _project(view)["rows"], []
    for key, sha in files.items():
        if not key.startswith(KEY_PREFIX):
            continue
        page, _, name = key.removeprefix(KEY_PREFIX).partition("/")
        found += [
            row
            for doc_id in page_ids(view, page)
            for row in known.get(doc_id, [])
            if fold(row["name"]) == fold(name) and row["sha256"] == sha
        ]
    return by_name(found)


def stored_row(view, page: str, name: str, sha256: str | None) -> dict | None:
    """The row of a web address: the live one, or any that has `sha256`."""
    from expnote.research.plan_ids import note_of_id

    rows = _project(view)["rows"]
    if page not in rows:
        note = note_of_id(view, page)
        page = note.doc_id if note else page
    hits = [
        row
        for row in rows.get(page, [])
        if fold(row["name"]) == fold(name)
        and (row["sha256"] == sha256 if sha256 else row["removed_at"] is None)
    ]
    return hits[-1] if hits else None


def embed_path(name: str) -> str:
    """An embedded path as `embeds` records it: NFC, `/`, no `.` or inner `..`."""
    return nfc(posixpath.normpath(name.strip().replace("\\", "/")))


def lookup(files: dict[str, dict] | None, name: str) -> dict | None:
    """The attachment that an embed of the path `name` shows: the one recorded for
    that path, else the one called exactly so. A file of the same file name under
    another path is another file."""
    if not files or not name.strip():
        return None
    path = embed_path(name)
    if row := _by_embed(files.values(), path):
        return row
    row = files.get(fold(path)) or files.get(fold(path.replace("../", "").lstrip("/")))
    if row and (fold(row["name"]) == fold(path) or not row.get("embeds")):
        return row
    return None


def _by_embed(rows: Iterable[dict], path: str) -> dict | None:
    wanted = fold(path)
    return next(
        (r for r in rows if wanted in map(fold, r.get("embeds") or ())), None
    )


def blob(project_id: str, sha256: str) -> Path | None:
    """The stored bytes, or None when this machine does not have them unchanged."""
    path = assets_dir(project_id) / sha256
    return path if blob_state(path) == "ok" else None


_HASHED: dict[Path, tuple[tuple, str]] = {}


def file_sha(path: Path, *, fresh=False) -> str:
    """The SHA-256 of a regular file, hashed once while its size and times stay the
    same (`fresh`: always). `FileNotFoundError` when it is no regular file."""
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise FileNotFoundError(path)
    stamp = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    known = _HASHED.get(path)
    if fresh or known is None or known[0] != stamp:
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        known = _HASHED[path] = (stamp, sha)
    return known[1]


def blob_state(path: Path, *, fresh=False) -> str:
    """`ok`, `missing` or `corrupt`: a stored file is named by its SHA-256."""
    try:
        return "ok" if file_sha(path, fresh=fresh) == path.name else "corrupt"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "corrupt"


def bytes_missing(name: str) -> ResearchError:
    return ResearchError(
        "ATTACHMENT_BYTES_MISSING",
        f"the stored file of {name} is missing or damaged on this machine",
        exit_code=5,
        remediation="`expnote attach verify <project>` lists such files; restore them "
        "with `expnote backup pull`, or attach the file again",
    )


def url(project_id: str, row: dict) -> str:
    from expnote.research.render import api_base

    where = f"{quote(row['doc_id'], safe='')}/{quote(row['name'])}"
    return f"{api_base(project_id)}/attachments/{where}?sha256={row['sha256']}"


def as_dict(row: dict, *, project_id: str | None = None) -> dict:
    out = {
        "name": row["name"],
        "role": row["role"],
        "size": row["size"],
        "mediaType": row["media_type"],
        "sha256": row["sha256"],
        "firstVersion": row["first_version"],
        "endVersion": row["end_version"],
        "addedAt": row["added_at"],
        "addedBy": row["added_by"],
        "removedAt": row["removed_at"],
        "embeds": row["embeds"],
        **({"place": row["place"]} if row["place"] else {}),
    }
    if project_id is not None:
        out["href"] = url(project_id, row)
        out["available"] = blob(project_id, row["sha256"]) is not None
    return out


def listing(view, doc_id: str | None, *, version=None, sha256=None) -> list[dict]:
    """The "Attachments" list of a page in the Web UI."""
    rows = page_files(view, doc_id, version=version, sha256=sha256).values()
    return [
        as_dict(row, project_id=view.project_id)
        for row in sorted(rows, key=lambda r: (ROLES.index(r["role"]), fold(r["name"])))
    ]


def receipt_key(row: dict) -> str:
    return f"{KEY_PREFIX}{row['doc_id']}/{row['name']}"


# ---- the images a text embeds -------------------------------------------------------


def image_names(text: str) -> list[str]:
    """The images `text` shows or lists as `figures`, as it writes their paths: what
    the renderer of its page asks for."""
    from expnote.research.render import embedded_files

    return list(embedded_files(text).images)


def beside(resolved, base: Path | None, name: str) -> Path | None:
    """The file `name` next to the source text (in `base`), never one outside the
    source's folder, the project's state or the vault."""
    if base is None or name.startswith("/"):
        return None
    path = (base / name).resolve()
    roots = (base, resolved.material_dir, resolved.vault_root)
    inside = any(root and path.is_relative_to(root.resolve()) for root in roots)
    return path if inside and path.is_file() else None


def indexed(view, name: str, source: Path | None = None) -> tuple[Path | None, tuple]:
    """The file of the project's images folder, state directory or vault, and the
    `render.differing` files that the name can also mean."""
    from expnote.research.render import attachment_hits, differing

    hits = attachment_hits(view, name, source)
    path = view.context.resolved.physical_path(hits[0][1]) if hits else None
    if path is None or not path.is_file():
        return None, ()
    return path, tuple(differing(view, name, hits))


def find_images(
    view,
    names: Iterable[str],
    *,
    base: Path | None = None,
    source: Path | None = None,
    known: dict[str, tuple[Path, str]] | None = None,
) -> tuple[Files, list[str]]:
    """The local files of the images a text names, and the names without one.

    A file next to the source text comes first, then what the publication already
    resolved (`known`: name -> path, and the name the author wrote), then the index."""
    names = list(names)
    files, missing = Files(embeds=names), []
    for name in names:
        near = beside(view.context.resolved, base, name)
        found, written = (known or {}).get(name, (None, name))
        path, others = near or found, ()
        if path is None:
            path, others = indexed(view, name, source)
        if path is None:
            missing.append(name)
        else:
            embeds = tuple(dict.fromkeys(map(embed_path, (name, written))))
            file = read_file(name, path, beside=near is not None)
            files.append(dataclasses.replace(file, embeds=embeds, differing=others))
    return files, missing


# ---- names --------------------------------------------------------------------------


def basename(name: str) -> str:
    return fold(PurePosixPath(name).name)


def free_name(embeds: Iterable[str], sha256: str, free) -> str:
    """The attachment name of a file that a text embeds as `embeds`: the file name,
    else the whole path, else the file name in a folder of its own, the first one for
    which `free(name)` holds. The file name always stays: a receipt compares it."""
    paths = [clean_name(path) for path in embeds]
    name = PurePosixPath(paths[0]).name
    for choice in (name, *paths, f"{sha256[:8]}/{name}"):
        if PurePosixPath(choice).name == name and free(choice):
            return choice
    return f"{sha256}/{name}"


def is_bare(embeds: Iterable[str]) -> bool:
    return any("/" not in path for path in embeds)


@dataclasses.dataclass
class Planned:
    """What writing the files of a text does to the attachments of its page."""

    changes: list[tuple[File, dict | None]]  # (file with its name, row it replaces)
    kept: list[tuple[File, dict]]  # a found file that does not replace the row
    embeds: list[tuple[dict, list[str]]]  # rows whose paths change
    restored: list[tuple[File, dict]]  # attached, but its stored bytes are bad


def plan_files(rows: list[dict], files: list[File], *, keep=False) -> Planned:
    """Which of `files` are attached under which name, and what they replace.

    An embed that has an attachment keeps it, unless its file was named by the author
    (`beside`); with `keep` (an edit that is not a publication) always. Two files that
    differ never share a name."""
    live = [r for r in rows if r["removed_at"] is None]
    out = Planned([], [], [], [])
    paths: dict[int, list[str]] = {r["attachment_id"]: list(r["embeds"]) for r in live}
    text = {fold(embed_path(e)) for e in getattr(files, "embeds", ())}

    def used(row) -> set[str]:
        return {fold(p) for p in paths[row["attachment_id"]]} & text

    def add(row, embeds) -> None:
        held = paths[row["attachment_id"]]
        held += [e for e in embeds if fold(e) not in map(fold, held)]

    asked: dict[int, list[File]] = {}
    new: list[File] = []
    for file in files:
        if file.embeds is None:
            row = next((r for r in live if fold(r["name"]) == fold(file.name)), None)
            if row is None or row["sha256"] != file.sha256:
                embeds = tuple(row["embeds"]) if row else ()
                file = dataclasses.replace(file, embeds=embeds)
                out.changes.append((file, row))
            else:
                out.restored.append((file, row))
            continue
        row = next(filter(None, (_by_embed(live, e) for e in file.embeds)), None)
        if row is None:  # called so, unless that file is embedded by another path
            called = (lookup(by_name(live), e) for e in file.embeds)
            row = next((r for r in called if r and not used(r)), None)
        if row is None:
            new.append(file)
        elif row["sha256"] == file.sha256:
            add(row, file.embeds)
            out.restored.append((file, row))
        elif file.beside and not keep:
            asked.setdefault(row["attachment_id"], []).append(file)
        else:
            add(row, file.embeds)
            out.kept.append((file, row))
    for row in live:
        wanted = asked.get(row["attachment_id"])
        if not wanted:
            continue
        moved = {fold(e) for f in wanted for e in f.embeds}
        same = [f for f in wanted if f.sha256 == wanted[0].sha256]
        if used(row) - moved:  # another embed still shows the old file
            same = []
        new += [f for f in wanted if f not in same]
        gone = {fold(e) for f in wanted if f not in same for e in f.embeds}
        held = [p for p in paths[row["attachment_id"]] if fold(p) not in gone]
        paths[row["attachment_id"]] = held
        if same:
            add(row, [e for f in same for e in f.embeds])
            embeds = tuple(paths[row["attachment_id"]])
            out.changes.append(
                (dataclasses.replace(same[0], name=row["name"], embeds=embeds), row)
            )
    replaced = {old["attachment_id"] for _, old in out.changes if old}
    groups: dict[tuple[str, str], list[File]] = {}
    for file in new:
        if twin := _twin(live, asked, file):  # one more path of an attached file
            add(twin, file.embeds)
            out.restored.append((file, twin))
            continue
        groups.setdefault((file.sha256, basename(file.embeds[0])), []).append(file)
    taken = {fold(r["name"]) for r in live} | {fold(f.name) for f, _ in out.changes}
    for group in sorted(
        groups.values(), key=lambda g: not any(is_bare(f.embeds) for f in g)
    ):
        embeds = tuple(dict.fromkeys(e for f in group for e in f.embeds))
        name = free_name(embeds, group[0].sha256, lambda n: fold(n) not in taken)
        taken.add(fold(name))
        out.changes.append(
            (dataclasses.replace(group[0], name=name, embeds=embeds), None)
        )
    out.embeds = [
        (row, paths[row["attachment_id"]])
        for row in live
        if row["attachment_id"] not in replaced
        and paths[row["attachment_id"]] != row["embeds"]
    ]
    return out


def _twin(live, asked, file: File) -> dict | None:
    """The attachment with the bytes and the file name of `file`."""
    return next(
        (
            row
            for row in live
            if row["sha256"] == file.sha256
            and row["attachment_id"] not in asked
            and basename(row["name"]) == basename(file.embeds[0])
        ),
        None,
    )


def collisions(shown: Iterable[tuple[str, str, str]]) -> list[dict]:
    """The file names that more than one file of a page has, from `(embed, attachment
    name, sha256)`: `[{fileName, files: [{embed, name, sha256}]}]`."""
    groups: dict[str, dict[tuple, None]] = {}
    for embed, name, sha in shown:
        groups.setdefault(PurePosixPath(name).name, {})[(embed, name, sha)] = None
    return [
        {
            "fileName": file_name,
            "files": [{"embed": e, "name": n, "sha256": s} for e, n, s in group],
        }
        for file_name, group in groups.items()
        if len({sha for _, _, sha in group}) > 1
    ]


def candidates(files: Iterable[tuple[str, str | None]]) -> str:
    """`render.differing` files as a message lists them."""
    return ", ".join(f"{rel} (sha256 {sha or 'unreadable'})" for rel, sha in files)


def planned_collisions(rows, planned: Planned) -> list[dict]:
    """`collisions` of the page after `planned`, when it adds or replaces a file."""
    if not planned.changes:
        return []
    replaced = {old["attachment_id"] for _, old in planned.changes if old}
    after = [r for r in rows if r["removed_at"] is None]
    names = {basename(f.name) for f, _ in planned.changes}
    shown = [
        (e, r["name"], r["sha256"])
        for r in after
        if r["attachment_id"] not in replaced
        for e in r["embeds"] or [r["name"]]
    ]
    shown += [(e, f.name, f.sha256) for f, _ in planned.changes
              for e in f.embeds or [f.name]]  # fmt: skip
    return [c for c in collisions(shown) if fold(c["fileName"]) in names]


def file_warnings(doc_id: str | None, planned: Planned) -> list[dict]:
    """One warning per file that was found but does not replace an attachment, and per
    attached file that is one of several different ones of its name."""
    return [
        {
            "code": "ATTACHMENT_KEPT",
            "message": f"{doc_id or 'the page'}: {file.embeds[0]} keeps its attachment "
            f"{row['name']} (sha256 {row['sha256']}); {file.path} has other content "
            f"(sha256 {file.sha256}) and is not next to the text. To use it, run "
            f"`expnote attach add {doc_id or '<page>'} <file> --name {row['name']}`",
        }
        for file, row in planned.kept
    ] + [
        {
            "code": "ATTACHMENT_AMBIGUOUS",
            "message": f"{doc_id or 'the page'}: {file.embeds[0]} names different "
            f"files: {candidates(file.differing)}; {file.path} is attached. To use "
            f"another, run `expnote attach add {doc_id or '<page>'} <file> "
            f"--name {file.name}`",
        }
        for file, _ in planned.changes
        if file.differing
    ]


# ---- writing (the caller holds the store transaction) -------------------------------


def current_version(conn, doc_id: str) -> int:
    row = conn.execute(
        "SELECT current_version_seq FROM discussion_docs WHERE doc_id=?", (doc_id,)
    ).fetchone()
    return int(row[0] or 1)


def save_blob(project_id: str, file: File) -> None:
    from expnote.research.layout import atomic_bytes
    from expnote.research.writeback import cas_mismatch

    target = assets_dir(project_id) / file.sha256
    if target.is_file():
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == file.sha256:
                return
    raw = file.path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != file.sha256:
        raise cas_mismatch(file.path, file.sha256, sha)
    atomic_bytes(target, raw)


def insert_row(
    store, doc_id, file: File, first, actor, *, end=None, at=None, place=None
) -> None:
    at = at or now_iso()
    store.conn.execute(
        "INSERT INTO doc_attachments(doc_id, name, sha256, size, media_type, role, "
        "first_version, end_version, added_at, added_by, removed_at, embeds, place) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            doc_id, file.name, file.sha256, file.size, media_type(file.name),
            file.role, first, end, at, actor, None if end is None else at,
            json.dumps(file.embeds or (), ensure_ascii=False), place,
        ),
    )  # fmt: skip


def _retire(store, row: dict, end: int) -> None:
    store.conn.execute(
        "UPDATE doc_attachments SET end_version=?, removed_at=? WHERE attachment_id=?",
        (end, now_iso(), row["attachment_id"]),
    )


def pending(view, doc_id: str | None, files: list[File]) -> Planned:
    """What a publication of the page does with `files`."""
    return plan_files(_project(view)["rows"].get(doc_id, []), files)


def change_dict(file: File, old: dict | None) -> dict:
    return {
        "name": file.name,
        "role": file.role,
        "size": file.size,
        "sha256": file.sha256,
        "action": "replace" if old else "add",
        "embeds": list(file.embeds or ()),
        **({"replaces": old["sha256"]} if old else {}),
    }


def register(
    store, project_id: str, doc_id: str, files: list[File], *, actor: str,
    new_version: bool, keep: bool = False,
) -> list[dict]:  # fmt: skip
    """Attach `files` to a document and say what changed (`[]`: nothing).

    `new_version`: this write made the current version, so a replaced file belongs to
    the versions before it; otherwise the current version, once superseded, keeps the
    replaced file."""
    current = current_version(store.conn, doc_id)
    after = current if new_version else current + 1
    changes = []
    rows = rows_of(store.conn, doc_id)
    planned = plan_files(rows, files, keep=keep)
    on_disk = str(store.path) != ":memory:"  # a preview runs on a copy in memory
    for row, embeds in planned.embeds:
        _set_embeds(store, rows, row, embeds, after)
    for file, old in planned.changes:
        if old:
            _retire(store, old, after)
        if on_disk:
            save_blob(project_id, file)
        insert_row(store, doc_id, file, after if old else current, actor)
        changes.append(change_dict(file, old))
    for file, row in planned.restored:
        if blob(project_id, row["sha256"]) is None:
            if on_disk:
                save_blob(project_id, file)
            file = dataclasses.replace(
                file, name=row["name"], role=row["role"], embeds=tuple(row["embeds"])
            )
            changes.append({**change_dict(file, None), "action": "restore"})
    if changes:
        store.event("doc", doc_id, "attach", None, {"files": changes}, actor=actor)
    return changes


def _set_embeds(store, rows, row: dict, embeds: list[str], after: int) -> None:
    """Record the paths of a live row. Earlier versions share the row, so it is split
    when a path leaves it, or when they show another file by a path that joins."""
    joined = {fold(e) for e in embeds} - {fold(e) for e in row["embeds"]}
    left = {fold(e) for e in row["embeds"]} - {fold(e) for e in embeds}
    others = {
        fold(e)
        for r in rows
        if r["attachment_id"] != row["attachment_id"] and not r["place"]
        for e in r["embeds"]
    }
    if (left or joined & others) and row["first_version"] < after:
        _retire(store, row, after)
        store.conn.execute(
            "INSERT INTO doc_attachments(doc_id, name, sha256, size, media_type, role, "
            "first_version, added_at, added_by, embeds) "
            "SELECT doc_id, name, sha256, size, media_type, role, ?, added_at, "
            "added_by, ? FROM doc_attachments WHERE attachment_id=?",
            (after, json.dumps(embeds, ensure_ascii=False), row["attachment_id"]),
        )
        return
    store.conn.execute(
        "UPDATE doc_attachments SET embeds=? WHERE attachment_id=?",
        (json.dumps(embeds, ensure_ascii=False), row["attachment_id"]),
    )


def missing_command(doc_id: str | None, name: str) -> str:
    """How to attach a file for the embedded path `name` by hand."""
    path = clean_name(embed_path(name))
    shown = f" --name {shlex.quote(path)}" if "/" in path else ""
    return f"expnote attach add {doc_id or '<page>'} <file>{shown}"


def attach_text(
    store, context, doc_id: str, raw: bytes, *, actor: str, new_version=True,
    before: bytes | None = None, view=None,
) -> dict:  # fmt: skip
    """Attach the images of a text that was just written as the current version:
    `{attachments: [...], nameCollisions: [...], _warnings: [...]}`, each only when
    there is one.

    `raw` is a publication, whose files replace the ones of the same name. With
    `before`, the text it was edited from, only the images the edit adds are
    attached, and none is replaced."""
    from expnote.research.view import open_view

    embeds = names = image_names(raw.decode("utf-8-sig"))
    if before is not None:
        old = image_names(before.decode("utf-8-sig"))
        names = [name for name in names if name not in old]
    if not names:
        return {}
    with contextlib.nullcontext(view) if view else open_view(context=context) as seen:
        folder = getattr(raw, "folder", None)
        files, missing = find_images(seen, names, base=folder)
    files.embeds = embeds
    rows = rows_of(store.conn, doc_id)
    planned = plan_files(rows, files, keep=before is not None)
    changes = register(
        store, context.entry.id, doc_id, files, actor=actor, new_version=new_version,
        keep=before is not None,
    )  # fmt: skip
    live = by_name(r for r in rows_of(store.conn, doc_id) if r["removed_at"] is None)
    missing = [name for name in missing if not lookup(live, name)]
    out = {}
    if changes:
        out["attachments"] = [{**change, "docId": doc_id} for change in changes]
        if found := planned_collisions(rows, planned):
            out["nameCollisions"] = [{**item, "docId": doc_id} for item in found]
    warnings = file_warnings(doc_id, planned) + [
        {
            "code": "IMAGE_UNRESOLVED",
            "message": f"{doc_id}: no file for {name}; put it next to the text, "
            f"or run `{missing_command(doc_id, name)}`",
        }
        for name in missing
    ]
    if warnings:
        out["_warnings"] = warnings
    return out


def remove(store, doc_id: str, name: str, *, actor: str) -> dict:
    live = by_name(r for r in rows_of(store.conn, doc_id) if r["removed_at"] is None)
    row = live.get(fold(name))
    if row is None:
        raise ResearchError(
            "NOT_FOUND",
            f"{doc_id} has no attachment {name!r}",
            exit_code=3,
            remediation=f"expnote attach list {doc_id}",
        )
    _retire(store, row, current_version(store.conn, doc_id) + 1)
    facts = {"name": row["name"], "sha256": row["sha256"]}
    store.event("doc", doc_id, "detach", facts, None, actor=actor)
    return {**facts, "role": row["role"], "size": row["size"], "action": "remove"}


def attach_to_changes(view, changes) -> dict:
    """Fill in the images that planned page writes attach, and report them:
    `{attachments, nameCollisions, warnings}`.

    A publication names its files (`Change.attachments`) and gives its own warnings.
    Any other write attaches only the images its edit adds to the text, and replaces
    nothing."""
    from expnote.research.edits import decode_note

    report = {"attachments": [], "nameCollisions": [], "warnings": []}
    for change in changes:
        if change.carrier != "sqlite":
            continue
        rows = _project(view)["rows"].get(change.doc_id, [])
        edited = change.attachments is None
        if edited:
            change.attach_keep = True
            before = image_names(decode_note(change.before)[0]) if change.before else ()
            embeds = image_names(decode_note(change.after)[0])
            names = [name for name in embeds if name not in before]
            change.attachments = find_images(view, names)[0] if names else Files()
            change.attachments.embeds = embeds
        planned = plan_files(rows, change.attachments, keep=change.attach_keep)
        report["attachments"] += [
            {**change_dict(file, old), "docId": change.doc_id}
            for file, old in planned.changes
        ]
        report["nameCollisions"] += [
            {**item, "docId": change.doc_id}
            for item in planned_collisions(rows, planned)
        ]
        if edited:
            report["warnings"] += file_warnings(change.doc_id, planned)
    return report


# ---- pages and commands -------------------------------------------------------------


def page_id(view, page: str) -> str:
    """The stored document `page` names: by its id, a replaced id, a plan-owned id or
    a stem. A page kept as a file has no attachments."""
    from expnote.research import doc_ids
    from expnote.research.carriers import readonly_conn
    from expnote.research.plan_ids import note_of_id
    from expnote.research.refs import shared_resolver

    note = note_of_id(view, page) or view.snapshot.note(page)
    with readonly_conn(view.project_id) as conn:
        doc_id = note.doc_id if note is not None else None
        if note is None and conn is not None:
            doc_id = doc_ids.current_id(conn, page)
        if note is None and doc_id is None:  # a plan or result by its own id
            resolver = shared_resolver(view)
            found = resolver.resolve(page)
            note = resolver.effective_note(found.source) if found.source else None
            doc_id = note.doc_id if note is not None else None
        row = (
            conn.execute(
                "SELECT topic_id, carrier FROM discussion_docs WHERE doc_id=?",
                (doc_id,),
            ).fetchone()
            if conn is not None and doc_id
            else None
        )
    if row is not None and (row[0] is not None or row[1] == "sqlite"):
        return doc_id
    if row is None and note is None:
        raise ResearchError("NOT_FOUND", f"no page {page!r}", exit_code=3)
    raise ResearchError(
        "ATTACHMENT_PAGE",
        f"{page} is a file in the vault; only a page that expnote stores has "
        "attachments",
        exit_code=2,
        remediation="expnote project carrier --to sqlite",
    )


@contextlib.contextmanager
def _write(view, actor):
    """The project's write lock and one store transaction: `(ctx, store)`."""
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.writeback import WriteContext, write_lock

    ctx = WriteContext.for_project(view.context, actor)
    with write_lock(ctx), AnnotationStore.open(view.project_id) as store:
        store.actor = ctx.actor
        with store.transaction():
            yield ctx, store


def change_page(view, page: str, command: str, act, *, apply, confirm, actor=None):
    """Run `act(store, doc_id, actor) -> changes` as a dry run or for real."""
    from expnote.research.envelope import CommandResult
    from expnote.research.project_ids import _memory_copy
    from expnote.research.writeback import WriteContext, _append_audit

    doc_id = page_id(view, page)
    data = {"docId": doc_id, "applied": False, "dryRun": False}
    meta = {"project": view.project_id}
    if not apply:
        with _memory_copy(view.project_id) as store, store.transaction():
            who = WriteContext.for_project(view.context, actor).actor
            data["attachments"] = act(store, doc_id, who)
        if not data["attachments"]:
            return CommandResult(data, meta=meta)
        data.update(dryRun=True, confirmCommand=confirm)
        return CommandResult(data, meta=meta, exit_code=4)
    with _write(view, actor) as (ctx, store):
        data["attachments"] = act(store, doc_id, ctx.actor)
    if data["attachments"]:
        data["applied"] = True
        _append_audit(
            ctx,
            {
                "command": command,
                "op": command.replace(" ", "-"),
                "path": "annotations.sqlite",
                "address": f"doc_attachments:{doc_id}",
                "authorization": None,
                "docId": doc_id,
                "attachments": data["attachments"],
            },
        )
        warnings = sync_export(view.context, ctx, command)
        return CommandResult(data, warnings, meta)
    return CommandResult(data, meta=meta)


def sync_export(context, ctx, command: str, what="the attachments are") -> list[dict]:
    """Bring the export of the store up to date after a change of attachments, which
    are part of it like the pages; the warnings of a failure."""
    from expnote.research import annotation_export, annotation_store, discussions

    target = discussions.annotations_export_path(context)
    try:
        with annotation_store.AnnotationStore.open(context.entry.id) as store:
            annotation_export.sync_export(store, ctx, target, command=command)
    except (ResearchError, OSError, sqlite3.Error) as error:
        message = f"{what} changed; the export is not: {error}"
        return [{"code": "EXPORT_FAILED", "message": message}]
    return []


def add_files(view, page, paths: list[Path], *, name=None, role=None, **options):
    if name is not None and len(paths) != 1:
        raise ResearchError(
            "USAGE_BAD_OPTION", "--name goes with one file", exit_code=2
        )
    if role is not None and role not in ROLES:
        raise ResearchError(
            "USAGE_BAD_VALUE", f"--role is one of {', '.join(ROLES)}", exit_code=2
        )
    if name is not None and clean_name(name) != nfc(name):
        raise ResearchError(
            "USAGE_BAD_VALUE", f"{name!r} is not a plain file name", exit_code=2
        )
    files = [
        read_file(clean_name(name or path.name), path, role, beside=True)
        for path in paths
    ]
    if len({fold(f.name) for f in files}) != len(files):
        raise ResearchError(
            "USAGE_BAD_VALUE",
            "two of the files have the same name",
            exit_code=2,
            remediation="attach them one at a time with --name",
        )
    return change_page(
        view, page, "attach add",
        lambda store, doc_id, actor: register(
            store, view.project_id, doc_id, files, actor=actor, new_version=False
        ),
        **options,
    )  # fmt: skip


def remove_file(view, page, name, **options):
    return change_page(
        view, page, "attach remove",
        lambda store, doc_id, actor: [remove(store, doc_id, name, actor=actor)],
        **options,
    )  # fmt: skip


def list_files(view, page, *, all_rows=False) -> dict:
    doc_id = page_id(view, page)
    rows = _project(view)["rows"].get(doc_id, [])
    shown = [r for r in rows if all_rows or r["removed_at"] is None]
    shown.sort(key=lambda r: (fold(r["name"]), r["attachment_id"]))
    items = [as_dict(row, project_id=view.project_id) for row in shown]
    return {"docId": doc_id, "attachments": items, "count": len(items)}


def export_files(view, page, to: Path, *, name=None) -> dict:
    """Copy the live attachments into `to`; an existing different file is refused."""
    from expnote.research.writeback import _create_no_clobber

    doc_id = page_id(view, page)
    files = page_files(view, doc_id)
    if name is not None:
        row = files.get(fold(name))
        files = {name: row} if row else {}
    if not files:
        raise ResearchError(
            "NOT_FOUND",
            f"{doc_id} has no attachment" + (f" {name!r}" if name else ""),
            exit_code=3,
        )
    planned = []
    for row in files.values():
        source = blob(view.project_id, row["sha256"])
        if source is None:
            raise bytes_missing(row["name"])
        target = to / row["name"]
        if not target.resolve().is_relative_to(to.resolve()):
            raise ResearchError("USAGE_BAD_VALUE", row["name"], exit_code=2)
        raw = source.read_bytes()
        same = target.is_file() and target.read_bytes() == raw
        if target.exists() and not same:
            raise ResearchError(
                "TARGET_EXISTS",
                f"{target} exists with other content",
                exit_code=5,
                remediation="choose another --to directory",
            )
        planned.append((target, raw, same, row))
    for target, raw, same, _ in planned:
        if not same:
            _create_no_clobber(target, raw)
    return {
        "docId": doc_id,
        "to": str(to),
        "files": [
            {"name": row["name"], "path": str(target), "sha256": row["sha256"]}
            for target, _, _, row in planned
        ],
    }


# ---- the stored bytes ---------------------------------------------------------------


def referenced(conn, project_id: str) -> dict[str, list[str]]:
    """`{sha256: [who needs it]}`: every stored file that an attachment row, live or
    not, or a registered snapshot refers to. `conn`: the store, or None."""
    from expnote.research.workflow import read_state, snapshot_files

    needed: dict[str, dict[str, None]] = {}
    for row in _rows(conn) if conn is not None else ():
        where = row["place"] or f"v{row['first_version']}" + (
            f"-v{row['end_version'] - 1}" if row["end_version"] else "-"
        )
        user = f"{row['doc_id']}/{row['name']} {where}"
        needed.setdefault(row["sha256"], {})[user] = None
    states, _ = read_state(project_id)
    for ident, state in states.items():
        for revision, key, sha in snapshot_files(state):
            user = f"{ident} revision {revision[:12]}: {key}"
            needed.setdefault(sha, {})[user] = None
    return {sha: list(users) for sha, users in needed.items()}


def verify(project: str):
    """`attach verify`: hash every stored file again. Reads only; exit 1 on a fault."""
    from expnote.research.carriers import readonly_conn
    from expnote.research.envelope import CommandResult
    from expnote.research.registry import open_project

    project_id = open_project(project).entry.id
    with readonly_conn(project_id) as conn:
        needed = referenced(conn, project_id)
    faults: dict[str, list[dict]] = {"missing": [], "corrupt": []}
    for sha in sorted(needed):
        state = blob_state(assets_dir(project_id) / sha, fresh=True)
        if state != "ok":
            faults[state].append({"sha256": sha, "usedBy": needed[sha]})
    bad = len(faults["missing"]) + len(faults["corrupt"])
    data = {
        "project": project_id, "checked": len(needed), "ok": len(needed) - bad, **faults
    }  # fmt: skip
    return CommandResult(data, meta={"project": project_id}, exit_code=int(bad > 0))

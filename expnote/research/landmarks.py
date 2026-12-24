"""One-way Landmarks Markdown export: `expnote export landmarks`.

Writes the project's landmarks to a plain Markdown folder (an Obsidian vault
subfolder, a Notion import source, a Git repository): approved and later PLANs,
confirmed RES, the settled METHODOLOGY.md, pinned Analysis documents (Overview
Analysis notes and Runs DOCs), and an INDEX.md. EV notes join with
`--include-evidence`. Nothing is ever read back: SQLite stays the source of
truth, the export is a rendering.

    <dest>/INDEX.md
    <dest>/Plans/<ID>.md   Results/<ID>.md   Evidence/<ID>.md
    <dest>/Methodology/METHODOLOGY.md
    <dest>/Analysis/<ID>.md
    <dest>/_assets/<sha12>-<name>
    <dest>/.expnote-export/MANIFEST.json   (+ .export.lock)

Every note carries frontmatter (`aliases`, `expnote_ns`, `expnote_ref`,
`exported_at`), relative Markdown links and no `localhost` URL. The same
state with the same `--exported-at` writes the same bytes.

A file the user edited since the last export (its bytes match neither the
previous MANIFEST.json nor the newly generated text) is skipped with an
`EXPORT_DIVERGED` warning, unless `--force`. Files expnote did not write are
never touched or removed. Reading the sources never migrates or recovers a
store (`never_migrate`, a read-only preview store, `refuse_pending_recovery`).
The destination is one `flock` (`.expnote-export/.export.lock`) during
`--apply`; every file is written to a temporary sibling and renamed.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from expnote.path_guard import (
    PathGuardError,
    is_under,
    open_regular_nofollow,
    refuse_internal_homes,
    resolve_within,
)
from expnote.research.errors import ResearchError
from expnote.research.model import parse_note
from expnote.research.textkit import WIKILINK_RE, fold, link_stem, nfc, parse_link

PINS_META = "landmark_pins"
EXPORT_DIR = ".expnote-export"
MANIFEST_FILE = f"{EXPORT_DIR}/MANIFEST.json"
LOCK_FILE = f"{EXPORT_DIR}/.export.lock"
TEMP_SUFFIX = ".expnote-tmp"
SCHEMA_VERSION = 1

PLAN_STATUSES = frozenset({"approved", "running", "read-out", "confirmed", "closed"})
SECTIONS = ("Plans", "Results", "Methodology", "Analysis", "Evidence")
ASSET_EXTS = frozenset(
    "png jpg jpeg gif svg webp bmp pdf mp4 webm mov mp3 wav".split()
)
FILENAME_LIMIT = 80

_FENCE = re.compile(r"^\s*(```+|~~~+)")
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
_MD_LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^()\s]+)(?:\s+\"[^\"]*\")?\)")
_LOCAL_URL = re.compile(
    r"(?:https?://(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?::\d+)?|"
    r"(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0):\d+)(?:[/?#][^\s)>\]\"']*)?",
    re.I,
)
_AMBIGUOUS = object()
_DARWIN_SYS_LINKS = frozenset({"/var", "/tmp", "/etc"})
LOCAL_PLACEHOLDER = "(local URL omitted)"
_URL_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


# ---- errors ----------------------------------------------------------------------


def _refused(message: str, remediation: str | None = None) -> ResearchError:
    return ResearchError(
        "EXPORT_DEST_REFUSED",
        message,
        exit_code=2,
        remediation=remediation
        or "choose a dedicated folder outside the project, its figures folder "
        "and expnote's own folders (a subfolder of an Obsidian vault is fine)",
    )


def _unsafe(message: str) -> ResearchError:
    return ResearchError(
        "EXPORT_PATH_UNSAFE",
        message,
        exit_code=5,
        remediation="remove the symbolic link or other non-regular file from "
        "the destination folder",
    )


def _usage(message: str, code: str = "USAGE_BAD_OPTION") -> ResearchError:
    return ResearchError(code, message, exit_code=2)


# ---- the destination -------------------------------------------------------------


def check_dest(context, dest) -> Path:
    """The real path of `dest`, or `EXPORT_DEST_REFUSED`.

    A dedicated subfolder of the vault is fine. Refused: the project folder,
    the figures folder (equal, inside or above them), expnote's config and
    data homes, the user's home (or a folder holding it), a symbolic link and
    a file.
    """
    if dest is None or not str(dest).strip():
        raise _usage("--dest is required", "USAGE_MISSING_OPTION")
    if "\0" in str(dest):
        raise _refused("the destination contains a NUL byte")
    absolute = Path(os.path.abspath(Path(str(dest)).expanduser()))
    for ancestor in (absolute, *absolute.parents):
        if sys.platform == "darwin" and str(ancestor) in _DARWIN_SYS_LINKS:
            continue
        if os.path.islink(ancestor):
            raise _refused(f"{ancestor} is a symbolic link")
    real = Path(os.path.realpath(absolute))
    if real.exists() and not real.is_dir():
        raise _refused(f"{absolute} is not a directory")
    try:
        refuse_internal_homes(real)
    except PathGuardError as error:
        raise _refused(str(error)) from None
    home = Path(os.path.realpath(Path.home()))
    if is_under(home, real):
        raise _refused(f"{absolute} is the home folder or contains it")
    resolved = context.resolved
    protected = {
        "project folder": resolved.project_dir,
        "figures folder": resolved.images_dir,
        "material folder": resolved.material_dir,
    }
    if resolved.research_dir is not None:
        protected["research folder"] = resolved.research_dir
    from expnote.workspace import default_workspace_dir, resolve_workspace

    for ws in context.entry.workspaces:
        try:
            ws_dir = resolve_workspace(workspace=ws).workspace_dir
        except Exception:  # noqa: BLE001 - fall back to default workspace dir
            ws_dir = default_workspace_dir(ws)
        protected[f"workspace {ws}"] = ws_dir
    for name, path in protected.items():
        other = Path(os.path.realpath(path))
        if is_under(real, other) or is_under(other, real):
            raise _refused(f"{absolute} overlaps the {name} {path}")
    return real


# ---- text helpers ----------------------------------------------------------------


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def safe_stem(value: str) -> str:
    """A file stem: letters, digits, `_`, `.` and `-` only; never `/` or `..`."""
    stem = re.sub(r"[^\w.\-]+", "-", nfc(str(value or "")).strip(), flags=re.UNICODE)
    stem = re.sub(r"\.{2,}", ".", stem).strip("-.")
    return stem[:FILENAME_LIMIT].strip("-.") or "item"


def _scalar(value) -> str | None:
    if isinstance(value, str) and value.strip() and "[[" not in value:
        return " ".join(value.split())
    return None


def _yaml(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def scrub_local(text: str) -> str:
    return _LOCAL_URL.sub(LOCAL_PLACEHOLDER, text)


def _title_of(parsed, fallback: str) -> str:
    title = _scalar(parsed.fm.get("title"))
    if title:
        return title
    for line in parsed.body.splitlines():
        if line.startswith("# ") and line[2:].strip():
            return " ".join(line[2:].split())
    return fallback


# ---- items -----------------------------------------------------------------------


@dataclasses.dataclass
class Item:
    section: str
    ns: str
    ref: str
    title: str
    text: str
    status: str | None = None
    names: tuple[str, ...] = ()  # extra link names (stem, id)
    finder: object = None  # callable(name) -> (bytes, filename) | None
    rel: str = ""
    extra_fm: dict = dataclasses.field(default_factory=dict)


def note_item(view, note, section: str, ns: str, title_fallback: str) -> Item:
    """An exported note of the Overview (PLAN, RES, EV)."""
    ident = _scalar(note.get("id")) or note.stem
    parsed = parse_note(Path(note.stem + ".md"), note.stem + ".md", note.text)
    status = _scalar(note.get("status"))
    return Item(
        section=section,
        ns=ns,
        ref=ident,
        title=_title_of(parsed, title_fallback or note.stem),
        text=parsed.text,
        status=status,
        names=(note.stem, ident),
        finder=note_asset_finder(view, note=note),
        extra_fm=_clean_fm(parsed.fm),
    )


_FM_KEYS = ("id", "type", "status", "date", "created", "updated", "owner")


def _clean_fm(fm: dict) -> dict:
    out = {}
    for key in _FM_KEYS:
        value = _scalar(fm.get(key))
        if value:
            out[key] = value
    tags = fm.get("tags")
    if isinstance(tags, list):
        clean = sorted({t for t in tags if _scalar(t)})
        if clean:
            out["tags"] = clean
    aliases = fm.get("aliases")
    if isinstance(aliases, list):
        clean = [a for a in aliases if _scalar(a)]
        if clean:
            out["aliases"] = clean
    return out


# ---- assets ----------------------------------------------------------------------


def _asset_name_ok(name: str) -> bool:
    return (
        bool(name)
        and not name.startswith("/")
        and ".." not in PurePosixPath(name).parts
        and "\0" not in name
        and name.rsplit(".", 1)[-1].lower() in ASSET_EXTS
        and "." in name
    )


def _read_regular(path: Path) -> bytes | None:
    try:
        return open_regular_nofollow(path)
    except (PathGuardError, OSError):
        return None


def note_asset_finder(view, *, note=None, doc_id=None):
    """name -> (bytes, filename): what the page (`note`, or the document `doc_id`)
    shows, from its attachments, its registered figures or the project's folders."""
    from expnote.research import attachments, plan_ids
    from expnote.research.render import find_image

    attached = attachments.page_files(view, note.doc_id if note else doc_id)
    archived = plan_ids.registered_images(view, note) if note else None
    stored = attachments.assets_dir(view.project_id)

    resolved = view.context.resolved
    allowed_roots = [
        resolved.project_dir,
        resolved.images_dir,
        resolved.material_dir,
        *([resolved.research_dir] if resolved.research_dir is not None else []),
    ]

    def _safe_candidate(path: Path) -> Path | None:
        for base in allowed_roots:
            try:
                return resolve_within(base, path)
            except PathGuardError:
                continue
        return None

    def find(name: str):
        name = unquote(name).strip().replace("\\", "/")
        if not _asset_name_ok(name):
            return None
        found = find_image(view, name, None, archived, attached)
        candidates = []
        if found and found[0] is None:  # its stored bytes are lost: no other file
            return None
        if found and found[1].parent == stored:
            return found[1].read_bytes(), PurePosixPath(name).name
        if found:
            candidates.append(found[1])
        if not attached or "/" not in name:
            candidates.append(resolved.images_dir / PurePosixPath(name).name)
        for path in candidates:
            safe = _safe_candidate(path)
            if safe is None:
                continue
            raw = _read_regular(safe)
            if raw is not None:
                return raw, PurePosixPath(name).name
        return None

    return find


def workspace_asset_finder(workspace: str, doc_id: str):
    """name -> (bytes, filename) from `<workspace>/doc-assets/<doc id>/`."""
    from expnote.workspace import default_workspace_dir, resolve_workspace

    try:
        base = resolve_workspace(workspace=workspace).workspace_dir
    except Exception:  # noqa: BLE001 - an unknown workspace falls back to the default
        base = default_workspace_dir(workspace)
    assets_root = base / "doc-assets"

    def find(name: str):
        name = unquote(name).strip().replace("\\", "/")
        for prefix in (f"doc-assets/{doc_id}/", "./"):
            if name.startswith(prefix):
                name = name[len(prefix) :]
        if not _asset_name_ok(name) or assets_root.is_symlink():
            return None
        try:
            path = resolve_within(assets_root, f"{doc_id}/{name}")
        except PathGuardError:
            return None
        raw = _read_regular(path)
        return None if raw is None else (raw, PurePosixPath(name).name)

    return find


# ---- rendering one note ----------------------------------------------------------


class Renderer:
    def __init__(self, items: list[Item]):
        self.items = items
        self.assets: dict[str, tuple[bytes, str]] = {}  # rel -> (bytes, source name)
        self.names: dict[str, Item | object] = {}
        for item in items:
            seen_for_item: set[str] = set()
            for name in (*item.names, item.title, item.ref):
                key = fold(name or "")
                if not key or key in seen_for_item:
                    continue
                seen_for_item.add(key)
                existing = self.names.get(key)
                if existing is None:
                    self.names[key] = item
                elif existing is not item:
                    self.names[key] = _AMBIGUOUS

    def lookup(self, target: str, source: Item | None = None) -> Item | None:
        ws = source.extra_fm.get("workspace") if source is not None else None
        candidates = (target, link_stem(target), unquote(link_stem(target)))
        if ws:
            for name in candidates:
                clean = name[:-3] if name.lower().endswith(".md") else name
                if clean and ":" not in clean:
                    found = self.names.get(fold(f"{ws}:{clean}"))
                    if isinstance(found, Item):
                        return found
        for name in candidates:
            if name.lower().endswith(".md"):
                name = name[:-3]
            item = self.names.get(fold(name))
            if isinstance(item, Item):
                return item
        return None

    def asset(self, item: Item, base: str, name: str) -> str | None:
        """The relative path (from `base`) of an embedded asset, copied once."""
        found = item.finder(name) if item.finder else None
        if found is None:
            return None
        raw, filename = found
        rel = f"_assets/{sha256_bytes(raw)[:12]}-{safe_stem_keep_ext(filename)}"
        self.assets[rel] = (raw, filename)
        return posixpath.relpath(rel, base)

    def body(self, item: Item, base: str, body: str) -> str:
        out: list[str] = []
        fence: str | None = None
        for line in body.split("\n"):
            match = _FENCE.match(line)
            if match:
                marker = match.group(1)
                if fence is None:
                    fence = marker[0]
                elif marker[0] == fence:
                    fence = None
                out.append(scrub_local(line))
                continue
            if fence is not None:
                out.append(scrub_local(line))
                continue
            out.append(self._line(item, base, line))
        return "\n".join(out)

    def _line(self, item: Item, base: str, line: str) -> str:
        pieces, last = [], 0
        for code in _INLINE_CODE.finditer(line):
            pieces.append(self._prose(item, base, line[last : code.start()]))
            pieces.append(scrub_local(code.group(0)))
            last = code.end()
        pieces.append(self._prose(item, base, line[last:]))
        return "".join(pieces)

    def _prose(self, item: Item, base: str, text: str) -> str:
        # Markdown links first: the links written below are not read again.
        text = _MD_LINK.sub(lambda m: self._md_link(item, base, m), text)
        text = WIKILINK_RE.sub(lambda m: self._wikilink(item, base, m), text)
        return scrub_local(text)

    def _wikilink(self, item: Item, base: str, match) -> str:
        parsed = parse_link(match.group(0))
        label = parsed.label
        if parsed.embed and "." in parsed.target.rsplit("/", 1)[-1]:
            name = parsed.target
            if parsed.target.rsplit(".", 1)[-1].lower() in ASSET_EXTS:
                path = self.asset(item, base, name)
                if path is None:
                    return f"(missing figure: {name})"
                alt = label if label and not label.isdigit() else ""
                return f"![{alt}]({quote(path, safe='/._-~')})"
        target = self.lookup(parsed.target, item)
        text = label or parsed.target or parsed.section
        if target is None:
            return text
        path = posixpath.relpath(target.rel, base)
        anchor = (
            "#" + quote(parsed.section, safe="")
            if parsed.section and not parsed.section.startswith("^")
            else ""
        )
        return f"[{label or target.title}]({quote(path, safe='/._-~')}{anchor})"

    def _md_link(self, item: Item, base: str, match) -> str:
        bang, label, target = match.group(1), match.group(2), match.group(3)
        if _LOCAL_URL.match(target):
            return label or LOCAL_PLACEHOLDER
        if target.startswith("#"):
            return match.group(0)
        if _URL_SCHEME.match(target):
            return match.group(0)  # a web or mail link stays as it was
        path, _, anchor = target.partition("#")
        decoded = unquote(path)
        if decoded.startswith("/"):
            return label  # a Web UI route
        extension = decoded.rsplit(".", 1)[-1].lower() if "." in decoded else ""
        if extension in ASSET_EXTS:
            rel = self.asset(item, base, decoded)
            if rel is None:
                return label or f"(missing figure: {decoded})"
            quoted = quote(rel, safe="/._-~")
            return f"{bang}[{label}]({quoted})"
        found = self.lookup(decoded, item)
        if found is None:
            return label
        rel = posixpath.relpath(found.rel, base)
        suffix = f"#{anchor}" if anchor else ""
        return f"[{label or found.title}]({quote(rel, safe='/._-~')}{suffix})"

    def render(self, item: Item, exported_at: str) -> bytes:
        base = posixpath.dirname(item.rel)
        parsed = parse_note(Path("x.md"), "x.md", item.text)
        body = self.body(item, base, parsed.body).strip("\n")
        aliases = [item.title]
        for alias in item.extra_fm.get("aliases", []):
            if alias not in aliases:
                aliases.append(alias)
        lines = [
            "---",
            "aliases: [" + ", ".join(_yaml(a) for a in aliases) + "]",
            f"expnote_ns: {_yaml(item.ns)}",
            f"expnote_ref: {_yaml(item.ref)}",
            f"exported_at: {_yaml(exported_at)}",
        ]
        for key in sorted(k for k in item.extra_fm if k != "aliases"):
            value = item.extra_fm[key]
            if isinstance(value, list):
                lines.append(f"{key}: [" + ", ".join(_yaml(v) for v in value) + "]")
            else:
                lines.append(f"{key}: {_yaml(value)}")
        lines += ["---", ""]
        text = "\n".join(lines) + "\n" + body + "\n"
        return scrub_local(text).encode("utf-8")


def safe_stem_keep_ext(filename: str) -> str:
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        return safe_stem(filename)
    return f"{safe_stem(stem)}.{re.sub(r'[^A-Za-z0-9]', '', ext).lower()}"


# ---- collecting what to export ---------------------------------------------------


def _unique_rels(items: list[Item]) -> None:
    taken: dict[str, int] = {}
    for item in items:
        stem = safe_stem(item.ref)
        rel = f"{item.section}/{stem}.md"
        if rel.casefold() in taken:
            tag = sha256_bytes(f"{item.ns}\0{item.ref}".encode())[:8]
            rel = f"{item.section}/{stem}-{tag}.md"
        taken[rel.casefold()] = 1
        item.rel = rel


def pinned_token(found) -> str:
    """The canonical pin of a resolved Analysis note, Overview document or Runs
    DOC (workspace documents carry their workspace: ids repeat across them)."""
    if found.ns == "wsdoc":
        return f"{found.workspace}:{found.ref}"
    return found.ref


def is_pinnable(found) -> bool:
    from expnote.research.carriers import KIND_OF_TYPE

    if found.ns == "wsdoc":
        return True
    if found.ns == "doc":
        return found.kind == "analysis"
    return found.ns == "note" and KIND_OF_TYPE.get(found.kind or "") == "analysis"


def resolve_pin(resolver, token: str):
    """The resolved ref of a pin, or a `ResearchError` saying why not."""
    found = resolver.resolve(token)
    if found.resolution == "ambiguous":
        raise ResearchError(
            "AMBIGUOUS_REF",
            found.reason or f"{token} is ambiguous",
            exit_code=2,
            remediation="name it as <workspace>:<id>",
            details={"candidates": found.candidates},
        )
    if not found.found:
        raise ResearchError(
            "ADDRESS_NOT_FOUND",
            f"no such document to pin: {token}",
            exit_code=3,
            remediation="pin an Analysis document or a Runs DOC id (`expnote xsearch`)",
        )
    if not is_pinnable(found):
        raise ResearchError(
            "LANDMARK_PIN_NOT_PINNABLE",
            f"{token} is a {found.ns}, not an Analysis document or a Runs DOC",
            exit_code=2,
            remediation="only Analysis documents and Runs DOC ids can be pinned",
        )
    return found


def parse_pins(raw: str | None) -> list[str]:
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        return []
    return sorted({p for p in value if isinstance(p, str) and p}) if isinstance(
        value, list
    ) else []


def effective_pins(
    resolver, stored: list[str], pin: list[str], unpin: list[str]
) -> tuple[list[str], dict, list[dict]]:
    """(effective pins, {"added": [...], "removed": [...]}, warnings)."""
    warnings: list[dict] = []
    both = {t.casefold() for t in pin} & {t.casefold() for t in unpin}
    if both:
        raise _usage(f"{sorted(both)[0]} is both pinned and unpinned")
    resolved_pins = [pinned_token(resolve_pin(resolver, token)) for token in pin]
    resolved_unpins: list[tuple[str, str | None]] = []
    for token in unpin:
        canonical = None
        try:
            found = resolver.resolve(token)
            if found.found:
                canonical = pinned_token(found)
        except ResearchError:
            pass
        resolved_unpins.append((token, canonical))
    canonical_both = {p.casefold() for p in resolved_pins} & {
        c.casefold() for _, c in resolved_unpins if c is not None
    }
    if canonical_both:
        raise _usage(f"{sorted(canonical_both)[0]} is both pinned and unpinned")
    pins = set(stored)
    added, removed = [], []
    for canonical in resolved_pins:
        if canonical not in pins:
            added.append(canonical)
        pins.add(canonical)
    for token, canonical in resolved_unpins:
        hit = [p for p in pins if p == canonical or p.casefold() == token.casefold()]
        if not hit:
            warnings.append(
                {
                    "code": "LANDMARK_NOT_PINNED",
                    "message": f"{token} is not pinned",
                }
            )
        for p in hit:
            pins.discard(p)
            removed.append(p)
    return (
        sorted(pins),
        {"added": sorted(set(added)), "removed": sorted(set(removed))},
        warnings,
    )


def pin_items(view, resolver, pins: list[str]) -> tuple[list[Item], list[dict]]:
    from expnote.research.reader import load_text

    items: list[Item] = []
    warnings: list[dict] = []
    for token in pins:
        try:
            found = resolver.resolve(token)
            text = load_text(view, resolver, found) if found.found else None
        except Exception as error:  # noqa: BLE001 - a bad pin is a warning
            found, text = None, None
            reason = str(error)
        else:
            reason = "it no longer resolves"
        if found is None or not found.found or text is None or not is_pinnable(found):
            warnings.append(
                {
                    "code": "LANDMARK_PIN_UNRESOLVED",
                    "message": f"pinned {token} is skipped: {reason}",
                }
            )
            continue
        if found.ns == "wsdoc":
            finder = workspace_asset_finder(found.workspace, found.ref)
            ref = f"{found.workspace}:{found.ref}"
            names = (ref, found.ref, token, found.title or "")
        else:
            finder = note_asset_finder(view, doc_id=found.ref)
            ref = found.ref
            names = (ref, token, found.title or "")
        parsed = parse_note(Path("x.md"), "x.md", text)
        items.append(
            Item(
                section="Analysis",
                ns="wsdoc" if found.ns == "wsdoc" else "analysis",
                ref=ref,
                title=_title_of(parsed, found.title or ref),
                text=text,
                status=None,
                names=names,
                finder=finder,
                extra_fm=({"workspace": found.workspace} if found.workspace else {}),
            )
        )
    return items, warnings


def collect(
    view,
    resolver,
    store,
    pins: list[str],
    *,
    include_evidence: bool,
    include_superseded: bool,
) -> tuple[list[Item], list[dict]]:
    from expnote.research import entities
    from expnote.research.methodology_export import render_methodology

    warnings: list[dict] = []
    items: list[Item] = []
    snap = view.snapshot

    def listed(note) -> bool:
        return include_superseded or not snap.is_archived(note)

    for note in entities.plan_pages(view, include_archived=include_superseded):
        status = _scalar(note.get("status"))
        if include_superseded or status in PLAN_STATUSES:
            items.append(note_item(view, note, "Plans", "plan", note.stem))
    for note in sorted(entities.notes_of(view, "result"), key=lambda n: n.rel):
        if not listed(note):
            continue
        status = entities.normalized_result_status(view, note)
        if include_superseded or status == "confirmed":
            item = note_item(view, note, "Results", "result", note.stem)
            item.status = status
            items.append(item)
    if include_evidence:
        for note in sorted(entities.notes_of(view, "evidence"), key=lambda n: n.rel):
            if listed(note):
                items.append(note_item(view, note, "Evidence", "evidence", note.stem))
    text = render_methodology(store, only_settled=True)
    if any(line.startswith("## ") for line in text.splitlines()):
        items.append(
            Item(
                section="Methodology",
                ns="methodology",
                ref="METHODOLOGY",
                title="Methodology (settled)",
                text=text,
                names=("METHODOLOGY",),
            )
        )
    pinned, pin_warnings = pin_items(view, resolver, pins)
    warnings += pin_warnings
    items += pinned
    items.sort(key=lambda i: (SECTIONS.index(i.section), i.ref.casefold(), i.ns))
    # Plans and Results may share an id string only across sections: stems are
    # unique per section; Analysis ids collide only across workspaces.
    _unique_rels([i for i in items if i.section != "Analysis"])
    _name_analysis(items)
    return items, warnings


def _name_analysis(items: list[Item]) -> None:
    analysis = [i for i in items if i.section == "Analysis"]
    stems: dict[str, list[Item]] = {}

    def _base_ref(item: Item) -> str:
        ws = item.extra_fm.get("workspace")
        if ws and item.ref.startswith(f"{ws}:"):
            return item.ref[len(ws) + 1 :]
        return item.ref

    for item in analysis:
        stems.setdefault(safe_stem(_base_ref(item)).casefold(), []).append(item)
    taken: set[str] = set()
    for group in stems.values():
        for item in group:
            stem = safe_stem(_base_ref(item))
            ws = item.extra_fm.get("workspace")
            if ws and len(group) > 1:
                stem = f"{safe_stem(ws)}-{stem}"
            rel = f"Analysis/{stem}.md"
            if rel.casefold() in taken:
                tag = sha256_bytes(f"{ws}\0{item.ref}".encode())[:8]
                rel = f"Analysis/{stem}-{tag}.md"
            taken.add(rel.casefold())
            item.rel = rel
            item.extra_fm = {
                k: v for k, v in item.extra_fm.items() if k != "workspace"
            }
            if ws:
                item.extra_fm["workspace"] = ws


# ---- the index -------------------------------------------------------------------


def index_bytes(
    context, items: list[Item], brief: dict | None, exported_at: str
) -> bytes:
    entry = context.entry
    name = entry.name or entry.id
    lines = [
        "---",
        f"aliases: [{_yaml(name + ' landmarks')}]",
        'expnote_ns: "index"',
        f"expnote_ref: {_yaml(entry.id)}",
        f"exported_at: {_yaml(exported_at)}",
        "---",
        "",
        f"# {name}: landmarks",
        "",
        "A one-way export from expnote. SQLite stays the source of truth; an "
        "edit made to a file here is kept, and the next export skips that "
        "file until it is run with `--force`.",
        "",
    ]
    for section in SECTIONS:
        group = [i for i in items if i.section == section]
        if not group:
            continue
        lines += [f"## {section}", ""]
        for item in group:
            status = f" ({item.status})" if item.status else ""
            label = item.title.replace("[", "(").replace("]", ")")
            lines.append(f"- [{label}]({quote(item.rel, safe='/._-~')}){status}")
        lines.append("")
    if brief is not None:
        plans = brief.get("plans", {})
        by_status = ", ".join(
            f"{k}={v}" for k, v in sorted(plans.get("byStatus", {}).items())
        )
        lines += [
            "## Project snapshot",
            "",
            f"- Plans: {plans.get('total', 0)}"
            + (f" ({by_status})" if by_status else ""),
            "- Methodology store: "
            + ("present" if brief.get("methodology", {}).get("present") else "none"),
            f"- Exported landmarks: {len(items)}",
            "",
        ]
    return scrub_local("\n".join(lines)).encode("utf-8")


# ---- building and applying -------------------------------------------------------


def build_files(
    context, items: list[Item], brief: dict | None, exported_at: str
) -> dict[str, dict]:
    """rel -> {bytes, sourceNs, sourceRef, title}, assets and the index included."""
    renderer = Renderer(items)
    files: dict[str, dict] = {}
    for item in items:
        files[item.rel] = {
            "bytes": renderer.render(item, exported_at),
            "sourceNs": item.ns,
            "sourceRef": item.ref,
            "title": item.title,
        }
    for rel, (raw, source) in sorted(renderer.assets.items()):
        files[rel] = {
            "bytes": raw,
            "sourceNs": "asset",
            "sourceRef": source,
            "title": source,
        }
    files["INDEX.md"] = {
        "bytes": index_bytes(context, items, brief, exported_at),
        "sourceNs": "index",
        "sourceRef": context.entry.id,
        "title": f"{context.entry.name or context.entry.id}: landmarks",
    }
    return files


def manifest_bytes(
    project_id: str,
    exported_at: str,
    files: dict[str, dict],
    rows: list[dict],
    previous: dict[str, str],
) -> bytes:
    """MANIFEST.json: the sha256 of what expnote wrote (a file left alone
    because the user edited it keeps its previous record, or none)."""
    action = {row["rel"]: row["action"] for row in rows}
    entries = []
    for rel in sorted(files):
        sha = sha256_bytes(files[rel]["bytes"])
        if action[rel] == "diverged":
            if rel not in previous:
                continue
            sha = previous[rel]
        entries.append(
            {
                "rel": rel,
                "sha256": sha,
                "sourceNs": files[rel]["sourceNs"],
                "sourceRef": files[rel]["sourceRef"],
                "title": files[rel]["title"],
            }
        )
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "expnote-landmarks",
        "projectId": project_id,
        "exportedAt": exported_at,
        "files": entries,
    }
    return (
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _target(root: Path, rel: str) -> Path:
    try:
        return resolve_within(root, rel)
    except PathGuardError as error:
        raise _unsafe(str(error)) from None


def _read_target(root: Path, rel: str) -> bytes | None:
    path = _target(root, rel)
    try:
        return open_regular_nofollow(path)
    except PathGuardError as error:
        raise _unsafe(str(error)) from None


def previous_manifest(root: Path) -> dict[str, str]:
    """rel -> sha256 recorded by the last export (empty when none or unreadable)."""
    raw = _read_target(root, MANIFEST_FILE)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
        return {
            f["rel"]: f["sha256"]
            for f in data.get("files", [])
            if isinstance(f.get("rel"), str) and isinstance(f.get("sha256"), str)
        }
    except (ValueError, AttributeError, TypeError):
        return {}


def diff(root: Path, files: dict[str, dict], *, force: bool) -> list[dict]:
    """Per file: create | update | unchanged | diverged (rel order)."""
    previous = previous_manifest(root)
    rows = []
    for rel in sorted(files):
        data = files[rel]["bytes"]
        new_sha = sha256_bytes(data)
        current = _read_target(root, rel)
        forced = False
        if current is None:
            action = "create"
        else:
            current_sha = sha256_bytes(current)
            if current_sha == new_sha:
                action = "unchanged"
            elif current_sha == previous.get(rel):
                action = "update"
            elif force:
                action, forced = "update", True
            else:
                action = "diverged"
        row = {
            "rel": rel,
            "action": action,
            "sourceNs": files[rel]["sourceNs"],
            "sourceRef": files[rel]["sourceRef"],
            "title": files[rel]["title"],
            "sha256": new_sha,
            "bytes": len(data),
        }
        if forced:
            row["forced"] = True
        rows.append(row)
    return rows


def _fsync_dir(path: Path) -> None:
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_file(root: Path, rel: str, data: bytes) -> None:
    """Atomically replace `rel` under `root` (temp file, fsync, rename)."""
    target = _target(root, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _target(root, rel)  # the folders now exist: re-check each component
    temp = target.with_name(f".{target.name}{TEMP_SUFFIX}")
    with contextlib.suppress(FileNotFoundError):
        info = os.lstat(temp)
        if stat.S_ISREG(info.st_mode):
            temp.unlink()
        else:
            raise _unsafe(f"{temp} is not a regular file")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(temp, flags, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise
    _fsync_dir(target.parent)


@contextlib.contextmanager
def export_lock(root: Path):
    """One export at a time per destination: a `flock` beside the manifest."""
    path = _target(root, LOCK_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path = _target(root, LOCK_FILE)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise _unsafe(f"{path} is not a regular file")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def summarize(rows: list[dict]) -> dict:
    counts = {"create": 0, "update": 0, "unchanged": 0, "diverged": 0}
    for row in rows:
        counts[row["action"]] += 1
    return counts


def diverged_warnings(rows: list[dict]) -> list[dict]:
    return [
        {
            "code": "EXPORT_DIVERGED",
            "message": f"{row['rel']} was edited since the last export and was "
            "left untouched; run with --force to overwrite it",
            "path": row["rel"],
        }
        for row in rows
        if row["action"] == "diverged"
    ]


# ---- the command -----------------------------------------------------------------


def _stamp(value) -> str:
    from datetime import UTC, datetime

    if value is None:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise _usage("--exported-at is an ISO timestamp")
    return value.strip()


def _snapshot(view) -> tuple[dict | None, list[dict]]:
    import sqlite3

    from expnote.research.brief import build_brief

    try:
        data, _ = build_brief(view, fast=True)
    except (ResearchError, sqlite3.Error, OSError) as error:
        return None, [
            {
                "code": "LANDMARKS_BRIEF_UNAVAILABLE",
                "message": f"INDEX.md has no project snapshot: {error}",
            }
        ]
    return data, []


def _persist_pins(context, pins: list[str]) -> None:
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.refs import refuse_pending_recovery
    from expnote.research.writeback import WriteContext, write_lock

    with write_lock(WriteContext.for_project(context)):
        refuse_pending_recovery(context.entry.id)
        with AnnotationStore.open(context.entry.id) as store, store.transaction():
            store.meta_set(PINS_META, json.dumps(pins))


def _audit(context, payload: dict) -> None:
    from expnote.research.writeback import WriteContext, _append_audit

    with contextlib.suppress(OSError):
        _append_audit(
            WriteContext.for_project(context),
            {"command": "export.landmarks", **payload},
        )


def run(
    project: str | None,
    *,
    dest,
    pin: list[str] | None = None,
    unpin: list[str] | None = None,
    include_evidence: bool = False,
    include_superseded: bool = False,
    exported_at: str | None = None,
    force: bool = False,
    apply: bool = False,
):
    """Plan (and with `apply` write) the export; returns a `CommandResult`."""
    from expnote.research.envelope import CommandResult
    from expnote.research.methodology_cli import _readonly_preview_store
    from expnote.research.refs import RefResolver, refuse_pending_recovery
    from expnote.research.registry import open_project
    from expnote.research.runs import never_migrate
    from expnote.research.view import open_view

    context = open_project(project)
    pid = context.entry.id
    refuse_pending_recovery(pid)  # before any store is opened
    root = check_dest(context, dest)
    stamp = _stamp(exported_at)
    with (
        never_migrate(),
        open_view(context=context) as view,
        _readonly_preview_store(pid) as store,
        RefResolver(view, store=store) as resolver,
    ):
        stored = parse_pins(store.meta_get(PINS_META))
        pins, changes, warnings = effective_pins(
            resolver, stored, list(pin or []), list(unpin or [])
        )
        items, more = collect(
            view,
            resolver,
            store,
            pins,
            include_evidence=include_evidence,
            include_superseded=include_superseded,
        )
        brief, brief_warnings = _snapshot(view)
        files = build_files(context, items, brief, stamp)
    warnings = [*warnings, *more, *brief_warnings]
    changed = bool(changes["added"] or changes["removed"])

    def result(rows, previous, written=None, applied=False) -> CommandResult:
        manifest = manifest_bytes(pid, stamp, files, rows, previous)
        data = {
            "dest": str(root),
            "projectId": pid,
            "exportedAt": stamp,
            "pins": pins,
            "pinChanges": changes,
            "pinsPersisted": applied and changed,
            "files": rows,
            "counts": summarize(rows),
            "manifest": json.loads(manifest),
            "manifestPath": MANIFEST_FILE,
            "applied": applied,
            "dryRun": not applied,
        }
        if written is not None:
            data["written"] = written
        diverged = diverged_warnings(rows)
        return CommandResult(
            data, [*warnings, *diverged], exit_code=0 if applied else 4
        )

    if not apply:
        rows = diff(root, files, force=force)
        outcome = result(rows, previous_manifest(root))
        from expnote.research.cliutil import confirm_command

        outcome.data["confirmCommand"] = confirm_command()
        return outcome
    root.mkdir(parents=True, exist_ok=True)
    with export_lock(root):
        previous = previous_manifest(root)
        rows = diff(root, files, force=force)
        written = []
        # Assets first, the manifest last: a half-finished export never names
        # a note whose figures are missing.
        order = sorted(
            (r for r in rows if r["action"] in ("create", "update")),
            key=lambda r: (not r["rel"].startswith("_assets/"), r["rel"]),
        )
        for row in order:
            write_file(root, row["rel"], files[row["rel"]]["bytes"])
            written.append(row["rel"])
        write_file(
            root, MANIFEST_FILE, manifest_bytes(pid, stamp, files, rows, previous)
        )
    if changed:
        _persist_pins(context, pins)
    outcome = result(rows, previous, written, applied=True)
    counts = outcome.data["counts"]
    _audit(
        context,
        {
            "op": "export-landmarks",
            "dest": str(root),
            "exportedAt": stamp,
            "created": [r["rel"] for r in rows if r["action"] == "create"],
            "updated": [r["rel"] for r in rows if r["action"] == "update"],
            "diverged": [r["rel"] for r in rows if r["action"] == "diverged"],
            "unchanged": counts["unchanged"],
            "pins": pins,
            "forced": force,
        },
    )
    return outcome


def render_text(data: dict) -> str:
    counts = data["counts"]
    lines = [
        f"Landmarks of {data['projectId']} -> {data['dest']}",
        "  "
        + ", ".join(
            f"{k}={counts[k]}" for k in ("create", "update", "unchanged", "diverged")
        ),
    ]
    if data["pins"]:
        lines.append("  pinned: " + ", ".join(data["pins"]))
    for row in data["files"]:
        if row["action"] != "unchanged":
            mark = " (forced)" if row.get("forced") else ""
            lines.append(f"  {row['action']:<9} {row['rel']}{mark}")
    if data["dryRun"]:
        lines.append("dry-run: nothing was written. To apply, run:")
        lines.append(f"  {data.get('confirmCommand')}")
    else:
        lines.append(f"applied: wrote {len(data.get('written', []))} file(s)")
    return "\n".join(lines)

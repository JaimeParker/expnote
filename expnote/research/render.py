"""Server-side Markdown for the research GUI.

Vault notes are rendered from the index, never from disk. Raw HTML is never
parsed (the `markdown` package would pass it through): the HTML preprocessor and
inline pattern are removed, so tags in a note are serialised as escaped text.
Obsidian syntax is added on top: wikilinks, embeds, run/doc links and the legacy
decision hub form (`[[hub]] #12, #13`). LaTeX math is lifted out before Markdown
sees it and sent as escaped TeX in `span.math`; the client typesets it (KaTeX).
"""

from __future__ import annotations

import dataclasses
import difflib
import hashlib
import json
import re
import sqlite3
import threading
import xml.etree.ElementTree as etree
from bisect import bisect_left
from collections import OrderedDict
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlsplit

import markdown
from markdown.blockprocessors import BlockProcessor
from markdown.extensions import Extension
from markdown.extensions.fenced_code import FencedBlockPreprocessor
from markdown.extensions.toc import slugify_unicode
from markdown.inlinepatterns import (
    IMAGE_LINK_RE,
    ImageInlineProcessor,
    InlineProcessor,
)
from markdown.preprocessors import Preprocessor
from markdown.treeprocessors import Treeprocessor

from expnote.research import attachments, ref_text
from expnote.research.doc_ids import is_slot_address
from expnote.research.errors import ResearchError
from expnote.research.extract import (
    BARE_ID_RE,
    decision_hub_pattern,
    decision_hub_stem,
)
from expnote.research.frontmatter import split_frontmatter
from expnote.research.index import IMAGE_EXTS, rel_prefix
from expnote.research.model import parse_note
from expnote.research.plan_ids import evidence_name, note_of_id
from expnote.research.refs import bare_record, shared_resolver
from expnote.research.storage_media import is_image, local_target
from expnote.research.textkit import (
    HTML_COMMENT_RE,
    ParsedLink,
    fold,
    link_stem,
    link_target,
    nfc,
    normalize_text,
    parse_link,
)
from expnote.research.view import ProjectView

SAFE_SCHEMES = ("http://", "https://", "mailto:")
EMBED_WIDTH = re.compile(r"(\d{1,4})(?:x\d{1,4})?")
TASK_LINE = re.compile(r"^(\s*(?:[-*+]|\d+\.)\s+)\[( |x|X)\](?=\s)", re.M)
# Obsidian's math: `$$...$$` anywhere; `$x$` opens on a non-space, closes on a
# non-space not followed by a digit, never across a blank line. `\$` is a dollar.
# Only `$$` closes a display block, so lone `$`s inside it (e.g. `$n$` nested in
# `\text{...}`) are content, not terminators; `\\`/`\$` stay escaped pairs.
# Code spans come first so a `$` inside one is never math; a span opens only at the
# start of a backtick run (possessive), so a long run cannot backtrack.
MATH_RE = re.compile(
    r"(?P<code>(?<![\\`])(`++)(?:(?!\n[ \t]*\n).)+?(?<!`)\2(?!`))"
    r"|(?P<escaped>\\\\)"
    r"|(?P<dollar>\\\$)"
    r"|\$\$(?P<block>(?:\\.|[^$\\]|\$(?!\$))+?)\$\$"
    r"|(?<!\$)\$(?=[^\s$])"
    r"(?P<inline>(?:\\.|[^$\\\n]|\n(?![ \t]*\n))+?)(?<!\s)\$(?!\d)",
    re.S,
)
# The `runs_doc` profile reads training logs, where shell text such as `$HOME/$USER`
# is common: a `$` opens math only after a non-word character and closes only
# before a non-word one, so the lone-dollar prose stays prose.
MATH_RE_STRICT = re.compile(
    r"(?P<code>(?<![\\`])(`++)(?:(?!\n[ \t]*\n).)+?(?<!`)\2(?!`))"
    r"|(?P<escaped>\\\\)"
    r"|(?P<dollar>\\\$)"
    r"|\$\$(?P<block>(?:\\.|[^$\\]|\$(?!\$))+?)\$\$"
    r"|(?<![\w$])\$(?=[^\s$])"
    r"(?P<inline>(?:\\.|[^$\\\n]|\n(?![ \t]*\n))+?)(?<!\s)\$(?!\w)",
    re.S,
)
TABLE_ROW = re.compile(r"[ \t]*\|")
QUOTE_MARKS = re.compile(r"^(?:[ \t]*>[ \t]?)+", re.M)
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
MATH_TOKEN = re.compile("\x02expnotemath:(\\d+)\x03")
TOPIC_LIST_ITEM = re.compile(r"^( {0,3})([-*+]|\d+\.) +\S")
TOPIC_THEMATIC_BREAK = re.compile(r"^ {0,3}(?:(?:- *){3,}|(?:\* *){3,})$")
TABLE_SEPARATOR = re.compile(r"[ |:\-]+")


def api_base(project_id: str) -> str:
    return f"/api/research/projects/{quote(project_id, safe='')}"


def image_url(project_id: str, name: str) -> str:
    return f"{api_base(project_id)}/image/{quote(name, safe='')}"


def page_url(project_id: str, *parts: str) -> str:
    tail = "".join("/" + quote(p, safe="") for p in parts)
    return f"#/p/{quote(project_id, safe='')}{tail}"


# ---- link resolution (index backed) ----------------------------------------------


def attachment_hits(view: ProjectView, name: str, source=None) -> list[tuple]:
    """`(rank, vault-relative path, sha256)` of the files called `name`, the best
    first. Two hits of one rank differ only in how deep they lie."""
    raw = nfc(name.strip().replace("\\", "/"))
    wanted = fold(raw)
    if not wanted or raw.startswith("/"):
        return []
    resolved = view.context.resolved
    relative = ""
    if source is not None:
        path = (source.parent / raw).resolve()
        if path.is_relative_to(resolved.material_dir.resolve()) or path.is_relative_to(
            resolved.vault_root.resolve()
        ):
            relative = fold(resolved.logical_path(path))
    if ".." in raw.split("/") and not relative:
        return []
    rows = view.conn.execute(
        "SELECT rel, nrel, sha256 FROM files WHERE kind = 'attachment' "
        "AND is_conflict = 0 AND nrel LIKE ? ESCAPE '\\'",
        ("%" + _like_escape(raw.rsplit("/", 1)[-1]),),
    ).fetchall()
    images = view.snapshot.images_rel + "/"
    prefer_vault = source is not None and source.is_relative_to(resolved.vault_root)
    hits = [
        (
            (
                fold(r["nrel"]) != relative,
                fold(r["nrel"]) != wanted,
                r["rel"].startswith(images) == prefer_vault,
            ),
            r["rel"],
            r["sha256"],
        )
        for r in rows
        if fold(r["nrel"]) in {wanted, relative}
        or fold(r["nrel"]).endswith("/" + wanted)
    ]
    return sorted(hits, key=lambda hit: (hit[0], len(hit[1]), hit[1]))


def find_attachment(
    view: ProjectView, name: str, source=None
) -> tuple[str, str | None] | None:
    """(vault-relative path, sha256) of the attachment called `name`, or None.

    Matches the file name or a path suffix (NFC, case-folded); a hit inside the
    images directory wins, then the shortest path. Absolute and `..` names never match.
    """
    hits = attachment_hits(view, name, source)
    return hits[0][1:] if hits else None


def differing(view, name: str, hits: list[tuple]) -> list[tuple[str, str | None]]:
    """`(path, sha256)` of the best of `hits` (`attachment_hits`) when the name does not
    tell which of them it means and their content differs, else []. The index has no
    hash of these files, so they are read here, once while they stay the same."""
    if not hits:
        return []
    # A path from the source, or a name at the top of the images folder, is that file.
    top = f"{view.snapshot.images_rel}/{attachments.embed_path(name)}"
    if not hits[0][0][0] or fold(hits[0][1]) == fold(top):
        return []
    best = [rel for rank, rel, _ in hits if rank == hits[0][0]]
    if len(best) < 2:
        return []
    files = []
    for rel in best:
        try:
            sha = attachments.file_sha(view.context.resolved.physical_path(rel))
        except FileNotFoundError:
            continue
        except OSError:
            sha = None
        files.append((rel, sha))
    same = len({sha or rel for rel, sha in files}) < 2
    return [] if same else files


def archived_image(archived, name, attached=None) -> tuple[str, str] | None:
    """`(file key, sha256)` of the image `name` in `archived`, the files recorded for
    a registered page and its appendix: by its path, else by its file name when that
    names one content and the record has no other path for it.

    `attached` are attachments of the page: a key `@attach/<document>/<name>` of one
    of them is the image only when the page embeds that one as `name`
    (`plan_ids.own_figures` leaves the keys of one document)."""
    row = attachments.lookup(attached, name)
    wire = fold(attachments.embed_path(name))
    while wire.startswith("../"):
        wire = wire[3:]
    stored, paths, loose = [], [], []
    for key, sha in (archived or {}).items():
        if not is_image(key):
            continue
        if of_page := key.startswith(attachments.KEY_PREFIX):
            path = fold(key.removeprefix(attachments.KEY_PREFIX).partition("/")[2])
            if path in (attached or {}):
                if row and fold(row["name"]) == path:
                    stored.append((key, sha))
                continue
        else:
            path = fold(key.removeprefix("@vault/"))
        inside = "/" in path and "/" in wire and not of_page
        if path == wire or (
            inside and (wire.endswith("/" + path) or path.endswith("/" + wire))
        ):
            paths.append((key, sha))
        elif attachments.basename(path) == attachments.basename(wire) and not (
            "/" in wire and "/" in path
        ):
            loose.append((key, sha))
    for hits in (stored, paths, loose):
        if hits:
            return min(hits) if len({sha for _, sha in hits}) == 1 else None
    return None


def find_image(
    view, name, source=None, archived=None, attached=None, archived_first=False
) -> tuple[str | None, Path] | None:
    """`(address, file)` of the image `name` of a page, or None: the one lookup of
    the Web UI, the readers and the exports. In order: the page's attachment
    (`attached`, see `attachments.page_files`), the figure as it was when the page was
    registered (`archived`, a file key -> sha256 map), then the indexed file. With
    `archived_first` (a registered revision, not the current text) the registered
    figure comes before the attachment.

    The address is None when the attachment or the registered figure is known but its
    stored bytes are missing or damaged: no other file stands in for it."""
    row = attachments.lookup(attached, name)
    if row and not is_image(row["name"]):
        row = None
    found = []
    if row:
        path = attachments.assets_dir(view.project_id) / row["sha256"]
        found.append((attachments.url(view.project_id, row), path))
    if hit := archived_image(archived, name, attached):
        key, sha = hit
        filename = quote(PurePosixPath(key).name, safe="")
        path = attachments.assets_dir(view.project_id) / sha
        url = f"{api_base(view.project_id)}/revision-image/{sha}/{filename}"
        found.insert(0 if archived_first else len(found), (url, path))
    if found:
        url, path = found[0]
        return (url if attachments.blob_state(path) == "ok" else None), path
    if hits := attachment_hits(view, name, source):
        rel = hits[0][1]
        if rel.rsplit(".", 1)[-1].lower() in IMAGE_EXTS:
            warning = (
                f"warning: {name} names different files: "
                f"{attachments.candidates(files)}; {rel} is shown"
                if (files := differing(view, name, hits))
                else None
            )
            name = (
                rel if view.context.resolved.research_dir else PurePosixPath(rel).name
            )
            path = view.context.resolved.physical_path(rel)
            url = image_url(view.project_id, name)
            if warning:
                view.cache.setdefault("same_name_images", {})[url] = warning
            return url, path
    return None


def note_image_url(view, name, source=None, archived=None, attached=None):
    found = find_image(view, name, source, archived, attached)
    return found[0] if found else None


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


BROKEN = ""  # the address of an image whose stored bytes are missing or damaged
BROKEN_TITLE = "the stored file of this image is missing or damaged"


@dataclasses.dataclass
class LinkTarget:
    href: str | None
    kind: str  # plan | decision | evidence | note | decisions | run | doc | missing
    # A typed `[[ID]]` link names a thing by id: its canonical ref and live status.
    ref: str | None = None
    status: str | None = None
    title: str | None = None


class LinkResolver:
    """Wikilink target -> GUI route, resolved through the index (cached)."""

    def __init__(
        self,
        view: ProjectView,
        run_app: bool,
        *,
        source=None,
        archived=None,
        attached=None,
        archived_first=False,
    ):
        self.view = view
        self.run_app = run_app
        self.source = source
        self.archived = archived
        self.attached = attached
        self.archived_first = archived_first
        # False inside an embedded body: an embed is one level deep.
        self.embeds = True

        self._notes: dict[str, LinkTarget] = {}
        self.hub = decision_hub_stem(view.profile)
        pattern = view.profile.run_id_regex
        self._run_shape = re.compile(pattern) if pattern else None

    def image(self, name: str, literal: str) -> str | None:
        """The address of the image an embed names: None without a file, `BROKEN`
        when its stored bytes are missing or damaged."""
        found = find_image(
            self.view, name, self.source, self.archived, self.attached,
            self.archived_first,
        )  # fmt: skip
        return (found[0] or BROKEN) if found else None

    def warn(self, el) -> None:
        """Say on the shown image that another file has its name (`find_image`)."""
        if warning := self.view.cache.get("same_name_images", {}).get(el.get("src")):
            el.set("title", warning)

    def file(self, name: str, literal: str) -> None:
        """Called for an embed or a link of a file that is not shown as an image."""

    def outside(self, target: str, literal: str, *, image: bool) -> None:
        """Called for an image or a link whose target is not a local path."""

    def row(self, name: str):
        """The note called `name` (stem, alias or plan-owned id; project first)."""
        key = fold(link_stem(link_target(name)))
        conn, prefix = self.view.conn, rel_prefix(self.view.context)
        columns = (
            "SELECT f.id AS file_id, f.rel, f.logical_rel, f.sha256, n.stem, n.type, "
            "n.entity_id, "
            "n.status, n.title FROM notes n JOIN files f ON f.id = n.file_id "
        )
        rows = conn.execute(
            columns + "WHERE n.cstem = ? AND f.is_conflict = 0", (key,)
        ).fetchall()
        if not rows:
            rows = conn.execute(
                columns + "JOIN aliases a ON a.file_id = n.file_id "
                "WHERE a.alias_cstem = ? AND f.is_conflict = 0",
                (key,),
            ).fetchall()
        if not rows and (owned := note_of_id(self.view, link_stem(link_target(name)))):
            rows = conn.execute(
                columns + "WHERE f.rel = ?", (self.view.vault_rel(owned),)
            ).fetchall()
        rows = sorted(rows, key=lambda r: (not r["rel"].startswith(prefix), r["rel"]))
        return rows[0] if rows else None

    def note(self, target: str) -> LinkTarget:
        whole = link_target(target)
        stem = link_stem(whole)
        # The cache key keeps the folder part: `DOC-0001/ANN-1` and
        # `DOC-0002/ANN-1` are different things that share a last segment.
        key = fold(whole)
        if key in self._notes:
            return self._notes[key]
        resolved = self._resolve_note(stem, fold(stem), whole)
        self._notes[key] = resolved
        return resolved

    def _resolve_note(
        self, stem: str, key: str, whole: str | None = None
    ) -> LinkTarget:
        view, pid = self.view, self.view.project_id
        # Scoped methodology addresses (`DOC-0001/S01`, `DOC-0001/ANN-1`,
        # `topic:x/ANN-1`, `overview/ANN-1`) always resolve as methodology
        # references so a vault note named `S01` or `ANN-1` cannot hijack them.
        if whole and "/" in whole:
            from expnote.research.refs import RefResolver

            if (
                is_slot_address(whole)
                or re.fullmatch(r"[^/]+/ANN-\d+", whole, re.I)
                or RefResolver._annotation_shaped(whole)
            ):
                return self._typed(whole)
        row = self.row(stem)
        if row is not None:
            kind = view.profile.legacy_type_map.get(row["type"] or "", row["type"])
            if self.hub and key == fold(self.hub):
                return LinkTarget(page_url(pid, "decisions"), "decisions")
            if kind == "plan" and row["entity_id"] and self._listed_plan(row):
                typed = fold(stem) == fold(row["entity_id"])
                return LinkTarget(
                    page_url(pid, "plan", row["entity_id"]),
                    "plan",
                    row["entity_id"] if typed else None,
                    row["status"] if typed else None,
                )
            if kind == "decision":
                ident = row["entity_id"] or row["stem"]
                return LinkTarget(page_url(pid, "decision", ident), "decision")
            if kind == "evidence":
                return LinkTarget(
                    page_url(pid, "ev", evidence_name(view, row["rel"], row["stem"])),
                    "evidence",
                )
            return LinkTarget(page_url(pid, "note", row["stem"]), "note")
        decision = self._stored_decision(stem)
        if decision is not None:
            return LinkTarget(page_url(pid, "decision", decision), "decision")
        return self._run_or_missing(stem, whole or stem)

    def record(self, token: str) -> LinkTarget | None:
        """The link of a bare record id (`DSN-0033`), or None: only an id that
        names one live record, by id and with a page, is ever linked."""
        try:
            found = shared_resolver(self.view).resolve(token)
        except (ResearchError, sqlite3.Error, OSError, ValueError, OverflowError):
            return None
        if not bare_record(found):
            return None
        return LinkTarget(found.href, found.ns, found.key[1], found.status)

    def embed_source(self, target: str) -> EmbedSource | None:
        """What `![[target]]` shows, or None (then the normal link chip stays)."""
        return shared_resolver(self.view).embed_source(target)

    def _stored_decision(self, stem: str) -> str | None:
        """Id of the store decision a `[[PREFIX-NNNN]]` link names, if there is one."""
        snap = self.view.snapshot
        if not snap.is_stored_decision(stem):
            return None
        return stem.strip().upper()

    def _listed_plan(self, row) -> bool:
        where = row["logical_rel"] or row["rel"]
        archived = set(where.split("/")[:-1]) & self.view.profile.archive_dir_names
        regex = self.view.profile.plan_id_regex
        shaped = not regex or re.fullmatch(regex, row["entity_id"]) is not None
        return shaped and not archived

    def _typed(self, stem: str) -> LinkTarget:
        """A `[[ID]]` the name rules leave open: methodology records, documents,
        annotations, plan and result ids, workspace runs, docs, benchmarks."""
        from expnote.research.refs import shared_resolver

        found = shared_resolver(self.view).resolve(stem)
        if found.resolution == "ambiguous":
            return LinkTarget(None, "missing", title="ambiguous link")
        if not found.found:
            return LinkTarget(None, "missing")
        if not found.href:  # found, but the Web UI has no page for it
            return LinkTarget(None, found.ns or "missing", title=found.title)
        return LinkTarget(found.href, found.ns, found.key[1], found.status)

    def _run_or_missing(self, stem: str, whole: str | None = None) -> LinkTarget:
        # Typed ids keep their parent scope (`DOC-0001/ANN-1`, `DOC-0001/S01`).
        whole = whole or stem
        if self._run_shape is None or not self._run_shape.fullmatch(stem):
            return self._typed(whole)
        found = self.view.conn.execute(
            "SELECT resolution FROM links WHERE target_stem = ? "
            "AND resolution IN ('run', 'doc') LIMIT 1",
            (stem,),
        ).fetchone()
        if found is None:
            return self._typed(whole)
        kind = found["resolution"]
        if not self.run_app:
            return LinkTarget(None, kind)
        return LinkTarget(f"/#/{kind}/{quote(stem, safe='')}", kind)


# ---- the Markdown extension ---------------------------------------------------------


def _chip(text: str, kind: str, title: str | None = None) -> etree.Element:
    el = etree.Element("span")
    el.set("class", f"wl {kind}")
    if title:
        el.set("title", title)
    el.text = text
    return el


def _link(text: str, target: LinkTarget, title: str | None = None) -> etree.Element:
    title = title or target.title
    if target.href is None:
        missing = target.kind == "missing"
        return _chip(
            text,
            "missing" if missing else f"{target.kind}-plain",
            title or ("unresolved link" if missing else None),
        )
    el = etree.Element("a")
    el.set("href", target.href)
    el.set("class", f"wl {target.kind}" + (" typed" if target.ref else ""))
    if target.ref:
        el.set("data-ref", target.ref)
        if target.status:
            el.set("data-status", target.status)
    if title:
        el.set("title", title)
    el.text = text
    return el


def _split_alias(inner: str) -> tuple[str, str | None]:
    parts = re.split(r"\\?\|", inner, maxsplit=1)
    alias = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
    return parts[0].strip(), alias


# ---- images with a caption written in the image itself -------------------------------

# Words editors put in `![...]` by default: they name the image, they do not caption it.
_DEFAULT_ALTS = {"image", "images", "img", "alt", "alt text"}


def _caption_and_width(label: str | None) -> tuple[str | None, str | None]:
    """What `|...` of an image says: a caption, a width (`600`, `600x400`), or both
    (`caption|600`)."""
    caption, width = (label or "").strip(), None
    head, sep, last = caption.rpartition("|")
    if size := EMBED_WIDTH.fullmatch(last.strip()):
        width = size.group(1)
        caption = head.rstrip("\\").strip() if sep else ""
    return caption or None, width


def _captioned(image: etree.Element, caption: str | None) -> etree.Element:
    """`image`, followed by its caption as text of the page (inline Markdown and math
    included, and open to annotations). The page draws the two as one figure."""
    if caption is None:
        return image
    wrapper = etree.Element("span", {"class": "embed-figure"})
    wrapper.append(image)
    etree.SubElement(wrapper, "span", {"class": "embed-caption"}).text = caption
    return wrapper


def _drop_orphan_captions(root) -> None:
    """An image that is not shown already says its words in the link or chip that
    replaced it."""
    for el in list(root.iter("span")):
        if el.get("class") == "embed-figure" and el[0].tag != "img":
            del el[1:]


class CaptionedImagePattern(ImageInlineProcessor):
    """`![caption](file.png)`: the bracket text is the caption, unless it is only the
    file's name or an editor's default."""

    def __init__(self, md):
        super().__init__(IMAGE_LINK_RE, md)

    def handleMatch(self, m, data):  # noqa: N802 - markdown API
        image, start, end = super().handleMatch(m, data)
        if image is None:
            return image, start, end
        caption, width = _caption_and_width(self.getText(data, m.end(0))[0])
        if width:
            image.set("width", width)
            image.set("alt", _caption_and_width(image.get("alt"))[0] or "")
        name = PurePosixPath(local_target(image.get("src") or "") or "")
        if caption and (
            is_image(caption)
            or caption == name.stem
            or caption.casefold() in _DEFAULT_ALTS
        ):
            caption = None
        return _captioned(image, caption), start, end


class WikilinkPattern(InlineProcessor):
    def __init__(self, resolver: LinkResolver):
        super().__init__(r"(?<!!)\[\[([^\[\]\n]+?)\]\]")
        self.resolver = resolver

    def handleMatch(self, m, data):  # noqa: N802 - markdown API
        parsed = parse_link(m.group(1))
        name, heading = parsed.target, parsed.section
        label = parsed.label or (f"{name} › {heading}" if heading else name)
        target = self.resolver.note(name)
        view = self.resolver.view
        if target.href is None and view.context.resolved.research_dir and "." in name:
            found = find_attachment(view, name)
            if found:
                path = view.context.resolved.physical_path(found[0])
                if path.is_relative_to(view.context.resolved.research_dir):
                    base = api_base(view.project_id)
                    target = LinkTarget(
                        f"{base}/attachment/{quote(name, safe='')}",
                        "file",
                    )
        link = _link(label, target)
        if target.ref and heading:
            link.set("data-section", heading)
        return link, m.start(0), m.end(0)


class EmbedPattern(InlineProcessor):
    def __init__(self, resolver: LinkResolver):
        super().__init__(r"!\[\[([^\[\]\n]+?)\]\]")
        self.resolver = resolver

    def handleMatch(self, m, data):  # noqa: N802
        raw, label = _split_alias(m.group(1))
        name = raw.split("#", 1)[0].strip()
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if extension in IMAGE_EXTS:
            url = self.resolver.image(name, m.group(0))
            if not url:
                broken = url == BROKEN
                chip = _chip(
                    f"⚠ {name}" if broken else name,
                    "missing broken-attachment" if broken else "missing",
                    BROKEN_TITLE if broken else "image not found",
                )
                return chip, m.start(0), m.end(0)
            el = etree.Element("img")
            el.set("src", url)
            el.set("alt", name)
            el.set("loading", "lazy")
            el.set("class", "embed")
            self.resolver.warn(el)
            caption, width = _caption_and_width(label)
            if width:
                el.set("width", width)
            return _captioned(el, caption), m.start(0), m.end(0)
        if extension:
            self.resolver.file(name, m.group(0))
            return _chip(name, "file", "attachment"), m.start(0), m.end(0)
        link = _link(name, self.resolver.note(name), "embedded note (shown as a link)")
        return link, m.start(0), m.end(0)


class BareIdPattern(InlineProcessor):
    """A bare record id (`DSN-0033`, `RUN-001`) is a link when it names one live
    record: unknown and ambiguous ids stay text, and so does an id inside code,
    a link or math (those never reach this pattern as text)."""

    ANCESTOR_EXCLUDES = ("a",)

    def __init__(self, resolver: LinkResolver):
        super().__init__(BARE_ID_RE.pattern)
        self.resolver = resolver

    def handleMatch(self, m, data):  # noqa: N802 - markdown API
        target = self.resolver.record(m.group(0))
        if target is None:
            return None, None, None
        return _link(m.group(0), target), m.start(0), m.end(0)


# ---- embeds: a line holding only `![[target]]` shows the target's text ---------------

EMBED_MAX_CHARS = 6000
_EMBED_LINE = re.compile(r"[ ]{0,3}!\[\[([^\[\]\n]+?)\]\][ \t]*")
_HEADING_ID = re.compile(r'(<h[1-6])\sid="[^"]*"')


@dataclasses.dataclass(frozen=True)
class EmbedSource:
    """The text an embed shows, and where it comes from."""

    title: str
    href: str | None
    text: str
    doc_id: str | None = None  # a workspace doc: its images are served for this id
    page: str | None = None  # a stored document: its attachments are shown


def _embed_text(text: str, section: str) -> tuple[str, bool] | None:
    """`(markdown, cut)`: the text of an embed (only `section` when named), cut at a
    line boundary past `EMBED_MAX_CHARS`; None for a section that is not exactly one."""
    text = strip_frontmatter(text)
    if section:
        entries = ref_text.select_sections(ref_text.outline(text), section)
        if len(entries) != 1:
            return None
        lines = ref_text.split_lines(text)
        text = "\n".join(lines[entries[0]["startLine"] - 1 : entries[0]["endLine"]])
    if len(text) <= EMBED_MAX_CHARS:
        return text, False
    cut = text.rfind("\n", 0, EMBED_MAX_CHARS)
    text = text[: cut if cut > 0 else EMBED_MAX_CHARS]
    fences = sum(1 for ln in text.split("\n") if ln.lstrip().startswith(("```", "~~~")))
    return (text + "\n```" if fences % 2 else text), True


class EmbedBlock(BlockProcessor):
    """A paragraph of only `![[target]]` becomes a marked block with the target's
    rendered text (`fetch(target) -> EmbedSource | None`, `render(text, source)`
    -> HTML). Anything it cannot show, it leaves to the ordinary link chip."""

    def __init__(self, parser, fetch, render):
        super().__init__(parser)
        self.fetch, self.render = fetch, render

    def test(self, parent, block):
        return bool(_EMBED_LINE.fullmatch(block.strip("\n")))

    def run(self, parent, blocks):
        match = _EMBED_LINE.fullmatch(blocks[0].strip("\n"))
        parsed = parse_link(match.group(1))
        if not parsed.target or "." in parsed.target:  # an image or attachment
            return False
        source = self.fetch(parsed.target)
        shown = _embed_text(source.text, parsed.section) if source else None
        if shown is None:
            return False
        text, cut = shown
        # The rendered body is stashed whole: it was made by the same sanitising
        # engine as any body, and its headings must not repeat this page's ids.
        html = _HEADING_ID.sub(r"\1", self.render(text, source))
        block = etree.SubElement(parent, "div", {"class": "embed-note"})
        if cut:
            block.set("data-truncated", "true")
        head = etree.SubElement(block, "div", {"class": "embed-head"})
        label = source.title + (f" › {parsed.section}" if parsed.section else "")
        origin = etree.SubElement(
            head,
            "a" if source.href else "span",
            {"class": "embed-source", **({"href": source.href} if source.href else {})},
        )
        origin.text = label
        body = etree.SubElement(block, "div", {"class": "embed-body"})
        body.text = self.parser.md.htmlStash.store(html)
        if cut and source.href:
            more = etree.SubElement(
                block, "a", {"class": "embed-more", "href": source.href}
            )
            more.set("data-i18n", "core.embed.more")
            more.text = "Continue reading"
        blocks.pop(0)
        return True


def _render_embedded(resolver: LinkResolver, text: str, source: EmbedSource) -> str:
    """The body of a research embed: the same engine, one level down (no embeds)."""
    inner = LinkResolver(
        resolver.view,
        resolver.run_app,
        source=resolver.source,
        # The registered figures are those of the outer page.
        archived=None if source.page else resolver.archived,
        attached=attachments.page_files(resolver.view, source.page),
    )
    inner.embeds = False
    return _make_engine(resolver.view, resolver.run_app, resolver=inner).convert(text)


class HubRefPattern(InlineProcessor):
    """`[[hub]] #12, #13` -> the hub link and one decision link per number."""

    def __init__(self, resolver: LinkResolver, pattern: re.Pattern):
        super().__init__(pattern.pattern)
        self.resolver = resolver

    def handleMatch(self, m, data):  # noqa: N802
        project_id = self.resolver.view.project_id
        wrapper = etree.Element("span")
        wrapper.set("class", "hubref")
        piped = re.match(r"\\?\|(.*)", m.group("inner"), re.S)
        alias = piped.group(1).strip() if piped else None
        hub = _link(
            alias or self.resolver.hub or "",
            LinkTarget(page_url(project_id, "decisions"), "decisions"),
        )
        hub.tail = " "
        wrapper.append(hub)
        previous = hub
        for part in re.split(r"(#\d+)", m.group("nums")):
            if re.fullmatch(r"#\d+", part):
                previous = etree.SubElement(wrapper, "a")
                previous.set("href", page_url(project_id, "decision", part[1:]))
                previous.set("class", "wl decision")
                previous.text = part
            elif part:
                previous.tail = (previous.tail or "") + part
        return wrapper, m.start(0), m.end(0)


class StripComments(Preprocessor):
    """Drop `<!-- ... -->` (Obsidian hides them) and draw task boxes, outside code."""

    @staticmethod
    def _prose(text: str) -> str:
        text = HTML_COMMENT_RE.sub("", text)
        return TASK_LINE.sub(
            lambda m: m.group(1) + ("\u2610" if m.group(2) == " " else "\u2611"), text
        )

    def run(self, lines):
        text = "\n".join(lines)
        out, last = [], 0
        for fence in FencedBlockPreprocessor.FENCED_BLOCK_RE.finditer(text):
            out.append(self._prose(text[last : fence.start()]))
            out.append(fence.group(0))
            last = fence.end()
        out.append(self._prose(text[last:]))
        return "".join(out).split("\n")


@dataclasses.dataclass(frozen=True)
class MathToken:
    literal: str
    tex: str | None
    display: bool
    index: int
    indent: int


class StashMath(Preprocessor):
    """Swap math for stash placeholders, outside code, so Markdown cannot touch it.

    In a table row (every line, for table cells) `\\|` is the cell-escaped pipe, and
    math with a bare `|` is left as text, since the row splits there as in Obsidian.
    """

    def __init__(self, md, cells: bool, pattern: re.Pattern = MATH_RE):
        super().__init__(md)
        self.cells = cells
        self.pattern = pattern
        self.tokens: list[MathToken] = []
        self.math_index = 0

    def _stash(self, literal, tex=None, display=False, indent=0):
        token = f"\x02expnotemath:{len(self.tokens)}\x03"
        self.tokens.append(MathToken(literal, tex, display, self.math_index, indent))
        self.math_index += tex is not None
        return token

    def plain_text(self, text: str) -> str:
        """Recover visible math text for the document source scanner."""
        def restore(match):
            tex = self.tokens[int(match[1])].tex
            return "$" if tex is None else tex

        return MATH_TOKEN.sub(restore, text)

    def _swap(self, m) -> str:
        if m.group("code") or m.group("escaped"):
            return m.group(0)
        if m.group("dollar"):
            return self._stash(m.group(0))
        block = m.group("block")
        tex = m.group("inline")
        line = m.string[m.string.rfind("\n", 0, m.start()) + 1 : m.start()]
        if block is not None:
            # A block inside a blockquote or callout carries `> ` on its later lines.
            if QUOTE_MARKS.match(line):
                block = QUOTE_MARKS.sub("", block)
            tex = block.strip()
            if not tex:
                return m.group(0)
        if self.cells or TABLE_ROW.match(line):
            if UNESCAPED_PIPE.search(tex):
                return m.group(0)
            tex = tex.replace("\\|", "|")
        indent = len(line) - len(line.lstrip(" "))
        return self._stash(m.group(0), tex, block is not None, indent)

    def run(self, lines):
        self.tokens.clear()
        self.math_index = 0
        text = "\n".join(lines)
        out, last = [], 0
        for fence in FencedBlockPreprocessor.FENCED_BLOCK_RE.finditer(text):
            out.append(self.pattern.sub(self._swap, text[last : fence.start()]))
            out.append(fence.group(0))
            last = fence.end()
        out.append(self.pattern.sub(self._swap, text[last:]))
        return "".join(out).split("\n")


class ExpandMath(Treeprocessor):
    """Restore literals in attributes and code, and create spans in prose."""

    def __init__(self, md, stash):
        super().__init__(md)
        self.stash = stash

    def _attribute(self, value, *, escape_amp):
        def restore(match):
            token = self.stash.tokens[int(match[1])]
            literal = token.literal if token.tex is not None else "$"
            # The Markdown serializer keeps valid HTML entities verbatim.
            return literal.replace("&", "&amp;") if escape_amp else literal

        return MATH_TOKEN.sub(restore, value)

    def _code(self, match):
        token = self.stash.tokens[int(match[1])]
        lines = token.literal.split("\n")
        if len(lines) > 1:
            # The code parser already removed indentation around the token.
            start = match.string.rfind("\n", 0, match.start()) + 1
            before = match.string[start : match.start()]
            current_indent = len(before) - len(before.lstrip(" "))
            removed = " " * (token.indent - current_indent)
            lines[1:] = [line.removeprefix(removed) for line in lines[1:]]
        # The Markdown serializer keeps valid HTML entities verbatim.
        return "\n".join(lines).replace("&", "&amp;")

    def _expand(self, parent, node, field, position):
        value = getattr(node, field)
        if not value or "\x02expnotemath:" not in value:
            return position
        chunks = MATH_TOKEN.split(value)
        setattr(node, field, chunks[0])
        for key, tail in zip(chunks[1::2], chunks[2::2], strict=True):
            token = self.stash.tokens[int(key)]
            if token.tex is None:
                setattr(node, field, (getattr(node, field) or "") + "$" + tail)
                continue
            escaped_tex = token.tex.replace("&", "&amp;")
            span = etree.Element(
                "span",
                {
                    "class": "math",
                    "data-display": str(int(token.display)),
                    "data-math-index": str(token.index),
                    "data-tex": escaped_tex,
                },
            )
            span.text, span.tail = escaped_tex, tail
            parent.insert(position, span)
            position += 1
            node, field = span, "tail"
        return position

    def run(self, root):
        if not self.stash.tokens:
            return root
        for el in list(root.iter()):
            for name, value in el.attrib.items():
                literal = self._attribute(value, escape_amp=name not in {"src", "href"})
                el.set(name, literal)
            children = list(el)
            if el.tag == "code" and el.text:
                el.text = MATH_TOKEN.sub(self._code, el.text)
                position = 0
            else:
                position = self._expand(el, el, "text", 0)
            for child in children:
                position = self._expand(el, child, "tail", position + 1)
        return root


class NormalizeTopicLists(Preprocessor):
    """Give top-level list runs a paragraph boundary on either side."""

    def run(self, lines):
        out = []
        active = None
        in_table = False
        for i, line in enumerate(lines):
            if not line.strip():
                in_table = False
                out.append(line)
                continue
            starts_table = (
                "|" in line
                and i + 1 < len(lines)
                and "|" in lines[i + 1]
                and TABLE_SEPARATOR.fullmatch(lines[i + 1])
            )
            in_table = bool(in_table or starts_table)
            indent = len(line) - len(line.lstrip(" "))
            item = (
                TOPIC_LIST_ITEM.match(line)
                if not in_table and not TOPIC_THEMATIC_BREAK.fullmatch(line)
                else None
            )
            if item and (active is None or indent <= active[0]):
                current = (indent, item[2].endswith("."))
                if current != active and out and out[-1].strip():
                    out.append("")
                active = current
            elif active is not None and indent <= active[0]:
                if out[-1].strip():
                    out.append("")
                active = None
            out.append(line)
        return out


class InlineParagraph(BlockProcessor):
    """Send the entire fragment through the inline patterns as one paragraph."""

    def test(self, parent, block):
        return True

    def run(self, parent, blocks):
        etree.SubElement(parent, "p").text = "\n\n".join(blocks).strip()
        blocks.clear()


class SanitizeLinks(Treeprocessor):
    """Only http(s), mailto and in-page links survive; remote images become links."""

    def __init__(self, md, resolver, *, inline=False, allow_links=True):
        super().__init__(md)
        self.resolver = resolver
        self.inline = inline
        self.allow_links = allow_links

    def run(self, root):
        for el in list(root.iter()):
            if el.tag == "img":
                self._image(el)
            if el.tag == "a":
                if self.allow_links:
                    self._note_link(el)
                    self._anchor(el)
                else:
                    el.tag = "span"
                    el.attrib.clear()
        _drop_orphan_captions(root)
        return root

    def _note_link(self, el) -> None:
        href = (el.get("href") or "").strip()
        if self.resolver is None or "class" in el.attrib or href.startswith("#"):
            return
        literal = f"[{''.join(el.itertext())}]({href})"
        if name := local_target(href):
            self.resolver.file(name, literal)
        else:
            self.resolver.outside(href, literal, image=False)

    @staticmethod
    def _anchor(el) -> None:
        href = (el.get("href") or "").strip()
        lowered = href.lower()
        if lowered.startswith(SAFE_SCHEMES):
            el.set("target", "_blank")
            el.set("rel", "noopener noreferrer")
        elif not href.startswith("#") and "class" not in el.attrib:
            del el.attrib["href"]
            el.tag = "span"
            el.set("class", "wl missing")
            el.set("title", "link target is not allowed here")

    def _image(self, el) -> None:
        if self.inline:
            el.text = el.get("alt") or el.get("src")
            el.tag = "span"
            el.attrib.clear()
            return
        if "class" in el.attrib:  # produced by EmbedPattern
            return
        src = (el.get("src") or "").strip()
        alt = el.get("alt") or src
        name = local_target(src)
        literal = f"![{el.get('alt') or ''}]({src})"
        broken = False
        if not name:
            self.resolver.outside(src, literal, image=True)
        else:
            url = self.resolver.image(name, literal)
            broken = url == BROKEN
            if url:
                el.set("src", url)
                el.set("class", "embed")
                el.set("loading", "lazy")
                self.resolver.warn(el)
                return
        el.attrib.clear()
        el.text = alt
        if src.lower().startswith(SAFE_SCHEMES):
            el.tag = "a"
            el.set("href", src)
            el.set("target", "_blank")
            el.set("rel", "noopener noreferrer")
        elif broken:
            el.text = f"⚠ {alt}"
            el.tag = "span"
            el.set("class", "wl missing broken-attachment")
            el.set("title", BROKEN_TITLE)
        else:
            el.tag = "span"
            el.set("class", "wl missing")
            el.set("title", "image outside the vault is not shown")


class ObsidianExtension(Extension):
    def __init__(
        self,
        resolver: LinkResolver,
        cells: bool = False,
        *,
        inline=False,
        allow_links=True,
    ):
        super().__init__()
        self.resolver = resolver
        self.cells = cells
        self.inline = inline
        self.allow_links = allow_links

    def extendMarkdown(self, md):  # noqa: N802
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.preprocessors.register(StripComments(md), "strip_comments", 30)
        math = StashMath(md, self.cells)
        md.preprocessors.register(math, "stash_math", 29)
        md.treeprocessors.register(ExpandMath(md, math), "expand_math", 8)
        # Above `escape` (180) so a table-escaped pipe is still a pipe here.
        hub = decision_hub_pattern(self.resolver.view.profile)
        if hub is not None:
            md.inlinePatterns.register(
                HubRefPattern(self.resolver, hub), "hub_ref", 188
            )
        md.inlinePatterns.register(EmbedPattern(self.resolver), "embed", 187)
        md.inlinePatterns.register(CaptionedImagePattern(md), "image_link", 150)
        md.inlinePatterns.register(WikilinkPattern(self.resolver), "wikilink", 186)
        if not self.inline:
            md.inlinePatterns.register(BareIdPattern(self.resolver), "bare_id", 45)
            if self.resolver.embeds and not self.cells:
                md.parser.blockprocessors.register(
                    EmbedBlock(
                        md.parser,
                        self.resolver.embed_source,
                        lambda text, source: _render_embedded(
                            self.resolver, text, source
                        ),
                    ),
                    "embed_block",
                    12,
                )
        md.treeprocessors.register(
            SanitizeLinks(
                md, self.resolver, inline=self.inline, allow_links=self.allow_links
            ),
            "sanitize_links",
            0,
        )


def strip_frontmatter(text: str) -> str:
    text = normalize_text(text)
    try:
        fm_text, body = split_frontmatter(text)
    except Exception:  # noqa: BLE001 - unparsable frontmatter: show the text as is
        return text
    return body if fm_text is not None else text


def _make_engine(
    view: ProjectView,
    run_app: bool = False,
    cells: bool = False,
    *,
    source=None,
    archived=None,
    attached=None,
    archived_first=False,
    inline: bool = False,
    allow_links: bool = True,
    resolver: LinkResolver | None = None,
) -> markdown.Markdown:
    """The one Markdown engine construction, shared by `_engine`,
    `TopicRenderer` and the inline fragments. Inline engines carry only the
    Obsidian extension (plus the one-paragraph block processor) and never
    the block extensions; a caller may pass a shared `resolver` so a
    renderer's engines reuse one link cache, as `TopicRenderer` does."""
    if resolver is None:
        resolver = LinkResolver(
            view, run_app, source=source, archived=archived, attached=attached,
            archived_first=archived_first,
        )  # fmt: skip
    if inline:
        engine = markdown.Markdown(
            extensions=[
                ObsidianExtension(resolver, inline=True, allow_links=allow_links)
            ],
            output_format="html",
        )
        engine.parser.blockprocessors.register(
            InlineParagraph(engine.parser), "inline_paragraph", 100
        )
        return engine
    return markdown.Markdown(
        extensions=[
            "fenced_code",
            "sane_lists",
            "tables",
            "toc",
            ObsidianExtension(resolver, cells),
        ],
        extension_configs={
            "toc": {"slugify": slugify_unicode, "anchorlink": False},
            "tables": {"use_align_attribute": True},
        },
        output_format="html",
    )


def _engine(
    view: ProjectView, run_app: bool, cells: bool = False, **images
) -> markdown.Markdown:
    return _make_engine(view, run_app, cells, **images)


# ---- what a text shows --------------------------------------------------------------

_FILE_EXT = re.compile(r"\.(?:7z|[a-z][a-z0-9]{0,7})", re.I)
_WEB_PAGE_EXTS = {".html", ".htm", ".php", ".asp", ".aspx", ".jsp"}


def _is_file_name(name: str) -> bool:
    return bool(_FILE_EXT.fullmatch(PurePosixPath(name).suffix))


class EmbeddedFiles(LinkResolver):
    """The images and files that rendering a text asks for, as `{name: the text that
    names it}`. It takes the place of the resolver, so it sees what a page shows:
    nothing inside code, and every way Markdown has to write an image. The text of an
    embedded page is left out: its files belong to that page."""

    def __init__(self):
        self.view = SimpleNamespace(
            profile=SimpleNamespace(legacy_decision_table=None), project_id=""
        )
        self.embeds = False
        self.images: dict[str, str] = {}
        self.files: dict[str, str] = {}
        self.notes: dict[str, str] = {}
        self.remote_images: dict[str, str] = {}
        self.remote_files: dict[str, str] = {}

    def image(self, name, literal):
        if is_image(name) or not _is_file_name(name):
            self.images.setdefault(name, literal)
        else:
            self.files.setdefault(name, literal)

    def file(self, name, literal):
        if _is_file_name(name):
            self.files.setdefault(name, literal)

    def outside(self, target, literal, *, image):
        if image:
            self.remote_images.setdefault(target, literal)
        elif target.lower().startswith(("http://", "https://")):
            suffix = PurePosixPath(unquote(urlsplit(target).path)).suffix.lower()
            if _FILE_EXT.fullmatch(suffix) and suffix not in _WEB_PAGE_EXTS:
                self.remote_files.setdefault(target, literal)

    def note(self, target):
        self.notes.setdefault(target, f"[[{target}]]")
        self.file(target, f"[[{target}]]")
        return LinkTarget("#", "note")

    def record(self, token):
        return None


def embedded_files(text: str) -> EmbeddedFiles:
    """The images and files that the page of `text` shows or links to: those of both
    ways a page is rendered (with and without list boundaries), and the frontmatter's
    `figures`."""
    found = EmbeddedFiles()
    body = strip_frontmatter(text)
    for lists in (False, True) if "[" in body or "<http" in body else ():
        engine = _make_engine(None, resolver=found)
        if lists:
            engine.preprocessors.register(
                NormalizeTopicLists(engine), "topic_lists", 24
            )
        engine.convert(body)
    figures = parse_note(Path("page.md"), "page.md", text).get("figures")
    for item in figures if isinstance(figures, list) else []:
        if isinstance(item, str) and item.strip():
            found.image(item, f"figures: {item}")
    for target in found.remote_images:  # an image renders as a link to it
        found.remote_files.pop(target, None)
    return found


def render_markdown(
    text: str,
    view: ProjectView,
    *,
    run_app: bool = False,
    source=None,
    archived=None,
    attached=None,
    archived_first=False,
) -> str:
    """HTML for a note body (frontmatter removed if still present)."""
    engine = _engine(
        view, run_app, source=source, archived=archived, attached=attached,
        archived_first=archived_first,
    )  # fmt: skip
    return engine.convert(strip_frontmatter(text))


def render_topic_markdown(
    text: str, view: ProjectView, *, frontmatter: bool = False, attached=None
) -> str:
    """Render Topic prose with list boundaries independent of document anchors."""
    engine = _engine(view, False, attached=attached)
    # Math and fenced code have already been stashed at this point.
    engine.preprocessors.register(NormalizeTopicLists(engine), "topic_lists", 24)
    return engine.convert(strip_frontmatter(text) if frontmatter else text)


def render_topic_inline(
    text: str, view: ProjectView, *, allow_links: bool = True
) -> str:
    """Render a phrasing fragment for a title, link label or control."""
    engine = _make_engine(view, False, inline=True, allow_links=allow_links)
    return engine.convert(text).removeprefix("<p>").removesuffix("</p>")


class TopicRenderer:
    """Reusable Markdown engines and LinkResolver for Topic payloads."""

    def __init__(self, view: ProjectView):
        resolver = LinkResolver(view, False)
        self._block_engine = _make_engine(view, False, resolver=resolver)
        self._block_engine.preprocessors.register(
            NormalizeTopicLists(self._block_engine), "topic_lists", 24
        )
        self._inline_engine = _make_engine(
            view, False, inline=True, allow_links=True, resolver=resolver
        )
        self._label_engine = _make_engine(
            view, False, inline=True, allow_links=False, resolver=resolver
        )

    def block(self, text: str, *, frontmatter: bool = False) -> str:
        self._block_engine.reset()
        return self._block_engine.convert(
            strip_frontmatter(text) if frontmatter else text
        )

    def inline(self, text: str) -> str:
        self._inline_engine.reset()
        return (
            self._inline_engine.convert(text).removeprefix("<p>").removesuffix("</p>")
        )

    def label(self, text: str) -> str:
        self._label_engine.reset()
        return self._label_engine.convert(text).removeprefix("<p>").removesuffix("</p>")


BREAK_RE = re.compile(r"<br\s*/?>", re.I)
ONE_PARAGRAPH = re.compile(r"^<p>(.*)</p>$", re.S)


def render_inline_cells(
    cells: list[str], view: ProjectView, *, run_app: bool = False, **images
) -> list[str]:
    """Inline HTML for table cells: links, code, bold; a literal `<br>` is a line break.

    Goes through the same sanitising engine as note bodies, so raw tags stay escaped;
    the only tag added here is the `<br>` that separates rendered segments.
    """
    engine = _engine(view, run_app, cells=True, **images)
    rendered = []
    for cell in cells:
        segments = []
        for segment in BREAK_RE.split(cell):
            engine.reset()
            html = engine.convert(segment.strip()) if segment.strip() else ""
            single = ONE_PARAGRAPH.match(html)
            lone = single and "<p>" not in html[3:]
            segments.append(single.group(1) if lone else html)
        rendered.append("<br>".join(segments))
    return rendered


# ---- the `runs_doc` profile: workspace Analysis / Doc prose ------------------------


@dataclasses.dataclass(frozen=True)
class RenderProfile:
    """How one kind of document body is rendered by the single engine.

    `research_full` (vault notes) is the engine above. `runs_doc` renders the
    workspace Run Analysis and Doc bodies kept in SQLite: raw HTML stays
    escaped text, HTML comments and `- [ ]` lines are left as written, math,
    headings (for the outline) and `mermaid` fences are on, `{{chart:id}}` lines
    expand to chart sections, `[[run_id]]` / bare run ids link to the run page and
    images point at the doc's asset endpoint.
    """

    name: str
    strip_comments: bool
    doc_charts: bool
    workspace_run_links: bool
    strict_math: bool
    doc_assets: bool


RESEARCH_FULL = RenderProfile(
    "research_full",
    strip_comments=True,
    doc_charts=False,
    workspace_run_links=False,
    strict_math=False,
    doc_assets=False,
)
RUNS_DOC = RenderProfile(
    "runs_doc",
    strip_comments=False,
    doc_charts=True,
    workspace_run_links=True,
    strict_math=True,
    doc_assets=True,
)
PROFILES = {RESEARCH_FULL.name: RESEARCH_FULL, RUNS_DOC.name: RUNS_DOC}

DOC_CHART_LINE = re.compile(r"^[ ]{0,3}\{\{\s*chart:([A-Za-z0-9_.-]+)\s*\}\}[ \t]*$")
CHART_TOKEN = re.compile("^\x02expnotechart:(\\d+)\x03$")
DOC_ASSET_EXTS = frozenset(IMAGE_EXTS)
_RUN_MARK = re.compile("\x02expnote(run|ref):(.*?)\x03")
_RUN_ANCHOR = re.compile(r'<a data-run-link="([^"]*)" href="([^"]*)">')


def doc_asset_image_url(doc_id: str, name: str) -> str:
    """The same-origin URL of an image kept beside a workspace doc."""
    return f"/api/docs/{quote(doc_id, safe='')}/assets/{quote(name, safe='/')}"


class DocChartExtension(Extension):
    """`{{chart:id}}` on its own line becomes a block `<section class="doc-chart">`.

    Two steps keep it out of code and out of the heading outline: a preprocessor
    (ahead of math, skipping fenced code) swaps the line for a stash sentinel, and
    a treeprocessor (after math expansion) replaces the paragraph that holds only
    that sentinel. A `{{chart:id}}` anywhere else stays literal text.
    """

    def extendMarkdown(self, md):  # noqa: N802 - markdown API
        charts: list[str] = []
        md.preprocessors.register(_ChartLines(md, charts), "doc_chart_lines", 28)
        md.treeprocessors.register(_ChartSections(md, charts), "doc_chart_sections", 7)


class _ChartLines(Preprocessor):
    def __init__(self, md, charts):
        super().__init__(md)
        self.charts = charts

    def _prose(self, text: str) -> str:
        lines = text.split("\n")
        for i, line in enumerate(lines):
            match = DOC_CHART_LINE.match(line)
            if match:
                self.charts.append(match.group(1))
                lines[i] = f"\n\x02expnotechart:{len(self.charts) - 1}\x03\n"
        return "\n".join(lines)

    def run(self, lines):
        self.charts.clear()
        text = "\n".join(lines)
        out, last = [], 0
        for fence in FencedBlockPreprocessor.FENCED_BLOCK_RE.finditer(text):
            out.append(self._prose(text[last : fence.start()]))
            out.append(fence.group(0))
            last = fence.end()
        out.append(self._prose(text[last:]))
        return "".join(out).split("\n")


class _ChartSections(Treeprocessor):
    def __init__(self, md, charts):
        super().__init__(md)
        self.charts = charts

    def run(self, root):
        if not self.charts:
            return root
        for parent in list(root.iter()):
            for index, child in enumerate(list(parent)):
                match = (
                    CHART_TOKEN.match(child.text or "")
                    if child.tag == "p" and len(child) == 0
                    else None
                )
                if not match:
                    continue
                parent[index] = self._section(self.charts[int(match[1])], child.tail)
        return root

    @staticmethod
    def _section(chart_id: str, tail) -> etree.Element:
        section = etree.Element(
            "section", {"class": "doc-chart", "data-chart-id": chart_id}
        )
        title = etree.SubElement(section, "div", {"class": "doc-chart-title"})
        etree.SubElement(title, "code").text = chart_id
        body = etree.SubElement(section, "div", {"class": "doc-chart-body"})
        body.text = "Loading chart..."
        section.tail = tail
        return section


class WorkspaceRunLinkPattern(Treeprocessor):
    """`[[run_id]]`, bare active run ids and bare record ids become links.

    It walks the finished tree (text outside code, links and math), so an id in
    a code span, a link label or a URL is left alone; `[[unknown]]` loses its
    brackets. With `typed_refs` every found target, a run included, is the same
    typed link (`wl typed <ns>`, `data-ref`, `data-status`); a run link also keeps
    its `data-run-link` hook. Without it a run is the legacy
    `<a href="#/run/ID" data-run-link="ID">`.
    """

    SKIP = frozenset({"code", "pre", "a", "script", "style"})

    def __init__(self, md, active_run_ids, typed_refs=None):
        super().__init__(md)
        self.active = frozenset(active_run_ids or ())
        self.typed_refs = typed_refs
        self.refs: list[tuple[dict, ParsedLink]] = []

    def _typed_mark(self, found: dict, parsed: ParsedLink) -> str:
        self.refs.append((found, parsed))
        return f"\x02expnoteref:{len(self.refs) - 1}\x03"

    def _wikilink(self, inner: str) -> str:
        """Resolve a bracketed `[[...]]` through `typed_refs` first so ambiguous
        ids never silently pick a run and `[[run|label]]`/`[[run#sec]]`/`[[ws:run]]`
        render as links; fall back to the legacy active-run pass when unset."""
        if self.typed_refs is None:
            return f"\x02expnoterun:{inner}\x03" if inner in self.active else inner
        parsed = parse_link(inner)
        found = self.typed_refs(parsed.target) if parsed.target else None
        if found and found.get("resolution") == "ambiguous":
            return self._typed_mark(found, parsed)
        if found and found.get("href"):
            return self._typed_mark(found, parsed)
        return f"\x02expnoterun:{inner}\x03" if inner in self.active else inner

    def _bare_run(self, run_id: str) -> str:
        if self.typed_refs is not None:
            found = self.typed_refs(run_id)
            if found and found.get("ns") == "run" and bare_record(found):
                return self._typed_mark(found, ParsedLink(run_id, "", "", False))
        return f"\x02expnoterun:{run_id}\x03"

    def _bare_ids(self, text: str) -> str:
        """Link the bare record ids (`DSN-0033`) of plain text that name one live
        record; unknown and ambiguous ids stay text."""

        def link(match: re.Match) -> str:
            found = self.typed_refs(match.group())
            if not found or not bare_record(found):
                return match.group()
            return self._typed_mark(found, ParsedLink(match.group(), "", "", False))

        return BARE_ID_RE.sub(link, text)

    def _mark(self, text: str) -> str:
        from expnote.links import _render_run_links

        # `![[x]]` that is not a block embed is an ordinary link: no stray `!`.
        text = text.replace("![[", "[[")
        marked = _render_run_links(
            text,
            self.active,
            active_wikilink=self._wikilink,
            active_bare=self._bare_run,
            inactive_wikilink=self._wikilink,
        )
        if self.typed_refs is None:
            return marked
        # `split` yields text, kind, id, text, ...: only the text can hold a bare id.
        out = []
        for index, piece in enumerate(_RUN_MARK.split(marked)):
            if index % 3 == 0:
                out.append(self._bare_ids(piece))
            elif index % 3 == 1:
                out.append(f"\x02expnote{piece}:")
            else:
                out.append(f"{piece}\x03")
        return "".join(out)

    @staticmethod
    def _anchor(run_id: str) -> etree.Element:
        link = etree.Element(
            "a", {"href": "#/run/" + quote(run_id, safe=""), "data-run-link": run_id}
        )
        link.text = run_id
        return link

    def _ref_anchor(self, index: int) -> etree.Element:
        found, parsed = self.refs[index]
        if found.get("resolution") == "ambiguous":
            # Several things answer to this name: never linked, never guessed.
            names = [str(c.get("id")) for c in found.get("candidates") or ()]
            note = f"{len(names)} candidates: {', '.join(names[:8])}"
            span = etree.Element("span", {"class": "wl ambiguous", "title": note})
            span.text = parsed.label or parsed.target
            return span
        href = found.get("href") or ""
        link = etree.Element(
            "a",
            {
                "href": "/research/" + href if href.startswith("#") else href,
                "class": f"wl typed {found.get('ns') or ''}".strip(),
                "data-ref": found["ref"],
            },
        )
        if found.get("ns") == "run":
            link.set("data-run-link", found["ref"])
        if found.get("status"):
            link.set("data-status", found["status"])
        if parsed.section:
            link.set("data-section", parsed.section)
        link.text = parsed.label or (
            f"{parsed.target} › {parsed.section}" if parsed.section else parsed.target
        )
        return link

    def _split(self, parent, node, field, position):
        value = getattr(node, field)
        if not value:
            return
        marked = self._mark(value)
        if marked == value:
            return
        chunks = _RUN_MARK.split(marked)
        setattr(node, field, chunks[0])
        for kind, ident, tail in zip(
            chunks[1::3], chunks[2::3], chunks[3::3], strict=True
        ):
            link = (
                self._anchor(ident) if kind == "run" else self._ref_anchor(int(ident))
            )
            link.tail = tail
            parent.insert(position, link)
            position += 1

    def run(self, root):
        self._walk(root)
        return root

    def _walk(self, el):
        if el.tag in self.SKIP or (
            el.tag == "span" and "math" in (el.get("class") or "").split()
        ):
            return
        children = list(el)
        self._split(el, el, "text", 0)
        for child in children:
            self._walk(child)
            self._split(el, child, "tail", list(el).index(child) + 1)


class RunsSanitizeLinks(SanitizeLinks):
    """`SanitizeLinks` for workspace docs: images resolve to the doc's assets."""

    def __init__(self, md, doc_id):
        super().__init__(md, None)
        self.doc_id = doc_id

    @staticmethod
    def _anchor(el) -> None:
        href = (el.get("href") or "").strip()
        lowered = href.lower()
        if lowered.startswith(SAFE_SCHEMES):
            el.set("target", "_blank")
            el.set("rel", "noopener noreferrer")
        elif (
            not href.startswith(("#", "/"))
            or unquote(href).startswith(("//", "/\\"))
        ) and "class" not in el.attrib and "data-run-link" not in el.attrib:
            el.attrib.pop("href", None)
            el.tag = "span"
            el.set("class", "wl missing")
            el.set("title", "link target is not allowed here")

    def _image(self, el) -> None:
        src = (el.get("src") or "").strip()
        alt = el.get("alt") or src
        name = local_target(src)
        if (
            name
            and self.doc_id
            and not name.startswith("/")
            and ".." not in name.split("/")
            and name.rsplit(".", 1)[-1].lower() in DOC_ASSET_EXTS
        ):
            el.set("src", doc_asset_image_url(self.doc_id, name.removeprefix("./")))
            el.set("class", "embed")
            el.set("loading", "lazy")
            return
        if name and name.startswith("/api/docs/"):
            el.set("src", name)
            el.set("class", "embed")
            el.set("loading", "lazy")
            return
        el.attrib.clear()
        el.text = alt
        if src.lower().startswith(SAFE_SCHEMES):
            el.tag = "a"
            el.set("href", src)
            el.set("target", "_blank")
            el.set("rel", "noopener noreferrer")
        else:
            el.tag = "span"
            el.set("class", "wl missing")
            el.set("title", "image outside the doc is not shown")


class RunsDocExtension(Extension):
    def __init__(self, profile, active_run_ids, doc_id, typed_refs=None, embed=None):
        super().__init__()
        self.profile = profile
        self.active_run_ids = active_run_ids
        self.doc_id = doc_id
        self.typed_refs = typed_refs
        self.embed = embed

    def _render_embedded(self, text: str, source: EmbedSource) -> str:
        """An embedded body: the same profile and resolvers, one level down."""
        return render_runs_markdown(
            text,
            self.active_run_ids,
            doc_id=source.doc_id,
            profile=self.profile,
            typed_refs=self.typed_refs,
        )

    def extendMarkdown(self, md):  # noqa: N802 - markdown API
        profile = self.profile
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.inlinePatterns.register(CaptionedImagePattern(md), "image_link", 150)
        if profile.strip_comments:
            md.preprocessors.register(StripComments(md), "strip_comments", 30)
        pattern = MATH_RE_STRICT if profile.strict_math else MATH_RE
        math = StashMath(md, False, pattern)
        md.preprocessors.register(math, "stash_math", 29)
        md.treeprocessors.register(ExpandMath(md, math), "expand_math", 8)
        if profile.workspace_run_links:
            if self.embed is not None:
                md.parser.blockprocessors.register(
                    EmbedBlock(md.parser, self.embed, self._render_embedded),
                    "embed_block",
                    12,
                )
            md.treeprocessors.register(
                WorkspaceRunLinkPattern(md, self.active_run_ids, self.typed_refs),
                "run_links",
                6,
            )
        md.treeprocessors.register(
            RunsSanitizeLinks(md, self.doc_id if profile.doc_assets else None),
            "sanitize_links",
            0,
        )


class _AnnotateExtension(Extension):
    def extendMarkdown(self, md):  # noqa: N802 - the Markdown extension hook
        md.treeprocessors.register(AnnotateMetadata(md), "annotation_metadata", 1)


def render_runs_markdown(
    text: str,
    active_run_ids=None,
    *,
    doc_id: str | None = None,
    profile: RenderProfile = RUNS_DOC,
    typed_refs=None,
    embed=None,
    annotate: bool = False,
) -> str:
    """HTML for a workspace Run analysis or Doc body (the `runs_doc` profile).

    `annotate` adds the block metadata an annotation anchors to
    (`data-block-idx`, `data-section-path`), as a discussion body carries.

    `typed_refs(target) -> dict | None` (a `ResolvedRef.to_dict()` of a found
    thing) turns `[[DSN-0001]]`-style ids, runs included, and bare record ids into
    links with `data-ref` and `data-status`; without it they lose their brackets.
    `embed(target) -> EmbedSource | None` lets a line holding only `![[target]]`
    show the target's text (one level deep: an embedded body has no embeds).
    """
    extensions = ["fenced_code", "sane_lists", "tables", "toc"]
    if profile.doc_charts:
        extensions.append(DocChartExtension())
    extensions.append(
        RunsDocExtension(profile, active_run_ids, doc_id, typed_refs, embed)
    )
    if annotate:
        extensions.append(_AnnotateExtension())
    engine = markdown.Markdown(
        extensions=extensions,
        extension_configs={
            "toc": {"slugify": slugify_unicode, "anchorlink": False},
            "tables": {"use_align_attribute": True},
        },
        output_format="html",
    )
    html = engine.convert(text or "")
    # The serializer sorts attributes; keep the legacy `href` then `data-run-link`.
    return _RUN_ANCHOR.sub(r'<a href="\2" data-run-link="\1">', html)


class AnnotateMetadata(Treeprocessor):
    """Stable metadata on the rendered version, independent of KaTeX DOM."""

    def run(self, root):
        section = []
        block = 0
        for el in root.iter():
            if re.fullmatch(r"h[1-6]", el.tag):
                level = int(el.tag[1])
                section = section[: level - 1] + ["".join(el.itertext())]
            if el.tag in {
                "p",
                "li",
                "blockquote",
                "pre",
                "table",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
            }:
                el.set("data-block-idx", str(block))
                el.set("data-section-path", json.dumps(section, ensure_ascii=False))
                block += 1
        for idx, table in enumerate(root.iter("table")):
            table.set("data-table-idx", str(idx))
            for row, tr in enumerate(table.iter("tr")):
                for col, cell in enumerate(tr):
                    cell.set("data-table-idx", str(idx))
                    cell.set("data-row", str(row))
                    cell.set("data-col", str(col))
        return root


class AnnotationReference(InlineProcessor):
    """`[[...]]` annotation references in every spelling the address grammar
    accepts: a full scoped address (`[[DOC-0042/ANN-1]]`,
    `[[topic:<id>/ANN-3]]`, `<note_uid>/ANN-1`), a bare local number in the
    rendered document's scope (`[[ANN-1]]`, via `context_scope`), and the
    legacy global id (`[[ANN-0171]]`). The pattern only finds `[[...]]`
    tokens; `annotation_address.parse_address` decides what is inside, and
    anything that is not an annotation address falls through to the
    wikilink pattern (priority 186). Resolved references emit the scoped
    label text plus `data-address`, with a href chosen by the target
document's kind."""

    def __init__(self, store, project, *, context_scope=None, version_seq=None):
        super().__init__(r"\[\[([^\[\]\n]+?)\]\]")
        self.store, self.project = store, project
        self.context_scope = context_scope
        self.version_seq = version_seq

    def _resolve(self, inside):
        from expnote.research.annotation_address import (
            parse_address,
            resolve_annotation,
        )
        from expnote.research.errors import ResearchError

        try:
            parsed = parse_address(inside)
        except ResearchError:
            return False, None  # not an annotation address: wikilink territory
        if self.store is None:
            return False, None
        if not hasattr(self.store, "conn"):
            # A minimal store (unit stubs) only knows the legacy global id.
            try:
                return True, self.store.get(
                    "annotations", parsed.legacy_id or parsed.raw
                )
            except ResearchError:
                return True, None
        try:
            row = resolve_annotation(
                self.store,
                inside,
                scope=self.context_scope,
                published=True,
                parent_version=(
                    self.version_seq
                    if parsed.supplement_slot
                    and parsed.scope_id == _supplement_scope(self.context_scope)
                    else None
                ),
            )
        except ResearchError:
            return True, None
        return True, row

    def _doc_row(self, doc_id):
        if self.store is None or doc_id is None:
            return None
        try:
            return self.store.get("discussion_docs", doc_id)
        except Exception:  # noqa: BLE001 - a stub/unknown store just loses the kind
            return None

    def _href(self, ann, address):
        if not ann.get("doc_id"):
            return page_url(self.project, "m", ann["id"])
        row = self._doc_row(ann["doc_id"])
        kind = row.get("doc_kind") if row else None
        query = f"?v={ann.get('version_seq')}&ann={quote(address, safe='')}"
        if kind in ("plan", "evidence", "result", "analysis"):
            if kind == "plan":
                ident = (row.get("note_uid") or "") if row else ""
                ident = ident or ann["doc_id"]
                # The plan page is addressed by its business id; when the
                # row carries none, the DOC id is what a caller can use.
                return page_url(self.project, "plan", ident) + query
            stem = ""
            if row and row.get("file_key"):
                stem = PurePosixPath(str(row["file_key"])).name
                stem = stem[:-3] if stem.endswith(".md") else stem
            if kind in ("result", "analysis"):
                return page_url(self.project, "note", stem or ann["doc_id"]) + query
            return page_url(self.project, "ev", stem or ann["doc_id"]) + query
        return (
            page_url(self.project, "methodology", "doc", ann["doc_id"]) + query
        )

    def handleMatch(self, m, data):  # noqa: N802
        from expnote.research.annotation_address import (
            label_for,
            render_address,
            scope_of,
        )

        inside = m[1].strip()
        is_annotation, ann = self._resolve(inside)
        if not is_annotation:
            return None, None, None
        if ann is None or ann.get("visibility") != "published":
            el = etree.Element("span", {"class": "annotation-reference broken"})
            el.text = f"[[{m[1]}]]"
            return el, m.start(), m.end()
        try:
            scope = scope_of(ann)
            local_no = ann.get("local_no")
        except Exception:  # noqa: BLE001 - legacy-shaped rows fall back to the id
            scope, local_no = None, None
        if scope is not None and local_no is not None:
            address = render_address(scope.kind, scope.id, int(local_no))
        else:
            address = ann["id"]
        label = label_for(ann, context_scope=self.context_scope)
        el = etree.Element(
            "span", {"class": "annotation-reference", "data-address": address}
        )
        a = etree.SubElement(
            el, "a", {"href": self._href(ann, address), "data-address": address}
        )
        a.text = label
        for cls, text in [
            ("quote", json.loads(ann["anchor_json"]).get("exact", "")),
            ("body", ann["body"]),
            ("status", ann["status"]),
        ]:
            etree.SubElement(el, "span", {"class": cls}).text = text
        if ann.get("decision_number"):
            etree.SubElement(
                el,
                "a",
                {
                    "href": page_url(
                        self.project, "decision", str(ann["decision_number"])
                    )
                },
            ).text = f"Decision #{ann['decision_number']}"
        return el, m.start(), m.end()


_SUPPLEMENT_SLOT = re.compile(r"S\d+")


def _supplement_field(row, *names):
    for name in names:
        try:
            value = row.get(name) if isinstance(row, dict) else row[name]
        except (KeyError, IndexError, TypeError):
            continue
        if value is not None:
            return value
    return None


def _supplement_scope(context_scope):
    """The doc id a render `context_scope` names, or None."""
    if context_scope is None:
        return None
    if isinstance(context_scope, dict):
        kind, ident = context_scope.get("kind"), context_scope.get("id")
    else:
        try:
            kind, ident = context_scope.kind, context_scope.id
        except AttributeError:
            return None
    return str(ident) if kind == "doc" and ident else None


class SupplementReference(InlineProcessor):
    """`[[S01]]` / `[[S01#3.2]]` in a main document body.

    Only a slot bound to the rendered main-document version resolves
    (to that version's child document); anything else falls through to
    the wikilink pattern unchanged. The label is exactly the wikilink
    label, so the canonical text (and every annotation anchor computed
    from it) is the same whether the reference resolves or not. Code
    spans and stashed math never reach inline patterns, so references
    there stay literal as before."""

    def __init__(
        self, project, entries, *, parent_id=None, parent_version=None
    ):
        super().__init__(r"(?<!!)\[\[([^\[\]\n]+?)\]\]")
        self.project = project
        self.parent_id = parent_id
        self.parent_version = parent_version
        self.entries = {}
        for entry in entries or []:
            slot = _supplement_field(entry, "slot")
            if slot and _SUPPLEMENT_SLOT.fullmatch(str(slot).strip().upper()):
                self.entries[str(slot).strip().upper()] = entry

    def _href(self, slot, entry, section):
        child = _supplement_field(entry, "docId", "doc_id")
        child_version = _supplement_field(entry, "versionSeq", "version_seq")
        if not child or child_version is None:
            return None
        parent = self.parent_id
        address = _supplement_field(entry, "address")
        if parent is None and address and "/" in str(address):
            parent = str(address).rsplit("/", 1)[0]
        query = [f"v={int(child_version)}"]
        if parent:
            query.append(f"parent={quote(str(parent), safe='')}")
        if self.parent_version is not None:
            query.append(f"pv={int(self.parent_version)}")
        query.append(f"slot={slot}")
        if section:
            query.append(f"section={quote(section, safe='')}")
        return page_url(
            self.project, "methodology", "doc", str(child)
        ) + "?" + "&".join(query)

    def handleMatch(self, m, data):  # noqa: N802 - markdown API
        raw, alias = _split_alias(m.group(1))
        base, _, heading = raw.partition("#")
        slot = base.strip().upper()
        entry = self.entries.get(slot)
        if entry is None:
            return None, None, None
        section = heading.strip()
        href = self._href(slot, entry, section)
        if href is None:
            return None, None, None
        name = link_target(raw)
        label = alias or (f"{name} › {section}" if section else name)
        el = etree.Element(
            "a",
            {
                "href": href,
                "class": "wl supplement",
                "data-slot": slot,
            },
        )
        address = _supplement_field(entry, "address")
        if address:
            el.set("data-address", str(address))
        el.text = label
        return el, m.start(0), m.end(0)


def render_discussion(
    text,
    view,
    store,
    *,
    normalize_lists=True,
    run_app=False,
    source=None,
    archived=None,
    attached=None,
    archived_first=False,
    context_scope=None,
    supplements=None,
    doc_id=None,
    version_seq=None,
):
    """Render a version body with annotation anchors and `[[...]]`
    references. `run_app`/`source`/`archived`/`attached` keep the plain-render
    semantics of `render_markdown` for Overview bodies, whose caller
    renders the leaf body once with annotate markup instead of twice."""
    engine = _engine(
        view, run_app, source=source, archived=archived, attached=attached,
        archived_first=archived_first,
    )  # fmt: skip
    if normalize_lists:
        engine.preprocessors.register(NormalizeTopicLists(engine), "topic_lists", 24)
    engine.treeprocessors.register(AnnotateMetadata(engine), "annotation_metadata", 1)
    engine.inlinePatterns.register(
        AnnotationReference(
            store, view.project_id, context_scope=context_scope, version_seq=version_seq
        ),
        "annotation_reference",
        190,
    )
    # Only the reader knows which snapshot it is rendering.
    if supplements:
        engine.inlinePatterns.register(
            SupplementReference(
                view.project_id,
                supplements,
                parent_id=doc_id or _supplement_scope(context_scope),
                parent_version=version_seq,
            ),
            "supplement_reference",
            189,
        )
    return engine.convert(strip_frontmatter(text))


# ---- canonical HTML stream / legacy anchor translation ---------------------------

_SKIP_TAGS = {"script", "style", "svg", "button", "input", "textarea", "select"}
_NEWLINE_TAGS = {
    "p", "li", "pre", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "br",
}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "source", "track", "wbr",
}


class _CanonicalParser(HTMLParser):
    """Mirror `readDocumentText` in annotator.js over a rendered HTML string."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.length = 0
        self.blocks = []  # (seq, start, end, block_idx)
        self.headings = []  # (level, start, end) in canonical-text offsets
        self.stack = []
        self.seq = 0

    def _append(self, value):
        if value:
            self.parts.append(value)
            self.length += len(value)

    def _in_skip(self):
        return any(frame["skip"] for frame in self.stack)

    def _math_frame(self):
        for frame in reversed(self.stack):
            if frame["is_math"]:
                return frame
        return None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr = {k.lower(): ("" if v is None else v) for k, v in attrs}
        if tag in _VOID_TAGS:
            if tag == "br" and not self._in_skip() and self._math_frame() is None:
                self._append("\n")
            return
        if self._in_skip():
            self.stack.append({"tag": tag, "skip": True, "is_math": False})
            return
        if self._math_frame() is not None:
            self.stack.append({"tag": tag, "skip": False, "is_math": False})
            return
        if (
            tag in _SKIP_TAGS
            or "hidden" in attr
            or attr.get("aria-hidden") == "true"
            or "data-annotate-skip" in attr
        ):
            self.stack.append({"tag": tag, "skip": True, "is_math": False})
            return
        if "math" in attr.get("class", "").split() and "data-display" in attr:
            self.stack.append(
                {
                    "tag": tag,
                    "skip": False,
                    "is_math": True,
                    "buffer": [],
                    "tex": attr.get("data-tex") if "data-tex" in attr else None,
                }
            )
            return
        block_idx = None
        raw_idx = attr.get("data-block-idx")
        if raw_idx is not None:
            try:
                block_idx = int(raw_idx)
            except ValueError:
                block_idx = None
        heading_level = int(tag[1]) if re.fullmatch(r"h[1-6]", tag) else None
        frame = {
            "tag": tag,
            "skip": False,
            "is_math": False,
            "block_idx": block_idx,
            "block_start": self.length,
            "seq": self.seq,
            "heading_level": heading_level,
        }
        self.seq += 1
        self.stack.append(frame)

    def handle_endtag(self, tag):
        tag = tag.lower()
        index = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                index = i
                break
        if index is None:
            return
        while len(self.stack) > index:
            self._close(self.stack.pop())

    def _close(self, frame):
        if frame["skip"]:
            return
        if frame["is_math"]:
            value = frame["tex"]
            self._append(value if value is not None else "".join(frame["buffer"]))
            return
        if self._math_frame() is not None:
            return
        if frame.get("heading_level") is not None:
            self.headings.append(
                (frame["heading_level"], frame["block_start"], self.length)
            )
        if frame.get("block_idx") is not None:
            self.blocks.append(
                (frame["seq"], frame["block_start"], self.length, frame["block_idx"])
            )
        if frame["tag"] in _NEWLINE_TAGS:
            self._append("\n")

    def handle_data(self, data):
        if self._in_skip():
            return
        math = self._math_frame()
        if math is not None:
            math["buffer"].append(data)
            return
        self._append(data)


def canonical_html_stream(html_str):
    """Return `(text, blocks)` matching annotator.js `readDocumentText`.

    `blocks` is a list of `(start, end, block_idx)` in document order, where
    start/end are Python string indices into `text` (end before the closing
    block's synthetic newline).
    """
    text, blocks, _headings = canonical_html_headings(html_str)
    return text, blocks


def canonical_html_headings(html_str):
    """`(text, blocks, headings)` for rendered HTML (see `canonical_html_stream`).

    Each heading is `{"level", "name", "start"}`: `name` is the heading's
    canonical plain text and `start` its offset in `text`, so a position in
    `text` can be attributed to a heading without re-rendering the source.
    """
    parser = _CanonicalParser()
    parser.feed(html_str or "")
    parser.close()
    text = "".join(parser.parts)
    blocks = [
        (start, end, idx)
        for _seq, start, end, idx in sorted(parser.blocks, key=lambda b: b[0])
    ]
    headings = [
        {"level": level, "name": text[start:end], "start": start}
        for level, start, end in sorted(parser.headings, key=lambda h: h[1])
    ]
    return text, blocks, headings


def _utf16_prefix(text):
    prefix = [0] * (len(text) + 1)
    total = 0
    for i, ch in enumerate(text):
        total += 2 if ord(ch) > 0xFFFF else 1
        prefix[i + 1] = total
    return prefix


def _from_utf16(prefix, offset):
    return bisect_left(prefix, offset)


def _block_at(blocks, offset):
    containing = [
        (end - start, -i, idx)
        for i, (start, end, idx) in enumerate(blocks)
        if start <= offset < end or (start == end == offset)
    ]
    if containing:
        return min(containing)[2]
    following = [
        (start, end - start, -i, idx)
        for i, (start, end, idx) in enumerate(blocks)
        if start >= offset
    ]
    if following:
        return min(following)[3]
    return None


_LEGACY_REPLACE_MAX_CHARS = 8192
_LEGACY_COMPAT_MAX_CHARS = 16384
_LIST_MARKER_AT_LINE_START = re.compile(
    r"^(?:[ \t]*>[ \t]?)*[ \t]{0,3}(?:[-*+]|\d+\.)[ \t]+", re.M
)


def _legacy_lines(text):
    """`text` split after each newline, plus the offset of every line start.

    `starts` has one entry per line plus a sentinel `len(text)`, so line
    range `i1:i2` is `text[starts[i1]:starts[i2]]`.
    """
    lines = []
    starts = [0]
    pos = 0
    while pos < len(text):
        newline = text.find("\n", pos)
        if newline == -1:
            lines.append(text[pos:])
            break
        lines.append(text[pos : newline + 1])
        pos = newline + 1
        starts.append(pos)
    if lines and starts[-1] != len(text):
        starts.append(len(text))
    return lines, starts


def _legacy_compat_norm(value):
    return "".join(_LIST_MARKER_AT_LINE_START.sub("", value).split())


def _legacy_slice_compatible(old_slice, new_slice):
    """Whether `new_slice` can stand for `old_slice` after list normalisation.

    The legacy and current renders of one source differ only in list
    structure (markers become real list items, blank lines appear between
    items), so after stripping line-start list markers and all whitespace
    the two slices must agree, or nearly so for a long selection. Anything
    else means the diff alignment is not trustworthy for this anchor.
    """
    old_norm = _legacy_compat_norm(old_slice)
    new_norm = _legacy_compat_norm(new_slice)
    if old_norm == new_norm:
        return True
    if not old_norm or not new_norm:
        return False
    if len(old_norm) + len(new_norm) > _LEGACY_COMPAT_MAX_CHARS:
        return False
    ratio = difflib.SequenceMatcher(None, old_norm, new_norm, autojunk=False).ratio()
    return ratio >= 0.8


def translate_legacy_anchors(legacy_html, new_html, anchors):
    """Map legacy-layout anchors from `legacy_html` into `new_html` coordinates.

    Returns a list aligned with `anchors`: a resolved anchor dict,
    `{"markerOnly": True, "blockIndex": ...}` for a selection that was only
    deleted list markers, or None when the anchor is not legacy or cannot be
    resolved in the legacy stream.

    Alignment is line based: identical lines map directly, and a character
    diff refines only a replaced line block (per changed line pair when the
    block keeps its line count), and only when that block is bounded
    (`_LEGACY_REPLACE_MAX_CHARS`). An anchor overlapping an unbounded block,
    or whose mapped slice is not compatible with the old slice (see
    `_legacy_slice_compatible`), resolves to None rather than a guessed
    position.
    """
    old_text, _old_blocks = canonical_html_stream(legacy_html)
    new_text, new_blocks = canonical_html_stream(new_html)
    old_prefix = _utf16_prefix(old_text)
    new_prefix = _utf16_prefix(new_text)
    old_lines, old_starts = _legacy_lines(old_text)
    new_lines, new_starts = _legacy_lines(new_text)
    if old_lines == new_lines:
        line_opcodes = [("equal", 0, len(old_lines), 0, len(new_lines))]
    else:
        # Diff on marker-stripped line keys: a legacy `- item` line and its
        # current `item` list-item line are the same line for alignment
        # (the per-line char diff below still maps the original offsets),
        # instead of a delete+insert pair that loses the anchor entirely.
        old_keys = [_LIST_MARKER_AT_LINE_START.sub("", line) for line in old_lines]
        new_keys = [_LIST_MARKER_AT_LINE_START.sub("", line) for line in new_lines]
        line_opcodes = difflib.SequenceMatcher(
            None,
            old_keys,
            new_keys,
            autojunk=len(old_lines) + len(new_lines) > 20000,
        ).get_opcodes()

    def _char_opcodes(old_block, new_block, old_at, new_at):
        return [
            (tag, old_at + i1, old_at + i2, new_at + j1, new_at + j2)
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
                None, old_block, new_block, autojunk=False
            ).get_opcodes()
        ]

    _block_cache: dict[int, list | None] = {}

    def block_opcodes(index, tag, i1, i2, j1, j2):
        """Absolute char opcodes for a line opcode, or None when unbounded."""
        if index in _block_cache:
            return _block_cache[index]
        old_at, old_end_at = old_starts[i1], old_starts[i2]
        new_at, new_end_at = new_starts[j1], new_starts[j2]
        result: list | None
        if (
            tag == "equal"
            and old_text[old_at:old_end_at] == new_text[new_at:new_end_at]
        ):
            result = [("equal", old_at, old_end_at, new_at, new_end_at)]
        elif tag == "insert":
            result = [("insert", old_at, old_at, new_at, new_end_at)]
        elif tag == "delete":
            result = [("delete", old_at, old_end_at, new_at, new_at)]
        elif i2 - i1 == j2 - j1:
            result = []
            for pair in range(i2 - i1):
                old_line = old_lines[i1 + pair]
                new_line = new_lines[j1 + pair]
                if len(old_line) + len(new_line) > _LEGACY_REPLACE_MAX_CHARS:
                    result = None
                    break
                result += _char_opcodes(
                    old_line, new_line, old_starts[i1 + pair], new_starts[j1 + pair]
                )
        elif (old_end_at - old_at) + (new_end_at - new_at) <= _LEGACY_REPLACE_MAX_CHARS:
            result = _char_opcodes(
                old_text[old_at:old_end_at], new_text[new_at:new_end_at], old_at, new_at
            )
        else:
            result = None
        _block_cache[index] = result
        return result

    def segments_for(old_start, old_end):
        """New-text segments an old span maps to; `(segments, unsafe)`."""
        segments = []
        for index, (tag, i1, i2, j1, j2) in enumerate(line_opcodes):
            if old_starts[i2] <= old_start or old_starts[i1] >= old_end:
                continue
            if tag == "insert":
                continue
            opcodes = block_opcodes(index, tag, i1, i2, j1, j2)
            if opcodes is None:
                return [], True
            for ctag, a1, a2, b1, b2 in opcodes:
                if a2 <= old_start or a1 >= old_end:
                    continue
                if ctag == "equal":
                    segments.append(
                        (b1 + max(old_start, a1) - a1, b1 + min(old_end, a2) - a1)
                    )
                elif ctag == "replace" and b2 > b1:
                    segments.append((b1, b2))
        return segments, False

    def insertion_for(position):
        """New-text offset an old offset collapses to, or None when unsafe."""
        insertion = len(new_text)
        for index, (tag, i1, i2, j1, j2) in enumerate(line_opcodes):
            if old_starts[i1] > position:
                break
            opcodes = block_opcodes(index, tag, i1, i2, j1, j2)
            if opcodes is None:
                if old_starts[i1] <= position <= old_starts[i2]:
                    return None
                continue
            for ctag, a1, a2, b1, b2 in opcodes:
                if a1 <= position < a2:
                    return b1 + position - a1 if ctag == "equal" else b1
                if position == a2:
                    insertion = b2
        return insertion

    def resolve_old(anchor):
        exact = anchor.get("exact")
        if not isinstance(exact, str):
            exact = ""
        start = anchor.get("startOffset", anchor.get("start"))
        end = anchor.get("endOffset", anchor.get("end"))
        numeric = (
            isinstance(start, (int, float))
            and not isinstance(start, bool)
            and isinstance(end, (int, float))
            and not isinstance(end, bool)
        )
        if numeric and end > start:
            old_start = _from_utf16(old_prefix, int(start))
            old_end = _from_utf16(old_prefix, int(end))
            if 0 <= old_start < old_end <= len(old_text) and (
                not exact or old_text[old_start:old_end] == exact
            ):
                return old_start, old_end
        if not exact:
            return None
        matches = []
        pos = old_text.find(exact)
        while pos != -1:
            matches.append(pos)
            pos = old_text.find(exact, pos + 1)
        if not matches:
            return None
        best = matches[0]
        if len(matches) > 1:
            prefix = anchor.get("prefix")
            suffix = anchor.get("suffix")
            prefix = prefix if isinstance(prefix, str) else ""
            suffix = suffix if isinstance(suffix, str) else ""
            # Score by how much stored context actually matches around each
            # occurrence (longest common suffix/prefix, capped), not by an
            # all-or-nothing endswith: a repeated phrase whose stored context
            # only partly survives still resolves to its own occurrence.
            # Ties go to the occurrence nearest the numeric offsets, then
            # to the first.
            near = _from_utf16(old_prefix, int(start)) if numeric else None
            candidates = matches
            if len(matches) > 512 and near is not None:
                candidates = sorted(matches, key=lambda idx: abs(idx - near))[:512]
            best_key = None
            for idx in candidates:
                score = 0
                while (
                    score < 512
                    and score < len(prefix)
                    and idx - score - 1 >= 0
                    and prefix[-1 - score] == old_text[idx - score - 1]
                ):
                    score += 1
                tail = 0
                after = idx + len(exact)
                while (
                    tail < 512
                    and tail < len(suffix)
                    and after + tail < len(old_text)
                    and suffix[tail] == old_text[after + tail]
                ):
                    tail += 1
                key = (score + tail, -abs(idx - near) if near is not None else 0)
                if best_key is None or key > best_key:
                    best_key = key
                    best = idx
        return best, best + len(exact)

    out = []
    for anchor in anchors or []:
        if not isinstance(anchor, dict):
            out.append(None)
            continue
        try:
            layout = int(anchor.get("anchorLayout", 1))
        except (TypeError, ValueError):
            layout = 1
        exact = anchor.get("exact")
        has_offsets = isinstance(
            anchor.get("startOffset", anchor.get("start")), (int, float)
        ) and isinstance(
            anchor.get("endOffset", anchor.get("end")), (int, float)
        )
        if layout >= 2 or not ((isinstance(exact, str) and exact) or has_offsets):
            out.append(None)
            continue
        resolved = resolve_old(anchor)
        if resolved is None:
            out.append(None)
            continue
        old_start, old_end = resolved
        segments, unsafe = segments_for(old_start, old_end)
        mapped = None
        rejected = unsafe
        if segments and not unsafe:
            new_start = min(s for s, _e in segments)
            new_end = max(e for _s, e in segments)
            old_slice = old_text[old_start:old_end]
            while (
                new_start < new_end
                and new_text[new_start] == "\n"
                and not old_slice.startswith("\n")
            ):
                new_start += 1
            while (
                new_end > new_start
                and new_text[new_end - 1] == "\n"
                and not old_slice.endswith("\n")
            ):
                new_end -= 1
            if new_end > new_start:
                if _legacy_slice_compatible(
                    old_slice, new_text[new_start:new_end]
                ):
                    mapped = {
                        "startOffset": new_prefix[new_start],
                        "endOffset": new_prefix[new_end],
                        "exact": new_text[new_start:new_end],
                        "blockIndex": _block_at(new_blocks, new_start),
                    }
                else:
                    # The alignment does not carry this selection faithfully;
                    # report it unresolved instead of a guessed position.
                    rejected = True
        if mapped is None and not rejected:
            insertion = insertion_for(old_start)
            block_idx = (
                _block_at(new_blocks, insertion) if insertion is not None else None
            )
            mapped = (
                {"markerOnly": True, "blockIndex": block_idx}
                if block_idx is not None
                else None
            )
        out.append(mapped)
    return out


# ---- sections: one rule for placing, finding and scrolling to a heading -------------


_SECTION_HEADINGS_CACHE: OrderedDict[str, list] = OrderedDict()
_SECTION_HEADINGS_LOCK = threading.Lock()
_SECTION_HEADINGS_MAX_ENTRIES = 16
_SECTION_HEADINGS_MAX_CHARS = 1_000_000


def section_headings(text):
    """The headings of a document as the page renders it, in page order.

    Each is {"level": 1-6, "name": the heading's plain text}. The list is
    read from the same Markdown pipeline `render_discussion` uses (fences,
    stashed math, no raw HTML), so a heading's position here is its position
    among the rendered `h1`-`h6` elements: inline code, emphasis, math and CJK
    text are plain text, a `#` line in a code fence is no heading.

    Results are cached by a hash of the source text (bounded: at most
    `_SECTION_HEADINGS_MAX_ENTRIES` entries, texts over
    `_SECTION_HEADINGS_MAX_CHARS` are never cached), so repeated lookups on
    one document version -- several records citing it, say -- render it
    once. The hash key makes invalidation exact: a changed text is a
    different key.
    """
    if len(text) > _SECTION_HEADINGS_MAX_CHARS:
        return _section_headings_uncached(text)
    key = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
    with _SECTION_HEADINGS_LOCK:
        hit = _SECTION_HEADINGS_CACHE.get(key)
        if hit is not None:
            _SECTION_HEADINGS_CACHE.move_to_end(key)
            return [dict(heading) for heading in hit]
    result = _section_headings_uncached(text)
    with _SECTION_HEADINGS_LOCK:
        _SECTION_HEADINGS_CACHE[key] = [dict(heading) for heading in result]
        _SECTION_HEADINGS_CACHE.move_to_end(key)
        while len(_SECTION_HEADINGS_CACHE) > _SECTION_HEADINGS_MAX_ENTRIES:
            _SECTION_HEADINGS_CACHE.popitem(last=False)
    return result


def _section_headings_uncached(text):
    engine = markdown.Markdown(
        extensions=["fenced_code", "sane_lists", "tables", "toc"],
        extension_configs={"toc": {"slugify": slugify_unicode}},
        output_format="html",
    )
    engine.preprocessors.deregister("html_block")
    engine.inlinePatterns.deregister("html")
    engine.preprocessors.register(StripComments(engine), "strip_comments", 30)
    stash = StashMath(engine, False)
    engine.preprocessors.register(stash, "stash_math", 29)
    engine.preprocessors.register(NormalizeTopicLists(engine), "topic_lists", 24)
    engine.convert(strip_frontmatter(text))
    out = []

    def walk(tokens):
        for token in tokens:
            out.append(
                {"level": token["level"], "name": stash.plain_text(token["name"])}
            )
            walk(token["children"])

    walk(engine.toc_tokens)
    return out


_MARKUP = re.compile(r"[*_`$\\]")
_DELIMITED = re.compile(r"[\s.)\u3001:\uff1a]")


def _plain(value):
    text = _MARKUP.sub("", str(value)).replace("\u00a7", " ")
    return " ".join(text.split()).casefold()


def _quoted_words(anchor):
    key = anchor.strip()
    if len(key) >= 2 and key[0] == key[-1] == '"':
        key = key[1:-1]
    return key


def _match_section(names, key):
    """Index of the best heading for plain-text `key`, or None (see `locate_anchor`)."""
    best = None
    for index, name in enumerate(names):
        if name == key:
            rank = 0
        elif name.startswith(key) and (
            len(name) == len(key) or _DELIMITED.match(name[len(key)])
        ):
            rank = 1
        elif key in name:
            rank = 2
        else:
            continue
        if best is None or rank < best[0]:
            best = (rank, index)
            if rank == 0:
                break
    return best[1] if best else None


def locate_anchor(text, anchor, headings=None):
    """Where a source anchor points in a document version.

    Returns {"found": bool, "index": int | None}: `index` is the position of
    the heading among the page's headings (`section_headings`), counted from 0.
    `'§<heading number or title>'` names a heading: an equal one first, then
    one starting with the key (followed by a space or a number's dot), then one
    holding it; the first of the best kind. `'"<words>"'` (or any other text)
    is found when the words are in the body; `index` is the heading of the
    section that holds them, None before the first heading. Case, spacing and
    Markdown marks (`*`, `_`, backticks, `$`) do not matter.

    `headings` (as `section_headings` returns) may be passed for a `§`
    anchor when the caller already computed them for this text, so locating
    several anchors in one version renders/headings-scans it once.
    """
    anchor = (anchor or "").strip()
    if anchor.startswith("\u00a7"):
        key = _plain(anchor[1:])
        if not key:
            return {"found": False, "index": None}
        known = headings if headings is not None else section_headings(text)
        index = _match_section([_plain(h["name"]) for h in known], key)
        return {"found": index is not None, "index": index}
    words = _quoted_words(anchor).split()
    if not words:
        return {"found": False, "index": None}
    body = " ".join(text.split()).casefold()
    if " ".join(words).casefold() not in body:
        return {"found": False, "index": None}
    hit = re.search(r"\s+".join(re.escape(w) for w in words), text, re.I)
    if hit is None:
        return {"found": True, "index": None}
    before = len(section_headings(text[: hit.start()]))
    return {"found": True, "index": before - 1 if before else None}


def locate_anchor_in_html(html, anchor):
    """`locate_anchor` against already-rendered HTML, without re-rendering.

    Heading names and positions come from the canonical text of `html`
    (see `canonical_html_headings`), so a caller that has just rendered a
    document -- the discussion document page, say -- answers `?section=`
    and linked-decision sections from that one render.
    """
    anchor = (anchor or "").strip()
    text, _blocks, headings = canonical_html_headings(html)
    if anchor.startswith("\u00a7"):
        key = _plain(anchor[1:])
        if not key:
            return {"found": False, "index": None}
        index = _match_section([_plain(h["name"]) for h in headings], key)
        return {"found": index is not None, "index": index}
    words = _quoted_words(anchor).split()
    if not words:
        return {"found": False, "index": None}
    body = " ".join(text.split()).casefold()
    if " ".join(words).casefold() not in body:
        return {"found": False, "index": None}
    hit = re.search(r"\s+".join(re.escape(w) for w in words), text, re.I)
    if hit is None:
        return {"found": True, "index": None}
    before = sum(1 for h in headings if h["start"] < hit.start())
    return {"found": True, "index": before - 1 if before else None}

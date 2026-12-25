"""What `expnote project detach` finds in a project before it copies anything: the
files elsewhere in the vault that its pages and records refer to, and the absolute
paths that its stores and settings hold. Reading only."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import tomllib
from collections.abc import Iterator
from pathlib import Path

from expnote.research import attachments
from expnote.research.errors import ResearchError
from expnote.research.extract import extract_links
from expnote.research.index import _build_resolver, rel_prefix
from expnote.research.project_ids import _key_sql, _text_columns
from expnote.research.render import (
    LinkResolver,
    archived_image,
    embedded_files,
    find_attachment,
)
from expnote.research.storage_media import is_image
from expnote.research.storage_paths import file_path
from expnote.research.textkit import fold

VAULT = "@vault/"
PROMOTED = "promote_sha256:"
# Tables whose text is a copy of what other tables hold, or a history of it.
HISTORY = ("events", "_log")
_ABSOLUTE = re.compile(r"(/|[A-Za-z]:[\\/])")


is_file = os.path.isfile


def spellings(root: str) -> list[str]:
    """How a text can write `root`: with `/` or `\\`, and either inside JSON."""
    ways = [root, root.replace("/", "\\")]
    ways += [json.dumps(way)[1:-1] for way in ways]
    return list(dict.fromkeys(ways))


def under(value: str, roots: list[str]) -> str | None:
    """`value` relative to the first root it lies in (`""` for a root itself)."""

    def plain(path: str) -> str:
        path = path.replace("\\", "/").rstrip("/")
        return path[0].upper() + path[1:] if path[1:3] == ":/" else path

    text = plain(value)
    for root in map(plain, roots):
        if text == root:
            return ""
        if text.startswith(root + "/"):
            return text[len(root) + 1 :]
    return None


def _strings(value) -> Iterator[str]:
    """Every string of a cell, those inside JSON (keys too) one by one."""
    if isinstance(value, str) and value[:1] in "{[":
        with contextlib.suppress(ValueError):
            value = json.loads(value)
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


@contextlib.contextmanager
def _read_only(path: Path):
    from expnote.research.annotation_store import readonly_snapshot

    if not path.is_file():
        yield None
        return
    with readonly_snapshot(path) as conn:
        yield conn


@contextlib.contextmanager
def stores(project_id: str, annotations=None):
    """`{name: connection}` of the project's stores, read only."""
    from expnote.research import annotation_store, decision_store, todo_store

    modules = {"decisions": decision_store, "todos": todo_store}
    if annotations is None:
        modules["annotations"] = annotation_store
    with contextlib.ExitStack() as stack:
        found = {"annotations": annotations} if annotations is not None else {}
        for name, module in modules.items():
            conn = stack.enter_context(_read_only(module.store_path(project_id)))
            if conn is not None:
                found[name] = conn
        yield found


def cells(conn, like: tuple[str, ...]) -> Iterator[tuple[str, str, str, str]]:
    """`(table, column, key, text)` of every text cell that holds one of `like`."""
    for table, columns in _text_columns(conn).items():
        for column in columns:
            where = " OR ".join(f'instr("{column}", ?)' for _ in like)
            for key, text in conn.execute(
                f'SELECT {_key_sql(conn, table)}, "{column}" FROM "{table}" '
                f"WHERE {where} ORDER BY 1",
                like,
            ):
                if isinstance(text, str):
                    yield table, column, str(key), text


# ---- references ---------------------------------------------------------------------


class References:
    """`outside`: vault file -> who refers to it; `unresolved`: references of the
    current pages that lead nowhere; `not_followed`: links of the copied notes."""

    def __init__(self, view, conn, roots: list[str]):
        self.view, self.conn, self.roots = view, conn, roots
        self.root = view.context.resolved.vault_root
        self.prefix = rel_prefix(view.context)
        self.resolver = _build_resolver(view.conn, view.profile)
        self.pages = LinkResolver(view, run_app=False)
        self.files = {
            r["id"]: r for r in view.conn.execute("SELECT * FROM files").fetchall()
        }
        self.by_rel = {r["rel"]: r for r in self.files.values()}
        self.outside: dict[str, list[dict]] = {}
        self.unresolved: list[dict] = []
        self.not_followed: dict[str, int] = {}
        # A stored path is opened as it is written: what the disk spells otherwise.
        # (A name in a text is looked up in the index, which ignores case.)
        self.mismatches: dict[tuple[str, str], list[str]] = {}
        self._seen: dict[tuple, frozenset[str]] = {}
        self._names: dict[Path, dict[str, str]] = {}
        self._exact: dict[Path, set[str]] = {}

    def _add(self, rel: str, page: str, reference: str) -> None:
        if rel.startswith(self.prefix):
            return
        by = {"page": page, "reference": reference}
        known = self.outside.setdefault(rel, [])
        if by not in known:
            known.append(by)

    def _local(self, path: Path) -> str | None:
        """The vault-relative path of a file that exists in the vault."""
        real = Path(os.path.normpath(path))
        if real.is_relative_to(self.root) and is_file(real):
            return self.on_disk(real.relative_to(self.root).as_posix())
        return None

    def on_disk(self, rel: str) -> str:
        """`rel` as the disk spells it: a case-insensitive disk opens `Fig.png` when
        the file is `fig.png`."""
        here = self.root
        for part in rel.split("/"):
            if here not in self._names:
                try:
                    self._names[here] = {fold(n): n for n in os.listdir(here)}
                    self._exact[here] = set(self._names[here].values())
                except OSError:
                    return rel
            if part not in self._exact[here]:
                part = self._names[here].get(fold(part), part)
            here = here / part
        return here.relative_to(self.root).as_posix()

    def targets(self, name: str, source: Path, *, link: bool) -> frozenset[str]:
        """Every file `name` can mean to one of the readers: the index, a page's
        links, its images, and (`link`: Markdown) a path as it is written."""
        key = (name, source.parent, link)
        if key in self._seen:
            return self._seen[key]
        found: set[str] = set()
        absolute = under(name, self.roots)
        if absolute:
            found.add(self._local(self.root / absolute))
        elif not name.startswith("/"):
            if link:
                found |= {
                    self._local(source.parent / name),
                    self._local(self.root / name),
                }
            stem = name.removesuffix(".md")
            row = self.files.get(self.resolver.resolve(stem, 0)[0])
            found.add(row and row["rel"])
            row = self.pages.row(stem)
            found.add(row and row["rel"])
            if "." in name:
                hit = find_attachment(self.view, name, source)
                found.add(hit and hit[0])
        self._seen[key] = frozenset(found - {None})
        return self._seen[key]

    def read(
        self, text, page: str, source: Path, *, held=None, archived=None, current=False
    ):
        """Collect the references of one text: the images, files and pages that its
        page shows or links to (`render.embedded_files`), and the wikilinks that only
        the index keeps, those of the frontmatter and of comments. `held`: the page's
        attachments; `archived`: its registered figures."""
        shown = embedded_files(text)
        wanted = dict.fromkeys(
            [(name, True) for name in (*shown.images, *shown.files)]
            + [(name, False) for name in shown.notes if name not in shown.files]
            + [
                (item.target, False)
                for item in extract_links(text, 0)
                if item.target
                and (item.target not in shown.images)
                and item.target not in shown.files
            ]
        )
        for name, link in wanted:
            found = self.targets(name, source, link=link)
            lost = [r for r in found if self._other_page(r)]
            for rel in found:
                if rel not in lost:
                    self._add(rel, page, name)
            if not current or (found and not lost):
                continue
            if attachments.lookup(held, name) or archived_image(archived, name, held):
                continue
            if self._known(name, source, link):
                continue
            reason = "a page of another project" if lost else "no file"
            item = {"page": page, "reference": name, "reason": reason}
            if item not in self.unresolved:
                self.unresolved.append(item)

    def _other_page(self, rel: str) -> bool:
        """A page that another project keeps in its store: there is no file."""
        row = self.by_rel.get(rel)
        outside = not rel.startswith(self.prefix)
        return bool(row and outside and row["carrier"] == "sqlite")

    def _known(self, name: str, source: Path, link: bool) -> bool:
        """Leads somewhere that is no file of the vault: a record, a run, a route,
        or a file beside a document that lies outside the vault."""
        if name.startswith("/"):
            return under(name, self.roots) is None
        if link and os.path.exists(source.parent / name):
            return True
        return not is_image(name) and self.pages.note(name).kind != "missing"

    def collect(self) -> None:
        self._stored_pages()
        self._revisions()
        self._note_files()
        self._records()
        self._keys()
        self._embedded_by_outside()

    def _stored_pages(self) -> None:
        """Every version of every document of the store, each text an amendment
        gave a version included."""
        from expnote.research import discussions, plan_ids
        from expnote.research.annotation_store import revision_shas
        from expnote.research.doc_ids import display

        view, resolved = self.view, self.view.context.resolved
        notes = {n.doc_id: n for n in view.snapshot.notes if n.carrier == "sqlite"}
        for doc in self.conn.execute(
            "SELECT doc_id, file_key, current_version_seq, current_sha256 "
            "FROM discussion_docs ORDER BY doc_id"
        ).fetchall():
            doc_id, key, current, head = doc
            if note := notes.get(doc_id):
                source = view.source_path(note)
            else:
                try:
                    source = file_path(resolved, key)
                except ResearchError:
                    source = resolved.project_dir / "page.md"
            texts = [
                (seq, sha, rev == max(shas))
                for (seq,) in self.conn.execute(
                    "SELECT version_seq FROM doc_versions WHERE doc_id=? "
                    "ORDER BY version_seq DESC",
                    (doc_id,),
                ).fetchall()
                for shas in [revision_shas(self.conn, doc_id, seq)]
                for rev, sha in sorted(shas.items(), reverse=True)
            ]
            for seq, sha, latest in texts:
                try:
                    text = discussions.doc_text(
                        attachments_store(self.conn), sha, view.project_id
                    )
                except (ResearchError, OSError, UnicodeError):
                    continue
                now = (seq == current and latest) or sha == head
                self.read(
                    text, display(doc_id), source, current=now,
                    held=attachments.page_files(view, doc_id) if now else None,
                    archived=plan_ids.registered_images(view, note)
                    if now and note else None,
                )  # fmt: skip

    def _revisions(self) -> None:
        """Texts kept by their hash, which the page of a revision shows, and stored
        proposals. An image is looked up beside its page and beside the text."""
        from expnote.research.attachments_adopt import _owners

        state = attachments.assets_dir(self.view.project_id).parent.parent
        owner = _owners(self.view)
        for path in sorted(
            [*state.glob("revisions/*.md"), *state.glob("proposals/*.md")]
        ):
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                continue
            where = path.relative_to(state).as_posix()
            self.read(text, where, path)
            if note := owner(path.stem, text):
                self.read(text, where, self.view.source_path(note))

    def _note_files(self) -> None:
        for row in self.view.conn.execute(
            "SELECT f.rel, n.fm_raw, n.body FROM notes n JOIN files f "
            "ON f.id=n.file_id WHERE f.carrier='file' ORDER BY f.rel"
        ).fetchall():
            rel = row["rel"]
            if rel.startswith(self.prefix):
                source = self.view.context.resolved.physical_path(rel)
                page = rel[len(self.prefix) :]
                self.read(row["fm_raw"] + row["body"], page, source, current=True)

    def _records(self) -> None:
        """What people and agents wrote in records, annotations and TODOs."""
        source = self.view.context.resolved.project_dir / "record.md"
        with stores(self.view.project_id, self.conn) as found:
            for name, conn in found.items():
                for table, column, key, text in cells(conn, ("[[", "](")):
                    if table.endswith(HISTORY):
                        continue
                    for part in _strings(text):
                        self.read(part, f"{name}.{table}.{column} {key}", source)

    def _keys(self) -> None:
        """Files that a receipt or a workflow state names by its `@vault/` key, and
        the notes and Markdown files that sources cite."""
        with stores(self.view.project_id, self.conn) as found:
            for name, conn in found.items():
                for table, column, key, text in cells(conn, (VAULT, *self.roots)):
                    if table.endswith(HISTORY):
                        continue
                    for part in _strings(text):
                        rel = (
                            part[len(VAULT) :]
                            if part.startswith(VAULT)
                            else under(part, self.roots)
                        )
                        if not rel or "\n" in rel:
                            continue
                        if disk := self._local(self.root / rel):
                            where = f"{name}.{table}.{column} {key}"
                            self._add(disk, where, part)
                            written = os.path.normpath(rel)
                            if disk != written:
                                by = self.mismatches.setdefault((written, disk), [])
                                by.append(where)

    def _embedded_by_outside(self) -> None:
        """An embedded image or note is part of what a copied note shows; the other
        links of that note are only counted."""
        done: set[str] = set()
        while todo := sorted(self.outside.keys() - done):
            for rel in todo:
                done.add(rel)
                if not rel.lower().endswith(".md"):
                    continue
                source = self.root / rel
                try:
                    text = source.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                shown = {i.target for i in extract_links(text, 0) if i.kind == "embed"}
                shown |= embedded_files(text).images.keys()
                for name in sorted(shown):
                    for hit in self.targets(name, source, link=is_image(name)):
                        if not self._other_page(hit):
                            self._add(hit, rel, name)
                others = {i.target for i in extract_links(text, 0)} - shown
                links = {
                    hit
                    for name in others
                    for hit in self.targets(name, source, link=False)
                    if not hit.startswith(self.prefix)
                }
                self.not_followed[rel] = links
        self.not_followed = {
            rel: len(links - self.outside.keys())
            for rel, links in self.not_followed.items()
            if links - self.outside.keys()
        }


def attachments_store(conn):
    """`discussions.doc_text` reads through a store object; this is one."""
    from expnote.research.annotation_store import AnnotationStore

    return AnnotationStore(conn, Path(":memory:"))


# ---- absolute paths -----------------------------------------------------------------


def _is_setting(table: str, column: str) -> bool:
    return (table, column) in (("meta", "value"), ("source_refs", "location"))


def _promoted(conn) -> list[str]:
    """The `meta` keys that hold a path: the hash of each file `promote` wrote."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT key FROM meta WHERE substr(key, 1, ?) = ? ORDER BY key",
            (len(PROMOTED), PROMOTED),
        )
    ]


def other_content_roots(conn, entry) -> list[str]:
    """Content roots of this project on other machines that its store names: a backup
    brings the paths of the machine that made it."""
    tail = f"/research/content/{Path(entry.vault_root).name}"
    texts = [k[len(PROMOTED) :] for k in _promoted(conn)]
    for query in (
        "SELECT value FROM meta WHERE key='export_dir'",
        "SELECT location FROM source_refs ORDER BY ref_id",
    ):
        with contextlib.suppress(sqlite3.OperationalError):  # an older store
            texts += [r[0] or "" for r in conn.execute(query)]
    found = {
        text[: text.index(tail) + len(tail)]
        for text in texts
        if tail + "/" in text + "/"
    }
    return sorted(found - {entry.vault_root, os.path.realpath(entry.vault_root)})


def stored_paths(entry, conn, roots: list[str], new: Path) -> list[dict]:
    """Every absolute path the project's stores hold as a value, and every other
    place that mentions one of `roots`. `after` is set for those that change."""
    out: list[dict] = []
    mentioned: dict[tuple, dict] = {}
    real = os.path.realpath(new)
    ways = [way for root in roots for way in spellings(root)]

    def mention(store, where, key, why, path=None):
        item = mentioned.setdefault(
            (store, where),
            {
                "store": store, "where": where, "count": 0, "first": key, "kept": why,
                "paths": [],
            },
        )  # fmt: skip
        item["count"] += 1
        if path is not None and path not in item["paths"]:
            item["paths"].append(path)

    with stores(entry.id, conn) as found:
        for key in _promoted(found["annotations"]) if "annotations" in found else ():
            rel = under(key[len(PROMOTED) :], roots)
            out.append(
                {
                    "store": "annotations", "table": "meta", "column": "key",
                    "key": key, "before": key,
                    "after": f"{PROMOTED}{new}/{rel}" if rel else None,
                }
            )  # fmt: skip
        for name, store in sorted(found.items()):
            for table, column, key, text in cells(store, ("/", "\\")):
                if (table, column) == ("meta", "key"):
                    continue
                if _is_setting(table, column) and _ABSOLUTE.match(text):
                    rel = under(text, roots)
                    after = None
                    if rel is not None and name == "annotations":
                        after = f"{real}/{rel}" if rel else real
                    out.append(
                        {
                            "store": name, "table": table, "column": column,
                            "key": key, "before": text, "after": after,
                        }
                    )  # fmt: skip
                elif any(way in text for way in ways):
                    history = table.endswith(HISTORY)
                    why = "history" if history else "text as it was written"
                    if (table, column) == ("source_refs", "target"):
                        why = "a source keeps its target; its location is updated"
                    mention(name, f"{table}.{column}", key, why)
    _settings(entry, roots, mention)
    return out + [mentioned[k] for k in sorted(mentioned)]


def _settings(entry, roots, mention) -> None:
    """The user's configuration, the linked workspaces and the project's files of
    bookkeeping (journals, backups, the audit log)."""
    from expnote.research.writeback import project_state_dir
    from expnote.workspace import config_home, resolve_workspace

    ways = [way for root in roots for way in spellings(root)]

    def scan(path: Path, store: str, where: str, why: str, load=None) -> None:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            text = path.read_text(encoding="utf-8")
            if load is not None:
                with contextlib.suppress(ValueError):
                    for value in _strings(load(text)):
                        if under(value, roots) is not None:
                            mention(store, where, str(path), why, value)
                    return
            for line in text.splitlines():
                if any(way in line for way in ways):
                    mention(store, where, str(path), why)

    for name in ("external-roots.json", "run-media.json"):
        why = "your setting: change it yourself if the folder goes"
        scan(config_home() / name, "config", name, why, json.loads)
    for name in entry.workspaces:
        try:
            folder = resolve_workspace(workspace=name).workspace_dir
        except Exception:  # noqa: BLE001 - reported by `doctor`
            continue
        why = "belongs to the workspace: change it there if the folder goes"
        path = folder / "config.toml"
        scan(path, f"workspace {name}", "config.toml", why, tomllib.loads)
        with (
            contextlib.suppress(ResearchError, sqlite3.Error),
            _read_only(folder / "expnote.sqlite") as conn,
        ):
            for table, column, key, text in cells(conn, tuple(ways)) if conn else ():
                path = next((v for v in _strings(text) if under(v, roots)), None)
                mention(f"workspace {name}", f"{table}.{column}", key, why, path)
    state = project_state_dir(entry.id)
    for path in sorted(state.rglob("*")):
        rel = path.relative_to(state)
        if path.suffix in (".json", ".jsonl", ".toml") and path.is_file():
            scan(path, "state", rel.parts[0], "history and backups")

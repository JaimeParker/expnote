"""`expnote attach adopt`: the files that stored pages show become attachments.

For every version of every stored page the command looks for each image as the page
would show it without attachments: the figure as it was when that text was registered
or submitted, else the indexed file (images folder, state directory or vault). Which
images a text has is what its renderer asks for (`render.embedded_files`), and each of
them ends as attached, already attached or unresolved. Local files that a page links to
are attached too.

Texts that are no page version are read as well: frozen and submitted revisions and the
decisions of a plan, whose images go to their page (`place`), and cited sources,
annotations, records and TODOs, whose images have no page and are only listed.

It writes the bytes and the rows. No page text, receipt or file changes.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from expnote.db import now_iso
from expnote.research import attachments
from expnote.research.attachments import basename, embed_path
from expnote.research.envelope import CommandResult
from expnote.research.errors import ResearchError
from expnote.research.textkit import fold

DRY_RUN_EXIT = 4
TEXT_CHARS = 200  # of an embed quoted in the report
REMOTE, NOT_LOCAL, NO_FILE = "remote", "not a local file", "no file"
_MAYBE_IMAGE = re.compile(r"!\[")


@dataclasses.dataclass
class Found:
    """The file of one embed in one text."""

    file: attachments.File | None
    source: str  # `snapshot` or `file`; without a file, the reason
    doubt: bool = False  # not known to be the file that the text showed at its time


class _Finder:
    """Resolves the embeds of one project, hashing each file once."""

    def __init__(self, view, store):
        self.view = view
        self.read: dict[Path, attachments.File | str] = {}
        self.states = view.cache.get("workflow") or {}
        self.drafts = _label_drafts(view.project_id)

    def archived(self, note, sha256: str) -> dict[str, str]:
        """The figures kept for the text `sha256`, the page's own ones first."""
        from expnote.research import plan_ids

        kept = plan_ids.registered_images(self.view, note, sha256) if note else None
        kept = kept or plan_ids.archived_figures(self.states, self.drafts, sha256)
        return plan_ids.own_figures(self.view, kept, note.doc_id if note else None)

    def image(self, name, archived, sources=(), *, current=True) -> Found:
        """The file that a page shows for the image `name`. `sources`: the paths the
        page's relative references start from."""
        from expnote.research.render import archived_image

        recorded = {
            sha for key, sha in archived.items() if basename(key) == basename(name)
        }
        rows = attachments.recorded_files(self.view, archived)
        if hit := archived_image(archived, name, rows):
            if path := attachments.blob(self.view.project_id, hit[1]):
                return self._read(name, path, "snapshot", role="figure")
            recorded = {hit[1]}
        found = self._file(name, sources)
        if found.file is not None:
            known = found.file.sha256 in recorded
            found.doubt = not known and (not current or bool(recorded))
        return found

    def linked(self, name, sources=()) -> Found:
        """The local file that a page links to."""
        if name.lower().endswith((".md", ".markdown")):
            return Found(None, "a Markdown page")
        found = self._file(name, sources)
        if found.file is not None or found.source != NO_FILE:
            return found
        resolved = self.view.context.resolved
        folders = [p.parent for p in sources if p is not None]
        folders += [resolved.project_dir, resolved.material_dir, resolved.vault_root]
        for folder in folders:
            if path := attachments.beside(resolved, folder, name):
                return self._read(name, path, "file")
        return found

    def _file(self, name, sources) -> Found:
        from expnote.research.render import attachment_hits, differing

        for source in dict.fromkeys([*sources] or [None]):
            hits = attachment_hits(self.view, name, source)
            if not hits:
                continue
            if files := differing(self.view, name, hits):
                return Found(None, f"ambiguous name: {attachments.candidates(files)}")
            path = self.view.context.resolved.physical_path(hits[0][1])
            if path.is_file():
                return self._read(name, path, "file")
        return Found(None, NO_FILE)

    def _read(self, name, path, source, role=None) -> Found:
        if path not in self.read:
            try:
                self.read[path] = attachments.read_file(name, path)
            except ResearchError as error:
                large = error.code == "ATTACHMENT_TOO_LARGE"
                self.read[path] = ("over the limit: " if large else "") + error.message
        held = self.read[path]
        if isinstance(held, str):
            return Found(None, held)
        role = role or attachments.default_role(name)
        embeds = (embed_path(name),)
        return Found(
            dataclasses.replace(held, name=name, role=role, embeds=embeds), source
        )


def _label_drafts(project_id: str) -> dict[str, str]:
    """`{sha256 of a page with filled labels: the registered revision it was made
    from}`, from the workflow states and their history."""
    from expnote.research.decision_store import read_store

    drafts: dict[str, str] = {}
    with read_store(project_id) as store:
        tables = (
            {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master")}
            if store
            else set()
        )
        if "workflow_events" not in tables:
            return drafts
        for (state,) in store.conn.execute(
            "SELECT state FROM workflow_events WHERE state LIKE '%labelDraft%' "
            "ORDER BY seq"
        ):
            draft = json.loads(state).get("labelDraft") or {}
            if draft.get("sha") and draft.get("revision"):
                drafts[draft["sha"]] = draft["revision"]
    return drafts


def _doc_path(view, doc) -> Path | None:
    from expnote.research.storage_paths import file_path

    if doc["topic_id"] is None:
        return None
    try:
        return file_path(view.context.resolved, doc["file_key"])
    except ResearchError:
        return None


def _quoted(text: str) -> str:
    return text if len(text) <= TEXT_CHARS else text[: TEXT_CHARS - 1] + "…"


class _Unresolved:
    """The embeds without a file, each with the texts that have it."""

    def __init__(self):
        self.items: dict[tuple[str, str], dict] = {}

    def add(self, name, literal, reason, where) -> None:
        item = self.items.setdefault(
            (name, reason),
            {"embed": _quoted(name), "text": _quoted(literal), "reason": reason,
             "versions": []},
        )  # fmt: skip
        item["versions"].append(where)

    def remote(self, seen, where) -> None:
        for target, literal in seen.remote_images.items():
            http = target.lower().startswith(("http://", "https://"))
            self.add(target, literal, REMOTE if http else NOT_LOCAL, where)


class _Page:
    """What to attach to one document, what it has, and what cannot be found."""

    def __init__(self, view, store, finder, doc, note):
        self.view, self.finder, self.doc, self.note = view, finder, doc, note
        self.doc_id = doc["doc_id"]
        self.rows = attachments.rows_of(store.conn, self.doc_id)
        self.current = int(doc["current_version_seq"] or 1)
        self.attach: list[dict] = []
        self.already: dict[str, dict[str, None]] = {}
        self.lost = _Unresolved()
        self.links: dict[str, dict] = {}
        self.shown: dict[tuple[str, str, str], None] = {}
        self.unread: list[int] = []

    def sources(self) -> list:
        note = self.note
        near = self.view.source_path(note) if note is not None else None
        path = _doc_path(self.view, self.doc)
        return [near, path] if path is not None else [near]

    def read(self, seen, held, archived, where, *, current) -> list[tuple]:
        """`[(embed path, text, Found)]` of the files to attach to one text."""
        found = []
        for name, literal in seen.images.items():
            if row := attachments.lookup(held, name):
                self.already.setdefault(row["name"], {})[name] = None
                self.shown[(embed_path(name), row["name"], row["sha256"])] = None
                continue
            hit = (
                Found(None, "removed")
                if self._removed(name, where)
                else self.finder.image(
                    name, archived, self.sources(), current=current
                )
            )
            if hit.file is None:
                self.lost.add(name, literal, hit.source, where)
            else:
                found.append((embed_path(name), literal, hit))
        self.lost.remote(seen, where)
        for name, literal in seen.files.items():
            if row := attachments.lookup(held, name):
                self.already.setdefault(row["name"], {})[name] = None
                self._link(name, literal, where, found=True, name=row["name"])
                continue
            hit = (
                Found(None, "removed")
                if self._removed(name, where)
                else self.finder.linked(name, self.sources())
            )
            if hit.file is None:
                self._link(name, literal, where, found=False, reason=hit.source)
            else:
                hit.doubt = not current
                self._link(
                    name, literal, where, found=True, path=str(hit.file.path),
                    role=hit.file.role,
                )  # fmt: skip
                found.append((embed_path(name), literal, hit))
        for target, literal in seen.remote_files.items():
            self._link(target, literal, where, found=False, reason=REMOTE)
        return found

    def _link(self, name, literal, where, /, **facts) -> None:
        item = self.links.setdefault(
            name, {"link": _quoted(name), "text": _quoted(literal), "versions": []}
        )
        item["versions"].append(where)
        item.update(facts)

    def _removed(self, name, where) -> bool:
        """Whether the page had this file by the version `where` and lost it since: it
        was taken off on purpose and stays so."""
        rows = [r for r in self.rows if not r["place"]]
        first = [
            r["first_version"]
            for r in rows
            if attachments.lookup(attachments.by_name([r]), name)
        ]
        return isinstance(where, int) and bool(first) and where >= min(first)

    def versions(self, texts) -> None:
        """Plan the rows of the page's versions, `{version: (sha256, text)}`."""
        from expnote.research.render import embedded_files

        live = [r for r in self.rows if r["removed_at"] is None]
        embeds: dict[str, dict[int, Found]] = {}
        literals: dict[str, str] = {}
        for seq, (sha, text) in texts.items():
            seen = embedded_files(text)
            held = attachments.by_name(
                live
                if seq == self.current
                else (r for r in self.rows if attachments.in_version(r, seq))
            )
            archived = self.finder.archived(self.note, sha)
            current = seq == self.current
            for path, literal, hit in self.read(
                seen, held, archived, seq, current=current
            ):
                embeds.setdefault(path, {})[seq] = hit
                literals.setdefault(path, literal)
        named, began = self._names(embeds)
        for name, paths in named.items():
            self._runs(name, paths, embeds, literals, began, last=max(texts))

    def _names(self, embeds):
        """`({attachment name: embed paths}, {name in use: its first version})`: two
        paths share a name when no version has different files for them."""
        began: dict[str, int] = {}
        for row in self.rows:
            if not row["place"]:
                key = fold(row["name"])
                began[key] = min(began.get(key, row["first_version"]),
                                 row["first_version"])  # fmt: skip
        named: dict[str, list[str]] = {}
        for path in sorted(embeds, key=lambda p: not attachments.is_bare([p])):
            files = {seq: hit.file.sha256 for seq, hit in embeds[path].items()}

            def free(name, files=files):
                key = fold(name)
                if key in began and max(files) >= began[key]:
                    return False
                return all(
                    embeds[other][seq].file.sha256 == sha
                    for used, others in named.items()
                    if fold(used) == key
                    for other in others
                    for seq, sha in files.items()
                    if seq in embeds[other]
                )

            name = attachments.free_name([path], next(iter(files.values())), free)
            key = next((n for n in named if fold(n) == fold(name)), name)
            named.setdefault(key, []).append(path)
        return named, began

    def _runs(self, name, paths, embeds, literals, began, *, last) -> None:
        """One row per stretch of versions that show the same bytes under `name`."""
        runs: list[dict] = []
        for seq in sorted({seq for path in paths for seq in embeds[path]}):
            hits = {p: embeds[p][seq] for p in paths if seq in embeds[p]}
            hit = next(iter(hits.values()))
            if not runs or runs[-1]["file"].sha256 != hit.file.sha256:
                if runs:
                    runs[-1]["end"] = seq
                runs.append(
                    {"file": hit.file, "first": seq, "end": None, "embeds": {},
                     "source": hit.source, "doubt": []}
                )  # fmt: skip
            run = runs[-1]
            run["last"] = seq
            run["embeds"].update(dict.fromkeys(hits))
            if hit.source == "snapshot":
                run["source"] = "snapshot"
            if any(h.doubt for h in hits.values()):
                run["doubt"].append(seq)
        final = runs[-1]
        if fold(name) in began:
            final["end"] = began[fold(name)]
        elif final["last"] != last:
            final["end"] = final["last"] + 1  # the current text shows it no more
        for run in runs:
            self._plan(run, name, literals)

    def _plan(self, run, name, literals, place=None) -> None:
        paths = tuple(run["embeds"])
        file = dataclasses.replace(run["file"], name=name, embeds=paths)
        self.attach.append(
            {**run, "file": file, "place": place, "text": literals[paths[0]]}
        )
        self.shown.update(dict.fromkeys((p, name, file.sha256) for p in paths))

    def placed(self, place: str, texts: list[str], archived, *, current) -> None:
        """Plan the rows of texts of the page that are no version of it."""
        from expnote.research.render import embedded_files

        held = attachments.by_name(r for r in self.rows if r["place"] == place)
        embeds: dict[str, Found] = {}
        literals: dict[str, str] = {}
        for text in texts:
            for path, literal, hit in self.read(
                embedded_files(text), held, archived, place, current=current
            ):
                embeds.setdefault(path, hit)
                literals.setdefault(path, literal)
        named: dict[str, list[str]] = {}
        for path in sorted(embeds, key=lambda p: not attachments.is_bare([p])):
            sha = embeds[path].file.sha256
            taken = {fold(n): embeds[p[0]].file.sha256 for n, p in named.items()}
            name = attachments.free_name(
                [path], sha,
                lambda n, taken=taken, sha=sha: fold(n) not in held
                and taken.get(fold(n), sha) == sha,
            )  # fmt: skip
            name = next((n for n in named if fold(n) == fold(name)), name)
            named.setdefault(name, []).append(path)
        for name, paths in named.items():
            hits = [embeds[path] for path in paths]
            run = {"file": hits[0].file, "first": 0, "last": 0, "end": 0,
                   "embeds": dict.fromkeys(paths), "source": hits[0].source,
                   "doubt": [place] if any(h.doubt for h in hits) else []}  # fmt: skip
            self._plan(run, name, literals, place)


@dataclasses.dataclass
class AdoptPlan:
    pages: list[_Page]
    outside: list[dict]  # images in texts that belong to no stored page
    file_pages: list[str]  # pages kept as files, which have no attachments
    unread: list[str]  # texts that could not be read


def make_plan(view, store) -> AdoptPlan:
    from expnote.research import discussions
    from expnote.research.annotation_store import revision_shas

    notes = {n.doc_id: n for n in view.snapshot.notes if n.carrier == "sqlite"}
    finder = _Finder(view, store)
    pages: dict[str, _Page] = {}
    documents = store.conn.execute(
        "SELECT doc_id, topic_id, file_key, current_version_seq FROM discussion_docs "
        "WHERE topic_id IS NOT NULL OR carrier='sqlite' ORDER BY doc_id"
    ).fetchall()
    versions: set[str] = set()
    for doc in documents:
        page = _Page(view, store, finder, doc, notes.get(doc["doc_id"]))
        pages[page.doc_id] = page
        texts = {}
        for (seq,) in store.conn.execute(
            "SELECT version_seq FROM doc_versions WHERE doc_id=? "
            "ORDER BY version_seq",
            (page.doc_id,),
        ).fetchall():
            # A version is read as its latest amendment left it; every text it
            # has had is a version's text.
            shas = revision_shas(store.conn, page.doc_id, seq)
            versions.update(shas.values())
            sha = shas[max(shas)]
            try:
                texts[int(seq)] = (
                    sha, discussions.doc_text(store, sha, view.project_id)
                )  # fmt: skip
            except (ResearchError, OSError, UnicodeError):
                page.unread.append(int(seq))
        if texts:
            page.versions(texts)
    plan = AdoptPlan(list(pages.values()), [], [], [])
    _revisions(plan, view, store, finder, pages, versions)
    _decisions(plan, view, finder, pages)
    _other_texts(plan, view, store, finder)
    exported = {path for page in pages.values() if (path := _doc_path(view, page.doc))}
    plan.file_pages = sorted(
        view.vault_rel(n)
        for n in view.snapshot.notes
        if n.carrier != "sqlite" and view.abs_path(n) not in exported
    )
    return plan


def _outside(plan, finder, where: str, text: str, archived=None) -> None:
    """List the images of a text that has no page to keep them."""
    from expnote.research.render import embedded_files

    if not _MAYBE_IMAGE.search(text) and "figures" not in text:
        return
    seen, lost = embedded_files(text), _Unresolved()
    lost.remote(seen, where)
    items = [(i["embed"], i["text"], Found(None, i["reason"]))
             for i in lost.items.values()]  # fmt: skip
    items += [(name, literal, finder.image(name, archived or {}))
              for name, literal in seen.images.items()]  # fmt: skip
    for name, literal, hit in items:
        plan.outside.append(
            {
                "location": where,
                "embed": _quoted(name),
                "text": _quoted(literal),
                "found": hit.file is not None,
                **(
                    {"path": str(hit.file.path), "source": hit.source}
                    if hit.file
                    else {"reason": hit.source}
                ),
            }
        )


def _revisions(plan, view, store, finder, pages, versions) -> None:
    """The texts kept by hash that are no page version: frozen, submitted and reviewed
    revisions, in `revisions/` or `doc_texts`."""
    from expnote.research.attachments import assets_dir

    folder = assets_dir(view.project_id).parent
    texts: dict[str, bytes | Path] = {
        sha: bytes(body)
        for sha, body in store.conn.execute("SELECT sha256, body FROM doc_texts")
        if sha not in versions
    }
    if folder.is_dir():
        for path in folder.glob("*.md"):
            if path.stem not in versions:
                texts.setdefault(path.stem, path)
    owner = _owners(view)
    for sha in sorted(texts):
        where = f"revisions/{sha}.md"
        try:
            raw = texts[sha]
            raw = raw if isinstance(raw, bytes) else raw.read_bytes()
            text = raw.decode("utf-8-sig")
        except (OSError, UnicodeError):
            plan.unread.append(where)
            continue
        note = owner(sha, text)
        page = pages.get(note.doc_id) if note is not None else None
        if page is None:
            _outside(plan, finder, where, text, finder.archived(None, sha))
        else:
            page.placed(
                f"text:{sha}", [text], finder.archived(note, sha), current=False
            )
    proposals = folder.parent / "proposals"
    for path in sorted(proposals.glob("*.md")) if proposals.is_dir() else ():
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            plan.unread.append(f"proposals/{path.name}")
            continue
        _outside(plan, finder, f"proposals/{path.name}", text)


def _owners(view):
    """`owner(sha256, text)`: the stored page that a kept text belongs to, or None."""
    from expnote.research.lifecycle import _carried
    from expnote.research.model import parse_note
    from expnote.research.storage_paths import file_path
    from expnote.research.workflow import identity

    notes = [n for n in view.snapshot.notes if n.carrier == "sqlite" and n.doc_id]
    by_identity = {identity(view.project_id, n).casefold(): n for n in notes}
    carried = _carried(view)
    known: dict[str, object] = {}

    def tell(sha, note):
        if sha and note is not None:
            known.setdefault(sha, note)

    for ident, state in (view.cache.get("workflow") or {}).items():
        note = by_identity.get(ident.casefold())
        for sha in (
            state.get("revision"),
            state.get("reviewedEvidenceRevision"),
            state.get("previousConfirmed"),
            *state.get("history", []),
            *(state.get("archivedEvidence") or {}),
            *(state.get("revisionImages") or {}),
        ):
            tell(sha, note)
        for files in (state.get("archivedEvidence") or {}).values():
            for key, sha in files.items():
                if key.casefold().endswith(".md"):
                    try:
                        path = file_path(view.context.resolved, key)
                    except ResearchError:
                        continue
                    tell(sha, carried.get(path))
    for plan, sha in (view.cache.get("submissions") or {}).values():
        tell(sha, by_identity.get(str(plan).casefold()))

    def owner(sha, text):
        if sha in known:
            return known[sha]
        fm = parse_note(Path("page.md"), "page.md", text)
        ident = fm.get("id") or fm.get("record_id")
        return by_identity.get(str(ident).casefold()) if ident else None

    return owner


def _decisions(plan, view, finder, pages) -> None:
    """The texts of the decisions: with the plan page of each, when it is stored."""
    from expnote.research.decision_store import read_store

    plans = {
        str(n.get("id")): n.doc_id
        for n in view.snapshot.notes
        if n.type == "plan" and n.carrier == "sqlite"
    }
    with read_store(view.project_id) as store:
        for number, item in sorted(view.snapshot.decisions.items()):
            texts = [
                item.body_text, item.decision_text, item.lands_text,
                item.authorization or "",
                (store.archive(number) if store is not None else None) or "",
            ]  # fmt: skip
            texts = [t for t in dict.fromkeys(texts) if _MAYBE_IMAGE.search(t)]
            if not texts:
                continue
            page = next((pages[plans[p]] for p in item.plans if plans.get(p) in pages),
                        None)  # fmt: skip
            if page is not None:
                page.placed(f"decision:{number}", texts, {}, current=True)
                continue
            for text in texts:
                if not any(text != other and text in other for other in texts):
                    _outside(plan, finder, f"decision {number}", text)


def _other_texts(plan, view, store, finder) -> None:
    """Cited sources, then every other text of the stores that embeds an image."""
    from expnote.research.discuss_web import file_source, markdown_source
    from expnote.research.project_ids import _HISTORY, _key_sql, _other_rows
    from expnote.research.project_ids import _text_columns as text_columns

    conn = store.conn
    for ref_id, kind, target in conn.execute(
        "SELECT ref_id, kind, target FROM source_refs WHERE removed_at IS NULL "
        "AND kind IN ('file', 'markdown') ORDER BY ref_id"
    ).fetchall():
        where = f"source {ref_id}: {target}"
        try:
            read = file_source if kind == "file" else markdown_source
            text = read(store, str(ref_id))[2].decode("utf-8", errors="replace")
        except (ResearchError, OSError) as error:
            plan.unread.append(f"{where} ({getattr(error, 'code', 'unreadable')})")
            continue
        if kind == "markdown" or target.lower().endswith((".md", ".markdown")):
            _outside(plan, finder, where, text)
    for table, columns in text_columns(conn).items():
        if table in _HISTORY or table == "doc_attachments":
            continue
        for column in columns:
            for key, text in conn.execute(
                f'SELECT {_key_sql(conn, table)}, "{column}" FROM "{table}" '
                f"WHERE \"{column}\" LIKE '%![%' ORDER BY rowid"
            ).fetchall():
                for part in _strings(text):
                    _outside(plan, finder, f"{table}.{column} {key}", part)
    rows, problem = _other_rows("todos", view.project_id)
    if problem:
        plan.unread.append(problem)
    for row in rows:
        for column, value in row.items():
            if isinstance(value, str):
                _outside(plan, finder, f"todos.{column} {row['id']}", value)
    deviations = (view.cache.get("workflow") or {}).get(".deviations", {})
    _outside(plan, finder, "deviations", deviations.get("text") or "")


def _strings(text: str):
    """The strings of a column: of the decoded value when it holds JSON."""
    if text[:1] not in "[{":
        return [text]
    try:
        value = json.loads(text)
    except ValueError:
        return [text]
    out, queue = [], [value]
    while queue:
        item = queue.pop(0)
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, (dict, list)):
            queue += item.values() if isinstance(item, dict) else item
    return out


# ---- the report ---------------------------------------------------------------------


def _plan_hash(plan: AdoptPlan) -> str:
    rows = [
        [page.doc_id, item["file"].name, item["file"].sha256, item["file"].role,
         item["first"], item["end"], item["place"], list(item["file"].embeds)]
        for page in plan.pages
        for item in page.attach
    ]  # fmt: skip
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _attached(item) -> dict:
    file = item["file"]
    return {
        "name": file.name,
        "embed": file.embeds[0],
        "embeds": list(file.embeds),
        "text": _quoted(item["text"]),
        "role": file.role,
        "sha256": file.sha256,
        "size": file.size,
        "source": item["source"],
        "path": str(file.path),
        **(
            {"place": item["place"]}
            if item["place"]
            else {"firstVersion": item["first"], "endVersion": item["end"]}
        ),
        "maybeNotOriginal": bool(item["doubt"]),
        **({"maybeNotOriginalVersions": item["doubt"]} if item["doubt"] else {}),
    }


def _page_data(page: _Page) -> dict:
    from expnote.research.doc_ids import display

    return {
        "page": display(page.doc_id),
        "docId": page.doc_id,
        "attached": [_attached(item) for item in page.attach],
        "alreadyAttached": [
            {"name": name, "embeds": list(embeds)}
            for name, embeds in sorted(page.already.items())
        ],
        "unresolved": [
            {
                **item,
                "current": any(
                    v == page.current or str(v).startswith("decision:")
                    for v in item["versions"]
                ),
            }
            for item in page.lost.items.values()
        ],
        "linkedFiles": list(page.links.values()),
        "nameCollisions": attachments.collisions(page.shown),
        "unreadVersions": page.unread,
    }


def _data(plan: AdoptPlan, project_id: str) -> dict:
    pages = [_page_data(page) for page in plan.pages]
    fields = ("attached", "alreadyAttached", "unresolved", "linkedFiles",
              "unreadVersions")  # fmt: skip
    attached = [item for page in pages for item in page["attached"]]
    unresolved = [item for page in pages for item in page["unresolved"]]
    linked = [item for page in pages for item in page["linkedFiles"]]
    files = {item["sha256"]: item["size"] for item in attached}
    return {
        "project": project_id,
        "planHash": _plan_hash(plan),
        "pages": [page for page in pages if any(page[field] for field in fields)],
        "outsidePages": plan.outside,
        "filePages": plan.file_pages,
        "unreadTexts": plan.unread,
        "summary": {
            "pages": len(pages),
            "attach": len(attached),
            "files": len(files),
            "bytes": sum(files.values()),
            "alreadyAttached": sum(len(p["alreadyAttached"]) for p in pages),
            "unresolved": len(unresolved),
            "unresolvedInCurrentText": sum(i["current"] for i in unresolved),
            "maybeNotOriginal": sum(i["maybeNotOriginal"] for i in attached),
            "nameCollisions": sum(len(p["nameCollisions"]) for p in pages),
            "linkedFiles": len(linked),
            "linkedFilesNotFound": sum(
                not i["found"] and i["reason"] != REMOTE for i in linked
            ),
            "outsidePages": len(plan.outside),
            "outsidePagesNotFound": sum(not i["found"] for i in plan.outside),
            "filePages": len(plan.file_pages),
            "unread": len(plan.unread) + sum(len(p["unreadVersions"]) for p in pages),
        },
    }


def run_adopt(
    project: str, *, apply=False, expected_plan_hash=None, actor=None
) -> CommandResult:
    """Dry run (exit 4), or `apply` the plan whose hash is `expected_plan_hash`."""
    from expnote.research import annotation_store
    from expnote.research.project_ids import _memory_copy
    from expnote.research.registry import open_project
    from expnote.research.view import open_view
    from expnote.research.writeback import WriteContext, _append_audit, write_lock

    if apply and not expected_plan_hash:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "--apply needs --expected-plan-hash",
            exit_code=2,
            remediation="run the dry run, read it, and pass its data.planHash",
        )
    context = open_project(project)
    project_id = context.entry.id
    meta = {"project": project_id}
    if not apply:
        with (
            open_view(context=context) as view,
            _memory_copy(project_id) as store,
        ):
            data = _data(make_plan(view, store), project_id)
        pending = bool(data["summary"]["attach"])
        data.update(applied=False, dryRun=pending)
        if not pending:
            return CommandResult({**data, "nothingToDo": True}, meta=meta)
        data["confirmCommand"] = (
            f"expnote attach adopt {project_id} --apply "
            f"--expected-plan-hash {data['planHash']}"
        )
        return CommandResult(data, meta=meta, exit_code=DRY_RUN_EXIT)
    path = annotation_store.store_path(project_id)
    if not path.is_file():
        raise ResearchError(
            "NOT_FOUND", f"{project_id} has no annotation store", exit_code=3
        )
    ctx = WriteContext.for_project(context, actor)
    with write_lock(ctx), annotation_store.AnnotationStore.open(project_id) as store:
        store.actor = ctx.actor
        with open_view(context=context) as view:
            plan = make_plan(view, store)
        data = _data(plan, project_id)
        data.update(applied=False, dryRun=False)
        if not data["summary"]["attach"]:
            return CommandResult({**data, "nothingToDo": True}, meta=meta)
        if data["planHash"] != expected_plan_hash:
            raise ResearchError(
                "CONFLICT",
                "the project changed since this plan was made (planHash "
                f"{data['planHash'][:12]}, expected {expected_plan_hash[:12]})",
                exit_code=5,
                remediation="run the dry run again and review the new plan",
                details={"planHash": data["planHash"]},
            )
        backup = Path(f"{path}.attach-{data['planHash'][:12]}.bak")
        backup.unlink(missing_ok=True)
        target = sqlite3.connect(backup)
        try:
            store.conn.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
        finally:
            target.close()
        for page in plan.pages:
            for item in page.attach:
                attachments.save_blob(project_id, item["file"])
        at = now_iso()
        with store.transaction():
            for page in plan.pages:
                for item in page.attach:
                    attachments.insert_row(
                        store, page.doc_id, item["file"], item["first"], ctx.actor,
                        end=item["end"], at=at, place=item["place"],
                    )  # fmt: skip
            store.event("store", "attachments", "adopt", None, data["summary"])
        _append_audit(
            ctx,
            {
                "command": "attach adopt",
                "op": "attach-adopt",
                "path": path.name,
                "address": "doc_attachments",
                "authorization": None,
                "planHash": data["planHash"],
                "attached": data["summary"]["attach"],
                "backup": str(backup),
            },
        )
    warnings = attachments.sync_export(context, ctx, "attach adopt")
    data.update(applied=True, backup=str(backup))
    return CommandResult(data, warnings, meta)


def render(data: dict) -> str:
    counts = data["summary"]
    verb = "attached" if data.get("applied") else "to attach"
    lines = [
        f"{counts['pages']} pages: {counts['attach']} {verb} "
        f"({counts['files']} files, {counts['bytes'] / 2**20:.1f} MB), "
        f"{counts['alreadyAttached']} already attached",
        f"  not held: {counts['unresolved']} images not found "
        f"({counts['unresolvedInCurrentText']} in a current text), "
        f"{counts['linkedFilesNotFound']} linked files not found, "
        f"{counts['outsidePages']} images in texts outside the pages "
        f"({counts['outsidePagesNotFound']} not found), "
        f"{counts['unread']} texts not read, "
        f"{counts['filePages']} pages kept as files",
        f"  to check: {counts['maybeNotOriginal']} maybe not the original file, "
        f"{counts['nameCollisions']} file names with more than one file",
    ]
    for page in data["pages"]:
        lines.append(page["page"])
        for item in page["attached"]:
            end = item.get("endVersion")
            span = item.get("place") or (
                f"v{item['firstVersion']}-" + (f"v{end - 1}" if end else "")
            )
            mark = "  MAYBE NOT THE ORIGINAL" if item["maybeNotOriginal"] else ""
            where = f"{item['source']}: {item['path']}"
            lines.append(f"  + {item['name']}  {span}  {where}{mark}")
        lines += [f"  = {item['name']}" for item in page["alreadyAttached"]]
        for item in page["unresolved"]:
            where = ", ".join(map(_where, item["versions"]))
            lines.append(f"  ! {item['text']}  {item['reason']}  ({where})")
        for item in page["linkedFiles"]:
            if not item["found"]:
                lines.append(f"  - link {item['text']}  {item['reason']}")
        for item in page["nameCollisions"]:
            names = ", ".join(f"{f['embed']} -> {f['name']}" for f in item["files"])
            lines.append(f"  ~ {item['fileName']} names different files: {names}")
        if page["unreadVersions"]:
            unread = ", ".join(map(_where, page["unreadVersions"]))
            lines.append(f"  ! no stored text: {unread}")
    if data["outsidePages"]:
        lines.append("images in texts outside the pages (not attached)")
        for item in data["outsidePages"]:
            lines.append(
                f"  ! {item['location']}: {item['text']}  "
                + (item["path"] if item["found"] else item["reason"])
            )
    lines += [f"not read: {where}" for where in data["unreadTexts"]]
    lines += [f"kept as a file: {where}" for where in data["filePages"]]
    if data.get("confirmCommand"):
        lines += ["dry-run: nothing was written. To apply, run:",
                  f"  {data['confirmCommand']}"]  # fmt: skip
    elif data.get("applied"):
        lines.append(f"backup of the store: {data['backup']}")
    else:
        lines.append("nothing to attach")
    return "\n".join(lines)


def _where(version) -> str:
    return f"v{version}" if isinstance(version, int) else version

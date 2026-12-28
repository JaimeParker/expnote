"""Derived cross-store search and the unified link graph.

`xsearch.sqlite` lives beside the vault index under the data home
(`research/index/<project>/`), is rebuilt whenever one of its sources changed,
and is never part of a backup. It holds:

- `xdocs` / `xfts`: methodology records, documents (chunked by heading),
  published annotations, linked-workspace runs, docs, benchmarks and
  collections, and the legacy decisions;
- `xlinks`: every `[[...]]` mention (vault notes, documents, record bodies, run
  analyses, workspace docs), every bare record id in a note, document or
  workspace doc that names one live record (kind `bare`, the ids the rendered
  page links) and every live typed edge of the methodology store.

Sources are read only (`?mode=ro` or the CLI's read-only preview copy), never
attached. A source's stamp (`runs._sqlite_stamp`), the vault index content
revision and generation and `ENGINE_VERSION` decide whether the file is stale.
The stamps are read, and every source is read, under the build lock, so a
commit that lands meanwhile can only make the next call rebuild. A build that
could not read a source is marked `incomplete` and is retried on the next call.

`unified_search` fuses ranked legs with reciprocal rank fusion (k = 60). A leg
is `(name, ranked keys)`; the optional semantic leg (`semantic.py`) joins the
vault and xsearch legs in `--mode hybrid` (and `auto` once it is built).
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from expnote import doc_links
from expnote.path_guard import PathGuardError, resolve_within
from expnote.research import doc_supplements, ref_text
from expnote.research.errors import ResearchError
from expnote.research.extract import extract_bare_ids, extract_links
from expnote.research.glossary import term_key
from expnote.research.index import LOCK_TIMEOUT_SECONDS, rel_prefix
from expnote.research.refs import (
    METHODOLOGY_NS,
    SEARCH_NS,
    WORKSPACE_NS,
    RefResolver,
    bare_record,
    benchmark_extra,
    missing,
    refuse_pending_recovery,
)
from expnote.research.runs import _sqlite_stamp, never_migrate, workspace_stamp
from expnote.research.textkit import is_attachment_name, parse_link, sha256_text
from expnote.workspace import data_home

XSEARCH_SCHEMA = 2
ENGINE_VERSION = "xsearch-4"
ALL_NS = SEARCH_NS
RRF_K = 60
LEG_DEPTH = 200
TRIGRAM_MIN = 3
SNIPPET_LIMIT = 200
SCOPES = ("all", "research", "methodology", "runs")
MODES = ("auto", "lexical", "semantic", "hybrid")
# A workspace doc is indexed as `# <title>`, a blank line, then its body: body
# line 1 is line 3 of the indexed text.
_WSDOC_HEAD_LINES = 2

DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE xdocs(
  id INTEGER PRIMARY KEY,
  ns TEXT NOT NULL,
  ref TEXT NOT NULL,
  kind TEXT,
  status TEXT,
  title TEXT NOT NULL,
  section TEXT NOT NULL DEFAULT '',
  line_start INTEGER NOT NULL,
  line_end INTEGER NOT NULL,
  source TEXT,
  sha256 TEXT,
  project TEXT,
  body TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT '',
  UNIQUE(ns, ref, section)
);
CREATE INDEX xdocs_ref ON xdocs(ns, ref);
CREATE VIRTUAL TABLE xfts USING fts5(
  title, headings, body, content='', tokenize='trigram'
);
CREATE TABLE xlinks(
  id INTEGER PRIMARY KEY,
  src_ns TEXT NOT NULL,
  src_ref TEXT NOT NULL,
  src_ver INTEGER,
  src_line INTEGER,
  raw TEXT NOT NULL,
  kind TEXT NOT NULL,
  rel TEXT NOT NULL,
  dst_ns TEXT,
  dst_ref TEXT NOT NULL,
  dst_section TEXT NOT NULL DEFAULT '',
  label TEXT NOT NULL DEFAULT '',
  resolution TEXT NOT NULL,
  src_path TEXT
);
CREATE INDEX xlinks_src ON xlinks(src_ns, src_ref);
CREATE INDEX xlinks_dst ON xlinks(dst_ns, dst_ref);
"""


# ---- location, stamps, lock -------------------------------------------------------


def _dir_key(project_id: str) -> str:
    """A directory name that is unique per project id and never a path.

    The readable prefix is cosmetic; the digest of the whole id keeps `a/b` and
    `a_b` (and anything with `..`) apart.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", project_id).strip("._")[:32] or "project"
    digest = hashlib.sha256(project_id.encode("utf-8")).hexdigest()[:16]
    return f"xsearch-{safe}-{digest}"


def xsearch_dir(project_id: str) -> Path:
    root = data_home() / "research" / "index"
    try:
        return resolve_within(root, _dir_key(project_id))
    except PathGuardError as error:
        raise ResearchError(
            "ENV_INDEX_PATH",
            f"the search index directory is not safe: {error}",
            exit_code=6,
        ) from None


def xsearch_path(project_id: str) -> Path:
    return xsearch_dir(project_id) / "xsearch.sqlite"


def _plain(value):
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    return value


def source_stamps(view, names: list[str]) -> dict:
    """Everything whose change makes the derived index stale."""
    from expnote.research import annotation_store, decision_store, todo_store

    pid = view.project_id
    stamps = {
        "annotations": _plain(_sqlite_stamp(annotation_store.store_path(pid))),
        "decisions": _plain(_sqlite_stamp(decision_store.store_path(pid))),
        "todos": _plain(_sqlite_stamp(todo_store.store_path(pid))),
        "workspaces": _plain(workspace_stamp(names)),
    }
    meta = dict(view.conn.execute("SELECT key, value FROM meta"))
    stamps["vault"] = {
        "contentRev": meta.get("content_rev"),
        "builtAt": meta.get("built_at"),
        "engine": meta.get("engine_version"),
        # A full reindex starts content_rev over at 1: the generation tells a
        # rebuilt vault index from the one this file was derived from.
        "generation": meta.get("generation"),
    }
    stamps["engine"] = ENGINE_VERSION
    return stamps


def _stamp_key(stamps: dict) -> str:
    """Stamps minus the vault `builtAt` (it moves on every refresh, even a no-op)."""
    trimmed = {**stamps, "vault": {**stamps["vault"], "builtAt": None}}
    return json.dumps(trimmed, sort_keys=True)


@contextlib.contextmanager
def _lock(directory: Path, name: str = "xsearch.lock") -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / name, "a+")  # noqa: SIM115
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    try:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ResearchError(
                        "ENV_INDEX_LOCKED",
                        f"another process is writing the search index ({directory})",
                        exit_code=6,
                        retryable=True,
                        remediation="retry in a few seconds",
                    ) from None
                time.sleep(0.1)
        yield
    finally:
        handle.close()


def open_reader(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _meta(conn: sqlite3.Connection) -> dict:
    try:
        return dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.Error:
        return {}


@dataclasses.dataclass
class XState:
    path: Path | None
    built: bool
    refreshed: bool = False
    stale: bool = False
    built_at: str | None = None
    warnings: list[dict] = dataclasses.field(default_factory=list)
    incomplete: bool = False

    def meta(self) -> dict:
        return {
            "built": self.built,
            "refreshed": self.refreshed,
            "stale": self.stale,
            "builtAt": self.built_at,
            "incomplete": self.incomplete,
        }


def _current(path: Path, key: str, project_id: str) -> dict | None:
    """The file's meta when it is a readable index built for `key`, else None.

    `_fresh` also needs the file to belong to this project (its `project_id`
    meta) and to be complete: a build that missed a source is retried.
    """
    if not path.is_file():
        return None
    try:
        conn = open_reader(path)
    except sqlite3.Error:
        return None
    try:
        meta = _meta(conn)
    finally:
        conn.close()
    ok = (
        meta.get("xsearch_schema") == str(XSEARCH_SCHEMA)
        and meta.get("engine_version") == ENGINE_VERSION
        and meta.get("project_id") == project_id
        and meta.get("incomplete") != "1"
    )
    return {**meta, "_fresh": ok and meta.get("source_stamp") == key} if meta else None


def _state_of(path: Path, current: dict, **extra) -> XState:
    try:
        warnings = json.loads(current.get("warnings") or "[]")
    except ValueError:
        warnings = []
    return XState(
        path, True, built_at=current.get("built_at"), warnings=warnings,
        incomplete=current.get("incomplete") == "1", **extra,
    )  # fmt: skip


def _usable(current: dict | None, pid: str) -> bool:
    """A file left by another project (or an older engine) is never read."""
    return (
        current is not None
        and current.get("project_id") == pid
        and current.get("xsearch_schema") == str(XSEARCH_SCHEMA)
        and current.get("engine_version") == ENGINE_VERSION
    )


def ensure_xsearch(view, *, refresh: bool = True, full: bool = False) -> XState:
    """Bring `xsearch.sqlite` up to date (unless `refresh` is False)."""
    pid = view.project_id
    path = xsearch_path(pid)
    names = _linked(view)
    key = _stamp_key(source_stamps(view, names))
    current = _current(path, key, pid)
    if current is not None and current["_fresh"] and not full:
        return _state_of(path, current)
    if not refresh and not full:
        if not _usable(current, pid):
            return XState(None, False, stale=True)
        return _state_of(path, current, stale=True)
    with _lock(xsearch_dir(pid)):
        # Stamp first, then read every source: a commit between the two can only
        # leave the file older than its stamp, which the next call rebuilds.
        key = _stamp_key(source_stamps(view, names))
        current = _current(path, key, pid)
        if current is not None and current["_fresh"] and not full:
            return _state_of(path, current)
        warnings, incomplete = build_xsearch(view, path, key)
    fresh = _current(path, key, pid)
    return XState(
        path, True, refreshed=True, built_at=(fresh or {}).get("built_at"),
        warnings=warnings, incomplete=incomplete,
    )  # fmt: skip


def _linked(view) -> list[str]:
    return list(dict.fromkeys(view.context.entry.workspaces))


# ---- building ---------------------------------------------------------------------


class _Builder:
    def __init__(self, conn, view, resolver: RefResolver):
        self.conn, self.view, self.resolver = conn, view, resolver
        self.project = view.project_id
        self.exts = view.profile.attachment_exts
        self.addresses: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.warnings: list[dict] = []
        self.incomplete = False
        self.snapshot = view.snapshot
        self.seen: set[tuple[str, str]] = set()

    def lost(self, message: str) -> None:
        """A source could not be read: the index is usable but incomplete."""
        self.incomplete = True
        self.warnings.append({"code": "XSEARCH_SOURCE", "message": message})

    def doc(
        self, ns, ref, *, kind=None, status=None, title, text, source=None,
        chunked=False, ver=None, links=True, scope="",
    ):  # fmt: skip
        if (ns, ref) in self.seen:
            self.warnings.append(
                {"code": "XSEARCH_DUPLICATE",
                 "message": f"{ns} {ref} appears more than once; the first is indexed"}
            )  # fmt: skip
            return
        self.seen.add((ns, ref))
        whole = sha256_text(text)
        rows = ref_text.chunks(text) if chunked else [
            {"section": "", "heading": "", "start": 1,
             "end": max(len(ref_text.split_lines(text)), 1), "text": text}
        ]  # fmt: skip
        all_headings = " | ".join(e["text"] for e in ref_text.outline(text))
        for row in rows:
            cursor = self.conn.execute(
                "INSERT INTO xdocs(ns, ref, kind, status, title, section, "
                "line_start, line_end, source, sha256, project, body, scope) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ns, ref, kind, status, title, row["section"], row["start"],
                 row["end"], source, whole, self.project, row["text"], scope),
            )  # fmt: skip
            self.conn.execute(
                "INSERT INTO xfts(rowid, title, headings, body) VALUES(?,?,?,?)",
                (cursor.lastrowid, title, row["heading"] or all_headings, row["text"]),
            )
        self.counts[ns] = self.counts.get(ns, 0) + 1
        if links:
            self.links(ns, ref, ver, text)

    def links(self, src_ns, src_ref, ver, text, fm_len=0, src_path=None):
        for record in extract_links(text, fm_len):
            if not record.target or is_attachment_name(record.target, self.exts):
                continue
            parsed = parse_link(record.raw)
            try:
                found = self.resolver.resolve(record.target)
            except (ValueError, OverflowError):
                found = missing(record.target, "the id is out of range")
            dst_ns, dst_ref = found.key if found.found else (None, record.target)
            self.conn.execute(
                "INSERT INTO xlinks(src_ns, src_ref, src_ver, src_line, raw, kind, "
                "rel, dst_ns, dst_ref, dst_section, label, resolution, src_path) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (src_ns, src_ref, ver, record.line, record.raw, record.kind,
                 "mentions", dst_ns, dst_ref, parsed.section, parsed.label,
                 found.resolution, src_path),
            )  # fmt: skip

    def bare_mentions(
        self, src_ns, src_ref, ver, text, fm_len=0, src_path=None, head_lines=0
    ):
        """A bare record id (`DSN-0033`) in prose is a mention of that record when
        it names one live record, exactly when the rendered page links it
        (`refs.bare_record`). Unknown, ambiguous and self ids are not recorded."""
        for token, line in extract_bare_ids(text, fm_len):
            try:
                found = self.resolver.resolve(token)
            except (ResearchError, sqlite3.Error, OSError, ValueError, OverflowError):
                continue
            if not bare_record(found) or found.key == (src_ns, src_ref):
                continue
            self.conn.execute(
                "INSERT INTO xlinks(src_ns, src_ref, src_ver, src_line, raw, kind, "
                "rel, dst_ns, dst_ref, dst_section, label, resolution, src_path) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (src_ns, src_ref, ver, line + head_lines, token, "bare", "mentions",
                 *found.key, "", "", "ok", src_path),
            )  # fmt: skip

    # What a `doc_links` target kind is called in the index.
    _WS_NS = {
        "doc": "wsdoc", "run": "run", "benchmark": "benchmark",
        "collection": "collection",
    }  # fmt: skip

    def workspace_links(
        self, name, doc_id, conn, *, head_lines: int = _WSDOC_HEAD_LINES
    ):
        """The `xlinks` of one workspace doc, read from its `doc_links` rows.

        A link the workspace resolved (id or unique title) is filed as it is, an
        ambiguous one stays ambiguous, and only a link the workspace could not
        place (`missing`) goes to the project resolver, which knows plans,
        decisions, notes and the other linked workspaces."""
        src = ("wsdoc", f"{name}:{doc_id}")
        cols = {
            r[1] for r in conn.execute("PRAGMA table_info(doc_links)").fetchall()
        }
        kind_col = "link_kind" if "link_kind" in cols else "'link'"
        for row in conn.execute(
            f"SELECT raw, target_raw, target_kind, target_id, section, label, "
            f"line_no, {kind_col}, resolution FROM doc_links WHERE src_doc_id = ? "
            "ORDER BY line_no, position, id",
            (doc_id,),
        ):
            raw, target, kind, ident, section, label, line, link_kind, state = tuple(
                row
            )
            if state in ("ok", "title"):
                dst_ns, dst_ref = self._WS_NS[kind], f"{name}:{ident}"
                state = "ok" if state == "ok" else "alias"
            elif state == "ambiguous":
                dst_ns, dst_ref = None, target
            else:
                try:
                    found = self.resolver.resolve(target)
                except (ValueError, OverflowError):
                    found = missing(target, "the id is out of range")
                dst_ns, dst_ref = found.key if found.found else (None, target)
                state = found.resolution
            self.conn.execute(
                "INSERT INTO xlinks(src_ns, src_ref, src_ver, src_line, raw, kind, "
                "rel, dst_ns, dst_ref, dst_section, label, resolution, src_path) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*src, None, line + head_lines, raw, link_kind or "link", "mentions",
                 dst_ns, dst_ref, section, label, state, None),
            )  # fmt: skip

    def typed(self, src_ns, src_ref, rel, dst_ns, dst_ref, note):
        self.conn.execute(
            "INSERT INTO xlinks(src_ns, src_ref, raw, kind, rel, dst_ns, dst_ref, "
            "label, resolution) VALUES(?,?,?,?,?,?,?,?,?)",
            (src_ns, src_ref, f"{src_ref} {rel} {dst_ref}", "typed", rel, dst_ns,
             dst_ref, note or "", "ok"),
        )  # fmt: skip


def _fresh_snapshot(view):
    """The project snapshot read now, under the build lock.

    The view's own snapshot was loaded before the stamps; reading the legacy
    decisions, the workflow state and the notes again here keeps old content
    from being filed under a newer stamp.
    """
    from expnote.research.index import snapshot_from_index

    states = None
    if view.context.entry.workflow:
        from expnote.research.workflow import read_state

        states, _ = read_state(view.project_id)
    return snapshot_from_index(view.context, view.conn, states)


def build_xsearch(view, path: Path, key: str) -> tuple[list[dict], bool]:
    """Write a fresh index beside `path` and move it into place atomically.

    Returns (warnings, incomplete). An incomplete file is still published, but
    marked so the next call retries instead of trusting it.
    """
    refuse_pending_recovery(view.project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".building")
    for suffix in ("", "-journal", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(tmp) + suffix)
    conn = sqlite3.connect(tmp)
    conn.row_factory = sqlite3.Row
    warnings: list[dict] = []
    incomplete = False
    try:
        conn.executescript(DDL)
        fresh = _fresh_snapshot(view)
        view.cache["_effective_notes"] = {view.vault_rel(n): n for n in fresh.notes}
        with never_migrate(), RefResolver(view, snapshot=fresh) as resolver:
            builder = _Builder(conn, view, resolver)
            builder.snapshot = fresh
            _index_notes_links(builder)
            _index_legacy_decisions(builder)
            glossary = _index_methodology(builder)
            _index_workspaces(builder)
            _index_todos(builder)
            for problem in resolver.problems:
                builder.lost(problem)
            warnings = builder.warnings
            incomplete = builder.incomplete
            meta = {
                "xsearch_schema": str(XSEARCH_SCHEMA),
                "engine_version": ENGINE_VERSION,
                "project_id": view.project_id,
                "built_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
                "source_stamp": key,
                "incomplete": "1" if incomplete else "0",
                "warnings": json.dumps(warnings, ensure_ascii=False, sort_keys=True),
                "glossary": json.dumps(glossary, ensure_ascii=False, sort_keys=True),
                "counts": json.dumps(builder.counts, sort_keys=True),
            }
            conn.executemany("INSERT INTO meta(key, value) VALUES(?,?)", meta.items())
        conn.commit()
    except BaseException:
        conn.close()
        for suffix in ("", "-journal"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(str(tmp) + suffix)
        raise
    conn.close()
    for suffix in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(path) + suffix)
    os.replace(tmp, path)
    return warnings, incomplete


def _index_notes_links(builder: _Builder) -> None:
    """Links of every vault note (the notes themselves stay in `index.sqlite`)."""
    view = builder.view
    prefix = rel_prefix(view.context)
    rows = view.conn.execute(
        "SELECT f.rel, f.logical_rel, n.stem, n.type, n.entity_id, n.status, "
        "n.title, n.fm_raw, n.body FROM notes n JOIN files f ON f.id = n.file_id "
        "WHERE f.is_conflict = 0 AND substr(f.rel, 1, ?) = ? ORDER BY f.nrel",
        (len(prefix), prefix),
    ).fetchall()
    for row in rows:
        src = builder.resolver.note_ref(row, row["stem"], "ok")
        # Split layout: the text the project view shows (stored state applied).
        effective = builder.resolver.effective_note(row["rel"])
        if effective is not None:
            text, fm_len = effective.text, len(effective.text) - len(effective.body)
        else:
            text, fm_len = row["fm_raw"] + row["body"], len(row["fm_raw"])
        builder.links(src.ns, src.ref, None, text, fm_len, src_path=row["rel"])
        builder.bare_mentions(src.ns, src.ref, None, text, fm_len, src_path=row["rel"])


def _index_legacy_decisions(builder: _Builder) -> None:
    snapshot = builder.snapshot
    for number in sorted(snapshot.decisions):
        decision = snapshot.decisions[number]
        if decision.source != "db":
            continue
        ident = decision.decision_id or str(number)
        builder.doc(
            "legacy-decision", ident, kind=decision.layer or None,
            status=decision.status, title=decision.title or ident,
            text=ref_text.legacy_decision_text(decision), source="decisions.sqlite",
            scope=decision.scope or "research",
        )  # fmt: skip


def _rows(conn, sql, *params):
    return [dict(r) for r in conn.execute(sql, params)]


def _index_methodology(builder: _Builder) -> dict:
    """Records, documents and annotations; returns the agreed-term map."""
    store = builder.resolver.store
    glossary: dict[str, list[str]] = {}
    if store is None:
        return glossary
    c = store.conn
    doc = builder.doc
    src = "annotations.sqlite"
    texts: dict[str, list[dict]] = {}
    for t in _rows(c, "SELECT * FROM ruling_texts ORDER BY rec_id, seq"):
        texts.setdefault(t["rec_id"], []).append(t)
    for r in _rows(c, "SELECT * FROM rulings ORDER BY rec_id"):
        doc("ruling", r["rec_id"], kind=r["set_key"], status=r["state"],
            title=r["title"], text=ref_text.ruling_text(r, texts.get(r["rec_id"], [])),
            source=src)  # fmt: skip
    options: dict[str, list[dict]] = {}
    for o in _rows(c, "SELECT * FROM decision_options ORDER BY option_id"):
        options.setdefault(o["rec_id"], []).append(o)
    answers: dict[str, list[dict]] = {}
    for a in _rows(c, "SELECT * FROM decision_answers ORDER BY answer_id"):
        answers.setdefault(a["rec_id"], []).append(a)
    for r in _rows(c, "SELECT * FROM method_decisions ORDER BY rec_id"):
        doc("decision", r["rec_id"], status=r["status"], title=r["title"],
            text=ref_text.decision_text(
                r, options.get(r["rec_id"], []), answers.get(r["rec_id"], [])
            ), source=src)  # fmt: skip
    for r in _rows(c, "SELECT * FROM questions ORDER BY rec_id"):
        title = ref_text.one_line(r["text"])
        doc("question", r["rec_id"], status=r["status"], title=title,
            text=ref_text.question_text(r, title), source=src)  # fmt: skip
    for r in _rows(c, "SELECT * FROM findings ORDER BY rec_id"):
        title = ref_text.one_line(r["statement"])
        doc("finding", r["rec_id"], kind=r["grade"], status=r["status"], title=title,
            text=ref_text.finding_text(r, title), source=src)  # fmt: skip
    for r in _rows(c, "SELECT * FROM risks ORDER BY rec_id"):
        title = ref_text.one_line(r["statement"])
        doc("risk", r["rec_id"], status=r["status"], title=title,
            text=ref_text.risk_text(r, title), source=src)  # fmt: skip
    for r in _rows(c, "SELECT * FROM working_agreements ORDER BY wa_id"):
        doc("agreement", r["wa_id"], status=r["status"],
            title=ref_text.one_line(r["text"]), text=ref_text.agreement_text(r),
            source=src)  # fmt: skip
    for r in _rows(c, "SELECT * FROM glossary_terms ORDER BY id"):
        doc("term", r["id"], status=r["status"], title=r["term"],
            text=ref_text.term_text(r), source=src)  # fmt: skip
        if r["status"] == "agreed":
            try:
                aliases = json.loads(r["aliases_json"] or "[]")
            except ValueError:
                aliases = []
            members = [r["term"], *[a for a in aliases if isinstance(a, str)]]
            for member in members:
                glossary[term_key(member)] = members
    _index_annotations(builder, store)
    _index_documents(builder, store)
    for link in _rows(
        c,
        "SELECT l.src, l.rel, l.dst, l.note, a.kind AS src_kind, b.kind AS dst_kind "
        "FROM links l JOIN records a ON a.rec_id = l.src "
        "JOIN records b ON b.rec_id = l.dst WHERE l.removed_at IS NULL "
        "ORDER BY l.link_id",
    ):
        builder.typed(
            _kind_ns(link["src_kind"]), builder.addresses.get(link["src"], link["src"]),
            link["rel"], _kind_ns(link["dst_kind"]),
            builder.addresses.get(link["dst"], link["dst"]), link["note"],
        )  # fmt: skip
    return glossary


def _kind_ns(kind: str) -> str:
    from expnote.research.refs import _KIND_NS

    return _KIND_NS.get(kind, kind)


def _index_annotations(builder: _Builder, store) -> None:
    from expnote.research.annotation_address import render_address

    c = store.conn
    replies: dict[str, list[dict]] = {}
    for r in _rows(c, "SELECT * FROM annotation_replies ORDER BY reply_id"):
        replies.setdefault(r["annotation_id"], []).append(r)
    for row in _rows(
        c, "SELECT * FROM annotations WHERE visibility = 'published' ORDER BY number"
    ):
        try:
            address = render_address(
                row["scope_kind"], row["scope_id"], row["local_no"]
            )
        except (ValueError, TypeError):
            address = row["id"]
        builder.addresses[row["id"]] = address
        builder.doc(
            "annotation", address, kind=row["kind"], status=row["status"],
            title=ref_text.one_line(row["body"]),
            text=ref_text.annotation_text(address, row, replies.get(row["id"], [])),
            source="annotations.sqlite",
        )  # fmt: skip


def _index_documents(builder: _Builder, store) -> None:
    from expnote.research.discussions import doc_text

    pid = builder.project
    # A SQLite-carried Overview document is a vault note (`@docs/<doc_id>.md`)
    # and is indexed by the vault leg under its own namespace; indexing it
    # here as a `doc` as well would list it twice.
    owned = doc_supplements.owned_ids(store)
    for row in _rows(
        store.conn,
        "SELECT * FROM discussion_docs WHERE topic_id IS NOT NULL "
        "OR carrier != 'sqlite' ORDER BY doc_id",
    ):
        try:
            text = doc_text(store, row["current_sha256"], pid)
        except (ResearchError, OSError, UnicodeDecodeError):
            builder.incomplete = True
            builder.warnings.append(
                {"code": "XSEARCH_DOC_TEXT",
                 "message": f"{row['doc_id']}: no stored text for the current version"}
            )  # fmt: skip
            text = ""
        builder.doc(
            "doc", row["doc_id"], kind=doc_supplements.shown_kind(row, owned),
            title=row["title"], text=text,
            source=row["file_key"], chunked=True, ver=row["current_version_seq"],
        )  # fmt: skip
        builder.bare_mentions("doc", row["doc_id"], row["current_version_seq"], text)


def _index_workspaces(builder: _Builder) -> None:
    resolver = builder.resolver
    for name, conn in sorted(resolver.connections().items()):
        try:
            _index_one_workspace(builder, name, conn)
        except sqlite3.Error as error:
            builder.lost(f"workspace {name}: {error}")


def _index_one_workspace(builder: _Builder, name: str, conn) -> None:
    doc = builder.doc
    for r in _rows(
        conn,
        "SELECT r.*, COALESCE(t.title, '') AS topic FROM runs r "
        "LEFT JOIN topics t ON t.id = r.topic_id WHERE r.deleted_at IS NULL "
        "ORDER BY r.id",
    ):
        doc("run", f"{name}:{r['id']}", kind="run", status=r["status"],
            title=f"{r['id']} {r['topic']}".strip(), text=ref_text.run_text(r),
            source=name, chunked=True)  # fmt: skip
    # At schema 8 the workspace has already parsed and resolved every `[[...]]`
    # of its docs (`doc_links`): that table is the one source of those links.
    from_table = doc_links.has_table(conn)
    for r in _rows(conn, "SELECT * FROM docs WHERE deleted_at IS NULL ORDER BY id"):
        ref = f"{name}:{r['id']}"
        fresh = ("wsdoc", ref) not in builder.seen
        doc("wsdoc", ref, kind="doc", title=r["title"],
            text=ref_text.wsdoc_text(r), source=name, chunked=True,
            links=not from_table)  # fmt: skip
        head_lines = _WSDOC_HEAD_LINES + str(r["title"] or "").count("\n")
        if from_table and fresh:
            builder.workspace_links(name, r["id"], conn, head_lines=head_lines)
        if fresh:
            builder.bare_mentions(
                "wsdoc", ref, None, r["body"] or "", head_lines=head_lines
            )
    for r in _rows(
        conn, "SELECT * FROM benchmarks WHERE deleted_at IS NULL ORDER BY id"
    ):
        doc("benchmark", f"{name}:{r['id']}", kind="benchmark", title=r["title"],
            text=ref_text.named_text(r, benchmark_extra(conn, r["id"])),
            source=name)  # fmt: skip
    for r in _rows(
        conn, "SELECT * FROM collections WHERE deleted_at IS NULL ORDER BY id"
    ):
        doc("collection", f"{name}:{r['id']}", kind="collection", title=r["title"],
            text=ref_text.named_text(r), source=name)  # fmt: skip


def _index_todos(builder: _Builder) -> None:
    from expnote.research.todos import manual_todos

    try:
        items = manual_todos(builder.view)
    except (ResearchError, sqlite3.Error, OSError) as error:
        builder.lost(f"todos: {error}")
        return
    for item in items:
        # Equal unchecked lines of the old TODO file share one id: the first
        # is indexed and `doc` reports the others.
        builder.doc(
            "todo", item["id"], kind="manual", status="open",
            title=ref_text.one_line(item["message"]),
            text=ref_text.todo_text(item), source="todos.sqlite",
        )  # fmt: skip


# ---- querying: lexical leg --------------------------------------------------------


def expand_terms(
    conn: sqlite3.Connection, terms: list[str], *, expand: bool = True
) -> tuple[list[list[str]], list[dict]]:
    """Groups of alternatives per query phrase; agreed glossary terms expand.

    A term or alias of several words is matched as a phrase of the query (the
    longest phrase first), so `bonus signal` reaches the canonical term and
    every other alias, and the reverse.
    """
    glossary: dict[str, list[str]] = {}
    if expand:
        with contextlib.suppress(ValueError):
            glossary = json.loads(_meta(conn).get("glossary") or "{}")
    longest = max((len(term_key(k).split()) for k in glossary), default=1)
    groups: list[list[str]] = []
    expanded: list[dict] = []
    index = 0
    while index < len(terms):
        span = min(longest, len(terms) - index)
        while (
            span > 1
            and term_key(" ".join(terms[index : index + span])) not in glossary
        ):
            span -= 1
        phrase = " ".join(terms[index : index + span])
        members = glossary.get(term_key(phrase))
        index += span
        if members:
            ordered = [phrase, *[m for m in members if term_key(m) != term_key(phrase)]]
            groups.append(ordered)
            expanded.append({"term": phrase, "members": ordered})
        else:
            groups.append([phrase])
    return groups, expanded


def _quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _fts_expression(groups: list[list[str]]) -> str:
    parts = []
    for group in groups:
        usable = [m for m in group if len(m) >= TRIGRAM_MIN]
        parts.append(
            _quoted(usable[0])
            if len(usable) == 1
            else "(" + " OR ".join(_quoted(m) for m in usable) + ")"
        )
    return " AND ".join(parts)


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _scope_filter(
    ns, kind, status, workspace, decision_scope=None
) -> tuple[list[str], list]:
    where, params = [], []
    if ns:
        where.append(f"d.ns IN ({','.join('?' * len(ns))})")
        params += list(ns)
    if kind:
        where.append("d.kind = ?")
        params.append(kind)
    if status:
        where.append("d.status = ?")
        params.append(status)
    if workspace:
        marks = ",".join("?" * len(WORKSPACE_NS))
        where.append(f"(d.ns NOT IN ({marks}) OR d.source = ?)")
        params += [*WORKSPACE_NS, workspace]
    if decision_scope:
        # An engineering decision never shows in a research search (and back).
        where.append("(d.ns != 'legacy-decision' OR d.scope = ?)")
        params.append(decision_scope)
    return where, params


def search_xsearch(
    conn: sqlite3.Connection,
    groups: list[list[str]],
    *,
    ns=None,
    kind=None,
    status=None,
    workspace=None,
    decision_scope=None,
    limit: int = LEG_DEPTH,
) -> tuple[list[dict], str]:
    """(ranked rows, match mode); one row per (ns, ref): its best section.

    Members of three or more characters go through the trigram FTS; shorter
    ones (a two-character alias, say) are matched with LIKE beside it, inside
    the same group, so no alternative is dropped.
    """
    where, params = _scope_filter(ns, kind, status, workspace, decision_scope)
    if not groups:
        return [], "none"
    like_used = any(len(m) < TRIGRAM_MIN for group in groups for m in group)
    if not like_used:
        mode = "fts"
        where.append("xfts MATCH ?")
        params.append(_fts_expression(groups))
        sql = (
            "SELECT d.* FROM xfts JOIN xdocs d ON d.id = xfts.rowid WHERE "
            + " AND ".join(where)
            + " ORDER BY bm25(xfts, 4.0, 2.0, 1.0), d.id"
        )
    else:
        mode = "like"
        for group in groups:
            long = [m for m in group if len(m) >= TRIGRAM_MIN]
            short = [m for m in group if len(m) < TRIGRAM_MIN]
            alts, extra = [], []
            if long:
                alts.append("d.id IN (SELECT rowid FROM xfts WHERE xfts MATCH ?)")
                extra.append(" OR ".join(_quoted(m) for m in long))
            for member in short:
                alts.append("(d.body LIKE ? ESCAPE '\\' OR d.title LIKE ? ESCAPE '\\')")
                extra += [_like(member)] * 2
            where.append("(" + " OR ".join(alts) + ")")
            params += extra
        sql = (
            "SELECT d.* FROM xdocs d WHERE "
            + " AND ".join(where)
            + " ORDER BY d.ns, d.ref, d.id"
        )
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as error:
        raise ResearchError(
            "USAGE_BAD_QUERY", f"search failed: {error}", exit_code=2
        ) from None
    best: dict[tuple[str, str], dict] = {}
    for row in rows:
        key = (row["ns"], row["ref"])
        if key in best:
            best[key]["moreSections"] += 1
            continue
        best[key] = {**dict(row), "moreSections": 0}
    return list(best.values())[:limit], mode


def first_match(text: str, start: int, terms: list[str]) -> tuple[int, str]:
    lowered = [t.casefold() for t in terms]
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if any(t in line.casefold() for t in lowered):
            return start + index, line.strip()
    return start, next((row.strip() for row in lines if row.strip()), "")


def _xhit(row: dict, terms: list[str]) -> dict:
    line, text = first_match(row["body"], row["line_start"], terms)
    snippet = ref_text.one_line(text, SNIPPET_LIMIT)
    section = f"#{row['section']}" if row["section"] else ""
    return {
        "ns": row["ns"], "ref": row["ref"], "kind": row["kind"],
        "status": row["status"], "title": row["title"], "section": row["section"],
        "lineStart": row["line_start"], "lineEnd": row["line_end"],
        "path": row["source"], "line": line, "moreSections": row["moreSections"],
        "snippet": f"{row['ref']}{section}:{line}: {snippet}",
    }  # fmt: skip


# ---- fusion ------------------------------------------------------------------------


def rrf(legs: list[tuple[str, list[tuple]]], k: int = RRF_K) -> list[tuple]:
    """Reciprocal rank fusion: [(key, score, [leg names])], best first.

    `legs` are `(name, keys in rank order)`; a key's score is the sum of
    `1 / (k + rank)` over the legs that ranked it (rank starts at 1).
    """
    scores: dict[tuple, float] = {}
    seen_in: dict[tuple, list[str]] = {}
    for name, keys in legs:
        for rank, key in enumerate(keys, 1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            seen_in.setdefault(key, []).append(name)
    return [
        (key, round(score, 6), seen_in[key])
        for key, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def scope_legs(scope: str, ns: list[str] | None) -> tuple[bool, list[str] | None]:
    """(use the vault leg, xsearch namespaces or None for all) of a scope."""
    use_vault, spaces = {
        "all": (True, None),
        "research": (True, ["legacy-decision", "todo"]),
        "methodology": (False, [n for n in METHODOLOGY_NS if n in ALL_NS]),
        "runs": (False, list(WORKSPACE_NS)),
    }[scope]
    if ns:
        wanted = [n for n in ns if n in ALL_NS]
        vault_ns = {"plan", "result", "evidence", "note", "legacy-decision"}
        use_vault = use_vault and bool(vault_ns & set(wanted))
        spaces = [n for n in wanted if spaces is None or n in spaces]
    return use_vault, spaces


def _vault_key(hit: dict, view) -> tuple[str, str]:
    kind = view.profile.legacy_type_map.get(hit["type"] or "", hit["type"])
    if hit.get("path") == hit.get("entityId") and hit["type"] == "decision":
        return "legacy-decision", hit["entityId"]
    if kind == "plan" and hit["entityId"]:
        return "plan", hit["entityId"]
    if kind == "result" and hit["entityId"]:
        return "result", hit["entityId"]
    if kind == "evidence":
        return "evidence", hit["stem"]
    return "note", hit["stem"]


# Namespaces named by a note's stem: two notes can share one, so a hit there is
# told apart by its path as well.
_STEM_NS = ("note", "evidence")


def _hit_key(ns: str, ref: str, path: str | None) -> tuple:
    return (ns, ref, path) if ns in _STEM_NS else (ns, ref)


def _link_target_folds(view, raw: str) -> set[str]:
    """Folded target stems/aliases that point to the note named by `raw`."""
    from expnote.research.textkit import fold, link_stem, link_target

    name = link_stem(link_target(raw))
    wanted = {fold(name)}
    file_ids = [
        r[0]
        for r in view.conn.execute(
            "SELECT file_id FROM notes WHERE cstem = ?", (fold(name),)
        )
    ]
    if file_ids:
        marks = ",".join("?" * len(file_ids))
        for (alias_cstem,) in view.conn.execute(
            f"SELECT alias_cstem FROM aliases WHERE file_id IN ({marks})", file_ids
        ):
            wanted.add(alias_cstem)
    return wanted


def _split_vault_hits(
    view, text: str, filters, accept, decision_scope: str
) -> list[dict]:
    """Search split-layout effective notes (`view.snapshot`) so search and read
    agree on archived revisions, workflow status and managed sections."""
    from expnote.research.entities import truncate
    from expnote.research.search import SNIPPET_LIMIT, _decision_hits
    from expnote.research.textkit import fold, link_stem

    raw_terms = text.split()
    terms = [t.casefold() for t in raw_terms if t]
    if not terms:
        return []
    indexed = {
        r["rel"]: r
        for r in view.conn.execute(
            "SELECT f.rel, n.entity_id, n.plan_id "
            "FROM notes n JOIN files f ON f.id = n.file_id "
            "WHERE f.is_conflict = 0"
        )
    }
    link_filter = filters.backlinks_of or filters.linked_to
    wanted_links = _link_target_folds(view, link_filter) if link_filter else None
    out: list[dict] = []
    for note in view.snapshot.notes:
        raw_type = note.type
        if (
            view.snapshot.separated_decisions
            and (raw_type or "") == "engineering-decision-log"
        ):
            continue
        kind = view.profile.legacy_type_map.get(raw_type or "", raw_type)
        if filters.note_type and filters.note_type not in (raw_type, kind):
            continue
        rel = view.vault_rel(note)
        idx_row = indexed.get(rel)
        raw_eid = note.get("id") or note.get("plan_id") or note.get("decision_id")
        entity_id = (
            idx_row["entity_id"]
            if idx_row is not None
            else (raw_eid if isinstance(raw_eid, str) else None)
        )
        raw_pid = note.get("plan")
        plan_id = (
            idx_row["plan_id"]
            if idx_row is not None
            else (raw_pid if isinstance(raw_pid, str) else None)
        )
        if filters.plan and filters.plan not in (plan_id, entity_id):
            continue
        raw_status = note.get("status")
        status = raw_status if isinstance(raw_status, str) else None
        if filters.status and status != filters.status:
            continue
        if wanted_links is not None:
            fm_len = len(note.text) - len(note.body)
            note_links = extract_links(note.text, fm_len)
            if not any(fold(link_stem(r.target)) in wanted_links for r in note_links):
                continue
        haystack = f"{note.stem}\n{note.text}".casefold()
        if not all(term in haystack for term in terms):
            continue
        lines = note.text.splitlines()
        line_no = 1
        snippet_line = ""
        for idx, line in enumerate(lines, 1):
            lower = line.casefold()
            if any(term in lower for term in terms):
                line_no = idx
                snippet_line = line.strip()
                break
        hit = {
            "path": rel,
            "stem": note.stem,
            "type": raw_type,
            "entityId": entity_id,
            "status": status,
            "line": line_no,
            "snippet": f"{rel}:{line_no}: {truncate(snippet_line, SNIPPET_LIMIT)}",
        }
        key = _vault_key(hit, view)
        hit = {**hit, "ns": key[0], "ref": key[1]}
        if accept(hit):
            out.append(hit)
    for dhit in _decision_hits(view, raw_terms, filters, decision_scope):
        key = _vault_key(dhit, view)
        dhit = {**dhit, "ns": key[0], "ref": key[1]}
        if accept(dhit):
            out.append(dhit)
    return out


def _vault_leg(
    view, query, filters, variants, accept, decision_scope: str
) -> tuple[list[dict], str]:
    """Vault hits of every query variant that `accept` lets through.

    The namespace and kind filter run before the depth cut, so a valid match is
    never pushed out by hits the filter would have dropped. In split layout,
    effective snapshot notes are searched directly so raw index bodies never
    diverge from `read` (even with --linked-to, --backlinks-of or --all-vault).
    """
    from expnote.research.search import search_notes

    out, seen, mode = [], set(), "none"
    is_split = view.context.entry.layout == "split" and not filters.images
    project_rels = (
        {view.vault_rel(n) for n in view.snapshot.notes} if is_split else set()
    )
    prefix = rel_prefix(view.context) if is_split else ""
    for text in variants:
        if is_split:
            mode = "like" if mode == "none" else mode
            candidates = _split_vault_hits(view, text, filters, accept, decision_scope)
            for hit in candidates:
                full = _hit_key(hit["ns"], hit["ref"], hit["path"])
                if full in seen:
                    continue
                seen.add(full)
                out.append(hit)
            if not filters.whole_vault:
                continue
            found = search_notes(view, text, filters, limit=None, cursor=None)
            for hit in found["hits"]:
                path = hit.get("path") or ""
                if path in project_rels or (prefix and path.startswith(prefix)):
                    continue
                if path == hit.get("entityId") and hit.get("type") == "decision":
                    continue
                key = _vault_key(hit, view)
                full = _hit_key(*key, path)
                hit = {**hit, "ns": key[0], "ref": key[1]}
                if full in seen or not accept(hit):
                    continue
                seen.add(full)
                out.append(hit)
            continue
        found = search_notes(view, text, filters, limit=None, cursor=None)
        mode = found["matchMode"] if mode == "none" else mode
        for hit in found["hits"]:
            key = _vault_key(hit, view)
            full = _hit_key(*key, hit["path"])
            hit = {**hit, "ns": key[0], "ref": key[1]}
            if full in seen or not accept(hit):
                continue
            seen.add(full)
            out.append(hit)
    return out[:LEG_DEPTH], mode


def _query_variants(groups: list[list[str]], cap: int = 8) -> list[str]:
    """The query as typed, then one with each glossary alternative swapped in."""
    base = [group[0] for group in groups]
    variants = [" ".join(base)]
    for index, group in enumerate(groups):
        for member in group[1:]:
            alt = list(base)
            alt[index] = member
            variants.append(" ".join(alt))
    return variants[:cap]


@dataclasses.dataclass
class UnifiedOptions:
    scope: str = "all"
    ns: list[str] | None = None
    kind: str | None = None
    status: str | None = None
    workspace: str | None = None
    expand: bool = True
    mode: str = "auto"
    refresh: bool = True


def unified_search(view, query: str, filters, options: UnifiedOptions) -> dict:
    """`{matchMode, mode, scope, hits, _total, _meta}` over the fused legs."""
    from expnote.research.decision_store import validate_scope

    terms = query.split()
    if not terms:
        raise ResearchError(
            "USAGE_EMPTY_SEARCH", "give a query for a unified search", exit_code=2
        )
    decision_scope = validate_scope(
        filters.decision_scope, view.snapshot.separated_decisions
    )
    use_vault, spaces = scope_legs(options.scope, options.ns)
    if options.workspace:
        # A workspace names runs, docs, benchmarks and collections only.
        use_vault = False
        pool = ALL_NS if spaces is None else spaces
        spaces = [n for n in pool if n in WORKSPACE_NS]
    vault_only = bool(
        filters.note_type
        or filters.plan
        or filters.linked_to
        or filters.backlinks_of
        or filters.images
        or filters.whole_vault
    )
    warnings: list[dict] = []
    if vault_only:
        if options.workspace:
            use_vault, spaces = False, []
            warnings.append(
                {
                    "code": "SEARCH_VAULT_FILTERS",
                    "message": "--workspace cannot be combined with vault-only filters "
                    "(--type/--plan/--linked-to/--backlinks-of/--images/--all-vault)",
                }
            )
        else:
            use_vault, spaces = True, []
            warnings.append(
                {
                    "code": "SEARCH_VAULT_FILTERS",
                    "message": (
                        "--type/--plan/--linked-to/--backlinks-of/"
                        "--images/--all-vault search the vault only"
                    ),
                }
            )
    lexical = options.mode != "semantic"
    prepared = None
    if options.mode != "lexical":
        prepared = _semantic_prepare(view, options.mode, filters, warnings)
    state = XState(None, False)
    groups: list[list[str]] = [[t] for t in terms]
    expanded: list[dict] = []
    xhits: list[dict] = []
    x_mode = "none"
    if spaces != []:
        state = ensure_xsearch(view, refresh=options.refresh)
        warnings += state.warnings
        if state.path is None:
            warnings.append(
                {"code": "XSEARCH_MISSING",
                 "message": "the cross-store index is not built; drop --no-refresh"}
            )  # fmt: skip
        elif lexical:
            conn = open_reader(state.path)
            try:
                groups, expanded = expand_terms(conn, terms, expand=options.expand)
                xhits, x_mode = search_xsearch(
                    conn, groups, ns=spaces, kind=options.kind,
                    status=options.status, workspace=options.workspace,
                    decision_scope=decision_scope,
                )  # fmt: skip
            finally:
                conn.close()
    vault_hits: list[dict] = []
    v_mode = "none"
    if use_vault and options.status:
        filters.status = options.status
    if use_vault and lexical:
        vault_hits, v_mode = _vault_leg(
            view, query, filters, _query_variants(groups),
            lambda h: (not options.ns or h["ns"] in options.ns)
            and (not options.kind or h["type"] == options.kind),
            decision_scope,
        )  # fmt: skip
    by_key: dict[tuple, dict] = {}
    legs: list[tuple[str, list[tuple]]] = []
    vault_keys = []
    for hit in vault_hits:
        key = _hit_key(hit["ns"], hit["ref"], hit["path"])
        vault_keys.append(key)
        by_key[key] = {
            "ns": hit["ns"], "ref": hit["ref"], "kind": hit["type"],
            "status": hit["status"], "title": hit["stem"], "section": "",
            "lineStart": hit["line"], "lineEnd": hit["line"], "path": hit["path"],
            "line": hit["line"], "moreSections": 0, "snippet": hit["snippet"],
            "stem": hit["stem"], "type": hit["type"], "entityId": hit["entityId"],
        }  # fmt: skip
    x_keys = []
    flat = [member for group in groups for member in group]
    for row in xhits:
        key = _hit_key(row["ns"], row["ref"], row["source"])
        x_keys.append(key)
        hit = _xhit(row, flat)
        by_key.setdefault(key, {**hit, "stem": hit["ref"], "type": hit["kind"],
                                "entityId": hit["ref"]})  # fmt: skip
    if use_vault and lexical:
        legs.append(("vault", vault_keys))
    if spaces != [] and lexical:
        legs.append(("xsearch", x_keys))
    semantic_meta = None
    if prepared is not None:
        sem_keys = _semantic_keys(
            view, prepared, query, filters, options, decision_scope=decision_scope,
            use_vault=use_vault, spaces=spaces, xpath=state.path, terms=flat,
            by_key=by_key, warnings=warnings,
        )  # fmt: skip
        if sem_keys is not None:
            legs.append(("semantic", sem_keys))
            from expnote.research import semantic

            semantic_meta = semantic.semantic_meta(prepared)
    fused = rrf(legs)
    hits = []
    for key, score, names in fused:
        hits.append({**by_key[key], "score": score, "legs": names})
    used = {name for name, _ in legs}
    if semantic_meta is None and (
        options.mode in ("semantic", "hybrid") or prepared is not None
    ):
        semantic_meta = {"used": False}
    meta = {
        "legs": [name for name, _ in legs],
        "expanded": expanded,
        "xsearch": state.meta(),
    }
    if semantic_meta is not None:
        meta["semantic"] = semantic_meta
    return {
        "matchMode": (
            "semantic"
            if used == {"semantic"}
            else v_mode if v_mode != "none" else x_mode
        ),
        "mode": ("hybrid" if len(used) > 1 else "semantic")
        if "semantic" in used
        else "lexical",
        "scope": options.scope,
        "hits": hits,
        "_meta": meta,
        "_warnings": warnings,
    }


def _semantic_prepare(view, mode: str, filters, warnings: list[dict]):
    """The semantic leg's config and index, or None when the leg is not used.

    `auto` is quiet when semantic search is off or not built; `hybrid` falls
    back to the lexical legs with a warning; `semantic` raises. A corrupt
    `semantic.toml` stops `hybrid` and `semantic` and is only a warning in
    `auto`, which every plain search runs.
    """
    from expnote.research import semantic

    if filters.images or filters.whole_vault:
        if mode == "semantic":
            raise ResearchError(
                "USAGE_BAD_OPTION",
                "--mode semantic cannot be combined with --images/--all-vault "
                "(the semantic index covers the project, not image names)",
                exit_code=2,
            )
        if mode == "hybrid":
            warnings.append(
                {"code": "SEMANTIC_UNAVAILABLE",
                 "message": "--images/--all-vault search lexically only"}
            )  # fmt: skip
        return None
    try:
        return semantic.prepare(view.project_id, mode)
    except ResearchError as error:
        if mode == "semantic" or (error.code == "CONFIG_INVALID" and mode != "auto"):
            raise
        warnings.append({"code": error.code, "message": _with_hint(error)})
        return None


def _with_hint(error: ResearchError) -> str:
    hint = f" (try: {error.remediation})" if error.remediation else ""
    return error.message + hint


def _semantic_keys(
    view, prepared, query, filters, options, *, decision_scope, use_vault, spaces,
    xpath, terms, by_key, warnings,
) -> list[tuple] | None:  # fmt: skip
    """The semantic leg's keys (hits are added to `by_key` unless a lexical leg
    already holds them); None after a provider failure the mode tolerates."""
    from expnote.research import semantic

    try:
        found = semantic.semantic_leg(
            prepared, view, query, filters, options, decision_scope=decision_scope,
            use_vault=use_vault, spaces=spaces, xpath=xpath, terms=terms,
        )  # fmt: skip
    except ResearchError as error:
        if options.mode == "semantic":
            raise
        warnings.append({"code": error.code, "message": _with_hint(error)})
        return None
    keys = []
    for hit in found:
        key = hit.pop("_key")
        keys.append(key)
        by_key.setdefault(key, hit)
    return keys


# ---- link graph queries -------------------------------------------------------------

LINK_FIELDS = (
    "src_ns", "src_ref", "src_ver", "src_line", "raw", "kind", "rel", "dst_ns",
    "dst_ref", "dst_section", "label", "resolution", "src_path",
)  # fmt: skip


def link_row(row) -> dict:
    return {
        "srcNs": row["src_ns"], "srcRef": row["src_ref"], "srcVer": row["src_ver"],
        "srcLine": row["src_line"], "raw": row["raw"], "kind": row["kind"],
        "rel": row["rel"], "dstNs": row["dst_ns"], "dstRef": row["dst_ref"],
        "dstSection": row["dst_section"], "label": row["label"],
        "resolution": row["resolution"], "srcPath": row["src_path"],
    }  # fmt: skip


_ORDER = " ORDER BY src_ns, src_ref, src_line, id"


def _rel_clause(rel: str) -> str:
    return {
        "all": "1",
        "mentions": "kind IN ('link', 'embed', 'bare')",
        "typed": "kind = 'typed'",
    }[rel]


def links_from(
    conn, src: tuple[str, str] | None, *, broken: bool = False
) -> list[dict]:
    where, params = ["1"], []
    if src is not None:
        where.append("src_ns = ? AND src_ref = ?")
        params += list(src)
    if broken:
        where.append("resolution IN ('missing', 'ambiguous')")
    rows = conn.execute(
        f"SELECT * FROM xlinks WHERE {' AND '.join(where)}{_ORDER}", params
    ).fetchall()
    return [link_row(r) for r in rows]


def backlinks_to(
    conn, dst: tuple[str, str], *, rel: str = "all", depth: int = 1,
    ns: list[str] | None = None,
) -> list[dict]:  # fmt: skip
    """Links that point at `dst`; depth 2 adds the links to each of their sources."""
    out: list[dict] = []
    frontier, seen = [dst], {dst}
    for level in range(1, depth + 1):
        following = []
        for target in frontier:
            rows = conn.execute(
                f"SELECT * FROM xlinks WHERE dst_ns = ? AND dst_ref = ? "
                f"AND {_rel_clause(rel)}{_ORDER}",
                target,
            ).fetchall()
            for row in rows:
                item = {**link_row(row), "depth": level, "via": list(target)}
                if not ns or row["src_ns"] in ns:
                    out.append(item)
                source = (row["src_ns"], row["src_ref"])
                if source not in seen:
                    seen.add(source)
                    following.append(source)
        frontier = following
    return out

"""One resolver for every reference an agent or a note can write.

`resolve_ref(view, token)` maps a token such as a plan id, `DSN-0001`,
`DOC-0042#sec`, `DOC-0042/ANN-1`, `TERM-0002`, a run id, `ws:doc_id` or a note
stem to exactly one thing, or says why it cannot. IDs come first (methodology
records and documents, legacy decisions, plan/result ids, workspace runs, docs,
benchmarks and collections); note stems and aliases from `index.sqlite` are the
fallback. The answer carries a `resolution` (`ok`, `alias`, `missing`,
`ambiguous`), never silently picks one of several candidates, and reports the
live title and status plus the canonical Web UI `href`.

Everything is read only: the methodology store is opened through the CLI's
read-only preview copy and workspaces through `connect_readonly`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import re
import sqlite3
from urllib.parse import quote

from expnote.research import doc_ids
from expnote.research.errors import ResearchError
from expnote.research.methodology_names import AGREEMENT_PREFIX, KINDS
from expnote.research.plan_ids import evidence_name, note_of_id
from expnote.research.textkit import fold, link_stem, parse_link

# Namespaces whose ids repeat across workspaces: their refs carry `ws:`.
WORKSPACE_NS = ("run", "wsdoc", "benchmark", "collection")
METHODOLOGY_NS = (
    "ruling", "decision", "question", "finding", "risk", "agreement", "term",
    "annotation", "doc", "brief", "batch", "topic", "archive",
)  # fmt: skip
RESEARCH_NS = ("plan", "result", "evidence", "note", "legacy-decision")
ALL_NS = (*RESEARCH_NS, *METHODOLOGY_NS, *WORKSPACE_NS, "todo")
# Namespaces `expnote search` can return: each resolves here, is indexed by
# xsearch (or the vault leg) and reads through `expnote read`. The rest of
# `METHODOLOGY_NS` (brief, batch, topic, archive) resolve and read but are not
# indexed, so they are not offered as search namespaces.
SEARCH_NS = tuple(
    n for n in ALL_NS if n not in ("brief", "batch", "topic", "archive")
)
RESOLUTIONS = ("ok", "alias", "missing", "ambiguous")
# What `![[target]]` can show as text: documents and notes. Runs, benchmarks,
# collections and the composed record views stay link chips.
EMBED_NS = ("doc", "wsdoc", "note", "plan", "result", "evidence")

_KIND_NS = {
    "ruling": "ruling", "decision": "decision", "question": "question",
    "finding": "finding", "risk": "risk", "document": "doc",
    "annotation": "annotation", "topic": "topic", "archive": "archive",
    "plan": "plan", "agreement": "agreement", "term": "term", "brief": "brief",
    "batch": "batch",
}  # fmt: skip
# Prefix of a methodology id -> kind (from `methodology_names.KINDS`).
_PREFIX_KIND = {k.prefix: k.kind for k in KINDS if k.prefix and k.kind != "document"}
_PREFIX_KIND |= {AGREEMENT_PREFIX: "agreement", "TERM-": "term", "BR-": "brief"}
_PREFIX_KIND |= {"BAT-": "batch"}
_METHOD_ID = re.compile(
    "(?:" + "|".join(re.escape(p) for p in sorted(_PREFIX_KIND)) + r")\d+", re.I
)
_DOC_ID = re.compile(r"(DOC-\d{1,6}(?:-S\d{1,6})*)(?:/S(\d{1,6}))?", re.I)
_SCOPED_METHODOLOGY = re.compile(r"(?:DOC-\d+(?:/S\d+)?|[^/]+/ANN-\d+|ANN-\d+)", re.I)
_ID_SHAPE = re.compile(r"[\w.~:-]{1,80}")


@dataclasses.dataclass
class ResolvedRef:
    token: str
    ns: str | None
    ref: str | None
    resolution: str
    kind: str | None = None
    title: str | None = None
    status: str | None = None
    href: str | None = None
    section: str = ""
    workspace: str | None = None
    source: str | None = None  # vault-relative path of a note
    candidates: list[dict] = dataclasses.field(default_factory=list)
    reason: str | None = None

    @property
    def found(self) -> bool:
        return self.resolution in ("ok", "alias")

    @property
    def key(self) -> tuple[str | None, str | None]:
        """(ns, ref) as xsearch stores it: workspace things are `ws:id`."""
        if self.ns in WORKSPACE_NS and self.workspace:
            return self.ns, f"{self.workspace}:{self.ref}"
        return self.ns, self.ref

    def to_dict(self) -> dict:
        data = dataclasses.asdict(self)
        data["key"] = list(self.key)
        return data


def bare_record(found: ResolvedRef | dict) -> bool:
    """True when a bare id (`DSN-0033`) names one live record: found by id (never
    by title or alias), with a page to open, and not a plain note. The page
    links such an id and `expnote backlinks` lists it; both ask this. `found` is
    a `ResolvedRef` or its dict (what a renderer's `typed_refs` returns)."""
    if not isinstance(found, dict):
        found = dataclasses.asdict(found)
    return (
        found.get("resolution") == "ok"
        and bool(found.get("href"))
        and found.get("ns") != "note"
    )


def missing(token: str, reason: str | None = None) -> ResolvedRef:
    return ResolvedRef(token, None, None, "missing", reason=reason)


def page(project_id: str, *parts: str) -> str:
    tail = "".join("/" + quote(p, safe="") for p in parts)
    return f"#/p/{quote(project_id, safe='')}{tail}"


def workspace_href(
    workspace: str, kind: str, ident: str, current: str | None = None
) -> str | None:
    """The Web UI route of a workspace item, or None when the UI has none.

    The shell never takes a workspace name: the server's own workspace is the
    plain route and every other linked workspace is addressed by its hashed
    key (`app_shell.workspace_key`). Only runs and docs open in a linked
    workspace; its benchmarks and collections have no route there.
    """
    from expnote.research.app_shell import workspace_key

    tail = f"{kind}/{quote(ident, safe='')}"
    if current is not None and workspace == current:
        return f"/#/{tail}"
    if kind not in ("run", "doc"):
        return None
    return f"/#/w/{workspace_key(workspace)}/{tail}"


def refuse_pending_recovery(project_id: str) -> None:
    """Raise when an interrupted two-store commit waits for recovery.

    Opening any project store would restore or delete those recovery files, so
    every read-only command checks first and leaves them untouched.
    """
    from expnote.research.annotation_store import (
        TWO_STORE_BACKUP,
        TWO_STORE_MARKER,
        _active_two_store_dirs,
        store_path,
    )

    state_dir = store_path(project_id).parent
    if state_dir.resolve() in _active_two_store_dirs():
        return  # this very thread is committing the two stores: nothing is pending
    pending = [
        n for n in (TWO_STORE_MARKER, TWO_STORE_BACKUP) if (state_dir / n).exists()
    ]
    if pending:
        raise ResearchError(
            "STORE_RECOVERY_PENDING",
            "an interrupted two-store commit waits for recovery "
            f"({', '.join(pending)}); this read-only command leaves it untouched",
            exit_code=5,
            remediation="finish the recovery by opening the project store for a "
            "write (a methodology --apply command), then read again",
        )


def require_linked_workspace(view, name: str) -> str:
    """`name` when this project links that workspace, else a structured error.

    `--workspace` never names a path or a workspace belonging only to another
    project sharing the same vault.
    """
    if name not in view.context.entry.workspaces:
        raise ResearchError(
            "WORKSPACE_NOT_LINKED",
            f"workspace {name!r} is not linked to project {view.project_id}",
            exit_code=2,
            remediation="use a workspace listed by `expnote project show`",
        )
    return name


def benchmark_extra(conn, ident: str) -> str:
    """The tasks and algorithms a benchmark lists (one Markdown bullet each)."""

    def titles(table: str) -> list[str]:
        try:
            return [
                r[0]
                for r in conn.execute(
                    f"SELECT title FROM {table} WHERE benchmark_id = ? "
                    "AND deleted_at IS NULL ORDER BY position, title",
                    (ident,),
                )
            ]
        except sqlite3.Error:
            return []

    return "\n".join(
        [
            *(f"- task: {t}" for t in titles("benchmark_tasks")),
            *(f"- algorithm: {a}" for a in titles("benchmark_algos")),
        ]
    )


class RefResolver:
    """Resolves tokens for one project view; opens the stores once, lazily."""

    def __init__(
        self,
        view,
        *,
        store=None,
        workspaces: list[str] | None = None,
        current_workspace: str | None = None,
        snapshot=None,
    ):
        self.view = view
        self.current_workspace = current_workspace
        self._snapshot = snapshot
        self._store_error: ResearchError | None = None
        self._todos: dict[str, dict] | None = None
        self._store = store
        self._store_tried = store is not None
        self._names = workspaces
        self._conns: dict[str, sqlite3.Connection] | None = None
        self._stack = contextlib.ExitStack()
        self._cache: dict[str, ResolvedRef] = {}
        self.problems: list[str] = []

    # ---- lifecycle -----------------------------------------------------------

    def close(self) -> None:
        self._stack.close()
        self._conns = None

    def __enter__(self) -> RefResolver:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def store(self):
        """The read-only methodology store (None when the project has none)."""
        if self._store_error is not None:
            raise self._store_error
        if not self._store_tried:
            self._store_tried = True
            from expnote.research.annotation_store import store_path

            if store_path(self.view.project_id).is_file():
                from expnote.research.methodology_cli import _readonly_preview_store

                try:
                    self._store = self._stack.enter_context(
                        _readonly_preview_store(self.view.project_id)
                    )
                except ResearchError as error:
                    if error.code == "STORE_RECOVERY_PENDING":
                        self._store_error = error
                        raise
                    self.problems.append(f"methodology store: {error}")
                except (sqlite3.Error, OSError) as error:
                    self.problems.append(f"methodology store: {error}")
        return self._store

    @property
    def workspace_names(self) -> list[str]:
        linked = list(dict.fromkeys(self.view.context.entry.workspaces))
        if self._names is None:
            self._names = linked
        else:
            allowed = set(linked)
            self._names = [w for w in dict.fromkeys(self._names) if w in allowed]
        return self._names

    def connections(self) -> dict[str, sqlite3.Connection]:
        if self._conns is None:
            from expnote.research.runs import never_migrate, workspace_connections

            with never_migrate():  # a read never upgrades a legacy workspace
                opened, problems = self._stack.enter_context(
                    workspace_connections(self.workspace_names)
                )
            self._conns = opened
            self.problems += [f"workspace {w}: {why}" for w, why in problems.items()]
        return self._conns

    # ---- resolution ----------------------------------------------------------

    def resolve(self, token: str) -> ResolvedRef:
        parsed = parse_link(token)
        target = parsed.target
        if target in self._cache:
            found = self._cache[target]
        else:
            found = self._resolve_target(token, target)
            self._cache[target] = found
        return dataclasses.replace(found, token=token, section=parsed.section)

    def _resolve_target(self, token: str, target: str) -> ResolvedRef:
        if not target:
            return missing(token, "empty reference")
        for step in (
            self._methodology,
            self._legacy_decision,
            self._todo,
            self._vault_id,
            self._plan_page,
            self._workspace,
            self._vault_name,
            self._workspace_title,
        ):
            found = step(token, target)
            if found is not None:
                return found
        return missing(token)

    # -- methodology ids, documents, annotations -------------------------------

    def _methodology(self, token: str, target: str) -> ResolvedRef | None:
        doc = _DOC_ID.fullmatch(target)
        annotation = self._annotation_shaped(target)
        if not (doc or annotation or _METHOD_ID.fullmatch(target)):
            if _SCOPED_METHODOLOGY.fullmatch(target):
                return missing(token, "invalid methodology address")
            return None
        store = self.store
        if store is None:
            return missing(token, "no methodology store")
        try:
            if annotation:
                return self._annotation(token, target, store)
            if doc:
                return self._document(token, doc, store)
            return self._record(token, target.upper(), store)
        except sqlite3.Error as error:
            return missing(token, f"methodology store unreadable: {error}")
        except (OverflowError, ValueError):
            return missing(token, "the id is out of range")

    @staticmethod
    def _annotation_shaped(target: str) -> bool:
        from expnote.research.annotation_address import parse_address

        if "ANN-" not in target.upper():
            return False
        try:
            parse_address(target)
        except (ResearchError, ValueError, OverflowError):
            return False
        return True

    def _annotation(self, token, target, store) -> ResolvedRef:
        from expnote.research.annotation_address import (
            render_address,
            resolve_annotation,
        )

        try:
            row = resolve_annotation(store, target, published=True)
        except ResearchError as error:
            return missing(token, error.code)
        address = render_address(row["scope_kind"], row["scope_id"], row["local_no"])
        replies = (row["body"] or "").strip()
        from expnote.research.ref_text import one_line

        return ResolvedRef(
            token, "annotation", address,
            "ok" if address.casefold() == target.casefold() else "alias",
            kind=row["kind"], title=one_line(replies), status=row["status"],
            href=self._doc_href(row["doc_id"], row["topic_id"], address),
        )  # fmt: skip

    def _doc_href(self, doc_id, topic_id, address) -> str:
        pid = self.view.project_id
        if doc_id:
            # An Overview annotation opens on the page of its (carried) note.
            own = None if topic_id else self._carried_href(doc_id)
            return (
                (own or page(pid, "methodology", "doc", doc_id))
                + "?ann="
                + quote(address, safe="")
            )
        return page(pid, "methodology", "topic", topic_id or "")

    def _carried_href(self, doc_id: str) -> str | None:
        row = self.view.conn.execute(
            "SELECT f.rel, f.logical_rel, n.stem, n.type, n.entity_id, n.status, "
            "n.title "
            "FROM files f JOIN notes n ON n.file_id = f.id "
            "WHERE f.doc_id = ? AND f.is_conflict = 0 AND f.project_id = ?",
            (doc_id, self.view.project_id),
        ).fetchone()
        if row is None:
            return None
        return self.note_ref(row, "", "ok").href

    def _document(self, token, match, store) -> ResolvedRef:
        asked = doc_ids.normalise(match.group(1))
        doc_id = doc_ids.current_id(store.conn, asked)
        via = "ok" if doc_id == asked else "alias"
        row = store.conn.execute(
            "SELECT * FROM discussion_docs WHERE doc_id=?", (doc_id,)
        ).fetchone()
        if row is None:
            return missing(token, "no such document")
        from expnote.research import doc_supplements

        pid = self.view.project_id
        if match.group(2) is None:
            href = page(pid, "methodology", "doc", doc_id)
            if row["topic_id"] is None and row["carrier"] == "sqlite":
                # A SQLite-carried Overview document opens on the page of the
                # note it is: the route follows its note type (an exec-plan or an
                # appendix has no plan/ev page of its own), not its coarse kind.
                href = self._carried_href(doc_id) or href
            return ResolvedRef(
                token, "doc", doc_id, via,
                kind=doc_supplements.shown_kind(row, doc_supplements.owned_ids(store)),
                title=row["title"],
                status=None, href=href, source=row["file_key"],
            )  # fmt: skip
        slot = f"S{int(match.group(2)):02d}"
        ref = f"{doc_id}/{slot}"
        try:
            child_id, version = doc_supplements.resolve(store, ref)
        except ResearchError:
            return missing(token, "no such supplement")
        child = store.conn.execute(
            "SELECT * FROM discussion_docs WHERE doc_id=?", (child_id,)
        ).fetchone()
        return ResolvedRef(
            token, "doc", ref, via, kind="supplement",
            title=child["title"] if child else None, status=None,
            href=page(pid, "methodology", "doc", child_id) + f"?v={version}",
            source=child["file_key"] if child else None,
        )  # fmt: skip

    def _record(self, token, ident, store) -> ResolvedRef:
        from expnote.research import methodology_store as ms

        try:
            found = ms.resolve_id(store, ident)
        except ResearchError as error:
            return missing(token, error.code)
        ns = _KIND_NS.get(found["kind"], found["kind"])
        title, status, kind = self._record_info(store, found)
        via = found["via"]
        return ResolvedRef(
            token, ns, found["id"],
            "ok" if via in ("record", "table") and found["id"] == ident else "alias",
            kind=kind, title=title, status=status,
            href=page(self.view.project_id, "m", found["id"]),
        )  # fmt: skip

    @staticmethod
    def _record_info(store, found) -> tuple[str | None, str | None, str | None]:
        from expnote.research.ref_text import one_line

        kind, ident = found["kind"], found["id"]
        sql = {
            "ruling": ("SELECT title, state, set_key FROM rulings WHERE rec_id=?"),
            "decision": (
                "SELECT title, status, '' FROM method_decisions WHERE rec_id=?"
            ),
            "question": ("SELECT text, status, '' FROM questions WHERE rec_id=?"),
            "finding": ("SELECT statement, status, grade FROM findings WHERE rec_id=?"),
            "risk": ("SELECT statement, status, '' FROM risks WHERE rec_id=?"),
            "agreement": (
                "SELECT text, status, '' FROM working_agreements WHERE wa_id=?"
            ),
            "term": ("SELECT term, status, '' FROM glossary_terms WHERE id=?"),
            "brief": ("SELECT body, NULL, '' FROM discussion_briefs WHERE id=?"),
            "batch": (
                "SELECT batch_id, status, '' FROM review_batches WHERE batch_id=?"
            ),
            "topic": (
                "SELECT title, status, '' FROM discussion_topics WHERE topic_id=?"
            ),
        }.get(kind)
        row = store.conn.execute(sql, (ident,)).fetchone() if sql else None
        if row is None:
            return found.get("title"), None, kind
        title = (
            one_line(row[0])
            if kind in ("question", "finding", "risk", "agreement", "brief")
            else row[0]
        )
        return title, row[1], row[2] or kind

    # -- legacy decisions -------------------------------------------------------

    def _legacy_decision(self, token: str, target: str) -> ResolvedRef | None:
        snapshot = self._snapshot if self._snapshot is not None else self.view.snapshot
        try:
            if not snapshot.is_stored_decision(target):
                return None
            match = re.fullmatch(
                rf"{re.escape(self.view.profile.decision_id_prefix)}-(\d+)",
                target,
                re.I,
            )
            decision = snapshot.decisions[int(match.group(1))]
        except (ValueError, OverflowError):
            return missing(token, "the id is out of range")
        ident = decision.decision_id or target.upper()
        return ResolvedRef(
            token, "legacy-decision", ident, "ok", kind=decision.layer or "decision",
            title=decision.title or None, status=decision.status,
            href=page(self.view.project_id, "decision", ident),
        )  # fmt: skip

    # -- manual TODOs --------------------------------------------------------

    def todo_items(self) -> dict[str, dict]:
        """Open manual TODOs by folded id (the last of two equal ids wins)."""
        if self._todos is None:
            self._todos = {}
            from expnote.research.todos import manual_todos

            try:
                for item in manual_todos(self.view):
                    self._todos[item["id"].casefold()] = item
            except (ResearchError, sqlite3.Error, OSError) as error:
                self.problems.append(f"todos: {error}")
        return self._todos

    def _todo(self, token: str, target: str) -> ResolvedRef | None:
        if not _ID_SHAPE.fullmatch(target):
            return None
        item = self.todo_items().get(target.casefold())
        if item is None:
            return None
        from expnote.research.ref_text import one_line

        return ResolvedRef(
            token, "todo", item["id"], "ok", kind="manual",
            title=one_line(item["message"]), status=item["state"],
            href=page(self.view.project_id, "todos"),
        )  # fmt: skip

    # -- vault: ids first, names second ----------------------------------------

    def _note_rows(self, where: str, key: str):
        prefix = self.view.prefix + "/" if self.view.prefix else ""
        rows = self.view.conn.execute(
            "SELECT f.rel, f.logical_rel, n.stem, n.type, n.entity_id, n.status, "
            "n.title "
            "FROM notes n JOIN files f ON f.id = n.file_id "
            f"WHERE {where} AND f.is_conflict = 0 ORDER BY f.nrel",
            (key,),
        ).fetchall()
        inside = [r for r in rows if r["rel"].startswith(prefix)]
        return inside or rows

    def _vault_id(self, token: str, target: str) -> ResolvedRef | None:
        rows = self._note_rows("lower(n.entity_id) = ?", target.casefold())
        if len(rows) > 1 and (stored := self._plan_page(token, target)):
            return stored  # an archived draft may repeat the id; one page owns it
        return self._from_rows(token, target, rows, "ok") if rows else None

    def _plan_page(self, token: str, target: str) -> ResolvedRef | None:
        """A stored page by its plan-owned id or a replaced id."""
        note = note_of_id(self.view, target)
        if note is None:
            return None
        rows = self._note_rows("f.rel = ?", self.view.vault_rel(note))
        return self._from_rows(token, target, rows, "ok") if rows else None

    def _vault_name(self, token: str, target: str) -> ResolvedRef | None:
        key = fold(link_stem(target))
        rows = self._note_rows("n.cstem = ?", key)
        via = "ok"
        if not rows:
            prefix = self.view.prefix + "/" if self.view.prefix else ""
            found = self.view.conn.execute(
                "SELECT f.rel, f.logical_rel, n.stem, n.type, n.entity_id, "
                "n.status, n.title "
                "FROM notes n JOIN files f ON f.id = n.file_id "
                "JOIN aliases a ON a.file_id = n.file_id "
                "WHERE a.alias_cstem = ? AND f.is_conflict = 0 ORDER BY f.nrel",
                (key,),
            ).fetchall()
            rows = [r for r in found if r["rel"].startswith(prefix)] or found
            via = "alias"
        return self._from_rows(token, target, rows, via) if rows else None

    def effective_note(self, rel: str):
        """The note as the project view sees it (split layout: stored workflow
        state, archived revision and managed sections applied), else None."""
        if "workflow" not in self.view.cache:
            return None
        by_rel = self.view.cache.get("_effective_notes")
        if by_rel is None:
            by_rel = self.view.cache["_effective_notes"] = {
                self.view.vault_rel(n): n for n in self.view.snapshot.notes
            }
        return by_rel.get(rel)

    def note_ref(self, row, token: str, via: str) -> ResolvedRef:
        view, pid = self.view, self.view.project_id
        effective = self.effective_note(row["rel"])
        status = effective.get("status") if effective is not None else row["status"]
        kind = view.profile.legacy_type_map.get(row["type"] or "", row["type"])
        entity = row["entity_id"]
        if kind == "plan" and entity and self._listed_plan(row):
            ns, ref, href = "plan", entity, page(pid, "plan", entity)
        elif kind == "result" and entity:
            ns, ref, href = "result", entity, page(pid, "note", row["stem"])
        elif kind == "evidence":
            name = evidence_name(view, row["rel"], row["stem"])
            ns, ref, href = "evidence", row["stem"], page(pid, "ev", name)
        else:
            ns, ref, href = "note", row["stem"], page(pid, "note", row["stem"])
        return ResolvedRef(
            token, ns, ref, via, kind=kind, title=row["title"], status=status,
            href=href, source=row["rel"],
        )  # fmt: skip

    def _listed_plan(self, row) -> bool:
        # A migrated note keeps the folders it was read from: its archived
        # state follows its logical path, not the `@docs/` path it is listed at.
        where = row["logical_rel"] or row["rel"]
        archived = set(where.split("/")[:-1]) & self.view.profile.archive_dir_names
        regex = self.view.profile.plan_id_regex
        shaped = not regex or re.fullmatch(regex, row["entity_id"]) is not None
        return shaped and not archived

    def _from_rows(self, token, target, rows, via) -> ResolvedRef:
        refs = {}
        for row in rows:
            one = self.note_ref(row, token, via)
            refs.setdefault(one.source, one)
        if len(refs) == 1:
            return next(iter(refs.values()))
        return ResolvedRef(
            token, None, None, "ambiguous", reason=f"{len(refs)} notes match",
            candidates=[
                {"ns": r.ns, "ref": r.ref, "path": r.source, "title": r.title}
                for r in refs.values()
            ],
        )  # fmt: skip

    # -- linked workspaces ------------------------------------------------------

    def _workspace(self, token: str, target: str) -> ResolvedRef | None:
        names = self.workspace_names
        if not names or not target:
            return None
        scope, ident = None, target
        head, sep, tail = target.partition(":")
        if sep and head in names and tail:
            scope, ident = head, tail
        # Ids always run before vault names; title lookup runs here only when
        # explicitly workspace-scoped (`ws:title`), otherwise after `_vault_name`
        # so an unscoped doc title never shadows a vault note stem.
        modes = ("id", "title") if scope is not None else ("id",)
        return self._workspace_lookup(token, ident, scope=scope, modes=modes)

    def _workspace_title(self, token: str, target: str) -> ResolvedRef | None:
        names = self.workspace_names
        if not names or not target:
            return None
        head, sep, tail = target.partition(":")
        if sep and head in names and tail:
            return None
        return self._workspace_lookup(token, target, scope=None, modes=("title",))

    def _workspace_lookup(
        self, token: str, ident: str, *, scope: str | None, modes: tuple[str, ...]
    ) -> ResolvedRef | None:
        hits: list[ResolvedRef] = []
        matched_by = "id"
        for by in modes:
            for name, conn in self.connections().items():
                if scope is not None and name != scope:
                    continue
                hits += self._workspace_hits(name, conn, ident, by=by)
            if hits:
                matched_by = by
                break
        if not hits:
            return None
        if len(hits) > 1:
            return ResolvedRef(
                token, None, None, "ambiguous",
                reason=(
                    f"{len(hits)} workspace items share this "
                    f"{'id' if matched_by == 'id' else 'title'}"
                ),
                candidates=[
                    {"ns": h.ns, "ref": h.ref, "workspace": h.workspace,
                     "title": h.title}
                    for h in hits
                ],
            )  # fmt: skip
        return hits[0]

    def _workspace_hits(self, name, conn, ident, *, by="id") -> list[ResolvedRef]:
        """What workspace `name` holds under `ident`: by id (a run, doc,
        benchmark or collection) or, with `by="title"`, by the title of a live
        doc (case-insensitive; `alias`, since a title is a name, not the id)."""
        hits = []
        current = self.current_workspace

        def add(ns, kind, title, status, ref=ident, resolution="ok"):
            hits.append(
                ResolvedRef(
                    ident,
                    ns,
                    ref,
                    resolution,
                    kind=kind,
                    title=title,
                    status=status,
                    href=workspace_href(name, kind, ref, current),
                    workspace=name,
                )
            )

        if by == "title":
            from expnote.doc_links import norm_title

            want = norm_title(ident)
            if not want:
                return hits
            try:
                rows = conn.execute(
                    "SELECT id, title FROM docs WHERE deleted_at IS NULL ORDER BY id"
                ).fetchall()
            except sqlite3.Error:
                return hits
            for row in rows:
                if norm_title(row[1]) == want:
                    add("wsdoc", "doc", row[1], None, ref=row[0], resolution="alias")
            return hits
        if not _ID_SHAPE.fullmatch(ident):
            return hits
        queries = (
            ("run", "run", "SELECT COALESCE(t.title, ''), r.status FROM runs r "
             "LEFT JOIN topics t ON t.id = r.topic_id "
             "WHERE r.id = ? AND r.deleted_at IS NULL"),
            ("wsdoc", "doc", "SELECT title, NULL FROM docs "
             "WHERE id = ? AND deleted_at IS NULL"),
            ("benchmark", "benchmark", "SELECT title, NULL FROM benchmarks "
             "WHERE id = ? AND deleted_at IS NULL"),
            ("collection", "collection", "SELECT title, NULL FROM collections "
             "WHERE id = ? AND deleted_at IS NULL"),
        )  # fmt: skip
        for ns, kind, sql in queries:
            try:
                row = conn.execute(sql, (ident,)).fetchone()
            except sqlite3.Error:
                continue
            if row is not None:
                add(ns, kind, row[0], row[1])
        return hits


    def embed_source(self, target: str):
        """The `render.EmbedSource` an `![[target]]` shows, or None (a missing,
        ambiguous or non-text target, or a source that cannot be read)."""
        from expnote.research import reader
        from expnote.research.render import EmbedSource

        try:
            found = self.resolve(target)
            if not found.found or found.ns not in EMBED_NS:
                return None
            text = reader.load_text(self.view, self, found)
        except (ResearchError, sqlite3.Error, OSError, ValueError, OverflowError):
            return None
        if text is None:
            return None
        note = self.effective_note(found.source) if found.source else None
        page = note.doc_id if note else doc_ids.normalise(
            (found.ref or "").replace("/S", "-S")
        )
        title = found.title or found.ref or target
        return EmbedSource(title, found.href, text, page=page)


def shared_resolver(view) -> RefResolver:
    """The view's own resolver (closed with the view)."""
    resolver = view.cache.get("_ref_resolver")
    if resolver is None:
        resolver = view.cache["_ref_resolver"] = RefResolver(
            view, current_workspace=view.cache.get("_current_workspace")
        )
    return resolver


def resolve_ref(
    view, token: str, *, store=None, workspaces: list[str] | None = None
) -> ResolvedRef:
    """Resolve one token: ID first, then the index fallback (see module doc)."""
    if store is None and workspaces is None:
        return shared_resolver(view).resolve(token)
    with RefResolver(view, store=store, workspaces=workspaces) as resolver:
        return resolver.resolve(token)


def linked_project_id(workspace_name: str | None) -> str | None:
    """Id of the one registered research project that links this workspace."""
    if not workspace_name:
        return None
    from expnote.research.registry import load_registry

    try:
        entries = load_registry().projects.values()
    except ResearchError:
        return None
    ids = [e.id for e in entries if workspace_name in e.workspaces]
    return ids[0] if len(ids) == 1 else None


class ProjectRefs:
    """A Runs workspace's view of its one linked research project, read-only and
    opened on the first reference: calling it is the renderer's `typed_refs`
    callback (a found thing as a dict, else None); `embed(target)` is the text an
    `![[target]]` shows. The project is never guessed and never recovered."""

    def __init__(self, project_id: str, current_workspace: str | None):
        self.project_id = project_id
        self.current_workspace = current_workspace
        self._opened: list = []

    def _resolver(self) -> RefResolver:
        if not self._opened:
            from expnote.research.view import open_view

            refuse_pending_recovery(self.project_id)  # never run a recovery
            view = open_view(self.project_id, refresh=False)
            self._opened.append(
                (view, RefResolver(view, current_workspace=self.current_workspace))
            )
        return self._opened[0][1]

    def __call__(self, target: str) -> dict | None:
        try:
            found = self._resolver().resolve(target)
        except (ResearchError, sqlite3.Error, OSError, ValueError, OverflowError):
            return None
        return found.to_dict() if found.found else None

    def embed(self, target: str):
        try:
            source = self._resolver().embed_source(target)
        except (ResearchError, sqlite3.Error, OSError, ValueError, OverflowError):
            return None
        if source is not None and (source.href or "").startswith("#"):
            source = dataclasses.replace(source, href="/research/" + source.href)
        return source

    def close(self) -> None:
        for view, resolver in self._opened:
            resolver.close()
            view.close()
        self._opened.clear()


@contextlib.contextmanager
def project_refs(workspace_name: str | None, *, current_workspace: str | None = None):
    """`ProjectRefs` of the one project linking `workspace_name`, or None when
    there is no such project (or several): then nothing is resolved against one."""
    project_id = linked_project_id(workspace_name)
    if project_id is None:
        yield None
        return
    linked = ProjectRefs(project_id, current_workspace or workspace_name)
    try:
        yield linked
    finally:
        linked.close()

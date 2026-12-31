"""HTTP surface of the research layer (GUI pages and `/api/research`).

Registry driven: nothing here is bound to an expnote workspace. Every endpoint is a
GET except the GUI writes (decision approve/reject, plan close, plan adopt, EV
labels, result review, TODO add/edit/tick/drop, deviation close, settings); those
need the per-process token and a loopback Origin/Host. Project writes use the
actor `gui`. Responses carry the research CSP.
"""

from __future__ import annotations

import contextlib
import copy
import functools
import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from starlette.middleware.gzip import GZipMiddleware

from expnote import user_store
from expnote.research import (
    adopt,
    app_shell,
    appearance,
    attachments,
    backup_auto,
    doc_capabilities,
    entities,
    plan_ids,
    plan_revise,
    settings_info,
    templates,
    themes,
    todo_writes,
    writes,
)
from expnote.research.bundle import (
    build_bundle,
    byte_size,
    fit_sections,
    parse_sections,
)
from expnote.research.carriers import KIND_OF_TYPE
from expnote.research.cli import _parse_levels, check_data
from expnote.research.decision_store import RESEARCH, SCOPES, read_store
from expnote.research.doctor import doctor_data, run_doctor
from expnote.research.envelope import (
    CommandResult,
    failure_envelope,
    success_envelope,
)
from expnote.research.errors import ResearchError
from expnote.research.home import build_home, display_strings, plan_rows
from expnote.research.index import (
    IMAGE_EXTS,
    ensure_index,
    index_path,
    refresh_index,
    snapshot_from_index,
)
from expnote.research.note_bodies import displayed_body, is_vault_owned
from expnote.research.registry import (
    ProjectContext,
    load_registry,
    open_project,
    registry_path,
    revalidate,
)
from expnote.research.render import (
    LinkResolver,
    find_attachment,
    note_image_url,
    render_inline_cells,
    render_markdown,
    render_topic_inline,
    render_topic_markdown,
)
from expnote.research.search import SearchFilters, search_notes
from expnote.research.storage_media import is_image
from expnote.research.textkit import fold
from expnote.research.todos import all_todos, filter_todos, manual_backend
from expnote.research.view import ProjectView

STATIC_DIR = Path(__file__).parent / "static"
ASSET_TYPES = {".js": "text/javascript", ".css": "text/css"}
KATEX_TYPES = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".css": "text/css",
    ".woff2": "font/woff2",
}
FONT_TYPES = {".woff2": "font/woff2"}
MERMAID_TYPES = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".css": "text/css",
}
PANZOOM_TYPES = {".js": "text/javascript"}
CSP = "default-src 'self'; img-src 'self' data:"
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "webp": "image/webp",
    "bmp": "image/bmp",
}
MAX_IMAGE_BYTES = 25 * 1024 * 1024
AVATAR_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}
REFRESH_INTERVAL_SECONDS = 10.0
BACKLINK_LIMIT = 100
STATUS_BY_EXIT = {2: 422, 3: 404, 5: 409, 6: 503}
STATUS_BY_CODE = {
    "IMAGE_UNSUPPORTED_TYPE": 415,
    "IMAGE_TOO_LARGE": 413,
    "AVATAR_TOO_LARGE": 413,
    "AVATAR_BAD_TYPE": 415,
    "SOURCE_FILE_TOO_LARGE": 413,
    "SOURCE_NOT_TEXT": 415,
    "GATE_FAILED": 422,
    "ADDRESS_NOT_FOUND": 422,
    "USER_ONLY": 403,
    "EDIT_DISABLED": 403,
    "DOC_LOCKED": 403,
    "ANNOTATE_DISABLED": 403,
    "READONLY_WORKSPACE": 403,
    "FORBIDDEN_ORIGIN": 403,
    "FORBIDDEN_TOKEN": 403,
}
GUI_ACTOR = "gui"
TOKEN_HEADER = "x-expnote-token"
TOKEN_PLACEHOLDER = app_shell.TOKEN_PLACEHOLDER
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SHA256_RE = re.compile(r"[0-9a-f]{64}")


def research_available() -> bool:
    """True when the project registry names at least one project."""
    try:
        return bool(load_registry().projects)
    except ResearchError:
        return False


def _json(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(
        payload,
        status_code=status,
        headers={**SECURITY_HEADERS, "Cache-Control": "no-store"},
    )


def _failure(command: str, error: ResearchError) -> JSONResponse:
    status = STATUS_BY_CODE.get(error.code)
    if status is None:
        status = 409 if error.code.startswith("AMBIGUOUS") else None
    status = status or STATUS_BY_EXIT.get(error.exit_code, 400)
    payload = failure_envelope(command, error)
    ui = getattr(error, "ui", None)
    if ui:
        payload["error"]["ui"] = ui
    return _json(payload, status)


def _forbidden(
    code: str, message: str, remediation: str | None = None
) -> ResearchError:
    return ResearchError(code, message, exit_code=7, remediation=remediation)


def _guarded(command: str):
    """Turn a ResearchError into the failure envelope with a matching HTTP status."""

    def decorate(handler):
        @functools.wraps(handler)
        def wrapper(*args, **kwargs):
            try:
                return handler(*args, **kwargs)
            except ResearchError as error:
                return _failure(command, error)

        return wrapper

    return decorate


def _ok(
    command: str,
    data: dict,
    view: ProjectView | None = None,
    warnings: list[dict] | None = None,
    **meta,
) -> JSONResponse:
    full_meta = view.meta(**meta) if view is not None else meta
    result = CommandResult(data, warnings or [], full_meta)
    return _json(success_envelope(command, result))


def _file_stamp(path: Path) -> tuple[int, int, int, int] | None:
    try:
        st = path.stat()
        return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    except OSError:
        return None


def _sqlite_stamp(path: Path) -> tuple:
    """Changes with the content of a store, not when it is only read: a reader leaves
    an empty WAL behind, and SQLite run as root sets the owner of a WAL (its ctime)
    each time it opens one."""
    db_stat = _file_stamp(path)
    db_change = b""
    if db_stat is not None and db_stat[1] >= 28:
        try:
            with path.open("rb") as fh:
                fh.seek(24)
                db_change = fh.read(4)
        except OSError:
            pass
    wal = Path(f"{path}-wal")
    wal_stat = _file_stamp(wal)
    wal_head = b""
    if wal_stat is not None:
        wal_stat = wal_stat[:3] if wal_stat[1] else None
    if wal_stat is not None and wal_stat[1] >= 24:
        try:
            with wal.open("rb") as fh:
                wal_head = fh.read(24)
        except OSError:
            pass
    return (db_stat, db_change, wal_stat, wal_head)


@dataclass
class _CachedProject:
    stamp: tuple
    snapshot: Any
    workflow: dict | None
    submissions: dict | None
    proposals: dict
    checks_lock: threading.Lock = field(default_factory=threading.Lock)
    checks: dict[str | None, Any] = field(default_factory=dict)
    html_lock: threading.Lock = field(default_factory=threading.Lock)
    topic_html: dict[tuple[str, bool, str], str] = field(default_factory=dict)
    # Shared derived data (lock order: plans -> derived -> checks).
    derived_lock: threading.Lock = field(default_factory=threading.Lock)
    derived_base: dict[str, list] = field(default_factory=dict)
    manual_lock: threading.Lock = field(default_factory=threading.Lock)
    manual_rows: list | None = None
    plans_lock: threading.Lock = field(default_factory=threading.Lock)
    plans_cache: dict[tuple, list] = field(default_factory=dict)
    doctor_lock: threading.Lock = field(default_factory=threading.Lock)
    doctor_cache: dict = field(default_factory=dict)
    methodology_lock: threading.Lock = field(default_factory=threading.Lock)
    methodology_home_cache: dict | None = None
    discuss_health: list | None = None
    attachments: dict | None = None  # see `attachments._project`


def _cached_methodology_home(project_id: str, view: ProjectView) -> dict:
    """`methodology_home` cached on the `_CachedProject`; errors never cached."""
    cached = view.cache.get("_cached_project")
    if cached is None:
        from expnote.research.discuss_web import methodology_home

        return methodology_home(project_id, context=view.context)
    with cached.methodology_lock:
        if cached.methodology_home_cache is not None:
            return copy.deepcopy(cached.methodology_home_cache)
        from expnote.research.discuss_web import methodology_home

        result = methodology_home(project_id, context=view.context)
        cached.methodology_home_cache = copy.deepcopy(result)
        return copy.deepcopy(result)


class ResearchService:
    """Opens views for requests; refreshes the index at most every few seconds."""

    def __init__(
        self,
        *,
        run_app: bool,
        clock: Callable[[], datetime] | None = None,
        refresh_interval: float = REFRESH_INTERVAL_SECONDS,
    ):
        self.run_app = run_app
        self.workspace_name: str | None = None
        self.clock = clock
        self.refresh_interval = refresh_interval
        self._meta_lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._refresh_locks: dict[str, threading.Lock] = {}
        self._last_refresh: dict[str, float] = {}
        self._refreshing: set[str] = set()
        self._snapshots: dict[str, _CachedProject] = {}
        self._generations: dict[str, int] = {}
        self.write_token = secrets.token_urlsafe(32)

    def _project_lock(self, project_id: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._locks.get(project_id)
            if lock is None:
                lock = threading.Lock()
                self._locks[project_id] = lock
            return lock

    def _refresh_lock(self, project_id: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._refresh_locks.get(project_id)
            if lock is None:
                lock = threading.Lock()
                self._refresh_locks[project_id] = lock
            return lock

    def invalidate_all(self) -> None:
        with self._meta_lock:
            for project_id in list(self._snapshots):
                self._generations[project_id] = (
                    self._generations.get(project_id, 0) + 1
                )
            self._snapshots.clear()

    def invalidate(self, project_id: str) -> None:
        with self._meta_lock:
            self._snapshots.pop(project_id, None)
            self._generations[project_id] = self._generations.get(project_id, 0) + 1

    def _state_stamp(
        self, context: ProjectContext, idx_conn: sqlite3.Connection
    ) -> tuple:
        from expnote.research.annotation_store import store_path as ann_store_path
        from expnote.research.decision_store import store_path as dec_store_path
        from expnote.research.index import _meta_get
        from expnote.research.todo_store import store_path as todo_store_path

        entry = context.entry
        pid = entry.id
        resolved = context.resolved
        with self._meta_lock:
            gen = self._generations.get(pid, 0)
        extra_files: list[tuple[int, int, int, int] | None] = []
        if entry.layout == "split":
            extra_files.append(
                _file_stamp(resolved.material_dir / context.profile.deviation_register)
            )
        else:
            extra_files.append(
                _file_stamp(resolved.project_dir / context.profile.deviation_register)
            )
            if context.profile.legacy_decision_table:
                extra_files.append(
                    _file_stamp(
                        resolved.project_dir / context.profile.legacy_decision_table
                    )
                )
        idx_file = index_path(resolved.index_id)
        idx_stat = _file_stamp(idx_file)
        idx_rev = (
            idx_stat[0] if idx_stat is not None else None,
            _meta_get(idx_conn, "content_rev"),
        )
        return (
            gen,
            _file_stamp(registry_path()),
            context.profile_sha256,
            entry.layout,
            entry.vault_root,
            entry.project_dir,
            entry.discussions_dir,
            tuple(entry.workspaces),
            idx_rev,
            _sqlite_stamp(dec_store_path(pid)),
            _sqlite_stamp(ann_store_path(pid)),
            _sqlite_stamp(todo_store_path(pid)),
            tuple(extra_files),
        )

    def authorize_loopback(self, request: Request) -> None:
        """Loopback Host and same-origin checks (DNS rebinding & cross-origin)."""
        host = request.headers.get("host", "")
        try:
            hostname = urlsplit(f"//{host}").hostname
        except ValueError:
            hostname = None
        if hostname not in LOOPBACK_HOSTS:
            raise _forbidden(
                "FORBIDDEN_ORIGIN", "this server only answers on localhost"
            )
        origin = request.headers.get("origin")
        if origin is not None and origin.lower() != f"http://{host}".lower():
            raise _forbidden(
                "FORBIDDEN_ORIGIN", "the request came from a different origin"
            )

    def authorize_write(self, request: Request) -> None:
        """Origin/Host and token checks every GUI write must pass (CSRF, rebinding)."""
        self.authorize_loopback(request)
        sent = request.headers.get(TOKEN_HEADER, "")
        if not secrets.compare_digest(sent.encode(), self.write_token.encode()):
            raise _forbidden(
                "FORBIDDEN_TOKEN",
                "the write token is missing or stale",
                "reload the page to get a fresh token",
            )

    @contextlib.contextmanager
    def view(
        self,
        project_id: str,
        refresh: bool = False,
        *,
        context: ProjectContext | None = None,
    ) -> Iterator[ProjectView]:
        # `context` lets a handler that already opened the project (for the
        # annotation store, say) reuse it instead of re-reading the
        # registry and profile for the same request.
        if context is None:
            context = open_project(project_id)
        stats = self._refresh(context, force=refresh)
        index = ensure_index(context, refresh=False)
        if stats is not None:
            index.stats = stats
        view = None
        try:
            cached = self._cached_snapshot(context, index.conn)
            view = ProjectView(
                context,
                cached.snapshot,
                index,
                _shared_checks=(cached.checks_lock, cached.checks),
            )
            view.cache["topic_html_cache"] = (cached.html_lock, cached.topic_html)
            view.cache["_cached_project"] = cached
            if self.workspace_name is not None:
                view.cache["_current_workspace"] = self.workspace_name
            if cached.discuss_health is not None:
                view.cache["discuss_health"] = cached.discuss_health
            if cached.workflow is not None:
                view.cache.update(
                    workflow=cached.workflow,
                    submissions=cached.submissions,
                    proposals=cached.proposals,
                )
            if self.clock is not None:
                view.clock = self.clock
            yield view
        finally:
            if view is not None:
                view.close()  # also closes the shared reference resolver
            else:
                index.close()

    def _cached_snapshot(
        self, context: ProjectContext, idx_conn: sqlite3.Connection
    ) -> _CachedProject:
        pid = context.entry.id
        stamp = self._state_stamp(context, idx_conn)
        with self._meta_lock:
            hit = self._snapshots.get(pid)
        if hit is not None and hit.stamp == stamp:
            return hit
        lock = self._project_lock(pid)
        with lock:
            stamp = self._state_stamp(context, idx_conn)
            with self._meta_lock:
                hit = self._snapshots.get(pid)
            if hit is not None and hit.stamp == stamp:
                return hit
            # The proposals and the decisions are two reads: a write between them
            # would pair an old proposed text with the new decision version.
            for _ in range(5):
                states = submissions = None
                proposals: dict = {}
                if context.entry.workflow:
                    from expnote.research.workflow import read_state

                    states, submissions = read_state(pid, proposals=proposals)
                snapshot = snapshot_from_index(context, idx_conn, states)
                again = self._state_stamp(context, idx_conn)
                if again == stamp:
                    break
                stamp = again
            entry = _CachedProject(
                stamp=stamp,
                snapshot=snapshot,
                workflow=states,
                submissions=submissions,
                proposals=proposals,
            )
            with self._meta_lock:
                self._snapshots[pid] = entry
            return entry

    def ensure_fresh(
        self,
        project_id: str,
        refresh: bool = False,
        *,
        context: ProjectContext | None = None,
    ) -> None:
        self._refresh(
            context if context is not None else open_project(project_id), force=refresh
        )

    def _run_refresh_locked(self, context: ProjectContext):
        return refresh_index(context)

    def _refresh(self, context: ProjectContext, force: bool):
        key = context.entry.id
        with self._meta_lock:
            now = time.monotonic()
            last = self._last_refresh.get(key)
            due = now - last if last is not None else float("inf")
            if not force and due < self.refresh_interval:
                return None
            needs_sync = (
                force
                or self.refresh_interval <= 0
                or last is None
                or not index_path(context.resolved.index_id).is_file()
            )
            if not needs_sync:
                if key in self._refreshing:
                    return None
                self._refreshing.add(key)
                self._last_refresh[key] = now

        refresh_lock = self._refresh_lock(key)
        if needs_sync:
            with refresh_lock:
                with self._meta_lock:
                    now = time.monotonic()
                    last = self._last_refresh.get(key)
                    due = now - last if last is not None else float("inf")
                    if not force and last is not None and due < self.refresh_interval:
                        return None
                stats = self._run_refresh_locked(context)
                with self._meta_lock:
                    self._last_refresh[key] = time.monotonic()
                return stats

        def _bg_refresh() -> None:
            try:
                with refresh_lock:
                    self._run_refresh_locked(context)
                    with self._meta_lock:
                        self._last_refresh[key] = time.monotonic()
            except Exception:  # noqa: BLE001 - background refresh is best-effort
                pass
            finally:
                with self._meta_lock:
                    self._refreshing.discard(key)

        threading.Thread(
            target=_bg_refresh, name=f"expnote-refresh-{key}", daemon=True
        ).start()
        return None


def _project_summary(entry) -> dict:
    row = {
        "id": entry.id,
        "name": entry.name,
        "workspaces": list(entry.workspaces),
        "vaultOk": True,
        "error": None,
    }
    try:
        revalidate(entry)
    except ResearchError as error:
        row["vaultOk"] = False
        row["error"] = {
            "code": error.code,
            "message": error.message,
            "remediation": error.remediation,
        }
    return row


def note_page(view: ProjectView, run_app, project_id: str, stem: str) -> dict:
    """A note page's data (the `GET .../note/{stem}` payload without HTML):
    {note (with outline), backlinks, entityHref, sourceChanged?,
    history?, pendingPublication?} plus the private `_current` text,
    `_effective` note, `_state` workflow state and `_revision` (the
    revision body/images to render, or None) the HTML rendering needs.
    Shared with the `note show` CLI command."""
    resolver = LinkResolver(view, run_app)
    row = resolver.row(stem)
    if row is None:
        raise ResearchError(
            "NOTE_NOT_FOUND",
            f"no note named {stem!r}",
            exit_code=3,
            remediation="search for it from the project page",
        )
    stored = view.conn.execute(
        "SELECT fm_json, body FROM notes WHERE file_id = ?", (row["file_id"],)
    ).fetchone()
    effective = next(
        (n for n in view.snapshot.notes if view.vault_rel(n) == row["rel"]),
        None,
    )
    state = {}
    if effective and view.context.entry.workflow:
        from expnote.research.workflow import identity

        key = identity(project_id, effective)
        state = view.cache["workflow"].get(key, {})
    show_current = is_vault_owned(view, effective) or row["type"] == "result"
    current = displayed_body(view, row, effective)
    if row["type"] == "engineering-decision-log" and view.snapshot.separated_decisions:
        with read_store(project_id) as store:
            historical = (
                sorted({number for key in SCOPES for number in store.archives(key)})
                if store
                else []
            )
        prefix = f"#/p/{quote(project_id, safe='')}/decision"
        links = []
        for number in historical:
            decision = view.snapshot.decisions.get(number)
            if decision is not None:
                ident = entities.decision_id(view, decision)
                href = f"{prefix}/{quote(ident, safe='')}"
                links.append(f"### {number}\n\n[{ident}]({href})")
        current = "\n\n".join(links)
    revision = None
    if show_current and state.get("revision"):
        revision = {
            "body": effective.body,
            "archived": state.get("revisionImages", {}).get(state["revision"]),
        }
    outline = view.conn.execute(
        "SELECT level, text FROM headings WHERE file_id = ? AND level <= 3 "
        "ORDER BY line",
        (row["file_id"],),
    ).fetchall()
    inbound = view.conn.execute(
        "SELECT DISTINCT n.stem, n.type FROM links l "
        "JOIN notes n ON n.file_id = l.src_file_id "
        "WHERE l.resolved_file_id = ? ORDER BY n.stem LIMIT ?",
        (row["file_id"], BACKLINK_LIMIT),
    ).fetchall()
    target = resolver.note(row["stem"])
    label = plan_ids.shown_name(view, effective) if effective else None
    data = {
        "note": {
            "id": plan_ids.page_id(view, effective) if effective else None,
            "stem": row["stem"],
            "path": row["rel"],
            **({"pathLabel": label} if label else {}),
            "type": row["type"],
            "entityId": row["entity_id"],
            "status": effective.get("status") if effective else row["status"],
            "title": row["title"],
            **{key: state[key] for key in ("revision", "planRevision") if key in state},
            "sha256": view.write_token(effective.rel) if effective else row["sha256"],
            "frontmatter": effective.fm if effective else json.loads(stored["fm_json"]),
            "outline": [{"level": r["level"], "text": r["text"]} for r in outline],
        },
        "entityHref": target.href if target.kind != "note" else None,
        "backlinks": [
            {
                "stem": r["stem"],
                "type": r["type"],
                "href": resolver.note(r["stem"]).href,
            }
            for r in inbound
        ],
        "_current": current,
        "_effective": effective,
        "_state": state,
        "_revision": revision,
    }
    if made := plan_revise.made_under(view, effective):
        data["madeUnder"] = made
    if owner := entities.owner_plan(view, effective):
        data["ownerPlan"] = owner
    awaits = effective is not None and effective.get("status") == "first-read"
    if awaits and row["type"] == "result":
        # The user confirms the labels with the result: show where there are none.
        data["note"]["labelsNotApplicable"] = entities.labels_not_applicable(
            view, effective
        )
    if revision is not None:
        if row["type"] == "result":
            from expnote.research.results import reviewed_source_changed

            data["sourceChanged"] = reviewed_source_changed(view, effective, state)
        else:
            data["sourceChanged"] = current.strip() != effective.body.strip()
    if state.get("history"):
        data["history"] = list(dict.fromkeys(state["history"]))
    if state.get("publication", {}).get("pending"):
        data["pendingPublication"] = state["publication"]["pending"]
    return data


# The annotatable note types that read on the note page.
_NOTE_PAGE_TYPES = ("result", "research-analysis", "research-guide", "exec-plan")


def _annotated_html_and_payload(
    view, kind, ident, *, version=None, run_app=False, source=None
):
    """Render a leaf document body ONCE with annotate markup and attach its
    annotation payload (the `annotation` block of final plan §3). Read-only:
    the store is opened for preview, so this GET writes nothing. `version`
    renders the recorded text of that version."""
    from expnote.research.annotation_address import scope_for_doc
    from expnote.research.discuss_web import _preview_store
    from expnote.research.document_model import load_document, revision_html
    from expnote.research.render import render_discussion

    with _preview_store(view.project_id) as store:
        doc = load_document(view, kind, ident, store=store)
        payload = doc.annotation_payload(store, version=version)
        if kind == "plan":
            from expnote.research.annotation_links import sources_for

            payload["annotationSources"] = sources_for(store, "planId", ident)
        text = doc.shown_text(store, version)
        scope = scope_for_doc(payload["docId"]) if payload["docId"] else None

        def render(shown):
            return render_discussion(
                shown,
                view,
                store,
                run_app=run_app,
                source=source,
                archived=plan_ids.registered_images(
                    view, doc.note, payload["sha256"] if version is not None else None
                ),
                attached=attachments.page_files(
                    view, doc.note.doc_id, version=version
                ),
                archived_first=attachments.is_old_version(
                    view, doc.note.doc_id, version
                ),
                context_scope=scope,
            )

        html = render(text)
        # The earlier revisions of this version that its annotations were
        # made on, rendered alike (an amendment fixed the text since).
        payload["revisionHtml"] = revision_html(
            store, payload, render, shown=doc.shown_stored, project_id=view.project_id
        )
    return html, payload


_SWITCH_FIELDS = frozenset({"kind", "edit", "annotate"})


def _switch_value(body: dict, name: str):
    """`true`, `false` or "inherit" when the body sets switch `name`; None when
    it does not carry it. Anything else (null, a string, a number) is refused."""
    if name not in body:
        return None
    value = body[name]
    if isinstance(value, bool) or value == "inherit":
        return value
    raise _bad_value(f"{name} must be true, false or \"inherit\"")


def _check_switch_payload(body: dict) -> tuple[str, object, object]:
    """`(kind, edit, annotate)` of a document-switch change; unknown fields,
    unknown kinds, invalid values and a change that changes nothing are refused
    (422) before anything is read or written."""
    extra = sorted(set(body) - _SWITCH_FIELDS)
    if extra:
        raise _bad_value(f"unknown field(s): {', '.join(extra)}")
    kind = _text(body, "kind", required=True)
    if kind not in doc_capabilities.KINDS:
        raise _bad_value(
            f"unknown document kind {kind!r}; one of "
            f"{', '.join(doc_capabilities.KINDS)}"
        )
    edit, annotate = _switch_value(body, "edit"), _switch_value(body, "annotate")
    if edit is None and annotate is None:
        raise _bad_value("set edit and/or annotate (true, false or \"inherit\")")
    return kind, edit, annotate


async def _set_switches(
    service: ResearchService, request: Request, scope: str, project_id: str | None
):
    service.authorize_write(request)
    body = await _json_body(request)
    kind, edit, annotate = _check_switch_payload(body)
    data = await run_in_threadpool(
        doc_capabilities.set_switches,
        scope,
        kind,
        edit=edit,
        annotate=annotate,
        project_id=project_id,
        actor=GUI_ACTOR,
    )
    service.invalidate_all()
    return data


def build_shell_router(service: ResearchService) -> APIRouter:
    """What the shell itself needs: layout (appearance) and the theme engine."""
    router = APIRouter()
    api = "/api/research"

    @router.get(f"{api}/layout")
    def load_layout() -> JSONResponse:
        return _ok("layout", appearance.load_layout())

    @router.post(f"{api}/layout")
    async def save_layout(request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            settings = await _json_body(request)
            saved = await run_in_threadpool(appearance.save_layout, settings)
            return _ok("layout", saved)
        except ResearchError as error:
            return _failure("layout", error)

    # ---- the user's own document switches (global layer) -------------------------
    # Mounted with or without research: Settings > Documents works on a
    # workspace-only server too.

    @router.get(f"{api}/document-capabilities")
    @_guarded("document capabilities")
    def global_capabilities() -> JSONResponse:
        return _ok("document capabilities", doc_capabilities.show())

    @router.put(f"{api}/document-capabilities")
    async def put_global_capabilities(request: Request) -> JSONResponse:
        try:
            data = await _set_switches(service, request, "global", None)
            return _ok(
                "document capabilities",
                data,
                warnings=data.pop("warnings", None) if isinstance(data, dict) else None,
            )
        except ResearchError as error:
            return _failure("document capabilities", error)

    # ---- what the Settings page shows read-only ----------------------------------
    # Paths and configuration: the local user's only, and never a secret.

    @router.get(f"{api}/settings-info")
    @_guarded("settings info")
    def settings_page_info(
        request: Request, project: str | None = None
    ) -> JSONResponse:
        service.authorize_loopback(request)
        return _ok("settings info", settings_info.read(project))

    # ---- WebDAV backup (Settings > Backup): uploads only, never a restore ---------

    @router.get(f"{api}/backup")
    @_guarded("backup")
    def backup_settings(request: Request) -> JSONResponse:
        service.authorize_loopback(request)
        return _ok("backup", backup_auto.view())

    @router.put(f"{api}/backup")
    async def save_backup_settings(request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            body = await _json_body(request)
            return _ok("backup", await run_in_threadpool(backup_auto.save, body))
        except ResearchError as error:
            return _failure("backup", error)

    @router.post(f"{api}/backup/test")
    @_guarded("backup test")
    def test_backup(request: Request) -> JSONResponse:
        service.authorize_write(request)
        return _ok("backup test", backup_auto.test())

    @router.post(f"{api}/backup/run")
    @_guarded("backup run")
    def run_backup(request: Request) -> JSONResponse:
        service.authorize_write(request)
        return _ok("backup run", backup_auto.start_now())

    # ---- avatars (the user's own global store, `user.sqlite`) --------------------

    @router.get(f"{api}/avatars")
    @_guarded("avatars")
    def list_avatars(request: Request) -> JSONResponse:
        service.authorize_loopback(request)
        return _ok("avatars", {"avatars": user_store.list_avatars()})

    @router.get(f"{api}/avatars/{{key}}")
    def avatar_image(key: str, request: Request) -> Response:
        try:
            service.authorize_loopback(request)
            found = user_store.get_avatar(user_store.check_key(key))
        except ResearchError as error:
            return _failure("avatar", error)
        if found is None:
            return Response("not found", status_code=404, headers=SECURITY_HEADERS)
        etag = f'"{found["sha256"][:32]}"'
        headers = {**SECURITY_HEADERS, "Cache-Control": "no-cache", "ETag": etag}
        if _etag_matches(request.headers.get("if-none-match") or "", etag):
            return Response(status_code=304, headers=headers)
        return Response(found["bytes"], media_type=found["mime"], headers=headers)

    @router.put(f"{api}/avatars/{{key}}")
    async def put_avatar(key: str, request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            # One byte past the limit is enough to refuse: never buffer more.
            data = bytearray()
            async for chunk in request.stream():
                data += chunk
                if len(data) > user_store.MAX_AVATAR_BYTES:
                    break
            saved = await run_in_threadpool(user_store.put_avatar, key, bytes(data))
            return _ok("avatar", saved)
        except ResearchError as error:
            return _failure("avatar", error)

    @router.delete(f"{api}/avatars/{{key}}")
    async def delete_avatar(key: str, request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            removed = await run_in_threadpool(user_store.delete_avatar, key)
            return _ok("avatar", {"key": key, "removed": removed})
        except ResearchError as error:
            return _failure("avatar", error)

    # ---- theme ------------------------------------------------------------------

    def _css(text: str, request: Request) -> Response:
        etag = '"' + hashlib.sha256(text.encode()).hexdigest()[:32] + '"'
        headers = {
            **SECURITY_HEADERS,
            "Cache-Control": "no-cache",
            "ETag": etag,
            "Content-Type": "text/css; charset=utf-8",
        }
        if _etag_matches(request.headers.get("if-none-match") or "", etag):
            return Response(status_code=304, headers=headers)
        return Response(text, headers=headers)

    @router.get(f"{api}/theme")
    @_guarded("theme")
    def load_theme() -> JSONResponse:
        return _ok("theme", themes.api_payload())

    @router.post(f"{api}/theme")
    async def save_theme(request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            body = await _json_body(request)
            data, warnings = await run_in_threadpool(themes.save_from_request, body)
            return _ok("theme", data, warnings=warnings)
        except ResearchError as error:
            return _failure("theme", error)

    @router.get(f"{api}/theme/export")
    @_guarded("theme")
    def export_theme() -> JSONResponse:
        return _ok("theme", themes.export_bundle())

    @router.post(f"{api}/theme/import")
    async def import_theme(request: Request) -> JSONResponse:
        """Validate a theme bundle; `apply: true` also saves it."""
        try:
            service.authorize_write(request)
            body = await _json_body(request)
            config, css, warnings = themes.read_bundle(body.get("bundle"))
            if body.get("apply"):
                await run_in_threadpool(themes.save_config, config, css)
                return _ok("theme", themes.api_payload(), warnings=warnings)
            return _ok(
                "theme", {"config": config, "customCss": css or ""}, warnings=warnings
            )
        except ResearchError as error:
            return _failure("theme", error)

    @router.post(f"{api}/theme/reset")
    async def reset_theme(request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            await run_in_threadpool(themes.reset_theme)
            return _ok("theme", themes.api_payload())
        except ResearchError as error:
            return _failure("theme", error)

    @router.get(f"{api}/theme.css")
    def theme_css(request: Request) -> Response:
        state = themes.snapshot()
        return _css(state["theme_css"], request)

    @router.get(f"{api}/custom.css")
    def custom_css(request: Request) -> Response:
        state = themes.snapshot()
        served = themes.render_custom_css(state["config"], state["custom_css"])
        return _css(served, request)

    return router


def build_router(service: ResearchService) -> APIRouter:
    router = APIRouter()
    api = "/api/research"
    router.include_router(build_shell_router(service))

    # ---- registry -------------------------------------------------------------------

    @router.get(f"{api}/projects")
    @_guarded("projects")
    def projects() -> JSONResponse:
        registry = load_registry()
        rows = [
            {
                **_project_summary(registry.projects[i]),
                "active": registry.active_project == i,
            }
            for i in sorted(registry.projects)
        ]
        data = {
            "projects": rows,
            "features": {"runApp": service.run_app},
        }
        return _ok("projects", data, registry=str(registry_path()))

    # ---- document switches (annotate / edit per document kind) ----------------
    # The user-global switches are in the shell router: they are mounted with or
    # without the research GUI. The project's own are here.

    @router.get(f"{api}/projects/{{project_id}}/document-capabilities")
    @_guarded("document capabilities")
    def project_capabilities(project_id: str) -> JSONResponse:
        open_project(project_id)
        return _ok("document capabilities", doc_capabilities.show(project_id))

    @router.put(f"{api}/projects/{{project_id}}/document-capabilities")
    async def put_project_capabilities(
        project_id: str, request: Request
    ) -> JSONResponse:
        try:
            data = await _set_switches(service, request, "project", project_id)
            service.invalidate(project_id)
            return _ok(
                "document capabilities", data, warnings=data.pop("warnings", None)
            )
        except ResearchError as error:
            return _failure("document capabilities", error)

    @router.get(f"{api}/projects/{{project_id}}/templates")
    @_guarded("templates")
    def list_templates(project_id: str) -> JSONResponse:
        return _ok("templates", templates.catalog(project_id))

    @router.post(f"{api}/projects/{{project_id}}/templates")
    async def change_template(project_id: str, request: Request) -> JSONResponse:
        try:
            service.authorize_write(request)
            body = await _json_body(request)
            action = _text(body, "action", required=True)
            ident = _text(body, "id", required=True)
            scope = _text(body, "scope", required=True)
            if scope not in templates.SCOPES:
                raise _bad_value("scope must be project or global")
            text = _text(body, "text", required=action in {"save", "preview"})
            if action == "preview":

                def render():
                    with service.view(project_id) as view:
                        sample = templates.preview(view, ident, scope, text)
                        return {"text": sample, "html": render_markdown(sample, view)}

                return _ok("templates", await run_in_threadpool(render))
            expected = _text(body, "expectedVersion", required=True)
            if not SHA256_RE.fullmatch(expected):
                raise _bad_value("expectedVersion must be the template version")
            data = await run_in_threadpool(
                templates.write, project_id, action, ident, scope, expected, text
            )
            service.invalidate(project_id)
            return _ok("templates", data)
        except ResearchError as error:
            return _failure("templates", error)

    @router.get(f"{api}/projects/{{project_id}}/storage")
    @_guarded("project storage")
    def project_storage(project_id: str) -> JSONResponse:
        from expnote.research.storage import migrate_storage

        return _ok("project storage", migrate_storage(project_id).data)

    @router.post(f"{api}/projects/{{project_id}}/storage")
    async def change_storage(project_id: str, request: Request) -> JSONResponse:
        from expnote.research.storage import migrate_storage

        try:
            service.authorize_write(request)
            body = await _json_body(request)
            dry_run = body.get("dryRun", True)
            if type(dry_run) is not bool:
                raise _bad_value("dryRun must be a boolean")
            result = await run_in_threadpool(
                migrate_storage,
                project_id,
                _text(body, "ev"),
                _text(body, "res"),
                apply=not dry_run,
                expected=_text(body, "expectedPlanHash"),
                actor="gui",
            )
            if not dry_run:
                service.invalidate(project_id)
            return _ok("project storage", result.data)
        except ResearchError as error:
            return _failure("project storage", error)

    # ---- dashboard ------------------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/home")
    @_guarded("home")
    def home(project_id: str, refresh: bool = False) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            data, warnings = build_home(view)
            snap = view.snapshot
            data["deviations"] = {
                "open": entities.list_deviations(view, status="open"),
                "total": len(snap.deviations),
            }
            data["decisions"]["layers"] = list(view.profile.decision_layers)
            try:
                data["methodology"] = _cached_methodology_home(project_id, view)
            except (ResearchError, OSError, sqlite3.Error) as error:
                data["methodology"] = {"count": 0, "topics": [], "error": str(error)}
                warnings.append(
                    {"code": "METHODOLOGY_UNAVAILABLE", "message": str(error)}
                )
            return _ok("home", data, view, warnings)

    # ---- plans ----------------------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/plans")
    @_guarded("plans")
    def plans(
        project_id: str,
        status: str | None = None,
        legacy: bool | None = None,
        include_archived: bool = False,
        ids_only: bool = False,
        refresh: bool = False,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            if ids_only:
                rows = [
                    {"id": str(page.get("id"))}
                    for page in entities.plan_pages(
                        view, include_archived=include_archived
                    )
                ]
                return _ok("plans", {"plans": rows}, view, total=len(rows))
            rows = plan_rows(
                view,
                status=status,
                legacy=legacy,
                include_archived=include_archived,
            )
            return _ok("plans", {"plans": rows}, view, total=len(rows))

    @router.get(f"{api}/projects/{{project_id}}/plans/{{plan_id}}")
    @_guarded("plan")
    def plan(
        project_id: str,
        plan_id: str,
        refresh: bool = False,
        annotations: bool = False,
        version: int | None = None,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            page = entities.find_plan(view, plan_id)
            attached = attachments.page_files(view, page.doc_id)
            if annotations:
                html, block = _annotated_html_and_payload(
                    view,
                    "plan",
                    plan_id,
                    version=version,
                    run_app=service.run_app,
                    source=view.source_path(page),
                )
            else:
                html = render_markdown(
                    page.body,
                    view,
                    run_app=service.run_app,
                    source=view.source_path(page),
                    attached=attached,
                )
                block = None
            data = {
                "plan": entities.plan_core(view, page, False),
                "frontmatter": page.fm,
                "gates": entities.plan_gates(view, page),
                "html": html,
                "display": display_strings(view),
                "attachments": attachments.listing(
                    view, page.doc_id, version=version
                ),
            }
            if block is not None:
                data["annotation"] = block
            if view.context.entry.workflow:
                from expnote.research.workflow import revision_text

                current = view.cache["workflow"].get(plan_id, {})
                data["approvedRevision"] = current.get("revision")
                data["revisionOrigin"] = current.get("origin")
                current_note = view.conn.execute(
                    "SELECT n.body FROM notes n JOIN files f ON n.file_id=f.id "
                    "WHERE f.rel=?",
                    (view.vault_rel(page),),
                ).fetchone()
                if current_note:
                    if block is None:
                        data["html"] = render_markdown(
                            current_note["body"],
                            view,
                            run_app=service.run_app,
                            attached=attached,
                        )
                    data["sourceChanged"] = (
                        current_note["body"].strip() != page.body.strip()
                    )
                data["submissions"] = [
                    {
                        "revision": revision,
                        "decision": entities.decision_id(view, decision),
                        **_revision_item(view, number, decision),
                        "html": render_markdown(
                            revision_text(project_id, revision), view,
                            attached=attachments.revision_files(
                                view, page.doc_id, revision
                            ),
                        ),
                    }
                    for number, (owner, revision) in view.cache["submissions"].items()
                    if owner == plan_id
                    and (decision := view.snapshot.decisions.get(number))
                    and decision.scope in (None, RESEARCH)
                    and decision.status == "proposed"
                ]
                data["versions"] = plan_revise.plan_versions(view, plan_id)
            return _ok("plan", data, view)

    @router.get(f"{api}/projects/{{project_id}}/plans/{{plan_id}}/versions")
    @_guarded("plan versions")
    def plan_versions(
        project_id: str,
        plan_id: str,
        old: str | None = Query(None, alias="from"),
        new: str | None = Query(None, alias="to"),
    ) -> JSONResponse:
        """The approved versions, and with `from` and `to` how two of them differ."""
        with service.view(project_id) as view:
            pair = (old, new) if old and new else None
            data = plan_revise.versions_data(view, plan_id, pair)
            return _ok("plan versions", data, view)

    @router.get(f"{api}/projects/{{project_id}}/plans/{{plan_id}}/bundle")
    @_guarded("plan bundle")
    def bundle(
        project_id: str,
        plan_id: str,
        depth: int = 1,
        sections: str | None = None,
        include_body: bool = False,
        max_bytes: int | None = None,
        cursor: str | None = None,
        refresh: bool = False,
        decision_scope: str | None = None,
    ) -> JSONResponse:
        if depth not in (1, 2):
            raise ResearchError("USAGE_BAD_OPTION", "depth is 1 or 2", exit_code=2)
        chosen = parse_sections(sections)
        with service.view(project_id, refresh) as view:
            data, warnings = build_bundle(
                view,
                plan_id,
                depth=depth,
                include_body=include_body,
                sections=chosen,
                decision_scope=decision_scope,
            )
            total = byte_size(data)
            next_section = None
            if max_bytes is not None:  # the GUI wants it all; agents can bound it
                data, next_section = fit_sections(data, max_bytes, cursor)
            return _ok(
                "plan bundle",
                data,
                view,
                warnings,
                bytes=total,
                truncated=next_section is not None,
                nextCursor=next_section,
                sections=list(data),
            )

    # ---- decisions ------------------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/decisions")
    @_guarded("decisions")
    def decisions(
        project_id: str,
        plan: str | None = None,
        status: str | None = None,
        layer: str | None = None,
        since: str | None = None,
        refresh: bool = False,
        scope: str | None = None,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            rows = entities.list_decisions(
                view, plan=plan, status=status, layer=layer, since=since, scope=scope
            )
            data = {
                "decisions": rows,
                "layers": list(view.profile.decision_layers),
                "plans": [str(p.get("id")) for p in entities.plan_pages(view)],
            }
            if view.snapshot.separated_decisions:
                data["scope"] = scope or RESEARCH
            return _ok("decisions", data, view, total=len(rows))

    @router.get(f"{api}/projects/{{project_id}}/decisions/{{ident}}")
    @_guarded("decision")
    def decision(project_id: str, ident: str, refresh: bool = False) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            data = entities.decision_detail(view, ident, include_body=True)
            item = data["decision"]
            submitted = view.cache.get("submissions", {}).get(item["number"])
            if submitted:
                from difflib import unified_diff

                from expnote.research.model import parse_note
                from expnote.research.workflow import revision_text

                plan_id, sha = submitted
                of_plan = entities.find_plan(view, plan_id).doc_id
                data["submission"] = {
                    "plan": plan_id,
                    "revision": sha,
                    "html": render_markdown(
                        revision_text(project_id, sha), view,
                        attached=attachments.revision_files(view, of_plan, sha),
                    ),
                }
                if proposed := view.cache.get("proposals", {}).get(item["number"]):
                    page = entities.find_plan(view, plan_id)
                    base = proposed.get("baseRevision")
                    data["submission"]["workflow"] = proposed
                    facts = plan_revise.revision_facts(view, item["number"])
                    if facts:
                        data["submission"].update(revise=facts, diff=facts["diff"])
                    elif base:
                        before = parse_note(
                            page.path, page.rel, revision_text(project_id, base)
                        )
                        after = parse_note(
                            page.path, page.rel, revision_text(project_id, sha)
                        )
                        data["submission"]["diff"] = "\n".join(
                            unified_diff(
                                before.body.splitlines(),
                                after.body.splitlines(),
                                fromfile="approved PLAN",
                                tofile="submitted PLAN",
                                lineterm="",
                            )
                        )
            resolver = LinkResolver(view, service.run_app)
            body = item.get("body")
            shown = {
                "run_app": service.run_app,
                "attached": attachments.decision_files(view, item["number"]),
            }
            item["html"] = render_markdown(body, view, **shown) if body else ""
            item["sectionsHtml"] = {
                name: render_markdown(text, view, **shown)
                for name, text in (item.get("sections") or {}).items()
                if text
            }
            for key in ("decisionText", "landsText"):
                if item.get(key):
                    item[key + "Html"] = render_markdown(item[key], view, **shown)
            if item.get("title"):
                item["titleHtml"] = render_topic_inline(
                    item["title"], view, allow_links=False
                )
            if item.get("authorization"):
                item["authorizationHtml"] = render_topic_markdown(
                    item["authorization"], view, attached=shown["attached"]
                )
            if item.get("historicalSource"):
                item["historicalSourceHtml"] = render_markdown(
                    item["historicalSource"], view, **shown
                )
            for ref in data["refsIn"]:
                ref["href"] = resolver.note(ref["stem"]).href
            return _ok("decision", data, view)

    # ---- deviations -----------------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/deviations/{{ident}}")
    @_guarded("deviation show")
    def deviation(project_id: str, ident: str, refresh: bool = False) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            data = entities.deviation_detail(view, ident)
            item = data["deviation"]
            fields = ("experiment", "content", "impact", "disposition", "cards")
            rendered = render_inline_cells(
                [item[f] for f in fields], view, run_app=service.run_app
            )
            item["html"] = dict(zip(fields, rendered, strict=True))
            item["registerSha256"] = view.file_sha256(view.profile.deviation_register)
            return _ok("deviation show", data, view)

    # ---- evidence -------------------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/ev")
    @_guarded("ev")
    def ev_list(
        project_id: str,
        plan: str | None = None,
        status: str | None = None,
        label_state: str | None = None,
        refresh: bool = False,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            if plan:
                entities.find_plan(view, plan)
            rows = [
                entities.ev_item(view, n) for n in entities.notes_of(view, "evidence")
            ]
            rows.sort(key=lambda r: (str(r["plan"]), r["stem"]))
            rows = [
                r
                for r in rows
                if (not plan or r["plan"] == plan)
                and (not status or r["status"] == status)
                and (not label_state or r["labelState"] == label_state)
            ]
            for row in rows:
                # The tile shows the first figure as it was when registered.
                note = view.snapshot.note(fold(row["stem"]))
                if not note or not row["figures"]:
                    continue
                kept = plan_ids.registered_images(view, note)
                attached = attachments.page_files(view, note.doc_id)
                if kept or attached:
                    row["thumbnailUrl"] = note_image_url(
                        view, row["figures"][0], view.source_path(note), kept, attached
                    )
            return _ok(
                "ev",
                {"ev": rows, "display": display_strings(view)},
                view,
                total=len(rows),
            )

    @router.get(f"{api}/projects/{{project_id}}/ev/{{stem}}")
    @_guarded("ev show")
    def ev_show(
        project_id: str,
        stem: str,
        refresh: bool = False,
        annotations: bool = False,
        version: int | None = None,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            data = entities.ev_detail(view, stem)
            note = entities.find_by_id(view, "evidence", stem)
            figures = plan_ids.registered_images(view, note)
            attached = attachments.page_files(view, note.doc_id)
            if annotations:
                html, block = _annotated_html_and_payload(
                    view,
                    "evidence",
                    stem,
                    version=version,
                    run_app=service.run_app,
                    source=view.source_path(note),
                )
                data["ev"]["html"] = html
                data["annotation"] = block
            else:
                data["ev"]["html"] = render_markdown(
                    note.body,
                    view,
                    run_app=service.run_app,
                    source=view.source_path(note),
                    archived=figures,
                    attached=attached,
                )
            data["ev"]["figureUrls"] = [
                note_image_url(view, name, view.source_path(note), figures, attached)
                for name in data["ev"]["figures"]
            ]
            data["attachments"] = attachments.listing(
                view, note.doc_id, version=version
            )
            if view.context.entry.workflow:
                from expnote.research.workflow import identity, recorded_evidence_labels

                state = view.cache["workflow"].get(identity(project_id, note), {})
                labels = recorded_evidence_labels(note, view.profile, state)
                if labels:
                    data["ev"]["recordedLabelsHtml"] = render_markdown(
                        labels,
                        view,
                        run_app=service.run_app,
                        source=view.source_path(note),
                        archived=figures,
                        attached=attached,
                    )
                appendix = entities._linked_note(view, note, "appendix")
                if appendix:
                    data["ev"]["appendixHtml"] = render_markdown(
                        appendix.body,
                        view,
                        run_app=service.run_app,
                        source=view.source_path(appendix),
                        archived=plan_ids.registered_images(view, appendix),
                        attached=attachments.page_files(view, appendix.doc_id),
                    )
            _add_cell_html(
                data["ev"], view, run_app=service.run_app,
                source=view.source_path(note), archived=figures, attached=attached,
            )  # fmt: skip
            data["madeUnder"] = plan_revise.made_under(view, note)
            data["display"] = display_strings(view)
            data["write"] = {"remark": writes.remark_supported(view)}
            return _ok("ev show", data, view)

    # ---- todos, search, check, doctor ------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/todos")
    @_guarded("todos")
    def todos(
        project_id: str,
        owner: str | None = None,
        kind: str | None = None,
        plan: str | None = None,
        source: str = "all",
        include_done: bool = False,
        include_dropped: bool = False,
        refresh: bool = False,
    ) -> JSONResponse:
        if source not in ("derived", "manual", "all"):
            raise ResearchError(
                "USAGE_BAD_OPTION", "source is derived, manual or all", exit_code=2
            )
        if owner not in (None, "user", "agent"):
            raise ResearchError(
                "USAGE_BAD_OPTION", "owner is user or agent", exit_code=2
            )
        with service.view(project_id, refresh) as view:
            items, warnings = all_todos(
                view,
                source=source,
                include_done=include_done,
                include_dropped=include_dropped,
            )
            items = filter_todos(items, owner=owner, kind=kind, plan=plan)
            backend = manual_backend(view)
            data = {
                "todos": items,
                # `store` takes writes; `file` still awaits `todo migrate`.
                "manual": {
                    "backend": backend,
                    "writable": backend != "file",
                    "migrateCommand": "expnote todo migrate --apply"
                    if backend == "file"
                    else None,
                },
            }
            return _ok("todos", data, view, warnings, total=len(items))

    @router.get(f"{api}/projects/{{project_id}}/search")
    @_guarded("search")
    def search(
        project_id: str,
        q: str = "",
        type: str | None = None,  # noqa: A002 - query parameter name
        plan: str | None = None,
        status: str | None = None,
        images: bool = False,
        all_vault: bool = False,
        limit: int = 50,
        cursor: str | None = None,
        refresh: bool = False,
        decision_scope: str | None = None,
    ) -> JSONResponse:
        filters = SearchFilters(
            type, plan, status, None, None, images, all_vault, decision_scope
        )
        with service.view(project_id, refresh) as view:
            found = search_notes(
                view, q, filters, limit=max(1, min(limit, 200)), cursor=cursor
            )
            next_cursor = found.pop("_nextCursor")
            total = found.pop("total")
            resolver = LinkResolver(view, service.run_app)
            for hit in found["hits"]:
                hit["href"] = (
                    None if hit["type"] == "image" else resolver.note(hit["stem"]).href
                )
                prefix = f"{hit['path']}:{hit['line']}: "
                snippet = hit["snippet"]
                has_prefix = snippet.startswith(prefix)
                hit["text"] = snippet[len(prefix) :] if has_prefix else ""
            return _ok("search", found, view, total=total, nextCursor=next_cursor)

    @router.get(f"{api}/projects/{{project_id}}/check")
    @_guarded("check")
    def check(
        project_id: str,
        plan: str | None = None,
        level: str | None = None,
        code: str | None = None,
        refresh: bool = False,
    ) -> JSONResponse:
        levels = _parse_levels(level)
        with service.view(project_id, refresh) as view:
            result = view.checks(plan)
            codes = {c for c in (code or "").split(",") if c}
            data, _ = check_data(result, levels=levels, codes=codes)
            labels = plan_ids.path_labels(view)
            for finding in [*data["findings"], *data["newCodes"]]:
                if label := labels.get(finding["where"]):
                    finding["whereLabel"] = label
            return _ok("check", data, view)

    @router.get(f"{api}/projects/{{project_id}}/doctor")
    @_guarded("doctor")
    def doctor(
        project_id: str, fix_list: bool = False, refresh: bool = False
    ) -> JSONResponse:
        service.ensure_fresh(project_id, refresh)
        checks, meta = run_doctor(project_id, refresh=False)
        return _ok("doctor", doctor_data(checks, fix_list), None, None, **meta)

    # ---- notes and images ---------------------------------------------------------

    @router.get(f"{api}/projects/{{project_id}}/revision/{{sha}}")
    @_guarded("revision")
    def revision(project_id: str, sha: str) -> JSONResponse:
        from expnote.research.model import parse_note
        from expnote.research.refs import refuse_pending_recovery
        from expnote.research.workflow import identity, revision_text

        refuse_pending_recovery(project_id)
        with service.view(project_id) as view:
            known = {rev for _, rev in view.cache.get("submissions", {}).values()}
            files = {}
            owner = None
            for ident, state in view.cache.get("workflow", {}).items():
                reviewed = state.get("reviewedEvidenceRevision")
                if sha in (state.get("revision"), reviewed, *state.get("history", [])):
                    owner = ident
                known.update(
                    (state.get("revision"), state.get("planRevision"), reviewed)
                )
                known.update(state.get("history", []))
                evidence = state.get("archivedEvidence", {})
                files.update(
                    evidence.get(
                        sha,
                        evidence.get(state.get("revision"), {})
                        if sha == reviewed
                        else {},
                    )
                )
                files.update(state.get("revisionImages", {}).get(sha, {}))
            if sha not in known:
                from expnote.research.carriers import stored_revision_known

                if not stored_revision_known(project_id, sha):
                    raise _not_found(f"no published revision {sha!r}")
            text = revision_text(project_id, sha)
            research_dir = view.context.resolved.research_dir
            path = (
                research_dir / "revisions" / (sha + ".md")
                if research_dir is not None
                else Path(sha + ".md")
            )
            parsed = parse_note(path, path.name, text)
            page = next(
                (n for n in view.snapshot.notes if identity(project_id, n) == owner),
                None,
            )
            states = view.cache.get("workflow", {})
            archived = plan_ids.own_figures(
                view,
                files or plan_ids.archived_figures(states, {}, sha),
                page.doc_id if page else None,
            )
            return _ok(
                "revision",
                {
                    "revision": sha,
                    "title": parsed.get("title") or "Research revision",
                    "html": render_markdown(
                        parsed.body, view, run_app=service.run_app,
                        archived=archived,
                        attached=attachments.revision_files(
                            view, page.doc_id if page else None, sha, archived
                        ),
                        archived_first=True,
                    ),
                    "files": files,
                },
                view,
            )

    @router.get(f"{api}/projects/{{project_id}}/revision-file/{{sha}}")
    @_guarded("revision-file")
    def revision_file(project_id: str, sha: str, request: Request):
        with service.view(project_id) as view:
            root = _revisions_root(view)
            if root is None or not re.fullmatch(r"[a-f0-9]{64}", sha):
                raise _not_found("invalid Research revision file")
            for state in view.cache.get("workflow", {}).values():
                for files in _archived_files(state):
                    for name, digest in files.items():
                        if digest != sha:
                            continue
                        path = root / "revisions" / "assets" / sha
                        path = (
                            path
                            if path.is_file()
                            else root / "revisions" / (sha + ".md")
                        )
                        if (
                            path.resolve().is_relative_to(root.resolve())
                            and path.is_file()
                        ):
                            # The URL names the content hash, so it is a
                            # strong validator for exactly these bytes.
                            return _conditional_file_response(
                                path,
                                request,
                                filename=Path(name).name,
                                headers={
                                    "Cache-Control": "private, max-age=60",
                                    "X-Content-Type-Options": "nosniff",
                                },
                                etag=f'"{sha}"',
                            )
            raise _not_found("no published revision file")

    @router.get(f"{api}/projects/{{project_id}}/revision-image/{{sha}}/{{name}}")
    @_guarded("revision-image")
    def revision_image(project_id: str, sha: str, name: str, request: Request):
        with service.view(project_id) as view:
            root = _revisions_root(view)
            if root is None or not re.fullmatch(r"[a-f0-9]{64}", sha):
                raise _not_found("invalid revision image")
            for state in view.cache.get("workflow", {}).values():
                for files in _archived_files(state):
                    if any(
                        Path(key).name == name and expected == sha
                        for key, expected in files.items()
                    ):
                        path = root / "revisions" / "assets" / sha
                        if path.is_file() and path.resolve().is_relative_to(
                            root.resolve()
                        ):
                            return _serve_image(path, name, sha, request)
            raise _not_found("no published revision image")

    @router.get(f"{api}/projects/{{project_id}}/record/{{ident}}")
    @_guarded("record")
    def record(project_id: str, ident: str) -> JSONResponse:
        from expnote.research.workflow import identity

        with service.view(project_id, True) as view:
            candidates = [
                note
                for note in view.snapshot.notes
                if identity(project_id, note) == ident
            ]
            if len(candidates) != 1:
                raise _not_found(f"record {ident!r} is missing or ambiguous")
            note = candidates[0]
            kind = view.snapshot.entity_type(note)
            page = "ev" if kind == "evidence" else "plan" if kind == "plan" else "note"
            arg = plan_ids.page_id(view, note) if page != "note" else None
            return _ok(
                "record",
                {"page": page, "arg": ident if page == "plan" else arg or note.stem},
                view,
            )

    @router.get(f"{api}/projects/{{project_id}}/attachment/{{name:path}}")
    @_guarded("attachment")
    def attachment(project_id: str, name: str, request: Request):
        with service.view(project_id) as view:
            resolved = view.context.resolved
            if not resolved.entry.workflow:
                raise _not_found(
                    "attachments require a split or managed Research project"
                )
            found = find_attachment(view, name)
            if found is None:
                raise _not_found(f"no attachment named {name!r}")
            raw_root = resolved.research_dir or resolved.project_dir
            root = raw_root.resolve()
            raw_path = resolved.physical_path(found[0])
            from expnote.path_guard import PathGuardError, resolve_within
            from expnote.research.index import _is_managed_state

            try:
                rel_from_root = raw_path.relative_to(raw_root)
            except ValueError:
                try:
                    rel_from_root = raw_path.relative_to(root)
                except ValueError:
                    raise _not_found(
                        f"no Research data attachment named {name!r}"
                    ) from None
            try:
                path = resolve_within(root, rel_from_root)
            except PathGuardError:
                raise _not_found(
                    f"no Research data attachment named {name!r}"
                ) from None
            rel_resolved = path.relative_to(root).as_posix()
            if (
                not path.is_file()
                or (
                    resolved.entry.layout == "managed"
                    and (
                        _is_managed_state(found[0])
                        or _is_managed_state(rel_resolved)
                    )
                )
                or path.suffix.lower()
                not in {
                    ".json",
                    ".jsonl",
                    ".csv",
                    ".tsv",
                    ".txt",
                    ".yaml",
                    ".yml",
                    ".npz",
                }
            ):
                raise _not_found(f"no Research data attachment named {name!r}")
            stat_result = path.stat()
            indexed = _indexed_stat(view, found[0])
            etag = (
                f'"{found[1]}"'
                if found[1]
                and indexed == (stat_result.st_size, stat_result.st_mtime_ns)
                else _stat_etag(stat_result)
            )
            return _conditional_file_response(
                path,
                request,
                filename=path.name,
                media_type="application/octet-stream",
                headers={
                    "Cache-Control": "private, max-age=60",
                    "X-Content-Type-Options": "nosniff",
                },
                etag=etag,
            )

    @router.get(f"{api}/projects/{{project_id}}/attachments/{{page}}/{{name:path}}")
    @_guarded("attachments")
    def page_attachment(
        project_id: str, page: str, name: str, request: Request,
        sha256: str | None = None,
    ):  # fmt: skip
        """A file of a page: the live one, or with `sha256` the one it had under that
        name. The name is looked up in the table and never becomes a path."""
        # The hash in the address names the bytes, so they never change under it.
        cache = "max-age=31536000, immutable" if sha256 else "max-age=60"
        with service.view(project_id) as view:
            row = attachments.stored_row(view, page, name, sha256)
            path = row and attachments.blob(view.project_id, row["sha256"])
            if not path:
                raise _not_found(f"no attachment {name!r} of {page!r}")
            filename = Path(row["name"]).name
            if is_image(filename) and row["size"] <= MAX_IMAGE_BYTES:
                return _serve_image(path, filename, row["sha256"], request, cache=cache)
            return _conditional_file_response(
                path,
                request,
                filename=filename,
                media_type=row["media_type"],
                headers={
                    "Cache-Control": f"private, {cache}",
                    "X-Content-Type-Options": "nosniff",
                },
                etag=f'"{row["sha256"]}"',
            )

    @router.get(f"{api}/projects/{{project_id}}/note/{{stem}}")
    @_guarded("note")
    def note(
        project_id: str,
        stem: str,
        refresh: bool = False,
        annotations: bool = False,
        version: int | None = None,
    ) -> JSONResponse:
        with service.view(project_id, refresh) as view:
            page = note_page(view, service.run_app, project_id, stem)
            data = {k: v for k, v in page.items() if not k.startswith("_")}
            shown = page["_effective"].doc_id if page["_effective"] else None
            data["attachments"] = attachments.listing(view, shown, version=version)
            # Only result, analysis and exec-plan notes are annotatable here (a
            # plan and an evidence page have pages of their own); a plain note
            # never opens the annotation store, flag or not.
            note_type = page["note"].get("type")
            doc_kind = (
                KIND_OF_TYPE[note_type] if note_type in _NOTE_PAGE_TYPES else None
            )
            if annotations and doc_kind is not None:
                html, block = _annotated_html_and_payload(
                    view,
                    doc_kind,
                    stem,
                    version=version,
                    run_app=service.run_app,
                    source=view.source_path(page["_effective"])
                    if page["_effective"]
                    else None,
                )
                data["html"] = html
                data["annotation"] = block
            else:
                data["html"] = render_markdown(
                    page["_current"],
                    view,
                    run_app=service.run_app,
                    source=view.source_path(page["_effective"])
                    if page["_effective"]
                    else None,
                    archived=plan_ids.registered_images(view, page["_effective"])
                    if page["_effective"]
                    else None,
                    attached=attachments.page_files(view, shown),
                )
            if page["_revision"] is not None:
                sha = page["_state"]["revision"]
                archived = page["_revision"]["archived"] or (
                    plan_ids.registered_images(view, page["_effective"], sha)
                )
                data["revisionHtml"] = render_markdown(
                    page["_revision"]["body"],
                    view,
                    run_app=service.run_app,
                    source=view.source_path(page["_effective"]),
                    archived=archived,
                    attached=attachments.revision_files(view, shown, sha, archived),
                    archived_first=True,
                )
            return _ok("note", data, view)

    @router.get(f"{api}/projects/{{project_id}}/image/{{name:path}}")
    def image(project_id: str, name: str, request: Request, refresh: bool = False):
        try:
            with service.view(project_id, refresh) as view:
                return _image_response(view, name, request)
        except ResearchError as error:
            return _failure("image", error)

    # ---- project GUI writes ------------------------------------------

    async def gui_write(
        request: Request,
        project_id: str,
        command: str,
        build: Callable[[ProjectView, dict], writes.WritePlan],
    ) -> JSONResponse:
        """Authorize, parse, plan on a fresh view, then dry-run or apply as `gui`."""
        try:
            service.authorize_write(request)
            body = await _json_body(request)
            dry_run = body.get("dryRun", False)
            if not isinstance(dry_run, bool):
                raise _bad_value("dryRun must be true or false")

            def work() -> JSONResponse:
                # `noQuiet` is deliberately never read: the quiet window is CLI-only.
                with service.view(project_id, refresh=True) as view:
                    plan = build(view, body)
                    result = writes.execute_plan(
                        view,
                        plan,
                        command=command,
                        apply=not dry_run,
                        actor=GUI_ACTOR,
                    )
                    if not dry_run:
                        service.invalidate(project_id)
                    return _ok(command, result.data, view, result.warnings)

            return await run_in_threadpool(work)
        except ResearchError as error:
            return _failure(command, error)

    @router.post(f"{api}/projects/{{project_id}}/decisions/{{ident}}/approve")
    async def decision_approve(project_id: str, ident: str, request: Request):
        return await gui_write(
            request, project_id, "decision set", _decision_builder(ident, "confirmed")
        )

    @router.post(f"{api}/projects/{{project_id}}/decisions/{{ident}}/reject")
    async def decision_reject(project_id: str, ident: str, request: Request):
        return await gui_write(
            request, project_id, "decision set", _decision_builder(ident, "rejected")
        )

    @router.post(f"{api}/projects/{{project_id}}/plans/{{plan_id}}/close")
    async def plan_close(project_id: str, plan_id: str, request: Request):
        return await gui_write(
            request, project_id, "plan close", _plan_close_builder(plan_id)
        )

    @router.post(f"{api}/projects/{{project_id}}/plans/{{plan_id}}/withdraw")
    async def withdraw_plan(request: Request, project_id: str, plan_id: str):
        return await gui_write(
            request,
            project_id,
            "plan withdraw",
            _plan_close_builder(plan_id, withdrawn=True),
        )

    @router.post(f"{api}/projects/{{project_id}}/plans/{{plan_id}}/revise")
    async def revise_plan(project_id: str, plan_id: str, request: Request):
        return await gui_write(
            request, project_id, plan_revise.COMMAND, _plan_revise_builder(plan_id)
        )

    @router.post(f"{api}/projects/{{project_id}}/plans/adopt")
    async def plan_adopt(project_id: str, request: Request):
        return await gui_write(request, project_id, "plan adopt", _plan_adopt_builder)

    @router.post(f"{api}/projects/{{project_id}}/deviations/{{ident}}/close")
    async def deviation_close(project_id: str, ident: str, request: Request):
        return await gui_write(
            request, project_id, "deviation close", _deviation_close_builder(ident)
        )

    @router.post(f"{api}/projects/{{project_id}}/ev/{{stem}}/labels")
    async def ev_labels(project_id: str, stem: str, request: Request):
        return await gui_write(
            request, project_id, "ev label set", _labels_builder(stem)
        )

    @router.post(f"{api}/projects/{{project_id}}/res/{{ident}}/review")
    async def res_review(project_id: str, ident: str, request: Request):
        return await gui_write(
            request, project_id, "res review", _res_review_builder(ident)
        )

    @router.post(f"{api}/projects/{{project_id}}/todos")
    async def todo_add(project_id: str, request: Request):
        return await gui_write(request, project_id, "todo add", _todo_add_builder)

    @router.post(f"{api}/projects/{{project_id}}/todos/{{todo_id}}/done")
    async def todo_done(project_id: str, todo_id: str, request: Request):
        return await gui_write(
            request, project_id, "todo done", _todo_done_builder(todo_id)
        )

    @router.post(f"{api}/projects/{{project_id}}/todos/{{todo_id}}/edit")
    async def todo_edit(project_id: str, todo_id: str, request: Request):
        return await gui_write(
            request, project_id, "todo edit", _todo_edit_builder(todo_id)
        )

    @router.post(f"{api}/projects/{{project_id}}/todos/{{todo_id}}/drop")
    async def todo_drop(project_id: str, todo_id: str, request: Request):
        return await gui_write(
            request, project_id, "todo drop", _todo_drop_builder(todo_id)
        )

    from expnote.research.discuss_web import (
        documents_router,
        methodology_router,
        router_for,
        writing_rules_router,
    )

    # The discussions prefix keeps serving pages loaded before the
    # methodology one; both are mounted on this router.
    router.include_router(router_for(service))
    router.include_router(methodology_router(service))
    router.include_router(documents_router(service))
    router.include_router(writing_rules_router(service))
    return router


# ---- GUI write request parsing ----------------------------------------------------


def _bad_value(message: str) -> ResearchError:
    return ResearchError("USAGE_BAD_VALUE", message, exit_code=2)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise _bad_value("the request body is not JSON") from None
    if not isinstance(body, dict):
        raise _bad_value("the request body must be a JSON object")
    return body


def _text(body: dict, key: str, *, required: bool = False) -> str | None:
    value = body.get(key)
    if value is None:
        if required:
            raise _bad_value(f"{key} is required")
        return None
    if not isinstance(value, str):
        raise _bad_value(f"{key} must be text")
    return value


def _expected_sha(body: dict, *, optional: bool = False) -> str | None:
    value = body.get("expectedSha256")
    if value is None and optional:
        return None
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "expectedSha256 (the sha256 the page was read at) is required",
            exit_code=2,
            remediation="reload the page and try again",
        )
    return value


def _version(body: dict) -> int:
    value = body.get("version")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "version (the decision version the page was read at) is required",
            exit_code=2,
            remediation="reload the page and try again",
        )
    return value


def _decision_builder(ident: str, status: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        return writes.plan_decision_set(
            view,
            ident,
            status,
            authorization=_text(body, "note"),
            expected_version=_version(body),
            expected_revision=_text(body, "submission"),
            by_user=True,
            apply=not body.get("dryRun", False),
        )

    return build


def _plan_close_builder(plan_id: str, *, withdrawn: bool = False):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        force = body.get("force", False)
        if not isinstance(force, bool):
            raise _bad_value("force must be true or false")
        return writes.plan_plan_close(
            view,
            plan_id,
            reason=_text(body, "reason", required=True) or "",
            force=force,
            withdrawn=withdrawn,
            authorization=_text(body, "note"),
            by_user=True,
            expected_sha256=_expected_sha(body),
            apply=not body.get("dryRun", False),
        )

    return build


def _plan_revise_builder(plan_id: str):
    """The user's own edit of an approved plan: a proposal, approved with one click."""

    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        from expnote.research.discuss_web import _preview_store
        from expnote.research.document_model import load_document

        with _preview_store(view.project_id) as store:
            page = load_document(view, "plan", plan_id, store=store)
            caps = page.capabilities(store)
        if caps["editLock"] == "config_invalid":
            raise doc_capabilities.deny_edit(caps, plan_id)
        if caps.get("revise") is False:  # the user switched editing off
            raise doc_capabilities.deny_edit({**caps, "editLock": None}, plan_id)
        text = body.get("body")
        if not isinstance(text, str):
            raise _bad_value("body must be text")
        replace = _text(body, "decision")
        return plan_revise.propose(
            view,
            plan_id,
            body=text,
            expected_sha256=_expected_sha(body),
            reason=_text(body, "reason", required=True) or "",
            author="user",
            unaffected=_text(body, "unaffected") or None,
            decision=replace or None,
            replace=bool(replace),
            apply=not body.get("dryRun", False),
            suggest=True,
        )

    return build


def _revision_item(view: ProjectView, number: int, decision) -> dict:
    """A pending `plan revise` proposal: what the approver has to judge, and what the
    Approve and Reject buttons need. Empty for a `plan submit` version."""
    facts = plan_revise.revision_facts(view, number)
    if facts is None:
        return {}
    row = {
        "id": entities.decision_id(view, decision),
        "number": decision.number,
        "status": decision.status,
        "version": decision.version,
        "source": decision.source,
        "submission": facts["submission"],
    }
    return {"revise": facts, "decisionRow": row}


def _plan_adopt_builder(view: ProjectView, body: dict) -> writes.WritePlan:
    return adopt.plan_plan_adopt(
        view,
        _text(body, "note", required=True) or "",
        plan_id=_text(body, "id", required=True) or "",
        title=_text(body, "title") or None,
        expected_sha256=_expected_sha(body),
    )


def _deviation_close_builder(ident: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        return writes.plan_deviation_close(
            view,
            ident,
            disposition=_text(body, "disposition"),
            expected_sha256=_expected_sha(body),
        )

    return build


def _labels_builder(stem: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        raw_rows = body.get("rows", [])
        if not isinstance(raw_rows, list):
            raise _bad_value("rows must be a list")
        rows = []
        for item in raw_rows:
            values = item.get("values") if isinstance(item, dict) else None
            key = item.get("key") if isinstance(item, dict) else None
            if (
                not isinstance(key, str)
                or not isinstance(values, dict)
                or not all(
                    isinstance(k, str) and isinstance(v, str) for k, v in values.items()
                )
            ):
                raise _bad_value("each row needs a key and a {column: text} values map")
            rows.append((key, list(values.items())))
        commit = body.get("commit", False)
        if not isinstance(commit, bool):
            raise _bad_value("commit must be true or false")
        return writes.plan_ev_labels_by_user(
            view,
            stem,
            rows=rows,
            remark=_text(body, "remark"),
            commit=commit,
            expected_sha256=_expected_sha(body),
        )

    return build


def _res_review_builder(ident: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        verdict = _text(body, "verdict", required=True)
        if verdict not in ("pass", "return"):
            raise _bad_value("verdict is pass or return")
        return writes.plan_res_review(
            view,
            ident,
            verdict=verdict,
            deviation_impact=_text(body, "deviationImpact") or None,
            remarks=_text(body, "remarks"),
            by_user=True,
            expected_sha256=_expected_sha(body),
        )

    return build


def _expected_version(body: dict) -> int:
    value = body.get("expectedVersion")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ResearchError(
            "USAGE_MISSING_OPTION",
            "expectedVersion (the TODO version the page was read at) is required",
            exit_code=2,
            remediation="reload the page and try again",
        )
    return value


def _todo_add_builder(view: ProjectView, body: dict) -> writes.WritePlan:
    owner = _text(body, "owner") or "user"
    if owner not in ("user", "agent"):
        raise _bad_value("owner is user or agent")
    return todo_writes.plan_todo_add(
        view,
        _text(body, "text", required=True) or "",
        plan=_text(body, "plan") or None,
        due=_text(body, "due") or None,
        by="user",
        owner=owner,
        source="gui",
    )


def _todo_done_builder(todo_id: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        done = body.get("done")
        if not isinstance(done, bool):
            raise _bad_value("done must be true or false")
        return todo_writes.plan_todo_done(
            view, todo_id, undo=not done, expected_version=_expected_version(body)
        )

    return build


def _todo_edit_builder(todo_id: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        return todo_writes.plan_todo_edit(
            view,
            todo_id,
            text=_text(body, "text"),
            owner=_text(body, "owner"),
            plan=_text(body, "plan"),
            clear_plan=body.get("clearPlan") is True,
            due=_text(body, "due"),
            clear_due=body.get("clearDue") is True,
            expected_version=_expected_version(body),
        )

    return build


def _todo_drop_builder(todo_id: str):
    def build(view: ProjectView, body: dict) -> writes.WritePlan:
        return todo_writes.plan_todo_drop(
            view,
            todo_id,
            reason=_text(body, "reason", required=True) or "",
            expected_version=_expected_version(body),
        )

    return build


def _add_cell_html(ev: dict, view: ProjectView, **images) -> None:
    """Additive inline HTML beside the raw cell text.

    Adds `headerHtml` (both tables), `rowsHtml` (endpoint table) and `keyHtml` /
    `valuesHtml` (label rows).
    """
    for table in (ev.get("endpointTable"), ev.get("labelTable")):
        if table:
            table["headerHtml"] = render_inline_cells(
                table["header"], view, **images
            )
    endpoints = ev.get("endpointTable")
    if endpoints:
        flat = [cell for row in endpoints["rows"] for cell in row]
        html = iter(render_inline_cells(flat, view, **images))
        endpoints["rowsHtml"] = [[next(html) for _ in row] for row in endpoints["rows"]]
    labels = ev.get("labelTable")
    if labels:
        flat = [c for row in labels["rows"] for c in (row["key"], *row["values"])]
        html = iter(render_inline_cells(flat, view, **images))
        for row in labels["rows"]:
            row["keyHtml"] = next(html)
            row["valuesHtml"] = [next(html) for _ in row["values"]]


def _revisions_root(view) -> Path | None:
    """Where a workflow project keeps `revisions/` (assets and texts): the split
    project's state directory, or a managed project's own folder; None for a
    vault project, whose notes carry their own state."""
    resolved = view.context.resolved
    if resolved.research_dir is not None:
        return resolved.research_dir
    if view.context.entry.workflow:
        return resolved.material_dir
    return None


def _not_found(message: str) -> ResearchError:
    return ResearchError("IMAGE_NOT_FOUND", message, exit_code=3)


def _archived_files(state):
    yield from state.get("archivedEvidence", {}).values()
    yield from state.get("revisionImages", {}).values()


def _etag_matches(header_value: str, etag: str) -> bool:
    """Weak comparison for `If-None-Match` (RFC 9110 section 13.1.3)."""
    strong = etag[2:] if etag.startswith("W/") else etag
    for candidate in header_value.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == strong:
            return True
    return False


def _not_modified(request: Request | None, etag: str, stat_result) -> bool:
    """Whether a conditional GET/HEAD can be answered 304 for `etag`/`stat_result`.

    `If-None-Match` decides when present; otherwise `If-Modified-Since` is
    compared at whole-second granularity, as HTTP dates carry no fractions.
    """
    if request is None:
        return False
    if_none_match = request.headers.get("if-none-match")
    if if_none_match is not None:
        return _etag_matches(if_none_match, etag)
    if_modified_since = request.headers.get("if-modified-since")
    if if_modified_since is None or stat_result is None:
        return False
    try:
        since = parsedate_to_datetime(if_modified_since)
    except (TypeError, ValueError):
        return False
    if since is None:
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    return int(stat_result.st_mtime) <= int(since.timestamp())


def _stat_etag(stat_result) -> str:
    return f'W/"{stat_result.st_size}-{stat_result.st_mtime_ns}"'


def _indexed_stat(view: ProjectView, rel: str):
    """`(size, mtime_ns)` the index recorded for `rel`, or None."""
    try:
        row = view.conn.execute(
            "SELECT size, mtime_ns FROM files WHERE rel = ?", (rel,)
        ).fetchone()
    except sqlite3.Error:
        return None
    return (row["size"], row["mtime_ns"]) if row is not None else None


def _conditional_file_response(
    path,
    request: Request | None,
    *,
    media_type=None,
    filename=None,
    headers=None,
    etag=None,
) -> Response:
    """A `FileResponse` that answers conditional requests with 304.

    Starlette serves ranges but does not evaluate `If-None-Match` /
    `If-Modified-Since`, so the stat-based (weak, unless `etag` is given)
    validator is checked here before any body is sent. With `Cache-Control:
    no-cache` callers keep revalidation; the 304 is what it saves.
    """
    stat_result = path.stat()
    resolved_etag = etag if etag is not None else _stat_etag(stat_result)
    merged = dict(headers or {})
    merged.setdefault("ETag", resolved_etag)
    merged.setdefault("Last-Modified", formatdate(stat_result.st_mtime, usegmt=True))
    if _not_modified(request, resolved_etag, stat_result):
        return Response(status_code=304, headers=merged)
    return FileResponse(path, filename=filename, media_type=media_type, headers=merged)


def _image_response(view: ProjectView, name: str, request: Request) -> Response:
    """Serve an indexed image from the vault or the Research project."""
    if (
        not name
        or name.startswith("/")
        or "\\" in name
        or "\x00" in name
        or ".." in name.split("/")
    ):
        raise _not_found("not an image name")
    found = find_attachment(view, name)
    if found is None:
        raise _not_found(f"no image named {name!r}")
    rel, indexed_sha = found
    resolved = view.context.resolved
    try:
        path = resolved.physical_path(rel).resolve(strict=True)
    except OSError:
        raise _not_found(f"image {name!r} is not readable") from None
    roots = {resolved.vault_root.resolve(), resolved.material_dir.resolve()}
    if not path.is_file() or not any(path.is_relative_to(root) for root in roots):
        raise _not_found(f"image {name!r} is not inside the project or vault")
    return _serve_image(
        path, rel, indexed_sha, request, indexed_stat=_indexed_stat(view, rel)
    )


def _serve_image(
    path, filename, indexed_sha, request, *, indexed_stat=None, cache="max-age=60"
):
    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in IMAGE_EXTS:
        raise ResearchError(
            "IMAGE_UNSUPPORTED_TYPE",
            f"{filename!r} is not an image the viewer serves",
            exit_code=2,
        )
    stat_result = path.stat()
    if stat_result.st_size > MAX_IMAGE_BYTES:
        raise ResearchError(
            "IMAGE_TOO_LARGE", f"{filename!r} is larger than 25 MB", exit_code=2
        )
    headers = {
        "Cache-Control": f"private, {cache}",
        "Last-Modified": formatdate(stat_result.st_mtime, usegmt=True),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    }
    # The indexed sha256 is a strong validator only while the file still
    # matches the stat the index recorded for it; an external edit since
    # then (same-size edits included, via mtime_ns) falls through to a
    # fresh hash of the bytes actually served.
    indexed_fresh = indexed_sha is not None and (
        indexed_stat is None
        or indexed_stat == (stat_result.st_size, stat_result.st_mtime_ns)
    )
    if indexed_fresh:
        etag = f'"{indexed_sha}"'
        headers["ETag"] = etag
        if _not_modified(request, etag, stat_result):
            return Response(status_code=304, headers=headers)
        payload = path.read_bytes()
    else:
        payload = path.read_bytes()
        headers["ETag"] = f'"{hashlib.sha256(payload).hexdigest()}"'
        if _not_modified(request, headers["ETag"], stat_result):
            return Response(status_code=304, headers=headers)
    return Response(payload, media_type=IMAGE_TYPES[extension], headers=headers)


_VALID_LANGS = frozenset({"en", "zh", "mixed"})


def _lang_query(request: Request | None) -> str:
    if request is None:
        return ""
    lang = (request.query_params.get("lang") or "").strip().lower()
    return f"?lang={lang}" if lang in _VALID_LANGS else ""


def _settings_hash(rest: str) -> str:
    tail = "/".join(quote(part, safe="") for part in rest.split("/") if part)
    return f"/settings/{tail}" if tail else "/settings"


def build_static_router() -> APIRouter:
    """Static GUI assets under `/research/` (shared by every start mode)."""
    router = APIRouter()
    assets = {p.name: p for p in STATIC_DIR.glob("*") if p.suffix in ASSET_TYPES}

    # `/settings/<group>/<section>` as a path: the page itself is a hash route.
    @router.get("/settings")
    @router.get("/settings/{rest:path}")
    def settings_redirect(request: Request, rest: str = "") -> RedirectResponse:
        return RedirectResponse(f"/{_lang_query(request)}#{_settings_hash(rest)}")

    @router.get("/research/settings")
    @router.get("/research/settings/{rest:path}")
    def research_settings_redirect(
        request: Request, rest: str = ""
    ) -> RedirectResponse:
        query = _lang_query(request)
        return RedirectResponse(f"/research/{query}#{_settings_hash(rest)}")

    def _serve_static(
        prefix: str, directory: Path, media_types: dict[str, str]
    ) -> None:
        files = {
            p.relative_to(directory).as_posix(): p
            for p in directory.rglob("*")
            if p.is_file() and p.suffix in media_types
        }

        def serve_static(path: str, request: Request):
            file = files.get(path)
            if file is None:
                return Response("not found", status_code=404, headers=SECURITY_HEADERS)
            return _conditional_file_response(
                file,
                request,
                media_type=media_types[file.suffix],
                headers={**SECURITY_HEADERS, "Cache-Control": "no-cache"},
            )

        serve_static.__name__ = f"research_{prefix}"
        router.get(f"/research/{prefix}/{{path:path}}")(serve_static)

    _serve_static("katex", STATIC_DIR / "katex", KATEX_TYPES)
    _serve_static("fonts", STATIC_DIR / "fonts", FONT_TYPES)
    _serve_static("mermaid", STATIC_DIR / "mermaid", MERMAID_TYPES)
    _serve_static("panzoom", STATIC_DIR / "panzoom", PANZOOM_TYPES)
    _serve_static("runs", STATIC_DIR / "runs", ASSET_TYPES)
    _serve_static("avatars", STATIC_DIR / "avatars", AVATAR_TYPES)

    @router.get("/research/{asset}")
    def research_asset(asset: str, request: Request):
        path = assets.get(asset)
        if path is None:
            return Response("not found", status_code=404, headers=SECURITY_HEADERS)
        return _conditional_file_response(
            path,
            request,
            media_type=ASSET_TYPES[path.suffix],
            headers={**SECURITY_HEADERS, "Cache-Control": "no-cache"},
        )

    return router


def shell_response(
    request: Request,
    service: ResearchService,
    *,
    entry: str,
    has_workspace: bool,
    has_research: bool,
    current_name: str | None,
) -> HTMLResponse:
    """The one shell document, for `/` and `/research/` alike."""
    # The write token is templated in, never an inline script: the CSP stays as is.
    # Theme attributes and links are read now, per request, never cached.
    page = app_shell.render_shell(
        app_shell.shell_template(STATIC_DIR),
        token=service.write_token,
        bootstrap=app_shell.bootstrap_payload(
            has_workspace=has_workspace,
            has_research=has_research,
            current_name=current_name,
            entry=entry,
        ),
        safe_theme=request.query_params.get("safe_theme") == "1",
    )
    return HTMLResponse(page, headers={**SECURITY_HEADERS, "Cache-Control": "no-store"})


def build_pages_router(service: ResearchService) -> APIRouter:
    """The Research entry page and the deep-link redirect."""
    router = APIRouter()

    @router.get("/research")
    def research_redirect(request: Request) -> RedirectResponse:
        return RedirectResponse(f"/research/{_lang_query(request)}")

    @router.get("/research/")
    def research_index(request: Request) -> HTMLResponse:
        return shell_response(
            request,
            service,
            entry=app_shell.ENTRY_RESEARCH,
            has_workspace=service.run_app,
            has_research=True,
            current_name=service.workspace_name,
        )

    @router.get("/research/p/{rest:path}")
    def research_deep_link(rest: str, request: Request) -> RedirectResponse:
        tail = "/".join(quote(part, safe="") for part in rest.split("/"))
        return RedirectResponse(f"/research/{_lang_query(request)}#/p/{tail}")

    return router


def mount_research(
    app: FastAPI,
    *,
    run_app: bool,
    clock: Callable[[], datetime] | None = None,
    research: bool = True,
    workspace_name: str | None = None,
) -> ResearchService:
    """Add the GUI shell assets and, with `research`, the Research GUI and API.

    Without `research` (a workspace-only server) only what the shell needs is
    mounted: static assets plus the layout and theme endpoints.
    """
    service = ResearchService(run_app=run_app, clock=clock)
    service.workspace_name = workspace_name
    app.state.research = service
    app.include_router(build_static_router())
    if research:
        app.include_router(build_pages_router(service))
        app.include_router(build_router(service))
    else:
        app.include_router(build_shell_router(service))
    return service


def create_research_app(clock: Callable[[], datetime] | None = None) -> FastAPI:
    """An app with the research GUI only (no expnote workspace needed)."""
    app = FastAPI(title="expnote research", docs_url=None, redoc_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.get("/")
    def root(request: Request) -> RedirectResponse:
        return RedirectResponse(f"/research/{_lang_query(request)}")

    @app.get("/api/app/bootstrap")
    def bootstrap() -> JSONResponse:
        return JSONResponse(
            app_shell.bootstrap_payload(
                has_workspace=False,
                has_research=True,
                current_name=None,
                entry=app_shell.ENTRY_RESEARCH,
            ),
            headers={**SECURITY_HEADERS, "Cache-Control": "no-store"},
        )

    mount_research(app, run_app=False, clock=clock)
    return app

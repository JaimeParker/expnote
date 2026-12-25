# ruff: noqa: E501

from __future__ import annotations

import contextlib
import hashlib
import html
import re
import sqlite3
from pathlib import Path
from typing import Annotated, Any

import typer
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from expnote import doc_links, link_rewrite
from expnote.db import (
    append_event,
    now_iso,
    paths_for,
    readonly_transaction,
    row_to_dict,
    transaction,
)
from expnote.doc_charts import (
    DocChartError,
    chart_summary,
    doc_chart_context,
    render_chart,
    resolve_asset,
)
from expnote.links import render_html_run_links
from expnote.research import app_shell, doc_capabilities, runs_docs
from expnote.research.annotation_store import check_version_choice
from expnote.research.document_model import revision_html
from expnote.research.errors import ResearchError
from expnote.research.refs import linked_project_id, project_refs
from expnote.research.render import render_runs_markdown
from expnote.run_media.web import GZipExceptMedia
from expnote.run_templates.web import (
    annotate_rows,
    annotate_run_detail,
    benchmark_template_id,
    status_counts_by_template,
    template_column,
)
from expnote.tensorboard_live import (
    TensorboardLiveError,
    fetch_tensorboard_charts,
    load_cached_tensorboard_chart,
    resolve_tensorboard_dir,
)
from expnote.wandb_live import (
    WandbLiveError,
    clear_wandb_cache,
    fetch_wandb_charts,
    load_cached_wandb_chart,
    parse_wandb_run_url,
    wandb_cache_stats,
)

_STATIC_I18N_DIR = Path(__file__).resolve().parent / "research" / "static"
_I18N_ASSETS = (
    "i18n.js",
    "i18n-common-en.js",
    "i18n-common-zh.js",
    "i18n-common-mixed.js",
    "i18n-runs-en.js",
    "i18n-runs-zh.js",
    "i18n-runs-mixed.js",
    "plotly-locale-zh-cn.js",
)
_I18N_ASSET_SET = frozenset(_I18N_ASSETS)
# Only media a doc may embed leave `doc-assets/`; `charts.json`, `plot.py` and
# data files stay on disk.
_DOC_ASSET_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def _etag_for(body: bytes | str) -> str:
    if isinstance(body, str):
        body = body.encode("utf-8")
    return '"' + hashlib.sha256(body).hexdigest() + '"'


def _etag_matches(header_value: str | None, etag: str) -> bool:
    if not header_value:
        return False
    for candidate in header_value.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


def _conditional_response(
    body: bytes, media_type: str, cache_control: str, request: Request | None, etag: str | None = None
) -> Response:
    etag = etag or _etag_for(body)
    headers = {"ETag": etag, "Cache-Control": cache_control}
    if request is not None and _etag_matches(
        request.headers.get("if-none-match"), etag
    ):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=media_type, headers=headers)


def create_app(
    root: Path,
    state_dir: Path | None = None,
    *,
    research: bool = True,
    workspace_name: str | None = None,
) -> FastAPI:
    from expnote.research.web_routes import (
        mount_research,
        research_available,
        shell_response,
    )

    app = FastAPI(title="expnote", docs_url=None, redoc_url=None)
    app.add_middleware(GZipExceptMedia, minimum_size=1024)
    root = root.resolve()
    state_dir = state_dir.resolve() if state_dir is not None else None
    state_root = state_dir or root / ".expnote"
    cache_dir = state_root / "wandb-cache"
    tensorboard_cache_dir = state_root / "tensorboard-cache"
    # The one shell serves `/` and `/research/`. The research GUI and API are
    # mounted only when asked for and a project is registered; either way the
    # shell assets, layout and theme endpoints are there.
    research_mounted = research and research_available()
    mount_research(
        app, run_app=True, research=research_mounted, workspace_name=workspace_name
    )

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        return shell_response(
            request,
            app.state.research,
            entry=app_shell.ENTRY_ROOT,
            has_workspace=True,
            has_research=research_mounted,
            current_name=workspace_name,
        )

    @app.get("/api/app/bootstrap")
    def api_app_bootstrap() -> JSONResponse:
        return JSONResponse(
            app_shell.bootstrap_payload(
                has_workspace=True,
                has_research=research_mounted,
                current_name=workspace_name,
            ),
            headers={"Cache-Control": "no-store"},
        )

    def workspace_for(ws: str | None) -> tuple[Path, Path | None, str | None]:
        """(root, state_dir, key) for `?ws=`; keys outside the allowlist are 404.

        `key` is None for the current workspace. A key never carries a path: it is
        looked up in the registered, research-linked workspaces on every request.
        """
        if not ws or ws == app_shell.CURRENT:
            return root, state_dir, None
        if not app_shell.valid_key(ws):
            raise HTTPException(status_code=404, detail="Workspace not found")
        try:
            name = app_shell.resolve_key(ws, workspace_name)
        except KeyError:
            raise HTTPException(status_code=404, detail="Workspace not found") from None
        from expnote.workspace import resolve_workspace

        try:
            other = resolve_workspace(workspace=name)
        except (typer.BadParameter, OSError):
            raise HTTPException(status_code=404, detail="Workspace not found") from None
        return other.root, other.workspace_dir, ws

    def linked_matches(kind: str, item_id: str) -> list[tuple[str, str]]:
        """(key, label) of linked workspaces that hold a live run or doc `item_id`."""
        table = "runs" if kind == "run" else "docs"
        found: list[tuple[str, str]] = []
        for item in app_shell.linked_workspaces(workspace_name):
            try:
                other_root, other_dir, _ = workspace_for(item.key)
                with readonly_transaction(other_root, state_dir=other_dir) as conn:
                    hit = conn.execute(
                        f"SELECT 1 FROM {table} WHERE id = ? AND deleted_at IS NULL",
                        (item_id,),
                    ).fetchone()
            except (HTTPException, sqlite3.Error, OSError, FileNotFoundError):
                continue
            if hit:
                found.append((item.key, item.name))
        return found

    @contextlib.contextmanager
    def typed_refs_for(ws: str | None):
        """A request-scoped `ProjectRefs` (the renderer's `typed_refs`, and the
        text of an `![[...]]`), or None for plain rendering.

        It exists only when research is mounted and the workspace being shown is
        linked by exactly one registered research project: with none (or
        several) there is no project to resolve `[[ID]]` against, and the active
        project is never guessed. The project opens on the first `[[ID]]`.
        """
        name = workspace_name
        if ws and ws != app_shell.CURRENT:
            try:
                name = app_shell.resolve_key(ws, workspace_name)
            except KeyError:
                name = None
        if not research_mounted:
            name = None
        with project_refs(name, current_workspace=workspace_name) as linked:
            yield linked

    def detail_in(
        kind: str, item_id: str, ws: str | None, loader: Any
    ) -> dict[str, Any] | JSONResponse:
        return _detail_in(kind, item_id, ws, loader)

    def _detail_in(
        kind: str, item_id: str, ws: str | None, loader: Any
    ) -> dict[str, Any] | JSONResponse:
        """Read a run or doc: the named workspace, else the current one, then the
        linked ones (read-only; two hits are a 409 with the candidates)."""
        w_root, w_dir, key = workspace_for(ws)
        try:
            with (
                typed_refs_for(ws) as typed,
                readonly_transaction(w_root, state_dir=w_dir) as conn,
            ):
                data = loader(
                    conn,
                    item_id,
                    paths_for(w_root, w_dir).state_dir,
                    key,
                    typed_refs=typed,
                )
        except HTTPException as exc:
            if exc.status_code != 404 or ws:
                raise
            matches = linked_matches(kind, item_id)
            if not matches:
                raise
            if len(matches) > 1:
                return JSONResponse(
                    status_code=409,
                    content={
                        "detail": f"{kind.title()} exists in several workspaces",
                        "candidates": [
                            {"key": k, "label": label} for k, label in matches
                        ],
                    },
                )
            key = matches[0][0]
            w_root, w_dir, _ = workspace_for(key)
            with (
                typed_refs_for(key) as typed,
                readonly_transaction(w_root, state_dir=w_dir) as conn,
            ):
                data = loader(
                    conn,
                    item_id,
                    paths_for(w_root, w_dir).state_dir,
                    key,
                    typed_refs=typed,
                )
        if key is not None:
            data = {**_tag_assets(data, kind, key), "workspace_key": key, "readonly": True}
        return data

    plotly_cache: dict[str, Any] = {}

    @app.get("/assets/plotly.min.js")
    def plotly_asset(request: Request = None) -> Response:  # type: ignore[assignment]
        if "body" not in plotly_cache:
            try:
                from plotly.offline.offline import get_plotlyjs
            except ImportError as exc:
                raise HTTPException(status_code=404, detail="Plotly is not installed") from exc
            body = get_plotlyjs()
            plotly_cache["body"] = body.encode("utf-8") if isinstance(body, str) else body
            plotly_cache["etag"] = _etag_for(plotly_cache["body"])
        return _conditional_response(
            plotly_cache["body"],
            "application/javascript",
            "public, max-age=86400",
            request,
            etag=plotly_cache["etag"],
        )

    @app.get("/assets/{name}")
    def i18n_asset(name: str, request: Request = None) -> Response:  # type: ignore[assignment]
        if name not in _I18N_ASSET_SET:
            raise HTTPException(status_code=404, detail="Asset not found")
        asset_path = _STATIC_I18N_DIR / name
        if not asset_path.is_file():
            raise HTTPException(status_code=404, detail="Asset not found")
        return _conditional_response(
            asset_path.read_bytes(),
            "application/javascript",
            "no-cache",
            request,
        )

    @app.get("/api/collections")
    def api_collections() -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return [
                row_to_dict(row)
                for row in conn.execute(
                    """
                    SELECT
                        collections.*,
                        (
                            SELECT COUNT(*) FROM topics
                            WHERE topics.collection_id = collections.id
                                AND topics.deleted_at IS NULL
                        ) AS topic_count,
                        (
                            SELECT COUNT(*) FROM runs
                            JOIN topics ON topics.id = runs.topic_id
                            WHERE topics.collection_id = collections.id
                                AND topics.deleted_at IS NULL
                                AND runs.deleted_at IS NULL
                        ) AS run_count,
                        MAX(
                            collections.updated_at,
                            COALESCE((
                                SELECT MAX(topics.updated_at) FROM topics
                                WHERE topics.collection_id = collections.id
                                    AND topics.deleted_at IS NULL
                            ), ''),
                            COALESCE((
                                SELECT MAX(runs.updated_at) FROM runs
                                JOIN topics ON topics.id = runs.topic_id
                                WHERE topics.collection_id = collections.id
                                    AND topics.deleted_at IS NULL
                                    AND runs.deleted_at IS NULL
                            ), '')
                        ) AS last_activity_at
                    FROM collections
                    WHERE collections.deleted_at IS NULL
                    ORDER BY collections.updated_at DESC, collections.id ASC
                    """
                )
            ]

    @app.get("/api/stats")
    def api_stats() -> dict[str, Any]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            by_status = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT status, COUNT(*) AS count FROM runs
                    WHERE deleted_at IS NULL
                    GROUP BY status
                    ORDER BY count DESC
                    """
                )
            ]
            by_week = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT strftime('%Y-%W', started_at) AS week, COUNT(*) AS count
                    FROM runs
                    WHERE deleted_at IS NULL
                    GROUP BY week
                    ORDER BY week ASC
                    """
                )
            ]
            topics = conn.execute(
                """
                SELECT COUNT(*) FROM topics
                JOIN collections ON collections.id = topics.collection_id
                WHERE topics.deleted_at IS NULL AND collections.deleted_at IS NULL
                """
            ).fetchone()[0]
            return {
                "by_status": by_status,
                "by_week": by_week,
                "topics": topics,
                "by_template_status": status_counts_by_template(conn, state_root),
            }

    @app.get("/api/collections/{collection_id}")
    def api_collection(collection_id: str) -> dict[str, Any]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                "SELECT * FROM collections WHERE id = ? AND deleted_at IS NULL",
                (collection_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Collection not found")
            data = row_to_dict(row)
            data["topics"] = _topics(conn, collection_id, state_root)
            data["docs"] = _docs(conn, collection_id=collection_id)
            return data

    @app.get("/api/collections/{collection_id}/topics")
    def api_collection_topics(collection_id: str) -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            _require_collection(conn, collection_id)
            return _topics(conn, collection_id, state_root)

    @app.get("/api/topics/{topic_id}/runs")
    def api_topic_runs(topic_id: str) -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return _runs(
                conn,
                topic_id=topic_id,
                active_run_ids=_active_run_ids(conn),
                workspace_dir=state_root,
            )

    @app.get("/api/runs")
    def api_runs(
        collection_id: str | None = None,
        topic_id: str | None = None,
        status: str | None = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return _runs(
                conn,
                collection_id=collection_id,
                topic_id=topic_id,
                status=status,
                q=q,
                active_run_ids=_active_run_ids(conn),
                workspace_dir=state_root,
            )

    @app.get("/api/wandb/cache")
    def api_wandb_cache() -> dict[str, int]:
        return wandb_cache_stats(cache_dir)

    @app.delete("/api/wandb/cache")
    def api_clear_wandb_cache() -> dict[str, int]:
        return clear_wandb_cache(cache_dir)

    @app.get("/api/runs/{run_id}")
    def api_run(run_id: str, ws: str | None = None) -> Any:
        def loader(conn, item_id, state, key, *, typed_refs=None):
            return _run_detail(
                conn, item_id, state, key,
                typed_refs=typed_refs, workspace_name=workspace_name,
            )

        return detail_in("run", run_id, ws, loader)

    @app.patch("/api/runs/{run_id}")
    def api_update_run(
        run_id: str,
        payload: Annotated[dict[str, Any], Body()],
    ) -> dict[str, Any]:
        updates = _editable_updates(
            payload,
            allowed_fields={"purpose", "relation", "result", "analysis"},
        )
        expected_updated_at = _expected_updated_at(payload)
        ts = now_iso()
        with transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                """
                SELECT * FROM runs
                WHERE id = ? AND deleted_at IS NULL
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Run not found")
            _check_expected_updated_at(row["updated_at"], expected_updated_at)
            fields = sorted(updates)
            assignments = ", ".join(f"{field} = ?" for field in fields)
            values = [updates[field] for field in fields]
            conn.execute(
                f"UPDATE runs SET {assignments}, updated_at = ? WHERE id = ?",
                (*values, ts, run_id),
            )
            event_row = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            with typed_refs_for(None) as typed:
                data = _run_detail(
                    conn, run_id, state_root, None,
                    typed_refs=typed, workspace_name=workspace_name,
                )
        append_event(root, "run.update", row_to_dict(event_row), state_dir=state_dir)
        return data

    @app.get("/api/runs/{run_id}/wandb")
    def api_run_wandb(
        run_id: str,
        refresh: bool = False,
        cached_only: bool = False,
    ) -> dict[str, Any]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                """
                SELECT id, status, metadata_json
                FROM runs
                WHERE id = ? AND deleted_at IS NULL
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Run not found")
            data = row_to_dict(row)
        url = (data.get("metadata") or {}).get("wandb_url")
        if not url:
            return {
                "available": False,
                "reason": "missing_wandb_url",
                "message": "This run does not have metadata.wandb_url.",
            }
        if cached_only:
            try:
                expected_run_path = parse_wandb_run_url(str(url)).path
            except WandbLiveError as exc:
                return {
                    "available": False,
                    "reason": exc.reason,
                    "message": exc.message,
                }
            cached = load_cached_wandb_chart(
                cache_dir, run_id, expected_run_path=expected_run_path
            )
            if cached is None:
                return {
                    "available": False,
                    "reason": "no_cache",
                    "message": "No cached W&B chart data for this run yet.",
                }
            return cached
        try:
            return fetch_wandb_charts(
                str(url),
                run_id=run_id,
                status=str(data.get("status") or ""),
                cache_dir=cache_dir,
                samples=1000,
                force=refresh,
            )
        except WandbLiveError as exc:
            return {
                "available": False,
                "reason": exc.reason,
                "message": exc.message,
            }

    @app.get("/api/runs/{run_id}/tensorboard")
    def api_run_tensorboard(
        run_id: str,
        samples: Annotated[int, Query(ge=0)] = 0,
        refresh: bool = False,
        cached_only: bool = False,
    ) -> dict[str, Any]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                """
                SELECT id, status, metadata_json
                FROM runs
                WHERE id = ? AND deleted_at IS NULL
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Run not found")
            data = row_to_dict(row)
        path = (data.get("metadata") or {}).get("tensorboard_dir")
        if not path:
            return {
                "available": False,
                "reason": "missing_tensorboard_dir",
                "message": "This run does not have metadata.tensorboard_dir.",
            }
        if cached_only:
            expected_source = str(
                resolve_tensorboard_dir(str(path), run_id=run_id)
            )
            cached = load_cached_tensorboard_chart(
                tensorboard_cache_dir, run_id, expected_source=expected_source
            )
            if cached is None:
                return {
                    "available": False,
                    "reason": "no_cache",
                    "message": "No cached TensorBoard chart data for this run yet.",
                }
            return cached
        try:
            return fetch_tensorboard_charts(
                str(path),
                samples=samples,
                run_id=run_id,
                status=str(data.get("status") or ""),
                cache_dir=tensorboard_cache_dir,
                force=refresh,
            )
        except TensorboardLiveError as exc:
            return {
                "available": False,
                "reason": exc.reason,
                "message": exc.message,
            }

    @app.get("/api/wandb/compare")
    def api_wandb_compare(
        run_id: Annotated[list[str] | None, Query()] = None,
    ) -> dict[str, Any]:
        seen: set[str] = set()
        run_ids = [
            item for item in (run_id or []) if item and not (item in seen or seen.add(item))
        ]
        if not run_ids:
            return {"runs": [], "skipped": [], "errors": []}

        with readonly_transaction(root, state_dir=state_dir) as conn:
            rows = {
                str(row["id"]): row_to_dict(row)
                for row in conn.execute(
                    f"""
                    SELECT id, purpose, status, metadata_json
                    FROM runs
                    WHERE deleted_at IS NULL
                        AND id IN ({",".join("?" for _ in run_ids)})
                    """,
                    run_ids,
                )
            }

        runs: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        errors: list[dict[str, str]] = []
        for item in run_ids:
            row = rows.get(item)
            if row is None:
                errors.append(
                    {
                        "run_id": item,
                        "reason": "run_not_found",
                        "message": "Run not found or deleted.",
                    }
                )
                continue
            url = (row.get("metadata") or {}).get("wandb_url")
            if not url:
                skipped.append(
                    {
                        "run_id": item,
                        "reason": "missing_wandb_url",
                        "message": "This run does not have metadata.wandb_url.",
                    }
                )
                continue
            try:
                data = fetch_wandb_charts(
                    str(url),
                    run_id=item,
                    status=str(row.get("status") or ""),
                    cache_dir=cache_dir,
                    samples=1000,
                )
            except WandbLiveError as exc:
                errors.append(
                    {
                        "run_id": item,
                        "reason": exc.reason,
                        "message": exc.message,
                    }
                )
                continue
            runs.append(
                {
                    "id": item,
                    "purpose": row.get("purpose") or "",
                    "run_path": data["run_path"],
                    "cached": data.get("cached", False),
                    "groups": data["groups"],
                }
            )
        return {"runs": runs, "skipped": skipped, "errors": errors}

    @app.get("/api/docs")
    def api_docs(
        collection_id: str | None = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return _docs(conn, collection_id=collection_id, q=q)

    def project_layer_for(key: str | None) -> dict:
        """The switch overrides of the one project that links this workspace
        (none when there is no such project, or several).

        Read without recovering, migrating or writing the project's store; a
        layer that cannot be read is an `InvalidLayer`, which resolves closed
        (annotating and editing off), never as no overrides."""
        name = workspace_name
        if key and key != app_shell.CURRENT:
            try:
                name = app_shell.resolve_key(key, workspace_name)
            except KeyError:
                name = None
        project_id = _sole_linked_project(name) if research_mounted else None
        if project_id is None:
            return {}
        try:
            return doc_capabilities.read_project_layer(project_id)
        except ResearchError as error:
            return doc_capabilities.InvalidLayer(error.message)
        except (sqlite3.Error, OSError):
            return doc_capabilities.InvalidLayer("the project's store is unreadable")

    def _render_runs_doc_html(conn, doc_id, text, ws_key=None):
        with typed_refs_for(ws_key) as typed:
            return render_doc_markdown(
                text,
                _active_run_ids(conn),
                doc_id=doc_id,
                typed_refs=_workspace_refs(conn, typed, ws_key, workspace_name),
                embed=_workspace_embed(conn, typed, ws_key),
                annotate=True,
            )

    @contextlib.contextmanager
    def _doc_link_resolver(conn, ws_key=None):
        with typed_refs_for(ws_key) as typed:
            yield _workspace_refs(conn, typed, ws_key, workspace_name)

    runs_docs.register_routes(
        app,
        authorize=lambda request: app.state.research.authorize_write(request),
        workspace_for=workspace_for,
        project_layer_for=project_layer_for,
        render_html=_render_runs_doc_html,
        link_resolver=_doc_link_resolver,
    )

    @app.get("/api/docs/{doc_id}")
    def api_doc(doc_id: str, ws: str | None = None, version: int | None = None) -> Any:
        def loader(conn, item_id, state, key, *, typed_refs=None):
            return _doc_detail(
                conn,
                item_id,
                state,
                key,
                typed_refs=typed_refs,
                version=version,
                project_layer=project_layer_for(key),
                workspace_name=workspace_name,
            )

        return detail_in("doc", doc_id, ws, loader)

    def research_error_response(error: ResearchError) -> JSONResponse:
        from expnote.research.web_routes import STATUS_BY_CODE, STATUS_BY_EXIT

        status = (
            STATUS_BY_CODE.get(error.code)
            or STATUS_BY_EXIT.get(error.exit_code)
            or 400
        )
        content: dict[str, Any] = {"detail": error.message, "code": error.code}
        if error.remediation:
            content["remediation"] = error.remediation
        return JSONResponse(content, status_code=status)

    def guard_doc_write(
        request: Request | None, ws: str | None, doc_id: str
    ) -> tuple[Path, Path | None]:
        """The one check every Runs document write passes: the write token and
        origin, then the workspace (an unknown key is a 404, a linked one is
        read-only: 403, never a silent write to the current workspace), then
        the effective `edit` switch. Returns the workspace to write to."""
        if request is not None:
            app.state.research.authorize_write(request)
        w_root, w_dir, key = workspace_for(ws)
        if key is not None:
            raise runs_docs.readonly_workspace(doc_id)
        caps = runs_docs.capabilities(project_layer=project_layer_for(key))
        denied = doc_capabilities.deny_edit(caps, doc_id)
        if denied is not None:
            raise denied
        return w_root, w_dir

    @app.patch("/api/docs/{doc_id}")
    def api_update_doc(
        doc_id: str,
        payload: Annotated[dict[str, Any], Body()],
        request: Request = None,  # type: ignore[assignment]
        ws: str | None = None,
    ) -> Any:
        try:
            w_root, w_dir = guard_doc_write(request, ws, doc_id)
            update_links = payload.get("updateLinks", True)
            if not isinstance(update_links, bool):
                raise HTTPException(
                    status_code=400, detail="updateLinks must be true or false"
                )
            # `mode`: a body change of a document whose annotation sidecar
            # records a version amends it ("amend") or is a new version.
            mode = check_version_choice(payload.get("mode"))
            updates = _editable_updates(
                {
                    k: v
                    for k, v in payload.items()
                    if k not in ("updateLinks", "mode")
                },
                allowed_fields={"title", "body"},
            )
            expected_updated_at = _expected_updated_at(payload)
            try:
                done = runs_docs.edit_doc(
                    w_root,
                    w_dir,
                    doc_id,
                    title=updates.get("title"),
                    body=updates.get("body"),
                    expected_updated_at=expected_updated_at,
                    record="if_tracked",
                    update_links=update_links,
                    workspace_name=workspace_name,
                    mode=mode,
                )
            except ResearchError as error:
                if error.code == "NOT_FOUND":
                    raise HTTPException(status_code=404, detail="Doc not found") from None
                if error.code == "CONFLICT":
                    raise HTTPException(status_code=409, detail=error.message) from None
                raise
        except ResearchError as error:
            return research_error_response(error)
        warnings: list[dict[str, str]] = []
        recorded = runs_docs.version_fields(done["recorded"])
        try:
            append_event(
                w_root,
                "doc.update",
                {**row_to_dict(done["after"]), **recorded},
                state_dir=w_dir,
            )
        except OSError as error:
            warnings.append({"code": "AUDIT_WRITE_FAILED", "message": str(error)})
        links = done.get("links")
        if links is not None:
            warnings.extend(
                link_rewrite.append_events(
                    w_root, w_dir, links["written"], links["plan"]
                )
            )
        with (
            typed_refs_for(None) as typed,
            readonly_transaction(w_root, state_dir=w_dir) as conn,
        ):
            data = _doc_detail(
                conn,
                doc_id,
                paths_for(w_root, w_dir).state_dir,
                None,
                typed_refs=typed,
                project_layer=project_layer_for(None),
                workspace_name=workspace_name,
            )
        data.update(recorded)
        if links is not None:
            data["link_updates"] = links["updates"]
            note = link_rewrite.outside_warning(
                links["updates"]["outside"], links["updates"]["from"]
            )
            if note:
                warnings.append({"code": "LINKS_OUTSIDE", "message": note})
        if warnings:
            data["warnings"] = warnings
        return data

    def doc_context(doc_id: str, ws: str | None):
        w_root, w_dir, key = workspace_for(ws)
        with readonly_transaction(w_root, state_dir=w_dir) as conn:
            _require_doc(conn, doc_id)
        return doc_chart_context(w_dir or w_root / ".expnote", doc_id), key

    @app.get("/api/docs/{doc_id}/charts")
    def api_doc_charts(doc_id: str, ws: str | None = None) -> dict[str, Any]:
        context, _ = doc_context(doc_id, ws)
        return chart_summary(context)

    @app.get("/api/docs/{doc_id}/charts/{chart_id}")
    def api_doc_chart(doc_id: str, chart_id: str, ws: str | None = None) -> dict[str, Any]:
        context, key = doc_context(doc_id, ws)
        data = render_chart(context, chart_id, read_only=key is not None)
        if key and isinstance(data.get("png_url"), str):
            data = {**data, "png_url": f"{data['png_url']}?ws={key}"}
        return data

    @app.post("/api/docs/{doc_id}/charts/{chart_id}/refresh")
    def api_refresh_doc_chart(
        doc_id: str,
        chart_id: str,
        request: Request = None,  # type: ignore[assignment]
        ws: str | None = None,
    ) -> Any:
        try:
            w_root, w_dir = guard_doc_write(request, ws, doc_id)
        except ResearchError as error:
            return research_error_response(error)
        with readonly_transaction(w_root, state_dir=w_dir) as conn:
            _require_doc(conn, doc_id)
        return render_chart(
            doc_chart_context(paths_for(w_root, w_dir).state_dir, doc_id),
            chart_id,
            refresh=True,
        )

    @app.get("/api/docs/{doc_id}/assets/{asset_path:path}")
    def api_doc_asset(doc_id: str, asset_path: str, ws: str | None = None) -> FileResponse:
        context, _ = doc_context(doc_id, ws)
        try:
            path = resolve_asset(context, asset_path)
        except DocChartError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        media_type = _DOC_ASSET_TYPES.get(path.suffix.lower())
        if media_type is None:
            raise HTTPException(status_code=404, detail="asset not found")
        if not path.exists() or not path.is_file():
            raise HTTPException(status_code=404, detail="asset not found")
        return FileResponse(
            path,
            media_type=media_type,
            headers={
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/benchmarks")
    def api_benchmarks() -> list[dict[str, Any]]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            return [
                row_to_dict(row)
                for row in conn.execute(
                    """
                    SELECT * FROM benchmarks
                    WHERE deleted_at IS NULL
                    ORDER BY updated_at DESC, id DESC
                    """
                )
            ]

    @app.get("/api/benchmarks/{benchmark_id}")
    def api_benchmark(benchmark_id: str) -> dict[str, Any]:
        with readonly_transaction(root, state_dir=state_dir) as conn:
            row = conn.execute(
                "SELECT * FROM benchmarks WHERE id = ? AND deleted_at IS NULL",
                (benchmark_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Benchmark not found")
            data = row_to_dict(row)
            data["tasks"] = [
                row_to_dict(task_row)
                for task_row in conn.execute(
                    """
                    SELECT * FROM benchmark_tasks
                    WHERE benchmark_id = ? AND deleted_at IS NULL
                    ORDER BY position ASC, created_at ASC
                    """,
                    (benchmark_id,),
                )
            ]
            data["algos"] = [
                row_to_dict(algo_row)
                for algo_row in conn.execute(
                    """
                    SELECT * FROM benchmark_algos
                    WHERE benchmark_id = ? AND deleted_at IS NULL
                    ORDER BY position ASC, created_at ASC
                    """,
                    (benchmark_id,),
                )
            ]
            active_run_ids = _active_run_ids(conn)
            data["cells"] = [
                _render_doc_run_text_fields(row_to_dict(cell_row), active_run_ids)
                for cell_row in conn.execute(
                    """
                    SELECT
                        benchmark_cells.task_id,
                        benchmark_cells.algo_id,
                        benchmark_cells.run_id,
                        runs.status,
                        runs.result,
                        runs.purpose,
                        topics.title AS topic_title,
                        collections.title AS collection_title
                    FROM benchmark_cells
                    JOIN runs ON runs.id = benchmark_cells.run_id
                    JOIN topics ON topics.id = runs.topic_id
                    JOIN collections ON collections.id = topics.collection_id
                    WHERE benchmark_cells.benchmark_id = ?
                        AND benchmark_cells.deleted_at IS NULL
                        AND runs.deleted_at IS NULL
                    """,
                    (benchmark_id,),
                )
            ]
            data["template_id"] = benchmark_template_id(conn, benchmark_id, state_root)
            return data

    from expnote.ext_web import ExtContext, mount_extensions

    mount_extensions(
        app, ExtContext(root, state_dir, state_root, workspace_for, workspace_name)
    )
    return app


_ASSET_URL = re.compile(r'(/api/docs/[^/"\']+/assets/[^"\'<>\s]+)')


def _tag_assets(data: dict[str, Any], kind: str, key: str) -> dict[str, Any]:
    """Point a linked workspace doc's embedded assets back at that workspace."""
    if kind != "doc":
        return data
    out = dict(data)
    for field in ("body_html",):
        if isinstance(out.get(field), str):
            out[field] = _ASSET_URL.sub(lambda m: f"{m.group(1)}?ws={key}", out[field])
    return out


def _sole_linked_project(workspace_name: str | None) -> str | None:
    """Id of the one registered research project that links this workspace."""
    return linked_project_id(workspace_name)


def render_markdown(
    text: str,
    active_run_ids: set[str] | None = None,
    *,
    doc_id: str | None = None,
    typed_refs=None,
) -> str:
    """Run analysis prose: the shared Markdown engine, `runs_doc` profile."""
    return render_runs_markdown(
        text, active_run_ids, doc_id=doc_id, typed_refs=typed_refs
    )


def render_doc_markdown(
    text: str,
    active_run_ids: set[str] | None = None,
    *,
    doc_id: str | None = None,
    typed_refs=None,
    embed=None,
    annotate: bool = False,
) -> str:
    """Doc body: as `render_markdown`; `{{chart:id}}` lines become chart sections
    and a line holding only `![[target]]` shows `embed(target)` in a block.

    `annotate` carries the block metadata an annotation anchors to."""
    return render_runs_markdown(
        text,
        active_run_ids,
        doc_id=doc_id,
        typed_refs=typed_refs,
        embed=embed,
        annotate=annotate,
    )


def render_inline_text(text: str, active_run_ids: set[str] | None = None) -> str:
    escaped = html.escape(text or "")
    linked = render_html_run_links(escaped, active_run_ids or set())
    return linked.replace("\n", "<br>")


def _run_detail(
    conn: sqlite3.Connection,
    run_id: str,
    workspace_dir: Path | None = None,
    ws_key: str | None = None,
    *,
    typed_refs=None,
    workspace_name: str | None = None,
) -> dict[str, Any]:
    row = conn.execute(
        f"""
        SELECT runs.*, topics.title AS topic_title, topics.collection_id,
            collections.title AS collection_title, {template_column(conn)} AS template
        FROM runs
        JOIN topics ON topics.id = runs.topic_id
        JOIN collections ON collections.id = topics.collection_id
        WHERE runs.id = ? AND runs.deleted_at IS NULL
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Run not found")
    active_run_ids = _active_run_ids(conn)
    data = _render_run_text_fields(row_to_dict(row), active_run_ids)
    data["analysis_html"] = render_markdown(
        str(data.get("analysis") or ""),
        active_run_ids,
        typed_refs=_workspace_refs(conn, typed_refs, ws_key, workspace_name),
    )
    data["artifacts"] = [
        row_to_dict(artifact)
        for artifact in conn.execute(
            """
            SELECT * FROM artifacts
            WHERE run_id = ? AND deleted_at IS NULL
            ORDER BY created_at DESC, id DESC
            """,
            (run_id,),
        )
    ]
    data["relations"] = [
        row_to_dict(rel)
        for rel in conn.execute(
            """
            SELECT * FROM relations
            WHERE src_run_id = ? AND deleted_at IS NULL
            ORDER BY created_at DESC, id DESC
            """,
            (run_id,),
        )
    ]
    data["docs"] = _docs(conn, run_id=run_id)
    return annotate_run_detail(data, workspace_dir, ws_key)


def _doc_detail(
    conn: sqlite3.Connection,
    doc_id: str,
    workspace_dir: Path | None = None,
    ws_key: str | None = None,
    *,
    typed_refs=None,
    version: int | None = None,
    project_layer: dict | None = None,
    workspace_name: str | None = None,
) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT docs.*, collections.title AS collection_title
        FROM docs JOIN collections ON collections.id = docs.collection_id
        WHERE docs.id = ? AND docs.deleted_at IS NULL
        """,
        (doc_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Doc not found")
    active_run_ids = _active_run_ids(conn)
    data = row_to_dict(row)
    shown = str(data.get("body") or "")
    refs = _workspace_refs(conn, typed_refs, ws_key, workspace_name)

    def render(text):
        return render_doc_markdown(
            text,
            active_run_ids,
            doc_id=doc_id,
            typed_refs=refs,
            embed=_workspace_embed(conn, typed_refs, ws_key),
            annotate=workspace_dir is not None,
        )

    if workspace_dir is not None:
        # Annotations live in the workspace's own sidecar; reading never
        # creates it. A historical version shows its recorded text, in `body`
        # and `body_html` alike, and a version that was never recorded is a 404.
        try:
            with runs_docs.open_readonly(workspace_dir) as store:
                if version is not None:
                    shown = runs_docs.shown_text(store, data, version)
                    data["body"] = shown
                data["annotation"] = runs_docs.annotation_payload(
                    store,
                    data,
                    readonly=ws_key is not None,
                    project_layer=project_layer,
                    version=version,
                )
                # The earlier revisions of the shown version that its
                # annotations were made on (an amendment fixed it since).
                data["annotation"]["revisionHtml"] = revision_html(
                    store, data["annotation"], render
                )
        except ResearchError as error:
            if error.code == "NOT_FOUND":
                raise HTTPException(status_code=404, detail=error.message) from None
            raise
        data["capabilities"] = data["annotation"]["capabilities"]
    data["body_html"] = render(shown)
    data["runs"] = _doc_runs(conn, doc_id, active_run_ids=active_run_ids)
    # Where this doc links to, and who links here (schema 8 `doc_links`), the
    # unplaced ones answered by the resolver that rendered the page above.
    # A historical `?version=N` parses its recorded text rather than current links.
    data["links"] = (
        doc_links.links_for_body(conn, shown, refs)
        if version is not None
        else doc_links.doc_outgoing_links(conn, doc_id, refs)
    )
    data["backlinks"] = doc_links.doc_backlinks(conn, doc_id)
    return data


def _workspace_refs(
    conn: sqlite3.Connection,
    typed_refs,
    ws_key: str | None,
    workspace_name: str | None,
):
    """The `[[...]]` resolver of a rendered body: this workspace's own docs,
    benchmarks and collections first (so it works with no research project at
    all), then the project's typed references when there is one."""
    return doc_links.chain_refs(
        doc_links.local_ref_resolver(
            conn, ws_key=ws_key, workspace_name=workspace_name
        ),
        typed_refs,
    )


def _workspace_embed(conn: sqlite3.Connection, typed_refs, ws_key: str | None):
    """`embed(target) -> EmbedSource | None` for `![[target]]` in a doc body: a
    doc of this workspace first (by id or unique title), then the linked project's
    documents and notes. Runs, benchmarks and collections are not text."""
    from expnote.research.render import EmbedSource

    def embed(target: str):
        found = doc_links.resolve_target(conn, target)
        if found.kind == "doc":
            row = conn.execute(
                "SELECT title, body FROM docs WHERE id = ? AND deleted_at IS NULL",
                (found.id,),
            ).fetchone()
            if row is not None:
                return EmbedSource(
                    row[0] or found.id,
                    doc_links.hash_for("doc", found.id, ws_key),
                    row[1] or "",
                    doc_id=found.id,
                )
        if found.resolution == "missing" and hasattr(typed_refs, "embed"):
            return typed_refs.embed(target)
        return None

    return embed


def _editable_updates(
    payload: dict[str, Any], *, allowed_fields: set[str]
) -> dict[str, str]:
    allowed_keys = allowed_fields | {"expected_updated_at"}
    extra = sorted(set(payload) - allowed_keys)
    if extra:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported fields: {', '.join(extra)}",
        )
    updates = {field: payload[field] for field in allowed_fields if field in payload}
    if not updates:
        raise HTTPException(status_code=400, detail="No editable fields provided")
    invalid = sorted(field for field, value in updates.items() if not isinstance(value, str))
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"Editable fields must be strings: {', '.join(invalid)}",
        )
    return updates


def _expected_updated_at(payload: dict[str, Any]) -> str:
    value = payload.get("expected_updated_at")
    if not isinstance(value, str) or not value:
        raise HTTPException(
            status_code=400,
            detail="expected_updated_at is required",
        )
    return value


def _check_expected_updated_at(current: str, expected: str) -> None:
    if current != expected:
        raise HTTPException(
            status_code=409,
            detail="Record changed since it was loaded. Refresh before saving.",
        )


def _require_collection(conn: sqlite3.Connection, collection_id: str) -> None:
    row = conn.execute(
        "SELECT id FROM collections WHERE id = ? AND deleted_at IS NULL", (collection_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Collection not found")


def _require_doc(conn: sqlite3.Connection, doc_id: str) -> None:
    row = conn.execute(
        "SELECT id FROM docs WHERE id = ? AND deleted_at IS NULL", (doc_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Doc not found")


def _topics(
    conn: sqlite3.Connection, collection_id: str, workspace_dir: Path | None = None
) -> list[dict[str, Any]]:
    rows = [
        row_to_dict(row)
        for row in conn.execute(
            """
            SELECT topics.*, collections.title AS collection_title
            FROM topics JOIN collections ON collections.id = topics.collection_id
            WHERE topics.collection_id = ?
                AND topics.deleted_at IS NULL
                AND collections.deleted_at IS NULL
            ORDER BY topics.created_at DESC, topics.title DESC
            """,
            (collection_id,),
        )
    ]
    return annotate_rows(rows, workspace_dir)


def _runs(
    conn: sqlite3.Connection,
    *,
    collection_id: str | None = None,
    topic_id: str | None = None,
    status: str | None = None,
    q: str | None = None,
    active_run_ids: set[str] | None = None,
    workspace_dir: Path | None = None,
) -> list[dict[str, Any]]:
    clauses = ["runs.deleted_at IS NULL", "topics.deleted_at IS NULL"]
    params: list[Any] = []
    if collection_id is not None:
        clauses.append("topics.collection_id = ?")
        params.append(collection_id)
    if topic_id is not None:
        clauses.append("runs.topic_id = ?")
        params.append(topic_id)
    if status is not None:
        clauses.append("runs.status = ?")
        params.append(status)
    if q:
        clauses.append(
            "(runs.id LIKE ? OR runs.purpose LIKE ? OR runs.result LIKE ? "
            "OR runs.analysis LIKE ? OR runs.metadata_json LIKE ?)"
        )
        like = f"%{q}%"
        params.extend([like, like, like, like, like])
    where = " AND ".join(clauses)
    active_run_ids = active_run_ids or set()
    rows = [
        _render_run_text_fields(row_to_dict(row), active_run_ids)
        for row in conn.execute(
            f"""
            SELECT runs.*, topics.title AS topic_title, topics.collection_id,
                collections.title AS collection_title, {template_column(conn)} AS template
            FROM runs
            JOIN topics ON topics.id = runs.topic_id
            JOIN collections ON collections.id = topics.collection_id
            WHERE {where}
            ORDER BY runs.started_at DESC, runs.id DESC
            LIMIT 500
            """,
            params,
        )
    ]
    return annotate_rows(rows, workspace_dir)


def _docs(
    conn: sqlite3.Connection,
    *,
    collection_id: str | None = None,
    run_id: str | None = None,
    q: str | None = None,
) -> list[dict[str, Any]]:
    clauses = ["docs.deleted_at IS NULL", "collections.deleted_at IS NULL"]
    params: list[Any] = []
    joins = "JOIN collections ON collections.id = docs.collection_id"
    if collection_id is not None:
        clauses.append("docs.collection_id = ?")
        params.append(collection_id)
    if run_id is not None:
        joins += " JOIN doc_runs ON doc_runs.doc_id = docs.id"
        clauses.append("doc_runs.run_id = ?")
        clauses.append("doc_runs.deleted_at IS NULL")
        params.append(run_id)
    if q:
        clauses.append("(docs.id LIKE ? OR docs.title LIKE ? OR docs.body LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    where = " AND ".join(clauses)
    return [
        row_to_dict(row)
        for row in conn.execute(
            f"""
            SELECT docs.*, collections.title AS collection_title
            FROM docs {joins}
            WHERE {where}
            ORDER BY docs.updated_at DESC, docs.id DESC
            LIMIT 500
            """,
            params,
        )
    ]


def _doc_runs(
    conn: sqlite3.Connection,
    doc_id: str,
    *,
    active_run_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    active_run_ids = active_run_ids or set()
    return [
        _render_doc_run_text_fields(row_to_dict(row), active_run_ids)
        for row in conn.execute(
            """
            SELECT doc_runs.*, runs.status, runs.purpose, runs.relation, runs.result,
                topics.title AS topic_title, topics.collection_id
            FROM doc_runs
            JOIN runs ON runs.id = doc_runs.run_id
            JOIN topics ON topics.id = runs.topic_id
            WHERE doc_runs.doc_id = ?
                AND doc_runs.deleted_at IS NULL
                AND runs.deleted_at IS NULL
            ORDER BY doc_runs.position ASC, doc_runs.created_at ASC
            """,
            (doc_id,),
        )
    ]


def _active_run_ids(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row["id"])
        for row in conn.execute("SELECT id FROM runs WHERE deleted_at IS NULL")
    }


def _render_run_text_fields(
    row: dict[str, Any], active_run_ids: set[str]
) -> dict[str, Any]:
    for field in ("purpose", "relation", "result"):
        row[f"{field}_html"] = render_inline_text(str(row.get(field) or ""), active_run_ids)
    return row


def _render_doc_run_text_fields(
    row: dict[str, Any], active_run_ids: set[str]
) -> dict[str, Any]:
    for field in ("role", "note", "purpose", "result"):
        row[f"{field}_html"] = render_inline_text(str(row.get(field) or ""), active_run_ids)
    return row

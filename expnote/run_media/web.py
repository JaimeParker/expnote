"""Artifact file/info/rows router (contract 6.2).

The client names a registered artifact id, never a path. Every failure of the
confinement rules (6.3) is the same `404 {"detail": "Not found"}`.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.gzip import GZipMiddleware

from expnote.db import readonly_transaction
from expnote.run_media import rows as rows_module
from expnote.run_media.hashing import sha256_file
from expnote.run_media.serve import (
    NotServable,
    file_response,
    iso_mtime,
    locate,
    media_kind,
    mime_for,
)

if TYPE_CHECKING:
    from expnote.ext_web import ExtContext

_JSON_HEADERS = {
    "Cache-Control": "private, no-cache",
    "X-Content-Type-Options": "nosniff",
}


_FILE_ROUTE = re.compile(r"^/api/runs/[^/]+/artifacts/[^/]+/file$")


class GZipExceptMedia(GZipMiddleware):
    """gzip for the API, never for an artifact's bytes.

    The file route serves the stored bytes: `Content-Length` and the
    `Content-Range` of a 206 count those bytes (a gzipped partial response
    would break seeking and drop `Content-Length`), and media is already
    compressed."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _FILE_ROUTE.match(scope["path"]):
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Not found")


def build_router(ctx: ExtContext) -> APIRouter:
    router = APIRouter()

    def artifact_row(
        run_id: str, artifact_id: str, ws: str | None
    ) -> tuple[dict[str, Any], Path, Path | None]:
        """(artifact row, workspace root, workspace dir); 404 for any miss."""
        try:
            root, state_dir, _ = ctx.workspace_for(ws)
        except HTTPException:
            raise _not_found() from None
        try:
            with readonly_transaction(root, state_dir=state_dir) as conn:
                row = conn.execute(
                    """
                    SELECT artifacts.* FROM artifacts
                    JOIN runs ON runs.id = artifacts.run_id
                    WHERE artifacts.id = ? AND artifacts.run_id = ?
                        AND artifacts.deleted_at IS NULL AND runs.deleted_at IS NULL
                    """,
                    (artifact_id, run_id),
                ).fetchone()
        except (sqlite3.Error, OSError):
            raise _not_found() from None
        if row is None:
            raise _not_found()
        return dict(row), root, state_dir

    @router.api_route(
        "/api/runs/{run_id}/artifacts/{artifact_id}/file", methods=["GET", "HEAD"]
    )
    def artifact_file(
        request: Request,
        run_id: str,
        artifact_id: str,
        path: str | None = None,
        ws: str | None = None,
    ) -> Response:
        row, root, state_dir = artifact_row(run_id, artifact_id, ws)
        try:
            found = locate(str(row["uri"]), path, root, state_dir)
            mime = mime_for(found.path)
            if mime is None:
                raise NotServable
            return file_response(
                found.path, mime, request.headers, head=request.method == "HEAD"
            )
        except NotServable:
            raise _not_found() from None

    @router.get("/api/runs/{run_id}/artifacts/{artifact_id}/info")
    def artifact_info(
        run_id: str,
        artifact_id: str,
        path: str | None = None,
        verify: int = 0,
        ws: str | None = None,
    ) -> JSONResponse:
        """`kind` is the media class (`image`, `video`, `pdf`) of an allowlisted
        extension and null for anything else (a bag, a log: a file chip)."""
        row, root, state_dir = artifact_row(run_id, artifact_id, ws)
        try:
            found = locate(str(row["uri"]), path, root, state_dir, must_exist=False)
        except NotServable:
            raise _not_found() from None
        mime = mime_for(found.path)
        recorded = row.get("sha256") or None
        data: dict[str, Any] = {
            "exists": found.exists,
            "size": None,
            "mtime": None,
            "mime": mime,
            "kind": media_kind(mime),
            "sha256": recorded,
        }
        if found.exists:
            try:
                info = found.path.stat()
            except OSError:
                raise _not_found() from None
            data["size"] = info.st_size
            data["mtime"] = iso_mtime(info.st_mtime_ns)
            if verify and recorded:
                data["hash_ok"] = _hash_ok(found.path, info.st_size, row)
        return JSONResponse(data, headers=_JSON_HEADERS)

    @router.get("/api/runs/{run_id}/artifacts/{artifact_id}/rows")
    def artifact_rows(
        run_id: str,
        artifact_id: str,
        offset: int = Query(0, ge=0),
        limit: int = Query(rows_module.DEFAULT_LIMIT, ge=1),
        path: str | None = None,
        ws: str | None = None,
    ) -> JSONResponse:
        row, root, state_dir = artifact_row(run_id, artifact_id, ws)
        try:
            found = locate(str(row["uri"]), path, root, state_dir)
            if found.path.suffix.lower() not in rows_module.EXTENSIONS:
                raise NotServable
        except NotServable:
            raise _not_found() from None
        try:
            data = rows_module.read_rows(found.path, offset, limit)
        except rows_module.TooLarge:
            raise HTTPException(status_code=413, detail="Too large") from None
        except rows_module.Unreadable:
            raise HTTPException(status_code=422, detail="Unreadable") from None
        except OSError:
            raise _not_found() from None
        return JSONResponse(data, headers=_JSON_HEADERS)

    return router


def _hash_ok(path: Path, size: int, row: dict[str, Any]) -> bool:
    """The recorded digest (and size, when recorded) still match the file."""
    recorded_size = row.get("size_bytes")
    if recorded_size is not None and recorded_size != size:
        return False
    try:
        actual, _ = sha256_file(path)
    except OSError:
        return False
    return actual == str(row["sha256"]).lower()

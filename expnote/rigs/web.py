"""Read-only `/api/rigs` router (contract 7.3). Rigs are written by the CLI."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from expnote.db import readonly_transaction
from expnote.rigs import store

if TYPE_CHECKING:
    from expnote.ext_web import ExtContext


def build_router(ctx: ExtContext) -> APIRouter:
    router = APIRouter()

    def read(ws: str | None, query: Any) -> Any:
        """Run `query(conn)` read-only; a missing rig or revision is a 404."""
        root, state_dir, _ = ctx.workspace_for(ws)
        try:
            with readonly_transaction(root, state_dir=state_dir) as conn:
                if not store.tables_exist(conn):
                    return query(None)
                return query(conn)
        except store.RigNotFound:
            raise HTTPException(status_code=404, detail="Rig not found") from None
        except sqlite3.Error:
            raise HTTPException(status_code=404, detail="Rig not found") from None

    @router.get("/api/rigs")
    def api_rigs(ws: str | None = None) -> list[dict[str, Any]]:
        return read(ws, lambda conn: [] if conn is None else store.list_rigs(conn))

    @router.get("/api/rigs/{rig_id}")
    def api_rig(rig_id: str, ws: str | None = None) -> dict[str, Any]:
        def query(conn: sqlite3.Connection | None) -> dict[str, Any]:
            if conn is None:
                raise store.RigNotFound(rig_id)
            return store.rig_head(conn, rig_id)

        return read(ws, query)

    @router.get("/api/rigs/{rig_id}/revisions/{rev}")
    def api_rig_revision(
        rig_id: str, rev: int, ws: str | None = None
    ) -> dict[str, Any]:
        def query(conn: sqlite3.Connection | None) -> dict[str, Any]:
            if conn is None:
                raise store.RigNotFound(rig_id)
            view = store.show_rig(conn, rig_id, rev)
            return {
                "id": view["id"],
                "rev": view["rev"],
                "content_hash": view["content_hash"],
                "note": view["note"],
                "created_at": view["revision_created_at"],
                "content": view["content"],
            }

        return read(ws, query)

    return router

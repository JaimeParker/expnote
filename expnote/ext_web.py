"""Web extension hook (run-templates contract section 8.1).

`web.create_app` calls `mount_extensions` once, at the end. Each lane returns
its router from `build_router(ctx)`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI


@dataclass(frozen=True)
class ExtContext:
    root: Path
    state_dir: Path | None
    state_root: Path
    # `?ws=` key -> (root, state_dir, key); raises a 404 for a bad key.
    workspace_for: Callable[[str | None], tuple[Path, Path | None, str | None]]
    workspace_name: str | None


def mount_extensions(app: FastAPI, ctx: ExtContext) -> None:
    from expnote.rigs import web as rigs_web
    from expnote.run_media import web as run_media_web
    from expnote.run_templates import web as run_templates_web

    for module in (run_templates_web, rigs_web, run_media_web):
        app.include_router(module.build_router(ctx))

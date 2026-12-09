"""ProjectView: one refreshed, read-only look at a project (used by all reads)."""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from expnote.research.index import (
    IndexReader,
    ensure_index,
    memory_index,
    project_rel,
    snapshot_from_index,
)
from expnote.research.model import Note
from expnote.research.registry import ProjectContext, open_project
from expnote.research.snapshot import VaultSnapshot


@dataclasses.dataclass
class ProjectView:
    context: ProjectContext
    snapshot: VaultSnapshot
    index: IndexReader
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    cache: dict = dataclasses.field(default_factory=dict)
    _shared_checks: tuple[threading.Lock, dict[str | None, Any]] | None = None

    def __enter__(self) -> ProjectView:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.index.close()

    @property
    def conn(self):
        return self.index.conn

    @property
    def project_id(self) -> str:
        return self.context.entry.id

    @property
    def profile(self):
        return self.context.profile

    @property
    def prefix(self) -> str:
        """Vault-relative project directory."""
        return project_rel(self.context)

    def vault_rel(self, note_or_rel: Note | str) -> str:
        rel = note_or_rel.rel if isinstance(note_or_rel, Note) else note_or_rel
        return f"{self.prefix}/{rel}"

    def abs_path(self, note_or_rel: Note | str) -> Path:
        rel = note_or_rel.rel if isinstance(note_or_rel, Note) else note_or_rel
        return self.context.resolved.physical_path(self.vault_rel(rel))

    def meta(self, **extra) -> dict:
        return {
            "project": self.project_id,
            "index": self.index.stats.meta(),
            "pathNote": self.context.resolved.path_note,
            **extra,
        }

    def checks(self, plan_id: str | None = None):
        """`run_checks` result, computed once per view and scope."""
        from expnote.research.checks import run_checks

        key = ("checks", plan_id)
        if key in self.cache:
            return self.cache[key]
        if self._shared_checks is not None:
            lock, shared = self._shared_checks
            with lock:
                result = shared.get(plan_id)
                if result is None:
                    result = run_checks(self.snapshot, plan_id)
                    shared[plan_id] = result
            self.cache[key] = result
            return result
        self.cache[key] = run_checks(self.snapshot, plan_id)
        return self.cache[key]

    def today(self) -> str:
        return self.clock().date().isoformat()

    def file_sha256(self, rel: str) -> str | None:
        """sha256 of a project note's bytes as recorded by the index."""
        row = self.conn.execute(
            "SELECT sha256 FROM files WHERE rel = ?", (self.vault_rel(rel),)
        ).fetchone()
        return row[0] if row else None

    def write_token(self, rel: str) -> str | None:
        raw = self.file_sha256(rel)
        if "workflow" not in self.cache or raw is None:
            return raw
        import json

        from expnote.research.workflow import digest, identity

        note = next((item for item in self.snapshot.notes if item.rel == rel), None)
        if note is None:
            return raw
        state = self.cache["workflow"].get(identity(self.project_id, note), {})
        return digest((raw + json.dumps(state, sort_keys=True)).encode())


def open_view(
    project_id: str | None = None,
    *,
    context: ProjectContext | None = None,
    refresh: bool = True,
    full: bool = False,
    memory: bool = False,
    clock: Callable[[], datetime] | None = None,
) -> ProjectView:
    """Refresh the index (unless `refresh` is False) and load the snapshot from it."""
    context = context or open_project(project_id)
    index = (
        memory_index(context)
        if memory
        else ensure_index(context, refresh=refresh, full=full)
    )
    states = submissions = None
    proposals = {}
    try:
        if context.entry.layout == "split":
            from expnote.research.workflow import read_state

            states, submissions = read_state(context.entry.id, proposals=proposals)
        snapshot = snapshot_from_index(context, index.conn, states)
    except BaseException:
        index.close()
        raise
    view = ProjectView(context, snapshot, index)
    if states is not None:
        view.cache.update(workflow=states, submissions=submissions, proposals=proposals)
    if clock is not None:
        view.clock = clock
    return view

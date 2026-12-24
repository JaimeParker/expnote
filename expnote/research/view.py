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
        resolver = self.cache.pop("_ref_resolver", None)
        if resolver is not None:
            resolver.close()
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
        """Vault-relative project directory ("" for a plain folder)."""
        return project_rel(self.context)

    def vault_rel(self, note_or_rel: Note | str) -> str:
        rel = note_or_rel.rel if isinstance(note_or_rel, Note) else note_or_rel
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def abs_path(self, note_or_rel: Note | str) -> Path:
        rel = note_or_rel.rel if isinstance(note_or_rel, Note) else note_or_rel
        return self.context.resolved.physical_path(self.vault_rel(rel))

    def source_path(self, note: Note) -> Path:
        """Where a note's relative references resolve from: its own folder, or,
        for a migrated note, the folder it was read from."""
        if note.carrier == "sqlite" and note.logical_rel:
            return self.context.resolved.physical_path(self.vault_rel(note.logical_rel))
        return note.path

    def edit(self, note: Note, op: str, address: str, **kwargs):
        """A `FileEdit` of an existing note, aimed at the carrier that holds it."""
        from expnote.research.writeback import FileEdit

        return FileEdit(
            self.abs_path(note),
            op,
            address,
            carrier=note.carrier,
            doc_id=note.doc_id,
            **kwargs,
        )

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
        from expnote.research.plan_revise import revision_findings

        key = ("checks", plan_id)
        if key in self.cache:
            return self.cache[key]
        cached_project = self.cache.get("_cached_project")
        health_findings = self.cache.get("discuss_health")
        if health_findings is None and cached_project is not None:
            health_findings = getattr(cached_project, "discuss_health", None)
            if health_findings is not None:
                self.cache["discuss_health"] = health_findings
        if self._shared_checks is not None:
            lock, shared = self._shared_checks
            with lock:
                result = shared.get(plan_id)
                if result is None:
                    if health_findings is None and cached_project is not None:
                        # Authoritative read under `checks_lock`.
                        health_findings = getattr(
                            cached_project, "discuss_health", None
                        )
                    result = run_checks(
                        self.snapshot, plan_id, health_findings=health_findings,
                        revisions=revision_findings(self, plan_id),
                    )  # fmt: skip
                    shared[plan_id] = result
                    if plan_id is None and result.discuss_health is not None:
                        if cached_project is not None:
                            cached_project.discuss_health = list(result.discuss_health)
                        self.cache["discuss_health"] = result.discuss_health
                else:
                    shared_health = (
                        getattr(cached_project, "discuss_health", None)
                        if cached_project is not None
                        else None
                    )
                    if shared_health is None:
                        shared_health = result.discuss_health
                        if (
                            plan_id is None
                            and cached_project is not None
                            and shared_health is not None
                        ):
                            cached_project.discuss_health = list(shared_health)
                    if shared_health is not None:
                        self.cache["discuss_health"] = shared_health
            self.cache[key] = result
            return result
        result = run_checks(
            self.snapshot, plan_id, health_findings=health_findings,
            revisions=revision_findings(self, plan_id),
        )  # fmt: skip
        if result.discuss_health is not None:
            self.cache["discuss_health"] = result.discuss_health
            if plan_id is None and cached_project is not None:
                cached_project.discuss_health = list(result.discuss_health)
        self.cache[key] = result
        return result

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
        if context.entry.workflow:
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

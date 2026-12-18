"""Shared helpers for the run-media tests (contract section 6). No tests here.

Artifact rows are inserted straight into SQLite so these tests do not depend on
`artifact add --hash` (lane A).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app
from expnote.db import now_iso, transaction
from expnote.web import create_app

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

runner = CliRunner()

PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-image"
BLOB = bytes(range(256)) * 4  # 1024 bytes, every offset distinguishable
NOT_FOUND_BODY = {"detail": "Not found"}


def cli(*args: str, ok: bool = True):
    result = runner.invoke(app, list(args))
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


@dataclass
class Workspace:
    base: Path  # tmp_path
    root: Path  # the workspace (notes) root
    state: Path  # the workspace dir
    outside: Path  # a directory under no allowed root

    @property
    def args(self) -> list[str]:
        return ["--workspace-dir", str(self.state)]

    def client(self) -> TestClient:
        return TestClient(create_app(self.root, state_dir=self.state, research=False))

    def add_artifact(
        self,
        aid: str,
        uri: str,
        *,
        run_id: str = "run-a",
        kind: str = "file",
        sha256: str | None = None,
        size_bytes: int | None = None,
        deleted: bool = False,
    ) -> str:
        with transaction(self.root, state_dir=self.state) as conn:
            conn.execute(
                """
                INSERT INTO artifacts(id, run_id, kind, uri, note, created_at,
                                      sha256, size_bytes, deleted_at)
                VALUES(?, ?, ?, ?, '', ?, ?, ?, ?)
                """,
                (aid, run_id, kind, uri, now_iso(), sha256, size_bytes,
                 now_iso() if deleted else None),
            )  # fmt: skip
        return aid

    def delete_run(self, run_id: str) -> None:
        with transaction(self.root, state_dir=self.state) as conn:
            conn.execute(
                "UPDATE runs SET deleted_at = ? WHERE id = ?", (now_iso(), run_id)
            )

    def events(self) -> list[dict]:
        path = self.state / "events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]


def make_workspace(base: Path) -> Workspace:
    root = base / "vault"
    root.mkdir()
    state = root / ".expnote"
    outside = base / "outside"
    outside.mkdir()
    s = str(state)
    cli("init", "--workspace-dir", s, "--obsidian-root", str(root),
        "--notes-dir", "Notes")  # fmt: skip
    cli(
        "collection",
        "add",
        "--workspace-dir",
        s,
        "--collection-id",
        "m",
        "--title",
        "M",
    )
    cli("topic", "add", "MockTopic", "--workspace-dir", s, "--collection-id", "m")
    for run_id in ("run-a", "run-b"):
        cli("run", "add", "--workspace-dir", s, "--collection-id", "m",
            "--topic", "MockTopic", "--run-id", run_id, "--purpose", "p")  # fmt: skip
    return Workspace(base, root, state, outside)


def file_url(run_id: str, artifact_id: str, route: str = "file") -> str:
    return f"/api/runs/{run_id}/artifacts/{artifact_id}/{route}"

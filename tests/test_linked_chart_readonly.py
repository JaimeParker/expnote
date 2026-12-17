from __future__ import annotations

import json

import pytest  # noqa: F401  (imports turn the home guard on)
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import app_shell
from expnote.web import create_app
from tests.test_runs_shell import _workspace

runner = CliRunner()


def _linked(tmp_path, monkeypatch, *, cached: bool):
    state = _workspace(tmp_path)
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_state = other_root / ".expnote"
    for step in (
        ["init", "--workspace-dir", str(other_state)],
        ["collection", "add", "--workspace-dir", str(other_state),
         "--collection-id", "m2", "--title", "M2"],
        [
            "doc", "add", "--workspace-dir", str(other_state), "--collection-id", "m2",
            "--doc-id", "far-doc", "--title", "Far", "--body", "{{chart:c1}}",
        ],
    ):  # fmt: skip
        assert runner.invoke(cli_app, step).exit_code == 0, step
    chart_dir = other_state / "doc-assets" / "far-doc"
    chart_dir.mkdir(parents=True)
    marker = tmp_path / "EXECUTED"
    (chart_dir / "plot.py").write_text(
        f"open({str(marker)!r},'w').write('ran')\n"
        "open('c.png','wb').write(b'new')\n"
        "open('c.json','w').write('{\"data\":[]}')\n"
    )
    (chart_dir / "charts.json").write_text(
        json.dumps(
            [
                {
                    "id": "c1",
                    "type": "python",
                    "script": "plot.py",
                    "png": "c.png",
                    "plotly": "c.json",
                }
            ]
        )
    )
    if cached:
        (chart_dir / "c.png").write_bytes(b"old")
        (chart_dir / "c.json").write_text('{"data": [{"x": [1]}]}')
    key = app_shell.workspace_key("other")
    from expnote.workspace import WorkspaceContext

    monkeypatch.setattr(
        app_shell,
        "linked_workspaces",
        lambda current: [app_shell.LinkedWorkspace(key, "other")],
    )
    monkeypatch.setattr(
        "expnote.workspace.resolve_workspace",
        lambda workspace=None, **_: WorkspaceContext(
            root=other_state,
            workspace_dir=other_state,
            obsidian_root=None,
            name=workspace,
        ),
    )
    client = TestClient(create_app(tmp_path, state_dir=state, research=False))
    return client, key, marker, chart_dir


def test_linked_workspace_chart_get_never_runs_the_script(tmp_path, monkeypatch):
    client, key, marker, chart_dir = _linked(tmp_path, monkeypatch, cached=False)
    data = client.get(f"/api/docs/far-doc/charts/c1?ws={key}").json()
    assert not marker.exists()
    assert not (chart_dir / "c.png").exists()
    assert data["available"] is False
    assert data["reason"] == "read_only_not_rendered"


def test_linked_workspace_chart_get_serves_cached_output(tmp_path, monkeypatch):
    client, key, marker, chart_dir = _linked(tmp_path, monkeypatch, cached=True)
    data = client.get(f"/api/docs/far-doc/charts/c1?ws={key}").json()
    assert not marker.exists()
    assert data["available"] is True
    assert data["cached"] is True
    assert data["png_url"].endswith(f"?ws={key}")
    assert data["plotly"]["data"] == [{"x": [1]}]
    assert (chart_dir / "c.png").read_bytes() == b"old"


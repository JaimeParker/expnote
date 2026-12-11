from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from expnote.cli import app
from expnote.workspace import data_home

# Importing this module turns on the home guard, also outside pytest.
os.environ["EXPNOTE_TEST_MODE"] = "1"

runner = CliRunner()


@pytest.fixture(autouse=True)
def _no_real_processes(monkeypatch):
    # Never look up or signal a real process: a test on a machine whose own
    # server listens on 8765 must not see it.
    monkeypatch.setattr("expnote.cli._listening_pid", lambda port: None)

    def refuse(pid):
        raise AssertionError(f"a test tried to signal pid {pid}")

    monkeypatch.setattr("expnote.cli._terminate_process", refuse)


def _init_workspace(tmp_path: Path, workspace: str = "mockid") -> Path:
    state_dir = tmp_path / "state"
    result = runner.invoke(
        app,
        [
            "init",
            "--workspace",
            workspace,
            "--workspace-dir",
            str(state_dir),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    return state_dir


def _records_path() -> Path:
    return data_home() / "web-servers.json"


def _write_records(records: dict) -> None:
    path = _records_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records), encoding="utf-8")


def _read_records() -> dict:
    return json.loads(_records_path().read_text(encoding="utf-8"))


def _record(
    *,
    pid: int = 1234,
    host: str = "127.0.0.1",
    port: int = 8765,
    workspace: str | None = None,
    workspace_dir: str | None = None,
    no_research: bool = False,
) -> dict:
    return {
        "pid": pid,
        "host": host,
        "port": port,
        "workspace": workspace,
        "workspace_dir": workspace_dir,
        "no_research": no_research,
        "started_at": "2024-01-01T00:00:00+00:00",
    }


def _patch_spawn(monkeypatch, pid: int = 4321) -> list[dict]:
    calls: list[dict] = []

    def spawn(**kwargs):
        calls.append(kwargs)
        return pid

    monkeypatch.setattr("expnote.cli._spawn_detached_web", spawn)
    return calls


def test_web_detach_records_the_start(tmp_path, monkeypatch):
    state_dir = _init_workspace(tmp_path)
    calls = _patch_spawn(monkeypatch, pid=4242)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: False)

    result = runner.invoke(
        app,
        [
            "web",
            "--workspace-dir",
            str(state_dir),
            "--host",
            "0.0.0.0",
            "--port",
            "8811",
            "--detach",
            "--no-open",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "expnote web started in background:" in result.output
    assert calls[0]["port"] == 8811
    record = _read_records()["8811"]
    assert record["pid"] == 4242
    assert record["host"] == "0.0.0.0"
    assert record["port"] == 8811
    assert record["workspace"] is None
    assert record["workspace_dir"] == str(state_dir)
    assert record["no_research"] is False
    assert record["started_at"]


def test_restart_reuses_the_remembered_arguments(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records(
        {
            "8765": _record(
                pid=1234, host="0.0.0.0", workspace="mockid", no_research=True
            )
        }
    )
    calls = _patch_spawn(monkeypatch, pid=5555)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: False)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert calls[0]["workspace"] == "mockid"
    assert calls[0]["host"] == "0.0.0.0"
    assert calls[0]["port"] == 8765
    assert calls[0]["open_browser"] is False
    assert calls[0]["no_research"] is True
    assert "http://localhost:8765" in result.output
    record = _read_records()["8765"]
    assert record["pid"] == 5555
    assert record["host"] == "0.0.0.0"
    assert record["workspace"] == "mockid"
    assert record["no_research"] is True


def test_restart_explicit_host_overrides_the_record(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(host="0.0.0.0", workspace="mockid")})
    calls = _patch_spawn(monkeypatch, pid=6666)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: False)

    result = runner.invoke(app, ["web", "--restart", "--host", "127.0.0.1"])

    assert result.exit_code == 0, result.output
    assert calls[0]["host"] == "127.0.0.1"
    assert _read_records()["8765"]["host"] == "127.0.0.1"


def test_restart_stops_an_expnote_listener_then_starts(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(pid=1234, workspace="mockid")})
    calls = _patch_spawn(monkeypatch, pid=4321)
    killed: list[int] = []
    state = {"busy": True}

    def terminate(pid: int) -> None:
        killed.append(pid)
        state["busy"] = False

    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: state["busy"])
    monkeypatch.setattr("expnote.cli._pid_alive", lambda pid: pid == 1234)
    monkeypatch.setattr("expnote.cli._is_expnote_web_server", lambda pid: True)
    monkeypatch.setattr("expnote.cli._terminate_process", terminate)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 0, result.output
    assert killed == [1234]
    assert "expnote web: stopped pid 1234 on port 8765" in result.output
    assert result.output.index("stopped pid 1234") < result.output.index(
        "started in background"
    )
    assert calls[0]["port"] == 8765
    assert _read_records()["8765"]["pid"] == 4321


def test_restart_refuses_a_non_expnote_listener(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(pid=2345, workspace="mockid")})
    calls = _patch_spawn(monkeypatch)
    killed: list[int] = []
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: True)
    monkeypatch.setattr("expnote.cli._listening_pid", lambda port: 2345)
    monkeypatch.setattr("expnote.cli._is_expnote_web_server", lambda pid: False)
    monkeypatch.setattr("expnote.cli._terminate_process", killed.append)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 1, result.output
    assert killed == []
    assert calls == []
    assert "pid 2345" in result.output
    assert "not an expnote web server" in result.output
    assert "nothing was stopped or started" in result.output
    assert "ss -ltnp 'sport = :8765'" in result.output
    assert _read_records()["8765"]["pid"] == 2345


def test_restart_on_a_free_port_just_starts(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(pid=999, workspace="mockid")})
    calls = _patch_spawn(monkeypatch, pid=7777)
    killed: list[int] = []
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: False)
    monkeypatch.setattr("expnote.cli._terminate_process", killed.append)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 0, result.output
    assert killed == []
    assert len(calls) == 1
    assert calls[0]["workspace"] == "mockid"
    assert "stopped pid" not in result.output
    assert _read_records()["8765"]["pid"] == 7777


def test_restart_gives_up_when_the_port_never_frees(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(pid=1234, workspace="mockid")})
    calls = _patch_spawn(monkeypatch)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: True)
    monkeypatch.setattr("expnote.cli._pid_alive", lambda pid: True)
    monkeypatch.setattr("expnote.cli._is_expnote_web_server", lambda pid: True)
    monkeypatch.setattr("expnote.cli._terminate_process", lambda pid: None)
    monkeypatch.setattr("expnote.cli.time.sleep", lambda seconds: None)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 1, result.output
    assert "still in use" in result.output
    assert "nothing new was started" in result.output
    assert calls == []


def test_web_detach_busy_message_suggests_restart(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    calls = _patch_spawn(monkeypatch)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: True)

    result = runner.invoke(
        app,
        [
            "web",
            "--workspace",
            "mockid",
            "--port",
            "8899",
            "--detach",
            "--no-open",
        ],
    )

    assert result.exit_code == 1, result.output
    assert calls == []
    assert "expnote web --restart --port 8899" in result.output
    assert "ss -ltnp 'sport = :8899'" in result.output


def test_restart_refuses_when_the_listener_cannot_be_found(tmp_path, monkeypatch):
    _init_workspace(tmp_path)
    _write_records({"8765": _record(pid=3456, workspace="mockid")})
    calls = _patch_spawn(monkeypatch)
    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: True)
    monkeypatch.setattr("expnote.cli._pid_alive", lambda pid: False)
    monkeypatch.setattr("expnote.cli._listening_pid", lambda port: None)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 1, result.output
    assert calls == []
    assert "cannot find the process listening on port 8765" in result.output
    assert "nothing was stopped or started" in result.output
    assert "ss -ltnp 'sport = :8765'" in result.output


def test_restart_is_refused_with_demo():
    result = runner.invoke(app, ["web", "--demo", "--restart"])

    assert result.exit_code == 2, result.output
    assert "--demo cannot be combined with --restart" in result.output


def test_restart_finds_the_listener_when_the_recorded_pid_was_reused(
    tmp_path, monkeypatch
):
    _init_workspace(tmp_path)
    # The recorded pid now belongs to another program; the port's owner is 5555.
    _write_records({"8765": _record(pid=1234, workspace="mockid")})
    calls = _patch_spawn(monkeypatch, pid=6666)
    killed: list[int] = []
    state = {"busy": True}

    def terminate(pid: int) -> None:
        killed.append(pid)
        state["busy"] = False

    monkeypatch.setattr("expnote.cli._port_in_use", lambda host, port: state["busy"])
    monkeypatch.setattr("expnote.cli._listening_pid", lambda port: 5555)
    monkeypatch.setattr("expnote.cli._pid_alive", lambda pid: True)
    monkeypatch.setattr("expnote.cli._is_expnote_web_server", lambda pid: pid == 5555)
    monkeypatch.setattr("expnote.cli._terminate_process", terminate)

    result = runner.invoke(app, ["web", "--restart"])

    assert result.exit_code == 0, result.output
    assert killed == [5555]
    assert len(calls) == 1
    assert _read_records()["8765"]["pid"] == 6666

"""The typed-confirmation prompt keeps stdout clean (machine-readable `--json`)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from expnote.research.discuss_cli import prompt_confirmation

REPO_ROOT = Path(__file__).resolve().parents[2]
PROMPT = "Type 'push' to confirm"


def _app() -> typer.Typer:
    app = typer.Typer()

    @app.command()
    def run() -> None:
        typed = prompt_confirmation(PROMPT)
        typer.echo(json.dumps({"typed": typed}))

    @app.command()
    def other() -> None:  # a second command keeps `run` a subcommand
        pass

    return app


def test_prompt_goes_to_stderr_and_nothing_leaks_to_stdout_under_clirunner() -> None:
    result = CliRunner().invoke(_app(), ["run"], input="push\n")
    assert result.exit_code == 0, result.output
    assert result.stdout == '{"typed": "push"}\n'
    assert result.stdout.startswith("{")
    assert PROMPT in result.stderr


def test_prompt_leaks_no_bytes_to_stdout_in_a_real_terminal() -> None:
    pty = pytest.importorskip("pty")
    master, slave = pty.openpty()
    code = (
        "import json, sys\n"
        "from expnote.research.discuss_cli import prompt_confirmation\n"
        f"typed = prompt_confirmation({PROMPT!r})\n"
        "sys.stdout.write(json.dumps({'typed': typed}) + '\\n')\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=REPO_ROOT,
        )
        os.close(slave)
        os.write(master, b"push\n")
        out, err = proc.communicate(timeout=60)
    finally:
        os.close(master)
    assert proc.returncode == 0, err
    assert out == b'{"typed": "push"}\n'
    assert err == b"Type 'push' to confirm: "


def test_stdout_is_restored_when_the_prompt_aborts(monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # EOF -> typer.Abort
    before = sys.stdout
    with pytest.raises(typer.Abort):
        prompt_confirmation(PROMPT)
    assert sys.stdout is before

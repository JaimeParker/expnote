from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from pathlib import Path

import pytest
import typer.testing

_SESSION_VARS = (
    "EXPNOTE_CONFIG_HOME",
    "EXPNOTE_DATA_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "EXPNOTE_TEST_MODE",
)
_SESSION_HOME = pytest.StashKey[Path]()
_CALLER_ENV = pytest.StashKey[dict]()


def pytest_configure(config):
    # Before collection, homes set by the caller are replaced, so module-level
    # code, wider-scoped fixtures and threads that outlive a test resolve
    # expnote's homes inside this directory.
    root = Path(tempfile.mkdtemp(prefix="expnote-pytest-"))
    config.stash[_SESSION_HOME] = root
    config.stash[_CALLER_ENV] = {name: os.environ.get(name) for name in _SESSION_VARS}
    os.environ.update(
        {
            "EXPNOTE_CONFIG_HOME": str(root / "config"),
            "EXPNOTE_DATA_HOME": str(root / "data"),
            "XDG_CONFIG_HOME": str(root / "xdg-config"),
            "XDG_DATA_HOME": str(root / "xdg-data"),
            "EXPNOTE_TEST_MODE": "1",
        }
    )


def pytest_unconfigure(config):
    root = config.stash.get(_SESSION_HOME, None)
    if root is None:
        return
    for name, value in config.stash[_CALLER_ENV].items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def expnote_session_home(pytestconfig) -> Path:
    """The session's temporary directory that holds the default test homes."""
    return pytestconfig.stash[_SESSION_HOME]


@pytest.fixture(autouse=True)
def _isolated_expnote_home(tmp_path, monkeypatch):
    # Each test gets its own homes (EXPNOTE_* win over XDG_*); the session
    # homes come back when the test ends.
    monkeypatch.delenv("EXPNOTE_CONFIG_HOME", raising=False)
    monkeypatch.delenv("EXPNOTE_DATA_HOME", raising=False)
    # The agent that runs the suite must not stamp its product on test rows.
    for name in ("EXPNOTE_AGENT_PRODUCT", "CLAUDECODE", "GEMINI_CLI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".xdg-data"))


# `typer.testing.CliRunner.invoke` rebuilds the click command of the whole app
# on every call (about 0.16 s for expnote's 551 commands, more than many tests
# spend on their own work). The tree depends only on the app's declarations,
# so it is built once per app object and reused. The app is kept with its
# command, so the cache key (`id`) cannot be reused by another object.
_build_command = typer.testing._get_command
_COMMANDS: dict[int, tuple[object, object]] = {}


def _cached_command(app):
    entry = _COMMANDS.get(id(app))
    if entry is None or entry[0] is not app:
        entry = _COMMANDS[id(app)] = (app, _build_command(app))
    return entry[1]


typer.testing._get_command = _cached_command


# No test checks durability against a power cut, and syncing to disk was over
# half of the suite's time: test processes skip it. `os.fsync` does nothing
# (tests that check which paths are fsynced patch it themselves), and every
# SQLite connection runs with `synchronous=OFF`.
os.fsync = lambda fd: None
_sqlite_connect = sqlite3.connect


def _connect_without_sync(*args, **kwargs):
    conn = _sqlite_connect(*args, **kwargs)
    try:
        conn.execute("PRAGMA synchronous=OFF")
    except sqlite3.Error:
        pass  # e.g. a file that is not a database: the caller sees it next
    return conn


sqlite3.connect = _connect_without_sync


def pytest_terminal_summary(terminalreporter):
    """With PYTEST_TIME_SUMMARY=N, print the N slowest files and functions
    (parametrization collapsed); `--durations` lists single cases only."""
    raw = os.environ.get("PYTEST_TIME_SUMMARY", "")
    top = int(raw) if raw.isdigit() else 0
    reports = [
        report
        for group in terminalreporter.stats.values()
        for report in group
        if getattr(report, "when", None) in ("setup", "call", "teardown")
    ]
    if not top or not reports:
        return
    for title, key in (
        ("files", lambda nodeid: nodeid.split("::")[0]),
        ("functions", lambda nodeid: nodeid.split("[")[0]),
    ):
        seconds, cases = defaultdict(float), defaultdict(set)
        for report in reports:
            name = key(report.nodeid)
            seconds[name] += getattr(report, "duration", 0.0)
            cases[name].add(report.nodeid)
        terminalreporter.write_sep("-", f"slowest {top} test {title}")
        terminalreporter.write_line(f"{'total s':>9} {'cases':>6} {'mean s':>8}  name")
        for name in sorted(seconds, key=seconds.get, reverse=True)[:top]:
            count = len(cases[name])
            terminalreporter.write_line(
                f"{seconds[name]:9.1f} {count:6d} {seconds[name] / count:8.2f}  {name}"
            )

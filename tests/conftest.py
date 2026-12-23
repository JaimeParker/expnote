from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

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

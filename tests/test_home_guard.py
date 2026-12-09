"""Tests never resolve expnote's config or data home outside a temporary directory."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from expnote.workspace import RealHomeUnderTest, config_home, data_home

REPO = Path(__file__).resolve().parents[1]
HOME_VARS = (
    "EXPNOTE_CONFIG_HOME",
    "EXPNOTE_DATA_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
)


def _fake_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in HOME_VARS:
        monkeypatch.delenv(name, raising=False)
    return home


def _plain_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    """A child environment with no home redirection and no test markers."""
    home = tmp_path / "child-home"
    home.mkdir(exist_ok=True)
    child_tmp = tmp_path / "child-tmp"
    child_tmp.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(REPO),
        "HOME": str(home),
        "TMPDIR": str(child_tmp),
        "EXPNOTE_NO_BROWSER": "1",
    }
    env.update(extra)
    return env


def _python(script: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_resolver_refuses_real_home_without_env(tmp_path, monkeypatch):
    _fake_home(tmp_path, monkeypatch)
    with pytest.raises(RealHomeUnderTest):
        config_home()
    with pytest.raises(RealHomeUnderTest):
        data_home()


def test_resolver_refuses_home_paths_even_if_set(tmp_path, monkeypatch):
    home = _fake_home(tmp_path, monkeypatch)
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(home / ".local" / "share"))
    with pytest.raises(RealHomeUnderTest):
        config_home()
    with pytest.raises(RealHomeUnderTest):
        data_home()
    assert not (home / ".config").exists()
    assert not (home / ".local").exists()


def test_resolver_refuses_paths_outside_the_temporary_directory(monkeypatch):
    outside = Path(tempfile.gettempdir()).resolve().parent / "expnote-not-temp"
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(outside))
    monkeypatch.setenv("XDG_DATA_HOME", str(outside))
    monkeypatch.delenv("EXPNOTE_DATA_HOME", raising=False)
    with pytest.raises(RealHomeUnderTest, match="not under"):
        config_home()
    with pytest.raises(RealHomeUnderTest, match="not under"):
        data_home()
    assert not outside.exists()


def test_resolver_accepts_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("EXPNOTE_DATA_HOME", str(tmp_path / "data"))
    assert config_home() == tmp_path / "cfg" / "expnote"
    assert data_home() == tmp_path / "data" / "expnote"


def test_session_homes_are_temporary(expnote_session_home):
    temp_root = Path(tempfile.gettempdir()).resolve()
    assert expnote_session_home.resolve().is_relative_to(temp_root)
    assert expnote_session_home.name.startswith("expnote-pytest-")
    assert expnote_session_home.is_dir()


def test_session_homes_return_after_the_function_fixture(
    expnote_session_home, monkeypatch
):
    # Undo the function-level redirection: what remains is what module-level
    # code and threads that outlive a test see.
    monkeypatch.undo()
    for name in HOME_VARS:
        assert Path(os.environ[name]).is_relative_to(expnote_session_home), name
    assert os.environ["EXPNOTE_TEST_MODE"] == "1"
    assert config_home().is_relative_to(expnote_session_home)
    assert data_home().is_relative_to(expnote_session_home)


def test_plain_script_importing_pytest_cannot_reach_real_home(tmp_path):
    script = (
        "import pytest\n"
        "from expnote.research.registry import registry_path\n"
        "registry_path()\n"
    )
    done = _python(script, _plain_env(tmp_path))
    assert done.returncode != 0
    assert "RealHomeUnderTest" in done.stderr
    assert list((tmp_path / "child-home").iterdir()) == []


def test_helpers_called_outside_pytest_cannot_register_a_project(tmp_path):
    # A script that imports a test module and calls its setup with a
    # tempfile.mkdtemp() directory: no pytest import, no fixture, no home variable.
    script = f"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, {str(REPO / "tests" / "research")!r})
import test_discuss_diagrams
from readkit import invoke
try:
    test_discuss_diagrams.setup_topic(Path(tempfile.mkdtemp()))
except AssertionError:
    pass
else:
    raise SystemExit("setup_topic registered a project")
result = invoke("project", "list", "--json")
print(type(result.exception).__name__)
print("pytest" in sys.modules)
"""
    done = _python(script, _plain_env(tmp_path))
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.split() == ["RealHomeUnderTest", "False"]
    assert list((tmp_path / "child-home").iterdir()) == []


def test_store_helper_called_outside_pytest_cannot_write(tmp_path):
    script = f"""
import sys
sys.path.insert(0, {str(REPO / "tests" / "research")!r})
from decisionkit import seed
seed(1)
"""
    done = _python(script, _plain_env(tmp_path))
    assert done.returncode != 0
    assert "RealHomeUnderTest" in done.stderr
    assert list((tmp_path / "child-home").iterdir()) == []


def test_resolver_is_unchanged_outside_tests(tmp_path):
    # No pytest, no helper, no marker: the resolver returns what it always did,
    # also for directories outside the temporary directory.
    script = """
import sys
import expnote.cli
import expnote.research.web_routes
from expnote.workspace import config_home, data_home
print(config_home())
print(data_home())
print(sorted(m for m in ("pytest", "_pytest") if m in sys.modules))
"""
    home = tmp_path / "child-home"
    outside = "/expnote-guard-check/not-created"
    cases = [
        ({}, home / ".config/expnote", home / ".local/share/expnote"),
        (
            {"XDG_CONFIG_HOME": outside + "/xc", "XDG_DATA_HOME": outside + "/xd"},
            Path(outside) / "xc/expnote",
            Path(outside) / "xd/expnote",
        ),
        (
            {
                "EXPNOTE_CONFIG_HOME": outside + "/c",
                "EXPNOTE_DATA_HOME": outside + "/d",
                "XDG_CONFIG_HOME": outside + "/xc",
            },
            Path(outside) / "c/expnote",
            Path(outside) / "d/expnote",
        ),
    ]
    for extra, config, data in cases:
        done = _python(script, _plain_env(tmp_path, **extra))
        assert done.returncode == 0, done.stderr
        assert done.stdout.splitlines() == [str(config), str(data), "[]"]
    assert not Path(outside).exists()


def _local_imports(path: Path) -> tuple[set[str], set[str]]:
    """Top-level module names a test file imports, split into expnote and others."""
    expnote, other = set(), set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module]
        else:
            continue
        for name in names:
            (expnote if name.split(".")[0] == "expnote" else other).add(name)
    return expnote, other


def test_every_test_module_turns_the_guard_on_when_imported():
    # A test module or helper that drives expnote must, when a script imports
    # it without pytest, import pytest, set EXPNOTE_TEST_MODE, or import a
    # local module that does.
    marker = 'os.environ["EXPNOTE_TEST_MODE"] = "1"'
    paths = {
        path.stem: path
        for path in (REPO / "tests").rglob("*.py")
        if path.stem.startswith("test_")
        or path.stem.endswith("kit")
        or path.stem == "minivault"
    }
    imports = {stem: _local_imports(path) for stem, path in paths.items()}
    covered = {
        stem
        for stem, path in paths.items()
        if "pytest" in imports[stem][1] or marker in path.read_text(encoding="utf-8")
    }
    while True:
        more = {s for s in paths if s not in covered and imports[s][1] & covered}
        if not more:
            break
        covered |= more
    pure = {"expnote.links"}  # text rendering only, never reaches a home
    uncovered = sorted(
        stem for stem in paths if stem not in covered and imports[stem][0] - pure
    )
    assert uncovered == []


def test_fixture_project_id_is_synthetic():
    sys.path.insert(0, str(REPO / "tests" / "research"))
    from minivault import PROFILE_FIXTURE, make_context

    from expnote.research.profile import read_profile_note

    assert read_profile_note(PROFILE_FIXTURE).profile.project_id == "mockid"
    root = Path(tempfile.gettempdir())
    assert make_context(root, root).entry.id == "mockid"

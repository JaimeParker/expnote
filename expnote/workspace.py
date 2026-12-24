from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer

from expnote.db import read_config


@dataclass(frozen=True)
class WorkspaceContext:
    root: Path
    workspace_dir: Path
    obsidian_root: Path | None
    name: str | None = None
    projection_refusal: str | None = None


class RealHomeUnderTest(RuntimeError):
    """Test code resolved a config or data home outside the temporary directory."""


def _under_test() -> bool:
    # The CLI and the web server never import pytest; the test helper modules
    # set EXPNOTE_TEST_MODE when imported, which covers scripts that call them.
    return (
        "pytest" in sys.modules
        or "_pytest" in sys.modules
        or "PYTEST_CURRENT_TEST" in os.environ
        or os.environ.get("EXPNOTE_TEST_MODE") == "1"
    )


def _guard(path: Path) -> Path:
    """Under test, refuse a default home and any home outside the temp directory.

    The check runs before any file is opened or created.
    """
    if not _under_test():
        return path
    resolved = path.expanduser().resolve()
    defaults = (
        (Path.home() / ".config" / "expnote").resolve(),
        (Path.home() / ".local" / "share" / "expnote").resolve(),
    )
    if any(resolved.is_relative_to(default) for default in defaults):
        raise RealHomeUnderTest(
            f"expnote home {resolved} is a default home while running tests; "
            "point EXPNOTE_CONFIG_HOME and EXPNOTE_DATA_HOME at a temporary directory"
        )
    temp_root = Path(tempfile.gettempdir()).resolve()
    if not resolved.is_relative_to(temp_root):
        raise RealHomeUnderTest(
            f"expnote home {resolved} is not under {temp_root} while running tests"
        )
    return path


def config_home() -> Path:
    base = os.environ.get("EXPNOTE_CONFIG_HOME") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        return _guard(Path(base).expanduser() / "expnote")
    return _guard(Path.home() / ".config" / "expnote")


def data_home() -> Path:
    base = os.environ.get("EXPNOTE_DATA_HOME") or os.environ.get("XDG_DATA_HOME")
    if base:
        return _guard(Path(base).expanduser() / "expnote")
    return _guard(Path.home() / ".local" / "share" / "expnote")


def registry_path() -> Path:
    return config_home() / "config.toml"


def default_workspace_dir(name: str) -> Path:
    return data_home() / "workspaces" / name


def resolve_workspace(
    *,
    workspace: str | None = None,
    workspace_dir: Path | None = None,
    require_obsidian: bool = False,
) -> WorkspaceContext:
    name: str | None = workspace
    if workspace_dir is None:
        if workspace is None:
            name = _active_workspace()
        assert name is not None
        workspace_dir = _registered_workspace_dir(name) or default_workspace_dir(name)
    workspace_dir = workspace_dir.expanduser().resolve()
    config = _read_workspace_config(workspace_dir)
    obsidian_root_text = config.get("obsidian_root") or config.get("root")
    obsidian_root = (
        Path(obsidian_root_text).expanduser().resolve() if obsidian_root_text else None
    )
    refusal = _projection_refusal(config, obsidian_root)
    if require_obsidian and refusal is not None:
        raise typer.BadParameter(refusal)
    if require_obsidian and obsidian_root is None:
        raise typer.BadParameter(
            "This workspace has no Obsidian projection configured. "
            "Use `expnote web` to view runs."
        )
    return WorkspaceContext(
        root=obsidian_root or workspace_dir,
        workspace_dir=workspace_dir,
        obsidian_root=obsidian_root,
        name=name,
        projection_refusal=refusal,
    )


class ProjectionDisabled(RuntimeError):
    """Markdown projection is not allowed for this workspace or target."""


def research_vault_overlapping(path: Path) -> str | None:
    """Return the registered research vault root that `path` is inside, equal
    to, or contains; None when there is none.

    A missing registry file means no vaults. A registry that cannot be read or
    parsed fails closed: `ProjectionDisabled`, since a vault could be hidden in it.
    """
    try:
        from expnote.research.registry import convert_drive_path, load_registry

        projects = load_registry().projects.values()
        target = path.expanduser().resolve()
        for project in projects:
            for vault in [
                project.vault_root,
                *project.vault_root_alternates,
                *project.former_vault_roots,
            ]:
                for candidate in (vault, convert_drive_path(vault)):
                    if not candidate or not Path(candidate).is_absolute():
                        continue
                    resolved = Path(candidate).resolve()
                    if target.is_relative_to(resolved) or resolved.is_relative_to(
                        target
                    ):
                        return str(vault)
    except Exception as error:
        raise ProjectionDisabled(
            f"the research project registry cannot be read ({error}); "
            "Markdown projection is refused until it is repaired"
        ) from None
    return None


def research_vault_refusal(vault: str) -> str:
    return (
        f"Markdown projection into research vault {vault} is disabled; "
        "view runs with `expnote web`"
    )


def _projection_refusal(
    config: dict[str, str], obsidian_root: Path | None
) -> str | None:
    if config.get("projection") == "off":
        return (
            'Markdown projection is disabled for this workspace (projection = "off"); '
            "view runs with `expnote web`"
        )
    if obsidian_root is None:
        return None
    try:
        vault = research_vault_overlapping(obsidian_root)
    except ProjectionDisabled as error:
        return str(error)
    return research_vault_refusal(vault) if vault is not None else None


def ensure_projection_allowed(root: Path, state_dir: Path | None = None) -> None:
    """Guard for every code path that writes projection Markdown into `root`."""
    workspace_dir = state_dir or root / ".expnote"
    refusal = _projection_refusal(_read_workspace_config(workspace_dir), root)
    if refusal is not None:
        raise ProjectionDisabled(refusal)


def write_workspace_config(
    *,
    workspace: str,
    workspace_dir: Path,
    set_active: bool = True,
) -> None:
    config_home().mkdir(parents=True, exist_ok=True)
    existing = _read_registry()
    existing[f"workspace.{workspace}.dir"] = str(workspace_dir.expanduser().resolve())
    if set_active:
        existing["active_workspace"] = workspace
    _write_registry(existing)


def set_active_workspace(workspace: str) -> dict[str, str]:
    existing = _read_registry()
    key = f"workspace.{workspace}.dir"
    if key not in existing:
        raise typer.BadParameter(f"workspace not registered: {workspace}")
    existing["active_workspace"] = workspace
    _write_registry(existing)
    return {"workspace": workspace, "workspace_dir": existing[key]}


def list_workspaces() -> list[dict[str, str | bool]]:
    existing = _read_registry()
    active = existing.get("active_workspace")
    rows: list[dict[str, str | bool]] = []
    prefix = "workspace."
    suffix = ".dir"
    for key, value in sorted(existing.items()):
        if key.startswith(prefix) and key.endswith(suffix):
            name = key.removeprefix(prefix).removesuffix(suffix)
            rows.append(
                {
                    "name": name,
                    "workspace_dir": value,
                    "active": name == active,
                }
            )
    return rows


def _active_workspace() -> str:
    registry = _read_registry()
    active = registry.get("active_workspace")
    if not active:
        raise typer.BadParameter(
            "No active expnote workspace. Run `expnote init --workspace <name>` "
            "or `expnote workspace use <name>` first."
        )
    return active


def _registered_workspace_dir(workspace: str) -> Path | None:
    value = _read_registry().get(f"workspace.{workspace}.dir")
    if value is None:
        return None
    return Path(value).expanduser()


def _read_workspace_config(workspace_dir: Path) -> dict[str, str]:
    try:
        return read_config(workspace_dir, state_dir=workspace_dir)
    except FileNotFoundError:
        return {}


def _read_registry() -> dict[str, str]:
    path = registry_path()
    if not path.exists():
        return {}
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        data[key.strip()] = value.strip().strip('"')
    return data


def _write_registry(data: dict[str, Any]) -> None:
    registry_path().write_text(
        "\n".join(
            f'{key} = "{_toml_string(str(value))}"'
            for key, value in sorted(data.items())
        )
        + "\n",
        encoding="utf-8",
    )


def _toml_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')

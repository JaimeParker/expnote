"""CLI extension hook (run-templates contract section 8.1).

`cli.py` calls `register_extensions` once, after its own Typer registrations.
Each lane plugs in through its module's `register(app, groups)`.
"""

from __future__ import annotations

from typing import Any

import typer


def register_extensions(app: typer.Typer, groups: dict[str, Any]) -> None:
    from expnote.rigs import cli as rigs_cli
    from expnote.run_media import cli as run_media_cli
    from expnote.run_templates import cli as run_templates_cli

    run_templates_cli.register(app, groups)
    rigs_cli.register(app, groups)
    run_media_cli.register(app, groups)

"""Run templates, lane C (docs/design/run-templates.md section 9).

Registry, template page, list columns and the user-components stub under Node, plus
static rules for the new modules.

The Node tests are skipped without Node; the static rules always run.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS_DIR = Path(__file__).parent / "js"
STATIC = Path(__file__).parents[2] / "expnote/research/static"
RUNS = STATIC / "runs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not found")


def _node(script: str) -> str:
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


@needs_node
@pytest.mark.parametrize(
    "script",
    [
        "runs_registry.mjs",
        "runs_template_page.mjs",
        "runs_list_columns.mjs",
        "runs_home.mjs",
    ],
)
def test_run_template_modules_under_node(script):
    assert _node(script).endswith("ok")


def test_registry_is_the_one_place_components_are_resolved():
    registry = (RUNS / "registry.js").read_text(encoding="utf-8")
    for name in ("define", "get", "list", "mount"):
        assert re.search(rf"export (?:async )?function {name}\b", registry), name
    for key in (
        "runs.tpl.unavailable",
        "runs.tpl.unavailableVersion",
        "runs.tpl.componentError",
    ):
        assert key in registry or key in (RUNS / "template-api.js").read_text(
            encoding="utf-8"
        )
    page = (RUNS / "template-page.js").read_text(encoding="utf-8")
    assert "extends RunsPage" in page
    # the page knows no component by name: every section goes through the registry
    assert not re.search(r"component\s*===\s*[\"']", page.replace('"metadata"', ""))
    assert "registry.mount(" in page


def test_template_css_rules_live_in_the_runs_layer():
    css = (RUNS / "runs.css").read_text(encoding="utf-8")
    inside = css[css.index("@layer runs {") :]
    for tone in ("neutral", "info", "ok", "warn", "bad"):
        assert f'.runs-view .badge[data-tone="{tone}"]' in inside, tone
    for selector in (".run-unavailable", ".bm-corner", ".template-note"):
        assert f".runs-view {selector}" in inside, selector
    # colours come from the theme tokens only
    added = inside[inside.index('.badge[data-tone="neutral"]') :]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(", added.split("@media")[0])

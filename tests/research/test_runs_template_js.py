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

LANE_C_MODULES = [
    "registry.js",
    "component.js",
    "template-page.js",
    "template-api.js",
    "field-types.js",
    "user-components.js",
]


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


def test_lane_c_modules_hold_no_inline_code_eval_or_external_urls():
    for name in LANE_C_MODULES:
        text = (RUNS / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org)", text), name
        assert "unpkg" not in text and "googleapis" not in text, name
        assert 'setAttribute("style"' not in text and "style:" not in text, name
        assert not re.search(r"<[a-z][^>]* style=", text), name
        assert not re.search(r"\bon(?:click|submit|error|load)=", text), name
        assert "eval(" not in text and "new Function" not in text, name
        assert ".style.cssText" not in text and ".style." not in text, name
        assert "document.write" not in text and "javascript:" not in text, name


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


def test_index_routes_templates_and_registers_the_builtins_once():
    index = (RUNS / "index.js").read_text(encoding="utf-8")
    assert index.count('import "/research/runs/components/index.js"') == 1
    # every run, ml-rl included, opens in TemplatePage; run-page.js only re-exports it
    assert "run: TemplatePage" in index and "RunRecordPage" not in index
    assert "templateIdOf(run) !== DEFAULT_TEMPLATE_ID" in index
    assert "TemplatePage as RunRecordPage" in (RUNS / "run-page.js").read_text(
        encoding="utf-8"
    )


def test_user_components_are_off_unless_the_setting_is_on():
    text = (RUNS / "user-components.js").read_text(encoding="utf-8")
    assert "settings.enabled !== true" in text
    assert "safe_components" in text
    assert "/research/run-components/" in text
    assert 'origin: "user"' in text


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

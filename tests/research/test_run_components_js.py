"""Built-in run components (run-templates contract, section 9) under Node.

The Node tests are skipped without Node; the static rules below always run.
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
COMPONENTS = STATIC / "runs" / "components"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not found")


def _node(script: str) -> str:
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


@needs_node
@pytest.mark.parametrize(
    "script",
    ["components_values.mjs", "components_render.mjs", "components_registry.mjs"],
)
def test_components_under_node(script):
    assert _node(script).endswith("ok")


def test_every_phase1_component_has_its_module():
    names = sorted(p.stem for p in COMPONENTS.glob("*.js"))
    for (
        expected
    ) in "docs files kv markdown media metadata metrics rig-card table text".split():
        assert expected in names
    index = (COMPONENTS / "index.js").read_text(encoding="utf-8")
    for (
        module
    ) in "docs files kv markdown media metadata metrics rig-card table text".split():
        assert f"/research/runs/components/{module}.js" in index


def test_components_hold_no_inline_code_external_urls_or_dynamic_eval():
    files = sorted(COMPONENTS.glob("*.js"))
    assert len(files) >= 11
    for path in files:
        text = path.read_text(encoding="utf-8")
        name = path.name
        assert not re.search(r"https?://(?!www\.w3\.org)", text), name
        assert "unpkg" not in text and "googleapis" not in text, name
        assert 'setAttribute("style"' not in text and "style:" not in text, name
        assert not re.search(r"<[a-z][^>]* style=", text), name
        assert not re.search(r"\bon(?:click|submit|error|load)=", text), name
        assert "eval(" not in text and "new Function" not in text, name
        assert ".style.cssText" not in text and ".style." not in text, name
        assert "insertAdjacentHTML" not in text and "outerHTML" not in text, name
        assert "document.write" not in text, name


def test_only_server_rendered_html_reaches_innerhtml():
    allowed = {"text.js": 1, "docs.js": 1}
    for path in sorted(COMPONENTS.glob("*.js")):
        uses = len(re.findall(r"\.innerHTML\s*=", path.read_text(encoding="utf-8")))
        assert uses == allowed.get(path.name, 0), path.name


def test_component_css_uses_theme_tokens_only():
    css = (COMPONENTS / "components.css").read_text(encoding="utf-8")
    assert css.lstrip().startswith("/*")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert body.strip().startswith("@layer runs {")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body), "hard-coded hex colour"
    assert not re.search(r"\b(?:rgba?|hsla?|oklch|oklab|lab|lch)\(", body)
    assert "!important" not in body
    for selector in re.findall(r"(?m)^\s{2}([^\s@/}][^{]*)\{", body):
        for part in (p.strip() for p in selector.split(",")):
            assert part.startswith(".runs-view") or part.startswith("@media"), part
    tokens = set(re.findall(r"var\(--([a-z-]+)", body))
    theme = {"ink", "muted", "rule", "panel", "accent", "green", "amber", "red"}
    assert tokens <= theme


def test_trusted_image_pattern_is_the_only_ui_change():
    ui = (STATIC / "ui.js").read_text(encoding="utf-8")
    assert r"/^\/api\/runs\/[^/?#]+\/artifacts\/[^/?#]+\/file/]" in ui, (
        "the contract 6.6 pattern is missing"
    )

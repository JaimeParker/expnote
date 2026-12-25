"""Plotly's layout rules ship in runs.css.

Plotly injects its own stylesheet as a <style> element, which the research CSP
(`default-src 'self'`, no `style-src 'unsafe-inline'`) blocks. Without those rules a
plot's layered SVGs stack instead of overlaying, and a responsive plot grows its
container on every resize (a Runs doc chart reached a million pixels).
"""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from expnote.research.web_routes import CSP
from tests.research.test_reader_layout_contracts import runs_rules

# Plotly's rules for layering, pointer events, cursors and the mode bar. Its fonts,
# link colours, tooltips, cloud dialog and notifier are left out on purpose.
LAYOUT_RULES = [
    "X .crisp", "X .user-select-none", "X .main-svg", "X .main-svg .draglayer",
    *[f"X .cursor-{c}" for c in (
        "default", "pointer", "crosshair", "move", "col-resize", "row-resize",
        "ns-resize", "ew-resize", "sw-resize", "s-resize", "se-resize", "w-resize",
        "e-resize", "nw-resize", "n-resize", "ne-resize", "grab",
    )],
    "X .modebar", "X .modebar--hover>:not(.watermark)",
    "X:hover .modebar--hover .modebar-group",
    "X:focus-within .modebar--hover .modebar-group",
    "X .modebar-group", "X .modebar-group a", "X .modebar-btn", "X .modebar-btn svg",
    "X .modebar.vertical", "X .modebar.vertical svg",
    "X .modebar.vertical .modebar-group",
    "X .modebar.vertical .modebar-group .modebar-btn",
]
ROOTS = (".runs-view", ".runs-modal-backdrop")


def plotly_rules() -> dict[str, str]:
    """The rules Plotly would inject, read from the bundle the app serves."""
    offline = pytest.importorskip("plotly.offline.offline")
    bundle = offline.get_plotlyjs()
    start = bundle.index('{"X,X div"')
    end = bundle.index("};for(", start) + 1
    script = f"console.log(JSON.stringify({bundle[start:end]}))"
    out = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def declarations(body: str) -> list[str]:
    return [part.strip().replace(": ", ":") for part in body.split(";") if part.strip()]


def test_the_csp_blocks_plotlys_injected_stylesheet():
    assert "style-src" not in CSP and "unsafe-inline" not in CSP


def test_runs_css_carries_plotlys_layout_rules_for_every_runs_root():
    vendor = plotly_rules()
    found = runs_rules()
    for name in LAYOUT_RULES:
        for root in ROOTS:
            selector = name.replace("X", f"{root} .js-plotly-plot .plotly")
            selector = re.sub(r"\s*>\s*", " > ", selector)
            assert selector in found, selector
            assert declarations(found[selector]) == declarations(vendor[name]), selector


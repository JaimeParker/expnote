"""Canonical selection and composition shortcuts under the frontend DOM shim."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "script",
    [
        "annotator.mjs",
        "annotation_workflow.mjs",
        "annotation_workflow_absent.mjs",
        "annotation_activity.mjs",
        "annotation_links.mjs",
        "discussion_math.mjs",
        "overview_page.mjs",
    ],
)
def test_annotator_dom_contract(script):
    if not shutil.which("node"):
        pytest.skip("node not found")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=Path(__file__).parent / "js",
        env={**os.environ, "RESEARCH_STATIC": str(root / "expnote/research/static")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr

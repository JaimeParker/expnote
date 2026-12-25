"""Each page family's annotation declaration offers only intents its server
accepts, and shows exactly those controls (annotation_families.mjs)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from expnote.research.annotation_store import ANNOTATION_INTENTS
from expnote.research.document_model import OVERVIEW_INTENTS


def test_declared_intents_are_ones_the_server_accepts():
    if not shutil.which("node"):
        pytest.skip("node not found")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "annotation_families.mjs"],
        cwd=Path(__file__).parent / "js",
        env={**os.environ, "RESEARCH_STATIC": str(root / "expnote/research/static")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    line = done.stdout.strip().splitlines()[-1]
    declared = json.loads(line.removeprefix("DECLARATIONS "))
    assert set(declared) == {"methodology", "plan", "result", "runs"}
    assert set(declared["methodology"]["intents"]) <= set(ANNOTATION_INTENTS)
    for family in ("plan", "result", "runs"):
        assert set(declared[family]["intents"]) <= set(OVERVIEW_INTENTS), family

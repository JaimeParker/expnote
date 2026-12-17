"""One field formatter: Python and JS give the same text (contract section 4).

`tests/fixtures/run_field_format_cases.json` holds `(def, value, lang) -> expected`
cases.
This file checks them against `expnote/run_templates/fields.py`; the Node test
`tests/research/js/runs_field_format.mjs` checks the same file against
`static/runs/field-types.js`. A change to either formatter must keep both green.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from expnote.run_templates import fields as ft

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "run_field_format_cases.json"
JS_DIR = HERE / "research" / "js"
STATIC = HERE.parent / "expnote" / "research" / "static"

CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def test_the_fixture_covers_every_field_type_and_language():
    assert len(CASES) >= 100
    types = {case["def"]["type"] for case in CASES}
    assert {f.id for f in ft.field_types()} <= types
    assert {case["lang"] for case in CASES} == {"en", "zh", "mixed"}
    names = [case["name"] for case in CASES]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_python_formatter_matches_the_fixture(case):
    fd = {"key": "k", **case["def"]}
    assert ft.format_value(case["value"], fd, case["lang"]) == case["expected"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not found")
def test_js_formatter_matches_the_same_fixture():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "runs_field_format.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")

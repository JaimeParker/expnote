"""The page's fixes that need no project data: the request helper and the
pending cue, a Question's and an archive annotation's record page
(`page_fixes.mjs`), and the links the server renders for an annotation.

All content is invented placeholder text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from expnote.research.render import AnnotationReference

ROOT = Path(__file__).resolve().parents[2]


def test_the_request_helper_and_the_record_pages():
    if not shutil.which("node"):
        pytest.skip("node not found")
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "page_fixes.mjs"],
        cwd=Path(__file__).parent / "js",
        env={**os.environ, "RESEARCH_STATIC": str(ROOT / "expnote/research/static")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


class _Store:
    def __init__(self, row):
        self.row = row

    def get(self, table, ident):
        return self.row


def _href(row):
    processor = AnnotationReference(_Store(row), "mockid")
    match = re.match(r"\[\[(ANN-\d+)\]\]", "[[ANN-0001]]")
    element, _, _ = processor.handleMatch(match, "[[ANN-0001]]")
    return element.find("a").get("href")


def _annotation(**fields):
    return {
        "id": "ANN-0001",
        "visibility": "published",
        "doc_id": None,
        "topic_id": "toy",
        "version_seq": 1,
        "anchor_json": json.dumps({"exact": "x"}),
        "body": "Invented.",
        "status": "open",
        "decision_number": None,
        **fields,
    }


def test_rendered_annotation_links_name_pages_that_exist():
    # A document's annotation opens its version in the methodology document
    # page; one without a document opens its record page. No old hash is made.
    assert _href(_annotation(doc_id="DOC-0001", version_seq=3)) == (
        "#/p/mockid/methodology/doc/DOC-0001?v=3&ann=ANN-0001"
    )
    assert _href(_annotation()) == "#/p/mockid/m/ANN-0001"

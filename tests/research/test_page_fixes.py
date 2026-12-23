"""The page's fixes that need no project data: the request helper and the
pending cue, the TIMEOUT wording, a Question's and an archive annotation's record page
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


def _reference(store, text, *, context_scope=None):
    processor = AnnotationReference(store, "mockid", context_scope=context_scope)
    match = re.match(r"\[\[(.+)\]\]", text)
    element, _, _ = processor.handleMatch(match, text)
    return element


def _scoped_store():
    from expnote.db import now_iso
    from expnote.research.annotation_address import scope_for_doc, scope_for_topic
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.workflow import digest

    store = AnnotationStore.memory()
    with store.transaction():
        doc = store.ensure_doc(
            "plan",
            file_key="plans/PLAN-900A--demo.md",
            title="Toy plan",
            slug="PLAN-900A--demo",
            note_uid="PLAN-900A",
        )
        text = "# Plan\n\nBody words.\n"
        store.ensure_version(doc, sha256=digest(text.encode()), text=text)
        reserved = store.reserve_annotation("doc", doc["doc_id"])
        at = now_iso()
        store.insert(
            "annotations",
            dict(
                reserved,
                topic_id=None,
                target="doc",
                doc_id=doc["doc_id"],
                version_seq=1,
                version_sha256=digest(text.encode()),
                kind="comment",
                origin="ui",
                visibility="published",
                status="open",
                body="Invented.",
                anchor_json=json.dumps({"exact": "Body"}),
                author_type="user",
                author_id="gui",
                created_at=at,
                updated_at=at,
                published_at=at,
            ),
        )
        store.create_round("toy-topic", title="Toy topic")
        topic_reserved = store.reserve_annotation("topic", "toy-topic")
        store.insert(
            "annotations",
            dict(
                topic_reserved,
                topic_id="toy-topic",
                target="topic",
                kind="comment",
                origin="ui",
                visibility="published",
                status="open",
                body="Topic words.",
                anchor_json=json.dumps({}),
                author_type="user",
                author_id="gui",
                created_at=at,
                updated_at=at,
                published_at=at,
            ),
        )
    doc_id = doc["doc_id"]
    return store, doc_id, scope_for_doc(doc_id), scope_for_topic("toy-topic")


def test_annotation_reference_scoped_variants():
    store, doc_id, doc_scope, topic_scope = _scoped_store()
    try:
        # Full doc address, referenced from its own doc: short label.
        element = _reference(store, f"[[{doc_id}/ANN-1]]", context_scope=doc_scope)
        assert element.get("data-address") == f"{doc_id}/ANN-1"
        anchor = element.find("a")
        assert anchor.text == "ANN-1"
        assert anchor.get("href").startswith("#/p/mockid/plan/PLAN-900A?")
        assert f"ann={doc_id}%2FANN-1" in anchor.get("href")

        # The note_uid alias resolves to the same row.
        element = _reference(store, "[[PLAN-900A/ANN-1]]")
        assert element.find("a").text == f"{doc_id}/ANN-1"

        # In-doc bare local number, with the context scope.
        element = _reference(store, "[[ANN-1]]", context_scope=doc_scope)
        assert element.find("a").text == "ANN-1"
        assert element.get("data-address") == f"{doc_id}/ANN-1"

        # Legacy global id still resolves; its label is the scoped label.
        doc_ann = store.conn.execute(
            "SELECT id FROM annotations WHERE doc_id=?", (doc_id,)
        ).fetchone()[0]
        element = _reference(store, f"[[{doc_ann}]]", context_scope=doc_scope)
        assert element.find("a").text == "ANN-1"

        # Topic-scoped address: no document, so the record page href.
        element = _reference(store, "[[topic:toy-topic/ANN-1]]")
        assert element.get("data-address") == "topic:toy-topic/ANN-1"
        anchor = element.find("a")
        assert anchor.text == "topic:toy-topic/ANN-1"
        topic_id = store.conn.execute(
            "SELECT id FROM annotations WHERE scope_kind='topic'"
        ).fetchone()[0]
        assert anchor.get("href") == f"#/p/mockid/m/{topic_id}"

        # A missing scoped reference renders broken, like the legacy form.
        element = _reference(store, f"[[{doc_id}/ANN-9]]")
        assert element.get("class") == "annotation-reference broken"
    finally:
        store.conn.close()


def test_annotation_reference_leaves_wikilinks_alone(tmp_path):
    from minivault import build_vault, make_context

    from expnote.research.render import render_discussion
    from expnote.research.view import open_view

    root, proj = build_vault(tmp_path)
    store, doc_id, doc_scope, _topic_scope = _scoped_store()
    try:
        with open_view(context=make_context(root, proj)) as view:
            html = render_discussion(
                f"See [[PLAN-900A--demo]] and [[{doc_id}/ANN-1]].",
                view,
                store,
                context_scope=doc_scope,
            )
        assert "#/p/mockid/plan/PLAN-900A" in html
        assert f'data-address="{doc_id}/ANN-1"' in html
        assert ">ANN-1</a>" in html
    finally:
        store.conn.close()

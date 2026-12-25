"""Restoring a bundle preserves document relationships without annotations."""

from test_discussion_v3 import imported
from test_doc_supplement_cli import new_doc, w, write_md
from test_methodology_export import applied, m, second_project

from expnote.research import doc_supplements
from expnote.research.annotation_store import AnnotationStore


def test_bundle_restores_pinned_supplement_without_annotations(tmp_path):
    imported(tmp_path)
    source = write_md(tmp_path / "source.md", "Evidence", "Original evidence.")
    data = new_doc(
        tmp_path, "parent", "See [[S01]].", "Report", "--supplement", str(source)
    )
    parent = data["document"]["doc_id"]
    child = data["supplements"][0]["docId"]
    write_md(source, "Evidence", "Later evidence.")
    w("doc", "publish", "--new-version", child, "--from", str(source))
    bundle = tmp_path / "bundle"
    applied("export-dir", "--set", str(bundle))
    applied("export")
    source.unlink()
    project = second_project(tmp_path)
    applied("restore-export", str(bundle), project=project)
    with AnnotationStore.open_for_preview(project) as store:
        assert not any(
            a["doc_id"] in {parent, child} for a in store.rows("annotations")
        )
        assert doc_supplements.list_for(store, parent, 1) == data["supplements"]
        assert doc_supplements.parents_for(store, child, 1)[0]["docId"] == parent
        assert not doc_supplements.parents_for(store, child, 2)
        assert not store.conn.execute("PRAGMA foreign_key_check").fetchall()
    pinned = m("doc", "show", f"{parent}/S01", project=project)["data"]
    latest = m("doc", "show", child, project=project)["data"]
    assert "Original evidence." in pinned["text"]
    assert "Later evidence." in latest["text"]

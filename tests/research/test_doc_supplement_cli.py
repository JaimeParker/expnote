"""Methodology DOC supplement reports: `doc new|publish --supplement(s)`,
`doc supplement-add`, and `doc show` slot aliases (`DOC-xxxx/S01`).

All content is invented placeholder text. Fixture project id is `mockid`.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from readkit import invoke
from test_discussion_v3 import AUTHOR, imported

from expnote.research.annotation_store import store_path

AGENT = "test-model"


def m(*args, code=0, name="methodology"):
    result = invoke(name, *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def w(*args, code=0, name="methodology"):
    return m(*args, "--agent", AGENT, "--apply", code=code, name=name)


def run_raw(*args, name="methodology"):
    return invoke(name, *args, "--json")


def write_md(path: Path, heading: str, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {heading}\n\n{AUTHOR}\n{body}\n", encoding="utf-8")
    return path


def doc_count() -> int:
    conn = sqlite3.connect(store_path("mockid"))
    try:
        return conn.execute("SELECT COUNT(*) FROM discussion_docs").fetchone()[0]
    finally:
        conn.close()


def doc_row(doc_id):
    conn = sqlite3.connect(store_path("mockid"))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM discussion_docs WHERE doc_id=?", (doc_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def show(doc, *extra, code=0):
    return m("doc", "show", doc, *extra, code=code)["data"]


def new_doc(tmp_path, slug, body, heading="Placeholder", *extra):
    src = write_md(tmp_path / f"{slug}.md", heading, body)
    return w(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        slug,
        "--title",
        heading,
        "--from",
        str(src),
        *extra,
    )["data"]


@pytest.fixture
def project(tmp_path):
    imported(tmp_path)
    return tmp_path


def test_doc_new_repeatable_supplement_creates_independent_reports(project, tmp_path):
    parent_src = write_md(tmp_path / "main.md", "Main placeholder", "Main body.")
    supp_a = write_md(
        tmp_path / "alpha-evidence.md", "Alpha evidence", "Alpha unique body."
    )
    supp_b = write_md(
        tmp_path / "beta-evidence.md", "Beta evidence", "Beta unique body."
    )
    data = w(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main",
        "--title",
        "Main placeholder",
        "--from",
        str(parent_src),
        "--supplement",
        str(supp_a),
        "--supplement",
        str(supp_b),
    )["data"]
    parent = data["document"]["doc_id"]
    supplements = data["supplements"]
    assert [s["slot"] for s in supplements] == ["S01", "S02"]
    assert [s["address"] for s in supplements] == [f"{parent}/S01", f"{parent}/S02"]
    assert all(s["owned"] is True and s["versionSeq"] == 1 for s in supplements)
    assert supplements[0]["title"] == "Alpha evidence"
    child_a, child_b = supplements[0]["docId"], supplements[1]["docId"]
    # Each supplement is a document of the topic, stored under its parent's number.
    assert [child_a, child_b] == [f"{parent}-S01", f"{parent}-S02"]
    later = new_doc(tmp_path, "later", "Later.")["document"]["doc_id"]
    assert int(later[4:]) == int(parent[4:]) + 1  # they took no number
    assert doc_row(child_a)["doc_kind"] == "document"
    assert doc_row(child_a)["file_key"].split("/")[-2] == "supplements"
    assert doc_row(child_a)["topic_id"] == doc_row(parent)["topic_id"]
    # Default: not flattened into the parent text.
    assert "Alpha unique body." not in show(parent)["text"]
    assert "Alpha unique body." in show(child_a)["text"]


def test_doc_new_manifest_file_and_doc_relative_to_manifest(project, tmp_path):
    existing = new_doc(tmp_path, "external", "External v1.", heading="External")[
        "document"
    ]["doc_id"]
    v2 = write_md(tmp_path / "external-v2.md", "External", "External v2 body.")
    w("doc", "publish", "--new-version", existing, "--from", str(v2))

    bundle = tmp_path / "bundle"
    write_md(bundle / "attached.md", "Attached placeholder", "Attached body.")
    manifest = bundle / "manifest.yaml"
    manifest.write_text(
        "supplements:\n"
        "  - {title: Attached report, file: attached.md}\n"
        f"  - {{doc: {existing}, version: 2}}\n",
        encoding="utf-8",
    )
    parent_src = write_md(tmp_path / "main2.md", "Main two", "Main two body.")
    data = w(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main2",
        "--title",
        "Main two",
        "--from",
        str(parent_src),
        "--supplements-manifest",
        str(manifest),
    )["data"]
    supplements = data["supplements"]
    assert supplements[0]["slot"] == "S01"
    assert supplements[0]["owned"] is True
    assert supplements[0]["title"] == "Attached report"
    assert "Attached body." in show(supplements[0]["docId"])["text"]
    assert supplements[1] == {
        "slot": "S02",
        "address": f"{data['document']['doc_id']}/S02",
        "docId": existing,
        "versionSeq": 2,
        "title": "External",
        "owned": False,
    }


def test_doc_publish_inherits_revises_owned_slot_and_switches_version(
    project, tmp_path
):
    supp = write_md(tmp_path / " evidence.md".strip(), "Evidence", "Evidence v1 body.")
    parent_src = write_md(tmp_path / "main3.md", "Main three", "Main v1 body.")
    created = w(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main3",
        "--title",
        "Main three",
        "--from",
        str(parent_src),
        "--supplement",
        str(supp),
    )["data"]
    parent = created["document"]["doc_id"]
    child = created["supplements"][0]["docId"]

    external = new_doc(tmp_path, "switchto", "Switch v1.", heading="Switch target")[
        "document"
    ]["doc_id"]
    ext_v2 = write_md(tmp_path / "switch-v2.md", "Switch target", "Switch v2 body.")
    w("doc", "publish", "--new-version", external, "--from", str(ext_v2))

    # Revise the owned slot: a new version of the same child DOC, old kept.
    write_md(tmp_path / "evidence-v2.md", "Evidence", "Evidence v2 body.")
    manifest = tmp_path / "revise.yaml"
    manifest.write_text(
        "supplements:\n  - {slot: S01, file: evidence-v2.md}\n", encoding="utf-8"
    )
    parent_v2 = write_md(tmp_path / "main3-v2.md", "Main three", "Main v2 body.")
    data = w(
        "doc",
        "publish",
        "--new-version",
        parent,
        "--from",
        str(parent_v2),
        "--supplements-manifest",
        str(manifest),
    )["data"]
    assert data["document"]["current_version_seq"] == 2
    assert data["supplements"] == [
        {
            "slot": "S01",
            "address": f"{parent}/S01",
            "docId": child,
            "versionSeq": 2,
            "title": "Evidence",
            "owned": True,
        }
    ]
    assert "Evidence v1 body." in show(child, "--version", "1")["text"]

    # Switch the slot to another DOC's pinned version.
    switch_manifest = tmp_path / "switch.yaml"
    switch_manifest.write_text(
        f"supplements:\n  - {{slot: S01, doc: {external}, version: 2}}\n",
        encoding="utf-8",
    )
    parent_v3 = write_md(tmp_path / "main3-v3.md", "Main three", "Main v3 body.")
    data = w(
        "doc",
        "publish",
        "--new-version",
        parent,
        "--from",
        str(parent_v3),
        "--supplements-manifest",
        str(switch_manifest),
    )["data"]
    assert data["supplements"][0]["docId"] == external
    assert data["supplements"][0]["versionSeq"] == 2
    assert data["supplements"][0]["owned"] is False

    # A plain publish inherits the previous version's list and pinned versions.
    parent_v4 = write_md(tmp_path / "main3-v4.md", "Main three", "Main v4 body.")
    data = w("doc", "publish", "--new-version",
             parent, "--from", str(parent_v4))["data"]
    assert data["document"]["current_version_seq"] == 4
    assert data["supplements"][0]["docId"] == external
    assert data["supplements"][0]["versionSeq"] == 2


def test_failed_supplement_rolls_back_new_and_publish(project, tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"# Bad\n\n\xff\xfe not utf-8\n")
    good = write_md(tmp_path / "good.md", "Good evidence", "Good body.")
    parent_src = write_md(tmp_path / "main4.md", "Main four", "Main body.")
    before = doc_count()
    result = run_raw(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main4",
        "--title",
        "Main four",
        "--from",
        str(parent_src),
        "--supplement",
        str(good),
        "--supplement",
        str(bad),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 2, result.output
    assert doc_count() == before

    created = new_doc(tmp_path, "main5", "Main five body.", heading="Main five")
    parent = created["document"]["doc_id"]
    parent_v2 = write_md(tmp_path / "main5-v2.md", "Main five", "Main five v2.")
    result = run_raw(
        "doc",
        "publish",
        "--new-version",
        parent,
        "--from",
        str(parent_v2),
        "--supplement",
        str(bad),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 2, result.output
    assert doc_row(parent)["current_version_seq"] == 1
    assert doc_count() == before + 1


def test_preview_with_supplements_writes_nothing(project, tmp_path):
    supp = write_md(tmp_path / "preview-supp.md", "Preview supp", "Preview body.")
    parent_src = write_md(tmp_path / "main6.md", "Main six", "Main six body.")
    before = doc_count()
    result = run_raw(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main6",
        "--title",
        "Main six",
        "--from",
        str(parent_src),
        "--supplement",
        str(supp),
        "--agent",
        AGENT,
    )
    assert result.exit_code == 4, result.output
    assert doc_count() == before


def test_supplement_add_appends_to_named_old_version(project, tmp_path):
    created = new_doc(tmp_path, "legacy", "Legacy v1.", heading="Legacy")
    parent = created["document"]["doc_id"]
    v2 = write_md(tmp_path / "legacy-v2.md", "Legacy", "Legacy v2 body.")
    w("doc", "publish", "--new-version", parent, "--from", str(v2))

    # --version is required.
    supp = write_md(tmp_path / "late.md", "Late evidence", "Late body.")
    result = run_raw(
        "doc",
        "supplement-add",
        parent,
        "--supplement",
        str(supp),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 2, result.output

    data = w(
        "doc",
        "supplement-add",
        parent,
        "--version",
        "1",
        "--supplement",
        str(supp),
    )["data"]
    assert data["added"][0]["slot"] == "S01"
    assert data["added"][0]["owned"] is True
    v1_payload = show(parent, "--version", "1", "--annotations")
    assert v1_payload["supplements"] == data["supplements"]
    # The later version's list is not rewritten.
    v2_payload = show(parent, "--version", "2", "--annotations")
    assert v2_payload["supplements"] == []

    # A second append takes the next slot; slots are never recycled.
    supp2 = write_md(tmp_path / "late2.md", "Later evidence", "Later body.")
    data = w(
        "doc",
        "supplement-add",
        parent,
        "--version",
        "1",
        "--supplement",
        str(supp2),
    )["data"]
    assert [s["slot"] for s in data["supplements"]] == ["S01", "S02"]

    # An explicit slot already bound on that version is refused, unchanged.
    manifest = tmp_path / "dup.yaml"
    manifest.write_text(
        "supplements:\n  - {slot: S01, file: late.md}\n", encoding="utf-8"
    )
    # late.md is relative to the manifest (tmp_path), where it lives.
    result = run_raw(
        "doc",
        "supplement-add",
        parent,
        "--version",
        "1",
        "--supplements-manifest",
        str(manifest),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 5, result.output
    payload = show(parent, "--version", "1", "--annotations")
    assert [s["slot"] for s in payload["supplements"]] == ["S01", "S02"]


def test_doc_show_annotations_slot_alias_parents_and_human_list(project, tmp_path):
    supp = write_md(tmp_path / "shown.md", "Shown evidence", "Shown unique body.")
    parent_src = write_md(tmp_path / "main7.md", "Main seven", "Main seven body.")
    created = w(
        "doc",
        "new",
        "--topic",
        "toy",
        "--kind",
        "report",
        "--slug",
        "main7",
        "--title",
        "Main seven",
        "--from",
        str(parent_src),
        "--supplement",
        str(supp),
    )["data"]
    parent = created["document"]["doc_id"]
    child = created["supplements"][0]["docId"]

    payload = show(parent, "--annotations")
    assert payload["supplements"] == created["supplements"]
    assert payload["supplementParents"] == []
    # Bodies are read on demand only: the parent payload does not flatten them.
    assert "Shown unique body." not in payload["markdown"]

    child_payload = show(child, "--annotations")
    assert child_payload["supplementParents"] == [
        {
            "slot": "S01",
            "address": f"{parent}/S01",
            "docId": parent,
            "versionSeq": 1,
            "title": "Main seven",
            "owned": True,
        }
    ]

    alias_payload = show(f"{parent}/S01", "--annotations")
    assert alias_payload["doc_id"] == child
    assert alias_payload["versionSeq"] == 1
    assert "Shown unique body." in alias_payload["markdown"]
    assert alias_payload["supplementParents"][0]["docId"] == parent

    # Plain show through the alias, or the stored id, reads the child's text.
    for name in (f"{parent}/S01", f"{parent.lower()}/s1", child, child.lower()):
        assert "Shown unique body." in show(name)["text"]

    # Human (non-JSON) --annotations output lists the supplements.
    result = invoke("methodology", "doc", "show", parent, "--annotations")
    assert result.exit_code == 0, result.output
    assert "Supplements" in result.output
    assert f"{parent}/S01" in result.output
    assert child in result.output

    result = run_raw("doc", "show", f"{parent}/S99", "--annotations")
    assert result.exit_code == 3, result.output


def test_slot_errors_leave_parent_unchanged(project, tmp_path):
    created = new_doc(tmp_path, "sloterr", "Slot errors body.", heading="Slot errors")
    parent = created["document"]["doc_id"]
    parent_v2 = write_md(tmp_path / "sloterr-v2.md", "Slot errors", "V2 body.")

    # Unknown slot on publish.
    manifest = tmp_path / "unknown-slot.yaml"
    manifest.write_text(
        "supplements:\n  - {slot: S09, file: sloterr-v2.md}\n", encoding="utf-8"
    )
    result = run_raw(
        "doc",
        "publish",
        "--new-version",
        parent,
        "--from",
        str(parent_v2),
        "--supplements-manifest",
        str(manifest),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 2, result.output
    assert doc_row(parent)["current_version_seq"] == 1

    # Duplicate slot in one manifest.
    dup = tmp_path / "dup-slot.yaml"
    dup.write_text(
        "supplements:\n"
        "  - {slot: S01, file: sloterr-v2.md}\n"
        "  - {slot: S01, file: sloterr-v2.md}\n",
        encoding="utf-8",
    )
    result = run_raw(
        "doc",
        "publish",
        "--new-version",
        parent,
        "--from",
        str(parent_v2),
        "--supplements-manifest",
        str(dup),
        "--agent",
        AGENT,
        "--apply",
    )
    assert result.exit_code == 2, result.output
    assert doc_row(parent)["current_version_seq"] == 1


def test_reserved_slot_and_historic_backfill(project, tmp_path):
    parent = new_doc(tmp_path, "report", "Version one.")["document"]["doc_id"]
    a = write_md(tmp_path / "alpha.md", "Alpha", "A.")
    b = write_md(tmp_path / "beta.md", "Beta", "B.")
    src = write_md(tmp_path / "v2.md", "Report", "Version two.")
    w("doc", "publish", "--new-version",
      parent, "--from", str(src), "--supplement", str(a))
    w(
        "doc",
        "supplement-add",
        parent,
        "--version",
        "1",
        "--supplement",
        f"S01={b}",
        code=5,
    )
    data = new_doc(
        tmp_path,
        "ordered",
        "Another report.",
        "Ordered",
        "--supplement",
        str(a),
        "--supplement",
        f"S01={b}",
    )
    assert [(i["slot"], i["title"]) for i in data["supplements"]] == [
        ("S01", "Beta"),
        ("S02", "Alpha"),
    ]


def test_cannot_revise_a_reference_or_an_outdated_pin(project, tmp_path):
    source = write_md(tmp_path / "child.md", "Child", "Original.")
    first = new_doc(
        tmp_path, "owner", "Original.", "Owner", "--supplement", str(source)
    )
    child = first["supplements"][0]["docId"]
    manifest = tmp_path / "references.yaml"
    manifest.write_text(f"supplements:\n  - {{doc: {child}, version: 1}}\n")
    second = new_doc(
        tmp_path, "other", "Original.", "Other", "--supplements-manifest", str(manifest)
    )
    write_md(source, "Child", "Independent update.")
    w("doc", "publish", "--new-version", child, "--from", str(source))
    revision = write_md(tmp_path / "revision.md", "Revision", "Replacement.")
    for data in (first, second):
        parent = data["document"]["doc_id"]
        w(
            "doc",
            "publish",
            "--new-version",
            parent,
            "--from",
            str(revision),
            "--supplement",
            f"S01={revision}",
            code=5,
        )
        assert doc_row(parent)["current_version_seq"] == 1
    assert doc_row(child)["current_version_seq"] == 2


@pytest.mark.parametrize(
    "entry",
    [
        "{file: [one.md]}",
        "{file: one.md, version: 3}",
        "{file: one.md, slot: false}",
        "{doc: DOC-0001, title: Renamed}",
        "{doc: DOC-0001, version: false}",
        "{file: one.pdf}",
        "{file: one.md, doc: null}",
    ],
)
def test_invalid_manifest_fails_before_publication(tmp_path, entry):
    from expnote.research.doc_supplement_publish import load_manifest
    from expnote.research.errors import ResearchError

    manifest = tmp_path / "invalid.yaml"
    manifest.write_text(f"supplements: [{entry}]\n")
    with pytest.raises(ResearchError) as exc:
        load_manifest(manifest)
    assert exc.value.exit_code == 2

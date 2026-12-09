"""The files around a document: what `read` and `turn check` say about a file
changed outside expnote, what a new document records over an existing file,
where `doc export --dest` may write, the optional `--agent` of `doc export`
and `doc write-revisions`, and the revision files written while others appear.

All document text here is invented placeholder content.
"""

import json
from pathlib import Path

import pytest
from test_discussion_v3 import AUTHOR, command, doc_at, imported, topic_root, write
from writekit import audit_records

from expnote.research import discussions
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.storage_paths import file_path
from expnote.research.writeback import project_state_dir


def _row(doc):
    with AnnotationStore.open_for_preview("mockid") as store:
        return store.get("discussion_docs", doc)


def exported(tmp_path, suffix="reports/11_alpha.md"):
    """An imported topic whose document `suffix` was exported by expnote."""
    imported(tmp_path)
    doc = doc_at(suffix)
    command("doc", "export", doc, "--apply")
    context = open_project("mockid")
    return doc, file_path(context.resolved, _row(doc)["file_key"])


def codes(result):
    return [w["code"] for w in result["warnings"]]


# ---- read and turn check warn about a file changed outside expnote -----------------


def test_read_and_turn_check_warn_about_an_edited_topic_file(tmp_path):
    doc, path = exported(tmp_path)
    assert "DISCUSS_EXTERNAL_EDIT" not in codes(command("read", "--topic", "toy"))
    assert "DISCUSS_EXTERNAL_EDIT" not in codes(
        command("turn", "check", "--topic", "toy")
    )
    path.write_bytes(path.read_bytes() + b"\nA line typed in an editor.\n")
    before = store_path("mockid").read_bytes()
    read = command("read", "--topic", "toy")
    warning = next(w for w in read["warnings"] if w["code"] == "DISCUSS_EXTERNAL_EDIT")
    assert doc in warning["message"] and warning["doc"] == doc
    turn = command("turn", "check", "--topic", "toy")
    assert turn["data"]["clean"] is True, turn["data"]
    edited = [
        w["doc"] for w in turn["warnings"] if w["code"] == "DISCUSS_EXTERNAL_EDIT"
    ]
    assert edited == [doc]
    assert store_path("mockid").read_bytes() == before


def test_disk_state_tells_the_file_from_the_document(tmp_path):
    doc, path = exported(tmp_path)
    context = open_project("mockid")
    assert discussions.disk_state(context, _row(doc))[0] == "same"
    path.write_bytes(b"changed")
    assert discussions.disk_state(context, _row(doc))[0] == "edited"
    path.unlink()
    assert discussions.disk_state(context, _row(doc))[0] == "absent"


# ---- a new document over an existing file records no disk sha ----------------------


def test_publish_over_an_untracked_file_records_an_empty_disk_sha(tmp_path):
    imported(tmp_path)
    target = topic_root("toy") / "reports/30_gamma.md"
    write(target, "# Gamma\n\n" + AUTHOR + "\n## 1 Part\n\nWhat the file says.\n")
    source = write(
        tmp_path / "gamma.md",
        "# Gamma\n\n" + AUTHOR + "\n## 1 Part\n\nWhat the document says.\n",
    )
    command("publish", str(target), "--from", str(source), "--apply")
    doc = doc_at("reports/30_gamma.md")
    assert _row(doc)["disk_sha256"] == ""
    refused = command("doc", "export", doc, "--apply", code=5)
    assert refused["error"]["code"] == "EXPORT_DIVERGED"
    assert target.read_text().endswith("What the file says.\n")
    forced = command("doc", "export", doc, "--force", "--apply")
    assert forced["data"]["overwroteChangedFile"] is True
    assert target.read_text().endswith("What the document says.\n")


def test_publish_of_the_file_itself_records_its_sha(tmp_path):
    imported(tmp_path)
    target = topic_root("toy") / "reports/31_delta.md"
    text = "# Delta\n\n" + AUTHOR + "\n## 1 Part\n\nOnly the file.\n"
    write(target, text)
    command("publish", str(target), "--apply")
    doc = doc_at("reports/31_delta.md")
    row = _row(doc)
    assert row["disk_sha256"] == row["current_sha256"] != ""
    # The file holds the text, so an export has nothing to change.
    done = command("doc", "export", doc, "--apply")
    assert done["data"]["changed"] is False
    assert target.read_text() == text


# ---- doc export --dest ---------------------------------------------------------------


def test_dest_in_the_state_directory_is_refused_even_with_force(tmp_path):
    doc, _path = exported(tmp_path)
    state = project_state_dir("mockid")
    revisions = state / "revisions"
    revisions.mkdir(parents=True, exist_ok=True)
    held = store_path("mockid").read_bytes()
    for dest in (store_path("mockid"), state, revisions, revisions / "x.md"):
        for extra in ((), ("--force",)):
            for flag in ((), ("--apply",)):
                refused = command(
                    "doc", "export", doc, "--dest", str(dest), *extra, *flag, code=2
                )
                assert refused["error"]["code"] == "USAGE_PATH_PROTECTED", (
                    dest,
                    extra,
                    flag,
                )
    assert store_path("mockid").read_bytes() == held
    assert not (revisions / "x.md").exists()
    link = tmp_path / "link.sqlite"
    link.symlink_to(store_path("mockid"))
    refused = command(
        "doc", "export", doc, "--dest", str(link), "--force", "--apply", code=2
    )
    assert refused["error"]["code"] == "USAGE_PATH_PROTECTED"


def test_dest_at_another_documents_path_needs_force(tmp_path):
    doc, _path = exported(tmp_path)
    other = doc_at("reports/17_beta.md")
    other_path = file_path(open_project("mockid").resolved, _row(other)["file_key"])
    before = other_path.read_bytes()
    args = ("doc", "export", doc, "--dest", str(other_path))
    refused = command(*args, "--apply", code=5)
    assert refused["error"]["code"] == "EXPORT_OTHER_DOCUMENT"
    assert other in refused["error"]["message"]
    command("doc", "export", doc, "--dest", str(other_path), code=5)
    assert other_path.read_bytes() == before
    # A folder of one's own is fine; --force names the choice for the other.
    free = command("doc", "export", doc, "--dest", str(tmp_path / "out"), "--apply")
    assert free["data"]["ownPath"] is False
    forced = command(
        "doc", "export", doc, "--dest", str(other_path), "--force", "--apply"
    )
    assert forced["data"]["applied"] is True
    assert other_path.read_bytes() != before


# ---- --agent on doc export and doc write-revisions ----------------------------------


def last_actor(name):
    return [
        r["payload"]["actor"]
        for r in audit_records("mockid")
        if r["payload"].get("command", "").endswith(name)
    ][-1]


def test_doc_export_and_write_revisions_take_an_optional_agent(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPNOTE_ACTOR", raising=False)
    doc, _path = exported(tmp_path)
    out = tmp_path / "out" / "copy.md"
    command("doc", "export", doc, "--dest", str(out), "--apply")
    assert last_actor("doc export") == "cli"
    out.unlink()
    command("doc", "export", doc, "--dest", str(out), "--agent", "tester", "--apply")
    assert last_actor("doc export") == "agent:tester"
    plan = command("doc", "write-revisions", "--agent", "agent:tester", code=4)
    assert plan["data"]["missing"]
    done = command("doc", "write-revisions", "--agent", "tester", "--apply")
    assert done["data"]["written"]
    assert last_actor("write-revisions") == "agent:tester"
    for name in ("export", "write-revisions"):
        extra = ("--dest", str(out)) if name == "export" else ()
        args = (doc,) if name == "export" else ()
        refused = command("doc", name, *args, *extra, "--agent", "user", code=2)
        assert refused["error"]["code"] == "USAGE_BAD_ACTOR"


# ---- write_revisions compares a file that appeared meanwhile -----------------------


def test_write_revisions_checks_a_file_that_appears_between_plan_and_write(tmp_path):
    imported(tmp_path)
    context = open_project("mockid")
    with AnnotationStore.open_for_preview("mockid") as store:
        missing, _present, _unusable = discussions.plan_write_revisions(store, "mockid")
    assert len(missing) >= 3
    folder = project_state_dir("mockid") / "revisions"
    folder.mkdir(parents=True, exist_ok=True)
    (good_sha, good), (bad_sha, _bad) = missing[0], missing[1]
    (folder / f"{good_sha}.md").write_bytes(good)
    (folder / f"{bad_sha}.md").write_bytes(b"not the text")
    with pytest.raises(ResearchError) as error:
        discussions.write_revisions(context, missing)
    assert error.value.code == "REVISION_INVALID"
    assert error.value.details["unusable"] == [bad_sha]
    # The others were written, the matching one kept, the bad one left alone.
    written = error.value.details["written"]
    assert set(written) == {sha for sha, _ in missing[2:]}
    assert (folder / f"{bad_sha}.md").read_bytes() == b"not the text"
    assert (folder / f"{good_sha}.md").read_bytes() == good
    audit = project_state_dir("mockid") / "events.jsonl"
    lines = [json.loads(line) for line in audit.read_text().splitlines()]
    assert lines[-1]["payload"]["written"] == written


def test_write_revisions_keeps_a_matching_file_that_appeared(tmp_path):
    imported(tmp_path)
    context = open_project("mockid")
    with AnnotationStore.open_for_preview("mockid") as store:
        missing, _present, _unusable = discussions.plan_write_revisions(store, "mockid")
    folder = Path(project_state_dir("mockid")) / "revisions"
    folder.mkdir(parents=True, exist_ok=True)
    sha, raw = missing[0]
    (folder / f"{sha}.md").write_bytes(raw)
    written = discussions.write_revisions(context, missing)
    assert sha not in written and len(written) == len(missing) - 1

"""Document text lives in the methodology store (design section 7).

All content is invented placeholder text. A published version is kept in
`doc_texts`; publishing writes no file and leaves `disk_sha256` alone; a file
changed on disk is not read back; `doc export` writes a file,
`doc import-comments` reads the user's marked comments from one, and
`doc write-revisions` writes the revision files older code reads.
"""

import hashlib
import json
from pathlib import Path

import pytest
from writekit import invoke, registered_vault

from expnote.research import annotation_export
from expnote.research.annotation_store import AnnotationStore
from expnote.research.discussions import (
    annotations_export_path,
    edit_items,
    mark_signatures,
    sync_feedback_export,
)
from expnote.research.errors import ResearchError
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir, file_path
from expnote.research.workflow import digest, persist_revision, revision_text
from expnote.research.writeback import WriteContext, project_state_dir, write_lock

TOPIC = "20261208_placeholder"
AGENT = ("--agent", "model-x")


def text(title, body):
    return (
        f"# {title}\n\n> - Model: model-x\n> - Dispatcher: main\n"
        f"> - Date: 2026-12-08\n> - Status: draft\n\n## Part\n\n{body}\n"
    ).encode()


def run(*args, code=0):
    result = invoke("methodology", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def root():
    context = open_project("mockid")
    return document_dir(context.resolved, context.profile, "discuss")


def listing():
    """Every file under the discussions root and revisions/, with sha256."""
    out = {}
    for base in (root(), project_state_dir("mockid") / "revisions"):
        if base.exists():
            for path in sorted(base.rglob("*")):
                if path.is_file() and "_expnote" not in path.parts:
                    out[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def doc_row(doc_id):
    with AnnotationStore.open_for_preview("mockid") as store:
        return store.get("discussion_docs", doc_id)


def counts():
    with AnnotationStore.open_for_preview("mockid") as store:
        return (
            len(store.rows("doc_versions")),
            len(store.rows("annotations")),
            store.conn.execute("SELECT COUNT(*) FROM doc_texts").fetchone()[0],
        )


def stored(sha):
    with AnnotationStore.open_for_preview("mockid") as store:
        row = store.conn.execute(
            "SELECT body FROM doc_texts WHERE sha256=?", (sha,)
        ).fetchone()
    return bytes(row[0]) if row else None


@pytest.fixture
def world(tmp_path):
    registered_vault(tmp_path)
    run("topic", "new", TOPIC, "--title", "Placeholder", "--apply")
    # A document published before document text moved into the store: its
    # file is in the topic folder and matches disk_sha256.
    folder = root() / TOPIC
    (folder / "reports").mkdir(parents=True, exist_ok=True)
    (folder / "reports/01_early.md").write_bytes(text("Early", "Early line."))
    early = run("publish", "reports/01_early.md", "--topic", TOPIC, "--apply")
    early = early["data"]["documents"][0]
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return tmp_path, scratch, early


def new_doc(scratch, slug="later", body="Later line.", kind="report"):
    source = scratch / f"{slug}.md"
    source.write_bytes(text(slug.title(), body))
    return run(
        "doc", "new", "--topic", TOPIC, "--kind", kind, "--slug", slug,
        "--title", slug.title(), "--from", str(source), *AGENT, "--apply",
    )["data"]["document"]  # fmt: skip


def publish(scratch, doc_id, body, name="next.md"):
    source = scratch / name
    source.write_bytes(text("Next", body))
    return run(
        "doc", "publish", "--new-version",
        doc_id, "--from", str(source), "--force-unread", *AGENT,
        "--apply",
    )["data"]["document"]  # fmt: skip


INGEST_WARNINGS = []


def old_ingest_drift(context, topic_ids=None):
    """Capture external bytes and lossless feedback without rewriting the document."""
    from expnote.db import now_iso
    from expnote.research.annotation_store import store_path
    from expnote.research.writeback import _append_audit, project_state_dir

    project = context.entry.id
    from expnote.research.decision_store import ensure_domain

    # Every discuss command starts here: the decision store gets its domain
    # column (and backup) on the first one, as the discussion store migrates.
    ensure_domain(project)
    if not store_path(project).is_file():
        return []
    ctx = WriteContext.for_project(context)
    items = []
    changed = False
    touched_topics = set()
    with write_lock(ctx), AnnotationStore.open(project) as store, store.transaction():
        if getattr(store, "migrated", False):
            changed = True
        for doc in store.rows("discussion_docs"):
            if topic_ids is not None and doc["topic_id"] not in topic_ids:
                continue
            path = file_path(context.resolved, doc["file_key"])
            if not path.is_file():
                continue
            try:
                raw = path.read_bytes()
            except OSError as error:
                INGEST_WARNINGS.append(
                    {
                        "code": "FILE_UNREADABLE",
                        "message": f"{doc['file_key']}: {error.strerror}; its "
                        "edits were not read this time",
                    }
                )
                continue
            sha = digest(raw)
            if sha == doc["disk_sha256"]:
                continue
            base_sha = doc["disk_sha256"]
            base_path = project_state_dir(project) / "revisions" / f"{base_sha}.md"
            if not base_path.is_file():
                base_sha = doc["current_sha256"]
                base_path = project_state_dir(project) / "revisions" / f"{base_sha}.md"
            base_ver = store.conn.execute(
                "SELECT version_seq FROM doc_versions "
                "WHERE doc_id=? AND sha256=? ORDER BY version_seq DESC LIMIT 1",
                (doc["doc_id"], base_sha),
            ).fetchone()
            base_seq = (
                base_ver["version_seq"]
                if base_ver
                else doc["current_version_seq"]
            )
            old_lines = base_path.read_bytes().decode("utf-8-sig").splitlines()
            new_lines = raw.decode("utf-8-sig").splitlines()
            persist_revision(project, raw)
            seq = (
                max(
                    v["version_seq"]
                    for v in store.rows("doc_versions")
                    if v["doc_id"] == doc["doc_id"]
                )
                + 1
            )
            version = dict(
                doc_id=doc["doc_id"],
                version_seq=seq,
                sha256=sha,
                parent_sha256=doc["disk_sha256"],
                source="external_edit",
                canonical=0,
                author_type="user",
                round_no=store.open_round_no(doc["topic_id"]),
                created_at=now_iso(),
            )
            store.insert("doc_versions", version)
            store.event("version", doc["doc_id"], "ingest", None, version)
            store.conn.execute(
                "UPDATE discussion_docs SET disk_sha256=? WHERE doc_id=?",
                (sha, doc["doc_id"]),
            )
            changed = True
            touched_topics.add(doc["topic_id"])
            base_loc = dict(path=doc["file_key"], versionSeq=base_seq, sha256=base_sha)
            edit_loc = dict(path=doc["file_key"], versionSeq=seq, sha256=sha)
            for spec in edit_items(
                old_lines,
                new_lines,
                base_loc,
                edit_loc,
                signatures=mark_signatures(context, store),
            ):
                item = store.ingest(
                    doc["doc_id"],
                    base_sha=base_sha,
                    edited_sha=sha,
                    hunk_no=spec["key"],
                    body=spec["body"],
                    anchor=spec["anchor"],
                    kind=spec["kind"],
                    edit=spec["edit"],
                    edited_seq=seq,
                    base_seq=base_seq,
                    attribution=spec["attribution"],
                )
                if item:
                    items.append(item)
                    if spec.get("warning"):
                        INGEST_WARNINGS.append(
                            {
                                "code": "EMPTY_USER_COMMENT",
                                "message": f"{doc['file_key']}:{spec['warning']}: "
                                "a by user: marker with no comment text; recorded "
                                "with the marker line as its body",
                            }
                        )
    if changed:
        try:
            _append_audit(ctx, {"command": "discuss ingest", "op": "store-mutation"})
        except OSError:
            pass
        with AnnotationStore.open(project) as store:
            try:
                annotation_export.sync_export(
                    store,
                    ctx,
                    annotations_export_path(context),
                    command="discuss ingest",
                )
            except (ResearchError, OSError):
                pass
            if touched_topics:
                try:
                    sync_feedback_export(context, store)
                except (ResearchError, OSError):
                    pass
    return items


def test_publish_writes_no_file_and_keeps_disk_sha(world):
    _, scratch, early = world
    assert early["disk_sha256"] == early["current_sha256"]
    before = listing()
    later = new_doc(scratch)
    assert later["file_key"].endswith(f"{TOPIC}/reports/02_later.md")
    assert later["disk_sha256"] == ""
    assert not file_path(open_project("mockid").resolved, later["file_key"]).exists()
    assert stored(later["current_sha256"]) == text("Later", "Later line.")
    newer = publish(scratch, early["doc_id"], "Second line.")
    assert newer["current_version_seq"] == 2
    assert stored(newer["current_sha256"]) == text("Next", "Second line.")
    assert doc_row(early["doc_id"])["disk_sha256"] == early["disk_sha256"]
    # The old form, by the tracked path, follows the same flow.
    source = scratch / "third.md"
    source.write_bytes(text("Third", "Third line."))
    run(
        "publish", "reports/01_early.md", "--topic", TOPIC, "--from", str(source),
        "--force-unread", "--new-version", "--apply",
    )  # fmt: skip
    row = doc_row(early["doc_id"])
    assert row["current_version_seq"] == 3
    assert row["disk_sha256"] == early["disk_sha256"]
    assert stored(row["current_sha256"]) == text("Third", "Third line.")
    assert listing() == before
    shown = run("doc", "show", early["doc_id"])["data"]["text"]
    assert "Third line." in shown
    assert "Early line." in run("show", early["doc_id"], "--version", "1")["data"][
        "text"
    ]
    assert "+Third line." in run("diff", early["doc_id"])["data"]["unified"]


def test_new_document_is_not_created_over_a_file(world):
    _, scratch, _ = world
    (root() / TOPIC / "reports/02_taken.md").write_bytes(b"placeholder")
    source = scratch / "taken.md"
    source.write_bytes(text("Taken", "Line."))
    out = run(
        "doc", "new", "--topic", TOPIC, "--kind", "report", "--slug", "taken",
        "--title", "Taken", "--from", str(source), *AGENT, "--apply", code=5,
    )  # fmt: skip
    assert out["error"]["code"] == "CONFLICT"


def test_doc_new_needs_an_agent_and_previews_by_default(world):
    _, scratch, _ = world
    source = scratch / "x.md"
    source.write_bytes(text("X", "Line."))
    args = ("doc", "new", "--topic", TOPIC, "--kind", "note", "--slug", "x",
            "--title", "X", "--from", str(source))  # fmt: skip
    assert run(*args, code=2)["error"]["code"] == "USAGE_BAD_ACTOR"
    before = counts()
    preview = run(*args, *AGENT, code=4)["data"]
    assert preview["applied"] is False and preview["document"]["doc_kind"] == "note"
    assert counts() == before


def test_disk_edit_creates_no_version_or_annotation(world):
    from fastapi.testclient import TestClient

    from expnote.research.web_routes import create_research_app

    _, scratch, early = world
    path = file_path(open_project("mockid").resolved, early["file_key"])
    path.write_bytes(path.read_bytes() + b"\nAdded by hand. by user: a remark\n")
    before = counts()
    run("read", "--topic", TOPIC)
    run("show", early["doc_id"])
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    page = client.get(
        f"/api/research/projects/mockid/discussions/docs/{early['doc_id']}"
    )
    assert page.status_code == 200, page.text
    assert "a remark" not in page.json()["data"]["html"]
    assert counts() == before
    assert "a remark" not in run("show", early["doc_id"])["data"]["text"]


def test_old_ingest_drift_after_new_publishes_creates_nothing(world):
    """An old server process still runs the removed ingest_drift on every
    page; after new-style writes it finds nothing to ingest."""
    tmp_path, scratch, early = world
    later = new_doc(scratch)
    publish(scratch, early["doc_id"], "Second line.")
    publish(scratch, later["doc_id"], "Later second.", name="later2.md")
    run("doc", "export", early["doc_id"], "--apply")
    before, files = counts(), listing()
    assert old_ingest_drift(open_project("mockid")) == []
    assert counts() == before
    assert listing() == files


def test_export_and_export_diverged(world):
    _, scratch, early = world
    later = new_doc(scratch)
    path = file_path(open_project("mockid").resolved, later["file_key"])
    preview = run("doc", "export", later["doc_id"], code=4)["data"]
    assert preview["applied"] is False and not path.exists()
    out = run("doc", "export", later["doc_id"], "--apply")["data"]
    assert out["ownPath"] is True and Path(out["path"]) == path
    assert path.read_bytes() == text("Later", "Later line.")
    assert doc_row(later["doc_id"])["disk_sha256"] == later["current_sha256"]
    # A newer version exports over the file expnote wrote.
    newer = publish(scratch, later["doc_id"], "Later second.")
    run("doc", "export", later["doc_id"], "--apply")
    assert digest(path.read_bytes()) == newer["current_sha256"]
    # A file changed outside expnote is not overwritten without --force.
    path.write_bytes(b"changed by hand\n")
    err = run("doc", "export", later["doc_id"], "--apply", code=5)["error"]
    assert err["code"] == "EXPORT_DIVERGED" and "import-comments" in err["remediation"]
    assert path.read_bytes() == b"changed by hand\n"
    run("doc", "export", later["doc_id"], "--version", "1", "--force", "--apply")
    assert path.read_bytes() == text("Later", "Later line.")
    assert doc_row(later["doc_id"])["disk_sha256"] == later["current_sha256"]
    # Elsewhere: a directory takes the document's file name.
    dest = scratch / "out"
    dest.mkdir()
    run("doc", "export", later["doc_id"], "--dest", str(dest), "--apply")
    assert (dest / "02_later.md").read_bytes() == text("Next", "Later second.")
    (dest / "02_later.md").write_bytes(b"other\n")
    out = run("doc", "export", later["doc_id"], "--dest", str(dest), "--apply", code=5)
    assert out["error"]["code"] == "EXPORT_DIVERGED"
    assert doc_row(later["doc_id"])["disk_sha256"] == later["current_sha256"]


def test_import_comments_takes_only_marked_paragraphs(world):
    _, scratch, early = world
    current = text("Early", "Early line.").decode()
    edited = current.replace(
        "Early line.\n",
        "Early line. by user: why this line?\n\nAn unmarked addition.\n\n"
        "by user: a second remark\nthat continues here\n",
    )
    source = scratch / "comments.md"
    source.write_text(edited, encoding="utf-8")
    args = ("doc", "import-comments", early["doc_id"], "--from", str(source))
    before = counts()
    assert run(*args, *AGENT, code=4)["data"]["applied"] is False
    assert counts() == before
    out = run(*args, *AGENT, "--apply")
    data = out["data"]
    assert len(data["imported"]) == 2 and data["ignoredChanges"] >= 1
    assert "UNMARKED_CHANGES_IGNORED" in [w["code"] for w in out["warnings"]]
    with AnnotationStore.open_for_preview("mockid") as store:
        anns = [store.get("annotations", i) for i in data["imported"]]
    assert [a["body"] for a in anns] == [
        "why this line?",
        "a second remark\nthat continues here",
    ]
    assert {a["attribution"] for a in anns} == {"marked"}
    assert {a["version_seq"] for a in anns} == {1}
    assert {a["version_sha256"] for a in anns} == {early["current_sha256"]}
    assert not any("unmarked" in a["body"] for a in anns)
    assert counts()[0] == before[0]  # no version
    # The same file again adds nothing; a later copy adds only its new comment.
    assert run(*args, *AGENT, "--apply")["data"]["imported"] == []
    path = Path(args[args.index("--from") + 1])
    path.write_bytes(path.read_bytes() + b"\nby user: one more\n")
    again = run(*args, *AGENT, "--apply")["data"]
    assert len(again["imported"]) == 1 and again["alreadyImported"] == len(anns)
    # Typed errors for a file that cannot be read as text.
    (scratch / "latin.md").write_bytes("caf\xe9 by user: x\n".encode("latin-1"))
    bad = run("doc", "import-comments", early["doc_id"], "--from",
              str(scratch / "latin.md"), *AGENT, "--apply", code=2)  # fmt: skip
    assert bad["error"]["code"] == "USAGE_NOT_UTF8"
    bad = run("doc", "import-comments", early["doc_id"], "--from", str(scratch),
              *AGENT, "--apply", code=2)  # fmt: skip
    assert bad["error"]["code"] == "USAGE_NOT_A_FILE"


def test_write_revisions_lets_revision_text_read_every_version(world):
    _, scratch, early = world
    later = new_doc(scratch)
    publish(scratch, later["doc_id"], "Later second.")
    with AnnotationStore.open_for_preview("mockid") as store:
        shas = [v["sha256"] for v in store.rows("doc_versions")]
    assert len(shas) == 3
    # The stored text is readable with no revision file (dual carrier reads).
    assert digest(revision_text("mockid", shas[-1]).encode()) == shas[-1]
    with pytest.raises(ResearchError):
        revision_text("mockid", "0" * 64)
    preview = run("doc", "write-revisions", code=4)["data"]
    assert sorted(preview["missing"]) == sorted(shas) and preview["written"] == []
    out = run("doc", "write-revisions", "--apply")["data"]
    assert sorted(out["written"]) == sorted(preview["missing"])
    for sha in shas:
        assert digest(revision_text("mockid", sha).encode()) == sha
    again = run("doc", "write-revisions", "--apply")["data"]
    assert again["written"] == [] and again["missing"] == []


def test_ensure_domain_runs_on_the_first_command(world, monkeypatch):
    from expnote.research import decision_store

    seen = []
    real = decision_store.ensure_domain
    monkeypatch.setattr(
        decision_store, "ensure_domain", lambda p: (seen.append(p), real(p))
    )
    run("topic", "list")
    assert seen == ["mockid"]
    run("doc", "show", world[2]["doc_id"])
    assert seen == ["mockid", "mockid"]


def test_read_commands_do_not_take_the_write_lock(world, monkeypatch):
    from expnote.research import discussions

    def refuse(ctx):
        raise AssertionError("write lock taken by a read")

    monkeypatch.setattr(discussions, "write_lock", refuse)
    doc_id = world[2]["doc_id"]
    run("read", "--topic", TOPIC)
    run("show", doc_id)
    run("diff", doc_id, "--from", "1", "--to", "1")
    run("find", "Early", "--topic", TOPIC)


def test_import_copies_the_folder_and_stores_text(world):
    tmp_path, _, _ = world
    source = tmp_path / "external" / "20261208_imported"
    (source / "reports").mkdir(parents=True)
    (source / "01_summary.md").write_bytes(text("Summary", "Imported line."))
    (source / "reports/02_a.md").write_bytes(text("A", "Report line."))
    before = listing()
    docs = run(
        "import", str(source), "--topic", "20261208_imported", "--apply"
    )["data"]["documents"]
    assert len(docs) == 2
    added = {k: v for k, v in listing().items() if k not in before}
    target = root() / "20261208_imported"
    assert added == {
        str(target / "01_summary.md"): hashlib.sha256(
            text("Summary", "Imported line.")
        ).hexdigest(),
        str(target / "reports/02_a.md"): hashlib.sha256(
            text("A", "Report line.")
        ).hexdigest(),
    }
    with AnnotationStore.open_for_preview("mockid") as store:
        rows = [
            d for d in store.rows("discussion_docs")
            if d["topic_id"] == "20261208_imported"
        ]
    assert all(d["disk_sha256"] == d["current_sha256"] for d in rows)
    assert {stored(d["current_sha256"]) for d in rows} == {
        text("Summary", "Imported line."),
        text("A", "Report line."),
    }

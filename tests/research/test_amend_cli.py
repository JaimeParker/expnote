"""Amend a version in place from the CLI and the Web UI: a document with a
recorded version says whether a change amends it or is a new version, and an
amended version keeps its number and its annotations, which follow the edit.

All content is invented placeholder text.
"""

from __future__ import annotations

import json

import pytest
from test_document_records import V1, World, run, write_agent

from expnote.research import annotation_export
from expnote.research.annotation_store import TABLES, AnnotationStore

V1_FIXED = V1.replace(
    "Widgets are placed on the bench.", "Widgets are set on the bench."
)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def add_annotation(world):
    """An agent's thread on the passage, published at once."""
    with world.store() as store, store.transaction():
        doc = store.get("discussion_docs", world.doc)
        return store.add_annotation(
            world.doc,
            expected_version=doc["current_sha256"],
            body="Placeholder remark.",
            anchor={
                "exact": "Widgets are placed on the bench",
                "sectionPath": ["1. Setup"],
                "targetKind": "text",
            },
            author_type="agent",
            author_id="agent:model-x",
            author_model="model-x",
        )


def _publish(world, text, *flags, code=0):
    return run(
        "doc", "publish", world.doc, "--from", world.file("next.md", text),
        *flags, "--agent", "model-x", code=code,
    )  # fmt: skip


def test_a_change_without_a_choice_is_refused_with_both_commands(world):
    refused = _publish(world, V1_FIXED, "--apply", code=2)
    assert refused["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    remediation = refused["error"]["remediation"]
    assert "--amend --apply" in remediation
    assert "--new-version --apply" in remediation
    both = _publish(world, V1_FIXED, "--amend", "--new-version", "--apply", code=2)
    assert both["error"]["code"] == "USAGE_BAD_OPTION"
    assert world.rows("SELECT * FROM doc_versions WHERE doc_id=?", world.doc)


def test_amend_keeps_the_number_and_the_annotation_follows_the_edit(world):
    ann = add_annotation(world)
    dry = _publish(world, V1_FIXED, "--amend", code=4)["data"]
    (follow,) = dry["annotationsFollow"]
    assert follow["id"] == ann["id"]
    assert follow["quoteChange"] == {
        "before": "Widgets are placed on the bench",
        "after": "Widgets are set on the bench",
    }
    assert world.rows("SELECT * FROM doc_version_amends") == []

    done = write_agent(
        "doc", "publish", world.doc, "--from", world.file("next.md", V1_FIXED),
        "--amend",
    )["data"]  # fmt: skip
    text = json.dumps(done)
    assert '"amendRev": 1' in text and '"seq": 1' in text

    (version,) = world.rows(
        "SELECT version_seq FROM doc_versions WHERE doc_id=?", world.doc
    )
    assert version["version_seq"] == 1
    (amend,) = world.rows("SELECT * FROM doc_version_amends")
    assert (amend["version_seq"], amend["rev"], amend["author_type"]) == (
        1, 1, "agent",
    )  # fmt: skip

    shown = run("doc", "show", world.doc, "--annotations")["data"]
    assert shown["versionSeq"] == 1 and shown["amendRev"] == 1
    (item,) = [a for a in shown["annotations"] if a["id"] == ann["id"]]
    assert (item["anchorRev"], item["amendRev"]) == (0, 1)
    assert item["quoteChange"]["after"] == "Widgets are set on the bench"
    assert item["anchor"]["sourceAtAnchor"]["rev"] == 0
    assert "set on the bench" in item["anchor"]["source"]["excerpt"]

    with world.store() as store:
        events = [
            (r["entity_type"], r["action"])
            for r in store.conn.execute(
                "SELECT entity_type, action FROM annotation_events "
                "WHERE action='amend'"
            )
        ]
    assert ("version", "amend") in events and ("doc", "amend") in events


def test_a_new_version_after_an_amendment_follows_the_amended_text(world):
    write_agent(
        "doc", "publish", world.doc, "--from", world.file("a.md", V1_FIXED),
        "--amend",
    )  # fmt: skip
    write_agent(
        "doc", "publish", world.doc, "--from",
        world.file("b.md", V1_FIXED + "\nMore text.\n"), "--new-version",
    )  # fmt: skip
    rows = world.rows(
        "SELECT version_seq, parent_sha256 FROM doc_versions WHERE doc_id=? "
        "ORDER BY version_seq",
        world.doc,
    )
    (amend,) = world.rows("SELECT sha256 FROM doc_version_amends")
    assert [r["version_seq"] for r in rows] == [1, 2]
    assert rows[1]["parent_sha256"] == amend["sha256"]


def test_amendments_survive_a_jsonl_backup_and_its_replace_restore(world):
    write_agent(
        "doc", "publish", world.doc, "--from", world.file("a.md", V1_FIXED),
        "--amend",
    )  # fmt: skip
    with world.store() as store:
        records = {t: store.rows(t) for t in TABLES}
        assert records["doc_version_amends"]
        with store.transaction():
            annotation_export.restore_rows(store, records, replace=True)
        again = store.rows("doc_version_amends")
    assert again == records["doc_version_amends"]


def test_an_amend_row_is_written_in_order_whatever_the_backup_order(world):
    for name, text in (("a.md", V1_FIXED), ("b.md", V1_FIXED + "\nTwice.\n")):
        write_agent(
            "doc", "publish", world.doc, "--from", world.file(name, text),
            "--amend",
        )  # fmt: skip
    with world.store() as store:
        records = {t: store.rows(t) for t in TABLES}
    records["doc_version_amends"] = records["doc_version_amends"][::-1]
    with AnnotationStore.memory() as fresh, fresh.transaction():
        annotation_export.restore_rows(fresh, records, checked=True)
        assert [r["rev"] for r in fresh.rows("doc_version_amends")] == [1, 2]


# ---- Runs documents --------------------------------------------------------------


def _runs_world(tmp_path):
    import re

    from fastapi.testclient import TestClient
    from test_runs_doc_annotations import BASE, _annotate, _sha

    from expnote.web import create_app
    from tests.test_runs_shell import _workspace

    state = _workspace(tmp_path)
    client = TestClient(
        create_app(tmp_path, state_dir=state, research=False),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    headers = {"X-Expnote-Token": token}
    old = "# Heading\n\ntext"
    made = _annotate(client, headers, _sha(old), exact="text")
    assert made.status_code == 200, made.text
    return client, headers, state, BASE, made.json()["data"]["annotation"], old


def test_a_runs_document_save_names_its_mode_and_an_amend_keeps_the_version(
    tmp_path,
):
    import hashlib

    client, headers, _state, base, ann, old = _runs_world(tmp_path)
    expected = hashlib.sha256(old.encode()).hexdigest()
    new = "# Heading\n\ntext, fixed"
    refused = client.put(
        f"{base}/body", headers=headers,
        json={"body": new, "expectedSha256": expected},
    )  # fmt: skip
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "VERSION_CHOICE_REQUIRED"
    done = client.put(
        f"{base}/body", headers=headers,
        json={"body": new, "expectedSha256": expected, "mode": "amend"},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert data["version"] == {"seq": 1, "amendRev": 1} and data["amended"] is True
    page = data["annotation"]
    assert (page["versionSeq"], page["amendRev"]) == (1, 1)
    (item,) = page["annotations"]
    assert (item["id"], item["anchorRev"]) == (ann["id"], 0)
    assert page["earlierOpen"] == []
    assert set(page["revisionHtml"]) == {"0"}
    assert [a["rev"] for a in page["amends"]] == [1]


def test_doc_update_of_an_annotated_runs_document_needs_the_choice(tmp_path):
    from test_runs_doc_annotations import runner

    from expnote.cli import app as cli_app

    client, _headers, state, base, _ann, _old = _runs_world(tmp_path)
    args = ["doc", "update", "doc-a", "--workspace-dir", str(state)]
    refused = runner.invoke(cli_app, [*args, "--body", "# Heading\n\nfixed"])
    assert refused.exit_code == 2
    assert "VERSION_CHOICE_REQUIRED" in refused.output
    assert client.get("/api/docs/doc-a").json()["body"] == "# Heading\n\ntext"
    done = runner.invoke(
        cli_app, [*args, "--body", "# Heading\n\nfixed", "--amend", "--json"]
    )
    assert done.exit_code == 0, done.output
    data = json.loads(done.stdout)
    assert data["version"] == {"seq": 1, "amendRev": 1} and data["amended"] is True
    page = client.get(f"{base}/annotations").json()["data"]
    assert (page["versionSeq"], page["amendRev"]) == (1, 1)
    assert len(page["annotations"]) == 1

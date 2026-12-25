"""Runs documents: write authorization, atomic edits, strict read-only reads.

Each test names the behaviour it pins: the PATCH route's authorization and
workspace handling, compare-and-set edits, the two-store (workspace
`expnote.sqlite` + `annotations.sqlite`) rollback, version identity, the agent
`doc reply`, and reads that must never write."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import doc_capabilities, doc_inbox, runs_docs
from expnote.research.annotation_store import (
    TWO_STORE_BACKUP,
    TWO_STORE_MARKER,
    AnnotationStore,
)
from expnote.web import create_app
from tests.research.test_runs_doc_annotations import (
    BASE,
    DOC,
    _annotate,
    _annotations,
    _link_other,
    _sha,
)
from tests.test_runs_shell import _workspace

runner = CliRunner()
BODY = "# Heading\n\ntext"


@pytest.fixture
def world(tmp_path):
    state = _workspace(tmp_path)
    client = TestClient(
        create_app(tmp_path, state_dir=state, research=False),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    return client, {"X-Expnote-Token": token}, state, tmp_path


def _row(state, doc_id=DOC):
    with closing(sqlite3.connect(state / "expnote.sqlite")) as conn:
        return conn.execute(
            "SELECT title, body, updated_at, deleted_at FROM docs WHERE id=?",
            (doc_id,),
        ).fetchone()


def _patch(client, headers, payload, *, doc=DOC, **params):
    if "body" in payload:  # a tracked document's edit names its version mode
        payload = {"mode": "new-version", **payload}
    return client.patch(
        f"/api/docs/{doc}", headers=headers, json=payload, params=params
    )


def _updated_at(client):
    return client.get(f"/api/docs/{DOC}").json()["updated_at"]


# ---- PATCH /api/docs/{id} authorization ----------


def test_patch_needs_the_write_token_and_a_local_origin(world):
    client, headers, state, _tmp = world
    payload = {"expected_updated_at": _updated_at(client), "body": "changed"}
    assert _patch(client, {}, payload).status_code == 403
    wrong = {**headers, "Origin": "http://evil.example"}
    assert _patch(client, wrong, payload).status_code == 403
    assert _row(state)[1] == BODY
    ok = _patch(client, {**headers, "Origin": "http://127.0.0.1:8812"}, payload)
    assert ok.status_code == 200, ok.text
    assert _row(state)[1] == "changed"


def test_patch_unknown_workspace_is_404_and_a_linked_one_is_403(world, monkeypatch):
    client, headers, state, tmp_path = world
    payload = {"expected_updated_at": _updated_at(client), "body": "changed"}
    assert _patch(client, headers, payload, ws="w0123456789").status_code == 404
    key, other_state = _link_other(tmp_path, monkeypatch)
    far = _row(other_state, "far-doc")
    refused = _patch(
        client,
        headers,
        {"expected_updated_at": far[2], "body": "hijack"},
        doc="far-doc",
        ws=key,
    )
    assert refused.status_code == 403, refused.text
    assert _row(other_state, "far-doc") == far
    assert _row(state)[1] == BODY  # never fell back to the current workspace
    assert not (other_state / "annotations.sqlite").exists()


def test_patch_honours_the_effective_edit_switch(world):
    client, headers, state, _tmp = world
    doc_capabilities.set_switches("global", "runs_doc", edit=False)
    refused = _patch(
        client, headers, {"expected_updated_at": _updated_at(client), "body": "no"}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "EDIT_DISABLED"
    assert _row(state)[1] == BODY
    refresh = client.post(f"/api/docs/{DOC}/charts/c1/refresh", headers=headers)
    assert refresh.status_code == 403


# ---- compare-and-set -------------------------------------------------------------


def test_two_edits_in_the_same_second_cannot_both_win(world):
    client, headers, state, _tmp = world
    stamp = _updated_at(client)
    first = _patch(client, headers, {"expected_updated_at": stamp, "body": "one"})
    second = _patch(client, headers, {"expected_updated_at": stamp, "body": "two"})
    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    assert _row(state)[1] == "one"
    assert first.json()["updated_at"] != stamp  # the clock may not have moved
    third = _patch(
        client,
        headers,
        {"expected_updated_at": first.json()["updated_at"], "body": "three"},
    )
    assert third.status_code == 200, third.text
    assert third.json()["updated_at"] not in (stamp, first.json()["updated_at"])


def test_put_body_refuses_a_stale_sha_and_a_deleted_document(world):
    client, headers, state, _tmp = world
    stale = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version",
            "body": "x", "expectedSha256": _sha("not the body")},
    )
    assert stale.status_code == 409, stale.text
    assert _row(state)[1] == BODY
    assert (
        runner.invoke(
            cli_app, ["doc", "delete", DOC, "--workspace-dir", str(state)]
        ).exit_code
        == 0
    )
    gone = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version", "body": "x", "expectedSha256": _sha(BODY)},
    )
    assert gone.status_code == 404, gone.text


def test_an_annotation_on_a_deleted_document_is_refused(world):
    client, headers, state, _tmp = world
    assert (
        runner.invoke(
            cli_app, ["doc", "delete", DOC, "--workspace-dir", str(state)]
        ).exit_code
        == 0
    )
    assert _annotate(client, headers, _sha(BODY)).status_code == 404
    assert client.get(f"{BASE}/annotations").status_code == 404


# ---- the two-store write ----------------------------------------------------------


def _both_unchanged(state, before_row, before_versions):
    assert _row(state) == before_row
    assert not (state / TWO_STORE_MARKER).exists()
    assert not (state / TWO_STORE_BACKUP).exists()
    assert _versions(state) == before_versions


def _versions(state):
    path = state / "annotations.sqlite"
    if not path.exists():
        return None
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM doc_versions").fetchone()[0]


def test_a_sidecar_failure_rolls_the_workspace_edit_back(world, monkeypatch):
    client, headers, state, _tmp = world
    assert _annotate(client, headers, _sha(BODY)).status_code == 200
    before, versions = _row(state), _versions(state)

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(runs_docs, "record_edit_in", broken)
    response = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version",
            "body": "never lands", "expectedSha256": _sha(BODY)},
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "ANNOTATION_STORE_FAILED"
    _both_unchanged(state, before, versions)
    patched = _patch(
        client, headers, {"expected_updated_at": before[2], "body": "never lands"}
    )
    assert patched.status_code == 503, patched.text
    assert patched.json()["code"] == "ANNOTATION_STORE_FAILED"
    _both_unchanged(state, before, versions)


def test_a_failed_commit_marker_leaves_both_stores_untouched(world, monkeypatch):
    client, headers, state, _tmp = world
    assert _annotate(client, headers, _sha(BODY)).status_code == 200
    before, versions = _row(state), _versions(state)

    def refuse(*_args, **_kwargs):
        raise OSError("read-only file system")

    monkeypatch.setattr("expnote.research.annotation_store._write_marker", refuse)
    response = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version",
            "body": "never lands", "expectedSha256": _sha(BODY)},
    )
    assert response.json()["error"]["code"] == "ANNOTATION_STORE_FAILED"
    _both_unchanged(state, before, versions)
    monkeypatch.undo()
    again = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version", "body": "lands", "expectedSha256": _sha(BODY)},
    )
    assert again.status_code == 200, again.text
    assert _row(state)[1] == "lands"


# ---- version identity ----------


def test_returning_to_an_earlier_body_still_appends_a_version(world):
    client, headers, state, _tmp = world
    a, b = BODY, "# Heading\n\nsecond"
    assert _annotate(client, headers, _sha(a)).status_code == 200
    for new, old in ((b, a), (a, b)):
        done = client.put(
            f"{BASE}/body",
            headers=headers,
            json={"mode": "new-version", "body": new, "expectedSha256": _sha(old)},
        )
        assert done.status_code == 200, done.text
    with AnnotationStore.open_at_readonly(state / "annotations.sqlite") as store:
        seqs = [
            r["version_seq"]
            for r in store.conn.execute(
                "SELECT version_seq FROM doc_versions ORDER BY version_seq"
            )
        ]
    assert seqs == [1, 2, 3]  # A, B, A again: three versions, not two
    data = _annotations(client)
    assert data["capabilities"]["annotate"] is True
    assert data["versionSeq"] == 3
    old = _annotations(client, version=1)  # same text as now, an old version
    assert old["capabilities"] == {
        "annotate": False,
        "edit": False,
        "editLock": "historical_version",
        "configError": None,
        "editSource": "lock",
        "readonlyReason": "historical version",
    }
    assert [x["body"] for x in old["annotations"]] == ["a note"]
    again = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={"body": "on the new A", "anchor": {"exact": "Heading"},
              "expectedSha256": _sha(a)},
    )  # fmt: skip
    assert again.status_code == 200, again.text
    assert again.json()["data"]["annotation"]["version_seq"] == 3


# ---- the agent's reply ----------


def _reply(state, ident, *extra):
    return runner.invoke(
        cli_app,
        ["doc", "reply", ident, "--body", "done", "--workspace-dir", str(state),
         "--json", *extra],
    )  # fmt: skip


def test_doc_reply_previews_then_records_an_agent_reply(world):
    client, headers, state, tmp_path = world
    ann = _annotate(client, headers, _sha(BODY)).json()["data"]["annotation"]
    preview = _reply(state, ann["id"])
    assert preview.exit_code == 4, preview.output
    assert _annotations(client)["annotations"][0]["replies"] == []
    applied = _reply(state, ann["id"], "--status", "answered", "--apply")
    assert applied.exit_code == 0, applied.output
    current = _annotations(client)["annotations"][0]
    assert [r["author_type"] for r in current["replies"]] == ["agent"]
    assert current["status"] == "answered"
    events = (state / "events.jsonl").read_text().splitlines()
    assert json.loads(events[-1])["type"] == "doc.reply"
    refused = runner.invoke(
        cli_app,
        ["doc", "reply", ann["id"], "--body", "x", "--agent", "user", "--apply",
         "--workspace-dir", str(state)],
    )  # fmt: skip
    assert refused.exit_code != 0
    bad = _reply(state, "ANN-9999", "--apply")
    assert bad.exit_code != 0


def test_doc_reply_is_refused_for_a_deleted_document(world):
    client, headers, state, _tmp = world
    ann = _annotate(client, headers, _sha(BODY)).json()["data"]["annotation"]
    assert (
        runner.invoke(
            cli_app, ["doc", "delete", DOC, "--workspace-dir", str(state)]
        ).exit_code
        == 0
    )
    assert _reply(state, ann["id"], "--apply").exit_code != 0


# ---- the inbox ----------


def test_the_inbox_lists_exact_counts_and_drops_deleted_documents(world):
    client, headers, state, tmp_path = world
    ann = _annotate(client, headers, _sha(BODY), body="please check").json()["data"][
        "annotation"
    ]
    items = doc_inbox.workspace_items(tmp_path, state, "current")
    assert [i["body"] for i in items] == ["please check"]
    with AnnotationStore.open_at_readonly(state / "annotations.sqlite") as store:
        from expnote.research import annotation_activity

        buckets = annotation_activity.document_activity(store)
    assert [a["id"] for a in buckets["awaiting"]] == [ann["id"]]
    assert buckets["unread"] == []
    assert _reply(state, ann["id"], "--apply").exit_code == 0
    with AnnotationStore.open_at_readonly(state / "annotations.sqlite") as store:
        buckets = annotation_activity.document_activity(store)
    assert [(u["id"], u["unreadCount"]) for u in buckets["unread"]] == [(ann["id"], 1)]
    assert (
        runner.invoke(
            cli_app, ["doc", "delete", DOC, "--workspace-dir", str(state)]
        ).exit_code
        == 0
    )
    assert doc_inbox.workspace_items(tmp_path, state, "current") == []
    listed = runner.invoke(
        cli_app, ["doc", "inbox", "--workspace-dir", str(state), "--json"]
    )
    assert json.loads(listed.stdout)["documentAnnotations"] == []


def test_the_inbox_never_upgrades_or_creates_anything(tmp_path):
    state = _workspace(tmp_path)
    with closing(sqlite3.connect(state / "expnote.sqlite")) as conn:
        conn.execute("PRAGMA user_version=1")
        conn.commit()
    before = (state / "expnote.sqlite").read_bytes()
    warnings = []
    assert (
        doc_inbox.workspace_items(tmp_path, state, "current", warnings=warnings) == []
    )
    assert (state / "expnote.sqlite").read_bytes() == before
    assert not (state / "annotations.sqlite").exists()
    listed = runner.invoke(
        cli_app, ["doc", "inbox", "--workspace-dir", str(state), "--json"]
    )
    assert listed.exit_code == 0, listed.output
    assert (state / "expnote.sqlite").read_bytes() == before


def test_linked_workspaces_not_registered_are_not_listed(monkeypatch, tmp_path):
    from expnote.research import app_shell

    monkeypatch.setattr(
        doc_inbox.app_shell if hasattr(doc_inbox, "app_shell") else app_shell,
        "list_workspaces",
        lambda *a, **k: [],
        raising=False,
    )
    assert doc_inbox.linked_workspace_items("mockid") == []


# ---- global switches, standalone ----------


def test_the_global_capabilities_routes_exist_without_the_research_shell(world):
    client, headers, _state, _tmp = world
    got = client.get("/api/research/document-capabilities")
    assert got.status_code == 200, got.text
    kinds = {row["kind"]: row for row in got.json()["data"]["kinds"]}
    assert kinds["runs_doc"]["edit"]["value"] is True
    put = client.put(
        "/api/research/document-capabilities",
        headers=headers,
        json={"kind": "runs_doc", "edit": False},
    )
    assert put.status_code == 200, put.text
    again = client.get("/api/research/document-capabilities").json()["data"]["kinds"]
    assert {row["kind"]: row for row in again}["runs_doc"]["edit"]["value"] is False
    assert (
        client.put(
            "/api/research/document-capabilities",
            json={"kind": "runs_doc", "edit": True},
        ).status_code
        == 403
    )


def test_a_corrupt_global_file_fails_closed_everywhere(world):
    client, headers, state, _tmp = world
    doc_capabilities.global_path().parent.mkdir(parents=True, exist_ok=True)
    doc_capabilities.global_path().write_text("this is = [not toml", encoding="utf-8")
    broken = doc_capabilities.global_path().read_text()
    got = client.get("/api/research/document-capabilities")
    assert got.status_code >= 400
    assert "CONFIG_INVALID" in got.text
    caps = _annotations(client)["capabilities"]
    assert caps["annotate"] is False and caps["edit"] is False
    assert _annotate(client, headers, _sha(BODY)).status_code == 403
    blocked = _patch(
        client, headers, {"expected_updated_at": _updated_at(client), "body": "x"}
    )
    assert blocked.status_code in (403, 422) and "CONFIG_INVALID" in blocked.text
    put = client.put(
        "/api/research/document-capabilities",
        headers=headers,
        json={"kind": "runs_doc", "edit": True},
    )
    assert put.status_code >= 400
    assert doc_capabilities.global_path().read_text() == broken
    assert _row(state)[1] == BODY


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"kind": "runs_doc"},
        {"kind": "nonsense", "edit": True},
        {"kind": "runs_doc", "edit": "yes"},
        {"kind": "runs_doc", "edit": True, "extra": 1},
        {"kind": "plan", "annotate": None},
    ],
)
def test_a_malformed_capabilities_payload_is_422(world, payload):
    client, headers, _state, _tmp = world
    response = client.put(
        "/api/research/document-capabilities", headers=headers, json=payload
    )
    assert response.status_code == 422, response.text
    assert not doc_capabilities.global_path().exists()


# ---- annotate off ----------


def test_annotate_off_blocks_writes_but_not_mark_read(world):
    client, headers, state, _tmp = world
    ann = _annotate(client, headers, _sha(BODY)).json()["data"]["annotation"]
    assert _reply(state, ann["id"], "--apply").exit_code == 0
    doc_capabilities.set_switches("global", "runs_doc", annotate=False)
    version = _annotations(client)["annotations"][0]["version"]
    for action, body in (
        ("reply", {"body": "x", "version": version}),
        ("status", {"status": "answered", "version": version}),
    ):
        refused = client.post(
            f"{BASE}/annotations/{ann['id']}/{action}", headers=headers, json=body
        )
        assert refused.status_code == 403, (action, refused.text)
    assert _annotate(client, headers, _sha(BODY)).status_code == 403
    reply_seq = _annotations(client)["annotations"][0]["replies"][-1]["reply_id"]
    read = client.post(
        f"{BASE}/annotations/{ann['id']}/read",
        headers=headers,
        json={"replySeq": reply_seq},
    )
    assert read.status_code == 200, read.text


# ---- historical reads and anchors ----------


def test_a_historical_read_returns_that_versions_body_or_404(world):
    client, headers, state, _tmp = world
    assert _annotate(client, headers, _sha(BODY)).status_code == 200
    assert (
        client.put(
            f"{BASE}/body",
            headers=headers,
            json={"mode": "new-version",
                "body": "# Heading\n\nsecond", "expectedSha256": _sha(BODY)},
        ).status_code
        == 200
    )
    old = client.get(f"/api/docs/{DOC}", params={"version": 1}).json()
    assert old["body"] == BODY
    assert "text" in old["body_html"] and "second" not in old["body_html"]
    new = client.get(f"/api/docs/{DOC}", params={"version": 2}).json()
    assert new["body"] == "# Heading\n\nsecond"
    assert client.get(f"/api/docs/{DOC}", params={"version": 9}).status_code == 404


@pytest.mark.parametrize(
    "anchor",
    [{"exact": "Heading", "sectionPath": None}, {"sectionPath": None},
     {"exact": 3}, "Heading", []],
)  # fmt: skip
def test_a_malformed_anchor_is_422_not_500(world, anchor):
    client, headers, state, _tmp = world
    response = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={"body": "x", "anchor": anchor, "expectedSha256": _sha(BODY)},
    )
    assert response.status_code == 422, response.text
    assert (
        not (state / "annotations.sqlite").exists()
        or not _annotations(client)["annotations"]
    )


# ---- read-only safety ----------


def test_reads_leave_a_pending_recovery_and_a_legacy_database_alone(world):
    client, headers, state, tmp_path = world
    assert _annotate(client, headers, _sha(BODY)).status_code == 200
    marker = state / TWO_STORE_MARKER
    marker.write_text("{}", encoding="utf-8")
    snapshot = {p.name: p.read_bytes() for p in state.iterdir() if p.is_file()}
    assert doc_inbox.workspace_items(tmp_path, state, "current") is not None
    runner.invoke(cli_app, ["doc", "inbox", "--workspace-dir", str(state), "--json"])
    client.get(f"{BASE}/annotations")
    client.get(f"/api/docs/{DOC}")
    after = {p.name: p.read_bytes() for p in state.iterdir() if p.is_file()}
    assert marker.is_file() and marker.read_text() == "{}"  # recovery left pending
    for name, data in snapshot.items():
        if name != "events.jsonl":
            assert after[name] == data, name
    extra = set(after) - set(snapshot)
    assert extra <= {"annotations.sqlite-shm", "annotations.sqlite-wal"}, extra


def test_a_chart_or_doc_read_never_creates_the_sidecar(world):
    client, _headers, state, _tmp = world
    client.get(f"/api/docs/{DOC}")
    client.get(f"{BASE}/annotations")
    assert not (state / "annotations.sqlite").exists()

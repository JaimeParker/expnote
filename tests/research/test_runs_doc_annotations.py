"""Runs DOC sidecar annotations: `<workspace_dir>/annotations.sqlite`, routes
under `/api/research/workspaces/{ws}/documents/runs_doc/{doc_id}`."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import annotation_activity, app_shell, doc_inbox, runs_docs
from expnote.research.annotation_store import AnnotationStore
from expnote.web import create_app
from tests.test_runs_shell import _workspace

runner = CliRunner()
DOC = "doc-a"
BASE = f"/api/research/workspaces/current/documents/runs_doc/{DOC}"


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def _annotations(client, **params):
    response = client.get(f"{BASE}/annotations", params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _annotate(client, headers, sha, exact="Heading", body="a note"):
    return client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={"body": body, "anchor": {"exact": exact}, "expectedSha256": sha},
    )


def _expnote_user_version(state):
    with closing(sqlite3.connect(state / "expnote.sqlite")) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0], [
            tuple(r)
            for r in conn.execute("SELECT id, body, updated_at FROM docs ORDER BY id")
        ]


# ---- reading --------------------------------------------------------------


def test_a_doc_without_a_sidecar_reads_empty_and_creates_nothing(world):
    client, _headers, state, _tmp = world
    data = _annotations(client)
    assert data["annotations"] == []
    assert data["capabilities"]["annotate"] is True
    assert data["capabilities"]["edit"] is True
    assert data["sha256"] == _sha("# Heading\n\ntext")
    assert not (state / "annotations.sqlite").exists()


def test_doc_detail_carries_capabilities_and_the_annotation_block(world):
    client, headers, state, _tmp = world
    detail = client.get(f"/api/docs/{DOC}").json()
    assert detail["capabilities"]["annotate"] is True
    assert detail["annotation"]["annotations"] == []
    assert not (state / "annotations.sqlite").exists()
    assert 'data-block-idx="' in detail["body_html"]
    made = _annotate(client, headers, _sha(detail["body"]))
    assert made.status_code == 200, made.text
    detail = client.get(f"/api/docs/{DOC}").json()
    assert len(detail["annotation"]["annotations"]) == 1


# ---- writing --------------------------------------------------------------


def test_annotate_reply_status_and_read_round_trip(world):
    client, headers, state, _tmp = world
    sha = _sha("# Heading\n\ntext")
    assert client.post(f"{BASE}/annotations", json={}).status_code == 403
    made = _annotate(client, headers, sha)
    assert made.status_code == 200, made.text
    ann = made.json()["data"]["annotation"]
    assert ann["body"] == "a note"
    assert ann["version_seq"] == 1
    assert (state / "annotations.sqlite").is_file()
    ident = ann["id"]
    reply = client.post(
        f"{BASE}/annotations/{ident}/reply",
        headers=headers,
        json={"body": "more", "version": ann["version"]},
    )
    assert reply.status_code == 200, reply.text
    current = _annotations(client)["annotations"][0]
    assert [r["body"] for r in current["replies"]] == ["more"]
    bogus = client.post(
        f"{BASE}/annotations/{ident}/status",
        headers=headers,
        json={"status": "resolved", "version": current["version"]},
    )
    assert bogus.status_code == 422, bogus.text
    status = client.post(
        f"{BASE}/annotations/{ident}/status",
        headers=headers,
        json={"status": "dismissed", "version": current["version"]},
    )
    assert status.status_code == 200, status.text
    assert _annotations(client)["annotations"][0]["status"] == "dismissed"
    own = client.post(
        f"{BASE}/annotations/{ident}/read", headers=headers, json={"replySeq": 1}
    )
    assert own.json()["error"]["code"] == "READ_REPLY_NOT_AGENT"
    # an agent reply (the CLI side) can be marked read from the page
    with AnnotationStore.open_at(state / "annotations.sqlite") as store:
        with store.transaction():
            current = store.get("annotations", ident)
            store.reply(
                ident,
                expected_version=current["version_sha256"],
                expected_ann_version=current["version"],
                body="agent answer",
                author_type="agent",
                author_id="agent",
                status=None,
            )
    page = _annotations(client)["annotations"][0]
    seq = page["replies"][-1]["reply_id"]
    read = client.post(
        f"{BASE}/annotations/{ident}/read", headers=headers, json={"replySeq": seq}
    )
    assert read.status_code == 200, read.text


def test_a_stale_sha_is_a_conflict_and_an_empty_body_is_rejected(world):
    client, headers, _state, _tmp = world
    stale = _annotate(client, headers, "0" * 64)
    assert stale.status_code == 409
    empty = _annotate(client, headers, _sha("# Heading\n\ntext"), body=" ")
    assert empty.status_code in (400, 422)
    unknown = client.post(
        f"{BASE}/annotations/ghost/reply",
        headers=headers,
        json={"body": "x", "version": 1},
    )
    assert unknown.status_code in (404, 400, 422)


def test_annotating_never_touches_expnote_sqlite(world):
    client, headers, state, _tmp = world
    before = _expnote_user_version(state)
    assert _annotate(client, headers, _sha("# Heading\n\ntext")).status_code == 200
    client.post(
        f"{BASE}/versions",
        headers=headers,
        json={"expectedSha256": _sha("# Heading\n\ntext")},
    )
    assert _expnote_user_version(state) == before


def test_record_version_is_idempotent(world):
    client, headers, _state, _tmp = world
    sha = _sha("# Heading\n\ntext")
    first = client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": sha}
    )
    second = client.post(
        f"{BASE}/versions", headers=headers, json={"expectedSha256": sha}
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["versionSeq"] == second.json()["data"]["versionSeq"]
    assert len(client.get(f"{BASE}/versions").json()["data"]["versions"]) == 1


# ---- editing and version sync -------------------------------------------------


def test_edit_body_keeps_old_annotations_pinned_to_their_version(world):
    client, headers, state, _tmp = world
    old = "# Heading\n\ntext"
    assert _annotate(client, headers, _sha(old)).status_code == 200
    new = "# Heading\n\ntext\n\nsecond paragraph\n"
    edited = client.put(
        f"{BASE}/body", headers=headers, json={"mode": "new-version",
            "body": new, "expectedSha256": _sha(old)}
    )
    assert edited.status_code == 200, edited.text
    data = edited.json()["data"]
    assert data["sha256"] == _sha(new)
    assert data["versionSeq"] == 2
    page = _annotations(client)
    assert page["versionSeq"] == 2
    assert page["annotations"] == []  # the open annotation is on version 1
    pinned = _annotations(client, version=1)
    assert [a["body"] for a in pinned["annotations"]] == ["a note"]
    diff = client.get(f"{BASE}/diff", params={"from": 1, "to": "current"})
    assert diff.status_code == 200, diff.text
    assert "second paragraph" in json.dumps(diff.json()["data"])
    # the stored workspace row moved, the stale compare-and-swap is refused
    stale = client.put(
        f"{BASE}/body", headers=headers, json={"mode": "new-version",
            "body": "x", "expectedSha256": _sha(old)}
    )
    assert stale.status_code == 409
    events = (state / "events.jsonl").read_text()
    assert '"doc.edit"' in events


def test_patch_on_a_tracked_doc_syncs_a_version_and_an_untracked_one_stays_lazy(world):
    client, headers, state, _tmp = world
    detail = client.get(f"/api/docs/{DOC}").json()
    # untracked: a PATCH creates no sidecar at all
    patched = client.patch(
        f"/api/docs/{DOC}",
        headers=headers,
        json={
            "expected_updated_at": detail["updated_at"],
            "body": "# Heading\n\nfirst\n",
        },
    )
    assert patched.status_code == 200, patched.text
    assert not (state / "annotations.sqlite").exists()
    # tracked: after an annotation the next PATCH records a new version
    sha = _sha("# Heading\n\nfirst\n")
    assert _annotate(client, headers, sha).status_code == 200
    detail = client.get(f"/api/docs/{DOC}").json()
    patched = client.patch(
        f"/api/docs/{DOC}",
        headers=headers,
        json={
            "expected_updated_at": detail["updated_at"],
            "mode": "new-version",
            "body": "# Heading\n\nsecond\n",
        },
    )
    assert patched.status_code == 200, patched.text
    assert _annotations(client)["versionSeq"] == 2


# ---- switches ---------------------------------------------------------------


def test_annotate_off_in_the_project_layer_refuses(world, monkeypatch):
    client, headers, _state, _tmp = world
    monkeypatch.setattr(
        runs_docs,
        "capabilities",
        lambda **kw: {
            "annotate": False,
            "edit": True,
            "editLock": None,
            "editSource": "builtin",
        },
    )
    refused = _annotate(client, headers, _sha("# Heading\n\ntext"))
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "ANNOTATE_DISABLED"


def test_edit_off_refuses_the_body_put(world, monkeypatch):
    client, headers, _state, _tmp = world
    monkeypatch.setattr(
        runs_docs,
        "capabilities",
        lambda **kw: {
            "annotate": True,
            "edit": False,
            "editLock": None,
            "editSource": "global",
        },
    )
    refused = client.put(
        f"{BASE}/body",
        headers=headers,
        json={"mode": "new-version",
            "body": "x", "expectedSha256": _sha("# Heading\n\ntext")},
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "EDIT_DISABLED"


# ---- workspace allowlist and linked read-only ---------------------------------


def test_workspace_keys_come_from_the_allowlist(world):
    client, headers, _state, _tmp = world
    for ws in ("w0123456789", "..", "%2e%2e", "current%2F..", "not-a-key"):
        url = f"/api/research/workspaces/{ws}/documents/runs_doc/{DOC}/annotations"
        response = client.get(url)
        assert response.status_code in (404, 400, 422), (ws, response.status_code)
        posted = client.post(url, headers=headers, json={})
        assert posted.status_code in (404, 400, 405, 422), ws


def test_missing_doc_is_not_found(world):
    client, headers, _state, _tmp = world
    response = client.get(
        "/api/research/workspaces/current/documents/runs_doc/ghost/annotations"
    )
    assert response.status_code == 404


def _link_other(tmp_path, monkeypatch):
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_state = other_root / ".expnote"
    for step in (
        ["init", "--workspace-dir", str(other_state)],
        ["collection", "add", "--workspace-dir", str(other_state),
         "--collection-id", "m2", "--title", "M2"],
        ["doc", "add", "--workspace-dir", str(other_state), "--collection-id", "m2",
         "--doc-id", "far-doc", "--title", "Far", "--body", "# Far\n\nfar text"],
    ):  # fmt: skip
        assert runner.invoke(cli_app, step).exit_code == 0, step
    key = app_shell.workspace_key("other")
    from expnote.workspace import WorkspaceContext

    monkeypatch.setattr(
        app_shell,
        "linked_workspaces",
        lambda current: [app_shell.LinkedWorkspace(key, "other")],
    )
    monkeypatch.setattr(
        "expnote.workspace.resolve_workspace",
        lambda workspace=None, **_: WorkspaceContext(
            root=other_root,
            workspace_dir=other_state,
            obsidian_root=None,
            name=workspace,
        ),
    )
    return key, other_state


def test_a_linked_workspace_reads_but_refuses_every_write(world, monkeypatch):
    client, headers, _state, tmp_path = world
    key, other_state = _link_other(tmp_path, monkeypatch)
    base = f"/api/research/workspaces/{key}/documents/runs_doc/far-doc"
    read = client.get(f"{base}/annotations")
    assert read.status_code == 200, read.text
    caps = read.json()["data"]["capabilities"]
    assert caps["annotate"] is False and caps["edit"] is False
    sha = _sha("# Far\n\nfar text")
    posts = [
        ("post", f"{base}/annotations", {"body": "x", "anchor": {"exact": "Far"},
                                           "expectedSha256": sha}),
        ("post", f"{base}/versions", {"expectedSha256": sha}),
        ("put", f"{base}/body", {"body": "y", "expectedSha256": sha}),
    ]  # fmt: skip
    for method, url, payload in posts:
        response = getattr(client, method)(url, headers=headers, json=payload)
        assert response.status_code == 403, (url, response.text)
    assert not (other_state / "annotations.sqlite").exists()


# ---- inbox and activity ---------------------------------------------------------


def test_workspace_annotations_reach_the_inbox_and_the_activity_badges(world):
    client, headers, state, tmp_path = world
    sha = _sha("# Heading\n\ntext")
    assert _annotate(client, headers, sha, body="please check").status_code == 200
    items = doc_inbox.workspace_items(tmp_path, state, "current")
    assert [i["body"] for i in items] == ["please check"]
    assert items[0]["docId"] and items[0]["workspace"] == "current"
    assert items[0]["awaiting"] == "agent"
    with AnnotationStore.open_at_readonly(state / "annotations.sqlite") as store:
        counts = annotation_activity.document_activity(store)
    assert [a["id"] for a in counts["awaiting"]] == [items[0]["id"]]
    assert counts["unread"] == [] and counts["review"] == []


def test_doc_inbox_cli_lists_workspace_annotations(world):
    client, headers, state, tmp_path = world
    assert _annotate(client, headers, _sha("# Heading\n\ntext")).status_code == 200
    result = runner.invoke(
        cli_app, ["doc", "inbox", "--workspace-dir", str(state), "--json"]
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert [i["body"] for i in data["documentAnnotations"]] == ["a note"]
    again = runner.invoke(
        cli_app, ["doc", "inbox", "--workspace-dir", str(state), "--json"]
    )
    assert again.stdout == result.stdout  # deterministic
    empty = runner.invoke(
        cli_app, ["doc", "inbox", "--workspace-dir", str(tmp_path / "none"), "--json"]
    )
    assert empty.exit_code != 0 or json.loads(empty.stdout)["documentAnnotations"] == []


@pytest.mark.parametrize(
    "intent,ask",
    [("question", True), ("revision", False), ("research", False), ("comment", False)],
)
def test_the_composer_intent_is_stored(world, intent, ask):
    client, headers, _state, _tmp = world
    made = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={
            "body": "why",
            "intent": intent,
            "anchor": {"exact": "Heading", "startOffset": 0, "endOffset": 7},
            "expectedSha256": _sha("# Heading\n\ntext"),
        },
    )
    assert made.status_code == 200, made.text
    page = _annotations(client)["annotations"][0]
    assert (page["intent"], page["ask"]) == (intent, ask)
    bad = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={
            "body": "why",
            "intent": "nope",
            "anchor": {"exact": "Heading", "startOffset": 0, "endOffset": 7},
            "expectedSha256": _sha("# Heading\n\ntext"),
        },
    )
    assert bad.status_code == 422


def test_a_record_only_note_and_its_change_of_type(world):
    client, headers, state, tmp_path = world
    sha = _sha("# Heading\n\ntext")
    made = client.post(
        f"{BASE}/annotations",
        headers=headers,
        json={
            "body": "for me",
            "category": "note",
            "intent": None,
            "anchor": {"exact": "Heading", "startOffset": 0, "endOffset": 7},
            "expectedSha256": sha,
        },
    )
    assert made.status_code == 200, made.text
    (note,) = _annotations(client)["annotations"]
    assert (note["category"], note["status"], note["awaiting"]) == (
        "note",
        "settled",
        None,
    )
    assert doc_inbox.workspace_items(tmp_path, state, "current") == []
    changed = client.patch(
        f"{BASE}/annotations/{note['id']}",
        headers=headers,
        json={
            "body": "please do",
            "category": "read",
            "intent": "research",
            "expectedVersion": note["version"],
        },
    )
    assert changed.status_code == 200, changed.text
    (item,) = doc_inbox.workspace_items(tmp_path, state, "current")
    assert (item["intent"], item["body"]) == ("research", "please do")

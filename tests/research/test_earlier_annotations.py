"""Unresolved annotations of earlier versions are listed on the current page
(`earlierOpen`), for Overview documents and Runs documents."""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient
from test_doc_edit_cli import body_file, ok, shown, split_frontmatter
from test_runs_doc_annotations import BASE, _annotate, _annotations, _sha, world

from expnote.research.web_routes import create_research_app

__all__ = ["world"]

PLAN = "/api/research/projects/ppo/plans/PLAN-002"
DOCS = "/api/research/projects/ppo/documents/plan/PLAN-002/annotations"
THREADS = "/api/research/projects/ppo/discussions/annotations"


def _client():
    app = create_research_app()
    client = TestClient(app, base_url="http://127.0.0.1:8812")
    return client, {"X-Expnote-Token": app.state.research.write_token}


def _page(client, **params):
    response = client.get(
        PLAN, params={"annotations": "1", "refresh": "true", **params}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["annotation"]


def _earlier(client, ids):
    """The listed earlier items among `ids` (the demo plan has its own too)."""
    return [a for a in _page(client)["earlierOpen"] if a["id"] in ids]


def _edit(tmp_path, extra):
    sha = ok("methodology", "doc", "show", "PLAN-002", "--project", "ppo")["sha256"]
    _head, body = split_frontmatter(shown("PLAN-002")["markdown"])
    ok(
        "methodology", "doc", "edit", "PLAN-002", "--new-version",
        "--from", body_file(tmp_path, body + extra),
        "--expected-sha256", sha,
        "--project", "ppo", "--agent", "test-model", "--apply",
    )


def _post(client, headers, url, body):
    response = client.post(url, headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_overview_lists_unresolved_annotations_of_earlier_versions(tmp_path):
    ok("demo", "init")
    client, headers = _client()
    first = _page(client)
    made = [
        _post(client, headers, DOCS, {
            "body": text, "anchor": {"exact": "PLAN-002"},
            "expectedSha256": first["sha256"], "intent": "revision",
        })["annotation"]
        for text in ("first remark", "second remark")
    ]
    seq = made[0]["version_seq"]
    ids = [a["id"] for a in made]
    # On their own version they are current, not earlier.
    assert _earlier(client, ids) == []
    assert _page(client, version=seq)["earlierOpen"] == []

    _edit(tmp_path, "\nRevised.\n")
    page = _page(client)
    assert page["annotations"] == []
    assert [(a["id"], a["versionSeq"]) for a in _earlier(client, ids)] == [
        (ids[0], seq), (ids[1], seq),
    ]
    # Every listed item is unresolved and older; the demo's v1 ones follow.
    listed = page["earlierOpen"]
    assert all(a["status"] not in ("settled", "dismissed") for a in listed)
    assert [a["versionSeq"] for a in listed] == sorted(
        (a["versionSeq"] for a in listed), reverse=True
    )
    item = _earlier(client, ids)[0]
    assert item["anchor"]["exact"] == "PLAN-002"
    assert item["replies"] == [] and item["unreadCount"] == 0
    # The old version's page is as before.
    old = _page(client, version=seq)
    assert old["earlierOpen"] == []
    assert set(ids) <= {a["id"] for a in old["annotations"]}

    # Reply and status reach an annotation of an older version.
    ident, other = ids
    _post(client, headers, f"{THREADS}/{ident}/reply",
          {"expectedVersion": item["version"], "body": "and more"})
    item = _earlier(client, ids)[0]
    assert [r["body"] for r in item["replies"]] == ["and more"]
    _post(client, headers, f"{THREADS}/{ident}/status",
          {"expectedVersion": item["version"], "status": "answered"})
    item = _earlier(client, ids)[0]
    assert item["status"] == "answered"
    _post(client, headers, f"{THREADS}/{ident}/status",
          {"expectedVersion": item["version"], "status": "settled"})
    assert [a["id"] for a in _earlier(client, ids)] == [other]
    _post(client, headers, f"{THREADS}/{other}/status",
          {"expectedVersion": made[1]["version"], "status": "dismissed"})
    assert _earlier(client, ids) == []


def test_earlier_open_is_newest_version_first(tmp_path):
    ok("demo", "init")
    client, headers = _client()
    ids = []
    for text in ("on the first", "on the second"):
        sha = _page(client)["sha256"]
        ids.append(_post(client, headers, DOCS, {
            "body": text, "anchor": {"exact": "PLAN-002"}, "expectedSha256": sha,
        })["annotation"]["id"])
        _edit(tmp_path, f"\n{text}.\n")
    assert [a["id"] for a in _earlier(client, ids)] == ids[::-1]


def test_runs_doc_lists_unresolved_annotations_of_earlier_versions(world):
    client, headers, _state, _tmp = world
    old = "# Heading\n\ntext"
    ann = _annotate(client, headers, _sha(old)).json()["data"]["annotation"]
    assert _annotations(client)["earlierOpen"] == []
    new = old + "\n\nsecond paragraph\n"
    edited = client.put(
        f"{BASE}/body", headers=headers,
        json={
            "body": new,
            "expectedSha256": hashlib.sha256(old.encode()).hexdigest(),
            "mode": "new-version",
        },
    )
    assert edited.status_code == 200, edited.text

    page = _annotations(client)
    assert page["annotations"] == []
    (item,) = page["earlierOpen"]
    assert (item["id"], item["versionSeq"]) == (ann["id"], 1)
    assert item["unreadCount"] == 0
    detail = client.get("/api/docs/doc-a").json()["annotation"]
    assert [a["id"] for a in detail["earlierOpen"]] == [ann["id"]]
    assert _annotations(client, version=1)["earlierOpen"] == []

    reply = client.post(
        f"{BASE}/annotations/{ann['id']}/reply", headers=headers,
        json={"body": "still?", "expectedVersion": item["version"]},
    )
    assert reply.status_code == 200, reply.text
    (item,) = _annotations(client)["earlierOpen"]
    assert [r["body"] for r in item["replies"]] == ["still?"]
    done = client.post(
        f"{BASE}/annotations/{ann['id']}/status", headers=headers,
        json={"status": "settled", "expectedVersion": item["version"]},
    )
    assert done.status_code == 200, done.text
    assert _annotations(client)["earlierOpen"] == []


def test_an_annotation_is_made_on_the_version_the_reader_sees(tmp_path):
    ok("demo", "init")
    client, headers = _client()
    shown = _page(client)
    _edit(tmp_path, "\nRevised meanwhile.\n")  # a newer version, the page not reloaded
    made = _post(client, headers, DOCS, {
        "body": "on what I read", "anchor": {"exact": "PLAN-002"},
        "expectedSha256": shown["sha256"], "versionSeq": shown["versionSeq"],
    })["annotation"]
    assert made["version_seq"] == shown["versionSeq"]
    assert made["anchor"]["versionSeq"] == shown["versionSeq"]
    old = _page(client, version=shown["versionSeq"])
    assert made["id"] in {a["id"] for a in old["annotations"]}
    assert made["id"] in {a["id"] for a in _earlier(client, [made["id"]])}
    # The shown version's sha is the token: another text is a conflict.
    stale = client.post(DOCS, headers=headers, json={
        "body": "x", "anchor": {"exact": "PLAN-002"},
        "expectedSha256": _page(client)["sha256"], "versionSeq": shown["versionSeq"],
    })
    assert stale.status_code == 409, stale.text
    # Without a version (or with one that does not exist) the live text is annotated.
    live = _page(client)
    for extra in ({}, {"versionSeq": 99}):
        plain = _post(client, headers, DOCS, {
            "body": "on the live text", "anchor": {"exact": "PLAN-002"},
            "expectedSha256": live["sha256"], **extra,
        })["annotation"]
        assert plain["version_seq"] == live["versionSeq"]

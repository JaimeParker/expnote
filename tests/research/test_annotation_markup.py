"""An annotation's body and replies reach every annotator as rendered HTML
(`bodyHtml`), on Overview documents and Runs documents as on methodology ones."""

from __future__ import annotations

from test_doc_edit_cli import ok
from test_earlier_annotations import DOCS, THREADS, _client, _edit, _page, _post
from test_runs_doc_annotations import BASE, _annotate, _annotations, _sha, world

__all__ = ["world"]

MARKDOWN = "**Short answer:** yes.\n\n- one\n- two\n\nwith $k=0$"


def _rendered(row):
    assert "<strong>" in row["bodyHtml"], row
    assert "<li>" in row["bodyHtml"]
    assert 'class="math"' in row["bodyHtml"]


def test_overview_bodies_and_replies_carry_html(tmp_path):
    ok("demo", "init")
    client, headers = _client()
    made = _post(client, headers, DOCS, {
        "body": MARKDOWN, "anchor": {"exact": "PLAN-002"},
        "expectedSha256": _page(client)["sha256"],
    })["annotation"]
    _post(client, headers, f"{THREADS}/{made['id']}/reply",
          {"expectedVersion": made["version"], "body": MARKDOWN})
    (row,) = [a for a in _page(client)["annotations"] if a["id"] == made["id"]]
    _rendered(row)
    _rendered(row["replies"][0])
    # Listed from an earlier version, it is rendered as well.
    _edit(tmp_path, "\nRevised.\n")
    (row,) = [a for a in _page(client)["earlierOpen"] if a["id"] == made["id"]]
    _rendered(row)
    _rendered(row["replies"][0])


def test_runs_doc_bodies_and_replies_carry_html(world):
    client, headers, _state, _tmp = world
    ann = _annotate(client, headers, _sha("# Heading\n\ntext"), body=MARKDOWN)
    ann = ann.json()["data"]["annotation"]
    reply = client.post(
        f"{BASE}/annotations/{ann['id']}/reply", headers=headers,
        json={"body": MARKDOWN, "expectedVersion": ann["version"]},
    )
    assert reply.status_code == 200, reply.text
    page = client.get("/api/docs/doc-a").json()["annotation"]
    for block in (_annotations(client), page):
        (row,) = block["annotations"]
        _rendered(row)
        _rendered(row["replies"][0])

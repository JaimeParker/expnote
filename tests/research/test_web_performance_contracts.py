"""Performance & caching contract tests for Research Web UI and rendering."""

from __future__ import annotations

import os
from types import SimpleNamespace

from fastapi.testclient import TestClient
from minivault import build_vault, make_context
from readkit import register

from expnote.research.checks import _identical_shared_image
from expnote.research.render import (
    TopicRenderer,
    render_topic_inline,
    render_topic_markdown,
)
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app


def test_identical_shared_image_detects_in_place_change(tmp_path):
    managed = tmp_path / "managed"
    vault = tmp_path / "vault"
    managed.mkdir()
    vault.mkdir()
    src = managed / "fig.png"
    dst = vault / "fig.png"
    src.write_bytes(b"\x89PNG\r\n\x1a\nAAA")
    dst.write_bytes(b"\x89PNG\r\n\x1a\nAAA")
    snap = SimpleNamespace(
        managed_images_dir=managed,
        vault_root=vault,
        attachment_paths={"m/fig.png": src, "v/fig.png": dst},
    )
    assert _identical_shared_image(snap, ["m/fig.png", "v/fig.png"]) is True
    # Overwrite with same size and bump mtime explicitly to prove cache invalidates.
    dst.write_bytes(b"\x89PNG\r\n\x1a\nBBB")
    st = dst.stat()
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert _identical_shared_image(snap, ["m/fig.png", "v/fig.png"]) is False


def test_topic_renderer_reuses_engines_and_matches_single_call_output(tmp_path):
    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        renderer = TopicRenderer(view)
        block_samples = [
            "Intro $x + y$:\n- Item **one** $a'$\n- Item *two* $b$\nTail $z$.",
            "Second $p$ and $q$ with `code`.",
        ]
        inline_samples = [
            "Label $x$ and **bold** [[PLAN-900A--demo]]",
            "Another $y$ with `code`",
        ]
        for text in block_samples:
            assert renderer.block(text) == render_topic_markdown(text, view)
        for text in inline_samples:
            assert renderer.inline(text) == render_topic_inline(text, view)
            assert renderer.label(text) == render_topic_inline(
                text, view, allow_links=False
            )


def test_plans_ids_only_and_snapshot_cache_invalidation(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    root, proj = build_vault(tmp_path)
    register(root, proj)
    app = create_research_app()
    service = app.state.research

    with TestClient(app) as client:
        full = client.get(
            "/api/research/projects/mockid/plans", params={"include_archived": "true"}
        ).json()
        slim = client.get(
            "/api/research/projects/mockid/plans",
            params={"include_archived": "true", "ids_only": "true"},
        ).json()
        assert full["ok"] is True and slim["ok"] is True
        assert [p["id"] for p in slim["data"]["plans"]] == [
            p["id"] for p in full["data"]["plans"]
        ]
        assert all(set(p.keys()) == {"id"} for p in slim["data"]["plans"])

        # Snapshot is reused when state has not changed.
        with service.view("mockid") as v1:
            snap1 = v1.snapshot
            checks1 = v1.checks()
        with service.view("mockid") as v2:
            snap2 = v2.snapshot
            checks2 = v2.checks()
        assert snap1 is snap2 and checks1 is checks2

        # A forced no-op refresh (0 files changed) keeps snapshot and checks warm.
        with service.view("mockid", refresh=True) as v_noop:
            assert v_noop.snapshot is snap1
            assert v_noop.checks() is checks1

        # Explicit invalidation forces a fresh snapshot build.
        service.invalidate("mockid")
        with service.view("mockid") as v3:
            assert v3.snapshot is not snap1


def test_discussions_list_returns_slim_topic_summaries(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    root, proj = build_vault(tmp_path)
    register(root, proj)
    from expnote.research import discussions
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.registry import open_project

    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.create_round(store, context, "20261207_topic-1", "Topic One")
        discussions.relay_item(store, "20261207_topic-1", "main", "A note")

    app = create_research_app()
    with TestClient(app) as client:
        listed = client.get("/api/research/projects/mockid/discussions").json()
        assert listed["ok"] is True
        row = listed["data"]["rounds"][0]
        assert row["topic_id"] == "20261207_topic-1"
        assert row["round_id"] == "20261207_topic-1"
        assert row["title"] == "Topic One"
        for required in (
            "open_round",
            "draft_count",
            "awaiting_agent_count",
            "awaiting_user_count",
            "unconfirmed_count",
            "last_ruling_date",
        ):
            assert required in row
        for heavy in ("annotations", "decisions", "map", "roadmap", "rounds", "briefs"):
            assert heavy not in row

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


def _legacy_resolve(snap, target):
    """The pre-index `VaultSnapshot.resolve` logic, as a brute-force oracle."""
    from expnote.research.textkit import fold, is_attachment_name

    if not target:
        return ["<self>"]
    key = fold(target)
    if "/" in key:
        hits = [p for p in snap.rel_noext if p == key or p.endswith("/" + key)]
        hits += [p for p in snap.rel_attach if p == key or p.endswith("/" + key)]
        return sorted(hits)
    if is_attachment_name(key, snap.profile.attachment_exts):
        return snap.attach_index.get(key, [])
    hits = snap.md_index.get(key, []) or snap.alias_index.get(key, [])
    if not hits and snap.is_stored_decision(target):
        return ["<decision>"]
    return hits


def test_resolve_slash_targets_match_legacy_scan(tmp_path):
    import dataclasses

    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        snap = view.snapshot
        targets = {"", "/", "x/", "pre/", ".md", "x.md", "a//b"}
        for rel in snap.rel_noext | snap.rel_attach:
            targets |= {
                rel,
                rel + "/",
                "pre/" + rel,
                rel.upper(),
                rel.rsplit("/", 1)[-1],
                "a/" + rel.rsplit("/", 1)[-1],
            }
        for target in sorted(targets):
            assert snap.resolve(target) == _legacy_resolve(snap, target), target
    # Duplicated basenames in both sets, an extensionless attachment, a
    # `.md` key, a trailing slash: multiplicity is preserved.
    custom = dataclasses.replace(
        snap,
        rel_noext={
            "a/plan--one",
            "b/plan--one",
            "a/deep/plan--one",
            "plan--one",
            "a/note",
            "b/note",
        },
        rel_attach={
            "img/pic.png",
            "other/pic.png",
            "a/plan--one",  # same rel in both sets: counted twice, as before
            "dir/noext",  # extensionless attachment
            "a/note.png",
        },
        md_index={
            "plan--one": ["a/plan--one.md", "b/plan--one.md"],
            "note": ["a/note.md"],
        },
        attach_index={
            "pic.png": ["img/pic.png", "other/pic.png"],
            "noext": ["dir/noext"],
            "note.png": ["a/note.png"],
        },
        alias_index={},
    )
    targets = [
        "",
        "a/plan--one",
        "b/plan--one",
        "deep/plan--one",
        "a/deep/plan--one",
        "x/a/plan--one",
        "plan--one",
        "a/plan--one.md",
        "plan--one.md",
        "a/plan--one/",
        "a/",
        "/",
        "a//plan--one",
        "A/PLAN--ONE",
        "dir/noext",
        "noext",
        "pic.png",
        "img/pic.png",
        "other/pic.png",
        "a/note",
        "note",
        "a/note.png",
        "note.png",
        "missing/x",
        "x/missing",
    ]
    for target in targets:
        assert custom.resolve(target) == _legacy_resolve(custom, target), target
    assert custom.resolve("a/plan--one").count("a/plan--one") == 2


def test_derived_todos_and_plan_rows_roll_over_at_midnight(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from datetime import UTC, datetime

    from decisionkit import seed
    from minivault import make_workspace

    from expnote.research.home import plan_rows
    from expnote.research.todos import derived_todos
    from expnote.research.web_routes import ResearchService

    root, proj = build_vault(tmp_path)
    make_workspace(
        "w1",
        runs=[
            {
                "id": "stalerun",
                "topic": "T",
                "status": "running",
                "result": "",
                "started_at": "2026-05-29T23:30:00+00:00",
            }
        ],
    )
    register(root, proj, "--workspace", "w1")
    seed(125, review_by="2026-06-01")
    now = [datetime(2026, 5, 31, 23, 0, tzinfo=UTC)]
    service = ResearchService(run_app=False, clock=lambda: now[0])

    def at(moment):
        now[0] = moment
        with service.view("mockid") as view:
            items, _ = derived_todos(view, include_runs=True)
            cached = view.cache["_cached_project"]
            rows = plan_rows(view)
            return {
                "refs": {(i["kind"], i["ref"]) for i in items},
                "cached": cached,
                "derived_days": set(cached.derived_base),
                "plan_days": {key[3] for key in cached.plans_cache},
                "rows": [r["id"] for r in rows],
            }

    before = at(datetime(2026, 5, 31, 23, 0, tzinfo=UTC))
    assert ("stale-running-runs", "w1") not in before["refs"]
    assert ("decision-review-due", "TOY-DEC-0125") not in before["refs"]
    # Same day, later clock: stale runs are live (never part of the cached
    # base), the derived base itself is a same-day hit.
    same_day = at(datetime(2026, 5, 31, 23, 45, tzinfo=UTC))
    assert ("stale-running-runs", "w1") in same_day["refs"]
    assert ("decision-review-due", "TOY-DEC-0125") not in same_day["refs"]
    assert same_day["cached"] is before["cached"]
    assert same_day["derived_days"] == before["derived_days"] == {"2026-05-31"}
    # Across midnight on the same `_CachedProject`: the review comes due
    # and both date-keyed caches recompute under the new day.
    after = at(datetime(2026, 6, 1, 0, 15, tzinfo=UTC))
    assert ("decision-review-due", "TOY-DEC-0125") in after["refs"]
    assert after["cached"] is before["cached"]
    assert after["derived_days"] == {"2026-05-31", "2026-06-01"}
    assert after["plan_days"] == {"2026-05-31", "2026-06-01"}
    assert after["rows"] == before["rows"]


def test_home_doctor_methodology_cached_and_stamp_invalidated(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from minivault import make_workspace

    from expnote.research import discuss_web, discussions, web_routes
    from expnote.research import home as home_mod
    from expnote.research.annotation_store import AnnotationStore, store_path
    from expnote.research.registry import open_project

    root, proj = build_vault(tmp_path)
    ws_dir = make_workspace(
        "w1",
        runs=[
            {
                "id": "run00001",
                "topic": "T",
                "status": "finished",
                "result": "first",
                "started_at": "2026-10-01T00:00:00+00:00",
            }
        ],
    )
    register(root, proj, "--workspace", "w1")
    counts = {"doctor": 0, "methodology": 0}
    orig_doctor = home_mod.run_doctor
    orig_methodology = discuss_web.methodology_home

    def counting_doctor(*args, **kwargs):
        counts["doctor"] += 1
        return orig_doctor(*args, **kwargs)

    def counting_methodology(*args, **kwargs):
        counts["methodology"] += 1
        return orig_methodology(*args, **kwargs)

    monkeypatch.setattr(home_mod, "run_doctor", counting_doctor)
    monkeypatch.setattr(web_routes, "run_doctor", counting_doctor)
    monkeypatch.setattr(discuss_web, "methodology_home", counting_methodology)
    base = "/api/research/projects/mockid"
    app = create_research_app()
    service = app.state.research
    with TestClient(app) as client:
        home = client.get(f"{base}/home").json()["data"]
        assert [r["id"] for r in home["runs"]["recent"]] == ["run00001"]
        assert counts == {"doctor": 1, "methodology": 1}
        client.get(f"{base}/home")
        assert counts == {"doctor": 1, "methodology": 1}  # both cached
        with service.view("mockid") as view:
            snap = view.snapshot
        # A run added to the linked workspace appears at once (runs stay
        # live and the doctor key carries the workspace stamp), while the
        # snapshot identity is untouched.
        from expnote.db import connect

        conn = connect(ws_dir, state_dir=ws_dir)
        try:
            conn.execute(
                "INSERT INTO runs(id, topic_id, result, status, started_at, "
                "updated_at) VALUES (?, 'topic0', 'second', 'finished', ?, ?)",
                ("run00002", "2026-10-03T00:00:00+00:00", "2026-10-03T00:00:00+00:00"),
            )
            conn.commit()
        finally:
            conn.close()
        db_path = ws_dir / "expnote.sqlite"
        st = db_path.stat()
        os.utime(db_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        home = client.get(f"{base}/home").json()["data"]
        assert home["runs"]["recent"][0]["id"] == "run00002"
        assert counts == {"doctor": 2, "methodology": 1}
        with service.view("mockid") as view:
            assert view.snapshot is snap
        # The `/doctor` endpoint itself stays uncached.
        client.get(f"{base}/doctor")
        client.get(f"{base}/doctor")
        assert counts == {"doctor": 4, "methodology": 1}
        # An annotation write changes the state stamp: both caches bust.
        context = open_project("mockid")
        with AnnotationStore.open("mockid") as store, store.transaction():
            discussions.create_round(store, context, "20261207_topic-1", "Topic One")
            discussions.relay_item(store, "20261207_topic-1", "main", "A note")
        ann_path = store_path("mockid")
        st = ann_path.stat()
        os.utime(ann_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        client.get(f"{base}/home")
        assert counts == {"doctor": 5, "methodology": 2}
        # The first read after the store write also absorbs its WAL
        # recovery, which settles the state stamp; the next read is cached.
        client.get(f"{base}/home")
        settled = dict(counts)
        client.get(f"{base}/home")
        assert counts == settled
        # Explicit invalidation busts them too.
        service.invalidate("mockid")
        client.get(f"{base}/home")
        assert counts == {
            "doctor": settled["doctor"] + 1,
            "methodology": settled["methodology"] + 1,
        }


def test_derived_todos_shared_across_views_mutation_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from decisionkit import seed

    from expnote.research import todos as todos_mod
    from expnote.research.todo_store import TodoStore, store_path
    from expnote.research.web_routes import ResearchService

    root, proj = build_vault(tmp_path)
    register(root, proj)
    seed(125, status="proposed")
    constructed = []
    orig_derive = todos_mod._Derive

    def counting_derive(view):
        constructed.append(view.project_id)
        return orig_derive(view)

    monkeypatch.setattr(todos_mod, "_Derive", counting_derive)
    service = ResearchService(run_app=False)
    with service.view("mockid") as view:
        first, _ = todos_mod.all_todos(view, source="derived", include_runs=False)
        assert any(i.get("ui") for i in first)  # `all_todos` stamps its copies
        assert todos_mod.manual_todos(view) == []
    with service.view("mockid") as view:
        second, _ = todos_mod.derived_todos(view)
        # The `ui` key stamped above never leaks into the shared base.
        assert all("ui" not in item for item in second)
        # A warm base plus runs does not construct `_Derive` again.
        with_runs, _ = todos_mod.derived_todos(view, include_runs=True)
        assert len(with_runs) >= len(second)
    assert len(constructed) == 1
    # An external manual-TODO write busts the cache on the next view (the
    # todo store is part of the state stamp).
    with TodoStore.open("mockid") as store, store.transaction():
        store.insert(
            {
                "number": 1,
                "id": "T-0001",
                "text": "external task",
                "owner": "agent",
                "by": "agent",
                "source": "cli",
            },
            actor="test",
            at="2026-10-22T01:00:00Z",
        )
    todo_path = store_path("mockid")
    st = todo_path.stat()
    os.utime(todo_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    with service.view("mockid") as view:
        manual = todos_mod.manual_todos(view)
        assert [t["message"] for t in manual] == ["external task"]


def test_parallel_duplicate_attachment_checks_match_sequential_order(tmp_path):
    from expnote.research.checks import _check_uniqueness, _identical_shared_image
    from expnote.research.model import FindingSink

    managed = tmp_path / "managed"
    vault = tmp_path / "vault"
    managed.mkdir()
    vault.mkdir()
    attach_index = {}
    attachment_paths = {}
    for n in range(18):
        key = f"fig{n:02d}.png"
        m_path = managed / key
        v_path = vault / key
        same = bytes([65 + n]) * 32
        m_path.write_bytes(same)
        v_path.write_bytes(same if n % 2 == 0 else b"Z" * 32)
        m_rel, v_rel = f"m/{key}", f"v/{key}"
        attach_index[key] = [m_rel, v_rel]
        attachment_paths[m_rel] = m_path
        attachment_paths[v_rel] = v_path
    snap = SimpleNamespace(
        md_index={},
        attach_index=attach_index,
        managed_images_dir=managed,
        vault_root=vault,
        attachment_paths=attachment_paths,
    )
    sink = FindingSink()
    stats: dict = {}
    _check_uniqueness(snap, sink, stats)
    found = [f.where for f in sink.items if f.code == "NAME.DUPLICATE_ATTACHMENT"]
    sequential = [
        key
        for key, paths in sorted(attach_index.items())
        if not _identical_shared_image(snap, paths)
    ]
    expected = [f"fig{n:02d}.png" for n in range(18) if n % 2]
    assert sequential == expected  # even groups are byte-identical pairs
    assert found == sequential  # parallel path: identical order, main-thread emit
    assert stats["names"]["duplicateGroups"] == len(expected)


def test_methodology_home_light_matches_full_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from test_discussion_v3 import P, web
    from test_discussions import command, respond_fixture
    from test_methodology_split import _grouping_world

    from expnote.research import discuss_web
    from expnote.research.annotation_store import AnnotationStore
    from expnote.research.registry import open_project

    ids = _grouping_world(tmp_path, flagged=True)
    for n, date in enumerate(("2026-12-01", "2026-12-03", "2026-12-02", "2026-11-30")):
        command(
            "main", "create", "--subject", "L1", "--date", date, "--statement",
            f"Main {n}", "-m", ids[n], "--apply",
        )  # fmt: skip
    respond_fixture(
        tmp_path,
        {
            "brief": {"model": "toy-model", "body": "Invented brief."},
            "decisions": [
                {
                    "question": "Q?",
                    "options": [
                        {"label": "Yes", "description": "y"},
                        {"label": "No", "description": "n"},
                    ],
                }
            ],
        },
    )
    client, headers = web()
    topic = client.get(f"{P}/topics/toy").json()["data"]
    if topic["open_round"] is None:
        command("round", "open", "--topic", "toy", "--apply")
        topic = client.get(f"{P}/topics/toy").json()["data"]
    closed = client.post(
        f"{P}/topics/toy/rounds/close",
        headers=headers,
        json={"round": topic["open_round"]["round_no"], "words": "Closing words."},
    )
    assert closed.status_code == 200, closed.text
    command("round", "open", "--topic", "toy", "--apply")
    # One ruling's annotation under an archive mark: the archive filtering
    # both computations share must agree item for item.
    with AnnotationStore.open("mockid") as store, store.transaction():
        marked = next(
            a["id"]
            for a in store.rows("annotations")
            if a["topic_id"] == "toy" and a["visibility"] == "published"
        )
        store.conn.execute(
            "INSERT INTO adoptions(adoption_id, topics_json, backup_dir, "
            "counts_json, at) VALUES (1, '[]', '.', '{}', '2026-12-05T00:00:00+00:00')"
        )
        store.conn.execute(
            "INSERT INTO archive_marks(rec_id, source_table, source_key, "
            "adoption_id, marked_at) VALUES (?, 'annotations', ?, 1, "
            "'2026-12-05T00:00:00+00:00')",
            (marked, marked),
        )
    full = discuss_web._methodology_home_full("mockid")
    assert full["count"] == 1 and full["topics"][0]["latestBrief"] is not None
    context = open_project("mockid")
    with discuss_web._preview_store("mockid") as store:
        light = discuss_web._methodology_home_light(store, context)
    assert light == full
    assert discuss_web.methodology_home("mockid", context=context) == full
    # The light path never touches the topic page's heavy payload pieces.
    from expnote.research import discuss_records, discuss_review, discussions, glossary

    def boom(name):
        def fail(*args, **kwargs):
            raise AssertionError(f"heavy work called: {name}")

        return fail

    monkeypatch.setattr(discuss_records, "roadmap_read", boom("roadmap_read"))
    monkeypatch.setattr(discussions, "map_read", boom("map_read"))
    monkeypatch.setattr(glossary, "terms", boom("glossary.terms"))
    monkeypatch.setattr(discuss_web, "raised_in_topic", boom("raised_in_topic"))
    monkeypatch.setattr(discuss_review, "delegated_items", boom("delegated_items"))
    with discuss_web._preview_store("mockid") as store:
        assert discuss_web._methodology_home_light(store, context) == full


def test_discuss_health_shared_across_views_on_cached_project(
    tmp_path, monkeypatch
):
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
    calls = {"health": 0}
    orig_health = discussions.health

    def counting_health(ctx):
        calls["health"] += 1
        return orig_health(ctx)

    monkeypatch.setattr(discussions, "health", counting_health)
    app = create_research_app()
    service = app.state.research
    base = "/api/research/projects/mockid"
    with TestClient(app) as client:
        # Settle the freshly created annotation store (its first read
        # absorbs WAL recovery), then count from a cold cache.
        assert client.get(f"{base}/home").status_code == 200
        service.invalidate("mockid")
        calls["health"] = 0
        # `/plans` warms `checks()` (via the derived todos) on the cached
        # project; `/home` afterwards reuses its `discuss_health` for the
        # doctor section instead of running `discussions.health` again.
        assert client.get(f"{base}/plans").status_code == 200
        assert calls["health"] == 1
        assert client.get(f"{base}/home").status_code == 200
        assert calls["health"] == 1
        # `/check` goes through the shared (warm) checks as well.
        assert client.get(f"{base}/check").status_code == 200
        assert calls["health"] == 1
    with service.view("mockid") as view:
        assert "discuss_health" in view.cache
        assert view.cache["_cached_project"].discuss_health is not None
        view.checks()
    assert calls["health"] == 1


def test_legacy_anchor_partial_context_disambiguates_repeats(tmp_path):
    """A repeated phrase resolves by the context that does match.

    The stored prefix's first characters here are wrong, so an
    all-or-nothing `endswith(prefix)` check scores every occurrence zero
    and picks the first; longest-common-context scoring picks the second
    occurrence, the one the anchor was taken from.
    """
    from expnote.research import render

    root, proj = build_vault(tmp_path)
    source = (
        "one shared phrase A\n\ntwo shared phrase B\n\nthree shared phrase C\n"
    )
    with open_view(context=make_context(root, proj)) as view:
        legacy = render.render_discussion(source, view, None, normalize_lists=False)
        new = render.render_discussion(source, view, None)
    new_text, _blocks = render.canonical_html_stream(new)
    anchor = {
        "exact": "shared phrase",
        "prefix": "XXhrase A\n\ntwo ",
        "suffix": "ZZZ",
    }
    mapped = render.translate_legacy_anchors(legacy, new, [anchor])[0]
    assert mapped is not None and mapped["exact"] == "shared phrase"
    assert mapped["startOffset"] == new_text.index(
        "shared phrase", new_text.index("two")
    )


def test_legacy_anchor_unbounded_and_incompatible_are_not_misplaced():
    """Too-large diff blocks and incompatible slices resolve to None."""
    from expnote.research import render

    # One replaced line far over the character-diff bound: mapping the
    # identical tail word through a whole-document char diff is exactly
    # the unbounded work (and guessing) the line-based bound refuses.
    old_html = "<p>" + "a" * 9000 + "target</p>"
    new_html = "<p>" + "b" * 9000 + "target</p>"
    old_text, _blocks = render.canonical_html_stream(old_html)
    pos = old_text.index("target")
    anchor = {"exact": "target", "startOffset": pos, "endOffset": pos + 6}
    assert render.translate_legacy_anchors(old_html, new_html, [anchor]) == [None]
    # A word the new render replaced outright is not the anchored selection.
    old_html = "<p>hello world</p>"
    new_html = "<p>hello there friend</p>"
    old_text, _blocks = render.canonical_html_stream(old_html)
    pos = old_text.index("world")
    anchor = {"exact": "world", "startOffset": pos, "endOffset": pos + 5}
    assert render.translate_legacy_anchors(old_html, new_html, [anchor]) == [None]


def test_legacy_anchor_large_repeated_document(tmp_path):
    """Anchors land on their own occurrence in a long, repetitive document."""
    from expnote.research import render

    root, proj = build_vault(tmp_path)
    source = (
        "".join(f"Para {i} repeated phrase.\n\n" for i in range(1200))
        + "Guide\n- repeated phrase\n- unique target here\n\nTail repeated phrase.\n"
    )
    with open_view(context=make_context(root, proj)) as view:
        legacy = render.render_discussion(source, view, None, normalize_lists=False)
        new = render.render_discussion(source, view, None)
    legacy_text, _blocks = render.canonical_html_stream(legacy)
    new_text, _blocks = render.canonical_html_stream(new)

    pos = legacy_text.index("unique target here")
    anchor = {
        "exact": "unique target here",
        "startOffset": pos,
        "endOffset": pos + len("unique target here"),
    }
    mapped = render.translate_legacy_anchors(legacy, new, [anchor])[0]
    assert mapped["exact"] == "unique target here"
    assert mapped["startOffset"] == new_text.index("unique target here")

    pos = legacy_text.index("- repeated phrase", legacy_text.index("Guide")) + 2
    anchor = {
        "exact": "repeated phrase",
        "startOffset": pos,
        "endOffset": pos + len("repeated phrase"),
    }
    mapped = render.translate_legacy_anchors(legacy, new, [anchor])[0]
    assert mapped["exact"] == "repeated phrase"
    assert mapped["startOffset"] == new_text.index(
        "repeated phrase", new_text.index("Guide")
    )


def test_locate_anchor_in_html_matches_source_lookup(tmp_path):
    """Section lookups from the one render agree with source-text lookups."""
    from expnote.research import render

    root, proj = build_vault(tmp_path)
    source = (
        "# Title\n\nIntro words here.\n\n## Setup steps\n\n"
        "Do the zeta rule now.\n\n```\n# not a heading\n```\n\n"
        "## Later $x^2$ part\n\nFinal CJK words.\n"
    )
    with open_view(context=make_context(root, proj)) as view:
        html = render.render_discussion(source, view, None)
    for anchor in (
        "§setup",
        "§Later x^2 part",
        "§missing heading",
        '"zeta rule"',
        '"intro words"',
        '"CJK words"',
        '"not in the text"',
    ):
        assert render.locate_anchor_in_html(html, anchor) == render.locate_anchor(
            source, anchor
        ), anchor


def test_section_headings_cache_bounded_and_content_keyed():
    from expnote.research import render

    with render._SECTION_HEADINGS_LOCK:
        render._SECTION_HEADINGS_CACHE.clear()
    first = render.section_headings("# A\n\nx\n")
    assert first == [{"level": 1, "name": "A"}]
    assert render.section_headings("# A\n\nx\n") == first
    with render._SECTION_HEADINGS_LOCK:
        assert len(render._SECTION_HEADINGS_CACHE) == 1
    assert render.section_headings("# B\n\ny\n") == [{"level": 1, "name": "B"}]
    for n in range(40):
        render.section_headings(f"# H{n}\n\nbody {n}\n")
    with render._SECTION_HEADINGS_LOCK:
        assert len(render._SECTION_HEADINGS_CACHE) <= (
            render._SECTION_HEADINGS_MAX_ENTRIES
        )
    # A changed text is a different key: never the previous text's headings.
    assert render.section_headings("# A changed\n\nx\n") == [
        {"level": 1, "name": "A changed"}
    ]


def test_image_conditional_get_and_external_edit_freshness(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from minivault import IMAGES_REL

    root, proj = build_vault(tmp_path)
    register(root, proj)
    app = create_research_app()
    url = "/api/research/projects/mockid/image/demo_plot.png"
    with TestClient(app) as client:
        first = client.get(url, params={"refresh": "true"})
        assert first.status_code == 200 and first.content == b"png"
        etag = first.headers["etag"]
        last_modified = first.headers["last-modified"]
        for value in (etag, f"W/{etag}", f'"other", {etag}', "*"):
            again = client.get(url, headers={"If-None-Match": value})
            assert again.status_code == 304, value
            assert again.content == b""
        ims = client.get(url, headers={"If-Modified-Since": last_modified})
        assert ims.status_code == 304
        # If-None-Match decides when both conditionals are present.
        both = client.get(
            url,
            headers={"If-None-Match": '"stale"', "If-Modified-Since": last_modified},
        )
        assert both.status_code == 200
        # An external same-size edit invalidates the indexed validator:
        # the stat no longer matches the index, so the old ETag is not
        # honoured and the new bytes are served under a fresh one.
        path = root / IMAGES_REL / "demo_plot.png"
        path.write_bytes(b"PNG")
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        edited = client.get(url, headers={"If-None-Match": etag})
        assert edited.status_code == 200 and edited.content == b"PNG"
        assert edited.headers["etag"] != etag
        again = client.get(
            url, headers={"If-None-Match": f"W/{edited.headers['etag']}"}
        )
        assert again.status_code == 304
        # Static assets get the same conditional treatment (no-cache:
        # revalidate every time, but a 304 instead of the body).
        asset = client.get("/research/research.js")
        assert asset.status_code == 200 and asset.headers["etag"]
        assert asset.headers["cache-control"] == "no-cache"
        revalidated = client.get(
            "/research/research.js",
            headers={"If-None-Match": asset.headers["etag"]},
        )
        assert revalidated.status_code == 304 and revalidated.content == b""
        strong_form = client.get(
            "/research/research.js",
            headers={"If-None-Match": asset.headers["etag"].removeprefix("W/")},
        )
        assert strong_form.status_code == 304


def test_batched_replies_versions_and_readonly_document_preview(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    import hashlib

    from test_discussions import command, publish_fixture
    from writekit import registered_vault

    from expnote.research import discussions
    from expnote.research.annotation_address import scope_for_doc
    from expnote.research.annotation_store import AnnotationStore, store_path
    from expnote.research.document_model import (
        serialize_annotation,
        serialize_annotations,
    )

    registered_vault(tmp_path)
    command("topic", "new", "20261207_round", "--title", "Round", "--apply")
    source = tmp_path / "report.md"
    source.write_text(
        "# Opening\n\nBody one.\n\nby user: a question?\n", encoding="utf-8"
    )
    doc = publish_fixture(source)["data"]["document"]
    source.write_text(
        "# Opening\n\nBody two.\n\n## Next steps\n\nMore.\n\n"
        "by user: a question?\n",
        encoding="utf-8",
    )
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import file_path

    target = file_path(open_project("mockid").resolved, doc["file_key"])
    command(
        "publish", str(target), "--from", str(source),
        "--allow-no-author-block", "--new-version", "--apply",
    )  # fmt: skip
    doc_id = doc["doc_id"]
    with AnnotationStore.open("mockid") as store, store.transaction():
        discussions.relay_item(store, "20261207_round", "main", "A first note")
        discussions.relay_item(store, "20261207_round", "main", "A second note")
        anns = store.rows("annotations")
        assert len(anns) == 2
        history = discussions.versions_map(store, [doc_id])[doc_id]
        assert [v["version_seq"] for v in history] == [1, 2]
        assert history == discussions.versions(store, doc_id)
        first = anns[0]["id"]
        for body in ("reply one", "reply two"):
            store.conn.execute(
                "INSERT INTO annotation_replies(annotation_id, body, "
                "author_type, author_id, target_version_sha256, created_at) "
                "VALUES (?, ?, 'agent', 'main', ?, '2026-12-07T00:00:00+00:00')",
                (first, body, history[-1]["sha256"]),
            )
        payloads = serialize_annotations(store, anns)
        assert payloads == [serialize_annotation(store, a) for a in anns]
        # The stored row first, then the computed fields, the address last.
        assert list(payloads[0])[-6:] == [
            "anchorRev", "address", "label", "scope", "localNo", "legacyId",
        ]  # fmt: skip
        # With no scope given, the row's own document is the context.
        own = scope_for_doc(anns[0]["doc_id"])
        assert payloads[0] == serialize_annotation(store, anns[0], context_scope=own)
        assert [r["body"] for r in payloads[0]["replies"]] == [
            "reply one",
            "reply two",
        ]
    base = f"/api/research/projects/mockid/discussions/docs/{doc_id}"
    app = create_research_app()
    with TestClient(app) as client:
        assert client.get(base).status_code == 200  # settle WAL recovery
        store_file = store_path("mockid")
        settled = hashlib.sha256(store_file.read_bytes()).hexdigest()
        data = client.get(base, params={"section": "Next steps"}).json()["data"]
        assert data["sectionTarget"] == {
            "anchor": "Next steps",
            "found": True,
            "index": 1,
        }
        assert [v["version_seq"] for v in data["versions"]] == [1, 2]
        assert data["topic_docs"][0]["doc_id"] == doc_id
        assert hashlib.sha256(store_file.read_bytes()).hexdigest() == settled


def test_home_doctor_recomputes_after_external_vault_edit(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPNOTE_RESEARCH_HOME", str(tmp_path / "state"))
    from expnote.research import home as home_mod
    from expnote.research import web_routes

    root, proj = build_vault(tmp_path)
    register(root, proj)
    counts = {"doctor": 0}
    orig_doctor = home_mod.run_doctor

    def counting_doctor(*args, **kwargs):
        counts["doctor"] += 1
        return orig_doctor(*args, **kwargs)

    monkeypatch.setattr(home_mod, "run_doctor", counting_doctor)
    monkeypatch.setattr(web_routes, "run_doctor", counting_doctor)
    base = "/api/research/projects/mockid"
    app = create_research_app()
    with TestClient(app) as client:
        assert client.get(f"{base}/home").status_code == 200
        assert counts["doctor"] == 1
        assert client.get(f"{base}/home").status_code == 200
        assert counts["doctor"] == 1  # cached on the unchanged project
        # An editor (or CLI) writes a new vault file behind the server's
        # back; the refresh picks it up, the state stamp changes, and the
        # cached doctor section is recomputed instead of served stale.
        (root / "external_note.md").write_text("# External\n\nNew.\n", encoding="utf-8")
        assert client.get(f"{base}/home", params={"refresh": "true"}).status_code == 200
        assert counts["doctor"] == 2
        assert client.get(f"{base}/home").status_code == 200
        assert counts["doctor"] == 2


def test_discussion_render_without_store_leaves_wikilinks_alone(tmp_path):
    # AnnotationReference now matches every [[...]] token and decides by
    # parse_address; with no store, an ordinary wikilink must still resolve
    # as a wikilink (the fall-through), not render broken or crash.
    from expnote.research import render

    root, proj = build_vault(tmp_path)
    with open_view(context=make_context(root, proj)) as view:
        html = render.render_discussion("See [[PLAN-900A--demo]] plainly.", view, None)
    assert "#/p/mockid/plan/PLAN-900A" in html
    assert "annotation-reference" not in html

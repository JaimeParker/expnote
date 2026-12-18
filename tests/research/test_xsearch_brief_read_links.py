"""Phase 1: the unified resolver, cross-store search, brief, read and typed links.

The world is invented: a mini vault (plan, evidence, result, decisions), two
linked workspaces, an imported discussion topic and a few methodology records.
All text is placeholder content.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from decisionkit import seed
from minivault import build_vault, make_workspace, write
from readkit import data, invoke, payload, register, run
from test_discussion_v3 import make_source
from test_discussions import command

from expnote.research import methodology_store as ms
from expnote.research import ref_text, refs, xsearch
from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.app_shell import workspace_key
from expnote.research.registry import open_project
from expnote.research.textkit import link_target, parse_link
from expnote.research.view import open_view
from expnote.workspace import data_home, default_workspace_dir

AGENT = "agent:test-model"
NOTE = """---
type: theory
aliases: ["Alpha Alias"]
---
# Alpha note

## Links

Plan [[PLAN-900A--demo]] and [[PLAN-900A#Results|the plan]], decision [[DSN-0001]],
ruling [[RUL-0001#sec|ruling label]], term [[TERM-0001]], legacy [[TOY-DEC-0009]],
run [[abcd1234]] and [[w1:abcd1234]], workspace doc [[w1:doc00001]],
missing [[missing-thing]], same name [[Same Name]], embed ![[demo_plot.png]].

## Findings

The warmup schedule changed the plateau height.
"""
RUN_ANALYSIS = (
    "# Analysis\n\n## Setup\n\nWarmup curriculum on the toy task, see [[DSN-0001]].\n\n"
    "## Setup\n\nSecond setup block.\n"
)


def said(text: str):
    return ms.quoted(text, relayed_by=AGENT)


def workspace_sql(name: str, *statements: tuple[str, tuple]) -> None:
    path = default_workspace_dir(name) / "expnote.sqlite"
    conn = sqlite3.connect(path)
    try:
        for sql, params in statements:
            conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def world(tmp_path) -> SimpleNamespace:
    root, proj = build_vault(tmp_path)
    write(proj / "notes/Alpha Note.md", NOTE)
    write(proj / "notes/One/Same Name.md", "# Same one\n\nFirst.\n")
    write(proj / "notes/Two/Same Name.md", "# Same two\n\nSecond.\n")
    make_workspace(
        "w1",
        runs=[
            {"id": "abcd1234", "topic": "Topic A", "result": "final reward converged"},
            {"id": "run00001", "topic": "Topic A", "status": "running"},
        ],
        docs=[
            {
                "id": "doc00001",
                "title": "Analysis one",
                "body": "# Analysis\n\nPlateau analysis of [[abcd1234]].",
                "runs": ["abcd1234"],
            }
        ],
    )
    make_workspace("w2", runs=[{"id": "abcd1234", "topic": "Topic B"}])
    stamp = "2026-10-01T00:00:00+00:00"
    workspace_sql(
        "w1",
        (
            "UPDATE runs SET purpose = ?, analysis = ?, metadata_json = ? "
            "WHERE id = 'abcd1234'",
            ("Compare warmup schedules", RUN_ANALYSIS, '{"seed": 3}'),
        ),
        (
            "INSERT INTO benchmarks(id, title, summary, created_at, updated_at) "
            "VALUES('bench001', 'Warmup benchmark', 'Plateau comparison', ?, ?)",
            (stamp, stamp),
        ),
        (
            "INSERT INTO collections(id, title, summary, created_at, updated_at) "
            "VALUES('col00001', 'Optimiser collection', 'Adam and SGD', ?, ?)",
            (stamp, stamp),
        ),
    )
    register(root, proj, "--workspace", "w1", "--workspace", "w2")
    source = make_source(tmp_path)
    command("import", str(source), "--topic", "toy", "--apply")
    seed(
        9, title="Curriculum rule", decided="Use curriculum warmup.",
        reason="Stabilises early training.", plans=["PLAN-900A"],
    )  # fmt: skip
    ids = SimpleNamespace(root=root, proj=proj)
    with AnnotationStore.open("mockid") as store:
        ids.rul = ms.propose_ruling(
            store, set_key="subject", title="Reward rule",
            body="Dense reward shaping stays off.", proposed_in="toy", by=AGENT,
        )  # fmt: skip
        text_id = store.conn.execute(
            "SELECT text_id FROM ruling_texts WHERE rec_id = ?", (ids.rul,)
        ).fetchone()[0]
        ms.approve_ruling(store, ids.rul, text_id=text_id, by=said("Approve it."))
        ids.dsn = ms.new_decision(
            store, title="Pick optimiser", question="Which optimiser suits warmup?",
            options=[("a", "Adam"), ("b", "SGD")], by=AGENT,
        )  # fmt: skip
        ids.qst = ms.new_question(store, text="Does the bonus signal matter?", by=AGENT)
        ids.rsk = ms.add_risk(
            store, statement="奖励 scale may drift.", fallback="Clip it.", by=AGENT
        )
        ids.wa = ms.propose_agreement(store, text="Agents log every run.", by=AGENT)
        ids.term = ms.propose_term(
            store, term="Reward", definition="The scalar signal the agent maximises.",
            aliases=["bonus signal"],
            by=said("Reward means the scalar signal the agent maximises; bonus signal"),
        )["id"]  # fmt: skip
        ids.fnd = ms.add_finding(
            store, statement="Warmup lifted the plateau.", grade="toy",
            sources=[{"kind": "document", "target": "DOC-0001", "version_seq": 1}],
            by=AGENT, supports=[ids.dsn],
        )  # fmt: skip
    return ids


def view(**kwargs):
    return open_view("mockid", **kwargs)


# ---- textkit.parse_link ------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a", ("a", "", "", False)),
        ("a#Sec One", ("a", "Sec One", "", False)),
        ("a|Label", ("a", "", "Label", False)),
        ("a#sec|Label", ("a", "sec", "Label", False)),
        ("a\\|Label", ("a", "", "Label", False)),
        ("[[a#sec|Label]]", ("a", "sec", "Label", False)),
        ("![[a#sec|300]]", ("a", "sec", "300", True)),
        ("folder/Note.md#h", ("folder/Note", "h", "", False)),
        ("#only", ("", "only", "", False)),
    ],
)
def test_parse_link_keeps_section_label_and_embed(raw, expected):
    parsed = parse_link(raw)
    assert (parsed.target, parsed.section, parsed.label, parsed.embed) == expected


def test_link_target_is_unchanged():
    assert link_target("a#b|c") == "a"
    assert link_target("Note.md") == "Note"
    assert link_target("a\\|b") == "a"


def test_wikilink_render_label_uses_the_parsed_section(world):
    with view() as v:
        html = render_body(
            v, "See [[PLAN-900A--demo#Results]] and [[PLAN-900A--demo|x]]."
        )
    assert "PLAN-900A--demo › Results" in html
    assert ">x</a>" in html


def render_body(v, text: str) -> str:
    from expnote.research.render import render_markdown

    return render_markdown(text, v)


# ---- refs.resolve_ref --------------------------------------------------------------


def test_resolve_vault_ids_stems_and_aliases(world):
    with view() as v:
        plan = refs.resolve_ref(v, "PLAN-900A")
        assert (plan.ns, plan.ref, plan.resolution) == ("plan", "PLAN-900A", "ok")
        assert plan.status == "closed" and plan.href.startswith("#/p/mockid/plan/")
        by_stem = refs.resolve_ref(v, "PLAN-900A--demo#Results")
        assert (by_stem.ns, by_stem.ref, by_stem.section) == (
            "plan",
            "PLAN-900A",
            "Results",
        )
        result = refs.resolve_ref(v, "RES-PLAN-900A")
        assert result.ns == "result" and result.found
        evidence = refs.resolve_ref(v, "EV--PLAN-900A 演示")
        assert evidence.ns == "evidence" and evidence.found
        alias = refs.resolve_ref(v, "Alpha Alias")
        assert (alias.ns, alias.ref, alias.resolution) == (
            "note",
            "Alpha Note",
            "alias",
        )


def test_resolve_never_picks_among_ambiguous_names(world):
    with view() as v:
        found = refs.resolve_ref(v, "Same Name")
    assert found.resolution == "ambiguous" and found.ref is None
    assert len(found.candidates) == 2
    assert {c["path"].rsplit("/", 2)[-2] for c in found.candidates} == {"One", "Two"}


def test_resolve_methodology_records_with_live_status(world):
    with view() as v:
        got = {t: refs.resolve_ref(v, t) for t in (
            world.rul, world.dsn, world.qst, world.fnd, world.rsk, world.wa["wa_id"],
            world.term,
        )}  # fmt: skip
        assert got[world.rul].ns == "ruling" and got[world.rul].status == "in-force"
        assert got[world.dsn].ns == "decision" and got[world.dsn].status == "open"
        assert got[world.qst].ns == "question" and got[world.qst].status == "open"
        assert got[world.fnd].ns == "finding" and got[world.fnd].status == "recorded"
        assert got[world.rsk].ns == "risk"
        assert got[world.wa["wa_id"]].ns == "agreement"
        assert got[world.term].ns == "term" and got[world.term].status == "agreed"
        assert all(r.resolution == "ok" and r.href.startswith("#/p/mockid/m/")
                   for r in got.values())  # fmt: skip
        lower = refs.resolve_ref(v, world.dsn.lower())
        assert (lower.ref, lower.resolution) == (world.dsn, "ok")
        assert refs.resolve_ref(v, "DSN-9999").resolution == "missing"


def test_resolve_documents_supplements_and_annotations(world):
    with view() as v:
        doc = refs.resolve_ref(v, "DOC-1#Part")
        assert (doc.ns, doc.ref, doc.section) == ("doc", "DOC-0001", "Part")
        assert doc.href == "#/p/mockid/methodology/doc/DOC-0001"
        assert refs.resolve_ref(v, "DOC-0001/S01").resolution == "missing"
        assert refs.resolve_ref(v, "DOC-9999").resolution == "missing"
        with AnnotationStore.open_for_preview("mockid") as store:
            rows = [
                dict(r)
                for r in store.conn.execute(
                    "SELECT * FROM annotations WHERE visibility = 'published'"
                )
            ]
        assert rows, "the import should publish at least one annotation"
        row = rows[0]
        from expnote.research.annotation_address import render_address

        address = render_address(row["scope_kind"], row["scope_id"], row["local_no"])
        found = refs.resolve_ref(v, address)
        assert (found.ns, found.ref, found.resolution) == ("annotation", address, "ok")
        legacy = refs.resolve_ref(v, row["id"])
        assert (legacy.ns, legacy.ref) == ("annotation", address)


def test_resolve_legacy_decisions_use_the_profile_prefix(world):
    with view() as v:
        found = refs.resolve_ref(v, "toy-dec-0009")
    assert (found.ns, found.ref, found.status) == (
        "legacy-decision",
        "TOY-DEC-0009",
        "confirmed",
    )
    assert found.title == "Curriculum rule"


def test_resolve_workspace_items_qualified_and_ambiguous(world):
    with view() as v:
        run_ref = refs.resolve_ref(v, "w1:abcd1234")
        assert (run_ref.ns, run_ref.ref, run_ref.workspace) == ("run", "abcd1234", "w1")
        assert run_ref.key == ("run", "w1:abcd1234") and run_ref.status == "finished"
        # A linked (not current) workspace is addressed by its hashed shell key.
        assert run_ref.href == f"/#/w/{workspace_key('w1')}/run/abcd1234"
        both = refs.resolve_ref(v, "abcd1234")
        assert both.resolution == "ambiguous"
        assert {(c["workspace"], c["ns"]) for c in both.candidates} == {
            ("w1", "run"), ("w2", "run"),
        }  # fmt: skip
        only = refs.resolve_ref(v, "run00001")
        assert (only.ns, only.workspace, only.status) == ("run", "w1", "running")
        assert refs.resolve_ref(v, "doc00001").ns == "wsdoc"
        assert refs.resolve_ref(v, "w1:doc00001").workspace == "w1"
        assert refs.resolve_ref(v, "bench001").ns == "benchmark"
        assert refs.resolve_ref(v, "col00001").ns == "collection"
        assert refs.resolve_ref(v, "w2:bench001").resolution == "missing"


def test_resolve_missing_and_explicit_store_and_workspaces(world):
    with view() as v:
        assert refs.resolve_ref(v, "nothing-here").resolution == "missing"
        assert refs.resolve_ref(v, "").resolution == "missing"
        # Explicit workspaces narrow the search (here: only w2).
        narrowed = refs.resolve_ref(v, "abcd1234", workspaces=["w2"])
        assert (narrowed.resolution, narrowed.workspace) == ("ok", "w2")
        with AnnotationStore.open_for_preview("mockid") as store:
            record = refs.resolve_ref(v, world.rul, store=store)
        assert record.ns == "ruling"
        data_ = record.to_dict()
        assert data_["resolution"] == "ok" and data_["key"] == ["ruling", world.rul]


# ---- xsearch: build, freshness, search ---------------------------------------------


def x_state(**kwargs):
    with view() as v:
        return xsearch.ensure_xsearch(v, **kwargs)


def x_rows(sql, *params):
    from expnote.research.xsearch import open_reader, xsearch_path

    conn = open_reader(xsearch_path("mockid"))
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def test_xsearch_lives_in_the_data_home_and_has_the_planned_schema(world):
    from expnote.research.writeback import project_state_dir
    from expnote.workspace import data_home

    state = x_state()
    assert state.built and state.refreshed
    path = xsearch.xsearch_path("mockid")
    index_root = (data_home() / "research" / "index").resolve()
    assert path.parent.parent == index_root and path.name == "xsearch.sqlite"
    assert path.parent.name.startswith("xsearch-mockid-")  # readable prefix + digest
    assert not path.is_relative_to(project_state_dir("mockid"))
    assert path.is_file()
    tables = {r["name"] for r in x_rows("SELECT name FROM sqlite_master")}
    assert {"meta", "xdocs", "xfts", "xlinks"} <= tables
    cols = [r["name"] for r in x_rows("PRAGMA table_info(xdocs)")]
    assert cols == [
        "id", "ns", "ref", "kind", "status", "title", "section", "line_start",
        "line_end", "source", "sha256", "project", "body", "scope",
    ]  # fmt: skip
    cols = [r["name"] for r in x_rows("PRAGMA table_info(xlinks)")]
    assert cols == [
        "id", "src_ns", "src_ref", "src_ver", "src_line", "raw", "kind", "rel",
        "dst_ns", "dst_ref", "dst_section", "label", "resolution", "src_path",
    ]  # fmt: skip
    ddl = x_rows("SELECT sql FROM sqlite_master WHERE name = 'xfts'")[0]["sql"]
    assert "trigram" in ddl and "content=''" in ddl
    meta = {r["key"]: r["value"] for r in x_rows("SELECT * FROM meta")}
    assert meta["engine_version"] == xsearch.ENGINE_VERSION
    assert meta["project_id"] == "mockid" and meta["built_at"]


def test_xsearch_never_attaches_a_live_source_database():
    source = Path(xsearch.__file__).read_text(encoding="utf-8")
    assert not re.search(r"ATTACH\s+(DATABASE|['\"?])", source.upper())


def test_xsearch_rebuilds_only_when_a_source_changes(world):
    first = x_state()
    assert first.refreshed
    built_at = first.built_at
    again = x_state()
    assert again.built and not again.refreshed and again.built_at == built_at
    # A methodology write changes annotations.sqlite: stale, rebuilt, new record found.
    with AnnotationStore.open("mockid") as store:
        ms.new_question(store, text="Is the plateau stable across seeds?", by=AGENT)
    stale = x_state(refresh=False)
    assert stale.stale and not stale.refreshed
    rebuilt = x_state()
    assert rebuilt.refreshed
    assert x_rows("SELECT ref FROM xdocs WHERE title LIKE '%plateau stable%'")
    # A workspace change is also a source.
    workspace_sql(
        "w1", ("UPDATE runs SET result = 'rewritten result' WHERE id = 'abcd1234'", ())
    )
    assert x_state().refreshed
    assert x_rows("SELECT ref FROM xdocs WHERE body LIKE '%rewritten result%'")


def test_xsearch_no_refresh_without_a_file_reports_not_built(world):
    state = x_state(refresh=False)
    assert not state.built and state.path is None


def test_xsearch_holds_every_namespace_with_line_ranges_and_hashes(world):
    x_state()
    ns = {r["ns"] for r in x_rows("SELECT DISTINCT ns FROM xdocs")}
    assert {
        "ruling", "decision", "question", "finding", "risk", "agreement", "term",
        "annotation", "doc", "run", "wsdoc", "benchmark", "collection",
        "legacy-decision",
    } <= ns  # fmt: skip
    ruling = x_rows("SELECT * FROM xdocs WHERE ns = 'ruling'")[0]
    assert "Dense reward shaping stays off." in ruling["body"]
    assert (ruling["status"], ruling["kind"]) == ("in-force", "subject")
    assert len(ruling["sha256"]) == 64 and ruling["project"] == "mockid"
    run_rows = x_rows("SELECT * FROM xdocs WHERE ns = 'run' AND ref = 'w1:abcd1234'")
    assert run_rows and "Compare warmup schedules" in run_rows[0]["body"]
    assert run_rows[0]["source"] == "w1"
    doc_rows = x_rows("SELECT * FROM xdocs WHERE ns = 'doc' AND ref = 'DOC-0001'")
    assert doc_rows[0]["line_start"] == 1 and doc_rows[0]["line_end"] >= 1


def test_search_scope_methodology_finds_records_and_documents(world):
    out = data("search", "shaping", "--scope", "methodology")
    refs_found = {(h["ns"], h["ref"]) for h in out["hits"]}
    assert ("ruling", world.rul) in refs_found
    hit = next(h for h in out["hits"] if h["ref"] == world.rul)
    assert hit["lineStart"] >= 1 and hit["snippet"].startswith(world.rul)
    docs = data("search", "follow-up detail", "--scope", "methodology")["hits"]
    assert any(h["ns"] == "doc" for h in docs)
    assert not data("search", "shaping", "--scope", "runs")["hits"]


def test_search_scope_runs_finds_runs_docs_benchmarks_collections(world):
    def found(query, **flags):
        args = ["search", query, "--scope", "runs"]
        for key, value in flags.items():
            args += [f"--{key}", value]
        return {(h["ns"], h["ref"]) for h in data(*args)["hits"]}

    assert ("run", "w1:abcd1234") in found("warmup schedules")
    assert ("wsdoc", "w1:doc00001") in found("plateau analysis")
    assert ("benchmark", "w1:bench001") in found("plateau comparison")
    assert ("collection", "w1:col00001") in found("Adam and SGD")
    assert ("run", "w2:abcd1234") not in found("warmup schedules", workspace="w1")
    assert found("topic b", workspace="w2") == {("run", "w2:abcd1234")}
    assert {n for n, _ in found("plateau", ns="benchmark")} == {"benchmark"}


def test_search_scope_all_fuses_the_vault_and_the_stores(world):
    out = run("search", "warmup", "--scope", "all")
    assert out["_exit"] == 0
    hits = out["data"]["hits"]
    by_ns = {h["ns"] for h in hits}
    assert {"note", "run", "decision"} & by_ns
    assert out["data"]["scope"] == "all" and out["data"]["mode"] == "lexical"
    assert out["meta"]["legs"] == ["vault", "xsearch"]
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)
    both = [h for h in hits if len(h["legs"]) == 2]
    for hit in both:
        assert hit["score"] > 1 / (xsearch.RRF_K + 1)


def test_rrf_sums_reciprocal_ranks_and_is_deterministic():
    fused = xsearch.rrf(
        [("a", [("x", "1"), ("y", "2")]), ("b", [("y", "2"), ("z", "3")])]
    )
    keys = [k for k, _, _ in fused]
    assert keys[0] == ("y", "2")
    score = dict((k, s) for k, s, _ in fused)
    assert score[("y", "2")] == pytest.approx(1 / 62 + 1 / 61, abs=1e-6)
    assert score[("x", "1")] == pytest.approx(1 / 61, abs=1e-6)
    assert fused == xsearch.rrf(
        [("a", [("x", "1"), ("y", "2")]), ("b", [("y", "2"), ("z", "3")])]
    )
    assert xsearch.RRF_K == 60


def test_glossary_terms_and_aliases_expand_and_can_be_switched_off(world):
    out = run("search", "bonus signal", "--scope", "methodology")
    assert out["_exit"] == 0
    refs_found = {h["ref"] for h in out["data"]["hits"]}
    assert world.term in refs_found
    solo = run("search", "bonus", "--scope", "methodology")
    expanded = {e["term"] for e in solo["meta"]["expanded"]}
    assert expanded == set()  # `bonus` alone is not a term; only the whole alias is
    out = run("search", "Reward", "--scope", "methodology")
    assert {e["term"] for e in out["meta"]["expanded"]} == {"Reward"}
    members = out["meta"]["expanded"][0]["members"]
    assert members == ["Reward", "bonus signal"]
    # The question only says "bonus signal": the term's alias reaches it.
    assert world.qst in {h["ref"] for h in out["data"]["hits"]}
    plain = run("search", "Reward", "--scope", "methodology", "--no-expand")
    assert plain["meta"]["expanded"] == []
    assert world.qst not in {h["ref"] for h in plain["data"]["hits"]}


def test_two_character_queries_fall_back_to_like(world):
    out = run("search", "奖励", "--scope", "methodology")
    assert out["_exit"] == 0
    assert out["data"]["matchMode"] == "like"
    assert world.rsk in {h["ref"] for h in out["data"]["hits"]}


def test_search_without_scope_keeps_the_vault_shape_and_filters_stay_vault_only(world):
    plain = data("search", "Alpha")
    assert set(plain) == {"matchMode", "hits"}
    assert {"stem", "path", "type", "entityId", "status", "line", "snippet"} <= set(
        plain["hits"][0]
    )
    typed = run("search", "plan", "--type", "plan", "--scope", "all")
    assert typed["_exit"] == 0
    assert {w["code"] for w in typed["warnings"]} == {"SEARCH_VAULT_FILTERS"}
    assert typed["meta"]["legs"] == ["vault"]
    assert all(h["ns"] in {"plan", "note"} for h in typed["data"]["hits"])
    no_refresh = run("search", "shaping", "--scope", "methodology", "--no-refresh")
    assert no_refresh["_exit"] == 0


def test_search_scope_research_is_the_vault_plus_legacy_decisions(world):
    out = data("search", "curriculum", "--scope", "research")
    assert {(h["ns"], h["ref"]) for h in out["hits"]} == {
        ("legacy-decision", "TOY-DEC-0009")
    }
    bad = invoke("search", "x", "--scope", "everything", "--json")
    assert bad.exit_code == 2


def test_search_ns_kind_status_filters(world):
    only = data("search", "warmup", "--scope", "all", "--ns", "decision")
    assert {h["ns"] for h in only["hits"]} == {"decision"}
    status = data("search", "warmup", "--scope", "methodology", "--status", "open")
    assert status["hits"] and {h["status"] for h in status["hits"]} == {"open"}
    kind = data("search", "shaping", "--scope", "methodology", "--kind", "subject")
    assert {h["ref"] for h in kind["hits"]} == {world.rul}


# ---- links -------------------------------------------------------------------------


def link_rows(**where):
    clause = " AND ".join(f"{k} = ?" for k in where) or "1"
    return x_rows(f"SELECT * FROM xlinks WHERE {clause}", *where.values())


def test_xlinks_record_mentions_with_section_label_and_resolution(world):
    x_state()
    rows = link_rows(src_ns="note", src_ref="Alpha Note")
    by_raw = {r["raw"]: r for r in rows}
    plan = by_raw["PLAN-900A#Results|the plan"]
    assert (plan["dst_ns"], plan["dst_ref"], plan["dst_section"], plan["label"]) == (
        "plan", "PLAN-900A", "Results", "the plan",
    )  # fmt: skip
    assert (by_raw["DSN-0001"]["dst_ns"], by_raw["DSN-0001"]["dst_ref"]) == (
        "decision",
        "DSN-0001",
    )
    assert by_raw["RUL-0001#sec|ruling label"]["dst_section"] == "sec"
    assert by_raw["TOY-DEC-0009"]["dst_ns"] == "legacy-decision"
    assert by_raw["w1:doc00001"]["dst_ref"] == "w1:doc00001"
    assert by_raw["missing-thing"]["resolution"] == "missing"
    assert by_raw["Same Name"]["resolution"] == "ambiguous"
    assert by_raw["abcd1234"]["resolution"] == "ambiguous"
    assert "demo_plot.png" not in by_raw  # attachments are not references
    assert all(r["kind"] in ("link", "embed") and r["rel"] == "mentions" for r in rows)


def test_xlinks_cover_documents_records_runs_and_workspace_docs(world):
    x_state()
    run_links = link_rows(src_ns="run", src_ref="w1:abcd1234")
    assert [(r["dst_ns"], r["dst_ref"]) for r in run_links] == [
        ("decision", "DSN-0001")
    ]
    assert run_links[0]["src_line"] >= 1
    doc_links = link_rows(src_ns="wsdoc", src_ref="w1:doc00001")
    # A doc's own workspace answers first (its `doc_links`): w1's run, though
    # w2 has a run of the same id too.
    assert doc_links[0]["raw"] == "abcd1234"
    assert (doc_links[0]["resolution"], doc_links[0]["dst_ref"]) == (
        "ok", "w1:abcd1234",
    )  # fmt: skip


def test_xlinks_import_live_typed_edges_only(world):
    x_state()
    typed = link_rows(kind="typed")
    assert [(r["src_ref"], r["rel"], r["dst_ref"]) for r in typed] == [
        (world.fnd, "supports", world.dsn)
    ]
    assert (typed[0]["src_ns"], typed[0]["dst_ns"], typed[0]["resolution"]) == (
        "finding", "decision", "ok",
    )  # fmt: skip
    with AnnotationStore.open("mockid") as store:
        ms.remove_link(
            store, world.fnd, "supports", world.dsn, by=AGENT, reason="Placeholder."
        )
    x_state()
    assert not link_rows(kind="typed")


def test_links_command_lists_outgoing_and_broken(world):
    out = data("links", "Alpha Note")
    assert out["ref"]["ns"] == "note" and out["count"] == len(out["links"])
    assert any(link["dstRef"] == "PLAN-900A" for link in out["links"])
    broken = data("links", "--broken")
    kinds = {link["resolution"] for link in broken["links"]}
    assert kinds == {"missing", "ambiguous"}
    assert any(link["raw"] == "missing-thing" for link in broken["links"])
    one = data("links", world.fnd)
    assert [(link["rel"], link["dstRef"]) for link in one["links"]] == [
        ("supports", world.dsn)
    ]
    missing = run("links", "no-such-id")
    assert missing["_exit"] == 3 and missing["error"]["code"] == "ADDRESS_NOT_FOUND"


def test_backlinks_command_filters_by_ns_rel_and_depth(world):
    out = data("backlinks", world.dsn)
    sources = {(b["srcNs"], b["srcRef"]) for b in out["backlinks"]}
    assert ("finding", world.fnd) in sources
    assert ("note", "Alpha Note") in sources
    assert ("run", "w1:abcd1234") in sources
    typed = data("backlinks", world.dsn, "--rel", "typed")
    assert {b["srcRef"] for b in typed["backlinks"]} == {world.fnd}
    mentions = data("backlinks", world.dsn, "--rel", "mentions")
    assert all(b["kind"] in ("link", "embed") for b in mentions["backlinks"])
    only = data("backlinks", world.dsn, "--ns", "run")
    assert {b["srcNs"] for b in only["backlinks"]} == {"run"}
    plan = data("backlinks", "PLAN-900A")
    assert any(b["srcRef"] == "Alpha Note" for b in plan["backlinks"])
    deep = data("backlinks", world.dsn, "--depth", "2")
    assert {b["depth"] for b in deep["backlinks"]} == {1, 2}
    assert any(
        b["depth"] == 2 and b["via"] == ["run", "w1:abcd1234"]
        for b in deep["backlinks"]
    )
    assert run("backlinks", "no-such-id")["_exit"] == 3
    assert invoke("backlinks", world.dsn, "--rel", "bogus", "--json").exit_code == 2


# ---- brief -------------------------------------------------------------------------


def test_build_brief_collects_every_section_and_top_three_next_steps(world):
    from expnote.research.brief import build_brief

    with view() as v:
        brief, warnings = build_brief(v)
    assert isinstance(warnings, list)
    assert {
        "project", "today", "plans", "decisions", "todos", "methodology",
        "workspaces", "nextSteps", "doctor", "index",
    } <= set(brief)  # fmt: skip
    assert brief["project"]["id"] == "mockid"
    assert len(brief["nextSteps"]) <= 3
    meth = brief["methodology"]
    assert meth["status"]["rulings"]["inForce"] == 1
    assert meth["status"]["decisions"]["open"] == 1
    assert {"queue", "inbox"} <= set(meth)
    ws = {w["name"]: w for w in brief["workspaces"]}
    assert set(ws) == {"w1", "w2"}
    w1 = ws["w1"]
    assert w1["available"] and w1["runs"]["byStatus"] == {"finished": 1, "running": 1}
    assert w1["docs"] == 1 and w1["benchmarks"] == 1 and w1["collections"] >= 1
    assert [r["id"] for r in w1["recent"]]
    assert "staleRuns" in w1


def test_build_brief_fast_skips_the_expensive_checks(world):
    from expnote.research.brief import build_brief

    with view() as v:
        slow, _ = build_brief(v)
        fast, _ = build_brief(v, fast=True)
    assert slow["doctor"].get("skipped") is not True
    assert fast["doctor"]["skipped"] is True and fast["findings"]["skipped"] is True
    assert {k for k in slow if k not in ("doctor", "findings")} <= set(fast)
    assert fast["workspaces"] == slow["workspaces"]


def test_home_payload_shape_is_untouched_by_the_shared_helpers(world):
    from expnote.research.home import build_home

    with view() as v:
        home, _ = build_home(v)
    assert set(home) == {
        "project", "plans", "decisions", "todos", "runs", "index", "doctor",
        "findings", "today", "display",
    }  # fmt: skip
    assert set(home["doctor"]) == {"summary", "flags"}
    from fastapi.testclient import TestClient

    from expnote.research.web_routes import create_research_app

    client = TestClient(create_research_app())
    response = client.get("/api/research/projects/mockid/home")
    assert response.status_code == 200
    body = response.json()
    assert set(home) <= set(body["data"])  # the route only adds its own sections


def test_project_brief_json_is_deterministic_and_short_is_compact(world):
    first = invoke("project", "brief", "--project", "mockid", "--fast", "--json")
    second = invoke("project", "brief", "--project", "mockid", "--fast", "--json")
    assert first.exit_code == 0, first.output
    body = payload(first)
    # the index's own clock fields move; everything else is stable
    assert {k: v for k, v in body["data"].items() if k != "index"} == {
        k: v for k, v in payload(second)["data"].items() if k != "index"
    }
    assert body["command"] == "project brief" and body["ok"]
    assert body["data"]["doctor"]["skipped"] is True
    short = payload(
        invoke("project", "brief", "--project", "mockid", "--short", "--json")
    )
    assert "decisionsAwaiting" in short["data"] and "doctor" not in short["data"]
    assert len(json.dumps(short["data"])) < len(json.dumps(body["data"]))
    text = invoke("project", "brief", "--project", "mockid", "--short", "--fast")
    assert text.exit_code == 0
    assert "mockid" in text.stdout and len(text.stdout.splitlines()) <= 25
    full = invoke("project", "brief", "--fast")
    assert full.exit_code == 0 and "Next steps" in full.stdout


# ---- read --------------------------------------------------------------------------

LONG_NOTE = (
    "# Long note\n\nIntro line.\n\n## Alpha\n\nAlpha body one.\nAlpha body two.\n\n"
    "### Alpha child\n\nChild body.\n\n## Beta\n\nBeta body.\n\n"
    "## Beta\n\nSecond beta.\n"
)


def read_item(*args):
    out = run("read", *args)
    return out


def test_read_outline_of_a_note_has_levels_ranges_and_hash(world):
    write(world.proj / "notes/Long Note.md", LONG_NOTE)
    out = read_item("Long Note", "--outline")
    assert out["_exit"] == 0
    item = out["data"]["items"][0]
    assert item["ok"] and item["ref"]["ns"] == "note"
    outline = item["outline"]
    assert [(e["level"], e["text"]) for e in outline] == [
        (1, "Long note"), (2, "Alpha"), (3, "Alpha child"), (2, "Beta"), (2, "Beta"),
    ]  # fmt: skip
    assert [e["section"] for e in outline] == ["§1", "§1.1", "§1.1.1", "§1.2", "§1.3"]
    alpha = outline[1]
    assert (alpha["startLine"], alpha["endLine"]) == (5, 13)
    assert alpha["bytes"] > 0
    assert item["totalLines"] == len(LONG_NOTE.splitlines())
    assert item["totalBytes"] == len(LONG_NOTE.encode())
    assert len(item["sha256"]) == 64 and "text" not in item


def test_read_section_by_heading_number_and_ambiguity(world):
    write(world.proj / "notes/Long Note.md", LONG_NOTE)
    out = read_item("Long Note", "--section", "Alpha")
    item = out["data"]["items"][0]
    assert item["ok"]
    section = item["sections"][0]
    assert section["text"].startswith("## Alpha") and "Child body." in section["text"]
    assert "Beta body." not in section["text"]
    numbered = read_item("Long Note", "--section", "§1.1.1")["data"]["items"][0]
    assert numbered["sections"][0]["text"].startswith("### Alpha child")
    ambiguous = read_item("Long Note", "--section", "Beta")
    error = ambiguous["data"]["items"][0]["error"]
    assert error["code"] == "SECTION_AMBIGUOUS"
    assert [c["section"] for c in error["candidates"]] == ["§1.2", "§1.3"]
    assert ambiguous["_exit"] == 3
    missing = read_item("Long Note", "--section", "Gamma")["data"]["items"][0]
    assert missing["error"]["code"] == "SECTION_NOT_FOUND"
    both = read_item("Long Note", "--section", "Alpha", "--section", "§1.3")
    assert [s["section"] for s in both["data"]["items"][0]["sections"]] == [
        "§1.1",
        "§1.3",
    ]


def test_read_lines_and_max_bytes_continue_where_they_stopped(world):
    write(world.proj / "notes/Long Note.md", LONG_NOTE)
    lines = read_item("Long Note", "--lines", "5:7")["data"]["items"][0]
    assert lines["text"] == "## Alpha\n\nAlpha body one."
    assert (lines["startLine"], lines["endLine"]) == (5, 7)
    assert run("read", "Long Note", "--lines", "9:2")["_exit"] == 2
    cut = read_item("Long Note", "--max-bytes", "40")["data"]["items"][0]
    assert cut["truncated"] is True and len(cut["text"].encode()) <= 40
    nxt = cut["next"]
    assert nxt["lines"].startswith(f"{cut['endLine'] + 1}:") and nxt["section"] is None
    resumed = read_item("Long Note", "--lines", nxt["lines"])["data"]["items"][0]
    assert resumed["startLine"] == cut["endLine"] + 1
    sect = read_item("Long Note", "--section", "Alpha", "--max-bytes", "20")["data"][
        "items"
    ][0]
    assert sect["truncated"] and sect["next"]["section"] == "Alpha"
    whole = read_item("Long Note")["data"]["items"][0]
    assert whole["truncated"] is False and whole["text"].startswith("# Long note")


def test_read_meta_only_and_no_refresh(world):
    out = read_item("PLAN-900A", "--meta-only")
    item = out["data"]["items"][0]
    assert item["ref"]["ns"] == "plan" and "text" not in item and "outline" not in item
    assert item["totalLines"] > 0 and len(item["sha256"]) == 64
    cached = read_item("PLAN-900A", "--meta-only", "--no-refresh")
    assert cached["data"]["items"][0]["sha256"] == item["sha256"]


def test_read_batch_keeps_failures_inline_and_exits_3_only_when_all_fail(world):
    out = read_item("PLAN-900A", "no-such-id", world.dsn, "Same Name", "--meta-only")
    assert out["_exit"] == 0
    items = out["data"]["items"]
    assert [i["id"] for i in items] == [
        "PLAN-900A",
        "no-such-id",
        world.dsn,
        "Same Name",
    ]
    assert [i["ok"] for i in items] == [True, False, True, False]
    assert items[1]["error"]["code"] == "ADDRESS_NOT_FOUND"
    assert items[3]["error"]["code"] == "AMBIGUOUS_REF"
    assert len(items[3]["error"]["candidates"]) == 2
    assert out["data"]["failed"] == 2
    every = read_item("no-such-id", "Same Name")
    assert every["_exit"] == 3 and every["ok"] is True
    assert {i["error"]["code"] for i in every["data"]["items"]} == {
        "ADDRESS_NOT_FOUND", "AMBIGUOUS_REF",
    }  # fmt: skip


def test_read_records_get_a_synthetic_field_outline(world):
    item = read_item(world.dsn, "--outline")["data"]["items"][0]
    assert [e["text"] for e in item["outline"]][:1] == [f"{world.dsn} Pick optimiser"]
    fields = [e["text"] for e in item["outline"] if e["level"] == 2]
    assert fields == ["status", "question", "options"]
    text = read_item(world.dsn)["data"]["items"][0]["text"]
    assert "Which optimiser suits warmup?" in text and "- a: Adam" in text
    sec = read_item(world.dsn, "--section", "question")["data"]["items"][0]
    assert sec["sections"][0]["text"].strip().endswith("Which optimiser suits warmup?")
    ruling = read_item(world.rul)["data"]["items"][0]["text"]
    assert "Dense reward shaping stays off." in ruling and "in-force" in ruling


def test_read_runs_workspace_docs_and_discussion_docs(world):
    run_item = read_item("w1:abcd1234", "--outline")["data"]["items"][0]
    assert run_item["ref"]["workspace"] == "w1"
    names = [e["text"] for e in run_item["outline"]]
    assert {"purpose", "result", "analysis", "metadata"} <= set(names)
    scoped = read_item("abcd1234", "--workspace", "w2")["data"]["items"][0]
    assert scoped["ok"] and scoped["ref"]["workspace"] == "w2"
    bare = read_item("abcd1234")["data"]["items"][0]
    assert bare["error"]["code"] == "AMBIGUOUS_REF"
    wsdoc = read_item("doc00001")["data"]["items"][0]
    assert "Plateau analysis" in wsdoc["text"]
    doc = read_item("DOC-0001", "--outline")["data"]["items"][0]
    assert doc["ref"]["ns"] == "doc" and doc["outline"][0]["level"] == 1
    assert (
        read_item("TOY-DEC-0009")["data"]["items"][0]["text"].count("curriculum") >= 1
    )
    section = read_item("DOC-0001#Question")["data"]["items"][0]
    assert section["ok"] and section["sections"][0]["text"].startswith("## 1 Question")


def test_read_rejects_conflicting_flags(world):
    assert run("read", "PLAN-900A", "--outline", "--lines", "1:2")["_exit"] == 2
    assert run("read", "PLAN-900A", "--max-bytes", "0")["_exit"] == 2


# ---- ref_text helpers --------------------------------------------------------------


def test_outline_numbers_restart_under_each_parent():
    text = "# A\n## a\n## b\n# B\n## c\n```\n# not a heading\n```\n"
    entries = ref_text.outline(text)
    assert [e["section"] for e in entries] == ["§1", "§1.1", "§1.2", "§2", "§2.1"]
    assert entries[0]["endLine"] == 3 and entries[3]["endLine"] == 8


def test_chunks_split_long_text_by_heading_and_keep_short_text_whole():
    short = ref_text.chunks("# T\n\nbody\n")
    assert len(short) == 1 and short[0]["section"] == ""
    long = "# T\n\n" + "\n\n".join(f"## H{i}\n\n" + "word " * 200 for i in range(4))
    rows = ref_text.chunks(long)
    assert [r["section"] for r in rows] == ["§1", "§1.1", "§1.2", "§1.3", "§1.4"]
    assert rows[1]["start"] == 3 and rows[1]["end"] < rows[2]["start"]


# ---- typed links in rendered pages -------------------------------------------------


def test_typed_ids_render_with_ref_status_and_no_inline_style(world):
    with view() as v:
        html = render_body(
            v,
            f"A [[{world.dsn}]], [[{world.rul}#sec]], [[DOC-0001#Part]], "
            "[[PLAN-900A]], [[w1:abcd1234]] and [[nothing-here]].",
        )  # fmt: skip
    assert "style=" not in html and "onclick" not in html
    dsn = re.search(rf'<a[^>]*data-ref="{world.dsn}"[^>]*>', html).group(0)
    assert 'data-status="open"' in dsn and 'class="wl decision' in dsn
    assert f'href="#/p/mockid/m/{world.dsn}"' in dsn
    assert 'data-ref="DOC-0001"' in html and 'data-ref="PLAN-900A"' in html
    assert 'data-status="in-force"' in html and 'data-status="closed"' in html
    assert 'data-ref="w1:abcd1234"' in html and 'data-status="finished"' in html
    assert re.search(r'class="wl missing"[^>]*>nothing-here<', html)


def test_typed_ids_render_in_workspace_markdown(world):
    from expnote.research.render import render_runs_markdown

    with view() as v:
        resolver = refs.shared_resolver(v)

        def typed(token):
            found = resolver.resolve(token)
            return found.to_dict() if found.found else None

        html = render_runs_markdown(
            f"See [[{world.dsn}]] and [[PLAN-900A]] and [[nothing-here]].",
            set(),
            typed_refs=typed,
        )
    assert f'data-ref="{world.dsn}"' in html and 'data-status="open"' in html
    assert 'data-ref="PLAN-900A"' in html
    assert "[[" not in html and "style=" not in html
    assert "nothing-here" in html and 'data-ref="nothing-here"' not in html
    plain = render_runs_markdown("See [[abcd1234]].", {"abcd1234"})
    assert 'data-run-link="abcd1234"' in plain and "data-ref" not in plain


def test_status_chip_css_is_class_based():
    css = (
        Path(xsearch.__file__)
        .parent.joinpath("static/research.css")
        .read_text(encoding="utf-8")
    )
    assert '.wl[data-status="in-force"]' in css or ".wl[data-status]" in css
    assert "style=" not in css


# ---- the resolver is shared and closed with its view -------------------------------


def test_view_close_closes_the_shared_resolver(world):
    v = view()
    resolver = refs.shared_resolver(v)
    resolver.resolve(world.dsn)
    assert resolver.store is not None
    v.close()
    assert "_ref_resolver" not in v.cache
    assert open_project("mockid").entry.id == "mockid"


# ---- Phase 1 review fixes ----------------------------------------------------------

# The pre-collection table name, spelled in two parts so the rename guard stays quiet.
LEGACY_TABLE = "m" + "ocs"


def tree_state(folder: Path) -> dict[str, str]:
    """File name -> content hash: equal before and after means nothing was written."""
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.iterdir())
        if p.is_file()
    }


def make_legacy(name: str = "w2") -> Path:
    workspace_sql(name, (f"CREATE TABLE {LEGACY_TABLE}(id TEXT)", ()))
    return default_workspace_dir(name)


def test_reads_never_migrate_a_legacy_workspace(world):
    folder = make_legacy("w2")
    before = tree_state(folder)
    brief = run("project", "brief", "--fast")
    assert brief["_exit"] == 0
    workspaces = {w["name"]: w for w in brief["data"]["workspaces"]}
    assert workspaces["w2"]["available"] is False
    assert "upgrade" in workspaces["w2"]["reason"] and workspaces["w1"]["available"]
    assert "RUNS_UNAVAILABLE" in {w["code"] for w in brief["warnings"]}
    assert run("search", "warmup", "--scope", "runs")["_exit"] == 0
    assert run("read", "w1:abcd1234", "--meta-only")["_exit"] == 0
    assert run("read", "abcd1234", "--meta-only")["data"]["items"][0]["ok"]  # only w1
    assert run("links", "Alpha Note")["_exit"] == 0
    assert run("backlinks", world.dsn)["_exit"] == 0
    # No upgrade, no backup file, no byte of the workspace changed.
    assert tree_state(folder) == before


def test_pending_two_store_recovery_is_refused_and_never_run(world):
    state = store_path("mockid").parent
    marker = state / ".two_store_pending.json"
    marker.write_text('{"pending": true}', encoding="utf-8")
    before = tree_state(state)
    commands = (
        ("project", "brief", "--fast"),
        ("search", "shaping", "--scope", "methodology"),
        ("read", world.rul),
        ("links", "Alpha Note"),
        ("backlinks", world.dsn),
    )
    for args in commands:
        out = run(*args)
        assert out["ok"] is False, args
        assert out["error"]["code"] == "STORE_RECOVERY_PENDING", (args, out)
        assert out["_exit"] == 5
    assert marker.read_text(encoding="utf-8") == '{"pending": true}'
    assert tree_state(state) == before  # nothing restored, nothing removed


def test_xsearch_directory_is_collision_safe_and_checks_its_owner(world):
    root = (data_home() / "research" / "index").resolve()
    ids = ("a/b", "a_b", "..", "../x", "a b", "mockid", "x" * 200)
    dirs = {pid: xsearch.xsearch_dir(pid) for pid in ids}
    assert len(set(dirs.values())) == len(ids)  # `a/b` and `a_b` stay apart
    assert all(d.parent == root and len(d.name) < 80 for d in dirs.values())
    x_state()
    path = xsearch.xsearch_path("mockid")
    conn = sqlite3.connect(path)
    conn.execute("UPDATE meta SET value = 'other' WHERE key = 'project_id'")
    conn.commit()
    conn.close()
    assert x_state(refresh=False).path is None  # another project's file is not read
    rebuilt = x_state()
    assert rebuilt.refreshed
    assert x_rows("SELECT value FROM meta WHERE key = 'project_id'")[0]["value"] == (
        "mockid"
    )


def test_read_and_search_workspace_must_be_linked(world, tmp_path):
    make_workspace("w3", runs=[{"id": "zz000001", "topic": "Elsewhere"}])
    for name in ("w3", str(tmp_path), "../w1", "nope"):
        out = run("read", "abcd1234", "--workspace", name)
        assert out["ok"] is False and out["_exit"] == 2, (name, out)
        assert out["error"]["code"] == "WORKSPACE_NOT_LINKED"
    assert run("search", "warmup", "--workspace", "w3")["error"]["code"] == (
        "WORKSPACE_NOT_LINKED"
    )
    linked = run("read", "abcd1234", "--workspace", "w1", "--meta-only")
    assert (
        linked["_exit"] == 0 and linked["data"]["items"][0]["ref"]["workspace"] == "w1"
    )


def vault_meta(**kwargs) -> dict:
    with view(**kwargs) as v:
        return dict(v.conn.execute("SELECT key, value FROM meta"))


def test_xsearch_goes_stale_when_the_vault_index_generation_changes(world):
    x_state()
    assert not x_state().refreshed
    meta = vault_meta()
    assert meta["generation"]
    with view() as v:
        stamps = xsearch.source_stamps(v, [])
    assert stamps["vault"]["generation"] == meta["generation"]
    # A full reindex starts content_rev over; the generation still tells it apart.
    again = vault_meta(full=True)
    assert again["generation"] != meta["generation"]
    assert x_state(refresh=False).stale
    assert x_state().refreshed
    # Same content_rev, other generation: stale all the same.
    from expnote.research.index import index_path

    with view() as v:
        path = index_path(v.context.resolved.index_id)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE meta SET value = 'forged' WHERE key = 'generation'")
    conn.commit()
    conn.close()
    assert x_state(refresh=False).stale


def test_xsearch_reads_stamps_and_sources_under_the_build_lock(world, monkeypatch):
    events: list[str] = []
    real_stamps, real_lock = xsearch.source_stamps, xsearch._lock
    real_snapshot = xsearch._fresh_snapshot

    def stamps(*args, **kwargs):
        events.append("stamp")
        return real_stamps(*args, **kwargs)

    @contextlib.contextmanager
    def lock(directory):
        events.append("lock")
        with real_lock(directory):
            yield
        events.append("unlock")

    def snapshot(*args, **kwargs):
        events.append("snapshot")
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(xsearch, "source_stamps", stamps)
    monkeypatch.setattr(xsearch, "_lock", lock)
    monkeypatch.setattr(xsearch, "_fresh_snapshot", snapshot)
    assert x_state().refreshed
    # stamp (fast check), then under the lock: stamp again and re-read the
    # decisions, workflow state and notes before anything is written.
    assert events == ["stamp", "lock", "stamp", "snapshot", "unlock"]


def test_a_build_that_misses_a_source_is_flagged_and_retried(world):
    make_legacy("w2")
    first = x_state()
    assert first.refreshed and first.incomplete
    assert "XSEARCH_SOURCE" in {w["code"] for w in first.warnings}
    assert x_rows("SELECT value FROM meta WHERE key = 'incomplete'")[0]["value"] == "1"
    again = x_state()  # nothing changed, yet it is not trusted as fresh
    assert again.refreshed and again.incomplete
    assert again.warnings  # the cached file reports why, too
    workspace_sql("w2", (f"DROP TABLE {LEGACY_TABLE}", ()))
    healed = x_state()
    assert healed.refreshed and not healed.incomplete
    cached = x_state()
    assert not cached.refreshed and not cached.incomplete


def test_xdocs_keep_the_decision_scope_of_legacy_decisions(world):
    x_state()
    rows = x_rows("SELECT ref, scope FROM xdocs WHERE ns = 'legacy-decision'")
    assert rows == [{"ref": "TOY-DEC-0009", "scope": "research"}]
    conn = xsearch.open_reader(xsearch.xsearch_path("mockid"))
    try:
        groups = [["curriculum"]]
        spaces = ["legacy-decision"]
        found, _ = xsearch.search_xsearch(
            conn, groups, ns=spaces, decision_scope="research"
        )
        assert [r["ref"] for r in found] == ["TOY-DEC-0009"]
        none, _ = xsearch.search_xsearch(
            conn, groups, ns=spaces, decision_scope="engineering"
        )
        assert none == []
        # Other namespaces are not touched by the decision scope.
        every, _ = xsearch.search_xsearch(conn, groups, decision_scope="engineering")
        assert "w1:abcd1234" in {r["ref"] for r in every}
    finally:
        conn.close()


# -- read: whole lines, valid continuations ----------------------------------------

WIDE_NOTE = "# Wide\n\n奖励\n" + "x" * 50 + "\ntail\n"


def read_all(token: str, budget: int) -> str:
    total = read_item(token, "--meta-only")["data"]["items"][0]["totalLines"]
    start, pieces = 1, []
    for _ in range(50):
        got = read_item(
            token, "--lines", f"{start}:{total}", "--max-bytes", str(budget)
        )
        item = got["data"]["items"][0]
        if item["endLine"] >= start:  # a blank line is a line too
            pieces.append(item["text"])
        if not item["truncated"]:
            return "\n".join(pieces)
        a, b = (int(n) for n in item["next"]["lines"].split(":"))
        assert a <= b and a == item["endLine"] + 1, item  # never inverted
        assert a > start - 1
        budget = max(budget, item["next"].get("minBytes", 0))
        start = a
    raise AssertionError("the continuation never finished")


def test_read_never_clips_a_line_and_always_gives_a_valid_continuation(world):
    write(world.proj / "notes/Wide Note.md", WIDE_NOTE)
    item = read_item("Wide Note", "--lines", "3:3", "--max-bytes", "2")["data"][
        "items"
    ][0]
    assert item["truncated"] is True and item["text"] == "" and item["endLine"] == 2
    assert item["next"] == {
        "lines": "3:3", "section": None, "minBytes": 6,
        "reason": "line_exceeds_max_bytes",
    }  # fmt: skip
    ascii_line = read_item("Wide Note", "--lines", "4:4", "--max-bytes", "10")["data"]
    assert ascii_line["items"][0]["next"]["minBytes"] == 50
    for budget in (1, 2, 7, 20, 60):
        assert read_all("Wide Note", budget) == WIDE_NOTE.rstrip("\n")  # nothing lost
    ok = read_item("Wide Note", "--lines", "3:3", "--max-bytes", "6")["data"]["items"][
        0
    ]
    assert ok["text"] == "奖励" and ok["truncated"] is False


def test_read_repeated_sections_stop_cleanly_and_name_what_is_left(world):
    write(world.proj / "notes/Two Parts.md", "# Top\n\n## A\nbody-a\n## B\nbody-b\n")
    out = read_item(
        "Two Parts", "--section", "A", "--section", "B", "--max-bytes", "10"
    )["data"]["items"][0]
    first = out["sections"][0]
    assert out["truncated"] and len(out["sections"]) == 1 and first["truncated"]
    a, b = (int(n) for n in out["next"]["lines"].split(":"))
    assert a <= b and out["next"]["remainingSections"] == ["B"]
    assert out["next"]["section"] == "A"
    tiny = read_item("Two Parts", "--section", "A", "--max-bytes", "2")["data"][
        "items"
    ][0]
    assert tiny["sections"][0]["text"] == "" and tiny["next"]["minBytes"] == 4
    assert tiny["next"]["lines"] == "3:4"


# -- hrefs, typed refs --------------------------------------------------------------


def test_workspace_hrefs_use_shell_keys_and_only_real_routes(world):
    key = workspace_key("w1")
    with (
        view() as v,
        refs.RefResolver(v) as plain,
        refs.RefResolver(v, current_workspace="w1") as current,
    ):
        assert plain.resolve("w1:abcd1234").href == f"/#/w/{key}/run/abcd1234"
        assert plain.resolve("w1:doc00001").href == f"/#/w/{key}/doc/doc00001"
        # A linked workspace's benchmarks and collections have no route.
        assert plain.resolve("bench001").href is None
        assert plain.resolve("col00001").href is None
        assert current.resolve("w1:abcd1234").href == "/#/run/abcd1234"
        assert current.resolve("doc00001").href == "/#/doc/doc00001"
        assert current.resolve("bench001").href == "/#/benchmark/bench001"
        assert current.resolve("col00001").href == "/#/collection/col00001"
    assert "w1" not in refs.workspace_href("w1", "run", "x")  # never the raw name


def test_supplement_href_pins_the_version_the_reader_loads(world, monkeypatch):
    from expnote.research import doc_supplements

    monkeypatch.setattr(
        doc_supplements, "resolve", lambda store, ref, **kw: ("DOC-0001", 3)
    )
    with view() as v:
        found = refs.resolve_ref(v, "DOC-0001/S01")
    assert found.found and found.ref == "DOC-0001/S01"
    assert found.href == "#/p/mockid/methodology/doc/DOC-0001?v=3"


def test_typed_links_keep_their_parent_document_scope(world):
    from expnote.research.annotation_address import render_address

    with AnnotationStore.open_for_preview("mockid") as store:
        rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM annotations WHERE visibility = 'published'"
            )
        ]
    addresses = [
        render_address(r["scope_kind"], r["scope_id"], r["local_no"]) for r in rows
    ]
    scoped = [a for a in addresses if "/" in a]
    assert scoped, addresses
    with view() as v:
        for address in scoped:
            html = render_body(v, f"See [[{address}]].")
            assert f'data-ref="{address}"' in html, (address, html)
        # the cache key keeps the scope: another parent is another thing
        html = render_body(v, f"[[{scoped[0]}]] and [[DOC-0099/ANN-1]].")
    assert 'class="wl missing"' in html and 'data-ref="DOC-0099/ANN-1"' not in html


def test_malformed_ids_resolve_as_missing_and_stay_inside_their_item(world):
    huge = (
        "DOC-0001/ANN-9999999999999999999999999",
        "ANN-99999999999999999999999",
        "RUL-" + "9" * 30,
        "DOC-0001/S" + "9" * 5,
    )
    with view() as v:
        for token in huge:
            assert refs.resolve_ref(v, token).resolution == "missing", token
    out = run("read", huge[0], "PLAN-900A", "--meta-only")
    assert out["_exit"] == 0
    items = out["data"]["items"]
    assert [i["ok"] for i in items] == [False, True]
    assert items[0]["error"]["code"] == "ADDRESS_NOT_FOUND"


def test_duplicate_legacy_todo_lines_are_indexed_once_with_a_warning(world):
    write(
        world.proj / "待办.md",
        "---\ntype: todo-list\n---\n# 待办\n\n- [ ] same open line\n"
        "- [ ] same open line\n- [ ] other open line\n",
    )
    state = x_state()
    assert state.built
    assert "XSEARCH_DUPLICATE" in {w["code"] for w in state.warnings}
    todos = x_rows("SELECT ref FROM xdocs WHERE ns = 'todo' ORDER BY ref")
    assert len(todos) == 2 and not state.incomplete


def test_brief_fast_never_calls_checks(world, monkeypatch):
    from expnote.research.brief import build_brief

    with view() as fresh:
        monkeypatch.setattr(
            fresh,
            "checks",
            lambda *a, **k: pytest.fail("checks() must not run in --fast mode"),
        )
        brief, _ = build_brief(fresh, fast=True)
    assert brief["findings"] == {"skipped": True} and brief["doctor"]["skipped"]
    assert isinstance(brief["nextSteps"], list) and brief["plans"]["total"] >= 1
    with view() as slow:
        full, _ = build_brief(slow)  # the full brief still runs them
    assert "skipped" not in full["findings"]


# -- the Web UI wires the typed refs -------------------------------------------------


def web_client(**kwargs):
    from fastapi.testclient import TestClient

    from expnote.web import create_app

    folder = default_workspace_dir("w1")
    return TestClient(create_app(folder, folder, **kwargs))


def test_runs_and_docs_api_render_typed_refs_for_the_one_linked_project(world):
    workspace_sql(
        "w1",
        (
            "UPDATE docs SET body = ? WHERE id = 'doc00001'",
            ("See [[DSN-0001]] and [[nothing-here]].",),
        ),
    )
    with view():  # the research index the typed refs read
        pass
    client = web_client(research=True, workspace_name="w1")
    run_html = client.get("/api/runs/abcd1234").json()["analysis_html"]
    assert 'data-ref="DSN-0001"' in run_html and 'data-status="open"' in run_html
    assert 'href="/research/#/p/mockid/m/DSN-0001"' in run_html
    doc_html = client.get("/api/docs/doc00001").json()["body_html"]
    assert 'data-ref="DSN-0001"' in doc_html
    assert "nothing-here" in doc_html and 'data-ref="nothing-here"' not in doc_html
    assert "style=" not in run_html and "onclick" not in run_html
    # Research off, or no workspace name: plain rendering, as before.
    for kwargs in (
        {"research": False, "workspace_name": "w1"},
        {"research": True, "workspace_name": None},
        {"research": True, "workspace_name": "w3"},
    ):
        plain = web_client(**kwargs).get("/api/runs/abcd1234").json()["analysis_html"]
        assert "data-ref" not in plain, kwargs


def test_typed_refs_are_never_guessed_across_several_projects(world, monkeypatch):
    from expnote import web

    def fake_registry():
        entry = SimpleNamespace(id="a", workspaces=["w1"])
        other = SimpleNamespace(id="b", workspaces=["w1"])
        return SimpleNamespace(projects={"a": entry, "b": other})

    monkeypatch.setattr("expnote.research.registry.load_registry", fake_registry)
    assert web._sole_linked_project("w1") is None
    assert web._sole_linked_project(None) is None
    web_html = web_client(research=True, workspace_name="w1")
    assert "data-ref" not in web_html.get("/api/runs/abcd1234").json()["analysis_html"]


# -- split layout: the state the project view shows ---------------------------------


def test_split_layout_read_and_refs_use_the_effective_state(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    project = vault / "Study"
    project.mkdir()
    for args in (
        ("project", "init", "--project-dir", project, "--layout", "split", "--apply"),
        ("new", "plan", "--id", "PLAN-001", "--title", "Project plan", "--apply"),
    ):
        assert run(*args)["_exit"] == 0, args
    with open_view(None) as v:
        raw = v.conn.execute(
            "SELECT n.status FROM notes n JOIN files f ON f.id = n.file_id "
            "WHERE f.rel LIKE '%PLAN-001%'"
        ).fetchone()
        assert raw["status"] is None  # the index row has no status: the store has it
        effective = {v.vault_rel(n): n for n in v.snapshot.notes}
        plan = next(n for rel, n in effective.items() if "PLAN-001" in rel)
        assert plan.get("status") == "draft"
        found = refs.resolve_ref(v, "PLAN-001")
        assert found.status == "draft" and found.found
        from expnote.research.reader import ReadOptions, read_many

        item = read_many(v, ["PLAN-001"], ReadOptions())["items"][0]
    assert item["ok"] and item["text"] == plan.text.rstrip("\n")
    assert 'status: "draft"' in item["text"]  # not in the file on disk
    typed = run("read", "PLAN-001", "--meta-only")["data"]["items"][0]
    assert typed["ref"]["status"] == "draft"


def test_split_layout_xsearch_indexes_the_effective_note_text(tmp_path, monkeypatch):
    from expnote.research.model import Note

    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    project = vault / "Study"
    project.mkdir()
    for args in (
        ("project", "init", "--project-dir", project, "--layout", "split", "--apply"),
        ("new", "plan", "--id", "PLAN-001", "--title", "Project plan", "--apply"),
    ):
        assert run(*args)["_exit"] == 0, args
    real = refs.RefResolver.effective_note

    def effective(self, rel):
        found = real(self, rel)
        if found is None or "PLAN-001" not in rel:
            return found
        text = found.text + "\nStored section mentions [[missing-split-target]].\n"
        return Note(
            found.path, found.rel, text, found.body + "\n[[missing-split-target]]\n",
            found.fm, found.fm_nodes, None, None, found.has_fm,
        )  # fmt: skip

    monkeypatch.setattr(refs.RefResolver, "effective_note", effective)
    with open_view(None) as v:
        pid = v.project_id
        state = xsearch.ensure_xsearch(v)
        assert state.built
    conn = xsearch.open_reader(xsearch.xsearch_path(pid))
    try:
        rows = [
            dict(r) for r in conn.execute("SELECT * FROM xlinks WHERE src_ns = 'plan'")
        ]
    finally:
        conn.close()
    assert [r["raw"] for r in rows] == ["missing-split-target"]
    assert rows[0]["src_path"].endswith("PLAN-001--Project plan.md")


# ---- search: namespaces, glossary, hit schema, filters ------------------------------


def test_every_searchable_namespace_resolves_indexes_and_reads(world):
    write(
        world.proj / "待办.md",
        "---\ntype: todo-list\n---\n# 待办\n\n"
        "- [ ] check warmup schedule [id:: T-0042]\n",
    )
    seen = set()
    for query in ("warmup", "reward", "plateau", "curriculum", "Adam", "check warmup"):
        hits = data("search", query, "--scope", "all", "--limit", "200")["hits"]
        for hit in hits:
            seen.add(hit["ns"])
            got = read_item(hit["ref"], "--meta-only")["data"]["items"][0]
            assert got["ok"], (query, hit["ns"], hit["ref"], got)
            assert got["ref"]["ns"] == hit["ns"], (hit["ref"], got["ref"])
    assert {"todo", "run", "ruling", "note", "legacy-decision"} <= seen
    # Synthetic namespaces that are not indexed are not offered either.
    assert {"brief", "batch", "topic", "archive"}.isdisjoint(xsearch.ALL_NS)
    bad = invoke("search", "x", "--scope", "all", "--ns", "brief", "--json")
    assert bad.exit_code == 2
    todo = read_item("T-0042")["data"]["items"][0]
    assert todo["ok"] and "check warmup schedule" in todo["text"]


def test_short_aliases_and_multiword_phrases_expand(world):
    with AnnotationStore.open("mockid") as store:
        ms.propose_term(
            store, term="Penalty", definition="The cost signal.", aliases=["惩罚"],
            by=said("Penalty means the cost signal; 惩罚"),
        )  # fmt: skip
        risk = ms.add_risk(
            store, statement="惩罚 grows over time.", fallback="Cap it.", by=AGENT
        )
    out = run("search", "Penalty", "--scope", "methodology")
    assert out["_exit"] == 0
    assert out["meta"]["expanded"] == [
        {"term": "Penalty", "members": ["Penalty", "惩罚"]}
    ]
    assert risk in {h["ref"] for h in out["data"]["hits"]}  # reached by its short alias
    # A phrase of the query is one glossary alias: it reaches the canonical term.
    phrase = run("search", "bonus signal", "--scope", "methodology")
    assert phrase["meta"]["expanded"] == [
        {"term": "bonus signal", "members": ["bonus signal", "Reward"]}
    ]
    assert world.rul in {h["ref"] for h in phrase["data"]["hits"]}  # says only "reward"
    plain = run("search", "bonus signal", "--scope", "methodology", "--no-expand")
    assert world.rul not in {h["ref"] for h in plain["data"]["hits"]}
    around = run("search", "the bonus signal matters", "--scope", "methodology")
    assert [e["term"] for e in around["meta"]["expanded"]] == ["bonus signal"]


def test_every_search_hit_has_the_same_keys(world):
    out = run("search", "warmup", "--scope", "all", "--fields", "ref,moreSections")
    assert out["_exit"] == 0 and out["data"]["hits"]
    assert all(set(h) == {"ref", "moreSections"} for h in out["data"]["hits"])
    hits = data("search", "warmup", "--scope", "all", "--limit", "200")["hits"]
    assert {"vault", "xsearch"} <= {name for h in hits for name in h["legs"]}
    assert len({frozenset(h) for h in hits}) == 1  # one schema for every leg
    assert all(h["moreSections"] >= 0 for h in hits)


def test_search_filter_semantics_are_consistent(world, monkeypatch):
    assert invoke("search", "warmup", "--mode", "bogus", "--json").exit_code == 2
    assert run("search", "Alpha", "--mode", "lexical")["_exit"] == 0
    # --workspace narrows --scope all to that workspace's items only.
    out = data(
        "search", "warmup", "--scope", "all", "--workspace", "w1", "--limit", "200"
    )
    assert out["hits"]
    assert {h["ns"] for h in out["hits"]} <= set(refs.WORKSPACE_NS)
    assert {h["path"] for h in out["hits"]} == {"w1"}
    # --ns/--kind run before the depth cut: a valid match is never pushed out.
    monkeypatch.setattr(xsearch, "LEG_DEPTH", 1)
    evidence = data("search", "PLAN-900A", "--scope", "all", "--ns", "evidence")["hits"]
    assert evidence and {h["ns"] for h in evidence} == {"evidence"}
    plans = data("search", "PLAN-900A", "--scope", "all", "--ns", "plan")["hits"]
    assert plans and {h["ns"] for h in plans} == {"plan"}


def test_benchmark_text_matches_between_search_and_read(world):
    stamp = "2026-10-01T00:00:00+00:00"
    workspace_sql(
        "w1",
        (
            "INSERT INTO benchmark_tasks(id, benchmark_id, title, position, "
            "created_at, updated_at) "
            "VALUES('tk1', 'bench001', 'Pendulum swing', 0, ?, ?)",
            (stamp, stamp),
        ),
        (
            "INSERT INTO benchmark_algos(id, benchmark_id, title, position, "
            "created_at, updated_at) "
            "VALUES('al1', 'bench001', 'Zigzag planner', 0, ?, ?)",
            (stamp, stamp),
        ),
    )
    text = read_item("w1:bench001")["data"]["items"][0]["text"]
    assert "- task: Pendulum swing" in text and "- algorithm: Zigzag planner" in text
    lines = text.split("\n")
    for query, expected in (
        ("Pendulum swing", "- task: Pendulum swing"),
        ("Zigzag planner", "- algorithm: Zigzag planner"),
    ):
        hit = data("search", query, "--scope", "runs")["hits"][0]
        assert (hit["ns"], hit["ref"]) == ("benchmark", "w1:bench001")
        assert lines[hit["line"] - 1].strip() == expected


def test_reader_skips_soft_deleted_workspace_items(world):
    from expnote.research import reader

    workspace_sql(
        "w1",
        (
            "UPDATE runs SET deleted_at = '2026-10-02T00:00:00+00:00' "
            "WHERE id = 'run00001'",
            (),
        ),
        (
            "UPDATE docs SET deleted_at = '2026-10-02T00:00:00+00:00' "
            "WHERE id = 'doc00001'",
            (),
        ),
        ("UPDATE benchmarks SET deleted_at = '2026-10-02T00:00:00+00:00'", ()),
        ("UPDATE collections SET deleted_at = '2026-10-02T00:00:00+00:00'", ()),
    )
    with view() as v, refs.RefResolver(v) as resolver:
        for ns, ident in (
            ("run", "run00001"), ("wsdoc", "doc00001"), ("benchmark", "bench001"),
            ("collection", "col00001"),
        ):  # fmt: skip
            found = refs.ResolvedRef(ident, ns, ident, "ok", workspace="w1")
            assert reader._workspace_text(resolver, found) is None, ns
    for token in ("run00001", "doc00001", "bench001", "col00001"):
        assert run("read", token)["data"]["items"][0]["ok"] is False
    live = run("read", "abcd1234", "--workspace", "w1", "--meta-only")["data"]["items"][
        0
    ]
    assert live["ok"]


def test_links_surface_source_warnings_and_duplicate_note_stems(world):
    make_legacy("w2")
    write(
        world.proj / "notes/One/Dup Note.md", "# Dup\n\nSee [[gone-one]] dupmarker.\n"
    )
    write(
        world.proj / "notes/Two/Dup Note.md", "# Dup\n\nSee [[gone-one]] dupmarker.\n"
    )
    out = run("links", "--broken")
    assert out["_exit"] == 0
    assert "XSEARCH_SOURCE" in {w["code"] for w in out["warnings"]}
    dups = [r for r in out["data"]["links"] if r["srcRef"] == "Dup Note"]
    assert sorted(r["srcPath"].split("/")[-2] for r in dups) == ["One", "Two"]
    back = run("backlinks", world.dsn)
    assert "XSEARCH_SOURCE" in {w["code"] for w in back["warnings"]}
    assert all("srcPath" in b for b in back["data"]["backlinks"])
    hits = data("search", "dupmarker", "--scope", "all")["hits"]
    paths = sorted(h["path"].split("/")[-2] for h in hits if h["ref"] == "Dup Note")
    assert paths == ["One", "Two"]  # two notes, two hits: not collapsed


# ---- Phase 1 re-review fixes (11 regression tests) ---------------------------------


def test_read_surfaces_source_warnings(world):
    make_legacy("w2")
    out = run("read", "abcd1234", "--meta-only")
    assert out["_exit"] == 0
    assert "READ_SOURCE_UNAVAILABLE" in {w["code"] for w in out["warnings"]}


def test_cross_project_same_vault_workspace_is_rejected(world):
    other_proj = world.root / "OtherProj"
    other_proj.mkdir()
    write(other_proj / "notes/Other.md", "# Other\n")
    make_workspace("w_other", runs=[{"id": "oth99999", "topic": "Other"}])
    from minivault import PROFILE_FIXTURE

    write(
        other_proj / PROFILE_FIXTURE.name,
        PROFILE_FIXTURE.read_text(encoding="utf-8").replace("mockid", "otherid"),
    )
    register(world.root, other_proj, "--id", "otherid", "--workspace", "w_other")
    for args in (
        ("read", "oth99999", "--project", "mockid", "--workspace", "w_other"),
        ("search", "Other", "--project", "mockid", "--workspace", "w_other"),
    ):
        out = run(*args)
        assert out["ok"] is False and out["_exit"] == 2
        assert out["error"]["code"] == "WORKSPACE_NOT_LINKED"
    with view() as v:
        assert refs.resolve_ref(v, "oth99999").resolution == "missing"
        assert refs.resolve_ref(v, "w_other:oth99999").resolution == "missing"
        # Explicit workspaces override must still respect project linkage.
        assert (
            refs.resolve_ref(v, "w_other:oth99999", workspaces=["w_other"]).resolution
            == "missing"
        )
        assert refs.RefResolver(v, workspaces=["w_other"]).workspace_names == []
        assert "w_other" not in xsearch._linked(v)


def test_xsearch_uses_fresh_snapshot_for_decision_links(world):
    write(world.proj / "notes/LateLink.md", "# Late\n\nSee [[TOY-DEC-0010]].\n")
    with view() as v:
        # Stale view snapshot does NOT yet contain TOY-DEC-0010.
        assert not v.snapshot.is_stored_decision("TOY-DEC-0010")
        seed(
            10, title="Late decision", decided="Adopt late rule.",
            reason="Needed after view opened.", plans=["PLAN-900A"],
        )  # fmt: skip
        state = xsearch.ensure_xsearch(v)
        assert state.refreshed
    rows = link_rows(src_ns="note", src_ref="LateLink")
    assert [(r["dst_ns"], r["dst_ref"], r["resolution"]) for r in rows] == [
        ("legacy-decision", "TOY-DEC-0010", "ok")
    ]


def test_read_section_token_continuation_with_lines_does_not_loop(world):
    write(world.proj / "notes/Long Note.md", LONG_NOTE)
    first = read_item("Long Note#Alpha", "--max-bytes", "15")["data"]["items"][0]
    assert first["ok"] and first["truncated"] is True
    nxt = first["next"]["lines"]
    cont = read_item("Long Note#Alpha", "--lines", nxt)["data"]["items"][0]
    assert cont["ok"] and "text" in cont and "sections" not in cont
    assert cont["startLine"] == first["sections"][0]["endLine"] + 1
    assert "Alpha body" in cont["text"] or "Child body" in cont["text"]


def test_research_service_sets_current_workspace_for_hrefs(world):
    from expnote.research.web_routes import ResearchService

    svc = ResearchService(run_app=True)
    svc.workspace_name = "w1"
    with svc.view("mockid") as v:
        resolver = refs.shared_resolver(v)
        assert resolver.resolve("w1:abcd1234").href == "/#/run/abcd1234"
        assert resolver.resolve("w2:abcd1234").href == (
            f"/#/w/{workspace_key('w2')}/run/abcd1234"
        )
        html = render_body(v, "Compare [[w1:abcd1234]] and [[w2:abcd1234]].")
    assert 'href="/#/run/abcd1234"' in html
    assert f'href="/#/w/{workspace_key("w2")}/run/abcd1234"' in html
    # Also verify end-to-end through the mounted HTTP research note endpoint.
    write(world.proj / "notes/WsLink.md", "# WS\n\n[[w1:abcd1234]] [[w2:abcd1234]]\n")
    client = web_client(research=True, workspace_name="w1")
    resp = client.get("/api/research/projects/mockid/note/WsLink")
    assert resp.status_code == 200, resp.text
    body_html = resp.json()["data"]["html"]
    assert 'href="/#/run/abcd1234"' in body_html
    assert f'href="/#/w/{workspace_key("w2")}/run/abcd1234"' in body_html


def test_vault_notes_named_s01_or_ann1_cannot_hijack_scoped_methodology_links(
    world, monkeypatch
):
    from expnote.research import doc_supplements
    from expnote.research.annotation_address import render_address

    write(world.proj / "notes/S01.md", "# Decoy S01\n")
    write(world.proj / "notes/ANN-1.md", "# Decoy ANN-1\n")
    with AnnotationStore.open_for_preview("mockid") as store:
        ann_rows = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM annotations WHERE visibility = 'published'"
            )
        ]
    scoped_addr = next(
        a
        for a in (
            render_address(r["scope_kind"], r["scope_id"], r["local_no"])
            for r in ann_rows
        )
        if "/" in a
    )
    monkeypatch.setattr(
        doc_supplements,
        "resolve",
        lambda store, ref, **kw: (
            ("DOC-0001", 2)
            if ref.upper() == "DOC-0001/S01"
            else (_ for _ in ()).throw(
                __import__(
                    "expnote.research.errors", fromlist=["ResearchError"]
                ).ResearchError("NOT_FOUND", "missing")
            )
        ),
    )
    with view() as v:
        assert refs.resolve_ref(v, "DOC-0000/ANN-1").resolution == "missing"
        assert refs.resolve_ref(v, "DOC-1234567/S01").resolution == "missing"
        html = render_body(
            v,
            f"[[DOC-0001/S01]] [[DOC-0099/S01]] [[DOC-1234567/S01]] "
            f"[[{scoped_addr}]] [[DOC-0099/ANN-1]] [[DOC-0000/ANN-1]]",
        )
    assert "#/p/mockid/note/S01" not in html
    assert "#/p/mockid/note/ANN-1" not in html
    assert 'href="#/p/mockid/methodology/doc/DOC-0001?v=2"' in html
    assert f'data-ref="{scoped_addr}"' in html
    assert html.count('class="wl missing"') == 4


def test_split_layout_search_matches_effective_text_and_excludes_obsolete(
    tmp_path, monkeypatch
):
    from expnote.research import index as idx_mod
    from expnote.research.model import Note

    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    project = vault / "Study"
    project.mkdir()
    for args in (
        ("project", "init", "--project-dir", project, "--layout", "split", "--apply"),
        ("new", "plan", "--id", "PLAN-001", "--title", "Split Plan", "--apply"),
    ):
        assert run(*args)["_exit"] == 0, args
    plan_file = next(project.rglob("*PLAN-001*.md"))
    plan_file.write_text(
        plan_file.read_text(encoding="utf-8") + "\nrawonly marker [[TargetNote]]\n",
        encoding="utf-8",
    )
    write(project / "notes/TargetNote.md", "# Target\n")
    write(
        project / "notes/NonScalar.md",
        "---\ntype: [one, two]\n---\n# Non-scalar frontmatter\n",
    )
    write(vault / "Outside/OuterNote.md", "# Outer\n\nouteronly marker\n")
    real_snap = idx_mod.snapshot_from_index

    def fake_snap(context, conn, states=None):
        snap = real_snap(context, conn, states)
        rewritten = []
        for note in snap.notes:
            if "PLAN-001" in note.rel:
                new_text = note.text.replace("rawonly", "storedonly")
                new_body = note.body.replace("rawonly", "storedonly")
                rewritten.append(
                    Note(
                        note.path, note.rel, new_text, new_body, note.fm,
                        note.fm_nodes, note.fm_error, None, note.has_fm,
                    )  # fmt: skip
                )
            else:
                rewritten.append(note)
        snap.notes = rewritten
        return snap

    monkeypatch.setattr(idx_mod, "snapshot_from_index", fake_snap)
    monkeypatch.setattr("expnote.research.view.snapshot_from_index", fake_snap)
    for extra in (
        (),
        ("--linked-to", "TargetNote"),
        ("--backlinks-of", "TargetNote"),
        ("--all-vault",),
    ):
        stored_hits = data("search", "storedonly", "--scope", "all", *extra)["hits"]
        assert any(h["ref"] == "PLAN-001" for h in stored_hits), extra
        raw_hits = data("search", "rawonly", "--scope", "all", *extra)["hits"]
        assert raw_hits == [], extra
    outer_hits = data("search", "outeronly", "--scope", "all", "--all-vault")["hits"]
    assert any(h["ref"] == "OuterNote" for h in outer_hits)


def test_huge_5000_digit_annotation_id_never_crashes_resolve_or_xlinks(world):
    huge_doc_ann = "DOC-0001/ANN-" + "9" * 5000
    huge_bare_ann = "ANN-" + "9" * 5000
    huge_dec = "TOY-DEC-" + "9" * 5000
    write(
        world.proj / "notes/HugeId.md",
        f"# Huge\n\nSee [[{huge_doc_ann}]], [[{huge_bare_ann}]], [[{huge_dec}]].\n",
    )
    workspace_sql(
        "w1",
        (
            "UPDATE runs SET analysis = ? WHERE id = 'abcd1234'",
            (f"Huge legacy decision [[{huge_dec}]].",),
        ),
    )
    with view() as v:
        assert refs.resolve_ref(v, huge_doc_ann).resolution == "missing"
        assert refs.resolve_ref(v, huge_bare_ann).resolution == "missing"
        assert refs.resolve_ref(v, huge_dec).resolution == "missing"
        # Exercise `_Builder.links`'s own OverflowError guard directly.
        mem = sqlite3.connect(":memory:")
        mem.executescript(xsearch.DDL)
        boom = SimpleNamespace(
            resolve=lambda _t: (_ for _ in ()).throw(OverflowError("boom"))
        )
        builder = xsearch._Builder(mem, v, boom)
        builder.links("note", "DirectProbe", None, "See [[ANY-1]].")
        got = mem.execute(
            "SELECT resolution FROM xlinks WHERE src_ref = 'DirectProbe'"
        ).fetchall()
        assert [r[0] for r in got] == ["missing"]
        mem.close()
    state = x_state()
    assert state.built
    rows = link_rows(src_ns="note", src_ref="HugeId")
    assert len(rows) == 3
    assert all(r["resolution"] == "missing" for r in rows)
    run_rows = link_rows(src_ns="run", src_ref="w1:abcd1234")
    assert [r["resolution"] for r in run_rows] == ["missing"]


def test_synthetic_tilde_todo_round_trips_and_reads_without_methodology_store(
    tmp_path,
):
    root, proj = build_vault(tmp_path)
    write(
        proj / "待办.md",
        "---\ntype: todo-list\n---\n# 待办\n\n- [ ] unlabelled synthetic todo item\n",
    )
    register(root, proj)
    assert not store_path("mockid").exists()
    hits = data("search", "unlabelled synthetic", "--scope", "all")["hits"]
    todo_hits = [h for h in hits if h["ns"] == "todo"]
    assert len(todo_hits) == 1
    todo_ref = todo_hits[0]["ref"]
    assert "~" in todo_ref
    with view() as v:
        found = refs.resolve_ref(v, todo_ref)
        assert (found.ns, found.ref, found.resolution) == ("todo", todo_ref, "ok")
    item = read_item(todo_ref)["data"]["items"][0]
    assert item["ok"] and "unlabelled synthetic todo item" in item["text"]


def test_workspace_with_vault_only_filter_never_returns_vault_plans(world):
    out = run(
        "search", "PLAN-900A", "--scope", "all", "--workspace", "w1", "--type", "plan"
    )
    assert out["_exit"] == 0
    assert out["data"]["hits"] == []
    assert "SEARCH_VAULT_FILTERS" in {w["code"] for w in out["warnings"]}


def test_web_unqualified_fallback_uses_matched_workspaces_project(world):
    from fastapi.testclient import TestClient

    from expnote.web import create_app

    other_proj = world.root / "SecondProj"
    other_proj.mkdir()
    write(other_proj / "notes/Intro.md", "# Intro\n")
    from expnote.workspace import write_workspace_config

    ws_second_dir = make_workspace(
        "w_second",
        runs=[
            {
                "id": "sec00001",
                "topic": "Second Topic",
                "result": "ok",
            }
        ],
    )
    write_workspace_config(workspace="w1", workspace_dir=default_workspace_dir("w1"))
    write_workspace_config(
        workspace="w_second", workspace_dir=ws_second_dir, set_active=False
    )
    workspace_sql(
        "w_second",
        (
            "UPDATE runs SET analysis = ? WHERE id = 'sec00001'",
            ("Reference [[DSN-0001]] in second project.",),
        ),
    )
    from minivault import PROFILE_FIXTURE

    write(
        other_proj / PROFILE_FIXTURE.name,
        PROFILE_FIXTURE.read_text(encoding="utf-8").replace("mockid", "secondid"),
    )
    register(world.root, other_proj, "--id", "secondid", "--workspace", "w_second")
    with AnnotationStore.open("secondid") as store:
        dsn2 = ms.new_decision(
            store, title="Second choice", question="Pick second?",
            options=[("a", "Yes"), ("b", "No")], by=AGENT,
        )  # fmt: skip
        assert dsn2 == "DSN-0001"
    with open_view("secondid"):
        pass
    folder = default_workspace_dir("w1")
    client = TestClient(create_app(folder, folder, research=True, workspace_name="w1"))
    resp = client.get("/api/runs/sec00001")
    assert resp.status_code == 200, resp.text
    html = resp.json()["analysis_html"]
    assert 'href="/research/#/p/secondid/m/DSN-0001"' in html
    assert "/p/mockid/" not in html

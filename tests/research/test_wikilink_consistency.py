"""`[[...]]` links, embeds and bare record ids across the backend and the web.

One resolver answers for the rendered page and for the stored links of a Runs
doc; `![[target]]` embeds a text target; a bare record id is a link. The world
is the invented one of `test_xsearch_brief_read_links`.
"""

from __future__ import annotations

import json
import re

from minivault import write
from test_xsearch_brief_read_links import (  # noqa: F401 - fixtures and helpers
    render_body,
    view,
    web_client,
    workspace_sql,
    world,
    x_rows,
    x_state,
)
from typer.testing import CliRunner

from expnote.cli import app as cli_app

runner = CliRunner()

EMBED_SOURCE = """---
type: theory
---
# Embed Source

Lead paragraph with **bold** and a [[PLAN-900A]] link.

## Part One

First part text.

## Part Two

Second part text <script>alert(1)</script>.
"""


def _doc_update(body: str, doc_id: str = "doc00001") -> None:
    result = runner.invoke(
        cli_app,
        ["doc", "update", doc_id, "--workspace", "w1", "--body", body, "--json"],
    )
    assert result.exit_code == 0, result.output


def _doc_add(doc_id: str, title: str, body: str) -> None:
    result = runner.invoke(
        cli_app,
        ["doc", "add", "--workspace", "w1", "--doc-id", doc_id,
         "--collection-id", "default", "--title", title, "--body", body],
    )  # fmt: skip
    assert result.exit_code == 0, result.output


def _client(**kwargs):
    with view():  # the research index the page's references are read from
        pass
    return web_client(research=True, workspace_name="w1", **kwargs)


def _by_raw(links):
    return {link["raw"]: link for link in links}


# ---- 1. the stored links of a Runs doc and the rendered page agree -----------------

BODY_LINKS = (
    "Plan [[PLAN-900A]], decision [[DSN-0001]], doc [[DOC-0001]], "
    "run [[w2:abcd1234]], local [[abcd1234]], gone [[nothing-here]]."
)


def test_api_doc_links_resolve_like_the_rendered_page(world):  # noqa: F811
    _doc_update(BODY_LINKS)
    client = _client()
    data = client.get("/api/docs/doc00001").json()
    links = _by_raw(data["links"])
    plan = links["PLAN-900A"]
    assert plan["resolution"] == "ok"
    assert (plan["target_kind"], plan["target_id"]) == ("plan", "PLAN-900A")
    assert plan["href"] == "/research/#/p/mockid/plan/PLAN-900A"
    assert links["DSN-0001"]["target_kind"] == "decision"
    assert links["DOC-0001"]["target_kind"] == "doc"
    assert links["abcd1234"]["target_kind"] == "run"  # this workspace's own
    assert links["nothing-here"]["resolution"] == "missing"
    # the page and the links card never disagree on what is a link
    html = data["body_html"]
    for raw, link in links.items():
        linked = link["resolution"] in ("ok", "title")
        assert (f'data-ref="{link["target_id"]}"' in html) == linked, raw


def test_the_edit_response_links_resolve_like_its_html(world):  # noqa: F811
    import hashlib

    from fastapi.testclient import TestClient

    from expnote.web import create_app
    from expnote.workspace import default_workspace_dir

    _doc_update("Old.")
    with view():
        pass
    folder = default_workspace_dir("w1")
    client = TestClient(
        create_app(folder, folder, research=True, workspace_name="w1"),
        base_url="http://127.0.0.1:8812",
    )
    token = re.search(
        r'<meta name="expnote-token" content="([^"]+)">', client.get("/").text
    ).group(1)
    current = client.get("/api/docs/doc00001").json()["body"]
    put = client.put(
        "/api/research/workspaces/current/documents/runs_doc/doc00001/body",
        headers={"X-Expnote-Token": token},
        json={
            "body": "Plan [[PLAN-900A]] and [[nothing-here]].",
            "expectedSha256": hashlib.sha256(current.encode()).hexdigest(),
        },
    )
    assert put.status_code == 200, put.text
    data = put.json()["data"]
    links = _by_raw(data["links"])
    assert (links["PLAN-900A"]["resolution"], links["PLAN-900A"]["target_kind"]) == (
        "ok",
        "plan",
    )
    assert links["nothing-here"]["resolution"] == "missing"
    assert 'data-ref="PLAN-900A"' in data["html"]


def test_runs_doc_links_without_a_project_stay_local(world):  # noqa: F811
    _doc_update("Plan [[PLAN-900A]] and run [[abcd1234]].")
    with view():
        pass
    client = web_client(research=False, workspace_name="w1")
    links = _by_raw(client.get("/api/docs/doc00001").json()["links"])
    assert links["PLAN-900A"]["resolution"] == "missing"
    assert links["abcd1234"]["resolution"] == "ok"


def test_doc_links_command_resolves_project_records(world):  # noqa: F811
    _doc_update(BODY_LINKS)
    with view():  # the research index the references are read from
        pass
    result = runner.invoke(
        cli_app, ["doc", "links", "doc00001", "--workspace", "w1", "--json"]
    )
    assert result.exit_code == 0, result.output
    links = _by_raw(json.loads(result.output)["links"])
    assert (links["PLAN-900A"]["target_kind"], links["PLAN-900A"]["resolution"]) == (
        "plan",
        "ok",
    )
    assert links["nothing-here"]["resolution"] == "missing"
    text = runner.invoke(cli_app, ["doc", "links", "doc00001", "--workspace", "w1"])
    assert "plan PLAN-900A (ok)" in text.output


def test_backlinks_list_the_runs_doc_and_follow_its_edits(world):  # noqa: F811
    _doc_update("Plan [[PLAN-900A]].")
    sources = {
        r["srcRef"] for r in x_state_backlinks("PLAN-900A") if r["srcNs"] == "wsdoc"
    }
    assert sources == {"w1:doc00001"}
    _doc_update("No plan any more.")
    assert not [r for r in x_state_backlinks("PLAN-900A") if r["srcNs"] == "wsdoc"]


def x_state_backlinks(ident: str):
    result = runner.invoke(
        cli_app, ["backlinks", ident, "--project", "mockid", "--json"]
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["data"]["backlinks"]


# ---- 2. `![[target]]` embeds ---------------------------------------------------------


def _note(world, name: str, text: str) -> None:  # noqa: F811
    write(world.proj / f"notes/{name}.md", text)


def test_a_note_embed_shows_its_body_in_a_marked_block(world):  # noqa: F811
    _note(world, "Embed Source", EMBED_SOURCE)
    with view() as v:
        html = render_body(v, "Before\n\n![[Embed Source]]\n\nAfter")
    assert html.count('class="embed-note"') == 1
    block = html[html.index('class="embed-note"') :]
    assert re.search(
        r'class="embed-source"[^>]*href="#/p/mockid/note/Embed%20Source"', block
    )
    assert "<strong>bold</strong>" in block and 'data-ref="PLAN-900A"' in block
    assert "type: theory" not in html  # no frontmatter
    assert "&lt;script&gt;" in html and "<script" not in html
    assert "style=" not in html and "onclick" not in html
    assert "<p>Before</p>" in html and "<p>After</p>" in html


def test_a_document_body_embeds_and_links_bare_ids_too(world):  # noqa: F811
    from expnote.research.render import render_discussion

    _note(world, "Embed Source", EMBED_SOURCE)
    with view() as v:
        text = "![[Embed Source#Part One]]\n\nSee PLAN-900A."
        html = render_discussion(text, v, None)
    assert html.count('class="embed-note"') == 1 and "First part text" in html
    assert 'data-ref="PLAN-900A"' in html
    # the page's own blocks are numbered; the embedded text is not one of them
    assert '<p data-block-idx="0"' in html and "<p>First part text.</p>" in html


def test_an_embed_of_a_section_shows_only_that_section(world):  # noqa: F811
    _note(world, "Embed Source", EMBED_SOURCE)
    with view() as v:
        html = render_body(v, "![[Embed Source#Part Two]]")
        whole_html = render_body(v, "![[Embed Source#Part One|label]]")
        sectioned = render_body(v, "![[Embed Source#No Such Part]]")
    assert "Second part text" in html and "First part text" not in html
    assert "Lead paragraph" not in html
    assert "First part text" in whole_html and "Second part" not in whole_html
    # an unknown section is not guessed: the normal link chip stays
    assert 'class="embed-note"' not in sectioned and "Embed Source" in sectioned


def test_an_embed_falls_back_to_the_link_chip(world):  # noqa: F811
    _note(world, "Embed Source", EMBED_SOURCE)
    with view() as v:
        run = render_body(v, "![[w1:abcd1234]]")
        missing = render_body(v, "![[nothing-here]]")
        ambiguous = render_body(v, "![[Same Name]]")
        inline = render_body(v, "Text ![[Embed Source]] more text")
        decision = render_body(v, f"![[{world.dsn}]]")
    for html in (run, missing, ambiguous, inline, decision):
        assert 'class="embed-note"' not in html
        assert "[[" not in html
    assert 'data-ref="w1:abcd1234"' in run
    assert "wl missing" in missing
    assert "Same Name" in ambiguous
    assert "Text " in inline and "more text" in inline
    assert "Lead paragraph" not in inline
    assert f'data-ref="{world.dsn}"' in decision


def test_an_embed_is_one_level_deep_and_cycle_safe(world):  # noqa: F811
    _note(world, "Embed Source", EMBED_SOURCE)
    _note(world, "Outer", "# Outer\n\nOuter text.\n\n![[Embed Source]]\n")
    _note(world, "Loop", "# Loop\n\nLoop text.\n\n![[Loop]]\n")
    with view() as v:
        nested = render_body(v, "![[Outer]]")
        loop = render_body(v, "![[Loop]]")
    assert nested.count('class="embed-note"') == 1
    assert "Outer text." in nested and "Lead paragraph" not in nested
    assert 'class="wl note' in nested  # the inner embed is a plain link
    assert loop.count('class="embed-note"') == 1 and "Loop text." in loop


def test_a_long_embed_is_cut_with_a_continue_link(world):  # noqa: F811
    lines = "\n\n".join(f"Paragraph number {n} " + "word " * 30 for n in range(60))
    _note(world, "Long Source", f"# Long Source\n\n{lines}\n")
    with view() as v:
        html = render_body(v, "![[Long Source]]")
    assert 'data-truncated="true"' in html
    assert re.search(
        r'class="embed-more"[^>]*href="#/p/mockid/note/Long%20Source"', html
    )
    assert "Paragraph number 0 " in html and "Paragraph number 59 " not in html


def test_a_research_doc_embeds_into_a_note_and_a_runs_doc(world):  # noqa: F811
    with view() as v:
        html = render_body(v, "![[DOC-0001]]")
    assert 'class="embed-note"' in html and "Why a?" in html
    _doc_update("Quoted:\n\n![[DOC-0001#1 Question]]\n\nEnd.")
    client = _client()
    body = client.get("/api/docs/doc00001").json()["body_html"]
    assert body.count('class="embed-note"') == 1 and "Why a?" in body
    assert "!<" not in body and "[[" not in body


def test_a_runs_doc_embeds_another_runs_doc(world):  # noqa: F811
    _doc_add(
        "doc00002",
        "Embedded two",
        "# Embedded two\n\n## Setup\n\nSetup **text**.\n\n## Other\n\nOther text.\n",
    )
    _doc_update(
        "Intro\n\n![[doc00002#Setup]]\n\nInline ![[doc00002]] and ![[abcd1234]]."
    )
    client = _client()
    html = client.get("/api/docs/doc00001").json()["body_html"]
    assert html.count('class="embed-note"') == 1
    assert "Setup <strong>text</strong>." in html and "Other text." not in html
    assert 'href="/#/doc/doc00002"' in html  # the source link
    # a mid-sentence embed and a run embed are the ordinary link chips, no `!`
    assert 'data-ref="abcd1234"' in html and "!<a" not in html and ">!" not in html


def test_runs_doc_embeds_skip_the_projectless_research_layer(world):  # noqa: F811
    _doc_update("![[DOC-0001]]\n\n![[PLAN-900A]]")
    with view():
        pass
    client = web_client(research=False, workspace_name="w1")
    html = client.get("/api/docs/doc00001").json()["body_html"]
    assert 'class="embed-note"' not in html and "Why a?" not in html


# ---- 3. a run link is a typed link like every other ---------------------------------


def test_run_links_in_a_runs_doc_are_typed_and_keep_the_run_hook(world):  # noqa: F811
    _doc_update("Run [[abcd1234]], labelled [[abcd1234|the run]], bare abcd1234 end")
    client = _client()
    html = client.get("/api/docs/doc00001").json()["body_html"]
    anchors = re.findall(r"<a [^>]*data-run-link[^>]*>[^<]*</a>", html)
    assert len(anchors) == 3, html
    for anchor in anchors:
        assert 'class="wl typed run"' in anchor
        assert 'data-ref="abcd1234"' in anchor and 'data-status="finished"' in anchor
        assert 'href="/#/run/abcd1234"' in anchor
    assert ">the run</a>" in html
    assert 'href="#/run/' not in html  # the legacy untyped shape is gone


# ---- 4. a bare record id is a link ---------------------------------------------------


def test_bare_record_ids_link_in_a_note_body(world):  # noqa: F811
    with view() as v:
        html = render_body(
            v,
            f"See {world.dsn}, {world.rul} and PLAN-900A; also DOC-0001. "
            "Unknown DSN-9999 stays. `DSN-0001` code, [DSN-0001](https://x.test/) "
            "label, xDSN-0001, DSN-0001x, DSN-00012, https://x.test/DSN-0001 and "
            "$DSN-0001$ math.",
        )
    for ident in (world.dsn, world.rul, "PLAN-900A", "DOC-0001"):
        assert f'data-ref="{ident}"' in html, ident
    assert html.count('data-ref="DSN-0001"') == 1  # only the first, plain sentence
    assert "DSN-9999" in html and 'data-ref="DSN-9999"' not in html
    assert "<code>DSN-0001</code>" in html
    assert re.search(r'<a href="https://x.test/"[^>]*>DSN-0001</a>', html)
    assert "xDSN-0001" in html and "DSN-0001x" in html and "DSN-00012" in html
    assert 'href="https://x.test/DSN-0001"' not in html
    assert "$DSN-0001$" in html or 'class="math' in html


def test_a_bare_id_that_is_ambiguous_stays_plain_text(world):  # noqa: F811
    for name in ("w1", "w2"):  # the id exists in both linked workspaces
        workspace_sql(
            name,
            (
                "INSERT INTO runs(id, topic_id, result, status, started_at, "
                "updated_at) SELECT 'RUN-7', id, '', 'finished', "
                "'2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00' "
                "FROM topics LIMIT 1",
                (),
            ),
        )
    with view() as v:
        html = render_body(v, "See RUN-7 and [[RUN-7]].")
    assert "See RUN-7 and" in html and 'data-ref="RUN-7"' not in html


def test_bare_record_ids_link_in_a_runs_doc_and_are_mentions(world):  # noqa: F811
    _doc_update(f"Decision {world.dsn} and PLAN-900A, not DSN-9999 or `PLAN-900A`.")
    client = _client()
    html = client.get("/api/docs/doc00001").json()["body_html"]
    assert f'data-ref="{world.dsn}"' in html and 'data-ref="PLAN-900A"' in html
    assert "DSN-9999" in html and 'data-ref="DSN-9999"' not in html
    assert "<code>PLAN-900A</code>" in html
    # what the page links, `expnote backlinks` lists
    for ident in (world.dsn, "PLAN-900A"):
        rows = [r for r in x_state_backlinks(ident) if r["srcNs"] == "wsdoc"]
        assert [(r["srcRef"], r["kind"]) for r in rows] == [("w1:doc00001", "bare")]
    assert x_rows("SELECT 1 FROM xlinks WHERE raw = 'DSN-9999'") == []


def test_bare_mentions_in_notes_and_documents_are_recorded(world):  # noqa: F811
    _note(
        world,
        "Bare Note",
        f"# Bare\n\nWe follow {world.dsn} and PLAN-900A, not RSK-9999.\n",
    )
    x_state()
    rows = x_rows(
        "SELECT dst_ns, dst_ref, kind, rel, resolution FROM xlinks "
        "WHERE src_ns = 'note' AND src_ref = 'Bare Note' ORDER BY dst_ref"
    )
    assert [(r["dst_ref"], r["kind"], r["rel"], r["resolution"]) for r in rows] == [
        (world.dsn, "bare", "mentions", "ok"),
        ("PLAN-900A", "bare", "mentions", "ok"),
    ]
    sources = [r["srcRef"] for r in x_state_backlinks("PLAN-900A")]
    assert "Bare Note" in sources
    rel = runner.invoke(
        cli_app,
        ["backlinks", "PLAN-900A", "--project", "mockid", "--rel", "mentions"]
        + ["--json"],
    )
    assert "Bare Note" in rel.output


def test_bare_id_scanning_ignores_code_links_and_frontmatter(world):  # noqa: F811
    _note(
        world,
        "Shielded",
        "---\nplan: PLAN-900A\n---\n# Shielded\n\n`PLAN-900A` and [[PLAN-900A]] and "
        "[x](PLAN-900A) and https://h.test/PLAN-900A\n\n```\nPLAN-900A\n```\n",
    )
    x_state()
    rows = x_rows(
        "SELECT kind FROM xlinks WHERE src_ns = 'note' AND src_ref = 'Shielded' "
        "AND kind = 'bare'"
    )
    assert rows == []


def test_bare_id_shape_and_the_places_it_is_never_read():
    from expnote.research.extract import extract_bare_ids

    text = (
        "See DSN-0001, PLAN-900A and RES-PLAN-001; `DSN-0002` [[DSN-0003]] "
        "[x](DSN-0004) <DSN-0005> https://h.test/DSN-0006 xDSN-0007 DSN-0008x "
        "DSN-9.md $DSN-0010$ end.\n```\nDSN-0011\n```\nlast TOY-DEC-0009 (DSN-0012)"
    )
    assert extract_bare_ids(text) == [
        ("DSN-0001", 1),
        ("PLAN-900A", 1),
        ("RES-PLAN-001", 1),
        ("TOY-DEC-0009", 5),
        ("DSN-0012", 5),
    ]
    assert extract_bare_ids("DSN-0001 and DSN-0002", 9) == [("DSN-0002", 1)]

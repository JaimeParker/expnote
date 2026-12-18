"""The one app shell: `/` and `/research/` share it; Runs modules are served from it.

These replace the old assertions on the inline page source: the contracts below are
about what the routes send and what the static modules may contain.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import app_shell
from expnote.web import create_app

runner = CliRunner()
STATIC = Path(__file__).parents[1] / "expnote/research/static"
RUNS = STATIC / "runs"
CSP = "default-src 'self'; img-src 'self' data:"


def _workspace(tmp_path: Path, *extra: str) -> Path:
    state = tmp_path / ".expnote"
    steps = [
        ["init", "--workspace-dir", str(state)],
        [
            "collection",
            "add",
            "--workspace-dir",
            str(state),
            "--collection-id",
            "baseline",
            "--title",
            "Baseline",
        ],
        [
            "topic",
            "add",
            "CalQL",
            "--workspace-dir",
            str(state),
            "--collection-id",
            "baseline",
        ],
        [
            "run",
            "add",
            "--workspace-dir",
            str(state),
            "--collection-id",
            "baseline",
            "--topic",
            "CalQL",
            "--run-id",
            "run-a",
            "--purpose",
            "Train",
            "--result",
            "ok",
            "--analysis",
            "## Finding\n\nInline $x^2$ math.",
        ],
        [
            "doc",
            "add",
            "--workspace-dir",
            str(state),
            "--collection-id",
            "baseline",
            "--doc-id",
            "doc-a",
            "--title",
            "Doc A",
            "--body",
            "# Heading\n\ntext",
        ],
    ]
    for step in steps:
        result = runner.invoke(cli_app, step)
        assert result.exit_code == 0, (step, result.output)
    return state


@pytest.fixture
def client(tmp_path):
    state = _workspace(tmp_path)
    return TestClient(create_app(tmp_path, state_dir=state, research=False))


# ---- one shell ----------------------------------------------------------------


def test_root_serves_the_shell_with_strict_csp_and_a_token(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-security-policy"] == CSP
    assert response.headers["cache-control"] == "no-store"
    page = response.text
    assert re.search(r'<meta name="expnote-token" content="[\w-]{20,}">', page)
    assert not re.search(r"<script(?![^>]*\bsrc=)", page)
    assert " style=" not in page and "onclick=" not in page
    assert '<script type="module" src="/research/research.js">' in page


def test_the_shell_carries_the_bootstrap_flags(client):
    page = client.get("/").text
    meta = re.search(r'<meta name="expnote-bootstrap" content="([^"]*)">', page)
    boot = json.loads(html.unescape(meta.group(1)))
    assert boot["hasWorkspace"] is True and boot["hasResearch"] is False
    assert boot["entryContext"] == "root"
    assert client.get("/api/app/bootstrap").json() == {**boot, "entryContext": "root"}


def test_bootstrap_lists_the_current_workspace_only_without_links(client):
    boot = client.get("/api/app/bootstrap").json()
    assert boot["defaultWorkspace"] == "current"
    assert [w["key"] for w in boot["linkedWorkspaces"]] == ["current"]
    assert boot["linkedWorkspaces"][0]["readonly"] is False


def test_workspace_keys_are_short_stable_hashes_not_paths():
    key = app_shell.workspace_key("lab-a")
    assert key == app_shell.workspace_key("lab-a") != app_shell.workspace_key("lab-b")
    assert re.fullmatch(r"w[0-9a-f]{10}", key)
    assert (
        app_shell.valid_key(None)
        and app_shell.valid_key("current")
        and app_shell.valid_key(key)
    )
    assert not app_shell.valid_key("../etc") and not app_shell.valid_key("/tmp/x")


def test_an_unknown_workspace_key_is_never_resolved(client):
    assert client.get("/api/runs/run-a?ws=w0000000000").status_code == 404
    assert client.get("/api/runs/run-a?ws=../../etc").status_code == 404
    assert client.get("/api/docs/doc-a?ws=%2Ftmp").status_code == 404
    assert client.get("/api/runs/run-a?ws=current").status_code == 200


def test_a_linked_workspace_run_resolves_read_only(tmp_path, monkeypatch):
    state = _workspace(tmp_path)
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_state = other_root / ".expnote"
    for step in (
        ["init", "--workspace-dir", str(other_state)],
        [
            "collection",
            "add",
            "--workspace-dir",
            str(other_state),
            "--collection-id",
            "m2",
            "--title",
            "M2",
        ],
        [
            "topic",
            "add",
            "T2",
            "--workspace-dir",
            str(other_state),
            "--collection-id",
            "m2",
        ],
        [
            "run",
            "add",
            "--workspace-dir",
            str(other_state),
            "--collection-id",
            "m2",
            "--topic",
            "T2",
            "--run-id",
            "far-run",
            "--purpose",
            "Elsewhere",
            "--result",
            "ok",
        ],
    ):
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
            root=other_state,
            workspace_dir=other_state,
            obsidian_root=None,
            name=workspace,
        ),
    )
    client = TestClient(create_app(tmp_path, state_dir=state, research=False))
    # The explicit key reads the other workspace and says it is read-only.
    explicit = client.get(f"/api/runs/far-run?ws={key}").json()
    assert explicit["id"] == "far-run" and explicit["readonly"] is True
    assert explicit["workspace_key"] == key
    # Without `ws`: the current workspace first, then the linked ones.
    fallback = client.get("/api/runs/far-run").json()
    assert fallback["workspace_key"] == key and fallback["readonly"] is True
    # The current workspace's own records carry no marker.
    here = client.get("/api/runs/run-a").json()
    assert "readonly" not in here and "workspace_key" not in here
    assert client.get("/api/runs/nowhere").status_code == 404
    # Edits are only ever made in the current workspace.
    patched = client.patch(
        "/api/runs/far-run", json={"result": "x", "expected_updated_at": "z"}
    )
    assert patched.status_code == 404


# ---- Runs modules ------------------------------------------------------------------


def test_runs_modules_are_served_under_the_shell_csp(client):
    for name in (
        "index.js",
        "api.js",
        "layout.js",
        "run-page.js",
        "doc-page.js",
        "benchmark-page.js",
        "charts.js",
        "runs.css",
    ):
        response = client.get(f"/research/runs/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-security-policy"] == CSP, name
        kind = "css" if name.endswith(".css") else "javascript"
        assert kind in response.headers["content-type"], name
    assert client.get("/research/runs/nope.js").status_code == 404
    assert client.get("/research/runs/../research.html").status_code == 404


def test_runs_stylesheet_lives_in_its_layer_and_never_touches_the_page_root():
    css = (RUNS / "runs.css").read_text(encoding="utf-8")
    assert css.lstrip().startswith("/*") and "@layer runs {" in css
    assert not re.search(r"(?m)^\s*(:root|html|body)\b", css)
    inside = css[css.index("@layer runs {") :]
    selectors = re.findall(r"(?m)^\s{2}([^\s@/}][^{]*)\{", inside)
    assert selectors, "no rules found"
    for selector in selectors:
        for part in selector.split(","):
            assert part.strip().startswith((".runs-view", ".runs-modal-backdrop")), part


def test_runs_element_rules_never_reach_rendered_markdown():
    """Rendered Markdown (.prose) keeps research.css's measure and heading sizes.

    Element-level Runs rules (headings, markdown p/pre, code) are page chrome only. A
    bare `.runs-view h2 { margin: ... }` resets margin-inline, pulling prose headings
    out of the centred reading column, and it sits in a later layer than prose rules.
    """
    css = (RUNS / "runs.css").read_text(encoding="utf-8")
    inside = css[css.index("@layer runs {") :]
    tags = "h[1-6]|p|ul|ol|li|blockquote|pre|code"
    element = re.compile(rf"\.runs-view (?:\.markdown )?({tags})\b(?![-\w.\[])")
    found = set()
    for selector in re.findall(r"(?m)^\s{2}([^\s@/}][^{]*)\{", inside):
        for part in (p.strip() for p in selector.split(",")):
            match = element.match(part)
            if match:
                found.add(match.group(1))
                # :where() keeps the scoping from raising specificity over chrome rules
                # such as `.runs-view .nav-item code`.
                assert part.endswith(":where(:not(.prose *))"), part
    assert {"h2", "h3", "code"} <= found
    assert not re.search(rf"\.runs-view (?:\.markdown )?({tags})\s*\{{", inside)


def test_runs_modules_hold_no_inline_code_or_external_urls():
    assert sorted(p.name for p in RUNS.glob("*.js"))
    for path in [*RUNS.glob("*.js"), RUNS / "runs.css"]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org)", text), path.name
        assert "unpkg" not in text and "googleapis" not in text, path.name
        if path.suffix == ".js":
            assert 'setAttribute("style"' not in text and "style:" not in text, (
                path.name
            )
            assert not re.search(r"<[a-z][^>]* style=", text), path.name
            assert "onclick=" not in text and "onsubmit=" not in text, path.name


def test_runs_pages_are_built_on_the_shared_page_classes():
    page = (RUNS / "page.js").read_text(encoding="utf-8")
    assert "extends PageView" in page
    assert "extends RunsPage" in (RUNS / "run-page.js").read_text(encoding="utf-8")
    doc = (RUNS / "doc-page.js").read_text(encoding="utf-8")
    assert "withEditing(AnnotatableDocPage)" in doc
    editable = (STATIC / "editable-doc-page.js").read_text(encoding="utf-8")
    assert "withEditing = (Base) =>" in editable
    assert "EditableDocPage = withEditing(DocumentReaderPage)" in editable
    reader = (STATIC / "doc-page.js").read_text(encoding="utf-8")
    assert "export class DocumentReaderPage extends PageView" in reader
    assert "export const DocPage = DocumentReaderPage" in reader


def test_runs_table_contracts_live_in_the_layout_module():
    layout = (RUNS / "layout.js").read_text(encoding="utf-8")
    # Column widths come from the shared table component, not col classes.
    assert (
        "<colgroup" not in layout
        and "col-" not in layout
        and "table-wrap" not in layout
    )
    for table in ("topic-runs", "doc-runs", "docs", "benchmarks"):
        assert f'data-table="{table}"' in layout
    for kind in ("id", "fit", "text"):
        assert f'"{kind}"' in layout  # the data-col hints
    assert "enhanceTables" in layout and 'layout: "fill"' in layout
    for status in ("running", "finished", "failed"):
        assert f'"{status}"' in layout
    assert "data-run-status" in layout
    css = (RUNS / "runs.css").read_text(encoding="utf-8")
    assert "min-width: 1080px" not in css and "col.col-" not in css
    assert "nth-child" not in css


def test_benchmark_widths_use_a_constructed_stylesheet_not_style_attributes():
    page = (RUNS / "benchmark-page.js").read_text(encoding="utf-8")
    assert "new CSSStyleSheet()" in page and "adoptedStyleSheets" in page
    assert "expnote:benchmarkColWidths:" in page  # the saved widths keep their key
    assert ".style.width" not in page
    # The matrix owns its widths; the shared component only wraps it.
    assert 'data-xt="manual"' in page and "table-wrap" not in page


def test_table_component_is_served_and_imported_once(client):
    response = client.get("/research/table.js")
    assert (
        response.status_code == 200 and "javascript" in response.headers["content-type"]
    )
    assert response.headers["content-security-policy"] == CSP
    text = response.text
    for name in ("fitTable", "enhanceTables", "refitTable", "readingTable"):
        assert f"export function {name}" in text
    assert 'setAttribute("style"' not in text and "style:" not in text


def test_legacy_asset_aliases_are_kept(client):
    assert client.get("/assets/i18n.js").status_code == 200
    assert client.get("/assets/i18n-runs-en.js").status_code == 200
    assert client.get("/assets/plotly.min.js").status_code in (
        200,
        404,
    )  # 404 without plotly


# ---- the old inline page is gone ----------------------------------------------------


def test_web_module_no_longer_embeds_a_page():
    source = (Path(__file__).parents[1] / "expnote/web.py").read_text(encoding="utf-8")
    assert (
        "_INDEX_HTML" not in source
        and "<script>" not in source
        and "<style>" not in source
    )


def test_top_bar_keeps_every_tab_reachable_and_leaves_no_empty_search_box():
    """The Runs | Research switch crowded the bar: the tabs were cut off behind it
    and the squeezed search field drew an empty box. The layout contracts: the
    project switch and the search field give way before the tabs do, a search
    field with no room is not drawn at all, a middling window trades the product
    name for tab room, and the tabs scroll with a fade on both cut edges."""
    css = (STATIC / "research.css").read_text(encoding="utf-8")

    def rule(selector: str) -> str:
        match = re.search(rf"(?m)^{re.escape(selector)} \{{([^}}]*)\}}", css)
        assert match, selector
        return match.group(1)

    assert "flex: 0 1 auto" in rule(".project-switch")
    assert "min-inline-size: 0" in rule(".project-switch select")
    assert "flex: 1 1 0" in rule(".search")
    assert "container-type: inline-size" in rule(".search")
    assert re.search(
        r"@container \(max-width: 7rem\) \{ \.search input \{ display: none; \} \}", css
    )
    assert "overflow-x: auto" in rule(".topnav") and "min-width: 0" in rule(".topnav")
    assert ".topnav[data-less]" in css and ".topnav[data-more][data-less]" in css
    middling = re.search(
        r"@media \(min-width: 1100px\) and \(max-width: 1599\.98px\) \{([^}]*)\}", css
    )
    assert middling and ".brand-text { display: none;" in middling.group(1)
    script = (STATIC / "research.js").read_text(encoding="utf-8")
    # `/` opens the Search page when the field is squeezed out.
    assert "searchInput.getClientRects().length === 0" in script
    assert 'topnav.setAttribute("data-less", "")' in script

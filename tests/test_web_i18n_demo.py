from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from expnote.web import _I18N_ASSETS, _INDEX_HTML, create_app

_REPO = Path(__file__).parent.parent


def _asset_endpoint(app):
    route = next(
        r for r in app.routes if getattr(r, "path", None) == "/assets/{name}"
    )
    return route.endpoint


def _load_export_module():
    spec = importlib.util.spec_from_file_location(
        "export_demo_app", _REPO / "docs" / "scripts" / "export_demo_app.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_i18n_assets_serve_with_research_disabled(tmp_path):
    app = create_app(tmp_path, research=False)
    endpoint = _asset_endpoint(app)
    for name in _I18N_ASSETS:
        response = endpoint(name)
        assert response.status_code == 200, name
        assert response.media_type == "application/javascript"
        assert len(response.body) > 0, name
    # The Runs page itself references every allowlisted asset.
    for name in _I18N_ASSETS:
        assert f"/assets/{name}" in _INDEX_HTML


def test_unknown_asset_returns_404(tmp_path):
    app = create_app(tmp_path, research=False)
    with pytest.raises(HTTPException) as excinfo:
        _asset_endpoint(app)("evil.js")
    assert excinfo.value.status_code == 404


def test_runs_page_rewrite_maps_i18n_assets_to_research_dir():
    module = _load_export_module()
    rewritten = module._rewrite_runs_page(_INDEX_HTML)
    for name in module._RUNS_SHARED_ASSETS:
        assert f"../research/{name}" in rewritten, name
        assert f"/assets/{name}" not in rewritten.replace(
            "../assets/plotly.min.js", ""
        ), name
    assert "https://" not in rewritten
    # Plotly and its locale load lazily from local demo paths, never as
    # blocking head scripts.
    assert "const PLOTLY_SRC = '../assets/plotly.min.js';" in rewritten
    assert "../research/plotly-locale-zh-cn.js" in rewritten
    assert '<script src="../assets/plotly.min.js"></script>' not in rewritten
    assert '<script src="../research/plotly-locale-zh-cn.js"></script>' not in rewritten
    # No external Plotly locale URL remains (only the local rewrite above).
    assert "cdn" not in rewritten.split("plotly-locale-zh-cn.js")[0][-500:]


def test_exported_research_tree_contains_i18n_and_plotly_locale(tmp_path):
    module = _load_export_module()
    out = tmp_path / "research"
    module._rewrite_research_tree(_REPO / "expnote" / "research" / "static", out)
    for name in _I18N_ASSETS:
        assert (out / name).is_file(), name


def test_static_assets_support_conditional_get(tmp_path):
    from fastapi.testclient import TestClient

    client = TestClient(create_app(tmp_path, research=False))
    for path in ("/assets/i18n.js", "/assets/plotly.min.js"):
        first = client.get(path)
        assert first.status_code == 200, path
        etag = first.headers["etag"]
        cached = client.get(path, headers={"If-None-Match": etag})
        assert cached.status_code == 304, path
        assert cached.content == b""
        assert cached.headers["etag"] == etag


def test_live_index_has_no_blocking_plotly_or_external_scripts(tmp_path):
    from fastapi.testclient import TestClient

    page = TestClient(create_app(tmp_path, research=False)).get("/").text
    assert '<script src="/assets/plotly.min.js">' not in page
    assert '<script src="/assets/plotly-locale-zh-cn.js">' not in page
    assert "https://" not in page
    assert "const PLOTLY_SRC = '/assets/plotly.min.js';" in page
    assert "const PLOTLY_LOCALE_SRC = '/assets/plotly-locale-zh-cn.js';" in page


def test_demo_crawl_keys_scoped_annotations_by_doc_and_address():
    module = _load_export_module()
    found = module._Found()
    payload = {
        "data": {
            "annotations": [
                {"id": "ANN-0001", "address": "DOC-0001/ANN-1", "label": "ANN-1"},
                {"id": "ANN-0002", "address": "DOC-0001/ANN-2", "label": "ANN-2"},
            ],
            "plan": {"id": "PLAN-001"},
        }
    }
    src = f"{module.BASE}/discussions/docs/DOC-0001?version=1"
    module._collect(payload, src, found)
    # Bare local numbers are never collected as legacy ids; the legacy
    # internal ids still are.
    assert "ANN-1" not in found.ids and "ANN-2" not in found.ids
    assert {"ANN-0001", "ANN-0002"} <= found.ids
    assert ("DOC-0001", "DOC-0001/ANN-1") in found.ann_addrs
    queued: set[str] = set()
    urls: list[str] = []
    module._expand(found, queued, urls.append)
    assert not [
        url
        for url in urls
        if "/records/ANN-1" in url or "/record/ANN-1" in url or "/records/ANN-2" in url
    ]
    assert f"{module.BASE}/discussions/docs/DOC-0001" in urls
    assert f"{module.BASE}/plans/PLAN-001?annotations=1" in urls
    assert f"{module.BASE}/methodology/records/ANN-0001" in urls
    # Re-expanding the same discoveries enqueues nothing new.
    before = list(urls)
    module._expand(found, queued, urls.append)
    assert urls == before


def test_demo_crawl_expands_overview_versions_and_diff_once():
    module = _load_export_module()
    found = module._Found()
    queued: set[str] = set()
    urls: list[str] = []
    src = f"{module.BASE}/plans/PLAN-001?annotations=1"
    payload = {
        "data": {
            "annotation": {
                "kind": "plan",
                "docId": "DOC-0004",
                "sha256": "a" * 64,
                "versionSeq": 1,
                "versions": [{"version_seq": 1}],
                "annotations": [
                    {"address": "DOC-0004/ANN-1", "version_seq": 1},
                    {"address": "DOC-0004/ANN-2", "version_seq": 1},
                ],
            }
        }
    }
    module._expand_payload(found, src, payload, queued, urls.append)
    normalized = [module._normalize(url) for url in urls]
    version_page = module._normalize(
        f"{module.BASE}/plans/PLAN-001?annotations=1&version=1"
    )
    # One fetch of the version page despite two annotations on it.
    assert normalized.count(version_page) == 1
    assert any(
        "/documents/plan/PLAN-001/diff?" in url and "to=current" in url
        for url in urls
    )
    assert not [url for url in urls if "/records/ANN-" in url]
    before = list(urls)
    module._expand_payload(found, src, payload, queued, urls.append)
    assert urls == before


def test_exported_demo_snapshot_crawls_overview_annotations(tmp_path):
    module = _load_export_module()
    out = tmp_path / "demo"
    result = module.export_demo_app(out, _REPO)
    assert 0 < result["routes"] < 2000
    snapshot = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    routes = snapshot["routes"]
    base = module.BASE
    assert f"{base}/plans/PLAN-001?annotations=1" in routes
    assert any(
        key.startswith(f"{base}/ev/EV--PLAN-001") and "annotations=1" in key
        for key in routes
    )
    assert any(
        key.startswith(f"{base}/note/RES--PLAN-001") and "annotations=1" in key
        for key in routes
    )
    assert f"{base}/discussions/docs/DOC-0001?version=1" in routes
    blueprint = routes[f"{base}/methodology/blueprint"]["body"]
    data = blueprint.get("data", blueprint)
    # The demo ships an approved v1 and a waiting v2 proposal.
    assert data.get("exists") is True
    assert data["shown"]["currentVersion"] == 1
    assert data["shown"]["proposalRevision"] == 2
    assert data["current"]["version"] == 1
    assert [v["version"] for v in data["versions"]] == [1]
    assert data["proposal"]["seq"] == 2
    assert data["proposal"]["diff"]["added"] == 2
    steps = {step["key"]: step["state"] for step in data["steps"]}
    assert len(steps) == 7
    assert set(steps.values()) == {
        "settled",
        "under_review",
        "only_in_document",
        "open",
        "postponed",
    }
    assert steps["klpen-variant"] == "postponed"
    assert "allRecords" in data
    # The page's "View v1" button fetches the historical version.
    version = routes[f"{base}/methodology/blueprint/versions/1"]["body"]
    version = version.get("data", version)
    assert version["shown"]["shownVersion"] == 1
    assert version["version"] == 1
    # No bogus bare-local records/record URLs from scoped addresses.
    assert not [
        key
        for key in routes
        if "/records/ANN-1" in key or "/record/ANN-1" in key or "/records/ANN-2" in key
    ]


def test_runs_golden_locks_legacy_mixed_footnote():
    golden = json.loads(
        (_REPO / "tests/research/js/i18n-runs.golden.json").read_text(
            encoding="utf-8"
        )
    )
    footnote = golden["runs.chart.compareFootnote"]
    assert footnote["mixed"] == "* 星标为relation中记录的推荐对比实验"
    assert footnote["en"] == (
        "* Starred runs are recommended comparisons recorded in relation."
    )
    assert footnote["zh"] == "* 星标为 relation 中记录的推荐对比实验"

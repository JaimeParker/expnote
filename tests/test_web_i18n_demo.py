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
        assert f"/assets/{name}" not in rewritten, name
    assert "https://" not in rewritten.replace("https://unpkg.com", "")
    # No external Plotly locale URL remains (only the local rewrite above).
    assert "cdn" not in rewritten.split("plotly-locale-zh-cn.js")[0][-500:]


def test_exported_research_tree_contains_i18n_and_plotly_locale(tmp_path):
    module = _load_export_module()
    out = tmp_path / "research"
    module._rewrite_research_tree(_REPO / "expnote" / "research" / "static", out)
    for name in _I18N_ASSETS:
        assert (out / name).is_file(), name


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
